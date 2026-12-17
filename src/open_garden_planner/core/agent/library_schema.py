"""Agent API shapes for the app-wide libraries and the guilds (#822, ADR-084).

The plant lists, the seed inventory, the custom plants and the guild templates live in
the app's data folder, outside the plan file. Like ``schema.py`` these shapes are a
contract for agents, decoupled from the files. Field descriptions are English on purpose
(agents read them). No shape carries a path on disk: ids are enough.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LibraryExportResult(BaseModel):
    """Outcome of exporting the whole user library as one ``.ogplib`` file."""

    file_path: str = Field(description="Absolute path of the .ogplib archive written.")
    format: Literal["ogplib"] = Field(description="Always 'ogplib'.")
    counts: dict[str, int] = Field(
        description="Number of exported entries per store: custom_plants, seed_inventory, "
        "companion_rules, guild_templates, plan_templates and plant_lists."
    )


class LibraryImportResult(BaseModel):
    """Outcome of merging a ``.ogplib`` file into the user's library."""

    action: Literal["import_library"] = Field(description="Always 'import_library'.")
    file_path: str = Field(description="Absolute path of the .ogplib archive read.")
    format: Literal["ogplib"] = Field(description="Always 'ogplib'.")
    added: dict[str, int] = Field(
        description="Number of entries added per store: custom_plants, seed_inventory, "
        "companion_rules, guild_templates, plan_templates and plant_lists."
    )
    skipped: dict[str, int] = Field(
        description="Number of entries skipped because their id (or plant pair or file "
        "name) already existed, per store."
    )
    total_added: int = Field(description="Sum of added entries over all stores.")
    total_skipped: int = Field(description="Sum of skipped entries over all stores.")


class LibraryWriteResult(BaseModel):
    """Outcome of a write on a library kept outside the plan (not an undo step)."""

    action: str = Field(description="The tool that ran, for example 'create_plant_list'.")
    undoable: bool = Field(
        default=False,
        description="Always false: the libraries are app-wide, not part of the plan, so "
        "Ctrl+Z / undo does not reverse the call. Reverse it with the matching tool.",
    )
    list_id: str | None = Field(
        default=None, description="The plant list the call created or changed, if any."
    )
    entry_id: str | None = Field(
        default=None, description="The plant list entry the call added or changed, if any."
    )
    packet_id: str | None = Field(
        default=None, description="The seed packet the call added or changed, if any."
    )
    plant_id: str | None = Field(
        default=None,
        description="The custom plant the call added or changed, if any. It is also the "
        "plant's species key for add_plant_list_entry, set_favorite and insert_guild "
        "(set_species assigns bundled species only).",
    )
    template_id: str | None = Field(
        default=None, description="The guild template the call saved, if any."
    )
    detail: str = Field(
        default="",
        description="A short sentence about what happened, for example that an entry was "
        "already in the list and only its snapshot was refreshed.",
    )


class PlantListEntryView(BaseModel):
    """One species in a plant list."""

    entry_id: str = Field(description="Stable id of the entry; the entry tools take it.")
    species_key: str = Field(
        description="Canonical lowercase species key (source id, else scientific name, else "
        "common name)."
    )
    common_name: str = Field(description="Common name of the stored snapshot, or ''.")
    scientific_name: str = Field(description="Scientific name of the stored snapshot, or ''.")
    note: str = Field(description="The note on the entry, or ''.")
    added_at: str = Field(description="ISO timestamp the entry was added.")


class PlantListView(BaseModel):
    """One plant list."""

    list_id: str = Field(description="Stable id; 'favorites' is the reserved favourites list.")
    name: str = Field(description="The list's name.")
    description: str = Field(description="The list's description, or ''.")
    is_favorites: bool = Field(
        description="True for the reserved favourites list, which cannot be renamed or deleted."
    )
    entries: list[PlantListEntryView] = Field(description="The species in the list.")


class PlantListsView(BaseModel):
    """Every plant list, the favourites first, the others by name."""

    lists: list[PlantListView] = Field(description="The favourites list first.")


class PlantListExport(BaseModel):
    """The JSON text the Plant Lists panel's Export would save."""

    list_id: str = Field(description="The list that was exported.")
    name: str = Field(description="The list's name.")
    json_text: str = Field(
        description="The complete export, a JSON document; pass it to import_plant_list "
        "to import it as a new list."
    )


class SeedPacketView(BaseModel):
    """One seed packet with every stored field."""

    packet_id: str = Field(description="Stable id of the packet.")
    species_id: str | None = Field(description="Scientific name the packet is linked to, or null.")
    species_name: str = Field(description="Species name as the user entered it.")
    variety: str = Field(description="Variety or cultivar, or ''.")
    purchase_year: int = Field(description="Year bought or harvested.")
    manufacturer: str = Field(description="Manufacturer or source, or ''.")
    batch_number: str = Field(description="Batch or lot number, or ''.")
    quantity: float = Field(description="Amount left, in quantity_unit; 0 means used up.")
    quantity_unit: str = Field(description="'seeds' or 'grams'.")
    germination_temp_min_c: float | None = Field(description="Degrees Celsius, or null.")
    germination_temp_opt_c: float | None = Field(description="Degrees Celsius, or null.")
    germination_temp_max_c: float | None = Field(description="Degrees Celsius, or null.")
    germination_days_min: int | None = Field(description="Days, or null.")
    germination_days_max: int | None = Field(description="Days, or null.")
    light_germinator: bool | None = Field(
        description="True: needs light; false: needs dark; null: indifferent."
    )
    cold_stratification: bool = Field(description="True when cold stratification is needed.")
    stratification_days: int | None = Field(description="Days of stratification, or null.")
    pre_treatment: str = Field(description="Other pre-treatment (scarify, soak), or ''.")
    notes: str = Field(description="Free text, or ''.")
    has_photo: bool = Field(description="True when a photo is attached (set in the app only).")
    created_date: str = Field(description="ISO date the record was made, or ''.")
    viability_shelf_life_override: int | None = Field(
        description="Years of shelf life the user set for this lot, or null for the "
        "bundled database value."
    )
    viability: str = Field(
        description="'good', 'reduced', 'expired' or 'unknown' for the current year."
    )


class SeedPacketListView(BaseModel):
    """The seed inventory, sorted by species name."""

    packets: list[SeedPacketView] = Field(description="Every packet.")


class CustomPlantView(BaseModel):
    """One custom plant: its id and every species field."""

    plant_id: str = Field(
        description="Stable id; also the plant's species key for add_plant_list_entry, "
        "set_favorite and insert_guild."
    )
    species: dict[str, Any] = Field(
        description="Every species field with its stored value (the same names "
        "save_custom_plant takes, plus data_source, source_id, image_url, thumbnail_url, "
        "slug and raw_data)."
    )


class CustomPlantListView(BaseModel):
    """The custom plant library."""

    plants: list[CustomPlantView] = Field(description="Every custom plant.")


class GuildRoleView(BaseModel):
    """One role of a guild template."""

    function: str = Field(description="The plant function the role fills (a PlantFunction key).")
    count_min: int = Field(description="How many plants the role places at least.")
    ring_radius_cm: float | str = Field(
        description="Centimetres from the centre, or 'canopy_edge' for the centre plant's "
        "own mature spacing."
    )
    suggested_species: list[str] = Field(description="Species keys, the first is the default.")


class GuildTemplateView(BaseModel):
    """One guild template, bundled or the user's own."""

    template_id: str = Field(description="Stable id.")
    version: int = Field(description="Template version.")
    name: str = Field(description="Name in English.")
    description: str = Field(description="Description in English, or ''.")
    centre: str = Field(
        description="A species key, or 'function:<function>' when any species with that "
        "function may be the centre."
    )
    roles: list[GuildRoleView] = Field(description="The roles around the centre.")
    license: str = Field(description="Licence of the template text.")
    attribution: str = Field(description="Attribution.")
    sources: list[str] = Field(description="Source references.")
    name_de: str = Field(description="German name, or ''.")
    description_de: str = Field(description="German description, or ''.")
    bundled: bool = Field(
        description="True for a template shipped with the app, which cannot be changed; "
        "false for the user's own."
    )


class GuildTemplateFileError(BaseModel):
    """A user template file the app could not load."""

    file: str = Field(description="The file's name (no folder).")
    reason: str = Field(description="Why it was skipped.")


class GuildTemplateListView(BaseModel):
    """Every guild template and the user files that failed to load."""

    templates: list[GuildTemplateView] = Field(description="Bundled and user templates.")
    errors: list[GuildTemplateFileError] = Field(
        description="User template files that were skipped, with the reason."
    )


class GuildMemberView(BaseModel):
    """One plant in a guild."""

    item_id: str = Field(description="The plant's id, as list_objects reports it.")
    role: str = Field(description="'centre' or the function the member fills.")
    species_key: str = Field(description="The plant's species key, or ''.")
    name: str = Field(description="The plant's display name, or ''.")


class GuildView(BaseModel):
    """One guild in the plan."""

    guild_id: str = Field(description="Stable id of the guild instance.")
    name: str = Field(description="The instance name the user gave it.")
    template_id: str = Field(description="The template it was inserted from.")
    centre_id: str = Field(description="Id of the centre plant.")
    centre: list[float] = Field(description="[x, y] of the centre in scene centimetres.")
    members: list[GuildMemberView] = Field(description="The centre first, then the members.")
    missing: dict[str, int] = Field(
        description="Function -> how many more plants the guild needs to cover it; empty "
        "when every role is covered."
    )
    complete: bool = Field(description="True when no role is missing.")


class GuildListView(BaseModel):
    """Every guild in the plan."""

    guilds: list[GuildView] = Field(description="Every guild; empty when there is none.")


class GuildWriteResult(BaseModel):
    """Outcome of a guild write on the plan (one undo step)."""

    action: str = Field(description="'insert_guild', 'add_to_guild' or 'remove_from_guild'.")
    undo_description: str = Field(
        description="The label of the ONE undo step the call pushed (the command's own "
        "label, in English)."
    )
    guild_id: str | None = Field(
        default=None, description="The guild the call created or changed; null after a removal."
    )
    item_ids: list[str] = Field(
        description="The plants the call created (insert_guild) or whose membership it "
        "changed, the centre first."
    )
    dissolved_guild_id: str | None = Field(
        default=None,
        description="Set when the call removed a CENTRE from its guild: the whole guild was "
        "dissolved in the same step (every member lost its link).",
    )
