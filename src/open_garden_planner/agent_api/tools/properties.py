"""Agent API tools: object properties, type change, plant details (#816) and object height (#1043)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import anyio
from pydantic import StrictFloat, StrictInt

from open_garden_planner.core.agent.schema import (
    ObjectProperties,
    PlantDetails,
    PlantSpeciesWriteResult,
    PropertyWriteResult,
    SetObjectHeightResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the property tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_object_properties(item_id: str) -> ObjectProperties:
        """Every property this object has, with its current value, type, limits or allowed values.

        These are the properties the app's Properties panel edits (name, label,
        colours, fill pattern, stroke, grid, soil depth, container, height, roof,
        spacing, text and font, ...); set them with set_object_properties using
        the same keys. Colours are '#RRGGBB' or '#RRGGBBAA'. Lengths are in
        centimetres whatever unit the user displays, except a shape's
        stroke_width, which is in pixels (a line's is in cm). A null value means
        automatic where the property allows null. 'object_types' lists the
        types change_object_type accepts for this object.

        Position, size, rotation, layer, stacking order and the bed link are not
        listed here; they have their own tools (set_object_position,
        resize_object, rotate_object, set_object_layer, arrange_object,
        set_parent_bed). A plant's own details are read with get_plant_details.
        Arcs, bezier curves and helper (construction) lines and circles are
        accepted (reporting whatever editable properties they expose, if any).

        Args:
            item_id: The object's stable UUID (from list_objects/get_object).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_object_properties", item_id=item_id)
        )
        return ObjectProperties(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_plant_details(item_id: str) -> PlantDetails:
        """One plant's details, as the app's Plant Details panel shows them.

        'instance' holds this plant's own fields (variety, measured current
        height and spread in cm, notes, custom fields, seed packet id),
        'dates' its planting and removal dates, 'traits' its permaculture layer
        and functions, and 'species' this plant's copy of its species data
        (read only here). Change the first three with set_plant_details; choose
        a different species with set_species.

        Fails if the object is not a plant (a TREE, SHRUB or PERENNIAL).

        Args:
            item_id: The plant's stable UUID (from list_objects/get_object).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_plant_details", item_id=item_id)
        )
        return PlantDetails(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_object_properties(
            item_ids: list[str], properties: dict[str, Any]
        ) -> PropertyWriteResult:
            """Set one or more properties on every listed object (one undoable step).

            The keys and their allowed values come from list_object_properties,
            for example {"name": "North bed", "fill_color": "#4CAF50"}. Colours
            are '#RRGGBB' or '#RRGGBBAA'; lengths are centimetres whatever unit
            the user displays (a shape's stroke_width is pixels); choices are
            written by name ("GRASS"). null means
            automatic where a property allows it. A path/fence preset
            (path_fence_style) also sets the line's colour and width; stroke
            values in the same call are applied on top of the preset.

            A member of a group (its id is in get_object(group, raw=True)'s
            children) takes its own properties, as in the app's drill-down; its
            layer stays its group's.

            The whole call is refused, and nothing changes, if any object lacks
            any of the keys, any value is invalid or out of range, nothing would
            change, or an object is on a locked layer (unlock it with
            set_layer_property(layer_id, locked=False)) or is a journal pin.
            Arcs, bezier curves and construction lines/circles are accepted for
            the keys list_object_properties reports on them (or refused if a key
            does not apply).
            One Ctrl+Z (or the undo tool) undoes the whole call, for every object.

            Args:
                item_ids: The objects' stable UUIDs (from list_objects/get_object).
                properties: Property keys (from list_object_properties) to new
                    values; every listed object must have every key.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_object_properties", item_ids=item_ids, properties=properties
                )
            )
            return PropertyWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def change_object_type(item_ids: list[str], object_type: str) -> PropertyWriteResult:
            """Change the type of every listed object (one undoable step).

            WARNING: a shape's fill and stroke are reset to the new type's
            default style, exactly as when the user changes the type in the app;
            a custom colour or pattern is lost (one undo brings it back). A line
            takes the new type's line look. A shape that becomes a ridge-bearing
            building (list_creatable_types' notes name those types) gains its
            linked roof ridge in the same step, and one that stops being one
            loses it.

            The allowed types depend on the object's shape: list_object_properties
            names them ('object_types'). Objects that already have the type are
            left unchanged. Fails, and nothing changes, if a type is not allowed
            for one of the objects (including arcs, bezier curves and
            construction lines/circles), every object already has it, or an object is
            on a locked layer, is a journal pin or is a member of a group.
            One Ctrl+Z (or the undo tool) undoes the whole call.

            Args:
                item_ids: The objects' stable UUIDs (from list_objects/get_object).
                object_type: The new type's name, one of the object's
                    'object_types' from list_object_properties.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "change_object_type", item_ids=item_ids, object_type=object_type
                )
            )
            return PropertyWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_plant_details(item_id: str, details: dict[str, Any]) -> PropertyWriteResult:
            """Set one plant's own details, dates and traits (one undoable step).

            Allowed keys: variety_cultivar, notes and seed_packet_id (text);
            current_height_cm and current_spread_cm (measured size, 0 to 10000
            cm); custom_fields (an object of text to text, which replaces the
            plant's custom fields; {} removes them); planting_date and removal_date (ISO
            'YYYY-MM-DD'; the removal must follow the planting and both must
            lie in the plan's date range); permaculture_layer (one of canopy,
            sub_canopy, shrub, herbaceous, ground_cover, root, vine, unknown) and
            functions (a list, possibly empty, of nitrogen_fixer,
            dynamic_accumulator, pollinator_attractor, pest_deterrent,
            ground_cover, mulch_maker, windbreak, hedgerow, animal_feed,
            medicinal, dye, fiber). For the fields and dates, null, an empty text
            or 0 for a size removes the value. Species fields are set with
            set_plant_species_fields; choose a different species with set_species
            or apply_custom_species.

            The whole call is refused, and nothing changes, if a key is unknown, a
            value is invalid, nothing would change, or the object is not a plant
            (TREE, SHRUB or PERENNIAL) or is on a locked layer. One Ctrl+Z (or the
            undo tool) undoes the whole call.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                details: Detail keys (listed above) to new values.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_plant_details", item_id=item_id, details=details)
            )
            return PropertyWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False)
        async def set_plant_species_fields(
            item_id: str, fields: dict[str, Any]
        ) -> PlantSpeciesWriteResult:
            """Change one placed plant's own species fields (one undoable step).

            These are the fields the app's Plant Details panel edits on the plant's own
            copy of its species record (not the app-wide library): common_name,
            scientific_name and family (text); cycle, flower_type, pollination_type,
            sun_requirement and water_needs (choices); max_height_cm and max_spread_cm
            (mature size in cm, 0 or null clears); hardiness_zone_min and
            hardiness_zone_max (whole zones, 0 or null clears); edible (true/false);
            edible_parts (a list of text, for example ["fruit", "leaves"]); ph_min and
            ph_max (0 to 14, 0 or null clears); n_demand, p_demand and k_demand
            (high, medium, low, fixer, or null); nutrient_demand (heavy, medium,
            light, fixer, or null).

            Values are English keys, never translated. cycle: annual, biennial,
            perennial, unknown. flower_type: hermaphrodite, monoecious, dioecious_male,
            dioecious_female, unknown. pollination_type: self_fertile,
            partially_self_fertile, self_sterile, triploid, unknown. sun_requirement:
            full_sun, partial_sun, partial_shade, full_shade, unknown. water_needs: low,
            medium, high, unknown.

            The edit is saved to the custom-plant library too, exactly as the panel does
            (an API-sourced record becomes a custom plant). That library write is NOT an
            undo step: it is app-wide and shared by every plan. When max_spread_cm
            changes and the drawn footprint follows the species size, the footprint is
            resized about its centre in the same step; a manual spacing override or a
            measured current spread keeps the footprint. The result names the changed
            fields, the new radius and the custom-library record (custom_plant_id).

            Fails, and nothing changes in the plan, if a field is unknown, a value is
            invalid or out of range, the object is not a plant (TREE, SHRUB or
            PERENNIAL), it is on a locked layer, it has no species data yet (give it one
            with set_species or apply_custom_species), or the fields already have these
            values (unchanged).

            One Ctrl+Z (or the undo tool) restores the plant's species data and
            footprint; it does not undo the library record. To give the plant a
            different species record, use set_species or apply_custom_species.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                fields: Species fields (listed above) to new values; a field left out
                    keeps its value.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_plant_species_fields", item_id=item_id, fields=fields
                )
            )
            return PlantSpeciesWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_object_height(
            item_id: str, height_cm: StrictFloat | StrictInt | None
        ) -> SetObjectHeightResult:
            """Set, or clear, an object's explicit VERTICAL height in cm.

            This is the height the 3D view and the sun/shade study extrude and
            cast from (what get_object_height reads), NOT the 2D footprint size
            (resize_object). Pass height_cm greater than 0 and at most 5000 to
            set it (source becomes 'custom'); pass null to clear the override so
            the height falls back to the container fill, plant growth/measured/
            species height or the type default. 0, negative, NaN and over-range
            values are refused with the valid range. A boolean or a string is
            refused as not a number. A fraction of a centimetre is kept as given;
            the Properties panel shows whole centimetres.

            One undo step, the same as editing "Object height" in the Properties
            panel. Setting the value the object already has changes nothing
            (changed=false, no undo step). The result echoes the explicit value,
            the previous explicit value and the NEW resolved height with its
            source and plan date, exactly as get_object_height would report.

            Fails if the id is unknown, the object is a group member, a journal
            pin, an arc, Bezier curve or construction line/circle (no vertical
            height), on a locked layer, or has no footprint to give a height to
            (for example a text note). Example:
            set_object_height("<house id>", 520) -> height_cm 520, source custom.

            Args:
                item_id: The object's stable UUID (from list_objects/get_object).
                height_cm: Vertical height in cm (0 < h <= 5000), or null to clear.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_object_height", item_id=item_id, height_cm=height_cm
                )
            )
            return SetObjectHeightResult(**result)
