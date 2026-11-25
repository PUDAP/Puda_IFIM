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

Hardware is opened lazily by the first relevant command. XY motion remains
blocked until `stage_xy_home` succeeds. LED output, shutter opening, stage and
LAC motion, and configuration changes carry PUDA safety metadata.
