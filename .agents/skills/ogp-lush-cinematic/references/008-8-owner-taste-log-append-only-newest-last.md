## 8. Owner taste log (append-only, newest last)

- **2026-10-03** — chose Lush Cinematic, experience + analyze, 100 % procedural; asked for
  both a creator and an independent reviewer agent; wants "really usable, beautiful, modern".
- **2026-10-05** — signed off the L0 Beauty Board on his dedicated GPU ("images look good, day and
  night"). No open taste points: his fifteen open questions (winter leaves, moon shadows,
  path/wall widths, partial-shade truth, grade, unplanned ground, pond hue, unmodelled heights,
  golden-hour ramp, roof hue, fruit without data, small-leaved crowns, sunset framing, crispness)
  are all answered *keep as-is*. Gave **GO** on ADR-048 (Qt Quick 3D replaces Qt 3D; `QQuickView`
  host; the D3D11 leak accepted open, closing in L1.3). Owner-GPU numbers in ADR-048 entry 19.
- **2026-10-19** — accepted L1 (PR #484, v1.30.14) after the 36-step manual checklist, with no
  problems found, and kept every look decision put to them as built: the twilight fade through
  civil twilight into a moonlit night (not a hard switch at sunset), the noon horizon's lime band
  (not a haze), 4× MSAA at Low, and the flat sky and even fill light in compatibility mode;
  accepted the new view's cost over the old window (no lighter default preset); and shipped the
  default with #532 open (ADR-060 addendum D5).
- **2026-10-27** — L4 manual pass (PR #613): "all the rest works perfectly", but soil did not
  look like soil and gravel not at all like gravel (translucent strokes, dots, pebble "tents"):
  both are now their textures, opaque. Objects without a height must cast in 3D ("in 3D they are
  also displayed with some height"). The 2D house should be terracotta like its 3D roof (walls
  stay a separate sandstone). Windows either side of a centred door: yes. The fog was too
  aggressive ("I usually only ever see fog, until I zoom in"): it now follows the camera.
  Porosity of tables and frames: fine. The silent overhang clamp and the "mushroom" shed: keep.
  The detail-normal strength is still open: they asked to be shown, with walk-height views.
- **2026-10-27** — L4 second manual pass (PR #613): paths, house colours, camera and fog fine.
  Detail-normal strength 3.0 (from 1.0), chosen from walk-height views of gravel, earth and
  paving side by side. Every standing object gets a real height ("doesn't make sense that a
  parasol doesn't have a height, while a trampoline has it"): the open frames' solid 2D
  shadow is accepted.
- **2026-10-27** — L4 third manual pass (PR #613, shipped v1.34.0): "all perfect" — every
  decision above confirmed as built, with no further change requested. Detail strength 3.0's
  sky-blue gravel highlights under a low sun (#619) remain an **open** taste question, not
  settled by this pass.
- **2026-10-27** — rejected sparse, isolated example layouts: crops must fit inside
  actual soil; food-forest companions need realistic groups and cultivated beds;
  mature perennials need credible planting history. Balcony examples need planted
  troughs and believable furniture/enclosure. All examples need localized tutorial
  annotations, a northern location for solar study and useful soil demonstrations.
  These are content requirements, independent of L4's built-world mesh work.
### L4 hardening follow-up (#604, #618, #624)

Judge lawn blades against a blade-free frame of the **same High look** before
comparing presets: Low/High also differ in AO, lighting and shadow filtering.
The lawn-only upward normal fold leaves plant grass unchanged. Measured sunlit
walk ROI: mean175.236 with blades /175.387 without, added dark share0.692
percentage points (original blades added about7.38). Do not compensate for a
preset's own lighting difference by brightening lawn albedo.

The meadow spans20km in100m cells with a16km far plane; perspective shadows
follow reach to allfour plan corners plus10m, capped by fog reach with a90m
floor. The board's distant horizon rows span67/202/403/600m at default/15degree
pitch; outer18% bands are separate, adjacent-rowstep<=3luma, two-row/full/border
steps retained as diagnostics. The two viewport-border rows lack the full
postprocessing neighborhood and are excluded explicitly from the valid-row gate.
Use `--far-plan` for bench_large shadow-on/off pairs at2x/4x framing.

- **2026-10-27** - #627 manual pass of the #628 height field: "it works, but all the objects
  loose their texture when giving them height" - a lawn raised to 40 cm drew as a flat green
  slab, a soil bed as plain brown, while both are textured on the ground. A solid now carries
  the item's own canvas fill on its faces (`MeshPart.fill_texture` -> `vcPart.baseColorMap`;
  measured top-down luma std 26.0 with GRASS against 0.0 with SOLID). The look is the 2D
  picture extruded, not a new material; the frame of a raised bed and a container's soil keep
  the builders' own look, and an X-ray ghost of a raised surface is its flat colour.

- **2026-11-03** - #391 manual pass (PR #721, v1.36.0). First build: the app crashed, and "I
  don't see any difference in the sky". After the fix and the new Partly cloudy: "works perfectly
  as is". That accepts the build, but answers none of PR #721's open questions by name, so they
  are kept as built, not decided: the noon clouds' soft off-white, Partly cloudy as a sunny blue
  day on the painted sky, the hazier noon blue and the golden-hour glow, the sunset disc, the
  deck's structure. The default sky stays painted; changing it is the owner's call, and not
  before an integrated GPU is measured (#720). Lesson: a sky change must be shown where
  the sky is. "No difference" had three causes: no weather gave separate clouds, the 3D view looks
  down at about 32 degrees, and a shortcut started the old app. A checklist has to name all three.

- **L6 photo mode (4 November 2026, manual test of #390, two rounds).** The blur was invisible until a click (no depth of field without a focused point); "focus here" should keep about 60 cm sharp, not 30. After the fixes: "alles klappt". Left open, kept as built: at the strongest blur a whole-garden view of 38 m keeps only about 1 m sharp (the owner did not answer whether that needs a limit). Lesson: a control that does nothing until a second action reads as broken, so the first use must show an effect by itself; and the owner's own quality level (Ultra) is a test configuration.

- **2026-11-19 — blossom trees are a flower cloud, a little exaggerated on purpose (#974).** Asked whether a cherry at garden scale should stay "a green crown with pink along its branches" (leaf share 0.18 in bloom, the measured botanical reading) or become a pink cloud, the owner chose beauty first: "botanisch etwas überzeichnet" - a tree in bloom should simply be beautiful, and a slightly overdrawn botanical truth is accepted for it. The rule covers every plant that flowers before its leaves (cherry, plum, peach, magnolia, forsythia): their leaves out in bloom drop to starting points of 0.10 / 0.08 / 0.07 / 0.06 / 0.05 ("the look decides, not the number"), and the crown's flower cover may rise for these species only (shrubs and perennials stay at 0.10). Apple and pear flower among unfolding leaves and are judged by the 3D review, not decided (a share near 0.5, without turning them into a cherry's cloud). Unchanged: a tree leaves the cloud when its bloom ends (the ten-day ramp, leaves unfolding from `BLOOM_LEAF_UNFOLD_FROM`); height, spread, dates and the frost gate stay the plan's. The values and their measurements: reference 023.

- **2026-12-19 — #1242 manual test on frozen `a6427b5b8` / `04e463d66`.** Accepted Fichte (spruce), Juniper and the other package issues (#1231, #1238, #1243, #1176 P1-10); **rejected Kiefer / Scots pine** for broad palm-frond-like leaves inside the crown. The owner also said the previous retest checklist wording ("Near/Mid/Far-Orbit", "LOD-Wechsel") was unintelligible. Fix in progress: pine secondary sprays become terminal single-lobe needles (bounds 0.55-0.99, aspect 0.06; flat 1-triangle needles at LOD1/LOD2, LOD2 base length x2.4 and 2.0x surface target), leaving spruce/juniper geometry byte-identical. Owner retest of the rebuilt exe is pending; do not mark #1242 accepted until confirmed.
- **2026-12-19 - owner-facing #1242 retest checklist format.** The next checklist names only concrete visible observations (scroll close into the crown, look for broad flat blades, check thin needle tufts only at branch ends, inspect bare inner twigs, rotate around the tree, zoom out step by step, check winter/snow) with no unexplained renderer or LOD jargon.

- **2026-12-20 - #1242 manual retest on the rebuilt `5b5606c84` / `01fed8a90` exe.** Fichte, Juniper, #1231, #1238, #1243 and #1176 P1-10 stayed accepted; **Kiefer / Scots pine rejected a third time** for broad palm-frond-like blades inside the crown. The owner screenshot (`Screenshot 2026-12-20 010858.png`, 1017 x 765) is LOD0 at ~4.2 px/cm: the addendum-11 fix still had folded 2-triangle LOD0 needles (up to 4.5 cm x 63 cm), 3-lobe LOD0 primaries (up to 6.4 cm x 2.0 m) and a 3-lobe leader ribbon (2.88 cm x 57.6 cm). Third fix: every pine spray at every LOD is one slim flat 1-triangle needle with cylindrical normals, bare inner-half primaries with one thin terminal shoot, a thin leader shoot plus a ring of 8/5/3 needles, uniform scale solved in a 16-pass pine-only fixed point, LOD2 allocation weighted by ceiling headroom and radial reach capped at 1.20 R. Spruce/juniper hashes stay identical to `04e463d66`. LOD2 with the 800-triangle cap and >= 0.8 coverage floor is a documented long-sliver compromise that only appears past ~86 m for a 4.8 m pine. Owner retest pending; do not mark #1242 accepted until confirmed.
- **2026-12-20 - lesson from the third #1242 pine rejection.** Every gate, the coverage audit, the 3D review and the senior review passed the addendum-11 build, yet the owner still saw palm fronds at close zoom. Rule: inspect rendered close-ups at the owner's zoom (~4 px/cm) at every LOD before asking for a retest, and treat every folded ribbon ("folded needle", 3-lobe primary/leader) as a blade; a checklist offers concrete observations only (scroll close into the crown, look for broad flat blades, inspect the thin branch-end needles and bare orange twigs, rotate around the tree, zoom out step by step, check winter/snow).

- **2026-12-20 - #1242 fourth manual retest on the rebuilt `61c27b0fc` exe.** The owner wrote: "Besser, aber was die Spitze angeht, sind wir noch nicht am Ziel" and sent two shots of our tree top plus a reference photo: the crown apex still ended as a bare brown trunk pole surrounded by horizontal/drooping tier spokes, while a real pine ends in a dense, upward-growing conical/rounded point of needle-tufted shoots. Fourth fix in progress (pine only): trunk wood stops at 0.84 h (was 0.94 h); bough tiers end at 0.82 h; `_pine_envelope` keeps the broad lower umbrella and shrinks to a 0.10 R terminal ring with a rising tip contour; the needle ceiling becomes `0.992 - 0.200 (r/R)^0.92`; whorls of short ascending needle-tufted shoots (1,312 / 265 / 53 leader triangles at LOD0/1/2) cover the leader; LOD2 uses noise 0.50, an active inward floor of 0.35 R and a tip-based conical ray solve, and a pine-only pre-fit trim uniform in length+width keeps every needle inside 1.035 R. Measured across the 15-case sweep: triangles 24,984 / 5,984 / 784, trunk top 0.84 h, upper-band max radius 0.90-0.95 h down to 0.408-0.592 / 0.645-0.754 / 0.356-0.490 R (old 0.706-0.935 / 0.928-1.040 / 1.000-1.008 R), emitted width <= 1.53 / 3.05 / 8.44 cm, area/surface >= 0.911 / 0.865 / 0.949 (pinned owner cases >= 0.9 at LOD0/LOD1 and >= 0.966 at LOD2), spruce+juniper+generic-conifer hashes 54/54 identical. Owner retest pending; do not mark #1242 accepted until confirmed.
- **2026-12-20 - lesson from the fourth #1242 pine rejection.** Every needle gate, coverage floor, apex-dome check, 3D review and senior review can pass while the tree's **top termination** is still a bare pole with flat spokes: a shelf test that only checks the 0.97-0.98 h band is green while the flat shelf sits at 0.90-0.95 h and the trunk wood runs to 0.94 h. Check how the crown ends in rendered front-top, above, inside and production-distance views at every LOD and measure trunk wood top, upper-band radii and sector coverage. For area-carrying far-LOD slivers, many cohesive parallel triangles can read as a broad board even when each triangle is narrow: break the bundles with noise and an active inward floor, solve the ceiling on the tip, and trim uniformly around the root instead of tip-only clamping. Owner-facing checklists should ask to verify the top ends in a dense green conical tuft with no bare brown pole or flat horizontal spokes, alongside the earlier needle/twig and zoom checks.
