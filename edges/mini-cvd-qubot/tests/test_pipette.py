from unittest.mock import Mock

import pytest

from driver import MiniCvdQubotDriver
from main import Config
from pipette_core.config import PipetteConfig
from pipette_core.service import PipetteService


def test_connect_opens_configured_port_without_zeroing():
    settings = Config(_env_file=".env.example")
    service = PipetteService(PipetteConfig(port=settings.pipette_port))
    service._transport = Mock(is_connected=False)
    service.initialize_zero = Mock()

    assert settings.qubot_port == "COM4"
    assert settings.pipette_port == "COM8"
    service.connect()
    service._transport.connect.assert_called_once()
    service.initialize_zero.assert_not_called()
    service._transport.send_command.assert_not_called()


def test_qubot_owns_pipette_commands_and_releases_both_ports():
    device = Mock()
    pipette = Mock(is_connected=True)
    pipette.get_status_info.return_value = (0, "ready", True)
    pipette.get_errors.return_value = 0
    pipette.get_position.return_value = 4
    driver = MiniCvdQubotDriver("COM4", device=device, pipette=pipette)

    assert driver.pipette_status()["position"] == 4
    with pytest.raises(RuntimeError, match="pipette_initialize_zero"):
        driver.pipette_aspirate_steps(5)
    pipette.aspirate_steps.assert_not_called()

    driver.pipette_initialize_zero()
    driver.pipette_aspirate_steps(5)
    driver.pipette_dispense_steps(5)
    pipette.initialize_zero.assert_called_once()
    pipette.aspirate_steps.assert_called_once_with(5)
    pipette.dispense_steps.assert_called_once_with(5)
    assert driver.snapshot()["pipette_initialized"]

    driver.shutdown()
    assert not driver.snapshot()["pipette_initialized"]
    pipette.disconnect.assert_called_once()
    device.close.assert_called_once()
