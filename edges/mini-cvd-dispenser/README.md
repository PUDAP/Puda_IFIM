# Mini CVD dispenser PUDA edge

This edge replaces the dispenser SiLA server and talks directly to the USB
serial dispenser using its 5-byte `0xEF ... 0xFE` protocol. No SiLA runtime,
gRPC listener, certificate, or generated feature code is used.

The current IFIM connection is `COM10` at 19200 baud. Copy `.env.example` to
`.env`, configure the NATS URL and local COM port, then run:

```powershell
uv sync
uv run python -X utf8 main.py
```

UTF-8 mode lets the PUDA SDK read the UTF-8 JSON from `tailscale status --json`
on Windows without decoding it using the Windows ANSI code page.

The `status` stream polls every 10 seconds. `get_status` combines two internal
serial queries and returns pause time, vibration level, vibration time, product
type, firmware version, and cycle count. The serial session stays open between
polls. The `connected` field reports whether the serial handle is currently
open, and `last_status` records the last successful status read.

Commands: `dose`, `dose_once`, `set_pause_time`, `set_vibration_level`,
`set_vibration_time`, `get_status`, and `shutdown`. PUDA requires confirmation
for `dose`. `dose_once` runs a single cycle without a PUDA confirmation prompt.
Position a compatible vessel and clear the dispenser head before either command.
