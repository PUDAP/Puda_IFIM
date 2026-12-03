"""PUDA driver for the left and right Mini CVD force sensors."""

from dataclasses import asdict
from threading import RLock
from typing import Literal

from puda import command, machine_state, tlm_stream

if __package__:
    from .force_sensor_core.service import ForceSensorService
else:
    from force_sensor_core.service import ForceSensorService

Side = Literal["LEFT", "RIGHT"]


class MiniCvdForceSensorDriver:
    def __init__(self, left: ForceSensorService, right: ForceSensorService):
        self._sensors = {"LEFT": left, "RIGHT": right}
        self._locks = {side: RLock() for side in self._sensors}
        self._last_errors = {side: "" for side in self._sensors}

    @machine_state
    def snapshot(self) -> dict:
        return {
            "left_connected": self._sensors["LEFT"].is_connected,
            "right_connected": self._sensors["RIGHT"].is_connected,
        }

    def _call_sensor(self, side: Side, operation: str):
        if side not in self._sensors:
            raise ValueError("side must be LEFT or RIGHT")
        with self._locks[side]:
            try:
                return getattr(self._sensors[side], operation)()
            except Exception as exc:
                self._last_errors[side] = str(exc)
                raise

    @command
    def connect(self, side: Side) -> bool:
        self._call_sensor(side, "connect")
        return True

    @command
    def disconnect(self, side: Side) -> bool:
        self._call_sensor(side, "disconnect")
        return True

    @command
    def read_force(self, side: Side) -> dict:
        """Read force in newtons (N), stability, alarm status, and error flags for one side."""
        snapshot = self._call_sensor(side, "read_snapshot")
        reading = asdict(snapshot)
        # The configured sensor service reports millinewtons.
        reading["force"] = snapshot.force / 1000
        return {"side": side, **reading, "unit": "N"}

    @command
    def read_stable(self, side: Side) -> bool:
        return self._call_sensor(side, "read_stable")

    @command
    def read_alarm_status(self, side: Side) -> int:
        return self._call_sensor(side, "read_alarm_status")

    @command
    def read_error_flags(self, side: Side) -> int:
        return self._call_sensor(side, "read_error_flags")

    @command
    def get_last_error(self, side: Side) -> str:
        """Return the last communication error recorded for the selected side."""
        if side not in self._sensors:
            raise ValueError("side must be LEFT or RIGHT")
        return self._last_errors[side]

    @tlm_stream(interval=1.0, name="force_left")
    def force_left_stream(self) -> dict:
        return self.read_force("LEFT")

    @tlm_stream(interval=1.0, name="force_right")
    def force_right_stream(self) -> dict:
        return self.read_force("RIGHT")
