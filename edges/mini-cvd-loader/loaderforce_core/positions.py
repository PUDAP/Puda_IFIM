"""Taught per-axis positions for the Loader / powder dispenser.

Loads Slot/Axis poses from ``Mini_CVD/Loader/config/positions.csv`` and
moves a single physical axis (X=LEFT, Y=POWDER, Z=RIGHT) to the configured
value via absolute motion.
"""

from __future__ import annotations

import csv
import dataclasses
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from loaderforce_core.services.loader_service import LoaderService

logger = logging.getLogger(__name__)

# loaderforce_core/positions.py -> mini-cvd-loader/
_LOADER_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POSITIONS_PATH = _LOADER_ROOT / "config" / "positions.csv"

_VALID_AXES = frozenset({"X", "Y", "Z"})

# Physical CSV axes → logical LoaderService axes
_AXIS_TO_LOGICAL = {
    "X": "LEFT",
    "Y": "POWDER",
    "Z": "RIGHT",
}


@dataclasses.dataclass(frozen=True)
class Position:
    """A named per-axis pose from the positions config CSV."""

    slot: str
    axis: str
    value: float


def load_positions(path: str | Path | None = None) -> dict[tuple[str, str], Position]:
    """Load named positions from a CSV with columns ``Slot,Axis,Value``.

    Keys are ``(Slot, Axis)`` strings exactly as they appear in the file
    (Axis normalized to uppercase X/Y/Z). Raises :class:`ValueError` when the
    file is missing required columns, contains invalid axes / non-numeric
    values, or has duplicate keys.
    """
    csv_path = Path(path) if path is not None else DEFAULT_POSITIONS_PATH
    if not csv_path.is_file():
        raise FileNotFoundError(f"Positions CSV not found: {csv_path}")

    required = ("Slot", "Axis", "Value")
    positions: dict[tuple[str, str], Position] = {}
    with csv_path.open(newline="", encoding="utf-8") as fp:
        reader = csv.DictReader(fp)
        if reader.fieldnames is None:
            raise ValueError(f"Positions CSV has no header row: {csv_path}")
        missing = [name for name in required if name not in reader.fieldnames]
        if missing:
            raise ValueError(
                f"Positions CSV missing required columns {missing}: {csv_path}"
            )
        for row_num, row in enumerate(reader, start=2):
            slot = (row.get("Slot") or "").strip()
            axis = (row.get("Axis") or "").strip().upper()
            if not slot or not axis:
                raise ValueError(
                    f"Positions CSV row {row_num}: Slot and Axis must be non-empty"
                )
            if axis not in _VALID_AXES:
                raise ValueError(
                    f"Positions CSV row {row_num}: Axis must be one of "
                    f"{sorted(_VALID_AXES)}, got {axis!r}"
                )
            key = (slot, axis)
            if key in positions:
                raise ValueError(
                    f"Positions CSV duplicate key Slot={slot!r} Axis={axis!r} "
                    f"at row {row_num}"
                )
            try:
                value = float(row["Value"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Positions CSV row {row_num}: invalid Value for "
                    f"Slot={slot!r} Axis={axis!r}"
                ) from exc
            positions[key] = Position(slot=slot, axis=axis, value=value)

    logger.info("Loaded %d positions from %s", len(positions), csv_path)
    return positions


def get_position(
    table: dict[tuple[str, str], Position],
    slot: str,
    axis: str,
) -> Position:
    """Return the configured position for ``(slot, axis)`` or raise ``KeyError``."""
    key = (slot, axis.strip().upper())
    try:
        return table[key]
    except KeyError as exc:
        raise KeyError(
            f"Unknown configured position Slot={slot!r} Axis={axis!r}"
        ) from exc


def go_to_configured_position(
    loader: LoaderService,
    *,
    axis: str,
    value: float,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Move one physical axis to a preconfigured value and return status."""
    physical = axis.strip().upper()
    if physical not in _AXIS_TO_LOGICAL:
        raise ValueError(f"Axis must be one of {sorted(_VALID_AXES)}, got {axis!r}")
    logical = _AXIS_TO_LOGICAL[physical]
    loader.move_axis_absolute(logical, value, timeout=timeout)
    return loader.get_status()


