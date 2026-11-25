# Mini CVD force sensor PUDA edge

PC 102 runs one PUDA edge for both Modbus RTU force sensors. The example
configuration assigns COM7 to LEFT and COM3 to RIGHT. Copy `.env.example`
to `.env` and review each sensor's port, Modbus settings, and scale. Then
run `uv sync --locked` and `uv run --locked python main.py`.

Use `read_force` with `side="LEFT"` or `side="RIGHT"`. The `force_left` and
`force_right` telemetry streams each report force, stability, alarm status,
and error flags. Both ports must open before the edge connects to NATS.

When migrating from the split layout, stop both previous sensor processes
so the combined edge can open their ports. Update PUDA callers to use the
`mini_cvd_force_sensor` machine ID and pass the side when reading force.
