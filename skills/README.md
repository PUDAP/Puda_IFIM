# Deployment skills

The IFIM machine skill starts at `skills/machines/SKILL.md`. Individual
machine references live under `skills/machines/references/`.

Install or refresh the machine skills from the deployment checkout.

```bash
puda skills install /path/to/Puda_IFIM/skills
```

Local skills are symlinked so future edits remain visible in `git diff`. Start a
new agent session after adding a new skill so the agent discovers it.
