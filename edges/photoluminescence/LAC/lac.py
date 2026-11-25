from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Union


logger = logging.getLogger(__name__)

try:
    from .pylac import ActuonixLAC as _HardwareActuonixLAC
except ImportError as _pylac_exc:
    # `python lac.py` from this directory has no package context.
    if __package__:
        _HardwareActuonixLAC = None
        _HARDWARE_IMPORT_ERROR: BaseException | None = _pylac_exc
    else:
        try:
            from pylac import ActuonixLAC as _HardwareActuonixLAC
        except ImportError as _script_exc:
            _HardwareActuonixLAC = None
            _HARDWARE_IMPORT_ERROR = _script_exc
        else:
            _HARDWARE_IMPORT_ERROR = None
else:
    _HARDWARE_IMPORT_ERROR = None


@dataclass
class LACConfig:
    speed_percent: float = 50.0
    accuracy_percent: float = 99.6
    retract_limit_percent: float = 15.0
    extend_limit_percent: float = 85.0


@dataclass
class LACState:
    is_connected: bool = False
    current_adc: int = 0
    current_percent: float = 0.0
    retract_limit_adc: int = 0
    extend_limit_adc: int = 1023
    speed_percent: float = 0.0
    accuracy_percent: float = 0.0


@dataclass
class MoveResult:
    target_percent: float
    target_adc: int
    start_percent: float
    start_adc: int
    end_percent: float
    end_adc: int

    @property
    def travel_percent(self) -> float:
        return self.end_percent - self.start_percent

    @property
    def travel_adc(self) -> int:
        return self.end_adc - self.start_adc


class LACController:
    """Base controller for an Actuonix LAC actuator."""

    MAX_ADC_VALUE = 1023

    POSITION_ALIASES = {
        "LASER": 95.0,
        "WHITE_LIGHT": 35.0,
        "RETRACTED": 15.0,
        "EXTENDED": 85.0,
        "MID": 50.0,
    }

    def __init__(
        self,
        name: str = "LAC Device",
        config: LACConfig | None = None,
        auto_configure_on_connect: bool = True,
        move_settle_time_sec: float = 6.0,
    ) -> None:
        self.name = name
        self.config = config or LACConfig()
        self.auto_configure_on_connect = auto_configure_on_connect
        self.move_settle_time_sec = move_settle_time_sec

        self.device = None
        self.state = LACState()

    # -----------------------------------------------------------------
    # Lifecycle
    # -----------------------------------------------------------------

    def connect(self) -> bool:
        """Connect to the actuator and optionally apply the default config."""
        logger.info("Connecting to %s...", self.name)

        if _HardwareActuonixLAC is None:
            raise ImportError(
                "Failed to import Actuonix LAC hardware driver. "
                "Install pyusb/libusb and connect the actuator."
            ) from _HARDWARE_IMPORT_ERROR

        try:
            self.device = _HardwareActuonixLAC()
            if not self.device or getattr(self.device, "device", None) is None:
                logger.error("Unable to find LAC device.")
                self.state.is_connected = False
                return False

            self.state.is_connected = True
            self.refresh_status()

            logger.info(
                "Connected to %s. Initial position: %.1f%% (%d ADC)",
                self.name,
                self.state.current_percent,
                self.state.current_adc,
            )

            if self.auto_configure_on_connect:
                self.apply_config(self.config)

            return True

        except ImportError:
            raise
        except Exception:
            logger.exception("Failed to connect to %s.", self.name)
            self.disconnect()
            return False

    def disconnect(self) -> None:
        """Release USB resources and disconnect safely."""
        usb_dev = getattr(self.device, "device", None) if self.device else None
        if usb_dev is not None:
            logger.info("Disconnecting %s...", self.name)
            try:
                import usb.core
                import usb.util

                if isinstance(usb_dev, usb.core.Device):
                    usb.util.dispose_resources(usb_dev)
                    self.device.device = None
            except Exception:
                logger.exception("Error while releasing USB resources.")
        self.state.is_connected = False
        self.device = None

    def ensure_connected(self) -> None:
        if not self.state.is_connected or self.device is None:
            raise RuntimeError(f"{self.name} is not connected.")

    # -----------------------------------------------------------------
    # Configuration
    # -----------------------------------------------------------------

    def apply_config(self, config: LACConfig) -> None:
        """Apply speed, accuracy, and travel limits to the device."""
        self.ensure_connected()
        self._validate_config(config)

        speed_adc = self.percent_to_adc(config.speed_percent)
        deadband_percent = 100.0 - config.accuracy_percent
        deadband_adc = max(1, self.percent_to_adc(deadband_percent))

        retract_limit_adc = self.percent_to_adc(config.retract_limit_percent)
        extend_limit_adc = self.percent_to_adc(config.extend_limit_percent)

        if retract_limit_adc > extend_limit_adc:
            raise ValueError("Retract limit cannot be greater than extend limit.")

        self.device.set_speed(speed_adc)
        self.device.set_accuracy(deadband_adc)
        self.device.set_retract_limit(retract_limit_adc)
        self.device.set_extend_limit(extend_limit_adc)

        self.config = config
        self.state.retract_limit_adc = retract_limit_adc
        self.state.extend_limit_adc = extend_limit_adc
        self.state.speed_percent = config.speed_percent
        self.state.accuracy_percent = config.accuracy_percent

        logger.info(
            "%s configured: speed=%.1f%%, accuracy=%.1f%%, retract=%.1f%%, extend=%.1f%%",
            self.name,
            config.speed_percent,
            config.accuracy_percent,
            config.retract_limit_percent,
            config.extend_limit_percent,
        )

    def configure(
        self,
        speed_percent: float,
        accuracy_percent: float,
        retract_limit_percent: float,
        extend_limit_percent: float,
    ) -> None:
        """Convenience wrapper around apply_config."""
        self.apply_config(
            LACConfig(
                speed_percent=speed_percent,
                accuracy_percent=accuracy_percent,
                retract_limit_percent=retract_limit_percent,
                extend_limit_percent=extend_limit_percent,
            )
        )

    # -----------------------------------------------------------------
    # Status
    # -----------------------------------------------------------------

    def refresh_status(self) -> tuple[float, int]:
        """Read current actuator position from hardware."""
        self.ensure_connected()

        current_adc = self.device.get_feedback()
        current_percent = self.adc_to_percent(current_adc)

        self.state.current_adc = current_adc
        self.state.current_percent = current_percent

        logger.debug(
            "%s status: %.1f%% (%d ADC)",
            self.name,
            current_percent,
            current_adc,
        )
        return current_percent, current_adc

    def get_status(self) -> dict:
        """Return current controller state as a dict."""
        return {
            "name": self.name,
            "is_connected": self.state.is_connected,
            "current_adc": self.state.current_adc,
            "current_percent": self.state.current_percent,
            "retract_limit_adc": self.state.retract_limit_adc,
            "extend_limit_adc": self.state.extend_limit_adc,
            "speed_percent": self.state.speed_percent,
            "accuracy_percent": self.state.accuracy_percent,
        }

    # -----------------------------------------------------------------
    # Motion
    # -----------------------------------------------------------------

    def move_to(self, target: Union[float, int, str]) -> MoveResult:
        """Move actuator to a numeric percent or named alias."""
        self.ensure_connected()

        target_percent = self.resolve_target_percent(target)
        target_adc = self.percent_to_adc(target_percent)

        if not self._is_within_limits(target_adc):
            raise ValueError(
                f"Target {target_percent:.1f}% ({target_adc} ADC) is outside limits "
                f"[{self.state.retract_limit_adc}, {self.state.extend_limit_adc}]."
            )

        start_adc = self.device.get_feedback()
        start_percent = self.adc_to_percent(start_adc)

        logger.info(
            "Moving %s to %.1f%% (%d ADC)...",
            self.name,
            target_percent,
            target_adc,
        )
        self.device.set_position(target_adc)

        if self.move_settle_time_sec > 0:
            time.sleep(self.move_settle_time_sec)

        end_adc = self.device.get_feedback()
        end_percent = self.adc_to_percent(end_adc)

        self.state.current_adc = end_adc
        self.state.current_percent = end_percent

        result = MoveResult(
            target_percent=target_percent,
            target_adc=target_adc,
            start_percent=start_percent,
            start_adc=start_adc,
            end_percent=end_percent,
            end_adc=end_adc,
        )

        logger.info(
            "%s move complete: start=%.1f%% (%d), end=%.1f%% (%d), travel=%+.1f%% (%+d ADC)",
            self.name,
            result.start_percent,
            result.start_adc,
            result.end_percent,
            result.end_adc,
            result.travel_percent,
            result.travel_adc,
        )
        return result

    # -----------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------

    @classmethod
    def percent_to_adc(cls, percent: float) -> int:
        cls._validate_percent(percent, "percent")
        return int(round(percent * cls.MAX_ADC_VALUE / 100.0))

    @classmethod
    def adc_to_percent(cls, adc: int) -> float:
        if not 0 <= adc <= cls.MAX_ADC_VALUE:
            raise ValueError(f"ADC value must be between 0 and {cls.MAX_ADC_VALUE}.")
        return (adc / cls.MAX_ADC_VALUE) * 100.0

    @classmethod
    def _validate_percent(cls, value: float, field_name: str) -> None:
        if not 0.0 <= value <= 100.0:
            raise ValueError(f"{field_name} must be between 0 and 100.")

    @classmethod
    def _validate_config(cls, config: LACConfig) -> None:
        cls._validate_percent(config.speed_percent, "speed_percent")
        cls._validate_percent(config.accuracy_percent, "accuracy_percent")
        cls._validate_percent(config.retract_limit_percent, "retract_limit_percent")
        cls._validate_percent(config.extend_limit_percent, "extend_limit_percent")

    def resolve_target_percent(self, target: Union[float, int, str]) -> float:
        if isinstance(target, str):
            key = target.upper()
            if key not in self.POSITION_ALIASES:
                raise ValueError(f"Unknown position alias: {target}")
            return float(self.POSITION_ALIASES[key])

        if isinstance(target, (int, float)):
            target_percent = float(target)
            self._validate_percent(target_percent, "target_percent")
            return target_percent

        raise TypeError("Target must be a float, int, or string alias.")

    def _is_within_limits(self, target_adc: int) -> bool:
        return self.state.retract_limit_adc <= target_adc <= self.state.extend_limit_adc

    # -----------------------------------------------------------------
    # Context manager support
    # -----------------------------------------------------------------

    def __enter__(self) -> "LACController":
        connected = self.connect()
        if not connected:
            raise RuntimeError(f"Failed to connect to {self.name}.")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.disconnect()


# For standalone testing
if __name__ == "__main__":
    controller = LACController(name="LAC1")

    try:
        if controller.connect():
            controller.configure(
                speed_percent=50.0,
                accuracy_percent=99.6,
                retract_limit_percent=15.0,
                extend_limit_percent=85.0,
            )

            print("Current status:", controller.refresh_status())

            result = controller.move_to("MID")
            print(result)

            result = controller.move_to("WHITE_LIGHT")
            print(result)

            status = controller.get_status()
            print(status)
    finally:
        controller.disconnect()

