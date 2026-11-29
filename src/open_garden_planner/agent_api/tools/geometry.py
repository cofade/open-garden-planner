"""Agent API tools: geometry (read it, resize, rotate, edit vertices; US-D2.2, US-D2.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.agent_api.schema import GeometryResult, WriteResult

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
            lambda: providers.get_geometry(item_id=item_id)  # type: ignore[call-arg]  # keyword call kept from server.py; AgentProviders types it positionally (#813 replaces it)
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
                lambda: providers.resize_object(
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
                lambda: providers.rotate_object(item_id, angle, relative)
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
                lambda: providers.set_vertex(  # type: ignore[call-arg]  # keyword call kept from server.py; AgentProviders types it positionally (#813 replaces it)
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
                lambda: providers.add_vertex(  # type: ignore[call-arg]  # keyword call kept from server.py; AgentProviders types it positionally (#813 replaces it)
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
                lambda: providers.delete_vertex(item_id=item_id, index=index)  # type: ignore[call-arg]  # keyword call kept from server.py; AgentProviders types it positionally (#813 replaces it)
            )
            return WriteResult(**result)
