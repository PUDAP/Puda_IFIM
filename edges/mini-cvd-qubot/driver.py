"""PUDA driver for the Mini CVD Qubot."""

from __future__ import annotations

import re
import threading
import time
from math import isfinite
from pathlib import Path
from typing import Any

from puda import command, machine_state, safety, tlm_stream

from labware import DEFAULT_LAYOUT_PATH, LABWARE_DIR, get_position, load_taught_positions
from qubot.end_effector import RLineModel
from qubot.end_effector.satorius import SatoriusController
from qubot.gantry import Frame, GrblHALController
from qubot.geometry import Position
from qubot.labware import Deck, get_available_labware
from serial.tools import list_ports


FRAME = Frame(
    axes=("X", "Y", "Z"),
    hardware_limits={"X": (0.0, 175.0), "Y": (-190.0, 0.0), "Z": (-125.0, 0.0)},
    expected_identity="[VER:1.1h.20190830:CUSTOM]",
    required_settings={
        13: 0.0, 20: 1.0, 21: 1.0, 22: 1.0, 23: 1.0,
        130: 175.0, 131: 190.0, 132: 125.0,
    },
)
SOFT_LIMITS = None

# Pipette
PIPETTE_MODEL = RLineModel.UL_5_200
Z_ORIGIN = Position(x=0, y=0, z=0)
TIP_LENGTH = 97  # Pipette tip length in mm


class MiniCvdGantry(GrblHALController):
    """Use raw bytes for GRBL realtime commands on the Mini CVD controller."""

    def _build_command(self, command: str, value: str | None = None) -> str:
        if command == "?":
            return command
        return super()._build_command(command, value)

    def _is_complete_unterminated_response(self, response: bytes) -> bool:
        return response.lstrip().startswith(b"<") and b">" in response

    def _is_expected_response(self, response: str) -> bool:
        return response.startswith("<") and response.endswith(">")

    def send_realtime(self, command: bytes) -> None:
        port = self._serial
        if port is None or not port.is_open:
            raise RuntimeError("GRBL serial port is not open")
        port.write(command)
        port.flush()


class MiniCvdQubotDriver:
    """Controls Qubot GRBL motion and the rLine pipette end effector."""

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        positions_file: str | Path = DEFAULT_LAYOUT_PATH,
        allow_raw_gcode: bool = False,
        *,
        home_on_startup: bool = False,
        pipette_port: str = "",
        pipette_baudrate: int = 9600,
        pipette_address: str = "1",
        pipette_enable_lrc: bool = False,
        pipette_timeout: float = 1.0,
    ):
        port = port.strip()
        pipette_port = pipette_port.strip()
        if pipette_port and pipette_port.casefold() == port.casefold():
            raise ValueError("QUBOT_PORT and PIPETTE_PORT must be distinct")
        if pipette_port and (pipette_address != "1" or pipette_enable_lrc):
            raise ValueError("The rLine driver requires PIPETTE_ADDRESS=1 and PIPETTE_ENABLE_LRC=false")
        self._deck = Deck.from_frame(FRAME, labware_paths=[LABWARE_DIR])
        self._positions = load_taught_positions(positions_file, FRAME, self._deck)
        self._gantry = MiniCvdGantry(port_name=port, baudrate=baudrate, timeout=5)
        self._pipette = (
            SatoriusController(
                port_name=pipette_port,
                baudrate=pipette_baudrate,
                timeout=pipette_timeout,
                model=PIPETTE_MODEL,
            )
            if pipette_port else None
        )
        self._pipette_initialized = False
        self._pipette_volume_steps = 0
        self._allow_raw_gcode = allow_raw_gcode
        self._homed = False
        self._absolute = True
        self._last_status: dict = {}
        self._lock = threading.RLock()

        try:
            self._gantry.connect()
            FRAME.apply_axis_limits(self._gantry, SOFT_LIMITS)
            self._verify_gantry_configuration()
            if self._pipette is not None:
                self._pipette.connect()
                resolution = self._pipette_read("DR")
                expected_resolution = int(self._pipette.spec.microliters_per_step * 1000)
                if int(resolution) != expected_resolution:
                    raise RuntimeError(f"Unexpected rLine resolution {resolution} nL/step")
            if home_on_startup:
                self.home()
        except BaseException:
            self.shutdown()
            raise

    def _verify_gantry_configuration(self) -> None:
        identity = self._gantry.get_info()
        if FRAME.expected_identity not in identity:
            raise RuntimeError(f"Unexpected Mini CVD gantry firmware: {identity!r}")
        settings = self.get_settings()
        mismatch = {
            key: settings.get(str(key)) for key, expected in FRAME.required_settings.items()
            if settings.get(str(key)) != expected
        }
        if mismatch:
            raise RuntimeError(f"Unexpected Mini CVD gantry settings: {mismatch}")

    def _require_homed(self):
        if not self._homed:
            raise RuntimeError("Qubot has not been homed in this edge session")

    def _checked(self, line: str, timeout: float = 15.0) -> str:
        response = self._gantry.execute(line, timeout=timeout)
        lines = response.splitlines()
        if (
            not lines
            or lines[-1].strip().lower() != "ok"
            or any(part.strip().lower().startswith(("error", "alarm")) for part in lines)
        ):
            self._homed = False
            raise RuntimeError(f"GRBL rejected {line}: {response}")
        return response

    def _wait_idle(self, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            status = self._read_status(min(remaining, 2.0))
            if status["state"] == "Idle":
                return status
            if status["state"] in {"Alarm", "Door"}:
                raise RuntimeError(f"GRBL is in {status['state']} state")
            time.sleep(0.05)
        raise TimeoutError("Timed out waiting for the gantry to become idle")

    def _read_status(self, timeout: float = 2.0) -> dict:
        response = self._gantry.execute("?", timeout=timeout)
        match = re.search(r"<[^<>]+>", response)
        if match is None:
            raise RuntimeError(f"Invalid GRBL status: {response!r}")
        self._last_status = parse_status(match.group())
        if self._last_status["state"] == "Alarm":
            self._homed = False
        return self._last_status

    def _axis_words(self, coordinates, *, relative: bool, position: Position | None = None) -> list[str]:
        if relative and position is None:
            raise ValueError("Relative moves require a current machine position")
        words = []
        for axis, value in zip(FRAME.axes, coordinates):
            if value is None:
                continue
            low, high = FRAME.hardware_limits[axis]
            target = value + position[axis] if relative else value
            if not isfinite(target) or not low <= target <= high:
                raise ValueError(f"{axis} target {target} is outside [{low}, {high}] mm")
            words.append(f"{axis}{value:.9f}")
        if not words:
            raise ValueError("Specify at least one axis")
        return words

    def _machine_position(self, timeout: float) -> Position:
        return self._position_from_status(self._wait_idle(timeout))

    @staticmethod
    def _position_from_status(status: dict) -> Position:
        position = status.get("MPos")
        if not isinstance(position, list) or len(position) != 3 or not all(map(isfinite, position)):
            raise RuntimeError("GRBL did not report a valid machine position")
        return Position(*position)

    @staticmethod
    def _feed_word(feed: float) -> str:
        if not isfinite(feed) or feed <= 0:
            raise ValueError("Feed must be positive and finite")
        return f"F{feed:.9f}"

    def _move(self, kind: str, x, y, z, feed, timeout: float, *, relative: bool | None = None) -> dict:
        with self._lock:
            self._require_homed()
            position = self._machine_position(timeout)
            if relative is None:
                relative = not self._absolute
            axes = self._axis_words((x, y, z), relative=relative, position=position)
            words = ["G91 G21" if relative else "G90 G21 G53", kind, *axes]
            if feed is not None:
                words.append(self._feed_word(feed))
            response = self._checked(" ".join(words), timeout)
            self._absolute = not relative
            return {"response": response, "status": self._wait_idle(timeout)}

    @machine_state
    def snapshot(self) -> dict:
        return {
            "connected": self._gantry.is_connected,
            "homed": self._homed,
            "status": self._last_status,
            "pipette_connected": bool(self._pipette and self._pipette.is_connected),
            "pipette_initialized": self._pipette_initialized,
        }

    @command
    def list_serial_ports(self) -> list[dict]:
        """List serial ports visible to this host."""
        return [{"device": port.device, "description": port.description, "hardware_id": port.hwid}
                for port in list_ports.comports()]

    @command
    def get_status(self) -> dict:
        """Read and parse the current GRBL state and machine position."""
        with self._lock:
            return self._read_status()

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
            self._homed = False
            self._verify_gantry_configuration()
            self._checked("$H", timeout)
            status = self._wait_idle(timeout)
            self._homed = True
            return status

    @command
    def set_absolute(self) -> str:
        """Select absolute positioning mode."""
        with self._lock:
            response = self._checked("G90")
            self._absolute = True
            return response

    @command
    def set_relative(self) -> str:
        """Select relative positioning mode."""
        with self._lock:
            response = self._checked("G91")
            self._absolute = False
            return response

    @command
    @safety(summary="Rapidly moves one or more Qubot axes.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=True)
    def move_rapid(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G0 move in the current positioning mode."""
        return self._move("G0", x, y, z, None, timeout)

    @command
    @safety(summary="Moves one or more Qubot axes at a controlled feed rate.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=True)
    def move_linear(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G1 move in the current positioning mode."""
        return self._move("G1", x, y, z, feed, timeout)

    @command
    @safety(summary="Moves the Qubot to absolute machine coordinates.", hazards=["collision", "pinch"], requires="The gantry must be homed and the full target path clear.", forbidden_when="Do not move through occupied space or outside validated travel.", confirm=True)
    def move_absolute(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Move to XYZ machine coordinates in millimetres and return the final position."""
        result = self._move("G0", x, y, z, None, timeout, relative=False)
        return self._position_from_status(result["status"]).to_dict()

    @command
    @safety(summary="Moves the Qubot by an offset from its current position.", hazards=["collision", "pinch"], requires="The gantry must be homed and the full target path clear.", forbidden_when="Do not move through occupied space or outside validated travel.", confirm=True)
    def move_relative(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Move by XYZ offsets in millimetres and return the final machine position."""
        result = self._move("G0", x, y, z, None, timeout, relative=True)
        return self._position_from_status(result["status"]).to_dict()

    @command
    @safety(summary="Jogs Qubot axes immediately.", hazards=["collision", "pinch"], requires="The machine must be homed and remain under operator observation.", forbidden_when="Do not jog with an obstructed workspace.", confirm=True)
    def jog(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float = 100.0, relative: bool = True, timeout: float = 15.0) -> str:
        """Run one validated jog command."""
        with self._lock:
            self._require_homed()
            position = self._machine_position(timeout)
            axes = self._axis_words((x, y, z), relative=relative, position=position)
            mode = "G91 G21" if relative else "G90 G21 G53"
            return self._checked(" ".join([f"$J={mode}", *axes, self._feed_word(feed)]), timeout)

    @command
    def jog_cancel(self) -> bool:
        self._gantry.send_realtime(b"\x85")
        return True

    @command
    def feed_hold(self) -> bool:
        self._gantry.halt()
        return True

    @command
    def estop(self) -> bool:
        """Feed-hold the gantry immediately. The pipette has a separate controller."""
        return self.feed_hold()

    @command
    def cycle_start(self) -> bool:
        self._gantry.send_realtime(b"~")
        return True

    @command
    def clear_alarm(self) -> str:
        with self._lock:
            self._homed = False
            return self._checked("$X")

    @command
    @safety(summary="Resets the GRBL controller and invalidates position confidence.", hazards=["loss of position"], requires="No motion may be in progress unless reset is the required stop action.", forbidden_when="Do not resume motion until the machine has been re-homed.", confirm=True)
    def soft_reset(self) -> bool:
        self._homed = False
        self._absolute = True
        self._gantry.send_realtime(b"\x18")
        return True

    @command
    def list_labware(self) -> dict:
        """List labware definitions available to the edge and their well labels."""
        return get_available_labware([LABWARE_DIR])

    @command
    def get_deck(self) -> dict:
        """Report the calibrated deck's loaded definitions, keyed by deck slot."""
        return self._deck.to_dict()

    @command
    def get_position(self) -> dict:
        """Read the controller's current machine coordinates in millimetres."""
        return self._position_from_status(self.get_status()).to_dict()

    @command
    def get_labware_position(self, slot: str, well: str) -> dict:
        """Resolve a taught slot and well to XYZ machine coordinates in millimetres."""
        position = get_position(self._positions, slot, well)
        return {"x": position.x, "y": position.y, "z": position.z}

    @command
    @safety(summary="Moves Qubot through a three-segment approach to a taught position.", hazards=["collision", "pinch"], requires="The machine must be homed and taught positions must match current fixtures.", forbidden_when="Do not use after fixture changes without revalidation.", confirm=True)
    def go_to_configured_position(self, slot: str, well: str, z_safe: float = -50.0, timeout: float = 30.0) -> dict:
        """Move to a taught Slot and Well with a safe-Z approach."""
        position = get_position(self._positions, slot, well)
        with self._lock:
            self._require_homed()
            segments = [
                self._axis_words((None, None, z_safe), relative=False),
                self._axis_words((position.x, position.y, None), relative=False),
                self._axis_words((None, None, position.z), relative=False),
            ]
            self._wait_idle(timeout)
            for axes in segments:
                self._checked(" ".join(["G90 G21 G53 G0", *axes]), timeout)
                self._absolute = True
                status = self._wait_idle(timeout)
            return status

    @command
    def get_settings(self) -> dict:
        with self._lock:
            return {
                key: float(value)
                for key, value in re.findall(r"^\$(\d+)=([^\s]+)", self._checked("$$"), re.M)
            }

    @command
    def query_setting(self, number: int) -> str:
        with self._lock:
            return self._checked(f"${number}")

    @command
    @safety(summary="Changes a persistent GRBL controller setting.", hazards=["configuration change", "unexpected motion"], requires="The setting number and value must be reviewed against the machine configuration.", forbidden_when="Do not change travel, direction, or homing settings during production.", confirm=True)
    def set_setting(self, number: int, value: float) -> str:
        with self._lock:
            self._homed = False
            return self._checked(f"${number}={value}")

    @command
    def get_parser_state(self) -> str:
        with self._lock:
            response = self._checked("$G")
            match = re.search(r"\[GC:([^\]]*)\]", response)
            return match.group(1) if match else ""

    @command
    def get_gcode_params(self) -> dict:
        with self._lock:
            return parse_gcode_params(self._checked("$#"))

    @command
    @safety(summary="Sends unrestricted G-code to Qubot.", hazards=["collision", "configuration change", "unexpected motion"], requires="ALLOW_RAW_GCODE must be enabled and the command independently reviewed.", forbidden_when="Never use raw G-code to bypass homing or travel-limit checks.", confirm=True)
    def send_gcode(self, line: str, timeout: float = 15.0) -> str:
        """Send raw G-code only when explicitly enabled in deployment configuration."""
        if not self._allow_raw_gcode:
            raise RuntimeError("raw G-code is disabled; set ALLOW_RAW_GCODE=true only for controlled diagnostics")
        with self._lock:
            self._homed = False
            return self._checked(line, timeout)

    def _require_pipette(self, *, initialized: bool = False) -> SatoriusController:
        if self._pipette is None:
            raise RuntimeError("pipette is disabled; configure PIPETTE_PORT")
        if initialized and not self._pipette_initialized:
            raise RuntimeError("Run pipette_initialize_zero before liquid handling")
        return self._pipette

    def _pipette_read(self, command: str) -> str:
        response = self._require_pipette().execute(command)
        match = re.fullmatch(rf"\x01?1{command.lower()}(\d+)", response, re.I)
        if match is None:
            raise RuntimeError(f"Invalid rLine {command} response: {response!r}")
        return match.group(1)

    def _pipette_drive(self, command: str, steps: int | None = None) -> None:
        pipette = self._require_pipette()
        response = pipette.execute(command, value=str(steps) if steps is not None else None)
        if response.lower().lstrip("\x01") != "1ok":
            raise RuntimeError(f"Invalid rLine {command} acknowledgement: {response!r}")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            status = int(self._pipette_read("DS"))
            if status == 0:
                return
            if status & 8:
                raise RuntimeError(f"rLine {command} failed with error flags {self._pipette_read('DE')}")
            time.sleep(0.1)
        raise TimeoutError(f"rLine {command} did not finish")

    def _pipette_transfer(self, command: str, steps: int) -> bool:
        with self._lock:
            pipette = self._require_pipette(initialized=True)
            if steps < 2:
                raise ValueError("Pipette transfer requires at least two steps")
            capacity = int(pipette.spec.maximum_volume_ul / pipette.spec.microliters_per_step)
            delta = steps if command == "RI" else -steps
            resulting_steps = self._pipette_volume_steps + delta
            if not 0 <= resulting_steps <= capacity:
                raise ValueError("Transfer exceeds rLine capacity or tracked contents")
            try:
                self._pipette_drive(command, steps)
            except BaseException:
                self._pipette_initialized = False
                raise
            self._pipette_volume_steps = resulting_steps
        return True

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
            self._pipette_drive("RZ")
            errors = int(self._pipette_read("DE"))
            if errors:
                raise RuntimeError(f"rLine initialization failed with error flags {errors}")
            self._pipette_volume_steps = 0
            self._pipette_initialized = True
        return True

    @command
    @safety(summary="Moves the pipette piston inward.", hazards=["liquid aspiration"], requires="A tip and source vessel must be correctly positioned.", forbidden_when="Do not aspirate with an obstructed or dry tip unless the method requires it.", confirm=True)
    def pipette_aspirate_steps(self, steps: int) -> bool:
        return self._pipette_transfer("RI", steps)

    @command
    @safety(summary="Moves the pipette piston outward.", hazards=["liquid dispense"], requires="A destination vessel must be correctly positioned.", forbidden_when="Do not dispense outside a compatible destination.", confirm=True)
    def pipette_dispense_steps(self, steps: int) -> bool:
        return self._pipette_transfer("RO", steps)

    @command
    def pipette_status(self) -> dict:
        with self._lock:
            pipette = self._require_pipette()
            status = int(self._pipette_read("DS"))
            errors = int(self._pipette_read("DE"))
            return {
                "status": status,
                "message": self._pipette_status_message(status),
                "ready": status == 0,
                "errors": errors,
                "position": pipette.get_position(),
                "model": pipette.get_model(),
                "microliters_per_step": pipette.spec.microliters_per_step,
            }

    @staticmethod
    def _pipette_status_message(status: int) -> str:
        if status == 0:
            return "normal, ready for next command"
        flags = {
            1: "braking",
            2: "command received / running",
            4: "drive busy",
            8: "general error — query DE for details",
        }
        messages = [message for bit, message in flags.items() if status & bit]
        if unknown := status & ~0x0F:
            messages.append(f"unknown bits 0x{unknown:02X}")
        return ", ".join(messages)

    @command
    def shutdown(self) -> bool:
        with self._lock:
            self._pipette_initialized = False
            self._homed = False
            try:
                if self._pipette is not None and self._pipette.is_connected:
                    self._pipette.disconnect()
            finally:
                if self._gantry.is_connected:
                    self._gantry.disconnect()
        return True


def parse_status(report: str) -> dict[str, Any]:
    """Parse a GRBL status report string into a dict.

    Example::

        >>> parse_status("<Idle|MPos:0.000,0.000,0.000|FS:0,0>")
        {'raw': '<Idle|MPos:0.000,0.000,0.000|FS:0,0>',
         'state_full': 'Idle',
         'state': 'Idle',
         'MPos': [0.0, 0.0, 0.0],
         'FS': [0.0, 0.0]}

    The first ``|``-separated field after ``<`` is the controller state
    (``Idle``, ``Run``, ``Hold``, ``Jog``, ``Alarm``, ``Door``, ``Check``,
    ``Home``, ``Sleep``). Any sub-code such as ``Hold:0`` is preserved in
    ``state_full`` while ``state`` keeps only the part before the colon.

    Subsequent fields are ``Key:val,val,...`` pairs. Numeric CSV values are
    parsed to a list of floats when possible (e.g. ``MPos:1.0,2.0,3.0`` ->
    ``[1.0, 2.0, 3.0]``); otherwise the raw string is kept.

    If ``report`` does not match the ``<...>`` shape the function returns
    ``{"state": "Unknown", "raw": report}`` rather than raising.
    """
    result: dict[str, Any] = {"raw": report}
    text = report.strip()
    if not (text.startswith("<") and text.endswith(">")):
        result["state"] = "Unknown"
        return result

    inner = text[1:-1]
    fields = inner.split("|")
    if not fields or not fields[0]:
        result["state"] = "Unknown"
        return result

    state_full = fields[0]
    result["state_full"] = state_full
    result["state"] = state_full.split(":", 1)[0]

    for field in fields[1:]:
        if ":" not in field:
            continue
        key, _, value = field.partition(":")
        parts = value.split(",")
        try:
            result[key] = [float(v) for v in parts]
        except ValueError:
            result[key] = value
    return result


def parse_gcode_params(response: str) -> dict[str, Any]:
    """Parse a GRBL parameter report."""
    result: dict[str, Any] = {}
    for raw_line in response.splitlines():
        line = raw_line.strip()
        if not (line.startswith("[") and line.endswith("]")):
            continue
        inner = line[1:-1]
        key, _, value = inner.partition(":")
        if not key:
            continue
        if key == "PRB":
            pos_part, _, flag = value.rpartition(":")
            try:
                pos = [float(v) for v in pos_part.split(",")]
            except ValueError:
                pos = pos_part
            result[key] = {"pos": pos, "success": flag == "1"}
            continue
        try:
            result[key] = [float(v) for v in value.split(",")]
        except ValueError:
            result[key] = value
    return result
