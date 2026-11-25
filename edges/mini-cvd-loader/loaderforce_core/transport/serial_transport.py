from __future__ import annotations

import serial

from loaderforce_core.common.exceptions import ProtocolError


class SerialTransport:
    def __init__(self, port: str, baudrate: int, timeout: float) -> None:
        self._port = port
        self._baudrate = baudrate
        self._timeout = timeout
        self._serial: serial.Serial | None = None

    @property
    def is_connected(self) -> bool:
        return self._serial is not None and self._serial.is_open

    def connect(self) -> bool:
        if self.is_connected:
            return True
        self._serial = serial.Serial(self._port, self._baudrate, timeout=self._timeout)
        self._serial.reset_input_buffer()
        return True

    def disconnect(self) -> None:
        if self._serial and self._serial.is_open:
            self._serial.close()
        self._serial = None

    def write_line(self, command: str) -> None:
        if self._serial is None:
            raise RuntimeError("Serial transport is not connected")
        self._serial.write((command.strip() + "\n").encode("utf-8"))

    def write_bytes(self, data: bytes) -> None:
        """Write raw bytes without appending a newline (e.g. GRBL realtime ``?``)."""
        if self._serial is None:
            raise RuntimeError("Serial transport is not connected")
        self._serial.write(data)

    def reset_input_buffer(self) -> None:
        """Discard pending bytes in the serial input buffer."""
        if self._serial is None:
            raise RuntimeError("Serial transport is not connected")
        self._serial.reset_input_buffer()

    @property
    def in_waiting(self) -> int:
        """Number of bytes waiting in the serial input buffer."""
        if self._serial is None:
            return 0
        return int(self._serial.in_waiting)

    def read_line(self) -> str:
        if self._serial is None:
            raise RuntimeError("Serial transport is not connected")
        line = self._serial.readline().decode("utf-8", errors="replace").strip()
        if not line:
            raise ProtocolError(
                "Empty serial response (read timeout or no data from device)"
            )
        return line


