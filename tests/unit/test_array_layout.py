"""The arithmetic of the four array tools, pinned without a scene (#832).

Directions are written in compass words. The scene frame is y NORTH, so "down the plan"
(south) is a NEGATIVE y, and the angle grows CLOCKWISE on the plan.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from open_garden_planner.core import array_layout as layout


def _near(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return math.isclose(a[0], b[0], abs_tol=1e-9) and math.isclose(a[1], b[1], abs_tol=1e-9)


@pytest.mark.parametrize(
    ("angle", "compass", "unit"),
    [
        (0.0, "east", (1.0, 0.0)),
        (90.0, "south", (0.0, -1.0)),
        (180.0, "west", (-1.0, 0.0)),
        (270.0, "north", (0.0, 1.0)),
    ],
)
def test_a_linear_array_runs_in_the_compass_direction(
    angle: float, compass: str, unit: tuple[float, float]
) -> None:
    offsets = layout.linear_offsets(4, 50.0, angle)
    assert len(offsets) == 3, "count includes the original"
    for i, offset in enumerate(offsets, start=1):
        assert _near(offset, (unit[0] * 50.0 * i, unit[1] * 50.0 * i)), compass


def test_the_angle_grows_clockwise_on_the_plan() -> None:
    # 45 degrees lies between east and south: east-south-east is +x and -y
    (dx, dy), *_ = layout.linear_offsets(2, 100.0, 45.0)
    assert dx > 0 and dy < 0


def test_a_grid_runs_columns_east_and_rows_south() -> None:
    cells = layout.grid_array_offsets(rows=2, cols=3, row_spacing_cm=60.0, col_spacing_cm=40.0)
    assert {(r, c): (dx, dy) for r, c, dx, dy in cells} == {
        (0, 1): (40.0, 0.0), (0, 2): (80.0, 0.0),
        (1, 0): (0.0, -60.0), (1, 1): (40.0, -60.0), (1, 2): (80.0, -60.0),
    }, "the original (0, 0) is the north-west cell and is not a copy"


def test_a_single_cell_grid_has_no_copies() -> None:
    assert layout.grid_array_offsets(1, 1, 10.0, 10.0) == []


def test_a_full_circle_spaces_evenly_and_the_original_sits_east_of_the_centre() -> None:
    r = 100.0
    offsets = layout.circular_offsets(4, r, 0.0, 360.0)
    assert len(offsets) == 3, "count includes the original"
    # The circle's centre is one radius WEST of the original; the copies follow clockwise
    # (south, west, north point of the circle): the first lies south and west of the original.
    assert _near(offsets[0], (-r, -r))
    assert _near(offsets[1], (-2 * r, 0.0))
    assert _near(offsets[2], (-r, r))


def test_a_partial_sweep_ends_on_the_far_end_of_the_arc() -> None:
    r = 100.0
    offsets = layout.circular_offsets(3, r, 0.0, 180.0)
    assert len(offsets) == 2
    assert _near(offsets[0], (-r, -r)), "halfway round: south of the centre"
    assert _near(offsets[1], (-2 * r, 0.0)), "the last copy is the west point"


def test_the_start_angle_moves_the_original_round_the_circle() -> None:
    # Original at 90 degrees = the SOUTH point; the next copy clockwise is the WEST point.
    r = 100.0
    (first, *_rest) = layout.circular_offsets(4, r, 90.0, 360.0)
    assert _near(first, (-r, r))


@pytest.mark.parametrize(
    ("length", "start", "end", "spacing", "expected"),
    [
        (1000.0, 0.0, 0.0, 100.0, 11),
        (1000.0, 10.0, 10.0, 100.0, 9),
        (50.0, 0.0, 0.0, 100.0, 2),
        (1000.0, 0.0, 0.0, 1.0, 1001),
    ],
)
def test_the_by_spacing_count(
    length: float, start: float, end: float, spacing: float, expected: int
) -> None:
    assert layout.path_copy_count(length, start, end, spacing) == expected


def test_a_polygon_is_kept_on_the_canvas_as_a_block() -> None:
    record = {"points": [{"x": 10.0, "y": 10.0}, {"x": 40.0, "y": 10.0}, {"x": 40.0, "y": 30.0}]}
    moved = layout.shift_record(record, 90.0, 0.0, canvas_size=(100.0, 100.0))
    xs = [p["x"] for p in moved["points"]]
    assert max(xs) == 100.0 and max(xs) - min(xs) == 30.0, "shifted back, shape unchanged"


def test_a_circle_is_kept_on_the_canvas_by_its_radius() -> None:
    record = {"center_x": 50.0, "center_y": 50.0, "radius": 20.0}
    moved = layout.shift_record(record, 500.0, -500.0, canvas_size=(100.0, 100.0))
    assert (moved["center_x"], moved["center_y"]) == (80.0, 20.0)


def test_a_box_is_kept_on_the_canvas_by_its_size() -> None:
    record = {"x": 10.0, "y": 10.0, "width": 30.0, "height": 20.0}
    moved = layout.shift_record(record, 500.0, 500.0, canvas_size=(100.0, 100.0))
    assert (moved["x"], moved["y"]) == (70.0, 80.0)
    assert record == {"x": 10.0, "y": 10.0, "width": 30.0, "height": 20.0}, "the source is untouched"


def test_without_a_canvas_nothing_is_clamped() -> None:
    record = {"x": 10.0, "y": 10.0, "width": 30.0, "height": 20.0}
    assert layout.shift_record(record, 500.0, -500.0, canvas_size=None)["x"] == 510.0


def test_the_origin_of_each_record_shape() -> None:
    assert layout.record_origin({"center_x": 5.0, "center_y": 6.0}) == (5.0, 6.0)
    assert layout.record_origin({"x": 10.0, "y": 20.0, "width": 4.0, "height": 6.0}) == (12.0, 23.0)
    pts = {"points": [{"x": 0.0, "y": 0.0}, {"x": 10.0, "y": 20.0}]}
    assert layout.record_origin(pts) == (5.0, 10.0)


def test_a_record_without_a_position_cannot_be_shifted() -> None:
    assert layout.can_shift_record({"x": 1.0, "y": 2.0})
    assert not layout.can_shift_record({"anchors": []})


def _bounds(spin: Any) -> tuple[float, float]:
    return spin.minimum(), spin.maximum()


def test_the_ranges_are_the_ranges_of_the_dialogs(qtbot: Any) -> None:
    """The tools refuse exactly what the dialogs cannot enter (the issue's 'do not change
    the dialogs' ranges'): a drift in either file fails here."""
    from open_garden_planner.ui.dialogs.array_along_path_dialog import ArrayAlongPathDialog
    from open_garden_planner.ui.dialogs.circular_array_dialog import CircularArrayDialog
    from open_garden_planner.ui.dialogs.grid_array_dialog import GridArrayDialog
    from open_garden_planner.ui.dialogs.linear_array_dialog import LinearArrayDialog

    linear = LinearArrayDialog()
    qtbot.addWidget(linear)
    assert _bounds(linear._count_spin) == layout.LINEAR_COUNT
    assert _bounds(linear._spacing_spin) == layout.LINEAR_SPACING_CM
    assert _bounds(linear._angle_spin) == layout.ANGLE_DEG

    grid = GridArrayDialog()
    qtbot.addWidget(grid)
    assert _bounds(grid._rows_spin) == layout.GRID_COUNT
    assert _bounds(grid._cols_spin) == layout.GRID_COUNT
    assert _bounds(grid._row_spacing_spin) == layout.GRID_SPACING_CM
    assert _bounds(grid._col_spacing_spin) == layout.GRID_SPACING_CM

    circular = CircularArrayDialog()
    qtbot.addWidget(circular)
    assert _bounds(circular._count_spin) == layout.CIRCULAR_COUNT
    assert _bounds(circular._radius_spin) == layout.CIRCULAR_RADIUS_CM
    assert _bounds(circular._start_angle_spin) == layout.ANGLE_DEG
    assert _bounds(circular._sweep_angle_spin) == layout.SWEEP_DEG

    path = ArrayAlongPathDialog()
    qtbot.addWidget(path)
    assert _bounds(path._count_spin) == layout.PATH_COUNT
    assert _bounds(path._spacing_spin) == layout.PATH_SPACING_CM
    assert _bounds(path._start_offset_spin) == layout.PATH_OFFSET_PCT
    assert _bounds(path._end_offset_spin) == layout.PATH_OFFSET_PCT
