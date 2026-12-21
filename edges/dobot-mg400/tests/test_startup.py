import asyncio
from pathlib import Path
from threading import RLock
from unittest.mock import AsyncMock, Mock, call

import numpy as np
import pytest
from dobot_core import MyType
from puda.command import resolve_command_names

import driver as edge_driver
import main as edge_main


def packet(mode, enabled, error=0):
    frame = np.zeros(1, dtype=MyType)
    frame["speed_scaling"] = 10
    frame["robot_mode"] = mode
    frame["EnableStatus"] = enabled
    frame["ErrorStatus"] = error
    return frame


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
    robot.dashboard.uncertain = robot.move.uncertain = False
    robot.exclusive.return_value = RLock()
    robot.dashboard.GetPose.return_value = (250, 10, 25, 0)
    robot.dashboard.RobotMode.side_effect = ["0,{4},RobotMode()"] + ["0,{5},RobotMode()"] * 3
    robot.feed.read_latest.side_effect = [packet(4, 0)] + [packet(5, 1)] * 3
    runner = Mock(connect=AsyncMock(), run=AsyncMock())
    monkeypatch.setattr(edge_main, "Config", lambda: config)
    monkeypatch.setattr(edge_main, "EdgeNatsClient", Mock())
    monkeypatch.setattr(edge_main, "EdgeRunner", Mock(return_value=runner))
    monkeypatch.setattr(edge_driver, "Dobot", Mock(return_value=robot))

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
        call.dashboard.RobotMode(),
        call.dashboard.EnableRobot(),
        call.dashboard.RobotMode(),
        call.dashboard.User(0),
        call.dashboard.Tool(0),
        call.dashboard.SpeedFactor(10),
        call.dashboard.RobotMode(),
        call.move.acknowledge_idle(),
        call.move.preflight_sync(),
        call.dashboard.RobotMode(),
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


@pytest.mark.parametrize("failed_command", ["EnableRobot", "preflight_sync"])
def test_startup_failure_closes_robot_without_connecting(startup, failed_command):
    _, robot, runner = startup
    interface = robot.dashboard if failed_command == "EnableRobot" else robot.move
    getattr(interface, failed_command).side_effect = RuntimeError(failed_command)

    with pytest.raises(RuntimeError, match=failed_command):
        asyncio.run(edge_main.run())

    robot.move.MovL.assert_not_called()
    robot.close.assert_called_once()
    runner.connect.assert_not_awaited()


def test_already_enabled_skips_enable_and_clear(startup):
    config, robot, _ = startup
    robot.dashboard.RobotMode.side_effect = ["0,{5},RobotMode()"] * 2
    robot.feed.read_latest.side_effect = [packet(5, 1)] * 2
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    assert "already enabled" in driver.initialize_robot()["enable"]
    robot.dashboard.EnableRobot.assert_not_called()
    robot.dashboard.ClearError.assert_not_called()
    robot.dashboard.SpeedFactor.assert_called_once_with(10)
    assert driver.snapshot()["initialized"]


@pytest.mark.parametrize("mode,enabled,error", [(4, 1, 0), (5, 0, 0), (9, 1, 1), (7, 1, 0), (5, 1, 1)])
def test_unverified_state_blocks_startup(startup, monkeypatch, mode, enabled, error):
    _, robot, _ = startup
    monkeypatch.setattr(edge_driver, "time", Mock(monotonic=Mock(side_effect=[0, 6])))
    robot.dashboard.RobotMode.side_effect = [f"0,{{{mode}}},RobotMode()"]
    robot.feed.read_latest.side_effect = [packet(mode, enabled, error)]
    robot.dashboard.GetErrorID.return_value = "0,{[[42]]},GetErrorID()"
    with pytest.raises(RuntimeError, match="42" if error else "MG400"):
        asyncio.run(edge_main.run())
    robot.dashboard.ClearError.assert_not_called()
    robot.dashboard.EnableRobot.assert_not_called()
    robot.dashboard.User.assert_not_called()
    robot.move.MovL.assert_not_called()


def test_enable_waits_for_confirmation_without_repeating(startup, monkeypatch):
    config, robot, _ = startup
    monkeypatch.setattr(edge_driver, "time", Mock(monotonic=Mock(return_value=0)))
    robot.dashboard.RobotMode.side_effect = ["0,{4},RobotMode()"] * 2 + ["0,{5},RobotMode()"]
    robot.feed.read_latest.side_effect = [packet(4, 0), packet(4, 0), packet(5, 1)]
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    driver.enable_robot()
    robot.dashboard.EnableRobot.assert_called_once()
    assert not driver.snapshot()["initialized"]


def test_ack_without_enabled_feedback_blocks_configuration(startup, monkeypatch):
    config, robot, _ = startup
    monkeypatch.setattr(edge_driver, "time", Mock(monotonic=Mock(side_effect=[0, 0, 6])))
    robot.dashboard.RobotMode.side_effect = ["0,{4},RobotMode()"] * 2
    robot.feed.read_latest.side_effect = [packet(4, 0)] * 2
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    driver._initialized = True
    with pytest.raises(RuntimeError, match="unverified"):
        driver.initialize_robot()
    assert not driver.snapshot()["initialized"]
    robot.dashboard.EnableRobot.assert_called_once()
    robot.dashboard.User.assert_not_called()


def test_rejected_enable_includes_alarm_ids_without_retry(startup):
    config, robot, _ = startup
    robot.dashboard.EnableRobot.side_effect = edge_driver.DobotCommandError(-1, "-1,{},EnableRobot()")
    robot.dashboard.GetErrorID.return_value = "0,{[[],[123]]},GetErrorID()"
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    with pytest.raises(RuntimeError, match="error -1.*123"):
        driver.initialize_robot()
    robot.dashboard.EnableRobot.assert_called_once()
    robot.dashboard.ClearError.assert_not_called()
    robot.dashboard.SpeedFactor.assert_not_called()
    assert not driver.snapshot()["initialized"]


@pytest.mark.parametrize("field,value", [("speed_scaling", 50), ("userCoordinate", 1),
                                        ("toolCoordinate", 2), ("ErrorStatus", 1),
                                        ("EnableStatus", 0), ("robot_mode", 7)])
def test_changed_state_blocks_first_move(startup, field, value):
    config, robot, _ = startup
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    driver.initialize_robot()
    changed = packet(5, 1)
    changed[field] = value
    robot.feed.read_latest.side_effect = [changed]
    with pytest.raises(RuntimeError, match="Motion blocked"):
        driver.home()
    robot.move.MovL.assert_not_called()
    assert not driver.snapshot()["initialized"]


def test_failed_post_move_sync_stops_sequence(startup):
    config, robot, _ = startup
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    driver.initialize_robot()
    robot.move.Sync.side_effect = ConnectionResetError()
    with pytest.raises(ConnectionResetError):
        driver.home()
    robot.move.MovL.assert_called_once()
    with pytest.raises(RuntimeError, match="not initialized"):
        driver.home()
    robot.move.MovL.assert_called_once()


@pytest.fixture
def initialized_arm(startup):
    config, robot, _ = startup
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    driver.initialize_robot()
    robot.dashboard.RobotMode.side_effect = None
    robot.dashboard.RobotMode.return_value = "0,{5},RobotMode()"
    robot.reset_mock()
    return driver, robot


@pytest.mark.parametrize(("command", "level", "kwargs", "clearance"), [
    ("pick_up", 1, {}, 40),
    ("place", 0, {"z_safe": 60}, 60),
])
def test_tool_output_after_arrival(initialized_arm, command, level, kwargs, clearance):
    driver, robot = initialized_arm
    robot.dashboard.ToolDOExecute.return_value = "output acknowledged"
    assert command in resolve_command_names(driver)
    assert getattr(driver, command)("Wafer", "A1", **kwargs) == "output acknowledged"
    assert robot.mock_calls[-8:] == [
        call.move.MovL(250, 10, clearance, 0), call.move.Sync(),
        call.move.MovL(317.68, -16.5, clearance, 0), call.move.Sync(),
        call.move.MovL(317.68, -16.5, -157.5, 0), call.move.Sync(),
        call.dashboard.RobotMode(), call.dashboard.ToolDOExecute(1, level),
    ]
    robot.dashboard.ToolDOExecute.assert_called_once_with(1, level)
    robot.dashboard.DOExecute.assert_not_called()


@pytest.mark.parametrize("command", ["pick_up", "place"])
def test_arrival_failure_leaves_tool_untouched(initialized_arm, command):
    driver, robot = initialized_arm
    robot.move.Sync.side_effect = ["ok", "ok", TimeoutError("arrival unconfirmed")]
    with pytest.raises(TimeoutError, match="arrival unconfirmed"):
        getattr(driver, command)("Wafer", "A1")
    robot.dashboard.ToolDOExecute.assert_not_called()
    assert not driver.snapshot()["initialized"]


def test_tool_output_failure_is_propagated_without_replay(initialized_arm):
    driver, robot = initialized_arm
    robot.dashboard.ToolDOExecute.side_effect = TimeoutError("output unconfirmed")
    with pytest.raises(TimeoutError, match="output unconfirmed"):
        driver.place("Wafer", "A1")
    robot.dashboard.ToolDOExecute.assert_called_once_with(1, 0)
    assert not driver.snapshot()["initialized"]


def test_loss_of_motion_socket_visible_even_with_dashboard(startup):
    config, robot, _ = startup
    driver = edge_driver.DobotMg400Driver("", config.positions_file, bot=robot)
    robot.move.connected = False
    state = driver.snapshot()
    assert state["connections"] == {"dashboard": True, "move": False, "feed": True}
    assert not state["connected"]
    driver.feedback_stream()
    robot.move.recover_idle.assert_called_once()
    robot.move.MovL.assert_not_called()
