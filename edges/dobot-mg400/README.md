# Dobot MG400 PUDA edge

This edge replaces the four Dobot SiLA feature definitions. It connects
directly to the MG400 dashboard (`29999`), motion (`30003`), and feedback
(`30004`) TCP ports. On PC 102 (`192.109.209.102`), the verified controller
address is `192.109.209.110`.

For a new PC 102 installation, copy `.env.example` to `.env` and set
`DOBOT_ROBOT_IP=192.109.209.110`. Review the taught positions, then run
`uv sync` and `uv run python main.py`. By default, startup initializes
the robot at a 10% speed factor with User 0 and Tool 0, then moves it to the
taught `Home/A1` pose using the same Z-clearance sequence as `home`. The edge
waits for the final motion `Sync` before connecting to NATS. If initialization
or homing fails, startup closes the controller connections and exits.

Clear the workspace and verify the taught Home path before starting or
restarting the edge. Set `DOBOT_HOME_ON_STARTUP=false` to open the controller
connections without enabling the robot or moving it. In that mode, use
`initialize_robot` before issuing motion commands. The manually invoked
`initialize_robot` and `home` commands still require PUDA confirmation.

On Windows, run `dobot-mg400.bat`. It uses the locked dependencies, checks
`%USERPROFILE%\.local\bin` for `uv` if needed, and pauses on failure so the
error stays visible. The edge host needs TCP access to all three robot ports.

### Checking the connection from PC 102

If the edge times out, compare its local `DOBOT_ROBOT_IP` with the address
that returns live MG400 feedback. On December 21, PC 102 could reach the
gateway, but received no Ethernet address (ARP) reply for the old target
`192.109.209.8`. The robot answered at `192.109.209.110`. The controller's
Ethernet settings still reported manual `.8` in the December 22 checks.

The edge reads `.env` at startup. After correcting the address, restart the
Dobot edge with `DOBOT_HOME_ON_STARTUP=false` for a connection-only check.
Verify that PUDA reports all three links connected and that successive
`puda.dobot-mg400.tlm.stream.feedback` messages have advancing
`controller_timer` values. This check requires no robot motion or controller
restart. [December 21 Ethernet recovery and December 22 follow-up](../../deployment/records/2026-12-21-edge-deployment.md#dobot-ethernet)

### Deployment history

The [December 3 record](../../deployment/records/2026-12-03-edge-deployment.md)
includes the PC 102 connectivity results and the
[December 10 startup verification](../../deployment/records/2026-12-03-edge-deployment.md#december-10-source-updates).

The [December 21 deployment record](../../deployment/records/2026-12-21-qubot-dobot.md#dobot-mg400)
documents the verified controller DO1 vacuum transfer and the rollout status of
the separate tool-output commands.
