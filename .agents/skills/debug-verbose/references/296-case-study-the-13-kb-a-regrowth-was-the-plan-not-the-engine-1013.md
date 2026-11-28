# Case study: the 13 kB a regrowth was the caches and the plan, not the engine (#1013)

## Symptom
After #531 the held-date gate (20 dated apple trees on `bench_small.ogp`, a regrowth on every
step, `interval_ms=0`, 60 s) still grew committed memory by 0.25-0.27 MB a step, about 13 kB
per regrown tree, with GPU memory flat. #804 (one date per frame) was blocked on it.

## Wrong theories
- "The engine keeps something of every in-place reload (`QQuick3DGeometry` uploads of a new
  size)." A date that bounced inside a summer window regrew every tree on every step
  (1,621 passes, 130,480 reloads in place) and committed memory did not move: 1.10 MB a
  cycle of 122 steps against 1.20 MB with NO buffer handed to Qt (`reload=skip`).
- "The sky rebuilds once a second while the date moves, and each keeps memory." Suspending
  that rebuild changed nothing; and the arm still built 18-19 skies against 23, so it did
  not even isolate the sky.
- "A date step leaks without a regrowth (the light-only arm grew as much)." That arm still
  made 98 regrowth passes and filled the forge cache: it tested nothing.
- "A second-half slope is the steady state." In every run from 1 January 2025 the second
  half began just before a 150-250 MB step at about 95 s, so 11-69 MB a minute measured the
  step.
- "The step is the blossom (the flowers are the biggest part, 1.4 MB a tree at LOD0)." It
  came at the same DATE from two start dates (step ~470 from 1 January, ~320 from 1 June:
  both 2026-04-15/16), and the bench plan has 61 plants whose `planting_date` is
  2026-04-15: they are added to the scene that day.

## Key measurements
```text
first 20 s of a 1 January hold   forge cache 15.0 -> 64.0 MB (its max_bytes), 117 MB growth
tracemalloc arm (400 steps)      traced +80 MB of +107: core/scene3d/mesh.py:76/81 (the forged
                                 meshes the cache holds) 65 MB; second half -3 kB/step
summer bounce 2025-06-10..08-10  real 1.10 MB/cycle (13 cycles), skip 1.20 (14); 0 Models
                                 destroyed, the bytes in live geometry identical every cycle
spring bounce across 2026-04-15  724-1,877 Models destroyed in the hold, 1-3 cache releases
forward 360 s, no plan           real 4.2 / skip 3.1 kB/step from 60 s, 0.5 / 0.4 from 180 s
                                 (3,375 passes, 1,645 reloads of a new size, 2025 -> 2044)
```

## Root cause
A date running on is new content every day: the forge cache fills to its 64 MB cap with a
new 2 % size bucket per tree, the outline memories gain an entry per regrowth pass (up to
4,096), the trees grow, and the plan's own dated plants appear on their planting day.
Divided by the steps of a 60 s run, that reads as "kB per regrowth". A regrowth of the
same plants keeps nothing the instrument can see.

## Fix and lesson
- No product change. The harness gained the arms that split it (`reload=skip`, `trace`,
  `window` bounce, `quality`, `prewarm_s`, the per-cycle
  readings, the Models destroyed inside the hold; `run_gate(plan=None)` leaves the bench plan
  out), and
  `test_regrowing_the_same_plants_on_every_step_keeps_no_memory` pins the bounce.
- #804 (one date per frame) is NOT unblocked by this: a RECORDED year lapse on the bench plan
  grew 960 MB with 33 dates and 1,687 MB with 96 (11-17 MB per extra date, tile uploads 114
  against 216) - a recorder cost, not a regrowth, and not isolated (ADR-069 addendum 4).
- Lessons: (1) a per-step memory figure needs a workload whose content repeats - bounce the
  input inside a window and read memory at the same point of every cycle; (2) read the
  fixture before blaming the engine: a date-keyed step in memory is something in the plan
  that has a date; (3) an arm is only evidence after its own counters show it did what its
  name says (the light-only and no-sky arms did not); (4) a lock that a waiter can break
  makes a measurement shared: record who holds the GPU before and after every arm.
