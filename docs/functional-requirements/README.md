# Functional Requirements

The functional requirements of Open Garden Planner, one topic file per area.

Every requirement has exactly one prefixed ID, `FR-<PREFIX>-nn`, and every prefix belongs
to exactly one topic file. **This index is generated** by `scripts/generate_doc_indexes.py`
from each file's front matter; do not edit it by hand. To add a requirement, append
`- **FR-<PREFIX>-nn**: …` with the prefix's next free number (table below) to the file that
owns the prefix. A new prefix goes into one file's `prefixes` list. The rules are in the
ADR-083 addendum; `--check` runs in the test suite.

## Topic files

| File | Title | Prefixes | Requirements |
|---|---|---|---|
| [3d/analyze.md](3d/analyze.md) | Analyze in 3D | FR-3D-ANALYZE | 8 |
| [3d/built.md](3d/built.md) | Built world in 3D | FR-3D-BUILT | 16 |
| [3d/forge.md](3d/forge.md) | Plant Forge | FR-3D-FORGE | 20 |
| [3d/ground.md](3d/ground.md) | 3D ground | FR-3D-GROUND | 11 |
| [3d/live.md](3d/live.md) | Living garden | FR-3D-LIVE | 10 |
| [3d/look.md](3d/look.md) | 3D look, sky and motion | FR-3D-LOOK | 13 |
| [3d/photo.md](3d/photo.md) | Photo mode | FR-3D-PHOTO | 3 |
| [3d/plants.md](3d/plants.md) | 3D plants | FR-3D-PLANT | 9 |
| [3d/preparation.md](3d/preparation.md) | 3D scene preparation | FR-3D-PREP | 2 |
| [3d/recipes.md](3d/recipes.md) | Custom plant recipes | FR-RECIPE | 8 |
| [3d/selection.md](3d/selection.md) | 3D selection | FR-3D-SELECT | 5 |
| [3d/tour.md](3d/tour.md) | Camera tours | FR-3D-TOUR | 5 |
| [3d/walk.md](3d/walk.md) | Walkthrough | FR-3D-WALK | 3 |
| [3d/workspace.md](3d/workspace.md) | 3D workspace | FR-3D-WS | 14 |
| [agent-api.md](agent-api.md) | Agent API | FR-AGENT | 118 |
| [assistant.md](assistant.md) | Garden Assistant | FR-ASSIST | 6 |
| [canvas.md](canvas.md) | Canvas | FR-CANVAS, FR-GRID, FR-IMG | 24 |
| [distribution.md](distribution.md) | Distribution | FR-STATS | 4 |
| [editing.md](editing.md) | Drawing and editing | FR-DRAW, FR-EDIT, FR-SPLIT, FR-DRILL, FR-GROUP, FR-TOOL-ESC | 52 |
| [files-export.md](files-export.md) | Files, export and examples | FR-FILE, FR-EXP, FR-IMP, FR-SAFETY, FR-EXAMPLE | 41 |
| [garden-records.md](garden-records.md) | Garden records | FR-SOIL, FR-HARVEST, FR-PEST, FR-JOURNAL, FR-SHOP, FR-TASK | 57 |
| [objects-layers.md](objects-layers.md) | Objects and layers | FR-OBJ, FR-LAYER, FR-STACK, FR-BED, FR-CONTAINER, FR-MULCH | 47 |
| [plants.md](plants.md) | Plants | FR-PLANT, FR-GUILD, FR-LIB, FR-TIMELINE | 47 |
| [precision.md](precision.md) | Precision | FR-SNAP, FR-INPUT, FR-REF, FR-MEAS, FR-GEO | 43 |
| [sun-shade.md](sun-shade.md) | Sun and shade | FR-SUN | 20 |
| [ui-look.md](ui-look.md) | User interface and look | FR-UI, FR-UI-THEME, FR-UI-ICON, FR-UI-PREF, FR-UI-SIDEBAR, FR-ICON-3C, FR-VIS, FR-PLANT-ART, FR-OBJ-ART, FR-TEX, FR-I18N | 80 |

## Prefixes

| Prefix | File | Requirements | Next free ID |
|---|---|---|---|
| FR-3D-ANALYZE | [3d/analyze.md](3d/analyze.md) | 8 | FR-3D-ANALYZE-09 |
| FR-3D-BUILT | [3d/built.md](3d/built.md) | 16 | FR-3D-BUILT-14 |
| FR-3D-FORGE | [3d/forge.md](3d/forge.md) | 20 | FR-3D-FORGE-21 |
| FR-3D-GROUND | [3d/ground.md](3d/ground.md) | 11 | FR-3D-GROUND-12 |
| FR-3D-LIVE | [3d/live.md](3d/live.md) | 10 | FR-3D-LIVE-11 |
| FR-3D-LOOK | [3d/look.md](3d/look.md) | 13 | FR-3D-LOOK-14 |
| FR-3D-PHOTO | [3d/photo.md](3d/photo.md) | 3 | FR-3D-PHOTO-04 |
| FR-3D-PLANT | [3d/plants.md](3d/plants.md) | 9 | FR-3D-PLANT-10 |
| FR-3D-PREP | [3d/preparation.md](3d/preparation.md) | 2 | FR-3D-PREP-03 |
| FR-3D-SELECT | [3d/selection.md](3d/selection.md) | 5 | FR-3D-SELECT-06 |
| FR-3D-TOUR | [3d/tour.md](3d/tour.md) | 5 | FR-3D-TOUR-06 |
| FR-3D-WALK | [3d/walk.md](3d/walk.md) | 3 | FR-3D-WALK-04 |
| FR-3D-WS | [3d/workspace.md](3d/workspace.md) | 14 | FR-3D-WS-15 |
| FR-AGENT | [agent-api.md](agent-api.md) | 118 | FR-AGENT-118 |
| FR-ASSIST | [assistant.md](assistant.md) | 6 | FR-ASSIST-07 |
| FR-BED | [objects-layers.md](objects-layers.md) | 5 | FR-BED-06 |
| FR-CANVAS | [canvas.md](canvas.md) | 6 | FR-CANVAS-07 |
| FR-CONTAINER | [objects-layers.md](objects-layers.md) | 9 | FR-CONTAINER-10 |
| FR-DRAW | [editing.md](editing.md) | 14 | FR-DRAW-15 |
| FR-DRILL | [editing.md](editing.md) | 3 | FR-DRILL-04 |
| FR-EDIT | [editing.md](editing.md) | 30 | FR-EDIT-31 |
| FR-EXAMPLE | [files-export.md](files-export.md) | 15 | FR-EXAMPLE-16 |
| FR-EXP | [files-export.md](files-export.md) | 9 | FR-EXP-10 |
| FR-FILE | [files-export.md](files-export.md) | 9 | FR-FILE-10 |
| FR-GEO | [precision.md](precision.md) | 10 | FR-GEO-11 |
| FR-GRID | [canvas.md](canvas.md) | 5 | FR-GRID-06 |
| FR-GROUP | [editing.md](editing.md) | 1 | FR-GROUP-02 |
| FR-GUILD | [plants.md](plants.md) | 4 | FR-GUILD-05 |
| FR-HARVEST | [garden-records.md](garden-records.md) | 10 | FR-HARVEST-11 |
| FR-I18N | [ui-look.md](ui-look.md) | 13 | FR-I18N-14 |
| FR-ICON-3C | [ui-look.md](ui-look.md) | 6 | FR-ICON-3C-07 |
| FR-IMG | [canvas.md](canvas.md) | 13 | FR-IMG-14 |
| FR-IMP | [files-export.md](files-export.md) | 4 | FR-IMP-05 |
| FR-INPUT | [precision.md](precision.md) | 4 | FR-INPUT-05 |
| FR-JOURNAL | [garden-records.md](garden-records.md) | 8 | FR-JOURNAL-09 |
| FR-LAYER | [objects-layers.md](objects-layers.md) | 10 | FR-LAYER-11 |
| FR-LIB | [plants.md](plants.md) | 9 | FR-LIB-10 |
| FR-MEAS | [precision.md](precision.md) | 10 | FR-MEAS-11 |
| FR-MULCH | [objects-layers.md](objects-layers.md) | 4 | FR-MULCH-05 |
| FR-OBJ | [objects-layers.md](objects-layers.md) | 9 | FR-OBJ-10 |
| FR-OBJ-ART | [ui-look.md](ui-look.md) | 5 | FR-OBJ-ART-06 |
| FR-PEST | [garden-records.md](garden-records.md) | 8 | FR-PEST-09 |
| FR-PLANT | [plants.md](plants.md) | 27 | FR-PLANT-30 |
| FR-PLANT-ART | [ui-look.md](ui-look.md) | 6 | FR-PLANT-ART-07 |
| FR-RECIPE | [3d/recipes.md](3d/recipes.md) | 8 | FR-RECIPE-09 |
| FR-REF | [precision.md](precision.md) | 6 | FR-REF-07 |
| FR-SAFETY | [files-export.md](files-export.md) | 4 | FR-SAFETY-05 |
| FR-SHOP | [garden-records.md](garden-records.md) | 8 | FR-SHOP-09 |
| FR-SNAP | [precision.md](precision.md) | 13 | FR-SNAP-14 |
| FR-SOIL | [garden-records.md](garden-records.md) | 13 | FR-SOIL-14 |
| FR-SPLIT | [editing.md](editing.md) | 3 | FR-SPLIT-04 |
| FR-STACK | [objects-layers.md](objects-layers.md) | 10 | FR-STACK-11 |
| FR-STATS | [distribution.md](distribution.md) | 4 | FR-STATS-05 |
| FR-SUN | [sun-shade.md](sun-shade.md) | 20 | FR-SUN-21 |
| FR-TASK | [garden-records.md](garden-records.md) | 10 | FR-TASK-11 |
| FR-TEX | [ui-look.md](ui-look.md) | 6 | FR-TEX-07 |
| FR-TIMELINE | [plants.md](plants.md) | 7 | FR-TIMELINE-08 |
| FR-TOOL-ESC | [editing.md](editing.md) | 1 | FR-TOOL-ESC-02 |
| FR-UI | [ui-look.md](ui-look.md) | 23 | FR-UI-29 |
| FR-UI-ICON | [ui-look.md](ui-look.md) | 2 | FR-UI-ICON-03 |
| FR-UI-PREF | [ui-look.md](ui-look.md) | 1 | FR-UI-PREF-02 |
| FR-UI-SIDEBAR | [ui-look.md](ui-look.md) | 6 | FR-UI-SIDEBAR-07 |
| FR-UI-THEME | [ui-look.md](ui-look.md) | 3 | FR-UI-THEME-04 |
| FR-VIS | [ui-look.md](ui-look.md) | 9 | FR-VIS-10 |
