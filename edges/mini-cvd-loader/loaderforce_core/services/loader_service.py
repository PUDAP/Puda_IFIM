from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from loaderforce_core.common.exceptions import (
    AxisNotAvailableError,
    ConnectionError,
    ControllerAlarmError,
    MotionTimeoutError,
    NotConnectedError,
    ProtocolError,
)
from loaderforce_core.models.config import LoaderConfig, LogicalAxis
from loaderforce_core.transport.serial_transport import SerialTransport

_VALID_AXES: frozenset[str] = frozenset({"LEFT", "RIGHT", "POWDER"})
_FORCE_AXES: frozenset[str] = frozenset({"LEFT", "RIGHT"})

_HOME_IDLE_TIMEOUT_S = 600.0
_MOTION_IDLE_TIMEOUT_S = 60.0
_IDLE_POLL_INTERVAL_S = 0.05
_STATUS_READ_RETRY_TIMEOUT_S = 3.0
_DEFAULT_MOTION_FEEDRATE = 1000.0
_SOFT_RESET_SETTLE_S = 0.5
_HOLD_POLL_TIMEOUT_S = 5.0


def parse_status(report: str) -> dict[str, Any]:
    """Parse a GRBL status report string into a dict.

    Example::

        >>> parse_status("<Idle|MPos:0.000,0.000,0.000|FS:0,0>")
        {'raw': '<Idle|MPos:0.000,0.000,0.000|FS:0,0>',
         'state_full': 'Idle',
         'state': 'Idle',
         'MPos': [0.0, 0.0, 0.0],
         'FS': [0.0, 0.0]}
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


def _position_from_status(parsed: dict[str, Any]) -> tuple[float, float, float]:
    pos = parsed.get("MPos") or parsed.get("WPos")
    if isinstance(pos, list) and len(pos) >= 3:
        return float(pos[0]), float(pos[1]), float(pos[2])
    return 0.0, 0.0, 0.0


class LoaderService:
    def __init__(self, config: LoaderConfig) -> None:
        self._config = config
        self._transport = SerialTransport(config.port, config.baudrate, config.timeout)
        self._lock = threading.RLock()
        self._logger = logging.getLogger(__name__)
        self._motion_feedrate = _DEFAULT_MOTION_FEEDRATE
        self._pending_status_line: str | None = None

    @property
    def feedrate(self) -> float:
        """Current feedrate for MoveAbsolute / MoveRelative (GRBL F units)."""
        return self._motion_feedrate

    def set_feedrate(self, feedrate: float) -> None:
        """Set feedrate for subsequent MoveAbsolute / MoveRelative commands.

        Values > 0 select G1 with F{feedrate}; values <= 0 select rapid G0.
        """
        self._motion_feedrate = float(feedrate)
        self._logger.info("Loader motion feedrate set to %s", self._motion_feedrate)

    def connect(self) -> None:
        with self._lock:
            if self._transport.is_connected:
                return
            try:
                self._transport.connect()
                time.sleep(self._config.startup_delay_s)
                # Drop GRBL boot banner that arrives during the settle delay.
                self._drain_pending_acks_locked()
                self._logger.info("Loader connected on %s", self._config.port)
            except Exception as exc:
                raise ConnectionError(
                    f"Failed to connect loader on {self._config.port}: {exc}"
                ) from exc
        # Unlock if powered on into Alarm so subsequent $H* can run.
        try:
            self.send_command("$X")
        except ProtocolError as exc:
            self._logger.debug("Startup unlock $X skipped/failed: %s", exc)

    def disconnect(self) -> None:
        with self._lock:
            if self._transport.is_connected:
                self._transport.disconnect()
                self._logger.info("Loader disconnected")

    def reconnect(self) -> None:
        with self._lock:
            self.disconnect()
            self.connect()

    def send_command(self, command: str, read_response: bool = True) -> str:
        with self._lock:
            self._require_connection()
            try:
                self._transport.write_line(command)
                time.sleep(self._config.command_delay_s)
                if not read_response:
                    return ""
                response = self._transport.read_line()
                self._logger.info(
                    "Loader command: %s | response: %s", command, response
                )
                return response
            except ProtocolError:
                raise
            except Exception as exc:
                raise ProtocolError(
                    f"Loader command failed ({command}): {exc}"
                ) from exc

    def get_status(self) -> dict[str, Any]:
        """Issue GRBL realtime ``?`` and return the parsed status dict.

        Discards non-status lines (e.g. a deferred ``ok`` from ``$H*``) so they
        do not steal the status report from the serial buffer.
        """
        with self._lock:
            self._require_connection()
            try:
                if self._pending_status_line is not None:
                    report = self._pending_status_line
                    self._pending_status_line = None
                else:
                    self._drain_pending_acks_locked()
                    self._transport.write_bytes(b"?")
                    report = self._read_status_report_locked()
            except ProtocolError:
                raise
            except ControllerAlarmError:
                raise
            except Exception as exc:
                raise ProtocolError(f"Loader status query failed: {exc}") from exc
        parsed = parse_status(report)
        self._logger.debug(
            "Loader status: state=%s raw=%s", parsed.get("state"), parsed.get("raw")
        )
        return parsed

    def _drain_pending_acks_locked(self) -> None:
        """Discard leftover ``ok`` / ``error`` / banner bytes already in the UART buffer.

        Caller must hold ``self._lock``. Does not block when the buffer is empty.
        Status reports are stashed for the next :meth:`get_status` call.
        """
        while self._transport.in_waiting > 0:
            try:
                line = self._transport.read_line()
            except ProtocolError:
                break
            lower = line.strip().lower()
            if line.startswith("<"):
                self._pending_status_line = line
                self._logger.debug(
                    "Drain stashed status report while clearing acks: %r", line
                )
                return
            if lower.startswith("alarm:"):
                raise ControllerAlarmError(
                    f"Loader alarm while draining serial ack: {line}"
                )
            self._logger.debug("Drained serial line: %r", line)

    def _read_status_report_locked(self) -> str:
        """Read lines until a GRBL ``<...>`` status report (caller holds lock).

        Retries empty serial timeouts briefly — USB adapters sometimes miss the
        first realtime reply while ``$H*`` is starting.
        """
        deadline = time.monotonic() + _STATUS_READ_RETRY_TIMEOUT_S
        while True:
            try:
                line = self._transport.read_line()
            except ProtocolError:
                if time.monotonic() >= deadline:
                    raise
                continue
            if line.startswith("<"):
                return line
            lower = line.strip().lower()
            if lower.startswith("alarm:"):
                raise ControllerAlarmError(f"Loader alarm during status query: {line}")
            self._logger.debug("Skipping non-status serial line: %r", line)
            if time.monotonic() >= deadline:
                raise ProtocolError(
                    "Timed out waiting for GRBL status report after realtime ?"
                )

    def get_machine_state(self) -> str:
        if not self.is_connected:
            return "Disconnected"
        return str(self.get_status().get("state") or "Unknown")

    def get_machine_position(self) -> tuple[float, float, float]:
        if not self.is_connected:
            return 0.0, 0.0, 0.0
        return _position_from_status(self.get_status())

    def wait_until_idle(
        self,
        poll_interval: float = _IDLE_POLL_INTERVAL_S,
        timeout: float = _MOTION_IDLE_TIMEOUT_S,
    ) -> dict[str, Any]:
        """Poll status until Idle; raise on timeout or Alarm.

        Does not hold the serial lock across sleep intervals.
        """
        if poll_interval <= 0:
            raise ValueError("poll_interval must be > 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")

        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {"state": "Unknown", "raw": ""}
        while time.monotonic() < deadline:
            try:
                last = self.get_status()
            except ProtocolError as exc:
                # Transient empty reads (1s port timeout) must not abort a long wait.
                self._logger.debug("Status poll failed during wait_until_idle: %s", exc)
                time.sleep(poll_interval)
                continue
            state = str(last.get("state") or "Unknown")
            if state == "Idle":
                return last
            if state == "Alarm":
                raise ControllerAlarmError(
                    f"Loader entered Alarm state while waiting for Idle "
                    f"(raw={last.get('raw')!r})"
                )
            time.sleep(poll_interval)

        raise MotionTimeoutError(
            f"Loader did not reach Idle within {timeout}s "
            f"(last_state={last.get('state')!r}, raw={last.get('raw')!r})"
        )

    def home_x(self) -> str:
        """Legacy helper: home LEFT (X) axis."""
        return self.home_axis("LEFT")

    def set_absolute_mode(self) -> str:
        return self.send_command("G90")

    def set_relative_mode(self) -> str:
        return self.send_command("G91")

    def move_x_rapid(self, x_mm: float) -> str:
        """Legacy helper: rapid move on LEFT (X) axis."""
        physical = self.resolve_axis("LEFT")
        return self.send_command(f"G0 {physical}{x_mm}")

    def move_x_feed(self, x_mm: float, feedrate: float) -> str:
        """Legacy helper: feed move on LEFT (X) axis."""
        physical = self.resolve_axis("LEFT")
        return self.send_command(f"G1 {physical}{x_mm} F{feedrate}")

    def move_absolute(self, x_mm: float) -> str:
        """Legacy helper: absolute rapid move on LEFT (X) axis."""
        return self.move_axis_absolute("LEFT", x_mm)

    def move_relative(self, delta_x_mm: float) -> str:
        """Legacy helper: relative rapid move on LEFT (X) axis."""
        return self.move_axis_relative("LEFT", delta_x_mm)

    def push_controlled(self, target_x_mm: float, feedrate: float) -> str:
        """Legacy helper: controlled push on LEFT (X) axis."""
        return self.push_axis_controlled("LEFT", target_x_mm, feedrate)

    # --- Logical-axis API (LEFT=X, RIGHT=Z, POWDER=Y) ---

    def _normalize_axis(self, axis: str) -> LogicalAxis:
        normalized = axis.strip().upper()
        if normalized not in _VALID_AXES:
            raise AxisNotAvailableError(
                f"Unknown axis: {axis}. Valid axes: LEFT, RIGHT, POWDER"
            )
        return normalized  # type: ignore[return-value]

    def resolve_axis(self, axis: str) -> str:
        """Resolve logical axis (LEFT/RIGHT/POWDER) to physical G-code letter."""
        logical = self._normalize_axis(axis)
        mapping = self._config.axis_mapping
        if logical == "LEFT":
            return mapping.left_axis
        if logical == "RIGHT":
            return mapping.right_axis
        return mapping.powder_axis

    def resolve_home_command(self, axis: str) -> str:
        """Resolve logical axis to its homing command."""
        logical = self._normalize_axis(axis)
        mapping = self._config.axis_mapping
        if logical == "LEFT":
            return mapping.left_home_command
        if logical == "RIGHT":
            return mapping.right_home_command
        return mapping.powder_home_command

    def home_axis(self, axis: str) -> str:
        """Home the specified logical axis and wait until Idle.

        GRBL ``$H*`` does not acknowledge with ``ok`` until the cycle finishes.
        Send the home command without waiting for that ack, poll realtime status
        until Idle, then drain any leftover ``ok`` from the serial buffer.
        """
        home_cmd = self.resolve_home_command(axis)
        with self._lock:
            self._require_connection()
            try:
                self._transport.write_line(home_cmd)
                time.sleep(self._config.command_delay_s)
            except Exception as exc:
                raise ProtocolError(
                    f"Loader command failed ({home_cmd}): {exc}"
                ) from exc
            self._logger.info("Loader command: %s | (awaiting Idle)", home_cmd)

        parsed = self.wait_until_idle(timeout=_HOME_IDLE_TIMEOUT_S)
        self._drain_pending_acks()
        raw = str(parsed.get("raw") or "")
        self._logger.info(
            "Loader home %s complete: state=%s raw=%s",
            home_cmd,
            parsed.get("state"),
            raw,
        )
        return raw or "Idle"

    def _drain_pending_acks(self) -> None:
        """Discard leftover ``ok`` / ``error`` lines without blocking on empty port."""
        with self._lock:
            if not self._transport.is_connected:
                return
            self._drain_pending_acks_locked()

    def home_all_axes(self) -> None:
        """Home LEFT (X) and RIGHT (Z) in sequence (POWDER/Y skipped on init)."""
        for axis in ("RIGHT", "LEFT"):
            self._logger.info("Homing loader axis %s", axis)
            self.home_axis(axis)
        self._logger.info("Loader axes homed (LEFT/RIGHT); POWDER skipped")

    def move_axis_absolute(
        self,
        axis: str,
        position_mm: float,
        *,
        timeout: float = _MOTION_IDLE_TIMEOUT_S,
    ) -> str:
        """Move logical axis to absolute position using stored feedrate; wait until Idle."""
        physical = self.resolve_axis(axis)
        with self._lock:
            self.set_absolute_mode()
            response = self.send_command(self._motion_command(physical, position_mm))
        self.wait_until_idle(timeout=timeout)
        return response

    def move_axis_relative(self, axis: str, delta_mm: float) -> str:
        """Move logical axis by relative delta using stored feedrate; wait until Idle."""
        physical = self.resolve_axis(axis)
        with self._lock:
            self.set_relative_mode()
            response = self.send_command(self._motion_command(physical, delta_mm))
        self.wait_until_idle(timeout=_MOTION_IDLE_TIMEOUT_S)
        return response

    def _motion_command(self, physical: str, value_mm: float) -> str:
        """Build G0 (rapid) or G1 F… from the stored motion feedrate."""
        if self._motion_feedrate > 0:
            return f"G1 {physical}{value_mm} F{self._motion_feedrate}"
        return f"G0 {physical}{value_mm}"

    def push_axis_controlled(
        self, axis: str, position_mm: float, feedrate: float
    ) -> str:
        """Move logical axis with controlled feedrate and wait until Idle."""
        physical = self.resolve_axis(axis)
        with self._lock:
            self.set_absolute_mode()
            response = self.send_command(f"G1 {physical}{position_mm} F{feedrate}")
        self.wait_until_idle(timeout=_MOTION_IDLE_TIMEOUT_S)
        return response

    def feed_hold(self) -> None:
        """GRBL realtime feed hold (``!``). Does not wait for acknowledgement."""
        with self._lock:
            self._require_connection()
            self._transport.write_bytes(b"!")
            self._logger.info("Loader feed hold (!)")

    def soft_reset(self) -> None:
        """GRBL soft reset (``0x18``); settle and drain startup greeting bytes."""
        with self._lock:
            self._require_connection()
            self._transport.write_bytes(b"\x18")
            time.sleep(max(_SOFT_RESET_SETTLE_S, self._config.startup_delay_s))
            self._transport.reset_input_buffer()
            self._logger.info("Loader soft reset (0x18)")

    def start_axis_absolute_feed(
        self, axis: str, position_mm: float, feedrate: float
    ) -> str:
        """Start absolute G1 toward position; return when G-code is accepted (not Idle)."""
        if feedrate <= 0:
            raise ValueError("feedrate must be > 0 for start_axis_absolute_feed")
        physical = self.resolve_axis(axis)
        with self._lock:
            self.set_absolute_mode()
            return self.send_command(f"G1 {physical}{position_mm} F{feedrate}")

    def _wait_for_states(
        self,
        states: frozenset[str],
        *,
        poll_interval: float,
        timeout: float,
    ) -> dict[str, Any]:
        """Poll status until state is in ``states``; raise on Alarm or timeout."""
        if poll_interval <= 0:
            raise ValueError("poll_interval must be > 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")

        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {"state": "Unknown", "raw": ""}
        while time.monotonic() < deadline:
            last = self.get_status()
            state = str(last.get("state") or "Unknown")
            if state in states:
                return last
            if state == "Alarm":
                raise ControllerAlarmError(
                    f"Loader entered Alarm state while waiting for {sorted(states)} "
                    f"(raw={last.get('raw')!r})"
                )
            time.sleep(poll_interval)

        raise MotionTimeoutError(
            f"Loader did not reach {sorted(states)} within {timeout}s "
            f"(last_state={last.get('state')!r}, raw={last.get('raw')!r})"
        )

    def _abort_motion_to_idle(
        self, *, poll_interval: float, timeout: float
    ) -> dict[str, Any]:
        """Feed hold, soft-reset planner, return to Idle (unlock if Alarm)."""
        deadline = time.monotonic() + timeout
        self.feed_hold()
        remaining = max(deadline - time.monotonic(), 0.01)
        hold_timeout = min(_HOLD_POLL_TIMEOUT_S, remaining)
        self._wait_for_states(
            frozenset({"Hold", "Idle"}),
            poll_interval=poll_interval,
            timeout=hold_timeout,
        )
        self.soft_reset()
        remaining = max(deadline - time.monotonic(), 0.01)
        try:
            return self.wait_until_idle(poll_interval=poll_interval, timeout=remaining)
        except ControllerAlarmError:
            # Soft reset mid-cycle can alarm; unlock and re-check Idle.
            self.send_command("$X")
            remaining = max(deadline - time.monotonic(), 0.01)
            return self.wait_until_idle(poll_interval=poll_interval, timeout=remaining)

    def move_until_force(
        self,
        axis: str,
        target_position_mm: float,
        feedrate: float,
        force_threshold: float,
        read_force: Callable[[], float],
        poll_interval: float = _IDLE_POLL_INTERVAL_S,
        timeout: float = _MOTION_IDLE_TIMEOUT_S,
    ) -> dict[str, Any]:
        """G1 toward target; stop on force threshold or when target Idle is reached.

        ``read_force`` is called each poll (typically the matching ForceSensorService).
        Returns dict with stop_reason ("ForceThreshold" | "TargetReached"), final_force,
        x, y, z, and status.
        """
        logical = self._normalize_axis(axis)
        if logical not in _FORCE_AXES:
            raise AxisNotAvailableError(
                f"MoveUntilForce supports LEFT and RIGHT only; got {axis!r}"
            )
        if poll_interval <= 0:
            raise ValueError("poll_interval must be > 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        if force_threshold < 0:
            raise ValueError("force_threshold must be >= 0")

        self.start_axis_absolute_feed(logical, target_position_mm, feedrate)

        deadline = time.monotonic() + timeout
        last_force = 0.0
        last_status: dict[str, Any] = {"state": "Unknown", "raw": ""}

        while time.monotonic() < deadline:
            last_force = float(read_force())
            if abs(last_force) >= force_threshold:
                remaining = max(deadline - time.monotonic(), 0.01)
                status = self._abort_motion_to_idle(
                    poll_interval=poll_interval, timeout=remaining
                )
                x, y, z = _position_from_status(status)
                self._logger.info(
                    "MoveUntilForce(%s) stopped on force=%s threshold=%s pos=(%s,%s,%s)",
                    logical,
                    last_force,
                    force_threshold,
                    x,
                    y,
                    z,
                )
                return {
                    "stop_reason": "ForceThreshold",
                    "final_force": last_force,
                    "x": x,
                    "y": y,
                    "z": z,
                    "status": status,
                }

            last_status = self.get_status()
            state = str(last_status.get("state") or "Unknown")
            if state == "Alarm":
                raise ControllerAlarmError(
                    f"Loader entered Alarm during MoveUntilForce "
                    f"(raw={last_status.get('raw')!r}, force={last_force})"
                )
            if state == "Idle":
                x, y, z = _position_from_status(last_status)
                self._logger.info(
                    "MoveUntilForce(%s) reached target force=%s threshold=%s "
                    "pos=(%s,%s,%s)",
                    logical,
                    last_force,
                    force_threshold,
                    x,
                    y,
                    z,
                )
                return {
                    "stop_reason": "TargetReached",
                    "final_force": last_force,
                    "x": x,
                    "y": y,
                    "z": z,
                    "status": last_status,
                }

            time.sleep(poll_interval)

        raise MotionTimeoutError(
            f"MoveUntilForce timed out after {timeout}s "
            f"(last_force={last_force}, threshold={force_threshold}, "
            f"last_state={last_status.get('state')!r})"
        )

    @property
    def config(self) -> LoaderConfig:
        """Get loader configuration."""
        return self._config

    @property
    def is_connected(self) -> bool:
        return self._transport.is_connected

    def _require_connection(self) -> None:
        if not self._transport.is_connected:
            raise NotConnectedError("Loader serial connection is not open")


