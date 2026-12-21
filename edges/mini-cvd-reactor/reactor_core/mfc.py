"""Direct MFC ASCII and solenoid Modbus RTU protocols."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import serial


@dataclass(frozen=True)
class FlowReading:
    sccm: float
    status: str


class MfcProtocolError(RuntimeError):
    """Raised when an MFC or solenoid response is missing or invalid."""


def crc16_modbus(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes((crc & 0xFF, (crc >> 8) & 0xFF))


class MfcSerialDevice:
    STATUS = {"N": "Normal", "A": "Alarm", "E": "Error", "X": "Emergency"}
    SOLENOID_ADDRESS = 0x04
    SOLENOID_BY_CHANNEL = {"mfc1": 0, "mfc2": 1, "mfc3": 2}

    def __init__(
        self,
        port: str,
        channels: dict[str, dict],
        baudrate: int = 9600,
        timeout: float = 1.0,
        response_delay: float = 0.2,
        serial_factory: Callable[..., serial.Serial] = serial.Serial,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.response_delay = response_delay
        self.channels = channels
        self._serial_factory = serial_factory
        self._serial = None
        self._lock = threading.RLock()
        self.digital_mode_ready = False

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
            raise ConnectionError(f"failed to open MFC port {self.port}")
        self.digital_mode_ready = False

    def disconnect(self) -> None:
        if self._serial is not None:
            self._serial.close()
            self._serial = None
        self.digital_mode_ready = False

    @staticmethod
    def build_command(address: int, command: str, value: str | None = None) -> bytes:
        if not 0 <= address <= 0xFF:
            raise ValueError("MFC address must be between 0 and 255")
        payload = f"\x02{address:02X}{command}"
        if value is not None:
            payload += f"${value}"
        return (payload + "\r").encode("latin-1")

    def ensure_digital_mode(self) -> None:
        results = [
            self._send_ascii(item["address"], "SCM", "1").strip().upper() == "OK"
            for item in self.channels.values()
        ]
        self.digital_mode_ready = bool(results) and all(results)
        if not self.digital_mode_ready:
            raise MfcProtocolError("failed to enable digital mode for every MFC channel")

    def sync_full_scales(self) -> dict[str, float]:
        resolved: dict[str, float] = {}
        for name, config in self.channels.items():
            try:
                response = self._send_ascii(config["address"], "RFS")
                value = int(response[1:].strip(), 16) / 100.0
                if value <= 0:
                    raise ValueError("full scale must be positive")
                config["fullScaleSccm"] = value
            except Exception:
                value = float(config["fullScaleSccm"])
            resolved[name] = value
        return resolved

    def read_flow(self, channel: str) -> FlowReading:
        config = self._channel(channel)
        response = self._send_ascii(config["address"], "RFR")
        if len(response) < 2:
            raise MfcProtocolError(f"invalid RFR response {response!r}")
        raw = int(response[1:].strip(), 16)
        signed = raw - 0x10000 if raw & 0x8000 else raw
        sccm = (signed / 10000.0) * float(config["fullScaleSccm"])
        full_scale = float(config["fullScaleSccm"])
        if sccm < 0 or sccm > full_scale:
            sccm = 0.0
        return FlowReading(sccm=sccm, status=self.STATUS.get(response[0], "Unknown"))

    def read_control_mode(self, channel: str) -> str:
        address = self._channel(channel)["address"]
        reply = self._send_ascii(address, "RCM")
        if reply in ("N1", "N01"):
            return "digital"
        if reply in ("N0", "N00"):
            return "analog"
        raise MfcProtocolError(f"unexpected RCM reply {reply!r}")

    def read_flow_and_drive(self, channel: str) -> tuple[FlowReading, float]:
        config = self._channel(channel)
        reply = self._send_ascii(config["address"], "RFV")
        fields = reply[1:].split("$")
        if reply[:1] not in self.STATUS or len(fields) != 2 or not all(
            1 <= len(field) <= 4 and all(c in "0123456789abcdefABCDEF" for c in field)
            for field in fields
        ):
            raise MfcProtocolError(f"invalid RFV reply {reply!r}")
        raw = int(fields[0], 16)
        signed = raw - 0x10000 if raw & 0x8000 else raw
        reading = FlowReading(signed * config["fullScaleSccm"] / 10000, self.STATUS[reply[0]])
        return reading, int(fields[1], 16) / 100

    def set_flow(self, channel: str, target_sccm: float) -> None:
        if not self.digital_mode_ready:
            raise MfcProtocolError("MFC digital control mode is not ready")
        config = self._channel(channel)
        full_scale = float(config["fullScaleSccm"])
        raw = round(max(0.0, min(1.0, target_sccm / full_scale)) * 10000)
        response = self._send_ascii(config["address"], "SFR", f"{raw:X}")
        if response.strip().upper() != "OK":
            raise MfcProtocolError(f"MFC rejected SFR with {response!r}")

    def set_solenoid(self, channel: str, open_: bool) -> None:
        if channel not in self.SOLENOID_BY_CHANNEL:
            raise ValueError(f"no solenoid mapping for {channel!r}")
        self._write_coil(self.SOLENOID_BY_CHANNEL[channel], open_)

    def close_all_solenoids(self) -> None:
        failures = []
        for coil in range(3):
            try:
                self._write_coil(coil, False)
            except Exception as exc:
                failures.append(f"coil {coil}: {exc}")
        if failures:
            raise MfcProtocolError("; ".join(failures))

    def _write_coil(self, coil: int, open_: bool) -> None:
        value_high = 0xFF if open_ else 0x00
        body = bytes((self.SOLENOID_ADDRESS, 0x05, 0x00, coil, value_high, 0x00))
        request = body + crc16_modbus(body)
        with self._lock:
            self._require_connection()
            self._serial.reset_input_buffer()
            self._serial.write(request)
            self._serial.flush()
            echo = self._serial.read(8)
        if echo != request:
            raise MfcProtocolError(
                f"solenoid FC05 echo mismatch: got {echo.hex()}, expected {request.hex()}"
            )

    def _send_ascii(self, address: int, command: str, value: str | None = None) -> str:
        frame = self.build_command(address, command, value)
        with self._lock:
            self._require_connection()
            self._serial.reset_input_buffer()
            self._serial.write(frame)
            self._serial.flush()
            time.sleep(self.response_delay)
            response = self._serial.read_until(b"\r")
        if not response.endswith(b"\r"):
            raise MfcProtocolError(f"{command} response timed out")
        return response[:-1].decode("latin-1")

    def _channel(self, name: str) -> dict:
        if name not in self.channels:
            raise ValueError(f"unknown MFC channel {name!r}")
        return self.channels[name]

    def _require_connection(self) -> None:
        if not self.is_connected:
            raise ConnectionError(f"MFC port {self.port} is not connected")
