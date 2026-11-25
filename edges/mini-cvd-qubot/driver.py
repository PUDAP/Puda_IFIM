"""PUDA driver for the Mini CVD Qubot."""

from __future__ import annotations

import threading

from puda import command, machine_state, safety, tlm_stream

import qubot_lib as q
from pipette_core.service import PipetteService


class MiniCvdQubotDriver:
    """Controls Qubot GRBL motion and the rLine pipette end effector."""

    def __init__(self, port: str, baudrate: int = 115200, positions_file: str = "config/positions.csv", allow_raw_gcode: bool = False, device=None, *, pipette: PipetteService | None = None):
        self._port = port
        self._baudrate = baudrate
        self._positions = q.load_positions(positions_file)
        self._device = device or q.connect_qubot(port=port, baudrate=baudrate, home=False)
        self._pipette = pipette
        self._pipette_initialized = False
        self._allow_raw_gcode = allow_raw_gcode
        self._homed = False
        self._last_status: dict = {}
        self._lock = threading.RLock()

    def _require_device(self):
        if self._device is None:
            raise RuntimeError("Qubot is disconnected; restart the edge after checking the serial port")
        return self._device

    def _require_homed(self):
        if not self._homed:
            raise RuntimeError("Qubot has not been homed in this edge session")

    @machine_state
    def snapshot(self) -> dict:
        return {
            "connected": self._device is not None,
            "homed": self._homed,
            "status": self._last_status,
            "pipette_connected": bool(self._pipette and self._pipette.is_connected),
            "pipette_initialized": self._pipette_initialized,
        }

    @command
    def list_serial_ports(self) -> list[dict]:
        """List serial ports visible to this host."""
        return [{"device": p, "description": d, "hardware_id": h} for p, d, h in q.list_serial_ports()]

    @command
    def get_status(self) -> dict:
        """Read and parse the current GRBL state and machine position."""
        self._last_status = q.parse_status(q.get_status(self._require_device()))
        return self._last_status

    @tlm_stream(interval=2.0, name="status")
    def status_stream(self) -> dict | None:
        try:
            return self.get_status()
        except Exception:
            return None

    @command
    @safety(summary="Homes all Qubot axes and may move without a known position.", hazards=["collision", "pinch"], requires="The complete Qubot workspace must be clear.", forbidden_when="Do not home while a person is reaching into the workspace.", confirm=True)
    def home(self, timeout: float = 60.0) -> dict:
        """Home all axes and wait for GRBL to become idle."""
        with self._lock:
            status = q.home_qubot(self._require_device(), timeout=timeout)
            self._homed = True
            self._last_status = status or {}
        return self._last_status

    @command
    def set_absolute(self) -> str:
        """Select absolute positioning mode."""
        return q.set_absolute(self._require_device()) or ""

    @command
    def set_relative(self) -> str:
        """Select relative positioning mode."""
        return q.set_relative(self._require_device()) or ""

    @command
    @safety(summary="Rapidly moves one or more Qubot axes.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=True)
    def move_rapid(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G0 move in the current positioning mode."""
        self._require_homed()
        with self._lock:
            response = q.move_rapid(self._require_device(), x=x, y=y, z=z)
            status = q.wait_until_idle(self._device, timeout=timeout)
        return {"response": response or "", "status": status}

    @command
    @safety(summary="Moves one or more Qubot axes at a controlled feed rate.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=True)
    def move_linear(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G1 move in the current positioning mode."""
        self._require_homed()
        with self._lock:
            response = q.move_linear(self._require_device(), x=x, y=y, z=z, feed=feed)
            status = q.wait_until_idle(self._device, timeout=timeout)
        return {"response": response or "", "status": status}

    @command
    @safety(summary="Jogs Qubot axes immediately.", hazards=["collision", "pinch"], requires="The machine must be homed and remain under operator observation.", forbidden_when="Do not jog with an obstructed workspace.", confirm=True)
    def jog(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float = 100.0, relative: bool = True, timeout: float = 15.0) -> str:
        """Run one validated jog command."""
        self._require_homed()
        return q.jog_axes(self._require_device(), x=x, y=y, z=z, feed=feed, relative=relative, timeout=timeout) or ""

    @command
    def jog_cancel(self) -> bool:
        q.jog_cancel(self._require_device())
        return True

    @command
    def feed_hold(self) -> bool:
        q.feed_hold(self._require_device())
        return True

    @command
    def cycle_start(self) -> bool:
        q.cycle_start(self._require_device())
        return True

    @command
    def clear_alarm(self) -> str:
        return q.clear_alarm(self._require_device()) or ""

    @command
    @safety(summary="Resets the GRBL controller and invalidates position confidence.", hazards=["loss of position"], requires="No motion may be in progress unless reset is the required stop action.", forbidden_when="Do not resume motion until the machine has been re-homed.", confirm=True)
    def soft_reset(self) -> bool:
        q.soft_reset(self._require_device())
        self._homed = False
        return True

    @command
    @safety(summary="Moves Qubot through a three-segment approach to a taught position.", hazards=["collision", "pinch"], requires="The machine must be homed and taught positions must match current fixtures.", forbidden_when="Do not use after fixture changes without revalidation.", confirm=True)
    def go_to_configured_position(self, slot: str, well: str, z_safe: float = -50.0, timeout: float = 30.0) -> dict:
        """Move to a taught Slot and Well with a safe-Z approach."""
        self._require_homed()
        position = q.get_position(self._positions, slot, well)
        with self._lock:
            return q.go_to_configured_position(self._require_device(), x=position.x, y=position.y, z=position.z, z_safe=z_safe, timeout=timeout) or {}

    @command
    def get_settings(self) -> dict:
        return {str(k): v for k, v in q.get_settings(self._require_device()).items()}

    @command
    def query_setting(self, number: int) -> str:
        return q.query_setting(self._require_device(), number) or ""

    @command
    @safety(summary="Changes a persistent GRBL controller setting.", hazards=["configuration change", "unexpected motion"], requires="The setting number and value must be reviewed against the machine configuration.", forbidden_when="Do not change travel, direction, or homing settings during production.", confirm=True)
    def set_setting(self, number: int, value: float) -> str:
        return q.set_setting(self._require_device(), number, value) or ""

    @command
    def get_parser_state(self) -> str:
        return q.get_parser_state(self._require_device())

    @command
    def get_gcode_params(self) -> dict:
        return q.get_gcode_params(self._require_device())

    @command
    @safety(summary="Sends unrestricted G-code to Qubot.", hazards=["collision", "configuration change", "unexpected motion"], requires="ALLOW_RAW_GCODE must be enabled and the command independently reviewed.", forbidden_when="Never use raw G-code to bypass homing or travel-limit checks.", confirm=True)
    def send_gcode(self, line: str, timeout: float = 15.0) -> str:
        """Send raw G-code only when explicitly enabled in deployment configuration."""
        if not self._allow_raw_gcode:
            raise RuntimeError("raw G-code is disabled; set ALLOW_RAW_GCODE=true only for controlled diagnostics")
        return q.send_gcode(self._require_device(), line, timeout=timeout) or ""

    def _require_pipette(self, *, initialized: bool = False) -> PipetteService:
        if self._pipette is None:
            raise RuntimeError("pipette is disabled; configure PIPETTE_PORT")
        if initialized and not self._pipette_initialized:
            raise RuntimeError("Run pipette_initialize_zero before liquid handling")
        return self._pipette

    @command
    @safety(
        summary="Initializes the pipette piston zero position.",
        hazards=["mechanical motion"],
        requires="No pipette tip may be attached.",
        forbidden_when="Never initialize zero with a tip attached.",
        confirm=True,
    )
    def pipette_initialize_zero(self) -> bool:
        with self._lock:
            self._pipette_initialized = False
            self._require_pipette().initialize_zero()
            self._pipette_initialized = True
        return True

    @command
    @safety(summary="Moves the pipette piston inward.", hazards=["liquid aspiration"], requires="A tip and source vessel must be correctly positioned.", forbidden_when="Do not aspirate with an obstructed or dry tip unless the method requires it.", confirm=True)
    def pipette_aspirate_steps(self, steps: int) -> bool:
        with self._lock:
            self._require_pipette(initialized=True).aspirate_steps(steps)
        return True

    @command
    @safety(summary="Moves the pipette piston outward.", hazards=["liquid dispense"], requires="A destination vessel must be correctly positioned.", forbidden_when="Do not dispense outside a compatible destination.", confirm=True)
    def pipette_dispense_steps(self, steps: int) -> bool:
        with self._lock:
            self._require_pipette(initialized=True).dispense_steps(steps)
        return True

    @command
    def pipette_status(self) -> dict:
        pipette = self._require_pipette()
        status, message, ready = pipette.get_status_info()
        return {"status": status, "message": message, "ready": ready, "errors": pipette.get_errors(), "position": pipette.get_position()}

    @command
    def shutdown(self) -> bool:
        with self._lock:
            try:
                if self._pipette is not None and self._pipette.is_connected:
                    self._pipette.disconnect()
            finally:
                self._pipette_initialized = False
                if self._device is not None:
                    self._device.close()
                    self._device = None
        return True




