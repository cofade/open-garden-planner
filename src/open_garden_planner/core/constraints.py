"""Distance and alignment constraint data model and solver for CAD precision.

Provides a constraint graph and iterative Gauss-Seidel relaxation solver
that resolves distance and alignment constraints between object anchor points.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any
from uuid import UUID, uuid4

from open_garden_planner.core.measure_snapper import EDGE_ANCHOR_TYPES, AnchorType

_log = logging.getLogger(__name__)


class ConstraintType(Enum):
    """Type of constraint between two anchor points."""

    DISTANCE = auto()  # Fixed distance between anchors
    EDGE_LENGTH = auto()  # Fixed length of a specific edge/segment
    HORIZONTAL = auto()  # Same Y coordinate (horizontal alignment)
    VERTICAL = auto()  # Same X coordinate (vertical alignment)
    ANGLE = auto()  # Fixed angle at vertex B between rays BA and BC (degrees)
    SYMMETRY_HORIZONTAL = (
        auto()
    )  # Mirror A and B across a horizontal axis (y = target_distance)
    SYMMETRY_VERTICAL = (
        auto()
    )  # Mirror A and B across a vertical axis (x = target_distance)
    COINCIDENT = auto()  # Force two anchor points to the same position (distance = 0)
    PARALLEL = auto()  # Keep two edges parallel (item B at target rotation angle)
    PERPENDICULAR = auto()  # Keep two edges at 90° (item B perpendicular to edge A)
    EQUAL = auto()  # Equal size (radius, width, or height)
    FIXED = auto()  # Pin item to current position (block/fix in place)
    HORIZONTAL_DISTANCE = (
        auto()
    )  # Fixed horizontal (X-axis) distance between two anchors
    VERTICAL_DISTANCE = auto()  # Fixed vertical (Y-axis) distance between two anchors
    POINT_ON_EDGE = auto()  # Constrain point A to lie on infinite line through B–C
    POINT_ON_CIRCLE = (
        auto()
    )  # Constrain point A to lie on circle centred at B with radius = target_distance
    TANGENT = auto()  # Edge A–C tangent to circle B at contact A: the edge
    # (anchor_a→anchor_c) is perpendicular to the radius (anchor_b−anchor_a),
    # residual (C−v1)·(v0−v1) = 0. Pair with POINT_ON_CIRCLE (non-degenerate)
    # to weld the contact AND hold tangency. target_distance = radius (display
    # only; the residual ignores it).


class ConstraintStatus(Enum):
    """Status of a constraint after solving."""

    SATISFIED = auto()
    UNSATISFIED = auto()
    OVER_CONSTRAINED = auto()


#: The precision the Constraints panel reports COINCIDENT and the three incidence
#: types at, in cm (1 mm).  A constraint accepted by the application path must
#: reach this, or the panel immediately shows the row red (#670 cause 4).  The
#: remaining types keep their own (coarser) display thresholds.
DISPLAY_TOLERANCE_CM = 0.1

#: What a *committed* solve aims for, in cm.  Comfortably inside
#: ``DISPLAY_TOLERANCE_CM`` so rounding cannot flip a satisfied row to violated.
#: Live drags keep the coarser cm-scale tolerance: they run per mouse frame and
#: a sub-millimetre chase is invisible while the cursor is moving.
APPLY_TOLERANCE_CM = 0.05

#: The solver's noise floor, in cm: a solved item or vertex delta not larger than this
#: on either axis is not reported (``solve`` / ``solve_anchored``). It is the only
#: correction an agent's constrained edit does not apply (#825: its solve-move list
#: drops nothing above it, the GUI's drops what is under 0.01 cm).
SOLVER_NOISE_FLOOR_CM = 1e-6
#: Rotation deltas below this many degrees are solver noise and are not reported.
SOLVER_NOISE_FLOOR_DEG = 1e-6

#: Incidence constraints are those whose residual is a distance from a line,
#: a circle, or a tangency condition rather than a plain anchor-to-anchor gap.
INCIDENCE_TYPES = frozenset(
    {
        ConstraintType.POINT_ON_EDGE,
        ConstraintType.POINT_ON_CIRCLE,
        ConstraintType.TANGENT,
    }
)

#: The weight of an angle residual: 100 per RADIAN, for every angular relation
#: (ANGLE, PARALLEL, PERPENDICULAR). One unit serves the solver, the conflict scan
#: and the Constraints panel (``ui.constraint_presentation``) so the three cannot
#: drift apart (#1127, #1317).
ANGLE_RESIDUAL_SCALE = 100.0


def angle_error_radians(
    ba_x: float,
    ba_y: float,
    bc_x: float,
    bc_y: float,
    target_deg: float,
) -> float | None:
    """Signed ANGLE residual in radians (``acos(cos) - target``), or None if collapsed."""
    ba_len = math.hypot(ba_x, ba_y)
    bc_len = math.hypot(bc_x, bc_y)
    if ba_len < 1e-6 or bc_len < 1e-6:
        return None
    cos_val = (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len)
    cos_val = max(-1.0, min(1.0, cos_val))
    return math.acos(cos_val) - math.radians(target_deg)


def wrap_parallel_radians(angle: float) -> float:
    """Wrap an edge-angle difference to the parallel class, ``[-pi/2, pi/2)``."""
    return (angle + math.pi / 2.0) % math.pi - math.pi / 2.0


def orientation_error_radians(
    constraint_type: ConstraintType,
    angle_a_rad: float,
    angle_b_rad: float,
) -> float:
    """Signed PARALLEL/PERPENDICULAR residual in radians, modulo pi.

    Zero when the two edge directions are parallel (or perpendicular, for
    PERPENDICULAR); a small positive value means edge A must turn clockwise
    (positive Qt rotation) to match edge B's class.
    """
    difference = angle_a_rad - angle_b_rad
    if constraint_type == ConstraintType.PERPENDICULAR:
        difference -= math.pi / 2.0
    return wrap_parallel_radians(difference)


def _deform_active_items(
    constraints: Iterable[Constraint],
    deformable_items: set[UUID] | None,
    deformable_vertices: dict[UUID, list[tuple[float, float]]] | None,
) -> set[UUID]:
    """Polygon/polyline items that deform per-vertex in this solve.

    Per-vertex deformation is reserved for INTRA-object constraints on a
    vertex-deformable item (#1317). An item with only inter-object constraints
    stays rigid: those constraints move it by a rigid pose (translation and,
    when needed, rotation) and never shear its vertices. An item that also
    carries an intra-object constraint stays deformable, so adding or editing
    its ``EDGE_LENGTH``/``ANGLE`` works alongside its inter-object constraints
    (#1317 senior review SR-003).
    """
    if not deformable_items or not deformable_vertices:
        return set()
    with_intra: set[UUID] = set()
    for constraint in constraints:
        ids = {constraint.anchor_a.item_id, constraint.anchor_b.item_id}
        if constraint.anchor_c is not None:
            ids.add(constraint.anchor_c.item_id)
        if len(ids) == 1:
            with_intra.update(ids)
    return {
        uid
        for uid in deformable_items
        if uid in deformable_vertices and uid in with_intra
    }


def incidence_error(
    constraint_type: ConstraintType,
    point_a: tuple[float, float],
    point_b: tuple[float, float],
    point_c: tuple[float, float] | None,
    target_distance: float,
) -> float | None:
    """Residual of an incidence constraint in cm; 0.0 means satisfied.

    One implementation for the solver, the conflict scan and the Constraints
    panel (#669 / #670).  The panel used to fall through to a plain
    anchor-to-anchor distance for these types, so a correctly placed
    ``POINT_ON_EDGE`` compared the point with the edge's *first endpoint* and
    was painted red.

    Returns ``None`` when the type is not an incidence type, or when the
    geometry it needs (``point_c`` for the line-based types) is missing.

    The definitions match what ``solve_anchored`` enforces:

    * POINT_ON_EDGE — perpendicular distance from A to the infinite line B→C;
    * POINT_ON_CIRCLE — ``|dist(A, B) - radius|`` (``target_distance`` is the radius);
    * TANGENT — the radius B−A projected onto the unit edge direction A→C.
    """
    if constraint_type == ConstraintType.POINT_ON_CIRCLE:
        ax, ay = point_a
        bx, by = point_b
        distance = math.hypot(ax - bx, ay - by)
        return abs(distance - target_distance)
    if point_c is None:
        return None
    if constraint_type == ConstraintType.POINT_ON_EDGE:
        ax, ay = point_a
        bx, by = point_b
        cx, cy = point_c
        edge_x, edge_y = cx - bx, cy - by
        line_length = math.hypot(edge_x, edge_y)
        if line_length < 1e-9:
            return None
        # Perpendicular distance: 2 * triangle area / base length.
        return abs(edge_x * (ay - by) - edge_y * (ax - bx)) / line_length
    if constraint_type == ConstraintType.TANGENT:
        ax, ay = point_a
        bx, by = point_b
        cx, cy = point_c
        edge_x, edge_y = cx - ax, cy - ay
        edge_length = math.hypot(edge_x, edge_y)
        if edge_length < 1e-9:
            return None
        return abs(((bx - ax) * edge_x + (by - ay) * edge_y) / edge_length)
    return None


def constraint_scalar_residual(
    constraint: Constraint,
    anchor_point: Callable[[AnchorRef], tuple[float, float] | None],
    *,
    edge_angle_rad: Callable[[AnchorRef], float | None] | None = None,
    anchor_size: Callable[[AnchorRef], float | None] | None = None,
) -> float | None:
    """One non-negative residual for any constraint type, in solver units.

    Positional residuals are centimetres, ANGLE and PARALLEL/PERPENDICULAR are
    radians times :data:`ANGLE_RESIDUAL_SCALE` (100), EQUAL is centimetres. This
    is the shared measure behind the solver's convergence checks, the conflict
    reconstruction and the Constraints panel presentation (``#1317``). Returns
    ``None`` when an anchor or required geometry cannot be resolved; a collapsed
    ANGLE ray returns ``1e6`` (never feasible, #1127).
    """
    kind = constraint.constraint_type
    if kind == ConstraintType.FIXED:
        return None
    pa = anchor_point(constraint.anchor_a)
    if pa is None:
        return None
    ax, ay = pa
    pb = anchor_point(constraint.anchor_b)
    if pb is None:
        return None
    bx, by = pb

    if kind in (ConstraintType.DISTANCE, ConstraintType.EDGE_LENGTH):
        return abs(math.hypot(ax - bx, ay - by) - constraint.target_distance)
    if kind == ConstraintType.HORIZONTAL:
        return abs(by - ay)
    if kind == ConstraintType.VERTICAL:
        return abs(bx - ax)
    if kind == ConstraintType.HORIZONTAL_DISTANCE:
        return abs(abs(bx - ax) - constraint.target_distance)
    if kind == ConstraintType.VERTICAL_DISTANCE:
        return abs(abs(by - ay) - constraint.target_distance)
    if kind == ConstraintType.COINCIDENT:
        return math.hypot(ax - bx, ay - by)
    if kind == ConstraintType.SYMMETRY_HORIZONTAL:
        axis_y = constraint.target_distance
        return math.hypot(bx - ax, (ay + by) - 2.0 * axis_y)
    if kind == ConstraintType.SYMMETRY_VERTICAL:
        axis_x = constraint.target_distance
        return math.hypot(by - ay, (ax + bx) - 2.0 * axis_x)
    if kind in INCIDENCE_TYPES:
        pc: tuple[float, float] | None = None
        if constraint.anchor_c is not None:
            pc = anchor_point(constraint.anchor_c)
            if pc is None:
                return None
        return incidence_error(
            kind, (ax, ay), (bx, by), pc, constraint.target_distance
        )
    if kind == ConstraintType.ANGLE:
        if constraint.anchor_c is None:
            return None
        pc = anchor_point(constraint.anchor_c)
        if pc is None:
            return None
        error = angle_error_radians(
            ax - bx, ay - by, pc[0] - bx, pc[1] - by, constraint.target_distance
        )
        return 1e6 if error is None else abs(error) * ANGLE_RESIDUAL_SCALE
    if kind in (ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR):
        if edge_angle_rad is None:
            return None
        angle_a = edge_angle_rad(constraint.anchor_a)
        angle_b = edge_angle_rad(constraint.anchor_b)
        if angle_a is None or angle_b is None:
            return None
        return abs(
            orientation_error_radians(kind, angle_a, angle_b)
        ) * ANGLE_RESIDUAL_SCALE
    if kind == ConstraintType.EQUAL:
        if anchor_size is None:
            return None
        size_a = anchor_size(constraint.anchor_a)
        size_b = anchor_size(constraint.anchor_b)
        if size_a is None or size_b is None:
            return None
        return abs(size_a - size_b)
    return None


def _static_self_residual(
    constraint: Constraint,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float | None,
    cy: float | None,
) -> float | None:
    """Residual of a self-constraint the positional solver cannot move.

    Used for a self-constraint on a rigid item (a rectangle/circle's own edge
    length, coincidence, symmetry...).  The solver must not translate the item to
    "fix" it — both anchors move together — but the residual still has to count
    towards convergence so ``validate_constraint()`` can refuse it and the
    conflict dialog still appears.  The angle branch uses the shared
    :func:`angle_error_radians` definition (#1317); orientation and EQUAL need
    edge/size geometry and are measured by the solver's state-aware residual.
    """
    kind = constraint.constraint_type
    if kind == ConstraintType.ANGLE:
        if cx is None or cy is None:
            return None
        error = angle_error_radians(ax - bx, ay - by, cx - bx, cy - by, constraint.target_distance)
        return 1e6 if error is None else abs(error) * ANGLE_RESIDUAL_SCALE
    points = {
        "a": (ax, ay),
        "b": (bx, by),
    }
    if cx is not None and cy is not None:
        points["c"] = (cx, cy)
    return constraint_scalar_residual(
        constraint,
        lambda ref: (
            points["a"]
            if ref is constraint.anchor_a
            else points["b"]
            if ref is constraint.anchor_b
            else points.get("c")
        ),
    )


@dataclass
class AnchorRef:
    """Reference to an anchor point on a specific item.

    Identifies a particular anchor on a garden item by its UUID,
    anchor type, and index. The index distinguishes same-type anchors
    (e.g. vertex 0 vs vertex 3 on a polygon, both AnchorType.CORNER).
    The actual scene position is resolved at solve time.
    """

    item_id: UUID
    anchor_type: AnchorType
    anchor_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "item_id": str(self.item_id),
            "anchor_type": self.anchor_type.name,
            "anchor_index": self.anchor_index,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnchorRef:
        """Deserialize from dictionary."""
        return cls(
            item_id=UUID(data["item_id"]),
            anchor_type=AnchorType[data["anchor_type"]],
            anchor_index=data.get("anchor_index", 0),
        )


@dataclass
class Constraint:
    """A constraint between two or three anchor points.

    For DISTANCE constraints, specifies that the distance between anchor_a
    and anchor_b should equal target_distance (in scene units / cm).
    For HORIZONTAL/VERTICAL constraints, the anchors share the same Y/X
    coordinate respectively; target_distance is unused (stored as 0.0).
    For ANGLE constraints, specifies that the angle A-B-C (where B=anchor_b
    is the vertex) should equal target_distance (in degrees). anchor_c is
    the third anchor point.
    """

    constraint_id: UUID
    anchor_a: AnchorRef
    anchor_b: AnchorRef
    target_distance: float
    visible: bool = True
    constraint_type: ConstraintType = field(
        default_factory=lambda: ConstraintType.DISTANCE
    )
    anchor_c: AnchorRef | None = None  # Third anchor for ANGLE constraints
    target_x: float | None = (
        None  # For FIXED constraint: pinned X position (scene units)
    )
    target_y: float | None = (
        None  # For FIXED constraint: pinned Y position (scene units)
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        d: dict[str, Any] = {
            "constraint_id": str(self.constraint_id),
            "anchor_a": self.anchor_a.to_dict(),
            "anchor_b": self.anchor_b.to_dict(),
            "target_distance": self.target_distance,
            "visible": self.visible,
            "constraint_type": self.constraint_type.name,
        }
        if self.anchor_c is not None:
            d["anchor_c"] = self.anchor_c.to_dict()
        if self.target_x is not None:
            d["target_x"] = self.target_x
        if self.target_y is not None:
            d["target_y"] = self.target_y
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Constraint:
        """Deserialize from dictionary."""
        anchor_c_data = data.get("anchor_c")
        return cls(
            constraint_id=UUID(data["constraint_id"]),
            anchor_a=AnchorRef.from_dict(data["anchor_a"]),
            anchor_b=AnchorRef.from_dict(data["anchor_b"]),
            target_distance=data["target_distance"],
            visible=data.get("visible", True),
            constraint_type=ConstraintType[data.get("constraint_type", "DISTANCE")],
            anchor_c=AnchorRef.from_dict(anchor_c_data) if anchor_c_data else None,
            target_x=data.get("target_x"),
            target_y=data.get("target_y"),
        )


@dataclass
class SolverResult:
    """Result of constraint solving."""

    converged: bool
    iterations_used: int
    max_error: float
    item_deltas: dict[UUID, tuple[float, float]]
    over_constrained_items: set[UUID] = field(default_factory=set)
    item_rotation_deltas: dict[UUID, float] = field(default_factory=dict)
    vertex_deltas: dict[tuple[UUID, int], tuple[float, float]] = field(
        default_factory=dict
    )


class ConstraintGraph:
    """Graph of distance constraints between item anchors.

    Provides adjacency lookup, connected component detection via BFS,
    and an iterative Gauss-Seidel relaxation solver.
    """

    def __init__(self) -> None:
        self._constraints: dict[UUID, Constraint] = {}
        # Adjacency: item_id -> set of constraint_ids involving that item
        self._adjacency: dict[UUID, set[UUID]] = {}

    @property
    def constraints(self) -> dict[UUID, Constraint]:
        """All constraints indexed by constraint_id."""
        return self._constraints

    def fixed_item_ids(self) -> set[UUID]:
        """Item ids carrying a FIXED constraint — the lock-badge refresh index (#592).

        ``CanvasScene.update_dimension_lines`` used to call ``refresh_lock_badge``
        on EVERY item after every command; each call walked this whole dict. With
        the set, only items whose badge can be on (fixed now, or showing a badge
        that must be cleared) are refreshed. The scan is O(constraints), not
        O(items x constraints).
        """
        return {
            constraint.anchor_a.item_id
            for constraint in self._constraints.values()
            if constraint.constraint_type == ConstraintType.FIXED
        }

    def has_rotation_constraint(self, item_id: UUID) -> bool:
        """Return True if *item_id* participates in any PARALLEL or PERPENDICULAR constraint."""
        rotation_types = {ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR}
        for cid in self._adjacency.get(item_id, set()):
            c = self._constraints.get(cid)
            if c and c.constraint_type in rotation_types:
                return True
        return False

    def has_interobject_rotation_constraint(self, item_id: UUID) -> bool:
        """Return True if *item_id* has a PARALLEL or PERPENDICULAR constraint
        with at least one anchor on a *different* item.

        Intra-object constraints (both anchors on the same polygon) are excluded:
        rotating the polygon as a whole preserves its internal angles.
        """
        rotation_types = {ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR}
        for cid in self._adjacency.get(item_id, set()):
            c = self._constraints.get(cid)
            if (c and c.constraint_type in rotation_types
                    and c.anchor_a.item_id != c.anchor_b.item_id):
                return True
        return False

    def add_constraint(
        self,
        anchor_a: AnchorRef,
        anchor_b: AnchorRef,
        target_distance: float,
        visible: bool = True,
        constraint_id: UUID | None = None,
        constraint_type: ConstraintType = ConstraintType.DISTANCE,
        anchor_c: AnchorRef | None = None,
        target_x: float | None = None,
        target_y: float | None = None,
        index: int | None = None,
    ) -> Constraint:
        """Add a constraint between two or three anchors.

        Args:
            anchor_a: First anchor reference.
            anchor_b: Second anchor reference (vertex for ANGLE constraints).
            target_distance: Desired distance in cm, or angle in degrees for ANGLE.
                Ignored for HORIZONTAL/VERTICAL constraints (pass 0.0).
            visible: Whether the constraint annotation is visible.
            constraint_id: Optional pre-set ID (for deserialization).
            constraint_type: Type of constraint.
            anchor_c: Third anchor for ANGLE constraints (point C in A-B-C).
            target_x: For FIXED constraints, the pinned X position in scene units.
            target_y: For FIXED constraints, the pinned Y position in scene units.
            index: Where to insert it in the graph's order (the saved order); the
                end when ``None``. An undone removal puts the constraint back where
                it was, so one undo restores the saved file exactly (#819).

        Returns:
            The created Constraint.
        """
        cid = constraint_id or uuid4()
        constraint = Constraint(
            constraint_id=cid,
            anchor_a=anchor_a,
            anchor_b=anchor_b,
            target_distance=target_distance,
            visible=visible,
            constraint_type=constraint_type,
            anchor_c=anchor_c,
            target_x=target_x,
            target_y=target_y,
        )
        self._constraints[cid] = constraint
        if index is not None and index < len(self._constraints) - 1:
            # Reorder in place: callers may hold the ``constraints`` dict itself.
            ordered = list(self._constraints.items())
            ordered.insert(index, ordered.pop())
            self._constraints.clear()
            self._constraints.update(ordered)

        # Update adjacency for all involved items
        item_a = anchor_a.item_id
        item_b = anchor_b.item_id
        self._adjacency.setdefault(item_a, set()).add(cid)
        self._adjacency.setdefault(item_b, set()).add(cid)
        if anchor_c is not None:
            self._adjacency.setdefault(anchor_c.item_id, set()).add(cid)

        return constraint

    def remove_constraint(self, constraint_id: UUID) -> None:
        """Remove a constraint by ID."""
        constraint = self._constraints.pop(constraint_id, None)
        if constraint is None:
            return

        # Clean up adjacency for all involved items
        item_ids = [constraint.anchor_a.item_id, constraint.anchor_b.item_id]
        if constraint.anchor_c is not None:
            item_ids.append(constraint.anchor_c.item_id)
        for item_id in item_ids:
            adj = self._adjacency.get(item_id)
            if adj is not None:
                adj.discard(constraint_id)
                if not adj:
                    del self._adjacency[item_id]

    def remove_item_constraints(self, item_id: UUID) -> list[UUID]:
        """Remove all constraints involving an item.

        Args:
            item_id: The item whose constraints should be removed.

        Returns:
            List of removed constraint IDs.
        """
        constraint_ids = list(self._adjacency.get(item_id, set()))
        for cid in constraint_ids:
            self.remove_constraint(cid)
        return constraint_ids

    def shift_vertex_indices(
        self,
        item_id: UUID,
        threshold: int,
        delta: int,
    ) -> None:
        """Shift vertex AND edge anchor indices on ``item_id`` after a topology edit.

        Insert at position p → call with ``threshold=p, delta=+1`` so any
        existing anchor at index ``>= p`` shifts up by 1.
        Delete at position p → call with ``threshold=p+1, delta=-1`` (callers
        must first remove constraints on the removed vertex via
        :py:meth:`remove_vertex_constraints` and on the two vanishing edges via
        :py:meth:`drop_edge_constraints`).

        ``EDGE_*`` anchors are indexed for polygons/polylines and are renumbered
        by the same insert/delete, so they shift with the vertices — leaving
        them alone silently attached a constraint to a different edge
        (round-3 review P1).
        """
        if delta == 0:
            return
        indexed = {AnchorType.CORNER, AnchorType.ENDPOINT, *EDGE_ANCHOR_TYPES}
        for cid in self._adjacency.get(item_id, set()):
            c = self._constraints.get(cid)
            if c is None:
                continue
            for anchor in (c.anchor_a, c.anchor_b, c.anchor_c):
                if anchor is None or anchor.item_id != item_id:
                    continue
                if anchor.anchor_type not in indexed:
                    continue
                if anchor.anchor_index >= threshold:
                    anchor.anchor_index += delta

    def drop_edge_constraints(
        self, item_id: UUID, edge_indices: set[int]
    ) -> list[UUID]:
        """Remove constraints anchored to one of *edge_indices* on ``item_id``.

        A vertex insert splits an edge and a vertex delete removes two edges;
        the stored reference named an edge that no longer exists as one edge, so
        it is dropped rather than silently retargeted to one of the halves.
        """
        if not edge_indices:
            return []
        removed: list[UUID] = []
        for cid in list(self._adjacency.get(item_id, set())):
            c = self._constraints.get(cid)
            if c is None:
                continue
            for anchor in (c.anchor_a, c.anchor_b, c.anchor_c):
                if (
                    anchor is not None
                    and anchor.item_id == item_id
                    and anchor.anchor_type in EDGE_ANCHOR_TYPES
                    and anchor.anchor_index in edge_indices
                ):
                    self.remove_constraint(cid)
                    removed.append(cid)
                    break
        return removed

    def apply_vertex_insert(
        self,
        item_id: UUID,
        insert_index: int,
        *,
        closed: bool,
        vertex_count_before: int,
    ) -> None:
        """Renumber indexed anchors after a vertex is inserted at *insert_index*.

        Shared by the interactive edit, the undo/redo commands and the Agent API
        so one invariant serves every path (round-4 review P1).  The edge the
        insert splits is dropped; every later indexed anchor shifts up by one.
        """
        if insert_index == 0:
            split_edge = max(0, vertex_count_before - 1) if closed else None
        else:
            split_edge = insert_index - 1
        if split_edge is not None:
            self.drop_edge_constraints(item_id, {split_edge})
        self.shift_vertex_indices(item_id, insert_index, +1)

    def apply_vertex_delete(
        self,
        item_id: UUID,
        deleted_index: int,
        *,
        closed: bool,
        vertex_count_before: int,
    ) -> None:
        """Renumber indexed anchors after vertex *deleted_index* is removed.

        The vertex's own constraints and the two edges that vanish are dropped;
        every later indexed anchor shifts down by one.
        """
        self.remove_vertex_constraints(item_id, deleted_index)
        edge_count = vertex_count_before if closed else max(
            0, vertex_count_before - 1
        )
        drop: set[int] = set()
        previous_edge = (
            (deleted_index - 1) % vertex_count_before if closed else deleted_index - 1
        )
        if 0 <= previous_edge < edge_count:
            drop.add(previous_edge)
        if deleted_index < edge_count:
            drop.add(deleted_index)
        self.drop_edge_constraints(item_id, drop)
        self.shift_vertex_indices(item_id, deleted_index + 1, -1)

    def capture_topology_state(
        self, item_id: UUID
    ) -> tuple[UUID, dict[UUID, tuple[Constraint, dict[str, int], int]]]:
        """Snapshot every constraint touching *item_id*, its anchor indices and its
        position in the graph's order.

        The vertex commands store this before their first application and write
        it back on undo, so a dropped edge constraint is restored AT ITS PLACE in
        the graph's (saved) order and shifted indices return to their previous
        values (round-4 review P1; the place since #825's review).
        """
        import copy

        order = {cid: position for position, cid in enumerate(self._constraints)}
        state: dict[UUID, tuple[Constraint, dict[str, int], int]] = {}
        for cid in self._adjacency.get(item_id, set()):
            constraint = self._constraints.get(cid)
            if constraint is None:
                continue
            indices: dict[str, int] = {}
            for slot, anchor in (
                ("a", constraint.anchor_a),
                ("b", constraint.anchor_b),
                ("c", constraint.anchor_c),
            ):
                if anchor is not None and anchor.item_id == item_id:
                    indices[slot] = anchor.anchor_index
            state[cid] = (copy.deepcopy(constraint), indices, order[cid])
        return item_id, state

    def restore_topology_state(
        self,
        snapshot: tuple[UUID, dict[UUID, tuple[Constraint, dict[str, int], int]]],
    ) -> None:
        """Write a :py:meth:`capture_topology_state` snapshot back.

        Constraints that still exist get the stored indices; constraints that
        were dropped by a topology edit are re-added from the stored copy at
        their stored position, lowest first, so the graph's order (what
        ``to_list`` saves) is the order before the edit.
        """
        item_id, state = snapshot
        for cid, (constraint, indices, position) in sorted(
            state.items(), key=lambda entry: entry[1][2]
        ):
            current = self._constraints.get(cid)
            if current is None:
                import copy

                # Deep-copy the anchors: a later shift through the re-added
                # constraint must not mutate the snapshot it came from.
                self.add_constraint(
                    anchor_a=copy.deepcopy(constraint.anchor_a),
                    anchor_b=copy.deepcopy(constraint.anchor_b),
                    target_distance=constraint.target_distance,
                    visible=constraint.visible,
                    constraint_id=constraint.constraint_id,
                    constraint_type=constraint.constraint_type,
                    anchor_c=(
                        copy.deepcopy(constraint.anchor_c)
                        if constraint.anchor_c is not None
                        else None
                    ),
                    target_x=constraint.target_x,
                    target_y=constraint.target_y,
                    index=position,
                )
                continue
            for slot, index in indices.items():
                anchor = getattr(current, f"anchor_{slot}")
                if anchor is not None and anchor.item_id == item_id:
                    anchor.anchor_index = index

    def remove_vertex_constraints(self, item_id: UUID, vertex_index: int) -> list[UUID]:
        """Remove constraints whose vertex anchor on ``item_id`` is exactly ``vertex_index``.

        Used before deleting a vertex: any constraint pinned to that vertex
        becomes meaningless and must be dropped before remaining indices are
        shifted down via :py:meth:`shift_vertex_indices`.
        """
        removed: list[UUID] = []
        for cid in list(self._adjacency.get(item_id, set())):
            c = self._constraints.get(cid)
            if c is None:
                continue
            for anchor in (c.anchor_a, c.anchor_b, c.anchor_c):
                if (
                    anchor is not None
                    and anchor.item_id == item_id
                    and anchor.anchor_type in {AnchorType.CORNER, AnchorType.ENDPOINT}
                    and anchor.anchor_index == vertex_index
                ):
                    self.remove_constraint(cid)
                    removed.append(cid)
                    break
        return removed

    def get_item_constraints(self, item_id: UUID) -> list[Constraint]:
        """Get all constraints involving an item."""
        cids = self._adjacency.get(item_id, set())
        return [self._constraints[cid] for cid in cids if cid in self._constraints]

    def get_connected_component(self, item_id: UUID) -> set[UUID]:
        """Get the connected component containing the given item via BFS.

        Returns:
            Set of item UUIDs in the same connected component.
        """
        visited: set[UUID] = set()
        queue: deque[UUID] = deque([item_id])

        while queue:
            current = queue.popleft()
            if current in visited:
                continue
            visited.add(current)

            for cid in self._adjacency.get(current, set()):
                constraint = self._constraints.get(cid)
                if constraint is None:
                    continue
                # All items involved in this constraint are neighbors
                neighbors = [constraint.anchor_a.item_id, constraint.anchor_b.item_id]
                if constraint.anchor_c is not None:
                    neighbors.append(constraint.anchor_c.item_id)
                for neighbor in neighbors:
                    if neighbor != current and neighbor not in visited:
                        queue.append(neighbor)

        return visited

    def get_all_connected_components(self) -> list[set[UUID]]:
        """Get all connected components in the graph.

        Returns:
            List of sets, each set containing item UUIDs in one component.
        """
        visited: set[UUID] = set()
        components: list[set[UUID]] = []

        for item_id in self._adjacency:
            if item_id not in visited:
                component = self.get_connected_component(item_id)
                visited.update(component)
                components.append(component)

        return components

    def is_over_constrained(
        self,
        item_positions: dict[UUID, tuple[float, float]],
        deformable_vertex_counts: dict[UUID, int] | None = None,
    ) -> set[UUID]:
        """Detect over-constrained items.

        An item is over-constrained if it has more constraints than
        degrees of freedom.  Rigid items have 3 DOF (X/Y translation and
        rotation); deformable items (polygon/polyline) have one DOF per vertex
        in this user-facing heuristic (the existing ``N`` vertex threshold).

        Args:
            item_positions: Current positions of items {item_id: (x, y)}.
            deformable_vertex_counts: Number of vertices for deformable
                items.  Items not in this dict are treated as rigid (3 DOF).

        Returns:
            Set of over-constrained item UUIDs.
        """
        over_constrained: set[UUID] = set()
        vc = deformable_vertex_counts or {}

        for item_id, cids in self._adjacency.items():
            if item_id not in item_positions:
                continue
            connected_items: set[UUID] = set()
            for cid in cids:
                c = self._constraints.get(cid)
                if c is None:
                    continue
                other = (
                    c.anchor_b.item_id
                    if c.anchor_a.item_id == item_id
                    else c.anchor_a.item_id
                )
                connected_items.add(other)

            # DOF: rigid items = 3 (X, Y, rotation); deformable = num_vertices.
            n_vertices = vc.get(item_id)
            max_connections = n_vertices if n_vertices is not None else 3
            if len(connected_items) > max_connections:
                over_constrained.add(item_id)

        return over_constrained

    def solve(
        self,
        item_positions: dict[UUID, tuple[float, float]],
        pinned_items: set[UUID] | None = None,
        max_iterations: int = 5,
        tolerance: float = 1.0,
    ) -> SolverResult:
        """Solve constraints using iterative Gauss-Seidel relaxation.

        Each iteration processes all constraints and moves unpinned items
        to better satisfy distance targets. Items share the correction
        equally unless one is pinned.

        Args:
            item_positions: Current center positions {item_id: (x, y)}.
                Positions are modified in-place during solving.
            pinned_items: Items that should not move.
            max_iterations: Maximum solver iterations (default 5).
            tolerance: Convergence tolerance in scene units/mm (default 1.0mm).

        Returns:
            SolverResult with convergence info and computed deltas.
        """
        if pinned_items is None:
            pinned_items = set()

        # Store original positions to compute deltas
        original_positions = {
            uid: (pos[0], pos[1]) for uid, pos in item_positions.items()
        }

        # Working copy of positions
        positions = {uid: [pos[0], pos[1]] for uid, pos in item_positions.items()}

        # Check for over-constrained items
        over_constrained = self.is_over_constrained(item_positions)

        max_error = float("inf")
        iterations_used = 0

        for iteration in range(max_iterations):
            max_error = 0.0

            for constraint in self._constraints.values():
                id_a = constraint.anchor_a.item_id
                id_b = constraint.anchor_b.item_id

                if id_a not in positions or id_b not in positions:
                    continue

                pos_a = positions[id_a]
                pos_b = positions[id_b]

                a_pinned = id_a in pinned_items
                b_pinned = id_b in pinned_items

                if constraint.constraint_type == ConstraintType.HORIZONTAL:
                    # Enforce same Y coordinate
                    diff = pos_b[1] - pos_a[1]
                    error = abs(diff)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        positions[id_b][1] = pos_a[1]
                    elif b_pinned:
                        positions[id_a][1] = pos_b[1]
                    else:
                        positions[id_a][1] += diff / 2.0
                        positions[id_b][1] -= diff / 2.0
                    continue

                if constraint.constraint_type == ConstraintType.VERTICAL:
                    # Enforce same X coordinate
                    diff = pos_b[0] - pos_a[0]
                    error = abs(diff)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        positions[id_b][0] = pos_a[0]
                    elif b_pinned:
                        positions[id_a][0] = pos_b[0]
                    else:
                        positions[id_a][0] += diff / 2.0
                        positions[id_b][0] -= diff / 2.0
                    continue

                if constraint.constraint_type == ConstraintType.HORIZONTAL_DISTANCE:
                    # Enforce |bx - ax| = target_distance; Y is free
                    current_dx = pos_b[0] - pos_a[0]
                    current_abs = abs(current_dx)
                    error = abs(current_abs - constraint.target_distance)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    sign = 1.0 if current_dx >= 0 else -1.0
                    target_dx = sign * constraint.target_distance
                    correction_x = target_dx - current_dx
                    if a_pinned:
                        positions[id_b][0] += correction_x
                    elif b_pinned:
                        positions[id_a][0] -= correction_x
                    else:
                        positions[id_a][0] -= correction_x / 2.0
                        positions[id_b][0] += correction_x / 2.0
                    continue

                if constraint.constraint_type == ConstraintType.VERTICAL_DISTANCE:
                    # Enforce |by - ay| = target_distance; X is free
                    current_dy = pos_b[1] - pos_a[1]
                    current_abs = abs(current_dy)
                    error = abs(current_abs - constraint.target_distance)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    sign = 1.0 if current_dy >= 0 else -1.0
                    target_dy = sign * constraint.target_distance
                    correction_y = target_dy - current_dy
                    if a_pinned:
                        positions[id_b][1] += correction_y
                    elif b_pinned:
                        positions[id_a][1] -= correction_y
                    else:
                        positions[id_a][1] -= correction_y / 2.0
                        positions[id_b][1] += correction_y / 2.0
                    continue

                if constraint.constraint_type in (
                    ConstraintType.PARALLEL,
                    ConstraintType.PERPENDICULAR,
                    ConstraintType.EQUAL,
                ):
                    # Rotation/size-only constraints; no position correction.
                    continue

                # DISTANCE constraint
                dx = pos_b[0] - pos_a[0]
                dy = pos_b[1] - pos_a[1]
                current_dist = math.sqrt(dx * dx + dy * dy)

                error = abs(current_dist - constraint.target_distance)
                max_error = max(max_error, error)

                if current_dist < 1e-9:
                    # Degenerate case: items at same position
                    # Push apart along arbitrary axis
                    dx = 1.0
                    dy = 0.0
                    current_dist = 1.0

                # Correction needed
                correction = constraint.target_distance - current_dist
                # Normalize direction
                nx = dx / current_dist
                ny = dy / current_dist

                if a_pinned and b_pinned:
                    # Both pinned, cannot resolve
                    continue
                elif a_pinned:
                    # Only move B
                    positions[id_b][0] += correction * nx
                    positions[id_b][1] += correction * ny
                elif b_pinned:
                    # Only move A (in opposite direction)
                    positions[id_a][0] -= correction * nx
                    positions[id_a][1] -= correction * ny
                else:
                    # Split correction equally
                    half = correction / 2.0
                    positions[id_a][0] -= half * nx
                    positions[id_a][1] -= half * ny
                    positions[id_b][0] += half * nx
                    positions[id_b][1] += half * ny

            iterations_used = iteration + 1

            if max_error <= tolerance:
                break

        # Compute deltas from original positions
        item_deltas: dict[UUID, tuple[float, float]] = {}
        for uid, pos in positions.items():
            if uid in pinned_items:
                continue
            orig = original_positions[uid]
            delta_x = pos[0] - orig[0]
            delta_y = pos[1] - orig[1]
            if abs(delta_x) > SOLVER_NOISE_FLOOR_CM or abs(delta_y) > SOLVER_NOISE_FLOOR_CM:
                item_deltas[uid] = (delta_x, delta_y)

        return SolverResult(
            converged=max_error <= tolerance,
            iterations_used=iterations_used,
            max_error=max_error,
            item_deltas=item_deltas,
            over_constrained_items=over_constrained,
        )

    def to_list(self) -> list[dict[str, Any]]:
        """Serialize all constraints to a list of dicts."""
        return [c.to_dict() for c in self._constraints.values()]

    @classmethod
    def from_list(cls, data: list[dict[str, Any]]) -> ConstraintGraph:
        """Deserialize from a list of constraint dicts."""
        graph = cls()
        for item in data:
            c = Constraint.from_dict(item)
            graph.add_constraint(
                anchor_a=c.anchor_a,
                anchor_b=c.anchor_b,
                target_distance=c.target_distance,
                visible=c.visible,
                constraint_id=c.constraint_id,
                constraint_type=c.constraint_type,
                anchor_c=c.anchor_c,
                # #655: a FIXED lock's pinned scene position is part of the
                # constraint, not a derived value.  Dropping it here turned a
                # reloaded lock into a badge that could still be dragged, and
                # the next save then wrote the loss into the file for good.
                target_x=c.target_x,
                target_y=c.target_y,
            )
        return graph

    def solve_anchored(
        self,
        item_positions: dict[UUID, tuple[float, float]],
        anchor_offsets: dict[tuple[UUID, AnchorType, int], tuple[float, float]],
        pinned_items: set[UUID] | None = None,
        max_iterations: int = 10,
        tolerance: float = 1.0,
        deformable_items: set[UUID] | None = None,
        deformable_vertices: dict[UUID, list[tuple[float, float]]] | None = None,
        *,
        rotation_pivots: Mapping[UUID, tuple[float, float]] | None = None,
        anchor_edge_endpoints: Mapping[
            tuple[UUID, AnchorType, int],
            tuple[tuple[AnchorType, int], tuple[AnchorType, int]],
        ]
        | None = None,
        anchor_sizes: Mapping[tuple[UUID, AnchorType, int], float] | None = None,
    ) -> SolverResult:
        """Solve constraints using actual anchor positions for distance computation.

        Unlike solve(), this method uses resolved anchor offsets relative to
        item positions to compute accurate anchor-to-anchor distances.
        For rigid items, corrections move the whole item (translation).  When
        translation alone cannot satisfy the system (two POINT_ON_EDGE anchors,
        an orientation relation coupled to positions, ...), a second stage
        unlocks rigid rotation for items that own a rotation pivot and recomputes
        around the same pivot the canvas' canonical ``apply_rotation`` uses
        (#1317).  Rigid items keep their shape: a rigid pose is translation plus
        rotation only.

        For deformable items (polygon/polyline), per-vertex deformation is
        reserved for INTRA-object constraints on that item (or an active vertex
        drag through :meth:`project_to_feasible`).  An item taking part in any
        inter-object constraint is rigid: its shape is preserved.

        Args:
            item_positions: Current item positions {item_id: (x, y)}.
            anchor_offsets: Pre-computed anchor offsets relative to item pos().
                Key is (item_id, anchor_type, anchor_index).
                Value is (offset_x, offset_y) such that
                anchor_pos = item_pos + offset, for the item's current rotation.
            pinned_items: Items that should not move (nor rotate).
            max_iterations: Maximum solver iterations per stage.
            tolerance: Convergence tolerance in solver units (cm; angles are
                radians x 100).
            deformable_items: Item IDs that support per-vertex deformation.
            deformable_vertices: Scene-space vertex positions for deformable
                items.  Key is item_id, value is list of (x, y) tuples.
            rotation_pivots: Local rotation pivot per item, keyed by item id.
                Only items present here may be rotated by the solver.
            anchor_edge_endpoints: For an EDGE_* anchor key, the two endpoint
                vertex anchors ``((type, index), (type, index))`` that define
                the edge.  Used for orientation and EQUAL residuals and for
                rotation-aware edge midpoints on deformable items.
            anchor_sizes: Fallback scalar size for EQUAL on anchors without edge
                endpoints (a circle's radius).

        Returns:
            SolverResult with convergence info and computed deltas.
        """
        if pinned_items is None:
            pinned_items = set()

        # Save the true caller-supplied positions BEFORE any FIXED overrides.
        # item_deltas will be relative to these originals so the canvas can
        # correctly revert dragged-but-fixed items to their target positions.
        original_positions = {
            uid: (pos[0], pos[1]) for uid, pos in item_positions.items()
        }

        # Pre-pass: FIXED constraints pin items at their stored target positions.
        # Add them to pinned_items and override item_positions so the solver
        # sees the correct target position regardless of how Qt moved the item.
        # A FIXED constraint without stored targets (a legacy file before #655,
        # or a record built by hand) still means "do not move": pin it where
        # the caller says it is instead of skipping it, which made a locked
        # object solve as if it were free.
        pinned_items = set(pinned_items)  # make a mutable copy
        for c in self._constraints.values():
            if c.constraint_type != ConstraintType.FIXED:
                continue
            fixed_id = c.anchor_a.item_id
            # Only pin a FIXED item this solve actually owns.  A scoped solve
            # (validate_constraint) deliberately drops out-of-component items;
            # re-adding one here would let an unrelated locked pair make the
            # trial non-convergent (#670 review, P1).
            if fixed_id not in item_positions:
                continue
            pinned_items.add(fixed_id)
            if c.target_x is not None and c.target_y is not None:
                item_positions = dict(item_positions)
                item_positions[fixed_id] = (c.target_x, c.target_y)

        positions = {uid: [pos[0], pos[1]] for uid, pos in item_positions.items()}

        _VERTEX_TYPES = {AnchorType.CORNER, AnchorType.ENDPOINT}
        rotation_pivots = dict(rotation_pivots or {})
        edge_endpoints = dict(anchor_edge_endpoints or {})
        sizes = dict(anchor_sizes or {})

        # Per-vertex DOF only for INTRA-object constraints on a vertex-deformable
        # item (#1317).  Every item touched by an inter-object constraint is a
        # rigid pose (translation, plus rotation when needed): its shape is kept.
        active_deformable = _deform_active_items(
            self._constraints.values(), deformable_items, deformable_vertices
        )

        # ── Vertex-level deformation setup (active deformable items only) ──
        vertex_pos: dict[tuple[UUID, int], list[float]] = {}
        deformable_vkeys: dict[UUID, list[tuple[UUID, int]]] = {}
        original_vertex_pos: dict[tuple[UUID, int], tuple[float, float]] = {}
        if deformable_vertices:
            for uid, verts in deformable_vertices.items():
                if uid not in active_deformable:
                    continue
                keys: list[tuple[UUID, int]] = []
                for vi, (vx, vy) in enumerate(verts):
                    vk = (uid, vi)
                    vertex_pos[vk] = [vx, vy]
                    original_vertex_pos[vk] = (vx, vy)
                    keys.append(vk)
                deformable_vkeys[uid] = keys

        # Additional rotation delta in degrees per item (canonical apply_rotation
        # pivot = rotation_pivots[uid]).  Stage 1 leaves this empty; stage 2
        # unlocks rotation only when translation alone did not converge.
        rotation: dict[UUID, float] = {}
        rotation_items: set[UUID] = set()

        def _rotate_offset(
            uid: UUID, off: tuple[float, float], delta_deg: float
        ) -> tuple[float, float]:
            if abs(delta_deg) < 1e-12 or uid not in rotation_pivots:
                return off
            ox, oy = rotation_pivots[uid]
            angle = math.radians(delta_deg)
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            vx, vy = off[0] - ox, off[1] - oy
            return (
                ox + cos_a * vx - sin_a * vy,
                oy + sin_a * vx + cos_a * vy,
            )

        def _offset(
            uid: UUID, anchor: AnchorRef
        ) -> tuple[float, float]:
            key = (uid, anchor.anchor_type, anchor.anchor_index)
            off = anchor_offsets.get(key, (0.0, 0.0))
            return _rotate_offset(uid, off, rotation.get(uid, 0.0))

        def _is_vtx(item_id: UUID, anchor: AnchorRef) -> bool:
            """True if this anchor targets a movable deformable vertex."""
            return (
                item_id in active_deformable
                and anchor.anchor_type in _VERTEX_TYPES
                and (item_id, anchor.anchor_index) in vertex_pos
            )

        def _anchor_pos(item_id: UUID, anchor: AnchorRef) -> tuple[float, float]:
            """Get current scene-space position of an anchor."""
            if _is_vtx(item_id, anchor):
                vp = vertex_pos[(item_id, anchor.anchor_index)]
                return vp[0], vp[1]
            key = (item_id, anchor.anchor_type, anchor.anchor_index)
            if (
                item_id in active_deformable
                and anchor.anchor_type in EDGE_ANCHOR_TYPES
                and key in edge_endpoints
            ):
                (t1, i1), (t2, i2) = edge_endpoints[key]
                p1 = _anchor_pos(item_id, AnchorRef(item_id, t1, i1))
                p2 = _anchor_pos(item_id, AnchorRef(item_id, t2, i2))
                return ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
            off = _offset(item_id, anchor)
            return positions[item_id][0] + off[0], positions[item_id][1] + off[1]

        def _edge_angle_rad(anchor: AnchorRef) -> float | None:
            key = (anchor.item_id, anchor.anchor_type, anchor.anchor_index)
            ends = edge_endpoints.get(key)
            if ends is None:
                return None
            (t1, i1), (t2, i2) = ends
            p1 = _anchor_pos(anchor.item_id, AnchorRef(anchor.item_id, t1, i1))
            p2 = _anchor_pos(anchor.item_id, AnchorRef(anchor.item_id, t2, i2))
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            if math.hypot(dx, dy) < 1e-9:
                return None
            return math.atan2(dy, dx)

        def _anchor_size(anchor: AnchorRef) -> float | None:
            key = (anchor.item_id, anchor.anchor_type, anchor.anchor_index)
            ends = edge_endpoints.get(key)
            if ends is not None:
                (t1, i1), (t2, i2) = ends
                p1 = _anchor_pos(anchor.item_id, AnchorRef(anchor.item_id, t1, i1))
                p2 = _anchor_pos(anchor.item_id, AnchorRef(anchor.item_id, t2, i2))
                return math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if key in sizes:
                return float(sizes[key])
            return None

        def _state_anchor_point(anchor: AnchorRef) -> tuple[float, float] | None:
            if anchor.item_id not in positions:
                return None
            return _anchor_pos(anchor.item_id, anchor)

        def _state_residual(c: Constraint) -> float | None:
            return constraint_scalar_residual(
                c,
                _state_anchor_point,
                edge_angle_rad=_edge_angle_rad,
                anchor_size=_anchor_size,
            )

        def _current_max_residual() -> float:
            worst = 0.0
            for c in self._constraints.values():
                if c.constraint_type == ConstraintType.FIXED:
                    continue
                res = _state_residual(c)
                if res is not None and res > worst:
                    worst = res
            return worst

        def _move(item_id: UUID, anchor: AnchorRef, dx: float, dy: float) -> None:
            """Apply additive delta to an anchor's movable entity."""
            if _is_vtx(item_id, anchor):
                vp = vertex_pos[(item_id, anchor.anchor_index)]
                vp[0] += dx
                vp[1] += dy
            else:
                positions[item_id][0] += dx
                positions[item_id][1] += dy
                # Keep vertex positions in sync with whole-item translation
                for vk in deformable_vkeys.get(item_id, []):
                    vertex_pos[vk][0] += dx
                    vertex_pos[vk][1] += dy

        def _set_pos(
            item_id: UUID,
            anchor: AnchorRef,
            tx: float,
            ty: float,
        ) -> None:
            """Set an anchor to an absolute scene position."""
            if _is_vtx(item_id, anchor):
                vp = vertex_pos[(item_id, anchor.anchor_index)]
                vp[0] = tx
                vp[1] = ty
                return
            cx, cy = _anchor_pos(item_id, anchor)
            dx, dy = tx - cx, ty - cy
            positions[item_id][0] += dx
            positions[item_id][1] += dy
            for vk in deformable_vkeys.get(item_id, []):
                vertex_pos[vk][0] += dx
                vertex_pos[vk][1] += dy

        def _can_rotate(item_id: UUID) -> bool:
            return (
                item_id in rotation_items
                and item_id not in pinned_items
                and item_id not in active_deformable
                and item_id in rotation_pivots
            )

        def _rotate_item(item_id: UUID, delta_deg: float) -> None:
            if not _can_rotate(item_id) or abs(delta_deg) < 1e-12:
                return
            rotation[item_id] = rotation.get(item_id, 0.0) + delta_deg

        # Self-constraints on items that are not actively deformable: both
        # anchors move together under a rigid pose, so the solver cannot change
        # their residual.  They are still MEASURED (never moved) so validation
        # can refuse them and the conflict dialog still fires.
        skipped_constraint_ids: set[UUID] = set()
        for c in self._constraints.values():
            if c.constraint_type == ConstraintType.FIXED:
                continue
            ids = {c.anchor_a.item_id, c.anchor_b.item_id}
            if c.anchor_c is not None:
                ids.add(c.anchor_c.item_id)
            if len(ids) == 1 and next(iter(ids)) not in active_deformable:
                skipped_constraint_ids.add(c.constraint_id)

        over_constrained = self.is_over_constrained(
            item_positions,
            deformable_vertex_counts={
                uid: len(verts) for uid, verts in (deformable_vertices or {}).items()
            }
            or None,
        )

        max_error = float("inf")
        iterations_used = 0

        def _run_gauss_seidel(
            allow_rotation: bool, max_iter: int
        ) -> float:
            nonlocal iterations_used
            last_error = float("inf")
            for _iteration in range(max_iter):
                sweep_error = 0.0
                for constraint in self._constraints.values():
                    id_a = constraint.anchor_a.item_id
                    id_b = constraint.anchor_b.item_id

                    if id_a not in positions or id_b not in positions:
                        continue

                    # FIXED constraints are handled entirely in the pre-pass above.
                    if constraint.constraint_type == ConstraintType.FIXED:
                        continue

                    res = _state_residual(constraint)
                    if res is not None and res > sweep_error:
                        sweep_error = res

                    if constraint.constraint_id in skipped_constraint_ids:
                        continue

                    ct = constraint.constraint_type
                    a_pinned = id_a in pinned_items
                    b_pinned = id_b in pinned_items

                    if ct == ConstraintType.HORIZONTAL:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        diff = by - ay
                        if a_pinned and b_pinned:
                            continue
                        elif a_pinned:
                            _move(id_b, constraint.anchor_b, 0.0, -diff)
                        elif b_pinned:
                            _move(id_a, constraint.anchor_a, 0.0, diff)
                        else:
                            _move(id_a, constraint.anchor_a, 0.0, diff / 2.0)
                            _move(id_b, constraint.anchor_b, 0.0, -diff / 2.0)
                        continue

                    if ct == ConstraintType.VERTICAL:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        diff = bx - ax
                        if a_pinned and b_pinned:
                            continue
                        elif a_pinned:
                            _move(id_b, constraint.anchor_b, -diff, 0.0)
                        elif b_pinned:
                            _move(id_a, constraint.anchor_a, diff, 0.0)
                        else:
                            _move(id_a, constraint.anchor_a, diff / 2.0, 0.0)
                            _move(id_b, constraint.anchor_b, -diff / 2.0, 0.0)
                        continue

                    if ct == ConstraintType.HORIZONTAL_DISTANCE:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        current_dx = bx - ax
                        sign = 1.0 if current_dx >= 0 else -1.0
                        target_dx = sign * constraint.target_distance
                        correction_x = target_dx - current_dx
                        if a_pinned and b_pinned:
                            continue
                        if a_pinned:
                            _move(id_b, constraint.anchor_b, correction_x, 0.0)
                        elif b_pinned:
                            _move(id_a, constraint.anchor_a, -correction_x, 0.0)
                        else:
                            _move(id_a, constraint.anchor_a, -correction_x / 2.0, 0.0)
                            _move(id_b, constraint.anchor_b, correction_x / 2.0, 0.0)
                        continue

                    if ct == ConstraintType.VERTICAL_DISTANCE:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        current_dy = by - ay
                        sign = 1.0 if current_dy >= 0 else -1.0
                        target_dy = sign * constraint.target_distance
                        correction_y = target_dy - current_dy
                        if a_pinned and b_pinned:
                            continue
                        if a_pinned:
                            _move(id_b, constraint.anchor_b, 0.0, correction_y)
                        elif b_pinned:
                            _move(id_a, constraint.anchor_a, 0.0, -correction_y)
                        else:
                            _move(id_a, constraint.anchor_a, 0.0, -correction_y / 2.0)
                            _move(id_b, constraint.anchor_b, 0.0, correction_y / 2.0)
                        continue

                    if ct == ConstraintType.ANGLE:
                        # ANGLE constraint: fix angle A-B-C at vertex B.
                        # anchor_b is the vertex; anchor_a and anchor_c are the rays.
                        if constraint.anchor_c is None:
                            continue
                        id_c = constraint.anchor_c.item_id
                        if id_c not in positions:
                            continue
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        cx, cy = _anchor_pos(id_c, constraint.anchor_c)

                        # Vectors from vertex B to A and B to C
                        ba_x, ba_y = ax - bx, ay - by
                        bc_x, bc_y = cx - bx, cy - by
                        ba_len = math.sqrt(ba_x * ba_x + ba_y * ba_y)
                        bc_len = math.sqrt(bc_x * bc_x + bc_y * bc_y)
                        if ba_len < 1e-6 or bc_len < 1e-6:
                            continue

                        cos_val = (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len)
                        cos_val = max(-1.0, min(1.0, cos_val))
                        current_angle = math.acos(cos_val)
                        angle_error = current_angle - math.radians(
                            constraint.target_distance
                        )
                        if abs(angle_error) < 1e-9:
                            continue

                        cross = ba_x * bc_y - ba_y * bc_x
                        cross_sign = 1.0 if cross >= 0.0 else -1.0
                        c_pinned = id_c in pinned_items

                        if not a_pinned and not c_pinned:
                            delta_a = angle_error / 2.0 * cross_sign
                            delta_c = -angle_error / 2.0 * cross_sign
                        elif a_pinned and not c_pinned:
                            delta_a = 0.0
                            delta_c = -angle_error * cross_sign
                        elif not a_pinned and c_pinned:
                            delta_a = angle_error * cross_sign
                            delta_c = 0.0
                        else:
                            continue

                        if abs(delta_a) > 1e-10:
                            cos_a, sin_a = math.cos(delta_a), math.sin(delta_a)
                            new_ra_x = cos_a * ba_x - sin_a * ba_y
                            new_ra_y = sin_a * ba_x + cos_a * ba_y
                            _move(
                                id_a,
                                constraint.anchor_a,
                                new_ra_x - ba_x,
                                new_ra_y - ba_y,
                            )
                        if abs(delta_c) > 1e-10:
                            cos_c, sin_c = math.cos(delta_c), math.sin(delta_c)
                            new_rc_x = cos_c * bc_x - sin_c * bc_y
                            new_rc_y = sin_c * bc_x + cos_c * bc_y
                            _move(
                                id_c,
                                constraint.anchor_c,
                                new_rc_x - bc_x,
                                new_rc_y - bc_y,
                            )
                        continue

                    if ct == ConstraintType.SYMMETRY_HORIZONTAL:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        axis_y = constraint.target_distance
                        x_error = bx - ax
                        y_sum_error = ay + by - 2.0 * axis_y
                        if a_pinned and b_pinned:
                            continue
                        elif a_pinned:
                            _set_pos(id_b, constraint.anchor_b, ax, 2.0 * axis_y - ay)
                        elif b_pinned:
                            _set_pos(id_a, constraint.anchor_a, bx, 2.0 * axis_y - by)
                        else:
                            _move(
                                id_a,
                                constraint.anchor_a,
                                x_error / 2.0,
                                -y_sum_error / 2.0,
                            )
                            _move(
                                id_b,
                                constraint.anchor_b,
                                -x_error / 2.0,
                                -y_sum_error / 2.0,
                            )
                        continue

                    if ct == ConstraintType.SYMMETRY_VERTICAL:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        axis_x = constraint.target_distance
                        y_error = by - ay
                        x_sum_error = ax + bx - 2.0 * axis_x
                        if a_pinned and b_pinned:
                            continue
                        elif a_pinned:
                            _set_pos(id_b, constraint.anchor_b, 2.0 * axis_x - ax, ay)
                        elif b_pinned:
                            _set_pos(id_a, constraint.anchor_a, 2.0 * axis_x - bx, by)
                        else:
                            _move(
                                id_a,
                                constraint.anchor_a,
                                -x_sum_error / 2.0,
                                y_error / 2.0,
                            )
                            _move(
                                id_b,
                                constraint.anchor_b,
                                -x_sum_error / 2.0,
                                -y_error / 2.0,
                            )
                        continue

                    if ct == ConstraintType.COINCIDENT:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        dx = bx - ax
                        dy = by - ay
                        error = math.sqrt(dx * dx + dy * dy)
                        if error < 1e-9:
                            continue
                        if a_pinned and b_pinned:
                            continue
                        elif a_pinned:
                            _set_pos(id_b, constraint.anchor_b, ax, ay)
                        elif b_pinned:
                            _set_pos(id_a, constraint.anchor_a, bx, by)
                        else:
                            # CAD convention: A is constrained to B → A moves, B stays.
                            _set_pos(id_a, constraint.anchor_a, bx, by)
                        continue

                    if ct == ConstraintType.POINT_ON_EDGE:
                        if constraint.anchor_c is None:
                            continue
                        id_c = constraint.anchor_c.item_id
                        if id_c not in positions:
                            continue
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        cx, cy = _anchor_pos(id_c, constraint.anchor_c)
                        edx, edy = cx - bx, cy - by
                        line_len_sq = edx * edx + edy * edy
                        if line_len_sq < 1e-12:
                            continue
                        t = ((ax - bx) * edx + (ay - by) * edy) / line_len_sq
                        proj_x = bx + t * edx
                        proj_y = by + t * edy
                        projected_error = incidence_error(
                            ct,
                            (ax, ay),
                            (bx, by),
                            (cx, cy),
                            constraint.target_distance,
                        )
                        error = (
                            math.hypot(ax - proj_x, ay - proj_y)
                            if projected_error is None
                            else projected_error
                        )
                        if error < 1e-9:
                            continue
                        if not a_pinned:
                            _set_pos(id_a, constraint.anchor_a, proj_x, proj_y)
                        continue

                    if ct == ConstraintType.POINT_ON_CIRCLE:
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        radius = constraint.target_distance
                        dx = ax - bx
                        dy = ay - by
                        dist = math.sqrt(dx * dx + dy * dy)
                        if dist < 1e-9:
                            proj_x = bx + radius
                            proj_y = by
                        else:
                            proj_x = bx + (dx / dist) * radius
                            proj_y = by + (dy / dist) * radius
                        measured_error = incidence_error(
                            ct, (ax, ay), (bx, by), None, constraint.target_distance
                        )
                        error = (
                            math.hypot(ax - proj_x, ay - proj_y)
                            if measured_error is None
                            else measured_error
                        )
                        if error < 1e-9:
                            continue
                        if not a_pinned:
                            _set_pos(id_a, constraint.anchor_a, proj_x, proj_y)
                        continue

                    if ct == ConstraintType.TANGENT:
                        if constraint.anchor_c is None:
                            continue
                        id_c = constraint.anchor_c.item_id
                        if id_c not in positions:
                            continue
                        ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                        bx, by = _anchor_pos(id_b, constraint.anchor_b)
                        cx, cy = _anchor_pos(id_c, constraint.anchor_c)
                        edx, edy = cx - ax, cy - ay
                        edge_len = math.sqrt(edx * edx + edy * edy)
                        if edge_len < 1e-9:
                            continue
                        ex, ey = edx / edge_len, edy / edge_len
                        error = (bx - ax) * ex + (by - ay) * ey
                        if abs(error) < 1e-9:
                            continue
                        a_is_vtx = _is_vtx(id_a, constraint.anchor_a)
                        if not a_pinned and not a_is_vtx:
                            _move(id_a, constraint.anchor_a, error * ex, error * ey)
                        elif not b_pinned:
                            _move(id_b, constraint.anchor_b, -error * ex, -error * ey)
                        continue

                    if ct in (ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR):
                        # Orientation residual, modulo pi.  In stage 2 a free
                        # pivot-bearing item turns around its canonical pivot:
                        # B by +err (plan convention), else A by -err.  Same-item
                        # relations cannot change by a rigid turn; Newton's
                        # per-vertex variables may still deform an active polygon.
                        if not allow_rotation:
                            continue
                        if id_a == id_b:
                            continue
                        angle_a = _edge_angle_rad(constraint.anchor_a)
                        angle_b = _edge_angle_rad(constraint.anchor_b)
                        if angle_a is None or angle_b is None:
                            continue
                        err = orientation_error_radians(ct, angle_a, angle_b)
                        if abs(err) * ANGLE_RESIDUAL_SCALE < 1e-9:
                            continue
                        if _can_rotate(id_b):
                            _rotate_item(id_b, math.degrees(err))
                        elif _can_rotate(id_a):
                            _rotate_item(id_a, -math.degrees(err))
                        continue

                    if ct == ConstraintType.EQUAL:
                        # No item-scale DOF in the solver: an active deformable
                        # item's vertices can change a segment length via Newton,
                        # a rigid size never changes.  Measured in _state_residual.
                        continue

                    # DISTANCE / EDGE_LENGTH constraint
                    ax, ay = _anchor_pos(id_a, constraint.anchor_a)
                    bx, by = _anchor_pos(id_b, constraint.anchor_b)
                    dx = bx - ax
                    dy = by - ay
                    current_dist = math.sqrt(dx * dx + dy * dy)
                    if current_dist < 1e-9:
                        dx = 1.0
                        dy = 0.0
                        current_dist = 1.0
                    correction = constraint.target_distance - current_dist
                    if abs(correction) < 1e-9:
                        continue
                    nx = dx / current_dist
                    ny = dy / current_dist

                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        _move(id_b, constraint.anchor_b, correction * nx, correction * ny)
                    elif b_pinned:
                        _move(id_a, constraint.anchor_a, -correction * nx, -correction * ny)
                    elif ct == ConstraintType.EDGE_LENGTH:
                        # Keep the second endpoint as the reference for direct edge edits.
                        _move(id_a, constraint.anchor_a, -correction * nx, -correction * ny)
                    else:
                        half = correction / 2.0
                        _move(id_a, constraint.anchor_a, -half * nx, -half * ny)
                        _move(id_b, constraint.anchor_b, half * nx, half * ny)

                iterations_used += 1
                if sweep_error <= tolerance:
                    # Re-check all constraints on the final positions of this
                    # sweep: a later constraint may have disturbed an earlier one.
                    sweep_error = max(sweep_error, _current_max_residual())
                    if sweep_error <= tolerance:
                        last_error = sweep_error
                        break
                last_error = sweep_error
            return last_error

        def _run_newton() -> None:
            from open_garden_planner.core.constraint_solver_newton import newton_refine

            newton_refine(
                positions=positions,
                vertex_pos=vertex_pos,
                anchor_offsets=anchor_offsets,
                deformable_items=active_deformable,
                deformable_vkeys=deformable_vkeys,
                constraints=[
                    c
                    for c in self._constraints.values()
                    if c.constraint_id not in skipped_constraint_ids
                ],
                pinned_items=pinned_items,
                tol=tolerance,
                rotation_pivots=rotation_pivots,
                rotations=rotation,
                rotation_items=rotation_items,
                anchor_edge_endpoints=edge_endpoints,
                anchor_sizes=sizes,
            )

        # ── Stage 1: translation only (plus active intra-object vertex DOF) ──
        max_error = _run_gauss_seidel(False, max_iterations)
        if max_error > tolerance:
            _run_newton()
            max_error = _current_max_residual()

        # ── Stage 2: unlock rotation only when translation was insufficient ──
        if max_error > tolerance and rotation_pivots:
            rotation_items = {
                uid
                for uid in positions
                if uid not in pinned_items
                and uid not in active_deformable
                and uid in rotation_pivots
            }
            if rotation_items:
                max_error = _run_gauss_seidel(True, max_iterations)
                if max_error > tolerance:
                    _run_newton()
                    max_error = _current_max_residual()

        item_deltas: dict[UUID, tuple[float, float]] = {}
        for uid, pos in positions.items():
            if uid in pinned_items:
                continue
            orig = original_positions[uid]
            delta_x = pos[0] - orig[0]
            delta_y = pos[1] - orig[1]
            if abs(delta_x) > SOLVER_NOISE_FLOOR_CM or abs(delta_y) > SOLVER_NOISE_FLOOR_CM:
                item_deltas[uid] = (delta_x, delta_y)

        rotation_deltas: dict[UUID, float] = {}
        for uid, delta_deg in rotation.items():
            if uid in pinned_items:
                continue
            if abs(delta_deg) > SOLVER_NOISE_FLOOR_DEG:
                rotation_deltas[uid] = delta_deg

        # Compute vertex deltas for actively deformable items
        v_deltas: dict[tuple[UUID, int], tuple[float, float]] = {}
        for vk, vp in vertex_pos.items():
            uid = vk[0]
            if uid in pinned_items:
                continue
            orig_v = original_vertex_pos[vk]
            # Subtract the whole-item delta to get pure vertex deformation
            item_dx, item_dy = item_deltas.get(uid, (0.0, 0.0))
            vdx = vp[0] - orig_v[0] - item_dx
            vdy = vp[1] - orig_v[1] - item_dy
            if abs(vdx) > SOLVER_NOISE_FLOOR_CM or abs(vdy) > SOLVER_NOISE_FLOOR_CM:
                v_deltas[vk] = (vdx, vdy)

        return SolverResult(
            converged=max_error <= tolerance,
            iterations_used=iterations_used,
            max_error=max_error,
            item_deltas=item_deltas,
            over_constrained_items=over_constrained,
            item_rotation_deltas=rotation_deltas,
            vertex_deltas=v_deltas,
        )


    def _has_collinear_angle_contradiction(self, component: set[UUID]) -> bool:
        """Return True if HORIZONTAL/VERTICAL/COINCIDENT force an ANGLE's three anchors collinear.

        Three anchors forced to share one y (or one x) can only form 0° or 180°;
        without this structural check, a numerical solver can collapse the rays
        into the tolerance ball (e.g. 0.036 cm) and satisfy both (#1127).
        """
        def _akey(ref: AnchorRef) -> tuple[UUID, AnchorType, int]:
            return (ref.item_id, ref.anchor_type, ref.anchor_index)

        same_y: dict[tuple[UUID, AnchorType, int], tuple[UUID, AnchorType, int]] = {}
        same_x: dict[tuple[UUID, AnchorType, int], tuple[UUID, AnchorType, int]] = {}

        def _find(
            parent: dict[tuple[UUID, AnchorType, int], tuple[UUID, AnchorType, int]],
            k: tuple[UUID, AnchorType, int],
        ) -> tuple[UUID, AnchorType, int]:
            while parent.get(k, k) != k:
                parent[k] = parent.get(parent[k], parent[k])
                k = parent[k]
            return k

        def _union(
            parent: dict[tuple[UUID, AnchorType, int], tuple[UUID, AnchorType, int]],
            k1: tuple[UUID, AnchorType, int],
            k2: tuple[UUID, AnchorType, int],
        ) -> None:
            r1, r2 = _find(parent, k1), _find(parent, k2)
            if r1 != r2:
                parent[r1] = r2

        angles: list[Constraint] = []
        for c in self._constraints.values():
            if c.anchor_a.item_id not in component and c.anchor_b.item_id not in component:
                continue
            if c.constraint_type == ConstraintType.HORIZONTAL:
                _union(same_y, _akey(c.anchor_a), _akey(c.anchor_b))
            elif c.constraint_type == ConstraintType.VERTICAL:
                _union(same_x, _akey(c.anchor_a), _akey(c.anchor_b))
            elif c.constraint_type == ConstraintType.COINCIDENT:
                _union(same_y, _akey(c.anchor_a), _akey(c.anchor_b))
                _union(same_x, _akey(c.anchor_a), _akey(c.anchor_b))
            elif c.constraint_type == ConstraintType.ANGLE and c.anchor_c is not None:
                angles.append(c)

        for c in angles:
            if not (0.5 < c.target_distance < 179.5):
                continue
            assert c.anchor_c is not None
            ka, kb, kc = _akey(c.anchor_a), _akey(c.anchor_b), _akey(c.anchor_c)
            if _find(same_y, ka) == _find(same_y, kb) == _find(same_y, kc):
                return True
            if _find(same_x, ka) == _find(same_x, kb) == _find(same_x, kc):
                return True
        return False

    def validate_constraint(
        self,
        anchor_a: AnchorRef,
        anchor_b: AnchorRef,
        target_distance: float,
        constraint_type: ConstraintType,
        item_positions: dict[UUID, tuple[float, float]],
        anchor_offsets: dict[tuple[UUID, AnchorType, int], tuple[float, float]],
        max_iterations: int = 50,
        tolerance: float = APPLY_TOLERANCE_CM,
        anchor_c: AnchorRef | None = None,
        deformable_items: set[UUID] | None = None,
        deformable_vertices: dict[UUID, list[tuple[float, float]]] | None = None,
        pinned_items: set[UUID] | None = None,
        *,
        rotation_pivots: Mapping[UUID, tuple[float, float]] | None = None,
        anchor_edge_endpoints: Mapping[
            tuple[UUID, AnchorType, int],
            tuple[tuple[AnchorType, int], tuple[AnchorType, int]],
        ]
        | None = None,
        anchor_sizes: Mapping[tuple[UUID, AnchorType, int], float] | None = None,
    ) -> bool:
        """Test if adding a constraint would conflict with existing constraints.

        Temporarily adds the constraint, runs the solver (without mutating
        item_positions), removes the test constraint, and returns whether the
        solver converged.

        Args:
            anchor_a: First anchor reference.
            anchor_b: Second anchor reference.
            target_distance: Desired distance in cm, or degrees for ANGLE.
            constraint_type: Type of constraint to test.
            item_positions: Current item centre positions {item_id: (x, y)}.
            anchor_offsets: Pre-computed anchor offsets keyed by
                (item_id, anchor_type, anchor_index).
            max_iterations: Solver iterations for the feasibility check.
            tolerance: Convergence tolerance in cm.  Defaults to the precision a
                committed application must reach, so the trial answers the same
                question the application will (#670 cause 4).
            anchor_c: Optional third anchor for ANGLE constraints.
            deformable_items: Item IDs that support per-vertex deformation.
            deformable_vertices: Scene-space vertex positions for deformable
                items.
            pinned_items: Items the application will hold still (construction
                geometry, a FIXED item, and the reference side of the CAD "A
                moves, B stays" rule).  The trial must pin the same ones or it
                answers a different question (#670 cause 2).
            rotation_pivots: Local rotation pivots for items that may rotate (#1317).
            anchor_edge_endpoints: Edge-anchor endpoint maps for orientation/EQUAL.
            anchor_sizes: Fallback equality sizes (circle radius).

        Returns:
            True  — constraint is compatible with the existing system.
            False — adding the constraint would cause an irresolvable conflict.
        """
        trial_ids = {anchor_a.item_id, anchor_b.item_id}
        if anchor_c is not None:
            trial_ids.add(anchor_c.item_id)
        if not trial_ids.issubset(item_positions):
            # A missing anchor cannot prove feasibility (#670 review, P2).  This
            # used to solve an empty graph and report "converged".
            return False
        temp = self.add_constraint(
            anchor_a=anchor_a,
            anchor_b=anchor_b,
            target_distance=target_distance,
            constraint_type=constraint_type,
            anchor_c=anchor_c,
        )
        try:
            # #670 cause 1: only the connected component this link joins can be
            # affected by it.  Solving the whole graph let a knowingly violated
            # constraint in an unrelated component reject a compatible link.
            component = self.get_connected_component(anchor_a.item_id)
            if self._has_collinear_angle_contradiction(component):
                return False
            scoped_positions = {
                uid: position
                for uid, position in item_positions.items()
                if uid in component
            }
            scoped_offsets = {
                key: offset
                for key, offset in anchor_offsets.items()
                if key[0] in component
            }
            scoped_deformable = {
                uid for uid in (deformable_items or set()) if uid in component
            }
            scoped_vertices = {
                uid: vertices
                for uid, vertices in (deformable_vertices or {}).items()
                if uid in component
            }
            scoped_pivots = {
                uid: pivot
                for uid, pivot in (rotation_pivots or {}).items()
                if uid in component
            }
            scoped_endpoints = {
                key: endpoints
                for key, endpoints in (anchor_edge_endpoints or {}).items()
                if key[0] in component
            }
            scoped_sizes = {
                key: size
                for key, size in (anchor_sizes or {}).items()
                if key[0] in component
            }
            result = self.solve_anchored(
                item_positions=scoped_positions,
                anchor_offsets=scoped_offsets,
                pinned_items=set(pinned_items or set()) & component,
                max_iterations=max_iterations,
                tolerance=tolerance,
                deformable_items=scoped_deformable,
                deformable_vertices=scoped_vertices,
                rotation_pivots=scoped_pivots,
                anchor_edge_endpoints=scoped_endpoints,
                anchor_sizes=scoped_sizes,
            )
            return result.converged
        finally:
            self.remove_constraint(temp.constraint_id)

    def project_to_feasible(
        self,
        moving_vertex: tuple[UUID, int],
        desired_scene_pos: tuple[float, float],
        item_positions: dict[UUID, tuple[float, float]],
        anchor_offsets: dict[tuple[UUID, AnchorType, int], tuple[float, float]],
        deformable_items: set[UUID],
        deformable_vertices: dict[UUID, list[tuple[float, float]]],
        tolerance: float = 1e-4,
    ) -> tuple[float, float]:
        """Project ``desired_scene_pos`` onto the feasible set for ``moving_vertex``.

        Used by the live vertex-drag path: the user moves the cursor freely, and
        this method returns the closest point to the cursor that still satisfies
        every constraint touching the moving vertex.  All other items and
        vertices are held fixed.

        Returns ``desired_scene_pos`` unchanged when no constraint touches the
        moving vertex, so callers can short-circuit without a solver run.

        ``tolerance`` is sub-render-precision (1e-4 cm) on purpose.  Why:
        ``newton_refine`` early-returns without writing back when the initial
        residual already satisfies ``tol``.  At a cm-scale tolerance, the
        starting state ``vertex_pos[moving] = cursor`` falls inside the slack
        band on most frames of a near-stationary drag — so the function
        returns the cursor unchanged and the moving vertex slips with it.
        ``solve_anchored`` keeps its cm-scale tolerance for full-graph solves;
        only the live-drag path is tightened here.
        """
        from open_garden_planner.core.constraint_solver_newton import (
            newton_refine,
        )

        moving_uid = moving_vertex[0]
        touching = [
            c
            for c in self._constraints.values()
            if c.anchor_a.item_id == moving_uid
            and c.anchor_a.anchor_index == moving_vertex[1]
            and c.anchor_a.anchor_type in {AnchorType.CORNER, AnchorType.ENDPOINT}
            or (
                c.anchor_b.item_id == moving_uid
                and c.anchor_b.anchor_index == moving_vertex[1]
                and c.anchor_b.anchor_type in {AnchorType.CORNER, AnchorType.ENDPOINT}
            )
        ]
        if not touching:
            return desired_scene_pos

        # Build mutable solver state with the moving vertex placed at desired pos
        # and every other variable pinned.
        positions: dict[UUID, list[float]] = {
            uid: [pos[0], pos[1]] for uid, pos in item_positions.items()
        }
        vertex_pos: dict[tuple[UUID, int], list[float]] = {}
        deformable_vkeys: dict[UUID, list[tuple[UUID, int]]] = {}
        for uid, verts in deformable_vertices.items():
            keys: list[tuple[UUID, int]] = []
            for vi, (vx, vy) in enumerate(verts):
                vk = (uid, vi)
                if vk == moving_vertex:
                    vertex_pos[vk] = [desired_scene_pos[0], desired_scene_pos[1]]
                else:
                    vertex_pos[vk] = [vx, vy]
                keys.append(vk)
            deformable_vkeys[uid] = keys

        # Pin every item; only the moving vertex is free.  Newton's variable
        # selection uses per-vertex DOF for deformable items, so we also need
        # to mark the item as "deformable with just this vertex free".
        pinned_items = set(positions.keys())
        # Mark the moving item as non-pinned but restrict deformable_vkeys to
        # the single moving vertex so only it becomes a variable.
        pinned_items.discard(moving_uid)
        deformable_vkeys_restricted = {moving_uid: [moving_vertex]}

        newton_refine(
            positions=positions,
            vertex_pos=vertex_pos,
            anchor_offsets=anchor_offsets,
            deformable_items={moving_uid} if moving_uid in deformable_items else set(),
            deformable_vkeys=deformable_vkeys_restricted,
            constraints=touching,
            pinned_items=pinned_items,
            tol=tolerance,
        )
        p = vertex_pos[moving_vertex]
        return p[0], p[1]

    def find_conflicting_constraints(
        self,
        trial_constraint: Constraint,
        item_positions: dict[UUID, tuple[float, float]],
        anchor_offsets: dict[tuple[UUID, AnchorType, int], tuple[float, float]],
        deformable_items: set[UUID] | None = None,
        deformable_vertices: dict[UUID, list[tuple[float, float]]] | None = None,
        tolerance: float = 1.0,
        pinned_items: set[UUID] | None = None,
        *,
        rotation_pivots: Mapping[UUID, tuple[float, float]] | None = None,
        anchor_edge_endpoints: Mapping[
            tuple[UUID, AnchorType, int],
            tuple[tuple[AnchorType, int], tuple[AnchorType, int]],
        ]
        | None = None,
        anchor_sizes: Mapping[tuple[UUID, AnchorType, int], float] | None = None,
    ) -> list[UUID]:
        """Return IDs of existing constraints that would be violated by ``trial_constraint``.

        Temporarily adds ``trial_constraint``, runs the solver, then inspects
        each existing constraint's residual.  Returns the UUIDs whose residuals
        exceed ``tolerance`` — i.e. constraints the solver had to sacrifice in
        order to satisfy the trial one.  Empty list means the trial constraint
        is compatible with everything already in the graph.

        The trial only touches the connected component it joins: the solve, the
        reconstructed positions and the scan are all restricted to it.  Solving
        the whole plan here was the same defect as ``validate_constraint``'s
        (#670 cause 1) one layer down — an unrelated violated component reported
        a false conflict.  ``pinned_items`` mirrors what the application will
        hold still (construction geometry plus ``_constraint_reference_pins``);
        a trial that pins different references answers a different question
        (#670 cause 2).

        ``tolerance`` stays a caller decision: the conflict dialog asks "would
        this distort an existing relation visibly?" (1.0 cm), not "is the solve
        exact?" (``APPLY_TOLERANCE_CM``).

        A trial whose anchors are missing from ``item_positions`` has nothing to
        solve against and returns ``[]``; callers that need a verdict must use
        ``validate_constraint()``, which refuses that case explicitly.

        The trial is inserted through ``add_constraint()`` so its ADJACENCY is
        updated too: a trial that joins two existing components must see the
        union of both, or B's side is filtered out and the scan reports no
        conflict for a link the trial rejects (round-2 review P0).
        """
        trial_ids = {trial_constraint.anchor_a.item_id, trial_constraint.anchor_b.item_id}
        if trial_constraint.anchor_c is not None:
            trial_ids.add(trial_constraint.anchor_c.item_id)
        if not trial_ids.issubset(item_positions):
            # Nothing to solve against.  The list contract means "no existing
            # constraint is in conflict", but a caller that needs a verdict must
            # ask validate_constraint(), which refuses this case explicitly.
            return []
        temp = self.add_constraint(
            anchor_a=trial_constraint.anchor_a,
            anchor_b=trial_constraint.anchor_b,
            target_distance=trial_constraint.target_distance,
            visible=trial_constraint.visible,
            # Fresh id: never trust the caller's id to be absent from the graph.
            constraint_id=uuid4(),
            constraint_type=trial_constraint.constraint_type,
            anchor_c=trial_constraint.anchor_c,
            target_x=trial_constraint.target_x,
            target_y=trial_constraint.target_y,
        )
        active_deformable: set[UUID] = set()
        try:
            component = self.get_connected_component(trial_constraint.anchor_a.item_id)
            scoped_positions = {
                uid: position
                for uid, position in item_positions.items()
                if uid in component
            }
            scoped_offsets = {
                key: offset
                for key, offset in anchor_offsets.items()
                if key[0] in component
            }
            scoped_deformable = {
                uid for uid in (deformable_items or set()) if uid in component
            }
            scoped_vertices = {
                uid: vertices
                for uid, vertices in (deformable_vertices or {}).items()
                if uid in component
            }
            scoped_pivots = {
                uid: pivot
                for uid, pivot in (rotation_pivots or {}).items()
                if uid in component
            }
            scoped_endpoints = {
                key: endpoints
                for key, endpoints in (anchor_edge_endpoints or {}).items()
                if key[0] in component
            }
            scoped_sizes = {
                key: size
                for key, size in (anchor_sizes or {}).items()
                if key[0] in component
            }
            # Compute deformability while the trial constraint is still in the
            # graph: the solve below sees it, and removing it before this line
            # discarded vertex deltas for a polygon's first intra-object
            # constraint (#1317 senior review SR-003).
            active_deformable = _deform_active_items(
                self._constraints.values(), scoped_deformable, scoped_vertices
            )
            result = self.solve_anchored(
                item_positions=scoped_positions,
                anchor_offsets=scoped_offsets,
                pinned_items=set(pinned_items or set()) & component,
                max_iterations=50,
                tolerance=tolerance,
                deformable_items=scoped_deformable,
                deformable_vertices=scoped_vertices,
                rotation_pivots=scoped_pivots,
                anchor_edge_endpoints=scoped_endpoints,
                anchor_sizes=scoped_sizes,
            )
        finally:
            self.remove_constraint(temp.constraint_id)

        # Rebuild resolved anchor positions from deltas (translation, rotation
        # around the canonical pivot, and pure vertex deformation).
        resolved_item_pos: dict[UUID, tuple[float, float]] = dict(scoped_positions)
        for uid, (dx, dy) in result.item_deltas.items():
            base = scoped_positions[uid]
            resolved_item_pos[uid] = (base[0] + dx, base[1] + dy)
        resolved_vertex_pos: dict[tuple[UUID, int], tuple[float, float]] = {}
        if scoped_vertices:
            for uid, verts in scoped_vertices.items():
                if uid not in active_deformable:
                    continue
                for vi, (vx, vy) in enumerate(verts):
                    resolved_vertex_pos[(uid, vi)] = (vx, vy)
        if resolved_vertex_pos:
            for uid, vi in resolved_vertex_pos:
                item_dx, item_dy = result.item_deltas.get(uid, (0.0, 0.0))
                vx, vy = resolved_vertex_pos[(uid, vi)]
                resolved_vertex_pos[(uid, vi)] = (
                    vx + item_dx,
                    vy + item_dy,
                )
            for vk, (dx, dy) in result.vertex_deltas.items():
                if vk in resolved_vertex_pos:
                    vx, vy = resolved_vertex_pos[vk]
                    resolved_vertex_pos[vk] = (vx + dx, vy + dy)

        def _rotate_offset(
            uid: UUID, off: tuple[float, float]
        ) -> tuple[float, float]:
            delta_deg = result.item_rotation_deltas.get(uid, 0.0)
            if abs(delta_deg) < 1e-12 or uid not in scoped_pivots:
                return off
            ox, oy = scoped_pivots[uid]
            angle = math.radians(delta_deg)
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            vx, vy = off[0] - ox, off[1] - oy
            return (
                ox + cos_a * vx - sin_a * vy,
                oy + sin_a * vx + cos_a * vy,
            )

        def anchor_pos(anchor: AnchorRef) -> tuple[float, float] | None:
            uid = anchor.item_id
            if uid not in resolved_item_pos:
                return None
            if (
                uid in active_deformable
                and anchor.anchor_type in {AnchorType.CORNER, AnchorType.ENDPOINT}
            ):
                vp = resolved_vertex_pos.get((uid, anchor.anchor_index))
                if vp is not None:
                    return vp
            key = (uid, anchor.anchor_type, anchor.anchor_index)
            if (
                uid in active_deformable
                and anchor.anchor_type in EDGE_ANCHOR_TYPES
                and key in scoped_endpoints
            ):
                (t1, i1), (t2, i2) = scoped_endpoints[key]
                p1 = anchor_pos(AnchorRef(uid, t1, i1))
                p2 = anchor_pos(AnchorRef(uid, t2, i2))
                if p1 is not None and p2 is not None:
                    return ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
            off = scoped_offsets.get(key, (0.0, 0.0))
            off = _rotate_offset(uid, off)
            base = resolved_item_pos[uid]
            return base[0] + off[0], base[1] + off[1]

        def edge_angle_rad(anchor: AnchorRef) -> float | None:
            key = (anchor.item_id, anchor.anchor_type, anchor.anchor_index)
            ends = scoped_endpoints.get(key)
            if ends is None:
                return None
            (t1, i1), (t2, i2) = ends
            p1 = anchor_pos(AnchorRef(anchor.item_id, t1, i1))
            p2 = anchor_pos(AnchorRef(anchor.item_id, t2, i2))
            if p1 is None or p2 is None:
                return None
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            if math.hypot(dx, dy) < 1e-9:
                return None
            return math.atan2(dy, dx)

        def anchor_size(anchor: AnchorRef) -> float | None:
            key = (anchor.item_id, anchor.anchor_type, anchor.anchor_index)
            ends = scoped_endpoints.get(key)
            if ends is not None:
                (t1, i1), (t2, i2) = ends
                p1 = anchor_pos(AnchorRef(anchor.item_id, t1, i1))
                p2 = anchor_pos(AnchorRef(anchor.item_id, t2, i2))
                if p1 is None or p2 is None:
                    return None
                return math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if key in scoped_sizes:
                return float(scoped_sizes[key])
            return None

        conflicting: list[UUID] = []
        for cid, c in self._constraints.items():
            if c.constraint_type == ConstraintType.FIXED:
                # FIXED is enforced by the pre-pass, not a movable residual.
                continue
            # Only constraints inside the trial's component can be affected by
            # it; the rest were never variables of this solve.
            ids = {c.anchor_a.item_id, c.anchor_b.item_id}
            if c.anchor_c is not None:
                ids.add(c.anchor_c.item_id)
            if ids.isdisjoint(component):
                continue
            err = constraint_scalar_residual(
                c,
                anchor_pos,
                edge_angle_rad=edge_angle_rad,
                anchor_size=anchor_size,
            )
            if err is None:
                continue
            if err > tolerance:
                conflicting.append(cid)
        return conflicting

    def retarget_fixed_constraints(
        self, item_positions: dict[UUID, tuple[float, float]]
    ) -> int:
        """Pin every ``FIXED`` constraint to the *loaded* item's own frame.

        A FIXED target is an ``item.pos()`` in the solver's frame.  The shape
        serializers fold that Qt translation into the geometry (a rectangle's
        saved ``x`` is ``pos + rect.x``; the same holds for polygons,
        polylines, ellipses, circles and curves), so after a reload the item's
        ``pos()`` is the shape's local origin — **not** the value the target was
        captured from.  Keeping a saved target therefore moves a locked item on
        its first drag after reopening (round-2 review P0); only the loaded
        position names a frame that exists now.

        Legacy files (before #655) have no target at all, and are repaired by
        the same rule.  A FIXED whose item is not in the scene is dangling (its
        delete path failed); it is dropped rather than left pinning a frame that
        no longer exists.  Returns the number of constraints (re)targeted.
        """
        retargeted = 0
        dangling: list[UUID] = []
        for constraint in self._constraints.values():
            if constraint.constraint_type != ConstraintType.FIXED:
                continue
            position = item_positions.get(constraint.anchor_a.item_id)
            if position is None:
                dangling.append(constraint.constraint_id)
                continue
            constraint.target_x, constraint.target_y = position
            retargeted += 1
        for constraint_id in dangling:
            _log.warning(
                "Dropping FIXED constraint %s: its item is not in the loaded plan",
                constraint_id,
            )
            self.remove_constraint(constraint_id)
        return retargeted

    def corner_edit_is_blocked(
        self,
        item_id: UUID,
        vertex_index: int,
        *,
        closed: bool,
        rectangle: bool,
        vertex_count: int,
    ) -> bool:
        """True if replacing corner *vertex_index* would break a constraint.

        A corner edit replaces one vertex with several, so it can only preserve:

        * indexed anchors **after** the edited vertex — they renumber by the
          inserted count (:py:meth:`apply_corner_edit` does that);
        * edge anchors that are not incident to the corner — their endpoints
          and index survive.

        It cannot preserve the edited vertex itself (it no longer exists) or
        either incident edge (both are shortened and one is split).  A
        rectangle is stricter: its ``EDGE_*`` anchors are typed, not indexed,
        and no mapping onto polygon edge indices exists, so any edge anchor
        blocks the conversion.  The ``vertex_index`` for a rectangle is its
        ANCHOR index (TL, TR, BL, BR), not the corner-edit order (TL, TR, BR,
        BL); the caller maps it with ``RECT_CORNER_POLYGON_ORDER``.  All other
        corners of the same item stay editable — the old item-wide check
        refused them (owner manual test 2026-10-31).
        """
        vertex_types = {AnchorType.CORNER, AnchorType.ENDPOINT}
        for cid in self._adjacency.get(item_id, set()):
            constraint = self._constraints.get(cid)
            if constraint is None:
                continue
            for ref in (constraint.anchor_a, constraint.anchor_b, constraint.anchor_c):
                if ref is None or ref.item_id != item_id:
                    continue
                if ref.anchor_type in vertex_types:
                    if ref.anchor_index == vertex_index:
                        return True
                elif ref.anchor_type in EDGE_ANCHOR_TYPES:
                    if rectangle:
                        return True
                    if closed and vertex_count > 0:
                        incident = {
                            (vertex_index - 1) % vertex_count,
                            vertex_index,
                        }
                    else:
                        incident = {vertex_index - 1, vertex_index}
                    if ref.anchor_index in incident:
                        return True
        return False

    def apply_corner_edit(
        self,
        item_id: UUID,
        vertex_index: int,
        inserted_count: int,
        *,
        rectangle: bool = False,
    ) -> None:
        """Renumber indexed anchors after *inserted_count* points replace a corner.

        The edited vertex becomes ``inserted_count`` vertices, so every later
        vertex and every later edge moves by ``inserted_count - 1``.  The two
        incident edges keep their indices (they are shortened, and
        :py:meth:`corner_edit_is_blocked` refused the edit if either carried a
        constraint).  Callers capture :py:meth:`capture_topology_state` before
        the first application and restore it on undo.

        A rectangle is special: its corner anchors are numbered TL, TR, BL, BR
        while the replacement polygon's vertices are TL, TR, BR, BL
        (``RECT_CORNER_POLYGON_ORDER``).  Every surviving corner anchor is
        rewritten to its polygon index (plus the inserted shift) rather than
        shifted in place — shifting 2 and 3 as if they were adjacent silently
        moved a bottom-edge constraint to the wrong corner.
        """
        if rectangle:
            from open_garden_planner.core.measure_snapper import (
                RECT_CORNER_POLYGON_ORDER,
            )

            for cid in self._adjacency.get(item_id, set()):
                constraint = self._constraints.get(cid)
                if constraint is None:
                    continue
                for anchor in (
                    constraint.anchor_a,
                    constraint.anchor_b,
                    constraint.anchor_c,
                ):
                    if (
                        anchor is None
                        or anchor.item_id != item_id
                        or anchor.anchor_type != AnchorType.CORNER
                    ):
                        continue
                    old = anchor.anchor_index
                    if not 0 <= old < len(RECT_CORNER_POLYGON_ORDER):
                        continue
                    polygon_index = RECT_CORNER_POLYGON_ORDER[old]
                    anchor.anchor_index = (
                        polygon_index + inserted_count - 1
                        if polygon_index > vertex_index
                        else polygon_index
                    )
            return
        self.shift_vertex_indices(
            item_id, vertex_index + 1, inserted_count - 1
        )

    def has_item_constraint(self, item_id: UUID) -> bool:
        """True if any constraint references *item_id* at all."""
        return bool(self._adjacency.get(item_id))

    def clear(self) -> None:
        """Remove all constraints."""
        self._constraints.clear()
        self._adjacency.clear()

    def replace_from_list(self, data: list[dict[str, Any]]) -> None:
        """Make THIS graph equal to :py:meth:`from_list` of ``data``, in place.

        Callers hold the scene's graph object (and its ``constraints`` dict), so a
        restore must not swap the object; an agent's trial writes the saved list back
        through this (#825).
        """
        fresh = ConstraintGraph.from_list(data)
        self.clear()
        self._constraints.update(fresh._constraints)
        self._adjacency.update(fresh._adjacency)
