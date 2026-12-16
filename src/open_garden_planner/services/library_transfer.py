"""Export and import the user-authored library as one ``.ogplib`` archive (#767).

The archive is a ZIP file with a ``manifest.json`` and one JSON document per library
store:

* ``custom_plants.json`` — the custom plant library;
* ``seed_inventory.json`` — the seed packets;
* ``custom_companion_rules.json`` — the user's companion planting rules;
* ``guild_templates.json`` — the user's own guild templates;
* ``plan_templates.json`` — the user's own plan templates (``.ogp`` JSON);
* ``plant_lists.json`` — the plant lists and favourites.

Settings, caches, logs and plans are deliberately not included. Import is strict and
merge-only: the whole archive is validated against each store's model before anything
is written, and existing entries are kept (ids already present are skipped).

Hostile-file hardening (section 8.11): the archive size, member count and uncompressed
size are capped; encrypted entries, directories, duplicate names, absolute paths, path
traversal and unexpected or missing entries are refused; every JSON document is parsed
with duplicate-key and non-finite-number rejection and validated against the store's
loader; every string is treated as data.
"""

from __future__ import annotations

import io
import json
import math
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from open_garden_planner.models.atomic_io import atomic_write_bytes
from open_garden_planner.models.guild import GuildTemplate
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.models.plant_lists import PlantList, PlantListEntry
from open_garden_planner.models.seed_inventory import SeedPacket

FORMAT_NAME = "open-garden-planner-library"
FORMAT_VERSION = 1

#: Store keys in the result / manifest counts, in display order.
STORE_KEYS: tuple[str, ...] = (
    "custom_plants",
    "seed_inventory",
    "companion_rules",
    "guild_templates",
    "plan_templates",
    "plant_lists",
)

#: ZIP member name for each store document (one JSON per store).
STORE_FILENAMES: dict[str, str] = {
    "custom_plants": "custom_plants.json",
    "seed_inventory": "seed_inventory.json",
    "companion_rules": "custom_companion_rules.json",
    "guild_templates": "guild_templates.json",
    "plan_templates": "plan_templates.json",
    "plant_lists": "plant_lists.json",
}
MANIFEST_FILENAME = "manifest.json"

#: Bounds of an archive this app will read (#767 hostile-file hardening).
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 96 * 1024 * 1024
MAX_ENTRY_COUNT = 32
MAX_RECORDS_PER_STORE = 100_000

_VALID_RULE_TYPES = frozenset({"beneficial", "antagonistic", "neutral"})
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_BAD_FILENAME_CHARS = frozenset('/\\:*?"<>|')
_RESERVED_WINDOWS_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL",
     *(f"COM{index}" for index in range(1, 10)),
     *(f"LPT{index}" for index in range(1, 10))}
)

_PLANT_TEXT_FIELDS = (
    "scientific_name", "common_name", "family", "genus", "soil_type", "flower_color",
    "foliage_color", "foliage_texture", "image_url", "thumbnail_url", "data_source",
    "source_id", "slug", "description", "usda_symbol",
)
_PLANT_NUMBER_FIELDS = (
    "min_height_cm", "max_height_cm", "min_spread_cm", "max_spread_cm",
    "hardiness_zone_min", "hardiness_zone_max", "ph_min", "ph_max",
    "indoor_sow_start", "indoor_sow_end", "direct_sow_start", "direct_sow_end",
    "transplant_start", "transplant_end", "harvest_start", "harvest_end",
    "days_to_germination_min", "days_to_germination_max",
    "days_to_maturity_min", "days_to_maturity_max", "min_germination_temp_c",
    "seed_depth_cm", "prick_out_after_days", "harden_off_days",
)
_PLANT_BOOL_FIELDS = ("edible", "flowering")
_PLANT_OPTIONAL_TEXT_FIELDS = (
    "frost_tolerance", "nutrient_demand", "n_demand", "p_demand", "k_demand",
)


class LibraryArchiveError(ValueError):
    """A library archive that is refused, with a stable code for the GUI."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CompanionRuleRecord:
    """One validated custom companion rule from an archive or for export."""

    plant_a: str
    plant_b: str
    type: str
    reason: str = ""
    reason_de: str = ""


@dataclass(frozen=True)
class LibraryArchive:
    """A fully validated library archive, before anything is written."""

    manifest: dict[str, Any]
    custom_plants: dict[str, PlantSpeciesData]
    seed_packets: list[SeedPacket]
    companion_rules: list[CompanionRuleRecord]
    guild_templates: list[GuildTemplate]
    plan_templates: dict[str, dict[str, Any]]
    plant_lists: list[PlantList]

    def counts(self) -> dict[str, int]:
        """The number of entries for each store."""
        return {
            "custom_plants": len(self.custom_plants),
            "seed_inventory": len(self.seed_packets),
            "companion_rules": len(self.companion_rules),
            "guild_templates": len(self.guild_templates),
            "plan_templates": len(self.plan_templates),
            "plant_lists": len(self.plant_lists),
        }


def _invalid(message: str, code: str = "library_invalid") -> LibraryArchiveError:
    return LibraryArchiveError(code, message)


def _require_str(value: Any, what: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise _invalid(f"{what} must be {'text' if allow_empty else 'non-empty text'}")
    return value


def _require_dict(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _invalid(f"{what} must be a JSON object")
    return value


def _require_list(value: Any, what: str) -> list[Any]:
    if not isinstance(value, list):
        raise _invalid(f"{what} must be a JSON array")
    if len(value) > MAX_RECORDS_PER_STORE:
        raise _invalid(f"{what} has too many entries")
    return value


def _require_number(value: Any, what: str, *, integer: bool = False) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid(f"{what} must be a number")
    if not math.isfinite(float(value)):
        raise _invalid(f"{what} must be a finite number")
    if integer and isinstance(value, float) and not value.is_integer():
        raise _invalid(f"{what} must be a whole number")
    return int(value) if integer else value


def _check_json_safe(value: Any, what: str) -> None:
    """Every value must be plain JSON with finite numbers."""
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise _invalid(f"{what} contains a non-finite number")
        return
    if isinstance(value, list):
        for item in value:
            _check_json_safe(item, what)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _invalid(f"{what} has a non-text key")
            _check_json_safe(item, what)
        return
    raise _invalid(f"{what} contains a value JSON cannot store")


def _canonical_json(value: Any, what: str) -> str:
    _check_json_safe(value, what)
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise _invalid(f"{what} cannot be stored as JSON") from None


# ------------------------------------------------------------------ strict loaders


def _validate_plant_species(raw: Any, what: str) -> PlantSpeciesData:
    data = _require_dict(raw, what)
    for key in _PLANT_TEXT_FIELDS:
        if key in data:
            _require_str(data[key], f"{what}.{key}")
    if not isinstance(data.get("scientific_name"), str) or not isinstance(
        data.get("common_name"), str
    ):
        raise _invalid(f"{what} needs scientific_name and common_name text")
    for key in _PLANT_NUMBER_FIELDS:
        if key in data and data[key] is not None:
            _require_number(data[key], f"{what}.{key}")
    for key in _PLANT_BOOL_FIELDS:
        if key in data and not isinstance(data[key], bool):
            raise _invalid(f"{what}.{key} must be true or false")
    for key in _PLANT_OPTIONAL_TEXT_FIELDS:
        if key in data and data[key] is not None:
            _require_str(data[key], f"{what}.{key}")
    for key in ("functions", "edible_parts"):
        if key in data:
            values = data[key]
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise _invalid(f"{what}.{key} must be a list of text")
    if "traits3d_override" in data and data["traits3d_override"] is not None:
        _require_dict(data["traits3d_override"], f"{what}.traits3d_override")
    try:
        plant = PlantSpeciesData.from_dict(data)
    except Exception as error:
        raise _invalid(f"{what} is not a valid plant record ({type(error).__name__})") from None
    _canonical_json(plant.to_dict(), what)
    return plant


def _parse_custom_plants(doc: Any) -> dict[str, PlantSpeciesData]:
    document = _require_dict(doc, "custom_plants.json")
    plants_raw = _require_dict(document.get("plants"), "custom_plants.json plants")
    if len(plants_raw) > MAX_RECORDS_PER_STORE:
        raise _invalid("custom_plants.json has too many entries")
    plants: dict[str, PlantSpeciesData] = {}
    for plant_id, raw in plants_raw.items():
        if not isinstance(plant_id, str) or not plant_id.strip():
            raise _invalid("custom_plants.json has an empty plant id")
        plant = _validate_plant_species(raw, "custom_plants.json plant")
        plant.data_source = "custom"
        plant.source_id = plant_id
        plants[plant_id] = plant
    return plants


def _seed_packet_from_record(raw: Any) -> SeedPacket:
    data = _require_dict(raw, "seed_inventory.json packet")
    packet_id = _require_str(data.get("id"), "seed packet id", allow_empty=False)
    for key in (
        "species_name", "variety", "manufacturer", "batch_number", "pre_treatment",
        "notes", "photo_path", "created_date", "quantity_unit",
    ):
        if key in data:
            _require_str(data[key], f"seed packet {key}")
    if "species_id" in data and data["species_id"] is not None:
        _require_str(data["species_id"], "seed packet species_id")
    if "quantity_unit" in data and data["quantity_unit"] not in ("seeds", "grams"):
        raise _invalid("seed packet quantity_unit must be 'seeds' or 'grams'")
    if "purchase_year" in data:
        _require_number(data["purchase_year"], "seed packet purchase_year", integer=True)
    if "quantity" in data:
        _require_number(data["quantity"], "seed packet quantity")
    for key in (
        "germination_temp_min_c", "germination_temp_opt_c", "germination_temp_max_c",
    ):
        if key in data and data[key] is not None:
            _require_number(data[key], f"seed packet {key}")
    for key in (
        "germination_days_min", "germination_days_max", "stratification_days",
        "viability_shelf_life_override",
    ):
        if key in data and data[key] is not None:
            _require_number(data[key], f"seed packet {key}", integer=True)
    for key in ("light_germinator", "cold_stratification"):
        if key in data and data[key] is not None and not isinstance(data[key], bool):
            raise _invalid(f"seed packet {key} must be true or false")
    try:
        packet = SeedPacket.from_dict(data)
    except Exception as error:
        raise _invalid(f"seed_inventory.json has an invalid packet ({type(error).__name__})") from None
    if not isinstance(packet.id, str) or not packet.id.strip():
        raise _invalid("seed packet id must be non-empty text")
    packet.id = packet_id
    _canonical_json(packet.to_dict(), "seed_inventory.json packet")
    return packet


def _parse_seed_inventory(doc: Any) -> list[SeedPacket]:
    raw_list = _require_list(doc, "seed_inventory.json")
    packets: list[SeedPacket] = []
    seen_ids: set[str] = set()
    for raw in raw_list:
        packet = _seed_packet_from_record(raw)
        if packet.id in seen_ids:
            raise _invalid("seed_inventory.json has duplicate packet ids")
        seen_ids.add(packet.id)
        packets.append(packet)
    return packets


def _parse_companion_rules(doc: Any) -> list[CompanionRuleRecord]:
    document = _require_dict(doc, "custom_companion_rules.json")
    rules_raw = _require_list(document.get("rules"), "custom_companion_rules.json rules")
    rules: list[CompanionRuleRecord] = []
    seen_pairs: set[tuple[str, str]] = set()
    for raw in rules_raw:
        data = _require_dict(raw, "custom_companion_rules.json rule")
        plant_a = _require_str(data.get("plant_a"), "companion rule plant_a", allow_empty=False)
        plant_b = _require_str(data.get("plant_b"), "companion rule plant_b", allow_empty=False)
        rule_type = _require_str(data.get("type"), "companion rule type", allow_empty=False)
        if rule_type not in _VALID_RULE_TYPES:
            raise _invalid("companion rule type must be beneficial, antagonistic or neutral")
        reason = _require_str(data.get("reason", ""), "companion rule reason")
        reason_de = _require_str(data.get("reason_de", ""), "companion rule reason_de")
        a, b = plant_a.strip().lower(), plant_b.strip().lower()
        if not a or not b:
            raise _invalid("companion rule names must be non-empty")
        pair = (a, b) if a <= b else (b, a)
        if pair in seen_pairs:
            raise _invalid("custom_companion_rules.json has duplicate rule pairs")
        seen_pairs.add(pair)
        rules.append(CompanionRuleRecord(a, b, rule_type, reason, reason_de))
    return rules


def _parse_guild_templates(doc: Any) -> list[GuildTemplate]:
    document = _require_dict(doc, "guild_templates.json")
    templates_raw = _require_list(
        document.get("templates"), "guild_templates.json templates"
    )
    templates: list[GuildTemplate] = []
    seen_ids: set[str] = set()
    for raw in templates_raw:
        try:
            template = GuildTemplate.from_dict(raw)
        except Exception as error:
            raise _invalid(
                f"guild_templates.json has an invalid template ({type(error).__name__})"
            ) from None
        if template.id in seen_ids:
            raise _invalid("guild_templates.json has duplicate template ids")
        if template.id.split(".", 1)[0].upper() in _RESERVED_WINDOWS_NAMES:
            raise _invalid("guild_templates.json template id is reserved")
        seen_ids.add(template.id)
        _canonical_json(template.to_dict(), "guild_templates.json template")
        templates.append(template)
    return templates


def _safe_template_name(raw: Any) -> str:
    name = _require_str(raw, "plan template name", allow_empty=False)
    if len(name) > 255 or name != name.strip() or name.endswith("."):
        raise _invalid("plan template name is not a safe .ogp filename")
    if any(ch in _BAD_FILENAME_CHARS or ord(ch) < 32 for ch in name):
        raise _invalid("plan template name is not a safe .ogp filename")
    if any(part in ("", ".", "..") for part in name.split("/")) or "/" in name:
        raise _invalid("plan template name is not a safe .ogp filename")
    if Path(name).name != name or _DRIVE_PREFIX.match(name):
        raise _invalid("plan template name is not a safe .ogp filename")
    if not name.lower().endswith(".ogp") or name == ".ogp":
        raise _invalid("plan template name must end in .ogp")
    if name.split(".", 1)[0].upper() in _RESERVED_WINDOWS_NAMES:
        raise _invalid("plan template name is reserved")
    return name


def _parse_plan_templates(doc: Any) -> dict[str, dict[str, Any]]:
    from open_garden_planner.core.plan_io import validate_plan_data
    from open_garden_planner.core.templates import template_plan

    document = _require_dict(doc, "plan_templates.json")
    templates_raw = _require_list(document.get("templates"), "plan_templates.json templates")
    templates: dict[str, dict[str, Any]] = {}
    seen_names: set[str] = set()
    for raw in templates_raw:
        data = _require_dict(raw, "plan_templates.json template")
        name = _safe_template_name(data.get("name"))
        if name.casefold() in seen_names:
            raise _invalid("plan_templates.json has duplicate template names")
        seen_names.add(name.casefold())
        plan = _require_dict(data.get("plan"), "plan template plan")
        _check_json_safe(plan, "plan template plan")
        try:
            validate_plan_data(plan)
            sanitized = template_plan(plan)
            validate_plan_data(sanitized)
        except Exception as error:
            raise _invalid(
                f"plan template {name!r} is not a valid plan ({type(error).__name__})"
            ) from None
        _canonical_json(sanitized, "plan template plan")
        templates[name] = sanitized
    return templates


def _parse_plant_lists(doc: Any) -> list[PlantList]:
    document = _require_dict(doc, "plant_lists.json")
    lists_raw = _require_list(document.get("lists"), "plant_lists.json lists")
    lists: list[PlantList] = []
    seen_list_ids: set[str] = set()
    seen_entry_ids: set[str] = set()
    for raw in lists_raw:
        data = _require_dict(raw, "plant_lists.json list")
        list_id = _require_str(data.get("id"), "plant list id", allow_empty=False)
        if list_id in seen_list_ids:
            raise _invalid("plant_lists.json has duplicate list ids")
        seen_list_ids.add(list_id)
        name = _require_str(data.get("name", ""), "plant list name")
        description = _require_str(data.get("description", ""), "plant list description")
        entries_raw = _require_list(data.get("entries", []), "plant list entries")
        entries: list[PlantListEntry] = []
        for raw_entry in entries_raw:
            entry_data = _require_dict(raw_entry, "plant list entry")
            entry_id = _require_str(entry_data.get("id"), "plant list entry id", allow_empty=False)
            if entry_id in seen_entry_ids:
                raise _invalid("plant_lists.json has duplicate entry ids")
            seen_entry_ids.add(entry_id)
            species_key = _require_str(
                entry_data.get("species_key", ""), "plant list entry species_key"
            )
            added_at = _require_str(entry_data.get("added_at", ""), "plant list entry added_at")
            note = _require_str(entry_data.get("note", ""), "plant list entry note")
            species_raw = entry_data.get("species", {})
            if not isinstance(species_raw, dict):
                raise _invalid("plant list entry species must be a JSON object")
            if species_raw:
                species = _validate_plant_species(species_raw, "plant list entry species")
            else:
                species = PlantSpeciesData(scientific_name="", common_name="")
            entries.append(
                PlantListEntry(
                    id=entry_id,
                    species_key=species_key,
                    species=species,
                    added_at=added_at,
                    note=note,
                )
            )
        plant_list = PlantList(id=list_id, name=name, description=description, entries=entries)
        _canonical_json(plant_list.to_dict(), "plant_lists.json list")
        lists.append(plant_list)
    return lists


# ------------------------------------------------------------------ install probe


def write_update_probe_packet(library_dir: Path, packet_id: str, value: str) -> None:
    """Write the one seed packet the MSIX update measurement uses (#767).

    Reads and writes ``seed_inventory.json`` in the library folder using the store's
    JSON shape. Kept here so the diagnostic in ``main.py`` (outside the operations
    layer) never constructs a store or touches its mutators — the Agent API parity
    gate keeps library writes in operations otherwise.
    """
    from open_garden_planner.models.atomic_io import atomic_write_text

    path = Path(library_dir) / "seed_inventory.json"
    records: list[Any] = []
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                records = raw
        except Exception:
            records = []
    found = False
    updated: list[Any] = []
    for item in records:
        if isinstance(item, dict) and item.get("id") == packet_id:
            item = dict(item)
            item["species_name"] = value
            found = True
        updated.append(item)
    if not found:
        updated.append(
            SeedPacket(id=packet_id, species_name=value, quantity=1.0).to_dict()
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(updated, indent=2), fsync=True)


def update_probe_packet_matches(library_dir: Path, packet_id: str, value: str) -> bool:
    """Whether the MSIX update measurement's seed packet is still in the library."""
    path = Path(library_dir) / "seed_inventory.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(raw, list):
        return False
    return any(
        isinstance(item, dict)
        and item.get("id") == packet_id
        and item.get("species_name") == value
        for item in raw
    )


# ------------------------------------------------------------------ export


def _zip_entry(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    zf.writestr(info, data)


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def build_library_archive(
    *,
    plants: dict[str, PlantSpeciesData],
    packets: list[SeedPacket],
    rules: list[CompanionRuleRecord],
    guild_templates: list[GuildTemplate],
    plan_templates: dict[str, dict[str, Any]],
    plant_lists: list[PlantList],
    app_version: str,
) -> tuple[bytes, dict[str, int]]:
    """Build the archive bytes and counts, without touching the disk."""
    counts = {
        "custom_plants": len(plants),
        "seed_inventory": len(packets),
        "companion_rules": len(rules),
        "guild_templates": len(guild_templates),
        "plan_templates": len(plan_templates),
        "plant_lists": len(plant_lists),
    }
    manifest = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "app_version": str(app_version),
        "counts": counts,
    }
    documents: dict[str, Any] = {
        "custom_plants": {
            "version": "1.0",
            "plants": {
                plant_id: plant.to_dict() for plant_id, plant in sorted(plants.items())
            },
        },
        "seed_inventory": [packet.to_dict() for packet in packets],
        "companion_rules": {
            "rules": [
                {
                    "plant_a": rule.plant_a,
                    "plant_b": rule.plant_b,
                    "type": rule.type,
                    "reason": rule.reason,
                    **({"reason_de": rule.reason_de} if rule.reason_de else {}),
                }
                for rule in rules
            ]
        },
        "guild_templates": {
            "version": 1,
            "templates": [
                template.to_dict()
                for template in sorted(guild_templates, key=lambda item: item.id)
            ],
        },
        "plan_templates": {
            "version": 1,
            "templates": [
                {"name": name, "plan": plan}
                for name, plan in sorted(plan_templates.items())
            ],
        },
        "plant_lists": {
            "version": "1.0",
            "lists": [plant_list.to_dict() for plant_list in plant_lists],
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _zip_entry(zf, MANIFEST_FILENAME, _json_bytes(manifest))
        for key in STORE_KEYS:
            _zip_entry(zf, STORE_FILENAMES[key], _json_bytes(documents[key]))
    return buffer.getvalue(), counts


def write_library_archive(
    file_path: Path,
    *,
    plants: dict[str, PlantSpeciesData],
    packets: list[SeedPacket],
    rules: list[CompanionRuleRecord],
    guild_templates: list[GuildTemplate],
    plan_templates: dict[str, dict[str, Any]],
    plant_lists: list[PlantList],
    app_version: str,
) -> dict[str, int]:
    """Write the ``.ogplib`` archive atomically; raises ``OSError`` on a failed write."""
    data, counts = build_library_archive(
        plants=plants,
        packets=packets,
        rules=rules,
        guild_templates=guild_templates,
        plan_templates=plan_templates,
        plant_lists=plant_lists,
        app_version=app_version,
    )
    atomic_write_bytes(
        Path(file_path), data, prefix=".ogplib-", suffix=".tmp", fsync=True
    )
    return counts


# ------------------------------------------------------------------ import


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON number: {token}")


def _parse_json_text(text: str, what: str) -> Any:
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError) as error:
        raise _invalid(f"{what} is not valid JSON ({type(error).__name__})") from None


def _validate_zip_name(name: str) -> None:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise _invalid("library archive contains an invalid entry name")
    if "\\" in name or name.startswith("/") or _DRIVE_PREFIX.match(name):
        raise _invalid("library archive contains an absolute or unsafe entry path")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise _invalid("library archive contains a path traversal entry")


def _read_member(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, total_read: list[int]
) -> str:
    try:
        with zf.open(info, "r") as stream:
            data = stream.read(MAX_ENTRY_BYTES + 1)
    except RuntimeError as error:
        raise _invalid(f"library archive entry {info.filename} is encrypted ({error})") from None
    except Exception as error:
        raise _invalid(
            f"library archive entry {info.filename} could not be read ({type(error).__name__})"
        ) from None
    if len(data) > MAX_ENTRY_BYTES:
        raise _invalid("library archive entry is too large", "library_too_large")
    total_read[0] += len(data)
    if total_read[0] > MAX_TOTAL_UNCOMPRESSED_BYTES:
        raise _invalid("library archive is too large when unpacked", "library_too_large")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid(f"library archive entry {info.filename} is not UTF-8") from None


def _validate_manifest(manifest: Any) -> dict[str, Any]:
    data = _require_dict(manifest, "manifest.json")
    if data.get("format") != FORMAT_NAME:
        raise _invalid("archive is not an Open Garden Planner library")
    version = data.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise _invalid("manifest.json format_version must be a whole number")
    if version != FORMAT_VERSION:
        raise _invalid(
            f"library archive format version {version} is not supported (expected {FORMAT_VERSION})",
            "library_unsupported_version",
        )
    _require_str(data.get("app_version"), "manifest.json app_version", allow_empty=False)
    counts = _require_dict(data.get("counts"), "manifest.json counts")
    if set(counts) != set(STORE_KEYS):
        raise _invalid("manifest.json counts must name every store")
    for key in STORE_KEYS:
        value = counts[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _invalid(f"manifest.json counts.{key} must be a non-negative whole number")
    return data


def read_library_archive(path: Path) -> LibraryArchive:
    """Read and fully validate a ``.ogplib`` archive.

    Nothing is written. Every failure is a :class:`LibraryArchiveError` with a stable
    code: ``library_too_large``, ``library_unsupported_version``, ``not_a_library`` or
    ``library_invalid``.
    """
    try:
        size = path.stat().st_size
    except OSError as error:
        raise _invalid(f"library archive could not be opened ({type(error).__name__})") from None
    if size > MAX_ARCHIVE_BYTES:
        raise _invalid("library archive is too large", "library_too_large")
    if not zipfile.is_zipfile(path):
        raise _invalid("the file is not an Open Garden Planner library archive", "not_a_library")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ENTRY_COUNT:
                raise _invalid("library archive has too many entries", "library_too_large")
            names: set[str] = set()
            seen_folders: set[str] = set()
            total_declared = 0
            by_name: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                _validate_zip_name(info.filename)
                if info.is_dir() or info.filename.endswith("/"):
                    raise _invalid("library archive contains a directory entry")
                if info.flag_bits & 0x1:
                    raise _invalid("library archive contains an encrypted entry")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise _invalid("library archive contains an unsupported compression method")
                key = info.filename.casefold()
                if key in seen_folders:
                    raise _invalid("library archive contains duplicate entry names")
                seen_folders.add(key)
                if info.file_size < 0 or info.file_size > MAX_ENTRY_BYTES:
                    raise _invalid("library archive entry is too large", "library_too_large")
                total_declared += info.file_size
                if total_declared > MAX_TOTAL_UNCOMPRESSED_BYTES:
                    raise _invalid("library archive is too large when unpacked", "library_too_large")
                names.add(info.filename)
                by_name[info.filename] = info
            expected = {MANIFEST_FILENAME, *STORE_FILENAMES.values()}
            if names - expected:
                raise _invalid("library archive contains unexpected entries")
            missing = sorted(expected - names)
            if missing:
                raise _invalid(f"library archive is missing {missing[0]}")
            total_read = [0]
            texts = {
                name: _read_member(zf, by_name[name], total_read)
                for name in [MANIFEST_FILENAME, *(STORE_FILENAMES[key] for key in STORE_KEYS)]
            }
    except LibraryArchiveError:
        raise
    except zipfile.BadZipFile:
        raise _invalid("the file is not an Open Garden Planner library archive", "not_a_library") from None
    except Exception as error:
        raise _invalid(
            f"library archive is damaged ({type(error).__name__})"
        ) from None

    manifest = _validate_manifest(_parse_json_text(texts[MANIFEST_FILENAME], "manifest.json"))
    custom_plants = _parse_custom_plants(
        _parse_json_text(texts[STORE_FILENAMES["custom_plants"]], "custom_plants.json")
    )
    seed_packets = _parse_seed_inventory(
        _parse_json_text(texts[STORE_FILENAMES["seed_inventory"]], "seed_inventory.json")
    )
    companion_rules = _parse_companion_rules(
        _parse_json_text(texts[STORE_FILENAMES["companion_rules"]], "custom_companion_rules.json")
    )
    guild_templates = _parse_guild_templates(
        _parse_json_text(texts[STORE_FILENAMES["guild_templates"]], "guild_templates.json")
    )
    plan_templates = _parse_plan_templates(
        _parse_json_text(texts[STORE_FILENAMES["plan_templates"]], "plan_templates.json")
    )
    plant_lists = _parse_plant_lists(
        _parse_json_text(texts[STORE_FILENAMES["plant_lists"]], "plant_lists.json")
    )
    archive = LibraryArchive(
        manifest=manifest,
        custom_plants=custom_plants,
        seed_packets=seed_packets,
        companion_rules=companion_rules,
        guild_templates=guild_templates,
        plan_templates=plan_templates,
        plant_lists=plant_lists,
    )
    if manifest["counts"] != archive.counts():
        raise _invalid("manifest.json counts do not match the archive contents")
    return archive
