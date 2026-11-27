---
name: machines
description: Select an IFIM PUDA machine, check live status, and generate commands from the relevant machine reference and advertised schema.
---

# IFIM PUDA Machines

Match the user's task to a machine ID and read its reference before generating commands. Confirm the intended machine when the request could refer to more than one.

| Machine ID | Reference |
| --- | --- |
| `dobot-mg400` | [Dobot MG400](references/dobot-mg400-machine.md) |
| `mini-cvd-dispenser` | [Mini CVD Dispenser](references/mini-cvd-dispenser-machine.md) |
| `mini_cvd_force_sensor` | [Mini CVD Force Sensors](references/mini-cvd-force-sensor-machine.md) |
| `mini-cvd-loader` | [Mini CVD Loader](references/mini-cvd-loader-machine.md) |
| `mini-cvd-qubot` | [Mini CVD Qubot](references/mini-cvd-qubot-machine.md) |
| `mini-cvd-reactor` | [Mini CVD Reactor](references/mini-cvd-reactor-machine.md) |
| `photoluminescence` | [Photoluminescence](references/photoluminescence-machine.md) |

## Workflow

1. Use `puda machine info <machine_id>` to discover the live edge and advertised streams. Use `puda machine commands <machine_id>` to inspect command signatures and safety metadata.
2. For status, prefer fresh readings on `puda.<machine_id>.tlm.stream.<name>`. Compare timestamps with stored state and distinguish broker connectivity from a controller response.
3. Generate commands from the live schema and the selected reference. Resolve missing parameters and required operator confirmations before dispatch.
