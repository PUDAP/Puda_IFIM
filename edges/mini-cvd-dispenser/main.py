"""Run the Mini CVD dispenser PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import MiniCvdDispenserDriver

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    dispenser_port: str
    dispenser_baudrate: int
    dispenser_timeout: float
    puda_nats_ca: str
    puda_e2e_key_file: str
    model_config = SettingsConfigDict(env_file=Path(__file__).with_name(".env"), extra="ignore")

    @property
    def nats_server_list(self) -> list[str]:
        return [value.strip() for value in self.nats_servers.split(",") if value.strip()]


async def run() -> None:
    config = Config()
    driver = MiniCvdDispenserDriver(
        port=config.dispenser_port,
        baudrate=config.dispenser_baudrate,
        timeout=config.dispenser_timeout,
    )
    client = EdgeNatsClient(
        servers=config.nats_server_list,
        machine_id=config.machine_id,
        ca_file=config.puda_nats_ca,
        e2e_key_file=config.puda_e2e_key_file,
    )
    runner = EdgeRunner(nats_client=client, machine_driver=driver)
    await runner.connect()
    logger.info("Mini CVD dispenser edge ready as %s", config.machine_id)
    await runner.run()


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    asyncio.run(run())
