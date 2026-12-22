# IFIM deployment record · 15 December 2026

All times are Malaysia time (MYT, UTC+8). The MAT-GDT database and raw
serial logs use UTC. See the [December 16 verification](2026-12-16-edge-deployment.md)
for the running versions and open issues after the source cleanup.

**Outcome.** The team completed substrate transfer, water delivery and
powder dispensing. Both monitored reactor runs aborted. The last Dobot
shutdown request failed before the servo-disable command was sent.

## Hosts and software

- On `ifim-linux` (PC 111), the NATS LAN listener added PCs 101, 112 and
  114 to the existing allowlist for PCs 102 and 111.
- The dashboard on port 8770 served the December 15 frontend build.
  The logger can display a full selected run, recover history beyond the
  live buffer, preserve chart endpoints and freeze the range on completion.
- On `ifim-silaserver` (PC 102), the Windows checkout was
  `C:\Users\admin\worksapce\Puda_IFIM`. Both IFIM checkouts were based on
  `6b3c7ae` with uncommitted changes. The commit alone cannot reproduce the deployment.

## Qubot and rLine

| MYT | Observation and change |
| --- | --- |
| 11:04–11:12 | GRBL reported `[MSG:Reset to continue]`. The firmware query then received no response in 15 seconds. The first numbered alarm was unavailable. |
| 11:56 | The first Windows transport repair passed 76 offline tests and a read-only controller check. It preserved pending serial data, bounded writes, separated status frames from acknowledgements and retained the first fault. It removed the automatic retry after an uncertain status reply. |
| 12:24 | The firmware query timed out again with no bytes received. The transport repair alone did not eliminate controller silence. |
| 13:47 | The pipette twice returned `er4` after zeroing. The revised driver waits for repeated ready readings and verifies piston position and error flags. Later zeroing and liquid handling succeeded. |
| 13:48:28, 14:28:40, 15:06:40 | Raw serial records captured three `ALARM:1` events. Last reported positions were machine zero twice and then (1, −1, −1) mm. The 1 mm parking move did not prevent recurrence. |
| 16:09–16:11 | Controller readback changed from the earlier `$21=1` to `$21=0`. Soft limits and homing stayed enabled. The Windows edge started at 16:10:54. Idle telemetry resumed at 16:11:14. |

The driver stopped requiring `21: 1` in `FRAME.required_settings`. That edit
allows either value. It does not write the controller setting. **Physical
hard-limit protection was disabled.** The logs do not establish which
input triggered the alarms or whether the underlying fault was corrected.
The running version included raw serial tracing and the extra parking move.

## Dobot MG400

The Windows edge update introduced TCP keepalive, idle socket recovery,
per-link telemetry, servo-state checks and multi-line alarm parsing.
Uncertain motion and output commands are never replayed automatically.

- The edge started at 15:04:54. Home and feedback succeeded at 16:31.
  The last recorded feedback at 16:32:59 showed the servos enabled.
- The final `robot.py` edit at 16:36 postdated the process start. The file
  on disk allows at least 30 seconds for enable and post-move completion.
  The running process did not verify that final revision.
- At 18:00 the mode query timed out after 10 seconds. The controller
  connection failure remains unexplained. **Servo shutdown is unverified.**
  Treat the arm as potentially energized until independently checked.
  MAT-GDT run `4e7f4b36-c70c-4612-b276-81b387f77c75` records the failed precheck.

## Preparation and powder dispenser

The MAT-GDT protocols covered preflight, loader preparation, substrate
transfer, water transfer, powder dosing and alignment. Dose progress reached
1/2 at 16:50:18 and 2/2 at 16:51:12. The operator confirmed powder in the
intended vessel. The separate device field `cycle_count` remained 1.
Use `completed_cycles` for this request. No mass measurement was established.
Run `81f7d7dc-42ae-4af6-9e63-dee25b15efc4` records the dose.

## Reactor and argon flow

1. Cold checks sometimes approached 20 sccm. Readings around 1.6–1.8 sccm
   persisted with a zero target. The cause remains unknown.
2. The 17:13 run completed heating. During cooldown, measured argon fell
   below 18 sccm at 17:18:47 and reached 11.50 sccm at 17:18:50. The
   emergency-stop request then returned `ESTOP_NOT_SUPPORTED`. The queue
   halted without a hardware stop. The flow decline preceded that request.
3. The Windows reactor edge restarted at 17:49:26 with the SDK `estop`
   handler and partial-failure reporting. The repair preserved Windows
   experiment recording and CSV/PNG export. Immediate stop returned success
   at 17:49:45 and again at 17:50:19.
4. The 17:50 repeat aborted before heating. The first sample about five
   seconds after the 20 sccm command was 1.80 sccm, unchanged from baseline.
   The operator reported 19–20 sccm in manual software. The exact difference
   between manual and automated control remains unverified.

The displayed target is the last acknowledged command. Neither the target
nor a successful stop response verifies physical flow or valve closure.
Keep the next thermal run on hold pending independent isolation and flow checks.

## Evidence on ifim-linux

Paths are relative to `/home/puda/workspace/MAT-GDT/`.

- `puda.db` contains run notes and command responses.
- `reports/qubot-serial-20261215/` contains the initial investigation and
  the later captures `hard-limit-134828.ndjson`, `hard-limit-142840.ndjson`
  and `restart-1456-serial.ndjson`.
- `reports/thermal-demo-20261215T091335Z/summary.json` and
  `reports/thermal-demo-20261215T095015Z/summary.json` record both aborts.
- `reports/gas-failure-diagnosis-20261215/` contains the orchestration
  and MFC source investigations.
