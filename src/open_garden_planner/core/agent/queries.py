"""Pure (Qt-free) read/query helpers over a ``ProjectManager.snapshot_dict`` result.

Given the read-only ``.ogp``-shaped snapshot the Agent API marshals off the Qt
main thread, these functions enumerate, locate, and measure objects. No PyQt6,
no mcp — unit-testable without a GUI. The bed/plant ``ObjectType`` name sets are
shared with :mod:`open_garden_planner.core.agent.mapping` (drift-guarded there).

Coordinates are the plan's native scene frame: centimetres, CAD Y-up (ADR-002):
origin at the south-west (bottom-left) corner, +x east/right and +y north/up (a
larger y is further north; see :mod:`open_garden_planner.core.agent.schema`). Geometry
is summarised by each object's axis-aligned bounding box; the serialiser stores
a different shape per object kind (rectangle ``x/y/width/height``; circle/arc
``center_x/center_y/radius``; ellipse ``semi_x/semi_y``; polyline/polygon
``points``; bezier ``anchors``; group/journal-pin a bare ``x/y`` anchor;
background image a ``position``), so :func:`object_bbox` normalises them all.
"""

from __future__ import annotations

import math
from typing import Any

from open_garden_planner.core.agent.mapping import _BED_TYPE_NAMES, _PLANT_TYPE_NAMES
from open_garden_planner.core.agent.schema import Measurement, ObjectDetail, ObjectRef
from open_garden_planner.core.angles import normalize_angle_deg
from open_garden_planner.core.object_bounds import object_bbox

# --- geometry normalisation -------------------------------------------------


def object_center(obj: dict[str, Any]) -> tuple[float, float]:
    """Return the object's API position ``(cx, cy)`` in scene cm.

    A callout's stored ``target_x/target_y`` is its pre-turn leader tip; a
    turned callout reports the scene-space tip so a move lands where the arrow
    is painted. Its region footprint spans the leader and text box.
    """
    if obj.get("type") == "callout":
        target_x = float(obj.get("target_x", 0.0))
        target_y = float(obj.get("target_y", 0.0))
        origin = obj.get("transform_origin")
        angle = float(obj.get("rotation_angle", 0.0) or 0.0)
        from open_garden_planner.core.angles import is_zero_angle

        if isinstance(origin, dict) and not is_zero_angle(angle):
            rad = math.radians(angle)
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            ox, oy = float(origin.get("x", 0.0)), float(origin.get("y", 0.0))
            return (
                target_x + ox - (ox * cos_a - oy * sin_a),
                target_y + oy - (ox * sin_a + oy * cos_a),
            )
        return (target_x, target_y)
    x, y, w, h = object_bbox(obj)
    return (x + w / 2.0, y + h / 2.0)


def _shoelace_area(points: list[dict[str, Any]]) -> float:
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = float(points[i]["x"]), float(points[i]["y"])
        x2, y2 = float(points[(i + 1) % n]["x"]), float(points[(i + 1) % n]["y"])
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def object_area_cm2(obj: dict[str, Any]) -> float:
    """Area in cm²: exact for circle/ellipse/polygon/rectangle, bbox otherwise."""
    obj_type = obj.get("type")
    if obj_type == "circle" and "radius" in obj:
        r = float(obj["radius"])
        return math.pi * r * r
    if obj_type == "ellipse" and "semi_x" in obj:
        return math.pi * float(obj["semi_x"]) * float(obj["semi_y"])
    if obj_type == "polygon" and obj.get("points"):
        return _shoelace_area(obj["points"])
    _, _, w, h = object_bbox(obj)
    return w * h


# --- classification / filtering ---------------------------------------------


def _type_matches(obj: dict[str, Any], type_filter: str) -> bool:
    """Match a ``type`` filter against object_type, a category, or geometry kind.

    Accepts an ``ObjectType`` name ('TREE', 'RAISED_BED'), a category ('bed',
    'plant', 'shape'), or a geometry kind ('circle', 'polygon'). Case-insensitive.
    """
    wanted = type_filter.strip().upper()
    obj_type = obj.get("object_type") or ""
    if wanted == obj_type.upper():
        return True
    if wanted == (obj.get("type") or "").upper():
        return True
    if wanted == "BED":
        return obj_type in _BED_TYPE_NAMES
    if wanted == "PLANT":
        return obj_type in _PLANT_TYPE_NAMES
    if wanted == "SHAPE":
        return obj_type not in _BED_TYPE_NAMES and obj_type not in _PLANT_TYPE_NAMES
    return False


def _layer_names_by_id(snapshot: dict[str, Any]) -> dict[str, str]:
    return {
        str(layer.get("id")): str(layer.get("name", ""))
        for layer in (snapshot.get("layers") or [])
    }


def _canvas_size(snapshot: dict[str, Any]) -> tuple[float, float]:
    """Return ``(width, height)`` of the plan canvas in cm, or ``(0.0, 0.0)``."""
    canvas = snapshot.get("canvas") or {}
    try:
        return float(canvas.get("width", 0.0)), float(canvas.get("height", 0.0))
    except (TypeError, ValueError):
        return 0.0, 0.0


def _stack_indices(objects: list[dict[str, Any]]) -> dict[str, int]:
    """Map each object's ``item_id`` to its 0-based position within its layer.

    ``objects`` must already be listed bottom→top — the order
    ``ProjectManager.snapshot_dict``/``_serialize_scene`` writes them in since
    issue #338 (``reversed(scene.items())``, which is top→bottom).

    An object is eligible only when it carries BOTH a ``layer_id`` and a
    ``stack_order`` key — the serialized-dict equivalent of
    :func:`core.stacking.supports_stacking` (which the Qt side keys on
    ``hasattr(item, "stack_order") and hasattr(item, "layer_id")``). A plain
    ``layer_id`` check alone would be too loose: it would also count any
    future ``layer_id`` carrier that the scene never actually ranks. A
    journal pin IS eligible here — the scene assigns it a rank like any
    other ``GardenItemMixin`` even though it's excluded from *arranging*
    (``ui/canvas/arrange.py`` drops it before ``core.stacking.arrange`` ever
    runs) — so it occupies a real slot in this ordering, just never as an
    ``arrange_object`` target. An ineligible object is simply omitted, so a
    lookup for one of those correctly returns ``None`` via ``.get()``.

    Computed once per snapshot with a single pass (one counter per layer) so
    building a whole page of :class:`~open_garden_planner.core.agent.schema.ObjectRef`
    stays linear rather than counting each object's neighbours individually.
    """
    indices: dict[str, int] = {}
    counters: dict[str, int] = {}
    for obj in objects:
        lid = obj.get("layer_id")
        if not lid or "stack_order" not in obj:
            continue
        lid = str(lid)
        idx = counters.get(lid, 0)
        indices[str(obj.get("item_id", ""))] = idx
        counters[lid] = idx + 1
    return indices


def _layer_matches(obj: dict[str, Any], layer_filter: str, names: dict[str, str]) -> bool:
    lid = str(obj.get("layer_id") or "")
    if not lid:
        return False
    if layer_filter == lid:
        return True
    return names.get(lid, "") == layer_filter  # match by layer name


def _has_parent(obj: dict[str, Any], parent_id: str) -> bool:
    """True only if ``obj`` actually has ``parent_id`` as its parent bed/container.

    Guards against an empty ``parent_id`` matching every unparented object (whose
    ``parent_bed_id`` is absent): an empty filter addresses nothing.
    """
    pbid = obj.get("parent_bed_id")
    return bool(pbid) and bool(parent_id) and str(pbid) == str(parent_id)


def _species_key(obj: dict[str, Any]) -> str | None:
    key = obj.get("plant_species")
    return key if isinstance(key, str) and key else None


def _species_name(obj: dict[str, Any]) -> str | None:
    """Common/scientific name from metadata, falling back to the gallery key.

    Mirrors ``application._companion_species_name``: search-assigned plants store
    a dict under ``metadata['plant_species']``; gallery plants only have the key.
    """
    meta = obj.get("metadata")
    species = meta.get("plant_species") if isinstance(meta, dict) else None
    if isinstance(species, dict):
        name = species.get("common_name") or species.get("scientific_name")
        if name:
            return str(name)
    return _species_key(obj)


# --- object -> schema -------------------------------------------------------


def _object_ref(
    obj: dict[str, Any],
    layer_names: dict[str, str],
    stack_indices: dict[str, int],
    canvas_size: tuple[float, float] = (0.0, 0.0),
) -> ObjectRef:
    from open_garden_planner.core.canvas_bounds import rect_intersects_canvas

    cx, cy = object_center(obj)
    x, y, w, h = object_bbox(obj)
    lid = str(obj.get("layer_id") or "")
    item_id = str(obj.get("item_id", ""))
    return ObjectRef(
        as_of_date=obj.get("as_of_date"),
        present=obj.get("present", True),
        item_id=item_id,
        type=str(obj.get("type", "")),
        object_type=obj.get("object_type"),
        name=obj.get("name"),
        layer_id=lid or None,
        layer_name=layer_names.get(lid) if lid else None,
        center_x_cm=cx,
        center_y_cm=cy,
        width_cm=w,
        height_cm=h,
        stack_index=stack_indices.get(item_id) if lid else None,
        outside_canvas=not rect_intersects_canvas(
            (x, y, x + w, y + h), canvas_size[0], canvas_size[1]
        ),
    )


def _object_detail(
    obj: dict[str, Any],
    layer_names: dict[str, str],
    stack_indices: dict[str, int],
    canvas_size: tuple[float, float] = (0.0, 0.0),
) -> ObjectDetail:
    ref = _object_ref(obj, layer_names, stack_indices, canvas_size)
    from open_garden_planner.models.plant_data import PermacultureLayer, PlantFunction

    plant = obj.get("object_type") in {"TREE", "SHRUB", "PERENNIAL"}
    species = (obj.get("metadata") or {}).get("plant_species") or {}
    if not isinstance(species, dict):
        species = {}
    layer = species.get("permaculture_layer", "unknown")
    if not isinstance(layer, str) or layer not in {v.value for v in PermacultureLayer}:
        layer = "unknown"
    functions = species.get("functions") or []
    if not isinstance(functions, list):
        functions = [functions]
    return ObjectDetail(
        **ref.model_dump(),
        rotation_deg=float(obj.get("rotation_angle", obj.get("rotation", 0.0)) or 0.0),
        area_cm2=object_area_cm2(obj),
        fill_color=obj.get("fill_color"),
        stroke_color=obj.get("stroke_color"),
        parent_bed_id=obj.get("parent_bed_id"),
        child_item_ids=list(obj.get("child_item_ids") or []),
        species_key=_species_key(obj),
        species_name=_species_name(obj),
        permaculture_layer=layer if plant else None,
        functions=[v.value for v in PlantFunction if v.value in functions] if plant else None,
        metadata=dict(obj.get("metadata") or {}),
    )


def _find(snapshot: dict[str, Any], item_id: str) -> dict[str, Any] | None:
    target = str(item_id)
    if not target:
        # Some shapes (callout, background image) serialise without an item_id and
        # would all match ""; an empty id addresses nothing.
        return None
    objects: list[dict[str, Any]] = snapshot.get("objects") or []
    for obj in objects:
        if str(obj.get("item_id")) == target:
            return obj
    return None


# --- public query functions (consumed by the MCP tools) ---------------------


def list_objects(
    snapshot: dict[str, Any],
    *,
    type: str | None = None,
    layer: str | None = None,
    parent: str | None = None,
    raw: bool = False,
) -> list[dict[str, Any]] | list[ObjectRef]:
    """Enumerate top-level objects, optionally filtered by type/layer/parent.

    Objects are listed bottom→top in stacking order (layer order, then
    position within the layer) — the same order :attr:`ObjectRef.stack_index`
    is computed from. The ground surfaces (``canvas_scene.on_ground``) come first,
    layer by layer (``canvas_scene.GROUND_Z_RANGE``): they are drawn under everything
    else.
    """
    layer_names = _layer_names_by_id(snapshot)
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    out: list[Any] = []
    for obj in snapshot.get("objects") or []:
        if type is not None and not _type_matches(obj, type):
            continue
        if layer is not None and not _layer_matches(obj, layer, layer_names):
            continue
        if parent is not None and not _has_parent(obj, parent):
            continue
        out.append(
            obj if raw else _object_ref(obj, layer_names, stack_indices, canvas_size)
        )
    return out


def find_objects(
    snapshot: dict[str, Any],
    *,
    name_contains: str | None = None,
    object_type: str | None = None,
    layer: str | None = None,
    species_contains: str | None = None,
) -> list[ObjectRef]:
    """The Find & Replace panel's search over the plan's top-level objects (#832).

    Every given criterion must hold (they combine with "and"); the matching rules are
    ``core.item_search``'s, the same ones the panel uses on live items. Objects that are
    not on the plan on the snapshot's plan date (not yet planted, or already removed) are
    left out, as the panel leaves them out. Listed in :func:`list_objects` order.

    Raises:
        ValueError: no criterion was given (an empty search would list the whole plan; use
            ``list_objects`` for that), or ``object_type`` / ``layer`` names no type / no
            layer of the plan (the sentence lists the valid ones).
    """
    from open_garden_planner.core import item_search

    name_needle = (name_contains or "").strip()
    species_needle = (species_contains or "").strip()
    wanted_type = (object_type or "").strip().upper()  # ObjectType names are upper case
    wanted_layer = (layer or "").strip()
    if not (name_needle or species_needle or wanted_type or wanted_layer):
        raise ValueError(
            "Give at least one of name_contains, object_type, layer or species_contains; "
            "to list every object use list_objects."
        )
    layer_names = _layer_names_by_id(snapshot)
    # An unknown type or layer is a mistake, not "nothing matched" (dogfood I): name the
    # valid values. The whole ObjectType roster is creatable | excluded (a guarded fact).
    if wanted_type:
        from open_garden_planner.core.agent.creates import (
            CREATABLE_TYPE_NAMES,
            EXCLUDED_TYPE_REASONS,
        )

        roster = sorted(CREATABLE_TYPE_NAMES | set(EXCLUDED_TYPE_REASONS))
        if wanted_type not in roster:
            raise ValueError(
                f"object_type {object_type!r} is not an object type. Use one of: "
                f"{', '.join(roster)}."
            )
    if wanted_layer and wanted_layer not in layer_names and wanted_layer not in set(
        layer_names.values()
    ):
        known = "; ".join(f"{name!r} ({lid})" for lid, name in layer_names.items())
        raise ValueError(
            f"layer {layer!r} is neither a layer id nor a layer name of this plan. Its "
            f"layers are: {known or 'none'} (list_layers)."
        )
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    out: list[ObjectRef] = []
    for obj in snapshot.get("objects") or []:
        if not obj.get("present", True):
            continue
        if not item_search.name_matches(obj.get("name"), name_needle):
            continue
        if not item_search.type_matches(obj.get("object_type"), wanted_type):
            continue
        if wanted_layer and not _layer_matches(obj, wanted_layer, layer_names):
            continue
        if not item_search.species_matches(obj.get("metadata"), species_needle):
            continue
        out.append(_object_ref(obj, layer_names, stack_indices, canvas_size))
    return out


def get_object(
    snapshot: dict[str, Any], item_id: str, *, raw: bool = False
) -> dict[str, Any] | ObjectDetail | None:
    """Return full detail for a single object, or ``None`` if the id is unknown.

    A member of a group is found too (#825: the agent may edit a member as the GUI's
    drill-down does, so it must be able to read one). Its record is in its group's
    frame; the detail reports its centre and turn in the scene frame, mapped through
    every group around it (:func:`_group_to_parent`). ``raw`` returns the record itself.
    """
    obj = _find(snapshot, item_id)
    chain: list[dict[str, Any]] = []
    if obj is None:
        found = _find_member(snapshot.get("objects") or [], str(item_id), [])
        if found is None:
            return None
        obj, chain = found
    if raw:
        return obj
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    detail = _object_detail(
        obj,
        _layer_names_by_id(snapshot),
        stack_indices,
        _canvas_size(snapshot),
    )
    if not chain:
        return detail
    cx, cy = detail.center_x_cm, detail.center_y_cm
    turn = detail.rotation_deg
    for group in reversed(chain):  # the innermost group first
        cx, cy = _group_to_parent(group, cx, cy)
        turn += float(group.get("rotation", 0.0) or 0.0)
    # outside_canvas is decided on the scene-frame box: the record's own box is in its
    # group's frame (#825 review). width/height are the object's own extents, as for
    # a top-level object, so they need no mapping.
    from open_garden_planner.core.canvas_bounds import rect_intersects_canvas

    width, height = detail.width_cm, detail.height_cm
    canvas_w, canvas_h = _canvas_size(snapshot)
    outside = not rect_intersects_canvas(
        (cx - width / 2.0, cy - height / 2.0, cx + width / 2.0, cy + height / 2.0),
        canvas_w, canvas_h,
    )
    return detail.model_copy(update={
        "center_x_cm": cx, "center_y_cm": cy, "rotation_deg": normalize_angle_deg(turn),
        "stack_index": None, "outside_canvas": outside,
    })


def _find_member(
    objects: list[dict[str, Any]], target: str, chain: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """The group member with id ``target`` and the groups around it, outermost first."""
    if not target:
        return None
    for obj in objects:
        if obj.get("type") != "group":
            continue
        children = obj.get("children") or []
        for child in children:
            if str(child.get("item_id")) == target:
                return child, [*chain, obj]
        found = _find_member(children, target, [*chain, obj])
        if found is not None:
            return found
    return None


def _group_to_parent(group: dict[str, Any], x: float, y: float) -> tuple[float, float]:
    """Map a point of ``group``'s own frame into its parent's frame, as Qt's
    ``mapToParent`` does (measured): the turn about the saved pivot, then the saved base
    transform (a nested group's compensating translation), then the offset."""
    angle = float(group.get("rotation", 0.0) or 0.0)
    if angle:
        origin = group.get("transform_origin") or {}
        ox, oy = float(origin.get("x", 0.0)), float(origin.get("y", 0.0))
        rad = math.radians(angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        x, y = (
            ox + cos_a * (x - ox) - sin_a * (y - oy),
            oy + sin_a * (x - ox) + cos_a * (y - oy),
        )
    base = group.get("transform")
    if isinstance(base, dict):
        x, y = (
            float(base.get("m11", 1.0)) * x + float(base.get("m21", 0.0)) * y
            + float(base.get("dx", 0.0)),
            float(base.get("m12", 0.0)) * x + float(base.get("m22", 1.0)) * y
            + float(base.get("dy", 0.0)),
        )
    return x + float(group.get("x", 0.0)), y + float(group.get("y", 0.0))


def objects_in_region(
    snapshot: dict[str, Any],
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    raw: bool = False,
) -> list[dict[str, Any]] | list[ObjectRef]:
    """Objects whose bounding box intersects the rectangle ``(x, y, width, height)``.

    Listed bottom→top in stacking order (layer order, then position within
    the layer) — same as :func:`list_objects`.
    """
    rx0, ry0, rx1, ry1 = x, y, x + width, y + height
    layer_names = _layer_names_by_id(snapshot)
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    out: list[Any] = []
    for obj in snapshot.get("objects") or []:
        bx, by, bw, bh = object_bbox(obj)
        if bx <= rx1 and bx + bw >= rx0 and by <= ry1 and by + bh >= ry0:
            out.append(
                obj if raw else _object_ref(obj, layer_names, stack_indices, canvas_size)
            )
    return out


def objects_in(
    snapshot: dict[str, Any], parent_id: str, *, raw: bool = False
) -> list[dict[str, Any]] | list[ObjectRef]:
    """Objects whose ``parent_bed_id`` is ``parent_id`` (contents of a bed/container)."""
    target = str(parent_id)
    layer_names = _layer_names_by_id(snapshot)
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    out: list[Any] = [
        obj if raw else _object_ref(obj, layer_names, stack_indices, canvas_size)
        for obj in snapshot.get("objects") or []
        if _has_parent(obj, target)
    ]
    return out


def plants_in_bed(
    snapshot: dict[str, Any], bed_id: str, *, raw: bool = False
) -> list[dict[str, Any]] | list[ObjectRef]:
    """Plant objects contained in the given bed/container."""
    target = str(bed_id)
    layer_names = _layer_names_by_id(snapshot)
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    out: list[Any] = [
        obj if raw else _object_ref(obj, layer_names, stack_indices, canvas_size)
        for obj in snapshot.get("objects") or []
        if _has_parent(obj, target)
        and obj.get("object_type") in _PLANT_TYPE_NAMES
    ]
    return out


def nearest_objects(
    snapshot: dict[str, Any],
    x: float,
    y: float,
    *,
    k: int = 5,
    type: str | None = None,
    raw: bool = False,
) -> list[dict[str, Any]] | list[ObjectRef]:
    """The ``k`` objects whose centres are closest to point ``(x, y)``."""
    layer_names = _layer_names_by_id(snapshot)
    stack_indices = _stack_indices(snapshot.get("objects") or [])
    canvas_size = _canvas_size(snapshot)
    scored: list[tuple[float, dict[str, Any]]] = []
    for obj in snapshot.get("objects") or []:
        if type is not None and not _type_matches(obj, type):
            continue
        cx, cy = object_center(obj)
        scored.append((math.hypot(cx - x, cy - y), obj))
    scored.sort(key=lambda pair: pair[0])
    chosen = scored[:k] if k > 0 else []  # k<=0 returns none (k is a hard cap)
    out: list[Any] = [
        obj if raw else _object_ref(obj, layer_names, stack_indices, canvas_size)
        for _, obj in chosen
    ]
    return out


def measure_distance(
    snapshot: dict[str, Any], id_a: str, id_b: str
) -> Measurement | None:
    """Centre-to-centre distance between two objects, or ``None`` if either is unknown."""
    obj_a = _find(snapshot, id_a)
    obj_b = _find(snapshot, id_b)
    if obj_a is None or obj_b is None:
        return None
    ax, ay = object_center(obj_a)
    bx, by = object_center(obj_b)
    dx, dy = bx - ax, by - ay
    return Measurement(distance_cm=math.hypot(dx, dy), dx_cm=dx, dy_cm=dy)
