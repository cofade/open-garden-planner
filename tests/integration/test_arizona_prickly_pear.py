"""Integration test (§8.10): an Arizona species placed from the plant search (#1042, part 2).

The user opens the plant search under the German UI, types "Prickly Pear", picks the
result and drops it on the canvas. What the plan then holds is pinned end to end:

- the German name the app shows for the species (the catalogue's, not the English record);
- the bundled record behind the plant (scientific name, importer-set USDA symbol, region);
- the picture it draws: its own cactus sprite (the barrel), never the pear tree the
  old substring rule gave a "prickly PEAR";
- the task list: the calendar-less Arizona records make no sow or harvest task; the
  re-anchored desert vegetables follow the reviewed frost anchor (Okra after last frost;
  Mustard Greens only with a first-fall frost), so the plan's frost dates decide their
  tasks. A tomato placed the same way does.
"""

from __future__ import annotations

import datetime
import json

import pytest
from PyQt6.QtCore import QLocale, QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent
from PyQt6.QtWidgets import QApplication

from open_garden_planner.core import i18n
from open_garden_planner.core.plant_art import traits_for
from open_garden_planner.core.plant_art.resolve import (
    GROUP_SPECIES,
    resolve_sprite,
)
from open_garden_planner.core.plant_forge import PART_FOLIAGE, forge_record
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.scene3d.builders.plants import plant_sprite
from open_garden_planner.services.bundled_species_db import get_species_entry
from open_garden_planner.services.plant_api import PlantAPIManager
from open_garden_planner.services.task_generator import (
    build_plan_state,
    generate_all,
    generate_for_date_window,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.dialogs.plant_search_dialog import PlantSearchDialog
from open_garden_planner.ui.plant_traits import species_display_name
from open_garden_planner.ui.view3d.snapshot import snapshot_records

LAST_FROST = "04-25"
TODAY = datetime.date(2026, 4, 25)


class _StubLibrary:
    """No custom plants: the library lives in the app-data directory all tests share."""

    def search_plants(self, query: str) -> list:
        return []

    def get_all_plants(self) -> list:
        return []


@pytest.fixture(autouse=True)
def _stub_custom_library(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.get_plant_library",
        lambda: _StubLibrary(),
    )


@pytest.fixture
def german(qapp: QApplication, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(i18n, "_system_locale", lambda: QLocale("de_DE"), raising=False)
    i18n.load_translator(qapp, "de")
    yield
    monkeypatch.undo()
    i18n.load_translator(qapp, "en")


@pytest.fixture
def canvas(qtbot) -> CanvasView:
    view = CanvasView(CanvasScene(width_cm=5000, height_cm=3000))
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return view


def _search_and_pick(qtbot, query: str):
    """Type ``query`` into the plant search and select its first result, as a user does."""
    dialog = PlantSearchDialog(PlantAPIManager())
    qtbot.addWidget(dialog)
    dialog.search_input.setText(query)
    dialog._perform_search()
    assert dialog.results_list.count() >= 1, query
    dialog.results_list.setCurrentRow(0)
    plant = dialog.selected_plant
    assert plant is not None
    return plant


def _drop_search_result(view: CanvasView, plant) -> CircleItem:
    """Drop the picked species on the canvas through the same drop path the plant lists use."""
    mime = QMimeData()
    mime.setText("plant_list:search-result")
    mime.setData("application/x-ogp-plant-data", json.dumps(plant.to_dict()).encode("utf-8"))
    point = view.mapFromScene(QPointF(300, 300))
    view.dropEvent(QDropEvent(
        QPointF(point), Qt.DropAction.CopyAction, mime,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    items = [i for i in view.scene().items() if isinstance(i, CircleItem)]
    assert len(items) == 1
    return items[0]


def _tasks(view: CanvasView, *, first_frost: str | None = None) -> list:
    pm = ProjectManager()
    frost_dates = {"last_spring_frost": LAST_FROST}
    if first_frost is not None:
        frost_dates["first_fall_frost"] = first_frost
    pm.set_location({"frost_dates": frost_dates})
    state = build_plan_state(
        view.scene(), pm, frost_alerts=[], soil_service=None, today=TODAY, actionable_only=False,
    )
    return generate_all(state) + generate_for_date_window(
        state, datetime.date(2025, 10, 1), datetime.date(2027, 6, 30),
    )


def _sow_or_harvest(tasks: list) -> list:
    return [t for t in tasks if t.source == "calendar" or "sow" in t.task_type
            or t.task_type in ("harvest", "transplant")]


def test_prickly_pear_from_search_to_canvas_under_german_ui(qtbot, canvas, german) -> None:
    plant = _search_and_pick(qtbot, "Prickly Pear")
    assert plant.scientific_name == "Opuntia ficus-indica"

    item = _drop_search_result(canvas, plant)
    record = item.metadata["plant_species"]

    # (b) the bundled record is what was placed.
    assert record["scientific_name"] == "Opuntia ficus-indica"
    assert record["usda_symbol"] == "OPFI"
    # ``regions`` is a catalogue key: PlantSpeciesData does not carry it into the snapshot,
    # so it is read off the bundled record the snapshot names.
    assert get_species_entry(record["scientific_name"])["regions"] == ["arizona_lower_desert"]

    # (c) the picture: a category sprite, never the pear tree or any pear.
    kind = item.object_type.name
    category = item.plant_category.name if item.plant_category else None
    sprite = resolve_sprite(kind, item.plant_species, category)
    assert sprite is not None
    assert sprite.group == GROUP_SPECIES
    assert sprite.name == "cactus"

    # (c2) 3D: the same record forges the cactus form, not a leaf rosette (#1196).
    snapshot = snapshot_records(canvas.scene(), TODAY)[str(item.item_id)]
    built_from = plant_sprite(snapshot)
    assert built_from == sprite
    assert traits_for(built_from).archetype == "cactus"
    assert {part.name for part in forge_record(snapshot)} == {PART_FOLIAGE}

    # (d) no sow, transplant or harvest task from a calendar the species does not carry.
    assert _sow_or_harvest(_tasks(canvas)) == []

    # (a) the German name the app shows, from the compiled catalogue, not the English record.
    shown = species_display_name(record)
    assert shown, "the species has a display name"
    assert shown != "Prickly Pear", "the German catalogue names the species"
    assert i18n.current_language() == "de"


@pytest.mark.parametrize("query", ["Cowpea", "Tepary Bean", "Roselle", "Jicama"])
def test_calendar_less_arizona_vegetables_make_no_sow_tasks(qtbot, canvas, query: str) -> None:
    plant = _search_and_pick(qtbot, query)
    assert "arizona_lower_desert" in get_species_entry(plant.scientific_name)["regions"]
    _drop_search_result(canvas, plant)
    assert _sow_or_harvest(_tasks(canvas)) == []
    assert _sow_or_harvest(_tasks(canvas, first_frost="10-15")) == []


@pytest.mark.parametrize("query", ["Okra", "Mustard Greens"])
def test_reanchored_arizona_vegetables_follow_their_frost_anchor(
    qtbot, canvas, query: str
) -> None:
    plant = _search_and_pick(qtbot, query)
    _drop_search_result(canvas, plant)
    if query == "Okra":
        tasks = _sow_or_harvest(_tasks(canvas))
        assert any(
            t.task_type == "direct_sow" and t.start_date == datetime.date(2026, 5, 9)
            for t in tasks
        )
        assert any(t.task_type == "harvest" for t in tasks)
    else:
        # Mustard Greens is first-frost anchored: absent until the plan has one.
        assert _sow_or_harvest(_tasks(canvas)) == []
        tasks = _sow_or_harvest(_tasks(canvas, first_frost="10-15"))
        assert any(
            t.task_type == "direct_sow"
            and t.start_date == datetime.date(2026, 7, 30)
            and t.end_date < datetime.date(2026, 10, 15)
            for t in tasks
        )
        assert any(t.task_type == "harvest" for t in tasks)


def test_a_tomato_placed_the_same_way_does_make_calendar_tasks(qtbot, canvas) -> None:
    """The control: the path above is able to produce sow tasks, so their absence means something."""
    plant = _search_and_pick(qtbot, "Solanum lycopersicum")
    _drop_search_result(canvas, plant)
    assert any(t.source == "calendar" for t in _tasks(canvas))
