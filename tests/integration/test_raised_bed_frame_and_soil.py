"""Integration tests: a raised bed's soil fill and its frame material (#1322).

A raised bed is a frame around soil. Its fill -- colour, pattern, pattern
transform -- describes the 3D soil, and ``metadata["raised_bed_frame_material"]``
chooses the frame (absent/None is the default wooden planks). Legacy plans whose
fill pattern named an architectural material (CORTEN, STONE, ...) are migrated by
the loader to that frame material plus a SOIL fill.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.item_look import fill_brush
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.raised_bed_frame import FRAME_MATERIAL_KEY, frame_material
from open_garden_planner.core.scene3d import RecordingSink, SceneDiff, SceneSync
from open_garden_planner.core.scene3d.builders import production_registry
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import RectangleItem
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.panels.properties_panel import ColorButton
from open_garden_planner.ui.view3d.snapshot import snapshot_records


def _raised_bed(scene: CanvasScene, **kwargs: Any) -> RectangleItem:
    item = RectangleItem(100.0, 100.0, 300.0, 120.0,
                         object_type=ObjectType.RAISED_BED,
                         layer_id=scene.active_layer.id, **kwargs)
    item.metadata["object_height_cm"] = 50.0
    item.setBrush(fill_brush(item, item.fill_color))
    scene.addItem(item)
    return item


def _field(panel: PropertiesPanel, label_text: str) -> Any:
    form = panel._form_layout
    for i in range(form.rowCount()):
        label_item = form.itemAt(i, form.ItemRole.LabelRole)
        field_item = form.itemAt(i, form.ItemRole.FieldRole)
        if label_item is None or field_item is None:
            continue
        widget = label_item.widget()
        if isinstance(widget, QLabel) and widget.text() == label_text:
            return field_item.widget() or field_item.layout()
    raise AssertionError(f"no form row {label_text!r}")


def _choose(panel: PropertiesPanel, label: str, data: Any) -> None:
    combo = _field(panel, label)
    assert isinstance(combo, QComboBox)
    index = combo.findData(data)
    assert index >= 0, f"{label} has no entry {data!r}"
    combo.setCurrentIndex(index)


def _set_angle(panel: PropertiesPanel, degrees: float) -> None:
    spin = _field(panel, "Pattern Angle:")
    assert isinstance(spin, QDoubleSpinBox)
    spin.setValue(degrees)


class TestRaisedBedDefaults:
    def test_a_new_raised_bed_has_soil_texture_and_a_wooden_frame(self, qtbot) -> None:
        scene = CanvasScene(width_cm=1000, height_cm=1000)
        bed = _raised_bed(scene)
        assert bed.fill_pattern is FillPattern.SOIL
        assert frame_material(bed.metadata) is None

        record = snapshot_records(scene)[str(bed.item_id)]
        assert record.material.pattern == "SOIL"
        assert "surface_pattern" not in record.params  # default wooden planks

        sink = RecordingSink()
        sync = SceneSync(sink, production_registry(), validate=True)
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        walls, soil = sink.item(str(bed.item_id)).parts
        assert [walls.name, soil.name] == ["walls", "soil"]
        assert walls.tinted is False and not walls.fill_texture
        assert soil.fill_texture is True and soil.tinted is False
        assert sink.item(str(bed.item_id)).material.pattern == "SOIL"


class TestRaisedBedFrameMigrationAndPersistence:
    def test_a_legacy_architectural_fill_migrates_to_frame_and_soil(self) -> None:
        legacy = {
            "type": "rectangle", "object_type": "RAISED_BED",
            "x": 0.0, "y": 0.0, "width": 300.0, "height": 120.0,
            "fill_pattern": "CORTEN", "fill_color": "#ff9c4e2c",
            "metadata": {"object_height_cm": 50.0},
        }
        item = ProjectManager._deserialize_item(dict(legacy))
        assert isinstance(item, RectangleItem)
        assert item.fill_pattern is FillPattern.SOIL
        # The legacy fill colour was the frame's rust colour, not soil: reset.
        assert item.fill_color.name(QColor.NameFormat.HexArgb) == "#ff8b5a2b"
        assert item.metadata[FRAME_MATERIAL_KEY] == "CORTEN"
        assert frame_material(item.metadata) == "CORTEN"

    def test_a_legacy_bed_with_null_metadata_still_migrates(self) -> None:
        """#1317 senior review SR-007: an explicit null metadata is not a dict."""
        legacy = {
            "type": "rectangle", "object_type": "RAISED_BED",
            "x": 0.0, "y": 0.0, "width": 300.0, "height": 120.0,
            "fill_pattern": "CORTEN", "fill_color": "#ff9c4e2c",
            "metadata": None,
        }
        item = ProjectManager._deserialize_item(dict(legacy))
        assert isinstance(item, RectangleItem)
        assert item.fill_pattern is FillPattern.SOIL
        assert item.fill_color.name(QColor.NameFormat.HexArgb) == "#ff8b5a2b"
        assert item.metadata[FRAME_MATERIAL_KEY] == "CORTEN"

    def test_a_legacy_architectural_fill_keeps_a_soil_coloured_fill(self) -> None:
        legacy = {
            "type": "rectangle", "object_type": "RAISED_BED",
            "x": 0.0, "y": 0.0, "width": 300.0, "height": 120.0,
            "fill_pattern": "CORTEN", "fill_color": "#ff5b4636",
            "metadata": {"object_height_cm": 50.0},
        }
        item = ProjectManager._deserialize_item(dict(legacy))
        assert item is not None and item.fill_pattern is FillPattern.SOIL
        assert item.fill_color.name(QColor.NameFormat.HexArgb) == "#ff5b4636"
        assert item.metadata[FRAME_MATERIAL_KEY] == "CORTEN"

    def test_legacy_solid_or_wood_fills_keep_their_pattern_and_no_frame(self) -> None:
        for pattern_name in ("SOLID", "SOIL", "WOOD", "DECKING"):
            raw = {
                "type": "rectangle", "object_type": "RAISED_BED",
                "x": 0.0, "y": 0.0, "width": 300.0, "height": 120.0,
                "fill_pattern": pattern_name,
            }
            item = ProjectManager._deserialize_item(raw)
            assert item is not None
            assert item.fill_pattern is FillPattern[pattern_name], pattern_name
            assert FRAME_MATERIAL_KEY not in item.metadata

    def test_a_new_wood_frame_with_corten_soil_round_trips_without_migrating(
        self, qtbot, tmp_path: Path
    ) -> None:
        scene = CanvasScene(width_cm=1000, height_cm=1000)
        bed = _raised_bed(scene)
        bed.fill_pattern = FillPattern.CORTEN
        bed.fill_color = QColor(156, 78, 44)
        bed.setBrush(fill_brush(bed, bed.fill_color))
        bed.metadata.pop("object_height_cm", None)
        # No frame set: the default wooden frame with a deliberately CORTEN soil.

        path = tmp_path / "wood_frame_corten_soil.ogp"
        ProjectManager().save(scene, path)
        document = json.loads(path.read_text(encoding="utf-8"))
        (saved,) = document["objects"]
        assert saved["fill_pattern"] == "CORTEN"
        assert saved["metadata"] == {FRAME_MATERIAL_KEY: None}

        loaded_scene = CanvasScene()
        ProjectManager().load(loaded_scene, path)
        (loaded,) = [i for i in loaded_scene.items() if isinstance(i, RectangleItem)]
        assert loaded.fill_pattern is FillPattern.CORTEN
        assert FRAME_MATERIAL_KEY in loaded.metadata
        assert loaded.metadata[FRAME_MATERIAL_KEY] is None
        assert frame_material(loaded.metadata) is None

    def test_an_ordinary_bed_writes_no_frame_marker_and_no_such_key_exists(self) -> None:
        scene = CanvasScene(width_cm=1000, height_cm=1000)
        bed = _raised_bed(scene)
        saved = ProjectManager._serialize_item(bed)
        assert saved is not None
        # Default SOIL fill needs no frame marker; the height metadata is all there is.
        assert saved["metadata"] == {"object_height_cm": 50.0}
        plain = RectangleItem(100.0, 100.0, 300.0, 120.0,
                              object_type=ObjectType.RAISED_BED,
                              layer_id=scene.active_layer.id)
        plain_saved = ProjectManager._serialize_item(plain)
        assert plain_saved is not None and "metadata" not in plain_saved
        garden_bed = RectangleItem(100.0, 100.0, 300.0, 120.0,
                                   object_type=ObjectType.GARDEN_BED,
                                   layer_id=scene.active_layer.id)
        garden_bed.fill_pattern = FillPattern.CORTEN
        garden_bed.setBrush(fill_brush(garden_bed, garden_bed.fill_color))
        saved_bed = ProjectManager._serialize_item(garden_bed)
        assert saved_bed is not None and "metadata" not in saved_bed

    def test_a_corten_soil_copied_with_clipboard_data_does_not_become_a_frame(self) -> None:
        data = {
            "type": "rectangle", "object_type": "RAISED_BED",
            "x": 0.0, "y": 0.0, "width": 300.0, "height": 120.0,
        }
        item = ProjectManager._deserialize_item(dict(data))
        assert item is not None and item.fill_pattern is FillPattern.SOIL
        item.fill_pattern = FillPattern.CORTEN
        item.setBrush(fill_brush(item, item.fill_color))
        saved = ProjectManager._serialize_item(item)
        assert saved is not None
        assert saved["metadata"] == {FRAME_MATERIAL_KEY: None}
        copied = ProjectManager._deserialize_item(saved)
        assert copied is not None and copied.fill_pattern is FillPattern.CORTEN
        assert frame_material(copied.metadata) is None

    def test_frame_material_and_soil_fill_round_trip_together(
        self, qtbot, tmp_path: Path
    ) -> None:
        scene = CanvasScene(width_cm=1000, height_cm=1000)
        bed = _raised_bed(scene)
        bed.metadata[FRAME_MATERIAL_KEY] = "STONE"
        bed.fill_pattern = FillPattern.GRAVEL
        bed.fill_color = QColor(170, 140, 110)
        bed.setBrush(fill_brush(bed, bed.fill_color))

        path = tmp_path / "stone_frame_gravel_soil.ogp"
        ProjectManager().save(scene, path)
        loaded_scene = CanvasScene()
        ProjectManager().load(loaded_scene, path)
        (loaded,) = [i for i in loaded_scene.items() if isinstance(i, RectangleItem)]
        assert frame_material(loaded.metadata) == "STONE"
        assert loaded.fill_pattern is FillPattern.GRAVEL
        assert loaded.fill_color == QColor(170, 140, 110)
        record = snapshot_records(loaded_scene)[str(loaded.item_id)]
        assert record.material.pattern == "GRAVEL"
        assert record.params["surface_pattern"] == "STONE"


class TestRaisedBedPanelTo3D:
    def test_soil_edits_update_the_3d_material_and_frame_edits_only_the_frame(
        self, qtbot
    ) -> None:
        """#1322: fill colour/pattern/transform reach the 3D soil via material-only
        updates; the frame material rebuilds the walls with the soil untouched."""
        scene = CanvasScene(width_cm=1000, height_cm=1000)
        view = CanvasView(scene)
        qtbot.addWidget(view)
        view.set_snap_enabled(False)
        panel = PropertiesPanel(command_manager=view.command_manager)
        qtbot.addWidget(panel)
        bed = _raised_bed(scene)
        item_id = str(bed.item_id)
        panel.set_selected_items([bed])

        sink = RecordingSink()
        sync = SceneSync(sink, production_registry(), validate=True)
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        assert sink.item(item_id).material.pattern == "SOIL"

        # Frame material -> geometry changes; walls become baked corten, soil stays fill.
        _choose(panel, "Frame Material:", "CORTEN")
        assert bed.metadata[FRAME_MATERIAL_KEY] == "CORTEN"
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(geometry=(item_id,))
        walls, soil = sink.item(item_id).parts
        assert walls.name == "walls" and walls.tinted is False
        assert walls.surface == "corten"
        assert soil.name == "soil" and soil.fill_texture is True
        assert soil.surface == "soil"

        # Fill pattern -> material only; the frame surface and parts stay.
        _choose(panel, "Fill Pattern:", FillPattern.GRAVEL)
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(material=(item_id,))
        held = sink.item(item_id)
        assert held.material.pattern == "GRAVEL"
        assert held.parts[0].surface == "corten"
        assert held.parts[1].fill_texture is True

        # Fill colour -> material only.
        button = _field(panel, "Fill Color:")
        assert isinstance(button, ColorButton)
        button.set_color(QColor(156, 78, 44))
        panel._on_color_changed(bed, "fill_color", button)
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(material=(item_id,))
        assert sink.item(item_id).material.fill_rgba == (156, 78, 44, 255)
        assert sink.item(item_id).parts[0].surface == "corten"

        # Pattern angle -> material only, carried as the mesh fill transform.
        _set_angle(panel, 30.0)
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(material=(item_id,))
        material = sink.item(item_id).material
        assert material.pattern == "GRAVEL"
        assert material.fill_rgba == (156, 78, 44, 255)
        assert material.mesh_fill_transform.angle_deg == 30.0
        assert sink.item(item_id).parts[0].surface == "corten"

        # Back to the wooden frame -> geometry only; soil fill/transform are untouched.
        _choose(panel, "Frame Material:", None)
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(geometry=(item_id,))
        held = sink.item(item_id)
        assert held.parts[0].tinted is False and not held.parts[0].fill_texture
        assert held.parts[1].fill_texture is True
        assert held.material.pattern == "GRAVEL"
        assert held.material.mesh_fill_transform.angle_deg == 30.0

        # One undo restores CORTEN; the soil still carries its fill edit.
        view.command_manager.undo()
        changed = sync.apply(snapshot_records(scene))
        assert changed == SceneDiff(geometry=(item_id,))
        assert sink.item(item_id).parts[0].surface == "corten"
        assert sink.item(item_id).material.pattern == "GRAVEL"
