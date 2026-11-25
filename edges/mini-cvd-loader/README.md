# Mini CVD loader PUDA edge

This edge replaces the LoaderForce SiLA server. It directly controls the GRBL
loader on `COM9`. The [force sensor edge](../mini_cvd_force_sensor/README.md)
handles both sensors. The [Qubot edge](../mini-cvd-qubot/README.md) owns the
rLine pipette end effector.

Copy `.env.example` to `.env`, verify every COM port and taught position, then:

```powershell
uv sync
uv run python main.py
```

Startup opens the loader connection. Homing and motion carry PUDA safety
metadata and require operator confirmation. The former `move_until_force`
command is unavailable because its stop loop requires local sensor access.
Workflows that call it must wait for
a validated force-controlled motion path.
