"""UI test: the plant search dialog honours the advisory region filter (#1250).

Drives the real bundled catalogue: a low-desert-only record (Prickly Pear) and an
unscoped record (Tomato) at different plan regions and checkbox states.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.services.plant_api import PlantAPIManager
from open_garden_planner.services.plant_api.perenual_client import PerenualClient
from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient
from open_garden_planner.services.plant_api.trefle_client import TrefleClient
from open_garden_planner.ui.dialogs.plant_search_dialog import PlantSearchDialog
from open_garden_planner.ui.plant_region_names import region_display_name
from open_garden_planner.ui.plant_region_state import plant_region_state


class _StubLibrary:
    """No custom plants: the library lives in the shared app-data directory."""

    def search_plants(self, query: str) -> list:
        return []

    def get_all_plants(self) -> list:
        return []


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.get_plant_library",
        lambda: _StubLibrary(),
    )
    monkeypatch.setenv(TrefleClient.API_TOKEN_ENV_VAR, "")
    monkeypatch.setenv(PerenualClient.API_KEY_ENV_VAR, "")
    monkeypatch.setenv(PermapeopleClient.KEY_ID_ENV_VAR, "")
    monkeypatch.setenv(PermapeopleClient.KEY_SECRET_ENV_VAR, "")
    plant_region_state.reset()
    yield
    plant_region_state.reset()


def _make_dialog(qtbot) -> PlantSearchDialog:
    dialog = PlantSearchDialog(PlantAPIManager())
    qtbot.addWidget(dialog)
    return dialog


def test_low_desert_only_record_badges_and_filters_while_unscoped_stays(
    qtbot,
) -> None:
    dialog = _make_dialog(qtbot)
    assert dialog.region_filter.isChecked() is False
    assert dialog.region_filter.text() == "My region only"

    dialog.search_input.setText("Prickly Pear")
    dialog._perform_search()
    assert dialog.results_list.count() == 1
    row = dialog.results_list.item(0)
    plant = row.data(Qt.ItemDataRole.UserRole)
    assert plant is not None
    assert plant.scientific_name == "Opuntia ficus-indica"
    badge = region_display_name(ARIZONA_LOWER_DESERT)
    assert badge in row.text()
    assert badge in row.toolTip()
    assert row.toolTip().startswith("Region:")

    # Selection and data roles stay intact when a badge is shown.
    dialog.results_list.setCurrentRow(0)
    assert dialog.selected_plant is not None
    assert dialog.selected_plant.scientific_name == "Opuntia ficus-indica"

    # Filter on with no plan region: the low-desert-only record disappears.
    dialog.region_filter.setChecked(True)
    assert plant_region_state.my_region_only is True
    assert dialog.results_list.count() == 0

    # A matching plan region brings it back, unbadged (it matches).
    plant_region_state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert dialog.results_list.count() == 1
    row = dialog.results_list.item(0)
    assert badge not in row.text()
    assert row.toolTip() == ""
    assert row.data(Qt.ItemDataRole.UserRole).scientific_name == "Opuntia ficus-indica"

    # The unscoped record stays visible under the filter and carries no badge.
    dialog.search_input.setText("Solanum lycopersicum")
    dialog._perform_search()
    assert dialog.results_list.count() == 1
    row = dialog.results_list.item(0)
    assert badge not in row.text()
    assert row.toolTip() == ""
    assert row.data(Qt.ItemDataRole.UserRole).scientific_name == "Solanum lycopersicum"

    # Unchecking in the dialog turns the shared session filter off again.
    plant_region_state.set_plan_region(None)
    assert dialog.results_list.count() == 1
    dialog.search_input.setText("Prickly Pear")
    dialog._perform_search()
    assert dialog.results_list.count() == 0
    dialog.region_filter.setChecked(False)
    assert plant_region_state.my_region_only is False
    assert dialog.results_list.count() == 1
    assert badge in dialog.results_list.item(0).text()

    dialog.reject()
