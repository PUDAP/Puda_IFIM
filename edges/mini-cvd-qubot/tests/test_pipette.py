from unittest.mock import Mock

import pytest

import driver as edge
from driver import MiniCvdQubotDriver, MiniCvdGantry
from main import Config
from qubot.end_effector import RLineModel
from qubot.end_effector.rline import RLINE_SPECS


@pytest.fixture
def controllers(monkeypatch):
    gantry = Mock(is_connected=True)
    gantry.get_info.return_value = edge.FRAME.expected_identity
    settings = "\n".join(f"${key}={value}" for key, value in edge.FRAME.required_settings.items())
    gantry.execute.side_effect = lambda line, **_: {
        "$$": f"{settings}\nok",
        "?": "<Idle|MPos:0.000,0.000,0.000|FS:0,0>",
    }.get(line, "ok")
    pipette = Mock(is_connected=True)
    pipette.spec = RLINE_SPECS[RLineModel.UL_5_200]
    pipette.execute.side_effect = lambda line, **_: {
        "DR": "1dr500", "DS": "1ds0", "DE": "1de0",
    }.get(line, "1ok")
    pipette.get_position.return_value = 4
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
    driver.pipette_aspirate_steps(5)
    driver.pipette_dispense_steps(5)
    pipette.execute.assert_any_call("RZ", value=None)
    pipette.execute.assert_any_call("RI", value="5")
    pipette.execute.assert_any_call("RO", value="5")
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
    gantry._serial = Mock(is_open=True)
    gantry.send_realtime(b"\x85")
    gantry._serial.write.assert_called_once_with(b"\x85")
    assert gantry._build_command("?") == "?"
