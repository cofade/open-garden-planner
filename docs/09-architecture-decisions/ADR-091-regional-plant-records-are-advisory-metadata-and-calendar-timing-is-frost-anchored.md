---
id: ADR-091
title: "Regional plant records are advisory metadata; calendar timing is frost-anchored"
status: "Accepted (issue #1198; owner decision 2026-12-10)."
refs: ["#1042", "#1198", "#1199", "#1249", "#1250", "#1251"]
---

# ADR-091: Regional plant records are advisory metadata; calendar timing is frost-anchored

**Status**: Accepted (issue #1198; owner decision 2026-12-10).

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
   findable in the catalogue, the gallery and search. A record whose `regions` is non-empty
   and does not match the plan's region carries an informational badge that names the
   region. Records without `regions`, custom species and online-sourced species are
   unbadged. One rule serves every surface.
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

**References**: ADR-014 (the bundled catalogue and its 2026-12-06 addendum on the three
informational keys), ADR-049 (frost-date semantics), ADR-053 (plan-clock wall dates),
ADR-062 (plant lifetimes on the plan date), ADR-084 (agent parity), #1042, #1196, #1198,
#1199; section 8.39.
