# Qubot and Dobot deployment · 21 December 2026

On Windows edge host `ifim-silaserver` (PC 102), the Qubot ran the revised GRBL
transport and completed a tip-handling sequence. The Dobot transferred an
object from CVD/A1 to Wafer/A1 using controller **DO1**. Both edges answered
PUDA discovery as idle at 11:10 SGT. Times below are Singapore time (UTC+8).

In the afternoon, the Dobot reconnected at `192.109.209.110` and the Qubot recovered from another COM4 timeout after an explicit reconnect. The synthesis and transfer runs finished with the sample at PL/A1 and the Dobot at Home/A1. [December 21 deployment and handoff](2026-12-21-edge-deployment.md)

## Qubot gantry and rLine pipette

The replacement process started at 10:43:56 and registered with PUDA at
10:44:00. Automatic homing, rapid override and pipette zeroing were disabled
for this launch. The gantry on COM4 reported Idle at (3, −3, −3) mm, and the
pipette connected on COM8. Homing and zeroing were issued separately.

| SGT | Verified operation | PUDA run ID |
| --- | --- | --- |
| 10:46:30–10:46:36 | Gantry homed at (0, 0, 0) mm with clear inputs. The pipette zeroed, returned to piston position 30 steps, and reported ready with zero errors. | `a97f555c-e293-4a6a-bedd-0fb9f702b43d` |
| 10:50:42 | Tiprack/A1 reached at (29, −53, −116) mm. The operator confirmed the tip was seated. | `0acd0a03-a6b7-4196-a20a-3e8af2fefc22` |
| 10:51:21–10:51:50 | Tiprack/A1E reached at (29, −53, −100) mm. The pipette acknowledged one eject and reported ready with zero errors. The gantry then homed at machine zero. Physical tip release was unverified. | `08386f25-ce20-4057-9b7e-0fa3aa0e06b0` |

The deployed transport preserves the first serial fault. An explicit disconnect
can close a faulted port. A supervised reset waits for the firmware banner and
fresh stationary status with clear inputs before sending the unlock. These two
recovery paths were tested with simulated faults. The December 15 timeout's
physical cause remains unresolved. The last recorded hard-limit readback on
December 16 was `$21=0`. Startup accepts either value of this setting.
[Qubot serial behavior and controller settings](../../edges/mini-cvd-qubot/README.md#gantry-serial-behavior)

## Dobot MG400

The connection-only launcher restarted at 10:54:35 with
`DOBOT_HOME_ON_STARTUP=false`. Fresh feedback showed all three links
(dashboard, motion and feedback) connected, servos disabled and zero
controller errors. The subsequent home command used User 0, Tool 0 and a
10% speed factor.

| SGT | Verified operation | PUDA run ID |
| --- | --- | --- |
| 10:55:56 | Servo initialization and Home/A1 completed. Feedback confirmed (270, −6, 112) mm and R ≈ 0°. | `85789644-51b8-4ac1-830a-49a0affdc996` |
| 11:04:37 | CVD/A1 pose verified. The controller acknowledged `DOExecute(1,1)`. The operator confirmed the object was held before transfer. | `a5eecc1f-b66e-4122-b410-f600d4c6c5aa` |
| 11:05:42 | Wafer/A1 pose verified. The controller acknowledged `DOExecute(1,0)`. The operator confirmed placement and release before homing. | `f3578eb9-6cbc-4219-99c2-9b19b8d8439e` |
| 11:06:10 | Home/A1 complete, arm idle, servos enabled, zero reported errors. | `217e1aad-e60a-49e5-8cbf-778149b4e28d` |

**Wiring and rollout.** The operator verified that the installed gripper uses
**controller DO1**, high to grip and low to release. The transfer used
`go_to_configured_position` and `set_digital_output(index=1, immediate=True)`
with the appropriate level at each pose. The source also includes new
`pick_up` and `place` commands for **tool-connector output 1**. Those commands
were absent from the 10:54 command catalog. The edge advertised both commands
after restarting at 15:13.
They address a separate terminal. The transfer verifies the controller DO1 path
only.

## Verification evidence

The Windows offline suites passed **122 Qubot tests** and **57 Dobot tests**
with each edge's virtual environment (`python -m pytest -q`). The Dobot
tests cover arrival before tool actuation and failure handling for the new
commands. Local edge logs are `edges/mini-cvd-qubot/logs/restart-20261221-024353.log`
and `edges/dobot-mg400/dobot-connection-only.log`. The run IDs above identify
the corresponding PUDA command records.
