# PUDA IFIM deployment

This repository is the deployment source of truth for the IFIM Mini CVD,
Dobot MG400, and photoluminescence equipment. It contains seven independent
PUDA edge services that connect to the supplied hardware layers directly.
SiLA servers, generated gRPC code, SiLA certificates, and SiLA discovery are
not runtime dependencies.

> **21 December 2026 (SGT).** The Dobot reconnected at `192.109.209.110`. Precursor loading, synthesis, reactor data export and transfer to PL/A1 completed. The operator confirmed the sample was seated on the PL stage. [Deployment changes, run IDs and open issues](deployment/records/2026-12-21-edge-deployment.md)

> **16 December 2026 (MYT).** The [December 16 verification](deployment/records/2026-12-16-edge-deployment.md)
> covers the Qubot refactor on disk and the older running process. The
> [December 15 deployment record](deployment/records/2026-12-15-edge-deployment.md)
> covers the Dobot shutdown and reactor flow incidents as recorded that day.

> **Infrastructure snapshot, 2 December 2026 (SGT).** NATS, InfluxDB, PUDA Logger,
> and Grafana are running on `ifim-linux`. The Hermes gateway has the Hermes
> logger enabled. The combined IFIM dashboard shows equipment telemetry,
> commands, and Hermes activity. Live Mini CVD telemetry and Hermes CLI and
> Telegram turns were verified in InfluxDB. The deployment records below
> describe the verification scope.

## Deployment topology

| Host | PUDA machine ID | Direct connection |
| --- | --- | --- |
| PC 102 - Mini CVD (`192.109.209.102`) | `mini-cvd-reactor` | AIBUS COM6 and MFC/solenoid COM5 |
| PC 102 - Mini CVD | `mini-cvd-loader` | GRBL loader COM9 |
| PC 102 - Mini CVD | `mini_cvd_force_sensor` | Left Modbus RTU sensor COM7 and right sensor COM3 |
| PC 102 - Mini CVD | `mini-cvd-qubot` | GRBL COM4 and rLine end effector COM8 |
| PC 102 - Mini CVD | `mini-cvd-dispenser` | Five-byte serial protocol on COM10 |
| PC 102 - `ifim-silaserver` | `dobot-mg400` | Robot `192.109.209.110`, TCP 29999/30003/30004 |
| PL edge (discovered at `192.109.209.114` on December 21) | `photoluminescence` | Thorlabs, AvaSpec, Actuonix, USB, and serial APIs |

The four Dobot XML definitions are feature groups for one robot. The six
photoluminescence XML definitions are feature groups for one integrated PL
instrument. They therefore map to one PUDA machine edge each.

See [the machine integration map](docs/machine-integration-map.md) for the
complete feature, transport, and safety mapping.

See [the edge file architecture](docs/edge-file-architecture.md) for the full
call graph and a file-by-file explanation of every machine's hardware core.

| Shared service host | Service | Endpoint |
| --- | --- | --- |
| `ifim-linux` | [Single-node NATS and JetStream](services/nats/single-node/) | `nats://127.0.0.1:4222` locally, `nats://192.109.209.111:4222` from PC 102 |
| `ifim-linux` | [InfluxDB and PUDA Logger](services/influxdb/) | Logger uses `http://127.0.0.1:8181` and `nats://127.0.0.1:4222` |
| `ifim-linux` | PUDA Dashboard | `http://ifim-linux:4000/` over Tailscale |
| `ifim-linux` | Hermes Webapp with PUDA Dashboard | `http://ifim-linux:5000/#/puda-overview` over Tailscale |
| `ifim-linux` | [Grafana](services/grafana/) | `http://ifim-linux:3000/d/ifim/ifim` over Tailscale |
| `ifim-linux` | [Hermes logger](services/hermes-logger/) | `hermes-logs` database at `http://127.0.0.1:8181` |

See the [Webapp access and Hermes deployment record](deployment/records/2026-12-04-webapp-access.md) for proxy ports and verification.

The InfluxDB server and logger were imported from
[`PUDAP/puda-logger` at `a849578`](https://github.com/PUDAP/puda-logger/tree/a849578cfc33ea7d3e872fb8fdee8c2cab5b83a9/influxdb).
See the [logger deployment record](deployment/records/2026-12-02-puda-logger.md) for validation and runtime status.

Grafana was adapted from [`PUDAP/puda-grafana` at `aca6929`](https://github.com/PUDAP/puda-grafana/tree/aca692983f1d522afb05e96c360e60dd7478b60b).
See the [Grafana deployment record](deployment/records/2026-12-02-grafana.md) for runtime status.

The Hermes logger was adapted from [`PUDAP/hermes-logger` at `044d7fe`](https://github.com/PUDAP/hermes-logger/tree/044d7fe3ccd645497b55dccdd230ba533531a416). See the [Hermes logger deployment record](deployment/records/2026-12-02-hermes-logger.md).

## Repository layout

```text
Puda_IFIM/
|-- edges/                  # One independently runnable package per machine
|   |-- dobot-mg400/
|   |-- mini-cvd-dispenser/
|   |-- mini-cvd-loader/
|   |-- mini_cvd_force_sensor/
|   |-- mini-cvd-qubot/
|   |-- mini-cvd-reactor/
|   `-- photoluminescence/
|-- deployment/records/     # Dated readiness and commissioning evidence
|-- docs/                   # Hardware and feature mapping
|-- services/               # Shared IFIM infrastructure
`-- skills/                 # Deployment-specific PUDA skills when added
```

Do not add nested Git repositories, virtual environments, real `.env` files,
credentials, certificates, or private keys. Only `.env.example` templates with
placeholders belong in Git.

## Prerequisites

Install these on each target Windows host:

- Git and `uv`.
- CPython 3.14, or allow `uv` to install the locked interpreter.
- A current PUDA CLI in the `0.1.x` line; `0.1.6` or later is recommended.
- Network access to the deployment NATS broker.
- The machine-specific serial drivers or vendor SDKs described in the edge's
  README and `.env.example`.

The photoluminescence host additionally needs the Thorlabs TLDC, Kinesis,
scientific camera, and SC30 software, the AvaSpec DLL, a libusb backend, and
the vendor-provided Thorlabs camera Python package.

Verify the basic toolchain before configuring an edge:

```powershell
git --version
uv --version
uv python find 3.14
puda --version
```

## First-time setup

Clone the repository on both deployment hosts, but run only the edges assigned
to that host in the topology table.

```powershell
git clone https://github.com/PUDAP/Puda_IFIM.git
Set-Location Puda_IFIM
```

Configure each assigned edge independently:

```powershell
Set-Location edges\<machine-id>
Copy-Item .env.example .env
# Edit .env and replace <nats-host>; verify every IP, COM port, serial, and path.
uv sync --locked
uv run python main.py
```

Never copy a working `.env` from another host without revalidating all device
addresses. Machine IDs must remain unique on the NATS deployment.

All deployment-specific settings are required from `.env`; `main.py` contains
no fallback machine ID, port, IP address, device serial, SDK path, travel limit,
or safety opt-in. Startup fails configuration validation when a required key is
missing. Keep `PUDA_NATS_CA=` and `PUDA_E2E_KEY_FILE=` explicitly blank when
those security files are not used.

### Common configuration

Every edge requires:

```dotenv
NATS_SERVERS=nats://<nats-host>:4222
MACHINE_ID=<machine-id>
```

Secure-deployment file settings are shown in each `.env.example`:

```dotenv
PUDA_NATS_CA=C:\path\to\ca.pem
PUDA_E2E_KEY_FILE=C:\path\to\e2e.key
```

Keep the referenced certificates and keys outside this repository.

## Machine-specific preparation

| Edge | Preparation before startup |
| --- | --- |
| `mini-cvd-reactor` | Verify exclusive ownership of COM6 and COM5 and confirm the configured serial settings. |
| `mini-cvd-loader` | Verify COM9 and review `config/positions.csv`. |
| `mini_cvd_force_sensor` | Verify COM7 and COM3 and review both sensors' Modbus settings and force scales in `.env`. |
| `mini-cvd-qubot` | Verify COM4, the rLine end effector on COM8, and taught positions. Keep `ALLOW_RAW_GCODE=false` unless explicitly required. |
| `mini-cvd-dispenser` | Verify COM10, 19200 baud, and that no SiLA process owns the port. |
| `dobot-mg400` | Verify the robot IP, all three TCP ports, and the `Home/A1` path in `config/positions.csv`. Startup initializes and homes the robot by default. |
| `photoluminescence` | Verify all vendor DLL paths, device serials, COM ports, travel limits, and output folder. Install the camera SDK with `uv pip install <vendor-sdk.zip>`. |

Each [edge README](edges/README.md) documents its commands and hardware safety
behavior.

For existing workflows, send `pipette_*` commands to `mini-cvd-qubot`.
Configure both the loader and force-sensor `.env` files, then start
`edges\mini-cvd-loader\mini-cvd-loader.bat` once for both machine IDs.
Send force reads to `mini_cvd_force_sensor` using `read_force` with
`side="LEFT"` or `side="RIGHT"`. The loader's `move_until_force` uses
the matching local sensor in the same process. Reserve the standalone
force-sensor launcher for sensor-only operation.

## Startup order

1. Confirm the host clock, disk space, permissions, and hardware drivers.
2. Prove the host-to-NATS route and NATS handshake.
3. On PC 102, confirm each serial port has one owner. In particular, release
   COM8 from the previous loader process before starting Qubot, release COM7
   and COM3 from any previous sensor processes, and release COM5 and COM6 from
   the former reactor service.
4. Start one PUDA edge at a time and confirm driver initialization, NATS
   connection, command subscriptions, and a fresh machine state.
5. Establish a read-only controller response through that edge.
6. Only after separate authorization, perform one low-risk physical command and
   independently verify the result.
7. Revalidate taught positions and labware frames before workflow execution.

Do not run a PUDA edge and its former SiLA server against the same serial port,
TCP controller, or vendor SDK at the same time.

## Safety boundary

Starting an edge does not authorize homing, motion, dispensing, liquid
handling, heating, gas flow, optical emission, shutter operation, raw register
writes, robot I/O, or raw G-code. PUDA prompts for explicit confirmation on
commands that declare it in their safety metadata. See each edge README for
command-specific behavior. Additional safeguards include:

- Loader, Qubot, and Dobot motion is blocked until the required initialization
  or homing succeeds in the current edge session.
- Qubot raw G-code is disabled by default.
- Qubot opens the pipette port with the piston stationary. Liquid handling
  requires successful `pipette_initialize_zero` in the current session.
- The reactor edge owns COM5 and COM6 directly, enforces a 1050 C default
  working limit, and disables raw register writes by default.
- Photoluminescence hardware is opened lazily and remains host-native because
  it depends on Windows vendor SDKs.

## Readiness gates

A package passing tests is not evidence that its controller or mechanism is
ready. The table below preserves the initial commissioning assessment. See the dated records for subsequent checks.

| Gate | Required evidence | Initial state |
| --- | --- | --- |
| System model | Host, machine ID, transport, owner, hazards | `PASS` |
| Host | Tool versions, permissions, disk, clock, device drivers | `BLOCKED` - target hosts unavailable |
| Network/NATS | Listener and successful NATS handshake | `NOT_STARTED` |
| PUDA | CLI, login, project, endpoint configuration | `BLOCKED` - local CLI was `0.0.36` |
| Source/package | Lockfiles, imports, tests, secret hygiene | `PASS` – 17 offline tests across seven edge packages |
| Edge | Initialization, NATS subscriptions, fresh state | `NOT_STARTED` |
| Controller | Valid read-only response through owning edge | `NOT_STARTED` |
| Machine | Authorized command plus independent verification | `NOT_STARTED` |
| Labware | Dated frames, tolerances, and verifier | `NOT_STARTED` |

Update the [dated deployment records](deployment/records/)
as evidence is collected. Do not mark the deployment complete until every
applicable gate passes.

## Development checks

Run the existing source-only edge tests from the repository root:

```powershell
$edges = @(
  'dobot-mg400',
  'mini-cvd-dispenser',
  'mini-cvd-loader',
  'mini_cvd_force_sensor',
  'mini-cvd-qubot',
  'mini-cvd-reactor',
  'photoluminescence'
)

foreach ($edge in $edges) {
  Push-Location "edges\$edge"
  try {
    uv run --locked pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed for $edge" }
    uv run --locked python -c 'import driver, main; print(main.Config(_env_file=".env.example").machine_id)'
    if ($LASTEXITCODE -ne 0) { throw "Configuration check failed for $edge" }
  } finally {
    Pop-Location
  }
}
```

These checks use mocks and do not prove NATS, controller, mechanism, or labware
readiness.

## Stopping and rollback

Stop an edge with `Ctrl+C`. If a new edge cannot pass its readiness gates:

1. Stop the PUDA edge and confirm the process released its hardware resources.
2. Preserve and redact logs; record the failed gate and actual output.
3. Restore the previous host startup configuration.
4. Start the original SiLA service only after confirming the PUDA edge is no
   longer connected.

Do not retry a timed-out physical command until the machine's actual state is
known.

## References

- [PUDA deployment monorepo guide](https://docs.puda.co/docs/setup/deployment-monorepo/)
- [PUDA Python edge template](https://github.com/PUDAP/edge-python-template)
- [Machine integration map](docs/machine-integration-map.md)
- [Edge file architecture](docs/edge-file-architecture.md)
- [December 21 deployment, synthesis, and transfer to PL](deployment/records/2026-12-21-edge-deployment.md)
- [December 16 edge verification and Qubot refactor](deployment/records/2026-12-16-edge-deployment.md)
- [December 15 edge deployment and incidents](deployment/records/2026-12-15-edge-deployment.md)
- [December 3 edge deployment record](deployment/records/2026-12-03-edge-deployment.md)
