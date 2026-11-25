from pathlib import Path

from loaderforce_core.positions import get_position, load_positions


def test_deployment_positions_are_valid():
    positions = load_positions(Path(__file__).parents[1] / "config" / "positions.csv")
    assert positions
    first = next(iter(positions.values()))
    assert get_position(positions, first.slot, first.axis) == first
