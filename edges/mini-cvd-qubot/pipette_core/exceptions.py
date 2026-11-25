class PipetteError(Exception):
    """Base error for the rLine end effector."""


class ConnectionError(PipetteError):
    pass


class NotConnectedError(PipetteError):
    pass


class ProtocolError(PipetteError):
    pass
