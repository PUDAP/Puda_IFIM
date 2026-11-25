class LoaderForceError(Exception):
    pass


class ConnectionError(LoaderForceError):
    pass


class NotConnectedError(LoaderForceError):
    pass


class ProtocolError(LoaderForceError):
    pass
