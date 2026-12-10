---
name: mini-cvd-loader-machine
description: Inspect loader state, machine coordinates, and homing, or generate loader motion commands.
---

# Mini CVD Loader Machine

Use this reference for `machine_id: "mini-cvd-loader"`.

## Required resources

1. Run `puda machine commands mini-cvd-loader` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `get_status` and the `loader` stream report controller state and any coordinates or input pins returned by GRBL. `MPos` gives machine coordinates and `WPos` gives work coordinates.
- The driver advertises homing, axis movement, and configured-position commands.

## Status and command example

The controller uses COM9. Telemetry publishes every 2 seconds. `homed_axes` is reported separately in machine state. The `home` command reports `POWDER` (Y) as skipped.

```json
{
  "machine_id": "mini-cvd-loader",
  "name": "get_status",
  "params": {}
}
```

## Rules and restrictions

- Verify the requested axis and its homing status before motion. Resolve taught positions through the loaded positions table. An idle controller or a zero coordinate does not establish homing.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
