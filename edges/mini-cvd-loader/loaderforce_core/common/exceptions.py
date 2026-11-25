class LoaderForceError(Exception):
    pass


class ConnectionError(LoaderForceError):
    pass


class NotConnectedError(LoaderForceError):
    pass


class ProtocolError(LoaderForceError):
    pass


class AxisNotAvailableError(LoaderForceError):
    """Raised when a requested logical axis is unknown or not configured."""

    pass


class MotionTimeoutError(LoaderForceError):
    """Raised when the controller does not reach Idle within the timeout."""

    pass


class ControllerAlarmError(LoaderForceError):
    """Raised when the controller reports the Alarm state during a wait."""

    pass


# Backward-compatible alias for older call sites / tests.
ArmNotAvailableError = AxisNotAvailableError


