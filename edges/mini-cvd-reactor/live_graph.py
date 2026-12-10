"""Scrolling temperature and flow plots for the optional reactor desktop monitor."""

from collections import deque
from tkinter import Canvas


class ReactorGraph:
    def __init__(self, window, zones, channels):
        window.title("Mini CVD reactor monitor")
        self.panels = {}
        for stream, names, label in (
            ("temperature", zones, "Temperature (°C)"),
            ("gas_flow", channels, "Gas flow (sccm)"),
        ):
            canvas = Canvas(window, width=680, height=210, background="white")
            canvas.pack(fill="both", expand=True)
            self.panels[stream] = (canvas, tuple(names), label, deque(maxlen=600))

    def add(self, timestamp, stream, values):
        self.panels[stream][3].append((timestamp, values))

    def draw(self, now):
        colors = ("#0067a5", "#bc491a", "#00805c", "#903a99")
        for canvas, names, label, history in self.panels.values():
            while history and history[0][0] < now - 600:
                history.popleft()
            canvas.delete("all")
            right = max(100, canvas.winfo_width() - 18)
            bottom = max(60, canvas.winfo_height() - 32)
            canvas.create_text(8, 12, text=label, anchor="w")
            canvas.create_line(58, 32, 58, bottom, right, bottom)
            canvas.create_text(58, bottom + 14, text="10 min ago", anchor="w")
            canvas.create_text(right, bottom + 14, text="Now", anchor="e")
            values = [v for _, sample in history for v in sample.values()]
            if not values:
                canvas.create_text((58 + right) / 2, bottom / 2, text="Waiting for readings")
                continue
            low, high = min(0, min(values)), max(1, max(values))
            for y, value in ((32, high), (bottom, low)):
                canvas.create_text(52, y, text=f"{value:.3g}", anchor="e")
            for index, name in enumerate(names):
                color = colors[index % len(colors)]
                canvas.create_text(175 + index * 95, 12, text=name, fill=color)
                previous = None
                for timestamp, sample in history:
                    if name not in sample:
                        previous = None
                        continue
                    x = right - (now - timestamp) / 600 * (right - 58)
                    y = bottom - (sample[name] - low) / (high - low) * (bottom - 32)
                    if previous is None:
                        canvas.create_oval(x-2, y-2, x+2, y+2, fill=color, outline="")
                    else:
                        canvas.create_line(*previous, x, y, fill=color, width=2)
                    previous = (x, y)
