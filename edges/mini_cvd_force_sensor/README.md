# Mini CVD force sensor PUDA edge

PC 102 runs one PUDA edge for both Modbus RTU force sensors. The example
configuration assigns COM7 to LEFT and COM3 to RIGHT. Copy `.env.example`
to `.env` and review each sensor's port, Modbus settings, and scale. Start
the combined host using [the loader launcher](../mini-cvd-loader/README.md).

Use `read_force` with `side="LEFT"` or `side="RIGHT"`. The `force_left` and
`force_right` telemetry streams each report force in newtons (`unit="N"`), stability, alarm status,
and error flags. The driver divides the scaled Modbus readings in millinewtons
by 1000 for these PUDA outputs. Both ports must open before the edge connects to NATS.

The standalone sensor launcher is available for sensor-only operation.
Stop the combined host before using it so only one process owns COM7 and
COM3. PUDA callers use the same machine ID and side in either mode.
