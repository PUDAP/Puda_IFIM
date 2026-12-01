"""PUDA driver for the MAT-GDT photoluminescence instrument stack."""

from __future__ import annotations

import os
import threading
from typing import Any

from puda import command, machine_state, safety, tlm_stream


class PhotoluminescenceDriver:
    """Controls the MAT-GDT photoluminescence stage, LED, shutter, spectrometer, LAC, and camera directly."""

    def __init__(self, settings: dict[str, str] | None = None):
        for key, value in (settings or {}).items():
            if value is not None:
                os.environ[key] = str(value)
        self._led_handle: int | None = None
        self._shutter = None
        self._lac = None
        self._state: dict[str, Any] = {}
        self._lock = threading.RLock()

    @machine_state
    def snapshot(self) -> dict:
        return {
            "led_initialized": self._led_handle is not None,
            "shutter_connected": self._shutter is not None,
            "lac_connected": self._lac is not None,
            "last_state": self._state,
        }

    def _led(self) -> int:
        if self._led_handle is None:
            import LED_system
            handle = LED_system.main_initialization()
            if not handle:
                raise RuntimeError("TLDC LED initialization failed")
            self._led_handle = handle
        return self._led_handle

    @command
    def led_info(self) -> dict:
        """Read LED identity and electrical limits."""
        import LED_system
        name, serial, current_limit, forward_voltage, wavelength = LED_system.TLDC_getLedInfo(self._led())
        return {"name": name, "serial_number": serial, "current_limit": current_limit, "forward_voltage": forward_voltage, "wavelength": wavelength}

    @command
    def led_status(self) -> dict:
        """Read the LED current setpoint and last device error."""
        import LED_system
        handle = self._led()
        error_code, error_message = LED_system.TLDC_errorQuery(handle)
        return {"current_setpoint": LED_system.TLDC_getLedCurrentSetpoint(handle, LED_system.TLDC_ATTR_SET_VAL), "error_code": error_code, "error_message": error_message}

    @command
    @safety(summary="Turns the excitation LED output on or off.", hazards=["bright light", "optical exposure", "sample heating"], requires="Optical enclosure, sample, current setting, and personnel protection must be verified.", forbidden_when="Do not enable the LED with an open optical path or unprotected viewing access.", confirm=True)
    def switch_led_output(self, enabled: bool) -> dict:
        """Enable or disable the Thorlabs LED driver output."""
        import LED_system
        status = LED_system.TLDC_switchLedOutput(self._led(), enabled)
        if status != 0:
            raise RuntimeError(f"TLDC_switchLedOutput returned VISA status {status}")
        self._state["led_output"] = enabled
        return {"enabled": enabled, "status": status}

    @command
    def stage_info(self) -> dict:
        """Read XY stage and Z piezo device information."""
        import stage_control
        return {"xy": stage_control.stage_xy_device_info(), "z": stage_control.stage_z_device_info()}

    @command
    @safety(summary="Homes the photoluminescence XY stage.", hazards=["collision", "pinch"], requires="The full XY travel area must be clear.", forbidden_when="Do not home while a person or fixture obstructs the stage.", confirm=True)
    def stage_xy_home(self) -> dict:
        import stage_control
        result = stage_control.xy_stage_homing()
        self._state["xy_homed"] = bool(result.get("success"))
        if not result.get("success"):
            raise RuntimeError(result.get("error") or result.get("message") or "XY homing failed")
        return result

    def _require_xy_homed(self) -> None:
        if not self._state.get("xy_homed"):
            raise RuntimeError("XY stage is not homed in this edge session")

    @command
    @safety(summary="Moves the photoluminescence XY stage.", hazards=["collision", "pinch", "sample damage"], requires="The stage must be homed and target coordinates and path verified.", forbidden_when="Do not move with an obstructed stage or unsecured sample.", confirm=True)
    def stage_xy_move(self, x_mm: float, y_mm: float) -> dict:
        import stage_control
        self._require_xy_homed()
        result = stage_control.stage_move(x_mm, y_mm)
        if not result.get("success"):
            raise RuntimeError(result.get("error") or result.get("message") or "XY move failed")
        return result

    @command
    @safety(summary="Moves the XY stage to the deployment catch position.", hazards=["collision", "pinch"], requires="The stage must be homed and the catch path clear.", forbidden_when="Do not use after fixture changes without revalidation.", confirm=True)
    def stage_xy_to_catch(self) -> dict:
        import stage_control
        self._require_xy_homed()
        result = stage_control.stage_catch()
        if not result.get("success"):
            raise RuntimeError(result.get("error") or result.get("message") or "catch move failed")
        return result

    @command
    @safety(summary="Moves the XY stage to the deployment scan position.", hazards=["collision", "pinch"], requires="The stage must be homed and the scan path clear.", forbidden_when="Do not use after fixture changes without revalidation.", confirm=True)
    def stage_xy_to_scan(self) -> dict:
        import stage_control
        self._require_xy_homed()
        result = stage_control.stage_scan()
        if not result.get("success"):
            raise RuntimeError(result.get("error") or result.get("message") or "scan move failed")
        return result

    @command
    @safety(summary="Changes the Z piezo drive voltage and position.", hazards=["high voltage", "sample collision", "piezo motion"], requires="Voltage limit and optical/sample clearance must be verified.", forbidden_when="Do not exceed the configured voltage limit or move into the sample.", confirm=True)
    def stage_z_set_voltage(self, voltage: float) -> dict:
        import stage_control
        result = stage_control.stage_z_movement_control(voltage)
        if not result.get("success"):
            raise RuntimeError(result.get("error") or result.get("message") or "Z voltage change failed")
        return result

    def _get_shutter(self):
        if self._shutter is None:
            from config import SC30_SHUTTER_PORT
            from shutter import open_sc30
            self._shutter, _ = open_sc30(SC30_SHUTTER_PORT)
        return self._shutter

    @command
    def shutter_identify(self) -> str:
        return self._get_shutter().identify()

    @command
    def shutter_status(self, channel: int) -> dict:
        shutter = self._get_shutter()
        return {"channel": channel, "open": shutter.is_open(channel), "raw_state": shutter.get_shutter_state_raw(channel), "mode": shutter.get_mode()}

    @command
    @safety(summary="Opens an optical shutter.", hazards=["optical exposure", "bright light"], requires="The optical path must be enclosed and safe for exposure.", forbidden_when="Do not open with an unsafe or unprotected optical path.", confirm=True)
    def open_shutter(self, channel: int, timeout: float = 5.0) -> dict:
        success = self._get_shutter().open_shutter(channel, timeout=timeout)
        if not success:
            raise RuntimeError(f"shutter channel {channel} did not reach open state")
        return {"channel": channel, "open": True}

    @command
    def close_shutter(self, channel: int, timeout: float = 5.0) -> dict:
        success = self._get_shutter().close_shutter(channel, timeout=timeout)
        if not success:
            raise RuntimeError(f"shutter channel {channel} did not reach closed state")
        return {"channel": channel, "open": False}

    @command
    @safety(summary="Changes the shutter controller operating mode.", hazards=["unexpected shutter actuation", "optical exposure"], requires="The SC30 mode number and optical effect must be reviewed.", forbidden_when="Do not change mode while the optical path is unsafe.", confirm=True)
    def set_shutter_mode(self, mode: int) -> str:
        return self._get_shutter().set_mode(mode)

    def _get_lac(self):
        if self._lac is None:
            from LAC import LACController
            lac = LACController(name="LAC-PUDA")
            if not lac.connect():
                raise RuntimeError("Actuonix LAC connection failed")
            self._lac = lac
        return self._lac

    @command
    def lac_status(self) -> dict:
        lac = self._get_lac()
        lac.refresh_status()
        state = lac.state
        return {"connected": state.is_connected, "current_percent": state.current_percent, "current_adc": state.current_adc, "speed_percent": state.speed_percent, "accuracy_percent": state.accuracy_percent, "retract_limit_adc": state.retract_limit_adc, "extend_limit_adc": state.extend_limit_adc}

    @command
    @safety(summary="Moves the Actuonix linear actuator.", hazards=["collision", "pinch", "optical path change"], requires="Target position and actuator travel must be clear.", forbidden_when="Do not move into a fixture or change the optical path while exposed.", confirm=True)
    def lac_move_to(self, target: str) -> dict:
        """Move the LAC to a numeric percentage or named alias."""
        try:
            value: str | float = float(target)
        except ValueError:
            value = target
        result = self._get_lac().move_to(value)
        return {"start_percent": result.start_percent, "start_adc": result.start_adc, "end_percent": result.end_percent, "end_adc": result.end_adc, "travel_percent": result.travel_percent}

    @command
    @safety(summary="Changes Actuonix LAC speed, accuracy, and travel limits.", hazards=["configuration change", "collision"], requires="All percentages and mechanical limits must be reviewed.", forbidden_when="Do not widen limits beyond the physically validated travel range.", confirm=True)
    def lac_configure(self, speed_percent: float, accuracy_percent: float, retract_limit_percent: float, extend_limit_percent: float) -> bool:
        self._get_lac().configure(speed_percent=speed_percent, accuracy_percent=accuracy_percent, retract_limit_percent=retract_limit_percent, extend_limit_percent=extend_limit_percent)
        return True

    @command
    def spectrometer_info(self) -> dict:
        import spectrometer
        return spectrometer.spectrometer_device_info()

    @command
    def spectrometer_measure_once(self, integration_time_ms: float, averages: int = 1) -> dict:
        """Acquire one averaged spectrum and save its plot and CSV."""
        import spectrometer
        wavelengths, intensities = spectrometer.spectrometer_measure_data(integration_time_ms, averages)
        plot_path, csv_path = spectrometer.generate_spectrum_plot(wavelengths, intensities, title=f"PL Spectrum (int={integration_time_ms:.0f} ms, avg={averages})")
        return {"plot_file": plot_path, "csv_file": csv_path, "points": len(wavelengths)}

    @command
    def camera_info(self) -> dict:
        from thorlabs_camera.device_info import camera_device_info
        from thorlabs_camera.sdk_runtime import camera_available, camera_error
        with self._lock:
            info = camera_device_info()
        info["sdk_available"] = bool(camera_available)
        info["sdk_error"] = camera_error or ""
        return info

    @command
    def camera_capture(
        self,
        exposure_ms: float,
        file_format: str = "tiff",
        gain_db: float = -1.0,
        bin_x: int = 1,
        bin_y: int = 1,
        frame_rate_fps: float = 0.0,
        output_bit_depth: int = 16,
        use_roi: bool = True,
        roi_upper_left_x: int = 0,
        roi_upper_left_y: int = 0,
        roi_lower_right_x: int = 2048,
        roi_lower_right_y: int = 2048,
        black_level: int = 1,
        hot_pixel_threshold: int = 1,
        poll_timeout_ms: int = 10000,
        led_on: bool = False,
        output_color_space: str = "sRGB",
        white_balance_red: float | None = None,
        white_balance_green: float | None = None,
        white_balance_blue: float | None = None,
    ) -> dict:
        """Capture one Thorlabs camera frame and save it to the configured directory."""
        from thorlabs_camera.capture_io import capture_and_save

        roi = None
        if use_roi:
            if not (0 <= roi_upper_left_x < roi_lower_right_x and 0 <= roi_upper_left_y < roi_lower_right_y):
                raise ValueError("ROI requires nonnegative upper-left coordinates and increasing bounds")
            roi = (roi_upper_left_x, roi_upper_left_y, roi_lower_right_x, roi_lower_right_y)
        channels = (white_balance_red, white_balance_green, white_balance_blue)
        white_balance = None
        if any(channel is not None for channel in channels) and all(
            channel is None or channel > 0 for channel in channels
        ):
            white_balance = tuple(1.0 if channel is None else channel for channel in channels)
        kwargs: dict[str, Any] = {
            "exposure_ms": exposure_ms,
            "file_format": file_format.lstrip("."),
            "bin_x": bin_x,
            "bin_y": bin_y,
            "roi": roi,
            "frame_rate_fps": None if frame_rate_fps <= 0 else frame_rate_fps,
            "black_level": 1 if black_level < 0 else black_level,
            "hot_pixel_threshold": 1 if hot_pixel_threshold < 0 else hot_pixel_threshold,
            "poll_timeout_ms": 2000 if poll_timeout_ms == 0 else poll_timeout_ms,
            "led_on": led_on,
            "output_color_space": output_color_space,
            "output_bit_depth": output_bit_depth,
            "white_balance": white_balance,
        }
        if gain_db >= 0:
            kwargs["gain_db"] = gain_db
        with self._lock:
            return {"file_path": str(capture_and_save(**kwargs))}

    @command
    def dispose_thorlabs_camera_sdk(self) -> bool:
        """Release the camera SDK handles. The next camera operation can reopen them."""
        from thorlabs_camera.sdk_runtime import dispose_sdk

        with self._lock:
            dispose_sdk()
        return True

    @tlm_stream(interval=10.0, name="devices")
    def device_stream(self) -> dict | None:
        result: dict[str, Any] = {}
        for name, reader in (("stage", self.stage_info), ("spectrometer", self.spectrometer_info), ("camera", self.camera_info)):
            try:
                result[name] = reader()
            except Exception as exc:
                result[name] = {"connected": False, "error": str(exc)}
        return result

    @command
    def shutdown(self) -> bool:
        if self._shutter is not None:
            self._shutter.close()
            self._shutter = None
        if self._lac is not None:
            self._lac.disconnect()
            self._lac = None
        if self._led_handle is not None:
            import LED_system
            LED_system.TLDC_close(self._led_handle)
            self._led_handle = None
        try:
            import spectrometer
            spectrometer.spectrometer_close()
        except Exception:
            pass
        try:
            self.dispose_thorlabs_camera_sdk()
        except Exception:
            pass
        return True




