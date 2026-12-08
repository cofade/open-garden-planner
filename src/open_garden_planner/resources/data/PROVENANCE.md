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
| `plant_species.json` | RHS, Cornell, Kew, USDA/GRIN, UMN, OSU; the five #940 records (Japanese maple, bamboo, Miscanthus, windmill palm, grape vine) from general horticultural knowledge, curated in-repo, no text copied; the 41 Arizona lower-desert records (#1042) hand-compiled in-repo; their pH, hardiness, mature size, water, pollination and maturity fields were checked in #1199 and are cited per species or listed as uncertain, **everything else is not verified against a cited reference** (see below), their nitrogen-fixer functions cited per species |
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
| `plantsservices.sc.egov.usda.gov` REST API | what the plants.usda.gov web app calls | n/a | undocumented, no published terms: **not used by any code**; for #1199 15 pH values, one mature height and one water-needs value were read from it by hand and cited as USDA PLANTS, the same public-domain data the profile pages show. Whether to rely on it is the owner's call (#1198 is the open data-policy issue) |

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
  as not used by any code. **Not imported**: needs the owner's decision to use that API.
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
2026-11 on an earlier branch. Issue #1199 then checked the fields that drive a warning or a
footprint against the sources below (see "Verification pass"). A field is **cited** when the
table below names its source, and **uncertain** when it is listed in the record's
`uncertain_fields`; no field that drives a warning is in neither state. Everything else
(sun, NPK demand beyond what is listed, growth rate, edible parts, `notes`) is still the
compiler's unverified knowledge. The maintainer has not ruled on shipping partly-uncited
data (#1198); this section states what is and is not backed, it does not settle that.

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

What is still not checked: sun, NPK demand (`nutrient_demand`, `n_demand`, `p_demand`,
`k_demand`), growth rate, edible parts, the minimum height and spread, days to germination,
and the remaining `notes`; and every field in each record's `uncertain_fields` (the scope
fields omitted from the table below).

### Verification pass (#1199, 2026-12-06)

Each source was opened and read for this pass; no value was taken from memory. The reference
set is the one the issue names (University of Arizona Cooperative Extension, Desert Botanical
Garden, Arizona-Sonora Desert Museum, USDA PLANTS), plus the Arizona Municipal Water Users
Association's low-desert plant list, which gives mature size, cold tolerance and water use per
species in one place, and, for a few species no Arizona source covers, ASU Library's Arizona
plant profiles and extension pages elsewhere, marked *secondary* in the legend. Desert
Botanical Garden pages were not consulted: none was found for these species.

Rules applied the same way to every record:

- **Mature size** (`max_height_cm`, `max_spread_cm`): the AMWUA mature height and width where
  it has the species, else the ASDM care sheet, else the upper end of the University of
  Arizona Campus Arboretum data sheet, else a secondary source. A value was changed only when
  the source differed from the compiled one by more than rounding.
- **Hardiness** (`hardiness_zone_min` / `_max`): the zone containing the coldest temperature
  the Arizona source states (AMWUA, ASDM, UA Arboretum), or the zone range it prints.
- **Conflicts.** Where an Arizona source and USDA PLANTS (species-wide minimum temperature,
  mature height) disagree, the Arizona source wins, because the records are for the Mesa low
  desert; this moves footprints by up to a factor of two against PLANTS. It applies to
  pomegranate (UA: winter lows to 10 F and 6-12 ft; PLANTS: -13 F and 20 ft), velvet mesquite
  height (AMWUA 25 ft; the USDA plant guide says up to 15 m), prickly pear, oleander, yellow
  bells and century plant zones, and sweet acacia size (AMWUA 20 ft; ASU 15-35 ft). Where two
  Arizona or two secondary sources disagree, or a source covers only a variety, the field
  stays `uncertain`: red bird of paradise and blue palo verde zone, lime, Moringa, Parry agave
  (zone: the ASDM sheet covers var. *truncata* only; spread: ASDM 3 ft, AMWUA 2 ft; water) and
  okra spread (USU 4 ft, NC State 5 ft; the lower value is kept).
- **pH** (`ph_min` / `ph_max`): USDA PLANTS characteristics wherever it has a value, else a
  secondary source that prints a tolerance range, else `uncertain`. The Arizona sources print
  no pH. The PLANTS values were read once by hand from the data service behind the
  plants.usda.gov profile pages (the pages are JavaScript-rendered); no code calls it and
  nothing but the numbers entered the repository; the "REST API" row above states the caveat. The pomegranate maximum (PLANTS 6.9) stays at 8.0 and
  uncertain, because the UA publication says the plant tolerates alkaline soil; Chilopsis
  has two PLANTS entries with different maxima (8.5 and 10.0) and stays uncertain.
- **Water, pollination, days to maturity**: cited only where a source states them; days to
  maturity come from the UA Extension Maricopa County vegetable planting calendar (AZ1005),
  which has no row for cowpea (black-eyed peas used) or butternut (winter squash used).
- **Sources that disagreed or gave no upper bound** leave the field `uncertain` with the
  compiled value kept: for example loquat height (ASDM 20-30 ft, Arboretum 11-15 ft), grapefruit
  height and spread, red bird of paradise size ("6 ft or more"), butternut height (a vine),
  golden barrel size, date palm water use (low listed, heavy for fruit).

Legend:

| code | source |
| ---- | ------ |
| UAA | University of Arizona Campus Arboretum plant data sheet (apps.cals.arizona.edu/arboretum) |
| UAE | University of Arizona Cooperative Extension publication (Backyard Gardener / az-series) |
| AMW | Arizona Municipal Water Users Association, Landscape plants for the Arizona low desert (amwua.org) |
| ASDM | Arizona-Sonora Desert Museum plant care sheet (desertmuseum.org) |
| USDA | USDA NRCS PLANTS characteristics (plants.usda.gov), read by hand from the data service behind the profile page |
| NRCS | USDA NRCS Plant Guide (plants.usda.gov) |
| ASU | ASU Library, Arizona plant profile (secondary) |
| NCS | NC State Extension Plant Toolbox (secondary) |
| USU | Utah State University Extension (secondary) |
| ECO | FAO EcoCrop (secondary) |
| TTU | Texas Tech Plant Resources (secondary) |
| AZ1005 | UA Extension AZ1005, Vegetable planting calendar, Maricopa County |

Cited fields per record. A record's other scope fields (pH, zones, mature size, water,
pollination, days to maturity) are the scope fields listed in its `uncertain_fields`; a
record may also carry pre-existing non-scope flags such as `min_height_cm` or
`nutrient_demand`. A test pins the scope partition.

| species | cited fields (`field=source`) |
| ------- | ----------------------------- |
| Punica granatum | ph_min=USDA, hardiness_zone_min=UAE, max_height_cm=UAE, water_needs=UAE, pollination_type=UAE |
| Phoenix dactylifera | hardiness_zone_min=UAA, max_height_cm=UAA, max_spread_cm=UAA, pollination_type=UAA |
| Ziziphus jujuba | hardiness_zone_min=UAA, hardiness_zone_max=UAA, max_height_cm=UAA, max_spread_cm=UAA, water_needs=UAA, pollination_type=UAE |
| Eriobotrya japonica | hardiness_zone_min=ASDM, max_spread_cm=UAA, water_needs=ASDM |
| Citrus x paradisi | ph_min=USDA, ph_max=USDA, water_needs=USDA |
| Citrus x aurantiifolia | hardiness_zone_max=NCS, max_height_cm=NCS, max_spread_cm=NCS |
| Citrus reticulata | none |
| Prunus armeniaca | hardiness_zone_min=NCS, max_height_cm=NCS, max_spread_cm=NCS, water_needs=NCS, pollination_type=UAE |
| Prosopis velutina | hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Opuntia ficus-indica | ph_min=USDA, ph_max=USDA, hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Carnegiea gigantea | ph_min=USDA, ph_max=USDA, hardiness_zone_min=ASDM, water_needs=ASDM |
| Tipuana tipu | hardiness_zone_min=ASU, hardiness_zone_max=ASU, max_height_cm=ASU, max_spread_cm=ASU, water_needs=ASU |
| Nerium oleander | ph_min=USDA, ph_max=USDA, hardiness_zone_min=AMW, max_height_cm=AMW, water_needs=AMW |
| Parkinsonia florida | max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Olneya tesota | ph_min=USDA, ph_max=USDA, hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Vachellia farnesiana | hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Chilopsis linearis | hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Washingtonia robusta | hardiness_zone_min=UAA, hardiness_zone_max=UAA, max_height_cm=UAA, max_spread_cm=UAA |
| Leucophyllum frutescens | hardiness_zone_min=ASDM, max_height_cm=ASDM, max_spread_cm=ASDM, water_needs=ASDM |
| Caesalpinia pulcherrima | water_needs=ASDM |
| Tecoma stans | ph_min=USDA, ph_max=USDA, hardiness_zone_min=AMW, max_height_cm=USDA, water_needs=AMW |
| Bougainvillea spectabilis | hardiness_zone_min=AMW, max_height_cm=AMW, max_spread_cm=AMW, water_needs=AMW |
| Hesperaloe parviflora | hardiness_zone_min=UAE, max_height_cm=UAE, water_needs=AMW |
| Agave americana | ph_min=USDA, ph_max=USDA, hardiness_zone_min=ASU, hardiness_zone_max=ASU, max_height_cm=ASU, max_spread_cm=ASU, water_needs=ASU |
| Agave parryi | max_height_cm=AMW |
| Aloe vera | hardiness_zone_min=ASU, hardiness_zone_max=ASU, max_height_cm=ASU, max_spread_cm=ASU, water_needs=ASU |
| Larrea tridentata | hardiness_zone_min=AMW, max_height_cm=UAA, max_spread_cm=UAA, water_needs=AMW |
| Simmondsia chinensis | hardiness_zone_min=UAA, max_height_cm=UAA, max_spread_cm=UAA, water_needs=AMW |
| Encelia farinosa | hardiness_zone_min=AMW, max_height_cm=UAA, max_spread_cm=UAA, water_needs=AMW |
| Echinocactus grusonii | hardiness_zone_min=UAA, hardiness_zone_max=UAA, water_needs=AMW |
| Lantana camara | hardiness_zone_min=AMW, max_height_cm=UAA, max_spread_cm=UAA, water_needs=UAA |
| Moringa oleifera | ph_min=ASU, ph_max=ASU, hardiness_zone_max=ASU, max_height_cm=UAA, max_spread_cm=UAA, water_needs=UAA |
| Abelmoschus esculentus | days_to_maturity_min=AZ1005, days_to_maturity_max=AZ1005, max_height_cm=USU, water_needs=USU |
| Vigna unguiculata | days_to_maturity_min=AZ1005, days_to_maturity_max=AZ1005, max_spread_cm=NCS, water_needs=NCS, ph_min=NCS |
| Phaseolus acutifolius | days_to_maturity_min=NRCS, days_to_maturity_max=NRCS, water_needs=NRCS |
| Hibiscus sabdariffa | days_to_maturity_min=ECO, days_to_maturity_max=ECO, hardiness_zone_min=NCS, hardiness_zone_max=NCS, ph_min=ECO, ph_max=ECO |
| Pachyrhizus erosus | none |
| Brassica juncea | ph_min=NCS, ph_max=NCS, max_height_cm=NCS, max_spread_cm=NCS, water_needs=NCS, days_to_maturity_min=AZ1005, days_to_maturity_max=AZ1005 |
| Cucurbita moschata | ph_min=NCS, ph_max=NCS, max_spread_cm=TTU, water_needs=TTU, days_to_maturity_min=AZ1005, days_to_maturity_max=AZ1005 |
| Bauhinia variegata | hardiness_zone_min=ASU, hardiness_zone_max=ASU, max_height_cm=ASU, max_spread_cm=ASU, water_needs=UAA |
| Azadirachta indica | max_height_cm=UAA, max_spread_cm=UAA, water_needs=UAA |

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
