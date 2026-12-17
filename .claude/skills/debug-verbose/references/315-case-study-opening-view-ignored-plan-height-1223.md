# Case study: the 3D opening view ignored the plan's height (#1223)

A mature 30.5 m date palm opened with only its bare trunk visible; the crown began
above the first frame on both the default 50 x 30 m plan and the 24 x 16 m bench plan,
while a 5 x 3 m balcony with a 2.6 m wall stayed a small diamond in a field of meadow.

- **Wrong theories.** #888's ground-share framing was assumed to include tall
  plants because `Bounds.height_cm` existed; or the palm's height was wrong at
  snapshot time; or the camera was clamped by the far plane. The height was
  correct (3050 cm) and the pose was the ground fit (2432 cm on the 24 x 16 m
  bench plan; 4851 cm on the default 50 x 30 m blank plan) by construction.
- **Evidence.** `camera.opening_pose` explicitly framed only `Bounds` without
  `height_cm` (#888). Projecting the palm's crown base (64 % of 3050 cm) and
  top through the ground pose placed both outside the frustum; the new
  `opening_tall` driver capture on `bench_small.ogp` (24 x 16 m) at 9557 cm put
  both inside and 1,856 crown pixels changed when the palm was hidden (the
  default 50 x 30 m blank plan opens at 10375 cm against 4851 cm ground-only).
- **Cause.** Ground framing solved only `plan_shown(pose, ground) >= 0.97`;
  it had no constraint on the top plane of the plan's tallest thing.
- **Fix.** `opening_pose` keeps the ground bisection and takes the maximum
  with `_top_fit_distance`, the smallest distance where the four corners of
  the top plane at `height_cm` are inside the frustum. `frame_pose` remains
  the only fit-with-margin rule (stored orbits); zero height keeps #888's pose
  exactly. On 16:9 the family garden's plan share moves 42 % -> 19 % and the
  balcony 39 % -> 11 % to show the height honestly.
- **Lesson.** A framing rule has two independent constraints: the ground
  share and the height-inclusive frustum. Test both, and add a real rendered
  frame of the worst case (a tall palm on the 24 x 16 m bench plan), not only a
  projection helper.
- **Regression pins.** `tests/unit/test_scene3d_camera.py::TestOpeningView`;
  `tests/integration/test_view3d_workspace_widget.py::test_a_mature_date_palm_opens_with_its_crown_in_frame`;
  `tests/integration/test_directors_cut_render.py::test_a_tall_palms_opening_frame_shows_its_crown`;
  `tests/integration/view3d_capture_driver.py::scenario_opening_tall`.
