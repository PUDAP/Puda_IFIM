"""PUDA driver for the Mini CVD loader."""

from __future__ import annotations

import math
import threading
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from puda import command, machine_state, safety, tlm_stream

from loaderforce_core.models.config import LoaderConfig
from loaderforce_core.positions import get_position, go_to_configured_position, load_positions
from loaderforce_core.services.loader_service import LoaderService


class MiniCvdLoaderDriver:
    """Controls the Mini CVD loader directly."""

    def __init__(
        self,
        loader_port: str,
        positions_file: str,
        loader=None,
        force_left=None,
        force_right=None,
        auto_connect: bool = True,
    ):
        self._loader = loader or LoaderService(LoaderConfig(port=loader_port))
        self._force_sensors = {"LEFT": force_left, "RIGHT": force_right}
        self._positions = load_positions(Path(positions_file))
        self._homed_axes: set[str] = set()
        self._lock = threading.RLock()
        self._last_response = ""
        self._last_error = ""
        if auto_connect:
            self.connect_all()

    @machine_state
    def snapshot(self) -> dict:
        return {
            "loader_connected": self._loader.is_connected,
            "homed_axes": sorted(self._homed_axes),
            "feedrate": self._loader.feedrate,
            "last_response": self._last_response,
            "last_error": self._last_error,
        }

    @contextmanager
    def _operation(self):
        with self._lock:
            try:
                yield
            except Exception as exc:
                self._last_error = str(exc)
                raise

    @command
    def connect(self) -> dict:
        """Open the loader serial connection."""
        with self._operation():
            if not self._loader.is_connected:
                self._homed_axes.clear()
            self._loader.connect()
        return {"loader": "connected"}

    @command
    def connect_all(self) -> dict:
        """Open the loader serial connection."""
        return self.connect()

    @command
    def get_status(self) -> dict:
        """Read the current GRBL loader status and position."""
        with self._operation():
            status = self._loader.get_status()
            self._last_response = status.get("raw", "")
            return status

    @tlm_stream(interval=2.0, name="loader")
    def loader_stream(self) -> dict | None:
        try:
            return self._loader.get_status()
        except Exception:
            return None

    @command
    def wait_until_idle(self, poll_interval: float = 0.1, timeout: float = 60.0) -> dict:
        with self._operation():
            status = self._loader.wait_until_idle(poll_interval=poll_interval, timeout=timeout)
            self._last_response = status.get("raw", "")
            return status

    @command
    def set_absolute_mode(self) -> str:
        with self._operation():
            self._last_response = self._loader.set_absolute_mode()
            return self._last_response

    @command
    def set_relative_mode(self) -> str:
        with self._operation():
            self._last_response = self._loader.set_relative_mode()
            return self._last_response

    @command
    def get_configured_positions(self) -> list[dict[str, str | float]]:
        """List the taught slot and axis positions loaded from CSV."""
        return [asdict(position) for position in self._positions.values()]

    @command
    @safety(
        summary="Homes a loader axis and may move without a previously known position.",
        hazards=["collision", "pinch"],
        requires="The selected axis travel path must be clear.",
        forbidden_when="Do not home while a person is reaching into the loader workspace.",
        confirm=True,
    )
    def home(self, axis: str) -> dict:
        """Home LEFT or RIGHT and wait for idle. POWDER (Y) homing is skipped."""
        key = axis.strip().upper()
        with self._operation():
            if key == "POWDER":
                self._last_response = "POWDER (Y) homing skipped"
                return {"response": self._last_response, "status": {"state": "skipped"}}
            response = self._loader.home_axis(key)
            self._last_response = response
            status = self._loader.wait_until_idle(timeout=600.0)
            self._homed_axes.add(key)
        return {"response": response, "status": status}

    def _require_homed(self, axis: str) -> str:
        key = axis.strip().upper()
        if key not in self._homed_axes:
            raise RuntimeError(f"axis {key} is not homed in this edge session")
        return key

    @command
    def set_feedrate(self, feedrate: float) -> bool:
        """Set the feedrate used for normal loader moves."""
        with self._operation():
            self._loader.set_feedrate(feedrate)
        return True

    @command
    @safety(
        summary="Moves one loader axis to an absolute coordinate.",
        hazards=["collision", "pinch"],
        requires="The axis must be homed and the full travel path must be clear.",
        forbidden_when="Do not move while a person is reaching into the loader workspace.",
        confirm=True,
    )
    def move_absolute(self, axis: str, position_mm: float, timeout: float = 60.0) -> dict:
        """Move a homed loader axis to an absolute position in millimetres."""
        with self._operation():
            key = self._require_homed(axis)
            response = self._loader.move_axis_absolute(key, position_mm, timeout=timeout)
            self._last_response = response
            return {"response": response, "status": self._loader.get_status()}

    @command
    @safety(
        summary="Moves one loader axis by a relative distance.",
        hazards=["collision", "pinch"],
        requires="The axis must be homed and the resulting position must be safe.",
        forbidden_when="Do not move while a person is reaching into the loader workspace.",
        confirm=True,
    )
    def move_relative(self, axis: str, delta_mm: float) -> dict:
        """Move a homed loader axis by a relative distance in millimetres."""
        with self._operation():
            key = self._require_homed(axis)
            response = self._loader.move_axis_relative(key, delta_mm)
            self._last_response = response
            return {"response": response, "status": self._loader.get_status()}

    @command
    @safety(
        summary="Pushes a homed loader axis at a specified feedrate.",
        hazards=["collision", "pinch", "sample damage"],
        requires="Verify the target, feedrate, and full travel path.",
        confirm=True,
    )
    def push_controlled(self, axis: str, position_mm: float, feedrate: float) -> str:
        with self._operation():
            key = self._require_homed(axis)
            if not math.isfinite(position_mm) or not math.isfinite(feedrate) or feedrate <= 0:
                raise ValueError("position must be finite and feedrate must be finite and positive")
            self._last_response = self._loader.push_axis_controlled(key, position_mm, feedrate)
            return self._last_response

    @command
    @safety(
        summary="Moves a homed loader axis while monitoring its local force sensor.",
        hazards=["collision", "pinch", "sample damage"],
        requires="Verify the force sensor, threshold, feedrate, and full travel path.",
        confirm=True,
    )
    def move_until_force(
        self, axis: str, target_position_mm: float, feedrate: float,
        force_threshold: float, poll_interval: float = 0.1, timeout: float = 60.0,
    ) -> dict:
        with self._operation():
            key = self._require_homed(axis)
            sensor = self._force_sensors.get(key)
            if sensor is None or not sensor.is_connected:
                raise RuntimeError(f"{key} requires a connected local force sensor")
            values = (feedrate, force_threshold, poll_interval, timeout)
            if not math.isfinite(target_position_mm) or any(
                not math.isfinite(value) or value <= 0 for value in values
            ):
                raise ValueError("target must be finite and all motion limits must be finite and positive")

            def read_force() -> float:
                force = sensor.read_force()
                if not math.isfinite(force):
                    raise RuntimeError(f"{key} force sensor returned a non-finite reading")
                return force

            if abs(read_force()) >= force_threshold:
                raise RuntimeError(f"{key} force threshold already reached before motion")
            try:
                result = self._loader.move_until_force(
                    key, target_position_mm, feedrate, force_threshold, read_force,
                    poll_interval=poll_interval, timeout=timeout,
                )
            except Exception as exc:
                self._homed_axes.clear()
                try:
                    self._loader.feed_hold()
                except Exception as hold_error:
                    raise RuntimeError(f"Force-controlled move failed: {exc}; feed hold failed: {hold_error}") from exc
                raise
            if result["stop_reason"] == "ForceThreshold":
                self._homed_axes.clear()
            self._last_response = result["status"].get("raw", "")
            return result

    @command
    @safety(
        summary="Moves a loader axis to a taught deployment coordinate.",
        hazards=["collision", "pinch"],
        requires="The axis must be homed and the taught position must match current labware.",
        forbidden_when="Do not use after labware or fixture changes without revalidation.",
        confirm=True,
    )
    def go_to_configured_position(self, slot: str, axis: str, timeout: float = 60.0) -> dict:
        """Move to a named Slot and physical X, Y, or Z coordinate."""
        physical = axis.strip().upper()
        logical = {"X": "LEFT", "Y": "POWDER", "Z": "RIGHT"}.get(physical)
        if logical is None:
            raise ValueError("axis must be X, Y, or Z")
        with self._operation():
            self._require_homed(logical)
            position = get_position(self._positions, slot, physical)
            status = go_to_configured_position(self._loader, axis=physical, value=position.value, timeout=timeout)
            self._last_response = status.get("raw", "")
            return status

    @command
    def disconnect(self) -> bool:
        """Close the loader connection and invalidate the homing state."""
        with self._operation():
            self._homed_axes.clear()
            self._loader.disconnect()
        return True

    @command
    def shutdown(self) -> bool:
        """Close all serial connections without issuing motion."""
        return self.disconnect()




