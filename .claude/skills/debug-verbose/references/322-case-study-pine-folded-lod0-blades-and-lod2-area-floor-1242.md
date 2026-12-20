# Case study: folded LOD0 "needles" still read as palm fronds (#1242)

On 2026-12-20 the owner manually retested the rebuilt exe from `5b5606c84` (code
`01fed8a90`, ADR-064 addendum 11) and rejected **Kiefer / Scots pine a third time** with a
close-up screenshot (`Screenshot 2026-12-20 010858.png`, 1017 x 765) showing broad flat
palm-frond-like blades inside the crown. The addendum-11 fix had passed every numeric gate,
independent 3D review round 8 (34 fresh frames) and senior review round 5, so the first
suspicion was again a stale exe or a single stray triangle.

- **Wrong theories.** The exe was not stale. The failure was not a far-LOD problem: pixel
  scale in the screenshot is ~4.2 px/cm, which decodes as **LOD0**, the finest LOD. The
  umbrella silhouette, triangle caps (24,984 / 5,984 / 784), area/surface coverage
  (>= 0.945), palette and apex-dome gates were all green, and the new test
  `test_pine_secondaries_are_slim_terminal_single_needles` passed because it measured the
  *plan* spray aspect (0.06) and the post-fit *triangle* aspect, not the rendered folded
  lobe width.
- **Evidence.** The addendum-11 contract still had:
  - LOD0 secondaries as **folded two-triangle** lobes - a 2-triangle tent ribbon, up to
    4.5 cm wide x 63 cm long;
  - LOD0 primaries as **3-lobe** folded ribbons (up to 6.4 cm wide x 2.0 m) and the leader
    as a 3-lobe folded ribbon (2.88 cm x 57.6 cm, the solid dark "spire blade");
  - flat LOD1/LOD2 triangles allowed up to 8 cm / 54 cm wide, and the legacy width-only
    LOD2 scale path only partly replaced.
  A render inspection at the owner's zoom (`renders/owner_diag/final_v1` and the earlier
  `renders/owner_diag_try2/L0_close.png`) showed the broad face-on blades in LOD0 before
  the rewrite. Geometry probes reproduced the same wide folded lobes inside the crown.
- **Root cause.** "Folded 2-triangle needle" was still a flat leaf blade; the contract
  (ADR-064 addendum 11, FR-3D-FORGE-13) treated folded LOD0 needles and 3-lobe primaries as
  acceptable while only LOD1/LOD2 were flat. At the owner's close zoom the flat triangle
  faces read as broad paddles, and the plan-level aspect check could not see a folded lobe
  or a ribbon. Separately, at LOD2 the 800-triangle cap and the >= 0.8 area floor made any
  short needle impossible: the planner needed 6k-scale needle counts or long slivers.
- **Fix (ADR-064 addendum 12).** Every pine spray at every LOD is **one slim flat
  1-triangle needle** (`lobes=1, segments=1, flat=True`, 0.62 x width root base) with
  **cylindrical needle normals**: left/right base normals lean `-1.15` / `+1.15` toward
  their own side plus `0.05 * axis`, tip normal is `lift + 0.12 * axis` (normalized), so a
  face-on triangle shades as a rounded needle with a darker rim. Primaries leave the inner
  50 % of the bough bare orange-brown wood and carry one thin green terminal shoot
  (`_PINE_PRIMARY_ROOT_S = 0.50`, `_PINE_PRIMARY_ASPECT = 0.012`). The leader is a thin
  0.5-0.8 cm flat shoot to the exact height plus a ring of 8/5/3 short needles
  (`_PINE_LEADER_TUFT`, tip fractions avoid 0.97-0.98 h). All pine LODs use a uniform
  length+width scale (`_PINE_NEEDLE_LOD` targets 1.22 / 1.60 / 1.25 x surface, aspects
  0.060 / 0.035 / 0.038) in a 16-pass pine-only fixed point; LOD2 allocation is weighted by
  sqrt(ceiling headroom), LOD2 radial reach is capped at 1.20 R and all tips stay under
  `height * min(ceiling_floor, 0.975 - 0.055 * (r/R)^2)`. Non-pine kinds keep the 5-pass
  loop and are byte-identical.
- **Measured result (6 cases x 3 LODs).** Triangles 24,984 / 5,984 / 784. LOD0 max needle
  width 0.85-1.48 cm, LOD1 <= 2.92 cm, LOD2 <= 6.93 cm (max triangle aspect 0.050 / 0.036 /
  0.029); area/surface 0.955-1.018 / 0.945-1.075 / 0.991-1.011; zero vertices in the
  0.97-0.98 h shelf; apex radius <= 0.574 / 0.594 / 0.155 R; LOD2 scales 2.077-3.886 (cap
  8.0). Spruce and juniper geometry hashes are 15/15 identical each to `04e463d66`
  (`metrics/conifer_hashes_04e463d66.json` vs `metrics/conifer_hashes_cleaned.json`).
- **Honest LOD2 limit.** With the 800-triangle cap and the >= 0.8 coverage floor, LOD2
  needles are long slivers (e.g. 6.93 cm x 264.4 cm on the 480x195 pine). At forced
  close-up they read as coarse thin slats; production LOD2 starts past
  `max(4500, 18 * height)` cm (~86 m for a 4.8 m pine), where the frame is a tiny plausible
  pine. Tried and rejected by looking at renders: 3-sided rods (straws/tubes), 3- and
  4-needle tufts (yucca rosettes), diamond / 2-tri needles (needed ~27 % larger dimensions
  for the same area), and outward/tangent/vertical thin-aspect configs (did not converge,
  hit the scale cap, or clipped ceiling/ground). Say this openly instead of overstating.
- **Lesson.** (1) A "folded needle" is still a leaf blade: make every role (secondary,
  primary, leader) one slim flat triangle with rounded shading normals at every LOD.
  (2) Judge rendered close-ups at the owner's zoom (4 px/cm), not only plan aspects,
  coverage and triangle counts; run the renders and look at them ourselves before asking
  for a retest. (3) When a species is rejected a third time, re-check *every* LOD and role,
  not the one blamed by the previous review. (4) State hardware/budget limits (LOD2 slivers
  at forced close-up) plainly and tie them to the production switch distance.
- **Regression pins.**
  `tests/unit/test_plant_forge_l32.py::test_pine_secondaries_are_slim_terminal_single_needles`
  (all roles flat 1-triangle single-lobe single-segment, `flat=True` at every LOD, bounds
  0.55-0.99, primary `root_s == 0.50`, raw aspect <= 0.07, unit cost 1 everywhere, mesh
  post-fit triangle aspect <= 0.06 and width <= 8 cm, area/surface >= 0.9, LOD2 scale
  1.5-4.5) plus the dome/apex, kind-axes, narrow-spray, dense-juniper and tall-narrow tests.
  Measured record: `metrics/pine_new_probe.json`, `renders/final_v1`, `renders/final_sweep`;
  ADR-064 addendum 12; pitfall PF-L3D-56; owner taste log 2026-12-20.
  Follow-up: the fourth owner retest rejected the remaining crown apex (bare pole plus
  flat tier spokes), and the first fix draft's LOD2 slivers read as flat boards; see case
  study 323 and ADR-064 addendum 13.
