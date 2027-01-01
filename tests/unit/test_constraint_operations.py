"""The constraint operations (#819): specs, the type partition, refusals, one undo step.

Built on a bare scene and view (no app), like the other operation unit tests. Every
refusal must leave the saved constraints, the geometry and the undo depth exactly as
they were; every success must be one undo step that one undo reverses exactly.
"""

from __future__ import annotations

import ast
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.constraints import AnchorRef, ConstraintGraph, ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, RectangleItem
from open_garden_planner.ui.operations import constraints as ops
from open_garden_planner.ui.operations.context import OpContext

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _rect(ctx: OpContext, x: float, y: float, w: float = 200.0, h: float = 100.0,
          angle: float = 0.0) -> str:
    item = RectangleItem(0, 0, w, h)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    item._apply_rotation(angle)
    ctx.scene.addItem(item)
    return str(item.item_id)


def _polygon(ctx: OpContext, points: list[tuple[float, float]]) -> str:
    item = PolygonItem([QPointF(x, y) for x, y in points])
    ctx.scene.addItem(item)
    return str(item.item_id)


def _state(ctx: OpContext) -> tuple[Any, ...]:
    """The saved constraints (in order) and every item's geometry."""
    shapes = []
    for item in ctx.scene.items():
        if hasattr(item, "item_id") and hasattr(item, "rect") or isinstance(item, PolygonItem):
            shape = (tuple((p.x(), p.y()) for p in item.polygon())
                     if isinstance(item, PolygonItem) else
                     (item.rect().x(), item.rect().y(), item.rect().width(),
                      item.rect().height()))
            shapes.append((str(getattr(item, "item_id", "")), item.pos().x(), item.pos().y(),
                           item.rotation(), shape))
    return (ctx.scene.constraint_graph.to_list(), sorted(shapes))


# --------------------------------------------------------------------------- specs


@pytest.mark.parametrize(("name", "effect", "params"), [
    ("list_constraints", "read", ("item_id",)),
    ("list_anchors", "read", ("item_id",)),
    ("add_constraint", "plan_write", (
        "constraint_type", "a_item_id", "a_anchor_type", "a_anchor_index", "b_item_id",
        "b_anchor_type", "b_anchor_index", "c_item_id", "c_anchor_type", "c_anchor_index",
        "value", "replace_conflicting")),
    ("edit_constraint_value", "plan_write", ("constraint_id", "value")),
    ("remove_constraints", "plan_write", ("constraint_ids", "all")),
    ("lock_object_position", "plan_write", ("item_id",)),
    ("unlock_object_position", "plan_write", ("item_id",)),
])
def test_each_operation_is_registered(name: str, effect: str, params: tuple[str, ...]) -> None:
    spec = OPERATIONS[name]
    assert spec.domain == "constraints"
    assert spec.effect == effect
    assert spec.gate == ("open" if effect == "read" else "write_token")
    assert spec.undo == ("not_undoable" if effect == "read" else "one_step")
    assert spec.params == params


# --------------------------------------------------------------------------- the partition


def _types_built_in(path: Path) -> set[str]:
    """``ConstraintType.X`` names a module mentions (its tools or its emitter)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.attr for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id in {"ConstraintType", "_CT"} and node.attr.isupper()}


def test_every_constraint_type_is_creatable_or_excluded_with_a_reason() -> None:
    creatable, excluded = ops.CREATABLE_TYPES, set(ops.EXCLUDED_TYPES)
    assert creatable | excluded == set(ConstraintType)
    assert not creatable & excluded
    assert all(reason.strip() for reason in ops.EXCLUDED_TYPES.values())
    assert excluded == set()


def test_creatable_is_exactly_what_the_gui_tools_create() -> None:
    """The 13 tools create 16 types and TANGENT comes from snap-driven polyline drawing (#1171)."""
    from tests.constraint_tool_helpers import SCENARIOS

    by_tools = {kind for _cls, kind in SCENARIOS.values()}
    by_tools |= {ConstraintType.SYMMETRY_VERTICAL, ConstraintType.POINT_ON_EDGE,
                 ConstraintType.POINT_ON_CIRCLE, ConstraintType.TANGENT}
    assert by_tools == ops.CREATABLE_TYPES
    emitter = REPO / "src/open_garden_planner/core/auto_constraint.py"
    assert "TANGENT" in _types_built_in(emitter)
    tools = REPO / "src/open_garden_planner/core/tools/constraint_tool.py"
    assert "TANGENT" not in _types_built_in(tools)


# --------------------------------------------------------------------------- successes


def _pair(ctx: OpContext) -> tuple[str, str]:
    return _rect(ctx, 200.0, 250.0), _rect(ctx, 600.0, 250.0)


def _success_cases(ctx: OpContext, case: str) -> dict[str, Any]:
    a, b = _pair(ctx)
    c = _rect(ctx, 600.0, 700.0)
    if case == "DISTANCE":
        return {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b, "value": 250.0}
    if case == "HORIZONTAL":
        return {"constraint_type": "HORIZONTAL", "a_item_id": a, "b_item_id": c}
    if case == "VERTICAL":
        return {"constraint_type": "VERTICAL", "a_item_id": a, "b_item_id": c}
    if case == "HORIZONTAL_DISTANCE":
        return {"constraint_type": "HORIZONTAL_DISTANCE", "a_item_id": a, "b_item_id": b,
                "value": 300.0}
    if case == "VERTICAL_DISTANCE":
        return {"constraint_type": "VERTICAL_DISTANCE", "a_item_id": a, "b_item_id": c,
                "value": 300.0}
    if case == "COINCIDENT":
        return {"constraint_type": "COINCIDENT", "a_item_id": a, "a_anchor_type": "CORNER",
                "a_anchor_index": 1, "b_item_id": b, "b_anchor_type": "CORNER"}
    if case == "POINT_ON_EDGE":
        return {"constraint_type": "POINT_ON_EDGE", "a_item_id": a, "b_item_id": c,
                "b_anchor_type": "CORNER", "b_anchor_index": 1, "c_item_id": c,
                "c_anchor_type": "CORNER", "c_anchor_index": 0}
    if case == "POINT_ON_CIRCLE":
        circle = CircleItem(1200.0, 300.0, 100.0)
        ctx.scene.addItem(circle)
        return {"constraint_type": "POINT_ON_CIRCLE", "a_item_id": a,
                "b_item_id": str(circle.item_id)}
    if case == "ANGLE":
        return {"constraint_type": "ANGLE", "a_item_id": a, "b_item_id": b, "c_item_id": c,
                "value": 60.0}
    if case.startswith("SYMMETRY"):
        return {"constraint_type": case, "a_item_id": a, "b_item_id": c}
    if case == "EDGE_LENGTH":
        return {"constraint_type": "EDGE_LENGTH", "a_item_id": a, "a_anchor_type": "EDGE_TOP",
                "value": 260.0}
    if case == "EDGE_LENGTH_POLYGON":
        poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
        return {"constraint_type": "EDGE_LENGTH", "a_item_id": poly,
                "a_anchor_type": "EDGE_LEFT", "a_anchor_index": 0, "value": 250.0}
    if case == "EQUAL":
        wide = _rect(ctx, 900.0, 250.0, w=320.0)
        return {"constraint_type": "EQUAL", "a_item_id": a, "a_anchor_type": "EDGE_TOP",
                "b_item_id": wide, "b_anchor_type": "EDGE_TOP"}
    if case in ("PARALLEL", "PERPENDICULAR"):
        turned = _rect(ctx, 900.0, 250.0, angle=30.0)
        return {"constraint_type": case, "a_item_id": a, "a_anchor_type": "EDGE_TOP",
                "b_item_id": turned, "b_anchor_type": "EDGE_TOP"}
    if case == "PARALLEL_POLYGON":
        poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
        return {"constraint_type": "PARALLEL", "a_item_id": poly, "a_anchor_type": "EDGE_TOP",
                "a_anchor_index": 3, "b_item_id": poly, "b_anchor_type": "EDGE_TOP",
                "b_anchor_index": 1}
    if case == "PERPENDICULAR_POLYGON":
        poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
        return {"constraint_type": "PERPENDICULAR", "a_item_id": poly,
                "a_anchor_type": "EDGE_TOP", "a_anchor_index": 0, "b_item_id": poly,
                "b_anchor_type": "EDGE_TOP", "b_anchor_index": 1}
    assert case == "FIXED"
    return {"constraint_type": "FIXED", "a_item_id": a}


SUCCESS_CASES = [
    "DISTANCE", "HORIZONTAL", "VERTICAL", "HORIZONTAL_DISTANCE", "VERTICAL_DISTANCE",
    "COINCIDENT", "POINT_ON_EDGE", "POINT_ON_CIRCLE", "ANGLE", "SYMMETRY_HORIZONTAL",
    "SYMMETRY_VERTICAL", "EDGE_LENGTH", "EDGE_LENGTH_POLYGON", "EQUAL", "PARALLEL",
    "PERPENDICULAR", "PARALLEL_POLYGON", "PERPENDICULAR_POLYGON", "FIXED",
]


@pytest.mark.parametrize("case", SUCCESS_CASES)
def test_add_constraint_is_one_undo_step_that_undo_reverses_exactly(
    ctx: OpContext, case: str
) -> None:
    args = _success_cases(ctx, case)
    manager = ctx.command_manager
    depth = manager.undo_depth
    before = _state(ctx)

    result = ops.add_constraint(ctx, **args)

    assert manager.undo_depth == depth + 1
    after = _state(ctx)
    assert after != before
    expected = {"PERPENDICULAR_POLYGON": "ANGLE", "PARALLEL_POLYGON": "PARALLEL",
                "EDGE_LENGTH_POLYGON": "EDGE_LENGTH"}.get(case, case)
    assert result["constraint_type"] == expected
    assert result["undo_description"] == "Add constraint"
    manager.undo()
    assert _state(ctx) == before
    manager.redo()
    assert _state(ctx) == after


def test_a_polygon_edge_is_bound_by_its_index_and_reported(ctx: OpContext) -> None:
    """TD-007: a polygon edge's kind follows its direction; the index names it."""
    poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
    result = ops.add_constraint(ctx, constraint_type="EDGE_LENGTH", a_item_id=poly,
                                a_anchor_type="EDGE_RIGHT", a_anchor_index=1, value=200.0)
    # The edge 1 runs corner 1 -> corner 2: the constraint binds the two corners.
    assert (result["anchor_a"]["anchor_type"], result["anchor_a"]["anchor_index"]) == (
        "CORNER", 1)
    assert (result["anchor_b"]["anchor_type"], result["anchor_b"]["anchor_index"]) == (
        "CORNER", 2)


def test_override_removes_the_conflicting_constraints_in_the_same_step(
    ctx: OpContext,
) -> None:
    a, b = _pair(ctx)
    c = _rect(ctx, 900.0, 700.0)
    held = ops.add_constraint(ctx, constraint_type="HORIZONTAL_DISTANCE", a_item_id=a,
                              b_item_id=b, value=400.0)["constraint_id"]
    ops.lock_object_position(ctx, item_id=b)
    manager = ctx.command_manager
    depth = manager.undo_depth
    before = _state(ctx)
    args = {"constraint_type": "SYMMETRY_HORIZONTAL", "a_item_id": a, "b_item_id": c}

    with pytest.raises(ops.ConstraintConflict) as refused:
        ops.add_constraint(ctx, **args)
    assert [str(cid) for cid in refused.value.conflict_ids] == [held]
    assert held in str(refused.value)
    assert _state(ctx) == before and manager.undo_depth == depth

    result = ops.add_constraint(ctx, **args, replace_conflicting=True)
    assert result["removed_constraint_ids"] == [held]
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert _state(ctx) == before, "one undo brings the replaced constraint back, in place"


def _scenario(ctx: OpContext, name: str) -> tuple[list[str], dict[str, Any]]:
    """The four dogfood repros (package-2 review A): what is held, and the new call."""
    a = _rect(ctx, 500.0, 500.0)
    b = _rect(ctx, 900.0, 500.0)
    add = ops.add_constraint
    if name == "distance_vs_distance":
        held = [add(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                    value=300.0)["constraint_id"]]
        return held, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
                      "value": 250.0}
    if name == "horizontal_vs_vertical_distance":
        held = [add(ctx, constraint_type="HORIZONTAL", a_item_id=a,
                    b_item_id=b)["constraint_id"]]
        return held, {"constraint_type": "VERTICAL_DISTANCE", "a_item_id": a,
                      "b_item_id": b, "value": 100.0}
    if name == "fixed_vs_distance":
        held = [ops.lock_object_position(ctx, item_id=a)["constraint_id"],
                ops.lock_object_position(ctx, item_id=b)["constraint_id"]]
        return held, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
                      "value": 250.0}
    held = [add(ctx, constraint_type="HORIZONTAL_DISTANCE", a_item_id=a, b_item_id=b,
                value=400.0)["constraint_id"]]
    return held, {"constraint_type": "HORIZONTAL_DISTANCE", "a_item_id": a, "b_item_id": b,
                  "value": 200.0}


SCENARIOS = ["distance_vs_distance", "horizontal_vs_vertical_distance", "fixed_vs_distance",
             "hdist_vs_hdist"]


@pytest.mark.parametrize("name", SCENARIOS)
def test_a_conflict_names_the_constraints_in_the_way(ctx: OpContext, name: str) -> None:
    """Refused as a conflict that NAMES the held constraints (the description promises
    it); before, the feasibility pre-check refused with a sentence naming none."""
    held, args = _scenario(ctx, name)
    depth, before = ctx.command_manager.undo_depth, _state(ctx)
    with pytest.raises(ops.ConstraintConflict) as refused:
        ops.add_constraint(ctx, **args)
    named = {str(cid) for cid in refused.value.conflict_ids}
    assert named and named <= set(held), (named, held)
    assert all(cid in str(refused.value) for cid in named)
    assert _state(ctx) == before and ctx.command_manager.undo_depth == depth


@pytest.mark.parametrize("name", SCENARIOS)
def test_replace_conflicting_replaces_them_in_one_step(ctx: OpContext, name: str) -> None:
    held, args = _scenario(ctx, name)
    depth, before = ctx.command_manager.undo_depth, _state(ctx)
    result = ops.add_constraint(ctx, **args, replace_conflicting=True)
    assert result["removed_constraint_ids"] and set(result["removed_constraint_ids"]) <= set(held)
    graph = ctx.scene.constraint_graph
    assert all(uuid.UUID(cid) not in graph.constraints for cid in result["removed_constraint_ids"])
    assert uuid.UUID(result["constraint_id"]) in graph.constraints
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert _state(ctx) == before, "one undo restores the replaced constraints"


def test_a_failed_conflict_scan_refuses_both_agent_and_gui(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A conflict scan that raises fails closed for both agent and GUI (#1127)."""
    a = _rect(ctx, 500.0, 500.0)
    b = _rect(ctx, 900.0, 500.0)
    c = _rect(ctx, 500.0, 900.0)
    ops.add_constraint(ctx, constraint_type="HORIZONTAL", a_item_id=a, b_item_id=b)

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("solver blew up")

    monkeypatch.setattr(ConstraintGraph, "find_conflicting_constraints", boom)
    depth, before = ctx.command_manager.undo_depth, _state(ctx)
    args = {"constraint_type": "VERTICAL", "a_item_id": a, "b_item_id": c}
    with pytest.raises(OperationRefused) as refused:
        ops.add_constraint(ctx, **args)
    assert refused.value.code == "conflict_scan_failed"
    assert _state(ctx) == before and ctx.command_manager.undo_depth == depth
    for call in (lambda: ops.add_constraint(ctx, constraint_type="FIXED", a_item_id=a),
                 lambda: ops.lock_object_position(ctx, item_id=a)):
        with pytest.raises(OperationRefused) as refused:
            call()
        assert refused.value.code == "conflict_scan_failed"
        assert _state(ctx) == before and ctx.command_manager.undo_depth == depth

    from open_garden_planner.ui.operations.constraints import AnchorPoint, resolve_anchor

    anchor_a = resolve_anchor(ctx, a, "CENTER", 0, "a")
    anchor_c = resolve_anchor(ctx, c, "CENTER", 0, "b")
    assert isinstance(anchor_a, AnchorPoint)
    with pytest.raises(OperationRefused) as refused:
        ops.apply_constraint(ctx, constraint_type=ConstraintType.VERTICAL, a=anchor_a, b=anchor_c)
    assert refused.value.code == "conflict_scan_failed"
    assert _state(ctx) == before and ctx.command_manager.undo_depth == depth
    item_a = ctx.scene.find_item_by_id(uuid.UUID(a))
    with pytest.raises(OperationRefused) as refused:
        ops.lock_item(ctx, item=item_a)
    assert refused.value.code == "conflict_scan_failed"
    assert _state(ctx) == before and ctx.command_manager.undo_depth == depth


# --------------------------------------------------------------------------- refusals


def _refusal_cases(ctx: OpContext, case: str) -> tuple[Any, dict[str, Any], str]:
    a, b = _pair(ctx)
    add = ops.add_constraint
    if case == "unknown_type":
        return add, {"constraint_type": "BOGUS", "a_item_id": a}, "unknown_constraint_type"
    if case == "tangent":
        return add, {"constraint_type": "TANGENT", "a_item_id": a, "b_item_id": b}, \
            "wrong_anchors"
    if case == "missing_b":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "value": 10.0}, \
            "wrong_anchors"
    if case == "extra_c":
        return add, {"constraint_type": "HORIZONTAL", "a_item_id": a, "b_item_id": b,
                     "c_item_id": b}, "wrong_anchors"
    if case == "no_value":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b}, \
            "invalid_value"
    if case == "value_too_small":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
                     "value": 0.5}, "invalid_value"
    if case == "angle_range":
        c = _rect(ctx, 600.0, 700.0)
        return add, {"constraint_type": "ANGLE", "a_item_id": a, "b_item_id": b,
                     "c_item_id": c, "value": 180.0}, "invalid_value"
    if case == "unexpected_value":
        return add, {"constraint_type": "VERTICAL", "a_item_id": a, "b_item_id": b,
                     "value": 3.0}, "unexpected_value"
    if case == "same_anchor":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": a,
                     "value": 10.0}, "same_anchor"
    if case == "bad_id":
        return add, {"constraint_type": "FIXED", "a_item_id": "nope"}, "invalid_id"
    if case == "unknown_item":
        return add, {"constraint_type": "FIXED",
                     "a_item_id": "00000000-0000-0000-0000-000000000000"}, "unknown_item"
    if case == "unknown_anchor":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "a_anchor_type": "CORNER",
                     "a_anchor_index": 9, "b_item_id": b, "value": 10.0}, "unknown_anchor"
    if case == "unknown_anchor_type":
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "a_anchor_type": "MIDDLE",
                     "b_item_id": b, "value": 10.0}, "unknown_anchor_type"
    if case == "not_an_edge":
        return add, {"constraint_type": "EDGE_LENGTH", "a_item_id": a, "value": 100.0}, \
            "not_an_edge"
    if case == "point_on_edge_not_an_edge":
        return add, {"constraint_type": "POINT_ON_EDGE", "a_item_id": a, "b_item_id": b,
                     "b_anchor_type": "CORNER", "b_anchor_index": 0, "c_item_id": b,
                     "c_anchor_type": "CORNER", "c_anchor_index": 3}, "not_an_edge"
    if case == "not_a_circle":
        return add, {"constraint_type": "POINT_ON_CIRCLE", "a_item_id": a, "b_item_id": b}, \
            "not_a_circle"
    if case == "equal_same_edge":
        return add, {"constraint_type": "EQUAL", "a_item_id": a, "a_anchor_type": "EDGE_TOP",
                     "b_item_id": a, "b_anchor_type": "EDGE_TOP"}, "same_edge"
    if case == "parallel_adjacent":
        poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
        return add, {"constraint_type": "PARALLEL", "a_item_id": poly,
                     "a_anchor_type": "EDGE_TOP", "a_anchor_index": 0, "b_item_id": poly,
                     "b_anchor_type": "EDGE_TOP", "b_anchor_index": 1}, "adjacent_edges"
    if case == "already_parallel":
        poly = _polygon(ctx, [(100, 1000), (400, 1000), (350, 1250), (100, 1250)])
        return add, {"constraint_type": "PARALLEL", "a_item_id": poly,
                     "a_anchor_type": "EDGE_TOP", "a_anchor_index": 0, "b_item_id": poly,
                     "b_anchor_type": "EDGE_TOP", "b_anchor_index": 2}, "already_parallel"
    if case == "intraobject_rectangle":
        return add, {"constraint_type": "PARALLEL", "a_item_id": a, "a_anchor_type": "EDGE_TOP",
                     "b_item_id": a, "b_anchor_type": "EDGE_LEFT"}, "intraobject_unsupported"
    if case == "already_locked":
        ops.lock_object_position(ctx, item_id=a)
        return add, {"constraint_type": "FIXED", "a_item_id": a}, "already_locked"
    if case == "not_feasible":
        ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                           value=400.0)
        ops.lock_object_position(ctx, item_id=a)
        ops.lock_object_position(ctx, item_id=b)
        # Infeasible, but removing constraints in the way fits it: a NAMED conflict
        # (package-2 review A; it was the anonymous "not_feasible").
        return add, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
                     "value": 250.0}, "conflict"
    if case == "edge_length_locked_rectangle":
        # The only refusal that resizes on trial first: the probe must restore it.
        ops.lock_object_position(ctx, item_id=a)
        return add, {"constraint_type": "EDGE_LENGTH", "a_item_id": a,
                     "a_anchor_type": "EDGE_TOP", "value": 320.0}, "not_feasible"
    if case == "edit_unknown":
        return ops.edit_constraint_value, {
            "constraint_id": "00000000-0000-0000-0000-000000000000", "value": 10.0}, \
            "unknown_constraint"
    if case == "edit_unchanged":
        cid = add(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                  value=400.0)["constraint_id"]
        return ops.edit_constraint_value, {"constraint_id": cid, "value": 400.005}, "unchanged"
    if case == "edit_not_editable":
        cid = add(ctx, constraint_type="HORIZONTAL", a_item_id=a, b_item_id=b)["constraint_id"]
        return ops.edit_constraint_value, {"constraint_id": cid, "value": 10.0}, "not_editable"
    if case == "edit_rigid":
        cid = add(ctx, constraint_type="EDGE_LENGTH", a_item_id=a, a_anchor_type="EDGE_TOP",
                  value=250.0)["constraint_id"]
        return ops.edit_constraint_value, {"constraint_id": cid, "value": 300.0}, \
            "rigid_edge_length"
    if case == "edit_range":
        cid = add(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                  value=400.0)["constraint_id"]
        return ops.edit_constraint_value, {"constraint_id": cid, "value": 100000.0}, \
            "invalid_value"
    if case == "remove_nothing":
        return ops.remove_constraints, {"constraint_ids": []}, "nothing_selected"
    if case == "remove_both":
        return ops.remove_constraints, {"constraint_ids": ["x"], "all": True}, "ambiguous"
    if case == "remove_all_empty":
        return ops.remove_constraints, {"all": True}, "no_constraints"
    if case == "remove_twice":
        cid = add(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                  value=400.0)["constraint_id"]
        return ops.remove_constraints, {"constraint_ids": [cid, cid]}, "repeated_id"
    if case == "unlock_not_locked":
        return ops.unlock_object_position, {"item_id": a}, "not_locked"
    if case == "lock_locked_layer":
        layer = ctx.scene.active_layer
        ctx.scene.find_item_by_id(uuid.UUID(a)).layer_id = layer.id
        layer.locked = True
        return ops.lock_object_position, {"item_id": a}, "layer_locked"
    if case in ("lock_group_member", "fixed_group_member"):
        # The package-2 review: a lone group member cannot be selected in the GUI, so
        # neither path locks one (resolve_item refuses it for every other write).
        from open_garden_planner.core.commands import GroupCommand

        members = [ctx.scene.find_item_by_id(uuid.UUID(i)) for i in (a, b)]
        ctx.command_manager.execute(GroupCommand(ctx.scene, members))
        if case == "lock_group_member":
            return ops.lock_object_position, {"item_id": a}, "group_member"
        return add, {"constraint_type": "FIXED", "a_item_id": a}, "group_member"
    if case in ("lock_hidden_layer", "fixed_locked_layer"):
        # One gate for both: a locked layer is "layer_locked", a hidden one
        # "not_selectable", whichever way the lock is asked for.
        layer = ctx.scene.active_layer
        ctx.scene.find_item_by_id(uuid.UUID(a)).layer_id = layer.id
        if case == "lock_hidden_layer":
            ctx.scene.find_item_by_id(uuid.UUID(a)).setFlag(
                RectangleItem.GraphicsItemFlag.ItemIsSelectable, False)
            return ops.lock_object_position, {"item_id": a}, "not_selectable"
        layer.locked = True
        return add, {"constraint_type": "FIXED", "a_item_id": a}, "layer_locked"
    assert case == "add_on_locked_layer"
    ctx.scene.find_item_by_id(uuid.UUID(a)).setFlag(
        RectangleItem.GraphicsItemFlag.ItemIsSelectable, False)
    return add, {"constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
                 "value": 250.0}, "not_selectable"


REFUSAL_CASES = [
    "unknown_type", "tangent", "missing_b", "extra_c", "no_value", "value_too_small",
    "angle_range", "unexpected_value", "same_anchor", "bad_id", "unknown_item",
    "unknown_anchor", "unknown_anchor_type", "not_an_edge", "point_on_edge_not_an_edge",
    "not_a_circle", "equal_same_edge", "parallel_adjacent", "already_parallel",
    "intraobject_rectangle", "already_locked", "not_feasible",
    "edge_length_locked_rectangle", "edit_unknown",
    "edit_unchanged", "edit_not_editable", "edit_rigid", "edit_range", "remove_nothing",
    "remove_both", "remove_all_empty", "remove_twice", "unlock_not_locked",
    "lock_locked_layer", "add_on_locked_layer", "lock_group_member", "fixed_group_member",
    "lock_hidden_layer", "fixed_locked_layer",
]


@pytest.mark.parametrize("case", REFUSAL_CASES)
def test_a_refusal_changes_nothing(ctx: OpContext, case: str) -> None:
    body, args, code = _refusal_cases(ctx, case)
    manager = ctx.command_manager
    depth = manager.undo_depth
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        body(ctx, **args)
    assert refused.value.code == code, refused.value
    assert _state(ctx) == before
    assert manager.undo_depth == depth


# --------------------------------------------------------------------------- the rest


def test_edit_cannot_move_a_newly_locked_object(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    a, b = _pair(ctx)
    held = ops.add_constraint(ctx, constraint_type="HORIZONTAL_DISTANCE", a_item_id=a,
                              b_item_id=b, value=400)
    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    ctx.scene.find_item_by_id(uuid.UUID(a)).layer_id = layer.id
    ctx.scene.update_layer_lock(layer.id, True)
    before = _state(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused, match="locked layer"):
        ops.edit_constraint_value(ctx, constraint_id=held["constraint_id"], value=250)
    assert (_state(ctx), ctx.command_manager.undo_depth) == before


def test_remove_constraints_is_one_step_and_restores_the_saved_order(ctx: OpContext) -> None:
    a, b = _pair(ctx)
    c = _rect(ctx, 600.0, 700.0)
    ids = [
        ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                           value=400.0)["constraint_id"],
        ops.add_constraint(ctx, constraint_type="VERTICAL", a_item_id=b,
                           b_item_id=c)["constraint_id"],
        ops.add_constraint(ctx, constraint_type="FIXED", a_item_id=c)["constraint_id"],
    ]
    manager = ctx.command_manager
    before = _state(ctx)
    depth = manager.undo_depth
    result = ops.remove_constraints(ctx, constraint_ids=[ids[2], ids[0]])
    assert result["removed_constraint_ids"] == [ids[0], ids[2]]  # the saved order
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert _state(ctx) == before, "the constraints are back in their saved order"

    ops.remove_constraints(ctx, all=True)
    assert not ctx.scene.constraint_graph.constraints
    manager.undo()
    assert _state(ctx) == before


def test_a_removed_constraint_returns_to_its_place(ctx: OpContext) -> None:
    from open_garden_planner.core.commands import RemoveConstraintCommand

    graph = ConstraintGraph()
    refs = [AnchorRef(uuid.uuid4(), AnchorType.CENTER) for _ in range(4)]
    made = [graph.add_constraint(refs[i], refs[i + 1], 10.0 * i) for i in range(3)]
    command = RemoveConstraintCommand(graph, made[1])
    command.execute()
    command.undo()
    assert list(graph.constraints) == [c.constraint_id for c in made]


def test_edit_constraint_value_moves_and_undoes(ctx: OpContext) -> None:
    a, b = _pair(ctx)
    cid = ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b,
                             value=400.0)["constraint_id"]
    before = _state(ctx)
    depth = ctx.command_manager.undo_depth
    result = ops.edit_constraint_value(ctx, constraint_id=cid, value=550.0)
    assert result["moved_item_ids"] == [a]
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert _state(ctx) == before


def test_lock_and_unlock_round_trip(ctx: OpContext) -> None:
    a, _b = _pair(ctx)
    before = _state(ctx)
    locked = ops.lock_object_position(ctx, item_id=a)
    (constraint,) = ctx.scene.constraint_graph.constraints.values()
    item = ctx.scene.find_item_by_id(constraint.anchor_a.item_id)
    # FIXED stores the item's pos(), not its centre.
    assert (constraint.target_x, constraint.target_y) == (item.pos().x(), item.pos().y())
    assert locked["constraint_id"] == str(constraint.constraint_id)
    assert item.is_position_locked()
    unlocked = ops.unlock_object_position(ctx, item_id=a)
    assert unlocked["constraint_id"] == locked["constraint_id"]
    assert not item.is_position_locked()
    ctx.command_manager.undo()
    ctx.command_manager.undo()
    assert _state(ctx) == before


def test_list_anchors_names_a_rectangles_compass_sides(ctx: OpContext) -> None:
    """The rectangle anchor table's 'top' is the SOUTH side on the plan (y north)."""
    a = _rect(ctx, 200.0, 250.0)
    anchors = {(x["anchor_type"], x["anchor_index"]): x
               for x in ops.list_anchors(ctx, item_id=a)["anchors"]}
    assert anchors[("EDGE_TOP", 0)]["compass"] == "south"
    assert anchors[("EDGE_BOTTOM", 0)]["compass"] == "north"
    assert anchors[("EDGE_LEFT", 0)]["compass"] == "west"
    assert anchors[("EDGE_RIGHT", 0)]["compass"] == "east"
    assert [anchors[("CORNER", i)]["compass"] for i in range(4)] == [
        "south-west", "south-east", "north-west", "north-east"]
    assert anchors[("EDGE_TOP", 0)]["y"] < anchors[("CENTER", 0)]["y"]


@pytest.mark.parametrize("angle", [0.0, 90.0, 180.0])
def test_compass_words_follow_a_rotation(ctx: OpContext, angle: float) -> None:
    a = _rect(ctx, 200.0, 250.0, angle=angle)
    anchors = {(x["anchor_type"], x["anchor_index"]): x
               for x in ops.list_anchors(ctx, item_id=a)["anchors"]}
    expected = {0.0: "south", 90.0: "east", 180.0: "north"}[angle]
    assert anchors[("EDGE_TOP", 0)]["compass"] == expected


def test_list_constraints_reports_the_panels_satisfied_flag(ctx: OpContext) -> None:
    from open_garden_planner.ui.panels.constraints_panel import ConstraintsPanel

    a, b = _pair(ctx)
    c = _rect(ctx, 600.0, 700.0)
    ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=a, b_item_id=b, value=250.0)
    ops.add_constraint(ctx, constraint_type="SYMMETRY_VERTICAL", a_item_id=a, b_item_id=c)
    panel = ConstraintsPanel()
    panel.set_scene(ctx.scene)
    listed = ops.list_constraints(ctx)["constraints"]
    graph = ctx.scene.constraint_graph
    for row in listed:
        constraint = graph.constraints[uuid.UUID(row["constraint_id"])]
        assert row["satisfied"] is panel._is_satisfied(constraint)
    assert listed[0]["satisfied"] is True
    # #1126: SYMMETRY_VERTICAL now has its own satisfaction branch matching dimension_lines.py.
    assert listed[1]["constraint_type"] == "SYMMETRY_VERTICAL"
    assert listed[1]["satisfied"] is True
    only_c = ops.list_constraints(ctx, item_id=c)["constraints"]
    assert [x["constraint_type"] for x in only_c] == ["SYMMETRY_VERTICAL"]


def test_symmetry_satisfaction_reports_true_when_symmetric_and_false_when_broken(
    ctx: OpContext,
) -> None:
    """#1126: both SYMMETRY_HORIZONTAL and SYMMETRY_VERTICAL reflect real geometry."""
    from open_garden_planner.ui.constraint_presentation import constraint_satisfied

    a = _rect(ctx, 200.0, 400.0)
    b = _rect(ctx, 600.0, 400.0)
    res_v = ops.add_constraint(ctx, constraint_type="SYMMETRY_VERTICAL", a_item_id=a, b_item_id=b)
    cid_v = uuid.UUID(res_v["constraint_id"])
    assert constraint_satisfied(ctx.scene, ctx.scene.constraint_graph.constraints[cid_v]) is True

    # Move item b off-symmetry (y shifted by 50 cm) -> must become unsatisfied.
    item_b = ctx.scene.find_item_by_id(uuid.UUID(b))
    item_b.moveBy(0.0, 50.0)
    assert constraint_satisfied(ctx.scene, ctx.scene.constraint_graph.constraints[cid_v]) is False

    c = _rect(ctx, 300.0, 200.0)
    d = _rect(ctx, 300.0, 600.0)
    res_h = ops.add_constraint(ctx, constraint_type="SYMMETRY_HORIZONTAL", a_item_id=c, b_item_id=d)
    cid_h = uuid.UUID(res_h["constraint_id"])
    assert constraint_satisfied(ctx.scene, ctx.scene.constraint_graph.constraints[cid_h]) is True
    item_d = ctx.scene.find_item_by_id(uuid.UUID(d))
    item_d.moveBy(50.0, 0.0)
    assert constraint_satisfied(ctx.scene, ctx.scene.constraint_graph.constraints[cid_h]) is False


def test_angle_with_three_locked_objects_and_with_horizontal_reports_conflict(
    ctx: OpContext,
) -> None:
    """#1127: ANGLE runs feasibility against locked objects and HORIZONTAL conflicts."""
    a = _rect(ctx, 200.0, 500.0)
    b = _rect(ctx, 500.0, 500.0)
    c = _rect(ctx, 800.0, 500.0)
    lock_a = ops.lock_object_position(ctx, item_id=a)["constraint_id"]
    lock_b = ops.lock_object_position(ctx, item_id=b)["constraint_id"]
    lock_c = ops.lock_object_position(ctx, item_id=c)["constraint_id"]
    before = _state(ctx)
    with pytest.raises(ops.ConstraintConflict) as conflict:
        ops.add_constraint(
            ctx, constraint_type="ANGLE", a_item_id=a, b_item_id=b, c_item_id=c, value=90.0
        )
    assert {str(cid) for cid in conflict.value.conflict_ids} <= {lock_a, lock_b, lock_c}
    assert conflict.value.conflict_ids
    assert _state(ctx) == before

    # Replace the three locks with HORIZONTAL(a, b) + HORIZONTAL(b, c): ANGLE(90) must conflict.
    ops.remove_constraints(ctx, constraint_ids=[lock_a, lock_b, lock_c])
    h1 = ops.add_constraint(ctx, constraint_type="HORIZONTAL", a_item_id=a, b_item_id=b)["constraint_id"]
    h2 = ops.add_constraint(ctx, constraint_type="HORIZONTAL", a_item_id=b, b_item_id=c)["constraint_id"]
    before_h = _state(ctx)
    with pytest.raises(ops.ConstraintConflict) as h_conflict:
        ops.add_constraint(
            ctx, constraint_type="ANGLE", a_item_id=a, b_item_id=b, c_item_id=c, value=90.0
        )
    assert {str(cid) for cid in h_conflict.value.conflict_ids} <= {h1, h2}
    assert h_conflict.value.conflict_ids
    assert _state(ctx) == before_h


def test_equal_allows_distinct_edges_of_same_rectangle(ctx: OpContext) -> None:
    """#1127: EQUAL compares full anchors, so EDGE_TOP and EDGE_LEFT of one rectangle are distinct."""
    a = _rect(ctx, 400.0, 400.0, w=160.0, h=80.0)
    res = ops.add_constraint(
        ctx, constraint_type="EQUAL",
        a_item_id=a, a_anchor_type="EDGE_TOP",
        b_item_id=a, b_anchor_type="EDGE_LEFT",
    )
    assert res["constraint_type"] == "EQUAL"
    item = ctx.scene.find_item_by_id(uuid.UUID(a))
    assert item.rect().width() == pytest.approx(item.rect().height(), abs=0.1)


def test_lock_context_menu_disabled_on_locked_layer(ctx: OpContext) -> None:
    """#1128: build_lock_context_menu uses CanvasScene.is_layer_locked and disables on locked layer."""
    from PyQt6.QtWidgets import QMenu

    a = _rect(ctx, 400.0, 400.0)
    item = ctx.scene.find_item_by_id(uuid.UUID(a))
    active_layer = ctx.scene.active_layer
    assert active_layer is not None
    item.layer_id = active_layer.id
    layer_id = item.layer_id
    assert ctx.scene.is_layer_locked(layer_id) is False
    assert ctx.scene.is_layer_locked(None) is False

    menu_unlocked = QMenu()
    act_unlocked = item.build_lock_context_menu(menu_unlocked)
    assert act_unlocked is not None and act_unlocked.isEnabled() is True

    ctx.scene.update_layer_lock(layer_id, True)
    assert ctx.scene.is_layer_locked(layer_id) is True

    menu_locked = QMenu()
    act_locked = item.build_lock_context_menu(menu_locked)
    assert act_locked is not None and act_locked.isEnabled() is False

    # Even programmatic dispatch refuses while the layer is locked.
    depth = ctx.command_manager.undo_depth
    assert item.dispatch_lock_action(act_locked, act_locked) is True
    assert item.is_position_locked() is False
    assert ctx.command_manager.undo_depth == depth


def test_angle_rejects_duplicate_anchors_and_solves_two_corners_with_movable_third(
    ctx: OpContext,
) -> None:
    """#1127 review: duplicate anchors are refused; A & B on one rigid rectangle with movable C solves."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    r1 = _rect(ctx, 400.0, 400.0, w=200.0, h=100.0)
    r2 = _rect(ctx, 800.0, 350.0, w=100.0, h=100.0)

    # Duplicate full anchor (a == b) must be refused by plan_constraint.
    with pytest.raises(OperationRefused) as refused:
        ops.add_constraint(
            ctx, constraint_type="ANGLE", a_item_id=r1, b_item_id=r1, c_item_id=r2, value=90.0
        )
    assert refused.value.code == "same_anchor"

    # Direct solver check: collapsed rigid angle (a == b) must NOT pass validate_constraint.
    uid1, uid2 = uuid.UUID(r1), uuid.UUID(r2)
    ref_a = AnchorRef(uid1, AnchorType.CENTER, 0)
    ref_c = AnchorRef(uid2, AnchorType.CENTER, 0)
    assert (
        ctx.view.is_constraint_feasible(ref_a, ref_a, 90.0, ConstraintType.ANGLE, anchor_c=ref_c)
        is False
    )

    # A & B are two distinct corners on r1 (top edge), C is on movable r2 initially extending AB:
    # must solve by moving r2, not be skipped by the rigid self-constraint shortcut.
    res = ops.add_constraint(
        ctx,
        constraint_type="ANGLE",
        a_item_id=r1, a_anchor_type="CORNER", a_anchor_index=0,
        b_item_id=r1, b_anchor_type="CORNER", b_anchor_index=1,
        c_item_id=r2, c_anchor_type="CENTER", c_anchor_index=0,
        value=90.0,
    )
    assert res["constraint_type"] == "ANGLE"
    assert r2 in res["moved_item_ids"]


def test_equal_size_gui_tool_accepts_top_and_left_edges_of_same_rectangle(ctx: OpContext) -> None:
    """#1127 review: EqualConstraintTool two-click workflow accepts EDGE_TOP + EDGE_LEFT on one rect."""
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    from open_garden_planner.core.tools.constraint_tool import EqualConstraintTool

    r = _rect(ctx, 500.0, 500.0, w=200.0, h=100.0)
    item = ctx.scene.find_item_by_id(uuid.UUID(r))
    tool = EqualConstraintTool(ctx.view)
    rect = item.sceneBoundingRect()
    top_mid = QPointF(rect.center().x(), rect.top())
    left_mid = QPointF(rect.left(), rect.center().y())

    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(0.0, 0.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    assert tool.mouse_press(ev, top_mid) is True
    assert tool.mouse_press(ev, left_mid) is True
    assert item.rect().width() == pytest.approx(item.rect().height(), abs=0.1)


def test_conflict_scan_failed_reports_status_message_in_gui(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1127 review: GUI refusal handler shows a status message on conflict_scan_failed."""
    messages: list[str] = []
    monkeypatch.setattr(ctx.view, "set_status_message", lambda msg: messages.append(msg))
    refused = OperationRefused("conflict_scan_failed", "scan failed")
    assert ctx.view._report_constraint_refusal(refused) is None
    assert messages and "conflicting constraints" in messages[0].lower()


# --------------------------------------------------------------------------- curves


def _arc(ctx: OpContext) -> str:
    from open_garden_planner.ui.operations.geometry import create_arc

    result = create_arc(ctx, start_x=500.0, start_y=500.0, through_x=700.0, through_y=700.0,
                        end_x=900.0, end_y=500.0)
    return str(result["item_id"])


def _bezier(ctx: OpContext) -> str:
    from open_garden_planner.ui.operations.geometry import create_bezier

    result = create_bezier(ctx, anchors=[[100.0, 100.0], [300.0, 200.0], [500.0, 100.0]])
    return str(result["item_id"])


def test_list_anchors_of_an_arc_is_its_centre_and_two_endpoints(ctx: OpContext) -> None:
    """The live re-dogfood: list_anchors said "No object" for an arc that exists."""
    arc = _arc(ctx)
    anchors = ops.list_anchors(ctx, item_id=arc)["anchors"]
    kinds = [(a["anchor_type"], a["anchor_index"]) for a in anchors]
    assert kinds == [("CENTER", 0), ("ENDPOINT", 0), ("ENDPOINT", 1)]
    ends = sorted((round(a["x"], 6), round(a["y"], 6)) for a in anchors
                  if a["anchor_type"] == "ENDPOINT")
    assert ends == [(500.0, 500.0), (900.0, 500.0)]
    centre = anchors[0]
    assert (round(centre["x"], 6), round(centre["y"], 6)) == (700.0, 500.0)


def test_list_anchors_of_a_bezier_is_empty_not_unknown(ctx: OpContext) -> None:
    assert ops.list_anchors(ctx, item_id=_bezier(ctx))["anchors"] == []


@pytest.mark.parametrize("curve", ["arc", "bezier"])
@pytest.mark.parametrize("role", ["a", "b"])
def test_a_curve_anchor_is_refused_with_the_reason(ctx: OpContext, curve: str,
                                                    role: str) -> None:
    """The app's constraint tools do not pick a curve's anchors (``find_nearest_anchor``
    skips arcs and Bezier curves) and the solver does not map curves, so an agent's
    constraint on one is refused with that reason, not "No object" and not a conflict:
    no step, no constraint, nothing moved."""
    target = _arc(ctx) if curve == "arc" else _bezier(ctx)
    rect = _rect(ctx, 1200.0, 800.0)
    curve_end = {"item_id": target, "anchor_type": "ENDPOINT", "anchor_index": 1}
    corner = {"item_id": rect, "anchor_type": "CORNER", "anchor_index": 0}
    first, second = (curve_end, corner) if role == "a" else (corner, curve_end)
    depth = ctx.command_manager.undo_depth
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        ops.add_constraint(
            ctx, constraint_type="COINCIDENT",
            a_item_id=first["item_id"], a_anchor_type=first["anchor_type"],
            a_anchor_index=first["anchor_index"],
            b_item_id=second["item_id"], b_anchor_type=second["anchor_type"],
            b_anchor_index=second["anchor_index"])
    assert refused.value.code == "unknown_anchor"
    text = str(refused.value)
    assert "is a curve" in text and "lock_object_position" in text
    assert "No object" not in text and "conflict" not in text
    assert ctx.command_manager.undo_depth == depth
    assert _state(ctx) == before and ctx.scene.constraint_graph.constraints == {}


@pytest.mark.parametrize("curve", ["arc", "bezier"])
def test_a_curve_can_still_be_locked(ctx: OpContext, curve: str) -> None:
    """FIXED is the one constraint the app offers on a curve (its "Lock position")."""
    target = _arc(ctx) if curve == "arc" else _bezier(ctx)
    depth = ctx.command_manager.undo_depth
    ops.lock_object_position(ctx, item_id=target)
    assert ctx.command_manager.undo_depth == depth + 1
    [record] = ops.list_constraints(ctx, item_id=target)["constraints"]
    assert record["constraint_type"] == "FIXED"


@pytest.mark.parametrize("curve", ["arc", "bezier"])
def test_a_locked_curve_reports_its_position_and_is_satisfied(ctx: OpContext, curve: str) -> None:
    """The live re-dogfood: a locked arc or Bezier curve listed ``satisfied: false``, while
    a locked rectangle listed true. The satisfied test resolved the lock's CENTER anchor
    through the dimension lines, which find only garden and construction items. The lock
    holds, and its target is the curve's pos(), as every lock's is: a curve drawn in place
    keeps its geometry in scene numbers around pos (0, 0), so (0, 0) is its pos()."""
    target = _arc(ctx) if curve == "arc" else _bezier(ctx)
    item = next(i for i in ctx.scene.items() if str(getattr(i, "item_id", "")) == target)
    # Drawn in place (the live repro).
    ops.lock_object_position(ctx, item_id=target)
    [record] = ops.list_constraints(ctx, item_id=target)["constraints"]
    assert (record["target_x"], record["target_y"]) == (item.pos().x(), item.pos().y())
    assert (record["target_x"], record["target_y"]) == (0.0, 0.0)
    assert record["satisfied"] is True
    # Moved, then locked again: the target follows pos().
    ops.unlock_object_position(ctx, item_id=target)
    item.setPos(150.0, 80.0)
    ops.lock_object_position(ctx, item_id=target)
    [record] = ops.list_constraints(ctx, item_id=target)["constraints"]
    assert (record["target_x"], record["target_y"]) == (150.0, 80.0)
    assert record["satisfied"] is True
    # A rectangle's lock reports its pos() too (here its corner at 1200, 800).
    rect = _rect(ctx, 1200.0, 800.0)
    ops.lock_object_position(ctx, item_id=rect)
    [rect_record] = ops.list_constraints(ctx, item_id=rect)["constraints"]
    assert (rect_record["target_x"], rect_record["target_y"]) == (1200.0, 800.0)
    assert all(r["satisfied"] for r in ops.list_constraints(ctx)["constraints"])


def test_edit_constraint_refuses_move_that_collapses_angle_ray(ctx: OpContext) -> None:
    """#1127 Round 2: editing a horizontal distance so it collapses a 90° ANGLE ray to 0
    must not converge or commit the collapsed move."""
    # Place 3 rectangles so center A=(100.02, 100.0), B=(100.0, 100.0) (0.02 cm ray),
    # C=(100.0, 200.0) -> exact 90° angle at B, and horizontal distance(A, B) = 0.02?
    # Use a 4th anchor D=(0.0, 100.0) locked with B=(100.0, 100.0) locked, A=(100.02, 100.0),
    # C=(100.0, 200.0) locked: H-dist(D, A) = 100.02 edited to 100.00 collapses BA to 0!
    d = _rect(ctx, 0.0, 100.0, w=20.0, h=20.0)
    b = _rect(ctx, 100.0, 100.0, w=20.0, h=20.0)
    a = _rect(ctx, 100.02, 100.0, w=20.0, h=20.0)
    c = _rect(ctx, 100.0, 200.0, w=20.0, h=20.0)
    ops.lock_object_position(ctx, item_id=d)
    ops.lock_object_position(ctx, item_id=b)
    ops.lock_object_position(ctx, item_id=c)
    ops.add_constraint(
        ctx, constraint_type="ANGLE",
        a_item_id=a, b_item_id=b, c_item_id=c, value=90.0,
    )
    hdist_id = ops.add_constraint(
        ctx, constraint_type="HORIZONTAL_DISTANCE",
        a_item_id=d, b_item_id=a, value=100.02,
    )["constraint_id"]
    before = _state(ctx)
    depth_before = ctx.command_manager.undo_depth

    # Edit H-dist from 100.02 to 100.00 -> solver must NOT report convergence on a
    # collapsed 0-length ANGLE ray, and edit_constraint_value must refuse cleanly,
    # leaving target distance, geometry, and undo depth all unchanged.
    with pytest.raises(OperationRefused) as exc:
        ops.edit_constraint_value(ctx, constraint_id=hdist_id, value=100.0)
    assert exc.value.code == "not_feasible"
    assert ctx.scene.constraint_graph.constraints[uuid.UUID(hdist_id)].target_distance == pytest.approx(100.02)
    assert _state(ctx) == before
    assert ctx.command_manager.undo_depth == depth_before


def test_canvas_edit_constraint_distance_warns_on_infeasible(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1127 Round 4: CanvasView._edit_constraint_distance surfaces QMessageBox.warning
    when edit_constraint_value refuses with not_feasible."""
    from PyQt6.QtWidgets import QMessageBox

    from open_garden_planner.core.tools.constraint_tool import DistanceInputDialog

    d = _rect(ctx, 0.0, 100.0, w=20.0, h=20.0)
    b = _rect(ctx, 100.0, 100.0, w=20.0, h=20.0)
    a = _rect(ctx, 100.02, 100.0, w=20.0, h=20.0)
    c = _rect(ctx, 100.0, 200.0, w=20.0, h=20.0)
    ops.lock_object_position(ctx, item_id=d)
    ops.lock_object_position(ctx, item_id=b)
    ops.lock_object_position(ctx, item_id=c)
    ops.add_constraint(
        ctx, constraint_type="ANGLE",
        a_item_id=a, b_item_id=b, c_item_id=c, value=90.0,
    )
    hdist_id = ops.add_constraint(
        ctx, constraint_type="HORIZONTAL_DISTANCE",
        a_item_id=d, b_item_id=a, value=100.02,
    )["constraint_id"]

    monkeypatch.setattr(DistanceInputDialog, "exec", lambda _self: 1)
    monkeypatch.setattr(DistanceInputDialog, "distance_cm", lambda _self: 100.0)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, title, text: warnings.append(f"{title}: {text}")
    )

    ctx.view._edit_constraint_distance(uuid.UUID(hdist_id))
    assert len(warnings) == 1
    assert ctx.scene.constraint_graph.constraints[uuid.UUID(hdist_id)].target_distance == pytest.approx(100.02)


def test_angle_tool_accepts_distinct_anchor_types_and_warns_on_infeasible(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1127 Round 2: AngleConstraintTool distinguishes (item_id, anchor_type, anchor_index)
    and surfaces a QMessageBox.warning when the shared planner returns not_feasible."""
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtWidgets import QDialog, QMessageBox

    from open_garden_planner.core.measure_snapper import AnchorPoint, AnchorType
    from open_garden_planner.core.tools.constraint_tool import (
        AngleConstraintTool,
        AngleInputDialog,
    )

    rect_id = _rect(ctx, 100.0, 100.0, w=200.0, h=100.0)
    rect = ctx.scene.find_item_by_id(uuid.UUID(rect_id))
    assert rect is not None

    # Center (index 0) and Corner 0 (index 0) share item_id and anchor_index but differ in type.
    anchor_center = AnchorPoint(QPointF(200.0, 150.0), AnchorType.CENTER, rect, 0)
    anchor_corner0 = AnchorPoint(QPointF(100.0, 100.0), AnchorType.CORNER, rect, 0)
    anchor_corner1 = AnchorPoint(QPointF(300.0, 100.0), AnchorType.CORNER, rect, 1)

    tool = AngleConstraintTool(ctx.view)
    picks = iter([anchor_center, anchor_corner0, anchor_corner1])
    monkeypatch.setattr(tool, "_find_nearest_anchor", lambda _pos: next(picks))
    monkeypatch.setattr(AngleInputDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(AngleInputDialog, "angle_degrees", lambda _self: 60.0)

    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, title, text: warnings.append(f"{title}: {text}")
    )

    class _FakeLeftClick:
        def button(self) -> Qt.MouseButton:
            return Qt.MouseButton.LeftButton

    # Three clicks: center -> corner 0 (must NOT be rejected as duplicate!) -> corner 1
    tool.mouse_press(_FakeLeftClick(), anchor_center.point)  # type: ignore[arg-type]
    assert tool._anchor_a is anchor_center
    tool.mouse_press(_FakeLeftClick(), anchor_corner0.point)  # type: ignore[arg-type]
    assert tool._anchor_b is anchor_corner0
    tool.mouse_press(_FakeLeftClick(), anchor_corner1.point)  # type: ignore[arg-type]
    # Rigid rectangle cannot satisfy 60° on its own anchors -> user-facing warning shown.
    assert len(warnings) == 1
    assert ctx.scene.constraint_graph.constraints == {}


@pytest.mark.parametrize("ctype", ["HORIZONTAL", "VERTICAL", "DISTANCE", "COINCIDENT", "FIXED"])
def test_constraints_on_group_members_are_refused_for_agent_and_gui(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch, ctype: str
) -> None:
    """#1145: neither the agent (add_constraint) nor GUI (apply_constraint) can constrain a group member."""
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.operations.selection import group_objects

    m1 = _rect(ctx, 100.0, 100.0)
    m2 = _rect(ctx, 300.0, 100.0)
    outside = _rect(ctx, 600.0, 200.0)
    group_objects(ctx, item_ids=[m1, m2])

    before = _state(ctx)
    depth = ctx.command_manager.undo_depth

    kwargs: dict[str, object] = {"constraint_type": ctype, "a_item_id": m1}
    if ctype != "FIXED":
        kwargs["b_item_id"] = outside
    if ctype == "DISTANCE":
        kwargs["value"] = 500.0

    with pytest.raises(OperationRefused) as exc:
        ops.add_constraint(ctx, **kwargs)  # type: ignore[arg-type]
    assert exc.value.code == "group_member"
    assert ctx.scene.constraint_graph.constraints == {}
    assert ctx.command_manager.undo_depth == depth
    assert _state(ctx) == before

    # GUI path (CanvasView.apply_constraint) refuses with the same rule and shows a status message.
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.measure_snapper import AnchorPoint

    messages: list[str] = []
    monkeypatch.setattr(ctx.view, "set_status_message", lambda msg: messages.append(msg))
    item_m1 = ctx.scene.find_item_by_id(uuid.UUID(m1))
    item_out = ctx.scene.find_item_by_id(uuid.UUID(outside))
    anchor_a = AnchorPoint(QPointF(150.0, 150.0), AnchorType.CENTER, item_m1, 0)
    anchor_b = (
        None
        if ctype == "FIXED"
        else AnchorPoint(QPointF(650.0, 250.0), AnchorType.CENTER, item_out, 0)
    )
    ct = ConstraintType[ctype]
    ctx.view.apply_constraint(
        ct,
        anchor_a,
        anchor_b,
        value=500.0 if ctype == "DISTANCE" else None,
    )
    assert ctx.scene.constraint_graph.constraints == {}
    assert ctx.command_manager.undo_depth == depth
    assert messages and "group member" in messages[0].lower()


def test_grouping_a_constrained_object_is_refused(ctx: OpContext) -> None:
    """#1145: a constrained object must not become a group member either.

    Constraint creation refuses group members; the inverse transition (grouping an
    already-constrained object) would create the same stranded state after the fact.
    """
    from open_garden_planner.ui.operations.selection import group_items

    a = _rect(ctx, 100.0, 100.0)
    b = _rect(ctx, 500.0, 100.0)
    c = _rect(ctx, 900.0, 100.0)
    ops.add_constraint(
        ctx,
        constraint_type="HORIZONTAL",
        a_item_id=a,
        a_anchor_type="CENTER",
        b_item_id=b,
        b_anchor_type="CENTER",
    )
    depth = ctx.command_manager.undo_depth
    a_item = ctx.scene.find_item_by_id(uuid.UUID(a))
    c_item = ctx.scene.find_item_by_id(uuid.UUID(c))
    with pytest.raises(OperationRefused) as refused:
        group_items(ctx, [a_item, c_item])
    assert "constraint" in str(refused.value).lower()
    assert "remove_constraints" in str(refused.value)
    assert ctx.command_manager.undo_depth == depth
    assert a_item.parentItem() is None and c_item.parentItem() is None


def test_find_conflicts_ignores_reference_point_carrier_outside_the_trial_component(
    ctx: OpContext,
) -> None:
    """#1330: an unrelated attached reference point must not pin its carrier.

    The scene-wide item_map let constraint_pins() see the reference point
    attached to ``carrier``, so the conflict scan pinned the carrier while the
    trial solve left it free, reporting a false conflict on the existing
    carrier-partner constraint.
    """
    from open_garden_planner.core import reference_points as ref
    from open_garden_planner.ui.canvas.items import ReferencePointItem

    carrier = RectangleItem(0, 0, 100, 100)
    carrier.setPos(0.0, 0.0)
    ctx.scene.addItem(carrier)
    partner = RectangleItem(0, 0, 100, 100)
    partner.setPos(100.0, 100.0)
    ctx.scene.addItem(partner)
    existing = ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(carrier.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=3,
        b_item_id=str(partner.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    assert existing["constraint_id"]
    reference = ReferencePointItem(
        40.0,
        40.0,
        3.0,
        metadata=ref.build_metadata(parent=carrier.item_id, size=6.0),
    )
    ctx.scene.addItem(reference)
    assert reference.binding_parent is carrier
    target = RectangleItem(0, 0, 100, 100)
    target.setPos(400.0, 400.0)
    ctx.scene.addItem(target)

    plan = ops.ConstraintPlan(
        ConstraintType.COINCIDENT,
        AnchorRef(partner.item_id, AnchorType.CORNER, 1),
        AnchorRef(target.item_id, AnchorType.CORNER, 0),
        0.0,
    )
    before = _state(ctx)
    assert ops.find_conflicts(ctx, plan) == []
    assert _state(ctx) == before


def test_find_conflicts_includes_the_anchor_c_component_in_scope(
    ctx: OpContext,
) -> None:
    """#1330: an ANGLE trial whose anchor_c has its own component still scans it."""
    a = _rect(ctx, 100.0, 100.0)
    b = _rect(ctx, 400.0, 100.0)
    c = _rect(ctx, 700.0, 100.0)
    d = _rect(ctx, 900.0, 100.0)
    for locked in (a, b, d):
        ops.lock_object_position(ctx, item_id=locked)
    distance = ops.add_constraint(
        ctx,
        constraint_type="DISTANCE",
        a_item_id=c,
        a_anchor_type="CENTER",
        b_item_id=d,
        b_anchor_type="CENTER",
        value=200.0,
    )

    plan = ops.ConstraintPlan(
        ConstraintType.ANGLE,
        AnchorRef(uuid.UUID(a), AnchorType.CENTER, 0),
        AnchorRef(uuid.UUID(b), AnchorType.CENTER, 0),
        90.0,
        anchor_c=AnchorRef(uuid.UUID(c), AnchorType.CENTER, 0),
    )
    before = _state(ctx)
    conflicts = ops.find_conflicts(ctx, plan)
    assert uuid.UUID(distance["constraint_id"]) in (conflicts or [])
    assert _state(ctx) == before


def _two_held_constraints(ctx: OpContext) -> tuple[list[str], ops.ConstraintPlan]:
    """Two compatible held constraints on one pair plus a plan for a new coincidence."""
    a, b = _pair(ctx)
    held = [
        ops.add_constraint(ctx, constraint_type="HORIZONTAL", a_item_id=a,
                           b_item_id=b)["constraint_id"],
        ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=a,
                           b_item_id=b, value=400.0)["constraint_id"],
    ]
    plan = ops.ConstraintPlan(
        ConstraintType.COINCIDENT,
        AnchorRef(uuid.UUID(a), AnchorType.CORNER, 0),
        AnchorRef(uuid.UUID(b), AnchorType.CORNER, 1),
        0.0,
    )
    return held, plan


def test_minimal_conflict_core_collapses_two_alternatives_to_one(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1334: when removing either held constraint alone makes the trial feasible,
    the core names exactly one deterministic id — never both (Override must not
    delete a constraint that was not necessary)."""
    held, plan = _two_held_constraints(ctx)

    def feasible(_ctx: Any, _plan: Any, remove_ids: Any) -> bool:
        removed = {str(r) for r in remove_ids}
        return bool(removed & set(held))

    monkeypatch.setattr(ops, "_feasible_without", feasible)
    core = ops._minimal_conflict_core(ctx, plan)
    assert len(core) == 1, f"non-minimal core: {core}"
    assert str(core[0]) in held
    assert feasible(ctx, plan, core), "callers accept the core only when its removal is feasible"


def test_minimal_conflict_core_keeps_both_when_both_are_needed(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1334: when only removing both held constraints makes the trial feasible,
    the core is both of them and its removal is feasible for the callers."""
    held, plan = _two_held_constraints(ctx)

    def feasible(_ctx: Any, _plan: Any, remove_ids: Any) -> bool:
        return set(held) <= {str(r) for r in remove_ids}

    monkeypatch.setattr(ops, "_feasible_without", feasible)
    core = ops._minimal_conflict_core(ctx, plan)
    assert {str(cid) for cid in core} == set(held)
    assert feasible(ctx, plan, core)
