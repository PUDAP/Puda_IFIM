"""PUDA driver for the Mini CVD Qubot."""

from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from math import isfinite, isnan
from pathlib import Path
from typing import Any

from puda import command, machine_state, safety, tlm_stream

from grbl_transport import MiniCvdGantry, parse_status
from labware import DEFAULT_LAYOUT_PATH, LABWARE_DIR, get_position, load_taught_positions
from qubot.end_effector import RLineModel
from qubot.end_effector.satorius import SatoriusController
from qubot.gantry import Frame
from qubot.geometry import Position
from qubot.labware import Deck, get_available_labware
from serial import SerialException
from serial.tools import list_ports


FRAME = Frame(
    axes=("X", "Y", "Z"),
    hardware_limits={"X": (0.0, 175.0), "Y": (-190.0, 0.0), "Z": (-125.0, 0.0)},
    expected_identity="[VER:1.1h.20190830:CUSTOM]",
    # Hard limits ($21) are configured on the controller and left unchanged.
    required_settings={
        13: 0.0, 20: 1.0, 22: 1.0, 23: 1.0,
        130: 175.0, 131: 190.0, 132: 125.0,
    },
)
SOFT_LIMITS = None
DEFAULT_Z_CLEARANCE = -10.0
STATUS_READ_BUDGET = 4.0
STREAM_PAIR_WINDOW = 0.1

# Pipette
PIPETTE_MODEL = RLineModel.UL_5_200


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
        rapid_half_speed: bool = False,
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
        self._port = port
        self._baudrate = baudrate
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
        self._pipette_volume_known = False
        self._pipette_volume_steps = 0
        self._pipette_last_error = ""
        self._allow_raw_gcode = allow_raw_gcode
        self._rapid_half_speed = rapid_half_speed
        self._homed = False
        self._absolute = True
        self._last_status: dict = {}
        self._stream_pair: tuple[str, float, int, dict] | None = None
        self._lock = threading.RLock()
        self._override_lock = threading.Lock()

        try:
            self._connect_gantry()
            if self._pipette is not None:
                self.pipette_connect()
            if home_on_startup:
                self.home()
        except BaseException:
            self.shutdown()
            raise

    def _connect_gantry(self) -> None:
        self._homed = False
        self._absolute = True
        self._last_status = {}
        self._stream_pair = None
        self._gantry.connect()
        try:
            FRAME.apply_axis_limits(self._gantry, SOFT_LIMITS)
            self._verify_gantry_configuration()
            if self._rapid_half_speed:
                self.rapid_override_half()
        except Exception:
            self._gantry.disconnect()
            raise

    @command
    def connect(self, port: str = "", baudrate: int | None = None, home: bool = False) -> bool:
        """Reconnect to the gantry using its deployment serial settings."""
        if port and port.strip().casefold() != self._port.casefold():
            raise ValueError("port must match the configured QUBOT_PORT")
        if baudrate is not None and baudrate != self._baudrate:
            raise ValueError("baudrate must match the configured QUBOT_BAUDRATE")
        with self._lock:
            if not self._gantry.is_connected:
                self._connect_gantry()
            elif self._gantry.recovery_reason:
                raise SerialException(f"GRBL recovery required: {self._gantry.recovery_reason}")
            if home:
                self.home()
        return True

    @command
    def disconnect(self) -> bool:
        """Close the gantry connection while keeping the pipette connected."""
        with self._lock:
            if self._gantry.is_connected:
                if not self._gantry.recovery_reason:
                    try:
                        self._wait_idle(15.0, allow_alarm=True)
                    except (SerialException, TimeoutError):
                        # A latched fault blocks status reads until the port is reopened.
                        if not self._gantry.recovery_reason:
                            raise
                self._gantry.disconnect()
            self._homed = False
            self._last_status = {}
            self._stream_pair = None
        return True

    def _verify_gantry_configuration(self) -> None:
        try:
            identity = self._gantry.get_info()
        except (SerialException, TimeoutError) as exc:
            self._mark_status_unknown(exc)
            raise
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
        try:
            response = self._gantry.execute(line, timeout=timeout)
        except (SerialException, TimeoutError) as exc:
            # An acknowledged motion outcome cannot be assumed after a lost reply.
            self._mark_status_unknown(exc)
            raise
        lines = response.splitlines()
        if (
            not lines
            or lines[-1].strip().lower() != "ok"
            or any(part.strip().lower().startswith(("error", "alarm")) for part in lines)
        ):
            self._homed = False
            raise RuntimeError(f"GRBL rejected {line}: {response}")
        return response

    def _wait_idle(self, timeout: float, poll_interval: float = 0.05, *, allow_alarm: bool = False) -> dict:
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            status = self._read_status(min(remaining, STATUS_READ_BUDGET))
            if status["state"] == "Idle" or (allow_alarm and status["state"] == "Alarm"):
                return status
            if status["state"] in {"Alarm", "Door"}:
                raise RuntimeError(f"GRBL is in {status['state']} state")
            time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))
        raise TimeoutError("Timed out waiting for the gantry to become idle")

    @command
    def wait_until_idle(self, poll_interval: float = 0.05, timeout: float = 30.0) -> dict:
        if not all(isfinite(value) and value > 0 for value in (poll_interval, timeout)):
            raise ValueError("poll_interval and timeout must be finite and positive")
        with self._lock:
            return self._wait_idle(timeout, poll_interval)

    def _mark_status_unknown(self, exc: Exception) -> None:
        self._homed = False
        self._stream_pair = None
        self._last_status = {"state": "Unknown", "error": self._gantry.recovery_reason or str(exc)}
        if self._gantry.fault_at:
            self._last_status.update(fault_at=self._gantry.fault_at, recovery_required=True)

    def _read_status(self, timeout: float = STATUS_READ_BUDGET, *, telemetry: bool = False) -> dict:
        try:
            timeout = min(timeout, STATUS_READ_BUDGET)
            previous = self._last_status
            position = previous.get("MPos")
            if (telemetry and previous.get("state_full") == "Idle" and not previous.get("Pn")
                    and previous.get("FS") == [0, 0] and isinstance(position, list)
                    and len(position) == 3 and all(map(isfinite, position))):
                response = self._gantry.poll_idle_status(position, timeout)
            else:
                response = self._gantry.execute("?", timeout=timeout)
            if not re.fullmatch(r"<[^<>]+>", response):
                raise RuntimeError(f"Invalid GRBL status: {response!r}")
            status = parse_status(response)
            self._last_status = status
            if status["state"] == "Alarm":
                self._homed = False
            return status
        except (SerialException, TimeoutError, RuntimeError, ValueError) as exc:
            self._mark_status_unknown(exc)
            raise

    def _axis_words(self, coordinates, *, relative: bool, position: Position | None = None) -> list[str]:
        if relative and position is None:
            raise ValueError("Relative moves require a current machine position")
        words = []
        for axis, value in zip(FRAME.axes, coordinates):
            if value is None or isnan(value):
                continue
            low, high = FRAME.hardware_limits[axis]
            target = value + position[axis] if relative else value
            if not isfinite(target) or not low <= target <= high:
                raise ValueError(f"{axis} target {target} is outside [{low}, {high}] mm")
            words.append(f"{axis}{value:.9f}")
        return words

    def _machine_position(self, timeout: float) -> Position:
        return self._position_from_status(self._wait_idle(timeout))

    @staticmethod
    def _position_from_status(status: dict) -> Position:
        if status.get("state") == "Alarm":
            raise RuntimeError("GRBL locked; machine position is unverified")
        position = status.get("MPos")
        if not isinstance(position, list) or len(position) != 3 or not all(map(isfinite, position)):
            raise RuntimeError("GRBL did not report a valid machine position")
        return Position(*position)

    @staticmethod
    def _feed_word(feed: float) -> str:
        if not isfinite(feed) or feed <= 0:
            raise ValueError("Feed must be positive and finite")
        return f"F{feed:.9f}"

    def _move(
        self, kind: str, x, y, z, feed, timeout: float, *,
        relative: bool | None = None, z_safe: float = DEFAULT_Z_CLEARANCE,
    ) -> dict:
        with self._lock:
            self._require_homed()
            position = self._machine_position(timeout)
            if relative is None:
                relative = not self._absolute
            axes = self._axis_words((x, y, z), relative=relative, position=position)
            feed_word = self._feed_word(feed) if feed is not None and not isnan(feed) else None
            if not axes:
                if kind != "G1" or feed_word is None:
                    raise ValueError("Specify at least one axis")
                response = self._checked(feed_word, timeout)
                return {"response": response, "status": self._wait_idle(timeout)}
            horizontal = [axis for axis in axes if axis.startswith(("X", "Y"))]
            segments = [axes]
            if horizontal:
                clearance = self._axis_words((None, None, z_safe), relative=False)
                if not clearance:
                    raise ValueError("Specify a valid Z clearance height")
                has_target_z = any(axis.startswith("Z") for axis in axes)
                target_z = (position.z + z if relative else z) if has_target_z else position.z
                travel_z = max(position.z, z_safe)
                segments = []
                if travel_z > position.z:
                    lift = travel_z - position.z if relative else travel_z
                    segments.append([f"Z{lift:.9f}"])
                segments.append(horizontal)
                if target_z != travel_z:
                    final_z = target_z - travel_z if relative else target_z
                    segments.append([f"Z{final_z:.9f}"])

            mode = "G91 G21" if relative else "G90 G21 G53"
            for segment in segments:
                words = [mode, kind, *segment]
                if feed_word is not None:
                    words.append(feed_word)
                response = self._checked(" ".join(words), timeout)
                self._absolute = not relative
                status = self._wait_idle(timeout)
            return {"response": response, "status": status}

    @machine_state
    def snapshot(self) -> dict:
        return {
            "connected": self._gantry.is_connected,
            "homed": self._homed,
            "status": self._last_status if self._gantry.is_connected else {"state": "Disconnected"},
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
            if not self._gantry.is_connected:
                return {"state": "Disconnected"}
            try:
                return self._read_status()
            except (RuntimeError, ValueError) as exc:
                self._last_status = {"state": "Unknown", "error": str(exc)}
                return self._last_status

    def _stream_status(self, stream: str) -> dict:
        """Share one sample between adjacent callbacks, never with commands."""
        with self._lock:
            pair, self._stream_pair = self._stream_pair, None
            if not self._gantry.is_connected:
                return {"state": "Disconnected"}
            if self._gantry.recovery_reason:
                self._mark_status_unknown(SerialException(self._gantry.recovery_reason))
                return self._last_status.copy()
            if pair:
                other, sampled, sequence, status = pair
                if (stream != other and sequence == self._gantry.write_sequence
                        and time.monotonic() - sampled <= STREAM_PAIR_WINDOW):
                    return status
            try:
                status = self._read_status(telemetry=True)
            except (SerialException, TimeoutError, RuntimeError, ValueError):
                return self._last_status.copy()
            if status.get("state") in {"Idle", "Alarm"}:
                self._stream_pair = (stream, time.monotonic(), self._gantry.write_sequence, status)
            return status

    @tlm_stream(interval=2.0, name="status")
    def status_stream(self) -> dict:
        return self._stream_status("status")

    @command
    def home(self, timeout: float = 60.0) -> dict:
        """Home all axes and verify idle at machine zero with clear inputs."""
        with self._lock:
            self._homed = False
            self._verify_gantry_configuration()
            self._checked("$H", timeout)
            if self._rapid_half_speed:
                self.rapid_override_half()
            status = self._wait_idle(timeout)
            if status.get("Pn") or status.get("MPos") != [0.0, 0.0, 0.0]:
                raise RuntimeError(f"Expected clear inputs and machine zero, got {status!r}")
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
    @safety(summary="Rapidly moves one or more Qubot axes.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=False)
    def move_rapid(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G0 move in the current positioning mode."""
        return self._move("G0", x, y, z, None, timeout)

    @command
    @safety(summary="Moves one or more Qubot axes at a controlled feed rate.", hazards=["collision", "pinch"], requires="The machine must be homed and the target path clear.", forbidden_when="Do not move beyond validated travel limits or through occupied space.", confirm=False)
    def move_linear(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float | None = None, timeout: float = 30.0) -> dict:
        """Run a validated G1 move in the current positioning mode."""
        return self._move("G1", x, y, z, feed, timeout)

    @command
    @safety(summary="Moves the Qubot to absolute machine coordinates.", hazards=["collision", "pinch"], requires="The gantry must be homed and the full target path clear.", forbidden_when="Do not move through occupied space or outside validated travel.", confirm=False)
    def move_absolute(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Move to XYZ machine coordinates in millimetres and return the final position."""
        result = self._move("G0", x, y, z, None, timeout, relative=False)
        return self._position_from_status(result["status"]).to_dict()

    @command
    @safety(summary="Moves the Qubot by an offset from its current position.", hazards=["collision", "pinch"], requires="The gantry must be homed and the full target path clear.", forbidden_when="Do not move through occupied space or outside validated travel.", confirm=False)
    def move_relative(self, x: float | None = None, y: float | None = None, z: float | None = None, timeout: float = 30.0) -> dict:
        """Move by XYZ offsets in millimetres and return the final machine position."""
        result = self._move("G0", x, y, z, None, timeout, relative=True)
        return self._position_from_status(result["status"]).to_dict()

    @command
    @safety(summary="Jogs Qubot axes immediately.", hazards=["collision", "pinch"], requires="The machine must be homed and remain under operator observation.", forbidden_when="Do not jog with an obstructed workspace.", confirm=False)
    def jog(self, x: float | None = None, y: float | None = None, z: float | None = None, feed: float = 100.0, relative: bool = True, timeout: float = 15.0, inches: bool = False, machine: bool | None = None) -> str:
        """Run one validated jog command."""
        with self._lock:
            self._require_homed()
            if relative and machine is True:
                raise ValueError("machine-coordinate jogs must be absolute")
            status = self._wait_idle(timeout)
            position = self._position_from_status(status)
            scale = 25.4 if inches else 1.0
            coordinates = tuple(value * scale if value is not None else None for value in (x, y, z))
            if not relative and machine is False:
                offset = status.get("WCO")
                if not isinstance(offset, list) or len(offset) != 3 or not all(map(isfinite, offset)):
                    raise RuntimeError("GRBL did not report a valid work coordinate offset")
                coordinates = tuple(value + origin if value is not None else None for value, origin in zip(coordinates, offset))
            axes = self._axis_words(coordinates, relative=relative, position=position)
            if not axes:
                raise ValueError("Specify at least one axis")
            mode = "G91 G21" if relative else "G90 G21 G53"
            return self._checked(" ".join([f"$J={mode}", *axes, self._feed_word(feed * scale)]), timeout)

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
    @safety(summary="Unlocks the GRBL controller without establishing a home reference.", hazards=["unverified position"], requires="Gantry stationary, alarm cause checked and travel area clear.", forbidden_when="Active limit, unresolved critical alarm or unsafe workspace.", confirm=False)
    def clear_alarm(self) -> str:
        with self._lock:
            self._homed = False
            return self._checked("$X")

    @command
    @safety(summary="Resets the GRBL controller and invalidates position confidence.", hazards=["loss of position"], requires="No motion may be in progress unless reset is the required stop action.", forbidden_when="Do not resume motion until the machine has been re-homed.", confirm=False)
    def soft_reset(self) -> bool:
        self._homed = False
        self._absolute = True
        self._gantry.send_realtime(b"\x18")
        return True

    @command
    def safety_door(self) -> bool:
        """Request the GRBL safety-door hold."""
        self._gantry.send_realtime(b"\x84")
        return True

    @command
    @safety(summary="Resets GRBL and clears its alarm.", hazards=["loss of position"], confirm=False)
    def clear_and_reset(self) -> str:
        with self._lock:
            self._homed = False
            self._absolute = True
            self._stream_pair = None
            try:
                self._gantry.reset_and_wait_for_banner()
            except (SerialException, TimeoutError) as exc:
                self._mark_status_unknown(exc)
                raise
            status = self._read_status()
            if (status["state"] not in {"Idle", "Alarm"} or status.get("Pn")
                    or status.get("FS") != [0, 0]):
                raise RuntimeError(f"Cannot unlock after reset; expected stationary gantry with clear inputs: {status!r}")
            response = self.clear_alarm()
            self._last_status = {}
            return response

    @command
    def toggle_check_mode(self) -> str:
        with self._lock:
            self._homed = False
            return self._checked("$C")

    @command
    def sleep_mode(self) -> str:
        with self._lock:
            self._wait_idle(15.0)
            self._homed = False
            return self._checked("$SLP")

    def _send_override(self, code: int) -> bool:
        self._gantry.send_realtime(bytes((code,)))
        return True

    @command
    @safety(summary="Feed override reset.", hazards=["unexpected machine behavior"], confirm=False)
    def feed_override_reset(self) -> bool:
        with self._override_lock:
            return self._send_override(0x90)

    def _wait_for_override(self, name: str, status_index: int, expected: int | None = None) -> int:
        deadline = time.monotonic() + 5.0
        while (remaining := deadline - time.monotonic()) > 0:
            overrides = self._read_status(min(remaining, STATUS_READ_BUDGET)).get("Ov")
            if isinstance(overrides, list) and len(overrides) > status_index:
                value = overrides[status_index]
                if value.is_integer() and (expected is None or value == expected):
                    return int(value)
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        if expected is None:
            raise TimeoutError(f"GRBL did not report the current {name} override")
        raise TimeoutError(f"GRBL did not confirm a {name} override of {expected}%")

    def _adjust_override(
        self,
        percent_points: int,
        *,
        name: str,
        status_index: int,
        increase_codes: tuple[int, int],
        decrease_codes: tuple[int, int],
    ) -> bool:
        if type(percent_points) is not int:
            raise ValueError("percent_points must be a signed integer")
        if percent_points == 0:
            return True
        with self._override_lock:
            current = self._wait_for_override(name, status_index)
            target = max(10, min(200, current + percent_points))
            direction = 1 if target > current else -1
            coarse_code, fine_code = increase_codes if direction > 0 else decrease_codes
            while current != target:
                step, code = (10, coarse_code) if abs(target - current) >= 10 else (1, fine_code)
                self._send_override(code)
                # GRBL can coalesce repeated override bytes before processing them.
                current = self._wait_for_override(name, status_index, current + direction * step)
        return True

    @command
    @safety(summary="Adjusts the feed override during operation.", hazards=["unexpected machine behavior"], confirm=False)
    def feed_override_adjust(self, percent_points: int) -> bool:
        """Adjust by signed whole percentage points within the 10–200% range."""
        return self._adjust_override(
            percent_points, name="feed", status_index=0,
            increase_codes=(0x91, 0x93), decrease_codes=(0x92, 0x94),
        )

    @command
    @safety(summary="Rapid override full.", hazards=["unexpected machine behavior"], confirm=False)
    def rapid_override_full(self) -> bool:
        return self._send_override(0x95)

    @command
    @safety(summary="Rapid override half.", hazards=["unexpected machine behavior"], confirm=False)
    def rapid_override_half(self) -> bool:
        return self._send_override(0x96)

    @command
    @safety(summary="Rapid override quarter.", hazards=["unexpected machine behavior"], confirm=False)
    def rapid_override_quarter(self) -> bool:
        return self._send_override(0x97)

    @command
    @safety(summary="Spindle override reset.", hazards=["unexpected machine behavior"], confirm=False)
    def spindle_override_reset(self) -> bool:
        with self._override_lock:
            return self._send_override(0x99)

    @command
    @safety(summary="Adjusts the spindle override during operation.", hazards=["unexpected machine behavior"], confirm=False)
    def spindle_override_adjust(self, percent_points: int) -> bool:
        """Adjust by signed whole percentage points within the 10–200% range."""
        return self._adjust_override(
            percent_points, name="spindle", status_index=2,
            increase_codes=(0x9A, 0x9C), decrease_codes=(0x9B, 0x9D),
        )

    @command
    def toggle_spindle_stop(self) -> bool:
        return self._send_override(0x9E)

    @command
    @safety(summary="Toggle flood coolant.", hazards=["unexpected machine behavior"], confirm=False)
    def toggle_flood_coolant(self) -> bool:
        return self._send_override(0xA0)

    @command
    @safety(summary="Toggle mist coolant.", hazards=["unexpected machine behavior"], confirm=False)
    def toggle_mist_coolant(self) -> bool:
        return self._send_override(0xA1)

    @command
    def get_configured_positions(self) -> list[dict]:
        return [
            {"slot": slot, "well": well, "x": pose.x, "y": pose.y, "z": pose.z}
            for (slot, well), pose in self._positions.items()
        ]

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

    @tlm_stream(interval=2.0, name="position")
    def position_stream(self) -> dict | None:
        """Publish live X, Y and Z machine coordinates in millimetres."""
        try:
            return self._position_from_status(self._stream_status("position")).to_dict()
        except (RuntimeError, ValueError, TypeError):
            # Do not publish cached or fabricated coordinates when GRBL is unavailable.
            return None

    @command
    def get_labware_position(self, slot: str, well: str) -> dict:
        """Resolve a taught slot and well to XYZ machine coordinates in millimetres."""
        position = get_position(self._positions, slot, well)
        return {"x": position.x, "y": position.y, "z": position.z}

    @command
    @safety(summary="Moves Qubot to a taught position, retracting Z only when below clearance.", hazards=["collision", "pinch"], requires="The machine must be homed and taught positions must match current fixtures.", forbidden_when="Do not use after fixture changes without revalidation.", confirm=False)
    def go_to_configured_position(self, slot: str, well: str, z_safe: float = DEFAULT_Z_CLEARANCE, timeout: float = 30.0) -> dict:
        """Move to a taught Slot and Well with a safe-Z approach."""
        position = get_position(self._positions, slot, well)
        result = self._move(
            "G0", position.x, position.y, position.z, None, timeout,
            relative=False, z_safe=z_safe,
        )
        return result["status"]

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
    @safety(summary="Changes a persistent GRBL controller setting.", hazards=["configuration change", "unexpected motion"], requires="The setting number and value must be reviewed against the machine configuration.", forbidden_when="Do not change travel, direction, or homing settings during production.", confirm=False)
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
    def get_travel_limits(self) -> dict:
        """Return calibrated machine-coordinate bounds and controller travel in mm."""
        settings = self.get_settings()
        return {
            axis: {"min": low, "max": high, "controller_max_travel": settings[str(number)]}
            for number, (axis, (low, high)) in enumerate(FRAME.hardware_limits.items(), start=130)
        }

    @command
    def set_soft_limits(self, enable: bool) -> str:
        return self.set_setting(20, int(enable))

    @command
    def get_build_info(self) -> str:
        with self._lock:
            return self._checked("$I")

    @command
    def set_build_info(self, info: str) -> str:
        if len(info) >= 80:
            raise ValueError("Build information must be shorter than 80 characters")
        if any(not " " <= char <= "~" for char in info):
            raise ValueError("Build information must be one ASCII line")
        with self._lock:
            self._homed = False
            return self._checked(f"$I={info}")

    @command
    def get_startup_blocks(self) -> dict:
        with self._lock:
            response = self._checked("$N")
            return {index: line.rstrip("\r") for index, line in re.findall(r"^\$N(\d+)=(.*)$", response, re.M)}

    @command
    def set_startup_block(self, index: int, line: str) -> str:
        if index not in (0, 1):
            raise ValueError("startup block index must be 0 or 1")
        if not re.fullmatch(r"(?:[ \t]*G(?:17|18|19|20|21|54|55|56|57|58|59|90|91|93|94))*[ \t]*", line, re.I):
            raise ValueError("startup blocks accept only supported non-motion G-code modes")
        with self._lock:
            self._homed = False
            return self._checked(f"$N{index}={line}")

    def _restore(self, line: str) -> str:
        with self._lock:
            self._wait_idle(15.0)
            self._homed = False
            self._absolute = True
            return self._checked(line)

    @command
    @safety(summary="Restore settings on the GRBL controller.", hazards=["configuration change", "loss of position"], confirm=False)
    def restore_settings(self) -> str:
        return self._restore("$RST=$")

    @command
    @safety(summary="Restore params on the GRBL controller.", hazards=["configuration change", "loss of position"], confirm=False)
    def restore_params(self) -> str:
        return self._restore("$RST=#")

    @command
    @safety(summary="Restore all on the GRBL controller.", hazards=["configuration change", "loss of position"], confirm=False)
    def restore_all(self) -> str:
        return self._restore("$RST=*")

    @command
    @safety(summary="Sends unrestricted G-code to Qubot.", hazards=["collision", "configuration change", "unexpected motion"], requires="ALLOW_RAW_GCODE must be enabled and the command independently reviewed.", forbidden_when="Never use raw G-code to bypass homing or travel-limit checks.", confirm=False)
    def send_gcode(self, line: str, timeout: float = 15.0, read_response: bool = True) -> str:
        """Send enabled raw G-code, always draining the controller acknowledgement."""
        if not self._allow_raw_gcode:
            raise RuntimeError("raw G-code is disabled; set ALLOW_RAW_GCODE=true only for controlled diagnostics")
        with self._lock:
            self._homed = False
            response = self._checked(line, timeout)
            return response if read_response else ""

    def _require_pipette(self, *, initialized: bool = False) -> SatoriusController:
        if self._pipette is None:
            raise RuntimeError("pipette is disabled; configure PIPETTE_PORT")
        if initialized and not self._pipette_initialized:
            raise RuntimeError("Run pipette_initialize_zero before liquid handling")
        return self._pipette

    @contextmanager
    def _pipette_operation(self):
        with self._lock:
            try:
                yield
            except Exception as exc:
                self._pipette_last_error = str(exc)
                raise

    @command
    def pipette_connect(self) -> bool:
        """Open the configured pipette and verify its resolution."""
        with self._pipette_operation():
            pipette = self._require_pipette()
            self._pipette_initialized = False
            self._pipette_volume_known = False
            self._pipette_volume_steps = 0
            pipette.connect()
            try:
                resolution = self._pipette_read("DR")
                expected_resolution = int(pipette.spec.microliters_per_step * 1000)
                if int(resolution) != expected_resolution:
                    raise RuntimeError(f"Unexpected rLine resolution {resolution} nL/step")
            except Exception:
                pipette.disconnect()
                raise
        return True

    @command
    def pipette_disconnect(self) -> bool:
        with self._pipette_operation():
            pipette = self._require_pipette()
            self._pipette_initialized = False
            self._pipette_volume_known = False
            self._pipette_volume_steps = 0
            if pipette.is_connected:
                pipette.disconnect()
        return True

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
        with self._pipette_operation():
            pipette = self._require_pipette(initialized=True)
            if not self._pipette_volume_known:
                raise RuntimeError("Pipette contents are unknown; run pipette_initialize_zero before liquid handling")
            if steps < 2:
                raise ValueError("Pipette transfer requires at least two steps")
            capacity = int(pipette.spec.maximum_volume_ul / pipette.spec.microliters_per_step)
            delta = steps if command == "RI" else -steps
            resulting_steps = self._pipette_volume_steps + delta
            home = pipette.spec.home_position
            if not 0 <= resulting_steps <= capacity:
                raise ValueError("Transfer exceeds rLine capacity or tracked contents")
            try:
                self._verify_pipette_position(pipette, home + self._pipette_volume_steps)
                if command == "RO":
                    self.pipette_set_outward_speed(1)
                self._pipette_drive(command, steps)
                if command == "RO" and resulting_steps == 0:
                    self._verify_pipette_position(pipette, home, tolerance=1)
                    errors = int(self._pipette_read("DE"))
                    if errors:
                        raise RuntimeError(f"rLine dispense failed with error flags {errors}")
                    self._pipette_drive("RB", home)
                    errors = int(self._pipette_read("DE"))
                    if errors:
                        raise RuntimeError(f"rLine blowout failed with error flags {errors}")
                    self._verify_pipette_position(pipette, home)
                else:
                    self._verify_pipette_position(pipette, home + resulting_steps)
            except BaseException:
                self._pipette_initialized = False
                self._pipette_volume_known = False
                raise
            self._pipette_volume_steps = resulting_steps
        return True

    @staticmethod
    def _verify_pipette_position(
        pipette: SatoriusController, expected: int, *, tolerance: int = 0,
    ) -> None:
        actual = pipette.get_position()
        if abs(actual - expected) > tolerance:
            raise RuntimeError(f"rLine piston reported step {actual}, expected {expected}")

    def _confirm_pipette_zero(self, pipette: SatoriusController) -> None:
        """Reject transient ready reports after RZ without replaying piston moves."""
        # This drive twice rejected RP30 immediately after its first DS=0.
        # Allow a quiet interval, then require consecutive ready samples and
        # independent position/error readback before moving away from zero.
        deadline = time.monotonic() + 5.0
        time.sleep(1.0)
        ready = 0
        while time.monotonic() < deadline:
            status = int(self._pipette_read("DS"))
            if status not in (0, 1, 2, 4, 6):
                raise RuntimeError(f"rLine zero failed: status {status}, flags {self._pipette_read('DE')}")
            ready = ready + 1 if status == 0 else 0
            if ready >= 2:
                self._verify_pipette_position(pipette, 0)
                errors = int(self._pipette_read("DE"))
                if errors:
                    raise RuntimeError(f"rLine zero failed with error flags {errors}")
                if time.monotonic() >= deadline:
                    break
                return
            time.sleep(0.25)
        raise TimeoutError("rLine zero did not settle before piston positioning")

    @command
    def pipette_initialize_zero(self) -> bool:
        """With the tip removed, verify piston zero and return to liquid-handling home."""
        with self._pipette_operation():
            self._pipette_initialized = False
            self._pipette_volume_known = False
            pipette = self._require_pipette()
            self._pipette_drive("RZ")
            self._confirm_pipette_zero(pipette)
            self._pipette_drive("RP", pipette.spec.home_position)
            self._verify_pipette_position(pipette, pipette.spec.home_position)
            errors = int(self._pipette_read("DE"))
            if errors:
                raise RuntimeError(f"rLine initialization failed with error flags {errors}")
            self._pipette_volume_steps = 0
            self._pipette_volume_known = True
            self._pipette_initialized = True
        return True

    @command
    @safety(summary="Moves the pipette piston inward.", hazards=["liquid aspiration"], requires="A tip and source vessel must be correctly positioned.", forbidden_when="Do not aspirate with an obstructed or dry tip unless the method requires it.", confirm=False)
    def pipette_aspirate_steps(self, steps: int) -> bool:
        return self._pipette_transfer("RI", steps)

    @command
    @safety(summary="Dispenses liquid, then runs a blowout when emptying the tip.", hazards=["liquid dispense"], requires="A destination vessel must be correctly positioned.", forbidden_when="Do not dispense outside a compatible destination.", confirm=False)
    def pipette_dispense_steps(self, steps: int) -> bool:
        return self._pipette_transfer("RO", steps)

    def _pipette_service_motion(self, code: str, position: int | None = None) -> bool:
        with self._pipette_operation():
            pipette = self._require_pipette(initialized=True)
            if position is not None and not 0 <= position <= pipette.spec.max_position:
                raise ValueError(f"Pipette position must be between 0 and {pipette.spec.max_position} steps")
            # Service moves can change piston position outside the tracked transfers.
            self._pipette_volume_known = False
            try:
                self._pipette_drive(code, position)
            except BaseException:
                self._pipette_initialized = False
                raise
        return True

    @command
    @safety(summary="Moves the pipette piston to an absolute step position.", hazards=["liquid transfer", "mechanical motion"], confirm=False)
    def pipette_move_to_position(self, position: int) -> bool:
        return self._pipette_service_motion("RP", position)

    @command
    @safety(summary="Ejects the pipette tip.", hazards=["tip release"], requires="Place the tip over a suitable waste vessel.", confirm=False)
    def pipette_eject_tip(self) -> bool:
        return self._pipette_service_motion("RE")

    @command
    @safety(summary="Ejects the tip and moves the piston to the requested return position.", hazards=["tip release", "mechanical motion"], requires="Place the tip over a suitable waste vessel.", confirm=False)
    def pipette_eject_tip_and_return(self, position: int) -> bool:
        return self._pipette_service_motion("RE", position)

    @command
    @safety(summary="Blows out the pipette tip.", hazards=["liquid discharge"], requires="Place the tip over a suitable destination.", confirm=False)
    def pipette_blow_out(self) -> bool:
        return self._pipette_service_motion("RB")

    @command
    def pipette_blow_out_steps(self, steps: int) -> bool:
        if steps <= 0:
            raise ValueError("blow-out steps must be positive")
        return self._pipette_service_motion("RB", steps)

    def _set_pipette_speed(self, code: str, level: int) -> bool:
        with self._pipette_operation():
            if not 1 <= level <= 6:
                raise ValueError("Pipette speed level must be between 1 and 6")
            response = self._require_pipette().execute(code, value=str(level))
            if response.lower().lstrip("\x01") != "1ok":
                raise RuntimeError(f"Invalid rLine {code} acknowledgement: {response!r}")
        return True

    @command
    def pipette_set_inward_speed(self, level: int) -> bool:
        return self._set_pipette_speed("SI", level)

    @command
    def pipette_set_outward_speed(self, level: int) -> bool:
        return self._set_pipette_speed("SO", level)

    @command
    def pipette_get_position(self) -> int:
        with self._pipette_operation():
            return self._require_pipette().get_position()

    @command
    def pipette_get_errors(self) -> int:
        with self._pipette_operation():
            return int(self._pipette_read("DE"))

    @command
    def pipette_get_last_error(self) -> str:
        return self._pipette_last_error

    @command
    def pipette_status(self) -> dict:
        with self._pipette_operation():
            pipette = self._require_pipette()
            status = int(self._pipette_read("DS"))
            errors = int(self._pipette_read("DE"))
            return {
                "status": status,
                "message": self._pipette_status_message(status),
                "ready": status == 0,
                "errors": errors,
                "error_message": self._pipette_error_message(errors),
                "position": pipette.get_position(),
                "model": pipette.get_model(),
                "microliters_per_step": pipette.spec.microliters_per_step,
            }

    @staticmethod
    def _pipette_error_message(errors: int) -> str:
        if errors == 0:
            return "no error"
        flags = {1: "drive jam", 2: "overrun", 128: "reset required"}
        messages = [message for bit, message in flags.items() if errors & bit]
        if unknown := errors & ~0x83:
            messages.append(f"unknown bits 0x{unknown:02X}")
        return ", ".join(messages)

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
            self._pipette_volume_known = False
            self._homed = False
            try:
                if self._pipette is not None and self._pipette.is_connected:
                    self._pipette.disconnect()
            finally:
                if self._gantry.is_connected:
                    self._gantry.disconnect()
        return True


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
