"""Taught Cartesian positions for the Dobot MG400.

Loads Slot/Well poses from ``Dobot/config/positions.csv`` and provides a safe
approach macro (vertical lift to Z-safe, travel on that plane, descend
changing only Z).
"""

from __future__ import annotations

import csv
import dataclasses
import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dobot import Dobot

logger = logging.getLogger(__name__)

# Dobot/SiLA/dobot_sila/positions.py → Dobot/
_DOBOT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POSITIONS_PATH = _DOBOT_ROOT / "config" / "positions.csv"

HOME_SLOT = "Home"
HOME_WELL = "A1"
DEFAULT_Z_SAFE = 40


@dataclasses.dataclass(frozen=True)
class Position:
    """A named machine-coordinate pose from the positions config CSV."""

    slot: str
    well: str
    x: float
    y: float
    z: float
    r: float


def load_positions(path: str | Path | None = None) -> dict[tuple[str, str], Position]:
    """Load named positions from a CSV with columns ``Slot,Well,X,Y,Z,R``.

    Keys are ``(Slot, Well)`` strings exactly as they appear in the file
    (case-sensitive). Raises :class:`ValueError` when the file is missing
    required columns, contains non-numeric coordinates, or has duplicate keys.
    """
    csv_path = Path(path) if path is not None else DEFAULT_POSITIONS_PATH
    if not csv_path.is_file():
        raise FileNotFoundError(f"Positions CSV not found: {csv_path}")

    required = ("Slot", "Well", "X", "Y", "Z", "R")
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
            well = (row.get("Well") or "").strip()
            if not slot or not well:
                raise ValueError(
                    f"Positions CSV row {row_num}: Slot and Well must be non-empty"
                )
            key = (slot, well)
            if key in positions:
                raise ValueError(
                    f"Positions CSV duplicate key Slot={slot!r} Well={well!r} "
                    f"at row {row_num}"
                )
            try:
                x = float(row["X"])
                y = float(row["Y"])
                z = float(row["Z"])
                r = float(row["R"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Positions CSV row {row_num}: invalid X/Y/Z/R for "
                    f"Slot={slot!r} Well={well!r}"
                ) from exc
            positions[key] = Position(slot=slot, well=well, x=x, y=y, z=z, r=r)

    logger.info("Loaded %d positions from %s", len(positions), csv_path)
    return positions


def get_position(
    table: dict[tuple[str, str], Position],
    slot: str,
    well: str,
) -> Position:
    """Return the configured position for ``(slot, well)`` or raise ``KeyError``."""
    key = (slot, well)
    try:
        return table[key]
    except KeyError as exc:
        raise KeyError(
            f"Unknown configured position Slot={slot!r} Well={well!r}"
        ) from exc


def go_to_configured_position(
    bot: Dobot,
    *,
    x: float,
    y: float,
    z: float,
    r: float,
    z_safe: float = DEFAULT_Z_SAFE,
) -> str:
    """Approach a preconfigured XYZR pose safely.

    Sequence: Sync, read the current Z with ``GetPose``, lift straight up to
    ``z_safe`` with ``RelMovLUser`` (zero X/Y/R offset in user frame 0),
    travel to the target XY/R on the Z-safe plane, then descend to the taught
    pose changing only Z. Each move is followed by Sync.

    Returns the reply string from the final Sync.
    """
    bot.move.Sync()
    _cx, _cy, cz, _cr = bot.dashboard.GetPose()

    bot.move.MovL(_cx, _cy, z_safe, r)
    bot.move.Sync()

    bot.move.MovL(x, y, z_safe, r)
    bot.move.Sync()

    bot.move.MovL(x, y, z, r)
    return bot.move.Sync()


