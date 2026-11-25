"""Sartorius rLine electronic pipette service.

Implements step-based liquid handling operations following the rLine Technical User Manual.

Protocol Notes (from Manual Section 6):
    - Drive commands (RI/RO/RP/RE) return "ok" immediately
    - Actual piston movement continues asynchronously after response
    - Must poll DS status to confirm drive completion
    - DS status values:
        - 0x00 (ds0): Normal, ready for next command
        - 0x01 (ds1): Braking
        - 0x02 (ds2): Command received
        - 0x04 (ds4): Drive busy
        - 0x08 (ds8): General error (query DE for details)
    - Common DS responses during operation: ds6 (active), ds0 (ready)
    - Error handling: ds8 -> query DE for error details

Command Reference (v1 MVP scope):
    - RZ: Initialize zero (CRITICAL: no tip attached)
    - RI<nnn>: Aspirate nnn steps inward (min 2 steps)
    - RO<nnn>: Dispense nnn steps outward (min 2 steps)
    - RP<nnn>: Move to absolute position nnn
    - RE: Eject tip and return to position 0
    - RE<nnn>: Eject tip and return to position nnn (manual recommends 30)
    - RB: Blow out air/liquid after dispense (customer requirement)
    - RBnnn: Blow out with specified steps (optional, treated as extension)
    - SI<n>: Set inward speed level (1-6)
    - SO<n>: Set outward speed level (1-6)
    - DS: Query status
    - DE: Query errors
    - DP: Query position
    - DV: Query firmware version (optional)
    - DM: Query model (optional)
    - DR: Query resolution (optional)
"""
from __future__ import annotations

import logging
import re
import threading
import time

from .config import PipetteConfig
from .exceptions import ConnectionError, NotConnectedError, ProtocolError
from .transport import RLineTransport


class PipetteService:
    """Sartorius rLine electronic pipette service.

    v1 MVP: Step-based operations with drive completion polling.
    """

    # DS Status flags (from Manual Section 6.4)
    DS_NORMAL = 0x00      # Ready for commands
    DS_BRAKING = 0x01     # Drive brake on
    DS_RUNNING = 0x02     # Command received
    DS_DRIVE_BUSY = 0x04  # Drive is on
    DS_ERROR = 0x08       # Error flag set (query DE for details)

    # DE Error flags (from Manual Section 6.4)
    DE_NO_ERROR = 0x00          # No errors
    DE_DRIVE_JAM = 0x01         # Piston movement problem
    DE_OVER_RUN = 0x02          # Piston end position incorrect
    DE_RESET_REQUIRED = 0x80    # RZ not completed after reset/power-on

    def __init__(self, config: PipetteConfig) -> None:
        """Initialize pipette service.

        Args:
            config: Pipette configuration
        """
        self._config = config
        self._transport = RLineTransport(
            port=config.port,
            baudrate=config.baudrate,
            address=config.address,
            enable_lrc=config.enable_lrc,
            timeout=config.timeout,
        )
        self._lock = threading.Lock()
        self._logger = logging.getLogger(__name__)

    @property
    def is_connected(self) -> bool:
        """Check if pipette is connected."""
        return self._transport.is_connected

    def connect(self) -> None:
        """Open the serial port. Zero initialization is an explicit operation."""
        with self._lock:
            if self.is_connected:
                return
            try:
                self._transport.connect()
            except Exception as exc:
                raise ConnectionError(
                    f"Failed to connect pipette on {self._config.port}: {exc}"
                ) from exc
            self._logger.info(
                "Pipette serial opened on %s (address=%s)",
                self._config.port,
                self._config.address,
            )

    def disconnect(self) -> None:
        """Disconnect from pipette."""
        with self._lock:
            if self.is_connected:
                self._transport.disconnect()
                self._logger.info("Pipette disconnected")

    def _require_connection(self) -> None:
        """Raise NotConnectedError if not connected."""
        if not self.is_connected:
            raise NotConnectedError("Pipette not connected")

    def _send_and_parse(self, command: str) -> tuple[str, str]:
        """Send command and parse response.

        Args:
            command: Full command string (e.g., "RZ", "RI40", "DS")

        Returns:
            Tuple of (response_code, response_data)

        Raises:
            ProtocolError: If command returns error response or parsing fails
        """
        with self._lock:
            self._require_connection()

            code = command[:2]
            data = command[2:] if len(command) > 2 else ""

            try:
                response: str = self._transport.send_command(code, data)
                time.sleep(self._config.command_delay_s)

                self._logger.debug(
                    "Pipette command raw: %s | response raw: %r",
                    command,
                    response,
                )

                if response is None:
                    raise ProtocolError(f"Pipette command returned no response: {command}")

                cleaned = response.strip()

                while cleaned and not cleaned[0].isprintable():
                    cleaned = cleaned[1:]
                while cleaned and not cleaned[-1].isprintable():
                    cleaned = cleaned[:-1]

                self._logger.debug(
                    "Pipette command cleaned: %s | response cleaned: %r",
                    command,
                    cleaned,
                )

                if not cleaned:
                    raise ProtocolError(f"Empty response for command: {command}")

                lower_cleaned = cleaned.lower()

                if lower_cleaned.isdigit() and code.upper() in {"DS", "DE", "DP", "DR"}:
                    return code.lower(), cleaned

                match = re.search(r"(ok|er|ds|de|dp|dv|dm|dr)", lower_cleaned)
                if match:
                    start = match.start()
                    response_code = lower_cleaned[start:start + 2]
                    response_data = cleaned[start + 2:].strip()

                    if response_code == "er":
                        error_num = response_data if response_data else "?"
                        raise ProtocolError(
                            self.decode_protocol_error(error_num, command)
                        )

                    return response_code, response_data

                if code.upper() in {"DV", "DM"}:
                    return code.lower(), cleaned

                if len(cleaned) >= 2:
                    response_code = cleaned[:2].lower()
                    response_data = cleaned[2:].strip()
                    return response_code, response_data

                return cleaned.lower(), ""

            except TimeoutError as exc:
                raise ProtocolError(f"Pipette command timeout: {command}") from exc
            except ProtocolError:
                raise
            except Exception as exc:
                raise ProtocolError(f"Pipette command failed ({command}): {exc}") from exc

    def _wait_for_drive_complete(self, command: str, timeout: float | None = None) -> None:
        """Wait until drive is done (DS=0 / is_ready) by polling DS status.

        Does not return until the pipette is idle. Raises on timeout or DE error.
        """
        timeout = timeout if timeout is not None else self._config.status_poll_timeout_s
        poll_interval = self._config.status_poll_interval_s
        start_time = time.time()
        last_status: int | None = None

        while True:
            if time.time() - start_time > timeout:
                status_msg = (
                    self.decode_status(last_status)
                    if last_status is not None
                    else "status unknown"
                )
                raise ProtocolError(
                    f"Pipette drive timeout after {timeout}s for command {command}: "
                    f"last DS={last_status if last_status is not None else '?'} "
                    f"({status_msg})"
                )

            status = self.get_status()
            last_status = status

            if status == self.DS_NORMAL:
                self._logger.debug("Pipette drive complete (is_ready): %s", command)
                return

            if status & self.DS_ERROR:
                errors = self.get_errors()
                raise ProtocolError(
                    f"Pipette drive error during {command}: "
                    f"DS={status} ({self.decode_status(status)}); "
                    f"DE={errors} ({self.decode_errors(errors)})"
                )

            time.sleep(poll_interval)

    def _require_ready(self, command: str) -> None:
        """Raise ProtocolError unless DS is normal (action done / is_ready)."""
        status, message, ready = self.get_status_info()
        if not ready:
            raise ProtocolError(
                f"Pipette command {command} did not finish ready: "
                f"DS={status} ({message})"
            )

    @staticmethod
    def decode_status(status: int) -> str:
        """Decode DS status byte flags (Manual §6.4) to a human-readable description."""
        if status == PipetteService.DS_NORMAL:
            return "normal, ready for next command"

        parts: list[str] = []
        if status & PipetteService.DS_BRAKING:
            parts.append("braking")
        if status & PipetteService.DS_RUNNING:
            parts.append("command received / running")
        if status & PipetteService.DS_DRIVE_BUSY:
            parts.append("drive busy")
        if status & PipetteService.DS_ERROR:
            parts.append("general error — query DE for details")

        unknown = status & ~(
            PipetteService.DS_BRAKING
            | PipetteService.DS_RUNNING
            | PipetteService.DS_DRIVE_BUSY
            | PipetteService.DS_ERROR
        )
        if unknown:
            parts.append(f"unknown bits 0x{unknown:02X}")

        return ", ".join(parts) if parts else f"unknown status (0x{status:02X})"

    @staticmethod
    def decode_errors(error_flags: int) -> str:
        """Decode DE error flags (Manual §6.4) to a human-readable description."""
        if error_flags == PipetteService.DE_NO_ERROR:
            return "no errors"

        errors: list[str] = []
        if error_flags & PipetteService.DE_DRIVE_JAM:
            errors.append("drive jam — piston movement problem")
        if error_flags & PipetteService.DE_OVER_RUN:
            errors.append("over run — piston end position incorrect")
        if error_flags & PipetteService.DE_RESET_REQUIRED:
            errors.append(
                "reset required — RZ not completed after power-on/reset "
                "(remove tip and run InitializeZero / reconnect)"
            )

        unknown = error_flags & ~(
            PipetteService.DE_DRIVE_JAM
            | PipetteService.DE_OVER_RUN
            | PipetteService.DE_RESET_REQUIRED
        )
        if unknown:
            errors.append(f"unknown bits 0x{unknown:02X}")

        return "; ".join(errors) if errors else f"unknown error (0x{error_flags:02X})"

    @staticmethod
    def decode_protocol_error(er_num: str, command: str) -> str:
        """Build a clear message for immediate protocol er1–er4 rejects."""
        return (
            f"Pipette protocol error er{er_num} for command {command}: "
            f"immediate command reject (not a DE drive fault). "
            f"Ensure RZ completed after power-on, drive is idle (DS=0/normal), "
            f"and serial framing/address/LRC match the module. "
            f"If DS has the error bit set, query GetErrors (DE) for details."
        )

    def initialize_zero(self) -> None:
        """Initialize zero position (RZ command)."""
        self._logger.warning("Running RZ initialization - ensure NO TIP is attached!")
        code, data = self._send_and_parse("RZ")

        if code.lower() != "ok":
            raise ProtocolError(f"RZ initialization failed: {code}{data}")

        self._wait_for_drive_complete("RZ")
        self._require_ready("RZ")
        self._logger.info("Pipette zero initialized successfully")

    def aspirate_steps(self, steps: int) -> None:
        """Aspirate liquid by moving piston inward (RI command)."""
        if steps < 2:
            raise ValueError(f"Aspirate steps must be >= 2 (got {steps})")

        code, data = self._send_and_parse(f"RI{steps}")

        if code.lower() != "ok":
            raise ProtocolError(f"Aspirate command failed: {code}{data}")

        self._wait_for_drive_complete(f"RI{steps}")
        self._require_ready(f"RI{steps}")
        self._logger.info("Aspirated %d steps", steps)

    def dispense_steps(self, steps: int) -> None:
        """Dispense liquid by moving piston outward (RO command)."""
        if steps < 2:
            raise ValueError(f"Dispense steps must be >= 2 (got {steps})")

        code, data = self._send_and_parse(f"RO{steps}")

        if code.lower() != "ok":
            raise ProtocolError(f"Dispense command failed: {code}{data}")

        self._wait_for_drive_complete(f"RO{steps}")
        self._require_ready(f"RO{steps}")
        self._logger.info("Dispensed %d steps", steps)

    def move_to_position(self, position: int) -> None:
        """Move piston to absolute position (RP command)."""
        code, data = self._send_and_parse(f"RP{position}")

        if code.lower() != "ok":
            raise ProtocolError(f"Move to position failed: {code}{data}")

        self._wait_for_drive_complete(f"RP{position}")
        self._require_ready(f"RP{position}")
        self._logger.info("Moved to position %d", position)

    def eject_tip(self) -> None:
        """Eject disposable tip and return to position 0 (RE command)."""
        code, data = self._send_and_parse("RE")

        if code.lower() != "ok":
            raise ProtocolError(f"Eject tip failed: {code}{data}")

        self._wait_for_drive_complete("RE")
        self._require_ready("RE")
        self._logger.info("Tip ejected, returned to position 0")

    def eject_tip_and_return(self, position: int) -> None:
        """Eject disposable tip and return to specified position (REnnn command)."""
        code, data = self._send_and_parse(f"RE{position}")

        if code.lower() != "ok":
            raise ProtocolError(f"Eject tip and return failed: {code}{data}")

        self._wait_for_drive_complete(f"RE{position}")
        self._require_ready(f"RE{position}")
        self._logger.info("Tip ejected, returned to position %d", position)

    def blow_out(self) -> None:
        """Blow out air/liquid after dispense (RB command)."""
        code, data = self._send_and_parse("RB")

        if code.lower() != "ok":
            raise ProtocolError(f"Blow out failed: {code}{data}")

        self._wait_for_drive_complete("RB")
        self._require_ready("RB")
        self._logger.info("Blow out complete")

    def blow_out_steps(self, steps: int) -> None:
        """Blow out with specified steps (RBnnn command)."""
        code, data = self._send_and_parse(f"RB{steps}")

        if code.lower() != "ok":
            raise ProtocolError(f"Blow out steps failed: {code}{data}")

        self._wait_for_drive_complete(f"RB{steps}")
        self._require_ready(f"RB{steps}")
        self._logger.info("Blow out complete (%d steps)", steps)

    def set_inward_speed(self, level: int) -> None:
        """Set aspirate speed level (SI command)."""
        if not 1 <= level <= 6:
            raise ValueError(f"Speed level must be 1-6 (got {level})")

        code, data = self._send_and_parse(f"SI{level}")

        if code.lower() != "ok":
            raise ProtocolError(f"Set inward speed failed: {code}{data}")

        self._logger.info("Inward speed set to level %d", level)

    def set_outward_speed(self, level: int) -> None:
        """Set dispense speed level (SO command)."""
        if not 1 <= level <= 6:
            raise ValueError(f"Speed level must be 1-6 (got {level})")

        code, data = self._send_and_parse(f"SO{level}")

        if code.lower() != "ok":
            raise ProtocolError(f"Set outward speed failed: {code}{data}")

        self._logger.info("Outward speed set to level %d", level)

    def get_status(self) -> int:
        """Query device status byte (DS command)."""
        code, data = self._send_and_parse("DS")

        if code.lower() != "ds":
            raise ProtocolError(f"Status query failed: {code}{data}")

        if data == "":
            raise ProtocolError("Empty DS status payload")
        try:
            return int(data)
        except ValueError as exc:
            raise ProtocolError(f"Invalid status response: {data}") from exc

    def is_ready(self) -> bool:
        """True when DS status is normal (0) — drive idle, action done, ready for next command."""
        return self.get_status() == self.DS_NORMAL

    def get_status_info(self) -> tuple[int, str, bool]:
        """Query DS once and return (status, decoded message, is_ready)."""
        status = self.get_status()
        return status, self.decode_status(status), status == self.DS_NORMAL

    def get_errors(self) -> int:
        """Query device error byte (DE command)."""
        code, data = self._send_and_parse("DE")

        if code.lower() != "de":
            raise ProtocolError(f"Error query failed: {code}{data}")

        try:
            return int(data) if data else 0
        except ValueError as exc:
            raise ProtocolError(f"Invalid error response: {data}") from exc

    def get_position(self) -> int:
        """Query current piston position (DP command)."""
        code, data = self._send_and_parse("DP")

        if code.lower() != "dp":
            raise ProtocolError(f"Position query failed: {code}{data}")

        try:
            return int(data) if data else 0
        except ValueError as exc:
            raise ProtocolError(f"Invalid position response: {data}") from exc

    def get_version(self) -> str:
        """Query firmware version (DV command)."""
        code, data = self._send_and_parse("DV")

        if code.lower() != "dv":
            raise ProtocolError(f"Version query failed: {code}{data}")

        return data

    def get_model(self) -> str:
        """Query rLine model (DM command)."""
        code, data = self._send_and_parse("DM")

        if code.lower() != "dm":
            raise ProtocolError(f"Model query failed: {code}{data}")

        return data

    def get_resolution(self) -> int:
        """Query resolution in nanoliters per step (DR command)."""
        code, data = self._send_and_parse("DR")

        if code.lower() != "dr":
            raise ProtocolError(f"Resolution query failed: {code}{data}")

        try:
            return int(data) if data else 0
        except ValueError as exc:
            raise ProtocolError(f"Invalid resolution response: {data}") from exc


