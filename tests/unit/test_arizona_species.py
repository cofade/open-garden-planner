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
#: Keys only these records carry (the older 125 records never have them).
ARIZONA_ONLY_KEYS = ("regions", "uncertain_fields", "notes")
#: The eight calendar fields: weeks relative to the record's frost anchor.
CALENDAR_FIELDS = (
    "indoor_sow_start", "indoor_sow_end", "direct_sow_start", "direct_sow_end",
    "transplant_start", "transplant_end", "harvest_start", "harvest_end",
)
#: The seven lower-desert annuals whose windows were removed in PR #1196. Three
#: regained reviewed, cited windows in #1249 Phase 2: anchor, sow weeks, harvest weeks.
REANCHORED_ARIZONA_CALENDARS = {
    "Abelmoschus esculentus": ("last_frost", (2, 3), (12, 17)),
    "Cucurbita moschata": ("last_frost", (1, 2), (14, 19)),
    "Brassica juncea": ("first_frost", (-11, -3), (-6, 4)),
}
#: The four that stay calendar-less, each with the limit its notes must state.
CALENDAR_LESS_REVIEWED = {
    "Vigna unguiculata": "summer heat",
    "Phaseolus acutifolius": "monsoon",
    "Hibiscus sabdariffa": "short-day",
    "Pachyrhizus erosus": "photoperiod",
}
REVIEWED_SEVEN = set(REANCHORED_ARIZONA_CALENDARS) | set(CALENDAR_LESS_REVIEWED)
_DATA = Path(__file__).resolve().parents[2] / "src/open_garden_planner/resources/data/plant_species.json"


def _arizona() -> dict:
    return {k: r for k, r in get_species_db().items() if TAG in r.get("regions", [])}


def _arizona_by_scientific_name() -> dict:
    return {r["scientific_name"]: r for r in _arizona().values()}


def test_arizona_set_size() -> None:
    assert len(_arizona()) == COUNT


def test_the_bundled_catalogue_has_166_records() -> None:
    assert len(get_species_db()) == 166


def test_reviewed_arizona_calendar_partition() -> None:
    """Exactly the seven records that lost their windows in PR #1196 were re-reviewed."""
    assert len(REVIEWED_SEVEN) == 7
    assert set(_arizona_by_scientific_name()) >= REVIEWED_SEVEN


def test_reanchored_arizona_records_carry_only_reviewed_windows() -> None:
    """The three verified records declare their anchor and the exact reviewed weeks."""
    arizona = _arizona_by_scientific_name()
    for sci, (anchor, sow, harvest) in REANCHORED_ARIZONA_CALENDARS.items():
        rec = arizona[sci]
        assert rec["anchor"] == anchor, sci
        assert (rec["direct_sow_start"], rec["direct_sow_end"]) == sow, sci
        assert (rec["harvest_start"], rec["harvest_end"]) == harvest, sci
        for field in ("indoor_sow_start", "indoor_sow_end", "transplant_start", "transplant_end"):
            assert field not in rec, f"{sci}: {field}"


def test_arizona_records_without_reviewed_timing_carry_no_calendar() -> None:
    """Every other Arizona record stays blank rather than shipping an unreviewed date."""
    for sci, rec in _arizona_by_scientific_name().items():
        if sci in REANCHORED_ARIZONA_CALENDARS:
            continue
        assert "anchor" not in rec, sci
        for field in CALENDAR_FIELDS:
            assert field not in rec, f"{sci}: {field}"


def test_calendar_less_reviewed_records_state_their_limit() -> None:
    """The four unanchored records say why they have no frost-relative weeks."""
    arizona = _arizona_by_scientific_name()
    for sci, reason in CALENDAR_LESS_REVIEWED.items():
        note = arizona[sci]["notes"].casefold()
        assert "no sowing or harvest weeks" in note, sci
        assert reason in note, f"{sci}: notes do not state {reason!r}"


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


# --- #1199: the warning-driving fields are cited or uncertain, and drive the right warnings

_PROVENANCE = _DATA.parent / "PROVENANCE.md"
#: Fields whose value drives a warning, a footprint or a display the user reads.
CHECKED_FIELDS = (
    "ph_min", "ph_max", "hardiness_zone_min", "hardiness_zone_max", "max_height_cm",
    "max_spread_cm", "water_needs", "pollination_type", "days_to_maturity_min",
    "days_to_maturity_max",
)


def _cited_fields() -> dict[str, set[str]]:
    """Parse the per-record table of PROVENANCE.md: ``| species | field=CODE, ... |``."""
    text = _PROVENANCE.read_text(encoding="utf-8")
    section = text.split("Cited fields per record", 1)[1].split("**Calendars.**", 1)[0]
    cited: dict[str, set[str]] = {}
    for line in section.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or cells[0] in ("species", "-------"):
            continue
        assert cells[0] not in cited, f"duplicate row: {cells[0]}"
        if cells[1] == "none":
            cited[cells[0]] = set()
            continue
        fields: set[str] = set()
        for part in cells[1].split(","):
            token = part.strip()
            assert "=" in token, f"{cells[0]}: malformed citation {token!r}"
            fields.add(token.split("=", 1)[0].strip())
        cited[cells[0]] = fields
    return cited


@pytest.mark.guard
def test_every_checked_field_is_cited_or_uncertain_and_never_both() -> None:
    cited = _cited_fields()
    assert set(cited) == {r["scientific_name"] for r in _arizona().values()}
    for sci, rec in ((r["scientific_name"], r) for r in _arizona().values()):
        present = {f for f in CHECKED_FIELDS if rec.get(f) is not None}
        uncertain = set(rec.get("uncertain_fields", [])) & set(CHECKED_FIELDS)
        assert cited[sci] <= present, f"{sci}: cites a field the record lacks"
        assert not (cited[sci] & uncertain), f"{sci}: cited and uncertain: {cited[sci] & uncertain}"
        assert cited[sci] | uncertain == present, f"{sci}: neither cited nor uncertain"


def _spec(name: str):
    from open_garden_planner.models.plant_data import PlantSpeciesData

    return PlantSpeciesData.from_dict(lookup_species(name))


def _reasons(ph: float, name: str) -> list[str]:
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.services.soil_service import SoilService

    out = SoilService.get_mismatch_details(SoilTestRecord(date="2026-12-06", ph=ph), [_spec(name)])
    return [code for _spec_, reasons in out for code, _text in reasons]


def test_corrected_ph_ranges_move_the_soil_warning() -> None:
    """USDA PLANTS' tolerance ranges (#1199) replaced the compiled ones; the warning follows."""
    # Saguaro: PLANTS 7.0-9.0 (compiled 6.5-8.0): alkaline desert soil no longer warns, acid soil does.
    assert _reasons(8.8, "saguaro") == []
    assert _reasons(6.6, "saguaro") == ["ph_low"]
    # Oleander: PLANTS 5.5-7.8 (compiled 6.0-8.5): pH 8.2 now warns, pH 5.7 no longer does.
    assert _reasons(8.2, "oleander") == ["ph_high"]
    assert _reasons(5.7, "oleander") == []
    # Prickly pear: PLANTS 7.0-8.5 (compiled 6.0-8.0).
    assert _reasons(8.4, "prickly pear") == []
    assert _reasons(6.5, "prickly pear") == ["ph_low"]


def test_corrected_mature_spread_sets_the_footprint() -> None:
    """The drawn footprint is half ``max_spread_cm`` (core/plant_sizing, #213)."""
    from open_garden_planner.core.plant_sizing import db_spacing_radius_cm

    assert db_spacing_radius_cm(lookup_species("date palm")) == 762.0  # 1524 cm, UA Arboretum
    assert db_spacing_radius_cm(lookup_species("prickly pear")) == 274.5  # 549 cm, AMWUA
    assert db_spacing_radius_cm(lookup_species("century plant")) == 106.5  # 213 cm, was 400


@pytest.mark.guard
def test_every_cited_source_code_is_in_the_legend() -> None:
    text = _PROVENANCE.read_text(encoding="utf-8")
    legend = text.split("Legend:", 1)[1].split("Cited fields per record", 1)[0]
    codes: set[str] = set()
    for line in legend.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] not in ("code", "----"):
            codes.add(cells[0])
    section = text.split("Cited fields per record", 1)[1].split("**Calendars.**", 1)[0]
    used: set[str] = set()
    for line in section.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or cells[0] in ("species", "-------") or cells[1] == "none":
            continue
        for part in cells[1].split(","):
            token = part.strip()
            assert "=" in token, f"{cells[0]}: malformed citation {token!r}"
            used.add(token.split("=", 1)[1].strip())
    assert used and used == codes, f"legend-only: {codes - used}; used-only: {used - codes}"
