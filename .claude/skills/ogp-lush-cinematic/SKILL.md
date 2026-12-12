---
name: ogp-lush-cinematic
description: "The art-direction contract for Open Garden Planner's 3D mode ('Lush Cinematic', Phase 17 / ADR-048) and the shared knowledge base of the ogp-3d-creator and ogp-3d-reviewer agents. Load when: building or reviewing anything that shows up in the 3D view (plants, buildings, ground, sky, light, shadows, materials, post-processing, camera shots); producing or judging a Beauty Board; choosing colours, roughness, light colour or exposure; deciding whether a 3D look is 'done'; or recording owner feedback on a render. Contains the truth-before-beauty gates, the style table, measured light rigs per mood, material value ranges, foliage rules, the Beauty Board procedure, the review rubric with severities, the spike's artifact→fix log and the owner taste log."
---

# ogp-lush-cinematic reference guide

Read the scope/introduction and the relevant reference below **before acting**.
All rules in the references remain binding. Read method/runbook sections for
the task; load historical case studies only when the symptom matches. Search
the index by subsystem, issue or symptom. Do not infer current delivery status
from dated measurements. New lessons belong in a new reference and index row.

| Topic / symptom | Reference |
|---|---|
| Lush Cinematic — the 3D art-direction contract | [Read](references/000-lush-cinematic-the-3d-art-direction-contract.md) |
| 1. Truth before beauty (non-negotiable) | [Read](references/001-1-truth-before-beauty-non-negotiable.md) |
| 2. Style table | [Read](references/002-2-style-table.md) |
| 3. Light rigs per mood (*spike* values, `look_for` / `sun_light` / `sun_state` of the spike's `runner.py`, frozen in `tests/data/l0_spike_reference.json`) | [Read](references/003-3-light-rigs-per-mood-spike-values-look-for-sun-light-sun-state-of-the-spike-s-runner.md) |
| 4. Material value ranges (PBR, roughness 0–1) | [Read](references/004-4-material-value-ranges-pbr-roughness-0-1.md) |
| 5. Beauty Board procedure | [Read](references/005-5-beauty-board-procedure.md) |
| 6. Review rubric (the reviewer agent's checklist) | [Read](references/006-6-review-rubric-the-reviewer-agent-s-checklist.md) |
| 7. Spike artifact → fix log (keep growing) | [Read](references/007-7-spike-artifact-fix-log-keep-growing.md) |
| 8. Owner taste log (append-only, newest last) | [Read](references/008-8-owner-taste-log-append-only-newest-last.md) |
| Owner gravel rim correction (29 October 2026) | [Read](references/009-owner-gravel-rim-2026-10-29.md) |
| The living garden — weather, dew and life values (L5) | [Read](references/010-living-garden-weather-l5.md) |
| The atmosphere sky — values and open taste questions (L7) | [Read](references/011-atmosphere-sky-l7.md) |
| Photo mode and tours — the values (L6) | [Read](references/012-photo-mode-and-tours-l6.md) |
| Low-sun shadow edges — steps, lit teeth, streaks and the `--stairs` probe (#734) | [Read](references/013-low-sun-shadow-edges-734.md) |
| The living garden's polish — occlusion under cloud, snow on built tops, leaves, lamp pools, no dew mist (#687) | [Read](references/014-living-garden-polish-687.md) |
| A tour video good enough to publish, and the orbit that films it — how to measure, the numbers, promo settings (#807) | [Read](references/015-review-grade-video-and-the-promo-orbit-807.md) |
| The atmosphere sky at the painted horizon — profile and deck anchor (#716, #719) | [Read](references/016-atmosphere-horizon-716-719.md) |
| The meadow's grass — one ground shader, the texture, its variation and the owner's open-ground switch (#798) | [Read](references/017-meadow-grass-798.md) |
| Foliage in motion, the leaves' stripes and the autumn crown — the wind's values, AO not acne, the leaf-size options, why the autumn crown is muddy (#800, #805) | [Read](references/018-foliage-wind-leaf-stripes-and-autumn-800-805.md) |
| What built parts are made of — surfaces (roughness, specular), the roof's 2D tiles, wall pictures, the hue gate against a part's own specular-free frame, the pond's glint (#801, #803) | [Read](references/019-built-materials-801-803.md) |
| Flowers in bloom — counted by the crown's surface, on their wood, double-sided petals, a bulb's flowers above its leaves, opening one by one, a precocious bloomer's leaves, how to measure a flower (#940) | [Read](references/020-flowers-in-bloom-940.md) |
| Built-material stability, night fill, resting live shadow fit and built-world polish — Ultra SSR roughness floor, linear albedo scale, water SSR decoupling, roof/wall detail, resting shadows, night fill, raised beds, natural ponds, modern flat-roof houses (#883–#965) | [Read](references/021-materials-lighting-built-polish-883-965.md) |
| A plant's season at distance and through growth — a stable green-canopy tip weight, a sparse LOD2 crown's spread, a bulb's leaf window and dormant scapes, 2 % forge buckets with exact stretching, fruit ripening one by one, far crop patches beyond 45 m (#948, #963, #969, #970, #973) | [Read](references/022-plant-season-at-distance-and-growth-948-973.md) |
| The flower cloud, flowers in proportion to the plant, #940's loose ends — the owner's cloud shares, the flower triangle cap by own wood and foliage, the UV contract, the frost ramp, the swaying door, wedge discs, olive twigs, panicles and trusses, magnolia tepals (#971, #972, #974) | [Read](references/023-flower-cloud-and-flowers-in-proportion-971-974.md) |
| The night of the plan's own moon — the production night values (key by phase, night sky's own light, readability floor, twilight into a darker night with the day frames kept), the disc and stars, lit windows, how to judge a night (`--night`, survey vs eye level) (#806) | [Read](references/024-night-of-the-plans-own-moon-806.md) |
| The opening view, turf, the kettle and the bark; the weather's sky and the twilight's colour — the plan fills the view, one turf tone for meadow and lawn, smooth lathe normals, bark, a haze band that narrows toward a low sun, a deck with patches, the fill in the dome's colour, the falling leaf's light, partly cloudy's rim, what stays decided (#888, #895) | [Read](references/025-opening-view-turf-weather-twilight-888-895.md) |
| The promo survey's polish - butterflies at the flowers within 1.5 m of their soil with a fore- and hindwing and their own rest poses, the LOD hold band beyond the plant's own reach (the 18 m / 45 m floors are now size-aware, #1225), the sun-hours drape on decking (blend before the tone curve, legend-true colour), the analysis board's forged plants (#808) | [Read](references/026-promo-polish-butterflies-lod-band-drape-on-decking-808.md) |
