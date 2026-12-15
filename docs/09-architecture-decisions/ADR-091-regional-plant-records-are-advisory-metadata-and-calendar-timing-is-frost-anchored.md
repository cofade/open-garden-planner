---
id: ADR-091
title: "Regional plant records are advisory metadata; calendar timing is frost-anchored"
status: "Shipped in v1.55.6 after owner acceptance (2026-12-15; PR #1265)."
refs: ["#1042", "#1198", "#1199", "#1249", "#1250", "#1251"]
---

# ADR-091: Regional plant records are advisory metadata; calendar timing is frost-anchored

**Status**: Shipped in v1.55.6 after owner acceptance (2026-12-15; PR #1265).

**Context**: PR #1196 added 41 Arizona lower-desert species records. Each carries an
informational `regions` key (`"arizona_lower_desert"` only) that nothing reads, and the
frost-relative sow and harvest windows were removed from seven records because a window
written for a Phoenix last frost gives wrong dates in a temperate plan. Today every record
appears to every user in the catalogue, gallery and agent species search, and a placed
plant's snapshot (`PlantSpeciesData`) drops `regions`.

A plan may have a location, frost dates and a hardiness zone from `climate_service`, but a
location is optional. Templates, bundled examples and custom species exist. The Agent API's
species search is part of the published, baseline-pinned surface (ADR-084).

The owner decided the model on 2026-12-10: regional records stay visible with a badge and
an optional filter; a plan's region is a suggestion the user can override or leave unset;
calendar timing is solved independently of regions by anchoring each window to the plan's
own frost dates. This ADR records that model and the rejected alternatives.

**Decision**:

1. **Visibility is advisory, never a default filter.** Every record stays visible and
   findable in the catalogue, the gallery and search. A record with a non-empty `regions` shows
   its region as an informational badge; records without `regions`, custom species and
   online-sourced species are unbadged. One rule serves every surface.
2. **An opt-in "my region only" filter**, off by default, narrows the catalogue and gallery
   search. Its state is UI state, not plan data. With it off, no record is filtered out.
3. **A plan's region is a derived suggestion with an explicit override.** Persist `region`
   together with `region_source` of `derived`, `user` or `unset`. Derivation starts
   deliberately narrow: only a reliable match may set a region, starting with
   `arizona_lower_desert`. A location-less plan, a template and a bundled example stay
   unset and are never derived at load time. "Unknown" is shown as unknown, not guessed
   from a USDA zone (a zone does not distinguish the low desert).
4. **Calendar timing is independent of regions.** A calendar window declares its frost
   anchor: `last_frost` (the default, so the existing 123 temperate records are unchanged)
   or `first_frost`. Dates are computed from the plan's own frost dates. A `first_frost`
   window is not shown when the plan has no first-frost date. A record whose timing is not
   verified stays blank rather than shipping a wrong date; a timing bounded by heat rather
   than frost stays calendar-less and says so. The Arizona records regain a window only
   after its timing is checked against a cited local constraint and reviewed (#1199's
   source discipline).
5. **`regions` stays catalog-level.** `PlantSpeciesData` does not gain the key; a placed
   plant's badge would look the species up in the bundled record, never carry a stale copy
   into the plan file. No `FILE_VERSION` bump.
6. **The Agent API change is additive and deliberate.** Species search/read results gain
   `regions` (and `region_match` when the plan has a region), plus an optional `region`
   filter parameter, off by default, whose results equal the UI filter's. No existing tool
   is renamed and no existing parameter changes meaning; the ADR-084 baseline moves once,
   in a reviewed PR, and every changed line is explained.

**Consequences**:

- Temperate users keep seeing desert records, but now with an honest region signal instead
  of silently wrong calendar dates. Region metadata becomes a discoverability aid, not a
  safety mechanism.
- Calendar correctness is a data-verification task with per-record review, not a region
  feature: a wrong date costs more trust than a missing one.
- The UI and the agent expose the same default (nothing hidden) and the same opt-in
  filter; a divergence is a review finding, and the parity gate makes the tool-side change
  visible.
- Badge noise grows as more regions are added; the design is revisited if more than a few
  regions exist.
- Heat-limited desert seasonality does not fit a frost anchor. Those records stay blank;
  the ADR records the limit so it is not read as solved.

**Alternatives considered**:

1. **Hide out-of-region records.** Rejected: silent exclusion, and derivation is too
   fragile to justify it. A desert gardener in a mislabelled plan could not find their
   plants.
2. **Region-variant calendars per record.** Rejected: multiplies data and still gives wrong
   dates when the region is misassigned or the plan's frost differs from the record's.
3. **Restoring Phoenix-relative last-frost offsets on the Arizona records.** Rejected: this
   is the exact defect PR #1196 removed.
4. **Explicit-only region selection.** Rejected: most users would never set it, so the
   signal would be absent exactly where it matters.
5. **Persisting `regions` in the placed-plant snapshot.** Rejected: a format change for a
   badge, and it freezes a stale copy of catalog data into users' files.
6. **Default region filtering in the agent's species search.** Rejected: it hides records
   the user can see and makes the baseline change look like a behaviour bug rather than an
   additive option.
7. **A separate opt-in "desert pack".** Reasonable long-term, premature at 41 records, and
   it solves nothing about calendar timing.

**Follow-ups, in order**:

1. #1249 — data: frost-anchor schema, first-frost availability, re-anchoring the Arizona
   calendars (FR-TASK-10).
2. #1250 — UI: plan region, badge and the opt-in filter (FR-PLANT-27).
3. #1251 — Agent API: region fields and the opt-in filter (FR-AGENT-112).

**Implementation status (#1249 Phase 1, 2026-12-14)**: the record-level optional `anchor`
key (`last_frost` default when absent, or `first_frost`) and first-frost arithmetic ship in
the loader, calendar-window renderer, task engine, planting calendar, 3D info card and
phenology. A `first_frost` window uses the plan's stored first-fall frost and is absent when
the plan has no first-frost date; climate-service and manual plan location fields expose
that date only when known. The key is recorded in ADR-014's 2026-12-14 addendum. The 41
Arizona records are not re-anchored in Phase 1; each regains a window only after its timing
is checked against a cited local constraint and reviewed.

**Implementation status (#1249 Phase 2, 2026-12-14)**: the seven lower-desert annual
vegetables were reviewed against cited local frost/heat constraints (details and offset
derivations in `resources/data/PROVENANCE.md`). Three regained windows: Okra and Butternut
Squash anchored to `last_frost` (University of Arizona Extension okra fact sheet and
frost-timing guidance, az1005 Maricopa dates), and Mustard Greens anchored to `first_frost`
(az1005 / az1435 autumn sowing). Four stay calendar-less with `notes` stating the limit:
Cowpea (warm-season heat-limited window), Tepary Bean (monsoon-sown), Roselle (short-day,
long warm season) and Jicama (long warm-season/photoperiod tuber development). Their
windows are pinned by `tests/unit/test_arizona_species.py`,
`tests/unit/test_calendar_anchor.py` and `tests/integration/test_arizona_prickly_pear.py`.
No renderer rule changed in Phase 2.

**Implementation status (#1250 UI, 2026-12-14)**: the plan's region ships as the additive `region` and `region_source` (`derived`, `user` or `unset`) keys of the location dict, with no `FILE_VERSION` bump; `build_location` / `set_garden_location` derive a region only from the narrow low-desert coordinate polygon (never from a USDA zone, never at load time for a template or bundled example), store an explicit choice as `user` and keep `region_source: unset` with no `region` on request. The Location dialog offers Automatic from location, the region itself and Not set. `ui/plant_region_state.py` is the session-only `QObject` state (mirrored from the stored plan region on startup and `location_changed`) holding the opt-in "My region only" switch, off by default and never written into the plan; the catalogue search dialog, gallery dropdown and global search share it. `core/plant_regions.py` is the one visibility rule for catalogue, gallery and search: scoped records (the 41 with `arizona_lower_desert`) carry the translated region name as an informational badge unless they match the plan's region; unscoped (123 temperate), custom and online records are unbadged; badges never hide a record. `ui/plant_region_names.py` holds the `QT_TR_NOOP` display names (context `PlantRegions`), never raw ids. `PlantSpeciesData` does not gain `regions` and no snapshot changes. The agent tools' additive setup fields are explained in ADR-084's #1250/#1251 addendum. Pinned by `tests/unit/test_plant_regions.py`, `tests/unit/test_plan_setup_region_persistence.py`, `tests/unit/test_garden_location_region_operation.py`, `tests/unit/test_plant_region_state.py`, `tests/unit/test_species_catalog_regions.py`, `tests/unit/test_location_dialog.py`, `tests/ui/test_location_dialog.py`, `tests/ui/test_gallery_regions.py`, `tests/ui/test_plant_search_dialog_regions.py`, `tests/ui/test_plant_search_dialog_region_param.py`, `tests/integration/test_agent_plan_setup.py` and the `set_garden_location` G5 variants in `tests/parity/scenarios/plan_setup.py`.

**Implementation status (#1251 Agent API, 2026-12-14)**: `search_plant_catalog` returns each `PlantMatch` with the raw catalogue record's `regions` (empty when unscoped) and `region_match` (`null` when the plan has no region, otherwise whether the record lists the plan's region, via `region_of(ctx.project_manager.location)`). Its optional `region` parameter is an opt-in filter, off by default; when given, an unknown region is refused with `unknown_region`, and otherwise `core.plant_regions.is_region_visible(record.get("regions"), region, True)` keeps matching and unscoped records exactly as the UI's "my region only" filter does. `PlantSpeciesData` still carries no `regions`. The additive published-surface snapshot and its explanation are in ADR-084's #1251 addendum; pinned by `tests/unit/test_network_operations.py`, `tests/integration/test_agent_network_actions.py`, and the `search_plant_catalog` G5 scenario variants in `tests/parity/scenarios/network.py`.

**References**: ADR-014 (the bundled catalogue and its 2026-12-06 addendum on the three
informational keys, plus the 2026-12-14 addendum on `anchor`), ADR-049 (frost-date
semantics), ADR-053 (plan-clock wall dates), ADR-062 (plant lifetimes on the plan date),
ADR-084 (agent parity), #1042, #1196, #1198, #1199, #1249, #1250, #1251; section 8.40.
