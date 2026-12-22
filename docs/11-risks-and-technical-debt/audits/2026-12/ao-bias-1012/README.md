# aoBias evidence package - issue #1012

Owner decision (2026-12-10): keep `aoBias` at 1.4 cm pending a visual comparison at
1.4 cm and 1.0 cm for the shadow-edge motion case and the grazing-light fascia case
that motivated #887. This package is that comparison; the current look and gates are
unchanged. The fascia case is a reconstruction on `bench_built.ogp` (the alley between
the house and studio walls at the board's golden-hour sun); #887's original framing is
not in the repository.

- commit: `f43a2b5fe789`, rendered 2026-12-22 10:01:01
- graphics: Direct3D11 · NVIDIA GeForce RTX 4070
- biases: 1.4, 1.0 cm; presets: `high`
- motion board: `bench_small.ogp --stairs` at 1920x1080; fascia board:
  `bench_built.ogp --ao-fascia` at 1280x720
- board runs reused via `--reuse`: yes
- questions: <https://github.com/cofade/open-garden-planner/issues/1012>

### Shadow-edge motion (`--stairs`, preset `high`, 1920x1080, bare ground)

| case | depth band | aoBias 1.4 swim_px | aoBias 1.0 swim_px | current gate |
|---|---|---|---|---|
| orbit - view fit | 0-10 m | 0.216 | 0.121 | <= 0.15 px (1.4: FAIL, 1.0: PASS) |
| orbit - view fit | 10-20 m | 0.106 | 0.095 | <= 0.15 px (1.4: PASS, 1.0: PASS) |
| orbit - fitted map | 0-10 m | 0.278 | 0.222 | - |
| orbit - fitted map | 10-20 m | 0.151 | 0.160 | - |
| held-camera time-lapse - view fit | 0-10 m | 1.400 | 0.458 | - |
| held-camera time-lapse - view fit | 10-20 m | 0.692 | 0.680 | - |
| held-camera time-lapse - fitted map | 0-10 m | 1.558 | 0.371 | fitted <= locked (1.4: FAIL, 1.0: PASS) |
| held-camera time-lapse - fitted map | 10-20 m | 0.571 | 0.511 | fitted <= locked (1.4: PASS, 1.0: PASS) |

Board numbers (all rows): see `summary.json` under `motion`; stills (wobble, streaks, foot) are kept there too. The motion near-edge sheets and clips crop the lower-left 0-10 m shadow edge at 2x nearest-neighbour (the full frames at 640 px panels shrink the 0.1-0.2 px crawl below sight).

These are fresh RTX 4070 measurements; the numbers recorded earlier in the 2026 test docstring/case study were 1.4: 0.213 / 1.38 / 1.55; 1.0: 0.118 / 0.411 / 0.330 (0-10 m orbit-view / time-lapse view / time-lapse fitted). The gate PASS/FAIL verdicts agree.

### Grazing-light fascia/plaster close-up (`--ao-fascia`, `bench_built.ogp`, preset `high`, 1280x720, golden hour)

Luma change from aoBias 1.4 to aoBias 1.0 (sRGB 0-255 codes; negative signed = darker at 1.0):

| frame | full-frame mean abs | wall-strip mean abs | wall-strip mean signed | wall-strip p99 abs | wall-strip max abs | wall-strip px > 3 |
|---|---|---|---|---|---|---|
| 0 | 0.638 | 2.153 | -2.153 | 9.07 | 10.07 | 18858 |
| 1 | 0.624 | 2.152 | -2.152 | 9.07 | 10.43 | 18808 |
| 2 | 0.611 | 2.151 | -2.151 | 9.07 | 10.78 | 18820 |
| 3 | 0.596 | 2.146 | -2.146 | 9.07 | 10.86 | 18811 |
| 4 | 0.578 | 2.141 | -2.141 | 9.07 | 10.86 | 18800 |
| 5 | 0.556 | 2.134 | -2.134 | 9.07 | 10.86 | 18806 |
| 6 | 0.524 | 2.086 | -2.086 | 9.07 | 10.78 | 18162 |
| 7 | 0.479 | 1.960 | -1.960 | 9.07 | 10.78 | 15651 |

Across 8 frames - full frame: mean abs 0.576, mean signed -0.572, worst-frame p99 abs 8.07, worst max 16.14, worst-frame pixels > 3 luma 46730; wall strip: mean abs 2.115, mean signed -2.115, worst-frame p99 abs 9.07, worst max 10.86, worst-frame pixels > 3 luma 18858.
The wall strip is the normalised crop x 48-72 %, y 33-87 % of the frame: the studio wall's left edge. At 1.0 cm it carries the SSAO band; at 1.4 cm it is smooth.

## Files

- `ao_bias_comparison.html` - self-contained side-by-side frame player (open in a browser);
  the near-edge 2x cards and the fascia wall-edge strip are embedded as lossless WebP at
  native size, while the full-frame cards are 640 px WebP for web weight
- `summary.json` - all board metrics, run status, board-reuse flag and fascia delta numbers
- `sheets/` - pixel-exact PNG contact sheets (`motion_zoom_*.png` is the near shadow edge
  at native 2x nearest-neighbour; `fascia_zoom_*.png` is the wall-edge strip at native size)
- `clips/` - matched animated WebP pairs (lossless for the motion near-edge 2x zoom clips
  `motion_zoom_*`; compressed q86 for the full-frame pairs) plus H.264 MP4s when ffmpeg was
  available (lossless RGB H.264 for the zoom clips, CRF 18 yuv420p for the full-frame pairs)

## Reproduce

```bash
venv/Scripts/python.exe scripts/compare_ao_bias.py --out <dir> --biases 1.4,1.0
```
