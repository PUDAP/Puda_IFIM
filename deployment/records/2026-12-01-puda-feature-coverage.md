# PUDA Edge feature coverage and deployment update

Deployment record for **2026-12-01 (Singapore time)**. This follows the
[November 30 Qubot commissioning record](2026-11-30-qubot-commissioning.md).

## Changes

- GitHub `main` includes commit
  [`fcd9f6c`](https://github.com/PUDAP/Puda_IFIM/commit/fcd9f6c6ad891c24471a55875871b6406864d480).
  It expands Dobot, loader, force-sensor, dispenser, and reactor PUDA coverage.
- The loader launcher supports loader-only and combined startup. The local
  loader `.env` sets `ENABLE_FORCE_SENSORS=false`, so the launcher opens
  COM9 and the standalone force-sensor edge can own COM7 and COM3.
  Combined mode publishes both machine IDs and supplies the local force
  readings required by `move_until_force`.
  See the [loader deployment instructions](../../edges/mini-cvd-loader/README.md).
- The photoluminescence driver adds camera-only SDK disposal and
  exposes ROI, black level, hot-pixel threshold, polling timeout, camera status
  LED, output color space, and RGB white balance through `camera_capture`.

- The reactor driver ends temperature recipes with a controller STOP
  instruction for passive cooldown. PUDA filters AL1 during confirmed
  passive cooldown above 25 ?C after a driver-started recipe.

## Verification

| Check | Evidence |
| --- | --- |
| Feature audit | Compared 22 supplied definitions with all seven PUDA drivers and their launch paths. Dobot, dispenser, force sensors, and loader have functional coverage in code. Dispenser publishes dose progress through telemetry. |
| Combined launcher | A simulated launch checked both machine IDs, shared sensor instances, duplicate-port rejection, and cleanup. Eleven loader, force-sensor, and reactor tests passed after the launcher update. |
| Loader-only launcher | The loader test passed. Mocked startup checks confirmed that loader-only mode starts one runner and skips force-sensor initialization, and that combined mode starts both runners. |
| Photoluminescence | The driver test passed. Mocked checks verified PUDA command registration, capture-option forwarding, existing defaults, and camera SDK disposal. |
| Target-host rollout | Live startup with the updated loader launcher on PC 102 and camera validation on PC 101 remain unverified. |

### Reactor live validation

The updated reactor edge restarted at 17:59 SGT and resumed telemetry.
Zone A started at 18:00:08 SGT with a 1-minute ramp to 35 ?C and a 1-minute
hold. Two-second telemetry showed the controller setpoint reach 35.0 ?C at
18:01:08 and the measured temperature reach 35.0 ?C at 18:01:52.

At 18:02:12 the controller reported STOP and zero heater output. The actual
temperature was 35.1 ?C and the displayed setpoint had returned to 25.0 ?C.
The submitted program contained only the two 35 ?C steps. At 18:03:42
Zone A had passively cooled to 29.4 ?C, while Zone B read 24.6 ?C.

All eight reactor tests passed, including the AL1 filter test. Live telemetry
showed AL1 clear in PUDA, and the raw controller AL1 bit was not independently
captured during cooldown.

## Open items

- Verify loader status and both standalone force readings over NATS on PC 102. Verify combined mode before commissioning force-controlled motion on the installed loader.
- Verify camera capture with the new options and SDK disposal followed by reconnection on PC 101.
- Qubot and pipette still have feature gaps in connection lifecycle, gantry overrides and settings, and pipette motion and service commands.
- Reactor `restore_normal_control` reports unsupported because the deployed upstream solenoids are on/off devices.
