import csv
import logging
import os
import threading
import time

from config import AVASPEC_DLL_DIR as _AVASPEC_DLL_DIR

logger = logging.getLogger(__name__)

_lock = threading.RLock()
_MEASURE_TIMEOUT_MARGIN_S = 5.0
_POLL_INTERVAL_S = 0.001

# ---------------------------------------------------------------------------
# Spectrometer (AvaSpec) support
# ---------------------------------------------------------------------------

spectrometer_available = False
spectrometer_error = None

try:
    # Path from .env (config) or default
    if os.path.isdir(_AVASPEC_DLL_DIR):
        os.add_dll_directory(_AVASPEC_DLL_DIR)

    import numpy as np
    from AvaSpec_utils import globals as avaglobals
    from AvaSpec_utils.avaspec import (
        AVS_Init,
        AVS_GetNrOfDevices,
        AVS_GetList,
        AVS_Activate,
        AVS_PrepareMeasure,
        AVS_Measure,
        AVS_PollScan,
        AVS_GetScopeData,
        AVS_GetLambda,
        AvsIdentityType,
        MeasConfigType,
        DeviceConfigType,
        AVS_UseHighResAdc,
        AVS_GetParameter,
        AVS_StopMeasure,
        AVS_Deactivate,
        AVS_Done,
    )

    spectrometer_available = True
except Exception as e:
    spectrometer_error = str(e)
    spectrometer_available = False
    np = None
    avaglobals = None
    AVS_StopMeasure = None
    AVS_Deactivate = None
    AVS_Done = None


def measure_timeout_s(
    integration_time_ms: float, averages: int, margin_s: float = _MEASURE_TIMEOUT_MARGIN_S
) -> float:
    """Deadline for one scan: integration × averages plus a fixed margin."""
    n = max(int(averages), 1)
    return (float(integration_time_ms) * n / 1000.0) + margin_s


def poll_scan_until_ready(
    handle,
    timeout_s: float,
    *,
    poll_fn=None,
    stop_fn=None,
    sleep_fn=None,
    monotonic_fn=None,
) -> None:
    """Poll until a scan is ready or raise TimeoutError after timeout_s."""
    poll = poll_fn if poll_fn is not None else AVS_PollScan
    stop = stop_fn if stop_fn is not None else AVS_StopMeasure
    sleep = sleep_fn if sleep_fn is not None else time.sleep
    now = monotonic_fn if monotonic_fn is not None else time.monotonic

    deadline = now() + timeout_s
    while True:
        if poll(handle):
            return
        if now() >= deadline:
            if stop is not None and handle is not None:
                try:
                    stop(handle)
                except Exception:
                    logger.exception("AVS_StopMeasure failed after poll timeout")
            raise TimeoutError(
                f"Spectrometer scan did not complete within {timeout_s:.1f} s"
            )
        sleep(_POLL_INTERVAL_S)


def spectrometer_device_info():
    """
    Detect and initialize the AvaSpec spectrometer.

    Returns:
        dict: {
            'connected': bool,
            'description': str,
            'serial_number': str,
            'error': Optional[str],
        }
    """
    info = {
        "connected": False,
        "description": "AvaSpec spectrometer",
        "serial_number": "",
        "error": None,
    }

    if not spectrometer_available or avaglobals is None:
        info["error"] = spectrometer_error or "Spectrometer libraries not available"
        return info

    with _lock:
        return _spectrometer_device_info_unlocked(info)


def _spectrometer_device_info_unlocked(info):
    try:
        # Initialize and scan for devices
        AVS_Init(0)
        nr = AVS_GetNrOfDevices()
        if nr <= 0:
            info["error"] = "No spectrometer devices found"
            return info

        req = 0
        mylist = AvsIdentityType * 1
        ret = AVS_GetList(75, req, mylist)
        identity = ret[1]
        serial = identity.SerialNumber.decode("utf-8").strip()

        handle = AVS_Activate(identity)
        avaglobals.dev_handle = handle

        # Read detector configuration and wavelength calibration
        devcon = DeviceConfigType
        reqsize = 0
        devinfo = AVS_GetParameter(avaglobals.dev_handle, 63484, reqsize, devcon)
        avaglobals.pixels = devinfo[1].m_Detector_m_NrPixels

        lam = AVS_GetLambda(avaglobals.dev_handle, avaglobals.wavelength)
        for x in range(avaglobals.pixels):
            avaglobals.wavelength[x] = lam[x]

        info["connected"] = True
        info["serial_number"] = serial
        return info
    except Exception as e:
        info["error"] = str(e)
        return info


def spectrometer_measure_data(integration_time_ms: float, averages: int = 1):
    """
    Perform a single spectrometer measurement and return the raw arrays.

    Args:
        integration_time_ms (float): Integration time in ms.
        averages (int): Number of averages to use.

    Returns:
        tuple[list[float], list[float]]: (wavelengths, intensities) — one value per pixel.
    """
    if not spectrometer_available or avaglobals is None:
        raise RuntimeError(spectrometer_error or "Spectrometer libraries not available")

    with _lock:
        return _spectrometer_measure_data_unlocked(integration_time_ms, averages)


def _spectrometer_measure_data_unlocked(integration_time_ms: float, averages: int):
    if getattr(avaglobals, "dev_handle", 0) == 0:
        info = {
            "connected": False,
            "description": "AvaSpec spectrometer",
            "serial_number": "",
            "error": None,
        }
        info = _spectrometer_device_info_unlocked(info)
        if not info.get("connected"):
            raise RuntimeError(info.get("error") or "Failed to connect to spectrometer")

    AVS_UseHighResAdc(avaglobals.dev_handle, True)

    measconfig = MeasConfigType()
    measconfig.m_StartPixel = 0
    measconfig.m_StopPixel = avaglobals.pixels - 1
    measconfig.m_IntegrationTime = float(integration_time_ms)
    measconfig.m_IntegrationDelay = 0
    measconfig.m_NrAverages = int(averages)
    measconfig.m_CorDynDark_m_Enable = 0
    measconfig.m_CorDynDark_m_ForgetPercentage = 0
    measconfig.m_Smoothing_m_SmoothPix = 0
    measconfig.m_Smoothing_m_SmoothModel = 0
    measconfig.m_SaturationDetection = 0
    measconfig.m_Trigger_m_Mode = 0
    measconfig.m_Trigger_m_Source = 0
    measconfig.m_Trigger_m_SourceType = 0
    measconfig.m_Control_m_StrobeControl = 0
    measconfig.m_Control_m_LaserDelay = 0
    measconfig.m_Control_m_LaserWidth = 0
    measconfig.m_Control_m_LaserWaveLength = 0.0
    measconfig.m_Control_m_StoreToRam = 0

    prepare_status = AVS_PrepareMeasure(avaglobals.dev_handle, measconfig)
    if prepare_status not in (0, None) and int(prepare_status) < 0:
        raise RuntimeError(f"AVS_PrepareMeasure failed with status {prepare_status}")

    timeout_s = measure_timeout_s(integration_time_ms, averages)
    measure_status = AVS_Measure(avaglobals.dev_handle, 0, 1)
    if measure_status not in (0, None) and int(measure_status) < 0:
        raise RuntimeError(f"AVS_Measure failed with status {measure_status}")

    poll_scan_until_ready(avaglobals.dev_handle, timeout_s)

    timestamp = 0
    ret = AVS_GetScopeData(avaglobals.dev_handle, timestamp, avaglobals.spectraldata)
    timestamp = ret[0]
    for x in range(avaglobals.pixels):
        avaglobals.spectraldata[x] = ret[1][x]

    wavelengths = list(avaglobals.wavelength[:avaglobals.pixels])
    intensities = list(avaglobals.spectraldata[:avaglobals.pixels])
    return wavelengths, intensities


def spectrometer_close() -> None:
    """Deactivate the spectrometer session and release the AvaSpec library."""
    with _lock:
        handle = getattr(avaglobals, "dev_handle", 0) if avaglobals is not None else 0
        if handle:
            if AVS_StopMeasure is not None:
                try:
                    AVS_StopMeasure(handle)
                except Exception:
                    logger.exception("AVS_StopMeasure failed during spectrometer_close")
            if AVS_Deactivate is not None:
                try:
                    AVS_Deactivate(handle)
                except Exception:
                    logger.exception("AVS_Deactivate failed during spectrometer_close")
            if avaglobals is not None:
                avaglobals.dev_handle = 0
        if AVS_Done is not None:
            try:
                AVS_Done()
            except Exception:
                logger.exception("AVS_Done failed during spectrometer_close")


def generate_spectrum_plot(
    wavelengths: list[float],
    intensities: list[float],
    save_path: str | None = None,
    title: str = "Photoluminescence Spectrum",
) -> tuple[str, str]:
    """
    Save raw spectrum CSV, then a publication-quality PNG plot.

    Uses the non-interactive Agg backend so it works in headless / server contexts.

    Args:
        wavelengths: Wavelength values in nm.
        intensities: Intensity values (counts).
        save_path: Destination PNG path.  When *None* a timestamped file is
            created under ``<project>/output/``.  A matching ``.csv`` is written
            beside the PNG (same stem).
        title: Plot title.

    Returns:
        ``(png_path, csv_path)`` — absolute paths to the saved files.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as _plt

    if save_path is None:
        from datetime import datetime

        output_dir = os.path.join(os.path.dirname(__file__), "output")
        os.makedirs(output_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        save_path = os.path.join(output_dir, f"spectrum_{stamp}.png")

    png_path = os.path.abspath(save_path)
    csv_path = os.path.splitext(png_path)[0] + ".csv"

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["wavelength_nm", "intensity_counts"])
        writer.writerows(zip(wavelengths, intensities))

    fig, ax = _plt.subplots(figsize=(12, 5))
    ax.plot(wavelengths, intensities, linewidth=0.8, color="#1f77b4")
    ax.set_xlabel("Wavelength (nm)", fontsize=12)
    ax.set_ylabel("Intensity (counts)", fontsize=12)
    ax.set_title(title, fontsize=14)
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.tick_params(labelsize=10)
    if wavelengths:
        ax.set_xlim(wavelengths[0], wavelengths[-1])
    fig.tight_layout()
    fig.savefig(png_path, dpi=150)
    _plt.close(fig)

    return png_path, csv_path


__all__ = [
    "spectrometer_available",
    "spectrometer_error",
    "spectrometer_device_info",
    "spectrometer_measure_data",
    "spectrometer_close",
    "poll_scan_until_ready",
    "measure_timeout_s",
    "generate_spectrum_plot",
]



