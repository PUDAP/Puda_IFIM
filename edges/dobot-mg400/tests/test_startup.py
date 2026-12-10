import asyncio
from pathlib import Path
from threading import RLock
from unittest.mock import AsyncMock, Mock, call

import pytest

import driver as edge_driver
import main as edge_main


@pytest.fixture
def startup(monkeypatch):
    config = edge_main.Config(
        _env_file=None,
        machine_id="dobot-test",
        nats_servers="nats://example.test:4222",
        dobot_robot_ip="192.0.2.1",
        dobot_timeout=10,
        positions_file=str(Path(__file__).parents[1] / "config" / "positions.csv"),
        puda_nats_ca="",
        puda_e2e_key_file="",
    )
    robot = Mock()
    robot.exclusive.return_value = RLock()
    robot.dashboard.GetPose.return_value = (250, 10, 25, 0)
    runner = Mock(connect=AsyncMock(), run=AsyncMock())
    monkeypatch.setattr(edge_main, "Config", lambda: config)
    monkeypatch.setattr(edge_main, "EdgeNatsClient", Mock())
    monkeypatch.setattr(edge_main, "EdgeRunner", Mock(return_value=runner))
    monkeypatch.setattr(edge_driver, "Dobot", Mock(return_value=robot))
    monkeypatch.setattr(edge_driver, "time", Mock())
    return config, robot, runner


def test_edge_initializes_and_homes_before_connecting(startup):
    _, robot, runner = startup
    sequence = Mock()
    sequence.attach_mock(robot.dashboard, "dashboard")
    sequence.attach_mock(robot.move, "move")
    sequence.attach_mock(runner.connect, "connect")
    sequence.attach_mock(runner.run, "run")

    asyncio.run(edge_main.run())

    assert sequence.mock_calls == [
        call.dashboard.ClearError(),
        call.dashboard.EnableRobot(),
        call.dashboard.User(0),
        call.dashboard.Tool(0),
        call.dashboard.SpeedFactor(10),
        call.move.Sync(),
        call.dashboard.GetPose(),
        call.move.MovL(250, 10, 40, 0),
        call.move.Sync(),
        call.move.MovL(270, -6, 40, 0),
        call.move.Sync(),
        call.move.MovL(270, -6, 112, 0),
        call.move.Sync(),
        call.connect(),
        call.run(),
    ]


def test_edge_can_start_without_automatic_motion(startup):
    config, robot, runner = startup
    config.dobot_home_on_startup = False

    asyncio.run(edge_main.run())

    assert not robot.dashboard.mock_calls
    assert not robot.move.mock_calls
    runner.connect.assert_awaited_once()


@pytest.mark.parametrize("failed_command", ["EnableRobot", "Sync"])
def test_startup_failure_closes_robot_without_connecting(startup, failed_command):
    _, robot, runner = startup
    interface = robot.dashboard if failed_command == "EnableRobot" else robot.move
    getattr(interface, failed_command).side_effect = RuntimeError(failed_command)

    with pytest.raises(RuntimeError, match=failed_command):
        asyncio.run(edge_main.run())

    robot.move.MovL.assert_not_called()
    robot.close.assert_called_once()
    runner.connect.assert_not_awaited()
