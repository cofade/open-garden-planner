"""Curated, stable data shapes the Agent API exposes to MCP clients.

These pydantic models are an API contract for agents — intentionally decoupled
from the on-disk ``.ogp`` format (``FILE_VERSION``) so the file format can
evolve without breaking agent integrations. Field descriptions are English on
purpose: they are read by agents, not shown in the UI, and are therefore exempt
from the project's i18n rules.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Layer(BaseModel):
    """One layer of the plan's layer stack (US-D2.4).

    Layers organise objects: each object sits on exactly one layer, the layer's
    visibility/lock/opacity apply to every object on it, and the layer stack
    (``z_order``) decides which layer renders on top. The **active** layer is
    where newly created objects land.
    """

    layer_id: str = Field(
        description="Stable UUID — address layers by this id (names are not "
        "unique and may be ambiguous)."
    )
    name: str = Field(description="Display name of the layer.")
    visible: bool = Field(
        description="False if the layer (and every object on it) is hidden."
    )
    locked: bool = Field(
        description="True if the layer is locked. While locked, the agent "
        "write tools refuse to edit any object on it, refuse to move objects "
        "onto it, and refuse to delete it. The lock itself can be changed by "
        "the agent with set_layer_property(layer_id, locked=...) — unlock "
        "first, then edit (issue #365)."
    )
    opacity: float = Field(
        description="Layer opacity, 0.0 (invisible) to 1.0 (fully opaque)."
    )
    z_order: int = Field(
        description="Stacking order of the layer itself; a higher value "
        "renders on top of a lower one."
    )
    is_active: bool = Field(
        description="True if this is the active layer — the layer new objects "
        "(create_object, create_layer aside) land on. Session state: not "
        "persisted with the plan."
    )
    object_count: int = Field(
        description="Number of TOP-LEVEL objects on this layer (objects inside "
        "a group count once, at the group's layer — same counting rule as the "
        "plan summary's object counts)."
    )


class PlanSummary(BaseModel):
    """A high-level overview of the garden plan currently open in the app."""

    as_of_date: str | None = Field(default=None, description=(
        "Shared local plan date (ISO), session state. During a camera tour that moves the "
        "clock, this is the owner's held date, not the frame the tour is rendering."))

    file_name: str | None = Field(
        default=None,
        description=(
            "Project file name (e.g. 'my_garden.ogp'), or null if the plan has "
            "not been saved yet."
        ),
    )
    is_dirty: bool = Field(
        description="True if the plan has unsaved changes.",
    )
    canvas_width_cm: float = Field(
        description="Width of the plan canvas in centimetres.",
    )
    canvas_height_cm: float = Field(
        description="Height of the plan canvas in centimetres.",
    )
    bed_count: int = Field(
        description=(
            "Number of soil-bearing beds/containers (garden beds, raised beds, "
            "containers, wall planters)."
        ),
    )
    plant_count: int = Field(
        description="Number of plants (trees, shrubs, perennials).",
    )
    shape_count: int = Field(
        description=(
            "Number of other objects (structures, paths, generic shapes, "
            "annotations, etc.)."
        ),
    )
    layer_names: list[str] = Field(
        default_factory=list,
        description="Names of the layers in the plan, in order. Kept for "
        "back-compat; 'layers' carries the same information plus ids and state.",
    )
    layers: list[Layer] = Field(
        default_factory=list,
        description="The plan's layers, top of the stack first (US-D2.4). "
        "Address a layer by its layer_id in the layer write tools.",
    )


# --- US-D1.2: read / query tools -------------------------------------------
#
# Coordinates are in the plan's native scene frame: centimetres, CAD Y-up
# (ADR-002) — origin at the south-west (bottom-left) corner, +x east/right and
# +y plan-up (north on a north-up plan; the plan's north orientation may turn
# true north away from it). A larger y is higher on the rendered canvas.
# This is the same frame used by every object's stored position AND by
# move_object, so an agent can move an object relative to a position it just
# read. Non-rectangular shapes are summarised by their axis-aligned bounding box.


class ObjectRef(BaseModel):
    """Lightweight reference to one object, returned by list/spatial queries."""

    as_of_date: str | None = Field(default=None, description="Shared local plan date used to evaluate presence.")
    present: bool = Field(default=True, description="False before planting or on/after removal; independent of layer visibility.")

    item_id: str = Field(description="Stable UUID — address objects by this id.")
    type: str = Field(
        description="Geometry kind: 'rectangle', 'circle', 'ellipse', 'polygon', "
        "'polyline', 'group', etc.",
    )
    object_type: str | None = Field(
        default=None,
        description="Semantic type name (e.g. 'RAISED_BED', 'TREE', 'CONTAINER'), "
        "or null for a plain shape.",
    )
    name: str | None = Field(default=None, description="User-given label, if any.")
    layer_id: str | None = Field(
        default=None,
        description="UUID of the layer the object is on, if assigned (US-D2.4). "
        "This — not the name — is what set_object_layer and the other layer "
        "tools address.",
    )
    layer_name: str | None = Field(
        default=None, description="Name of the layer the object is on, if assigned."
    )
    center_x_cm: float = Field(description="Bounding-box centre X, in scene cm.")
    center_y_cm: float = Field(description="Bounding-box centre Y, in scene cm.")
    width_cm: float = Field(description="Bounding-box width in cm (0 for a point).")
    height_cm: float = Field(description="Bounding-box height in cm (0 for a point).")
    stack_index: int | None = Field(
        default=None,
        description="0-based position within its layer's stacking order, "
        "bottom→top, as displayed (0 = backmost). Compare only between "
        "objects on the same layer; null for objects without a layer. A "
        "journal pin occupies a slot in this ordering like anything else "
        "on its layer, but is never a valid target for arrange_object — it "
        "is excluded from arranging entirely and always refuses the tool "
        "call.",
    )
    outside_canvas: bool = Field(
        default=False,
        description="True when the object's bounding box does not overlap the "
        "canvas at all — it is fully off-plan and therefore invisible and "
        "unselectable in the app. Computed from the bounding box, so a very "
        "large rotation is not expanded into the check. Use move_object or "
        "set_object_position to bring such an object back on-plan.",
    )


class ObjectDetail(ObjectRef):
    permaculture_layer: str | None = None
    functions: list[str] | None = None
    """Full single-object view, returned by ``get_object``."""

    rotation_deg: float = Field(
        default=0.0, description="Rotation in degrees (0 if not rotated)."
    )
    area_cm2: float = Field(
        description="Object area in cm² (exact for circle/ellipse/polygon/rectangle; "
        "bounding-box area otherwise).",
    )
    fill_color: str | None = Field(
        default=None, description="Fill colour as #AARRGGBB hex, if the shape has a fill."
    )
    stroke_color: str | None = Field(
        default=None, description="Stroke/outline colour as #AARRGGBB hex."
    )
    parent_bed_id: str | None = Field(
        default=None, description="UUID of the bed/container this object sits in, if any."
    )
    child_item_ids: list[str] = Field(
        default_factory=list,
        description="UUIDs of objects contained in this bed/container (if it is one).",
    )
    species_key: str | None = Field(
        default=None,
        description="Species/gallery key for a plant (e.g. an SVG key), if assigned.",
    )
    species_name: str | None = Field(
        default=None,
        description="Human-readable species name for a plant (common or scientific), "
        "if assigned.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Raw per-object metadata (species record, container settings, etc.).",
    )


class GeometryPoint(BaseModel):
    """One point in the native scene frame: centimetres, CAD Y-up."""

    x_cm: float
    y_cm: float


class GeometryAnchor(BaseModel):
    """One constraint anchor, stable enough for an agent to reason about edits."""

    item_id: str
    anchor_type: str
    anchor_index: int = 0


class GeometryConstraint(BaseModel):
    """A constraint referencing the inspected object.

    ``target_distance`` is centimetres for distance-like constraints and degrees
    for ``ANGLE``; other constraint types may leave it at zero. The machine key
    is ``constraint_type``; the full anchor records are included so the agent
    can see which object and vertex would be affected.
    """

    constraint_id: str
    constraint_type: str
    anchor_a: GeometryAnchor
    anchor_b: GeometryAnchor
    anchor_c: GeometryAnchor | None = None
    target_distance: float
    target_x: float | None = None
    target_y: float | None = None
    visible: bool = True


class CurveGeometry(BaseModel):
    """Type-specific live curve geometry for Arc and Bezier items."""

    kind: Literal["arc", "bezier"]
    center: GeometryPoint | None = None
    radius_cm: float | None = None
    start_deg: float | None = None
    span_deg: float | None = None
    through: GeometryPoint | None = None
    anchors: list[GeometryPoint] = Field(default_factory=list)
    handles_in: list[GeometryPoint] = Field(default_factory=list)
    handles_out: list[GeometryPoint] = Field(default_factory=list)


class LeaderGeometry(BaseModel):
    """Callout leader geometry in the scene frame."""

    tip: GeometryPoint
    box_corner: GeometryPoint


class GeometryResult(BaseModel):
    """Curated, stable low-level geometry for one addressable object.

    Polygon and polyline vertices are mapped through the live Qt transform and
    therefore describe where the vertices are **now**, unlike the pre-rotation
    points in the raw ``.ogp`` serializer. ``center_x_cm`` / ``center_y_cm``
    retain exactly the same meaning as ``get_object`` so an agent can feed one
    into ``set_object_position`` without conversion.
    """

    item_id: str
    type: str
    object_type: str | None = None
    coordinate_frame: Literal["scene_cm_y_up"] = "scene_cm_y_up"
    center_x_cm: float
    center_y_cm: float
    rotation_deg: float = 0.0
    width_cm: float | None = None
    height_cm: float | None = None
    radius_cm: float | None = None
    vertices: list[GeometryPoint] = Field(default_factory=list)
    closed: bool | None = None
    vertex_editable: bool = False
    vertex_count: int | None = None
    minimum_vertex_count: int | None = None
    endpoints: list[GeometryPoint] = Field(default_factory=list)
    curve: CurveGeometry | None = None
    leader: LeaderGeometry | None = None
    child_count: int | None = None
    constraints: list[GeometryConstraint] = Field(default_factory=list)
    is_constrained: bool = False


class Diagnostic(BaseModel):
    details: dict[str, Any] = Field(default_factory=dict)
    """One already-computed plan warning, mirroring an on-canvas badge."""

    kind: str = Field(
        description="One of: 'companion_conflict', 'spacing_overlap', 'soil_mismatch', "
        "'capacity_overrun', 'crop_rotation', 'outside_canvas', 'guild_role_missing', 'guild_data_warning', "
        "'sun_mismatch', 'sun_evaluation'. Sun exposure is a ground-level estimate excluding the receiver itself.",
    )
    severity: str = Field(description="'info', 'warning', or 'critical'.")
    item_ids: list[str] = Field(
        default_factory=list, description="UUIDs of the objects this warning concerns."
    )
    message: str = Field(description="Short English description of the issue.")


class Measurement(BaseModel):
    """Distance between two objects' bounding-box centres."""

    distance_cm: float = Field(description="Straight-line centre-to-centre distance, cm.")
    dx_cm: float = Field(description="X offset (object B centre − object A centre), cm.")
    dy_cm: float = Field(description="Y offset (object B centre − object A centre), cm.")


# --- site measurements (read-only; all lengths cm, areas cm2, Y-up) --------


class PlanPoint(BaseModel):
    """A point in scene centimetres (CAD Y-up: +x east/right, +y north/up)."""

    x_cm: float
    y_cm: float


class ResolvedPoint(PlanPoint):
    """A measured point as the tool understood it."""

    kind: str = Field(description="'plan' (x_cm/y_cm), 'geo' (lat/lon) or 'object' (an id).")
    object_id: str | None = Field(default=None, description="Set when kind is 'object'.")


class AreaMeasurement(BaseModel):
    """Area and perimeter of one closed outline (measure_area)."""

    item_id: str
    name: str | None = None
    object_type: str | None = None
    geometry: str = Field(description="rectangle, polygon, circle or ellipse.")
    area_cm2: float
    area_m2: float
    perimeter_cm: float = Field(description="Outer boundary length (circumference for a circle).")
    perimeter_m: float


class LengthMeasurement(BaseModel):
    """Length of a line, or the perimeter of a closed shape (measure_length)."""

    item_id: str
    name: str | None = None
    object_type: str | None = None
    geometry: str
    length_cm: float
    length_m: float
    closed: bool = Field(description="True for a closed shape: length is then its perimeter.")
    vertex_count: int | None = Field(description="Defining vertices/anchors; null for circle/ellipse.")
    curved: bool = Field(description="True when curved segments were measured (arc, bezier, circle, ellipse).")


class Clearance(BaseModel):
    """Edge-to-edge distance between two objects (measure_clearance)."""

    id_a: str
    id_b: str
    distance_cm: float = Field(description="Minimum edge-to-edge distance; 0 when they touch or overlap.")
    distance_m: float
    overlaps: bool = Field(description="True when the shapes overlap or one contains the other.")
    relation: str = Field(description="'disjoint', 'touching', 'overlapping' or 'contained'.")
    point_a: PlanPoint = Field(description="Closest point on object A, scene cm.")
    point_b: PlanPoint = Field(description="Closest point on object B, scene cm.")


class PointMeasurement(BaseModel):
    """Straight-line distance between two points (measure_points)."""

    a: ResolvedPoint
    b: ResolvedPoint
    distance_cm: float
    distance_m: float
    dx_cm: float = Field(description="b.x - a.x (east on a north-up plan).")
    dy_cm: float = Field(description="b.y - a.y (north on a north-up plan).")
    plan_bearing_deg: float | None = Field(
        description="Direction a to b, clockwise from plan-up, [0, 360); null if a == b."
    )
    compass_bearing_deg: float | None = Field(
        description="True compass bearing a to b (0 N, 90 E) using the plan's north angle; null if a == b."
    )
    north_angle_deg: float = Field(description="True north, clockwise from plan-up (0 = north up).")


class PathMeasurement(BaseModel):
    """Length along a polyline of points (measure_path)."""

    points: list[ResolvedPoint]
    leg_lengths_cm: list[float] = Field(description="One entry per leg, including the closing leg if closed.")
    total_cm: float
    total_m: float
    closed: bool


class PointToObject(BaseModel):
    """Shortest distance from a point to an object's edge (measure_to_object)."""

    item_id: str
    name: str | None = None
    point: ResolvedPoint
    distance_cm: float = Field(description="0 when the point is inside a closed shape.")
    distance_m: float
    inside: bool
    edge_distance_cm: float = Field(description="Distance to the nearest edge even when inside.")
    nearest_point: PlanPoint = Field(description="Nearest point on the object's edge, scene cm.")


class ObjectHeightSummary(BaseModel):
    item_id: str
    name: str | None = None
    object_type: str | None = None
    height_cm: float
    source: str


class SiteBoundary(BaseModel):
    item_id: str | None = None
    name: str | None = None
    origin: str = Field(description="'object': a boundary wall/line object, found by its name.")
    area_cm2: float
    area_m2: float
    perimeter_cm: float
    perimeter_m: float
    closed_implicitly: bool = Field(description="True when the boundary was an open line and its ends were joined.")


class SiteExtents(BaseModel):
    """Bounded whole-plan summary (site_extents)."""

    object_count: int
    min_x_cm: float | None = None
    min_y_cm: float | None = None
    max_x_cm: float | None = None
    max_y_cm: float | None = None
    width_cm: float | None = None
    height_cm: float | None = None
    width_m: float | None = None
    height_m: float | None = None
    canvas_width_cm: float
    canvas_height_cm: float
    boundary: SiteBoundary | None = None
    layer_counts: dict[str, int] = Field(description="Object count per layer name.")
    tallest: ObjectHeightSummary | None = Field(description="Tallest object by vertical height, if any has one.")


class ObjectHeight(BaseModel):
    """Vertical height of one object, as the 3D view and shadows use it."""

    item_id: str
    name: str | None = None
    object_type: str | None = None
    height_cm: float | None = Field(description="Vertical height above its base; null when the object has none.")
    height_m: float | None
    source: str = Field(
        description="custom (explicit), container (soil fill), grown (date-projected), current "
        "(measured), target (pruned/target cap), species (mature), default (type default) or none."
    )
    as_of_date: str | None = Field(description="Plan date (ISO) the growth projection used.")
    current_height_cm: float | None = Field(default=None, description="Plants: measured/projected current height.")
    mature_height_cm: float | None = Field(default=None, description="Plants: species mature height.")


class GeoreferenceResult(BaseModel):
    """Result of ``set_georeference`` / ``clear_georeference`` / ``calibrate_georeference``
    (one undo step)."""

    action: Literal["set_georeference", "clear_georeference", "calibrate_georeference"] = Field(
        description="The mutation performed."
    )
    undo_description: str = Field(description="Label of the one undo step this created.")
    georeference: dict[str, Any] | None = Field(
        default=None,
        description="The georeference now stored on the plan (null after a clear).",
    )
    calibration: dict[str, Any] | None = Field(
        default=None,
        description="calibrate_georeference only: method (translation / similarity / affine), "
        "rms_error_cm, max_error_cm and the per-point residuals in cm.",
    )


class SetObjectHeightResult(BaseModel):
    """Result of ``set_object_height``: the explicit value and the height it resolves to."""

    item_id: str
    action: Literal["set_object_height"] = "set_object_height"
    changed: bool = Field(
        description="False when the object already had exactly this explicit height "
        "(or none, for a clear): nothing was written and no undo step was created."
    )
    undo_description: str | None = Field(
        description="Stable English label of the one undo step created; null when "
        "nothing changed."
    )
    explicit_height_cm: float | None = Field(
        description="The explicit height now stored on the object; null after a clear."
    )
    previous_explicit_height_cm: float | None = Field(
        description="The explicit height before this call; null if it had none."
    )
    height_cm: float | None = Field(
        description="The NEW resolved vertical height, as get_object_height reports it "
        "(null when the object has none)."
    )
    height_m: float | None
    source: str = Field(
        description="Where height_cm comes from now: custom after a set; after a clear "
        "container, grown, current, target, species, default or none."
    )
    as_of_date: str | None = Field(description="Plan date (ISO) a growth projection used.")


class ObjectHeightRow(BaseModel):
    item_id: str
    name: str | None = None
    object_type: str | None = None
    height_cm: float
    source: str


# --- US-D1.3: vision tool ---------------------------------------------------
#
# render_canvas_image renders with y_flip=True (matching the live CAD view and
# every existing PNG/PDF export): the output PNG is Y-up like the canvas, so
# PLAN-UP (a larger scene y) is at the TOP of the image (true north only on a
# north-up plan). Because image pixel ROWS
# count from the top down, a scene point's pixel row is inverted relative to its
# scene y — see RenderMeta.px_per_cm below for the exact formula. Empirically
# verified in tests/unit/test_agent_api_render_coordinate_frame.py.


class RenderMeta(BaseModel):
    """Structured metadata alongside a ``render_canvas_image`` PNG."""

    region_x_cm: float = Field(description="Left edge of the rendered region, scene cm.")
    region_y_cm: float = Field(
        description="South edge of the rendered region — its minimum scene y; the "
        "region extends north to region_y_cm + region_height_cm (the scene is Y-up)."
    )
    region_width_cm: float = Field(description="Rendered region width, cm.")
    region_height_cm: float = Field(description="Rendered region height, cm.")
    image_width_px: int = Field(description="Output image width, pixels.")
    image_height_px: int = Field(description="Output image height, pixels.")
    px_per_cm: float = Field(
        description="Pixels per cm (uniform — aspect ratio preserved, except at "
        "the extreme end of the output-size clamp — see image_width_px/"
        "image_height_px). Maps an object position (scene cm, Y-up) to a pixel "
        "in this image: "
        "px_x = (x_cm - region_x_cm) * px_per_cm; "
        "px_y = image_height_px - (y_cm - region_y_cm) * px_per_cm "
        "(the image is Y-up/CAD-style like the live canvas view — plan-up at the "
        "top; true north may be turned by the plan's north orientation — while "
        "pixel rows count top-down, so a larger scene y maps to a "
        "smaller pixel row)."
    )
    layers_rendered: list[str] | None = Field(
        default=None,
        description="Layer names or ids included (echoes the request's "
        "allowlist), or null if all currently-visible layers were rendered.",
    )


class Render3DMeta(BaseModel):
    """What a ``render_3d_view`` picture shows (L6.3, #390, ADR-034 addendum)."""

    image_width_px: int = Field(description="Output image width, pixels.")
    image_height_px: int = Field(description="Output image height, pixels.")
    eye: tuple[float, float, float] = Field(
        description="Where the camera stood: scene cm, (east, north, up). The owner's own "
        "camera when the call gave none."
    )
    target: tuple[float, float, float] = Field(
        description="The point it looked at: scene cm, (east, north, up)."
    )
    fov_deg: float = Field(description="Vertical field of view, degrees.")
    plan_date: str | None = Field(
        default=None,
        description="The plan date the picture shows, ISO: plants, growth and season follow "
        "it. It is the date the owner has set; this tool never changes it.",
    )
    time_of_day: str | None = Field(default=None, description="The time of day shown, HH:MM.")
    sun_elevation_deg: float | None = Field(
        default=None, description="The sun's elevation in this picture, degrees. Null: no sun yet."
    )
    sun_azimuth_deg: float | None = Field(
        default=None,
        description=(
            "The sun's compass bearing in this picture, degrees clockwise from true "
            "north. The plan's north orientation is not exposed, so a client cannot "
            "place the sun in the image when the plan is turned."
        ),
    )
    weather: str | None = Field(default=None, description="The weather the view shows.")
    quality_preset: str | None = Field(
        default=None, description="The quality the picture was rendered at (low to ultra)."
    )
    roofs_hidden: bool = Field(
        description="True: Cutaway is on and the picture shows buildings without their roofs."
    )
    overlays: list[str] = Field(
        description="Analysis overlays in the picture: 'shade' (2D shadows on the ground), "
        "'drape' (hours of sun), 'lines' (sun path). The owner's own choice; empty for none."
    )


# --- US-D1.4: export / save tools -------------------------------------------
#
# These are the first Agent API tools with a filesystem side effect beyond
# returning bytes/dicts. save_plan/export_pdf/export_dxf/export_csv write a
# file to disk by calling the same services the GUI's File > Export/Save menu
# already uses — they do not need token auth (deferred to D2's scene-mutating
# write tools, ADR-033): save_plan persists the plan a human already has on
# screen, and the export tools produce a new deliverable file, never mutating
# the live plan. Neither is overwrite-safe the way a QFileDialog save prompt
# is — an explicit file_path pointing at an unrelated existing file is
# overwritten without confirmation, acceptable only under the loopback trust
# model (ADR-033).


class ExportResult(BaseModel):
    """Result of a file-producing Agent API tool (export_pdf/export_dxf/export_csv/save_plan)."""

    file_path: str = Field(description="Absolute path of the file written.")
    format: Literal["pdf", "dxf", "csv", "ogp"] = Field(description="File format written.")
    row_count: int | None = Field(
        default=None, description="Rows written, for export_csv only; null otherwise."
    )
    previous_file_path: str | None = Field(
        default=None,
        description="The project's prior current_file (save_plan only), if this call "
        "changed it — e.g. a save-as to a new path. Null if unchanged or not applicable.",
    )


class PlanLifecycleResult(BaseModel):
    """Result of ``new_plan`` / ``open_plan`` (issue #365).

    Deliberately NOT ``ExportResult``. Those two tools change which document is
    open; they do not WRITE a file, so there is no format to report — and
    reusing ``ExportResult`` meant every successful call raised a pydantic
    ``ValidationError`` (missing ``format``, and ``file_path: None`` against a
    ``str`` field), i.e. both tools were non-functional over the wire while
    every test that called the main-thread body directly stayed green.

    ``was_dirty`` is the fact an agent most needs when it passed
    ``force=true``: it says whether unsaved work was just discarded.
    """

    file_path: str | None = Field(
        description="Path of the now-open plan file; null for a new plan, which "
        "has never been saved, and for a bundled example opened as an untitled copy."
    )
    opened_as_copy: bool = Field(
        default=False,
        description="True when the opened file is a bundled example that became an "
        "untitled copy: file_path is null and the first save is a save-as.",
    )
    width_cm: float = Field(description="Canvas width now in effect, in centimetres.")
    height_cm: float = Field(description="Canvas height now in effect, in centimetres.")
    was_dirty: bool = Field(
        description="True if the previous plan had unsaved changes that this call "
        "discarded. Always false when the call was refused."
    )


# --- US-D2.0–D2.6: scene-mutating write tools -------------------------------
#
# The Agent API tools that mutate the live plan. Each requires a bearer token
# (ADR-033/ADR-036) and runs on the Qt main thread via the same commands the GUI
# itself uses. WriteResult is
# the curated confirmation returned to the agent — decoupled from the .ogp
# serializer. Every write is ONE undo step, including a move/placement that
# crosses a bed boundary and reparents a plant (the move command reconciles
# membership in the same step since #443); children_moved/
# bed_membership_changed/new_parent_bed_id surface what it did.


class WriteResult(BaseModel):
    """Result of a scene-mutating Agent API write tool.

    Shared by every write tool; fields that don't apply to a given action carry
    their documented null/zero default.
    """

    item_id: str | None = Field(
        default=None,
        description="Stable UUID of the object that was modified — for 'create', "
        "the newly assigned id of the object just created. Null for the "
        "layer-level actions (create_layer/rename_layer/delete_layer/"
        "set_active_layer/set_layer_property), which address a layer, not an "
        "object — see layer_id.",
    )
    action: Literal[
        "create",
        "move",
        "delete",
        "resize",
        "rotate",
        "set_species",
        "set_parent_bed",
        "set_position",
        "set_vertex",
        "add_vertex",
        "delete_vertex",
        "arrange",
        # US-D2.4: layer actions.
        "set_object_layer",
        "create_layer",
        "rename_layer",
        "delete_layer",
        "set_active_layer",
        "set_layer_property",
        # US-D3.2: the first write into ProjectData rather than the scene.
        "set_succession_plan",
        # US-D3.4: the second ProjectData write — a soil test on a bed or on
        # the plan-wide default. The manual-task writes (US-D3.3) return
        # ManualTaskResult instead, which needs no action discriminator.
        "record_soil_test",
    ] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="Stable English label of the primary undo step this created "
        "(the user can reverse it with Ctrl+Z; a reparent caused by move/"
        "set_position rides in that SAME step). set_active_layer is the one "
        "action with no undo step — the active layer is session state, not a "
        "document change — and says so here."
    )
    x: float | None = Field(
        default=None,
        description="Resulting object centre X in scene cm. Reported by every "
        "action that leaves the object in place (create, move, set_position, "
        "resize, rotate, vertex writes, set_species, set_parent_bed); null for "
        "delete and layer-level actions.",
    )
    y: float | None = Field(
        default=None,
        description="Resulting object centre Y in scene cm (Y-up: a larger y is "
        "further north). Same actions as x; null for delete and layer-level "
        "actions.",
    )
    children_moved: int = Field(
        default=0,
        description="Contained plants moved along with this object, e.g. moving "
        "or absolutely positioning a bed carries its plants. Move/set_position "
        "only — always 0 for every other action. Note resize does NOT move a "
        "bed's plants: they stay where they are, but the bed's new geometry "
        "re-decides which plants it holds (a plant the bed no longer contains is "
        "unlinked in the same undo step, and its sun/3D base follows).",
    )
    bed_membership_changed: bool = Field(
        default=False,
        description="True if this call changed which bed the addressed PLANT "
        "belongs to. For move/set_position, that reparenting happened inside the "
        "SAME undo step as the move (the move command reconciles membership). "
        "For set_parent_bed it is always true and is the whole point of the "
        "call — still ONE undo step, since changing the link is the operation "
        "rather than a side effect of it. Always false for create (a new "
        "plant's link is established inside the single create step — see "
        "new_parent_bed_id), for resize/rotate of a plant, and for "
        "set_species. A resize or rotate of a BED can unlink or relink that "
        "bed's plants (issue #443) — that is reported by those plants' own "
        "state, never as this field on the bed's response.",
    )
    new_parent_bed_id: str | None = Field(
        default=None,
        description="The bed the plant now belongs to: for create, the bed it was "
        "placed inside (null if it landed outside every bed); for move/"
        "set_position, its new parent when bed_membership_changed is true; for "
        "set_parent_bed, the bed just linked. Null if it left a bed (including a "
        "set_parent_bed detach), is unchanged, or is not a plant.",
    )
    linked_items_deleted: int = Field(
        default=0,
        description="Other items deleted alongside this one because they were "
        "structurally linked to it — currently a HOUSE's roof ridge (delete only, "
        "always 0 for move/set_position).",
    )
    constraints_removed: int = Field(
        default=0,
        description="Geometric constraints removed because they referenced this "
        "object (delete only). Every geometry write except delete refuses a "
        "constrained object instead; get_geometry exposes the blocking records.",
    )
    # --- US-D2.2: resize / rotate -----------------------------------------
    width: float | None = Field(
        default=None,
        description="Resulting width in cm (resize only; null for a round object, "
        "which reports 'radius' instead, and for every other action).",
    )
    height: float | None = Field(
        default=None,
        description="Resulting height in cm (resize only; null for a round object "
        "and for every other action).",
    )
    radius: float | None = Field(
        default=None,
        description="Resulting radius in cm (resize of a round object only; null "
        "for rectangular objects and every other action).",
    )
    rotation_deg: float | None = Field(
        default=None,
        description="Resulting rotation in degrees, normalised to [0, 360) "
        "(rotate only; null for every other action). Positive angles turn the "
        "object COUNTER-CLOCKWISE on screen — e.g. an object pointing east "
        "points north after +90.",
    )
    # --- US-D2.6: low-level geometry escape hatches -----------------------
    vertex_index: int | None = Field(
        default=None,
        description="Affected or inserted vertex index for set_vertex/add_vertex; "
        "the removed index for delete_vertex. Null for every other action.",
    )
    vertex_x_cm: float | None = Field(
        default=None,
        description="Actual resulting scene-frame X coordinate of the affected "
        "vertex. A ROOF_RIDGE request may be projected onto its owning HOUSE "
        "boundary, so this is the applied result rather than the request echo.",
    )
    vertex_y_cm: float | None = Field(
        default=None,
        description="Actual resulting scene-frame Y coordinate of the affected vertex.",
    )
    vertex_count: int | None = Field(
        default=None,
        description="Vertex count after a polygon/polyline vertex write; null "
        "for every other action.",
    )
    # --- US-D2.3: species / parent bed ------------------------------------
    species_key: str | None = Field(
        default=None,
        description="The plant's resulting species (its scientific name, the "
        "canonical key used throughout the plan) after set_species; null when the "
        "species was cleared and for every other action.",
    )
    link_is_geometric: bool | None = Field(
        default=None,
        description="For set_parent_bed: whether the plant is also physically "
        "inside the bed it was linked to. False means the link is valid but the "
        "plant sits outside the bed's outline — deliberately allowed (the app's "
        "own Link action does the same), but worth telling the user about. It is "
        "the app's own link test, and since issue #443 it asks the SAME standing "
        "point the sun study and the 3D view use: the plant's stable geometric "
        "centre, which no warning badge, selection or spacing ring can move, so "
        "this answer and the containment half of the lift always agree. True "
        "does NOT by itself mean the plant is lifted: the parent must also be a "
        "visible soil container with a resolved height (a trellis, an in-ground "
        "bed, a hidden parent or a container without a height stands the plant "
        "on the ground even when this is true). Null for a detach and for every "
        "other action.",
    )
    # --- issue #338: arrange (stacking order) -------------------------------
    stack_index: int | None = Field(
        default=None,
        description="Resulting position after arrange (0-based, bottom→top, "
        "within the object's layer — same meaning as ObjectRef.stack_index); "
        "null for every other action.",
    )
    # --- US-D2.4: layers ------------------------------------------------------
    layer_id: str | None = Field(
        default=None,
        description="The layer this action addressed or moved things to: for "
        "set_object_layer, the object's new layer; for the layer-level actions "
        "(create_layer/rename_layer/delete_layer/set_active_layer/"
        "set_layer_property), the layer acted on (for create_layer, its newly "
        "assigned id). Null for every other action.",
    )
    objects_moved: int = Field(
        default=0,
        description="Objects that were moved to the replacement layer because "
        "their layer was deleted (delete_layer only, always 0 for every other "
        "action). Deleting a layer never deletes its objects — they survive on "
        "a sibling layer, inside the same single undo step.",
    )
    linked_items_created: int = Field(
        default=0,
        description="Extra items created alongside the requested object because "
        "they are structurally linked to it — currently a HOUSE's auto-created "
        "roof ridge (create only, always 0 for every other action). The whole "
        "group is still exactly ONE undo step.",
    )


class PlantRecipeResult(BaseModel):
    """Result of ``set_plant_recipe`` - its own model (ADR-084).

    A dedicated result keeps the action out of the published output schema of every
    unrelated write tool that returns ``WriteResult`` (#1040 senior review).
    """

    item_id: str = Field(description="Stable UUID of the plant whose recipe changed.")
    action: Literal["set_plant_recipe"] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="Stable English label of the ONE undo step the call pushed; the user "
        "reverses it with Ctrl+Z. When the custom-library mirror cannot be written the "
        "step is refused and nothing changes."
    )
    x: float = Field(description="Resulting plant centre X in scene cm.")
    y: float = Field(
        description="Resulting plant centre Y in scene cm (Y-up: a larger y is further "
        "north)."
    )


class MovedObject(BaseModel):
    """One object a geometry write changed, with its centre before and after (#825)."""

    item_id: str = Field(description="Stable UUID of the object.")
    old_x: float = Field(description="Centre X before the call, scene cm.")
    old_y: float = Field(description="Centre Y before the call, scene cm (Y-up).")
    new_x: float = Field(description="Centre X after the call, scene cm.")
    new_y: float = Field(description="Centre Y after the call, scene cm (Y-up).")


class EditWriteResult(WriteResult):
    """``WriteResult`` of a geometry write that can move constraint partners (#825).

    Returned by move_object, set_object_position, resize_object, rotate_object,
    set_vertex, add_vertex, delete_vertex and set_species: since #825 they accept a
    constrained object and move its partners as the app's own edit does, in the same
    undo step, so the result lists every object the call changed. Its own model, so the
    other write tools' published output schemas are unchanged.
    """

    moved_objects: list[MovedObject] = Field(
        default_factory=list,
        description="Every object the call changed, with its centre before and after: "
        "the object addressed, the plants a moved bed carried, and every constraint "
        "partner the solver moved or resized (an EQUAL partner of a resize keeps its "
        "centre). The whole list is the ONE undo step. Empty when nothing changed.",
    )


class HistoryResult(BaseModel):
    """Result of one global Agent API undo or redo operation.

    History is the same LIFO stack used by the GUI. A single call reverses or
    reapplies one command, so callers that need to reverse a multi-command
    operation must issue one call per command.
    """

    action: Literal["undo", "redo"] = Field(
        description="The history operation performed."
    )
    command_description: str = Field(
        description="Stable English description of the command reversed by undo "
        "or reapplied by redo (independent of the UI locale)."
    )
    can_undo: bool = Field(
        description="Whether another undo operation is available after this call."
    )
    can_redo: bool = Field(
        description="Whether another redo operation is available after this call."
    )


class HistoryState(BaseModel):
    """Read-only snapshot of the global undo/redo stack state (US-D2.7).

    Lets an agent assert the D2 undo contract — "one call = one undo step"
    and "refusals leave the stack untouched" — without reading the GUI's
    Edit menu. Read-only: never mutates the stack. The texts are stable
    English descriptions whatever the UI locale (ADR-084, #1112); the GUI's
    Edit menu keeps its translated labels.
    """

    undo_depth: int = Field(
        description="Number of commands currently on the undo stack."
    )
    redo_depth: int = Field(
        description="Number of commands currently on the redo stack."
    )
    next_undo_text: str | None = Field(
        default=None,
        description="Stable English description of the command the next undo "
        "would reverse (independent of the UI locale), or null if the undo "
        "stack is empty.",
    )
    next_redo_text: str | None = Field(
        default=None,
        description="Stable English description of the command the next redo "
        "would reapply (independent of the UI locale), or null if the redo "
        "stack is empty.",
    )


# --- US-D3.1: domain-intelligence tools ------------------------------------


class CompanionSuggestion(BaseModel):
    """One companion suggestion with ranking metadata (US-D3.1)."""

    species_key: str = Field(
        description="Canonical species key (lowercase common name). A stable "
        "machine key: it never changes with the UI language."
    )
    name: str = Field(
        description="DISPLAY STRING in the user's current UI language. Not part "
        "of the English API contract. Branch on `species_key`, never on `name`."
    )
    reasons: list[str] = Field(
        default_factory=list,
        description="Why this plant is suggested (e.g. 'beneficial to apple', "
        "'beneficial to chives').",
    )
    source: str = Field(
        description="Where the relationship data came from: 'bundled', 'custom', "
        "or 'permapeople'."
    )
    score: float = Field(
        description="Ranking score — higher is better. Computed from the number "
        "of beneficial edges to the query and to already-present bed members, "
        "minus antagonisms."
    )


class CompatibleSet(BaseModel):
    """A mutually compatible set of plants (US-D3.1).

    Computed via Bron–Kerbosch over the beneficial companion graph, with
    antagonist edges as hard exclusions. Each set is a maximal clique of
    mutually beneficial, non-antagonistic species.
    """

    members: list[str] = Field(
        description="Species keys in the set, sorted alphabetically."
    )
    size: int = Field(description="Number of plants in the set.")
    score: float = Field(
        description="Compatibility score — higher is better. Based on the "
        "number of beneficial edges within the set."
    )
    coverage: str = Field(
        description="Data coverage: 'full' if all members have bundled data, "
        "'bundled_only' if some members are from the provider, 'partial' if "
        "some members have no data at all."
    )
    covers: list[str] = Field(
        default_factory=list,
        description="Which of the bed's CURRENT plants this set already "
        "satisfies — the ranking key for a bed-scoped search, and the reason "
        "this set is offered. Empty for a plain candidate search.",
    )
    covers_all: bool = Field(
        default=False,
        description="True when this set keeps every plant currently in the bed. "
        "False for a plain candidate search.",
    )


class PlacementCheck(BaseModel):
    """Result of checking whether a species is well-placed in a bed (US-D3.1).

    Reuses the existing diagnostics logic — never a second implementation.
    """

    species_key: str = Field(description="The species that was checked.")
    bed_id: str = Field(description="The bed that was checked.")
    antagonists_present: list[str] = Field(
        default_factory=list,
        description="Species keys of antagonistic plants already in the bed."
    )
    companions_present: list[str] = Field(
        default_factory=list,
        description="Species keys of beneficial companions already in the bed."
    )
    spacing_ok: bool | None = Field(
        default=None,
        description="True if the species' spacing requirements can be met, "
        "False if not, or None if not yet checked (spacing diagnostics "
        "are available via get_diagnostics)."
    )
    soil_ok: bool | None = Field(
        default=None,
        description="True if the bed's soil/pH matches the species' "
        "requirements, False if not, or None if not yet checked (soil "
        "diagnostics are available via get_diagnostics)."
    )
    overall: str = Field(
        description="'good' if companions present and no antagonists, 'neutral' "
        "if the bed has plants but none relate to this species, 'critical' if "
        "an antagonist is present, 'unknown_bed' if bed_id does not resolve to "
        "a real bed, or 'unknown' if the bed's contents could not be read."
    )


# --- US-D3.2: succession tools ----------------------------------------------


class SeasonSegment(BaseModel):
    """One frost-relative (or month-fallback) growing segment of a year."""

    segment: str = Field(
        description="Segment key: 'early_spring', 'late_spring', 'summer' or "
        "'fall'. These four are the codebase's own vocabulary (SEASON_SEGMENTS)."
    )
    start_date: str = Field(description="Inclusive start date, ISO 'YYYY-MM-DD'.")
    end_date: str = Field(description="Inclusive end date, ISO 'YYYY-MM-DD'.")


class SuccessionEntryView(BaseModel):
    """One planned crop slot in a bed's succession plan."""

    id: str = Field(description="Stable entry id (the plan's own UUID).")
    species_key: str = Field(
        description="Canonical species key (ADR-016) — the machine contract. "
        "May be empty when the slot was entered as free text."
    )
    common_name: str = Field(description="Display name for the crop.")
    scientific_name: str = Field(
        default="", description="Scientific name, when known."
    )
    start_date: str = Field(description="Start date, ISO 'YYYY-MM-DD'.")
    end_date: str = Field(description="End date, ISO 'YYYY-MM-DD'.")
    notes: str = Field(default="", description="Free-text notes, if any.")
    season: str | None = Field(
        default=None,
        description="The season segment containing start_date, or null when the "
        "slot falls outside every segment.",
    )


class SuccessionPlanView(BaseModel):
    """A bed's succession plan for one year, plus what is in it right now."""

    bed_id: str = Field(description="The bed this plan belongs to.")
    year: int = Field(description="The year this answer describes.")
    plan_year: int | None = Field(
        default=None,
        description="The year the bed actually HAS a plan for, when that differs "
        "from `year`. Set only on a year mismatch: the bed holds a plan, but not "
        "for the year you asked about, so `has_plan` is false for that year.",
    )
    has_plan: bool = Field(
        description="False when the bed has NO plan at all. The entries list is "
        "then empty and this flag is what distinguishes 'no plan' from 'an empty "
        "plan'."
    )
    entries: list[SuccessionEntryView] = Field(
        default_factory=list,
        description="Entries sorted ascending by start_date."
    )
    current_entry: SuccessionEntryView | None = Field(
        default=None,
        description="The entry whose date range contains the reference date, or "
        "null when the bed is between slots."
    )
    next_entry: SuccessionEntryView | None = Field(
        default=None,
        description="The first entry starting after the reference date, or null."
    )
    segments: list[SeasonSegment] = Field(
        default_factory=list,
        description="The season segments for this plan's year, so an agent can "
        "reason in seasons rather than raw dates."
    )
    segments_are_fallback: bool = Field(
        default=False,
        description="True when the plan has no geo-location, so `segments` are "
        "approximate calendar-month boundaries rather than computed from frost "
        "dates. Always check this before treating a segment date as authoritative."
    )
    coverage: str = Field(
        description="Data coverage: 'full' with frost-derived segments, or "
        "'no_frost_dates' when the plan has no location and the segments are "
        "month-based approximations."
    )
    reference_date: str = Field(
        description="The ISO date current_entry/next_entry were evaluated "
        "against, so a caller can reproduce the answer."
    )


class SuccessionGap(BaseModel):
    """An uncovered date range inside one season segment."""

    segment: str = Field(description="Season segment key this gap sits in.")
    start_date: str = Field(description="Inclusive start date, ISO.")
    end_date: str = Field(description="Inclusive end date, ISO.")
    days: int = Field(description="Length of the gap in days, inclusive of both ends.")


class SuccessionSuggestion(BaseModel):
    """A ranked candidate crop for a succession gap."""

    species_key: str = Field(
        description="Canonical species key (ADR-016) — the machine contract."
    )
    name: str = Field(description="Display name.")
    family: str = Field(
        default="",
        description="Botanical family, used for the crop-rotation check. Empty "
        "when the species record carries no family, in which case no rotation "
        "exclusion can be made for it.",
    )
    days_to_maturity: int | None = Field(
        default=None,
        description="Days to maturity from the species record, or null when "
        "unknown. Null means the window fit could not be checked, NOT that it "
        "fits.",
    )
    fits_window: bool = Field(
        description="True when days_to_maturity is known and fits inside the "
        "gap. False when it is known not to fit, or when it is unknown — an "
        "unknown maturity is reported as not-confirmed rather than assumed."
    )
    reasons: list[str] = Field(
        default_factory=list,
        description="Short English explanations of the ranking. NOT localised: "
        "MCP tool output is an English API contract (ADR-033), so this text "
        "is a convenience for a human reading the result and must not be "
        "parsed. Branch on the machine fields instead."
    )
    source: str = Field(
        description="Where the species record came from: 'bundled' or 'unknown'."
    )


# --- US-D3.3: calendar & task tools (issue #332) ------------------------------


class TaskView(BaseModel):
    """One task from the generator, plus its render-time urgency and status.

    The two-field split below is the D3 localisation decision (ADR-034
    addendum), and it is identical for every D3 tool:

    * ``task_id``, ``task_type`` and ``source`` are **stable English machine
      keys** and part of the API contract. Branch on these.
    * ``title`` and ``notes`` are **display strings in the user's current UI
      language** and explicitly NOT part of the English contract.
    """

    task_id: str = Field(
        description="Stable task id. Pass it back to edit_manual_task / "
        "delete_manual_task. Stable across calls for the same generated task."
    )
    source: str = Field(
        description="Where the task came from: 'calendar', 'propagation', "
        "'succession', 'soil', 'frost' or 'manual'. "
        "A stable English machine key. The soil source includes both "
        "amendment and mismatch tasks; task_type distinguishes them."
    )
    task_type: str = Field(
        description="Stable English task-type key (the kind of work, e.g. "
        "'sow_indoors'). This is the machine contract — branch on it, never "
        "on `title`."
    )
    title: str = Field(
        description="DISPLAY STRING in the user's current UI language. Not part "
        "of the English API contract; do not parse it. Use `task_type` instead."
    )
    notes: str = Field(default="", description="Display string, same rule as `title`.")
    start_date: str = Field(description="Inclusive start date, ISO 'YYYY-MM-DD'.")
    end_date: str = Field(description="Inclusive end date, ISO 'YYYY-MM-DD'.")
    bed_id: str | None = Field(
        default=None, description="Linked bed UUID, or null when not bed-specific."
    )
    species_key: str = Field(
        default="", description="Canonical species key (ADR-016), or empty."
    )
    item_ids: list[str] = Field(
        default_factory=list, description="Canvas object ids this task refers to."
    )
    urgency: str | None = Field(
        default=None,
        description="Render-time bucket from `classify_urgency`: 'today', "
        "'overdue', 'this_week', 'upcoming', or null when not actionable. "
        "Computed from the dates and 'today', never stored on the task.",
    )
    status: str = Field(
        description="Effective status from the shared task-status store: 'open', "
        "'done', 'snoozed', 'dismissed' or 'archived'."
    )
    done_date: str | None = Field(
        default=None, description="ISO date the task was marked done, or null."
    )
    snooze_until: str | None = Field(
        default=None, description="ISO date the snooze ends, or null."
    )
    dismissible: bool = Field(
        default=False, description="Whether the GUI offers a dismiss action."
    )


class TaskCalendarBucket(BaseModel):
    """One month's task counts, broken down by source and urgency."""

    month: str = Field(description="Month key, ISO 'YYYY-MM'.")
    total: int = Field(
        default=0,
        description="Tasks whose window overlaps this month.",  # i18n-source: API contract
    )
    by_source: dict[str, int] = Field(
        default_factory=dict, description="Count per stable `source` key."
    )
    by_urgency: dict[str, int] = Field(
        default_factory=dict,
        description="Count per urgency bucket; a task with no urgency is "
        "counted under 'none'.",
    )
    actionable: int = Field(
        default=0,
        description="Tasks whose urgency is not null — the ones worth reading.",
    )


class TaskCalendarView(BaseModel):
    """Month-bucketed overview of the task calendar."""

    year: int = Field(description="The year this overview covers.")
    today: str = Field(
        description="The reference date used for urgency, ISO 'YYYY-MM-DD'."
    )
    coverage: str = Field(
        description="What the answer is based on: 'full' when a frost date is "
        "known, or 'no_frost_dates' when the plan has no geo-location. The "
        "latter still returns every non-calendar task; it never means 'nothing "
        "to do'."
    )
    total: int = Field(description="Total tasks across all months.")
    months: list[TaskCalendarBucket] = Field(
        default_factory=list,
        description="Only months with at least one task, ascending.",
    )


class LayerOrderResult(BaseModel):
    """Result of ``reorder_layers`` (#813): the stacking order the plan now has.

    Its own model rather than a ``WriteResult`` action, so the shared write result's
    schema (and every other write tool's published output schema) stays unchanged.
    """

    action: Literal["reorder_layers"] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the reorder."
    )
    layer_ids: list[str] = Field(
        description="Every layer's id in the new order, bottom to top (list_layers "
        "lists them top first)."
    )


class ObjectsLayerResult(BaseModel):
    """Result of ``set_objects_layer`` (#826): several objects moved onto one layer.

    Its own model rather than a ``WriteResult`` or ``ObjectsWriteResult`` action, so no
    other write tool's published output schema changes.
    """

    action: Literal["set_objects_layer"] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the whole move, "
        "every object together."
    )
    item_ids: list[str] = Field(description="The objects named, in the order passed.")
    changed_item_ids: list[str] = Field(
        description="The objects that changed layer; one already on the target layer "
        "is left out."
    )
    layer_id: str = Field(description="The target layer's id.")


class ObjectsWriteResult(BaseModel):
    """Result of a write tool that acts on SEVERAL objects at once (#817).

    The seven selection tools (``delete_objects``, ``move_objects``, ``group_objects``,
    ``ungroup_objects``, ``align_objects``, ``distribute_objects``, ``arrange_objects``)
    return it. Its own model rather than ``WriteResult`` actions, so the shared write
    result's schema (and every other write tool's published output schema) stays
    unchanged; a field that does not apply to a tool keeps its zero or null default.
    """

    action: Literal[
        "delete_objects",
        "move_objects",
        "group_objects",
        "ungroup_objects",
        "align_objects",
        "distribute_objects",
        "arrange_objects",
    ] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="Stable English label of what one undo (Ctrl+Z, or the undo "
        "tool) reverses: the whole call, every object together."
    )
    item_ids: list[str] = Field(
        description="The objects acted on. For ungroup_objects, the members the groups "
        "released (the group ids are gone); for every other tool, the ids that were "
        "passed in."
    )
    created_ids: list[str] = Field(
        default_factory=list,
        description="Ids of objects the call created: group_objects returns the new "
        "group's id here. Empty for every other tool.",
    )
    deleted_count: int = Field(
        default=0,
        description="delete_objects: how many objects were removed in all, counting the "
        "ones it took along (contained plants when contained_plants='delete', a "
        "house's linked roof ridge). 0 for every other tool.",
    )
    children_moved: int = Field(
        default=0,
        description="move_objects: how many EXTRA objects moved with the ones asked for "
        "(the plants a moved bed, container or trellis carries). 0 for every other tool.",
    )
    constraints_removed: int = Field(
        default=0,
        description="delete_objects: how many geometric constraints were removed because "
        "they referenced a deleted object (restored by the same undo). 0 otherwise.",
    )
    layer_id: str | None = Field(
        default=None,
        description="The layer the result ended on: group_objects moves every member onto "
        "the new group's layer (the first member's) and returns it here; ungroup_objects "
        "returns the layer the freed members were put on when all the groups shared it. "
        "Null for the other tools.",
    )



class ObjectsMoveResult(ObjectsWriteResult):
    """``ObjectsWriteResult`` of move_objects, with every object it moved (#825)."""

    moved_objects: list[MovedObject] = Field(
        default_factory=list,
        description="Every object the call moved, with its centre before and after: "
        "the objects asked for, the plants their beds carried and every constraint "
        "partner the solver moved. The whole list is the ONE undo step.",
    )

class ObjectProperty(BaseModel):
    """One property of one object, from the object property table (#816)."""

    key: str = Field(description="The property's key, as set_object_properties takes it.")
    type: Literal["text", "bool", "number", "integer", "color", "choice"] = Field(
        description="How the value is written: text, true/false, a number, a whole "
        "number, a colour '#RRGGBB' or '#RRGGBBAA', or one of 'choices'."
    )
    value: Any = Field(description="The current value, in the form 'type' names.")
    description: str = Field(description="What the property means, and its unit.")
    minimum: float | None = Field(
        default=None, description="The least allowed number (number and integer only)."
    )
    maximum: float | None = Field(
        default=None, description="The greatest allowed number (number and integer only)."
    )
    exclusive_minimum: bool = Field(
        default=False, description="True when the minimum itself is not allowed."
    )
    choices: list[str | None] | None = Field(
        default=None, description="The allowed values of a 'choice' property."
    )
    nullable: bool = Field(
        default=False,
        description="True when null is allowed; it means automatic (or not set).",
    )


class ObjectProperties(BaseModel):
    """Every property one object has, and the types it can be changed to (#816)."""

    item_id: str = Field(description="The object's stable UUID.")
    object_type: str = Field(description="The object's current type.")
    properties: list[ObjectProperty] = Field(
        description="Every property the object has, in the Properties panel's order."
    )
    object_types: list[str] = Field(
        description="The types change_object_type accepts for this object (empty when "
        "its type cannot be changed)."
    )


class PropertyWriteResult(BaseModel):
    """Result of set_object_properties, change_object_type or set_plant_details (#816).

    Its own model rather than a ``WriteResult`` action, so the shared write result's
    schema (and every other write tool's published output schema) stays unchanged.
    """

    action: Literal["set_object_properties", "change_object_type", "set_plant_details"] = (
        Field(description="The mutation performed.")
    )
    undo_description: str = Field(
        description="Stable English label of this undo step, named after the call's "
        "first change (e.g. 'Change name'; independent of the UI locale). One undo "
        "(Ctrl+Z, or the undo tool) still reverses the whole call."
    )
    item_ids: list[str] = Field(description="Every object the call named.")
    changed_item_ids: list[str] = Field(
        description="The objects the call changed; an object that already had the "
        "values is left out."
    )


class TypeChangeResult(PropertyWriteResult):
    """Result of change_object_type (#816, #1135): the change and its re-linked plants.

    A subclass rather than a field on ``PropertyWriteResult``, so
    set_object_properties' and set_plant_details' published output schemas stay
    unchanged (as ``EditWriteResult`` and ``ObjectsMoveResult`` do).
    """

    relinked_plant_ids: list[str] = Field(
        default_factory=list,
        description="The plants whose bed link this call changed because the object "
        "became a plant-parent or stopped being one, in the SAME one undo step. A "
        "plant may also be in item_ids/changed_item_ids when the same call changed "
        "its own type; empty when no link changed.",
    )


class ApplyCustomSpeciesResult(BaseModel):
    """Result of apply_custom_species (#1168)."""

    action: Literal["apply_custom_species"] = Field(description="The mutation performed.")
    item_id: str = Field(description="The plant that got the species.")
    plant_id: str = Field(description="The custom-plant library record that was applied.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the whole "
        "assignment. The plant keeps its id, records and links."
    )
    changed_fields: list[str] = Field(
        description="The editable species fields whose value really changed."
    )
    radius_cm: float | None = Field(
        description="The plant's footprint radius after the change, in cm."
    )
    max_spread_cm: float | None = Field(
        description="The species' maximum spread now recorded, in cm (null when unset)."
    )
    scientific_name: str = Field(description="The species now assigned.")
    common_name: str = Field(description="Its common name, from the custom plant.")
    source: str = Field(description="The record's source (always 'custom').")
    x: float = Field(description="The plant's centre x after the change, scene cm.")
    y: float = Field(
        description="The plant's centre y after the change, scene cm (a larger y is north)."
    )


class PlantDetails(BaseModel):
    """One plant's details, as the Plant Details panel shows them (#816)."""

    item_id: str = Field(description="The plant's stable UUID.")
    instance: dict[str, Any] = Field(
        description="This plant's own fields: variety_cultivar, current_height_cm, "
        "current_spread_cm, target_height_cm, target_spread_cm (cm), "
        "size_observations (chronological [{date, height_cm?, spread_cm?}]), "
        "notes, custom_fields (text to text) and seed_packet_id. null = not set."
    )
    dates: dict[str, str | None] = Field(
        description="planting_date and removal_date, ISO 'YYYY-MM-DD'; null = not set."
    )
    traits: dict[str, Any] = Field(
        description="permaculture_layer (one value) and functions (a list), stored "
        "on this plant's copy of its species data."
    )
    species: dict[str, Any] = Field(
        description="This plant's copy of its species data, read only here; change "
        "the species itself with set_species."
    )
    recipe: dict[str, Any] | None = Field(
        default=None,
        description="The 3D recipe, as the Properties panel's 3D Recipe section shows it: "
        "'specimen' (this plant's own override, null = none), 'species' (the species "
        "layer's override, null = none) and 'effective' (what the 3D view builds: "
        "archetype, palette, basal_stems, fork_height_share, lean_azimuth_deg, "
        "lean_strength, and structure_fields_used - false when the archetype ignores "
        "the stem, fork and lean fields). Write it with set_plant_recipe. null for a "
        "plant kind with no recipe.",
    )


class ManualTaskResult(BaseModel):
    """Outcome of a manual-task write."""

    task_id: str = Field(description="Id of the manual task written.")
    title: str = Field(description="The stored title, echoed back.")
    date: str = Field(
        description="Stored due date, ISO 'YYYY-MM-DD'. Empty string = undated."
    )
    deleted: bool = Field(
        default=False, description="True when this call removed the task."
    )


class TaskListView(BaseModel):
    """A filtered task list plus the coverage marker that explains its edges.

    A wrapper rather than a bare list, for one reason: the coverage marker has
    to survive. A plan with no geo-location has no frost dates, so the calendar
    generator returns nothing — and a bare ``[]`` from `get_tasks` would read as
    "nothing to do" when in fact the engine never got the dates it needs.
    """

    today: str = Field(
        description="The reference date urgency was computed against, ISO "
        "'YYYY-MM-DD'. The same input always yields the same answer."
    )
    from_date: str = Field(description="Window start actually applied, ISO.")
    to_date: str = Field(description="Window end actually applied, ISO.")
    coverage: str = Field(
        description="What the answer is based on: 'full' when a frost date is "
        "known, or 'no_frost_dates' when the plan has no geo-location. The "
        "latter still returns every non-calendar task (manual, succession, "
        "soil, frost) — it never means 'nothing to do'."
    )
    total: int = Field(description="Number of tasks in `tasks` after filtering.")
    tasks: list[TaskView] = Field(
        default_factory=list,
        description="Tasks whose window overlaps the date filter, ascending by "  # i18n-source: API contract
        "start_date then task_id for a deterministic order.",
    )


# --- US-D3.4: soil amendment tools (issue #333) -------------------------------


class SoilReading(BaseModel):
    """One nutrient's kit-scale level and its derived health rating."""

    level: int | None = Field(
        default=None,
        description="Rapitest kit level as recorded (integer). Null = not tested.",
    )
    health_level: str | None = Field(
        default=None,
        description="Derived rating for 'n', 'p' and 'k' only: 'unknown', "
        "'good', 'fair' or 'poor', straight from `SoilService.health_level`. "
        "NULL for 'ca', 'mg' and 's': the engine reads those secondaries when "
        "computing amendments but defines no health rating for them, and asking "
        "it for one returns the OVERALL rating instead. Null here means 'no "
        "rating exists', which is different from 'unknown', which means the "
        "nutrient was not tested.",
    )


class SoilStatus(BaseModel):
    """One bed's effective soil record and everything derived from it."""

    bed_id: str = Field(
        description="The bed, or the literal 'global' for the plan-wide default."
    )
    bed_name: str = Field(default="", description="Display label for the bed.")
    record_source: str = Field(
        description="Which record answered: 'bed' (its own latest), 'global' "
        "(the plan-wide default's latest), or 'none'. The effective-record "
        "hierarchy is invisible otherwise, so an agent would mis-attribute a "
        "reading to the bed that never had one."
    )
    coverage: str = Field(
        description="'ok' when a record answered, or 'no_soil_test' when neither "
        "the bed nor the plan has one. 'no_soil_test' is never an empty object "
        "that reads as 'soil is fine'."
    )
    test_date: str = Field(
        default="", description="ISO date of the record, or empty when none."
    )
    ph: float | None = Field(default=None, description="Recorded pH, or null.")
    ph_health_level: str = Field(
        description="Derived pH rating, or 'unknown' when no pH was recorded."
    )
    overall_health_level: str = Field(
        description="Worst non-unknown level across pH and N/P/K — the engine's "
        "own 'overall', which does NOT consider the Ca/Mg/S secondaries. "
        "'unknown' when all four are unknown."
    )
    is_test_overdue: bool = Field(
        description="Whether the seasonal check says this test is overdue."
    )
    levels: dict[str, SoilReading] = Field(
        default_factory=dict,
        description="Per-nutrient reading keyed by the stable nutrient key: "
        "'n', 'p', 'k', 'ca', 'mg', 's'.",
    )


class SoilStatusListView(BaseModel):
    """Effective soil readings for the requested bed or every soil-capable bed."""

    beds: list[SoilStatus] = Field(
        description="Per-bed readings, sorted by bed UUID. Each bed carries its "
        "own record_source and coverage; an empty list means there are no beds.",
    )


class AmendmentRecommendationView(BaseModel):
    """One amendment recommendation, as the engine produced it."""

    amendment_id: str = Field(
        description="Stable English amendment key (`Amendment.id`). Branch on "
        "this; it never changes with the UI language."
    )
    display_name: str = Field(
        description="DISPLAY STRING in the user's current UI language. Not part "
        "of the English API contract; do not parse it."
    )
    quantity_g: float = Field(description="Amount in grams for this bed.")
    target_kind: str = Field(
        description="What the amendment acts on: 'ph', 'n', 'p', 'k', 'ca', "
        "'mg', 's' or 'structure'. A stable English key."
    )
    current_value: float = Field(
        description="Numeric current value (pH, or the kit level)."
    )
    target_value: float = Field(
        description="Numeric target value (pH, or the kit level)."
    )
    fixes: list[str] = Field(
        default_factory=list,
        description="Stable English fix codes this amendment addresses "
        "(`Amendment.fixes`).",
    )
    credits: list[str] = Field(
        default_factory=list,
        description="Secondary nutrients this amendment also moves, as "
        "'kind:current->target' strings, exactly as the engine formats them.",
    )
    structural_fix: str = Field(
        default="", description="Structural fix code, or empty when not one."
    )
    release_speed: str = Field(
        default="", description="Release speed: 'fast', 'medium' or 'slow'."
    )
    organic: bool = Field(default=True, description="Whether the amendment is organic.")


class SoilMismatchView(BaseModel):
    """One plant that disagrees with its bed's soil."""

    species_key: str = Field(
        description="Canonical species key (ADR-016) — the machine contract."
    )
    common_name: str = Field(default="", description="Display name.")
    reason_codes: list[str] = Field(
        default_factory=list,
        description="Stable English reason keys — 'ph_low', 'ph_high', "
        "'n_high_demand', 'p_high_demand', 'k_high_demand'. Branch on these."
    )
    reasons: list[str] = Field(
        default_factory=list,
        description="DISPLAY STRINGS in the user's current UI language, paired "
        "positionally with `reason_codes`. Not part of the English contract."
    )


class AmendmentPlanView(BaseModel):
    """Amendment recommendations plus the coverage marker that explains them."""

    bed_id: str = Field(
        description="The bed, or the literal 'global' for the plan-wide default."
    )
    coverage: str = Field(
        description="'ok' when a soil record answered, or 'no_soil_test' when "
        "neither the bed nor the plan has one. An empty `recommendations` with "
        "'no_soil_test' means 'untested', never 'nothing to fix'."
    )
    today: str = Field(
        description="Reference date used for the overdue check, ISO 'YYYY-MM-DD'."
    )
    total: int = Field(description="Number of recommendations returned.")
    recommendations: list[AmendmentRecommendationView] = Field(
        default_factory=list,
        description="Recommendations in the engine's own order.",
    )


class SoilMismatchListView(BaseModel):
    """Plant/soil disagreements plus the coverage marker that explains them."""

    bed_id: str | None = Field(
        default=None,
        description="The bed, or null when every soil-capable bed was checked.",
    )
    coverage: str = Field(
        description="'ok' when a soil record answered, 'no_soil_test' when "
        "neither the bed nor the plan has one, or 'no_beds' when the plan has no "
        "soil-capable bed to check."
    )
    today: str = Field(description="Reference date, ISO 'YYYY-MM-DD'.")
    total: int = Field(description="Number of disagreeing plants returned.")
    mismatches: list[SoilMismatchView] = Field(
        default_factory=list,
        description="Plants that disagree with their bed's soil, sorted by "
        "species_key for a deterministic order.",
    )


class SoilMismatchBedsView(BaseModel):
    """Soil disagreements grouped by bed, preserving each bed's coverage."""

    coverage: str = Field(
        description="'no_beds' when no bed was checked, 'no_soil_test' when all "
        "are untested, 'partial_soil_tests' when some are untested, or 'ok' "
        "when every bed has an effective test. Never a soil-health rating.",
    )
    today: str = Field(description="Reference date, ISO 'YYYY-MM-DD'.")
    beds: dict[str, SoilMismatchListView] = Field(
        description="Per-bed results keyed by bed UUID; each carries its own "
        "coverage, total and mismatches. Sorted by bed UUID.",
    )


class ClipboardResult(BaseModel):
    """Result of ``copy_objects`` and ``cut_objects`` (#832): what the clipboard now holds."""

    action: Literal["copy_objects", "cut_objects"] = Field(description="The action performed.")
    stored: int = Field(
        description="How many top-level objects the clipboard holds now. The plants of a "
        "copied bed travel with it and are counted in it, not separately."
    )
    dropped: int = Field(
        description="How many of the asked-for objects (or the plants that travel with a bed) "
        "were left out because their kind cannot be copied."
    )
    undo_description: str | None = Field(
        description="What one undo reverses: the delete of a cut. Null for copy_objects, "
        "which changes nothing in the plan and is not an undo step."
    )


class CopiesResult(BaseModel):
    """Result of a tool that adds new objects: paste, duplicate, an array, a mirror (#832)."""

    action: Literal[
        "paste_objects",
        "duplicate_objects",
        "create_linear_array",
        "create_grid_array",
        "create_circular_array",
        "create_array_along_path",
        "mirror_objects",
    ] = Field(description="The action performed.")
    item_ids: list[str] = Field(
        description="The ids of the NEW objects, in the order they were made (a mirror in "
        "Move mode reports the originals' ids, which the reflected objects keep). A roof "
        "ridge built beside a copied house is not listed."
    )
    count: int = Field(description="How many objects item_ids holds.")
    undo_description: str = Field(description="What one undo reverses: the whole call.")
    constraints_added: int = Field(
        default=0,
        description="Distance constraints created between the copies (arrays with "
        "create_constraints only).",
    )
    skipped: int = Field(
        default=0,
        description="Objects left out because their kind cannot be mirrored (mirror_objects "
        "refuses them instead; this is for the GUI's skip-and-report mode and stays 0 here).",
    )


class BooleanResult(BaseModel):
    """Result of ``boolean_objects`` (#832): the one polygon that replaced the inputs."""

    action: Literal["boolean_objects"] = Field(description="The action performed.")
    operation: str = Field(description="'union', 'intersect' or 'subtract'.")
    item_id: str = Field(description="The id of the new polygon.")
    removed_item_ids: list[str] = Field(
        description="The ids of the objects that were combined and are gone (undo brings "
        "them back)."
    )
    vertex_count: int = Field(description="How many vertices the new polygon has.")
    undo_description: str = Field(description="What one undo reverses: the whole call.")


class ReplaceSpeciesResult(BaseModel):
    """Result of ``replace_species`` (#832)."""

    action: Literal["replace_species"] = Field(description="The action performed.")
    species_key: str = Field(description="The species the plants now have (its scientific name).")
    item_ids: list[str] = Field(description="The plants that were changed.")
    skipped_item_ids: list[str] = Field(
        description="Plants that already had that species and were left alone."
    )
    undo_description: str = Field(description="What one undo reverses: the whole call.")


class ObjectAnchor(BaseModel):
    """One anchor of an object, addressable by constraint tools (#819)."""

    anchor_type: str = Field(
        description="CENTER, EDGE_TOP, EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, CORNER or "
        "ENDPOINT. A polygon's or polyline's edge kind follows the edge's CURRENT "
        "direction and changes when the shape is edited: name such an edge by its "
        "anchor_index."
    )
    anchor_index: int = Field(
        description="Distinguishes anchors of one kind: the corner, endpoint or edge "
        "number (0 for the single CENTER and a rectangle's or circle's edges)."
    )
    x: float = Field(description="Scene X in centimetres (east is positive).")
    y: float = Field(description="Scene Y in centimetres (NORTH is positive, CAD Y-up).")
    compass: str | None = Field(
        default=None,
        description="Direction of the anchor from the object's centre, measured in "
        "the plan ('north', 'south-west', ...); null for the centre itself.",
    )


class AnchorListResult(BaseModel):
    """Result of ``list_anchors`` (#819)."""

    item_id: str = Field(description="The object the anchors belong to.")
    anchors: list[ObjectAnchor] = Field(
        description="Every anchor of the object, in the order the app computes them. "
        "Empty for an object constraints cannot address (only FIXED takes it). An "
        "arc can be locked, but a constraint cannot attach to its anchors (they serve "
        "snapping and coordinate reads): the app's constraint tools skip curves and "
        "add_constraint refuses one with that reason."
    )


class ListedConstraint(GeometryConstraint):
    """One constraint of the plan with its current state (#819)."""

    satisfied: bool = Field(
        description="Whether the relation holds now, by the Constraints panel's own "
        "test (1 cm for lengths, 0.1 cm for coincidence and incidence, 0.5 degrees "
        "for angles; a FIXED lock always counts as satisfied)."
    )


class ConstraintListResult(BaseModel):
    """Result of ``list_constraints`` (#819)."""

    constraints: list[ListedConstraint] = Field(
        description="The constraints in the plan's saved order (oldest first)."
    )


class ConstraintAddResult(BaseModel):
    """Result of ``add_constraint`` (#819)."""

    action: Literal["add_constraint"] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="What one undo reverses: the new constraint, the moves it made "
        "and any constraints it replaced, together."
    )
    constraint_id: str = Field(description="The new constraint's id.")
    constraint_type: str = Field(description="The type created (a polygon's "
                                 "PERPENDICULAR edge pair becomes ANGLE 90).")
    anchor_a: GeometryAnchor = Field(description="The anchor actually bound as a.")
    anchor_b: GeometryAnchor = Field(description="The anchor actually bound as b.")
    anchor_c: GeometryAnchor | None = Field(
        default=None, description="The anchor actually bound as c, if any."
    )
    value: float = Field(
        description="The stored target: centimetres or degrees, the symmetry axis "
        "coordinate, the circle radius, an EQUAL size or a rotation, by type."
    )
    moved_item_ids: list[str] = Field(
        description="Objects the constraint moved, turned, resized or deformed."
    )
    removed_constraint_ids: list[str] = Field(
        description="Constraints removed because replace_conflicting was true."
    )


class ConstraintEditResult(BaseModel):
    """Result of ``edit_constraint_value`` (#819)."""

    action: Literal["edit_constraint_value"] = Field(description="The mutation performed.")
    undo_description: str = Field(description="What one undo reverses: the edit and its moves.")
    constraint_id: str = Field(description="The edited constraint.")
    constraint_type: str = Field(description="Its type.")
    value: float = Field(description="The new target in centimetres.")
    moved_item_ids: list[str] = Field(description="Objects the solver moved.")


class ConstraintRemoveResult(BaseModel):
    """Result of ``remove_constraints`` (#819)."""

    action: Literal["remove_constraints"] = Field(description="The mutation performed.")
    undo_description: str = Field(description="What one undo reverses: every removal.")
    removed_constraint_ids: list[str] = Field(description="The constraints removed.")


class PositionLockResult(BaseModel):
    """Result of ``lock_object_position`` and ``unlock_object_position`` (#819)."""

    action: Literal["lock_object_position", "unlock_object_position"] = Field(
        description="The mutation performed."
    )
    undo_description: str = Field(description="What one undo reverses.")
    item_id: str = Field(description="The object locked or unlocked.")
    constraint_id: str = Field(
        description="The FIXED constraint that was added (lock) or removed (unlock)."
    )


class PlantGridResult(BaseModel):
    """Result of create_plant_grid (#826)."""

    action: str = Field(description="Always 'create_plant_grid'.")
    undo_description: str = Field(description="What one undo reverses: the whole grid.")
    item_ids: list[str] = Field(
        description="The new plants, row by row from the grid's south-west corner (before "
        "its turn), west to east within a row."
    )
    group_id: str | None = Field(
        description="The group that holds them when group was true; else null."
    )
    species_key: str | None = Field(description="The species' catalogue key.")
    species_name: str = Field(description="The species' common (or scientific) name.")
    parent_bed_ids: list[str | None] = Field(
        description="For each plant, in item_ids order, the bed it was linked to (the "
        "smallest bed holding its centre), or null."
    )
