"""#806 "windows lit at night" end to end (§8.10).

live house (drawn with the HOUSE tool) → Properties panel checkbox → one undo step
→ ``snapshot_records`` → ``SceneSync`` (production registry) → ``RecordingSink``
→ the engine's surface look and the night look that makes it glow; and a save and
a load.

Asserted:

1. the Windows row of a building is a checkbox, off by default; ticking it is ONE
   undo step that stores ``True`` (and nothing else); unticking REMOVES the key;
   the panel shows the value after an undo and a redo;
2. the 3D scene follows: the house's record carries ``windows_lit`` and its facade's
   panes become a ``glass_lit`` part — and an untouched plan's records are exactly
   what they were (no param, no part: nothing rebuilds for anyone who never used it);
3. the engine glows the part at night and only then: its surface look is lit glass,
   and the living look's garden-light ramp (``lampGlow``, which the pane's shader
   multiplies) is 0 by day and 1 at night;
4. the switch survives a save and a load, and is additive: a plan that never used it
   saves without the key, so its file is what it was (no FILE_VERSION bump needed).

Nothing is rendered here: the render tier shows the glow (``test_view3d_night_render``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QCheckBox, QLabel

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.building_lights import WINDOWS_LIT_KEY
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.scene3d import RecordingSink, SceneSync, SunState
from open_garden_planner.core.scene3d.builders import production_registry
from open_garden_planner.core.scene3d.materials import LIT_GLASS_SURFACE
from open_garden_planner.core.scene3d.record import PARAM_WINDOWS_LIT
from open_garden_planner.core.scene3d.weather import living_look
from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.view3d.quick3d.look import scene_properties
from open_garden_planner.ui.view3d.quick3d.materials import surface_look
from open_garden_planner.ui.view3d.snapshot import snapshot_records

BERLIN = (52.52, 13.405)


def _field(panel: PropertiesPanel, label_text: str) -> Any:
    form = panel._form_layout
    for row in range(form.rowCount()):
        label = form.itemAt(row, form.ItemRole.LabelRole)
        field = form.itemAt(row, form.ItemRole.FieldRole)
        if label is not None and field is not None and isinstance(label.widget(), QLabel) \
                and label_text in label.widget().text():
            return field.widget()
    return None


def _draw_house(view: CanvasView, mouse_event: Any) -> PolygonItem:
    scene = view.scene()
    before = set(scene.items())
    view.set_active_tool(ToolType.HOUSE)
    tool = view.tool_manager.active_tool
    corners = [(1000.0, 800.0), (1900.0, 800.0), (1900.0, 1340.0), (1000.0, 1340.0)]
    for x, y in corners:
        tool.mouse_press(mouse_event, QPointF(x, y))
    tool.mouse_double_click(mouse_event, QPointF(*corners[-1]))
    (house,) = [i for i in set(scene.items()) - before if isinstance(i, PolygonItem)]
    return house


class Pipeline:
    """snapshot → sync → sink with the production registry."""

    def __init__(self, scene: Any) -> None:
        self.scene = scene
        self.sink = RecordingSink()
        self.sync = SceneSync(self.sink, production_registry(), validate=True)

    def tick(self) -> None:
        self.sync.apply(snapshot_records(self.scene))
        assert self.sync.failures == {}

    def parts(self, item: Any) -> dict[str, Any]:
        return {part.name: part for part in self.sink.item(str(item.item_id)).parts}


@pytest.fixture
def house(canvas: CanvasView, mouse_event: Any) -> PolygonItem:
    return _draw_house(canvas, mouse_event)


def test_the_switch_is_one_undo_step_and_reaches_the_3d_scene(canvas: CanvasView,
                                                               house: PolygonItem) -> None:
    commands = canvas.command_manager
    pipeline = Pipeline(canvas.scene())
    pipeline.tick()
    dark_records = dict(pipeline.sync.records)
    dark_parts = pipeline.parts(house)
    assert "lit_windows" not in dark_parts
    assert PARAM_WINDOWS_LIT not in dark_records[str(house.item_id)].params

    panel = PropertiesPanel(command_manager=commands)
    panel.set_selected_items([house])
    check = _field(panel, "Windows")
    assert isinstance(check, QCheckBox) and not check.isChecked()
    assert "glowing warm at night" in check.toolTip()

    changes: list[bool] = []
    commands.stack_changed.connect(lambda: changes.append(True))
    check.setChecked(True)
    assert house.metadata[WINDOWS_LIT_KEY] is True and len(changes) == 1
    assert commands.undo_description == "Change windows lit at night"   # the i18n gate reads it

    # the 3D scene: the param, and the panes as lit glass
    pipeline.tick()
    assert pipeline.sync.records[str(house.item_id)].params[PARAM_WINDOWS_LIT] is True
    lit_parts = pipeline.parts(house)
    windows = lit_parts["lit_windows"]
    assert windows.surface == LIT_GLASS_SURFACE and windows.mesh.triangle_count > 0
    assert (lit_parts["facade"].mesh.triangle_count + windows.mesh.triangle_count
            == dark_parts["facade"].mesh.triangle_count)
    look = surface_look(windows.material_kind, windows.surface)
    assert look is not None and look.properties["surfaceLit"] == 1.0

    # ONE undo step: back to dark glass, the key gone (not False), the panel unticked
    commands.undo()
    panel.set_selected_items([house])
    assert WINDOWS_LIT_KEY not in house.metadata
    assert not _field(panel, "Windows").isChecked()
    pipeline.tick()
    assert "lit_windows" not in pipeline.parts(house)
    assert pipeline.sync.records[str(house.item_id)] == dark_records[str(house.item_id)]
    commands.redo()
    panel.set_selected_items([house])
    assert house.metadata[WINDOWS_LIT_KEY] is True and _field(panel, "Windows").isChecked()

    # unticking removes the key (a stored False would change an old plan's file)
    _field(panel, "Windows").setChecked(False)
    assert WINDOWS_LIT_KEY not in house.metadata


def test_the_glow_follows_the_garden_lights_by_night_only(canvas: CanvasView,
                                                          house: PolygonItem) -> None:
    """The pane's shader multiplies ``surfaceLit`` by the scene's ``lampGlow`` — the
    living look's garden-light ramp: dark by day, full at night."""
    day = scene_properties(living_look(SunState.at_place(*BERLIN, datetime(2026, 6, 21, 11, tzinfo=UTC))))
    night = scene_properties(living_look(SunState.at_place(*BERLIN, datetime(2026, 6, 21, 22, 30,
                                                                             tzinfo=UTC))))
    assert day["lampGlow"] == 0.0 and night["lampGlow"] == 1.0


def test_the_switch_survives_a_save_and_a_load(canvas: CanvasView, house: PolygonItem,
                                               tmp_path) -> None:
    house.metadata[WINDOWS_LIT_KEY] = True
    manager = ProjectManager()
    path = tmp_path / "lit.ogp"
    manager.save(canvas.scene(), path)
    canvas.scene().clear()
    manager.load(canvas.scene(), path)
    (loaded,) = [i for i in canvas.scene().items() if getattr(i, "object_type", None) is ObjectType.HOUSE]
    assert loaded.metadata[WINDOWS_LIT_KEY] is True
    pipeline = Pipeline(canvas.scene())
    pipeline.tick()
    assert pipeline.parts(loaded)["lit_windows"].surface == LIT_GLASS_SURFACE
    # additive: switched off, the plan's file does not carry the key at all
    del loaded.metadata[WINDOWS_LIT_KEY]
    plain = tmp_path / "plain.ogp"
    manager.save(canvas.scene(), plain)
    assert WINDOWS_LIT_KEY not in plain.read_text(encoding="utf-8")
