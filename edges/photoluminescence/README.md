# Photoluminescence PUDA edge

This Windows-native edge replaces the six photoluminescence SiLA feature
definitions while keeping the physical instrument as one PUDA machine. It
calls the Thorlabs TLDC, Kinesis, SC30 shutter, Actuonix LAC, AvaSpec, and
Thorlabs camera SDK layers directly.

Install the vendor applications and 64-bit DLLs listed in `.env.example`.
The Thorlabs TSI Python SDK is supplied by the vendor and must be installed
from its local ZIP into this uv environment; it is not available from PyPI.
Then copy `.env.example` to `.env`, run `uv sync`, install the vendor camera
package with `uv pip install <vendor-sdk.zip>`, and start `uv run python main.py`.

Hardware is opened lazily by the first relevant command. XY moves require
successful homing. PUDA issues no confirmation prompt for `switch_led_output`,
`stage_xy_home`, `open_shutter`, `set_shutter_mode`, or `lac_configure`. XY
move commands, Z piezo adjustments, and LAC moves still require confirmation.

## Thorlabs camera commands

- `camera_info` reads camera and SDK status.
- `camera_capture` saves one frame and returns its file path. In addition to
  exposure, gain, binning, frame rate, format, and output bit depth, it accepts
  ROI bounds, black level, hot-pixel threshold, polling timeout, camera status
  LED, output color space, and RGB white balance. Set `use_roi=false` to use
  the camera's native ROI. Existing calls keep their capture defaults.
- `dispose_thorlabs_camera_sdk` releases camera SDK handles independently.
  A later camera command or device telemetry poll can reopen them.

See the [December 1 deployment record](../../deployment/records/2026-12-01-puda-feature-coverage.md)
for camera verification and the [December 10 source update](../../deployment/records/2026-12-03-edge-deployment.md#december-10-source-updates)
for command changes and test results.
