---
id: ADR-089
title: "Custom plant recipes: a validated, layered override on the plant"
status: "Implemented on `upstream/feat-1040-recipes-v2`; draft until the owner confirms manual testing."
refs: ["#1040"]
---

# ADR-089: Custom plant recipes: a validated, layered override on the plant

**Status**: Implemented on `upstream/feat-1040-recipes-v2`; draft until the owner confirms manual testing.

**Context**: Plant Forge (ADR-064) grows every plant from the bundled recipe of its species or category, so two apple trees, or a V-forked mesquite and a lollipop citrus, cannot differ, and an agent that has looked at a photo has no way to say what it saw (#1040).

**Decision**:

1. **A recipe override is data on the plant, validated at every write.** `traits3d_override` is an optional JSON object on `PlantSpeciesData` (species-wide; also the plant lists and the custom library through it) and `PlantInstance` (one specimen). In a plan it lives in the item's existing `metadata["plant_species"]` / `metadata["plant_instance"]` dicts, so there is no new file key and no `FILE_VERSION` bump; an old app ignores it. `core/plant_art/traits3d.validate_traits3d_override` is the one validator (bounds tables `CROWN_BOUNDS`, `BRANCHING_BOUNDS`, `LEAF_BOUNDS`, also served to agents); `models/plant_data` checks structure only.
2. **Precedence is layered, not replaced.** `merge_overrides`: specimen over species over the bundled `SPECIES` match over the `CATEGORIES` fallback; `crown`, `branching` and `leaf` merge field by field so an agent states only what differs. `layered_recipe_json` validates each layer on its own (a bad one is logged and dropped, never the good one) and returns the canonical JSON: it is the one reader the 3D snapshot calls.
3. **The recipe is geometry.** The snapshot writes that JSON as the build-only record param `traits3d_override` (`PARAM_TRAITS3D_OVERRIDE`: no ground tile is repainted), so `geometry_sig` moves exactly when a recipe does and the `ForgeWorker` queues a rebuild. `forge_plant` and `record_forge_spec` put the JSON into the cache key's `extra_sig`, on top of the 2 % size bucket of ADR-064's #973, so an edit never serves the old mesh. Phenology, the particles and the climber logic read the layered traits through `plant_forge.recipe_traits`.
4. **Form traits.** `CrownTraits.lobe_bias_az_deg/strength` shift the attractor cloud (a canopy growing away from a wall) and `BranchingTraits.basal_stems/fork_height_share/fork_spread_deg` seed a V-fork or multi-stem base (`skeleton._seed_forked_base`). Both default to the old behaviour and the forked builder runs only when `basal_stems > 1`, so every bundled recipe forges byte-identical meshes. **Lean vs spread:** `fit_forged_parts(anchor_weight=lean_anchor_weight(strength))` blends the crown centre and the scale linearly from the centred fit (strength 0, byte-identical to a plant without a lean) to a trunk anchored at the origin (strength 0.1 and above), so the crown's size is continuous in the lean. Spread means the plan circle CONTAINS the crown at every lean (a reach cap applied in proportion to the lean puts the farthest vertex on the radius at full lean, and the fit's own `REACH_MAX` bound holds below it), not that the crown fills it; a leaning crown sits off-centre inside the circle. Decided by the owner (design A) after review.
5. **Writes are commands, one operation.** `SetPlantRecipeCommand` is one undo step (an optional `on_apply` mirrors the recipe into the custom library inside the same step, before the plan changes, so a failed library write refuses the step). The agent tool `set_plant_recipe` is the operation `ui/operations/recipes.set_plant_recipe` (ADR-084); `list_plant_archetypes` is the read operation of the same module, served from `core/plant_art/recipe_catalogue.py`. The Properties panel's 3D Recipe section calls `set_plant_recipe` too (GUI and tool share one body).
6. **2D tint.** `CircleItem._plant_tint` washes the sprite with the canopy colour of an overridden palette (`plant_art/recipe_edit.recipe_tint_hex`) while the fill is still the type's default; a chosen fill wins. It is cached by a stamp of the inputs, so painting stays cheap.

**Alternatives considered**:
- *Replace, not layer, the species recipe with the specimen's.* Rejected: an agent describing one tree would have to restate the whole species.
- *Validate the domain rules in `models`.* Rejected: it cannot import `core`; duplicating the bounds would be a second copy of a gate list.
- *Make the forked skeleton the new default.* Rejected: it would re-seed every bundled plant's rng draw order.
- *A top-level `.ogp` key.* Rejected: the override already travels with the plant's own metadata dicts.

**Consequences**: No dependency and no `FILE_VERSION` change. Leaf and blossom templates (butterfly, compound leaves, blossom density and form) and the bundled neem and orchid tree that use them are a separate change. Tests: see FR-RECIPE.
