---
id: ADR-058
title: "The suite runs in parallel, and the timing tests do not"
status: "Accepted."
refs: ["#509"]
legacy_anchor: adr-058-the-suite-runs-in-parallel-and-the-timing-tests-do-not-issue-509
---

# ADR-058: The suite runs in parallel, and the timing tests do not

**Status:** Accepted.

**Context.** The full battery took 912.6 s serially on the development box and gated every
iteration between a change and the owner's hands-on pass. Three candidate causes were
separated by measurement, and only one of them is a scheduling problem.

The suite was **highly concentrated**: the median test took 0.030 s against a mean of
0.339 s (11.3×), and ten files of 228 held 57 % of measured call time. But the naive
reading of that table — "these files are slow" — was **wrong**. `test_iconography_3c.py`
alone runs 36 tests in 2.14 s; the same file immediately after
`tests/ui/test_main_window.py` takes 447 s, with individual theme tests at 60–66 s.
Probing `QApplication` directly: a clean process holds **0** widgets and one
`apply_theme()` round-trip costs **1.3 ms**; after `test_main_window.py` it holds
**38 271** widgets and **1 580** top-level widgets, **0 % of them visible**, and the
round-trip costs **22 478 ms**.

So the expensive tests were **victims**. Thirty apps leaked their widget graphs because
`qtbot.addWidget` *closes* a widget and closing is not deleting, and `apply_theme()`
walks `app.allWidgets()` on every call. Fixing the leak — one autouse fixture that
closes and `deleteLater()`s every top-level widget per test — took the serial suite from
912.6 s to **673.6 s** and flattened the distribution (slowest-50 share 50.9 % → 37.9 %;
mean/median 11.3× → 6.8×). It changes no product code and removes no test.

**One measurement detail worth stating, because the two halves of that pair come from
different runs.** The *before* figures are from the recorded serial run at `132f6715`; the
*after* figures are from the serial full-suite run immediately after the leak fix. They are
**not** comparable with a parallel run of the same tree, which measures 32.2 % and 20.7×
on the identical code: per-test call time inflates when tests contend, so one suite reads
620.6 s of call time serially and 1 700 s under `-n auto`. The distribution's shape is a
signal; its sum is a statement about the scheduler.
`docs/11-risks-and-technical-debt/audits/2026-10/test-suite-latency-2026-10.md` holds both runs and that
caveat.

**Decision.** `addopts` carries `-n auto --dist worksteal -m 'not perf'`, and
`pytest-xdist>=3.8.0` joins the `dev` extra.

Measured on the fixed tree, all four modes genuinely parallel:

| Mode | Wall clock |
|---|---|
| **`-n 8 --dist worksteal`** | **156.2 s** |
| `-n 8 --dist loadfile` | 186.3 s |
| `-n 8 --dist load` | 250.2 s |
| `-n 4 --dist worksteal` | 245.2 s |

**`worksteal` is chosen because it splits at test level**, so no single slow file
becomes one worker's floor. That distinction was only measurable *after* the leak fix:
before it, `test_iconography_3c.py` at 96.7 s was the binding constraint and
`loadfile`'s whole-file granularity looked essential. Its advantage over `loadfile` is
the general one — a suite that grows a slow file should not silently lose a worker.

**Alternatives rejected.**

- **Not parallelising, and only documenting an inner loop.** `pytest tests/unit` is
  192.6 s against 673.6 s for everything, so this captures a large part of the win with
  no new dependency. It does not help the case the owner actually described — running
  *everything* before testing by hand — and a convention nobody is forced to follow is
  the failure mode this repository has already paid for twice.
- **`@pytest.mark.xdist_group` + `--dist loadgroup` to keep the colliding tests
  together.** It works, and it was rejected for three reasons: the `--dist` modes are
  mutually exclusive, so `loadgroup` *replaces* `loadfile` rather than combining with it;
  the protection `loadfile` was originally chosen for turns out to be worth under 4.6 s
  (the three files with module-scoped fixtures do not reach the slowest-30 list); and
  grouping schedules around the symptom. The actual collision was a test writing into the
  git working tree, and that hazard also applied to two concurrently launched pytest
  processes — the 2026-08-17 §11.4 incident that made `TEST_APPLICATION` per-PID in the
  first place.
- **Fixing the leak in the 51 files that build an app.** Correct, and it is the reason the
  chokepoint exists: one place cannot be forgotten, and a 51-file diff would put the fix
  behind review of every unrelated line.

**The timing tests are excluded deliberately, and this is a scheduling principle rather
than a convenience.** Two tests were observed failing intermittently when they share a
runner with the parallel workers — the NFR repaint budget and the map-picker close bound among them — and
§11.4's #354 entry already holds that a performance test must protect a *sustained*
regression statistically rather than assert that one shared runner owns a quiet CPU. A
single-step gate here would have been a gate that cries wolf.

The marker means **wall-clock sensitive, not "lives in `tests/perf/`"**, and that
distinction is the load-bearing part of the decision. Seven of the 14 marked tests live
outside `tests/perf/`, which is why the runner command is
`pytest tests/ -m perf -n 0` and not a directory. All three details of that command are
load-bearing; the `-n 0` is easy to omit precisely because the command looks complete
without it. Two errors in this ADR were caught by review and are recorded because
they are the natural mistakes: an earlier version justified the marker by naming
`tests/integration/test_tasks.py`, which carries **no marker** and so is not covered by
the flag at all. Its hazard was real — two schedulers call `_check_overdue_tasks` — but it
is a shared-*state* defect and was fixed by isolating the arm, not by scheduling around it.

**Consequences (limitations, stated).**

- **`-n auto` in `addopts` makes a *small* targeted run slower**, because worker start-up
  dominates: one 11-test file measured 2.85 s serial against 5.48 s under `-n auto`.
  `-n 0` is the escape hatch. The trade is asymmetric and deliberate — 517 s saved on a
  full run against 2.6 s added to a small one — but it is a real cost and is the first
  thing to revisit if the inner loop starts using single-file runs heavily.
- **`pytest tests/` now deselects the perf tests**, so they must be invoked explicitly as
  `pytest tests/ -m perf -n 0` — three details, all load-bearing. It is `tests/`, because a directory-only form (`pytest tests/perf -m perf`)
  runs 7 of the 14 and **silently passes**, which is the worst failure mode available to a
  gate that exists to catch slow drift. It needs `-m perf`, or the `-m 'not perf'` in
  `addopts` wins and nothing is collected. It needs `-n 0`, because running the timing
  tests across workers is the thing the split exists to prevent.
  CI does this as its own step, so nothing stops being verified.
  `tests/unit/test_perf_marker_guard.py` fails the build if a wall-clock assertion is added
  without the marker, so this list cannot silently go stale — an audit written in prose had
  already been wrong twice by the time the third review found the two `TestPerf` classes.
- **A crashed worker is not a clean abort.** The 180 s `pytest-timeout` guard stays — #448
  and the 2026-08-17 stall both earn it — but on Windows it currently dumps stacks and
  aborts the run. Under xdist a timeout kills one worker, which is restarted, and the run
  continues: **a hang now presents as a crashed worker rather than as a failure.**
- **A parallel run's first visible failure mode is coverage, not tests.**
  `quality/coverage-floors.json` holds exact `covered * 100 // statements` integers per
  package plus a per-file floor, so losing a single line fails that job — and since
  `Coverage` is not a required check, that red would sit there unblocking merges while
  looking authoritative.
- **Coverage tracing and the perf tests are not in conflict; an earlier draft of this ADR
  said they were, and was wrong.** It claimed the repaint budget "fails under coverage
  tracing at 20.29 ms against a 16.70 ms budget" and concluded the `Coverage` job had
  "always been measuring something it cannot gate". Both steps fail. The 20.29 ms figure
  is a **local** measurement against the **local** budget:
  `tests/perf/test_nfr_budgets.py:56-57` reads
  `_IS_CI = os.environ.get("CI") == "true" or ... GITHUB_ACTIONS` and
  `FRAME_BUDGET_MS = 50.0 if _IS_CI else 16.7`, so on CI the budget is **50 ms** and the
  test passes under tracing. Verified both ways on one machine, same file, same
  `--cov`: `CI=true` → 6 passed; `CI` unset → 1 failed. And `gh run view 39076508170`
  (CI, master `412f01bd`) records the `Coverage` job **succeeded**, 8565 passed.
  The lesson is this ADR's own first rule about instruments: a measurement taken against
  one configuration does not describe another, and "locally it fails here" became "it has
  always been broken there" without anyone running the second half.
- **What #509 does to that job: two steps, and they are one decision.** The job now runs
  `pytest tests/ -m 'not perf'` with `-n auto`, and then a **second, serial** step runs the
  14 perf tests with `-n 0 --cov-append`. The parallel step **keeps** the `-m 'not perf'`
  filter. The deselect and the append are one decision:
  **step 1 alone is `agent_api` 2012 of 2195 with the gate exiting 1; step 1 plus the append
  is 2026 of 2195 with `regressions: []`**, a delta of exactly the fourteen `stop()`
  escalation lines. Drop the append and the job goes red on `agent_api`; drop the deselect
  and the append becomes redundant while three zero-slack budgets (map-picker close < 0.5 s,
  point-snapper mean < 16 ms, spatial-index medians < 200 ms / < 1 ms) run beside workers on
  a 4-vCPU runner. `-n auto` is 4 workers there and 20 on the dev box; the "eight" this ADR
  quotes elsewhere is the measurement harness, which matches neither.

**Evidence.** `scripts/measure_test_suite_latency.py` reproduces the concentration table
from a recorded `--durations` report (11 unit tests pin its arithmetic against a
hand-computable fixture, including the ways it could report a confident wrong number);
`docs/11-risks-and-technical-debt/audits/2026-10/test-suite-latency-2026-10.md` holds the full baseline,
the per-layer and per-file tables, the widget-leak measurement and the corrections to
issue #509's stated facts. The CI `Test` job uploads its `--durations=0` report as the
`test-durations-linux` artifact.

## ADR-058 addendum: scoped timing functions and attribute carriers (#528, PR #556)

The guard follows duration attributes into local support modules. Attribute ownership
alone did not fix the original same-module collision: the first implementation still
indexed functions and propagated calls by bare name. A tagged AST probe printed
`clock closure: ['bake', 'test_session']` for a test that called only the ordinary baker
and asserted a tile-count bound. A separate-module equality assertion could not expose it.

Both closures now use a cached lexical index whose keys preserve the class and enclosing
functions within each module. Calls resolve through lexical names, `self`/`cls`, explicit
classes and locally constructed or annotated instances; unresolved receivers never fall
back to another class's method name. Imported helper functions, dynamic receivers, instance
aliases and inherited methods remain outside this static analysis. Attribute ownership
retains its module/class/attribute identity. Regressions cover both class orders, duplicate
test/helper names, both call-graph closures and the real ground-bake AST with `TimedBaker`
restored inline. The G3 marker remains required; ordinary session count bounds stay on the
parallel runner. No application runtime, dependency or file-format change.

## ADR-058 addendum: the coverage floor blocks, and the perf pin is mutation-verified (#512–#516, 19 October 2026)

**Decision 1 — a coverage-floor regression blocks a merge (#514).** `Coverage` joins the
required checks; it is **not** folded into `Test`. The floor step already computes a
deterministic result (executed lines, not wall clock) and the job already runs on every push
in parallel with `Test` — it has no `needs:` on it, so promotion adds no wall clock to the
critical path and no runner-minutes. What changes is only whether the existing verdict is
enforced. The `agent_api` floor's margin is **six lines** (2026 covered of 2195 against
92% of 2195 = 2020), so an advisory red is precisely the signal that erodes silently. The
local inner loop never runs `--cov`; CI is the only place the floor is computed, and a sole
detector that cannot fail a merge is a measurement, not a gate. **Rejected:** folding
`Coverage` into `Test` — it re-serializes the suite into the required job, re-paying the
runner-minutes #509 removed, and blurs the check's identity. The floor gate also **fails
closed**: `check_coverage_floors.main` returns 2 when the XML is missing, malformed or does
not resolve into `src/open_garden_planner` (pinned by
`tests/unit/test_ci_quality_gates.py`), so the step's `if: always()` cannot report a pass
without a measurement. Mechanics: `quality/master-protection.json` gains `Coverage`, the job
display name is pinned as the protection context, and the owner applies the live payload and
confirms `scripts/check_branch_protection.py`. Until that application the verifier is
deliberately red.

**Decision 2 — the perf pin evaluates the command that gates the step (#513).** A `run:`
script may hold several commands, and the one whose exit status is the step's is the **last**.
The pin now identifies the command that selects the `perf` marker and requires it to be that
last command and to actually invoke pytest (a `pytest` head, or `python -m pytest`). This
closes, in one rule, the echo-smuggle, a here-doc body plus its executor, a delegating script
(`bash scripts/ci_perf.sh …`), and a trailing `|| true`/pipe. It also refuses collect-only
flags — directly or inside an `-o addopts=` value — and `PYTEST_ADDOPTS` on the step or job.
The rules are deliberately few: this matcher's history is five defects in one commit, so the
remaining shapes (`-k`/`--deselect` inside an override, a control operator embedded mid-token,
zero-combination matrices, `concurrency` cancellation) are re-listed as measured-open in the
pin rather than guessed at.

**Evidence — the pin is now re-runnable, not asserted (#512).** `scripts/replay_gate_mutations.py`
commits the harness that #509's review had to write in a scratch directory: sixteen
perturbations of `ci.yml`, each applied through a temp file, YAML-validated **structurally**
(an edit that YAML reads as something else is reported as an invalid mutation, never as an
honest "not caught"), replayed against the pin, and restored by **copy** with a byte-identity
assertion after every iteration. Fourteen must be caught and two must pass (a diamond in the
`needs` graph, and a comment that changes no configuration) — the passing controls are what
distinguish a working pin from one that fails everything. Run it after touching the matcher.

## ADR-042 addendum: a detail tile per texture, 2 px per cm (issue #785, 9 November 2026)

**Context.** A fill texture is a 256-px tile spanning 2.56 m: 1 texture pixel per
centimetre, the forge's contract. Above 100 % zoom — the balcony and raised-bed
examples open at 291 % and 340 % — and in a 300-dpi export that tile is enlarged
by the painter, and the fills are soft beside vector outlines. #785 makes every
bitmap follow the painter's resolution (§8.9.14); a sprite is a vector and can
be rasterised at any level, a texture has only the pixels it ships.

**Decision.** Each texture ships a second tile, `resources/textures/x2/<name>.png`:
**the generator's own 512-px canvas before the box downsample that makes the
256-px tile.** No recipe changes and no recipe knows about it; the 256-px tile
is, by construction, its 2 × 2 box average, and stays byte-for-byte what it was.
`core.fill_patterns.brush_for_painter` uses the detail tile when the painter
shows more than 1 px per cm, under a brush transform scaled by one half, and the
256-px tile otherwise — at 100 % zoom and below a fill is painted exactly as
before. The detail tile is tinted with the 256-px tile's mean luminance, so the
two levels are one picture.

**Alternatives, with what was measured.**

| Option | Sharpness above 100 % | Bytes | Why (not) |
|---|---|---|---|
| Keep 256 px, smooth filtering (status quo) | texture pixel = zoom px; gradient energy 1.0 | 0 | this IS the defect |
| **512-px detail tile from the painter's canvas (chosen)** | gradient energy x1.4-3.0 (median 1.6; water and stone, smooth by design, 1.15); a texture pixel is sharp to 200 % | **+5.17 MB** (24 files; the 256-px set is 1.70 MB) | zero recipe risk, same pixel gate, same seams |
| 1024-px tile (4 px per cm) | sharp to 400 % | about +15-18 MB (extrapolated, not built) and 4 MB per tinted tile in memory | the recipes are not supersample-independent: `fine_grain` draws `(C/2)^2` random numbers, so another supersample factor shifts every later draw and changes the picture; needs a recipe audit and an owner sign-off of 24 new looks |
| Sharpen an enlarged tile at run time | edges crisper, no new detail | 0 | invents halos; "sharp but wrong" |
| Coarser tiles (box averages) below 100 % | n/a - zoomed out | 0 | built and measured: removes moire (rms against the area average 12.3 -> 5.5 at 30 %) but lowers the contrast a texture reads by (luminance spread at 10 % 18.1 -> 6.5, under the #503 guard's floor of 8). A change of look at the owner's working zoom, left out: `raster_resolution.MIN_LEVEL` |

**Consequences.** Fills are twice as fine, not unboundedly fine: at 1000 % a
texture pixel still covers 5 screen pixels, where a sprite is exact. The 24
detail tiles are generated, gated (`--check`, `TestDetailTiles`, tileability)
and recorded in `PROVENANCE.md` like the tiles they come from. The 3D ground bake
keeps the 256-px tile (its grid is 1 px per cm at most). The SVG export records
the plan in 1/300-inch units (ADR-076), so above 1 unit per cm it embeds the
detail tile, as a 300-dpi PNG does. Tinted detail tiles are cached per
(pattern, colour) within 48 MB.

## ADR-042 addendum: the runtime tint becomes a luminance map (issue #502, 16 October 2026)

The forge's tint-readability band was written for a tint that could not do the job.
`_tint_texture` drew the texture and overlaid the user's colour at **80/255 (31 %)**;
over the brown roof-tile texture a light-green fill measured `#ca6846` -> `#b8925d` —
still brown, i.e. the "standard roof tile colour" the owner reported after setting a
green fill. Raising the overlay enough to read (160/255) flattened the low-contrast
materials (SAND luminance std 1.62 against the 2.0 floor), so overlay strength was the
wrong knob: a constant wash cannot recolour a saturated texture without destroying its
contrast.

**Decision.** `_tint_texture` now maps luminance: every pixel becomes the user's colour
scaled by the texture's **relative** luminance (`pixel_luminance / mean_luminance`).
Hue comes wholly from the user's colour, brightness is preserved on average, and the
result's coefficient of variation equals the texture's — the recolour is *provably*
non-flattening rather than tuned not to flatten. The colour's alpha still sets the
fill's opacity.

**Consequences.** Every textured fill in every plan changes appearance — the owner's
manual sign-off is the gate (`ogp-asset-forge`: "the owner's manual sign-off
(sovereign)"). The tint-readability band keeps its purpose but its rationale changes: it
now guarantees a texture has enough relative luminance structure for the map to show
detail. The §8.10 integration gate gained the case that was missing: a **pale** colour
over a strongly coloured texture must read (only red and blue — two saturated,
far-apart colours — were checked before, so both "passed" while the owner's light green
rendered brown), and "not flattened" is now asserted as **relative** contrast against
the same item's untinted render, so a legitimately dark fill colour is not mistaken for
a flat one.

**Related, same finding.** The report that exposed this also showed the Properties panel
disagreeing with the canvas after a reload: `ProjectManager._deserialize_item_core`
rebuilt each item's brush and pen but never wrote back the stored appearance attributes
(`fill_color`, `stroke_color`, `stroke_width`, `stroke_style`), which the item
constructors pre-seed with the object type's style — so the panel showed the type
defaults and the next save wrote them over the user's colours (#438/#469). The loader
now restores those attributes through `core/item_look.restore_stored_look`, and the
serializer no longer falls back to a texture brush's black `color()` for `fill_color`.

## ADR-042 addendum: the tint keeps a pattern's stone hues where it lists them (issue #1046, 30 November 2026)

A pure luminance map gives every pixel the fill's hue, so a gravel picture of tan, grey, rust
and pink stones came out as stones of one colour, and a blue-grey plan fill made blue-grey
gravel. `fill_patterns.HUE_KEEP` lists the patterns that instead keep each stone's own hue
relative to the picture's mean colour; today only `GRAVEL: 0.5`.

**What `keep` does.** For a listed pattern the result is `(1 - keep) * luminance map + keep *
(picture colour scaled so its mean is the fill)`, per channel. At 0 it is the luminance map,
at 1 a pure white-balance shift. The mean colour of the result is still the fill colour, so
the four gravel presets read as their colour with warm and cool stones inside it.

**Why only gravel, and when a pattern earns a factor.** Every other texture is one material
of one hue, where a luminance map is exact. A pattern earns a keep factor only when its picture
holds several distinct hues that carry the look (stones, not shading) and
`tests/unit/test_gravel_colors.py` can pin both its mean colour and its hue spread.

**Coarse levels.** The coarse tiles (zoomed out, small exports) keep the hues too: the
base picture's colours are box-averaged to the coarse tile's size (`_load_coarse_rgb`), so the
stones do not fade to one hue below 49 % zoom.

## ADR-057 addendum: the #409 LOD flat fill is removed, and the cache-mode discriminator is kept for the paint bound alone (issue #503, 17 October 2026)

ADR-057's consequences flagged the sibling directly: "The same `widget`-based idiom
lives in `should_use_lod_flat_fill` (#409), where it is worth re-checking for the same
reason." #501's independent review re-checked it, measured it, and filed #503.

**Finding.** Through a real `CanvasScene` + `CanvasView` (offscreen, one `GARDEN_BED`
rectangle with the `ROOF_TILES` pattern), `should_use_lod_flat_fill` was invoked once
per paint with **no** widget present — at `fit_in_view` and after four `zoom_out()`s —
and returned `False` every time; only a `NoCache` control item, a configuration no
unselected canvas item is ever in, saw a widget. The LOD branch therefore never ran in
the product, and its tests passed only because they called the helper directly with a
fabricated widget. The fit-in-view acceptance gain attributed to it at #409 came from
the `lru_cache` SVG-path resolution and the `DeviceCoordinateCache` shipped alongside.

**Decision.** The obvious repair was to key "interactive" on the item's **cache mode**
through one shared predicate, `items/garden_item.py::is_interactive_paint`, which the
over-budget paint bound above calls too. That predicate is **kept** — it is the one
correct definition of "which paint is this", and the paint bound needs it for real
(44.7 ms at 1,024 vertices, 589 ms at 16,384). Its docstring now records that it
classifies paints and does not decide how much detail to draw.

The **flat fill is removed**, with its rationale recorded. Issue #503 offered both
repairs explicitly; measurement on the reference plan the branch was written for chose
the second. On the 990-item audit plan, 1600x1000 view, best of seven rounds, both
scenarios below the 0.4 threshold). `fit_in_view` at zoom 0.316: **10.61 and 11.50 ms median
with the flat fill disabled, 10.87 ms with it live** — the two arms' ranges overlap
entirely. `zoom_step` at zoom 0.348: **7.97 / 7.98 ms disabled, 8.20 ms live**. What that
establishes is that the effect sits below this harness's noise — within-arm run-to-run
variation is 8 % against a 0.26 ms between-arm difference, and no reversed-order run was
taken, so no claim about which arm is faster survives. All six
`tests/perf/test_nfr_budgets.py` cases pass either way, worst reading 12.21 ms against the
16.70 ms budget. (An earlier single-pair reading — 10.58/10.64 and 8.21/7.40 — is
superseded and is not to be cited: it put the `zoom_step` sign the other way round.) The
cause is structural — `DeviceCoordinateCache` rasterises a textured item once and every
later frame is a blit, so the expensive textured `paint()` the LOD existed to avoid was
already amortised by the sibling fix. Deleting `should_use_lod_flat_fill`,
`get_lod_fill_color` and `LOD_FLAT_FILL_THRESHOLD` also removes seven call sites across
the rectangle, circle, ellipse and polygon items.

**Consequences.** No zoom-dependent simplification remains in the canvas: a textured
fill, a plant sprite and a furniture sprite paint their full detail at every zoom, and
the paint-level diagnostics that the removed early return would have skipped (a bed's
grid, crop-rotation indicator, soil-mismatch border and capacity badge; a plant's
spacing ring, companion highlight and antagonist badge) are now drawn at every zoom.
This is not a behaviour change relative to any shipped release — the branch never ran —
so it needs no visual acceptance pass, and it is a net removal of a risk. The #472
suite is restored to its pre-#507 state in full, including its fit-in-view harness
zoom; the low-zoom seam pair and the 100 %-zoom workaround existed only to serve the
removed branch and are gone with it.

**The pin is parametrised over branches, not classes.** `tests/integration/test_canvas_item_cache.py` (renamed from `test_canvas_item_lod_and_cache.py`) renders a textured, tinted item through a real `CanvasView` at five zoom levels — 0.1, 0.25, 0.4, 0.75, 1.0 — plus the export path, and asserts the interior still carries its texture's luminance spread. **Lower bound only, deliberately** — a future change may soften a texture and must not be able to do so by deleting it; there is no ceiling, and no absolute sample floor, because interior area runs 816 to 429 986 pixels across the cases and any constant fires on the smallest for being small. The seven deleted call sites were **not** seven instances of one thing: two sat inside `if is_plant` and two inside `if is_furniture_type`, so the table carries seven entries — the four generic shapes plus a plant circle and furniture rectangle/circle. Re-introducing a `< 0.4` flat fill is caught at **all seven**, mutation-verified per site. The sampled interior is the item's own `QGraphicsItem.shape()`: not its bounding box (the corners are page background for a circle, an ellipse or a polygon, so a solid circle measured as high-contrast and the pin was vacuous on three of four classes), not a second paint (any flat-fill branch overrides the brush on that pass), and not alpha (the scene paints an opaque background). `TestTheMaskIsTheItem` asserts that invariant, because a displaced mask does not fail — it reads background. The four textured shapes' export column converging on 15.47-16.02 is the calibration check that the instrument is right: with a forgotten `-source.topLeft()` translation those four read 15.83 / 37.27 / 49.85 / 16.37. The Linux/offscreen sampler lesson stands — samples come from a computed region, never a colour filter, which the CI background passed at spread 62.59 against 0.00 on Windows. The mask mechanics, the seven-entry shape list and the calibration table live in the test file rather than here; `venv/Scripts/python.exe scripts/verify_lod_removal_mutations.py` re-applies all seven deleted call sites and exits non-zero if one stops being watched, which is how a negative pin is kept honest between reviews.

**Lesson for ADR-057 itself.** This addendum records a decision that was nearly the
opposite of the one its first draft took, on the same measured evidence, because the
owner then exercised the thing that the measurement could not: at 20-25 % zoom — where
they work, well under the 0.4 threshold — every texture on the canvas would have become
a solid colour. *Reachability is necessary, not sufficient: before promoting a dormant
path, ask whether it earns the degradation it costs, and put the answer in front of the
person who has to look at it.*

## ADR-058 addendum: complete coverage on parallel runners (#601, 26 October 2026)

**Status.** Owner approved as a chore on 26 October 2026 (PR #606), without GUI
testing; no application release or version synchronization is needed.

**Decision.** Keep full line and branch tracing and the uninstrumented `Test`
job. Split non-perf coverage by a stable SHA-256 test-ID partition across two
Linux runners, with xdist within each. Measure the entire perf set serially on a
separate runner. `Coverage`, the existing protected check name, runs with
`if: always()`, rejects failed/skipped producers, combines three explicitly named
files and enforces the existing line floors. A missing producer or input fails;
there is no partial-report success. Required check names and protection do not change.

Only actual wall-clock-sensitive cases and shared measurement scenarios retain
`perf`; 27 deterministic cases return to parallel execution. Reuse the marker
guard's parsed AST/index, consolidate duplicate CLI sweep consumers, and separate
fifty acyclic receiver lifecycles from one real cyclic-GC check.

**Alternatives.** Merely dropping `--cov-branch` leaves TOML's `branch = true`
active. Line-only tracing is benchmarked explicitly but would remove diagnostic
branch data; it is not the delivery mechanism. Replacing `Test` with a forwarding
status would remove the uninstrumented budgets (traced budgets have slack).
Larger/paid runners and a Python migration are unnecessary here. Hash membership
avoids the collection-order assumption of an initial round-robin partition.

**Consequences.** Extra runner setup/collection may increase total runner minutes
while reducing latency. No dependency, runtime behavior, `.ogp` format, product
budget or floor changes. The phenology gate's reproduced tracer-only overrun uses
the existing snapshot-budget tracing factor with CI slack disabled: the real
16 ms gate remains in Test, with a 160 ms tripwire under tracing. Pins:
`tests/integration/test_ci_coverage_shards.py`,
`tests/unit/test_gate_commands.py`, `tests/unit/test_perf_marker_guard.py` and the
existing receiver/harness guards. Measurements and all 116 original marker cases
are in [the investigation](../11-risks-and-technical-debt/audits/2026-10/ci-latency-601.md).

## ADR-058 addendum: partitioned required checks and render groups (#1051, 29 November 2026)

**Status.** Chore, package 1 of #1049. No test body, no product code, no protection change.

**Context.** Master run 46093485109 (28 November 2026) took 32.5 minutes. `Test` alone was
24 minutes (the suite 1198 s on four workers, the perf step 191 s) and was the critical path;
the Coverage partitions took 15 and 17 minutes, Render 3D 24.5 (Linux) and 32.5 (Windows).

**Decision.**

- `Test` keeps its display name and becomes an aggregating job. Its dependencies are
  `test-shards` (four partitions of the non-perf suite, `scripts/ci_shard.py`, the plug-in that
  was `scripts/ci_coverage_shard.py`, option `--shard`) and `test-perf` (the translation gate and
  `pytest tests/ -m perf -v -n 0`, unchanged). It runs `if: always()` and its first step,
  "Require every partition", fails unless both results are `success`: a job that GitHub skips
  because a dependency failed reports as passing to branch protection, which is the hole this
  shape closes (the same shape `Coverage` has since #601).
- Coverage goes from two to four partitions; `Coverage` combines five named files.
- Render 3D runs four module groups per operating system (eight runners). The groups were
  balanced on the measured per-module seconds; the workspace lifecycle and the seasonal-budget
  steps run in group d only. `-n 0` stays: one software rasteriser per runner.
- `Test` joins the four duration reports into the `test-durations-linux` artifact this ADR
  already names and writes a report-only comparison with the last successful master run into
  the job summary (`scripts/compare_test_durations.py`, exit code always 0). The gate is #1059.
  The baseline is the last successful **push** run on master (a fork's pull request from a
  branch named `master` would otherwise match), and the script escapes every node ID it
  prints. On a red run `Test` stops at its first step, so the joined artifact and the
  comparison exist for green runs; each partition still uploads its own report. Every step
  of `Test` after the result check (checkout, setup-python, download, join, upload, report)
  and each partition's report upload carry step-level `continue-on-error: true`, so an
  artifact or summary hiccup cannot turn `Test` red after every partition passed; the result
  check, the test steps and the jobs never do (pinned, with a replay case). The join requires
  all four named partition reports, and the upload and the comparison run only when it
  succeeded (`steps.join.outcome == 'success'`), so a partial report never becomes a master
  baseline.

**Alternatives.** More than four partitions: each runner pays 60-90 s of set-up, and GitHub
Free runs 20 jobs at a time; the run now has 27 jobs. `xdist_group` stays rejected (above). A
hand-kept file list per partition would drift; the hash needs no maintenance.

**Pins.** `tests/unit/test_gate_commands.py::_assert_test_topology` (matrix exactly
`[0, 1, 2, 3]`, the `--shard` total equal to the matrix length, no `if`/`continue-on-error` on
the partition or perf jobs, `Test` with `if: always()`, exact `needs` and the two exact result
lines, the exact partition command as argv, the report chain and `--event push` for the
baseline, the exact script tokens with their operators and the step's whole `env`) with 26
mutations; the same total-equals-matrix and exact-command checks for
Coverage; `scripts/replay_gate_mutations.py` (27 mutations, three pins, including `|| true` on the
floor command, which is now pinned whole);
`tests/unit/test_quick3d_packaging.py::TestRenderJob` (the union of the groups is the old file
list, no file in two groups, the extra steps in exactly one group per system).

**Measured (wall time from the run's first job; PR #1064).** Run 2 (run 46256877716,
attempt 1, commit `6a70c2af`) ran alone and is the representative figure. Run 3 is attempt 2
of the same commit, started 15 s after another branch's CI run (27 jobs plus its frozen
self-test): the contention case on GitHub Free's 20 concurrent jobs.

| Job | Before (run 46093485109) | After, run 2 (alone) | After, run 3 (contended) |
|---|---|---|---|
| Test (required) | 24 min | 8.1 min | 13.1 min |
| Coverage (required) | 18 min | 10.9 min | 14.2 min |
| Coverage partitions | 15 / 17 min (two) | 10.2 / 7.2 / 8.0 / 6.8 min | 7.2 / 10.5 / 7.2 / 7.1 min |
| Render 3D ubuntu, longest group | 24.5 min | 10.1 min (a) | 10.7 min (c) |
| Render 3D windows, longest group | 32.5 min | 10.3 min (a) | 12.9 min (d) |
| Whole run | 32.5 min | 11.2 min | 15.1 min |
| Passed + skipped over the Test partitions | 27 072 | 27 192 + 373 = 27 565 | same commit |
| Longest wait in the queue for a job | 0 | 69 s | 329 s |

Run 1 (run 46256207827) failed in all four Test partitions: the `pytest` console script does
not put the checkout on `sys.path`, so `-p scripts.ci_shard` exited 4. `Test` failed rather than
being skipped, which is the aggregate behaving as designed on a real runner; the partitions now
run `python -m pytest`, as Coverage already did.

**Outcome.** Keep four Test partitions, four Coverage partitions and four render groups. On a
quiet runner the required path (`Coverage`) misses the 10-minute target by about one minute;
the slowest Coverage partition moved between runs (partition 0 in run 2, partition 1 in run 3),
so it is runner variance rather than one heavy partition. The whole run meets 13 minutes alone.
Queue waits come from concurrent runs of other branches on the 20-job limit, which this
workflow cannot control. A later change can revisit the partition and group counts from the
duration report.

## ADR-058 addendum: the render tier runs in phases on a GPU (#1052, 29 November 2026)

**Status.** Chore, package 2 of #1049, first half. No product code. CI's Render 3D job is
unchanged (`-n 0` on the software rasterisers).

**Context.** On the developer machine the render tier ran one module after the other with the
GPU nearly idle. A parallel run needs `--dist loadfile`: `worksteal` hands single tests to
workers, and each worker that gets a test of a module starts that module's driver again. Some
render-tier tests must not share the machine: nine or more time or memory bounds had no `perf`
or `soak` marker (the driver measures them, so `test_perf_marker_guard.py` cannot see them),
others need the focus, full screen or a maximised window, or much GPU memory. Fixed artifact
names and the capture driver's Agent API (port 8765) collided between processes.

**Decision.**

- A marker `render_alone(reason)` (`quick3d_render_support.render_alone`). A test is ALONE when
  it asserts a time, a frame rate, a memory value or a growth rate; has `perf` or `soak`; needs
  the keyboard focus, a front window, full screen, a maximised or minimised window or the screen
  geometry; renders above 1920 x 1080, a Beauty Board or the Ultra preset; or fails when a
  bounded wait runs out. Everything else is PARALLEL.
- `tests/unit/test_render_tier_declarations.py` holds both lists exactly, checks the mark
  against them, requires every `perf`/`soak` test to be ALONE, and
  scans PARALLEL asserts for timing names (`STRUCTURAL_OK` names the exceptions). Each check has
  a planted-violation control.
- `scripts/run_render_tier.py --tier ci|full --workers N`: phase A (unmarked, `-n N --dist
  loadfile`), B (`render_alone`), C (`perf`), D (`soak`, full only), each B-D at `-n 0`. A phase
  passes only with exit code 0 and at least one test that ran (its JUnit report): an empty or
  all-skipped phase is a failure. The lock is OS-held (`msvcrt.locking` / `fcntl.flock`) on one
  file in the user's home, so no temp directory splits it and no stale lock outlives its
  process; a second start exits with code 2. A software rasteriser gets one worker, the Linux
  default `LIBGL_ALWAYS_SOFTWARE=1` of `render_env` included.
- Artifacts go to `$OGP_RENDER3D_ARTIFACTS/[<phase>/]<xdist worker or main>/`; fixed-name reports through
  `artifact_path`. `view3d_capture_driver.main_window_on_plan` switches the Agent API server off.

`xdist_group` stays rejected (above): the split is a marker and a phase, not a schedule group.

**Measured** (dev box, RTX 4070 12 GB, Direct3D 11, `--tier ci`, the GPU otherwise idle):

| Run | Wall time | A parallel | B alone | C perf | Peak GPU memory |
|---|---|---|---|---|---|
| serial `-n 0 -m "not perf and not soak"`, master, 3 runs | 1345 / 1326 / 1307 s (median 1326) | - | - | - | 2656 MiB |
| runner, 3 workers, 1 run | 1182 s | 305 s | 686 s | 191 s | 2911 MiB |

A + B (the serial run's tests) took 991 s, 0.75 of serial. The one failure, in C, fails on
master alone too (#1068).

**Outcome: the sweep is deferred.** Phase B is 58 % of the runner's wall time, above #1052's
50 % stop line, so the parallel gain is small until the alone phase shrinks. The worker sweep
(1-4 workers, three runs each) and the choice of the default `--workers` (3 for now, not yet
measured against 1, 2 and 4) wait for #1053. #1053 targets: the two alone files
(`test_quick3d_lifecycle.py` 351 s and `test_view3d_workspace_render.py` 150 s serial), and the
mixed modules that start their module driver twice, once in A for their parallel tests and
once in B for their alone tests (`test_quick3d_engine.py`, `test_directors_cut_render.py`).

**Independent review of the first draft (PR #1070).** Four changes after the measurement above,
so the table is the classification of that day (135 ALONE / 150 PARALLEL):

- an empty or all-skipped phase fails (it passed with exit code 5 before; a tier that skipped
  itself would have read as green);
- the lock moved from a create-exclusive file in the temp directory, whose stale-lock removal
  could admit two runs and whose path changed with `TEMP`, to an OS-held lock in the home;
- reports go to a folder per phase as well as per worker (B, C and D each overwrote
  `main/workspace-render-measured.json`);
- more tests run alone: all of `test_scene3d_ground_render.py` (its module fixture runs the
  keep-alive scenarios, which sample memory), the two plant-forge correctness tests whose
  driver also times 45 scrub callbacks, and the walk test whose pace divides a distance by
  wall time. The keyword scan's exemptions now name the exact structural tokens. Phase B grows
  with this: #1053's measurement starts from the new lists, not from the table above.

**Pins.** `tests/unit/test_render_tier_declarations.py`, `tests/unit/test_run_render_tier.py`,
`tests/unit/test_quick3d_packaging.py::TestRenderJob` (the workspace module is render tier and
alone).

## ADR-058 addendum: fewer driver starts, a shared Qt cache, the measured worker default (#1053, #1052, 29 November 2026)

**Status.** Chore, package 2 of #1049, second half. No product code; CI's Render 3D job is
unchanged.

**Decision.**

- **Split by the costly fixture, not by its reader.** The ground's three keep-alive scenarios,
  which sample memory, run in a driver of their own (`memory` in
  `test_scene3d_ground_render.py`); its picture and count tests run in phase A. Qt's messages of
  that run are judged in its fixture, with the check `test_qt_said_nothing_wrong_while_the_
  ground_was_shown` applies to the other run.
- **One child for two readers with the same arguments**: the default-adapter self-test and the
  plant forge's correctness run (a perf test keeps runs of its own).
- **A warm Qt cache across test processes, on Windows.** `OGP_RENDER3D_CACHE_DIR` makes each
  profile's Qt cache location a junction to `<dir>/<xdist worker>` (`gw0` without workers;
  `quick3d_render_support.share_qt_cache`), so that phases B, C and D continue phase A's first
  worker's cache (one test process's children shared one profile already). Settings and
  application data stay in the temporary profile. `scripts/run_render_tier.py` sets one folder
  per run under its lock. Unset, and on Linux (Qt names the location after the driver script
  there; not measured), nothing changes.
- **`--workers` stays 3, provisionally**: one run per worker count and two at 3, on a machine
  shared with other test runs. An idle-machine re-measure is owed (#1052).

**Measured** (dev box, RTX 4070, Direct3D 11, `--tier ci`; the table and the items are in
§8.10.8 and on #1053). The render driver's scenarios took 67 s with a cold cache and 21 s with a
warm one (WARP: 69 s and 23 s), also in a new process linked to the first one's cache. The
runner at 3 workers went from 1637 s (A 307, B 911, C 420; one run) to 1376 s and 1108 s (A
276 / 359, B 737 / 613, C 364 / 136; two runs, other agents' test runs on the machine, the
second beside another process holding 11.5 GB of the GPU). The cache's own share of that was
not measured apart; the issue's criterion for it (warm below 0.9 of cold) was met at 0.32. Not kept, under the
issue's 10 % rule: the director's cut's scenarios in shared drivers (-6.5 %), `flat_roof_fill`
in the module driver, the engine driver's 30-edit loop out of phase A (0.6 s of 37 s).

**Outcome for the worker sweep.** Phase B stays above half of the wall time at 3 and 4 workers:
`test_quick3d_lifecycle.py` (one child per call order, so that a killing order kills only
itself) and the workspace file (the whole app, maximised on a fresh store) are alone by rule,
about 555 s together. Phase A gains little past three workers, because one module
(`test_built_materials_render.py`, 205 s, 32 fresh sky light probes in the product's
`render_records`) is its floor. Further gains need a product change there (#1053, item 5) or a
decision to run part of the lifecycle matrix beside other work.

**Pins.** `tests/unit/test_run_render_tier.py` (the cache folder per run, the link per worker
that outlives the profile (Windows)), `tests/unit/test_render_tier_declarations.py` (the new lists).

## ADR-058 addendum: a per-test duration budget on CI (#1059, 29 November 2026)

**Status.** Chore, package 4 of #1049, item e. No product code.

**Context.** The Test job on master grew from 10 minutes (2026-10-29) to 24 (2026-11-28), and
nothing reported a pull request that added a slow test: `tests/slow_test_warning.py` named a
test only past half of its 180 s hang guard. A gate on the total cannot work (runner speed
varies by 37 to 63 % with no code change); one test's time against a wide budget is a stable
signal.

**Decision.**

- **A budget of 20 s per test, on the Test partitions only.** `--duration-budget 20` makes a
  test whose setup, call and teardown together take longer, and that has no
  `slow_ok(reason=...)` marker, fail its partition. The Coverage partitions (tracing) and the
  perf runs do not carry it. Off by default, so no local run fails on time.
- **The marker names the cause.** A `slow_ok` without a reason of at least four words is a
  collection error. Under xdist the worker sends the marker with each report
  (`user_properties`, beside the hang guard) and the controller decides.
- **Repair before marking**, by four permitted repairs only (§8.10.4); a test is never deleted
  or weakened to meet the budget.
- **The total only warns**: more than 10 % above the last green master run's total gives one
  `::warning` line with the 10 tests that added the most (`scripts/compare_test_durations.py`).

**Choosing the budget.** For each test, the largest setup + call + teardown over the
`test-durations-linux` artifacts of the last five green master runs (46298347987, 46282960889,
46266947882, 46220140723, 46093485109): 13 tests above 20 s before the repairs, 10 after them
(the issue's limit is 25), so the budget stays 20 s.

- **A shared cost is paid outside the timed phases.** Several of the 13 were guards whose
  time was mostly the cold source index (#1055) or a module's own process cache, paid by
  whichever test reached it first in its worker: `test_the_exemptions_are_exact` read 21.8 s in
  one run and 6.7 s in the next, and a `test_settings_chokepoint.py` guard 12.6-17.2 s in five
  runs and 25.6 s in a sixth. A budget there measures the schedule, which the issue's stop rule
  forbids. A budgeted run therefore fills such a cache in a `pytest_runtest_protocol` wrapper
  before the timed phases of the first test that needs it (`warm_shared_caches`, §8.10.4). It
  is lazy, so only a worker that runs a guard pays the index (12-15 s, about 1 GB, dev box), as
  before; filling it for every worker at collection was review round 1's version and was
  dropped for that cost. Warm, those guards take 1-5 s on the dev box and carry no marker.
  The moved work is not hidden: each warm-up is timed, printed as its own duration line
  (`warm::<module>`, summed by the CI report) and held to the same budget unless its module
  declares a `WARM_REASON` (the source index does), so a cache that grows to a minute fails
  the run like a test would (independent review of #1093).
- **8 tests carry `slow_ok` on the day of the change**, each for its own work: one test of
  `test_retracted_figures.py` that runs both task-window sweeps as child processes, the
  translation gate of `test_i18n.py` (its own AST inventory), the 32-path edit matrix of
  `test_view3d_plan_revision.py`, the two repository scans of `test_affected_tests.py`, the
  sun-map export of `test_svg_export_fidelity.py`, the painted 20,000-point line of
  `test_string_lights_line.py` and the clone-distribution test of `test_scene3d_plants.py`
  (19.7-19.8 s on CI: all recipes' silhouette pairs when no per-recipe test filled the cache). A test under the budget carries no marker: a marker on a
  test far under it would silence the gate if that test grew.

**Repaired** (median of three runs alone, `-n 0`, dev box): the broken-QML control of
`test_quick3d_host.py` 29.0 s → 5.1 s (its child pytest runs `TestSceneFile`, 39 host errors,
instead of the whole file); the four precocious-bloomer cases of `test_plant_forge_bloom.py`
70.4 s → 4.4 s, by #1058's cell-grid nearest-wood search (this change's own matrix-product
repair was dropped for it).
Examined and kept: the fixed 2 s wait of `scripts/benchmark_audit_performance.py` (no condition
for the view to read; the test is under the budget) and the 4.3 s timer of
`test_plan_sun_controls.py` (the time past `QProgressDialog`'s 4 s force-show timer is what the
test proves).

**Pins.** `tests/integration/test_slow_test_warning_run.py` (a test over the budget fails a real
run, `slow_ok` lets it pass, a bare `slow_ok` is an error, `-n 2` decides like `-n 0`),
`tests/unit/test_slow_test_warning.py`,
`test_only_the_test_partitions_carry_the_duration_budget` in `tests/unit/test_gate_commands.py` and the exact partition command,
`scripts/replay_gate_mutations.py` (29 mutations, four pins: the option removed from a Test
partition and added to a Coverage partition are both caught),
`tests/unit/test_compare_test_durations.py` (the warning).

## ADR-058 addendum: documents-only pull requests run the guard set (#1060, 30 November 2026)

**Status.** Chore, package 4 of #1049 (item f). No product code, no protection change.

**Context.** On 27 November 2026 the documents-only pull request for #1035 ran the whole CI
three times to completion (28 to 32 minutes each) and twice more until cancelled. A
documents-only change cannot change the behaviour of product code; it can break a guard test
(44 test files read documents, skills and workflow files).

**Decision.**

- **Documents-only change**: every changed file matches `docs/**` or is a `*.md` file in the
  repository root (no `/` in its path, after `posixpath.normpath`). No other file is changed. A
  change under `.claude/`, `.agents/`, `.codex/`, `.github/`, `tests/`, `scripts/`, `src/`,
  `quality/` or `installer/` is not a documents-only change.
- A new job `changes` runs `scripts/ci_change_scope.py`, which prints `scope=docs` only when the
  event is `pull_request`, the list of changed files between the merge base and the head is not
  empty, and every file is a documents-only file. Every other case, also a failing git command,
  gives `scope=full`. The decision depends only on the list of changed files, never on a label, a
  title or a commit message. The list comes from `git diff --raw -z --no-renames`: with rename
  detection only the new path is listed, so a move from `src/` to `docs/` would read as
  documents-only; a symbolic link (mode `120000`) or a submodule (`160000`) on either side gives
  `full`, because a link under `docs/` can point at any file; `-z` keeps a non-ASCII name such as
  `docs/café.md` unquoted.
- **The base commit's copy decides.** The job runs
  `git show "${BASE_SHA}:scripts/ci_change_scope.py"` into `$RUNNER_TEMP` and runs that copy,
  never the pull request's own, so a pull request that edits the rule cannot choose its own
  scope. `BASE_SHA` is the event's immutable `github.event.pull_request.base.sha`, passed through
  `env` and never interpolated into the script; the local `origin/master` ref is not used,
  because a step could move it. When the SHA is empty (a push), the base commit has no copy (the
  first pull request, this one) or `git show` fails, the step prints `scope=full`. The pin
  allows exactly the job's three steps (checkout, setup-python, the scope step): an extra step
  could move a ref or write the output first.
- **No `defaults`.** Neither the workflow nor any job may carry `defaults`: a
  `defaults.run.shell` such as `true {0}` would turn every pinned `run:` into a no-op while
  each pinned string stays. This gap predates #1060 and is closed here.
- `merge_group` is not handled: the repository has no merge queue.
- The Test partitions need `changes` and always run; their marker is
  `${{ needs.changes.outputs.scope == 'docs' && 'guard and not perf' || 'not perf' }}`.
- `test-perf`, the Coverage partitions, `coverage-perf` and `render3d` carry
  `if: needs.changes.outputs.scope == 'full'`, the one job condition the pins permit.
- `Test` and `Coverage` keep `if: always()`. Their first line is
  `test "${{ needs.changes.result }}" = success`; a skippable dependency is accepted as
  `success`, or as `skipped` when the scope is `docs`. `Coverage` prints "documents-only change:
  coverage is not measured" for `docs` and skips every later step by a step condition; the floor
  and its upload keep `always()` beside the scope.
- A push to `master` runs every job.

**Deviation from the issue's text, measured.** The issue's line was
`test R = success || { test S = docs && test R = skipped; }`. Under GitHub's
`bash --noprofile --norc -eo pipefail`, a failure on the left of `&&` runs with errexit ignored,
the group returns 1 without ending the script, and only the LAST line decides the step. In
`Coverage` the `coverage` line is not the last, so `coverage` skipped under `scope=full` passed
(6 wrong verdicts of 192 in `test_the_require_lines_hold_under_bash`). The groups use `;`
instead: `{ test S = docs; test R = skipped; }`, where the first failing `test` ends the script.
The test runs both steps under bash over every combination of the dependency results and the
scope.

**Alternatives.** A `paths:`/`paths-ignore:` filter on the trigger: a required check that never
starts never reports, and the pull request cannot merge. `if:` on `Test` or `Coverage`: a skipped
required check reports as passing. A label or title switch: anyone could set it on a code change.

**Pins.** `tests/unit/test_gate_commands.py::_assert_change_scope_topology` (no trigger filter;
`changes` without `if`, `needs`, `env` or `continue-on-error`; its checkout with
`fetch-depth: 0`; the one script step exactly; every job condition of the workflow exactly;
`changes` in the `needs` of every gated job and of the partitions, `Test` and `Coverage`; the
marker string; the `Require …` lines; the complete step sequence of `changes` and its base-commit script step; no `defaults`) with 37 mutations in
`test_change_scope_pin_rejects_a_docs_path_that_leaks`; `test_the_require_lines_hold_under_bash`;
the permitted condition in `_assert_test_topology`, `_assert_coverage_topology`,
`test_ci_runs_the_whole_perf_set_serially` and `TestRenderJob`; `tests/unit/test_ci_change_scope.py`
for the rule; `scripts/replay_gate_mutations.py` (38 mutations, five pins).

**Guard completeness.** The documents-only path is only as safe as the `guard` marker. Two
sweeps back it: `tests/unit/test_guard_marker.py` (walking shapes, #1054) and
`tests/unit/test_guard_documents_backstop.py` (any unmarked test that reaches the repository
root and names `docs/` or a root `*.md`; an exemption may not start a process or a repository
script, because a reader behind a subprocess cannot be seen from the test's source:
`scripts/audit_metrics.py` opened every `docs/*.md` while its test was exempted). The change
marked 26 tests and `tests/integration/test_wiki_publication.py` that read documents and were
not guards; #1096 tracks the shape scan's gaps.

**Measured.** Not yet. The mixed pull request (this change) runs with `scope=full`; the
documents-only run time and the planted-figure proof come from the issue's Step 4, a separate
draft pull request after this one merges, and are owed to this addendum and to #1060.
