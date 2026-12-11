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
- **Fix.** Four interleaved whorls over a 2.2-2.9 m crown boot, trunk top at about
  0.74 x height: old skirt fronds hang from the boot bottom (`elev0` -0.10..0.15,
  `bend` 1.5-1.8, arc 1.00-1.15 r), middle fronds form the widest ring, young fronds
  rise, and 8-10 spears close the top; pinnae 0.165 r long with 42/26/11 pairs per side
  at LOD0/1/2, folded at LOD0, diamonds at LOD1, serrated plumes plus a dark interior
  tuft at LOD2. The crown is recentred before the trunk, so the fit's 18 %-height collar
  cannot kink it. The shaft is a closed dark olive-brown boot in `PART_WOOD` with
  frond-base wedges. The trunk is 20-24 cm base radius, 38/20/6 rings, 5.8 % relief,
  grey-brown and finely banded. Counts are 22,152 / 5,412 / 740 triangles.
- **Lesson.** A depth/width ratio can be right while the visible mass is one layer. For a
  palm, test the *vertical tiering* and the visibility of the lower fronds, not only the
  bounding box. A "crown shaft" is a shadowed boot, not a bright green tube. Ring bands
  must be thin grooves; a 1.8 % radius zigzag is too smooth, but a 33 cm dark band is a
  different defect.
- **Regression pins.** The new
  `tests/unit/test_plant_forge_l32.py::test_palm_crown_is_layered_volume_with_short_pinnae_and_ringed_trunk`
  (deep layered volume, widest band above the low band, <= 0.18 r / 140 cm pinnae,
  kink-free ringed trunk, dark boot, budget ordering) plus the older palm crown, LOD
  caps/ordering and dwarf/tall tests. The renders that judged it are the scratch
  driver's `palm_hero_lod0/1/2.png`, `palm_low_lod0/1/2.png`, `palm_side_lod0.png` and
  `palm_top_lod0.png` (not committed).
