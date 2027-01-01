"""Constraint operations (#819, ADR-084): list, add, edit and remove constraints; lock.

The 13 constraint tools, the Constraints panel, a dimension's double-click and the
"Lock position" menu entry all end here, and so do the agent's tools. Before #819 each
tool built its own ``AddConstraintCommand`` and handed it to
``CanvasView._execute_constraint_with_solve``, which could open the conflict dialog
and, on Override, removed the conflicting constraints outside any command (not
undoable). Now:

* :func:`plan_constraint` is the per-type builder (the logic that lived in each
  tool): it turns a type, the picked anchors and a value into a :class:`ConstraintPlan`,
  or refuses with the reason the tool used to show in a message box;
* :func:`commit_plan` is the extracted ``_execute_constraint_with_solve``: the
  attached-datum gate, the feasibility check (only for the types the GUI checked),
  the conflict scan, the trial solve and ONE push. Override is a parameter: the
  conflicting constraints' removals join the new constraint in one ``CompoundCommand``;
* the registered operations (:func:`add_constraint`, ...) resolve ids to anchors and
  call those two.

Each type keeps the checks the GUI made before #819 (the policy table below), which
are inconsistent: some types are checked for feasibility before the solve, some are
not, and PARALLEL/PERPENDICULAR/EQUAL skip the conflict scan. That is known debt,
recorded in the ADR-084 addendum, not changed here.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from open_garden_planner.core.constraints import AnchorRef, Constraint, ConstraintType
from open_garden_planner.core.measure_snapper import (
    EDGE_ANCHOR_TYPES,
    AnchorPoint,
    AnchorType,
    get_anchor_points,
    is_vertex_deformable,
)
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.constrained import require_solver_moves_unlocked
from open_garden_planner.ui.operations.resolve import item_is_locked, item_uuid

if TYPE_CHECKING:
    from open_garden_planner.core.commands import AddConstraintCommand, Command
    from open_garden_planner.ui.operations.context import OpContext

_CT = ConstraintType

#: The types guarded by ``CanvasView.is_constraint_feasible`` (#1127 adds ANGLE).
FEASIBILITY_CHECKED_TYPES: frozenset[ConstraintType] = frozenset({
    _CT.DISTANCE, _CT.HORIZONTAL, _CT.VERTICAL, _CT.HORIZONTAL_DISTANCE,
    _CT.VERTICAL_DISTANCE, _CT.COINCIDENT, _CT.POINT_ON_EDGE, _CT.POINT_ON_CIRCLE,
    _CT.ANGLE,
})
#: Executed as built: no conflict scan, no solve (legacy list; orientation and
#: EQUAL now run the same conflict scan and solver as every other type, #1317).
DIRECT_TYPES: frozenset[ConstraintType] = frozenset()
#: Types whose target is a length the user types (the dialogs' 0.01-999.99 m).
LENGTH_VALUE_TYPES: frozenset[ConstraintType] = frozenset({
    _CT.DISTANCE, _CT.HORIZONTAL_DISTANCE, _CT.VERTICAL_DISTANCE, _CT.EDGE_LENGTH,
})
#: The types whose value a dimension's double-click edits.
EDITABLE_TYPES: frozenset[ConstraintType] = LENGTH_VALUE_TYPES
#: The dialogs' limits, in the operation's units (``DistanceInputDialog``: 0.01 to
#: 999.99 m; ``AngleInputDialog``: 1 to 179 degrees).
MIN_LENGTH_CM = 1.0
MAX_LENGTH_CM = 99999.0
MIN_ANGLE_DEG = 1.0
MAX_ANGLE_DEG = 179.0
#: The value a change must exceed to count (``_edit_constraint_distance``).
EDIT_EPSILON_CM = 0.01

#: Every type no GUI tool creates, with the reason. ``add_constraint`` creates
#: exactly the others (``tests/unit/test_constraint_operations.py`` partitions them).
EXCLUDED_TYPES: dict[ConstraintType, str] = {}
CREATABLE_TYPES: frozenset[ConstraintType] = frozenset(set(ConstraintType) - set(EXCLUDED_TYPES))

#: Which anchors each creatable type takes (``a``, ``b``, ``c``), for the refusals.
_ANCHOR_ROLES: dict[ConstraintType, str] = {
    _CT.DISTANCE: "ab", _CT.HORIZONTAL: "ab", _CT.VERTICAL: "ab",
    _CT.HORIZONTAL_DISTANCE: "ab", _CT.VERTICAL_DISTANCE: "ab", _CT.COINCIDENT: "ab",
    _CT.POINT_ON_EDGE: "abc", _CT.POINT_ON_CIRCLE: "ab", _CT.TANGENT: "abc",
    _CT.ANGLE: "abc",
    _CT.SYMMETRY_HORIZONTAL: "ab", _CT.SYMMETRY_VERTICAL: "ab", _CT.EDGE_LENGTH: "a",
    _CT.EQUAL: "ab", _CT.PARALLEL: "ab", _CT.PERPENDICULAR: "ab", _CT.FIXED: "a",
}

Mode = Literal["solve", "direct", "edge_length"]


class ConstraintConflict(OperationRefused):
    """The new constraint would force existing ones out of tolerance.

    ``conflict_ids`` names them. The GUI asks the user which to remove (the conflict
    dialog) and calls again with ``remove_constraint_ids``; an agent passes
    ``replace_conflicting=True``.
    """

    def __init__(self, conflict_ids: Sequence[uuid.UUID]) -> None:
        self.conflict_ids = list(conflict_ids)
        names = ", ".join(str(cid) for cid in self.conflict_ids)
        super().__init__(
            "conflict",
            "The new constraint conflicts with existing constraints: "
            f"{names}. Remove or edit them first (remove_constraints, "
            "edit_constraint_value), or call again with replace_conflicting=true to "
            "remove them in the same undo step.",
        )


@dataclass
class ConstraintPlan:
    """Everything one new constraint needs before it is committed.

    ``plan_resizes`` is the centre-preserving resize payload (EQUAL and a
    rectangle's EDGE_LENGTH) applied BEFORE solver moves; ``item_rotations`` is
    the canonical ``apply_rotation`` payload; both share the ``(item, old, new,
    apply)`` shape. ``vertex_moves`` its vertex payload. ``check_feasible`` and
    ``mode`` are the per-type policy; ``conflicts_checked`` says a probe already
    scanned for conflicts (a rectangle's EDGE_LENGTH).
    """

    constraint_type: ConstraintType
    anchor_a: AnchorRef
    anchor_b: AnchorRef
    target: float
    anchor_c: AnchorRef | None = None
    target_x: float | None = None
    target_y: float | None = None
    item_moves: list[Any] = field(default_factory=list)
    item_rotations: list[Any] = field(default_factory=list)
    vertex_moves: list[Any] = field(default_factory=list)
    plan_resizes: list[Any] = field(default_factory=list)
    check_feasible: bool = False
    mode: Mode = "solve"
    conflicts_checked: bool = False


# --------------------------------------------------------------------------- helpers


def _ref(point: AnchorPoint) -> AnchorRef:
    return AnchorRef(
        item_id=item_uuid(point.item),
        anchor_type=point.anchor_type,
        anchor_index=point.anchor_index,
    )


@contextmanager
def _proposed_geometry(plan: ConstraintPlan) -> Iterator[None]:
    """Temporarily apply a plan's geometry payload (moves, rotations/resizes, vertices).

    Conflict scans and feasibility probes ask what the plan's proposed geometry does to
    existing constraints, so they must evaluate against that proposed state (#1317).
    Every touched item is restored to its exact captured state on exit, including on
    error; the constraint graph is not touched.
    """
    items: list[Any] = []
    seen: set[int] = set()
    for collection in (
        plan.plan_resizes,
        plan.item_moves,
        plan.item_rotations,
        plan.vertex_moves,
    ):
        for row in collection:
            item = row[0]
            if id(item) not in seen:
                seen.add(id(item))
                items.append(item)
    if not items:
        yield
        return
    from open_garden_planner.ui.operations.constrained import capture_state

    states = [(item, capture_state(item)) for item in items]
    try:
        for item, _old, new, apply_fn in plan.plan_resizes:
            apply_fn(item, new)
        for item, _old, new in plan.item_moves:
            item.setPos(new)
        for item, _old, new, apply_fn in plan.item_rotations:
            apply_fn(item, new)
        for item, idx, _old, new in plan.vertex_moves:
            if hasattr(item, "_move_vertex_to"):
                item._move_vertex_to(idx, new)
        yield
    finally:
        for item, state in reversed(states):
            _restore_proposed_state(item, state)


def _restore_proposed_state(item: Any, state: dict[str, Any]) -> None:
    """Write a :func:`capture_state` snapshot back exactly (probe restore)."""
    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        apply_rotation,
    )
    from open_garden_planner.ui.canvas.roof_ridge_link import update_linked_ridge

    if state["rect"] is not None:
        apply_rect_like_geometry(item, state["rect"])
    if state["polygon"] is not None and callable(getattr(item, "setPolygon", None)):
        item.setPolygon(state["polygon"])
    if state["points"] is not None and callable(getattr(item, "_rebuild_path", None)):
        item._points = [type(p)(p) for p in state["points"]]
        item._rebuild_path()
    if abs(item.rotation() - state["rotation"]) > 1e-9:
        if callable(getattr(item, "_apply_rotation", None)):
            apply_rotation(item, state["rotation"])
        else:
            item.setRotation(state["rotation"])
            if hasattr(item, "_rotation_angle"):
                item._rotation_angle = state["rotation"]
    if item.pos() != state["pos"]:
        exact = getattr(item, "set_pos_exact", None)
        if callable(exact):
            exact(state["pos"])
        else:
            item.setPos(state["pos"])
    # Restoring the owner must also restore its derived ridge after the final transform.
    update_linked_ridge(item)


def _same_anchor(a: AnchorPoint, b: AnchorPoint) -> bool:
    return bool(
        a.item is b.item and a.anchor_type == b.anchor_type and a.anchor_index == b.anchor_index
    )


def _mode_for(constraint_type: ConstraintType) -> Mode:
    if constraint_type in DIRECT_TYPES:
        return "direct"
    if constraint_type == _CT.EDGE_LENGTH:
        return "edge_length"
    return "solve"


def _require_number(value: Any, lo: float, hi: float, unit: str, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OperationRefused(
            "invalid_value", f"{what} needs a value in {unit} between {lo:g} and {hi:g}."
        )
    number = float(value)
    if not math.isfinite(number) or not lo <= number <= hi:
        raise OperationRefused(
            "invalid_value",
            f"{what} needs a value in {unit} between {lo:g} and {hi:g}; got {value!r}.",
        )
    return number


def _length_value(value: Any, constraint_type: ConstraintType) -> float:
    return _require_number(value, MIN_LENGTH_CM, MAX_LENGTH_CM, "centimetres", constraint_type.name)


def _no_value(value: Any, constraint_type: ConstraintType, derived: str) -> None:
    if value is not None:
        raise OperationRefused(
            "unexpected_value",
            f"{constraint_type.name} takes no value: {derived}. Leave value out.",
        )


def _edge_points(edge: AnchorPoint) -> tuple[AnchorPoint, AnchorPoint]:
    from open_garden_planner.ui.constraint_solving import edge_anchor_to_endpoints

    endpoints = edge_anchor_to_endpoints(edge)
    if endpoints is None:
        raise OperationRefused(
            "not_an_edge",
            "That anchor is not a straight edge of a rectangle, polygon or polyline. "
            "Pick an EDGE_* anchor of one of those (list_anchors).",
        )
    return endpoints


def _require_edge_anchor(point: AnchorPoint, role: str) -> None:
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if point.anchor_type not in EDGE_ANCHOR_TYPES or not isinstance(point.item, GardenItemMixin):
        raise OperationRefused(
            "not_an_edge",
            f"Anchor {role} must be an EDGE_TOP/EDGE_BOTTOM/EDGE_LEFT/EDGE_RIGHT anchor of "
            "an object (list_anchors names each edge and its index).",
        )


def _ordered_edge(item: Any, b_index: int, c_index: int, kind: AnchorType) -> tuple[int, int] | None:
    """The edge ``b``-``c`` as the coincident tool's edge picker orders it, or None."""
    from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem, RectangleItem

    pairs: list[tuple[int, int]] = []
    if isinstance(item, RectangleItem) and kind == AnchorType.CORNER:
        pairs = [(0, 1), (1, 3), (2, 3), (0, 2)]
    elif isinstance(item, PolygonItem) and kind == AnchorType.CORNER:
        n = item.polygon().count()
        pairs = [(i, (i + 1) % n) for i in range(n)] if n >= 2 else []
    elif isinstance(item, PolylineItem) and kind == AnchorType.ENDPOINT:
        n = len(item.points)
        pairs = [(i, i + 1) for i in range(n - 1)]
    for start, end in pairs:
        if {start, end} == {b_index, c_index}:
            return start, end
    return None


# --------------------------------------------------------------------------- planning


def plan_constraint(
    ctx: OpContext,
    constraint_type: ConstraintType,
    a: AnchorPoint,
    b: AnchorPoint | None = None,
    c: AnchorPoint | None = None,
    *,
    value: float | None = None,
) -> ConstraintPlan:
    """Build one new constraint from picked anchors, as the type's GUI tool did.

    Validates everything and changes nothing, except that a rectangle's EDGE_LENGTH
    probes the proposed size and restores the exact geometry before returning or
    raising (the edge-length tool's probe). Raises ``OperationRefused``.
    """
    roles = _ANCHOR_ROLES.get(constraint_type)
    if roles is None:
        raise OperationRefused(
            "not_creatable",
            f"{constraint_type.name} cannot be created: {EXCLUDED_TYPES.get(constraint_type, '')}",
        )
    given = "a" + ("b" if b is not None else "") + ("c" if c is not None else "")
    if given != roles:
        names = " and ".join(roles)
        raise OperationRefused(
            "wrong_anchors",
            f"{constraint_type.name} takes anchor{'s' if len(roles) > 1 else ''} {names} "
            f"(got {' and '.join(given)}). See the add_constraint description.",
        )
    t = constraint_type
    if t in (_CT.DISTANCE, _CT.HORIZONTAL_DISTANCE, _CT.VERTICAL_DISTANCE,
             _CT.HORIZONTAL, _CT.VERTICAL, _CT.COINCIDENT):
        assert b is not None
        if _same_anchor(a, b):
            raise OperationRefused(
                "same_anchor", "Anchors a and b are the same anchor; pick two different anchors."
            )
        if t in LENGTH_VALUE_TYPES:
            target = _length_value(value, t)
        else:
            _no_value(value, t, "the relation itself is the target")
            target = 0.0
        return ConstraintPlan(t, _ref(a), _ref(b), target, check_feasible=True)
    if t == _CT.POINT_ON_EDGE:
        return _plan_point_on_edge(a, b, c, value)
    if t == _CT.POINT_ON_CIRCLE:
        return _plan_point_on_circle(a, b, value)
    if t == _CT.TANGENT:
        return _plan_tangent(a, b, c, value)
    if t == _CT.ANGLE:
        assert b is not None and c is not None
        if _same_anchor(a, b) or _same_anchor(b, c) or _same_anchor(a, c):
            raise OperationRefused(
                "same_anchor",
                "Anchors a, b and c of an ANGLE constraint must be three distinct anchors.",
            )
        target = _require_number(value, MIN_ANGLE_DEG, MAX_ANGLE_DEG, "degrees", "ANGLE")
        return ConstraintPlan(
            t, _ref(a), _ref(b), target, anchor_c=_ref(c), check_feasible=True
        )
    if t in (_CT.SYMMETRY_HORIZONTAL, _CT.SYMMETRY_VERTICAL):
        assert b is not None
        if _same_anchor(a, b):
            raise OperationRefused(
                "same_anchor", "Anchors a and b are the same anchor; pick two different anchors."
            )
        _no_value(value, t, "the axis is the anchors' midpoint at creation")
        # The axis sits at the midpoint, so the constraint holds when it is made.
        if t == _CT.SYMMETRY_HORIZONTAL:
            axis = (a.point.y() + b.point.y()) / 2.0
        else:
            axis = (a.point.x() + b.point.x()) / 2.0
        return ConstraintPlan(t, _ref(a), _ref(b), axis)
    if t == _CT.EDGE_LENGTH:
        return _plan_edge_length(ctx, a, value)
    if t == _CT.EQUAL:
        assert b is not None
        return _plan_equal(ctx, a, b, value)
    if t in (_CT.PARALLEL, _CT.PERPENDICULAR):
        assert b is not None
        return _plan_orientation(ctx, a, b, value, perpendicular=t == _CT.PERPENDICULAR)
    # FIXED
    _no_value(value, t, "the object is pinned where it is now")
    return _plan_fixed(ctx, a.item)


def _plan_point_on_edge(
    a: AnchorPoint, b: AnchorPoint | None, c: AnchorPoint | None, value: float | None
) -> ConstraintPlan:
    assert b is not None and c is not None
    _no_value(value, _CT.POINT_ON_EDGE, "the point lies on the edge's line")
    edge = None
    if b.item is c.item and b.anchor_type == c.anchor_type:
        edge = _ordered_edge(b.item, b.anchor_index, c.anchor_index, b.anchor_type)
    if edge is None:
        raise OperationRefused(
            "not_an_edge",
            "Anchors b and c must be the two ends of one straight edge of a rectangle "
            "(CORNER pairs 0-1, 1-3, 2-3, 0-2), a polygon (CORNER i and i+1) or a "
            "polyline (ENDPOINT i and i+1).",
        )
    start, end = edge
    item_id = item_uuid(b.item)
    return ConstraintPlan(
        _CT.POINT_ON_EDGE, _ref(a),
        AnchorRef(item_id, b.anchor_type, start), 0.0,
        anchor_c=AnchorRef(item_id, b.anchor_type, end), check_feasible=True,
    )


def _plan_point_on_circle(a: AnchorPoint, b: AnchorPoint | None, value: float | None) -> ConstraintPlan:
    from open_garden_planner.ui.canvas.items import CircleItem

    assert b is not None
    _no_value(value, _CT.POINT_ON_CIRCLE, "the radius is the circle's own")
    if not isinstance(b.item, CircleItem) or b.anchor_type != AnchorType.CENTER:
        raise OperationRefused(
            "not_a_circle",
            "Anchor b of POINT_ON_CIRCLE must be the CENTER anchor of a circle object.",
        )
    # The coincident tool's circle picker: half the rect's width (_find_nearest_circle_edge).
    radius = b.item.rect().width() / 2.0
    return ConstraintPlan(
        _CT.POINT_ON_CIRCLE, _ref(a), _ref(b), radius, check_feasible=True
    )


def _plan_tangent(
    a: AnchorPoint, b: AnchorPoint | None, c: AnchorPoint | None, value: float | None
) -> ConstraintPlan:
    """TANGENT: edge (c -> a) of a polyline/polygon is perpendicular to the radius of circle/arc b (#1171)."""
    from open_garden_planner.core.auto_constraint import _circle_center_radius
    from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

    assert b is not None and c is not None
    _no_value(value, _CT.TANGENT, "the radius is the circle's own")
    center, radius = _circle_center_radius(b.item)
    if center is None or radius is None or b.anchor_type != AnchorType.CENTER:
        raise OperationRefused(
            "not_a_circle",
            "Anchor b of TANGENT must be the CENTER anchor of a circle or arc object.",
        )
    if not isinstance(a.item, (PolylineItem, PolygonItem)) or a.item is not c.item:
        raise OperationRefused(
            "not_an_edge",
            "Anchors a and c of TANGENT must be the two ends of one edge of a polyline or polygon.",
        )
    vertex_types = (AnchorType.ENDPOINT, AnchorType.CORNER)
    if a.anchor_type not in vertex_types or a.anchor_type != c.anchor_type:
        raise OperationRefused(
            "not_an_edge",
            "Anchors a and c of TANGENT must be ENDPOINT or CORNER anchors of the segment.",
        )
    if _same_anchor(a, c):
        raise OperationRefused(
            "same_anchor",
            "Anchors a and c of TANGENT must be two distinct vertices of the segment.",
        )
    if _ordered_edge(a.item, a.anchor_index, c.anchor_index, a.anchor_type) is None:
        raise OperationRefused(
            "not_an_edge",
            "Anchors a and c of TANGENT must be adjacent vertices of one straight edge.",
        )
    return ConstraintPlan(
        _CT.TANGENT, _ref(a), _ref(b), float(radius), anchor_c=_ref(c), check_feasible=True
    )


def _plan_edge_length(ctx: OpContext, edge: AnchorPoint, value: float | None) -> ConstraintPlan:
    """EdgeLengthConstraintTool: a rectangle is resized (probed first); a polygon solved."""
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.constraint_solving import (
        build_equal_resize_fn,
        compute_equal_dimension,
    )

    _require_edge_anchor(edge, "a")
    p1, p2 = _edge_points(edge)
    target = _length_value(value, _CT.EDGE_LENGTH)
    plan = ConstraintPlan(_CT.EDGE_LENGTH, _ref(p1), _ref(p2), target, mode="edge_length")
    view = ctx.view
    item = edge.item
    if not isinstance(item, RectangleItem):
        plan.check_feasible = True
        return plan
    # Rectangles cannot deform in the vertex solver. Probe the proposed canonical
    # size before feasibility, then bundle the same applier on the command. Restore
    # the exact geometry on refusal or on a probe error.
    graph = ctx.scene.constraint_graph
    feasible = False
    equal_dimensions = []
    for constraint in graph.constraints.values():
        if constraint.constraint_type != _CT.EQUAL:
            continue
        for ref in (constraint.anchor_a, constraint.anchor_b):
            if ref.item_id != item.item_id:
                continue
            candidate = next((p for p in get_anchor_points(item)
                              if p.anchor_type == ref.anchor_type
                              and p.anchor_index == ref.anchor_index), None)
            if candidate is not None:
                equal_dimensions.append((candidate, compute_equal_dimension(candidate)))
    old_size, apply_size = build_equal_resize_fn(item, edge.anchor_type)
    if old_size is not None and apply_size is not None:
        plan.plan_resizes = [(item, old_size, target, apply_size)]
    # No event loop or modal callback may observe this proposal.
    with _proposed_geometry(plan):
        pos = item.pos()
        violates_fixed = any(
            c.constraint_type == _CT.FIXED
            and c.anchor_a.item_id == item.item_id
            and (abs(pos.x() - c.target_x) > 1e-9 or abs(pos.y() - c.target_y) > 1e-9)
            for c in graph.constraints.values()
            if c.target_x is not None and c.target_y is not None
        )
        # EQUAL is evaluated by the solver now (#1317); an existing EQUAL whose
        # dimension this resize changes is reported by the conflict scan below.
        violates_equal = any(
            before != compute_equal_dimension(candidate)
            for candidate, before in equal_dimensions
        )
        feasible = (
            not violates_fixed
            and not violates_equal
            and view.is_constraint_feasible(
                plan.anchor_a, plan.anchor_b, target, _CT.EDGE_LENGTH
            )
            and find_conflicts(ctx, plan, fail_closed=True) == []
        )
    if not feasible:
        raise OperationRefused(
            "not_feasible",
            "This edge length conflicts with the rectangle's lock, an EQUAL constraint "
            "or other existing constraints; the plan is unchanged. Remove the "
            "conflicting constraint first.",
        )
    plan.conflicts_checked = True
    return plan


def _plan_equal(
    ctx: OpContext, a: AnchorPoint, b: AnchorPoint, value: float | None
) -> ConstraintPlan:
    """EqualConstraintTool: B's matching size is set to A's (a circle or rectangle)."""
    from open_garden_planner.ui.constraint_solving import (
        build_equal_resize_fn,
        compute_equal_dimension,
    )

    _require_edge_anchor(a, "a")
    _require_edge_anchor(b, "b")
    _no_value(value, _CT.EQUAL, "the target is object a's size")
    if _same_anchor(a, b):
        raise OperationRefused(
            "same_edge", "Anchors a and b name the same edge; pick edges of two sizes."
        )
    dim_a = compute_equal_dimension(a)
    if dim_a is None:
        raise OperationRefused(
            "no_dimension", "The size of anchor a's object cannot be determined."
        )
    old_size_b, apply_fn = build_equal_resize_fn(b.item, b.anchor_type)
    item_sizes: list[Any] = []
    if apply_fn is not None and old_size_b is not None and abs(dim_a - old_size_b) > 0.01:
        item_sizes = [(b.item, old_size_b, dim_a, apply_fn)]
    plan = ConstraintPlan(
        _CT.EQUAL, _ref(a), _ref(b), dim_a, plan_resizes=item_sizes, mode="solve"
    )
    if item_sizes:
        graph = ctx.scene.constraint_graph
        with _proposed_geometry(plan):
            pos = b.item.pos()
            violates_fixed = any(
                c.constraint_type == _CT.FIXED
                and c.anchor_a.item_id == item_uuid(b.item)
                and (
                    abs(pos.x() - c.target_x) > 1e-9
                    or abs(pos.y() - c.target_y) > 1e-9
                )
                for c in graph.constraints.values()
                if c.target_x is not None and c.target_y is not None
            )
            feasible = (
                not violates_fixed
                and ctx.view.is_constraint_feasible(
                    plan.anchor_a, plan.anchor_b, dim_a, _CT.EQUAL
                )
                and find_conflicts(ctx, plan, fail_closed=True) == []
            )
        if not feasible:
            raise OperationRefused(
                "not_feasible",
                "This size conflicts with the object's lock, an EQUAL constraint or other "
                "existing constraints; the plan is unchanged. Remove the conflicting "
                "constraint first.",
            )
        plan.conflicts_checked = True
    return plan


def _plan_orientation(
    ctx: OpContext, a: AnchorPoint, b: AnchorPoint, value: float | None, *, perpendicular: bool
) -> ConstraintPlan:
    """ParallelConstraintTool / PerpendicularConstraintTool."""
    from open_garden_planner.ui.constraint_solving import (
        compute_edge_scene_angle,
        plan_edge_rotation,
    )

    kind = _CT.PERPENDICULAR if perpendicular else _CT.PARALLEL
    _require_edge_anchor(a, "a")
    _require_edge_anchor(b, "b")
    _no_value(value, kind, "the relation itself is the target")
    if _same_anchor(a, b):
        raise OperationRefused(
            "same_edge", "Anchors a and b name the same edge; pick two different edges."
        )
    alpha_a = compute_edge_scene_angle(a)
    if alpha_a is None:
        raise OperationRefused(
            "no_edge_angle_a", "The angle of anchor a's edge cannot be determined."
        )
    alpha_b = compute_edge_scene_angle(b)
    if alpha_b is None:
        raise OperationRefused(
            "no_edge_angle_b", "The angle of anchor b's edge cannot be determined."
        )
    if a.item is b.item:
        if perpendicular:
            # Rotating the whole item would turn both edges; deform the polygon
            # through an ANGLE(90) constraint instead.
            return _plan_intraobject_angle(a, b, 90.0)
        return _plan_intraobject_parallel(a, b)
    plan = plan_edge_rotation(ctx.view, a, b, alpha_a, alpha_b, perpendicular=perpendicular)
    if plan is None:
        raise OperationRefused(
            "rotation_blocked",
            "The edges cannot be aligned without turning a locked object or breaking "
            "an existing orientation constraint. Unlock the object or remove that "
            "constraint first.",
        )
    target_rotation, item_rotations = plan
    return ConstraintPlan(kind, _ref(a), _ref(b), target_rotation,
                          item_rotations=list(item_rotations), mode="solve")


def _vertex_accessors(item: Any) -> tuple[int, Any, Any, AnchorType]:
    """(count, scene vertex, local vertex, anchor kind) of a polygon or polyline."""
    from PyQt6.QtCore import QPointF

    if hasattr(item, "polygon") and callable(item.polygon):
        polygon = item.polygon()
        return (polygon.count(), lambda i: item.mapToScene(polygon.at(i)),
                lambda i: polygon.at(i), AnchorType.CORNER)
    if hasattr(item, "points"):
        points = item.points
        return (len(points), lambda i: item.mapToScene(points[i]),
                lambda i: QPointF(points[i]), AnchorType.ENDPOINT)
    raise OperationRefused(
        "intraobject_unsupported",
        "Two edges of the same object can be related only on a polygon or polyline.",
    )


def _edge_index(anchor: AnchorPoint, n: int, vertex: Any) -> int:
    # Midpoint proximity, as the tools matched it (a rectangle's EDGE index is 0).
    best, best_d = 0, float("inf")
    for i in range(n):
        p1, p2 = vertex(i), vertex((i + 1) % n)
        d = math.hypot(anchor.point.x() - (p1.x() + p2.x()) / 2,
                       anchor.point.y() - (p1.y() + p2.y()) / 2)
        if d < best_d:
            best_d, best = d, i
    return best


def _plan_intraobject_angle(a: AnchorPoint, b: AnchorPoint, target_deg: float) -> ConstraintPlan:
    item = a.item
    n, vertex, _local, kind = _vertex_accessors(item)
    if n < 3:
        raise OperationRefused(
            "too_few_vertices", "The object needs at least 3 vertices for a corner angle."
        )
    i_a, i_b = _edge_index(a, n, vertex), _edge_index(b, n, vertex)
    if i_a == i_b:
        raise OperationRefused("same_edge", "Anchors a and b name the same edge.")
    if (i_a + 1) % n == i_b:
        p1, v, p2 = i_a, (i_a + 1) % n, (i_b + 1) % n
    elif (i_b + 1) % n == i_a:
        p1, v, p2 = (i_a + 1) % n, i_a, i_b
    else:
        raise OperationRefused(
            "not_adjacent",
            "Two edges of the same polygon can be made perpendicular only when they are "
            "adjacent (share a vertex).",
        )
    uid = item_uuid(item)
    return ConstraintPlan(
        _CT.ANGLE, AnchorRef(uid, kind, p1), AnchorRef(uid, kind, v), target_deg,
        anchor_c=AnchorRef(uid, kind, p2),
    )


def _plan_intraobject_parallel(a: AnchorPoint, b: AnchorPoint) -> ConstraintPlan:
    """Make two non-adjacent edges of one polygon parallel by moving edge b's end vertex."""
    from PyQt6.QtCore import QPointF

    item = a.item
    n, vertex, local, _kind = _vertex_accessors(item)
    if n < 4:
        raise OperationRefused(
            "too_few_vertices",
            "The polygon needs at least 4 vertices for a parallel constraint between "
            "non-adjacent edges.",
        )
    i_a, i_b = _edge_index(a, n, vertex), _edge_index(b, n, vertex)
    if i_a == i_b:
        raise OperationRefused("same_edge", "Anchors a and b name the same edge.")
    if (i_a + 1) % n == i_b or (i_b + 1) % n == i_a:
        raise OperationRefused(
            "adjacent_edges",
            "Adjacent edges of the same polygon cannot be made parallel; to set a corner "
            "angle use the ANGLE type.",
        )
    p_a1, p_a2 = vertex(i_a), vertex((i_a + 1) % n)
    p_b1, p_b2 = vertex(i_b), vertex((i_b + 1) % n)
    da_x, da_y = p_a2.x() - p_a1.x(), p_a2.y() - p_a1.y()
    db_x, db_y = p_b2.x() - p_b1.x(), p_b2.y() - p_b1.y()
    if math.hypot(da_x, da_y) < 1e-9 or math.hypot(db_x, db_y) < 1e-9:
        raise OperationRefused("degenerate_edge", "One of the edges has no length.")
    # The rotation from edge b's direction to edge a's, on the shorter arc.
    delta = math.atan2(da_y, da_x) - math.atan2(db_y, db_x)
    while delta > math.pi / 2:
        delta -= math.pi
    while delta <= -math.pi / 2:
        delta += math.pi
    if abs(delta) < 1e-6:
        raise OperationRefused(
            "already_parallel", "The two edges are already parallel; nothing to change."
        )
    cos_d, sin_d = math.cos(delta), math.sin(delta)
    rel_x, rel_y = p_b2.x() - p_b1.x(), p_b2.y() - p_b1.y()
    new_b2 = QPointF(p_b1.x() + cos_d * rel_x - sin_d * rel_y,
                     p_b1.y() + sin_d * rel_x + cos_d * rel_y)
    vertex_idx = (i_b + 1) % n
    return ConstraintPlan(
        _CT.PARALLEL, _ref(a), _ref(b), float(getattr(item, "rotation_angle", 0.0)),
        vertex_moves=[(item, vertex_idx, local(vertex_idx), item.mapFromScene(new_b2))],
        mode="solve",
    )


def _plan_fixed(ctx: OpContext, item: Any) -> ConstraintPlan:
    """FIXED pins the item's ``pos()`` (not its centre) through its CENTER anchor."""
    graph = ctx.scene.constraint_graph
    item_id = item.item_id
    if any(c.constraint_type == _CT.FIXED and c.anchor_a.item_id == item_id
           for c in graph.constraints.values()):
        raise OperationRefused(
            "already_locked",
            "The object's position is already locked; nothing to change. "
            "Use unlock_object_position to release it.",
        )
    ref = AnchorRef(item_id=item_id, anchor_type=AnchorType.CENTER, anchor_index=0)
    pos = item.pos()
    return ConstraintPlan(_CT.FIXED, ref, ref, 0.0,
                          target_x=float(pos.x()), target_y=float(pos.y()))


# --------------------------------------------------------------------------- commit


def _uses_attached_datum(ctx: OpContext, plan: ConstraintPlan) -> bool:
    from open_garden_planner.core.reference_points import is_attached_reference_point

    for anchor in (plan.anchor_a, plan.anchor_b, plan.anchor_c):
        if anchor is None:
            continue
        if is_attached_reference_point(ctx.scene.find_item_by_id(anchor.item_id)):
            return True
    return False


def find_conflicts(
    ctx: OpContext, plan: ConstraintPlan, *, fail_closed: bool = False
) -> list[uuid.UUID] | None:
    """The existing constraints a trial solve with ``plan`` forces out of tolerance.

    ``None`` when the scan itself fails: ``commit_plan`` treats ``None`` as a
    refusal (``conflict_scan_failed``) by default (#1127). ``fail_closed=True``
    (the rectangle size probe) reports a failed scan as ``[uuid.UUID(int=0)]``.
    """
    from open_garden_planner.core.measure_snapper import (
        anchor_offset_table,
        constraint_solver_metadata,
    )
    from open_garden_planner.core.reference_points import constraint_pins
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )
    from open_garden_planner.ui.constraint_solving import (
        constraint_reference_pins,
        gather_deformable_info,
    )

    graph = ctx.scene.constraint_graph
    if not graph.constraints:
        return []
    trial = Constraint(
        constraint_id=uuid.uuid4(),
        anchor_a=plan.anchor_a,
        anchor_b=plan.anchor_b,
        target_distance=plan.target,
        constraint_type=plan.constraint_type,
        anchor_c=plan.anchor_c,
        target_x=plan.target_x,
        target_y=plan.target_y,
    )
    # #1330: scope the map to the union of the trial anchors' components.
    # A scene-wide map let constraint_pins() pin a carrier through an
    # unrelated reference point, answering a different question than the solve.
    scope_ids: set[Any] = set()
    for ref in (plan.anchor_a, plan.anchor_b, plan.anchor_c):
        if ref is not None:
            scope_ids.update(graph.get_connected_component(ref.item_id))
    try:
        with _proposed_geometry(plan):
            item_positions: dict[Any, tuple[float, float]] = {}
            item_map: dict[Any, Any] = {}
            anchor_offsets: dict[Any, Any] = {}
            construction_ids: set[Any] = set()
            for item in ctx.scene.items():
                is_garden = isinstance(item, GardenItemMixin)
                is_construction = isinstance(
                    item, (ConstructionLineItem, ConstructionCircleItem)
                )
                if not (is_garden or is_construction):
                    continue
                uid = item_uuid(item)
                if uid not in scope_ids:
                    continue
                item_map[uid] = item
                pos = item.pos()
                item_positions[uid] = (pos.x(), pos.y())
                for (anchor_type, anchor_index), offset in anchor_offset_table(item).items():
                    anchor_offsets[(uid, anchor_type, anchor_index)] = offset
                if is_construction:
                    construction_ids.add(uid)
            deformable_items, deformable_vertices = gather_deformable_info(item_map)
            metadata = constraint_solver_metadata(item_map)
            conflict_ids = graph.find_conflicting_constraints(
                trial_constraint=trial,
                item_positions=item_positions,
                anchor_offsets=anchor_offsets,
                deformable_items=deformable_items,
                deformable_vertices=deformable_vertices,
                tolerance=1.0,
                # #670 review P1: the scan must pin what the application pins.
                pinned_items=construction_ids | constraint_pins(item_map)
                | constraint_reference_pins(ctx.scene, plan.anchor_a, plan.anchor_b),
                **metadata,
            )
    except Exception:
        return [uuid.UUID(int=0)] if fail_closed else None
    return list(conflict_ids)


def _moved_ids(command: AddConstraintCommand) -> list[str]:
    moved = {getattr(item, "item_id", None) for item in command.moved_items}
    return sorted(str(uid) for uid in moved if uid is not None)


def _anchor_record(ref: AnchorRef | None) -> dict[str, Any] | None:
    if ref is None:
        return None
    return {"item_id": str(ref.item_id), "anchor_type": ref.anchor_type.name,
            "anchor_index": int(ref.anchor_index)}


def _feasible_without(
    ctx: OpContext, plan: ConstraintPlan, remove_ids: Sequence[uuid.UUID]
) -> bool:
    """Whether ``plan`` is feasible once ``remove_ids`` are gone (removed on trial and
    put back, outside the undo stack)."""
    from open_garden_planner.core.commands import RemoveConstraintCommand

    graph = ctx.scene.constraint_graph
    removals = [RemoveConstraintCommand(graph, graph.constraints[cid]) for cid in remove_ids]
    for removal in removals:
        removal.execute()
    try:
        with _proposed_geometry(plan):
            return bool(ctx.view.is_constraint_feasible(
                plan.anchor_a, plan.anchor_b, plan.target, plan.constraint_type,
                anchor_c=plan.anchor_c,
            ))
    finally:
        for removal in reversed(removals):
            removal.undo()


def _blocking_constraints(ctx: OpContext, plan: ConstraintPlan) -> list[uuid.UUID]:
    """The fewest constraints on ``plan``'s own objects whose removal makes it feasible.

    The trial-solve scan names the existing constraints a solve pushes out of tolerance;
    it names none when the solve cannot move anything at all (two FIXED locks against a
    new DISTANCE). Then the constraints that touch the new constraint's objects are the
    candidates: all of them are removed on trial, and each one that is not needed is kept
    again, in the graph's order. ``[]`` when even removing all of them does not help.
    """
    graph = ctx.scene.constraint_graph
    items = {ref.item_id for ref in (plan.anchor_a, plan.anchor_b, plan.anchor_c)
             if ref is not None}
    candidates = [
        cid for cid, constraint in graph.constraints.items()
        if any(getattr(constraint, name, None) is not None
               and getattr(constraint, name).item_id in items
               for name in ("anchor_a", "anchor_b", "anchor_c"))
    ]
    if not candidates or not _feasible_without(ctx, plan, candidates):
        return []
    needed = list(candidates)
    for cid in candidates:
        trial = [other for other in needed if other != cid]
        if _feasible_without(ctx, plan, trial):
            needed = trial
    return needed


def _minimal_conflict_core(
    ctx: OpContext, plan: ConstraintPlan
) -> list[uuid.UUID]:
    """One inclusion-minimal set of existing constraints incompatible with ``plan``.

    Deletion-based minimal-unsatisfiable-subset search over the non-``FIXED``
    constraints of the trial's component. ``FIXED`` constraints stay in every
    probe as structural pins and are not offered for override here, matching the
    conflict scan; the caller's ``_blocking_constraints`` fallback names a lock
    when nothing else conflicts. Returns ``[]`` when the trial is feasible with
    no constraint removed (no conflict to report).
    """
    graph = ctx.scene.constraint_graph
    component: set[uuid.UUID] = set()
    for ref in (plan.anchor_a, plan.anchor_b, plan.anchor_c):
        if ref is not None:
            component.update(graph.get_connected_component(ref.item_id))
    candidates = [
        cid
        for cid, constraint in graph.constraints.items()
        if constraint.constraint_type != _CT.FIXED
        and any(
            ref is not None and ref.item_id in component
            for ref in (constraint.anchor_a, constraint.anchor_b, constraint.anchor_c)
        )
    ]
    if not candidates or _feasible_without(ctx, plan, []):
        return []
    core = list(candidates)
    for cid in candidates:
        if cid not in core:
            continue
        # Deletion-based minimization (#1334): shrink the removal set whenever the
        # trial stays feasible with one fewer removal, so two independently
        # removable alternatives collapse to one deterministic constraint.
        keep = [other for other in core if other != cid]
        if _feasible_without(ctx, plan, keep):
            core = keep
    return core


_NOT_FEASIBLE = (
    "This constraint conflicts with existing constraints and cannot be applied, and "
    "removing the ones the conflict scan names would not make it fit; the plan is "
    "unchanged. Inspect them with list_constraints and remove or edit the one in the way."
)


def _uses_group_member(ctx: OpContext, plan: ConstraintPlan) -> Any | None:
    """Return the first group-member item referenced by ``plan``, or ``None`` (#1145)."""
    from open_garden_planner.ui.canvas.items.group_item import is_group_member

    item_ids = {
        ref.item_id for ref in (plan.anchor_a, plan.anchor_b, plan.anchor_c) if ref is not None
    }
    if not item_ids:
        return None
    for item in ctx.scene.items():
        if getattr(item, "item_id", None) in item_ids and is_group_member(item):
            return item
    return None


def _merge_item_moves(plan_moves: list[Any], solver_moves: list[Any]) -> list[Any]:
    """``plan_moves`` and solver moves as one per-item ``(item, old, new)`` list."""
    merged: list[Any] = []
    index: dict[int, int] = {}
    for item, old, new in [*plan_moves, *solver_moves]:
        key = id(item)
        if key in index:
            pos = index[key]
            merged[pos] = (merged[pos][0], merged[pos][1], new)
        else:
            index[key] = len(merged)
            merged.append((item, old, new))
    return merged


def _merge_vertex_moves(plan_moves: list[Any], solver_moves: list[Any]) -> list[Any]:
    """``plan_moves`` and solver vertex moves merged per ``(item, vertex_index)``."""
    merged: list[Any] = []
    index: dict[tuple[int, int], int] = {}
    for item, idx, old, new in [*plan_moves, *solver_moves]:
        key = (id(item), idx)
        if key in index:
            pos = index[key]
            merged[pos] = (merged[pos][0], merged[pos][1], merged[pos][2], new)
        else:
            index[key] = len(merged)
            merged.append((item, idx, old, new))
    return merged


def _merge_rotations(plan_rotations: list[Any], solver_rotations: list[Any]) -> list[Any]:
    """``plan_rotations`` and solver rotations merged per item where compatible.

    A solver rotation entry is absolute (its old angle is the state after the plan's
    rotation was applied on trial), so combining keeps the plan's original old value
    and the solver's new value. Entries with different apply functions (a resize and a
    rotation on one item) stay separate.
    """
    merged: list[Any] = []
    index: dict[tuple[int, int], int] = {}
    for item, old, new, apply_fn in [*plan_rotations, *solver_rotations]:
        key = (id(item), id(apply_fn))
        if key in index:
            pos = index[key]
            merged[pos] = (merged[pos][0], merged[pos][1], new, apply_fn)
        else:
            index[key] = len(merged)
            merged.append((item, old, new, apply_fn))
    return merged


def commit_plan(
    ctx: OpContext,
    plan: ConstraintPlan,
    *,
    replace_conflicting: bool = False,
    remove_constraint_ids: Sequence[uuid.UUID] | None = None,
    fail_closed: bool = True,
) -> dict[str, Any]:
    """Add ``plan``'s constraint with its solver moves as ONE undo step.

    The extracted ``CanvasView._execute_constraint_with_solve``: the constraint is
    added on trial, the solver computes what must move, the trial is undone, the
    moves are stored on the command, and the command is executed through the stack.

    Args:
        replace_conflicting: Remove every constraint the conflict scan names, in the
            same undo step (the dialog's Override with every row selected).
        remove_constraint_ids: Remove exactly these, in the same undo step, and skip
            the scan (the dialog's answer: the user may pick a subset).
        fail_closed: A conflict scan that fails refuses (``conflict_scan_failed``)
            instead of committing. Enabled by default for both GUI and agent (#1127).

    An infeasible constraint is not refused outright: the conflict scan names the
    constraints in the way (``ConstraintConflict``), and the request is feasible once
    they go, the replacement goes ahead. Before the package-2 review the feasibility
    pre-check refused first, so ``replace_conflicting`` never worked and the refusal
    named no constraint.

    Raises:
        OperationRefused: ``attached_reference_point``, ``not_feasible``,
            ``unknown_constraint``; :class:`ConstraintConflict` for a conflict.
    """
    from open_garden_planner.core.commands import (
        AddConstraintCommand,
        CompoundCommand,
        RemoveConstraintCommand,
    )

    view = ctx.view
    graph = ctx.scene.constraint_graph
    if (member := _uses_group_member(ctx, plan)) is not None:
        raise OperationRefused(
            "group_member",
            f"{member.item_id} is a member of a group; constraints cannot attach to a "
            "group member — address the group itself or ungroup it first.",
        )
    if plan.constraint_type != _CT.FIXED and _uses_attached_datum(ctx, plan):
        raise OperationRefused(
            "attached_reference_point",
            "A reference point that is attached to a parent cannot be used in a "
            "geometric constraint; detach it first, or lock its position instead.",
        )
    remove_ids: list[uuid.UUID] = []
    if plan.mode != "direct" and remove_constraint_ids is not None:
        remove_ids = list(remove_constraint_ids)
    for cid in remove_ids:
        if cid not in graph.constraints:
            raise OperationRefused(
                "unknown_constraint", f"No constraint with id {cid} to replace."
            )
    scanned = remove_constraint_ids is not None or plan.conflicts_checked
    if plan.check_feasible and not _feasible_without(ctx, plan, remove_ids):
        conflicts: list[uuid.UUID] = []
        if plan.mode != "direct" and not scanned:
            found = find_conflicts(ctx, plan)
            if found is None and fail_closed:
                raise OperationRefused(
                    "conflict_scan_failed",
                    "The check for conflicting constraints failed, so the constraint was not "
                    "added (nothing changed). Inspect the plan's constraints with "
                    "list_constraints and retry, or add the constraint in the app.",
                )
            conflicts = [cid for cid in (found or []) if cid in graph.constraints]
            if conflicts:
                core = _minimal_conflict_core(ctx, plan)
                if core and _feasible_without(ctx, plan, core):
                    conflicts = core
            if not conflicts or not _feasible_without(ctx, plan, conflicts):
                conflicts = _blocking_constraints(ctx, plan)
        if not conflicts:
            raise OperationRefused("not_feasible", _NOT_FEASIBLE)
        if not replace_conflicting:
            raise ConstraintConflict(conflicts)
        remove_ids, scanned = conflicts, True
    if plan.mode != "direct" and not scanned:
        conflicts_found = find_conflicts(ctx, plan)
        if conflicts_found is None and fail_closed:
            raise OperationRefused(
                "conflict_scan_failed",
                "The check for conflicting constraints failed, so the constraint was not "
                "added (nothing changed). Inspect the plan's constraints with "
                "list_constraints and retry, or add the constraint in the app.",
            )
        if conflicts_found:
            core = _minimal_conflict_core(ctx, plan)
            if core and _feasible_without(ctx, plan, core):
                conflicts_found = core
            if not replace_conflicting:
                raise ConstraintConflict(conflicts_found)
            remove_ids = list(conflicts_found)
            for cid in remove_ids:
                if cid not in graph.constraints:
                    raise OperationRefused(
                        "unknown_constraint", f"No constraint with id {cid} to replace."
                    )

    from open_garden_planner.ui.constraint_solving import (
        compute_constraint_solve_moves,
        compute_edge_length_constraint_moves,
        constraint_reference_pins,
    )

    removals = [RemoveConstraintCommand(graph, graph.constraints[cid]) for cid in remove_ids]
    moves: list[Any] = list(plan.item_moves)
    vertex_moves: list[Any] = list(plan.vertex_moves)
    rotations: list[Any] = list(plan.item_rotations)
    plan_resizes: list[Any] = list(plan.plan_resizes)
    if plan.mode != "direct":
        trial_command = AddConstraintCommand(
            graph=graph,
            anchor_a=plan.anchor_a,
            anchor_b=plan.anchor_b,
            target_distance=plan.target,
            constraint_type=plan.constraint_type,
            anchor_c=plan.anchor_c,
            item_moves=list(plan.item_moves),
            item_rotations=list(plan.item_rotations),
            plan_resizes=list(plan.plan_resizes),
            target_x=plan.target_x,
            target_y=plan.target_y,
            vertex_moves=list(plan.vertex_moves),
        )
        for removal in removals:
            removal.execute()
        try:
            # CAD convention: A is constrained to B, so A moves and B stays. Asked
            # after the replaced constraints are gone (one of them may be A's lock).
            extra_pinned = (
                constraint_reference_pins(ctx.scene, plan.anchor_a, plan.anchor_b) or None
            )
            trial_command.execute()
            try:
                # #670 review P0: solve only the component the trial answered for.
                component = graph.get_connected_component(plan.anchor_a.item_id)
                if plan.mode == "edge_length":
                    solver_moves, solver_vertex_moves, solver_rotations = (
                        compute_edge_length_constraint_moves(view, trial_command)
                    )
                else:
                    solver_moves, solver_vertex_moves, solver_rotations = (
                        compute_constraint_solve_moves(
                            view,
                            extra_pinned=extra_pinned,
                            scope_ids=component,
                            require_converged=True,
                        )
                    )
                moves = _merge_item_moves(list(plan.item_moves), list(solver_moves))
                vertex_moves = _merge_vertex_moves(
                    list(plan.vertex_moves), list(solver_vertex_moves)
                )
                rotations = _merge_rotations(
                    list(plan.item_rotations), list(solver_rotations)
                )
                require_solver_moves_unlocked(
                    ctx,
                    moves,
                    vertex_moves,
                    [*plan_resizes, *rotations],
                )
            finally:
                trial_command.undo()
        finally:
            for removal in reversed(removals):
                removal.undo()
    else:
        require_solver_moves_unlocked(
            ctx,
            moves,
            vertex_moves,
            [*plan_resizes, *rotations],
        )

    command = AddConstraintCommand(
        graph=graph,
        anchor_a=plan.anchor_a,
        anchor_b=plan.anchor_b,
        target_distance=plan.target,
        constraint_type=plan.constraint_type,
        anchor_c=plan.anchor_c,
        item_moves=moves,
        item_rotations=rotations,
        plan_resizes=plan_resizes,
        target_x=plan.target_x,
        target_y=plan.target_y,
        vertex_moves=vertex_moves,
    )
    step: Command = (
        CompoundCommand(
            [*removals, command],
            description=command.description,
            english_description=command.english_description,
        )
        if removals else command
    )
    ctx.command_manager.execute(step)
    ctx.scene.update_dimension_lines()
    added_id = command.constraint_id
    assert added_id is not None
    constraint = graph.constraints[added_id]
    return {
        "action": "add_constraint",
        "undo_description": step.english_description,
        "constraint_id": str(constraint.constraint_id),
        "constraint_type": constraint.constraint_type.name,
        "anchor_a": _anchor_record(constraint.anchor_a),
        "anchor_b": _anchor_record(constraint.anchor_b),
        "anchor_c": _anchor_record(constraint.anchor_c),
        "value": float(constraint.target_distance),
        "moved_item_ids": _moved_ids(command),
        "removed_constraint_ids": [str(cid) for cid in remove_ids],
    }


def apply_constraint(
    ctx: OpContext,
    *,
    constraint_type: ConstraintType,
    a: AnchorPoint,
    b: AnchorPoint | None = None,
    c: AnchorPoint | None = None,
    value: float | None = None,
    replace_conflicting: bool = False,
    remove_constraint_ids: Sequence[uuid.UUID] | None = None,
    fail_closed: bool = True,
) -> dict[str, Any]:
    """Plan and commit one constraint from picked anchors: the body every GUI tool
    and the agent's ``add_constraint`` share (the agent passes ``fail_closed``)."""
    plan = plan_constraint(ctx, constraint_type, a, b, c, value=value)
    return commit_plan(ctx, plan, replace_conflicting=replace_conflicting,
                       remove_constraint_ids=remove_constraint_ids, fail_closed=fail_closed)


# --------------------------------------------------------------------------- resolving


def _scene_item(ctx: OpContext, item_id: Any, role: str) -> Any:
    """A garden item, an arc, a Bezier curve or a construction item by its id, as the
    anchor pickers reach it (an arc has CENTER and ENDPOINT 0/1; a Bezier curve has no
    anchors, only a FIXED lock)."""
    from open_garden_planner.ui.canvas.items import ArcItem, BezierItem, GardenItemMixin
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    if not isinstance(item_id, str):
        raise OperationRefused("invalid_id", f"{role} needs an object id string (list_objects).")
    try:
        uid = uuid.UUID(item_id)
    except ValueError:
        raise OperationRefused(
            "invalid_id", f"Not a valid object id for {role}: {item_id!r}."
        ) from None
    for item in ctx.scene.items():
        if getattr(item, "item_id", None) == uid and isinstance(
            item,
            (GardenItemMixin, ArcItem, BezierItem, ConstructionLineItem, ConstructionCircleItem),
        ):
            return item
    raise OperationRefused("unknown_item", f"No object with id {item_id} ({role}).")


def _require_selectable(item: Any, role: str) -> None:
    # The pickers skip what cannot be selected: items on hidden or locked layers.
    if not item.flags() & item.GraphicsItemFlag.ItemIsSelectable:
        raise OperationRefused(
            "not_selectable",
            f"The object of {role} is on a hidden or locked layer; unlock or show the "
            "layer first (set_layer_property).",
        )


def _parse_anchor_type(name: Any, role: str) -> AnchorType:
    try:
        return AnchorType[str(name)]
    except KeyError:
        raise OperationRefused(
            "unknown_anchor_type",
            f"Unknown anchor type for {role}: {name!r}. Use one of "
            f"{', '.join(t.name for t in AnchorType)}.",
        ) from None


def resolve_anchor(
    ctx: OpContext, item_id: Any, anchor_type: Any, anchor_index: Any, role: str
) -> AnchorPoint:
    """The live anchor an agent names. A polygon's or polyline's edge is found by
    its INDEX whatever EDGE_* kind is passed (the kind follows the edge's current
    direction, TD-007); the result carries the anchor actually bound."""
    from open_garden_planner.ui.canvas.items import ArcItem, BezierItem

    item = _scene_item(ctx, item_id, role)
    from open_garden_planner.ui.canvas.items.group_item import is_group_member

    if is_group_member(item):
        raise OperationRefused(
            "group_member",
            f"{item.item_id} is a member of a group; constraints cannot attach to a "
            "group member — address the group itself or ungroup it first.",
        )
    _require_selectable(item, role)
    kind = _parse_anchor_type(anchor_type, role)
    if isinstance(anchor_index, bool) or not isinstance(anchor_index, int):
        raise OperationRefused("invalid_index", f"{role}'s anchor index must be an integer.")
    if isinstance(item, (ArcItem, BezierItem)):
        # The constraint tools skip curves (``find_nearest_anchor``), and the solver,
        # the drag solve and the dimension lines do not map them: a constraint stored on
        # one would be neither drawn nor kept. Say so instead of naming a conflict.
        raise OperationRefused(
            "unknown_anchor",
            f"The object of {role} is a curve (arc or Bezier). An arc's CENTER and "
            "ENDPOINT anchors serve snapping and measuring, but constraints do not attach "
            "to a curve, as in the app's constraint tools; only a FIXED lock "
            "(lock_object_position) addresses it.",
        )
    anchors = get_anchor_points(item)
    if not anchors:
        # The constraint tools cannot pick a point on it either (a plant symbol): say so
        # instead of naming one missing anchor.
        raise OperationRefused(
            "unknown_anchor",
            f"The object of {role} has no anchors a constraint can attach to (list_anchors "
            "lists none for it); only a FIXED lock (lock_object_position) addresses it.",
        )
    for point in anchors:
        if point.anchor_index != anchor_index:
            continue
        if point.anchor_type == kind or (
            kind in EDGE_ANCHOR_TYPES and point.anchor_type in EDGE_ANCHOR_TYPES
            and is_vertex_deformable(item)
        ):
            return point
    raise OperationRefused(
        "unknown_anchor",
        f"The object of {role} has no {kind.name} anchor with index {anchor_index}; "
        "list_anchors lists its anchors.",
    )


def _constraint_type(name: Any) -> ConstraintType:
    try:
        kind = ConstraintType[str(name)]
    except KeyError:
        raise OperationRefused(
            "unknown_constraint_type",
            f"Unknown constraint type {name!r}. Use one of "
            f"{', '.join(sorted(t.name for t in CREATABLE_TYPES))}.",
        ) from None
    if kind in EXCLUDED_TYPES:
        raise OperationRefused("not_creatable", EXCLUDED_TYPES[kind])
    return kind


def _garden_item(ctx: OpContext, item_id: Any) -> Any:
    """An object that offers "Lock position": every ``PositionLockMixin`` item (garden
    items, and the arcs and Bezier curves that are not ``GardenItemMixin``)."""
    from open_garden_planner.ui.canvas.items.garden_item import PositionLockMixin

    if not isinstance(item_id, str):
        raise OperationRefused("invalid_id", "item_id needs an object id string (list_objects).")
    try:
        uid = uuid.UUID(item_id)
    except ValueError:
        raise OperationRefused("invalid_id", f"Not a valid object id: {item_id!r}.") from None
    for item in ctx.scene.items():
        if getattr(item, "item_id", None) == uid and isinstance(item, PositionLockMixin):
            return item
    _scene_item(ctx, item_id, "item_id")  # a construction item, or no item: its refusal
    raise OperationRefused(
        "not_lockable", "Construction geometry is always fixed; it cannot be locked."
    )


def _require_unlocked_layer(ctx: OpContext, item: Any) -> None:
    # Every write tool refuses an object on a locked layer (the GUI cannot select it).
    if item_is_locked(ctx, item):
        raise OperationRefused(
            "layer_locked",
            "The object is on a locked layer; unlock the layer first (set_layer_property).",
        )


def _require_lockable(ctx: OpContext, item: Any, role: str) -> None:
    """The ONE gate for locking an object's position, whichever way it is asked for:
    ``lock_object_position`` and ``add_constraint(FIXED)`` (package-2 review).

    A group member is refused as ``resolve_item`` refuses it for every other write (the GUI
    cannot select a lone member); then a locked layer (``layer_locked``) and a hidden one
    (``not_selectable``: the GUI cannot pick it).
    """
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    if isinstance(item.parentItem(), GroupItem):
        raise OperationRefused(
            "group_member",
            f"{item.item_id} is a member of a group; address the group itself (its own id) "
            "rather than an individual member.",
        )
    _require_unlocked_layer(ctx, item)
    _require_selectable(item, role)


def _parse_constraint_id(ctx: OpContext, text: Any) -> uuid.UUID:
    if not isinstance(text, str):
        raise OperationRefused("invalid_id", "A constraint id must be a string (list_constraints).")
    try:
        cid = uuid.UUID(text)
    except ValueError:
        raise OperationRefused(
            "invalid_id", f"Not a valid constraint id: {text!r}. Use list_constraints."
        ) from None
    if cid not in ctx.scene.constraint_graph.constraints:
        raise OperationRefused(
            "unknown_constraint", f"No constraint with id {text}. Use list_constraints."
        )
    return cid


# --------------------------------------------------------------------------- operations

_COMPASS = ("east", "north-east", "north", "north-west", "west", "south-west", "south",
            "south-east")


def _compass(dx: float, dy: float) -> str | None:
    """The scene direction (y north) from an object's centre to an anchor."""
    if math.hypot(dx, dy) < 1e-6:
        return None
    sector = round(math.degrees(math.atan2(dy, dx)) / 45.0) % 8
    return _COMPASS[sector]


@operation(domain="constraints", effect="read", gate="open")
def list_anchors(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Every anchor of one object, with its scene position and compass direction."""
    item = _scene_item(ctx, item_id, "item_id")
    anchors = get_anchor_points(item)
    centre = next((p.point for p in anchors if p.anchor_type == AnchorType.CENTER), None)
    if centre is None:
        centre = item.sceneBoundingRect().center()
    return {
        "item_id": item_id,
        "anchors": [
            {
                "anchor_type": p.anchor_type.name,
                "anchor_index": int(p.anchor_index),
                "x": float(p.point.x()),
                "y": float(p.point.y()),
                "compass": (
                    None if p.anchor_type == AnchorType.CENTER
                    else _compass(p.point.x() - centre.x(), p.point.y() - centre.y())
                ),
            }
            for p in anchors
        ],
    }


@operation(domain="constraints", effect="read", gate="open")
def list_constraints(ctx: OpContext, *, item_id: str | None = None) -> dict[str, Any]:
    """Every constraint (or every one on ``item_id``), in the plan's saved order."""
    from open_garden_planner.ui.canvas.geometry_inspect import constraint_record
    from open_garden_planner.ui.constraint_presentation import constraint_satisfied

    graph = ctx.scene.constraint_graph
    constraints: list[Constraint] = list(graph.constraints.values())
    if item_id is not None:
        uid = _scene_item(ctx, item_id, "item_id").item_id
        constraints = [
            c for c in constraints
            if uid in {c.anchor_a.item_id, c.anchor_b.item_id,
                       c.anchor_c.item_id if c.anchor_c is not None else None}
        ]
    return {
        "constraints": [
            {**constraint_record(c), "satisfied": bool(constraint_satisfied(ctx.scene, c))}
            for c in constraints
        ],
    }


@operation(domain="constraints", effect="plan_write", gate="write_token")
def add_constraint(
    ctx: OpContext,
    *,
    constraint_type: str,
    a_item_id: str,
    a_anchor_type: str = "CENTER",
    a_anchor_index: int = 0,
    b_item_id: str | None = None,
    b_anchor_type: str = "CENTER",
    b_anchor_index: int = 0,
    c_item_id: str | None = None,
    c_anchor_type: str = "CENTER",
    c_anchor_index: int = 0,
    value: float | None = None,
    replace_conflicting: bool = False,
) -> dict[str, Any]:
    """Create one constraint as the type's GUI tool does: one undo step (#819)."""
    kind = _constraint_type(constraint_type)
    if not isinstance(replace_conflicting, bool):
        raise OperationRefused("invalid_flag", "replace_conflicting must be true or false.")
    if kind == _CT.FIXED:
        if str(a_anchor_type) != "CENTER" or a_anchor_index != 0:
            raise OperationRefused(
                "wrong_anchors", "FIXED takes the object itself: anchor a CENTER, index 0."
            )
        item = _garden_item(ctx, a_item_id)
        _require_lockable(ctx, item, "a")
        a = AnchorPoint(point=item.pos(), anchor_type=AnchorType.CENTER, item=item)
    else:
        a = resolve_anchor(ctx, a_item_id, a_anchor_type, a_anchor_index, "a")
    b = (resolve_anchor(ctx, b_item_id, b_anchor_type, b_anchor_index, "b")
         if b_item_id is not None else None)
    c = (resolve_anchor(ctx, c_item_id, c_anchor_type, c_anchor_index, "c")
         if c_item_id is not None else None)
    # An agent has no dialog to fall back on: a failed conflict scan refuses.
    return apply_constraint(ctx, constraint_type=kind, a=a, b=b, c=c, value=value,
                            replace_conflicting=replace_conflicting, fail_closed=True)


@operation(domain="constraints", effect="plan_write", gate="write_token")
def edit_constraint_value(ctx: OpContext, *, constraint_id: str, value: float) -> dict[str, Any]:
    """Change a DISTANCE, EDGE_LENGTH (polygon/polyline), HORIZONTAL_DISTANCE or
    VERTICAL_DISTANCE target with its solver moves: one ``EditConstraintDistanceCommand``.

    The body of a dimension's double-click (``CanvasView._edit_constraint_distance``,
    which keeps its dialog). Like it, no conflict scan runs.
    """
    from open_garden_planner.core.commands import EditConstraintDistanceCommand
    from open_garden_planner.ui.constraint_solving import (
        compute_constraint_solve_moves,
        constraint_reference_pins,
        find_any_item,
    )

    view = ctx.view
    graph = ctx.scene.constraint_graph
    cid = _parse_constraint_id(ctx, constraint_id)
    constraint = graph.constraints[cid]
    if constraint.constraint_type == _CT.EDGE_LENGTH:
        # A rigid shape cannot change its own edge length through the positional
        # solver (round-4 review P0); a rectangle is resized instead.
        item: Any = find_any_item(ctx.scene, constraint.anchor_a.item_id)
        if item is None or not is_vertex_deformable(item):
            raise OperationRefused(
                "rigid_edge_length",
                "This edge length belongs to a rigid shape. Remove the constraint and "
                "resize the shape instead (resize_object).",
            )
    if constraint.constraint_type not in EDITABLE_TYPES:
        raise OperationRefused(
            "not_editable",
            f"A {constraint.constraint_type.name} constraint has no editable value; only "
            "DISTANCE, EDGE_LENGTH, HORIZONTAL_DISTANCE and VERTICAL_DISTANCE do. Remove "
            "it and add a new one instead.",
        )
    new_value = _length_value(value, constraint.constraint_type)
    old_value = constraint.target_distance
    if abs(new_value - old_value) <= EDIT_EPSILON_CM:
        raise OperationRefused(
            "unchanged", "The constraint already has that value; nothing to change."
        )
    # #670 round-3 P1: scope the solve to the edited constraint's component and use
    # the ONE pin rule.
    extra_pinned = (
        constraint_reference_pins(ctx.scene, constraint.anchor_a, constraint.anchor_b) or None
    )
    scope_ids = graph.get_connected_component(constraint.anchor_a.item_id)
    constraint.target_distance = new_value
    try:
        item_moves, vertex_moves, rotations = compute_constraint_solve_moves(
            view, extra_pinned=extra_pinned, scope_ids=scope_ids, require_converged=True
        )
    finally:
        constraint.target_distance = old_value  # the command sets it
    require_solver_moves_unlocked(ctx, item_moves, vertex_moves, rotations)
    command = EditConstraintDistanceCommand(
        graph=graph,
        constraint_id=cid,
        old_distance=old_value,
        new_distance=new_value,
        item_moves=item_moves,
        vertex_moves=vertex_moves,
        rotations=rotations,
    )
    ctx.command_manager.execute(command)
    moved = {getattr(item, "item_id", None) for item, *_rest in item_moves}
    moved |= {getattr(item, "item_id", None) for item, *_rest in vertex_moves}
    moved |= {getattr(item, "item_id", None) for item, *_rest in rotations}
    return {
        "action": "edit_constraint_value",
        "undo_description": command.english_description,
        "constraint_id": str(cid),
        "constraint_type": constraint.constraint_type.name,
        "value": float(new_value),
        "moved_item_ids": sorted(str(uid) for uid in moved if uid is not None),
    }


@operation(domain="constraints", effect="plan_write", gate="write_token")
def remove_constraints(
    ctx: OpContext, *, constraint_ids: list[str] | None = None, all: bool = False
) -> dict[str, Any]:
    """Remove the named constraints, or every one, as ONE undo step (#819).

    The Constraints panel's row delete and "delete all" run this body; before #819
    "delete all" pushed one undo step per constraint.
    """
    from open_garden_planner.core.commands import CompoundCommand, RemoveConstraintCommand

    graph = ctx.scene.constraint_graph
    if not isinstance(all, bool):
        raise OperationRefused("invalid_flag", "all must be true or false.")
    if all and constraint_ids is not None:
        raise OperationRefused(
            "ambiguous", "Pass either constraint_ids or all=true, not both."
        )
    if all:
        ids = list(graph.constraints)
        if not ids:
            raise OperationRefused("no_constraints", "The plan has no constraints to remove.")
    else:
        if not isinstance(constraint_ids, list) or not constraint_ids:
            raise OperationRefused(
                "nothing_selected",
                "Name the constraints to remove in constraint_ids (list_constraints), or "
                "pass all=true.",
            )
        ids = [_parse_constraint_id(ctx, text) for text in constraint_ids]
        if len(set(ids)) != len(ids):
            raise OperationRefused("repeated_id", "A constraint id is listed twice.")
        order = list(graph.constraints)
        ids.sort(key=order.index)
    commands: list[Command] = [RemoveConstraintCommand(graph, graph.constraints[cid]) for cid in ids]
    step = commands[0] if len(commands) == 1 else CompoundCommand(commands)
    ctx.command_manager.execute(step)
    ctx.scene.update_dimension_lines()
    return {
        "action": "remove_constraints",
        "undo_description": step.english_description,
        "removed_constraint_ids": [str(cid) for cid in ids],
    }


def lock_item(
    ctx: OpContext,
    *,
    item: Any,
    remove_constraint_ids: Sequence[uuid.UUID] | None = None,
    fail_closed: bool = True,
) -> dict[str, Any]:
    """Pin ``item`` where it is (a FIXED constraint): the menu entry and the agent.

    ``fail_closed`` defaults to ``True`` so both the menu and the agent refuse
    when the conflict scan raises (#1127).
    """
    plan = _plan_fixed(ctx, item)
    result = commit_plan(
        ctx, plan, remove_constraint_ids=remove_constraint_ids, fail_closed=fail_closed
    )
    refresh = getattr(item, "refresh_lock_badge", None)
    if callable(refresh):
        refresh()
    return {
        "action": "lock_object_position",
        "undo_description": result["undo_description"],
        "item_id": str(item.item_id),
        "constraint_id": result["constraint_id"],
    }


@operation(domain="constraints", effect="plan_write", gate="write_token")
def lock_object_position(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Lock an object's position: a FIXED constraint, one undo step (the menu entry)."""
    item = _garden_item(ctx, item_id)
    _require_lockable(ctx, item, "item_id")
    return lock_item(ctx, item=item, fail_closed=True)


@operation(domain="constraints", effect="plan_write", gate="write_token")
def unlock_object_position(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Unlock an object's position: its FIXED constraint removed, one undo step."""
    from open_garden_planner.core.commands import RemoveConstraintCommand

    item = _garden_item(ctx, item_id)
    _require_unlocked_layer(ctx, item)
    graph = ctx.scene.constraint_graph
    target = next((c for c in graph.constraints.values()
                   if c.constraint_type == _CT.FIXED and c.anchor_a.item_id == item.item_id),
                  None)
    if target is None:
        raise OperationRefused(
            "not_locked", "The object's position is not locked; nothing to change."
        )
    command = RemoveConstraintCommand(graph, target)
    ctx.command_manager.execute(command)
    ctx.scene.update_dimension_lines()
    refresh = getattr(item, "refresh_lock_badge", None)
    if callable(refresh):
        refresh()
    return {
        "action": "unlock_object_position",
        "undo_description": command.english_description,
        "item_id": item_id,
        "constraint_id": str(target.constraint_id),
    }
