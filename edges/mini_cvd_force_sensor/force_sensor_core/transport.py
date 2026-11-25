from __future__ import annotations

from typing import Any

from pymodbus.client import ModbusSerialClient


class ModbusRtuTransport:
    def __init__(
        self,
        port: str,
        baudrate: int,
        bytesize: int,
        parity: str,
        stopbits: int,
        timeout: float,
        slave: int,
    ) -> None:
        self._port = port
        self._baudrate = baudrate
        self._bytesize = bytesize
        self._parity = parity
        self._stopbits = stopbits
        self._timeout = timeout
        self._slave = slave
        self._client: ModbusSerialClient | None = None

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    def connect(self) -> bool:
        if self._client is not None:
            return True

        client = ModbusSerialClient(
            port=self._port,
            baudrate=self._baudrate,
            bytesize=self._bytesize,
            parity=self._parity,
            stopbits=self._stopbits,
            timeout=self._timeout,
        )

        if not client.connect():
            return False

        self._client = client
        return True

    def disconnect(self) -> None:
        if self._client is not None:
            self._client.close()
        self._client = None

    def read_holding_registers(self, address: int, count: int) -> list[int]:
        if self._client is None:
            raise RuntimeError("Modbus transport is not connected")

        response: Any = self._client.read_holding_registers(
            address=address,
            count=count,
            device_id=self._slave,
        )

        if response.isError():
            raise RuntimeError(str(response))

        return list(response.registers)
