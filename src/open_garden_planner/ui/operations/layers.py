"""Layer operations (US-D2.4, #813): the bodies behind the layer tools and panel.

Every write runs the SAME ``core/commands.py`` layer command the Layers panel runs,
one undo step per call, except ``set_active_layer``: the active layer is session
state (never saved, never dirtying the document), so it is declared not undoable.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any
from uuid import UUID

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.resolve import (
    RESOLVE_IDS_CODES,
    item_center,
    require_layer_name,
    resolve_item,
    resolve_layer,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: The refusal codes the Layers panel's writes can meet (create, rename, delete and the
#: visibility, lock and opacity controls); the app maps each to a text (#826 group B).
LAYER_PANEL_CODES = frozenset({
    "invalid_layer_id", "unknown_layer", "empty_name", "unchanged", "locked_layer",
    "last_layer",
})

#: The refusal codes ``set_objects_layer`` can raise: the id-list rule's, the target
#: layer's and ``unchanged``; the Find & Replace panel's Apply maps each to a text (#826).
SET_OBJECTS_LAYER_CODES = RESOLVE_IDS_CODES | {"invalid_layer_id", "unknown_layer", "unchanged"}

#: Why set_active_layer pushes no undo step.
ACTIVE_LAYER_REASON = (
    "The active layer is session state: it is not saved with the plan and does not "
    "mark the document dirty."
)


@operation(domain="layers", effect="plan_write", gate="write_token")
def set_object_layer(ctx: OpContext, *, item_id: str, layer_id: str) -> dict[str, Any]:
    """Main-thread body of ``set_object_layer`` — one ``MoveToLayerCommand``.

    Mirrors the GUI's single-selection "Move to Layer" exactly: only the
    addressed object changes layer — a bed's contained plants keep their
    own layer, just as they would when the user moves the bed alone (the
    GUI's layer move works off ``selectedItems()``; plants are not
    auto-selected with their bed). ``MoveToLayerCommand`` snapshots the
    item's original ``layer_id`` AND ``stack_order``, so undo restores the
    object to its exact previous layer position (issue #338 semantics).

    Refuses, via the shared chokepoints: a group member, a journal pin, or
    an item on a locked layer (``_resolve_agent_item``); an unknown layer,
    a LOCKED target layer (the creation-side lock policy — the GUI clears
    interaction flags on locked layers, so nothing can be placed there),
    or a no-op move onto the layer the object already occupies
    (``set_parent_bed``'s loud-no-op precedent — a pushed no-op command
    would pollute the undo stack with a step that changes nothing).
    """
    from open_garden_planner.core.commands import MoveToLayerCommand
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )
    from open_garden_planner.ui.operations.resolve import object_type_name

    item = resolve_item(ctx, item_id, include_curves=True)
    if isinstance(item, (ConstructionLineItem, ConstructionCircleItem)):
        kind = object_type_name(item)
        raise OperationRefused(
            "unsupported_kind",
            f"{item_id} is a {kind}; construction helpers carry no layer and cannot be "
            f"moved to a layer.",
        )
    layer = resolve_layer(ctx, layer_id)
    _require_unlocked_target(layer)
    if getattr(item, "layer_id", None) == layer.id:
        raise OperationRefused(
            "unchanged", f"{item_id} is already on layer {layer.name!r}; nothing to do."
        )
    cmd = MoveToLayerCommand([item], layer.id, ctx.scene, layer.name)
    ctx.command_manager.execute(cmd)
    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "set_object_layer",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "layer_id": str(layer.id),
    }


def _require_unlocked_target(layer: Any) -> None:
    """Refuse a locked target layer (``locked_layer``); the agent's text of #813."""
    if layer.locked:
        raise OperationRefused(
            "locked_layer",
            f"The target layer {layer.name!r} is locked; objects cannot be "
            "moved onto a locked layer. Unlock it first with "
            "set_layer_property(layer_id, locked=False).",
        )


@operation(domain="layers", effect="plan_write", gate="write_token")
def set_objects_layer(
    ctx: OpContext,
    *,
    item_ids: list[str],
    layer_id: str,
    onto_locked: bool = False,
    allow_journal_pin: bool = False,
) -> dict[str, Any]:
    """Move several objects onto one layer as ONE ``MoveToLayerCommand`` step (#826).

    The canvas context menu's "Move to Layer" moves the whole selection in one step,
    and the Properties panel's Layer field moves the one object it shows; both run
    this body. The ids follow the list rule of every multi-object tool
    (``resolve.resolve_ids``: a group member, a journal pin, an object on a locked
    layer, an unknown or repeated id are refused, as ``set_object_layer`` refuses
    them). Objects already on the layer are left out of
    the change (the command skips them); when every one is, the request is refused
    (``unchanged``).

    ``onto_locked`` and ``allow_journal_pin`` are the GUI's alone (the agent's tool
    never passes them): the context menu and the panel list every layer, a locked one
    too, and a user may file objects away onto a locked layer; and the selection's
    layer move has always carried a selected journal pin along (only its layer
    attribute changes, never its note). An agent is refused both, as
    ``set_object_layer`` refuses them.

    ``onto_locked``, ``allow_journal_pin`` are GUI-only: ``core.operations.GUI_ONLY_KWARGS``
    lists them and gate G4 fails a tool that passes one.
    """
    from open_garden_planner.core.commands import MoveToLayerCommand
    from open_garden_planner.ui.operations.resolve import resolve_ids

    def _resolve(context: OpContext, text: str) -> Any:
        return resolve_item(
            context, text, include_curves=True, allow_journal_pin=allow_journal_pin
        )

    items = resolve_ids(ctx, item_ids, tool="set_objects_layer", resolver=_resolve)
    layer = resolve_layer(ctx, layer_id)
    if not onto_locked:
        _require_unlocked_target(layer)
    moving = [item for item in items if getattr(item, "layer_id", None) != layer.id]
    if not moving:
        raise OperationRefused(
            "unchanged", f"Every object is already on layer {layer.name!r}; nothing to do."
        )
    # every named object, as the GUI always passed them: the command leaves one already
    # on the layer alone, and its undo label counts what the user selected
    cmd = MoveToLayerCommand(items, layer.id, ctx.scene, layer.name)
    ctx.command_manager.execute(cmd)
    return {
        "action": "set_objects_layer",
        "undo_description": cmd.english_description,
        "item_ids": [str(item.item_id) for item in items],
        "changed_item_ids": [str(item.item_id) for item in moving],
        "layer_id": str(layer.id),
    }


def move_items_to_layer(widget: Any, items: list[Any], layer_id: Any) -> bool:
    """A GUI layer move of ``items``: ``set_objects_layer`` as ONE step (#826).

    The canvas context menu's Move to Layer, the Properties panel's Layer field and
    the item Properties dialog run it with the app's context (``item_context``). They
    list every layer, a locked one too, as they always did (``onto_locked``). Returns
    ``False`` when nothing moved. A refusal is not one these surfaces produce (they
    offer the plan's layers for a selectable object): it is logged, never raised out
    of a Qt handler. Items in no plan's scene (a loose item a test builds) take the
    layer id directly: no plan holds them.
    """
    import logging

    from open_garden_planner.ui.operations.context import in_plan_scene, item_context

    if not items or layer_id is None:
        return False
    if not in_plan_scene(items[0]):
        for item in items:
            item.layer_id = layer_id
        return True
    context = item_context(widget, items[0])
    if context is None:  # pragma: no cover - an item in a plan's scene has a context
        return False
    try:
        set_objects_layer(
            context,
            item_ids=[str(item.item_id) for item in items],
            layer_id=str(layer_id),
            onto_locked=True,
            allow_journal_pin=True,
        )
    except OperationRefused as refused:
        logging.getLogger(__name__).warning("Layer change refused: %s", refused)
        return False
    return True


@operation(domain="layers", effect="plan_write", gate="write_token")
def create_layer(ctx: OpContext, *, name: str) -> dict[str, Any]:
    """Main-thread body of ``create_layer`` — one ``AddLayerCommand``.

    Same command the Layers panel's add button runs: the new layer is
    inserted at the TOP of the stack and becomes the ACTIVE layer, so a
    subsequent ``create_object`` lands on it — asserted end to end in the
    integration tests, since that interaction is the point of the tool.
    """
    from open_garden_planner.core.commands import AddLayerCommand
    from open_garden_planner.models.layer import Layer

    clean = require_layer_name(name)
    layer = Layer(name=clean)
    cmd = AddLayerCommand(ctx.scene, layer)
    ctx.command_manager.execute(cmd)
    return {
        "item_id": None,
        "action": "create_layer",
        "undo_description": cmd.english_description,
        "layer_id": str(layer.id),
    }


@operation(domain="layers", effect="plan_write", gate="write_token")
def rename_layer(ctx: OpContext, *, layer_id: str, name: str) -> dict[str, Any]:
    """Main-thread body of ``rename_layer`` — one ``RenameLayerCommand``.

    Works on a locked layer too: the lock protects the layer's OBJECTS
    from editing, not the layer's own name — the Layers panel renames a
    locked layer exactly the same way.
    """
    from open_garden_planner.core.commands import RenameLayerCommand

    layer = resolve_layer(ctx, layer_id)
    clean = require_layer_name(name)
    if layer.name == clean:
        raise OperationRefused(
            "unchanged", f"Layer {layer.name!r} already has that name; nothing to do."
        )
    cmd = RenameLayerCommand(ctx.scene, layer, clean)
    ctx.command_manager.execute(cmd)
    return {
        "item_id": None,
        "action": "rename_layer",
        "undo_description": cmd.english_description,
        "layer_id": str(layer.id),
    }


@operation(domain="layers", effect="plan_write", gate="write_token")
def delete_layer(ctx: OpContext, *, layer_id: str) -> dict[str, Any]:
    """Main-thread body of ``delete_layer`` — one ``DeleteLayerCommand``.

    Deleting a layer NEVER deletes its objects: ``DeleteLayerCommand``'s
    existing policy (which this tool follows exactly, rather than inventing
    a second one) moves them to a sibling replacement layer, and the whole
    thing — layer removal plus every object reassignment — is ONE undo
    step. ``objects_moved`` reports how many were reassigned.

    Refuses a locked layer (ADR-036 D2.4: the lock is the user's "agent,
    keep out" signal; deleting the layer out from under that protection
    would defeat it — an agent-side hardening the ADR records) and refuses
    to delete the plan's only layer (the command itself requires a
    replacement to exist).
    """
    from open_garden_planner.core.commands import DeleteLayerCommand

    layer = resolve_layer(ctx, layer_id)
    if layer.locked:
        raise OperationRefused(
            "locked_layer",
            f"The layer {layer.name!r} is locked, so it cannot be deleted. "
            "Unlock it first with set_layer_property(layer_id, "
            "locked=False) and then delete it."
        )
    if len(ctx.scene.layers) <= 1:
        raise OperationRefused(
            "last_layer",
            f"Cannot delete {layer.name!r}: it is the plan's only layer. "
            "A plan always keeps at least one layer."
        )
    objects_moved = sum(
        1
        for item in ctx.scene.items()
        if getattr(item, "layer_id", None) == layer.id
    )
    cmd = DeleteLayerCommand(ctx.scene, layer.id)
    ctx.command_manager.execute(cmd)
    return {
        "item_id": None,
        "action": "delete_layer",
        "undo_description": cmd.english_description,
        "layer_id": str(layer.id),
        "objects_moved": objects_moved,
    }


@operation(domain="layers", effect="view", gate="write_token",
           undo="not_undoable", reason=ACTIVE_LAYER_REASON)
def set_active_layer(ctx: OpContext, *, layer_id: str) -> dict[str, Any]:
    """Main-thread body of ``set_active_layer``.

    Deliberately NOT a command: the active layer is session state — it is
    never persisted to ``.ogp`` and never marks the document dirty, and
    the GUI switches it the same way (the Layers panel's row click calls
    ``CanvasScene.set_active_layer`` directly, application.py's
    ``_on_active_layer_changed``). Wrapping it in a command would push an
    undo step that changes no document state. The result says so plainly
    instead of pretending there is something to Ctrl+Z.

    Works on a locked layer: activating changes where NEW objects would
    land, and creating onto a locked layer is refused separately
    (``resolve.creation_target_layer``) — the lock stays load-bearing.
    """
    layer = resolve_layer(ctx, layer_id)
    active = ctx.scene.active_layer
    if active is not None and active.id == layer.id:
        raise ValueError(
            f"Layer {layer.name!r} is already the active layer; nothing "
            "to do."
        )
    ctx.scene.set_active_layer(layer)
    return {
        "item_id": None,
        "action": "set_active_layer",
        # Not a command description: there is no undo step for session
        # state. Agent-facing text is an English API contract (no tr()).
        "undo_description": (
            f"Set active layer '{layer.name}' (session state — not an "
            "undo step; the active layer is not part of the document)"
        ),
        "layer_id": str(layer.id),
    }


@operation(domain="layers", effect="plan_write", gate="write_token")
def set_layer_property(
    ctx: OpContext,
    *,
    layer_id: str,
    visible: bool | None = None,
    opacity: float | None = None,
    locked: bool | None = None,
    previous_opacity: float | None = None,
) -> dict[str, Any]:
    """Main-thread body of ``set_layer_property`` — one command, one property.

    ``previous_opacity`` is the Layers panel's (GUI-only; the agent's tool never passes
    it): the slider previews the opacity live, so when the drag is committed the layer
    already shows the new value; the panel passes the value snapshotted at the drag's
    start, which the step restores on undo (#826 group B).

    ``locked`` IS changeable in both directions (issue #365, a deliberate
    policy reversal of ADR-036's D2.4 addendum): the project owner decided
    agents may lock and unlock layers. It goes through the SAME
    ``SetLayerPropertyCommand`` the Layers panel's lock toggle runs, so it
    is one undo step like every other property and there is no second
    write path.

    What did NOT change: a locked layer's OBJECTS are still protected. The
    item-level guard in ``_resolve_agent_item`` tests the layer's *current*
    lock state, so an agent that wants to edit a locked layer unlocks it
    first and edits second — two calls, two undo steps, both visible to the
    user. The other locked-layer refusals (create onto a locked layer,
    deleting a locked layer) stay absolute for the same reason.

    Exactly one of ``visible``/``opacity``/``locked`` may be given per call:
    each maps to one ``SetLayerPropertyCommand``, and one agent call is one
    undo step (invariants #4/#13) — two properties would be two steps, so
    the tool refuses rather than silently over-stepping.

    Changing visibility/opacity of a LOCKED layer is allowed: the lock
    protects the layer's objects from editing, not the layer's own display
    properties — same as the Layers panel, which keeps both controls live
    on a locked layer.

    ``previous_opacity`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4
    fails a tool that passes one.
    """
    from open_garden_planner.core.commands import SetLayerPropertyCommand

    given = [
        name
        for name, value in (
            ("visible", visible),
            ("opacity", opacity),
            ("locked", locked),
        )
        if value is not None
    ]
    if not given:
        raise ValueError(
            "Pass 'visible' (bool), 'opacity' (0.0-1.0) and/or 'locked' "
            "(bool) — there is nothing to change otherwise."
        )
    if len(given) > 1:
        raise ValueError(
            f"Pass exactly ONE of 'visible'/'opacity'/'locked' per call: "
            f"each property change is one undo step, and one call is one "
            f"undo step. Got {', '.join(given)} — make separate calls."
        )
    layer = resolve_layer(ctx, layer_id)
    if visible is not None:
        new_visible = bool(visible)
        if layer.visible == new_visible:
            raise OperationRefused(
                "unchanged",
                f"Layer {layer.name!r} is already "
                f"{'visible' if new_visible else 'hidden'}; nothing to do."
            )
        cmd = SetLayerPropertyCommand(
            ctx.scene, layer, "visible", layer.visible, new_visible
        )
    elif locked is not None:
        new_locked = bool(locked)
        if layer.locked == new_locked:
            raise OperationRefused(
                "unchanged",
                f"Layer {layer.name!r} is already "
                f"{'locked' if new_locked else 'unlocked'}; nothing to do."
            )
        cmd = SetLayerPropertyCommand(
            ctx.scene, layer, "locked", layer.locked, new_locked
        )
    else:
        if opacity is None:  # unreachable: exactly one property was given
            raise ValueError("Pass 'visible', 'opacity' or 'locked'.")
        new_opacity = float(opacity)
        if not math.isfinite(new_opacity) or not (0.0 <= new_opacity <= 1.0):
            raise ValueError(
                f"opacity must be a number between 0.0 and 1.0, got "
                f"{opacity!r}"
            )
        old_opacity = layer.opacity if previous_opacity is None else float(previous_opacity)
        if abs(old_opacity - new_opacity) < 1e-9:
            raise OperationRefused(
                "unchanged",
                f"Layer {layer.name!r} already has opacity "
                f"{new_opacity:g}; nothing to do.",
            )
        cmd = SetLayerPropertyCommand(
            ctx.scene, layer, "opacity", old_opacity, new_opacity
        )
    ctx.command_manager.execute(cmd)
    return {
        "item_id": None,
        "action": "set_layer_property",
        "undo_description": cmd.english_description,
        "layer_id": str(layer.id),
    }


@operation(domain="layers", effect="plan_write", gate="write_token")
def reorder_layers(ctx: OpContext, *, layer_ids: list[str]) -> dict[str, Any]:
    """Put the plan's layers in a new stacking order: one ``ReorderLayersCommand`` (#813).

    ``layer_ids`` is the COMPLETE new order, bottom to top: the first id is drawn
    first (underneath), the last on top. It must name every layer of the plan exactly
    once. The Layers panel's drag-and-drop calls this same body with the order the
    user dropped. Undo restores the previous order and each layer's previous z-order.

    Refuses, before anything changes: an id that is not a UUID, an id given twice, an
    unknown id, a missing layer, and an order that is the current one (code
    ``unchanged``; the panel ignores that one silently, a drag that ends where it
    started).
    """
    from open_garden_planner.core.commands import ReorderLayersCommand

    scene = ctx.scene
    current = list(scene.layers)  # first = top, the scene's own order
    by_id = {layer.id: layer for layer in current}
    if not isinstance(layer_ids, list) or not all(isinstance(i, str) for i in layer_ids):
        raise OperationRefused(
            "not_a_list", "layer_ids must be a list of layer id strings (from list_layers)."
        )
    parsed: list[UUID] = []
    for text in layer_ids:
        try:
            parsed.append(UUID(text))
        except ValueError:
            raise OperationRefused(
                "invalid_id", f"Not a valid layer id: {text!r}. Use list_layers for the ids."
            ) from None
    repeated = sorted({str(u) for u in parsed if parsed.count(u) > 1})
    if repeated:
        raise OperationRefused(
            "repeated_id", f"Each layer must appear once; repeated: {', '.join(repeated)}."
        )
    unknown = [str(u) for u in parsed if u not in by_id]
    if unknown:
        raise OperationRefused(
            "unknown_layer",
            f"No layer with id {', '.join(unknown)}. Use list_layers to see the plan's layer ids.",
        )
    missing = [str(layer.id) for layer in current if layer.id not in set(parsed)]
    if missing:
        raise OperationRefused(
            "incomplete",
            "layer_ids must list EVERY layer of the plan, bottom to top; missing: "
            f"{', '.join(missing)}. Read list_layers and pass all of its ids.",
        )
    new_top_first = [by_id[u] for u in reversed(parsed)]
    if [layer.id for layer in new_top_first] == [layer.id for layer in current]:
        raise OperationRefused(
            "unchanged", "The layers are already in that order; nothing to change."
        )
    cmd = ReorderLayersCommand(scene, new_top_first)
    ctx.command_manager.execute(cmd)
    return {
        "action": "reorder_layers",
        "undo_description": cmd.english_description,
        "layer_ids": [str(layer.id) for layer in reversed(scene.layers)],
    }
