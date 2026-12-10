# Edge file architecture

This document describes the runtime layers in the seven IFIM PUDA edges.
Generated virtual environments and Python/test caches are not part of the
architecture.

## Common call path

~~~text
PUDA client -> NATS -> PUDA EdgeRunner -> driver.py -> device driver
            -> serial, TCP, USB, or vendor SDK -> controller
~~~

- **main.py** loads deployment settings, creates the NATS client and driver,
  and starts `EdgeRunner`. During operation, `EdgeRunner` dispatches incoming
  commands to the driver instance.
- **driver.py** is the public PUDA boundary for commands, safety metadata,
  machine state, telemetry, validation, and session interlocks.
- A local core package, shared dependency, or vendor SDK handles the device
  protocol. The PUDA edge owns machine-specific settings and command routing.
- **config/** contains deployment mappings and taught positions requiring
  physical revalidation after fixture changes.

## Common files

| File | Responsibility |
| --- | --- |
| .env.example | Template for NATS and machine settings. The local `.env` is ignored by Git. |
| <machine-id>.bat | Native Windows launcher that starts the edge from its own folder. |
| main.py | Configuration, NATS connection, and process lifecycle. |
| driver.py | PUDA-facing API, safety, telemetry, and device orchestration. |
| pyproject.toml | Python version and dependency declarations. |
| uv.lock | Exact resolved dependency graph. |
| README.md | Machine-specific operator setup and safety notes. |
| tests/ | Hardware-free regression checks, not commissioning evidence. |

## Mini CVD dispenser

~~~text
driver.py -> dispenser_core/service.py
          -> dispenser_core/transport.py -> COM10
~~~

| File | Responsibility |
| --- | --- |
| driver.py | Dose/configuration commands, status telemetry, validation, confirmation, and shutdown. |
| dispenser_core/__init__.py | Public dispenser library exports. |
| dispenser_core/exceptions.py | Connection, busy, protocol, timeout, and dosing errors. |
| dispenser_core/models.py | Command/error enums, serial configuration, and parsed status models. |
| dispenser_core/service.py | Sessions, acknowledgements, dosing cycles, progress, errors, and status queries. |
| dispenser_core/transport.py | Five-byte framing, checksum, receive queue, serial timeouts, and parsing. |
| tests/test_driver.py | Driver validation and delegation using a fake service. |

The service opens COM10 on first use and keeps it open across normal polls and
commands. Shutdown closes the port.

## Mini CVD loader

~~~text
driver.py -> LoaderService -> SerialTransport -> COM9
~~~

### Edge files

| File | Responsibility |
| --- | --- |
| driver.py | Owns loader motion, homed state, safety, and telemetry. |
| config/positions.csv | Named deployment positions. |
| loaderforce_core/positions.py | Loads, validates, resolves, and dispatches taught coordinates. |
| tests/test_positions.py | Validates the position schema. |

### loaderforce_core/common

| File | Responsibility |
| --- | --- |
| __init__.py | Package marker. |
| exceptions.py | Connection, protocol, axis, timeout, and alarm errors. |
| logging.py | Optional standalone core-library logging setup. |

### loaderforce_core/models

| File | Responsibility |
| --- | --- |
| __init__.py | Package marker. |
| config.py | GRBL axis and serial configuration. |
| loader_models.py | Loader connection, homing, position, mode, and error state. |

### loaderforce_core/transport

| File | Responsibility |
| --- | --- |
| __init__.py | Package marker. |
| serial_transport.py | GRBL pyserial connection and line/byte I/O. |

### loaderforce_core/services

| File | Responsibility |
| --- | --- |
| __init__.py | Package marker. |
| loader_service.py | GRBL status, axis mapping, homing, motion, waits, alarms, and reset. Its force-limited helper remains internal and has no PUDA command. |

### loaderforce_core/controllers

| File | Responsibility |
| --- | --- |
| __init__.py | Package marker. |
| loader_controller.py | Stateful convenience facade over LoaderService. |

The PUDA driver uses services directly. Controller facades remain reusable
non-PUDA library APIs.

## Mini CVD force sensors

`mini_cvd_force_sensor` owns both ports. Its `main.py` opens two independent
Modbus sessions using `.env`. Its `driver.py` routes `read_force(side)` and
publishes `force_left` and `force_right` telemetry.

| File in force_sensor_core | Responsibility |
| --- | --- |
| config.py | Defines serial and force decoding settings. |
| service.py | Reads and decodes force, stability, alarm, and error registers. |
| transport.py | Owns one Modbus RTU serial connection. |
| telemetry.py | Defines a force and status snapshot. |
| errors.py | Defines sensor connection and protocol errors. |

Both serial sessions open before NATS connects. The entry point closes the
sessions on shutdown or when startup fails partway through.

## Mini CVD Qubot

~~~text
driver.py +-> qubot.gantry.GrblHALController -> COM4 -> GRBL
          +-> qubot.end_effector.satorius.SatoriusController -> COM8 -> Sartorius rLine
          +-> labware/labware.py -> qubot.labware.Deck -> local rack definitions
~~~

| File | Responsibility |
| --- | --- |
| main.py | Loads Qubot and pipette settings from `.env`, constructs the driver, and starts the PUDA runner. |
| driver.py | Owns both hardware connections, declares the measured GRBL frame, validates firmware and settings, and exposes PUDA commands and telemetry. |
| pyproject.toml and uv.lock | Pin and resolve `qubot-drivers==0.1.2` from PyPI. |
| config/labware-layout.json | Calibrated rack origins, deck slots, and fixed machine-coordinate waypoints. |
| labware/labware.py | Loads definitions by name through the shared deck, adds calibrated origins to well offsets, and validates the resolved coordinates. |
| labware/mini_cvd_tiprack.json and labware/mini_cvd_vialrack.json | Rack-relative XYZ offsets for taught wells. |
| config/positions.csv | Original 57 taught positions. Also supported as a legacy `POSITIONS_FILE` input. |
| tests/test_positions.py | Checks that the JSON layout resolves to all 57 original coordinates. |
| tests/test_pipette.py | Checks controller wiring, labware queries, motion validation, and the pipette initialization gate using mocks. |

Startup reads the gantry firmware and configuration, applies the measured
X/Y/Z limits in software, and verifies the pipette resolution for
`RLineModel.UL_5_200`. Gantry motion requires explicit homing. Aspiration
and dispensing require confirmation and successful pipette zeroing in the
current edge session. Point-to-point X/Y moves use a default -10 mm Z
clearance. The edge can home and zero the pipette before registering with PUDA
when enabled in deployment settings. The `estop` command feed-holds the gantry only.

`Z_ORIGIN` and `TIP_LENGTH` are recorded in `driver.py`. The recorded tip length is
59 mm. The driver does not apply it to labware positions or motion. The
legacy SiLA XML provides piston step positions and gives no physical tip
length.

## Dobot MG400

~~~text
                          +-> dashboard TCP 29999
driver.py -> dobot_core --+-> motion TCP 30003
                          +-> feedback TCP 30004
~~~

| File | Responsibility |
| --- | --- |
| driver.py | Initialization, motion, I/O, feedback telemetry, safety, and shutdown. |
| positions.py | Taught-pose loading, Home pose, and safe-Z motion. |
| config/positions.csv | Deployment Cartesian poses. |
| dobot_core/__init__.py | Public TCP package exports. |
| dobot_core/robot.py | Dashboard/motion sockets, reply errors, binary feedback, connection ownership, and locking. |
| tests/test_positions.py | Confirms Home and position data. |
| tests/test_startup.py | Checks initialization, Home motion, NATS connection order, opt-out, and failure cleanup with a mocked controller. |

## Mini CVD reactor

~~~text
driver.py
        +-> reactor_core/temperature.py -> reactor_core/aibus.py -> COM6
        +-> reactor_core/mfc.py -> COM5
~~~

| File | Responsibility |
| --- | --- |
| driver.py | PUDA orchestration, validation, telemetry, heat, gas, valve, register, and emergency commands. |
| config/mfc_channels.json | MFC addresses, gas identities, and full scales. |
| config/reactor_zones.json | Zone names, AIBUS addresses, and temperature scales. |
| reactor_core/aibus.py | Direct AIBUS framing, checksums, signed response parsing, serialized COM6 access, and register reads/writes. |
| reactor_core/mfc.py | MFC ASCII commands, digital-mode/full-scale initialization, flow conversion, Modbus CRC, solenoid writes, and echo validation on COM5. |
| reactor_core/temperature.py | Zone scale initialization, temperature/alarm status, program encoding, cooldown step, heat controls, and register access. |
| tests/test_driver.py | Frame, checksum, parsing, safety-limit, and temperature-program regression tests without hardware. |

## Photoluminescence

~~~text
driver.py
          +-> LED_system.py -> Thorlabs TLDC DLL
          +-> stage_control.py -> Kinesis .NET SDK
          +-> shutter/shutter.py -> SC30 serial
          +-> LAC/lac.py -> LAC/pylac.py -> Actuonix USB
          +-> spectrometer.py -> AvaSpec_utils/avaspec.py -> AvaSpec DLL
          +-> thorlabs_camera/* -> Thorlabs TSI SDK
~~~

The driver imports vendor layers lazily so edge startup does not require every
SDK to be available.

| File | Responsibility |
| --- | --- |
| driver.py | Unified PUDA device API, safety, telemetry, lazy sessions, and shutdown. |
| config.py | DLL paths, serials, limits, and device defaults. |
| LED_system.py | TLDC discovery, LED identity/current, output, errors, and close. |
| stage_control.py | Kinesis loading, XY discovery/home/motion/limits, and Z voltage. |
| spectrometer.py | AvaSpec discovery, acquisition, timeout, averaging, plot, CSV, and close. |
| LAC/lac.py | High-level actuator state, configuration, limits, aliases, and verified movement. |
| LAC/pylac.py | Low-level Actuonix USB commands and feedback. |
| shutter/shutter.py | SC30 identity, mode, channel, trigger, state, and verified open/close. |
| AvaSpec_utils/avaspec.py | AvaSpec DLL structures and low-level functions. |
| AvaSpec_utils/globals.py | Migrated spectrometer buffers. |
| AvaSpec_utils/Converttextfiletoarray.py | Unused legacy text experiment retained for provenance. |
| AvaSpec_utils/Readfile.py | Unused legacy text experiment retained for provenance. |
| thorlabs_camera/_config.py | Camera DLL, serial, and output settings. |
| thorlabs_camera/sdk_runtime.py | Lazy SDK loading, availability, shared SDKs, and disposal. |
| thorlabs_camera/device_info.py | Camera discovery and capabilities. |
| thorlabs_camera/camera.py | Session, exposure, gain, binning, trigger, acquisition, and color processing. |
| thorlabs_camera/capture_io.py | Output naming, bit-depth conversion, formats, and saving. |
| thorlabs_camera/check.py | Standalone JSON host diagnostic. |
| tests/test_driver.py | Verifies startup without eager vendor imports. |

## Ownership rules

- Add PUDA commands and safety metadata in **driver.py**.
- Change NATS and process configuration in **main.py**.
- Change bytes, frames, parsing, and retries in the relevant core or transport.
- Change taught coordinates in the edge's active calibrated layout or CSV after
  checking fixture alignment. For the Qubot, rack origins and fixed waypoints
  belong in the layout file, and well offsets belong in the labware definitions.
- Keep reactor zone/channel mappings in the shared JSON files.
- Do not add SiLA imports, generated gRPC code, or a second controller owner.

