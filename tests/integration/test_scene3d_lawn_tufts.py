"""Lawn tufts (#1246) end to end — a live lawn → ``snapshot_records`` → ``SceneSync``
(production registry) → ``RecordingSink``, plus the canvas tool and undo stack.

Asserted:

1. an ordinary lawn's ``lawn_blades`` part is the tufted sward: ground detail, tinted,
   never casting a shadow, grouped headings at the same count, cached once;
2. a terrace painted above it cuts its blades out through the snapshot's cut-outs and
   re-masks the remembered sward (cache hit, no new memory), undo brings the identical
   mesh back;
3. Low/Medium (``without_lawn_blades``) synthesizes or caches no sward; clearing the
   cache regrows the same grouped mesh deterministically;
4. a flat mulch bed drawn with the MULCH tool over the lawn cuts the grouped blades
   out through the context's grown cut-out, and undo restores the same mesh.

Nothing is rendered: the sink is the recording double.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PyQt6.QtCore import QPointF

from open_garden_planner.core.commands import CreateItemCommand
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.scene3d import RecordingSink, SceneSync
from open_garden_planner.core.scene3d.builders import production_registry, surfaces
from open_garden_planner.core.scene3d.context import without_lawn_blades
from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from tests.unit.test_scene3d_l4_surfaces import _blade_pairs, _heading_dot


def _blades(sink: RecordingSink, item: Any) -> Any:
    return next(part for part in sink.item(str(item.item_id)).parts
                if part.name == surfaces.LAWN_BLADES)


def _mesh_roots_and_headings(blades: Any) -> tuple[np.ndarray, np.ndarray]:
    """Each blade's root and its lean direction from the five-vertex mesh."""
    points = blades.mesh.positions.astype(np.float64).reshape(-1, 5, 3)
    roots = points[:, :2, :2].mean(axis=1)
    offset = points[:, 4, :2] - roots
    return roots, np.arctan2(offset[:, 1], offset[:, 0])


def _add_lawn(canvas: CanvasView) -> RectangleItem:
    scene = canvas.scene()
    lawn = RectangleItem(0.0, 0.0, 800.0, 600.0, object_type=ObjectType.LAWN,
                         layer_id=scene.active_layer.id)
    canvas.command_manager.execute(CreateItemCommand(scene, lawn, "lawn"))
    return lawn


def test_a_tufted_lawn_cuts_out_undoes_low_medium_and_regrows_the_same_mesh(
        canvas: CanvasView, qtbot: object) -> None:
    surfaces.clear_lawn_cache()
    try:
        scene = canvas.scene()
        lawn = _add_lawn(canvas)
        sink = RecordingSink()
        sync = SceneSync(sink, production_registry(), validate=True)
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        blades = _blades(sink, lawn)
        assert blades.ground_detail and blades.tinted and not blades.casts_shadow
        first_mesh = blades.mesh
        info = surfaces.sward_cache_info()
        assert (info["misses"], info["entries"]) == (1, 1)
        assert 0 < info["bytes"] <= surfaces.SWARD_CACHE_BYTES
        first_bytes = info["bytes"]

        roots, heading = _mesh_roots_and_headings(blades)
        near, far = _blade_pairs(roots)
        assert len(near[0]) > 1000 and len(far[0]) > 5000
        near_cos, far_cos = _heading_dot(heading, near), _heading_dot(heading, far)
        assert near_cos > 0.15 and abs(far_cos) < 0.05

        # a terrace painted above the lawn cuts its blades out and re-masks the cached sward
        terrace = RectangleItem(100.0, 100.0, 200.0, 200.0,
                                object_type=ObjectType.TERRACE_PATIO,
                                layer_id=scene.active_layer.id)
        canvas.command_manager.execute(CreateItemCommand(scene, terrace, "terrace"))
        records = snapshot_records(scene)
        sync.apply(records)
        assert sync.failures == {}
        cut = _blades(sink, lawn)
        assert cut.mesh.vertex_count < first_mesh.vertex_count
        cut_roots, _cut_heading = _mesh_roots_and_headings(cut)
        (ring,) = records[str(lawn.item_id)].params["lawn_cutouts"]
        assert not surfaces._inside(cut_roots, np.asarray(ring, dtype=np.float64)).any()
        info = surfaces.sward_cache_info()
        assert (info["misses"], info["hits"], info["entries"]) == (1, 1, 1)
        assert info["bytes"] == first_bytes

        canvas.command_manager.undo()
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        assert _blades(sink, lawn).mesh == first_mesh
        assert surfaces.sward_cache_info()["misses"] == 1

        # Low/Medium: no blade synthesis or upload, and no sward cache work
        records = snapshot_records(scene)
        low = without_lawn_blades(records)
        assert low[str(lawn.item_id)].params["lawn_blades"] == 0
        before = surfaces.sward_cache_info()
        low_sink = RecordingSink()
        low_sync = SceneSync(low_sink, production_registry(), validate=True)
        low_sync.apply(low)
        assert low_sync.failures == {}
        assert not [part for part in low_sink.item(str(lawn.item_id)).parts
                    if part.name == surfaces.LAWN_BLADES]
        assert surfaces.sward_cache_info() == before

        # clearing the cache regrows the same grouped mesh, deterministically
        surfaces.clear_lawn_cache()
        again = RecordingSink()
        again_sync = SceneSync(again, production_registry(), validate=True)
        again_sync.apply(records)
        assert again_sync.failures == {}
        assert _blades(again, lawn).mesh == first_mesh
        assert surfaces.sward_cache_info()["misses"] == 1
    finally:
        surfaces.clear_lawn_cache()


def test_a_mulch_bed_drawn_over_a_tufted_lawn_cuts_the_blades_and_undo_restores_the_mesh(
        canvas: CanvasView, qtbot: object, mouse_event: Any) -> None:
    surfaces.clear_lawn_cache()
    try:
        scene = canvas.scene()
        lawn = _add_lawn(canvas)
        sink = RecordingSink()
        sync = SceneSync(sink, production_registry(), validate=True)
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        first_mesh = _blades(sink, lawn).mesh
        first_bytes = surfaces.sward_cache_info()["bytes"]

        before = set(scene.items())
        canvas.set_active_tool(ToolType.MULCH)
        tool = canvas.tool_manager.active_tool
        corners = [(200.0, 150.0), (500.0, 150.0), (500.0, 400.0), (200.0, 400.0)]
        for x, y in corners:
            tool.mouse_press(mouse_event, QPointF(x, y))
        tool.mouse_double_click(mouse_event, QPointF(*corners[-1]))
        (bed,) = [item for item in set(scene.items()) - before if isinstance(item, PolygonItem)]

        records = snapshot_records(scene)
        sync.apply(records)
        assert sync.failures == {}
        assert records[str(bed.item_id)].params["surface_pattern"] == "MULCH"
        cut = _blades(sink, lawn)
        assert cut.mesh.vertex_count < first_mesh.vertex_count
        cut_roots, _cut_heading = _mesh_roots_and_headings(cut)
        cutout = records[str(lawn.item_id)].params["lawn_cutouts"][0]
        assert not surfaces._inside(cut_roots, np.asarray(cutout, dtype=np.float64)).any()
        info = surfaces.sward_cache_info()
        assert (info["misses"], info["hits"], info["entries"]) == (1, 1, 1)
        assert info["bytes"] == first_bytes      # the mulch cut-out re-masks the same sward

        canvas.command_manager.undo()
        sync.apply(snapshot_records(scene))
        assert sync.failures == {}
        assert _blades(sink, lawn).mesh == first_mesh
        assert surfaces.sward_cache_info()["misses"] == 1
    finally:
        surfaces.clear_lawn_cache()
