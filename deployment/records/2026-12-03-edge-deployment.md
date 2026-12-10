# PUDA edge deployment update

Deployment record for **2026-12-03 (Singapore time)**. This follows the
[December 1 deployment record](2026-12-01-puda-feature-coverage.md).

## Qubot and rLine on PC 102

- The local Qubot configuration enabled `QUBOT_HOME_ON_STARTUP`,
  `QUBOT_RAPID_HALF_SPEED`, and `PIPETTE_INITIALIZE_ON_STARTUP`. The
  configuration defaults are off. With the local settings enabled, startup
  homes the gantry and zeros the pipette before connecting to PUDA. The
  50% GRBL rapid override applies on connection and after homing. Clear the
  gantry travel area and remove the pipette tip before restarting.
- The gantry gained connect and disconnect commands, idle waits, overrides,
  and settings controls. Taught and manual point-to-point moves use a default
  Z clearance of -10 mm for X/Y travel. The recorded tip length is 59 mm.
  Taught coordinates remain the source for motion targets.
- The rLine gained connection, piston position, tip ejection, blowout,
  speed, and error commands. Relative dispensing uses outward speed level 1.
  A full dispense waits for the relative move to finish before sending a
  separate blowout. Transfers require successful zeroing and known volume.
  See the [Qubot edge README](../../edges/mini-cvd-qubot/README.md).

## Dobot MG400

- The Windows launcher uses locked dependencies, falls back to the local
  `uv` installation when needed, and pauses on failure to show the exit code.
- On PC 102, the NATS broker port was reachable and the configured
  `nats://` client accepted blank CA and payload-key settings. Windows marked
  the MG400 address `192.109.209.8` unreachable on Ethernet 2. TCP probes to
  ports 29999, 30003, and 30004 timed out. The integration map lists PC 101 as
  the documented host. PC 102 still needs network access to the MG400 for
  the edge to finish starting there.

## Verification

- On December 4, 19 Qubot tests and one Dobot test passed locally. The
  December 3 launcher check used a stub to verify successful exit and error
  handling for a missing `.env` and a failing `uv` command.
- Live Qubot startup, gantry motion, pipette transfers, and complete Dobot
  startup remain unverified in this record.

## Earlier changes present in the checkout

The December 1 Dobot position edits cover `CVD/A1`, `Wafer/A1`,
`Wafer/B2`, and `PL/A1`. The December 1 loader edit skips `POWDER`
(Y) homing. The December 2 reactor telemetry edit publishes successful
channels and zones even when another read fails. These changes were
present during the documentation review. Their rollout date is unverified.
On December 4, the loader test and all nine reactor tests passed locally.

## December 10 source updates

| Edge | Source commits | Changes |
| --- | --- | --- |
| Qubot and rLine | `93c3097`, `a360884` | Added a two-second XYZ position stream. Replaced the separate feed and spindle increase/decrease commands with signed adjustments and retained both resets. Removed confirmation metadata from `connect`, `home`, `toggle_check_mode`, `sleep_mode`, `toggle_spindle_stop`, `set_soft_limits`, `set_build_info`, `set_startup_block`, `pipette_initialize_zero`, and `pipette_blow_out_steps`. |
| Dispenser | `d876414` | Removed confirmation metadata from `dose_once`. Consolidated the public status commands into `get_status`, which still reads both controller status frames. |
| Loader | `40e0c96` | Removed confirmation metadata from `home`. The command still skips `POWDER` (Y). |
| Reactor | `80f4490` | Removed confirmation metadata from `set_flow_rate`, `open_valve`, `set_zone_temperature`, and `set_register`. `start_heating` still requires confirmation, and raw register writes still require the configuration opt-in. |

The photoluminescence driver update removes confirmation metadata from
`switch_led_output`, `stage_xy_home`, `open_shutter`, `set_shutter_mode`, and
`lac_configure`. XY moves still require successful homing. XY, Z piezo, and
LAC movement commands retain confirmation.

The Dobot MG400 edge now initializes with User 0, Tool 0, and a 10% speed
factor by default. It moves to the taught `Home/A1` pose using the existing
Z-clearance sequence and waits for the final motion `Sync` before connecting
to NATS. If initialization or homing fails, startup closes the controller
connections and exits. `DOBOT_HOME_ON_STARTUP=false` disables both startup
actions. See the [Dobot edge README](../../edges/dobot-mg400/README.md).

Local tests passed on December 10 for Qubot (34), dispenser (2), loader (1),
reactor (9), photoluminescence (1), and Dobot (5). Dobot tests used a mocked
controller and checked startup order, the opt-out, and failure cleanup.
Target-host rollout, live command registration, and physical behavior for
these revisions remain unverified.

## December 10 dispenser, Qubot, and reactor follow-up

| Edge | Source changes |
| --- | --- |
| Dispenser | Sends one cycle at a time and waits for each controller completion signal before advancing the reported progress. An incomplete dose returns an error. |
| Qubot | Retries a timed-out GRBL status query once within its deadline. A failed status exchange or a communication error during a checked command clears cached coordinates and invalidates homing. The Windows launcher falls back to the per-user uv install and pauses on errors. |
| Reactor | The optional `--live-plot` flag opens a desktop graph with a rolling ten-minute view of measured zone temperatures and channel flows. The edge continues running when the graph closes. |

Local verification passed for the dispenser (9 tests), Qubot (37), and
reactor (9). The reactor CLI listed `--live-plot`, and the Tk graph
rendered sample temperature and flow data. Target-host rollout and live
hardware behavior remain unverified for these changes.
