---
name: mini-cvd-dispenser-machine
description: Inspect dispenser status and generate commands for dosing and vibration settings.
---

# Mini CVD Dispenser Machine

Use this reference for `machine_id: "mini-cvd-dispenser"`.

## Required resources

1. Run `puda machine commands mini-cvd-dispenser` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `get_status` and `status` telemetry report pause time, vibration level and time, product type, firmware version, and cycle count.
- `dose` requires PUDA confirmation. `dose_once` dispenses a single cycle without that prompt. The settings commands adjust pause and vibration.

## Status and command example

COM10 at 19200 baud. Status telemetry publishes every 10 seconds. The serial session persists across normal polls.

```json
{
  "machine_id": "mini-cvd-dispenser",
  "name": "get_status",
  "params": {}
}
```

## Rules and restrictions

- Use fresh telemetry to confirm controller communication when the stored connection flag is older. Confirm the vessel and clearance requirements before dosing. Report `cycle_count` as the device's reported count.
- Use `dose_progress` for the current request's confirmed cycle count. If a dose fails or is unverified, check the dispensed amount before repeating it.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
