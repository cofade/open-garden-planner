"""Qt-free validation for the drawing-board operations (#818, ADR-084 addendum).

The numbers an agent hands to ``trim_object``, ``split_objects``, ``offset_object``,
``fillet_corner``, ``chamfer_corner``, ``create_arc``, ``create_bezier``,
``set_curve_geometry``, ``create_construction_line``, ``create_construction_circle``
and ``create_text`` are checked here before any Qt object is built, so a hostile or
mistaken value (a string, ``NaN``, a bool, a point a million centimetres away) is
refused with a sentence that names the parameter. The operations
(``ui/operations/geometry.py``) call these; the GUI tools reach the same code through
the same operations, so the GUI's clicks pass the same checks.

Kept import-light on the same terms as :mod:`~open_garden_planner.core.agent.creates`:
no PyQt6.
"""

from __future__ import annotations

import math
from typing import Any

from open_garden_planner.core.agent.creates import require_finite, require_reachable_position

#: Most anchors one bezier may carry. The GUI has no limit; an agent's list is bounded
#: harder (the D2.1 ethos), far above any hand-drawn curve.
MAX_BEZIER_ANCHORS = 1000

#: The smallest length a helper line, an offset or a helper circle may have (the GUI
#: tools ignore anything not longer than this).
MIN_LENGTH_CM = 0.5

#: The range the fillet and chamfer prompts accept (``FilletTool`` /
#: ``ChamferTool`` ask for 0.01..100000 cm).
MIN_CORNER_CM = 0.01
MAX_CORNER_CM = 100000.0


def number(value: Any, field: str) -> float:
    """A finite real number; a bool, a string or ``None`` is refused by name."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number, got {value!r}.")
    return require_finite(value, field)


def point(
    x: Any,
    y: Any,
    *,
    fields: tuple[str, str],
    canvas_width_cm: float,
    canvas_height_cm: float,
) -> tuple[float, float]:
    """A scene-frame point: both finite and within one canvas of the plan.

    The same reachability rule ``create_object`` and the vertex tools use (a point
    absurdly far from the plan could never be selected again).
    """
    px = number(x, fields[0])
    py = number(y, fields[1])
    require_reachable_position(px, py, canvas_width_cm, canvas_height_cm)
    return px, py


def point_list(
    values: Any,
    *,
    field: str,
    minimum: int,
    canvas_width_cm: float,
    canvas_height_cm: float,
    allow_none: bool = False,
) -> list[tuple[float, float]] | None:
    """A list of ``[x, y]`` pairs in scene cm, at least ``minimum`` long."""
    if values is None:
        if allow_none:
            return None
        raise ValueError(f"{field} is required: a list of [x, y] pairs in scene cm.")
    if not isinstance(values, (list, tuple)):
        raise ValueError(
            f"{field} must be a list of [x, y] pairs in scene cm, got {type(values).__name__}."
        )
    if len(values) < minimum:
        raise ValueError(f"{field} needs at least {minimum} points, got {len(values)}.")
    if len(values) > MAX_BEZIER_ANCHORS:
        raise ValueError(f"{field} has {len(values)} points; the limit is {MAX_BEZIER_ANCHORS}.")
    out: list[tuple[float, float]] = []
    for index, pair in enumerate(values):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"{field}[{index}] must be an [x, y] pair in scene cm, got {pair!r}.")
        out.append(
            point(
                pair[0],
                pair[1],
                fields=(f"{field}[{index}][0]", f"{field}[{index}][1]"),
                canvas_width_cm=canvas_width_cm,
                canvas_height_cm=canvas_height_cm,
            )
        )
    return out


def length_in_range(value: Any, field: str, *, low: float, high: float) -> float:
    """A length (cm) between ``low`` and ``high`` inclusive."""
    length = number(value, field)
    if not low <= length <= high:
        raise ValueError(f"{field} must be between {low:g} and {high:g} cm, got {length:g}.")
    return length


def longer_than(value: float, field: str, minimum: float = MIN_LENGTH_CM) -> float:
    """A length strictly greater than ``minimum`` (the GUI tools' own rule)."""
    if not value > minimum:
        raise ValueError(f"{field} must be longer than {minimum:g} cm, got {value:g}.")
    return value


def distance_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])
