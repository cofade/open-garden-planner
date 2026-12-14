"""Translated display names for the plan's plant regions (#1250, ADR-091).

The mapping keys are the stable region ids stored in a plan location and in
species records; the values are the English source strings marked for Qt
extraction with ``QT_TR_NOOP``. They are translated at display time so a new
UI language needs no code change. A raw region id is never shown to the user.
"""

from __future__ import annotations

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT

#: Known region ids and their translatable display names.
REGION_DISPLAY_NAMES: dict[str, str] = {
    ARIZONA_LOWER_DESERT: QT_TR_NOOP("Arizona lower desert"),
}


def region_display_name(region_id: str | None) -> str:
    """Return the translated display name of a region id, or ``""`` for none.

    A missing region has no label. An id this build does not know (for example
    from a newer plan) gets the translated unknown label rather than its raw id.
    """
    if not region_id:
        return ""
    name = REGION_DISPLAY_NAMES.get(region_id)
    if name is None:
        return QCoreApplication.translate("PlantRegions", "Unknown region")
    return QCoreApplication.translate("PlantRegions", name)
