---
name: mini-cvd-qubot-machine
description: Inspect the Qubot GRBL stage and integrated rLine pipette, or generate their PUDA commands.
---

# Mini CVD Qubot Machine

Use this reference for `machine_id: "mini-cvd-qubot"`.

## Required resources

1. Run `puda machine commands mini-cvd-qubot` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `get_status` and `status` telemetry report GRBL state.
- Gantry commands cover connection, idle waits, motion, overrides, and settings. Point-to-point X/Y travel uses a default Z clearance of -10 mm.
- `pipette_status` reports the pipette separately. The driver also exposes pipette connection, piston position, tip ejection, blowout, speed, and error commands.

## Status and command example

The GRBL stage uses COM4 and the rLine pipette uses COM8. The status stream publishes every 2 seconds.

```json
{
  "machine_id": "mini-cvd-qubot",
  "name": "pipette_status",
  "params": {}
}
```

## Rules and restrictions

- Confirm stage homing and pipette initialization separately. Before restarting with automatic homing and zeroing enabled, clear the gantry travel area and remove the pipette tip. Manual zeroing requires operator confirmation.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
