# Reactor processing

Use this phase for an operator-approved Mini CVD reactor job. The current edge is `mini-cvd-reactor`. Its AIBUS temperature and MFC/solenoid links must both be ready for a combined process.

1. Read `health`, `get_zone_status(zone)`, and `get_channel_status(channel)`. Confirm the actual channel and zone identifiers, gas, flow limits, reactor closure and purge state, and reviewed temperature program before planning outputs.
2. Map the approved gas plan to the advertised `open_valve(channel)`, `set_flow_rate(channel, target_flow_rate)`, and closing controls. Confirm channel type and units from the live schema. The approved recipe determines valve sequencing.
3. Use `set_zone_temperature(zone, steps)` for the approved profile. The current driver programs and starts heating in this call. Check `get_heating_status(zone)`, `temperature`, and `gas_flow` against the expected state during the process window.
4. Verify the approved flow and heating end states before handing the sample back to the loader. Use specifically authorized reactor controls for the planned end state and confirm it with fresh readbacks. Use loader `go_to_configured_position` with the approved axes and taught stations only after clearance is verified.

On an alarm or uncertain command outcome, stop dependent steps and follow the operator-approved reactor recovery. A fixed wait alone does not establish temperature, gas flow, or a safe handoff.
