from driver import PhotoluminescenceDriver


def test_driver_starts_without_importing_vendor_sdks():
    driver = PhotoluminescenceDriver({})
    state = driver.snapshot()
    assert state["led_initialized"] is False
    assert state["shutter_connected"] is False
    assert state["lac_connected"] is False
