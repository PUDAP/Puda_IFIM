# Dobot MG400 PUDA edge

This edge replaces the four Dobot SiLA feature definitions. It connects
directly to the MG400 dashboard (`29999`), motion (`30003`), and feedback
(`30004`) TCP ports at `192.109.209.8`.

Copy `.env.example` to `.env`, review the robot address and taught positions,
then run `uv sync` and `uv run python main.py`. Startup opens TCP connections
but does not enable or move the robot. `initialize_robot` and all motion or I/O
commands carry PUDA safety metadata. Motion is blocked until initialization
succeeds in the current edge session.
