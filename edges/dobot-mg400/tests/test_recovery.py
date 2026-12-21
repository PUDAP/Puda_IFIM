import socket
from unittest.mock import Mock, call

import numpy as np
import pytest

from dobot_core import DobotDashboard, DobotError, DobotFeed, DobotMove, MyType


def sockets(monkeypatch, *connections):
    connect = Mock(side_effect=connections)
    monkeypatch.setattr("dobot_core.robot.socket.create_connection", connect)
    return connect


@pytest.mark.parametrize("base, completion", [(10, 30), (45, 45)])
def test_only_pending_motion_gets_extended_sync(monkeypatch, base, completion):
    sock = Mock()
    sock.recv.side_effect = [b"0,{},Sync();", b"0,{},MovL();", b"0,{},Sync();", b"0,{},Sync();"]
    sockets(monkeypatch, sock)
    move = DobotMove("192.0.2.1", timeout=base)
    for action, expected in [(move.preflight_sync, base), (lambda: move.MovL(1, 2, 3, 4), base),
                             (move.Sync, completion), (move.Sync, base)]:
        sock.settimeout.reset_mock()
        action()
        calls = sock.settimeout.call_args_list
        assert calls[0] == call(expected)
        assert expected - 1 < calls[1].args[0] <= expected
        assert calls[-1] == call(base)


def test_idle_disconnect_is_detected_and_repaired_without_actuation():
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(2)
        channel = DobotMove(*server.getsockname(), timeout=2)
        first, _ = server.accept()
        first.close()
        import select
        assert select.select([channel._socket], [], [], 2)[0]
        assert not channel.connected
        channel.recover_idle()
        with server.accept()[0] as second:
            assert channel.connected
            assert channel.reconnects == 1
            assert not select.select([second], [], [], 0.05)[0]
        channel.close()
        channel.recover_idle()
        assert not channel.connected


@pytest.mark.parametrize("where", ["sendall", "recv"])
def test_initial_sync_survives_reset_once(monkeypatch, where):
    first, second = Mock(), Mock()
    getattr(first, where).side_effect = ConnectionResetError(10054, "reset")
    second.recv.side_effect = [b"0,{},Syn", b"c();", b"0,{},MovL(1,2,3,4);", b"0,{},Sync();"]
    connect = sockets(monkeypatch, first, second)
    move = DobotMove("192.0.2.1")
    assert move.preflight_sync() == "0,{},Sync()"
    move.MovL(1, 2, 3, 4)
    move.Sync()
    assert connect.call_count == 2
    first.sendall.assert_called_once_with(b"Sync()")
    assert second.sendall.call_args_list == [
        call(b"Sync()"), call(b"MovL(1.000000,2.000000,3.000000,4.000000)"), call(b"Sync()")]
    first.close.assert_called_once()


@pytest.mark.parametrize("reply", [b"", ConnectionResetError(), TimeoutError(), b"0,{},MovJ();"])
@pytest.mark.parametrize("command", ["move", "post_sync", "vacuum"])
def test_uncertain_command_never_repeated(monkeypatch, reply, command):
    sock = Mock()
    sock.recv.side_effect = [reply]
    connect = sockets(monkeypatch, sock)
    channel = (DobotDashboard if command == "vacuum" else DobotMove)("192.0.2.1")
    with pytest.raises(DobotError, match="outcome unknown"):
        if command == "move":
            channel.MovL(1, 2, 3, 4)
        elif command == "post_sync":
            channel.Sync()
        else:
            channel.DO(1, 1)
    assert channel.uncertain
    channel.recover_idle()
    assert not channel.connected
    assert sock.sendall.call_count == connect.call_count == 1


def test_read_recovers_before_single_output(monkeypatch):
    first, second = Mock(), Mock()
    first.recv.return_value = b""
    second.recv.side_effect = [b"0,{5},RobotMode();", b"0,{},DO(1,1);"]
    sockets(monkeypatch, first, second)
    dashboard = DobotDashboard("192.0.2.1")
    dashboard.RobotMode()
    dashboard.DO(1, 1)
    first.sendall.assert_called_once_with(b"RobotMode()")
    assert second.sendall.call_args_list == [call(b"RobotMode()"), call(b"DO(1,1)")]


def test_persistent_resets_are_bounded(monkeypatch):
    first, second = Mock(), Mock()
    first.recv.side_effect = second.recv.side_effect = ConnectionResetError()
    connect = sockets(monkeypatch, first, second)
    move = DobotMove("192.0.2.1")
    with pytest.raises(DobotError):
        move.preflight_sync()
    assert not move.connected
    assert connect.call_count == 2


def test_feed_does_not_reuse_last_frame_on_eof(monkeypatch):
    first, second = Mock(), Mock()
    frame = np.zeros(1, dtype=MyType)
    frame["test_value"] = DobotFeed.FEED_MAGIC
    first.recv.side_effect = [frame.tobytes(), b""]
    frame["robot_mode"] = 5
    second.recv.side_effect = [frame.tobytes(), BlockingIOError()]
    sockets(monkeypatch, first, second)
    feed = DobotFeed("192.0.2.1")
    with pytest.raises(DobotError):
        feed.read_latest()
    assert not feed.connected
    assert feed.read_latest()["robot_mode"][0] == 5
    assert feed.reconnects == 1
    feed.close()
    with pytest.raises(DobotError, match="closed"):
        feed.read_latest()


def test_async_move_completion_cannot_reconnect_and_claim_success(monkeypatch):
    first, second = Mock(), Mock()
    first.recv.side_effect = [b"0,{},MovL(1,2,3,4);", ConnectionResetError(10054, "reset")]
    second.recv.return_value = b"0,{},Sync();"
    connect = sockets(monkeypatch, first, second)
    move = DobotMove("192.0.2.1")
    move.MovL(1, 2, 3, 4)
    with pytest.raises(DobotError, match="outcome unknown"):
        move.preflight_sync()
    move.recover_idle()
    with pytest.raises(DobotError, match="outcome unknown"):
        move.preflight_sync()
    assert connect.call_count == 1
    move.acknowledge_idle()
    move.preflight_sync()
    second.sendall.assert_called_once_with(b"Sync()")


def test_real_peer_reset_before_sync_recovers_on_loopback():
    """Exercise the Windows and Linux TCP stacks without contacting hardware."""
    import select
    import struct
    import sys
    from concurrent.futures import ThreadPoolExecutor

    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(3)
        channel = DobotMove(*server.getsockname(), timeout=2)
        first, _ = server.accept()
        linger = struct.pack("HH" if sys.platform == "win32" else "ii", 1, 0)
        first.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        first.close()
        ready, _, errors = select.select([channel._socket], [], [channel._socket], 2)
        assert ready or errors

        def serve():
            with server.accept()[0] as client:
                client.settimeout(2)
                with client.makefile("rb") as stream:
                    assert stream.read(6) == b"Sync()"
                    client.sendall(b"0,{},Sync();")
                    assert stream.read(1) == b""

        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(serve)
            try:
                assert channel.preflight_sync() == "0,{},Sync()"
                assert channel.reconnects == 1
            finally:
                channel.close()
            task.result(timeout=4)


def test_transfer_replaces_stale_motion_socket_before_first_waypoint(monkeypatch):
    """Reproduce the failed CVD/A1 step using only simulated controller replies."""
    from pathlib import Path
    from threading import RLock

    from driver import DobotMg400Driver

    first, replacement = Mock(), Mock()
    first.sendall.side_effect = ConnectionResetError(10054, "reset")
    replacement.recv.side_effect = [b"0,{},Sync();"] + [
        b"0,{},MovL();", b"0,{},Sync();"
    ] * 3
    sockets(monkeypatch, first, replacement)
    bot = Mock()
    bot.exclusive.return_value = RLock()
    bot.move = DobotMove("192.0.2.1")
    bot.dashboard.uncertain = False
    bot.dashboard.RobotMode.return_value = "0,{5},RobotMode()"
    bot.dashboard.GetPose.return_value = (270, -6, 112, 0)
    frame = np.zeros(1, dtype=MyType)
    frame["robot_mode"], frame["EnableStatus"], frame["speed_scaling"] = 5, 1, 10
    bot.feed.read_latest.return_value = frame
    positions = Path(__file__).parents[1] / "config" / "positions.csv"
    driver = DobotMg400Driver("", str(positions), bot=bot)
    driver.initialize_robot(10)
    assert driver.go_to_configured_position("CVD", "A1") == "0,{},Sync()"
    first.sendall.assert_called_once_with(b"Sync()")
    sent = [item.args[0].split(b"(")[0] for item in replacement.sendall.call_args_list]
    assert sent == [b"Sync", b"MovL", b"Sync", b"MovL", b"Sync", b"MovL", b"Sync"]
    bot.dashboard.EnableRobot.assert_not_called()
    bot.dashboard.DO.assert_not_called()
