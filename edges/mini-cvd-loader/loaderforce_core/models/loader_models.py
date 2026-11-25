from dataclasses import dataclass
from typing import Literal

MotionMode = Literal["absolute", "relative", "unknown"]
ConnectionStatus = Literal["connected", "disconnected"]


@dataclass(frozen=True)
class LoaderState:
    connection_status: ConnectionStatus = "disconnected"
    is_busy: bool = False
    is_homed: bool = False
    motion_mode: MotionMode = "unknown"
    last_response: str = ""
    last_error: str = ""


