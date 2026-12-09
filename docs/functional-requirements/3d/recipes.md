---
title: "Custom plant recipes"
prefixes: ["FR-RECIPE"]
---

# Custom plant recipes

- **FR-RECIPE-01** (#1040, ADR-089): A plant can carry a custom 3D recipe (`traits3d_override`): per species (`PlantSpeciesData`, the custom plant library, plant lists and the item's `plant_species` metadata) or per specimen (`PlantInstance`, the item's `plant_instance` metadata). It layers specimen over species over the bundled recipe, field by field. Absent means the bundled plant, byte-identical to before.
- **FR-RECIPE-02** (#1040): A recipe may set the archetype (a tree becomes a bush), palette, autumn palette, deciduousness, blossom, bloom and fruit months, the crown (shape, trunk share, taper, droop, aspect, canopy lean azimuth and strength), the branching (attractors, pipe exponent, trunk ratio, apical bias, gnarl, bark colour and shade, **basal stems 1..5, fork height, fork spread**) and the leaf. Every number is bounded; an unknown field, a non-finite number, a boolean used as a number or an oversize recipe is refused before anything changes.
- **FR-RECIPE-03** (#1040): Editing a recipe re-forges the plant at once in the 3D view, never from a stale cache, and changes its seasons (a recipe that says evergreen is not bare in winter). Undo restores the previous mesh.
- **FR-RECIPE-04** (#1040): Agent: `list_plant_archetypes` (read) lists the valid keys, bounds, defaults and examples. `set_plant_recipe(item_id, recipe, target)` (write-gated) stores or clears a recipe on `instance`, `species`, `plan_species` (every plant of that species on the plan) or `library` (the library also updates the matching custom species) as one undoable step; it refuses a non-plant, a group member, a journal pin, a locked layer and an invalid recipe.
- **FR-RECIPE-05** (#1040): `recipe=null` clears. Setting the recipe a plant already has is refused rather than creating an empty undo step. A refused undo (a custom plant library that cannot be written) leaves the command on the undo stack and the plan unchanged; the status bar says so.
- **FR-RECIPE-06** (#1040): The Properties panel of a tree, shrub or perennial shows a **3D Recipe** section (growth form, basal stems, fork height, canopy lean direction and strength, and "Reset to species default"). Each edit writes the specimen's override as one undo step through the same validator the agent uses; a field outside its bounds is ignored. Basal stems, fork height and canopy lean are read by the tree (`canopy`) builder only, so the panel disables them for every other growth form. `get_plant_details` returns the same recipe (`recipe`: the specimen and species layers and the effective fields), so an agent reads what the panel shows. The crown is fitted to the planned canopy diameter (FR-3D-PLANT-02, ±10 %); a leaning crown keeps that diameter and shifts off-centre by at most 10 % of the radius, with no part more than 10 % outside the circle (a centred plant stays within 4 %).
- **FR-RECIPE-07** (#1040): The 2D sprite of a plant is tinted from the canopy colour of an overridden palette while the plant still has its type's default fill; a fill the user chose always wins.
- **FR-RECIPE-08** (#1215): A fill colour written through the property table records
  `metadata["fill_color_explicit"]` in the same undo step, so choosing the type's default
  colour still wins over the recipe tint; the marker survives save/load, and a type change
  clears it with the reset fill. The recipe JSON is parsed and validated once per canonical
  string, `flowers_on_wood` is read from the bundled traits because no recipe can change it,
  the bundled forge meshes are pinned by complete-buffer digests, and the Beauty Board's
  `--recipe` phase renders a close-up of a plant carrying a recipe (FR-RECIPE-07's evidence
  shot).

Acceptance: `tests/unit/test_custom_plant_recipes.py`, `tests/unit/test_plant_recipe_edit.py`, `tests/integration/test_custom_plant_recipe_3d.py` (command, snapshot, forge worker, files, MCP transport), `tests/integration/test_plant_recipe_panel.py`, `tests/integration/test_plant_recipe_user_path.py`.
