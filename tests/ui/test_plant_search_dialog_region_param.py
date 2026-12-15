"""UI tests: PlantSearchDialog's region filter and result badges (#1250, ADR-091).

Exercises the dialog's explicit ``plan_region`` argument, the "My region only"
checkbox and the region badge suffix on a bundled scoped record (Prickly Pear)
and a temperate unscoped one (Tomato), all through the offline search path.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import Qt

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.ui.dialogs.plant_search_dialog import PlantSearchDialog
from open_garden_planner.ui.plant_region_names import region_display_name
from open_garden_planner.ui.plant_region_state import plant_region_state


class _StubLibrary:
    """No custom plants: the bundled catalogue stays the only source."""

    def search_plants(self, query: str) -> list:
        return []

    def get_all_plants(self) -> list:
        return []


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.get_plant_library",
        lambda: _StubLibrary(),
    )
    plant_region_state.reset()
    yield
    plant_region_state.reset()


def _offline_manager() -> MagicMock:
    manager = MagicMock()
    manager.configured_source_count = 0
    manager.search = MagicMock()
    return manager


def _rows(dialog: PlantSearchDialog) -> list:
    return [dialog.results_list.item(i) for i in range(dialog.results_list.count())]


def test_region_checkbox_defaults_off_and_reruns_search(qtbot) -> None:
    manager = _offline_manager()
    dialog = PlantSearchDialog(manager, plan_region=None)
    qtbot.addWidget(dialog)
    try:
        assert not dialog.region_filter.isChecked()
        assert dialog.region_filter.text() == "My region only"

        dialog.search_input.setText("Opuntia ficus-indica")
        dialog._perform_search()
        assert dialog.results_list.count() == 1

        dialog.region_filter.setChecked(True)
        assert dialog.region_filter.isChecked()
        assert dialog.results_list.count() == 0

        dialog.region_filter.setChecked(False)
        assert dialog.results_list.count() == 1
        manager.search.assert_not_called()
    finally:
        dialog.reject()


def test_region_badge_suffix_text_tooltip_and_unchanged_data_role(qtbot) -> None:
    badge = region_display_name(ARIZONA_LOWER_DESERT)

    manager = _offline_manager()
    dialog = PlantSearchDialog(manager, plan_region=None)
    qtbot.addWidget(dialog)
    try:
        dialog.search_input.setText("Opuntia ficus-indica")
        dialog._perform_search()
        assert dialog.results_list.count() == 1
        row = _rows(dialog)[0]
        plant = row.data(Qt.ItemDataRole.UserRole)
        assert isinstance(plant, PlantSpeciesData)
        assert plant.scientific_name == "Opuntia ficus-indica"
        assert plant.common_name == "Prickly Pear"
        assert row.text().endswith(f" · {badge}")
        assert row.text().count(f" · {badge}") == 1
        assert badge in row.toolTip()
        manager.search.assert_not_called()
    finally:
        dialog.reject()

    # A matching plan region drops the badge (the record matches the plan).
    dialog = PlantSearchDialog(manager, plan_region=ARIZONA_LOWER_DESERT)
    qtbot.addWidget(dialog)
    try:
        dialog.search_input.setText("Opuntia ficus-indica")
        dialog._perform_search()
        row = _rows(dialog)[0]
        assert badge not in row.text()
        assert " · " not in row.text()
        assert row.toolTip() == ""
    finally:
        dialog.reject()

    # A temperate, unscoped record never gets a suffix, with or without a plan region.
    for plan_region in (None, ARIZONA_LOWER_DESERT):
        dialog = PlantSearchDialog(manager, plan_region=plan_region)
        qtbot.addWidget(dialog)
        try:
            dialog.search_input.setText("Solanum lycopersicum")
            dialog._perform_search()
            assert dialog.results_list.count() == 1
            row = _rows(dialog)[0]
            assert isinstance(row.data(Qt.ItemDataRole.UserRole), PlantSpeciesData)
            assert " · " not in row.text()
            assert row.toolTip() == ""
        finally:
            dialog.reject()
    manager.search.assert_not_called()


def test_custom_and_online_species_with_bundled_names_stay_unbadged(qtbot) -> None:
    """Custom and online results never inherit a bundled record's region badge."""
    badge = region_display_name(ARIZONA_LOWER_DESERT)
    dialog = PlantSearchDialog(_offline_manager(), plan_region=None)
    qtbot.addWidget(dialog)
    try:
        for source in ("trefle", "custom"):
            data = PlantSpeciesData(
                scientific_name="Abelmoschus esculentus",
                common_name="Okra",
                data_source=source,
            )
            assert dialog._region_badge_names(data) == []
            assert badge not in dialog._format_result_text(data)
    finally:
        dialog.reject()


def test_the_dialog_uses_the_session_filter_and_ignores_updates_after_done(qtbot) -> None:
    manager = _offline_manager()
    plant_region_state.set_my_region_only(True)
    before = plant_region_state.receivers(plant_region_state.changed)
    dialog = PlantSearchDialog(manager, plan_region=ARIZONA_LOWER_DESERT)
    qtbot.addWidget(dialog)
    assert plant_region_state.receivers(plant_region_state.changed) == before + 1
    try:
        assert dialog.region_filter.isChecked()
        dialog.search_input.setText("Opuntia ficus-indica")
        dialog._perform_search()
        assert dialog.results_list.count() == 1, "a matching record stays visible"
    finally:
        dialog.reject()
    assert plant_region_state.receivers(plant_region_state.changed) == before

    generation = dialog._generation
    plant_region_state.set_my_region_only(False)
    assert dialog._generation == generation, "a closed dialog ignores later region updates"
    manager.search.assert_not_called()
