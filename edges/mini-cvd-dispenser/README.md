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

The status poll opens COM10, reads two status frames, and closes the port
every 10 seconds. The `connected` field reports whether the serial handle is
currently open. A populated `last_status` reports the last successful poll.

Commands: `dose`, `dose_once`, `set_pause_time`, `set_vibration_level`,
`set_vibration_time`, `get_status`, and `shutdown`. Dosing commands require
operator confirmation through PUDA safety metadata.
