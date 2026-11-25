"""PUDA driver for the Mini CVD loader."""

from __future__ import annotations

import threading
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
        self._positions = load_positions(Path(positions_file))
        self._homed_axes: set[str] = set()
        self._lock = threading.RLock()
        if auto_connect:
            self.connect_all()

    @machine_state
    def snapshot(self) -> dict:
        return {
            "loader_connected": self._loader.is_connected,
            "homed_axes": sorted(self._homed_axes),
        }

    @command
    def connect_all(self) -> dict:
        """Open the loader serial connection."""
        self._loader.connect()
        return {"loader": "connected"}

    @command
    def get_status(self) -> dict:
        """Read the current GRBL loader status and position."""
        return self._loader.get_status()

    @tlm_stream(interval=2.0, name="loader")
    def loader_stream(self) -> dict | None:
        try:
            return self._loader.get_status()
        except Exception:
            return None

    @command
    @safety(
        summary="Homes a loader axis and may move without a previously known position.",
        hazards=["collision", "pinch"],
        requires="The selected axis travel path must be clear.",
        forbidden_when="Do not home while a person is reaching into the loader workspace.",
        confirm=True,
    )
    def home(self, axis: str) -> dict:
        """Home LEFT, RIGHT, or POWDER and wait until the loader is idle."""
        key = axis.strip().upper()
        with self._lock:
            response = self._loader.home_axis(key)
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
        key = self._require_homed(axis)
        with self._lock:
            response = self._loader.move_axis_absolute(key, position_mm, timeout=timeout)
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
        key = self._require_homed(axis)
        with self._lock:
            response = self._loader.move_axis_relative(key, delta_mm)
        return {"response": response, "status": self._loader.get_status()}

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
        self._require_homed(logical)
        position = get_position(self._positions, slot, physical)
        with self._lock:
            return go_to_configured_position(self._loader, axis=physical, value=position.value, timeout=timeout)

    @command
    def shutdown(self) -> bool:
        """Close all serial connections without issuing motion."""
        self._loader.disconnect()
        return True




