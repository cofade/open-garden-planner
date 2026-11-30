"""Agent API tools: geometry (read it, resize, rotate, edit vertices; US-D2.2, US-D2.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.cad_schema import DrawResult
from open_garden_planner.core.agent.schema import GeometryResult, WriteResult

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: AgentProviders) -> None:
    """Register the geometry tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="cad")
    async def get_geometry(item_id: str) -> GeometryResult:
        """Return live low-level geometry and constraints for one object.

        This is the read side of the D2.6 escape hatches. Coordinates and
        points use the same centimetre, CAD Y-up scene frame as every other
        Agent API tool. Polygon/polyline vertices are the vertices' CURRENT
        scene positions (after item rotation), not the pre-rotation points in
        the raw ``.ogp`` serializer.

        The result includes the object's centre, native dimensions/radius,
        curve or leader data when applicable, vertex capabilities, and every
        referencing constraint in deterministic order. If ``is_constrained`` is
        true, geometry writes deliberately refuse rather than run the GUI's
        multi-item live solver: inspect ``constraints`` and ask the user to
        remove or edit them in the app.

        Reads remain unauthenticated under the documented loopback model and
        never mutate the plan.

        Args:
            item_id: Stable UUID of a top-level object.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_geometry", item_id=item_id)
        )
        return GeometryResult(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def resize_object(
            item_id: str,
            width: float | None = None,
            height: float | None = None,
            radius: float | None = None,
        ) -> WriteResult:
            """Resize one object to absolute target dimensions, in centimetres.

            The object's CENTRE stays exactly where it is, for every type -- so
            the x/y you read before the resize is still valid afterwards, and
            the object grows outward in all directions rather than drifting.
            The result echoes the resulting centre back.

            Pass the dimensions that fit the object's shape:

            * Round objects (plants, CONTAINER_ROUND, circular beds): 'radius'.
            * Rectangular objects (beds, containers, structures): 'width'
              and/or 'height'. Omit one to leave that axis unchanged.

            These are ABSOLUTE targets, not deltas -- width=120 means "make it
            120 cm wide", the same vocabulary create_object uses.

            Resizing a bed does not move the plants linked to it, but the same
            undo step re-decides those links from the resized shape: shrinking
            a bed can unlink a plant it no longer contains. Use set_parent_bed
            if you need to make a deliberate link afterwards.

            Fails if the object is drawn from vertices rather than a
            width/height box (polygons, polylines, fences, paths — use
            get_geometry with set_vertex/add_vertex/delete_vertex instead), if
            the dimension doesn't fit the shape, if a value
            is zero/negative/not finite or implausibly large for the plan, if
            the object participates in a geometric constraint, if it's a
            journal pin or a group member, or if it's on a locked layer.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                width: Target width in cm. Rectangular objects only.
                height: Target height in cm. Rectangular objects only.
                radius: Target radius in cm. Round objects only.
            """
            # Called by keyword: width/height/radius are all float|None, so a
            # transposition anywhere along this chain would be type-identical
            # and silently resize the wrong axis (the create_object precedent).
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "resize_object",
                    item_id=item_id, width=width, height=height, radius=radius
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def rotate_object(
            item_id: str, angle: float, relative: bool = False
        ) -> WriteResult:
            """Rotate one object, in degrees.

            A POSITIVE angle rotates the object COUNTER-CLOCKWISE: an object
            whose long axis points east points north after +90. Pass a negative
            angle to turn it clockwise. A single object rotates about its own
            centre, which does not move. A GROUP rotates about the pivot fixed at
            its first turn (the selection frame's centre at that moment); a later
            member edit does not move it, and a grouped bed's linked top-level
            plants are carried about the same pivot in the same step.

            By default 'angle' is the object's new ABSOLUTE rotation, so
            calling rotate_object(id, 90) twice leaves it at 90 degrees. Pass
            relative=True to add to the current rotation instead, so the same
            two calls leave it at 180. The resulting angle is normalised into
            [0, 360) and returned as rotation_deg. A requested angle equal to
            the current one changes nothing and adds no undo step.

            Like resize_object, rotating a bed does not move the plants linked to
            it, but the same undo step re-decides those links from the turned
            shape: a plant that no longer stands inside can be unlinked.

            Fails if the object participates in a geometric constraint, if it's
            a journal pin or a group member, if it's on a locked layer, or if
            the angle is not finite. A GROUP also fails when any member or
            carried linked plant is constrained or on a locked layer, when a
            linked plant belongs to another group, or when a grouped bed's
            linked plant would be separated by the turn.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                angle: Degrees. Positive is COUNTER-CLOCKWISE.
                relative: False (default) sets the absolute angle; True adds to
                    the object's current rotation.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "rotate_object", item_id=item_id, angle=angle, relative=relative
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def set_vertex(
            item_id: str, index: int, x: float, y: float
        ) -> WriteResult:
            """Move one polygon/polyline vertex to an absolute scene point.

            Call ``get_geometry`` first. Vertex indices are zero-based and
            x/y use the same centimetre, CAD Y-up frame as the returned vertex.
            Exactly one undo step restores the original vertex list. Setting a
            vertex to where it already is is refused as a no-op: feed a vertex
            back only after changing its x/y, otherwise the call adds no command
            and reports nothing to change.

            Constrained objects are refused permanently: the GUI's live solver
            may move several connected items, which this one-shot tool does not
            emulate. Rectangles are rect-backed and use ``resize_object`` instead.

            Args:
                item_id: Polygon or polyline UUID.
                index: Existing vertex index.
                x: Requested vertex X in scene cm.
                y: Requested vertex Y in scene cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_vertex",
                    item_id=item_id, index=index, x=x, y=y
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def add_vertex(
            item_id: str, index: int, x: float, y: float
        ) -> WriteResult:
            """Insert one polygon/polyline vertex at a list index.

            ``index`` is the FINAL index of the inserted point: zero inserts at
            the start, ``vertex_count`` appends, and values in between insert in
            the middle. Exactly one undo step removes it again.

            Call ``get_geometry`` first and refuse if ``is_constrained`` is true.
            Rectangles use ``resize_object``, not vertex insertion.

            Args:
                item_id: Polygon or polyline UUID.
                index: Final insertion index from 0 through current vertex_count.
                x: New vertex X in scene cm.
                y: New vertex Y in scene cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_vertex",
                    item_id=item_id, index=index, x=x, y=y
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def delete_vertex(item_id: str, index: int) -> WriteResult:
            """Delete one polygon/polyline vertex (exactly one undo step).

            A polygon must retain at least three vertices and a polyline at
            least two; a deletion that would cross that minimum is refused with
            no scene or history change. Call ``get_geometry`` first and refuse
            constrained objects.

            Args:
                item_id: Polygon or polyline UUID.
                index: Existing zero-based vertex index to remove.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_vertex", item_id=item_id, index=index)
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_construction_line(
            x1: float, y1: float, x2: float, y2: float
        ) -> DrawResult:
            """Draw one helper (construction) line between two points (one undoable step).

            A construction line is a dashed light-blue guide for placing things; it is
            not printed or exported and carries no layer. Coordinates are scene
            centimetres in the CAD Y-up frame (a positive y is NORTH). The result's
            item_id works with delete_object, get_geometry and get_object; one undo
            removes the line.

            Fails if the line is not longer than 0.5 cm (the Construction Line tool's
            own limit), or if a coordinate is not finite or lies more than one plan
            width or height outside the plan.

            Args:
                x1: Start point x in scene cm.
                y1: Start point y in scene cm.
                x2: End point x in scene cm.
                y2: End point y in scene cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_construction_line", x1=x1, y1=y1, x2=x2, y2=y2
                )
            )
            return DrawResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_construction_circle(
            x: float, y: float, radius_cm: float
        ) -> DrawResult:
            """Draw one helper (construction) circle (one undoable step).

            A construction circle is a dashed light-blue guide, for example "3 m around
            the tree"; it is not printed or exported and carries no layer. x and y are
            the CENTRE in scene centimetres, CAD Y-up (a positive y is NORTH). The
            result's item_id works with delete_object, get_geometry and get_object; one
            undo removes the circle.

            Fails if the radius is not more than 0.5 cm (the Construction Circle tool's
            own limit) or implausibly large for the plan, or if the centre is not
            finite or lies more than one plan width or height outside the plan.

            Args:
                x: Centre x in scene cm.
                y: Centre y in scene cm.
                radius_cm: Radius in cm; more than 0.5.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_construction_circle", x=x, y=y, radius_cm=radius_cm
                )
            )
            return DrawResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_text(
            x: float, y: float, text: str, font_size_cm: float | None = None
        ) -> DrawResult:
            """Place a text note with its words in it (one undoable step).

            (x, y) is the note's NORTH-WEST corner in scene centimetres, CAD Y-up: the
            text starts at x and hangs SOUTH of y, so to put a label beside an object
            pass the object's coordinates and a y at the label's top edge. The note goes
            on the active layer and uses the default font; font_size_cm is the height of
            the font's em ON THE PLAN in centimetres (the unit the Size field of the
            Properties panel and set_object_properties' font_size_cm take; it snaps to a
            whole point, and the result reports what was stored). Without it the note
            gets the default 28 pt, an em of about 37 cm. Change the words later with
            set_object_properties(text_content=...). One undo removes the note.

            Fails if text is empty or only spaces, if font_size_cm is outside 4..3780, if
            the active layer is locked, or if a coordinate is not finite or lies more than
            one plan width or height outside the plan.

            Args:
                x: West edge of the note, scene cm.
                y: North edge of the note, scene cm.
                text: The words to show; not empty.
                font_size_cm: Optional em height in cm on the plan.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_text", x=x, y=y, text=text, font_size_cm=font_size_cm
                )
            )
            return DrawResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_arc(
            start_x: float,
            start_y: float,
            through_x: float,
            through_y: float,
            end_x: float,
            end_y: float,
        ) -> DrawResult:
            """Draw a circular arc from a start point to an end point through a third point.

            The arc starts at (start_x, start_y), ends at (end_x, end_y) and passes through
            (through_x, through_y); the through point also decides WHICH of the two arcs
            joining the ends you get, and stays the curve's draggable bulge handle in the
            app. All coordinates are scene centimetres, CAD Y-up (a positive y is NORTH).
            The arc goes on the active layer. The result reports its radius and its signed
            sweep (positive is COUNTER-CLOCKWISE); get_geometry returns the full curve.
            One undo removes the arc.

            Fails if the three points lie on one straight line (no circle passes through
            them; create a polyline instead with create_object FENCE or PATH), if the
            radius would be under 0.5 cm, if the active layer is locked, or if a
            coordinate is not finite or lies more than one plan width or height outside
            the plan.

            Args:
                start_x: Start point x, scene cm.
                start_y: Start point y, scene cm.
                through_x: Through point x, scene cm.
                through_y: Through point y, scene cm.
                end_x: End point x, scene cm.
                end_y: End point y, scene cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_arc",
                    start_x=start_x, start_y=start_y,
                    through_x=through_x, through_y=through_y,
                    end_x=end_x, end_y=end_y,
                )
            )
            return DrawResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_bezier(
            anchors: list[list[float]],
            handles_in: list[list[float]] | None = None,
            handles_out: list[list[float]] | None = None,
        ) -> DrawResult:
            """Draw a cubic bezier curve through two or more anchor points (one undoable step).

            anchors is a list of [x, y] points in scene centimetres, CAD Y-up (a positive y
            is NORTH), in drawing order, at least two. handles_in and handles_out are
            optional lists of the SAME length: the tangent control point before and after
            each anchor, as absolute [x, y] points (not offsets). Leave them out for a
            smooth curve through the anchors, the Bezier tool's own smoothing. An anchor
            whose two handles both lie ON it is smoothed the same way; give an anchor a
            handle away from it to keep your tangent. For a sharp corner give the two
            handles of that anchor different points on each side of it. The curve goes on
            the active layer; read it back with get_geometry and reshape it with
            set_curve_geometry. One undo removes the curve.

            Fails if there are fewer than two anchors or more than 1000, if every anchor is
            at one point, if handles_in or handles_out does not have exactly one point per
            anchor, if the active layer is locked, or if a coordinate is not finite or lies
            more than one plan width or height outside the plan.

            Args:
                anchors: [[x, y], ...] anchor points, scene cm.
                handles_in: Optional [[x, y], ...], one incoming handle per anchor.
                handles_out: Optional [[x, y], ...], one outgoing handle per anchor.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_bezier",
                    anchors=anchors, handles_in=handles_in, handles_out=handles_out,
                )
            )
            return DrawResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def set_curve_geometry(
            item_id: str,
            start: list[float] | None = None,
            through: list[float] | None = None,
            end: list[float] | None = None,
            anchors: list[list[float]] | None = None,
            handles_in: list[list[float]] | None = None,
            handles_out: list[list[float]] | None = None,
        ) -> DrawResult:
            """Replace an arc's or a bezier curve's geometry (one undoable step).

            Read the current geometry with get_geometry first. For an ARC pass start,
            through and end, each an [x, y] point in scene centimetres, CAD Y-up (a
            positive y is NORTH); the arc is rebuilt through those three points exactly as
            create_arc does. For a BEZIER curve pass all of anchors, handles_in and
            handles_out (lists of [x, y], one handle per anchor, absolute points); there
            is no automatic smoothing here, what you pass is what is stored. The curve
            keeps its id, layer and look. Passing the other kind's parameters is refused.
            One undo restores the previous shape.

            Fails if the object is not an arc or a bezier curve (move polygon and
            polyline vertices with set_vertex), if it participates in a geometric
            constraint, if it is a group member or on a locked layer, if the arc's three
            points lie on one line or give a radius under 0.5 cm, if the bezier lists are
            not one point per anchor, if a coordinate is not finite or lies more than one
            plan width or height outside the plan, or if the curve already has exactly
            that geometry.

            Args:
                item_id: The arc's or bezier curve's UUID (from list_objects).
                start: Arc start point [x, y], scene cm.
                through: Arc through point [x, y], scene cm.
                end: Arc end point [x, y], scene cm.
                anchors: Bezier anchor points [[x, y], ...], scene cm.
                handles_in: Bezier incoming handles [[x, y], ...], one per anchor.
                handles_out: Bezier outgoing handles [[x, y], ...], one per anchor.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_curve_geometry",
                    item_id=item_id, start=start, through=through, end=end,
                    anchors=anchors, handles_in=handles_in, handles_out=handles_out,
                )
            )
            return DrawResult(**result)
