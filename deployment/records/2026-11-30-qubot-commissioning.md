# IFIM Mini CVD Qubot commissioning

Deployment record for **2026-11-30 (Singapore time)**. This follows the [November 27 edge commissioning record](2026-11-27-edge-commissioning.md).

## Changes

- The `mini-cvd-qubot` edge on PC 102 uses `qubot-drivers==0.1.2` from PyPI. Its gantry uses `GrblHALController` on COM4 at 115200 baud. Its pipette uses `SatoriusController` with `RLineModel.UL_5_200` on COM8 at 9600 baud. The old `qubot_lib.py` and `pipette_core` were removed.
- Startup checks the GRBL firmware identity and required settings, applies software travel bounds, and verifies the pipette resolution. Gantry homing and pipette zeroing remain explicit, confirmation-gated operations. The edge's `estop` issues a gantry feed hold. The pipette has a separate controller.
- The local `.env` and template select `config/labware-layout.json`. The layout stores calibrated rack origins and fixed waypoints. Separate JSON files under `labware/` store rack-relative well offsets. All 57 taught positions resolve to the original CSV coordinates, and the edge still accepts CSV position files.
- The edge exposes readbacks for the loaded deck, available labware, live XYZ, and configured well coordinates. The taught-position command uses a Z–XY–Z approach after homing. See the [edge file architecture](../../docs/edge-file-architecture.md#mini-cvd-qubot).

## Verification

| Check | Evidence |
| --- | --- |
| Gantry identity and limits | COM4 reported `[VER:1.1h.20190830:CUSTOM]`. GRBL soft limits, hard limits, and homing were enabled. The measured machine-coordinate ranges are X 0 to 175 mm, Y −190 to 0 mm, and Z −125 to 0 mm. |
| Gantry status | The read-only check at 10:21:49 returned `Alarm` and machine position `(0, 0, 0)`. The alarm cause was undetermined, and homing was unverified. |
| Pipette identity and status | COM8 reported model `BRL200-1L` and 500 nL per step, consistent with a Sartorius rLine 5–200 µL module. The read-only check reported status 0 and error flags 0. Pipette zeroing was unverified. |
| Automated checks | Six tests passed with the PyPI package, including exact comparison of all 57 coordinates. Motion and feed hold were tested with mocks. |
| Tip calibration | `Z_ORIGIN = Position(x=0, y=0, z=0)` and `TIP_LENGTH = 97` are recorded constants. The 97 mm value is unverified and currently does not affect motion or taught positions. The legacy SiLA XML describes piston positions in steps and gives no physical tip length. |

## Pending commissioning

- Identify the gantry alarm cause and verify homing, motion, and limit switches on the installed machine.
- Confirm the installed tip part number and measure the effective Z offset before applying a tip-length correction.
- Verify pipette zeroing and liquid handling separately after the operator confirms the work area and fixtures are ready.
- Verify the updated edge registration and telemetry on the deployment NATS broker. The hardware checks for this record used direct, read-only serial queries.

The Qubot source and configuration changes were local at the time of this record.
