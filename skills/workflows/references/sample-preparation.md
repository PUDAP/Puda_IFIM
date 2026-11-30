# Sample preparation

Use this phase for the Mini CVD Qubot, loader, and powder dispenser. Confirm which of the liquid and powder branches the operator selected and who owns the shared fixture before any move.

## Liquid branch

1. Check `mini-cvd-qubot.get_status`, `get_deck`, `get_labware_position(slot, well)`, and `pipette_status`. Verify the source, target, and tip rack against the physically installed labware. Confirm both the gantry's homing state and the pipette's session initialization separately. `pipette_initialize_zero` requires a removed tip and operator confirmation.
2. Use `go_to_configured_position(slot, well, z_safe, timeout)` with approved taught points from `Tiprack`, `Vialrack`, and `CVD`. A taught position establishes XYZ only. Tip attachment requires the approved operator procedure. Confirm the sample and tool state before liquid handling.
3. Use `pipette_aspirate_steps(steps)` and `pipette_dispense_steps(steps)` for the approved transfer. The configured rLine 5–200 µL hardware reports 0.5 µL per step. Confirm the calibrated transfer amount and the tracked contents. Check pipette status before the next handoff.
4. When the recipe calls for the loader at the liquid station, use `mini-cvd-loader.go_to_configured_position(slot="Liquid", axis="Z")` after confirming that axis is homed and the shared fixture is clear. Return the Qubot to the agreed clearance position after transfer.

The current PUDA Qubot schema has no separate speed, blowout, or tip-eject command. If a selected method depends on any of those operations, record the missing step and obtain an approved manual handoff or a supported procedure. A visit to a tip-eject waypoint establishes position only.

## Powder branch

1. Check `mini-cvd-loader.get_status` and `mini-cvd-dispenser.get_status`. Verify the vessel, the loader's relevant homed axes, and the agreed loader path to the Powder station. The loader advertises `go_to_configured_position(slot, axis)` for `Powder/X` and `Powder/Y`, and exposes `Home/Y`, `CVD/Z`, and `CVD/X` for subsequent handoffs.
2. Use `mini-cvd-dispenser.dose_once` for one cycle or `dose(cycles)` if the approved method calls for more. Record the command result and a fresh dispenser readback. After a timeout or uncertain completion, verify the vessel and last cycle before considering a retry.
3. Continue only once the dispense outcome and fixture clearance are verified. If force evidence is requested, use `mini_cvd_force_sensor.read_force(side)` and record the side, stability, and alarm flags. The force reading is supporting evidence.
