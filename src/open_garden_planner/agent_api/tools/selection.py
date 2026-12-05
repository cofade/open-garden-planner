"""Agent API tools: several objects at once (delete, move, group, ungroup, align,
distribute, arrange; #817).

Each tool calls the operation of the same name in ``ui/operations/selection.py``. The GUI's
Delete key, Group, Ungroup, Align, Distribute and Arrange entries run the same bodies, so a
call here and the same gesture in the window cannot drift. The arrow-key nudge is the one
exception (ADR-084 addendum of #817): it keeps its own branches (a drilled-down member, the
solver for a constrained object) and shares only the helpers (``carried_plants``, the
bed-link change); ``move_objects`` refuses where the nudge would let the solver move. Every
call is ONE undo step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio

from open_garden_planner.core.agent.schema import ObjectsMoveResult, ObjectsWriteResult

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar

# The names of core.alignment.AlignMode / DistributeMode and the values of
# core.stacking.ArrangeMode. They are spelled out because an Enum of ``auto()`` ints
# would publish 1..6 in the schema; tests/unit/test_selection_operations.py pins that
# each Literal equals its enum.
AlignModeName = Literal["LEFT", "RIGHT", "TOP", "BOTTOM", "CENTER_H", "CENTER_V"]
DistributeModeName = Literal["HORIZONTAL", "VERTICAL"]
ArrangeAction = Literal["bring_to_front", "bring_forward", "send_backward", "send_to_back"]
ContainedPlants = Literal["keep", "delete"]


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the multi-object write tools on ``r``."""
    if not r.writes_active:
        return

    @r.tool(effect="plan_write", gate="write_token", toolset="core",
            additive=False, idempotent=False)
    async def delete_objects(
        item_ids: list[str], contained_plants: ContainedPlants = "keep"
    ) -> ObjectsWriteResult:
        """Delete several objects from the plan in ONE undoable step.

        Everything the single delete_object does, for a list: a house's linked roof
        ridge is deleted with it, and every geometric constraint that references a
        deleted object is removed. One undo (Ctrl+Z) restores all of it together:
        the objects, their links and the constraints.

        contained_plants answers the question the app asks when a bed, container or
        trellis that holds plants is deleted: 'keep' (the default) leaves the plants
        in the plan and detaches them from the bed (they have no parent bed
        afterwards; undo re-links them); 'delete' deletes the plants too. The
        result's deleted_count counts every object removed, including such plants
        and ridges. Arcs, bezier curves and helper (construction) lines and circles
        can be deleted here too, as with delete_object.

        Fails, changing nothing, if the list is empty or names an object twice (in any spelling of its id), if
        any id is invalid or unknown, is a member of a group (address the group
        itself), is a journal pin (not supported) or is on a locked layer (unlock
        it first with set_layer_property(layer_id, locked=False)). With
        contained_plants='delete' it also fails, changing nothing, if a plant it would
        delete is on a locked layer; 'keep' leaves those plants in the plan.

        Args:
            item_ids: Stable UUIDs of the objects to delete (from list_objects),
                each at most once.
            contained_plants: 'keep' or 'delete', as described above.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "delete_objects", item_ids=item_ids, contained_plants=contained_plants
            )
        )
        return ObjectsWriteResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="core",
            additive=False, idempotent=False)
    async def move_objects(item_ids: list[str], dx: float, dy: float) -> ObjectsMoveResult:
        """Move several objects by one relative offset in ONE undoable step.

        The canvas is CAD Y-up: a positive dy moves the objects NORTH (up on
        screen), a negative dy moves them SOUTH (down); a positive dx moves them
        east (right), a negative dx west. Offsets are in scene centimetres, the same
        frame the read tools report, so to move objects south pass a NEGATIVE dy.

        This is the arrow-key nudge with an explicit offset. Moving a bed, container
        or trellis carries the plants it holds along (the result's children_moved
        counts those extra objects); a plant that is listed too moves once. Every
        object moves by the same offset, which is CLAMPED so that the whole set
        stays on the canvas: an offset that would push any object off the plan is
        trimmed for all of them.

        Constrained objects move as the arrow keys move them: the objects are held
        at their new place and every constraint partner the solver must move follows,
        in the same undo step (moved_objects lists every object that moved, with its
        old and new centre); a plant with constraints of its own is not carried.

        Fails, changing nothing, if the list is empty or names an object twice (in any spelling of its id), if
        any id is invalid, unknown, a group member (address the group itself), a
        journal pin or on a locked layer, if any object is locked in place (unlock it
        with unlock_object_position), if the constraints cannot all hold afterwards
        (remove the one in the way with remove_constraints) or a constraint reaches
        into a group, if dx and dy are both 0, or if the clamp reduces the move to
        nothing because the objects are already at the canvas edge. It also fails,
        changing nothing, if a moved bed, container or trellis holds a plant on a locked
        layer: unlock that layer first with set_layer_property(layer_id, locked=False).

        Args:
            item_ids: Stable UUIDs of the objects (from list_objects), each at most
                once.
            dx: Horizontal offset in scene cm: positive east (right), negative west.
            dy: Vertical offset in scene cm: positive NORTH (up on screen), negative
                SOUTH (down). To move objects south, pass a negative dy.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("move_objects", item_ids=item_ids, dx=dx, dy=dy)
        )
        return ObjectsMoveResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="core",
            additive=False, idempotent=False)
    async def group_objects(item_ids: list[str]) -> ObjectsWriteResult:
        """Group two or more objects into one movable unit in ONE undoable step.

        The new group's id is returned in created_ids; address the group by that id
        from now on (its members are no longer addressable one by one). IMPORTANT:
        the group takes the layer of the FIRST member (in the order of item_ids)
        that is on a layer, and EVERY member, everything inside a member that is
        itself a group, and each member house's linked roof ridge is moved onto that
        layer in the same step. The result's layer_id is the layer everything ended
        up on. Undo (Ctrl+Z) dissolves the group and puts every object back on its
        own layer.

        Fails, changing nothing, if fewer than 2 ids are given, if the list names an
        object twice (in any spelling of its id), if an id is invalid or unknown, is a member of a group, a
        journal pin or on a locked layer, or if an id names a roof ridge (a ridge
        belongs to its house: pass the house instead).

        Args:
            item_ids: Stable UUIDs of the top-level objects to group (from
                list_objects), at least 2, each at most once. The first one decides
                the layer.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("group_objects", item_ids=item_ids)
        )
        return ObjectsWriteResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="core",
            additive=False, idempotent=False)
    async def ungroup_objects(group_ids: list[str]) -> ObjectsWriteResult:
        """Dissolve one or more groups into their members in ONE undoable step.

        The freed members become independent top-level objects and are returned in
        item_ids (the group ids are gone afterwards). Each member ends up on its
        GROUP's layer, not the layer it had before it was grouped. Undo (Ctrl+Z)
        restores every group and each member's previous layer. The result's layer_id
        is that layer when all the groups were on the same one, otherwise null. Only
        the groups listed are dissolved; a group inside a group stays a group.

        Fails, changing nothing, if the list is empty or names a group twice (in any spelling of its id), if an
        id is invalid or unknown, is a member of another group (address the outer
        group), is on a locked layer, or is not a group at all; and if a group has a
        transform or a member it cannot hand back (such a group stays grouped: move
        or rotate it as a whole).

        Args:
            group_ids: Stable UUIDs of top-level groups (group_objects returns them
                in created_ids; list_objects shows them), each at most once.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("ungroup_objects", group_ids=group_ids)
        )
        return ObjectsWriteResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="cad",
            additive=False, idempotent=True)
    async def align_objects(item_ids: list[str], mode: AlignModeName) -> ObjectsWriteResult:
        """Align several objects to the edge or centre of the whole set in ONE undoable step.

        There is no anchor object: the reference is the bounding box of ALL the
        listed objects, and each object slides along one axis only. Compass meaning
        of each mode, measured in the plan's frame (x east, y north):
        'LEFT' aligns every object's WEST edge to the westernmost edge of the set;
        'RIGHT' aligns every EAST edge to the easternmost edge;
        'CENTER_H' puts every object's centre on the set's central north-south line
        (objects slide east or west);
        'TOP' aligns every object's NORTH edge to the northernmost edge of the set
        (the highest edge on screen, largest y in the Y-up scene);
        'BOTTOM' aligns every object's SOUTH edge to the southernmost edge of the
        set (the lowest edge on screen, smallest y);
        'CENTER_V' puts every object's centre on the set's central east-west line
        (objects slide north or south).
        Rotated objects and groups use their outer frame. Each object's move is
        clamped so it stays on the canvas, and a bed's plants and bound reference
        points go with it.

        Fails, changing nothing, if fewer than 2 ids are given, if the list names an
        object twice (in any spelling of its id), if an id is invalid, unknown, a group member, a journal pin or
        on a locked layer, if any object (or a member of a group) takes part in a
        geometric constraint (inspect with get_geometry, remove it in the app), or
        if nothing would move because the objects are already aligned (so a repeat
        of the same call is refused and changes nothing).

        Args:
            item_ids: Stable UUIDs of the objects (from list_objects), at least 2,
                each at most once.
            mode: 'LEFT', 'RIGHT', 'TOP', 'BOTTOM', 'CENTER_H' or 'CENTER_V', as
                described above.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("align_objects", item_ids=item_ids, mode=mode)
        )
        return ObjectsWriteResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="cad",
            additive=False, idempotent=True)
    async def distribute_objects(
        item_ids: list[str], mode: DistributeModeName
    ) -> ObjectsWriteResult:
        """Space several objects at equal intervals in ONE undoable step.

        The objects are sorted by the position of their centres along one axis. The
        two outermost stay where they are and every object between them is moved
        along that axis so the CENTRES are equally spaced (the gaps between edges are
        equal only when the objects have the same size). 'HORIZONTAL' works along
        the west-east axis: the westernmost and easternmost object stay and the
        others slide east or west. 'VERTICAL' works along the south-north axis: the
        southernmost and northernmost object stay and the others slide north or
        south. The result does not depend on which end is called first. Each move is
        clamped so the object stays on the canvas, and a bed's plants go with it.

        Fails, changing nothing, if fewer than 3 ids are given, if the list names an
        object twice (in any spelling of its id), if an id is invalid, unknown, a group member, a journal pin or
        on a locked layer, if any object (or a member of a group) takes part in a
        geometric constraint (inspect with get_geometry, remove it in the app), or
        if nothing would move because the centres are already equally spaced (so a
        repeat of the same call is refused and changes nothing).

        Args:
            item_ids: Stable UUIDs of the objects (from list_objects), at least 3,
                each at most once.
            mode: 'HORIZONTAL' (west-east) or 'VERTICAL' (south-north).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("distribute_objects", item_ids=item_ids, mode=mode)
        )
        return ObjectsWriteResult(**result)

    @r.tool(effect="plan_write", gate="write_token", toolset="core",
            additive=False, idempotent=False)
    async def arrange_objects(
        item_ids: list[str], action: ArrangeAction
    ) -> ObjectsWriteResult:
        """Bring several objects to the front / forward, or send them backward / to the
        back, in ONE undoable step.

        Reorders the listed objects within their OWN layer only, never across layers;
        objects on different layers are each arranged in their own layer. The listed
        objects move together as a block and keep their order among themselves.
        'bring_to_front'/'send_to_back' move them to the top/bottom of their layer;
        'bring_forward'/'send_backward' step them past the single nearest object of
        the layer that OVERLAPS them and is not listed (a non-overlapping neighbour is
        skipped entirely). A ground surface without a height (lawn, path, terrace,
        pond, in-ground bed) is always drawn below the other objects and is arranged
        among the ground surfaces only. A bed carries its plants along, and a plant
        never goes below its own bed.

        Fails, changing nothing, if the list is empty or names an object twice (in any spelling of its id), if an
        id is invalid, unknown, a group member, a journal pin or on a locked layer,
        or if the order would not change; the error then names the outcome word:
        already_at_front, already_at_back, no_overlap_above, no_overlap_below, or
        nothing_selected (no listed object is on a layer that can be arranged).

        Args:
            item_ids: Stable UUIDs of the objects (from list_objects), each at most
                once.
            action: 'bring_to_front', 'bring_forward', 'send_backward' or
                'send_to_back'.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("arrange_objects", item_ids=item_ids, action=action)
        )
        return ObjectsWriteResult(**result)
