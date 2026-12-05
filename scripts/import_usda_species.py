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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# A source checkout's ``scripts/import_usda_species.py`` must run under the bare dev
# interpreter as well as under an installed package: the atomic writer lives in ``src``.
_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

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
# Keys owned by the PLANTS checklist, and the one owned by the state checklist.
PLANTS_OWNED = ("usda_symbol", "usda_duration", "usda_growth_habit", "usda_native_status")
STATE_OWNED = "usda_state_presence"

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
# Lower-case words that continue an author string (``Hook. f. ex Hemsl.``), never an epithet.
_AUTHOR_WORDS = frozenset({
    "ex", "et", "in", "non", "sensu", "auct", "pro", "de", "del", "den", "der", "van", "von",
    "ter", "du", "da", "di", "la", "le", "y", "e",
})
_NON_HOMONYM = re.compile(r"\b(?:non|auct\.?|sensu)\b", re.IGNORECASE)


def _is_epithet(word: str) -> bool:
    """A lower-case alphabetic word: an epithet, never an author (authors are capitalised)."""
    return word not in _AUTHOR_WORDS and bool(word) and word[0].isalpha() and word[0].islower() and word.replace("-", "").isalpha()


def normalize_name(name: str) -> str:
    """Lower-case name without authors or the hybrid sign, keeping rank and epithet.

    The hybrid sign (``×`` or a plain ``x``) before the epithet is dropped, so a record
    ``Fragaria ananassa`` matches the checklist's ``Fragaria ×ananassa ... (pro sp.)``.

    The binomial is always kept; every ``var.``/``subsp.``/``f.`` (or hybrid ``x``) that is
    followed by a lower-case epithet is kept with it, wherever it stands after the authors.
    ``Brassica oleracea L. var. capitata L.`` is the variety, never the bare species: the
    species and its varieties carry different USDA symbols. A rank word that is not followed
    by an epithet is an author abbreviation (``Hook. f.``) and is dropped with the authors,
    and so is one followed by an author word: ``Benth. & Hook. f. ex Hemsl.`` is the species
    (``f.`` is filius, "son of"), not a forma.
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
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
    except csv.Error as error:
        raise ValueError(f"malformed CSV: {error}") from error
    if not rows:
        raise ValueError("empty input")
    return rows[0], rows[1:]


class PlantsCatalog(dict[str, dict[str, Any]]):
    """The accepted-name records plus every accepted symbol the file carried.

    ``symbols`` is collected before ambiguous names are removed, so a state checklist can
    still match a taxon by its accepted symbol when its unqualified name is a homonym.
    ``ambiguous`` names the normalised names the parser removed because two taxa shared
    them; a state list must not disambiguate one of those by name.
    """

    symbols: frozenset[str] = frozenset()
    ambiguous: frozenset[str] = frozenset()


def parse_plants(
    text: str, overrides: dict[str, tuple[str, str]] | None = None,
) -> PlantsCatalog:
    """Accepted-name records keyed by normalised name; synonyms resolve to them.

    A normalised name that two different accepted rows share is a homonym: it is left out
    (unmatched) rather than settled by row order. A synonym row marked ``non``/``auct.``/
    ``sensu`` is a misapplied name and is skipped; a synonym that still points at two
    different accepted symbols is ambiguous and also left out, and so is a name that is
    both an accepted row and a synonym of a *different* accepted symbol (the unqualified
    binomial names two taxa). A row marked ``[excluded]`` is accepted: USDA marks a taxon
    outside the database's geographic scope with it.

    A row that names a taxon must carry an accepted ``Symbol``; a blank required symbol is
    refused instead of leaving a stale value in the catalog. A row that stops before a
    declared column is truncated and refused rather than read as "not recorded". Two rows
    for the same name and symbol may repeat; a disagreement in any other field, or two
    different names sharing a symbol, is refused. The record carries the set of columns the
    file supplied in ``_columns``: a blank supplied characteristic says "not recorded",
    while an absent column says nothing.

    ``overrides`` (the named ``OVERRIDES`` table) are applied last; each is verified
    against the rows of this file and raises ``OverrideError`` when they are not there.
    """
    header, rows = _rows(text, None)
    cols = _columns(header, _PLANTS_HEADERS)
    if "symbol" not in cols or "name" not in cols:
        raise ValueError(f"PLANTS file lacks Symbol/Scientific Name columns: {header}")
    present = frozenset(cols)

    def cell(row: list[str], key: str) -> str:
        i = cols.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    accepted: dict[str, dict[str, Any]] = {}
    homonyms: set[str] = set()
    by_symbol: dict[str, dict[str, Any]] = {}
    accepted_symbols: dict[str, set[str]] = {}
    all_symbols: set[str] = set()
    synonyms: dict[str, set[str]] = {}
    synonym_rows: set[tuple[str, str, str]] = set()
    for row in rows:
        if not row or not any(cell.strip() for cell in row):
            continue
        missing = sorted(key for key, index in cols.items() if index >= len(row))
        if missing:
            raise ValueError(
                f"PLANTS row {row!r} is truncated; missing column(s): {', '.join(missing)}"
            )
        symbol, synonym_symbol = cell(row, "symbol"), cell(row, "synonym_symbol")
        raw = cell(row, "name")
        name = normalize_name(raw)
        if not name:
            raise ValueError(
                f"PLANTS row {row!r} has no Scientific Name; a populated row must name a taxon"
            )
        if not symbol:
            raise ValueError(f"PLANTS row {raw!r} has a name but no accepted Symbol")
        all_symbols.add(symbol)
        if synonym_symbol:
            synonym_rows.add((symbol, synonym_symbol, raw))
            if not _NON_HOMONYM.search(raw):
                synonyms.setdefault(name, set()).add(symbol)
            continue
        record: dict[str, Any] = {
            "symbol": symbol, "name": name, "common": cell(row, "common"),
            "family": cell(row, "family"), "duration": cell(row, "duration"),
            "habit": cell(row, "habit"), "native": cell(row, "native"),
            "_columns": present,
        }
        accepted_symbols.setdefault(name, set()).add(symbol)
        if symbol in by_symbol and by_symbol[symbol] != record:
            raise ValueError(
                f"conflicting duplicate PLANTS rows for {raw!r}: symbol {symbol} is "
                f"already used by {by_symbol[symbol]['name']!r} with different values"
            )
        by_symbol.setdefault(symbol, record)
        if name in accepted:
            if accepted[name]["symbol"] != symbol:
                homonyms.add(name)
            elif accepted[name] != record:
                raise ValueError(
                    f"conflicting duplicate PLANTS rows for {raw!r}: same name and "
                    f"symbol {symbol}, different values"
                )
        accepted.setdefault(name, record)
    # A name that is both accepted and a synonym of another accepted symbol names two
    # taxa: without an authority it is ambiguous (Crocus vernus Mill. is CRAN5, while
    # Crocus vernus (L.) Hill is CRVE4).
    for name, symbols in synonyms.items():
        if name in accepted and any(
            symbol != accepted[name]["symbol"] for symbol in symbols
        ):
            homonyms.add(name)
    for name in homonyms:
        del accepted[name]
    for name, symbols in synonyms.items():
        if name in accepted or name in homonyms or len(symbols) != 1:
            continue
        (symbol,) = symbols
        if symbol in by_symbol:
            accepted[name] = by_symbol[symbol]
    for name, (symbol, _reason) in (overrides or {}).items():
        accepted[name] = _verified_override(
            name, symbol, by_symbol, synonym_rows, accepted_symbols, synonyms
        )
    catalogue = PlantsCatalog(accepted)
    catalogue.symbols = frozenset(all_symbols)
    # A name no single taxon can claim is ambiguous: an accepted-name collision, or a
    # synonym name that resolved to more than one accepted symbol. The latter never entered
    # ``homonyms`` because it was not an accepted row.
    catalogue.ambiguous = frozenset(
        homonyms | {name for name, symbols in synonyms.items() if len(symbols) > 1}
    )
    return catalogue


def _verified_override(
    name: str, symbol: str, by_symbol: dict[str, dict[str, Any]],
    synonym_rows: set[tuple[str, str, str]],
    accepted_symbols: dict[str, set[str]],
    synonyms: dict[str, set[str]],
) -> dict[str, Any]:
    evidence = OVERRIDE_EVIDENCE.get(name)
    if evidence is None or evidence[0] != symbol:
        raise OverrideError(f"override {name!r} -> {symbol} has no evidence entry")
    if symbol not in by_symbol:
        raise OverrideError(f"override {name!r}: accepted symbol {symbol} is not in the checklist")
    if evidence not in synonym_rows:
        raise OverrideError(
            f"override {name!r}: synonym row {evidence[0]}/{evidence[1]} "
            f"{evidence[2]!r} is not in the checklist")
    competing = sorted(
        (accepted_symbols.get(name, set()) | synonyms.get(name, set())) - {symbol}
    )
    if competing:
        raise OverrideError(
            f"override {name!r} -> {symbol} contradicts the checklist's own accepted or "
            f"valid-synonym symbol(s) {', '.join(competing)}; remove the override")
    return by_symbol[symbol]


@dataclass(frozen=True)
class StateChecklist:
    """The taxa a state checklist carries: by normalised name and by accepted symbol.

    A state list may name the accepted taxon (`Malus pumila`) while the bundled record
    keeps the synonym name (`Malus domestica`); the symbol lets the two meet. The symbols
    are collected before ambiguous names are removed, so a homonymous name still answers
    for the accepted symbol it carries.
    """

    names: frozenset[str]
    symbols: frozenset[str]

    def __bool__(self) -> bool:
        return bool(self.names or self.symbols)


def parse_state_checklist(text: str) -> StateChecklist:
    """Normalised names and accepted symbols present in a state checklist (presence only)."""
    plants = parse_plants(text)
    return StateChecklist(frozenset(plants), plants.symbols)


def parse_grin(text: str) -> dict[str, dict[str, str]]:
    header, rows = _rows(text, None)
    cols = _columns(header, _GRIN_HEADERS)
    if "name" not in cols:
        raise ValueError(f"GRIN file lacks a name column: {header}")
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        values = {key: (row[i].strip() if i < len(row) else "") for key, i in cols.items()}
        name = normalize_name(values["name"])
        if not name:
            continue
        record = {
            "family": values.get("family", ""),
            "genus": values.get("genus", ""),
            "accepted": values.get("accepted", ""),
        }
        if name in out and out[name] != record:
            raise ValueError(
                f"conflicting duplicate GRIN rows for {values['name']!r}: "
                "same name, different values"
            )
        out[name] = record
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
    state_names: StateChecklist | None = None,
    state: str = "AZ",
) -> list[str]:
    """Merge into ``record`` in place; return the keys that changed.

    Each supplied source answers only for its own columns. A PLANTS-owned key is cleared
    when the supplied file has that column but the row leaves it blank (the checklist says
    "not recorded"); a column absent from the file leaves the value alone. ``family`` and
    ``cycle`` are hand-curated: they are only filled when absent, never overwritten.

    ``usda_state_presence`` lists the states whose checklist carries the record; a run adds
    (or, when the record is absent from that state's checklist, removes) only ``state``, so
    other states already listed stay and a repeated run changes nothing. A state list that
    carries the accepted symbol counts as carrying the record too.
    """
    changed: list[str] = []

    def put(key: str, value: Any, *, owned: bool = False) -> None:
        if value in (None, "", []):
            return
        if (owned or key not in record) and record.get(key) != value:
            record[key] = value
            changed.append(key)

    present = plants.get("_columns", frozenset()) if plants else frozenset()

    def put_owned(key: str, column: str, value: str) -> None:
        if column not in present:
            return  # the supplied file has no such column: it says nothing
        if not value:
            if key in record:
                del record[key]
                changed.append(key)
        elif record.get(key) != value:
            record[key] = value
            changed.append(key)

    if plants:
        put("family", plants["family"])
        cycle = _first_duration(plants["duration"])
        if cycle:
            put("cycle", cycle)
        put_owned("usda_symbol", "symbol", plants["symbol"])
        put_owned("usda_duration", "duration", plants["duration"])
        put_owned("usda_growth_habit", "habit", plants["habit"])
        put_owned("usda_native_status", "native", plants["native"])
    if grin:
        put("family", grin["family"])
        put("genus", grin["genus"])
    if state_names is not None:
        listed = {s for s in record.get(STATE_OWNED, []) if s != state}
        symbol = plants.get("symbol", "") if plants else ""
        if symbol and state_names.symbols:
            # A symbol is the identity; a shared unqualified name must not mark another
            # taxon present (or absent).
            carried = symbol in state_names.symbols
        else:
            carried = normalize_name(record["scientific_name"]) in state_names.names
        if carried:
            listed.add(state)
        if listed:
            put(STATE_OWNED, sorted(listed), owned=True)
        elif STATE_OWNED in record:
            del record[STATE_OWNED]
            changed.append(STATE_OWNED)
    return changed


def merge_all(
    data: dict[str, Any],
    plants: dict[str, Any] | None,
    grin: dict[str, Any] | None,
    state_names: StateChecklist | None,
    state: str = "AZ",
) -> tuple[dict[str, list[str]], list[str]]:
    """Merge every record; ``None`` means that source was not supplied.

    Each supplied source answers only for the keys it owns: a record the PLANTS checklist
    does not carry loses its PLANTS-owned keys even when GRIN knows it, so a symbol the
    checklist cannot back never stays. It keeps ``usda_state_presence``: only a supplied
    state checklist may add or remove a state code. A record no supplied source knows is
    unmatched.
    """
    changes: dict[str, list[str]] = {}
    unmatched: list[str] = []
    ambiguous = getattr(plants, "ambiguous", frozenset()) if plants is not None else frozenset()
    for record in data["plants"]:
        key = normalize_name(record["scientific_name"])
        p = plants.get(key) if plants is not None else None
        g = grin.get(key) if grin is not None else None
        stale: list[str] = []
        if plants is not None and not p:
            stale = [k for k in PLANTS_OWNED if k in record]
        if not p and not g:
            unmatched.append(record["scientific_name"])
        for k in stale:
            del record[k]
        changed = list(stale)
        # A name the national parser found ambiguous must not be resolved by a state list's
        # name; the state may still match a taxon absent from the national input.
        state_for_record = None if key in ambiguous and plants is not None else state_names
        if p or g or state_for_record is not None:
            changed += merge_record(record, p, g, state_for_record, state)
        if changed:
            changes[record["scientific_name"]] = list(dict.fromkeys(changed))
    return changes, unmatched


def dumps(data: dict[str, Any]) -> str:
    """The file's own formatting: 2-space indent, LF, trailing newline."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def check_url(url: str) -> None:
    """Refuse anything but https on an allow-listed USDA host."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"refusing to fetch {url}: https and an allow-listed USDA host only")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Applies the https + host allow-list rule to every redirect hop, not just the first."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> Any:
        check_url(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def checked_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_CheckedRedirects)


def fetch_cached(url: str, cache_dir: Path, delay_s: float = DEFAULT_DELAY_S,
                 *, opener: Any = None, sleep: Any = time.sleep) -> str:
    """GET ``url`` once; later runs read the cache. Rate limited, https, allow-listed."""
    check_url(url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")
    if target.exists():
        return target.read_text(encoding="utf-8")
    sleep(delay_s)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with (opener or checked_opener().open)(request, timeout=60) as response:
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
    ap.add_argument("--state", default="AZ",
                    help="two-letter state the --state-csv checklist belongs to (default AZ); "
                         "recorded in usda_state_presence")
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

    state = args.state.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", state):
        ap.error(f"--state must be a two-letter state code, not {args.state!r}")
    cache = Path(args.cache_dir)
    plants_text = _load(args.plants_csv, args.plants_url, cache, args.delay)
    grin_text = _load(args.grin_tsv, None, cache, args.delay)
    state_text = _load(args.state_csv, None, cache, args.delay)
    if plants_text is None and grin_text is None:
        ap.error("give --plants-csv/--plants-url and/or --grin-tsv")
    if state_text is not None and plants_text is None:
        ap.error("--state-csv needs the PLANTS checklist (--plants-csv/--plants-url)")
    path = Path(args.species_json)
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        plants = parse_plants(plants_text, OVERRIDES) if plants_text is not None else None
        grin = parse_grin(grin_text) if grin_text is not None else None
        state_names = parse_state_checklist(state_text) if state_text is not None else None
    except ValueError as error:  # includes OverrideError and an unreadable/empty file
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    # An explicitly supplied checklist that holds no record would call every symbol stale.
    for label, supplied, parsed in (("PLANTS checklist", plants_text, plants),
                                    ("GRIN taxonomy", grin_text, grin),
                                    ("state checklist", state_text, state_names)):
        if supplied is not None and not parsed:
            print(f"ERROR: the supplied {label} has no records; refusing to continue",
                  file=sys.stderr)
            return 2
    changes, unmatched = merge_all(data, plants, grin, state_names, state)
    print(f"matched {len(data['plants']) - len(unmatched)}/{len(data['plants'])}; "
          f"{len(changes)} records changed; {len(unmatched)} unmatched")
    for name, keys in changes.items():
        print(f"  {name}: {', '.join(keys)}")
    if args.write and not args.check:
        from open_garden_planner.models.atomic_io import atomic_write_bytes

        atomic_write_bytes(path, dumps(data).encode("utf-8"), preserve_mode=True)
        print(f"wrote {path}")
    if args.check and changes:
        print(f"DRIFT: {path} is not what this import produces; re-run with --write")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
