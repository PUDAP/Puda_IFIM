"""
High‑level Python interface for the Thorlabs TLDC LED driver.

This module defines one Python function for each TLDC_* function documented in
the HTML files under `TLDC_instruction`.

It uses `ctypes` to load the native VXIplug&play driver DLL `TLDC_64.dll`
from the Thorlabs installation and provides thin, Pythonic wrappers around
the C API for the most commonly used functions.
"""

from __future__ import annotations

import logging
import os
import ctypes
from typing import Optional, Tuple

from config import TLDC_DLL_PATH, get_tldc_resource_candidates

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DLL loading / configuration
# ---------------------------------------------------------------------------

_driver_configured: bool = False
_dll: Optional[ctypes.WinDLL] = None

# VISA / TLDC C types
ViStatus = ctypes.c_int32
ViBoolean = ctypes.c_ubyte
ViSession = ctypes.c_uint32
ViInt16 = ctypes.c_int16
ViInt32 = ctypes.c_int32
ViReal64 = ctypes.c_double
ViRsrc = ctypes.c_char_p
ViChar = ctypes.c_char


def configure_tldc_driver(
    dll_path: Optional[str] = None,
) -> None:
    """
    Load the TLDC_64.dll VXIplug&play driver and configure basic function
    prototypes that are used by the Python wrappers.

    Args:
        dll_path: Full path to TLDC_64.dll. By default this uses the standard
                  Thorlabs installation directory you provided.
    """
    global _driver_configured, _dll

    if dll_path is None:
        dll_path = TLDC_DLL_PATH
    if not os.path.isfile(dll_path):
        raise FileNotFoundError(f"TLDC_64.dll not found at: {dll_path}")

    # Load the DLL (stdcall / WinAPI calling convention)
    _dll = ctypes.WinDLL(dll_path)

    # --- Prototypes for core functions we actively wrap below ---

    # ViStatus TLDC_init (ViRsrc resourceName, ViBoolean IDQuery,
    #                     ViBoolean resetDevice, ViPSession instrumentHandle);
    _dll.TLDC_init.restype = ViStatus
    _dll.TLDC_init.argtypes = [ViRsrc, ViBoolean, ViBoolean, ctypes.POINTER(ViSession)]

    # ViStatus TLDC_close (ViSession instrumentHandle);
    _dll.TLDC_close.restype = ViStatus
    _dll.TLDC_close.argtypes = [ViSession]

    # ViStatus TLDC_errorQuery (ViSession instrumentHandle, ViPInt32 errorCode,
    #                           ViChar _VI_FAR errorMessage[]);
    _dll.TLDC_errorQuery.restype = ViStatus
    _dll.TLDC_errorQuery.argtypes = [
        ViSession,
        ctypes.POINTER(ViInt32),
        ctypes.c_char_p,
    ]

    # ViStatus TLDC_getLedInfo (ViSession instrumentHandle,
    #                           ViChar _VI_FAR LEDName[],
    #                           ViChar _VI_FAR LEDSerialNumber[],
    #                           ViPReal64 LEDCurrentLimit,
    #                           ViPReal64 LEDForwardVoltage,
    #                           ViPReal64 LEDWavelength);
    _dll.TLDC_getLedInfo.restype = ViStatus
    _dll.TLDC_getLedInfo.argtypes = [
        ViSession,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.POINTER(ViReal64),
        ctypes.POINTER(ViReal64),
        ctypes.POINTER(ViReal64),
    ]

    # ViStatus TLDC_switchLedOutput (ViSession instrumentHandle,
    #                                ViBoolean enableLEDOutput);
    _dll.TLDC_switchLedOutput.restype = ViStatus
    _dll.TLDC_switchLedOutput.argtypes = [ViSession, ViBoolean]

    # ViStatus TLDC_getLedCurrentSetpoint (ViSession instrumentHandle,
    #                                      ViInt16 attribute,
    #                                      ViPReal64 LEDCurrentSetpoint);
    _dll.TLDC_getLedCurrentSetpoint.restype = ViStatus
    _dll.TLDC_getLedCurrentSetpoint.argtypes = [
        ViSession,
        ViInt16,
        ctypes.POINTER(ViReal64),
    ]

    _driver_configured = True


def _ensure_configured() -> None:
    if not _driver_configured:
        raise RuntimeError(
            "TLDC driver is not configured. Call `configure_tldc_driver(...)` "
            "with the correct .NET assembly path on the target PC."
        )


# ---------------------------------------------------------------------------
# Resource / session management
# ---------------------------------------------------------------------------

def TLDC_init(
    resource_name: str,
    id_query: bool,
    reset_device: bool,
) -> Tuple[int, int]:
    """
    Python wrapper for:
        ViStatus TLDC_init (ViRsrc resourceName,
                            ViBoolean IDQuery,
                            ViBoolean resetDevice,
                            ViPSession instrumentHandle);

    Returns (status, instrument_handle).
    """
    _ensure_configured()
    assert _dll is not None

    instr = ViSession(0)
    status = _dll.TLDC_init(
        resource_name.encode("ascii"),
        ViBoolean(1 if id_query else 0),
        ViBoolean(1 if reset_device else 0),
        ctypes.byref(instr),
    )
    # Handle both ctypes and int return types
    status_val = int(status.value) if hasattr(status, 'value') else int(status)
    instr_val = int(instr.value) if hasattr(instr, 'value') else int(instr)
    return status_val, instr_val

def TLDC_close(instrument_handle: int) -> int:
    """
    Python wrapper for:
        ViStatus TLDC_close (ViSession instrumentHandle);

    Returns status.
    """
    _ensure_configured()
    assert _dll is not None
    status = _dll.TLDC_close(ViSession(instrument_handle))
    # Handle both ctypes and int return types
    status_val = int(status.value) if hasattr(status, 'value') else int(status)
    return status_val


# ---------------------------------------------------------------------------
# Resource functions
# ---------------------------------------------------------------------------

def TLDC_findRsrc(instrument_handle: int) -> int:
    """Wrapper for TLDC_findRsrc – see `FunctTLDC_findRsrc.html`."""
    _ensure_configured()
    raise NotImplementedError


def TLDC_getRsrcInfo(instrument_handle: int):
    """Wrapper for TLDC_getRsrcInfo – see `FunctTLDC_getRsrcInfo.html`."""
    _ensure_configured()
    raise NotImplementedError


def TLDC_getRsrcName(instrument_handle: int) -> str:
    """Wrapper for TLDC_getRsrcName – returns the resource name string."""
    _ensure_configured()
    raise NotImplementedError


# ---------------------------------------------------------------------------
# Utility functions (error / status / version / reset)
# ---------------------------------------------------------------------------

def TLDC_errorMessage(instrument_handle: int, status: int) -> str:
    """Wrapper for TLDC_errorMessage – returns a human‑readable error message."""
    _ensure_configured()
    raise NotImplementedError


def TLDC_errorQuery(instrument_handle: int) -> Tuple[int, str]:
    """
    Wrapper for TLDC_errorQuery – returns (err_code, err_message).
    """
    _ensure_configured()
    assert _dll is not None

    err_code = ViInt32(0)
    buf_len = 256
    buf = ctypes.create_string_buffer(buf_len)

    status = _dll.TLDC_errorQuery(
        ViSession(instrument_handle),
        ctypes.byref(err_code),
        buf,
    )

    # Decode up to first NUL; ignore `status` here – caller can check error code
    message = buf.value.decode("ascii", errors="ignore")
    return int(err_code.value), message


def TLDC_selfTest(instrument_handle: int) -> Tuple[int, str]:
    """
    Wrapper for TLDC_selfTest – returns (status_code, message).
    See FunctTLDC_selfTest.html. Not implemented.
    """
    _ensure_configured()
    raise NotImplementedError("TLDC_selfTest is not implemented")


# ---------------------------------------------------------------------------
# LED information / configuration
# ---------------------------------------------------------------------------

def TLDC_getLedInfo(
    instrument_handle: int,
) -> Tuple[str, str, Optional[float], Optional[float], Optional[float]]:
    """
    Wrapper for TLDC_getLedInfo.

    Returns:
        (LEDName, LEDSerialNumber, LEDCurrentLimit, LEDForwardVoltage, LEDWavelength)
    """
    _ensure_configured()
    assert _dll is not None

    name_buf = ctypes.create_string_buffer(256)
    serial_buf = ctypes.create_string_buffer(256)
    cur_limit = ViReal64(0.0)
    fwd_volt = ViReal64(0.0)
    wavelength = ViReal64(0.0)

    status = _dll.TLDC_getLedInfo(
        ViSession(instrument_handle),
        name_buf,
        serial_buf,
        ctypes.byref(cur_limit),
        ctypes.byref(fwd_volt),
        ctypes.byref(wavelength),
    )

    led_name = name_buf.value.decode("ascii", errors="ignore")
    led_sn = serial_buf.value.decode("ascii", errors="ignore")

    # Handle both ctypes and int return types
    status_val = int(status.value) if hasattr(status, 'value') else int(status)

    if status_val != 0:
        # On error, return strings but None for numeric values
        return led_name, led_sn, None, None, None

    return (
        led_name,
        led_sn,
        float(cur_limit.value),
        float(fwd_volt.value),
        float(wavelength.value),
    )



# Attribute values for TLDC_getLedCurrentSetpoint (FunctTLDC_getLedCurrentSetpoint.html)
TLDC_ATTR_SET_VAL = 0   # Set value
TLDC_ATTR_MIN_VAL = 1   # Minimum value
TLDC_ATTR_MAX_VAL = 2   # Maximum value
TLDC_ATTR_DFLT_VAL = 3  # Default value


def TLDC_getLedCurrentSetpoint(instrument_handle: int, attribute: int) -> float:
    """Wrapper for TLDC_getLedCurrentSetpoint – returns LED current setpoint [A]. Use TLDC_ATTR_* constants for attribute."""
    _ensure_configured()
    assert _dll is not None

    value = ViReal64(0.0)
    _ = _dll.TLDC_getLedCurrentSetpoint(
        ViSession(instrument_handle),
        ViInt16(attribute),
        ctypes.byref(value),
    )
    return float(value.value)


def TLDC_setLedCurrentSetpoint(instrument_handle: int, current_amps: float) -> int:
    """Wrapper for TLDC_setLedCurrentSetpoint – sets LED current setpoint [A]."""
    _ensure_configured()
    raise NotImplementedError



def TLDC_switchLedOutput(instrument_handle: int, enable_led_output: bool) -> int:
    """Wrapper for TLDC_switchLedOutput – switches LED output on/off."""
    _ensure_configured()
    assert _dll is not None
    status = _dll.TLDC_switchLedOutput(
        ViSession(instrument_handle),
        ViBoolean(1 if enable_led_output else 0),
    )
    # Handle both ctypes and int return types
    status_val = int(status.value) if hasattr(status, 'value') else int(status)
    return status_val


# ---------------------------------------------------------------------------
# LED Control function
# ---------------------------------------------------------------------------

def led_control(instrument_handle: int) -> None:
    """
    Interactive function to control LED on/off.
    Asks user to turn LED on or off until they choose to finish.
    
    Args:
        instrument_handle: The instrument handle returned from TLDC_init
    """
    if instrument_handle is None or instrument_handle == 0:
        logger.error("Invalid instrument handle. Cannot control LED.")
        return

    logger.info("LED CONTROL")
    logger.info("Options: 'on' - Turn LED on | 'off' - Turn LED off | 'q' - Quit")

    while True:
        try:
            user_input = input("\nEnter command (on/off/q): ").strip().lower()

            if user_input == 'q' or user_input == 'quit':
                logger.info("Exiting LED control...")
                break
            elif user_input == 'on':
                logger.info("Turning LED ON...")
                try:
                    status = TLDC_switchLedOutput(instrument_handle, True)
                    if status == 0:
                        logger.info("LED turned ON successfully")
                    else:
                        logger.error("Failed to turn LED on. Status code: %s", status)
                        try:
                            err_code, err_msg = TLDC_errorQuery(instrument_handle)
                            logger.error("Error Code: %s, Message: %s", err_code, err_msg)
                        except Exception:
                            pass
                except Exception as e:
                    logger.exception("Error turning LED on: %s", e)
            elif user_input == 'off':
                logger.info("Turning LED OFF...")
                try:
                    status = TLDC_switchLedOutput(instrument_handle, False)
                    if status == 0:
                        logger.info("LED turned OFF successfully")
                    else:
                        logger.error("Failed to turn LED off. Status code: %s", status)
                        try:
                            err_code, err_msg = TLDC_errorQuery(instrument_handle)
                            logger.error("Error Code: %s, Message: %s", err_code, err_msg)
                        except Exception:
                            pass
                except Exception as e:
                    logger.exception("Error turning LED off: %s", e)
            else:
                logger.warning("Invalid command: '%s'. Please enter 'on', 'off', or 'q'.", user_input)
        except KeyboardInterrupt:
            logger.info("Interrupted by user. Exiting LED control...")
            break
        except Exception as e:
            logger.exception("Unexpected error: %s", e)


# ---------------------------------------------------------------------------
# VISA error code helpers (for init failures when no session exists yet)
# ---------------------------------------------------------------------------

# VISA error 0xBFFF0011 = -1074003951
VI_ERROR_RSRC_NFOUND = -1074003951  # "Insufficient location information or the device or resource is not present in the system"

def _log_visa_init_error(status: int, resource_name: str) -> None:
    """Log a user-friendly explanation for common VISA init error codes."""
    if status == VI_ERROR_RSRC_NFOUND:
        logger.error(
            "VISA: Resource not found (0xBFFF0011). Resource '%s' not present or not visible. "
            "Check: 1) Close NI MAX and any app using the COM port  2) Device connected and powered  "
            "3) Correct COM port (ASRLn = COMn)  4) Only one VISA stack installed.",
            resource_name,
        )
    else:
        logger.error(
            "See Thorlabs TLDC / NI-VISA documentation for status 0x%08X.",
            status & 0xFFFFFFFF,
        )


# ---------------------------------------------------------------------------
# Main function for device configuration and initialization
# ---------------------------------------------------------------------------

def main_initialization():
    """
    Main function to configure TLDC driver, ensure configuration,
    initialize the device, and display device details.
    """
    logger.info("TLDC Device Configuration and Initialization")

    # Step 1: Configure TLDC driver
    logger.info("[1/4] Configuring TLDC driver...")
    try:
        configure_tldc_driver()
        logger.info("TLDC driver configured successfully")
    except FileNotFoundError as e:
        logger.error("Error: %s. Ensure TLDC_64.dll is installed at the default location or provide the correct path to configure_tldc_driver()", e)
        return
    except Exception as e:
        logger.exception("Error configuring driver: %s", e)
        return

    # Step 2: Ensure configured
    logger.info("[2/4] Verifying driver configuration...")
    try:
        _ensure_configured()
        logger.info("Driver configuration verified")
    except RuntimeError as e:
        logger.error("Error: %s", e)
        return

    # Step 3: Initialize device
    logger.info("[3/4] Initializing TLDC device...")
    # Try these in order; Thorlabs DLL may accept ASRL or COM format (NI MAX shows COM7 = ASRL7::INSTR)
    resource_candidates = get_tldc_resource_candidates()
    id_query = True  # Query device ID
    reset_device = False  # Set to True if you want to reset the device

    instrument_handle = None
    resource_name = None
    last_status = None
    try:
        for resource_name in resource_candidates:
            status, instrument_handle = TLDC_init(
                resource_name=resource_name,
                id_query=id_query,
                reset_device=reset_device,
            )
            if status == 0:
                break
            last_status = status
            instrument_handle = None

        if status == 0:  # Status 0 typically means success
            logger.info("Device initialized successfully. Resource: %s, Handle: %s", resource_name, instrument_handle)
        else:
            logger.error("Initialization returned status code: %s", last_status)
            _log_visa_init_error(last_status, resource_name or resource_candidates[0])
            instrument_handle = None
            return

    except Exception as e:
        logger.exception("Error initializing device: %s", e)
        logger.info(
            "Troubleshooting: Close NI MAX and any program using COM7; check device connected and powered; ensure NI-VISA and Thorlabs TLDC drivers installed."
        )
        return
    
    # Step 4: Check device details
    if instrument_handle is None:
        logger.error("Cannot retrieve device details: device not initialized")
        return

    try:
        logger.info("[4/4] Retrieving device details...")
        led_name, led_sn, cur_limit, fwd_volt, wavelength = TLDC_getLedInfo(instrument_handle)

        logger.info(
            "DEVICE DETAILS: LED Name=%s, Serial=%s, CurrentLimit=%s, ForwardVoltage=%s, Wavelength=%s nm",
            led_name,
            led_sn,
            f"{cur_limit:.3f} A" if cur_limit is not None else "N/A",
            f"{fwd_volt:.3f} V" if fwd_volt is not None else "N/A",
            f"{wavelength:.3f}" if wavelength is not None else "N/A",
        )

        try:
            err_code, err_msg = TLDC_errorQuery(instrument_handle)
            if err_code != 0:
                logger.warning("Device Error Code: %s, Message: %s", err_code, err_msg)
        except Exception:
            pass

        logger.info("Device details retrieved successfully. Handle: %s", instrument_handle)

    except Exception as e:
        logger.exception("Error retrieving device details: %s", e)
        if instrument_handle is not None and instrument_handle != 0:
            try:
                err_code, err_msg = TLDC_errorQuery(instrument_handle)
                logger.error("Error Code: %s, Message: %s", err_code, err_msg)
            except Exception:
                pass
        return None

    return instrument_handle


def main():
    """
    Main function that:
    1. Initializes and configures the TLDC device
    2. Allows user to control LED on/off
    3. Closes the device connection when finished
    """
    instrument_handle = None
    
    try:
        # Step 1: Initialize and configure device
        instrument_handle = main_initialization()
        
        if instrument_handle is None or instrument_handle == 0:
            logger.error("Device initialization failed. Cannot proceed.")
            return

        # Step 2: LED control
        led_control(instrument_handle)

    finally:
        # Step 3: Close device connection
        if instrument_handle is not None and instrument_handle != 0:
            logger.info("CLOSING DEVICE CONNECTION")
            try:
                close_status = TLDC_close(instrument_handle)
                if close_status == 0:
                    logger.info("Device closed successfully")
                else:
                    logger.warning("Device close returned status code: %s", close_status)
            except Exception as e:
                logger.exception("Error closing device: %s", e)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s [%(name)s] %(message)s",
    )
    main()



