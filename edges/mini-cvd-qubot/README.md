# Mini CVD Qubot PUDA edge

This edge replaces the five Qubot SiLA feature groups and directly controls the
GRBL device on `COM4` and the Sartorius rLine pipette end effector on `COM8`.
The pipette settings come from this edge's `.env`. Leave `PIPETTE_PORT` blank
for a Qubot without the end effector.

Copy `.env.example` to `.env`, verify the port and taught coordinates, then run
`uv sync` and `uv run python main.py`. Startup connects and reads travel limits
but does not home. Motion is rejected until the PUDA `home` command succeeds.
Raw G-code remains disabled unless `ALLOW_RAW_GCODE=true` is deliberately set.

PUDA workflows should send `pipette_status`, `pipette_initialize_zero`,
`pipette_aspirate_steps`, and `pipette_dispense_steps` to `mini-cvd-qubot`.
Opening the serial port leaves the piston stationary. Check status first and
run the confirmation-gated `pipette_initialize_zero` with the tip removed
before aspiration or dispensing. Stop any previous COM8 owner before starting
the Qubot edge.
