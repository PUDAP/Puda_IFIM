from driver import MiniCvdDispenserDriver


class Session:
    def __enter__(self): return self
    def __exit__(self, *_): return False


class FakeService:
    is_connected = False
    def session(self): return Session()
    def set_pause_time(self, value): self.pause = int(value)
    def set_vibration_level(self, value): self.level = int(value)
    def set_vibration_time(self, value): self.time = int(value)
    def disconnect(self): self.is_connected = False


def test_configuration_values_are_mapped_to_wire_enums():
    service = FakeService()
    driver = MiniCvdDispenserDriver("test", service=service)
    assert driver.set_pause_time(3)
    assert driver.set_vibration_level(4)
    assert driver.set_vibration_time(2)
    assert (service.pause, service.level, service.time) == (0x33, 0x75, 0x82)
