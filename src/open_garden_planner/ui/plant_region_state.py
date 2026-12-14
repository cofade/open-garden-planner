"""Session UI state for the advisory plant-region filter (#1250, ADR-091).

This is UI state only: the plan region comes from the plan's location, while the
"my region only" switch is a session choice and is never written into the plan file.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class PlantRegionState(QObject):
    """The current plan region and the opt-in catalogue/gallery filter."""

    changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._plan_region: str | None = None
        self._my_region_only = False

    @property
    def plan_region(self) -> str | None:
        return self._plan_region

    @property
    def my_region_only(self) -> bool:
        return self._my_region_only

    def set_plan_region(self, region: str | None) -> None:
        if region != self._plan_region:
            self._plan_region = region
            self.changed.emit()

    def set_my_region_only(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled != self._my_region_only:
            self._my_region_only = enabled
            self.changed.emit()

    def reset(self) -> None:
        self._plan_region = None
        self._my_region_only = False
        self.changed.emit()


plant_region_state = PlantRegionState()
