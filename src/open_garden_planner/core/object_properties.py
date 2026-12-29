"""The object property table: every property the Properties panel edits (#816).

One :class:`PropertySpec` per property. A spec has five parts:

- the **tool key**, the name an agent uses;
- the **undo label**, the text of the undo entry. ``ChangePropertyCommand`` shows it
  as "Change <label>". The label is the second positional argument of every
  ``PropertySpec(...)`` call, so the translation scanner reads it from here
  (``scripts/i18n_bindings.json``, source ``object_properties``);
- the **value type** and its limits or allowed values;
- the **rule** that says which objects have the property, written over
  :class:`ItemFacts`;
- whether ``0`` means "automatic" (``None``), as it does in the panel's spin boxes.

The GUI and the agent read the same table. The Qt side (the one applicator,
``ui/object_property_apply.py``) builds :class:`ItemFacts` from a canvas item,
validates a ``{key: value}`` request against this table and builds ONE command.
So a property added here reaches both.

Qt-free: this module imports nothing from PyQt6, ``ui``, ``app`` or ``agent_api``.
The enum names and limits that live in Qt modules (``FillPattern``,
``StrokeStyle``, ``PathFenceStyle``, the text size of ``TextItem``) are held here as
plain data; ``tests/unit/test_object_properties.py`` pins each to its source. The
stroke-width limits are defined here and ``core/item_look`` re-exports them.

Values cross the agent boundary in plain JSON form: text, ``true``/``false``,
numbers, ``null``, colours as ``"#RRGGBB"`` or ``"#RRGGBBAA"``, and enum members by
name (``"GRASS"``).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from open_garden_planner.core import container_model, object_height, raised_bed_frame, roof_style
from open_garden_planner.core.operations import OperationRefused

#: The kinds of canvas object the rules distinguish.
Kind = Literal[
    "rectangle", "ellipse", "polygon", "circle", "polyline", "text", "callout",
    "group", "reference_point",
    # Curves and construction helpers have no table property; named so a refusal says
    # what the object is rather than "other" (#1131). Every rule treats them as "other".
    "arc", "bezier", "construction_line", "construction_circle",
    "other",
]

#: How a value is written at the agent boundary.
ValueType = Literal["text", "bool", "number", "integer", "color", "choice"]

#: The filled shapes: a fill colour, a fill pattern and an area label.
SHAPE_KINDS: Final[frozenset[str]] = frozenset({"rectangle", "ellipse", "polygon", "circle"})
#: The shapes with a stroke colour, width and style.
STROKED_KINDS: Final[frozenset[str]] = SHAPE_KINDS | {"polyline"}

#: ``FillPattern`` member names, in the enum's order (pinned by the unit test).
FILL_PATTERNS: Final[tuple[str, ...]] = (
    "SOLID", "GRASS", "GRAVEL", "CONCRETE", "WOOD", "WATER", "SOIL", "MULCH",
    "ROOF_TILES", "SAND", "STONE", "GLASS", "HEDGE", "BRICK", "BARK", "WILDFLOWER",
    "TERRACOTTA", "PEBBLES", "SLATE", "LATTICE", "COMPOST", "FLAGSTONE", "CLAY",
    "DECKING", "CORTEN", "MOSS",
)
#: ``StrokeStyle`` member names.
STROKE_STYLES: Final[tuple[str, ...]] = ("SOLID", "DASHED", "DOTTED", "DASH_DOT")
#: The ``PathFenceStyle`` names the panel's Style combo offers: plain, then the
#: path presets, then the fence presets.
PATH_FENCE_STYLES: Final[tuple[str, ...]] = (
    "NONE", "GRAVEL_PATH", "STEPPING_STONES", "PAVED_PATH", "WOODEN_BOARDWALK",
    "DIRT_PATH", "WOODEN_FENCE", "BOARD_FENCE", "METAL_FENCE", "CHAIN_LINK",
    "HEDGE_FENCE", "STONE_WALL",
)
#: The path styles that paint a textured stroke, so they carry a pattern transform.
TEXTURED_PATH_STYLES: Final[frozenset[str]] = frozenset({"GRAVEL_PATH", "DIRT_PATH"})

# The stroke-width limits. Defined here, in the Qt-free module, and re-exported by
# ``core/item_look`` (which imports Qt, so this module cannot import it).
#: The narrowest stroke the properties panel and the properties dialog can set
#: (both spin boxes start here).
MIN_STROKE_WIDTH: Final = 0.5
#: The widest OUTLINE of a shape the panel and the dialog can set.
MAX_STROKE_WIDTH: Final = 20.0
#: The widest PATH the panel can set, in cm (scene units). A line's stroke is its width
#: on the ground: the 2D path painters, the ground bake and the 3D relief all read it
#: (Phase 17 L4.2, #388: the owner found a garden path capped at 20 cm).
MAX_LINE_WIDTH_CM: Final = 500.0
#: The widest OTHER line — a fence, a wall, a hedge fence — in cm. A fence's posts and
#: rails reach half its stroke past each end, and from 200 cm their 3D build reached a
#: metre past the line (senior review of #388); at 100 cm it holds.
MAX_FENCE_WIDTH_CM: Final = 100.0

#: A text note's font height on the plan, in cm: the em of the smallest and the
#: largest stored ``font_size`` (0.1 and 100). Fonts come in whole points, so a
#: height snaps to the nearest one (``TextItem.font_size_for_em_height``).
MIN_FONT_HEIGHT_CM: Final = 4.0
MAX_FONT_HEIGHT_CM: Final = 3780.0

_COLOR = re.compile(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?")


class PropertyRefused(OperationRefused):
    """A property request is refused; nothing has been changed.

    An ``OperationRefused`` (#813): a stable ``code`` and an English ``message`` that
    tells the caller what to do instead; ``str()`` is the message. Being one, a
    property operation's refusal reaches an agent exactly as any other operation's,
    and it is still a ``ValueError``.
    """


@dataclass(frozen=True)
class ItemFacts:
    """What the rules need to know about one object (built by the Qt side).

    Attributes:
        kind: The object's kind (:data:`Kind`).
        object_type: The ``ObjectType`` member name, or ``None``.
        has_name: The object has a name (a ``GardenItemMixin`` item).
        has_label_visible: The object has a per-object label switch.
        has_metadata: The object carries a ``metadata`` dict.
        has_fill_transform: The object carries a fill-pattern transform.
        paints_sprite: The object paints its own picture and ignores the brush.
        path_fence_style: A polyline's ``PathFenceStyle`` name, else ``None``.
        is_bed: ``is_bed_type`` (beds, raised beds and containers: soil holders).
        is_container: ``is_container_type`` (pots and wall planters).
        is_plant: A plant type (tree, shrub, perennial).
        shows_height_field: ``object_height.shows_height_field`` is true.
    """

    kind: str
    object_type: str | None = None
    has_name: bool = False
    has_label_visible: bool = False
    has_metadata: bool = False
    has_fill_transform: bool = False
    paints_sprite: bool = False
    path_fence_style: str | None = None
    is_bed: bool = False
    is_container: bool = False
    is_plant: bool = False
    shows_height_field: bool = False

    @property
    def generic(self) -> bool:
        """The panel's generic section (type, name, styling) is shown.

        A text note, a reference point and a group each have their own panel and
        return before the generic controls (``PropertiesPanel._show_single_item``).
        """
        return self.kind not in ("text", "group", "reference_point")


@dataclass(frozen=True)
class PropertySpec:
    """One property of the table.

    Attributes:
        key: The tool key.
        undo_label: The undo entry's property fragment. Keep it the second
            positional argument and a plain literal: the translation scanner reads
            it from the call.
        value_type: How the value is written (:data:`ValueType`).
        applies: The rule: does an object with these facts have the property?
        description: One English sentence for the agent.
        minimum: The least number allowed.
        maximum: The greatest number allowed.
        limits: The limits when they depend on the object; overrides the two above.
        choices: The allowed values of a ``choice`` property.
        nullable: ``None`` is allowed (it means "automatic" or "not set").
        zero_is_null: ``0`` is the same as ``None``, as in the panel's spin box
            ("0 = automatic").
        exclusive_minimum: The minimum itself is not allowed (``> minimum``).
        group: Keys that share one group become ONE command (the four pattern
            transform values are one ``FillTransform``).
    """

    key: str
    undo_label: str
    value_type: ValueType
    applies: Callable[[ItemFacts], bool]
    description: str
    minimum: float | None = None
    maximum: float | None = None
    limits: Callable[[ItemFacts], tuple[float, float]] | None = None
    choices: tuple[str | None, ...] | None = None
    nullable: bool = False
    zero_is_null: bool = False
    exclusive_minimum: bool = False
    group: str | None = None

    def range_for(self, facts: ItemFacts) -> tuple[float | None, float | None]:
        """The limits that hold for this object."""
        if self.limits is not None:
            return self.limits(facts)
        return self.minimum, self.maximum

    def describe(self, facts: ItemFacts) -> dict[str, Any]:
        """The spec as plain data, for a listing (type, limits, allowed values)."""
        out: dict[str, Any] = {"key": self.key, "type": self.value_type,
                               "description": self.description}
        if self.value_type in ("number", "integer"):
            low, high = self.range_for(facts)
            out["minimum"], out["maximum"] = low, high
            if self.exclusive_minimum:
                out["exclusive_minimum"] = True
        if self.choices is not None:
            out["choices"] = list(self.choices)
        if self.nullable:
            out["nullable"] = True
        return out

    def validate(self, facts: ItemFacts, value: Any) -> Any:
        """Check ``value`` (agent form) and return it normalised.

        Raises:
            PropertyRefused: ``invalid_value`` for the wrong type or an unknown
                choice, ``out_of_range`` for a number outside the limits.
        """
        if value is None or (self.zero_is_null and _is_number(value) and value == 0):
            if self.nullable:
                return None
            raise PropertyRefused("invalid_value", f"{self.key} cannot be null; {self._expects(facts)}.")
        if self.value_type == "text":
            if not isinstance(value, str):
                raise PropertyRefused("invalid_value", f"{self.key} must be text.")
            return value
        if self.value_type == "bool":
            if not isinstance(value, bool):
                raise PropertyRefused("invalid_value", f"{self.key} must be true or false.")
            return value
        if self.value_type == "color":
            if not isinstance(value, str) or not _COLOR.fullmatch(value):
                raise PropertyRefused(
                    "invalid_value",
                    f"{self.key} must be a colour written \"#RRGGBB\" or \"#RRGGBBAA\".",
                )
            return value.upper()
        if self.value_type == "choice":
            assert self.choices is not None
            if value not in self.choices:
                raise PropertyRefused(
                    "invalid_value",
                    f"{self.key} must be one of "
                    f"{', '.join('null' if c is None else c for c in self.choices)}, "
                    f"not {_json_text(value)}.",
                )
            return value
        # number / integer
        if not _is_number(value) or not math.isfinite(float(value)):
            raise PropertyRefused("invalid_value", f"{self.key} must be a number.")
        if self.value_type == "integer" and float(value) != int(value):
            raise PropertyRefused("invalid_value", f"{self.key} must be a whole number.")
        low, high = self.range_for(facts)
        number = float(value)
        too_low = low is not None and (number <= low if self.exclusive_minimum else number < low)
        if too_low or (high is not None and number > high):
            raise PropertyRefused("out_of_range", f"{self.key} {self._expects(facts)}, not {value}.")
        return int(value) if self.value_type == "integer" else number

    def _expects(self, facts: ItemFacts) -> str:
        if self.value_type in ("number", "integer"):
            low, high = self.range_for(facts)
            low_word = "above" if self.exclusive_minimum else "from"
            text = f"must be {low_word} {_num(low)} to {_num(high)}"
            if self.nullable:
                text += " or null (automatic)"
            return text
        return f"must be a {self.value_type} value"


def _json_text(value: Any) -> str:
    """``value`` as the agent wrote it (JSON: ``null``, ``"text"``), else its repr."""
    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _num(value: float | None) -> str:
    if value is None:
        return "any"
    return str(int(value)) if float(value).is_integer() else str(value)


# ── The rules ─────────────────────────────────────────────────────────────


def _has_name(f: ItemFacts) -> bool:
    return f.generic and f.has_name


def _has_label_switch(f: ItemFacts) -> bool:
    # a callout draws no name label and saves no label_visible: its switch did nothing
    return f.generic and f.has_label_visible and f.kind != "callout"


def _is_shape(f: ItemFacts) -> bool:
    return f.kind in SHAPE_KINDS


def _is_stroked(f: ItemFacts) -> bool:
    return f.kind in STROKED_KINDS


def _has_pattern_transform(f: ItemFacts) -> bool:
    if not f.has_fill_transform:
        return False
    if f.kind == "polyline":
        return f.path_fence_style in TEXTURED_PATH_STYLES
    if f.kind not in SHAPE_KINDS:
        return False
    # A sprite-painted shape ignores the 2D brush, so its pattern controls are
    # inert — except a raised bed (#1322): its 3D soil shows the item's fill.
    return not f.paints_sprite or f.object_type == "RAISED_BED"


def _has_path_fence_style(f: ItemFacts) -> bool:
    return f.kind == "polyline" and f.object_type != "STRING_LIGHTS"


def _stroke_limits(f: ItemFacts) -> tuple[float, float]:
    if f.kind == "polyline":
        return MIN_STROKE_WIDTH, (MAX_LINE_WIDTH_CM if f.object_type == "PATH" else MAX_FENCE_WIDTH_CM)
    return MIN_STROKE_WIDTH, MAX_STROKE_WIDTH


def _is_bed(f: ItemFacts) -> bool:
    return f.generic and f.is_bed


def _is_soil_bed(f: ItemFacts) -> bool:
    return f.generic and f.is_bed and not f.is_container and f.has_metadata


def _is_raised_bed(f: ItemFacts) -> bool:
    return f.generic and f.has_metadata and f.object_type == "RAISED_BED"


def _is_container(f: ItemFacts) -> bool:
    return f.generic and f.is_container and f.has_metadata


def _shows_height(f: ItemFacts) -> bool:
    return f.generic and f.has_metadata and f.object_type is not None and f.shows_height_field


def _is_roof_styled(f: ItemFacts) -> bool:
    """A HOUSE, garage/shed or greenhouse: roof style and pitch apply to all (#1316)."""
    return f.generic and f.has_metadata and f.object_type in roof_style.ROOF_STYLE_KINDS


def _is_building(f: ItemFacts) -> bool:
    """The opaque buildings: overhang and lit windows apply to these only (#1316)."""
    return f.generic and f.has_metadata and f.object_type in roof_style.BUILDING_KINDS


def _is_plant_circle(f: ItemFacts) -> bool:
    return f.kind == "circle" and f.is_plant


def _has_text_content(f: ItemFacts) -> bool:
    return f.kind in ("text", "callout")


def _is_text(f: ItemFacts) -> bool:
    return f.kind == "text"


# ── The table ─────────────────────────────────────────────────────────────

#: Every property, in the order the panel shows them.
PROPERTIES: Final[tuple[PropertySpec, ...]] = (
    PropertySpec("name", "name", "text", _has_name, "The object's name, shown as its label."),
    PropertySpec("label_visible", "label visibility", "bool", _has_label_switch,
                 "Whether the object's name is shown on the canvas."),
    PropertySpec("area_label_visible", "area label visibility", "bool", _is_shape,
                 "Whether the object's area is shown on the canvas (right-click menu: Show Area)."),
    PropertySpec("fill_color", "fill color", "color", _is_shape, "The fill colour."),
    PropertySpec("fill_pattern", "fill pattern", "choice", _is_shape,
                 "The fill texture; SOLID is a plain colour.", choices=FILL_PATTERNS),
    PropertySpec("fill_pattern_angle_deg", "fill pattern transform", "number",
                 _has_pattern_transform, "Turns the 2D texture only, clockwise, in degrees.",
                 minimum=-360.0, maximum=360.0, group="fill_transform"),
    PropertySpec("fill_pattern_scale", "fill pattern transform", "number",
                 _has_pattern_transform, "The texture's tile size; 1 is as authored.",
                 minimum=0.1, maximum=20.0, group="fill_transform"),
    PropertySpec("fill_pattern_offset_x_cm", "fill pattern transform", "number",
                 _has_pattern_transform, "Shifts the texture to the right, in cm.",
                 minimum=-10000.0, maximum=10000.0, group="fill_transform"),
    PropertySpec("fill_pattern_offset_y_cm", "fill pattern transform", "number",
                 _has_pattern_transform, "Shifts the texture up (north), in cm.",
                 minimum=-10000.0, maximum=10000.0, group="fill_transform"),
    PropertySpec("stroke_color", "stroke color", "color", _is_stroked, "The outline or line colour."),
    PropertySpec("stroke_width", "stroke width", "number", _is_stroked,
                 "The outline width (px) of a shape, or a line's width on the ground (cm).",
                 limits=_stroke_limits),
    PropertySpec("stroke_style", "stroke style", "choice", _is_stroked,
                 "The outline's dash style.", choices=STROKE_STYLES),
    PropertySpec("path_fence_style", "path/fence style", "choice", _has_path_fence_style,
                 "A path or fence preset; it also sets the line's colour and width.",
                 choices=PATH_FENCE_STYLES),
    PropertySpec("grid_enabled", "grid", "bool", _is_bed, "Whether the bed shows its planting grid."),
    PropertySpec("grid_spacing_cm", "grid spacing", "number", _is_bed,
                 "The planting grid's cell size, in cm.", minimum=1.0, maximum=200.0),
    # a number, not a whole one: an imperial field sends 18 in as 45.72 cm
    PropertySpec("soil_depth_cm", "soil depth", "number", _is_soil_bed,
                 "The bed's soil fill depth in cm (soil volume in the shopping list).",
                 minimum=1.0, maximum=200.0),
    PropertySpec("raised_bed_frame_material", "raised bed frame material", "choice",
                 _is_raised_bed,
                 "The raised bed frame's material; null is the default wooden planks.",
                 choices=(None, *raised_bed_frame.FRAME_MATERIALS), nullable=True),
    PropertySpec("container_material", "container material", "choice", _is_container,
                 "The container's material.", choices=container_model.MATERIALS),
    PropertySpec("container_drainage", "container drainage", "bool", _is_container,
                 "Whether the container has drainage holes."),
    PropertySpec("container_height_cm", "container height", "number", _is_container,
                 "The container's fill height, in cm.", minimum=1.0, maximum=300.0),
    PropertySpec("container_soil_volume_l", "container soil volume", "number", _is_container,
                 "The soil volume in litres; null (or 0) computes it from footprint and height.",
                 minimum=0.0, maximum=100000.0, nullable=True, zero_is_null=True),
    PropertySpec("object_height_cm", "object height", "number", _shows_height,
                 "The height above ground in cm, for 3D and shadows; null (or 0) is automatic.",
                 minimum=0.0, maximum=object_height.MAX_EXPLICIT_HEIGHT_CM, nullable=True, zero_is_null=True),
    PropertySpec("roof_style", "roof style", "choice", _is_roof_styled,
                 "The roof style; null is the building's automatic style.",
                 choices=(None, *roof_style.ROOF_STYLES), nullable=True),
    PropertySpec("roof_pitch_deg", "roof pitch", "number", _is_roof_styled,
                 "The roof pitch in degrees; null is automatic.",
                 minimum=roof_style.MIN_PITCH_DEG, maximum=roof_style.MAX_PITCH_DEG, nullable=True),
    PropertySpec("roof_overhang_cm", "roof overhang", "number", _is_building,
                 "The roof overhang in cm; null is automatic (0 is a real overhang).",
                 minimum=0.0, maximum=roof_style.MAX_OVERHANG_CM, nullable=True),
    PropertySpec("windows_lit", "windows lit at night", "bool", _is_building,
                 "Whether the building's windows glow at night in the 3D view."),
    PropertySpec("spacing_radius_cm", "spacing radius", "number", _is_plant_circle,
                 "The plant's spacing radius in cm; null (or 0) uses the species' spread.",
                 minimum=0.0, maximum=10000.0, nullable=True, zero_is_null=True,
                 exclusive_minimum=True),
    PropertySpec("frost_protection_needed", "frost protection", "bool", _is_plant_circle,
                 "Whether the plant needs frost protection; null uses the plant database.",
                 nullable=True),
    PropertySpec("text_content", "text content", "text", _has_text_content,
                 "The text of a text note or a callout."),
    PropertySpec("font_family", "font", "text", _is_text, "The text note's font family."),
    PropertySpec("font_size_cm", "font size", "number", _is_text,
                 "The font's height on the plan, in cm; it snaps to the nearest whole point.",
                 minimum=MIN_FONT_HEIGHT_CM, maximum=MAX_FONT_HEIGHT_CM),
    PropertySpec("bold", "bold", "bool", _is_text, "Bold text."),
    PropertySpec("italic", "italic", "bool", _is_text, "Italic text."),
    PropertySpec("text_color", "text color", "color", _is_text, "The text colour."),
)

#: The table by tool key.
BY_KEY: Final[Mapping[str, PropertySpec]] = {spec.key: spec for spec in PROPERTIES}


def spec_for(key: str) -> PropertySpec:
    """The spec of ``key``.

    Raises:
        PropertyRefused: ``unknown_property`` when the table has no such key.
    """
    spec = BY_KEY.get(key)
    if spec is None:
        raise PropertyRefused(
            "unknown_property",
            f"There is no object property {key!r}; list_object_properties names the ones an object has.",
        )
    return spec


def properties_for(facts: ItemFacts) -> tuple[PropertySpec, ...]:
    """The properties an object with these facts has, in table order."""
    return tuple(spec for spec in PROPERTIES if spec.applies(facts))


def group_keys(group: str) -> tuple[str, ...]:
    """The tool keys of one command group, in table order."""
    return tuple(spec.key for spec in PROPERTIES if spec.group == group)


def indefinite_article(word: str) -> str:
    """``a`` or ``an`` for an agent-facing kind name (``an arc``, #1131)."""
    return "an" if word[:1].lower() in "aeiou" else "a"


def validate_request(facts: ItemFacts, values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a whole ``{key: value}`` request for one object; change nothing.

    Every key must exist and apply to the object, and every value must be valid.

    Returns:
        The values normalised (:meth:`PropertySpec.validate`).

    Raises:
        PropertyRefused: on the first key that fails.
    """
    out: dict[str, Any] = {}
    for key, value in values.items():
        spec = spec_for(key)
        if not spec.applies(facts):
            subject = str(facts.object_type or facts.kind)
            article = indefinite_article(subject).capitalize()
            raise PropertyRefused(
                "not_applicable",
                f"{article} {subject} object has no property {key!r}; "
                "list_object_properties names the ones it has.",
            )
        out[key] = spec.validate(facts, value)
    return out


def undo_labels() -> Iterable[str]:
    """Every undo label of the table (each once, in table order)."""
    return dict.fromkeys(spec.undo_label for spec in PROPERTIES)
