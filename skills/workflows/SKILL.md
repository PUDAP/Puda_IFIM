---
name: workflows
description: Plan and validate IFIM Mini CVD workflows across PUDA edges, including sample handling, reactor processing, photoluminescence measurement, and robot transfer.
---

# IFIM PUDA Workflows

Use this skill to turn an operator-approved IFIM job into ordered PUDA steps. The MAT-GDT workflow references are in [MAT-GDT workflow](<MAT-GDT workflow>). The measurement and transfer sequence is the main workflow. Liquid preparation, powder dosing, and reactor processing are separately selected phases.

## Choose the phase

| Phase | Reference |
| --- | --- |
| Qubot liquid handling, loader positioning, and dispenser dosing | [Sample preparation](<MAT-GDT workflow/sample-preparation.md>) |
| Reactor treatment and loader handoff | [Reactor processing](<MAT-GDT workflow/reactor-processing.md>) |
| Dobot transfer, photoluminescence acquisition, and sample return | [Transfer and measurement](<MAT-GDT workflow/transfer-and-measurement.md>) |

## Plan, verify, and record

1. Identify the requested phases and inspect the corresponding [machine references](../machines/SKILL.md). For each required edge, use `puda machine info <machine_id>` and `puda machine commands <machine_id>` to check live availability, parameters, and safety metadata.
2. Use fresh controller readbacks to verify readiness. Resolve fixture alignment, taught positions, sample custody, and recipe values with the operator. Treat startup flags and timestamps as evidence only for the time at which they were published.
3. Represent each machine step with `machine_id`, `name`, and `params` using the advertised schema. Record the prerequisite and success check for each handoff. Keep recipe waits in the workflow runner and verify the expected process state during and after each wait.
4. Keep machines out of a shared fixture until its current owner has cleared it. Dispatch only the requested run and honor the live confirmation requirements. Advance after the command result and any required motion or process readback confirm completion.
5. Stop dependent steps on a rejection, alarm, timeout, or uncertain result. Record the last verified device states, sample location, and active outputs. Use the operator-approved recovery for the affected phase. Before retrying any physical operation, establish whether the first request already took effect.

Record the selected phases, command results and timestamps, sample handoffs, and acquisition paths. Report any blocked or skipped steps explicitly.
