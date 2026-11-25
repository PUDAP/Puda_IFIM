"""
Thorlabs TSI SDK load path, availability flags, and shared SDK handles.

Maps to the desktop app's implicit **connection / SDK** layer (everything
needed before the live view or capture panes work).
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Optional

from ._config import THORLABS_CAMERA_DLL_DIR

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    pass

# ---------------------------------------------------------------------------
# Optional dependencies - imported lazily so the module is importable even on
# machines without the Thorlabs SDK / drivers installed.
# ---------------------------------------------------------------------------

camera_available: bool = False
camera_error: Optional[str] = None

try:
    import numpy as np  # type: ignore
except Exception as _np_err:  # pragma: no cover - numpy is a hard dep
    np = None  # type: ignore[assignment]
    camera_error = f"numpy is required: {_np_err}"

try:
    if os.name == "nt" and THORLABS_CAMERA_DLL_DIR and os.path.isdir(THORLABS_CAMERA_DLL_DIR):
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(THORLABS_CAMERA_DLL_DIR)
        os.environ["PATH"] = THORLABS_CAMERA_DLL_DIR + os.pathsep + os.environ.get("PATH", "")

    from thorlabs_tsi_sdk.tl_camera import TLCameraSDK  # type: ignore
    from thorlabs_tsi_sdk.tl_camera_enums import (  # type: ignore
        OPERATION_MODE,
        SENSOR_TYPE,
    )
    try:
        from thorlabs_tsi_sdk.tl_mono_to_color_processor import (  # type: ignore
            FORMAT,
            MonoToColorProcessorSDK,
        )
        from thorlabs_tsi_sdk.tl_mono_to_color_enums import (  # type: ignore
            COLOR_SPACE,
        )
        _COLOR_PIPELINE_AVAILABLE = True
    except Exception as _color_err:  # pragma: no cover
        MonoToColorProcessorSDK = None  # type: ignore[assignment]
        COLOR_SPACE = None  # type: ignore[assignment]
        FORMAT = None  # type: ignore[assignment]
        _COLOR_PIPELINE_AVAILABLE = False
        logger.warning("Mono-to-color pipeline unavailable: %s", _color_err)

    camera_available = True
except Exception as _sdk_err:
    TLCameraSDK = None  # type: ignore[assignment]
    OPERATION_MODE = None  # type: ignore[assignment]
    SENSOR_TYPE = None  # type: ignore[assignment]
    MonoToColorProcessorSDK = None  # type: ignore[assignment]
    COLOR_SPACE = None  # type: ignore[assignment]
    FORMAT = None  # type: ignore[assignment]
    _COLOR_PIPELINE_AVAILABLE = False
    camera_available = False
    camera_error = (
        f"thorlabs_tsi_sdk not available: {_sdk_err}. Install the Thorlabs "
        "Scientific Camera Interfaces (Rev G or later) and the bundled "
        "`thorlabs_tsi_sdk` Python package, and ensure the native DLLs at "
        f"{THORLABS_CAMERA_DLL_DIR!r} exist."
    )


_sdk: Optional["TLCameraSDK"] = None
_mono_to_color_sdk: Optional["MonoToColorProcessorSDK"] = None


def _ensure_available() -> None:
    if not camera_available:
        raise RuntimeError(camera_error or "Thorlabs camera SDK not available")


def _get_sdk() -> "TLCameraSDK":
    global _sdk
    _ensure_available()
    if _sdk is None:
        _sdk = TLCameraSDK()
    return _sdk


def _get_mono_to_color_sdk() -> "MonoToColorProcessorSDK":
    global _mono_to_color_sdk
    if not _COLOR_PIPELINE_AVAILABLE or MonoToColorProcessorSDK is None:
        raise RuntimeError(
            "Mono-to-color pipeline not available in this thorlabs_tsi_sdk build."
        )
    if _mono_to_color_sdk is None:
        _mono_to_color_sdk = MonoToColorProcessorSDK()
    return _mono_to_color_sdk


def dispose_sdk() -> None:
    """Dispose of the shared SDK instances. Safe to call multiple times."""
    global _sdk, _mono_to_color_sdk
    if _mono_to_color_sdk is not None:
        try:
            _mono_to_color_sdk.dispose()
        except Exception:  # pragma: no cover
            logger.exception("Failed to dispose MonoToColorProcessorSDK")
        _mono_to_color_sdk = None
    if _sdk is not None:
        try:
            _sdk.dispose()
        except Exception:  # pragma: no cover
            logger.exception("Failed to dispose TLCameraSDK")
        _sdk = None


__all__ = [
    "COLOR_SPACE",
    "FORMAT",
    "MonoToColorProcessorSDK",
    "OPERATION_MODE",
    "SENSOR_TYPE",
    "TLCameraSDK",
    "_COLOR_PIPELINE_AVAILABLE",
    "_ensure_available",
    "_get_mono_to_color_sdk",
    "_get_sdk",
    "camera_available",
    "camera_error",
    "dispose_sdk",
    "np",
]


