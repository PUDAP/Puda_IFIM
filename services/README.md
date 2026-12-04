# Shared services

Add only services used by the IFIM deployment. The standard layout is:

```text
services/
|-- nats/                 # Chosen NATS layout plus JetStream setup
|-- chrony/               # Clock-sync server and client configuration
|-- influxdb/
|   |-- server/           # Database server
|   `-- logger/           # PUDA logger writing to that database
|-- hermes-logger/          # Hermes observer plugin writing to InfluxDB
|-- grafana/
`-- livestream/
```

Each service folder should include a README and a safe `.env.example` containing
placeholders. Keep real `.env` files, tokens, certificates, and private keys out
of Git.

The [InfluxDB stack](influxdb/) includes the database server and the PUDA logger.
Both run on `ifim-linux`, where the logger reaches NATS and InfluxDB over
loopback. From the repository root, configure both stacks using
the [InfluxDB setup guide](influxdb/README.md), then start the server before
building and starting the logger:

```bash
sudo docker compose --project-directory services/influxdb/server up -d --wait influxdb
sudo docker compose --project-directory services/influxdb/server up -d influxdb-cache-init
sudo docker compose --project-directory services/influxdb/logger up -d --build --wait
sudo docker compose --project-directory services/influxdb/logger logs --tail=100 influxdb-logger
```

The cache initializer runs in the background because it needs telemetry from
the logger before it can finish.

Verify a fresh `telemetry_stream` row in the `puda` database after a machine
publishes telemetry. Allow one full aggregation window for a `telemetry`
health row.

Check database readiness with `curl -fsS http://127.0.0.1:8181/health`. In an
authenticated SQL client connected to the `puda` database, check the latest
persisted samples.

```sql
SELECT machine_id, MAX(time) AS latest
FROM telemetry_stream
GROUP BY machine_id
ORDER BY latest DESC;
```

See the [deployment record](../deployment/records/2026-12-02-puda-logger.md)
for verified ingestion and pending checks.

## Hermes logging and Grafana

The [Hermes logger](hermes-logger/) runs inside the Hermes gateway on
`ifim-linux` and writes observer events to `hermes-logs`. The PUDA Logger
writes equipment telemetry and commands to `puda`.

The [Grafana service](grafana/) reads both databases. Open the
[combined IFIM dashboard](http://ifim-linux:3000/d/ifim/ifim) for rolling
chat and tools, the machine and event timeline, driver telemetry, tokens,
and event logs. On a new deployment, start InfluxDB and the PUDA Logger,
enable the Hermes logger, then prepare the Hermes query schema and start
Grafana using its service guide.

See the [Hermes logger record](../deployment/records/2026-12-02-hermes-logger.md)
and [Grafana record](../deployment/records/2026-12-02-grafana.md) for live checks.

## Browser access over Tailscale

| Service | URL | Sign-in |
| --- | --- | --- |
| PUDA Dashboard | `http://ifim-linux:4000/` | Choose **Continue as guest** for passwordless access |
| Hermes Webapp with PUDA Dashboard | `http://ifim-linux:5000/#/puda-overview` | Sign in to Hermes as `ifim`, then choose **Continue as guest** in the PUDA frame if prompted |
| Grafana | `http://ifim-linux:3000/d/ifim/ifim` | Sign in as `IFIM` |

All three routes also accept `ifim-linux.taimen-truck.ts.net` and `100.66.76.12`.
Hermes runs from `main`. In the Agents sidebar, Webapp conversations appear
under **Local chats** and Telegram conversations under **Telegram**.

If the PUDA frame reports an old address, open **Connection**, set the
dashboard address to `http://100.66.76.12:4000`, and select **Save and check**.
Hermes saves this address on the gateway.

See the [Webapp access and Hermes deployment record](../deployment/records/2026-12-04-webapp-access.md)
for proxy mappings and live checks.
