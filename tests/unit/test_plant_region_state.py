"""Unit tests for the session-only plant-region UI state (#1250, ADR-091)."""

from __future__ import annotations

from PyQt6.QtCore import QObject

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.ui.plant_region_state import (
    PlantRegionState,
    plant_region_state,
)


def test_defaults_are_unset_and_filter_off() -> None:
    state = PlantRegionState()
    assert isinstance(state, QObject)
    assert state.plan_region is None
    assert state.my_region_only is False


def test_setters_update_values_and_emit_changed() -> None:
    state = PlantRegionState()
    heard: list[bool] = []
    state.changed.connect(lambda: heard.append(True))

    state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert state.plan_region == ARIZONA_LOWER_DESERT
    assert len(heard) == 1

    # Setting the same value again is not a change.
    state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert len(heard) == 1

    state.set_my_region_only(True)
    assert state.my_region_only is True
    assert len(heard) == 2

    state.set_my_region_only(True)
    assert len(heard) == 2

    state.set_my_region_only(False)
    state.set_plan_region(None)
    assert state.plan_region is None
    assert state.my_region_only is False
    assert len(heard) == 4


def test_reset_clears_both_values_and_emits_changed() -> None:
    state = PlantRegionState()
    state.set_plan_region(ARIZONA_LOWER_DESERT)
    state.set_my_region_only(True)
    heard: list[bool] = []
    state.changed.connect(lambda: heard.append(True))

    state.reset()
    assert state.plan_region is None
    assert state.my_region_only is False
    assert len(heard) == 1


def test_module_singleton_identity() -> None:
    assert isinstance(plant_region_state, PlantRegionState)
    # Values are session UI state and never serialized into a plan.
    plant_region_state.reset()
    plant_region_state.set_my_region_only(True)
    assert plant_region_state.my_region_only is True
    plant_region_state.reset()
