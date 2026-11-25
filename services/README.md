# Shared services

Add only services used by the IFIM deployment. The standard layout is:

```text
services/
|-- nats/                 # Chosen NATS layout plus JetStream setup
|-- chrony/               # Clock-sync server and client configuration
|-- <database>/
|   |-- server/           # Database server
|   `-- logger/           # PUDA logger writing to that database
|-- grafana/
`-- livestream/
```

Each service folder should include a README and a safe `.env.example` containing
placeholders. Keep real `.env` files, tokens, certificates, and private keys out
of Git.
