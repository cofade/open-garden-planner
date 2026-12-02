"""Result models of the drawing-board tools (#818, ADR-084 addendum).

Their own models rather than ``WriteResult`` actions, so the shared write result's
published schema (and every other write tool's output schema) stays unchanged.
Kept in a module of their own so the models of the five parallel agent-parity
issues cannot collide in ``schema.py``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from open_garden_planner.core.agent.schema import GeometryPoint


class ShapeEditResult(BaseModel):
    """Result of ``trim_object``, ``extend_object``, ``split_objects``,
    ``offset_object``, ``fillet_corner`` and ``chamfer_corner``."""

    action: Literal[
        "trim_object",
        "extend_object",
        "split_objects",
        "offset_object",
        "fillet_corner",
        "chamfer_corner",
    ] = Field(description="The edit performed.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the whole edit."
    )
    item_ids: list[str] = Field(
        description="Ids of the objects that exist because of this edit, each one "
        "addressable with the other tools: the object that kept its id (trim, extend, "
        "fillet, chamfer), the new pieces (split, and the second piece of a trimmed "
        "polyline) or the new copy (offset). Empty when a trim consumed the whole "
        "object."
    )
    removed_item_ids: list[str] = Field(
        default_factory=list,
        description="Ids that no longer exist after the edit (the shapes a split "
        "replaced; the object a trim consumed). One undo brings them back.",
    )
    object_type: str | None = Field(
        default=None,
        description="ObjectType name of the first object in item_ids after the edit. "
        "It can differ from the type before: a trimmed polygon or rectangle becomes an "
        "open FENCE line, a filleted RAISED_BED becomes a GARDEN_BED polygon.",
    )
    vertex_count: int | None = Field(
        default=None,
        description="Vertices of the edited object afterwards (extend, fillet, chamfer). "
        "A fillet or chamfer shifts the numbering of the later vertices: read this and "
        "get_geometry again before the next corner edit.",
    )
    length_cm: float | None = Field(
        default=None,
        description="Centimetres: the stretch removed (trim), the length added "
        "(extend) or the offset distance (offset).",
    )
    removed_from: GeometryPoint | None = Field(
        default=None, description="trim_object: where the removed stretch starts."
    )
    removed_to: GeometryPoint | None = Field(
        default=None, description="trim_object: where the removed stretch ends."
    )
    new_end: GeometryPoint | None = Field(
        default=None, description="extend_object: the polyline's new end point."
    )
    corner: GeometryPoint | None = Field(
        default=None,
        description="fillet_corner / chamfer_corner: the corner's scene position "
        "before the edit.",
    )
    pieces_by_source: dict[str, list[str]] | None = Field(
        default=None,
        description="split_objects: each source id mapped to the ids of its pieces.",
    )


class DrawResult(BaseModel):
    """Result of the creation and reshaping tools of curves, helper geometry and text."""

    action: Literal[
        "create_arc",
        "create_bezier",
        "set_curve_geometry",
        "create_construction_line",
        "create_construction_circle",
        "create_text",
    ] = Field(description="The change performed.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses."
    )
    item_id: str = Field(description="Stable UUID of the object created or reshaped.")
    kind: Literal["arc", "bezier", "construction_line", "construction_circle", "text"] = Field(
        description="What kind of object item_id is."
    )
    radius_cm: float | None = Field(
        default=None, description="Arc or construction circle: the radius."
    )
    span_deg: float | None = Field(
        default=None,
        description="Arc: the signed sweep in degrees, positive COUNTER-CLOCKWISE.",
    )
    length_cm: float | None = Field(
        default=None, description="Construction line: its length."
    )
    anchor_count: int | None = Field(default=None, description="Bezier: the anchor count.")
    text: str | None = Field(default=None, description="Text: the content stored.")
    font_size_cm: float | None = Field(
        default=None,
        description="Text: the height of the font's em on the plan, in centimetres "
        "(the unit create_text and the Properties panel's Size field take).",
    )


class ReferencePointResult(BaseModel):
    """Result of create_reference_point and edit_reference_point (#826)."""

    action: Literal["create_reference_point", "edit_reference_point"] = Field(
        description="The change performed."
    )
    undo_description: str = Field(description="What one undo (Ctrl+Z, or the undo tool) reverses.")
    item_id: str = Field(description="Stable UUID of the reference point.")
    x: float = Field(description="The point's exact position, east, in scene cm.")
    y: float = Field(description="The point's exact position, north (+y), in scene cm.")
    parent_id: str | None = Field(
        description="The rectangle or polygon whose outline it is attached to; null when "
        "the point is independent."
    )
    on_contour: bool = Field(description="True when the point is kept on its parent's outline.")
