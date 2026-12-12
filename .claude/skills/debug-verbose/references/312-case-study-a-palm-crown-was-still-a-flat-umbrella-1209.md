# Case study: a palm crown was still a flat umbrella (#1209 manual test)

The first #1209 fix replaced the random leaf cards with pinnate fronds, but the owner's
manual test still rejected the palm: the crown was a flat fan, the crown shaft was a
bright green open cup, and the trunk was a smooth orange pole. Every targeted test was
green and the crown's depth/width measured 0.50.

- **Wrong theories.** The pinnae were still too long and broad (the first fix had 0.34 r
  cards; the second pass cut them to 0.114 r and the crown still looked flat, so length
  alone was not the cause); the crown was too shallow (0.25 x height is a plausible depth
  for a 15.24 m spread); the trunk ratio was still a tree's (the second pass's fitted base
  was already 19.6 cm); the LOD budget was forcing a sparse crown (the second pass used
  18,368 of 25,000 triangles). All of those were true of the *previous* bug, not this one.
- **Evidence.** The first fix's low/hero views showed an open-ended bright-green
  "crown shaft" and a smooth orange trunk with 26 barely visible rings. The second pass
  removed the cup and cut the pinnae to 0.114 r, yet the measured crown still had every
  frond within about 1 m of the same attachment height; the old fronds' tips sat inside
  the middle fronds' silhouette, so the visible mass was one shallow layer (max depth
  6.2 m, but the crown read flat). Its first trunk bands were 33 cm dark stripes, a
  candy cane; the 38-ring grey-brown version that followed was good. A green
  spear/tuft at the centre also read as a cup from below until the boot and spear mass
  were reshaped.
- **Cause.** A palm crown was still modelled as a rosette: the first fix changed the
  frond primitive but kept one attachment height. A rosette of feathers is a flat fan no
  matter how good each feather is. The crown shaft, the trunk's ring contrast and the
  centre tuft were separate modelling choices that survived the first fix.
- **Fix.** Four interleaved whorls over a crown boot (2.2-2.9 m and 0.43 x height crown
  depth on the tested 25-30.5 m Date Palms; under automatic placement capped at 95.2 cm
  raw on the narrow 3050 / 183 cm Mexican Fan Palm, while a custom 0.85 `trunk_share`
  grows it to 329.4 cm), trunk top at about 0.74 x height for the bundled `trunk_share`
  (0.62) with custom `trunk_share` overrides honoured directly before fitting and frond
  heights clamped above raw ground so low custom shares keep the trunk at `z = 0`: old
  skirt fronds hang from the boot bottom (`elev0` -0.10..0.15, `bend` 1.5-1.8, arc
  1.00-1.15 r), middle fronds form the widest ring, young fronds rise, and upright spears
  close the top (48+9 / 32+7 / 14+3 main+spear fronds at LOD0/1/2); pinnae 0.165 r raw
  with 42/26/11 pairs per side, shared per-node dorsal normals (`node_up`, averaged from
  adjacent segment `tangent x side` normals) assigned uniformly per rachis ring and
  interpolated onto each pinna root at its `s` so `foliage.vert`'s normal-aligned flutter
  moves adjacent stem segments and leaflet roots together with their joint centres at
  zero separation (a bent joint's own rim vertices can differ by about 1 cm at rest at
  LOD2) and without inflating/inverting the thin stems (~1 Hz blink), folded at LOD0,
  diamonds at LOD1, serrated plumes plus a 32-blade dark interior tuft at LOD2 (emitted
  LOD2 tuft roots anchored inside the emitted boot's inscribed radius). The crown is
  recentred before the trunk, so the fit's 18 %-height collar cannot kink it. The shaft
  is a dark olive-brown boot in `PART_WOOD` capped at both top and bottom with
  frond-base wedges. The trunk uses the bundled `BARK_SHINGLE`
  grey-brown recipe (custom `bark_color` and `bark_shade` drive both ring bands directly),
  20-24 cm base radius on the tested Date Palms, 38/20/6 rings and 5.8 % relief; the 2D
  caster path `crown_shadow_shell` is unchanged. Counts are 22,160 / 5,310 / 744 triangles.
  Follow-up: the LOD1 tuft was removed after the second owner test (#1225) because at
  30-60 m it read as a coarse second crown; LOD2 keeps its 32-blade fill.
- **Lesson.** A depth/width ratio can be right while the visible mass is one layer. For a
  palm, test the *vertical tiering* and the visibility of the lower fronds, not only the
  bounding box. A "crown shaft" is a shadowed boot capped at both ends, not an open tube.
  Ring bands must be thin grooves; a 1.8 % radius zigzag is too smooth, but a 33 cm dark
  band is a different defect. Thin tubes placed in `PART_FOLIAGE` must not carry radial
  normals: `foliage.vert` displaces vertices along `NORMAL`, which inflates and turns a
  thin radial tube inside-out under `NoCulling` two-sided lighting at flutter frequency;
  adjacent segment rings must also share the node normal so joints do not pull apart.
- **Regression pins.** The new
  `tests/unit/test_plant_forge_l32.py::test_palm_crown_is_layered_volume_with_short_pinnae_and_ringed_trunk`
  (deep layered volume, widest band above low band, uniform per-ring dorsal rachis and
  upward pinna normals, <= 0.18 r / 140 cm pinnae, kink-free trunk centreline signed slope,
  closed boot bottom cap, emitted LOD2 tuft roots inside the emitted boot, budget ordering),
  `test_palm_custom_bark_color_and_shade_drive_trunk_color`,
  `test_palm_custom_trunk_share_moves_crown_and_trunk_top`,
  `test_palm_low_custom_trunk_share_keeps_trunk_grounded`,
  `test_palm_rachis_joints_and_pinna_roots_share_wind_flutter_normals`, plus the older palm crown, LOD
  caps/ordering and dwarf/tall tests. The renders that judged it are the scratch driver's
  `palm_hero_lod0/1/2.png`, `palm_low_lod0/1/2.png`, `palm_side_lod0.png`,
  `palm_top_lod0.png` and wind-time sequences (not committed).
