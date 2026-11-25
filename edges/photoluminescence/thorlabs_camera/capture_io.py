"""
Disk output, auto filenames, and the **Capture** workflow end-to-end.

Aligns with the ThorImageCAM **Capture Configuration** area: folder, name
pattern, format, and single-shot capture — implemented here with env-based
directory (see :data:`thorlabs_camera._config.THORLABS_CAMERA_SAVE_DIR`) and
``yyMMdd_HHmmss_mmm`` stems.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Optional

from ._config import THORLABS_CAMERA_SAVE_DIR


def _auto_capture_filename(file_format: str) -> str:
    """``yyMMdd_HHmmss_mmm`` + extension (milliseconds field is 0–999)."""
    now = datetime.now()
    ms = now.microsecond // 1000
    stem = now.strftime("%y%m%d_%H%M%S") + f"_{ms:03d}"
    ext = (file_format or "jpg").lstrip(".").lower() or "jpg"
    return f"{stem}.{ext}"


def _to_uint8(image) -> "np.ndarray":
    """Scale a uint16 array to uint8 by right-shifting 8 bits."""
    from .sdk_runtime import np

    if image.dtype == np.uint16:
        return (image >> 8).astype(np.uint8)
    return image.astype(np.uint8)


def save_image(image, path: str) -> str:
    """
    Save a numpy image to ``path`` (``.png``, ``.jpg``, ``.tif``, …).

    Tries backends in order: ``imageio`` (native 16-bit for TIFF/PNG),
    ``PIL``, ``matplotlib``.  For formats that only support 8-bit (JPEG)
    each backend is retried with a uint8-scaled copy when the original
    uint16 write fails.

    Returns the absolute path written.
    """
    from .sdk_runtime import np

    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    abs_path = os.path.abspath(path)
    is_16bit = image.dtype == np.uint16

    # --- imageio (preferred: preserves 16-bit for TIFF/PNG) ---
    try:
        import imageio.v3 as iio  # type: ignore

        iio.imwrite(abs_path, image)
        return abs_path
    except Exception:
        pass

    if is_16bit:
        try:
            import imageio.v3 as iio  # type: ignore

            iio.imwrite(abs_path, _to_uint8(image))
            return abs_path
        except Exception:
            pass

    # --- PIL ---
    try:
        from PIL import Image  # type: ignore

        arr = image
        # PIL fromarray only accepts uint8 for RGB/RGBA; uint16 only for 2-D grayscale ('I;16').
        if is_16bit and arr.ndim == 3:
            arr = _to_uint8(arr)
        elif arr.dtype not in (np.uint8, np.uint16):
            arr = arr.astype(np.uint16)
        Image.fromarray(arr).save(abs_path)
        return abs_path
    except Exception:
        pass

    # --- matplotlib (last resort) ---
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as _plt

    img_mpl = (image / 65535.0).astype(np.float32) if is_16bit else image
    if img_mpl.ndim == 2:
        _plt.imsave(abs_path, img_mpl, cmap="gray")
    else:
        _plt.imsave(abs_path, img_mpl)
    return abs_path


def capture_and_save(
    save_path: Optional[str] = None,
    *,
    exposure_ms: float = 10.0,
    file_format: str = "jpg",
    output_dir: Optional[str] = None,
    **kwargs,
) -> str:
    """
    Acquire a frame and save it to disk. Returns the absolute file path.

    If ``save_path`` is *None*, a file is written under ``output_dir`` if
    given, else ``THORLABS_CAMERA_SAVE_DIR`` from the environment, else
    ``./output`` under the current working directory. The auto-generated
    basename is ``yyMMdd_HHmmss_mmm`` plus the ``file_format`` extension.
    """
    from .camera import capture_image

    if save_path is None:
        out_dir = (
            output_dir
            or (THORLABS_CAMERA_SAVE_DIR or None)
            or os.path.join(os.getcwd(), "output")
        )
        os.makedirs(out_dir, exist_ok=True)
        save_path = os.path.join(out_dir, _auto_capture_filename(file_format))

    image = capture_image(exposure_ms=exposure_ms, **kwargs)
    return save_image(image, save_path)


__all__ = ["_auto_capture_filename", "capture_and_save", "save_image"]


