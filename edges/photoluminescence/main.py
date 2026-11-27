"""Run the MAT-GDT photoluminescence PUDA edge."""

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from puda import EdgeNatsClient, EdgeRunner
from pydantic_settings import BaseSettings, SettingsConfigDict

from driver import PhotoluminescenceDriver

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


class Config(BaseSettings):
    machine_id: str
    nats_servers: str
    tldc_dll_path: str
    tldc_resource_candidates: str
    sc30_shutter_port: str
    kinesis_path: str
    pl_xy_stage_serial: str
    pl_z_piezo_serial: str
    pl_xy_x_min_mm: float
    pl_xy_x_max_mm: float
    pl_xy_y_min_mm: float
    pl_xy_y_max_mm: float
    avaspec_dll_dir: str
    thorlabs_camera_dll_dir: str
    thorlabs_camera_serial: str
    thorlabs_camera_save_dir: str
    puda_nats_ca: str
    puda_e2e_key_file: str
    model_config = SettingsConfigDict(env_file=Path(__file__).with_name(".env"), extra="ignore")

    @property
    def nats_server_list(self) -> list[str]:
        return [value.strip() for value in self.nats_servers.split(",") if value.strip()]

    def hardware_environment(self) -> dict[str, str]:
        names = ("TLDC_DLL_PATH", "TLDC_RESOURCE_CANDIDATES", "SC30_SHUTTER_PORT", "KINESIS_PATH", "PL_XY_STAGE_SERIAL", "PL_Z_PIEZO_SERIAL", "PL_XY_X_MIN_MM", "PL_XY_X_MAX_MM", "PL_XY_Y_MIN_MM", "PL_XY_Y_MAX_MM", "AVASPEC_DLL_DIR", "THORLABS_CAMERA_DLL_DIR", "THORLABS_CAMERA_SERIAL", "THORLABS_CAMERA_SAVE_DIR")
        data = self.model_dump()
        return {name: str(data[name.lower()]) for name in names}


async def run() -> None:
    config = Config()
    driver = PhotoluminescenceDriver(config.hardware_environment())
    client = EdgeNatsClient(servers=config.nats_server_list, machine_id=config.machine_id, ca_file=config.puda_nats_ca, e2e_key_file=config.puda_e2e_key_file)
    runner = EdgeRunner(nats_client=client, machine_driver=driver)
    await runner.connect()
    logger.info("Photoluminescence edge ready as %s", config.machine_id)
    await runner.run()


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # PUDA reads UTF-8 Tailscale JSON using Python's default encoding.
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    asyncio.run(run())
