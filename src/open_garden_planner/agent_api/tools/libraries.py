"""Agent API tools: the libraries the app keeps outside the plan (#822, ADR-084).

Plant lists and favourites, the seed inventory and the custom plants. They live in the
app's data folder, are shared by every plan and are NOT on the undo stack: every write
here is declared ``effect="app_data"`` and says so in its description. The Plant Lists
panel, the Seed Inventory tab and the Manage Custom Plants dialog call the same
operations (``ui/operations/libraries.py``), so what an agent changes shows there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import StrictBool, StrictFloat, StrictInt

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.library_schema import (
    CustomPlantListView,
    LibraryExportResult,
    LibraryImportResult,
    LibraryWriteResult,
    PlantListExport,
    PlantListsView,
    SeedPacketListView,
)
from open_garden_planner.core.agent.schema import ApplyCustomSpeciesResult
from open_garden_planner.services.agent.paths import read_path_rule, write_path_rule

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


#: The longest ``json_text`` ``import_plant_list`` takes (characters). The MCP transport
#: answers HTTP 413 to a request body over 4 MiB
#: (``mcp.server.transport_security.DEFAULT_MAX_REQUEST_BODY_SIZE``) before any tool runs. An
#: exported list is ASCII (``ensure_ascii``), which JSON-RPC escaping inflates by 1.1-1.2x, so
#: this stays under it for what ``export_plant_list`` returns; a text of mostly quotes or
#: escaped characters can still reach the transport's 413, which changes nothing either.
#: The GUI's Import has no transport and keeps the operation's own default.
MCP_IMPORT_MAX_CHARS = 3_000_000


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the library tools on ``r``."""

    # [plant lists] read tools
    @r.tool(effect="read", gate="open", toolset="library")
    async def list_plant_lists() -> PlantListsView:
        """List every plant list with its entries (#822).

        The same lists the Plant Lists panel shows and the garden://plant-lists
        resource returns: the reserved favourites list first (`is_favorites` true,
        id 'favorites'), then the user's lists by name. Each entry carries the
        `entry_id` the entry tools take and the `species_key` the species tools take.
        The lists are shared by every plan; they are not part of the open plan.

        Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_plant_lists"))
        return PlantListsView(**result)

    @r.tool(effect="read", gate="open", toolset="library")
    async def export_plant_list(list_id: str) -> PlantListExport:
        """Return the JSON text the Plant Lists panel's Export would save (#822).

        `json_text` is a complete document; pass it to import_plant_list to bring the
        list into the app again (as a new list). Nothing is written to disk. The
        import_plant_list tool takes at most 3 million characters, so a larger export
        can only be imported in the app (Plant Lists > Import).

        Fails if list_id is not the id of a plant list (see list_plant_lists).

        Read-only; no token required.

        Args:
            list_id: A list id from list_plant_lists ('favorites' is allowed).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("export_plant_list", list_id=list_id)
        )
        return PlantListExport(**result)

    # [seed inventory] and [custom plants] read tools
    @r.tool(effect="read", gate="open", toolset="library")
    async def list_seed_packets() -> SeedPacketListView:
        """List every seed packet of the seed inventory with all its fields (#822).

        The inventory is app-wide: every plan sees the same packets, and it is not part
        of the open plan. Sorted by species name. `quantity` 0 means the packet is used
        up. `viability` is 'good', 'reduced', 'expired' or 'unknown' for the current
        year. A packet's photo is attached in the app only (`has_photo` says whether
        there is one); no tool reads or sets the file.

        Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_seed_packets"))
        return SeedPacketListView(**result)

    @r.tool(effect="read", gate="open", toolset="library")
    async def list_custom_plants() -> CustomPlantListView:
        """List every custom plant of the library with its id and fields (#822).

        Custom plants are the species the user created or customised; they are shared
        by every plan and are not part of the open plan. `plant_id` is also the
        species key of the plant: add_plant_list_entry, set_favorite and insert_guild
        take it as a species key; set_species does not (it assigns bundled species
        only). The garden://species resource lists the bundled species only.

        Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_custom_plants"))
        return CustomPlantListView(**result)

    if r.writes_active:

        # [plant lists] write tools
        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=True, idempotent=False)
        async def create_plant_list(name: str, description: str = "") -> LibraryWriteResult:
            """Create an empty plant list (#822).

            NOT an undo step: plant lists are an app-wide library kept outside the plan,
            so undo does not reverse this call; delete_plant_list does. The list shows
            in the Plant Lists panel at once and is saved in the app's data folder.
            Two lists may share a name; each call makes a new list.

            Refused when name is empty or blank.

            This is a write tool and requires the Agent API token.

            Args:
                name: The list's name (up to 2000 characters).
                description: Optional free text.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("create_plant_list", name=name, description=description)
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def rename_plant_list(list_id: str, name: str) -> LibraryWriteResult:
            """Rename a plant list (#822).

            NOT an undo step (an app-wide library, outside the plan): rename it back to
            reverse it.

            Refused when list_id is not a list (see list_plant_lists); it is the
            reserved favourites list, which cannot be renamed; name is empty; or the
            list already has that name.

            This is a write tool and requires the Agent API token.

            Args:
                list_id: A list id from list_plant_lists.
                name: The new name (up to 2000 characters).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("rename_plant_list", list_id=list_id, name=name)
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def delete_plant_list(list_id: str) -> LibraryWriteResult:
            """Delete a plant list and all its entries (#822).

            NOT an undo step and not recoverable by undo (an app-wide library, outside
            the plan). export_plant_list first if the entries may be needed again.

            Refused when list_id is not a list, or it is the reserved favourites list,
            which cannot be deleted (empty it with remove_plant_list_entry or
            set_favorite instead).

            This is a write tool and requires the Agent API token.

            Args:
                list_id: A list id from list_plant_lists.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_plant_list", list_id=list_id)
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def add_plant_list_entry(
            list_id: str,
            species_key: str | None = None,
            item_id: str | None = None,
            note: str = "",
        ) -> LibraryWriteResult:
            """Add a species to a plant list, by catalogue key or from a plant in the plan (#822).

            Pass EXACTLY ONE of species_key and item_id. species_key names a species of
            the catalogue (a key from the garden://species resource or a custom plant's
            plant_id; a common name or alias such as 'Tomato' also works); item_id is a
            plant in the open plan, whose own species data is stored. The entry keeps a
            snapshot of the species, so it survives the plant being deleted.

            NOT an undo step (an app-wide library, outside the plan): remove_plant_list_entry
            reverses it. A species that is already in the list is not duplicated: its
            snapshot is refreshed and `note`, when given, replaces its note.

            Refused when list_id is not a list; neither or both of species_key and
            item_id are given; species_key matches nothing in the catalogue; item_id is
            not an object of the plan, or not a plant (TREE, SHRUB, PERENNIAL), or a
            plant with no species assigned; or the list already holds the species with
            the same data and note.

            This is a write tool and requires the Agent API token.

            Args:
                list_id: A list id from list_plant_lists ('favorites' is allowed).
                species_key: Catalogue species key, common name or alias. Omit when
                    item_id is given.
                item_id: UUID of a plant in the plan (from list_objects). Omit when
                    species_key is given.
                note: Optional note stored on the entry.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_plant_list_entry",
                    list_id=list_id,
                    species_key=species_key,
                    item_id=item_id,
                    note=note,
                )
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def update_plant_list_entry(
            list_id: str,
            entry_id: str,
            note: str | None = None,
            move_to_list_id: str | None = None,
            refresh_from_item_id: str | None = None,
        ) -> LibraryWriteResult:
            """Change a plant list entry's note, move it, or refresh its species data (#822).

            Pass at least one of note, move_to_list_id and refresh_from_item_id; they may
            be combined (the note and the refresh are applied first, the move last).
            `refresh_from_item_id` replaces the entry's stored species snapshot with the
            species data of a plant in the plan ('Update from plan'). A move puts the
            entry in the other list and removes a same-species entry that list already
            had.

            NOT an undo step (an app-wide library, outside the plan): a move is
            reversed by another move, a note by passing the old note.

            Refused when list_id or entry_id is unknown (see list_plant_lists); nothing
            is passed; move_to_list_id is unknown or is the entry's own list;
            refresh_from_item_id is not a plant of the plan or has no species; or the
            call would change nothing.

            This is a write tool and requires the Agent API token.

            Args:
                list_id: The list the entry is in now.
                entry_id: The entry's id from list_plant_lists.
                note: The new note (an empty string clears it), or omit to keep.
                move_to_list_id: The id of the list to move the entry to, or omit.
                refresh_from_item_id: UUID of a plant in the plan to copy the species
                    data from, or omit.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "update_plant_list_entry",
                    list_id=list_id,
                    entry_id=entry_id,
                    note=note,
                    move_to_list_id=move_to_list_id,
                    refresh_from_item_id=refresh_from_item_id,
                )
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def remove_plant_list_entry(list_id: str, entry_id: str) -> LibraryWriteResult:
            """Remove one entry from a plant list (#822).

            NOT an undo step (an app-wide library, outside the plan): add_plant_list_entry
            puts the species back.

            Refused when list_id or entry_id is unknown (see list_plant_lists).

            This is a write tool and requires the Agent API token.

            Args:
                list_id: The list the entry is in.
                entry_id: The entry's id from list_plant_lists.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "remove_plant_list_entry", list_id=list_id, entry_id=entry_id
                )
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def set_favorite(species_key: str, favorite: bool) -> LibraryWriteResult:
            """Put a species on the favourites list, or take it off (#822).

            The star of the plant search and the Plant Details panel. The result is the
            requested state: favorite=True adds the species to the reserved favourites
            list, favorite=False removes it. To take a species off that is no longer in
            the catalogue, pass the species_key shown in the favourites list.

            NOT an undo step (an app-wide library, outside the plan): call it again with
            the opposite value to reverse it.

            Refused when species_key matches no species of the catalogue (nor, for
            favorite=False, a favourite); or the species is already in the requested
            state.

            This is a write tool and requires the Agent API token.

            Args:
                species_key: Catalogue species key, common name or alias.
                favorite: True to make it a favourite, False to remove it.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_favorite", species_key=species_key, favorite=favorite)
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=True, idempotent=False)
        async def import_plant_list(json_text: str) -> LibraryWriteResult:
            """Import a plant list from the JSON text export_plant_list returns (#822).

            Always creates a NEW list (a fresh id, and a unique name: 'Name (1)' when the
            name is taken); the favourites list is never overwritten. The text is
            treated as untrusted: anything that is not a plant list is refused.

            NOT an undo step (an app-wide library, outside the plan): delete_plant_list
            removes the imported list. A repeat imports another copy.

            Refused when json_text is empty, not valid JSON, not a plant list (JSON of
            another shape or another document type), or over 3 million characters. A
            request body over 4 MiB (a text of mostly quotes or escapes can reach that
            below 3 million characters) is refused by the transport with HTTP 413 before
            the tool runs. Nothing is changed then.

            This is a write tool and requires the Agent API token.

            Args:
                json_text: The `json_text` of export_plant_list (the file the Export
                    button writes).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "import_plant_list", json_text=json_text, max_chars=MCP_IMPORT_MAX_CHARS
                )
            )
            return LibraryWriteResult(**result)

        # [seed inventory] write tools
        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=False)
        async def save_seed_packet(
            packet_id: str | None = None,
            species_name: str | None = None,
            variety: str | None = None,
            purchase_year: StrictInt | None = None,
            quantity: StrictFloat | StrictInt | None = None,
            quantity_unit: str | None = None,
            manufacturer: str | None = None,
            batch_number: str | None = None,
            species_id: str | None = None,
            germination_temp_min_c: StrictFloat | StrictInt | None = None,
            germination_temp_opt_c: StrictFloat | StrictInt | None = None,
            germination_temp_max_c: StrictFloat | StrictInt | None = None,
            germination_days_min: StrictInt | None = None,
            germination_days_max: StrictInt | None = None,
            light_germinator: StrictBool | None = None,
            cold_stratification: StrictBool | None = None,
            stratification_days: StrictInt | None = None,
            pre_treatment: str | None = None,
            notes: str | None = None,
            viability_shelf_life_override: StrictInt | None = None,
            clear_fields: list[str] | None = None,
        ) -> LibraryWriteResult:
            """Add a seed packet to the seed inventory, or change fields of one (#822).

            Without packet_id a NEW packet is added (species_name is required; purchase_year
            defaults to this year, quantity to 0, quantity_unit to 'seeds'). With
            packet_id (from list_seed_packets) only the fields you pass change; every
            other field, the packet's photo and its id stay. 'Mark as used' is
            quantity=0. To EMPTY a nullable field (the germination temperatures and
            days, light_germinator, stratification_days, species_id,
            viability_shelf_life_override) list its name in clear_fields.

            NOT an undo step: the seed inventory is app-wide and kept outside the plan,
            so undo does not reverse it; call this tool again with the old values. The
            Seed Inventory tab shows the change at once. Calling it WITHOUT packet_id
            adds another packet each time, so it is not idempotent.

            Refused when packet_id is unknown; a new packet has no species_name or an
            existing one is given an empty species_name; quantity_unit is not 'seeds' or
            'grams'; a number is negative or out of range (purchase_year 1950-2100,
            quantity 0-9999999, temperatures -20 to 60 degrees Celsius, days 0-365,
            stratification_days 1-365, viability_shelf_life_override 1-50 years); a name
            in clear_fields is not nullable or is also passed as a value; or an existing
            packet is given nothing to change. A refusal changes nothing.

            This is a write tool and requires the Agent API token.

            Args:
                packet_id: The packet to change, or omit to add a new one.
                species_name: Species name as the user would write it (e.g. 'Tomato').
                variety: Variety or cultivar.
                purchase_year: Year bought or harvested.
                quantity: Amount in quantity_unit; 0 marks it used up.
                quantity_unit: 'seeds' or 'grams'.
                manufacturer: Manufacturer or source.
                batch_number: Batch or lot number.
                species_id: Scientific name the packet is linked to.
                germination_temp_min_c: Minimum germination temperature in degrees Celsius.
                germination_temp_opt_c: Optimum germination temperature in degrees Celsius.
                germination_temp_max_c: Maximum germination temperature in degrees Celsius.
                germination_days_min: Fewest days to germinate.
                germination_days_max: Most days to germinate.
                light_germinator: True needs light, False needs dark.
                cold_stratification: True when cold stratification is needed.
                stratification_days: Days of stratification (1-365).
                pre_treatment: Other pre-treatment, e.g. 'scarify, soak 24h'.
                notes: Free text.
                viability_shelf_life_override: Shelf life in years the user measured for
                    this lot, instead of the bundled database value.
                clear_fields: Names of nullable fields to empty.
            """
            given = dict(locals())  # the parameters, before anything else is bound
            fields = {
                k: v for k, v in given.items()
                if k not in ("packet_id", "clear_fields", "providers", "r") and v is not None
            }
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "save_seed_packet",
                    packet_id=packet_id,
                    fields=fields,
                    clear_fields=clear_fields,
                )
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def delete_seed_packet(packet_id: str) -> LibraryWriteResult:
            """Delete a seed packet from the seed inventory (#822).

            NOT an undo step and not recoverable by undo (an app-wide library, outside
            the plan): save_seed_packet adds a new packet with the same values (it gets a
            new id). Plants in the plan that were linked to the packet keep the stale
            link; their Plant Details panel then shows 'No packet linked', and nothing
            else changes. The result's `detail` counts those plants.

            Refused when packet_id is unknown (see list_seed_packets).

            This is a write tool and requires the Agent API token.

            Args:
                packet_id: A packet id from list_seed_packets.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_seed_packet", packet_id=packet_id)
            )
            return LibraryWriteResult(**result)

        # [custom plants] write tools
        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=False)
        async def save_custom_plant(
            plant_id: str | None = None,
        scientific_name: str | None = None,
        common_name: str | None = None,
        family: str | None = None,
        genus: str | None = None,
        soil_type: str | None = None,
        flower_color: str | None = None,
        foliage_color: str | None = None,
        foliage_texture: str | None = None,
        description: str | None = None,
        cycle: str | None = None,
        growth_rate: str | None = None,
        permaculture_layer: str | None = None,
        flower_type: str | None = None,
        pollination_type: str | None = None,
        sun_requirement: str | None = None,
        water_needs: str | None = None,
        edible: StrictBool | None = None,
        flowering: StrictBool | None = None,
        functions: list[str] | None = None,
        edible_parts: list[str] | None = None,
        min_height_cm: StrictFloat | StrictInt | None = None,
        max_height_cm: StrictFloat | StrictInt | None = None,
        min_spread_cm: StrictFloat | StrictInt | None = None,
        max_spread_cm: StrictFloat | StrictInt | None = None,
        hardiness_zone_min: StrictInt | None = None,
        hardiness_zone_max: StrictInt | None = None,
        ph_min: StrictFloat | StrictInt | None = None,
        ph_max: StrictFloat | StrictInt | None = None,
        indoor_sow_start: StrictInt | None = None,
        indoor_sow_end: StrictInt | None = None,
        direct_sow_start: StrictInt | None = None,
        direct_sow_end: StrictInt | None = None,
        transplant_start: StrictInt | None = None,
        transplant_end: StrictInt | None = None,
        harvest_start: StrictInt | None = None,
        harvest_end: StrictInt | None = None,
        days_to_germination_min: StrictInt | None = None,
        days_to_germination_max: StrictInt | None = None,
        days_to_maturity_min: StrictInt | None = None,
        days_to_maturity_max: StrictInt | None = None,
        min_germination_temp_c: StrictFloat | StrictInt | None = None,
        seed_depth_cm: StrictFloat | StrictInt | None = None,
        prick_out_after_days: StrictInt | None = None,
        harden_off_days: StrictInt | None = None,
        frost_tolerance: str | None = None,
        nutrient_demand: str | None = None,
        n_demand: str | None = None,
        p_demand: str | None = None,
        k_demand: str | None = None,
            clear_fields: list[str] | None = None,
        ) -> LibraryWriteResult:
            """Add a custom plant to the library, or change fields of one (#822).

            Without plant_id a NEW custom plant is added (a scientific_name or a
            common_name is required; every other field is optional). With plant_id (from
            list_custom_plants) only the fields you pass change. To EMPTY a nullable
            field (a size, a hardiness zone, pH, a calendar week, a day count, a
            tolerance or a demand) list its name in clear_fields.

            NOT an undo step: the custom plants are app-wide and kept outside the plan,
            so undo does not reverse it; call this tool again with the old values.
            Plants ALREADY PLACED in a plan keep their own copy of the species data and
            are not rewritten; this tool never changes the plan. set_species assigns
            bundled species only; apply_custom_species gives an existing plant a custom
            one, and a custom plant also joins a plan through insert_guild (its plant_id
            is a valid species key there) or the app's own Load Custom Plant button. The
            result's `plant_id` is the species key of the plant. The library
            file is read back after the write; if it was not written the call is refused
            and nothing changes.

            Values are English keys, never translated. cycle: annual, biennial,
            perennial, unknown. growth_rate: slow, medium, fast, unknown.
            permaculture_layer: canopy, sub_canopy, shrub, herbaceous, ground_cover,
            root, vine, unknown. flower_type: hermaphrodite, monoecious, dioecious_male,
            dioecious_female, unknown. pollination_type: self_fertile,
            partially_self_fertile, self_sterile, triploid, unknown. sun_requirement:
            full_sun, partial_sun, partial_shade, full_shade, unknown. water_needs: low,
            medium, high, unknown. frost_tolerance: hardy, half-hardy, tender.
            nutrient_demand: heavy, medium, light, fixer. n_demand, p_demand, k_demand:
            high, medium, low, fixer. functions: any of nitrogen_fixer,
            dynamic_accumulator, pollinator_attractor, pest_deterrent, ground_cover,
            mulch_maker, windbreak, hedgerow, animal_feed, medicinal, dye, fiber. Sizes
            are centimetres. The sowing, transplant and harvest fields are WEEKS relative
            to the plan's last spring frost; negative is before it.

            Refused when plant_id is unknown; a new plant has no name; a value is not one
            of the keys above or is out of range (a negative size, a hardiness zone
            outside 1-13, a pH outside 0-14); a minimum is above its maximum; a name in
            clear_fields is not nullable or is also passed; or the write was lost. A
            refusal changes nothing.

            This is a write tool and requires the Agent API token.

            Args:
                plant_id: The custom plant to change, or omit to add a new one.
                scientific_name: Latin name.
                common_name: Everyday name.
                family: Botanical family.
                genus: Botanical genus.
                soil_type: Free text, e.g. 'Light (sandy), medium'.
                flower_color: Flower colour, free text.
                foliage_color: Foliage colour, free text.
                foliage_texture: Foliage texture, free text.
                description: Free text.
                cycle: 'annual', 'biennial', 'perennial' or 'unknown'.
                growth_rate: 'slow', 'medium', 'fast' or 'unknown'.
                permaculture_layer: A permaculture layer key (see above).
                flower_type: A flower type key (see above).
                pollination_type: A pollination key (see above).
                sun_requirement: A sun key (see above).
                water_needs: 'low', 'medium', 'high' or 'unknown'.
                edible: True when parts of it can be eaten.
                flowering: True when it flowers.
                functions: Recorded permaculture functions (keys above); replaces the list.
                edible_parts: Edible parts, e.g. ['leaves', 'roots']; replaces the list.
                min_height_cm: Mature height, minimum, centimetres.
                max_height_cm: Mature height, maximum, centimetres.
                min_spread_cm: Mature spread, minimum, centimetres.
                max_spread_cm: Mature spread, maximum, centimetres.
                hardiness_zone_min: USDA hardiness zone, coldest (1-13).
                hardiness_zone_max: USDA hardiness zone, warmest (1-13).
                ph_min: Soil pH, lowest (0-14).
                ph_max: Soil pH, highest (0-14).
                indoor_sow_start: Weeks from the last spring frost the indoor sowing starts.
                indoor_sow_end: Weeks from the last spring frost the indoor sowing ends.
                direct_sow_start: Weeks from the last spring frost direct sowing starts.
                direct_sow_end: Weeks from the last spring frost direct sowing ends.
                transplant_start: Weeks from the last spring frost transplanting starts.
                transplant_end: Weeks from the last spring frost transplanting ends.
                harvest_start: Weeks from the last spring frost the harvest starts.
                harvest_end: Weeks from the last spring frost the harvest ends.
                days_to_germination_min: Fewest days to germinate.
                days_to_germination_max: Most days to germinate.
                days_to_maturity_min: Fewest days to maturity.
                days_to_maturity_max: Most days to maturity.
                min_germination_temp_c: Lowest germination temperature in degrees Celsius.
                seed_depth_cm: Sowing depth in centimetres.
                prick_out_after_days: Days after indoor sowing to prick out.
                harden_off_days: Days of hardening off.
                frost_tolerance: 'hardy', 'half-hardy' or 'tender'.
                nutrient_demand: 'heavy', 'medium', 'light' or 'fixer'.
                n_demand: Nitrogen demand: 'high', 'medium', 'low' or 'fixer'.
                p_demand: Phosphorus demand: 'high', 'medium', 'low' or 'fixer'.
                k_demand: Potassium demand: 'high', 'medium', 'low' or 'fixer'.
                clear_fields: Names of nullable fields to empty.
            """
            given = dict(locals())  # the parameters, before anything else is bound
            fields = {
                k: v for k, v in given.items()
                if k not in ("plant_id", "clear_fields", "providers", "r") and v is not None
            }
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "save_custom_plant",
                    plant_id=plant_id,
                    fields=fields,
                    clear_fields=clear_fields,
                )
            )
            return LibraryWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False)
        async def apply_custom_species(
            item_id: str, plant_id: str
        ) -> ApplyCustomSpeciesResult:
            """Give an existing plant a custom-plant library species (one undoable step).

            This is the second half of the app's species-field edit (the first half is
            save_custom_plant, whose library write is not undoable): the record of
            `plant_id` (from list_custom_plants) is merged with the planting calendar and
            assigned here as one undo step. The plant KEEPS its id, its own records and
            its links (notes, dates, seed packet, tasks); only its species data, its
            species name and picture and, when the footprint followed the old species
            size, its radius change. A manual spacing override or a measured current
            spread keeps the footprint; otherwise the footprint adopts the record's
            mature spread. The result reports the changed_fields, the new radius_cm and
            the custom-library record (plant_id).

            To give a plant a bundled species use set_species; an online record is
            applied with apply_online_species. To edit a plant's species fields, edit the
            custom record with save_custom_plant and then call this tool with its
            plant_id.

            Fails, and nothing changes, if plant_id is not a custom plant; the object is
            not a plant (TREE, SHRUB or PERENNIAL); it is on a locked layer, is a group
            member, has a geometric constraint, or already has exactly this record
            (unchanged). A refused call changes nothing.

            One Ctrl+Z (or the undo tool) restores the plant's previous species data and
            footprint. The plant is not created or deleted: its id does not change.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                plant_id: The custom-plant id from list_custom_plants.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "apply_custom_species", item_id=item_id, plant_id=plant_id
                )
            )
            return ApplyCustomSpeciesResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=False, idempotent=True)
        async def delete_custom_plant(plant_id: str) -> LibraryWriteResult:
            """Delete a custom plant from the library (#822).

            NOT an undo step and not recoverable by undo (an app-wide library, outside
            the plan): save_custom_plant adds it again (with a new id). Plants already
            placed in a plan keep their own copy of the species data. NOTE that opening
            a plan that holds such a plant puts its copy back into the library, as the
            app always does for a custom plant a plan carries.

            Refused when plant_id is unknown (see list_custom_plants), or the file could
            not be updated.

            This is a write tool and requires the Agent API token.

            Args:
                plant_id: A plant_id from list_custom_plants.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_custom_plant", plant_id=plant_id)
            )
            return LibraryWriteResult(**result)

        # -- the whole library as one .ogplib file (#767) -------------------------------

        @r.tool(effect="file", gate="write_token", toolset="library",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".ogplib"))
        async def export_library(file_path: str | None = None) -> LibraryExportResult:
            """Export the whole user-authored library as one .ogplib archive (#767).

            The archive is a ZIP holding manifest.json and one JSON document per store:
            custom plants, seed inventory, custom companion rules, guild templates, plan
            templates and plant lists. Settings, caches, logs and plans are NOT included.
            It writes a file at the given path; the stores and the plan are unchanged,
            and it is not an undo step.

            Args:
                file_path: Optional destination path (the .ogplib suffix is applied if
                    omitted). Omit for "Open Garden Planner Library.ogplib" next to the
                    open plan or in Documents. The parent folder must exist.
                    {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("export_library", file_path=file_path)
            )
            return LibraryExportResult(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="library",
                additive=True, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def import_library(file_path: str) -> LibraryImportResult:
            """Merge a .ogplib library archive into the user's library (#767).

            Import merges and never replaces: every existing entry is kept, and an
            imported entry whose id already exists is skipped (companion rules by plant
            pair, plan templates by file name). The whole archive is validated before
            anything is written; a repeat call adds nothing and changes nothing. The
            result reports how many entries were added and skipped per store.

            NOT an undo step: the libraries are app-wide and outside the plan.

            Fails, changing nothing, if file_path is not an existing file, is too large,
            is not an .ogplib archive, has an unsupported format version, contains
            unsafe entry paths or duplicate/encrypted entries, or any store document
            fails its loader validation.

            This is a write tool and requires the Agent API token.

            Args:
                file_path: Path of the .ogplib archive to read. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("import_library", file_path=file_path)
            )
            return LibraryImportResult(**result)
