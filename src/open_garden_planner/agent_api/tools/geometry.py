"""Agent API tools: geometry (read it, resize, rotate, edit vertices; US-D2.2, US-D2.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.cad_schema import (
    DrawResult,
    ReferencePointResult,
    ShapeEditResult,
)
from open_garden_planner.core.agent.schema import EditWriteResult, GeometryResult
from open_garden_planner.core.polygon_limits import MAX_POLYGON_VERTICES

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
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
        true, a geometry write follows the app's rules: the object is held where
        it is asked to go and its constraint partners follow in the same undo
        step, and what the app refuses (a locked object, a resize a DISTANCE
        forbids, ...) is refused; the write tools' descriptions say which.

        A member of a group (its id is in get_object(group, raw=True)'s
        children) can be read too; its centre, points and rotation_deg are in
        the scene frame.

        Reads remain unauthenticated under the documented loopback model and
        never mutate the plan.

        Args:
            item_id: Stable UUID of an object or of a member of a group.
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
        ) -> EditWriteResult:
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

            A constrained object is resized as the app's resize handle resizes
            it: only HORIZONTAL, VERTICAL, PARALLEL, PERPENDICULAR and EQUAL
            constraints allow it; an EQUAL partner is resized along, and any
            partner the solver must move follows, all in the SAME undo step
            (the result's moved_objects lists every object changed, with its
            old and new centre). A member of a group can be resized on its own.

            Fails if the object is drawn from vertices rather than a
            width/height box (polygons, polylines, fences, paths — use
            get_geometry with set_vertex/add_vertex/delete_vertex instead), if
            it is an arc or bezier curve (refused with the kind — use
            set_curve_geometry to reshape it), or a construction line/circle
            (move it, or redraw it), if
            the dimension doesn't fit the shape, if a value
            is zero/negative/not finite or implausibly large for the plan, if
            the object is locked in place (unlock_object_position) or has any
            other constraint (DISTANCE, ANGLE, COINCIDENT, ...; remove it with
            remove_constraints), if the constraints cannot all hold afterwards,
            if a constraint reaches into a group, if it's a journal pin, a
            group member that is (or whose group is) constrained, or if it's
            on a locked layer.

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
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def scale_polygon(
            item_id: str,
            new_width_cm: float | None = None,
            new_height_cm: float | None = None,
            anchor: Literal[
                "center",
                "top_left",
                "top_center",
                "top_right",
                "middle_left",
                "middle_right",
                "bottom_left",
                "bottom_center",
                "bottom_right",
            ] = "center",
        ) -> EditWriteResult:
            """Scale a polygon's bounding box in ONE undo step (same as dragging a resize handle).

            Scales all polygon vertices proportionally to ``new_width_cm`` and/or
            ``new_height_cm`` while keeping the named ``anchor`` fixed. If the polygon
            is a garden bed or container, plant bed-membership links are reconciled in
            the same undo step; if it is a HOUSE/GREENHOUSE, its linked roof ridge stays
            projected on the boundary.

            A constrained polygon is scaled as the app's resize handle scales it:
            only HORIZONTAL, VERTICAL, PARALLEL, PERPENDICULAR and EQUAL constraints
            allow it, and constraint partners follow in the same undo step (listed in
            ``moved_objects``).

            Fails (nothing changed) for non-polygon items, locked layers, objects
            locked in place or carrying blocking constraints (DISTANCE, ANGLE,
            COINCIDENT, ...), invalid/out-of-range dimensions, or when the size is
            unchanged.

            Args:
                item_id: Stable UUID of a polygon item (from list_objects/get_object).
                new_width_cm: Target bounding-box width in cm (omit to keep current width).
                new_height_cm: Target bounding-box height in cm (omit to keep current height).
                anchor: Fixed reference point on the bounding box (default 'center').
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "scale_polygon",
                    item_id=item_id,
                    new_width_cm=new_width_cm,
                    new_height_cm=new_height_cm,
                    anchor=anchor,
                )
            )
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def rotate_object(
            item_id: str, angle: float, relative: bool = False
        ) -> EditWriteResult:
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

            A constrained object turns as the app's rotation handle turns it:
            it is held in place while every constraint partner the solver must
            move follows, in the SAME undo step (moved_objects lists every
            object changed, with its old and new centre). A member of a group
            can be turned on its own, inside its group; its angle, absolute or
            relative, is in the plan's frame (the group's turn included), as
            get_object and get_geometry report it. Arcs, bezier curves and
            helper (construction) lines and circles cannot be rotated in place
            and are refused (naming the kind and the right tool).

            Fails if the object is locked in place (unlock_object_position), if
            it has a PARALLEL or PERPENDICULAR constraint with another object
            (remove it with remove_constraints), if the constraints cannot all
            hold afterwards, if a constraint reaches into a group, if it's a
            journal pin or a group member that is (or whose group is)
            constrained, if it's on a locked layer, or if the angle is not
            finite. A GROUP also fails when any member or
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
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def set_vertex(
            item_id: str, index: int, x: float, y: float
        ) -> EditWriteResult:
            """Move one polygon/polyline vertex to an absolute scene point.

            Call ``get_geometry`` first. Vertex indices are zero-based and
            x/y use the same centimetre, CAD Y-up frame as the returned vertex.
            Exactly one undo step restores the original vertex list. Setting a
            vertex to where it already is is refused as a no-op: feed a vertex
            back only after changing its x/y, otherwise the call adds no command
            and reports nothing to change.

            A constrained shape is edited as the app's vertex editing edits it:
            no other object moves, and the shape's own vertices may be corrected
            by its constraints in the SAME undo step (moved_objects lists every
            object changed). A point the constraints on the vertex do not allow
            is refused, naming the nearest point they allow (the app's drag would
            bend the vertex there); so is a result that would break a constraint
            that held, a shape locked in place (unlock_object_position) and a
            constraint that reaches into a group. Rectangles are rect-backed and
            use ``resize_object`` instead; arcs, bezier curves and construction
            lines/circles are refused (naming the kind).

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
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def add_vertex(
            item_id: str, index: int, x: float, y: float
        ) -> EditWriteResult:
            """Insert one polygon/polyline vertex at a list index.

            ``index`` is the FINAL index of the inserted point: zero inserts at
            the start, ``vertex_count`` appends, and values in between insert in
            the middle. Exactly one undo step removes it again.

            A constrained shape is edited as in the app: its constraint anchors
            are renumbered with the vertices, no other object moves, and an
            insertion that would break a constraint that held is refused with
            nothing changed. Rectangles use ``resize_object``, not vertex
            insertion; arcs, bezier curves and construction lines/circles are
            refused (naming the kind).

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
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def delete_vertex(item_id: str, index: int) -> EditWriteResult:
            """Delete one polygon/polyline vertex (exactly one undo step).

            A polygon must retain at least three vertices and a polyline at
            least two; a deletion that would cross that minimum is refused with
            no scene or history change. On a constrained shape, as in the app,
            a constraint that held the deleted vertex is removed in the same
            step, the other anchors are renumbered, no other object moves, and a
            deletion that would break a remaining constraint is refused with
            nothing changed. Arcs, bezier curves and construction lines/circles
            are refused (naming the kind).

            Args:
                item_id: Polygon or polyline UUID.
                index: Existing zero-based vertex index to remove.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_vertex", item_id=item_id, index=index)
            )
            return EditWriteResult(**result)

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
        async def create_reference_point(
            x: float,
            y: float,
            name: str = "",
            parent_id: str | None = None,
            on_contour: bool = False,
            size_mode: Literal["plan_cm", "screen_px"] | None = None,
            size: float | None = None,
            color: str | None = None,
            stroke_width: float | None = None,
        ) -> ReferencePointResult:
            """Place a reference point: a survey datum such as a stake or a post (one undoable step).

            The same as the Reference Point tool. Its exact centre is the point that
            snapping and measuring use. Coordinates are scene centimetres in the CAD Y-up
            frame (a positive y is NORTH). parent_id attaches the point to a rectangle's or
            polygon's outline: the point then moves with that shape, and with
            on_contour=true it is put on the nearest straight edge and kept on the outline.
            An attached point is not a bed member and has no parent_bed_id. The symbol is
            drawn size_mode 'plan_cm' (a size on the plan, 2 to 100 cm, default 6) or
            'screen_px' (a size on screen, 2 to 64 px, default 16). The point lands on its
            parent's layer, else the active layer, else the top visible unlocked one. Read
            it back with get_object (its metadata carries the reference_point keys); change
            it with edit_reference_point; one undo removes it.

            Fails if a coordinate is not finite or lies more than one plan width or height
            outside the plan, if parent_id is not a visible rectangle or polygon outside any
            group, if on_contour is true without parent_id, if a size, color or stroke width
            is out of range, or if every layer is locked or hidden.

            Args:
                x: East position in scene cm.
                y: North position in scene cm.
                name: Its label, for example 'Stake A'.
                parent_id: The rectangle or polygon to attach it to (from list_objects).
                on_contour: Put it on the parent's outline and keep it there.
                size_mode: 'plan_cm' or 'screen_px'; default 'plan_cm'.
                size: The symbol's diameter in the size mode's unit.
                color: '#rrggbb' or '#aarrggbb'; default teal '#168c9e'.
                stroke_width: Line width of the symbol in screen pixels, 0.5 to 8.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_reference_point", x=x, y=y, name=name, parent_id=parent_id,
                    on_contour=on_contour, size_mode=size_mode, size=size, color=color,
                    stroke_width=stroke_width,
                )
            )
            return ReferencePointResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def edit_reference_point(
            item_id: str,
            name: str | None = None,
            parent_id: str | None = None,
            on_contour: bool | None = None,
            size_mode: Literal["plan_cm", "screen_px"] | None = None,
            size: float | None = None,
            color: str | None = None,
            stroke_width: float | None = None,
        ) -> ReferencePointResult:
            """Change a reference point's name, attachment or symbol (one undoable step).

            The same as the reference point editor (double-click a point). Only the values
            given change. parent_id attaches the point to another rectangle or polygon;
            parent_id '' (an empty text) makes it independent. Attaching it with
            on_contour=true, or switching on_contour on, moves the point onto the parent's
            nearest straight edge (scene centimetres, a positive y is NORTH); nothing else
            moves it. A new size_mode without a size takes that mode's default size. One
            undo restores the point exactly.

            Fails if item_id is not a reference point (set_object_properties edits other
            objects), if its layer is locked, if the new parent is not a visible rectangle
            or polygon outside any group, if on_contour is true while it has no parent, if
            its attachment changes while it is locked in place (unlock_object_position) or
            it gets a parent while it is in a geometric constraint (remove_constraints), if
            a value is out of range (as for create_reference_point), or if nothing would
            change.

            Args:
                item_id: The reference point's UUID.
                name: Its new label.
                parent_id: The new parent's id, or '' to make it independent.
                on_contour: Keep it on the parent's outline.
                size_mode: 'plan_cm' or 'screen_px'.
                size: The symbol's diameter in the size mode's unit.
                color: '#rrggbb' or '#aarrggbb'.
                stroke_width: Line width in screen pixels, 0.5 to 8.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_reference_point", item_id=item_id, name=name, parent_id=parent_id,
                    on_contour=on_contour, size_mode=size_mode, size=size, color=color,
                    stroke_width=stroke_width,
                )
            )
            return ReferencePointResult(**result)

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

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def trim_object(item_id: str, x: float, y: float) -> ShapeEditResult:
            """Cut away the stretch of an outline nearest a point (one undoable step).

            The Trim tool's click. (x, y) is a point in scene centimetres, CAD Y-up (a
            positive y is NORTH) within 10 cm of one edge of the object. The EDGE nearest
            that point is cut at its crossings with every other outline in the plan
            (polylines, polygons and rectangles on any layer, and the object's own other
            edges), and the stretch between the two crossings nearest the point is
            removed. If nothing crosses that edge the WHOLE edge, vertex to vertex, is
            removed, as the tool does. Read the outline with get_geometry first.

            What is left: a polyline falls into up to two pieces; the first keeps the id,
            the second is a new object (both are in item_ids). A polygon or rectangle
            becomes an OPEN FENCE polyline that keeps its id and gives up its fill and
            its roof ridge. If the whole object is consumed, item_ids is empty and
            removed_item_ids holds the id. One undo restores everything.

            Fails if the object is not a polyline, polygon or rectangle; if it is a bed,
            container or trellis (plants belong to it: use split_objects or the vertex
            tools); if it takes part in a geometric constraint; if it is a group member
            or on a locked layer; or if the point is more than 10 cm from the object's
            edges.

            Args:
                item_id: The object's UUID (from list_objects).
                x: Point x in scene cm, on the edge to trim.
                y: Point y in scene cm, on the edge to trim.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("trim_object", item_id=item_id, x=x, y=y)
            )
            return ShapeEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def extend_object(item_id: str, end: str) -> ShapeEditResult:
            """Grow one end of a polyline to the next outline in its way (one undoable step).

            The Extend tool's click. end is "start" (the first point) or "end" (the last
            point). A new vertex is added at that end, on the line the end is already
            pointing along (the direction of its last segment), where it first meets
            another polyline, polygon or rectangle edge. The result gives the new end
            point, the added length and the vertex count. One undo removes the new
            vertex.

            Fails if the object is not a polyline; if nothing lies in that direction
            (place something across its line first, or use add_vertex to lengthen it to a
            chosen point); if end="start" on a polyline with a geometric constraint
            (the new first vertex would renumber the vertices its anchors name; extend
            the other end instead); or if it is a group member or on a locked layer.

            Args:
                item_id: The polyline's UUID (from list_objects).
                end: "start" or "end".
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("extend_object", item_id=item_id, end=end)
            )
            return ShapeEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        @doc_values(max_vertices=MAX_POLYGON_VERTICES)
        async def split_objects(
            item_ids: list[str], x1: float, y1: float, x2: float, y2: float
        ) -> ShapeEditResult:
            """Cut closed shapes in two (or more) along a line (one undoable step).

            The Split tool, scoped to the shapes you name. The line runs from (x1, y1) to
            (x2, y2) in scene centimetres, CAD Y-up (a positive y is NORTH). Each shape
            must be CROSSED by that segment (touching a corner or an edge is not a
            crossing); the cut itself then runs along the line's infinite extension, so
            the segment only has to reach across the shape. Every listed shape is cut,
            all in one undo step, and each is replaced by new pieces with new ids
            (pieces_by_source maps a source id to its pieces; the sources are gone). A
            bed's plants move to the piece they stand in. A straight cut of a raised bed
            or hedge section keeps its type and picture; other pieces are polygons.

            All or nothing: if ANY listed shape cannot be cut, nothing is. Fails if a
            shape is not a polygon, rectangle, circle or ellipse; if the line does not
            cross it; if a piece would be too small to keep or have over {max_vertices} vertices; if
            it is a plant, linked to a bed, in a group, on a locked layer, constrained,
            carries species or guild links, or has garden records (soil, pests, harvest,
            journal) that a split cannot keep.

            Args:
                item_ids: UUIDs of the shapes to cut (from list_objects), each at most once
                    (two spellings of one id are one shape).
                x1: Line start x, scene cm.
                y1: Line start y, scene cm.
                x2: Line end x, scene cm.
                y2: Line end y, scene cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "split_objects", item_ids=item_ids, x1=x1, y1=y1, x2=x2, y2=y2
                )
            )
            return ShapeEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def offset_object(
            item_id: str, distance_cm: float, direction: str
        ) -> ShapeEditResult:
            """Add a parallel copy of one shape, a distance away (one undoable step).

            The Offset tool with a typed distance. The original stays; the copy is a NEW
            object (its id is in item_ids) with the original's type, layer and look. For
            a closed shape (rectangle, circle, ellipse, polygon) direction is "outward"
            (bigger by distance_cm all round) or "inward" (smaller). For an open
            polyline direction is "left" or "right" as seen walking from its FIRST point
            to its LAST (in the CAD Y-up frame a line running east has north on its
            left); the copy is a parallel line, not an area. One undo removes the copy.

            Fails if distance_cm is under 0.5; if the object is not a rectangle, circle,
            ellipse, polygon or polyline; if the direction does not fit the kind; if an
            inward offset leaves nothing (use a smaller distance); if it is a polygon and
            the optional package pyclipper is not installed (rectangles, circles,
            ellipses and polylines still work); or if it is a group member or on a
            locked layer.

            Args:
                item_id: The object's UUID (from list_objects).
                distance_cm: Offset distance in cm, at least 0.5.
                direction: "outward" or "inward" for closed shapes, "left" or "right" for
                    a polyline.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "offset_object",
                    item_id=item_id, distance_cm=distance_cm, direction=direction,
                )
            )
            return ShapeEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def fillet_corner(
            item_id: str, vertex_index: int, radius_cm: float
        ) -> ShapeEditResult:
            """Round one corner of a polyline, polygon or rectangle (one undoable step).

            The Fillet tool with a typed radius. The corner is replaced by a tangent arc
            of radius_cm (0.01 to 100000), baked into the shape's own vertex list; the
            object KEEPS ITS ID. vertex_index numbers the corners: for a polygon or
            polyline it is the index get_geometry lists (a polyline's corners are its
            INNER vertices 1 to n-2, its two ends have no corner); for a rectangle, which
            get_geometry lists without vertices, 0 is the south-west corner, 1 south-east,
            2 north-east, 3 north-west, turning with the rectangle if it is rotated. The
            result gives the corner's scene position before the edit; check it. A
            rectangle becomes a polygon (a RAISED_BED becomes a GARDEN_BED; the result
            names the type). The edit adds vertices, so the NUMBERING OF LATER CORNERS
            SHIFTS: vertex_count is returned, and the next corner edit needs a fresh
            get_geometry. Plants stay linked to a bed according to the new outline. One
            undo restores the shape exactly.

            Fails if the object is not a polyline, polygon or rectangle, or has no polygon
            form; if vertex_index is not a corner; if a geometric constraint is attached
            to that corner or to its two edges (other corners of the same shape are
            fine); if the radius does not fit between the corner and its neighbouring
            vertices; if it is in a group or on a locked layer.

            Args:
                item_id: The object's UUID (from list_objects).
                vertex_index: Which corner (see above).
                radius_cm: Arc radius in cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "fillet_corner",
                    item_id=item_id, vertex_index=vertex_index, radius_cm=radius_cm,
                )
            )
            return ShapeEditResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def chamfer_corner(
            item_id: str, vertex_index: int, distance_cm: float
        ) -> ShapeEditResult:
            """Bevel one corner of a polyline, polygon or rectangle (one undoable step).

            The Chamfer tool with a typed distance. The corner is replaced by a straight
            cut between the points distance_cm (0.01 to 100000) back along each of its
            two edges; the object KEEPS ITS ID. vertex_index is numbered exactly as in
            fillet_corner (polygon and polyline: the get_geometry index, a polyline's
            corners being its inner vertices; rectangle: 0 south-west, 1 south-east,
            2 north-east, 3 north-west, turning with the rectangle). A rectangle becomes
            a polygon and the result names its type. The later corners are renumbered
            (vertex_count is returned). One undo restores the shape exactly.

            Fails under the same conditions as fillet_corner, with "the distance does not
            fit" in place of the radius: it is longer than one of the two edges.

            Args:
                item_id: The object's UUID (from list_objects).
                vertex_index: Which corner (see fillet_corner).
                distance_cm: Cut-back distance in cm along each edge.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "chamfer_corner",
                    item_id=item_id, vertex_index=vertex_index, distance_cm=distance_cm,
                )
            )
            return ShapeEditResult(**result)
