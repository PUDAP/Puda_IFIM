import logging
import re
import time
from typing import Optional

import serial


logger = logging.getLogger(__name__)


class SC30Shutter:
    MODE_MANUAL = 0
    MODE_EXTERNAL = 1
    MODE_INTERNAL = 2
    MODE_TRIGGERED = 3

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        timeout: float = 1.0,
        write_timeout: float = 1.0,
        terminator: str = "\r\n",
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.terminator = terminator
        self.ser: Optional[serial.Serial] = None

    # ========================
    # Connection
    # ========================
    def connect(self) -> None:
        if self.ser and self.ser.is_open:
            logger.debug("Serial port already open: %s", self.port)
            return

        logger.info("Opening serial port %s at %d baud", self.port, self.baudrate)
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout,
            write_timeout=self.write_timeout,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )

        self.ser.reset_input_buffer()
        self.ser.reset_output_buffer()

        # Wake device
        self.ser.write(self.terminator.encode("ascii"))
        time.sleep(0.1)
        wake = self.read_all()
        wake_clean = self._clean_response(wake)
        if wake_clean and wake_clean != "OK":
            logger.debug("Wake response: %s", wake_clean)

    def close(self) -> None:
        if self.ser and self.ser.is_open:
            logger.info("Closing serial port %s", self.port)
            self.ser.close()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    # ========================
    # Low-level I/O
    # ========================
    def read_all(self) -> str:
        if not self.ser or not self.ser.is_open:
            raise RuntimeError("Serial port is not open")

        time.sleep(0.05)
        data = self.ser.read_all()
        decoded = data.decode(errors="replace")

        # Only log meaningful raw responses
        if decoded.strip() and decoded.strip() != ">":
            logger.debug("Received raw: %r", decoded)

        return decoded

    def _clean_response(self, response: str) -> str:
        if not response:
            return ""

        cleaned = (
            response.replace("\r", "")
            .replace("\n", "")
            .strip()
        )

        # Only prompt → OK
        if cleaned == ">":
            return "OK"

        # Remove trailing prompt
        if cleaned.endswith(">"):
            cleaned = cleaned[:-1].strip()

        return cleaned

    def send(self, command: str, delay: float = 0.1) -> str:
        if not self.ser or not self.ser.is_open:
            raise RuntimeError("Serial port is not open")

        self.ser.reset_input_buffer()
        msg = command.strip() + self.terminator

        logger.debug("Sending command: %s", command)
        self.ser.write(msg.encode("ascii"))
        self.ser.flush()
        time.sleep(delay)

        raw = self.read_all()
        cleaned = self._clean_response(raw)

        logger.debug(
            "Command response for %s: raw=%r cleaned=%r",
            command,
            raw,
            cleaned,
        )

        if "UNKNOWN COMMAND" in cleaned.upper():
            raise RuntimeError(f"Device error for '{command}': {cleaned}")

        return cleaned

    # ========================
    # High-level commands
    # ========================
    def identify(self) -> str:
        return self.send("ID?")

    def get_mode(self) -> str:
        return self.send("mode?")

    def set_mode(self, mode: int) -> str:
        if mode not in (0, 1, 2, 3):
            raise ValueError("mode must be 0, 1, 2, or 3")
        return self.send(f"mode={mode}")

    def unlock(self) -> str:
        return self.send("unlocked=1")

    def lock(self) -> str:
        return self.send("unlocked=0")

    def enable_channel(self, channel: int, enabled: bool = True) -> str:
        self._check_channel(channel)
        value = 1 if enabled else 0
        return self.send(f"enable{channel}={value}")

    def software_trigger(self, channel: int, to_open: bool) -> str:
        self._check_channel(channel)
        return self.send(f"swtrig{channel}={int(to_open)}")

    def get_shutter_state_raw(self, channel: int) -> str:
        self._check_channel(channel)
        return self.send(f"shutterstate{channel}?")

    def get_shutter_state(self, channel: int) -> int:
        raw = self.get_shutter_state_raw(channel)
        value = self._parse_numeric_response(raw, f"SHUTTERSTATE{channel}")
        if value not in (0, 1):
            raise RuntimeError(f"Unexpected shutter state value: {value!r} from {raw!r}")
        return value

    def is_open(self, channel: int) -> bool:
        return self.get_shutter_state(channel) == 1

    # ========================
    # High-level workflows
    # ========================
    def prepare_manual_control(self, channel: int) -> None:
        self._check_channel(channel)
        logger.info("Preparing CH%d for manual control", channel)

        logger.info("Set manual mode: %s", self.set_mode(self.MODE_MANUAL))
        logger.info("Unlock: %s", self.unlock())
        logger.info("Enable CH%d: %s", channel, self.enable_channel(channel, True))

    def open_shutter(self, channel: int, timeout: float = 2.0) -> bool:
        self._check_channel(channel)
        self.prepare_manual_control(channel)

        if self.is_open(channel):
            logger.info("CH%d already open", channel)
            return True

        logger.info("Opening CH%d", channel)
        logger.info("Software trigger CH%d: %s", channel, self.software_trigger(channel, True))
        return self._wait_for_state(channel, expected_open=True, timeout=timeout)

    def close_shutter(self, channel: int, timeout: float = 2.0) -> bool:
        self._check_channel(channel)
        self.prepare_manual_control(channel)

        if not self.is_open(channel):
            logger.info("CH%d already closed", channel)
            return True

        logger.info("Closing CH%d", channel)
        logger.info("Software trigger CH%d: %s", channel, self.software_trigger(channel, False))
        return self._wait_for_state(channel, expected_open=False, timeout=timeout)

    # ========================
    # Helpers
    # ========================
    def _wait_for_state(self, channel: int, expected_open: bool, timeout: float) -> bool:
        deadline = time.time() + timeout

        while time.time() < deadline:
            try:
                if self.is_open(channel) == expected_open:
                    logger.info(
                        "CH%d reached expected state: %s",
                        channel,
                        "open" if expected_open else "closed",
                    )
                    return True
            except Exception as exc:
                logger.debug("State polling error on CH%d: %s", channel, exc)

            time.sleep(0.1)

        final_state = self.get_shutter_state_raw(channel)
        logger.warning(
            "Timeout waiting for CH%d to become %s. Final state: %s",
            channel,
            "open" if expected_open else "closed",
            final_state,
        )
        return False

    @staticmethod
    def _parse_numeric_response(response: str, keyword: str) -> int:
        cleaned = response.strip()

        pattern = rf"{re.escape(keyword)}\?\s+(-?\d+)"
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if match:
            return int(match.group(1))

        numbers = re.findall(r"-?\d+", cleaned)
        if numbers:
            return int(numbers[-1])

        raise RuntimeError(f"Could not parse numeric response from {response!r}")

    @staticmethod
    def _check_channel(channel: int) -> None:
        if channel not in (1, 2):
            raise ValueError("channel must be 1 or 2")


def open_sc30(port: str, shutter_cls=SC30Shutter) -> tuple[SC30Shutter, str]:
    """Connect and identify; close the port if init fails after connect()."""
    shutter = shutter_cls(port)
    try:
        shutter.connect()
        device_id = shutter.identify()
        return shutter, device_id
    except Exception:
        try:
            shutter.close()
        except Exception:
            logger.exception("Error closing SC30 after failed init on %s", port)
        raise


# ========================
# Main
# ========================
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )

    from config import SC30_SHUTTER_PORT

    PORT = SC30_SHUTTER_PORT

    with SC30Shutter(PORT) as shutter:
        logger.info("Device ID: %s", shutter.identify())
        # Close and open shutter test
        logger.info("Starting open/close test on CH%d", 2)

        opened = shutter.open_shutter(2)
        logger.info("Open result for CH%d: %s", 2, opened)

        time.sleep(0.5)

        closed = shutter.close_shutter(2)
        logger.info("Close result for CH%d: %s", 2, closed)
        logger.info("Done")

