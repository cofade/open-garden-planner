---
id: ADR-014
title: "Bundled `plant_species.json` is single source of truth for species + calendar"
status: "Accepted (Phase 12 — issue #170)"
legacy_anchor: adr-014-bundled-plant_speciesjson-is-single-source-of-truth-for-species--calendar
---

# ADR-014: Bundled `plant_species.json` is single source of truth for species + calendar

**Status**: Accepted (Phase 12 — issue #170)
**Context**: Before #170 there were two bundled JSON files: `planting_calendar.json` (sow/transplant/harvest weeks, frost tolerance) consumed by `planting_calendar_db.py`, and an unbundled species record file that did not exist — species data only came from on-demand API search (Perenual/Trefle/Permapeople), which returns inconsistent or empty pH/NPK fields. Result: dropped plants had no `metadata["plant_species"]` until the user clicked Suchen, and US-12.10d (plant↔soil pH/nutrient warnings) silently no-op'd because `ph_min`/`ph_max`/`n/p/k_demand` were always None.
**Decision**: Collapse to one file — `src/open_garden_planner/resources/data/plant_species.json` — with full `PlantSpeciesData` records (incl. calendar fields) for every species the gallery exposes (118 records at land time: trees, shrubs, vegetables, herbs, berries, fruits, ornamentals). The new `bundled_species_db.py` module owns both the species-record API (`lookup_species`, `populate_item_species_metadata`) used by canvas drop / tool-draw paths, and the legacy calendar API (`get_calendar_entry`, `merge_calendar_data`) used by the plant detail panel. The old `planting_calendar.json` and `planting_calendar_db.py` are deleted.
**Alternatives considered**:
- *Two separate files (species + calendar)* — would duplicate `family`, `frost_tolerance`, `nutrient_demand` and create drift risk. The user explicitly rejected this in design discussion.
- *Auto-merge species data from the existing API at first launch* — only works with network access on first run, can't cover the offline installer experience, and the upstream APIs return inconsistent pH/NPK regardless.
- *Per-record source citations in the JSON* — adds noise. Sources cited at envelope level (`"sources": [...]`) is sufficient for the curated set.
**Consequences**: One file to maintain. Adding a species means writing one record with all fields populated. Drop flow auto-populates metadata for any of the 60+ bundled plants → US-12.10d warnings fire automatically. Long-tail species still fall through to the API search button. Bundle size grows by ~80 KB (negligible).

**Addendum (2026-11-19, #968 — bloom hardiness is a record field, not a list beside it).**
`Traits3D.frost_hardy_bloom` — whether a plant's *flowers* tolerate frost, which decides
whether it blooms by its own months outside the plan's frost-free season (#940) — was a
hand-kept set of sprite stems in `core/plant_art/traits3d.py`, beside the record's
`frost_tolerance`, held together by a one-directional drift guard. It is **not derivable**
from `frost_tolerance`: a beet is `hardy` and has no bloom to keep through a frost (it
bolts), a camellia is `half-hardy` and flowers in winter. So the datum moved into the
record (`"frost_hardy_bloom": true` on the 45 records that have it), which is what ADR-014
already means by "one file": a species' facts belong to its record, and a sprite with no
record is not bloom-hardy by construction. `traits3d` reads the file once at import and
maps records to sprites through the same resolver the gallery uses. The alternative —
keeping the list and documenting it — was rejected because the two could silently disagree
for a plant whose record was edited, which is what the drift guard existed to detect.

**Addendum (2026-12-01, #1042 — `usda_symbol` is an import-owned record key).**
A species record may carry `usda_symbol`, the plant's USDA PLANTS symbol, a database
identifier that keeps the record linkable to USDA's checklist. The key belongs to
`scripts/import_usda_species.py` (ADR-014's "one file" still holds: the symbol is a fact
of the species and lives in its record); nothing else writes it. `--write` sets it only
from a matching checklist row, removes it from a record that matches nothing, and
`--check` fails on any difference, so the file never carries a symbol the checklist
cannot back. The one hand-set symbol is the importer's named `OVERRIDES` table (the
cultivated apple), verified against the checklist on every run. Because a plan stores the
species snapshot, the symbol also travels into every `.ogp` that places the plant; a
wrong symbol that ships is therefore copied into users' files (§8.39). A custom-plant
copy keeps the symbol only while its `scientific_name` is the bundled taxon the symbol
belongs to; renaming the copy to another species clears it. The credit is given
in the Data Sources dialog; terms and provenance: `resources/data/PROVENANCE.md`.

**Addendum (2026-12-06, #1042 — three optional, informational record keys).**
The 41 Arizona lower-desert records brought three optional keys that no code reads. They
are part of the record (ADR-014's "one file"). `populate_item_species_metadata` copies the
whole record, so a plant placed by that path carries them in its plan snapshot;
`PlantSpeciesData.from_dict` does not keep them. Either way nothing reads them.
- `regions`: a list of region ids the record was compiled for (only
  `"arizona_lower_desert"` exists). **Informational: nothing reads it.** It does not hide a
  record, filter the gallery or gate a calendar. Because nothing gates by region, a
  frost-relative calendar on such a record is read in every climate, so a window that
  holds only for the low desert (an autumn-sown or monsoon-sown crop, a short-day crop) is
  left out of the record rather than shipped (its `notes` says so). Region gating is
  decided in **ADR-091**: regions are advisory metadata, never a default filter; a record
  may carry a badge and an opt-in "my region only" filter, and calendar timing is
  frost-anchored independently of regions.
- `uncertain_fields`: a list of field names the record's compiler flagged as uncertain. It
  is a reviewer's aid, not a confidence model; no UI or computation reads it.
- `notes`: free text about the species (a toxicity warning, why a calendar is missing). It
  is not the plant instance's `notes`, which the user writes in Plant Details.
Records without these keys are unchanged. Their provenance (hand-compiled; the warning-driving fields are cited per species or marked uncertain, the rest uncited, #1199) is
stated in `resources/data/PROVENANCE.md` and in the file's top-level `sources` and
`attribution`.

**Addendum (2026-12-14, #1249 — `anchor` is the frost anchor of a record's calendar windows).**
A species record may carry the optional key `anchor`, declaring which of the plan's own
frost dates its week offsets (`indoor_sow_*`, `direct_sow_*`, `transplant_*`, `harvest_*`)
are measured from (ADR-091, FR-TASK-10). The only valid values are `"last_frost"` (the
last spring frost) and `"first_frost"` (the first fall frost). A record without the key
reads as `"last_frost"`, so every record written before the key keeps its dates
byte-identically; an explicitly blank, null or unknown value is refused by the loader and
by the catalogue schema test rather than silently read as the default. `PlantSpeciesData`
keeps the key as `anchor` (default `"last_frost"`) so a placed plant's snapshot carries it
into the task engine and phenology; the key is additive, older files load without it and
no `FILE_VERSION` bump is needed. A `first_frost` window measures from the plan's stored
`first_fall_frost` date only and is absent when the plan has none — it is never measured
from the last spring frost. Phase 1 adds the schema and first-frost arithmetic only; the
Arizona records are not re-anchored here (that timing review is a separate step of #1249).
Phase 2 re-anchored three of the seven affected records (Okra and Butternut Squash on
`last_frost`; Mustard Greens on `first_frost`) and left four heat-, short-day- or
monsoon-limited records calendar-less with `notes` saying why; the citations and offset
derivations are in `resources/data/PROVENANCE.md`.
The key is per record and applies to all of that record's calendar windows.

**Addendum (2026-12-16, #947 — two curated water-plant records).** The bundled
database gains Broadleaf Cattail (*Typha latifolia*) and Water Lily (*Nymphaea
alba*), appended as curated general-horticultural records (typical temperate
sizes, hardiness zones, pH, water needs and NPK demand; no text copied from a
source), with their provenance stated in `resources/data/PROVENANCE.md` and the
JSON `sources` list. Resolver keys include the common names, aliases and
scientific names so "Water Aloe" and the true lily keep their own sprites; the
2D sprites are generated by `scripts/generate_plant_sprites.py` from shared
recipes (`cattail` on the grass archetype, `water_lily` on the rosette
archetype with white flowers and a `floating=True` mark that selects its
notched floating-pad 2D sprite and flat-pad 3D form instead of the generic
upright rosette) and the 3D traits derive from the same recipes.
The species/recipe/record/golden counts grew accordingly (113 → 115 species,
128 → 130 recipes, 164 → 166 records, 1,966 → 2,016 resolver golden rows).
