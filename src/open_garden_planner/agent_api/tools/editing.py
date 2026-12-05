"""Agent API tools: copy, paste, duplicate, arrays, mirror, boolean, find and replace (#832).

Each write tool runs the operation of the same name in ``ui/operations/editing.py``, the
body the GUI's menu entry, dialog or tool runs too: one call is one undo step, except
``copy_objects``, which only fills the app's clipboard.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent import queries
from open_garden_planner.core.agent.schema import (
    BooleanResult,
    ClipboardResult,
    CopiesResult,
    ObjectRef,
    ReplaceSpeciesResult,
)
from open_garden_planner.core.polygon_limits import MAX_POLYGON_VERTICES

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar

# The answers to the GUI's "Delete Bed" question, as ``delete_objects`` spells them.
ContainedPlants = Literal["keep", "delete"]


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the copy-and-repeat tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def find_objects(
        name_contains: str | None = None,
        object_type: str | None = None,
        layer: str | None = None,
        species_contains: str | None = None,
    ) -> list[ObjectRef]:
        """Find objects by name, type, layer or species: the Find & Replace panel's search.

        Every criterion you give must hold (they combine with "and"); at least one is
        required (to list everything use list_objects). The result is the same object
        summary list_objects returns, in the same bottom-to-top order, so every id can be
        used with the write tools.

        Only objects that are on the plan on the plan date are found (a plant that is
        not planted yet, or already removed, is not), as in the panel. Only top-level
        objects are searched: the members of a group are not listed (address the group).
        An object_type that is no type, or a layer that is neither an id nor a name of
        the plan's layers, is refused with the valid values (an empty list always
        means "nothing matched").

        Args:
            name_contains: Case-insensitive part of the object's name.
            object_type: Exact semantic type name, e.g. 'RAISED_BED', 'TREE', 'PERENNIAL'
                (upper case; list_creatable_types lists them).
            layer: A layer id or a layer name (list_layers).
            species_contains: Case-insensitive part of the plant's common name, as in
                the plant's species field (a plant's species comes from set_species).
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return queries.find_objects(
            snapshot,
            name_contains=name_contains,
            object_type=object_type,
            layer=layer,
            species_contains=species_contains,
        )

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=True, idempotent=False)
        async def duplicate_objects(
            item_ids: list[str], dx: float = 20.0, dy: float = 20.0
        ) -> CopiesResult:
            """Duplicate objects, placing the copies (dx, dy) cm from the originals (one undoable step).

            Edit > Duplicate (Ctrl+D): new ids, the same layer, the plants of a
            duplicated bed, container or trellis copied with it and re-linked to the
            copy, a fresh roof ridge for every copied house. The in-app clipboard is
            not touched.

            The offset is in scene centimetres, CAD Y-up: a positive dx moves the
            copy EAST, a positive dy moves it NORTH (up the plan). The defaults
            (20, 20) put the copy up and to the right, as Ctrl+D does. The offset
            is not cumulative: two duplicates with the same offset sit on the same
            spot. To place a copy SOUTH pass a NEGATIVE dy.

            Fails (nothing changes) if item_ids is empty or names an object twice (in any spelling of its id),
            if an id is unknown, a group member (address the group), a journal pin
            or on a locked layer, or if an object's kind cannot be copied (the
            message names it). One undo removes every copy.

            Args:
                item_ids: Ids of the objects to duplicate (from list_objects).
                dx: Eastward offset of the copies in cm (negative = west).
                dy: Northward offset of the copies in cm (negative = south).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("duplicate_objects", item_ids=item_ids, dx=dx, dy=dy)
            )
            return CopiesResult(**result)

        @r.tool(effect="view", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def copy_objects(item_ids: list[str]) -> ClipboardResult:
            """Copy objects into the app's clipboard, as Edit > Copy does (not an undo step).

            The clipboard is the app's own list, not the system clipboard: the plan
            does not change, nothing is added to the undo history, and a second call
            REPLACES what the clipboard held. The plants of a copied bed, container or
            trellis travel with it. Paste with paste_objects.

            Returns how many top-level objects the clipboard holds (stored) and how
            many were left out because their kind cannot be copied (dropped).

            Fails if item_ids is empty or names an object twice (in any spelling of its id), if an id is unknown,
            a group member (address the group), a journal pin or on a locked layer,
            or if none of the objects can be copied (the clipboard is then unchanged).

            Args:
                item_ids: Ids of the objects to copy (from list_objects).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("copy_objects", item_ids=item_ids)
            )
            return ClipboardResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def cut_objects(
            item_ids: list[str], contained_plants: ContainedPlants = "keep"
        ) -> ClipboardResult:
            """Copy objects into the app's clipboard, then delete them (one undoable step).

            Edit > Cut: copy_objects followed by delete_object for every object. Their
            linked roof ridges, constraints and journal notes go with them, all in one
            step. One undo brings the objects back; it does not empty the clipboard
            (a clipboard is not plan data).

            contained_plants answers the GUI's "Delete Bed" question for a bed,
            container or trellis that holds plants: "keep" detaches the plants and
            leaves them in the plan, "delete" deletes them too. The clipboard holds
            the bed WITH its plants either way. Paste with paste_objects.

            Fails (nothing changes, the clipboard is unchanged) if item_ids is empty
            or names an object twice (in any spelling of its id), if an id is unknown, a group member (address
            the group), a journal pin or on a locked layer, if contained_plants is
            neither "keep" nor "delete", or if none of the objects can be copied.

            Args:
                item_ids: Ids of the objects to cut (from list_objects).
                contained_plants: "keep" (default) or "delete": what happens to the
                    plants of a cut bed.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "cut_objects", item_ids=item_ids, contained_plants=contained_plants
                )
            )
            return ClipboardResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=True, idempotent=False)
        async def paste_objects(dx: float = 20.0, dy: float = 20.0) -> CopiesResult:
            """Paste the app's clipboard, (dx, dy) cm from where it was copied (one undoable step).

            Edit > Paste: new ids, each copy on the layer it was copied from (the
            active layer if that layer is gone), plants re-linked to their copied bed,
            a fresh roof ridge for every copied house. Fill the clipboard first with
            copy_objects or cut_objects; the clipboard stays filled, so it can be
            pasted again.

            The offset is in scene centimetres, CAD Y-up, measured from the ORIGINAL
            positions: a positive dx moves the copy EAST, a positive dy moves it NORTH
            (up the plan); pass a NEGATIVE dy to paste south. It is not cumulative:
            pasting twice with the same offset puts both copies on the same spot.

            Fails (nothing changes) if the clipboard is empty, if none of the copied
            objects can be rebuilt (nothing_created), if the clipboard holds only a
            roof ridge (ridge_only: a ridge belongs to its house, so copy the house and
            the ridge is rebuilt with it), or if a copied object's destination layer (the
            copied layer, or the active layer when that layer is gone) is locked
            (layer_locked; unlock that layer first, it never silently pastes to another
            layer). One undo removes every pasted object.

            Args:
                dx: Eastward offset of the pasted objects in cm (negative = west).
                dy: Northward offset of the pasted objects in cm (negative = south).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("paste_objects", dx=dx, dy=dy)
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_linear_array(
            item_id: str,
            count: int,
            spacing_cm: float,
            angle_deg: float = 0.0,
            create_constraints: bool = False,
        ) -> CopiesResult:
            """Repeat one object in a straight line: count - 1 copies, spacing_cm apart (one undoable step).

            The Linear Array dialog. count INCLUDES the original, so count=4 adds
            three copies. Copy i sits i * spacing_cm from the original along the
            direction angle_deg, centre to centre.

            DIRECTION, in compass words (the plan is north-up): angle_deg 0 = EAST
            (right), 90 = SOUTH (down the plan), 180 = WEST, 270 = NORTH (up). The
            angle grows CLOCKWISE, as on a compass seen from above, which is the
            opposite of the usual maths angle. In scene terms a copy at 90 degrees
            has a LOWER y than the original.

            Each copy is kept on the canvas: one that would land outside is pushed
            back inside (a polygon or polyline as a whole), so a long row against
            the edge can bunch up there. With create_constraints each consecutive
            pair (the original first) gets a centre-to-centre distance constraint
            of spacing_cm, added in the same step; that is refused when any copy
            would be pushed back by the canvas edge (its constraint could not hold).

            Fails (nothing changes) if count is not 2..100, spacing_cm not 1..100000,
            angle_deg not 0..359.9, if create_constraints is true and a copy would be
            pushed back by the canvas edge, if the id is unknown, a group member
            (address the group), a journal pin, on a locked layer, or of a kind that
            cannot be repeated. One undo removes every copy and constraint.

            Args:
                item_id: The object to repeat (from list_objects).
                count: Total objects including the original, 2..100.
                spacing_cm: Distance between neighbouring objects in cm, 1..100000.
                angle_deg: Direction in degrees clockwise from east, 0..359.9.
                create_constraints: Also add distance constraints between neighbours.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_linear_array", item_id=item_id, count=count,
                    spacing_cm=spacing_cm, angle_deg=angle_deg,
                    create_constraints=create_constraints,
                )
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_grid_array(
            item_id: str,
            rows: int,
            cols: int,
            row_spacing_cm: float,
            col_spacing_cm: float,
            create_constraints: bool = False,
        ) -> CopiesResult:
            """Repeat one object in a rows-by-cols grid (one undoable step).

            The Grid Array dialog. The original is one cell of the grid, the
            NORTH-WEST one: COLUMNS run EAST (right) from it, col_spacing_cm apart,
            and ROWS run SOUTH (down the plan) from it, row_spacing_cm apart, so
            rows * cols - 1 copies are added. A 3 by 4 grid (rows=3, cols=4) adds
            eleven copies.

            Each copy is kept on the canvas: one that would land outside is pushed
            back inside, so a grid larger than the room left can bunch up at the
            edge. With create_constraints every east-west neighbour pair gets a
            distance constraint of col_spacing_cm and every north-south pair one
            of row_spacing_cm (centre to centre), added in the same step; that is
            refused when any copy would be pushed back by the canvas edge.

            Fails (nothing changes) if rows or cols is not 1..100, either spacing is
            not 1..100000, rows * cols is 1 (no copies), if create_constraints is
            true and a copy would be pushed back by the canvas edge, if the id is
            unknown, a group member (address the group), a journal pin, on a locked
            layer, or of a kind that cannot be repeated. One undo removes every copy and
            constraint.

            Args:
                item_id: The object to repeat (from list_objects).
                rows: Rows, counted south from the original, 1..100.
                cols: Columns, counted east from the original, 1..100.
                row_spacing_cm: Distance between rows in cm, 1..100000.
                col_spacing_cm: Distance between columns in cm, 1..100000.
                create_constraints: Also add distance constraints between neighbours.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_grid_array", item_id=item_id, rows=rows, cols=cols,
                    row_spacing_cm=row_spacing_cm, col_spacing_cm=col_spacing_cm,
                    create_constraints=create_constraints,
                )
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_circular_array(
            item_id: str,
            count: int,
            radius_cm: float,
            start_angle_deg: float = 0.0,
            sweep_angle_deg: float = 360.0,
        ) -> CopiesResult:
            """Repeat one object around a circle: count - 1 copies (one undoable step).

            The Circular Array dialog. The ORIGINAL stays where it is and sits ON
            the circle, at start_angle_deg: the circle's centre is radius_cm away
            from it, on the opposite side. count INCLUDES the original.

            ANGLES, in compass words (the plan is north-up): 0 = EAST, 90 = SOUTH,
            180 = WEST, 270 = NORTH; they grow CLOCKWISE as seen on the plan. With
            start_angle_deg=0 the original is the circle's EASTERNMOST point (its
            centre is radius_cm WEST of it) and the copies follow clockwise: the
            first one lies south of the original.

            sweep_angle_deg 360 spaces the count objects evenly all the way round
            (no copy lands on the original); a smaller sweep puts the first and the
            last object on the two ends of the arc, sweep_angle_deg / (count - 1)
            apart.

            Each copy is kept on the canvas (pushed back inside if it would land
            outside).

            Fails (nothing changes) if count is not 2..360, radius_cm not 1..100000,
            start_angle_deg not 0..359.9, sweep_angle_deg not 1..360, if the id is
            unknown, a group member (address the group), a journal pin, on a locked
            layer, or of a kind that cannot be repeated. One undo removes every copy.

            Args:
                item_id: The object to repeat (from list_objects).
                count: Total objects including the original, 2..360.
                radius_cm: Radius of the circle in cm, 1..100000.
                start_angle_deg: Where on the circle the original sits, degrees
                    clockwise from east, 0..359.9.
                sweep_angle_deg: How much of the circle to cover, 1..360 degrees.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_circular_array", item_id=item_id, count=count,
                    radius_cm=radius_cm, start_angle_deg=start_angle_deg,
                    sweep_angle_deg=sweep_angle_deg,
                )
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=True, idempotent=False)
        async def create_array_along_path(
            item_id: str,
            path_id: str,
            count: int | None = None,
            spacing_cm: float | None = None,
            start_offset_pct: float = 0.0,
            end_offset_pct: float = 0.0,
            follow_tangent: bool = False,
        ) -> CopiesResult:
            """Place copies of one object along a polyline path (one undoable step).

            The Array Along Path dialog. The original stays where it is; the copies
            are centred on points spread evenly (by arc length) along the path,
            from start_offset_pct to 100 - end_offset_pct of its length (the
            "usable" stretch), the first and the last copy on its two ends. The
            path's length is measured exactly along its straight segments. Give
            EXACTLY ONE of count (that many copies, 2..100; none of them is the
            original) or spacing_cm: then floor(usable / spacing_cm) + 1 copies (at
            least 2, at most 1000), still spread evenly over the whole stretch, so
            the gap between copies is usable / (copies - 1): exactly spacing_cm when
            it divides the stretch, otherwise a little larger. A 1500 cm path with
            spacing_cm=500 gets 4 copies, 500 cm apart; with spacing_cm=400 it gets
            4 copies, 500 cm apart.

            follow_tangent=false keeps every copy's orientation; true turns each
            copy to the path's direction at its point.

            Unlike the other arrays this one does NOT keep the copies on the
            canvas: a path that leaves the canvas takes its copies with it.

            Fails (nothing changes) if path_id is not a polyline, if both or
            neither of count and spacing_cm are given, if count is not 2..100,
            spacing_cm not 1..10000, either offset not 0..99 or the two offsets add
            up to 100 or more, if spacing_cm would place more than 1000 copies on the
            path, if the path has no length, if item_id equals path_id, if an id is unknown, a
            group member (address the group), a journal pin, on a locked layer, or
            item_id is of a kind that cannot be repeated. One undo removes every
            copy.

            Args:
                item_id: The object to repeat (from list_objects).
                path_id: The polyline that is the path (from list_objects).
                count: Number of copies, 2..100 (omit when giving spacing_cm).
                spacing_cm: Distance between copies in cm, 1..10000 (omit when
                    giving count).
                start_offset_pct: Leave this percentage of the path empty at its
                    start, 0..99.
                end_offset_pct: Leave this percentage empty at its end, 0..99.
                follow_tangent: Turn each copy to the path's direction.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_array_along_path", item_id=item_id, path_id=path_id,
                    count=count, spacing_cm=spacing_cm, start_offset_pct=start_offset_pct,
                    end_offset_pct=end_offset_pct, follow_tangent=follow_tangent,
                )
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        async def mirror_objects(
            item_ids: list[str],
            axis_x1: float,
            axis_y1: float,
            axis_x2: float,
            axis_y2: float,
            copy: bool = True,
        ) -> CopiesResult:
            """Reflect objects across a line, as a copy or in place (one undoable step).

            The Mirror tool. The axis is the straight line through (axis_x1, axis_y1)
            and (axis_x2, axis_y2), in scene centimetres, CAD Y-up: x grows EAST, y
            grows NORTH. A line through (500, 0) and (500, 1000) is the north-south
            line at x = 500: objects west of it appear east of it, and the other way.
            The line is infinite; the two points only fix its direction and position.

            copy=true (default) keeps the originals and adds the reflections (the
            plants of a copied bed are re-linked to the copy; the copies carry no
            constraints). copy=false replaces each original by its reflection, which
            KEEPS the original's id and its links; the returned item_ids are then the
            ids you passed (plus the plants that came along with a bed). copy=false is
            refused when an object (or a plant of a mirrored bed) takes part in a
            geometric constraint: the constraint would stay bound while the geometry
            changes under it. Copy instead, or remove the constraint first
            (get_geometry lists it, remove_constraints removes it).

            Mirrorable kinds: polylines, polygons, circles, rectangles, ellipses, arcs
            and Bezier curves, and the plants of a mirrored bed come along with it.
            The reflections are kept on the canvas: if the axis would put them
            partly outside they are shifted back together as a block.

            Fails (nothing changes) if the axis has zero length, if item_ids is empty
            or names an object twice (in any spelling of its id), if an id is unknown, a group member (address the
            group), a journal pin or on a locked layer, if copy=false and an object is
            constrained, or if an object is of a kind that cannot be mirrored (the
            message names it: helper lines and circles cannot; a roof ridge is rebuilt
            by its house). One undo removes the copies, or restores the originals.

            Args:
                item_ids: Ids of the objects to mirror (from list_objects).
                axis_x1: X of the axis' first point, in cm.
                axis_y1: Y of the axis' first point, in cm (north is positive).
                axis_x2: X of the axis' second point, in cm.
                axis_y2: Y of the axis' second point, in cm.
                copy: true keeps the originals (adds reflections); false moves them.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "mirror_objects", item_ids=item_ids, axis_x1=axis_x1, axis_y1=axis_y1,
                    axis_x2=axis_x2, axis_y2=axis_y2, copy=copy,
                )
            )
            return CopiesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=False)
        @doc_values(max_vertices=MAX_POLYGON_VERTICES)
        async def boolean_objects(item_ids: list[str], operation: str) -> BooleanResult:
            """Combine closed shapes into ONE new polygon (one undoable step).

            Boolean > Union / Intersect / Subtract of the shapes' context menu,
            without the GUI's preview and confirmation: the shapes in item_ids are
            REPLACED by a single polygon (a polygon, rectangle, circle or ellipse
            counts as a closed shape; curves are flattened). The result takes the
            layer, name, appearance and metadata of the first shape that has
            metadata, else of the FIRST shape in item_ids.

            operation: "union" (two or more shapes; they must touch or overlap, and
            the outline may not enclose a hole), "intersect" (exactly two; their
            common part) or "subtract" (exactly two; the SECOND id is cut out of
            the FIRST: item_ids[0] minus item_ids[1]; the order you pass decides
            which is which). Intersect and subtract need a real overlap.

            Returns the id of the new polygon and the ids of the shapes that were
            combined (gone now; one undo brings them back and removes the polygon).

            Fails (nothing changes), each with its own message, if: the operation
            is none of the three or the number of ids does not fit it; a shape is a
            plant, is drawn with a picture (a sprite), is linked to a bed or holds
            plants, is a member of a group, has constraints, is on a locked layer
            or carries species, guild or roof-ridge data; the shapes are on
            different layers or carry different metadata; a shape is not closed;
            a shape has garden records (soil tests, pest or harvest logs,
            succession, crop rotation or task links) that the new polygon could
            not keep; a union is not connected or would leave a hole; a subtract
            whose second shape lies wholly inside the first (that would leave a
            hole); intersect/subtract shapes do not overlap; the result is empty or would have more than
            {max_vertices} vertices; or an id is unknown, a journal pin or repeated.

            Args:
                item_ids: Ids of the shapes, in order (from list_objects). For
                    "subtract" the first is the one that is cut into.
                operation: "union", "intersect" or "subtract".
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "boolean_objects", item_ids=item_ids, operation=operation
                )
            )
            return BooleanResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def replace_species(
            item_ids: list[str], species: str, apply_database_size: bool = False
        ) -> ReplaceSpeciesResult:
            """Give several plants the same species from the bundled database (one undoable step).

            Find & Replace's "Replace species", and set_species for many plants at once:
            every listed plant gets the species data, its picture and its footprint (its
            drawn diameter becomes the species' spread), through the same assignment
            set_species uses, but all in ONE undo step. "Replace every lettuce with
            spinach" is find_objects(species_contains="lettuce") then this call with the
            ids it returned.

            species is a scientific name, common name or alias from the bundled database
            (the garden://species resource lists them). Plants that already have that
            species are left alone and returned in skipped_item_ids.

            apply_database_size answers the question set_species asks when a plant has a
            MANUAL spacing override that differs from the database: false (default) keeps
            the manual value (and the plant's footprint); true applies the database values
            and clears the override. It is NOT a "do not resize" switch: a plant without
            such an override always adopts the species' footprint.

            Fails (nothing changes) if item_ids is empty or names a plant twice (in any spelling of its id), if an id
            is unknown, not a plant (TREE, SHRUB or PERENNIAL), a group member, on a
            locked layer or part of a geometric constraint (the footprint would change),
            if the species is not in the bundled database, or if every plant already has
            it. One undo restores every plant.

            Args:
                item_ids: Ids of the plants (from list_objects or find_objects).
                species: The species to assign.
                apply_database_size: true to replace conflicting manual spacing values.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "replace_species", item_ids=item_ids, species=species,
                    apply_database_size=apply_database_size,
                )
            )
            return ReplaceSpeciesResult(**result)
