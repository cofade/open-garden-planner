# Development Roadmap

## Overview

Current work and delivery status. GitHub issues own the work list; ADRs and the
functional requirements own decisions and capability.

| Phase | Version | Status | Description |
|-------|---------|--------|-------------|
| 1 | v0.1 | ✅ Complete | Foundation: Canvas, drawing, file operations |
| 2 | v0.2 | ✅ Complete | Precision: Image import, calibration, measurement |
| 3 | v0.3 | ✅ Complete | Objects & Styling: Rich objects, textures, layers |
| 4 | v0.4 | ✅ Complete | Plants & Metadata: Plant objects, API, sidebar |
| 5 | v0.5 | ✅ Complete | Export & Polish: PNG/SVG/CSV export, shortcuts, themes |
| Backlog | v0.5 | ✅ Complete | Rotation, vertex editing, annotations |
| 6 | v1.0 | ✅ Complete | Visual Polish & Public Release |
| 7 | v1.1 – v1.6 | ✅ Complete | CAD Precision & Constraints |
| 8 | v1.7 | ✅ Complete | Location, Climate & Planting Calendar |
| 9 | v1.8.4 – v1.8.6 | ✅ Complete | Seed Inventory & Propagation Planning |
| 10 | v1.8.6 – v1.8.12 | ✅ Complete | Companion Planting & Crop Rotation |
| 11 | v1.8.13+ | ✅ Complete | Bed Interior Design, Visual Polish & Advanced 2D Tools |
| 12 | v1.9.0 – v1.10.x | ✅ Complete | Weather & Smart Features |
| 13 | v1.11 – v1.29.1 | ✅ Complete (Packages A–D) | CAD Precision, Smart Features & Agent Integration |
| 14 | v1.24.5 – v1.24.12 | ✅ Complete (epic [#255](https://github.com/cofade/open-garden-planner/issues/255); no v2.0 bump) | 3D Visualization & Sun/Shade |
| 15 | v1.25.0 – v1.27.0 | ✅ Complete (Packages 1–3: [#279](https://github.com/cofade/open-garden-planner/issues/279)/[#281](https://github.com/cofade/open-garden-planner/issues/281)/[#284](https://github.com/cofade/open-garden-planner/issues/284)) | Visual Refresh |
| 16 | — | Future | Platform & Community |
| 17 | v1.29.10 – v1.37.0 | ✅ Complete (L0–L7; epic [#383](https://github.com/cofade/open-garden-planner/issues/383)) | Living Garden 3D |

## Current work

No roadmap phase is active. Open work is tracked in GitHub issues; the current themes are:

| Theme | Open issues | Why it matters |
|-------|-------------|----------------|
| Store/MSIX readiness | #375 | Distribution and user-data safety on the second channel. |
| 3D rendering quality and performance | #744 | The 3D view's trust and frame budget. #744's Ultra SSR/photo-blur crash has a workaround (TD-041). |
| Documentation before advertising | #939 | The user-facing documents describe today's product before it is shared. |
| Garden Assistant (epic #1280) | #1286–#1291, #1340 | Continue the remaining access controls and capabilities, plus a persistent toolbar entry point. ADR-092 accepted (#1281); engine and wiring shipped in v1.55.14 (#1282, #1283); the read-only dock and provider preferences shipped in v1.55.21 (#1284, #1285). |

This table is a pointer, not a tracker. Each issue owns its scope and acceptance criteria.

### Post-Phase 17 packages

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| In review | Follow-up package: constraints, ridges, 3D pattern angle and guard scans (#1335, #1334, #1333, #1332, #1330, #1328, #1327) | Ridge materialisation on a roof-style change with synchronous 2D repaint; 3D deck/raked-sand relief follows the 2D pattern angle; deterministic minimal constraint conflicts with canonical dialog rows and Cancel cleanup; component-scoped conflict scans and one command replay order; solver-controlled selected followers on multi-select drag; whole-tree guard scans filter text before parsing. | ADR-012/046/061/071 addenda; §8.10.4, §8.12, §8.29.12; FR-EDIT-23/27/30, FR-3D-BUILT-09; PF-CAN-88/89, PF-DOM-37/38, PF-L3D-60, PF-TST-47 |
| ✅ | Garden Assistant read-only chat dock and provider preferences (#1284, #1285) | Read-only chat dock and provider setup. | v1.55.21; [PR #1338](https://github.com/cofade/open-garden-planner/pull/1338); ADR-092; §8.41; FR-ASSIST-01–06 |
| ✅ | Canvas preview, building roofs/ridges, rigid constraints and 3D fill/raised-bed materials (#1315, #1316, #1317, #1318, #1319, #1320, #1322) | Live canvas-size preview in New Project and Canvas Size; greenhouse roof style and pitch with transparent glass roof; garage and tool-shed linked ridges with legacy materialisation; rotation-aware rigid constraint solving, atomic trial checks and joint point-on-edge drag; constrained polygon vertex editing under overlays; 2D pattern angle/scale/offset in 3D ground bake and surfaces; independent raised-bed soil and frame materials with matte textured 3D soil. | v1.55.20; [PR #1326](https://github.com/cofade/open-garden-planner/pull/1326); ADR-012/046/059/065/071 addenda; §8.9, §8.12; FR-CANVAS-06, FR-EDIT-23/27/28/29, FR-3D-BUILT-01b/02, FR-SNAP-10, FR-AGENT-52/93; PF-CAN-86/87, PF-DOM-36 |
| ✅ | Tree scaffold stability and tomato/pepper blossom & fruit calendar (#1310, #1311) | One tree scaffold per seed across independent 2 % height/radius forge buckets; tomato and pepper blossom recipes, sprites and crop-sized low-shaded 3D blossoms, readable oblate/elongated fruit and fruit held through the crop cycle's first fall frost. | v1.55.19; [PR #1321](https://github.com/cofade/open-garden-planner/pull/1321); ADR-064 addendum 15, ADR-040 addendum; §8.29.11, §8.22; FR-3D-FORGE-05/20 |
| ✅ | Plant growth curves & 2D/3D size consistency (#1309) | Qt-free calibrated Gompertz + PCHIP per-dimension growth curves, optional pruning caps, interactive Growth Curve Editor, unified 2D/3D/shadow/panel plan-date sizing and Agent API parity. | v1.55.18; [PR #1313](https://github.com/cofade/open-garden-planner/pull/1313); ADR-037 addendum; FR-SUN-08/20, FR-AGENT-41; PF-CAN-85 |
| ✅ | Seasonal 2D plant sprites (#839) | The plan, example previews and visual exports follow the 3D plant calendar. | v1.55.17; [PR #1307](https://github.com/cofade/open-garden-planner/pull/1307); ADR-040 addendum; §8.22; FR-PLANT-ART-06 |
| ✅ | #962 | Plan surroundings in 2D and 3D, raised balconies and roof terraces, exterior shadows and agent controls | v1.55.16; [PR #1306](https://github.com/cofade/open-garden-planner/pull/1306); ADR-093; FR-3D-GROUND-11, FR-SUN-19, FR-AGENT-117 |
| ✅ | Garden Assistant engine and wiring (#1282, #1283) | Embedded provider engine, tool integration and app lifecycle. | v1.55.14; [PR #1303](https://github.com/cofade/open-garden-planner/pull/1303); ADR-092; §5, §6 |
| ✅ | Agent parity (#810, #826) | Shared operations, MCP tools, parity gates and real-client scenarios | v1.55.15; PR #1302; ADR-084; §8.38 |
| ✅ | 3D crown form, forged wood, habits and open-sky package (#1233, #1234, #1235, #1236, #1237) | Shoot-attached crowns with real roots, gaps, depth and LOD1/LOD2 sharing (#1233, FR-3D-FORGE-15); one wood part with soil flare, fork collars, species bark, LOD0-only budgeted rings and exact soil bottom (#1234, FR-3D-FORGE-16); willow, Japanese maple, apple and cherry habits with stable size buckets and no double droop (#1235, FR-3D-FORGE-17); batched recipe leaf templates with folded normals, per-organ phase and unbiased anchors (#1236, FR-3D-FORGE-18); vertex-only bounded open-sky depth without shader or season-payload changes, plus re-based #805 stripes and paired GPU evidence (#1237, FR-3D-FORGE-19) | v1.55.13; [PR #1300](https://github.com/cofade/open-garden-planner/pull/1300); ADR-064 addendum 14; §8.29.11; FR-3D-FORGE-15–19 |
| ✅ | 3D low-sun shadow gate and AO flat bias (#1012) | Restored the flat AO bias from 1.4 to 1.0 cm (the owner's matched 1.4-vs-1.0 comparison showed no visible fascia difference; the bare-ground motion gate passes at 0.121 px against the 0.15 bound, fitted time-lapse 0.371 <= locked 0.458); restored the foliage stripes gate to its documented 1920 x 1080 size and recorded the 1280 x 720 1.258x residual; temporary Pillow CVE-2026-137940 audit waiver with Pillow 13.0.1+ as the removal trigger | v1.55.12; [PR #1298](https://github.com/cofade/open-garden-planner/pull/1298); ADR-059 addendum; §8.29.4; PF-L3D-26/33; PF-CI-12 |
| ✅ | Welcome-dialog, guard-scan and closure package (#1278, #1294, #1176, #809) | Welcome dialog stays open when New Project or Open Project is cancelled and closes only after the action completed (#1278, PF-UI-46); workspace-gate and date-field guard scans filter text before parsing and walk each tree once, medians 7.26 s → 0.32 s and 5.33 s → 0.33 s (#1294, PF-TST-47); #1176 closure evidence (all 12 planted routes self-tested, no existing baseline key raised, widened keys documented in the audit); #809 4K Save Photo verified on the RTX 4070 through the real Save Photo handler: complete 4K at normal load, under a local GPU-loaded LLM and after release, QHD fallback with warning at 530 MB GPU headroom, refusal with no file at 198 MB, no reset or hang | v1.55.11; [PR #1295](https://github.com/cofade/open-garden-planner/pull/1295); ADR-084 addendum; §8.10.4, §8.29.15; PF-UI-46, PF-TST-47 |
| ✅ | 3D plant realism and parity-completeness package (#1231, #1238, #1242, #1243; P1-10 of #1176) | Oak and birch branching habits with one LOD-shared primary plan, LOD0 fine twigs, thickest-child continuation, leader-apex taper, side-branch socket cap and bare/summer direction in every seed (#1231, FR-3D-FORGE-11); cupped cabbage, loose lettuce, frilled kale and ribbed chard three-rail rosette whorls with rounded tips, recipe-over-profile traits, no diamond filler anywhere and 17 of 17 distinct shared-rosette buffers (#1238, FR-3D-FORGE-12); conifer boughs with narrow folded primary cores, single-triangle pine needles at every LOD with cylindrical normals (bare inner twigs, conical whorled needle-tufted apex over a 0.84 h trunk, broad umbrella lower crown, uniform scale solved for pine only), fanned secondary sprays, smoothstep trunk collar, trunk-hugging fans, per-spray wind phase and sRGB-clamped palette (#1242, FR-3D-FORGE-13, PF-L3D-56/57); sculpted LOD0 tulip/crocus two-ring cups and daffodil hollow trumpets attached to smoothly bent scapes, economical LOD1/LOD2 and unchanged phenology (#1243, FR-3D-FORGE-14); G4 completeness rules in the agent-parity gate, `species_record_data`/`gallery_category` GUI-only operation-parameter rename and the PR-mode `GUI_ONLY_KWARGS` label gate (#1176 P1-10, owner `agent-parity-exemption` label applied) | v1.55.10; [PR #1277](https://github.com/cofade/open-garden-planner/pull/1277); ADR-064 addenda 10-13, ADR-084 addendum; §8.29.11, §8.38; FR-3D-FORGE-11-14 |
| ✅ | 3D, shade and parity follow-up package (#1177, #1273, #804, #855, #806, #831, #1271, #1061) | GUI-only-by-design list guarded entry by entry against G7 with P1-1's closing evidence (#1177); carried owner state as a drift-guarded carrier table, warm unseen-engine takeover both ways, cloudy horizon reports instead of aborting, and the unseen pacer measured on WARP (#1271 items 1-3; item 4 recorded on WARP with no other hardware available, closing #1271/#1061); ground ponds show the plan's water picture with plan-space ripples and soft sky/cloud reflection (#1273); one date per frame in a recorded year tour with `pace_regrowth` off (#804); porous Hours-of-Sun plans counted per transmittance group, boundary cells settled exactly, opaque union once (#855); `NIGHT_SKY_CURVE` 0.45 measured at 1280 × 720 (#806); photo-mode preview at a 1080p-equivalent internal height (#831) | v1.55.9; [PR #1275](https://github.com/cofade/open-garden-planner/pull/1275); ADR-059/069/070/072/084 addenda; §8.29, §8.29.6, §8.29.16, §8.38; FR-3D-BUILT-04, FR-3D-LOOK-12, FR-3D-PHOTO-01, FR-3D-TOUR-01, FR-SUN-13; PF-CAN-83, PF-E3D-43, PF-L3D-54/55 |
| ✅ | Water, lawn, forge and library package (#1223, #947, #1246, #1230, #1232, #767, #1144; partial #1061) | The opening 3D view frames tall plants (ground share + height-inclusive frustum, ADR-059 addendum); capture preflight splits GPU and system-commit headroom (#1061 partial, ADR-072 addendum; remaining bullets in #1271); pond-edge reed and floating water lily with notched-pad 2D and flat-pad 3D forms, plus the pond as a non-soil plant parent whose water surface lifts its plants (#947, ADR-014/031 addenda, FR-PLANT-29); lawn blades group into natural tufts (ADR-059 addendum, FR-3D-GROUND-10); forge shape/LOD/visual/live-cost controls with active-display visible frame gaps and the updated water-lily baseline (#1230, FR-3D-FORGE-09); protected seasonal blossom/fruit budgets (#1232, ADR-064 addendum 9, FR-3D-FORGE-10); user library in Documents with one-time migration and `.ogplib` export/import, MSIX update measured 1.55.7 -> 1.55.8 (#767, ADR-073 addendum, FR-FILE-09/FR-LIB-09/FR-AGENT-114); #1144 pan-step cost passed on the RTX 4070 (2026-12-10 two runs; final head 2026-12-16), owner accepted RTX 4070 confirmation 2026-12-16 (no RTX 3090 available) | v1.55.8; [PR #1272](https://github.com/cofade/open-garden-planner/pull/1272); ADR-014/031/059/064/072/073 addenda; §8.10, §8.11, §8.19, §8.29.11/12 |
| ✅ | Backlog fixes & parity gates package (#1267, #1266, #1255, #1256, #1258, #1254, #1260; P1-11/P1-12 of #1176) | Pinned Gantt header and frost labels; open-polyline hit-test stroke; Properties panel Position/Size, drawing tools and drag/drill-down routed through operations with real-field tests and honest G1 counts; widened `g7_v2` and `G2_flat_writes` parity scans under new baseline sections; #1254/#1260 verified | v1.55.7; [PR #1269](https://github.com/cofade/open-garden-planner/pull/1269); ADR-084 addendum; §8.38; §8.9.23; FR-AGENT-18; TD-043 audit |
| ✅ | Agent-parity routing package (#1252, #1259; verified #1254, #1256, #1258, #1260; partial #1255) | `delete_object` takes `delete_contained_plants` (FR-AGENT-113), and a drawn polyline plus the constraints its snaps emitted are ONE undo step through `create_object` (two G7 and one G1 baseline entries retired); the four "already satisfied" issues are verified with file references and kept open for the owner; #1255's Position field deferred with its design | [PR #1263](https://github.com/cofade/open-garden-planner/pull/1263); v1.55.5; ADR-084 addendum; §8.38; FR-AGENT-113; TD-043 audit |
| ✅ | Plant regions and routing-health package (#1262, #1249-#1251, #1257) | Frost anchors, first-frost availability and the re-anchored Arizona calendars (ADR-014 addendum, ADR-091, FR-TASK-10); the UI plan region in the location dict, advisory region badges and the opt-in filter (FR-PLANT-27); the additive Agent API region fields and opt-in filter (FR-AGENT-112); vertex and curve handles routed through `set_vertex` / `add_vertex` / `delete_vertex` / `set_curve_geometry` with `register_curve_edit` deleted (G1 32/23/10 -> 31/16/8); the serial-suite teardown sender cleanup (PF-TST-46) | [PR #1265](https://github.com/cofade/open-garden-planner/pull/1265); v1.55.6; ADR-091/014/084 addenda; §8.31, §8.40, §8.38, §8.9.23; FR-TASK-10, FR-PLANT-27, FR-AGENT-112 |
| ✅ | Backlog truth & tooling package (#1034, #1037, #1198; partial #1109, #1176, #1177, #1182, #375) | The repo-native reference graph and its CI gate (ADR-090), the pitfall-file decision (ADR-061 addendum), the allow-list label gate and the Fable review's P2 notes (ADR-084 addendum), the regions model (ADR-091, FR-PLANT-27, FR-TASK-10, FR-AGENT-112, follow-ups #1249-#1251; #1252 is the delete_object follow-up), the Authenticode triggers (ADR-044), the coverage-map trial job (ADR-085 addendum), and the measured Agent API context cost (README, #1182) | [PR #1253](https://github.com/cofade/open-garden-planner/pull/1253); v1.55.4; ADR-090/091, ADR-044/061/084/085 addenda; §8.38, §8.19 |
| ✅ | Render truth & resilience package (#1226, #1083, #1084; P1-9 of #1176) | The date-tour flight-end cancellation regression, the ground soak's first measured cycle after its driver warm-up, the G2 edit-latency sleeping-display guard, the forge driver's private Qt cache, and the operation-site gate | v1.55.3; [PR #1228](https://github.com/cofade/open-garden-planner/pull/1228); ADR-084 addendum; §8.10.8, §8.38; PF-TST-45 |
| ✅ | 3D palm form and agent result package (#1209, #1135, #1225; partial #1084, #1144, #1061) | 3D palm form, plant LOD reach, and type-change results. | v1.55.2; [PR #1224](https://github.com/cofade/open-garden-planner/pull/1224); ADR-037/064/084 addenda; FR-3D-PLANT-09, FR-3D-FORGE-02/03, FR-AGENT-40; §8.10.8 |
| ✅ | Backlog truth & polish package (#1212, #1134, #1219, #1218, #1215, #1029) | The mulch `slow_ok` case, `list_anchors` curve wording, staged Custom Plant Library edits with a retry ledger, audited ERA5 example climates and a frost-date preview, the custom-recipe P2 follow-ups, and the remaining SVG export polish (editable clipped strokes, `textLength`, badge fallback) | v1.55.1; [PR #1221](https://github.com/cofade/open-garden-planner/pull/1221); ADR-066/076/084/089 addenda; FR-AGENT-52/66, FR-EXAMPLE-15, FR-SUN-18, FR-LIB-08, FR-RECIPE-08, FR-EXP-09 |
| ✅ | Backlog package (#1133, #1158, #1171, #1172, #1173, #1179, #1180, #1193, #1206, #1213) | `scale_polygon`, `TANGENT` constraint, `export_shopping_list_pdf`, `lookup_location_climate`, `set_3d_camera`, `place_plant` + 1-step drawn house, `record_3d_tour` saved tour/time-lapse/quality & `TourDialog` wiring, `delete_object` description fix, inline-suppression shrink-only gate, Custom Plant Library multi-select bulk delete, deferred initial-fit zoom flake fix, and pre-header geocoding deadline transport | v1.55.0; [PR #1217](https://github.com/cofade/open-garden-planner/pull/1217); ADR-084/088 addenda; FR-AGENT-107–111, FR-GEO-10; §8.11.9 |
| ✅ | Custom 3D plant recipes (#1040, part 1) | A validated layered `traits3d_override` on the species or specimen, `set_plant_recipe` / `list_plant_archetypes`, the Properties panel's 3D Recipe section and a 2D palette tint; the leaf/blossom templates and the bundled neem/orchid tree remain | v1.54.2 (Part 1); [PR #1201](https://github.com/cofade/open-garden-planner/pull/1201); ADR-089; FR-RECIPE-01–07 |
| ✅ | Background-image mixed-selection drag (#1188, follow-up of #1170) | The image's move is built by the operation's helper inside the selection's one undo step; copies get fresh image ids, and duplicate ids are repaired on load; a mid-gesture lock is refused | v1.53.1; [PR #1200](https://github.com/cofade/open-garden-planner/pull/1200); ADR-084 addendum; §8.9.23; PF-CAN-82 |
| ✅ | Soil test kit mode and one numbered scale (#1190, #1191, follow-up of #1169) | A kit record stays kit (the stored `mode` is the only record kind), one numbered `KIT_LEVEL_SCALES` table (K 0–4), a shared Lab-to-Kit conversion, a blank Add form and a stale-editor guard | v1.53.2; [PR #1202](https://github.com/cofade/open-garden-planner/pull/1202); ADR-036/084 addenda; FR-SOIL-02, FR-AGENT-102/103/106; PF-UI-45 |
| ✅ | Plan georeference and satellite binding (#1041, Part 1) | One WGS84 anchor per plan, ground-control calibration, north lock, four agent tools and automatic satellite binding; georeferenced files are format 1.5 | v1.52.0; [PR #1079](https://github.com/cofade/open-garden-planner/pull/1079); ADR-086; FR-GEO-01–07, FR-AGENT-105 |
| ✅ | Georeference dialog, cursor GPS readout and opt-in address lookup (#1041, Part 2) | File > Set Georeference edits the anchor, scale, rotation and north lock as one `set_georeference` undo step; the status bar shows the cursor's latitude and longitude on a georeferenced plan; an opt-in Google lookup fills the fields from an address, with a consent tick, a GUI-only prepare operation and no MCP tool | v1.54.1; [PR #1197](https://github.com/cofade/open-garden-planner/pull/1197); ADR-088; FR-GEO-08–10; §8.19 |
| ✅ | USDA PLANTS symbols and the Arizona lower-desert species (#1042) | 158 of 164 bundled species carry an importer-set USDA symbol (`Echinocactus grusonii` is not in PLANTS), and 41 Arizona lower-desert records ship with five-locale names and provenance. Eleven draw their own species sprites (the cacti and agaves among them), four use an explicit category sprite (both palms, Roselle, Texas Sage), and the other 26 use their item's category look; the cacti also forge their own ribbed 3D form (#1196) | v1.53.0; [PR #1196](https://github.com/cofade/open-garden-planner/pull/1196); ADR-014 addendum; §8.39 |
| ✅ | Arizona lower-desert species verification (#1199) | The 41 records' pH, hardiness zone, mature size, water, pollination and days to maturity checked against cited Arizona, USDA and secondary extension sources; every checked field is cited per species or marked uncertain, and the corrected pH ranges and footprints drive the warnings and spacing rings | v1.53.3; [PR #1205](https://github.com/cofade/open-garden-planner/pull/1205); ADR-014 addendum; PROVENANCE.md |
| ✅ | Fable-review P0/P1 follow-ups (#1168, #1169, #1170, #1174, #1175, #1181) | Custom-library species editing, laboratory (ppm) soil tests, background-image move, locked-layer protection for carried and pasted objects, one agent file-path policy, and six corrected tool descriptions; four new tools (225 with this package) | v1.51.0; [PR #1189](https://github.com/cofade/open-garden-planner/pull/1189); ADR-084 addenda; FR-AGENT-101–104 |
| ✅ | Backlog package (#1117, #1112, #1125, #1146, #1145, #1141, #1131; partial #1029, #1109) | Agent site, history, validation, curve and read-back fixes, screen-relative alignment, group-member constraint refusal, solid axis-aligned clipped-stroke editability and badge sizing, and local coverage-map selection | v1.50.3; [PR #1185](https://github.com/cofade/open-garden-planner/pull/1185); ADR-036/076/084/085 addenda, FR-AGENT-24/33/34/42/100 |
| ✅ | Backlog fixes, constraint solver and reviewer tooling (#1033, #1062, #1132, #1148, with partial #855, #1061, #1083, #1084, #1144) | Bounded saves on Windows, public constraint solving, requirements-first review, PowerShell guidance, and 3D and render-test fixes | v1.50.1, [PR #1178](https://github.com/cofade/open-garden-planner/pull/1178), PF-LIF-14, PF-PRC-12, PF-E3D-42 |
| ✅ | Backlog bugs, CI/render stability & quality gates (#1068, #1071, #1072, #1080, #1082, #1092, #1113, #1116, #1123, #1126, #1127, #1128, #1139) | Lock-position locked-layer lookup, SYMMETRY satisfaction check, ANGLE feasibility/collinearity + fail-closed conflict scan + EQUAL full-anchor check, export_dxf bridge timeout & wall-clock guard speedup, DeviceCoordinateCache on sun heatmap overlay, main-exit window/QThread teardown + faulthandler, nested-ungroup GC pin, workspace pan-step toolbar-reflow compensation, slow_ok ceiling + shared-cache/warm-hook purity guards, affected_tests/guard_marker follow-ups, and docs/06 Mermaid repairs + parse gate | v1.47.1; [PR #1140](https://github.com/cofade/open-garden-planner/pull/1140) |
| ✅ | Bug-fix & follow-up package (#1073, #1085, #1090, #1096, #1100, #1102, #1106, #1111, #1114, #1115, #1118, #1119) | Properties-panel position clamp & write-back, coarse gravel contrast & single-source gravel color i18n, rectangle hedge-section reload fix, Claude Code MCP remove argv fix, release-classification PR-title & lock hardening, lazy source-index warming, shared sun-toolbar wiring, scene SIP ownership audit, expanded guard-marker coverage and fixed render-tier timing false positives, and pinned Berlin timezones in sun/3D tests | v1.45.1; [PR #1129](https://github.com/cofade/open-garden-planner/pull/1129); §8.10.19 |
| ✅ | Community contributions by @well-noted (#1043, #1044; partial #1046) | Agent API site measurement and object height tools, a plant spacing ring that no longer keeps a plant off the plan edge, and gravel colours with a packed-stone texture (the Mulch surface of #1046 followed in PR #1203) | v1.44.0; PRs #1074, #1076, #1078; FR-AGENT-33/34/35, FR-SNAP-13, FR-TEX-06 |
| ✅ | Mulch ground surface with chip relief (#1046) | Mulch is a polygon ground-surface type with its own tool and gallery entry, four mulch types plus Custom, a bounded 3D bark-chip relief, lawn cut-outs around the chips (including their spill and holes), raised-covering cuts, and an agent-creatable `MULCH` type; the other half of #1046 | v1.54.0; [PR #1203](https://github.com/cofade/open-garden-planner/pull/1203); ADR-087; FR-MULCH-01–04; §8.29 |
| ✅ | Test suite latency (#1049: #1051–#1060) | CI split into test partitions with a parallel render tier, a shared source index and a guard marker with affected-test selection, shared geometry builds, a per-test duration budget, lazy settings resets, sun-stepping and example-plan logic without the main window, gallery thumbnails rendered on first use, and documents-only pull requests running the guard set | v1.43.6; PRs #1064, #1070, #1081, #1086, #1087, #1089, #1093, #1101, #1103, #1104, #1105; ADR-058 addendum, ADR-085; §8.10.4 |
| ✅ | 3D backlog package (#475, #736, #808, #888, #895, #971, #972, #974, #1013; partial #806, #809, #831, #1012) | Tiled captures with exact borders, an agent's 3D picture while the owner stays in 2D, a graphics-memory pre-flight and refused lost-device frames, bloom in the frost-free season with per-plant flower budgets and blossom trees as a flower cloud, the plan's own moon with lit windows, an opening view framed by the plan's ground with one turf tone, a narrower haze band toward a low sun, a twilight fill in the sky's colour, butterflies at the flowers, a level-of-detail hold band, a legend-true sun-hours drape and trees that cast from their crown on a bare trunk | v1.43.4; [PR #1050](https://github.com/cofade/open-garden-planner/pull/1050); ADR-034/048/059/063/064/069/070/072 addenda; FR-3D-LOOK-10–13, FR-3D-FORGE-08, FR-SUN-16 |
| ✅ | 2D canvas follow-ups and Smart Symbol removal (#845, #850, #873, #1009, #1022) | Group rotation as one undo step, Smart Symbols removed with old plans opening as groups, one sprite bitmap per species whatever its turn plus a next-level idle prefetch, bounded huge names/text notes (verification), and repeated SVG pictures written once with `<use>` | v1.43.3; [PR #1030](https://github.com/cofade/open-garden-planner/pull/1030); ADR-032/075/076 addenda; FR-GROUP-01; §8.9.14, §8.9.22, §8.37; PF-CAN-64, PF-CAN-73/74/75 |
| ✅ | 2D sun study truth and map legibility (#830, #852, #1007, #1008, #1026) | A parasol as a raised canopy, a glasshouse's frame alone with glass counted as sun, no dark cell under a plant, one region-seam rule for the weighted map, hour-label boxes that cannot touch each other or an object, one device-cached contour layer, and a clock-pinned sun-toolbar test | v1.43.2; [PR #1027](https://github.com/cofade/open-garden-planner/pull/1027); ADR-059 addendum; FR-SUN-13/15/16/17; §8.29.6; PF-CAN-71/72 |
| ✅ | v1.43.0 follow-up sweep (#1004, #1006, #1014, #1015, #1018, #1020; partial #1012) | The native-pixel oracle measures its paint regions and no longer reproduces the 2026 report; a forge-admission cap and `Rig.settle` wait on state, not duration; one `items_retired` counter on the `EngineSink` protocol with the recording double on the adapter's reuse rule; `Workspace.at_rest()`; a scene residual is mapped into a child's parent frame for every caller; the snow/herb/upload render-tier gates re-measured | v1.43.1; [PR #1024](https://github.com/cofade/open-garden-planner/pull/1024); ADR-060/069 addenda; §8.10.9; PF-CAN-67/70 |
| ✅ | Plant Grid follow-ups (#1001, #1003, #1005, #1017) | Typed units-aware size/column-spacing/extent, snapped move/resize/rotate/size handles, a Qt-free grid-geometry module, one viewport-overlay placement owner, grouped-grid bed links in the same undo step, and a stable native-pixel settle | v1.43.0; [PR #1021](https://github.com/cofade/open-garden-planner/pull/1021); ADR-082 addendum; FR-PLANT-25; §8.9.21; PF-CAN-67/70 |
| ✅ | GPU memory and frame budget (#531, #534, #598, #667) | A regrown 3D part keeps its Model (in-place geometry reload) and only items that lost a Model count towards a cache release; the seasonal scrub sends one float64 buffer and touches only changed seasonal parts; the wind soak is an assertion again; the G7 soak keeps the product's random hash seed | v1.42.1; [PR #1016](https://github.com/cofade/open-garden-planner/pull/1016); ADR-069 addenda, ADR-064 addendum; §8.10.9, §8.29.11 |
| ✅ | Plant Grid (#1002) | Toolbar tool that places a rectangular species grid with move, resize, rotate, one plant size and a species preview, committed in one undo step and optionally grouped; contributed by tanclin (Discussion #983) | v1.42.0; [PR #1000](https://github.com/cofade/open-garden-planner/pull/1000); ADR-082; FR-PLANT-25; §8.9.21 |
| ✅ | 3D showcase follow-ups (#941, #943, #944, #949, #954, #955, #956, #960, #966, #992) | Two-anchor autumn colours, year-round seasonal grass, a stored plan weather, domed rocks, moss and raked sand with per-stone cuts, a board fence, umbrella Scots pine and a long-hedge leaf budget, a dwarf palm, a pergola climber, part-turn orbits and Ultra window reflections | v1.41.3; [PR #998](https://github.com/cofade/open-garden-planner/pull/998); ADR-059 addendum, ADR-064 addendum 2, ADR-070/072 addenda; FR-3D-PLANT-05–08, FR-3D-GROUND-09, FR-3D-BUILT-10–13, FR-3D-LOOK-09, FR-3D-LIVE-10, FR-3D-TOUR-05 |
| ✅ | Plant seasonal truth & forge stability (#948, #963, #969, #970, #973, #995, #996) | Green canopy tip weight, post-fit LOD2 spread pin, bulb leaf windows and scapes, 2 % size-bucketed forge cache with exact scaling, ripening phases, far crop patches, synchronous regrowth meshes without v0 downgrade, and smooth playback guards | v1.41.2; [PR #994](https://github.com/cofade/open-garden-planner/pull/994); ADR-064 addendum; FR-3D-FORGE-01/02/03/05/06/07, FR-3D-LIVE-01; §8.29.11; PF-L3D-37/38 |
| ✅ | 3D materials, lighting & built-world polish (#883, #884, #887, #894, #953, #957, #958, #959, #961, #965) | Ultra SSR roughness floor and translucent water reflections, per-surface linear albedo scaling, slate shingle / masonry / SSAO polish, resting live shadow fit, cool sky-tinted night fill, raised-bed fill materials, rounded flush natural pond shores, flat-roof modern bungalow, matte pebbles/compost, clean 3D ground borders, startup toolbar reflow and updated modern/wildlife examples | v1.41.1; [PR #990](https://github.com/cofade/open-garden-planner/pull/990); ADR-059 addendum; FR-3D-BUILT-02–04, FR-3D-LOOK-01/03/06 |
| ✅ | Backlog package: locale docs, tabbed Preferences, per-quantity units and 2D truth (#987, #986, #907, #876, #764; partial #852, #855, #667) | Five-locale docs gate, five-tab scrollable Preferences, per-quantity unit profile with provisional Canada (mixed) preset, smooth hours-of-sun map fill with 1.3× label clearance and theme-contrasting mismatch badge, trimmed open-frame shade reach, detection-only Claude Desktop proof, and soak seed plumbing | v1.41.0; [PR #989](https://github.com/cofade/open-garden-planner/pull/989); ADR-081, ADR-059 addendum; FR-MEAS-08–10, FR-SUN-13, FR-SUN-15, FR-UI-PREF-01 |
| ✅ | French locale and reference points (#553, #666) | French application and installer, plus named reference points for snapping and measurement | v1.40.13; [PR #985](https://github.com/cofade/open-garden-planner/pull/985); ADR-080; FR-I18N-13, FR-REF-01–06 |
| ✅ | Plant catalogue and export resolution (#850, #931, #942, #964, #967, #968) | Pictures written at the page's own resolution instead of the canvas's raster level, per-round performance evidence, a green Norway maple, a May-flowering rhododendron, bamboo genus matching, and bloom hardiness read from the species record | v1.40.12; [PR #980](https://github.com/cofade/open-garden-planner/pull/980); ADR-014 addendum, ADR-061 addendum; FR-EXP-02; PF-CAN-68 |
| ✅ | Plan truth, CAD precision and documentation (#828, #829, #945, #875, #976) | Plan time zone and Today reset, selection-scoped split with raised-bed frames, CAD Esc follow-ups, xdist crash evidence, and current product documentation | v1.40.11; [PR #981](https://github.com/cofade/open-garden-planner/pull/981); ADR-053 addendum, ADR-075 addenda 4 and 5, ADR-079; FR-SPLIT-01/02, FR-SUN-04, FR-TOOL-ESC-01; PF-DOM-35 |
| ✅ | Plant gallery and 2D plan reliability (#951, #950, #946, #862, #879, #861, #866, #880) | Plant browsing, roof styles, repaint coverage, live theme and example plans | v1.40.10; [PR #978](https://github.com/cofade/open-garden-planner/pull/978); ADR-037, ADR-076; §8.4 |
| ✅ | 2D canvas, sun overlay & export fixes (#846, #847, #849, #851, #854, #873, #919, #928) | BSP-indexed labels, bounded selected dense polylines & text notes, sun-shadow outline compensation & scrub deferral, 300-dpi/SVG contour pens, anti-moire zoom fills | v1.40.8; [PR #936](https://github.com/cofade/open-garden-planner/pull/936); §8.37; PF-CAN-64–66 |
| ✅ | 3D render verification (#885, #886, #892, #893) | Flat shadow samples, unobstructed sunset samples, per-phase board watchdogs and explicit foliage driver teardown | v1.40.7; [PR #937](https://github.com/cofade/open-garden-planner/pull/937); §8.10.8 |
| ✅ | Canvas editing precision (#840, #841, #843, #844, #853, #867, #872, #874) | Geometric anchors, screen-sized handles, contained labels/tags, fixed plan text size and a clear balcony note | v1.40.6; [PR #934](https://github.com/cofade/open-garden-planner/pull/934); ADR-076 editing addendum |
| ✅ | Recovery and test reliability (#797, #897, #916, #921, #922, #923) | Complete autosaves, bounded selection notifications, portable CPU raster tests, a cheaper full translation gate, and measured Qt guidance | v1.40.5; [PR #932](https://github.com/cofade/open-garden-planner/pull/932); ADR-003 addendum; §8.10.18; PF-CAN-40 |
| ✅ | Canvas repaint package (#848, #877, #878, #927; partial #847) | Canvas repaint caches and unmeasured sun diagnostics | v1.40.4; [PR #926](https://github.com/cofade/open-garden-planner/pull/926); §8.27, §8.37, ADR-076 addendum |
| ✅ | Package #768–#776 | Parametric glasshouse and pergola, Smart Symbols retirement, sprite orientation, layers-panel fixes | v1.37.9; [PR #779](https://github.com/cofade/open-garden-planner/pull/779); ADR-032 addendum; FR-3D-BUILT-01a–01c |
| ✅ | Package #681/#664/#771 | Monthly dependency refresh, scene-wide split along a line, group drill-down | v1.37.10; [PR #783](https://github.com/cofade/open-garden-planner/pull/783); ADR-075; FR-SPLIT, FR-DRILL |
| ✅ | Package 2D visual polish (#698, #782, #784–#796, #836) | Sharp sprites and fills, a cheap repaint with the sun overlay, quiet spacing warnings, legible labels, true exports, theme and locale fixes, examples in a showcase state, a key for the hours-of-sun map | v1.38.0; [PR #838](https://github.com/cofade/open-garden-planner/pull/838); ADR-076, ADR-077; §8.36, §8.37 |
| ✅ | Package 3D visual polish (#687, #716, #719, #734, #737, #743, #798–#803, #805, #807) | Grass on the meadow, built parts that look like their material, tiled roofs, sharp low-sun shadows in stills, a clean horizon, a steady day lapse with a twilight fill, wind that shows, publishable tour video with an eased orbit, tours kept in the plan | v1.39.0; [PR #882](https://github.com/cofade/open-garden-planner/pull/882); ADR-059 and ADR-072 addenda |
| ✅ | Example plans and repository showcase (#940, #564) | Thirteen bundled examples, each on its own day with a hint layer and a stored camera tour; five species; flowers before the last frost; a 3D flower meadow; a README with a download button and pictures taken from the shipped plans | v1.40.9; [PR #975](https://github.com/cofade/open-garden-planner/pull/975); ADR-066 addendum; FR-EXAMPLE-01–14; follow-ups #941–#950, #953–#974 |
| ✅ | Package plan truth & reports (#663, #856–#860, #863–#865, #868–#871, #899) | Plan north, the plan date on every date-driven surface, one identity for an opened example, task row text, status-bar room, locale numbers, harvest units, PDF legend/plant-list, print grid/order and the shopping-list paginator | v1.39.1; [PR #903](https://github.com/cofade/open-garden-planner/pull/903); ADR-037/066/076/077 addenda; ADR-062; FR-SUN-14, FR-EXAMPLE-11, FR-TASK-01/04; §8.20, §8.31, §8.33, §8.36 |
| ✅ | Measurement units (#673) | Metric / Imperial (US) display and input | v1.40.0; [PR #908](https://github.com/cofade/open-garden-planner/pull/908); ADR-078; FR-MEAS-07 |
| ✅ | Small follow-ups (#904, #909, #842, #905, #881) | Annotation cancellation, bed rotation borders, plant-header layout and frozen-inventory guard | v1.40.1; [PR #913](https://github.com/cofade/open-garden-planner/pull/913); ADR-004 addendum |
| ✅ | Tour and video reliability (#889, #890, #891, #896) | Bounded MP4 tables, safe delivery and shutdown reporting, saved-orbit validation, tour locale coverage | v1.40.2; [PR #915](https://github.com/cofade/open-garden-planner/pull/915); ADR-072 addendum; FR-3D-TOUR-02/04 |

### Phase 16: Platform & Community (future)

- Plugin system for extensibility
- Community template sharing / marketplace
- Irrigation planning and drip-system design
- Cost estimation and advanced budget tracking
- Cross-platform packaging (macOS, Linux)

## Delivery index

All phases 1–15 and 17 are complete; Phase 16 is future. Patch-release detail lives
in GitHub releases; this index keeps one row per story or package with its durable
reference. Phase 17 has its own top-level section because the wiki includes it.

### Phase 1: Foundation (v0.1) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-1.1 | Create new project with specified dimensions | v0.1 |
| ✅ | US-1.2 | Pan and zoom the canvas smoothly | v0.1 |
| ✅ | US-1.3 | Draw rectangles and polygons on the canvas | v0.1 |
| ✅ | US-1.4 | Select, move, and delete objects | v0.1 |
| ✅ | US-1.5 | Save project to file and reopen it | v0.1 |
| ✅ | US-1.6 | Undo and redo actions | v0.1 |
| ✅ | US-1.7 | See cursor coordinates in real-time | v0.1 |
| ✅ | US-1.8 | Application displays OGP logo icon | v0.1 |
| ✅ | US-1.9 | GitHub repository displays banner image | v0.1 |

### Phase 2: Precision & Calibration (v0.2) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-2.1 | Import a background image (satellite photo) | v0.2 |
| ✅ | US-2.2 | Calibrate the image by marking a known distance | v0.2 |
| ✅ | US-2.3 | Toggle a grid overlay | v0.2 |
| ✅ | US-2.4 | Snap objects to the grid | v0.2 |
| ✅ | US-2.5 | Measure distances between any two points | v0.2 |
| ✅ | US-2.6 | See area/perimeter of selected polygons and circles | v0.2 |
| ✅ | US-2.7 | Adjust background image opacity | v0.2 |
| ✅ | US-2.8 | Lock the background image to prevent moving it | v0.2 |
| ✅ | US-2.9 | Draw circles by clicking center then a rim point | v0.2 |

### Phase 3: Objects & Styling (v0.3) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-3.1 | Add property objects (house, fence, path, etc.) | v0.3 |
| ✅ | US-3.2 | Set fill color for objects | v0.3 |
| ✅ | US-3.3 | Apply textures/patterns to objects | v0.3 |
| ✅ | US-3.4 | Set stroke style (color, width, dash pattern) | v0.3 |
| ✅ | US-3.5 | Add labels to objects displayed on canvas | v0.3 |
| ✅ | US-3.6 | Organize objects into layers | v0.3 |
| ✅ | US-3.7 | Show/hide and lock layers | v0.3 |
| ✅ | US-3.8 | Copy and paste objects | v0.3 |

### Phase 4: Plants & Metadata (v0.4) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-4.1 | Add plant objects (tree, shrub, perennial) | v0.4 |
| ✅ | US-4.2 | Set plant metadata (species, variety, dates) | v0.4 |
| ✅ | US-4.3 | Search for plant species from online database | v0.4 |
| ✅ | US-4.4 | Create custom plant species in library | v0.4 |
| ✅ | US-4.5 | View plant details in properties panel | v0.4 |
| ✅ | US-4.6 | Add garden beds with area calculation | v0.4 |
| ✅ | US-4.7 | Filter/search plants in project | v0.4 |
| ✅ | US-4.8 | Organized sidebar with icon-based tool panels | v0.4 |
| ✅ | US-4.9 | Resize objects by dragging handles | v0.4 |

### Phase 5: Export & Polish (v0.5) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-5.1 | Export plan as PNG in various resolutions | v0.5 |
| ✅ | US-5.2 | Export plan as SVG | v0.5 |
| ✅ | US-5.3 | Export plant list as CSV | v0.5 |
| ✅ | US-5.4 | Keyboard shortcuts for all common actions | v0.5 |
| ✅ | US-5.5 | Light and dark mode switch | v0.5 |
| ✅ | US-5.6 | Welcome screen with recent projects | v0.5 |
| ✅ | US-5.7 | Auto-save periodically | v0.5 |
| ✅ | US-5.8 | Professional SVG icons for all drawing tools | v0.5 |

### Backlog: Core Editing Enhancements ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-B.1 | Rotate objects (free + 15 degree snap) | v0.5 |
| ✅ | US-B.2 | Edit polygon vertices (move, add, remove) | v0.5 |
| ✅ | US-B.3 | Vertex coordinate annotations on selection | v0.5 |

### Phase 6: Visual Polish & Public Release (v1.0) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-6.1 | Rich tileable textures for all materials | v1.0 |
| ✅ | US-6.2 | Illustrated SVG plant rendering (hybrid approach) | v1.0 |
| ✅ | US-6.3 | Drop shadows on all objects (toggleable) | v1.0 |
| ✅ | US-6.4 | Visual scale bar on canvas | v1.0 |
| ✅ | US-6.5 | Visual thumbnail gallery sidebar | v1.0 |
| ✅ | US-6.6 | Toggleable object labels on canvas | v1.0 |
| ✅ | US-6.7 | Branded green theme (light/dark variants) | v1.0 |
| ✅ | US-6.8 | Outdoor furniture objects | v1.0 |
| ✅ | US-6.9 | Garden infrastructure objects | v1.0 |
| ✅ | US-6.10 | Object snapping & alignment tools | v1.0 |
| ✅ | US-6.11 | Fullscreen preview mode (F11) | v1.0 |
| ✅ | US-6.12 | Internationalization (EN + DE, Qt Linguist) | v1.0 |
| ✅ | US-6.13 | Print support with scaling | v1.0 |
| ✅ | US-6.14 | Windows installer (NSIS) + .ogp file association | v1.0 |
| ✅ | US-6.15 | Path & fence style presets | v1.0 |

### Phase 7: CAD Precision & Constraints (v1.1 – v1.6) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-7.1 | Measure tool snap to object anchors (centers + edges) | v1.1 – v1.6 |
| ✅ | US-7.2 | Distance constraint data model & solver | v1.1 – v1.6 |
| ✅ | US-7.3 | Distance constraint tool (dedicated toolbar tool) | v1.1 – v1.6 |
| ✅ | US-7.4 | Dimension line visualization (FreeCAD-style, toggleable) | v1.1 – v1.6 |
| ✅ | US-7.5 | Constraint solver drag integration (chain propagation) | v1.1 – v1.6 |
| ✅ | US-7.6 | Constraints manager panel | v1.1 – v1.6 |
| ✅ | US-7.7 | Numeric position input (editable X, Y in properties) | v1.1 – v1.6 |
| ✅ | US-7.8 | Numeric dimension input (editable width/height/radius) | v1.1 – v1.6 |
| ✅ | US-7.9 | Horizontal/Vertical alignment constraints | v1.1 – v1.6 |
| ✅ | US-7.10 | Angle constraints | v1.1 – v1.6 |
| ✅ | US-7.11 | Symmetry constraints | v1.1 – v1.6 |
| ✅ | US-7.12 | Construction geometry (helper lines, not in exports) | v1.1 – v1.6 |
| ✅ | US-7.13 | Draggable guide lines | v1.1 – v1.6 |
| ✅ | US-7.14 | Linear array placement | v1.1 – v1.6 |
| ✅ | US-7.15 | Grid array placement | v1.1 – v1.6 |
| ✅ | US-7.16 | Circular array placement | v1.1 – v1.6 |
| ✅ | US-7.17 | Coincident constraint (merge two anchor points) | v1.1 – v1.6 |
| ✅ | US-7.18 | Parallel constraint (two edges stay parallel) | v1.1 – v1.6 |
| ✅ | US-7.19 | Perpendicular constraint (two edges at 90°) | v1.1 – v1.6 |
| ✅ | US-7.20 | Equal size constraint (same radius/width/height) | v1.1 – v1.6 |
| ✅ | US-7.21 | Fix in place / Block constraint (pin object permanently) | v1.1 – v1.6 |
| ✅ | US-7.22 | Horizontal/Vertical distance constraints (1D dimensional) | v1.1 – v1.6 |
| ✅ | **US-7.23** | **FreeCAD-style constraint toolbar with full icon set** | v1.1 – v1.6 |

### Phase 8: Location, Climate & Planting Calendar (v1.7) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-8.1 | GPS location & climate zone setup | v1.7 |
| ✅ | US-8.2 | Frost date & hardiness zone API lookup | v1.7 |
| ✅ | US-8.3 | Auto-update notification & one-click installer download | v1.7 |
| ✅ | US-8.4 | Plant calendar data model | v1.7 |
| ✅ | US-8.5 | Planting calendar view (tab) | v1.7 |
| ✅ | US-8.6 | Dashboard / today view | v1.7 |
| ✅ | US-8.7 | Tab-based main window architecture | v1.7 |

### Phase 9: Seed Inventory & Propagation Planning (v1.8) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-9.1 | Seed packet data model | v1.8.4 |
| ✅ | US-9.2 | Seed viability database | v1.8.4 |
| ✅ | US-9.3 | Seed inventory management panel | v1.8.4 |
| ✅ | US-9.4 | Seed inventory tab view | v1.8.4 |
| ✅ | US-9.5 | Propagation planning (pre-cultivation) | v1.8.5 |
| ✅ | US-9.6 | Seed-to-plant manual linking | v1.8.6 |

### Phase 10: Companion Planting & Crop Rotation (v1.8.6 – v1.8.12) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-10.1 | Companion planting database | v1.8.6 |
| ✅ | US-10.2 | Companion planting visual warnings | v1.8.7 |
| ✅ | US-10.3 | Companion planting recommendation panel | v1.8.8 |
| ✅ | US-10.4 | Whole-plan compatibility check | v1.8.9 |
| ✅ | US-10.5 | Crop rotation data model | v1.8.11 |
| ✅ | US-10.6 | Crop rotation recommendations | v1.8.11 |
| ✅ | US-10.7 | Season management & plan duplication | v1.8.12 |

### Phase 11: Bed Interior Design, Visual Polish & Advanced 2D Tools (v1.8.x) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-11.1 | Plant-Bed Parent-Child Relationship | v1.8.x |
| ✅ | US-11.2 | Plant Spacing Circles & Overlap Warnings | v1.8.x |
| ✅ | US-11.3 | Square-Foot Grid Overlay | v1.8.x |
| ✅ | US-11.5 | Expanded Fill Pattern Library | v1.8.x |
| ✅ | US-11.6 | Plant Illustration Expansion & Style Refresh | v1.8.x |
| ✅ | US-11.7 | Minimap / Overview Panel | v1.8.x |
| ✅ | US-11.8 | Free Text Annotation Tool | v1.8.x |
| ✅ | US-11.9 | Auto Area Labels | v1.8.x |
| ✅ | US-11.10 | Callout / Leader Line Annotations | v1.8.x |
| ✅ | US-11.11 | Group / Ungroup | v1.8.x |
| ✅ | US-11.12 | Boolean Shape Operations | v1.8.x |
| ✅ | US-11.13 | Array Along Path | v1.8.x |
| ✅ | US-11.14 | Ellipse Drawing Tool | v1.8.x |
| ✅ | US-11.15 | Offset Tool | v1.8.x |
| ✅ | US-11.16 | Trim / Extend Tool | v1.8.x |
| ✅ | US-11.24 | Find & Replace Objects | v1.8.x |

### Phase 12: Weather & Smart Features (v1.9.0 – v1.10.x) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-12.1 | Weather forecast widget in Dashboard | v1.9.0 – v1.10.x |
| ✅ | US-12.2 | Frost alert & plant-aware warnings | v1.9.0 – v1.10.x |
| ✅ | US-12.3 | DXF export | v1.9.0 – v1.10.x |
| ✅ | US-12.4 | DXF import | v1.9.0 – v1.10.x |
| ✅ | US-12.5 | Multi-page PDF export | v1.9.0 – v1.10.x |
| ✅ | US-12.6 | Shopping list generation | v1.9.0 – v1.10.x |
| ✅ | US-12.7 | Pest & disease log | v1.9.0 – v1.10.x |
| ✅ | US-12.8 | Succession planting | v1.9.0 – v1.10.x |
| ✅ | US-12.9 | Garden journal (map-linked notes) | v1.9.0 – v1.10.x |
| ✅ | US-12.10 | Soil health tracking & amendment calculator | v1.9.0 – v1.10.x |
| ✅ | US-12.11 | Smart amendment composition + library toggle | v1.9.0 – v1.10.x |

### Phase 13: CAD Precision Boost — Package A (v1.11.0) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | A1 | Relative coordinate input `@dx,dy` (status bar + cursor overlay) | v1.11.0 |
| ✅ | A2 | Polar coordinate input `@dist<angle` | v1.11.0 |
| ✅ | A3 | Midpoint + intersection snap modes, View-menu toggles | v1.11.0 |
| ✅ | A4 | Dynamic Input cursor-anchored overlay | v1.11.0 |

### Phase 13: CAD Precision Boost — Package B (v1.12.0) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | B1 | Cubic Bezier pen tool (drawing only; placed-curve editing → US-B9) | v1.12.0 |
| ✅ | B2 | 3-point Arc tool (collinear → polyline fallback) | v1.12.0 |
| ✅ | B3 | Fillet (`Shift+F`) + Chamfer (`Shift+C`) corner editors | v1.12.0 |
| ✅ | B4 | Nearest-point fallback snap | v1.12.0 |
| ✅ | B5 | Perpendicular snap from active tool's `last_point` | v1.12.0 |
| ✅ | B6 | Tangent snap onto circles + arcs from `last_point` | v1.12.0 |
| ⛔ | B7 | Paper Space MVP — dropped; see the ADR-023 note and the [old Paper Space chapter](https://github.com/cofade/open-garden-planner/blob/a0ea633c07e40da9bb4912ec1f9b09b24f57d4a6/docs/functional-requirements.md#L466) | — (dropped) |

### Phase 13: Smart Features — Package C (v1.17.0) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | C1 | Harvest tracking / yield log (#188) — per-plant/bed log + garden-wide dashboard — see FR-HARVEST | v1.17.0 |
| ✅ | C2 | Task management & reminders — unified Tasks tab (#188) — see ADR-029 | v1.17.0 |

### Phase 13: Agent Integration — Package D (MCP Server) ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | D1 | Read, query, render, export, resources and read-analysis prompts over the embedded loopback MCP server. | v1.22–v1.24; ADR-033/034; FR-AGENT-06…12 |
| ✅ | D2 | Token-gated writes: create, move, resize, rotate, species, beds, layers, history, geometry escape hatches. | v1.26–v1.27; ADR-036; FR-AGENT-14…22 |
| ✅ | D3 | Domain tools and prompts: companions, succession, calendar/tasks, soil amendments. | v1.28–v1.29.1; ADR-045; FR-AGENT-23…28 |

### Package F — Permaculture & Polyculture ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | F1 | Permaculture layers and plant-function tags. | v1.30.0; ADR-054/055; FR-PLANT, FR-GUILD, FR-LAYER-10 |
| ✅ | F2 | Plant guilds, templates and diagnostics. | v1.30.0; ADR-054/055 |
| ✅ | F3 | Sun requirement vs computed hours of sun. | v1.30.1; ADR-056 |
| ✅ | F4 | Plan timeline and shared date/sun controls. | v1.30.17; ADR-062 |
| ✅ | F5 | Offline examples and portable templates. | v1.33.0; ADR-066 |

### Package G — Plant Data Quality & Attribution ✅ Complete

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | G1 | Data licences and attribution. | v1.28.1 |
| ✅ | G2 | Plant profile header and external links. | v1.28.1 |
| ✅ | G3 | Permapeople companion data and cache. | v1.28.1 |
| ✅ | G4 | Plant favourites and named collections. | v1.29.7; PR #421 |

### Phase 14: 3D Visualization & Sun/Shade ✅ Complete (v1.24.5 – v1.24.12)

No v2.0 release: the phase shipped as patch releases and the major-version framing is retired.

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | US-E1 | Solar position engine. | ADR-037; FR-SUN-01 |
| ✅ | US-E2 | Object height property and resolver. | ADR-037; FR-SUN-02 |
| ✅ | US-E3 | 2D analytic shadow overlay and sun controls. | ADR-037; FR-SUN-03/04 |
| ✅ | US-E4 | Hours-of-sun heatmap. | ADR-037; FR-SUN-05 |
| ✅ | US-E5 | 3D engine spike — GO on PyQt6-3D. | ADR-038 |
| ✅ | US-E6 | 3D view MVP. | ADR-038; FR-SUN-06 |
| ✅ | US-E7 | First-person walkthrough. | ADR-038; FR-SUN-07 |
| ✅ | US-E8 | Growth over time. | ADR-037; FR-SUN-08 |
| ✅ | US-E9 | Asset-forge dev tooling. | ADR-040; §8.22 |

### Phase 15: Visual Refresh ✅ Complete (v1.25.0 – v1.27.0)

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | 1 | Themed iconography and modernized chrome. | ADR-039; FR-UI-THEME, FR-UI-ICON |
| ✅ | 2 | Plant illustration redesign (Lush Sprite). | ADR-040; FR-PLANT-ART |
| ✅ | 3 | Object sprites, textures and iconography. | ADR-042; FR-OBJ-ART, FR-TEX, FR-ICON-3C |

## Phase 17: Living Garden 3D (✅ L0–L7 complete)

Since L1, the 3D view is the Qt Quick 3D workspace in the main window (Plan / 3D / Split); L0 is complete with a GO, and L1–L7 are complete.

| Status | ID | Scope | Version / reference |
|--------|----|-------|---------------------|
| ✅ | L0 | Proof of Beauty — GO on Qt Quick 3D. | ADR-048 |
| ✅ | L1 | New engine, workspace, sky, ground bake, default flip. | v1.30.14; ADR-059/060 |
| ✅ | L2 | Analyze in 3D — drapes, probe, sun path, cutaway. | v1.31.0; ADR-063 |
| ✅ | L3 | Plant Forge — procedural species models and LOD. | v1.32.0; ADR-064 |
| ✅ | L4 | Built world complete — roofs, paths, 24 object builders. | v1.34.0; ADR-065 |
| ✅ | L5 | Living garden — playback, weather look, particles, lights. | v1.35.0; ADR-070 |
| ✅ | L6 | Director's cut — photo mode, tours, video, render tool. | v1.37.0; ADR-072 |
| ✅ | L7 | Sky 6.12 — Qt 6.12 and optional atmosphere sky. | v1.36.0; ADR-048 addendum |

## Dev Infrastructure

Project-wide infrastructure that is independent of product user stories.

| Status | ID | Scope | Notes |
|--------|----|-------|-------|
| ✅     | DI-1 | SAST pipeline (Bandit) | HIGH-severity scan in CI |
| ✅     | DI-2 | Repository audit 2026-10 | Findings reconciled; epic #392 closed; living debt register §11.3 |
| ✅     | DI-3 | i18n blind-spot hardening | Unique keys, shared `active_language()`, full-tree ruff; ADR-045 addendum |
| ✅     | DI-4 | Serialization & data integrity | Annotations, clipboard, placeholders/UUIDs, atomic loading; §11.3/§11.4 |
| ✅     | DI-5 | CI and release hardening | Locked deps, type budgets, coverage floors, protected checks; ADR-050 |
| ✅     | DI-6 | Wiki sources and community policies | Repository-owned sources and offline checks; ADR-051 |

## Roadmap conventions

Completed rows are one line. Current work carries acceptance criteria only while it is open.
Detailed delivery evidence lives in the GitHub release, the ADR/FR and the issue; do not add it here.
See `ogp-docs-and-writing` for the writing rule.
