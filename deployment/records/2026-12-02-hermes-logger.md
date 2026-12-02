# IFIM Hermes logger deployment

- Date: 2 December 2026 (SGT)
- Host: `ifim-linux`
- Source: `PUDAP/hermes-logger@044d7fe3ccd645497b55dccdd230ba533531a416`
- Topology: Hermes observer plugin linked from `services/hermes-logger`,
  writing to `hermes-logs` on the existing local InfluxDB 3 server.

| Check | Result | Evidence |
| --- | --- | --- |
| Package | Pass | Upstream tests reported 4 passed. Plugin Doctor registered 15 hooks. |
| Database path | Pass | Authenticated SQL returned prompt and response events from both Hermes CLI and Telegram. |
| Gateway activation | Pass | The plugin is enabled. After the dependency fix, the gateway restarted and reconnected to Telegram. |

The deployment uses the existing InfluxDB token in an owner-only,
Git-ignored service `.env`. The initial smoke test used a synthetic
session event to verify the database path before the live checks below.

Disable collection with `hermes plugins disable hermes-logger`.

## Live ingestion recovery

The gateway had loaded the observer hooks, but real turns failed because its
managed runtime could not import `influxdb_client`. The earlier synthetic
test used the base Python, which had the SDK installed. Declaring the
dependencies in `plugin.yaml` let Hermes install them into its managed
runtime. The gateway was restarted and reconnected to Telegram.

A real Hermes CLI turn then produced session start and end events, prompt
and response events, and API start and end events in `hermes-logs`.
Grafana returned both chat messages and one per-call token datapoint
with a reported total of 13,326 tokens.

A follow-up SQL check grouped chat events by platform and confirmed one
completed CLI turn and one completed Telegram turn in the database.
