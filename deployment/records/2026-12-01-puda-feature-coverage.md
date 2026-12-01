# PUDA Edge feature coverage and deployment update

Deployment record for **2026-12-01 (Singapore time)**. This follows the
[November 30 Qubot commissioning record](2026-11-30-qubot-commissioning.md).

## Changes

- GitHub `main` includes commit
  [`fcd9f6c`](https://github.com/PUDAP/Puda_IFIM/commit/fcd9f6c6ad891c24471a55875871b6406864d480).
  It expands Dobot, loader, force-sensor, dispenser, and reactor PUDA coverage.
- PC 102 has a combined launcher for `mini-cvd-loader` and
  `mini_cvd_force_sensor`. One process is configured to own COM9, COM7, and
  COM3 while publishing both machine IDs. The loader uses local force readings
  for `move_until_force`. Follow the [loader deployment instructions](../../edges/mini-cvd-loader/README.md)
  for the two configuration files and serial-port handover.
- The photoluminescence driver adds camera-only SDK disposal and
  exposes ROI, black level, hot-pixel threshold, polling timeout, camera status
  LED, output color space, and RGB white balance through `camera_capture`.

## Verification

| Check | Evidence |
| --- | --- |
| Feature audit | Compared 22 supplied definitions with all seven PUDA drivers and their launch paths. Dobot, dispenser, force sensors, and loader have functional coverage in code. Dispenser publishes dose progress through telemetry. |
| Combined launcher | A simulated launch checked both machine IDs, shared sensor instances, duplicate-port rejection, and cleanup. Eleven loader, force-sensor, and reactor tests passed after the launcher update. |
| Photoluminescence | The driver test passed. Mocked checks verified PUDA command registration, capture-option forwarding, existing defaults, and camera SDK disposal. |
| Target-host rollout | PC 102 combined launcher and PC 101 camera changes remain unverified on the target hosts. No live NATS or hardware checks were performed for this record. |

## Open items

- Verify both machine IDs, loader status, and both force readings over NATS on PC 102. Commission force-controlled motion on the installed loader.
- Verify camera capture with the new options and SDK disposal followed by reconnection on PC 101.
- Qubot and pipette still have feature gaps in connection lifecycle, gantry overrides and settings, and pipette motion and service commands.
- Reactor `restore_normal_control` reports unsupported because the deployed upstream solenoids are on/off devices.
