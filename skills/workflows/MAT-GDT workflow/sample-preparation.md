# Sample preparation

Use this phase for the Mini CVD Qubot, loader, and powder dispenser. Confirm which of the liquid and powder branches the operator selected and who owns the shared fixture before any move.

## Liquid branch

1. Check `mini-cvd-qubot.get_status`, `get_deck`, `get_labware_position(slot, well)`, and `pipette_status`. Verify the source, target, and tip rack against the physically installed labware. Confirm the gantry and the pipette separately. `go_to_configured_position` requires `home(timeout)` to succeed in this edge session. `pipette_initialize_zero` requires a removed tip and operator confirmation, and aspiration or dispensing requires that initialization.
2. Use `go_to_configured_position(slot, well, z_safe, timeout)` with approved taught points from `Tiprack`, `Vialrack`, `CVD/A1`, and `Home/A1`. Each call waits until idle, raises Z to `z_safe` (default `-50`), travels in XY, then descends to the taught Z. A taught position establishes XYZ only. Tip attachment requires the approved operator procedure. Confirm the sample and tool state before liquid handling.
3. Use `pipette_aspirate_steps(steps)` and `pipette_dispense_steps(steps)` for the approved transfer. `steps` is one integer of at least 2. The configured rLine 5–200 µL hardware reports 0.5 µL per step, and the driver rejects a transfer outside its tracked contents or capacity. Check `pipette_status` before the next handoff.
4. When the recipe calls for the loader at the liquid station, home the RIGHT axis with `mini-cvd-loader.home(axis="RIGHT")` in this edge session, then use `go_to_configured_position(slot="Liquid", axis="Z")` after the shared fixture is clear. Physical `Z` maps to the RIGHT axis. Return the Qubot to the agreed clearance position, such as taught `Home/A1` when that pose is selected, after transfer.

The current PUDA Qubot schema has no separate speed, blowout, or tip-eject command. If a selected method depends on any of those operations, record the missing step and obtain an approved manual handoff or a supported procedure. A visit to a tip-eject waypoint establishes position only.

## Powder branch

1. Check `mini-cvd-loader.get_status` and `mini-cvd-dispenser.get_status`. Verify the vessel and the agreed loader path to the Powder station. `home(axis)` takes `LEFT`, `RIGHT`, or `POWDER`, and a later move requires that session homing. `go_to_configured_position(slot, axis)` takes physical `X`, `Y`, or `Z`, which map to `LEFT`, `POWDER`, and `RIGHT`. Resolve the taught table with `get_configured_positions`. The current table includes `Powder/X`, `Powder/Y`, `Home/Y`, `CVD/Z`, and `CVD/X`.
2. Use `mini-cvd-dispenser.dose_once` for one cycle or `dose(cycles)` for 1 to 99 cycles. `dose` returns the requested count, completed cycles, and a `completed` or `unverified` state. `dose_once` returns after that single cycle. Follow the `dose_progress` stream during a multi-cycle dose. `get_status` reports pause, vibration, firmware, and the cumulative `cycle_count`. After a timeout or uncertain completion, verify the vessel and the dose result before considering a retry.
3. Continue only once the dispense outcome and fixture clearance are verified. If force evidence is requested, use `mini_cvd_force_sensor.read_force(side)` with `side` set to `LEFT` or `RIGHT`. That reading includes stability, alarm status, and error flags. The force reading is supporting evidence.
