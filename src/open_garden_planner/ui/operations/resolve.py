"""Helpers every operation body shares: id resolution with its refusal rules (#813).

Moved verbatim from ``app/agent_host.py`` (where ``AgentHost`` keeps one-line shims
of each until issue #826). One chokepoint per rule, so every tool refuses a bad id,
a locked layer, a group member or a journal pin with the same wording:

* :func:`resolve_item` for a write, :func:`resolve_read_item` for a read;
* :func:`resolve_layer`, :func:`resolve_plant`, :func:`require_layer_name`;
* :func:`resolve_ids` for a list of ids (one set of list refusals for every tool);
* :func:`require_unique_items`, :func:`require_unconstrained`,
  :func:`require_unconstrained_items`;
* :func:`item_center`, the centre the read tools report.

``find_item_by_id`` needs a ``UUID``: :func:`resolve_item` parses the text id first.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from open_garden_planner.core.plant_renderer import is_plant_type

if TYPE_CHECKING:
    from collections.abc import Callable

    from open_garden_planner.ui.operations.context import OpContext


def find_curve_or_construction(ctx: OpContext, uuid: UUID) -> Any:
    """The live arc, bezier curve, construction line or circle with this id, or ``None``.

    ``CanvasScene.find_item_by_id`` matches ``GardenItemMixin`` items only, and these four
    are not one (they carry their own ``item_id`` and ``to_dict``). The snapshot behind
    ``list_objects`` / ``get_object`` reports them, so an agent holds their ids; this is how
    a tool that addresses one finds it (``delete_object``, ``get_geometry``,
    ``set_curve_geometry``; #818).
    """
    from open_garden_planner.ui.canvas.items import (
        ArcItem,
        BezierItem,
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    kinds = (ArcItem, BezierItem, ConstructionLineItem, ConstructionCircleItem)
    for item in ctx.scene.items():
        if isinstance(item, kinds) and item.item_id == uuid:
            return item
    return None


def resolve_read_item(
    ctx: OpContext, item_id: str, *, include_curves: bool = False,
    allow_group_member: bool = False,
) -> Any:
    """Resolve a top-level live item for a read that needs Qt geometry.

    Read visibility intentionally differs from write protection: a locked
    layer or journal pin remains inspectable. ``include_curves`` also finds an arc, a
    bezier curve and the helper (construction) lines and circles.
    ``allow_group_member``: the reads of what an agent may edit on a member
    (``get_geometry``, ``list_object_properties``; #825) address one; the other reads
    still refuse a member.
    """
    from uuid import UUID

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    try:
        uuid = UUID(item_id)
    except (ValueError, TypeError) as exc:
        raise OperationRefused("invalid_id", f"Not a valid object id: {item_id!r}") from exc
    item = ctx.scene.find_item_by_id(uuid)
    if item is None and include_curves:
        item = find_curve_or_construction(ctx, uuid)
    if item is None:
        raise OperationRefused("unknown_object", f"No object with id {item_id}")
    if isinstance(item.parentItem(), GroupItem) and not allow_group_member:
        raise OperationRefused(
            "group_member",
            f"{item_id} is a member of a group; address the group itself "
            "rather than an individual member.",
        )
    return item


def resolve_item(
    ctx: OpContext, item_id: str, *, include_curves: bool = False,
    allow_journal_pin: bool = False, allow_group_member: bool = False,
) -> Any:
    """Look up a scene item by UUID string for a write tool, or raise.

    Raising here surfaces to the agent as a failed tool call (the bridge
    propagates the exception across the main-thread hop). ``include_curves`` also
    finds an arc, a bezier curve and the helper (construction) lines and circles, for
    the tools that address them (#818); the other write tools do not take them.

    A journal pin is refused unless ``allow_journal_pin``: only ``move_object`` and
    ``set_object_position`` pass it (#820; a user can drag a pin, so an agent may move
    one). Every other write tool still refuses a pin.

    A member of a group is refused unless ``allow_group_member``: since #825 the tools
    whose edit a user can make on a drilled-down member (FR-DRILL-02: move, resize,
    rotate, its appearance, species and notes) pass it, and each keeps the drill-down's
    own limits (a constrained member does not move; its layer does not change). Every
    other write tool still refuses a member, the vertex writes included (the drill-down
    offers no vertex editing).
    """
    from uuid import UUID

    from open_garden_planner.core.operations import OperationRefused

    try:
        uuid = UUID(item_id)
    except (ValueError, TypeError) as exc:
        raise OperationRefused("invalid_id", f"Not a valid object id: {item_id!r}") from exc
    item = ctx.scene.find_item_by_id(uuid)
    if item is None and include_curves:
        item = find_curve_or_construction(ctx, uuid)
    if item is None:
        raise OperationRefused("unknown_object", f"No object with id {item_id}")
    return ensure_item_editable(
        ctx, item, item_id, allow_journal_pin=allow_journal_pin,
        allow_group_member=allow_group_member,
    )


def ensure_item_editable(
    ctx: OpContext,
    item: Any,
    item_id: str,
    *,
    allow_journal_pin: bool = False,
    allow_group_member: bool = False,
) -> Any:
    """The write checks every resolved item shares, for an item already found.

    Factored out of :func:`resolve_item` so a compound operation that walks the scene
    (``set_plant_recipe`` on ``plan_species``) can preflight the objects it already
    holds instead of looking each one up again (#1040 senior review).
    """
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.canvas.items.group_item import GroupItem
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    if isinstance(item.parentItem(), GroupItem) and not allow_group_member:
        # A group member isn't a top-level object (list_objects skips it; only a
        # raw snapshot exposes its id nested in the group). The GUI edits one only
        # through the drill-down focus (FR-DRILL-02), whose edits the tools that
        # pass allow_group_member make (#825); cut, delete, a layer change and the
        # rest act on the whole group. Address the group by its own id.
        raise OperationRefused(
            "group_member",
            f"{item_id} is a member of a group; address the group itself "
            "(its own id) rather than an individual member.",
        )
    if isinstance(item.parentItem(), GroupItem) and not group_pose_is_saved(item):
        raise OperationRefused(
            "group_member",
            f"{item_id} is a member of a group that is scaled or sheared, a pose the "
            "plan cannot save, so its members cannot be edited one by one; address the "
            "group itself (its own id) rather than an individual member.",
        )
    if isinstance(item, JournalPinItem) and not allow_journal_pin:
        # Journal pins have their own ProjectData-linked path
        # (DeleteJournalNoteCommand prunes the note dict; a plain
        # DeleteItemsCommand would remove the pin but silently orphan the
        # note record). The journal tools are that path (#820); only
        # move_object / set_object_position take a pin here.
        raise OperationRefused(
            "journal_pin",
            f"{item_id} is a journal pin, not a garden object. Edit its note with "
            "edit_journal_note, delete it with delete_journal_note, or move it with "
            "move_object / set_object_position.",
        )
    if item_is_locked(ctx, item):
        # The GUI enforces layer-lock by clearing ItemIsSelectable/
        # ItemIsMovable, so a locked-layer item can't be dragged, arrow-
        # moved, or deleted at all (every GUI edit works off selectedItems()).
        # The agent resolves by UUID, bypassing selection — so honour the
        # lock explicitly here, the one chokepoint every write tool shares.
        raise OperationRefused(
            "locked_layer",
            f"{item_id} is on a locked layer. Unlock it with "
            "set_layer_property(layer_id, locked=False) and then retry — "
            "each is one undo step.",
        )
    return item


def group_pose_is_saved(item: Any) -> bool:
    """Whether every group around ``item`` has a pose the plan saves (#825).

    A group saves an offset and a turn (#1022); a scale or a shear is not saved and the
    GUI's group edits refuse it (``has_unsupported_base_transform``), so a member of such
    a group is not edited on its own either.
    """
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    node = item.parentItem()
    while isinstance(node, GroupItem):
        if abs(node.scale() - 1.0) > 1e-9 or node.has_unsupported_base_transform():
            return False
        node = node.parentItem()
    return True


def item_is_locked(ctx: OpContext, item: Any) -> bool:
    """Whether ``item`` sits on a locked layer (which the GUI makes
    entirely non-interactive)."""
    layer_id = getattr(item, "layer_id", None)
    if layer_id is None:
        return False
    layer = ctx.scene.get_layer_by_id(layer_id)
    return bool(layer is not None and layer.locked)


def item_constraints(ctx: OpContext, item: Any) -> list[Any]:
    """Every constraint (distance/fixed/tangent/…) referencing ``item``."""
    return ctx.scene.constraint_graph.get_item_constraints(item.item_id)


def document_items(ctx: OpContext) -> list[Any]:
    """Return every live serialized document item with a UUID.

    This deliberately uses the same predicate as project loading instead
    of a second ``GardenItemMixin``-only census: Arc/Bezier and other
    serialized classes can collide with a UUID too, and a delete receipt
    must not ignore them.
    """
    from open_garden_planner.core.project import ProjectManager

    # A static predicate: read from the class, so a context without a project manager
    # (the operation unit tests) runs the same check.
    return [
        item
        for item in ctx.scene.items()
        if ProjectManager._is_project_document_item(item)
        and item_uuid(item) is not None
    ]


def item_uuid(item: Any) -> Any:
    """Return a document item's UUID, or ``None`` for non-addressables."""
    value = getattr(item, "item_id", None)
    return value if isinstance(value, UUID) else None


def require_unique_items(
    ctx: OpContext,
    items: list[Any],
    *,
    action: str = "delete_object",
) -> None:
    """Refuse an operation if any target UUID occurs more than once live."""
    from collections import Counter

    from open_garden_planner.core.operations import OperationRefused

    target_ids = {item_uuid(item) for item in items}
    if None in target_ids:
        raise OperationRefused("invalid_id", f"{action} requires every target to have a UUID.")

    counts: Counter[Any] = Counter()
    for candidate in document_items(ctx):
        candidate_id = item_uuid(candidate)
        if candidate_id in target_ids:
            counts[candidate_id] += 1

    duplicates = [
        f"{candidate_id} ({count} live objects)"
        for candidate_id, count in sorted(counts.items(), key=lambda pair: str(pair[0]))
        if count > 1
    ]
    if duplicates:
        raise OperationRefused(
            "duplicate_uuid",
            f"Cannot {action} because the document contains duplicate live "
            f"UUIDs: {', '.join(duplicates)}. Resolve the duplicate records "
            f"before continuing; {action} will not choose one arbitrarily."
        )


#: The refusal codes :func:`resolve_item` raises.
RESOLVE_ITEM_CODES = frozenset(
    {"invalid_id", "unknown_object", "group_member", "journal_pin", "locked_layer"}
)

#: Every refusal code :func:`resolve_ids` raises (it runs :func:`resolve_item` per id).
RESOLVE_IDS_CODES = RESOLVE_ITEM_CODES | {
    "not_a_list", "empty_list", "repeated_id", "duplicate_uuid",
}


def resolve_ids(
    ctx: OpContext,
    ids: Any,
    *,
    tool: str,
    param: str = "item_ids",
    include_curves: bool = False,
    resolver: Callable[[OpContext, str], Any] | None = None,
) -> list[Any]:
    """The live items a list of ids names, in order, or ``OperationRefused`` (nothing changed).

    The ONE list rule every multi-object tool shares (#817, #818, #832):

    * ``not_a_list``: ``ids`` is not a list of strings;
    * ``empty_list``: the list is empty;
    * ``invalid_id``: an entry is not a UUID;
    * ``repeated_id``: one object is named twice. The ids are compared as UUIDs, so two
      spellings of one id (lower and upper case, braces, no dashes) are one object;
    * each id through ``resolver`` (default :func:`resolve_item`, with ``include_curves``):
      ``unknown_object``, ``group_member``, ``journal_pin``, ``locked_layer``;
    * ``duplicate_uuid``: the document holds two live objects with one of these UUIDs
      (:func:`require_unique_items`), so no tool picks one at random.
    """
    from open_garden_planner.core.operations import OperationRefused

    if not isinstance(ids, list) or not all(isinstance(text, str) for text in ids):
        raise OperationRefused(
            "not_a_list",
            f"{param} must be a list of object id strings (the ids list_objects returns).",
        )
    if not ids:
        raise OperationRefused(
            "empty_list",
            f"{param} is empty; pass the ids of the objects to act on (from list_objects).",
        )
    # Compare as UUIDs where the text parses (so two spellings of one id are one
    # object), as raw text otherwise; an unparseable id is refused after the repeat.
    keys: list[Any] = []
    for text in ids:
        try:
            keys.append(UUID(text))
        except (ValueError, TypeError):
            keys.append(text)
    repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
    if repeated:
        raise OperationRefused(
            "repeated_id",
            f"{param} names {', '.join(repeated)} more than once (ids are compared as "
            "UUIDs, so upper and lower case name the same object); list each object once.",
        )
    for text, key in zip(ids, keys, strict=True):
        if not isinstance(key, UUID):
            raise OperationRefused("invalid_id", f"Not a valid object id: {text!r}")
    if resolver is None:
        items = [resolve_item(ctx, text, include_curves=include_curves) for text in ids]
    else:
        items = [resolver(ctx, text) for text in ids]
    if len({id(item) for item in items}) != len(items):  # a resolver's own aliasing
        raise OperationRefused(
            "repeated_id", f"{param} names one object twice; list each object once."
        )
    try:
        require_unique_items(ctx, items, action=tool)
    except ValueError as exc:
        raise OperationRefused("duplicate_uuid", str(exc)) from exc
    return items


def require_unconstrained_items(ctx: OpContext, items: list[Any], *, tool: str) -> None:
    """Refuse (code ``constrained``) when any item, or any member of a group among them,
    takes part in a geometric constraint.

    The shared preflight of every agent write that moves or reshapes objects without the
    live solver, until #825 exposes it: the multi-object moves, a mirror that moves its
    sources, the position lock. The single-object sentence is :func:`require_unconstrained`;
    this runs it over the whole selection tree.
    """
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    for member in selection_tree(list(items)):
        member_id = item_uuid(member)
        if member_id is None or not item_constraints(ctx, member):
            continue
        try:
            require_unconstrained(ctx, member, str(member_id), tool)
        except ValueError as exc:
            raise OperationRefused("constrained", str(exc)) from exc


def require_unconstrained(ctx: OpContext, item: Any, item_id: str, tool_name: str) -> None:
    """Refuse a geometry edit on a constrained object — the final D2.6 rule.

    ``CanvasView`` runs a live, iterative solver that may move several
    connected items. US-D2.6 deliberately does not expose that multi-item
    mutation to one-shot agent calls: silently skipping it would violate the
    user's design intent. The agent can call ``get_geometry`` to see the
    exact constraints, then ask the user to remove or edit them in the app.

    This one helper is the perimeter for every geometry-changing tool:
    move/set-position, resize/rotate, species assignment when it resizes,
    and vertex writes.

    Raises ``OperationRefused`` with the code ``constrained`` (a ``ValueError``), so a
    GUI caller maps it to its own text like every other refusal.
    """
    from open_garden_planner.core.operations import OperationRefused

    constraints = sorted(
        item_constraints(ctx, item),
        key=lambda constraint: (
            constraint.constraint_type.name,
            str(constraint.constraint_id),
        ),
    )
    if not constraints:
        return
    first = constraints[0]
    extra = f" (+{len(constraints) - 1} more)" if len(constraints) > 1 else ""
    subject = str(item_id)
    # Name the tools that free it (dogfood I): an agent can do this itself.
    locked = any(c.constraint_type.name == "FIXED" for c in constraints)
    unlock = (
        f" Its position is locked: unlock_object_position(item_id={subject!r}) frees it."
        if locked else ""
    )
    raise OperationRefused(
        "constrained",
        f"{subject} participates in geometric constraint "
        f"{first.constraint_type.name}/{first.constraint_id}{extra}; "
        f"{tool_name} does not support constrained objects. list_constraints "
        "(or get_geometry) shows them; remove_constraints(constraint_ids=[...]) "
        f"removes them, one undo step.{unlock}"
    )


def resolve_layer(ctx: OpContext, layer_id: str) -> Any:
    """Look up a scene layer by UUID string for a write tool, or raise.

    The layer-side counterpart of ``_resolve_agent_item`` — one chokepoint
    so every layer tool refuses a bad/unknown id with the same wording and
    cannot drift on whether it checks at all.
    """
    from uuid import UUID

    from open_garden_planner.core.operations import OperationRefused

    try:
        uuid = UUID(layer_id)
    except (ValueError, TypeError) as exc:
        raise OperationRefused("invalid_layer_id", f"Not a valid layer id: {layer_id!r}") from exc
    layer = ctx.scene.get_layer_by_id(uuid)
    if layer is None:
        raise OperationRefused(
            "unknown_layer",
            f"No layer with id {layer_id}. Use list_layers to see the "
            "plan's layer ids."
        )
    return layer


def require_layer_name(name: str) -> str:
    """Validate a layer name for create/rename: non-empty after stripping.

    Duplicate names are NOT refused — the GUI's own rename path accepts
    them (``_on_layer_renamed``), and ids are the canonical address; this
    must not invent a stricter policy than the surface it mirrors.
    """
    from open_garden_planner.core.operations import OperationRefused

    clean = name.strip() if isinstance(name, str) else ""
    if not clean:
        raise OperationRefused("empty_name", "A layer name must contain at least one character.")
    return clean


def resolve_plant(
    ctx: OpContext, item_id: str, tool_name: str, *, allow_group_member: bool = False
) -> Any:
    """``_resolve_agent_item`` plus "and it must be a plant".

    Shared by ``set_species`` and ``set_parent_bed``: both are meaningless
    on a bed or a shed, and the D2.1 precedent is to say so by name rather
    than no-op.
    """
    item = resolve_item(ctx, item_id, allow_group_member=allow_group_member)
    return resolve_plant_item(
        ctx, item, item_id, tool_name, allow_group_member=allow_group_member
    )


def resolve_plant_item(
    ctx: OpContext,
    item: Any,
    item_id: str,
    tool_name: str,
    *,
    allow_group_member: bool = False,
) -> Any:
    """:func:`resolve_plant`'s checks for a plant object already in hand.

    A scene-walking compound operation validates the objects it found without a
    second lookup; the refusal is the same one ``resolve_plant`` raises.
    """
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    ensure_item_editable(ctx, item, item_id, allow_group_member=allow_group_member)
    if not isinstance(item, GardenItemMixin) or not is_plant_type(
        item.object_type
    ):
        from open_garden_planner.core.operations import OperationRefused

        # An ``OperationRefused`` is a ``ValueError``: set_species' error text is unchanged.
        raise OperationRefused(
            "not_a_plant",
            f"{item_id} is a {object_type_name(item)}, not a "
            f"plant, so {tool_name} does not apply to it. Plants are "
            "TREE, SHRUB and PERENNIAL objects.",
        )
    return item


def object_type_name(item: Any) -> str:
    """``item``'s ``ObjectType`` name, or a readable stand-in (#1131)."""
    object_type = getattr(item, "object_type", None)
    name = getattr(object_type, "name", None)
    if name:
        return str(name)
    cls_name = type(item).__name__
    return {
        "ArcItem": "arc",
        "BezierItem": "bezier",
        "ConstructionLineItem": "construction_line",
        "ConstructionCircleItem": "construction_circle",
    }.get(cls_name, cls_name)


def item_center(ctx: OpContext, item: Any) -> tuple[float, float]:  # noqa: ARG001  (callers pass it)
    """The object's centre in scene cm, using the SAME source the read tools do.

    ``get_object``/``list_objects`` report the serialised-geometry centre
    (``core.agent.queries.object_center``); reusing it here keeps a moved
    object's returned x/y identical to what a follow-up read reports —
    ``sceneBoundingRect().center()`` would diverge for a plant showing the
    runtime-only antagonist badge (asymmetric boundingRect, invariant #2).
    Falls back to the bounding-rect centre only if the item can't serialise.
    """
    from open_garden_planner.core.agent import queries
    from open_garden_planner.ui.canvas.items.group_item import GroupItem
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    parent = item.parentItem()
    if isinstance(parent, GroupItem):
        # A group member serialises in its group's frame (#825): its record's centre
        # is mapped through the group's scene transform (offset, turn, nesting).
        from PyQt6.QtCore import QPointF

        from open_garden_planner.core.project import ProjectManager

        record = ProjectManager._serialize_item_core(item)
        if record is not None:
            local_x, local_y = queries.object_center(record)
            mapped = parent.mapToScene(QPointF(local_x, local_y))
            return mapped.x(), mapped.y()
        c = item.sceneBoundingRect().center()
        return c.x(), c.y()
    if isinstance(item, JournalPinItem):
        # A pin's anchor is its tip, ``pos()``: its bounding rect is in screen pixels
        # (it ignores transformations), so a centre derived from it would be wrong.
        return item.pos().x(), item.pos().y()
    from open_garden_planner.core.project import ProjectManager

    # A static serializer: read from the class, so a context without a project manager
    # (the operation unit tests) reports the same centre.
    data = ProjectManager._serialize_item(item)
    if data is not None:
        return queries.object_center(data)
    c = item.sceneBoundingRect().center()
    return c.x(), c.y()


def linked_roof_ridge(item: Any) -> list[Any]:
    """Every linked ``ROOF_RIDGE`` under *item* — the same tree walk as
    ``CanvasView._delete_selected_items``. A group's HOUSE is a child, so
    inspecting only the resolved wrapper would orphan its ridge. The
    validated lookup refuses a copied/stale link, so the agent's
    delete_object never removes another house's ridge."""
    from open_garden_planner.ui.canvas.roof_ridge_link import (
        linked_ridges_under,
    )

    return linked_ridges_under(cast(Any, item))


def refresh_soil_mismatches(ctx: OpContext) -> None:
    """Recompute soil-mismatch borders after a species change.

    ``apply_species_record`` does this itself; the clear-species branch
    builds its command directly and so must do it explicitly, or the
    FR-SOIL warning border outlives the species that caused it.
    """
    for view in ctx.scene.views():
        refresh = getattr(view, "refresh_soil_mismatches", None)
        if callable(refresh):
            refresh()


def creation_target_layer(ctx: OpContext) -> Any:
    """The layer a new agent-created object must land on, or raise.

    The creation-side counterpart of ``_resolve_agent_item``'s checks: a
    write tool that *resolves* an existing item inherits that chokepoint,
    but a tool that creates one has nothing to resolve, so the scene-level
    guard lives here — as a seam, so the next creation-shaped tool
    (`create_shape`, `duplicate_object`, …) inherits it instead of
    copy-pasting the check.

    Returns ``None`` when the scene has no active layer at all, matching the
    GUI drop path (which also leaves ``layer_id`` unset in that case).

    The shape/size/position half of creation's validation is the Qt-free
    ``core.agent.creates`` module — keep the two in step.
    """
    active_layer = ctx.scene.active_layer
    if active_layer is None:
        return None
    if active_layer.locked:
        # The GUI enforces layer-lock by clearing the item interaction
        # flags, so nothing can be drawn onto a locked layer there either.
        from open_garden_planner.core.operations import OperationRefused

        raise OperationRefused(
            "locked_layer",
            f"The active layer {active_layer.name!r} is locked; unlock it "
            "with set_layer_property(layer_id, locked=False) (or make "
            "another layer active) before creating objects."
        )
    return active_layer


def clamp_items_to_canvas(ctx: OpContext, items: list[Any]) -> None:
    """Shift a group of newly created items so it lies inside the canvas.

    The agent counterpart of ``CanvasView._clamp_items_to_canvas`` (issue
    #380), using the same shared math so the two cannot drift. Background
    images are exempt, matching the GUI. A no-op when everything is already
    inside.
    """
    from open_garden_planner.core.canvas_bounds import clamp_shift_within_canvas
    from open_garden_planner.core.item_geometry import scene_frame_tuple
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    clampable = [i for i in items if not isinstance(i, BackgroundImageItem)]
    if not clampable:
        return
    canvas = ctx.scene.canvas_rect
    rects = [scene_frame_tuple(bounded) for bounded in clampable]
    dx, dy = clamp_shift_within_canvas(rects, canvas.width(), canvas.height())
    if dx != 0 or dy != 0:
        for bounded in clampable:
            bounded.moveBy(dx, dy)
