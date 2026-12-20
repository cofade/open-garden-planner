# Case study: pine apex was a bare pole with flat spokes, then LOD2 slivers read as boards (#1242)

On 2026-12-20 the owner manually retested the rebuilt exe from `61c27b0fc` (the
addendum-12 single-triangle-needle pine) and wrote: "Besser, aber was die Spitze angeht,
sind wir noch nicht am Ziel" with two screenshots of our tree top and a reference photo of
a real pine. The needles and body had improved; the rejection was the **crown apex**:
our tree ended as a bare brown trunk pole surrounded by horizontal/drooping tier spokes,
while the reference pine closes in a dense, upward-growing conical/rounded point of
needle-tufted shoots. Every needle-width, coverage, palette, triangle-cap, apex-dome,
3D-review and senior-review gate was green.

- **Wrong theories.** The exe was not stale and the pine mesh was not missing needles.
  The side silhouette looked like a pine umbrella and `test_pine_apex_stays_inside_a_radial_dome_at_every_lod`
  passed, so it was tempting to call the apex fine. Measuring the actual tree in the
  build showed the opposite: pine trunk wood still ran to **0.94 h**; the upper bough
  envelope kept 70 % reach almost to the top; upper bough tips followed a near-flat cap;
  and the leader was only a thin central shoot plus an **8 / 5 / 3 needle ring** (9 / 6 / 4
  triangles at LOD0/1/2), leaving the stem exposed through the top. After the first fix
  draft the LOD0/LOD1 apex looked right, but LOD2 production/close renders still showed
  broad flat **board/slab swaths** crossing the crown center even though every individual
  triangle was <= 4.60 cm wide - the next wrong theory was "the triangles are narrow, so
  it must be the renderer".
- **Evidence.** Comparing old vs new measurements (`renders/owner_diag`, `renders/retest4_b`,
  `metrics/retest4_old_metrics.json`):
  - old 0.90-0.95 h band max radius: LOD0 0.706-0.935 R, LOD1 0.928-1.040 R,
    LOD2 1.000-1.008 R; above 0.95 h: LOD0 0.191-0.673 R, LOD1 0.355-0.570 R,
    LOD2 0.930-1.004 R (a wide flat shelf);
  - old foliage vertex counts in the 0.97-0.98 h shelf still 0, so the old "no flat shelf"
    assertion was green while the crown top was genuinely flat/wide below 0.97 h;
  - old LOD2 production crop (`renders/retest4_b/P320_L2_mid2500_crop.png`) clearly showed
    2-3 overlapping broad-looking boards crossing the center; role isolation
    (`renders/owner_diag/L2_role_*.png`) and measurement showed the sources were the
    **secondary** slivers, whose strong `inward` bias (`1.00 * r_frac0`) and low noise
    (`0.14`) turned many long triangles into cohesive parallel sheets;
  - old LOD0/LOD1 close-ups showed the brown vertical stem visible right through the
    middle of the top whorls.
- **Root cause.** The crown-top contract itself (ADR-064 addendum 12 / FR-3D-FORGE-13 /
  section 8.29.11) only constrained needle widths, area, side silhouette and a 0.96 h
  apex radius; it never required the **termination** to be a conical tuft or the trunk to
  stop below it. A thin shoot plus a small flat ring at 0.94-0.99 h, over boughs whose
  envelope/ceiling stayed wide until the last tier, satisfies the old numeric gates and
  still renders as a pole with flat spokes. At LOD2, limiting a long sliver by its
  **root** radius and using a near-flat radial cap let upper-tier needles shoot sideways
  across the crown, and coherent parallel axes made overlapping thin slivers read as a
  flat board even though no single triangle was wide.
- **Fix (ADR-064 addendum 13, pine path only).**
  - `_pine_envelope`: broad lower/middle umbrella (peak 1.0 R at 38 % of bough span)
    shrinking smoothly to a 0.10 R terminal ring; bough tiers end at `_PINE_BOUGH_TOP =
    0.820` (was 0.95) and tips follow the rising contour `0.585 + 0.330 * frac^0.85`
    (+-0.015, clamped 0.50-0.925 h).
  - Trunk wood stops at `_PINE_TRUNK_TOP = 0.840` (was 0.94 h), taper 0.88 (was 0.82).
  - Rounded-conical needle ceiling `z <= height * (0.992 - 0.200 * (r/R)^0.92)`
    (`_PINE_CEILING_BASE/_DROP/_POWER`), replacing the near-flat
    `min(ceiling_floor, 0.975 - 0.055 (r/R)^2)`. LOD0/LOD1 apply it by root radius;
    LOD2 solves it on the needle tip with `_pine_cone_tip_limit` (24 samples + 16
    bisection steps within 1.20 R radial reach).
  - `_PINE_LEADER_WHORLS`: central leader shoot to exact height plus whorls of short
    ascending terminal shoots densely fanned with single-triangle needles (LOD0 5 whorls,
    1,285 needles + 27 shoot triangles = 1,312 leader triangles; LOD1 250 + 15 = 265;
    LOD2 45 + 8 = 53; shoot tips <= 0.985 h, needles <= 0.993 h, only the central tip
    reaches `height_cm`).
  - LOD1 `up_knee 0.75`, `up_drop 0.15` (never a droop). LOD2 `lod_scale 5.50`,
    `aspect 0.046`, `target_area 1.35`, `up 0.50`, `up_knee 0.70`, `up_drop 0.50`,
    `inward 2.50`, radial bias floor `max(r_frac0, 0.35)`, `noise 0.50`, `z_floor -0.20`:
    the noise + inward floor + tip cone broke the coherent parallel sliver bundles.
  - `_trim_pine_sprays_to_fit`: exact pre-fit bbox/collar check; any pine needle vertex
    beyond `_PINE_FIT_REACH_MARGIN = 1.035` half-spans is pulled in by shortening the
    whole needle uniformly in length and width around its root, preserving raw aspect
    instead of letting the 1.04 R global clamp fatten a lone tip.
- **Measured result (15-case sweep x 3 LODs, `metrics/retest4_final_metrics.json` vs
  `retest4_old_metrics.json`).** Triangles 24,984 / 5,984 / 784. New upper-band max
  radius: 0.90-0.95 h -> LOD0 0.408-0.592 R, LOD1 0.645-0.754 R, LOD2 0.356-0.490 R;
  above 0.95 h -> 0.270-0.465 / 0.439-0.590 / 0.254-0.440 R. Apex (>= 0.96 h) <= 0.413 /
  0.541 / 0.401 R, exactly one top vertex inside 0.25 R, trunk top 0.840 h, every one of
  twelve azimuth sectors filled above 0.88 h (pinned apex-test case sector minima 30-132 /
  31-70 / 10-12 vertices). Emitted needle width <= 1.53 / 3.05 / 8.44 cm (pinned cases <= 7.77 cm
  at LOD2), emitted aspect <= 0.052 / 0.040 / 0.037. Area/surface 0.911-1.085 /
  0.865-1.160 / 0.949-1.041, with all four pinned owner cases >= 0.9 at LOD0/LOD1 and
  >= 0.966 at LOD2; the general 0.8 floor holds everywhere. Spruce, juniper and generic
  conifer hashes match the old build 54/54 (18/18 each, 6 cases x 3 LODs,
  `metrics/retest4_hashes_{new,old}.json`). Rendered and inspected ourselves:
  `renders/retest4_h` (LOD0/1/2 close/top/inside, LOD2 production 6000 crop) and
  `renders/retest4_i` (LOD0 eye-level/top close/whole, LOD1 full, LOD2 2500/4500 crops);
  the far LOD no longer shows broad slab swaths.
- **Honest LOD2 limit.** At forced close-up the 800-triangle far LOD is still a dense
  spiky tuft of long single-triangle slivers (up to 8.44 cm wide x ~3.4 m on tall
  877x127); at its production distance (LOD1 reach `max(4500, 18 * height)` cm) it reads
  as a rounded conifer crown cleanly. LOD1 sweep coverage low is 0.865 on tall-narrow
  877x127 s1024, above the 0.8 general floor. Do not claim LOD2 is a close-up look.
- **Lesson.** (1) A crown contract must define how the tree **ends**, not only how wide
  its needles are: check trunk wood top, upper-band radii and sector coverage, and compare
  the rendered top with the reference growth habit. (2) A green shelf/apex test can pass
  while the visible flat shelf sits in the band just below it - measure the bands where
  the owner actually sees the defect. (3) For far-LOD area-carrying slivers, coherent
  parallel overlap can read as a broad board even when every triangle is narrow: break
  the bundles (noise, tangential fan, inward floor) and solve the ceiling on the tip, not
  just the root. (4) A global radial clamp can turn a slim needle into a fat shard;
  pre-trim uniformly around the root instead. (5) Inspect our own rendered close-ups and
  production-distance crops at every LOD before asking for a retest.
- **Regression pins.**
  `tests/unit/test_plant_forge_l32.py::test_pine_apex_is_a_dense_conical_tuft_above_a_shortened_trunk`
  (trunk top <= 0.86 h, 0.90-0.95 h band <= 0.78 R, above 0.95 h <= 0.62 R, twelve-sector
  coverage >= 8/20 vertices above 0.88 h, one top vertex <= 0.25 R, apex <= 0.72 R) and
  `test_pine_secondaries_are_slim_terminal_single_needles` (single-triangle needles every
  role/LOD, raw aspect <= 0.07, emitted aspect <= 0.06 / width <= 8 cm, area/surface >= 0.9
  for its four cases, LOD2 scale 1.5-4.5, 379 tests in `test_plant_forge_l32.py` pass).
  Measured record: `metrics/retest4_{final,old}_metrics.json`,
  `metrics/retest4_hashes_{new,old}.json`, `renders/retest4_h`, `renders/retest4_i`,
  `renders/retest4_b` (old LOD2 boards); ADR-064 addendum 13; pitfall PF-L3D-57; owner
  taste log 2026-12-20; fresh independent 3D review round 10 and senior review will be
  recorded in `pkg-1229-evidence`.
