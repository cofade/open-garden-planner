"""#1334: the owner's plan — shared-corner polygons, attached rectangle and Cancel.

Loads a plan with the snapshot from the issue (two 90-degree polygons connected at
one corner/edge and a rotated rectangle attached at one corner), then adds the
satisfiable corner coincidences in both pick orders. Also pins the genuine-conflict
minimal core, the conflict dialog's canonical rows and Cancel's clean visual state.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor

from open_garden_planner.core.constraints import AnchorRef, ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem
from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge
from open_garden_planner.ui.constraint_presentation import (
    constraint_residual,
    constraint_satisfied,
    descriptor_for_name,
)
from open_garden_planner.ui.dialogs.constraint_conflict_dialog import (
    ConstraintConflictDialog,
)
from open_garden_planner.ui.operations import constraints as ops
from open_garden_planner.ui.operations.constraints import ConstraintConflict

LAYER_ID = "42e190e7-c635-4c9e-ae1b-b7782a9905f2"
TERRACE = UUID("7d97c57d-fd6d-4fa7-9285-4e8d377a2f96")
GREENHOUSE = UUID("6d819a56-8546-4607-afb0-7312bdd6f9c4")
RECT = UUID("4625d3c1-65d2-47be-bbba-ca38b25b49ae")
RIDGE = UUID("1ae36d88-46ab-4174-8c35-d9d3c3be5c5c")
EXISTING_RECT_GREENHOUSE = UUID("c7df6918-5c9a-4a58-b1b6-40717e8bd22b")

TERRACE_POINTS = [
    (867.7499398842492, 928.7392038367273),
    (860.7122839057449, 573.4504918153291),
    (568.2934543403767, 366.4435243304292),
    (403.09470220138746, 599.8039098916854),
]
GREENHOUSE_POINTS = [
    (860.677398647602, 889.7914640977323),
    (1318.2051161548281, 991.1970830526003),
    (1402.2339938604873, 616.499049275309),
    (918.0386117097638, 507.67779262577164),
]


def _anchor(item: UUID, kind: str, index: int) -> dict[str, Any]:
    return {"item_id": str(item), "anchor_type": kind, "anchor_index": index}


def _constraint(
    cid: str,
    kind: str,
    a: tuple[UUID, str, int],
    b: tuple[UUID, str, int],
    target: float,
    c: tuple[UUID, str, int] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "constraint_id": cid,
        "anchor_a": _anchor(*a),
        "anchor_b": _anchor(*b),
        "target_distance": target,
        "visible": True,
        "constraint_type": kind,
    }
    if c is not None:
        record["anchor_c"] = _anchor(*c)
    return record


def _owner_plan_payload() -> dict[str, Any]:
    """The raw plan snapshot from issue #1334 (Unbenannt.ogp, format 1.4)."""
    return {
        "version": "1.4",
        "metadata": {"modified": "2026-12-30T20:06:54.304680+00:00"},
        "canvas": {"width": 2400.0, "height": 1600.0},
        "layers": [
            {
                "id": LAYER_ID,
                "name": "Ebene 1",
                "visible": True,
                "locked": False,
                "opacity": 1.0,
                "z_order": 0,
                "permaculture_layer": None,
            }
        ],
        "objects": [
            {
                "type": "polygon",
                "item_id": str(TERRACE),
                "points": [{"x": x, "y": y} for x, y in TERRACE_POINTS],
                "object_type": "TERRACE_PATIO",
                "layer_id": LAYER_ID,
                "fill_color": "#ffdeb887",
                "stroke_color": "#ffa0522d",
                "stroke_width": 2.0,
                "fill_pattern": "WOOD",
                "fill_transform": {
                    "angle_deg": 35.0,
                    "scale": 1.0,
                    "offset_x_cm": 0.0,
                    "offset_y_cm": 0.0,
                },
                "stroke_style": "SOLID",
                "stack_order": 1024,
            },
            {
                "type": "rectangle",
                "item_id": str(RECT),
                "x": 1427.7502683952123,
                "y": 683.6247749784455,
                "width": 200.0,
                "height": 300.0,
                "object_type": "GENERIC_RECTANGLE",
                "layer_id": LAYER_ID,
                "fill_color": "#ff90ee90",
                "stroke_color": "#ff228b22",
                "stroke_width": 2.0,
                "fill_pattern": "SOLID",
                "stroke_style": "SOLID",
                "rotation_angle": 23.316125386847183,
                "stack_order": 4096,
            },
            {
                "type": "polygon",
                "item_id": str(GREENHOUSE),
                "points": [{"x": x, "y": y} for x, y in GREENHOUSE_POINTS],
                "object_type": "GREENHOUSE",
                "metadata": {"ridge_item_id": str(RIDGE)},
                "layer_id": LAYER_ID,
                "fill_color": "#ffd2e6f5",
                "stroke_color": "#ffa0a5aa",
                "stroke_width": 2.5,
                "fill_pattern": "GLASS",
                "stroke_style": "SOLID",
                "rotation_angle": -15.654816893671118,
                "stack_order": 2048,
            },
            {
                "type": "polyline",
                "item_id": str(RIDGE),
                "points": [
                    {"x": 884.6887941591417, "y": 765.9017316763975},
                    {"x": 1366.4722722492213, "y": 740.5266648015746},
                ],
                "object_type": "ROOF_RIDGE",
                "metadata": {
                    "owner_polygon_id": str(GREENHOUSE),
                    "ridge_finish": "aluminium",
                },
                "layer_id": LAYER_ID,
                "stroke_color": "#ffb0b5b9",
                "stroke_width": 2.0,
                "stack_order": 3072,
            },
        ],
        "constraints": [
            _constraint(
                "06ef877f-96ed-43e0-81ef-f45d0712197c",
                "ANGLE",
                (TERRACE, "CORNER", 0),
                (TERRACE, "CORNER", 3),
                90.0,
                (TERRACE, "CORNER", 2),
            ),
            _constraint(
                "5e6b076a-5bcf-4ec9-ae35-4a8ecd6c0636",
                "ANGLE",
                (TERRACE, "CORNER", 3),
                (TERRACE, "CORNER", 2),
                90.0,
                (TERRACE, "CORNER", 1),
            ),
            _constraint(
                "6baaa27d-26b5-4539-8d9e-8d8804eb08c7",
                "POINT_ON_EDGE",
                (GREENHOUSE, "CORNER", 0),
                (TERRACE, "CORNER", 3),
                0.0,
                (TERRACE, "CORNER", 0),
            ),
            _constraint(
                "500b570f-eade-4cc9-beb8-02c283e6904b",
                "COINCIDENT",
                (GREENHOUSE, "CORNER", 3),
                (TERRACE, "CORNER", 1),
                0.0,
            ),
            _constraint(
                "3afd678d-ecf6-491f-8c19-41cfe36489d5",
                "ANGLE",
                (GREENHOUSE, "CORNER", 2),
                (GREENHOUSE, "CORNER", 1),
                90.0,
                (GREENHOUSE, "CORNER", 0),
            ),
            _constraint(
                "1165cb83-2b88-495e-ac7a-ac4e71928435",
                "ANGLE",
                (GREENHOUSE, "CORNER", 3),
                (GREENHOUSE, "CORNER", 2),
                90.0,
                (GREENHOUSE, "CORNER", 1),
            ),
            _constraint(
                str(EXISTING_RECT_GREENHOUSE),
                "COINCIDENT",
                (RECT, "CORNER", 2),
                (GREENHOUSE, "CORNER", 1),
                0.0,
            ),
        ],
    }


@pytest.fixture
def plan_file(tmp_path: Path) -> Path:
    path = tmp_path / "owner_1334.ogp"
    path.write_text(json.dumps(_owner_plan_payload(), indent=1), encoding="utf-8")
    return path


def _open(plan_file: Path, qtbot: Any) -> tuple[CanvasView, CanvasScene]:
    scene = CanvasScene(width_cm=2400, height_cm=1600)
    ProjectManager().load(scene, plan_file)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    scene.update_dimension_lines()
    return view, scene


def _scene_state(scene: CanvasScene) -> tuple[Any, ...]:
    shapes: list[Any] = []
    for item in scene.items():
        if getattr(item, "item_id", None) is None:
            continue
        geometry: Any = None
        if hasattr(item, "polygon"):
            geometry = tuple((round(p.x(), 6), round(p.y(), 6)) for p in item.polygon())
        elif hasattr(item, "rect"):
            rect = item.rect()
            geometry = tuple(
                round(value, 6)
                for value in (rect.x(), rect.y(), rect.width(), rect.height())
            )
        elif hasattr(item, "points"):
            geometry = tuple((round(p.x(), 6), round(p.y(), 6)) for p in item.points)
        shapes.append(
            (
                str(item.item_id),
                round(item.pos().x(), 6),
                round(item.pos().y(), 6),
                round(item.rotation(), 6),
                geometry,
            )
        )
    constraints = sorted(
        (str(cid), c.to_dict()) for cid, c in scene.constraint_graph.constraints.items()
    )
    return sorted(shapes), constraints


def _coincident(
    view: CanvasView,
    first: tuple[UUID, int],
    second: tuple[UUID, int],
) -> dict[str, Any]:
    return ops.add_constraint(
        view.operation_context,
        constraint_type="COINCIDENT",
        a_item_id=str(first[0]),
        a_anchor_type="CORNER",
        a_anchor_index=first[1],
        b_item_id=str(second[0]),
        b_anchor_type="CORNER",
        b_anchor_index=second[1],
    )


def _all_satisfied(scene: CanvasScene, *, tolerance: float = 0.05) -> bool:
    constraints = scene.constraint_graph.constraints.values()
    return all(constraint_satisfied(scene, c) for c in constraints) and max(
        (constraint_residual(scene, c) or 0.0) for c in constraints
    ) <= tolerance + 1e-6


def _dimension_line_colors(scene: CanvasScene) -> dict[str, tuple[tuple[int, ...], ...]]:
    out: dict[str, tuple[tuple[int, ...], ...]] = {}
    for cid, group in scene.dimension_line_manager._groups.items():
        colors = []
        for item in group.items:
            pen = item.pen() if callable(getattr(item, "pen", None)) else None
            if pen is not None:
                color = pen.color()
                colors.append((color.red(), color.green(), color.blue()))
        out[str(cid)] = tuple(sorted(set(colors)))
    return out


def test_owner_plan_loads_with_the_documented_baseline(plan_file: Path, qtbot: Any) -> None:
    view, scene = _open(plan_file, qtbot)
    graph = scene.constraint_graph
    assert len(graph.constraints) == 7
    assert EXISTING_RECT_GREENHOUSE in graph.constraints
    assert view.command_manager.undo_depth == 0


@pytest.mark.parametrize("order", ["greenhouse_first", "terrace_first"])
def test_closing_the_shared_corner_of_two_90_degree_polygons_succeeds(
    plan_file: Path, qtbot: Any, order: str
) -> None:
    view, scene = _open(plan_file, qtbot)
    before = _scene_state(scene)
    depth = view.command_manager.undo_depth
    first, second = (
        ((GREENHOUSE, 0), (TERRACE, 0))
        if order == "greenhouse_first"
        else ((TERRACE, 0), (GREENHOUSE, 0))
    )

    result = _coincident(view, first, second)

    assert UUID(result["constraint_id"]) in scene.constraint_graph.constraints
    assert len(scene.constraint_graph.constraints) == 8
    assert _all_satisfied(scene)
    assert view.command_manager.undo_depth == depth + 1
    after = _scene_state(scene)

    view.command_manager.undo()
    assert _scene_state(scene) == before
    assert view.command_manager.undo_depth == depth
    view.command_manager.redo()
    assert _scene_state(scene) == after
    assert _all_satisfied(scene)


@pytest.mark.parametrize("order", ["rectangle_first", "greenhouse_first"])
@pytest.mark.parametrize("rectangle_corner", [0, 1, 2, 3])
def test_second_rectangle_corner_on_the_greenhouse_lower_right_succeeds(
    plan_file: Path, qtbot: Any, order: str, rectangle_corner: int
) -> None:
    view, scene = _open(plan_file, qtbot)
    before = _scene_state(scene)
    depth = view.command_manager.undo_depth
    first, second = (
        ((RECT, rectangle_corner), (GREENHOUSE, 2))
        if order == "rectangle_first"
        else ((GREENHOUSE, 2), (RECT, rectangle_corner))
    )

    result = _coincident(view, first, second)

    assert UUID(result["constraint_id"]) in scene.constraint_graph.constraints
    assert len(scene.constraint_graph.constraints) == 8
    assert _all_satisfied(scene)
    assert view.command_manager.undo_depth == depth + 1
    after = _scene_state(scene)

    view.command_manager.undo()
    assert _scene_state(scene) == before
    view.command_manager.redo()
    assert _scene_state(scene) == after
    assert _all_satisfied(scene)


def test_closing_the_corner_then_attaching_the_rectangle_succeeds_in_one_session(
    plan_file: Path, qtbot: Any
) -> None:
    view, scene = _open(plan_file, qtbot)
    before = _scene_state(scene)
    depth = view.command_manager.undo_depth

    _coincident(view, (GREENHOUSE, 0), (TERRACE, 0))
    assert _all_satisfied(scene)
    _coincident(view, (RECT, 0), (GREENHOUSE, 2))
    assert _all_satisfied(scene)
    assert len(scene.constraint_graph.constraints) == 9
    assert view.command_manager.undo_depth == depth + 2

    view.command_manager.undo()
    view.command_manager.undo()
    assert _scene_state(scene) == before
    assert view.command_manager.undo_depth == depth


@pytest.mark.parametrize("order", ["rectangle_first", "greenhouse_first"])
def test_a_genuine_conflict_names_only_the_minimal_core_deterministically(
    plan_file: Path, qtbot: Any, order: str
) -> None:
    """The rectangle's corner 2 is already on G1: putting it on G3 too would
    collapse the greenhouse diagonal, so only the existing attachment conflicts.
    """
    view, scene = _open(plan_file, qtbot)
    before = _scene_state(scene)
    depth = view.command_manager.undo_depth
    first, second = (
        ((RECT, 2), (GREENHOUSE, 3))
        if order == "rectangle_first"
        else ((GREENHOUSE, 3), (RECT, 2))
    )

    with pytest.raises(ConstraintConflict) as caught:
        _coincident(view, first, second)

    assert {str(cid) for cid in caught.value.conflict_ids} == {
        str(EXISTING_RECT_GREENHOUSE)
    }
    assert _scene_state(scene) == before
    assert view.command_manager.undo_depth == depth


def test_conflict_dialog_rows_use_canonical_descriptor_and_object_labels(
    plan_file: Path, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view, scene = _open(plan_file, qtbot)
    asked: list[list[tuple[Any, str]]] = []
    monkeypatch.setattr(
        ConstraintConflictDialog,
        "ask",
        staticmethod(lambda rows, **_kwargs: asked.append(rows) or None),
    )

    ctx = view.operation_context
    a = ops.resolve_anchor(ctx, str(RECT), "CORNER", 0, "a")
    b = ops.resolve_anchor(ctx, str(GREENHOUSE), "CORNER", 1, "b")
    assert view.apply_constraint(ConstraintType.COINCIDENT, a, b) is None

    assert len(asked) == 1
    expected_text, _tooltip = descriptor_for_name("COINCIDENT").render(
        "Rectangle", "Greenhouse", 0.0
    )
    assert asked[0] == [(EXISTING_RECT_GREENHOUSE, expected_text)]
    assert "\n" not in asked[0][0][1]


def test_cancel_clears_stale_red_visuals_and_leaves_plan_and_history_unchanged(
    plan_file: Path, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view, scene = _open(plan_file, qtbot)
    baseline_colors = _dimension_line_colors(scene)
    before = _scene_state(scene)
    depth = view.command_manager.undo_depth
    redo_depth = len(view.command_manager._redo_stack)

    # Simulate stale trial paint: recolour a satisfied angle line red.
    stale_group = scene.dimension_line_manager._groups[
        UUID("06ef877f-96ed-43e0-81ef-f45d0712197c")
    ]
    recoloured = False
    for item in stale_group.items:
        if callable(getattr(item, "pen", None)):
            pen = item.pen()
            pen.setColor(QColor(220, 40, 40))
            item.setPen(pen)
            recoloured = True
    assert recoloured
    assert _dimension_line_colors(scene) != baseline_colors

    seen_inside: list[dict[str, tuple[tuple[int, ...], ...]]] = []

    def reject(rows: list[tuple[Any, str]], parent: Any = None) -> None:
        seen_inside.append(_dimension_line_colors(scene))
        return None

    monkeypatch.setattr(ConstraintConflictDialog, "ask", staticmethod(reject))

    ctx = view.operation_context
    a = ops.resolve_anchor(ctx, str(RECT), "CORNER", 2, "a")
    b = ops.resolve_anchor(ctx, str(GREENHOUSE), "CORNER", 3, "b")
    assert view.apply_constraint(ConstraintType.COINCIDENT, a, b) is None

    assert seen_inside == [baseline_colors], "the dialog opened over stale red lines"
    assert _scene_state(scene) == before
    assert view.command_manager.undo_depth == depth
    assert len(view.command_manager._redo_stack) == redo_depth
    assert _dimension_line_colors(scene) == baseline_colors


def test_cancel_restores_the_linked_ridge_after_an_intraobject_parallel_trial(
    canvas: CanvasView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A vertex-bearing conflict probe must not persist rejected ridge geometry."""
    scene = canvas.scene()
    ctx = canvas.operation_context
    layer_id = scene.active_layer.id
    polygon = PolygonItem(
        [QPointF(0, 0), QPointF(400, 0), QPointF(350, 300), QPointF(50, 250)],
        object_type=ObjectType.GREENHOUSE,
        layer_id=layer_id,
    )
    polygon.setPos(500, 300)
    scene.addItem(polygon)
    ridge = build_linked_ridge(polygon, layer_id)
    assert ridge is not None
    scene.addItem(ridge)

    def corner(item: Any, index: int) -> Any:
        return next(
            point
            for point in get_anchor_points(item)
            if point.anchor_type == AnchorType.CORNER and point.anchor_index == index
        )

    # Pin every vertex to a fixed partner so the PARALLEL trial has a genuine
    # conflict instead of letting the solver deform an unpinned sibling vertex.
    for index in range(4):
        target = corner(polygon, index).point
        partner = RectangleItem(target.x(), target.y(), 40, 40, layer_id=layer_id)
        scene.addItem(partner)
        ops.lock_object_position(ctx, item_id=str(partner.item_id))
        scene.constraint_graph.add_constraint(
            AnchorRef(polygon.item_id, AnchorType.CORNER, index),
            AnchorRef(partner.item_id, AnchorType.CORNER, 0),
            0.0,
            constraint_type=ConstraintType.COINCIDENT,
        )
    scene.update_dimension_lines()

    before = _scene_state(scene)
    depth = canvas.command_manager.undo_depth
    redo_depth = len(canvas.command_manager._redo_stack)
    a = ops.resolve_anchor(ctx, str(polygon.item_id), "EDGE_BOTTOM", 0, "a")
    b = ops.resolve_anchor(ctx, str(polygon.item_id), "EDGE_TOP", 2, "b")
    asked: list[list[tuple[Any, str]]] = []

    def cancel(rows: list[tuple[Any, str]], parent: Any = None) -> None:
        asked.append(rows)
        return None

    monkeypatch.setattr(ConstraintConflictDialog, "ask", staticmethod(cancel))
    assert canvas.apply_constraint(ConstraintType.PARALLEL, a, b) is None

    assert len(asked) == 1 and asked[0], "the fixture must exercise a real conflict"
    assert _scene_state(scene) == before
    assert canvas.command_manager.undo_depth == depth
    assert len(canvas.command_manager._redo_stack) == redo_depth

    path = tmp_path / "cancel-ridge.ogp"
    ProjectManager().save(scene, path)
    reloaded = CanvasScene(width_cm=2000, height_cm=1200)
    ProjectManager().load(reloaded, path)

    def scene_points(item: Any, points: list[Any]) -> list[tuple[float, float]]:
        return [
            (round(item.mapToScene(point).x(), 6), round(item.mapToScene(point).y(), 6))
            for point in points
        ]

    loaded_polygon = next(
        item
        for item in reloaded.items()
        if getattr(item, "object_type", None) is ObjectType.GREENHOUSE
    )
    loaded_ridge = next(
        item
        for item in reloaded.items()
        if getattr(item, "object_type", None) is ObjectType.ROOF_RIDGE
    )
    assert scene_points(loaded_polygon, list(loaded_polygon.polygon())) == scene_points(
        polygon, list(polygon.polygon())
    )
    assert scene_points(loaded_ridge, loaded_ridge.points) == scene_points(
        ridge, ridge.points
    )
    assert len(reloaded.constraint_graph.constraints) == len(scene.constraint_graph.constraints)
