from pathlib import Path

from driver import FRAME
from labware import DEFAULT_LAYOUT_PATH, get_position, load_taught_positions


def test_taught_positions_fit_schema():
    table = load_taught_positions(Path(__file__).parents[1] / "config" / "positions.csv", FRAME)
    assert table
    first = next(iter(table.values()))
    assert get_position(table, first.slot, first.well) == first


def test_labware_layout_preserves_all_taught_positions():
    legacy = load_taught_positions(Path(__file__).parents[1] / "config" / "positions.csv", FRAME)
    resolved = load_taught_positions(DEFAULT_LAYOUT_PATH, FRAME)

    assert len(resolved) == 57
    assert resolved == legacy
