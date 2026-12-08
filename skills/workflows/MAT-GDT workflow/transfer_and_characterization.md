# Transfer and photoluminescence characterization

Use `dobot-mg400` for sample transport and `photoluminescence` for bright-field imaging and PL spectroscopy. The sample moves from `CVD/A1` to the optical stage, is measured, and returns to `Wafer/A1`.

The Dobot parameter is `z_safe`. Use `z_safe=40` for wafer, CVD, `PL/A1`, and home moves. That is the clearance configured on the `dobot-mg400` edge. Vacuum is `set_digital_output(index=1, status, immediate=true)`. Choose `status` only after the wired polarity is verified, then confirm the physical grip or release before the next move.

## Pre-checks and stage homing

1. Read `dobot-mg400.get_robot_mode` and `read_feedback`. Read `stage_info`, `camera_info`, `spectrometer_info`, `led_info`, `led_status`, `shutter_status(channel=1)`, `shutter_status(channel=2)`, and `lac_status`. `shutter_status` requires a channel, and the controller accepts only channels 1 and 2.
2. Confirm the loader and Qubot are at their home clearance poses and the cooled sample is ready at `CVD/A1`.
3. Call `stage_xy_home` when this edge session is not already homed. `stage_xy_to_catch` and `stage_xy_to_scan` require that session homing.
4. When authorized, call `initialize_robot(speed_factor)`. The default speed factor is 10. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)` if the robot is not already clear. Dobot `home` uses the same clearance.

## Transfer from CVD to the PL stage

1. `stage_xy_to_catch` and check the stage before the Dobot enters the shared space.
2. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="CVD", well="A1", z_safe=40)`. At `CVD/A1`, activate the vacuum pickup with `set_digital_output(index=1, status, immediate=true)` and confirm the sample is held before leaving.
3. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="PL", well="A1", z_safe=40)`. At `PL/A1`, release the vacuum with `set_digital_output(index=1, status, immediate=true)` and confirm the sample is on the stage before leaving.
4. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)`. Leave the vacuum released. Confirm the arm is clear before the stage moves.

## Optical acquisition

1. `stage_xy_to_scan` only after the robot is clear.
2. Bright-field imaging: `lac_move_to(target="WHITE_LIGHT")` and confirm `lac_status`. That alias is 35%. `close_shutter(channel=1)` and `open_shutter(channel=2)`, then confirm both with `shutter_status`.
3. `switch_led_output(enabled=true)` only turns the output on or off. It has no current argument, so the requested 0.15 A cannot be sent with this command. Read `led_status` and confirm `current_setpoint` is the approved current before enabling the output. Confirm the enabled state with `led_status`.
4. `camera_capture` requires `exposure_ms` and has no default exposure. Pass the approved exposure and leave the other arguments at the driver defaults, including `led_on=false`. Record `file_path`. Then `switch_led_output(enabled=false)` and confirm `led_status`.
5. PL spectroscopy: `lac_move_to(target="LASER")` and confirm `lac_status`. That alias is 95%. `open_shutter(channel=1)` and `close_shutter(channel=2)`, then confirm both with `shutter_status`.
6. `spectrometer_measure_once(integration_time_ms=30, averages=5)`. Record `plot_file`, `csv_file`, and `points`.
7. `close_shutter(channel=1)`, confirm the LED is off with `switch_led_output(enabled=false)` if needed, and record `shutter_status` for both channels and `led_status`.

## Sample return

1. Confirm the LED is off and both shutters are closed. `stage_xy_to_catch` and verify the stage before pickup.
2. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="PL", well="A1", z_safe=40)`. At `PL/A1`, activate the vacuum pickup with `set_digital_output(index=1, status, immediate=true)` and confirm the sample is held before leaving.
3. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Wafer", well="A1", z_safe=40)`. At `Wafer/A1`, release the vacuum with `set_digital_output(index=1, status, immediate=true)` and confirm the sample is in the wafer slot before leaving.
4. Move `dobot-mg400` with `dobot-mg400.go_to_configured_position(slot="Home", well="A1", z_safe=40)`. Leave the vacuum released.
5. Record final custody at `Wafer/A1`, the acquisition paths, and that the robot and stage are clear.

## Safety & Exception Handling

On grip loss, a shutter or LED mismatch, or an acquisition failure, stop the sequence. Close both shutters, turn the LED off, and record the last verified sample location and output states before recovery.
