---
name: photoluminescence-machine
description: Inspect the instrument and diagnose device connectivity and vendor SDK errors.
---

# Photoluminescence Machine

Use this reference for `machine_id: "photoluminescence"`.

## Required resources

1. Run `puda machine commands photoluminescence` to inspect the live signatures, docstrings, and safety metadata.
2. Use the configured PUDA connection and confirm required inputs from the user or deployed configuration.

## Capabilities

- `stage_info`, `spectrometer_info`, and `camera_info` provide hardware diagnostics.
- `camera_capture` saves one frame and supports ROI, sensor corrections, polling timeout, the camera status LED, output color space, and RGB white balance.
- `dispose_thorlabs_camera_sdk` releases the camera SDK handles. A subsequent camera command or device telemetry poll can reopen them.
- The `devices` stream reports the XY/Z stages, AvaSpec spectrometer, and Thorlabs camera.
- Machine state records whether the LED, shutter, and LAC handles have been opened.

## Status and command example

PC 101 hosts the instrument. The 10-second `devices` stream includes per-device errors such as missing Kinesis assemblies, AvaSpec DLLs, or the Thorlabs TSI SDK.

```json
{
  "machine_id": "photoluminescence",
  "name": "camera_info",
  "params": {}
}
```

## Rules and restrictions

- XY moves require successful `stage_xy_home`. PUDA issues no confirmation prompt for `switch_led_output`, `stage_xy_home`, `open_shutter`, `set_shutter_mode`, or `lac_configure`.
- Prefer published telemetry for status. An unopened LED, shutter, or LAC handle does not establish a hardware fault. Check initialization side effects and live safety metadata before generating commands that open or operate hardware.
- Compare telemetry timestamps with stored state. Report stale or missing data with its source.
