---
id: ADR-093
title: "Keep plan heights relative to the plot and lower the surroundings"
status: "Shipped in v1.55.16 after owner manual test (2026-12-28; issue #962, PR #1306)."
refs: ["#962", "ADR-037", "ADR-059", "ADR-060", "ADR-084"]
---

# ADR-093: Keep plan heights relative to the plot and lower the surroundings

**Status**: Shipped in v1.55.16 after owner manual test (2026-12-28; issue #962, PR #1306).

## Context

The balcony and roof terrace examples sat in grass. The owner asked for a surface
outside the plot and an elevation above it, including the shadows on that surface.
The plan already has a geographic altitude, object heights, soil levels and saved
camera poses. None of those measures the distance from a balcony down to the street.

## Decision

Store one immutable `core.surroundings.Surroundings` on the canvas scene, alongside
its dimensions. Its optional top-level file key is
`"surroundings": {"kind": "paved", "elevation_cm": 900}`. The three kinds are
`meadow`, `paved` (urban) and `gravel` (soil). Heights are finite numbers from
0 to 10,000 cm inclusive. Serialize heights as floats, normalizing negative zero
to 0.0. A 100 m limit covers thirty or so storeys while bounding
mesh size and shadow travel. This is a relative height independent of site altitude.

Omit the default (level meadow). A missing or malformed pair falls back to this
default. Keep the existing file version, including 1.5 for a georeferenced plan.
Older applications can ignore the property and lose it on resave. A new plan
clears it. A snapshot, autosave, template or season uses the normal project serializer.

Use the rectangular drawing sheet as the plot. A property line is optional and a
plan may contain several. Keep the deck at local height zero and place street level
at minus the selected height. This gives the eye, walk, objects, soil, measurements,
probes and tours the same lift above the street without rewriting their coordinates.
Translating all those consumers separately would also require migrating saved shots.
For positive height, four non-selectable plinth walls connect the sheet to the
outside surface. Their bands suggest storeys without implying measured floors.
The materials of the plot remain the author's choice. The exterior shader supplies
grass, paving joints or granular soil. The 2D background uses a tint over the theme.

For parallel rays the shadow on a plane lower by h is the **unclipped** plot solve
translated by h / tan(sun elevation) along the shadow direction. Project the solid
plinth as well. Remove its shadow from the translated regions before painting to
avoid counting an overlap twice. The opaque sheet covers the interior. This keeps
fence transmission and crown projections, with one caster walk. At night the lower
surface is shaded. The hours map hides the instantaneous overlay on both surfaces.
On a level plan the historical clip still applies. The 3D light casts from real
geometry. The analytical drape, hours map and plant exposure stay on their original
receivers. Adding the elevation to every object's height would incorrectly lengthen
shadows across the deck.

## Consequences

The no-selection Properties panel, Edit menu and both empty-area menus open one
dialog. With no selection, Properties shows both values in the active units.
A right drag orbits or turns the walker. Once a drag turns the view, returning to
the press position cannot open the menu. A right click never selects or probes.
The GUI and the token-gated agent operation execute one `SetSurroundingsCommand`
and reject an invalid or unchanged pair before touching history. The open read
returns both values. Plan revision changes make live and captured views resync.

The two bundled city examples use illustrative heights of 9 m and 15 m.
There is no terrain, neighbouring building model or calculation of loads.
See FR-3D-GROUND-11, FR-SUN-19 and FR-AGENT-117. Tests include
`tests/integration/test_surroundings.py`, `tests/integration/test_agent_plan_setup.py`
and `tests/integration/test_scene3d_ground_render.py`.
