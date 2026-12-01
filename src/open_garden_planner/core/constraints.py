"""Distance and alignment constraint data model and solver for CAD precision.

Provides a constraint graph and iterative Gauss-Seidel relaxation solver
that resolves distance and alignment constraints between object anchor points.
"""

from __future__ import annotations

import logging
import math
from collections import deque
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

#: Incidence constraints are those whose residual is a distance from a line,
#: a circle, or a tangency condition rather than a plain anchor-to-anchor gap.
INCIDENCE_TYPES = frozenset(
    {
        ConstraintType.POINT_ON_EDGE,
        ConstraintType.POINT_ON_CIRCLE,
        ConstraintType.TANGENT,
    }
)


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
    conflict dialog still appears.  Returns ``None`` for types this helper does
    not model (rotation-only types are skipped earlier).
    """
    kind = constraint.constraint_type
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
        point_c = (cx, cy) if cx is not None and cy is not None else None
        return incidence_error(
            kind,
            (ax, ay),
            (bx, by),
            point_c,
            constraint.target_distance,
        )
    if kind == ConstraintType.ANGLE:
        if cx is None or cy is None:
            return None
        ba_x, ba_y = ax - bx, ay - by
        bc_x, bc_y = cx - bx, cy - by
        ba_len = math.hypot(ba_x, ba_y)
        bc_len = math.hypot(bc_x, bc_y)
        if ba_len < 1e-6 or bc_len < 1e-6:
            # Collapsed ray -> undefined angle, never feasible (#1127).
            return 1e6
        cos_val = max(-1.0, min(1.0, (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len)))
        return abs(math.acos(cos_val) - math.radians(constraint.target_distance)) * 100.0
    return None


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
        degrees of freedom.  Rigid items have 2 DOF (X/Y translation).
        Deformable items (polygon/polyline) have 2*vertex_count DOF.

        Args:
            item_positions: Current positions of items {item_id: (x, y)}.
            deformable_vertex_counts: Number of vertices for deformable
                items.  Items not in this dict are treated as rigid (2 DOF).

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

            # DOF: rigid items = 2 (X,Y); deformable = 2 * num_vertices
            n_vertices = vc.get(item_id)
            max_connections = n_vertices if n_vertices is not None else 2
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
    ) -> SolverResult:
        """Solve constraints using actual anchor positions for distance computation.

        Unlike solve(), this method uses resolved anchor offsets relative to
        item positions to compute accurate anchor-to-anchor distances.
        For rigid items, corrections move the whole item.  For deformable items
        (polygon/polyline), corrections on vertex anchors (CORNER/ENDPOINT) move
        individual vertices, enabling multi-point alignment.

        Args:
            item_positions: Current item positions {item_id: (x, y)}.
            anchor_offsets: Pre-computed anchor offsets relative to item pos().
                Key is (item_id, anchor_type, anchor_index).
                Value is (offset_x, offset_y) such that
                anchor_pos = item_pos + offset.
            pinned_items: Items that should not move.
            max_iterations: Maximum solver iterations.
            tolerance: Convergence tolerance in scene units (cm).
            deformable_items: Item IDs whose individual vertices can be moved
                independently (polygons, polylines).
            deformable_vertices: Scene-space vertex positions for deformable
                items.  Key is item_id, value is list of (x, y) tuples.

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

        # ── Vertex-level deformation setup ──────────────────────────────
        _VERTEX_TYPES = {AnchorType.CORNER, AnchorType.ENDPOINT}
        _potential_deformable = deformable_items or set()
        vertex_pos: dict[tuple[UUID, int], list[float]] = {}
        deformable_vkeys: dict[UUID, list[tuple[UUID, int]]] = {}
        original_vertex_pos: dict[tuple[UUID, int], tuple[float, float]] = {}
        if deformable_vertices:
            for uid, verts in deformable_vertices.items():
                keys: list[tuple[UUID, int]] = []
                for vi, (vx, vy) in enumerate(verts):
                    vk = (uid, vi)
                    vertex_pos[vk] = [vx, vy]
                    original_vertex_pos[vk] = (vx, vy)
                    keys.append(vk)
                deformable_vkeys[uid] = keys

        # Only use per-vertex DOF for items with 2+ distinct vertex anchors
        # constrained.  Items with 1 vertex constraint translate rigidly — this
        # preserves shape when the user snaps a single vertex (the whole item
        # glides to satisfy the constraint rather than deforming).
        vertex_constraint_counts: dict[UUID, set[int]] = {}
        for c in self._constraints.values():
            for ref in (c.anchor_a, c.anchor_b):
                if (
                    ref.item_id in _potential_deformable
                    and ref.anchor_type in _VERTEX_TYPES
                ):
                    vertex_constraint_counts.setdefault(ref.item_id, set()).add(
                        ref.anchor_index
                    )
        # An item is treated as deformable only if 2+ distinct vertices are constrained
        deformable: set[UUID] = {
            uid
            for uid, idxs in vertex_constraint_counts.items()
            if len(idxs) >= 2
        }

        def _is_vtx(item_id: UUID, anchor: AnchorRef) -> bool:
            """True if this anchor targets a deformable vertex."""
            return (
                item_id in deformable
                and anchor.anchor_type in _VERTEX_TYPES
                and (item_id, anchor.anchor_index) in vertex_pos
            )

        def _anchor_pos(
            item_id: UUID, anchor: AnchorRef, off: tuple[float, float]
        ) -> tuple[float, float]:
            """Get current scene-space position of an anchor."""
            if _is_vtx(item_id, anchor):
                vp = vertex_pos[(item_id, anchor.anchor_index)]
                return vp[0], vp[1]
            return positions[item_id][0] + off[0], positions[item_id][1] + off[1]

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
            off: tuple[float, float],
            tx: float,
            ty: float,
        ) -> None:
            """Set an anchor to an absolute scene position."""
            if _is_vtx(item_id, anchor):
                vp = vertex_pos[(item_id, anchor.anchor_index)]
                vp[0] = tx
                vp[1] = ty
            else:
                old_x, old_y = positions[item_id][0], positions[item_id][1]
                positions[item_id][0] = tx - off[0]
                positions[item_id][1] = ty - off[1]
                ddx = positions[item_id][0] - old_x
                ddy = positions[item_id][1] - old_y
                for vk in deformable_vkeys.get(item_id, []):
                    vertex_pos[vk][0] += ddx
                    vertex_pos[vk][1] += ddy

        over_constrained = self.is_over_constrained(
            item_positions,
            deformable_vertex_counts={
                uid: len(verts) for uid, verts in (deformable_vertices or {}).items()
            }
            or None,
        )

        rotation_deltas: dict[UUID, float] = {}
        max_error = float("inf")
        iterations_used = 0
        # Self-constraints on rigid items: measured, never moved (see the guard
        # below).  Newton must not receive them either — their residual is
        # translation-invariant, so it would sit as a constant floor on max|F| and
        # stop Armijo from refining the other constraints (#670 round-6 review).
        skipped_constraint_ids: set[UUID] = set()
        # The best residual among skipped constraints: a constant floor that
        # Newton cannot improve (it never receives those constraints).
        skipped_floor = 0.0

        def _current_max_residual() -> float:
            worst = 0.0
            for c in self._constraints.values():
                if c.constraint_type == ConstraintType.FIXED:
                    continue
                cid_a = c.anchor_a.item_id
                cid_b = c.anchor_b.item_id
                if cid_a not in positions or cid_b not in positions:
                    continue
                ka = (cid_a, c.anchor_a.anchor_type, c.anchor_a.anchor_index)
                kb = (cid_b, c.anchor_b.anchor_type, c.anchor_b.anchor_index)
                cax, cay = _anchor_pos(cid_a, c.anchor_a, anchor_offsets.get(ka, (0.0, 0.0)))
                cbx, cby = _anchor_pos(cid_b, c.anchor_b, anchor_offsets.get(kb, (0.0, 0.0)))
                ccx = ccy = None
                if c.anchor_c is not None:
                    cid_c = c.anchor_c.item_id
                    if cid_c not in positions:
                        continue
                    kc = (cid_c, c.anchor_c.anchor_type, c.anchor_c.anchor_index)
                    ccx, ccy = _anchor_pos(
                        cid_c, c.anchor_c, anchor_offsets.get(kc, (0.0, 0.0))
                    )
                res = _static_self_residual(c, cax, cay, cbx, cby, ccx, ccy)
                if res is not None and res > worst:
                    worst = res
            return worst

        for iteration in range(max_iterations):
            max_error = 0.0

            for constraint in self._constraints.values():
                id_a = constraint.anchor_a.item_id
                id_b = constraint.anchor_b.item_id

                if id_a not in positions or id_b not in positions:
                    continue

                # FIXED constraints are handled entirely in the pre-pass above.
                if constraint.constraint_type == ConstraintType.FIXED:
                    continue

                # A self-constraint on a RIGID item cannot be satisfied by
                # moving the item: both anchors translate together, so every
                # solver iteration re-applies the full correction and the shape
                # drifts by metres (measured: a 200 cm edge edited to 400 moved a
                # rectangle by -4000 cm).  Only vertex-deformable items
                # (polygon/polyline) have per-anchor DOF.  A rigid item's size
                # changes through a resize command, not here.  The residual is
                # still MEASURED (never moved), so validate_constraint() can
                # refuse a self-constraint the solver cannot enforce and the
                # conflict dialog still fires (round-6 review P1).
                same_rigid_item = id_a == id_b and (
                    constraint.anchor_c is None or constraint.anchor_c.item_id == id_a
                )
                any_deformable_anchor = (
                    _is_vtx(id_a, constraint.anchor_a)
                    or _is_vtx(id_b, constraint.anchor_b)
                    or (
                        constraint.anchor_c is not None
                        and _is_vtx(constraint.anchor_c.item_id, constraint.anchor_c)
                    )
                )
                if same_rigid_item and not any_deformable_anchor:
                    skipped_constraint_ids.add(constraint.constraint_id)
                    key_a = (
                        id_a,
                        constraint.anchor_a.anchor_type,
                        constraint.anchor_a.anchor_index,
                    )
                    key_b = (
                        id_b,
                        constraint.anchor_b.anchor_type,
                        constraint.anchor_b.anchor_index,
                    )
                    ax, ay = _anchor_pos(
                        id_a, constraint.anchor_a, anchor_offsets.get(key_a, (0.0, 0.0))
                    )
                    bx, by = _anchor_pos(
                        id_b, constraint.anchor_b, anchor_offsets.get(key_b, (0.0, 0.0))
                    )
                    cx = cy = None
                    if constraint.anchor_c is not None:
                        key_c = (
                            constraint.anchor_c.item_id,
                            constraint.anchor_c.anchor_type,
                            constraint.anchor_c.anchor_index,
                        )
                        cx, cy = _anchor_pos(
                            constraint.anchor_c.item_id,
                            constraint.anchor_c,
                            anchor_offsets.get(key_c, (0.0, 0.0)),
                        )
                    residual = _static_self_residual(
                        constraint, ax, ay, bx, by, cx, cy
                    )
                    if residual is not None:
                        max_error = max(max_error, residual)
                        skipped_floor = max(skipped_floor, residual)
                    continue

                # Get anchor offsets for this constraint's endpoints
                key_a = (
                    id_a,
                    constraint.anchor_a.anchor_type,
                    constraint.anchor_a.anchor_index,
                )
                key_b = (
                    id_b,
                    constraint.anchor_b.anchor_type,
                    constraint.anchor_b.anchor_index,
                )

                off_a = anchor_offsets.get(key_a, (0.0, 0.0))
                off_b = anchor_offsets.get(key_b, (0.0, 0.0))

                # Compute actual anchor positions (vertex-aware)
                ax, ay = _anchor_pos(id_a, constraint.anchor_a, off_a)
                bx, by = _anchor_pos(id_b, constraint.anchor_b, off_b)

                a_pinned = id_a in pinned_items
                b_pinned = id_b in pinned_items

                if constraint.constraint_type == ConstraintType.HORIZONTAL:
                    # Enforce same Y coordinate for anchors
                    diff = by - ay
                    error = abs(diff)
                    max_error = max(max_error, error)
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

                if constraint.constraint_type == ConstraintType.VERTICAL:
                    # Enforce same X coordinate for anchors
                    diff = bx - ax
                    error = abs(diff)
                    max_error = max(max_error, error)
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

                if constraint.constraint_type == ConstraintType.HORIZONTAL_DISTANCE:
                    # Enforce |bx - ax| = target_distance; Y is free
                    current_dx = bx - ax
                    current_abs = abs(current_dx)
                    error = abs(current_abs - constraint.target_distance)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    sign = 1.0 if current_dx >= 0 else -1.0
                    target_dx = sign * constraint.target_distance
                    correction_x = target_dx - current_dx
                    if a_pinned:
                        _move(id_b, constraint.anchor_b, correction_x, 0.0)
                    elif b_pinned:
                        _move(id_a, constraint.anchor_a, -correction_x, 0.0)
                    else:
                        _move(id_a, constraint.anchor_a, -correction_x / 2.0, 0.0)
                        _move(id_b, constraint.anchor_b, correction_x / 2.0, 0.0)
                    continue

                if constraint.constraint_type == ConstraintType.VERTICAL_DISTANCE:
                    # Enforce |by - ay| = target_distance; X is free
                    current_dy = by - ay
                    current_abs = abs(current_dy)
                    error = abs(current_abs - constraint.target_distance)
                    max_error = max(max_error, error)
                    if a_pinned and b_pinned:
                        continue
                    sign = 1.0 if current_dy >= 0 else -1.0
                    target_dy = sign * constraint.target_distance
                    correction_y = target_dy - current_dy
                    if a_pinned:
                        _move(id_b, constraint.anchor_b, 0.0, correction_y)
                    elif b_pinned:
                        _move(id_a, constraint.anchor_a, 0.0, -correction_y)
                    else:
                        _move(id_a, constraint.anchor_a, 0.0, -correction_y / 2.0)
                        _move(id_b, constraint.anchor_b, 0.0, correction_y / 2.0)
                    continue

                if constraint.constraint_type == ConstraintType.ANGLE:
                    # ANGLE constraint: fix angle A-B-C at vertex B.
                    # anchor_b is the vertex; anchor_a and anchor_c are the two rays.
                    if constraint.anchor_c is None:
                        continue
                    id_c = constraint.anchor_c.item_id
                    if id_c not in positions:
                        continue
                    key_c = (
                        id_c,
                        constraint.anchor_c.anchor_type,
                        constraint.anchor_c.anchor_index,
                    )
                    off_c = anchor_offsets.get(key_c, (0.0, 0.0))
                    cx, cy = _anchor_pos(id_c, constraint.anchor_c, off_c)

                    # Vectors from vertex B to A and B to C
                    ba_x, ba_y = ax - bx, ay - by
                    bc_x, bc_y = cx - bx, cy - by
                    ba_len = math.sqrt(ba_x * ba_x + ba_y * ba_y)
                    bc_len = math.sqrt(bc_x * bc_x + bc_y * bc_y)
                    if ba_len < 1e-6 or bc_len < 1e-6:
                        # A collapsed ray has no defined angle (#1127): never
                        # report convergence when the solver shrank a ray to 0.
                        max_error = max(max_error, 1e6)
                        continue

                    # Unsigned angle between BA and BC in radians
                    cos_val = (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len)
                    cos_val = max(-1.0, min(1.0, cos_val))
                    current_angle = math.acos(cos_val)

                    target_rad = math.radians(constraint.target_distance)
                    angle_error = current_angle - target_rad
                    max_error = max(max_error, abs(angle_error) * 100)

                    if abs(angle_error) < 1e-6:
                        continue

                    # Signed cross product (BA × BC) determines rotation direction.
                    # If cross >= 0: BC is CCW from BA when viewed from B.
                    # Rotation correction: bring A and C symmetrically towards target angle.
                    cross = ba_x * bc_y - ba_y * bc_x
                    cross_sign = 1.0 if cross >= 0.0 else -1.0

                    c_pinned = id_c in pinned_items

                    # Rotation amounts (radians) for items A and C around vertex B.
                    # Positive = CW in Qt scene (Y-down), negative = CCW.
                    # Formula: delta_a =  angle_error/2 * cross_sign
                    #          delta_c = -angle_error/2 * cross_sign
                    # (angle_error > 0 means current > target, i.e. close the angle)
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
                        continue  # Both A and C pinned; cannot fix

                    # Rotate item A's anchor position around B by delta_a
                    if abs(delta_a) > 1e-9:
                        cos_a, sin_a = math.cos(delta_a), math.sin(delta_a)
                        new_ra_x = cos_a * ba_x - sin_a * ba_y
                        new_ra_y = sin_a * ba_x + cos_a * ba_y
                        _move(
                            id_a, constraint.anchor_a, new_ra_x - ba_x, new_ra_y - ba_y
                        )

                    # Rotate item C's anchor position around B by delta_c
                    if abs(delta_c) > 1e-9:
                        cos_c, sin_c = math.cos(delta_c), math.sin(delta_c)
                        new_rc_x = cos_c * bc_x - sin_c * bc_y
                        new_rc_y = sin_c * bc_x + cos_c * bc_y
                        _move(
                            id_c, constraint.anchor_c, new_rc_x - bc_x, new_rc_y - bc_y
                        )
                    continue

                if constraint.constraint_type == ConstraintType.SYMMETRY_HORIZONTAL:
                    # Mirror A and B across the horizontal axis y = target_distance.
                    # Enforces: bx = ax  AND  ay + by = 2 * axis_y
                    axis_y = constraint.target_distance
                    # X synchronisation: bx should equal ax
                    x_error = bx - ax
                    # Y symmetry: ay + by should equal 2 * axis_y
                    y_sum_error = ay + by - 2.0 * axis_y

                    sym_error = math.sqrt(x_error**2 + y_sum_error**2)
                    max_error = max(max_error, sym_error)

                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        _set_pos(
                            id_b, constraint.anchor_b, off_b, ax, 2.0 * axis_y - ay
                        )
                    elif b_pinned:
                        _set_pos(
                            id_a, constraint.anchor_a, off_a, bx, 2.0 * axis_y - by
                        )
                    else:
                        _move(
                            id_a, constraint.anchor_a, x_error / 2.0, -y_sum_error / 2.0
                        )
                        _move(
                            id_b,
                            constraint.anchor_b,
                            -x_error / 2.0,
                            -y_sum_error / 2.0,
                        )
                    continue

                if constraint.constraint_type == ConstraintType.SYMMETRY_VERTICAL:
                    # Mirror A and B across the vertical axis x = target_distance.
                    # Enforces: by = ay  AND  ax + bx = 2 * axis_x
                    axis_x = constraint.target_distance
                    # Y synchronisation: by should equal ay
                    y_error = by - ay
                    # X symmetry: ax + bx should equal 2 * axis_x
                    x_sum_error = ax + bx - 2.0 * axis_x

                    sym_error = math.sqrt(y_error**2 + x_sum_error**2)
                    max_error = max(max_error, sym_error)

                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        _set_pos(
                            id_b, constraint.anchor_b, off_b, 2.0 * axis_x - ax, ay
                        )
                    elif b_pinned:
                        _set_pos(
                            id_a, constraint.anchor_a, off_a, 2.0 * axis_x - bx, by
                        )
                    else:
                        _move(
                            id_a, constraint.anchor_a, -x_sum_error / 2.0, y_error / 2.0
                        )
                        _move(
                            id_b,
                            constraint.anchor_b,
                            -x_sum_error / 2.0,
                            -y_error / 2.0,
                        )
                    continue

                if constraint.constraint_type == ConstraintType.COINCIDENT:
                    # Force both anchors to the same position.
                    dx = bx - ax
                    dy = by - ay
                    error = math.sqrt(dx * dx + dy * dy)
                    max_error = max(max_error, error)
                    if error < 1e-9:
                        continue
                    if a_pinned and b_pinned:
                        continue
                    elif a_pinned:
                        _set_pos(id_b, constraint.anchor_b, off_b, ax, ay)
                    elif b_pinned:
                        _set_pos(id_a, constraint.anchor_a, off_a, bx, by)
                    elif (
                        _is_vtx(id_a, constraint.anchor_a)
                        and _is_vtx(id_b, constraint.anchor_b)
                        and id_a != id_b
                    ):
                        # Both sides are deformable vertices on different items.
                        # Move only anchor_a toward anchor_b so the reference item
                        # (B) stays in place — matching the CAD convention that
                        # "A is constrained to B" means A moves, not both.
                        _set_pos(id_a, constraint.anchor_a, off_a, bx, by)
                    else:
                        # Default CAD convention: A is constrained to B → A moves, B stays.
                        _set_pos(id_a, constraint.anchor_a, off_a, bx, by)
                    continue

                if constraint.constraint_type == ConstraintType.POINT_ON_EDGE:
                    # Project anchor_a onto the infinite line defined by anchor_b → anchor_c.
                    if constraint.anchor_c is None:
                        continue
                    id_c = constraint.anchor_c.item_id
                    if id_c not in positions:
                        continue
                    key_c = (
                        id_c,
                        constraint.anchor_c.anchor_type,
                        constraint.anchor_c.anchor_index,
                    )
                    off_c = anchor_offsets.get(key_c, (0.0, 0.0))
                    # #670 cause 5: C may be a deformable vertex that an earlier
                    # constraint in this same solve just moved.  Reading its
                    # pre-solve ``pos + offset`` projected the point onto the
                    # old edge; the vertex-aware helper follows the deformation.
                    cx, cy = _anchor_pos(id_c, constraint.anchor_c, off_c)

                    edx, edy = cx - bx, cy - by
                    line_len_sq = edx * edx + edy * edy
                    if line_len_sq < 1e-12:
                        continue
                    t = ((ax - bx) * edx + (ay - by) * edy) / line_len_sq
                    proj_x = bx + t * edx
                    proj_y = by + t * edy

                    projected_error = incidence_error(
                        constraint.constraint_type,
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
                    max_error = max(max_error, error)
                    if error < 1e-9:
                        continue
                    if not a_pinned:
                        _set_pos(id_a, constraint.anchor_a, off_a, proj_x, proj_y)
                    continue

                if constraint.constraint_type == ConstraintType.POINT_ON_CIRCLE:
                    # Project anchor_a onto circle centred at anchor_b with radius = target_distance.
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
                        constraint.constraint_type,
                        (ax, ay),
                        (bx, by),
                        None,
                        constraint.target_distance,
                    )
                    error = (
                        math.hypot(ax - proj_x, ay - proj_y)
                        if measured_error is None
                        else measured_error
                    )
                    max_error = max(max_error, error)
                    if error < 1e-9:
                        continue
                    if not a_pinned:
                        _set_pos(id_a, constraint.anchor_a, off_a, proj_x, proj_y)
                    continue

                if constraint.constraint_type == ConstraintType.TANGENT:
                    # Tangent at the contact: the edge (anchor_a→anchor_c) is
                    # perpendicular to the radius (anchor_b−anchor_a). Residual is
                    # the radius projected onto the edge direction; == 0 at 90°.
                    # Paired with POINT_ON_CIRCLE this is non-degenerate (this
                    # gradient is along the edge, orthogonal to the radial one).
                    if constraint.anchor_c is None:
                        continue
                    id_c = constraint.anchor_c.item_id
                    if id_c not in positions:
                        continue
                    key_c = (
                        id_c,
                        constraint.anchor_c.anchor_type,
                        constraint.anchor_c.anchor_index,
                    )
                    off_c = anchor_offsets.get(key_c, (0.0, 0.0))
                    cx, cy = _anchor_pos(id_c, constraint.anchor_c, off_c)
                    edx, edy = cx - ax, cy - ay  # edge = anchor_c − anchor_a
                    edge_len = math.sqrt(edx * edx + edy * edy)
                    if edge_len < 1e-9:
                        continue
                    ex, ey = edx / edge_len, edy / edge_len  # unit edge
                    residual = incidence_error(
                        constraint.constraint_type,
                        (ax, ay),
                        (bx, by),
                        (cx, cy),
                        constraint.target_distance,
                    )
                    # Keep the signed version for the correction below.
                    error = (bx - ax) * ex + (by - ay) * ey
                    if residual is None:
                        residual = abs(error)
                    max_error = max(max_error, residual)
                    if abs(error) < 1e-9:
                        continue
                    # Closed-form correction (error is linear in a rigid shift):
                    # moving the *line* (A & C) by error·ê drives the radius
                    # projection to 0; moving the *circle* (B) by −error·ê does
                    # the same. A deformable A-vertex would change the edge
                    # direction, breaking this linearisation — defer to Newton.
                    a_is_vtx = _is_vtx(id_a, constraint.anchor_a)
                    if not a_pinned and not a_is_vtx:
                        _move(id_a, constraint.anchor_a, error * ex, error * ey)
                    elif not b_pinned:
                        _move(id_b, constraint.anchor_b, -error * ex, -error * ey)
                    continue

                if constraint.constraint_type in (
                    ConstraintType.PARALLEL,
                    ConstraintType.PERPENDICULAR,
                    ConstraintType.EQUAL,
                ):
                    # PARALLEL / PERPENDICULAR / EQUAL: rotation/size-only constraints.
                    # Position solver skips these; changes are applied at creation time.
                    continue

                # DISTANCE / EDGE_LENGTH constraint
                dx = bx - ax
                dy = by - ay
                current_dist = math.sqrt(dx * dx + dy * dy)

                error = abs(current_dist - constraint.target_distance)
                max_error = max(max_error, error)

                if current_dist < 1e-9:
                    dx = 1.0
                    dy = 0.0
                    current_dist = 1.0

                correction = constraint.target_distance - current_dist
                nx = dx / current_dist
                ny = dy / current_dist

                if a_pinned and b_pinned:
                    continue
                elif a_pinned:
                    _move(id_b, constraint.anchor_b, correction * nx, correction * ny)
                elif b_pinned:
                    _move(id_a, constraint.anchor_a, -correction * nx, -correction * ny)
                elif constraint.constraint_type == ConstraintType.EDGE_LENGTH:
                    # Keep the second endpoint as the reference for direct edge edits.
                    # This matches the CAD convention used elsewhere: A is constrained
                    # to B, so A moves while B stays put.
                    _move(id_a, constraint.anchor_a, -correction * nx, -correction * ny)
                else:
                    half = correction / 2.0
                    _move(id_a, constraint.anchor_a, -half * nx, -half * ny)
                    _move(id_b, constraint.anchor_b, half * nx, half * ny)

            iterations_used = iteration + 1
            if max_error <= tolerance:
                # Re-check all constraints on the final positions of this sweep:
                # a later constraint in the sweep may have disturbed an earlier one
                # (e.g. a distance edit collapsing an ANGLE ray to zero).
                max_error = max(max_error, _current_max_residual())
                if max_error <= tolerance:
                    break

        # ── Newton-Raphson refinement ──────────────────────────────────────
        # Gauss-Seidel resolves constraints by alternating 1D projections; for
        # coupled systems (e.g. two EDGE_LENGTHs sharing a vertex) that cannot
        # find the true 2D feasible point.  Run a damped Newton refinement on
        # the remaining residuals so the solver actually converges on the
        # intersection set.  See docs §8.12 and ADR-012.
        if max_error > tolerance:
            from open_garden_planner.core.constraint_solver_newton import (
                newton_refine,
            )

            _, refined_err = newton_refine(
                positions=positions,
                vertex_pos=vertex_pos,
                anchor_offsets=anchor_offsets,
                deformable_items=deformable,
                deformable_vkeys=deformable_vkeys,
                constraints=[
                    c
                    for c in self._constraints.values()
                    if c.constraint_id not in skipped_constraint_ids
                ],
                pinned_items=pinned_items,
                tol=tolerance,
            )
            max_error = min(max_error, refined_err)
            # Newton refined only the constraints it was given; the skipped
            # self-constraints and final-state residuals must survive it.
            max_error = max(max_error, _current_max_residual(), skipped_floor)
        else:
            max_error = max(max_error, _current_max_residual(), skipped_floor)

        item_deltas: dict[UUID, tuple[float, float]] = {}
        for uid, pos in positions.items():
            if uid in pinned_items:
                continue
            orig = original_positions[uid]
            delta_x = pos[0] - orig[0]
            delta_y = pos[1] - orig[1]
            if abs(delta_x) > SOLVER_NOISE_FLOOR_CM or abs(delta_y) > SOLVER_NOISE_FLOOR_CM:
                item_deltas[uid] = (delta_x, delta_y)

        # Compute vertex deltas for deformable items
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
            result = self.solve_anchored(
                item_positions=scoped_positions,
                anchor_offsets=scoped_offsets,
                pinned_items=set(pinned_items or set()) & component,
                max_iterations=max_iterations,
                tolerance=tolerance,
                deformable_items=scoped_deformable,
                deformable_vertices=scoped_vertices,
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
            result = self.solve_anchored(
                item_positions=scoped_positions,
                anchor_offsets=scoped_offsets,
                pinned_items=set(pinned_items or set()) & component,
                max_iterations=50,
                tolerance=tolerance,
                deformable_items=scoped_deformable,
                deformable_vertices=scoped_vertices,
            )
        finally:
            self.remove_constraint(temp.constraint_id)

        # Rebuild resolved anchor positions from deltas
        resolved_item_pos: dict[UUID, tuple[float, float]] = dict(scoped_positions)
        for uid, (dx, dy) in result.item_deltas.items():
            base = scoped_positions[uid]
            resolved_item_pos[uid] = (base[0] + dx, base[1] + dy)
        resolved_vertex_pos: dict[tuple[UUID, int], tuple[float, float]] = {}
        if scoped_vertices:
            for uid, verts in scoped_vertices.items():
                for vi, (vx, vy) in enumerate(verts):
                    resolved_vertex_pos[(uid, vi)] = (vx, vy)
        if resolved_vertex_pos:
            # #670 cause 3: rebuild EVERY vertex from its resolved item position
            # plus its pure vertex delta.  The old loop only touched vertices
            # that had a vertex delta, so a polygon that translated rigidly (no
            # deformation at all) was evaluated at its pre-solve position and its
            # satisfied constraints looked violated.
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

        def anchor_pos(anchor: AnchorRef) -> tuple[float, float]:
            if (
                scoped_deformable
                and anchor.item_id in scoped_deformable
                and anchor.anchor_type in {AnchorType.CORNER, AnchorType.ENDPOINT}
            ):
                vp = resolved_vertex_pos.get((anchor.item_id, anchor.anchor_index))
                if vp is not None:
                    return vp
            off = scoped_offsets.get(
                (anchor.item_id, anchor.anchor_type, anchor.anchor_index), (0.0, 0.0)
            )
            base = resolved_item_pos.get(anchor.item_id, (0.0, 0.0))
            return base[0] + off[0], base[1] + off[1]

        conflicting: list[UUID] = []
        for cid, c in self._constraints.items():
            if c.constraint_type in (
                ConstraintType.PARALLEL,
                ConstraintType.PERPENDICULAR,
                ConstraintType.EQUAL,
                ConstraintType.FIXED,
            ):
                # Rotation-only and pinning types aren't meaningfully evaluated
                # from positions alone — skip.
                continue
            # Only constraints inside the trial's component can be affected by
            # it; the rest were never variables of this solve.
            if c.anchor_a.item_id not in component and c.anchor_b.item_id not in component:
                continue
            ax, ay = anchor_pos(c.anchor_a)
            bx, by = anchor_pos(c.anchor_b)
            if c.constraint_type in INCIDENCE_TYPES:
                cx, cy = (0.0, 0.0)
                if c.anchor_c is not None:
                    cx, cy = anchor_pos(c.anchor_c)
                err = incidence_error(
                    c.constraint_type,
                    (ax, ay),
                    (bx, by),
                    (cx, cy) if c.anchor_c is not None else None,
                    c.target_distance,
                )
                if err is None:
                    continue
            elif c.constraint_type in (
                ConstraintType.DISTANCE,
                ConstraintType.EDGE_LENGTH,
            ):
                err = abs(
                    math.sqrt((ax - bx) ** 2 + (ay - by) ** 2) - c.target_distance
                )
            elif c.constraint_type == ConstraintType.HORIZONTAL:
                err = abs(ay - by)
            elif c.constraint_type == ConstraintType.VERTICAL:
                err = abs(ax - bx)
            elif c.constraint_type == ConstraintType.HORIZONTAL_DISTANCE:
                err = abs(abs(bx - ax) - c.target_distance)
            elif c.constraint_type == ConstraintType.VERTICAL_DISTANCE:
                err = abs(abs(by - ay) - c.target_distance)
            elif c.constraint_type == ConstraintType.COINCIDENT:
                err = math.sqrt((ax - bx) ** 2 + (ay - by) ** 2)
            elif c.constraint_type == ConstraintType.ANGLE and c.anchor_c is not None:
                cx, cy = anchor_pos(c.anchor_c)
                ba_x, ba_y = ax - bx, ay - by
                bc_x, bc_y = cx - bx, cy - by
                ba_len = math.hypot(ba_x, ba_y)
                bc_len = math.hypot(bc_x, bc_y)
                if ba_len < 1e-6 or bc_len < 1e-6:
                    conflicting.append(cid)
                    continue
                cos_val = max(
                    -1.0, min(1.0, (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len))
                )
                angle_err = abs(math.degrees(math.acos(cos_val)) - c.target_distance)
                if angle_err > 0.5:
                    conflicting.append(cid)
                continue
            else:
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
