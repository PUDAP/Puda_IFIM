"""Load and resolve the calibrated Mini CVD deck and taught positions."""

from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from qubot.gantry import Frame
from qubot.labware import Deck

logger = logging.getLogger(__name__)
LABWARE_DIR = Path(__file__).resolve().parent
EDGE_DIR = LABWARE_DIR.parent
DEFAULT_LAYOUT_PATH = EDGE_DIR / "config" / "labware-layout.json"


def load_taught_positions(
    path: str | Path, frame: Frame, deck: Deck | None = None
) -> dict[tuple[str, str], Position]:
    """Load the current deck layout or a legacy taught-position CSV."""
    path = EDGE_DIR / Path(path)
    if path.suffix.lower() == ".csv":
        return load_positions(path)
    if deck is None:
        deck = Deck.from_frame(frame, labware_paths=[LABWARE_DIR])
    return load_labware_layout(path, frame, deck)


@dataclass(frozen=True)
class Position:
    """A named machine-coordinate pose from the positions config CSV."""

    slot: str
    well: str
    x: float
    y: float
    z: float


def load_positions(path: str | Path) -> dict[tuple[str, str], Position]:
    """Load named positions from a CSV with columns ``Slot,Well,X,Y,Z``.

    Keys are ``(Slot, Well)`` strings exactly as they appear in the file
    (case-sensitive). Raises :class:`ValueError` when the file is missing
    required columns, contains non-numeric coordinates, or has duplicate keys.
    """
    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Positions CSV not found: {csv_path}")

    required = ("Slot", "Well", "X", "Y", "Z")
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
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Positions CSV row {row_num}: invalid X/Y/Z for "
                    f"Slot={slot!r} Well={well!r}"
                ) from exc
            positions[key] = Position(slot=slot, well=well, x=x, y=y, z=z)

    logger.info("Loaded %d positions from %s", len(positions), csv_path)
    return positions


def load_labware_layout(
    path: str | Path, frame: Frame, deck: Deck
) -> dict[tuple[str, str], Position]:
    """Resolve rack-relative wells and fixed waypoints into machine coordinates."""
    layout = json.loads(Path(path).read_text(encoding="utf-8"))
    positions: dict[tuple[str, str], Position] = {}
    occupied: set[str] = set()

    def add_position(slot: str, well: str, coordinates: dict[str, float]) -> None:
        key = (slot, well)
        if key in positions:
            raise ValueError(f"Duplicate labware position {slot}/{well}")
        for axis in frame.axes:
            value = coordinates[axis.lower()]
            low, high = frame.hardware_limits[axis]
            if not isfinite(value) or not low <= value <= high:
                raise ValueError(f"{slot}/{well} {axis}={value} is outside [{low}, {high}]")
        positions[key] = Position(slot, well, **coordinates)

    for alias, calibration in layout["slots"].items():
        slot = calibration["deck_slot"].upper()
        if slot in occupied:
            raise ValueError(f"Duplicate deck slot {slot}")
        occupied.add(slot)
        name = calibration["labware"]
        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError(f"Invalid labware definition name: {name!r}")
        labware = deck.load_labware(slot, name)
        if not labware.wells:
            raise ValueError(f"Labware {name} has no wells")
        origin = calibration["origin"]
        for well in labware.wells:
            if not all(axis in labware.definition["wells"][well] for axis in "xyz"):
                raise ValueError(f"Labware {name}/{well} must define X, Y, and Z")
            offset = labware.get_well_position(well).to_dict()
            add_position(alias, well, {axis: origin[axis] + offset[axis] for axis in "xyz"})

    for alias, waypoints in layout["waypoints"].items():
        for well, coordinates in waypoints.items():
            add_position(alias, well, coordinates)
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
