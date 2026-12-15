"""Shared frost-relative calendar windows for tasks and 3D phenology (Qt-free)."""

from __future__ import annotations

import datetime
from collections.abc import Callable

from open_garden_planner.models.plant_data import (
    DEFAULT_FROST_ANCHOR,
    FROST_ANCHOR_FIRST,
    FROST_ANCHOR_LAST,
    FROST_ANCHORS,
    frost_anchor_of,
    parse_frost_anchor,
)

CALENDAR_TASK_DEFS = (
    ("indoor_sow", "indoor_sow_start", "indoor_sow_end"),
    ("direct_sow", "direct_sow_start", "direct_sow_end"),
    ("transplant", "transplant_start", "transplant_end"),
    ("harvest", "harvest_start", "harvest_end"),
)

__all__ = [
    "CALENDAR_TASK_DEFS",
    "DEFAULT_FROST_ANCHOR",
    "FROST_ANCHORS",
    "FROST_ANCHOR_FIRST",
    "FROST_ANCHOR_LAST",
    "calendar_windows",
    "frost_anchor_of",
    "parse_frost_anchor",
]


def calendar_windows(
    offset_of: Callable[[str], float | None],
    last_frost: datetime.date | None,
    *,
    first_frost: datetime.date | None = None,
    anchor: str = DEFAULT_FROST_ANCHOR,
) -> list[tuple[str, datetime.date, datetime.date]]:
    """``(task_type, start, end)`` of every calendar window a species defines.

    THE frost-relative window arithmetic (``generate_calendar_tasks`` and the 3D
    info card's sowing/harvest windows, Phase 17 L2.3, both call it).

    ``offset_of(field)`` answers a species' week offset (``indoor_sow_start`` …,
    ``harvest_end``; ``CALENDAR_TASK_DEFS``) or None; a window needs both ends.

    ``anchor`` is ``last_frost`` (the default) or ``first_frost`` (#1249,
    ADR-091).  The window is measured from the matching date only: a
    ``first_frost`` window with no first-frost date returns nothing and is never
    silently measured from ``last_frost`` (and vice versa).
    """
    validated = parse_frost_anchor(anchor)
    base = first_frost if validated == FROST_ANCHOR_FIRST else last_frost
    if base is None:
        return []
    windows: list[tuple[str, datetime.date, datetime.date]] = []
    for task_type, start_attr, end_attr in CALENDAR_TASK_DEFS:
        start_weeks, end_weeks = offset_of(start_attr), offset_of(end_attr)
        if start_weeks is None or end_weeks is None:
            continue
        windows.append((task_type, base + datetime.timedelta(weeks=start_weeks),
                        base + datetime.timedelta(weeks=end_weeks)))
    return windows
