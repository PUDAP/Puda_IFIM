# Mini CVD dispenser PUDA edge

This edge replaces the dispenser SiLA server and talks directly to the USB
serial dispenser using its 5-byte `0xEF ... 0xFE` protocol. No SiLA runtime,
gRPC listener, certificate, or generated feature code is used.

The current IFIM connection is `COM10` at 19200 baud. Copy `.env.example` to
`.env`, configure the NATS URL and local COM port, then run:

```powershell
uv sync
uv run python main.py
```

Commands: `dose`, `dose_once`, `set_pause_time`, `set_vibration_level`,
`set_vibration_time`, `get_status`, and `shutdown`. Dosing commands require
operator confirmation through PUDA safety metadata.
