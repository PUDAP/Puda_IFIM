# IFIM single-node NATS

The broker on `ifim-linux` listens on `nats://127.0.0.1:4222`. The LAN
listener forwards `nats://192.109.209.111:4222` to the broker for the
dispenser PC (`192.109.209.102`) and the Linux host itself. Monitoring and
MQTT bind to loopback. JetStream uses disk storage with one replica.

The configuration and [JetStream bootstrap](../jetstream/) are adapted
from [PUDA's NATS templates](https://github.com/PUDAP/puda/tree/307c6a14b23a2e47e5fc51408ce159f6c7f5647b/infra/nats).

## User service on ifim-linux

This host uses the included systemd user unit. It expects the NATS 2.15.3
server binary in `~/.local/lib/ifim-nats/` and this checkout in
`~/workspace/Puda_IFIM`. JetStream data lives in
`~/.local/state/ifim-nats/jetstream` by default.

From this directory, install or update the unit:

```sh
install -Dm644 ifim-nats.service ~/.config/systemd/user/ifim-nats.service
systemctl --user daemon-reload
systemctl --user enable --now ifim-nats.service
```

After changing the configuration, run
`systemctl --user restart ifim-nats.service`. View logs with
`journalctl --user -u ifim-nats.service`.

Install the LAN listener on `ifim-linux` from this directory. It uses
OpenBSD netcat (`/usr/bin/nc`) and checks the connection's source IP before
forwarding any broker traffic.

```sh
install -m644 ifim-nats-lan.socket ifim-nats-lan@.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ifim-nats-lan.socket
```

On PC 102, set `NATS_SERVERS=nats://192.109.209.111:4222` in the
dispenser's `.env` and restart the edge.

## Docker Compose on hosts with Docker access

Use one runtime per host because both use the same ports. From this directory:

```sh
cp .env.example .env
docker compose up -d
```

Compose stores JetStream data in its `nats` volume.

## JetStream initialization and health

For a new broker, run the bootstrap once from this directory with the NATS
CLI and `jq` on `PATH`. On `ifim-linux` the CLI is in
`~/.local/lib/ifim-nats/`.

```sh
NATS_URL=nats://127.0.0.1:4222 REPLICAS=1 ../jetstream/setup_streams.sh
curl -fsS 'http://127.0.0.1:8222/healthz?js-enabled-only=true'
```
