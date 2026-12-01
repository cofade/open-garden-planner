"""Merge USDA taxonomy, duration, growth habit and native status into the species DB.

Build-time tool only. The app never calls USDA at runtime, so PRIVACY.md and the
dependency set are unchanged. Provenance and terms: resources/data/PROVENANCE.md
("USDA sources"); how-to: docs/08-crosscutting-concepts/ section 8.39.

What the sources give (and do not):
  * USDA PLANTS (plants.usda.gov, NRCS): accepted name, synonyms, family, duration,
    growth habit, native status per jurisdiction (L48/AK/HI/PR/VI/CAN/...). Native
    status is NOT per US state; state presence comes from the state checklist.
    No edibility, water, sun, pH, height or hardiness data.
  * ARS GRIN taxonomy (ars-grin.gov): accepted name, family, genus, synonyms. No
    hardiness or bundled-ready edibility fields.

Inputs are LOCAL files you downloaded from the official download pages, or files
fetched with --plants-url (https only, allow-listed hosts, rate limited, cached outside
the repo). Raw responses are never committed.

Merge rule: a hand-curated key is never overwritten. Only absent ``family``/``genus``/
``cycle`` are filled, and the import-owned ``usda_*`` keys are (re)written; a record that
matches nothing loses them, so a symbol the checklist cannot back never stays. The one
hand-set symbol is the named ``OVERRIDES`` table, verified against the checklist read.

    python scripts/import_usda_species.py --plants-csv plants.csv [--state-csv az.csv]
        [--grin-tsv taxonomy.tsv] [--write | --check]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SPECIES_JSON = (
    Path(__file__).resolve().parents[1]
    / "src/open_garden_planner/resources/data/plant_species.json"
)
ALLOWED_HOSTS = frozenset({
    "plants.usda.gov",
    "plants.sc.egov.usda.gov",
    "npgsweb.ars-grin.gov",
    "www.ars-grin.gov",
})
USER_AGENT = "open-garden-planner-data-import"
DEFAULT_DELAY_S = 2.0
IMPORT_OWNED = ("usda_symbol", "usda_duration", "usda_growth_habit",
                "usda_native_status", "usda_state_presence")

# Header spellings seen in the PLANTS and GRIN downloads (case-insensitive).
_PLANTS_HEADERS = {
    "symbol": ("symbol", "accepted symbol"),
    "synonym_symbol": ("synonym symbol",),
    "name": ("scientific name with author", "scientific name"),
    "common": ("common name", "national common name"),
    "family": ("family",),
    "duration": ("duration",),
    "habit": ("growth habit",),
    "native": ("native status",),
}
_GRIN_HEADERS = {
    "name": ("name", "taxon", "species name", "taxonomy_species name"),
    "family": ("family", "family name"),
    "genus": ("genus", "genus name"),
    "accepted": ("accepted name", "accepted_name"),
}
_DURATION_TO_CYCLE = {"annual": "annual", "biennial": "biennial", "perennial": "perennial"}


# The one hand-set symbol. Maps a record's normalised name to (symbol, reason). USDA files
# the cultivated apple under Malus pumila; "Malus domestica" is only a misapplied
# ("auct. non") synonym row, which the general rule skips because such rows can point at a
# different plant (Ziziphus jujuba). No other hand-set symbol is allowed.
OVERRIDES: dict[str, tuple[str, str]] = {
    "malus domestica": (
        "MAPU",
        "USDA files the cultivated apple under Malus pumila; "
        "MADO4 'Malus domestica auct. non Borkh.' is its synonym row",
    ),
}
# What the checklist must contain for an override to stand:
# (accepted symbol, synonym symbol, synonym name as written).
OVERRIDE_EVIDENCE: dict[str, tuple[str, str, str]] = {
    "malus domestica": ("MAPU", "MADO4", "Malus domestica auct. non Borkh."),
}


class OverrideError(ValueError):
    """An override names a row the checklist being read does not carry."""


_RANKS = frozenset({"var.", "subsp.", "ssp.", "f.", "fo.", "x"})
_RANK_CANON = {"ssp.": "subsp.", "fo.": "f."}
_NON_HOMONYM = re.compile(r"\b(?:non|auct\.?|sensu)\b", re.IGNORECASE)


def _is_epithet(word: str) -> bool:
    """A lower-case alphabetic word: an epithet, never an author (authors are capitalised)."""
    return bool(word) and word[0].isalpha() and word[0].islower() and word.replace("-", "").isalpha()


def normalize_name(name: str) -> str:
    """Lower-case name without authors or the hybrid sign, keeping rank and epithet.

    The hybrid sign (``×`` or a plain ``x``) before the epithet is dropped, so a record
    ``Fragaria ananassa`` matches the checklist's ``Fragaria ×ananassa ... (pro sp.)``.

    The binomial is always kept; every ``var.``/``subsp.``/``f.`` (or hybrid ``x``) that is
    followed by a lower-case epithet is kept with it, wherever it stands after the authors.
    ``Brassica oleracea L. var. capitata L.`` is the variety, never the bare species: the
    species and its varieties carry different USDA symbols. A rank word that is not followed
    by an epithet is an author abbreviation (``Hook. f.``) and is dropped with the authors.
    """
    text = name.replace("×", " x ").replace(" ", " ").strip().lower()
    words = text.split()
    for index in (0, 1):  # a hybrid sign before the genus or before the epithet
        if index < len(words) and words[index] == "x":
            del words[index]
    kept = words[:2]
    rest = words[2:]
    position = 0
    while position < len(rest):
        word = rest[position]
        following = rest[position + 1] if position + 1 < len(rest) else ""
        if word in _RANKS and _is_epithet(following):
            kept.extend((_RANK_CANON.get(word, word), following))
            position += 2
        else:
            position += 1
    return " ".join(kept)


def _columns(header: list[str], wanted: dict[str, tuple[str, ...]]) -> dict[str, int]:
    lowered = [h.strip().lower() for h in header]
    found: dict[str, int] = {}
    for key, spellings in wanted.items():
        for spelling in spellings:
            if spelling in lowered:
                found[key] = lowered.index(spelling)
                break
    return found


def _rows(text: str, delimiter: str | None) -> tuple[list[str], list[list[str]]]:
    text = text.lstrip("﻿")
    if delimiter is None:
        delimiter = "\t" if text.split("\n", 1)[0].count("\t") > text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise ValueError("empty input")
    return rows[0], rows[1:]


def parse_plants(
    text: str, overrides: dict[str, tuple[str, str]] | None = None,
) -> dict[str, dict[str, str]]:
    """Accepted-name records keyed by normalised name; synonyms resolve to them.

    A normalised name that two different accepted rows share is a homonym: it is left out
    (unmatched) rather than settled by row order. A synonym row marked ``non``/``auct.``/
    ``sensu`` is a misapplied name and is skipped; a synonym that still points at two
    different accepted symbols is ambiguous and also left out. A row marked ``[excluded]``
    is accepted: USDA marks a taxon outside the database's geographic scope with it.

    ``overrides`` (the named ``OVERRIDES`` table) are applied last; each is verified
    against the rows of this file and raises ``OverrideError`` when they are not there.
    """
    header, rows = _rows(text, None)
    cols = _columns(header, _PLANTS_HEADERS)
    if "symbol" not in cols or "name" not in cols:
        raise ValueError(f"PLANTS file lacks Symbol/Scientific Name columns: {header}")

    def cell(row: list[str], key: str) -> str:
        i = cols.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    accepted: dict[str, dict[str, str]] = {}
    homonyms: set[str] = set()
    by_symbol: dict[str, dict[str, str]] = {}
    synonyms: dict[str, set[str]] = {}
    synonym_rows: set[tuple[str, str, str]] = set()
    for row in rows:
        if not row:
            continue
        symbol, synonym_symbol = cell(row, "symbol"), cell(row, "synonym_symbol")
        raw = cell(row, "name")
        name = normalize_name(raw)
        if not name:
            continue
        if synonym_symbol:
            synonym_rows.add((symbol, synonym_symbol, raw))
            if not _NON_HOMONYM.search(raw):
                synonyms.setdefault(name, set()).add(symbol)
            continue
        record = {"symbol": symbol, "name": name, "common": cell(row, "common"),
                  "family": cell(row, "family"), "duration": cell(row, "duration"),
                  "habit": cell(row, "habit"), "native": cell(row, "native")}
        if name in accepted and accepted[name]["symbol"] != symbol:
            homonyms.add(name)
        accepted.setdefault(name, record)
        by_symbol[symbol] = record
    for name in homonyms:
        del accepted[name]
    for name, symbols in synonyms.items():
        if name in accepted or name in homonyms or len(symbols) != 1:
            continue
        (symbol,) = symbols
        if symbol in by_symbol:
            accepted[name] = by_symbol[symbol]
    for name, (symbol, _reason) in (overrides or {}).items():
        accepted[name] = _verified_override(name, symbol, by_symbol, synonym_rows, accepted)
    return accepted


def _verified_override(
    name: str, symbol: str, by_symbol: dict[str, dict[str, str]],
    synonym_rows: set[tuple[str, str, str]], accepted: dict[str, dict[str, str]],
) -> dict[str, str]:
    evidence = OVERRIDE_EVIDENCE.get(name)
    if evidence is None or evidence[0] != symbol:
        raise OverrideError(f"override {name!r} -> {symbol} has no evidence entry")
    if symbol not in by_symbol:
        raise OverrideError(f"override {name!r}: accepted symbol {symbol} is not in the checklist")
    if evidence not in synonym_rows:
        raise OverrideError(
            f"override {name!r}: synonym row {evidence[0]}/{evidence[1]} "
            f"{evidence[2]!r} is not in the checklist")
    if name in accepted and accepted[name]["symbol"] != symbol:
        raise OverrideError(
            f"override {name!r} -> {symbol} contradicts the checklist's own "
            f"{accepted[name]['symbol']}; remove the override")
    return by_symbol[symbol]


def parse_state_checklist(text: str) -> set[str]:
    """Normalised names present in a state checklist (state *presence* only)."""
    return set(parse_plants(text))


def parse_grin(text: str) -> dict[str, dict[str, str]]:
    header, rows = _rows(text, None)
    cols = _columns(header, _GRIN_HEADERS)
    if "name" not in cols:
        raise ValueError(f"GRIN file lacks a name column: {header}")
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        values = {key: (row[i].strip() if i < len(row) else "") for key, i in cols.items()}
        name = normalize_name(values["name"])
        if name:
            out[name] = {"family": values.get("family", ""), "genus": values.get("genus", "")}
    return out


def _first_duration(duration: str) -> str | None:
    for part in re.split(r"[,;]", duration):
        cycle = _DURATION_TO_CYCLE.get(part.strip().lower())
        if cycle:
            return cycle
    return None


def merge_record(
    record: dict[str, Any],
    plants: dict[str, Any] | None,
    grin: dict[str, Any] | None,
    state_names: set[str] | None = None,
    state: str = "AZ",
) -> list[str]:
    """Merge into ``record`` in place; return the keys that changed."""
    changed: list[str] = []

    def put(key: str, value: Any, *, owned: bool = False) -> None:
        if value in (None, "", []):
            return
        if (owned or key not in record) and record.get(key) != value:
            record[key] = value
            changed.append(key)

    if plants:
        put("family", plants["family"])
        cycle = _first_duration(plants["duration"])
        if cycle:
            put("cycle", cycle)
        put("usda_symbol", plants["symbol"], owned=True)
        put("usda_duration", plants["duration"], owned=True)
        put("usda_growth_habit", plants["habit"], owned=True)
        put("usda_native_status", plants["native"], owned=True)
    if grin:
        put("family", grin["family"])
        put("genus", grin["genus"])
    if state_names is not None and normalize_name(record["scientific_name"]) in state_names:
        put("usda_state_presence", [state], owned=True)
    return changed


def merge_all(
    data: dict[str, Any],
    plants: dict[str, Any],
    grin: dict[str, Any],
    state_names: set[str] | None,
) -> tuple[dict[str, list[str]], list[str]]:
    changes: dict[str, list[str]] = {}
    unmatched: list[str] = []
    for record in data["plants"]:
        key = normalize_name(record["scientific_name"])
        p, g = plants.get(key), grin.get(key)
        if not p and not g:
            unmatched.append(record["scientific_name"])
            # A symbol the import cannot verify must not stay: drop every import-owned key
            # (only when a checklist was read; a GRIN-only run says nothing about PLANTS).
            stale = [k for k in IMPORT_OWNED if plants and k in record]
            for k in stale:
                del record[k]
            if stale:
                changes[record["scientific_name"]] = stale
            continue
        changed = merge_record(record, p, g, state_names)
        if changed:
            changes[record["scientific_name"]] = changed
    return changes, unmatched


def dumps(data: dict[str, Any]) -> str:
    """The file's own formatting: 2-space indent, LF, trailing newline."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def fetch_cached(url: str, cache_dir: Path, delay_s: float = DEFAULT_DELAY_S,
                 *, opener: Any = None, sleep: Any = time.sleep) -> str:
    """GET ``url`` once; later runs read the cache. Rate limited, https, allow-listed."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"refusing to fetch {url}: https and an allow-listed USDA host only")
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")
    if target.exists():
        return target.read_text(encoding="utf-8")
    sleep(delay_s)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with (opener or urllib.request.urlopen)(request, timeout=60) as response:
        body = response.read().decode("utf-8", errors="replace")
    target.write_text(body, encoding="utf-8")
    return body


def _load(arg: str | None, url: str | None, cache_dir: Path, delay: float) -> str | None:
    if arg:
        return Path(arg).read_text(encoding="utf-8-sig")
    if url:
        return fetch_cached(url, cache_dir, delay)
    return None


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--plants-csv", help="USDA PLANTS checklist/characteristics CSV (local file)")
    ap.add_argument("--plants-url", help="https URL of that file (cached, rate limited)")
    ap.add_argument("--state-csv", help="PLANTS state checklist CSV for presence in --state")
    ap.add_argument("--state", default="AZ")
    ap.add_argument("--grin-tsv", help="GRIN taxonomy export (local file)")
    ap.add_argument("--cache-dir", default=str(Path.home() / ".cache" / "ogp-usda-import"),
                    help="raw-response cache; keep it outside the repo")
    ap.add_argument("--delay", type=float, default=DEFAULT_DELAY_S)
    ap.add_argument("--species-json", default=str(SPECIES_JSON))
    ap.add_argument("--write", action="store_true", help="write the file (default: dry run)")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 when the species file differs from what this import would "
                         "produce (a dry run that fails on drift; never writes)")
    args = ap.parse_args(list(argv) if argv is not None else None)

    cache = Path(args.cache_dir)
    plants_text = _load(args.plants_csv, args.plants_url, cache, args.delay)
    grin_text = _load(args.grin_tsv, None, cache, args.delay)
    state_text = _load(args.state_csv, None, cache, args.delay)
    if plants_text is None and grin_text is None:
        ap.error("give --plants-csv/--plants-url and/or --grin-tsv")
    path = Path(args.species_json)
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        plants = parse_plants(plants_text, OVERRIDES) if plants_text else {}
    except OverrideError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    grin = parse_grin(grin_text) if grin_text else {}
    state_names = parse_state_checklist(state_text) if state_text else None
    changes, unmatched = merge_all(data, plants, grin, state_names)
    print(f"matched {len(data['plants']) - len(unmatched)}/{len(data['plants'])}; "
          f"{len(changes)} records changed; {len(unmatched)} unmatched")
    for name, keys in changes.items():
        print(f"  {name}: {', '.join(keys)}")
    if args.write and not args.check:
        path.write_bytes(dumps(data).encode("utf-8"))
        print(f"wrote {path}")
    if args.check and changes:
        print(f"DRIFT: {path} is not what this import produces; re-run with --write")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
