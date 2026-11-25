"""
Session-level camera control: **Camera Control**, **Trigger**, and **Color**
panels in ThorImageCAM terms.

This module holds :class:`ThorlabsCamera` — open/configure/grab — which maps
roughly as follows:

+---------------------------+-----------------------------------------------+
| ThorImageCAM UI           | Implementation                                |
+===========================+===============================================+
| Camera Control            | ``exposure_ms``, ``gain_db``, binning, ROI,   |
| (exposure, FPS, gain, ROI)| ``frame_rate_fps``, ``black_level``, …        |
+---------------------------+-----------------------------------------------+
| Trigger Control           | Fixed **software trigger**, 1 frame per       |
|                           | trigger (``OPERATION_MODE.SOFTWARE_TRIGGERED``). |
|                           | No hardware trigger / bulb / polarity API.    |
+---------------------------+-----------------------------------------------+
| Capture Configuration     | :mod:`thorlabs_camera.capture_io` — path,   |
| (path, format, single)    | format, ``capture_and_save``.                 |
+---------------------------+-----------------------------------------------+
| Color Control             | ``output_color_space`` (sRGB vs linear),      |
| (color space, WB matrix)  | demosaic via SDK default WB matrix only; no   |
|                           | interactive ROI WB or per-channel RGB gains.  |
+---------------------------+-----------------------------------------------+
| Live / streaming          | Not implemented — only single-frame ``grab``. |
+---------------------------+-----------------------------------------------+
| Objective / physical µm | Not implemented — app-specific calibration.   |
+---------------------------+-----------------------------------------------+

Low-level SDK loading lives in :mod:`thorlabs_camera.sdk_runtime`.
Device discovery in :mod:`thorlabs_camera.device_info`.
"""

from __future__ import annotations

import logging
import time
from contextlib import ExitStack
from typing import Optional, Tuple

from ._config import THORLABS_CAMERA_SERIAL
from .capture_io import save_image
from .sdk_runtime import (
    COLOR_SPACE,
    FORMAT,
    OPERATION_MODE,
    SENSOR_TYPE,
    _COLOR_PIPELINE_AVAILABLE,
    _ensure_available,
    _get_mono_to_color_sdk,
    _get_sdk,
    np,
)

logger = logging.getLogger(__name__)


class ThorlabsCamera:
    """
    Context-managed wrapper around a single Thorlabs TSI camera.

    Typical usage::

        with ThorlabsCamera(exposure_ms=50) as cam:
            img = cam.grab()             # single RGB / grayscale ndarray
            cam.save(img, "frame.png")

    The wrapper automatically:

    * opens the SDK and camera,
    * configures exposure, gain, binning, ROI, frame rate,
    * arms the camera and issues software triggers on each ``grab``,
    * demosaics color frames into an ``(H, W, 3)`` uint8/uint16 image,
    * releases all SDK resources on exit.

    Parameters
    ----------
    serial:
        Serial number of the camera to open. Defaults to
        ``THORLABS_CAMERA_SERIAL`` (env) or the first discovered camera.
    exposure_ms:
        Exposure time in milliseconds (converted to us internally).
    gain_db:
        Analog gain in dB.  Ignored if the camera does not support gain.
    bin_x, bin_y:
        Horizontal / vertical binning factor (default 1x1).  Color
        cameras only support 1x1.
    roi:
        Optional ``(upper_left_x, upper_left_y, lower_right_x, lower_right_y)``
        pixel ROI.  Defaults to the full sensor.
    frame_rate_fps:
        Optional manual frame rate (FPS).  If *None*, frame-rate control
        is disabled and the camera runs at its maximum rate for the
        current exposure / ROI / binning.
    black_level:
        Optional black level (ADU) offset.
    hot_pixel_threshold:
        Optional hot-pixel correction threshold.  Enables hot-pixel
        correction when set.
    poll_timeout_ms:
        Per-frame polling timeout.
    led_on:
        Whether to turn on the camera rear-panel status LED.
    output_color_space:
        ``"sRGB"`` (default) or ``"linear"`` for color cameras.
    output_bit_depth:
        ``8`` (default) or ``16``.  Selects uint8 / uint16 output arrays.
    white_balance:
        Optional ``(red, green, blue)`` gain multipliers applied to the
        camera's default white balance matrix diagonal before demosaicking.
        Each value is a positive float where ``1.0`` leaves that channel
        unchanged.  Only effective for color (Bayer) cameras when the
        mono-to-color SDK pipeline is available.  Defaults to *None*
        (use the camera's built-in default white balance unchanged).
    """

    def __init__(
        self,
        serial: Optional[str] = None,
        *,
        exposure_ms: float = 10.0,
        gain_db: Optional[float] = 1.0,
        bin_x: int = 1,
        bin_y: int = 1,
        roi: Optional[Tuple[int, int, int, int]] = (0, 0, 2048, 2048),
        frame_rate_fps: Optional[float] = 35.0,
        black_level: Optional[int] = 1,
        hot_pixel_threshold: Optional[int] = 1,
        poll_timeout_ms: int = 10000,
        led_on: bool = False,
        output_color_space: str = "sRGB",
        output_bit_depth: int = 16,
        white_balance: Optional[Tuple[float, float, float]] = None,
    ) -> None:
        _ensure_available()
        self._serial_request = serial
        self._exposure_ms = float(exposure_ms)
        self._gain_db = gain_db
        self._bin_x = int(bin_x)
        self._bin_y = int(bin_y)
        self._roi = roi
        self._frame_rate_fps = frame_rate_fps
        self._black_level = black_level
        self._hot_pixel_threshold = hot_pixel_threshold
        self._poll_timeout_ms = int(poll_timeout_ms)
        self._led_on = bool(led_on)
        self._output_color_space = output_color_space
        self._output_bit_depth = int(output_bit_depth)
        self._white_balance = white_balance

        self._stack: Optional[ExitStack] = None
        self._cam = None
        self._color_processor = None
        self._is_color: bool = False
        self._armed: bool = False

    def __enter__(self) -> ThorlabsCamera:
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def open(self) -> None:
        """Open the SDK, the camera, and apply the configured settings."""
        if self._cam is not None:
            return

        sdk = _get_sdk()
        stack = ExitStack()

        try:
            available = list(sdk.discover_available_cameras())
            if not available:
                raise RuntimeError("No Thorlabs scientific cameras detected")

            serial = self._serial_request or THORLABS_CAMERA_SERIAL or available[0]
            if serial not in available:
                raise RuntimeError(
                    f"Camera serial {serial!r} not found. Available: {available}"
                )

            cam = stack.enter_context(sdk.open_camera(serial))

            try:
                cam.is_led_on = self._led_on
            except Exception:
                pass

            if self._roi is not None:
                try:
                    from thorlabs_tsi_sdk.tl_camera import ROI  # type: ignore

                    ulx, uly, lrx, lry = [int(v) for v in self._roi]
                    cam.roi = ROI(ulx, uly, lrx, lry)
                except Exception as exc:
                    logger.warning("Failed to apply ROI %s: %s", self._roi, exc)

            is_color = cam.camera_sensor_type == SENSOR_TYPE.BAYER
            if not is_color:
                try:
                    cam.binx = self._bin_x
                    cam.biny = self._bin_y
                except Exception as exc:
                    logger.warning("Failed to set binning: %s", exc)
            elif self._bin_x != 1 or self._bin_y != 1:
                logger.warning(
                    "Color (Bayer) cameras only support 1x1 binning; ignoring %dx%d",
                    self._bin_x,
                    self._bin_y,
                )

            cam.exposure_time_us = max(1, int(round(self._exposure_ms * 1000.0)))

            if self._gain_db is not None:
                try:
                    if hasattr(cam, "convert_decibels_to_gain"):
                        cam.gain = int(cam.convert_decibels_to_gain(float(self._gain_db)))
                    else:
                        cam.gain = int(self._gain_db)
                except Exception as exc:
                    logger.warning("Failed to set gain: %s", exc)

            if self._black_level is not None:
                try:
                    cam.black_level = int(self._black_level)
                except Exception as exc:
                    logger.warning("Failed to set black level: %s", exc)

            if self._hot_pixel_threshold is not None:
                try:
                    cam.is_hot_pixel_correction_enabled = True
                    cam.hot_pixel_correction_threshold = int(self._hot_pixel_threshold)
                except Exception as exc:
                    logger.warning("Failed to set hot pixel correction: %s", exc)

            if self._frame_rate_fps is not None:
                try:
                    cam.frame_rate_control_value = float(self._frame_rate_fps)
                    cam.is_frame_rate_control_enabled = True
                except Exception as exc:
                    logger.warning("Failed to enable frame-rate control: %s", exc)
            else:
                try:
                    cam.is_frame_rate_control_enabled = False
                except Exception:
                    pass

            cam.frames_per_trigger_zero_for_unlimited = 1
            cam.operation_mode = OPERATION_MODE.SOFTWARE_TRIGGERED
            cam.image_poll_timeout_ms = self._poll_timeout_ms

            color_processor = None
            if is_color and _COLOR_PIPELINE_AVAILABLE:
                color_sdk = _get_mono_to_color_sdk()
                if self._white_balance is not None:
                    r, g, b = self._white_balance
                    wb = list(cam.get_default_white_balance_matrix())
                    wb[0] *= r
                    wb[4] *= g
                    wb[8] *= b
                else:
                    wb = cam.get_default_white_balance_matrix()
                color_processor = color_sdk.create_mono_to_color_processor(
                    cam.camera_sensor_type,
                    cam.color_filter_array_phase,
                    cam.get_color_correction_matrix(),
                    wb,
                    cam.bit_depth,
                )
                try:
                    color_processor.color_space = (
                        COLOR_SPACE.SRGB
                        if self._output_color_space.lower() == "srgb"
                        else COLOR_SPACE.LINEAR_SRGB
                    )
                    color_processor.output_format = FORMAT.RGB_PIXEL
                except Exception as exc:
                    logger.warning("Failed to configure color processor: %s", exc)

            cam.arm(2)

            self._cam = cam
            self._color_processor = color_processor
            self._is_color = bool(is_color)
            self._armed = True
            self._stack = stack
        except Exception:
            stack.close()
            raise

    def close(self) -> None:
        """Disarm the camera and release all SDK resources."""
        try:
            if self._cam is not None and self._armed:
                try:
                    self._cam.disarm()
                except Exception:  # pragma: no cover
                    logger.exception("Camera disarm failed")
            if self._color_processor is not None:
                try:
                    self._color_processor.dispose()
                except Exception:  # pragma: no cover
                    logger.exception("Color processor dispose failed")
        finally:
            self._armed = False
            self._cam = None
            self._color_processor = None
            if self._stack is not None:
                self._stack.close()
                self._stack = None

    @property
    def is_color(self) -> bool:
        """True when the camera reports a Bayer color sensor."""
        return self._is_color

    @property
    def image_shape(self) -> Tuple[int, int]:
        """``(height, width)`` of the current readout region."""
        self._require_open()
        return (int(self._cam.image_height_pixels), int(self._cam.image_width_pixels))

    @property
    def exposure_ms(self) -> float:
        self._require_open()
        return float(self._cam.exposure_time_us) / 1000.0

    @exposure_ms.setter
    def exposure_ms(self, value: float) -> None:
        self._require_open()
        self._cam.exposure_time_us = max(1, int(round(float(value) * 1000.0)))

    def _require_open(self) -> None:
        if self._cam is None:
            raise RuntimeError("Camera is not open. Use the context manager or call open().")

    def grab(self, *, timeout_s: float = 5.0) -> "np.ndarray":
        """
        Acquire a single frame and return it as a numpy array.

        Mono cameras return a 2-D array of shape ``(H, W)`` with the
        native bit depth (uint8 for <=8 bit, uint16 otherwise).
        Color (Bayer) cameras return an ``(H, W, 3)`` RGB array at
        :attr:`output_bit_depth`.

        Raises:
            TimeoutError: if no frame is delivered within ``timeout_s``.
        """
        self._require_open()

        self._cam.issue_software_trigger()

        deadline = time.time() + float(timeout_s)
        frame = None
        while time.time() < deadline:
            frame = self._cam.get_pending_frame_or_null()
            if frame is not None:
                break
            time.sleep(0.001)

        if frame is None:
            raise TimeoutError(
                f"No frame received within {timeout_s:.2f} s. "
                "Check exposure time and camera connection."
            )

        raw = np.copy(frame.image_buffer).reshape(
            int(self._cam.image_height_pixels),
            int(self._cam.image_width_pixels),
        )

        if not self._is_color or self._color_processor is None:
            if self._output_bit_depth <= 8 and raw.dtype == np.uint16:
                # Scale from native sensor bit depth (e.g. 12-bit values in a
                # uint16 array) down to 8-bit so the saved image is not nearly
                # black when opened in standard viewers that expect 16-bit full
                # scale (0-65535).
                sensor_bits = int(getattr(self._cam, "bit_depth", 16))
                shift = max(0, sensor_bits - 8)
                return (raw >> shift).astype(np.uint8)
            return raw

        height, width = raw.shape
        if self._output_bit_depth <= 8:
            rgb = self._color_processor.transform_to_24(raw, width, height)
            rgb = np.asarray(rgb, dtype=np.uint8).reshape(height, width, 3)
        else:
            rgb = self._color_processor.transform_to_48(raw, width, height)
            rgb = np.asarray(rgb, dtype=np.uint16).reshape(height, width, 3)
        return rgb

    @staticmethod
    def save(image: "np.ndarray", path: str) -> str:
        """Save array to ``path``; see :func:`thorlabs_camera.capture_io.save_image`."""
        return save_image(image, path)


def capture_image(
    exposure_ms: float = 10.0,
    *,
    serial: Optional[str] = None,
    gain_db: Optional[float] = 1.0,
    bin_x: int = 1,
    bin_y: int = 1,
    roi: Optional[Tuple[int, int, int, int]] = (0, 0, 2048, 2048),
    frame_rate_fps: Optional[float] = 35.0,
    black_level: Optional[int] = 1,
    hot_pixel_threshold: Optional[int] = 1,
    poll_timeout_ms: int = 10000,
    led_on: bool = False,
    output_color_space: str = "sRGB",
    output_bit_depth: int = 16,
    white_balance: Optional[Tuple[float, float, float]] = None,
    timeout_s: float = 5.0,
) -> "np.ndarray":
    """
    Acquire a single image from the first (or selected) Thorlabs camera.

    See :class:`ThorlabsCamera` for parameter meaning.
    """
    with ThorlabsCamera(
        serial=serial,
        exposure_ms=exposure_ms,
        gain_db=gain_db,
        bin_x=bin_x,
        bin_y=bin_y,
        roi=roi,
        frame_rate_fps=frame_rate_fps,
        black_level=black_level,
        hot_pixel_threshold=hot_pixel_threshold,
        poll_timeout_ms=poll_timeout_ms,
        led_on=led_on,
        output_color_space=output_color_space,
        output_bit_depth=output_bit_depth,
        white_balance=white_balance,
    ) as cam:
        return cam.grab(timeout_s=timeout_s)


__all__ = [
    "ThorlabsCamera",
    "capture_image",
]


