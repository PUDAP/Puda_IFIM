# Deployment skills

The [machine skill](machines/SKILL.md) describes individual PUDA edges.
The [workflow skill](workflows/SKILL.md) describes how to coordinate them for
sample preparation, reactor processing, and photoluminescence measurement.

Install or refresh both skills from the deployment checkout.

```bash
puda skills install /path/to/Puda_IFIM/skills
```

Local skills are symlinked so future edits remain visible in `git diff`. Start a
new agent session after adding a new skill so the agent discovers it.
