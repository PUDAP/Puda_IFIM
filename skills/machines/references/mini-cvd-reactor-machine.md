---
name: mini-cvd-reactor-machine
description: Inspect reactor health, temperatures, and gas flow, and diagnose missing serial links.
---

# Mini CVD Reactor Machine

Use this reference for `machine_id: "mini-cvd-reactor"`.

## Required resources

1. Run `puda machine commands mini-cvd-reactor` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `health` and `health` telemetry report controller readiness.
- `get_zone_status` and `get_heating_status` report temperature controller state. The `temperature` stream publishes zone readings.
- `get_channel_status` and the `gas_flow` stream report channel readings.

## Status and command example

AIBUS temperature controllers use COM6. The MFC and solenoid bus uses COM5. Health publishes every 5 seconds, and temperature and gas flow every 2 seconds. A sample may omit failed channels or zones.

```json
{
  "machine_id": "mini-cvd-reactor",
  "name": "health",
  "params": {}
}
```

## Rules and restrictions

- A status request uses the running edge because reactor startup switches MFCs to digital control. Use identifiers from deployed configuration. Report a missing adapter by bus.
- `start_heating` requires PUDA confirmation. `set_flow_rate`, `open_valve`, `set_zone_temperature`, and `set_register` run without that prompt. Raw register writes require `REACTOR_ALLOW_RAW_REGISTER_WRITE=true`.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
