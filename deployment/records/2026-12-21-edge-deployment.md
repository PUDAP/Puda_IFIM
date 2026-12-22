# IFIM deployment and sample handoff · 21 December 2026

By **15:42 Singapore time (UTC+8)** the operator had confirmed the synthesized sample was seated at **PL/A1**. The Dobot returned to Home/A1 with vacuum released and zero controller errors. The PL stage stayed at its catch position, both shutters were closed, and the LED was off. The run ended before imaging, spectroscopy, or sample return.

## Edge deployments and workflow changes

| Change | Deployment and verification |
| --- | --- |
| Qubot and Dobot drivers, [`2043b25`](https://github.com/PUDAP/Puda_IFIM/commit/2043b25) | Qubot gained bounded GRBL transactions, alarm and restart detection, and explicit recovery. Both synthesis workflows now use the automatic blowout on a full pipette dispense. The Dobot update covered idle TCP recovery, feedback and servo checks, and taught-position pickup and placement commands. Morning verification passed 122 Qubot and 57 Dobot tests. [Morning commissioning runs](2026-12-21-qubot-dobot.md) |
| Reactor, [`805d039`](https://github.com/PUDAP/Puda_IFIM/commit/805d039) | Deployed the MFC setpoint encoding and measured-flow startup check, emergency-stop handling, and CSV/PNG experiment recording. All 15 reactor tests passed. Early 20 sccm trials gave unstable or low readbacks. The operator identified a closed argon supply tube. The retest reached 19.90 sccm. [Reactor commissioning and shutdown](2026-12-21-reactor.md) |
| PL LED diagnostics, [`2b3b82e`](https://github.com/PUDAP/Puda_IFIM/commit/2b3b82e) | The driver reads LED output and fault bits from the TLDC device status register. During transfer prechecks the live PL edge reported output off, fault code 0, and a 0.01 A current setpoint. |
| Substrate loading, [`bcc94f4`](https://github.com/PUDAP/Puda_IFIM/commit/bcc94f4) | Pushed the `pick_up` and `place` workflow edits to GitHub `main`. These helpers drive **tool-connector DO1**. The operator verified **controller DO1** on the installed gripper and selected taught moves plus `set_digital_output(index=1, status=1/0, immediate=true)` for the run. High picked up the sample and low released it. The wiring mismatch remains in the published substrate-loading instructions. |
| Local workflow and Qubot changes | Both local synthesis documents start the experiment recorder before opening the valve and export the results after loader retraction. Those edits and the afternoon Qubot idle-poll repair were uncommitted in the PC 102 checkout at handoff. The repaired Qubot code ran on PC 102. |

## Connectivity and recovery

### Dobot Ethernet

**December 21 failure.** PC 102 (`ifim-silaserver`, `192.109.209.102`) reconnected all three MG400 links to `192.109.209.8` at 10:34:15–16. The morning transfer succeeded after the 10:54 connection-only restart. The log records another successful motion-port connection at 12:06:45. At 12:33:13, feedback began timing out. The first afternoon workflow stopped during prechecks before issuing motion, dosing or heating.

**Cause of the timeouts.** The driver kept targeting `192.109.209.8`. The gateway and broker were reachable, and the operator saw Ethernet link lights at the controller and switch. PC 102 received no ARP reply for `.8`, so it had no destination MAC address for a ping or a TCP connection. During recovery, `192.109.209.110` answered ping and returned MG400 feedback matching the taught Home/A1 position.

**Recovery at 15:13:11.** The handoff records an operator change to `.110`. The verified PC-side change was setting `DOBOT_ROBOT_IP=192.109.209.110` in the deployed `edges/dobot-mg400/.env` and restarting only the Dobot edge with `DOBOT_HOME_ON_STARTUP=false`. The dashboard (29999), motion (30003) and feedback (30004) connections opened. PUDA reported the edge idle and received three successive samples with advancing controller times and zero controller error status. The reconnection required no controller restart, homing or motion. Robot-mode checks and subsequent transfer runs also succeeded. The NATS broker was on `ifim-linux` (`192.109.209.111:4222`), and the PL edge answered discovery from `192.109.209.114`.

**December 22 follow-up.** PC 102 resolved `.110` to `C4-0D-A1-F4-51-DD` and the gateway to `30-68-93-62-C9-14`. Both the Dobot Ethernet settings request and a live feedback read succeeded with outgoing IP TTL set to 1, ruling out an ordinary router hop on those paths. The controller's settings response reported DHCP off, IP and gateway `192.109.209.8`, and netmask `255.255.255.0`. It supplied no MAC field. No independent LAN2 hardware record or DHCP lease history was available. The checks establish the working endpoint and explain the driver's failure at `.8`. Why `.8` first stopped answering, how `.110` became active, and which address will persist after a controller restart remain unverified.

**Preventing recurrence.** Before making a permanent address change, confirm the LAN2 interface identity and the allocation of `.110` with the lab network administrator. If the lab keeps `.110` as a static address, exclude it from dynamic allocation and align the controller's manual settings with the PC 102 driver during planned downtime. Verify the address and live PUDA feedback after the next scheduled controller restart.

### Qubot, dispenser and loader

- **Qubot.** At 12:39:00 a COM4 write timeout latched recovery during idle polling. The local repair gives a timed-out background status write one read-only recovery attempt within the original poll deadline. It requires a tagged `$G` parser reply and `ok`, then a fresh `?` reporting stationary Idle at the same coordinates. The offline suite passed **134 tests**. On the physical controller, simulated host write timeouts recovered both when the first status byte was withheld and when it reached GRBL. At 14:30 the edge restarted with automatic homing, rapid override and pipette zeroing disabled for that launch. A separate run subsequently homed and zeroed the pipette (`edf3afb5-7185-4ced-839b-3ec64b46ea9b`).
- **Qubot recurrence.** At 14:41:35 both the idle write and recovery attempt timed out. The 15:15 precheck surfaced the retained fault. An explicit gantry disconnect and reconnect with `home=false` returned fresh idle coordinates at (0, 0, 0) mm. The workflow then homed the gantry and zeroed the pipette with the tip off. The physical cause of the COM4 stall remains open. Recovery run `e566235e-1f44-4ae6-9012-652ff4ddea0a`.
- **Dispenser and loader.** The dispenser started at 14:19 on PC 102, connected on COM10 at 19,200 baud and published fresh status (firmware 45, cumulative count 1). The loader came online at 14:38 on COM9 with `ENABLE_FORCE_SENSORS=false`. Both returned fresh controller status before the run.

## Precursor loading and synthesis

| SGT | Verified operation | PUDA run ID |
| --- | --- | --- |
| 15:15–15:18 | Loader homed LEFT (X) and RIGHT (Z). Qubot homed, zeroed the tip-free pipette, and reported ready with zero errors. | Loader `f7940e64-ae4c-4cd0-bda6-9a5fa750dacb`, Qubot home `2d5bcf62-6b38-4546-a917-d0ae51249291`, zero `3a7fc86e-7120-4ebb-b30e-ac44891ccca7` |
| 15:18–15:20 | Dobot used User 0, Tool 0, 10% speed and `z_safe=40`. Feedback confirmed Wafer/A1 and CVD/A1. The operator confirmed grip and seated release at the reactor. The arm returned home. | Pickup `be5f9fa7-8430-435c-bde2-2fcf80802b0c`, placement `153ceaa3-1110-42b1-aa26-4115ff35cbf1`, home `caffc365-6688-46de-9d3b-ec39673c2487` |
| 15:20–15:23 | Operator verified tip attachment at Tiprack/A1. Qubot reached Vialrack/A2 and CVD/A1 and acknowledged aspiration and dispense of 40 steps (20 µL). Operator confirmed tip ejection at A1E. Qubot zeroed and parked at (3, −3, −3) mm. | Liquid transfer `07ba7ed9-9cb8-4ff7-a151-f546bbb98080`, park `9e0d988d-2053-4d1f-bcdb-d75c4eedbc96` |
| 15:23–15:27 | Loader reached Z = −157.5 mm and powder X = 100 mm. The dispenser confirmed cycle 1 at 15:25:23 and cycle 2 at 15:26:17. The operator verified powder in the vessel. Loader aligned it at reactor X = 316 mm. Quantity was recorded in cycles. | Loader positioning `94b87fdc-6cbb-4a6c-b396-5fc82ac32ca3`, dose `6bb081da-a4ab-4adf-b597-9928f0cdfab9`, alignment `a1e8175a-de59-4541-ba96-e11060637a97` |
| 15:28–15:34 | Operator confirmed alignment, closure, purge and exhaust. Recording began before opening the argon valve. At a 20 sccm target, startup verified 19.78 sccm. Zone A ran three one-minute steps at 25, 50 and 50 °C. It reached 50.0 °C with argon at 19.96 sccm. Heating stopped at 15:31:18. At 30.0 °C the edge set flow to zero and acknowledged valve closure. | Thermal run `0945c99f-d0c1-49d1-bd17-bbe7ece15cf3` |
| 15:34–15:35 | Valve drive read 0%. Loader returned to Z = 0 mm and the operator confirmed pickup clearance. At export, zone A was 28.2 °C and the MFC read 1.56 sccm at zero target (pre-run baseline 1.50 sccm). Physical zero flow was not independently measured. | Retraction `e207499d-b345-4303-89ce-092e9d1752f3`, export `0e8f4988-d9a6-4e90-b443-a7bd85f61dde` |

**Experiment files on PC 102.** Directory `C:\Users\admin\worksapce\MAT-GDT\`, experiment `reactor_20261221T072800Z_0c38fc0c`. The CSV contains 1,110 readings, 222 each for two temperature zones and three gas channels, with zero missing actual values.

- `reactor_20261221T072800Z_0c38fc0c.csv`
- `reactor_20261221T072800Z_0c38fc0c.png`

## Transfer from CVD to the PL stage

1. At 15:38 the reactor reported 25.1 °C with heating stopped. Loader Z and the Qubot were parked. PL reported connected XY and Z stages, camera and spectrometer. Both shutters initially read open. The edge closed both and verified closed readbacks. The LED read off. The Actuonix LAC status call returned `Actuonix LAC connection failed`; its position remains unverified. Optical precheck `5527e767-909d-4784-a0fc-507d77200533`, shutter closure `42c76cde-caf9-4aa7-a1ac-9f20bf7a176f`.
2. The operator confirmed clear paths and an empty stage. XY homing and the catch-position move succeeded, and the operator verified alignment. Home `528e8c2a-de56-49ef-992f-a46f9d448918`, catch `5c907003-2f6e-43cb-be01-f275319fad71`.
3. At 15:41 Dobot feedback confirmed CVD/A1 before controller DO1 went high. The operator verified grip. At PL/A1, feedback read (406.1172, 145.3033, −104.8608) mm before DO1 went low. The operator confirmed the sample was released and seated. Pickup `a9ebe783-d94b-4ee8-82dd-4a32fdef5978`, placement `d4577f03-72ae-4fc8-a16b-5367f2a43d18`.
4. At 15:42:07 the Dobot reported idle at Home/A1. Feedback measured (269.9982, −6.0011, 112.0036) mm with servos enabled and zero controller errors. Controller DO1 had been set low at release. Final home `17fdeda5-7762-412c-9d7e-e6667dc63e09`.

The local Dobot log is `edges/dobot-mg400/dobot-connection-only.log`. The two Qubot sessions are in `edges/mini-cvd-qubot/logs/restart-20261221-024353.log` and `restart-20261221-143026.log`. PUDA run IDs above identify the command responses across hosts.
