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
Y −190 to 0 mm, and Z −125 to 0 mm. Motion requires successful homing.
Use the PUDA `home` command when automatic homing is disabled.

Set `QUBOT_HOME_ON_STARTUP=true` in the edge's `.env` to home all gantry axes
on every start or restart. Keep the full travel area clear before starting the
edge with this setting enabled. The edge connects to PUDA only after homing
succeeds. A homing failure stops startup and closes the hardware connections.

Set `QUBOT_RAPID_HALF_SPEED=true` to apply the 50% GRBL rapid override
when the gantry connects and after each successful homing. This applies
to G0 moves, including taught-position moves.

Set `PIPETTE_INITIALIZE_ON_STARTUP=true` to initialize the rLine pipette
before connecting to PUDA. Remove any attached tip and keep the pipette
area clear before starting or restarting the edge. Initialization moves
the plunger. If it fails, the edge closes the hardware connections and
stops startup.

The PC 102 configuration recorded on December 3 enables all three startup
options above. See the [deployment record](../../deployment/records/2026-12-03-edge-deployment.md)
for the verification status.

Raw G-code remains disabled unless `ALLOW_RAW_GCODE=true` is deliberately set.

## Overrides and command confirmation

Use `feed_override_adjust(percent_points)` for programmed feed rates and
`spindle_override_adjust(percent_points)` for spindle speed. Pass a signed
whole number, such as `15` to add 15 percentage points or `-15` to subtract
15. Both commands require PUDA confirmation. The driver clamps the result to
10–200% and waits for GRBL to report each change before sending the next step.
`feed_override_reset` and `spindle_override_reset` restore their respective
overrides to 100%. Rapid moves have separate commands for full, half, and
quarter speed.

PUDA issues no confirmation prompt for `connect`, `home`, `toggle_check_mode`,
`sleep_mode`, `toggle_spindle_stop`, `set_soft_limits`, `set_build_info`,
`set_startup_block`, `pipette_initialize_zero`, or `pipette_blow_out_steps`.
Clear the gantry travel area before homing, including when calling
`connect(home=True)`.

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
Taught and manual point-to-point moves raise Z to the default clearance of -10 mm before X/Y
travel whenever Z starts below clearance. If Z is already higher, the
gantry uses that height for travel. After X/Y stops, the driver moves Z
to the requested destination height. Existing deployments can still
select a CSV with `POSITIONS_FILE`.

`get_position` reads live XYZ. `move_absolute` and `move_relative` require
homing and operator confirmation. `estop` issues a GRBL feed hold for the
gantry. The pipette has a separate controller.

## Live telemetry

- `puda.mini-cvd-qubot.tlm.stream.position`: live machine coordinates
  `{"x": 0.0, "y": 0.0, "z": 0.0}` in millimetres, sampled every two seconds.
- `puda.mini-cvd-qubot.tlm.stream.status`: parsed GRBL status, including
  machine state and coordinates when available, sampled every two seconds.

The position stream uses the same fresh controller read as `get_position`.
It skips a sample if the gantry is disconnected or fails to return valid XYZ
coordinates, rather than publishing a stale position.

PUDA workflows should send `pipette_status`, `pipette_initialize_zero`,
`pipette_aspirate_steps`, and `pipette_dispense_steps` to `mini-cvd-qubot`.
The driver selects outward speed level 1 before each relative dispense move. For a full dispense, the driver
waits for that move to complete before sending a separate blowout command
that returns the piston to its liquid-handling home.
Opening the serial port leaves the piston stationary. Check status first and
run `pipette_initialize_zero` with the tip removed
before aspiration or dispensing. Stop any previous COM8 owner before starting
the Qubot edge.

### Windows launcher

Run `mini-cvd-qubot.bat` from the edge folder. The launcher looks for
`uv` on PATH and then in `%USERPROFILE%\.local\bin`. It pauses on
configuration or launch errors so the message stays visible.

### Serial status timeouts

GRBL realtime status reads use up to four seconds per attempt and retry a
timed-out read once, within an eight-second total budget (or the remaining
caller deadline, if shorter). A persistent communication error invalidates
homing and clears the cached coordinates. Motion commands are never retried
automatically. If the controller remains silent, stop the workflow and
diagnose the USB adapter/controller; reconnect and home only when safe.
