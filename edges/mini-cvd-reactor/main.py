"""Run the direct-serial Mini CVD reactor PUDA edge."""

import argparse
import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import MiniCvdReactorDriver

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    reactor_aibus_port: str
    reactor_aibus_baudrate: int
    reactor_mfc_port: str
    reactor_mfc_baudrate: int
    reactor_config_dir: str
    reactor_allow_unstable_temperature: bool
    reactor_allow_raw_register_write: bool
    puda_nats_ca: str
    puda_e2e_key_file: str
    model_config = SettingsConfigDict(
        env_file=Path(__file__).with_name(".env"),
        extra="ignore",
    )

    @property
    def nats_server_list(self) -> list[str]:
        return [
            value.strip()
            for value in self.nats_servers.split(",")
            if value.strip()
        ]


async def run(live_plot: bool = False) -> None:
    config = Config()
    driver = MiniCvdReactorDriver(
        aibus_port=config.reactor_aibus_port,
        aibus_baudrate=config.reactor_aibus_baudrate,
        mfc_port=config.reactor_mfc_port,
        mfc_baudrate=config.reactor_mfc_baudrate,
        config_dir=config.reactor_config_dir,
        allow_unstable_temperature=config.reactor_allow_unstable_temperature,
        allow_raw_register_write=config.reactor_allow_raw_register_write,
    )
    health = driver.health()
    if health["status"] != "connected":
        raise RuntimeError(f"reactor serial initialization failed: {health}")
    client = EdgeNatsClient(
        servers=config.nats_server_list,
        machine_id=config.machine_id,
        ca_file=config.puda_nats_ca,
        e2e_key_file=config.puda_e2e_key_file,
    )
    runner = EdgeRunner(nats_client=client, machine_driver=driver)
    await runner.connect()
    logger.info("Mini CVD reactor edge ready as %s", config.machine_id)
    async def show_plot():
        try:
            await driver.plot_live_graph()
        except Exception:
            logger.exception("Live plot unavailable")

    plot_task = asyncio.create_task(show_plot()) if live_plot else None
    try:
        await runner.run()
    finally:
        if plot_task is not None:
            plot_task.cancel()
            await asyncio.gather(plot_task, return_exceptions=True)


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-plot", action="store_true", help="show live reactor telemetry")
    asyncio.run(run(parser.parse_args().live_plot))
