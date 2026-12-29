"""Per-object fill-pattern transforms, and the canvas -> 3D mapping (#665, #1320).

Qt-free: the 2D canvas, the snapshot and the 3D pipeline all speak this one
plain value. The canvas builds a ``QTransform`` from it through a builder
registered by ``core.fill_patterns`` (the same module that owns the brushes);
this package imports no Qt.

How a texture is sampled. The canvas attaches the brush transform
``translate(offset) * rotate(angle) * scale(scale)`` to the item's fill brush,
where ``angle_deg`` turns clockwise on screen and the item's centimetre frame
has +X right and +Y up. A point ``p`` in item coordinates therefore samples the
raw texture tile at::

    t = R(-angle) * (p - offset) / (scale * PATTERN_TILE_CM)

with ``R(a)`` the counter-clockwise rotation in the y-up plane
``(x, y) -> (x cos a - y sin a, x sin a + y cos a)``. Identity leaves ``t = p / 256``.

A circle's record has no turn in its ``Transform`` (its footprint is the same
disc); the turn lives in ``Paint.rotation_deg``. In the record's local frame the
mesh's UV is ``(local + paint_origin) / 256``, while the canvas paints the item's
own coordinates turned about the circle's centre. Folding that turn into the
effective transform gives (see ``FillTransform.effective``)::

    angle_eff = angle + turn
    offset_eff = C + R(turn) * (offset - C)

with ``C = paint_origin``. Every other shape has ``turn = 0`` and the effective
transform is the raw one.

The engine side receives the *effective* transform: the QML ``Texture`` mapping
values (``texture_mapping``) for PrincipledMaterial, and the
``(angle, scale, offset_x, offset_y)`` GLSL uniform vector for the custom
shaders (``uFillTransform``).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

#: The pattern tile is 256 x 256 px at 1 px = 1 cm (texture pixels per cm).
PATTERN_TILE_CM: Final = 256.0

#: Set by ``core.fill_patterns`` (the only place that imports Qt): turns a
#: ``FillTransform`` into its canvas ``QTransform``. Kept as a hook so this
#: module and ``core.scene3d`` stay Qt-free (pinned by the AST scan).
_brush_transform_builder: Callable[[FillTransform], Any] | None = None


def register_brush_transform_builder(builder: Callable[[FillTransform], Any]) -> None:
    """Register the canvas ``QTransform`` builder for ``FillTransform.brush_transform``."""
    global _brush_transform_builder
    _brush_transform_builder = builder


def _is_finite(value: float) -> bool:
    """``math.isfinite`` that treats an unrepresentable value as non-finite."""
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


@dataclass(frozen=True)
class FillTransform:
    """A per-object transform of the fill texture (issue #665).

    The texture normally tiles in the item's own frame at its authored size.
    These four values move, turn and resize the *pattern* only - geometry,
    area, snapping and export coordinates are untouched:

    * ``angle_deg`` - clockwise on screen, 0 = as authored. (The canvas frame
      is Y-flipped, so a clockwise turn is Qt's positive ``QTransform.rotate``.)
    * ``scale`` - tile-size multiplier, 1.0 = the authored tile.
    * ``offset_x_cm`` / ``offset_y_cm`` - shift the pattern in the item's own
      centimetre frame; +X is right and +Y is up, i.e. CAD axes.

    A plain ``FillTransform()`` is the identity and is never serialized, so old
    plans keep loading with no visible change and the stored file grows only
    when the user actually edits the pattern.
    """

    angle_deg: float = 0.0
    scale: float = 1.0
    offset_x_cm: float = 0.0
    offset_y_cm: float = 0.0

    @property
    def is_identity(self) -> bool:
        return (
            self.angle_deg == 0.0
            and self.scale == 1.0
            and self.offset_x_cm == 0.0
            and self.offset_y_cm == 0.0
        )

    def brush_transform(self) -> Any:
        """The ``QBrush`` transform these values describe.

        Order is translate(offset), rotate(angle), scale(scale), so the offset
        is applied in centimetres in the item frame and is independent of the
        scale and the angle (acceptance criterion of #665).

        The ``QTransform`` builder lives in ``core.fill_patterns`` (the canvas's
        brush module); calling this without that module imported is an error.
        """
        if _brush_transform_builder is None:
            raise RuntimeError(
                "FillTransform.brush_transform() needs the canvas brush builder: "
                "import open_garden_planner.core.fill_patterns first"
            )
        return _brush_transform_builder(self)

    def to_dict(self) -> dict[str, float] | None:
        """The additive ``fill_transform`` block, or None for the identity."""
        if self.is_identity:
            return None
        values = (self.angle_deg, self.scale, self.offset_x_cm, self.offset_y_cm)
        if not all(_is_finite(value) for value in values):
            # json.dump writes NaN happily; a JSON NaN would reopen as an
            # invalid number. Dropping the whole block is the safe fallback.
            return None
        return {
            "angle_deg": self.angle_deg,
            "scale": self.scale,
            "offset_x_cm": self.offset_x_cm,
            "offset_y_cm": self.offset_y_cm,
        }

    @classmethod
    def from_dict(cls, value: object) -> FillTransform:
        """Read a stored block leniently - it arrives from an untrusted file.

        A missing or malformed field keeps its default, a non-finite number is
        ignored, and a scale that is zero or negative falls back to 1.0 (a
        mirrored/degenerate tile is never what a plan means). Never raises.
        """
        if not isinstance(value, dict):
            return cls()

        def number(key: str, default: float) -> float:
            raw = value.get(key, default)
            if isinstance(raw, bool) or not isinstance(raw, int | float):
                return default
            try:
                result = float(raw)
            except (OverflowError, TypeError, ValueError):
                # A huge JSON integer (``10**400``) is a valid ``int`` but not
                # representable as a float; it is malformed for this field.
                return default
            return result if math.isfinite(result) else default

        scale = number("scale", 1.0)
        if scale <= 0.0:
            scale = 1.0
        return cls(
            angle_deg=number("angle_deg", 0.0),
            scale=scale,
            offset_x_cm=number("offset_x_cm", 0.0),
            offset_y_cm=number("offset_y_cm", 0.0),
        )

    def effective(self, turn_deg: float, origin_x_cm: float, origin_y_cm: float) -> FillTransform:
        """This transform folded with a circle's paint turn (``Paint.rotation_deg``).

        The record's local frame is the item's frame turned by ``turn_deg`` about
        the item coordinate ``(origin_x_cm, origin_y_cm)`` (``paint_origin``).
        The returned transform samples the same texture texel in the record's
        UV frame: ``angle + turn`` and ``C + R(turn) * (offset - C)``. With no
        turn the transform is returned unchanged (exact, no float dust).
        """
        if turn_deg == 0.0:
            return self
        radians = math.radians(turn_deg)
        cosine, sine = math.cos(radians), math.sin(radians)
        dx = self.offset_x_cm - origin_x_cm
        dy = self.offset_y_cm - origin_y_cm
        return FillTransform(
            angle_deg=self.angle_deg + turn_deg,
            scale=self.scale,
            offset_x_cm=origin_x_cm + cosine * dx - sine * dy,
            offset_y_cm=origin_y_cm + sine * dx + cosine * dy,
        )

    def texture_mapping(self) -> tuple[float, float, float, float]:
        """The QML ``Texture`` UV mapping for this effective transform.

        Qt Quick 3D maps a raw UV to ``position + R(rotationUV) * scaleUV * uv``
        (pivot 0). Matching the canvas sampling formula
        ``t = R(-angle) * (uv * 256 - offset) / (scale * 256)`` gives:

        * ``rotation_uv_deg = -angle_deg`` (Qt's rotationUV is counter-clockwise
          in the u/v plane, opposite the canvas's screen-clockwise angle);
        * ``scale_uv = 1 / scale``;
        * ``position_u = -(cos * ox + sin * oy) / (scale * 256)``;
        * ``position_v = (sin * ox - cos * oy) / (scale * 256)``.

        Returns ``(rotation_uv_deg, scale_uv, position_u, position_v)``.
        """
        radians = math.radians(self.angle_deg)
        cosine, sine = math.cos(radians), math.sin(radians)
        scale_uv = 1.0 / self.scale
        denominator = self.scale * PATTERN_TILE_CM
        position_u = -(cosine * self.offset_x_cm + sine * self.offset_y_cm) / denominator
        position_v = (sine * self.offset_x_cm - cosine * self.offset_y_cm) / denominator
        return (-self.angle_deg, scale_uv, position_u, position_v)

    def glsl_uniform(self) -> tuple[float, float, float, float]:
        """The custom-shader uniform vector ``(angle, scale, offset_x, offset_y)``."""
        return (self.angle_deg, self.scale, self.offset_x_cm, self.offset_y_cm)
