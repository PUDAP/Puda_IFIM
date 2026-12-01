"""PUDA driver for the Mini CVD powder dispenser."""

from __future__ import annotations

import threading

from puda import command, machine_state, safety, tlm_stream

from dispenser_core.models import DispenserConfig, PauseTime, VibrationLevel, VibrationTime
from dispenser_core.service import DispenserService


class MiniCvdDispenserDriver:
    """Controls the Mini CVD powder dispenser directly over its serial protocol."""

    def __init__(self, port: str, baudrate: int = 19200, timeout: float = 120.0, service=None):
        self._service = service or DispenserService(
            DispenserConfig(port=port, baudrate=baudrate, timeout=timeout)
        )
        self._lock = threading.RLock()
        self._last_status: dict = {}
        self._dose_progress = {"state": "idle", "requested_cycles": 0, "completed_cycles": 0}

    @machine_state
    def snapshot(self) -> dict:
        return {
            "connected": bool(self._service.is_connected),
            "last_status": self._last_status,
        }

    @command
    @safety(
        summary="Dispenses powder and can spill or overfill a vessel.",
        hazards=["powder release", "overfill"],
        requires="A compatible vessel must be positioned under the dispenser.",
        forbidden_when="Do not dose while the dispenser head or vessel area is obstructed.",
        confirm=True,
    )
    def dose(self, cycles: int) -> dict:
        """Request 1 to 99 powder cycles and report controller-confirmed completions."""
        if not 1 <= cycles <= 99:
            raise ValueError("cycles must be between 1 and 99")
        with self._lock, self._service.session():
            completed: list[int] = []
            self._dose_progress = {"state": "running", "requested_cycles": cycles, "completed_cycles": 0}

            def record_progress(cycle: int) -> None:
                completed.append(cycle)
                self._dose_progress = {**self._dose_progress, "completed_cycles": cycle}

            try:
                self._service.dose(cycles, record_progress)
            except Exception:
                self._dose_progress = {**self._dose_progress, "state": "failed"}
                raise
            state = "completed" if len(completed) == cycles else "unverified"
            self._dose_progress = {**self._dose_progress, "state": state}
            return {**self._dose_progress, "progress": completed}

    @tlm_stream(interval=0.5, name="dose_progress")
    def dose_progress_stream(self) -> dict:
        """Publish the latest dose progress without waiting for the serial session."""
        return dict(self._dose_progress)

    @command
    @safety(
        summary="Dispenses one powder cycle.",
        hazards=["powder release"],
        requires="A compatible vessel must be positioned under the dispenser.",
        forbidden_when="Do not dose while the dispenser head or vessel area is obstructed.",
        confirm=True,
    )
    def dose_once(self) -> bool:
        """Dose one powder cycle and wait for completion."""
        with self._lock, self._service.session():
            self._service.dose_once()
        return True

    @command
    def set_pause_time(self, seconds: int) -> bool:
        """Set the pause between cycles to 0 through 5 seconds."""
        if not 0 <= seconds <= 5:
            raise ValueError("seconds must be between 0 and 5")
        with self._lock, self._service.session():
            self._service.set_pause_time(PauseTime(0x30 + seconds))
        return True

    @command
    def set_vibration_level(self, level: int) -> bool:
        """Set vibration level from 0 through 4."""
        if not 0 <= level <= 4:
            raise ValueError("level must be between 0 and 4")
        with self._lock, self._service.session():
            self._service.set_vibration_level(VibrationLevel(0x71 + level))
        return True

    @command
    def set_vibration_time(self, seconds: int) -> bool:
        """Set vibration duration from 1 through 5 seconds."""
        if not 1 <= seconds <= 5:
            raise ValueError("seconds must be between 1 and 5")
        with self._lock, self._service.session():
            self._service.set_vibration_time(VibrationTime(0x80 + seconds))
        return True

    @command
    def get_status1(self) -> dict:
        """Read the dispenser configuration."""
        with self._lock, self._service.session():
            return self._read_status1()

    def _read_status1(self) -> dict:
        status1 = self._service.query_status1()
        return {
            "pause_time_seconds": status1.pause_time,
            "vibration_level": status1.vibration_level,
            "vibration_time_seconds": status1.vibration_time,
        }

    @command
    def get_status2(self) -> dict:
        """Read the product, firmware, and cumulative cycle count."""
        with self._lock, self._service.session():
            return self._read_status2()

    def _read_status2(self) -> dict:
        status2 = self._service.query_status2()
        return {
            "product_type": status2.product_type,
            "firmware_version": status2.firmware_version,
            "cycle_count": status2.cycle_number,
        }

    @command
    def get_status(self) -> dict:
        """Read dispenser configuration, firmware, and cumulative cycle count."""
        with self._lock, self._service.session():
            self._last_status = {**self._read_status1(), **self._read_status2()}
            return self._last_status

    @tlm_stream(interval=10.0, name="status")
    def status_stream(self) -> dict | None:
        """Publish dispenser status when the serial device is reachable."""
        try:
            return self.get_status()
        except Exception:
            return None

    @command
    def shutdown(self) -> bool:
        """Close an active serial session without issuing a hardware action."""
        with self._lock:
            self._service.disconnect()
        return True




