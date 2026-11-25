"""Serial driver for the powder dispenser machine."""
from __future__ import annotations

from .exceptions import (
    DispenserAlreadyConnectedError,
    DispenserBusyError,
    DispenserConnectionError,
    DispenserDoseError,
    DispenserError,
    DispenserNotConnectedError,
    DispenserProtocolError,
    DispenserTimeoutError,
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
from .service import DispenserService
from .transport import DispenserTransport

__all__ = [
    "Command",
    "DispenserAlreadyConnectedError",
    "DispenserBusyError",
    "DispenserConfig",
    "DispenserConnectionError",
    "DispenserDoseError",
    "DispenserError",
    "DispenserNotConnectedError",
    "DispenserProtocolError",
    "DispenserService",
    "DispenserTimeoutError",
    "DispenserTransport",
    "ErrorCode",
    "PauseTime",
    "Status1Result",
    "Status2Result",
    "VibrationLevel",
    "VibrationTime",
]
