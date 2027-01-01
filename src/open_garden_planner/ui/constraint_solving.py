"""Public constraint-solving helpers shared by ``CanvasView`` and ``ui/operations/`` (#1132).

Replaces direct calls from ``ui/operations/constraints.py`` into private
``CanvasView._*`` methods and ``core/tools/constraint_tool._*`` helpers with
one documented, public interface.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PyQt6.QtCore import QPointF
    from PyQt6.QtWidgets import QGraphicsItem

    from open_garden_planner.core.commands import AddConstraintCommand
    from open_garden_planner.core.measure_snapper import AnchorPoint, AnchorType
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

__all__ = [
    "build_equal_resize_fn",
    "compute_constraint_solve_moves",
    "compute_edge_length_constraint_moves",
    "compute_edge_scene_angle",
    "compute_equal_dimension",
    "constraint_reference_pins",
    "edge_anchor_to_endpoints",
    "find_any_item",
    "gather_deformable_info",
    "plan_edge_rotation",
]


def find_any_item(scene: CanvasScene | None, item_id: object) -> QGraphicsItem | None:
    """Find any scene item (garden OR construction) by UUID.

    ``CanvasScene.find_item_by_id`` only returns ``GardenItemMixin`` items;
    construction geometry requires scanning all scene items.
    """
    if scene is None:
        return None
    for item in scene.items():
        if getattr(item, "item_id", None) == item_id:
            return item
    return None


def constraint_reference_pins(
    scene: CanvasScene, anchor_a: object, anchor_b: object
) -> set[Any]:
    """Item IDs a new constraint must treat as immovable (CAD convention).

    "A is constrained to B" means A moves and B stays — unless A is always
    pinned (construction geometry, or a FIXED constraint: the solver's
    pre-pass pins it, so B must remain free), both anchors share an item, or
    B is a vertex-deformable item with intra-object constraints. A polygon's
    own ANGLE/EDGE_LENGTH constraints are solved by deforming its vertices;
    pinning B would stop that deformation and reject a satisfiable relation
    merely because B was picked second (#1334). A same-item constraint may
    only leave the item free when the item is vertex-deformable
    (polygon/polyline); rigid items still pin B.
    """
    from open_garden_planner.core.constraints import ConstraintType
    from open_garden_planner.core.measure_snapper import is_vertex_deformable
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    graph = scene.constraint_graph
    anchor_a_id = anchor_a.item_id  # type: ignore[attr-defined]
    anchor_b_id = anchor_b.item_id  # type: ignore[attr-defined]
    a_item = find_any_item(scene, anchor_a_id)

    if isinstance(a_item, (ConstructionLineItem, ConstructionCircleItem)):
        return set()
    a_is_fixed = any(
        c.constraint_type == ConstraintType.FIXED
        and c.anchor_a.item_id == anchor_a_id
        for c in graph.constraints.values()
    )
    if a_is_fixed:
        return set()
    if anchor_a_id == anchor_b_id:
        if a_item is None or not is_vertex_deformable(a_item):
            return {anchor_a_id}
        return set()
    b_item = find_any_item(scene, anchor_b_id)
    if b_item is not None and is_vertex_deformable(b_item):
        for constraint in graph.constraints.values():
            ids = {constraint.anchor_a.item_id, constraint.anchor_b.item_id}
            if constraint.anchor_c is not None:
                ids.add(constraint.anchor_c.item_id)
            if ids == {anchor_b_id}:
                return set()
    return {anchor_b_id}


def gather_deformable_info(
    item_map: dict[Any, Any],
) -> tuple[set[Any], dict[Any, list[tuple[float, float]]]]:
    """Collect vertex-deformable item IDs and their scene-space vertices."""
    from open_garden_planner.ui.canvas.drag_constraints import DragConstraints

    return DragConstraints.gather_deformable_info(item_map)


def compute_constraint_solve_moves(
    view: CanvasView,
    extra_pinned: set[Any] | None = None,
    scope_ids: set[Any] | None = None,
    *,
    require_converged: bool = False,
) -> tuple[
    list[tuple[QGraphicsItem, QPointF, QPointF]],
    list[tuple[QGraphicsItem, int, QPointF, QPointF]],
    list[tuple[QGraphicsItem, float, float, Any]],
]:
    """Solve the constraint graph and return ``(item_moves, vertex_moves, rotations)``."""
    return view.drag_constraints.compute_constraint_solve_moves(
        extra_pinned, scope_ids=scope_ids, require_converged=require_converged
    )


def compute_edge_length_constraint_moves(
    view: CanvasView, command: AddConstraintCommand
) -> tuple[
    list[tuple[QGraphicsItem, QPointF, QPointF]],
    list[tuple[QGraphicsItem, int, QPointF, QPointF]],
    list[tuple[QGraphicsItem, float, float, Any]],
]:
    """Compute item, vertex and rotation changes for a newly added ``EDGE_LENGTH`` constraint."""
    return view.drag_constraints.compute_edge_length_constraint_moves(command)


def edge_anchor_to_endpoints(
    anchor: AnchorPoint,
) -> tuple[AnchorPoint, AnchorPoint] | None:
    """Resolve an ``EDGE_*`` anchor to the pair of corner/endpoint anchors defining it."""
    from open_garden_planner.core.tools.constraint_tool import edge_anchor_to_endpoints as _impl

    return _impl(anchor)


def compute_equal_dimension(anchor: AnchorPoint) -> float | None:
    """Return the scalar size governed by *anchor* for an ``EQUAL`` constraint."""
    from open_garden_planner.core.tools.constraint_tool import compute_equal_dimension as _impl

    return _impl(anchor)


def build_equal_resize_fn(
    item: Any, anchor_type: AnchorType
) -> tuple[float | None, Callable[[Any, float], None] | None]:
    """Return ``(current_size, apply_fn)`` for resizing *item* along *anchor_type*."""
    from open_garden_planner.core.tools.constraint_tool import build_equal_resize_fn as _impl

    return _impl(item, anchor_type)


def compute_edge_scene_angle(anchor: AnchorPoint) -> float | None:
    """Return the scene-space direction angle (degrees in ``[0, 180)``) of *anchor*'s edge."""
    from open_garden_planner.core.tools.constraint_tool import compute_edge_scene_angle as _impl

    return _impl(anchor)


def plan_edge_rotation(
    view: CanvasView,
    edge_a: AnchorPoint,
    edge_b: AnchorPoint,
    alpha_a: float,
    alpha_b: float,
    *,
    perpendicular: bool,
) -> tuple[float, list[Any]] | None:
    """Plan one atomic orientation edit aligning *edge_b* to *edge_a* without rotating FIXED geometry."""
    from open_garden_planner.core.tools.constraint_tool import plan_edge_rotation as _impl

    return _impl(
        view, edge_a, edge_b, alpha_a, alpha_b, perpendicular=perpendicular
    )
