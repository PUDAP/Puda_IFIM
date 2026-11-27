"""Run the Mini CVD Qubot PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import MiniCvdQubotDriver
from pipette_core.config import PipetteConfig
from pipette_core.service import PipetteService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    qubot_port: str
    qubot_baudrate: int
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
    pipette_port = config.pipette_port.strip()
    if pipette_port and pipette_port.casefold() == config.qubot_port.strip().casefold():
        raise ValueError("QUBOT_PORT and PIPETTE_PORT must be distinct")
    pipette = PipetteService(PipetteConfig(
        port=pipette_port,
        baudrate=config.pipette_baudrate,
        address=config.pipette_address,
        enable_lrc=config.pipette_enable_lrc,
        timeout=config.pipette_timeout,
    )) if pipette_port else None
    driver = MiniCvdQubotDriver(
        config.qubot_port, config.qubot_baudrate, config.positions_file,
        config.allow_raw_gcode, pipette=pipette,
    )
    try:
        if pipette is not None:
            pipette.connect()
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
