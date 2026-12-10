# Mini CVD reactor PUDA edge

This edge replaces both the reactor SiLA proxy and the former local C# REST
hardware service. The Python process owns the hardware directly:

- AIBUS temperature controllers on COM6 at 9600 baud.
- MFCs and the upstream Modbus RTU solenoid controller on COM5 at 9600 baud.

No SiLA, gRPC, HTTP helper process, or C# runtime is required.

## Files

| File | Responsibility |
| --- | --- |
| main.py | Environment loading, direct driver construction, NATS, and edge lifecycle. |
| driver.py | PUDA commands, state, telemetry, safety gates, and coordination of both serial buses. |
| reactor_core/aibus.py | AIBUS frames, checksums, signed response decoding, and COM6 I/O. |
| reactor_core/mfc.py | MFC ASCII commands, flow conversion, Modbus solenoids, CRC, and COM5 I/O. |
| reactor_core/temperature.py | Zone scale discovery, temperature programs, cooldown, heat state, and registers. |
| config/mfc_channels.json | MFC address, gas, and configured full scale. |
| config/reactor_zones.json | Zone name, AIBUS address, and fallback scale. |

## Setup

Copy the environment template and verify both ports:

~~~powershell
Copy-Item .env.example .env
uv sync --locked
uv run pytest -q
uv run python main.py
~~~

The edge must be the only process using COM5 and COM6. Stop the former SiLA and
C# services before starting it.

At startup the edge:

1. Opens COM6 and reads each temperature controller's AIBUS dPt scaling.
2. Opens COM5 and switches every MFC to digital RS-485 control.
3. Reads each MFC's device full scale, falling back to the configured value only
   when the RFS query fails.
4. Connects to NATS only after direct controller initialization succeeds.

## Temperature program completion

The `temperature` and `gas_flow` streams publish the zones or channels
that returned readings on each poll. If every read in a stream fails, that
poll produces no sample. The edge logs changed read errors and recoveries.

The final ramp reaches the last recipe temperature. The controller then
executes a program stop so the reactor cools passively. Before deploying,
verify that the installed firmware interprets program time `-121.0` as STOP
and that heater output turns off at the end of a test program.

PUDA filters AL1 after a driver-started recipe when the controller reports
STOP and zero heater output. Reporting resumes at 25 ?C, after manual
heating control, or when the driver restarts. Other alarm flags remain visible.

## Safety

- Temperature programs default to a 1050 C stable working limit.
- The 1050-1100 C range requires
  REACTOR_ALLOW_UNSTABLE_TEMPERATURE=true.
- Temperatures above 1100 C are always rejected.
- Raw register writes are disabled unless
  REACTOR_ALLOW_RAW_REGISTER_WRITE=true.
- Positive MFC setpoints below 2% of device full scale are rejected.
- Solenoid writes require the exact eight-byte Modbus FC05 echo.
- Temperature-program partial writes issue a stop command.
- Emergency stop attempts to stop both temperature zones and close all three
  upstream gas solenoids.

`start_heating` requires PUDA confirmation. PUDA issues no confirmation prompt
for `set_flow_rate`, `open_valve`, `set_zone_temperature`, or `set_register`.
The runtime limits and configuration opt-ins above still apply. Source-only
tests do not prove hardware readiness.


## Live monitoring

Run `uv run python main.py --live-plot` or
`mini-cvd-reactor.bat --live-plot` from the edge folder. The graph requires
Tkinter and an interactive desktop. It shows up to ten minutes of measured
zone temperatures in degrees Celsius and channel flows in sccm from the existing
telemetry polls. Closing the graph leaves the edge running.
