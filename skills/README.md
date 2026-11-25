# Deployment skills

Store IFIM-specific machine and workflow skills under
`skills/<skill-name>/`. Each skill folder should contain its `SKILL.md` and any
required references, scripts, or assets.

Install or refresh the repository skills from the deployment checkout:

```bash
puda skills install /path/to/Puda_IFIM/skills
```

Local skills are symlinked so future edits remain visible in `git diff`. Start a
new agent session after adding a new skill so the agent discovers it.
