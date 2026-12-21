"""Per-experiment capture of the reactor's existing telemetry polls."""

import csv
import threading
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from uuid import uuid4


class ExperimentRecorder:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir.resolve()
        self._lock = threading.Lock()
        self._start = None
        self._rows = []
        self._exporting = False

    def start(self) -> dict:
        with self._lock:
            if self._start is not None:
                raise RuntimeError(
                    "Export the current recording before starting another"
                )
            self.output_dir.mkdir(parents=True, exist_ok=True)
            self._start = monotonic()
            now = datetime.now(timezone.utc)
            self._name = f"reactor_{now:%Y%m%dT%H%M%SZ}_{uuid4().hex[:8]}"
            return {"experiment_id": self._name, "started_utc": now.isoformat()}

    def record(
        self, poll_start: float, stream: str, names: Iterable[str], readings: dict
    ):
        with self._lock:
            if self._start is None or poll_start < self._start or self._exporting:
                return
            elapsed = round(monotonic() - self._start, 4)
            timestamp = datetime.now(timezone.utc).isoformat()
            if stream == "temperature":
                actual, target, unit = "actualTemperature", "setpoint", "degC"
            else:
                actual, target, unit = "actualFlowRate", "targetFlowRate", "sccm"
            for name in names:
                reading = readings.get(name, {})
                self._rows.append(
                    (
                        timestamp,
                        elapsed,
                        stream,
                        name,
                        reading.get("gasType"),
                        reading.get(actual),
                        reading.get(target),
                        unit,
                    )
                )

    def export(self) -> dict:
        with self._lock:
            if self._start is None or self._exporting:
                raise RuntimeError("No active recording available for export")
            if not self._rows:
                raise RuntimeError("No telemetry polls yet. Wait for a poll and retry")
            self._exporting = True
        # Freeze the run while rendering, without blocking the telemetry threads.
        try:
            result = self._write_files()
        except Exception:
            with self._lock:
                self._exporting = False
            raise
        with self._lock:
            self._rows.clear()
            self._start = None
            self._exporting = False
        return result

    def _write_files(self) -> dict:
        csv_path = self.output_dir / f"{self._name}.csv"
        plot_path = self.output_dir / f"{self._name}.png"
        series = defaultdict(list)
        missing = 0
        with csv_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(
                (
                    "timestamp_utc",
                    "elapsed_s",
                    "stream",
                    "sensor",
                    "gas",
                    "actual",
                    "target",
                    "unit",
                )
            )
            writer.writerows(self._rows)
        for _, elapsed, stream, name, _, actual, target, _ in self._rows:
            series[stream, name].append((elapsed, actual, target))
            missing += actual is None
        _plot(series, plot_path)
        return {
            "experiment_id": self._name,
            "csv_file": str(csv_path),
            "plot_file": str(plot_path),
            "rows": len(self._rows),
            "missing": missing,
        }


def _plot(series: dict, path: Path):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=(11, 7), layout="constrained")
    canvas = FigureCanvasAgg(figure)
    temperature, flow = figure.subplots(2, 1, sharex=True)
    figure.suptitle("Reactor experiment · measured (solid) and target (dashed)")
    populated = set()
    for (stream, name), points in series.items():
        axis = temperature if stream == "temperature" else flow
        elapsed, actual, target = zip(*points)
        if any(value is not None for value in actual):
            populated.add(axis)
        (line,) = axis.plot(elapsed, actual, ".-", label=name, markersize=3)
        axis.plot(elapsed, target, "--", color=line.get_color(), alpha=0.7)
    for axis, label in [(temperature, "Temperature (°C)"), (flow, "Gas flow (sccm)")]:
        axis.set_ylabel(label)
        axis.grid(alpha=0.2)
        if axis.lines:
            axis.legend(loc="upper left", bbox_to_anchor=(1, 1))
        if axis not in populated:
            axis.text(0.5, 0.5, "No readings", ha="center", transform=axis.transAxes)
    flow.set_xlabel("Elapsed time (s)")
    canvas.print_png(str(path))
