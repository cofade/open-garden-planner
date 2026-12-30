# Case study: a materialized shed ridge changed the automatic roof, and a greenhouse had no roof controls (#1316, #1318)

- **Symptom:** A legacy garage or tool shed drawn before #1318 looked right with its
  automatic gable but had no editable ridge handle. A first attempt that gave it a
  `ROOF_RIDGE` with the house's `compute_roof_ridge_endpoints` changed the 3D roof of an
  irregular garage and of a rectangle tool shed on first load. Separately, the Properties
  panel offered no roof shape or pitch on a greenhouse, and a chosen roof style did not
  appear in the 2D plan or in the greenhouse's shadow.
- **Wrong theories:** The shed builders had one automatic ridge rule; the greenhouse was
  not in `BUILDING_KINDS`; the 2D roof painter could reuse the opaque tile painter; a
  stored greenhouse overhang could reuse the building clamp.
- **Key evidence:** `builders/buildings.py` used `bounding_box_ridge` for a garage or
  polygon shed, while `greenhouse_paint` drew fixed glazing bars and the rectangle tool
  shed's sprite uses a vertical (local y) ridge. `roof_style.BUILDING_KINDS` gated both
  the properties rows and the snapshot copy, and `snapshot` copied overhang and lit
  windows by that same predicate. The greenhouse builder returns a framed box only when
  its live ridge matches the box ridge and no style/pitch is set; otherwise it builds
  the shared glass roof. `test_house_roof_ridge.py` showed the rectangle tool shed's
  expected ridge at `(300, 50)-(300, 250)` for a `(100, 50, 400, 200)` outline, while
  the house rule returned the horizontal line.
- **Root cause:** A linked ridge is derived geometry with one rule per building kind,
  and the old automatic roof lines were never represented as editable items. A roof
  style is an additive metadata contract shared by the properties panel, snapshot,
  painters, builders and shadow caster; adding a kind to only one of those read paths
  either hides the controls or lets the picture, model and shadow disagree.
- **Fix:** `core/roof_style.py` gained `ROOF_STYLE_KINDS` (house, garage, tool shed,
  greenhouse), `OVERHANG_KINDS` and `LIT_WINDOW_KINDS` (opaque buildings only), and
  `effective_roof_style`. A greenhouse gets style and pitch in Properties with no
  overhang or lit-window rows; explicit styles/pitches build the shared glass roof with
  the fixed 3.0 cm overhang, and one `paint_greenhouse_roof` draws rectangles and
  polygons alike. `GARAGE_SHED` and `TOOL_SHED` joined `RIDGE_BEARING_KINDS`;
  `roof_ridge_link.local_ridge_endpoints` is the one canonical line (rectangle tool shed
  vertical sprite ridge; garage/polygon shed `bounding_box_ridge` clipped to the outline;
  others the house rule), used by build, update, type change and legacy load.
  `materialize_linked_ridges` runs in the loader's dry-run after ridge-link sanitising,
  skips flat roofs and surviving links, leaves the document clean and persists once.
  The 3D builders prefer the live shed ridge and the sun-study frame caster is keyed by
  greenhouse style and pitch.
- **Lesson:** Adding a kind to a roof/ridge predicate is more than a membership edit:
  reproduce every legacy automatic line in the one local-frame rule, keep the loader's
  derived items in the dry-run list, and walk every consumer of the metadata predicate
  (panel rows, snapshot, 2D paint, 3D builder, shadow cache) together. Pin legacy load
  with a 3D mesh signature before and after, and pin 2D rectangle/polygon parity.
- **3D review round 1 (PR #1326):** The shared glass roof's timber-coloured slab underside
  (`roofs.py` emits it in `style.timber`, which for the glasshouse is `palette.STEEL`)
  survived `_roof_glass_and_frame` as a full-area opaque downward mesh: 94-98 % of the
  `roof` part was an opaque ceiling blocking views through the glass and casting a solid
  sheet shadow at low sun. A pitch-only gable on a natural box also left `_greenhouse_box`
  and became bare frameless glass (losing kerb, mullions, corner posts and door). Fix:
  filter non-glass triangles by `tri_z >= -1e-3` (keep vertical fascia and upward caps,
  drop the downward underside), and route `natural and chosen in (None, GABLE)` through
  `_greenhouse_box(..., pitch_deg=pitch)` so a pitched gable keeps its framed house.
  Pin both with deterministic unit tests over styles/pitches and the L-shape fallback.
