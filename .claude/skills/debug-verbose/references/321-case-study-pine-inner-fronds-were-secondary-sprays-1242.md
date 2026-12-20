# Case study: the pine's "inner palm fronds" were its secondary sprays (#1242)

> **Update (2026-12-20):** the LOD0 folded 2-triangle needles and the 3-lobe primaries/leader
> kept by this fix were rejected again on the rebuilt exe. See case study 322 and ADR-064
> addendum 12: every pine spray at every LOD is now one slim flat 1-triangle needle with
> cylindrical normals.

The owner manually retested the rebuilt #1242 exe (`04e463d66` / `a6427b5b8`): Fichte,
Juniper, #1231, #1238, #1243 and #1176 P1-10 were accepted, but **Kiefer / Scots pine**
was rejected again for broad palm-frond-like leaves inside the crown. Earlier rounds had
already fixed a real palm-look bug in pine primaries and the flat LOD1/LOD2 apex shelf, so
the repeat looked like a stale-exe or a single stray triangle.

- **Wrong theories.** The owner was not looking at an old build (the exe carried
  `a6427b5b8`); the umbrella silhouette, triangle caps (24,984 / 5,984 / 784),
  area/surface coverage (>= 1.08), palette and apex-dome gates were all green, and review
  rounds 5-7 had APPROVED. The fix did not lie in the leader, the primary boughs or the
  LOD selector: rendering the owner's close-up camera on CPU/offscreen
  (`review_3d_run6_artifacts/r6_targeted/pine_480x195_s303_closeup_crown_in.png`) and
  enlarging the crop showed the broad blades were **pine secondary sprays**.
- **Evidence.** Old `_CONIFER_STYLE["pine"]["secondary_aspect"]` was `0.14`, bounds were
  `0.45-0.98` along each bough, `_conifer_secondary_sprays` built `lobes = 3` until LOD2
  (`spread = 0.90` rad half-angle, `side_lo/hi = 0.52/0.95`), so every secondary was a
  3-lobe folded fan from near the trunk to the tip (raw aspect up to 0.165). At LOD2 the
  folded 1-lobe needles were width-scaled (`scale` 10-18) with fixed lengths, turning them
  into paddles 1.08-1.30 times wider than long. The old `test_conifer_sprays_stay_narrow_without_palm_blades`
  could not see this: it checked raw plan aspect (fan lobes are folded ribbons) and ran
  only LOD0/LOD1, so the contract itself (ADR-064 addendum 10, FR-3D-FORGE-13) had codified
  the palm-frond shape as truth.
- **Cause.** A conifer needle is not a 3-lobe fan. A pine's secondary sprays sit inside
  the umbrella where the owner looks at close range; 51-degree, 0.14-aspect folded fans
  with a shared root read as palm leaves regardless of per-lobe aspect. Far-LOD area
  coverage then pushed width-only scaling past the needle aspect (width > length).
- **Fix.** Pine secondaries are terminal single-lobe needles at every LOD: bounds
  0.55-0.99 (outer/terminal bough, bare orange inner twigs stay visible), style aspect
  0.06, `lobes = 1`. LOD0 keeps 2-triangle folded needles; LOD1/LOD2 use `flat=True`
  one-triangle needles with the same root base (`0.31 x W` half-width, one triangle per
  needle) so the 6k/800 budgets hold twice as many needles. LOD2 adds
  `_PINE_LOD2_LENGTH_SCALE = 2.4` to the base needle length and raises the pine LOD2
  surface target to `2.0x` (`1.6x` elsewhere): width-only scaling over longer slim needles
  then gives final width/length 0.220-0.235 mean (max 0.276) on the owner pines and
  0.983 minimum coverage / max 0.336 aspect / scale <= 4.75 over a 6-size x 4-seed sweep,
  with no width>=length needle. A follow-up sweep found slim needles pointing outward from
  inner origins still crossed `z >= 0.96 h` at 0.74-0.85 R on seed 77/303 LOD1 (the
  origin-based dome missed tips: ceiling at origin radius, not tip radius); an LOD0/1
  outward/high tip cap (trim only tips that would cross `0.94 h` beyond `0.62 R` before
  the fit stretch) brings the 60-case sweep max to 0.63 R with zero vertices in the
  0.97-0.98 h band, without touching LOD2 area or owners' configs.
- **Lesson.** (1) A green area/cap/aspect gate can codify the visual bug; judge the
  rendered owner view and raw mesh triangles, not plan fields. (2) When a species is
  rejected twice for the same look, re-open its contract (style constants and bounds),
  not just the code path that implements it. (3) Prove "untouched" with a geometry hash:
  spruce and juniper wood+foliage hashes are identical to `04e463d66` in all 8 owner/bundled
  spruce+juniper cases x 3 LODs (24 hashes; independent 24-case sweep 72/72). (4) Owner-facing checklists must name concrete views
  ("scroll close into the crown; look for broad flat blades; rotate around the tree; zoom
  out step by step"), never renderer jargon like "Near/Mid/Far-Orbit" or "LOD-Wechsel":
  the owner said the previous wording was unintelligible.
- **Regression pins.**
  `tests/unit/test_plant_forge_l32.py::test_pine_secondaries_are_slim_terminal_single_needles`
  (all LODs: `lobes == 1`, single segment, flat at LOD1/LOD2, bounds 0.55-0.99, raw aspect
  <= 0.075, LOD2 final aspect <= 0.40 and width < length, scale <= 6, triangle accounting
  matches the mesh, post-fit area/surface >= 0.9) plus the existing area/sweep, domed-pine
  and LOD2 width-cap tests. Measured record: evidence `metrics/1242_owner_retest_final.json`,
  `1242_owner_retest_head.json` / `_candidate.json`, and ADR-064 addendum 10/11; pitfall
  PF-L3D-56; owner taste log 2026-12-19.
