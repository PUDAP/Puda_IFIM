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
The command references the axes with GRBL `$H` and ends at machine zero.
It requires idle position readback with clear inputs before confirming homing.
The taught Home/A1 position remains a separate destination.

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
machine-coordinate waypoints. `Home/A1` remains a separate taught pose at (3, −3, −3) mm.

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

The two callbacks may share one Idle report within 100 ms if no intervening
write occurred. Moving reports and direct commands always use independent reads.
The position stream skips a sample if the gantry is disconnected or fails to return valid XYZ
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

### IFIM controller settings verified on 16 December 2026

**Hard limits were disabled on the IFIM gantry.** Software travel checks
remain active but cannot provide physical limit-switch protection.

| GRBL setting | Live readback | Driver startup check |
| --- | --- | --- |
| Soft limits | `$20=1` (enabled) | Requires 1 |
| Hard limits | `$21=0` (disabled) | Accepts either value and leaves it unchanged |
| Homing | `$22=1` (enabled) | Requires 1 |

The driver reads the controller settings at startup and before homing.
Omitting `21` from [`FRAME.required_settings`](driver.py) removes the
requirement that hard limits be enabled. It does not change the controller
setting. A successful startup alone cannot confirm the current value of `$21`.

The read-only `get_settings` check ran through `ifim-silaserver` at 10:41 MYT
(02:41 UTC) on 16 December 2026. MAT-GDT run
`dff8607f-594a-49bb-9037-3b623e964c4a` recorded the values above.
The check issued no motion, homing or settings writes.

### Gantry serial behavior

The [December 21 deployment record](../../deployment/records/2026-12-21-qubot-dobot.md#qubot-gantry-and-rline-pipette)
documents the Windows restart, homing, pipette initialization and tip-ejection run.

Deploy `driver.py` and `grbl_transport.py` together. `MiniCvdGantry` uses
`qubot-drivers==0.1.2` for command dispatch, line formatting, firmware
queries, axis limits and disconnection. Its serial hooks preserve pending
alarms, send `?` without a line ending and distinguish status frames from
line acknowledgements. Failed or incomplete writes surface immediately.
A reply timeout means the expected response did not arrive by the deadline.
The driver cannot restore communication with a silent controller.

The edge configures DTR and RTS low, nonblocking reads and a 100 ms write
timeout before opening the port. Polls never reconfigure the open port.
Startup alarms and restart banners are checked before the firmware query.
A banner during startup can therefore block initialization. The edge never
automatically resets, unlocks, homes in response to a fault, or replays a move.

Each status query has a four-second budget or the remaining caller deadline,
whichever is shorter. After a stationary Idle report with clear inputs, a
background status write timeout gets one read-only recovery attempt within
that budget. The edge sends `$G` and requires its parser-state report and
`ok` before sending a fresh `?`. Recovery requires Idle at the same machine
coordinates, zero feed and spindle speed, and clear inputs. A missing reply
after a successful write still requires recovery. An unresolved exchange, alarm or restart invalidates homing,
suppresses position telemetry and blocks further transactions. A request
whose write budget expires before transmission does not poison the connection.

In status telemetry, `fault_at` records when this edge first detected the
fault (UTC). Repeated `recovery_required: true` samples with the same
`fault_at` describe one retained fault. An open serial port alone does
not establish readiness. Investigate the first fault before any supervised
reconnection and re-homing. A feed hold remains available during recovery.

An explicit `disconnect` closes a faulted gantry port even when the fault
prevents another status read. A subsequent `connect` rechecks controller
identity and settings. With the default `home=False`, homing remains required.
On a responsive connection, the supervised `clear_and_reset` command waits
for the reset banner and fresh stationary status with clear inputs before
sending the unlock. A missing banner, new alarm or unexpected reply aborts it.

The refactored driver logs the first transport fault without writing routine
serial traffic to disk. An older process can continue tracing until restarted.

### Existing lock on startup

A single solicited stationary `<Alarm|MPos:...|FS:0,0...>` response with no
asserted pins at startup remains visible as Alarm. Only status, firmware
and settings reads, explicit recovery and protective realtime requests are
available on that locked gantry. Position telemetry is withheld. No unlock
or homing is triggered by status polling. A new alarm after normal operation,
a numbered alarm, reset message, restart banner, unexpected transition or
ambiguous reply still blocks transactions. Use the no-motion launcher when
inspecting a locked controller.

### rLine zeroing

With the tip removed and the piston empty, initialization sends RZ once.
After the first ready indication, the driver leaves a one-second quiet
interval and requires two additional ready readings 250 ms apart, piston
position zero and clear error flags within five seconds. It then commands
the model's home position once and checks the final position and errors.
A rejection, timeout or inconsistent read leaves initialization and volume
tracking invalid. No piston move is automatically replayed.
