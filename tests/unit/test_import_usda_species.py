"""Offline tests for ``scripts/import_usda_species.py`` (fixtures only, no network)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "import_usda_species.py"

PLANTS_CSV = (
    '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family",'
    '"Duration","Growth Habit","Native Status"\n'
    '"OLEU","","Olea europaea L.","common olive","Oleaceae","Perennial","Tree","L48 (I)"\n'
    '"NEOL","","Nerium oleander L.","oleander","Apocynaceae","Perennial","Shrub","L48 (I)"\n'
    '"CIPA","","Citrus × paradisi Macfad.","grapefruit","Rutaceae","Perennial","Tree","L48 (I)"\n'
    '"BRCAC","","Brassica oleracea L. var. capitata L.","cabbage","Brassicaceae",'
    '"Annual, Biennial","Forb/herb","L48 (I)"\n'
    '"PHFL","","Parkinsonia florida (Benth. ex A. Gray) S. Watson","blue paloverde",'
    '"Fabaceae","Perennial","Tree","L48 (N)"\n'
    '"PHFL","CEFL","Cercidium floridum Benth. ex A. Gray","","","","",""\n'
    # a species and its variety: two accepted rows with different symbols
    '"SOLY2","","Solanum lycopersicum L.","garden tomato","Solanaceae","Annual","Forb/herb","L48 (I)"\n'
    '"SOLYL","","Solanum lycopersicum L. var. cerasiforme (Dunal) A. Gray","cherry tomato",'
    '"Solanaceae","Annual","Forb/herb","L48 (I)"\n'
    # a misapplied synonym (non Mill.) listed BEFORE the real species, as in the checklist
    '"ZIZI","","Ziziphus jujuba Mill.","jujube","Rhamnaceae","Perennial","Tree","L48 (I)"\n'
    '"ZIMA","","Ziziphus mauritiana Lam.","Indian jujube","Rhamnaceae","Perennial","Tree","L48 (I)"\n'
    '"ZIMA","ZIJU","Ziziphus jujuba (L.) Lam., non Mill.","","","","",""\n'
    # a synonym that points at two different accepted symbols is ambiguous
    '"AAAA","","Aaa aaa L.","","","","",""\n'
    '"BBBB","","Bbb bbb L.","","","","",""\n'
    '"AAAA","SYNO","Syn onym L.","","","","",""\n'
    '"BBBB","SYNO","Syn onym Mill.","","","","",""\n'
    # the rows the importer's apple override is verified against
    '"MAPU","","Malus pumila Mill.","paradise apple","Rosaceae","Perennial","Tree","L48 (I)"\n'
    '"MAPU","MADO4","Malus domestica auct. non Borkh.","","","","",""\n'
    # two accepted rows with the same name but different symbols: a homonym
    '"HOM1","","Hom onym Scop.","","","","",""\n'
    '"HOM2","","Hom onym L.","","","","",""\n'
)
STATE_CSV = (
    '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
    '"NEOL","","Nerium oleander L.","oleander","Apocynaceae"\n'
)
GRIN_TSV = "Name\tFamily\tGenus\nTipuana tipu\tFabaceae\tTipuana\n"


@pytest.fixture(scope="module")
def imp() -> ModuleType:
    spec = importlib.util.spec_from_file_location("import_usda_species", _SCRIPT)
    assert spec
    assert spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["import_usda_species"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_normalize_name_strips_authors_and_the_hybrid_sign_and_keeps_rank(imp: ModuleType) -> None:
    n = imp.normalize_name
    assert n("Olea europaea L.") == "olea europaea"
    assert n("Citrus × paradisi Macfad.") == "citrus paradisi"
    assert n("Citrus x paradisi") == "citrus paradisi"
    assert n("Brassica oleracea L. var. capitata L.") == "brassica oleracea var. capitata"
    assert n("Solanum lycopersicum L. var. cerasiforme (Dunal) A. Gray") == (
        "solanum lycopersicum var. cerasiforme")
    assert n("Zea mays L. ssp. mays") == "zea mays subsp. mays"
    assert n("Rosa canina L. f. alba") == "rosa canina f. alba"
    assert n("Hook. f. x") == "hook. f."  # a trailing rank with no epithet is an author
    assert n("Brassica oleracea var. capitata") == "brassica oleracea var. capitata"
    assert n("Carex alba") == "carex alba"


def test_synonyms_resolve_to_the_accepted_record(imp: ModuleType) -> None:
    plants = imp.parse_plants(PLANTS_CSV)
    assert plants["cercidium floridum"]["symbol"] == "PHFL"
    assert plants["parkinsonia florida"]["native"] == "L48 (N)"


def test_missing_columns_fail_loudly(imp: ModuleType) -> None:
    with pytest.raises(ValueError, match="lacks"):
        imp.parse_plants("a,b\n1,2\n")


def test_merge_never_overwrites_hand_curated_fields(imp: ModuleType) -> None:
    rec = {"scientific_name": "Olea europaea", "family": "Hand", "cycle": "annual",
           "max_height_cm": 1500.0, "genus": "Olea"}
    changed = imp.merge_record(rec, imp.parse_plants(PLANTS_CSV)["olea europaea"], None)
    assert rec["family"] == "Hand"
    assert rec["cycle"] == "annual"
    assert rec["max_height_cm"] == 1500.0
    assert rec["usda_symbol"] == "OLEU"
    assert rec["usda_native_status"] == "L48 (I)"
    assert "family" not in changed
    assert "usda_symbol" in changed


def test_merge_fills_only_absent_taxonomy_and_cycle(imp: ModuleType) -> None:
    rec = {"scientific_name": "Nerium oleander"}
    imp.merge_record(rec, imp.parse_plants(PLANTS_CSV)["nerium oleander"], None)
    assert rec["family"] == "Apocynaceae"
    assert rec["cycle"] == "perennial"


def test_import_owned_keys_refresh_on_rerun(imp: ModuleType) -> None:
    rec = {"scientific_name": "Nerium oleander", "usda_native_status": "stale"}
    imp.merge_record(rec, imp.parse_plants(PLANTS_CSV)["nerium oleander"], None)
    assert rec["usda_native_status"] == "L48 (I)"


def test_state_presence_and_grin(imp: ModuleType) -> None:
    rec = {"scientific_name": "Nerium oleander"}
    imp.merge_record(rec, None, None, imp.parse_state_checklist(STATE_CSV))
    assert rec["usda_state_presence"] == ["AZ"]
    tipu = {"scientific_name": "Tipuana tipu"}
    imp.merge_record(tipu, None, imp.parse_grin(GRIN_TSV)["tipuana tipu"])
    assert tipu["family"] == "Fabaceae"
    assert tipu["genus"] == "Tipuana"


def test_main_dry_run_then_write_is_idempotent(imp: ModuleType, tmp_path: Path) -> None:
    species = tmp_path / "species.json"
    original = {"plants": [{"scientific_name": "Olea europaea", "common_name": "Olive"},
                           {"scientific_name": "Unlisted plant", "common_name": "X"}]}
    species.write_bytes(imp.dumps(original).encode("utf-8"))
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--species-json", str(species)]
    before = species.read_bytes()
    assert imp.main(base) == 0
    assert species.read_bytes() == before  # dry run
    assert imp.main([*base, "--write"]) == 0
    once = species.read_bytes()
    assert imp.main([*base, "--write"]) == 0
    assert species.read_bytes() == once
    data = json.loads(once)
    assert data["plants"][0]["usda_symbol"] == "OLEU"
    assert "usda_symbol" not in data["plants"][1]
    assert b"\r\n" not in once and once.endswith(b"}\n")


def test_fetch_refuses_other_hosts_and_plain_http(imp: ModuleType, tmp_path: Path) -> None:
    for url in ("https://example.com/x.csv", "http://plants.usda.gov/x.csv"):
        with pytest.raises(ValueError, match="allow-listed"):
            imp.fetch_cached(url, tmp_path)


def test_fetch_is_rate_limited_and_cached(imp: ModuleType, tmp_path: Path) -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    class _Resp:
        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b"Symbol,Scientific Name\n"

    def opener(request: object, timeout: int) -> _Resp:
        calls.append(request.full_url)  # type: ignore[attr-defined]
        return _Resp()

    url = "https://plants.usda.gov/x.csv"
    first = imp.fetch_cached(url, tmp_path, 3.0, opener=opener, sleep=sleeps.append)
    second = imp.fetch_cached(url, tmp_path, 3.0, opener=opener, sleep=sleeps.append)
    assert first == second
    assert len(calls) == 1
    assert sleeps == [3.0]


def test_species_file_matches_importer_formatting(imp: ModuleType) -> None:
    # compared without line endings: a Windows checkout may convert LF to CRLF
    raw = imp.SPECIES_JSON.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert imp.dumps(json.loads(raw)) == raw


def test_a_variety_never_collapses_onto_its_species(imp: ModuleType) -> None:
    plants = imp.parse_plants(PLANTS_CSV)
    assert plants["solanum lycopersicum"]["symbol"] == "SOLY2"
    assert plants["solanum lycopersicum var. cerasiforme"]["symbol"] == "SOLYL"
    assert plants["brassica oleracea var. capitata"]["symbol"] == "BRCAC"


def test_a_misapplied_synonym_does_not_steal_the_species(imp: ModuleType) -> None:
    plants = imp.parse_plants(PLANTS_CSV)
    assert plants["ziziphus jujuba"]["symbol"] == "ZIZI"
    assert plants["ziziphus mauritiana"]["symbol"] == "ZIMA"


def test_ambiguous_synonyms_and_homonyms_stay_unmatched(imp: ModuleType) -> None:
    plants = imp.parse_plants(PLANTS_CSV)
    assert "syn onym" not in plants  # two accepted symbols: no first-wins guess
    assert "hom onym" not in plants  # two accepted rows share the name


def test_check_mode_fails_on_drift_and_never_writes(imp: ModuleType, tmp_path: Path) -> None:
    species = tmp_path / "species.json"
    original = {"plants": [{"scientific_name": "Olea europaea", "common_name": "Olive"}]}
    species.write_bytes(imp.dumps(original).encode("utf-8"))
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--species-json", str(species)]
    before = species.read_bytes()
    assert imp.main([*base, "--check"]) == 1  # the file lacks the symbol the import adds
    assert species.read_bytes() == before
    assert imp.main([*base, "--write"]) == 0
    assert imp.main([*base, "--check"]) == 0  # in step now


def test_a_fixture_with_only_a_variety_row_has_no_bare_species_row(imp: ModuleType) -> None:
    # fixture-only: this checklist lists Brassica oleracea only as a variety, so the bare
    # species has no row here (the real checklist has its own; nothing is asserted about it)
    assert "brassica oleracea" not in imp.parse_plants(PLANTS_CSV)


def test_the_species_takes_its_own_symbol_not_an_excluded_subspecies(imp: ModuleType) -> None:
    csv = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
        '"PASA2","","Pastinaca sativa L.","wild parsnip","Apiaceae"\n'
        '"PASA2","PASAP","Pastinaca sativa L. var. pratensis Pers.","",""\n'
        '"PASAS2","","Pastinaca sativa L. ssp. sylvestris (Mill.) Rouy & E.G. Camus [excluded]","","Apiaceae"\n'
    )
    plants = imp.parse_plants(csv)
    assert plants["pastinaca sativa"]["symbol"] == "PASA2"




HYBRID_CSV = (
    '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
    '"FRAN","","Fragaria ×ananassa Duchesne ex Rozier (pro sp.)","strawberry","Rosaceae"\n'
    '"CIPA","","Citrus × paradisi Macfad.","grapefruit","Rutaceae"\n'
    '"MEPI","","Mentha x piperita L.","peppermint","Lamiaceae"\n'
    '"FRVE","","Fragaria vesca L.","woodland strawberry","Rosaceae"\n'
)


@pytest.mark.parametrize("name", [
    "Fragaria ananassa", "Fragaria ×ananassa", "Fragaria × ananassa",
    "Fragaria x ananassa", "Fragaria ×ananassa Duchesne ex Rozier (pro sp.)",
])
def test_a_hybrid_name_matches_with_and_without_its_sign(imp: ModuleType, name: str) -> None:
    plants = imp.parse_plants(HYBRID_CSV)
    assert plants[imp.normalize_name(name)]["symbol"] == "FRAN"


def test_hybrid_sign_forms_match_for_the_other_hybrids(imp: ModuleType) -> None:
    plants = imp.parse_plants(HYBRID_CSV)
    for name in ("Citrus paradisi", "Citrus x paradisi", "Citrus ×paradisi"):
        assert plants[imp.normalize_name(name)]["symbol"] == "CIPA"
    for name in ("Mentha piperita", "Mentha × piperita", "Mentha ×piperita"):
        assert plants[imp.normalize_name(name)]["symbol"] == "MEPI"


def test_dropping_the_hybrid_sign_never_merges_two_different_species(imp: ModuleType) -> None:
    plants = imp.parse_plants(HYBRID_CSV)
    assert imp.normalize_name("Fragaria ×ananassa") != imp.normalize_name("Fragaria vesca")
    assert plants[imp.normalize_name("Fragaria vesca")]["symbol"] == "FRVE"
    assert imp.normalize_name("Fragaria chiloensis") not in plants
    # a different genus with the same epithet is a different taxon
    assert imp.normalize_name("Duchesnea ananassa") not in plants
    # the sign never swallows the rank rules
    assert imp.normalize_name("Rosa ×alba L. var. suaveolens") == "rosa alba var. suaveolens"


def test_an_excluded_row_is_an_accepted_row(imp: ModuleType) -> None:
    # USDA's [excluded] marks a taxon outside the database's geographic scope, not an
    # invalid name: where it is the only accepted row, its symbol is the right one
    csv = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
        '"CACH30","","Capsicum chinense Jacq. [excluded]","habanero","Solanaceae"\n'
        '"RUFR80","","Rubus fruticosus L. [excluded]","blackberry","Rosaceae"\n'
    )
    plants = imp.parse_plants(csv)
    assert plants["capsicum chinense"]["symbol"] == "CACH30"
    assert plants["rubus fruticosus"]["symbol"] == "RUFR80"


def _species_file(imp: ModuleType, tmp_path: Path, records: list[dict]) -> Path:
    species = tmp_path / "species.json"
    species.write_bytes(imp.dumps({"plants": records}).encode("utf-8"))
    return species


def test_an_unmatched_record_loses_its_import_owned_keys(imp: ModuleType, tmp_path: Path) -> None:
    stale = {"scientific_name": "Unlisted plant", "common_name": "X", "usda_symbol": "HAND",
             "usda_native_status": "L48 (N)", "family": "Kept"}
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive", "usda_symbol": "OLEU"},
        stale,
    ])
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--species-json", str(species)]
    before = species.read_bytes()
    assert imp.main([*base, "--check"]) == 1  # a hand-set symbol is drift
    assert species.read_bytes() == before
    assert imp.main([*base, "--write"]) == 0
    records = json.loads(species.read_text(encoding="utf-8"))["plants"]
    assert records[0]["usda_symbol"] == "OLEU"  # the matched record is untouched
    assert "usda_symbol" not in records[1]
    assert "usda_native_status" not in records[1]
    assert records[1]["family"] == "Kept"  # only import-owned keys go
    assert imp.main([*base, "--check"]) == 0


MALUS_CSV = (
    '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
    '"MAPU","","Malus pumila Mill.","paradise apple","Rosaceae"\n'
    '"MAPU","MADO4","Malus domestica auct. non Borkh.","",""\n'
    '"ZIZI","","Ziziphus jujuba Mill.","jujube","Rhamnaceae"\n'
    '"ZIMA","","Ziziphus mauritiana Lam.","Indian jujube","Rhamnaceae"\n'
    '"ZIMA","ZIJU","Ziziphus jujuba (L.) Lam., non Mill.","",""\n'
)


def test_overrides_hold_exactly_the_documented_apple(imp: ModuleType) -> None:
    assert set(imp.OVERRIDES) == {"malus domestica"}
    assert imp.OVERRIDES["malus domestica"][0] == "MAPU"
    assert "Malus pumila" in imp.OVERRIDES["malus domestica"][1]
    assert set(imp.OVERRIDE_EVIDENCE) == set(imp.OVERRIDES)


def test_the_apple_override_is_applied(imp: ModuleType) -> None:
    plants = imp.parse_plants(MALUS_CSV, overrides=imp.OVERRIDES)
    assert plants["malus domestica"]["symbol"] == "MAPU"
    assert plants["malus pumila"]["symbol"] == "MAPU"
    # without the table the misapplied synonym stays unmatched
    assert "malus domestica" not in imp.parse_plants(MALUS_CSV)


def test_the_override_does_not_loosen_the_general_auct_rule(imp: ModuleType) -> None:
    plants = imp.parse_plants(MALUS_CSV, overrides=imp.OVERRIDES)
    assert plants["ziziphus jujuba"]["symbol"] == "ZIZI"
    assert plants["ziziphus mauritiana"]["symbol"] == "ZIMA"


@pytest.mark.parametrize("csv_text", [
    # the synonym row is missing
    MALUS_CSV.replace('"MAPU","MADO4","Malus domestica auct. non Borkh.","",""\n', ""),
    # the symbol is missing
    MALUS_CSV.replace('"MAPU","","Malus pumila Mill.","paradise apple","Rosaceae"\n', "")
        .replace('"MAPU","MADO4"', '"MAPX","MADO4"'),
    # the synonym row names another symbol
    MALUS_CSV.replace('"MAPU","MADO4"', '"MAPU","MADO9"'),
])
def test_override_verification_fails_without_its_rows(imp: ModuleType, csv_text: str) -> None:
    with pytest.raises(imp.OverrideError, match="MAPU"):
        imp.parse_plants(csv_text, overrides=imp.OVERRIDES)


def test_main_refuses_when_the_override_cannot_be_verified(
        imp: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    species = _species_file(imp, tmp_path, [{"scientific_name": "Malus domestica"}])
    good, bad = tmp_path / "good.csv", tmp_path / "bad.csv"
    good.write_text(MALUS_CSV, encoding="utf-8")
    bad.write_text(MALUS_CSV.replace('"MAPU","MADO4","Malus domestica auct. non Borkh.","",""\n', ""),
                   encoding="utf-8")
    base = ["--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, "--plants-csv", str(bad), flag]) == 2
        assert "MADO4" in capsys.readouterr().err
        assert species.read_bytes() == before
    assert imp.main([*base, "--plants-csv", str(good), "--check"]) == 1  # symbol to add
    assert imp.main([*base, "--plants-csv", str(good), "--write"]) == 0
    assert json.loads(species.read_text(encoding="utf-8"))["plants"][0]["usda_symbol"] == "MAPU"
    assert imp.main([*base, "--plants-csv", str(good), "--check"]) == 0


# --- the shipped data against a real extract of the PLANTS checklist -----------------------
#
# ``tests/data/usda_plantlst_extract.txt`` is the header line of USDA's ``plantlst.txt`` and
# ONLY the rows whose names (accepted or synonym, through ``normalize_name``) match one of the
# species in ``plant_species.json``, plus the accepted rows those rows point to (the MAPU row
# that the MADO4 synonym row names). USDA PLANTS is a US government work in the public domain.
EXTRACT = Path(__file__).parent.parent / "data" / "usda_plantlst_extract.txt"


def _shipped(imp: ModuleType) -> dict[str, dict]:
    data = json.loads(imp.SPECIES_JSON.read_text(encoding="utf-8"))
    return {r["scientific_name"]: r for r in data["plants"]}


def test_the_shipped_species_file_is_what_the_import_produces(imp: ModuleType) -> None:
    assert imp.main(["--plants-csv", str(EXTRACT), "--species-json", str(imp.SPECIES_JSON),
                     "--check"]) == 0


def test_a_hand_edited_symbol_fails_the_check_against_the_extract(
    imp: ModuleType, tmp_path: Path
) -> None:
    data = json.loads(imp.SPECIES_JSON.read_text(encoding="utf-8"))
    next(r for r in data["plants"] if r["scientific_name"] == "Pastinaca sativa")[
        "usda_symbol"
    ] = "PASAX"
    temp = tmp_path / "plant_species.json"
    temp.write_bytes(imp.dumps(data).encode("utf-8"))
    assert imp.main(["--plants-csv", str(EXTRACT), "--species-json", str(temp), "--check"]) == 1


@pytest.mark.guard
def test_the_shipped_parsnip_strawberry_and_apple_symbols_come_from_the_extract(
    imp: ModuleType,
) -> None:
    text = EXTRACT.read_text(encoding="utf-8")
    plants = imp.parse_plants(text, imp.OVERRIDES)
    shipped = _shipped(imp)
    for name, symbol in (("Pastinaca sativa", "PASA2"), ("Fragaria ananassa", "FRAN"),
                         ("Malus domestica", "MAPU")):
        assert plants[imp.normalize_name(name)]["symbol"] == symbol
        assert shipped[name]["usda_symbol"] == symbol
