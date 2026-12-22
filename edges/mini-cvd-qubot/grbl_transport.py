"""Serial transactions, status framing and fault handling for the Qubot gantry."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isfinite
from typing import Any

import serial
from qubot.gantry import GrblHALController
from serial import SerialException, SerialTimeoutException

WRITE_TIMEOUT = 0.1


def parse_status(report: str) -> dict[str, Any]:
    """Parse numeric GRBL fields while preserving raw input and state subcodes."""
    result: dict[str, Any] = {"raw": report}
    text = report.strip()
    if not (text.startswith("<") and text.endswith(">")):
        result["state"] = "Unknown"
        return result

    state, *fields = text[1:-1].split("|")
    result["state"] = state.split(":", 1)[0] or "Unknown"
    if not state:
        return result
    result["state_full"] = state

    for field in fields:
        if ":" not in field:
            continue
        key, _, value = field.partition(":")
        try:
            result[key] = [float(v) for v in value.split(",")]
        except ValueError:
            result[key] = value
    return result


class _WriteNotStarted(SerialTimeoutException):
    """No bytes sent, so no delayed response can arrive for this request."""


class MiniCvdGantry(GrblHALController):
    """Adapt qubot-drivers 0.1.2 to mixed realtime and line replies on Windows."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Acquire with a timeout before super().execute() enters the same lock.
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self.write_sequence = 0
        self._reset_session()

    def _reset_session(self) -> None:
        self._receive_buffer = b""
        self.recovery_reason = ""
        self.fault_at: str | None = None
        self._startup_status = True
        self._alarm_locked = False

    def connect(self) -> None:
        """Configure the closed port once. Leave startup records for safety checks."""
        if self.is_connected:
            raise SerialException("GRBL port already open; refusing implicit reconnect")
        if not self.port_name:
            raise ValueError("Missing GRBL serial port")
        # Package connect drains startup alarms and has no write deadline.
        # Configure the Windows port once, before opening it.
        port = serial.Serial(port=None, baudrate=self.baudrate, timeout=0,
                             write_timeout=WRITE_TIMEOUT)
        try:
            port.port = self.port_name
            port.dtr = self._dtr
            port.rts = self._rts
            port.open()
            time.sleep(self._boot_wait)
        except BaseException:
            port.close()
            raise
        self._serial = port
        self._reset_session()

    def _receive_records(self) -> list[str]:
        """Frame complete records while retaining partial tails across reads."""
        waiting = self._serial.in_waiting
        if waiting:
            self._receive_buffer += self._serial.read(waiting)
        records = []
        while self._receive_buffer:
            self._receive_buffer = self._receive_buffer.lstrip(b"\r\n")
            match = re.match(rb"<[^>]*>|(?!<)[^\r\n]+[\r\n]", self._receive_buffer)
            if not match:
                break
            records.append(match[0].decode("ascii", errors="replace").strip())
            self._receive_buffer = self._receive_buffer[match.end():]
        return records

    def _check_receive_safety(self, records: list[str]) -> None:
        for record in records:
            if record == "[MSG:Reset to continue]":
                raise SerialException(f"GRBL critical limit lockout; supervised reset required: {record!r}")
            if re.match(r"Grbl\b", record):
                raise SerialException(f"GRBL restarted; reconnect and re-homing required: {record!r}")
            if re.match(r"(?:ALARM:|<Alarm[|:>])", record, re.IGNORECASE):
                raise SerialException(f"GRBL Alarm; reconnect and re-homing required: {record!r}")

    def _build_command(self, command: str, value: str | None = None) -> str:
        # The realtime status poll must be a single byte.
        return command if command == "?" else super()._build_command(command, value)

    def _send_command(self, command: str) -> None:
        # The generic sender purges pending alarms and swallows write errors.
        self._write_bytes(command.encode("ascii"), deadline=self._deadline)

    def _write_bytes(self, payload: bytes, *, deadline: float | None = None) -> None:
        # Windows pyserial shares an overlapped-write object. Serialize only
        # the write, never hold this lock while waiting for a GRBL response.
        deadline = time.monotonic() + 1.0 if deadline is None else deadline
        remaining = min(1.0, deadline - time.monotonic())
        if remaining <= 0 or not self._write_lock.acquire(timeout=remaining):
            raise _WriteNotStarted("GRBL write lock deadline expired")
        try:
            port = self._serial
            if port is None or not port.is_open:
                raise SerialException("GRBL serial port is not open")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _WriteNotStarted("GRBL write deadline expired")
            if remaining < port.write_timeout:
                raise _WriteNotStarted("Insufficient GRBL write budget")
            self.write_sequence += 1
            count = port.write(payload)
            if count != len(payload):
                raise SerialTimeoutException(f"Incomplete GRBL write: {count}/{len(payload)} bytes")
        finally:
            self._write_lock.release()

    def _drain_pending(self, deadline: float) -> None:
        # Consume pending async events before writing. Old status/ACK
        # records cannot establish freshness for the next transaction.
        while self._serial.in_waiting or self._receive_buffer:
            self._check_receive_safety(self._receive_records())
            if time.monotonic() >= deadline:
                raise SerialTimeoutException("GRBL pending input deadline expired; reconnect required")
            if self._receive_buffer and not self._serial.in_waiting:
                time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))

    @staticmethod
    def _stationary_alarm(records: list[str]) -> bool:
        """Only a single stationary startup report can represent an existing lock."""
        if len(records) != 1 or not records[0].startswith("<Alarm|MPos:") or "|Pn:" in records[0]:
            return False
        alarm = parse_status(records[0])
        pos = alarm.get("MPos")
        return (isinstance(pos, list) and len(pos) == 3 and all(map(isfinite, pos))
                and alarm.get("FS") == [0, 0])

    def _accept_reply(self, command: str, result: str) -> None:
        if command == "?" and not result.startswith("<Alarm|"):
            if self._alarm_locked:
                raise SerialException(f"GRBL left Alarm without explicit recovery: {result!r}")
            self._startup_status = False
        elif command in {"$H", "$X"} and result.splitlines()[-1] == "ok":
            self._alarm_locked = False
            self._startup_status = False
        elif command not in {"?", "$I", "$$"}:
            self._startup_status = False

    def _read_response(self, timeout: float | None = None) -> str:
        """Keep status frames separate from acknowledgements, including split alarms."""
        command, deadline = self._command, self._deadline
        response = []
        result = None
        while time.monotonic() < deadline:
            records = self._receive_records()
            if (command == "?" and self._startup_status and not response
                    and result is None and self._stationary_alarm(records)):
                self._alarm_locked = True
                result = records[0]
                records = []
            if self._alarm_locked and result is not None and records:
                raise SerialException(f"Unexpected input after locked GRBL status: {records!r}")
            self._check_receive_safety(records)
            for record in records:
                if record.startswith("<"):
                    if command == "?":
                        result = record
                else:
                    response.append(record)
                    if command != "?" and (record == "ok" or record.startswith("error:")):
                        result = "\n".join(response)
            # Check every pending async event, including partial tails,
            # before accepting a reply or admitting another transaction.
            if result is not None and not self._receive_buffer and not self._serial.in_waiting:
                self._accept_reply(command, result)
                return result
            if not self._serial.in_waiting:
                time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
        raise SerialTimeoutException(
            f"GRBL {command!r} reply timeout after {timeout}s; received={response!r}; partial={self._receive_buffer!r}"
        )

    @contextmanager
    def _transaction(self, timeout: float | None) -> Iterator[float]:
        """Share one deadline and first-fault handling across serial exchanges."""
        timeout = self._timeout if timeout is None else timeout
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("GRBL timeout must be finite and positive")
        deadline = time.monotonic() + timeout
        if not self._lock.acquire(timeout=timeout):
            raise SerialTimeoutException("GRBL transaction lock deadline expired")
        try:
            if self.recovery_reason:
                raise SerialException(f"GRBL recovery required; reconnect before commands. Original fault: {self.recovery_reason}")
            if not self.is_connected:
                raise SerialException("GRBL serial port is not open")
            self._drain_pending(deadline)
            yield deadline
        except _WriteNotStarted:
            raise
        except OSError as exc:
            # A late reply cannot be matched to a future request. Preserve the first fault.
            if not self.recovery_reason:
                self.fault_at = datetime.now(timezone.utc).isoformat()
                self.recovery_reason = str(exc) or type(exc).__name__
                self._logger.error("GRBL transport recovery latched: %s", self.recovery_reason)
            if isinstance(exc, SerialException):
                raise
            raise SerialException(self.recovery_reason) from exc
        finally:
            self._lock.release()

    def execute(self, command: str, value: str | None = None, timeout: float | None = None) -> str:
        """Use the package transaction with a deadline covering lock, write and read."""
        with self._transaction(timeout) as deadline:
            if self._alarm_locked and (value is not None or command not in {"?", "$I", "$$", "$H", "$X"}):
                raise RuntimeError("GRBL locked; only status, configuration reads and explicit recovery allowed")
            self._command, self._deadline = command, deadline
            return super().execute(command, value, timeout)

    def poll_idle_status(self, previous_position: list[float], timeout: float) -> str:
        """Resynchronize an uncertain background status write once, within the poll deadline."""
        with self._transaction(timeout) as deadline:
            self._command, self._deadline = "?", deadline
            try:
                self._write_bytes(b"?", deadline=deadline)
            except _WriteNotStarted:
                raise
            except SerialTimeoutException as exc:
                self._logger.warning("Idle GRBL status write on %s failed (%s). Checking parser state.",
                                     self.port_name, exc)
                # GRBL services pending realtime requests before dispatching a complete
                # line. The tagged $G response and its ok delimit any late status.
                self._command = "$G"
                try:
                    self._send_command(self._build_command("$G"))
                    marker = self._read_response(timeout)
                    if not re.fullmatch(r"\[GC:[^\]\r\n]+\]\nok", marker):
                        raise SerialException(f"Unexpected parser state during idle poll recovery: {marker!r}")
                    self._command = "?"
                    self._write_bytes(b"?", deadline=deadline)
                    report = self._read_response(timeout)
                except _WriteNotStarted as recovery_error:
                    # The original status byte might already be on the wire.
                    raise SerialException("Idle poll recovery exceeded its write budget") from recovery_error
                status = parse_status(report)
                if (status.get("state_full") != "Idle" or status.get("Pn")
                        or status.get("MPos") != previous_position or status.get("FS") != [0, 0]):
                    raise SerialException(f"Idle poll recovery could not verify the stationary gantry: {report}")
                self._logger.info("Recovered idle GRBL telemetry on %s at %s", self.port_name, previous_position)
                return report
            return self._read_response(timeout)

    def reset_and_wait_for_banner(self) -> None:
        """Accept one firmware restart banner only after our supervised reset write."""
        with self._transaction(self._timeout) as deadline:
            self._write_bytes(b"\x18", deadline=deadline)
            saw_banner = False
            while time.monotonic() < deadline:
                for record in self._receive_records():
                    if not saw_banner and re.fullmatch(r"Grbl 1\.1h(?: \['\$' for help\])?", record):
                        saw_banner = True
                    else:
                        self._check_receive_safety([record])
                        if record != "[MSG:'$H'|'$X' to unlock]":
                            raise SerialException(f"Unexpected GRBL reset reply: {record!r}")
                if saw_banner and not self._receive_buffer and not self._serial.in_waiting:
                    self._startup_status = True
                    self._alarm_locked = False
                    return
                if not self._serial.in_waiting:
                    time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
            raise SerialTimeoutException("Timed out waiting for a complete GRBL reset banner")

    def send_realtime(self, command: bytes) -> None:
        # Resume and overrides bypass execute(). Keep stop requests and the
        # explicit supervised reset available even after a transport fault.
        if (self.recovery_reason or self._alarm_locked) and command not in {b"!", b"\x84", b"\x85", b"\x18"}:
            raise SerialException(f"GRBL recovery required: {self.recovery_reason}")
        self._write_bytes(command)

    def halt(self) -> None:
        self.send_realtime(b"!")
