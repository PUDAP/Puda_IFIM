from pathlib import Path

import pytest

from driver import MiniCvdReactorDriver
from reactor_core.aibus import AibusDevice, AibusResponse
from reactor_core.mfc import MfcSerialDevice
from reactor_core.temperature import TemperatureController


CONFIG_DIR = str(Path(__file__).parents[1] / "config")


class FakeAibus:
    def __init__(self):
        self.is_connected = False
        self.writes = []

    def connect(self):
        self.is_connected = True

    def disconnect(self):
        self.is_connected = False

    def read_parameter(self, parameter, address):
        return AibusResponse(
            actual_value=250,
            set_value=300,
            parameter_value=1,
            output_value=0,
            high_alarm=False,
            low_alarm=False,
            deviation_high_alarm=False,
            deviation_low_alarm=False,
            overrange_alarm=False,
            alarm1_active=False,
            alarm2_active=False,
        )

    def write_parameter(self, parameter, value, address):
        self.writes.append((parameter, value, address))


class FakeMfc:
    def __init__(self):
        self.is_connected = False
        self.digital_mode_ready = False

    def connect(self):
        self.is_connected = True

    def disconnect(self):
        self.is_connected = False

    def ensure_digital_mode(self):
        self.digital_mode_ready = True

    def sync_full_scales(self):
        return {"mfc1": 20.0, "mfc2": 200.0, "mfc3": 200.0}


def make_driver():
    aibus = FakeAibus()
    mfc = FakeMfc()
    temperature = TemperatureController(
        aibus,
        {
            "zoneA": {"deviceAddress": 1, "tscaleFallback": 0.1},
            "zoneB": {"deviceAddress": 2, "tscaleFallback": 0.1},
        },
    )
    return MiniCvdReactorDriver(
        "COM6",
        "COM5",
        CONFIG_DIR,
        aibus=aibus,
        mfc=mfc,
        temperature=temperature,
        auto_connect=False,
    )


def test_flow_rate_is_checked_before_serial_write():
    driver = make_driver()
    with pytest.raises(ValueError, match="20.0"):
        driver.set_flow_rate("mfc1", 21.0)


def test_stable_temperature_limit_is_enforced_by_default():
    driver = make_driver()
    with pytest.raises(ValueError, match="1050.0"):
        driver.set_zone_temperature(
            "zoneA",
            [{"targetTemperature": 1060, "rampTime": 10}],
        )


def test_raw_register_writes_are_disabled_by_default():
    driver = make_driver()
    with pytest.raises(RuntimeError, match="disabled"):
        driver.set_register("zoneA", 0x10, 1)


def test_aibus_frames_match_controller_protocol():
    assert AibusDevice.build_read_frame(0x0C, 1) == bytes.fromhex(
        "81 81 52 0C 00 00 53 0C"
    )
    assert AibusDevice.build_write_frame(0x1B, 1, 1) == bytes.fromhex(
        "81 81 43 1B 01 00 45 1B"
    )


def test_aibus_response_decodes_signed_values_and_alarm_bits():
    frame = bytes.fromhex("9C FF D0 07 FB 21 01 00 69 29")
    result = AibusDevice.parse_response(frame, 1)
    assert result.actual_value == -100
    assert result.set_value == 2000
    assert result.output_value == -5
    assert result.parameter_value == 1
    assert result.high_alarm is True
    assert result.alarm1_active is False


def test_mfc_ascii_frame_matches_manual():
    assert MfcSerialDevice.build_command(7, "SFR", "1770") == b"\x0207SFR$1770\r"


def test_temperature_program_preserves_fixed_and_cooldown_steps():
    device = FakeAibus()
    controller = TemperatureController(
        device,
        {"zoneA": {"deviceAddress": 1, "tscaleFallback": 0.1}},
    )
    controller.initialize_scales()
    result = controller.set_program(
        "zoneA",
        [{"targetTemperature": 200, "rampTime": 10}],
    )
    assert result["stepCount"] == 3
    assert device.writes == [
        (0x50, 250, 1),
        (0x52, 2000, 1),
        (0x51, 100, 1),
        (0x54, 250, 1),
        (0x53, 0xFFFF, 1),
        (0x2B, 3, 1),
        (0x1B, 0, 1),
    ]

