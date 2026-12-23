"""#1234 integration: raised containers, rotated frames and a workspace size edit."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QPolygonF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.core.commands import (
    CreateItemCommand,
    ResizeItemCommand,
    RotateItemCommand,
)
from open_garden_planner.core.object_height import METADATA_KEY, SOIL_DROP_CM
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_forge import LOD0, forge_record
from open_garden_planner.core.scene3d import pose_points, pose_ring
from open_garden_planner.ui.canvas.geometry_apply import (
    apply_rect_like_geometry,
    apply_rotation,
    build_circle_resize,
)
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.garden_item import note_plan_changed
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.view3d.snapshot import snapshot_records

JUNE = date(2026, 6, 21)


def _forge_tree(record: Any, height: float):
    parts = forge_record(record, lod=LOD0, cache=None)
    wood = next(p.mesh for p in parts if p.name == "wood")
    pos = wood.positions.astype(np.float64)
    nrm = wood.normals.astype(np.float64)
    assert np.isfinite(pos).all() and np.isfinite(nrm).all()
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-4)
    tri = wood.indices.reshape(-1, 3).astype(np.int64)
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    good = np.linalg.norm(face, axis=1) > 1e-8
    dots = (face[good] * nrm[tri[good]].mean(axis=1)).sum(axis=1) / (
        np.linalg.norm(face[good], axis=1)
        * np.linalg.norm(nrm[tri[good]].mean(axis=1), axis=1)
    )
    assert float(dots.min()) > 0.0
    assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=0.05)
    assert float(pos[:, 2].max()) == pytest.approx(height, abs=0.8)
    return wood, pos


def test_rotated_raised_bed_and_plant_outside_linked_bed(canvas: Any) -> None:
    """#1234: the bottom terminates exactly on local soil inside a rotated raised bed,
    the root flare stays inside the container, and a plant linked to a bed it is not
    inside stands on the ground without being lifted."""
    scene, commands = canvas.scene(), canvas.command_manager
    layer = scene.active_layer.id
    bed = RectangleItem(340.0, 240.0, 320.0, 220.0, object_type=ObjectType.RAISED_BED,
                        layer_id=layer)
    bed.metadata[METADATA_KEY] = 46.0
    commands.execute(CreateItemCommand(scene, bed, "bed"))
    commands.execute(RotateItemCommand(bed, 0.0, 34.0, apply_rotation))

    # An off-centre point inside the rotated bed frame.
    inside_point = bed.mapToScene(bed.rect().center() + QPointF(70.0, 28.0))
    tree = CircleItem(inside_point.x(), inside_point.y(), 42.0,
                      object_type=ObjectType.TREE, metadata={METADATA_KEY: 420.0},
                      layer_id=layer)
    tree.plant_species = "Oak"
    commands.execute(CreateItemCommand(scene, tree, "tree"))
    assert tree.parent_bed_id == bed.item_id

    outside = CircleItem(1050.0, 900.0, 46.0, object_type=ObjectType.TREE,
                         metadata={METADATA_KEY: 380.0}, layer_id=layer)
    outside.plant_species = "Birch"
    commands.execute(CreateItemCommand(scene, outside, "outside"))
    # Deliberately keep an explicit link to a bed whose shape does NOT contain it.
    outside.parent_bed_id = bed.item_id

    records = snapshot_records(scene, JUNE)
    bed_record = records[str(bed.item_id)]
    tree_record = records[str(tree.item_id)]
    outside_record = records[str(outside.item_id)]
    assert tree_record.parent_id == str(bed.item_id)
    assert tree_record.transform.base_cm == pytest.approx(46.0 - SOIL_DROP_CM)
    assert bed_record.transform.rotation_deg == pytest.approx(34.0)
    # The linked plant outside the bed stands on the garden floor (item_base_cm rule).
    assert outside_record.transform.base_cm == 0.0

    wood, local = _forge_tree(tree_record, 420.0)
    world = pose_points(tree_record.transform, local)
    assert float(world[:, 2].min()) == pytest.approx(
        tree_record.transform.base_cm, abs=0.05,
    )
    # The trunk's root zone (bottom ring and flared base) lies inside the rotated bed.
    bed_poly = QPolygonF([QPointF(e, n) for e, n in
                          pose_ring(bed_record.transform, bed_record.footprints[0])])
    root_zone = world[local[:, 2] <= 0.10 * 420.0]
    assert len(root_zone) > 0
    for e, n, _z in root_zone:
        assert bed_poly.containsPoint(QPointF(float(e), float(n)), Qt.FillRule.OddEvenFill)
    # And it is never below the soil or wider than the container bottom ring rule.
    assert float(world[:, 2].min()) >= tree_record.transform.base_cm - 1e-3

    outside_wood, outside_local = _forge_tree(outside_record, 380.0)
    outside_world = pose_points(outside_record.transform, outside_local)
    assert float(outside_wood.positions[:, 2].min()) == pytest.approx(0.0, abs=0.05)
    assert float(outside_world[:, 2].min()) == pytest.approx(0.0, abs=0.05)
    # The same wood carries no vertices below its local soil.
    assert float(local[:, 2].min()) >= -1e-3


def test_workspace_size_edit_reforges_the_same_parts_with_wood_form(
        qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """#1234: after editing a tree's height and spread in the real workspace, the
    production worker replaces the same parts and upload count; the new wood keeps
    finite unit normals, outward winding and its bottom at local soil."""
    from open_garden_planner.ui.view3d import workspace as workspace_module
    from open_garden_planner.ui.view3d.workspace import WorkspaceMode
    from tests.integration.test_view3d_workspace import build_app3d, first_pass
    from tests.integration.test_view3d_workspace_widget import wait_for_pipeline

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "information",
                        lambda *_a, **_k: QMessageBox.StandardButton.Ok)
    window, engines = build_app3d(qtbot, monkeypatch, tmp_path)
    workspace = window._workspace
    monkeypatch.setattr(workspace_module, "quick3d_engine", workspace.engine_factory)
    monkeypatch.setenv("OGP_RENDER3D", "1")
    item = CircleItem(500.0, 500.0, 100.0, object_type=ObjectType.TREE,
                      metadata={METADATA_KEY: 400.0})
    item.plant_species = "Oak"
    window.canvas_view.command_manager.execute(CreateItemCommand(window.canvas_scene, item, "oak"))
    workspace.set_mode(WorkspaceMode.VIEW3D)
    first_pass(workspace, qtbot)
    worker = workspace._forge_worker
    assert worker is not None
    qtbot.waitUntil(lambda: worker.pending_count == 0, timeout=60_000)
    item_id = str(item.item_id)
    initial_parts = engines.sink.item(item_id).parts
    names = [p.name for p in initial_parts]
    kinds = [p.material_kind for p in initial_parts]
    assert {"wood", "foliage"} <= set(names)
    initial_wood = next(p.mesh for p in initial_parts if p.name == "wood")
    assert float(initial_wood.positions[:, 2].max()) == pytest.approx(400.0, abs=1.0)

    # Real size edit through the same paths the UI/agent use: spread resize + height.
    old, new = build_circle_resize(item, item.rect().width() * 1.4, keep_center=True)
    window.canvas_view.command_manager.execute(
        ResizeItemCommand(item, old, new, apply_rect_like_geometry)
    )
    item.metadata[METADATA_KEY] = 520.0
    note_plan_changed(item.scene())
    wait_for_pipeline(workspace, qtbot)
    qtbot.waitUntil(lambda: worker.pending_count == 0, timeout=60_000)
    qtbot.waitUntil(
        lambda: float(next(p.mesh for p in engines.sink.item(item_id).parts
                           if p.name == "wood").positions[:, 2].max()) > 500.0,
        timeout=60_000,
    )
    edited_parts = engines.sink.item(item_id).parts
    assert [p.name for p in edited_parts] == names
    assert [p.material_kind for p in edited_parts] == kinds
    assert len(edited_parts) == len(initial_parts)  # same upload/part count
    wood = next(p.mesh for p in edited_parts if p.name == "wood")
    pos = wood.positions.astype(np.float64)
    nrm = wood.normals.astype(np.float64)
    assert np.isfinite(pos).all()
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-4)
    tri = wood.indices.reshape(-1, 3).astype(np.int64)
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    area = np.linalg.norm(face, axis=1)
    good = area > 1e-8
    dots = (face[good] * nrm[tri[good]].mean(axis=1)).sum(axis=1) / (
        area[good] * np.linalg.norm(nrm[tri[good]].mean(axis=1), axis=1)
    )
    assert float(dots.min()) > 0.0
    assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=0.05)
    assert float(pos[:, 2].max()) == pytest.approx(520.0, abs=1.0)
    # The spread edit reached the foliage/wood crown radius (width grew ~1.4x).
    initial_fol = next(p.mesh for p in initial_parts if p.name == "foliage")
    edited_fol = next(p.mesh for p in edited_parts if p.name == "foliage")
    initial_span = float(np.ptp(initial_fol.positions[:, 0]))
    edited_span = float(np.ptp(edited_fol.positions[:, 0]))
    assert edited_span > 1.2 * initial_span
    window.close()
