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

- `get_status` and `status` telemetry report GRBL state. The `position` stream reports live machine XYZ in millimetres when available.
- Gantry commands cover connection, idle waits, motion, overrides, and settings. Point-to-point X/Y travel uses a default Z clearance of -10 mm.
- `feed_override_adjust` and `spindle_override_adjust` accept signed whole percentage points. Each has a separate reset command.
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

- Check stage homing and pipette initialization separately. Clear the gantry travel area before homing and remove the tip before zeroing, including when these actions are enabled at startup. PUDA issues no confirmation prompt for `pipette_initialize_zero`.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
