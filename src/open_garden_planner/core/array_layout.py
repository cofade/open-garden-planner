"""The arithmetic of the four array tools, without Qt or the scene (#832, ADR-084).

The array dialogs of the GUI and the agent's ``create_*_array`` tools take the same
numbers and must put the copies in the same places, so the maths lives here once:
inputs in, offsets out, and one function that moves a serialized item record by an
offset. Nothing here reads a scene or a widget; the unit tests drive every function
with plain numbers.

**Directions** (the scene frame is centimetres, origin south-west, x east, y NORTH;
the canvas draws it flipped, so "down the screen" is a NEGATIVE scene y):

* linear array: angle 0 = east, 90 = south (down the screen), 180 = west, 270 = north.
  The angle grows CLOCKWISE on the plan; the offset of copy ``i`` is
  ``(i*spacing*cos(a), -i*spacing*sin(a))``;
* grid array: columns go east (+x), rows go south (-y, down the screen);
* circular array: angle 0 = east, growing clockwise on the plan; the ORIGINAL sits on
  the circle at the start angle, so the circle's centre is one radius behind it.
"""

from __future__ import annotations

import math
from typing import Any

from open_garden_planner.core.grid_offsets import grid_offsets

#: The ranges the array dialogs allow (``ui/dialogs/*_array_dialog.py``), as
#: ``(minimum, maximum)``. ``tests/unit/test_array_layout.py`` pins that each equals the
#: dialog's own spin box range, so the tools refuse exactly what the GUI cannot enter.
LINEAR_COUNT = (2, 100)
LINEAR_SPACING_CM = (1.0, 100000.0)
ANGLE_DEG = (0.0, 359.9)
GRID_COUNT = (1, 100)
GRID_SPACING_CM = (1.0, 100000.0)
CIRCULAR_COUNT = (2, 360)
CIRCULAR_RADIUS_CM = (1.0, 100000.0)
SWEEP_DEG = (1.0, 360.0)
PATH_COUNT = (2, 100)
PATH_SPACING_CM = (1.0, 10000.0)
PATH_OFFSET_PCT = (0.0, 99.0)
#: A "by spacing" array along a path has no count in the dialog; this caps what a
#: very long path with a tiny spacing may ask for (the main thread builds every copy).
PATH_MAX_COPIES = 1000

Offset = tuple[float, float]


def linear_offsets(count: int, spacing_cm: float, angle_deg: float) -> list[Offset]:
    """The offsets of the ``count - 1`` copies of a linear array (the original is 0)."""
    angle = math.radians(angle_deg)
    dx = spacing_cm * math.cos(angle)
    # The canvas is drawn Y-flipped: +scene_y is NORTH, so the angle's sine is negated
    # to make 90 degrees point down the screen (south), as the dialog's hint says.
    dy = -spacing_cm * math.sin(angle)
    return [(dx * i, dy * i) for i in range(1, count)]


def grid_array_offsets(
    rows: int, cols: int, row_spacing_cm: float, col_spacing_cm: float
) -> list[tuple[int, int, float, float]]:
    """``(row, column, dx, dy)`` of every grid cell except the original at (0, 0).

    Columns step east by ``col_spacing_cm``; rows step SOUTH (down the screen) by
    ``row_spacing_cm``, i.e. a negative scene y.
    """
    return [
        cell
        for cell in grid_offsets(rows, cols, -row_spacing_cm, col_spacing_cm)
        if not (cell[0] == 0 and cell[1] == 0)
    ]


def circular_offsets(
    count: int, radius_cm: float, start_angle_deg: float, sweep_angle_deg: float
) -> list[Offset]:
    """The offsets of the ``count - 1`` copies of a circular array, from the original.

    A full 360 degree sweep divides evenly by ``count`` (no copy on top of the
    original); a smaller sweep puts the first and the last object on its two ends
    (division by ``count - 1``). Each offset is ``radius * (direction_i - direction_0)``
    so the original, at the start angle, has offset zero.
    """
    start = math.radians(start_angle_deg)
    sweep = math.radians(sweep_angle_deg)
    full_circle = abs(sweep - 2 * math.pi) < 1e-6
    step = sweep / count if full_circle else sweep / max(count - 1, 1)
    base_cos, base_sin = math.cos(start), math.sin(start)
    offsets: list[Offset] = []
    for i in range(1, count):
        angle = start + i * step
        offsets.append(
            (radius_cm * (math.cos(angle) - base_cos), -radius_cm * (math.sin(angle) - base_sin))
        )
    return offsets


def path_copy_count(
    path_length_cm: float, start_offset_pct: float, end_offset_pct: float, spacing_cm: float
) -> int:
    """How many copies "by spacing" puts on a path: ``max(2, usable / spacing + 1)``."""
    start = start_offset_pct / 100.0
    end = 1.0 - end_offset_pct / 100.0
    usable = path_length_cm * (end - start)
    return max(2, int(usable / spacing_cm) + 1)


def record_origin(record: dict[str, Any]) -> Offset:
    """The centre of a serialized item record, the point an array measures from."""
    if "center_x" in record:
        return float(record["center_x"]), float(record["center_y"])
    if "points" in record:
        xs = [p["x"] for p in record["points"]]
        ys = [p["y"] for p in record["points"]]
        return (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    return (
        float(record["x"]) + float(record.get("width", 0.0)) / 2.0,
        float(record["y"]) + float(record.get("height", 0.0)) / 2.0,
    )


def can_shift_record(record: dict[str, Any]) -> bool:
    """Whether :func:`shift_record` knows where this record sits (points, centre or x/y)."""
    return "points" in record or "center_x" in record or ("x" in record and "y" in record)


def shift_record(
    record: dict[str, Any],
    dx: float,
    dy: float,
    *,
    canvas_size: tuple[float, float] | None,
) -> dict[str, Any]:
    """A copy of ``record`` moved by ``(dx, dy)``, kept on the canvas when it is given.

    The three shapes of a record, as the three array tools always handled them:

    * ``points`` (polygon, polyline): every point moves, and the WHOLE shape is then
      shifted back as a block until its bounding box lies inside the canvas;
    * ``center_x`` (circle): the centre moves and is clamped so the circle (its
      ``radius``) stays inside;
    * otherwise ``x``/``y`` with ``width``/``height``: the corner moves and is clamped.

    ``canvas_size=None`` leaves the copy where the offset puts it (the array along a
    path is the one array whose copies may land outside the canvas).
    """
    copy = record.copy()
    if "points" in record:
        pts = [{"x": p["x"] + dx, "y": p["y"] + dy} for p in record["points"]]
        if canvas_size is not None:
            canvas_w, canvas_h = canvas_size
            min_x = min(p["x"] for p in pts)
            max_x = max(p["x"] for p in pts)
            min_y = min(p["y"] for p in pts)
            max_y = max(p["y"] for p in pts)
            shift_x = max(0.0, -min_x) - max(0.0, max_x - canvas_w)
            shift_y = max(0.0, -min_y) - max(0.0, max_y - canvas_h)
            pts = [{"x": p["x"] + shift_x, "y": p["y"] + shift_y} for p in pts]
        copy["points"] = pts
    elif "center_x" in record:
        cx = record["center_x"] + dx
        cy = record["center_y"] + dy
        if canvas_size is not None:
            r = record.get("radius", 0.0)
            cx = max(r, min(cx, canvas_size[0] - r))
            cy = max(r, min(cy, canvas_size[1] - r))
        copy["center_x"] = cx
        copy["center_y"] = cy
    else:
        nx = record["x"] + dx
        ny = record["y"] + dy
        if canvas_size is not None:
            width = record.get("width", 0.0)
            height = record.get("height", 0.0)
            nx = max(0.0, min(nx, canvas_size[0] - width))
            ny = max(0.0, min(ny, canvas_size[1] - height))
        copy["x"] = nx
        copy["y"] = ny
    return copy
