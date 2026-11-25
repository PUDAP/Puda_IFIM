"""
Load environment variables from .env for Photoluminescense modules.

The .env file is read from the project root (parent of this package).
Variables are exposed as module-level constants with fallback defaults.
"""

import os
from pathlib import Path

# Load .env from project root (mat-gdt, parent of Photoluminescense)
_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_path)
    except ImportError:
        pass  # python-dotenv not installed; rely on system env only


def _get(key: str, default: str) -> str:
    return os.environ.get(key, default).strip()


# ---------------------------------------------------------------------------
# Thorlabs TLDC LED driver (LED_system.py)
# ---------------------------------------------------------------------------
TLDC_DLL_PATH = _get(
    "TLDC_DLL_PATH",
    r"C:\Program Files (x86)\Thorlabs\TLDC\Drivers\Instr\Bin\TLDC_64.dll",
)

def get_tldc_resource_candidates():
    """Return list of VISA resource strings to try for TLDC (e.g. ASRL12::INSTR, COM12)."""
    raw = _get("TLDC_RESOURCE_CANDIDATES", "ASRL12::INSTR,COM12")
    return [s.strip() for s in raw.split(",") if s.strip()]


# ---------------------------------------------------------------------------
# Thorlabs SC30 shutter (shutter/shutter.py) — do not share the LED COM port
# ---------------------------------------------------------------------------
SC30_SHUTTER_PORT = _get("SC30_SHUTTER_PORT", "COM7")


# ---------------------------------------------------------------------------
# Thorlabs Kinesis / PL system (stage_control.py)
# ---------------------------------------------------------------------------
KINESIS_PATH = _get("KINESIS_PATH", r"C:\Program Files\Thorlabs\Kinesis")
PL_XY_STAGE_SERIAL = _get("PL_XY_STAGE_SERIAL", "103490934")
PL_Z_PIEZO_SERIAL = _get("PL_Z_PIEZO_SERIAL", "41463264")


def _get_float(key: str, default: str) -> float:
    return float(_get(key, default))


# Soft travel limits for the XY stage (mm). Defaults match a 110 x 75 mm table.
PL_XY_X_MIN_MM = _get_float("PL_XY_X_MIN_MM", "0")
PL_XY_X_MAX_MM = _get_float("PL_XY_X_MAX_MM", "110")
PL_XY_Y_MIN_MM = _get_float("PL_XY_Y_MIN_MM", "0")
PL_XY_Y_MAX_MM = _get_float("PL_XY_Y_MAX_MM", "75")


# ---------------------------------------------------------------------------
# AvaSpec spectrometer (spectrometer.py)
# ---------------------------------------------------------------------------
AVASPEC_DLL_DIR = _get(
    "AVASPEC_DLL_DIR",
    "C:/AvaSpecX64-DLL_9.10.1.0/examples/PyQt5",
)


# ---------------------------------------------------------------------------
# Thorlabs Scientific Camera (camera/thorlabs_camera.py)
#
# The Thorlabs TSI SDK ships native DLLs with the "Scientific Camera
# Interfaces" installer. On 64-bit Windows the DLLs are typically located at
# ...\Scientific Camera Interfaces\SDK\Native Toolkit\dlls\Native_64_lib.
# Either install the `thorlabs_tsi_sdk` pip package bundled with the SDK and
# point THORLABS_CAMERA_DLL_DIR at the DLL folder, or copy the DLLs next to
# this package.
# ---------------------------------------------------------------------------
THORLABS_CAMERA_DLL_DIR = _get(
    "THORLABS_CAMERA_DLL_DIR",
    r"C:\Program Files\Thorlabs\Scientific Imaging\Scientific Camera Support"
    r"\Scientific Camera Interfaces\SDK\Native Toolkit\dlls\Native_64_lib",
)

# Optional serial number to open a specific camera. If empty the first
# discovered camera is used.
THORLABS_CAMERA_SERIAL = _get("THORLABS_CAMERA_SERIAL", "")


