from dataclasses import dataclass, field
from typing import Literal

LogicalAxis = Literal["LEFT", "RIGHT", "POWDER"]


@dataclass(frozen=True)
class AxisMapping:
    """Powder-dispenser / loader axis map: LEFT=X, RIGHT=Z, POWDER=Y."""

    left_axis: str = "X"
    right_axis: str = "Z"
    powder_axis: str = "Y"
    left_home_command: str = "$HX"
    right_home_command: str = "$HZ"
    powder_home_command: str = "$HY"


@dataclass(frozen=True)
class LoaderConfig:
    port: str
    baudrate: int = 115200
    timeout: float = 1.0
    startup_delay_s: float = 2.0
    command_delay_s: float = 0.05
    axis_mapping: AxisMapping = field(default_factory=AxisMapping)


