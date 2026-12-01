"""Temperature-zone behavior built on direct AIBUS register access."""

from __future__ import annotations

from dataclasses import dataclass

from .aibus import AibusDevice


@dataclass
class Zone:
    name: str
    address: int
    scale: float
    initialized: bool = False
    recipe_started: bool = False


class TemperatureController:
    PARAM_TEMPERATURE = 0x00
    PARAM_DPT = 0x0C
    PARAM_RUN = 0x1B
    PARAM_STEP_COUNT = 0x2B
    PARAM_STEP_TEMPERATURE = 0x50
    PARAM_STEP_TIME = 0x51
    CONTROL_RUN = 0
    CONTROL_STOP = 1
    CONTROL_HOLD = 2
    MAX_PROGRAM_STEPS = 83
    MAX_HOLD_MINUTES = 9999
    INITIAL_TEMPERATURE_C = 25.0
    PROGRAM_STOP = -121

    def __init__(self, device: AibusDevice, zones: dict[str, dict]) -> None:
        self.device = device
        self.zones = {
            name: Zone(
                name=name,
                address=int(config["deviceAddress"]),
                scale=float(config.get("tscaleFallback", 0.1)),
            )
            for name, config in zones.items()
        }

    def initialize_scales(self) -> None:
        failures = []
        for zone in self.zones.values():
            try:
                dpt = self.device.read_parameter(self.PARAM_DPT, zone.address).parameter_value
                zone.scale = {0: 1.0, 1: 0.1, 2: 0.01, 3: 0.001}.get(dpt, 0.1)
                zone.initialized = True
            except Exception as exc:
                failures.append(f"{zone.name}: {exc}")
        if failures:
            raise RuntimeError("temperature scale initialization failed: " + "; ".join(failures))

    def read_status(self, name: str) -> dict:
        zone = self._zone(name)
        result = self.device.read_parameter(self.PARAM_TEMPERATURE, zone.address)
        actual_temperature = result.actual_value * zone.scale
        passive_cooldown = self._is_passive_cooldown(zone)
        return {
            "zone": zone.name,
            "deviceAddress": zone.address,
            "actualTemperature": actual_temperature,
            "setpoint": result.set_value * zone.scale,
            "rawActualValue": result.actual_value,
            "rawSetValue": result.set_value,
            "parameterValue": result.parameter_value,
            "tscale": zone.scale,
            "mv": result.output_value,
            "hiAL": result.high_alarm,
            "loAL": result.low_alarm,
            "dHAL": result.deviation_high_alarm,
            "dLAL": result.deviation_low_alarm,
            "orAL": result.overrange_alarm,
            "al1Active": result.alarm1_active and not passive_cooldown,
            "al2Active": result.alarm2_active,
        }

    def _is_passive_cooldown(self, zone: Zone) -> bool:
        if not zone.recipe_started:
            return False
        try:
            status = self.device.read_parameter(self.PARAM_RUN, zone.address)
        except Exception:
            # Preserve alarm visibility if controller state cannot be confirmed.
            return False
        if status.parameter_value != self.CONTROL_STOP or status.output_value != 0:
            return False
        if status.actual_value * zone.scale <= self.INITIAL_TEMPERATURE_C:
            zone.recipe_started = False
            return False
        return True

    def set_program(self, name: str, steps: list[dict]) -> dict:
        zone = self._zone(name)
        if not zone.initialized:
            raise RuntimeError(f"zone {name} temperature scale is not initialized")
        if not steps:
            raise ValueError("steps must contain at least one temperature step")
        if len(steps) > self.MAX_PROGRAM_STEPS:
            raise ValueError(f"steps cannot exceed {self.MAX_PROGRAM_STEPS}")

        encoded = []
        for index, step in enumerate(steps):
            target = float(step["targetTemperature"])
            ramp = int(step["rampTime"])
            if not 0 <= target <= 1100:
                raise ValueError(f"step {index} targetTemperature must be between 0 and 1100 C")
            if not 0 <= ramp <= self.MAX_HOLD_MINUTES:
                raise ValueError(
                    f"step {index} rampTime must be between 0 and {self.MAX_HOLD_MINUTES}"
                )
            temperature_raw = round(target / zone.scale)
            time_raw = round(ramp / zone.scale)
            if not 0 <= temperature_raw <= 0xFFFF or not 0 <= time_raw <= 0xFFFF:
                raise ValueError(f"step {index} cannot be represented at scale {zone.scale}")
            encoded.append(
                {
                    "temperatureC": target,
                    "rampTimeMinutes": ramp,
                    "temperatureParameter": self.PARAM_STEP_TEMPERATURE + 2 * (index + 1),
                    "temperatureRaw": temperature_raw,
                    "timeParameter": self.PARAM_STEP_TIME + 2 * index,
                    "timeRaw": time_raw,
                }
            )

        # A negative program time is a controller instruction. The terminal
        # segment starts at the last recipe temperature and stops heater output.
        stop_time = round(self.PROGRAM_STOP / zone.scale)
        if not -0x8000 <= stop_time < 0:
            raise ValueError(f"program stop cannot be represented at scale {zone.scale}")
        stop_parameter = self.PARAM_STEP_TIME + 2 * len(steps)

        zone.recipe_started = False
        initial_raw = round(self.INITIAL_TEMPERATURE_C / zone.scale)
        try:
            self.device.write_parameter(self.PARAM_STEP_TEMPERATURE, initial_raw, zone.address)
            for entry in encoded:
                self.device.write_parameter(
                    entry["temperatureParameter"], entry["temperatureRaw"], zone.address
                )
                self.device.write_parameter(
                    entry["timeParameter"], entry["timeRaw"], zone.address
                )
            self.device.write_parameter(stop_parameter, stop_time & 0xFFFF, zone.address)
            total_steps = len(steps) + 1
            self.device.write_parameter(self.PARAM_STEP_COUNT, total_steps, zone.address)
            self.device.write_parameter(self.PARAM_RUN, self.CONTROL_RUN, zone.address)
        except Exception:
            self.device.write_parameter(self.PARAM_RUN, self.CONTROL_STOP, zone.address)
            raise

        zone.recipe_started = True
        return {
            "success": True,
            "zone": name,
            "stepCount": total_steps,
            "steps": encoded,
            "tscale": zone.scale,
            "deviceAddress": zone.address,
        }

    def start(self, name: str) -> dict:
        return self._set_control(name, self.CONTROL_RUN, "running")

    def stop(self, name: str) -> dict:
        return self._set_control(name, self.CONTROL_STOP, "stopped")

    def hold(self, name: str) -> dict:
        return self._set_control(name, self.CONTROL_HOLD, "hold")

    def run_status(self, name: str) -> dict:
        zone = self._zone(name)
        value = self.device.read_parameter(self.PARAM_RUN, zone.address).parameter_value
        return {"zone": name, "status": value}

    def read_register(self, name: str, parameter: int) -> dict:
        zone = self._zone(name)
        result = self.device.read_parameter(parameter, zone.address)
        return {
            "success": True,
            "zone": name,
            "parameterAddress": parameter,
            "value": result.parameter_value & 0xFFFF,
            "rawActualValue": result.actual_value,
            "rawSetValue": result.set_value,
            "deviceAddress": zone.address,
        }

    def write_register(self, name: str, parameter: int, value: int) -> dict:
        zone = self._zone(name)
        zone.recipe_started = False
        self.device.write_parameter(parameter, value, zone.address)
        return {
            "success": True,
            "zone": name,
            "parameterAddress": parameter,
            "value": value,
            "deviceAddress": zone.address,
        }

    def _set_control(self, name: str, value: int, state: str) -> dict:
        zone = self._zone(name)
        zone.recipe_started = False
        self.device.write_parameter(self.PARAM_RUN, value, zone.address)
        return {"success": True, "zone": name, "state": state}

    def _zone(self, name: str) -> Zone:
        if name not in self.zones:
            raise ValueError(f"unknown zone {name!r}; expected one of {sorted(self.zones)}")
        return self.zones[name]
