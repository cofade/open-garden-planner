# Case study: assigning a desert species kept the old tree's sprite (#1196)

Assigning `Prickly Pear` to a border tree changed the circle's size and its plant
details, but the canvas kept the round deciduous canopy. Assigning the same
species to a plant created as a tomato produced a flowering tree. Two prickly
pears in one plan therefore looked like two different plants, and neither looked
like a cactus.

- **Initial explanations.** `ApplySpeciesCommand` writes the item's species
  STRING as well as its record (#445), and the resolver reads that string, so the
  sprite was expected to change. The new integration test placed the species from
  the search dialog and asserted a category sprite, which passed. The search
  dialog showed no thumbnail at all, which looked like a second bug.
- **Evidence.** `resolve_sprite("TREE", "Prickly Pear", "ROUND_DECIDUOUS")`
  answered `categories/round_deciduous`; no `prickly pear` key existed in
  `SPECIES_SPRITES` and no cactus SVG existed under `resources/plants/`. The
  command never writes `plant_category`, so the resolver's last rule (the item's
  own category) decided the picture. The same held for saguaro, agave, aloe and
  Texas Sage. The search dialog has no image widget at all; that was a red herring.
- **Cause.** The record had no sprite of its own. `species_name_for_record`
  returned the common name because the category fallback answered, and an
  assignment preserves the item's category. The PR's test pinned "not a pear" and
  "a category sprite", both true of the wrong answer, instead of the positive
  stem.
- **Fix.** Two generated species sprites, `cactus` (a ribbed barrel seen from
  above) and `succulent` (a rosette), with shared palettes and a 2D-only `barrel`
  recipe key; `SPECIES_SPRITES` maps the cactus and agave/aloe/yucca names, and
  Texas Sage maps to the `compact_shrub` category. The 3D builder kept the shared
  rosette form until the cactus form in case 310. A regression test assigns Prickly
  Pear to a tree and asserts `species/cactus` in 2D and 3D, then Texas Sage and
  `categories/compact_shrub`.
- **Review round.** The first senior review found two holes in that fix. An
  alternate common name ("Indian Fig") still beat the exact scientific name
  (`Opuntia ficus-indica`) because the fuzzy common-name hit came first, and the
  bare `cactus`/`aloe` keys captured "Pencil Cactus" (a Euphorbia) and "Water
  Aloe" (an aquatic plant) by substring. The fix checks an exact species or
  category-alias name first, and the generic labels live in an exact-only map
  that rules 2 and 3 never see.
- **Lesson.** When a fix promises "no longer X", assert the positive sprite stem,
  not "not X" and not merely the sprite group. A species record without a sprite of
  its own falls through to whatever category its item already carried, so every
  assignment path keeps the old picture silently. A new recipe also joins the v0
  silhouette sweep: check `MEASURED_MAX_TRIANGLES` before choosing `n_out`. A new
  key also has substring reach: list the names it must not capture, and keep a
  generic label exact-only.
- **Regression pins.** `test_a_desert_species_assigned_to_a_tree_draws_its_own_sprite`
  (`tests/integration/test_scene3d_plants.py`),
  `test_the_arizona_false_friends_are_not_their_namesakes`
  (`tests/unit/test_plant_art.py`), and the regenerated sprite golden.
