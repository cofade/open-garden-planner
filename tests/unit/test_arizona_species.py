"""The Arizona (lower Sonoran Desert) species added for Mesa gardens (#1042, part 2)."""

import json
from pathlib import Path

import pytest

from open_garden_planner.services.bundled_species_db import (
    get_species_db,
    get_species_entry,
    lookup_species,
)

ARIZONA_SPECIES = {
    "tipuana tipu": "Tipu Tree",
    "bauhinia variegata": "Orchid Tree",
    "nerium oleander": "Oleander",
    "punica granatum": "Pomegranate",
    "phoenix dactylifera": "Date Palm",
    "ziziphus jujuba": "Jujube",
    "eriobotrya japonica": "Loquat",
    "citrus x paradisi": "Grapefruit Tree",
    "citrus x aurantiifolia": "Lime Tree",
    "citrus reticulata": "Mandarin Tree",
    "prosopis velutina": "Velvet Mesquite",
    "opuntia ficus-indica": "Prickly Pear",
    "carnegiea gigantea": "Saguaro",
}
TAG = "arizona_lower_desert"
COUNT = 41
#: The one record the USDA PLANTS checklist does not list (a garden cactus native to Mexico).
NO_USDA_SYMBOL = "Echinocactus grusonii"
#: Keys only these records carry (the older 123 records never have them).
ARIZONA_ONLY_KEYS = ("regions", "uncertain_fields", "notes")
#: The eight calendar fields: weeks relative to the last frost.
CALENDAR_FIELDS = (
    "indoor_sow_start", "indoor_sow_end", "direct_sow_start", "direct_sow_end",
    "transplant_start", "transplant_end", "harvest_start", "harvest_end",
)
_DATA = Path(__file__).resolve().parents[2] / "src/open_garden_planner/resources/data/plant_species.json"


def _arizona() -> dict:
    return {k: r for k, r in get_species_db().items() if TAG in r.get("regions", [])}


def test_arizona_set_size() -> None:
    assert len(_arizona()) == COUNT


def test_the_bundled_catalogue_has_164_records() -> None:
    assert len(get_species_db()) == 164


def test_arizona_records_carry_no_calendar() -> None:
    """The weeks are relative to a LAST FROST date, which means nothing in the lower desert.

    The compiled calendars were temperate-garden numbers and sowed cool-season greens
    in autumn relative to a spring frost; they were dropped on purpose, so a placed
    Arizona plant makes no sow/harvest task rather than a wrong one.
    """
    for sci, rec in _arizona().items():
        for field in CALENDAR_FIELDS:
            assert field not in rec, f"{sci}: {field}"


def test_new_keys_belong_to_the_arizona_records_alone() -> None:
    arizona = _arizona()
    for key, rec in get_species_db().items():
        if key in arizona:
            assert rec["regions"] == [TAG], key
        else:
            for new_key in ARIZONA_ONLY_KEYS:
                assert new_key not in rec, f"{key}: {new_key}"


def test_usda_symbol_is_set_by_the_importer_for_all_but_one() -> None:
    missing = [r["scientific_name"] for r in _arizona().values() if not r.get("usda_symbol")]
    assert missing == [NO_USDA_SYMBOL]
    for rec in _arizona().values():
        symbol = rec.get("usda_symbol")
        if symbol:
            assert symbol == symbol.upper() and symbol.isalnum(), rec["scientific_name"]


@pytest.mark.parametrize("sci", sorted(ARIZONA_SPECIES))
def test_scientific_and_common_name_resolve(sci: str) -> None:
    record = lookup_species(sci)
    assert record is not None
    assert lookup_species(ARIZONA_SPECIES[sci]) is record


@pytest.mark.parametrize(
    ("alias", "sci"),
    [
        ("orchid tree", "Bauhinia variegata"),
        ("Phanera variegata", "Bauhinia variegata"),
        ("tipu", "Tipuana tipu"),
        ("arizona mesquite", "Prosopis velutina"),
        ("grapefruit", "Citrus x paradisi"),
        ("black-eyed pea", "Vigna unguiculata"),
        ("blue paloverde", "Parkinsonia florida"),
        ("cercidium floridum", "Parkinsonia florida"),
    ],
)
def test_common_name_aliases(alias: str, sci: str) -> None:
    record = lookup_species(alias)
    assert record is not None
    assert record["scientific_name"] == sci


def test_no_arizona_name_or_alias_belongs_to_another_record() -> None:
    owners: dict[str, set[str]] = {}
    for sci, rec in get_species_db().items():
        names = [rec["scientific_name"], rec.get("common_name", ""), *rec.get("aliases", [])]
        for name in names:
            if name.strip():
                owners.setdefault(name.casefold().strip(), set()).add(sci)
    arizona = set(_arizona())
    collisions = {n: o for n, o in owners.items() if len(o) > 1 and o & arizona}
    assert not collisions


def test_every_arizona_record_is_complete_and_sane() -> None:
    required = (
        "family", "genus", "cycle", "min_height_cm", "max_height_cm", "min_spread_cm",
        "max_spread_cm", "sun_requirement", "water_needs", "hardiness_zone_min",
        "hardiness_zone_max", "ph_min", "ph_max", "edible_parts", "nutrient_demand",
        "n_demand", "p_demand", "k_demand", "permaculture_layer",
    )
    for sci, rec in _arizona().items():
        for key in required:
            assert rec.get(key) not in (None, ""), f"{sci}: {key}"
        assert rec["min_height_cm"] <= rec["max_height_cm"], sci
        assert rec["min_spread_cm"] <= rec["max_spread_cm"], sci
        assert rec["hardiness_zone_min"] <= rec["hardiness_zone_max"], sci
        assert rec["ph_min"] <= rec["ph_max"], sci
        assert rec["edible"] == bool(rec["edible_parts"]), sci
        assert rec["genus"] == rec["scientific_name"].split()[0], sci
        for field in rec.get("uncertain_fields", []):
            # A field flagged uncertain and then dropped (the calendar, see above) is
            # allowed to stay in the list; any other flagged field must exist.
            assert field in rec or field in CALENDAR_FIELDS, f"{sci}: {field} not on record"


def test_bare_genus_names_stay_unclaimed() -> None:
    """Bare "mesquite" / "palo verde" name several species, so no record answers to them."""
    assert lookup_species("mesquite") is None
    assert lookup_species("palo verde") is None


def test_toxic_landscape_plants_are_not_edible() -> None:
    for sci in ("nerium oleander", "lantana camara", "caesalpinia pulcherrima"):
        rec = get_species_entry(sci)
        assert rec["edible"] is False
        assert not rec["edible_parts"]


def test_every_nitrogen_fixer_among_them_cites_a_source() -> None:
    data = json.loads(_DATA.read_text(encoding="utf-8"))
    sources = " ".join(data["sources"]).casefold()
    fixers = [r for r in _arizona().values() if "nitrogen_fixer" in r.get("functions", [])]
    assert fixers
    for rec in fixers:
        sci = rec["scientific_name"]
        # A source names the species (or the synonym the source itself uses).
        names = {sci.casefold(), rec["common_name"].casefold(),
                 *(a.casefold() for a in rec.get("aliases", []))}
        names |= {n for n in ("acacia farnesiana",) if sci == "Vachellia farnesiana"}
        assert any(n in sources for n in names), f"{sci}: no cited source for nitrogen fixation"
