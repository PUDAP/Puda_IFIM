from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ForceSensorConfig:
    """Settings for one Modbus force sensor."""
    # Serial communication (tested defaults from MODBUS.py)
    port: str
    slave_address: int = 240
    baudrate: int = 19200           # tested (not manual default of 57600)
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1
    timeout: float = 0.05           # tested (not manual default of 1.0)
    serial_delay_ms: int = 10

    # Force reading strategy
    force_read_mode: Literal["single_register", "word_pair"] = "single_register"  # v1: tested mode
    force_single_register: int = 1001  # tested single-register read (smoke test)
    force_register_base: int = 1000    # manual-defined pair base (1000/1001)
    force_word_order: Literal["HL", "LH"] = "HL" # for word_pair mode
    force_scale: float = 1.0
