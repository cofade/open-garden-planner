"""Plant data models for storing botanical information from APIs."""

import json
import logging
import math
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any

#: The two frost anchors a species record's calendar week offsets can declare
#: (ADR-091, FR-TASK-10). ``last_frost`` is the default when the record carries
#: no ``anchor`` key; ``first_frost`` measures from the plan's first fall frost.
FROST_ANCHOR_LAST = "last_frost"
FROST_ANCHOR_FIRST = "first_frost"
FROST_ANCHORS = (FROST_ANCHOR_LAST, FROST_ANCHOR_FIRST)
DEFAULT_FROST_ANCHOR = FROST_ANCHOR_LAST
_ANCHOR_MISSING = object()


def parse_frost_anchor(value: Any = _ANCHOR_MISSING) -> str:
    """Validate a record's frost-anchor token; an absent key reads as ``last_frost``.

    Only ``'last_frost'`` and ``'first_frost'`` are accepted. A present blank,
    ``None``, non-string or unknown value raises ``ValueError`` so it is refused
    instead of silently becoming ``last_frost``.
    """
    if value is _ANCHOR_MISSING:
        return DEFAULT_FROST_ANCHOR
    if not isinstance(value, str) or value not in FROST_ANCHORS:
        raise ValueError(
            f"Unknown frost anchor {value!r}; expected one of {', '.join(FROST_ANCHORS)}."
        )
    return value


def frost_anchor_of(record: Mapping[str, Any]) -> str:
    """The frost anchor a species record declares; a missing ``anchor`` key is ``last_frost``."""
    if "anchor" not in record:
        return DEFAULT_FROST_ANCHOR
    return parse_frost_anchor(record["anchor"])

#: Longest custom 3D recipe (canonical JSON) a record may carry; mirrors
#: ``core.plant_art.traits3d.MAX_OVERRIDE_JSON_CHARS`` (``models`` cannot import ``core``).
MAX_TRAITS3D_OVERRIDE_CHARS = 4096
_MAX_OVERRIDE_DEPTH = 4


def _check_override_node(value: Any, path: str, depth: int) -> Any:
    """Structural check of one node of a recipe override: plain JSON data, finite numbers."""
    if depth > _MAX_OVERRIDE_DEPTH:
        raise ValueError(f"{path} is nested too deeply")
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} must be finite")
        return value
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path} has a non-string key")
            result[key] = _check_override_node(child, f"{path}.{key}", depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_check_override_node(c, f"{path}[{i}]", depth + 1) for i, c in enumerate(value)]
    raise ValueError(f"{path} is not plain JSON data")


def validate_traits3d_override(raw: Any) -> dict[str, Any] | None:
    """Structurally validate a stored custom 3D recipe; ``None`` = no override.

    ``models`` is the lowest layer, so this checks only what every consumer needs to
    trust: a plain JSON object, finite numbers (no ``NaN``/``Inf``), bounded size and
    depth. The recipe's *domain* rules (archetype, palette, field bounds) live in
    ``core.plant_art.traits3d.validate_traits3d_override``, run by every writer and
    tolerantly by the 3D reader. Raises ``ValueError`` so malformed ``.ogp`` or
    custom-plant JSON is rejected cleanly instead of reaching the renderer.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("traits3d_override must be an object or null")
    # ``_check_override_node`` walks and copies in one pass; it stops at depth 5, so a
    # hostile 10,000-level object is rejected before Python's recursion limit (and
    # without a ``deepcopy`` of the whole tree, which could recurse first).
    clean = _check_override_node(raw, "traits3d_override", 0)
    if len(json.dumps(clean, sort_keys=True, separators=(",", ":"))) > MAX_TRAITS3D_OVERRIDE_CHARS:
        raise ValueError("traits3d_override is too large")
    return clean or None


def _tolerant_override(raw: Any) -> dict[str, Any] | None:
    """The reader's view of a stored recipe: a malformed one is dropped with a log line.

    An optional 3D field must never make a species (and its calendar, soil and bed
    checks) unreadable; the strict ``validate_traits3d_override`` stays on every write.
    """
    try:
        return validate_traits3d_override(raw)
    except ValueError:
        logging.getLogger(__name__).warning("plant recipe: dropping a malformed traits3d_override")
        return None


class PermacultureLayer(Enum):
    """Recorded food-forest niche, independent of artwork and canvas layers."""

    CANOPY = "canopy"
    SUB_CANOPY = "sub_canopy"
    SHRUB = "shrub"
    HERBACEOUS = "herbaceous"
    GROUND_COVER = "ground_cover"
    ROOT = "root"
    VINE = "vine"
    UNKNOWN = "unknown"


class PlantFunction(Enum):
    """Recorded uses; absence means unspecified, not an agronomic guarantee."""

    NITROGEN_FIXER = "nitrogen_fixer"
    DYNAMIC_ACCUMULATOR = "dynamic_accumulator"
    POLLINATOR_ATTRACTOR = "pollinator_attractor"
    PEST_DETERRENT = "pest_deterrent"
    GROUND_COVER = "ground_cover"
    MULCH_MAKER = "mulch_maker"
    WINDBREAK = "windbreak"
    HEDGEROW = "hedgerow"
    ANIMAL_FEED = "animal_feed"
    MEDICINAL = "medicinal"
    DYE = "dye"
    FIBER = "fiber"


class SunRequirement(Enum):
    """Sunlight requirements for plants."""

    FULL_SUN = "full_sun"
    PARTIAL_SUN = "partial_sun"
    PARTIAL_SHADE = "partial_shade"
    FULL_SHADE = "full_shade"
    UNKNOWN = "unknown"


class WaterNeeds(Enum):
    """Water requirements for plants."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class PlantCycle(Enum):
    """Plant life cycle."""

    ANNUAL = "annual"
    BIENNIAL = "biennial"
    PERENNIAL = "perennial"
    UNKNOWN = "unknown"


class GrowthRate(Enum):
    """Plant growth rate."""

    SLOW = "slow"
    MEDIUM = "medium"
    FAST = "fast"
    UNKNOWN = "unknown"


class FlowerType(Enum):
    """Plant sexual system / flower type.

    Describes whether a plant has male/female parts together or separately.
    """

    HERMAPHRODITE = "hermaphrodite"  # Both male & female parts in same flower (most common)
    MONOECIOUS = "monoecious"  # Separate male/female flowers on same plant
    DIOECIOUS_MALE = "dioecious_male"  # Male plant only (needs female nearby for fruit)
    DIOECIOUS_FEMALE = "dioecious_female"  # Female plant only (produces fruit)
    UNKNOWN = "unknown"


class PollinationType(Enum):
    """Plant pollination/fertility type.

    Describes whether a plant can self-pollinate or needs a partner.
    """

    SELF_FERTILE = "self_fertile"  # Can pollinate itself, no partner needed
    PARTIALLY_SELF_FERTILE = "partially_self_fertile"  # Some fruit alone, more with partner
    SELF_STERILE = "self_sterile"  # Requires pollination partner
    TRIPLOID = "triploid"  # Sterile pollen, needs partner, cannot pollinate others
    UNKNOWN = "unknown"


@dataclass
class PlantSpeciesData:
    """Botanical data for a plant species from external APIs.

    This model stores information fetched from plant databases like
    Perenual, Permapeople, or Trefle.io. It represents species-level
    data rather than individual plant instances.
    """

    # Core identification
    scientific_name: str
    common_name: str
    family: str = ""
    genus: str = ""

    # Growth characteristics
    cycle: PlantCycle = PlantCycle.UNKNOWN
    growth_rate: GrowthRate = GrowthRate.UNKNOWN
    permaculture_layer: PermacultureLayer = PermacultureLayer.UNKNOWN
    functions: list[PlantFunction] = field(default_factory=list)

    # Reproductive characteristics
    flower_type: FlowerType = FlowerType.UNKNOWN
    pollination_type: PollinationType = PollinationType.UNKNOWN

    # Size (in centimeters)
    min_height_cm: float | None = None
    max_height_cm: float | None = None
    min_spread_cm: float | None = None
    max_spread_cm: float | None = None

    # Environmental requirements
    sun_requirement: SunRequirement = SunRequirement.UNKNOWN
    water_needs: WaterNeeds = WaterNeeds.UNKNOWN
    hardiness_zone_min: int | None = None
    hardiness_zone_max: int | None = None

    # Soil preferences
    soil_type: str = ""  # e.g., "Light (sandy), medium, heavy (clay)"
    ph_min: float | None = None
    ph_max: float | None = None

    # Additional attributes
    edible: bool = False
    edible_parts: list[str] = field(default_factory=list)
    flowering: bool = False
    flower_color: str = ""
    foliage_color: str = ""
    foliage_texture: str = ""

    # Images
    image_url: str = ""
    thumbnail_url: str = ""

    # Source tracking
    data_source: str = ""  # e.g., "perenual", "permapeople", "trefle", "custom"
    source_id: str = ""  # ID in the source database
    slug: str = ""  # URL slug for the source provider (e.g., Permapeople)
    description: str = ""
    # USDA PLANTS symbol (bundled species only); kept off the serialized form while empty
    usda_symbol: str = ""

    # Planting calendar — EVERY offset below is in weeks relative to the plan's
    # LAST SPRING FROST date; negative = before that frost. This includes
    # ``harvest_*``: they are frost-relative too, NOT "weeks after planting"
    # (which is what this comment claimed until #416, while every reader — the
    # task generator, the calendar Gantt, the agent tools and the Phase 17
    # spike — has always counted them from the frost date).
    #
    # Consequence to be aware of when reading the bundled data: a species
    # sown well before the frost and harvested long after it can therefore have
    # a harvest window that overlaps its own sowing window. See
    # ``tests/unit/test_harvest_offset_semantics.py`` for the measured
    # divergence from ``days_to_maturity`` and the named exception list.
    indoor_sow_start: int | None = None   # e.g., -8 = 8 weeks before last frost
    indoor_sow_end: int | None = None
    direct_sow_start: int | None = None
    direct_sow_end: int | None = None
    transplant_start: int | None = None
    transplant_end: int | None = None
    harvest_start: int | None = None      # weeks relative to the record's frost anchor
    harvest_end: int | None = None
    # Frost anchor for EVERY week offset above: ``last_frost`` (default) or
    # ``first_frost`` (ADR-091, FR-TASK-10). Missing/legacy records read as
    # ``last_frost``; an unknown or blank stored value is refused by ``from_dict``.
    anchor: str = DEFAULT_FROST_ANCHOR

    # Germination & maturity
    days_to_germination_min: int | None = None
    days_to_germination_max: int | None = None
    days_to_maturity_min: int | None = None
    days_to_maturity_max: int | None = None

    # Frost tolerance: "hardy" | "half-hardy" | "tender"
    frost_tolerance: str | None = None
    min_germination_temp_c: float | None = None
    seed_depth_cm: float | None = None

    # Propagation timing (US-9.5) — used to compute propagation sub-steps
    prick_out_after_days: int | None = None   # days after indoor sow start
    harden_off_days: int | None = None        # duration of hardening-off period

    # Crop rotation (US-10.5)
    nutrient_demand: str | None = None  # "heavy" | "medium" | "light" | "fixer"

    # Per-nutrient demand for soil compatibility (US-12.10d); None falls back to nutrient_demand
    n_demand: str | None = None  # "high" | "medium" | "low" | "fixer"
    p_demand: str | None = None
    k_demand: str | None = None

    # Custom 3D recipe for this species (Plant Forge ``Traits3D`` override, additive and
    # optional: None = the bundled recipe). Domain rules: core.plant_art.traits3d.
    traits3d_override: dict[str, Any] | None = None

    # Extensible metadata for API-specific fields
    raw_data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.anchor = parse_frost_anchor(self.anchor)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization.

        Returns:
            Dictionary representation of the plant data
        """
        result: dict[str, Any] = {
            "scientific_name": self.scientific_name,
            "common_name": self.common_name,
            "family": self.family,
            "genus": self.genus,
            "cycle": self.cycle.value,
            "growth_rate": self.growth_rate.value,
            "permaculture_layer": self.permaculture_layer.value,
            "functions": [f.value for f in PlantFunction if f in self.functions],
            "flower_type": self.flower_type.value,
            "pollination_type": self.pollination_type.value,
            "min_height_cm": self.min_height_cm,
            "max_height_cm": self.max_height_cm,
            "min_spread_cm": self.min_spread_cm,
            "max_spread_cm": self.max_spread_cm,
            "sun_requirement": self.sun_requirement.value,
            "water_needs": self.water_needs.value,
            "hardiness_zone_min": self.hardiness_zone_min,
            "hardiness_zone_max": self.hardiness_zone_max,
            "soil_type": self.soil_type,
            "ph_min": self.ph_min,
            "ph_max": self.ph_max,
            "edible": self.edible,
            "edible_parts": self.edible_parts,
            "flowering": self.flowering,
            "flower_color": self.flower_color,
            "foliage_color": self.foliage_color,
            "foliage_texture": self.foliage_texture,
            "image_url": self.image_url,
            "thumbnail_url": self.thumbnail_url,
            "data_source": self.data_source,
            "source_id": self.source_id,
            "slug": self.slug,
            "description": self.description,
            "indoor_sow_start": self.indoor_sow_start,
            "indoor_sow_end": self.indoor_sow_end,
            "direct_sow_start": self.direct_sow_start,
            "direct_sow_end": self.direct_sow_end,
            "transplant_start": self.transplant_start,
            "transplant_end": self.transplant_end,
            "harvest_start": self.harvest_start,
            "harvest_end": self.harvest_end,
            "anchor": self.anchor,
            "days_to_germination_min": self.days_to_germination_min,
            "days_to_germination_max": self.days_to_germination_max,
            "days_to_maturity_min": self.days_to_maturity_min,
            "days_to_maturity_max": self.days_to_maturity_max,
            "frost_tolerance": self.frost_tolerance,
            "min_germination_temp_c": self.min_germination_temp_c,
            "seed_depth_cm": self.seed_depth_cm,
            "prick_out_after_days": self.prick_out_after_days,
            "harden_off_days": self.harden_off_days,
            "nutrient_demand": self.nutrient_demand,
            "n_demand": self.n_demand,
            "p_demand": self.p_demand,
            "k_demand": self.k_demand,
            "raw_data": self.raw_data,
        }
        if self.usda_symbol:
            result["usda_symbol"] = self.usda_symbol
        # Every dataclass field is in to_dict (test_every_dataclass_field_appears_in_to_dict);
        # an unset recipe is an explicit null, and a plant instance omits it when unset.
        result["traits3d_override"] = deepcopy(self.traits3d_override) or None
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlantSpeciesData":
        """Create from dictionary.

        Args:
            data: Dictionary representation

        Returns:
            PlantSpeciesData instance
        """
        # Convert enum strings back to enums
        cycle = PlantCycle(data.get("cycle", "unknown"))
        growth_rate = GrowthRate(data.get("growth_rate", "unknown"))
        flower_type = FlowerType(data.get("flower_type", "unknown"))
        pollination_type = PollinationType(data.get("pollination_type", "unknown"))
        sun_requirement = SunRequirement(data.get("sun_requirement", "unknown"))
        water_needs = WaterNeeds(data.get("water_needs", "unknown"))
        raw_data = deepcopy(data.get("raw_data") or {})
        if not isinstance(raw_data, dict):
            raw_data = {"unrecognized_raw_data": raw_data}
        layer_value = data.get("permaculture_layer") or "unknown"
        try:
            layer = PermacultureLayer(layer_value)
        except (ValueError, TypeError):
            layer = PermacultureLayer.UNKNOWN
            raw_data["unrecognized_permaculture_layer"] = deepcopy(layer_value)
        function_values = data.get("functions") or []
        if not isinstance(function_values, list):
            function_values = [function_values]
        functions = [f for f in PlantFunction if f.value in function_values]
        unknown = [v for v in function_values if not isinstance(v, str) or v not in {f.value for f in PlantFunction}]
        if unknown:
            raw_data["unrecognized_functions"] = deepcopy(unknown)

        return cls(
            scientific_name=data["scientific_name"],
            common_name=data["common_name"],
            family=data.get("family", ""),
            genus=data.get("genus", ""),
            cycle=cycle,
            growth_rate=growth_rate,
            permaculture_layer=layer,
            functions=functions,
            flower_type=flower_type,
            pollination_type=pollination_type,
            min_height_cm=data.get("min_height_cm"),
            max_height_cm=data.get("max_height_cm"),
            min_spread_cm=data.get("min_spread_cm"),
            max_spread_cm=data.get("max_spread_cm"),
            sun_requirement=sun_requirement,
            water_needs=water_needs,
            hardiness_zone_min=data.get("hardiness_zone_min"),
            hardiness_zone_max=data.get("hardiness_zone_max"),
            soil_type=data.get("soil_type", ""),
            ph_min=data.get("ph_min"),
            ph_max=data.get("ph_max"),
            edible=data.get("edible", False),
            edible_parts=data.get("edible_parts", []),
            flowering=data.get("flowering", False),
            flower_color=data.get("flower_color", ""),
            foliage_color=data.get("foliage_color", ""),
            foliage_texture=data.get("foliage_texture", ""),
            image_url=data.get("image_url", ""),
            thumbnail_url=data.get("thumbnail_url", ""),
            data_source=data.get("data_source", ""),
            source_id=data.get("source_id", ""),
            slug=data.get("slug", ""),
            description=data.get("description", ""),
            usda_symbol=data.get("usda_symbol") or "",
            indoor_sow_start=data.get("indoor_sow_start"),
            indoor_sow_end=data.get("indoor_sow_end"),
            direct_sow_start=data.get("direct_sow_start"),
            direct_sow_end=data.get("direct_sow_end"),
            transplant_start=data.get("transplant_start"),
            transplant_end=data.get("transplant_end"),
            harvest_start=data.get("harvest_start"),
            harvest_end=data.get("harvest_end"),
            anchor=frost_anchor_of(data),
            days_to_germination_min=data.get("days_to_germination_min"),
            days_to_germination_max=data.get("days_to_germination_max"),
            days_to_maturity_min=data.get("days_to_maturity_min"),
            days_to_maturity_max=data.get("days_to_maturity_max"),
            frost_tolerance=data.get("frost_tolerance"),
            min_germination_temp_c=data.get("min_germination_temp_c"),
            seed_depth_cm=data.get("seed_depth_cm"),
            prick_out_after_days=data.get("prick_out_after_days"),
            harden_off_days=data.get("harden_off_days"),
            nutrient_demand=data.get("nutrient_demand"),
            n_demand=data.get("n_demand"),
            p_demand=data.get("p_demand"),
            k_demand=data.get("k_demand"),
            raw_data=raw_data,
            traits3d_override=_tolerant_override(data.get("traits3d_override")),
        )


@dataclass
class PlantInstance:
    """Individual plant instance in a garden.

    This represents a specific plant placed in the garden, with its own
    metadata separate from the species data. Links to PlantSpeciesData
    for botanical information.
    """

    # Instance-specific data
    variety_cultivar: str = ""  # e.g., "Honeycrisp" for apple
    planting_date: date | None = None
    current_spread_cm: float | None = None  # Current canopy spread/diameter
    current_height_cm: float | None = None
    target_spread_cm: float | None = None  # Optional per-plant pruning/target spread cap
    target_height_cm: float | None = None  # Optional per-plant pruning/target height cap
    size_observations: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""

    # Custom metadata (user-defined fields)
    custom_fields: dict[str, Any] = field(default_factory=dict)

    # Link to species data (optional - may be None for custom entries)
    species_data: PlantSpeciesData | None = None

    # Custom 3D recipe for THIS specimen, layered over the species recipe
    # (core.plant_art.traits3d.merge_overrides). Additive; None = the species' own.
    traits3d_override: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization.

        Returns:
            Dictionary representation of the plant instance
        """
        result: dict[str, Any] = {
            "variety_cultivar": self.variety_cultivar,
            "planting_date": self.planting_date.isoformat() if self.planting_date else None,
            "current_spread_cm": self.current_spread_cm,
            "current_height_cm": self.current_height_cm,
            "notes": self.notes,
            "custom_fields": self.custom_fields,
            "species_data": self.species_data.to_dict() if self.species_data else None,
        }
        if self.target_spread_cm is not None:
            result["target_spread_cm"] = self.target_spread_cm
        if self.target_height_cm is not None:
            result["target_height_cm"] = self.target_height_cm
        if self.size_observations:
            result["size_observations"] = deepcopy(self.size_observations)
        if self.traits3d_override:
            result["traits3d_override"] = deepcopy(self.traits3d_override)
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlantInstance":
        """Create from dictionary.

        Args:
            data: Dictionary representation

        Returns:
            PlantInstance instance
        """
        planting_date = None
        if data.get("planting_date"):
            planting_date = date.fromisoformat(data["planting_date"])

        species_data = None
        if data.get("species_data"):
            species_data = PlantSpeciesData.from_dict(data["species_data"])

        # Support both old (current_diameter_cm) and new (current_spread_cm) field names
        current_spread = data.get("current_spread_cm") or data.get("current_diameter_cm")

        raw_obs = data.get("size_observations")
        observations = deepcopy(raw_obs) if isinstance(raw_obs, list) else []

        return cls(
            variety_cultivar=data.get("variety_cultivar", ""),
            planting_date=planting_date,
            current_spread_cm=current_spread,
            current_height_cm=data.get("current_height_cm"),
            target_spread_cm=data.get("target_spread_cm"),
            target_height_cm=data.get("target_height_cm"),
            size_observations=observations,
            notes=data.get("notes", ""),
            custom_fields=data.get("custom_fields", {}),
            species_data=species_data,
            traits3d_override=_tolerant_override(data.get("traits3d_override")),
        )


def species_key(species: dict[str, str]) -> str:
    """Canonical dict key for a plant species dict (ADR-016).

    Priority: source_id → scientific_name → common_name.
    Output is always stripped and lowercased for case-insensitive comparison.
    Returns '_unknown' if all fields are absent or empty.
    """
    for key in ("source_id", "scientific_name", "common_name"):
        val = species.get(key, "").strip()
        if val:
            return val.lower()
    return "_unknown"
