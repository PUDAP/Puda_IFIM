# Precursor loading and synthesis

Use this phase for substrate loading, liquid and powder precursor dispensing, and the demo reactor run. The machines are `dobot-mg400`, `mini-cvd-qubot`, `mini-cvd-loader`, `mini-cvd-dispenser`, and `mini-cvd-reactor`.

The Dobot parameter is `z_safe`, not `safe_Z`. Use `z_safe=40` for wafer, CVD, and Dobot home moves. That is the clearance configured on the `dobot-mg400` edge. Qubot moves use `z_safe=-10`, the clearance configured on the `mini-cvd-qubot` edge. Vacuum is `set_digital_output(index=1, status, immediate=true)` so the output changes at the current pose. Choose `status` only after the wired polarity is verified, then confirm the physical grip or release before the next move.

## Pre-checks and homing

1. Read `mini-cvd-qubot.get_status`, `get_deck`, and `pipette_status`; `mini-cvd-loader.get_status`; `mini-cvd-dispenser.get_status`; and `dobot-mg400.get_robot_mode` and `read_feedback`. Confirm `Tiprack`, `Vialrack`, `Wafer/A1`, and `CVD/A1` against the installed labware and confirm shared-fixture clearance. Dispenser `get_status` returns pause, vibration, firmware, and cumulative `cycle_count`. It does not report an alarm or a ready flag.
2. Home the loader with `home(axis="LEFT")` and `home(axis="RIGHT")`. `home(axis="POWDER")` returns skipped and does not record Y. Physical `X`, `Y`, and `Z` map to `LEFT`, `POWDER`, and `RIGHT`.
3. Read the Qubot machine-state field `homed`. `get_status` reports GRBL state and position and does not include that flag. Call `home(timeout)` only when `homed` is false. Startup with `QUBOT_HOME_ON_STARTUP` already runs `home()` before the edge connects.
4. Confirm the pipette tip is already off before the first `pipette_initialize_zero`. That command requires a removed tip, zeros the piston, and moves it to the liquid-handling home. `pipette_eject_tip` requires a pipette that is already initialized, so it cannot be the step that clears a tip before the first zero.
5. When authorized, call `dobot-mg400.initialize_robot(speed_factor)`. The default speed factor is 10. Then move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)`. Dobot `home` uses the same clearance.

## Substrate loading

1. Confirm `CVD/A1` is clear.
2. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Wafer", well="A1", z_safe=40)`. At `Wafer/A1`, activate the vacuum pickup with `set_digital_output(index=1, status, immediate=true)` and confirm the substrate is held before leaving.
3. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="CVD", well="A1", z_safe=40)`. At `CVD/A1`, drop the vacuum with `set_digital_output(index=1, status, immediate=true)` and confirm the substrate is in the reactor before leaving.
4. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)`. Leave the vacuum dropped and confirm the arm is clear.

## Liquid precursor

1. Confirm `pipette_status` is initialized, the tracked volume is known, and the Qubot path is clear.
2. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Tiprack", well="A1", z_safe=-10, timeout=30)` and attach the tip by the approved operator procedure. A taught move establishes XYZ only. For an XY target the gantry travels at the higher of the current Z and `z_safe`, then moves Z to the taught height.
3. Move to the source vial. The current vial rack has no `A1` well. Its taught wells are `A2`, `A3`, `A4`, `B2`, `B3`, and `B4`, and `A2` is the origin well. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Vialrack", well="A2", z_safe=-10, timeout=30)` unless the operator selects another well from that list.
4. `pipette_aspirate_steps(steps=40)`. The rLine 5–200 µL pipette uses 0.5 µL per step, so 40 steps is 20 µL. The driver rejects fewer than 2 steps or a volume outside the tracked capacity.
5. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="CVD", well="A1", z_safe=-10, timeout=30)`, then `pipette_dispense_steps(steps=40)`. This dispense empties the tracked volume, sets outward speed to level 1, and the driver already runs a blowout to the liquid-handling home.
6. `pipette_blow_out` is the separate blowout requested by this workflow. It runs after that automatic blowout and clears the tracked volume.
7. Move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Tiprack", well="A1E", z_safe=-10, timeout=30)`, then `pipette_eject_tip`. Ejecting also clears the tracked volume.
8. `pipette_initialize_zero` with the tip removed, then move `mini-cvd-qubot` with `mini-cvd-qubot.go_to_configured_position(slot="Home", well="A1", z_safe=-10, timeout=30)` and confirm the gantry is clear.

## Powder precursor

1. Confirm the Qubot is at `Home/A1` and the dispenser `get_status` call returned.
2. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="CVD", axis="Z")` after `RIGHT` is homed in this session.
3. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="Powder", axis="X")` after `LEFT` is homed in this session.
4. `mini-cvd-dispenser.dose(cycles=2)`. Follow the `dose_progress` stream. Continue only when the result state is `completed`, both cycles are confirmed, and the vessel state is verified.
5. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="CVD", axis="X")` and confirm reactor alignment.

## Reactor

1. Read `health`, `get_zone_status(zone="zoneA")`, and `get_channel_status(channel="mfc2")`. Confirm closure and purge state. `mfc2` is Ar with a full scale of 200 sccm. The requested 20 sccm is 10% of full scale, inside the allowed range from 2% through full scale. A positive flow below 2% of full scale is rejected.
2. `open_valve(channel="mfc2")`, then `set_flow_rate(channel="mfc2", target_flow_rate=20)`. Confirm the flow with `get_gas_flow_rates`.
3. Run the demo profile with `set_zone_temperature(zone="zoneA", steps=[{"targetTemperature": 25, "rampTime": 1}, {"targetTemperature": 50, "rampTime": 1}, {"targetTemperature": 50, "rampTime": 1}])`. Each step needs `targetTemperature` and `rampTime` in minutes. This call writes the program and starts heating. Monitor `get_heating_status(zone="zoneA")` and `get_zone_temperatures`. The `temperature` and `gas_flow` streams can omit a zone or channel that failed, so use the commands for the cooldown decision.
4. After the profile finishes, `stop_heating(zone="zoneA")`. Continue when `get_zone_status(zone="zoneA")` reports `actualTemperature` at or below 30 °C.
5. `set_flow_rate(channel="mfc2", target_flow_rate=0)`, then `close_valve(channel="mfc2")`. Confirm both with `get_channel_status(channel="mfc2")`.
6. Move `mini-cvd-loader` with `mini-cvd-loader.go_to_configured_position(slot="Home", axis="Z")` and confirm clearance for pickup.

## Safety & Exception Handling

On grip loss, an unverified dose, a valve or MFC fault, or a temperature alarm, stop the dependent steps. Use `emergency_stop` when the reactor must be stopped: it stops every zone and closes every upstream solenoid. Record the last verified sample location and device states before recovery.
