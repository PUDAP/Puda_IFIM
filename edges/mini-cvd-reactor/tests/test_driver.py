import asyncio
import csv
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from puda import EdgeNatsClient, EdgeRunner

from driver import MiniCvdReactorDriver
from reactor_core.aibus import AibusDevice, AibusResponse
from reactor_core.mfc import FlowReading, MfcSerialDevice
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


def make_driver(**kwargs):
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
        **kwargs,
    )


def test_edge_publishes_available_temperature_and_flow_readings(monkeypatch, caplog):
    driver = make_driver()
    read_parameter = driver._aibus.read_parameter

    def read_zone(parameter, address):
        if address == 1:
            raise TimeoutError("zone read timed out")
        return read_parameter(parameter, address)

    def read_flow(channel):
        if channel == "mfc1":
            raise TimeoutError("flow read timed out")
        return FlowReading(sccm=12.5, status="Normal")

    monkeypatch.setattr(driver._aibus, "read_parameter", read_zone)
    monkeypatch.setattr(driver._mfc, "read_flow", read_flow, raising=False)
    client = EdgeNatsClient(servers=["nats://localhost:4222"], machine_id="mini-cvd-reactor")
    client.nc = object()
    published = {}

    async def exercise_runner():
        ready = asyncio.Event()

        async def publish(name, data):
            published[name] = data
            if {"temperature", "gas_flow", "health"} <= published.keys():
                ready.set()

        client.publish_tlm_stream = AsyncMock(side_effect=publish)
        runner = EdgeRunner(nats_client=client, machine_driver=driver)
        assert {name: spec.interval for name, _, spec in runner.tlm_streams} == {
            "temperature": 2.0,
            "gas_flow": 2.0,
            "health": 5.0,
        }
        runner._start_tlm_streams()
        try:
            await asyncio.wait_for(ready.wait(), timeout=3)
        finally:
            await runner._stop_tlm_streams()

    asyncio.run(exercise_runner())

    assert set(published["temperature"]) == {"zoneB"}
    assert published["temperature"]["zoneB"]["actualTemperature"] == 25.0
    assert set(published["gas_flow"]) == {"mfc2", "mfc3"}
    assert published["gas_flow"]["mfc2"]["actualFlowRate"] == 12.5
    assert "temperature telemetry read failed for zoneA" in caplog.text
    assert "gas_flow telemetry read failed for mfc1" in caplog.text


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


def test_argon_setpoint_and_diagnostics_match_device_protocol():
    mfc = MfcSerialDevice("offline", {"mfc2": {"address": 8, "fullScaleSccm": 200}})
    mfc.digital_mode_ready = True
    mfc._send_ascii = Mock(side_effect=["OK", "N01", "N03E8$09C4", "N0056", "Ninvalid"])
    mfc.set_flow("mfc2", 20)
    mfc._send_ascii.assert_called_with(8, "SFR", "3E8")
    assert mfc.read_control_mode("mfc2") == "digital"
    assert mfc.read_flow_and_drive("mfc2") == (FlowReading(20, "Normal"), 25)
    assert mfc.read_flow("mfc2").sccm == pytest.approx(1.72)
    with pytest.raises(RuntimeError, match="invalid RFV"):
        mfc.read_flow_and_drive("mfc2")


@pytest.mark.parametrize("valve_first", [False, True])
@pytest.mark.parametrize("sustained", [False, True])
def test_argon_flow_requires_sustained_measurement(monkeypatch, valve_first, sustained):
    driver = make_driver()
    device = driver._mfc = Mock()
    device.read_control_mode.return_value = "digital"
    clock = [0]
    monkeypatch.setattr("driver.monotonic", lambda: clock[0])
    monkeypatch.setattr("driver.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    device.read_flow_and_drive.side_effect = lambda channel: (
        FlowReading(19.5 if sustained or clock[0] == 0 else 1.72, "Normal"), 22.5
    )
    def set_target():
        return driver.set_flow_rate("mfc2", 20)

    def open_argon():
        return driver.open_valve("mfc2")

    first, second = (open_argon, set_target) if valve_first else (set_target, open_argon)
    assert first()["flowVerified"] is False
    if sustained:
        result = second()
        assert result["flowVerified"] and result["actualFlowRate"] == 19.5
    else:
        with pytest.raises(RuntimeError, match="last flow 1.72.*valve drive 22.5%"):
            second()
        device.set_solenoid.assert_called_with("mfc2", False)
        device.set_flow.assert_called_with("mfc2", 0)
        assert driver._setpoints["mfc2"] == 0
    writes = [(name, args) for name, args, _ in device.mock_calls
              if name in ("set_solenoid", "set_flow")]
    opened = writes.index(("set_solenoid", ("mfc2", True)))
    assert writes[opened + 1] == ("set_flow", ("mfc2", 20))


def test_temperature_program_stops_at_last_recipe_temperature():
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
    assert result["stepCount"] == 2
    assert [step["temperatureC"] for step in result["steps"]] == [200]
    assert device.writes == [
        (0x50, 250, 1),
        (0x52, 2000, 1),
        (0x51, 100, 1),
        (0x53, 0xFB46, 1),
        (0x2B, 2, 1),
        (0x1B, 0, 1),
    ]


def test_al1_is_filtered_only_during_confirmed_passive_cooldown(monkeypatch):
    from dataclasses import replace

    device = FakeAibus()
    controller = TemperatureController(device, {"zoneA": {"deviceAddress": 1}})
    controller.initialize_scales()
    response = replace(
        device.read_parameter(0, 1), actual_value=280,
        alarm1_active=True, alarm2_active=True, high_alarm=True,
    )
    mode = controller.CONTROL_RUN

    def read(parameter, address):
        if parameter == controller.PARAM_RUN and mode is None:
            raise TimeoutError("missing mode")
        return replace(response, parameter_value=mode or 0)

    monkeypatch.setattr(device, "read_parameter", read)
    assert controller.read_status("zoneA")["al1Active"]

    controller.set_program("zoneA", [{"targetTemperature": 30, "rampTime": 1}])
    assert controller.read_status("zoneA")["al1Active"]
    mode = controller.CONTROL_STOP
    response = replace(response, output_value=10)
    assert controller.read_status("zoneA")["al1Active"]
    response = replace(response, output_value=0)
    status = controller.read_status("zoneA")
    assert not status["al1Active"]
    assert status["al2Active"] and status["hiAL"]

    mode = None
    assert controller.read_status("zoneA")["al1Active"]
    mode = controller.CONTROL_STOP
    response = replace(response, actual_value=250)
    assert controller.read_status("zoneA")["al1Active"]
    response = replace(response, actual_value=280)
    assert controller.read_status("zoneA")["al1Active"]

    controller.set_program("zoneA", [{"targetTemperature": 30, "rampTime": 1}])
    controller.stop("zoneA")
    assert controller.read_status("zoneA")["al1Active"]


def test_record_and_export_experiment(tmp_path, monkeypatch):
    from PIL import Image

    driver = make_driver(output_dir=tmp_path)

    def read_flow(channel):
        if channel == "mfc1":
            raise TimeoutError("no reading")
        return FlowReading(sccm=12.5, status="Normal")

    monkeypatch.setattr(driver._mfc, "read_flow", read_flow, raising=False)
    driver.temperature_stream()
    run = driver.start_experiment_recording()
    with pytest.raises(RuntimeError, match="current recording"):
        driver.start_experiment_recording()
    with pytest.raises(RuntimeError, match="No telemetry"):
        driver.export_experiment_results()
    driver.temperature_stream()
    driver.gas_flow_stream()
    result = driver.export_experiment_results()
    assert result["experiment_id"] == run["experiment_id"]
    assert result["rows"] == 5
    assert result["missing"] == 1
    with open(result["csv_file"], newline="") as file:
        rows = {row["sensor"]: row for row in csv.DictReader(file)}
    assert rows["zoneA"]["actual"] == "25.0"
    assert rows["zoneA"]["unit"] == "degC"
    assert rows["mfc1"]["actual"] == ""
    assert rows["mfc2"]["actual"] == "12.5"
    assert rows["mfc2"]["target"] == "0.0"
    assert rows["mfc2"]["gas"] == "Ar"
    with Image.open(result["plot_file"]) as image:
        assert image.format == "PNG"
        image.verify()
    with pytest.raises(RuntimeError, match="No active"):
        driver.export_experiment_results()
    driver.start_experiment_recording()
    driver.temperature_stream()
    second = driver.export_experiment_results()
    assert second["rows"] == 2
    assert second["plot_file"] != result["plot_file"]
    assert len(list(tmp_path.iterdir())) == 4
