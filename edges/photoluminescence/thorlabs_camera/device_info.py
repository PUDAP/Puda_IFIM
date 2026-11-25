"""
Camera discovery and static device metadata (model, sensor, resolution, …).

Parallels the **device / status** information the ThorImageCAM UI shows in
camera and status areas (not the live sliders).
"""

from __future__ import annotations

import logging
from typing import Optional

from ._config import THORLABS_CAMERA_SERIAL
from .sdk_runtime import _get_sdk, camera_available, camera_error

logger = logging.getLogger(__name__)


def camera_device_info(serial: Optional[str] = None) -> dict:
    """
    Detect and report information about a connected Thorlabs TSI camera.

    Args:
        serial: Optional camera serial number.  If *None* (or empty) the
            first discovered camera is used.

    Returns:
        dict: ``{
            'connected': bool,
            'description': str,
            'serial_number': str,
            'model': str,
            'firmware_version': str,
            'sensor_type': str,        # e.g. 'BAYER', 'MONOCHROME'
            'resolution': (w, h),
            'pixel_size_um': (w, h),
            'bit_depth': int,
            'available_cameras': list[str],
            'error': Optional[str],
        }``
    """
    info = {
        "connected": False,
        "description": "Thorlabs TSI scientific camera",
        "serial_number": "",
        "model": "",
        "firmware_version": "",
        "sensor_type": "",
        "resolution": (0, 0),
        "pixel_size_um": (0.0, 0.0),
        "bit_depth": 0,
        "available_cameras": [],
        "error": None,
    }

    if not camera_available:
        info["error"] = camera_error
        return info

    try:
        sdk = _get_sdk()
        available = list(sdk.discover_available_cameras())
        info["available_cameras"] = available
        if not available:
            info["error"] = "No Thorlabs scientific cameras detected"
            return info

        target = serial or THORLABS_CAMERA_SERIAL or available[0]
        if target not in available:
            info["error"] = (
                f"Camera serial {target!r} not found. Available: {available}"
            )
            return info

        with sdk.open_camera(target) as cam:
            info.update(
                {
                    "connected": True,
                    "serial_number": str(cam.serial_number),
                    "model": str(getattr(cam, "model", "")),
                    "firmware_version": str(getattr(cam, "firmware_version", "")),
                    "sensor_type": getattr(cam.camera_sensor_type, "name", str(cam.camera_sensor_type)),
                    "resolution": (
                        int(cam.image_width_pixels),
                        int(cam.image_height_pixels),
                    ),
                    "pixel_size_um": (
                        float(cam.sensor_pixel_width_um),
                        float(cam.sensor_pixel_height_um),
                    ),
                    "bit_depth": int(cam.bit_depth),
                }
            )
        return info
    except Exception as exc:  # pragma: no cover - hardware dependent
        logger.exception("camera_device_info failed")
        info["error"] = str(exc)
        return info


__all__ = ["camera_device_info"]


