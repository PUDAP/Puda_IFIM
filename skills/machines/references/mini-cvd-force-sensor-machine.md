---
name: mini-cvd-force-sensor-machine
description: Read left and right force, stability, alarms, and error flags.
---

# Mini CVD Force Sensors Machine

Use this reference for `machine_id: "mini_cvd_force_sensor"`.

## Required resources

1. Run `puda machine commands mini_cvd_force_sensor` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `read_force` accepts `LEFT` or `RIGHT`.
- `force_left` and `force_right` publish independent readings every second.

## Status and command example

LEFT is COM7 and RIGHT is COM3. Both use Modbus RTU slave 240. The deployment timeout is 250 ms per side.

```json
{
  "machine_id": "mini_cvd_force_sensor",
  "name": "read_force",
  "params": {
    "side": "LEFT"
  }
}
```

## Rules and restrictions

- Report stability, alarm status, and error flags per side. Use a force unit only when calibration records establish it. An open port alone does not establish a Modbus response.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
