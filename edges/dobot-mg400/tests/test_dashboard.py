from unittest.mock import Mock

import pytest

from dobot_core import DobotCommandError, DobotDashboard, DobotError


@pytest.mark.parametrize("failure", [TimeoutError("timed out"), ConnectionResetError(), b"", b"0,{},ClearError();"])
def test_uncertain_outcome_discards_socket_and_never_replays(monkeypatch, failure):
    first, second = Mock(), Mock()
    first.recv.side_effect = [b"0,{", failure] if isinstance(failure, OSError) else [failure]
    second.recv.side_effect = [b"0,{4}", b",RobotMode();"]
    connect = Mock(side_effect=[first, second])
    monkeypatch.setattr("dobot_core.robot.socket.create_connection", connect)
    dashboard = DobotDashboard("192.0.2.1", timeout=10)
    with pytest.raises(DobotError, match="outcome unknown"):
        dashboard.EnableRobot()
    first.close.assert_called_once()
    first.settimeout.assert_any_call(30)
    assert not dashboard.connected
    with pytest.raises(DobotError, match="disconnected"):
        dashboard.EnableRobot()
    first.sendall.assert_called_once_with(b"EnableRobot()")
    assert connect.call_count == 1
    assert dashboard.RobotMode() == "0,{4},RobotMode()"
    second.sendall.assert_called_once_with(b"RobotMode()")
    dashboard.close()
    with pytest.raises(DobotError, match="disconnected"):
        dashboard.RobotMode()


def test_rejection_preserved_and_alarm_query_uses_same_socket(monkeypatch):
    sock = Mock()
    sock.recv.side_effect = [b"-1,{},EnableRobot();", b"0,{[[42],[]]},GetErrorID();"]
    monkeypatch.setattr("dobot_core.robot.socket.create_connection", Mock(return_value=sock))
    dashboard = DobotDashboard("192.0.2.1", timeout=10)
    with pytest.raises(DobotCommandError, match="error -1"):
        dashboard.EnableRobot()
    assert sock.settimeout.call_args.args == (10,)
    assert dashboard.GetErrorID() == "0,{[[42],[]]},GetErrorID()"
    assert sock.sendall.call_count == 2


def test_multiline_alarm_reply_followed_by_mode(monkeypatch):
    sock = Mock()
    reply = "0,{[\n\t[],\n\t[],\n\t[],\n\t[],\n\t[],\n\t[]\n]\n},GetErrorID()"
    sock.recv.side_effect = [reply[:10].encode(), (reply[10:] + ";").encode(), b"0,{4},RobotMode();"]
    monkeypatch.setattr("dobot_core.robot.socket.create_connection", Mock(return_value=sock))
    dashboard = DobotDashboard("192.0.2.1")
    assert dashboard.GetErrorID() == reply
    assert dashboard.RobotMode() == "0,{4},RobotMode()"
