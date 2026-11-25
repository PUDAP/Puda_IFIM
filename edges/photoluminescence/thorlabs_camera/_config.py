"""
Package-local configuration for the Thorlabs scientific camera wrapper.

Environment variables (optionally loaded from a ``.env`` file in the current
working directory or any parent directory) are exposed as module-level
constants with sensible Windows defaults.

Supported variables:

* ``THORLABS_CAMERA_DLL_DIR`` - folder containing the Thorlabs TSI native
  DLLs (``Native_64_lib``). Added to the DLL search path on Windows before
  ``thorlabs_tsi_sdk`` is imported.
* ``THORLABS_CAMERA_SERIAL`` - serial number of the camera to open by
  default. Leave empty to use the first discovered camera.
* ``THORLABS_CAMERA_SAVE_DIR`` - directory for ``capture_and_save`` when no
  explicit path is given. If unset, ``./output`` under the process working
  directory is used.
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv_if_available() -> None:
    """Best-effort ``.env`` loading; silently no-ops when python-dotenv is missing."""
    try:
        from dotenv import find_dotenv, load_dotenv  # type: ignore
    except ImportError:
        return

    env_file = find_dotenv(usecwd=True)
    if not env_file:
        # Walk up from this file's location as well (useful when the package
        # is installed in-place inside a larger project).
        here = Path(__file__).resolve()
        for parent in [here.parent, *here.parents]:
            candidate = parent / ".env"
            if candidate.is_file():
                env_file = str(candidate)
                break

    if env_file:
        load_dotenv(env_file, override=False)


_load_dotenv_if_available()


def _get(key: str, default: str) -> str:
    return os.environ.get(key, default).strip()


THORLABS_CAMERA_DLL_DIR: str = _get(
    "THORLABS_CAMERA_DLL_DIR",
    r"C:\Program Files\Thorlabs\Scientific Imaging\Scientific Camera Support"
    r"\Scientific Camera Interfaces\SDK\Native Toolkit\dlls\Native_64_lib",
)

THORLABS_CAMERA_SERIAL: str = _get("THORLABS_CAMERA_SERIAL", "")

THORLABS_CAMERA_SAVE_DIR: str = _get("THORLABS_CAMERA_SAVE_DIR", "")


__all__ = [
    "THORLABS_CAMERA_DLL_DIR",
    "THORLABS_CAMERA_SERIAL",
    "THORLABS_CAMERA_SAVE_DIR",
]


