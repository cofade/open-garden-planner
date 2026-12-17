# Case study: the night sky curve read differently at the gate's size (#806)

#806's owner-decided eye-level correction (the painted sky's night curve
`NIGHT_SKY_CURVE` 0.35, mixed through twilight) passed the 640 x 360 beauty board:
the June new moon's eye-level meadow read 0.93 of its sky. When the render tier's
`tests/integration/test_view3d_night_render.py` ran at 1280 x 720,
`test_at_eye_level_the_meadow_stays_under_the_sky_every_night` failed on that one
case: meadow 19.98, sky 19.82, ratio 1.01 — the open meadow still outshone the sky
on one of the nine reference nights.

- **Wrong theories.** The curve was not emitted for the June case (it is, through
  `sky_properties` -> `skyCurve`); the moon phase or day was wrong (the same date
  was used); the eye-level band sampler or star count was wrong (the band was
  re-measured directly).
- **Evidence.** `scripts/render_beauty_board.py --night` at the board's own
  1280 x 720 showed the eye-level sky band at luma 21.07–29.65 and the meadow at
  7.84–24.00 after `NIGHT_SKY_CURVE` 0.45; the June new moon read 21.07 / 20.1
  (0.95), every night 0.37–0.95, the survey camera 0.24–0.65. The `--dusk` sweep at
  0.45 stayed monotone at High and Low (High sunset step 0.00568 against the day
  ramp's 0.01869, Low 0.00559 against 0.01726; set-sun worst dip -1.7 / -1.73),
  stars 352–447, the high full moon's star light 20 649 under the new moon's
  35 000, and lit windows 151/0.
- **Cause.** The horizon-to-top curve's effect on the 5–23° band an eye-level camera
  sees is resolution-dependent: the smaller 640 x 360 picture's sampling of the
  same sky texture put the June new moon's sky/meadow ratio at 0.93 while the
  1280 x 720 render-tier gate read 1.01. The threshold was calibrated at a smaller
  board than the gate that judges it.
- **Fix.** `NIGHT_SKY_CURVE` is 0.45; `test_view3d_night_render.py` runs its nine
  nights at 1280 x 720 and keeps the strict under-1.0 bound.
- **Lesson.** Judge a look gate at the render tier's own resolution; do not carry a
  number calibrated at a smaller beauty-board size into a larger gate. Measure both
  the survey and eye-level cameras after changing a sky model, and re-run the dusk
  sweep for monotonicity.
- **Regression pins.** `tests/integration/test_view3d_night_render.py` (8 tests,
  1280 x 720), `tests/unit/test_quick3d_pure.py::TestLook::test_the_painted_sky_curve_spreads_the_horizon_at_night`.
