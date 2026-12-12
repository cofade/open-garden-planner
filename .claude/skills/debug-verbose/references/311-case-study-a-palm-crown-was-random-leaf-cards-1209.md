# Case study: a palm's crown was a handful of random leaf cards (#1209)

The owner's manual test of v1.53.3: the 2D date palm is a rosette of arching pinnate
fronds, while the same plant in 3D was "a bare brown trunk with a handful of flat,
angular leaf cards". The footprint was right (15.24 m), and the 2D sprite was right.

- **Wrong theories.** The date palm was not resolving to the palm recipe (it was:
  `resolve_sprite` maps "date palm" and *Phoenix dactylifera* to
  `categories/palm`); the LOD budget was forcing a sparse crown (all three LODs used
  3-15 % of their 25k/6k/800 triangle caps); the 2D and 3D recipe tables disagreed
  (both read `recipes.CATEGORIES["palm"]`); the opening camera was the whole story
  (it is *a* story, #1223, but the crown drawn after zooming out was still cards).
- **Evidence.** Forging the date palm at its resolved 3050 cm height / 762 cm radius
  gave 720 foliage triangles at LOD0: 15 fronds x 12 leaflet pairs x 2 sides, each
  leaflet a `micro_leaves` diamond. `micro_leaves` has no leaf-direction input: it
  picks the blade's long axis at random around the outward normal, which is right for
  a canopy and wrong for a feather. There was no rachis geometry at all. The same
  builder sized the trunk with a tree's `0.028 x height x 1.4` ratio, so the 30.5 m
  palm's trunk base was 1.2 m in radius (2.4 m across). At LOD2 it was 42 cards.
- **Cause.** A pinnate frond had been approximated with a canopy leaf primitive, and
  nothing in the primitive's contract said its long axis was random. The trunk reused
  a tree ratio because the builder started as a copy of the tree's.
- **Fix.** `_pinnae_geo` builds each pinna with its own long axis (out of the rachis,
  angled toward the tip), and each frond gets a green rachis tube swept along its
  parabolic arch. A few upright spear fronds close the crown's top, so the fit keeps
  the crown at the plant's height. Counts per LOD are 30/20, 20/12, 12/7 fronds/pairs
  (4,488 / 1,668 / 632 triangles). The trunk uses a palm's own base radius
  `min(max(0.010 x height, 0.06 x radius, 1.5), 23.9) cm` (the fitted base ring
  measures 30.0 cm on this 30.5 m date palm) with fine leaf-scar rings; a saved
  `trunk_base_ratio` scales the whole trunk, so a smaller ratio thins a full-width
  palm too.
- **Lesson.** When a builder reuses a leaf primitive, state and test the primitive's
  hidden axis contract; a "leaf" is not a "pinna". A count that uses 3 % of its
  triangle budget is not budget-limited: look at the primitive and the form, not the
  cap. And a 30 m plant cannot fit a camera framed on the plan's ground; measure the
  view as well as the mesh (follow-up #1223).
- **Regression pins.**
  `tests/unit/test_plant_forge_l32.py::test_a_palm_crown_is_pinnate_feathers_not_a_few_cards`
  (>= 2,500 foliage triangles, the spread and height filled, foliage in every 15°
  sector, trunk base <= 60 cm across) and the existing palm LOD caps/ordering,
  dwarf/tall and seed-variety tests. The 3D portraits used to judge it are
  `palm_lod0/1/2.png` from the scratch forge driver (not committed).
