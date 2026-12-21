from driver import PhotoluminescenceDriver


def test_driver_starts_without_importing_vendor_sdks():
    driver = PhotoluminescenceDriver({})
    state = driver.snapshot()
    assert state["led_initialized"] is False
    assert state["shutter_connected"] is False
    assert state["lac_connected"] is False


def test_led_status_excludes_mode_and_output_bits(monkeypatch):
    import LED_system as led

    driver = PhotoluminescenceDriver({})
    monkeypatch.setattr(driver, "_led", lambda: 1)
    monkeypatch.setattr(led, "TLDC_getDevStatus", lambda handle: 0x1D00)
    monkeypatch.setattr(led, "TLDC_getLedCurrentSetpoint", lambda handle, attr: 0.01)
    assert driver.led_status() == {
        "device_status": 0x1D00, "output_enabled": False,
        "error_code": 0, "error_message": "", "current_setpoint": 0.01,
    }


def test_led_status_preserves_multiple_faults(monkeypatch):
    import LED_system as led

    monkeypatch.setattr(led, "TLDC_getDevStatus", lambda handle: 0x1C05)
    health = led.read_led_health(1)
    assert health["output_enabled"] is True
    assert health["error_code"] == 5
    assert health["error_message"] == "Power input fault, Device temperature fault"


def test_led_read_failure_cannot_report_healthy(monkeypatch):
    from types import SimpleNamespace
    import pytest
    import LED_system as led

    monkeypatch.setattr(led, "_driver_configured", True)
    monkeypatch.setattr(led, "_dll", SimpleNamespace(TLDC_getDevStatus=lambda handle, ptr: -42))
    with pytest.raises(RuntimeError, match="VISA status -42"):
        led.read_led_health(1)
