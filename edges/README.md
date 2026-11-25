# Edge services

Create one folder per PUDA machine ID:

```text
edges/
`-- <machine_id>/
    |-- README.md
    |-- .env.example
    `-- <edge service and driver files>
```

Copy template files into the machine folder as ordinary tracked files. Do not
clone a template repository here, add it as a submodule, or retain a nested
`.git` directory.

Each machine README should record the machine ID, model, controller transport,
target host, service owner, configuration placeholders, start command, health
check, and rollback procedure.

Current edges:

- `mini-cvd-reactor`
- `mini-cvd-loader`
- `mini_cvd_force_sensor`
- `mini-cvd-qubot`
- `mini-cvd-dispenser`
- `dobot-mg400`
- `photoluminescence`

They call the supplied hardware layers directly. No edge imports `sila2`, runs
a SiLA gRPC server, or includes generated SiLA feature code.
