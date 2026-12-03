import asyncio
from pathlib import Path
from unittest.mock import Mock

import pytest

import main
from driver import MiniCvdForceSensorDriver
from force_sensor_core.telemetry import ForceSnapshot


ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def test_command_and_streams_route_to_the_selected_sensor():
    left = Mock(is_connected=True)
    right = Mock(is_connected=False)
    left.read_snapshot.return_value = ForceSnapshot(309.0, True, 1, 2)
    right.read_snapshot.return_value = ForceSnapshot(-7.0, False, 0, 4)
    driver = MiniCvdForceSensorDriver(left, right)

    assert driver.snapshot() == {"left_connected": True, "right_connected": False}
    assert driver.read_force("LEFT") == driver.force_left_stream() == {
        "side": "LEFT", "force": 0.309, "unit": "N", "stable": True, "alarm_status": 1, "error_flags": 2,
    }
    assert driver.read_force("RIGHT") == driver.force_right_stream() == {
        "side": "RIGHT", "force": -0.007, "unit": "N", "stable": False, "alarm_status": 0, "error_flags": 4,
    }
    with pytest.raises(ValueError, match="LEFT or RIGHT"):
        driver.read_force("OTHER")


@pytest.mark.parametrize("right_fails", [False, True])
def test_startup_owns_both_ports_and_releases_them(monkeypatch, right_fails):
    settings = main.Config(_env_file=ENV_EXAMPLE)
    left, right = Mock(), Mock()
    if right_fails:
        right.connect.side_effect = OSError("right port unavailable")
    factory = Mock(side_effect=[left, right])
    client_factory = Mock()
    runner_factory = Mock()
    runner = runner_factory.return_value

    async def connect():
        left.connect.assert_called_once()
        right.connect.assert_called_once()

    async def run():
        left.disconnect.assert_not_called()
        right.disconnect.assert_not_called()

    runner.connect = Mock(side_effect=connect)
    runner.run = Mock(side_effect=run)
    monkeypatch.setattr(main, "Config", lambda: settings)
    monkeypatch.setattr(main, "ForceSensorService", factory)
    monkeypatch.setattr(main, "EdgeNatsClient", client_factory)
    monkeypatch.setattr(main, "EdgeRunner", runner_factory)

    if right_fails:
        with pytest.raises(OSError, match="right port unavailable"):
            asyncio.run(main.run())
        runner.connect.assert_not_called()
    else:
        asyncio.run(main.run())
        runner.connect.assert_called_once()
        runner.run.assert_called_once()

    assert [call.args[0].port for call in factory.call_args_list] == ["COM7", "COM3"]
    assert client_factory.call_args.kwargs["machine_id"] == "mini_cvd_force_sensor"
    left.disconnect.assert_called_once()
    right.disconnect.assert_called_once()
