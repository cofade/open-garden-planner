"""Agent API tools: objects (list, get, spatial queries, site measurements, heights, create,
move, delete, arrange)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

import anyio
from pydantic import Field

from open_garden_planner.core.agent import queries, site_queries
from open_garden_planner.core.agent.schema import (
    AreaMeasurement,
    Clearance,
    EditWriteResult,
    LengthMeasurement,
    Measurement,
    ObjectDetail,
    ObjectHeight,
    ObjectHeightRow,
    ObjectRef,
    PathMeasurement,
    PointMeasurement,
    PointToObject,
    SiteExtents,
    WriteResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar

# ``float | None = None`` cannot distinguish an omitted optional argument from
# an explicit JSON ``null``.  Some JSON stacks normalize non-finite numbers
# (Infinity/NaN) to null before Pydantic sees them; treating that as “use the
# default” would turn a hostile offset into a valid callout.  A private,
# JSON-serializable sentinel preserves omission while allowing the create
# handler to reject explicit null before it reaches the provider.  The public
# schema therefore exposes a number (not null) and hides the internal default.
_UNSET_OFFSET: Any = "__open_garden_planner_omitted_offset__"


def _hide_schema_default(schema: dict[str, Any]) -> None:
    """Keep an omission sentinel out of the published MCP input schema."""
    schema.pop("default", None)


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the object tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_objects(
        type: str | None = None,
        layer: str | None = None,
        parent: str | None = None,
        raw: bool = False,
    ) -> list[dict[str, Any]] | list[ObjectRef]:
        """List the plan's top-level objects, newest filters applied.

        Objects are listed bottom→top as drawn — the same order
        ObjectRef.stack_index is computed from: first the ground surfaces
        without a height (lawns, paths, terraces, driveways, ponds, in-ground
        beds) of every layer, then everything else; each part in layer order,
        then position within the layer. The ground surfaces lie under every
        other object and under the sun study's shadows. (get_diagnostics is
        NOT in this order.)

        Args:
            type: Optional filter — an ObjectType name ('TREE', 'RAISED_BED'), a
                category ('bed', 'plant', 'shape'), or a geometry kind ('circle').
            layer: Optional layer name or layer id to restrict to.
            parent: Optional bed/container id — only its direct children.
            raw: If true, return the underlying serialiser dicts instead of the
                curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.list_objects(
            snapshot, type=type, layer=layer, parent=parent, raw=raw
        )

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_object(
        item_id: str, raw: bool = False
    ) -> dict[str, Any] | ObjectDetail | None:
        """Return full detail for one object by its UUID, or null if not found.

        The result's stack_index is its 0-based position within its layer,
        bottom→top, as displayed — compare it only against other objects on
        the same layer.

        Args:
            item_id: The object's stable UUID.
            raw: If true, return the underlying serialiser dict instead of the
                curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.get_object(snapshot, item_id, raw=raw)

    @r.tool(effect="read", gate="open", toolset="core")
    async def objects_in_region(
        x: float, y: float, width: float, height: float, raw: bool = False
    ) -> list[dict[str, Any]] | list[ObjectRef]:
        """Objects whose bounding box intersects a rectangle (scene cm).

        Listed bottom→top in stacking order (layer order first, then position
        within the layer), same as list_objects.

        Args:
            x: West (minimum-x) edge of the query rectangle, in scene cm.
            y: South (minimum-y) edge of the query rectangle, in scene cm; the
                rectangle extends north to y + height (the scene is Y-up).
            width: Rectangle width in cm.
            height: Rectangle height in cm.
            raw: If true, return serialiser dicts instead of the curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.objects_in_region(snapshot, x, y, width, height, raw=raw)

    @r.tool(effect="read", gate="open", toolset="core")
    async def objects_in(
        parent_id: str, raw: bool = False
    ) -> list[dict[str, Any]] | list[ObjectRef]:
        """Objects contained in a bed/container (its direct children).

        Args:
            parent_id: UUID of the bed/container.
            raw: If true, return serialiser dicts instead of the curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.objects_in(snapshot, parent_id, raw=raw)

    @r.tool(effect="read", gate="open", toolset="core")
    async def plants_in_bed(
        bed_id: str, raw: bool = False
    ) -> list[dict[str, Any]] | list[ObjectRef]:
        """Plant objects contained in the given bed/container.

        Args:
            bed_id: UUID of the bed/container.
            raw: If true, return serialiser dicts instead of the curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.plants_in_bed(snapshot, bed_id, raw=raw)

    @r.tool(effect="read", gate="open", toolset="core")
    async def nearest_objects(
        x: float,
        y: float,
        k: int = 5,
        type: str | None = None,
        raw: bool = False,
    ) -> list[dict[str, Any]] | list[ObjectRef]:
        """The k objects whose centres are closest to a point (scene cm).

        Args:
            x: Point X in scene cm.
            y: Point Y in scene cm.
            k: Maximum number of objects to return (closest first).
            type: Optional type/category/geometry filter (see list_objects).
            raw: If true, return serialiser dicts instead of the curated schema.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.nearest_objects(snapshot, x, y, k=k, type=type, raw=raw)

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_distance(id_a: str, id_b: str) -> Measurement | None:
        """Centre-to-centre distance between two objects, or null if either is unknown.

        Args:
            id_a: UUID of the first object.
            id_b: UUID of the second object.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.measure_distance(snapshot, id_a, id_b)

    # --- site measurements (read-only; scene cm, Y-up; no mutation) -----------

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_area(item_id: str) -> AreaMeasurement | None:
        """Area and perimeter of one closed object (rectangle, polygon, circle, ellipse).

        Units: area in cm2 (and m2), perimeter in cm (and m). Rotation is
        applied; polygon area uses one outline. Circle/ellipse use the same closed
        forms as the canvas. Null if the id is unknown. An error if the object is not a single closed
        outline. Example: measure_area("<driveway id>") -> area_m2 18.9 for a
        driveway 3 m by 6.3 m. For a line/fence/wall length use measure_length.
        Which measure tool: gap between two objects measure_clearance; centre to
        centre measure_distance; any two points measure_points; along a route
        measure_path; a point to an edge measure_to_object.

        Args:
            item_id: UUID of a top-level object.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.measure_area(snapshot, item_id)

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_length(item_id: str) -> LengthMeasurement | None:
        """Length of a polyline/path/fence/wall/irrigation line/arc/bezier, in cm (and m).

        Sums the segments (curves measured along the curve) and reports the
        vertex count. For a closed shape the length is its perimeter and
        `closed` is true. Null if the id is unknown. Example:
        measure_length("<fence id>") -> length_m 12.5.
        For area use measure_area; for the gap between two objects use
        measure_clearance.

        Args:
            item_id: UUID of a top-level object.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.measure_length(snapshot, item_id)

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_clearance(id_a: str, id_b: str) -> Clearance | None:
        """Minimum EDGE-TO-EDGE distance between two objects, cm (and m).

        Unlike measure_distance (centre to centre), this is the real gap: 0
        with `overlaps` true when the shapes overlap or one contains the other,
        0 with relation 'touching' when they only share an edge. Returns the
        two closest points (scene cm) so you can locate the gap. Either id may
        be the literal "boundary" for the first rectangle, polygon or polyline
        whose name contains boundary, property line or parcel. Null if an id is unknown. Example:
        measure_clearance("<house id>", "boundary") -> distance_cm 250.
        An error (not null) if "boundary" is used and the plan has no boundary
        object. For a point instead of an object use measure_to_object.

        Args:
            id_a: UUID of the first object, or "boundary".
            id_b: UUID of the second object, or "boundary".
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        # off the event loop: two big curved groups are a long scan (capped, see site_measure)
        return await anyio.to_thread.run_sync(
            lambda: site_queries.measure_clearance(snapshot, id_a, id_b))

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_points(a: dict[str, Any] | str, b: dict[str, Any] | str) -> PointMeasurement:
        """Straight-line distance between ANY two points on the map, with bearing.

        Each point is {"x_cm": .., "y_cm": ..} (plan cm, Y-up) or an object id
        string (its bounding-box centre, as measure_distance). {"lat", "lon"}
        points and unknown object IDs are refused with a tool error.
        Returns distance (cm and m), dx/dy in cm, the bearing a->b as the plan
        angle (clockwise from plan-up) and the TRUE compass bearing (0 N, 90 E)
        using the plan's north angle. Example:
        measure_points({"x_cm":0,"y_cm":0},{"x_cm":300,"y_cm":400}) -> 500 cm.
        Along a route use measure_path; edge-to-edge between objects use
        measure_clearance; centre-to-centre of two objects use measure_distance.

        Args:
            a: First point (a plan point or an object id).
            b: Second point.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.measure_points(snapshot, a, b)

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_path(
        points: list[dict[str, Any] | str], closed: bool = False
    ) -> PathMeasurement:
        """Total length along a polyline of 2 to 200 points, with per-leg lengths.

        Points use the same forms and refusals as measure_points. `closed` adds the leg back
        to the first point. Units cm (and m). Example: a path round a bed,
        measure_path([{"x_cm":0,"y_cm":0},{"x_cm":100,"y_cm":0},
        {"x_cm":100,"y_cm":100}]) -> total_cm 200. For two points only, or the
        bearing, use measure_points; for an existing object's own length use
        measure_length.

        Args:
            points: 2..200 points (plan points or object ids).
            closed: Also measure the closing leg from the last point to the first.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.measure_path(snapshot, points, closed)

    @r.tool(effect="read", gate="open", toolset="core")
    async def measure_to_object(
        point: dict[str, Any] | str, item_id: str
    ) -> PointToObject | None:
        """Shortest distance from a point to an object's EDGE, cm (and m).

        `point` uses the measure_points forms. Returns the nearest point on the
        edge (scene cm). Inside a closed shape the distance is 0 and `inside`
        is true (edge_distance_cm still gives the depth to the nearest edge).
        Accepts "boundary" as item_id. Null if the target item_id is unknown.
        An unknown object ID supplied as `point` is a tool error. Example:
        measure_to_object({"x_cm":500,"y_cm":500}, "<bed id>").
        For object-to-object gaps use measure_clearance.

        Args:
            point: A plan point or an object id.
            item_id: UUID of the object (or "boundary").
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.measure_to_object(snapshot, point, item_id)

    @r.tool(effect="read", gate="open", toolset="core")
    async def site_extents() -> SiteExtents:
        """Bounded whole-plan summary: object bounding box, canvas size, boundary, layers, tallest.

        Bounding box of every object (background image excluded) in cm and m,
        after rotation; the canvas size; the boundary wall/property line's
        area and perimeter when the plan has one (an open boundary line is
        closed implicitly, flagged); object counts per layer name; and the
        tallest object (vertical height). No per-object lists. Example:
        site_extents() -> width_m 30.0, boundary.area_m2 900.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.site_extents(snapshot)

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_object_height(item_id: str) -> ObjectHeight | None:
        """Vertical height of one object (cm and m) from the same height ladder the 3D view and shadows use.

        `source` is one of custom (explicit object_height_cm), container (soil
        fill), grown (growth projected to the plan date), current (measured
        plant height), target (pruned/target cap), species (mature height) or
        default (type default); 'none' and a null height mean the object has no
        height. `as_of_date` is the
        plan date the growth projection used (never the wall clock). Plants also
        report current vs mature height when known. NOT the footprint size
        (that is height_cm of get_object/list_objects, a 2D extent). Null if
        the id is unknown. A plant whose source is 'none' still gets an
        estimated height in 3D (#557): this tool reports only what the ladder
        resolves. Example: get_object_height("<house id>") -> 450 cm, source
        default.

        Args:
            item_id: UUID of a top-level object.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.get_object_height(snapshot, item_id)

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_object_heights(
        layer: str | None = None, type: str | None = None, limit: int = 50
    ) -> list[ObjectHeightRow]:
        """Objects that have a vertical height, tallest first (cm), bounded by `limit`.

        Rows carry id, name, type, height_cm and source (see get_object_height).
        Filter by layer (id or name) and/or type (as list_objects). `limit`
        defaults to 50, maximum 200. Example: list_object_heights(type="tree",
        limit=5) -> the five tallest trees.

        Args:
            layer: Optional layer id or name.
            type: Optional type/category/geometry filter.
            limit: Maximum rows, 1 to 200.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return site_queries.list_object_heights(snapshot, layer=layer, type=type, limit=limit)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=True, idempotent=False)
        async def create_object(
            object_type: str,
            x: float | None = None,
            y: float | None = None,
            width: float | None = None,
            height: float | None = None,
            radius: float | None = None,
            name: str | None = None,
            species: str | None = None,
            points: list[list[float]] | None = None,
            text: str | None = None,
            box_dx: Annotated[
                float, Field(json_schema_extra=_hide_schema_default)
            ] = _UNSET_OFFSET,
            box_dy: Annotated[
                float, Field(json_schema_extra=_hide_schema_default)
            ] = _UNSET_OFFSET,
        ) -> WriteResult:
            """Create one object on the plan.

            Call list_creatable_types first for the complete machine-readable
            roster. Circles use centre + radius (plants may omit radius),
            rectangles and ellipses use centre + width/height, polygons use
            points or a rectangular footprint, polylines use points, and
            GENERIC_CALLOUT uses a leader target (x/y) plus text.

            Position is the object's CENTRE, in the same scene frame the read
            tools report -- so you can place an object relative to one you just
            read without converting anything. The canvas is CAD Y-up: a larger
            y is further NORTH.

            The object is CLAMPED to the canvas: a centre outside the canvas is
            shifted back so the whole object lies inside. An object cannot be
            created fully off-plan (where it would be invisible).

            A new plant is stamped with the plan's current date (the owner's
            date - not a camera tour's current frame - which drives growth,
            shadow and sun-hours) and, when 'species' matches the bundled
            species database, is auto-populated with that species' data.
            A plant created inside a bed is automatically linked to that bed,
            within this same single undo step -- the bed's id comes back as
            new_parent_bed_id.

            The object lands on the currently active layer. Fails if that layer
            is locked, if the dimensions don't fit the type's shape (e.g. width
            on a round type), or if a dimension is zero, negative or not finite.

            Args:
                object_type: One of the names listed above.
                x: Centre/leader-target X in scene cm, where applicable.
                    Omit it for point-built polygons/polylines.
                y: Centre/leader-target Y in scene cm, where applicable.
                    Omit it for point-built polygons/polylines.
                width: Width in cm. Required for rectangular types, rejected
                    for round ones.
                height: Height in cm. Same rule as width.
                radius: Radius in cm. For round types only; optional for plants
                    (defaults above), required for CONTAINER_ROUND.
                name: Optional display name for the object.
                species: Optional species name for a plant, e.g. 'Tomato'. A
                    match in the bundled database populates the plant's data.
                points: Polygon/polyline vertices as ``[[x, y], ...]`` in
                    scene cm. Polygons need at least three; polylines at least
                    two. Do not pass width/height with explicit points.
                text: Required callout text for GENERIC_CALLOUT.
                box_dx: Optional signed callout text-box X offset from the
                    leader tip, bounded to +/- twice the larger canvas dimension.
                    Omit for the default; null is not a valid offset.
                box_dy: Optional signed callout text-box Y offset from the
                    leader tip, bounded to +/- twice the larger canvas dimension.
                    Omit for the default; null is not a valid offset.
            """
            # The sentinel means "omitted"; the provider takes None for that.
            offset_dx: float | None = box_dx
            offset_dy: float | None = box_dy
            if box_dx is _UNSET_OFFSET:
                offset_dx = None
            elif box_dx is None:
                raise ValueError("box_dx must be a finite number, not null")
            if box_dy is _UNSET_OFFSET:
                offset_dy = None
            elif box_dy is None:
                raise ValueError("box_dy must be a finite number, not null")
            # Called by keyword: the provider takes eight positional args of
            # which six are float|None / str|None, so a width/height (or
            # name/species) transposition anywhere along this chain would be
            # type-identical and silently produce the wrong object.
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_object",
                    object_type=object_type,
                    x=x,
                    y=y,
                    width=width,
                    height=height,
                    radius=radius,
                    name=name,
                    species=species,
                    points=points,
                    text=text,
                    box_dx=offset_dx,
                    box_dy=offset_dy,
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def move_object(item_id: str, dx: float, dy: float) -> EditWriteResult:
            """Move one object by a relative offset.

            The canvas is CAD Y-up: a positive dy moves the object NORTH (up on
            screen), a negative dy moves it SOUTH (down); a positive dx moves it
            east (right), a negative dx west. Offsets are in the same scene frame
            the read tools report, so to move an object south you pass a NEGATIVE
            dy.

            Moving a bed/container/trellis carries its contained plants along.
            Moving a plant re-evaluates its bed membership afterward — crossing
            into or out of a bed reparents it. This is usually one undo step;
            it becomes two only when reparenting happens (see the result's
            children_moved/bed_membership_changed/new_parent_bed_id).

            The move is CLAMPED to the canvas: an offset that would push the
            object (or a plant it carries) fully off-plan is trimmed so the
            object stays at the canvas edge instead. An object that is ALREADY
            off-plan is snapped fully back onto the plan, whatever direction
            was requested.

            A constrained object moves as the app's arrow keys move it: the
            object is held at its new place and every constraint partner the
            solver must move follows, in the SAME undo step; the result's
            moved_objects lists every object that moved with its old and new
            centre. A plant with constraints of its own is not carried by its
            bed. Fails, changing nothing, if the object is locked in place
            (unlock it with unlock_object_position), if the constraints cannot
            all hold afterwards (remove the one in the way with
            remove_constraints; list_constraints shows them), or if a
            constraint reaches into a group.

            A member of a group (the app's drill-down) can be moved on its
            own; it stays in its group. It fails if the member, or a group
            around it, takes part in a constraint. It also fails, changing
            nothing, if a bed, container or trellis it moves holds a plant on a
            locked layer: unlock that layer first.

            A garden journal pin (its id is the pin_id of list_journal_notes) moves like
            any object: its position is the pin's tip, one undo step, clamped to the
            canvas. The note keeps its text; its stored position follows when the plan
            is saved. Arcs, bezier curves and helper (construction) lines and circles
            can also be moved the same way.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                dx: Horizontal offset in scene cm: a positive dx moves the object
                    east (right), a negative dx moves it west (left).
                dy: Vertical offset in scene cm. The canvas is CAD Y-up, so a
                    positive dy moves the object NORTH (up on screen) and a
                    negative dy moves it SOUTH (down). This is the SAME frame the
                    read tools report positions in (a larger y is further north),
                    so you can move relative to a position you just read without
                    flipping any axis. To move an object SOUTH, pass a NEGATIVE dy.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("move_object", item_id=item_id, dx=dx, dy=dy)
            )
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_object_position(
            item_id: str, x: float, y: float
        ) -> EditWriteResult:
            """Set one object's absolute centre in scene centimetres.

            This is the absolute counterpart to ``move_object``. The centre is
            exactly the coordinate reported by ``get_object`` and the result's
            x/y, in the native CAD Y-up frame. Moving a bed/container/trellis
            carries its contained plants; moving a plant re-evaluates bed
            membership, so those cases inherit ``move_object``'s one-or-two
            undo-step contract.

            A constrained object is placed as move_object moves it: its
            constraint partners follow in the same undo step (listed in the
            result's moved_objects), and it fails, changing nothing, for an
            object locked in place, for constraints that cannot all hold
            afterwards and for a constraint that reaches into a group. A group
            member can be placed on its own unless it or a group around it is
            constrained. Objects on locked layers are refused. A garden journal
            pin (the pin_id of list_journal_notes) can be placed: its "centre"
            is the pin's tip. Arcs, bezier curves and helper (construction)
            lines and circles can also be placed by their centre.

            The resulting position is CLAMPED to the canvas, so the object
            cannot be placed fully off-plan.

            Args:
                item_id: Stable UUID from list_objects/get_object.
                x: Absolute centre X in scene cm.
                y: Absolute centre Y in scene cm; larger is further north.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_object_position",
                    item_id=item_id, x=x, y=y, frame="center"
                )
            )
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def delete_object(
            item_id: str, delete_contained_plants: bool = False
        ) -> WriteResult:
            """Delete one object from the plan (one undoable step).

            Deleting a bed/container detaches its contained plants by default: they are
            KEPT on the plan and only the bed goes. Pass delete_contained_plants=true to
            delete the plants with it (the GUI's "Delete bed and plants" answer); they
            go in the SAME undo step, so one Ctrl+Z restores the bed and its plants
            together. A HOUSE's linked roof ridge is deleted along with it; any
            geometric constraint referencing the object is removed. Undo restores the
            object and all of the above together. A helper (construction) line or
            circle, an arc or a bezier curve is deleted the same way.

            Fails if the object is a journal pin — use delete_journal_note instead — or
            if a plant that would be deleted with its bed sits on a locked layer (unlock
            it first); a refusal changes nothing.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                delete_contained_plants: true also deletes the plants a bed contains,
                    false (the default) keeps them and detaches them from the bed.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "delete_object",
                    item_id=item_id,
                    delete_contained_plants=delete_contained_plants,
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def arrange_object(
            item_id: str,
            action: Literal[
                "bring_to_front", "bring_forward", "send_backward", "send_to_back"
            ],
        ) -> WriteResult:
            """Bring to front / bring forward / send backward / send to back.

            Reorders one object within its OWN layer only — never across
            layers. 'bring_to_front'/'send_to_back' move it to the top/bottom
            of its layer; 'bring_forward'/'send_backward' step it past the
            single nearest object in its layer whose bounding box OVERLAPS it
            (a non-overlapping neighbour is skipped entirely).

            A ground surface without a height (a lawn, path, terrace,
            driveway, pond or in-ground bed) is always drawn below the other
            objects, so it is arranged among the ground surfaces of its layer
            only, and any other object among the rest only: at the edge of its
            group an object is "already at front/back". The returned
            stack_index says where it is drawn.

            A bed/container carries its contained plants along as one block
            (their relative order among themselves is kept), and a plant can
            never be arranged below its own bed — 'send_to_back'/
            'send_backward' on a lone plant stops just above its bed rather
            than reaching further down, which correctly reports as a refusal
            ("already at back") when the plant is already there. An
            in-ground bed without a height moves alone, among the ground
            surfaces: its plants are drawn in the other group and stay where
            they are.

            Fails (raises, nothing changed) when the object is already at the
            front/back of its layer, or when bring_forward/send_backward finds
            no overlapping object to step past. Arcs and bezier curves are
            arranged within their layer like any other object; helper
            (construction) lines and circles have no layer and are refused. Also
            fails, like every D2 write tool, if the object is on a locked layer,
            is a journal pin, or is a member of a group. Exactly one undo step.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                action: One of 'bring_to_front', 'bring_forward',
                    'send_backward', 'send_to_back'.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("arrange_object", item_id=item_id, action=action)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=True, idempotent=False)
        async def place_plant(
            x: float,
            y: float,
            object_type: Literal["TREE", "SHRUB", "PERENNIAL"] = "PERENNIAL",
            species: str | None = None,
            diameter_cm: float | None = None,
            plant_category: str | None = None,
        ) -> WriteResult:
            """Place one plant at (x, y) as one undoable step (same path as a gallery/list drop).

            Looks up a bundled species by name when ``species`` is given and sizes the
            crown to its mature spread unless ``diameter_cm`` is provided. Auto-links
            the plant to any enclosing bed/container in the same undo step.

            Fails (nothing changed) when (x, y) is outside the plan, ``object_type`` or
            ``plant_category`` is invalid, ``diameter_cm`` is out of range, or the
            active layer is locked.

            Args:
                x: Centre X in scene cm.
                y: Centre Y in scene cm; larger is further north.
                object_type: One of 'TREE', 'SHRUB', 'PERENNIAL'.
                species: Optional bundled species common or scientific name.
                diameter_cm: Optional crown diameter in cm (overrides species spread).
                plant_category: Optional PlantCategory value (e.g. 'round_deciduous').
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "place_plant",
                    x=x,
                    y=y,
                    object_type=object_type,
                    species=species,
                    diameter_cm=diameter_cm,
                    plant_category=plant_category,
                )
            )
            return WriteResult(**result)
