"""Exception hierarchy for the powder dispenser driver."""
from __future__ import annotations


class DispenserError(Exception):
    """Base class for all dispenser errors."""


class DispenserConnectionError(DispenserError):
    """Raised when opening or closing the serial connection fails."""


class DispenserAlreadyConnectedError(DispenserConnectionError):
    """Raised when connect() is called while the device is already connected."""


class DispenserBusyError(DispenserError):
    """Raised when another operation already holds the exclusive lock."""


class DispenserNotConnectedError(DispenserError):
    """Raised when an operation is attempted before connecting."""


class DispenserProtocolError(DispenserError):
    """Raised when a received frame is malformed or fails checksum validation."""


class DispenserTimeoutError(DispenserError):
    """Raised when the dispenser does not respond within the configured timeout."""


class DispenserDoseError(DispenserError):
    """Raised when the dispenser reports a dosing error (feedback 0xE1 / 0xE2)."""

    def __init__(self, error_code: int, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


