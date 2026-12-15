"""End-to-end plant-region workflow (#1250, ADR-091, FR-PLANT-27).

Drives the real ``GardenPlannerApp``, ``LocationDialog``, save/reopen, the
catalogue dialog opened by the app, and real gallery dropdowns. Covers:
Location dialog -> plan region -> save/reopen -> catalogue/gallery badge and
session filter, the user override surviving reopen, and a template/bundled
example never deriving a region at load time.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_regions import (
    ARIZONA_LOWER_DESERT,
    REGION_KEY,
    REGION_SOURCE_KEY,
    plan_region,
)
from open_garden_planner.core.tools import ToolType
from open_garden_planner.services.example_library import bundled_examples
from open_garden_planner.services.plant_api.perenual_client import PerenualClient
from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient
from open_garden_planner.services.plant_api.trefle_client import TrefleClient
from open_garden_planner.ui.dialogs.location_dialog import LocationDialog
from open_garden_planner.ui.dialogs.plant_search_dialog import PlantSearchDialog
from open_garden_planner.ui.plant_region_names import region_display_name
from open_garden_planner.ui.plant_region_state import plant_region_state
from open_garden_planner.ui.widgets.category_dropdown import CategoryDropdown
from open_garden_planner.ui.widgets.gallery_data import GalleryCategory, GalleryItem

PHOENIX = {"latitude": 33.4484, "longitude": -112.074}
BERLIN = {"latitude": 52.52, "longitude": 13.405}


class _StubLibrary:
    """No user custom plants: the bundled catalogue is the only source."""

    def search_plants(self, query: str) -> list[Any]:
        return []

    def get_all_plants(self) -> list[Any]:
        return []


@pytest.fixture(autouse=True)
def _isolated_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.get_plant_library",
        lambda: _StubLibrary(),
    )
    for variable in (
        TrefleClient.API_TOKEN_ENV_VAR,
        PerenualClient.API_KEY_ENV_VAR,
        PermapeopleClient.KEY_ID_ENV_VAR,
        PermapeopleClient.KEY_SECRET_ENV_VAR,
    ):
        monkeypatch.setenv(variable, "")
    plant_region_state.reset()


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_k: QMessageBox.StandardButton.Discard,
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _gallery(qtbot: Any) -> tuple[CategoryDropdown, Any, Any]:
    """A real dropdown over the real bundled Okra (scoped) and Tomato (unscoped)."""
    okra = GalleryItem("Okra", ToolType.PERENNIAL, ObjectType.PERENNIAL, species="okra")
    tomato = GalleryItem(
        "Tomato", ToolType.PERENNIAL, ObjectType.PERENNIAL, species="tomato"
    )
    dropdown = CategoryDropdown(GalleryCategory("Vegetables & Herbs", [okra, tomato]))
    qtbot.addWidget(dropdown)
    buttons = {button.item.species: button for button in dropdown._buttons}
    return dropdown, buttons["okra"], buttons["tomato"]


def _capture_catalogue(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> tuple[PlantSearchDialog, list[PlantSearchDialog]]:
    """Open the app's Search Plant Database action without a modal event loop."""
    captured: list[PlantSearchDialog] = []

    def reject(dialog: PlantSearchDialog) -> QDialog.DialogCode:
        captured.append(dialog)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(PlantSearchDialog, "exec", reject)
    window._on_search_plant_database()
    assert len(captured) == 1
    return captured[0], captured


def _save_and_reopen(window: GardenPlannerApp, tmp_path: Any, name: str) -> None:
    window._project_manager.mark_clean()
    target = tmp_path / name
    window._project_manager.save(window.canvas_scene, target)
    window._project_manager.new_project()
    assert window._project_manager.location is None
    assert plant_region_state.plan_region is None
    window._open_project_file(str(target))


def test_phoenix_location_flows_to_catalogue_gallery_and_reopen(
    window: GardenPlannerApp,
    qtbot: Any,
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def accept(dialog: LocationDialog) -> QDialog.DialogCode:
        dialog._lat_spin.setValue(PHOENIX["latitude"])
        dialog._lon_spin.setValue(PHOENIX["longitude"])
        assert dialog._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(LocationDialog, "exec", accept)
    window._on_set_location()

    location = window._project_manager.location
    assert location is not None
    assert location[REGION_KEY] == ARIZONA_LOWER_DESERT
    assert location[REGION_SOURCE_KEY] == "derived"
    assert plant_region_state.plan_region == ARIZONA_LOWER_DESERT

    _save_and_reopen(window, tmp_path, "phoenix.ogp")
    location = window._project_manager.location
    assert location is not None
    assert plan_region(location) == (ARIZONA_LOWER_DESERT, "derived")
    assert plant_region_state.plan_region == ARIZONA_LOWER_DESERT

    from open_garden_planner.ui.operations.objects import place_plant

    created = place_plant(
        window._agent_host.op_context,
        x=100.0,
        y=100.0,
        object_type="PERENNIAL",
        species="Okra",
    )
    placed = next(
        item for item in window.canvas_scene.items()
        if str(getattr(item, "item_id", "")) == created["item_id"]
    )
    assert "regions" not in placed.metadata["plant_species"]

    dialog, _ = _capture_catalogue(window, monkeypatch)
    try:
        assert dialog._active_plan_region() == ARIZONA_LOWER_DESERT
        assert not dialog.region_filter.isChecked()
        dialog.search_input.setText("Okra")
        dialog._perform_search()
        assert dialog.results_list.count() == 1
        row = dialog.results_list.item(0)
        assert "Arizona lower desert" not in row.text(), "a matching record is unbadged"
        dialog.region_filter.setChecked(True)
        assert plant_region_state.my_region_only is True
        row = dialog.results_list.item(0)
        assert "Arizona lower desert" not in row.text()
    finally:
        dialog.reject()

    plant_region_state.set_my_region_only(False)
    dropdown, okra, tomato = _gallery(qtbot)
    assert okra._region_label.isHidden() and not okra.isHidden()
    assert not tomato.isHidden()
    # The shared session filter reaches the app's real toolbar gallery too.
    dropdown._region_filter.setChecked(True)
    assert plant_region_state.my_region_only is True
    toolbar_dropdowns = window.category_toolbar._category_dropdowns
    assert toolbar_dropdowns
    assert all(d._region_filter.isChecked() for d in toolbar_dropdowns)
    assert not okra.isHidden() and not tomato.isHidden()
    dropdown._region_filter.setChecked(False)


def test_berlin_region_is_unknown_unset_and_filters_and_overrides_after_reopen(
    window: GardenPlannerApp,
    qtbot: Any,
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def accept(dialog: LocationDialog) -> QDialog.DialogCode:
        dialog._lat_spin.setValue(BERLIN["latitude"])
        dialog._lon_spin.setValue(BERLIN["longitude"])
        assert dialog._region_status.text() == "Unknown region"
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(LocationDialog, "exec", accept)
    window._on_set_location()

    location = window._project_manager.location
    assert location is not None
    assert REGION_KEY not in location and REGION_SOURCE_KEY not in location
    assert plan_region(location) == (None, "unset")
    assert plant_region_state.plan_region is None

    _save_and_reopen(window, tmp_path, "berlin.ogp")
    location = window._project_manager.location
    assert location is not None
    assert REGION_KEY not in location
    assert plant_region_state.plan_region is None
    assert plant_region_state.my_region_only is False

    dialog, _ = _capture_catalogue(window, monkeypatch)
    try:
        assert dialog._active_plan_region() is None
        dialog.search_input.setText("Prickly Pear")
        dialog._perform_search()
        assert dialog.results_list.count() == 1
        row = dialog.results_list.item(0)
        assert "Arizona lower desert" in row.text()
        dialog.region_filter.setChecked(True)
        assert plant_region_state.my_region_only is True
        assert dialog.results_list.count() == 0, "the low-desert record is filtered out"
        dialog.search_input.setText("Solanum lycopersicum")
        dialog._perform_search()
        assert dialog.results_list.count() == 1, "the unscoped record stays visible"
    finally:
        dialog.reject()

    plant_region_state.set_my_region_only(False)
    dropdown, okra, tomato = _gallery(qtbot)
    assert not okra._region_label.isHidden()
    assert okra._region_label.text() == "Arizona lower desert"
    dropdown._region_filter.setChecked(True)
    assert okra.isHidden() and not tomato.isHidden()
    dropdown._region_filter.setChecked(False)

    # A user override in the real dialog survives another save/reopen.
    def accept_override(dialog: LocationDialog) -> QDialog.DialogCode:
        combo = dialog._region_combo
        index = next(
            i
            for i in range(combo.count())
            if combo.itemData(i) == (ARIZONA_LOWER_DESERT, "user")
        )
        combo.setCurrentIndex(index)
        assert dialog._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(LocationDialog, "exec", accept_override)
    window._on_set_location()
    location = window._project_manager.location
    assert location is not None
    assert plan_region(location) == (ARIZONA_LOWER_DESERT, "user")
    assert plant_region_state.plan_region == ARIZONA_LOWER_DESERT

    _save_and_reopen(window, tmp_path, "berlin-overridden.ogp")
    location = window._project_manager.location
    assert location is not None
    assert plan_region(location) == (ARIZONA_LOWER_DESERT, "user")
    assert plant_region_state.plan_region == ARIZONA_LOWER_DESERT


def test_bundled_example_and_template_load_with_region_unset(
    window: GardenPlannerApp,
    qtbot: Any,
    tmp_path: Any,
) -> None:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.services.bundled_species_db import lookup_species
    from open_garden_planner.ui.plant_creation import build_plant

    raw_okra = dict(lookup_species("Okra") or {})
    assert raw_okra.get("regions")
    placed = build_plant(
        window.canvas_scene,
        QPointF(200.0, 200.0),
        ObjectType.PERENNIAL,
        25.0,
        species_name="Okra",
        species_dict=raw_okra,
    )
    assert "regions" not in placed.metadata["plant_species"]

    entry = next(entry for entry in bundled_examples("en") if entry.path.stem == "mediterranean-courtyard")
    window._project_manager.mark_clean()
    window._open_template_file(str(entry.path))
    location = window._project_manager.location
    assert location is not None, "the bundled example carries a location"
    assert REGION_KEY not in location and REGION_SOURCE_KEY not in location
    assert plant_region_state.plan_region is None

    # Even a stored legacy location inside the low-desert polygon (no region keys)
    # stays unset when reopened: load time never derives a region.
    window._project_manager.mark_clean()
    window._project_manager.set_location(dict(PHOENIX))
    assert plant_region_state.plan_region is None
    legacy = tmp_path / "phoenix-legacy.ogp"
    window._project_manager.mark_clean()
    window._project_manager.save(window.canvas_scene, legacy)
    window._project_manager.new_project()
    window._open_project_file(str(legacy))
    location = window._project_manager.location
    assert location is not None
    assert location["latitude"] == PHOENIX["latitude"]
    assert REGION_KEY not in location and REGION_SOURCE_KEY not in location
    assert plant_region_state.plan_region is None
