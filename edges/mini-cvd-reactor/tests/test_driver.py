import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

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
