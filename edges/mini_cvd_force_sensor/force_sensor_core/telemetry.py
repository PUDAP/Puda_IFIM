from dataclasses import dataclass


@dataclass(frozen=True)
class ForceSnapshot:
    force: float
    stable: bool
    alarm_status: int
    error_flags: int
