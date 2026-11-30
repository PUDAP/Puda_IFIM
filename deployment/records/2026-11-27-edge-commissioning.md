# IFIM Mini CVD edge commissioning

Deployment date **2026-11-27 (Singapore time)**. This record follows the [initial edge migration and NATS deployment](2026-11-25-edge-migration.md).

## Deployment changes

- The five Mini CVD edges on PC 102 are configured locally to use `nats://192.109.209.111:4222`. Fresh telemetry from the dispenser, loader, and both force sensors verified the direct LAN route from Windows to the broker.
- All seven PUDA edge launchers enable Python UTF-8 mode automatically on Windows when needed. This addresses the PUDA SDK's decoding of Tailscale discovery output. Launcher behavior was checked for all seven edges. The loader fix is on GitHub `main` at `55e0df6`, and the remaining edge startup and serial changes are at `35125e8`. All 17 automated edge tests passed before the latter commit.
- The dispenser retains its `dispenser_core` package. Its service now keeps COM10 open across successful commands and 10-second status polls. The existing test and a simulated serial connection check passed. Live telemetry verified status reads.
- The force sensor Modbus response timeout was increased from 50 ms to 250 ms per side in the local configuration and template. Both sensors completed 12 consecutive live snapshots each while polled concurrently. The force sensor launcher now shows INFO startup logs, and its three automated tests passed.
- Added native Windows batch launchers named for each machine ID at `f709fb9`. The reactor launcher pauses on a startup error so the traceback stays visible.
- Added the [IFIM machine skill](../../skills/machines/SKILL.md) and seven individual machine references at `e445dcd`. The index routes agents to the appropriate reference, and the reference examples were checked against driver command signatures. The [skills README](../../skills/README.md) describes installation. Agent-side installation has not been verified.
- Created local, Git-ignored `.env` files for Dobot MG400 and photoluminescence using the IFIM broker address. Both configurations loaded on PC 102. The instruments are assigned to PC 101, where hardware access and the NATS route remain to be verified.
- Started Docker Desktop on PC 102 and verified its Linux engine. The engine had no USB serial devices and `usbipd-win` was absent. The four proposed edge containers remain pending USB passthrough. The reactor also needs both adapters detected by Windows.

## Read-only commissioning evidence

| Edge | Result | Evidence |
| --- | --- | --- |
| `mini-cvd-loader` | Verified | At 09:41:01, COM9 telemetry reported `Idle`, machine position `(0.000, 0.000, 0.000)`, and active Y input. The published edge state showed no axes marked as homed. |
| `mini-cvd-dispenser` | Verified | At 13:48:07, fresh COM10 telemetry reported firmware `45`, cycle count `2`, pause `0 s`, vibration level `2`, and vibration duration `2 s`. An earlier state snapshot at 13:36:07 reported `connected: false`. The later telemetry confirms serial communication at the time of the read. |
| `mini_cvd_force_sensor` | Verified | At 09:58:24, LEFT on COM7 reported `-77.0` and RIGHT on COM3 reported `1146.0`. Both were stable with zero alarm status and zero error flags. The payload does not specify a force unit. |
| `mini-cvd-reactor` | Blocked | Windows reported `FileNotFoundError` opening AIBUS COM6. COM6 and MFC/solenoid COM5 appeared as historical USB serial devices and remained absent from the active port list after a hardware rescan. |
| `mini-cvd-qubot` | Pending | Live GRBL and pipette status remain to be verified. |
| `dobot-mg400` | Pending on PC 101 | From PC 102, startup timed out on dashboard TCP 29999. Connection probes to `192.109.209.8` on TCP 29999, 30003, and 30004 all timed out. |
| `photoluminescence` | NATS verified on PC 102 | At 10:09:45, telemetry reported that the Kinesis assembly, AvaSpec DLL or dependency, and Thorlabs TSI Python SDK could not be loaded. The LED, shutter, and LAC handles were unopened in the stored state. Hardware commissioning remains pending on PC 101. |

Reactor commissioning can resume once Windows detects both adapters and their port assignments are confirmed. The dispenser and force sensor drivers reported that PUDA emergency stop halts the command queue. They expose no hardware emergency-stop command. Today's recorded hardware checks were read-only.
