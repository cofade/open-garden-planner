"""Agent API tools: geometric constraints and position locks (#819).

Every tool calls the operation of the same name in ``ui/operations/constraints.py``,
the body the app's 13 constraint tools, its Constraints panel, a dimension's
double-click and the "Lock position" menu entry run too. Each write is one undo step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.schema import (
    AnchorListResult,
    ConstraintAddResult,
    ConstraintEditResult,
    ConstraintListResult,
    ConstraintRemoveResult,
    PositionLockResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the constraint tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="cad")
    async def list_constraints(item_id: str | None = None) -> ConstraintListResult:
        """List the plan's geometric constraints, oldest first, with whether each holds.

        Each entry has its constraint_id (for edit_constraint_value and
        remove_constraints), its constraint_type, its anchors a, b and c (object
        id, anchor type, anchor index; see list_anchors), its target_distance
        (centimetres for DISTANCE, EDGE_LENGTH, HORIZONTAL_DISTANCE and
        VERTICAL_DISTANCE; degrees for ANGLE; the axis coordinate for the
        SYMMETRY types; the radius for POINT_ON_CIRCLE; 0 for the rest) and
        'satisfied', the Constraints panel's own test of whether it holds now.
        A FIXED lock also carries target_x/target_y, the object's internal
        position anchor, which is NOT its centre.

        Args:
            item_id: Optional object id: list only the constraints that use one
                of its anchors.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_constraints", item_id=item_id)
        )
        return ConstraintListResult(**result)

    @r.tool(effect="read", gate="open", toolset="cad")
    async def list_anchors(item_id: str) -> AnchorListResult:
        """List every anchor of one object: the points constraints and snaps address.

        Each anchor has an anchor_type, an anchor_index, its current scene
        position (centimetres, CAD Y-up: a positive y is NORTH) and a compass
        word measured from the object's centre in the plan. A rectangle has
        CENTER, four EDGE anchors (index 0) and CORNER 0-3; note that a
        rectangle's EDGE_TOP and corners 0/1 are its local "top", which on the
        plan is its SOUTH side when it is not rotated: trust the compass word,
        not the name. Circles and ellipses have CENTER and four EDGE anchors;
        a polygon has CENTER, CORNER i and one EDGE anchor per edge (edge i
        runs from corner i to corner i+1); a polyline has CENTER, ENDPOINT i
        and one EDGE anchor per segment; construction lines and arcs have
        CENTER and ENDPOINT 0/1; a reference point has CENTER only. Other
        objects have none (only a FIXED lock can address them).

        An arc can be locked with FIXED, but a constraint cannot attach to its
        anchors: the app's constraint tools skip curves and its solver does not
        move one, so an arc's anchors serve snapping and coordinate reads.
        ``add_constraint`` refuses a curve anchor with that reason. A Bezier curve
        has no anchors.

        Args:
            item_id: Stable UUID of the object (garden or construction geometry).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_anchors", item_id=item_id)
        )
        return AnchorListResult(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def add_constraint(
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
        ) -> ConstraintAddResult:
            """Create one geometric constraint, as the app's constraint tools do (one undoable step).

            The solver then moves objects to satisfy it: "a is constrained to b",
            so a's object moves and b's stays. Anchors are named by object id,
            anchor type and anchor index (list_anchors); an edge anchor is one
            of EDGE_TOP, EDGE_BOTTOM, EDGE_LEFT and EDGE_RIGHT. Positions are
            scene centimetres, CAD Y-up: a positive y is NORTH.

            Anchors and value per constraint_type:

            * DISTANCE: a, b; value = centimetres between them.
            * HORIZONTAL_DISTANCE / VERTICAL_DISTANCE: a, b; value = the east-west
              / north-south distance in centimetres.
            * HORIZONTAL / VERTICAL: a, b; no value (same y / same x).
            * COINCIDENT: a, b; no value (a moves onto b).
            * POINT_ON_EDGE: a, then b and c = the two ends of one straight edge
              (a rectangle's CORNER pairs 0-1, 1-3, 2-3, 0-2; a polygon's CORNER
              i and i+1; a polyline's ENDPOINT i and i+1); no value.
            * POINT_ON_CIRCLE: a, b = a circle's CENTER; no value (its radius).
            * TANGENT: a = contact vertex (ENDPOINT or CORNER) on a polyline/polygon,
              b = a circle's CENTER, c = the segment's other vertex on the same
              polyline/polygon; no value (its radius).
            * ANGLE: a, b = the corner, c; value = degrees, 1 to 179.
            * SYMMETRY_HORIZONTAL / SYMMETRY_VERTICAL: a, b; no value (the axis is
              their midpoint now).
            * EDGE_LENGTH: a = an edge anchor of a rectangle, polygon or
              polyline; value = centimetres. A rectangle is resized.
            * EQUAL: a, b = edge anchors; no value (b's object takes a's size:
              a circle's radius, a rectangle's width or height, a segment).
            * PARALLEL / PERPENDICULAR: a, b = edge anchors; no value (b's object
              turns; two edges of one polygon deform it, and two adjacent edges
              made PERPENDICULAR become an ANGLE of 90 degrees).
            * FIXED: a = the object (CENTER); no value. Same as
              lock_object_position.

            Lengths are 1 to 99999 cm. Fails if an anchor does not
            exist, its object is on a hidden or locked layer, the type needs
            other anchors, a value is missing or not needed, the relation is
            infeasible even without the constraints in its way, the check for
            conflicts itself fails, or it conflicts with existing constraints: the
            error names their ids (also when the conflict is a FIXED lock); pass
            replace_conflicting=true to remove them in the same step, or
            remove/edit them first. A refused call changes nothing.

            One Ctrl+Z (or undo) removes the constraint, the moves it made and
            restores any constraints it replaced.

            Args:
                constraint_type: One of the type names above.
                a_item_id: Object of anchor a.
                a_anchor_type: Anchor type of a (default CENTER).
                a_anchor_index: Anchor index of a (default 0). For a polygon or
                    polyline edge the index alone names the edge.
                b_item_id: Object of anchor b, for types that take b.
                b_anchor_type: Anchor type of b.
                b_anchor_index: Anchor index of b.
                c_item_id: Object of anchor c, for ANGLE and POINT_ON_EDGE.
                c_anchor_type: Anchor type of c.
                c_anchor_index: Anchor index of c.
                value: Centimetres or degrees, for the types listed with a value.
                replace_conflicting: Remove the constraints this one conflicts
                    with, in the same undo step.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_constraint",
                    constraint_type=constraint_type,
                    a_item_id=a_item_id,
                    a_anchor_type=a_anchor_type,
                    a_anchor_index=a_anchor_index,
                    b_item_id=b_item_id,
                    b_anchor_type=b_anchor_type,
                    b_anchor_index=b_anchor_index,
                    c_item_id=c_item_id,
                    c_anchor_type=c_anchor_type,
                    c_anchor_index=c_anchor_index,
                    value=value,
                    replace_conflicting=replace_conflicting,
                )
            )
            return ConstraintAddResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def edit_constraint_value(constraint_id: str, value: float) -> ConstraintEditResult:
            """Change a constraint's target length; the solver moves objects to match (one undoable step).

            Works for DISTANCE, HORIZONTAL_DISTANCE, VERTICAL_DISTANCE and the
            EDGE_LENGTH of a polygon or polyline, as double-clicking a dimension
            in the app does. value is centimetres, 1 to 99999. Fails for any
            other type (remove the constraint and add a new one instead), for a
            rectangle's EDGE_LENGTH (remove it and use resize_object), for an
            unknown id, or when the value is already the target. No conflict
            check runs, as in the app.

            One Ctrl+Z (or undo) restores the old value and the objects' places.

            Args:
                constraint_id: From list_constraints or add_constraint.
                value: The new target in centimetres.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_constraint_value", constraint_id=constraint_id, value=value
                )
            )
            return ConstraintEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def remove_constraints(
            constraint_ids: list[str] | None = None,
            all: bool = False,
        ) -> ConstraintRemoveResult:
            """Remove constraints: the listed ones, or every one (one undoable step).

            Objects stay where they are; only the relations go. Pass either
            constraint_ids (from list_constraints) or all=true, not both. Fails
            for an unknown or repeated id, an empty list, or all=true on a plan
            without constraints. Removing a FIXED constraint unlocks its object.

            One Ctrl+Z (or undo) restores every removed constraint, in its place.

            Args:
                constraint_ids: The constraints to remove.
                all: Remove every constraint of the plan.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "remove_constraints", constraint_ids=constraint_ids, all=all
                )
            )
            return ConstraintRemoveResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def lock_object_position(item_id: str) -> PositionLockResult:
            """Lock an object where it is, as the "Lock position" menu entry does (one undoable step).

            Adds a FIXED constraint: the object can no longer be dragged and the
            solver never moves it. Fails if the object is already locked, is on a
            locked or hidden layer, is a member of a group (lock the group instead),
            is construction geometry (always fixed), or if the lock conflicts with
            existing constraints (the error names them). add_constraint with FIXED
            applies the same checks.

            One Ctrl+Z (or undo) unlocks it again.

            Args:
                item_id: Stable UUID of the object.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("lock_object_position", item_id=item_id)
            )
            return PositionLockResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def unlock_object_position(item_id: str) -> PositionLockResult:
            """Unlock an object's position, as the "Unlock position" menu entry does (one undoable step).

            Removes its FIXED constraint; the object does not move. Fails if the
            object is not locked or is on a locked layer.

            One Ctrl+Z (or undo) locks it again.

            Args:
                item_id: Stable UUID of the object.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("unlock_object_position", item_id=item_id)
            )
            return PositionLockResult(**result)
