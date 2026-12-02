"""Run the Mini CVD loader PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import MiniCvdLoaderDriver

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
EDGE_ROOT = Path(__file__).resolve().parent


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    loader_port: str
    positions_file: str
    puda_nats_ca: str
    puda_e2e_key_file: str
    enable_force_sensors: bool = True
    model_config = SettingsConfigDict(env_file=Path(__file__).with_name(".env"), extra="ignore")

    @property
    def nats_server_list(self) -> list[str]:
        return [value.strip() for value in self.nats_servers.split(",") if value.strip()]


async def run_edge(runner: EdgeRunner, machine_id: str) -> None:
    await runner.connect()
    logger.info("Mini CVD edge ready as %s", machine_id)
    await runner.run()


def connect_force_sensors(config: Config, sessions: ExitStack):
    # The sibling Edge supplies the same hardware and PUDA driver used in standalone mode.
    force_root = EDGE_ROOT.parent / "mini_cvd_force_sensor"
    if not (force_root / ".env").is_file():
        raise FileNotFoundError("Missing mini_cvd_force_sensor/.env for combined mode")
    sys.path.insert(0, str(EDGE_ROOT.parent))
    from mini_cvd_force_sensor import main as force_edge

    force_config = force_edge.Config()
    if config.machine_id == force_config.machine_id:
        raise ValueError("Loader and force-sensor PUDA machine IDs must be distinct")
    ports = (config.loader_port, force_config.force_left_port, force_config.force_right_port)
    if len({port.strip().casefold() for port in ports}) != 3 or not all(port.strip() for port in ports):
        raise ValueError("Loader and force sensors must use three distinct nonempty serial ports")

    # Resolve each Edge's security files against its own deployment directory.
    for field in ("puda_nats_ca", "puda_e2e_key_file"):
        value = getattr(force_config, field)
        if value:
            setattr(force_config, field, str(force_root / value))

    left, right = force_edge.build_sensors(force_config)
    force_runner = force_edge.build_runner(force_config, left, right)
    for sensor in (left, right):
        sessions.callback(sensor.disconnect)
        sensor.connect()
    return left, right, force_runner, force_config.machine_id


async def run() -> None:
    config = Config()
    with ExitStack() as sessions:
        left = right = force_runner = force_machine_id = None
        if config.enable_force_sensors:
            left, right, force_runner, force_machine_id = connect_force_sensors(config, sessions)
        driver = MiniCvdLoaderDriver(
            loader_port=config.loader_port.strip(),
            positions_file=str(EDGE_ROOT / config.positions_file),
            force_left=left,
            force_right=right,
            auto_connect=False,
        )
        sessions.callback(driver.disconnect)
        driver.connect()
        client = EdgeNatsClient(
            servers=config.nats_server_list,
            machine_id=config.machine_id,
            ca_file=config.puda_nats_ca,
            e2e_key_file=config.puda_e2e_key_file,
        )
        runner = EdgeRunner(nats_client=client, machine_driver=driver)
        if force_runner is None:
            await run_edge(runner, config.machine_id)
            return
        # If either runner stops, end the combined session and release all three ports.
        async with asyncio.TaskGroup() as group:
            loader_task = group.create_task(run_edge(runner, config.machine_id))
            force_task = group.create_task(run_edge(force_runner, force_machine_id))
            await asyncio.wait((loader_task, force_task), return_when=asyncio.FIRST_COMPLETED)
            loader_task.cancel()
            force_task.cancel()


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA 0.0.23 reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    asyncio.run(run())
