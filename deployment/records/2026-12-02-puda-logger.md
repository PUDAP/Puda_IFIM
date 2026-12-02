# PUDA Logger deployment record

- Date: 2 December 2026 (Singapore)
- Site and host: IFIM, `ifim-linux`
- Source: `PUDAP/puda-logger@a849578cfc33ea7d3e872fb8fdee8c2cab5b83a9`, `influxdb/`
- Topology: one logger replica on the NATS host, writing to InfluxDB 3 Core
  on the same host. Logger connections use loopback on ports 4222 and 8181.
- Scope: repository integration, Docker startup, and ingestion verification.

| Gate | Status | Evidence |
| --- | --- | --- |
| Source/package | Pass | Both Compose stacks validated with example environments. Python and shell syntax checks passed. No nested Git checkout. Local environment files and the admin token JSON are ignored. |
| Docker startup | Pass | The 16:27 SGT Compose rerun confirmed InfluxDB, PUDA Logger, and autoheal healthy. Both initializers exited 0. |
| NATS-to-InfluxDB telemetry | Pass | Authenticated queries returned health and stream rows. The latest stream row at the 16:15 SGT recheck was 16:15:06 SGT. |
| Immediate command logging | Pass (synthetic) | At 16:21 SGT, NATS-to-InfluxDB verification returned both the request and response for probe `logger-check-6664bed85217`. |
| Live command logging | Pass | Read-only dispenser status produced a queued request and successful response. Immediate START and COMPLETE requests and responses were also persisted. |
| Last-value cache | Pass | The recreated initializer registered `telemetry_last` with a 600-second TTL and one value per machine. The cache returned health rows for five machines at 16:24 SGT. |

The linked monorepo page could not be retrieved. The installed PUDA deployment
reference supplied the folder layout, and the public PUDA Logger guide supplied
the backend recommendation.

After preparing the server and logger environments, use the startup commands in
[Shared services](../../services/README.md). Confirm that the logger connects
and that fresh records appear in the database.

If rollback is needed after startup, use `docker compose stop` in the logger
directory, then in the server directory if the database is dedicated to this
deployment. Keep the database volume for inspection or restart.

## Startup attempt

The matching server and logger environments and bootstrap token were generated
locally and verified to be Git-ignored. The environment files are owner-only.
The token file grants read access to the InfluxDB container UID (1500) via ACL.
Both Compose configurations validated with their local environments. The
server startup command failed because the session could not access
`/var/run/docker.sock`. Noninteractive sudo requires a password. The operator later ran the startup commands with interactive sudo.

The privileged startup attempt reported a conflict with an existing container
named `influxdb`. The operator removed the previous container. Both stacks now use IFIM-specific Compose project names and
Compose-generated container names. The startup instructions wait only for the
database before launching the cache initializer and logger. The cache
initializer needs telemetry from the logger before it can finish. The revised
Compose configurations passed validation. Docker socket access still requires
interactive sudo on this host.

## Live verification

After the operator ran the startup commands, InfluxDB returned HTTP 200 on
`127.0.0.1:8181/health`. Authenticated queries confirmed recent health rows and
stream data in `puda`, including Mini CVD force sensor, dispenser, loader,
and Qubot telemetry around 16:13 SGT. The `commands` table had not appeared at
the time of verification. Docker container status was unavailable to this
session because the Docker socket requires elevated privileges.


## Immediate command logging check

At 16:21 SGT, a synthetic immediate request and response were published for
the generated probe ID `logger-check-6664bed85217`, which did not target any
hardware. The `commands` table contained the corresponding `command` row
with status `sent` and the `response` row with status `success`. The two
records remain in the `puda` database. Queued commands and machine-generated
responses were outside this check.

## Last-value cache check

At 16:22 SGT, the authenticated query against `system.last_caches` returned
an empty list. The `last_cache('telemetry', 'telemetry_last')` query returned
HTTP 400 because the cache was missing. The latest health timestamp for the
Dobot MG400 and four Mini CVD machines was 16:22:00 SGT. Inspecting
`influxdb-cache-init` logs requires interactive sudo on `ifim-linux`.

The initializer logs showed that the broad `SHOW TABLES` check matched a table
listing before `telemetry` was ready. InfluxDB returned HTTP 404 when the
initializer attempted cache creation, and the initializer reported success.
The revised script queries `telemetry.machine_id` directly, checks whether
the named cache exists, and exits with an error if cache creation fails.
After recreating the initializer, the cache catalog listed `telemetry_last`
with a 600-second TTL and count 1. At 16:24 SGT the cache returned one fresh
row each for the Dobot MG400, Mini CVD dispenser, loader, Qubot, and force
sensor.

## Live read-only command verification

At 16:26 SGT the live Mini CVD dispenser returned configuration, firmware,
and cycle count in response to `get_status` in run
`5d43d8d9-38b5-4a6f-a364-e97d29402ac0`. InfluxDB contained the queued
request and successful edge response. It also contained both requests and
successful responses for the immediate START and COMPLETE lifecycle commands.
The protocol issued no motion or dispense command. The request and response
timestamps reflect different clocks, so verification matched the run ID and
command name.

## Docker Compose startup rerun

At 16:27 SGT, rerunning Compose startup against the existing deployment on
`ifim-linux` exited successfully. InfluxDB, PUDA Logger, and autoheal were
healthy. The database initializer exited 0. The cache initializer detected the
existing `telemetry_last` cache and exited 0. InfluxDB returned HTTP 200 from
`/health`, the latest stream row was at 16:27:16 SGT, and the cache returned
five machines. The test reused the existing containers, images, and volume.
