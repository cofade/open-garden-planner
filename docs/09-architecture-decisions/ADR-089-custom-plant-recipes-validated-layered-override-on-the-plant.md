---
id: ADR-089
title: "Custom plant recipes: a validated, layered override on the plant"
status: "Shipped in v1.54.2 after owner acceptance (2026-12-09; PR #1201)."
refs: ["#1040"]
---

# ADR-089: Custom plant recipes: a validated, layered override on the plant

**Status**: Shipped in v1.54.2 after owner acceptance (2026-12-09; PR #1201).

**Context**: Plant Forge (ADR-064) grows every plant from the bundled recipe of its species or category, so two apple trees, or a V-forked mesquite and a lollipop citrus, cannot differ, and an agent that has looked at a photo has no way to say what it saw (#1040).

**Decision**:

1. **A recipe override is data on the plant, validated at every write.** `traits3d_override` is an optional JSON object on `PlantSpeciesData` (species-wide; also the plant lists and the custom library through it) and `PlantInstance` (one specimen). In a plan it lives in the item's existing `metadata["plant_species"]` / `metadata["plant_instance"]` dicts, so there is no new file key and no `FILE_VERSION` bump; an old app ignores it. `core/plant_art/traits3d.validate_traits3d_override` is the one validator (bounds tables `CROWN_BOUNDS`, `BRANCHING_BOUNDS`, `LEAF_BOUNDS`, also served to agents); `models/plant_data` checks structure only, walking a depth-bounded copy so a hostile stored object is rejected before it can recurse. Only `set_plant_recipe` writes the recipe: a Plant Details save owns every other species field and keeps the library's current recipe, so a stale panel snapshot cannot erase it.
2. **Precedence is layered, not replaced.** `merge_overrides`: specimen over species over the bundled `SPECIES` match over the `CATEGORIES` fallback; `crown`, `branching` and `leaf` merge field by field so an agent states only what differs. `layered_recipe_json` validates each layer on its own (a bad one is logged and dropped, never the good one) and returns the canonical JSON: it is the one reader the 3D snapshot calls.
3. **The recipe is geometry.** The snapshot writes that JSON as the build-only record param `traits3d_override` (`PARAM_TRAITS3D_OVERRIDE`: no ground tile is repainted), so `geometry_sig` moves exactly when a recipe does and the `ForgeWorker` queues a rebuild. `forge_plant` and `record_forge_spec` put the JSON into the cache key's `extra_sig`, on top of the 2 % size bucket of ADR-064's #973, so an edit never serves the old mesh. Phenology, the particles and the climber logic read the layered traits through `plant_forge.recipe_traits`.
4. **Form traits.** `CrownTraits.lobe_bias_az_deg/strength` shift the attractor cloud (a canopy growing away from a wall) and `BranchingTraits.basal_stems/fork_height_share/fork_spread_deg` seed a V-fork or multi-stem base (`skeleton._seed_forked_base`; every requested arm is reserved a node before the budget is shared, so a 5-stem LOD2 tree keeps all five). Both default to the old behaviour and the forked builder runs only when `basal_stems > 1`, so every bundled recipe forges byte-identical meshes. **Lean vs spread:** `fit_forged_parts` keeps the span fit (the crown's widest span is the planned canopy diameter, FR-3D-PLANT-02's ±10 %) and `anchor_weight` moves only the bounding-box centre, so the trunk base stays at the plant position. The source shift is capped at 10 % of the radius (`skeleton.LEAN_OFFSET_SHARE`, reached at the recipe's maximum strength), and a leaning crown uses FR-3D-PLANT-02's 10 % radial envelope (`LEAN_REACH_MAX`), so its far side stays inside the circle. Decided after the #1040 senior review.
5. **Writes are commands, one operation.** `SetPlantRecipeCommand` is one undo step (an optional `on_apply` mirrors the recipe into the custom library inside the same step, before the plan changes, so a failed library write refuses the step). The library mirror serialises the record first and replaces the file atomically (`models/atomic_io.atomic_write_text`), so a mid-write failure leaves the previous bytes intact. A custom snapshot is resolved by its `source_id` (name matching only for a snapshot without custom identity), an identical request is refused as `unchanged`, and an apply/undo/redo whose captured entry has disappeared is refused rather than changing only the plan. The agent tool `set_plant_recipe` is the operation `ui/operations/recipes.set_plant_recipe` (ADR-084) with its own result model; `list_plant_archetypes` is the read operation of the same module, served from `core/plant_art/recipe_catalogue.py`. The Properties panel's 3D Recipe section calls `set_plant_recipe` too (GUI and tool share one body), and `plan_species` preflights every matching plant so one locked peer refuses the whole compound edit.
6. **2D tint.** `CircleItem._plant_tint` washes the sprite with the canopy colour of an overridden palette (`plant_art/recipe_edit.recipe_tint_hex`) while the fill is still the type's default; a chosen fill wins. It is cached by a stamp of the inputs, so painting stays cheap.

**Alternatives considered**:
- *Replace, not layer, the species recipe with the specimen's.* Rejected: an agent describing one tree would have to restate the whole species.
- *Validate the domain rules in `models`.* Rejected: it cannot import `core`; duplicating the bounds would be a second copy of a gate list.
- *Make the forked skeleton the new default.* Rejected: it would re-seed every bundled plant's rng draw order.
- *A top-level `.ogp` key.* Rejected: the override already travels with the plant's own metadata dicts.

**Consequences**: No dependency and no `FILE_VERSION` change. Leaf and blossom templates (butterfly, compound leaves, blossom density and form) and the bundled neem and orchid tree that use them are a separate change. Tests: see FR-RECIPE.

**Addendum — the #1040 senior review's P2 follow-ups (#1215).**
1. **An explicit default fill wins.** The property table's `fill_color` writes
   `metadata["fill_color_explicit"]` in the same `ChangePropertyCommand` (a
   `_FillColorState` old/new pair), and `CircleItem._plant_tint` reads it. Choosing the
   type's default colour is now distinguishable from never choosing; a type change clears
   the marker with the reset fill, and undo/redo/save/load carry it (FR-RECIPE-08).
2. **The bundled meshes are pinned.** `tests/data/plant_forge_mesh_baseline.json` records
   the SHA-256, shape and dtype of every position, normal, colour, UV and index buffer for
   representative species, both the exact and the cached 2 % bucket path; comparing two
   calls on the current head could not see a builder change. Float buffers are hashed after
   rounding to 1e-3 cm (10 µm), so a one-ULP `libm` difference between Windows MSVC and
   Linux glibc cannot flake the gate (measured on Linux CI: oak LOD2); index buffers stay
   byte-exact.
3. **Camera scoring reads `flowers_on_wood` from the bundled traits.** The field is not an
   allowed override, so `ForgeWorker._blossoms_on_wood` no longer re-parses a recipe on
   every camera tick. Override-aware reads keep using `recipe_traits`.
4. **Recipe JSON is parsed once per canonical string.** `traits_with_override_json` uses an
   LRU cache of validated overrides (`_validated_override_from_json`); a malformed string
   is not cached and is still logged and ignored. `apply_traits_override` remains the
   validating public entry point.
5. **The Beauty Board has a recipe shot.** `scripts/render_beauty_board.py --recipe` renders
   one close-up of a plan tree with a `palette` override and restores the plan afterwards,
   so the feature's visual claim is reviewed like the other 3D work.

**Status:** shipped in v1.55.1 (PR #1221).
