"""The Plant Details panel's species fields: ONE table (#1168).

A placed plant carries its own copy of its species record (``metadata["plant_species"]``).
The Plant Details panel edits a fixed set of its fields — common and scientific name,
family, cycle, flower type, pollination, sun and water needs, maximum height and spread,
edibility, hardiness, pH and the nutrient demands. That set is stated here once:

* the panel reads its editable widgets from :data:`SPECIES_FIELDS` (so a widget and its
  key cannot drift apart in two files);
* ``set_plant_species_fields`` validates a request against the same rows
  (:func:`clean_species_value`), so the GUI and the agent accept exactly the same values.

Qt-free: this module imports nothing from PyQt6, ``ui`` or ``app``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from open_garden_planner.models.plant_data import (
    FlowerType,
    PlantCycle,
    PollinationType,
    SunRequirement,
    WaterNeeds,
)

#: How a field is edited and checked.
SpeciesFieldKind = Literal["text", "enum", "size", "zone", "flag", "parts", "ph", "demand"]

#: The nutrient-demand choices the panel's combos offer (None = not recorded). The
#: per-nutrient rows read like the soil scale ("high"); the legacy overall demand names
#: a feeder ("heavy"), as ``PlantSpeciesData.nutrient_demand`` documents.
DEMAND_CHOICES: tuple[str, ...] = ("high", "medium", "low", "fixer")
OVERALL_DEMAND_CHOICES: tuple[str, ...] = ("heavy", "medium", "light", "fixer")

#: The panel's own spin-box limit for a mature height or spread, in cm.
MAX_SPECIES_SIZE_CM = 10000.0
#: The hardiness zones the panel offers (0 = not recorded).
MAX_HARDINESS_ZONE = 13
#: The pH range the panel offers (0.0 = not recorded).
MAX_PH = 14.0


@dataclass(frozen=True)
class SpeciesField:
    """One editable species field.

    Attributes:
        key: The ``plant_species`` key, as the file stores it.
        widget: The Plant Details panel's widget attribute that edits it.
        kind: ``text``, ``enum`` (``enum`` names the members), ``size`` (a mature size in
            cm), ``zone`` (a hardiness zone), ``flag`` (a checkbox), ``parts`` (the edible
            parts), ``ph`` or ``demand`` (a nutrient demand).
        enum: The enum whose values ``kind == "enum"`` accepts.
        choices: The allowed values of ``kind == "demand"``.
    """

    key: str
    widget: str
    kind: SpeciesFieldKind
    enum: type[Enum] | None = None
    choices: tuple[str, ...] = ()


#: Every species field the Plant Details panel edits, in the panel's form order.
#: The drift test (``tests/unit/test_plant_species_operations.py``) reads this table and
#: the panel side by side.
SPECIES_FIELDS: tuple[SpeciesField, ...] = (
    SpeciesField("common_name", "common_edit", "text"),
    SpeciesField("scientific_name", "scientific_edit", "text"),
    SpeciesField("family", "family_edit", "text"),
    SpeciesField("cycle", "cycle_combo", "enum", PlantCycle),
    SpeciesField("flower_type", "flower_type_combo", "enum", FlowerType),
    SpeciesField("pollination_type", "pollination_combo", "enum", PollinationType),
    SpeciesField("sun_requirement", "sun_combo", "enum", SunRequirement),
    SpeciesField("water_needs", "water_combo", "enum", WaterNeeds),
    SpeciesField("max_height_cm", "max_height_spin", "size"),
    SpeciesField("max_spread_cm", "max_spread_spin", "size"),
    SpeciesField("hardiness_zone_min", "hardiness_min_spin", "zone"),
    SpeciesField("hardiness_zone_max", "hardiness_max_spin", "zone"),
    SpeciesField("edible", "edible_checkbox", "flag"),
    SpeciesField("edible_parts", "edible_parts_edit", "parts"),
    SpeciesField("ph_min", "ph_min_spin", "ph"),
    SpeciesField("ph_max", "ph_max_spin", "ph"),
    SpeciesField("n_demand", "n_demand_combo", "demand", choices=DEMAND_CHOICES),
    SpeciesField("p_demand", "p_demand_combo", "demand", choices=DEMAND_CHOICES),
    SpeciesField("k_demand", "k_demand_combo", "demand", choices=DEMAND_CHOICES),
    SpeciesField(
        "nutrient_demand", "nutrient_demand_combo", "demand",
        choices=OVERALL_DEMAND_CHOICES,
    ),
)

#: Every editable key, in the panel's order.
SPECIES_FIELD_KEYS: tuple[str, ...] = tuple(field.key for field in SPECIES_FIELDS)

#: The table by key, for validation.
SPECIES_FIELDS_BY_KEY: dict[str, SpeciesField] = {field.key: field for field in SPECIES_FIELDS}


def _finite_number(name: str, value: object, low: float, high: float) -> float:
    """``value`` as a finite number in ``[low, high]``; a bool or text is refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, not {value!r}.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    if not low <= number <= high:
        raise ValueError(f"{name} must be from {low:g} to {high:g}, not {number:g}.")
    return number


def clean_species_value(field: SpeciesField, value: object) -> object:
    """The value as the app stores it, checked against ``field``'s kind.

    The panel's own conventions: a text is stripped, an empty scientific name becomes
    ``"Unknown"``, the spin boxes' 0 means "not recorded" (``None``), the enum combos
    carry ``unknown``, and a demand of ``None`` is not recorded.

    Raises:
        ValueError: the value is not of the field's kind or is out of range.
    """
    key = field.key
    kind = field.kind
    if kind == "text":
        if not isinstance(value, str):
            raise ValueError(f"{key} must be text, not {value!r}.")
        text = value.strip()
        return "Unknown" if key == "scientific_name" and not text else text
    if kind == "enum":
        allowed = [member.value for member in field.enum] if field.enum is not None else []
        if value is None:
            return "unknown"
        if value not in allowed:
            raise ValueError(f"{key} must be one of {', '.join(allowed)}, not {value!r}.")
        return value
    if kind == "size":
        if value is None:
            return None
        number = _finite_number(key, value, 0.0, MAX_SPECIES_SIZE_CM)
        return None if number == 0 else number
    if kind == "zone":
        if value is None:
            return None
        number = _finite_number(key, value, 0.0, float(MAX_HARDINESS_ZONE))
        if number != int(number):
            raise ValueError(f"{key} must be a whole hardiness zone, not {number:g}.")
        zone = int(number)
        return None if zone == 0 else zone
    if kind == "ph":
        if value is None:
            return None
        number = _finite_number(key, value, 0.0, MAX_PH)
        return None if number == 0 else number
    if kind == "flag":
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false, not {value!r}.")
        return value
    if kind == "parts":
        if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
            raise ValueError(f"{key} must be a list of text, not {value!r}.")
        return [part.strip() for part in value if part.strip()]
    # demand
    if value is None:
        return None
    choices = field.choices
    if value not in choices:
        raise ValueError(
            f"{key} must be one of {', '.join(choices)} or null, not {value!r}."
        )
    return value
