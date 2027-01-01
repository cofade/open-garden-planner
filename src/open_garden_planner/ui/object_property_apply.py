"""The one applicator of the object property table (#816, epic #810).

``core/object_properties.py`` says WHICH properties an object has and what values
they take. This module is the Qt half: it reads a property from a canvas item,
turns a value into the item's own form (a ``QColor``, a ``FillPattern``, ...) and
builds the command that writes it. It is the only place that constructs a
``ChangePropertyCommand`` for a table property, so every writer of a property, the
Properties panel, the canvas's in-place edits and (from #816 part 2) the agent's
``set_object_properties``, writes it the same way with the same undo entry.

Two layers:

- :func:`property_command` builds the command for ONE key of ONE item and returns
  ``None`` when the value is already set. The GUI's live edits (the Name field, a
  text note typed in place) have already written the item while the user typed, so
  they pass the value they started from as ``old`` and register the command with
  ``CommandManager.register_applied``. Every other caller executes it. Never both.
- :func:`apply_object_properties` validates a whole ``{key: value}`` request for
  every item first and only then builds ONE command (a ``CompoundCommand`` for
  more than one change). It changes nothing itself; a refusal leaves the plan and
  the undo stack untouched.

A value may be given in the agent's form (``"#RRGGBB"``, an enum name) or in the
item's own form (a ``QColor``, an enum member); both are validated against the
table.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core import container_model as cm
from open_garden_planner.core import object_height as oh
from open_garden_planner.core import raised_bed_frame as rbf
from open_garden_planner.core import roof_style as rs
from open_garden_planner.core.building_lights import WINDOWS_LIT_KEY, windows_lit
from open_garden_planner.core.commands import (
    ChangeObjectTypeCommand,
    ChangePropertyCommand,
    Command,
    CompoundCommand,
)
from open_garden_planner.core.fill_patterns import FillPattern, FillTransform, create_pattern_brush
from open_garden_planner.core.growth_model import (
    normalize_plant_instance_growth,
    planting_date_from_metadata,
)
from open_garden_planner.core.item_look import (
    apply_line_look,
    capture_line_look,
    line_look_for_preset,
    line_look_for_type,
)
from open_garden_planner.core.object_properties import (
    BY_KEY,
    TEXTURED_PATH_STYLES,
    ItemFacts,
    Kind,
    PropertyRefused,
    PropertySpec,
    indefinite_article,
    properties_for,
    spec_for,
    validate_request,
)
from open_garden_planner.core.object_types import (
    ObjectType,
    PathFenceStyle,
    StrokeStyle,
    get_style,
    get_valid_types_for_shape,
    is_bed_type,
    is_container_type,
    is_plant_type,
)
from open_garden_planner.core.plan_timeline import instance_date
from open_garden_planner.core.reference_points import is_reference_point
from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE
from open_garden_planner.models.plant_data import PermacultureLayer, PlantFunction
from open_garden_planner.ui.canvas.footprints import item_has_footprint
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    CalloutItem,
    CircleItem,
    EllipseItem,
    GroupItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.canvas.items.construction_item import (
    ConstructionCircleItem,
    ConstructionLineItem,
)
from open_garden_planner.ui.canvas.items.garden_item import (
    DEFAULT_GRID_ENABLED,
    DEFAULT_GRID_SPACING_CM,
)
from open_garden_planner.ui.canvas.roof_ridge_link import (
    RidgePropertyMaintainer,
    linked_ridge,
    refresh_ridge_visibility,
)
from open_garden_planner.ui.plant_traits import apply_trait

__all__ = [
    "PropertyRefused",
    "apply_object_properties",
    "color_from_text",
    "color_to_text",
    "item_facts",
    "instance_state",
    "lifetime_date_command",
    "plant_instance",
    "reference_point_command",
    "trait_command",
    "object_type_command",
    "valid_object_types",
    "list_properties",
    "property_command",
    "transform_values",
    "read_property",
    "register_live_edit",
]

_UNSET: Any = object()


# ── Facts ─────────────────────────────────────────────────────────────────


def _kind(item: Any) -> Kind:
    if is_reference_point(getattr(item, "metadata", None)):
        return "reference_point"
    kinds: tuple[tuple[type, Kind], ...] = (
        (GroupItem, "group"), (TextItem, "text"), (CalloutItem, "callout"),
        (RectangleItem, "rectangle"), (EllipseItem, "ellipse"), (CircleItem, "circle"),
        (PolygonItem, "polygon"), (PolylineItem, "polyline"),
        (ArcItem, "arc"), (BezierItem, "bezier"),
        (ConstructionLineItem, "construction_line"),
        (ConstructionCircleItem, "construction_circle"),
    )
    for cls, kind in kinds:
        if isinstance(item, cls):
            return kind
    return "other"


def item_facts(item: Any) -> ItemFacts:
    """The facts the table's rules read, taken from a canvas item."""
    object_type = getattr(item, "object_type", None)
    metadata = getattr(item, "metadata", None)
    has_metadata = isinstance(metadata, dict)
    kind = _kind(item)
    pfs = getattr(item, "path_fence_style", None) if kind == "polyline" else None
    return ItemFacts(
        kind=kind,
        object_type=getattr(object_type, "name", None),
        has_name=hasattr(item, "name"),
        has_label_visible=hasattr(item, "label_visible"),
        has_metadata=has_metadata,
        has_fill_transform=hasattr(item, "fill_transform"),
        paints_sprite=bool(getattr(item, "paints_sprite", False)),
        path_fence_style=getattr(pfs, "name", None),
        is_bed=is_bed_type(object_type),
        is_container=is_container_type(object_type),
        is_plant=is_plant_type(object_type),
        shows_height_field=(
            object_type is not None and has_metadata
            and oh.shows_height_field(object_type, metadata, has_footprint=item_has_footprint(item))
        ),
    )


# ── Colours ───────────────────────────────────────────────────────────────


def color_to_text(color: QColor) -> str:
    """``"#RRGGBB"``, or ``"#RRGGBBAA"`` when the colour is not opaque."""
    text = f"#{color.red():02X}{color.green():02X}{color.blue():02X}"
    return text if color.alpha() == 255 else f"{text}{color.alpha():02X}"


def color_from_text(text: str) -> QColor:
    """Parse ``"#RRGGBB"`` / ``"#RRGGBBAA"`` (``QColor`` itself reads 8 digits as ARGB)."""
    digits = text[1:]
    alpha = int(digits[6:8], 16) if len(digits) == 8 else 255
    return QColor(int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16), alpha)


# ── Apply functions (each one is the command's execute AND undo) ──────────


def _apply_name(itm: Any, val: Any) -> None:
    itm.name = val
    if hasattr(itm, "_update_label"):
        itm._update_label()


def _setter(attribute: str) -> Callable[[Any, Any], None]:
    def apply(itm: Any, val: Any) -> None:
        setattr(itm, attribute, val)

    return apply


#: The metadata key that records a fill colour the user chose explicitly. Without it
#: a plant's fill equal to its type's default looks untouched, and the 3D recipe's
#: canopy tint wins over the user's choice (FR-RECIPE-07, #1215).
FILL_COLOR_EXPLICIT_KEY = "fill_color_explicit"


@dataclass(frozen=True)
class _FillColorState:
    """A fill colour together with whether choosing it was explicit."""

    color: QColor
    explicit: bool


def _fill_color_state(item: Any) -> _FillColorState:
    metadata = getattr(item, "metadata", None)
    return _FillColorState(
        _fill_color(item),
        bool(metadata.get(FILL_COLOR_EXPLICIT_KEY)) if isinstance(metadata, dict) else False,
    )


def _set_fill_color_explicit(item: Any, explicit: bool) -> None:
    metadata = getattr(item, "metadata", None)
    if not isinstance(metadata, dict):
        return
    if explicit:
        metadata[FILL_COLOR_EXPLICIT_KEY] = True
    else:
        metadata.pop(FILL_COLOR_EXPLICIT_KEY, None)


def _apply_fill_color(itm: Any, val: Any) -> None:
    if isinstance(val, _FillColorState):
        color, explicit = val.color, val.explicit
    else:
        color, explicit = val, None
    if hasattr(itm, "fill_color"):
        itm.fill_color = color
    pattern = itm.fill_pattern if hasattr(itm, "fill_pattern") else FillPattern.SOLID
    itm.setBrush(create_pattern_brush(pattern, color, getattr(itm, "fill_transform", None)))
    if explicit is not None:
        _set_fill_color_explicit(itm, explicit)


def _apply_fill_pattern(itm: Any, val: Any) -> None:
    if hasattr(itm, "fill_pattern"):
        itm.fill_pattern = val
    color = itm.fill_color if hasattr(itm, "fill_color") and itm.fill_color else itm.brush().color()
    itm.setBrush(create_pattern_brush(val, color, getattr(itm, "fill_transform", None)))


def _apply_fill_transform(itm: Any, val: Any) -> None:
    itm.fill_transform = val
    pattern = getattr(itm, "fill_pattern", FillPattern.SOLID) or FillPattern.SOLID
    color = itm.fill_color if getattr(itm, "fill_color", None) else itm.brush().color()
    itm.setBrush(create_pattern_brush(pattern, color, val))


@dataclass(frozen=True)
class _StrokeState:
    """A stroke key's undo value: the attribute AND the pen, each as it was.

    A sprite-painted item keeps its type's stroke colour and width in the attribute
    but paints, and saves, an empty pen (``core/project.py`` writes ``pen()``). The
    two differ, so the undo restores both instead of writing the attribute into the
    pen (#816 review round 2).
    """

    attribute: str
    value: Any
    pen: QPen


def _stroke_state(attribute: str) -> Callable[[Any], _StrokeState]:
    return lambda it: _StrokeState(attribute, getattr(it, attribute, None), QPen(it.pen()))


def _restore_stroke(itm: Any, state: _StrokeState) -> None:
    if hasattr(itm, state.attribute):
        setattr(itm, state.attribute, state.value)
    itm.setPen(QPen(state.pen))


def _apply_stroke_color(itm: Any, val: Any) -> None:
    if isinstance(val, _StrokeState):
        _restore_stroke(itm, val)
        return
    if hasattr(itm, "stroke_color"):
        itm.stroke_color = val
    pen = itm.pen()
    pen.setColor(val)
    itm.setPen(pen)


def _apply_stroke_width(itm: Any, val: Any) -> None:
    if isinstance(val, _StrokeState):
        _restore_stroke(itm, val)
        return
    if hasattr(itm, "stroke_width"):
        itm.stroke_width = val
    pen = itm.pen()
    pen.setWidthF(val)
    itm.setPen(pen)


def _apply_stroke_style(itm: Any, val: Any) -> None:
    if hasattr(itm, "stroke_style"):
        itm.stroke_style = val
    pen = itm.pen()
    pen.setStyle(val.to_qt_pen_style())
    itm.setPen(pen)


def _metadata_writer(key: str) -> Callable[[Any, Any], None]:
    """Write ``metadata[key]``; ``None`` makes the key ABSENT again.

    That is what an undo of a value that was never set has to restore: the
    models' defaults answer for an absent key, not for a key holding ``None``. A
    write into ``metadata`` repaints nothing by itself, so the item is repainted.
    """

    def apply(itm: Any, value: Any) -> None:
        if value is None:
            itm.metadata.pop(key, None)
        else:
            itm.metadata[key] = value
        itm.update()

    return apply


def _apply_roof_style(itm: Any, value: Any) -> None:
    _metadata_writer(rs.STYLE_KEY)(itm, value)
    if isinstance(itm, RectangleItem) and itm.object_type == ObjectType.TOOL_SHED:
        itm._setup_styling()
    itm.update()
    refresh_ridge_visibility(linked_ridge(itm))


def _apply_windows_lit(itm: Any, value: Any) -> None:
    """Only ``True`` is stored; off removes the key (#806)."""
    if value is True:
        itm.metadata[WINDOWS_LIT_KEY] = True
    else:
        itm.metadata.pop(WINDOWS_LIT_KEY, None)
    itm.update()


def _grid_writer(attribute: str, key: str, default: Any) -> Callable[[Any, Any], None]:
    """Write a grid attribute; ``None`` (the undo of a never-set value) restores the
    default AND removes the metadata key the setter writes (#816: a save after the
    undo is the save before the write)."""

    def apply(itm: Any, value: Any) -> None:
        if value is None:
            setattr(itm, attribute, default)
            itm.metadata.pop(key, None)
        else:
            setattr(itm, attribute, value)

    return apply


def _grid_undo(key: str, attribute: str) -> Callable[[Any], Any]:
    return lambda it: getattr(it, attribute) if key in it.metadata else None


def _cm_value(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


# ── Per-key access ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Access:
    """How one key is read and written on an item.

    ``stored``: the value the command restores on undo (the item's own form; for
    a metadata key the RAW stored value, ``None`` when absent). ``native``: an
    already-validated value turned into the item's own form. ``shown``: the value
    reported to an agent (agent form; the effective value where the panel shows
    one). ``apply``: the command's apply function.
    """

    stored: Callable[[Any], Any]
    apply: Callable[[Any, Any], None]
    native: Callable[[Any, Any], Any] = lambda _item, value: value
    shown: Callable[[Any], Any] | None = None
    #: The value the undo restores when it differs from ``stored`` (``None`` for a
    #: metadata key the item does not hold yet, so the undo removes it again).
    undo_value: Callable[[Any], Any] | None = None


def _enum_native(enum: Any) -> Callable[[Any, Any], Any]:
    return lambda _item, value: enum[value] if isinstance(value, str) else value


def _color_native(_item: Any, value: Any) -> Any:
    return color_from_text(value) if isinstance(value, str) else QColor(value)


def _fill_color_native(item: Any, value: Any) -> Any:
    """A chosen fill as ``_FillColorState`` — unless it is the colour already shown.

    An unchanged colour is the cancelled colour dialog's path (the panel handlers are
    called regardless): it pushes no undo step, exactly as before #1215. A *changed*
    colour is explicit, including the type's default chosen over another colour.
    """
    color = _color_native(item, value)
    if color.rgba() == _fill_color(item).rgba():
        return color
    if is_plant_type(getattr(item, "object_type", None)):
        return _FillColorState(color, True)
    return color


def _fill_color(item: Any) -> QColor:
    return QColor(item.fill_color) if getattr(item, "fill_color", None) else item.brush().color()


def _stroke_color(item: Any) -> QColor:
    return QColor(item.stroke_color) if getattr(item, "stroke_color", None) else item.pen().color()


def _float_or_none(_item: Any, value: Any) -> Any:
    return None if value is None else float(value)


_TRANSFORM_FIELDS = {
    "fill_pattern_angle_deg": "angle_deg",
    "fill_pattern_scale": "scale",
    "fill_pattern_offset_x_cm": "offset_x_cm",
    "fill_pattern_offset_y_cm": "offset_y_cm",
}


def _transform_access(field: str) -> _Access:
    def shown(item: Any) -> Any:
        return getattr(getattr(item, "fill_transform", FillTransform()), field)

    return _Access(
        stored=lambda it: getattr(it, "fill_transform", FillTransform()),
        apply=_apply_fill_transform,
        shown=shown,
    )


_ACCESS: dict[str, _Access] = {
    "name": _Access(stored=lambda it: it.name, apply=_apply_name),
    "label_visible": _Access(stored=lambda it: it.label_visible, apply=_setter("label_visible")),
    "area_label_visible": _Access(
        stored=lambda it: it.area_label_visible, apply=_setter("area_label_visible")
    ),
    "fill_color": _Access(
        stored=_fill_color, apply=_apply_fill_color,
        # A changed colour is an explicit choice, including the type's own default:
        # the marker is what makes it win over the recipe tint. An unchanged colour
        # is the cancelled dialog and pushes nothing.
        native=_fill_color_native,
        shown=lambda it: color_to_text(_fill_color(it)),
        undo_value=_fill_color_state,
    ),
    "fill_pattern": _Access(
        stored=lambda it: it.fill_pattern if hasattr(it, "fill_pattern") else FillPattern.SOLID,
        apply=_apply_fill_pattern, native=_enum_native(FillPattern),
        shown=lambda it: getattr(getattr(it, "fill_pattern", None), "name", "SOLID"),
    ),
    **{key: _transform_access(field) for key, field in _TRANSFORM_FIELDS.items()},
    "stroke_color": _Access(
        stored=_stroke_color, apply=_apply_stroke_color, native=_color_native,
        shown=lambda it: color_to_text(_stroke_color(it)),
        undo_value=_stroke_state("stroke_color"),
    ),
    "stroke_width": _Access(
        stored=lambda it: it.stroke_width if hasattr(it, "stroke_width") else it.pen().widthF(),
        apply=_apply_stroke_width, native=lambda _it, v: float(v),
        shown=lambda it: (it.stroke_width if getattr(it, "stroke_width", None)
                          else it.pen().widthF()),
        undo_value=_stroke_state("stroke_width"),
    ),
    "stroke_style": _Access(
        stored=lambda it: it.stroke_style if hasattr(it, "stroke_style") else StrokeStyle.SOLID,
        apply=_apply_stroke_style, native=_enum_native(StrokeStyle),
        shown=lambda it: getattr(getattr(it, "stroke_style", None), "name", "SOLID"),
    ),
    # its command carries the whole line look (preset, colour, width, style), not the
    # enum: see ``_path_fence_style_command``
    "path_fence_style": _Access(
        stored=lambda it: it.path_fence_style, apply=apply_line_look,
        native=_enum_native(PathFenceStyle),
        shown=lambda it: it.path_fence_style.name,
    ),
    "grid_enabled": _Access(
        stored=lambda it: it.grid_enabled,
        apply=_grid_writer("grid_enabled", "grid_enabled", DEFAULT_GRID_ENABLED),
        undo_value=_grid_undo("grid_enabled", "grid_enabled"),
    ),
    "grid_spacing_cm": _Access(
        stored=lambda it: it.grid_spacing,
        apply=_grid_writer("grid_spacing", "grid_spacing", DEFAULT_GRID_SPACING_CM),
        native=lambda _it, v: float(v),
        undo_value=_grid_undo("grid_spacing", "grid_spacing"),
    ),
    "soil_depth_cm": _Access(
        stored=lambda it: it.metadata.get("soil_depth_cm"),
        apply=_metadata_writer("soil_depth_cm"),
        native=lambda _it, v: _cm_value(v),
        shown=lambda it: it.metadata.get("soil_depth_cm", 30),
    ),
    "raised_bed_frame_material": _Access(
        stored=lambda it: it.metadata.get(rbf.FRAME_MATERIAL_KEY),
        apply=_metadata_writer(rbf.FRAME_MATERIAL_KEY),
        shown=lambda it: rbf.frame_material(it.metadata),
    ),
    "container_material": _Access(
        stored=lambda it: it.metadata.get("container_material"),
        apply=_metadata_writer("container_material"),
        shown=lambda it: cm.container_material(it.metadata),
    ),
    "container_drainage": _Access(
        stored=lambda it: it.metadata.get("container_drainage"),
        apply=_metadata_writer("container_drainage"),
        native=lambda _it, v: bool(v),
        shown=lambda it: cm.container_has_drainage(it.metadata),
    ),
    "container_height_cm": _Access(
        stored=lambda it: it.metadata.get("container_height_cm"),
        apply=_metadata_writer("container_height_cm"),
        native=lambda _it, v: float(v),
        shown=lambda it: float(cm.container_height_cm(it.metadata)),
    ),
    "container_soil_volume_l": _Access(
        stored=lambda it: it.metadata.get("container_soil_volume_l"),
        apply=_metadata_writer("container_soil_volume_l"),
        native=_float_or_none,
    ),
    "object_height_cm": _Access(
        stored=lambda it: oh.explicit_height_cm(it.metadata),
        apply=_metadata_writer(oh.METADATA_KEY),
        native=_float_or_none,
    ),
    "roof_style": _Access(stored=lambda it: rs.roof_style(it.metadata), apply=_apply_roof_style),
    "roof_pitch_deg": _Access(
        stored=lambda it: rs.roof_pitch_deg(it.metadata),
        apply=_metadata_writer(rs.PITCH_KEY), native=_float_or_none,
    ),
    "roof_overhang_cm": _Access(
        stored=lambda it: rs.roof_overhang_cm(it.metadata),
        apply=_metadata_writer(rs.OVERHANG_KEY), native=_float_or_none,
    ),
    "windows_lit": _Access(stored=lambda it: windows_lit(it.metadata), apply=_apply_windows_lit),
    "spacing_radius_cm": _Access(
        stored=lambda it: it.spacing_radius_cm, apply=_setter("spacing_radius_cm"),
        native=_float_or_none,
    ),
    "frost_protection_needed": _Access(
        stored=lambda it: getattr(it, "frost_protection_needed", None),
        apply=_setter("frost_protection_needed"),
    ),
    "text_content": _Access(stored=lambda it: it.content, apply=_setter("content")),
    "font_family": _Access(stored=lambda it: it.font_family, apply=_setter("font_family")),
    # the agent's value is the font's height on the plan (cm, what the panel shows,
    # #836); the item stores ``font_size`` (points / 28.35)
    "font_size_cm": _Access(
        stored=lambda it: it.font_size, apply=_setter("font_size"),
        native=lambda it, v: it.font_size_for_em_height(float(v)),
        shown=lambda it: it.em_height_cm,
    ),
    "bold": _Access(stored=lambda it: it.bold, apply=_setter("bold")),
    "italic": _Access(stored=lambda it: it.italic, apply=_setter("italic")),
    "text_color": _Access(
        stored=lambda it: QColor(it.text_color), apply=_setter("text_color"),
        native=_color_native, shown=lambda it: color_to_text(it.text_color),
    ),
}


# ── Reading ───────────────────────────────────────────────────────────────


def _applicable(item: Any, key: str) -> tuple[PropertySpec, ItemFacts]:
    spec = spec_for(key)
    facts = item_facts(item)
    if not spec.applies(facts):
        subject = str(facts.object_type or facts.kind)
        article = indefinite_article(subject).capitalize()
        raise PropertyRefused(
            "not_applicable",
            f"{article} {subject} object has no property {key!r}; "
            "list_object_properties names the ones it has.",
        )
    return spec, facts


def read_property(item: Any, key: str) -> Any:
    """The current value of ``key`` on ``item``, in the agent's form."""
    _applicable(item, key)
    access = _ACCESS[key]
    if access.shown is not None:
        return access.shown(item)
    value = access.stored(item)
    if isinstance(value, QColor):
        return color_to_text(value)
    return value


def list_properties(item: Any) -> list[dict[str, Any]]:
    """Every property ``item`` has: key, current value, type, limits or choices."""
    facts = item_facts(item)
    rows = []
    for spec in properties_for(facts):
        row = spec.describe(facts)
        row["value"] = read_property(item, spec.key)
        rows.append(row)
    return rows


# ── Building ──────────────────────────────────────────────────────────────


def _agent_form(value: Any) -> Any:
    """A value given in the item's own form, written in the agent's (to validate)."""
    if isinstance(value, QColor):
        return color_to_text(value) if value.isValid() else value
    if isinstance(value, (FillPattern, StrokeStyle, PathFenceStyle)):
        return value.name
    return value


def _command(item: Any, spec: PropertySpec, old: Any, new: Any,
             apply: Callable[[Any, Any], None]) -> ChangePropertyCommand:
    """THE construction site of a table property's command.

    The undo label is the spec's (a literal in the table that the translation
    scanner reads), so the entry reads "Change <label>" as it always has. Only a
    ``roof_style`` edit owns the building's linked ridge (#1327): its command gets
    the UI-layer maintainer's hooks, keeping ``core/commands.py`` free of UI imports.
    """
    ridge = RidgePropertyMaintainer(item) if spec.key == "roof_style" else None
    return ChangePropertyCommand(
        item, spec.undo_label, old, new, apply,
        on_execute=ridge.after_execute if ridge is not None else None,
        on_undo=ridge.after_undo if ridge is not None else None,
    )


def property_command(item: Any, key: str, value: Any, *, old: Any = _UNSET) -> Command | None:
    """The command that sets ``key`` of ``item`` to ``value``; ``None`` if it is set.

    Args:
        item: The canvas item.
        key: A tool key of the table.
        value: The new value, in the agent's or the item's own form.
        old: The value the undo restores. Only for a live edit that has already
            written the item (the panel's Name and Content fields, an in-place
            text edit): the value it started from. Such a caller registers the
            command with ``register_applied``; every other caller executes it.

    Raises:
        PropertyRefused: the key is unknown or not one of the item's, or the
            value is invalid.
    """
    spec, facts = _applicable(item, key)
    if spec.group is not None:
        return _group_command(item, spec.group, {key: value}, facts)
    normalised = spec.validate(facts, _agent_form(value))
    access = _ACCESS[key]
    new = access.native(item, normalised) if normalised is not None else None
    if key == "path_fence_style":
        return _path_fence_style_command(item, spec, new)
    before = access.stored(item) if old is _UNSET else old
    if new == before:
        return None
    if old is _UNSET and access.undo_value is not None:
        before = access.undo_value(item)
        if new == before:
            return None
    return _command(item, spec, before, new, access.apply)


def _path_fence_style_command(item: Any, spec: PropertySpec, preset: Any) -> Command | None:
    """A path/fence preset: one command over the whole line look (``core/item_look``)."""
    if preset == item.path_fence_style:
        return None
    return _command(
        item, spec, capture_line_look(item), line_look_for_preset(item, preset), apply_line_look
    )


def _group_command(item: Any, group: str, values: Mapping[str, Any], facts: ItemFacts) -> Command | None:
    """The four pattern-transform keys are ONE ``FillTransform``: one command."""
    assert group == "fill_transform"
    old = getattr(item, "fill_transform", FillTransform())
    changes = {
        _TRANSFORM_FIELDS[key]: BY_KEY[key].validate(facts, value) for key, value in values.items()
    }
    new = dataclasses.replace(old, **changes)
    if new == old:
        return None
    return _command(item, BY_KEY[next(iter(values))], old, new, _apply_fill_transform)


def transform_values(transform: FillTransform) -> dict[str, Any]:
    """A whole pattern transform as the table's four keys, in the table's order: the
    request ``set_object_properties`` turns into ONE command (the panel's rows, #826)."""
    return {key: getattr(transform, field) for key, field in _TRANSFORM_FIELDS.items()}


def _scene_manager(item: Any) -> Any:
    scene = item.scene()
    getter = getattr(scene, "get_command_manager", None)
    return getter() if callable(getter) else None


def register_live_edit(item: Any, key: str, value: Any, old: Any) -> bool:
    """An in-place edit has already written ``value``: register it as one undo step.

    ``old`` is the value the edit started from. Returns ``False`` when nothing
    changed or the item has no command manager.
    """
    command = property_command(item, key, value, old=old)
    manager = _scene_manager(item)
    if command is None or manager is None:
        return False
    manager.register_applied(command)
    return True


def _key_commands(item: Any, normalised: Mapping[str, Any]) -> list[Command]:
    """The commands of a request's keys other than the preset, against the item as it
    is now (after a preset's trial execute, as the preset leaves it). Keys that share
    a ``spec.group`` become ONE command per group."""
    out: list[Command] = []
    grouped: dict[str, dict[str, Any]] = {}
    for key, value in normalised.items():
        if key == "path_fence_style":
            continue
        spec = BY_KEY[key]
        if spec.group is not None:
            grouped.setdefault(spec.group, {})[key] = value
            continue
        command = property_command(item, key, value)
        if command is not None:
            out.append(command)
    facts = item_facts(item)
    for group, group_values in grouped.items():
        command = _group_command(item, group, group_values, facts)
        if command is not None:
            out.append(command)
    return out


def _dedupe(items: Iterable[Any]) -> list[Any]:
    seen: set[int] = set()
    out = []
    for item in items:
        if id(item) not in seen:
            seen.add(id(item))
            out.append(item)
    return out


def _validate_with_preset(
    facts: ItemFacts, values: Mapping[str, Any]
) -> tuple[ItemFacts, dict[str, Any]]:
    """Validate a request whose keys may depend on the path/fence preset it sets.

    A textured path (``TEXTURED_PATH_STYLES``) carries a pattern transform and a
    plain line does not, and the preset is applied before the other keys. So
    ``path_fence_style`` is checked first and every other key against the facts
    of the line as the preset leaves it. Returns those facts and the values.
    """
    if "path_fence_style" not in values:
        return facts, validate_request(facts, values)
    preset = validate_request(facts, {"path_fence_style": values["path_fence_style"]})
    after = dataclasses.replace(facts, path_fence_style=preset["path_fence_style"])
    others = {key: value for key, value in values.items() if key != "path_fence_style"}
    # a key the line has now but loses with the preset: say why
    lost = [key for key in others
            if key in BY_KEY and BY_KEY[key].applies(facts) and not BY_KEY[key].applies(after)]
    if lost:
        raise PropertyRefused(
            "not_applicable",
            f"With path_fence_style {preset['path_fence_style']} the line has no "
            f"{', '.join(lost)}; only {', '.join(sorted(TEXTURED_PATH_STYLES))} carry a "
            "pattern transform.",
        )
    rest = validate_request(after, others)
    return after, {key: (preset | rest)[key] for key in values}


def _naming(item: Any, refused: PropertyRefused) -> PropertyRefused:
    """``refused`` with the object it is about named first: in a request for several
    objects, the agent must be able to tell which one failed. The sentence itself is
    kept whole."""
    facts = item_facts(item)
    who = f"{facts.object_type or facts.kind} object {getattr(item, 'item_id', '?')}"
    return PropertyRefused(refused.code, f"{who}: {refused.message}")


def apply_object_properties(items: Iterable[QGraphicsItem], values: Mapping[str, Any]) -> Command:
    """ONE command that sets every value on every item; nothing is changed here.

    Every item and every value is checked before any command is built: an unknown
    key, a key an item does not have, an invalid or out-of-range value, or a
    request that changes nothing is refused as a whole. The caller executes the
    command (``CommandManager.execute``): one undo step.

    Raises:
        PropertyRefused: ``no_items``, ``no_properties``, ``unknown_property``,
            ``not_applicable``, ``invalid_value``, ``out_of_range`` or
            ``unchanged``.
    """
    targets = _dedupe(items)
    if not targets:
        raise PropertyRefused("no_items", "Name at least one object.")
    if not values:
        raise PropertyRefused("no_properties", "Name at least one property to set.")
    checked = []
    for item in targets:
        agent_values = {key: _agent_form(value) for key, value in values.items()}
        try:
            checked.append((item, *_validate_with_preset(item_facts(item), agent_values)))
        except PropertyRefused as refused:
            if len(targets) == 1:
                raise
            raise _naming(item, refused) from refused
    commands: list[Command] = []
    for item, _facts, normalised in checked:
        if "path_fence_style" in normalised:
            # A preset sets the line's colour and width too, so it goes first and
            # the stroke values of the same request are written over it: the
            # result does not depend on the order of the keys.
            preset = property_command(item, "path_fence_style", normalised["path_fence_style"])
            if preset is not None:
                commands.append(preset)
                preset.execute()  # the stroke commands below read the preset's look
                try:
                    stroke = _key_commands(item, normalised)
                finally:
                    preset.undo()  # nothing is changed here, also when a build raises
                commands.extend(stroke)
                continue
        commands.extend(_key_commands(item, normalised))
    if not commands:
        raise PropertyRefused(
            "unchanged", "Every object already has these values; nothing was changed."
        )
    if len(commands) == 1:
        return commands[0]
    # several properties: a generic label (the first key's alone would misname the
    # step); one property on several objects keeps that property's own label
    several = len({command.description for command in commands}) > 1
    label = QCoreApplication.translate("Commands", "Change properties") if several else None
    english_label = "Change properties" if several else None
    return CompoundCommand(commands, label, english_description=english_label)



# ── Type change ───────────────────────────────────────────────────────────

#: The kinds whose type can be changed, and the shape name of each.
_TYPE_SHAPES: dict[str, Literal["rectangle", "ellipse", "circle", "polygon", "polyline"]] = {
    "rectangle": "rectangle",
    "ellipse": "ellipse",
    "circle": "circle",
    "polygon": "polygon",
    "polyline": "polyline",
}

#: What a type change replaces on a shape: the type and the new type's default
#: look. The fill and the stroke are RESET to the new type's style (``get_style``).
_TYPE_STATE_KEYS = ("object_type", "fill_color", "fill_pattern", "stroke_color",
                    "stroke_width", "stroke_style", FILL_COLOR_EXPLICIT_KEY)


def valid_object_types(item: Any) -> list[ObjectType]:
    """The types ``item`` may become (``get_valid_types_for_shape``); none for other kinds."""
    shape = _TYPE_SHAPES.get(item_facts(item).kind)
    return get_valid_types_for_shape(shape) if shape else []


def _apply_type_state(itm: Any, state: dict[str, Any]) -> None:
    """The item derives its own pen and brush from its new type (``_setup_styling``).

    A sprite-painted type gets the empty pen and brush a freshly drawn item of that
    type has (measured for #816: of the 54 pairs of a filled shape kind and a type
    ``get_valid_types_for_shape`` allows it, 30 are drawn with no pen and no brush,
    and the Properties panel's own path left a solid brush and pen on those 30).
    """
    for key, value in state.items():
        if key == FILL_COLOR_EXPLICIT_KEY:
            # A type change resets the fill to the new type's default: the old
            # explicit choice is gone, and undo restores it with the old fill.
            _set_fill_color_explicit(itm, bool(value))
        elif hasattr(itm, key):
            setattr(itm, key, value)
    if hasattr(itm, "_setup_styling"):
        itm._setup_styling()
    if hasattr(itm, "update"):
        itm.update()


def object_type_command(items: Iterable[QGraphicsItem], object_type: ObjectType) -> Command:
    """ONE command that changes every item's type; nothing is changed here.

    A shape's fill and stroke are reset to the new type's default style, and a
    ridge-bearing building gains (or loses) its linked roof ridge in the same step
    (``ChangeObjectTypeCommand``). A line takes the new type's line look. Items
    that already have the type are left out.

    Raises:
        PropertyRefused: ``no_items``, ``not_applicable`` (the object's kind has no
            type change, or the type is not one of its shape's), ``unchanged``.
    """
    targets = _dedupe(items)
    if not targets:
        raise PropertyRefused("no_items", "Name at least one object.")
    for item in targets:
        valid = valid_object_types(item)
        if object_type not in valid:
            facts = item_facts(item)
            if not valid:
                subject = str(facts.object_type or facts.kind)
                article = indefinite_article(subject).capitalize()
                message = f"{article} {subject} object has no type to change."
            else:
                kind = str(facts.kind)
                article = indefinite_article(kind).capitalize()
                message = (f"{article} {kind} cannot become {object_type.name}; it can become one of "
                           f"{', '.join(t.name for t in valid)}.")
            refused = PropertyRefused("not_applicable", message)
            raise _naming(item, refused) if len(targets) > 1 else refused
    commands: list[Command] = []
    for item in targets:
        if item.object_type == object_type:
            continue
        if isinstance(item, PolylineItem):
            before = capture_line_look(item)
            after = line_look_for_type(object_type)
            commands.append(ChangePropertyCommand(item, "type", before, after, apply_line_look))
            continue
        style = get_style(object_type)
        old_state = {
            key: (
                _fill_color_state(item).explicit
                if key == FILL_COLOR_EXPLICIT_KEY
                else getattr(item, key, None)
            )
            for key in _TYPE_STATE_KEYS
        }
        new_state = {
            "object_type": object_type,
            "fill_color": style.fill_color,
            "fill_pattern": style.fill_pattern,
            "stroke_color": style.stroke_color,
            "stroke_width": style.stroke_width,
            "stroke_style": style.stroke_style,
            FILL_COLOR_EXPLICIT_KEY: False,
        }
        commands.append(
            ChangeObjectTypeCommand(item.scene(), item, old_state, new_state, _apply_type_state)
        )
    if not commands:
        raise PropertyRefused("unchanged", f"Every object already is {object_type.name}.")
    return commands[0] if len(commands) == 1 else CompoundCommand(commands)


# ── The other ChangePropertyCommand writers (one construction module, G3) ──
#
# A plant's traits and lifetime dates (the Plant Details panel) and a reference
# point's editor write through ``ChangePropertyCommand`` too. Their commands are
# built here, so this module is the only one that constructs it.

#: The trait fields of a plant's species snapshot, and their allowed values.
TRAIT_VALUES: dict[str, frozenset[str]] = {
    "permaculture_layer": frozenset(layer.value for layer in PermacultureLayer),
    "functions": frozenset(function.value for function in PlantFunction),
}

#: The undo labels of the two lifetime dates (read by the translation scanner).
DATE_LABELS = {"planting_date": "planting date", "removal_date": "removal date"}


def trait_command(item: Any, field: str, value: Any, *, checked: bool = True) -> Command | None:
    """A trait of the plant's species snapshot; never the machine-wide library.

    ``permaculture_layer`` is one ``PermacultureLayer`` value; ``functions`` a list
    of ``PlantFunction`` values. ``None`` when the value is already set or the
    plant has no species snapshot. ``checked=False``: any species-snapshot field,
    unchecked (a test's direct edit of a species field, which no operation offers).

    Raises:
        PropertyRefused: ``unknown_property`` or ``invalid_value``.
    """
    if checked:
        allowed = TRAIT_VALUES.get(field)
        if allowed is None:
            raise PropertyRefused("unknown_property", f"{field!r} is not a plant trait; "
                                  f"use one of {', '.join(sorted(TRAIT_VALUES))}.")
        values = value if field == "functions" else [value]
        if (field == "functions" and not isinstance(value, list)) or not all(
            isinstance(v, str) and v in allowed for v in values
        ):
            shape = "a list of" if field == "functions" else "one of"
            raise PropertyRefused("invalid_value",
                                  f"{field} must be {shape} {', '.join(sorted(allowed))}.")
    if field == "functions" and isinstance(value, list) and all(isinstance(v, str) for v in value):
        # a repeated function is stored once, first place: the same on both paths (the
        # GUI's checkbox rows are unique, so for it this changes nothing)
        value = list(dict.fromkeys(value))
    species = item.metadata.get("plant_species")
    if not isinstance(species, dict):
        return None
    old = species.get(field, "unknown" if field == "permaculture_layer" else [])
    if old == value:
        return None
    # an absent key is restored as absent (``apply_trait`` removes it for None)
    stored = deepcopy(species[field]) if field in species else None
    return ChangePropertyCommand(
        item, field, stored, deepcopy(value), partial(apply_trait, field=field)
    )


def plant_instance(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """THE read of a plant's ``plant_instance``: a copy of the dict, or ``{}`` when the
    key is absent or holds anything else (``null`` in a hand-edited or legacy file)."""
    value = metadata.get("plant_instance")
    return dict(value) if isinstance(value, dict) else {}


def instance_state(metadata: Mapping[str, Any]) -> str:
    """How ``plant_instance`` is stored: ``"absent"``, ``"dict"`` or ``"other"`` (a
    ``null``); an undo that empties the dict puts back what was there."""
    if "plant_instance" not in metadata:
        return "absent"
    return "dict" if isinstance(metadata["plant_instance"], dict) else "other"


def _apply_date(item: Any, value: Any, *, field: str, was: str = "dict") -> None:
    """Write one lifetime date; ``None`` removes it (or apply a normalized instance dict).

    ``was``: how ``plant_instance`` was stored when the command was built
    (:func:`instance_state`). A removal that leaves the dict empty restores an
    absent key or a ``null`` (the undo of a first date restores the item exactly,
    #816).
    """
    item.prepareGeometryChange()
    instance = item.metadata.get("plant_instance")
    if not isinstance(instance, dict):
        instance = item.metadata["plant_instance"] = {}
    if isinstance(value, dict):
        instance.clear()
        instance.update(deepcopy(value))
    elif value is None:
        instance.pop(field, None)
        if not instance and was == "absent":
            item.metadata.pop("plant_instance", None)
        elif not instance and was == "other":
            item.metadata["plant_instance"] = None
    else:
        instance[field] = value
    scene = item.scene()
    if scene is not None and hasattr(scene, "refresh_timeline"):
        scene.refresh_timeline()
    refresh = getattr(item, "refresh_growth_visuals", None)
    if callable(refresh):
        refresh()
    else:
        item.update()


def lifetime_date_command(
    item: Any, field: str, value: str | None, *, instance: Mapping[str, Any] | None = None
) -> Command | None:
    """A planting or removal date (ISO text, ``None`` clears it); ``None`` if set.

    ``instance``: the ``plant_instance`` the dates are checked against when other
    fields of the same request change too (default: the item's own).

    Raises:
        PropertyRefused: ``unknown_property``; ``invalid_value`` for a text that is
            no ISO date, a date outside the plan's range, or a removal that does
            not follow the planting. Each message says what to send instead (the
            panel shows its own translated text for any of them).
    """
    if field not in DATE_LABELS:
        raise PropertyRefused(
            "unknown_property", f"{field!r} is not a plant date; use planting_date or removal_date."
        )
    current = plant_instance(item.metadata) if instance is None else dict(instance)
    candidate = dict(item.metadata)
    current[field] = value
    candidate["plant_instance"] = current
    parsed = instance_date(candidate, field)
    if value is not None and parsed is None:
        raise PropertyRefused(
            "invalid_value",
            f"{field} {value!r} is no date; use YYYY-MM-DD, or null to remove it.",
        )
    old = plant_instance(item.metadata).get(field)
    if old == value and instance is None:
        return None  # before the range checks, as before: a legacy date stays editable
    if parsed is not None and not MIN_PLAN_DATE <= parsed <= MAX_PLAN_DATE:
        raise PropertyRefused(
            "out_of_range",
            f"{field} {value} is outside the supported plan range; use a date from "
            f"{MIN_PLAN_DATE.isoformat()} to {MAX_PLAN_DATE.isoformat()}.",
        )
    start = instance_date(candidate, "planting_date")
    end = instance_date(candidate, "removal_date")
    if start is not None and end is not None and end <= start:
        raise PropertyRefused(
            "invalid_value",
            f"The removal date must be after the planting date: removal {end.isoformat()} "
            f"is not after planting {start.isoformat()}.",
        )
    if old == value:
        return None
    old_arg: Any = old
    new_arg: Any = value
    if field == "planting_date" and instance is None:
        raw_inst = plant_instance(item.metadata)
        if isinstance(raw_inst.get("size_observations"), list):
            old_arg = deepcopy(raw_inst)
            candidate_inst = deepcopy(raw_inst)
            if value is None:
                candidate_inst.pop("planting_date", None)
            else:
                candidate_inst["planting_date"] = value
            new_arg = normalize_plant_instance_growth(
                candidate_inst,
                planting_date_changed=True,
                previous_planting_date=planting_date_from_metadata(item.metadata),
                previous_instance=raw_inst,
            )
    return ChangePropertyCommand(
        item, DATE_LABELS[field], old_arg, new_arg,
        partial(_apply_date, field=field, was=instance_state(item.metadata)),
    )


def reference_point_command(
    item: Any, old: Any, new: Any, apply: Callable[[Any, Any], None]
) -> Command:
    """The reference point editor's one step (ADR-080; its values are its own)."""
    return ChangePropertyCommand(item, "Reference point", old, new, apply)
