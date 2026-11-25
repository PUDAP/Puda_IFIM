import functools
import logging
import os
import threading
import time

from config import (
    KINESIS_PATH,
    PL_XY_STAGE_SERIAL,
    PL_Z_PIEZO_SERIAL,
    PL_XY_X_MIN_MM,
    PL_XY_X_MAX_MM,
    PL_XY_Y_MIN_MM,
    PL_XY_Y_MAX_MM,
)

logger = logging.getLogger(__name__)

_stage_lock = threading.Lock()

stage_available = False
stage_error = None

try:
    import clr

    _clr_path = os.path.normpath(KINESIS_PATH)
    clr.AddReference(os.path.join(_clr_path, "Thorlabs.MotionControl.DeviceManagerCLI.dll"))
    clr.AddReference(os.path.join(_clr_path, "Thorlabs.MotionControl.GenericMotorCLI.dll"))
    clr.AddReference(os.path.join(_clr_path, "Thorlabs.MotionControl.Benchtop.BrushlessMotorCLI.dll"))
    clr.AddReference(os.path.join(_clr_path, "Thorlabs.MotionControl.GenericPiezoCLI.dll"))
    clr.AddReference(os.path.join(_clr_path, "ThorLabs.MotionControl.Benchtop.PiezoCLI.dll"))

    from Thorlabs.MotionControl.DeviceManagerCLI import *
    from Thorlabs.MotionControl.GenericMotorCLI import *
    from Thorlabs.MotionControl.Benchtop.BrushlessMotorCLI import *
    from Thorlabs.MotionControl.GenericPiezoCLI import *
    from Thorlabs.MotionControl.GenericPiezoCLI import Piezo
    from Thorlabs.MotionControl.GenericPiezoCLI import DeviceUnits
    from Thorlabs.MotionControl.Benchtop.PiezoCLI import *
    from System import Decimal  # necessary for real world units

    stage_available = True
except Exception as e:
    stage_error = str(e)
    stage_available = False


CATCH_POSITION_MM = (109.7, 2.26)
SCAN_POSITION_MM = (6.9, 74.1)


def _with_stage_lock(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _stage_lock:
            return fn(*args, **kwargs)

    return wrapper


def validate_xy_position(x_pos: float, y_pos: float) -> None:
    """Reject XY targets outside configured soft travel limits."""
    if not (PL_XY_X_MIN_MM <= float(x_pos) <= PL_XY_X_MAX_MM):
        raise ValueError(
            f"X position {x_pos} mm is outside travel limits "
            f"[{PL_XY_X_MIN_MM}, {PL_XY_X_MAX_MM}] mm"
        )
    if not (PL_XY_Y_MIN_MM <= float(y_pos) <= PL_XY_Y_MAX_MM):
        raise ValueError(
            f"Y position {y_pos} mm is outside travel limits "
            f"[{PL_XY_Y_MIN_MM}, {PL_XY_Y_MAX_MM}] mm"
        )


def require_channel_homed(channel, ch_index: int) -> None:
    """Reject motion if the channel has not completed homing."""
    if not channel.Status.IsHomed:
        raise RuntimeError(
            f"Channel {ch_index} is not homed. Run XY homing before moving."
        )


def _unavailable_error() -> str:
    return stage_error or "Thorlabs Kinesis libraries not available"


# ---------------------------------------------------------------------------
# XY Stage (Benchtop Brushless Motor)
# ---------------------------------------------------------------------------

@_with_stage_lock
def stage_xy_device_info():
    """
    Reads device information for the XY stage (Benchtop Brushless Motor).

    Returns:
        dict: Keys - connected, description, serial_number, firmware_version, error.
    """
    device_info_dict = {
        'connected': False,
        'description': '',
        'serial_number': '',
        'firmware_version': '',
        'error': None,
    }
    serial_no = PL_XY_STAGE_SERIAL
    if not stage_available:
        device_info_dict['error'] = _unavailable_error()
        return device_info_dict

    SimulationManager.Instance.InitializeSimulations()

    device = None
    channel = None

    try:
        logger.info("Building device list...")
        DeviceManagerCLI.BuildDeviceList()
        time.sleep(1.0)

        device_list_net = DeviceManagerCLI.GetDeviceList()
        device_list = [str(dev) for dev in device_list_net] if device_list_net else []
        logger.info("Available devices: %s", device_list)

        if serial_no not in device_list:
            logger.warning("Device %s not found in device list. Attempting to connect...", serial_no)

        device = BenchtopBrushlessMotor.CreateBenchtopBrushlessMotor(serial_no)
        time.sleep(0.5)

        try:
            device.Connect(serial_no)
            time.sleep(1.0)
        except Exception as connect_error:
            logger.error("Connection failed: %s", connect_error)
            try:
                logger.info("Device list size: %s", DeviceManagerCLI.GetDeviceListSize())
            except Exception as alt_error:
                logger.error("Alternative method also failed: %s", alt_error)
                raise connect_error
            device_info_dict['error'] = str(connect_error)
            return device_info_dict

        if not device.IsConnected:
            raise Exception("Device connection failed - device.IsConnected is False")

        channel = device.GetChannel(1)
        channel.StartPolling(250)
        time.sleep(0.5)
        channel.EnableDevice()
        time.sleep(0.5)

        if not channel.IsSettingsInitialized():
            channel.WaitForSettingsInitialized(10000)

        channel.LoadMotorConfiguration(channel.DeviceID)
        channel.SetSettings(channel.MotorDeviceSettings, False)

        device_info = channel.GetDeviceInfo()
        device_info_dict['connected'] = True
        device_info_dict['serial_number'] = str(device_info.SerialNumber)
        device_info_dict['firmware_version'] = str(device_info.FirmwareVersion) if device_info.FirmwareVersion else ''
        device_info_dict['description'] = (
            str(device_info.Description) if hasattr(device_info, 'Description') and device_info.Description else
            str(device_info.Name) if hasattr(device_info, 'Name') and device_info.Name else
            f"XY Stage ({serial_no})"
        )

        logger.info("Firmware Version: %s", device_info_dict['firmware_version'])
        logger.info("Serial Number: %s", device_info_dict['serial_number'])

        channel.StopPolling()
        device.Disconnect()
        return device_info_dict

    except Exception as e:
        logger.exception("Error in stage_xy_device_info: %s", e)
        device_info_dict['error'] = str(e)
        if channel is not None:
            try:
                channel.StopPolling()
            except Exception:
                pass
        if device is not None:
            try:
                if device.IsConnected:
                    device.Disconnect()
            except Exception:
                pass
        return device_info_dict

    finally:
        SimulationManager.Instance.UninitializeSimulations()


@_with_stage_lock
def xy_stage_homing():
    """
    Homes both XY stage channels then moves them to the center position.
    Channel 1 (X) → 55.0 mm, Channel 2 (Y) → 37.5 mm.

    Returns:
        dict: Keys - success (bool), error (str or None).
    """
    serial_no = PL_XY_STAGE_SERIAL
    if not stage_available:
        return {"success": False, "error": _unavailable_error()}

    SimulationManager.Instance.InitializeSimulations()

    device = None
    channels = {}

    channel_map = {
        1: Decimal(55.0),   # X center
        2: Decimal(37.5),   # Y center
    }

    try:
        DeviceManagerCLI.BuildDeviceList()
        device = BenchtopBrushlessMotor.CreateBenchtopBrushlessMotor(serial_no)
        device.Connect(serial_no)

        # Enable and configure all channels before issuing any motion commands.
        # This prevents channel 2 from being in an uninitialized state when
        # channel 1's operations consume significant time.
        for ch_index in channel_map:
            logger.info("--- Initializing Channel %d ---", ch_index)
            channel = device.GetChannel(ch_index)
            channel.StartPolling(250)
            time.sleep(1.0)        # give the controller time to report enabled state
            channel.EnableDevice()
            time.sleep(1.0)

            if not channel.IsSettingsInitialized():
                channel.WaitForSettingsInitialized(10000)

            channel.LoadMotorConfiguration(channel.DeviceID)
            channel.SetSettings(channel.MotorDeviceSettings, False)
            channels[ch_index] = channel

        # Home then move each channel to its center position.
        for ch_index, target_pos in channel_map.items():
            channel = channels[ch_index]
            logger.info("Channel %d homing...", ch_index)
            channel.Home(60000)

            # Home() returns before the controller's IsHomed status bit is set.
            # Poll until homed or timeout to avoid "Device not homed" on MoveTo.
            homed_deadline = time.time() + 30
            while not channel.Status.IsHomed:
                if time.time() > homed_deadline:
                    raise TimeoutError(f"Channel {ch_index} IsHomed status not set within 30 s after Home() returned.")
                time.sleep(0.25)

            logger.info("Channel %d homed. Moving to center: %s mm", ch_index, target_pos)
            channel.MoveTo(target_pos, 60000)
            logger.info("Channel %d moved to %s mm", ch_index, target_pos)

        for channel in channels.values():
            channel.StopPolling()

        device.Disconnect()
        return {"success": True, "error": None}

    except Exception as e:
        logger.error("Error in xy_stage_homing: %s", e)
        for channel in channels.values():
            try:
                channel.StopPolling()
            except Exception:
                pass
        if device is not None:
            try:
                if device.IsConnected:
                    device.Disconnect()
            except Exception:
                pass
        return {"success": False, "error": str(e)}

    finally:
        SimulationManager.Instance.UninitializeSimulations()


@_with_stage_lock
def stage_move(x_pos: float, y_pos: float):
    """
    Moves the XY stage to the specified coordinates at 50 % of max velocity.

    Args:
        x_pos: Target position in mm for Channel 1 (X-axis).
        y_pos: Target position in mm for Channel 2 (Y-axis).

    Returns:
        dict: Keys - success (bool), error (str or None).
    """
    serial_no = PL_XY_STAGE_SERIAL
    device = None
    channels = {}

    try:
        validate_xy_position(x_pos, y_pos)
    except ValueError as e:
        return {"success": False, "error": str(e)}

    if not stage_available:
        return {"success": False, "error": _unavailable_error()}

    target_positions = {
        1: Decimal(x_pos),
        2: Decimal(y_pos),
    }

    try:
        DeviceManagerCLI.BuildDeviceList()
        device = BenchtopBrushlessMotor.CreateBenchtopBrushlessMotor(serial_no)
        device.Connect(serial_no)

        logger.info("Stage moving to X=%s mm, Y=%s mm at 50 %% speed...", x_pos, y_pos)

        # Enable and configure both channels before issuing move commands so
        # that channel 2 is not left in an uninitialized state.
        for ch_index in target_positions:
            channel = device.GetChannel(ch_index)
            channel.StartPolling(250)
            time.sleep(1.0)
            channel.EnableDevice()
            time.sleep(1.0)

            if not channel.IsSettingsInitialized():
                channel.WaitForSettingsInitialized(10000)

            channel.LoadMotorConfiguration(channel.DeviceID)
            channel.SetSettings(channel.MotorDeviceSettings, False)

            # BrushlessTunedMotorSettings does not have AbsMaxMotorSettings.
            # Use the channel velocity parameter API which works for all motor types.
            vel_params = channel.GetVelocityParams()
            max_vel = float(str(vel_params.MaxVelocity))
            vel_params.MaxVelocity = Decimal(max_vel * 0.5)
            channel.SetVelocityParams(vel_params)
            require_channel_homed(channel, ch_index)
            channels[ch_index] = channel

        for ch_index, target_pos in target_positions.items():
            logger.info("Moving Channel %d to %s mm...", ch_index, target_pos)
            channels[ch_index].MoveTo(target_pos, 60000)
            logger.info("Channel %d move complete.", ch_index)

        for channel in channels.values():
            channel.StopPolling()

        logger.info("Stage move to X=%s mm, Y=%s mm complete.", x_pos, y_pos)
        return {"success": True, "error": None}

    except Exception as e:
        logger.error("Error in stage_move: %s", e)
        for channel in channels.values():
            try:
                channel.StopPolling()
            except Exception:
                pass
        if device is not None:
            try:
                if device.IsConnected:
                    device.Disconnect()
            except Exception:
                pass
        return {"success": False, "error": str(e)}

    finally:
        if device is not None:
            try:
                if device.IsConnected:
                    device.Disconnect()
            except Exception:
                pass


@_with_stage_lock
def stage_catch():
    """
    Moves the XY stage to the catch/load position (X=109.7 mm, Y=2.26 mm).

    Returns:
        dict: Keys - success (bool), error (str or None).
    """
    serial_no = PL_XY_STAGE_SERIAL
    x_pos, y_pos = CATCH_POSITION_MM
    try:
        validate_xy_position(x_pos, y_pos)
    except ValueError as e:
        return {"success": False, "error": str(e)}

    if not stage_available:
        return {"success": False, "error": _unavailable_error()}

    SimulationManager.Instance.InitializeSimulations()

    device = None
    channels = {}

    target_positions = {
        1: Decimal(x_pos),
        2: Decimal(y_pos),
    }

    try:
        DeviceManagerCLI.BuildDeviceList()
        device = BenchtopBrushlessMotor.CreateBenchtopBrushlessMotor(serial_no)
        device.Connect(serial_no)

        # Enable and configure all channels before issuing move commands.
        for ch_index in target_positions:
            logger.info("--- Initializing Channel %d ---", ch_index)
            channel = device.GetChannel(ch_index)
            channel.StartPolling(250)
            time.sleep(1.0)
            channel.EnableDevice()
            time.sleep(1.0)

            if not channel.IsSettingsInitialized():
                channel.WaitForSettingsInitialized(10000)

            channel.LoadMotorConfiguration(channel.DeviceID)
            channel.SetSettings(channel.MotorDeviceSettings, False)
            require_channel_homed(channel, ch_index)
            channels[ch_index] = channel

        for ch_index, target_pos in target_positions.items():
            logger.info("Moving Channel %d to %s mm", ch_index, target_pos)
            channels[ch_index].MoveTo(target_pos, 60000)
            logger.info("Channel %d moved to %s mm", ch_index, target_pos)

        for channel in channels.values():
            channel.StopPolling()

        device.Disconnect()
        return {"success": True, "error": None}

    except Exception as e:
        logger.error("Error in stage_catch: %s", e)
        for channel in channels.values():
            try:
                channel.StopPolling()
            except Exception:
                pass
        if device is not None:
            try:
                if device.IsConnected:
                    device.Disconnect()
            except Exception:
                pass
        return {"success": False, "error": str(e)}

    finally:
        SimulationManager.Instance.UninitializeSimulations()


def stage_scan():
    """
    Moves the XY stage to the scan position (X=6.9 mm, Y=74.1 mm).

    Returns:
        dict: Keys - success (bool), error (str or None).
    """
    x_pos, y_pos = SCAN_POSITION_MM
    return stage_move(x_pos, y_pos)


# ---------------------------------------------------------------------------
# Z Stage (Benchtop Piezo)
# ---------------------------------------------------------------------------

@_with_stage_lock
def stage_z_device_info():
    """
    Reads device information and current voltage for the Z piezo stage.

    Returns:
        dict: Keys - connected, description, serial_number, max_voltage,
              current_voltage, error.
    """
    device_info_dict = {
        'connected': False,
        'description': '',
        'serial_number': '',
        'max_voltage': 150.0,
        'current_voltage': 0.0,
        'error': None,
    }

    device = None
    channel = None

    if not stage_available:
        device_info_dict['error'] = _unavailable_error()
        return device_info_dict

    try:
        DeviceManagerCLI.BuildDeviceList()
        serial_no = PL_Z_PIEZO_SERIAL

        device = BenchtopPiezo.CreateBenchtopPiezo(serial_no)
        device.Connect(serial_no)

        channel = device.GetChannel(1)

        if not channel.IsSettingsInitialized():
            channel.WaitForSettingsInitialized(10000)
            if not channel.IsSettingsInitialized():
                raise RuntimeError("Z piezo channel settings failed to initialize")

        channel.StartPolling(250)
        time.sleep(0.25)
        channel.EnableDevice()
        time.sleep(0.25)

        device_info = channel.GetDeviceInfo()
        device_info_dict['description'] = str(device_info.Description)
        device_info_dict['serial_number'] = str(device_info.SerialNumber)
        device_info_dict['connected'] = True

        channel.GetPiezoConfiguration(channel.DeviceID)
        time.sleep(0.25)

        device_max_voltage = float(str(channel.GetMaxOutputVoltage()))
        device_info_dict['max_voltage'] = 150.0  # enforced ceiling for user input

        device_info_dict['current_voltage'] = float(str(channel.GetOutputVoltage()))

        logger.info("Description: %s", device_info_dict['description'])
        logger.info("Serial Number: %s", device_info_dict['serial_number'])
        logger.info("Device max output voltage: %s V", device_max_voltage)
        logger.info("Current voltage: %s V", device_info_dict['current_voltage'])

        channel.StopPolling()
        device.Disconnect()

    except Exception as e:
        logger.exception("Error in stage_z_device_info: %s", e)
        device_info_dict['error'] = str(e)
        try:
            if channel is not None:
                channel.StopPolling()
        except Exception:
            pass
        try:
            if device is not None and device.IsConnected:
                device.Disconnect()
        except Exception:
            pass

    return device_info_dict


@_with_stage_lock
def stage_z_movement_control(voltage):
    """
    Sets the Z piezo stage output voltage.

    Args:
        voltage: Target voltage in Volts (0.0 – 150.0). Accepts float, int,
                 str, or .NET Decimal.

    Returns:
        dict: Keys - success, message, set_voltage, error.
    """
    MAX_ALLOWED_VOLTAGE = 150.0

    result = {
        'success': False,
        'message': '',
        'set_voltage': 0.0,
        'error': None,
    }

    device = None
    channel = None

    try:
        # Normalise voltage to a Python float regardless of input type.
        if voltage is None:
            result['error'] = "Voltage value is None. Please provide a valid voltage."
            result['message'] = result['error']
            return result

        voltage_type = type(voltage).__name__
        if voltage_type == 'Decimal' or hasattr(voltage, 'ToString'):
            voltage_float = float(str(voltage))
        elif isinstance(voltage, (int, float)):
            voltage_float = float(voltage)
        elif isinstance(voltage, str):
            voltage_float = float(voltage.strip().replace(' ', '').replace(',', ''))
        else:
            voltage_float = float(str(voltage))

    except (ValueError, TypeError) as e:
        result['error'] = (
            f"Invalid voltage value: '{voltage}' (type: {type(voltage).__name__}). "
            f"Please provide a valid number (0.0 – {MAX_ALLOWED_VOLTAGE} V)."
        )
        result['message'] = result['error']
        logger.exception("Invalid voltage value '%s': %s", voltage, e)
        return result

    if voltage_float < 0.0:
        result['error'] = (
            f"Voltage cannot be negative. Provided: {voltage_float} V. "
            f"Allowed range: 0.0 – {MAX_ALLOWED_VOLTAGE} V"
        )
        result['message'] = result['error']
        logger.error(result['error'])
        return result

    if voltage_float > MAX_ALLOWED_VOLTAGE:
        result['error'] = (
            f"Voltage exceeds maximum allowed ({MAX_ALLOWED_VOLTAGE} V). "
            f"Provided: {voltage_float} V"
        )
        result['message'] = result['error']
        logger.error(result['error'])
        return result

    if not stage_available:
        result['error'] = _unavailable_error()
        result['message'] = result['error']
        return result

    try:
        DeviceManagerCLI.BuildDeviceList()
        serial_no = PL_Z_PIEZO_SERIAL

        device = BenchtopPiezo.CreateBenchtopPiezo(serial_no)
        device.Connect(serial_no)

        channel = device.GetChannel(1)

        if not channel.IsSettingsInitialized():
            channel.WaitForSettingsInitialized(10000)
            if not channel.IsSettingsInitialized():
                raise RuntimeError("Z piezo channel settings failed to initialize")

        channel.StartPolling(250)
        time.sleep(0.25)
        channel.EnableDevice()
        time.sleep(0.25)

        device_max_voltage = float(str(channel.GetMaxOutputVoltage()))

        if voltage_float > device_max_voltage:
            result['error'] = (
                f"Voltage ({voltage_float} V) exceeds device maximum ({device_max_voltage} V)."
            )
            result['message'] = result['error']
            logger.error(result['error'])
        else:
            logger.info("Setting output voltage to %s V...", voltage_float)
            channel.SetOutputVoltage(Decimal(voltage_float))
            time.sleep(0.5)

            result['set_voltage'] = float(str(channel.GetOutputVoltage()))
            result['success'] = True
            result['message'] = f"Voltage set successfully to {result['set_voltage']} V"
            logger.info(result['message'])

        channel.StopPolling()
        device.Disconnect()

    except Exception as e:
        logger.exception("Error in stage_z_movement_control: %s", e)
        result['error'] = str(e)
        result['message'] = f"Error setting voltage: {str(e)}"
        try:
            if channel is not None:
                channel.StopPolling()
        except Exception:
            pass
        try:
            if device is not None and device.IsConnected:
                device.Disconnect()
        except Exception:
            pass

    return result


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    stage_z_device_info()


