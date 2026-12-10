# Mini CVD loader PUDA edge

One process runs the `mini-cvd-loader` and `mini_cvd_force_sensor` PUDA
machine IDs. It owns the GRBL loader on COM9 and the two Modbus RTU force
sensors on COM7 and COM3. The loader reads the same local sensor services
used by the force-sensor commands and telemetry.

Set `ENABLE_FORCE_SENSORS=false` in the loader's `.env` to run only the
loader. In this mode, the standalone force-sensor Edge can own COM7 and COM3,
and the loader's `move_until_force` command requires combined mode.

For combined mode, configure the `.env` files in both Edge folders. Verify the three distinct
COM ports, sensor scales, and taught positions. Stop the previous loader
and standalone force-sensor processes before starting this launcher:

```powershell
.\mini-cvd-loader.bat
```

Check both PUDA machine IDs and verify `get_status` on the loader and
`read_force` on each sensor side before commissioning `move_until_force`.
The `loader` stream publishes parsed GRBL status every two seconds. When
GRBL reports position, `MPos` holds machine coordinates or `WPos` holds work
coordinates. X maps to `LEFT`, Y to `POWDER`, and Z to `RIGHT`.

PUDA issues no confirmation prompt for `home`. Clear the selected axis's
travel path before homing. The command reports `POWDER` (Y) as skipped.

`move_until_force` requires a homed LEFT or RIGHT axis, a connected local sensor,
and a validated travel path, feedrate, and force threshold. To roll back
to separate processes, stop the combined launcher before reclaiming the
three ports.
