# -*- coding: utf-8 -*-
"""Qubot motion library.

Qubot serial connection, GRBL homing/motion primitives and a few high-level
motion macros (pick-up tip, go-to-vial, go-to-crucible).

Pipette and loader logic are intentionally out of scope; callers are expected
to drive any pipette / loader hardware themselves around these motion calls.
"""

from __future__ import annotations

import csv
import dataclasses
import logging
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any

import serial
import serial.tools.list_ports

logger = logging.getLogger(__name__)

#: Default preconfigured-positions CSV next to this module.
DEFAULT_POSITIONS_PATH = Path(__file__).resolve().parent / "config" / "positions.csv"


# ---------------------------------------------------------------------------
# Position validation
# ---------------------------------------------------------------------------


class PositionOutOfBoundsError(ValueError):
    """Raised when a motion target exceeds the configured axis travel limits."""


class GrblCommandError(RuntimeError):
    """Raised when GRBL acknowledges a command with ``error:N``."""


class GrblAlarmError(RuntimeError):
    """Raised when GRBL reports ``ALARM:N`` as a command acknowledgement."""


#: Millimetres per inch (GRBL ``G20`` jog values are converted before validation).
_MM_PER_INCH = 25.4


@dataclasses.dataclass
class AxisLimits:
    """Per-axis workspace bounds (mm).

    Min values may be negative for axes that home toward the negative
    direction (typically Y and Z), whose reachable workspace is mostly on the
    negative side of the machine origin.
    """

    x_min: float = 0.0
    x_max: float = 0.0
    y_min: float = 0.0
    y_max: float = 0.0
    z_min: float = 0.0
    z_max: float = 0.0


@dataclasses.dataclass(frozen=True)
class Position:
    """A named machine-coordinate pose from the positions config CSV."""

    slot: str
    well: str
    x: float
    y: float
    z: float


# ---------------------------------------------------------------------------
# GRBL error / alarm code reference tables (v1.1)
# Source: https://github.com/gnea/grbl/tree/master/doc/csv
# ---------------------------------------------------------------------------

#: Maps GRBL ``error:N`` codes to a (short_message, description) tuple.
GRBL_ERRORS: dict[int, tuple[str, str]] = {
    1:  ("Expected command letter",      "G-code words consist of a letter and a value. Letter was not found."),
    2:  ("Bad number format",            "Missing the expected G-code word value or numeric value format is not valid."),
    3:  ("Invalid statement",            "Grbl '$' system command was not recognized or supported."),
    4:  ("Value < 0",                    "Negative value received for an expected positive value."),
    5:  ("Setting disabled",             "Homing cycle failure. Homing is not enabled via settings."),
    6:  ("Value < 3 usec",               "Minimum step pulse time must be greater than 3usec."),
    7:  ("EEPROM read fail. Using defaults", "An EEPROM read failed. Auto-restoring affected EEPROM to default values."),
    8:  ("Not idle",                     "Grbl '$' command cannot be used unless Grbl is IDLE. Ensures smooth operation during a job."),
    9:  ("G-code lock",                  "G-code commands are locked out during alarm or jog state."),
    10: ("Homing not enabled",           "Soft limits cannot be enabled without homing also enabled."),
    11: ("Line overflow",                "Max characters per line exceeded. Received command line was not executed."),
    12: ("Step rate > 30kHz",            "Grbl '$' setting value cause the step rate to exceed the maximum supported."),
    13: ("Check Door",                   "Safety door detected as opened and door state initiated."),
    14: ("Line length exceeded",         "Build info or startup line exceeded EEPROM line length limit. Line not stored."),
    15: ("Travel exceeded",              "Jog target exceeds machine travel. Jog command has been ignored."),
    16: ("Invalid jog command",          "Jog command has no '=' or contains prohibited g-code."),
    17: ("Setting disabled",             "Laser mode requires PWM output."),
    20: ("Unsupported command",          "Unsupported or invalid g-code command found in block."),
    21: ("Modal group violation",        "More than one g-code command from same modal group found in block."),
    22: ("Undefined feed rate",          "Feed rate has not yet been set or is undefined."),
    23: ("Invalid gcode ID:23",          "G-code command in block requires an integer value."),
    24: ("Invalid gcode ID:24",          "More than one g-code command that requires axis words found in block."),
    25: ("Invalid gcode ID:25",          "Repeated g-code word found in block."),
    26: ("Invalid gcode ID:26",          "No axis words found in block for g-code command or current modal state which requires them."),
    27: ("Invalid gcode ID:27",          "Line number value is invalid."),
    28: ("Invalid gcode ID:28",          "G-code command is missing a required value word."),
    29: ("Invalid gcode ID:29",          "G59.x work coordinate systems are not supported."),
    30: ("Invalid gcode ID:30",          "G53 only allowed with G0 and G1 motion modes."),
    31: ("Invalid gcode ID:31",          "Axis words found in block when no command or current modal state uses them."),
    32: ("Invalid gcode ID:32",          "G2 and G3 arcs require at least one in-plane axis word."),
    33: ("Invalid gcode ID:33",          "Motion command target is invalid."),
    34: ("Invalid gcode ID:34",          "Arc radius value is invalid."),
    35: ("Invalid gcode ID:35",          "G2 and G3 arcs require at least one in-plane offset word."),
    36: ("Invalid gcode ID:36",          "Unused value words found in block."),
    37: ("Invalid gcode ID:37",          "G43.1 dynamic tool length offset is not assigned to configured tool length axis."),
    38: ("Invalid gcode ID:38",          "Tool number greater than max supported value."),
}

#: Maps GRBL ``ALARM:N`` codes to a (short_message, description) tuple.
GRBL_ALARMS: dict[int, tuple[str, str]] = {
    1:  ("Hard limit",        "Hard limit has been triggered. Machine position is likely lost due to sudden halt. Re-homing is highly recommended."),
    2:  ("Soft limit",        "Soft limit alarm. G-code motion target exceeds machine travel. Machine position retained. Alarm may be safely unlocked."),
    3:  ("Abort during cycle","Reset while in motion. Machine position is likely lost due to sudden halt. Re-homing is highly recommended."),
    4:  ("Probe fail",        "Probe fail. Probe is not in the expected initial state before starting probe cycle when G38.2 and G38.3 is not triggered and G38.4 and G38.5 is triggered."),
    5:  ("Probe fail",        "Probe fail. Probe did not contact the workpiece within the programmed travel for G38.2 and G38.4."),
    6:  ("Homing fail",       "Homing fail. The active homing cycle was reset."),
    7:  ("Homing fail",       "Homing fail. Safety door was opened during homing cycle."),
    8:  ("Homing fail",       "Homing fail. Pull off travel failed to clear limit switch. Try increasing pull-off setting or check wiring."),
    9:  ("Homing fail",       "Homing fail. Could not find limit switch within search distances. Try increasing max travel, decreasing pull-off distance, or check wiring."),
    10: ("Homing fail",       "Homing fail. Second dual axis limit switch failed to trigger within configured search distance after first. Try increasing trigger fail distance or check wiring."),
}


def explain_grbl_response(response: str) -> str | None:
    """Return a human-readable explanation for a GRBL ``error:N`` or ``ALARM:N`` response.

    Looks up the code in :data:`GRBL_ERRORS` or :data:`GRBL_ALARMS` and
    returns a formatted string such as::

        "ALARM:2 — Soft limit: Soft limit alarm. G-code motion target exceeds
        machine travel. Machine position retained. Alarm may be safely unlocked."

    Returns ``None`` if ``response`` does not match either pattern or the code
    is not in the lookup tables.

    Example::

        lines = device.read_until_ack()
        for line in lines:
            msg = explain_grbl_response(line)
            if msg:
                logger.warning(msg)
    """
    m = re.match(r"(?i)^alarm:(\d+)$", response.strip())
    if m:
        code = int(m.group(1))
        entry = GRBL_ALARMS.get(code)
        if entry:
            short, description = entry
            return f"ALARM:{code} — {short}: {description}"
        return f"ALARM:{code} — (unknown alarm code)"

    m = re.match(r"(?i)^error:(\d+)$", response.strip())
    if m:
        code = int(m.group(1))
        entry = GRBL_ERRORS.get(code)
        if entry:
            short, description = entry
            return f"error:{code} — {short}: {description}"
        return f"error:{code} — (unknown error code)"

    return None


# ---------------------------------------------------------------------------
# QubotDevice: serial connection with a background reader thread
# ---------------------------------------------------------------------------


class QubotDevice:
    """A Qubot serial connection wrapper with a dedicated reader thread.

    A single daemon thread continuously consumes lines from the serial port
    and routes them into one of two queues:

    * ``_status_queue`` receives GRBL real-time status reports, i.e. any line
      starting with ``<`` (e.g. ``<Idle|MPos:0.000,0.000,0.000|FS:0,0>``).
    * ``_response_queue`` receives *everything else*: command acknowledgements
      (``ok`` / ``error:N``), setting readouts (``$130=500.000``), alarm
      messages (``ALARM:1``) and the controller startup greeting.

    Splitting the two streams means a ``?`` status poll can run alongside a
    regular G-code command without either consuming the other's response.

    :meth:`read_until_ack` reads from ``_response_queue`` in a loop until an
    ``ok`` / ``error`` line arrives so multi-line responses (a value line
    followed by ``ok``) never lose their acknowledgement.
    """

    def __init__(self, serial_conn: serial.Serial) -> None:
        self._serial = serial_conn
        #: Configured workspace bounds, populated by :func:`connect_qubot`
        #: after homing. ``None`` until fetched; when ``None`` the movement
        #: helpers skip range validation entirely.
        self.travel_limits: AxisLimits | None = None
        #: Active positioning mode: ``True`` = absolute (``G90``), ``False`` =
        #: relative (``G91``). GRBL powers up / resets to ``G90``.
        self.absolute_mode: bool = True
        #: Last-known machine position ``[x, y, z]`` in mm, or ``None`` if
        #: unknown (e.g. before the first status read / homing).
        self.position: list[float] | None = None
        self._response_queue: "queue.Queue[str]" = queue.Queue()
        self._status_queue: "queue.Queue[str]" = queue.Queue()
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._reader, name="qubot-reader", daemon=True
        )
        self._thread.start()

    # -------------------------------------------------------- context manager

    def __enter__(self) -> "QubotDevice":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    # ---------------------------------------------------------------- reader

    def _reader(self) -> None:
        """Continuously read lines from the serial port and route them.

        Relies on the underlying serial port having a read timeout so
        ``readline()`` returns periodically (with an empty result on timeout)
        and the loop can observe :attr:`_stop`.
        """
        while not self._stop.is_set():
            try:
                line = self._serial.readline()
            except serial.SerialException:
                logger.exception("Serial error in Qubot reader thread; stopping")
                break
            except Exception:
                logger.exception("Unexpected error in Qubot reader thread; stopping")
                break

            if not line:
                continue

            text = line.decode("ascii", errors="replace").strip()
            if not text:
                continue

            if text.startswith("<"):
                logger.debug("?? << %s", text)
                self._status_queue.put(text)
            else:
                logger.debug("<< %s", text)
                self._response_queue.put(text)

    # ------------------------------------------------------------ properties

    @property
    def is_open(self) -> bool:
        return self._serial.is_open

    @property
    def port(self) -> str | None:
        return self._serial.port

    # ---------------------------------------------------------------- writing

    def write(self, data: bytes) -> None:
        """Write raw bytes to the serial port under the write lock."""
        with self._write_lock:
            self._serial.write(data)

    # ---------------------------------------------------------------- reading

    def read_until_ack(self, timeout: float = 15.0) -> list[str]:
        """Read response lines until an ``ok`` / ``error`` / ``ALARM`` acknowledgement.

        Collects and returns every line pulled from ``_response_queue``,
        including the terminating ``ok`` / ``error:N`` / ``ALARM:N`` line. This
        lets multi-line responses (e.g. ``$130=500.000`` followed by ``ok``) be
        captured in full without dropping the final acknowledgement.

        :raises GrblAlarmError: If an ``ALARM:N`` line arrives (terminal ack).
        :raises TimeoutError: If no acknowledgement arrives within ``timeout``.
        """
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"No ok/error/ALARM acknowledgement within {timeout:.2f}s; "
                    f"collected {lines!r}"
                )
            try:
                line = self._response_queue.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                continue
            lines.append(line)
            stripped = line.strip()
            if re.match(r"(?i)^alarm:\d+$", stripped):
                explanation = explain_grbl_response(stripped) or stripped
                raise GrblAlarmError(explanation)
            lower = stripped.lower()
            if lower == "ok" or lower.startswith("error"):
                return lines

    def get_status_report(self, timeout: float = 20.0) -> str:
        """Return the next GRBL status report (``<...>``) from the queue.

        :raises TimeoutError: If no status report arrives within ``timeout``.
        """
        try:
            return self._status_queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError(
                f"No status report within {timeout:.2f}s"
            ) from exc

    def drain_response_queue(self) -> list[str]:
        """Return all lines currently buffered in the response queue (non-blocking).

        Does not block; returns an empty list if the queue is empty. Useful for
        checking whether an ``ALARM:N`` message arrived out-of-band (e.g. while
        polling ``?`` status) without consuming the next command acknowledgement.
        """
        items: list[str] = []
        while True:
            try:
                items.append(self._response_queue.get_nowait())
            except queue.Empty:
                break
        return items

    def clear_queues(self) -> None:
        """Discard any buffered response/status lines."""
        for q in (self._response_queue, self._status_queue):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    # ---------------------------------------------------------------- closing

    def close(self) -> None:
        """Stop the reader thread and close the serial port. Safe to call twice."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._serial.is_open:
            logger.info("Closing serial port %s", self._serial.port)
            self._serial.close()


# ---------------------------------------------------------------------------
# Discovery and connection
# ---------------------------------------------------------------------------


def list_serial_ports() -> list[tuple[str, str, str]]:
    """Return all serial ports as ``(device, description, hwid)`` tuples.

    The list is sorted by device name. No printing or logging is performed;
    the caller decides what to do with the result.
    """
    return [(p.device, p.description, p.hwid)
            for p in sorted(serial.tools.list_ports.comports())]


def connect_qubot(
    port: str = "COM4",
    baudrate: int = 115200,
    settle_seconds: float = 2.0,
    home: bool = True,
    read_timeout: float = 0.1,
) -> QubotDevice:
    """Open a serial connection to the Qubot and (optionally) home it.

    Mirrors the connect-and-home block in ``original.py``: opens the port,
    flushes the input buffer, waits for the controller to settle, then sends
    ``$H`` if ``home`` is ``True``.

    The port is opened with a short ``read_timeout`` so the background reader
    thread's ``readline()`` returns periodically and can observe shutdown
    requests. The open port is wrapped in a :class:`QubotDevice`, which starts
    the reader thread immediately.

    Returns the :class:`QubotDevice` instance.
    """
    logger.info("Opening Qubot serial port %s @ %d baud", port, baudrate)
    serial_conn = serial.Serial(port, baudrate, timeout=read_timeout)
    serial_conn.reset_input_buffer()
    device = QubotDevice(serial_conn)
    try:
        logger.debug("Waiting %.2fs for Qubot controller to settle", settle_seconds)
        time.sleep(settle_seconds)
        device.clear_queues()
        if home:
            logger.info("Homing Qubot")
            home_grbl(device)

        # Fetch travel limits once so subsequent moves can validate targets
        # in-memory without a serial round-trip. X homes to its max end and
        # its workspace is positive; Y and Z home to their min ends so their
        # reachable workspace is negative (min = -max_travel, max = 0).
        x_max, y_max, z_max = get_travel_limits(device)
        device.travel_limits = AxisLimits(
            x_min=0.0,    x_max=x_max,
            y_min=-y_max, y_max=0.0,
            z_min=-z_max, z_max=0.0,
        )
        logger.info(
            "Travel limits: X[%.1f, %.1f]  Y[%.1f, %.1f]  Z[%.1f, %.1f] mm",
            0.0, x_max, -y_max, 0.0, -z_max, 0.0,
        )

        # GRBL resets to absolute (G90); capture the current machine position
        # so the first relative move can be validated against the workspace.
        device.absolute_mode = True
        refresh_position(device)
        logger.info("Current position: %s", device.position)
    except BaseException:
        # Ensure the reader thread and serial port are cleaned up if
        # initialization fails, so the port is never left open.
        device.close()
        raise
    return device


# ---------------------------------------------------------------------------
# Low-level command helper
# ---------------------------------------------------------------------------


def send_gcode(
    device: QubotDevice,
    command: str,
    *,
    read_response: bool = True,
    timeout: float = 15.0,
) -> str | None:
    """Write a single G-code line and optionally wait for its acknowledgement.

    Writes the command through the :class:`QubotDevice` (whose reader thread
    routes the reply into the response queue) and, when ``read_response`` is
    true, blocks via :meth:`QubotDevice.read_until_ack` until an ``ok`` /
    ``error`` / ``ALARM`` line arrives. Any intermediate lines (e.g.
    ``$130=500.000``) are joined with newlines and returned together with the
    acknowledgement.

    Returns the collected response text (possibly multi-line) or ``None`` when
    ``read_response`` is ``False``.

    :raises GrblCommandError: If GRBL replies with ``error:N`` (command rejected).
    :raises GrblAlarmError: If GRBL replies with ``ALARM:N``.
    """
    logger.debug(">> %s", command)
    device.write(f"{command}\n".encode())
    if read_response:
        lines = device.read_until_ack(timeout=timeout)
        for line in lines:
            explanation = explain_grbl_response(line)
            if explanation:
                logger.warning(explanation)
            stripped = line.strip()
            if stripped.lower().startswith("error"):
                raise GrblCommandError(explanation or stripped)
        return "\n".join(lines)
    return None


def _send_realtime(device: QubotDevice, byte_val: int) -> None:
    """Send a single GRBL real-time command byte.

    Real-time commands (soft-reset ``0x18``, feed hold ``!``, cycle start
    ``~``, status query ``?``, overrides ``0x90``-``0xA1`` etc.) are single
    control characters that GRBL intercepts immediately. Unlike G-code and
    ``$`` commands they are:

    * **not** terminated by a newline / carriage return, and
    * **not** acknowledged with an ``ok`` / ``error:N`` line.

    This helper therefore just writes the raw byte and returns; callers must
    not wait for an acknowledgement. Any resulting state change is observable
    via :func:`get_status` (``?``).
    """
    logger.debug(">> realtime 0x%02X", byte_val)
    device.write(bytes([byte_val]))


# ---------------------------------------------------------------------------
# GRBL motion helpers
# ---------------------------------------------------------------------------


def home_grbl(device: QubotDevice, axes: str = "", timeout: float = 60.0) -> str | None:
    """Send a GRBL homing command (``$H`` or ``$H{axes}``, e.g. ``$HX``).

    Uses a longer default ``timeout`` because homing can take a while before
    GRBL returns its ``ok``.
    """
    return send_gcode(device, f"$H{axes}", timeout=timeout)


def set_absolute(device: QubotDevice) -> str | None:
    """Switch the controller to absolute positioning (``G90``)."""
    response = send_gcode(device, "G90")
    # Only update local modal state after a successful ``ok`` (send_gcode raises
    # on ``error:N`` / ``ALARM``).
    device.absolute_mode = True
    return response


def set_relative(device: QubotDevice) -> str | None:
    """Switch the controller to relative positioning (``G91``)."""
    response = send_gcode(device, "G91")
    device.absolute_mode = False
    return response


def clear_alarm(device: QubotDevice) -> str | None:
    """Clear a GRBL alarm / unlock the controller (``$X``)."""
    return send_gcode(device, "$X")


def soft_reset(device: QubotDevice) -> None:
    """Run the GRBL soft-reset real-time command (``0x18`` / Ctrl-X).

    Immediately halts and safely resets GRBL without a power-cycle. This is a
    real-time command sent as the single byte ``0x18``; it is not terminated
    by a newline and does **not** return an ``ok`` acknowledgement (GRBL emits
    its startup greeting instead, which the reader thread routes to the
    response queue). Returns ``None``.

    .. note::
        If reset while in motion, GRBL will throw an alarm to indicate the
        position may have been lost.
    """
    _send_realtime(device, 0x18)


def clear_and_reset(device: QubotDevice) -> None:
    """Clear any active alarm then soft-reset GRBL before starting a new command.

    Sends a ``0x18`` soft-reset first (to guarantee a fresh, consistent
    controller state) then ``$X`` (unlock / clear alarm). Call this manually
    to recover from a prior fault before issuing the next motion command; the
    high-level motion macros do not invoke it automatically.

    A short settle delay after the soft-reset gives the controller time to
    emit and finish its startup greeting before the ``$X`` unlock is sent.
    """
    logger.debug("clear_and_reset: sending 0x18 soft-reset then $X")
    soft_reset(device)
    time.sleep(1.0)
    device.clear_queues()
    clear_alarm(device)


def query_setting(device: QubotDevice, number: int) -> str | None:
    """Query a single GRBL setting (e.g. ``query_setting(device, 130)`` -> ``$130``).

    GRBL responds with a value line such as ``$130=500.000`` followed by
    ``ok``; both are returned together as a newline-joined string.
    """
    return send_gcode(device, f"${int(number)}")


def set_setting(
    device: QubotDevice,
    number: int,
    value: float | int | str,
    timeout: float = 5.0,
) -> str | None:
    """Write a single GRBL setting (``$x=val``).

    Generic implementation of GRBL's ``$x=val`` write command, e.g.
    ``set_setting(device, 130, 500)`` sends ``$130=500`` to change the X-axis
    max travel. GRBL replies with ``ok`` on success or ``error:N`` if the
    value is rejected.

    :param number: The setting number (the digits after ``$``).
    :param value: The value to store. Numeric values are sent verbatim.

    .. note::
        Most settings are persisted to EEPROM immediately. See
        :func:`set_soft_limits` for a purpose-built ``$20`` helper.
    """
    logger.info("Setting $%d=%s", int(number), value)
    return send_gcode(device, f"${int(number)}={value}", timeout=timeout)


def get_settings(device: QubotDevice, timeout: float = 5.0) -> dict[int, float]:
    """Read all GRBL settings via ``$$`` and return them as ``{number: value}``.

    Sends ``$$`` and parses every ``$N=V`` line in the response. Settings that
    cannot be converted to float are silently skipped.

    Example::

        settings = get_settings(qubot)
        print(settings[130])  # X max travel, e.g. 500.0
    """
    response = send_gcode(device, "$$", timeout=timeout) or ""
    result: dict[int, float] = {}
    for raw_line in response.splitlines():
        line = raw_line.strip()
        if not line.startswith("$"):
            continue
        try:
            key_part, _, val_part = line[1:].partition("=")
            result[int(key_part)] = float(val_part)
        except ValueError:
            pass
    return result


def get_travel_limits(
    device: QubotDevice,
) -> tuple[float, float, float]:
    """Return the configured soft-limit travel distances for (X, Y, Z) in mm.

    Reads GRBL settings ``$130`` (X max travel), ``$131`` (Y max travel) and
    ``$132`` (Z max travel) and returns them as a ``(x_max, y_max, z_max)``
    tuple. Any setting not reported by the controller is returned as ``0.0``.
    """
    settings = get_settings(device)
    return (
        settings.get(130, 0.0),
        settings.get(131, 0.0),
        settings.get(132, 0.0),
    )


def set_soft_limits(device: QubotDevice, enable: bool, timeout: float = 5.0) -> None:
    """Enable or disable GRBL soft limits (``$20``).

    :param enable: ``True`` to enable (``$20=1``), ``False`` to disable
        (``$20=0``).

    .. note::
        Soft limits require homing to be performed first (``$22=1``) and a
        valid machine position; otherwise GRBL will reject the enable. Disabling
        soft limits allows motion commands to target any coordinate without
        range checking — use with care.
    """
    value = 1 if enable else 0
    logger.info("Setting soft limits $20=%d (%s)", value, "enabled" if enable else "disabled")
    send_gcode(device, f"$20={value}", timeout=timeout)


def check_position_in_limits(
    device: QubotDevice,
    x: float | None = None,
    y: float | None = None,
    z: float | None = None,
) -> None:
    """Validate a target position against the configured soft-limit travel.

    Reads the current travel limits (``$130``/``$131``/``$132``) and soft-limit
    enable flag (``$20``) from the controller and returns ``None`` when:

    * soft limits are disabled (``$20=0``), **or**
    * every provided axis value is within its valid range.

    The valid range matches the workspace convention used by
    :func:`connect_qubot`: X homes to its positive end so its range is
    ``[0, max_travel]``, while Y and Z home to their negative ends so their
    range is ``[-max_travel, 0]``.

    Raises :class:`PositionOutOfBoundsError` (after logging a warning for each
    offending axis) if any provided axis value would exceed its travel limit.

    .. note::
        This helper performs a live serial query on every call. For repeated
        moves prefer :func:`validate_position` against the cached
        :attr:`QubotDevice.travel_limits`, which the movement helpers use
        automatically.

    Example::

        try:
            check_position_in_limits(qubot, x=10, y=-10)
        except PositionOutOfBoundsError:
            print("Target exceeds travel limits — aborting move")
    """
    settings = get_settings(device)
    soft_limits_enabled = bool(settings.get(20, 0))

    if not soft_limits_enabled:
        logger.debug("Soft limits disabled ($20=0); skipping range check")
        return

    # Match connect_qubot's workspace convention: X is positive, Y/Z negative.
    x_travel = settings.get(130)
    y_travel = settings.get(131)
    z_travel = settings.get(132)
    axis_checks = [
        ("X", x, 0.0, x_travel),
        ("Y", y, None if y_travel is None else -y_travel, 0.0),
        ("Z", z, None if z_travel is None else -z_travel, 0.0),
    ]

    violations: list[str] = []
    for axis, value, lo, hi in axis_checks:
        if value is None or lo is None or hi is None:
            continue
        if not (lo <= value <= hi):
            logger.warning(
                "Axis %s target %.3f mm is outside soft limit [%.3f, %.3f] mm",
                axis,
                value,
                lo,
                hi,
            )
            violations.append(f"{axis}={value:.3f} not in [{lo:.3f}, {hi:.3f}]")

    if violations:
        raise PositionOutOfBoundsError(
            "Motion target out of bounds: " + "; ".join(violations)
        )


def validate_position(
    x: float | None,
    y: float | None,
    z: float | None,
    limits: AxisLimits,
) -> None:
    """Validate x/y/z against ``limits``, raising if any axis is out of range.

    Pure in-memory check (no serial I/O). Each provided axis value must satisfy
    ``axis_min <= value <= axis_max``; axes passed as ``None`` are skipped.

    :raises PositionOutOfBoundsError: If any provided axis is outside its
        ``[min, max]`` range. The message lists every offending axis.
    """
    checks = [
        ("X", x, limits.x_min, limits.x_max),
        ("Y", y, limits.y_min, limits.y_max),
        ("Z", z, limits.z_min, limits.z_max),
    ]
    violations = [
        f"{axis}={value:.3f} not in [{lo:.3f}, {hi:.3f}]"
        for axis, value, lo, hi in checks
        if value is not None and not (lo <= value <= hi)
    ]
    if violations:
        raise PositionOutOfBoundsError(
            "Motion target out of bounds: " + "; ".join(violations)
        )


def _resolve_target(
    device: QubotDevice,
    x: float | None,
    y: float | None,
    z: float | None,
    *,
    relative: bool,
) -> tuple[float | None, float | None, float | None] | None:
    """Resolve requested axis words into an absolute machine target.

    In absolute mode the requested ``x``/``y``/``z`` values are themselves the
    target and are returned unchanged. In relative mode each provided value is
    an increment added to the current position (:attr:`QubotDevice.position`);
    if the current position is unknown, ``None`` is returned to signal that the
    resulting target cannot be determined.

    Axes passed as ``None`` remain ``None`` in the result (not moved).
    """
    if not relative:
        return (x, y, z)
    pos = device.position
    if pos is None:
        return None
    return (
        pos[0] + x if x is not None else None,
        pos[1] + y if y is not None else None,
        pos[2] + z if z is not None else None,
    )


def validate_move(
    device: QubotDevice,
    x: float | None,
    y: float | None,
    z: float | None,
    *,
    relative: bool,
) -> None:
    """Resolve a move's absolute target for the active mode and validate it.

    Skips silently when ``device.travel_limits`` is unset (software soft limits
    disabled). When limits are configured, relative moves with an unknown
    current position fail closed — they raise rather than skipping validation.

    :raises PositionOutOfBoundsError: If the resolved target is out of range,
        or a relative move cannot be validated because position is unknown.
    """
    if device.travel_limits is None:
        return
    target = _resolve_target(device, x, y, z, relative=relative)
    if target is None:
        raise PositionOutOfBoundsError(
            "Cannot validate relative move: current position unknown. "
            "Home or refresh position first, or clear travel_limits to disable "
            "software soft-limit checks."
        )
    validate_position(target[0], target[1], target[2], device.travel_limits)


def _apply_move_to_position(
    device: QubotDevice,
    x: float | None,
    y: float | None,
    z: float | None,
    *,
    relative: bool,
) -> None:
    """Dead-reckon :attr:`QubotDevice.position` after a queued move.

    No-op when the current position is unknown. Keeps chained relative moves
    (issued before the next status read) validating against an up-to-date
    position; :func:`wait_until_idle` later re-syncs to the controller's real
    ``MPos``, correcting any accumulated drift.
    """
    if device.position is None:
        return
    if relative:
        if x is not None:
            device.position[0] += x
        if y is not None:
            device.position[1] += y
        if z is not None:
            device.position[2] += z
    else:
        if x is not None:
            device.position[0] = x
        if y is not None:
            device.position[1] = y
        if z is not None:
            device.position[2] = z


def move_rapid(
    device: QubotDevice,
    x: float | None = None,
    y: float | None = None,
    z: float | None = None,
) -> str | None:
    """Issue a ``G0`` rapid move with whichever axes are provided.

    When ``device.travel_limits`` is set (populated automatically by
    :func:`connect_qubot`), the resulting target is validated with
    :func:`validate_move` before any G-code is sent. The target is resolved
    against the active positioning mode (:attr:`QubotDevice.absolute_mode`):
    in relative mode the arguments are treated as increments from the current
    position rather than absolute coordinates.

    Examples::

        move_rapid(qubot, z=-5)
        move_rapid(qubot, x=66.1, y=-85.6)

    :raises PositionOutOfBoundsError: If the resolved target is outside the
        configured travel limits.
    """
    relative = not device.absolute_mode
    validate_move(device, x, y, z, relative=relative)
    parts = ["G0"]
    if x is not None:
        parts.append(f"X{x}")
    if y is not None:
        parts.append(f"Y{y}")
    if z is not None:
        parts.append(f"Z{z}")
    if len(parts) == 1:
        raise ValueError("move_rapid requires at least one of x, y, z")
    response = send_gcode(device, " ".join(parts))
    # Position is only updated after a successful ``ok`` (send_gcode raises on error).
    _apply_move_to_position(device, x, y, z, relative=relative)
    return response


def move_linear(
    device: QubotDevice,
    x: float | None = None,
    y: float | None = None,
    z: float | None = None,
    feed: float | None = None,
) -> str | None:
    """Issue a ``G1`` feed-rate move. Provided for completeness.

    When ``device.travel_limits`` is set, the resulting target is validated
    with :func:`validate_move` before any G-code is sent, resolving relative
    vs absolute arguments against the active positioning mode
    (:attr:`QubotDevice.absolute_mode`).

    :raises PositionOutOfBoundsError: If the resolved target is outside the
        configured travel limits.
    :raises GrblCommandError: If GRBL rejects the command with ``error:N``.
    """
    relative = not device.absolute_mode
    validate_move(device, x, y, z, relative=relative)
    parts = ["G1"]
    if x is not None:
        parts.append(f"X{x}")
    if y is not None:
        parts.append(f"Y{y}")
    if z is not None:
        parts.append(f"Z{z}")
    if feed is not None:
        parts.append(f"F{feed}")
    if len(parts) == 1:
        raise ValueError("move_linear requires at least one of x, y, z, feed")
    response = send_gcode(device, " ".join(parts))
    _apply_move_to_position(device, x, y, z, relative=relative)
    return response


# ---------------------------------------------------------------------------
# GRBL '$' system commands (info, parameters, startup blocks, modes)
# ---------------------------------------------------------------------------


def get_gcode_params(device: QubotDevice, timeout: float = 5.0) -> dict[str, Any]:
    """Read G-code parameters via ``$#`` and return them as a dict.

    Sends ``$#`` and parses the bracketed report lines GRBL returns, e.g.::

        [G54:4.000,0.000,0.000]
        [G55:4.000,6.000,7.000]
        ...
        [TLO:0.000]
        [PRB:0.000,0.000,0.000:0]

    into::

        {"G54": [4.0, 0.0, 0.0],
         "G55": [4.0, 6.0, 7.0],
         ...
         "TLO": [0.0],
         "PRB": {"pos": [0.0, 0.0, 0.0], "success": False}}

    ``PRB`` (last probe result) is special-cased so the trailing ``:1`` /
    ``:0`` success flag is exposed as a boolean. Coordinate CSV values are
    parsed to lists of floats where possible; otherwise the raw string is kept.
    """
    response = send_gcode(device, "$#", timeout=timeout) or ""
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


def get_parser_state(device: QubotDevice, timeout: float = 5.0) -> str:
    """Return the active G-code parser state via ``$G``.

    Sends ``$G`` and returns the content of the ``[GC:...]`` report, e.g.
    ``"G0 G54 G17 G21 G90 G94 M0 M5 M9 T0 S0.0 F500.0"``. These are the active
    modal groups plus the current tool, spindle speed and feed rate.

    Returns an empty string if no ``[GC:...]`` line was found in the response.
    """
    response = send_gcode(device, "$G", timeout=timeout) or ""
    for raw_line in response.splitlines():
        line = raw_line.strip()
        if line.startswith("[GC:") and line.endswith("]"):
            return line[len("[GC:"):-1]
    return ""


def get_build_info(device: QubotDevice, timeout: float = 5.0) -> str:
    """Return the GRBL version / build info via ``$I``.

    Sends ``$I`` and returns the raw response (version, build date and any
    OEM/user identification string GRBL reports). The full response text is
    returned unmodified so callers can parse whichever fields they need.
    """
    return send_gcode(device, "$I", timeout=timeout) or ""


def set_build_info(device: QubotDevice, info: str, timeout: float = 5.0) -> str | None:
    """Store a short build-info identification string via ``$I=xxx``.

    :param info: Identification string, must be shorter than 80 characters.
        Handy for telling apart multiple machines running GRBL.

    :raises ValueError: If ``info`` is 80 characters or longer.

    .. note::
        Some OEMs block over-writing the build-info string; GRBL will then
        respond with an ``error:``.
    """
    if len(info) >= 80:
        raise ValueError("Build info string must be shorter than 80 characters")
    return send_gcode(device, f"$I={info}", timeout=timeout)


def get_startup_blocks(device: QubotDevice, timeout: float = 5.0) -> dict[int, str]:
    """Read the stored startup blocks via ``$N`` and return them as ``{n: line}``.

    Sends ``$N`` and parses each ``$Nx=line`` response line, e.g.::

        $N0=G20G54G17
        $N1=
        ok

    into ``{0: "G20G54G17", 1: ""}``. Startup blocks are G-code lines GRBL
    runs on every power-up / reset (or after a successful homing cycle).
    """
    response = send_gcode(device, "$N", timeout=timeout) or ""
    result: dict[int, str] = {}
    for raw_line in response.splitlines():
        line = raw_line.strip()
        if not line.startswith("$N"):
            continue
        key_part, sep, val_part = line[2:].partition("=")
        if not sep:
            continue
        try:
            result[int(key_part)] = val_part
        except ValueError:
            pass
    return result


def set_startup_block(
    device: QubotDevice,
    index: int,
    line: str = "",
    timeout: float = 5.0,
) -> str | None:
    """Save (or clear) a startup block via ``$Nx=line``.

    :param index: Startup block slot (``0`` or ``1``).
    :param line: The G-code block to run at startup. Pass an empty string
        (the default) to clear the slot (``$Nx=``).

    GRBL validates the block before storing it and replies ``ok`` on success
    or ``error:`` if the block is invalid (in which case it is not saved).

    .. warning::
        Do not store motion commands (``G0``/``G1``/``G2``/``G3``/``G28``/
        ``G30``) or EEPROM-writing commands (``G10``/``G28.1``/``G30.1``) in a
        startup block: they run on every reset/power-up which is dangerous and
        wears out EEPROM. Prefer modal-state-only blocks (e.g. ``G20 G54``).
    """
    return send_gcode(device, f"$N{int(index)}={line}", timeout=timeout)


def toggle_check_mode(device: QubotDevice, timeout: float = 5.0) -> str | None:
    """Toggle GRBL's check-G-code mode (``$C``).

    When enabled, GRBL fully parses incoming blocks (reporting any errors and
    soft-limit violations) but does not move the axes, ignores dwells, and
    keeps the spindle / coolant off. Sending ``$C`` again toggles the mode off,
    at which point GRBL performs an automatic soft-reset for a clean state.

    Returns the raw response from the toggle command.
    """
    return send_gcode(device, "$C", timeout=timeout)


def sleep_mode(device: QubotDevice) -> str | None:
    """Put GRBL into sleep mode (``$SLP``).

    De-powers the spindle, coolant and stepper-enable pins and blocks all
    further commands until a soft-reset (:func:`soft_reset`) or power-cycle.
    On wake, GRBL re-initialises into an ALARM state because the disabled
    steppers mean its position is no longer trusted.

    .. warning::
        Move the machine to a safe parking location *before* calling this. It
        is strongly recommended never to leave the machine unattended.
    """
    return send_gcode(device, "$SLP")


def jog(device: QubotDevice, line: str, timeout: float = 15.0) -> str | None:
    """Execute a raw GRBL jog command (``$J=line``).

    The ``line`` is everything that follows ``$J=`` and behaves like a ``G1``
    move but is independent of the parser modal state and can be cancelled with
    :func:`jog_cancel` or :func:`feed_hold`. A feed rate word (``F``) is
    required on every jog and is not treated as modal.

    Example::

        jog(device, "X10.0 Y-1.5 F1000")      # work-coordinate move
        jog(device, "G91 G21 X5 F800")        # +5mm incremental in mm
        jog(device, "G53 Y5.0 F1000")         # machine-coordinate move

    Each jog returns ``ok`` when parsed/queued, or ``error:`` if invalid or it
    would exceed a soft limit (a soft-limit violation only errors; it does not
    raise an alarm). See :func:`jog_axes` for a keyword-argument helper.
    """
    return send_gcode(device, f"$J={line}", timeout=timeout)


def jog_axes(
    device: QubotDevice,
    x: float | None = None,
    y: float | None = None,
    z: float | None = None,
    *,
    feed: float,
    relative: bool | None = None,
    inches: bool | None = None,
    machine: bool = False,
    timeout: float = 15.0,
) -> str | None:
    """Execute a jog motion (``$J=``) from keyword arguments.

    Convenience wrapper around :func:`jog` that assembles the jog line from
    axis targets and optional per-command mode overrides.

    :param x: X-axis target (optional).
    :param y: Y-axis target (optional).
    :param z: Z-axis target (optional).
    :param feed: Required feed rate (units per minute); every jog needs one.
    :param relative: ``True`` for incremental (``G91``), ``False`` for
        absolute (``G90``). ``None`` (default) uses the current parser state.
    :param inches: ``True`` for inch mode (``G20``), ``False`` for millimetre
        mode (``G21``). ``None`` (default) uses the current parser state.
    :param machine: When ``True`` add ``G53`` to move in machine coordinates.

    :raises ValueError: If none of ``x``, ``y`` or ``z`` is supplied.
    :raises PositionOutOfBoundsError: If the jog's resolved target is outside
        ``device.travel_limits``.

    The optional ``G90``/``G91``, ``G20``/``G21`` and ``G53`` words apply only
    to this single jog command; they do not change the parser modal state.

    .. note::
        The jog's effective mode drives validation: an explicit ``relative``
        override wins; a machine-coordinate jog (``machine=True`` / ``G53``) is
        absolute; otherwise the device's modal state
        (:attr:`QubotDevice.absolute_mode`) is used. Relative targets are
        resolved against the tracked current position; if it is unknown and
        soft limits are configured, validation fails closed.
        When ``inches=True``, axis values are converted to millimetres before
        :func:`validate_move` / position tracking (``travel_limits`` are in mm).
    """
    parts = ["$J="]
    prefix: list[str] = []
    if machine:
        prefix.append("G53")
    if relative is not None:
        prefix.append("G91" if relative else "G90")
    if inches is not None:
        prefix.append("G20" if inches else "G21")

    # Determine the jog's effective positioning mode: an explicit per-command
    # override wins, a G53 machine-coordinate jog is absolute, otherwise fall
    # back to the device's tracked modal state.
    if relative is not None:
        effective_relative = relative
    elif machine:
        effective_relative = False
    else:
        effective_relative = not device.absolute_mode

    # travel_limits are stored in mm; convert inch jog args before validation.
    if inches is True:
        x_mm = x * _MM_PER_INCH if x is not None else None
        y_mm = y * _MM_PER_INCH if y is not None else None
        z_mm = z * _MM_PER_INCH if z is not None else None
    else:
        x_mm, y_mm, z_mm = x, y, z
    validate_move(device, x_mm, y_mm, z_mm, relative=effective_relative)

    axis_words: list[str] = []
    if x is not None:
        axis_words.append(f"X{x}")
    if y is not None:
        axis_words.append(f"Y{y}")
    if z is not None:
        axis_words.append(f"Z{z}")
    if not axis_words:
        raise ValueError("jog_axes requires at least one of x, y, z")

    line = " ".join(prefix + axis_words + [f"F{feed}"])
    response = send_gcode(device, parts[0] + line, timeout=timeout)
    # G53 jogs use machine coordinates for a single command; skip tracking to
    # avoid conflating them with the work-coordinate position model.
    if not machine:
        _apply_move_to_position(
            device, x_mm, y_mm, z_mm, relative=effective_relative
        )
    return response


def restore_settings(device: QubotDevice) -> str | None:
    """Restore ``$$`` settings to defaults (``$RST=$``).

    Erases and restores the GRBL ``$$`` settings to the firmware compile-time
    defaults. GRBL automatically resets afterwards to re-initialise.
    """
    logger.warning("Restoring GRBL $$ settings to defaults ($RST=$)")
    return send_gcode(device, "$RST=$")


def restore_params(device: QubotDevice) -> str | None:
    """Erase G-code parameters (``$RST=#``).

    Zeros all G54-G59 work-coordinate offsets and G28/G30 positions stored in
    EEPROM (the values shown by :func:`get_gcode_params`). GRBL automatically
    resets afterwards.
    """
    logger.warning("Erasing GRBL work coordinate / parameter data ($RST=#)")
    return send_gcode(device, "$RST=#")


def restore_all(device: QubotDevice) -> str | None:
    """Restore all GRBL EEPROM data to defaults (``$RST=*``).

    Clears and restores every EEPROM area GRBL uses: ``$$`` settings, ``$#``
    parameters, ``$N`` startup lines and the ``$I`` build-info string. GRBL
    automatically resets afterwards.

    .. warning::
        This wipes all machine-specific configuration. Some OEMs restrict this
        command.
    """
    logger.warning("Restoring ALL GRBL EEPROM data to defaults ($RST=*)")
    return send_gcode(device, "$RST=*")


# ---------------------------------------------------------------------------
# GRBL real-time status
# ---------------------------------------------------------------------------


def get_status(device: QubotDevice, timeout: float = 2.0) -> str:
    """Issue a GRBL real-time status query (``?``) and return the raw report.

    Sends a single ``b"?"`` byte (no newline) and waits for the next status
    report from the reader thread's status queue.

    GRBL handles ``?`` as a real-time command in an interrupt; it is *not*
    terminated with a newline and does *not* generate an ``ok`` ack to be
    consumed afterwards. The reader thread routes the reply (which starts with
    ``<``) into the status queue, keeping it separate from regular ``ok`` /
    ``error`` acknowledgements. The response looks like
    ``"<Idle|MPos:0.000,0.000,0.000|FS:0,0>"``.
    """
    device.write(b"?")
    return device.get_status_report(timeout=timeout)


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


def _update_position_from_status(
    device: QubotDevice, status: dict[str, Any]
) -> None:
    """Update :attr:`QubotDevice.position` from a parsed status dict's ``MPos``.

    No-op if the status has no numeric ``MPos`` field (e.g. an ``Unknown``
    report or a build that only emits ``WPos``).
    """
    mpos = status.get("MPos")
    if isinstance(mpos, list) and len(mpos) >= 3:
        device.position = [float(mpos[0]), float(mpos[1]), float(mpos[2])]


def refresh_position(
    device: QubotDevice, timeout: float = 2.0
) -> list[float] | None:
    """Query GRBL status (``?``), update and return :attr:`QubotDevice.position`.

    Performs one serial round-trip. Returns the updated position, or the
    previous value (possibly ``None``) if the report carried no ``MPos``.
    """
    _update_position_from_status(
        device, parse_status(get_status(device, timeout=timeout))
    )
    return device.position


def _check_response_queue_for_alarm(device: QubotDevice) -> None:
    """Drain the response queue and raise ``RuntimeError`` on any ``ALARM:N`` line.

    Called inside :func:`wait_until_idle` to catch alarms that arrive on the
    response queue (out-of-band with respect to ``?`` status polls). GRBL sends
    ``ALARM:N`` on the regular response channel, not as a ``<...>`` status
    report, so the status queue never sees it directly.
    """
    for line in device.drain_response_queue():
        if re.match(r"(?i)^alarm:\d+$", line.strip()):
            explanation = explain_grbl_response(line) or line
            raise RuntimeError(
                f"Qubot signalled alarm while waiting for idle: {explanation}"
            )


def wait_until_idle(
    device: QubotDevice,
    *,
    poll_interval: float = 0.05,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Poll GRBL status until the controller reports the ``Idle`` state.

    :param device: Open connection to the Qubot.
    :param poll_interval: Seconds between successive ``?`` polls.
    :param timeout: Maximum seconds to wait before giving up.
    :returns: The final parsed-status dict (whose ``state`` is ``"Idle"``).
    :raises RuntimeError: If GRBL reports an ``ALARM:N`` on either the status
        queue (``<Alarm|...>``) or the response queue (out-of-band ``ALARM:N``
        message, e.g. after a hard limit is triggered).
    :raises TimeoutError: If ``timeout`` elapses before the controller
        becomes idle. The message includes the last-seen state.

    Uses :func:`time.monotonic` for the deadline so it is robust against
    wall-clock changes.
    """
    logger.debug(
        "Waiting up to %.2fs for Qubot to become idle (poll=%.3fs)",
        timeout,
        poll_interval,
    )
    deadline = time.monotonic() + timeout
    last_status: dict[str, Any] = {"state": "Unknown", "raw": ""}
    while True:
        # Check for out-of-band ALARM messages on the response queue first.
        # GRBL sends ALARM:N on the regular response channel (not as a <...>
        # status report), and may stop responding to ? after a hard limit alarm.
        _check_response_queue_for_alarm(device)

        try:
            last_status = parse_status(get_status(device))
        except TimeoutError:
            # GRBL may stop responding to ? after a hard limit (ALARM:1).
            # Drain the response queue one more time to catch the alarm message
            # that arrived while we were waiting for the status report.
            _check_response_queue_for_alarm(device)
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Timed out after {timeout:.2f}s waiting for Qubot to become "
                    f"idle; last state was {last_status.get('state', 'Unknown')!r} "
                    f"(raw={last_status.get('raw', '')!r})"
                )
            time.sleep(poll_interval)
            continue

        _update_position_from_status(device, last_status)
        state = last_status.get("state", "Unknown")
        if state == "Idle":
            logger.info("Qubot reached state %s", state)
            return last_status
        if state == "Alarm":
            raise RuntimeError(
                "Qubot entered Alarm state while waiting for idle: "
                f"{last_status.get('raw', '')!r}"
            )
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"Timed out after {timeout:.2f}s waiting for Qubot to become "
                f"idle; last state was {state!r} "
                f"(raw={last_status.get('raw', '')!r})"
            )
        time.sleep(poll_interval)


# ---------------------------------------------------------------------------
# GRBL real-time commands (single-byte, no newline, no ok/error ack)
# ---------------------------------------------------------------------------
#
# All functions below send a single control byte that GRBL intercepts
# immediately. They do not wait for an acknowledgement; observe any resulting
# state change with :func:`get_status` (``?``). :func:`soft_reset` (``0x18``)
# lives near :func:`clear_and_reset` above.


def cycle_start(device: QubotDevice) -> None:
    """Cycle start / resume (``~``).

    Resumes from a feed hold, a closed safety-door / parking state, and the
    ``M0`` program-pause state. Ignored otherwise.
    """
    _send_realtime(device, ord("~"))


def feed_hold(device: QubotDevice) -> None:
    """Feed hold (``!``).

    Places GRBL into a HOLD (suspend) state; if in motion the machine
    decelerates to a stop first. Executes in IDLE, RUN or JOG states and is
    otherwise ignored. If jogging, this cancels the jog and flushes the jog
    planner buffer. Spindle and coolant are left running (only motion holds).
    """
    _send_realtime(device, ord("!"))


def safety_door(device: QubotDevice) -> None:
    """Trigger the safety-door behaviour (``0x84``).

    Immediately suspends into a DOOR state and disables the spindle and
    coolant; if in motion the machine decelerates to a stop first. Executes in
    IDLE, HOLD, RUN, HOMING or JOG states (during homing it halts and throws a
    homing alarm) and is otherwise ignored.
    """
    _send_realtime(device, 0x84)


def jog_cancel(device: QubotDevice) -> None:
    """Cancel the current jog (``0x85``).

    Immediately cancels an active jog via a feed hold and flushes any remaining
    jog commands from the buffer. Ignored if not in a JOG state. GRBL returns
    to IDLE (or DOOR if the safety door was ajar during the cancel).
    """
    _send_realtime(device, 0x85)


# ---- Feed overrides (do not affect rapids or jogs) ----


def feed_override_reset(device: QubotDevice) -> None:
    """Set feed override to 100% of the programmed rate (``0x90``)."""
    _send_realtime(device, 0x90)


def feed_override_increase_10(device: QubotDevice) -> None:
    """Increase feed override by 10% (``0x91``). Range is capped at 200%."""
    _send_realtime(device, 0x91)


def feed_override_decrease_10(device: QubotDevice) -> None:
    """Decrease feed override by 10% (``0x92``). Range floor is 10%."""
    _send_realtime(device, 0x92)


def feed_override_increase_1(device: QubotDevice) -> None:
    """Increase feed override by 1% (``0x93``). Range is capped at 200%."""
    _send_realtime(device, 0x93)


def feed_override_decrease_1(device: QubotDevice) -> None:
    """Decrease feed override by 1% (``0x94``). Range floor is 10%."""
    _send_realtime(device, 0x94)


# ---- Rapid overrides (only affect G0 / G28 / G30) ----


def rapid_override_full(device: QubotDevice) -> None:
    """Set rapid override to 100% full rate (``0x95``)."""
    _send_realtime(device, 0x95)


def rapid_override_half(device: QubotDevice) -> None:
    """Set rapid override to 50% of the rapid rate (``0x96``)."""
    _send_realtime(device, 0x96)


def rapid_override_quarter(device: QubotDevice) -> None:
    """Set rapid override to 25% of the rapid rate (``0x97``)."""
    _send_realtime(device, 0x97)


# ---- Spindle speed overrides ----


def spindle_override_reset(device: QubotDevice) -> None:
    """Set spindle override to 100% of the programmed speed (``0x99``)."""
    _send_realtime(device, 0x99)


def spindle_override_increase_10(device: QubotDevice) -> None:
    """Increase spindle override by 10% (``0x9A``). Range is capped at 200%."""
    _send_realtime(device, 0x9A)


def spindle_override_decrease_10(device: QubotDevice) -> None:
    """Decrease spindle override by 10% (``0x9B``). Range floor is 10%."""
    _send_realtime(device, 0x9B)


def spindle_override_increase_1(device: QubotDevice) -> None:
    """Increase spindle override by 1% (``0x9C``). Range is capped at 200%."""
    _send_realtime(device, 0x9C)


def spindle_override_decrease_1(device: QubotDevice) -> None:
    """Decrease spindle override by 1% (``0x9D``). Range floor is 10%."""
    _send_realtime(device, 0x9D)


# ---- Toggles ----


def toggle_spindle_stop(device: QubotDevice) -> None:
    """Toggle spindle stop (``0x9E``).

    Toggles the spindle enable/disable state, but only while in the HOLD
    state; otherwise ignored (this prevents accidental disabling mid-job).
    On resume via :func:`cycle_start`, the prior spindle state is restored
    after a short configurable delay.
    """
    _send_realtime(device, 0x9E)


def toggle_flood_coolant(device: QubotDevice) -> None:
    """Toggle flood coolant (``0xA0``).

    Toggles the flood-coolant state/output pin (equivalent to ``M8`` / ``M9``)
    while in IDLE, RUN or HOLD; otherwise ignored. The change is reflected in
    the ``$G`` parser state (:func:`get_parser_state`).
    """
    _send_realtime(device, 0xA0)


def toggle_mist_coolant(device: QubotDevice) -> None:
    """Toggle mist coolant (``0xA1``).

    Toggles the mist-coolant state/output pin (equivalent to ``M7`` / ``M9``)
    while in IDLE, RUN or HOLD; otherwise ignored. Requires the ``ENABLE_M7``
    compile-time option (disabled by default in stock GRBL).
    """
    _send_realtime(device, 0xA1)


# ---------------------------------------------------------------------------
# Qubot workflow macros (motion only)
# ---------------------------------------------------------------------------


def home_qubot(
    qubot: QubotDevice,
    *,
    wait: bool = True,
    timeout: float = 60.0,
    ensure_idle: bool = True,
) -> dict[str, Any] | None:
    """Home the Qubot (``$H``). Convenience wrapper around :func:`home_grbl`.

    :param qubot: Open serial connection to the Qubot.
    :param wait: When ``True`` (the default), block until the controller
        reports ``Idle`` and return the final parsed-status dict. When
        ``False``, return ``None`` immediately after issuing the command.
    :param timeout: Forwarded to :func:`wait_until_idle` when ``wait`` /
        ``ensure_idle`` is true. Defaults to 60s because homing can take a while.
    :param ensure_idle: When ``True`` (default), wait for Idle before issuing
        ``$H``. SiLA callers that poll Idle outside the feature lock set this
        to ``False``.
    """
    if ensure_idle:
        wait_until_idle(qubot, timeout=timeout)
    home_grbl(qubot)
    if wait:
        return wait_until_idle(qubot, timeout=timeout)
    return None


# ---------------------------------------------------------------------------
# Preconfigured positions (config/positions.csv)
# ---------------------------------------------------------------------------



def load_positions(path: str | Path | None = None) -> dict[tuple[str, str], Position]:
    """Load named positions from a CSV with columns ``Slot,Well,X,Y,Z``.

    Keys are ``(Slot, Well)`` strings exactly as they appear in the file
    (case-sensitive). Raises :class:`ValueError` when the file is missing
    required columns, contains non-numeric coordinates, or has duplicate keys.
    """
    csv_path = Path(path) if path is not None else DEFAULT_POSITIONS_PATH
    if not csv_path.is_file():
        raise FileNotFoundError(f"Positions CSV not found: {csv_path}")

    required = ("Slot", "Well", "X", "Y", "Z")
    positions: dict[tuple[str, str], Position] = {}
    with csv_path.open(newline="", encoding="utf-8") as fp:
        reader = csv.DictReader(fp)
        if reader.fieldnames is None:
            raise ValueError(f"Positions CSV has no header row: {csv_path}")
        missing = [name for name in required if name not in reader.fieldnames]
        if missing:
            raise ValueError(
                f"Positions CSV missing required columns {missing}: {csv_path}"
            )
        for row_num, row in enumerate(reader, start=2):
            slot = (row.get("Slot") or "").strip()
            well = (row.get("Well") or "").strip()
            if not slot or not well:
                raise ValueError(
                    f"Positions CSV row {row_num}: Slot and Well must be non-empty"
                )
            key = (slot, well)
            if key in positions:
                raise ValueError(
                    f"Positions CSV duplicate key Slot={slot!r} Well={well!r} "
                    f"at row {row_num}"
                )
            try:
                x = float(row["X"])
                y = float(row["Y"])
                z = float(row["Z"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Positions CSV row {row_num}: invalid X/Y/Z for "
                    f"Slot={slot!r} Well={well!r}"
                ) from exc
            positions[key] = Position(slot=slot, well=well, x=x, y=y, z=z)

    logger.info("Loaded %d positions from %s", len(positions), csv_path)
    return positions


def get_position(
    table: dict[tuple[str, str], Position],
    slot: str,
    well: str,
) -> Position:
    """Return the configured position for ``(slot, well)`` or raise ``KeyError``."""
    key = (slot, well)
    try:
        return table[key]
    except KeyError as exc:
        raise KeyError(
            f"Unknown configured position Slot={slot!r} Well={well!r}"
        ) from exc


def go_to_configured_position(
    qubot: QubotDevice,
    *,
    x: float,
    y: float,
    z: float,
    z_safe: float = -50.0,
    wait: bool = True,
    timeout: float = 30.0,
    ensure_idle: bool = True,
) -> dict[str, Any] | None:
    """Approach a preconfigured XYZ pose safely.

    Sequence: absolute mode, lift to ``z_safe``, travel XY, then move to
    ``z``. Soft-limit checks run inside :func:`move_rapid`.

    :param wait: When ``True`` (the default), block until Idle and return the
        parsed-status dict. When ``False``, return ``None`` immediately after
        queuing moves.
    :param timeout: Forwarded to :func:`wait_until_idle` when ``wait`` /
        ``ensure_idle`` is true.
    :param ensure_idle: When ``True`` (default), wait for Idle before the
        first move. SiLA callers that poll Idle outside the feature lock set
        this to ``False``.
    """
    if ensure_idle:
        wait_until_idle(qubot, timeout=timeout)
    set_absolute(qubot)
    move_rapid(qubot, z=z_safe)
    move_rapid(qubot, x=x, y=y)
    move_rapid(qubot, z=z)
    if wait:
        return wait_until_idle(qubot, timeout=timeout)
    return None


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------


def main() -> None:
    """Run a standalone connect/home/single-axis-move diagnostic demo."""
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    logger.info("Available serial ports:")
    for dev, desc, hwid in list_serial_ports():
        logger.info("  %s: %s [%s]", dev, desc, hwid)

    with connect_qubot() as qubot:
        wait_until_idle(qubot, timeout=60.0)

        # --- Diagnostic: dump all GRBL settings ---
        settings = get_settings(qubot)
        key_settings = {
            "$3  step dir invert":   settings.get(3),
            "$5  limit pin invert":  settings.get(5),
            "$20 soft limits":       settings.get(20),
            "$21 hard limits":       settings.get(21),
            "$22 homing enable":     settings.get(22),
            "$23 homing dir mask":   settings.get(23),
            "$27 homing pull-off":   settings.get(27),
            "$130 X max travel":     settings.get(130),
            "$131 Y max travel":     settings.get(131),
            "$132 Z max travel":     settings.get(132),
        }
        logger.info("Key GRBL settings:")
        for name, val in key_settings.items():
            logger.info("  %-24s = %s", name, val)

        # --- Diagnostic: exercise the newly added read-only query commands ---
        # These are all non-destructive and safe to run on every start-up.
        logger.info("Build info ($I): %s", get_build_info(qubot))
        logger.info("Parser state ($G): %s", get_parser_state(qubot))

        gcode_params = get_gcode_params(qubot)
        logger.info("G-code parameters ($#):")
        for name, val in gcode_params.items():
            logger.info("  %-6s = %s", name, val)

        startup_blocks = get_startup_blocks(qubot)
        logger.info("Startup blocks ($N): %s", startup_blocks or "(none)")

        # NOTE: The following commands mutate controller state / EEPROM and are
        # intentionally left commented out so the diagnostic demo stays safe:
        #   set_setting(qubot, 27, 5.0)          # $27=5.0
        #   set_build_info(qubot, "Mini-CVD Qubot")
        #   set_startup_block(qubot, 0, "G21 G54")
        #   toggle_check_mode(qubot)             # $C
        #   sleep_mode(qubot)                    # $SLP  (blocks until reset!)
        #   restore_settings(qubot)              # $RST=$
        #   restore_params(qubot)                # $RST=#
        #   restore_all(qubot)                   # $RST=*

        x_lim, y_lim, z_lim = settings.get(130), settings.get(131), settings.get(132)
        homing_dir = int(settings.get(23, 0))
        logger.info(
            "Homing dir mask $23=%d  (X homes to %s, Y homes to %s, Z homes to %s)",
            homing_dir,
            "max" if homing_dir & 1 else "min",
            "max" if homing_dir & 2 else "min",
            "max" if homing_dir & 4 else "min",
        )

        # After homing, machine is at the switch end (MPos=0).  Valid workspace
        # moves go in the direction AWAY from that switch.  If homing goes to
        # the positive (max) end the axis bit in $23 is set, so safe moves must
        # be negative.  If homing goes to the min end safe moves are positive.
        # Empirically determined safe workspace directions (with $27=5mm pull-off):
        #
        #   Axis | $23 homing | $3 motor inv | Safe GRBL dir | Status
        #   -----+------------+--------------+---------------+--------
        #   X    | to max     | not inverted | POSITIVE (+)  | ✓ confirmed
        #   Y    | to min     | inverted     | NEGATIVE (-)  | ✓ confirmed (positive = ALARM:1)
        #   Z    | to min     | inverted     | POSITIVE (+)  | ✓ confirmed
        #
        # Rule: safe direction = sign of the pull-off direction.
        #   After homing, the machine backs off from the switch.  The pull-off
        #   direction is the safe workspace direction.  Moving the opposite way
        #   brings the machine back toward the switch and re-triggers it at
        #   exactly the pull-off distance.
        step = 5.0
        target_x = min(step, (x_lim or 200) * 0.05)    # X: positive
        target_y = -min(step, (y_lim or 200) * 0.05)   # Y: negative
        target_z = min(step, (z_lim or 200) * 0.05)    # Z: positive
        logger.info(
            "Safe test target: X=%.3f  Y=%.3f  Z=%.3f mm", target_x, target_y, target_z
        )

        # --- Report the configured pull-off (read-only; assume it is correct) ---
        current_pulloff = settings.get(27, 1.0)
        logger.info("Configured pull-off $27=%.1f mm", current_pulloff)

        # --- Test each axis individually from home, all moves from X=0,Y=0,Z=0 ---
        # This diagnostic deliberately drives a POSITIVE Z (empirically the safe
        # workspace direction on this machine), which is outside the default
        # AxisLimits range for Z. Disable both GRBL soft limits and the in-memory
        # target validation for the duration of the test, then restore them.
        logger.warning(
            "DIAGNOSTIC: disabling GRBL soft limits for axis-move tests. "
            "Soft limits will be restored in the finally block."
        )
        set_soft_limits(qubot, enable=False)
        saved_limits = qubot.travel_limits
        qubot.travel_limits = None
        try:
            for axis_name, move_kwargs, ret_kwargs in [
                ("X", {"x": target_x}, {"x": 0}),
                ("Y", {"y": target_y}, {"y": 0}),
                ("Z", {"z": target_z}, {"z": 0}),
            ]:
                logger.info("Test %s only: %s=%.3f", axis_name, axis_name, list(move_kwargs.values())[0])
                move_rapid(qubot, **move_kwargs)
                wait_until_idle(qubot, timeout=30.0)
                logger.info("  %s succeeded — returning to 0", axis_name)
                move_rapid(qubot, **ret_kwargs)
                wait_until_idle(qubot, timeout=30.0)

            logger.info("All single-axis moves succeeded")

            # --- Test the new jogging command ($J=) ---
            # Incremental jog out and back on X so the machine ends at 0 again.
            logger.info("Jog test: +%.3f mm on X (incremental)", target_x)
            jog_axes(qubot, x=target_x, feed=1000, relative=True)
            wait_until_idle(qubot, timeout=30.0)
            jog_axes(qubot, x=-target_x, feed=1000, relative=True)
            wait_until_idle(qubot, timeout=30.0)
            logger.info("Jog test succeeded")

            # --- Test feed-hold / cycle-start real-time commands ---
            # Start a slow feed move, hold it mid-motion, then resume.
            logger.info("Feed-hold / cycle-start test")
            move_linear(qubot, x=target_x, feed=100)
            time.sleep(0.3)
            feed_hold(qubot)
            time.sleep(0.5)
            logger.info("  status while held: %s", get_status(qubot))
            cycle_start(qubot)
            wait_until_idle(qubot, timeout=30.0)
            move_rapid(qubot, x=0)
            wait_until_idle(qubot, timeout=30.0)
            logger.info("Feed-hold / cycle-start test succeeded")

            # --- Test feed-override real-time commands (state-only) ---
            # Overrides take effect immediately; reset back to 100% afterwards.
            logger.info("Feed-override test (increase/decrease/reset)")
            feed_override_increase_10(qubot)
            feed_override_decrease_1(qubot)
            feed_override_reset(qubot)
            logger.info("Feed-override test succeeded")
        finally:
            set_soft_limits(qubot, enable=True)
            qubot.travel_limits = saved_limits

        # --- Return home ---
        home_qubot(qubot)


if __name__ == "__main__":
    main()


