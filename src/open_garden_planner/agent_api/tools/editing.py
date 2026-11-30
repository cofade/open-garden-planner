"""Agent API tools: copy, paste, duplicate, arrays, mirror, boolean, find and replace (#832).

Each write tool runs the operation of the same name in ``ui/operations/editing.py``, the
body the GUI's menu entry, dialog or tool runs too: one call is one undo step, except
``copy_objects``, which only fills the app's clipboard.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.schema import ClipboardResult, CopiesResult

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: AgentProviders) -> None:
    """Register the copy-and-repeat tools on ``r``."""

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

            Fails (nothing changes) if item_ids is empty or names an object twice,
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

            Fails if item_ids is empty or names an object twice, if an id is unknown,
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
            item_ids: list[str], contained_plants: str = "keep"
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
            or names an object twice, if an id is unknown, a group member (address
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

            Fails (nothing changes) if the clipboard is empty. One undo removes every
            pasted object.

            Args:
                dx: Eastward offset of the pasted objects in cm (negative = west).
                dy: Northward offset of the pasted objects in cm (negative = south).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("paste_objects", dx=dx, dy=dy)
            )
            return CopiesResult(**result)
