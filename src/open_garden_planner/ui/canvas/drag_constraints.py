"""DragConstraints: one responsibility extracted from CanvasView."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core import (
    AddConstraintCommand,
)
from open_garden_planner.core.constraints import APPLY_TOLERANCE_CM
from open_garden_planner.core.reference_points import constraint_pins

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

_log = logging.getLogger(__name__)


class DragConstraints:
    """Uses the original host for state, translation context and command ownership."""

    def __init__(self, host: CanvasView) -> None:
        self._host = host

    def _enforce_fixed_positions(self) -> None:
        """Revert any FIXED-constrained items to their pinned (target) position.

        Called immediately after super().mouseMoveEvent() so that Qt's own drag
        logic cannot move items that have a FIXED constraint.
        """
        host = self._host
        if not host._drag_start_positions:
            return

        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        graph = host._canvas_scene.constraint_graph
        for c in graph.constraints.values():
            if c.constraint_type != ConstraintType.FIXED:
                continue
            item_id = c.anchor_a.item_id
            for scene_item in cast("CanvasScene", host.scene()).items():
                if (
                    isinstance(scene_item, GardenItemMixin)
                    and scene_item.item_id == item_id
                ):
                    from PyQt6.QtCore import QPointF as _QPointF

                    if c.target_x is not None and c.target_y is not None:
                        target = _QPointF(c.target_x, c.target_y)
                    else:
                        # #655: a legacy FIXED constraint with no stored target
                        # still means "do not move" — pin it where the drag began
                        # instead of letting Qt leave it wherever the cursor is.
                        start = host._drag_start_positions.get(scene_item)
                        if start is None:
                            break
                        target = start
                    scene_item.setPos(target)
                    break


    def _enforce_point_on_edge_positions(self) -> None:
        """Solve POINT_ON_EDGE / POINT_ON_CIRCLE constraints during a drag in ONE pass.

        Replaces the old per-constraint sequential projection (which moved the item
        to each constraint in turn, so with two point-on-edge constraints the last
        one won and a one-pixel drag could flip which somewhere else point stayed
        satisfied, #1317).  Instead the component's constraints are solved jointly
        with the dragged item(s) free and every other item pinned: the pointer
        position is the warm start (soft target), and the solver may translate and,
        when translation alone cannot satisfy the system, rotate the rigid item
        around its canonical pivot.  Non-convergence leaves the pointer position
        alone rather than picking a constraint to sacrifice.
        """
        host = self._host
        if not host._drag_start_positions or host._rotating_item is not None:
            return

        from open_garden_planner.core.constraints import (
            SOLVER_NOISE_FLOOR_CM,
            ConstraintGraph,
            ConstraintType,
        )
        from open_garden_planner.core.measure_snapper import (
            anchor_offset_table,
            constraint_solver_metadata,
        )
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        graph = host._canvas_scene.constraint_graph
        dragged_ids = {
            site
            for item in host._drag_start_positions
            if isinstance(item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem))
            and (site := getattr(item, "item_id", None)) is not None
        }
        if not dragged_ids:
            return

        # Only a dragged item that OWNS the constrained point (anchor_a) of an
        # incidence constraint against a non-dragged target is solved here.
        # Dragging the edge owner (anchor_b/anchor_c) or a transitive neighbour
        # must stay free: the normal propagation pass moves the followers along
        # (#1317 senior review SR-001). Solving every role sooner snapped the
        # dragged item back to its old line.
        incidence_dragged_ids = {
            c.anchor_a.item_id
            for c in graph.constraints.values()
            if c.constraint_type in (
                ConstraintType.POINT_ON_EDGE,
                ConstraintType.POINT_ON_CIRCLE,
            )
            and c.anchor_a.item_id in dragged_ids
            and c.anchor_b.item_id not in dragged_ids
            and (c.anchor_c is None or c.anchor_c.item_id not in dragged_ids)
        }
        if not incidence_dragged_ids:
            return

        from open_garden_planner.core.commands import _apply_item_angle, _item_angle

        # Start each frame from the press-time orientation: a solver rotation is
        # a total delta from the gesture start, recomputed with the cursor as the
        # translation warm start.  Children carried by a previous frame's turn
        # return to their unturned pose first, so an unsolved frame leaves a
        # consistent pair behind.
        for dragged_item, start_angle in host._drag_rotation_starts.items():
            uid = getattr(dragged_item, "item_id", None)
            if uid not in dragged_ids or dragged_item is host._rotating_item:
                continue
            if abs(_item_angle(dragged_item) - start_angle) > 1e-12:
                _apply_item_angle(dragged_item, start_angle)
        if host._drag_rotation_carried_parents:
            host._propagate_rotated_children_during_drag(
                list(host._drag_rotation_carried_parents)
            )

        component_ids: set[Any] = set()
        for uid in dragged_ids:
            component_ids.update(graph.get_connected_component(uid))
        if not component_ids:
            return

        item_map: dict[Any, Any] = {}
        construction_ids: set[Any] = set()
        item_positions: dict[Any, tuple[float, float]] = {}
        anchor_offsets: dict[Any, Any] = {}
        for item in cast("CanvasScene", host.scene()).items():
            is_garden = isinstance(item, GardenItemMixin)
            is_construction = isinstance(item, (ConstructionLineItem, ConstructionCircleItem))
            if not (is_garden or is_construction):
                continue
            uid = getattr(item, "item_id", None)
            if uid not in component_ids:
                continue
            item_map[uid] = item
            pos = item.pos()
            item_positions[uid] = (pos.x(), pos.y())
            for (anchor_type, anchor_index), offset in anchor_offset_table(item).items():
                anchor_offsets[(uid, anchor_type, anchor_index)] = offset
            if is_construction:
                construction_ids.add(uid)
        if not item_map:
            return

        free_ids = incidence_dragged_ids & set(item_map)
        if not free_ids:
            return
        scene = cast("CanvasScene", host.scene())
        fixed_ids = graph.fixed_item_ids()
        locked_ids = {
            uid
            for uid, item in item_map.items()
            if scene.is_layer_locked(getattr(item, "layer_id", None))
        }
        incidence_reference_ids: set[Any] = set()
        for constraint in graph.constraints.values():
            if constraint.constraint_type not in (
                ConstraintType.POINT_ON_EDGE,
                ConstraintType.POINT_ON_CIRCLE,
            ):
                continue
            if constraint.anchor_a.item_id not in free_ids:
                continue
            if constraint.anchor_b.item_id not in dragged_ids:
                incidence_reference_ids.add(constraint.anchor_b.item_id)
            if (
                constraint.anchor_c is not None
                and constraint.anchor_c.item_id not in dragged_ids
            ):
                incidence_reference_ids.add(constraint.anchor_c.item_id)
        hard_pinned_ids = (
            construction_ids | fixed_ids | locked_ids | constraint_pins(item_map)
        )
        allowed_ids = (free_ids | incidence_reference_ids | hard_pinned_ids) & set(
            item_map
        )
        # Solve only the constraints that tie the incidence-owning free items
        # to hard-pinned items or their incidence reference owners. A free
        # downstream follower (e.g. a COINCIDENT/DISTANCE neighbour) must stay
        # out of this pass so `_propagate_constraints_during_drag` moves it
        # along with the dragged owner instead of pinning it here (SR-001).
        scope_graph = ConstraintGraph()
        solve_ids: set[Any] = set()
        for constraint in graph.constraints.values():
            ids = {constraint.anchor_a.item_id, constraint.anchor_b.item_id}
            if constraint.anchor_c is not None:
                ids.add(constraint.anchor_c.item_id)
            if not (ids & free_ids) or not ids <= allowed_ids:
                continue
            solve_ids.update(ids)
            scope_graph.add_constraint(
                anchor_a=constraint.anchor_a,
                anchor_b=constraint.anchor_b,
                target_distance=constraint.target_distance,
                visible=constraint.visible,
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                anchor_c=constraint.anchor_c,
                target_x=constraint.target_x,
                target_y=constraint.target_y,
            )
        if not solve_ids:
            return
        scoped_map = {uid: item_map[uid] for uid in solve_ids if uid in item_map}
        scoped_positions = {uid: item_positions[uid] for uid in scoped_map}
        scoped_offsets = {
            key: offset for key, offset in anchor_offsets.items() if key[0] in scoped_map
        }
        pinned = (
            (set(scoped_map) - free_ids)
            | construction_ids
            | fixed_ids
            | constraint_pins(scoped_map)
        )
        deformable_items, deformable_vertices = host._gather_deformable_info(scoped_map)
        metadata = constraint_solver_metadata(scoped_map)
        result = scope_graph.solve_anchored(
            item_positions=scoped_positions,
            anchor_offsets=scoped_offsets,
            pinned_items=pinned,
            max_iterations=40,
            tolerance=1e-3,
            deformable_items=deformable_items,
            deformable_vertices=deformable_vertices,
            **metadata,
        )
        if not result.converged:
            return

        targets: dict[QGraphicsItem, QPointF] = {}
        for uid, (dx, dy) in result.item_deltas.items():
            if uid not in free_ids or uid in construction_ids:
                continue
            target_item = scoped_map.get(uid)
            if target_item is not None and (
                abs(dx) > SOLVER_NOISE_FLOOR_CM or abs(dy) > SOLVER_NOISE_FLOOR_CM
            ):
                targets[target_item] = QPointF(target_item.pos()) + QPointF(dx, dy)

        from open_garden_planner.core.commands import _item_angle
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

        rotation_targets: dict[QGraphicsItem, float] = {}
        for uid, delta_deg in result.item_rotation_deltas.items():
            if uid not in free_ids or uid in construction_ids:
                continue
            rotated_item = scoped_map.get(uid)
            if rotated_item is None or not callable(getattr(rotated_item, "_apply_rotation", None)):
                continue
            current = _item_angle(rotated_item)
            target_angle = current + delta_deg
            if abs(target_angle - current) > 1e-9:
                rotation_targets[rotated_item] = target_angle

        vertex_moves = []
        for (uid, vi), (vdx, vdy) in result.vertex_deltas.items():
            vertex_item = scoped_map.get(uid)
            if (
                vertex_item is None
                or uid not in free_ids
                or uid in construction_ids
                or not hasattr(vertex_item, "_move_vertex_to")
            ):
                continue
            old_local = host._get_vertex_local(vertex_item, vi)
            if old_local is None:
                continue
            new_local = vertex_item.mapFromScene(
                vertex_item.mapToScene(old_local) + QPointF(vdx, vdy)
            )
            if new_local != old_local:
                vertex_moves.append((vertex_item, vi, old_local, new_local))

        rotation_entries = [
            (
                rotation_item,
                host._constraint_propagated_rotation_starts.get(
                    rotation_item, _item_angle(rotation_item)
                ),
                rotation_target,
                apply_rotation,
            )
            for rotation_item, rotation_target in rotation_targets.items()
        ]
        if rotation_entries:
            for rotation_item in rotation_targets:
                host._record_propagated_rotation_start(rotation_item)
        if not self._check_solver_preview(targets, vertex_moves, rotation_entries):
            return

        for move_item, target_pos in targets.items():
            move_item.setPos(target_pos)
        for rotated_item, target_angle in rotation_targets.items():
            _apply_item_angle(rotated_item, target_angle)
        carried_parents = set(rotation_targets) | host._drag_rotation_carried_parents
        if carried_parents:
            host._propagate_rotated_children_during_drag(list(carried_parents))
        if targets:
            from open_garden_planner.core.commands import bed_child_has_constraints
            from open_garden_planner.core.object_types import is_plant_parent_type

            rotated_ids = {id(gitem) for gitem in rotation_targets}
            for parent in targets:
                if id(parent) in rotated_ids:
                    continue
                if not isinstance(parent, GardenItemMixin):
                    continue
                if not is_plant_parent_type(parent.object_type):
                    continue
                start = host._drag_start_positions.get(parent)
                if start is None:
                    continue
                delta = parent.pos() - start
                for child_id in parent.child_item_ids:
                    child = host._canvas_scene.find_item_by_id(child_id)
                    if (
                        child is None
                        or child in host._drag_start_positions
                        or bed_child_has_constraints(host._canvas_scene, child_id)
                    ):
                        continue
                    if child not in host._child_drag_origins:
                        host._child_drag_origins[child] = child.pos()
                    child.setPos(host._child_drag_origins[child] + delta)
        for gitem, vi, old_local, new_local in vertex_moves:
            host._drag_vertex_starts.setdefault(
                (id(gitem), vi), (gitem, vi, QPointF(old_local))
            )
            gitem._move_vertex_to(vi, new_local)


    def _compute_constraint_propagation(
        self,
        moved_items: list[QGraphicsItem],
        delta: QPointF,
    ) -> list[tuple[QGraphicsItem, QPointF]]:
        """Compute constraint propagation deltas for non-selected items.

        Simulates moving the given items by delta, runs the constraint solver,
        and returns per-item deltas for connected (non-moved) items.

        Args:
            moved_items: Items being moved by the user.
            delta: The movement applied to moved items.

        Returns:
            List of (item, delta) tuples for constraint-propagated items.
            Empty list if no propagation needed.
        """
        host = self._host
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        graph = host._canvas_scene.constraint_graph

        dragged_ids: set[Any] = set()
        for item in moved_items:
            if isinstance(item, GardenItemMixin):
                dragged_ids.add(item.item_id)

        if not dragged_ids:
            return []

        connected_ids: set[Any] = set()
        for did in dragged_ids:
            connected_ids.update(graph.get_connected_component(did))

        propagated_ids = connected_ids - dragged_ids
        if not propagated_ids:
            return []

        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        # Build item lookup (garden items + construction items in connected component)
        item_map: dict[Any, Any] = {}
        construction_ids: set[Any] = set()
        for item in cast("CanvasScene", host.scene()).items():
            if isinstance(item, GardenItemMixin) and item.item_id in connected_ids:
                item_map[item.item_id] = item
            elif (
                isinstance(item, (ConstructionLineItem, ConstructionCircleItem))
                and item.item_id in connected_ids
            ):
                item_map[item.item_id] = item
                construction_ids.add(item.item_id)

        # Build positions (with delta applied to moved items)
        item_positions: dict[Any, Any] = {}
        anchor_offsets: dict[Any, Any] = {}

        from open_garden_planner.core.measure_snapper import (
            anchor_offset_table,
            constraint_solver_metadata,
        )

        metadata = constraint_solver_metadata(item_map)
        for uid, gitem in item_map.items():
            pos = gitem.pos()
            if uid in dragged_ids:
                item_positions[uid] = (pos.x() + delta.x(), pos.y() + delta.y())
            else:
                item_positions[uid] = (pos.x(), pos.y())

            for (anchor_type, anchor_index), offset in anchor_offset_table(
                gitem
            ).items():
                anchor_offsets[(uid, anchor_type, anchor_index)] = offset

        deformable_items, deformable_vertices = host._gather_deformable_info(item_map)

        # Construction items are always pinned (they are fixed guides)
        result = graph.solve_anchored(
            item_positions=item_positions,
            anchor_offsets=anchor_offsets,
            pinned_items=dragged_ids | construction_ids | constraint_pins(item_map),
            max_iterations=20,
            tolerance=1.0,
            deformable_items=deformable_items,
            deformable_vertices=deformable_vertices,
            **metadata,
        )

        propagated_deltas: list[tuple[QGraphicsItem, QPointF]] = []
        for uid, (pdx, pdy) in result.item_deltas.items():
            if uid in construction_ids:
                continue
            gitem = item_map.get(uid)
            if gitem is not None:
                propagated_deltas.append((gitem, QPointF(pdx, pdy)))

        return propagated_deltas


    def _propagate_constraints_during_drag(self) -> None:
        """Run the constraint solver to propagate drag to connected items.

        Called during mouseMoveEvent after the dragged items have been
        repositioned by Qt. Pins the dragged items and moves connected
        items to satisfy distance constraints.
        """
        host = self._host
        if getattr(host, "_drag_locked_refusal", False):
            # A previous frame's solution touched a locked item: the gesture is
            # refused and the release reverts it, so the solver must not move more.
            return
        rotating = getattr(host, "_rotating_item", None)
        if not host._drag_start_positions and rotating is None:
            return

        graph = host._canvas_scene.constraint_graph
        if not graph.constraints:
            return

        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        # A rotation turns ONE item: it is the only pinned participant, and
        # every other item — selected or not — may be corrected (#485). A
        # normal drag pins everything selected.
        if rotating is not None:
            candidates: list[QGraphicsItem] = [rotating]
        else:
            candidates = list(cast("CanvasScene", host.scene()).selectedItems())
            if not candidates:
                return

        # Collect item IDs of dragged items (garden + construction)
        dragged_ids: set[Any] = set()
        for item in candidates:
            if isinstance(
                item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
            ):
                dragged_ids.add(item.item_id)

        if not dragged_ids:
            return

        # Find all items in connected components of dragged items
        connected_ids: set[Any] = set()
        for did in dragged_ids:
            connected_ids.update(graph.get_connected_component(did))

        from open_garden_planner.ui.canvas.items import ReferencePointItem

        # Identify all construction items in scene (needed for soft_dragged logic below)
        scene_construction_ids: set[Any] = set()
        for scene_item in cast("CanvasScene", host.scene()).items():
            if isinstance(scene_item, (ConstructionLineItem, ConstructionCircleItem, ReferencePointItem)):
                scene_construction_ids.add(scene_item.item_id)

        # Collect FIXED item IDs — they act as pinned anchors just like construction items
        from open_garden_planner.core.constraints import ConstraintType

        fixed_ids: set[Any] = {
            c.anchor_a.item_id
            for c in graph.constraints.values()
            if c.constraint_type == ConstraintType.FIXED
        }
        # Items that are always pinned (construction geometry + FIXED items)
        pinned_reference_ids = scene_construction_ids | fixed_ids

        # "Soft-dragged": dragged garden items whose ALL constraints are exclusively
        # to pinned reference items (construction or FIXED). These are NOT pinned in
        # the solver — the solver enforces the constraint by snapping them to the
        # correct position each frame (the cursor acts as a "desired" position, not a
        # hard pin). This makes constraints bidirectional and lets items orbit around
        # fixed partners.
        soft_dragged: set[Any] = set()
        if rotating is None:
            for uid in dragged_ids:
                if uid in scene_construction_ids:
                    continue  # Construction items are always hard-pinned
                item_constraints = graph.get_item_constraints(uid)
                if not item_constraints:
                    continue
                if all(
                    (
                        c.anchor_a.item_id
                        if c.anchor_b.item_id == uid
                        else c.anchor_b.item_id
                    )
                    in pinned_reference_ids
                    for c in item_constraints
                ):
                    soft_dragged.add(uid)

        # During a rotation the turned item stays hard-pinned: translating it
        # to chase a FIXED partner would make it jump under the cursor. A
        # relation that only a fixed anchor could satisfy is reported red —
        # FIXED keeps its established meaning.

        # A selected follower of an incidence-snapped owner must be solved
        # rather than pinned: the incidence pass snapped the owner back onto
        # its edge/circle while Qt moved both selected items with the cursor,
        # so the follower's offset to the owner has to be corrected by the
        # propagation solve (#1328). Like soft_dragged items it keeps its
        # press-time start in _drag_start_positions, so it is not recorded in
        # _constraint_propagated_starts (that would duplicate the undo delta).
        selected_followers: set[Any] = set()
        if rotating is None:
            incidence_owners = {
                c.anchor_a.item_id
                for c in graph.constraints.values()
                if c.constraint_type in (
                    ConstraintType.POINT_ON_EDGE,
                    ConstraintType.POINT_ON_CIRCLE,
                )
                and c.anchor_a.item_id in dragged_ids
                and c.anchor_b.item_id not in dragged_ids
                and (c.anchor_c is None or c.anchor_c.item_id not in dragged_ids)
            }
            if incidence_owners:
                for c in graph.constraints.values():
                    ids = {c.anchor_a.item_id, c.anchor_b.item_id}
                    if c.anchor_c is not None:
                        ids.add(c.anchor_c.item_id)
                    if not (ids & incidence_owners):
                        continue
                    for uid in ids - incidence_owners:
                        if (
                            uid in dragged_ids
                            and uid not in scene_construction_ids
                        ):
                            selected_followers.add(uid)
        solver_free = soft_dragged | selected_followers

        # truly_dragged: follow the cursor and pull their constraint partners
        truly_dragged = dragged_ids - solver_free

        # propagated_ids: items the solver may move (soft_dragged included)
        propagated_ids = connected_ids - truly_dragged
        if not propagated_ids:
            return

        # Build item lookup by UUID (garden + construction items)
        item_map: dict[Any, Any] = {}
        construction_ids: set[Any] = set()
        for item in cast("CanvasScene", host.scene()).items():
            if isinstance(item, GardenItemMixin) and item.item_id in connected_ids:
                item_map[item.item_id] = item
                if item.item_id in pinned_reference_ids:
                    # FIXED garden items are treated as pinned anchors like construction items
                    construction_ids.add(item.item_id)
            elif (
                isinstance(item, (ConstructionLineItem, ConstructionCircleItem))
                and item.item_id in connected_ids
            ):
                item_map[item.item_id] = item
                construction_ids.add(item.item_id)

        # Record start positions of propagated garden items (only once per drag).
        # soft_dragged items are excluded — their "start" is the cursor position
        # (reset by Qt each frame), so recording a stale start would be wrong.
        for uid in propagated_ids:
            if uid in solver_free:
                continue
            gitem = item_map.get(uid)
            if gitem and gitem not in host._constraint_propagated_starts:
                host._constraint_propagated_starts[gitem] = gitem.pos()

        # Items participating in a TANGENT constraint must NOT be reverted to
        # their drag-start position each frame: tangency to a circle has two
        # solutions (one per side), so the solver needs the *previous frame's*
        # position as a warm start to track continuously. Reverting to the
        # original drawn position makes a large circle drag re-project the
        # contact onto the wrong side, flipping the line through the centre and
        # trapping it on the opposite tangent. Other constraint types have no
        # such ambiguity, so they keep the clean-delta revert.
        tangent_item_ids: set[Any] = set()
        for c in graph.constraints.values():
            if c.constraint_type == ConstraintType.TANGENT:
                tangent_item_ids.add(c.anchor_a.item_id)
                tangent_item_ids.add(c.anchor_b.item_id)
                if c.anchor_c is not None:
                    tangent_item_ids.add(c.anchor_c.item_id)

        # Revert non-soft propagated garden items to start positions so the solver
        # computes deltas from a clean state each frame
        from open_garden_planner.core.commands import _apply_item_angle, _item_angle

        for gitem, start_pos in host._constraint_propagated_starts.items():
            uid = getattr(gitem, "item_id", None)
            if (
                isinstance(gitem, GardenItemMixin)
                and uid in propagated_ids
                and uid not in solver_free
                and uid not in tangent_item_ids
            ):
                gitem.setPos(start_pos)
        for gitem, start_angle in host._constraint_propagated_rotation_starts.items():
            uid = getattr(gitem, "item_id", None)
            if (
                uid in propagated_ids
                and uid not in solver_free
                and uid not in tangent_item_ids
                and abs(_item_angle(gitem) - start_angle) > 1e-12
            ):
                _apply_item_angle(gitem, start_angle)
        for gitem, start_angle in host._drag_rotation_starts.items():
            uid = getattr(gitem, "item_id", None)
            if (
                uid in solver_free
                and uid not in tangent_item_ids
                and abs(_item_angle(gitem) - start_angle) > 1e-12
            ):
                _apply_item_angle(gitem, start_angle)

        # Build item positions and anchor offsets
        item_positions: dict[Any, Any] = {}
        anchor_offsets: dict[Any, Any] = {}

        from open_garden_planner.core.measure_snapper import (
            anchor_offset_table,
            constraint_solver_metadata,
        )

        metadata = constraint_solver_metadata(item_map)
        for uid, gitem in item_map.items():
            pos = gitem.pos()
            item_positions[uid] = (pos.x(), pos.y())

            for (anchor_type, anchor_index), offset in anchor_offset_table(
                gitem
            ).items():
                anchor_offsets[(uid, anchor_type, anchor_index)] = offset

        deformable_items, deformable_vertices = host._gather_deformable_info(item_map)

        # Run solver: truly_dragged and construction items are pinned.
        # soft_dragged items are FREE so the solver enforces construction constraints.
        result = graph.solve_anchored(
            item_positions=item_positions,
            anchor_offsets=anchor_offsets,
            pinned_items=truly_dragged | construction_ids | constraint_pins(item_map),
            max_iterations=20,
            tolerance=1.0,
            deformable_items=deformable_items,
            deformable_vertices=deformable_vertices,
            **metadata,
        )

        # Check the proposed frame before writing any follower. A constrained
        # polygon can have a vertex correction without any item delta (#826).
        targets: dict[QGraphicsItem, QPointF] = {}
        for uid, (dx, dy) in result.item_deltas.items():
            gitem = item_map.get(uid)
            if uid not in construction_ids and gitem is not None:
                targets[gitem] = gitem.pos() + QPointF(dx, dy)

        vertex_moves = []
        for (uid, vi), (vdx, vdy) in result.vertex_deltas.items():
            gitem = item_map.get(uid)
            if gitem is None or uid in construction_ids or not hasattr(gitem, "_move_vertex_to"):
                continue
            old_local = host._get_vertex_local(gitem, vi)
            if old_local is None:
                continue
            new_local = gitem.mapFromScene(gitem.mapToScene(old_local) + QPointF(vdx, vdy))
            if new_local != old_local:
                vertex_moves.append((gitem, vi, old_local, new_local))

        from open_garden_planner.core.constraints import SOLVER_NOISE_FLOOR_DEG
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

        rotation_targets: dict[QGraphicsItem, float] = {}
        for uid, delta_deg in result.item_rotation_deltas.items():
            if uid in construction_ids:
                continue
            gitem = item_map.get(uid)
            if gitem is None or not callable(getattr(gitem, "_apply_rotation", None)):
                continue
            current = _item_angle(gitem)
            target = current + delta_deg
            if abs(delta_deg) > SOLVER_NOISE_FLOOR_DEG and abs(target - current) > 1e-9:
                rotation_targets[gitem] = target
        rotation_entries = []
        for rotation_item, target_angle in rotation_targets.items():
            host._record_propagated_rotation_start(rotation_item)
            rotation_entries.append(
                (
                    rotation_item,
                    host._constraint_propagated_rotation_starts[rotation_item],
                    target_angle,
                    apply_rotation,
                )
            )

        if not self._check_solver_preview(targets, vertex_moves, rotation_entries):
            return
        for move_item, target_pos in targets.items():
            move_item.setPos(target_pos)
        for rotated_item, target_angle in rotation_targets.items():
            _apply_item_angle(rotated_item, target_angle)
        carried_parents = set(rotation_targets) | host._drag_rotation_carried_parents
        if carried_parents:
            host._propagate_rotated_children_during_drag(list(carried_parents))

        # A plant-parent the solver moved takes its plants along (#443 (vi)).
        # Positions are recomputed from each tracked start so a reverted parent
        # cannot make a child drift by the accumulated frame deltas.  The loop
        # also visits parents already tracked this drag, so a parent the solver
        # returned to its start (no delta in ``targets``) brings its children
        # back too (#1317 round-trip gesture).
        from open_garden_planner.core.commands import bed_child_has_constraints
        from open_garden_planner.core.object_types import (
            is_plant_parent_type,
        )

        rotated_ids = {id(item) for item in rotation_targets}
        translated_parents = set(targets)
        translated_parents.update(
            parent
            for parent, _start in host._constraint_propagated_starts.items()
            if isinstance(parent, GardenItemMixin)
            and is_plant_parent_type(parent.object_type)
        )
        for parent in translated_parents:
            if id(parent) in rotated_ids:
                continue
            if parent in host._drag_rotation_carried_parents:
                continue
            if not isinstance(parent, GardenItemMixin):
                continue
            if not is_plant_parent_type(parent.object_type):
                continue
            parent_start = host._constraint_propagated_starts.get(parent)
            if parent_start is None:
                continue
            delta = parent.pos() - parent_start
            for child_id in parent.child_item_ids:
                child = host._canvas_scene.find_item_by_id(child_id)
                if (
                    child is None
                    or child in host._drag_start_positions
                    or bed_child_has_constraints(host._canvas_scene, child_id)
                ):
                    continue
                if child not in host._constraint_propagated_starts:
                    host._constraint_propagated_starts[child] = child.pos()
                child.setPos(host._constraint_propagated_starts[child] + delta)

        for gitem, vi, old_local, new_local in vertex_moves:
            # Keep the first frame's origin for rollback and rotation undo (#485).
            host._drag_vertex_starts.setdefault(
                (id(gitem), vi), (gitem, vi, QPointF(old_local))
            )
            gitem._move_vertex_to(vi, new_local)

    def _check_solver_preview(
        self,
        targets: dict[QGraphicsItem, QPointF],
        vertex_moves: list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        rotations: list[tuple[QGraphicsItem, float, float, Any]] | None = None,
    ) -> bool:
        """Check only changed objects, including beds carrying locked plants (#1174)."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.constrained import require_solver_moves_unlocked

        host = self._host
        starts = {**host._drag_start_positions, **host._constraint_propagated_starts}
        moves = [
            (item, start, end)
            for item, start in starts.items()
            if (end := targets.get(item, item.pos())) != start
        ]
        rotated = [
            (item, old, new, apply_fn)
            for item, old, new, apply_fn in (rotations or [])
            if abs(new - old) > 1e-12
        ]
        try:
            require_solver_moves_unlocked(
                host.operation_context, moves, vertex_moves, rotated
            )
        except OperationRefused as refused:
            host._drag_locked_refusal = True
            from open_garden_planner.core.tools.refusal_messages import message_for

            host.set_status_message(message_for(host.nudge_refusal_messages(), refused))
            return False
        return True

    def _enforce_after_vertex_drag(self) -> None:
        """Commit a finished vertex drag through the ``set_vertex`` operation (#1257).

        The handle's release deferred its move here so the constraints could run
        after Qt finished the gesture. The operation restores the pre-drag vertex
        and applies the drag, the ANGLE/PARALLEL release corrections and a bed's
        membership reconcile in ONE undo step, exactly as the tool does.
        """
        host = self._host
        deferred = getattr(host, '_deferred_vertex_move', None)
        if deferred is None:
            return
        host._deferred_vertex_move = None

        item, vertex_index, old_pos, new_pos = deferred
        from open_garden_planner.ui.canvas.items.vertex_handles import (
            commit_vertex_drag,
        )

        commit_vertex_drag(item, vertex_index, old_pos, new_pos)


    def apply_vertex_release_corrections(
        self, item: Any, vertex_index: int, drop_below: float = 0.01
    ) -> list[tuple[Any, int, QPointF, QPointF]]:
        """The constraint corrections that follow a vertex edit, applied (#825).

        What the release of a vertex drag does after the vertex is placed, shared by
        the drag (``_enforce_after_vertex_drag``) and the agent's ``set_vertex``: the
        dragged item's component is solved WITHOUT pinning it (for a deformable item
        the solver only varies per-vertex DOFs, and the vertex corrections rebalance
        neighbour vertices; whole-item moves are discarded), then intra-object PARALLEL
        constraints are re-aligned. Returns every vertex change of the component's
        polygons and polylines as ``(item, index, local_before, local_after)``, the
        dragged item's first. Scoped to the dragged item's component: a vertex drag
        must not re-solve an unrelated component (#670 round-3 P1).
        """
        host = self._host
        from PyQt6.QtCore import QPointF

        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

        item_id = getattr(item, "item_id", None)
        scope_ids = None
        if item_id is not None:
            scope_ids = host._canvas_scene.constraint_graph.get_connected_component(
                item_id
            )
        shapes: list[Any] = [item]
        if scope_ids:
            for scene_item in cast("CanvasScene", host.scene()).items():
                if (
                    scene_item is not item
                    and isinstance(scene_item, (PolygonItem, PolylineItem))
                    and getattr(scene_item, "item_id", None) in scope_ids
                ):
                    shapes.append(scene_item)
        # Snapshot ALL current vertex positions (post-edit, pre-correction).
        snapshots = [
            (shape, i, QPointF(p))
            for shape in shapes
            for i, p in enumerate(host._iter_item_vertices(shape))
        ]
        try:
            _item_moves, vertex_corrections, rotations, converged = (
                self.solve_with_convergence(scope_ids=scope_ids, drop_below=drop_below)
            )
            if not converged:
                # The GUI rule (#1127): a solve that did not converge corrects nothing;
                # the PARALLEL re-alignment below still runs, as on the release before.
                _item_moves, vertex_corrections, rotations = [], [], []
            if _item_moves or vertex_corrections or rotations:
                # This release supplies its own follow-up to plan_constrained,
                # bypassing that function's default solver and its lock guard.
                from open_garden_planner.ui.operations.constrained import (
                    require_solver_moves_unlocked,
                )

                require_solver_moves_unlocked(
                    host.operation_context, _item_moves, vertex_corrections, rotations
                )
            for gitem, idx, _old_local, new_local in vertex_corrections:
                if hasattr(gitem, '_move_vertex_to'):
                    gitem._move_vertex_to(idx, new_local)

            # Re-enforce intra-object PARALLEL constraints.
            host._reenforce_parallel_after_vertex_move(item, vertex_index)
        except Exception:
            # Leave nothing half-corrected behind an error (#825).
            for shape, i, old_v in snapshots:
                if hasattr(shape, '_move_vertex_to'):
                    shape._move_vertex_to(i, old_v)
            raise

        # Every vertex that changed AT ALL is recorded: a PARALLEL re-alignment can be
        # smaller than any threshold and would otherwise survive an undo (#825).
        changes: list[tuple[Any, int, QPointF, QPointF]] = []
        current = {
            id(shape): host._iter_item_vertices(shape) for shape in shapes
        }
        for shape, i, old_v in snapshots:
            vertices = current[id(shape)]
            if i >= len(vertices):
                continue
            new_v = vertices[i]
            if new_v.x() != old_v.x() or new_v.y() != old_v.y():
                changes.append((shape, i, old_v, QPointF(new_v)))
        return changes

    def _reenforce_parallel_after_vertex_move(self, item: Any, vertex_index: int) -> None:  # noqa: ARG002
        """Re-align the target edge of every intra-object PARALLEL constraint on *item*."""
        host = self._host
        import math as _m

        from PyQt6.QtCore import QPointF

        from open_garden_planner.core.constraints import ConstraintType

        uid = getattr(item, 'item_id', None)
        if uid is None or not (hasattr(item, 'polygon') and callable(item.polygon)):
            return

        graph = host._canvas_scene.constraint_graph
        pg = item.polygon()
        n = pg.count()
        if n < 4:
            return

        def _scene(i: int) -> QPointF:
            return cast(QPointF, item.mapToScene(pg.at(i)))

        for cid in list(graph._adjacency.get(uid, set())):
            c = graph._constraints.get(cid)
            if c is None or c.constraint_type != ConstraintType.PARALLEL:
                continue
            if c.anchor_a.item_id != uid or c.anchor_b.item_id != uid:
                continue  # inter-object — skip

            i_a = c.anchor_a.anchor_index  # reference edge start vertex
            i_b = c.anchor_b.anchor_index  # target edge start vertex

            p_a1, p_a2 = _scene(i_a), _scene((i_a + 1) % n)
            p_b1, p_b2 = _scene(i_b), _scene((i_b + 1) % n)

            da_x = p_a2.x() - p_a1.x()
            da_y = p_a2.y() - p_a1.y()
            db_x = p_b2.x() - p_b1.x()
            db_y = p_b2.y() - p_b1.y()
            if _m.hypot(da_x, da_y) < 1e-9 or _m.hypot(db_x, db_y) < 1e-9:
                continue

            delta = _m.atan2(da_y, da_x) - _m.atan2(db_y, db_x)
            while delta > _m.pi / 2:
                delta -= _m.pi
            while delta <= -_m.pi / 2:
                delta += _m.pi

            if abs(delta) < 1e-6:
                continue

            cos_d, sin_d = _m.cos(delta), _m.sin(delta)
            rel_x = p_b2.x() - p_b1.x()
            rel_y = p_b2.y() - p_b1.y()
            new_b2_scene = QPointF(
                p_b1.x() + cos_d * rel_x - sin_d * rel_y,
                p_b1.y() + sin_d * rel_x + cos_d * rel_y,
            )
            item._move_vertex_to((i_b + 1) % n, item.mapFromScene(new_b2_scene))


    @staticmethod
    def gather_deformable_info(
        item_map: dict[Any, Any],
    ) -> tuple[set[Any], dict[Any, list[tuple[float, float]]]]:
        """Build deformable_items set and deformable_vertices dict from item_map.

        Returns:
            (deformable_items, deformable_vertices) for items that support
            per-vertex deformation (PolygonItem, PolylineItem).
        """
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

        deformable_items: set[Any] = set()
        deformable_vertices: dict[Any, Any] = {}

        for uid, item in item_map.items():
            if isinstance(item, PolygonItem):
                deformable_items.add(uid)
                polygon = item.polygon()
                verts = []
                for i in range(polygon.count()):
                    sp = item.mapToScene(polygon.at(i))
                    verts.append((sp.x(), sp.y()))
                deformable_vertices[uid] = verts
            elif isinstance(item, PolylineItem):
                deformable_items.add(uid)
                verts = []
                for pt in item.points:
                    sp = item.mapToScene(pt)
                    verts.append((sp.x(), sp.y()))
                deformable_vertices[uid] = verts

        return deformable_items, deformable_vertices

    _gather_deformable_info = gather_deformable_info


    @staticmethod
    def _vertex_local(gitem: Any, index: int) -> QPointF | None:
        """Return local coordinates of vertex *index* on a deformable item, or None."""
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

        if isinstance(gitem, PolygonItem):
            pg = gitem.polygon()
            if 0 <= index < pg.count():
                return QPointF(pg.at(index))
        elif isinstance(gitem, PolylineItem) and 0 <= index < len(gitem.points):
            return QPointF(gitem.points[index])
        return None

    def compute_edge_length_constraint_moves(
        self, command: AddConstraintCommand
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
    ]:
        """Compute direct endpoint movement for a newly created edge-length constraint."""
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem
        from open_garden_planner.ui.constraint_solving import constraint_reference_pins

        scene = cast("CanvasScene", self._host.scene())
        anchor_a = command.anchor_a
        anchor_b = command.anchor_b
        target_distance = command.target_distance
        graph = scene.constraint_graph
        # #670 review P0: the application solve is scoped to the component this
        # link joins, exactly like the feasibility trial.
        component = graph.get_connected_component(anchor_a.item_id)

        item = next(
            (
                candidate
                for candidate in scene.items()
                if hasattr(candidate, "item_id")
                and candidate.item_id == anchor_a.item_id
            ),
            None,
        )
        if item is None:
            return [], [], []

        if isinstance(item, PolygonItem):
            polygon = item.polygon()
            if not (0 <= anchor_a.anchor_index < polygon.count()):
                return [], [], []
            if not (0 <= anchor_b.anchor_index < polygon.count()):
                return [], [], []
        elif isinstance(item, PolylineItem):
            points = item.points
            if not (0 <= anchor_a.anchor_index < len(points)):
                return [], [], []
            if not (0 <= anchor_b.anchor_index < len(points)):
                return [], [], []
        else:
            return self.compute_constraint_solve_moves(
                extra_pinned=(
                    constraint_reference_pins(scene, anchor_a, anchor_b) or None
                ),
                scope_ids=component,
                require_converged=True,
            )

        old_local = self._vertex_local(item, anchor_a.anchor_index)
        ref_local = self._vertex_local(item, anchor_b.anchor_index)
        if old_local is None or ref_local is None:
            return [], [], []

        old_scene = item.mapToScene(old_local)
        ref_scene = item.mapToScene(ref_local)
        dx = old_scene.x() - ref_scene.x()
        dy = old_scene.y() - ref_scene.y()
        current_dist = (dx * dx + dy * dy) ** 0.5
        if current_dist < 1e-9:
            direction = QPointF(1.0, 0.0)
        else:
            direction = QPointF(dx / current_dist, dy / current_dist)

        new_scene = QPointF(
            ref_scene.x() + direction.x() * target_distance,
            ref_scene.y() + direction.y() * target_distance,
        )
        new_local = item.mapFromScene(new_scene)

        # Direct single-endpoint move. If the moved vertex participates in any
        # OTHER constraint, the direct move will violate it — run the hybrid
        # solver to propagate. Apply the move, solve, then collect the final
        # deltas before restoring the pre-move state (the caller re-applies via
        # the command).
        moved_vertex_idx = anchor_a.anchor_index
        # Any constraint that references the edited item (on anchor_a, anchor_b
        # or anchor_c — e.g. POINT_ON_EDGE endpoint or item-level PARALLEL/
        # EQUAL) can couple this edge move to other items or other vertices, so
        # run the component solver instead of a direct single-vertex move
        # (#1317 senior review SR-010).
        touched_item_id = anchor_a.item_id
        has_other_touching = any(
            c.constraint_id != command.constraint_id
            and (
                c.anchor_a.item_id == touched_item_id
                or c.anchor_b.item_id == touched_item_id
                or (c.anchor_c is not None and c.anchor_c.item_id == touched_item_id)
            )
            for c in graph.constraints.values()
        )
        if not has_other_touching:
            return [], [(item, moved_vertex_idx, QPointF(old_local), new_local)], []

        # Apply the direct move temporarily, solve, capture final vertex positions.
        original_polygon = None
        original_points = None
        if isinstance(item, PolygonItem):
            from PyQt6.QtGui import QPolygonF
            original_polygon = QPolygonF(item.polygon())
            item._move_vertex_to(moved_vertex_idx, new_local)
        elif isinstance(item, PolylineItem):
            original_points = list(item.points)
            item._move_vertex_to(moved_vertex_idx, new_local)

        try:
            # For intra-object self-constraints (common on polygon edges), pinning
            # anchor_b would pin the entire polygon, making vertex moves impossible.
            # ONE pin rule, shared with the trial and the application (#670).
            extra_pinned = (
                constraint_reference_pins(scene, anchor_a, anchor_b) or None
            )
            item_moves, vertex_moves, rotations = self.compute_constraint_solve_moves(
                extra_pinned=extra_pinned,
                scope_ids=component,
                require_converged=True,
            )
        finally:
            if original_polygon is not None and isinstance(item, PolygonItem):
                item.setPolygon(original_polygon)
                # The polyline branch below restores through `_move_vertex_to`,
                # which re-derives a ROOF_RIDGE (ADR-046); a bare `setPolygon`
                # does not, so a HOUSE whose solve raised would keep a ridge
                # computed for the temporary trial geometry. Restoring the
                # polygon must restore the derived ridge with it.
                item._update_ridge_on_boundary()
            elif original_points is not None and isinstance(item, PolylineItem):
                for i, pt in enumerate(original_points):
                    item._move_vertex_to(i, pt)

        # Merge the primary endpoint move with any solver-produced vertex moves.
        # Solver vertex_moves are tuples (item, idx, old_local, new_local).
        final_vertex_moves: list[Any] = []
        moved_indices: set[Any] = set()
        for m_item, m_idx, m_old_local, m_new_local in vertex_moves:
            if m_item is item and m_idx == moved_vertex_idx:
                # Use the solver's result for the primary vertex too.
                final_vertex_moves.append(
                    (item, moved_vertex_idx, QPointF(old_local), m_new_local)
                )
                moved_indices.add(moved_vertex_idx)
            else:
                final_vertex_moves.append(
                    (m_item, m_idx, m_old_local, m_new_local)
                )
                if m_item is item:
                    moved_indices.add(m_idx)
        if moved_vertex_idx not in moved_indices:
            final_vertex_moves.append(
                (item, moved_vertex_idx, QPointF(old_local), new_local)
            )
        # Keep the solver's rigid-partner moves too: an inter-object constraint
        # such as COINCIDENT or DISTANCE on the edited vertex must be satisfied
        # by moving its partner in the same command (#1317 SR-010).
        return item_moves, final_vertex_moves, rotations

    _compute_edge_length_constraint_moves = compute_edge_length_constraint_moves


    def compute_constraint_solve_moves(
        self,
        extra_pinned: set[Any] | None = None,
        scope_ids: set[Any] | None = None,
        *,
        require_converged: bool = False,
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
    ]:
        """Run the constraint solver and return position, vertex and rotation changes.

        :meth:`solve_with_convergence` with the GUI's rule for its verdict: moves of
        a solve that did not converge are never committed (e.g. an edit that conflicts
        with or collapses an ANGLE constraint, #1127), so it returns none, or, with
        ``require_converged``, refuses (``not_feasible``).
        """
        moves, vertex_moves, rotations, converged = self.solve_with_convergence(
            extra_pinned, scope_ids=scope_ids
        )
        if not converged:
            if require_converged:
                from open_garden_planner.core.operations import OperationRefused

                raise OperationRefused(
                    "not_feasible",
                    "This constraint value cannot be satisfied with the existing "
                    "constraints or locked items.",
                )
            return [], [], []
        return moves, vertex_moves, rotations

    _compute_constraint_solve_moves = compute_constraint_solve_moves

    def solve_with_convergence(
        self,
        extra_pinned: set[Any] | None = None,
        scope_ids: set[Any] | None = None,
        drop_below: float = 0.01,
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
        bool,
    ]:
        """Run the committed constraint solve; return moves, rotations and convergence.

        Should be called while the constraint graph already has the desired
        target distances set.  Returns a list of (item, old_pos, new_pos) for
        every item that would move by more than ``drop_below`` cm on an axis (the
        GUI's 0.01 cm; the agent's constrained edits pass 0, so the solve's every
        correction is applied and the after-check needs no margin, #825), the
        deformable items' vertex moves, the rigid items' rotation changes as
        ``(item, old_angle, new_angle, apply_rotation)``, and whether the solve
        converged to ``APPLY_TOLERANCE_CM``.  The moves are returned whatever
        the verdict: the GUI's :meth:`_compute_constraint_solve_moves` discards
        them when the solve did not converge (#1127); an agent's constrained
        edit judges every constraint that held before instead, by its residual
        (#825), since convergence also counts pre-existing violations.

        Args:
            extra_pinned: Additional item IDs to treat as pinned (immovable)
                during this solve pass, beyond the always-pinned construction
                items.  Used to implement the CAD convention that item B (the
                reference anchor) stays fixed while item A moves to satisfy the
                new constraint.
            scope_ids: When given, only items in this connected component are
                variables.  ``_execute_constraint_with_solve`` passes the
                component the new constraint joins, so the application answers
                the same question ``validate_constraint`` did (#670 review P0).
                ``None`` means the whole plan (the general re-solve).
        """
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        scene = cast("CanvasScene", self._host.scene())
        graph = scene.constraint_graph
        if not graph.constraints:
            return [], [], [], True

        constrained_ids: set[Any] = set()
        for c in graph.constraints.values():
            constrained_ids.add(c.anchor_a.item_id)
            constrained_ids.add(c.anchor_b.item_id)
            if c.anchor_c is not None:
                constrained_ids.add(c.anchor_c.item_id)
        if scope_ids is not None:
            constrained_ids &= scope_ids

        item_map: dict[Any, Any] = {}
        item_positions: dict[Any, Any] = {}
        anchor_offsets: dict[Any, Any] = {}
        construction_ids: set[Any] = set()

        from open_garden_planner.core.measure_snapper import (
            anchor_offset_table,
            constraint_solver_metadata,
        )

        for item in scene.items():
            is_garden = isinstance(item, GardenItemMixin)
            is_construction = isinstance(
                item, (ConstructionLineItem, ConstructionCircleItem)
            )
            if (is_garden or is_construction) and cast(Any, item).item_id in constrained_ids:
                uid = cast(Any, item).item_id
                item_map[uid] = item
                pos = item.pos()
                item_positions[uid] = (pos.x(), pos.y())
                for (anchor_type, anchor_index), offset in anchor_offset_table(
                    item
                ).items():
                    anchor_offsets[(uid, anchor_type, anchor_index)] = offset
                if is_construction:
                    construction_ids.add(uid)

        if not item_positions:
            return [], [], [], True

        deformable_items, deformable_vertices = self.gather_deformable_info(item_map)
        metadata = constraint_solver_metadata(item_map)

        # Construction items are always pinned — only garden items move.
        # extra_pinned allows callers to additionally pin a reference item so
        # that only the other item moves (CAD convention: A moves, B stays).
        result = graph.solve_anchored(
            item_positions=item_positions,
            anchor_offsets=anchor_offsets,
            pinned_items=construction_ids | (extra_pinned or set()) | constraint_pins(item_map),
            max_iterations=20,
            # A committed application must reach the precision the panel
            # displays (#670 cause 4).  Live drags keep the coarser default.
            tolerance=APPLY_TOLERANCE_CM,
            deformable_items=deformable_items,
            deformable_vertices=deformable_vertices,
            **metadata,
        )
        moves: list[Any] = []
        for uid, (pdx, pdy) in result.item_deltas.items():
            if uid in construction_ids:
                continue
            gitem = item_map.get(uid)
            # master's test as it was for the GUI's 0.01; the agent's 0 keeps every
            # nonzero correction (review r7)
            if gitem is not None and (abs(pdx) > drop_below or abs(pdy) > drop_below):
                old_pos = gitem.pos()
                moves.append(
                    (gitem, old_pos, QPointF(old_pos.x() + pdx, old_pos.y() + pdy))
                )

        vertex_moves: list[Any] = []
        for (uid, vi), (vdx, vdy) in result.vertex_deltas.items():
            if uid in construction_ids:
                continue
            gitem = item_map.get(uid)
            if gitem is None:
                continue
            # master's strict test for the GUI's 0.01; with the agent's 0 only a zero
            # delta is dropped, so every nonzero correction stays (review r7)
            if drop_below > 0:
                if abs(vdx) < drop_below and abs(vdy) < drop_below:
                    continue
            elif vdx == 0 and vdy == 0:
                continue
            # Get current vertex in item-local coords
            old_local = self._vertex_local(gitem, vi)
            if old_local is None:
                continue
            # Compute new local pos: map scene delta to local coords
            old_scene = gitem.mapToScene(old_local)
            new_scene = QPointF(old_scene.x() + vdx, old_scene.y() + vdy)
            new_local = gitem.mapFromScene(new_scene)
            vertex_moves.append((gitem, vi, QPointF(old_local), new_local))

        from open_garden_planner.core.constraints import SOLVER_NOISE_FLOOR_DEG
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

        rotations: list[Any] = []
        for uid, delta_deg in result.item_rotation_deltas.items():
            if uid in construction_ids:
                continue
            gitem = item_map.get(uid)
            if gitem is None or not callable(getattr(gitem, "_apply_rotation", None)):
                continue
            if abs(delta_deg) <= SOLVER_NOISE_FLOOR_DEG:
                continue
            old_angle = (
                float(gitem.rotation_angle)
                if hasattr(gitem, "rotation_angle")
                else float(gitem.rotation())
            )
            rotations.append(
                (gitem, old_angle, old_angle + delta_deg, apply_rotation)
            )

        return moves, vertex_moves, rotations, result.converged


