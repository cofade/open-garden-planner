"""Agent API tools: layers (US-D2.4).

The read side is ``list_layers``. Every write runs the SAME ``core/commands.py``
layer command the GUI's own surfaces run (invariant #5): exactly one undo step per
call, except ``set_active_layer``, which is session state and says so.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.mapping import layers_from_snapshot
from open_garden_planner.core.agent.schema import (
    Layer,
    LayerOrderResult,
    ObjectsLayerResult,
    WriteResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the layer tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_layers() -> list[Layer]:
        """List the plan's layers, top of the stack first (US-D2.4).

        Each layer carries its stable id (address layers by this — names are
        not unique), visibility, lock state, opacity, z-order, whether it is
        the ACTIVE layer new objects land on, and its top-level object count.
        The same list is embedded in get_plan_summary's 'layers' field.

        A locked layer protects its OBJECTS: while it is locked, the write
        tools refuse to edit objects on it, move objects onto it, or delete
        it. The lock itself IS agent-writable via set_layer_property
        (issue #365), so an agent that needs to edit a locked layer unlocks it
        first and edits second — two calls, two undo steps, both visible.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return layers_from_snapshot(snapshot)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_object_layer(item_id: str, layer_id: str) -> WriteResult:
            """Move one object to a different layer (one undoable step).

            Only the addressed object changes layer: a bed's contained plants
            keep their own layer, exactly as when the user moves the bed alone
            via the GUI's "Move to Layer" menu. Undo restores the object's
            original layer AND its exact stacking position within it.

            Layer ids come from list_layers (or any object's layer_id field).
            Arcs and bezier curves move between layers like any other object;
            helper (construction) lines and circles carry no layer and are
            refused. Fails if the object is on a locked layer, if the TARGET layer is
            locked, if the object is a journal pin or a group member, if
            either id is unknown, or if the object is already on that layer.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                layer_id: The target layer's stable UUID (from list_layers).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_object_layer", item_id=item_id, layer_id=layer_id)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_objects_layer(item_ids: list[str], layer_id: str) -> ObjectsLayerResult:
            """Move several objects to one layer as ONE undoable step.

            The app's "Move to Layer" on a selection: every named object goes to
            the layer, and one undo puts each back on its own layer at its exact
            stacking position. Only the named objects move: a bed's contained
            plants keep their own layer. An object already on that layer is left
            as it is (changed_item_ids lists the ones that moved).

            Layer ids come from list_layers; object ids from list_objects. Fails,
            changing nothing, if any object is unknown, named twice, a journal
            pin, a group member or on a locked layer, if the layer is unknown or
            locked, or if every object is already on that layer.

            Args:
                item_ids: The objects' stable UUIDs (from list_objects), each once.
                layer_id: The target layer's stable UUID (from list_layers).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_objects_layer", item_ids=item_ids, layer_id=layer_id
                )
            )
            return ObjectsLayerResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def create_layer(name: str) -> WriteResult:
            """Create a new layer at the TOP of the stack and activate it.

            Mirrors the Layers panel's add button: the new layer becomes the
            active layer, so objects created afterwards (create_object) land
            on it until the user or set_active_layer switches again. Undo
            removes the layer and restores the previously active one. The new
            layer's id comes back as layer_id.

            Fails if the name is empty or whitespace-only. Duplicate names are
            allowed (as in the app) — address layers by id, not name.

            Args:
                name: Display name for the new layer.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("create_layer", name=name)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def rename_layer(layer_id: str, name: str) -> WriteResult:
            """Rename a layer (one undoable step).

            Works on a locked layer too — the lock protects the layer's
            objects from editing, not the layer's own name.

            Fails if the id is unknown, if the name is empty or
            whitespace-only, or if the layer already has that name.

            Args:
                layer_id: The layer's stable UUID (from list_layers).
                name: The new display name.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("rename_layer", layer_id=layer_id, name=name)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def delete_layer(layer_id: str) -> WriteResult:
            """Delete a layer — its objects SURVIVE on a sibling layer.

            Deleting a layer never deletes the objects on it: they are moved
            to a replacement layer (the topmost remaining one), and the layer
            removal plus every object reassignment is ONE undo step. The
            result's objects_moved reports how many objects were reassigned.

            Fails if the layer is locked (unlock it first with
            set_layer_property(layer_id, locked=False) — a locked layer's
            objects are protected, but the lock itself is agent-writable since
            issue #365), if it is the plan's only layer, or if the id is
            unknown. It also fails if the replacement layer is locked: unlock
            the replacement layer first.

            Args:
                layer_id: The layer's stable UUID (from list_layers).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_layer", layer_id=layer_id)
            )
            return WriteResult(**result)

        @r.tool(effect="view", gate="write_token", toolset="core", additive=False, idempotent=True)
        async def set_active_layer(layer_id: str) -> WriteResult:
            """Switch which layer new objects land on.

            Session state, NOT a document change: there is no undo step (the
            active layer is not saved with the plan), the plan is not marked
            dirty, and no object moves. Undoable layer edits are the other
            five layer tools. The Layers panel's selection follows the switch.

            Fails if the id is unknown or the layer is already active.
            Activating a locked layer is allowed, but creating onto it is not
            (create_object refuses a locked active layer).

            Args:
                layer_id: The layer's stable UUID (from list_layers).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_active_layer", layer_id=layer_id)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_layer_property(
            layer_id: str,
            visible: bool | None = None,
            opacity: float | None = None,
            locked: bool | None = None,
        ) -> WriteResult:
            """Show/hide a layer, set its opacity, or lock/unlock it (one undoable step).

            Pass exactly ONE of 'visible'/'opacity'/'locked' per call — each
            property change is one undo step, and one call is one undo step;
            make separate calls to change more than one. Hiding a layer hides
            every object on it (render_canvas_image without a layers argument
            reflects it); the change is undoable like the Layers panel's eye
            toggle.

            'locked' IS changeable, in both directions (issue #365 — a
            deliberate policy reversal of the original D2.4 decision). While a
            layer is locked, the write tools refuse to edit its objects, move
            objects onto it, or delete it; to edit a locked layer, unlock it
            first and edit second. Both calls are ordinary undo steps, so the
            user sees and can reverse the whole sequence.

            Fails if the id is unknown, if none or more than one of
            'visible'/'opacity'/'locked' are given, if opacity is outside
            [0.0, 1.0], or if the layer already has the requested value.

            Args:
                layer_id: The layer's stable UUID (from list_layers).
                visible: True to show the layer, False to hide it.
                opacity: Layer opacity, 0.0 (invisible) to 1.0 (opaque).
                locked: True to lock the layer, False to unlock it. While
                    locked, the write tools refuse to edit its objects.
            """
            # Called by keyword: visible/locked are both bool|None, so a
            # transposition would be type-identical — which is exactly why the
            # one-property-per-call rule is enforced in the provider, not here.
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_layer_property",
                    layer_id=layer_id,
                    visible=visible,
                    opacity=opacity,
                    locked=locked,
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def reorder_layers(layer_ids: list[str]) -> LayerOrderResult:
            """Put the plan's layers in a new stacking order (one undoable step).

            layer_ids is the COMPLETE new order, BOTTOM TO TOP: the first id is
            drawn underneath everything, the last id on top. Note that list_layers
            lists the layers TOP first, so reverse its order before editing it.
            Every layer of the plan must appear exactly once; objects keep their
            own layer and their order within it. The same as dragging rows in the
            Layers panel. One Ctrl+Z (or undo) restores the previous order.

            Fails if an id is not a layer id of this plan, if an id is repeated,
            if any layer is missing (read list_layers and pass all of its ids),
            or if the layers are already in that order. A refused call changes
            nothing.

            Args:
                layer_ids: Every layer's stable UUID (from list_layers), bottom
                    layer first, top layer last.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("reorder_layers", layer_ids=layer_ids)
            )
            return LayerOrderResult(**result)
