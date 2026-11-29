## 31. Running the render tier in parallel on a GPU (#1052)

Concept: docs §8.10.8 ("Running it in parallel on a GPU"); decision: ADR-058 addendum (#1052).
Measured on the dev box (NVIDIA GeForce RTX 4070, 12 GB, Direct3D 11; PyQt6 / PyQt6-Qt6
6.12.0), 2026-11-29.

- **One command.** `venv/Scripts/python.exe scripts/run_render_tier.py --tier ci` (CI's
  Render 3D file list plus the default workspace file) or `--tier full` (every render file;
  hours). `--workers N` (default 3), `--dry-run` prints the phase commands. It sets
  `OGP_RENDER3D=1` for its children.
- **Phases.** A: the unmarked tests, `-n N --dist loadfile`. B: `render_alone` tests, `-n 0`.
  C: `perf`, `-n 0`. D (full only): `soak`, `-n 0`. A phase passes only with exit code 0 and
  at least one test that ran (its JUnit report); empty or all skipped is a failure. Never `worksteal` for the tier: it hands single tests to workers, and every worker
  that gets a test of a module starts that module's driver again.
- **A mixed module pays its driver twice.** Its parallel tests start the module fixture's
  driver in phase A and its alone tests start it again in phase B. That is the price of
  judging a bound on a driver that ran alone.
  Split by the fixture or scenario that costs, not by its reader (#1053): the ground's
  keep-alive scenarios, which sample memory, have a driver of their own, so the picture tests
  run in A. Two tests that start the same child with the same arguments share a module
  fixture.
- **A warm Qt cache is a third of the time (#1053).** The render driver's scenarios took 67 s
  in a cold profile and 21 s in a warm one (RTX 4070; WARP 69 / 23 s). The cache is
  `<CacheLocation>` = `<profile>/AppData/Local/python/cache` for a driver child (Qt Quick 3D's
  `q3dshadercache-*`, `qtpipelinecache-*`, `qmlcache`); Qt has no variable for the first, so
  `OGP_RENDER3D_CACHE_DIR` makes that folder a junction to `<dir>/<xdist worker>` (`gw0`
  without workers, so phases B-D continue phase A's first worker;
  `quick3d_render_support.share_qt_cache`, Windows only: on Linux Qt names the location
  after `argv[0]`, not measured). One test process's children already share one profile.
  The runner sets one folder per run; the profile's `rmtree` removes the junction, not the
  cache.
- **The worker default is 3, provisionally (#1053).** Phase A: 681 / 417 / 276 / 272 s at 1-4
  workers; `test_built_materials_render.py` (205 s: 32 fresh sky light probes in
  `render_records`, about 6 s each on the GPU) is its floor. Phase B stays above half of the
  run: the lifecycle matrix and the workspace file are alone by rule.
- **The lock.** An OS-held lock (`msvcrt.locking` on a byte past the process ID the file
  holds, `fcntl.flock` elsewhere) on `~/.ogp-render-tier.lock`: one path whatever `TEMP` is. A
  second start exits with code 2 and names the holder; the OS drops the lock when the holder
  dies, so there is no stale-lock logic, and the file stays. One lock per user profile, not
  across accounts; killing the runner alone (`taskkill /F` without `/T`) frees the lock while
  its children still render: stop the tree. Two render runs on one GPU gave
  20 errors (#1049).
- **A software rasteriser gets one worker** (`QSG_RHI_PREFER_SOFTWARE_RENDERER=1` or
  `LIBGL_ALWAYS_SOFTWARE=1`; on Linux the runner applies `render_env`'s default
  `LIBGL_ALWAYS_SOFTWARE=1` first). CI's Render 3D job stays at `-n 0` (ADR-058).
- **Which test runs alone** — the rule and the exact lists: `tests/unit/test_render_tier_
  declarations.py`. A time, a frame rate, memory or a growth rate; `perf` / `soak`; focus,
  a front window, full screen, maximised / minimised, the screen geometry; above 1920 x 1080,
  a Beauty Board, Ultra; a bounded wait that fails (a hang guard far above the measured time
  does not count). A new test in a render-tier file fails that guard until it is declared.
- **Artifacts per phase and worker.** `$OGP_RENDER3D_ARTIFACTS/[<phase>/]<gw0|…|main>/…`
  (the runner sets `OGP_RENDER3D_PHASE`); a fixed-name report goes
  through `quick3d_render_support.artifact_path(name)`.
- **No Agent API in a driver.** `view3d_capture_driver.main_window_on_plan` switches the
  server off before the window is built (as the workspace gate hook and the selection driver
  do); left on, it bound port 8765 1.5 s after the window.
