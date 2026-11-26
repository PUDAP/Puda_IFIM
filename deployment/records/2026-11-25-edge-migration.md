# IFIM PUDA edge migration deployment record

- Timestamp UTC: 2026-11-25
- Site tool machine ID: IFIM Mini CVD Dobot MG400 and photoluminescence cell
- Operator: Not assigned
- Source repository ref: `PUDAP/Puda_IFIM` main at initial scaffold
- PUDA edge driver versions: Python SDK `puda>=0.0.21`; edge packages `0.1.0`
- Topology summary: Five Mini CVD edges on PC 102 and two edges on PC 101 for Dobot and photoluminescence
- Change authorization: User requested conversion from SiLA wrappers to direct PUDA edges

## Gate log

| Gate | Status | Evidence | Timestamp |
| --- | --- | --- | --- |
| System model | PASS | Seven edge IDs and their configured hardware owners verified against the repository | 2026-11-25 |
| Host | BLOCKED | Target PCs were not available for command, driver, disk, permission, or clock checks | 2026-11-25 |
| Network and NATS | PARTIAL | Broker and JetStream verified on ifim-linux. PC 102 connected through SSH. The direct LAN listener passed host-side checks and awaits a Windows NATS handshake | 2026-11-26 |
| PUDA | BLOCKED | Local CLI reports `0.0.36`; deployment requires current `0.1.x` CLI | 2026-11-25 |
| Source and package | PASS | All seven locked edge environments ran successfully. 17 tests passed, and all seven entry points and environment templates loaded | 2026-11-25 |
| Edge readiness | PARTIAL | The dispenser registered its NATS subscriptions and published KV state through the tunnel. Direct LAN startup and the other six edges remain pending | 2026-11-26 |
| Controller | PARTIAL | The dispenser returned read-only status on COM10. The other controllers remain pending | 2026-11-26 |
| Machine | NOT_STARTED | No motion, heating, gas, optical, dispensing, or liquid command was attempted | 2026-11-25 |
| Labware | NOT_STARTED | Taught coordinates were preserved but not physically revalidated | 2026-11-25 |
| Secret hygiene | PASS | `.env`, keys, certificates, nested Git metadata, and virtual environments were excluded | 2026-11-25 |

## Actions and actual output

- Inspected the six-page startup and shutdown guide and the supplied SiLA XML definitions.
- Extracted source into an isolated analysis directory while excluding credentials, keys, certificates, `.env`, `.git`, and `.venv` content.
- Imported only non-SiLA hardware layers into the deployment monorepo.
- Created PUDA drivers, environment templates, package metadata, lockfiles, tests, and machine READMEs for six edges.
- `python -m compileall -q edges`: passed.
- Residual runtime search for `sila2`, SiLA server imports, and gRPC imports: no matches.
- `uv lock` with CPython 3.14.6: all six edges resolved successfully.
- `pytest`: one targeted test passed for each of six edges.
- Import smoke: `import driver, main` passed for each edge.
- Replaced the reactor C# REST helper with direct Python AIBUS COM6 and
  MFC/solenoid COM5 protocols; protocol and safety regression tests passed.
- Consolidated left COM7 and right COM3 into `mini_cvd_force_sensor`. Mocked
  tests verified command routing, per-side telemetry, and serial cleanup on
  startup failure. The loader retains COM9.
- Transferred the rLine pipette on COM8 to `mini-cvd-qubot` as its end
  effector. Mocked tests verified that opening the port sends no zero command,
  liquid handling requires explicit zeroing, and shutdown releases both ports.
- Ran `uv run --locked --offline pytest -q` across the current seven edges.
  Results were 17 passing tests: 3 force sensor, 3 Qubot, 7 reactor, and 1
  each for loader, dispenser, Dobot, and photoluminescence. All seven
  `driver` and `main` imports and `.env.example` loads passed.
- No hardware commands were executed.

## 2026-11-26 NATS and dispenser follow-up

- Deployed NATS `2.15.3` on `ifim-linux` as the enabled
  `ifim-nats.service` systemd user service. The JetStream health check
  passed after restart, and all three streams and five KV buckets persisted
  with one replica. The baseline deployment is on `main` at `f1c7cc5`.
- Enabled `ifim-nats-lan.socket` at `192.109.209.111:4222`. It forwards
  connections from PC 102 (`192.109.209.102`) and the Linux host's own LAN
  address to the loopback broker. Verified a JetStream stream lookup via
  the LAN endpoint from Linux and verified that a non-allowlisted source
  received no broker data. Monitoring and MQTT remain on loopback.
- Through the SSH tunnel, Windows startup logs showed core ping, queued
  command, and immediate command subscriptions. The edge published command
  metadata and state to KV. Its last recorded COM10 read returned firmware
  `45` and cycle count `2`. The broker recorded the edge offline at
  14:41:30 Singapore time, before the direct LAN check.
- The locked Python SDK `0.0.23` used Windows `cp1252` decoding for UTF-8
  output from `tailscale status --json`. The documented launch command is
  `uv run python -X utf8 main.py`. Confirm on the next Windows start that
  the traceback is gone.

## PC 102 commissioning checks

| Edge | Read-only evidence to collect |
| --- | --- |
| `mini-cvd-dispenser` | With the SSH tunnel closed and `NATS_SERVERS=nats://192.109.209.111:4222`, confirm TCP reachability, edge subscriptions, and fresh COM10 status on the broker. |
| `mini-cvd-loader` | `get_status` response from the COM9 controller. |
| `mini_cvd_force_sensor` | `read_force` responses for `LEFT` on COM7 and `RIGHT` on COM3, with the matching telemetry streams. |
| `mini-cvd-qubot` | GRBL `get_status` on COM4 and `pipette_status` on COM8 through the same machine ID. Verify tip clearance before separately authorized zeroing. |

## Rollback

If restoring the legacy LoaderForce process, first stop the PUDA loader,
combined force sensor edge, and Qubot edge. Confirm release of COM9, COM7,
COM3, and COM8 before restarting the legacy process.

Stop the PUDA edge, confirm it released its ports, restore the previous host
startup scripts, and restart the original SiLA service for that machine. Do not
run a PUDA edge and its previous SiLA service concurrently against the same
serial port, TCP controller session, or vendor SDK.

## Unresolved risks

- Upgrade and verify the PUDA CLI to current `0.1.x` on both target hosts.
- Verify the dispenser's direct NATS route from PC 102 and establish the
  NATS route for PC 101 before commissioning its edges.
- The dispenser has no hardware `estop` command in the PUDA driver. PUDA
  halts the queue. An active dispense may continue until stopped at the
  equipment.
- Install and verify Windows vendor SDKs and the non-PyPI Thorlabs camera package.
- Revalidate all taught coordinates and active output polarities with the operator.
- Commission read-only status first, one edge at a time, before any physical command.
- Commission direct reactor access on COM6 and COM5 read-only before any
  temperature, gas-flow, valve, or register command.
