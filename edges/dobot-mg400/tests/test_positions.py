from pathlib import Path

from positions import HOME_SLOT, HOME_WELL, get_position, load_positions


def test_home_position_exists():
    table = load_positions(Path(__file__).parents[1] / "config" / "positions.csv")
    home = get_position(table, HOME_SLOT, HOME_WELL)
    assert home.slot == HOME_SLOT
