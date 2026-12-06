"""Offline tests for ``scripts/import_usda_species.py`` (fixtures only, no network)."""

from __future__ import annotations

import email.message
import importlib.util
import io
import json
import sys
import urllib.request
import urllib.response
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


# --- the sources are checked separately; an empty checklist is refused ---------------------


def _write_inputs(imp: ModuleType, tmp_path: Path, records: list[dict]) -> tuple[Path, Path]:
    species = _species_file(imp, tmp_path, records)
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    return species, csv_path


def test_a_stale_symbol_fails_the_check_when_only_grin_matches(
    imp: ModuleType, tmp_path: Path
) -> None:
    # Tipuana is in GRIN but not in the PLANTS checklist: its symbol has no backing.
    species, csv_path = _write_inputs(imp, tmp_path, [
        {"scientific_name": "Tipuana tipu", "common_name": "Tipu", "usda_symbol": "STALE",
         "usda_native_status": "L48 (I)"},
    ])
    grin = tmp_path / "grin.tsv"
    grin.write_text(GRIN_TSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--grin-tsv", str(grin),
            "--species-json", str(species)]
    before = species.read_bytes()
    assert imp.main([*base, "--check"]) == 1
    assert species.read_bytes() == before
    assert imp.main([*base, "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert "usda_symbol" not in record and "usda_native_status" not in record
    assert record["genus"] == "Tipuana"  # GRIN's own fields still merge
    assert imp.main([*base, "--check"]) == 0
    # A GRIN-only run says nothing about the PLANTS-owned keys.
    species.write_bytes(before)
    assert imp.main(["--grin-tsv", str(grin), "--species-json", str(species), "--check"]) == 1
    assert json.loads(species.read_text(encoding="utf-8"))["plants"][0]["usda_symbol"] == "STALE"


@pytest.mark.parametrize("empty", ["", PLANTS_CSV.split("\n", 1)[0] + "\n"])
@pytest.mark.parametrize("flag", ["--check", "--write"])
def test_an_empty_supplied_checklist_is_refused(
    imp: ModuleType, tmp_path: Path, empty: str, flag: str
) -> None:
    species, _ = _write_inputs(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive", "usda_symbol": "OLEU"}])
    bad = tmp_path / "empty.csv"
    bad.write_text(empty, encoding="utf-8")
    before = species.read_bytes()
    assert imp.main(["--plants-csv", str(bad), "--species-json", str(species), flag]) == 2
    assert species.read_bytes() == before


def test_an_empty_state_checklist_is_refused(imp: ModuleType, tmp_path: Path) -> None:
    species, csv_path = _write_inputs(imp, tmp_path, [
        {"scientific_name": "Nerium oleander", "common_name": "Oleander"}])
    bad = tmp_path / "state.csv"
    bad.write_text(STATE_CSV.split("\n", 1)[0] + "\n", encoding="utf-8")
    before = species.read_bytes()
    assert imp.main(["--plants-csv", str(csv_path), "--state-csv", str(bad),
                     "--species-json", str(species), "--write"]) == 2
    assert species.read_bytes() == before


def test_the_selected_state_is_what_is_recorded(imp: ModuleType, tmp_path: Path) -> None:
    species, csv_path = _write_inputs(imp, tmp_path, [
        {"scientific_name": "Nerium oleander", "common_name": "Oleander"}])
    state_csv = tmp_path / "state.csv"
    state_csv.write_text(STATE_CSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--state-csv", str(state_csv),
            "--species-json", str(species)]

    def presence() -> list[str]:
        return json.loads(species.read_text(encoding="utf-8"))["plants"][0]["usda_state_presence"]

    assert imp.main([*base, "--state", "CA", "--write"]) == 0
    assert presence() == ["CA"]
    assert imp.main([*base, "--state", "ca", "--check"]) == 0  # idempotent
    assert imp.main([*base, "--state", "AZ", "--write"]) == 0  # another state is added
    assert presence() == ["AZ", "CA"]
    assert imp.main([*base, "--state", "CA", "--check"]) == 0


def test_a_record_missing_from_the_state_checklist_loses_only_that_state(
    imp: ModuleType,
) -> None:
    record = {"scientific_name": "Olea europaea", "usda_state_presence": ["AZ", "CA"]}
    imp.merge_record(record, None, None, imp.parse_state_checklist(STATE_CSV), "CA")
    assert record["usda_state_presence"] == ["AZ"]
    imp.merge_record(record, None, None, imp.parse_state_checklist(STATE_CSV), "AZ")
    assert "usda_state_presence" not in record


def test_a_bad_state_code_is_a_usage_error(imp: ModuleType, tmp_path: Path) -> None:
    species, csv_path = _write_inputs(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive"}])
    with pytest.raises(SystemExit):
        imp.main(["--plants-csv", str(csv_path), "--species-json", str(species),
                  "--state", "California"])


ACLEISANTHES = (
    '"ACWR3","","Acleisanthes wrightii (A. Gray) Benth. & Hook. f. ex Hemsl.",'
    '"Wright\'s trumpets","Nyctaginaceae"'
)


def test_author_abbreviations_are_never_read_as_ranks(imp: ModuleType) -> None:
    n = imp.normalize_name
    assert n("Acleisanthes wrightii (A. Gray) Benth. & Hook. f. ex Hemsl.") == (
        "acleisanthes wrightii")
    assert n("Carex alba Scop. f. ex Smith") == "carex alba"
    assert n("Genus species f. alba") == "genus species f. alba"
    assert n("Genus species Hook. f. var. alba Hook. f.") == "genus species var. alba"


@pytest.mark.guard
def test_the_acleisanthes_checklist_row_parses_to_its_binomial(imp: ModuleType) -> None:
    header = EXTRACT.read_text(encoding="utf-8").split("\n", 1)[0]
    plants = imp.parse_plants(header + "\n" + ACLEISANTHES + "\n")
    assert list(plants) == ["acleisanthes wrightii"]
    assert plants["acleisanthes wrightii"]["symbol"] == "ACWR3"
    assert ACLEISANTHES.replace("\\'", "'") in EXTRACT.read_text(encoding="utf-8")


class _Hop(urllib.request.HTTPSHandler):
    """An https handler that answers every request with a redirect to ``target``."""

    def __init__(self, target: str) -> None:
        super().__init__()
        self.target = target

    def https_open(self, req):
        headers = email.message.Message()
        headers["Location"] = self.target
        response = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, 302)
        response.msg = "Found"
        return response


@pytest.mark.parametrize("target", [
    "http://plants.usda.gov/elsewhere.txt",
    "https://example.com/elsewhere.txt",
    "//example.com/elsewhere.txt",
])
def test_a_redirect_off_the_allow_list_or_to_http_is_refused(
    imp: ModuleType, tmp_path: Path, target: str
) -> None:
    opener = urllib.request.build_opener(imp._CheckedRedirects, _Hop(target))
    with pytest.raises(ValueError, match="allow-listed"):
        imp.fetch_cached("https://plants.usda.gov/x.txt", tmp_path, 0,
                         opener=opener.open, sleep=lambda _s: None)
    assert not list(tmp_path.glob("*.txt"))  # nothing cached from a refused hop


def test_the_default_opener_checks_redirects(imp: ModuleType) -> None:
    assert any(isinstance(h, imp._CheckedRedirects) for h in imp.checked_opener().handlers)
    # an allowed hop (https, allow-listed host) is not refused by the check itself
    imp.check_url("https://www.ars-grin.gov/next")


# --- review 2026-12: source ownership, ambiguity and duplicate rows ---------------------------


def test_a_plants_only_run_keeps_state_presence(imp: ModuleType, tmp_path: Path) -> None:
    """A PLANTS checklist says nothing about a state list it was not given.

    A record absent from PLANTS loses the PLANTS-owned keys, but its ``usda_state_presence``
    stays: only a supplied state checklist may add or remove a state code.
    """
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Unlisted plant", "common_name": "X",
         "usda_state_presence": ["AZ", "CA"], "usda_symbol": "STALE",
         "usda_native_status": "L48 (I)"},
    ])
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    base = ["--plants-csv", str(csv_path), "--species-json", str(species)]
    assert imp.main([*base, "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert record["usda_state_presence"] == ["AZ", "CA"]
    assert "usda_symbol" not in record
    assert "usda_native_status" not in record
    assert imp.main([*base, "--check"]) == 0


def test_a_state_checklist_without_a_plants_row_adds_only_its_state(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A state list is authoritative for presence even when PLANTS does not carry the taxon;
    it adds or removes the selected code and leaves the other states alone."""
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Unlisted plant", "common_name": "X",
         "usda_state_presence": ["AZ"]},
    ])
    csv_path = tmp_path / "plants.csv"
    csv_path.write_text(PLANTS_CSV, encoding="utf-8")
    state_csv = tmp_path / "state.csv"
    state_csv.write_text(
        STATE_CSV.split("\n", 1)[0] + '\n"UNLI","","Unlisted plant","",""\n',
        encoding="utf-8",
    )
    base = ["--plants-csv", str(csv_path), "--state-csv", str(state_csv),
            "--species-json", str(species)]
    assert imp.main([*base, "--state", "CA", "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert record["usda_state_presence"] == ["AZ", "CA"]
    assert imp.main([*base, "--state", "CA", "--check"]) == 0


def test_a_state_checklist_naming_the_accepted_symbol_marks_presence(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A state list may carry the accepted symbol instead of the bundled synonym name.

    ``Malus domestica`` is the named apple override for the checklist's accepted
    ``Malus pumila``/``MAPU``; a state list naming ``MAPU`` therefore marks it present.
    """
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Malus domestica", "common_name": "Apple",
         "usda_state_presence": ["AZ"]},
    ])
    plants_csv = tmp_path / "plants.csv"
    plants_csv.write_text(MALUS_CSV, encoding="utf-8")
    state_csv = tmp_path / "state.csv"
    state_csv.write_text(
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
        '"MAPU","","Malus pumila Mill.","paradise apple","Rosaceae"\n',
        encoding="utf-8",
    )
    base = ["--plants-csv", str(plants_csv), "--state-csv", str(state_csv),
            "--species-json", str(species)]
    assert imp.main([*base, "--state", "CA", "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert record["usda_state_presence"] == ["AZ", "CA"]
    assert record["usda_symbol"] == "MAPU"
    assert imp.main([*base, "--state", "CA", "--check"]) == 0


def test_a_blank_required_symbol_is_refused_instead_of_backing_a_stale_value(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A row with a name but no Symbol cannot back anything: refuse the file, write nothing.

    Skipping the blank value used to leave a stale ``usda_symbol`` in the catalog and let
    ``--check`` report success.
    """
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive", "usda_symbol": "STALE"},
    ])
    bad = tmp_path / "blank-symbol.csv"
    bad.write_text(
        PLANTS_CSV.replace('"OLEU","","Olea europaea L."', '"","","Olea europaea L."'),
        encoding="utf-8",
    )
    base = ["--plants-csv", str(bad), "--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, flag]) == 2
        assert species.read_bytes() == before
    with pytest.raises(ValueError, match="Symbol"):
        imp.parse_plants(bad.read_text(encoding="utf-8"))


CROCUS_ROWS = (
    '"CRVE4","","Crocus vernus (L.) Hill","dutch crocus","Iridaceae"\n'
    '"CRAN5","CRVE9","Crocus vernus Mill.","",""\n'
)


@pytest.mark.guard
def test_an_accepted_name_that_is_also_a_synonym_of_another_taxon_is_ambiguous(
    imp: ModuleType,
) -> None:
    """Two taxa share the unqualified binomial ``Crocus vernus``: no symbol is chosen.

    USDA has an accepted ``Crocus vernus`` (CRVE4) and a synonym ``Crocus vernus`` Mill.
    pointing at another accepted symbol (CRAN5). Without an authority, the name is
    ambiguous, so the bundled record stays unmatched in either row order.
    """
    header = EXTRACT.read_text(encoding="utf-8").split("\n", 1)[0] + "\n"
    for rows in (CROCUS_ROWS, "".join(reversed(CROCUS_ROWS.splitlines(keepends=True)))):
        assert "crocus vernus" not in imp.parse_plants(header + rows)
    assert "crocus vernus" not in imp.parse_plants(EXTRACT.read_text(encoding="utf-8"))


@pytest.mark.guard
def test_the_ambiguous_crocus_ships_without_a_symbol(imp: ModuleType) -> None:
    assert "usda_symbol" not in _shipped(imp)["Crocus vernus"]


def test_blank_characteristics_clear_the_import_owned_keys_but_absent_columns_do_not(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A supplied column that is blank says "not recorded"; a missing column says nothing."""
    blank = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family",'
        '"Duration","Growth Habit","Native Status"\n'
        '"OLEU","","Olea europaea L.","olive","Oleaceae","","",""\n'
    )
    record = {"scientific_name": "Olea europaea", "usda_duration": "Stale",
              "usda_growth_habit": "Stale", "usda_native_status": "Stale"}
    imp.merge_record(record, imp.parse_plants(blank)["olea europaea"], None)
    assert "usda_duration" not in record
    assert "usda_growth_habit" not in record
    assert "usda_native_status" not in record

    minimal = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
        '"OLEU","","Olea europaea L.","olive","Oleaceae"\n'
    )
    kept = {"scientific_name": "Olea europaea", "usda_duration": "Kept"}
    imp.merge_record(kept, imp.parse_plants(minimal)["olea europaea"], None)
    assert kept["usda_duration"] == "Kept"

    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive",
         "usda_duration": "Stale", "usda_growth_habit": "Stale",
         "usda_native_status": "Stale"},
    ])
    csv_path = tmp_path / "blank.csv"
    csv_path.write_text(
        PLANTS_CSV.replace(
            '"OLEU","","Olea europaea L.","common olive","Oleaceae",'
            '"Perennial","Tree","L48 (I)"',
            '"OLEU","","Olea europaea L.","common olive","Oleaceae","","",""',
        ),
        encoding="utf-8",
    )
    base = ["--plants-csv", str(csv_path), "--species-json", str(species)]
    assert imp.main([*base, "--check"]) == 1
    assert imp.main([*base, "--write"]) == 0
    cleared = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert "usda_duration" not in cleared
    assert "usda_growth_habit" not in cleared
    assert "usda_native_status" not in cleared
    assert imp.main([*base, "--check"]) == 0


def test_conflicting_duplicate_plants_rows_are_refused_in_any_order(imp: ModuleType) -> None:
    """Two rows for the same name and symbol may repeat; they may not disagree."""
    header = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
    )
    first = '"AAAA","","Aaa aaa L.","","FamOne"\n'
    second = '"AAAA","","Aaa aaa L.","","FamTwo"\n'
    for rows in (first + second, second + first):
        with pytest.raises(ValueError, match="conflict"):
            imp.parse_plants(header + rows)
    assert imp.parse_plants(header + first + first)["aaa aaa"]["family"] == "FamOne"


def test_conflicting_duplicate_grin_rows_are_refused_in_any_order(imp: ModuleType) -> None:
    header = "Name\tFamily\tGenus\n"
    first = "Tipuana tipu\tFabOne\tTipuana\n"
    second = "Tipuana tipu\tFabTwo\tTipuana\n"
    for rows in (first + second, second + first):
        with pytest.raises(ValueError, match="conflict"):
            imp.parse_grin(header + rows)
    assert imp.parse_grin(header + first + first)["tipuana tipu"]["family"] == "FabOne"


# --- review 2026-12 round 2: symbols before names, duplicates, truncation --------------


STATE_HOMONYM = (
    STATE_CSV.split("\n", 1)[0] + "\n"
    '"ZZAA","","Aaa homonym Scop.","","FamA"\n'
    '"ZZBB","","Aaa homonym L.","","FamB"\n'
)


def test_state_symbols_survive_a_homonymous_name(imp: ModuleType) -> None:
    """A state list names two accepted symbols under one unqualified binomial.

    The names are ambiguous and removed, but the symbols are still present; a national
    match resolved to ZZAA must count as present, and one resolved to CCCC must not.
    """
    state = imp.parse_state_checklist(STATE_HOMONYM)
    assert state.names == frozenset()
    assert {"ZZAA", "ZZBB"} <= state.symbols

    header = PLANTS_CSV.split("\n", 1)[0] + "\n"
    national = imp.parse_plants(
        header
        + '"ZZAA","","Other taxon","","","","",""\n'
        + '"ZZAA","SYN","Aaa homonym","","","","",""\n'
    )
    matched = national["aaa homonym"]
    assert matched["symbol"] == "ZZAA"
    record = {"scientific_name": "Aaa homonym", "usda_state_presence": ["AZ", "CA"]}
    imp.merge_record(record, matched, None, state, "AZ")
    assert record["usda_state_presence"] == ["AZ", "CA"]

    other = {"scientific_name": "Aaa homonym", "usda_state_presence": ["AZ", "CA"]}
    other_match = dict(matched, symbol="CCCC")
    imp.merge_record(other, other_match, None, state, "CA")
    assert other["usda_state_presence"] == ["AZ"]


def test_a_state_homonym_does_not_erase_confirmed_presence(
    imp: ModuleType, tmp_path: Path
) -> None:
    """The CLI keeps AZ when the state file carries ZZAA, even though its name is shared."""
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Aaa homonym", "usda_state_presence": ["AZ", "CA"]},
    ])
    national = tmp_path / "plants.csv"
    national.write_text(
        PLANTS_CSV
        + '"ZZAA","","Other taxon","","","","",""\n'
        + '"ZZAA","SYN","Aaa homonym","","","","",""\n',
        encoding="utf-8",
    )
    state = tmp_path / "state.csv"
    state.write_text(STATE_HOMONYM, encoding="utf-8")
    base = ["--plants-csv", str(national), "--state-csv", str(state),
            "--species-json", str(species)]
    assert imp.main([*base, "--state", "AZ", "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert record["usda_state_presence"] == ["AZ", "CA"]
    assert imp.main([*base, "--state", "AZ", "--check"]) == 0


def test_a_symbol_conflict_cannot_hide_behind_a_homonymous_name(imp: ModuleType) -> None:
    """Two accepted names sharing a symbol may not disagree, wherever they stand."""
    header = (
        '"Symbol","Synonym Symbol","Scientific Name with Author","Common Name","Family"\n'
    )
    first = '"AAAA","","Aaa one L.","","FamOne"\n'
    second = '"AAAA","","Aaa two L.","","FamTwo"\n'
    for rows in (first + second, second + first):
        with pytest.raises(ValueError, match="conflict"):
            imp.parse_plants(header + rows)
    homonym_then_duplicates = (
        '"BBBB","","Aaa one L.","","FamB"\n'
        '"AAAA","","Aaa one L.","","FamOne"\n'
        '"AAAA","","Aaa two L.","","FamTwo"\n'
    )
    with pytest.raises(ValueError, match="conflict"):
        imp.parse_plants(header + homonym_then_duplicates)


@pytest.mark.parametrize("extra", [
    '"MAD1","","Malus domestica Borkh.","","Rosaceae"\n',
    '"MAD1","","Malus domestica Borkh.","","Rosaceae"\n'
    '"MAD2","","Malus domestica L.","","Rosaceae"\n',
])
def test_the_apple_override_cannot_hide_a_contradictory_accepted_row(
    imp: ModuleType, extra: str
) -> None:
    with pytest.raises(imp.OverrideError, match="contradict"):
        imp.parse_plants(MALUS_CSV + extra, overrides=imp.OVERRIDES)


def test_a_truncated_row_is_refused_not_read_as_blank(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A row that stops before a declared column must not look like an explicit blank."""
    truncated = PLANTS_CSV.replace(
        '"OLEU","","Olea europaea L.","common olive","Oleaceae",'
        '"Perennial","Tree","L48 (I)"',
        '"OLEU","","Olea europaea L.","common olive","Oleaceae"',
    )
    with pytest.raises(ValueError, match="truncated"):
        imp.parse_plants(truncated)

    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive",
         "usda_duration": "Stale"},
    ])
    bad = tmp_path / "truncated.csv"
    bad.write_text(truncated, encoding="utf-8")
    base = ["--plants-csv", str(bad), "--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, flag]) == 2
        assert species.read_bytes() == before


def test_conflicting_grin_accepted_names_are_refused(imp: ModuleType) -> None:
    header = "Name\tFamily\tGenus\tAccepted Name\n"
    first = "Tipuana tipu\tFabaceae\tTipuana\tTipuana tipu (Benth.) Kuntze\n"
    second = "Tipuana tipu\tFabaceae\tTipuana\tTipuana tipu\n"
    for rows in (first + second, second + first):
        with pytest.raises(ValueError, match="conflict"):
            imp.parse_grin(header + rows)
    assert imp.parse_grin(header + first + first)["tipuana tipu"]["family"] == "Fabaceae"


def test_the_apple_override_refuses_a_competing_valid_synonym(imp: ModuleType) -> None:
    """A valid synonym of another accepted taxon is a contradiction, not a gap."""
    competing = MALUS_CSV + (
        '"MATO","","Malus tomata L.","","Rosaceae"\n'
        '"MATO","MADOM","Malus domestica Borkh.","",""\n'
    )
    with pytest.raises(imp.OverrideError, match="contradict"):
        imp.parse_plants(competing, overrides=imp.OVERRIDES)


def test_a_row_cut_before_the_name_is_refused(imp: ModuleType, tmp_path: Path) -> None:
    """A one-cell row must not be skipped as nameless and then clear the catalog."""
    truncated = PLANTS_CSV.replace(
        '"OLEU","","Olea europaea L.","common olive","Oleaceae",'
        '"Perennial","Tree","L48 (I)"\n',
        '"OLEU",\n',
    )
    with pytest.raises(ValueError, match="truncated"):
        imp.parse_plants(truncated)

    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive",
         "usda_symbol": "OLEU", "usda_duration": "Perennial"},
    ])
    bad = tmp_path / "cut-before-name.csv"
    bad.write_text(truncated, encoding="utf-8")
    base = ["--plants-csv", str(bad), "--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, flag]) == 2
        assert species.read_bytes() == before


def test_unclosed_csv_quoting_is_refused(imp: ModuleType, tmp_path: Path) -> None:
    malformed = PLANTS_CSV + '"BROKEN","","Unclosed quote\n'
    with pytest.raises(ValueError, match="malformed CSV"):
        imp.parse_plants(malformed)

    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive", "usda_symbol": "OLEU"},
    ])
    bad = tmp_path / "malformed.csv"
    bad.write_text(malformed, encoding="utf-8")
    base = ["--plants-csv", str(bad), "--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, flag]) == 2
        assert species.read_bytes() == before


def test_a_nationally_ambiguous_name_is_not_matched_by_state_name(
    imp: ModuleType, tmp_path: Path
) -> None:
    """The national checklist's Crocus collision must not be disambiguated by a state name."""
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Crocus vernus", "common_name": "Crocus"},
    ])
    national = tmp_path / "plants.csv"
    national.write_text(
        PLANTS_CSV
        + '"CRVE4","","Crocus vernus (L.) Hill","dutch crocus","Iridaceae","","",""\n'
        + '"CRAN5","CRVE9","Crocus vernus Mill.","","","","",""\n',
        encoding="utf-8",
    )
    state = tmp_path / "state.csv"
    state.write_text(
        STATE_CSV.split("\n", 1)[0]
        + '\n"CRVE4","","Crocus vernus (L.) Hill","dutch crocus","Iridaceae"\n',
        encoding="utf-8",
    )
    base = ["--plants-csv", str(national), "--state-csv", str(state),
            "--species-json", str(species)]
    assert imp.main([*base, "--state", "AZ", "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert "usda_state_presence" not in record
    assert "usda_symbol" not in record
    assert imp.main([*base, "--state", "AZ", "--check"]) == 0


def test_state_name_fallback_skips_a_national_synonym_collision(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A name two national synonyms share is ambiguous even without an accepted collision."""
    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Shared name", "common_name": "X"},
    ])
    national = tmp_path / "plants.csv"
    national.write_text(
        PLANTS_CSV
        + '"AAAA","SYN1","Shared name","","","","",""\n'
        + '"BBBB","SYN2","Shared name","","","","",""\n',
        encoding="utf-8",
    )
    state = tmp_path / "state.csv"
    state.write_text(
        STATE_CSV.split("\n", 1)[0]
        + '\n"AAAA","","Aaa aaa L.","","FamA"\n'
        + '"AAAA","SYN1","Shared name","",""\n',
        encoding="utf-8",
    )
    base = ["--plants-csv", str(national), "--state-csv", str(state),
            "--species-json", str(species)]
    assert imp.main([*base, "--state", "AZ", "--write"]) == 0
    record = json.loads(species.read_text(encoding="utf-8"))["plants"][0]
    assert "usda_state_presence" not in record
    assert imp.main([*base, "--state", "AZ", "--check"]) == 0


def test_a_populated_row_without_a_scientific_name_is_refused(
    imp: ModuleType, tmp_path: Path
) -> None:
    """A row with data but no name must not be skipped and then clear the catalog."""
    header = '"Symbol","Synonym Symbol","Scientific Name","Family"\n'
    row = '"OLEU","","","Oleaceae"\n'
    with pytest.raises(ValueError, match="Scientific Name"):
        imp.parse_plants(header + row)

    species = _species_file(imp, tmp_path, [
        {"scientific_name": "Olea europaea", "common_name": "Olive",
         "usda_symbol": "OLEU", "usda_duration": "Perennial"},
    ])
    bad = tmp_path / "no-name.csv"
    bad.write_text(header + row, encoding="utf-8")
    base = ["--plants-csv", str(bad), "--species-json", str(species)]
    before = species.read_bytes()
    for flag in ("--check", "--write"):
        assert imp.main([*base, flag]) == 2
        assert species.read_bytes() == before
