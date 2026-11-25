import logging


def initialize_logging(*, quiet: bool = False, verbose: bool = False, debug: bool = False) -> None:
    if sum((quiet, verbose, debug)) > 1:
        raise ValueError("quiet, verbose and debug are mutually exclusive")

    level = logging.WARNING
    if verbose:
        level = logging.INFO
    if debug:
        level = logging.DEBUG
    if quiet:
        level = logging.ERROR

    logging.basicConfig(level=level, format="%(asctime)s:%(levelname)s:%(name)s:%(message)s")


