# Case study: a cactus sprite still forged a leaf rosette (#1196 follow-up)

After the sprite fix in case 309, the canvas drew a ribbed cactus and the Plant
Details card showed it, but 3D drew a mound of broad leaves. The user's manual
test: "Prickly Pear 3D sieht mir wirklich nicht wie ein Kaktus aus wie er im 2D
jetzt ist." Same record, same sprite, two different plants.

- **Wrong theories.** The assignment command again (it had just been fixed); the
  sprite cache holding the old recipe; the 2D and 3D resolvers disagreeing. None
  held: `plant_sprite(record)` named `species/cactus`, and the sink built the
  cactus *recipe*. The recipe itself still said `a="rosette"`.
- **Evidence.** `traits_for(SpriteRef("species", "cactus")).archetype` was
  `"rosette"`. `traits3d._build_traits` copied `archetype = str(recipe["a"])`
  and `forge_plant` dispatches on that string; only
  `scripts/generate_plant_sprites.py` read the recipe's `barrel=True`, to draw
  the 2D disc. The "2D-only shape" comment in `recipes.py` was true of the
  generator and false of the product: both renderers resolve the same recipe.
- **Cause.** The 3D form was bound to the sprite's *archetype letter*, which
  describes the top-down leaf layout, not to the form the art actually has. A
  flag that changes the shape (not merely its colours) has two consumers.
- **Fix.** A barrel recipe promotes `Traits3D.archetype` to `"cactus"` (the 2D
  letter stays `"rosette"` for the sprite generator), and
  `core/plant_forge/cactus.py` builds it: a ribbed body from the recipe's
  `n_out`, a barrel or a column by height ÷ spread, opposite arm pairs (a lone
  arm makes the fit's bounding box lopsided and its `REACH_MAX` clamp shrinks the
  plant), areole discs and spines, no leaf rosette and no seasonal claim.
  `plant_forge` registers the form; `cactus` is the 14th forge form beside the
  13 recipe archetypes, and the L3.3 herbaceous sweep no longer counts the
  cactus as a rosette.
- **Lesson.** A recipe's `a` is the 2D layout, not a 3D model. When a flag
  changes an object's *form*, find every consumer of that recipe and give each
  renderer its own explicit form; then pin the 3D traits of the sprite, not only
  the sprite's name. A comment that says "2D-only" is a claim to test.
- **Regression pins.** `tests/unit/test_plant_forge_cactus.py` (traits, plan,
  dimensional truth at 3 sizes, LOD counts, ribs, no season, seed variety), the
  forged-part assertion in
  `test_a_desert_species_assigned_to_a_tree_draws_its_own_sprite`
  (`tests/integration/test_scene3d_plants.py`), and the search-to-canvas 3D
  block in `tests/integration/test_arizona_prickly_pear.py`.
