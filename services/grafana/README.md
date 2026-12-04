# IFIM Grafana

Grafana provisions one IFIM dashboard. It reads equipment telemetry and
commands for seven IFIM machine IDs from `puda` and Hermes observer events
from `hermes-logs` using InfluxDB 3 SQL.

On `ifim-linux`, prepare the local environment on first install:

```bash
cd services/grafana
install -m 600 .env.example .env
```

Set `GRAFANA_ADMIN_PASSWORD` and `INFLUXDB_TOKEN` in `.env`. Use an
InfluxDB token that can query both databases. The Grafana admin
password is applied when its persistent volume is first initialized.

```bash
sudo docker compose up -d --wait
curl -fsS http://127.0.0.1:3000/api/health
```

From a Tailscale client, open `http://ifim-linux:3000/d/ifim/ifim` and sign
in as `IFIM`. The loopback URL on `ifim-linux` is
`http://127.0.0.1:3000/d/ifim/ifim`.

To reset the existing account, run the following from this directory using
an account with Docker access through sudo. The CLI prompts for the new
password on standard input.

```bash
sudo docker compose exec grafana grafana cli \
  --homepath /usr/share/grafana --config /etc/grafana/grafana.ini \
  admin reset-admin-password --password-from-stdin
```

Update the local `.env` separately if a future fresh deployment should use
the same password.

The service uses Linux host networking to reach InfluxDB on loopback.
Grafana itself also listens on loopback by default. Its settings persist
in the Compose named volume. Run `sudo docker compose stop` to stop it
while retaining Grafana data.

Template source: [PUDAP/puda-grafana at aca6929](https://github.com/PUDAP/puda-grafana/tree/aca692983f1d522afb05e96c360e60dd7478b60b).

## Dashboard layout

Open the [IFIM dashboard](http://127.0.0.1:3000/d/ifim/ifim) to see
the BEARS First layout adapted to IFIM. The chat and tool/action cards scroll
independently, newest first. The machine and event timeline links to event
details, followed by driver telemetry, API calls, and event logs. The token chart
shows one point per provider request. The dashboard opens on the last six
hours and refreshes every 10 seconds. Docker Compose installs the Business
Text panel plugin used by the two rolling windows. Docker provisioning reads the
separate `hermes-logs` database. Chat and tool activity may contain sensitive
content. IFIM currently has no configured livestream endpoint.

## Prepare the Hermes query schema

On a fresh database, let the Hermes logger create `hermes-logs` with its
first event, or create the database with InfluxDB administration tools.
Initialize the dashboard's query columns from this directory before opening
it. The script uses the standard Python library and requires an InfluxDB
admin token. It adds missing schema without inserting rows.

```bash
set -a
. ./.env
set +a
python3 scripts/init-hermes-schema.py
```

See the [Grafana deployment record](../../deployment/records/2026-12-02-grafana.md) for live verification.
