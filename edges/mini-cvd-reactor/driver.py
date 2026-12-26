"""PUDA driver for direct Mini CVD reactor serial control."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from time import monotonic, sleep
from collections.abc import Callable, Iterable
from pathlib import Path

from puda import command, machine_state, safety, tlm_stream

from experiment import ExperimentRecorder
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
        output_dir: str | Path = Path(__file__).resolve().parents[3] / "MAT-GDT",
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
        # An entry records an acknowledged open. Replacing it cancels an older check.
        self._open_channels: dict[str, object] = {}
        self._temperature_limit = 1100.0 if allow_unstable_temperature else 1050.0
        self._allow_raw_register_write = allow_raw_register_write
        self._lock = threading.RLock()
        self._telemetry_errors: dict[tuple[str, str], str] = {}
        self._plot_samples = None
        self._experiment = ExperimentRecorder(Path(output_dir))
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
    def get_flow_diagnostics(self, channel: str) -> dict:
        """Read control mode, measured flow and regulating-valve drive from the MFC."""
        name = self._channel(channel)
        with self._lock:
            mode = self._mfc.read_control_mode(name)
            reading, drive = self._mfc.read_flow_and_drive(name)
        return {"channel": name, "controlMode": mode, "actualFlowRate": reading.sccm,
                "unit": "sccm", "flowStatus": reading.status, "valveDrivePercent": drive}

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
        names = tuple(names)
        poll_start = monotonic()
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
        self._experiment.record(poll_start, stream, names, readings)
        samples = self._plot_samples
        if samples is not None:
            field = "actualTemperature" if stream == "temperature" else "actualFlowRate"
            samples.append((monotonic(), stream, {n: r[field] for n, r in readings.items()}))
        return readings or None

    @command
    def start_experiment_recording(self) -> dict:
        """Start recording temperature and gas flow from existing telemetry polls."""
        return self._experiment.start()

    @command
    def export_experiment_results(self) -> dict:
        """Finish recording and return the edge-local PNG and CSV paths."""
        return self._experiment.export()

    async def plot_live_graph(self) -> None:
        """Display the latest ten minutes of telemetry on the edge desktop."""
        import tkinter as tk
        from live_graph import ReactorGraph

        window = tk.Tk()
        samples = deque(maxlen=600)
        try:
            graph = ReactorGraph(window, self._zones, self._channels)
            self._plot_samples = samples
            closed = asyncio.Event()
            window.protocol("WM_DELETE_WINDOW", closed.set)
            while not closed.is_set():
                while samples:
                    graph.add(*samples.popleft())
                graph.draw(monotonic())
                window.update()
                await asyncio.sleep(0.5)
        finally:
            self._plot_samples = None
            window.destroy()

    @command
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
            opened = name in self._open_channels
            if opened:
                self._open_channels[name] = object()
            if not opened or target_flow_rate == 0:
                self._mfc.set_flow(name, target_flow_rate)
                self._setpoints[name] = target_flow_rate
                return {"success": True, "channel": name, "targetFlowRate": target_flow_rate,
                        "flowVerified": False}
            operation = self._open_channels[name]
        return self._run_open_flow(name, target_flow_rate, operation)

    @command
    def open_valve(self, channel: str) -> dict:
        name = self._channel(channel)
        with self._lock:
            self._mfc.set_solenoid(name, True)
            operation = self._open_channels[name] = object()
            target = self._setpoints[name]
        if target > 0:
            result = self._run_open_flow(name, target, operation)
            return {**result, "open": True}
        return {"success": True, "channel": name, "open": True, "flowVerified": False}

    def _run_open_flow(self, name: str, target: float, operation: object) -> dict:
        """Apply the setpoint after opening, then measure stability without blocking a stop."""
        try:
            with self._lock:
                if self._open_channels.get(name) is not operation:
                    raise RuntimeError("gas command superseded")
                mode = self._mfc.read_control_mode(name)
                if mode != "digital":
                    raise RuntimeError(f"{name} controller is in {mode} control mode")
                self._mfc.set_flow(name, target)
                self._setpoints[name] = target

            deadline = monotonic() + 15
            stable_since = None
            while True:
                with self._lock:
                    if self._open_channels.get(name) is not operation:
                        raise RuntimeError("gas command superseded")
                    reading, drive = self._mfc.read_flow_and_drive(name)
                now = monotonic()
                if reading.status != "Normal":
                    raise RuntimeError(f"{name} reported {reading.status} at {reading.sccm:g} sccm")
                if abs(reading.sccm - target) <= target * 0.05:
                    if stable_since is None:
                        stable_since = now
                    elif now - stable_since >= 5:
                        return {"success": True, "channel": name, "targetFlowRate": target,
                                "actualFlowRate": reading.sccm, "valveDrivePercent": drive,
                                "flowVerified": True}
                else:
                    stable_since = None
                if now >= deadline:
                    raise RuntimeError(
                        f"{name} did not hold {target:g} sccm within 5% for 5 seconds; "
                        f"last flow {reading.sccm:g} sccm, valve drive {drive:g}%, mode {mode}"
                    )
                sleep(1)
        except Exception as exc:
            with self._lock:
                if self._open_channels.get(name) is not operation:
                    raise
                errors = []
                try:
                    self.close_valve(name)
                except Exception as stop_error:
                    errors.append(f"close: {stop_error}")
                try:
                    self._mfc.set_flow(name, 0)
                    self._setpoints[name] = 0
                except Exception as stop_error:
                    errors.append(f"set zero: {stop_error}")
                if errors:
                    raise RuntimeError(f"{exc}. Cleanup incomplete: {', '.join(errors)}") from exc
            raise RuntimeError(f"{exc}. Valve close and zero setpoint acknowledged") from exc

    @command
    def close_valve(self, channel: str) -> dict:
        name = self._channel(channel)
        with self._lock:
            self._mfc.set_solenoid(name, False)
            self._open_channels.pop(name, None)
        return {"success": True, "channel": name, "open": False}

    @command
    def restore_normal_control(self, channel: str) -> dict:
        """Report that the deployed upstream solenoid has no PID mode."""
        name = self._channel(channel)
        raise RuntimeError(f"{name} uses an upstream solenoid with only open and closed states")

    @command
    def close_all_valves(self) -> dict:
        with self._lock:
            self._open_channels.clear()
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
        confirm=False,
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
    def estop(self) -> dict:
        """Stop all zones/solenoids; raise after all attempts if any stop failed.

        This synchronous SDK immediate handler preserves emergency_stop's
        structured-result API while reporting partial failures as SDK errors.
        """
        result = self.emergency_stop()
        if not result["success"]:
            failures = "; ".join(f"{target}: {error}" for target, error in result["errors"].items())
            raise RuntimeError(f"Reactor emergency stop incomplete: {failures}")
        return result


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
            self.close_all_valves()
        except Exception as exc:
            errors["gas"] = str(exc)
        return {"success": not errors, "errors": errors}

    @command
    def shutdown(self) -> bool:
        self._safe_disconnect()
        return True

    def _safe_disconnect(self) -> None:
        with self._lock:
            self._open_channels.clear()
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
