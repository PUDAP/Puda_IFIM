# IFIM machine integration map

This map records how the supplied SiLA implementation reached each physical
machine and how the replacement PUDA edge now reaches the same hardware layer.
SiLA XML and generated gRPC code are reference inputs only and are not runtime
dependencies of the new edges.

## Host topology

| Host | Machine | Previous route | PUDA route |
| --- | --- | --- | --- |
| PC 102 `192.109.209.102` | Mini CVD reactor | SiLA `:61000` to local REST `:5000` | PUDA edge directly to AIBUS COM6 and MFC/solenoid COM5 |
| PC 102 | Loader | LoaderForce SiLA `:50052` | Combined loader and force-sensor process serves `mini-cvd-loader` on COM9 |
| PC 102 | Force sensors | LoaderForce SiLA `:50052` | Same process serves `mini_cvd_force_sensor` on left COM7 and right COM3 |
| PC 102 | Qubot and rLine end effector | Qubot SiLA `:50054` and prior pipette integration | `mini-cvd-qubot` owns GRBL COM4 and rLine COM8 |
| PC 102 | Powder dispenser | SiLA `:50053` to COM10 | PUDA edge directly to COM10 |
| PC 101 `192.109.209.101` | Dobot MG400 | SiLA `:50053` to robot `192.109.209.8` | PUDA edge directly to TCP 29999, 30003, 30004 |
| PC 101 | Photoluminescence stack | SiLA `:50052` to vendor SDKs, USB, and serial | PUDA edge directly to those hardware APIs |

## Mini CVD dispenser

Direct transport: USB serial, 19200 baud, fixed five-byte frames with start
`0xEF`, command, data, checksum, and end `0xFE`.

PUDA commands cover dose, single-dose, pause time, vibration level, vibration
time, and complete status. `get_status` combines both controller queries.
`dose` requires PUDA confirmation and reports progress after each
controller-confirmed cycle. `dose_once` runs without that prompt.

## Mini CVD loader

`mini-cvd-loader` owns the GRBL connection on COM9. It provides status, homing,
absolute and relative motion, feedrate, and taught positions. Motion requires
homing in the current edge session. The two-second `loader` stream includes
the coordinates GRBL reports in `MPos` or `WPos`. The combined launcher gives
`move_until_force` direct local access to the left and right sensor services
without routing the stop loop over NATS.

## Mini CVD force sensors

Both Modbus RTU sensors share the `mini_cvd_force_sensor` machine ID. Each sensor
has its own serial session. Call `read_force` with the side shown below to read
force, stability, alarm status, and error flags.

| Side | PC 102 port | Telemetry stream |
| --- | --- | --- |
| `LEFT` | COM7 | `force_left` |
| `RIGHT` | COM3 | `force_right` |

## Mini CVD Qubot

The rLine pipette is the Qubot end effector. Its framed serial connection on
COM8 provides `pipette_status`, `pipette_initialize_zero`,
`pipette_aspirate_steps`, and `pipette_dispense_steps` on `mini-cvd-qubot`.
Opening the pipette port leaves the piston stationary. The PC 102 configuration
observed on December 3 enables gantry homing, 50% rapid override, and pipette
zeroing at startup. Clear the gantry travel area and remove the pipette tip
before restarting with these settings. Aspiration and dispensing require
successful zeroing and a known volume in the current session.

Direct transport: GRBL serial on COM4 at 115200 baud. The five former feature
groups map to connection/status, real-time controls, motion and taught
positions, overrides, and GRBL settings. Raw G-code is disabled by default.
Feed and spindle overrides accept signed percentage-point adjustments and have
separate reset commands. The `position` stream publishes live machine XYZ in
millimetres every two seconds when coordinates are available. A timed-out
GRBL status read can be retried once. If status remains unknown, the driver
clears cached coordinates and invalidates homing.

## Mini CVD reactor

The Python PUDA edge now owns both reactor serial buses directly. The former
local C# REST service has been removed.

| Hardware group | PUDA capabilities |
| --- | --- |
| MFC channels `mfc1` H2 20 sccm, `mfc2` Ar 200 sccm, `mfc3` N2 200 sccm | Status, setpoint, open, close, close all. The upstream on/off solenoids cannot restore PID valve control. |
| Temperature zones `zoneA`, `zoneB` | Status, temperature program, start, stop, hold, heating state, register read/write |
| Reactor safety | Health and emergency stop |

Temperature and gas flow telemetry publish the successful zone or channel
readings from each poll. The reactor edge's optional `--live-plot` flag
displays these measurements on the edge desktop.

Startup opens both ports, reads each zone's AIBUS `dPt` scale, switches all
MFCs to digital control, and queries device full scales. A failed full-scale
query uses the corresponding configured value. The stable temperature limit is
1050 C by default; the 1050-1100 C range and raw register writes require
separate explicit configuration opt-ins.
`start_heating` requires PUDA confirmation. `set_flow_rate`, `open_valve`,
`set_zone_temperature`, and `set_register` run without that prompt.

## Dobot MG400

The four former feature definitions describe one robot:

| Feature group | Direct backend |
| --- | --- |
| Controller | Dashboard TCP 29999 for enable, reset, mode, frames, payload, and motion ratios |
| Motion | Move TCP 30003 for joint, linear, relative, and taught-position motion |
| Feedback | Binary feed TCP 30004 for robot mode, enable state, pose, and joints |
| I/O | Dashboard TCP 29999 for digital, tool, and analog outputs |

Any host running the Dobot edge needs direct TCP reachability to all three
robot ports. PC 101 is the documented host. During December 3 checks, PC 102
could reach NATS but could not reach the robot.

Startup initializes the robot and moves to the taught `Home/A1` pose before
connecting to NATS. With `DOBOT_HOME_ON_STARTUP=false`, motion stays blocked
until `initialize_robot` succeeds in the current edge session.

## Photoluminescence

The six former feature definitions form one integrated PL instrument:

| Feature group | Direct backend |
| --- | --- |
| LAC | Actuonix USB through PyUSB/libusb |
| LED driver | Thorlabs TLDC vendor DLL and VISA resource |
| XY and Z stage | Thorlabs Kinesis .NET SDK through pythonnet |
| Shutter | Thorlabs SC30 serial controller |
| Spectrometer | AvaSpec vendor DLL |
| Camera | Thorlabs TSI Python SDK and native DLLs for discovery, capture with advanced settings, and camera-only SDK disposal |

The edge is Windows-native and opens devices lazily. Vendor DLL paths, serials,
COM ports, travel limits, and output folders are deployment configuration.
XY moves require successful homing. PUDA confirmation remains on XY move
commands, Z piezo adjustments, and LAC moves. See the
[photoluminescence edge README](../edges/photoluminescence/README.md) for the
commands that run without a PUDA confirmation prompt.

## Safety boundary

These packages have passed source and mocked/unit checks only. They have not
connected to NATS or target controllers, moved hardware, switched optical
outputs, changed gas flow, heated the reactor, or handled labware. Those gates
require target-host commissioning with an operator and independent physical
verification.
