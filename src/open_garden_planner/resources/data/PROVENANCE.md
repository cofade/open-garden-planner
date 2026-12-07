# Data Provenance & Licences

Every JSON data file in this directory MUST carry a `license` and
`attribution` object before it merges — same rule as the asset sets
(`ogp-asset-forge`: no provenance, no merge). A unit test
(`tests/unit/test_data_file_licenses.py`) enforces this gate.

## Licence

All bundled data files are licensed under **CC BY-SA 4.0** (Creative Commons
Attribution-ShareAlike 4.0 International), consistent with the upstream
Permapeople data (the primary online source) and the share-alike principle.

Each file carries:

```json
{
  "license": {
    "spdx": "CC-BY-SA-4.0",
    "name": "Creative Commons Attribution-ShareAlike 4.0 International",
    "url": "https://creativecommons.org/licenses/by-sa/4.0/"
  },
  "attribution": {
    "sources": ["..."],
    "note": "Curated from public horticultural references. Derived data, not verbatim copies."
  }
}
```

## Files

| file | sources |
| ---- | ------- |
| `plant_species.json` | RHS, Cornell, Kew, USDA/GRIN, UMN, OSU; the five #940 records (Japanese maple, bamboo, Miscanthus, windmill palm, grape vine) from general horticultural knowledge, curated in-repo, no text copied; the 41 Arizona lower-desert records (#1042) hand-compiled in-repo and **not verified against a cited reference** (see below), their nitrogen-fixer functions cited per species |
| `tests/data/usda_plantlst_extract.txt` | test fixture, not shipped: the header line and 172 rows of USDA NRCS's PLANTS Complete Checklist (`plantlst.txt`, the copy fetched on 2026-11-29): the rows whose names (accepted or synonym) match a record of `plant_species.json`, the accepted rows those point to, and the named resolution regression row `ACWR3` (the author-abbreviation case). US government data, public domain; cite USDA, NRCS. The PLANTS Database, https://plants.usda.gov |
| `companion_planting.json` | RHS, Riotte, Rodale |
| `seed_viability.json` | OSU, Johnny's Selected Seeds, Mother Earth News, RHS |
| `amendments.json` | Rodale, RHS, USDA Extension |

## Online data sources

When plant data is fetched at runtime from online APIs, the attribution is
shown in-app (Plant Details panel + About dialog):

| provider | licence | attribution required |
| -------- | ------- | -------------------- |
| Permapeople | CC BY-SA 4.0 | Yes — link-back to permapeople.org |
| Trefle | Per their API terms | Yes — attribution wording per Trefle docs |
| Perenual | Free personal/commercial | Link-back recommended |

## USDA sources (build-time import only)

`scripts/import_usda_species.py` can merge USDA taxonomy into `plant_species.json`
offline. The app never contacts USDA at run time, so `PRIVACY.md` and the dependency
set are unchanged. Raw downloads are cached outside the repository and never committed.
The script writes only the import-owned keys `usda_symbol`, `usda_duration`,
`usda_growth_habit`, `usda_native_status` and `usda_state_presence`, and fills an absent
`family`, `genus` or `cycle`. It never overwrites a hand-curated value. Each supplied source
is checked for the keys it owns: a record the PLANTS checklist lacks loses its `usda_*`
PLANTS keys even when GRIN knows it, and an empty supplied checklist is refused. A download
follows redirects only to https on the allow-listed hosts.

| source | provides | does NOT provide | terms (as established 2026-11-19) |
| ------ | -------- | ---------------- | --------------------------------- |
| USDA NRCS PLANTS (plants.usda.gov), official download lists | accepted name and synonyms, family, duration, growth habit, native status per jurisdiction (L48, AK, HI, PR, VI, CAN), presence in a state via a state checklist | edibility, water, sun, pH, size, hardiness, calendar; native status per US state (only presence per state) | data.gov lists the dataset as CC0; USDA's "Conditions of Image and Data Use" calls plant information uncopyrighted and asks for a citation (USDA, NRCS. The PLANTS Database, http://plants.usda.gov). **Images are separate and mostly need permission: none are used.** |
| ARS GRIN taxonomy (ars-grin.gov, GRIN-Global) | accepted name, synonyms, family, genus, common names, economic-plant flags | per-plant hardiness or edibility fields in the bulk taxonomy export | data.gov lists GRIN-Global as US government public domain; the ARS site carries no separate data-use text; the GBIF copy of GRIN Taxonomy cites Wiersema (2019) |
| `plantsservices.sc.egov.usda.gov` REST API | what the plants.usda.gov web app calls | n/a | undocumented, no published terms: **not used** |

Retrieved 2026-11-20 (polite single requests, 2 s apart, cached outside the repo, never
committed):

- **PLANTS Complete Checklist**: `https://plants.sc.egov.usda.gov/DocumentLibrary/Txt/plantlst.txt`
  (`plants.usda.gov/home/downloads` redirects there; the Downloads page links it as
  "Download the Complete PLANTS Checklist"). 7,038,655 bytes, `Last-Modified` 2025-05-29,
  columns Symbol, Synonym Symbol, Scientific Name with Authors, Common Name, Family. **It
  carries no duration, growth habit or native status**, so the import fills only
  `usda_symbol`. A record matches only the accepted name that is exactly its own: a variety
  or subspecies has its own symbol and never stands in for its species, and a synonym marked
  `non`/`auct.` or shared by two accepted rows is left unmatched. A name that is both an
  accepted row and a synonym of a *different* accepted symbol names two taxa without an
  authority and is left unmatched too (`Crocus vernus` Mill. points at `CRAN5`, while
  `Crocus vernus` (L.) Hill is the accepted `CRVE4`). A hybrid sign
  (`×` or a plain `x`) before the epithet is ignored on both sides, so `Fragaria ananassa`
  matches the checklist's `Fragaria ×ananassa ... (pro sp.)`. Names that match nothing
  (cultivar names) are counted by the importer's dry run; `--check` fails when the file is
  not what the import produces. A record that matches nothing carries no PLANTS-owned key:
  the importer removes them (it keeps `usda_state_presence` unless a supplied state
  checklist says otherwise) and `--check` reports it, so a symbol the checklist cannot back
  never stays. A row that names a taxon but has a blank required `Symbol` is refused (exit 2,
  nothing written); a row that stops before a declared column is refused as truncated, and
  conflicting duplicate rows are refused while identical repeats pass.
  **`[excluded]` rows are accepted.** USDA marks a taxon outside the database's geographic
  scope (not native or naturalized in the US) with `[excluded]`; it does not mean an invalid
  name. For `Capsicum chinense` (`CACH30`) and `Rubus fruticosus` (`RUFR80`) the `[excluded]`
  row is the only accepted row and the right symbol.
  **One hand-set symbol, by a named override** (`OVERRIDES` in the importer): `Malus
  domestica` takes `MAPU`. USDA files the cultivated apple under `Malus pumila` (`MAPU`);
  `Malus domestica` appears only as the synonym row `MAPU`/`MADO4` "Malus domestica auct.
  non Borkh.", which the general `non`/`auct.` rule skips because such rows can point at a
  different plant (`Ziziphus jujuba`). The importer applies the override only after it finds
  the symbol `MAPU` and that synonym row in the checklist it reads, and exits with an error
  otherwise (`--check` and `--write` alike). No other hand-set symbol is allowed.
  Observed on 2026-12-06 against master v1.51.0 (which has no `usda_symbol` at all):
  118 of the 123 records matched and 5 did not (`Brassica rapa subsp. pekinensis`,
  `Crocus vernus`, `Fargesia murielae`, `Magnolia x soulangeana`, `Rhododendron ponticum`),
  so the shipped file carries 118 symbols and no other value. `Crocus vernus` is ambiguous:
  the checklist has an accepted `Crocus vernus` (L.) Hill (`CRVE4`) and a synonym `Crocus
  vernus` Mill. of another accepted symbol (`CRAN5`), so the unqualified binomial names two
  taxa and gets no symbol. `Fragaria ananassa` takes `FRAN` (the checklist's `Fragaria
  ×ananassa ... (pro sp.)`), `Malus domestica` takes
  `MAPU` through the override above, and `Pastinaca sativa` takes `PASA2`, the species' own
  symbol; the checklist's `PASAS2` (a subspecies row marked `[excluded]`) is not used because
  the species row itself matches. `Brassica oleracea var. capitata` and `var. acephala` take
  `BROL`: the checklist lists them as the synonym rows `BROLC` and `BROLA` of `BROL`.
  Family, genus and cycle were already present, so nothing else changed.
  The suite runs `--check` on every test run against `tests/data/usda_plantlst_extract.txt`
  (see Files), so a symbol edited by hand in `plant_species.json` fails
  `tests/unit/test_import_usda_species.py`.
- **State checklist**: the Downloads page offers per-state lists only to "NRCS personnel and
  cooperators", and `DocumentLibrary/Txt/AZ_NRCS_csv.txt` is not served publicly (the host
  returns the app shell). **Not imported**, so `usda_state_presence` stays unset.
- **Duration, growth habit, native status** exist only through the site's Search Results
  CSV, which the web app builds from the undocumented `plantsservices` REST API listed above
  as not used. **Not imported**: needs the owner's decision to use that API.
- **ARS GRIN**: `npgsweb.ars-grin.gov/gringlobal/taxon/taxonomysearch` answers 200 but the
  taxonomy pages link no bulk export file (the obvious `taxonomydownload` URL is 404).
  **Not imported.**

Terms read at the primary source on 2026-11-20: the PLANTS Downloads and Usage pages state
no terms for the data files; the Usage page's "not copyrighted" sentence is about images,
and the live site no longer serves the older Citations/Help PDFs. The data licence therefore
still rests on the data.gov CC0 entry and the earlier "uncopyrighted, please cite" wording
above. The GRIN site states no data-use terms at all. Credit: USDA, NRCS. The
PLANTS Database, https://plants.usda.gov. It is given in the app's Data Sources & Licenses
dialog ("USDA PLANTS symbols", under Bundled data), because the PLANTS symbol is bundled
data that travels into users' plan files.

## Arizona lower-desert records (#1042)

The 41 records marked `"regions": ["arizona_lower_desert"]` (citrus, date palm, mesquite,
cacti, agaves, desert trees and shrubs, and seven warm-season vegetables) were
**hand-compiled in-repo from general horticultural knowledge** by the contributor, written in
2026-11 on an earlier branch. They carry **no per-record citations** and were **not verified
against a cited reference**; the file's top-level `sources` and `attribution.note` say so.
Each record's `uncertain_fields` lists the fields its compiler flagged as uncertain. The
maintainer has not ruled on shipping uncited data; this section states what is and is not
backed, it does not settle that question.

What was checked:

- **Toxic or inedible flags** (`edible` and the toxicity warnings) were checked in the
  maintainer's review of the earlier branch.
- **Names and USDA symbols**: `scripts/import_usda_species.py` matched 40 of the 41
  scientific names against the PLANTS Complete Checklist and set `usda_symbol` for those 40
  (and no other `usda_*` key, as for the other records). `Echinocactus grusonii` is not in the
  PLANTS checklist, so it stays unmatched and carries no symbol. `usda_state_presence` stays
  unset because the Arizona state checklist is not served publicly (see above). No GRIN file
  was used. The test extract `tests/data/usda_plantlst_extract.txt` grew from 128 to 172 rows
  (plus the header) to hold the checklist rows these names match.
- **Nitrogen fixers**: `nitrogen_fixer` is recorded only where a source was found and read:
  velvet mesquite, cowpea, tepary bean, jicama, sweet acacia, desert ironwood and tipu. The
  sources are in the file's top-level `sources`, in `scripts/curate_permaculture_traits.py`
  and in section 8.26 of `docs/08-crosscutting-concepts/README.md`. Blue palo verde, orchid
  tree, red bird of paradise, moringa and neem are not recorded as fixers.

What was not checked: sizes, hardiness zones, pH, sun, water, NPK demand, growth rate,
pollination, edible parts, days to germination and maturity, and the remaining `notes`.

**Calendars.** Nothing reads `regions` (ADR-014 addendum, 2026-12-06), so a record's
frost-relative sowing and harvest weeks apply in every climate. Windows written for the
Phoenix-area last frost (about 10 February) that do not hold for a temperate last frost were
removed from all seven records that had one: okra, cowpea, tepary bean (monsoon-sown),
roselle (short-day), jicama (long short-day season), mustard greens (autumn-sown) and
butternut squash (its harvest started before its own stated maturity under the
frost-relative reading). Their `notes` say why. The non-calendar crop facts (days to
germination and maturity, germination temperature, seed depth) were kept, so no Arizona
record carries a sowing or harvest week.

## Rule

**No data source without licence + in-app credit.** New data files or new
online providers must land with both a `license`/`attribution` block in the
JSON and an entry in the About dialog's "Data sources & licenses" section.
