---
name: dobot-mg400-machine
description: Inspect robot mode, pose, joints, and controller connectivity.
---

# Dobot MG400 Machine

Use this reference for `machine_id: "dobot-mg400"`.

## Required resources

1. Run `puda machine commands dobot-mg400` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `get_robot_mode` reads the controller mode.
- `read_feedback` and `feedback` telemetry report pose, joints, and robot state.
- The driver advertises initialization, movement, taught positions, and I/O commands.
- By default, startup initializes the robot and completes the taught `Home/A1` move before connecting to NATS. `DOBOT_HOME_ON_STARTUP=false` disables both startup actions.

## Status and command example

PC 101 is the documented host. A different host needs TCP access to all three robot ports. The configured robot is `192.109.209.8` with dashboard TCP 29999, motion TCP 30003, and feedback TCP 30004.

```json
{
  "machine_id": "dobot-mg400",
  "name": "get_robot_mode",
  "params": {}
}
```

## Rules and restrictions

- Use feedback to distinguish NATS reachability from controller connectivity. Check initialization, verified positions, and command safety metadata before planned motion.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
