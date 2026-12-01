"""Run both Mini CVD force sensors as one PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if __package__:
    from .driver import MiniCvdForceSensorDriver
    from .force_sensor_core.config import ForceSensorConfig
    from .force_sensor_core.service import ForceSensorService
else:
    from driver import MiniCvdForceSensorDriver
    from force_sensor_core.config import ForceSensorConfig
    from force_sensor_core.service import ForceSensorService

logger = logging.getLogger(__name__)


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).with_name(".env"), extra="ignore")

    machine_id: str
    nats_servers: str
    puda_nats_ca: str
    puda_e2e_key_file: str
    force_left_port: str
    force_left_baudrate: int
    force_left_slave_address: int
    force_left_timeout: float
    force_left_scale: float
    force_right_port: str
    force_right_baudrate: int
    force_right_slave_address: int
    force_right_timeout: float
    force_right_scale: float

    @model_validator(mode="after")
    def validate_ports(self) -> "Config":
        left = self.force_left_port.strip()
        right = self.force_right_port.strip()
        if not left or not right or left.casefold() == right.casefold():
            raise ValueError("FORCE_LEFT_PORT and FORCE_RIGHT_PORT must be distinct and nonempty")
        return self


def build_sensors(config: Config) -> tuple[ForceSensorService, ForceSensorService]:
    left = ForceSensorService(ForceSensorConfig(
        port=config.force_left_port.strip(),
        baudrate=config.force_left_baudrate,
        slave_address=config.force_left_slave_address,
        timeout=config.force_left_timeout,
        force_scale=config.force_left_scale,
    ))
    right = ForceSensorService(ForceSensorConfig(
        port=config.force_right_port.strip(),
        baudrate=config.force_right_baudrate,
        slave_address=config.force_right_slave_address,
        timeout=config.force_right_timeout,
        force_scale=config.force_right_scale,
    ))
    return left, right


def build_runner(config: Config, left: ForceSensorService, right: ForceSensorService) -> EdgeRunner:
    client = EdgeNatsClient(
        servers=[url.strip() for url in config.nats_servers.split(",") if url.strip()],
        machine_id=config.machine_id,
        ca_file=config.puda_nats_ca,
        e2e_key_file=config.puda_e2e_key_file,
    )
    return EdgeRunner(nats_client=client, machine_driver=MiniCvdForceSensorDriver(left, right))


async def run() -> None:
    config = Config()
    left, right = build_sensors(config)
    runner = build_runner(config, left, right)
    with ExitStack() as sessions:
        for sensor in (left, right):
            sessions.callback(sensor.disconnect)
            sensor.connect()
        await runner.connect()
        logger.info("Mini CVD force sensor edge ready as %s", config.machine_id)
        await runner.run()


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run())
