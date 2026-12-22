"""Exercise the actual GRBL transport using in-memory serial bytes only."""
from collections import deque

import pytest
from serial import SerialException

from grbl_transport import MiniCvdGantry


class MemoryPort:
    is_open = True
    write_timeout = 0.0001  # in-memory writes complete synchronously

    def __init__(self, chunks=(), write_error=None):
        self.replies = deque(chunks)
        self.chunks = deque()
        self.write_error = write_error
        self.writes = []
        self.input_purges = 0
        self.output_purges = 0

    @property
    def in_waiting(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, count):
        chunk = self.chunks.popleft()
        assert len(chunk) == count
        return chunk

    def write(self, data):
        if self.write_error:
            raise self.write_error
        self.writes.append(data)
        if data != b"!":
            self.chunks.extend(self.replies)
            self.replies.clear()
        return len(data)

    def reset_input_buffer(self):
        self.input_purges += 1

    def reset_output_buffer(self):
        self.output_purges += 1

    def flush(self):
        pass


def transport(port):
    gantry = MiniCvdGantry()
    gantry._serial = port
    return gantry


def test_split_reset_after_status_cannot_escape_into_next_transaction():
    port = MemoryPort([b"<Idle|MPos:0,0,0>\r\nGr", b"bl 1.1h reset\r\nok\r\n"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="restarted"):
        gantry.execute("?", timeout=0.05)
    with pytest.raises(SerialException, match="reconnect"):
        gantry.execute("G0 X10", timeout=0.01)
    assert port.writes == [b"?"]


@pytest.mark.parametrize("command", ["?", "G90"])
def test_trailing_alarm_status_overrides_success(command):
    reply = b"<Idle|MPos:0,0,0>" if command == "?" else b"ok\r\n"
    port = MemoryPort([reply + b"<Alarm|MPos:0,0,0>"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="Alarm"):
        gantry.execute(command, timeout=0.05)
    with pytest.raises(SerialException, match="reconnect"):
        gantry.execute("G0 X10", timeout=0.01)
    assert len(port.writes) == 1


@pytest.mark.parametrize("command", ["?", "G90"])
def test_global_alarm_latches_recovery_despite_idle_and_delayed_ok(command):
    port = MemoryPort([b"ALARM:1\r\n<Idle|MPos:0,0,0>"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="Alarm"):
        gantry.execute(command, timeout=0.01)
    assert gantry.recovery_reason
    port.chunks.append(b"ok\r\n")
    for next_command in ("?", "G0 X10"):
        with pytest.raises(SerialException, match="reconnect"):
            gantry.execute(next_command, timeout=0.01)
    assert len(port.writes) == 1


def test_status_timeout_cannot_accept_delayed_idle_on_retry():
    port = MemoryPort()
    gantry = transport(port)
    with pytest.raises(SerialException, match="timeout"):
        gantry.execute("?", timeout=0.001)
    port.chunks.append(b"<Idle|MPos:0,0,0>")
    for command in ("?", "G0 X10"):
        with pytest.raises(SerialException, match="reconnect"):
            gantry.execute(command, timeout=0.01)
    assert port.writes == [b"?"]
    assert gantry.recovery_reason


@pytest.mark.parametrize("late_report", [b"", b"<Idle|MPos:99,0,0|FS:0,0>"])
def test_idle_telemetry_resynchronizes_only_after_tagged_parser_reply(late_report):
    from serial import SerialTimeoutException
    from driver import MiniCvdQubotDriver
    import threading

    idle = b"<Idle|MPos:1,2,3|FS:0,0>"

    class Port(MemoryPort):
        def write(self, data):
            if self.writes == [b"?"] and data == b"?":
                self.writes.append(data)
                raise SerialTimeoutException("Write timeout")
            if data == b"$G\r":
                if late_report:
                    self.replies.append(late_report)
                self.replies.extend([b"[GC:G0 G54 G17 G21 G90]\r\n", b"ok\r\n"])
            elif data == b"?":
                self.replies.append(idle)
            return super().write(data)

    port = Port()
    driver = MiniCvdQubotDriver.__new__(MiniCvdQubotDriver)
    driver._gantry = transport(port)
    driver._lock = threading.RLock()
    driver._homed = True
    driver._stream_pair = None
    driver._last_status = {}
    for _ in range(3):
        assert driver.status_stream()["MPos"] == [1, 2, 3]
    assert port.writes == [b"?", b"?", b"$G\r", b"?", b"?"]
    assert driver._homed and not driver._gantry.recovery_reason


@pytest.mark.parametrize(("marker", "report"), [
    (b"", b""), (b"ok\r\n", b""), (b"[GC:G0]\r\n", b""),
    (b"ALARM:1\r\n[GC:G0]\r\nok\r\n", b""),
    (b"Grbl 1.1h reset\r\n", b""),
    (b"[GC:G0]\r\nok\r\n", b""),
    (b"[GC:G0]\r\nok\r\n", b"<Idle|MPos:9,0,0|FS:0,0>"),
    (b"[GC:G0]\r\nok\r\n", b"<Run|MPos:0,0,0|FS:0,0>"),
    (b"[GC:G0]\r\nok\r\n", b"<Idle|MPos:0,0,0|FS:0,0|Pn:X>"),
])
def test_failed_idle_poll_recovery_blocks_later_commands(marker, report):
    from serial import SerialTimeoutException

    class Port(MemoryPort):
        def write(self, data):
            if not self.writes:
                self.writes.append(data)
                raise SerialTimeoutException("Write timeout")
            reply = marker if data == b"$G\r" else report
            if reply:
                self.replies.append(reply)
            return super().write(data)

    port = Port()
    gantry = transport(port)
    with pytest.raises(SerialException):
        gantry.poll_idle_status([0, 0, 0], timeout=0.1)
    assert port.writes == ([b"?", b"$G\r", b"?"] if marker == b"[GC:G0]\r\nok\r\n" else [b"?", b"$G\r"])
    with pytest.raises(SerialException, match="recovery required"):
        gantry.execute("G0 X10")


def test_idle_poll_persistent_write_timeout_is_bounded():
    from serial import SerialTimeoutException

    class Port(MemoryPort):
        def write(self, data):
            self.writes.append(data)
            raise SerialTimeoutException("Write timeout")

    port = Port()
    gantry = transport(port)
    with pytest.raises(SerialTimeoutException, match="Write timeout"):
        gantry.poll_idle_status([0, 0, 0], timeout=0.1)
    with pytest.raises(SerialException, match="recovery required"):
        gantry.poll_idle_status([0, 0, 0], timeout=0.1)
    assert port.writes == [b"?", b"$G\r"]


def test_pending_stale_status_is_not_a_fresh_poll_reply():
    port = MemoryPort()
    port.chunks.append(b"<Idle|MPos:99,0,0>")
    gantry = transport(port)
    with pytest.raises(SerialException, match="timeout"):
        gantry.execute("?", timeout=0.001)
    assert port.writes == [b"?"]
    assert not port.chunks
    assert port.input_purges == 0


@pytest.mark.parametrize("command", ["?", "G90"])
def test_incomplete_safety_tail_fails_closed_until_reconnect(command):
    reply = b"<Idle|MPos:0,0,0>" if command == "?" else b"ok\r\n"
    port = MemoryPort([reply + b"\r\nGr"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="timeout"):
        gantry.execute(command, timeout=0.001)
    assert gantry._receive_buffer == b"Gr"
    port.chunks.append(b"bl 1.1h reset\r\nok\r\n")
    with pytest.raises(SerialException, match="reconnect"):
        gantry.execute("G0 X10", timeout=0.01)
    assert len(port.writes) == 1


@pytest.mark.parametrize("command", ["?", "G90"])
@pytest.mark.parametrize("event", [b"ALARM:1\r\n", b"Grbl 1.1h reset\r\n", b"<Alarm|MPos:0,0,0>"])
def test_pending_safety_events_block_write(command, event):
    port = MemoryPort([b"ok\r\n"])
    port.chunks.append(event)
    gantry = transport(port)
    with pytest.raises(SerialException, match="reconnect"):
        gantry.execute(command, timeout=0.01)
    assert not port.writes
    assert gantry.recovery_reason


def fake_connection(monkeypatch, gantry, port):
    gantry._serial = None
    gantry.port_name = "fake"
    gantry._boot_wait = 0
    port.open = lambda: None
    monkeypatch.setattr("grbl_transport.serial.Serial", lambda **kwargs: port)


def test_explicit_in_memory_connect_starts_new_parser_epoch(monkeypatch):

    gantry = transport(MemoryPort())
    with pytest.raises(SerialException):
        gantry.execute("?", timeout=0.001)
    gantry._receive_buffer = b"Gr"
    new_port = MemoryPort([b"<Idle|MPos:1,2,3>"])
    # No physical port, reset, or reconnect: replace the base connection seam.
    fake_connection(monkeypatch, gantry, new_port)
    gantry.connect()
    assert gantry._receive_buffer == b""
    assert gantry.execute("?", timeout=0.05) == "<Idle|MPos:1,2,3>"


@pytest.mark.parametrize("hard_limits", [0, 1])
def test_configuration_check_preserves_controller_hard_limits(hard_limits):
    from driver import FRAME, MiniCvdQubotDriver

    class FirmwarePort(MemoryPort):
        def write(self, data):
            if data == b"$I\r":
                self.replies.append((FRAME.expected_identity + "\r\nok\r\n").encode())
            elif data == b"$$\r":
                settings = {**FRAME.required_settings, 21: hard_limits}
                lines = [f"${key}={value}" for key, value in settings.items()]
                self.replies.append("\r\n".join([*lines, "ok", ""]).encode())
            return super().write(data)

    import threading

    driver = MiniCvdQubotDriver.__new__(MiniCvdQubotDriver)
    driver._lock = threading.RLock()
    driver._gantry = transport(FirmwarePort())
    driver._verify_gantry_configuration()
    assert driver._gantry._serial.writes == [b"$I\r", b"$$\r"]


@pytest.mark.parametrize("reply", [b"ALARM:1\r\n<Idle|MPos:0,0,0>", b"<Idle|MPos:0,0,0>\r\nGr", b""])
def test_transport_safety_failure_invalidates_driver_homing(reply):
    from driver import MiniCvdQubotDriver

    driver = MiniCvdQubotDriver.__new__(MiniCvdQubotDriver)
    driver._gantry = transport(MemoryPort([reply] if reply else []))
    driver._homed = True
    driver._last_status = {"state": "Idle"}
    with pytest.raises(SerialException):
        driver._read_status(timeout=0.001)
    assert not driver._homed
    assert driver._last_status["state"] == "Unknown"


def test_disconnected_transport_raises_serial_error():
    with pytest.raises(SerialException, match="not open"):
        MiniCvdGantry().execute("?", timeout=0.01)


@pytest.mark.parametrize("failure_site", ["write", "read", "in_waiting"])
def test_transaction_io_error_latches_recovery_until_explicit_reconnect(monkeypatch, failure_site):
    from serial import SerialTimeoutException

    original = (SerialTimeoutException("write failed after transmission")
                if failure_site == "write" else SerialException("USB receive failed"))

    class FailingPort(MemoryPort):
        failed = False

        def write(self, data):
            count = super().write(data)  # The query has reached the wire.
            if failure_site == "write" and not self.failed:
                self.failed = True
                raise original
            return count

        @property
        def in_waiting(self):
            if failure_site == "in_waiting" and self.writes and not self.failed:
                self.failed = True
                raise original
            return super().in_waiting

        def read(self, count):
            if failure_site == "read" and not self.failed:
                self.failed = True
                raise original
            return super().read(count)

    port = FailingPort([b"<Idle|MPos:99,0,0>"])
    gantry = transport(port)
    with pytest.raises(SerialException) as caught:
        gantry.execute("?", timeout=0.05)
    assert caught.value is original
    assert port.writes == [b"?"]
    assert gantry.recovery_reason
    for command in ("?", "G0 X10"):
        with pytest.raises(SerialException, match="reconnect"):
            gantry.execute(command, timeout=0.01)
    assert port.writes == [b"?"]
    assert list(port.chunks) == [b"<Idle|MPos:99,0,0>"]

    fresh_port = MemoryPort([b"<Idle|MPos:1,2,3>"])
    fake_connection(monkeypatch, gantry, fresh_port)
    gantry.connect()  # In-memory connection seam only; no hardware access.
    assert not gantry.recovery_reason and gantry.fault_at is None
    assert gantry.execute("?", timeout=0.05) == "<Idle|MPos:1,2,3>"


def test_package_dispatch_and_line_formatting(monkeypatch):
    from qubot.gantry import GrblHALController

    calls = []
    execute = GrblHALController.execute

    def dispatch(self, command, value=None, timeout=None):
        calls.append(command)
        return execute(self, command, value, timeout)

    monkeypatch.setattr(GrblHALController, "execute", dispatch)
    port = MemoryPort([b"ok\r\n"])
    gantry = transport(port)
    gantry.get_info()
    port.replies.append(b"<Idle|MPos:0,0,0>")
    gantry.execute("?")
    assert calls == ["$I", "?"]
    assert port.writes == [b"$I\r", b"?"]


@pytest.mark.parametrize("error_type", [SerialException, OSError])
def test_write_failure_is_not_disguised_as_read_timeout(error_type):
    port = MemoryPort(write_error=error_type("USB write failed"))
    gantry = transport(port)
    with pytest.raises(SerialException, match="USB write failed"):
        gantry.execute("?", timeout=0.01)
    assert gantry.recovery_reason == "USB write failed"


def test_firmware_query_silence_preserves_timeout_and_blocks_late_reply():
    port = MemoryPort()
    gantry = transport(port)
    with pytest.raises(SerialException, match="reply timeout"):
        gantry.execute("$I", timeout=0.01)
    port.chunks.append(b"[VER:late]\r\nok\r\n")
    with pytest.raises(SerialException, match="reconnect"):
        gantry.get_info()
    assert port.writes == [b"$I\r"]


@pytest.mark.parametrize("command", ["G90", "$I", "$$", "$H"])
def test_line_command_waits_for_its_ack_after_unsolicited_status(command):
    port = MemoryPort([b"<Idle|MPos:0,0,0>\r\n", b"ok\r\n"])
    response = transport(port).execute(command, timeout=0.05)
    assert response.splitlines()[-1] == "ok"
    assert not port.chunks


def test_status_poll_never_purges_pending_realtime_bytes_or_input():
    port = MemoryPort([b"<Idle|MPos:0,0,0>"])
    gantry = transport(port)
    gantry.send_realtime(b"!")
    assert gantry.execute("?", timeout=0.05).startswith("<Idle")
    assert port.output_purges == 0
    assert port.input_purges == 0


def test_lost_line_ack_cannot_be_reused_for_a_later_motion():
    port = MemoryPort()
    gantry = transport(port)
    with pytest.raises(SerialException):
        gantry.execute("G90", timeout=0.001)
    port.chunks.append(b"ok\r\n")  # late ACK from G90, not the next move
    with pytest.raises(SerialException, match="reconnect"):
        gantry.execute("G0 X10", timeout=0.01)
    assert port.writes == [b"G90\r"]


def test_status_deadline_includes_waiting_for_another_transaction():
    import threading
    import time

    port = MemoryPort([b"<Idle|MPos:0,0,0>"])
    gantry = transport(port)
    acquired = threading.Event()
    release = threading.Event()

    def hold_transaction():
        with gantry._lock:
            acquired.set()
            release.wait(1)

    owner = threading.Thread(target=hold_transaction)
    owner.start()
    assert acquired.wait(1)
    start = time.monotonic()
    try:
        with pytest.raises(SerialException, match="lock|deadline"):
            gantry.execute("?", timeout=0.02)
        assert time.monotonic() - start < 0.1
        assert not port.writes
    finally:
        release.set()
        owner.join()


@pytest.mark.parametrize("method", ["send_realtime", "halt"])
def test_realtime_write_is_serialized_with_poll_write_not_response_wait(method):
    import threading

    entered = threading.Event()
    release = threading.Event()
    overlapping = threading.Event()

    class SlowWritePort(MemoryPort):
        active = False

        def write(self, data):
            if self.active:
                overlapping.set()
            self.active = True
            if data == b"?":
                entered.set()
                assert release.wait(1)
            try:
                return super().write(data)
            finally:
                self.active = False

    port = SlowWritePort([b"<Idle|MPos:0,0,0>"])
    gantry = transport(port)
    errors = []

    def query():
        try:
            gantry.execute("?", timeout=1)
        except Exception as exc:
            errors.append(exc)

    query_thread = threading.Thread(target=query)
    query_thread.start()
    assert entered.wait(1)
    target = gantry.halt if method == "halt" else lambda: gantry.send_realtime(b"!")
    def realtime():
        try:
            target()
        except Exception as exc:
            errors.append(exc)

    realtime_thread = threading.Thread(target=realtime)
    realtime_thread.start()
    try:
        assert not overlapping.wait(0.05)
    finally:
        release.set()
        query_thread.join(1)
        realtime_thread.join(1)
    assert not query_thread.is_alive() and not realtime_thread.is_alive()
    assert not errors
    assert port.writes == [b"?", b"!"]


def test_repeated_polls_never_reconfigure_open_port(monkeypatch):
    from grbl_transport import WRITE_TIMEOUT

    class StrictPort(MemoryPort):
        is_open = False

        def __init__(self, **config):
            super().__init__()
            assert config["port"] is None and config["timeout"] == 0
            self.write_timeout = config["write_timeout"]
            assert 0 < self.write_timeout == WRITE_TIMEOUT <= 1

        def __setattr__(self, key, value):
            if self.is_open and key in {"write_timeout", "timeout", "dtr", "rts", "baudrate"}:
                pytest.fail(f"changed {key} while open")
            super().__setattr__(key, value)

        def open(self):
            assert self.port == "fake" and self.dtr is False and self.rts is False
            self.is_open = True

    monkeypatch.setattr("grbl_transport.serial.Serial", StrictPort)
    gantry = MiniCvdGantry(port_name="fake")
    gantry._boot_wait = 0
    gantry.connect()
    for _ in range(1000):
        gantry._serial.replies.append(b"<Idle|MPos:0,0,0>")
        assert gantry.execute("?", timeout=1).startswith("<Idle")
    gantry.halt()
    assert gantry._serial.writes == [b"?"] * 1000 + [b"!"]


@pytest.mark.parametrize("command", ["?", "G90"])
def test_actual_critical_reset_message_is_immediate_and_not_success(command):
    reply = b"<Idle|MPos:0,0,0>" if command == "?" else b"ok\r\n"
    port = MemoryPort([reply + b"\r\n[MSG:Reset to continue]\r\n"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="critical.*Reset to continue"):
        gantry.execute(command, timeout=0.05)
    assert gantry.recovery_reason


@pytest.mark.parametrize("event", [b"ALARM:1\r\n", b"[MSG:Reset to continue]\r\n"])
def test_original_safety_fault_survives_subsequent_poll_attempts(event, caplog):
    port = MemoryPort([event])
    gantry = transport(port)
    with pytest.raises(SerialException):
        gantry.execute("?", timeout=0.05)
    original_text = event.decode().strip()
    with pytest.raises(SerialException, match="reconnect") as repeated:
        gantry.execute("?", timeout=0.05)
    assert original_text in str(repeated.value)
    assert original_text in caplog.text
    assert port.writes == [b"?"]


def test_short_deadline_does_not_poison_unwritten_transaction():
    port = MemoryPort([b"<Idle|MPos:0,0,0>"])
    port.write_timeout = 0.1
    gantry = transport(port)
    with pytest.raises(SerialException, match="budget"):
        gantry.execute("G90", timeout=0.01)
    assert not port.writes and not gantry.recovery_reason
    assert gantry.execute("?", timeout=1).startswith("<Idle")


@pytest.mark.parametrize("first", ["position", "status"])
def test_stream_pair_and_restart_history(first):
    import threading
    from driver import MiniCvdQubotDriver

    port = MemoryPort([b"<Idle|MPos:1,2,3>"])
    driver = MiniCvdQubotDriver.__new__(MiniCvdQubotDriver)
    driver._lock = threading.RLock()
    driver._gantry = transport(port)
    driver._homed = True
    driver._stream_pair = None
    driver._last_status = {}
    streams = {"status": driver.status_stream, "position": driver.position_stream}
    assert streams.pop(first)()
    assert streams.popitem()[1]()
    assert port.writes == [b"?"]
    port.replies.extend([b"Gr", b"bl 1.1h ['$' for help]\r\n"])
    assert driver.position_stream() is None
    fault = driver.status_stream()
    assert fault["recovery_required"] and fault["fault_at"]
    assert "Grbl 1.1h" in fault["error"]
    assert driver.status_stream() == fault
    assert driver.position_stream() is None
    assert not driver._homed and port.writes == [b"?", b"?"]
    with pytest.raises(SerialException, match="recovery required"):
        driver.connect()


@pytest.mark.parametrize("event", [b"ALARM:1\r\n", b"Grbl 1.1h\r\n", b"[MSG:Reset to continue]\r\n"])
def test_connection_preserves_startup_faults(monkeypatch, event):
    port = MemoryPort()
    port.chunks.append(event)
    gantry = MiniCvdGantry()
    fake_connection(monkeypatch, gantry, port)
    gantry.connect()
    with pytest.raises(SerialException):
        gantry.execute("$I")
    assert event.decode().strip() in gantry.recovery_reason
    assert port.writes == []


def test_retained_fault_blocks_resume_without_blocking_hold():
    port = MemoryPort([b"Grbl 1.1h\r\n"])
    gantry = transport(port)
    with pytest.raises(SerialException):
        gantry.execute("?")
    with pytest.raises(SerialException, match="recovery required"):
        gantry.send_realtime(b"~")
    gantry.halt()
    assert port.writes == [b"?", b"!"]


def test_split_alarm_retains_first_fault_with_non_ascii_tail():
    port = MemoryPort([b"AL", b"ARM:1\r\n\xff\r\n"])
    gantry = transport(port)
    with pytest.raises(SerialException, match="ALARM:1"):
        gantry.execute("?")
    original = gantry.recovery_reason, gantry.fault_at
    assert "ALARM:1" in original[0] and original[1]
    with pytest.raises(SerialException, match="recovery required"):
        gantry.execute("?")
    assert (gantry.recovery_reason, gantry.fault_at) == original
    assert port.writes == [b"?"]


LOCKED = b"<Alarm|MPos:0.000,0.000,0.000|FS:0,0>"


def test_locked_startup_reports_live_status_and_restricts_commands():
    port = MemoryPort([LOCKED])
    gantry = transport(port)
    for _ in range(2):
        assert gantry.execute("?") == LOCKED.decode()
        port.replies.append(LOCKED)
    assert not gantry.recovery_reason
    with pytest.raises(RuntimeError, match="locked"):
        gantry.execute("G0 X5")
    with pytest.raises(SerialException):
        gantry.send_realtime(b"~")
    assert port.writes == [b"?", b"?"]


@pytest.mark.parametrize("command", ["$H", "$X"])
def test_explicit_recovery_requires_fresh_status(command):
    port = MemoryPort([LOCKED])
    gantry = transport(port)
    gantry.execute("?")
    port.replies.append(b"ok\r\n")
    assert gantry.execute(command) == "ok"
    port.replies.append(b"<Idle|MPos:0,0,0|FS:0,0>")
    assert gantry.execute("?").startswith("<Idle")
    port.replies.append(LOCKED)
    with pytest.raises(SerialException, match="Alarm"):
        gantry.execute("?")


@pytest.mark.parametrize("message", [b"ALARM:1\r\n", b"Grbl 1.1h\r\n", b"[MSG:Reset to continue]\r\n",
                                     b"<Alarm|MPos:0,0,0|FS:0,0|Pn:X>", b"<Idle|MPos:0,0,0|FS:0,0>"])
def test_locked_gantry_stops_on_new_event(message):
    port = MemoryPort([LOCKED])
    gantry = transport(port)
    gantry.execute("?")
    port.replies.append(message)
    with pytest.raises(SerialException):
        gantry.execute("?")
    assert gantry.recovery_reason


@pytest.fixture
def recovery_driver(monkeypatch):
    from driver import FRAME, MiniCvdQubotDriver

    class FirmwarePort(MemoryPort):
        def __init__(self, **config):
            super().__init__()
            self.is_open = False
            self.reset_reply = [b"Gr", b"bl 1.1h ['$' for help]\r\n[MSG:'$H'|'$X' to unlock]\r\n"]
            self.status_reply = LOCKED

        def open(self):
            self.is_open = True

        def close(self):
            self.is_open = False

        def write(self, data):
            if data == b"$I\r":
                self.replies.append((FRAME.expected_identity + "\r\nok\r\n").encode())
            elif data == b"$$\r":
                settings = "".join(f"${k}={v}\r\n" for k, v in FRAME.required_settings.items())
                self.replies.append(settings.encode() + b"ok\r\n")
            elif data == b"\x18":
                self.replies.extend(self.reset_reply)
            elif data == b"?":
                self.replies.append(self.status_reply)
            elif data == b"$X\r":
                self.replies.append(b"ok\r\n")
            else:
                pytest.fail(f"Unexpected serial write {data!r}")
            return super().write(data)

    gantry = MiniCvdGantry(port_name="fake", timeout=0.12)
    gantry._boot_wait = 0
    monkeypatch.setattr("grbl_transport.serial.Serial", FirmwarePort)
    monkeypatch.setattr("driver.MiniCvdGantry", lambda **kwargs: gantry)
    driver = MiniCvdQubotDriver("fake")
    return driver, gantry._serial


@pytest.mark.parametrize("detected_before_disconnect", [True, False])
def test_driver_disconnect_reconnect_after_alarm(recovery_driver, detected_before_disconnect):
    driver, port = recovery_driver
    port.chunks.append(b"ALARM:1\r\n")
    if detected_before_disconnect:
        with pytest.raises(SerialException, match="ALARM:1"):
            driver.get_status()
    assert driver.disconnect()
    assert not port.is_open
    assert driver.connect()
    assert driver._gantry.is_connected and not driver._gantry.recovery_reason
    assert driver.get_status()["state"] == "Alarm"
    assert not driver.snapshot()["homed"]


def test_supervised_reset_waits_for_banner_and_stationary_status(recovery_driver):
    driver, port = recovery_driver
    driver.get_status()
    port.writes.clear()
    assert driver.clear_and_reset() == "ok"
    assert port.writes == [b"\x18", b"?", b"$X\r"]
    assert not driver.snapshot()["homed"]


@pytest.mark.parametrize("reply", [
    [],
    [b"ok\r\n"],
    [b"Grbl 1.1h ['$' for help]\r\nerror:9\r\n"],
    [b"Grbl 1.1h ['$' for help]\r\nAL", b"ARM:1\r\n"],
    [b"Grbl 1.1h ['$' for help]\r\nGrbl 1.1h ['$' for help]\r\n"],
])
def test_uncertain_reset_never_unlocks(recovery_driver, reply):
    driver, port = recovery_driver
    port.reset_reply = reply
    port.writes.clear()
    with pytest.raises(SerialException):
        driver.clear_and_reset()
    assert port.writes == [b"\x18"]
    assert driver._gantry.recovery_reason


def test_preexisting_banner_cannot_confirm_requested_reset(recovery_driver):
    driver, port = recovery_driver
    port.chunks.append(b"Grbl 1.1h ['$' for help]\r\n")
    port.writes.clear()
    with pytest.raises(SerialException, match="restarted"):
        driver.clear_and_reset()
    assert not port.writes


@pytest.mark.parametrize("status", [b"<Alarm|MPos:0,0,0|FS:0,0|Pn:X>",
                                    b"<Run|MPos:0,0,0|FS:100,0>"])
def test_reset_rejects_active_inputs_or_motion(recovery_driver, status):
    driver, port = recovery_driver
    port.status_reply = status
    with pytest.raises((SerialException, RuntimeError)):
        driver.clear_and_reset()
    assert b"$X\r" not in port.writes
