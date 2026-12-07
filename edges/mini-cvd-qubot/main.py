"""Run the Mini CVD Qubot PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import MiniCvdQubotDriver

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    qubot_port: str
    qubot_baudrate: int
    qubot_home_on_startup: bool = False
    qubot_rapid_half_speed: bool = False
    pipette_initialize_on_startup: bool = False
    pipette_port: str
    pipette_baudrate: int
    pipette_address: str
    pipette_enable_lrc: bool
    pipette_timeout: float
    positions_file: str
    allow_raw_gcode: bool
    puda_nats_ca: str
    puda_e2e_key_file: str
    model_config = SettingsConfigDict(env_file=Path(__file__).with_name(".env"), extra="ignore")

    @property
    def nats_server_list(self) -> list[str]:
        return [value.strip() for value in self.nats_servers.split(",") if value.strip()]


async def run() -> None:
    config = Config()
    driver = MiniCvdQubotDriver(
        config.qubot_port,
        config.qubot_baudrate,
        config.positions_file,
        config.allow_raw_gcode,
        home_on_startup=config.qubot_home_on_startup,
        rapid_half_speed=config.qubot_rapid_half_speed,
        pipette_port=config.pipette_port,
        pipette_baudrate=config.pipette_baudrate,
        pipette_address=config.pipette_address,
        pipette_enable_lrc=config.pipette_enable_lrc,
        pipette_timeout=config.pipette_timeout,
    )
    try:
        if config.pipette_initialize_on_startup:
            logger.info("Initializing the rLine pipette before connecting to PUDA")
            driver.pipette_initialize_zero()
        client = EdgeNatsClient(servers=config.nats_server_list, machine_id=config.machine_id, ca_file=config.puda_nats_ca, e2e_key_file=config.puda_e2e_key_file)
        runner = EdgeRunner(nats_client=client, machine_driver=driver)
        await runner.connect()
        logger.info("Mini CVD Qubot edge ready as %s", config.machine_id)
        await runner.run()
    finally:
        driver.shutdown()


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    asyncio.run(run())
