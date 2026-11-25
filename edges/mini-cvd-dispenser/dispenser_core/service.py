"""High-level service API for the powder dispenser."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from .exceptions import (
    DispenserAlreadyConnectedError,
    DispenserBusyError,
    DispenserConnectionError,
    DispenserDoseError,
    DispenserNotConnectedError,
    DispenserProtocolError,
)
from .models import (
    Command,
    DispenserConfig,
    ErrorCode,
    PauseTime,
    Status1Result,
    Status2Result,
    VibrationLevel,
    VibrationTime,
)
from .transport import DispenserTransport

logger = logging.getLogger(__name__)

# Feedback command codes reported by the dispenser.
_CYCLE_FEEDBACK = 0xF9  # per-cycle completion: EF F9 00 F9 FE
_ERROR_CODES = {int(code) for code in ErrorCode}


class DispenserService:
    """Owns the connection lifecycle and exposes dispenser operations."""

    def __init__(self, config: DispenserConfig) -> None:
        self._config = config
        self._transport = DispenserTransport(
            config.port, config.baudrate, config.timeout
        )
        # Guarantees a single exclusive operation on the serial port at a time.
        self._lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._transport.is_connected

    def is_reachable(self) -> bool:
        """Best-effort check that the dispenser can be reached.

        Because the server holds no persistent connection between commands
        (each command opens and closes the port on demand), a static
        "is the handle open" flag is meaningless -- it is almost always
        ``False`` while the device is idle. This performs a lightweight probe
        instead:

        * If an operation currently holds the lock, the device is in use and
          therefore reachable -> ``True``.
        * Otherwise, briefly open and close the serial port. Success means the
          device is present and reachable; a connection failure means it is
          not.
        """
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            # Another operation owns the port, so the device is reachable.
            return True
        try:
            self._transport.connect()
            return True
        except DispenserConnectionError:
            return False
        finally:
            if self._transport.is_connected:
                self._transport.disconnect()
            self._lock.release()

    def connect(self) -> None:
        if self._transport.is_connected:
            raise DispenserAlreadyConnectedError(
                f"Already connected on {self._config.port}; disconnect first."
            )
        self._transport.connect()
        logger.info("Dispenser connected on %s", self._config.port)

    def disconnect(self) -> None:
        self._transport.disconnect()
        logger.info("Dispenser disconnected from %s", self._config.port)

    @contextmanager
    def session(self) -> Iterator[None]:
        """Own the full connect -> operate -> disconnect lifecycle for one task.

        The connection is opened for the duration of the operation and closed
        immediately afterwards. Exclusivity is enforced with a non-blocking
        lock: if another operation is already in progress, this raises
        :class:`DispenserBusyError` right away instead of waiting.
        """
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            raise DispenserBusyError(
                "Another operation is already in progress on this dispenser."
            )
        try:
            self.connect()
            yield
        finally:
            if self.is_connected:
                self.disconnect()
            self._lock.release()

    def _require_connection(self) -> None:
        if not self._transport.is_connected:
            raise DispenserNotConnectedError("Dispenser is not connected")

    def dose(
        self,
        cycles: int,
        on_cycle_complete: Optional[Callable[[int], None]] = None,
    ) -> None:
        """Trigger dosing for the given number of cycles (command 0x46).

        The device must be re-triggered with the count reduced by one after
        each step (N, N-1, ..., 1). Intermediate steps (remaining > 1) return
        only an ACK and physically dose once; cycle-complete ``0xF9`` is
        emitted only after the final remaining=1 command.

        Frame exchange:
            remaining > 1:
                TX  EF 46 <remaining> <chk> FE
                RX  EF 46 <remaining> <chk> FE   ← echo / ACK
                (settle ``dose_inter_cycle_s``; no 0xF9)
            remaining == 1:
                TX  EF 46 01 <chk> FE
                RX  EF 46 01 <chk> FE            ← echo / ACK
                RX  EF F9 00 F9 FE               ← cycle completion

        Args:
            cycles: Number of dosing cycles (1-99).
            on_cycle_complete: Optional callback invoked after each cycle with
                the number of cycles completed so far (1-based). Enables progress
                reporting for callers such as the SiLA observable command.
        """
        self._require_connection()
        if not 0x01 <= cycles <= 0x63:
            raise ValueError(f"cycles must be between 1 and 99, got {cycles}")

        logger.info("Dosing %d cycle(s), countdown to remaining=1", cycles)
        for remaining in range(cycles, 0, -1):
            if remaining != cycles:
                time.sleep(self._config.command_delay_s)
            cmd, _ = self._transport.send(Command.DOSE, remaining)
            if remaining == 1:
                self._consume_dose_cycle_response(cmd)
            else:
                self._expect_ack_skipping_f9(cmd, Command.DOSE)
                time.sleep(self._config.dose_inter_cycle_s)
            done = cycles - remaining + 1
            logger.info("Dose cycle %d/%d completed", done, cycles)
            if on_cycle_complete is not None:
                on_cycle_complete(done)

    def dose_once(self) -> None:
        """Run a single final dose cycle via :meth:`dose`.

        Equivalent to ``dose(1)`` (TX remaining=1, wait for ACK and ``0xF9``).
        """
        self.dose(1)

    def set_pause_time(self, pause_time: PauseTime) -> None:
        """Set the pause time (command 0x23).

        Frame exchange:
            TX  EF 23 <pause> <chk> FE
            RX  EF 23 <pause> <chk> FE   ← echo / ACK
        """
        self._require_connection()
        echo_cmd, _ = self._transport.send(Command.SET_PAUSE_TIME, int(pause_time))
        self._expect_ack_skipping_f9(echo_cmd, Command.SET_PAUSE_TIME)
        time.sleep(self._config.command_delay_s)
        logger.info("Pause time set to %s", pause_time.name)

    def set_vibration_level(self, level: VibrationLevel) -> None:
        """Set the vibration level (command 0x54).

        Frame exchange:
            TX  EF 54 <level> <chk> FE
            RX  EF 54 <level> <chk> FE   ← echo / ACK
        """
        self._require_connection()
        echo_cmd, _ = self._transport.send(Command.SET_VIBRATION_LEVEL, int(level))
        self._expect_ack_skipping_f9(echo_cmd, Command.SET_VIBRATION_LEVEL)
        time.sleep(self._config.command_delay_s)
        logger.info("Vibration level set to %s", level.name)

    def set_vibration_time(self, vibration_time: VibrationTime) -> None:
        """Set the vibration time (command 0x65).

        Frame exchange:
            TX  EF 65 <time> <chk> FE
            RX  EF 65 <time> <chk> FE   ← echo / ACK
        """
        self._require_connection()
        echo_cmd, _ = self._transport.send(Command.SET_VIBRATION_TIME, int(vibration_time))
        self._expect_ack_skipping_f9(echo_cmd, Command.SET_VIBRATION_TIME)
        time.sleep(self._config.command_delay_s)
        logger.info("Vibration time set to %s", vibration_time.name)

    def query_status1(self) -> Status1Result:
        """Query pause time, vibration level, and vibration time (command 0x51).

        Frame exchange:
            TX  EF 51 00 51 FE
            RX  EF 51 00 51 FE            ← ACK (checksum-validated)
            RX  EF <pause> <level> <time> FE   ← raw data, NO checksum
        """
        self._require_connection()
        ack_cmd, _ = self._transport.send(Command.STATUS_QUERY_1)
        self._expect_ack_skipping_f9(ack_cmd, Command.STATUS_QUERY_1)
        pause_time_raw, vibration_level_raw, vibration_time_raw = (
            self._transport.read_raw_frame()
        )
        # Decode raw protocol bytes into plain integers exposed by the API.
        # Pause time code maps to seconds: 0x30=0s, 0x31=1s, ... 0x35=5s.
        pause_time = (
            pause_time_raw - 0x30
            if 0x30 <= pause_time_raw <= 0x35
            else pause_time_raw
        )
        # Vibration level code maps to index: 0x71=U0, 0x72=U1, ... 0x75=U4.
        vibration_level = (
            vibration_level_raw - 0x71
            if 0x71 <= vibration_level_raw <= 0x75
            else vibration_level_raw
        )
        # Vibration time code maps to seconds: 0x81=1s, 0x82=2s, ... 0x85=5s.
        vibration_time = (
            vibration_time_raw - 0x80
            if 0x81 <= vibration_time_raw <= 0x85
            else vibration_time_raw
        )
        return Status1Result(
            pause_time=pause_time,
            vibration_level=vibration_level,
            vibration_time=vibration_time,
        )

    def query_status2(self) -> Status2Result:
        """Query product type, firmware version, and cycle number (command 0x52).

        Frame exchange:
            TX  EF 52 00 52 FE
            RX  EF 52 00 52 FE            ← ACK (checksum-validated)
            RX  EF <product> <firmware> <cycles> FE   ← raw data, NO checksum

        Caveat: unlike status 1 (whose fields are bounded and can never equal a
        frame marker), the status-2 data bytes are unbounded. If any of them
        equals the START (0xEF) or END (0xFE) marker -- ``cycle_number`` is the
        most likely to drift there -- the marker-based reader will end or
        restart the frame early, surfacing as a ``DispenserProtocolError``. The
        protocol carries no checksum or byte-stuffing on data frames, so this
        cannot be resolved in software without a protocol change.
        """
        self._require_connection()
        ack_cmd, _ = self._transport.send(Command.STATUS_QUERY_2)
        self._expect_ack_skipping_f9(ack_cmd, Command.STATUS_QUERY_2)
        product_type, firmware_version, cycle_number = self._transport.read_raw_frame()
        return Status2Result(
            product_type=product_type,
            firmware_version=firmware_version,
            cycle_number=cycle_number,
        )

    def _consume_dose_cycle_response(self, first_cmd: int) -> None:
        """After a dose TX, accept ACK and/or wait for one ``0xF9`` completion.

        Some firmware replies with ``0xF9`` as the first frame (no ``0x46``
        echo). Treat that as cycle-complete. Otherwise require the echo, then
        wait for ``0xF9``.
        """
        self._check_error(first_cmd)
        if first_cmd == _CYCLE_FEEDBACK:
            return
        if first_cmd != int(Command.DOSE):
            raise DispenserProtocolError(
                f"Unexpected dose response: expected 0x46 or 0xF9, got 0x{first_cmd:02X}"
            )
        while True:
            cmd, _ = self._transport.read_frame(
                timeout=self._config.dose_cycle_timeout_s
            )
            self._check_error(cmd)
            if cmd == _CYCLE_FEEDBACK:
                return
            if cmd == int(Command.DOSE):
                continue
            raise DispenserProtocolError(
                f"Unexpected dose response while waiting for 0xF9: got 0x{cmd:02X}"
            )

    def _expect_ack_skipping_f9(self, first_cmd: int, expected: Command) -> None:
        """Require ``expected`` echo ACK, discarding stale ``0xF9`` cycle feedback.

        After a prior dose, late ``0xF9`` frames can arrive as the
        first reply to a later command (e.g. GetStatus). Skip those and keep
        reading until the expected ACK, a hardware error, or timeout.
        """
        cmd = first_cmd
        while True:
            self._check_error(cmd)
            if cmd == int(expected):
                return
            if cmd == _CYCLE_FEEDBACK:
                logger.warning(
                    "Skipping stale 0xF9 while waiting for ACK 0x%02X",
                    int(expected),
                )
                cmd, _ = self._transport.read_frame()
                continue
            raise DispenserProtocolError(
                f"Unexpected ACK: expected 0x{int(expected):02X}, got 0x{cmd:02X}"
            )

    @staticmethod
    def _expect_ack(cmd: int, expected: Command) -> None:
        """Validate a command echo: map hardware errors, else require expected CMD."""
        DispenserService._check_error(cmd)
        if cmd != int(expected):
            raise DispenserProtocolError(
                f"Unexpected ACK: expected 0x{int(expected):02X}, got 0x{cmd:02X}"
            )

    @staticmethod
    def _check_error(cmd: int) -> None:
        if cmd in _ERROR_CODES:
            code = ErrorCode(cmd)
            messages = {
                ErrorCode.IR_SENSOR_DETECTION_FAILED: (
                    "IR Sensor Detection Failed. Please Restart."
                ),
                ErrorCode.DISPENSER_HEAD_STUCK: (
                    "Dispenser Head Stucked. Check the head."
                ),
            }
            raise DispenserDoseError(
                int(code),
                messages.get(code, f"Unknown dispenser error (code {int(code):#04x})"),
            )


