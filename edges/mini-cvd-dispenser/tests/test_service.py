import pytest

from dispenser_core.exceptions import DispenserTimeoutError
from dispenser_core.models import Command, DispenserConfig
from dispenser_core.service import DispenserService


def test_multiple_cycles_wait_for_individual_completion(monkeypatch):
    service = DispenserService(DispenserConfig(port="test"))
    sent = []
    completed = []
    awaiting_completion = False

    class Transport:
        is_connected = True

        def send(self, command, count):
            nonlocal awaiting_completion
            assert not awaiting_completion, "next cycle started before completion"
            awaiting_completion = True
            sent.append((int(command), count))
            return int(command), count

        def read_frame(self, *, timeout):
            nonlocal awaiting_completion
            assert awaiting_completion
            assert len(completed) == len(sent) - 1
            awaiting_completion = False
            return 0xF9, 0

    monkeypatch.setattr(service, "_transport", Transport())
    monkeypatch.setattr("dispenser_core.service.time.sleep", lambda _: None)
    service.dose(2, completed.append)

    assert sent == [(int(Command.DOSE), 1), (int(Command.DOSE), 1)]
    assert completed == [1, 2]
    assert not awaiting_completion


@pytest.mark.parametrize("failed_cycle", [1, 2])
def test_missing_completion_never_retries_or_starts_next_cycle(monkeypatch, failed_cycle):
    service = DispenserService(DispenserConfig(port="test"))
    sent = []
    completed = []

    class Transport:
        is_connected = True

        def send(self, command, count):
            sent.append(count)
            return int(command), count

        def read_frame(self, *, timeout):
            if len(sent) == failed_cycle:
                raise DispenserTimeoutError("completion missing")
            return 0xF9, 0

    monkeypatch.setattr(service, "_transport", Transport())
    monkeypatch.setattr("dispenser_core.service.time.sleep", lambda _: None)
    with pytest.raises(DispenserTimeoutError, match="completion missing"):
        service.dose(3, completed.append)
    assert sent == [1] * failed_cycle
    assert completed == list(range(1, failed_cycle))


def test_single_cycle_accepts_direct_completion_without_echo(monkeypatch):
    service = DispenserService(DispenserConfig(port="test"))
    completed = []

    class Transport:
        is_connected = True

        def send(self, command, count):
            assert (int(command), count) == (int(Command.DOSE), 1)
            return 0xF9, 0

        def read_frame(self, **kwargs):
            raise AssertionError("direct completion must not wait for another frame")

    monkeypatch.setattr(service, "_transport", Transport())
    service.dose(1, completed.append)
    assert completed == [1]
