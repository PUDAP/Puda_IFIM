"""Configuration and protocol enums for the powder dispenser.

Protocol reference (from the dispenser Application Programming Interface manual):

Frame format:
    [START=0xEF][CMD][DATA...][CHECKSUM=(CMD + sum(DATA)) & 0xFF][END=0xFE]

Commands:
    0x46  Dose N cycles (1 data byte: cycle count 0x01-0x63)
    0x44  Continuous mode start/stop
    0x23  Set pause time (0x30=0s ... 0x35=5s)
    0x54  Set vibration level (0x71=U0 ... 0x75=U4)
    0x65  Set vibration time (0x81=1s ... 0x85=5s)
    0x51  Status query 1 (pause time, vibration level, vibration time)
    0x52  Status query 2 (product type, firmware version, cycle count)
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Command(IntEnum):
    """Dispenser command codes."""

    DOSE = 0x46
    CONTINUOUS = 0x44
    SET_PAUSE_TIME = 0x23
    SET_VIBRATION_LEVEL = 0x54
    SET_VIBRATION_TIME = 0x65
    STATUS_QUERY_1 = 0x51
    STATUS_QUERY_2 = 0x52


class VibrationLevel(IntEnum):
    """Vibration level data codes (command 0x54)."""

    U0 = 0x71  # lowest level (default)
    U1 = 0x72
    U2 = 0x73
    U3 = 0x74
    U4 = 0x75  # highest level


class VibrationTime(IntEnum):
    """Vibration time data codes in seconds (command 0x65)."""

    T1 = 0x81  # 1 sec vibration time
    T2 = 0x82  # 2 sec vibration time
    T3 = 0x83  # 3 sec vibration time
    T4 = 0x84  # 4 sec vibration time
    T5 = 0x85  # 5 sec vibration time


class PauseTime(IntEnum):
    """Pause time data codes (command 0x23), also reported by status query 1."""

    P0 = 0x30  # 0 sec pause time
    P1 = 0x31  # 1 sec pause time (default)
    P2 = 0x32  # 2 sec pause time
    P3 = 0x33  # 3 sec pause time
    P4 = 0x34  # 4 sec pause time
    P5 = 0x35  # 5 sec pause time


class ErrorCode(IntEnum):
    """Dose error feedback codes (feedback command 0xE1 / 0xE2)."""

    IR_SENSOR_DETECTION_FAILED = 0xE1  # "IR Sensor Detection Failed. Please Restart."
    DISPENSER_HEAD_STUCK = 0xE2  # "Dispenser Head Stucked. Check the head."


@dataclass(frozen=True)
class DispenserConfig:
    """Serial configuration for the powder dispenser.

    The dispenser uses a USB serial interface; the master (PC or PLC) drives
    all commands. Defaults are 19200 baud, 8N1.
    """

    port: str
    baudrate: int = 19200
    timeout: float = 120.0
    command_delay_s: float = 0.05
    dose_cycle_timeout_s: float = 120.0  # max wait for final-cycle 0xF9 feedback
    dose_inter_cycle_s: float = 3.0  # settle after intermediate (remaining>1) ACK


@dataclass(frozen=True)
class Status1Result:
    """Result of status query 1 (command 0x51)."""

    pause_time: int  # seconds
    vibration_level: int  # U0-U4 as integer index
    vibration_time: int  # seconds


@dataclass(frozen=True)
class Status2Result:
    """Result of status query 2 (command 0x52)."""

    product_type: int
    firmware_version: int
    cycle_number: int


