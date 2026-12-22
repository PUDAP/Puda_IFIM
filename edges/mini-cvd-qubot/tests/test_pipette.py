from unittest.mock import Mock

import pytest
from puda.tlm_stream import iter_tlm_stream_methods

import driver as edge
from driver import MiniCvdQubotDriver
from grbl_transport import MiniCvdGantry, WRITE_TIMEOUT
from main import Config
from qubot.end_effector import RLineModel
from qubot.end_effector.rline import RLINE_SPECS


@pytest.fixture
def controllers(monkeypatch):
    gantry = Mock(is_connected=True, recovery_reason="", fault_at=None, write_sequence=0)
    gantry.get_info.return_value = edge.FRAME.expected_identity
    settings = "\n".join(f"${key}={value}" for key, value in edge.FRAME.required_settings.items())

    def execute_gantry(line, **_):
        return {"$$": f"{settings}\nok", "?": "<Idle|MPos:0,0,0|FS:0,0>"}.get(line, "ok")

    gantry.execute.side_effect = execute_gantry
    gantry.poll_idle_status.side_effect = lambda position, timeout: gantry.execute("?", timeout=timeout)
    pipette = Mock(is_connected=True)
    pipette.spec = RLINE_SPECS[RLineModel.UL_5_200]
    pipette.get_position.return_value = 4

    def execute_pipette(line, *, value=None):
        if line == "RZ":
            pipette.get_position.return_value = 0
        elif line == "RP" or (line == "RB" and value is not None):
            pipette.get_position.return_value = int(value)
        elif line in {"RI", "RO"}:
            delta = int(value) if line == "RI" else -int(value)
            pipette.get_position.return_value += delta
        return {"DR": "1dr500", "DS": "1ds0", "DE": "1de0"}.get(line, "1ok")

    pipette.execute.side_effect = execute_pipette
    pipette.get_model.return_value = "BRL200-1L"
    monkeypatch.setattr(edge, "MiniCvdGantry", Mock(return_value=gantry))
    monkeypatch.setattr(edge, "SatoriusController", Mock(return_value=pipette))
    return gantry, pipette


def test_startup_uses_ifim_frame_and_pipette_without_homing(controllers):
    gantry, pipette = controllers
    settings = Config(_env_file=".env.example")
    driver = MiniCvdQubotDriver(settings.qubot_port, pipette_port=settings.pipette_port)

    edge.MiniCvdGantry.assert_called_once_with(port_name="COM4", baudrate=115200, timeout=5)
    edge.SatoriusController.assert_called_once_with(
        port_name="COM8", baudrate=9600, timeout=1.0, model=RLineModel.UL_5_200,
    )
    gantry.set_axis_limits.assert_any_call("Z", -125.0, 0.0)
    assert [call.args[0] for call in gantry.execute.call_args_list] == ["$$"]
    pipette.execute.assert_called_once_with("DR")
    assert not driver.snapshot()["homed"]
    assert not driver.snapshot()["pipette_initialized"]
    assert driver.get_labware_position("Tiprack", "A1E") == {"x": 29.0, "y": -53.0, "z": -100.0}
    assert driver.get_deck()["A1"] == "mini_cvd_tiprack"
    assert driver.get_deck()["A2"] == "mini_cvd_vialrack"
    assert {"mini_cvd_tiprack", "mini_cvd_vialrack"} <= driver.list_labware().keys()
    assert driver.get_position() == {"x": 0.0, "y": 0.0, "z": 0.0}


def test_startup_homes_when_enabled(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4", home_on_startup=True)

    gantry.execute.assert_any_call("$H", timeout=60.0)
    assert driver.snapshot()["homed"]


def test_startup_homing_failure_closes_both_ports(controllers):
    gantry, pipette = controllers
    execute = gantry.execute.side_effect

    def fail_home(line, **kwargs):
        if line == "$H":
            return "ALARM:9"
        return execute(line, **kwargs)

    gantry.execute.side_effect = fail_home
    with pytest.raises(RuntimeError, match="ALARM:9"):
        MiniCvdQubotDriver("COM4", pipette_port="COM8", home_on_startup=True)

    gantry.disconnect.assert_called_once()
    pipette.disconnect.assert_called_once()


def test_qubot_owns_pipette_commands_and_releases_both_ports(controllers):
    gantry, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")

    assert driver.pipette_status()["position"] == 4
    with pytest.raises(RuntimeError, match="pipette_initialize_zero"):
        driver.pipette_aspirate_steps(5)

    driver.pipette_initialize_zero()
    with pytest.raises(ValueError, match="capacity"):
        driver.pipette_aspirate_steps(401)
    assert pipette.get_position() == 30
    driver.pipette_aspirate_steps(200)
    assert pipette.get_position() == 230
    driver.pipette_dispense_steps(200)
    assert pipette.get_position() == 30
    pipette.execute.assert_any_call("RZ", value=None)
    pipette.execute.assert_any_call("RP", value="30")
    pipette.execute.assert_any_call("RI", value="200")
    dispense_calls = pipette.execute.call_args_list
    ro_index = next(i for i, call in enumerate(dispense_calls) if call.args == ("RO",))
    assert [(call.args[0], call.kwargs.get("value")) for call in dispense_calls[ro_index - 1:ro_index + 4]] == [
        ("SO", "1"), ("RO", "200"), ("DS", None), ("DE", None), ("RB", "30"),
    ]

    driver.pipette_aspirate_steps(200)
    driver.pipette_dispense_steps(50)
    assert pipette.get_position() == 180
    pipette.execute.assert_any_call("RO", value="50")
    driver.pipette_dispense_steps(150)
    assert pipette.get_position() == 30
    assert driver.snapshot()["pipette_initialized"]

    driver.shutdown()
    assert not driver.snapshot()["pipette_initialized"]
    pipette.disconnect.assert_called_once()
    gantry.disconnect.assert_called_once()


def test_motion_requires_home_and_enforces_measured_frame(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    with pytest.raises(RuntimeError, match="not been homed"):
        driver.move_rapid(z=-116)
    driver.home()
    with pytest.raises(ValueError, match="outside"):
        driver.move_rapid(z=-126)
    driver.move_rapid(z=-116)
    gantry.execute.assert_any_call("G90 G21 G53 G0 Z-116.000000000", timeout=30.0)
    driver.move_relative(z=-5)
    gantry.execute.assert_any_call("G91 G21 G0 Z-5.000000000", timeout=30.0)
    driver.move_absolute(x=10)
    gantry.execute.assert_any_call("G90 G21 G53 G0 X10.000000000", timeout=30.0)
    assert driver.estop()
    gantry.halt.assert_called_once()


def test_realtime_jog_cancel_uses_exact_binary_byte():
    gantry = MiniCvdGantry()
    gantry._serial = Mock(is_open=True, write_timeout=WRITE_TIMEOUT)
    gantry._serial.write.return_value = 1
    gantry.send_realtime(b"\x85")
    gantry._serial.write.assert_called_once_with(b"\x85")
    assert gantry._build_command("?") == "?"


def test_pipette_service_commands_preserve_reference_but_invalidate_tracked_contents(controllers):
    _, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    driver.pipette_initialize_zero()
    driver.pipette_blow_out_steps(8)
    driver.pipette_eject_tip_and_return(30)
    driver.pipette_move_to_position(31)
    driver.pipette_set_inward_speed(2)
    driver.pipette_set_outward_speed(3)
    pipette.execute.assert_any_call("RB", value="8")
    pipette.execute.assert_any_call("RE", value="30")
    pipette.execute.assert_any_call("RP", value="31")
    pipette.execute.assert_any_call("SI", value="2")
    pipette.execute.assert_any_call("SO", value="3")
    with pytest.raises(RuntimeError, match="contents are unknown"):
        driver.pipette_aspirate_steps(5)
    assert "contents are unknown" in driver.pipette_get_last_error()
    with pytest.raises(ValueError, match="position"):
        driver.pipette_move_to_position(pipette.spec.max_position + 1)
    driver.pipette_disconnect()
    pipette.disconnect.assert_called_once()


def test_qubot_jog_and_maintenance_use_validated_controller_commands(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4", allow_raw_gcode=True)
    driver.home()
    driver.jog(x=1, inches=True, feed=2)
    gantry.execute.assert_any_call("$J=G91 G21 X25.400000000 F50.800000000", timeout=15.0)
    driver.safety_door()
    gantry.send_realtime.assert_any_call(b"\x84")
    assert driver.wait_until_idle()["state"] == "Idle"
    assert driver.get_configured_positions()
    with pytest.raises(ValueError, match="non-motion"):
        driver.set_startup_block(0, "G0 X10")
    driver.set_startup_block(0, "G21 G90")
    gantry.execute.assert_any_call("$N0=G21 G90", timeout=15.0)
    assert driver.send_gcode("G90", read_response=False) == ""
    assert not driver.snapshot()["homed"]


@pytest.mark.parametrize(("name", "status_index", "reset_code"), [("feed", 0, 0x90), ("spindle", 2, 0x99)])
@pytest.mark.parametrize(
    ("start", "adjustment", "steps", "target"),
    [
        (80, 22, [1, 1, 3, 3], 102),
        (80, -22, [2, 2, 4, 4], 58),
        (198, 15, [3, 3], 200),
        (12, -15, [4, 4], 10),
        (80, 0, [], 80),
    ],
)
def test_override_adjustment_waits_for_each_step(
    controllers, name, status_index, reset_code, start, adjustment, steps, target,
):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    current = start
    pending = b""

    def send_realtime(command):
        nonlocal pending
        assert not pending
        pending = command

    def read_status(command, **_):
        nonlocal current, pending
        assert command == "?"
        if pending:
            current += {1: 10, 2: -10, 3: 1, 4: -1}[pending[0] - reset_code]
            pending = b""
        overrides = [70, 50, 120]
        overrides[status_index] = current
        return f"<Idle|Ov:{','.join(map(str, overrides))}>"

    gantry.send_realtime.side_effect = send_realtime
    gantry.execute.side_effect = read_status
    assert getattr(driver, f"{name}_override_adjust")(adjustment)
    assert current == target
    assert [call.args[0][0] for call in gantry.send_realtime.call_args_list] == [reset_code + step for step in steps]
    assert getattr(driver, f"{name}_override_reset")()
    gantry.send_realtime.assert_called_with(bytes((reset_code,)))


def test_feed_override_stops_if_step_is_not_confirmed(controllers, monkeypatch):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Idle|Ov:80,100,100>"
    clock = Mock()
    clock.monotonic.side_effect = [0.0] * 9 + [5.0]
    monkeypatch.setattr(edge, "time", clock)

    with pytest.raises(TimeoutError, match="90%"):
        driver.feed_override_adjust(22)

    gantry.send_realtime.assert_called_once_with(b"\x91")


def test_disconnect_closes_gantry_in_alarm(controllers):
    gantry, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Alarm|MPos:0,0,0>"

    assert driver.disconnect()
    gantry.disconnect.assert_called_once()
    pipette.disconnect.assert_not_called()
    gantry.is_connected = False
    assert driver.disconnect()
    gantry.disconnect.assert_called_once()
    assert driver.get_status() == {"state": "Disconnected"}


def test_motion_accepts_omitted_axes_and_feed_only_linear_block(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    driver.home()

    driver.move_linear(x=float("nan"), feed=50)
    gantry.execute.assert_any_call("F50.000000000", timeout=30.0)
    driver.move_linear(x=10, y=float("nan"), feed=float("nan"))
    gantry.execute.assert_any_call("G90 G21 G53 G1 X10.000000000", timeout=30.0)
    with pytest.raises(ValueError, match="at least one axis"):
        driver.jog(x=float("nan"))
    with pytest.raises(ValueError, match="outside"):
        driver.move_rapid(x=float("inf"))


def test_pipette_status_decodes_error_bits_without_changing_numeric_readout(controllers):
    _, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    pipette.execute.side_effect = lambda line: {"DS": "1ds8", "DE": "1de133"}[line]

    assert driver.pipette_get_errors() == 133
    assert driver.pipette_status()["error_message"] == "drive jam, reset required, unknown bits 0x04"


def test_unreadable_status_reports_unknown_without_inventing_coordinates(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    gantry.execute.side_effect = None
    gantry.execute.return_value = "invalid reply"

    status = driver.get_status()
    assert status["state"] == "Unknown"
    assert "invalid reply" in status["error"]
    assert "MPos" not in status
    assert driver.snapshot()["status"] == status


def test_position_stream_advertises_and_reads_fresh_machine_coordinates(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    streams = {name: spec for name, _, spec in iter_tlm_stream_methods(driver)}
    assert streams["position"].interval == 2.0
    assert "status" in streams

    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Run|MPos:12.5,-34,-56.75|FS:100,0>"
    assert driver.position_stream() == {"x": 12.5, "y": -34.0, "z": -56.75}
    gantry.execute.assert_called_with("?", timeout=edge.STATUS_READ_BUDGET)
    gantry.execute.return_value = "<Idle|MPos:13,-35,-57|FS:0,0>"
    assert driver.position_stream() == {"x": 13.0, "y": -35.0, "z": -57.0}
    assert driver.status_stream()["MPos"] == [13.0, -35.0, -57.0]


def test_position_stream_does_not_republish_stale_coordinates(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    assert driver.position_stream() == {"x": 0.0, "y": 0.0, "z": 0.0}
    gantry.execute.side_effect = TimeoutError("No response received")
    assert driver.position_stream() is None
    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Idle|FS:0,0>"
    assert driver.position_stream() is None
    gantry.is_connected = False
    assert driver.position_stream() is None


@pytest.mark.parametrize(
    ("z", "relative", "expected"),
    [
        (-100, False, ["G90 G21 G53 G0 Z-10.000000000", "G90 G21 G53 G0 X29.000000000 Y-53.000000000", "G90 G21 G53 G0 Z-116.000000000"]),
        (0, False, ["G90 G21 G53 G0 X29.000000000 Y-53.000000000", "G90 G21 G53 G0 Z-116.000000000"]),
        (-100, True, ["G91 G21 G0 Z90.000000000", "G91 G21 G0 X29.000000000 Y-53.000000000", "G91 G21 G0 Z-106.000000000"]),
    ],
)
def test_point_to_point_moves_use_z_clearance(controllers, z, relative, expected):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    driver.home()
    gantry.execute.reset_mock()
    gantry.execute.side_effect = lambda line, **_: (
        f"<Idle|MPos:0.000,0.000,{z:.3f}|FS:0,0>" if line == "?" else "ok"
    )

    if relative:
        driver.move_relative(x=29, y=-53, z=-16)
    else:
        driver.go_to_configured_position("Tiprack", "A1")

    assert [call.args[0] for call in gantry.execute.call_args_list if call.args[0] != "?"] == expected


@pytest.mark.parametrize("return_step", [29, 31, 28])
def test_full_dispense_checks_blowout_return_position(controllers, return_step):
    _, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    driver.pipette_initialize_zero()
    driver.pipette_aspirate_steps(200)
    execute = pipette.execute.side_effect

    def execute_with_offset(line, *, value=None):
        result = execute(line, value=value)
        if line == "RB":
            pipette.get_position.return_value = return_step
        return result

    pipette.execute.side_effect = execute_with_offset
    with pytest.raises(RuntimeError, match=f"step {return_step}, expected 30"):
        driver.pipette_dispense_steps(200)
    assert not driver.snapshot()["pipette_initialized"]


def test_full_dispense_stops_before_blowout_if_outward_move_is_short(controllers):
    _, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    driver.pipette_initialize_zero()
    driver.pipette_aspirate_steps(200)
    execute = pipette.execute.side_effect

    def execute_with_short_dispense(line, *, value=None):
        result = execute(line, value=value)
        if line == "RO":
            pipette.get_position.return_value += 2
        return result

    pipette.execute.side_effect = execute_with_short_dispense
    with pytest.raises(RuntimeError, match="step 32, expected 30"):
        driver.pipette_dispense_steps(200)

    assert not any(call.args == ("RB",) for call in pipette.execute.call_args_list)
    assert not driver.snapshot()["pipette_initialized"]


def test_persistent_serial_timeout_invalidates_homing_and_stale_position(controllers):
    from serial import SerialTimeoutException

    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    driver.home()
    gantry.execute.reset_mock()
    gantry.execute.side_effect = SerialTimeoutException("controller silent")
    with pytest.raises(SerialTimeoutException, match="controller silent"):
        driver.get_status()
    assert driver.snapshot()["status"] == {"state": "Unknown", "error": "controller silent"}
    assert not driver.snapshot()["homed"]
    assert [call.args[0] for call in gantry.execute.call_args_list] == ["?"]
    assert driver.position_stream() is None


def test_motion_ack_timeout_is_not_retried(controllers):
    from serial import SerialTimeoutException

    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    driver.home()
    gantry.execute.reset_mock()
    gantry.execute.side_effect = SerialTimeoutException("lost acknowledgement")
    with pytest.raises(SerialTimeoutException):
        driver._checked("G0 X10")
    gantry.execute.assert_called_once_with("G0 X10", timeout=15.0)
    assert not driver.snapshot()["homed"]
    assert driver.snapshot()["status"]["state"] == "Unknown"


@pytest.mark.parametrize("change", ["expired", "write", "disconnected", "moving"])
def test_stream_pair_never_reuses_invalid_sample(controllers, monkeypatch, change):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Run|MPos:1,2,3>" if change == "moving" else "<Idle|MPos:1,2,3>"
    assert driver.status_stream()["MPos"] == [1, 2, 3]
    if change == "expired":
        now = edge.time.monotonic()
        monkeypatch.setattr(edge.time, "monotonic", lambda: now + 1)
    elif change == "write":
        gantry.write_sequence += 1
    elif change == "disconnected":
        gantry.is_connected = False
        assert driver.position_stream() is None
        return
    gantry.execute.return_value = "<Idle|MPos:4,5,6>"
    assert driver.position_stream() == {"x": 4, "y": 5, "z": 6}


def test_locked_status_is_visible_but_does_not_publish_position(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    gantry.execute.side_effect = None
    gantry.execute.return_value = "<Alarm|MPos:0,0,0|FS:0,0>"
    driver._homed = True
    assert driver.status_stream()["state"] == "Alarm"
    assert driver.position_stream() is None
    assert not driver.snapshot()["homed"]
    assert driver.status_stream()["state"] == "Alarm"
    assert [call.args[0] for call in gantry.execute.call_args_list] == ["$$", "?", "?"]


@pytest.mark.parametrize("case", ["transient", "busy", "flags", "position", "rejected", "timeout", "bad_status"])
def test_zero_requires_stable_ready_and_verification(controllers, monkeypatch, case):
    from qubot.end_effector.satorius import SatoriusDeviceError

    _, pipette = controllers
    driver = MiniCvdQubotDriver("COM4", pipette_port="COM8")
    clock = Mock()
    clock.now = 0.0
    clock.monotonic.side_effect = lambda: clock.now
    clock.sleep.side_effect = lambda seconds: setattr(clock, "now", clock.now + seconds)
    monkeypatch.setattr(edge, "time", clock)
    original = pipette.execute.side_effect
    samples = iter([0, 6, 0, 0])
    moves = []

    def simulate(command, *, value=None):
        if command in ("RZ", "RP"):
            moves.append((command, clock.now))
        if command == "DS" and clock.now > 0:
            if case == "busy":
                return "1ds6"
            if case == "bad_status":
                return "1ds8"
            if case == "transient":
                return f"1ds{next(samples, 0)}"
        if command == "DE" and case == "flags":
            return "1de4"
        if command == "RP":
            if case == "rejected":
                raise SatoriusDeviceError("Sartorius rejected RP: er4")
            if case == "timeout":
                raise TimeoutError("lost acknowledgement")
        return original(command, value=value)

    pipette.execute.side_effect = simulate
    if case == "position":
        pipette.get_position.side_effect = lambda: 7
    if case == "transient":
        assert driver.pipette_initialize_zero()
        assert moves == [("RZ", 0), ("RP", 1.75)]
        assert driver.snapshot()["pipette_initialized"]
        return
    with pytest.raises((RuntimeError, TimeoutError, SatoriusDeviceError)):
        driver.pipette_initialize_zero()
    expected = ["RZ", "RP"] if case in ("rejected", "timeout") else ["RZ"]
    assert [name for name, _ in moves] == expected
    assert not driver.snapshot()["pipette_initialized"]
    assert not driver._pipette_volume_known


def test_home_stops_at_machine_zero_without_changing_taught_home(controllers):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    gantry.execute.reset_mock()
    assert driver.home()["MPos"] == [0, 0, 0]
    assert [call.args[0] for call in gantry.execute.call_args_list] == ["$$", "$H", "?"]
    assert driver.snapshot()["homed"]
    assert driver.get_labware_position("Home", "A1") == {"x": 3, "y": -3, "z": -3}


@pytest.mark.parametrize("bad_status", ["<Idle|MPos:9,0,0>", "<Idle|MPos:0,0,0|Pn:X>", "<Alarm|MPos:0,0,0>"])
def test_home_requires_verified_zero(controllers, bad_status):
    gantry, _ = controllers
    driver = MiniCvdQubotDriver("COM4")
    original = gantry.execute.side_effect
    gantry.execute.reset_mock()

    def fault(line, **kwargs):
        return bad_status if line == "?" else original(line, **kwargs)

    gantry.execute.side_effect = fault
    with pytest.raises(RuntimeError):
        driver.home()
    assert not driver.snapshot()["homed"]
    assert [call.args[0] for call in gantry.execute.call_args_list] == ["$$", "$H", "?"]
