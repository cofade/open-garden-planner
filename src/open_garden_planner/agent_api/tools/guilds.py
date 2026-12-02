"""Agent API tools: guild templates and guilds in the plan (#822, ADR-084).

A template is a JSON file (bundled, or the user's own in the app's data folder: saving
one is an app-wide write, not an undo step). A guild in the plan is plants that carry a
guild link: ``insert_guild``, ``add_to_guild`` and ``remove_from_guild`` are each ONE undo
step, the same as the Insert Guild dialog and the right-click entries
(``ui/operations/guilds.py``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import StrictFloat, StrictInt

from open_garden_planner.core.agent.library_schema import (
    GuildListView,
    GuildRoleView,
    GuildTemplateListView,
    GuildWriteResult,
    LibraryWriteResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the guild tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_guilds() -> GuildListView:
        """List every guild in the open plan (#822).

        Each guild has its `guild_id`, the instance `name`, the `template_id` it came
        from, the centre plant (`centre_id` and its `centre` position [x, y] in scene
        centimetres, y grows NORTH) and its `members` (the centre first). A member's
        `item_id` is the plant's own id; `top_level_id` is the id of the group the plant
        is in, or the same id when it is not in a group (the object tools take that one).
        `missing` maps a function to how many more plants the guild needs to cover it
        (counted from the plants' recorded functions), and `complete` is true when
        nothing is missing. Computed now, not from the panel's delayed list.

        Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_guilds"))
        return GuildListView(**result)

    if r.writes_active:

        @r.tool(effect="read", gate="write_token", toolset="garden")
        async def list_guild_templates() -> GuildTemplateListView:
            """List every guild template, bundled and the user's own (#822).

            A guild is a centre plant with member plants in rings around it, one ring per
            role; a template is its recipe. Each template has an `id` (the `template_id`
            insert_guild takes), a `centre` (a species key, or 'function:<function>' when any
            species with that recorded function may be the centre), its `roles` (the function
            each member fills, how many plants at least, the ring radius in centimetres or
            'canopy_edge', and the suggested species keys, the first being the default) and
            `bundled` (true for a template shipped with the app, which cannot be changed).
            `errors` lists user template files the app could not load, with the reason.

            Read-only. Needs the write token: `errors` names files on this computer.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("list_guild_templates"))
            return GuildTemplateListView(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def insert_guild(
            template_id: str,
            name: str,
            x: StrictFloat | StrictInt | None = None,
            y: StrictFloat | StrictInt | None = None,
            centre_species: str | None = None,
            existing_centre_id: str | None = None,
            selections: dict[str, str] | None = None,
        ) -> GuildWriteResult:
            """Insert a guild from a template: a centre plant and its members (one undoable step).

            Plants > Insert guild: the centre at (x, y) and the members in rings around
            it as the template says, every plant linked to the new guild. ONE call is ONE
            undo step: a single Ctrl+Z removes the whole guild. The same checks as the
            dialog run before anything changes.

            Position: x and y are the centre in SCENE centimetres, origin at the
            south-west corner, x grows east, y grows NORTH. They are ignored (and may be
            omitted) when existing_centre_id is given: that plant, already in the plan,
            becomes the centre and only the members are created around it.

            Species: the centre is the template's centre species, or centre_species when
            the template only names a function ('function:...') or you want another
            eligible one. selections maps a role (a function key from the template's
            roles) to the species key to use for that role instead of the first suggested
            one. Species keys come from garden://species or list_custom_plants; a common
            name also works.

            Refused, leaving the plan and the undo stack untouched, when template_id is
            unknown (see list_guild_templates); name is empty; x and y are missing; a
            species is not in the catalogue or does not record the function its role
            needs; the plants would not fit on the canvas; a layer the plants go on is
            hidden or locked; existing_centre_id is not a plant of the plan or already
            belongs to a guild.

            This is a write tool and requires the Agent API token.

            Args:
                template_id: A template id from list_guild_templates.
                name: The instance name of this guild (shown on the plan).
                x: Centre east-west position in scene cm (omit with existing_centre_id).
                y: Centre north-south position in scene cm, positive north.
                centre_species: Species key for the centre, or omit for the template's.
                existing_centre_id: UUID of a plant in the plan to use as the centre.
                selections: Role -> species key overrides for the members.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "insert_guild",
                    template_id=template_id,
                    name=name,
                    x=x,
                    y=y,
                    centre_species=centre_species,
                    existing_centre_id=existing_centre_id,
                    selections=selections,
                )
            )
            return GuildWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def add_to_guild(item_id: str, guild_id: str, role: str) -> GuildWriteResult:
            """Make a plant a member of a guild with an intended role (one undoable step).

            The right-click 'Add to guild' entry. The plant keeps its place; only its
            guild link is set (it leaves a guild it was in). `role` is the plant FUNCTION
            it is meant to fill; whether the guild's roles are covered is counted from the
            functions the plants record (see list_guilds, `missing`). If the plant is the
            CENTRE of another guild, that guild is dissolved in the same step: every
            member of it loses its link (`dissolved_guild_id` says so). A single Ctrl+Z
            restores everything.

            Refused, leaving the plan and the undo stack untouched, when item_id is not an
            object of the plan or not a plant (TREE, SHRUB, PERENNIAL); guild_id is not a
            guild of the plan (see list_guilds); role is not a plant function
            (nitrogen_fixer, dynamic_accumulator, pollinator_attractor, pest_deterrent,
            ground_cover, mulch_maker, windbreak, hedgerow, animal_feed, medicinal, dye,
            fiber); the plant is the centre of that very guild; or it already has that
            role in that guild.

            This is a write tool and requires the Agent API token.

            Args:
                item_id: UUID of the plant.
                guild_id: A guild_id from list_guilds.
                role: The function the plant fills in the guild.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_to_guild", item_id=item_id, guild_id=guild_id, role=role
                )
            )
            return GuildWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def remove_from_guild(item_id: str) -> GuildWriteResult:
            """Take a plant out of its guild (one undoable step).

            The right-click 'Remove from guild' entry; the plant stays where it is.
            Removing the CENTRE dissolves the whole guild in the same step: every member
            loses its link (`dissolved_guild_id` says so). A single Ctrl+Z restores the
            links.

            Refused, leaving the plan and the undo stack untouched, when item_id is not an
            object of the plan or not a plant, or the plant is in no guild.

            This is a write tool and requires the Agent API token.

            Args:
                item_id: UUID of the plant.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("remove_from_guild", item_id=item_id)
            )
            return GuildWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def save_guild_template(
            template_id: str,
            name: str,
            centre: str,
            roles: list[GuildRoleView],
            license: str,
            attribution: str,
            version: StrictInt = 1,
            description: str = "",
            sources: list[str] | None = None,
            name_de: str = "",
            description_de: str = "",
            replace_existing: bool = False,
        ) -> LibraryWriteResult:
            """Save a guild template of your own (#822).

            NOT an undo step: templates are an app-wide library kept in the app's data
            folder, outside the plan; undo does not reverse the call. There is no tool
            that deletes a template (the app has no delete either). A template you save
            shows in list_guild_templates at once, and in the Insert guild dialog the
            next time it opens or its Reload button is pressed. Plans that already hold a
            guild keep their own copy of its template.

            `centre` is a species key from the catalogue (garden://species or a custom
            plant's id) or 'function:<function>'. Each role needs a `function` (a plant
            function key), `count_min` (a whole number from 1; a guild may place at most
            200 plants including the centre), `ring_radius_cm` (centimetres from the
            centre, or the text 'canopy_edge') and `suggested_species` (at least one
            catalogue species key that records that function; the first is the default).
            One role per function.

            Refused, leaving the library untouched, when template_id is the id of a
            BUNDLED template (use a new id) or of one of yours and replace_existing is not
            true; the template is not valid (a bad id, an unknown function, a repeated
            function, a non-positive count or radius); the centre or a suggested species is
            not in the catalogue or lacks the function its role needs; or a role has no
            suggested species.

            This is a write tool and requires the Agent API token.

            Args:
                template_id: Letters, numbers, dots, underscores or hyphens (up to 100).
                name: English name.
                centre: Centre species key, or 'function:<function>'.
                roles: The roles around the centre.
                license: Licence of the template text, e.g. 'CC-BY-SA-4.0'.
                attribution: Who made the template.
                version: Template version, 1 or more.
                description: English description.
                sources: Source references.
                name_de: German name, or ''.
                description_de: German description, or ''.
                replace_existing: True to overwrite your own template with this id.
            """
            template = {
                "id": template_id,
                "version": version,
                "name": name,
                "description": description,
                "centre": centre,
                "roles": [role.model_dump() for role in roles],
                "license": license,
                "attribution": attribution,
                "sources": sources or [],
                "name_de": name_de,
                "description_de": description_de,
            }
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "save_guild_template", template=template, replace_existing=replace_existing
                )
            )
            return LibraryWriteResult(**result)
