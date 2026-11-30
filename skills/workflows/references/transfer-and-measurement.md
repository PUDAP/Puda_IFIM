# Transfer and photoluminescence measurement

Use `dobot-mg400` for sample transport and `photoluminescence` for the optical station. The normal sequence is CVD pickup, placement on the photoluminescence stage, measurement, then return to the approved wafer location.

## Transfer to the optical stage

1. Verify the loader and Qubot are clear, that the sample is ready at the reactor handoff, and that the photoluminescence stage is homed. Use `photoluminescence.stage_xy_to_catch` for the approved handoff pose. Check the stage state before allowing the Dobot into the shared space.
2. Check `dobot-mg400.get_robot_mode` and `read_feedback`. When required and authorized, use `initialize_robot(speed_factor)`. The command can enable the robot. Resolve the taught `CVD/A1` and `PL/A1` positions against the deployed fixtures.
3. Use `go_to_configured_position(slot, well, z_safe)` for the approved transfer path. The taught move handles its own synchronization. Use `set_digital_output(index, status, immediate)` for the vacuum only after verifying the wired output and polarity. Confirm the physical grip and release at their respective locations before proceeding.
4. Confirm the robot is clear before moving the stage to scan. Use `home` only when the verified robot path permits it.

## Acquire and return

1. Use `stage_info`, `camera_info`, and `spectrometer_info` to verify the measurement devices. Move to `stage_xy_to_scan` and use `lac_move_to(target)` only if the reviewed optical method requires it.
2. Apply the approved shutter channel and LED output using `open_shutter(channel, timeout)` and `switch_led_output(enabled)` under the optical safety requirements. Use `camera_capture` with the arguments the current driver advertises and `spectrometer_measure_once(integration_time_ms, averages)` for the approved acquisition. Record the returned file path and spectrometer result. Treat unsupported legacy camera settings as a method gap.
3. Verify the optical outputs are in the approved handoff state using the appropriate LED and shutter controls and readbacks. Confirm that the stage is safe to move, then use `stage_xy_to_catch` and verify it before robot pickup.
4. Transfer from `PL/A1` to the operator-approved wafer location, such as the taught `Wafer/B2` when selected for this run. Check grip, release, and final custody. Verify the robot and stage are clear for the next job.

On loss of grip, an acquisition failure, or an uncertain handoff, stop the dependent sequence. Record the last verified sample location and output states before attempting recovery.
