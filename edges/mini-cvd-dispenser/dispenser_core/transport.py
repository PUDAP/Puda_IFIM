"""Low-level serial transport for the powder dispenser binary protocol.

Frame format (always exactly 5 bytes):
    [0xEF][CMD][DATA][CHECKSUM][0xFE]

    Byte 1  –  0xEF        prefix / frame start marker
    Byte 2  –  CMD         command type
    Byte 3  –  DATA        single data byte (0x00 when no payload)
    Byte 4  –  CHECKSUM    (CMD + DATA) & 0xFF
    Byte 5  –  0xFE        suffix / frame end marker

Examples:
    Status query 1  →  EF 51 00 51 FE   (checksum = 0x51 + 0x00 = 0x51)
    Dose 3 cycles   →  EF 46 03 49 FE   (checksum = 0x46 + 0x03 = 0x49)
    Set level U2    →  EF 54 73 C7 FE   (checksum = 0x54 + 0x73 = 0xC7)
"""
from __future__ import annotations

import logging
import queue
import threading
import time

import serial

from .exceptions import (
    DispenserConnectionError,
    DispenserNotConnectedError,
    DispenserProtocolError,
    DispenserTimeoutError,
)

logger = logging.getLogger(__name__)

_FRAME_LEN = 5             # fixed total frame length
_BODY_LEN = 3             # body between START and END: [CMD][DATA][CHECKSUM]
_RX_POLL_TIMEOUT_S = 0.1   # serial read() timeout for the reader loop
_JOIN_TIMEOUT_S = 2.0      # max wait when stopping the reader thread


class DispenserTransport:
    """Handles frame building, checksum calculation, and serial I/O."""

    START = 0xEF
    END = 0xFE

    def __init__(self, port: str, baudrate: int, timeout: float) -> None:
        self._port = port
        self._baudrate = baudrate
        self._timeout = timeout
        self._serial: serial.Serial | None = None
        self._rx_queue: "queue.Queue[bytes]" = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def is_connected(self) -> bool:
        return (
            self._serial is not None
            and self._serial.is_open
            and self._reader_thread is not None
            and self._reader_thread.is_alive()
        )

    def connect(self) -> None:
        """Open the serial connection."""
        if self.is_connected:
            return
        self.disconnect()
        try:
            # Omit port= so the constructor does not auto-open; set DTR/RTS
            # while the handle is still closed so MCU-based dispensers that
            # auto-reset on those lines are not reset every time the port is
            # opened (e.g. during is_reachable probes).
            self._serial = serial.Serial(
                baudrate=self._baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=_RX_POLL_TIMEOUT_S,
                xonxoff=False,
                rtscts=False,
                dsrdtr=False,
            )
            self._serial.port = self._port
            self._serial.dtr = False
            self._serial.rts = False
            self._serial.open()
            self._serial.reset_input_buffer()
            self._serial.reset_output_buffer()
            logger.debug(
                "Serial port opened: %s @ %d baud, 8N1, command timeout=%.1fs",
                self._port,
                self._baudrate,
                self._timeout,
            )
        except (serial.SerialException, ValueError, OSError) as exc:
            self.disconnect()
            raise DispenserConnectionError(
                f"Failed to open dispenser serial port {self._port}: {exc}"
            ) from exc

        # Start the background RX reader thread so the serial buffer is always
        # drained and no incoming frames are lost while the command thread works.
        self._stop.clear()
        self._drain_queue()
        self._reader_thread = threading.Thread(
            target=self._reader_loop, name="dispenser-rx", daemon=True
        )
        self._reader_thread.start()

    def disconnect(self) -> None:
        """Close the serial connection and stop the RX reader thread."""
        self._stop.set()
        if self._reader_thread is not None:
            self._reader_thread.join(_JOIN_TIMEOUT_S)
            self._reader_thread = None
        if self._serial and self._serial.is_open:
            self._serial.close()
            logger.debug("Serial port closed: %s", self._port)
        self._serial = None
        self._drain_queue()

    def send(self, cmd: int, data: int = 0x00) -> tuple[int, int]:
        """Write a command frame and read a single response frame.

        Args:
            cmd:  Command byte (e.g. 0x46 for dose).
            data: Single data byte (default 0x00).

        Returns:
            Tuple of (response_cmd, response_data).
        """
        self._write_frame(cmd, data)
        return self.read_frame()

    def send_no_reply(self, cmd: int, data: int = 0x00, *, settle_s: float = 0.0) -> None:
        """Write a command frame without waiting for a response.

        After TX, optionally settle briefly then drain the RX queue so any
        immediate echo/completion frames are discarded and cannot desync the
        next command.
        """
        self._write_frame(cmd, data)
        if settle_s > 0:
            time.sleep(settle_s)
        self.drain_rx()

    def drain_rx(self) -> None:
        """Discard any frames currently sitting in the RX queue."""
        self._drain_queue()

    def _write_frame(self, cmd: int, data: int) -> None:
        if self._serial is None:
            raise DispenserNotConnectedError("Dispenser transport is not connected")

        # Discard any leftover frames captured by the reader thread from a
        # previous operation before issuing a fresh command, so late/leftover
        # responses cannot desynchronize the reads that follow.
        self._drain_queue()

        frame = self.build_frame(cmd, data)
        self._serial.write(frame)
        logger.info("TX %d bytes: %s", len(frame), frame.hex(" ").upper())

    def read_frame(self, timeout: float | None = None) -> tuple[int, int]:
        """Pop one checksum-validated frame from the RX queue.

        Used for command echoes/ACKs and dose feedback frames.

        Args:
            timeout: Max seconds to wait for a frame; defaults to the command
                timeout when None.

        Returns:
            Tuple of (cmd, data) — both single bytes.

        Raises:
            DispenserTimeoutError:  No frame arrived within the timeout.
            DispenserProtocolError: Checksum mismatch or malformed frame.
        """
        body = self._get_frame(timeout)
        cmd, data = self._parse_body(body)
        logger.debug("RX parsed: cmd=0x%02X data=0x%02X", cmd, data)
        return cmd, data

    def read_raw_frame(self, timeout: float | None = None) -> tuple[int, int, int]:
        """Pop one frame from the RX queue and return its 3 raw body bytes
        without checksum validation (used for status-data frames)."""
        body = self._get_frame(timeout)
        if len(body) < _BODY_LEN:
            raise DispenserProtocolError(
                f"Frame body too short: {body.hex()} (expected >= {_BODY_LEN} bytes)"
            )
        logger.debug("RX raw body: %02X %02X %02X", body[0], body[1], body[2])
        return body[0], body[1], body[2]

    def _get_frame(self, timeout: float | None = None) -> bytes:
        """Block until the next complete frame body is available on the RX
        queue, or the timeout expires (defaults to the command timeout)."""
        if self._reader_thread is None:
            raise DispenserNotConnectedError("Dispenser transport is not connected")
        wait = self._timeout if timeout is None else timeout
        try:
            return self._rx_queue.get(timeout=wait)
        except queue.Empty:
            raise DispenserTimeoutError(
                f"Timed out waiting for a frame ({wait:.1f}s)"
            )

    def _drain_queue(self) -> None:
        """Discard and log any frames still sitting in the RX queue."""
        stale = []
        while True:
            try:
                stale.append(self._rx_queue.get_nowait())
            except queue.Empty:
                break
        if stale:
            logger.warning(
                "Drained %d stale RX frame(s): %s",
                len(stale),
                ", ".join(f.hex(" ").upper() for f in stale),
            )

    def _reader_loop(self) -> None:
        """Continuously read the serial port and chunk bytes into frames.

        Frames are delimited strictly by the START (0xEF) and END (0xFE)
        markers; each complete frame body (the bytes in between) is pushed to
        the RX queue. Runs on a dedicated daemon thread until stopped.
        """
        collecting = False
        body = bytearray()
        while not self._stop.is_set():
            if self._serial is None:
                break
            try:
                chunk = self._serial.read(self._serial.in_waiting or 1)
            except (serial.SerialException, OSError):
                if self._stop.is_set():
                    break
                logger.exception("RX reader serial error; stopping")
                break

            for b in chunk:
                if not collecting:
                    if b == self.START:
                        collecting = True
                        body.clear()
                    else:
                        logger.debug("RX noise byte: 0x%02X", b)
                elif b == self.END:
                    frame = bytes(body)
                    logger.debug("RX frame: EF %s FE", frame.hex(" ").upper())
                    self._rx_queue.put(frame)
                    collecting = False
                elif b == self.START:
                    logger.warning(
                        "RX new START mid-frame; discarding partial %s",
                        body.hex(" ").upper(),
                    )
                    body.clear()
                else:
                    body.append(b)

    @classmethod
    def build_frame(cls, cmd: int, data: int = 0x00) -> bytes:
        """Build a fixed 5-byte command frame: [0xEF][CMD][DATA][CHECKSUM][0xFE]."""
        checksum = cls._checksum(cmd, data)
        return bytes([cls.START, cmd, data, checksum, cls.END])

    @classmethod
    def _parse_body(cls, body: bytes) -> tuple[int, int]:
        """Parse the 3-byte body [CMD][DATA][CHECKSUM] and validate checksum.

        Returns:
            Tuple of (cmd, data).
        """
        if len(body) != _BODY_LEN:
            raise DispenserProtocolError(
                f"Frame body must be {_BODY_LEN} bytes, got {len(body)}: {body.hex()}"
            )
        cmd, data, received_checksum = body[0], body[1], body[2]
        expected_checksum = cls._checksum(cmd, data)
        if received_checksum != expected_checksum:
            raise DispenserProtocolError(
                f"Checksum mismatch: expected 0x{expected_checksum:02X}, "
                f"got 0x{received_checksum:02X} "
                f"(frame: EF {cmd:02X} {data:02X} {received_checksum:02X} FE)"
            )
        return cmd, data

    @staticmethod
    def _checksum(cmd: int, data: int) -> int:
        return (cmd + data) & 0xFF


