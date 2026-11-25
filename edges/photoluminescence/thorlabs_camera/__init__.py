"""
Thorlabs scientific camera Python package.

A thin, high-level wrapper around the Thorlabs TSI SDK (``thorlabs_tsi_sdk``)
for Compact Scientific USB 3.0 cameras such as the CS505CU1-USB, Zelux,
Kiralux and Quantalux families.

Package layout (aligned with ThorImageCAM-style feature areas):

* :mod:`thorlabs_camera.sdk_runtime` — DLL path, SDK singletons, availability.
* :mod:`thorlabs_camera.device_info` — discovery and static device metadata.
* :mod:`thorlabs_camera.camera` — session: exposure, gain, ROI, FPS, software
  trigger, color pipeline defaults.
* :mod:`thorlabs_camera.capture_io` — save path, filename pattern, format,
  :func:`capture_and_save`.

See :mod:`thorlabs_camera.camera` for the UI-to-code mapping table.
"""

from .camera import (
    ThorlabsCamera,
    capture_image,
)
from .capture_io import capture_and_save
from .device_info import camera_device_info
from .sdk_runtime import camera_available, camera_error, dispose_sdk

__all__ = [
    "ThorlabsCamera",
    "camera_available",
    "camera_device_info",
    "camera_error",
    "capture_and_save",
    "capture_image",
    "dispose_sdk",
]

__version__ = "0.1.0"


