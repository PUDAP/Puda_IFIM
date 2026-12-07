"""PUDA driver for direct Mini CVD reactor serial control."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from puda import command, machine_state, safety, tlm_stream

from reactor_core import AibusDevice, MfcSerialDevice, TemperatureController


logger = logging.getLogger(__name__)


class MiniCvdReactorDriver:
    """Owns the AIBUS and MFC serial sessions without SiLA or a helper service."""

    def __init__(
        self,
        aibus_port: str,
        mfc_port: str,
        config_dir: str = "config",
        aibus_baudrate: int = 9600,
        mfc_baudrate: int = 9600,
        *,
        aibus=None,
        mfc=None,
        temperature=None,
        auto_connect: bool = True,
        allow_unstable_temperature: bool = False,
        allow_raw_register_write: bool = False,
    ) -> None:
        root = Path(config_dir)
        self._channels = {
            item["channelName"]: dict(item)
            for item in json.loads(
                (root / "mfc_channels.json").read_text(encoding="utf-8")
            )["channels"]
        }
        self._zones = {
            item["zoneName"]: dict(item)
            for item in json.loads(
                (root / "reactor_zones.json").read_text(encoding="utf-8")
            )["zones"]
        }
        self._aibus = aibus or AibusDevice(aibus_port, aibus_baudrate)
        self._mfc = mfc or MfcSerialDevice(mfc_port, self._channels, mfc_baudrate)
        self._temperature = temperature or TemperatureController(self._aibus, self._zones)
        self._setpoints = {name: 0.0 for name in self._channels}
        self._temperature_limit = 1100.0 if allow_unstable_temperature else 1050.0
        self._allow_raw_register_write = allow_raw_register_write
        self._lock = threading.RLock()
        self._telemetry_errors: dict[tuple[str, str], str] = {}
        if auto_connect:
            self.connect()

    def connect(self) -> dict:
        """Open both serial buses and initialize controller scale/control state."""
        with self._lock:
            try:
                self._aibus.connect()
                self._temperature.initialize_scales()
                self._mfc.connect()
                self._mfc.ensure_digital_mode()
                for name, value in self._mfc.sync_full_scales().items():
                    self._channels[name]["fullScaleSccm"] = value
            except Exception:
                self._safe_disconnect()
                raise
        return self.health()

    @machine_state
    def snapshot(self) -> dict:
        return {
            "aibus_connected": bool(self._aibus.is_connected),
            "mfc_connected": bool(self._mfc.is_connected),
            "mfc_digital_ready": bool(self._mfc.digital_mode_ready),
            "zones": sorted(self._zones),
            "mfc_channels": sorted(self._channels),
        }

    @command
    def health(self) -> dict:
        """Report the two direct serial connections and initialization state."""
        return {
            "status": "connected"
            if self._aibus.is_connected
            and self._mfc.is_connected
            and self._mfc.digital_mode_ready
            else "disconnected",
            "aibusConnected": bool(self._aibus.is_connected),
            "mfcConnected": bool(self._mfc.is_connected),
            "mfcDigitalReady": bool(self._mfc.digital_mode_ready),
        }

    @tlm_stream(interval=5.0, name="health")
    def health_stream(self) -> dict:
        return self.health()

    @command
    def get_channel_status(self, channel: str) -> dict:
        name = self._channel(channel)
        reading = self._mfc.read_flow(name)
        config = self._channels[name]
        full_scale = float(config["fullScaleSccm"])
        return {
            "channel": name,
            "gasType": config["gasType"],
            "actualFlowRate": reading.sccm,
            "targetFlowRate": self._setpoints[name],
            "fullScale": full_scale,
            "percentOfFullScale": reading.sccm / full_scale * 100.0,
            "flowStatus": reading.status,
            "unit": "sccm",
        }

    @command
    def get_gas_flow_rates(self) -> dict:
        """Return actual and target flow rates for all configured channels."""
        return {name: self.get_channel_status(name) for name in self._channels}

    @tlm_stream(interval=2.0, name="gas_flow")
    def gas_flow_stream(self) -> dict | None:
        """Publish the gas channels that returned readings this poll."""
        return self._sample_readings("gas_flow", self._channels, self.get_channel_status)

    def _sample_readings(
        self, stream: str, names: Iterable[str], read: Callable[[str], dict]
    ) -> dict | None:
        readings = {}
        for name in names:
            key = (stream, name)
            try:
                readings[name] = read(name)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if self._telemetry_errors.get(key) != error:
                    self._telemetry_errors[key] = error
                    logger.warning("%s telemetry read failed for %s: %s", stream, name, error)
            else:
                if self._telemetry_errors.pop(key, None) is not None:
                    logger.info("%s telemetry read recovered for %s", stream, name)
        return readings or None

    @command
    @safety(
        summary="Changes reactive or inert gas flow into the reactor.",
        hazards=["flammable gas", "asphyxiation", "overpressure"],
        requires="Gas identity, exhaust, pressure path, and recipe must be verified.",
        forbidden_when="Do not set flow with an unverified line, closed exhaust, leak, or unsafe reactor state.",
        confirm=True,
    )
    def set_flow_rate(self, channel: str, target_flow_rate: float) -> dict:
        name = self._channel(channel)
        full_scale = float(self._channels[name]["fullScaleSccm"])
        if not 0.0 <= target_flow_rate <= full_scale:
            raise ValueError(
                f"target_flow_rate must be between 0 and {full_scale} sccm"
            )
        minimum = full_scale * 0.02
        if 0 < target_flow_rate < minimum:
            raise ValueError(
                f"positive flow must be at least {minimum:.2f} sccm "
                "(2% of full scale)"
            )
        with self._lock:
            self._mfc.set_flow(name, target_flow_rate)
            self._setpoints[name] = target_flow_rate
        return {"success": True, "channel": name, "targetFlowRate": target_flow_rate}

    @command
    @safety(
        summary="Forces an upstream gas solenoid open.",
        hazards=["uncontrolled gas flow", "flammable gas", "asphyxiation"],
        requires="The gas line and downstream flow path must be safe.",
        forbidden_when="Do not open during a leak, closed exhaust, or uncontrolled pressure condition.",
        confirm=True,
    )
    def open_valve(self, channel: str) -> dict:
        name = self._channel(channel)
        self._mfc.set_solenoid(name, True)
        return {"success": True, "channel": name, "open": True}

    @command
    def close_valve(self, channel: str) -> dict:
        name = self._channel(channel)
        self._mfc.set_solenoid(name, False)
        return {"success": True, "channel": name, "open": False}

    @command
    def restore_normal_control(self, channel: str) -> dict:
        """Report that the deployed upstream solenoid has no PID mode."""
        name = self._channel(channel)
        raise RuntimeError(f"{name} uses an upstream solenoid with only open and closed states")

    @command
    def close_all_valves(self) -> dict:
        self._mfc.close_all_solenoids()
        return {"success": True}

    @command
    def get_zone_status(self, zone: str) -> dict:
        with self._lock:
            return self._temperature.read_status(self._zone(zone))

    @command
    def get_zone_temperatures(self) -> dict:
        """Return actual temperatures and setpoints for all configured zones."""
        return {name: self.get_zone_status(name) for name in self._zones}

    @tlm_stream(interval=2.0, name="temperature")
    def temperature_stream(self) -> dict | None:
        """Publish the temperature zones that returned readings this poll."""
        return self._sample_readings("temperature", self._zones, self.get_zone_status)

    @command
    @safety(
        summary="Programs and starts a reactor temperature profile.",
        hazards=["extreme temperature", "burn", "fire", "process reaction"],
        requires="Recipe, ramp times, gas state, reactor closure, and safe limits must be verified.",
        forbidden_when="Do not heat an open, unattended, damaged, or improperly purged reactor.",
        confirm=True,
    )
    def set_zone_temperature(self, zone: str, steps: list) -> dict:
        for index, step in enumerate(steps):
            target = float(step["targetTemperature"])
            if target > self._temperature_limit:
                raise ValueError(
                    f"step {index} targetTemperature exceeds configured limit "
                    f"{self._temperature_limit} C"
                )
        with self._lock:
            return self._temperature.set_program(self._zone(zone), steps)

    @command
    @safety(
        summary="Starts reactor heating using the configured program.",
        hazards=["extreme temperature", "burn", "fire"],
        requires="A reviewed temperature program must already be configured.",
        forbidden_when="Do not start heating with an open or unsafe reactor.",
        confirm=True,
    )
    def start_heating(self, zone: str) -> dict:
        with self._lock:
            return self._temperature.start(self._zone(zone))

    @command
    def stop_heating(self, zone: str) -> dict:
        with self._lock:
            return self._temperature.stop(self._zone(zone))

    @command
    def hold_heating(self, zone: str) -> dict:
        with self._lock:
            return self._temperature.hold(self._zone(zone))

    @command
    def get_heating_status(self, zone: str) -> dict:
        return self._temperature.run_status(self._zone(zone))

    @command
    def read_register(self, zone: str, parameter_address: int) -> dict:
        if not 0 <= parameter_address <= 255:
            raise ValueError("parameter_address must be between 0 and 255")
        return self._temperature.read_register(
            self._zone(zone), parameter_address
        )

    @command
    @safety(
        summary="Writes a raw temperature-controller register.",
        hazards=["unsafe controller configuration", "extreme temperature"],
        requires="The register map, value, and recovery procedure must be independently reviewed.",
        forbidden_when="Do not write undocumented registers or bypass temperature limits.",
        confirm=True,
    )
    def set_register(self, zone: str, parameter_address: int, value: int) -> dict:
        if not self._allow_raw_register_write:
            raise RuntimeError(
                "raw register writes are disabled; set "
                "REACTOR_ALLOW_RAW_REGISTER_WRITE=true only for controlled diagnostics"
            )
        if not 0 <= parameter_address <= 255:
            raise ValueError("parameter_address must be between 0 and 255")
        if not 0 <= value <= 65535:
            raise ValueError("value must be between 0 and 65535")
        zone_name = self._zone(zone)
        offset = parameter_address - self._temperature.PARAM_STEP_TEMPERATURE
        is_step_temperature = (
            offset >= 0
            and offset % 2 == 0
            and offset // 2 <= self._temperature.MAX_PROGRAM_STEPS
        )
        if is_step_temperature:
            scale = self._temperature.zones[zone_name].scale
            temperature = value * scale
            if temperature > self._temperature_limit:
                raise ValueError(
                    f"register value encodes {temperature} C, above configured "
                    f"limit {self._temperature_limit} C"
                )
        with self._lock:
            return self._temperature.write_register(
                zone_name, parameter_address, value
            )

    @command
    def emergency_stop(self) -> dict:
        """Attempt to stop every zone and close every upstream gas solenoid."""
        errors: dict[str, str] = {}
        for name in self._zones:
            try:
                with self._lock:
                    self._temperature.stop(name)
            except Exception as exc:
                errors[f"temperature:{name}"] = str(exc)
        try:
            self._mfc.close_all_solenoids()
        except Exception as exc:
            errors["gas"] = str(exc)
        return {"success": not errors, "errors": errors}

    @command
    def shutdown(self) -> bool:
        self._safe_disconnect()
        return True

    def _safe_disconnect(self) -> None:
        for device in (self._mfc, self._aibus):
            try:
                device.disconnect()
            except Exception:
                pass

    def _zone(self, zone: str) -> str:
        if zone not in self._zones:
            raise ValueError(
                f"unknown zone {zone!r}; expected one of {sorted(self._zones)}"
            )
        return zone

    def _channel(self, channel: str) -> str:
        if channel not in self._channels:
            raise ValueError(
                f"unknown channel {channel!r}; expected one of {sorted(self._channels)}"
            )
        return channel
