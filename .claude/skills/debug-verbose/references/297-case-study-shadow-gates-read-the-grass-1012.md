# Case study: two "shadow defects" that were the grass and the season (#1012)

**Symptom.** Two render-tier gates failed identically on two commits and two GPUs and
were filed as "the two remaining real shadow defects": the long low-sun shadow's far
edge wobbled 9.83 cm against a 2.5 cm bound (`high`, 15.2°, framed camera, 20-40 m), and
the December noon frame had 60 isolated dark pixels against 44.

**Wrong theories (all disproved by one toggle each).**

1. *The shadow map's texels (the fit, the cascade split).* Ultra (4096 pages, half the
   texel) read 9.99 cm - the same number as High. An artifact that does not move when the
   map doubles is not the map.
2. *A still frame does not get its fitted map.* The view's locked map read 10.93 cm on the
   same frame; fitted and locked both sat at 10 cm, so the fit was not what the probe saw.
3. *A shadow setting changed since #734.* `git diff 8dfcbf9e HEAD` over `Garden.qml` and
   `core/scene3d/look.py` holds no shadow, bias, filter or cascade change.
4. *(Speckle) acne or PCF dither from the shadow map.* Every dark pixel, drawn on the frame
   (`isolated_dark_pixels` positions, three times enlarged), sat on thin geometry: twigs,
   posts, picket gaps, crown gaps.

**Key evidence.** The same stairs frame with `--open-ground flat --meadow-surface 0`: the
edge read **0.63 cm** (#734 measured 0.64). The board at `8dfcbf9e` - the very PR that
added the gate, together with the meadow's grass (#798) - already read 9.86 cm: on grass
the gate never held, and the area estimator in `shadow_edge_trace` integrates the grass
texture's luma as if it were edge. For the speckle, the board at the commits in
between, counted by where the pixels sit: 31 (`8dfcbf9e`) -> 37 (`1dae48bf`, built materials: the
pergola and house posts 4 -> 12) -> 51 (#994, plant season truth: the bare December crown's
twigs against the greenhouse 3 -> 12) -> 60 (`8e56d770`: the picket fence's gaps 0 -> 10).

**Root cause.** Neither gate measured what it was named for any more. The stairs gate
traced its edge on textured ground; the speckle bound was set before the built-materials
and season-truth packages put more thin dark geometry against lit surfaces.

**Fix.** The stairs stills render on bare ground (`flat_ground=True`, as the IoU gate
does); the speckle bound is re-measured to 80 with the attribution in its comment. The
look was not changed: the grass edge is as straight as the bare one (crops), and the
December pixels are true.

**What bare ground then showed (resolved in #1012).** With the grass gone the motion half of
the gate still failed, in the golden-hour camera's nearest band (0-10 m) only: the orbit's
view swim 0.216 px (bound 0.15), the held-camera time-lapse 1.400 px locked and 1.558 px
fitted (a fitted map crawling MORE than the locked one). The board at `8dfcbf9e` on bare
ground read 0.118 / 0.411 / 0.330 and the still hero edge 0.48 cm (today 1.14). Bisected
with that still over `1dae48bf`, #994, `8e56d770`, `ab4e66a1`: every one reads 1.14, so the
step lies between `8dfcbf9e` and `1dae48bf`. One toggle on today's code settles it:
`aoBias` 1.0 cm (the value before #887's 1.4) brings the framed stills to 0.62 / 2.16 cm
at 15.2 / 5.9 (bounds 2.5 / 4.0; hero 0.55) and the motion gates to 0.121 / 0.458 /
0.371 px (view orbit / view time-lapse / fitted time-lapse) again; AO off 0.36 cm. The
December speckle at 1.0 reads 48, so the bias is not behind that count. The near shadow edge is disturbed by Qt's SSAO at the raised
bias, not by the shadow map. A row measure of the shadow's interior found no band (0.11
against 0.12 levels), and crops of the near edge at 1.4, 1.0 and AO off show no difference
a viewer would name at two times.

**Decision and fix.** The matched 1.4-vs-1.0 comparison on the RTX 4070 (the orbit and
time-lapse numbers above; fascia close-up reconstructed on `bench_built.ogp`, wall-strip
luma delta mean 2.115, p99 9.07, max 10.86 sRGB codes) was shown to the owner, whose
manual test saw no visible difference in any motion or fascia comparison and could not
choose between the values; the owner rejected leaving #1012 open and delegated the
decision (recorded on #1012). The orbit and time-lapse gates clearly separated the two
values. `look.AO_FLAT_BIAS_CM` and the `Garden.qml` default `aoBias` returned to 1.0 cm
(ADR-059 addendum, #1012), restoring the pre-#887 motion measurements without changing a
gate. #887's grazing fascia rings are not visible enough to measure in that comparison; if
one is ever shown, it needs a measured render test, not an unmeasured floor.

**Lessons.**

- Before touching a shadow setting, run the one-toggle discriminators: the map doubled
  (Ultra vs High), fitted vs locked, the ground bare vs textured. Each costs one frame.
- A probe that compares luma to an analytic edge needs a ground without its own luma
  structure; a texture added later silently turns the probe into a texture meter.
- A pixel-count bound needs the pixels drawn on the frame and a bisect over the commits
  that changed the look before anyone calls the count a defect.
- A visual change with no render gate outlives its evidence: when it later fails a
  measured gate, compare the two values and keep the one the measurements support.
- A test's docstring does not pass its own arguments: the foliage stripes gate names
  1920 x 1080 but ran the driver's 1280 x 720 default, where 1.4 cm hid that 1.0 cm read
  1.258x the AO-free floor; restoring the named size (1.19x / 1.15x) is the measured fix.
