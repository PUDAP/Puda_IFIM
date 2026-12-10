import pytest

from driver import MiniCvdDispenserDriver
from dispenser_core.models import DispenserConfig
from dispenser_core.service import DispenserService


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


def test_dose_counts_completion_feedback_only():
    class PartialService(FakeService):
        def dose(self, cycles, on_cycle_complete):
            on_cycle_complete(1)

    driver = MiniCvdDispenserDriver("test", service=PartialService())
    with pytest.raises(RuntimeError, match="requested 2 cycles.*confirmed 1"):
        driver.dose(2)
    assert driver.dose_progress_stream() == {
        "state": "unverified",
        "requested_cycles": 2,
        "completed_cycles": 1,
    }
    assert driver.dose(1)["state"] == "completed"


def test_dose_reports_two_individually_confirmed_cycles(monkeypatch):
    service = DispenserService(DispenserConfig(port="test"))
    driver = MiniCvdDispenserDriver("test", service=service)
    sent = []

    class Transport:
        is_connected = True

        def send(self, command, count):
            sent.append(count)
            return int(command), count

        def read_frame(self, *, timeout):
            return 0xF9, 0

    monkeypatch.setattr(service, "_transport", Transport())
    monkeypatch.setattr("dispenser_core.service.time.sleep", lambda _: None)
    assert driver.dose(2) == {
        "state": "completed",
        "requested_cycles": 2,
        "completed_cycles": 2,
        "progress": [1, 2],
    }
    assert sent == [1, 1]


@pytest.mark.parametrize("cycles", [0, 100])
def test_invalid_dose_never_enters_hardware_session(cycles):
    class NoHardware(FakeService):
        def session(self):
            raise AssertionError("invalid request reached hardware")

    driver = MiniCvdDispenserDriver("test", service=NoHardware())
    with pytest.raises(ValueError, match="between 1 and 99"):
        driver.dose(cycles)
