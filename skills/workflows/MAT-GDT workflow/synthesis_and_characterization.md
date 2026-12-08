# Synthesis and characterization

Run precursor loading and synthesis, then transfer and characterization, as one job. Use the same command signatures as [Precursor loading and synthesis](precursor_loading_and_synthesis.md) and [Transfer and characterization](transfer_and_characterization.md). Keep each machine out of a shared fixture until its current owner is clear.

The Dobot parameter is `z_safe`. Use `z_safe=40` for every Dobot move, including wafer, CVD, `PL/A1`, and home. That is the clearance configured on the `dobot-mg400` edge. Qubot moves use `z_safe=-10`, the clearance configured on the `mini-cvd-qubot` edge. Vacuum is `set_digital_output(index=1, status, immediate=true)` after the wired polarity is verified. Confirm each physical grip and release before the next move.

## Global pre-checks and homing

1. Read `mini-cvd-qubot.get_status`, `get_deck`, and `pipette_status`; `mini-cvd-loader.get_status`; `mini-cvd-dispenser.get_status`; `mini-cvd-reactor.health`, `get_zone_status(zone="zoneA")`, and `get_channel_status(channel="mfc2")`; `dobot-mg400.get_robot_mode` and `read_feedback`; and `stage_info`, `camera_info`, `spectrometer_info`, `led_status`, `shutter_status(channel=1)`, `shutter_status(channel=2)`, and `lac_status`.
2. Confirm `Wafer/A1`, `Tiprack`, the vial rack, `CVD/A1`, and `PL/A1`, and confirm shared-fixture clearance. The vial rack has no `A1` well. Its origin well is `A2`.
3. Loader: `home(axis="LEFT")` and `home(axis="RIGHT")`. `home(axis="POWDER")` returns skipped and does not record Y.
4. Qubot: read machine-state `homed` and call `home(timeout)` only when it is false. Confirm the tip is already off, then `pipette_initialize_zero`. `pipette_eject_tip` cannot precede the first zero because it requires an initialized pipette.
5. PL stage: `stage_xy_home` when this session is not already homed.
6. Dobot: `dobot-mg400.initialize_robot(speed_factor)` when authorized, then move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)`.

## Substrate loading

1. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Wafer", well="A1", z_safe=40)`, grip, and confirm the hold.
2. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="CVD", well="A1", z_safe=40)`, release, and confirm placement.
3. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)` and confirm the arm is clear.

## Precursor loading

1. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Tiprack", well="A1", z_safe=-10)` and attach the tip by the approved procedure.
2. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Vialrack", well="A2", z_safe=-10)`, then `pipette_aspirate_steps(steps=40)`.
3. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="CVD", well="A1", z_safe=-10)`, then `pipette_dispense_steps(steps=40)`. That full dispense already blowouts. Then call the requested `pipette_blow_out`, which clears the tracked volume.
4. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Tiprack", well="A1E", z_safe=-10)`, `pipette_eject_tip`, then `pipette_initialize_zero` with the tip removed.
5. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Home", well="A1", z_safe=-10)` and confirm the gantry is clear.
6. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="CVD", axis="Z")`, then `mini-cvd-loader.go_to_configured_position(slot="Powder", axis="X")`.
7. `mini-cvd-dispenser.dose(cycles=2)`. Continue only when `dose_progress` and the command result show both cycles `completed` and the vessel is verified.
8. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="CVD", axis="X")` and confirm reactor alignment.

## Mini-CVD synthesis

1. Confirm `health`, `zoneA`, and that 20 sccm is within 2% through 100% of the `mfc2` full scale. The deployed `mfc2` full scale is 200 sccm.
2. `open_valve(channel="mfc2")`, `set_flow_rate(channel="mfc2", target_flow_rate=20)`, and confirm `get_gas_flow_rates`.
3. `set_zone_temperature(zone="zoneA", steps=[{"targetTemperature": 25, "rampTime": 1}, {"targetTemperature": 50, "rampTime": 1}, {"targetTemperature": 50, "rampTime": 1}])`. This demo call programs and starts heating. Monitor `get_heating_status(zone="zoneA")` and `get_zone_temperatures`.
4. `stop_heating(zone="zoneA")` after the profile finishes. Continue when `get_zone_status(zone="zoneA")` reports `actualTemperature` at or below 30 °C.
5. `set_flow_rate(channel="mfc2", target_flow_rate=0)`, `close_valve(channel="mfc2")`, and confirm `get_channel_status(channel="mfc2")`.
6. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="Home", axis="Z")` and confirm pickup clearance.

## Transfer, characterization, and return

1. `stage_xy_to_catch`. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="CVD", well="A1", z_safe=40)`, activate the vacuum pickup with `set_digital_output(index=1, status, immediate=true)`, and confirm the hold. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="PL", well="A1", z_safe=40)`, release the vacuum with the same command, and confirm placement. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)` and leave the vacuum released. Confirm the arm is clear.
2. `stage_xy_to_scan`. `lac_move_to(target="WHITE_LIGHT")`, `close_shutter(channel=1)`, `open_shutter(channel=2)`, and confirm `lac_status` and `shutter_status`.
3. Confirm `led_status.current_setpoint` is the approved current. `switch_led_output(enabled=true)` cannot set 0.15 A. `camera_capture` requires the approved `exposure_ms`. Record `file_path`, then `switch_led_output(enabled=false)`.
4. `lac_move_to(target="LASER")`, `open_shutter(channel=1)`, `close_shutter(channel=2)`, and confirm the statuses. `spectrometer_measure_once(integration_time_ms=30, averages=5)`. Record `plot_file`, `csv_file`, and `points`.
5. `close_shutter(channel=1)` and confirm the LED is off. Record `shutter_status` and `led_status`.
6. `stage_xy_to_catch`. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="PL", well="A1", z_safe=40)`, activate the vacuum pickup with `set_digital_output(index=1, status, immediate=true)`, and confirm the hold. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Wafer", well="A1", z_safe=40)`, release the vacuum with the same command, and confirm placement. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)` and leave the vacuum released.
7. Record final custody at `Wafer/A1`, the acquisition paths, and that every machine is clear.

On grip loss, an unverified dose, a shutter or LED mismatch, or a reactor alarm, stop the dependent steps. Use `emergency_stop` when the reactor must be stopped. Close both shutters, turn the LED off, and record the last verified sample location and device states before recovery.
