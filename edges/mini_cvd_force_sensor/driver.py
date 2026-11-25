"""PUDA driver for the left and right Mini CVD force sensors."""

from dataclasses import asdict
from typing import Literal

from puda import command, machine_state, tlm_stream

from force_sensor_core.service import ForceSensorService


class MiniCvdForceSensorDriver:
    def __init__(self, left: ForceSensorService, right: ForceSensorService):
        self._sensors = {"LEFT": left, "RIGHT": right}

    @machine_state
    def snapshot(self) -> dict:
        return {
            "left_connected": self._sensors["LEFT"].is_connected,
            "right_connected": self._sensors["RIGHT"].is_connected,
        }

    @command
    def read_force(self, side: Literal["LEFT", "RIGHT"]) -> dict:
        """Read force, stability, alarm status, and error flags for one side."""
        if side not in self._sensors:
            raise ValueError("side must be LEFT or RIGHT")
        return {"side": side, **asdict(self._sensors[side].read_snapshot())}

    @tlm_stream(interval=1.0, name="force_left")
    def force_left_stream(self) -> dict:
        return self.read_force("LEFT")

    @tlm_stream(interval=1.0, name="force_right")
    def force_right_stream(self) -> dict:
        return self.read_force("RIGHT")
