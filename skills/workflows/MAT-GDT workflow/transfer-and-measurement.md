# Transfer and photoluminescence measurement

Use `dobot-mg400` for sample transport and `photoluminescence` for the optical station. The normal sequence is CVD pickup, placement on the photoluminescence stage, measurement, then return to the approved wafer location.

## Transfer to the optical stage

1. Verify the loader and Qubot are clear and that the sample is ready at the reactor handoff. Home the photoluminescence XY stage with `stage_xy_home` when this edge session is not already homed. `stage_xy_to_catch`, `stage_xy_to_scan`, and `stage_xy_move(x_mm, y_mm)` require that session homing to succeed. Use `stage_xy_to_catch` for the approved handoff pose. Check the stage state before allowing the Dobot into the shared space.
2. Check `dobot-mg400.get_robot_mode` and `read_feedback`. When required and authorized, use `initialize_robot(speed_factor)`. The command can enable the robot. Resolve taught poses with `get_configured_positions`. Pickup, stage, and wafer targets are separate `slot` and `well` pairs, including `CVD/A1`, `PL/A1`, and the selected wafer well.
3. Call `go_to_configured_position(slot, well, z_safe)` once per taught pose. Each call syncs, lifts to `z_safe`, travels in XY and R, then descends in Z. Vacuum is a separate `set_digital_output(index, status, immediate)` call. At `CVD/A1`, grip and confirm the sample is held before leaving. The driver documents vacuum on digital output 1. Choose `status` only after the wired polarity is verified. `immediate` false queues the output, and `immediate` true applies it at once. Then move to `PL/A1` and release there. Confirm the physical release before the robot leaves the stage.
4. Confirm the robot is clear before `stage_xy_to_scan`. Dobot `home` moves to the taught `Home/A1` pose with the same safe-Z approach. Use it only when that path is clear.

## Acquire and return

1. Use `stage_info`, `camera_info`, and `spectrometer_info` to verify the measurement devices. Use `led_info`, `led_status`, `shutter_status(channel)`, and `lac_status` when those devices are in the run. Move with `stage_xy_to_scan`. Use `lac_move_to(target)` only if the reviewed optical method requires it. `target` is a percentage or a named alias.
2. Apply the approved shutter channel and LED output using `open_shutter(channel, timeout)` and `switch_led_output(enabled)` under the optical safety requirements. `camera_capture` requires `exposure_ms` and returns `file_path`. Pass only the optional arguments the method needs: file format, gain, binning, frame rate, bit depth, ROI, black level, hot-pixel threshold, poll timeout, camera status LED, color space, and white balance. Use `spectrometer_measure_once(integration_time_ms, averages)` and record `plot_file`, `csv_file`, and `points`.
3. Return the optical outputs to the approved handoff state with `switch_led_output(enabled)` and `close_shutter(channel, timeout)`. Confirm them with `led_status` and `shutter_status(channel)`. Confirm that the stage is safe to move, then use `stage_xy_to_catch` and verify it before robot pickup.
4. Grip at `PL/A1` with `set_digital_output`, move with `go_to_configured_position` to the operator-approved wafer location, such as the taught `Wafer/B2` when selected for this run, and release there. Check grip, release, and final custody. Verify the robot and stage are clear for the next job.

On loss of grip, an acquisition failure, or an uncertain handoff, stop the dependent sequence. Record the last verified sample location and output states before attempting recovery.
