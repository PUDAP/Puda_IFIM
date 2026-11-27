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
- `pipette_status` reports the pipette separately. The driver advertises homing, motion, and pipette commands.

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

- Confirm stage homing and pipette initialization separately. Pipette zeroing can move the plunger and requires an explicit request and tip clearance.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
