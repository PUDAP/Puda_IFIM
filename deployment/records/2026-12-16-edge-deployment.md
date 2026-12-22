# IFIM deployment record · 16 December 2026

Status at 11:22 Malaysia time (MYT, UTC+8). See the
[December 15 deployment and incidents](2026-12-15-edge-deployment.md).

**The December 16 Qubot refactor is on disk on both PCs. The running
Windows process still uses December 15 code.** No driver restart, motion,
homing or configuration write was performed during this review.

## Live verification

NATS and JetStream passed the health check on `ifim-linux`. Seven edges
responded to discovery. Controller readiness was assessed separately.

| Equipment | Verified evidence | Remaining work |
| --- | --- | --- |
| Qubot | The process started December 15 at 16:10:54. Two read-only queries succeeded today. | Verify the refactored version after a separately supervised restart. Hard limits remain disabled. |
| Dobot | The edge responded. The last stored machine state was `error` with all three controller links down. No fresh robot feedback was observed. | Independently verify servo state and restore controller communication. The final timeout edit postdates the running process. |
| Reactor | The edge reported connected buses. Yesterday's repaired stop handler returned success twice. | Physical gas isolation and the cause of the flow discrepancy remain unverified. Preserve Windows-only recording and export code during synchronization. |
| Dispenser | The last dose still reported 2/2 completed cycles. | The separate raw count of 1 does not invalidate the completed request. |

### Qubot controller checks on PC 102

Both checks used the running edge and MAT-GDT protocol
`420946f7-ede1-4bd7-9598-5373860c057d`. START and COMPLETE succeeded.

| MYT | Read-only step | Controller result | Run ID |
| --- | --- | --- | --- |
| 10:41 | 3 · `get_settings` | `$20=1`, `$21=0`, `$22=1` | `dff8607f-594a-49bb-9037-3b623e964c4a` |
| 11:20 | 2 · `get_build_info` | `[VER:1.1h.20190830:CUSTOM]` followed by `ok` | `24fefe61-dda1-40fa-935b-f39642719003` |

From December 15 at 16:11:14 through December 16 at 11:20:27, InfluxDB
recorded 34,416 Qubot status samples. All reported Idle, with no recorded
status errors. The previously failing firmware query succeeded. This
observation covers the older process only. The original trigger remains
unproven, and software travel checks cannot replace physical limit switches.

## Qubot source changes on both hosts

1. Removed the extra 1 mm parking move after homing. The revised driver
   verifies idle at machine zero with clear inputs. Taught Home/A1 remains
   a separate destination at (3, −3, −3) mm.
2. Moved GRBL communication from [driver.py](../../edges/mini-cvd-qubot/driver.py)
   to [grbl_transport.py](../../edges/mini-cvd-qubot/grbl_transport.py).
   The final revision delegates transactions and normal line formatting to
   `qubot-drivers==0.1.2`. It preserves one-byte status queries, bounded
   writes, separate status and acknowledgement handling and first-fault reporting.
3. Removed `serial_trace.py` and `stationary_monitor.py` from both checkouts.
   Existing logs were preserved. The older process can still write raw traces.
4. Retained pipette readiness checks and controller-managed hard limits.
   Startup accepts either value of `$21` and leaves it unchanged. See the
   [Qubot settings and serial behavior](../../edges/mini-cvd-qubot/README.md).

### Offline acceptance and rollout status

The final suite passed **111 tests** on Linux, in Windows staging and in
the Windows edge directory. Coverage includes silent firmware queries,
late replies, failed writes, alarms and preservation of controller settings.
A simulated write failure showed that the package could report a later
timeout. The adapter surfaced the original write error. This does not
establish the cause of the December 15 incident.

Both checkouts were based on `6b3c7ae`. The uncommitted files matched by
SHA-256. Include the new transport module and its tests in any release.

| File under `edges/mini-cvd-qubot/` | SHA-256 |
| --- | --- |
| `driver.py` | `022b4c205560224b3c9d28f0da05e92f93dedb8c8efcceb86a70345e5ef472f8` |
| `grbl_transport.py` | `13427cb850870f0e3185a9432e84ad18c091d6554632765ce4e9750bf6e3d375` |

The Windows backup immediately before the final package change is
`C:\Users\admin\worksapce\archive\qubot-before-package-PlOwghcT`. It contains
an intermediate refactor, not the full December 15 running version.

Before any restart, review startup flags with the operator because automatic
homing or pipette zeroing can move equipment. After an authorized restart,
record the new process start, verify settings and firmware through the
owning edge, and check fresh telemetry before claiming live acceptance.
