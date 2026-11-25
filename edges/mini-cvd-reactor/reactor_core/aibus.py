"""Yudian AIBUS serial protocol used by the reactor temperature controllers."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

import serial


@dataclass(frozen=True)
class AibusResponse:
    actual_value: int
    set_value: int
    parameter_value: int
    output_value: int
    high_alarm: bool
    low_alarm: bool
    deviation_high_alarm: bool
    deviation_low_alarm: bool
    overrange_alarm: bool
    alarm1_active: bool
    alarm2_active: bool


class AibusProtocolError(RuntimeError):
    """Raised when an AIBUS response is missing or invalid."""


class AibusDevice:
    RESPONSE_LENGTH = 10

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        timeout: float = 0.15,
        serial_factory: Callable[..., serial.Serial] = serial.Serial,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self._serial_factory = serial_factory
        self._serial = None
        self._lock = threading.RLock()

    @property
    def is_connected(self) -> bool:
        return bool(self._serial and self._serial.is_open)

    def connect(self) -> None:
        if self.is_connected:
            return
        self._serial = self._serial_factory(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout,
            write_timeout=self.timeout,
        )
        if not self.is_connected:
            raise ConnectionError(f"failed to open AIBUS port {self.port}")

    def disconnect(self) -> None:
        if self._serial is not None:
            self._serial.close()
            self._serial = None

    @staticmethod
    def build_read_frame(parameter: int, address: int) -> bytes:
        AibusDevice._validate_byte(parameter, "parameter")
        AibusDevice._validate_address(address)
        checksum = parameter * 256 + 0x52 + address
        return bytes(
            (
                0x80 + address,
                0x80 + address,
                0x52,
                parameter,
                0,
                0,
                checksum & 0xFF,
                (checksum >> 8) & 0xFF,
            )
        )

    @staticmethod
    def build_write_frame(parameter: int, value: int, address: int) -> bytes:
        AibusDevice._validate_byte(parameter, "parameter")
        AibusDevice._validate_address(address)
        if not 0 <= value <= 0xFFFF:
            raise ValueError("AIBUS value must be between 0 and 65535")
        checksum = parameter * 256 + 0x43 + value + address
        return bytes(
            (
                0x80 + address,
                0x80 + address,
                0x43,
                parameter,
                value & 0xFF,
                (value >> 8) & 0xFF,
                checksum & 0xFF,
                (checksum >> 8) & 0xFF,
            )
        )

    @staticmethod
    def parse_response(frame: bytes, address: int) -> AibusResponse:
        AibusDevice._validate_address(address)
        if len(frame) != AibusDevice.RESPONSE_LENGTH:
            raise AibusProtocolError(
                f"expected {AibusDevice.RESPONSE_LENGTH} AIBUS bytes, got {len(frame)}"
            )
        checksum = sum(
            frame[index] | (frame[index + 1] << 8)
            for index in range(0, 8, 2)
        ) + address
        if frame[8] != checksum & 0xFF or frame[9] != (checksum >> 8) & 0xFF:
            raise AibusProtocolError("AIBUS response checksum mismatch")
        status = frame[5]
        return AibusResponse(
            actual_value=int.from_bytes(frame[0:2], "little", signed=True),
            set_value=int.from_bytes(frame[2:4], "little", signed=True),
            output_value=int.from_bytes(frame[4:5], "little", signed=True),
            parameter_value=int.from_bytes(frame[6:8], "little", signed=True),
            high_alarm=bool(status & 0x01),
            low_alarm=bool(status & 0x02),
            deviation_high_alarm=bool(status & 0x04),
            deviation_low_alarm=bool(status & 0x08),
            overrange_alarm=bool(status & 0x10),
            alarm1_active=not bool(status & 0x20),
            alarm2_active=not bool(status & 0x40),
        )

    def read_parameter(self, parameter: int, address: int) -> AibusResponse:
        return self._exchange(self.build_read_frame(parameter, address), address)

    def write_parameter(self, parameter: int, value: int, address: int) -> None:
        self._exchange(self.build_write_frame(parameter, value, address), address)

    def _exchange(self, frame: bytes, address: int) -> AibusResponse:
        with self._lock:
            self._require_connection()
            self._serial.reset_input_buffer()
            self._serial.write(frame)
            self._serial.flush()
            response = self._serial.read(self.RESPONSE_LENGTH)
            return self.parse_response(response, address)

    def _require_connection(self) -> None:
        if not self.is_connected:
            raise ConnectionError(f"AIBUS port {self.port} is not connected")

    @staticmethod
    def _validate_address(address: int) -> None:
        if not 0 <= address <= 80:
            raise ValueError("AIBUS address must be between 0 and 80")

    @staticmethod
    def _validate_byte(value: int, name: str) -> None:
        if not 0 <= value <= 0xFF:
            raise ValueError(f"{name} must be between 0 and 255")
