# Mini CVD Qubot PUDA edge

This edge replaces the five Qubot SiLA feature groups and directly controls the
GRBL 1.1h gantry on `COM4` through `GrblHALController` and the Sartorius rLine
5–200 µL end effector on `COM8` through `SatoriusController` with
`RLineModel.UL_5_200`.
Both drivers come from the `qubot-drivers==0.1.2` release on PyPI.
The pipette settings come from this edge's `.env`. Leave `PIPETTE_PORT` blank
for a Qubot without the end effector.

Copy `.env.example` to `.env`, verify the port and taught coordinates, then run
`uv sync` and `uv run python main.py`. Startup checks the GRBL identity,
travel settings, and pipette resolution. The local frame is X 0 to 175 mm,
Y −190 to 0 mm, and Z −125 to 0 mm. The gantry must be homed before running motion commands. By default, use the
PUDA `home` command. Set `QUBOT_HOME_ON_STARTUP=true` in the edge's `.env` to
home all axes after the startup checks and before the edge connects to PUDA.
Every start or restart with this setting enabled moves the gantry. Keep the
full travel area clear and ensure nobody is reaching into it before starting
the edge. If homing fails, the edge closes both ports and exits.
Raw G-code remains disabled unless `ALLOW_RAW_GCODE=true` is deliberately set.

## Labware positions

`POSITIONS_FILE=config/labware-layout.json` selects the calibrated deck
layout. The rack definitions in `labware/` store XYZ offsets from each rack's
first taught well. The layout records each origin in machine coordinates.
The original slot names `Tiprack` and `Vialrack` map to logical deck slots
`A1` and `A2`. `Tiprack/A1E`, `CVD/A1`, and `Home/A1` are fixed
machine-coordinate waypoints. `Home/A1` is a taught pose.

Use `get_labware_position(slot, well)` to read a coordinate.
`get_deck` reports the calibrated rack assignments and `list_labware` lists
the definitions visible to the edge. Rack assignments and origins come from
the calibrated layout file.
`go_to_configured_position(slot, well)` uses the Z–XY–Z approach after
homing. Existing deployments can still select a CSV with `POSITIONS_FILE`.

`get_position` reads live XYZ. `move_absolute` and `move_relative` require
homing and operator confirmation. `estop` issues a GRBL feed hold for the
gantry. The pipette has a separate controller.

PUDA workflows should send `pipette_status`, `pipette_initialize_zero`,
`pipette_aspirate_steps`, and `pipette_dispense_steps` to `mini-cvd-qubot`.
Opening the serial port leaves the piston stationary. Check status first and
run the confirmation-gated `pipette_initialize_zero` with the tip removed
before aspiration or dispensing. Stop any previous COM8 owner before starting
the Qubot edge.
