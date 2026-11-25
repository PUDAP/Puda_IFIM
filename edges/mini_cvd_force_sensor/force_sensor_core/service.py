from __future__ import annotations

import logging
import threading
import time

from .errors import ConnectionError, NotConnectedError, ProtocolError
from .config import ForceSensorConfig
from .telemetry import ForceSnapshot
from .transport import ModbusRtuTransport


def _as_signed16(raw: int) -> int:
    value = raw & 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def _as_signed32(raw: int) -> int:
    value = raw & 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


class ForceSensorService:
    ERROR_FLAG_MAP = {
        0: "wrong_calibration_data",
        1: "wrong_parameters",
        2: "wrong_status_data",
        3: "missing_calibration_error",
        4: "eeprom_writing_error",
        5: "eeprom_reading_error",
        6: "hardware_error",
        7: "generic_error",
        8: "process_or_sensor_error",
        9: "parameter_out_of_range",
    }

    def __init__(self, config: ForceSensorConfig) -> None:
        self._config = config
        self._transport = ModbusRtuTransport(
            port=config.port,
            baudrate=config.baudrate,
            bytesize=config.bytesize,
            parity=config.parity,
            stopbits=config.stopbits,
            timeout=config.timeout,
            slave=config.slave_address,
        )
        self._lock = threading.Lock()
        self._logger = logging.getLogger(__name__)

    def connect(self) -> None:
        with self._lock:
            if self._transport.is_connected:
                return
            if not self._transport.connect():
                raise ConnectionError(f"Failed to connect force sensor on {self._config.port}")
            self._logger.info(
                "Force sensor connected on %s (slave=%s)",
                self._config.port,
                self._config.slave_address,
            )

    def disconnect(self) -> None:
        with self._lock:
            if self._transport.is_connected:
                self._transport.disconnect()
                self._logger.info("Force sensor disconnected")

    def reconnect(self) -> None:
        self.disconnect()
        self.connect()

    def read_force_raw_words(self) -> tuple[int, int]:
        regs = self._read_holding_registers(self._config.force_register_base, 2)
        return regs[0], regs[1]

    def read_force(self) -> float:
        if self._config.force_read_mode == "single_register":
            regs = self._read_holding_registers(self._config.force_single_register, 1)
            raw_value = _as_signed16(regs[0])
            return float(raw_value) * self._config.force_scale

        if self._config.force_read_mode == "word_pair":
            first, second = self.read_force_raw_words()
            value_32 = _as_signed32(self._decode_process_value(first, second))
            return float(value_32) * self._config.force_scale

        raise ProtocolError(f"Unsupported force_read_mode: {self._config.force_read_mode}")

    def read_error_flags(self) -> int:
        return self._read_holding_registers(1015, 1)[0]

    def read_alarm_status(self) -> int:
        return self._read_holding_registers(1016, 1)[0]

    def read_stable(self) -> bool:
        return self._read_holding_registers(1030, 1)[0] == 1

    def read_snapshot(self) -> ForceSnapshot:
        return ForceSnapshot(
            force=self.read_force(),
            stable=self.read_stable(),
            alarm_status=self.read_alarm_status(),
            error_flags=self.read_error_flags(),
        )

    def decode_error_flags(self, flags: int) -> list[str]:
        return [name for bit, name in self.ERROR_FLAG_MAP.items() if flags & (1 << bit)]

    def decode_alarm_status(self, status: int) -> dict[str, bool]:
        return {
            "alarm_1_active": bool(status & (1 << 0)),
            "alarm_2_active": bool(status & (1 << 1)),
        }

    def _decode_process_value(self, first_word: int, second_word: int) -> int:
        if self._config.force_word_order == "HL":
            high_word, low_word = first_word, second_word
        elif self._config.force_word_order == "LH":
            high_word, low_word = second_word, first_word
        else:
            raise ProtocolError(f"Unsupported force_word_order: {self._config.force_word_order}")

        return ((high_word & 0xFFFF) << 16) | (low_word & 0xFFFF)

    def _read_holding_registers(self, address: int, count: int) -> list[int]:
        with self._lock:
            self._require_client()
            time.sleep(max(self._config.serial_delay_ms, 0) / 1000.0)
            try:
                return self._transport.read_holding_registers(address, count)
            except Exception as exc:
                raise ProtocolError(
                    f"Modbus read failed (slave={self._config.slave_address}, "
                    f"address={address}, count={count}): {exc}"
                ) from exc

    @property
    def is_connected(self) -> bool:
        return self._transport.is_connected

    @property
    def config(self) -> ForceSensorConfig:
        return self._config

    def _require_client(self) -> None:
        if not self._transport.is_connected:
            raise NotConnectedError("Force sensor client is not connected")
