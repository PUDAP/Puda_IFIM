from pathlib import Path

import qubot_lib as q


def test_taught_positions_fit_schema():
    table = q.load_positions(Path(__file__).parents[1] / "config" / "positions.csv")
    assert table
    first = next(iter(table.values()))
    assert q.get_position(table, first.slot, first.well) == first
