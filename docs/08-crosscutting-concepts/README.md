# 8. Crosscutting Concepts

## 8.1 Coordinate System

**Origin**: Bottom-left corner of canvas (CAD convention)
**Y-axis**: Increases upward (mathematical/CAD convention, not screen coordinates)
**Units**: Centimeters internally, displayed as cm or m based on context

```python
@dataclass
class Point:
    x: float  # centimeters, positive = East/Right
    y: float  # centimeters, positive = North/Up (CAD convention)
    z: float = 0.0  # centimeters, elevation (unused in 2D, ready for 3D)
```

Qt's QGraphicsView uses Y-down screen coordinates. The canvas view applies a transform to flip the Y-axis for display while maintaining the CAD convention in the data model.

## 8.2 Command Pattern (Undo/Redo)

All modifications to the document are wrapped in command objects:

```python
class Command(ABC):
    def execute(self) -> None: ...
    def undo(self) -> None: ...

class MoveObjectCommand(Command):
    def __init__(self, obj: GardenObject, old_pos: Point, new_pos: Point): ...
```

- Every user action that modifies state creates a Command
- Commands are pushed onto an UndoStack (QUndoStack)
- Undo history clears on project close (standard behavior)
- Each vertex operation, property change, etc. is a separate undoable command
- The `CommandManager` is owned by `CanvasView` and shared with `CanvasScene` via `scene.get_command_manager()` so that `QGraphicsItem` subclasses can push commands directly when handling resize, rotation, or vertex-editing interactions
- Operations that change both geometry and position (e.g. scaling from a left handle) must be captured in a single command to avoid requiring multiple undos
- An **Arrange** gesture (Bring to Front/Forward, Send Backward/to Back — issue #338, ADR-043, §8.25) is one `ArrangeItemsCommand`, however many layers or block members it touches; a gesture that changes nothing (already at front/back, no overlapping object to step past) pushes **nothing** onto the undo stack — the seam reports the reason instead (`ui/canvas/arrange.py::build_arrange_command`).
- **A cancelled placement leaves scene and history together** (issue #827): `CanvasView.add_item()` returns the `CreateItemCommand` it executed, and `CommandManager.discard(command)` is the sanctioned way OFF the stack for a gesture that never became a real change. `discard` pops only the exact top command (LIFO identity — a buried or unknown command returns `False` with no mutation), never touches the redo stack, and emits `stack_changed` + `can_undo_changed` but neither `command_executed` nor the history-navigation pair. A tool that removes an item it just created discards **first** and removes the scene item only when the discard succeeded; on refusal the item stays, because scene and history must move together (ADR-004 addendum, PF-PER-29). Every way of finishing a **text** annotation resolves the pending pair — Esc, a tool switch, and a click that starts the next annotation (`TextTool.cancel`); a note with text is committed first (`TextItem.finish_editing`), so a tool switch or a click cannot leave the typed text out of the saved file. Since #904 the **Callout** tool uses the same seam, and since #909 a cancelled placement is net-zero for the document too: `CanvasView.add_cancellable_item()` suppresses only the synchronous creation/withdrawal announcements (`CanvasScene.begin_plan_change_hold`); unrelated writers during editing announce immediately. Editor completion resolves the pending pair, and save/history navigation flush inline annotation editors first. Dirty restoration requires unchanged scene `plan_revision` plus `CommandManager.mutation_serial` and `ProjectManager.dirty_serial` to prove nothing else changed — see the ADR-004 #909 addendum.

## 8.3 Internationalization (i18n)

Qt Linguist remains the runtime format (ADR-008). English is the source language;
English, German, Spanish, Russian, and French are currently shipped. Registration in `SUPPORTED_LANGUAGES` makes
the full source inventory mandatory for that locale. New UI keys require translations
in every registered target locale in the same PR. The required `Test` CI check enforces
this through `scripts/check_translations.py` and the normal pytest suite (#496).
The bundled example plans' **content** is translated for German and Spanish; for
Russian and French the gallery name/description is localized and the plan content
remains English, as the generator's `LANGUAGES` table defines.

The canonical inventory comes from fresh PyQt6 extraction plus audited AST/helper/table
sources in `scripts/i18n_bindings.json`. Qt context, source and disambiguation identify a
key. Neither German nor the English template is the inventory authority. Unknown dynamic
lookups fail; finite table additions grow the inventory without a test-list edit.

Run `scripts/update_translations.py`, fill every target catalog (helper scripts
like `fill_translations.py` provide optional assistance), run `scripts/compile_translations.py`,
then `scripts/check_translations.py` in the locked environment. The updater preserves
translations and marks genuinely removed keys vanished. The checker is read-only and
requires exact active keys, completed nonblank targets, preserved placeholders, matching
compiled files and actual Qt lookup results. Retired records cannot satisfy coverage.
English retains source identities. Identical target text is valid for proper names/units.
Current singular-only compilation rejects plural/variant input until tested support is added.

Full commands, source declaration rules and new-language steps: [translation guide](../TRANSLATING.md).
Latin scientific names, provider/user text and machine identifiers are not catalog prose;
finite bundled common names are extracted from the actual bundled species JSON.

### Locale: the UI language decides (#792, ADR-077)

`core/i18n.load_translator` is the one place that decides the application's locale, and it
makes it Qt's default (`QLocale.setDefault`) before any widget is built — a widget keeps the
locale it was created with. The language decides; the operating system contributes its region
only when it speaks the same language (`de` on an Austrian system is `de_AT`, `en` on a German
one is `en_US`).

- **A number in UI text** is written by `format_decimal(value, decimals)` — never an f-string
  with `:.2f`. `format_trimmed` drops trailing zeros, `format_integer` adds group separators to
  a count. A translated template that carries its precision keeps it and is handed a
  `LocalizedNumber`: `self.tr("{d:.2f} m").format(d=LocalizedNumber(x))`.
- **A month or a day**: `month_abbreviation(m)` for a column header, `format_day_month(date)`
  for a day without its year and `format_short_date(date)` for a whole date in text
  ("7 Jun 2026"; the order is a translated Qt pattern, context `DateFormat`). Never
  `QLocale().toString(date, ShortFormat)`: a numeric day/month pair follows the territory,
  and an English UI on a German system is `en_US` ("6/7/26").
- **A date or time field**: build it inside `ui/date_fields.as_date_field(QDateEdit(...))` or
  `as_time_field(QTimeEdit(...))`. They give ISO (`yyyy-MM-dd`), 24 hours (`HH:mm`), a
  calendar popup and a week that starts on Monday in every language; `without_year=True` is
  the planting calendar's `dd MMM`, `calendar=` a calendar widget of the field's own. No other
  code sets a display format or a week start (`tests/unit/test_date_fields.py` walks the
  source). Date keys stay ISO.
- **A typed or pasted number**: a `QDoubleSpinBox` needs nothing. `ui/number_fields` (installed
  on the application by `main()`) puts a validator in front of the focused field's own, and a
  number with ONE mark has it read as the decimal mark, whether it was typed, pasted with
  Ctrl+V or pasted from the context menu. Free text is read with `parse_decimal`: a sign, ASCII
  digits, at most one mark; it raises `ValueError` for a group separator, an exponent, `nan`
  and `inf`. What the UI shows, it accepts back.
- **`core/i18n.py` imports QtCore only.** Qt-free services ask it for a formatter. Widget code
  for numbers and dates lives in `ui/number_fields.py` and `ui/date_fields.py`;
  `scripts/check_import_boundaries.py` fails when a `QT_CORE_ONLY` module reaches a widget
  module through its eager imports.
- **Machine-readable data keeps a decimal point; a reader-facing picture follows the language.**
  `.ogp`, DXF, CSV and clipboard rows keep a decimal point in every language
  (`tests/integration/test_locale_chrome.py`). An SVG or PDF is a document for a reader: its
  text (an area label, a dimension, the report's positions and totals) follows the UI language
  exactly as the canvas does.
- **In tests** the locale is process-wide state. `conftest._app_locale` starts every test in
  English on a pinned system locale; a test that needs another replaces `i18n._system_locale`
  and calls `load_translator` (the `speak` fixture of `tests/unit/test_app_locale.py`).

Numbers on the canvas (dimension lines, vertex labels, the scale bar, measure and constraint
previews) go through the same formatters. Pitfall: PF-I18-09.

### Translation rules

- **Always use `self.tr("string")`** for every user-visible string in any `QWidget` subclass.
- Strings passed to `CollapsiblePanel(title, ...)` must use `self.tr("title")` at the **call site** (e.g. in `application.py`), because `CollapsiblePanel` is generic and has no context for the title string.
- `QT_TR_NOOP("string")` marks strings for extraction without translating them at that point (used in module-level dicts). Translate them later with `QCoreApplication.translate("ContextClass", string)`.
- Non-`QObject` contexts (e.g. module-level code) use `QCoreApplication.translate("ContextName", "string")`.

### Context menu strings in QGraphicsItem subclasses

`QGraphicsItem` subclasses (e.g. `CircleItem`, `PolygonItem`, `BackgroundImageItem`) are **not** `QObject` subclasses, so `self.tr()` is unavailable or incorrect. Use the shorthand alias at the top of every `contextMenuEvent()`:

```python
def contextMenuEvent(self, event):
    _ = QCoreApplication.translate
    action = menu.addAction(_("ClassName", "String"))
```

**Dynamic toggle labels** (e.g. "Lock Image" / "Unlock Image") must call `QCoreApplication.translate` on **both branches individually** so `pylupdate6` can extract both source strings:

```python
# CORRECT — both strings are extractable by pylupdate6
lock_text = (
    _("BackgroundImageItem", "Unlock Image")
    if self._locked
    else _("BackgroundImageItem", "Lock Image")
)

# WRONG — only one branch is extracted
lock_text = _("BackgroundImageItem", "Unlock Image" if self._locked else "Lock Image")
```

This pattern was systematically applied across all item classes in issues #148/#149.

## 8.4 Theme System

**Single source of truth: [`ui/theme.py`](../../src/open_garden_planner/ui/theme.py)** (ADR-039). Two complete palettes (`ThemeColors.LIGHT`/`DARK`, key parity pinned by `tests/unit/test_theme.py`) feed one generated application stylesheet (`generate_stylesheet`); the preference (light/dark/system) persists in QSettings and applies live via `apply_theme()` — no restart.

### 8.4.1 Color tokens & the no-hex rule

Base/surface/text/border/accent/status tokens include the tinted banner/card surfaces, the urgency yellow and the dynamic-input overlay colors. The plan surface and its drawing colors stay bright in both themes. The surround outside the plan follows the chrome theme (#861).

In System mode, a queued `QStyleHints.colorSchemeChanged` callback reapplies the
published theme after Qt processes its own palette change. The callback checks
the current preference and effective palette, so switching an explicit theme
does not trigger a second restyle. The calendar uses one series color for the
legend and every row state, calibrated to 3:1 on the darkest light row and
lightest dark row.

**The no-hex rule**: widget code never hardcodes a chrome color. Styling comes either from the generated stylesheet (via the dynamic properties below) or from the live-palette helpers `theme_color()` / `theme_qcolor()` / `rgba(token, alpha)`. Enforced mechanically by `tests/unit/test_no_hardcoded_qss_colors.py` — the allowlist is EMPTY and stays that way without an ADR-039-documented reason.

**A widget that paints** (a chart, a ruler, a delegate) reads `theme_qcolor(token)` inside its paint — a module constant is a light picture in the dark theme, which is what the Planting Calendar chart, the soil sparkline and the canvas rulers were (#791). A DATA colour that keeps its hue in both themes (a chart series) goes through `readable_on(color, surface)`, which shades it until it stands out on the theme's surface. The same test file holds a second gate, `PAINTED_LITERALS`: every painted colour literal left in chrome, by file and count, with the reason it is not chrome (drawn on the plan, on paper, on a photo, or data). `palette(...)` in a widget stylesheet is a theme colour since the app owns the palette.

### 8.4.2 Typography & widget roles (dynamic properties)

Styled centrally in the generated stylesheet, assigned via `theme.set_text_role(widget, role, color_role)` (which re-polishes, so post-polish changes apply — the §8.17.6 gotcha):

- `QLabel[textRole="h1"/"h2"/"hint"/"small"/"placeholder"]` — size/weight/style
- `QLabel[colorRole="success"/"warning"/"error"/"info"/"caution"/"disabled"/"secondary"]` — semantic text color (orthogonal to textRole; combinable)
- `QPushButton[buttonRole="primary"/"secondary"]` — accent-branded dialog CTAs (welcome dialog)
- `QPushButton[compact="true"]` — a button in a row, a header or a table, via `theme.set_compact(button)` (§8.4.5)
- `QLineEdit[inputError="true"]`, `QFrame[weatherCard="true"][frostSeverity="orange"/"red"]`
- objectName rules: `#TaskReminderBar` (warning_bg banner), `#UpdateBar` (info_bg), `#constraintsDeleteAllBtn`

> **Do not rename an objectName purely for styling.** For any widget the main window persists — every `QToolBar` — the objectName is also `QMainWindow.saveState()`'s persistence key, so renaming it silently resets that widget's saved layout for every existing user. Add a new selector instead. See §11.4 (#283).

Weight uses `font-weight: 600` (support pinned by `test_theme_tokens.py`; documented fallback is `bold`).

### 8.4.3 Theme propagation contract

`apply_theme()` publishes the resolved palette FIRST (`current_colors()` / `is_dark_theme()` read it live, so a widget re-polished by the restyle already sees the new values), then sets ALL THREE carriers of light-or-dark (#791, PF-UI-37): Qt's colour scheme (`_pin_color_scheme` — the native style draws what no stylesheet rule covers in it), the application palette (`build_palette(colors)` — `palette(...)` in a widget stylesheet, rich-text links and placeholder text read it) and the stylesheet (`app.setStyleSheet`). Only THEN does it notify `register_theme_listener` subscribers (the icon provider clears its cache): a listener finds the palette and the stylesheet of the new theme already in place (`test_a_theme_listener_is_told_after_the_three_carriers_are_set`). Nothing that detects the system's mode may read `QApplication.palette()`: it is the app's own. Last, it walks `allWidgets()` duck-typed: widgets exposing `apply_theme_colors(colors)` get palette-driven redraws (CanvasView, dashboards — typically a debounced `schedule_refresh()`); widgets exposing `refresh_theme_icons()` re-request their icons (the three toolbars, the main window's tracked menu actions). New widgets opt in by defining one of the two hooks — no registration list.

### 8.4.4 QSS capability limits

No box-shadow, no transitions, no outline focus rings — focus is a 2 px border swap with 1 px padding compensation (no layout jump). Tabs are underline-style (documentMode: style `QTabBar::tab` directly, `::pane` is partially ignored). Outer popup frames (QMenu/QToolTip) stay square on Windows (rounded corners artifact); only inner menu-item pills get radii.

### 8.4.5 Sizes the stylesheet decides (#796)

A stylesheet's box rules beat the sizes widget code sets, silently (PF-UI-38, PF-UI-39):

- **`QPushButton` has a dialog-button minimum** (80 px plus padding and border: 110 px), and it
  replaces the minimum `setFixedWidth` / `setFixedSize` set. An icon button or a row button calls
  `set_compact(button)`. A compact button with a translated text gets no fixed width; columns of
  such buttons are aligned by measuring (`TasksView._align_action_columns`), never by a constant.
- **A list row that is a widget** (`setItemWidget`) gets the row's rectangle minus the item
  padding: size the row with `list_row_size_hint(widget)`.
- **A one-line text in a row of fixed columns** is an `ElidedLabel`
  (`ui/widgets/elided_label.py`): a plain `QLabel` is never narrower than its text, so one
  long task title pushed the date, the arrow and the buttons of every row out of view.
- **A scroll area that must be as tall as its rows** cannot use `QScrollArea.sizeHint()`, which
  remembers the first answer; and a row added to a visible parent counts in no hint until the
  event loop has turned. `_FittedScrollArea` (the calendar dashboard) is the pattern.
- **The tool toolbars wrap** (`ui/widgets/toolbar_rows.py`): a toolbar that does not fit the
  window starts a new row instead of losing buttons to the overflow popup. A toolbar added to
  that row later joins it with `ToolbarRows.append`.
- **The sidebar is 450 px by default, on purpose.** A share of the window was built and
  measured: the Properties form has no horizontal scroll bar and its German rows need 388 to
  406 px (`test_the_sidebar_keeps_the_width_its_widest_form_needs`).

## 8.5 Graphics Asset Pipeline

### UI icons (chrome — `resources/icons/ui/`, ADR-039)
- Line-icon set on a mechanical contract (24×24, `currentColor` + accent sentinel `#3D8B37`): 150 Tabler-vendored (MIT, pinned release) + 12 bespoke glyphs (#279 + #310)
- Tinted at runtime by the central provider `ui/icons.py` — never fed to QSvgRenderer directly (see §8.21)
- Gates: `scripts/normalize_icons.py` (idempotent canonicalizer) + `scripts/check_icon_conformance.py` + per-icon PROVENANCE — no entry, no merge

### Plant SVGs (`resources/plants/`, ADR-040)
- **Generated, never hand-edited**: all 113 species + 15 category sprites are emitted by `scripts/generate_plant_sprites.py` in the user-approved "Lush Sprite" style; committed files must byte-match regeneration (`--check` + determinism test). See §8.22.
- Top-down, rotation-safe radial shading; QtSvg-subset only; contract in `resources/plants/README.md`, provenance in `resources/plants/PROVENANCE.md`
- Consumed unchanged by `core/plant_renderer.py` (stable per-item rotation, optional tint); the canvas paints them through `paint_plant`, rasterised at the painter's resolution (§8.9.14)

### Textures (`resources/textures/`, ADR-042 / #309)
- **Generated, never hand-edited**: all 24 fill-pattern textures (grass, gravel, concrete, wood, water, soil, mulch, roof tiles, sand, stone, glass, hedge, brick, bark, wildflower, terracotta, pebbles, slate, lattice, compost, flagstone, clay, decking, corten) are emitted by `scripts/generate_asset_forge_textures.py` in the "Lush" texture language; committed PNGs must be pixel-identical to regeneration (`--check` + `tests/unit/test_texture_forge_conformance.py`). See §8.24.
- 256×256 px RGB, **1 px = 1 cm** on the canvas; strictly top-down, no directional light; seamless by construction on a torus, gated by `scripts/check_texture_tileability.py` for every file
- Each texture also ships a **detail tile** `resources/textures/x2/<name>.png` (512×512, 2 px per cm): the generator's own canvas before the box downsample that makes the 256-px tile, under the same pixel gate. The canvas paints a fill with it above 100 % zoom (`brush_for_painter`, §8.9.14); at 100 % and below the 256-px tile is used unchanged
- Loaded as `QPixmap` by `core/fill_patterns.py`, recoloured to the user's fill colour by a luminance map (except the patterns listed in `HUE_KEEP`, which keep their stones' own hues, ADR-058 addendum; `_tint_texture`: every pixel becomes the chosen colour scaled by the texture's relative luminance, so the colour reads and the detail survives - #502) and applied via `QBrush` texture pattern; the tint-readability band is gated
- A filled object may **turn, scale and shift its own texture** without touching its geometry: `FillTransform` (`core/fill_patterns.py`) is an additive per-object `fill_transform` block applied as a brush transform (ADR-071, FR-EDIT-23). The identity is never saved; roof tiles compose the transform inside the canonical ridge frame. `core/item_look.fill_brush` / `restore_stored_look` / `_LOOK_ATTRIBUTES` are the one copy/restore path for it
- Provenance: `resources/textures/PROVENANCE.md` (generator = provenance, one register row per file)

### Object SVGs (`resources/objects/`, ADR-042 / #308)
- **Generated, never hand-edited**: all 26 furniture + infrastructure sprites are emitted by `scripts/generate_object_sprites.py` in the "Lush Object" style (the man-made sibling of the plant art); committed files must byte-match regeneration (`--check` + determinism test). See §8.23.
- Top-down, light from straight above, **no baked shadow** (the item-level painted shadow is the single source — furniture rotation is user-controlled); QtSvg-subset only; viewBox = nominal footprint in cm (gate-read table); contract in `resources/objects/README.md`, provenance in `resources/objects/PROVENANCE.md`
- Consumed unchanged by `core/furniture_renderer.py` (stretched to the item rect); the canvas and the ground bake paint them through `paint_furniture`, rasterised at the painter's resolution (§8.9.14); gallery thumbnails letterbox by viewBox aspect

## 8.6 Development Workflow

### Feature Development Process

1. **Create feature branch**: `feature/US-X.X-short-description`
2. **Read user story** from roadmap
3. **Implement** with type hints
4. **Write tests**, run the selected tests, the guard set and lint (`scripts/affected_tests.py`, then the commands it prints, then `ruff check src/ tests/ scripts/`; §8.10.4, ADR-085)
5. **Write integration test** — see section 8.10; mandatory, no exceptions
6. **Manual testing** by user
7. **Commit** after approval: `feat(US-X.X): Description`
8. **Push and create PR** via GitHub CLI
9. **Merge with admin flag** (squash merge)
10. **Switch back to master**: `git checkout master && git pull`

### Code Quality Standards

- **Type hints**: All functions must have type annotations
- **Linting**: Code must pass ruff checks
- **Test coverage**: CI enforces measured per-package line floors; branch coverage is reported separately (ADR-050, ?10.4). Non-UI means every package except `ui`.
- **Line length**: 100 characters in the Ruff configuration; no formatter CI gate is claimed.
- **One dependency source of truth (AUD-052)**: `pyproject.toml` plus the committed `uv.lock` / `pylock.toml`. The old top-level `requirements*.txt` mirrors were removed in #454; toolchain pins, build evidence and the dependency-update runbook live in `docs/07-deployment-view` §7.4.

### Git Workflow

- **master branch**: Always deployable, protected
- **Feature branches**: `feature/US-X.X-short-description`
- **Commits**: Small, atomic, conventional commit format
- **PRs**: Required for all changes, must pass CI

## 8.7 Error Handling

- **Graceful degradation when APIs are unavailable**: external services (Google Maps, Trefle, Perenual, Permapeople) degrade quietly without blocking application workflow.
- **Two-phase atomic project loading (AUD-040, TD-017, #403)**:
  `ProjectManager.load()` deserializes and validates all items, layers, guides, and constraints in memory (Phase 1) before mutating or clearing the active `CanvasScene` (Phase 2). A Phase 1 refusal preserves the scene and document identity, including filename, dirty state, selection and command history. Only an unexpected failure after Phase 2 starts clears `_current_file` (`None`) and marks the document dirty, preventing Save/Ctrl+S from overwriting the previous plan with partial content. `_load_project_file` preserves existing autosave files on every failed load.
- **Missing or corrupt assets load as placeholders (AUD-043, TD-011, #397)**:
  Background images with missing disk paths or invalid embedded image bytes load as non-rendering `BackgroundImageItem` placeholders (`is_placeholder=True`). On subsequent saves, the placeholder re-emits its original raw dictionary so external asset links survive across sessions instead of being silently deleted.
- **Site-plan-sized background images (#659, #660)**:
  `QImageReader`'s allocation limit is a process-wide static, 256 MB by default, measured on the *decoded* image: a 9000 x 8000 RGBA PNG is a 294 kB file and 275 MiB decoded, so Qt refused it and the import — or a reload of a plan that embedded it — degraded to a placeholder. `BackgroundImageItem` raises the limit to `DECODE_ALLOCATION_LIMIT_MB` (512) for one decode only and restores the previous value in `finally` (a leaked raise would enlarge every later decode in the app), and refuses an image above `MAX_BACKGROUND_PIXELS` (120 MP) from its header before allocating, with a translated message. The item holds the pixmap twice (the original for serialization plus the vertically flipped copy it paints), so the pixel cap bounds the pair, not only the decoder buffer. `to_dict()` encodes the embedded base64 PNG once and reuses it keyed on `QPixmap.cacheKey()`: a snapshot is taken on every Agent API read and every autosave, and re-encoding a 72 MP background cost 1.16-1.21 s of main-thread time per read.
- **Duplicate item UUID detection & re-minting (AUD-043, TD-011, #397)**:
  If a corrupted or hand-edited `.ogp` file contains duplicate `item_id` values, the loader detects the collision, logs a warning, and re-mints a fresh UUID for colliding items, preserving scene graph integrity and unambiguous agent addressing.
- **Undecodable item accounting**:
  Malformed or unknown items in `.ogp` files are skipped with a logged warning, and the skipped count is tracked in `ProjectManager.last_load_skipped_items_count` for diagnostics reporting.
- **Auto-save recovery on crash**:
  Periodic autosaves use a per-document UUID path next to the project (or in temp for untitled plans), preserving earlier recoveries. Successful save, load or explicit discard cleans only snapshots owned by the departing document; a failed load preserves them. See ADR-003 and FR-FILE-06/07 for discovery and retention.
- **No silent failures — handled logging & crash backstop (AUD-063, TD-023, #405, ADR-052)**:
  Handled errors and warnings across all application components are routed to a persistent rotating file handler (`app.log`, 1 MB, 3 backups) in the user data directory, with console echoing to stderr when available (preventing discarded records in the windowed frozen executable where `sys.stderr is None`). Uncaught exceptions are intercepted by `_install_excepthook` in `main.py`, written to `crash.log`, and surfaced to the user via a recoverable error dialog so unsaved work can be preserved.

### A1 numeric refusal (#453)

The file boundary is `core/plan_io.py`. Invalid numbers anywhere in the raw payload,
including nested group/curve geometry, reject the entire plan before preparation;
they are not silently dropped as malformed items. Phase 1 refusal preserves the
active scene, selection, command history, filename, dirty state and autosave.
Finite inputs can still produce infinite bounds after rotation, image scaling or
group aggregation. The detached-item gate checks Qt's actual bounds and transforms
recursively before applying anything to the active scene; saves check live items too.
Numeric-looking strings in opaque metadata remain text.
All `.ogp` writers validate and encode before replacing files atomically. See the
ADR-003 addendum. The protective identity reset applies only to unexpected failures
after scene mutation.

## 8.8 Settings Storage — One Chokepoint (ADR-041)

User state lives in a platform-native QSettings store (Windows: registry under
`HKEY_CURRENT_USER\Software\cofade\Open Garden Planner`; Linux:
`~/.config/cofade/Open Garden Planner.conf`; macOS: a plist), split across two
wrappers over **one** backend:

| Wrapper | Owns | Keys |
|---------|------|------|
| `app/settings.py` — `AppSettings` | user preferences: recent files, theme, language, auto-save interval, snap toggles, frost thresholds, Agent API port/token/write-toggle, API keys, last-used fillet/chamfer values | flat, grouped by domain (`canvas/`, `appearance/`, `agent_api/`, …) |
| `app/ui_state.py` — `UiStateStore` | UI-only state: window geometry, main splitter sizes; the retained `QMainWindow` layout blob is not replayed by the fixed-layout main window (ADR-062 addendum) | `UiState/` |

Per-panel collapse/expand state is deliberately **not** persisted — the sidebar
accordion starts fully collapsed every session (US-226, ADR-030, §8.17.7).

**The rule: `app/settings.create_qsettings()` is the only place in the repo that
may construct — or even name — `QSettings`.** Everything that persists state
takes its backend from that factory. Enforced by an AST walk over `src/`,
`tests/` and `scripts/` in `tests/unit/test_settings_chokepoint.py` (three test
modules are exempt with stated reasons; `tests/` is in scope because the #283
damage was observed from the test side, and `scripts/` because a dev script runs
outside pytest where nothing isolates it — `installer/` is not scanned only
because it has never touched settings), not by convention: `UiStateStore` built
its own store until #285, which meant it escaped the test isolation layered on
`AppSettings`, and every full-app test read *and overwrote* the developer's real
window geometry and toolbar layout — 120 measured writes from a single test file
(§11.4, ADR-041).

**This section is the single specification of the mechanism.** ADR-041 records the
decision and the alternatives; §11.4 and `CLAUDE.md` record the incident. Neither
restates how it works, because three earlier attempts to keep a second copy in
sync each drifted within one commit. Change the mechanism, change it here.

Three further rules, each gated, each worth understanding before touching this:

- The factory reads `ORGANIZATION_NAME` / `APPLICATION_NAME` from module globals
  **on every call**, never captured at import. That is what lets the test suite
  redirect every consumer at once, which `tests/conftest.py` does at its own
  **import time** (module scope, not in a fixture — pytest imports the root
  conftest before any test module, so even a store built during an import lands
  in the test key; a fixture runs after collection and could not). Do not
  "optimise" the names into a default argument, a module-level tuple or a
  `functools.partial` — `test_rebinding_the_names_redirects_new_stores` will stop
  you, and neither can they retarget an *existing* store (ADR-041).
  **A script outside pytest gets none of this:** it isolates itself through
  `scripts/script_isolation.py` (§8.10), a probe in a scratchpad included. A
  throwaway QApplication name or `QSettings.setDefaultFormat()` redirects nothing:
  the factory passes the module's names, and `QSettings(organization,
  application)` always uses the native format. A review probe that relied on them
  once switched off the owner's Welcome dialog (PF-TST-27).
- **Prefer building a store at runtime over import time.** A module-level
  `_STORE = create_qsettings()` (or one in a class body, decorator or default
  argument) can be redirected by nothing at all once constructed.
  `TestNoStoreIsBuiltAtImportTime` flags it; since the conftest redirection this
  is belt-and-braces rather than load-bearing, and it reads names, so one level
  of indirection defeats it.
- **Never call `QSettings.setDefaultFormat()` or `QSettings.setPath()`** to set
  anything up — not in `src/`, not in a test (both gated). They are process-global
  statics Qt never reverts; a leaked `setPath` to a deleted `tmp_path` once
  poisoned every store built later in the session and broke six unrelated tests
  (§11.4). Redirect the factory instead. The single sanctioned call is
  `isolate_qsettings`'s teardown, which restores the captured `defaultFormat()`
  and then asserts it had not changed — a tripwire, not a silent repair.

**The chokepoint refuses an unsafe production context (#587).** A process that is
not the product or a deliberately isolated script has no business opening the
owner's registry. `create_qsettings()` therefore raises `SettingsIsolationError`
when the module holds the **production** names and any of these is true: the Qt
platform is `offscreen`/`minimal` (the product never runs there), or an exact
agent-session variable is set (`CODEX_SANDBOX`, `CODEX_HOME`, `CLAUDECODE`,
`CLAUDE_CODE*`, `OPENCODE*` — exact names, so `CODEX_API_KEY` does not trigger
it). `OGP_PRODUCT_PROCESS=1`, set by `main()` in `main.py` (not at module import:
a probe that imports `main` for a helper must not inherit the permission), is
the product's way through. A test or script that rebinds the names is allowed;
`script_isolation.isolate_settings()` does that, so no second marker is needed.
`OGP_ALLOW_PRODUCTION_SETTINGS=1` is the explicit override for a one-off tool;
neither the product nor the suite sets it. A plain desktop shell with production
names is allowed — that is how the app runs; the guard refuses headless and
agent/tooling contexts. Pinned by `tests/unit/test_settings_isolation_guard.py`.

**Child processes.** The redirection lives in the test PROCESS. A child that a test
starts does not import `tests/conftest.py`, and on Windows no environment variable
moves the store — it is a registry key. A child that imports the app and builds a
store would read and write the developer's own settings: loading a plan ends with a
write to Recent Files. The rule: **a child has the two names rebound before it can
build a store, and empties its own key when it exits.** For the children of the 3D
engine's tests that is not left to each child. Their environments have one source,
`tests/integration/quick3d_render_support.isolated_env` (gated: §8.10.8), and it puts
a directory holding one `sitecustomize.py` first on the child's `PYTHONPATH`. Python
imports that file at start-up; it imports nothing of the app, waits for the import of
`app/settings.py`, and rebinds the names the moment that module's body has run —
which is before any code can call the factory. At exit it empties the key with
`clear()` AND `sync()`: an exit handler registered before PyQt is imported runs
after PyQt's own, when a store's destructor no longer flushes — on the file
backends a `clear()` alone left the file as it was (measured on Linux). A support script that loads a plan and
is also run by hand (the render driver) rebinds them itself as well, and points the
app's data directory into its own output directory. **Outside pytest nothing does any
of this for you**: a probe script that imports the app must rebind the names first.

What nothing can isolate is the frozen exe: it always uses the production names.
Its `--selftest` therefore builds no settings store and loads no plan — pinned
statically, and from source by counting the stores a real run builds (0). The
8-second smoke test IS the application, started with the user's own settings; it is
given no plan to load.

## 8.9 QGraphicsView Overlay Widget Patterns

These rules apply whenever you add a **fixed overlay widget** on top of the canvas (minimap, toolbox, legend, etc.).

The Plant Details profile header (#905) uses a Preferred vertical policy with
height-for-width enabled. Wrapped labels request their full height at the actual
width; the details scroll area receives surplus stretch. A Maximum policy capped
at sizeHint can clip wrapped content. Pinned by
`tests/ui/test_plant_database_panel.py::test_wrapped_header_content_is_fully_readable`.

### 8.9.1 Widget parenting — always parent to the QGraphicsView, never to its viewport

```python
# WRONG — viewport children scroll with scene content
super().__init__(canvas_view.viewport())

# CORRECT — QGraphicsView (QAbstractScrollArea) children stay fixed
super().__init__(canvas_view)
```

`QGraphicsView.scrollContentsBy()` calls `viewport()->scroll()`, which physically moves every child widget of the viewport. Child widgets of the **QGraphicsView itself** are unaffected.

### 8.9.2 Defer initial positioning with QTimer.singleShot(0, ...)

At construction time the widget has not been shown or laid out, so `viewport().geometry()` may return a zero-size rect. Defer the first `_reposition()` call:

```python
QTimer.singleShot(0, self._reposition)   # fires after event loop iteration
```

Continue repositioning on view resize via `installEventFilter(self)` on the **view** (not the viewport).

### 8.9.3 Use viewport().geometry() for positioning, not view.width()/height()

`viewport().geometry()` is in the QGraphicsView's local coordinate space and already excludes scrollbars. Always use it as the bounding rect when computing overlay position.

```python
def _reposition(self) -> None:
    vp = self._canvas_view.viewport().geometry()
    x = vp.right()  - self.width()  - MARGIN
    y = vp.bottom() - self.height() - MARGIN - extra_clearance
    self.move(max(vp.left(), x), max(vp.top(), y))
    self.raise_()
```

### 8.9.4 Account for viewport-drawn overlays (scale bar, rulers)

The canvas draws a **scale bar** in the bottom-right corner and **rulers** along the top and left edges directly in the viewport's `paintEvent` — they are **not** separate widgets. Fixed overlays must clear their reserved space:

| Drawn overlay | Location | Reserved space |
|---------------|----------|----------------|
| Rulers (top & left) | top 20 px, left 20 px | `CanvasView.RULER_SIZE = 20` |
| Scale bar | bottom-right | `CanvasView.SCALE_BAR_RESERVED_PX = 40` |
| North arrow (#663) | top-right, below the top ruler | 26 px box + 14 px margin (`CanvasView._draw_north_arrow`) |

```python
from open_garden_planner.ui.canvas.canvas_view import CanvasView

sb = CanvasView.SCALE_BAR_RESERVED_PX if self._canvas_view.scale_bar_visible else 0
y = vp.bottom() - self.height() - MARGIN - sb
```

Reposition on the **viewport's** `Resize` as well as the view's. A scrollbar that
appears when the plan is zoomed in shrinks the viewport and does not resize the
view; an overlay that listened to the view alone sat a scrollbar's height inside
the scale bar's band (#793). The scale bar's label and its halo fit in the reserved
band (`test_the_scale_bar_stays_inside_the_band_reserved_for_it`).

### 8.9.5 Scene thumbnail rendering — Y-flip and item filtering

`QGraphicsScene.render()` renders in raw scene coordinates (Y increases downward). The canvas view applies a Y-flip transform. Flip the resulting pixmap:

```python
pixmap = scene.render(painter, target, source_rect)
thumbnail = pixmap.transformed(QTransform().scale(1, -1))
```

Before rendering, **hide screen-space overlay items** that would appear at wrong positions or wrong sizes in the thumbnail:

```python
hidden = []
for item in scene.items():
    if (item.isVisible() and (
        bool(item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        or item.zValue() >= 100          # temporary tool overlays
    )):
        item.setVisible(False)
        hidden.append(item)

# ... render ...

for item in hidden:
    item.setVisible(True)
```

`ItemIgnoresTransformations` is set on: measurement/constraint text labels, dimension display handles, angle display handles. **Stale claim corrected (issue #338):** this section used to say "Z-value ≥ 100 is set on: active measure tool lines, constraint preview geometry", implying z ≥ 100 is itself a reserved overlay band. That was already an oversimplification once multi-layer plans existed — every layer occupies its own `[z_order*100, z_order*100+100)` band, so a perfectly ordinary document item on layer 2+ also carries z ≥ 100 — and it is now additionally imprecise because per-object stacking (§8.25) orders items inside that per-layer band rather than pinning them all to its floor. z is not the right test for "is this a tool overlay"; see §8.25's reserved-z-bands table for the actual fixed overlay ranges (900 and up), and note the illustrative snippet above predates that table — the live overlay-hiding code (`ui/widgets/minimap_widget.py`) uses its own named threshold, not a bare `100`.

**The hide/restore itself emits `scene.changed` — asynchronously — for transformable items.** A `setVisible()` on a transformable item queues `changed([rect])` and then a trailing `changed([])`, delivered on *two separate later event-loop turns* — both *after* the render method has returned; a `setVisible()` on an `ItemIgnoresTransformations` item emits nothing (measured, Qt 6.11 — every handle/label/badge in this app carries the flag, so in production only the curve-edit connector lines are affected). If the thumbnail refresh is (as it should be) driven by `scene.changed`, this is a self-sustaining loop: with a single transformable overlay item on the scene the minimap re-rendered the whole plan ~9×/s forever while idle (issue #305, §11.4). A plain in-call re-entrancy flag does **not** cover it, and a timing window (`singleShot(0)`) is both fragile across Qt versions and drops genuine changes that share the turn. The shipped pattern in `MinimapWidget` is **content-based**: `_do_update()` records `sceneBoundingRect()` of every *transformable* item it hid (the only ones that emit); the `changed` slot (`_on_scene_changed`) ignores an emission iff every rect lies inside one of those (an empty rect list is Qt's trailing no-op — measured, every genuine mutation carries ≥ 1 rect) and schedules a render otherwise. A toggled-off minimap early-returns before rendering at all.

**Rule — every slot connected to `scene.changed` (directly or via a debounce timer it restarts) must be idempotent: compute the final state per item, then apply it once.** Never call `update()`, `setVisible()`, `prepareGeometryChange()`, or add/remove items from such a slot unless the underlying value actually changed, and never do a "clear everything, then set" pass — the item setters' early-return guards (`GardenItemMixin.set_companion_highlight()`/`set_spacing_overlap()`/`set_antagonist_warning()`) cannot help when the handler forces the value through `None` each tick. Both patterns were live in #305: `CanvasView._update_soil_mismatches()` with an unconditional `item.update()` (one bed → loop), and `_update_spacing_overlaps()`/`_update_companion_highlights()` with a clear pass (one gallery-dropped plant → loop). `_update_container_capacity()` is the model to copy. To check a change for a new loop: settle the app for 1.5 s, then assert 0 `scene.changed` emissions and 0 `QGraphicsScene.render` calls over the next 2 s (`tests/integration/test_idle_scene_quiescence.py`).

**A viewport change never renders the thumbnail (#784).** The thumbnail is the
whole plan; a pan or a zoom only moves the frame drawn over it, so
`MinimapWidget._on_viewport_changed` repaints the widget and re-checks the
auto-hide, and only `scene.changed` schedules a render. A render is not just
its own cost: `scene.render` needs every item's cache off, and switching an
item's cache mode drops its device picture — the canvas then paints every
visible item again at the next step of the pan that caused it (§8.37).

### 8.9.6 Coordinate mapping with Y-flip

Minimap Y=0 is the **visual top** of the canvas, which corresponds to **scene Y = canvas_height** (max scene Y). All coordinate conversions must invert Y:

```python
# minimap pixel → scene
sx = canvas_rect.x() + (mx / w) * canvas_rect.width()
sy = canvas_rect.y() + canvas_rect.height() * (1.0 - my / h)   # inverted

# scene → minimap pixel (for viewport rect overlay)
ry = (canvas_rect.height() - (scene_max_y - canvas_rect.y())) * scale_y
```

### 8.9.7 Thumbnail aspect ratio — size the widget, don't letterbox

Never stretch a canvas thumbnail into a fixed aspect-ratio widget — this produces gray bars when the canvas has a different proportion. Instead, **resize the overlay widget** to match the canvas aspect ratio within maximum dimensions:

```python
if canvas_w / canvas_h > MAX_W / MAX_H:
    w, h = MAX_W, int(MAX_W * canvas_h / canvas_w)
else:
    h, w = MAX_H, int(MAX_H * canvas_w / canvas_h)
self.setFixedSize(w, h)
self._reposition()
```

### 8.9.8 Rotatable-item geometry invariant — keep `transformOriginPoint == rect().center()`

Rect-bearing items (`CircleItem`/`RectangleItem`/`EllipseItem`) serialize their position as `pos + rect.center()` with rotation stored as a *separate* angle pivoting on the centre (`core/project.py`). Every geometry mutation on such an item — rotate, programmatic resize, interactive drag-resize, and the undo/redo of any of them — **must end with `transformOriginPoint() == rect().center()`**, or a rotated item's saved centre diverges from its on-screen centre and it drifts on reload / jumps on the next rotation. Do not re-derive this per gesture. **Route every rect-backed resize through `ui/canvas/geometry_apply.py`** (US-D2.2): `apply_rect_like_geometry` is the `apply_func` every `ResizeItemCommand` must be given, and the `build_*_resize` helpers compute the target geometry for either anchor policy. Its module docstring is the authoritative list of callers and exceptions. Below it sit the two lower-level primitives, a coupled pair rather than pick-and-choose: `resize_handle.resize_rect_item_keeping_anchor(item, new_rect, scene_anchor, local_anchor)` (mutating: `prepareGeometryChange()`, apply rect, re-pin origin, reposition so a chosen scene point stays fixed), whose `scene_anchor` must come from the pure forward transform `scene_point_of` — never hand-derived — and `anchored_position`, the inverse form the `geometry_apply` builders solve `pos` through. **Never hand-derive a position beside a re-pin** — `anchored_position` bakes in `O = new_rect.center()`, so a `pos` computed by hand under the *old* origin and then combined with a re-pin is two half-solutions to one transform: that combination slid a rotated rectangle 671 cm out from under the cursor (§11.4). Rotation goes through `geometry_apply.apply_rotation`, the only definition in the codebase (it delegates to `RotationHandleMixin._apply_rotation`, which pivots on `rect().center()`). Note `ResizeItemCommand` accepts **two** callables — `apply_func` and each `partner_resizes` entry's — and both must obey this. For rect-backed items, the interactive `ResizeHandle._apply_resize` takes the fixed corner/edge **authoritatively from the handle position**, never inferred from scene-space, which disagrees with the item frame under rotation. It lets the item normalise the rect (`CircleItem._constrain_resize_size` squares it so the dragged handle tracks the cursor — never `min(w,h)`, which collapses under rotation), then refreshes via `_after_resize_geometry()`. The non-rect fallback (PolygonItem) is exact compensation, not an alignment accident: it rotates the local delta into scene space (`pos_dx * cos_a - pos_dy * sin_a`) before applying it, so the dragged edge tracks the cursor and the opposite edge stays fixed under rotation too. The pivot must come from the *geometric* `rect()`, never the decoration-expanded `boundingRect()` (a runtime-only badge expands the latter asymmetrically); and any shrink of a custom `boundingRect()` must `prepareGeometryChange()` or Qt leaves a stale "ghost". See ADR-028 and §11.4 (#218/#219). Sizing precedence (footprint vs. spacing override vs. DB `max_spread_cm`) likewise has one home: the Qt-free `core/plant_sizing.py` resolver.

### 8.9.9 A native window inside the layout — nothing overlays it (Phase 17 L1.3)

The 3D view is a `QQuickView` in `QWidget.createWindowContainer` (ADR-048): a NATIVE child
window. The patterns above — a child widget parented to the view and raised — do not apply to
it:

- **A sibling or child widget does not paint over a native window.** Raised or not, it is drawn
  underneath. A control or a notice for the 3D view goes ABOVE the view (the pane's strip),
  BESIDE it, or IN ITS PLACE (a message page in a stacked widget) — `ui/view3d/workspace.py`,
  §8.29.3.
- **Its input does not reach the widget that embeds it.** Mouse, wheel and key events go to the
  native window; an event filter installed on that window sees them
  (`Quick3DHost.install_event_filter`). Qt's shortcut map still works across it (measured:
  Ctrl+Z, Alt+1 with the keyboard in the 3D window) as long as the filter passes on the keys it
  does not use.
- **Tests read the 3D view back through the host** (`host.grab()`, in a child process on a real
  platform), never through `QWidget.grab()` of the workspace: a widget grab renders widgets, and
  the 3D view is not one.
- **The top-level window stays a raster window** (`surfaceType() == RasterSurface`, asserted in
  the render tier): embedding the container did not switch the main window to a composited
  path, and a 2D pan step costs the same with the view beside it (×1.04).
- The mode switch of the workspace floats over the canvas only where nothing hosts the
  workspace (it then follows §8.9.1 to §8.9.3, parented to the WORKSPACE). The main window
  adopts it (`Workspace.adopt_mode_switch`) and lays it out on the tab bar's row, where it
  covers nothing of the plan (#796, ADR-060 addendum); in 3D mode the pane's strip has its own.

### 8.9.10 Selection transparency preserves interactive handles (#522)

`SelectTool` lets Qt deliver presses on `DRAG_HANDLE_TYPES` before applying its
Shift selection toggle. A locked item, badge or label can be transparent to
selection; a resize, rotation, vertex, corner, midpoint or curve-control handle
must receive the press so Qt establishes the mouse grab. The handle tuple lives
in `ui/canvas/items/resize_handle.py` and is shared with `CanvasView`'s dropped-grab
recovery. `test_shift_drag_handle_does_not_select_the_item_behind` drives viewport
press, move and release above a selectable background and checks the grab,
geometry change and single-step undo at 0, 37 and 143 degrees.

### 8.9.11 Dense vertex-edit overlays are a view concern (#551)

A saved polygon may carry up to 16 384 vertices; creating four scene items per
vertex (handle, midpoint handle, coordinate label, edge-length label) puts about
65 000 items into the scene and re-creates them on every zoom. Above
`MAX_ANNOTATED_VERTICES = 24` the model keeps every vertex and the overlay is
sampled: visible handles are spaced by `DENSE_HANDLE_SPACING_PX = 24` viewport
pixels up to `MAX_DENSE_VERTEX_HANDLES = 128`, coordinate and edge-length text
moves into handle tooltips, and only edges long enough on screen get a midpoint.
`CanvasView._apply_transform` and `scrollContentsBy` ask selected items to
re-sample; a handle that is currently being dragged is never removed.
The saved geometry is never changed by this: the tests compare the polygon
before and after entering, zooming and leaving edit mode.

**A pan inside the sampled region does not re-sample (#594).** The sample is
taken over the viewport grown by `DENSE_HANDLE_SPACING_PX` (24 viewport pixels) —
the same region `_dense_overlay_indices` tests candidates in. While the new
viewport stays inside that scene region and the item has not moved, every
now-visible vertex was a candidate and the chosen indices keep their pairwise
screen spacing under translation. A zoom, a pose/geometry change, or a pan that
leaves the region samples again. Measured on a 16 384-vertex polygon (the
loader's cap): ~98 ms per forced re-sample, 0.01 ms when the cached sample is
reused; the pin is a call count on `_dense_overlay_indices`, not a timer.
`_remember_dense_sample` / `_dense_sample_covers_view` in
`ui/canvas/items/resize_handle.py`.

### 8.9.12 Touch gestures — pinch zoom and two-finger pan (#321)

The canvas is a `QGraphicsView`, so gestures belong to its **viewport**: with the
preference on, `CanvasView.set_touch_gestures_enabled` calls
`viewport().grabGesture(Qt.GestureType.PinchGesture)` and installs the view as the
viewport's event filter; off ungrabs it and removes the filter.

**Use Qt's recognizer, not a hand-written touch state machine.** The first cut read
`QTouchEvent`s itself and needed two points in `TouchBegin` — which Qt never sends:
the first finger is one `TouchBegin`, the second arrives in a `TouchUpdate`, so the
gesture could not start. `QPinchGesture`'s recognizer owns exactly that arbitration:
it starts only when a second finger is down, so a single-finger tap or drag is
never claimed and keeps arriving as the synthesised mouse event every tool already
handles. It also reports the fingers' **centre** and a **cumulative**
`totalScaleFactor` for the whole gesture.

`eventFilter` routes `QEvent.Type.Gesture` to `_gesture`, which keeps the last
cumulative scale and centre and, per update, applies the ratio to `_zoom_at` and
the centre's movement to `_pan_by`. **Pan first, then zoom about the new centre** —
the other order leaves a `(1 − ratio) × delta` drift when a pinch also moves. The
gesture's `Finished`/`Canceled` state (and disabling the setting) forgets the pair,
so the next gesture starts from its own values.

**The gesture centre is global; map it once.** Qt's recognizer averages the two
touches' `globalPosition` (`qstandardgestures.cpp`), so `QPinchGesture.centerPoint`
is a *screen* point, not a viewport one. `_viewport_point` is the one conversion
(`viewport().mapFromGlobal(...)`), used by both the started and updated branches.
Tests feed `viewport().mapToGlobal(local)` and one of them moves the window off the
origin: with the window at (0, 0) the two are equal and the bug is invisible.

**A pinch must not drag what the first finger touched.** Qt synthesises a mouse
press for the first touch point before the second finger can start the gesture,
and nothing in the recognizer stops that press's stream. `eventFilter` remembers
that press; on `GestureStarted` `_cancel_touch_press` puts back a move the press
had begun (item, constraint-propagated and child positions) so its release pushes
no undo step, calls the active tool's `cancel_pointer_press()` (by default its own
`cancel()`: a half-made shape or a selection box is discarded; Plant Grid overrides it to
undo only that press and keep its multi-press draft, ADR-082), sends the press's release
**at the point it was made**,
and restores a selection the press had cleared on empty canvas. The item under the
first finger may still be selected, as a tap selects it. One exception is stated
rather than hidden: a **resize/rotate/vertex handle** being dragged is finalized by
that release as a normal one-step edit; a pinch does not un-resize it.

**Never duplicate the transform math.** The wheel and the pinch both call
`_zoom_at(anchor, factor)`, and the middle mouse button and the two-finger pan both
call `_pan_by(delta)`. `_zoom_at` is the old wheel body (clamp, `_apply_transform`,
`zoom_changed`, then compensate the scrollbars so the scene point under the anchor
stays within a pixel) with two stated differences: a zoom a limit did not change
returns before re-applying or re-emitting, and the integer scrollbar step rounds
rather than truncates. `_pan_by` is the old middle-mouse body (`centerOn` from two
`mapToScene` points, so the Y-flip and any zoom are handled and the minimap, which
listens to the scrollbars, follows), its second point rounded rather than truncated.
A second copy of either would drift the moment one of them gains a clamp or a
signal — the #326 rule.

Trackpad pinch is not a touch gesture: it arrives as
`QEvent.Type.NativeGesture` (`Qt.NativeGestureType.ZoomNativeGesture`), also
delivered to the viewport, and `_native_gesture` maps `1 + event.value()` onto
the same `_zoom_at`.

**Testing.** PyQt6 can construct `QPinchGesture` and `QGestureEvent`, and a
`QPinchGesture` subclass can override the read-only `state()`, so
`tests/integration/test_touch_gestures.py` drives the real `eventFilter` with
synthetic started/updated/finished gestures (zoom ×2 anchored within 1 px, both
clamps, pure pan, a combined pan+pinch within 2 px, the press released at its own
point, a dragged item put back with no undo step, a selection restored, a handle
drag keeping its anchored corner and exactly one resize step, finishing and
re-adopting, and the setting off). A real touchscreen's **delivery** is still the
owner's manual test; a headless process cannot produce one.

### 8.9.13 Parametric object pictures — one layout for 2D, gallery and 3D (#768/#769/#776)

An illustrated object that scales must not be a fixed sprite stretched into its
rectangle. Two patterns replace that:

1. **A parametric layout is the single source.** `core/pergola.py` returns the
   member rectangles and the heights each layer spans; `ui/canvas/items/pergola_paint.py`
   draws them for the canvas and the gallery, and `core/scene3d/builders/structures.py`
   extrudes the same rectangles. A new member is added in the layout only. The
   glasshouse's glazing bays follow the same rule (`core/greenhouse.py`), and its
   ridge is the plan's linked `ROOF_RIDGE` rather than a symbol.
2. **Aspect is a turn, not a stretch.** `core/sprite_orientation.py` states each
   sprite's natural footprint and `sprite_turn_deg`; `core/furniture_renderer.py`
   draws the sprite at the swapped size, turned a quarter (`_draw_furniture`), while
   `builders/kit.object_box`/`placed` build the same quarter-turned mesh. One rule
   keeps the picture and the model facing the same way.

Both patterns are read by `RectangleItem.paint`/`PolygonItem.paint`; the ground
bake reads `paints_picture` (a picture item paints no plain fill). A type whose
picture is parametric declares `paints_picture` (it stores no pen or brush of its
own), so a missing picture paints nothing rather than a plain fill. Pin:
`tests/integration/test_parametric_structures.py`,
`tests/unit/test_sprite_orientation.py`, PF-CAN-44/45, PF-L3D-21.

### 8.9.14 A bitmap is rasterised for the painter that draws it (#785)

A plant sprite, an object sprite and a fill-texture tile are bitmaps, and a
bitmap has a resolution. Until #785 every one was made at **1 pixel per
centimetre of plan** — the paint code handed the renderer the item's size in
centimetres where it expected pixels — so anything above 100 % zoom, on a
high-density display or in a 300-dpi export was an enlarged bitmap beside
crisp vector outlines. An item is painted by many painters (the canvas at this
zoom, an export at that scale, the minimap, the Agent API render, a printer),
so the resolution cannot be a property of the item: it is asked of the painter,
at paint time, in **one place**.

**The rule — `core/raster_resolution.py`, and nowhere else:**

1. `device_scale(painter)`: the device pixels one centimetre covers under the
   painter's *device* transform — world scale, item and group rotation,
   mirroring and the device pixel ratio together (`QPainter.deviceTransform()`
   includes the ratio; `worldTransform()` does not). The larger axis, signs
   dropped. Two painters are not taken at their word: a device finer than
   300 dpi (a printer at 1200) counts as 300, and a painter on a
   `QSvgGenerator` or a `QPicture` keeps 1 px per cm, because it is replayed at
   a size nobody knows. The SVG export is not such a painter: it records the
   plan on a device of 1/300-inch units (§8.36), so it embeds the bitmaps a
   300-dpi PNG of that width gets.
2. `raster_level(scale)`: that scale rounded **up** to a power of two, never
   below 1. A bitmap is therefore never enlarged and is reduced by less than
   two, where bilinear filtering does not alias; a smooth zoom makes a new
   bitmap once per doubling, not once per wheel step; and the level — through
   the pixel size it yields — is part of every cache key.

**Who asks it:**

| Bitmap | Paint with | What it does |
|---|---|---|
| Plant sprite | `core.plant_renderer.paint_plant(painter, rect, …)` | turns and tints, then `sprite_raster.paint_sprite` |
| Object sprite | `core.furniture_renderer.paint_furniture(painter, rect, type)` | undoes the canvas Y-flip, quarter-turns (#776), then `paint_sprite` |
| Fill tile | `ui.canvas.items.fill_paint.paint_shape(item, painter, option, widget, super().paint)` | `fill_patterns.brush_for_painter`: the 512-px detail tile under a brush transform scaled by 1/2 when the level is above 1; otherwise the item's own Qt paint, untouched |

`RectangleItem`, `CircleItem`, `EllipseItem` and `PolygonItem` call these; the
ridge roof (`roof_paint`) and a textured path (`path_style_paint`, the canvas
only) refine their own brushes with `brush_for_painter`; the 3D ground bake
paints a sprite through `paint_furniture` (its grid is 1 px per cm at most, so
its level is the canvas's at 100 %). `render_plant_pixmap` and
`render_furniture_pixmap` remain for a caller that wants a pixmap of a pixel
size it states itself (a list icon, a thumbnail) — **never pass them a size in
centimetres**.

**What `paint_sprite` guarantees** (`core/sprite_raster.py`):

- A sprite whose level asks for at most 1024 px a side is a pixmap in
  `SPRITE_CACHE` (least recently used out; 64 MB, more for a viewport above
  two megapixels — §8.37; each entry 4 MB at most),
  drawn into its **exact** rectangle — not `toAlignedRect()`, which enlarged a
  10 cm seedling by up to a centimetre and put a bench up to 0.3 cm off its
  rectangle.
- A sprite whose level asks for more, while the device shows at most 1024 px
  of it (a 3.45 m tree at 224 %: 773 device pixels, 1380 at level 4), is
  rasterised at 1024 px: never enlarged, and cached. Without this band four
  such trees were drawn from the vector at every zoom step (20 ms a step on the
  family-garden example at 224 %).
- A sprite the device shows more than 1024 px of (a 5 m tree at 400 %) is
  **never rasterised whole**. Only the part the device shows is drawn, from the
  vector, into a transient layer in device pixels (16 megapixels at most), and
  that layer is laid down untransformed. Measured: a 9000-px tree clipped to a
  1500×900 window costs 6–16 ms; the 2048-px pixmap it replaces costs 66 ms and
  16 MB and would still be shown 4.4 times too large. Nothing is cached for it
  — Qt's device cache already keeps the item's picture between paints — so it
  is drawn again at every zoom step, at a cost that grows with the window.
- Both routes compose the same picture. The cached route turns the bitmap when it
  is laid down and clips it to the target rectangle; the oversized route bakes
  the turn into its layer, which is bounded by the same unturned target. A flip
  or a tint is shared, and a zoom that crosses the 1024-px threshold does not
  move the picture (`TestCachedAndExposedAgree`, `TestOversizedSprite`).
- **A plant's decorative turn is applied when its bitmap is laid down, not baked
  into it (#845).** `paint_plant` passes `rotate_degrees` and an unrotated
  `draw`; the cache key is the species file and the level, so six plants of one
  species at six stable angles share one pixmap. Only the oversized route, which
  never caches, gets the turn baked in (`oversized_draw`).
- **The canvas prefetches the next zoom level in idle time (#845).** A view
  brackets `QGraphicsView.paintEvent` with `begin_sprite_prefetch` /
  `end_sprite_prefetch`; the bracket records every sprite the frame drew and
  queues the same sprites at the next raster level. `CanvasView`'s single-shot
  timer drains the queue about twelve at a time and never forces a repaint
  (the next natural paint shows them). Queue entries
  that would not fit the cache budget are skipped rather than evicting the frame
  on screen. The bracket exists only around a widget paint: an export or an
  image render still gets every picture synchronously and sharply. Measured on
  the family-garden example (1453×898, RTX 4070), a 100→200 % cross after the
  idle tick rasterised 1 sprite (52 ms for the whole frame) and 200→400 %
  rasterised none (17 ms); before #845's sharing every plant carried its own
  rotated pixmap.

**Zoomed out, nothing changes.** The level is never below 1: below 100 % a
bitmap is the 1-px-per-cm one, minified by the painter exactly as before. Coarser
levels were built and measured — they remove the moire of bricks and roof tiles
(rms error against the area average 12.3 → 5.5 at 30 %) but also the contrast a
texture and a leaf outline read by at that size (a fill's luminance spread at
10 % falls from 18.1 to 6.5, under the floor `TestTexturesAreNeverDropped`
guards) — and 20–25 % is where the owner works. That is a change of look, for
the owner to make (`raster_resolution.MIN_LEVEL`).

**Drawing a picture in device pixels.** Both `paint_sprite`'s layer and the
sun overlay's kept picture (§8.37) are laid down with
`painter.setWorldTransform(to_device.inverted()[0] * painter.worldTransform())`,
which makes the painter's device transform the identity whatever view transform
and pixel ratio lie between world and device. A pixmap drawn into an item-space
rectangle instead is mirrored by the canvas's Y-flip — the first version of the
overlay's zoom picture was, and `test_the_picture_of_a_step_is_the_shadow_scaled`
is what caught it.

Pinned by `tests/unit/test_raster_resolution.py`, `tests/unit/test_sprite_raster.py`,
`tests/unit/test_fill_pattern_levels.py` and, through a real `CanvasView`, the
the PNG and SVG exports and the Agent API render,
`tests/integration/test_canvas_sharpness.py` (29 of its 31 cases fail on the
branch without the fix). PF-CAN-50.

### 8.9.15 Text on the canvas — a halo, and object labels above the objects (#793)

A label lies on whatever the plan holds: a red roof, dark soil, a bright lawn, the
grey around the plan. No label may rely on what is under it.

**One halo for every label.** `ui/canvas/items/halo_text.py` strokes the glyph
*outline path* in a halo colour and paints the text over it. `QPainter.drawText`
with a wide pen outlines nothing; that was the scale bar's "halo" for years.

**The outline comes from the layout that draws the glyphs.** `text_outline` lays
the text out as `QGraphicsSimpleTextItem` does and takes each glyph's outline at
the place that layout gives it (`QTextLayout.glyphRuns`, `QRawFont.pathForGlyph`).
`QPainterPath.addText` lays the text out a second time by other rules: a hinted
layout rounds every advance to a whole pixel, and a bold face came out at the
regular width. A bold 10 pt "Perennial border" ended 3.9 px past such an outline
on Windows, where the halo reaches 2.5 px, and 6.4 px at an export's 7 pt.
`paint_halo_text` strokes and fills one path, so it cannot disagree with itself.

| Use | API |
|---|---|
| Immediate painting (the scale bar) | `paint_halo_text(painter, baseline, text, font, colour)` |
| A scene label (dimension and constraint text) | `HaloTextItem` |
| An object's name or area label | `PlanLabelItem` |

Both item classes stay `QGraphicsSimpleTextItem`: the export paths find text by
that type to resize it (PF-CAN-08). A constant-size item that draws its text by
hand (the succession badge) offers `font()` / `setFont()` and is named in
`retarget_constant_size_text` instead (#836).

**Stated contrast.** `core/legibility.py` holds the arithmetic (WCAG relative
luminance and contrast ratio). `MIN_TEXT_CONTRAST = 4.5` is what a label shows as
painted, measured on pixels between the ink and what surrounds it.
`INK_CONTRAST_TARGET = 7.0` is what the ink *colour* is given against its halo
colour: a thin glyph's anti-aliased edge costs about a third of the colour
contrast (the constraint blue is 4.6:1 on white as colours and 3.5:1 as painted).
`setBrush` on a halo item keeps its meaning; a colour below the target is darkened,
hue kept, so a dimension's text is a darker shade of its line. A dark ink gets the
light halo, a light ink the dark one. The halo is opaque and its width follows the
font (`HALO_WIDTH_RATIO` of the ascent), because an export gives the labels
another font size.

**Object labels are painted after the items.** A child item is drawn with its
parent, so the lawn's label lay under every object placed on the lawn.
`PlanLabelItem.paint` therefore does nothing in a `CanvasScene`;
`CanvasScene.drawForeground` paints all labels after the item pass. It is a
scene-level hook on purpose: `scene.render()` runs it too, so every export shows
the labels the canvas shows. The label stays a child item, which keeps its place,
visibility, opacity, lifetime and export font size for free. The pass skips a
label with `ItemHasNoContents`: that flag is how the minimap blanks screen-space
items (§8.9.5).

**A bed's succession badge is painted in the same pass (#836)**, before the labels
(`plan_labels.LabelPass`): as a child item it was drawn with its bed,
and the plants growing in the bed covered it. It hangs on the corner of the bed's
outline (`_position_succession_badge`, called with `_position_label` on every change
of the outline) and is shown only where it has room on its bed
(`label_layout.badge_has_room`, in device pixels, so the canvas at any zoom and an
export at any resolution decide alike).

**A label centres itself.** An `ItemIgnoresTransformations` label has its position
in plan units and its size in pixels. An offset of half its size written into its
position is right at one zoom only. `HaloTextItem(centered=True)` shifts its own
rect instead; the inline name editor uses its own transform for the same reason.
Labels of one object are stacked by `stack_under`, in pixels.

**Labels that have no room are left out.** `core/label_layout.place_labels`
(Qt-free) decides in screen pixels: an object smaller than `LABEL_MIN_OWNER_PX`
on screen gets no label, and of two labels that would touch the larger object's
wins. A selected object's labels are exempt and placed first. The name and the
area of one object are a stack, not neighbours (`LabelCandidate.owner`): they lie
closer than the gap and do not exclude each other, and when the name has no room
the area is left out with it. The layout always
looks at every label of the scene, never only at a repainted region, or a partial
repaint would choose differently from a full one. `CanvasScene.plan_labels_shown`
returns the result for a given transform, taken fresh.

**The layout is kept, not taken for a paint.** It walks every item of the scene
(9 ms on a plan of 853 labelled objects), and until the review of #793 every
paint took it again, a 40-pixel repaint as a full one. `plan_labels.LabelPass`
keeps each viewport's layout and takes it again only when what it was taken from
has changed:

| What changed | How the pass knows |
|---|---|
| The scene: an edit, a move under way, a selection (a selected object's labels are pinned), a rename, a label hidden or shown | `CanvasScene.paint_revision` (§8.37), which every such change moves itself. The label items do too: `halo_text.note_label_changed`, from `PlanLabelItem` and `SuccessionBadgeItem` on a change of text, font, stacking, visibility, parent or scene. A tool's preview, a hover and the sun's shadow moving do not move it |
| The zoom | the scale of the paint transform: a label keeps its size on screen while its object changes its own |
| What the view states no label may touch | the tuple of `set_label_blockers` |

A pan is none of these: which labels have room does not depend on where the plan
lies in the viewport, so the kept layout is painted moved by the pan. Only a view
with a blocker lays out again on a pan (the sun map's key stays where it is while
the labels move under it). A picture of the plan (an export, the minimap, the
Agent API's render) is laid out for itself and kept by nobody. What is kept for a
viewport — its layout, and the blockers its view stated — is keyed by the
viewport widget itself, held weakly, so it goes with the widget; an
`id(viewport)` is an address, and a new widget at a dead one's address was
handed the dead one's entries (`tests/integration/test_label_viewport_entries.py`).

**A label that gains or loses its room may lie outside what is being repainted**
(an object dragged away frees its neighbour's name; Qt repaints the object). The
pass used to answer every change of the choice with a full repaint of the
viewport, which painted every zoom step twice: a zoom changes the choice at each
step and repaints the viewport in full anyway. `_repaint_what_changed` asks for
the rectangles of exactly the labels that entered or left the choice, and for
none when the paint covers the viewport. A test of this reads the window's
backing store (`screen().grabWindow`), never `QWidget.grab()`: a grab paints the
widget afresh and cannot show a pixel a partial repaint left behind.

Measured on the 853-object plan (1469 × 901, at fit): the pass inside a 40-pixel
repaint 10–12 ms → 0.1 ms; scene foreground passes per zoom step 2 → 1. What a
40-pixel repaint still costs with labels on over labels off (2.2 ms: 4.9–5.7
against 2.8–3.1 ms) is not the pass: Qt keeps items that ignore transformations
out of its spatial index and walks the owner of every such item on every paint.

**A label of no object states its own weight.** The hours on the sun map's
contours are `PlanLabelItem`s with no owner (`sun_heatmap.SunMapLabelItem`, #794):
they have no object whose size could earn them room, so `free_extent_px` says what
they count as — the smallest object that still gets a label, rank 2 — and they are
placed after every object's own labels. An ownerless label with `free_extent_px`
0, the default, is never shown.

**What is not a label can take room too.** A rectangle no label may touch is a
*blocker*: a scene item states one with `plan_label_blocker()`, and a view states
what it draws over its viewport with `CanvasScene.set_label_blockers(viewport,
rects)`. The sun map's key is both (§8.9.18). Blockers are placed before every
label and are never painted by the pass.

**A label shows a bounded text.** An object's name comes from a plan file, which
is untrusted input (§8.11), and a label lays its text out and strokes every
glyph's outline. `PlanLabelItem` therefore shows `halo_text.label_text` of what
it is given, at both places it gets a text (its constructor and `setText`):
`core.plain_text.clip_line` — one line, `NAME_MAX_CHARS` (80) characters, an
ellipsis where something was cut, control characters replaced. That is the name
as the 3D info card and the problems list show it, so a name that was pasted
with a line break in it reads the same on the plan as in the panels. The name
itself is untouched (`item.name`, the file, the name editor). The succession
badge clips each crop name the same way (`SuccessionBadgeItem.set_lines`): it
measures and draws its rows by hand at every paint. Measured with a real font,
a raised bed whose name is a million characters: the first paint of the canvas
46.9 s → 20 ms; with a million and a half, an access violation in Qt's stroker →
21 ms. A text note or a callout is not a label: its text is the user's own and
may be long, Qt lays its document out once and the item's device cache paints
it (a note of a million characters: 0.2 s to make, 1 ms a repaint, 126 ms a
repaint while it is selected and uncached).

**A label takes no click.** `PlanLabelItem.shape()` and
`SuccessionBadgeItem.shape()` are empty. Whether a label is painted is the pass's
decision, per paint and per view; the item knows nothing of it. With its rectangle
as its shape, a label that was left out still covered the plan: on a plan of 853
named plants at fit a third of the plan's points lay on a label nobody could see
(measured by the review of #793), and a press there selected nothing and started
no box selection. A label is writing on the plan, not a body. What lies under it
takes the press, the double click (the name editor opens from the object), the
context menu and the tooltip. No label ever selected its object, so nothing is
lost: over its object's body the object took the click before, and still does.

**Text notes scale with the view.** A `TextItem` or a callout is laid out once and
scaled by the zoom, so its font is unhinted (`PreferNoHinting`, set with #789;
PF-CAN-52). An exact point size and the document's design metrics were measured on
top of that and change nothing: the letter gaps of a rendered note are the same to
0.01 px at every zoom.

Pin: `tests/integration/test_canvas_legibility.py`, `tests/unit/test_legibility.py`,
`tests/unit/test_label_layout.py`, `tests/integration/test_plan_label_hits.py`,
`tests/integration/test_label_layout_cache.py`,
`tests/integration/test_plan_label_text_bound.py`. PF-CAN-52, PF-CAN-60.

### 8.9.16 Diagnostic decorations stay out of a picture of the plan (#786)

A picture of the plan (PNG, SVG, PDF report, print, the Agent API's
`render_canvas_image`, an example thumbnail) shows the plan. It does not show
editing aids or warnings. **One seam decides what is left out:**
`ExportService._hide_overlay_items` with `_restore_overlay_items`.
`scene_rendering.render_scene_region(hide_overlays=True)` calls the same pair, so
there is one list, not two.

| What | How the seam removes it |
|---|---|
| Handles, lock / soil / sun-mismatch / guild badges | scene items of a dedicated type: hidden one by one |
| Selection outlines | the selection is cleared and restored |
| Spacing ring, companion ring, antagonist badge, capacity badge, soil border, crop-rotation border | painted by their garden item: `CanvasScene.set_diagnostic_overlays_visible(False)` |

The third row has no item to hide. The scene switch stands in the returned list as
one entry, so restoring the list switches the decorations back on and no caller
changes. A new paint-time decoration asks `GardenItemMixin._diagnostics_painted()`
before it draws and is listed in `has_diagnostic_decoration()`; a new badge item
gets its own type and joins the tuple in `_hide_overlay_items`. The switch changes
what is painted, never a flag, the plan or its revision; `get_diagnostics` reads
the same warnings whether or not they are painted.

**The seam is checked on every shape of the bed gate (§8.14).** The decorations are
painted from three places (the mixin for the soil border and the capacity badge,
`RectangleItem` and `PolygonItem` for the crop-rotation border), which is the
arrangement that twice shipped a bed feature on some shapes only.
`test_no_plant_parent_shape_carries_a_decoration_into_an_export` therefore runs
over `BED_SHAPES` of `tests/integration/test_bed_context_menu.py`: with every
diagnostic flag raised, the exported picture of each shape equals the picture of
the bare shape. A shape added to the bed gate is checked here with no further
step.

The succession badge is not in the list above: it states what the plan says (the
crops that follow in a bed), not a warning about it, and is in every picture of the
plan, drawn to the picture's scale (§8.36, ADR-076 addendum of #836).

Decision (ADR-028 addendum): the spacing ring is a planning aid and is in no
exported picture, warning or not. View-level overlays (grid, rulers, scale bar,
soil-health tint) were never in an export, because `scene.render()` does not reach
`CanvasView`.

**The seam also puts one thing in (#794).** The key of the hours-of-sun map is
drawn by the view over its viewport, so a picture would have none. It is a scene
item that stays hidden on the canvas (`sun_legend.SunMapLegendItem`);
`_hide_overlay_items` shows it for the render and appends a `_PictureOnly` entry
whose "show again" hides it. The pair of functions stays the one place that says
what a picture holds, in both directions; a second item of that kind joins the
same branch (§8.9.18).

Pin: `tests/integration/test_spacing_warning_overlay.py`,
`tests/integration/test_export_overlay_hide.py`,
`tests/integration/test_sun_map_legend.py::test_every_export_path_shows_the_key_through_the_one_seam`.

### 8.9.17 Handles sit on the outline; the grid lies under the objects (#790, #793)

**`boundingRect()` is the repaint region, not the object.** It holds the outline
plus the drop shadow, the pen, a plant sprite's leaf overflow, a companion ring, a
warning badge and the spacing ring. Anything that marks *the object* reads
`handle_geometry.selection_frame_rect(item)`: `rect()` for a circle, rectangle or
ellipse, the vertex hull for a polygon, the bounding rect only for an item with
neither. Resize handles, the rotation handle and the label anchor use it. The
rotation pivot already did (§8.9.8).

**Several labels of one item hang on one anchor.** An annotation label is
`ItemIgnoresTransformations`; two of them anchored at two plan points overlap as
soon as the points are closer on screen than the text is wide. A circle's position
and diameter labels share the right-edge midpoint and are stacked with
`AnnotationLabel.set_screen_offset`.

**The canvas grid is cut out, not reordered.** It is a view-level pass (no export
carries it) and is painted after the items. It must still read as lying under the
objects, and it must stay visible on a lawn or a terrace, which a background grid
would not. `CanvasView._draw_grid` therefore draws the lines into a layer in
device pixels (`core.sprite_raster.paint_layer`, the sprites' own route) and
clears from that layer every drawn object that is not a ground surface
(`canvas_scene.on_ground`), each with its own fill rule and on whole pixels. A
plant cuts out what its sprite covers (`GardenItemMixin.grid_cover_path`).

**What stands on the plan is kept by the scene, not asked for a paint.**
`CanvasScene.standing_covers()` holds one path per standing object, in plan
coordinates, with the rectangle round it. It is taken again when
`paint_revision` has moved (§8.37) and at no other time: a repaint, a pan and a
zoom read the same list, because plan coordinates do not change with the view.
A tool's preview does not move the revision (§8.37): a rubber band over 853
objects used to take the list again at every other mouse move.
Until the review of #793 the view asked every object on every paint and united
one `QRegion` per object in Python: 70 ms of a 120 ms repaint on a plan of 853
objects (now 26 ms, against 24 ms for the lines with no cut-out at all). A
layer, not a clip: the lines under a clip region of fourteen thousand rectangles
cost 20 ms more than the lines themselves, and the paths of two objects in one
clip path cancel where they overlap with opposite winding. The layer's painter
is given a clip rectangle, though: Qt's raster engine draws a cosmetic line
without one ten times slower (196 lines, 28 ms against 2.5 ms).

**"Something stands here" is one predicate and one walk.**
`canvas_scene.is_standing_object` (a visible rectangle, circle, ellipse, polygon
or polyline that is no ground surface) and the item's `grid_cover_path()` answer
it, and `canvas_scene.collect_standing_covers` collects it, for the grid and for
the hour labels of the sun map (§8.9.18). **A line covers its stroke, not what it
encloses**: `shape()` of a path item is its stroke united with the path *filled*,
and a fill closes an open line from its end back to its start. A railing round
three sides of a balcony covered the whole balcony — the grid was cut out of it
and no label found a free place — so `PolylineItem.grid_cover_path` returns the
stroke alone (#794).

**The finished layer is kept by the view** (second review of the 2D branch).
The lines with the objects cut out are the same picture until the scene, the
zoom or the grid itself changes, and until that review they were made afresh
for every paint: the layer, the lines and one fill per object — 25 ms of a
55 ms repaint in a 3824 × 1984 viewport. `CanvasView` keeps the layer
(`core.sprite_raster.KeptLayer`) under a key of the scene's paint revision, the
grid's size and colours and the plan's rectangle, with the painter's transform:

| Paint | What it does |
|---|---|
| A repaint, whole or partial | lays the exposed part of the kept layer down: no allocation, no line, no fill |
| A pan | lays it down moved by the pan, in whole device pixels. A layer made after a scene change or a zoom step covers the viewport only, so the first pan step that runs out of it makes one that reaches 256 px further on every side (six 40-pixel steps); the next is made when a pan leaves that |
| A pan by part of a device pixel (a fractional display scaling, an odd number of logical pixels) | is drawn afresh, as every paint was: nothing is resampled |
| A scene change or a zoom step that repaints the viewport | makes the layer again, once |
| A partial repaint after a scene change (a drag repaints two small rectangles a frame) | is painted for its rectangle through `paint_layer`'s own route, as before, and makes no layer: it must not pay a viewport |
| A picture of the viewport that is not the viewport (`render()` into an image) | is painted through the same `draw`, for itself, and kept by nobody |

Kept: 4 bytes for each device pixel of the plan in the viewport (4.1 MB on the
family-garden example in a 1453 × 913 viewport, 18 MB in 3373 × 1833), with the
margin up to (W + 512) × (H + 512) × 4, never over 64 MB
(`MAX_LAYER_PIXELS`: a viewport that large gets no margin, a larger one no kept
layer at all), and dropped when the grid is switched off. Every layer — the
kept one, a sprite's, the soft edge's — is made by one function and laid down
by one (`_render_layer`, `_lay_layer`).

**The cut-out is bounded like the picture (#472).** The cut-out FILLS each
object's outline, and so does the raster the sun map's labels read (§8.9.18).
`MAX_FULL_DETAIL_VERTICES` bounds what the canvas fills of a polygon: above it
an unselected polygon is painted as a one-pixel outline, because the fill of a
reflex-heavy outline is quadratic. That bound did not reach the cut-out: one
zigzag line of 16,000 vertices (inside the load ceiling, so a plan file can
hold it) made every repaint with the grid on 2.7 s, an outline of as many
1.3 s, against 24 ms on master. An outline above the bound now answers
`grid_cover_path()` with an EMPTY path (`PolygonItem`, `PolylineItem`): the one
bound, the item's own — it covers what its degraded picture covers, a
hairline. Consequences, stated: the grid is drawn across such an outline (also
across a selected one, which paints its fill), and the hours on the sun map's
contours do not keep clear of it. *Rejected*: its bounding rectangle as a
stand-in (a fence that zigzags across the plan would blank the grid over the
whole plan — the railing of #794 again); a second, simplified outline (a second
bound).

Pin: `tests/integration/test_selection_frame.py`,
`tests/integration/test_canvas_legibility.py`,
`tests/integration/test_grid_cover_cache.py`,
`tests/integration/test_polygon_paint_bound.py::TestTheGridCutOutIsBounded`,
`tests/integration/test_tool_preview_repaint.py`,
`tests/integration/test_sun_map_labels.py::test_an_open_fence_covers_its_line_not_the_ground_it_encloses`;
PF-CAN-51, PF-CAN-60.

#### Editing frames, screen space and writing (#840, #841, #843, #844, #853, #867, #872, #874)

The canonical object frame is now `core.item_geometry.selection_frame_rect`;
`handle_geometry` re-exports it. Object snap targets, the moving selection,
alignment, distribution and capacity badges read this frame, never paint bounds.
A group takes the union of its document members' geometric frames.

Multi-selection shows outlines without per-object resize or rotation handles.
One logical target retains the full handle set when both local axes span 32 px,
corners only from 16 px, and no resize handles below 16 px. Zoom restores them;
a handle being dragged stays available until release. The rotation handle's gap
is recomputed as 25 screen pixels after zoom, including a group member's ancestor
transform. Fit-to-window reserves the rulers plus an 8 px margin.

Dimensions, object names and areas use one collision pass. A name/area stack
moves together inside the plan boundary. Succession tags are placed upright
inside the actual bed shape and block other labels. The compact arrow replaces
a tag without room for text; below 3 px there is no readable indicator. Both the
full tag and arrow participate in the same retained layout and repaint damage.
Retained paint signatures include text, font, colours and variant, so a same-size
content change repaints the actual relocated rectangle.
A warning arc excludes selected editing decorations through one retained device-space path per revision and view transform. `EditDecorationMixin` and measured-text
setters invalidate that path on transient decoration mutations, including vertex
mode transitions and dense-overlay resampling. Minimap rendering scopes
out diagnostic paint without `update()` calls, so it cannot feed its own timer.

Text notes resolve stored whole points at a fixed 96 dpi into pixel-sized fonts.
The em-height conversion uses that fixed reference, preserving the old 96 dpi
appearance and stored sizes across screens. Note bounds block labels and contour
lines; the scene retains their exclusion path by `paint_revision`. A text/font
change says so explicitly, including inline document `contentsChanged`. The native Windows child test measures letter gaps
against a 12-times-size reference; restoring full hinting must fail the bound.
The offscreen font-setting test remains supplementary. See ADR-076 addendum.

### 8.9.18 The sun map's key and labels, and the shadow's soft edge (#794, #793)

What is painted with the sun study besides the shadows and the map themselves,
and by which of the canvas's mechanisms. Decisions: ADR-037 addendum "the sun
map's key, its labels and what is painted with it".

**The key is a description first.** `core.heatmap_render.sun_legend(daylight)`
(Qt-free) says what the key shows: the map's own tints row for row
(`build_sun_lut`), a mark at 0 h and at every hour the map contours
(`hour_levels`), and which hours are numbered (`hour_is_labelled`, which the
contours ask too). The map's pixels and the key look a tint up through one
function, `ramp_index`. So the key cannot name an hour or show a colour the map
does not; `tests/unit/test_heatmap_render.py::TestSunLegend` is the drift guard,
down to a search of the sources for a second copy of the ramp.

**One painter, two places.** `sun_legend.paint_sun_legend(painter, top_left, key,
font, ink, ground)` takes every measure from the font it is given, paints its text
with `halo_text.paint_halo_text` and lays the bar's tints on the bare plan's
colour (the map is translucent: on a lawn its colours are the lawn's too, which no
key can show).

| Where | Who draws it | Size and colours |
|---|---|---|
| The canvas | `CanvasView._draw_sun_legend`, over the viewport, after the scene (`set_sun_legend`; the application passes `SunHeatmapController.legend_key()` on the controller's `computed`); drawn from one kept picture (`sun_legend_picture`), remade when the key, the colours, the pixel ratio or the language change | the scale bar's font; the theme's `scale_bar_fg`, its halo following from it |
| A picture of the plan (PNG, SVG, PDF report, print, the Agent API's render) | `SunMapLegendItem`, a scene item at the plan's south-west corner that the export seam shows for the render only (§8.9.16) | a `HaloTextItem`, so the export retargets its font with every other constant-size text (PF-CAN-08) and the key grows with it; dark ink on the light halo |

The key's title names the day the map is of, written as every label, card and
legend writes a date (`core.i18n.format_short_date`: "21 Jun 2026", "21. Juni
2026") — on the canvas and in a picture alike. ISO is for a date field, a file
and the Agent API (§8.3).

On the canvas the key lies in the bottom-left corner, in the strip the scale bar
stands in (`SCALE_BAR_RESERVED_PX`, which the overlay widgets already keep clear,
§8.9.4). Where it does not fit beside the scale bar it is drawn without its title,
then one strip higher; where even that would lie on the scale bar or an overlay
widget (the minimap) it is not drawn. The scroll area's own scroll-bar containers
are no overlay widgets: they keep a rectangle and stay "visible" while their bar
is hidden. In a picture the key lies inside the plan: a picture is exactly the
plan, so there is no margin for it, and widening the picture would break the
pixel-to-plan mapping the Agent API documents (§8.19).

**Two traps of a key drawn over the viewport.** Qt scrolls a viewport's pixels on
a pan and repaints only the strip that came into view, so anything drawn in
viewport coordinates is carried off with the plan unless it asks for its own
rectangle again: `scrollContentsBy` updates the key's rectangle and where the
scroll moved it to. (Measured: in the application's window a pan repaints the
whole viewport, with the minimap shown or switched off, which is why the scale
bar and the rulers have never shown this; a bare `CanvasView` repaints the
40-px strip of a 40-px pan.) And the labels of the plan are
painted before the key in the same paint, so the view tells the scene where the
key lies (`set_label_blockers`, §8.9.15) and paints once more when that changed.

**The hours on the contours** are placed when the map is built, in plan
coordinates, for the zoom at which the plan fits a window 1100 px wide
(`_NOMINAL_VIEW_PX`): each evenly spaced place along a contour is tried first,
then the places along the line to either side, nearest first
(`heatmap_render.label_candidates_along`). A place is passed over when the
label's rectangle there would touch a standing object (§8.9.17), lie within a
ruler's width of the plan's edge, or be closer than 160 cm to a label already
placed. A contour that is covered all the way has no label. "Touches a standing
object" is read from one raster of the plan (`sun_heatmap.StandingMask`, cells of
2.5 cm, painted once per map): asking the scene for each place cost 0.6 s on the
food-forest example, where contours hug many crowns; with the raster, building
the contours and labels costs what it did before the labels avoided anything
(family garden 129 → 118 ms, food forest 68 → 65 ms). At paint time they are
ordinary labels of the plan (§8.9.15): above every item, one halo, and left out
where two labels would touch — an object's own name wins over an hour.

**With the map shown, the time-of-day shadows are not painted.** The map lies
above the shadow overlay (z -450 over -500), but it is translucent: alpha 32
where the ground is sunny all day. The shadow of one instant showed through it —
on the family-garden example it changed a third of the viewport's pixels — and a
14-hour spot read as a 6-hour one. `SunShadowController.set_map_shown(True)`
hides the overlay's picture and nothing else: state, solves, `drape_polygons()`
and `shadows_changed` are what they are without a map, so the 3D view's shadow
drape and every other reader do not notice. The controller's "is there a solve to
show" is its own flag (`_overlay_wanted`), never `overlay.isVisible()`.

**The sun-mismatch badge** lies on the plan and is scaled with its plant, so it is
painted for the painter like every bitmap of the canvas (§8.9.14):
`SunBadgeItem.set_icon` names the icon and `ui.icons.paint_icon(painter, name,
rect)` draws it through `core.sprite_raster.paint_sprite`. A pixmap of a stated
pixel size (`get_pixmap`) is for chrome, where a pixel is a pixel. The badge stays
out of every picture of the plan (§8.9.16).

**The shadow's soft edge is a field, not strokes.** Until #793 it was four stacked
strokes of 14, 9, 5 and 2.5 cm: four flat bands, each 1.25 to 2.5 cm wide —
invisible at 100 % zoom, four stripes from 200 % on, and the innermost 15 levels
darker than the shade it edged. A stroke has one tone, so no number of strokes
is a falloff. `core/soft_edge.py` (Qt-free, numpy) computes one instead:

1. The shade is rasterised on a coarse lattice anchored in the plan
   (`feather_grid`): cells of two device pixels when zoomed out, twelve cells to
   the 7 cm reach when zoomed in. Anchored in the plan, and its pitch a function
   of the device's scale alone, so that a pan's strip and a tile of a print
   compute the cells the whole picture computes. A field of more than
   `MAX_FIELD_CELLS` is computed in bands of that many cells on the same
   lattice; until the second review it was computed on a coarser one, coarser
   by what that one paint exposed, and two tiles met at a seam (6 levels,
   measured with the bound lowered).
2. The raster is blurred with two box passes (`box_sums`: exact integers in
   32-bit running sums that may wrap; four times as fast as floating-point sums,
   measured). The blurred coverage of a cell is read as its distance to the
   shade: one half on the edge, nothing at the blur's reach.
3. `falloff_lut` maps that to the falloff's weight: 1 at the edge, linear to 0
   at 7 cm, and continued above 1 inside the shade, because the cells there are
   what the enlargement interpolates from just outside the edge. Where regions
   differ in tone (#698) a second blur gives each cell the tone of the shade
   beside it, so a light shade's edge starts at its own tone
   (`feather_fields`: the weight and the tone, two factors).
4. `ui/canvas/shadow_feather.paint_feather` composes the edge in a layer in
   device pixels (`core.sprite_raster.paint_layer`, the sprites' own route): the
   weight enlarged as a mask in which the shade's own tone is half a byte; the
   mask added to itself with saturation, which is the weight clamped to 1; the
   shade's colour laid into the mask (one colour for a solid shade, the
   enlarged tone where regions differ); and the shade cut out, with its exact
   outline. No painter is handed a clip, so an SVG still holds no `<clipPath>`
   (PF-CAN-53).

**No pixel of the edge is darker than the shade** (second review of the 2D
branch). Blurred coverage is a distance beside a STRAIGHT edge only. In the
inside corner of an L, in the cusp between two round shades, in a sunlit hole
and in a narrow sunlit gap, more than half of what surrounds a sunlit point is
shade: the "distance" comes out negative and the weight above 1. Such ground
was painted darker than the shade it lies beside — up to 41 of the shade's 97
levels, measured on every pixel of the painted overlay, and along the whole
length of a 4 cm gap. The invariant now, at every zoom and in every picture:

- no pixel of the falloff is darker than the shade's own tone — outside the
  shade and on its outline;
- where the shade has regions of different tone, none is darker than the
  darkest shade within the blur's reach of it, and beside one region alone
  none is darker than that region;
- beside a straight edge the falloff is what it was: from the shade's tone,
  monotone, to nothing at 7 cm.

The clamp is step 4's, after the enlargement, and not on the lattice — both
lattice clamps were tried and measured. Clamping the cells the shade does not
cover leaves a cell's width of too-dark ground along every concave outline
(still 29 levels in an 8 cm hole), because the enlargement interpolates from
the cells beside them. Clamping every cell starts every falloff under the
shade's tone (a step of 3 levels and then three pixels standing still at
1000 %: a band). What a concave place shows instead is the shade's own tone:
an inside corner is rounded by the reach, and the two soft edges of a sunlit
gap meet in it. Measured in the middle of a gap between two shades, as a share
of the shade's tone: 1.00 up to 4 cm, 0.93 at 5 cm, 0.82 at 6 cm, 0.63 at 8 cm,
0.42 at 10 cm, 0.22 at 12 cm, nothing from 14 cm (twice the reach) on. A gap of
4 cm that the geometry says is lit is therefore painted as shade — the picture
of a 7 cm soft edge on either side of it, and the owner's to confirm (ADR-037
addendum, decision 7).

The shade's geometry is untouched: the full tone is the outline's fill, to the
pixel. Beside an edge at 45 degrees the falloff is within 8 % of the tone of the
one beside an upright edge (two passes are a tent, not a Gaussian; three cost
half as much again and were no closer). Cost and numbers: §8.37.

Pin: `tests/integration/test_sun_map_legend.py`,
`tests/integration/test_sun_map_labels.py`,
`tests/integration/test_sun_map_and_time_shadows.py`,
`tests/integration/test_sun_badge_sharpness.py`,
`tests/integration/test_shadow_feather.py`,
`tests/integration/test_shadow_feather_concave.py`, `tests/unit/test_soft_edge.py`,
`tests/unit/test_heatmap_render.py` and, through the real window,
`tests/integration/test_sun_map_workflow.py`. PF-CAN-57, PF-CAN-58.

### 8.9.19 Unit-aware measurement fields (ADR-078 / ADR-081, #673 / #907)

Use `LengthSpinBox` for physical lengths, `VolumeSpinBox` for real litres, and
`TemperatureSpinBox` for temperatures in Celsius. Their value, ranges, `setValue`
and `valueChanged` retain the caller's metric unit (cm, litres, Celsius). A length
field whose existing value is metres supplies `value_unit_cm=100`; all others use cm.
Keep the existing metric decimals, suffix and singleStep calls. Style specifies
layout, plant size, depth or elevation. Leave angles, percentages, pixels and DXF
scale factors as ordinary numeric fields.

Read-only text uses `core/measurement_display.length_text`, `area_text`,
`volume_text`, `temperature_text`, and `precipitation_text`, which supply the active
per-quantity `UnitProfile` and UI decimal mark to the pure `core/units.py` formatters.
Harvest records keep their explicitly entered unit without mass conversion: new entries
default via `core/harvest_units.default_mass_unit()`, and saved rows format quantities
with `core/i18n.format_trimmed` plus `core/harvest_units.harvest_unit_label`.
Never append a physical unit after formatting a number. Qt surfaces subscribe through
`units_notifier().profile_changed` (reserve `.changed` for length-only legacy callers,
because `UnitPreference.set_profile` emits `.changed` only when `Quantity.LENGTH` moves).
The scene refreshes retained vertex/circle labels, area readouts and handle tooltips,
the Constraints panel rebuilds its rows while keeping the selected constraint, the
weather panel, Tasks tab, Calendar dashboard, status bar and 3D info card refresh in
place, and the view refreshes the active measurement readout.
The plain tools and graphics-item mixins never subscribe to an application-wide Qt
signal themselves: the owning view/scene supplies their lifetime. Other transient
overlays read the preference on their next redraw. A preference switch must not emit a value edit
or rebuild geometry. Properties uses its existing in-place refresh, which skips a
focused editor but updates derived labels; a theme rebuild has different focus
rules and is not the unit refresh path. Read-only calendar refresh does not flush pending date edits.

Qt's C++ typing/stepping path bypasses a Python setValue override. The spin box
therefore remembers valueChanged before caller slots, retains exact values during
signal-blocked switching, and returns that value for unchanged rounded text in
either system. Qt emits valueChanged again on Return even without an edit; unchanged
readout acceptance suppresses that duplicate while preserving editingFinished and
the dialog default-button behavior.
Complete parsing and intermediate validation both use the numeric text after
removing the spin box prefix. A caption such as `W: ` must not make a partially
typed fraction or unit token invalid. Regression tests type each character,
including spaces and slashes, into prefixed and unprefixed fields; the Family
Garden greenhouse workflow also checks Return, focus loss, one undo step and
save/reopen.
`tests/ui/test_unit_spin_box.py` exercises the real key/Return path, native steps,
foreign decimal marks, special text and silent switches. A whole-window test that
edits a plan must handle the unsaved-changes prompt during pytest-qt cleanup; the
unit surface fixture explicitly discards its own test document.

### 8.9.20 Reference points - a datum with one coordinate (ADR-080, #666)

A reference point is the ordinary `GENERIC_CIRCLE` record plus
`metadata.reference_point`; do not add a serializer of its own or a new `ObjectType`.
`ReferencePointItem` changes only paint, bounds and interaction. Its `rect()` is centred
on `(0, 0)` and its `pos()` is the datum, so `mapToScene(rect().center())` is exact in
both size modes. `core.measure_snapper.get_anchor_points` returns only
`AnchorType.CENTER` for it - the halo arms are decoration, never snap targets.

A bound point stores its parent in `reference_point_parent_id`, never in
`parent_bed_id`, so plant/bed membership keeps its old meaning. `ItemPositionChange`
projects the proposed position onto the parent's straight edges; an off-contour move is
refused and the dialog's Independent point is the explicit detach. Parent rotation or
vertex edits do not move an existing point (the documented limitation); parent
translation does.

Move commands expand with attached points in
`core.commands.expand_with_bed_children`, carrying the parent's delta, and the live
drag propagation moves them like bed children and resets them before the command
re-applies the delta. A parent move and its point are therefore one undo step on every
path, with no scene watcher. `ItemIgnoresTransformations` is set only for `screen_px`
size mode. A generic shape has no height, so nothing is added to the 3D scene.
The tool is armed from **Garden > Reference point**; it has no main-toolbar button.

### 8.9.21 A tool's multi-press draft is view-painted (ADR-082, #1002)

A tool whose draft lives across several presses (Plant Grid) paints it in
`BaseTool.paint_foreground(painter)`. `CanvasView.drawForeground` calls the hook for the
active tool, in scene coordinates, above the object labels. A one-gesture preview of items
that are about to exist keeps using scene items at `preview_z`.

- **A paint only reads.** Never move a widget, change a scene item or change tool state in
  the hook. A widget attached to the draft is placed by `ui/canvas/viewport_overlay.ViewportOverlay`,
  which subscribes once to `zoom_changed`, both scroll bars and a viewport-resize event
  filter that defers one event-loop turn (the Resize event precedes the view's re-centring).
  The tool supplies a viewport-space anchor rect; the overlay clamps it and flips above
  when there is no room below. The view saves and restores the painter around the hook.
- **Typed values use the units profile (#1003).** The control strip's size, column spacing,
  width and height fields are `ui/widgets/unit_spin_box.LengthSpinBox`, so the displayed unit
  follows Preferences (ADR-078/081) while the model stays in cm. The spacing field is
  labelled **Column spacing** and shows the column pitch; typing it sets both axes
  (`width = spacing × columns`, `height = spacing × rows`), and the row pitch is
  `Height ÷ rows`. Typing an extent keeps the centre and updates the column-spacing
  readout. The fields mirror the draft after a drag but never feed a drag back into
  themselves (`QSignalBlocker`), and the field being typed in is never overwritten.
- **Handles snap (#1003).** With the view's snap on, a move snaps its centre through
  `CanvasView.snap_point`; a resize snaps the dragged HANDLE position (not the raw
  cursor, whose grab offset would push the edge off the snap line) and rounds the
  per-cell spacing to whole centimetres (`core/plant_grid.snap_cell_span`), keeping the
  opposite edge fixed - so the edge can end up less than one cell from the snap line;
  a rotation within 3° of a 15° step sticks to it (Shift always snaps); the
  size handle rounds to whole centimetres. The local arithmetic - cell centres, resize
  edges, snap spans and handle positions - is Qt-free in `core/plant_grid.py`.
- **One icon, one action.** The Plant Grid has its own `plant_grid.svg`; the generic
  `grid` glyph stays the grid-visibility / rows-and-columns meaning.
- **View-only by construction.** Exports and the minimap use `scene.render()` and never
  see the draft (§8.9.16), so the tool needs no exclusion filter.
- **Esc belongs to the view (#829).** The tool does not handle Esc itself. The view ends the
  tool and `deactivate()` → `cancel()` discards the draft.
- **Pinch.** Override `cancel_pointer_press()` to undo only the interrupted press
  (§8.9.12).
- **What the preview shows is what gets placed.** A species sprite in the preview is drawn
  at `PLANT_FILL_SCALE` (`ui/canvas/items/circle_item.py`), as the placed `CircleItem`
  draws it.

Test pattern: move the attached widget, grab the viewport, and assert that the widget did
not move; then zoom, scroll and resize, and assert that it did (`qtbot.waitUntil` for the
deferred resize). `test_typed_values_keep_the_grid_exact`,
`test_snapped_handles_leave_whole_centimetre_spacing` and
`test_a_snapped_resize_puts_the_edge_on_the_grid_when_the_grab_is_off_centre` pin the typed
fields and snapping (`tests/integration/test_plant_grid_tool.py`).

### 8.9.22 A selected group turns as one unit (#1022, ADR-075 addendum 6)

A group uses the same `RotationHandleMixin` as a single item, so it draws one standard
rotation handle above its `selection_frame_rect`. Drag rotates the **group transform**
about that frame's centre; members keep their local positions, and Qt moves their scene
positions together. `GroupItem._apply_rotation` sets the transform origin to the frame
centre on the first turn only (never `boundingRect()`: a badge or a screen-sized
handle would shift the pivot), and `_on_rotation_end` goes through
`geometry_apply.register_rotation_command`, so the gesture is one
`RotateItemCommand`. `Shift` snaps to 15°; Esc/undo behave as on a single
item.

- **One handle, one edit target.** `_individual_handles_allowed` already hides the group's
  handle while a member is drilled down; `CanvasView.begin_group_drill_down` hides it
  explicitly and `_clear_group_drill_down` shows it again when the group is still
  selected.
- **Persistence is additive.** A group writes its own `rotation` and
  `transform_origin` keys; the pivot is fixed at the first turn, so a later member edit
  cannot make reload re-pivot and shift every member. The command records both pivot
  states, so undo restores the previous one and a drag that changes nothing fixes none.
  A pre-#1009 smart-symbol group has no origin and rotated about its local (0, 0), which
  the loader reproduces. A nested group also saves its compensating base transform, so
  regrouping a turned group does not apply its translation twice. That saved matrix is
  translation-only: a plan carrying a rotation or scale there is refused at the numeric
  boundary, and edit surfaces refuse such a group rather than losing geometry on
  ungroup. The boundary also composes each group's x/y with its base translation and
  every parent offset, and asks the same Qt-free `core/object_bounds` code used by the
  Agent API for every transformed primitive's box before the union — including each
  part's far edges and the group union width/height — so a finite pair
  that overflows under a pivot rotation is refused before Qt sees it (a legacy symbol
  without a saved pivot uses (0, 0) in both places, as the loader does). One
  `core/angles` rule (1e-6°) decides an Agent no-op, and whether a group angle is written; an absolute Agent target inside that
  tolerance is canonicalized to 0 before it is applied, and a gesture that returns
  inside the tolerance commits as exactly 0°. A committed member
  angle is saved even below 0.01° (a
  tiny group turn must survive reload). Grouped child records
  carry their own `parent_bed_id` / `child_item_ids`, so a bed-and-plant link survives
  save and reload even when both endpoints are members; copy/duplicate remaps both
  fields through one whole-tree map and drops an endpoint that was not copied. The
  remap is the only author of copied links: paste/duplicate do not rebuild them from
  a top-level-only map, so a nested bed and a top-level plant cannot both claim the
  copy. The copied forest is normalized first, so a source item selected both as a
  root and inside a selected group appears once.

The Agent API's group box composes every member's own turn, each nested group's
compensating base translation, and the group transform before taking bounds, so a
region query matches the visible geometry; a grouped or turned callout saves its local
bounds and turn pivot (a later text edit does not re-pivot it), its API position is the
scene-space leader tip, and a grouped text note saves its footprint with the local Y
reflection composed before the group transform. A turned standalone callout's region
box is its turned footprint, not the pre-turn rectangle.
- **Ungroup preserves geometry at every turn.** The command captures and verifies
  every direct member's scene pose before calling Qt. It converts rigid poses into
  the member's saved angle, position or control points. Undo restores the original
  local poses and the group. The same preflight serves the menu and shortcut (#1032).
- **Linked things follow, and a rigid pair keeps its link.** `GroupItem.rotation_targets()`
  is the one set the turn moves: the Qt subtree plus each grouped bed's linked top-level
  plants. `begin_rotation_plan` captures their poses, `_apply_rotation` applies the DELTA
  to them, and the same `RotateItemCommand` stores their before/after poses. Membership is
  re-decided only for the group's own plants whose parent bed did **not** turn with them (a
  Plant Grid group moved out of a bed); a plant that turns with its own bed keeps the link
  because the two moved rigidly, and a grouped bed's carried top-level plants are
  followers, never re-solved. A constrained member, a member on a locked layer, or a
  linked plant owned by another group refuses the turn before any geometry changes. A
  grouped house's ridge is re-derived by `update_house_ridges_under` on the group's
  transform change.

Tests: `tests/integration/test_group_rotation.py`.

### 8.9.23 A GUI entry point declares its operation (gate G7, #815, ADR-084)

Every new menu entry, button, widget connection, shortcut or key test says what it does:
the operation it triggers, or why it changes no data. Build it through
`ui/operations/binding.py` instead of the raw Qt call:

| Instead of | Write |
|---|---|
| `a = QAction(self.tr("&Go"), self)`, `a.triggered.connect(self._go)` | `a = bind_action(self.tr("&Go"), op="go", parent=self, triggered=self._go)` |
| `menu.addAction(self.tr("Go"))` | `menu.addAction(bind_action(self.tr("Go"), op="go", parent=menu, triggered=...))` |
| `self.button.clicked.connect(self._zoom)` | `bind_signal(self.button.clicked, self._zoom, view_only="Zooms the view.")` |
| `if event.key() == Qt.Key.Key_F:` in a handler | `if event.key() == declare_key("View.keyPressEvent", Qt.Key.Key_F, view_only="Frames the selection."):` |

- **Exactly one of `op=` or `view_only=`, as a string literal.** `op` names an operation in
  `core.operations.OPERATIONS` (a test checks it); `view_only` is a non-empty English reason
  for reviewers, never translated. Both, neither, a blank reason or a computed value fails the
  gate. An entry that opens a window is view-only when the window's writes are declared or
  counted at its own controls (Preferences: its Save is the counted write). Arming a tool is
  view-only only for a tool that does not prompt on activation: Fillet and Chamfer open a
  prompt that writes the tool's memory, so their buttons stay counted
  (`tests/unit/test_tool_arming_declarations.py`: it activates every tool the canvas
  registers with prompts allowed and counts one that opens a dialog or writes a setting as
  prompting; builds the constraint toolbar with `bind_signal` replaced by a recorder that
  does not connect and clicks each button, so a prompting tool's button must still arm
  (connected undeclared) and every other button must not (declared); checks that no
  main-toolbar button or gallery item arms a prompting tool, and that no prompting tool has
  a one-character shortcut (the canvas arms a tool by its typed letter, which G7 does not
  see); and reads the source for every `bind_action`/`bind_signal` declared `view_only=`
  whose `triggered=` or slot argument names a tool, one level into a same-file function.
  The source scan does not see a `view_only=` action with no slot whose choice is
  dispatched from `menu.exec()`'s return value, nor a handler shadowed by a same-named
  function elsewhere in the file: review covers those).
- **Translate at the call site.** The helpers never call `tr`; keep `self.tr(...)` or
  `QCoreApplication.translate(...)` where it was, so the catalog key and its context do not
  change.
- **One gesture, one operation's command (#1170, #1188).** A lone background image's mouse
  drag commits through `move_background_image`. A mixed selection (an image with objects)
  takes the image out of the generic drag builder and builds its move with
  `background_image_move_command`, the helper the operation itself uses (same refusals,
  same `MoveItemsCommand`), then wraps it with the objects' command in ONE
  `CompoundCommand`: one undo step, and the image saves the position the tool saves. An
  image the helper refuses (locked or removed mid-gesture) stays at its start with the
  reason in the status bar while the objects still move. Mixed is decided by who was in
  the selection at press, so a drag whose only object is pinned by a FIXED constraint is
  still mixed and commits its images in one step. Edit > Duplicate and Paste mint a fresh
  `image_id` for an image copy (`_strip_item_ids`), and a plan loaded with a repeated id
  gets a fresh one for the later image, so the operation always addresses the image you
  selected. Two or more images with no object still use the generic builder. Pinned by
  `test_a_mixed_selection_drag_commits_the_image_through_the_operation`.
- **Old sites are counted, not migrated.** The `g7` section of
  `quality/agent-parity-baseline.json` (shared with gates G1-G3) holds the undeclared sites per
  name (`qaction`, `qshortcut`, `add_action_text`, `connect:<signal>`,
  `key:<Class.function>`, `qml_input`). A new raw site fails the "Test" check; converting one
  fails until the baseline is lowered with
  `python scripts/check_agent_parity.py --update-baseline`, which never raises a number and
  runs G7 with the other gates. `python scripts/agent_parity_gui_sources.py --sites <key>` lists every counted site of a key. Convert a domain's sites when that domain's
  parity issue is done, not all at once.
- **What it cannot do.** The declaration is forced, not proven true; the scanner decides by
  names, not types (see the ADR-084 addendum for the accepted over-counts and holes).
- **Wiring stays the same.** `bind_signal(sig, slot)` is `sig.connect(slot)` (a signal as the
  slot too); `bind_action(text, parent=menu, triggered=...)` plus `menu.addAction(action)`
  replaces `menu.addAction(text)` and keeps the menu as the action's parent, so a later
  `action.parent() is submenu` test still holds. Keep a menu entry's object in a local (an
  attribute target such as `actions.add_soil_test` passed to `addAction` is counted as text).
  A key table outside a function wraps each key: `frozenset({declare_key("_AHEAD", Qt.Key.Key_W,
  view_only=...), ...})`. Code under `core/` may not import `ui/` at module level, so a tool's
  `key_press` imports `declare_key` locally, as `core/tools` already does for its ui adapters
  (#826 group C).
- **`op=` means the handler runs it.** Declare `op=` only when the slot ends in the operation or
  the body it shares (`delete_items`, `add_soil_record`, `apply_propagation_steps`); a handler
  that builds its own command stays undeclared until it is routed (group B of #826), and a
  write with no operation stays undeclared and is a parity gap. `view_only=` on a write is never
  right.

The Garden menu (`_setup_garden_menu` in `app/application.py`) is the worked example. Tests:
`tests/unit/test_agent_parity.py` (its G7 half: counts, planted violations, operation names),
`tests/unit/test_action_binding.py` (the helpers),
`tests/integration/test_garden_menu_declarations.py` (the menu behaves as before).

## 8.10 Integration Test Policy

> **Agent parity (§8.38).** A new user action also needs its parity scenario in
> `tests/parity/scenarios/<domain>.py`; the harness proves its undo step over real MCP.

**Worker responsiveness.** Control an in-flight interval instead of counting timer
ticks over an uncontrolled computation duration. Hold the real worker at an Event,
assert GUI heartbeat delivery and a different execution thread while the request
is still pending, then release and verify the real result. Always release in failure
cleanup. `test_explicit_worker_keeps_gui_responsive` preserves its three-tick assertion,
10 ms timer interval and 30-second result timeout; its synchronous-worker negative
control fails. See §11.4 (PR #490).

**Every user story (US) must ship with at least one end-to-end integration test. No merge without it. No exceptions.**

### Rationale

Unit tests and widget tests protect individual components but cannot catch regressions in the interaction between tools, canvas, and scene — the most failure-prone area of the app. Integration tests lock in observed behavior so that refactoring and feature additions don't silently break existing workflows.

### Test layer contract (AUD-018)

The test battery is partitioned into four distinct layers:

1. **`tests/unit/` (Unit Layer)**: Fast, deterministic unit tests verifying isolated models, geometry calculations, algorithms, and services without UI dependencies or full-application initialization.
2. **`tests/ui/` (UI Component Layer)**: Tests exercising individual UI widgets, dialogs, and collapsible panels in isolation. `tests/ui/test_main_window.py` is the designated smoke test for top-level menu bar actions, status bar feeds, and preview mode switching.
3. **`tests/integration/` (Integration Layer)**: Mandatory multi-component end-to-end workflows exercising tool gestures, canvas interactions, command/undo chains, file persistence, and 3D pipelines.
4. **`tests/perf/` (Performance Tier)**: Timing-sensitive performance benchmarks and memory/nfr budget tests deselected by default and run separately under `pytest tests/ -m perf -n 0`.

All integration tests live in `tests/integration/`. Shared fixtures are in `tests/integration/conftest.py`.

### Per-test timeout (hang guard)

Every test runs under `pytest-timeout` (`timeout = 180` in `pyproject.toml`; dev dependency). A hung full-app test therefore fails loudly instead of silently freezing the battery (§11.4, 2026-08-17). If a legitimate test needs longer, mark it `@pytest.mark.timeout(N)` with a comment saying why — do not raise the global value.

**Under branch coverage a test runs slower, by a factor that depends on how much of its work is Python** (about 1.4x for Qt painting, §8.10.10; 9x in one pure-Python measurement, §8.10.5). The Coverage partitions (§8.10.4) trace every non-perf test, and their result feeds the required Coverage check. A test that took 33-76 s in the Test job took 124-157 s there for days, then crossed 180 s on some runs and blocked merges (#918). `tests/slow_test_warning.py`, registered by `tests/conftest.py` for every run, names each test whose setup, call and teardown together take more than half of the limit that applies to it (pytest-timeout times all three): its own `timeout` marker, else `--timeout`, else `PYTEST_TIMEOUT`, else the ini value. Under GitHub Actions the line is a `::warning` annotation on the run. This warning fails nothing, so it cannot be flaky (the duration budget below is the part of the plug-in that fails a run). Only a warning from a Coverage partition is an early warning: a test named in the untraced Test job may be close to the guard, or past it, under coverage already. Treat the warning as a defect: cut the test's work, or give the test a `timeout` marker with a comment saying why, and the warning then measures against that marker.

**A scene query on a labelled plan is linear in the plan.** A plan label ignores the view's transform, so Qt's BSP index cannot place it, and every `itemAt`, `items(point)` or `items(rect)` checks every labelled object and its labels in Python: 5 to 6 ms per query untraced on the 853-object plan of `tests/large_plan.py` (#919). Test hit behaviour with one shape query over the area (`scene.items(area, IntersectsItemShape, …, view.transform())` finds an item only where its shape meets the area; for an item that ignores the view's transform, such as a label, a point query runs the same `collidesWithPath`, while for other items it calls `contains()`, so an item that overrides `contains()` would make the two disagree) plus point queries where they matter, not a grid of thousands of them. `test_no_point_of_a_large_plan_is_a_label_nobody_can_see` went from 4,335 point queries to one area query and 623 point queries: 4 to 5 times faster back to back on one machine, and 17.7 s in Coverage partition (0), where green runs had taken 124-157 s. An untransformable item is returned by `itemAt` when its shape is not empty, whatever PF-CAN-40's wording suggests (#923).

### Test isolation: the user's data directory and the locations Qt hands out

A test process must not read or write anything the user owns — **and neither may it read
another tool's files in the user's home**: an AI client's config holds credentials. Four things
are redirected, all in `tests/conftest.py` at its **import time** — module scope, not a
fixture. pytest imports the root conftest before it collects any test module, so a store that is
built while a module is being *imported* already lands in the test location; a fixture runs
after collection and cannot cover that. (The settings store is the first; §8.8 is its
specification.)

Process isolation does not reset custom-library contents between tests in one
worker. A bundled-catalog search test must supply an empty custom-library stub,
as `test_permaculture_search.py` and `test_plant_search_zero_results.py` do. Keep
the real bundled database, filtering and dialog/provider wiring. The line-package
CI run exposed a two-result assertion failure; priming a custom apple reproduces
it on unchanged master. The original CI writer remains unconfirmed.

| What | Production location | How the suite redirects it |
| ---- | ------------------- | -------------------------- |
| Settings (`QSettings`) | organisation / application of `app.settings` | the two names are rebound to a per-process test key (§8.8, ADR-041) |
| The app-data directory, `services.plant_library.get_app_data_dir()`: custom plants, plant lists, seed inventory, companion rules, weather cache | `%APPDATA%/OpenGardenPlanner` (Windows), `$XDG_DATA_HOME/OpenGardenPlanner` or `~/.local/share/…` (Linux), `~/Library/Application Support/…` (macOS) | `APPDATA` and `XDG_DATA_HOME` are set to a directory of this process, `TEST_DATA_ROOT` (a `tempfile.mkdtemp` named with the pid), removed by `atexit` |
| What the app asks `QStandardPaths.writableLocation` for: `crash.log` and `app.log` (AppDataLocation), the companion, climate and thumbnail caches (AppLocalDataLocation), the default project folder under Documents — which `app.paths.get_projects_dir()` creates | the user's profile, named after the Qt application | the Python-level function is replaced for five locations (`REDIRECTED_QT_LOCATIONS`) and answers with a path under `TEST_DATA_ROOT` — the path only: like Qt it creates nothing, so a writer that forgot its `mkdir` fails here as it would on a first run; every other location is passed through |
| What a LIBRARY keeps for the user. ezdxf 1.4.3 (read in the installed package): it loads `ezdxf.ini` when it is imported, and builds **and writes** a font index, `font_manager_cache.json`, when that is missing | `$XDG_CONFIG_HOME/ezdxf` or `~/.config/ezdxf`; `$XDG_CACHE_HOME/ezdxf` or `~/.cache/ezdxf` — on every platform | `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` are set to folders under `TEST_DATA_ROOT`, on every platform (on Linux that also moves Qt's own settings and cache folders and the AI clients' XDG paths into the test root) |

- **The environment is the whole mechanism for the app-data directory** on Windows and Linux:
  `get_app_data_dir()` reads the variable on every call, so no production override exists or is
  needed, and a **child process** a test starts (a script, the app itself) inherits the
  redirection. That is why it is not a patched function.
- **macOS reads no variable.** There `conftest._rebind_get_app_data_dir` replaces the function
  itself, in the defining module and in every module that bound the name with `from … import`.
  No Mac runs this suite (CI is Linux and Windows): the replacement is exercised by hand in a
  test, the `sys.platform == "darwin"` condition is not. A child process on macOS is not covered.
- **Qt's locations cannot be moved by the environment on Windows** (Qt asks the shell for the
  folders). Hence the Python-level replacement; a test that needs another answer monkeypatches
  `QStandardPaths.writableLocation` as before, and gets the suite's version back afterwards.
  What Qt itself writes from C++ — its shader and QML disk caches — still goes to the folder Qt
  derives from the application name (`pytest-qt-qapp` in a test process): not the user's app
  folder, but not under `TEST_DATA_ROOT` either. A child process is not covered: it does not
  import conftest.
- **Not redirected, by decision:** the temp directory (`tempfile.gettempdir()`), which the
  autosave of an untitled plan and the stylesheet's two arrow images use. Redirecting it would
  move pytest's own `tmp_path` and every library's scratch space. A test that lets an untitled
  plan autosave must sandbox it itself (`tests/integration/test_dynamic_input_overlay.py` shows
  how) — otherwise the real app offers that file for recovery at its next start.
- **Per process, not per test.** Every test of one run shares the redirected directories, as the
  whole suite used to share the real ones. A test that needs an empty library builds its own
  store on `tmp_path` (`PlantListStore(storage_path=…)`) or resets the singleton.
- **`Path.home()` is NOT redirected by the suite, so a test that makes code look there patches
  it.** `services.ai_client_onboarding.detect_clients()` asks every client in its registry, and
  most of their configs hang off the home directory: one test that redirected `APPDATA` for the
  client it was about opened the developer's real `~/.claude.json`, `~/.codex/config.toml`,
  `~/.config/opencode/opencode.jsonc` and `~/.gemini/config/mcp_config.json` (review of L1.1,
  2026-10-11). `tests/unit/test_ai_client_onboarding.py` now gives every test of the module a
  home of its own (an autouse fixture: `Path.home` patched, no client CLI on `PATH`), and the
  test asserts where each config was looked up. The rule for a new test: when the code under
  test resolves `Path.home()`, `~` or a client's config path, the test owns that path.

**A script is not a test: it isolates itself.** A script under `scripts/` that imports the app
runs outside pytest, where none of the above applies. There the settings are the user's own — on
Windows a registry key that no environment variable moves — and `ProjectManager.save()` and
`.load()` end with `add_recent_file`: a generator that writes a fixture through the real
serializer, or a probe that loads one, records it in the user's Recent Files (found 2026-10-11: a
developer's whole list had been replaced by fixture paths). `scripts/script_isolation.py` is the
one place for it, and a script calls it in two steps: `isolate_profile()` under
`if __name__ == "__main__":` **above the first import of the app** (the profile variables —
`USERPROFILE`, `HOME`, `APPDATA`, `LOCALAPPDATA`, the three `XDG_*` — to a temporary directory
of the process), and `isolate()` as **the first statement of `main()`** (that; the two
settings names rebound to a key of the process, cleared at exit; and the stand-in for
`QStandardPaths.writableLocation` — on Windows the variables move `AppDataLocation` and
`DocumentsLocation` but NOT `AppLocalDataLocation` or `CacheLocation`, where the companion,
climate and thumbnail caches live: Qt asks the shell). That stand-in is ONE function,
`script_isolation.redirect_qt_locations`: `tests/conftest.py` loads `script_isolation` and
installs the same one for the suite. Not at import: tests import the fixture generators into
the pytest process, and a second redirection there would take its test key away. **A probe
outside `scripts/`** - in a scratchpad or temp directory, an agent's included - is not read by
the gate below and calls the helper itself, with the repository's `scripts/` on `sys.path`; one
that did not switched off the owner's Welcome dialog (PF-TST-27).

**Every script is read, not a list of them kept.** `tests/integration/test_script_isolation.py`
parses every file under `scripts/`: one that imports the app or builds a Qt application either
calls `script_isolation.isolate()` — with `isolate_profile()` above its first app import and
`isolate()` first in `main()` — or stands on the test's `NOT_ISOLATED` list **with the reason**
(eight today: the isolation itself, a spike benchmark with a helper of its own, three developer
tools that are meant to run in the real profile, three that build no store). A new script that
reaches the app fails the test until it does one or the other. The three that isolate
themselves — `make_bench_plans.py` (until this story it rebound the names to a standing key
nothing cleared, and left the profile alone), `make_scene3d_edge_plan.py`,
`measure_region_work.py` — are each run **as a script, in a child process**: every settings
store the child builds, where its profile variables and Qt's five locations point when it ends,
and that nothing — not a file, not a folder — appeared in the profile it was started with. The
child is handed a decoy pair in place of the production names, so a script that failed to
isolate itself would write there and not into anybody's settings.
`scripts/mutation_check_scene3d.py` imports nothing of the app (its children are pytest). A
probe that is not committed has no such test: write it as a pytest test, or give it the same
two calls.

**A probe that builds the whole `GardenPlannerApp` window** does two more things that
`tests/conftest.py` already does for the suite. It replaces `_show_welcome_dialog`, whose
`exec()` is modal and otherwise leaves the probe waiting on a dialog nobody sees. And it keeps
canvas clicks at least `CanvasView.RULER_SIZE` (20 px) away from the viewport's left and top
edges: a press inside a ruler starts a guide drag, not a canvas gesture, so a probe that aims at
a scene position near the edge measures the wrong thing (#829).

**No test starts another tool.** `detect_clients()` probes a client CLI it finds on `PATH` by
running it. `tests/unit/test_ai_client_onboarding.py` puts no CLI on `PATH` by default and makes
the module's `subprocess.run` raise; a test that plays a CLI replaces it, and the one that only
needs a CLI to be *found* stubs `cli_supported_flags` (it used to stub `which` to
`/usr/local/bin/claude` for every client and let the probe run whatever was there).

Pinned by `tests/integration/test_app_data_isolation.py`: the four variables are assigned at
conftest module scope before the first import of the app (an AST check, the counterpart of
`TestTheRedirectionMechanismItself` for the settings); the directory resolves under
`TEST_DATA_ROOT` and not where it pointed before; a child process inherits it (not asserted on
macOS, where no variable redirects the folder and the child would create the real one); asking
for a Qt location creates nothing and every writer of the app makes its own folder; ezdxf's own
answer for its two folders lies under the test root; the root is gone
when the interpreter has exited; and — end to end — building the whole `GardenPlannerApp`,
running the plant database panel's save path and the plant-list store opens, creates, renames
and lists **nothing** under the place the directory used to be. That last test never touches
the real directory, not even to read it: it computes where it was from what the environment said
before the redirection (`conftest.PRODUCTION_DATA_ENV`) and watches the process's file access
through a `sys.addaudithook` hook (inert outside the test: an audit hook cannot be removed
again). A positive control points the variable at a stand-in directory and shows that the save
is seen there.

### Minimum requirement per US

Each US must have at least one test that exercises its **primary workflow** end to end:

1. Activate the relevant tool (if applicable)
2. Simulate the user gesture (mouse press → move → release)
3. Assert the resulting scene state (item created, property changed, item removed, etc.)

### How tool interaction is tested

Tools expose a direct API that bypasses the Qt event pipeline while still testing real business logic:

```python
tool.mouse_press(event, scene_pos: QPointF)
tool.mouse_move(event, scene_pos: QPointF)
tool.mouse_release(event, scene_pos: QPointF)
```

- `event`: `MagicMock(spec=QMouseEvent)` with `event.button.return_value = Qt.MouseButton.LeftButton`
- `scene_pos`: Qt Y-down scene coordinates (not canvas Y-up coordinates)
- Always disable snapping in tests: `view.set_snap_enabled(False)`

### Standard fixture pattern

```python
@pytest.fixture
def canvas(qtbot):
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return view
```

**The startup Welcome dialog.** The suite silences it for every test, because its `exec()` is modal (PF-TST-11). The session fixture yields the real method, and `tests/integration/test_startup_welcome.py` puts it back for its own tests. Three things are stood in for there: `WelcomeDialog.exec` records instead of blocking (another modal - a Python-level `exec` or a static `QMessageBox` helper - fails the test), the recovery check, and the window's handlers for a picked plan, New and Open. So the startup timer, the settings read, the recent list and the dialog's wiring to the window run as in the product, not the opening of a plan. A spy marks the end of each window's `_startup_sequence`, so no assertion depends on the timer's length (PF-TST-25).

### Coordinate system reminder

> **Framing note.** The "Y-down / (0,0) top-left" label below is Qt's *abstract*
> convention for the raw scene numbers, kept here for test-authoring mechanics (a
> tool test passes raw `scene_pos` numbers and the compass doesn't matter). OGP's
> view applies `scale(zoom, -zoom)`, so those *same* raw coordinates render
> **Y-up**: a larger scene y is visually higher = **north** (§11.4 "Canvas Y-axis
> flip" is the operative rule). That is why the Agent API — which reports the
> identical raw scene y — describes the frame as "origin bottom-left, +y north."
> Both statements are true of the same numbers; they differ only in whether they
> name Qt's storage convention or the on-screen compass.

- **Scene coordinates** (Y-down abstract convention, what tools receive): `(0, 0)` is top-left
- **Canvas coordinates** (Y-up, what the user sees): `(0, 0)` is bottom-left, +y north
- Pass scene coordinates to tool methods; use `view.scene_to_canvas()` / `view.canvas_to_scene()` when conversion is needed

### What integration tests cover

| Category | File | Tests |
|----------|------|-------|
| Drawing workflows | `test_drawing_workflows.py` | Rectangle, Circle, Polygon, Text, cancel |
| Tool switching | `test_tool_switching.py` | Default tool, switch, cancel-on-switch, Escape |
| Selection & resize | `test_selection_and_resize.py` | Select, deselect, move, mid-edge constraint, corner |
| Undo/Redo | `test_undo_redo.py` | Draw→undo, draw→undo→redo, move→undo, multi-action stack |

### CI

Integration tests run automatically in CI (`ci.yml`) alongside unit and widget tests. Qt rendering uses `QT_QPA_PLATFORM=offscreen` — no display server required.

**Wait for the result of the gesture (#930).** A nonempty cache can belong to an
earlier refresh. After selecting a tree, wait for its canopy row; after deselecting,
wait for that row to disappear. Waiting only for nonempty sun evaluations returned
immediately when the initial refresh had already completed, leaving the selection's
timer pending and the row absent under coverage. Keep a pre-populated initial cache
in the regression to force that ordering. Use `qtbot.waitUntil` on the observable
result rather than a fixed sleep or an unrelated ready flag
(`test_unmeasured_selection_and_preview_do_not_collect_shadow_geometry`).

**Fonts on the dev box (PF-TST-26, #562/#573).** On Windows the `offscreen` platform has no font database: Qt falls back to a box engine in which every glyph is as wide as the pixel size and every advance is a whole number (Verdana 9 pt "Today": 60 px, really 34–37 px). A width, a row count or a rounding claim measured there says nothing about real fonts. The suite now registers `verdana.ttf`, `arial.ttf` and `segoeui.ttf` from `%WINDIR%/Fonts` once in the session fixture `tests/conftest.py::ui_font_family`, and makes Verdana 10 the application font when the platform's database is empty. `tests/unit/test_test_font_contract.py` fails if either the chosen family or the application font resolves to the box engine. Measured: `tests/integration/test_plan_sun_controls.py` went from 20 failed / 55 passed / 3 skipped to **78 passed in 76.9 s** on the Windows dev box; Linux CI already had real fonts. `test_plan_timeline.py` no longer registers `arial.ttf` inside one test and leaves it in the process-global database; the session fixture owns it. For real font metrics without a window on screen, `minimal:enable_fonts` remains the manual alternative (`tests/conftest.py` only sets `offscreen` as a default):

```bash
QT_QPA_PLATFORM="minimal:enable_fonts" venv/Scripts/python.exe -m pytest tests/integration/test_plan_sun_controls.py -n 0
```

Fractional advances, which 125 % display scaling and unhinted fonts produce, can be forced in a test at scale 1 with a fractional point size and `QFont.HintingPreference.PreferNoHinting`.

### Render tier (opt-in, Phase 17)

The `offscreen` platform plugin selects Qt Quick's *software* scene graph, which renders no 3D at all — an empty frame, not a wrong one. Tests that must see a real Qt Quick 3D frame therefore form an opt-in **render tier**, skipped unless `OGP_RENDER3D=1` and a display are present:

```bash
OGP_RENDER3D=1 QSG_RHI_BACKEND=opengl QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 \
  xvfb-run -a -s "-screen 0 1920x1080x24" \
  venv/bin/python -m pytest tests/integration/test_quick3d_render.py -n 0
```

On Linux the tier forces `xcb` + OpenGL and is skipped without `DISPLAY` (Mesa llvmpipe in a container needs `libegl1` and `libxcb-cursor0`, and video needs `libpulse0`, PF-CI-18); on Windows it renders with Direct3D 11 — on the GPU, or on WARP with `QSG_RHI_PREFER_SOFTWARE_RENDERER=1`. CI's `render3d` job (§7.4, since L1.2) runs the engine package's render files on both. The render files are `tests/integration/test_quick3d_*.py`, `test_view3d_*_render.py` and `tests/unit/test_render_beauty_board.py`; until L1.10 the L0 spike's `test_spike_q3d_render.py` was the tier's only file. The assertions are about **meaning, never pixel-exact goldens**: shadow-map footprint vs the analytic shadow (IoU ≥ 0.85), north-up ground, the sky's sun at the solar azimuth, picks against a CPU oracle (`core/scene3d/pick_oracle.py`), a clean exit while animating. Headless render tooling writes its own timestamped log and per-phase metrics and arms a watchdog, because a frozen GUI exe has no stdout (PF-E3D-04).

### 8.10.1 Gating our own documentation's shell commands

`tests/unit/test_gate_commands.py` is a static guard over the **commands our
documentation tells people to run** — a category distinct from both unit and
integration tests, and added after a self-inflicted defect worth recording.

The frozen-exe `--selftest` gate was written into several documents at once and
was wrong twice in two commits: first as a naked call PowerShell does not wait
on (returns in ~6 ms with an empty exit code — the gate passes unconditionally),
then with the outer string double-quoted so **bash** expanded `$p` before
PowerShell saw it (`= Start-Process …; exit .ExitCode` — the gate fails
unconditionally, and never launches the exe). Four review rounds used the word
"verified" before anyone executed it.

**What the guard does.** Two rules. **(1)** The command literal may live only in
`SANCTIONED_HOMES` — the canonical definition (`ogp-change-control` §2.8), its
mechanics (`ogp-build-and-run`) and the `CLAUDE.md`/`AGENTS.md` Quick Reference;
every other document must **cite §2.8 by name**. **(2)** Wherever it does appear,
the command must actually work: no `$`/backtick construct bash would expand
first, and a shape (`$p = Start-Process … -Wait -PassThru … exit $p.ExitCode`)
that makes the gate capable of failing.

Rule 1 exists because the first version of this guard did the opposite. Told that
eight documents prescribed a weaker gate, it copied the corrected command into
ten more and policed eighteen copies — in a change whose stated thesis is that a
second copy of a gate list is how a gate goes missing.

**How to test this pattern.** Three rules, each bought with a failure:

1. **Model the shell, not the tokens.** The first implementation used
   `shlex.split(posix=True)` and passed on the known-broken line — `shlex` models
   quoting but not `$`-expansion.
2. **Cover substitution, not just `$NAME`.** The second version was bypassed with
   PowerShell's `$?` idiom, where bash substitutes its own exit status and
   PowerShell then evaluates a constant. `$(…)`, backticks and the special
   parameters all belong in the model.
3. **Pin the teeth against the real defects.** The guard carries the literal
   shipped-broken lines as test cases, so a later simplification cannot quietly
   regress it to a version that passed on them.

Verify a guard of this kind by reintroducing the defect and watching it go red;
a guard that has never been observed failing is an assertion, not a test.

**Documentation identifiers are gated like code.** `tests/unit/test_skill_citations.py`
(`scripts/check_skill_citations.py`, issue #336) resolves every `§N.M`/`section N.M`,
`ADR-0NN`, `FR-*`, and `#NNN` citation in the `SKILL.md` files (both `.claude/skills/`
and `.agents/skills/`) plus `CLAUDE.md`/`AGENTS.md` against the real headings, ADR
files, FR index, and a committed GitHub snapshot (`tests/data/issue_registry.json`,
refreshed via `scripts/refresh_issue_registry.py`) — plus every `` `file.py:line` ``
citation that is actually spelled in the gated form: `` `path.py:N` `` immediately
followed on the same line by a backtick-quoted symbol, e.g. `` `core/object_types.py:671`
`is_bed_type` ``. **A `file.py:line` citation with no trailing symbol is rejected
outright** — an earlier version of this gate made the symbol optional and fell back
to a line-count-only check, which is how that same citation, then wrong by 76 lines
(`core/object_types.py:595/608/622`), sat undetected even after the gate shipped (see
§11.4). A citation spelled out in prose, or as a markdown link (`` [text](path.py#L123) ``),
is invisible to this gate entirely — the same blind spot the i18n gate has for a
string that never reaches `tr()`; normalize a citation into the gated form to bring
it under the gate. It resolves *identifiers*, not *claims* — a citation only has to
point at something that still exists, tolerantly (a `file.py:line` citation passes
if its named symbol, plus any string literal alongside it, is found within 20 lines
of the cited line — small enough to catch every drift incident measured so far,
generous enough that trivial churn doesn't cry wolf). It is **not** a check on how
*selective* the named symbol is: a citation naming a short, common identifier in a
large file (e.g. `execute` in a 2800-line command module) still resolves against a
large fraction of that file's possible line numbers — real but weak protection,
tracked as a named residual rather than a false "resolved" claim (§11.4). §11.4 also
records the rot rate that motivated the gate.

**The decision record is gated as data (#1035, ADR-083).** Each ADR is its own file,
`docs/09-architecture-decisions/ADR-nnn-<slug>.md`, with front matter. The citation gate
accepts `ADR-0NN` only when that file exists and holds the heading `# ADR-0NN:`; the
ADR gate below makes that heading the file's first and only H1.
`tests/unit/test_doc_indexes.py` runs `scripts/generate_doc_indexes.py --check`. Its
rules are listed once, in ADR-083. A hand edit of the generated `README.md` index fails
it, and so does a status that was edited in the body without a run of the generator.

### 8.10.2 Developer quality-gate integration tests

The CI/release CLIs are tested through real subprocesses in temporary repository fixtures
(`tests/integration/test_ci_quality_workflows.py`). The workflows pin check/pass/regression/error
exit codes, read-only checks, version-sync dry runs and repeated application, and unchanged
third-party lock records. Remote GitHub responses are supplied as fixtures; deliberately
failing merge tests belong on a temporary validation base, never master.

### A5 numerical and presentation evidence (#457)

`test_constraint_solver_invariants.py` measures geometry independently of solver
flags: both symmetry axes, signed axis distances, nonzero anchor offsets, coupled
residuals, rigid/deformable pins, incompatible fixed systems, feasible projection,
trial cleanup and exact conflicting IDs. The all-pinned false-convergence regressions
failed before the fix. No iteration count or internal damping constant is pinned.
`test_constraint_descriptors.py` covers every enum with independent English text,
icons and status dots, then installs the compiled German translator and checks the
rendered strings. `test_constraint_presentation_workflow.py` drives a registered
tool and real application panel selection/deletion/undo/redo wiring.
The German workflow also verifies unnamed endpoint text and tooltips, preserving
explicit user names. `test_constraints_panel.py` checks all 52 `ObjectType` labels
against the German catalog; this catches absent entries as well as untranslated
fallbacks. Compare-overlay plant labels share the canonical display-name helper.

`scripts/replay_constraint_mutations.py` uses temporary import overlays and fresh
pytest processes. `--source-ref` replays both solver modules from an explicit revision;
`--selection baseline` excludes the A5 tests. An unmutated control must pass first.
Failures, survivors, invalid runs and timeouts remain distinct; a timeout is not a
killed mutant. The committed A5 evidence records the eight exact substitutions,
source hashes and relevant unit/integration/UI selection. This sampled result is not
a full mutation score. `--inventory-only` records current type-sensitive if conditions.

Do not stage or commit in the checkout while the full suite is running.
`test_gate_commands.py::TestCheckNoSecrets` briefly stages synthetic canary files
in the real Git index, scans them, then removes them. A simultaneous commit can
capture a canary. Wait for suite completion and inspect the staged diff before
committing; review in a separate worktree keeps its index independent.
Repository-wide lint and secret scans must also wait for these tests to finish,
so transient canary files cannot become unrelated lint or scan failures.

### 8.10.3 Constraint tool characterization (#406)

`tests/constraint_tool_helpers.py` drives real CanvasScene/CanvasView tools in raw scene
coordinates with snapping disabled. The per-tool unit files exercise press, move and release;
registered workflows reuse the integration canvas fixture and real ToolManager/command wiring.
Only modal acceptance and input widgets are controlled. Picking, feasibility, solving and graph
commands are never substituted in successful gestures. Capture Qt points by value (QPointF),
not wrappers into a temporary QPolygonF. Initialize rotations through the item's canonical
rotation method; Qt setRotation alone does not update product rotation bookkeeping.

Pin the constraint type, item IDs, anchor types/indexes and target fields; assert the actual
geometry relation, exactly one history entry, graph/geometry undo and the same constraint ID
on redo. Exercise rejected dialogs, empty/repeated picks, conflicts, cancellation, Escape and
tool switching, with overlays cleared. Matrices include 0/45/215-degree rotations, both symmetry
axes, coincidence on points/edges/circles, rectangle/polygon/polyline edges and equal circle sizes.
Mixed-graph rectangle cases retain compatible center alignment, refuse incompatible edge
lengths/fixed-pin movement, and restore exact geometry on probe errors. A registry drift guard
requires a gesture scenario for every registered constraint tool.

The existing coverage parser reports normalized package-relative per-file line/branch counts.
Optional `file_line_floors` extends the package gate; `core/tools/constraint_tool.py` requires
at least 60% full-suite lines. Compare integer covered/total counts; branch counts are reported
separately without a threshold. Missing files and malformed records fail visibly. Linux
rebaselining preserves explicit file floors (ADR-050 addendum).

### A1 trust-boundary testing (#453)

Failing-first tests pin invalid-number rejection, mislabeled HTML caching and
duplicate installer selection. Integration tests drive the real application document
load and update notification/worker paths with network and process launch controlled.
A loopback HTTP fixture proves byte limits apply after gzip decoding. Linux settings
tests run real QSettings in fresh processes with private XDG directories and controlled
umasks; Windows skips only those platform-specific assertions and pins registry parity.
No test executes an installer or calls a paid map provider. Test-layer evidence must
name the platform and locked interpreter, not imply a Windows chmod mock proves Linux.

### Translation gate integration (#496)

`tests/integration/test_translation_gate.py` invokes the real CLI against an isolated
three-locale project, proves a missing target returns nonzero with useful diagnostics,
and checks input files remain unchanged. It also exercises the real language menu,
saved setting and next-window startup translation for every registered locale.
`tests/unit/test_translation_gate.py` mutates both axes: a new locale missing an old key,
and a new source key missing from some or all catalogs. Equal-size wrong-key catalogs,
invalid values/placeholders, stale binaries and stale source declarations fail.

### Constrained gestures and cross-surface invariants (#485, #443)

A gesture that the solver must follow is tested through the real viewport, not by calling
the release handler: `tests/integration/test_constrained_rotation.py` presses the green
rotation handle with `QTest`, moves it and asserts the partner moved **while the button is
still down**, the relation at scene-space anchors (45°, 215°, a wrap-around angle), exactly
one undo entry, and undo/redo restoring angle **and** partner. An angle returned to its start still records partner edits. A no-op with no geometry changes adds no
entry; a FIXED partner stays pinned and the relation reads red; an inter-object
PARALLEL/PERPENDICULAR still refuses the rotation. Partner-plant and partner-bed cases pin
that a correction which moves a partner also re-decides its membership / carries its
plants, and a full-application variant saves and reloads the completed geometry.

A cross-surface invariant is tested on **every edit path that can break it**, through that
path's real entry point: `tests/integration/test_bed_membership_reconciliation.py` covers a
bed's resize/turn/vertex edit (tested service AND the live-applied drag registration), a
plant moved in/out by the move command, a bed moved over / with its plants, array and mirror
copies, the Properties panel's typed width/height, and the agent's `set_vertex`. Each asserts
both sides of the link (`parent_bed_id` and `child_item_ids`), exactly one undo entry, and
undo/redo symmetry. Re-running the command a production caller builds is not a test of that
caller — the panel and the agent failures #443's review found both passed every direct-command
test.

### 8.10.4 The inner loop, and which run is the gate (#509)

**Current scheduling (#601, 26 October 2026; #1051, 29 November 2026).** Both
required checks aggregate partitions. `Test` (uninstrumented) runs the non-perf
suite in four disjoint test-ID hash partitions (`test-shards`, "Test partition
(0..3)") and the translation gate plus the complete perf set at `-n 0` on a fifth,
quiet runner (`test-perf`). Coverage measures four disjoint non-perf partitions
with branch tracing and the perf set on a serial runner. Both partitioned jobs load
the same plug-in, `scripts/ci_shard.py` (`-p scripts.ci_shard --shard=INDEX/4`: a
test runs where `sha256(nodeid) % 4 == INDEX`). The aggregating jobs `Test` and
`Coverage` run `if: always()` — a job skipped because a dependency failed would
report as passing to branch protection — and their first step fails unless every
dependency's result is `success`. `Coverage` then combines all five explicit data
files and enforces the unchanged floors. `Test` joins the four `--durations=0`
reports into the `test-durations-linux` artifact and writes a report-only
comparison with the last successful master run into the job summary
(`scripts/compare_test_durations.py`: the 20 slowest files and tests, new tests
over 5 s, tests over 2 s that doubled; it always exits 0, the gate is #1059). The
3D render tier runs as four module groups per operating system (§8.10.8). This
costs extra setup and collection work in exchange for a shorter critical path; it
does not claim fewer runner minutes. Measured on PR #1064, a run alone: `Test` 8.1 min,
`Coverage` 10.9 min, the whole run 11.2 min (before: 24, 18 and 32.5 min); a run sharing
GitHub Free's 20 concurrent jobs with another branch waited up to 329 s in the queue. Table
and decision: the ADR-058 #1051 addendum. See the [investigation and full marker audit](../11-risks-and-technical-debt/audits/2026-10/ci-latency-601.md).

**Documents-only pull requests run the guard set (#1060, ADR-058 #1060 addendum).** A
documents-only change is a pull request whose every changed file is under `docs/` or is a
`*.md` file in the repository root, and nothing else; a file under `.claude/`, `.agents/`,
`.codex/`, `.github/`, `tests/`, `scripts/`, `src/`, `quality/` or `installer/` is not one. The
`changes` job decides it from the changed files alone (the copy of `scripts/ci_change_scope.py` at the event's immutable base commit,
`pull_request.base.sha`, so a pull request cannot edit its own rule;
`git diff --raw -z --no-renames origin/<base>...HEAD`, where a symbolic link or a submodule
gives `full`) and prints `scope=docs` or
`scope=full`; a push to `master`, an empty list and every error give `full`. For `docs` the
four Test partitions still run, with `-m "guard and not perf"` in place of `addopts`'
`not perf`, and `test-perf`, the Coverage partitions, `coverage-perf` and the render tier are
skipped by the one permitted job condition `if: needs.changes.outputs.scope == 'full'`.
`Test` and `Coverage` keep `if: always()`: their first step requires `changes` to have
succeeded and accepts a skipped job only for `docs`; `Coverage` then prints "documents-only
change: coverage is not measured" and skips its later steps. There is no `paths:` filter: a
required check that never starts never reports. A documents-only change cannot change product
behaviour, but it can break a guard test (a figure, a link, a citation), which is why the
guard set runs. The guard set is only as complete as the marker: `tests/unit/test_guard_marker.py`
finds walking tests by their shape and has known gaps (#1080, #1090, #1096), so
`tests/unit/test_guard_documents_backstop.py` adds a blunt second sweep: an unmarked test that
reaches the repository root and a string naming `docs/` or a root `*.md` fails, unless it is
listed with its reason, and an exemption may not start a process. #1060 marked 26 tests and the wiki-publication module that the sweeps and its reviews found;
#1096 tracks the scan's gaps. The groups in the `Require …` lines use `;`, not `&&`:
under `bash -e` the left side of `&&` runs with errexit ignored, so
`{ test scope = docs && test result = skipped; }` on a line that is not the last returns 1
and the step still passes (bash 5.2, measured; `test_the_require_lines_hold_under_bash` runs
both steps over every combination of results). Pins: `_assert_change_scope_topology` and
`test_change_scope_pin_rejects_a_docs_path_that_leaks` (37 mutations; no `defaults` on the workflow or a job; exactly the three steps of `changes`);
`scripts/replay_gate_mutations.py` replays the issue's five mutations and two more in the
real file.

The audit moves 27 deterministic cases out of the serial set (116 → 89): mark
individual elapsed-time tests, not their entire mixed class. The AST guard reuses
one parse and lexical index per module. The documented-figure guard runs each CLI
sweep once and applies both invariants and prose checks to that output, avoiding
process-local caches that duplicate work across xdist workers. The fifty receiver
cycles assert immediate acyclic teardown; one separate cyclic case uses full GC.
`test_ci_coverage_shards.py` exercises real xdist selection and branch merging;
workflow pins reject omitted measurements and masked failures.
`test_perf_marker_guard.py::test_mixed_budget_groups_mark_methods_instead_of_the_class`
pins the marker scope. `test_gate_commands.py::test_coverage_shards_and_merge_are_pinned` and
`test_coverage_topology_pin_rejects_incomplete_measurements` pin complete,
mandatory producer inputs and their failure propagation;
`test_the_test_partitions_and_their_aggregate_are_pinned` and
`test_test_topology_pin_rejects_a_partition_that_cannot_fail_test` do the same for
`Test` (#1051), including a `--shard` total that differs from the matrix length.
`scripts/replay_gate_mutations.py` replays 40 workflow mutations against the perf,
Test, change-scope, coverage-floor and duration-budget (#1059) pins. The report-only steps of `Test` are the only advisory steps
(`continue-on-error`) in the required jobs.
The phenology 300-plant gate keeps 16 ms in uninstrumented runs, including CI.
Under coverage it uses the existing snapshot-budget tracer factor (10×) without
the CI factor, so tracing cannot masquerade as a product frame-budget regression.
`test_phenology.py::test_the_product_budget_stays_16ms_and_only_tracing_gets_an_allowance`
pins both refusal thresholds. #601's audit records the reproduced traced failure.
A ratio gate cannot take that factor (0.75 times 10 asserts nothing). The scrub-step ratio of
`test_sun_overlay_repaint.py` was such a gate, and it flaked twice: 0.7526 traced (#1066) and
0.829 untraced (#1107). In both runs every round read alike, so the cause was not noise. The
ratio is the platform's cost split between the soft-edge pass (the saving) and the rest of a
step: 0.45-0.47 on the Windows dev box in ten runs, and 0.75-0.83 on CI's Linux runners. The
fix moves what #846 must keep from timing to counting: a settled step paints the feather, and
a scrub step neither paints it nor walks the casters. Removing either saving fails the count,
and the caster-walk one read 0.49 in time, which the old 0.75 bound passed. The timed ratio
stays as a backstop for a new cost: 0.9, or 0.95 under a tracer. A scrub step with no saving
read 0.96. When a timing ratio flakes, first check whether its rounds agree with each other.
If they do, the split is a property of the machine, and the bound needs a measure that does
not depend on it.

The timings and fourteen-case counts below are the original **#509 baseline**.

`addopts` carries `-n auto --dist worksteal -m 'not perf'` (ADR-058), so the **default**
run is parallel. Three things follow from that, and each is a trap worth naming.

| Command | What it is | Measured |
|---|---|---|
| `pytest tests/` | the correctness battery, parallel, perf deselected | **156 s** (`-n 8`) |
| `pytest tests/ -m perf -n 0` | the timing-sensitive tests, which never share a runner | **26 s** |
| `pytest tests/unit` | the natural inner loop for a logic-only change | **193 s** serial, **61 s** parallel |

**The perf tests need `-m perf`, and the marker is about the measurement, not the
directory.** `addopts` deselects them so that a plain `pytest tests/` **collects no
perf test at all** — the most likely way to mistakenly believe they ran. They are
wall-clock budgets, and **7 of the 14 carry that marker *outside* `tests/perf/`**, so the
split is by auditing for wall-clock assertions rather than by listing a directory. That
number is worth writing down precisely, because it changes the invocation:

```powershell
pytest tests/ -m perf -n 0     # all 14 — what CI runs
pytest tests/perf -m perf      # only 7, and it PASSES. The worst kind of wrong.
```

A directory-scoped command is the natural mistake here and it fails **silently** — the
gate is green while half of it never ran. `-m perf` is required because `addopts`' own
`-m 'not perf'` otherwise wins and collects nothing at all; `-n 0` is required because
running these across workers is the condition the split exists to prevent.

**Nested pytest controls pin their own worker count (#921).** An outer `-n 0`
does not reach a subprocess's command line. A child that inherits this repository's
`-n auto` can start another full pool: the broken-QML positive control started
20 workers on the dev box, exhausted Windows commit memory and returned internal
error 3 instead of the expected assertion failure 1. Its single-file child now
passes `-n 0` explicitly. Keep the existing failed-test count, no-skips and named
cause assertions: a resource failure must never satisfy the negative control.
Pinned by `tests/ui/test_quick3d_host.py::test_a_broken_scene_file_fails_the_tier_instead_of_skipping_it`.

The audit that produced the split was, twice, incomplete: it read `tests/perf/` and
grepped for `time.`, and missed four unmarked bounds including two classes literally
named `TestPerf`. `tests/unit/test_perf_marker_guard.py` now closes that mechanically —
it walks each module's AST, follows the timing sources (`time.perf_counter`,
`time.monotonic`, `time.process_time`) across calls, and fails the build if a test orders
a measured duration against a bound without the marker. **12 of the 14 assert a duration;
the other two are marked for scenario consistency**, which is the one thing the guard is
documented not to check — it proves a marker is *required* where it fires, not that every
marker present is needed.

Issue #528 extends this to durations stored in class attributes, including local
support modules. Both call-graph closures use lexical function identities (class
and enclosing functions within the module), so `GroundBaker.bake` cannot inherit
`TimedBaker.bake`'s stopwatch. Regression tests keep both classes in the same
module in both definition orders, check the real ground-bake AST with its helper
restored inline, and preserve the ordinary session's non-timing ordering assertions.
The scan at PR #556 finds 40 duration candidates with no missing markers. Static
call resolution does not follow dynamic receivers, instance aliases, inherited
methods or imported helper functions; support-module attribute carriers are a
separate supported path.

**A local perf reading on Windows may be a throttled one (#616).** On the Windows 11 dev box,
power throttling (EcoQoS) can raise a `-m perf -n 0` run's timings about 1.8× partway through
the run, and the run does not recover. G3's two-tile bench_large edit read 7.8 ms throttled
and 4.3 ms with the test process opted out. The four-tile edit read 14.8 ms in two passes
throttled and 8.4 ms in one pass opted out. A sudden per-move jump from about 8 to about
15 ms, with passes going from 1 to 2, is the signal. During PR #613 it was misread as
machine load, and a throttled master run as "master also needs two passes". #616 adds the opt-out to the test process via `tests/conftest.py::pytest_configure`, so local timing runs are protected against EcoQoS throttling (pinned by `tests/unit/test_power_throttling.py`; PF-TST-33). `scripts/measure_ground_edit.py` opts its own process out.



**Small targeted runs are slower than they were.** Worker start-up dominates when there
is nothing to distribute: one 11-test file measured 2.85 s serially against 5.48 s under
`-n auto`. Pass **`-n 0`** for a single file or a handful of tests. The asymmetry is
deliberate (517 s saved on a full run against 2.6 s added to a small one) but it is a
real cost, and `-n 0` is the documented escape rather than something to discover.

**One test has a duration budget of 20 s on CI (#1059, ADR-058 addendum).** The Test
partitions run pytest with `--duration-budget 20` (`tests/slow_test_warning.py`). A test whose
setup, call and teardown together take more than 20 s, and that has no
`@pytest.mark.slow_ok(reason="…")` marker, is listed under "Tests over the duration budget"
and its partition fails. A `slow_ok` marker with no reason, or with a reason of fewer than four
words, is a collection error: the reason names the cause ("starts two measurement scripts as
child processes"), not the symptom ("slow"). The option is off by default, so a local run
never fails on time. It is not on the Coverage partitions (tracing slows each test by a factor
of its own) and not on the perf runs (they have their own bounds);
`test_only_the_test_partitions_carry_the_duration_budget` in `test_gate_commands.py` pins both, and
`scripts/replay_gate_mutations.py` replays the option's removal. The total run time is not a
gate, because runner speed varies by 37 to 63 % with no code change: when the total is more
than 10 % above the last green master run's, `scripts/compare_test_durations.py` writes one
`::warning` line with both totals and the 10 tests that added the most time, and exits 0.

When a test crosses the budget, repair it before marking it. Run it alone three times
(`-n 0 --durations=5`, take the median), profile it (`python -m cProfile -o t.prof -m pytest
"<id>" -n 0 -q`, then the 30 largest cumulative entries), and choose one of these repairs:
a fixed `qWait` becomes `qtbot.waitUntil(<condition>, timeout=<the old wait>)` when the code
has a condition to read; a child pytest over a whole file runs only the tests its control
needs (with an assertion that the selected tests exist); a Python loop over many points in the
test's own check becomes a numpy operation with the same tolerance; a child process that
repeats another test's work runs once in a module-scoped fixture. Keep the repair when the
median falls by 30 % or more and every assertion stays. Never delete a test or a case, or
shrink a hostile input below what proves the bound, to meet the budget. When no repair fits,
or the cost is product code, mark the test `slow_ok` and name the cost.

A cost that several tests of a process share (the source index of #1055, a module's
`functools.cache`) is paid by whichever test reaches it first in its worker, and under
`--dist worksteal` that test changes from run to run: a budget on it would measure the
schedule (on master one guard read 21.8 s in one run and 6.7 s in the next). So a budgeted
run fills such a cache before the timed phases of the first test that needs it: a
`pytest_runtest_protocol` wrapper in `tests/conftest.py` calls `warm_shared_caches` of
`tests/slow_test_warning.py`, which fills the source index before the first guard test of the
process and calls the `warm_shared_caches()` function of a test's module before the first test
of that module (`test_guard_marker.py`, `test_pitfall_catalogue.py`,
`test_status_literals_are_translated.py`, `test_scene3d_shadow_agreement.py`). pytest times
setup, call and teardown inside the protocol, so the warm-up is in no test's duration (it can
fall inside pytest-timeout's hang guard, which times the protocol). It is lazy: only a worker that runs
such a test pays it, as before #1059 (the source index alone measured 12-15 s and about 1 GB on
the dev box). A module that adds a process cache used by several of its tests defines that
function too, and keeps it pure: no Qt objects, no settings, no network and no fixtures, because
it runs outside every fixture, before the session's isolation fixtures on a worker's first test. A costly module or session fixture still lands on its first test. A failed
warm-up writes one line to stderr and leaves the error to the test. Moved work stays in
sight: each warm-up is timed and printed as a duration line of its own, `warm::<module>` or
`warm::source index` (section "warm-ups of shared caches"), which the CI duration report
sums into the total, and it is held to the same budget: over it, the run fails unless the
cache's module declares a module-level `WARM_REASON` string that names the cause (a blank one
is an error; `tests/source_index.py` declares one). Every `slow_ok` marker that applies to a
test is checked, not only the closest: a blank class-level reason is an error even under a
good method-level one. `--duration-budget` takes a finite number of seconds above 0 only. A test over the budget still reads `passed` in pytest's summary line: the budget's section and the exit code are the verdict.

Measured on the day of the change: the broken-QML control of `test_quick3d_host.py` 29.0 s →
5.1 s (its child runs `TestSceneFile`, not the whole file), the four precocious-bloomer cases
of `test_plant_forge_bloom.py` 70.4 s → 4.4 s (#1058's cell-grid nearest-wood search);
8 tests carry `slow_ok`.

**Which run is the gate (#1054, ADR-085).** CI is the only full run. The rule:

Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`,
then the commands it prints. Also run `ruff check src/ tests/ scripts/`,
`bandit -r src/ --severity-level high` and, after a change of a user-visible string, the
translation gate. Push and open the draft pull request only after a clean senior-reviewer pass. CI runs the full suite, the perf
set and the coverage floors. A pull request is not ready while a required check is red or has
not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change
that is visible in 3D also needs the render tier on a GPU.

The selection is the union, over the changed files, of the test files whose import closure
reaches each one (the eight rules are in the module docstring of `scripts/affected_tests.py`).
`FULL` comes in two kinds. `FULL (harness)` is a global harness change (a conftest,
`pyproject.toml`, the lock, a pytest plug-in, a workflow or action, a deleted or moved `.py`
file, a script a conftest loads): run the full suite locally. `FULL (closure)` means only
that the import closure, or a computed import with no literal prefix, reaches every test: the
tool prints the direct set (the changed test files, the test files that import a changed
module directly, the test files that name a changed file) with the guard set, and CI's full
run is the gate for the rest (owner decision on #1049).
A test the selection misses locally is still caught by CI's full run, and the selection errs
toward `FULL`: a rule that cannot decide answers `FULL`.
The guard set is every test marked `guard`: a test that reads the repository's files and
checks a rule, so it can fail for a change no import reaches (a document, a workflow, a new
file). `tests/unit/test_guard_marker.py` fails when a test that walks the repository
(`rglob`, `os.walk`, `git ls-files`, a `glob` over a repository folder, or a walking
`scripts/` helper such as `check_skill_citations.check_repo`) has no marker. The direction of the risk is the same as
before, one step later: a test outside the selection that fails is found on CI and not on the
developer machine, and the pull request is not ready until CI is green. When a selected run
passes beside a red CI run, §11.4 records the precedent for the fix: request the fixture the
test actually needs rather than inheriting it from a neighbour; and if no rule selected the
failed test, add a rule (ADR-085 holds the replay).

**A guard reads the repository through the shared source index (#1055).** `tests/source_index.py`
lists, reads and parses each repository file once: `files(root, pattern)` (sorted; the walk does
not enter `__pycache__` at any depth, nor `venv`, `.venv` or `.claude/worktrees` under the repository
root; a root outside the repository raises `ValueError`), `tracked_files()` (`git ls-files`),
`text(path)` and `tree(path)`. Every caller gets the same object, so a guard only reads a returned
tree (copy it with `copy.deepcopy` before a change; the ADR-085 addendum says what holds this).
The cache
lives in memory for the process, one per xdist worker, and nothing is stored on disk. Texts cost
about 25 MB, trees about 40 times their text: the four largest workers peak at 5.92 GB in all
instead of 4.04 GB (1.57 GB against 1.13 GB for the highest). Dropping the trees at each module's
end does not lower the highest worker's peak, which one module (`test_settings_chokepoint.py`
parses `src/`, `tests/` and `scripts/`) reaches alone. `text` and `tree` check on every call that the path is a
repository file and refuse any other; a planted file under `tmp_path` goes through
`tree_or_parse` / `text_or_read`, which parse or read it without the cache. The caches are keyed on
the path, the modification time and the size, so a rewritten file is read again, a deleted file
raises `FileNotFoundError` and a repaired file parses; no test writes into the repository's own
tree, and a guard that must see a changed file plants it under `tmp_path`. A guard that asks several tests the same question keeps
its own answer for the process (`_status_arguments`, `scanned_text`, `_flattened_repository_file`
with `functools.cache`; `walking_helpers(ROOT)` in a module variable). `tests/unit/test_guard_marker.py`
counts a call of any public function of the index as a walk. The measurements are in the
ADR-085 addendum.

**Measure a fixture before you shorten it (#1056).** Profile one file at `-n 0` and read the
root fixtures by cumulative time. On Windows almost all of the fixed cost per test was the
registry `QSettings.sync()` at the end of `_reset_app_settings._reset()`, about 5.6 ms a call,
and there were two calls per test. The other root fixtures cost 0.03-0.4 ms each, so the
widget reclaim's event pumps and the two small settings fixtures were left as they are. The
reset after the test now runs only when the test built a store through `create_qsettings()`,
left a singleton, or earned a verdict: the black-hole probe, drifted settings names, or a
factory patch the test did not restore. A wrapper that the fixture installs for the test's
duration counts those builds. The reset before the test always runs, and it is the only
guarantee: it also repairs a store that a test reached past the wrapper, for example through
a name it imported at module scope or a store an earlier test left alive. So a fixture with a
scope wider than one test must not read the store between tests. The root guard fixtures build
their store through `_uncounted_store()`, because they set up after the counter in every test.
Without that, every test would count as a settings user and the skip would never happen.
On Windows the reset before the test also changes nothing when the store already holds
exactly the two guard values (`agent_api/enabled` and `startup/show_welcome`, both False; the
Welcome write moved into `_reset()` for this). A registry `remove` or `setValue` reaches the
registry at once, so a new store in the same process sees every write, synced or not.
`sync()` only flushes the hive: about 2 ms when the wipe made it dirty, 0.00 ms when it is
clean (both measured on #1056). So the saving comes from not wiping and rewriting. Any other
key, or another value, gets the full reset and `sync()` as before. The check reads the
process's own application store with fallbacks switched off: with them on, `allKeys()` also
lists the shared organization-level store, and guard values planted there would pass for the
process's own. The INI backend keeps the
full reset, because there a store's view is a process cache that `sync()` writes to the file.
`tests/unit/test_conftest_settings_reset.py` fails when an autouse fixture starts to count.
It also runs a child session where a key left behind like a crashed session's is gone when the
next test starts, a counted build still gets the reset after its test, a changed or missing
guard is repaired, guards that exist only at organization level do not count, and on Windows a
clean set-up makes no remove, no write and no sync. The child gets no inherited `PYTEST_*`
variable and must run exactly its own cases. `_uncounted_store()` recognises the counter by
identity (`ACTIVE_COUNTER`), because `functools.wraps` copies a function's attributes into a
redirect that wraps it. The measurements are on #1056.

One consequence of parallelism is worth expecting: **a hang presents as a crashed
worker**, not as a clean abort. The `pytest-timeout` guard still applies per test (#448
and the 2026-08-17 stall earn it); xdist kills and restarts the one worker and
continues.


Frozen nonlinear numeric answers need a representable-value bound when replayed
across runtimes. In the F4 master merge, Windows matched 154/160 L0 exposure
samples exactly and six at exactly one binary64 ULP, with production lighting
byte-identical to master. test_scene3d_look permits one math.ulp of the expected
exposure with zero relative tolerance; probe exposure, colours and brightness stay
exact. Never replace such evidence with a broad default relative tolerance.

### 8.10.5 Patterns from the 3D scene pipeline (Phase 17 L1.1)

Patterns `tests/integration/test_footprints_golden.py`, `test_scene3d_snapshot.py`,
`test_scene3d_pipeline.py`, `test_scene3d_edge_plan.py`, `tests/unit/test_scene3d_sync.py` and
`tests/perf/test_scene3d_snapshot_budget.py` established; reuse them where they fit. The last
four were paid for by an independent review that found two interface defects behind a green
suite (ADR-059, "What the first version got wrong").

- **A timing budget is asserted on untraced code.** A budget for pure-Python code cannot be
  asserted under a line tracer: under `pytest --cov=open_garden_planner --cov-branch` — how CI's
  coverage job runs the suite — `snapshot_records` took 78 ms where it took 8.6 ms untraced
  (9×), over its 60 ms budget. (A plain `coverage run` of a probe script had measured 39 ms, so
  measure the way CI runs it.) The budget test detects a tracer (`sys.gettrace()`, or coverage's
  `sys.monitoring` tool on 3.12+) and then asserts only a blow-up tripwire at ten times the
  budget; every untraced run asserts the real one. What a test can pin here is the *logic* — that
  a tracer is detected, and that nothing but a tracer or a CI runner widens the budget — not the
  numbers: a test that asserts `BUDGET == 60` restates a constant and guards nothing. The canvas
  repaint budgets
  (`tests/perf/test_nfr_budgets.py`) have no such rule: run locally under the same tracer they
  read 17–41 ms against their local 16.7 ms and fail (three runs, 2026-10-11); in CI their budget
  is 50 ms.

- **A golden fixture before a move.** When code that many callers depend on is moved or
  re-layered, generate a fixture from the UNCHANGED code first, commit it with a test that passes
  on that code, then move — the fixture's bytes must not change. Store floats as their exact
  `repr` and compare as strings on the platform that generated them; elsewhere require the same
  structure and 1e-9 (the last bit of `math.cos` and of Qt's rotation belongs to the platform's C
  library). Regenerating must be deliberate: an environment variable rewrites the fixture and the
  run **fails**, so it cannot be mistaken for a pass. Pin decoration-dependent inputs explicitly
  (stroke widths, rotation pivots) so a style tweak is not reported as a regression.
- **Incremental == full rebuild.** Anything that applies diffs to keep a second representation in
  step is tested against the trivial implementation: after every step of an edit sequence, the
  incrementally updated state equals the state built from scratch. It needs no oracle and finds
  the bugs a hand-written expected value misses.
- **Fixtures parametrised by applicability, not skips.** A matrix whose cells do not all exist
  (a vertex edit on a circle) gets one fixture per applicable subset (`_stage_fixture`), so the
  report lists exactly the cells that ran. `skipped` stays reserved for the environment.
- **A hover that arrives.** `QGraphicsSceneHoverEvent` cannot be constructed in PyQt6. Drive a
  real one through the view: show it, `centerOn` the *item*, then `QTest.mouseMove` to a point
  30 px away and again onto the target — measured to highlight a selection handle on all five
  shape classes. One move straight onto the target after `centerOn(target)` highlighted the
  handle of a circle but not of an ellipse, rectangle, polygon or polyline (cause not
  identified), and a hover test that does not check would have passed vacuously there. Assert an
  effect of the hover (the handle's highlight brush) before asserting that it changed nothing else.
- **Ask the question the defect would answer wrongly.** A closed fence became a slab over the
  whole garden while "every ring matches the 2D ring", "the mesh validates" and "the top is the
  right height" were all true. Each gate compared a property the wrong solid shared with the
  right one. When a gate guards a *solid*, also measure an extensive quantity — the ground it
  covers (`Record.plan_area_cm2` against the cap area, `verify_builder`'s plan view) — and compare
  it with a number derived another way (a fence's length × its width). And put the awkward shapes
  into a committed plan (`scene3d_edge_cases.ogp`): a gate that runs "over the bench plans" tests
  only what the bench plans contain.
- **A recovery test may use only the interface under test.** The first recovery test called a
  method of the recording double (`RecordingSink.reset()`) before `SceneSync.reset()`, and so
  proved nothing about an engine that has no such method — the real `reset()` left the sink's
  transaction open. Write the fake that fails (`FlakySink`), recover through the protocol alone,
  and compare with a from-scratch run (`assert_recovered`). Then write the fake that *ignores* the
  recovery call and show what catches it (`sink.state() != sync.expected_state()`), so the limit
  of the check is on record.
- **A test's name is a claim.** Three tests promised more than they pinned: one "moving or
  turning" test turned the item *before* taking its baseline, one named for `reset()` never called
  it, one asserted a *lower* bound on an error. Read each new test once asking only "which line
  fails if the named behaviour breaks?"
- **Break the rule and watch the test fail.** `scripts/mutation_check_scene3d.py` applies 180
  single-rule mutations to the pipeline, each against the tests that must notice; its first run
  found a comparison (`Record.same_geometry` on `holes`) no test pinned. It is not in the suite
  (it rewrites source files): run it after changing the pipeline or its tests, and add a mutant
  with every rule.
- **A price list is gated — by hand, on a quiet machine.** `scripts/measure_region_work.py`
  exits 1 when a row of its table costs more than 12 times its price (§8.29.1). The ratio is
  two timings, so the script is not in the suite: run it alone after touching a price, a call
  into the clipper or the cut, and add the FAMILY with every such call — twice the hole in the
  list was a way of asking the clipper that no row measured. What the suite pins is everything
  about it that is not a timing (`tests/integration/test_measure_region_work.py`): the
  verdict, the bound, that `main` returns it, and that each family is what its name says.

### 8.10.6 Patterns from the plant builders (Phase 17 L1.7)

Patterns from `tests/unit/test_plant_art.py`, `tests/unit/test_scene3d_plants.py`,
`tests/integration/test_scene3d_plants.py` and `tests/perf/test_scene3d_plants_budget.py`; the
stories behind them are PF-L3D-01. The first three were there from the start; the rest are what an
independent review found missing behind a green suite.

- **A golden of answers before extracting a rule.** The companion of "a golden fixture before a
  move" for a *function*: before `resolve_sprite` was extracted from the 2D renderer, 1,562 of the
  old resolver's answers were recorded (every key of its map, each in two casings, every bundled
  common and scientific name, the names the gallery sets, junk, and the fallback grid of kinds ×
  categories) and committed alone. The extracted function is then held to the file under every
  way it can be asked. Quirks get pinned on purpose — a rule that users see is not improved inside
  a refactoring.
- **An independent reference by subtraction.** To ask "is this colour the sprite's foliage
  colour?" without painting a mask: render the sprite as shipped and once more with its palette
  replaced by black. Source-over compositing is linear in every layer's colour, so the difference
  of the two images is exactly the ink that depends on the palette; everything drawn from other
  colours cancels. The same trick isolates any one input of a layered drawing. Assert the two
  renders share an alpha channel — then they are the same shapes.
- **Every metric gets a case whose answer is known.** A measuring function is code and can be
  wrong in the flattering direction. `side_silhouette` is asserted to give 1.0 for a plant against
  itself, the hue instrument to *fail* a plant built in another palette
  (`test_the_hue_instrument_tells_palettes_apart`), `verify_builder` to reject a builder that
  reads the transform. Where a gate could pass by construction, add the neighbouring measure the
  gate does not ask for (bounding box → distance from the axis).
- **A known gap is a test, not a sentence in a report.** Where the 3D view could still disagree
  with the plan — a species assigned from the plant database — a test asserted both answers as
  they were. The day the gap was closed (the record now carries the item's own species string)
  that test failed and was rewritten into
  `test_a_species_assigned_from_the_database_is_built_as_the_canvas_draws_it`; until then nobody
  could believe it was closed.
- **A gate the code forces cannot fail: measure before the repair.** The height gate compared
  the mesh's top with the plan's height — after a fit whose last step scales the top onto the
  height. It was green for a squash built 1.6 times too tall and squashed back. Three things make
  such a gate real: (1) the repair step RETURNS what it did (`FitReport`: the builder's own top,
  the scale factors, what was clamped and pressed) and a test bounds it; (2) an independent
  measure of where the thing is — here the height below which 95 % and 99 % of the foliage's
  surface lies (`height_quantiles`), per archetype; (3) the size matrix leaves the diagonal:
  every recipe is also built far wider than tall and far taller than wide, and at its bundled
  small size, whose proportion differs from the mature one. Scaled along its own proportion a
  recipe is seen at one proportion only.
- **The report of a repair is itself tested with a case whose answer is known.**
  `TestFitReport` hands the fit a hand-made plant — 1.3 times too tall, one vertex 1.5 radii out,
  one under the ground — and asserts the report number for number. Without it a report that
  always says "nothing repaired" passes every other test (the mutation check: three such
  mutants were killed by this test alone). The same goes for a repair the builders no longer
  need: since no builder hovers or dips any more, setting a plant down and pressing a vertex onto
  the ground are exercised by this test and by nothing else.
- **"For every X" is tested over every X.** "2D and 3D agree for every plant placed from the
  gallery" was checked for 11 of 86 gallery species and was false for a twelfth. The test now
  takes the gallery's own item list (`build_toolbar_categories`), composes the drag data the way
  the gallery widget does, drops all 100 plants through the real `dropEvent` and compares; a
  second test does the same for all 222 keys of the species map and the strings the rule is odd
  about. When a claim quantifies over a list the code owns, iterate that list — a hand-picked
  sample is a different, weaker claim.
- **With every file shipped, nothing asks about a missing file.** A fall-through for a missing
  resource is dead code in every test that runs against the complete set. Pin it where it lives:
  patch `Path.exists` for one resource (`_MissingFiles` empties the renderer's memos on the way
  in and out) and assert both the answer and what is painted. And keep the OLD implementation,
  statement for statement, in the fixture's generator, so that old and new can be compared under
  conditions the golden never recorded (`scripts/make_sprite_resolution_golden.py
  --differential`).
- **"Calls the shared function" is observed, not read off the source.** Asserting that a
  module's source text contains `resolve_sprite(` proves a string. Substitute the function with
  one that answers something no copy of the rule would (always the palm) and assert that the
  caller returns it.
- **A sample of five is a claim about five.** The no-clones gate compared five fixed ids and
  passed with 0.005 to spare; over other ids a hedge reached 0.984. A gate over a random quantity
  states a distribution: enough ids to have one (twelve per recipe, 66 pairs), bounds on its
  maximum, its 95th percentile and its tail share, and the measured table next to the bounds.
- **The derivation of a constant is a test.** `FOLIAGE_TIP_WEIGHT` was "measured from the
  sprites" by a scratch script. The derivation now runs
  (`test_the_tip_weights_are_measured_from_the_sprites`) and holds the constants to its result;
  three of them moved by 0.03–0.05 when it first did.
- **Timing on a shared machine: counts first, then ratios, then units of work.** A cold build
  that takes 330 ms on a quiet box took 1,200 ms with every core busy — CPU time as much as wall
  time, so the process is slower, not waiting. A millisecond bound is then either too tight for
  the busy hour or meaningless in the quiet one. In order of strength: assert the COUNTS that
  cause the time (shapes built per tick — machine-independent; exact for a first build and a
  cold tick, a roomy bound for a warm one), then a RATIO measured in one process (a warm tick
  costs at most half a cold one; measured 1 : 20), then the time in units of a small reference
  workload timed alongside (`reference_ms`), with a bound of about twice the measured units.
- **A sample's maximum is not a bound: a claim is structural or it is a measurement.** "No
  vertex further than 1.092 canopy radii" was the maximum of 117,000 builds on three
  proportions; one id in 300,000 at a fourth proportion read 1.1006, past the gate the
  requirement stated. Either make the code produce the bound as its LAST operation and test the
  mechanism on input it was not tuned for (500 hostile point clouds handed to the fit), or state
  the number as measured, with its sample, and keep the test as a tripwire well clear of it.
  And sweep the variable the code is keyed on (every proportion step), not a list of sizes that
  happens to land on a quarter of its values.
- **A cache makes "build twice and compare" compare one build with itself.** With the shape
  cache warm, the determinism tests passed with unseeded dice. A test that is about BUILDING
  clears the cache first (`build_cold`), and says so.
- **Count the builds before a test file shares one, and profile before blaming the builder
  (#1058).** A slow geometry file is not proof that it builds the same mesh again. Count
  first: a scratch pytest plug-in (outside the repository, loaded with `-p`) wraps each
  builder and counts its calls per argument tuple. Share a build only where calls divided by
  different tuples is 1.5 or more. The shared build is a module-level `functools.cache`
  helper keyed on hashable arguments only (recipe key, size, seed, LOD). Each numpy array it
  returns that does not come from a `Mesh` gets `setflags(write=False)`; a `Mesh` from
  `from_arrays` is read-only already. A test that checks a cold build, the cache,
  determinism or a build count, or that changes the mesh, builds for itself. In #1058 no
  file reached the ratio (the product caches and the files' own caches already share), and
  the slowest bloom tests spent their time in the test's own every-pair distance check, not
  in `forge_plant`. The cell-by-cell search that replaced it, `_nearest_cm`, is held to the
  every-pair answer bit for bit by a dense known-answer test.
- **A cache is tested at its cap, with the access pattern of its user.** Least-recently-used is
  the worst policy for a consumer that asks for the same keys in the same order every tick: at
  capacity + 1 the hit rate goes from 100 % to 0. Stand a test AT the cap, one past it and far
  past it, counting builds per tick.
- **Break the rule and watch the test fail.** `scripts/mutation_check_plant_art.py` applies
  94 single-rule breaks to a temporary copy of the tree and runs the tests that must
  notice. Twice it found a rule no test pinned — the placeholder's round rim, and the fit's
  set-down once no builder hovered any more. A kill is pytest's exit code 1 AND a named FAILED
  test — never "any non-zero exit": a renamed test id (exit 4) or a collection error (exit 2) is
  a run that did not test the mutant. `tests/unit/test_plant_art_mutation_script.py` pins that
  rule and, on every suite run, that each mutant's pattern still matches its file exactly once
  and each test it names still exists (as `test_scene3d_mutation_script.py` does for the scene
  contract's script).
- **A script that uses the app outside pytest uses the developer's real stores — isolate it, and
  test that with a child process that cannot do harm.** `tests/conftest.py` redirects the
  settings and the app-data directory for the SUITE; a script run by hand gets neither.
  `scripts/measure_plant_art_3d.py scrub` loads plans, `ProjectManager.load` ends with
  `add_recent_file`, and on Windows the settings are the registry, which no environment variable
  redirects (PF-L3D-01). The script now isolates itself at import, before any app import (settings
  names rebound to a per-process test key, profile variables to a temporary directory, both
  undone at exit; a process that is isolated already is left alone). The test runs it in a child
  process without conftest and asserts where the write LANDED — and its driver refuses to load a
  plan unless the settings names are a test key, so a broken isolation fails the test instead of
  writing the developer's recent files. What decides whether a script needs this is measured,
  not guessed: under isolation, list the settings keys and the files in the profile after each
  step (the six other commands of that script, the golden generator and the sprite generator
  create no settings object and write nothing).

### 8.10.7 Patterns from the built world and base stacking (Phase 17 L1.6)

Established by `tests/integration/test_shadow_caster_golden.py`,
`tests/unit/test_shadow_caster_base.py`, `tests/unit/test_scene3d_builders.py` and
`tests/integration/test_scene3d_built_world.py`.

- **A golden before a behaviour change, plus an independent oracle of who changes.** §8.10.5's
  golden pins a refactor (nothing may change). When behaviour changes for ONE class of input, the
  golden pins everything else: generate it from the unchanged code, and store two things per
  scene — the result as it was, and the result of only the inputs the change will NOT touch. The
  test then proves (a) with the change switched off the old result returns, (b) the untouched
  inputs still give the second result, (c) the touched inputs are exactly the expected ones. Which
  inputs are "untouched" is decided in the test by a re-derivation that does not call the new code
  (`_walk` in the golden test): it found that only 22 of bench_small's 45 parented plants stand
  on raised soil — the first draft of the assertion said 45.
- **A geometric claim gets an oracle that shares no code with it.** The swept shadow of a raised
  caster is checked point by point against a ray test (is `q − t·d` inside the footprint for some
  `t` in the height interval?) that knows nothing of polygons, sweeps or the integer grid — next
  to the algebraic identity (the raised shadow is the ground shadow translated). The identity
  alone would pass a wrong formula that is self-consistent.
- **The same oracle catches a region taken as a list of solids.** A caster's rings are one REGION
  (#444): a closed fence's stroke is an outer ring and a hole, and a self-crossing outline is two
  lobes. The repair that makes them simple rings (a zero-width bridge, `SimplifyPolygons`) is
  judged by the same ray oracle on a grid of cells — the polygon answer and "is some point between
  it and the sun inside the region" must agree cell for cell, and the swept-rings answer must not.
  That is what makes "the slit costs no ground" a measurement. It does not adjudicate the 38 cm²
  between the issue's four-rectangle reference and the offset ring (its cells are 400 cm²);
  the ring's own printed area, 818,062.1 against the rectangles' 818,100, does.
  (`tests/integration/test_shadow_region.py`).
- **A builder matrix turns the local geometry, not only the item.** A builder never sees an
  item's rotation (it is the transform's), so "parametrise over rotation" has to mean the
  footprint and the path *inside the local frame*. Doing that found a shed whose ridge lay askew
  to its walls (the bounding box of a turned polygon) and a ridge tile that overshot the eaves
  where the ridge met them at an angle.
- **Assert containment, not only extremes.** "The top is the height" and "the triangle budget
  holds" passed for both defects above. What failed was "every vertex lies inside the footprint
  grown by the overhang" (`outside_distance`) — a statement about the whole solid.
- **Probe points off the axes of symmetry.** A plan-view "is this point covered" test at the
  centre of a symmetric outline sits exactly on an ear-clipping diagonal and reads "not covered"
  under a lid that covers everything. Use points like (37, 11).
- **Plan-view area as the hole detector.** For anything built along a line, the area of the
  union of its triangles seen from above must be about `length × width`; a slab over the
  enclosed area is two orders of magnitude off. Height, validity and budget all pass on the slab.

Added by the senior review's first round (the same story):

- **A golden that is exact on one platform needs a partner that is exact on all of them.** The
  shadow golden compares bit for bit only where it was generated (win32); the CI test jobs run
  on Linux, where the same file is a "to the grid" gate. The partner is the RELEASED module kept
  as a test oracle (`tests/unit/shadow_geometry_v1_29_10.py`, the same git blob as the tag's
  file — the test checks the blob id): old and new functions run side by side on the machine
  under test and must agree exactly, so "unchanged" is proven wherever the suite runs. Say in
  the test's docstring what each platform enforces; and run the tolerant branch everywhere (it
  is implied by the exact one), or it is dead code on the only machine you can watch.
- **Show that a tolerant comparison can fail.** `test_the_portable_comparison_can_fail` feeds
  the Linux gate a coordinate three grid steps off, a lost vertex, a lost polygon, another path
  element, a changed area and a changed heatmap sample, and one single grid step, which must
  pass. A tolerance nobody has seen refuse anything is a guess.
- **A time budget with a CI factor needs a partner without a clock.** 40 ms ×3 on a runner lets
  a per-vertex Python loop pass. `python_calls` (a `sys.setprofile` hook — it leaves coverage's
  trace hook alone) counts the calls a builder makes: the same number for 5 m and 50 m of fence,
  and a wrapper that touches every vertex is caught by 24,000. Not a dict compared with its own
  literal: that test could not fail.
- **A test named after a behaviour drives the behaviour.** "A bed height change recomputes the
  overlay" used to set `parent_bed_id` and call `recompute_now()`. It now executes a height
  command and a re-parent command, waits out the debounce, reads the overlay's painted tip, and
  ends with a negative control (the wiring disconnected: nothing happens).
- **Pin a known limit with its reason.** Three states in which a plant is in a raised bed and
  not on it are tests that state the expected base AND why — so the fix of the underlying gap
  changes them knowingly instead of "fixing a failing test".
- **Measure a disagreement between two models, commit the measurement.** "The 3D body is wider
  than the 2D footprint" was written from the builders' dimensions. Projecting the meshes onto
  the ground (`scripts/measure_built_world_shadows.py`) showed the opposite for three of five
  fence styles. A table in an ADR needs a script a reader can re-run and a test that fails when
  the table goes stale.
- **A mutation check for each fix — committed, or it is a number nobody can check.** Each rule
  of the review rounds is switched off in the source (the link alone lifts; a 3-tuple is a
  caster; no bevel; an unknown style is a picket fence; a container's soil 2 cm low; a block on
  the first ring only; the link point is the bounding rect's centre again; the parent's shape is its
  bounding box …) and the tests that should notice are run:
  `scripts/mutation_check_built_world.py`, next to the scene contract's
  `mutation_check_scene3d.py`. A mutant counts as KILLED only when pytest exits with code 1 and
  names a failed test — a collection error or a crash is reported as BROKEN, not as a kill. The
  first round quoted its count from a script that lived in a scratch folder. (28 mutants when
  it was committed, 30 since the merge of the contract's second round, 32 since the third
  review round, 33 since the plant builder joined the registry; all killed; `--list` prints the current set.) And a mutation script rots between its runs: a mutant whose text
  has left its file mutates nothing. `tests/unit/test_scene3d_builders_mutation_script.py`
  checks on every suite run that each mutant still matches exactly once and that every test
  file and `-k` word it names exists — it found a stale mutant the day it was written (the
  line under `footprint_of`'s guard had moved).
- **A guard that counts a construct must see every spelling of it.** "The containment test
  exists once" matched `x.contains(y.mapFromScene(p))` written as one expression; the same test
  in two statements passed. The guard now follows a mapped point through local names (and a
  parametrised test feeds it both spellings and three near misses), and states the limit that
  remains: attributes, containers, parameters.
- **Pin which input each decision takes when a refactor claims "identical behaviour".** Five
  inline expressions became two shared functions; swapping the point they used passed all 114
  related tests, because no test had a case where the two candidate points differ. One probe
  where they do (a plant under its warning badge at a bed's edge) and one assertion per
  decision turned the claim from read into tested.
- **No universal sentence next to a gate without a measured number.** The truth-gate row said
  that a 3D shadow ends where the 2D one ends, for every kind; the committed script, asked for
  the reach, printed −270 cm for a house. The reach is now a column of the script, and a test
  scans the docs and skills for the claim.
- **A wait on a count can still race an echo: wait for the echo.** `qtbot.wait(400)` after a
  150 ms debounce is a guess about the machine — but its first replacement,
  `waitUntil(count reached)` then `waitUntil(debounce idle)`, was a race of its own and turned
  CI red (`assert 6 == 1 + 4`, one job of two on the same commit). A recompute sets the
  overlay's path; the scene answers with `changed` one event-loop round LATER; `changed` is wired
  to the debounce. Straight after the recompute the timer is idle and the echo is still on its
  way — "idle" is not "nothing pending" — and an echo delivered late carried an unannounced
  edit into a negative control. What holds: wait for the count, **then for the echo you know is
  coming** (a `scene.changed` delivered since that recompute), then for the debounce the echo
  starts, then assert the exact count (`OverlayWatch.settled` in
  `tests/integration/test_scene3d_base_stacking.py`). And make the race a regression that fails
  EVERYWHERE: run the racing step synchronously, so the event loop cannot hide it —
  `TestTheOverlaysOwnEcho` recomputes by a direct call, then runs the control. With the old
  helper it fails three times out of three on any machine.
- **An assertion on a running timer is a duration in disguise.** The regression above first
  asserted `debounce.isActive()` right after the echo arrived — true only while 150 ms have not
  passed, so a slow machine fails it for no reason. What the test means is what the timer DOES
  (one more recompute, which saw the edit), and the lines after it already said that.
- **"Up to N" needs the worst direction.** "The badge moves the point by up to 1.8 cm" was
  read off one axis; the point moves 1.8 cm in x AND in y, 2.55 cm in all, and against a bed
  edge at 45° the margin is the diagonal. State the per-axis figure and the worst case, and pin
  the worst case (a bed turned by 45°: a plant 2.2 cm inside the edge is outside for the link).
- **A source-reading guard needs a census, not only a pattern.** "An `ItemLookup` is constructed
  only in the two walks" matched `ItemLookup(...)` and so never saw an alias import, `make =
  ItemLookup` or `functools.partial(ItemLookup, items)`; and "the local is not stored" matched
  `x = lookup` / `return lookup` and so missed a list, `.append(lookup)`, `setattr`, a tuple, a
  closure. Turn both around: count EVERY appearance of the identifier and allow the few roles
  that are fine; allow the ONE use of the local that is fine (an argument of a named taker) and
  report every other. Then list what a reading still cannot see (`type(lookup)(…)`).
- **A committed script is outside the suite's isolation: measure what it reaches.** The test
  suite rebinds the settings names; a script run by hand has the owner's. For a script that
  must not need isolation, run it AS DOCUMENTED in a child process with `QSettings` replaced by
  a recorder that refuses (so even a failing run cannot touch the real store), an audit hook on
  `open` / `os.mkdir`, and an empty redirected profile
  (`test_run_as_documented_the_script_reaches_no_settings_no_plan_and_no_app_data`). Watch what
  is constructed and opened, not what is imported: importing the `core` package loads the
  settings module and PyQt6 either way.

### 8.10.8 The 3D render tier (Phase 17 L1.2)

3D cannot be rendered in the default test run: `tests/conftest.py` sets
`QT_QPA_PLATFORM=offscreen`, and under that platform Qt Quick falls back to the software scene
graph, which draws no 3D (`View3D` prints "not based on QRhi … is not going to display anything",
the frame comes back white). So tests that need pixels form an opt-in tier.

**Shape.** Two processes with two jobs:

- a **driver** with a real Qt platform (`tests/integration/quick3d_render_driver.py`) only *does*
  engine things — it drives `SceneSync` → `Quick3DSink` → `Quick3DHost`, saves every frame as a
  PNG and writes raw engine answers (picks, the Models read back from the QML scene, upload
  counters, timings, each offscreen frame's own Qt messages) to `result.json`;
- the **tests** (`test_quick3d_render.py`, `test_quick3d_engine.py`, `test_quick3d_selftest.py`)
  only *judge*, in the ordinary offscreen test process, with a CPU projection of their own
  (`shots.top_down_pixel` + `core.scene3d.pose_ring`) — never with the engine's.

The scene definitions are plain engine-free functions in the driver module that both halves
import, so the test predicts from the same records the driver rendered.

**Full Beauty Boards (#892).** The looks and living boards launch a fresh hidden
host for each frame. Together their weather, dusk and truth phases can take
longer than the 780-second deadline for a single driver. These full-board tests
pass `--phase-watchdog-s 780` and give the child 2,700 seconds to exit. The board
logs each named phase and its supervised deadline. Its ordinary CLI still
offers a whole-run `--watchdog-s` for other runs. Use each frame's
`open_ms` and `breakdown_ms` to distinguish host startup from the total amount of
work. The full meadow, wind sequence and low-sun image comparisons are intended
for the hardware render tier.

The paired first-frame check used the bench plan's noon camera at High,
640 × 360, on an otherwise idle RTX 4070 with Direct3D 11. One new process
per frame gave a 7.67–8.07 second range on master (median 7.72) and 7.54–7.76
seconds on the verification branch (median 7.63). These are host-open and
readback timings, including a fresh isolated shader cache, for this machine.

**Which files the CI job runs (#540, #1051).** The `render3d` job (`.github/workflows/ci.yml`) runs the
engine-package files above in four groups per operating system, one runner each, one module
after the other inside a group (`-n 0`): **a** `test_directors_cut_render.py`; **b**
`test_quick3d_lifecycle.py`, `test_quick3d_engine.py`,
`test_living_garden_render.py::test_a_second_ambient_load_on_a_live_host_draws`; **c**
`test_built_materials_render.py`, `test_quick3d_selftest.py`, `test_quick3d_render.py`; **d**
`test_scene3d_ground_render.py`, `test_plant_forge_workspace.py`. Group d alone then runs — as a **separate pytest invocation**, because `-k` filters the
whole session — **`test_view3d_workspace_render.py`**, filtered to the default workspace's G5
close rows and its G6 crash-marker / compatibility / try-hardware rows
(`-m "not perf and not soak" -k "closes_clean or start_that_died or compatibility_mode or
try_hardware"`; 12 tests). This is the only workflow that starts the workspace every user sees;
before #540 CI exercised the engine package and nothing of the default view. Its **G7 memory
soaks** carry the `soak` marker and stay local (twenty app child processes each), and its
wall-clock rows carry `perf`; G5's *never opened* row is also the real-host proof that no Qt
Quick module is imported before 3D is asked for. A software-only adapter (the CI runners'
WARP/llvmpipe) is detected and the workspace shows its compatibility notice, so those rows
accept the notice where a hardware machine asserts none.

A fourth file has another shape for another failure. `test_quick3d_lifecycle.py` runs ONE call
order of the host per child process (`quick3d_lifecycle_child.py`) and judges what that process
reported — because a Qt Quick window grabbed at the wrong moment returns a good image and the
process dies afterwards, and a Python Qt message handler beside a shown window deadlocks it.
No `pytest.raises` can see either, and in the test process it would take the whole run down.
Its orders are written by hand, and twice the order that failed in review was one nobody had
written (a collapsed pane; `showFullScreen()`). So its last test is not: a seeded random walk
— 250 operations a parent can do to an embedded host (collapse the pane, squeeze it to one
pixel, resize, maximise, full screen, minimise, hide and show the pane, the host, the
window), each followed by a look at once, after `wait_ready()`, or after the event loop ran.
Its judge knows only what QT said about the window at that look — its size, and how much of
it is on a screen: the answer is the scene at that size or a refusal; `wait_ready()` True is
followed by a frame; every `wait_ready(t)` is back within `t` plus what Qt had queued for the
window (the matrix queues nothing of its own and allows 2.0 s) and a False within half a
second of silence; and where ALL of the pane is on a screen, a window Qt shows comes up. The
seed is fixed — a failure must be the same failure twice.

**The judge computes; it does not repeat the host** (review round 5). "A frame of the
window's size" was the same inequality in the host and in the judge — less than one device
pixel off — and at 125 % both took the 553 px frame of a 442 px pane for a 443 px one. The
judge now works out what QT makes for a window (`qt_round`: the logical size times the ratio,
half a pixel up, per side) and asks for exactly that; the host has its own formulation (at
most half a pixel off). Two rules written twice are a check; one rule imported is not. The
ratios that matter are the ones strictly between 1 and 1.5 — 100 %, 150 % and 200 % are exact
whatever the tolerance — so the arithmetic runs in the default tier for every width from 2 to
3000 at twelve ratios against `QSize * ratio` asked of Qt
(`test_the_size_check_is_qts_own_rounding_at_every_ratio`), and one row of the matrix runs a
real window at `QT_SCALE_FACTOR=1.25` with the render target held behind
(`test_at_125_percent_a_pane_one_pixel_wider_does_not_get_its_old_frame`); a raw grab in that
row proves the target IS behind — without it the row would prove nothing.

**The matrix must not depend on the screen it runs on** (review round 4: it did — the walk
asked for 1203 and 1500 px wide windows on whatever it found, and on a 1024 px CI runner the
pane lay beyond the edge, where Windows sends no expose; the local tiers were green "only
because every window fits on this screen"). So: every window of the matrix is PLACED on the
screen on purpose (`_splitter_window`); the walk runs twice — once with every size capped by
`availableGeometry()` (asserted: the pane is on the screen whenever it shows), once with the
window where a 1024 × 768 screen leaves it (asserted: the pane WAS shown beyond the edge);
and the condition that broke CI is not waited for, it is made: `pane_without_paint` puts an
event filter on the view that eats `Expose`, `UpdateRequest` and `Paint` — the view is on
the screen and nothing draws it — because whether a machine withholds those by itself was
measured to change within a day (display asleep, display awake; PF-E3D-06).

**Running it** (it opens windows on the desktop):

```bash
# Windows (Git Bash): Direct3D 11 on the real GPU
OGP_RENDER3D=1 venv/Scripts/python.exe -m pytest tests/integration/test_quick3d_render.py \
    tests/integration/test_quick3d_engine.py tests/integration/test_quick3d_selftest.py \
    tests/integration/test_quick3d_lifecycle.py tests/integration/test_scene3d_ground_render.py
# … and on the software rasteriser (WARP — what a GPU-less runner has)
OGP_RENDER3D=1 QSG_RHI_PREFER_SOFTWARE_RENDERER=1 venv/Scripts/python.exe -m pytest <the same files>
# Linux: xvfb + xcb + OpenGL (Mesa llvmpipe in a container)
OGP_RENDER3D=1 QSG_RHI_BACKEND=opengl LIBGL_ALWAYS_SOFTWARE=1 \
    xvfb-run -a -s "-screen 0 1920x1080x24" venv/bin/python -m pytest <the same files>
```

**A sleeping display is not a G2 measurement (#1083).** The edit-latency step reports how many
frames the window presented while its 120 edits ran. A sleeping display presents its first
frame and no more (PF-E3D-06), and the readback then measures the paced window: on the dev box
the same test read p50 487.9 / p95 531.3 ms asleep and passed awake. `test_an_edit_is_in_a_finished_frame_within_50_ms_on_the_small_plan`
skips with the measured p95 and the adapter when `frames_presented` is 0 AND the view had
presented at most one frame before the edits (a sleeping display); if it presented more and
then stopped, the test fails as a regression. Run it with the display awake. The WARP ground soak's
`frames_per_cycle[0]` is the first measured cycle after the driver's own warm-up and may
present nothing within the pass's 0.5 s timeout (CI's llvmpipe reads 0 there on every run);
only the steady cycles assert retired uploads.

**The forge driver keeps a cold Qt cache (#1084).** `render_env(..., share_cache=False)` gives
the plant-forge and flower-budget drivers a private profile instead of the runner's shared
shader/pipeline cache. Twenty shared-cache runs of `test_plant_forge_workspace.py` crashed once
with `0xC000041D` after Qt seeded a 113-shader bytecode cache; twenty cold runs passed. The
private cache costs ~13 s a run (23.5 s shared against 37.0 s cold) and removes the file the
next process could read (PF-TST-45).

**Running it in parallel on a GPU (#1052).** On a developer machine with a hardware GPU one
command runs CI's list plus the default workspace file, or with `--tier full` every render
file, in phases under an OS-held lock (`msvcrt.locking` / `fcntl.flock` on
`~/.ogp-render-tier.lock`; a second start exits with code 2, and the lock dies with its
holder). Its scope is one user profile: two accounts on one machine do not see each other's
lock. Killing the runner alone (SIGKILL, `taskkill /F` without `/T`) releases the lock while
its pytest children and their drivers still render, so stop the whole process tree:

```bash
venv/Scripts/python.exe scripts/run_render_tier.py --tier ci --workers 3   # --dry-run prints the commands
```

Phase A runs the tests without the `render_alone` mark on N workers with `--dist loadfile`
(one module per worker, so its module-scoped driver starts once; `worksteal` would start it
on every worker that gets one of its tests). Phases B (`render_alone`), C (`perf`) and D
(`soak`, full only) run one test at a time. A phase passes only with exit code 0 and at least
one test that ran (from its JUnit report): an empty or all-skipped phase fails the run. Each
phase's child gets `OGP_RENDER3D_PHASE`, so reports land in `<dir>/<phase>/<worker>/`. A
software rasteriser gets one worker (on Linux the render helper's `LIBGL_ALWAYS_SOFTWARE=1`
default counts), and CI's Render 3D job stays at `-n 0`. **The classification rule:** a render-tier test runs ALONE when
it asserts a time, a frame rate, a memory value or a growth rate; has `perf` or `soak`; needs
the keyboard focus, a front window, full screen, a maximised or minimised window or the screen
geometry; renders above 1920 x 1080, a Beauty Board or the Ultra preset; or fails when a
bounded wait runs out (a hang guard far above the measured time does not count). Everything
else is PARALLEL. `tests/unit/test_render_tier_declarations.py` keeps both lists exact, checks
the mark against them, and fails a PARALLEL test that compares a name like `*_ms`, `p95` or
`slope` unless an entry says why it is no time. A mixed module pays its driver twice: once in
A for its parallel tests and once in B for its alone tests. Measured: see the table below.

Measured 2026-11-29 on the dev box (RTX 4070, 12 GB, Direct3D 11), `--tier ci`, nothing else
on the GPU (another agent may have run short CPU-only commands):

| Run | Wall time | A parallel | B alone | C perf | Peak GPU memory |
|---|---|---|---|---|---|
| serial `-n 0 -m "not perf and not soak"`, master, 3 runs | 1345 / 1326 / 1307 s (median 1326) | - | - | - | 2656 MiB |
| runner, 3 workers, 1 run | 1182 s | 305 s | 686 s | 191 s | 2911 MiB |

135 tests were ALONE and 150 PARALLEL when this was measured (the guard's tripwire holds today's
count). Phase B is 58 % of the runner's wall time (A + B, the
same tests as the serial run, is 991 s: 0.75 of serial): `test_quick3d_lifecycle.py` (351 s
serial) and the workspace file (150 s) are alone by rule, and the mixed modules start their
driver again in B. That is #1052's stop condition, so the worker sweep (1-4 workers, three
runs each) and the measured default for `--workers` are deferred to after #1053, which reduces
the driver starts of the two alone files and of the mixed modules (ADR-058 addendum, #1052).
The one failure, in C, `test_a_pan_step_beside_the_live_3d_view_costs_at_most_1_3_times`
(canvas 874 x 881 against 874 x 921), fails on master alone too (#1068). **#1144 fixed
its precondition (#1178):** the scenario clamps its request to the work area, measures
`canvas.viewport()` and grows the window by the measured difference, so the Plan and
Split canvases are the same size before the ratio is compared. Verified 2026-12-10 on
the RTX 4070, two runs: canvas 862 x 909 in BOTH modes and a ratio of 0.971 against
the 1.3 bound.

**Fewer driver starts, a warm Qt cache (#1053).** Classify by the fixture or scenario that
costs, not by the test that reads it: the ground's keep-alive scenarios, which sample memory,
have a driver of their own (`memory`), so its 15 picture and count tests (20 IDs) run in A and
only the six memory readers and the perf test run alone. Two tests that started the same child
with the same arguments share a module fixture (the default-adapter self-test; the plant
forge's correctness run). And with `OGP_RENDER3D_CACHE_DIR` set, on Windows,
`quick3d_render_support.share_qt_cache` makes each profile's Qt cache location (Qt Quick 3D's
shader cache, the pipeline cache, the QML cache) a junction to `<dir>/<xdist worker>`, `gw0`
without workers: the children of one test process already shared one profile, so what the
link adds is that phases B, C and D continue phase A's first worker's warm cache. The runner
sets one folder for the run; unset (CI, a bare `pytest`) nothing changes; Linux is left out
(Qt names the location after the driver script there, not measured). A cold profile cost the
render driver 67 s and a warm one 21 s, on the RTX 4070 and on WARP alike; its effect on a
whole runner run was not measured apart from the other changes. Measured and not
kept (under the issue's 10 % rule): the director's cut's scenarios in shared drivers (204.5 s
to 191.3 s, -6.5 %), `flat_roof_fill` in the module driver (no gain), splitting the engine
driver's 30-edit loop out of phase A (0.6 s of a 37 s driver). The built-materials module's
cost is 32-33 fresh sky light probes in the product's `render_records`, about 6 s each on the
GPU and 18 s on llvmpipe (#1053, comment of 2026-11-29): a change there is product code.

| Runner, `--tier ci` (master `b61eba8c` = before) | Wall time | A | B | C | B share | Peak GPU memory |
|---|---|---|---|---|---|---|
| before, 3 workers | 1637 s | 307 s | 911 s | 420 s | 56 % | 2931 MiB |
| after, 1 worker | 1810 s | 681 s | 784 s | 344 s | 43 % | 2947 MiB |
| after, 2 workers | 1498 s | 417 s | 728 s | 353 s | 49 % | 3123 MiB |
| after, 3 workers, 2 runs | 1376 / 1108 s | 276 / 359 s | 737 / 613 s | 364 / 136 s | 54 / 55 % | 2942 / 11888 MiB (the second with another process's 11.5 GB) |
| after, 4 workers | 1192 s | 272 s | 710 s | 211 s | 60 % | 2979 MiB |

One run per row except where it says so, with other agents' CPU-heavy test runs on the same
machine at the same time (one more reason to read ratios, not seconds); the second
three-worker run shared the GPU with another process that held 11.5 GB, and its third run
was stopped for that. The two `--workers 1` and `2` rows ran before a fix that lets B continue
A's cache at more than one worker (`gw0`, review round 1), so they are not quite like for
like. The selection module's 120-edit loop and timed walk (`test_view3d_selection_render.py`,
`--tier full` only) were not measured and stay in its shared fixture.
Phase B is still above half of the wall time at three and four workers: what remains in it
is alone by rule, `test_quick3d_lifecycle.py` (one child per call order, about 400 s) and
the workspace file (the whole app, maximised on a fresh store, about 155 s). Phase A gains
little past three workers: one module, `test_built_materials_render.py` (205 s), is its
floor. C varies with #1083 (the workspace edit bound read about 500 ms a frame on these
runs; the display asleep is the suspicion). **The default stays `--workers 3`,
provisionally**: the faster of its two runs had an A of 276 s, close to the single
four-worker run's 272 s (the other read 359 s, beside another process on the GPU), with one
process less on the GPU and no new failure in its two runs, where the one four-worker run
lost the plant-forge driver to a `0xC000041D` exit (PF-TST-34, #1084; it had seeded its
pipeline cache from the shared folder) and the one-worker run a lifecycle control whose
process did not die (`unguarded_grab_show`, a file this change does not touch). Neither
repeated: twelve more runs of the forge and engine drivers on one shared cache passed.
Failing before and after: #1083 (three ground WARP readers and the edit bound, in all runs but
the second three-worker one). The pan step (#1144) no longer fails; the #1178 precondition
fix was verified on 2026-12-10 (above). A 40-run repetition of the plant-forge driver on
2026-12-10 (20 alone-phase runs with a shared seeded cache and 20 without, RTX 4070) passed
every time, so #1084 is closed as not reproducible; the driver's faulthandler-to-file
plumbing now leaves a Python stack if it recurs.

Without `OGP_RENDER3D=1` the tier skips with a reason; on Linux it also needs `DISPLAY`. The
helper (`quick3d_render_support.render_env`) gives the DRIVER the real platform and this
checkout's code — the pytest process itself stays offscreen. CI runs the tier in the `render3d`
job (§7.4), which is not a required check. Measured 2026-10-11 on the dev box, after review
round 2: the tier's 96 tests take about four minutes on an RTX 4070 (237 s; 95 passed and one
control reported, not asserted, on Windows) and on WARP (251 s; the two hardware-only budgets
skip there) — with another suite running on the machine; the lifecycle matrix, one process per
call order and several attempts per control, is about two minutes of it. After review round
3 (100 tests: two window-state orders, the random walk and the control of its judge joined):
99 passed and one control reported, not asserted, in 321 s on the RTX 4070, and 97 passed, the
two hardware-only budgets skipped and the one control reported, in 244 s on WARP; the walk
alone took 105 s on the GPU. After review round 4 (104 tests: the second walk and three rows
joined): 103 passed and one control reported, not asserted, in 458 s on the RTX 4070 and 101
passed, the two hardware-only budgets skipped and the control reported, in 355 s on WARP.
After round 5 (105 tests: the 125 % row joined): 104 passed and the control reported in 411 s
on the RTX 4070; 102 passed, the two budgets skipped and the control reported in 287 s on
WARP; the lifecycle file alone on xcb in the container, 41 passed and 4 skipped in 159 s.

**Linux without a Linux machine.** The CI job's stack — Ubuntu 24.04, xvfb, xcb, OpenGL on
Mesa llvmpipe, Python 3.11, the repository's lock — fits in a container, and Docker on the
developer's machine runs the tier there in minutes. That is how the round-2 tree was measured
on xcb before it was pushed, after the round-1 tree had met xcb for the first time in a red
CI job: 88 passed and 8 skipped in under two minutes (round 3: 92 passed and 8 skipped in 184 s;
round 4: 96 passed and 8 skipped in 241 s). A container is
not GitHub's runner; say which one a number came from.

**The tier below it.** Not everything about the engine needs pixels. Under the offscreen
platform `Garden.qml` still loads and Models are still created, posed, tinted, destroyed and
read back, so `tests/ui/test_quick3d_host.py` checks the scene file, every sink call as it
arrives in the QML scene, the sun / ground / camera mapping, the state machine's rules (with
Qt's predicates put where a real window system would put them), the closed-host contract, the
sink's teardown in every order and the recovery after a failed engine call — in the DEFAULT
run, on every machine and in the required CI job. This is also what keeps the `ui` coverage
floor: on Linux, where CI measures, the default tier covers 1,176 of the engine package's 1,325
statements with this file and 789 of the same 1,325 without it (one measurement on one tree,
after review round 2; 94 of the statements it cannot reach are the Windows-only supervising
process of `runlog.py`).

**Its canary contains no product code.** A child process first creates a bare `QQuickView` with
inline `import QtQuick3D` QML. If THAT fails, the platform cannot create Qt Quick 3D objects and
the module skips (on CI it fails: the runners can). The first canary built a `Quick3DHost`, so
a `Garden.qml` that did not load turned the whole file into 32 skips and 0 failures — the guard
skipped exactly the defect it stood in front of. The positive control is a test of its own: the
file is run again in a child pytest with every host pointed at a scene file that does not load,
and must report failures and not one skip (measured: 9 failed, 43 errors, 12 passed, 0 skipped).

**Rules the tier is built on** (each one paid for):

- **Meaning, never golden images.** A box is where the CPU projection puts it (mask IoU), a
  face is lit or not (a luma ratio), a click hits what a CPU ray oracle says. The same
  assertions hold on a GPU, on WARP and on llvmpipe; WARP and the GPU differed by at most 4 of
  255 on a probe frame.
- **Predict in the truth view.** The top-down orthographic shot is not tone-mapped, so a pixel
  is linear radiance and can be *computed*: a lit horizontal face shows
  `tint × (sun brightness × sin(elevation) × sun colour + fill)`; predicted 167.2, measured 171.
- **Every gate has a control that makes it fire.** The mirrored and swapped mappings are
  predicted and must NOT match (IoU 0.000); the wrong rotation sense must not match (0.288 at
  17°); each shader file is broken once and must fail the render; a `QQuickWidget` in the
  embedding test must turn the window into an RHI surface. Angles that cannot tell two senses
  apart (0°, 90° for a rectangle) are not enough — the matrix has two that can.
- **`grab()` on a live host is the only moment of certainty.** The tier never waits for a frame
  to be presented (PF-E3D-06: with the display asleep a visible window presents one frame and
  then none); every step is "change, grab, judge" — after `wait_ready()` said the host is live,
  an answer the driver checks at every place it asks.
- **A crash is not an exception: one call order per process.** The lifecycle matrix starts a
  child per order and takes `END` on the last line as "survived". Controls do what the guard
  forbids, on the raw view, and must fail the way that was measured — die, hang, or answer
  with a frame the judge finds wrong. They only die while the window is still alive in the
  next passes of the event loop: the first version of the control let its host go out of
  scope and "survived" 6 of 6.
- **The judge does not ask the suspect.** The first matrix judged every frame by the state
  the host reported for it — and was blind to a host that reported the wrong state: "live" in
  a collapsed pane (a blank frame, accepted), "new" for a window xcb had already created (the
  order pinned as safe, from a Windows measurement, killed the Linux job). Now a table says,
  per order and per step, what a truthful host MUST answer — a frame of the window's size with
  the probe box at the predicted pixels, a pick that hits it and a projection onto the view's
  centre; or a refusal — and the reported state is checked last, against the answer. Where
  the platform decides (is a window exposed right after `show()`?) the table says "either,
  never a wrong frame", and pins what Windows was measured to do. The window's size, too, is
  asked of Qt (`QWindow.width()`), not of the host.
- **A control is asserted where it was measured, and reported elsewhere.** A crash that was
  measured on Direct3D is not a fact about xcb, and the other way round: `show(); hide();
  grab()` survives on one and kills on the other. Each control names its platforms; on any
  other it is `xfail` without `strict`, so the log of the first run there says `XFAIL` or
  `XPASS` — which is the measurement, to be promoted to an assertion.
- **No Python Qt message handler beside a shown window — not in a test either.** pytest-qt
  installs one for every test (its log capture, measured: `_QtMessageCapture`). What is
  measured about the default `offscreen` platform is an ABSENCE, not a fact: Qt logs "Loading
  backend software" there and names no render loop (on Direct3D 11 and on xcb it says
  "threaded render loop"), and the in-process host tier never hung under that handler. An
  absence is nothing to build on — and a test that shows a host on a REAL platform inside
  the pytest process would deadlock. So real-platform hosts live in child processes, an
  in-process test that shows a host is marked `@pytest.mark.no_qt_log`
  (`tests/ui/test_quick3d_host.py` is, as a module), and no test of that file installs a
  Python handler while a host is shown (the file pins it about itself). The driver
  installs none for its shown-host scenarios (it would deadlock: §8.29.2). Two witnesses
  report instead, and each has a positive control: an OFFSCREEN frame records its own
  messages, on the calling thread (a broken shader fails the render, and the report says no
  message arrived on another thread); for a SHOWN window Qt prints its messages to the
  driver's stderr in a fixed pattern (`QT_MESSAGE_PATTERN`, `QT_FORCE_STDERR_LOGGING` — on
  Windows a process without a console logs to the debugger otherwise), the driver marks each
  scenario, and the test classifies them (a broken shader in a shown window leaves the driver
  at exit code 0 — and is found on stderr, in the scenario it belongs to).
- **A child never sees the developer's data, and leaves nothing in the developer's profile.**
  Every child a test of the engine package starts gets its environment from ONE helper
  (`quick3d_render_support.isolated_env`; `render_env` adds the real Qt platform): the
  variables the app's data directory hangs on (`APPDATA`, `XDG_DATA_HOME`, `XDG_CONFIG_HOME`)
  point into the test's own `tmp_path`, and the user profile itself — which `QStandardPaths`
  and the graphics driver's caches follow, on Windows via `USERPROFILE`, never via `APPDATA`,
  elsewhere via `HOME`, which every XDG location without a variable of its own falls back to
  — is a temp directory of the test process's own, removed at exit. (It is the parent's
  environment with those variables replaced, not an empty one; off Windows two read-only
  lookups survive the move by name: Python's per-user site directory and the X display's
  cookie.) A child that builds the real main window also takes a settings store of its own,
  as `tests/conftest.py` does for the test process. Tests pin the environment handed to the
  child, and that every `env=` a test of the package passes is a call of the helper or a
  variable the same function builds from one and from nothing else (the first guard accepted
  any variable that was called `env`). The SETTINGS store is the one thing no variable
  moves on Windows — a registry key — so the helper also hands every child a start-up hook
  that rebinds the store's names before the child can build one (§8.8, "Child processes"). The lesson behind it: a test once ran the app's log-directory
  helper under a throwaway identity and left a directory in the real roaming profile. The
  test PROCESS itself is isolated by `tests/conftest.py` ("Test isolation", above) — but a
  child does not import conftest, and what conftest replaces in Python (`QStandardPaths`)
  does not reach Qt's own C++: the QML engine writes a compiled copy of every scene file it
  loads into the per-user cache. The in-process host tier loads a fresh copy of `Garden.qml`
  per control (788 such files had piled up in the developer's cache folder), so it switches
  the QML disk cache off for the test process (`QML_DISABLE_DISK_CACHE`, set at import).
- **A recovery is proven against a reference, not against itself.** After a failed engine call,
  `sync.reset()` and `sync.apply(...)`: the sink's state is compared with
  `sync.expected_state()`, the engine's Models with that reference part for part, the frame
  with the CPU prediction — and the half-applied frame in between is looked at, too.
- **At rest means exactly at rest.** Boxes whose every vertex has the full wind weight, in a
  wind 40 times the look's, must lie on the pixels their meshes predict (IoU 1.000, 0.00 px);
  the control removes the shaders' rest factor and the same boxes sit 10.2 and 18.9 px away.
- **The driver records, the test asserts.** A number measured and asserted in the same process
  as the engine can confirm itself. Timings and counters are written down raw; bounds live in
  the tests, with the measured value in the docstring.
- **Budgets only on hardware.** A software rasteriser says nothing about a GPU: timing bounds
  skip themselves when the adapter is WARP / llvmpipe (the adapter's name is read from Qt's
  `qt.rhi.general` output). An adapter the run could not NAME is a failure, not a waiver — the
  first version counted "unknown" as software and would have skipped both budgets green.
  Structural gates (surface types, upload counts) run everywhere.
- **Pick something you can see.** "The frame changed after the edit" is only a test if the
  edited item is visible: the first version moved a chair standing behind a tree and got two
  identical frames. The session edits the two largest solids.
- **A failing run must leave its pictures.** `OGP_RENDER3D_ARTIFACTS` makes every driver run
  copy its frames, `result.json` and log there; CI uploads the directory even when the job fails.
  Each test process writes into a folder of its own (`<dir>/<xdist worker or main>/`, under
  `<dir>/<phase>/` when `scripts/run_render_tier.py` ran it; #1052), and a report with a fixed
  name goes through `quick3d_render_support.artifact_path`, so two workers or two phases never
  write the same file. A plain pytest run, as on CI, writes `<dir>/main/`.

### 8.10.9 Patterns from the 3D workspace (Phase 17 L1.3)

How the workspace (§8.29.3, ADR-060) is tested, and the patterns worth reusing.

**Three tiers, one seam.**

| Tier | Files | What stands in for the engine |
|---|---|---|
| default, no GPU | `tests/unit/test_scene3d_camera.py`, `test_view3d_init_guard.py`, `test_sim_clock_subscription.py`, `test_plain_text.py`; `tests/ui/test_view3d_orbit_input.py`; `tests/integration/test_view3d_sync_controller.py`, `test_plan_revision.py` (the scene's plan revision), `test_view3d_plan_revision.py` (what starts a pass, in the real window), `test_view3d_workspace_widget.py`, `test_view3d_workspace.py` (the §8.10 workflow through a real `GardenPlannerApp`) | `Workspace.engine_factory` returns a stand-in host and a `RecordingSink` — every sink call of an edit session is asserted exactly |
| default, offscreen host | `tests/ui/test_view3d_host_seams.py` (marked `no_qt_log`) | the real `Quick3DHost`, never shown |
| render (`OGP_RENDER3D=1`) | `tests/integration/test_view3d_workspace_render.py` | nothing: the app's own `main()` in a child process on a real device |

- **Replace the engine at the documented seam, not by patching.** `window._workspace.engine_factory
  = factory` before the first switch to 3D. The stand-in host is twenty lines: it records what it
  is told and has a `health()` the test can set.
- **Drive the real signals.** The controller tests execute real commands on a real canvas scene
  and let `QGraphicsScene.changed`, the undo stack's `stack_changed` and the sim clock's channels
  do the rest; "one pass per turn" is only a fact when the turn is Qt's.
- **Assert identity where the rule is "unchanged".** The camera rule compares the pose object
  (`camera.pose is pose`), the goal, the moving flag and the number of camera calls the host got —
  around each of 100 edits. "Approximately the same pose" would pass a camera that drifts.
- **Order on the GUI thread is tested with a paint log, not a sleep.** `PaintLog` (an event filter)
  notes the label's text at every `Paint`; a wrapper around `snapshot_records` notes what had been
  painted when the first snapshot STARTS. The test keeps the GUI thread busy first, so that every
  timer of the start is overdue — the case in which a timer would win.
- **A clock the test holds.** "Quiet for half a second" is read through `workspace._now`; the
  release tests replace it and advance it by hand. No test of a time rule sleeps.
- **Wait for a HELD pass by condition, never by a fixed wait.** The first pass of a document is
  held until its "Building the 3D view…" notice was painted, or for `BUILD_NOTICE_WAIT_MS`
  (250 ms) when the label is not painted, and runs `CATCH_UP_MS` later: about 55 ms with the
  paint, about 300 ms without, measured — and a loaded CI runner can be the second case. The
  story's helpers (`Bench.settle()`, 57 uses, and `_calls()`) waited a fixed 80 ms; with the
  notice's paint withheld from the workspace (a scratch pytest plugin) 21 widget tests and 2
  main-window tests failed, and on the Linux runner one did (`problems_text()` read `''`; the
  pass ran in the test's TEARDOWN). `test_view3d_workspace_widget.pipeline_settled(workspace)`
  is the one condition — no first pass held, none posted, none on the catch-up timer —
  and `wait_for_pipeline()` waits the old minimum and then for it. A test that must read
  BEFORE the fallback (the notice holds the pass back) says so beside its fixed wait. Read a
  result AT the signal that produced it where the claim is "never late": the refused-item
  test records `problems_text()` inside a slot on `controller.applied`.
- **"At rest" is the view's own answer, not a helper's private-timer list (#1015).**
  `Workspace.at_rest()` is the one place: the controller's `idle`, the forge queue and
  timer, the camera, the held first pass and the shadow fit. `workspace_settled` delegates
  to it; a new deferred step is one line there, where the timer is booked.
- **A fixed settle is a duration, not a state (#1018).** `Rig.settle()` used 70 ms; on a
  loaded box the geometry lane's answer arrived later, so a pass that asked the lane was
  counted before its apply. It now waits for the controller's owed work (`dirty` /
  `ground_owed`, or a given-up pass) with a bounded Qt elapsed timer, then drains the turn
  it settled in. The bound is an instrument guard, not the wait.
- **A cap on a state wait is a hang guard, not a measurement (#1006).** The forge-upgrade
  wait polls the sink's own vertex count; llvmpipe under a loaded CI runner needed more
  than the old 10 s cap, so it is 60 s. A fast machine returns at once.
- **One retirement counter, on the protocol (#1014).** `EngineSink.items_retired` is the
  sink's fact; `RecordingSink` answers it with the adapter's own
  `core.scene3d.model_reuse_key` rule, and no per-pass `len(removed) + len(geometry)`
  estimate exists. A resize keeps every part's Model, so an expectation that it retires
  one was a property of the estimate, not of production.
- **Ask about your own object, not about a count of a shared list.** The theme registry
  (`ui/theme._theme_listeners`) is the process's — under xdist, the worker's: every window an
  earlier test built and left dead has its listener on it, and one theme change takes all of
  them off at once. "The list is one shorter" measured them (CI: `assert 1 == 3 - 1`); "THIS
  coordinator's listener (`SunExposureCoordinator.theme_listener`) is no longer on it" does
  not. A control test reproduces the count's failure on purpose.

**Scripting the REAL app — the workspace gate.** `workspace_gate_hook.py` runs inside the app's
own process (from source: imported by `workspace_gate_child.py` before `main()`; frozen: a
PyInstaller runtime hook of `installer/workspace_gate.spec`) and plays a scenario on the GUI
thread once the main window exists.

> **Rule: no scripted run of the app opens a plan on the production settings names.** A plan
> load writes Recent Files and a clean close writes the window geometry — on Windows into a
> registry key that no environment variable moves. The hook rebinds the two names before
> anything builds a store, records every store by the names Qt reports for it, and ends the
> process with exit code 97 BEFORE a store under any other organisation exists. That is proven
> in the default tier (`test_workspace_gate.py`: `main()` on a plan; a decoy organisation
> refused) before the gate is used once on a real platform, and asserted again inside the
> frozen exe.

- The hook is READ by tests, never imported: importing it rebinds the settings names of the
  importing process. A test pins who may import it.
- A scenario is a generator that yields "wait this long" or "wait until this is true"; every
  step is written to the report at once, so a process that dies leaves the last step it reached.
- The verdict (`GateRun.problems()`): the exit code, a failed step, any Qt warning or error on
  stderr (Qt's own handler, never a Python one), any ERROR line in the child's `app.log`, and a
  run that did not end with a closed window.
- **A gate run talks to nobody.** The hook answers every `urllib.request.urlopen` of the child
  with "offline" at once and counts the calls; every run asserts `network == "offline"`. Before
  that, every frozen run asked GitHub for a newer release two seconds after its window existed,
  and a close while that request was in flight aborted the process (0xC0000409) — the gate
  depended on how fast GitHub answered. The abort itself was a defect of the shipped app,
  fixed on master by `core.worker_lifecycle` (#480); the gates stay offline all the same.

**Measuring rules, each paid for** (PF-E3D-07 has the wrong versions):

- **"A frame" is a finished readback taken the moment the pass committed** — inside a slot on
  `controller.applied` — not `frameSwapped`, and not after `processEvents()` (which adds the
  rest of the 2D side's turn to the 3D number). State the window and pane size with the number:
  a readback grows with the pane's pixels.
- **A memory soak takes no frame inside its measured loop.** A readback renders a frame of its
  own that is never presented, and what it holds stays until a presented frame ends: a soak
  that reads back every cycle measures the readback (twenty rebuilds with the view's frames
  withheld: 1.5 MB per rebuild without a readback, 8.5 with one per rebuild). ONE frame
  before the loop and ONE after it prove the picture; in between the scenario waits on
  `health().frames_presented`, never on a grab. The readback stays the measuring device of
  the LATENCY and PICTURE scenarios, where it is what is being timed or looked at.
- **The soak is judged twice: presenting, and with frames withheld.** Qt frees a destroyed
  Model's buffers at the end of a presented frame, and with the display asleep Windows
  presents none — so `run_gate` sets Qt's `QT_D3D_NO_VBLANK_THREAD=1` by default (update
  requests by timer: no scenario may depend on whether the dev box's display is awake), the
  soak reports how many frames each rebuild presented, and the test asserts at least one.
  The second slope takes the frames away on purpose (`frames="withheld"`: the engine
  story's no-paint filter on the view) and asserts that none was presented.
- **A stand-in host records what must not be called.** The GPU-less tests' host has `grab`,
  `wait_ready`, `pick` and `project` — each only appends its name to a list — so "the
  workspace takes no frame from the live view" is an assertion on that list after every
  steady path ran, beside a scan of the source that would also see a call no test reaches.
- **A slope gate needs its control and its "off" run.** The soak runs with the fix, with 25 MB
  kept per reload (must FAIL) and with the fix out of reach (reported): three numbers from one
  instrument on one machine.
- **A gate measures the product — a known leak gets an allowance derived from the run, not a
  configuration nobody ships** (L1.5 review 3, P1-2). The ground bake made two G7 gates fail on
  a Qt bug (#532: every cache release keeps about half of the same-size tile textures). Turning
  the bake OFF for the gate measured something that does not ship, and a fixed "regression
  ceiling" of 60 MB per rebuild (about three grounds of the bench plan) could not fail. Now the
  soak REPORTS what the ground's textures hold (`ground_texture_mb`: tiles × width × height × 4
  × 4/3 for the mips) and how many releases it made; the bound is `LEAK_BOUND_MB_PER_RELOAD` +
  0.6 × that per release × releases per reload (`known_532_allowance_mb`), and the failure
  message names #532 and the Qt source lines. The control is judged against the same bound,
  and keeps 25 MB per reload BEYOND the allowance (a fixed 25 MB sat 3 MB above the raised
  bound in an instrument that swings ±10 MB a run). A `xfail` tripwire holds the product's
  GPU slope to the PLAIN bound — it passes the day the leak is gone; it is not strict, because
  on the bench plan the leak reads about as much as the bound (+9.3 to +11.4 MB per rebuild
  against 10 in eight runs, seven of them under 10: XPASS, XFAIL, XPASS in review 3's three). Model churn alone (the
  bake off) stays as an additional variant against the plain bound. *The instrument's limit,
  measured in the same runs:* private bytes swing by ±100 to 200 MB from one reload to the
  next on this tree, with the bake on or off, so a ten-point slope reads ±13 on a flat curve
  (Model churn alone: −12.3, +7.5, +8.0, +13.3 in four runs — the last above the plain bound,
  its GPU slope +0.8); the GPU slope is the stable reading. And "the same picture" before
  and after a soak allows 2 of 255 per pixel (`SAME_IMAGE_TOLERANCE`): since the L1.4 sky,
  six sky pixels differ by 1 in about half the runs, at the story's head as well.
- **A fixed `QT_HASH_SEED` does not make the leak share repeatable enough to tighten G7**
  (#667, decided from the numbers on 2026-11-24). QTBUG-151940's leaked share depends on the
  process's `QHash` seed, so the soak child was started with `QT_HASH_SEED=0` (PR #989). Five
  bake-on runs with the fixed seed and five with random seeds, alternating, on the RTX 4070
  (bench_small, 20 rebuilds, 20 cache releases in every run): the GPU slope read −7.1, +8.0,
  +1.7, +7.1, +9.0 MB per reload with the fixed seed (spread 16.1, median 7.1) and +7.2, +6.6,
  +10.6, +10.6, +10.3 with random seeds (spread 4.0, median 10.3); committed memory 10.4 to 15.3
  and 10.0 to 16.6. DXGI's own run-to-run noise dominates, and the fixed seed sampled a
  SMALLER leak than the product's seeds. So the tripwire stays non-strict, `KNOWN_532_SHARE`
  stays 0.6, and the soak child runs the app's random seed again (`gate_extra_environment`
  keeps `hash_seed` as a measuring switch). Every one of the ten runs stayed under the
  bound (21.7). These runs predate the soak's settle including the shadow fit (#531,
  `workspace_settled`, about 250 ms more per reload), so a later comparison must not mix the
  two timings.
- **A cost per step needs content that repeats** (#1013, PF-E3D-39). A held date that runs on
  is new content every day: the forge cache fills to its 64 MB cap with new 2 % buckets, the
  outline memories gain an entry per regrowth pass, the trees grow, and the plan's own planting
  dates arrive (`bench_small.ogp` plants 61 on 2026-04-15). Divided by the steps of a 60 s run
  that read 0.25 MB a step. `date_playback(window="2025-06-10:2025-08-10")` bounces the date
  between two days and reads committed memory each time it is back at the first one
  (`cycles`, `mb_per_cycle`), and `reload="skip"` is the same run with no buffer handed to the
  engine: 1.10 against 1.20 MB a cycle. Count what the arm did (`regrowth_passes`,
  `destroyed_in_hold`, the bytes in live geometry per cycle) before reading what it measured:
  two early arms named "light only" and "no sky" still regrew and still built skies.
- **Compare two modes along the same path, in alternating short blocks.** The 2D pan cost in
  Split against Plan: six rounds of 60 steps each, every block from the same scroll position
  along the same pixels, the canvas at the same size in both, every step checked to have
  scrolled. Report the medians and the fastest tenth.
- **Committed memory, not the working set; and ask DXGI for VRAM** —
  `IDXGIAdapter3::QueryVideoMemoryInfo` through `ctypes` (`workspace_gate_measure.gpu_dedicated_mb`).

**Checking that a test bites.** After the tests were green, each rule was broken once in the
source — one text mutant at a time, the story's tests run, the file restored — and a mutant that
survived got a test (the sets are listed in ADR-060, Validation).

**Wall-clock gates carry `perf`; the default tier keeps their load-proof half** (ADR-058).
`tests/unit/test_perf_marker_guard.py` follows timing sources through the call graph, so a
helper that only WAITS but reads a clock (`Live.quiet()` measured its stable time with
`time.monotonic()`) makes every test that calls it "wall-clock sensitive": it now counts 25 ms
turns and asserts nothing about how long they took. A gate whose statement IS about time keeps
two forms. "A repaint takes no snapshot while it happens" asserts that the canvas was never
still for the quiet time inside the activity — wall clock, so the strict form is `perf`
(`test_a_repaint_in_the_real_window_takes_no_snapshot_while_it_happens`, run with
`pytest tests/ -m perf -n 0`); the default tier asserts what holds under any load — no repaint
starts a pass of its own, every pass in and after the activity is the net's and finds nothing
(`…_never_starts_a_pass_of_its_own`). The same split for the render tier: G2 (edit → frame) and
G11 (pan cost ratio) are `perf` too, so the whole workspace render file on the GPU is
`OGP_RENDER3D=1 pytest tests/integration/test_view3d_workspace_render.py -m "perf or not perf" -n 0`.

**Pin a layout at the size where it broke, with every notice at once, in every language.** "The
strip fits" was believed after the notices moved to rows of their own; the test at the review's
size (main window 1366 px, Split → a 455 px pane) with the longest compatibility sentence, its
button and two refused items found two sentences that were still on BUTTONS, squeezed below
their text (German: 220 px for 488 needed). Assert per visible label `wordWrap()` and
`height() >= heightForWidth(width())`, per visible button `width() >= sizeHint().width()` and its
right edge inside the pane. The app starts maximised: `showNormal()` before `resize()`.

**A test owns no process-wide state, and the suite's order is part of the test** (PF-E3D-07 item
13: two tests of this story were green in every run of its own files and red in the whole
suite). Compare a process-wide table with what was in it BEFORE the test — hold those entries
for the test's length — never with zero. Compare a widget only with one in the same state: a
widget that was never shown is not polished, and under an application style sheet an earlier
test left behind it measures differently from a shown one. Run the whole default tier in its
own order before a story's files are believed.

### 8.10.10 Parity against the 2D canvas, and counting instead of timing (Phase 17 L1.5)

The ground bake (§8.29.5) must paint what the canvas paints. How that is tested, and what each
rule was bought with (`tests/integration/test_scene3d_ground_bake.py`,
`tests/integration/ground_bake_support.py`, `tests/unit/test_path_style_paint.py`; the render
tier: `tests/integration/test_scene3d_ground_render.py`):

- **The reference is the canvas's own render, on the bake's own pixel grid.** A test-owned
  `CanvasScene` holds the items; `services.scene_rendering.render_scene_region` renders it with
  labels and shadows off at the bake's resolution, and the baker is given the canvas's background
  colour as its bare colour (`GroundBaker(bare_rgb=canvas_rgb())`) — the two images are then
  comparable pixel for pixel, with no mask and no tolerance for "the background". Never compare
  against a stored golden image: it pins yesterday's canvas.
- **Bake once as ONE tile, once as tiles.** `tile_px=2048` makes the test plan a single tile:
  that bake must be the canvas's render **bit for bit** (mean 0, max 0), turned or not — it shows
  the painter is right. The 512-px bake of the same scene then shows only what tile borders add,
  and the bound for it is stated with its cause (a hairline clipped per device: mean ≤ 0.016).
  A single tolerance over both hides a wrong brush origin behind "antialiasing".
- **State the largest single difference and how many pixels differ, not only the mean.** A mean
  of 0.001 is one wrong dash in a megapixel. The dashed-outline tests assert where the differing
  pixels lie (one place, at most 40 px across).
- **Straddle on purpose.** Every parity case is placed across a tile border and across a corner
  where four tiles meet, turned by an angle that is no multiple of 45°, with odd sub-pixel
  offsets — the cases a centred, upright fixture cannot fail.
- **When the reference itself is wrong, judge by arithmetic.** Over 9.5 km of line outside the
  image Qt's dasher loses the dash phase (it agreed with the arithmetic at 261 of 393 sampled
  places), so the 19-km dashed line is judged against where the dashes must be, computed in the
  test, not against the canvas.
- **Orientation needs an asymmetric fixture and its mirror images.** `bench_small.ogp` baked
  against its canvas render: normalised cross-correlation 0.99999999 for the identity, −0.28 /
  −0.09 / 0.005 for the three flips. In the render tier the same four numbers are taken between
  the engine's top-down frame and the bake — after bringing the bake into the frame's terms
  (linear light, the mean over the texels a frame pixel covers): compared naively the identity
  scored 0.93, compared like with like 0.98.
- **The live scene is spied on, with a control.** `selectionChanged`, `scene.changed` and every
  item's visibility are recorded while the scene is baked with a selection active; the same spies
  must fire for the old way (hide, render, restore), or they prove nothing.
- **Hostile input is pinned by counts, never by a clock** (§8.11): elements generated, steps of
  the walk, dashes charged, records painted, tiles painted, entries held, comparisons made, the
  size of the image a sprite renderer is asked for, points read by the snapshot — each with a
  control that shows the instrument sees what it bounds (the canvas's own walk over the same
  19-km line: 475,001 elements; the bake's five tiles: under 4,000). A test of a bound runs AT
  the bound and one beyond it (16,384 and 16,385 vertices; a budget spent to the last element by
  the first path).
- **Incremental == full, bit for bit.** After a scripted edit session through the app's own
  commands the tile set equals a fresh baker's on the final records (`SceneSync.expected_state`),
  and an untouched tile is the same OBJECT as before the edit — identity, not equality, is what
  the sink's "upload nothing" rests on.
- **Render tier: a seam is judged where it would be, with two controls.** Regions of one colour
  crossed by a tile border must have a luma spread below 2 (measured 0.0 to 0.7); the same
  measurement must see a 2 cm gap between the quads (48) and a texture set to repeat (7.9). The
  repeat control needs a lawn whose tiles have ANOTHER colour at their opposite edge — on a
  uniform lawn a repeating texture is invisible.
- **Render tier: a leak gate reads objects first, memory second — and measures what a live
  view does.** `ground_tiles.textures_alive()` (the textures whose C++ object exists, asked of sip) holds the keep-alive
  rule on every backend. The memory slope (Theil–Sen over the second half of twenty cycles, with
  a control that keeps every texture) is taken on the machine's own adapter AND on a software
  rasteriser, whose textures are in the process's own memory. The soak takes NO frame in its
  measured loop: the gate's first version called `grab()` after every re-bake, measured the
  grab instead of the re-bake (+16 MB a cycle on a Direct3D 11 window that presents nothing,
  +0.00 without the grab) and excused the result as an expected failure. The gate is
  unconditional now; the grabbing soak is kept as the CONTROL that shows the effect, and is
  reported as not run where the window presents (PF-L3D-04, the grab() paragraph of archive/07-l1-5-ground-bake.md). Nothing but the re-bake belongs in
  the measured loop — not a query of the QML scene either: per cycle the test reads counters on
  the Python side and reads the scene back once, after the loop. And say which CELL a run was:
  on a hardware window that presents nothing the soak renders nothing, so that cell cannot see
  the graphics side — the test prints it, and a presenting hardware window stays a manual check.
- **Render tier: updates without a frame between them are a case of their own.** Every scenario
  of the first delivery re-baked, took a frame, and re-baked the SAME tiles — which hid a tile
  that turned white when another tile was re-textured after it, or one frame after its replaced
  texture was let go (PF-L3D-04). `ground_retexture` drives five sequences (one tile twice, five
  times, two tiles in turn, a frame between, the other tile after a frame), lets the replaced
  textures go as a presenting window would, and judges each tile's colour against a reference
  frame of that colour — right after the last update and again one frame later.
- **A bound that drops something is tested by WHAT it drops.** "At most 256 records a tile" was
  pinned by counts and still dropped the lawn. `tests/integration/test_scene3d_ground_rules.py`
  paints the same records once more without tiles and without bounds (`unbounded`) and asserts
  where the capped ground differs from that picture and what is there: pavers missing, the lawn
  never. A count says how much was left out; only a picture says whether it mattered.
- **… and on more than one geometry.** The first fix of that rule was pinned with a lawn that
  was the plan rectangle — the one lawn that covers every tile whole — and passed; 10 cm inside
  the plan's edge the same lawn was dropped again. A rule about "what covers the tile" is tested
  with a cover that ends ON the tile's edge, one just inside it, and one that covers a third of
  the tile.
- **A class of defect is guarded by behaviour, not by reading the source.** "Every writer keeps
  an item's style attributes in step with its brush and pen" was first guarded by an AST scan
  for functions that build an item from an item; a review planted six forgetful operations and
  the scan saw one (it knew a keyword spelling and two folders). The guard is now a teardown
  fixture (`tests/integration/conftest.py::_every_item_says_what_it_paints`): every
  `CanvasScene` an integration test builds is tracked, and at the end of the test every item in
  it must satisfy `core.item_look.style_gaps(item) == []` — whatever tool, panel slot, undo,
  loader branch or test helper wrote it. A test that puts an item out of step on purpose says so
  with `@pytest.mark.style_gaps_allowed("why")`. The guard costs 7 ms for the 495-item reference
  plan and 30 ms for 2,000 textured rectangles; it cannot see a writer no integration test
  drives, an item that left its scene, or a scene built by a module-scoped fixture. Its own
  teeth are tested with the six planted operations (`TestTheGuard`). The scan is kept as a map
  of the derivation sites, not as the guard.
- **A time budget is tested with a clock the test owns.** `GroundBaker(budget_s=3.0,
  clock=Ticks())`: a clock that advances one second a reading makes "three tiles a call" an exact
  count. The strongest assertion is the invariant, held after EVERY call of a random edit
  session: a tile that is not pending is the finished picture of the records as they are now, and
  a pending one is the very object it was. One measured row with the real clock belongs in the
  docs, not in an assertion.
- **A reviewed fix is not pinned until a mutant of it dies.** Each rule of the review round was
  broken once in the source (a cover never seen, the budget never spent, a failure cleared by
  another tile, the paint turn not carried, …): 23 mutants, 23 killed — the first run left one
  alive (an edge THROUGH a tile was never the deciding fact in a test), and the test that kills
  it is the one that would have missed the defect.
  Review round 2's rules: 63 mutants, all killed.
- **A leak gate reads the median STEP, not a slope that one step can tilt (Ruling R41).** G6
  first read Theil–Sen over the last ten cycles of twenty (the median of all pairwise slopes).
  On WARP a curve flat at 813–814 MB took ONE step of +20.6 MB at cycle 15 and was flat again —
  and read +2.80 MB a cycle, over the bound of 2.0: a step in the middle of the window tilts
  most PAIRS, so the median of pairs moves (1 of 4 runs that day). A leak adds memory every
  cycle; an allocator takes one more block once. G6 now reads the MEDIAN of the last ten
  cycles' growth (`ground_bake_render_driver.tail_growth`): a leak is most of the steps — the
  median is its size (+32 MB a cycle for the control, which still fails the bound by far) — and
  one step is one of ten: the median is about 0. The bound is unchanged (2.0 MB a cycle); the
  measured curves are pinned in the default tier
  (`tests/unit/test_scene3d_ground.py::TestTheLeakGatesStatistic`, which also shows the old
  statistic reading the step as > 2.0). *Its blind spot, measured the same day:* a leak that
  strikes less often than every other cycle is a minority of the steps — a release every fifth
  cycle stepped a curve up by 10 to 25 MB at each release (+44 MB over twenty cycles) and the
  median of the steps read +0.07. G6 leaks per re-bake, every cycle, so the gate sees what it
  is for; a soak for an occasional leak must look at the total growth as well.
- **A pass the controller owes is counted, never waited for by the clock.** The wiring tests
  (`tests/integration/test_scene3d_ground_wiring.py`) give the workspace's controller a baker
  with a budget of 0 — one tile a pass at least, so every multi-pass path is taken — and wait
  for `Scene3DController.idle` (no pass owed, posted, on a timer, or the ground's — and a
  controller that gave up is idle: nothing runs before a change). Then they count: one snapshot
  per edit and none per ground pass (`snapshot_count`, `ground_count`,
  `TickReport.ground_pass`), `unannounced_changes == 0` after the net's quiet time, the sink's
  state equal to `expected_state()` once nothing is pending, and a tile not yet painted after a
  document change BARE. Ordering claims are made INSIDE a pass's `applied` slot
  (`GroundRig.during`): a 0 ms timer armed in ground pass 5 must fire before ground pass 7
  (it starves no timer). A failure that repeats is a sink that refuses the same tile every
  time (review 3's probe, `TileZeroRefused`): after a second of event loop `recovery_count <= 1`,
  `idle`, ONE ERROR line, a note in the list — and the next edit, and a new document, try
  again. The workspace's own handling of a ground pass is pinned with a test clock that jumps
  10 s after the edit's pass: no ground pass hands the look a sun, and the release is due.
- **The wall-clock gates run on the quiet runner.** G3 — a two-tile edit's bake in at most
  10 ms in the median, a four-tile edit's in 20 ms and two passes (#615, decided) — carries
  `@pytest.mark.perf` (ADR-058, §8.10.4): beside eight workers it read 11.58 ms. So does its
  render-tier twin, whose median is taken in the driver process
  (`test_scene3d_ground_render.py::test_one_small_edit_re_bakes_within_the_time_budget`; the
  rest of that test stays in the render tier — review 3, P2-1). Unlike the pure-Python budgets
  of §8.10.5, G3 asserts its real bound under coverage's tracer too. The bake is mostly Qt
  painting; the tracer slows its Python share, about 1.4× in all on bench_large, not 9×.
  Measured interleaved in PR #613 on the dev box with the test process opted out of power
  throttling: border 3.8–3.9 → 5.2–5.5 ms, corner 6.8–7.2 → 9.9–10.0 ms. Do not add a
  tracer factor back: the one tried in PR #613 weakened master's gate. G3 prints its
  readings in every serial (`-n 0`) run's log. G3's stopwatch is an ATTRIBUTE of
  `tests/integration/ground_bake_support.py::TimedBaker`. Issue #528 makes the perf-marker
  guard (`tests/unit/test_perf_marker_guard.py`) follow that carrier and require the marker.
  The class originally moved to the support module to avoid the guard's bare-name collision;
  lexical function identities now keep timed and ordinary `bake` methods distinct even
  within one module. Everything else is counted.
- **A fix kept over another branch's mechanism is pinned by putting that branch's code back.**
  Where `master` fixed a defect this story had fixed too, `master`'s mechanism won the merge; for
  every fix the story KEPT, a scratch check put the integration branch's code back at that place
  (a whole file, or the one hunk) and ran the pinning tests: each had to fail (10 of 10 did — the
  loader and saver, the corner tools, trim, `clone_with_points`, the fresh line, the panel's undo,
  the two style painters, and `restore_stored_look` on a stroke of no kind).

### 8.10.11 Patterns from the looks, the sky and the wind (Phase 17 L1.4)

How the look (§8.29.4, ADR-059 addendum "looks, sky and the animation policy") is tested, and the
patterns worth reusing.

| Tier | Files | What stands in for the engine |
|---|---|---|
| default, no GPU | `tests/unit/test_scene3d_look.py` (the rig, the ramps, the presets, the auto preset, sky staleness), `test_view3d_look_settings.py`, `test_board_probes.py`, `test_render_beauty_board.py`, `test_quick3d_pure.py` (the mapping); `tests/integration/test_view3d_look_controller.py`, `test_view3d_looks.py` (§8.10: a scripted day in a real `GardenPlannerApp`) | a recording host (`set_look` / `set_sky` / wind calls, a `health()` the test sets) and a `RecordingSink` |
| default, offscreen host | `tests/ui/test_quick3d_host.py` (`TestKeyLight`, `TestSky`, `TestWind`) | the real `Quick3DHost`, never shown: properties read back from the QML scene |
| render (`OGP_RENDER3D=1`) | `tests/integration/test_view3d_looks_render.py` + its window driver `view3d_looks_driver.py` | nothing: the production board as a child process, on the GPU and on WARP |

- **Pin the port against the source, at a resolution finer than any step.** The rig is compared
  with the L0 spike's functions at every quarter degree from 0.5° to 40.25° (and the night rig on
  its own); a deliberate
  difference is a test of its own that names it and its measured reason (two: the night fog's
  energy, the night ground hemisphere's).
- **Continuity is a bound on adjacent samples, then a finer sweep.** No step in sun colour,
  exposure, sky or fog between adjacent half degrees above a stated bound — and a sweep ten
  times finer (0.05°) finds no cliff between them (a ramp can be continuous at the half
  degrees and jump in between).
- **A state machine fed with synthetic series.** `AutoPreset` has no clock of its own; a `Feed`
  helper plays frame counts at chosen times: slow, fast, noisy around each threshold (it must not
  oscillate), stalled (it must hold), a single hitch, a counter that starts over. The controller
  tests replace its clock and drive its timer slot by hand — no test of a time rule sleeps.
- **Assert the look as data, then in pixels.** The default tier asserts `host.looks[-1] ==
  look_for(sun, preset)` — equality of frozen data — and the counts of sky builds and wind
  calls; the render tier asks the engine whether the frames say the same.
- **The light's direction is read back from the scene the engine draws from**, not from what
  Python sent: the quaternion on the QML light rotates (0, 0, −1) onto −`SunState.direction_scene`
  mapped to the engine frame, for a sweep of elevations and azimuths, and onto the moon's stated
  direction at night.
- **An instrument needs a positive control in the same run.** The speckle gate runs the board
  once more with `sharpnessAmount` 0.08 in a copied scene file (the control must fire); the
  memory soak runs once more with a scene file whose `buildSky` never destroys the old Texture
  (the slope must exceed four times the bound); every probe of `board_probes.py` is tested on
  synthetic frames where the answer is known (a shadow painted where the 2D geometry puts it
  scores 1; shifted, it scores low).
- **A soak takes no frame inside its measured loop** (ADR-060 decision 17): one readback before,
  one after (they must be equal), twenty sun changes in between with the frames presented — and
  once with the frames withheld, as on a sleeping display.
- **A sequence A → B → C, then a frame after the old objects are gone.** The sky driver builds
  three skies with a frame after each, destroys nothing by hand, then renders twice more: the
  last sky must still be there, its sun at the solar azimuth (the Qt texture trap, #476, breaks
  exactly this).
- **The render tier's one wall-clock bound is `perf`** (ADR-058): the software adapter's frame
  time. Run the file with `-n 0 -m "perf or not perf"`.
- **No test of the look depends on a sleeping or awake display**: the window driver presents by
  timer (`QT_D3D_NO_VBLANK_THREAD=1`), and the auto preset's "no data" case is a synthetic stall.
- **A wiring call is tested through the window that makes it** (fix round 1). The Preferences
  dialog's `exec` is patched to change its widgets and save, and `window._on_preferences()` runs
  — so deleting the window's one call to the workspace fails the test (2 failures; the earlier
  test called `workspace.apply_look_settings()` itself and stayed green without it).
- **A cross-session rule is tested with two sessions** sharing a store and a wall clock the test
  holds: the first steps medium -> high -> medium and stores the bar; the second, a minute
  later, must not step; the third, after the deadline, retries once and doubles the bar.
- **An aliasing instrument needs a reference, not a threshold.** The fence probe renders the
  fences alone at the frame's size and at twice its size, filters the large one down in linear
  light and measures the luma error over the fences' pixels (`thin_geometry_moire`): FXAA 20.0,
  2x MSAA 12.0, 4x 6.2 at low. A dark-pixel share alone cannot tell aliasing from a picket's own
  shaded side.
- **Measure a step AT the edge, not as two band means.** Two first versions of the plan-edge
  probe got it wrong: looking ACROSS an edge, the farther band read +3 … +8 luma brighter
  whatever it was made of; looking ALONG it, two band means 2 m apart still read the view's
  smooth gradient (1.4 luma per metre) as +4 for identical materials. The probe now fits each
  side on lines across the edge and compares the two fits at the edge line, along the edge
  from both ends, and gates the largest view — a mean of the two views would hide a sheen that
  is darker one way and brighter the other (the old material: −4.1 / +4.3). Positive control:
  the old material reads 4.65, the meadow's 0.21.

### 8.10.12 Patterns from selection, the info card and walk mode (Phase 17 L1.8)

How §8.29.8 is tested, and the patterns worth reusing. The seam is the workspace's
(§8.10.9): `Workspace.engine_factory`.

| Tier | Files | What stands in for the engine |
|---|---|---|
| default, Qt-free | `tests/unit/test_scene3d_walk.py`, `test_scene3d_selection.py`, `test_scene3d_pick_oracle.py`, `test_quick3d_selection_ring.py` (the QML and shader text) | nothing is needed |
| default, widgets | `tests/ui/test_view3d_click.py`, `test_view3d_walk_mode.py`, `test_view3d_info_card.py`, `test_view3d_selection_ring_host.py` | a host that records; the real `Quick3DHost`, never shown |
| default, the workspace | `tests/integration/test_view3d_selection_bridge.py`, `test_view3d_selection_workspace.py`, `test_view3d_selection_controller.py`, `test_view3d_walk_bench.py`, `test_view3d_selection_walk.py` (§8.10: a real `GardenPlannerApp`); `tests/perf/test_view3d_selection_walk_budget.py` | `RecordingSink` and a host whose `pick` answers from a script |
| render (`OGP_RENDER3D=1`) | `tests/integration/test_view3d_selection_render.py` (driver: `view3d_selection_driver.py`, judge: `view3d_selection_support.py`); `test_quick3d_selftest.py` | nothing: the real engine in a child process, GPU and WARP |

- **Measure the other side's rules before mirroring them.** "A locked layer is respected" has
  three possible meanings. `test_view3d_selection_bridge.py` first clicks the REAL canvas with
  `QTest.mouseClick` (through a locked item, with Shift, on a group member) and writes down what
  it does; the 3D rule is then asserted to be that — and the one place where 3D deliberately
  differs is a test of its own that names the canvas's behaviour as the defect.
- **An oracle that shares no code with the thing it judges.** Picks are judged by
  `core/scene3d/pick_oracle.py`: its own camera model, its own projection, its own ray caster
  over the records' meshes. The walker is judged by `Brute` in `test_view3d_walk_bench.py`: the
  distance to EVERY segment (no grid) and a crossing count of its own over the records' rings.
  The engine's `project()` and the walk core's index are never asked whether they are right.
- **Judge a pick only where the answer does not hang on a pixel.** `robust_answer` asks the
  oracle 1.5 px all round a position; where the answer changes, the position is on a silhouette
  edge and either answer is right. Report both counts (off the edges: 360 of 360; on one: 36 of
  40) — "400 of 400" would be a claim about float rounding.
- **Seeded points must be able to fail the gate.** Of the twenty seeded picks at most six may be
  "nothing": twenty lawn clicks prove nothing about picking. The workspace's sixty clicks are
  aimed at the middle of the view for the same reason.
- **Controls for everything a frame is asked.** The look-through test (288 frames, 0 marker
  pixels) has two: the marker IS that colour in a frame, and an eye inside the near distance
  DOES see it. The ring's depth has two: the same frame depth-tested, and the same shader with
  its first formula on OpenGL. The clean-run test has one: a broken `ring.vert` is heard.
- **A timing loop takes no frame.** Selection → the engine has its ring is timed to the end of
  the pass (a slot on `applied`), 120 times, with no readback; one frame is taken after the
  loop, and the ring must be in it. A change that does not arrive is counted as a MISS, never
  dropped — and every pass of a missed change is recorded for the failure message.
- **Drive walk mode's time by hand.** `WalkMode.clock` is an attribute and `WalkMode.step()` is
  the timer's slot: a test sets the clock, calls `step()`, and exactly that much time has
  passed (`hold(key, seconds)` in `test_view3d_selection_walk.py`).
- **Pin a layout rule on geometry.** `test_no_selection_change_and_no_walk_resizes_the_3d_view`
  records the engine widget's rectangle through eight states; the render tier records the real
  view's size at every click. Both were written after the defect, and both fail on it.
- **Real input for one row.** `QTest.mouseClick(host._view, …)` and `QTest.keyPress(host._view,
  …)` on the real `QQuickView` reach the event filters as a user's input does; everything else
  sends events to the filters directly.
- **Mutation as a sanity check of the walk tests**: six text mutants of `walk.py` (no push-out,
  a step per frame, footprints only, no sliding, a thinner walker, the carried time dropped),
  each killed. A scratch tool, point in time, not a gate.
- **Pin "one path" twice: by behaviour and by structure.** The select-by-id path is pinned by a
  parity test (a Diagnostics-panel row and a 3D-list row, four kinds of id, the same selection)
  AND an AST scan (the callers call `select_by_ids`; no `clearSelection` elsewhere in the panels
  or the 3D package). The parity test alone passes on the old, duplicated code — it agreed by
  accident; only the scan fails on it (mutant: master's former `_navigate`).
- **A tripwire for a fix that belongs to another story.** A canvas selection in Split cost
  whole-plan snapshots (the pipeline read the canvas's repaint as a change); the fix was the
  workspace story's plan revision. `test_a_canvas_selection_in_split_takes_no_snapshot`
  asserted the target as `xfail(strict=True)`; when the fix landed it XPASSED, failed the run
  as intended, and its mark was removed (0 snapshots for 4 selection changes; the net it arms
  finds nothing).
- **Wall-clock asserts carry `@pytest.mark.perf`** (ADR-058): the walking-pace test checks a
  distance against the time W was really held, so it runs in the serial `-m perf -n 0` step;
  master's `test_perf_marker_guard` names any that is not marked.
- **Deliver input the way the app gets it** (review 1, P1-3). Calling `eventFilter` by hand
  skips `ShortcutOverride` and the main window's shortcut map — exactly where S was lost. The
  stand-in host (`PickHost`) has a REAL `QWindow` in a window container with the filters on
  it, and a "tail" filter installed first (so Qt runs it last: it sees what no filter took);
  clicks go in with `QTest.mouseClick`, keys with `QTest.keyPress` to
  `QGuiApplication.focusWindow()` — the window that has the keyboard, as the OS would.
- **A control before the claim.** Not walking, S pressed into the 3D view toggles Snap to Grid
  — proof that the shortcut path is live in the test; only then does "walking, S walks and
  nothing fires" mean something.
- **Derive the set, never list it from memory.** The §8.10 test collects every single-key
  shortcut of the live main window (`QAction`s, buttons, `QShortcut`s: 12 today) and checks
  the walker's keys against all of them, and the canvas tool, after each.
- **Offscreen focus is asynchronous.** Under `QT_QPA_PLATFORM=offscreen` the focus window
  changes at once, but the `FocusOut` / `FocusIn` events of an activation arrive later — a key
  pressed before they are processed is let go by the walker's `FocusOut`. Wait for the focus
  window, then let the event loop run (100 ms) before the first key.

### 8.10.13 Patterns from the default flip and the removal of Qt 3D (Phase 17 L1.9 / L1.10)

How §8.29.9 is tested. The seam is still the workspace's (`Workspace.engine_factory`, §8.10.9).

| Tier | Files | What it proves |
|---|---|---|
| default | `tests/integration/test_view3d_workspace.py` | no switch is read and the workspace is always there (the variable set to "", "0", "1" changes nothing; a source scan finds neither its name nor its function); View → "3D View" shows Split and nothing names the retired window's slot (an `ast` scan); the Keyboard Shortcuts dialog lists every mode action's REAL shortcut; G1: a fresh process that builds the app, opens a plan and closes has no engine module loaded |
| default | `tests/integration/test_view3d_sync_controller.py` | date playback (#531): a burst of dates regrows at once and once more on its last day; hidden, it is one catch-up and no timer |
| perf (`-m perf -n 0`) | the same file, `test_a_held_date_key_regrows_at_most_once_per_interval[500\|0]` | a held key for two seconds (a step every 33 ms) against its control without the interval |
| render + perf | `tests/integration/test_view3d_default_render.py` (scenarios: `workspace_default_measure.py`) | the real `main()` in a child: no engine module at start, the first 3D click to a finished frame, a held date key against the behaviour before L1.9 |

- **Make a burst deterministic by putting it in ONE turn of the event loop.** A throttle's
  "first at once, last when the interval is over" cannot be asserted with sleeps on a loaded
  runner. Issuing the 27 later dates inside one turn (no wait between them) makes the deferral
  certain; the wall-clock bound ("at most once per interval") sits in a `perf` test whose
  bound is derived from the time it measured (`regrowths <= held_s / interval + 2`), with a
  control arm on the same machine (interval 0 → one regrowth per step).
- **A helper that says "settled" must know every timer that books a pass.** The date throttle
  added a third timer beside the posted pass and the tick timer. `Scene3DController.idle` and
  the tests' `pipeline_settled` both had to learn it, or a test reads the light-only pass and
  misses the trailing regrowth. A new timer that books a pass goes into both, in the same
  change.
- **A test that writes twice must not depend on the time between its writes.** The workspace
  workflow writes a date, then another one a few hundred ms later — inside the interval on a
  fast machine, outside it on a slow one. It pins `DATE_REGROW_MIN_MS = 0` (the throttle has its
  own tests) instead of hoping for a speed.
- **Run the "before" arm before crediting a fix.** The wind soak's strict xfail (FU-L14-2) was
  red on the UNCHANGED code the day the fix was to be measured: the growth L1.4 had measured
  did not reproduce. Measuring only the "after" arm would have credited the new clock with it.
  A/B a change against a soak alternately, three runs per arm at least, the same machine and
  session, and compare the spread, not one number. And do not read six quiet runs as "gone":
  a seventh run the same day (the final render tier on the L1.9/L1.10 tree) read a second-half slope of 2.637 MB a minute, so the gate is a non-strict xfail again (#534).
  The same rule closed it (2026-11-24, Qt 6.12.0): the gate five times in a row at 0.0, plus
  four diagnostic arms of 3–6 minutes (the product; frames without the wind's clock; the QML
  collector every 5 s; `tracemalloc`) at 0.29, 0.70, 0.84 and −0.04 MB a minute — every run,
  not one, before the xfail became an assertion again.
- **Measure what a deleted component cost while it still exists.** The old window's numbers
  (`scenario_budget_old_view`, called through its own slot because no menu reaches it after the
  flip) were taken on the L1.9 tree, before L1.10 deleted it; afterwards there is nothing left
  to compare with.

The removal (L1.10) added three tests of what is NOT there and moved the drift guards onto
frozen data:

| Tier | Files | What it proves |
|---|---|---|
| default | `tests/unit/test_no_qt3d_left.py` | no file a clone contains (`git ls-files`) in the code areas — `src/`, `installer/`, `scripts/`, `tests/`, `.github/`, `quality/`, `pyproject.toml`, `uv.lock`, `pylock.toml` — names Qt 3D's modules or wheels (the test's pattern, any case; "Qt 3D" with a space is the prose name and allowed); documentation names them only in the files listed as history (ADRs, roadmap, §11, the failure archaeology, debug case studies, the Phase 14 campaign); every listed history file exists; a positive control of the pattern |
| default | `tests/unit/test_qt_runtime_pins.py` | `PyQt6` and `PyQt6-Qt6` are pinned exactly and equally, the lock holds exactly those versions, `qVersion()` equals the pin, and the Qt Quick 3D binding, DLL and QML module are in the installed wheels |
| default | `tests/unit/test_quick3d_boundary.py::test_the_spike_is_gone_and_nothing_names_it`, `test_quick3d_packaging.py::test_the_spike_left_the_bundle_with_l1_10` | the spike's package, flag and spec entries are gone |
| default | the drift guards in `test_scene3d_look.py`, `test_quick3d_pure.py`, `test_quick3d_qml.py`, `test_scene3d_mesh.py`, `test_scene3d_builders_primitives.py`, `test_board_probes.py`, `test_render_beauty_board.py`, `test_scene3d_ground_bake.py` | production equals the L0 spike's values, read from `tests/data/l0_spike_reference.json` |

- **Freeze a reference before deleting what produced it.** A drift guard that imports the code
  it guards against dies with that code. Run the producer once more, write what the guards
  compare with into a data file with its provenance, point the guards at the file, THEN delete.
  The freezer ran against an archive of the tree before the removal, not the working tree.
- **An absence gate reads what a clone contains, and is mutation-checked per kind of
  presence.** `test_no_qt3d_left` lists files with `git ls-files` — a stray build folder cannot
  fail it and an uncommitted file cannot hide from review. Measured when it was written: an
  import put back in `src/`, a pin in `pyproject.toml`, a hidden import in the spec, a
  self-test import in `main.py`, a lock entry in `pylock.toml`, a comment in `ci.yml`, a line
  in docs/05 and one in a skill each failed it (8 of 8), and each file restored passed.
- **History is a list of files, not a folder.** A directory-wide exemption (all of `docs/`)
  would let new prose describe the removed view as current; the gate names each history file
  with its reason, and only the ADR-048 evidence folder (measured runs, never edited) as a
  folder.

### 8.10.14 Render measurements after Plant Forge (#600, #603, #609, #626, #536)

Use `tests/integration/workspace_render_state.py` as the shared rest predicate:
controller records and ground settled, camera stationary, forge queue/in-flight
admission empty and no forge timer due. Capture the sink's admitted meshes for
the selection oracle, then run independent CPU rays. Rest wind at zero; pausing
a nonzero shader clock preserves displaced vertices. Wait again after a walk
restores its orbit camera because that also restores distance LODs.

A reload clears document-scoped forge admission; its upload budget includes the
v0 stage plus forged replacements for a full rebuild. Retaining SceneSync records
still re-admits forged plants. Assert zero uploads separately for an unchanged
pass inside one document. Always assert wait success before measuring a frame
or memory. G6 samples after two presented frames retire texture uploads; a grab
cannot substitute for presentation. Preserve its upper bound, statistic and
retained-texture control. A non-presenting display reports a bounded refusal.

Qt's application scale multiplies the screen scale. A test that specifically
needs DPR 1.25 pins screen scale 1 as well as application scale 1.25. Full windows
use the available desktop geometry. Test-driver startup can retry STARTING
refusals within one total deadline; do not extend the product host's idle wait.
See [the measurement report](../11-risks-and-technical-debt/audits/2026-10/3d-hardening-611.md).

### 8.10.15 Characterization and instruments after extraction (audit #392)

Before moving an implementation, characterize the actual UI/command workflow.
After moving it, keep the behavioral assertions and retarget AST censuses,
mutation scripts, import hooks and private spies to the defining module. An
export alias preserves object identity, not the global namespace a function uses.
Snapshot every binding an isolation helper changes; a fixed list can leak a new
shared resolver into the next test. A child settings hook intercepts
`config.settings`, before any store is constructed (ADR-041/068).

`test_audit_refactoring.py` drives all five real shape menus at 37/215 degrees,
checks exactly one undo step and exact duplicate restoration, and holds a queued
bridge call while shutdown verifies abort-before-join without pumping Qt.
`test_property_dispatch_workflows.py` drives every generic property branch through
its actual editor. Existing focus/debounce, line-preset, resize and gesture nets
remain part of the full suite. `test_startup_theme_refresh.py` verifies one
stylesheet write plus palette/native-frame refresh; it asserts work rather than
a machine-dependent millisecond number.

Run `benchmark_audit_performance.py` on a quiet runner for the representative
workloads. Timing data and unit gates are separate evidence: coverage tracing,
offscreen rasterization and other workers must be disclosed. The harness reports
all samples and explicit output dimensions; the evidence never substitutes an
old audit observation for a current result. See the quality requirements and
audit evidence for the command, machine and measured limitations.

### 8.10.17 Patterns from the director's cut (Phase 17 L6, #390)

- **Real windows stay behind.** The render tier, its drivers, the Beauty Board and the probes show
  real windows, because the engine draws nothing under `offscreen`. `scripts/quiet_windows.py` (the
  owner's request) shows them without activating them and under every other window, so a run no
  longer interrupts work on the same desktop. It is on for every child of `render_env` /
  `isolated_env` (the start-up hook), everything that calls `script_isolation.isolate_profile`, and
  the drivers run by hand. A covered window still renders and reads back: the render tier runs on
  it. `OGP_WINDOWS_IN_FRONT=1` switches it off, to watch a run. A new probe gets it by isolating
  itself, which it must do anyway. The product and the frozen exe never run it; `--selftest`'s one
  shown window uses `Quick3DHost.show_behind`. Two differences a test can see: such a window never
  has the keyboard, so the full-window walk scenario (`app_walk`) opts out and comes to the front
  for its seconds; and it maximises over the taskbar, so full screen from maximised changes no size.
  The hook can be loaded twice in one process (by its path, and through `scripts`): it asks
  `sys.meta_path` by the finder's type name, because two finders would ask each other for ever.

- **A second reader for a claim about pixels.** "The capture is the view" is asserted by comparing
  with `grab()` at the same size and, for a shot, with the view moved to that camera. Both are
  max-difference 0, not a threshold of taste.
- **Read a video's numbers, not Qt's opinion of them.** `QVideoFrame.toImage` guesses the matrix of
  an untagged stream, differently by platform: BT.709 through its shader, BT.601 under `offscreen`,
  which read a correct (200, 60, 30) as (188, 45, 35). `test_video_writer.py` maps the decoded
  frame and converts its Y, Cb and Cr itself, with the inverse every player uses. A decoded frame
  can only be mapped while the player holds it: read it in the slot.
- **A soak over the shape of the use, on both adapters.** The per-picture `Loader` looked fine on
  the GPU, whose driver pools hide a leak behind a plateau, and showed 20 MB a picture on WARP.
- **A control for each piece of the frame chain.** A table with the identity grade shows what the
  LUT step does when it should do nothing: mean 0.07 with a maximum of 103 was the clue to the red
  leaves. Mean and p99 alone called it fine.
- **The recorder's seams are callables** (`capture`, `set_clock`, `settled`), so its waits, pause,
  back-pressure and failures are pinned without a GPU; the render tier then runs the real thing
  through `view3d_capture_driver.py`.
- **A flicker is measured as an alternation, not a zigzag** (#799). The `daylapse` scenario records
  a held-camera dawn and dusk at the survey's 3.9 min of clock a frame and the test reads the third
  difference over eight (exactly ±a for a step every second frame, 0 for any quadratic trend),
  leaving out the rig's deliberate corners; the survey's zigzag RMS also counts a curve's bend and
  read 0.79 at dawn after the fix. The test also asserts the cause: every twilight and day frame
  was taken under the sky of its own sun.
- **`QComboBox.findData` does not find a tuple** (PyQt wraps it): the size combo started on
  "nothing", and only an end-to-end test through the dialog met it.
- **A blur is measured in tiles of detail, at two sizes of one shot** (#743). The gradient a 60 px
  tile keeps against its own sharp picture is a measure that does not care what the scene is; a
  save shrunk to the preview's size by area means must keep what the preview keeps. The old pin
  (`mean > 1.0` against the sharp view) passed while the owner saw no difference. The parity test
  was observed failing on Qt's blur (0.394 apart) before the fix.
- **A bench with known answers for a post effect** (`tests/integration/photoblur_bench.qml`, the
  `blur_bench` scenario). Unlit flat panels at chosen depths turn "a fringe", "copies" and "a hard
  near edge" into single numbers that a real garden blurs together; it found the multisampled
  silhouette rim (PF-E3D-27) that no garden shot showed clearly. A fixture QML that uses a product
  component imports the product's directory by a relative path, and the component must resolve
  its own files with `Qt.resolvedUrl`.
- **A pick after a capture needs a frame of the view first**: the engine picks in the frame it drew
  last, and that was the capture view's resting frame (the click landed metres away).
- **The owner's control and the agent's tool on one body (#835 review).** Pin the owner's path in
  the state that tells the two apart, and assert that state first, or the test passes vacuously:
  Save Photo is clicked while `capture_blocker() == "warming_up"` (a forge pending, the date
  animating) and must render, while the agent's `save_3d_photo` is refused. A recording's pause is
  asynchronous (the recorder notices a hidden pane on its next step): wait for
  `get_3d_state.paused`, never assert it right after the tab switch.
- **A zoom anchored under the mouse needs the cursor the offscreen platform knows.** Qt's
  `AnchorUnderMouse` keeps the scene point under `QCursor.pos()` only while the view is
  `underMouse()`: set `WA_UnderMouse`, `QCursor.setPos(viewport.mapToGlobal(pixel))` (the offscreen
  cursor; no real pointer moves) and `QTest.mouseMove`, and start from a zoom whose scroll range
  leaves the anchor room. Compare the menu path with the canvas's own `zoom_in` from the same
  state (`test_zoom_in_and_out_from_the_menu_zoom_as_the_canvas_always_did`).

### 8.10.16 Patterns from the living garden (Phase 17 L5, #389)

- **An idle gate waits for the first PRESENTED frame.** "No frame for a second" is not
  "settled": on the bench plan the scene's update requests came at once and their frame — the
  plan's pipelines and the sky's probe — was presented about three seconds later. A quiet
  stretch measured before it counted the first picture as idle frames
  (`view3d_living_driver._settle`; PF-L3D-18).
- **An A/B frame cost is interleaved, never in blocks.** Blocks of seconds drifted 24 % on the
  dev box with nothing changed; one render of each look per round, medians over 40 rounds,
  measured 0.6–3.7 % (`scenario_frame_cost`). A readback adds the same time to every sample, so
  the share is a lower bound of the GPU's.
- **A weather is pinned as data, then as pixels.** The default tier compares the weathered look
  with `look_for` field by field (truth), the scene's properties with the mapping for every
  weather and mood (`tests/ui/test_quick3d_host.py`), and the controller's calls; the render
  tier only answers what needs the engine.
- **The playback is driven through the real toolbar and the real clock**, the menu's actions
  triggered, the timer itself run once — not a step function called in isolation.
- **A 2D picture and its 3D twin are compared in one frame, over the turn.** A string's
  canvas bulbs are its layout mapped by the item's own transform; its 3D bulbs, the same
  layout posed by the record's. The test moves and turns a real item (0°, 30°, −115°) and
  requires them to coincide seen from above — a pose defect is exactly zero at 0°
  (`test_string_lights_line.py`). A type change is driven through Change Type itself, undone
  and redone; the integration conftest's look check (`style_gaps`) caught the fill the string
  kept from its rectangle days.
- **A path the stand-in bench does not build is driven through the production seam.** The
  workspace builds its Plant Forge only for the real engine factory, so a bench never ran the
  forge → `season_sink` → coordinator → `set_ambient` path the garden's life takes. The test
  patches the module's `quick3d_engine` to the bench's factory (`test_plant_forge_workspace`'s
  documented seam), draws real plants and changes the date — and was observed failing with
  `season_sink` wired past the coordinator.
- **A reload into a live geometry is judged in pixels.** ADR-069 withdrew an in-place reload
  that drew a replaced geometry as nothing; `scenario_reload` loads glow A, then B WHILE SHOWN
  (the product's common path: a date step, a lamp moved), nothing, then B again into the same
  host and reads each frame back. Its node id is on both of the render job's engine lines -
  OpenGL on llvmpipe, Direct3D 11 on WARP - pinned by `test_quick3d_packaging`. Place the probes over open
  ground: the first cut put A behind a tree and read "nothing drawn" for a reload that worked.
- **A fetch that races a document change is held in flight on purpose.** The forecast's seam
  is tested with the app's own weather widget and worker thread — the test is marked
  `real_weather_worker` (the conftest otherwise replaces the thread with a mock) and fakes
  only `WeatherService.fetch_forecast`, which waits on a `threading.Event`. Close the gate,
  ask, run File › New or Open through the app's own paths, open the gate: the late result of
  the old place must land nowhere. Patching `WeatherWidget.refresh` out could not see it
  (`test_a_new_or_opened_plan_never_follows_the_old_places_forecast`; observed failing first).
  Fake the worker's own lookup (`weather_widget.get_weather_service`), never the singleton's
  method: `monkeypatch.setattr(instance, "method", ...)` restores by SETTING the old bound
  method as an instance attribute, which then shadows every later class-level fake in that
  process - a weather-widget test did it, and the forecast tests failed only when they ran
  after it.
- **A mechanism the docs credit is measured, not assumed.** A guard dropping "another
  place's" result was written and documented, and its drop branch never fired: the
  disconnect already protected (PF-LIF-12 states for which slots). The pin holds a FINISHED
  worker's result in the queue (`QThread.wait`, no event loop) across the change, with a
  connected control that receives it (`test_a_result_queued_before_the_place_changed_never_lands`).
  And a docs sentence is a claim too: the first statement of the rule ("never delivers")
  was too general — a `@pyqtSlot`-decorated slot does receive the queued result.

**Independent visible layers need independent readiness checks (#673).** A
whole-viewport comparison records its reference only after every visible async
layer has settled. The sun-map workflow waits for its mismatch badge before
capturing either time-of-day image: heatmap readiness does not imply badge
readiness. A controlled run found nine badge pixels changing between captures;
the exact image-equality assertion remains unchanged. Pinned by
`tests/integration/test_sun_map_workflow.py::test_hours_of_sun_from_the_button_to_the_export_and_back`.

**Restore the test window before setting its size.** On a fresh settings store,
`GardenPlannerApp` starts maximized. In the Hours of Sun workflow, the Linux
offscreen platform capped the nominal 1500 × 950 window at 796 × 796. The
resulting 329 px viewport had no slot for the legend alongside the scale bar
or minimap. Calling `showNormal()` before `resize()` gives the workflow its
intended viewport. The focused legend tests separately cover narrow layouts.

### 8.10.18 Expected failures and portable raster assertions (#897, #921, #922)

An `xfail` names the expected exception: the remaining memory-slope tripwires and
platform lifecycle controls use `raises=AssertionError`. `pytest-timeout` raises
pytest's `Failed`, so a timeout must fail CI instead of becoming an expected defect. The collection-wide guard is
`tests/unit/test_xfail_contract.py::test_expected_failures_do_not_mask_pytest_timeouts`.
The former non-Windows blanket markers for #897 are removed.

One diagnostic row may select 174 plants. `replace_selection` blocks intermediate
scene signals and publishes one final `selectionChanged`; an unchanged selection
publishes none. The showcase workflow pins that count. Unbatched navigation emitted
174 signals and took 17.009 s on the Linux CPU probe before coverage; the same
Windows test after batching took 1.15 s including the rest of its workflow. These
are mechanism evidence, not a cross-machine speed ratio.

Raster assertions must distinguish visible content from rounding and translucency.
The sun-key exclusion test observes up to four channel levels at eleven pixels
between identical Linux renders; its <30 summed-channel bound remains below the
>90 visible-ink positive control. The succession-tag test measures full-coverage
green pixels actually overlapped by a white object, rather than assuming that an
alpha-215 tag has an invariant threshold-green area on black and white backgrounds.
The contrast sample must be nonempty, not larger than an arbitrary glyph area:
the default 8 pt italic area label in Ubuntu's Liberation Sans has four solid-ink
pixels, while its measured ink/halo contrast still exceeds 4.5:1. Missing-ink and
missing-halo mutation controls pin that distinction. QtSvg's Linux reader treats
a CSS font-family list as one family and substitutes the wrong font. The SVG
note test adapts that syntax only in the bytes passed to its test renderer; the
exported file, font-size assertions and 8% bound remain unchanged. A native
Chromium control rendered the original SVG at 240.5 cm versus 239.25 cm on canvas;
QtSvg gave 275.5 cm with the list and 239.0 cm with its primary family alone.
The map/time-of-day comparison remains pixel-exact outside the legend's own
device rectangle. A full Ubuntu coverage replay isolated 229 changing key-text
pixels (at most six levels per channel, summed sixteen); only that rectangle
uses the key tests' sub-ink bound. A control that restores the hidden time-of-day
shadow must fail the map comparison. This avoids weakening the map invariant
because of the independent legend's raster edges.

The translation gate's bottleneck was repeated AST traversal, not catalog lookups.
`Sources` builds one per-inventory node/parent index per file, shared by all audits;
it keeps no global source cache. The counting guard and hostile/missing-key tests
in `tests/unit/test_translation_gate.py` preserve the full source/catalog/binary
contract. A same-machine branch-coverage + cProfile run dropped from 192.28 million
calls / 61.56 s to 63.71 million / 26.92 s; timings include profiler overhead.

### 8.10.19 Testing a window's logic without the window (#1057)

A `GardenPlannerApp()` costs about 0.7 s to build on the dev box (#1057 part 1).
When a test only reads or drives one or two objects the window holds, build
those objects and make the connections the test depends on as `application.py`
makes them. Keep one test per behaviour in the real window, so a wiring that
differs from the harness fails.

**The sun-stepping logic** (`tests/integration/test_plan_sun_stepping.py`). The
date and time fields step inside `SunSimToolbar`; the window only connects the
toolbar to the session `SimClock`. Both `application.py` and the harness
`PlanAndSun` call `wire_toolbar_to_clock(toolbar, clock)` in
`ui/widgets/sun_sim_toolbar.py` (#1102), which makes every toolbar-to-clock
connection in one place:

- `toolbar.set_datetime_local(clock.wall)` once;
- `toolbar.datetime_changed` to `clock.set_datetime` and `toolbar.date_requested`
  to `clock.set_date`;
- `clock.instant_changed` to `toolbar._on_sim_instant_changed` through
  `connect_qobject`.

It does not reproduce two things. The window builds the toolbar with
`scene=` (the scene's `timeline_changed` refreshes the month slider and the button
texts) and the clock with `tz=plan_timezone(location)`. Neither changes a step
today: `refresh()` does not write the date or time, and the window's fresh plan
has no location, so both clocks use the computer's zone. A test that needs a zone
or the scene's timeline belongs in the window: the spring-gap case
`test_arrow_step_into_the_berlin_spring_gap_in_the_main_window` sets a location with
`"timezone": "Europe/Berlin"`, so its result does not depend on the runner's zone.

The toolbar sits in a shown `QMainWindow`, so focus and key delivery are real.
The harness uses the window's attribute names (`_sim_clock`, `_sun_toolbar`), so
one test body runs on either object. Each `test_*_in_the_main_window` test calls
one parametrised body with the real window (`build_app3d`), and the spin-button
test runs only there. Because `application.py` and `PlanAndSun` share
`wire_toolbar_to_clock`, any new toolbar-to-clock connection reaches both
automatically (#1102).

**An opened example** (`tests/integration/test_example_plans.py`). A test that
reads only the scene and the project manager after the load uses `ExamplePlan`:
`CanvasScene()` and `ProjectManager()`. `ExamplePlan._open_template_file` calls
`ProjectManager.load(scene, path, as_template=True)`, the same call that
`GardenPlannerApp._open_template_file` makes through `_load_project_file`. It skips what the window does after the load: it moves
the clock to the showcase moment, sets the 3D opening side, applies the plan's
weather, updates the dimension lines and refreshes its panels and view. Tests that
read the clock, the sun controller, the diagnostics or the 3D pane keep the window.

Measured with `-n 0`, median of 3 runs, the old and the new file interleaved
on the shared dev box: the sun-stepping file went from 24.4 s to 9.3 s (-62 %,
40 tests in 40 windows to 48 tests in 9 windows); the example-plans file went
from 42.0 s to 31.6 s (-25 %, 57 windows to 33), because its other tests read
the window's clock, sun controller, diagnostics or 3D pane.

### 8.10.20 No automatic collection during a test's teardown (PF-TST-44)

`qtbot.addWidget` keeps only a weak reference, so once a test returns, its
`CanvasView` (a cycle through its tools, scene and slots) is cycle-only garbage. If
an automatic collection starts inside pytest-qt's teardown `processEvents()`, sip
deletes the view while Qt is delivering an event to it, and the xdist worker dies
with an access violation under `_process_events`, at whichever test the
collector's allocation count happens to land (debug-verbose case study 302). The
`pytest_runtest_teardown` wrapper in `tests/conftest.py` (`wrapper=True,
tryfirst=True`, outside pytest-qt's) runs the whole teardown inside
`tests/teardown_gc.no_automatic_collection()`. By the time the pause ends,
pytest-qt has closed the widgets and `_reclaim_widgets` has flushed their deferred
deletions. A full `gc.collect()` at the end of every teardown was measured and
left out: it made 1 255 unit tests at `-n 2` take about 4 times as long (152.6 s
against 37.7 s). Do not hold the widgets strongly instead: pytest-qt then closes a
dialog that Qt already deleted with its parent. `tests/unit/test_teardown_gc.py`
pins the hazard, the pause, the order of the hook implementations and the probe:
an allocation-triggered collection inside a delivery to a cycle-only view's
viewport leaves the view alive.

## 8.11 Security Scanning (SAST)

**Tool:** [Bandit](https://bandit.readthedocs.io/) — a Python SAST tool that detects common security anti-patterns (subprocess injection, unsafe deserialization, weak cryptography, hardcoded secrets, etc.).

**CI enforcement:** The `security` job in `ci.yml` runs `bandit -r src/ --severity-level high` on every push. CI fails only on HIGH-severity findings. MEDIUM and LOW findings are omitted by this invocation. Use the separate all-findings command below for awareness; no broader scan is claimed.

**Dependency vulnerability scan (AUD-054, #454):** the `Dependencies` matrix job (Linux and
Windows) also runs `pip-audit` over the committed lock export
(`uv export --locked --all-extras --group build`, which by default also includes the dev
group), so a finding is a finding in a shipped artifact, a build tool or a development tool
that runs in CI; it runs on both platforms because pip-audit evaluates requirement markers
for the running interpreter (the Windows-only `pywin32` is invisible to a Linux-only scan).
No advisory is waived; any advisory fails the job.

*Fixed 2026-10-24 (#571, #572).* The job turned `master` red with no code change:
[GHSA-xmj3-9gf7-h52w](https://github.com/advisories/GHSA-xmj3-9gf7-h52w) (setuptools
< 84.1.0, low: a Windows path escape through `namespace_packages.txt` during a legacy wheel
installation; setuptools is in the build group and in the frozen bundle), and a re-run hours
later added six `filelock` 4.2.0 advisories (fixed in 4.2.1; dev extra only, through
`pip-audit` → `cachecontrol[filecache]`). Mitigation: the build group pins setuptools
**84.1.0** and a targeted `uv lock --upgrade-package setuptools --upgrade-package filelock`
moved only those two packages (filelock to 4.2.4); the frozen bundle's inventory, SBOM,
smoke and `--selftest` were re-verified in a local review build on the locked Python 3.11.9
environment (the PR's `frozen-selftest.yml` run repeats it on CI). 84.1.0 also contains
the 83.0.0 fix for GHSA-h35f-9h28-mq5c, so the one former waiver, `PYSEC-2026-3447`, ended
with it (a waiver that matches nothing would hide a widened advisory unreviewed). Lesson:
PF-CI-12.

**Local use:**
```bash
venv/Scripts/python.exe -m bandit -r src/ --severity-level high

# See ALL findings (MEDIUM + LOW) for awareness:
venv/Scripts/python.exe -m bandit -r src/
```

**Suppressing a false positive** (use sparingly — always add a justification comment):
```python
result = subprocess.run(cmd)  # nosec B603 — cmd is constructed internally, never from user input
```

**Scope:** `src/` only. Test files are excluded — `assert` statements and test helpers are intentional and not security-relevant.

**Work on what a plan file holds — two patterns (Phase 17 L1.1, #385, §8.29.1).** A plan file
is input: it can be edited by hand, and it can be hostile. Bandit sees none of this; it is a
review duty wherever geometry out of a plan is processed on the GUI thread, and the 3D pipeline
is where it was learned. A work bound had been added, a security review read the function it
sat in, and both of the following were wrong with it.

1. **Bound the input before the work.** The check stood *behind* the expensive step: the
   clipper had inflated the path and every ring it returned had been read before anything was
   refused. Ask what a step costs from what is known **before** it runs — a count the item
   already holds (its stored vertices, before one is read), a count that is itself cheap and
   itself paid for (the pairs of a path's segments that cross), the size of an answer before it
   is read (the rings a clipper returned). A library's own work is the hardest to see: pyclipper
   has no bound of its own, and its cost follows not the vertex count but how often the outline
   crosses itself and how many edges a sweep line carries at once — 800 scribbled vertices, well
   under a cap on vertices, took it ten seconds.
2. **Bound the sum, not the largest element.** The check judged the largest outer ring of a
   stroke; a stroke that comes back as many rings was never judged as a whole. Wherever a cost
   is a sum or a product — regions of an item, holes × outer rings, entries × their size in a
   cache — the bound belongs on that sum: one budget that every step pays into, not a limit
   that each element is held against alone. The same holds for memory: a cache bounded by its
   number of entries is not bounded when one entry can be a thousand times another.

How it is pinned matters as much: **no test of these reads a clock.** Each asserts what was —
or never was — called (`tests/integration/test_scene3d_snapshot.py::TestTheInputIsBoundedBeforeTheWork`,
`::TestOutlinesTooLargeToCut`): for every step of a stroke the budget it needs, to the unit, and
that with one unit less the step does not run. A time-out would have passed on a fast machine.
And price every quadratic by what it does, not by its size alone: the last hole found here was a
simplicity test priced at the square of its edges, which is right for an outline and a
hundredth of the truth for a ring whose every pair of edges lies close.

**A third pattern, from the ground bake (Phase 17 L1.5, §8.29.5): a number in the file is a
multiplier.** The two patterns above are about counts — vertices, rings. The bake's holes were
all about MAGNITUDES, which a count does not bound: two points 19 km apart are two vertices and
475,001 gravel dots (gravel's painter until L4's owner pass; a 5 cm chain-link path walks as many); a dashed pen makes as many dashes as its line is long; a furniture sprite is
rendered at its item's size — its area in pixels; a pen width near zero is a spacing near zero.
So: (a) ask of every step what it is PROPORTIONAL to — a length, an area, a ratio of two numbers
of the file — and bound that, by clipping the work to what can be seen before it is generated
(the walk along a styled path keeps its phase and generates inside the tile only) or by a floor
and a ceiling where the ratio enters; (b) what a shared window may cost — a tile — is one budget
for everything in it, charged for the work DONE (the steps walked to find an element, not only
the elements handed out), and a spent budget means "no more", never "no bound" (`if budget:` is
the bug); (c) no bound may sit behind bookkeeping that already paid: the per-tile caps were
applied when a tile was painted, after every record had been entered once per tile it touched —
2,050,003 entries for 50,000 whole-plan rectangles, 55,201 once a record's tiles are four
integers. The criterion these were judged by is stated at the top of the bake's cost table
(§8.29.5): the cost of what the file holds times a stated constant; no amplification; no bound
behind its work. Pinned by counts in `tests/integration/test_scene3d_ground_bake.py::TestHostilePlans`.

**… and a bound on counts is not a bound on time.** What a count costs is the library's to say,
and it varies by three orders of magnitude: Qt fills polygons whose outlines are wavy rings at
0.7 µs a vertex (262,144 vertices in one tile: 172 ms), and ONE polygon of 16,384 vertices in
19 s when it is a COMB whose every tooth crosses every scanline of the tile (1.2 ms a vertex; the
2D canvas needs 186 s for one paint of that item).
Where work runs on the GUI thread and its unit cost is not ours, add the bound only the caller
can keep: stop BETWEEN units for a time budget and leave the rest pending — the bake paints at
least one tile a call and looks at an injectable clock after each (§8.29.5). The budget does not
bound one unit; say what one unit was measured to cost at its worst, and do not round it down.

**Plan text in Qt's rich-text widgets and in the log (Phase 17 L1.3, #385).** A plan file is
input, and so is everything that quotes it — an item's name, and an exception's message that
repeats the name. Two consumers turn such text into something else, and Bandit sees neither:

- **Qt decides "rich text or plain" by looking at the string.** A tooltip, and a `QLabel` left on
  `AutoText`, render markup found in their text (`Qt.mightBeRichText`): a plant called
  `<b>x</b><img src="file:///C:/Windows/win.ini">` put a bold `x` and an image request into the
  tooltip of the "not shown in 3D" list.
- **A log line ends at a line break.** A name with `"\n2026-10-12 ERROR forged"` in it writes a
  line of its own into `app.log` — the file a user sends to support. A traceback's last line is
  the exception's message as it came.

The rule, and the one helper (`core/plain_text.py`, standard library only):

1. **Normalise, then cap, then escape — in that order.** `normalise_text` turns every character
   `str.splitlines()` splits at (LF, CR, VT, FF, FS, GS, RS, NEL, U+2028, U+2029) into ONE line
   break, a tab into a blank, and every other C0 / C1 control and the bidi overrides and
   isolates (U+202A–U+202E, U+2066–U+2069) into U+FFFD. The caps (`clip_text`: lines and
   characters; `clip_line`: one line) are applied to that normalised text — what the CONSUMER
   will see. The first version counted `"\n"` only, and a text broken with U+2028 passed a
   cap of 8 lines with as many lines as it liked. Only then `html.escape`, where the consumer
   renders rich text (`plain_tooltip`, in an explicit `<qt>` element). Each function reads a
   prefix of its input whose length depends on the cap alone.
2. **Labels that can show plan text are `Qt.TextFormat.PlainText`**, said out loud at
   construction; list rows stay plain through the default delegate (pinned with a hostile name).
3. **A log record that can quote the plan is ONE normalised, capped line** (`log_text`) at
   ERROR / WARNING; the traceback goes to DEBUG, which the log file does not record. This holds
   for the workspace's five modules. The scene contract's own records — the builder failure in
   `core/scene3d/sync.py`, the `record_failed` and refusal records in `ui/view3d/snapshot.py`
   — still attach the exception at ERROR or write its message as it came: that story's
   records, pinned by its tests, and an open item.
4. **What is PAINTED from plan text is capped too.** The rule was written for tooltips, labels
   and log lines, and the canvas was not on the list: an object's name went into its label on
   the plan as it came, and the label strokes every glyph's outline. A name of a million
   characters froze the canvas for 47 s at its first paint; one of a million and a half crashed
   Qt's stroker. `ui/canvas/items/halo_text.label_text` is `clip_line`, applied where a plan
   label and a succession badge get their text (§8.9.15, PF-CAN-52). A consumer that does work
   for every character of a plan string is a consumer of this rule, whatever it does with it.
5. **Do not write invisible characters into source.** An editing tool turned three `\u`
   escapes into the characters themselves, in the very module that defines the separators.
   Named escapes (`\N{LINE SEPARATOR}`), and `tests/unit/test_plain_text.py` scans `src/` and
   `tests/` for characters a reader cannot see.

Pinned by `tests/unit/test_plain_text.py` (each separator in turn yields the same capped result;
the positive control — the old splitter — fails),
`tests/integration/test_view3d_workspace_widget.py::test_a_hostile_name_is_shown_as_its_characters_everywhere`
(checked against Qt's own renderer, with the unescaped string as the control),
`tests/integration/test_view3d_sync_controller.py::test_an_engine_error_that_quotes_the_plan_is_one_log_line_per_event`
and `tests/integration/test_plan_label_text_bound.py` (the canvas's labels, with the suite's real font).

**Agent API exposure (US-D1.1, §8.19):** the embedded MCP server is a network listener. It is **on by default but read-only** and **bound to `127.0.0.1` only** (never `0.0.0.0`/LAN — so Bandit's B104 does not apply); a Preferences toggle disables it. Default-on is acceptable while read-only (a garden layout isn't sensitive) and removes the discovery friction for AI clients. Reads have no auth (loopback trust). **Writes (US-D2.0 through D2.6, including `undo`/`redo`), and since #812 saving and exporting (`save_plan`, `export_pdf`, `export_dxf`, `export_csv`, which can overwrite a file at a caller-chosen path), are token-gated**: the scene-mutating tools ship only when the user enables editing (off by default) AND require the token — presented in the connect URL as a `?token=` query param (the reliable route; some clients don't transmit auth headers on tool calls) or as an `Authorization: Bearer <token>` header — checked with constant-time comparison. A default-on, unauthenticated *mutate* surface reachable by any local process is exactly what this prevents (ADR-036, §8.19); delivering the token in the URL keeps that protection (a caller still needs the secret) at the cost of a URL-borne secret — mitigated by disabling the uvicorn access log and stripping the `token` param from the request scope right after extraction, so the residual exposure is the client's own config. The gate is per-tool so read-only clients are unaffected. The pre-bind port check uses a plain `socket.bind` and is not a high-severity finding.

**Browser reachability (DNS rebinding) — #396, ADR-033 addendum.** Loopback binding and token gating reason about a *local process* (an MCP client the user launched). They do not cover a **browser**, which is a local process acting for a remote page: a page on `evil.example` can reach `http://127.0.0.1:8765/mcp`, and loopback binding does not stop it because the request originates on this machine. The only barrier is the transport's `Host`/`Origin` validation, so that guard is now **explicitly configured by OGP** rather than inherited from the mcp SDK:

- `agent_api/server.py::build_server(..., host=..., port=...)` constructs `TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=[...], allowed_origins=[...])` and passes it to `FastMCP(transport_security=...)`. The lists name the **exact** `host:port` pairs (bind address, `127.0.0.1`, `localhost`, the IPv6 loopback literal) with **no `:*` port wildcard** — the port is fixed for the server's life, so a wildcard would only restore the breadth of the SDK default being replaced.
- A hostile `Host` is answered **421**; a hostile `Origin` **403**. Verified against the frozen exe, not only in pytest: loopback `Host` 200, `localhost` 200, `evil.example` 421, loopback `Origin` 200, `http(s)://evil.example` 403.
- **The `mcp>=1.23` dependency floor is a security control, not a version bump.** 1.23.0 is the first release whose FastMCP auto-enables the loopback guard. Measured: under the previous floor (`>=1.12`) a 1.22.0 wheel answered a crafted `Host: evil.example` initialize with **HTTP 200 and a full MCP result**, across all six hostile variants, where 1.30.0 answers 421/403. No shipped exe is known to be exposed — every release happened to bundle a 1.30-era wheel — but the exposure was a property of *whichever wheel resolved at build time* rather than of the product.
- **Test-design consequence.** The black-box 421/403 tests are necessary but not sufficient: with mcp 1.30.0 installed they pass *even with the explicit settings deleted*, and so does a naive "settings object is not None and the flag is True" assertion, because the SDK auto-enable returns exactly such an object. `tests/integration/test_agent_api_dns_rebinding.py` therefore also asserts what the SDK default cannot satisfy — that `allowed_hosts` names the **bound port**, and that nothing is a wildcard. Deleting the `transport_security=` argument fails 3 of its 4 object-level tests.
- **Reads remain unauthenticated** (loopback trust, the audit's challenged decision C2). This closes the *browser* vector; it does not re-open that one. The #355 input boundary additionally rejects non-finite/null/oversized callout offsets before Qt construction, so an authenticated caller cannot turn a write token into unbounded scene geometry. D2.6 reuses the same finite/canvas-relative reachability check for absolute positions and vertices before constructing `QPointF` geometry.


### Temporary files: never a predictable name in the shared temp directory (CWE-377)

Found in review of Phase 17 L1.2 (#385): the 3D self-test wrote its log to
`tempfile.gettempdir() / "OpenGardenPlanner-selftest-3d.log"`. On Windows `%TEMP%` is per user;
on Linux `/tmp` is shared, and a file with a known name there can be created or symlinked by
another local user before the app writes it. Bandit does not flag this form (it reports
`tempfile.mktemp`, not a fixed name joined to `gettempdir()`), so it is a review rule:

- **A log or a diagnostic file goes into the app's ONE per-user log directory** —
  `core.logging_config.resolve_log_dir()`, where `app.log` and `crash.log` live. Reuse the
  helper; do not compute a second path. That directory hangs on Qt's application identity
  (`QStandardPaths.AppDataLocation`), so code that runs before `main()` has named the application
  (the `--selftest` path) must name it first — `main._run_selftest` does, and leaves an existing
  application's identity alone.
- **A real scratch file goes into `tempfile.mkdtemp()` / `TemporaryDirectory()`** (an
  unpredictable name, mode 0700) and is removed afterwards.
- **Tests never write under a real user location**: they pass an explicit path
  (`OGP_SELFTEST_LOG`), or give the child process a user profile of its own
  (`quick3d_render_support.isolated_env`, §8.10.8). A throwaway application NAME is not
  enough — the first version of this rule said it was: the directory is then still created in
  the developer's real profile, under that name (found in review round 2; on Windows
  `QStandardPaths` follows `USERPROFILE`, not `APPDATA`). A test that lets the app resolve a
  per-user path first asks Qt where it would be, which creates nothing, and stops unless the
  answer is inside its own profile.

Pinned by `tests/unit/test_quick3d_selftest.py`
(`test_nothing_in_the_engine_package_writes_into_the_temp_directory`,
`test_the_selftest_writes_its_log_beside_the_apps_logs_not_into_temp`).

### A plan file sets the size of the work: bound it, and never redo it on a paint (Phase 17 L5, #389)

Two findings of PR #699's automated security review, both about what a crafted `.ogp` can make
the app do:

- **A hostile outline given a light's type.** A self-crossing polygon typed `STRING_LIGHTS`
  made the bulb lookup raise out of the 3D workspace's pass. The bulbs now follow the
  builder's own plain-block rule (`builders.lights._box_of`: not ONE plain ring → no bulbs),
  and the workspace's coordinator contains a failure instead of letting it escape.
- **A line of any length.** A string of lights is drawn and built from its points, and a file
  can hold millions of them. The layout stands it on at most `MAX_POSTS` (512) posts, evenly
  chosen with the first and last kept (`core/string_lights._posts`), which bounds the picture,
  the 3D model (about 77,000 triangles) and the lights. `PolylineItem` keeps the layout keyed
  on its `QPainterPath`, a value Qt compares in C++, so a paint never repeats the O(points)
  Python walk: a scene repaints far more often than a line changes. The walk itself is still
  O(points) once per change. A cap at load, for every line, is the real bound (#703); a cap
  per type is a patch.

Rule: what a file's numbers multiply, bound where it is consumed, and cache whatever a paint
would recompute. Pinned by `tests/unit/test_string_lights.py::test_a_line_of_twenty_thousand_points_stands_on_max_posts`
and `tests/integration/test_string_lights_line.py::test_a_crafted_line_of_twenty_thousand_points_is_bounded`
(one walk for two paints; a moved point lays it out again).

### 8.11.6 Encoder output is untrusted binary input (#889, #890)

`core/mp4_stream.py` validates each sample-table count against the actual payload
before using it in an unpack, loop or allocation. Sample-to-chunk runs start at one,
increase strictly and stay within the offset table; their sample totals and timing
totals agree with the size table. Sample spans stay within `mdat` without overlap.
This applies even when a caller skips reading sample bytes. Malformed data raises
`Mp4Error`; delivery keeps the part and never promotes it over the destination.
An unexpected optional-tagging exception has a separate fallback for an intact part
(ADR-072 addendum). The regressions are in `tests/unit/test_mp4_stream.py` and
`tests/integration/test_tour_video_reliability.py`.

### 8.11.7 A request URL can carry an API key (#834)

Trefle (`token=`) and Perenual (`key=`) take the key in the query string, so a
`requests` exception names it, and before #834 `PlantAPIManager.search` logged that text
and the search dialog showed it. The clients now redact it
(`services/plant_api/base.redact_secrets`: the known secret and any `token=`/`key=` value)
and raise `from None`, so a logged traceback does not print the chained original either;
`google_maps_service._scrub_key` does the same for the Static Maps key. Above the clients,
a network action never passes a lower layer's exception text on: `network_fetch` raises its
own sentence and logs only the exception's type. The request objects that carry a key hide
it from `repr`. `tests/unit/test_network_fetch.py` fakes the failure at the `requests` layer
with a recognisable key and asserts it is in no result, error text or log line (it fails
without the redaction). No Agent API tool reads or writes a key or an Agent API setting.

### 8.11.8 Settings no tool may reach (#824)

`core/app_settings.NEVER_EXPOSED` is the list: `agent_api_enabled`, `agent_api_port`,
`agent_api_writes_enabled`, `agent_api_token` (and `regenerate_agent_api_token`),
`google_maps_api_key`, `trefle_api_token`, `perenual_api_key`, `permapeople_key_id` and
`permapeople_key_secret`. No tool lists, reads or writes them, whatever the name it is given;
`set_app_setting` answers a Group B key with the sentence it gives an unknown key, so the answer
does not say a secret exists, and the code never calls their getters (reading
`agent_api_token` creates and stores a token). `tests/unit/test_app_settings_operations.py`
plants a recognisable fake in each, calls `get_app_settings` and `set_app_setting` with every
Group B key, and asserts no fake appears in a result or an error text and none changed;
`tests/integration/test_agent_view_and_settings.py` repeats it over a real MCP client. A
property added to `AppSettings` without a decision fails the partition test.

### 8.11.9 Inline Suppression Baseline Gate (#1180)

`scripts/check_inline_suppressions.py` scans every `src/` Python file with `tokenize` for inline
lint, type, security and coverage suppressions (`# noqa`, `# type: ignore`, `# nosec`,
`# pragma: no cover`) and compares each file's per-kind counts against
`quality/inline-suppressions-baseline.json`. Any file whose count exceeds the baseline — and any
new file carrying a suppression at all — fails the gate (`--check` / default). Lowering a file's
count is allowed; `--update-baseline` rewrites the JSON with current counts (never raise an
existing count). The gate runs in CI (`types` job) and is pinned by the guard test
`tests/unit/test_inline_suppressions_gate.py`.

## 8.12 Constraint Solver Architecture

The constraint solver lives in [`core/constraints.py`](../../src/open_garden_planner/core/constraints.py) and [`core/constraint_solver_newton.py`](../../src/open_garden_planner/core/constraint_solver_newton.py). It supports 17 constraint types and runs in two phases.

### 8.12.1 Constraint types

Defined in `ConstraintType`. Grouped by the invariant they express:

| Category | Types |
|---|---|
| Dimensional (scale-sensitive) | `EDGE_LENGTH`, `DISTANCE`, `HORIZONTAL_DISTANCE`, `VERTICAL_DISTANCE`, `POINT_ON_CIRCLE`, `ANGLE` |
| Positional | `COINCIDENT`, `POINT_ON_EDGE`, `SYMMETRY_HORIZONTAL`, `SYMMETRY_VERTICAL`, `FIXED` |
| Orientation (scale-invariant) | `HORIZONTAL`, `VERTICAL`, `PARALLEL`, `PERPENDICULAR`, `EQUAL` |
| Contact direction | `TANGENT` (edge perpendicular to radius at contact; paired with `POINT_ON_CIRCLE`) |

### 8.12.2 Two-phase solve

Every `solve_anchored` call runs in two phases:

1. **Gauss-Seidel warm start** — each constraint is resolved by a 1D projection along its own direction. Cheap, robust for decoupled systems, converges in O(N) iterations when the constraints don't share variables in geometrically independent directions.
2. **Newton-Raphson refinement** — runs when the Gauss-Seidel residual exceeds tolerance. Treats the free variables as a single vector `x`, builds a residual vector `F(x)` from all non-orientation constraints, and takes damped Newton steps on `J · Δx = −F`. The Jacobian is computed numerically via central differences (`h = 1e-3 cm`); the step uses `numpy.linalg.lstsq` so rank-deficient systems yield a minimum-norm step. Armijo backtracking (α halves per failed step) accepts only moves that strictly reduce `max|F|`.

Convergence criterion: `max|F| ≤ tolerance`. `solve` defaults to 0.1 cm and 20 warm-start iterations; `solve_anchored` defaults to 1.0 cm and 10. Newton defaults to 25 iterations and 15 backtracks. Caller tolerances govern the final physical error. With no movable variables, evaluate the fixed-state residual before reporting feasibility (#457).

A **self-constraint on a rigid item** (a rectangle's own edge length, coincidence or symmetry) is measured but never moved: both anchors translate with the item, so a correction can never change the distance and would repeat every iteration. Its residual still counts towards `max|F|` (so `validate_constraint()` refuses it and the conflict dialog fires), but Newton does not receive it — a translation-invariant residual would sit as a constant floor and stop Armijo from refining the other constraints. The predicate is "neither anchor resolves to a deformable vertex", which is broader than "rigid item".

### 8.12.3 Why two phases

Gauss-Seidel alone fails on coupled systems — the canonical case is two `EDGE_LENGTH` constraints sharing a vertex. The feasible vertex position is the intersection of two circles, which cannot be reached by alternating 1D projections. Newton handles the 2D move. In the non-coupled majority case, Newton returns immediately because Gauss-Seidel already hit tolerance.

### 8.12.4 Geometric fast path

For the shared-vertex EDGE_LENGTH case, `two_circle_intersection()` in `constraint_solver_newton` provides a closed-form solution. Returns the intersection root nearest the current vertex; returns `None` for non-intersecting circles so the caller can fall back to Newton.

### 8.12.5 Live vertex drag projection

`ConstraintGraph.project_to_feasible()` is called from the vertex-drag `mouseMove` path. It pins every variable except the moving vertex, runs Newton on just the constraints touching that vertex, and returns the closest feasible point to the raw cursor position. Short-circuits when no constraint touches the vertex — zero cost for unconstrained drags.

### 8.12.6 Scale handle blocking

`_has_blocking_constraints()` in `ui/canvas/items/resize_handle.py` guards bounding-box resize handles. Orientation-only constraint types (`HORIZONTAL`, `VERTICAL`, `PARALLEL`, `PERPENDICULAR`, `EQUAL`) are scale-invariant and permit resize; any other constraint — including `FIXED`, `EDGE_LENGTH`, `DISTANCE`, `ANGLE`, `SYMMETRY_*`, `COINCIDENT`, `POINT_ON_*` — blocks the drag and emits a translated status-bar hint.

### 8.12.7 Conflict detection on add

Before executing an `AddConstraintCommand`, the canvas view trial-runs the solver with the proposed constraint via `ConstraintGraph.find_conflicting_constraints()`. Existing constraints whose post-solve residual exceeds 1.0 cm are flagged. The user is shown a `ConstraintConflictDialog` (Override / Cancel) rather than letting the solver silently distort existing geometry.

### 8.12.8 Residual formulas (per type, scaled to cm)

| Type | Residual |
|---|---|
| `EDGE_LENGTH`, `DISTANCE`, `POINT_ON_CIRCLE` | `|P_a − P_b| − L` |
| `HORIZONTAL` | `a_y − b_y` |
| `VERTICAL` | `a_x − b_x` |
| `HORIZONTAL_DISTANCE` | `(b_x − a_x) − sign · L` |
| `VERTICAL_DISTANCE` | `(b_y − a_y) − sign · L` |
| `COINCIDENT` | `(a_x − b_x, a_y − b_y)` — 2 residuals |
| `SYMMETRY_HORIZONTAL` | `(b_x − a_x, a_y + b_y − 2·axis_y)` |
| `SYMMETRY_VERTICAL` | `(b_y − a_y, a_x + b_x − 2·axis_x)` |
| `POINT_ON_EDGE` | perpendicular distance from point to edge |
| `TANGENT` | radius `B−A` projected on the unit edge `A→C` |
| `ANGLE` | `(acos(ba·bc / (|ba|·|bc|)) − θ_target) · min(|ba|, |bc|)` |
| `PARALLEL`, `PERPENDICULAR`, `EQUAL`, `FIXED` | handled in warm-start; Newton skips |

The three incidence types are computed by **one** function,
`core.constraints.incidence_error()`, which the Gauss-Seidel pass, the
`find_conflicting_constraints` scan and `ConstraintsPanel._is_satisfied` all call
— the panel used to fall through to an anchor-to-anchor distance and painted a
satisfied `POINT_ON_EDGE` red (#669). A committed application solves to
`APPLY_TOLERANCE_CM` (0.05 cm) so the result meets the `DISPLAY_TOLERANCE_CM`
(0.1 cm, 1 mm) the panel reports; live drags keep the coarser cm-scale
tolerance (#670 cause 4). Feasibility trials are scoped to the connected
component the new link joins and pin the same references the application will
(#670 causes 1–2).

**Edge references.** Polygon and polyline edge anchors are typed by their
current dominant axis, so an `EDGE_*` reference is matched by `anchor_index`
alone for those items (`core.measure_snapper.resolve_anchor_point()` and
`anchor_offset_table()`); every other shape matches type *and* index. One
resolver serves the dimension lines, drag enforcement and the solver's offset
table (#670 cause 6). A rectangle is not vertex-backed: all four of its edge
midpoints share index 0, so it must keep type+index matching (#649).

**Adding new checks:** If a feature introduces a new code pattern that warrants attention (e.g. cryptography, XML parsing, network server code), review the relevant Bandit rule IDs and verify the CI job covers them.

## 8.13 Soil Health Tracking (US-12.10)

Per-bed soil tests are stored on the project itself, not on individual canvas items, so that historical records survive bed deletion and rotation. The model is intentionally minimal in 12.10a — entry + persistence — and is extended by 12.10b–e (canvas overlay, amendment calculator, plant-soil warnings, history sparklines).

### 8.13.1 Data hierarchy

```
.ogp file
└── "soil_tests" : { target_id → SoilTestHistory }
                    target_id ∈ { <bed-uuid>, "global" }
```

Effective record for a bed = bed's latest record → falls back to global latest → `None`. The fallback chain is implemented in `SoilService.get_effective_record` (`src/open_garden_planner/services/soil_service.py`) and used by every consumer (overlay, amendment calc, mismatch warnings).

### 8.13.2 Rapitest categorical scale

| Field | Range | Labels |
|---|---|---|
| `n_level`, `p_level`, `k_level` | 0–4 | Depleted / Deficient / Adequate / Sufficient / Surplus |
| `ca_level`, `mg_level`, `s_level` | 0–2 | Low / Medium / High |

One table, `models.soil_test.KIT_LEVEL_SCALES` (#1191), is read by the dialog's entry and target combos, the trend sparkline bounds and the Agent API's range check; the label names (History row `N1 (Deficient)`, trend tooltip legend) sit in the dialog and a drift test pins them to it. Saving a laboratory record on the Kit page asks for confirmation, because it drops the ppm. A level is shown with its number (`1 – Deficient`, History `N1 (Deficient)`). Potassium gained its Depleted step (it was 1–4): the printed Rapitest instructions give N, P and K the same Depleted / Deficient / Adequate columns, so the three now match; stored 1–4 values are unchanged. The five stored levels follow the comparator charts, which show Sufficient and Surplus as separate steps 3 and 4; the manufacturer's fertiliser-recommendation table merges them into one "Surplus / Sufficient" column, which is a recommendation table and not the scale the app stores. Ca/Mg/S are not on the kit chart and keep Low / Medium / High.

**Entry mode (#1190).** A record's `mode` is the only thing that says whether it is kit or laboratory. A kit save stores no `*_ppm`; the History badge (`[Kit]` / `[Lab]`), the dialog's opening page and the save routing read `mode`. Only `SoilTestRecord.from_dict` infers a mode, for a stored record with no `mode` key (ppm present means lab). A kit record converted to Lab stores no kit levels; a laboratory record's paired levels survive an edit.

Lab-mode ppm values (`*_ppm`) are stored alongside the categorical fields so they survive between sub-stories without a second data migration; conversion ppm → categorical lands in 12.10c.

### 8.13.3 Persistence & file version

The dedicated top-level `"soil_tests"` key was introduced with file version **1.3**. Older v1.2 files load with `soil_tests = {}`; re-saving silently upgrades the file to v1.3. There is no automatic downgrade — opening a v1.3 file in an older binary fails the version gate (existing convention).

### 8.13.4 Undo integration

`AddSoilTestCommand` (in `core/commands.py`) snapshots the prior history dict for the target and restores it on undo. This means undoing the very first record for a bed deletes the `target_id` key entirely, while undoing an N-th record restores history of length N-1.

### 8.13.5 Canvas overlay (US-12.10b)

The toggleable soil-health overlay tints each bed by a chosen parameter (Overall / pH / N / P / K). It is painted in `CanvasView.drawForeground` — **never** in `CanvasScene.drawForeground` — so it is automatically excluded from PNG / SVG / PDF / print exports, all of which call `scene.render()` (which only invokes scene-level draw hooks). This mirrors how the grid and ruler-guide overlays are scoped.

Bed shapes are mapped via `item.mapToScene(item.shape())` so rotated beds stay correctly tinted (a `boundingRect()`-based path would over-paint).

The colour mapping lives in `SoilService.health_level(record, parameter)` and `SoilService.overlay_rgba(level)`:

| Level | RGBA tint | Trigger |
|---|---|---|
| GOOD | (100, 200, 100, 80) | pH 6.0–7.0; NPK ≥ 3 |
| FAIR | (255, 200, 0, 80) | pH 5.5–<6.0 / >7.0–7.5; NPK = 2 |
| POOR | (220, 60, 60, 80) | otherwise |
| UNKNOWN | grey `DiagCrossPattern` (alpha 40) | no record at all |

For `"overall"`, the worst non-unknown level across pH/N/P/K wins (all-unknown stays unknown).

The `SoilService` is a single long-lived instance owned by `GardenPlannerApp` and injected into `CanvasView` via `set_soil_service`. The soil-test-entry dialog reuses the same instance, so dialog edits and overlay tint stay consistent without re-querying `ProjectManager.soil_tests`.

### 8.13.6 Amendment calculation (US-12.10c)

`SoilService.calculate_amendments(record, target_ph, target_n, target_p, target_k, bed_area_m2, loader)` is a **pure static method** — no I/O, no service state. Tests assert quantities trivially; the canvas overlay (8.13.5) and the amendment dialogs share the exact same code path.

**Formula** (from roadmap §1976-2030):

```
pH:  qty_g = |target_ph - current_ph| / |effect_per_100g_m2| * 100 * area_m2
NPK: qty_g = (target_level - current_level) * application_rate_g_m2 * area_m2
```

**Priority walk** (one pass, each substance picked at most once):

1. pH (only if `|delta| ≥ 0.1` — below this is measurement noise).
2. N → P → K (any deficit ≥ 1 Rapitest step).
3. Ca → Mg → S, but only if the pH/NPK picks didn't already supply them — e.g. dolomite lime decrements both Ca and Mg deficits before gypsum is considered.

Returns `[]` for `record is None`, `bed_area_m2 <= 0`, or no deficits.

**Data file**: `src/open_garden_planner/resources/data/amendments.json` (12 substances). Loaded once by `AmendmentLoader`, eagerly validated; corrupt JSON raises at startup rather than mid-dialog.

**Two surfaces** consume the same calculator:

| Surface | File | Behaviour |
|---|---|---|
| Inline per-bed list | `SoilTestDialog._refresh_amendments` | Hidden when `bed_area_m2 == 0` (i.e. global default test). Recomputes live as the form values change. |
| Cross-bed plan | `AmendmentPlanDialog` | Walks every bed, groups by substance, sums grams. "Copy to clipboard" is the fallback for US-12.6 shopping-list integration. |

**Targets** default to the same "ideal" definition the canvas overlay (8.13.5) uses for GOOD: `pH 6.5`, `N=P=K=3`. Per-bed overrides are not persisted — 12.10d will derive plant-aware targets from species in the bed.

**EllipseItem note**: `core.measurements.calculate_area_and_perimeter` does not yet support `EllipseItem`. Beds drawn as ellipses are skipped (the calculator returns `[]` for `area=0`). This is a pre-existing gap, tracked separately.

### 8.13.7 Plant-soil compatibility warnings (US-12.10d)

`SoilService.get_mismatched_plants(record, plant_specs)` is a pure static method that compares the effective bed record against each hosted plant's pH window (with a ±0.05 tolerance — only enough to absorb float-rounding from the dialog's 0.1-step pH spinbox) and "high" NPK demand. It returns `[(spec, [reason, …]), …]`. The view layer (`CanvasView._update_soil_mismatches`, debounced 500 ms on `scene.changed`) walks every bed, calls the calculator, and sets `_soil_mismatch_level` on the bed item: `"warning"` for exactly one reason across all hosted plants, `"critical"` for ≥2. `GardenItemMixin._draw_soil_mismatch_border` paints an amber or red border (4 px) outside the rotation ring; a tooltip joins the per-plant reasons. The Dashboard mirrors the warnings via `PlantingCalendarView._inject_soil_mismatch_tasks` (one amber card per mismatched bed). Plant species expose `n_demand`/`p_demand`/`k_demand`; legacy `nutrient_demand="heavy"` falls back to `high` for all three macros via `_effective_demand`.

### 8.13.8 History sparklines & seasonal reminder badge (US-12.10e)

The `SoilTestDialog` is split into two tabs (`QTabWidget`):

| Tab     | Content |
|---------|---------|
| Entry   | Existing form (date, mode, pH, Kit/Lab nutrient panel, amendments, notes). |
| History | Past tests listed date-descending + four `SoilSparklineWidget` charts (pH, N, P, K). Ca/Mg/S still appear in the past-tests list but get no sparkline. |

`SoilSparklineWidget` is a single-parameter QPainter line chart with an auto-scaled y-range bounded to parameter semantics (pH 0–14, NPK 0–4). 0 records → "No history yet" placeholder; 1 record → centred dot; ≥2 → polyline + dots with min/max-y labels and first/last-date labels.

**Seasonal reminder.** `SoilService.is_test_overdue(history, today)` is pure: returns `True` only when `today.month ∈ {3, 4, 9, 10}`, the bed has been tested before, and the latest record is older than 180 days (or its date is unparseable). Untested beds (None / empty history) are deliberately *not* flagged — the badge nudges re-testing, not first-testing.

**Badge.** `SoilBadgeItem` is a `QGraphicsObject` (so it can carry a `pyqtSignal`) with `ItemIgnoresTransformations` so it stays 16 × 16 px regardless of zoom. It anchors to the bed's top-right corner (8 px screen-fixed offset, view-scale-aware just like `RotationHandle`). Click → `clicked = pyqtSignal(str)` carrying the bed UUID; `CanvasView` re-emits as `soil_test_badge_clicked`, which the `Application` wires into the same `_open_soil_test_dialog` flow used by the bed context menu.

Lifecycle: the existing 500 ms debounce timer in `CanvasView.set_soil_service` (introduced for 12.10d mismatch borders) was extended — its `timeout` now calls `_on_soil_debounce_tick` which runs both `_update_soil_mismatches()` and `_update_soil_badges()`. After a soil-test save, `Application._open_soil_test_dialog` calls `refresh_soil_badges()` for an immediate clear (so the badge disappears before the debounce window elapses).

## 8.14 Bed-Specific Features Across All Shape Items (US-12.8 follow-up)

**Why this section exists.** Bed-capable shapes are not one class but four — historical reasons:

| Shape class    | Default bed object_type | Tool that creates it |
|----------------|-------------------------|----------------------|
| `RectangleItem`| `RAISED_BED`            | `Raised Bed` tool    |
| `PolygonItem`  | `GARDEN_BED`            | `Garden Bed` tool    |
| `EllipseItem`  | `GARDEN_BED`            | Generic ellipse → change type |
| `CircleItem`   | `GARDEN_BED`            | Generic circle → change type  |

Twice in three months a new bed-only feature shipped missing from one or more shapes (Pest log on PolygonItem/EllipseItem — fixed in #173; Plan Anbaufolge on all three non-rectangle shapes — fixed post-US-12.8). Root cause: each shape's `contextMenuEvent` hand-rolled its own bed-action block, and there was no test that caught a missed shape.

**Central pattern.** Bed-specific actions are built by **one** method on `GardenItemMixin`:

```python
# garden_item.py
@dataclass(slots=True)
class BedMenuActions:
    toggle_grid: QAction | None = None
    add_soil_test: QAction | None = None
    log_pest_disease: QAction | None = None
    log_harvest: QAction | None = None        # US-C1
    plan_succession: QAction | None = None

def build_bed_context_menu(
    self, menu: QMenu, *, grid_enabled: bool,
    supports_grid: bool = True, supports_soil: bool = True,   # supports_soil: US-C3b
) -> BedMenuActions: ...

def dispatch_bed_action(self, action: QAction | None, actions: BedMenuActions) -> bool: ...
```

`supports_grid=False` drops the grid toggle (round/vertical shapes); `supports_soil=False` drops **only** the soil-test action (the trellis — a plant-parent that holds no soil — keeps pest/harvest/succession). Every **plant-parent** shape's `contextMenuEvent` follows the same skeleton (the guard is `is_plant_parent_type`, not `is_bed_type`, so the trellis is included — US-C3b):

```python
bed_actions = BedMenuActions()
if is_plant_parent_type(self.object_type):
    soil = is_bed_type(self.object_type)   # trellis → False; beds/containers → True
    bed_actions = self.build_bed_context_menu(
        menu, grid_enabled=self._grid_enabled,
        supports_grid=soil,                # round shapes pass False regardless
        supports_soil=soil,
    )
# ...assemble the rest of the menu...
action = menu.exec(event.screenPos())
if self.dispatch_bed_action(action, bed_actions):
    return
# ...handle shape-specific actions...
```

**Why a mixin method, not a base class.** `GardenItemMixin` is already shared by all four shapes; adding methods there avoids a deeper refactor and keeps the change minimal. The mixin handles `request_soil_test`, `request_pest_log`, `request_harvest_log`, `request_succession_plan` view dispatch and the grid-toggle side effect (`scene.selectionChanged.emit()`) so each shape only has to translate its surrounding non-bed menu items.

**Regression test (the part that prevents recurrence).** `tests/integration/test_bed_context_menu.py` parametrises across every plant-parent shape (incl. containers + trellis) and asserts the soil-test is present iff `supports_soil`:

```python
@pytest.mark.parametrize("factory,supports_grid,supports_soil", BED_SHAPES)
def test_bed_context_menu_has_all_features(factory, supports_grid, supports_soil, qtbot):
    item = factory()
    menu = QMenu()
    actions = item.build_bed_context_menu(
        menu, grid_enabled=False, supports_grid=supports_grid, supports_soil=supports_soil)
    assert actions.log_pest_disease is not None
    assert actions.log_harvest is not None
    assert actions.plan_succession is not None
    assert (actions.add_soil_test is not None) == supports_soil   # trellis → None
    assert (actions.toggle_grid is not None) == supports_grid
```

**Adding a future bed feature** (the playbook):

1. Add a `QAction | None` field to `BedMenuActions`.
2. Add `actions.<new_field> = menu.addAction(...)` in `build_bed_context_menu`.
3. Add a routing branch in `dispatch_bed_action` that calls a `request_*` method on the canvas view.
4. Add the matching `request_*` method + signal on `CanvasView`.
5. Wire the signal in `Application.__init__`.
6. **Extend `test_bed_context_menu.py` with one new `assert actions.<new_field> is not None` line per parametrised shape.**

If you forget step 1–5 the existing test still passes; if you forget step 6 the test will not catch a future regression. The single-line addition in step 6 is the linchpin — treat it as mandatory.

**Upright text badges on the Y-flipped canvas.** Related lesson from the same bug batch: text drawn via `painter.drawText()` inside an item's `paint()` inherits the view's `scale(zoom, -zoom)` and renders **upside-down**. Use `QGraphicsSimpleTextItem` (or a custom `QGraphicsItem` subclass) as a **child** of the item with `ItemIgnoresTransformations`. See `SuccessionBadgeItem` in `garden_item.py` for the multi-line-with-pill-background example; bed name labels (`_label_item`) use `QGraphicsSimpleTextItem` for the simple single-line case.

Cross-references: ADR-017 (decision rationale), `tests/integration/test_bed_context_menu.py` (enforcement), `tests/integration/test_succession.py::TestSuccessionBadgeIndicator` (badge state machine).

**Update (US-C3 — containers join the soil predicate).** `is_bed_type()` is now the **soil-capable** predicate, not literally "bed": it returns true for `GARDEN_BED`, `RAISED_BED`, **and** the container types `CONTAINER`/`CONTAINER_ROUND`/`WALL_PLANTER`. So containers ride the same `build_bed_context_menu` path and bed-feature playbook above with no extra work. The parent/relationship behaviour (reparenting, drag/copy propagation, "Contained Plants", **and the bed-style context menu**) gates on a second predicate `is_plant_parent_type()` = soil containers **plus** `TRELLIS` (a plant-parent that holds no soil). When adding a feature, pick the predicate by seam: soil → `is_bed_type`; parent/relationship → `is_plant_parent_type`. The four shape items call `build_bed_context_menu(..., supports_grid=…, supports_soil=…)` under an `is_plant_parent_type` guard; for the trellis both flags are `False` (via `is_bed_type(self.object_type)`), so it shows **Pest / Harvest / Succession** but no Grid / Soil-test (US-C3b). The **grid overlay** stays purely on `is_bed_type` — a grid on a vertical surface is meaningless. Container fill is measured by height in litres via the Qt-free `core/container_model.py` (not bed soil-depth). See ADR-031.

## 8.15 Google Maps API Key for the Satellite Background Picker (ADR-019)

**Worker shutdown.** `MapPickerDialog` must never call `QThread.wait()` for the Static Maps worker: a single `requests.get(timeout=10)` cannot observe interruption until the response or timeout. The dialog's `reject()` and `closeEvent()` paths share one asynchronous cancellation request and the dialog rejects only from the worker's terminal signal; `GardenPlannerApp` tracks the modal picker so application shutdown enters the same path. Unexpected exceptions are logged only after formatting and `_scrub_key()` redaction; the user-facing message remains generic. `tests/integration/test_map_picker_dialog.py::TestFetchFlow::test_close_does_not_block_on_in_flight_worker` pins the non-blocking lifecycle and `test_worker_logs_scrubbed_traceback_for_unexpected_failure` pins secret exclusion.

**What needs the key.** The "File → Load Satellite Background…" menu opens `MapPickerDialog`, which uses two Google Maps Platform APIs:

| API | Used for | Free tier |
|-----|----------|-----------|
| Maps JS API | The embedded picker map (display + drawing + Places Autocomplete) | Free for display in apps (no $200 credit deduction) |
| Static Maps API | The final satellite image fetch (1–9 calls per import, depending on bbox size) | $200/month credit → ~100k calls free |

**Key location, in priority order:**

1. A non-empty key in `Preferences`, stored at `api_keys/google_maps_key` in the application's per-user QSettings store.
2. `OGP_GOOGLE_MAPS_KEY` from the process environment. In a source checkout, `main.py` loads this from the project-root `.env`; a packaged build also supports an adjacent `.env` next to the executable.

Preferences takes precedence. Leaving the Preferences field blank keeps the environment/`.env` fallback active; clearing a previously saved value therefore restores that fallback. The key is never copied from the environment into QSettings.

When the key is absent, the menu item is disabled and its tooltip explains where to set it. There is no fallback to a different provider — the dialog is unavailable until the user provides a key.

**One-time setup (developer):**

1. Sign in to <https://console.cloud.google.com/> with the Google account that should pay for any overage.
2. Create a project ("Open Garden Planner Dev").
3. Enable the three APIs the dialog needs: **Maps JavaScript API**, **Places API**, **Maps Static API**.
4. *Billing → Budgets & alerts*: create a budget alert at €1/month so you get pinged if anything ever escapes the $200 free credit.
5. *APIs & Services → Credentials*: create an API key. Restrict it: **API restrictions** = the three APIs above only. **Application restrictions** can stay on "None" for desktop use (HTTP-referrer/IP/Android-package restrictions don't apply to a `.exe`).
6. Put the key in Preferences, or use the environment fallback. For a source checkout, the latter can be the project-root `.env`; for a packaged build, place `.env` next to the executable:

   ```dotenv
   OGP_GOOGLE_MAPS_KEY=AIza...
   ```

**Never bundle the key into the release `.exe`.** Anything pinned into the PyInstaller binary can be extracted with `strings` and abused on your bill. Specifically:

- The CI release workflow must NOT inject the secret into the build artifact.
- A GitHub-Action secret is only safe if it stays in CI (e.g. for an integration test) and never ends up in the shipped `.exe`.
- Distributing the key to other users requires them to obtain their own (cheap, ~5 minutes via the steps above).

**Mosaic vs single call.** The Static Maps API caps a single image at 640×640 base × 2 scale = 1280×1280 effective pixels. For typical garden-sized bboxes (≤ ~200 m on a side at high latitudes) one call is enough; for larger areas `google_maps_service.fetch_bbox` falls back to a 2×2 or 3×3 mosaic at the highest zoom that fits the configured `_MAX_GRID = 3` budget (`pick_zoom_and_grid`). Resulting image is stitched with Pillow before reaching the canvas as a single `BackgroundImageItem`.

**Pixel→meter scale is analytical.** Because Static Maps uses Web-Mercator with a known tile pixel size, the scale of the returned image is `mpp = cos(lat) × 2π × 6378137 / (256 × 2^zoom)`. The new `BackgroundImageItem(geo_metadata=…)` constructor reads `meters_per_pixel` from this dict and sets `_scale_factor = 0.01 / mpp` (px-per-cm) automatically — no calibration click. The existing manual calibration (`Calibrate Scale…` context menu) is still available as an override; on reload, a saved `scale_factor` wins over the geo-derived one.

### 8.15.1 Manual background-image calibration and exact dimensions

Manual calibration is available on the imported image itself, not on the
empty canvas. After importing an image, right-click the image and choose
**Calibrate Scale…**. Click the two endpoints of a feature whose real distance
is known, enter that distance in centimetres, and press **Enter** to apply the
scale. Press **Esc** to cancel the inline calibration instead.

For exact geometry, use the numeric fields in the **Properties** panel:

- rectangles: **Size (W/H)**;
- circles: **Diameter**;
- ellipses: **Semi-axes X** and **Y** (the corresponding width and height are
  twice those values).

Polygons and polylines currently do not have an overall numeric width/height
editor. For those shapes, use typed coordinates or edge-length constraints
when precision matters. These workflows complement manual image calibration:
calibrate the background first, then enter exact geometry values or constrain
the relevant edges.

**QtWebEngine import timing.** `from PyQt6 import QtWebEngineWidgets` must run *before* `QApplication(...)` is created — Qt enforces this so it can configure OpenGL sharing. `main.py` does this at module level. Tests that exercise the dialog must either match the same ordering or use a `QWidget` stand-in for `QWebEngineView` (see `tests/integration/test_map_picker_dialog.py::_DummyWebView`).


## 8.16 Typed Coordinate Input + Unified Snap Engine (Package A — ADRs 020 + 021)

This concept covers four user stories that ship together in Phase 13: relative input `@dx,dy`, polar input `@dist<angle`, midpoint + intersection snap, and the Dynamic Input cursor overlay. The architecture decisions live in **ADR-020** (snap engine) and **ADR-021** (input pipeline); this section captures the cross-cutting *rules* a developer must follow when extending either system.

### 8.16.1 Snap engine layering

* `core/snap/` is the orchestration layer. It does **not** own any geometry — every provider delegates to `measure_snapper.get_anchor_points` or to `core/snap/geometry.item_edges`. Do not duplicate point enumeration; if a new anchor type is needed, add it to `AnchorType` first and a provider second.
* Every provider has a `priority`. Lower wins on ties. Defaults: endpoint 10, intersection 15, center 20, midpoint 30, edge 40. When tuning, remember that two candidates within sub-pixel distance frequently exist (e.g. a corner is also two edge endpoints).
* The `QuadTree` is rebuilt lazily by `CanvasView._ensure_snap_index()` on the first snap query after `QGraphicsScene.changed` fires. Do **not** rebuild eagerly on every signal — for thousand-item gardens the build cost (~3 ms) dominates if you do.
* Items spanning multiple quadrants are inserted into every overlapping child rather than parked at the parent; `_query` collects them via an `id()` set so duplicates never surface. Keep this in mind when changing `_insert_into_children` — switching to a "store at parent" strategy is also valid but must be paired with removing the dedup set.
* `PointSnapper.snap()` widens the query window to `4 × threshold` so that intersection candidates from edges starting outside the cursor area still surface. If you raise the threshold drastically, also revisit `MAX_SEGMENTS_PER_QUERY = 60` in `providers/intersection.py` — the O(n²) intersection step is the soft ceiling.

### 8.16.2 Drawing-tool integration

* `CanvasView._maybe_apply_anchor_snap(tool, scene_pos)` is the single entry point. It runs *before* the tool's `mouse_press/move/release`. Tools that own their anchor logic — `SelectTool`, `MeasureTool`, every `ConstraintTool` family member — set `BaseTool.skip_anchor_snap = True` to opt out (the previous string-prefix match on `tool_type.name` is gone). When adding a new tool that does its own anchor picking, set the flag; otherwise leave it `False` and the dispatcher will apply Package A point snap automatically.
* **Composition rule with grid snap**: `CanvasView.snap_point()` short-circuits the grid-rounding step when `_current_snap is not None`, so an anchor-snap match always wins over grid snap on the click path. Tools may still call `view.snap_point(scene_pos)` defensively — when the dispatcher matched a midpoint/intersection/endpoint, that call is a no-op apart from the canvas-bounds clamp. Do NOT short-circuit the snap inside the tool: the dispatcher is the single owner of this decision.
* The current snap candidate is rendered by `_draw_point_snap_glyph` in `drawForeground`. Glyph mapping is intentionally pictographic and lives in one switch: square = endpoint, circle = center, triangle = midpoint, X = intersection, dot = edge. Add a new kind by extending `SnapCandidateKind` *and* `_draw_point_snap_glyph`; reviewers will reject a half-done mapping.

### 8.16.3 Typed-input invariants

* There is exactly **one** `CoordinateInputBuffer` per `CanvasView`. Both the status-bar field and the Dynamic Input overlay subscribe to its signals; they must never own buffer state of their own. If you add a third surface (e.g. a command palette), wire it the same way.
* The buffer's `anchor` is refreshed by `CanvasView.refresh_input_anchor()`. It is called after every `set_active_tool`, `mouse_press`, `mouse_release`, `mouse_double_click` and `key_press`. Add a new lifecycle hook? Add the refresh call.
* The Y-flip lives **only** in `parser.py`. The user-entered Y is math-positive (up); the parser converts to scene Y (down). Adding a second flip site elsewhere will break relative input in subtle, locale-specific ways.
* The smart decimal/separator rules (A–F) in the parser docstring are not negotiable per call site — they are global. When extending the grammar (e.g. a future `@3,4@2` array-along-path syntax), add a new rule **before** D and write a regression test that covers the same ambiguous input under both old and new rules.

### 8.16.4 Adding typed-coordinate support to a new drawing tool

Three steps, no more:

1. Override `last_point` to return the current anchor (`None` outside an active draw sequence).
2. Override `commit_typed_coordinate(point)` to perform the same action a left click at `point` would, **without** re-applying grid snap (the user has typed exact coords).
3. If the tool finalises on the second click (rectangle/circle/ellipse pattern), call `_reset_state()` and return `True` from `commit_typed_coordinate` after finalisation so `last_point` becomes `None` again.

The integration tests in `tests/unit/test_tool_typed_input.py` cover this contract; a new tool must add a similar parametrised test case.

### 8.16.5 Dynamic Input overlay visibility — three hard rules

The floating overlay is *visible* only when **all** of:

1. `dynamic_input_enabled` is True (View menu / settings).
2. The active tool exists and is not SELECT.
3. The tool's `last_point` is **not** `None` (no anchor → no polar/relative makes sense).

Any other state must hide the overlay. The implementation lives in `CanvasView._update_dynamic_overlay`. If you add a new hide-condition, do it there; do not add visibility logic inside the overlay widget itself — it has no knowledge of the active tool by design.

## 8.17 Sidebar Accordion — Hover-Peek + Click-to-Toggle (ADR-030, issue #226)

The right sidebar is an accordion owned by `SidebarController` (`ui/widgets/panel_stack.py`). It is the single source of truth for every panel's state; `CollapsiblePanel` is a dumb show/hide-and-tween primitive underneath it.

> The first cut used a bottom `QSplitter` that pinned panels *reparented* into (equal-share, draggable). It failed manual testing — opening a panel made it jump to the bottom (reorder), there was no animation, and selection-opened panels were unclosable. This section documents the **revised** model (ADR-030 addendum): one scrollable layout, no reparenting, animated, click-toggles.

### 8.17.1 The state machine

Each panel is `COLLAPSED`, `PEEKING`, or `PINNED`, with a `PinSource` of `USER` or `SELECTION` when open:

- **COLLAPSED** — content hidden; `setMinimumHeight(0)` **then** `setMaximumHeight(header_height())`. Reset the minimum *before* clamping the max.
- **PEEKING** — hover-opened (auto-collapses on leave); content grows to its size.
- **PINNED** — click- or selection-opened; stays open until the title is clicked again. `USER` (click) survives a selection clear; `SELECTION` (auto) is collapsed when the selection no longer matches.

`is_open(key)` ⇔ state ∈ {PEEKING, PINNED}. Clicking the title of **any** open panel collapses it (see §8.17.5).

### 8.17.2 Layout: one scrollable stack, no reparenting

```
SidebarController → QVBoxLayout
  └── QScrollArea (setWidgetResizable, h-scrollbar off)
        └── inner QWidget → QVBoxLayout(spacing 2)
              ├── CollapsiblePanel × 9   # ALWAYS here, fixed canonical order
              └── addStretch()           # last; keeps bars top-aligned when short
```

**Panels are never reparented** — a state change only adjusts the panel's height clamp, so opening/closing one can never reorder the list (the reported bug). There is no splitter and no draggable divider.

**Open panels fill the surplus space.** An open panel's floor is its content height (`setMinimumHeight(sizeHint)`, set on open) and it carries a **content-weighted layout stretch factor** (`setStretchFactor(panel, sizeHint().height())`); collapsed panels have stretch 0 and are clamped to the header. So:
- One panel open → it absorbs all the surplus and fills the sidebar (no empty gap at the bottom — the reported polish item). A panel with an internal scroll area (e.g. Plant Details) thus reveals more of its content.
- Several open → each gets at least its content height, and the leftover surplus is shared **weighted by content size** (the panel with more to show gets proportionally more, instead of an equal half a light panel can't fill).
- Combined content exceeds the viewport → the `QScrollArea` scrolls (the minimum heights force the inner widget past the viewport; the trailing `addStretch()` contributes 0 height, so scroll engages) and each panel sits at its content height.

The stretch is set **after** the content is revealed (`set_expanded(True)` first) so `sizeHint()` reflects the content, not the header-only collapsed height. The minimum is set only **after** the open animation finishes (during the tween it stays 0, else a min above the animating `maximumHeight` would jump the panel).

### 8.17.3 Animation (organic expand/collapse)

Each panel owns a lazy `QPropertyAnimation` on `maximumHeight` (`CollapsiblePanel.animate_expand`/`animate_collapse`, ~160 ms `InOutCubic`):
- **Expand**: `set_expanded(True)` first so the content is visible and `sizeHint()` is valid, then tween the clamp `header → sizeHint`; on finish release the clamp to `QWIDGETSIZE_MAX` so the panel tracks later content-size changes (e.g. a list populating after `update_for_plant`).
- **Collapse**: flip the chevron + logical state immediately (responsive, and keeps `is_expanded()` correct for tests/state), keep the content widget *visible* during the shrink so it is drawn clipped, tween `height → header`, and hide the content on finish.
- `_restart_anim` stops any running tween and reconnects a fresh `finished` handler, so rapid open↔close toggles are safe. `expand_now`/`collapse_now` are the non-animated variants used at startup and `collapse_all()`.

### 8.17.4 Debounce + anti-flicker (hover-peek)

Two controller-level single-shot timers — open (~140 ms) and close (~220 ms, longer so a fast diagonal sweep to the canvas doesn't cascade-peek). The pointer leaves only one bar at a time, so a single `_pending_open_key` / `_pending_close_key` suffices; re-entering a bar cancels its pending close. `PINNED` panels ignore hover. Timer slots re-fetch the entry via `.get(key)` and bail on `None`; `start()`/`stop()` are wrapped in `contextlib.suppress(RuntimeError)` (teardown-safe).

> **Deliberate sharp edge:** the content widget is a *sibling* of `_HeaderFrame`, not a child, so moving the pointer from the header down into a peeked panel's body fires the header's `leaveEvent` and schedules the close — a peek can collapse while the pointer is over its content. This is intentional: peek is transient (the tooltip says "Click to keep open", and a click pins it), and the asymmetric debounce is tuned for the sweep-to-canvas case. Do **not** "fix" it by widening the hover region to include the body — that would break the fast-sweep behaviour.

### 8.17.5 Click-toggle + selection dismissal

`_on_title_click`:
- **PINNED** → collapse. If it was `SELECTION`-opened, set `selection_dismissed = True` so it does **not** re-open on the next selection *re-notify* (a scene move / undo fires `set_selection_pinned(True)` again for the same selection).
- **PEEKING** → promote the hover-peek to a sticky `USER` pin (already open).
- **COLLAPSED** → open as a `USER` pin.

`set_selection_pinned(key, True)` opens as `SELECTION` *unless* `selection_dismissed`. `reset_selection_dismissals()` clears all dismissals and is called from `application._on_selection_changed` (wired to `selectionChanged` **before** the `_update_*_panel` slots), so a genuine selection change re-opens the contextual panels for the newly selected item. When wiring a selection signal to a contextual panel, keep the panel's own content-update call (`set_selected_items` / `update_for_plant` / `update_for_bed`), then call `set_panel_visible(key, relevant)` **and** `set_selection_pinned(key, relevant)`.

### 8.17.6a Contextual-panel visibility

Plant Details / Companion / Crop Rotation have nothing to show unless a matching item is selected, so their **bar is hidden entirely** when irrelevant (they are NOT left as empty collapsed bars the user could open onto a placeholder — this restores the pre-US-226 `setVisible(False)` behaviour). `set_panel_visible(key, visible)` is **orthogonal** to open/collapse: hiding (`visible=False`) cancels any pending hover, collapses the panel instantly (so it reopens clean) and `setVisible(False)`s it (a hidden widget takes no layout space); showing re-adds the bar. The three panels are hidden at startup in `_setup_sidebar` and toggled by the selection updaters via `show_panel`. Non-contextual panels are never hidden. `_fill_target` and the surplus share ignore hidden panels (they occupy no space).

### 8.17.6 The dynamic-property QSS gotcha

`set_visual_state(state)` sets a `panelState` dynamic property (`collapsed`/`peeking`/`pinned`) — but Qt does **not** re-evaluate property selectors until you `style().unpolish(w); style().polish(w)`. The header is styled via `CollapsiblePanel[panelState=…] > QFrame`, so **both** the panel and its header must be re-polished (re-polishing only the parent leaves the child header stale). Peeking = accent border; pinned = 3 px left accent rail; collapsed has a cheap `:hover` highlight for instant affordance before the peek debounce commits.

### 8.17.7 No persistence

Startup is always fully collapsed; pin/peek/dismissal state is never saved. The `UiStateStore` panel-state helpers were removed (window geometry + the horizontal `main` splitter are still persisted).

## 8.18 Smart Symbol Authoring (US-C4)

**Retired (#1009).** Smart Symbols are no longer a product surface, a file format
the app reads, or a code path. The sidebar panel and bundled set went in #770; the
engine, persistence, Properties-panel editing, DXF block export and the
`<app-data>/smart_symbols/` loader were removed in #1009. A plan that contains a
saved symbol opens as an ordinary group with its serialized children unchanged and
typed members preserved; the next save drops the `smart_symbol` key. No
`FILE_VERSION` bump was needed: the encoding was a group plus an additive key from
the start (ADR-032, and its #1009 addendum, are the record).

The generic bounded arithmetic evaluator that the format used survives as
`core/parametric_eval.safe_eval` for future user-authored data; it is not a
Smart-Symbol API.

## 8.19 Agent API — Embedded MCP Server & Thread Marshaling (US-D1.1–D1.6, D2.0–D2.6, D3.1–D3.4, ADR-033/034/035/036)

> **Every tool runs through an operation** (ADR-084), and gates G1-G7 enforce that a
> new GUI action ships with its tool and scenario: see §8.38.

The app can host an **MCP server over streamable-HTTP** so AI agents read the
plan currently open in the GUI and, behind the D2 write gate, edit it (epic
#237). Package: `agent_api/`
(`bridge.py`, `server.py`, `registry.py`, `tools/`, `schema.py`, `mapping.py`,
`queries.py`, `diagnostics.py`, `prompts.py`, `creates.py`, `edits.py`, `render.py`,
`exports.py`, `domain.py`, `history.py`, `providers.py`, `__init__.py`).

**Registrar, tool modules and tool metadata (#812, ADR-084).** `server.py` defines
no tool, resource or prompt. `build_server()` creates the `FastMCP` server (an
`AgentMCP` subclass that keeps the registration record), wraps it in a
`Registrar` (`agent_api/registry.py`, Qt-free) and calls `register(r, providers)`
of each module under `agent_api/tools/` (`plan`, `objects`, `geometry`, `layers`,
`history`, `garden`, `files`, `render`, `resources`, `prompts`) in that fixed order,
imported with plain `import` statements so PyInstaller bundles them. Every tool is
declared with `@r.tool(effect=..., gate=..., toolset=...)`:

- `effect` says what a call changes: `read`, `plan_write`, `app_data`, `view`
  (session state such as the active layer), `file` or `network`.
- `gate` says who may call it: `open`, or `write_token` — registered **only**
  when writes are enabled and a token is set, and every call runs
  `_require_write_auth` first (the registrar wraps the handler with
  `functools.wraps`, so the SDK still reads the handler's own signature and
  docstring). The effect does not decide the gate.
- `toolset` names its group: `core`, `cad`, `garden`, `library`, `files`, `view`,
  `settings`.
- A tool that changes something also states `additive` (it only adds and changes
  nothing that exists) and `idempotent` (a repeat of the same call right after the
  first changes nothing more; a refused repeat counts as no change, the undo
  history's depth is not counted, and a tool that accumulates for some arguments is
  not idempotent). Both are required for every changing tool and refused on a read.

From these the registrar derives the MCP `ToolAnnotations` every tool carries, with
all four hints stated (the MCP specification reads an absent `destructiveHint` or
`openWorldHint` as true): `readOnlyHint` for `read`, `destructiveHint` for a
changing tool that is not `additive` (MCP reads `false` as "only additive
updates"), `idempotentHint` for reads and the tools declared `idempotent`,
`openWorldHint` for `network`. No hint comes from a tool's name. Pinned by the
hand-written sets in `tests/unit/test_agent_api_registry.py` and, for the layer
tools, `set_object_position` and `delete_object`, by calling each twice through a
real client in `tests/integration/test_agent_api_idempotent_hints.py`. They are hints a client may use to ask the user first, not a
permission system. The registrar refuses a duplicate name, a non-`async` handler
and an unknown effect, gate or toolset; the hand-written `WRITE_TOOL_NAMES` in
`tests/unit/test_agent_api_auth.py` is deliberately not derived from it. **Pitfall
— docstring indentation is part of the published surface.** Python 3.11 keeps a
docstring's indentation in `__doc__`, which the SDK publishes as the description,
so the write tools sit in an `if r.writes_active:` block one level deeper (where
they were inside `build_server()`), and the four file tools, open before #812,
keep their shallower indentation and rely on the registrar's own gate. The golden
snapshot `tests/data/agent_api_surface.json` catches any slip (PF-API-24).

**Toolsets in the connect URL — a visibility filter, not a permission (#812, ADR-084).**
A client may append `toolsets=core,garden` to its URL (`?toolsets=...`, combinable with
`&token=...`). `_bearer_token_middleware` reads the comma-separated names into a second
`ContextVar` (`_requested_toolsets`) and strips the parameter from the query string exactly as
it strips `token`; `AgentMCP.list_tools` then lists only the tools of the named toolsets. No
parameter lists every tool (the default, and what the golden snapshot records); unknown names
are ignored; when no name is known every tool is listed rather than none. A known name with no
tool yet (`library` and `settings` today) is honoured as asked: `?toolsets=settings` alone lists
**nothing** (pinned by `test_a_known_but_empty_toolset_lists_nothing`). **A tool that is not
listed can still be called**, and the write-token check is exactly the same with or without
the parameter: it exists to keep a small client's tool list short, never to restrict anyone.
Read in `mcp` 1.30's `lowlevel/server.py` (`_get_cached_tool_definition`): the SDK looks a called tool up in what the last listing returned,
so a call to an unlisted tool skips the SDK's own JSON-schema check of the
result (it logs "not listed, no validation will be performed"); the tool's own argument
validation still refuses a malformed call (PF-API-25). Pinned by `tests/unit/test_agent_api_toolsets.py` and, through a real client,
`tests/integration/test_agent_api_toolsets.py`. Onboarding (`services/ai_client_onboarding.py`) respects a filter the user
added by hand: `is_stale` compares the parsed URLs without `toolsets` (the token still counts, so a rotated one reads as
stale), and a re-install passes `registered_toolsets(...)` back into `install_to_client(toolsets=...)`, except through a
`.cmd`/`.bat` client CLI, whose `cmd.exe` would split the URL on `&`.

**Operations and the one dispatcher (#813, ADR-084).** A tool's body is an
**operation**: a plain function `fn(ctx: OpContext, **params) -> dict` in
`ui/operations/<domain>.py`, registered by name in the Qt-free
`core/operations.OPERATIONS` with `@operation(domain=..., effect=..., gate=...)`.
A handler reaches it by that name, with named arguments only —
`providers.call("rename_layer", layer_id=layer_id, name=name)` (a positional value is
refused: binding by order could swap two values of one type; an AST test checks every
handler's names against the operation's parameters) — because `agent_api` may not import `ui`; the app's `OperationDispatcher` routes
the call to `AgentHost.dispatch`, the ONE main-thread hop for every tool: one
`run_on_main` with the spec's `timeout_s` (5 s by default), or behind the sun-map
export gate when the spec says `waits_for_sun_map` (`render`, `export_pdf`), or
with a bounded retry of the refusal codes in `retry_codes` (`render_3d`'s
`warming_up`, every `AGENT_POLL_S` for at most `AGENT_BUILD_WAIT_S`, both read at
call time). A server without the app (tests, `--selftest`, the surface snapshot) serves
`providers.stub_dispatcher(...)`, which answers only the operations a test names. Rules every body keeps,
pinned by `tests/unit/test_ui_operations_contract.py` and the registry tests: one
undo step (one command or one `CompoundCommand`) or a declared `not_undoable`
with its reason; validate first and refuse with `OperationRefused(code, message)`
(a `ValueError`; the plan and the stack untouched); never read the selection or
open a window (a dialog's answer is a parameter; both AST-scanned, the selection
scan by the accessor names `selectedItems`, `isSelected`, `effective_selection` and the
like); no `agent_api`/`app` import at any scope. The GUI calls the same bodies: the Delete key and `delete_object` share
`objects.delete_items` (constraint removals, the delete and the note commands in
ONE compound, so one Ctrl+Z restores the object with every constraint id), the
drag, the nudge and the agent's moves share `contained_plants`, `bed_link_change`
and `move_command`, the Layers panel's drag runs `reorder_layers`, and the 13
constraint tools, a dimension's double-click, the Constraints panel's deletes and the
Lock position entry run `ui/operations/constraints.py` (#819: one body per type, the
conflict dialog's Override and "delete all" each one undo step; the GUI keeps its
dialogs through `CanvasView.run_constraint_operation`). A new
action follows the `ogp-agent-parity` skill: operation, GUI handler, tool, tests,
snapshot, docs — nothing on `AgentHost` or `GardenPlannerApp`.

**The final structure (#826, ADR-084 close-out addendum).** A call travels
tool handler → `providers.call("<operation>", name=value, ...)` →
`OperationDispatcher` (`agent_api/providers.py`, built by `AgentHost.build_dispatcher()`) →
`AgentHost.call_operation` (`OperationSpec.bind`: named arguments only, unknown names
refused) → `AgentHost.dispatch` (one main-thread hop) → the operation body. The GUI calls the
same body with the app's `OpContext` (`AgentHost.op_context`, or `run_operation` inline). The
#813 adapter bundle, the per-operation shims on `AgentHost` and their forwarders on
`GardenPlannerApp` are deleted; `tests/unit/test_agent_scaffolding_retired.py` fails on any
reference to their names and `tests/unit/test_agent_host_dispatcher.py`, a second net, on a forwarder under a new
name whose body is a call after trivial assignments (only `_maybe_start_agent_api`, `_start_agent_api` and `_stop_agent_api`
forward). What a tool asks of the server beside operations is a **capability** on the
dispatcher: `has("render_3d")` (else `render_3d_view` refuses), `has("get_plant_lists")` (else
the `garden://plant-lists` resource reads the library store itself) and `plan_date` (the
`plan-my-week` prompt's default date; else today). The app has both capabilities; a stub has
one only when it answers that operation.

The registered surface with editing on is **237 tools, 7 resources and 6 prompts** (67 tools
with the write gate off, all of them `open`; `tests/data/agent_api_surface.json` is the exact
record):

| Toolset | Tools | Open (read) | Behind the write token |
|---------|-------|-------------|------------------------|
| `core` | 62 | 24: `find_objects`, `get_diagnostics`, `get_georeference`, `get_history`, `get_object`, `get_object_height`, `get_plan_summary`, `list_creatable_types`, `list_layers`, `list_object_heights`, `list_object_properties`, `list_objects`, the seven `measure_*`, `nearest_objects`, `objects_in`, `objects_in_region`, `plants_in_bed`, `site_extents` | 38: object create/move/position/delete (single and several), arrange, layers (create, rename, delete, reorder, active, property, object layer, several objects' layer), group/ungroup, copy/cut/paste/duplicate, properties, type, height, canvas size, background images (import, list, set, move, calibrate, remove, satellite), georeference (get is read; set, clear, calibrate), `undo`, `redo` |
| `cad` | 37 | 4: `get_geometry`, `list_anchors`, `list_constraints`, `list_guides` | 33: resize, rotate, vertices, curves, arcs, text, construction lines and circles, reference points, trim/extend/split/offset/fillet/chamfer, mirror, boolean, align, distribute, the four arrays, constraints and the position lock, guides |
| `garden` | 70 | 26: companions and compatible sets, placement, succession, tasks and calendar, soil status/mismatches/amendments, shopping list, location, north orientation, plant details, guilds, the record lists, `get_propagation_dates`, `get_permaculture_auto_assign`, `list_plant_archetypes` | 44: species and bed links, a custom species, plant grids, succession plans, manual tasks and task status, soil tests (kit, lab-to-kit conversion and laboratory), harvest, pest and journal records, propagation dates, planting records, amendment preferences, shopping items, location, north orientation, seasons, guilds, food-forest layers, online species, plant 3D recipes |
| `library` | 20 | 5: `export_plant_list`, `list_custom_plants`, `list_plant_lists`, `list_seed_packets`, `search_plant_catalog` | 15: plant lists and favourites, custom plants, seed packets, guild templates, `search_plants_online`, `fetch_companion_data` |
| `files` | 17 | 0 | 17: new/open/save, templates, recent plans, PDF/DXF/CSV/PNG/SVG export, DXF import, printing |
| `view` | 24 | 7: `get_3d_state`, `get_selection`, `get_sun_clock`, `get_view_state`, `list_camera_tours`, `render_3d_view`, `render_canvas_image` | 17: workspace mode, 3D camera/analysis/walk/weather/years/photo mode, photos and tours, the plan's saved tours (save, rename, delete), active tool, selection, view state, sun clock |
| `settings` | 2 | 1: `get_app_settings` | 1: `set_app_setting` |

**Never exposed.** No tool, resource, prompt, refusal text or log line reads, lists or changes
`core/app_settings.NEVER_EXPOSED`: `agent_api_enabled`, `agent_api_port`,
`agent_api_writes_enabled`, `agent_api_token`, `google_maps_api_key`, `trefle_api_token`,
`perenual_api_key`, `permapeople_key_id`, `permapeople_key_secret`, nor calls
`NEVER_EXPOSED_METHODS` (`regenerate_agent_api_token`); a refusal says only that the key "is not
an adjustable setting". Group C (`NOT_A_CHOICE`) is stored state no tool changes, each with its
reason; among them `unit_system` and `unit_profile`, the profile object, which Group A reads and
writes one value at a time as `unit_preset` and the six `unit_*` settings (#826, ADR-078/081).
The `quality/agent-parity-exemptions.json` list is empty: no GUI action is exempted. That does
NOT mean every GUI action has a tool: the gates still count unmigrated GUI sites (§8.38, TD-043).

**Copy, repeat, mirror, boolean, find and replace (#832, ADR-084 addendum).** `ui/operations/editing.py` holds each action as a shared body that takes live items (the window's selection, the array dialogs, the Mirror tool, the Boolean preview) and an operation that takes ids; the in-app clipboard is the view's, shared by Ctrl+C/V and the tools. The array arithmetic is `core/array_layout.py` (directions in compass words, ranges pinned to the dialogs), a boolean is `plan_boolean` then `apply_boolean` with a sentence per refusal, and `find_objects` is a query over the snapshot with the matching rules of `core/item_search.py`.

**The drawing-board tools (#818, ADR-084 addendum).** Trim, extend, split, offset, fillet,
chamfer, arc, bezier, curve reshape, helper lines and circles and text are twelve operations
in the `geometry` domain (toolset `cad`). The GUI tools build no command of their own: a
click reaches the operation through `CanvasView.run_operation`, so the tool and the agent
share one body, one set of refusals and one undo step (the G1 baseline lost the Trim, Split,
Extend, Fillet and Chamfer commands). Everything is in the SCENE frame (cm, +y north); the
commands take item-local points, so a body maps with the item's own `mapFromScene` and is
tested on a rotated item. A fillet or chamfer keeps the object's id, so its corner numbering
is the one `get_geometry` shows (a rectangle, which it lists without vertices, counts 0
south-west, 1 south-east, 2 north-east, 3 north-west before it turns). Arcs, bezier curves and
the helper lines and circles are not `GardenItemMixin` items; `resolve_item(...,
include_curves=True)` finds them for `delete_object`, `get_geometry`, `set_curve_geometry` and
the drawing-board tools (which refuse a kind they cannot edit by name), and
`resolve.resolve_ids(..., include_curves=True)` for every package-2 list tool. Since #1131
the pre-package-2 single-object tools resolve them too (`move_object`, `set_object_position`,
`arrange_object`, `set_object_layer`, `list_object_properties`); an unsupported edit refuses
by the resolved kind, never `"No object with id"`.

**The object property table (#816, ADR-084).** Every property the Properties panel
edits is one `PropertySpec` row in the Qt-free `core/object_properties.py` (tool key,
undo label, value type, limits or choices, nullable, the rule saying which objects
have it); `ui/object_property_apply.py` is the Qt half and the ONE module that
constructs a `ChangePropertyCommand` (gate G3 is a path rule since #816). The panel's
edits, the canvas's in-place edits and the agent's `set_object_properties` build their
command there, so a row added to the table reaches the GUI and the agent alike, and
`list_object_properties` lists it with no other change. Values cross the agent
boundary as JSON: colours `"#RRGGBB"`/`"#RRGGBBAA"`, choices by name, lengths in
centimetres whatever the display unit (a shape's `stroke_width` is pixels), `null` =
automatic where a row allows it. A path/fence preset is applied first, so the request's
other keys are validated against the line as the preset leaves it. One undo restores
the saved item exactly, absent keys included. The
operations (`ui/operations/properties.py`) resolve the agent's ids with the shared
refusal rules first and then call the same item-level builders the GUI calls with its
selection: `apply_object_properties` (a whole request validated for every object
before ONE command is built), `run_object_type_change` (the panel's Type combo, the
context menu's Change Type and `change_object_type`: a shape's fill and stroke reset to
the new type's style, a ridge-bearing building's ridge in the same step, several lines
one step) and `plant_details_command` (instance fields, lifetime dates and traits of
one plant as one step; species fields are not edited by it, see the libraries below).

**The libraries outside the plan (#822, ADR-084).** The plant lists and favourites, the seed
inventory, the custom plants and the guild templates live in the app's data folder, are shared by
every plan and are not on the undo stack. Each action on them is one operation in
`ui/operations/libraries.py` (`guilds.py` for the templates), declared `effect="app_data"`,
`undo="not_undoable"` with one shared reason; the panel, tab or dialog and the tool call the same
body, so the stores are written from there only (gate G2). A body asks the context for its store
(`ctx.plant_list_store`, `ctx.seed_inventory`, `ctx.plant_library`, `ctx.guild_library()`), never
a `get_...()` accessor: a test injects a temporary one, and a panel passes the store it holds. A
store that does not announce its changes (the seed inventory, the custom plants) is reloaded by a
hook the operation calls (`ctx.refresh_seed_inventory()`, `ctx.refresh_custom_plants()`); the plant
lists announce themselves (`PlantListStore.changed`). Rules a new library tool follows: validate
before the store is touched and refuse with a sentence; read a store that hides a failed write
back and roll the memory back (`PlantLibrary.stored_record`); never return a path on disk; say
"NOT an undo step" and the reversing call in the description; take only the fields to change plus
`clear_fields` for the nullable ones. Tests build their stores with `tests/library_helpers.py`.

**The garden records (#820, ADR-084).** Soil tests, pest and disease logs, harvest entries and
journal notes with their pins have seventeen tools in the `garden` toolset (`list_*`, then
`add_*` or `record_soil_test`, `edit_*`, `delete_*` for each kind; the laboratory soil test has
`record_lab_soil_test` and `edit_lab_soil_test`, #1169). A record has two writers, a dialog
and an agent, and the dialog may hold what a tool refuses on purpose (a pest entry
without a name or a harvest of zero that the user confirmed). So each kind has TWO layers:
`ui/operations/records.py` holds the record-level helpers (`add_pest_record`, `edit_soil_record`,
...), the one place that constructs the twelve commands, and the operations in
`ui/operations/garden.py` take the tool's flat values, refuse what an agent must not do, build the
record and call the same helper. The dialogs call the helper with the record they built; their
History tabs' Edit and Delete run through the `OpContext` the main window hands them
(`operation_context=`, which replaced `command_manager=`). A laboratory record is built by
`services/agent/domain.build_lab_soil_record_for_agent` over the one table
`models/soil_test.LAB_PPM_FIELDS`, which the dialog's Lab (ppm) page reads too; a save whose
answer is Lab runs `record_lab_soil_test` before the new-report dialog accepts (a refusal shows
its translated text and keeps the form), while a Kit answer stores no ppm and keeps
`record_soil_test`'s helper. The History editor's Save runs `edit_lab_soil_test` for a Lab answer
(a kit record converts when it names a reading and stores no inherited kit levels; an existing
laboratory record's paired levels survive) or `convert_lab_soil_test_to_kit` when a stored
laboratory record is saved as Kit (a kit record edited as Kit uses the ordinary edit helper; a
refusal is shown in the editor and keeps it open). The editor keeps a stored
pH/ppm reading it did not touch byte for byte, so a notes-only edit cannot turn a measured 0.0
into blank or round 12.345. Rules a new record tool follows: an
edit changes only the fields given, except `edit_soil_test`, which REPLACES the kit readings,
and `edit_lab_soil_test`, which REPLACES the laboratory ones; a
call that changes nothing is refused (`unchanged`); the target of a pest or harvest entry is a bed
(`is_plant_parent_type`) or a plant (`is_plant_type`); a list, an edit and a delete are resolved
against the STORED histories, so a deleted plant's entries stay readable and editable; and a photo
is named in `photo_file` under the **Path rules (#1175)** below (`~`, a relative path from the
plan's folder, or an absolute path; an agent's source and the plan's photo folder are local),
checked (an existing file, an image extension the
dialogs offer AND an image `QImageReader` can read, a plan that has been saved), and copied next
to the plan by `core/record_photos.copy_photo_into_project` as the LAST step, so a refusal leaves
no file. Only soil needs explicit refreshes (`records.refresh_after_soil_write`: overlay,
mismatch borders, badges, calendar, Tasks tab); the other kinds refresh through the
`ProjectManager` signals. A journal pin moves with `move_object` and `set_object_position`
(`resolve_item(..., allow_journal_pin=True)`): its anchor is its tip, `pos()`, not its
screen-pixel bounding rect.

**Plan data (#821, ADR-084).** Task status, propagation step dates, the crop-rotation records, the amendment preferences and the shopping list are project data the views and dialogs used to write straight into `ProjectManager`, so none was undoable. Each has a command (`_PlanDataCommand` subclasses: they skip the scene's ground-band and containment scans, touching no item), an operation in `ui/operations/plan_data.py` and a tool in `agent_api/tools/plan_data.py`; the widgets run the same bodies, so each user action and each tool call is one undo step. Rules a new plan-data write follows: the operation checks what an agent can get wrong (an id, a status, a date), then runs the body the widgets call with the row, task or step they already hold (a widget's own list needs no look-up, and the widgets' existing tests use ids no plan generates); a request that changes nothing raises `unchanged` and the widget does nothing, silently; a gesture that stores several steps is ONE command; the command patches only the keys it owns (`SetShoppingItemCommand` one entry of the price table: `prune_stale_prices` writes the table outside the stack), and the crop-rotation command replaces a dict built from the CURRENT one. A widget built outside the app (a test) gets `standalone_context(...)` from its own members; in the app the views, panel and dialogs take the app's context (`set_operation_context(...)` / `operation_context=`). `null` and omitted differ for `set_amendment_preferences(enabled_amendment_ids)` (null is "all enabled"), so the tool maps its own omission to `OMITTED` and keeps the marker out of the published schema, as `create_object`'s `box_dx` does.

**The plan's own settings (#833, ADR-084).** The garden location, the canvas size, the ruler
guides, the background images, the seasons and the two permaculture switches (domain `plan_setup`,
fifteen tools) were direct setters; each is now a command pushed by one operation. Rules a new
plan-wide setting follows: the setting changes through ONE command whose `execute` and `undo` call
the same setter (`ProjectManager.set_location`, so every listener hears both; `scene.resize_canvas`),
and `CommandManager` marks the document dirty, so no handler calls `mark_dirty`; a mouse gesture
that edits such a setting works on a DRAFT held by the view and runs the operation once when the
gesture ends (`CanvasView._begin_guide_gesture` / `_end_guide_gesture`), never once per move; an
operation's GUI-only leniency is a keyword the tool does not expose (`set_guides(bounded=False)`,
`create_season(overwrite=True)`), not a second code path; a replaced collection (`set_guides`,
`set_garden_location`) is said to REPLACE in the tool description; and a file the operation writes
(`create_season`) is declared `not_undoable` with the reason. A scale measured on an object that is
itself drawn at a scale (a calibrated image) is measured in scene units, so the calibration divides
by the current scale (`calibrated_scale_factor`).

**Actions that use the network (#834, ADR-084 addendum, FR-AGENT-79 to 82).** A tool that
fetches from the internet works in three phases: a `prepare_*` operation on the main thread
(it validates and reads the keys from the settings, returning a request object of
`services/network_fetch.py` that carries them), the fetch OFF the main thread under one
deadline (`agent_api/network.fetch_off_main`: a DAEMON thread awaited under
`anyio.fail_after`, so an abandoned request never holds the app's exit as anyio's own
non-daemon workers would, and a cancel flag a multi-request fetch polls), then an apply operation on the main thread that checks the plan again and makes the
one undo step. Never lengthen `MainThreadBridge`'s timeout to fit a request, and never read
settings on the worker thread. The GUI runs the same three phases (the companion panel on a
daemon thread polled by a `QTimer`, so the window stays usable). Every fetch failure is the
module's own sentence; a lower layer's exception text may name the request URL and the key
(§8.11.7). Tests run against `tests/network_fakes.py`: fakes at the client methods and at
the tile download, and a socket guard that fails any test reaching beyond loopback.

**Lifecycle.** `AgentApiServer` builds a `FastMCP`, takes its
`streamable_http_app()` ASGI app, and runs a `uvicorn.Server` we own on a
**daemon `threading.Thread`** with its own asyncio loop. `start()` pre-binds the
port (precise `PortInUseError`) then polls `server.started`; `stop()` sets
`should_exit` and joins. **On by default** (`AppSettings.agent_api_enabled`
default **True**, `agent_api_port` default 8765; a Preferences toggle disables
it), **auto-starts on launch**, bound to **127.0.0.1 only**. Wired in `application.py`:
`_setup_agent_api` (deferred auto-start) / `_on_preferences` (live restart on
toggle/port change) / `closeEvent` (stop).

**Thread-marshaling boundary (`MainThreadBridge`).** Tool handlers run on the
server thread and must never touch Qt directly. `run_on_main(fn)` emits a
`QueuedConnection` signal carrying `(fn, Future)`; the slot runs `fn` on the main
thread and resolves the future; the worker blocks on `future.result(timeout)`.
This is the reusable, write-ready core (D2 edit tools route through it the same
way reads do).

**Pitfall — sync vs async tool dispatch (verified mcp 1.28.1).** The SDK runs a
**sync** tool handler *inline on the event loop*; only `async` handlers yield it.
So a Qt-touching tool MUST be `async def` and offload the blocking main-thread hop
to a worker: `await anyio.to_thread.run_sync(snapshot_provider)`. A sync handler
calling `run_on_main` would block the uvicorn loop on `future.result()`.

**Pitfall — shutdown deadlock.** During `closeEvent` the main thread stops pumping
the Qt loop (it's in `stop()`'s `join`), so an in-flight `run_on_main` could hang.
`MainThreadBridge.abort_pending()` (called *before* `server.stop()`) fails any
in-flight hop immediately so the handler returns and the join completes fast.

**A timed-out hop is cancelled before it starts.** If the worker's wait expires while the
call is still queued, `run_on_main` cancels its future and the queued slot's
`set_running_or_notify_cancel()` returns false, so the callable never runs: a write cannot
land after the caller was told the app was busy. A call the slot had already claimed
continues on the main thread and its result is discarded; main-thread work is not
pre-emptible, and that is the boundary. The busy error names the wait
(`busy_message`), never an empty message (#1139).

**Read model (ADR-034).** Reads go through `ProjectManager.snapshot_dict()` — an
in-memory, read-only `.ogp`-shaped dict (it does NOT run the journal-pin sync that
`save()` does, so reading never mutates state). The Qt-free `mapping.py` maps it to
the curated pydantic `schema.py` (`PlanSummary`); object classification inlines the
bed/plant `ObjectType` name sets, drift-guarded by `tests/unit/test_agent_api_mapping.py`.

**Site measurements and heights (FR-AGENT-33/34).** Nine more read tools answer "how far / how big / how tall" from the same snapshot (`core/agent/site_queries.py` over `core/site_measure.py`, Qt-free, no provider seam). Pick by question: centre-to-centre `measure_distance`, edge-to-edge `measure_clearance`, point-to-point `measure_points` (bearing uses the plan's `north_angle_deg`, not the canvas angle), along a route `measure_path`, point-to-edge `measure_to_object`. Inputs are untrusted: finite numbers within 100 km, at most 200 path points; an unknown target id returns null, but an unknown id supplied as a point is a tool error. Geographic `{lat, lon}` points are not supported yet and always return an explicit refusal. Heights are `core/object_height.resolve_height` at the snapshot's plan date.

**Read/query tools (US-D1.2).** `build_server`/`AgentApiServer` take the app's
`OperationDispatcher` (Qt-free; until #826 a bundle of main-thread-marshaled callables);
the reads go through the `snapshot` and `diagnostics` operations. Tools:
- **Structural/spatial** — `list_objects`, `get_object`, `objects_in_region`,
  `objects_in`, `plants_in_bed`, `nearest_objects`, `measure_distance` are pure
  functions over the snapshot (`agent_api/queries.py`, Qt-free, **linear scan** not
  the live quadtree). Coordinates are the **native scene frame** (cm, CAD Y-up per
  ADR-002: origin bottom-left, +y north/up); shapes are summarised by `object_bbox` (handles every
  serialised geometry). `raw=True` returns the serialiser dict(s) via a **dict-first
  union return** (`list[dict] | list[ObjectRef]`) so FastMCP keeps a clean `anyOf`
  schema **and** preserves unknown keys on raw (model-first would coerce raw dicts
  back into the model and drop keys — verified mcp 1.28.1).
- **`get_diagnostics`** reports the plan's **already-computed** warnings, not a
  recomputation: `ProjectManager.diagnostics_snapshot` harvests each garden item's
  badge flags (`antagonist_warning` / `spacing_overlap` / `capacity_overrun` /
  `soil_mismatch_level` / `rotation_status`) on the main thread into Qt-free records,
  and the Qt-free `diagnostics.py` maps them to `Diagnostic`. Positive indicators
  (spacing `"ideal"`, rotation `"good"`) are not reported; values reflect the last
  computed badge state (may lag a debounce tick — fine for read-only inspection).
  The one exception is `outside_canvas` (#380): it is not a badge flag but is
  computed on every call from each item's live `sceneBoundingRect()`.

**3D vision tool (L6.3, #390, ADR-072).** `render_3d_view(eye_*?, target_*?, fov_deg?,
image_width_px?, image_height_px?)` returns a PNG of the 3D view plus a `Render3DMeta` block (camera,
plan date, time, sun, weather, preset, roofs, overlays). Read-only and token-free. It renders
through `Quick3DHost.capture`, so the owner's camera and date never move, and refuses with a clean
sentence (`warming_up`, `recording`, `unavailable`, `memory`, `device_lost`, `hidden_view` when the
owner's own hidden 3D view holds work; `not_open` only for a minimised 3D window) instead of timing out; a refusal changes nothing the owner sees. Scene frame:
x east, y north, z up, cm. **While only the plan is shown (#736, ADR-034 addendum)** the first call
starts the workspace's engine UNSEEN (`Workspace.serve_agent`, `Quick3DHost.show_unseen`); the
provider asks again on its worker thread every 0.25 s for up to 20 s (`AGENT_BUILD_WAIT_S`), one
short main-thread hop each, then answers "warming up"; the engine goes `AGENT_WARM_MS` (120 s)
after the last request, and the owner opening 3D replaces it with the owner's own. This costs
graphics memory, not data (#1181). The picture's
camera gets its own plant detail, upgrade only (`ForgeWorker.agent_eyes`). While the unseen engine
starts and builds, the window's status bar says "An AI assistant is preparing a 3D picture…"
(`Workspace.agent_notice`, painted with `repaint()` before the work, cleared when the engine is
ready, the picture is taken or the engine ends): Qt's threaded render loop holds the GUI thread
at a frame's sync for the render thread's whole previous frame, and the first frames of a new
engine take seconds there. The unseen window therefore holds Qt's `UpdateRequest` back while a
frame is in flight (`host._UnseenPacer`, asked again on `frameSwapped`, let through after 30 s):
the longest stall fell from 6.9–7.2 s to 2.4–2.5 s, the window's first exposure (ADR-034
addendum, measured A/B). An owner engine hidden
behind the plan refuses an agent (`hidden_view`) only while it is IN USE (an open tour dialog, a
recording, a sweep, a growth jump); photo mode, walking, a drape, the sun path, Cutaway and a
closed tour dialog are carried to the owner's next 3D view.

**Vision tool (US-D1.3).** `render_canvas_image(x?, y?, width?, height?, layers?,
image_width_px?)` returns a PNG of the live canvas plus a `RenderMeta` block,
reusing `services/scene_rendering.render_scene_region` — the exact pipeline
`ExportService.export_to_png`/the PDF report already use, no new rendering
logic. `agent_api/render.py` is the one Qt-**touching** module in the package
(says so in its own docstring): `resolve_image_pixel_size` (pure, no Qt) clamps
the requested width **and** the aspect-ratio-derived height independently to
`[128, 2048]` so a pathological region can't produce a runaway image; the
provider resolves the default region (full canvas), temporarily forces
layer-bearing item visibility to match `layers` (`_hidden_layers_not_in` —
a full override of what's shown, not a subtractive filter, so an allowed
layer the user has toggled off live is shown anyway; restores every item's
*original* visibility afterward), renders, and PNG-encodes — all in **one**
atomic main-thread hop (the `render` operation, the first *parametrized*
one). Two things were **empirically verified**, not assumed:
- `Image` (from `mcp.server.fastmcp.utilities.types`) isn't pydantic-representable,
  so the natural `-> list[Image | RenderMeta]` annotation crashes `build_server()`
  at decoration time; `@mcp.tool(structured_output=False)` is the verified fix,
  at the cost of this one tool having no `structuredContent` (parse the
  `TextContent` block's JSON instead). Relatedly: with `from __future__ import
  annotations` in effect, `Image` must be a genuine module-level import in
  `server.py` — importing it only inside `build_server()` (as `FastMCP` is)
  raises `NameError` at server-build time, since FastMCP resolves stringified
  annotations via the function's own `__globals__`, not the enclosing call's
  locals.
- The rendered image's pixel Y-axis is **inverted** relative to the D1.2 scene
  frame — `render_scene_region`'s `y_flip=True` (kept for parity with the live
  CAD view and every other export) means a small scene-y lands near the
  **bottom** of the image, not the top. Pinned by rendering a known-position
  item and scanning actual pixels (`tests/unit/test_agent_api_render_coordinate_frame.py`).
  The correction formula is documented on `RenderMeta.px_per_cm`:
  `px_x = (x_cm - region_x_cm) * px_per_cm`;
  `px_y = image_height_px - (y_cm - region_y_cm) * px_per_cm`.

See ADR-034 addendum (US-D1.3) for the full reasoning.

**Export/save tools (US-D1.4).** `save_plan(file_path?)`, `export_pdf(file_path?,
paper_size?, orientation?)`, `export_dxf(file_path?)`, and `export_csv(kind,
file_path?)` are the first Agent API tools with a **filesystem side effect**
beyond returning bytes/dicts — each writes a real file to disk by calling the
exact same services the GUI's File > Export/Save menu already calls
(`PdfReportService`, `DxfExportService`, `ExportService`, `ShoppingListService`,
`ProjectManager.save`). `agent_api/exports.py::resolve_export_path` is the
shared path-resolution helper: with no `file_path`, it uses the same
`app/paths.py` chokepoint the GUI dialogs use (`default_save_path`/
`default_dialog_dir`, the #199/#204 data-loss fix — next to the currently open
project, or `<Documents>/Open Garden Planner`); with an explicit `file_path`,
it force-applies the correct suffix and requires the parent directory already
exist (a typo'd path fails clearly rather than silently creating a directory
tree). The default name is built from `ProjectManager.file_stem` (the file's stem,
or `Untitled` in every UI language), never from the translated `project_name` a
save dialog suggests. `save_plan` with no `file_path` and no project open raises rather than
inventing an `Untitled.ogp` — mirrors the GUI, where a brand-new project always
needs an explicit Save-As first; given a path, it becomes the project's file
going forward (Save As semantics), and `ExportResult.previous_file_path` reports
the prior file so a caller can tell whether the call redirected the project.
None of these tools return `Image`, so D1.3's `structured_output=False`
workaround doesn't apply — all four register normally and share one
`ExportResult` schema. They don't mutate the in-memory plan (`save_plan` persists
what's already on screen, mirroring `application._save_to_file` including its
issue-#178 stale-price prune). None of the four are overwrite-safe the way a
`QFileDialog` prompt is — an explicit path pointing at an unrelated file is
overwritten without confirmation. **Behind the write token since #812** (the
owner's decision of 2026-11-09, ADR-084; ADR-034 and ADR-036 addenda): US-D1.4
shipped them open under the loopback-trust model, but that let any local program
make the app overwrite a file at a path of its choosing. They are now `effect=file`,
`gate=write_token` and not additive (so `destructiveHint`); the three exports are
idempotent (the same file at the same path), `save_plan` is not (a relative path
resolves against the open file and the save moves the open file): registered only when writes are enabled and
a token is set, and every call must carry the token. **Breaking for read-only
clients:** a client connected without the token can no longer save or export.

**The rest of the File menu (#823, ADR-084 addendum).** `export_png`, `export_svg`,
`import_dxf`, `print_plan`, `save_plan_as_template`, `new_plan_from_template`,
`clear_recent_plans` and the four reads `list_dxf_layers`, `list_printers`,
`list_plan_templates`, `list_recent_plans` are all behind the write token and in the `files`
toolset. Rules they follow, which a new file tool should too: every OUTPUT path goes through
`resolve_export_path`, never a second resolver; a picture that paints the plan is
`waits_for_sun_map` and its GUI handler wraps the operation call in
`SunExportGate.run_gui`; a file read as untrusted input (a DXF) is parsed before anything
changes, its failure is one `OperationRefused`, and the plan is then exactly as it was; an
import that brings layers puts them in the same undo step as its objects; a device is reached
through one replaceable function (`open_printer`), so a test never prints; a request out of
range is refused with the bound named, never clamped. Tests check what was written (a PNG's
pixel size, an SVG's title, a CSV's rows, a PDF's page count, imported positions), not that a
file exists.

**Paths and the token (#821-#834).** One rule for every tool since agent-parity package 3:
a tool whose result names a file or a path on the owner's computer (a season's file, a
background image's file name, a user template file that failed to load, a template, a recent
plan) is behind the write token, even when it only reads (`list_seasons`,
`list_background_images`, `list_guild_templates`, `list_plan_templates`, `list_recent_plans`,
`list_dxf_layers`); an open read returns ids and values only. Tools that existed before P3 keep
the gate they shipped with. A path a tool TAKES is never resolved against the process's working
folder (the install folder in the frozen build, #199). The rules are stated once under
**Path rules (#1175)** below; `resolve_plan_relative`, `resolve_export_path`,
`resolve_input_path` and `check_image_path` are their implementation. The DXF import reads
through `resolve_input_path`; a template to open, a background image and a season's target
join the same base folder and keep their own checks, codes and agent text
(`validate_open_plan`, `check_image_path`).

**Path rules (#1175).** The rules below are stated once; the callers above and the record
tools link here. Every path parameter is declared on its registration
(`@r.tool(paths=("file_path",))`) and checked by
`services/agent/paths.check_agent_path` before the tool body and before any filesystem
call:

- A colon after the drive specifier (an NTFS alternate data stream) and a drive-relative
  name (`C:foo`) are refused with `invalid_path`.
- A UNC path is accepted only when its host is this computer (`localhost`, `127.0.0.1`,
  `::1` or `socket.gethostname()`, case-insensitively); any other host and every `\\?\` /
  `\\.\` device path is refused with `network_path`, so an agent never opens an SMB
  connection to another host.
- `~` is expanded. A relative path joins the plan's folder, or
  `<Documents>/Open Garden Planner` for an unsaved plan; the Documents default is computed
  and checked BEFORE the folder is created. `open_plan` follows the same rule. The GUI's
  own calls skip the agent-only refusals: a share the owner picked is allowed.
- A written file gets its tool's suffix after trailing dots and spaces are stripped
  (`dots.csv...` becomes `dots.csv`, never `dots.csv....csv`), and a photo's format is
  chosen from that stripped name. `create_season` normalizes its final destination to
  `.ogp` before its checks; an existing season file is refused (the one written-file
  exception), while the other writers replace an existing file.
- A photo (`photo_file`) follows the same source rule; it is validated and copied next to
  the plan as the last step. For an agent, the source and the plan's photo folder must
  both be local (the folder is the destination).
- In an Agent API call (`AGENT_CALL`, set by `AgentHost.dispatch` around the operation
  body) a resolver re-checks the EFFECTIVE path after joining a relative/default name to
  the plan's folder, before it is probed; a plan on another computer is refused, and
  `save_plan` with no path refuses the current remote plan. The photo destination, the
  season destination, every linked season file and the season's source plan are checked
  too, before they are probed or written.

Each path-taking description states the rule from `PATH_READ_RULE` / `write_path_rule`
(one constant per variant). `tests/unit/test_agent_file_paths.py` derives the tool list
from the surface snapshot, runs every registered handler for the accepted rules and checks
the refused ones; the real writers' files and read-backs are in
`tests/integration/test_agent_file_actions.py` and `test_agent_3d_control_app.py`.

**A refusal in the GUI.** A GUI handler never shows a refusal's `str()`: that is the agent's
English sentence and names tools. It maps `refused.code` with
`core/tools/refusal_messages.message_for` over an exhaustive `code -> self.tr(...)` map
(`files.refusal_messages()`, `plan_setup.refusal_messages()`, the species, satellite, guild
template and plant-list file maps); an unknown code is logged and shown as one generic sentence.
A resolve helper raises `OperationRefused` with a code at its source (`require_unconstrained` ->
`constrained`, `resolve_layer` -> `invalid_layer_id`/`unknown_layer`, `resolve_read_item`,
`creation_target_layer` -> `locked_layer`), so no GUI path ends in the crash dialog; the agent's
text is unchanged. A handler may log and drop a refusal only where the GUI cannot produce it.
`tests/unit/test_gui_refusal_messages.py` checks each declared code has a text and scans `app/`,
`ui/` (outside `ui/operations/`) and `core/tools/`: inside `except OperationRefused as x`, `x` is
read only as `.code` (or `getattr(x, "code")`) or passed to `message_for`, a logger
or one of exactly four mapping helpers (`_file_refusal_text`, `_report_constraint_refusal`,
`_boolean_refusal_text`, `_notify_trim_refused`), whose own bodies are held to the same rule for
their first parameter (any `str()`, f-string, `.args` or other read fails; two uses are added:
`.format(**x.details)` on a `tr(...)`/`translate(...)` template, and `return x` only in a helper
annotated `-> OperationRefused`, i.e. `_report_constraint_refusal`); `x.__cause__` (a plan error
or item reason with its own translated text) is only an `isinstance` / `is None` / `is not None`
operand or the argument of a named cause helper (`_plan_error_message`, whose body may not name
`OperationRefused` or `message_for`), directly or through `alias = x.__cause__`; and a `try`
that runs an operation (a name imported from `ui.operations`, `OPERATIONS[name].fn`,
`run_operation(...)`, or a callable passed in as `operation`/`body`) handles `OperationRefused`
before any broad `ValueError`/`Exception` handler that shows the exception.

What the guard does not follow: a refusal a helper returns (`_report_constraint_refusal`) is
trusted to be mapped by its callers, which are not scanned; the helper lists
(`REFUSAL_HELPERS`, `CAUSE_HELPERS`) are trusted by name, so a same-named function elsewhere, or
a helper that does something unsafe the scan has no rule for, passes; an
operation reached through another name, and a refusal text built outside these shapes are not
seen either.

**The context a widget writes with.** A view or dialog that writes plan data runs the
app's ONE `OpContext` (`AgentHost.op_context`, given by `set_operation_context` or the
`operation_context` argument), so its write lands on the app's undo stack and refreshes the
other views. A widget without one never builds a private context: `required_context` logs an
error and the write is dropped (tests give the widget a context, `tests/op_context.py`). A
library widget (custom plants, plant lists, seed inventory, the guild template editor, the stars
and Add to List menus) writes through `library_context(widget, store=...)`: the app's context,
found through the widget's window, with the widget's own store in front. One exception:
`CanvasView.operation_context` falls back to a context over the view itself when the app has
not set `op_context` (134 test files build a bare view). That fallback holds the view's own
scene and the view's own `command_manager`, which is the app's undo stack in the app, so it
makes no second stack; the app always sets `op_context`.

**Resources & prompts (US-D1.5).** Seven read-only resources today (US-D1.5 shipped
the first five below; `garden://examples` and `garden://plant-lists` came later) — `garden://plan`
(curated `PlanSummary`), `garden://plan/raw` (uncurated snapshot dict),
`garden://canvas.png` (full-canvas PNG, no region/layer args), `garden://
diagnostics`, `garden://species` (bundled species DB, 164 records) — and two
read-analysis prompts, `audit-plan` and `describe-garden` (new Qt-free
`agent_api/prompts.py`; D3 later added four more, six in all), round out the epic's
"tools + resources + prompts" MCP surface. Four of the five D1.5 resources are one-line reuses of existing
D1.2–D1.4 functions; `garden://species` calls `services/bundled_species_db
.get_species_db()` directly with **no operation and no
main-thread hop** — that module is Qt-free static bundled data, not live-plan
state. Verified directly against the installed `mcp==1.28.1` source (not
assumed, same discipline as D1.3's `Image` discovery): resource functions are
simpler than tools — `@mcp.resource(uri)` only inspects params via plain
`inspect.signature(fn)` (every D1.5 resource is zero-argument, so the
tool-only `eval_str`/module-level-import gotcha doesn't apply), a `bytes`
return with an explicit `mime_type` produces a base64-encoded
`BlobResourceContents` automatically (**no** `Image`/`structured_output=False`
workaround — that was tool-dispatch-only), and any other return (a pydantic
model, a `dict`, a `list`) auto-serializes via `pydantic_core.to_json`. A
plain `str` prompt return is likewise wrapped into a `UserMessage`
automatically. See ADR-034 addendum (US-D1.5) for the full reasoning.

**AI client onboarding (US-D1.6).** A running server is useless until the
user's AI client knows its URL — there's no universal localhost-MCP
auto-discovery. The Help → "Connect AI Assistant…" dialog
(`ConnectAiAssistantDialog`) and a new Qt-free `services/ai_client_onboarding
.py` close that gap: `detect_clients()` checks each client's known config
location (`~/.cursor`, `claude` on `PATH` / `~/.claude.json`, the platform
Claude Desktop app-data dir), and `install_to_client()` registers the URL
where each client's own docs support a safe automatic path — **Cursor** via a
direct JSON merge into `~/.cursor/mcp.json`, **Claude Code** via the `claude
mcp add --transport http --scope user` CLI when it's on `PATH`, else a
**direct atomic merge into the top-level `mcpServers` of `~/.claude.json`**
(the same user-scope `type: "http"` entry the CLI writes, read by both the
CLI and the VS Code extension — so onboarding works without a terminal; the
merge fails *closed* on an unreadable file, since `~/.claude.json` also holds
OAuth/trust). **Claude Desktop is detection-only and cannot reach a localhost
server** (its connectors are reached from Anthropic's cloud and reject
`localhost`), so its row shows an honest "use Claude Code or Cursor instead"
note — no button, no snippet. Every client with an automatic path also gets a
copy-paste JSON snippet with a short "where to put this" note, and an always-
present vendor-agnostic group (canonical `mcpServers` JSON + generic CLI shape +
bare URL) covers any client OGP has never heard of. This is the **first
atomic-write pattern in the codebase**: every prior JSON writer here only
ever wrote its own file with a bare `open(path, "w")`; because this one edits
files *owned by other applications*, the merge preserves every other
key/server and writes via a same-directory temp file + `os.replace()`, copying
the file's current contents to `<name>.bak` **immediately before** that write
and naming the backup in its success message. Two consequences of the ordering:
a **refused** merge leaves the directory byte- and file-for-file identical (a
refusal is the common case for a `foreign` target, so taking the backup earlier
meant the common case littered a second file beside a config OGP had just
declined to touch), and a second call overwrites `.bak` with the state from just
before *that* call, not the pristine original.

**Generalized in issue #366 — clients are data, and the writer is keyed on syntax
rather than on client.** A client is one frozen `ClientTarget` in `TARGETS`;
`container_key` (possibly dotted, e.g. `mcp.servers`), `syntax`
(`json`/`jsonc`/`toml`) and `entry`/`cli_argv` are independent fields, so a new
client is one record rather than two new `if`/`elif` branches, and the dialog
needed no change to gain OpenCode, Codex and Gemini CLI. The three
client-agnostic guarantees (backup, atomic replace, fail-closed) now exist once
in `_merge_into_config`, with only serialisation varying per syntax. Three
lessons worth carrying: **(a)** a client's config may be a *superset* of the
format you assume (OpenCode's is commented JSON that plain `json.load()`
rejects) — and a fail-closed rule is only safe while the *read* can understand
what it refuses to clobber; the tolerant reader is a character scan, not a
regex, and the strict reader still raises so leniency cannot leak into
fail-closed. **(b)** A surgical writer into a file you don't own owes a **parse
check on its own output** — validating the input is not a licence to write an
unverified result (a header spelled `["mcp_servers"."name"]`, or a `[`-leading
line inside another table's multi-line string, both produce a file the user's
own program cannot parse, and one of them destroys the other table's data).
**(c)** Never re-serialise a file you do not own: that is why TOML is appended
surgically and why the foreign JSONC target *refuses* the merge rather than
rewriting the user's comments away. See ADR-035 (with its #253 and #366
addenda) for the per-client reasoning and §11.4 for the pitfall entries.

**Agent write path & token gate (US-D2.0/D2.1, ADR-036).** The scene-mutating
tools — `move_object(item_id, dx, dy)`, `delete_object(item_id)` (D2.0) and
`create_object(object_type, x, y, …)` (D2.1) — sit
behind **two independent guards**: a **writes-enabled** Settings toggle
(`agent_api_writes_enabled`, **default OFF**) and a **bearer token**
(`agent_api_token`, auto-generated with `secrets.token_urlsafe(32)`). The tools
are **registered only when both are present** (`writes_enabled and write_token`)
— when either is missing they don't appear in the tool list at all — and each
call must carry the token, **either in the connect URL as a `?token=` query
param or as an `Authorization: Bearer <token>` header** (the URL token wins when
both are present, so a stale legacy header can't shadow it). The URL route is the reliable one: Claude Code on streamable-HTTP
stores a configured header but omits it on tool-call requests (anthropics/
claude-code#50464 / #28293), while the URL — being the request target — is
always transmitted; delivering the secret there preserves the same threat model
(a caller still needs the token) at the cost of a URL-borne secret (mitigated:
uvicorn access log off + the `token` param is stripped from the request scope
right after extraction, so nothing downstream logs it). Reads stay open (loopback
trust, unchanged), so the gate is **per-tool, not a server-wide middleware**
that would break read-only D1 clients: a pure-ASGI wrapper
(`_bearer_token_middleware`) reads each request's token from the header or the
`?token=` query string into a `contextvars.ContextVar`, and the registrar runs
`_require_write_auth` (constant-time `secrets.compare_digest`) first in every
write call, in the same request task, **before** the handler body and its
`anyio.to_thread.run_sync` main-thread hop (#812; before that each handler called
it itself). Since #812 the gated set also holds the four file tools. Verified end-to-end against
`mcp==1.28.1` with `stateless_http=True` that the ContextVar set in middleware
is visible in the tool handler for the same request (chosen over a `ctx:
Context` header read so the gate doesn't depend on FastMCP internals). The
write itself hops to the main thread through the dispatcher (until #826 a provider callable),
resolves the item by UUID (`scene.find_item_by_id`), and runs
`canvas_view.command_manager.execute(cmd)` — matching GUI *behaviour*, not
merely reusing a `Command` class: `delete_object` mirrors
`CanvasView._delete_selected_items`'s full orchestration, not just
`DeleteItemsCommand` — it also removes any constraint referencing the object
(`RemoveConstraintCommand`, else the constraint graph keeps a dangling UUID)
and deletes a `HOUSE`'s linked roof ridge (a `metadata["ridge_item_id"]`
association, else orphaned); contained plants are still detached, not
deleted, matching the GUI's "Keep plants" choice. `move_object` mirrors
`CanvasView`'s whole drag-release sequence — a bed/container/trellis's
contained plants move with it (`AlignItemsCommand` over item+children), and a
moved plant's bed membership is re-evaluated inside the same move command
(`MoveItemsCommand`/`AlignItemsCommand` reconcile it; #443) — so **one agent
write is one undoable step, including a move that reparents a plant**, never
more; every command still marks the plan dirty (invariants #3/#4/#13; no
parallel mutation path).
Both tools **refuse** (in the shared `_resolve_agent_item` chokepoint, so
future write tools inherit it) rather than silently mishandle cases the agent
could otherwise reach by resolving a UUID directly but the GUI forbids: an
object (or, for `move_object`, a bed child) in a geometric constraint —
`CanvasView`'s live solver computes per-item deltas a one-shot agent call
doesn't replicate; a journal pin, whose delete needs a `ProjectData`
note-record prune no bare `DeleteItemsCommand` performs; an item on a **locked
layer** (the GUI enforces the lock by clearing `ItemIsSelectable`/
`ItemIsMovable`, which selection-based GUI edits respect but a UUID lookup
bypasses); and an individual **group member** (a raw snapshot exposes its id,
but `moveBy` on a `QGraphicsItemGroup` child displaces it within the group —
address the group itself). `GroupItem` moves need no special
handling: it is a real Qt group, so `moveBy`/delete cascade to members
natively (the bed↔plant link is *logical*, which is why beds don't).

**Creation is the exception to that chokepoint (US-D2.1).** `create_object`
has no existing item to resolve, so it inherits **none** of
`_resolve_agent_item`'s four refusals — which makes it the one write tool whose
guards have to be stated separately. They live in two places, deliberately, and
must be kept in step:

- **Shape, size and position** — the Qt-free `agent_api/creates.py`. Beyond the
  obvious (unsupported type, a dimension that doesn't fit the shape, a missing
  or non-positive or non-finite extent) it applies two **sanity bounds**, because
  finite-and-positive is not the same as plausible and an agent is exactly where
  a metres-for-centimetres slip appears: every extent is capped at twice the
  plan's larger canvas dimension (the error names the real plan size), and a
  **plant's** diameter is additionally capped at 5000 cm because a plant
  footprint feeds `plant_renderer.render_plant_pixmap`, which allocates an
  `int(diameter)`-square ARGB `QImage` **from scene centimetres, not device
  pixels**, on the Qt main thread — quadratic, and measured at ~2.3 GB / ~3 s
  for a 24000 cm diameter, with allocation failure yielding a *null* (not
  `None`) `QPixmap` the paint path forwards unchecked. Positions further than
  one canvas beyond an edge are refused too: such an object is invisible,
  unselectable and un-deletable in the GUI, so reporting success would be a lie.
  This mirrors `render.py`'s existing precedent of clamping agent-supplied
  sizes harder than the GUI does.
- **Scene state** — `GardenPlannerApp._agent_creation_target_layer()`, which
  needs the live scene and so cannot be Qt-free. It refuses a **locked active
  layer** (the creation-side counterpart of the item-side lock check) and
  returns `None` when the scene has no active layer at all, matching the GUI
  drop path, which likewise leaves `layer_id` unset. It exists as a named seam
  rather than an inline check so the next creation-shaped tool inherits it.

One further asymmetry is worth knowing: creating on a **hidden** active layer
silently un-hides that layer (`QGraphicsScene.addItem` does this for the GUI's
draw tools too) and **undo does not re-hide it** — so the operation is one undo
*stack* entry while leaving a non-undoable visibility change. Pre-existing GUI
behaviour, not a D2.1 regression, but it sits oddly beside the locked-layer
refusal and is recorded in FR-AGENT-14.

Unlike `move_object`, `create_object` needs no bed reconciliation:
`CreateItemCommand.execute` already calls `_auto_parent_plant` and its `undo`
calls `_detach_from_parent`, so a new plant's bed link is established and
reversed **inside the single create step**. (The first cut of D2.1 added an
explicit reconcile on the false premise that the GUI never links a dropped
plant; a probe of the running code disproved it — see ADR-036's D2.1 addendum.)

The token is surfaced (Copy/Regenerate) in Preferences → Agent API and
injected into each client's config by the D1.6 onboarding writers as a
`?token=` query param on the connect URL (`ai_client_onboarding.url_with_token`).
See ADR-036 (and its URL-delivery addendum); §8.11 for the security note.

**Editing existing objects (US-D2.2/D2.3).** Four more tools sit inside the same
`if writes_active:` block and share `_resolve_agent_item`: `resize_object`,
`rotate_object`, `set_species`, `set_parent_bed`. Each applies exactly one
undoable command, and since #443 each reconciles bed membership inside that
same step (a bed resize or rotate can unlink its plants); `move_object`'s
reparent is likewise part of its own step, not a second one. Three points are
load-bearing for anyone extending them:

* **One geometry-apply path per geometry model.** `ResizeItemCommand` /
  `RotateItemCommand` take a caller-supplied `apply_func`, and before D2.2 every
  call site had its own closure — which had drifted, leaving three rotated-geometry
  bugs in shipped GUI paths (§11.4). `ui/canvas/geometry_apply.py` is now the single
  implementation; **its module docstring is the authoritative list of callers and of
  the two deliberate exceptions**, and is deliberately not restated here. Do not add
  another rect closure; add a builder there.
* **Centre-preserving is the agent's anchor rule, for every type.** The read
  tools and `create_object` speak in centres, so `resize_object` holds the
  scene centre invariant; the panel keeps its own per-type anchor behaviour.
  Both are the same builder with `keep_center=True|False`, and both solve `pos`
  through `anchored_position()` so a rotated item lands correctly either way.
* **Rotation sign is measured, not assumed.** A positive angle is
  **counter-clockwise** (east-pointing → north after `+90`). Pinned against a
  measured corner position in both `tests/unit/test_agent_api_edits.py` and
  `tests/integration/test_agent_api_default_on.py` — never against the stored
  angle, which cannot detect an inverted convention. This is the #267 lesson
  applied prospectively.

`set_species` builds its command with `ui/plant_species_assignment.build_species_command`
(the #213 builder the plant panel and species search share; since #826 both run
`apply_species_record` on it) rather than building `ApplySpeciesCommand` itself; its `apply_database_size` flag answers
the GUI's conflicting-override dialog and is **not** a general "skip the resize"
switch. `set_parent_bed` changes the link only — the plant does not move — and
deliberately does not require geometric containment, reporting
`link_is_geometric` instead so the agent can flag a mismatch. Validation for all
four lives in the Qt-free `agent_api/edits.py`, whose plant-parent name set
carries a drift guard against `PLANT_PARENT_TYPES` (§8.14 / ADR-017 — note
`TRELLIS` is a plant parent but not a soil container). See ADR-036's D2.2/D2.3
addenda, FR-AGENT-15/16.

**Stacking order (issue #338, ADR-043 — outside the D2.x sequence; see ADR-043 and §8.25).**
A fifth tool in the same `if writes_active:` block, `arrange_object(item_id, action)`, reorders one
object within its own layer (`bring_to_front`/`bring_forward`/`send_backward`/
`send_to_back`). It does not build its own command: it calls
`ui/canvas/arrange.py::build_arrange_command` — the same seam the Edit menu,
every item's context menu, and the Properties panel's Arrange buttons call —
so the bed-carries-its-plants block and the plant-cannot-go-behind-its-bed
clamp (§8.25) apply identically whether a human or an agent triggers the move.
It raises rather than reporting a false success when the gesture is a no-op
(already at the front/back of the layer, or no overlapping object to step
past for the forward/backward step) — the same refusal-over-silent-success
precedent as `set_parent_bed`. `ObjectRef`/`ObjectDetail.stack_index` is the
read-only counterpart: a 0-based position within the object's own layer,
bottom→top, as displayed — comparable only between objects on the same layer.
**Order note:** `list_objects`, `objects_in_region`, and `get_object` are
documented as returning/reading objects **bottom→top in stacking order**
(layer order, then position within the layer) — the same order
`ProjectManager.snapshot_dict`/`_serialize_scene` now writes them in
(`reversed(scene.items())`, ADR-043) and the same order `stack_index` is
computed from. `get_diagnostics` is explicitly **not** in that order — it
walks the live scene's badge state directly and was not changed by #338.

**Several objects at once (#817, ADR-084 addendum, FR-AGENT-42).** `delete_objects`,
`move_objects`, `group_objects`, `ungroup_objects`, `align_objects`, `distribute_objects` and
`arrange_objects` take a list of ids and are ONE undo step each (`ui/operations/selection.py`,
`agent_api/tools/selection.py`, result `ObjectsWriteResult`). The id list goes through one
resolver (`resolve.resolve_ids`, shared with every package-2 list tool: a list, not empty, no
id twice compared as UUIDs, then `resolve_item`'s group-member, journal-pin and locked-layer
refusals and the duplicate-UUID guard); the body under each operation takes live items and is
the one the GUI's Group, Ungroup, Align, Distribute, Arrange and Delete entries and the nudge
share. A GUI selection can hold items without an id and, in drill-down, group members, so the
GUI never passes ids. Compass facts an agent needs, pinned by
`tests/unit/test_selection_operations.py`: `align_objects` mode `TOP` aligns the NORTH (visual top, max y) edges and
`BOTTOM` the SOUTH (visual bottom, min y) edges (`#1125`), `LEFT` and
`RIGHT` the west and east edges; `distribute_objects` keeps the two outermost objects.

**i18n.** MCP tool/resource/prompt descriptions are an English API contract
(exempt). Only the Settings UI strings go through `tr()`.

**Packaging.** See §7 deployment view — the `mcp`/`uvicorn`/`starlette` stack
needs `collect_submodules` in `ogp.spec`; its distribution metadata comes from
the runtime closure (`installer/runtime_closure.py`, AUD-051/#454). The spec must
NOT walk `mcp.cli`, and must NOT exclude `multiprocessing` (uvicorn imports it).

**US-D2.4/D2.5 — layer addressing and shape/structure creation.** The curated
schema exposes layers as UUID-addressed records (`layer_id`, name, visibility,
lock, opacity, z-order, active flag, and top-level object count);
`layer_names` remains for back-compat. `list_layers` is read-only and open
like the other read tools, while the layer write tools remain behind the D2.0
double gate: `set_object_layer`, `create_layer`, `rename_layer`,
`delete_layer`, `set_active_layer`, and `set_layer_property`. They call
the existing layer commands rather than mutating `scene.layers` directly. The plan georeference is the same kind of stored plan state: `get_georeference` is open like the other
read tools, `set_georeference`, `clear_georeference` and `calibrate_georeference` sit behind the
same double gate and each apply one `SetGeoreferenceCommand` (ADR-086, FR-GEO-05, FR-AGENT-105).
Visibility is undoable; the active layer is session state and therefore the
one layer operation that does not add an undo step. **A locked layer protects
its OBJECTS, and (since issue #365) the lock itself is agent-writable in both
directions.** That is a deliberate reversal of the original D2.4 decision, so
state it plainly: `set_layer_property(layer_id, locked=true|false)` locks and
unlocks through the same `SetLayerPropertyCommand` the Layers panel's own
toggle runs, as one undo step. What is unchanged is the object-level
protection — while a layer is locked, agents may not delete it, move objects
onto it, or edit objects on it — and every one of those guards tests the
layer's **current** lock state rather than a permission bit. Since #1174 the
protection also covers a carried child: a move whose bed, container or trellis
holds a plant on a locked layer refuses (`carries_locked`), a delete or Cut with
`contained_plants="delete"` refuses (`contains_locked`; Cut leaves the clipboard
unchanged), and a paste whose copied object's EFFECTIVE destination layer (the
copied layer, else the active layer when the copied one is gone) is locked
refuses (`layer_locked`); the GUI's mouse drag, nudge, Delete key, Ctrl+X and
Ctrl+V follow the same rules. So "unlock, then
edit" is simply two ordinary undoable calls the user can see and reverse; no
guard had to become conditional, and the tests that pin them are unchanged.
Every refusal now names `set_layer_property(layer_id, locked=False)` as the
way out, because that is the tool the agent actually has. Deleting another
layer also refuses when its replacement would be locked; the command rechecks
that precondition on redo. `set_layer_property` may change visibility and
opacity on a locked layer, because that does not alter its protected
contents.

**Document lifecycle (issue #365).** Two more token-gated tools,
`new_plan(width_cm?, height_cm?, force?)` and `open_plan(file_path, force?)`.
They are gated like `delete_object` — not merely because they mutate, but
because they **replace the open document and can discard unsaved work**, which
is strictly more destructive. Both reuse the GUI's own paths rather than
reimplementing them: `_on_new_project` was extracted into
`_new_project_document`, and `_open_project_file` was split into a raising
`_load_project_file` plus its modal-reporting GUI wrapper, so an agent never has
a `QMessageBox` appear on its behalf. Each **refuses on a dirty plan unless
`force=true`**: the GUI asks the user at that point and an agent cannot, so the
choice is binary. `new_plan` keeps the current canvas dimension for any
argument omitted and **refuses** an out-of-range or non-finite one rather than
clamping. `open_plan` requires an existing `.ogp` file and is deliberately
**not** sandboxed (a loopback-only server grants no filesystem access a local
MCP client does not already have — see `agent_api/exports.py`). Neither is an
undo step: a new or loaded document resets the stack. Both declare
`PlanLifecycleResult`, not `ExportResult` — neither writes a file, and reusing
`ExportResult` made every successful call raise a `ValidationError` while
body-level tests stayed green.

`create_object` now covers the curated GUI roster by canonical geometry
family: circles, rectangles, ellipses, polygons, polylines, and callouts. The
input contract is explicit: centres and extents are centimetres in the native
CAD Y-up scene frame; polygon/polyline vertices pass through unchanged;
polygons also accept a centre plus width/height convenience form; and callouts
retain their stable item id through save/load. The loader's
`ProjectManager._deserialize_item_core` remains the sole construction path,
so agent-created objects and loaded objects cannot acquire divergent defaults.
`HOUSE` creation builds its linked `ROOF_RIDGE` with the shared
`core.roof_ridge` geometry helper and groups both items into one undo command.
`ROOF_RIDGE`, `GARDEN_JOURNAL_PIN`, `GENERIC_TEXT`, and legacy
`HEDGE_SECTION` are deliberately refused with machine-readable reasons;
`list_creatable_types` exposes both the supported roster and these
exclusions. The union of those two sets is drift-guarded against
`ObjectType`, so a new enum member cannot silently become an undocumented
agent capability. No `FILE_VERSION` change is required: the schema additions
are additive and the new item data uses existing serialisation shapes.

**Low-level geometry escape hatches (US-D2.6, issue #330).** The stable read is
`get_geometry(item_id)`, not `get_object(raw=True)`: the latter intentionally
exposes pre-transform serializer storage. `ui/canvas/geometry_inspect.py` runs on
the Qt main thread and reports the same centre semantics as `get_object`, but maps
current polygon/polyline vertices through `mapToScene()`, plus native extents or
radius, rotation, curve/leader data, vertex capability/minimum count, and every
referencing constraint in deterministic `(type, id)` order. The read is
unauthenticated and never mutates or dirties the plan. Locked-layer and journal
objects remain inspectable; group members remain non-addressable because the
rest of the curated object surface addresses only top-level ids.

Four writes share the ADR-036 gate. `set_object_position(item_id, x, y)`
validates a finite, canvas-reachable absolute centre, converts it to a delta, and
enters the same orchestration as `move_object`: logical bed children move with
the parent, plant bed membership is reconciled inside that same move command
(#443), and a reparent is therefore ONE undo step, not a second one.
`set_vertex`, `add_vertex`, and `delete_vertex`
support only the polygon/polyline protocol. Qt-free `agent_api/edits.py` owns
finite/reachable point validation, zero-based index semantics (an append uses
`index == vertex_count`), and the deletion minimum supplied by the item's
vertex-editing protocol (3 for a polygon, 2 for a polyline). Every accepted topology write is
one `AddVertexCommand`/`DeleteVertexCommand`; set is one `MoveVertexCommand`.
Their callbacks are built only by `geometry_apply.py`, which the interactive
vertex commit paths also call. A HOUSE topology change invokes the item's
existing linked-ridge reprojection hook, keeping the ridge attached through
execute/undo/redo without turning the agent operation into a second command.

The coordinate-frame rule has one precision guard: if a `set_vertex` target is
within `1e-9 cm` of the current live vertex, `local_vertex_for_scene()` reuses
the exact current local `QPointF`; otherwise it uses `mapFromScene`. A raw
scene→local→scene inverse at 215° drifted by about `5.7e-14 cm`, so without the
guard an unchanged request could look like a real mutation. The tool then refuses
that unchanged request as a no-op with no command, history entry, or dirty state;
the epsilon is noise detection, not a user snap mode. A moved-then-restored
vertex leaves the serialized object byte-identical.

**Constrained geometry follows the GUI's rules (#825).** D2.6 refused it at
`_agent_require_unconstrained`; #825 removed that perimeter for absolute positioning,
move, resize, rotate, species assignment when it resizes, and the vertex writes. They
run `ui/operations/constrained.plan_constrained`: the edit, then the committed solve of
the affected component with the edited objects held still, checked on a trial and
committed as one step. The check is one residual per constraint
(`constraint_presentation.constraint_residual`, every type including SYMMETRY) measured
before and after: a constraint that held may not end farther off than the larger of
`APPLY_TOLERANCE_CM` and its residual before, plus the solver's noise floor: the
agent's solve drops nothing beyond that floor (`drop_below=0`, `SOLVER_NOISE_FLOOR_CM`),
so no other margin is needed; the GUI's solve keeps its 0.01 cm drop.
A FIXED object, a blocking constraint and an edit that would leave a held constraint out
of tolerance are refused with nothing changed (ADR-036 addendum of #825,
`tests/integration/test_constrained_gui_matrix.py` for the GUI's own behaviour). Arrays, booleans,
trim/extend/fillet/chamfer, align, mirror, and group/ungroup remain a named
follow-up backlog. `delete_object` is the one policy exception and removes
referencing constraints as part of its existing GUI-equivalent delete contract.
Every refusal occurs before command execution, leaving scene, constraints,
undo/redo, and dirty state untouched. No `FILE_VERSION` change.

**Follow-up hardening (issues #353 and #355).** The global GUI/agent history is
one `CommandManager` stack, not a second MCP history. Authenticated `undo` and
`redo` preflight the relevant stack, reverse or reapply exactly one command on
the Qt main thread, and return a `HistoryResult` containing the command
description and the post-call `can_undo`/`can_redo` flags. An empty stack is a
refusal; it is never a successful no-op. Project loading uses one centralized
predicate for serialized document items, so same-scene loads remove old
callouts and Arc/Bezier items as well as the original shape roster. Compare and
dimension overlays keep their explicit controller cleanup, and a broad
`CanvasScene.clear()` is not substituted for that ownership boundary. Agent
`delete_object` additionally refuses duplicate live UUIDs and checks that every
requested target is detached before returning success.

Callout input is validated in `agent_api/creates.py` before the loader receives
it. `box_dx` and `box_dy` remain signed so the GUI's normal above/below/left/
right placement works, but each is finite and bounded by
`abs(offset) <= 2 * max(canvas_width_cm, canvas_height_cm)`, including the
resolved defaults. The MCP wrapper uses a private omission sentinel because
some JSON stacks normalize Infinity/NaN to `null`; explicit null is rejected
rather than silently becoming the default offset. Thus oversized, negative-oversized, and non-finite calls
leave both the scene and undo stack untouched, while normal callouts still
save/load, render, and delete through the existing paths. The benchmark
hardening for #354 is documented in FR-SNAP-06 and ADR-020: one warm-up plus
five samples, with median build/query limits calibrated for shared runners.

**Canvas clamping (issue #380).** Agent writes are clamped to the plan canvas,
joining the GUI, and the earlier "stage an object just off-plan" allowance is
retired. The rule lives once for the canvas-view clamp paths and the agent paths (the mirror tool and the resize handle still carry their own copies — not yet migrated; the properties panel's numeric X/Y now clamps by the same object frame, #1044), Qt-free, in `core/canvas_bounds.py`
(`clamp_shift_within_canvas`, `clamp_delta_within_canvas`,
`rect_intersects_canvas` over `(left, top, right, bottom)` tuples). The GUI's
`CanvasView._clamp_items_to_canvas` / `_clamp_delta_to_canvas` call it, and so do
`GardenPlannerApp._clamp_agent_items_to_canvas` (creation) and
`_agent_apply_object_move` (move / absolute position). It is applied in the
application layer, where live object frames (`scene_frame_tuple`) exist — `agent_api/creates.py` stays
further Qt-free. `create_object` shifts the whole creation group (a HOUSE and its
linked ridge together); a move clamps the item plus any plants it carries, so an
offset that would strand the group is trimmed to the edge. `BackgroundImageItem`
is exempt, matching the GUI. `require_reachable_position` remains only as the
refuse-absurd gross guard and still leaves the scene and undo stack untouched on
refusal. An object already saved off-plan by an older build — which clamping
cannot recover, because the GUI clamp touches only the items being moved — is
made discoverable instead: `ObjectRef`/`ObjectDetail` carry `outside_canvas`
(bounding-box based; an empty canvas never flags) and `get_diagnostics` gains an
`outside_canvas` kind, harvested by the existing
`ProjectManager.diagnostics_snapshot`. `set_vertex`/`add_vertex`/`delete_vertex`
are **not** clamped (they are outside the GUI's five clamp sites) and are covered
by the flag only — a deliberate scope boundary recorded in the ADR-036
addendum.

**Domain-intelligence tools (US-D3.1 #319, US-D3.2 #331).** D3 wrapped domain engines
that already existed and were already Qt-free, and made them reachable. Both slices
add one Qt-free module, `agent_api/domain.py`, holding the pure functions; the
operations (`ui/operations/garden.py`) run them on the main thread through the
dispatcher (`MainThreadBridge.run_on_main`). Three conventions carry across both slices and are
what the next D3 slice should follow:

- **Honest degradation beats a plausible empty answer.** A component that did not
  check something must not report a result that reads as a successful check. D3.1
  returns `spacing_ok`/`soil_ok` as `None` ("not checked", never a fabricated
  `True`) and `overall: "unknown_bed"` for an id that resolves to nothing (never
  `"neutral"`, which reads as "I looked and there was nothing"). D3.2 reports
  `has_plan: false` for "no plan" as distinct from an empty plan, and
  `coverage: "no_frost_dates"` **together with** month-based fallback segments
  rather than an empty segment list.
- **Deterministic ranking with a stable final tiebreak.** D3.1 caps candidates at
  60 and results at 50 and pins identical ordering on repeat calls. D3.2 sorts on
  `(fits_window desc, days_to_maturity asc, species_key asc)`; both are pinned by
  a same-input-twice test *and* a reversed-input-order test, because a suite that
  only re-runs the same order cannot see an unstable tiebreak.
- **`species_key` is derived, never invented (ADR-016).** It is a module-level
  function over a dict (`models/plant_data.py`), not an attribute of a species
  record, and its priority is `source_id -> scientific_name -> common_name` - so a
  bundled plant's key is its **scientific** name. `"beans"` is not a valid key;
  `"phaseolus vulgaris"` is. An implementation that reads a `species_key`
  attribute silently gets `""` for every candidate.

**Machine fields vs display strings.** Across the agent surface, fields an agent
should *branch on* are the English API contract. The tool-side free text (D3.2's
`reasons[]`) is **English and never localised** — ADR-033 makes MCP output an
English contract — so it is documentation, not something to parse. D3.2's
`reasons[]` and D3.3's generated task titles are therefore different problems:
the latter DO cross the boundary translated, and D3.3 owns that decision.
D3.2's `suggest_succession` is the worked example: branch on
`species_key` / `family` / `days_to_maturity` / `fits_window`; `reasons[]` is
prose. Note the asymmetry that makes this necessary - `services/task_generator.py`
and `services/soil_service.py` build their task titles and amendment names with
`QCoreApplication.translate`, because the GUI is their primary consumer, so those
strings cross an API boundary localised. Do not force English at the generator.

**D3.1's companion `name` follows the same rule (issue #410).** `suggest_companions`
returns `species_key` (a stable machine key) beside `name` (a display string in the
user's current UI language, selected from `companion_planting.json`'s `name_de` by
`app/settings.py::active_language()`). Branch on `species_key`, never on `name`. The
D3.1 tool predated the D3.3/D3.4 convention and shipped with the English default; the
fix brought it into line. The generated soil-amendment task titles obey the same rule
(issue #408), with the extra constraint that the task **id** keeps the English data name
so saved task status survives a language switch.

**The D3 localisation convention (US-D3.3 #332 + US-D3.4 #333, decided).** Epic
#237 required one answer across both stories, so this is stated once here and in
the ADR-034 addendum. Every D3 tool carries **two field classes**:

| Class | Fields | Contract |
|---|---|---|
| machine keys | `task_id` / `task_type` / `source`; `amendment_id` / `target_kind` / `fixes` / `reason_codes` | **Stable English.** Part of the API contract. Never localised. |
| display strings | `title` / `notes`; `display_name` / `reasons` | **The user's current UI language.** Explicitly NOT part of the English contract. |

Consequences worth stating because they are all easy to get wrong:

- **The agent layer passes the localised string through; it never translates.**
  The translation stays upstream in `task_generator` / `soil_service`, where the
  GUI already depends on it. `tests/unit/test_agent_d3_localisation.py` pins the
  pass-through *and* the upstream translation separately — asserting only "the
  title changed" would pass even if the wrapper had invented its own translation.
- **Amendment names are data, not translations.** `Amendment.name` / `name_de`
  are bilingual *data* fields, so `display_name` is *selected*. The convention is
  unchanged either way: `amendment_id` never moves with the UI language.
- **`task_type` carries the distinction `source` cannot.** `Task.source` has six
  values — `calendar`, `propagation`, `succession`, `soil`, `frost`, `manual` —
  for seven generators, because both soil generators emit `source="soil"`. The
  amendment and mismatch tasks are told apart by `task_type`
  (`soil_amendment` vs `soil_mismatch`), so **filtering by `source` alone cannot
  select one of them.** A drift guard asserts the tuple equals the engine's set
  in *both* directions (§11.4: a subset-only guard let two values that no
  generator emits through, which made the working value refused and the
  non-working one return an empty list).
- **Hidden statuses match the Tasks tab exactly.** `get_tasks` hides `archived`
  and `dismissed` by default because `ui/views/tasks_view.py` hides those two.
  Hiding only `dismissed` would make the agent a third surface disagreeing with
  the other two about one shared store — invariant 6.
- **Degradation is never silence.** A plan with no geo-location has no frost
  dates, so the calendar and propagation generators produce nothing;
  `coverage: "no_frost_dates"` says so and still returns every other task kind.
  A bed with no soil test gets `coverage: "no_soil_test"`, which means *untested*
  and never *healthy*. An empty list is never the whole answer.

**Soil reads need provenance, not just a reading.** `SoilService.get_effective_record`
applies its documented hierarchy (bed's own latest → plan-wide default's latest →
none) and returns the record alone. For an agent that is unusable: with only a
plan-wide test recorded it hands back the global record *for a bed*, and the
caller cannot tell that from a real bed reading. `SoilStatus.record_source`
(`'bed'` / `'global'` / `'none'`) restores the distinction, and the provider
uses `SoilService.get_effective_record_with_source` to obtain the record, source
and matching history together. The existing `get_effective_record` delegates to
that same resolver. Staleness follows the selected history, including a global
fallback; checking an empty bed history against an old global reading incorrectly
reported it as current.

**D3 transport envelopes and period generation.** `get_soil_status` always
returns `SoilStatusListView.beds`, with one result for a requested bed or all
soil-capable beds when omitted. `get_soil_mismatches` returns
`SoilMismatchBedsView.beds`, keyed by bed UUID, preserving each bed's `coverage`,
`total` and disagreements. Its aggregate coverage distinguishes `no_beds`,
`no_soil_test`, `partial_soil_tests` and `ok`. The soil prompt extracts the
requested bed from both envelopes before rendering; it never treats an envelope
as one bed. Real-client integration tests use `AgentHost.build_dispatcher()` and
call all nine new tools and both prompts over HTTP, including authenticated
writes, refusals and undo. Direct provider tests remain useful but cannot detect
an MCP response-schema mismatch.

`build_plan_state(today, year, actionable_only, include_propagation)` separates
the reference date from the calendar year. Annual agent calendars and explicit
task windows retain inactive dated tasks (`actionable_only=False` at the call
site), then classify urgency against the actual reference date. Cross-year
windows are clipped to each requested year before month bucketing.
`generate_for_date_window` uses one snapshot and the shared generators for the
frost-anchor years capable of overlapping the requested dates, deduplicating
absolute tasks. The range is derived from species offsets and generated
propagation steps: autumn garlic sowing precedes its anchor year, while asparagus
harvest extends three years. Annual calendars use this same path; anchor-year
task IDs remain stable.

**GUI reminder surfaces (#414, ADR-029 addendum).** The Tasks tab and the
planting-calendar dashboard no longer call the generators directly. They call
`task_generator.generate_actionable_for_surface(state)`, which wraps
`generate_for_date_window` and then re-applies the GUI's own listing rule
(`classify_urgency(...) is not None`). Two details are load-bearing and neither is
optional:

- **`actionable_only=False` is passed INWARD.** `generate_for_date_window` builds
  each anchor year with `replace(state, ...)`, so the caller's flag is inherited
  *per anchor year*. Passing the GUI's `True` into it filters anchors out before
  the outer filter ever runs — which is exactly what it did, producing an empty
  Tasks tab and a blank Gantt. The helper passes `False` inward and filters once at
  the edge.
- **Undated tasks pass through, and manual tasks are never urgency-filtered.**
  `classify_urgency` dereferences both dates and `generate_manual_tasks` emits
  undated tasks (`date=None`), so calling it unguarded raised `TypeError` and took
  both tabs down for a plan the agent's own `add_manual_task` creates. Manual
  tasks are additionally merged in from their own generator rather than harvested
  from the date-window pass, because they carry absolute dates and so fall outside
  the date span; their generator documents that a manual to-do is never filtered by
  urgency.

The **Gantt** deliberately uses the *unfiltered* `generate_for_date_window` over
Jan 1 – Dec 31, because a calendar chart is not a reminder list: routing it
through the reminder helper dropped most of the chart. Two entry points, two
declared purposes, neither reimplementing the other. The chart draws the windows
the generators produced rather than re-deriving them from `last_frost` plus raw
offsets — which had made it a second independent implementation of "offset to date" (the callers only *call* `generate_calendar_tasks`, so the old count was high) and the reason it could only ever draw one anchor year.
Absolute propagation overrides instead use their start-date year as the task's
owner year in the shared generator. This preserves one identity across GUI and
agent reads and prevents wider anchor ranges from multiplying one saved step.
Propagation plans use the extracted `build_propagation_plans` calculator
shared with the GUI, preserving seed-packet germination values and user overrides.
Missing frost dates still prevent those plans from being computed.

Amendment display names use `Amendment.display_name(language)` with the app's
language, just as the GUI does; stable amendment IDs do not change. Soil-write
arguments use strict numeric MCP annotations so booleans and numeric strings
cannot be coerced into readings before the domain validator sees them.
An empty amendment list means the engine recommends nothing from the readings
it can assess; it does not prove healthy soil. Existing GUI lab-only records
may have no assessed kit values and keep an unknown health result.

**Secondary nutrients have no health rating, and `None` is the honest answer.**
`SoilService.health_level` rates `ph`, `n`, `p`, `k` and `overall` — its
`ALL_PARAMS` is exactly those five. Passing `'ca'` / `'mg'` / `'s'` **falls
through to the `overall` branch** and returns the whole bed's rating. So
`SoilReading.health_level` is `str | None`, and `None` for a secondary means *"no
rating exists"* — deliberately distinct from `'unknown'`, which means *not
tested*. `overall_health_level` likewise covers **pH and N/P/K only**; the
secondaries do not drag it down. Reporting the overall rating as calcium's would
be a confidently wrong answer, which is the same trap D3.1 closed by reporting
`unknown_bed` instead of a clean-looking `neutral`.

**A rotation rule that looks reusable and is not.** D3.2's
`suggest_succession` must exclude a candidate that conflicts with a crop planted
*earlier in the same succession plan*. `CropRotationService.check_plant_placement`
cannot supply that: it compares the candidate only against `records[0]`, the single
most recent planting record, so it cannot see "tomato after the garlic entry three
slots ago" - and succession entries never enter rotation history at all, since only
the Crop Rotation panel writes `PlantingRecord`s. Succession is several crops in
ONE season; that service models one record per season across years. So the
**cross-year** 3-year family cooldown is reused verbatim via
`get_recommendation(bed_id).avoid_families` (already Qt-free, already feeding
`get_diagnostics`), while the **within-plan** rule is new logic confined to
`agent_api/domain.py`. Calling the existing method would have looked correct,
passed a casual test, and excluded almost nothing.

**Season segments are four, and the no-location fallback is shared.**
`models/succession.py::SEASON_SEGMENTS` is `early_spring`, `late_spring`, `summer`,
`fall` - frost-relative boundaries documented in the module docstring. Segments are
contiguous and inclusive at both ends, so a date exactly on the
`early_spring`/`late_spring` boundary resolves to `early_spring`
(`date_to_segment` returns the first match). A plan with no geo-location has no
frost dates; the calendar-month fallback that handles that lived in
`succession_plan_dialog.py` as a private table, and D3.2 **moved** it to
`models/succession.py` as `compute_fallback_segments`, with
`resolve_season_segments(year, location) -> (segments, are_fallback)` as the single
entry point both the dialog and the agent call. Copying it would have let an agent
and the GUI disagree about what "summer" means for the same bed.

**Settings, the view state, the selection and the sun clock (#824, ADR-084 addendum).** Nine
tools (`get_app_settings`, `set_app_setting`, `get_view_state`, `set_view_state`,
`get_selection`, `set_selection`, `set_active_tool`, `get_sun_clock`, `set_sun_clock`) that no
undo step records. Rules: (1) the only settings an assistant reaches are the rows of
`core/app_settings.ADJUSTABLE`; the partition test requires every `AppSettings` property in
exactly one of adjustable, never-exposed (§8.11.8) or not-a-choice; (2) a View-menu entry is
the view, its tick and (for a saved setting) the setting, changed together by
`app/view_controls.ViewControls`, which both the menu handlers and the operations reach through
`OpContext.view_controls`; a handler maps a refusal to nothing or to its own translated text and
re-ticks the menu from the live state; (3) positions are scene centimetres with y north, and a
fit rectangle is shown by `CanvasView.fit_rect_in_view`, after which `zoom_factor` is the
transform's real scale; (4) the selection is read and written only in
`ui/canvas/selection_controls.py` (the operation contract bars `ui/operations` otherwise), built from
the `select_by_id` pieces; (5) the sun clock is written as one naive wall reading in the plan's zone and is
refused while a camera tour holds it. To test such a tool: assert the view, the menu tick and the
saved setting after the tool AND after `action.trigger()`, centre on a known object and check the
visible rectangle contains it (and that the y-mirrored point is outside), and run every registered
tool type through `set_active_tool`.

**The 3D workspace by remote control (#835, ADR-084 addendum, FR-AGENT-87 to 92).** The 3D tools (`agent_api/tools/view3d.py`) run the operations the pane's own controls run (`ui/operations/view3d.py`; the controls reach them through `Workspace._run_operation`). One guard, `_engine`, asks `capture_blocker()` (without `for_agent`) and refuses with the blocker's code and the ready-made sentence of `workspace_capture.BLOCKERS`, never by calling a setter that silently does nothing without an engine; a view that is only `warming_up` still takes controls, a picture waits. While a tour writes a file (`capture.recording_file`) every other 3D tool refuses `recording`. A write of the shared sun clock (`set_sun_clock`, `set_3d_years_ahead`, starting a day sweep) is refused, as `tour_recording`, by one predicate (`view3d.tour_holds_clock`): while a recording writes a file or a tour holds the clock (`capture.held_reading()`), a preview that moves the date or time included, because the tour puts the owner's reading back when it ends, over the change (#824 with #835); a preview of a plain flight holds nothing. The owner sees a file recording whoever started it: the pane's `RecordingNotice` shows its progress and a Cancel that runs `cancel_3d_recording`, a refused pane control points at it, and an agent may not hide it behind another tab. A GUI-only parameter keeps an owner's path where the agent's must differ: Save Photo's `while_busy`, Ctrl+2/3's `hide_recording`, Zoom In/Out's `zoom_at_cursor`. `set_workspace_mode` also brings the Garden Plan tab forward (`OpContext.show_plan_tab`): `set_mode` alone leaves every picture refused as `not_open`. A tour is NOT moved off the main thread (`agent_api/network.fetch_off_main` is for blocking requests): the recorder is an event-loop-paced `QObject`, `record_3d_tour` starts it and returns, and `get_3d_state` reports its progress and how it ended (counts and an outcome, never the writer's message, which names the file). Testing: the default tier runs the real workspace on the stand-in engine (the `Rig` of `test_directors_cut.py`, and the parity scenarios swap `Workspace.engine_factory`); the real engine's pictures are the render tier (`test_agent_3d_control_render.py`, §8.10.8). The 3D engine does not run under the offscreen platform: a test there proves the refusals, not a picture.

## 8.20 Solar Coordinate Discipline (Phase 14 sun/shade)

The one rule: **do all solar/shadow math in scene centimeters, once, and
flip nothing.** Scene coordinates ARE the CAD coordinates the user sees —
+x = East, +y = North (ADR-002; `ogp-qt-cad-reference` §1 owns the
reconciliation with Qt's abstract Y-down description). Only pixel-facing
surfaces (render/export/minimap) apply a Y-flip, and they already do it
themselves (`render_scene_region(y_flip=True)`).

**From compass azimuth to scene vector.** Azimuth `Az` is a compass bearing
clockwise from true north, so the sun's horizontal direction in the scene
frame is `(sin Az, cos Az)` and the shadow extends opposite:
`d_scene = (−sin Az, −cos Az)`. Shadow length is `L = h / tan α`
(`core/shadow_geometry.shadow_length_cm`, geometric elevation, flat ground).

**The plan's north is a second angle (#663, ADR-037 addendum).** A plan may
have true north at an angle to its drawing; `north_angle_deg` is that angle,
clockwise from plan-up. Every solar consumer maps the compass bearing once:
`Az_scene = core.solar.scene_azimuth(Az, north) = (Az + north) % 360`, then
applies the formula above unchanged. With north at 45° a sun due east
(`Az=90`) is at scene bearing 135° and its shadow points up-left. Do not rotate
any item: the offset belongs to the frame. The 2D overlay, the heatmap's
samples, the plant sun-exposure diagnostics, the 3D light (`SunState.scene_azimuth_deg`,
from its compass bearing and the plan north), and the 3D sun path/compass all use the
same helper; the PDF arrow applies the same angle as a painter rotation. The 3D night's
moon (#806) is a compass bearing from `core/lunar.lunar_position` carried in
`SunState.moon`; `SunState.moon_direction_scene` maps it through the SAME
`scene_azimuth` with the sun's own north angle, and the night sky's celestial axes
(`look.NightSkySpec.star_axes`) are turned by the same angle — so north and the southern
hemisphere are handled by construction, never by a moon-specific sign. A second sign
anywhere is the classic bug in a new coat. The angle is
additive plan metadata (`FILE_VERSION` unchanged) and is part of
`ExposureSnapshot`, so a heatmap for the old north cannot pass as current.

**Worked example (oracle-pinned).** Berlin 52.52N/13.405E,
2026-06-21 12:00 UTC → α = 59.29°, Az = 203.74°. `sin Az = −0.4025`,
`cos Az = −0.9154` → `d_scene = (+0.4025, +0.9154)` — mostly **north**,
slightly east (early-afternoon sun just west of south → shadow falls NNE).
A 100 cm object casts `L = 59.4 cm`; its tip sits at
`base + 59.4·(0.4025, 0.9154)`.

**In a rendered image** (`y_flip=True`, §8.19 formula
`px_y = image_height_px − (y_cm − region_y_cm)·px_per_cm`): the northward
tip has the *larger* scene-y → the *smaller* pixel-y → nearer the image
top — exactly where North renders. Consistent, not a paradox.

**The classic bug** is "correcting" the y-component a second time at some
item-construction or render boundary — that double flip mirrors every
shadow south. The binding pixel test in
`tests/integration/test_shadow_overlay.py` renders the live scene and
asserts the tip lands at the formula-predicted pixel; if a change mirrors
shadows, that test fails before any human has to eyeball a canvas.

**A caster has a base (Phase 17 L1.6, ADR-037 addendum).** A shadow caster
is a solid `footprint × [base, base + h]` —
`core/shadow_geometry.ShadowCaster(footprint, height_cm, base_cm)`. With the
sun at elevation α its ground shadow is the footprint projected from the
base, swept on to its projection from the top:

    S(F, b, h) = { p + t·d : p ∈ F,  t ∈ [b / tan α, (b + h) / tan α] }

that is, the ground shadow `S(F, 0, h)` moved `b / tan α` along `d_scene`.
The tip — and the near edge — lie `b / tan α` further from the sun; the
ground between the footprint and the near edge is shaded by what the caster
stands on, which is a caster of its own. `base_cm` is 0 for everything on
the garden floor and the **soil surface** for a plant that is linked to
(`parent_bed_id`) AND stands inside a soil container with a height —
`core/object_height.standing_base_cm`: 2 cm under the rim of a bed (an
assumption: a bed has no fill in the plan), AT the height of a container
(its height is its fill height). The link alone never lifts: it is
bookkeeping the app does not keep geometric, so a plant whose centre is not
inside its parent's shape stands on the ground (§8.29.6 "Base stacking").
Worked example: a 60 cm perennial on the soil of a 40 cm raised bed (base
38), α = 35° → the tip lies `(38 + 60) / tan 35° = 140.0 cm` beyond the
plant, 54.3 cm further than from the ground (85.7 cm) — and no longer inside
the bed's own 57.1 cm shadow. **One walk makes the casters**
(`collect_identified_casters`, which keeps each caster's owner for the per-plant
sun estimates of §8.27; `collect_shadow_casters` flattens it): the overlay, the
heatmap and those estimates all come from it, and the
3D records take `transform.base_cm` from the same
`ui/canvas/footprints.item_base_cm` (§8.29.6) — a drift guard counts the
callers and the consumers of `compute_scene_shadows`. A caster is a
`ShadowCaster` or an exact `(footprint, height)` pair; any other shape is a
`TypeError` (`caster_fields`), so nothing but a `ShadowCaster` can carry a
base. A caster on the ground takes the unchanged integer path: the released
v1.29.10 functions, kept as a test oracle, give identical results on any
platform (`tests/unit/test_shadow_caster_base.py::TestTheGroundPathIsTheReleasedCode`),
and `tests/integration/test_shadow_caster_golden.py` pins the absolute
numbers — bit for bit on win32, where the fixture was generated; structure,
±2e-3 cm and areas on Linux (ADR-037 addendum, decision 3). The closed-loop
defect this section used to leave open is fixed (#444): `polyline_footprint` of a
CLOSED polyline still returns an outer ring and a hole — that is the offset's
answer, and the 3D records keep reading it — but the 2D caster walk now repairs
the item's ring set into ONE region before the sweep
(`core.shadow_geometry.shadow_region`: the hole is bridged by a zero-width
slit, a self-crossing outline is split into its lobes). The shadow of a fence
drawn as a closed loop is its stroke, not the slab it encloses: measured, the
10 m × 8 m loop of the reproduction went from 888,037 cm² of shade to 174,526.
ADR-037 addendum "one caster's ring set is one REGION", PF-DOM-28. The self-crossing half is bounded at `MAX_REGION_VERTICES = 256` (a crafted 16,384-vertex outline pays no `SimplifyPolygons` on every walk) and the hole half is not.

**Recompute discipline** for canvas-scale overlays (shadow overlay,
heatmap): precompute on change — `scene.changed` debounced (150 ms) +
`stack_changed` for repaint-less metadata edits — cache the result, and
let `paint()` only draw the cached path. Guard every timer start with
`contextlib.suppress(RuntimeError)` (#230).

**What is painted with the sun study** (#794, #793; §8.9.18): the hours-of-sun
map has a key — over the viewport on the canvas, a scene item in a picture — and
its hour labels are labels of the plan; while a map is shown the time-of-day
shadows are solved but not painted (`SunShadowController.set_map_shown`: the map
is translucent, and a shadow of one instant under it reads as fewer hours); the
shadow's soft edge is a blurred field, not strokes. The map's fill is bilinearly
interpolated inside each 10 cm cell (`HEATMAP_UPSAMPLE`, #852), uploaded to a
`QPixmap` (stored premultiplied by Qt) and drawn with smooth scaling
(`SmoothTransformation`): at 400 % a cell is a smooth field without blotches or
stair-step blocks (the overlay bitmap's own draw adds ~0.5 ms on the family garden
at fit zoom; rebuilding the image when the map changes is separate, and contour and
label repaint overhead stays tracked on #852).
An hour label keeps a 1.3× clearance when its place is chosen, so a fixed-pixel
label stays off an object's edge when the plan is zoomed out up to 1.3× the
nominal fit. The sun-mismatch
badge paints a theme-contrasting backing (`core.legibility.halo_for` of the
active theme's accent) under its warning triangle (#852): the icon asset stays
on the theme's accent sentinel, the sun's middle stays transparent, and the
backing keeps the warning readable on a green crown in both light and dark themes.

**Threaded canvas-scale computation** (US-E4 heatmap; the pattern for any
seconds-scale analysis): snapshot plain data on the GUI thread
(`collect_exposure_snapshot` → `collect_identified_casters` — never live QGraphicsItems across threads),
run a `_WeatherFetchWorker`-shaped `QThread` whose results come back via
signals, paint only `QImage` in the worker (`QPixmap` is GUI-thread-only;
the QImage license is pinned by a 2-thread smoke test), recompute **on
demand only** (a button — never `scene.changed`), and **join the worker
before teardown** (`shutdown()` from `closeEvent`): a `QThread` destroyed
while running aborts the interpreter (#230 class).

**The 3D frame.** The 3D view (the workspace's 3D pane, §8.29) adds ONE more mapping,
applied exactly once, at the engine adapter: scene `(E, N, up)` → engine `(x = E, y = up,
z = −N)` (`core/scene3d/frame.py`, numpy; determinant +1, so triangle winding survives). The
adapter applies it when it uploads a mesh or a pose (`core/scene3d/interleave.engine_buffers`,
`ui/view3d/quick3d/adapter.py`, §8.29.2); nothing else converts a coordinate — not the QML, not a
builder. All mesh math stays in the scene frame, and in the item's local frame beneath it
(§8.29.1), in the Qt-free `core/scene3d/` package; only `ui/view3d/quick3d/` may import Qt Quick
3D (an AST scan over the whole tree). The key light travels along −sun vector
(`SunState.direction_scene`, from `core/solar`), so its ground projection is exactly opposite
the 2D shadow direction — pinned by unit tests — and the engine's shadow covers the ground the 2D
shadow covers (IoU ≥ 0.85 at 15° / 35° / 60°, FR-3D-LOOK-06, on the render tier). If the 3D light
and the 2D overlay ever disagree, a test fails first. (The same single mapping drove the US-E6
viewer on Qt 3D, ADR-038; Phase 17 replaced it, ADR-048.)

**One simulation clock (Phase 17 L1.0, ADR-053).** Every sun- or growth-dependent view reads ONE moment, `GardenPlannerApp._sim_clock` (`core/sim_clock.SimClock`, Qt-free). Two time frames, never mixed:

- **`plan_date`** is the user's LOCAL calendar day: the growth date of shadows, heatmap and 3D. It is *stored as the user picked it*, never derived from an instant. A day taken from a UTC instant is not the user's day: the overlay used `utc.date()` and named another day than the heatmap after local midnight east of UTC. Even a *local* day read back from an instant fails inside a spring-forward gap that straddles midnight (America/Nuuk), so UI writers hand the clock a **naive wall reading** — the toolbar's `datetime_changed` carries one (PF-DOM-22).
- **`utc`** is derived from the stored wall-clock reading and is what `core/solar` takes. PEP 495 `fold` keeps the repeated DST hour exact.

Writers call `set_datetime` / `set_date` / `set_time_of_day`. The clock emits `date_changed(plan_date)` only when the date moved (heatmap stale rule, 3D regrow), then `instant_changed(SimChange)` (overlay re-solve, toolbar mirror, 3D light). A time change can never fire `date_changed` on a wall-reading write: the stored date is the one given. Channels are Qt-like in two respects: a bound method is held weakly (no owner ↔ clock cycle), and every listener runs, with the first error re-raised after the last. Writing the clock from a listener raises. They are **not** Qt-like in a third: nothing disconnects a destroyed QObject. A Qt subscriber disconnects in its own teardown and never connects a bound signal's `emit` (ADR-053 decision 4). A two-way view, like the toolbar, writes back only the fields that changed. New consumers (the L1.3 workspace, L2's day sweep, L5's playback) subscribe; they never keep a private copy of the moment. Plan dates are limited to 1971–2999, because Windows' system-zone conversion raises `OSError` near the 1970 epoch and during 3001.

## 8.21 Icon System (#279, ADR-039)

### 8.21.1 The contract

All chrome icons (main/constraint toolbars, gallery category chips, every
menu action and submenu title, status-bar segments, dashboard tabs, panel
and dialog markers — since #310 the whole chrome, see 8.21.5) live in
`resources/icons/ui/` on one binding contract:
`viewBox="0 0 24 24"`, root `fill="none" stroke="currentColor"
stroke-width="2"` with round caps/joins; colors restricted everywhere to
`none`, `currentColor` (the primary line) and the **accent sentinel
`#3D8B37`** (replaced with the theme's `accent` at render time; it equals
the light-theme accent so raw files preview correctly in editors). No
`<text>` (i18n rule — icons are language-neutral), no rasters, no
`<style>`/`<defs>`/`<g>`. Vendored glyphs come from Tabler Icons (MIT,
pinned release — `PROVENANCE.md` + `LICENSE-tabler-icons.txt`); the rest
are bespoke. The binding house-style contract and the add-an-icon
checklist live in `resources/icons/ui/README.md`.

### 8.21.2 The provider (`ui/icons.py`) — the ONLY render path

QSvgRenderer resolves `currentColor` to **black**, never the palette —
the reason the legacy set carried baked hex overrides (§11.4). The
provider substitutes the active theme's colors into the SVG text BEFORE
rasterizing (`get_icon(name, size=24, color=None)` / `get_pixmap`),
renders at devicePixelRatio (crisp at 125/150 % Windows scaling; the dpr
is part of the cache key, so mixed-DPI monitors stay sharp), adds a
fully-grayed Disabled variant (both tokens → `text_disabled`), caches per
`(name, size, dpr, tint, accent)`, and returns `None` for unknown names so
every caller's text fallback keeps working — for `QAction`s and buttons that
still carry text; the pixmap-only labels of #310 (status bar, collapsible
chevron, crop-rotation status, constraint type) show an empty label instead,
which is why the code→file gate exists. Category chips pass their
muted identity tint (`theme.CATEGORY_ICON_TINTS`) as `color`.

### 8.21.3 Refresh protocol (theme switch without restart)

A theme listener registered at import clears the provider cache on every
`apply_theme()`; the propagation walk (§8.4.3) then calls
`refresh_theme_icons()` on the three toolbars — buttons re-request icons,
`gallery_data.refresh_icon_thumbnails` re-renders icon-derived gallery
thumbnails (species/texture art is theme-neutral and untouched), each
`CategoryDropdown.refresh_thumbnails()` re-pulls the labels of the tiles it
has already shown (§8.21.7) — and on the
main window (tracked `_icon_actions` menu replay; since #310 also
`_icon_labels` for status-bar pixmap labels, `_tab_icons` for the dashboard
tabs and the frost badge's last state) and on every panel/widget that
exposes its own `refresh_theme_icons` (layers panel rows, weather card,
calendar dashboard + propagation detail, plant-search filters and rows,
collapsible panels, sun-sim toolbar, constraint rows, journal/companion
rows, season manager, succession notes, the 3D window). **Rule (#310 review):
a widget that bakes a provider pixmap or icon at construction MUST expose
`refresh_theme_icons` — the text glyph it replaced followed the palette for
free, a baked pixmap does not.** Widgets constructed after the switch simply
call `get_icon()` fresh. The properties panel
opts in with a DEFERRED full-rebuild hook (singleShot(0) — never rebuild
form widgets inside the walk that invoked the hook; the #200 focus guard
still protects a focused field).

### 8.21.4 Gates & how to add an icon

`scripts/normalize_icons.py` (deterministic canonicalizer — idempotence
is itself a check; `--check` for CI drift) and
`scripts/check_icon_conformance.py` (contract + PROVENANCE cross-check in
both directions), pinned into pytest by `tests/unit/test_icon_conformance.py`;
end-to-end rendering on both themes + app wiring + live-switch re-tint by
`tests/integration/test_icon_system.py` (§8.10). Adding an icon: vendor
from Tabler (note glyph + release) or author bespoke at 24×24 → run the
normalizer → add the PROVENANCE entry → reference it by name in code →
gates green. **No provenance entry, no merge** (asset-forge discipline).
Since #310 a code→file gate (`tests/unit/test_icon_names_referenced_in_src.py`)
also fails when a literal icon name in `src/` (provider calls, the app's
`_set_action_icon` / `_make_icon_label` / `_set_tab_icon` helpers, `.get(…,
"fallback")` literals, the panels' lookup tables, the toolbar rows and the
built gallery) has no file — the drift that had `properties_panel.py`
requesting a non-existent `lawn.svg` for months.

### 8.21.5 Comprehensive coverage (#310, Package 3c)

Everything the user sees as an icon goes through the provider — there is no
second class of "text glyphs that look like icons". Concretely: every menu
action and submenu title in all six menus (per-format Export glyphs, the
Align/Distribute and Auto-Save submenus, Plants/Garden/Help residue), the
status bar (a 14 px pixmap `QLabel` in front of every segment, tooltip'd,
tracked in `_icon_labels`; the sun-hint icon follows the hint's visibility
via an event filter), the dashboard tabs (`setTabIcon`, tracked in
`_tab_icons`), the frost badge (icon tinted with `on_status`, state kept so
the theme walk re-applies it), the View menu's grouped submenus (Snapping /
Overlays) and the direct 3D View action (ADR-062 removes the former
Sun & 3D submenu and its redundant shadow/simulation toggles), the
layers panel (eye/eye_off/lock/lock_open tinted accent / text_secondary /
warning), the constraints panel (a type-icon column reusing the constraint
toolbar's glyphs; row text is now "A – B   detail"), seed viability, task /
calendar urgency (painted themed dot — a `QPixmap` drawn with `QPainter`, not
a font glyph), go-to arrows, plant-search type filters (`QCheckBox.setIcon`),
weather (condition map returns provider icon NAMES; the widget renders them
and re-renders its last forecast on theme switch), journal photo marker,
companion star, collapsible chevron/info, season manager status, the
sun-sim and soil-overlay toolbars, and the theme's spin-box arrows (path
SVGs — a `<text>` glyph depends on the system font). What deliberately stays
text: arrows inside sentences ("File → Set Location", "A → B: reason",
"pH 5.8 → 6.5" — named exceptions in the static guard, which scans every
string constant — f-string parts and escapes included — of every module
under `src/`, with a named list of exception files), canvas TEXT (dimension prefixes "↔ 1.20 m", the constraint tools'
on-canvas preview labels "≡ H (same Y)" / "⊙ On Circle" / "⦿ Coincident",
the succession badge's bullets — drawn in the app font on the canvas, not
chrome; the one emoji among them, "🔒 Fix in place", is gone because emoji
glyphs are font-dependent), the update banner's external-link arrow ("What's
new ↗", typography), and the combo separator rows ("── Paths ──"). Radio
groups (Theme, Language, Auto-Save intervals) carry the icon on the submenu
title only. The 3D window's Refresh/Walk toolbar, the crop-rotation status
prefix and the constraint rows' delete "×" were the last text-only
controls; all are iconized.

### 8.21.6 Browsing a category popup (#951)

The category popup uses the anchor's screen work area and opens where it
has room for at least one results row. Search and trait chips stay above
the scrollable results. The chips wrap into fewer columns on narrow
screens and scroll independently when the work area is short. The same
thumbnail buttons are packed into the first available rows on every filter
edit, then the results return to the top. An empty result has a status label.
Reopening starts a new browse session with both filter types cleared.

### 8.21.7 Gallery thumbnails are rendered on first use (#1057)

`build_toolbar_categories()` builds every gallery item, but a sprite picture
(plant category, species, furniture, infrastructure, the painted pergola and
string lights) is a `thumbnail_factory`, not a pixmap: the first read of
`GalleryItem.thumbnail` renders it and keeps it. A dropdown tile reads it in
its first `showEvent`; the global search reads it when the item first appears
in its results; a drag reads it when it starts. Themed icons and the cheap
texture and colour tiles stay eager. Measured offscreen (mean of 8 builds after
one warm-up, `GardenPlannerApp()` on one machine, read the ratio):

| | `GardenPlannerApp()` build | First open of a dropdown | Later opens |
|---|---|---|---|
| Eager (before) | 0.729 s | 1 to 16 ms | 1 to 35 ms |
| Deferred | 0.133 s | 1 to 140 ms (Flowers, 29 tiles) | 1 to 5 ms |
| Deferred, pointer rested on the button first | 0.133 s | 1 to 5 ms | 1 to 5 ms |

The pointer entering a category button puts that category's deferred pictures
at the head of the toolbar's ONE prefetch queue (`CategoryToolbar._queue_prefetch`).
One zero-interval `QTimer` per window renders one picture per event-loop turn in
total, however many buttons were hovered (at most 5 ms for a sprite; the
pergola's first picture costs about 70 ms when its painter module is not
imported yet, which the main window imports at start). Hiding the toolbar, or
closing its window, stops the timer and drops the queue; the next hover queues
again. The hover itself costs under 0.2 ms, and a button's event filter is
removed once its category is fully rendered. A tile still renders whatever the prefetch has not reached when
it is first shown, so a keyboard user, or a click within the first few turns,
pays the first-open cost of the table's second row. The first keystroke in the
global search renders the pictures of its first results (at most
`MAX_RESULTS`) in `_ResultsPopup.populate`, the same kind of one-time cost.

`--selftest` checks the gallery in the frozen bundle (`main._selftest_gallery`,
the #277 rule): the start-up smoke drew every thumbnail before the deferral and
draws none now. A non-null picture proves nothing, because a missing species
file falls back to its category's sprite and a missing furniture file to a
coloured circle. So each item carries the `sprite_path` the gallery maps for it
before any fallback, and `gallery_data.bundled_sprite_problems` checks that each
mapped file exists and is a valid SVG, and that a species drawn with a category
sprite is listed in `GALLERY_CATEGORY_FALLBACKS` (Miscanthus and Windmill Palm,
#940). Then the block reads every picture, the painted ones included. A sprite
missing from the bundle fails `--selftest`, and so the release.

A tile whose factory raises logs the error, shows "?" and tries again on its
next show; the idle prefetch leaves such an item to the tile. The search row
and the drag read through `gallery_data.safe_thumbnail`, which logs and gives
the "?" picture (`question_mark_thumbnail`) instead of an error dialog. The
selftest reads `thumbnail` directly and stays strict.

A process-wide cache of the rendered sprites was measured as well and not
added: after the deferral a window build renders no sprite at all, and the
product builds one window, so a cache only helps a second window in the same
process that opens its dropdowns (opening all 11 in such a window: 0.615 s
without, 0.038 s with). A cache key would have to name file, size, device pixel
ratio and theme; the deferral needs no key. PF-UI-44 holds the refresh rule.

## 8.22 Plant Sprite Pipeline (#281, ADR-040)

### 8.22.1 One generator, 123 artifacts

Every SVG under `resources/plants/{species,categories}/` is produced by
`scripts/generate_plant_sprites.py` — a seeded, deterministic generator whose
recipe tables (archetype + palette + signature features per species) are the
actual source of the plant art. Since Phase 17 L1.7 the tables themselves live
in `core/plant_art/recipes.py`, shared with the 3D plant builder (§8.22.4); the
script keeps the drawing code. The committed SVGs are build artifacts:
`--check` and `tests/unit/test_plant_sprite_conformance.py` fail on any byte
drift, which also makes hand edits impossible to land. The binding style
contract lives in `resources/plants/README.md` ("Lush Sprite", user-approved
2026-07-26): shingled leaf rings, per-leaf tip→base gradients, occlusion
under every leaf, glossy fruit / chunky bloom clusters, signature
recognition cue per species. Ball-shaped canopies/mounds use **dome
foreshortening** (manual-test refinement on PR #282): leaves are largest at
the crown and radially compressed + denser toward the rim —
`sqrt(1-(rho/R)^2)` per fixed dome latitude, leaf count from the ring
circumference — so the canopy reads as a sphere seen from above. Flat
growth forms (rosettes, grass tufts, narrow-leaf cushions like lavender)
are exempt from the foreshortening: their outer leaves really are the big
ones. Star-form archetypes were reworked in the same manual-test round:
conifers are interleaved serrated branch-whorl layers (not a flat
thin-leaf star), grass/fern species are fields of clumped tufts over a
dark grounding mass (not a single center starburst), and alliums/corn are
dense double-layer fountains. The on-canvas hedge (HEDGE_POLYGON) fills
with `resources/textures/hedge.png`, regenerated in the same leaf language
via `scripts/generate_asset_forge_textures.py` (tileability-gated) — the
`hedge_section.svg` sprite only serves the plant category + legacy
rectangles. Independent of archetype, SMALL leaves everywhere (length < 12 units)
drop their frilly occlusion underlay and vein lines — a byte-budget
optimization that is visually invisible at canvas scale but does slightly
simplify e.g. rosette outer rings (visible on the sign-off contact sheet).

### 8.22.2 The two invariants

**Rotation safety**: `core/plant_renderer.py` rotates each plant by a stable
per-item random angle, so sprites are top-down with radial shading only
(light from straight above) — never a baked light direction.
**QtSvg subset**: QSvgRenderer ≈ SVG 1.2 Tiny — linear/radial gradients,
opacity, transforms, stroke-linecap; no filters, masks, clipPath, CSS or
text (enforced by an element/attribute/color **allowlist walk** over the
parsed tree in the conformance gate). The one geometry
exception: `hedge_section.svg` keeps its legacy rectangular viewBox
`10 25 80 50`.

### 8.22.3 Changing a sprite — the loop

Edit the recipe → regenerate → **visually review with the real engine**
(QSvgRenderer offscreen grids at 256/64 px — see the `ogp-asset-forge`
skill's "SVG sprite forge" section; never judge by XML or a browser render)
→ run the two gates (`test_plant_sprite_conformance.py`,
`tests/integration/test_plant_sprite_rendering.py` — the §8.10 test renders
every sprite to visible pixels through `render_plant_pixmap`, including
tint, rotation and the 16 px growth-model size) → owner sign-off on a
contact sheet for style-level changes. The recipe is in
`core/plant_art/recipes.py`; a new species additionally needs its names in
`SPECIES_SPRITES` (`core/plant_art/resolve.py`) — and both edits reach the 3D
view as well (§8.22.4).

### 8.22.4 One recipe table for 2D and 3D (Phase 17 L1.7, ADR-059 addendum)

`core/plant_art/` is the Qt-free, standard-library-only home of everything that
says what a plant looks like (an AST scan in `tests/unit/test_plant_art.py`
pins the import rule). Standard-library-only is a rule about the package's own
source files, not about importing them: `import open_garden_planner.core.plant_art`
runs `core/__init__.py`, which loads PyQt6 for other `core` modules. The sprite
generator therefore executes `recipes.py` **by file path** (`_load_recipes`) and
still runs on a Python without Qt, as it did when the tables lived in it — a
test runs it with PyQt6 and numpy blocked. (The first version imported the
package by name; it produced the same bytes and needed Qt for the first time.)

| Module | Holds | Read by |
|---|---|---|
| `recipes.py` | `PALETTES`, `FRUITS`, `FLOWERS`, `SPECIES`, `CATEGORIES` (moved verbatim, order included), `palette_key(recipe)`, `FEATURE_KEYS`, `ARCHETYPES` | the sprite generator (by file path); the 3D plant builder |
| `resolve.py` | `SPECIES_SPRITES`, `CATEGORY_SPRITES`, `DEFAULT_CATEGORY`, `PLANT_KINDS`; `resolve_sprite(kind, species, category, available=…)`, `resolve_recipe`, `recipe_for` | `core/plant_renderer`; the 3D plant builder |

**One rule decides a plant's sprite.** `resolve_sprite` is the 2D resolution,
corrected in #446: the species sprite (the species string normalised - lower
cased, blanks collapsed, `-` and `_` read as blanks - and matched as a WHOLE
name or alias: the name itself, else a key whose every word is a word of the
name, else a key that holds every word of the name), else the sprite of the
plant's category, else the sprite of its object type's default category. `available` says whether a candidate exists — the renderer
passes "the SVG file exists", the 3D builder "the tables hold a recipe"; a
candidate that does not exist is skipped and the next rule applies. Kinds and
categories are plain names (`"TREE"`, `"PALM"`): `core/object_types` imports Qt.

The rule was extracted, not improved - and then it WAS improved (#446): the
substring match is gone, and a name is matched as a whole name or alias. A
whitespace-only species is no species (it takes its category's sprite), "Melon"
is no longer the eggplant's, and "Petroselinum crispum" is the parsley's. What
survives is pinned in `tests/unit/test_plant_art.py`: "Lemon Balm", "Bean
(Bush)" and "Sweet Potato" still take a fruit or vegetable sprite, because their
names contain a whole word that is another plant's name - a curated alias table
would fix them and was declined. The golden
(`tests/fixtures/plant_art/sprite_resolution_golden.json`, 1,966 answers) is
regenerated from the rule, and the rule it replaced is kept as `legacy_resolve`
in the golden's generator. Changing the rule changes what users see on the plan.
What the 3D view builds for a plant is the recipe of the sprite the plan shows;
if the sprite is wrong, fix the rule here, once.

**The same rule on the same inputs.** One rule is half of it; the 2D renderer
and the 3D builder must also hand it the same three things: the item's type, the
item's OWN species string exactly as it is (`item.plant_species` — not stripped,
and not the species data's name) and its plant category. The record carries
that string as `params["sprite_species"]` for this purpose alone. The first
version of the builder resolved from `species_name`, which prefers the species
DATA's common name — and a gallery Pumpkin, whose bundled data is named "Winter
Squash", was drawn as a pumpkin and built as a squash (PF-L3D-01). A species
ASSIGNED from the plant database writes the item's string (#445), so the
assigned species is the one both views draw and build.

**The golden has a generator.** `scripts/make_sprite_resolution_golden.py` keeps
the rule statement for statement, with the question list; `--check` regenerates
the 1,966 rows, and `--differential` holds the production rule AND the renderer
(with `Path.exists` patched) against that copy with sprite files missing — each
of the 123 in turn, random sets, all species, all categories: 481,096
comparisons, none different. The rule #446 REPLACED is kept there as
`legacy_resolve`, and `--legacy-diff` prints what the change did to every case
(74 answers over 37 names). With every file
shipped, nothing else ever asks whether a file exists: dropping the renderer's
`available=` survived 3,048 tests until the missing-file cases were written.

**Byte identity on Windows.** With `core.autocrlf=true` the SVGs in the working
tree end in CRLF, so a raw byte diff of the generator's output against the
files on disk reports all 123 as different. The committed blobs are the
reference (`git cat-file blob HEAD:<path>`); the conformance gate compares
text, which is newline-agnostic.

## 8.23 Object Sprite Pipeline (#308, ADR-042)

### 8.23.1 One generator, 25 artifacts

Every SVG under `resources/objects/{furniture,infrastructure}/` is produced by
`scripts/generate_object_sprites.py` — a seeded, deterministic generator whose
`MATERIALS` anchor table + material primitives + one builder per object are
the actual source of the furniture/infrastructure art. The committed SVGs are
build artifacts: `--check` and `tests/unit/test_object_sprite_conformance.py`
fail on any byte drift, which also makes hand edits impossible to land. The
binding style contract lives in `resources/objects/README.md` ("Lush Object"):
rim-dark → crown-light shading per part (symmetric linear gradients across a
part's short axis, radial for round parts), occlusion halos where parts
stack, material micro-detail (plank gaps + grain + knots, brushed-metal crown
line, weave hatch + puff shading, ripples + caustic sparkles, granular clumps),
gloss on glossy materials. The primitives are reusable building blocks —
`plank`/`wood_surface`, `disc`/`ring`, `fabric`, `metal_bar`, `glass_pane`,
`water_fill`, `granular_fill`, `glow`/`flame`, `frame_box` — so a new object
is typically 20–40 lines composing them; rings are two-subpath paths (nonzero
winding) and circle-clipped planks are computed analytically because QtSvg
has no clipPath. A LINE object has no sprite: a sprite fills a box, and a line has no
width to fill — the string of lights (L5.4) stretched its 400 × 30 art across a 3 m deep
rectangle in the owner's manual test. Its picture is painted along the line by the canvas
(`ui/canvas/items/string_lights_paint.py`), from the same layout as its 3D model.

### 8.23.2 The three invariants

**No baked shadow / light from above**: furniture rotation is USER-controlled
(unlike the plants' stable random rotation), so a baked directional shadow
would rotate with the object and double the item-level painted shadow
(`GardenItem.SHADOW_OFFSET`, View › Shadows). The gate pins the legacy
`#00000020` shadow's absence. **QtSvg subset**: same allowlist discipline as
§8.22.2 (elements/attributes/colors walked over the parsed tree; `fill-opacity`,
`stroke-linejoin` are additionally allowed here). **viewBox = nominal footprint**:
each sprite's `viewBox` is `0 0 W H` with `(W, H)` = `FURNITURE_DEFAULT_DIMENSIONS`
in cm — a gate-read metadata table (no production code sizes objects from it;
users size by dragging), pinned by the gate — the canvas stretches the art to
the user's rect; circle-tool objects (`table_round`, `parasol`, `fire_pit`, `planter_pot`,
`bbq_grill`, `rain_barrel`, `water_tap`, `trampoline`, `bird_bath`, `garden_light`) therefore
ship **square** art (a circle item renders into a square footprint — the BBQ's
old 80×60 art was stretched on every canvas until #308).

### 8.23.3 Changing or adding an object — the loop

Edit/add the builder + `OBJECTS` row → regenerate → **visually review with the
real engine** (QSvgRenderer offscreen: canvas scale on lawn + soil, rotated
copy, 64/24 px thumbnails — see the `ogp-asset-forge` skill's "SVG sprite
forge" section; never judge by XML or a browser render) → run the two gates
(`test_object_sprite_conformance.py`; `tests/integration/test_object_sprite_rendering.py`
— the §8.10 test renders every sprite through `render_furniture_pixmap` within
the visual-weight band, at 24 px, checks letterboxed thumbnails, and drives
every new tool end-to-end) → owner sign-off on a contact sheet for style-level
changes. **Adding an object type** touches exactly these surfaces (verified
2026-08-17, ADR-042): `core/object_types.py` (enum member appended, `OBJECT_STYLES`
entry — its `fill_color` is the 3D extrusion colour —, `get_valid_types_for_shape`
branch), `core/tools/base_tool.py` (`ToolType`, same name), `ui/canvas/canvas_view.py`
`_setup_tools` (rect/circle furniture or infrastructure list), `core/furniture_renderer.py`
(`_FURNITURE_FILES` for furniture-dir types; infrastructure-dir types need
`_INFRASTRUCTURE_FILES` **and** `_SVG_DIR_OVERRIDES` **and** `_OBJECT_SVG_FILES` —
the gate checks all three; plus `FURNITURE_DEFAULT_DIMENSIONS`), `core/object_height.py`
(`DEFAULT_HEIGHTS_CM` — gives shadows/3D/height field; every object that stands
up needs a row, open frames included, and
`test_every_standing_object_kind_has_a_default_height` fails without one: ADR-065,
owner's second pass), `ui/widgets/gallery_data.py`
(gallery tuple), and `scripts/fill_translations.py` in the `CanvasView`,
`GalleryData` and `ObjectType` contexts. Roster tests are map-driven; the
additive-enum forward-compat contract (unknown names → generic shape, no
FILE_VERSION bump) is pinned by `tests/unit/test_project_unknown_object_type.py`.

## 8.24 Texture Forge Pipeline (#309, ADR-042)

### 8.24.1 One generator, 24 textures (two tiles each)

Every PNG under `resources/textures/` is produced by
`scripts/generate_asset_forge_textures.py`: one `generate_<name>(rng)` recipe
per texture over a shared **numpy torus painter** (`Tile`). The painter works
in float64 on a 2×-supersampled canvas whose windows are indexed modulo the
tile size — every primitive (`ellipse`/`blob`/`halo`, `capsule`, `rect`
including full-height planks, `leaf`, `vgrain`) computes analytic
anti-aliased coverage and paints with radial rim → crown shading, so anything
crossing an edge simply continues on the opposite side; noise fields
(`lattice_noise`, `fbm`, `fine_grain`) are periodic lattices, `voronoi` uses
the torus metric (with an optional periodic domain warp for organic slab
edges), and `wrap_blur` is an in-repo separable Gaussian built on `np.roll`.
Structured layouts (brick courses, planks, laths, panes, roof courses) divide
256 exactly, so a joint or bar either **straddles the wrap symmetrically**
(brick/stone/slate courses, the glazing bars — the painter samples at
pixel centres everywhere (windows, analytic fields, noise, Voronoi), so the
wrap sits exactly on the joint's mirror line and the two sides are
identical: glass 0.00/0.00, brick 0.04/0.08)
or lies **clear of it** (wood/decking plank joints at half-pitch offsets);
what must never happen is a joint landing *near* the wrap asymmetrically.
The roof's bottom course repaints its wrapped overhang — with the same RNG
state the row was drawn with, pinned by reading the rng stream
(`TestRoofTileOverhangReplay`) because no seam metric can see a tone
mismatch on a texture full of hard edges — so the overlap layering AND the
per-tile tone are seam-correct. Know what the gates catch: the seam metric
catches broken tiling, the band catches flatness, the pixel gate catches
drift; layering, replay and light-direction defects are found by reading
code and by the owner's eye (both #309 review rounds found one each). All randomness
flows through `random.Random(seed_for(name))` (`"ogp-<name>-lush"`), which is
stream-stable across CPython versions; no numpy RNG, no rasterizer, no
Pillow filter is involved — Pillow only encodes/decodes PNG. The binding
style contract ("Lush": visible detail, radial shading, concentric occlusion,
tint-readable contrast, no directional light) is the `ogp-asset-forge`
skill's §1; provenance is `resources/textures/PROVENANCE.md`.

**The detail tile (#785).** The painter's canvas is 512 × 512; the 256-px tile
is its 2 × 2 box average. `Tile.finish` now also keeps that canvas, rounded, and
the generator writes it as `resources/textures/x2/<name>.png` — the same picture
at 2 px per cm, from the same run of the same recipe, with no recipe knowing
about it. `--check` compares both files of every texture; the 256-px tile is
byte-for-byte what it was. The conformance gate (`TestDetailTiles`) pins
registry ↔ files, 512² RGB, the pixels, that the detail tile averages back to
the tile (0.75 of a level at most where neither is clipped) and the rounding-tie
margin; `tests/unit/test_fill_pattern_levels.py` holds every detail tile to the
tileability gate. The 24 detail tiles add 5.17 MB to the repository and the
installer (the 24 tiles are 1.70 MB). ADR-042 addendum (#785) records why 2 px
per cm and not 4.

### 8.24.2 The three invariants

**Pixel determinism, not byte determinism**: `--check` regenerates in memory
and compares the DECODED pixels of each committed PNG (pinned per file by
`tests/unit/test_texture_forge_conformance.py`). PNG is lossless, but the
deflate stream depends on the zlib build Pillow bundles — a Windows wheel and
a Linux CI wheel can encode identical pixels to different bytes — so file
bytes are deliberately not the contract, and regeneration rewrites a file
only when its pixels change (no cross-platform git churn). **Seamless on the
canvas**: `scripts/check_texture_tileability.py` (seam vs the 98th percentile
of the texture's own internal steps, threshold 1.6 unchanged since #264) must
pass for every file (`tests/unit/test_texture_tileability.py` parametrises
all of them — the #264 grandfather list `KNOWN_SEAMED_LEGACY` was emptied
and then deleted, a constant that must stay empty being ceremony), and the
§8.10 test paints the item's real tinted brush two tiles wide and checks the
wrap column AND wrap row against the same metric. **Tint-readable**: the runtime recolour is a luminance map, except for the patterns listed in `HUE_KEEP` (`_tint_texture`,
#502): each pixel becomes the user's fill colour scaled by the texture's relative
luminance, so the chosen colour reads as itself and the material's detail survives;
the conformance gate pins mean luminance 40–225, luminance
std ≥ 4 and local detail ≥ 2 per texture, and the integration test proves a
**pale** fill colour (the light green that read as the standard brown roof tile
before #502), a red and a blue one each move the rendered hue without flattening the
detail (materials that would collapse under tint fail before an owner sees
them). A fourth rule is not gated but binding: **no directional light** — the
view flips Y and fills never rotate, so every shading cue is radial or
concentric.

### 8.24.3 Changing or adding a texture — the loop

Edit/add the recipe + `TEXTURES` row → run the generator (only changed files
are rewritten) → **look**: a 2×2-tiled half-scale sheet (seams, repetition)
plus 1:1 crops (detail), and the tint check with the object's real default
fill colour → run the three gates (`--check`, tileability, the §8.10 test) →
owner sign-off on a contact sheet for style-level changes → PROVENANCE
register row. Adding a texture additionally touches `core/fill_patterns.py`
(`FillPattern` member + `_TEXTURE_FILES`), the properties panel's
`_pattern_names` (translated), and `scripts/fill_translations.py`; the
conformance gate cross-checks registry ↔ loader table ↔ files on disk. A
seam that the gate reports is located by measurement, not theory: the
per-column `|row0 − row255|` (or the transpose) names the columns, and
painting the suspect primitive alone on a fresh `Tile` confirms it
(2026-08-18: a capsule whose default `taper` pointed every joint line —
§11.4, debugging-playbook row 36).

## 8.25 Stacking order within a layer (#338, ADR-043)

### 8.25.1 Model

Every document item that carries a `layer_id` also carries a sparse integer
**rank**, `stack_order: int | None` (`GardenItemMixin.stack_order`; mirrored
independently on `ArcItem`/`BezierItem`, which are not the mixin). A rank is
a **sort key**, not a display value — nothing renders it, and its absolute
magnitude is meaningless, only its ordering among the other items in the same
layer. Ranks are spaced `STACK_STEP = 1024` apart (`core/stacking.py`) so
inserting between two existing ranks never forces an immediate renumber in
practice.

**Ranks are written in exactly four places** — everywhere else only reads
`stack_order`:

1. `CanvasScene.addItem` — an item whose `stack_order is None` gets
   `max_rank_in_layer + STACK_STEP` (`_next_stack_order`).
2. `MoveToLayerCommand.execute` — only items whose layer actually changes get
   a fresh top rank in the target layer; an item already in the target layer
   is left completely alone (re-selecting an item's current layer, e.g. via
   the Properties panel combo, is a true no-op, not a silent bump to the
   top).
3. `ArrangeItemsCommand.execute` — renumbers every top-level item in each
   affected layer to `STACK_STEP` multiples in the new order; `undo` restores
   every snapshotted rank exactly (see 8.25.4).
4. `CanvasScene.suspend_z_refresh(renumber=True)` — the one-time post-load renumber
   (`ProjectManager.load` wraps its item-creation loop in that context manager).
   This is what gives a file saved without `stack_order` keys — an older app
   version — honest, evenly-spaced ranks the first time the current app opens it.

A `layer_id` of `None` (no active layer at drop time, or a bare item without
one) is ranked in its own pseudo-layer at base z 0 — the band such items
always occupied — so the derive-only clamp (8.25.3) still applies to them.

### 8.25.2 Derived z — the formula

z-values are **never** stored as intent; they are recomputed from the current
ranks on demand. `CanvasScene._layer_top_level_items(layer_id)` collects one
layer's top-level items (`parentItem() is None`, matching `layer_id`), sorted
by `(stack_order is None, stack_order, current scene index)` so an unranked
item sorts to the top of its band. `_stack_entries` turns that list into
`core.stacking.StackEntry` objects (id, plant-parent/owner-polygon id, scene
bounding rect). `_normalized_layer_order(layer_id)` runs those entries through
`core.stacking.normalize_order` (8.25.3) and maps back to live items.
`_refresh_layer_z(layer_id)` then assigns:

```python
item.setZValue(layer.z_order * 100 + 100 * (i + 1) / stacking.Z_POSITION_SCALE)
```

over that normalized bottom→top order (`i` = 0-based position), for
`layer_id = None` the base is `0` instead of `layer.z_order * 100`.
`Z_POSITION_SCALE` is a **fixed** divisor (`1 << 24`), not `n + 1`: the band is
an ordering interval, not a spread that must be filled, so an appended item can
receive its final z without re-deriving every existing item (#450). The fraction
is strictly inside `(base, base + 100)` for up to about 16.7 million ranked
items — it can never touch `base` or `base + 100`, so a layer's items cannot
collide with a neighbouring layer's band or with any fixed overlay band
(8.25.6). **One accepted exception:** the `layer_id = None`
pseudo-layer shares base `0` with a real layer whose `z_order == 0` (the
default single layer every new plan starts with) — an item with no layer and
an item on that first layer can land at the same derived z. This only
matters for items reachable via a pre-#338 `.ogp` that never set `layer_id`;
current code always assigns one on `addItem`. Not fixed, since separating
the bands would need a second special-cased offset for one legacy edge case. `_update_items_z_order()` is unchanged in name and
callers — it just now loops every layer (plus the `None` pseudo-layer) and
calls `_refresh_layer_z` on each, instead of a single flat pass.

**Ground surfaces take the same value moved below the sun study's overlays**
(manual pass of PR #584). A lawn, path, terrace, driveway, pond or in-ground bed
with no height of its own (`core.object_height.lies_on_ground`), or a group made
only of those (`canvas_scene.on_ground`), gets `ground_z(z)` instead of `z`: a strictly increasing map of every real number
into `GROUND_Z_RANGE = (-990, -510)` (`canvas_scene.py`). So a shadow (`-500`)
and the hours-of-sun map (`-450`) lie ON the ground surfaces, under everything
that stands on them, and the ground surfaces keep their order among themselves —
by layer, then by rank — however many layers there are. Arrange works inside a band (8.25.5): a
ground surface brought to the front is the front-most GROUND surface of its
layer, still drawn under the layer's other items (the agent's `stack_index`, "as
displayed", says so). Before, both overlays sat under every layer item and a
lawn hid them.

A group paints in ONE z slot, so a group that mixes a ground surface with a
solid cannot put the surface under an overlay and the solid above it. Such a
group keeps its layer band, and an opaque surface paints the overlay on itself at
paint time (`CanvasScene.paint_ground_overlays`, clipped to the surface's
`grid_cover_path`), invalidated by `refresh_ground_overlays` whenever the
overlay's picture changes. The sun-shadow overlay, the hours-of-sun fill and
its contour layer all register as ground overlays; a group child's slot is its
top-level ancestor's z, never the sum of the chain. A translucent bed grouped
with its linked plants keeps the ground band. The scene draws the original
shadow once, clipped around those plants. Opacity preview updates the band
and the affected caches when crossing full opacity. ADR-043 (#1031).

### 8.25.3 The derive-only clamp

`core.stacking.normalize_order` enforces two structural relationships,
**purely for z derivation** — it reorders a layer's list, it never writes a
rank:

- A plant always renders immediately above the parent it stands in: its **link**
  (`_parent_bed_id`) when that parent is in the same layer's list, else — with no
  link — the **smallest** plant-parent of the layer whose outline contains the
  plant's stable centre (`footprints.standing_point`, the point the lift and the
  sun estimate ask; #629, FR-STACK-10). One answer
  (`CanvasScene._derived_plant_parent`) serves both the derivation and the
  per-command check below, so a bed drawn around a standing plant captures it
  without a link (#443). A parent in a different layer is ignored, and the plant
  sorts as an ordinary top-level entry by its own rank. Since the ground band
  (8.25.2) the list is one BAND of the layer: a plant on an in-ground bed is above
  it by the band, and only a parent of the plant's own band can be its parent.
- A `ROOF_RIDGE` always renders immediately above its owner polygon, under
  the identical same-layer-only condition.

Because this is a reorder-for-display step and not a rank mutation, "Send to
Back" on a lone plant does not reach the true bottom of its layer — it stops
just above its bed, and if it is already there the arrange algorithm reports
"already at back" rather than a phantom change (`core/stacking.py::_finish`
compares the candidate *after* normalization against the *already-normalized*
input, so the clamp collapsing a move to a no-op is visible as exactly that).
Group/Ungroup keep a member's `stack_order` unchanged across the transition —
grouping and ungrouping is a reparent, not an arrange. This is the one
documented exception to the exact round-trip claimed in 8.25.1/FR-STACK-06:
because an ungrouped member keeps its stale pre-group rank instead of being
re-ranked into the current sequence, it can end up tied with an unrelated
item created while the group existed, and that tie is broken by current
scene order rather than by the original session's order.

### 8.25.4 Refresh rules

**A single `CanvasScene.addItem` leaves the correct, final z immediately**
(#450). An appended independent solid gets the next value on the fixed
`Z_POSITION_SCALE` grid inside its layer band — exactly the value the
derivation would assign it — so it is never re-derived; one derivation per
layer serves a whole add loop. Any item that can re-order existing items — a
pre-ranked re-add, a child, a bed with children, a plant (linked, or a parent that
captures it), a roof ridge,
or a ground surface (which sorts into its own band, §8.25.2) — runs
`_refresh_layer_z` synchronously instead. Every derivation reseeds the per-layer
provisional cache; a full `_update_items_z_order` sweep clears both it and the
rank cache. Arrange, move to layer, adding/deleting/reordering layers, and the
flatten direction of group/ungroup run that sweep; the group-forming direction
relies on `addItem`'s append, and relinking refreshes one layer through
`_refresh_layer_z` (the sweep when the item has no layer). Either way the next
add reseeds from the real top rather than resurrecting a stale value. There is
no deferred pass and no command-boundary flush: what `addItem` writes is final,
which is why 2 000 single adds (and 2 000 single-item commands) cost one
derivation, not 2 000 (the pre-#450 loop took 45 s).

The bulk scopes remain the way to suspend even the remaining per-add work. Two
ways to set `scene._suspend_z_refresh`:

- `scene.suspend_z_refresh(renumber=True)` — used by
  `ProjectManager.load` around its whole item-creation loop.
  `renumber=True` additionally does the one-time post-load renumber
  (8.25.1 point 4) before its one full refresh.
- `with scene.suspend_z_refresh(): ...` (a context manager; nests safely) —
  used by every command that re-adds several items on `execute`/`undo`
  (`CreateItemsCommand`, `DeleteItemsCommand.undo`, `MirrorItemsCommand`,
  `LinearArrayCommand`, `GridArrayCommand`, `CircularArrayCommand`,
  `ArrayAlongPathCommand`) via the shared `core.commands._bulk_add_scope`
  helper. `suspend_z_refresh(renumber=True)` is reserved for the file-load
  path only — every bulk re-add path must pass `renumber=False` (the
  default), because renumbering would silently overwrite the exact ranks a
  command's undo/redo snapshot depends on being restored unchanged.

Without this, a bulk add would trigger one O(layer-size) refresh **per item**
— O(n²) for a paste of n items into a large layer. Measured: a 50-item paste
into a 2000-object plan went from 316 ms to 91 ms. The same quadratic shape
applied to a loop of single `addItem` calls (2 000 items: 45 s, issue #450;
measured about 0.1 s with the fixed-grid derivation, without changing any rank).

**The refresh itself never writes a rank — ever.** This was a real draft
design, caught in review before it shipped (see the rejected alternative in
ADR-043): a refresh that also renumbered ranks as a side effect would silently
invalidate any command's undo snapshot taken before a refresh happened to run
in between — since the refresh runs on many paths unrelated to an explicit
arrange (layer visibility toggle, opacity preview, any command's unrelated
cleanup). Only the four writers in 8.25.1 ever touch `stack_order`.

**A command can move an item between the bands** — a type change makes a shed a
lawn, a group of lawns is made or broken. `CanvasScene._restack_ground_changes`
refreshes each layer holding an item whose band no longer matches `on_ground` after
an executed, undone or redone command (`stack_changed`, wired in
`set_command_manager`). It costs about 1 ms on 500 items and restacks nothing when
nothing moved between the bands.

Since #592 that scan runs **only when the command can reclassify something**. The
base `Command.changes_ground_band` is `True`, so an unclassified or future command
keeps the safe scan; the move/resize/rotate/vertex/curve/copy/link/constraint
commands say `False`. Create is neutral because `addItem` takes the synchronous
derivation for a ground surface and bulk adds end in `_update_items_z_order`;
Delete/Group/Ungroup/Boolean/ChangeProperty keep the scan. The
same command-boundary work included the lock badge: `update_dimension_lines` used
to call `refresh_lock_badge` on every item, and each call walked the whole
constraint dict — 600 single-item commands produced 360 600 badge refreshes on a
600-item plan. `ConstraintGraph.fixed_item_ids()` gives the set of items that can
carry a badge; the loop refreshes those plus any item already showing one (so an
unlock clears it) and skips everything else. Measured on the dev box, 600 single
adds: 0.31 s → 0.11 s; the pin counts zero classification calls and zero badge
refreshes for a neutral command, and still pins the badge and the band change.

**A command can also change which parent CONTAINS a plant** (#629): it can resize,
move or vertex-edit a bed around a standing plant, or carry a plant into one.
`CanvasScene._restack_plant_containment` runs on the same `stack_changed` signal and
re-derives only a layer whose drawing disagrees with the derivation — it compares each
plant's z against the parent `_derived_plant_parent` names, so the check cannot drift
from what it checks (a plant above the layer's HIGHEST parent costs one z comparison and
nothing else — the per-plant test is against that top, not against its own parent; a plant
linked to a parent of its own band costs nothing more, because the band-local index
resolves the link before any geometry — a link into the ground band falls through to the
centre, as for an unlinked plant). Only a parent
of the plant's own band counts: an in-ground bed lies under the plant by the band, not
by the clamp, so asking about it would re-derive on every command and never change
anything. `Command.changes_containment` follows #592's shape: the base is `True`, and
the three neutral commands (`CreateItemCommand`, `CreateItemsCommand`,
`DeleteItemsCommand`) say `False` because `addItem` derives an arriving parent
synchronously and a deletion cannot newly hide a plant. Cost, measured on the dev box:
0.9 ms on the 990-item reference plan, 1.1 ms for 300 linked plants in 30 beds, 2.8 ms
for the same garden unlinked, and 30 ms for the adversarial case — 200 plants under 50
concave 200-vertex beds whose bounding boxes all cover the plants. The parents' shapes
are cached for the pass, as `ItemLookup.shape_of` caches them for a walk: without that
cache the adversarial case cost 330 ms, and 1.7 s at 1 200 vertices.

Beyond `addItem`'s automatic refresh, an **explicit** refresh is needed
wherever an item becomes top-level or gets re-linked to a parent without
going through `addItem`: `GroupCommand.undo`/`UngroupCommand.execute` (members
leave the group), `_auto_parent_plant` and `SetParentBedCommand` (attach/
detach a plant), and `DeleteItemsCommand.undo` — unconditionally, whenever it
restored anything, not only when a bed's child list was touched: an undone
PLANT delete restores `parent_bed_id` alone with no bed-side relink, and a
flag gated on the child-relink branch missed that case and left the plant's
z stale below its bed (issue #338 review round 3, P0).
These call `core.commands._refresh_z_after_relink` (single item) or
`scene._update_items_z_order()` (whole scene) — never an explicit z bump. The
old `ensure_z_above_parent(child, parent)` helper — which raised a child's
`zValue()` by one above its parent's whenever they tied — is **deleted**: its
job is now done for free by the derive-only clamp every time the scene
refreshes.

### 8.25.5 The one apply seam

`ui/canvas/arrange.py::build_arrange_command(scene, items, mode) -> tuple[ArrangeItemsCommand | None, ArrangeOutcome]`
is the **only** place that groups a selection by layer, reads each layer's
current order via `scene._band_entries`/`_normalized_layer_order`, asks the
Qt-free `core.stacking.arrange` what changes, and builds the undoable
`ArrangeItemsCommand`. Every surface that can arrange an object calls this one
function — the same discipline `ui/canvas/geometry_apply.py` established for
resize/rotate (§8.19) and for the identical reason: a `Callable`/copy-per-call-site
pattern is how the three rotated-geometry bugs in §11.4/ADR-036's D2.2 story
happened. The four callers:

1. `CanvasView.arrange_selected(mode)` — the Edit ▸ Arrange menu actions and
   the two keyboard-shortcut sets both call this.
2. `GardenItemMixin._build_arrange_menu`/`_dispatch_arrange` — the `Arrange ▸`
   context-menu submenu, shared by every item class that already has the
   `_build_move_to_layer_menu` seam (rectangle, polygon, polyline, circle,
   ellipse, text, callout, group). Delegates to
   `CanvasView.arrange_selected` when a view is available (so status messages
   have exactly one source), falls back to a direct build+execute for
   view-less unit-test construction.
3. `PropertiesPanel._add_arrange_section` — the "Arrange" row (four icon
   buttons), shown for a single selected item and for a multi-selection.
4. The `arrange_object` operation (`ui/operations/objects.py`) — the Agent API's
   `arrange_object` tool (§8.19).

**Arrange works inside a band** (manual pass of PR #584). Ranks order an item
only among its own band (8.25.2). `CanvasScene._band_entries` is the ONE split of a
layer into its bands, ground surfaces first: `_normalized_layer_order` (the drawing)
normalizes each band alone, and `build_arrange_command` arranges each band of a
layer's selection on the same split — `core.stacking.arrange` over that band's
entries — and hands the command the layer renumbered ground surfaces first. A
recorded step is always visible; at the edge of its band an item reports "already at
front/back". **The rule this rests on:** any reader of a layer's stacking order goes
through `_normalized_layer_order` or `_band_entries`, never `_stack_entries` over a
whole layer — the second review round of the manual pass found exactly that
disagreement (a perennial on an in-ground bed moved under a tree by an unrelated
arrange).

No caller ever builds `ArrangeItemsCommand` directly, or duplicates
`build_arrange_command`'s layer-grouping logic. If you find yourself reaching
for a second implementation, use this seam instead.

### 8.25.6 Reserved z bands

Every fixed-z overlay in the app, low to high, alongside the per-layer band
§8.25.2 derives into:

| Band | z value(s) | What lives there |
|------|-----------|-------------------|
| Background image | `-1000` | `BackgroundImageItem` (satellite/reference photo) |
| **Ground surfaces** | `(-990, -510)` (open interval, `GROUND_Z_RANGE`) | Document items that are `on_ground` (a lawn, path, terrace, driveway, pond or in-ground bed with no height, or a group of only those), their layer z mapped by `ground_z` (8.25.2) — under the two sun overlays |
| Sun & shade shadow overlay | `-500` | `sun_shadow_controller.py`'s shadow-union overlay (US-E3) |
| Hours-of-sun heatmap | `-450` (fill), `-449` (contour lines), `-448` (contour labels) | `sun_heatmap.py` overlay (US-E4) |
| Construction geometry | `-10` | `ConstructionItem` — below every regular item except the ground surfaces, which it draws over (before the ground band it hid under a lawn) |
| **Per-layer document items** | `layer.z_order * 100 + (0, 100)` (open interval) | Every ordinary document item, per-object stacking order within its layer (8.25.2) — this is the band #338 subdivides |
| Dimension/constraint lines | `900` (line/witness), `901` (label/handle, `DIMENSION_LINE_Z + 1`) | `dimension_lines.py` |
| Tool overlay highlights | `999` (corner-edit/trim highlight), `1000` (measure-tool line, on-top ellipse), `1003` (constraint-tool selected marker) | `core/tools/*` in-progress-gesture previews |
| **Shape-tool preview band** | `999` (fill), `1000` (line/path), `1001` (label), `1002` (vertex/handle) — `core/tools/preview_z.py` | The in-progress preview of every shape tool (`circle`, `rectangle`, `ellipse`, `polygon`, `polyline`, `arc`, `bezier`, `mirror`, `callout`, `select`, `construction`). Issue #377: these previously had **no** z-value and drew behind any bed they overlapped. Every value MUST stay below the minimap cutoff below. |
| Transient previews | `9999` | Offset-tool preview path, paste/duplicate drag preview |
| Soil health badge | `10002` | `SoilBadgeItem` (always on top of its bed) |
| Minimap overlay-hide cutoff | `10000` (`minimap_widget._OVERLAY_Z_MIN`) | Threshold above which the minimap thumbnail hides an item as a screen-space overlay (§8.9.5) — a named constant, not a bare `100` (see the corrected note in §8.9.5) |

**`JournalPinItem` is NOT a fixed-z overlay, despite its constructor calling
`self.setZValue(9_500)`.** It is a `GardenItemMixin` with a `layer_id` and a
`stack_order`, so `supports_stacking(pin)` is True and `_refresh_layer_z`
overwrites that 9500 the moment the pin (or any sibling in its layer) is
added — a pin can end up rendering *behind* an ordinary item in the same
layer. Verified: a lone pin lands at `z=50.0`; adding one more layered item
drops it to `33.3` while the new item sits at `66.7`. This is **pre-existing**
(unbumped by #338 — `CanvasScene.addItem` already clobbered the 9500 to
`layer.z_order * 100` before this PR), not a new regression, but it means the
9500 constant is dead for any pin that has a layer. Journal pins are
deliberately excluded from Arrange (`ui/canvas/arrange.py`) and from the
agent's `arrange_object` tool, but nothing today re-asserts their z above the
document band once one is set. Fixing this — either exempting pins from
`supports_stacking` or giving them a real fixed post-refresh bump — is
tracked as follow-up work, not part of #338.

A per-layer band can, in principle, grow past `z_order * 100 + 100` only if
`z_order` itself is large enough to reach the next fixed band above — not a
concern at the layer counts this app supports, and unchanged by #338 (the
formula was already `layer.z_order * 100` before per-object stacking; #338
only subdivides the same band, it does not widen it).

## 8.26 Recorded permaculture traits and guild templates

Species traits are curated facts/design annotations, not a planting-success score. `unknown` and empty functions mean no recorded fact. Botanical niche is independent of the illustration category and drawing layer. `scripts/curate_permaculture_traits.py` is the explicit reviewable assignment table for all 164 bundled species (the 41 Arizona lower-desert records of #1042 in its own `ARIZONA_LAYERS` block): tall woodland/walnut trees use canopy; fruit/smaller ornamental trees sub-canopy; woody bushes/subshrubs shrub; selected low spreading plants ground-cover; harvested underground crops root; climbing/trailing crops vine; remaining herbaceous crops/bulbs/flowers herbaceous. This is a representative food-forest niche, not a universal cultivar height prediction. A bulb grown for flowers stays herbaceous, while garlic grown underground is root. User snapshots can be edited independently.

### Function evidence and limitations

| Recorded function | Bundled records | Evidence |
|---|---|---|
| Nitrogen fixer | Bush/runner beans, garden pea, broad bean | [UMN legume physiology](https://extension.umn.edu/agriculture/crop-production/forages/legume-life-cycles-and-characteristics), [rhizobia](https://blog-fruit-vegetable-ipm.extension.umn.edu/2022/01/rhizobia-inoculation-for-organic.html), [Cornell Three Sisters](https://warren.cce.cornell.edu/gardening-landscape/warren-county-master-gardener-articles/creating-a-three-sisters-garden). Function depends on compatible symbionts and conditions; it does not mean immediate nitrogen supply to neighbours. |
| Nitrogen fixer (Arizona lower-desert records, #1042) | Velvet mesquite, cowpea, tepary bean, jicama, sweet acacia, desert ironwood, tipu | Mesquite: [USDA FEIS species review](https://www.fs.usda.gov/database/feis/plants/tree/provel/all.html) (cites Felker & Clark 1980, *Plant and Soil* 57:177-186). Cowpea: [SARE, Managing Cover Crops Profitably](https://www.sare.org/publications/managing-cover-crops-profitably/legume-cover-crops/cowpeas/). Tepary bean: [Somasegaran, Hoben & Lewinson 1991](https://www.ctahr.hawaii.edu/bnf/Downloads/Bibliography/Symbiotic%20interactions%20of%20P.%20acutifolius%20and%20P.%20acutifolius%20x%20P.%20vularis%20hybrid,%20Somasegaran%20et%20al,%201990.PDF), *Can. J. Microbiol.* 37:497-503 (effective only with some Bradyrhizobium strains). Jicama: [Fuentes et al. 2002](https://www.jstage.jst.go.jp/article/jgam/48/4/48_4_181/_article), *J. Gen. Appl. Microbiol.* 48:181-191. Sweet acacia: [IUCN Global Invasive Species Database](https://www.iucngisd.org/gisd/speciesname/Acacia+farnesiana). Desert ironwood: [Winrock NFTA 92-08](https://winrock.org/olneya-tesota-a-potential-food-crop-for-hot-arid-zones/) (cites Felker & Clark 1981, *Oecologia* 48:292-293, a greenhouse result). Tipu: [ICRAF Agroforestree Database](https://apps.worldagroforestry.org/treedb2/speciesprofile.php?Spid=1648). Not recorded: blue palo verde (Felker & Clark 1981 observed no nodulation in *Cercidium floridum*; no checkable positive source), orchid tree and red bird of paradise (non-nodulating lineages), moringa and neem (not legumes). Each recorded fixer has `n_demand` and `nutrient_demand` `fixer`; the rest of these records is hand-compiled and uncited (`resources/data/PROVENANCE.md`). |
| Pollinator attractor | Borage, aster, strawberry | [RHS lists](https://www.rhs.org.uk/science/research/plants-for-pollinators), [aster profile](https://www.rhs.org.uk/garden-inspiration/wildlife/top-12-plants-for-autumn-pollinators). |
| Ground cover | Strawberry, winter squash | Strawberry's runner habit and RHS profile, Cornell squash shade/cover guidance. Coverage is design use, not guaranteed weed suppression. Common thyme's low-layer niche does not imply a recorded ground-cover function. |

Other functions remain empty unless recorded by an imported provider or the owner. No role is inferred from companion prose or the crop-rotation demand class. Permapeople complete normalized tokens map Tall trees/Trees/Shrubs/Herbs/Ground cover/Roots/Vines directly; Uses mapping preserves unmapped text, including generic Utility, in the original raw response. The Apple fixture records the issue's 2026-08-17 response (Trees; Utility, Animal feed, Attracts insects, Hedgerow); it is not a claim about today's API response.

### Authoring and operating guilds

Plants → Insert guild opens the bundled/user picker. New, Duplicate and Edit open a form; bundled templates are read-only and Duplicate creates a user-owned ID. User JSON files live in `<app-data>/guilds/`; Reload reads them again and reports invalid filenames without hiding valid templates. Required keys are `id`, positive integer `version`, `name`, `centre`, `roles`, `license`, `attribution`; optional German names/descriptions and source references are supported. A centre is a canonical species key or `function:<token>`. Each role has `function`, positive `count_min`, `ring_radius_cm` (finite positive cm or `canopy_edge`), and ordered `suggested_species` canonical keys. The editor resolves choices from the complete offline catalog and shows eligibility. Replace unresolved user suggestions before insertion. At most 200 plants including centre are allowed.

Pick an instance name, centre species/eligible existing plant, centimetre coordinates and role species. Preview draws transient markers; Cancel/Escape leaves no saved plants/history. Insertion preflights the full layout and commits one command. Centre deletion dissolves links on surviving plants and undo restores them. Right-click plant actions add/remove/transfer membership in one step. A complete copy gets an independent guild; a partial copy loses membership. Editing/reloading templates does not change existing saved snapshots.

The walnut template uses Penn State's [reported tolerance list](https://extension.psu.edu/landscaping-and-gardening-around-walnuts-and-other-juglone-producing-plants), largely observational, including asters under their historical genus. It is not a controlled-trial guarantee for every Symphyotrichum cultivar. The Three Sisters template recognises Indigenous planting traditions and Cornell's cultivar/timing guidance; sturdy corn and staggered planting matter, and the bundled sweet-corn record is an editable planning snapshot rather than a promise of adequate support for every runner bean.

### Runtime and testing discipline

Guild links are orthogonal to §8.14 plant-parent relationships; no new bed predicate or parentage path exists. The canonical build-only plant constructor is shared by gallery, Plant Lists and guild insertion, and creation commands retain `_auto_parent_plant`. A 100 ms parented timer coordinates snapshots/badges/panels. Cosmetic updates are idempotent, and navigation resolves UUIDs after the clicked row callback. API diagnostics may lag one debounce tick; reads do not force recomputation. Tests must compare refusal scene/history state, undo depth, copied metadata independence, editor failure preservation, unchanged-panel signatures and rotated centre geometry in addition to ordinary success.

## 8.27 Cached sun exposure and shared diagnostics

US-F3 (#314) and #428 follow ADR-056. `core/shade_aggregation.compute_sun_exposure` shares the explicit day's sample loop with the existing grid aggregator. `collect_identified_casters` is the single footprint / height / base collector (one `ItemLookup` per walk; `collect_shadow_casters` flattens it for the overlay). Sparse coverage uses unioned owner footprints — each swept from where its owner stands — and excludes the receiver's own UUID, every soil solid whose outline contains the receiver (a bed, raised bed, container or wall planter with a height: `IdentifiedCaster.holds_plants`, so a plant inside a bed it was never linked to reads the bed's real sun, #481) and, for a plant that stands in a soil parent with a height, that parent (`SunReceiver.stands_on`, from `footprints.standing_parent`: without it every plant in a raised bed read 0 hours, ADR-056 addendum). Receiver coordinates use base-shape centres transformed by `mapToScene`; badge/decorative bounds are never sampling geometry. Row zero remains south.

`SunExposureCoordinator` debounces refreshes by 60 ms and publishes cached evaluations. It collects an immutable geometry snapshot only when a requested or displayed measurement needs validation. Without one, unavailable evaluations and canopy selection use the location and plant data directly; a selection or a preview must not offset every fence just to discard the result (#927). Owner acceptance of the canvas package exposed 2.5-second UI stalls from a 16,000-point stress fence on every selection, even without a location. The same unmeasured refresh takes under 1 ms after this guard; selected full-detail rendering of that hostile line is a separate cost, so ordinary acceptance plans must keep it separate from the stress fixture. Commands are subscribed separately because metadata-only changes need not repaint. Requirement-only edits reclassify without recomputing. No panel, selection, repaint or Agent API read can start a measurement. Ordinary edits retain the grid's visual snapshot with a stale tooltip, but clear receiver minutes, badges and mismatches. Missing location, cancellation, absent results, hidden plants and out-of-grid centres remain unavailable rather than becoming zero hours. Known unavailable requirements produce `sun_evaluation` information diagnostics; Information is a panel severity filter and counts say diagnostics. `test_unmeasured_selection_and_preview_do_not_collect_shadow_geometry` pins the zero-walk path with and without a location; the measured-result and stale-result workflows remain in `test_sun_mismatch.py`.

`DiagnosticsCoordinator` is the sole general-panel publisher. Producers cache records and emit `CanvasScene.diagnostics_changed`; `ProjectManager.diagnostics_snapshot` harvests all producers for both UI and MCP conversion. Rows store UUIDs and resolve them at click time; document replacement cancels pending navigation. Sun records use enclosing-group navigation UUIDs and retain the physical receiver in details. Theme-aware runtime child badges stay inside plant footprints, with unchanged transform origins, snapping and serialization. Translated labels and one-decimal localized hours are presentation only.

Tests distinguish the displayed ground heatmap from estimated receiver sun. The Berlin constants are measured outside the new sparse implementation, not computed expectations. Deterministic controlled workers emit even after cancellation to prove late-result rejection. Cancellation is checked inside caster loops; an owner keeps its worker until queued `finished` and refuses a second launch while cleanup is pending. The full suite retains the existing heatmap budget and adds a 200-receiver budget plus a live GUI timer assertion.

**Receiver elevation and sliced obstacles (#641).** A plant elevated on raised soil (in a raised bed, container or wall planter with a height, via `ui/canvas/footprints.item_base_cm`) carries `SunReceiver.elevation_cm > 0`. Sparse evaluation groups receivers by elevation. Receivers at ground level ($e \le 0$) continue to sample against ground-level shadows ($z = 0$). For elevated receivers ($e > 0$), obstacles whose top height ($z_{\text{top}} = base + height$) is at or below $e$ cast zero shadow on the receiver plane and are skipped. Taller obstacles are sliced relative to $e$: effective base $b' = \max(0, base - e)$ and effective height $h' = z_{\text{top}} - \max(base, e)$, projecting their shadow onto the receiver's elevated plane with bed sparing preserved. Elevated plants thus clear low fences, walls and edges without receiving false shade warnings.

## A1 security ingestion contracts (#453; sections 8.8, 8.11 and 8.15)

Linux settings protection remains in the one QSettings factory: owner-only 0600,
regular file/current owner, non-truncating migration, unchanged registry behavior,
and fail-closed startup. Atomic Qt synchronization stays enabled. See ADR-041.

The updater validates exact release identity/origins, each redirect, the matching
64 KiB-bounded checksum manifest, actual asset size and SHA-256. It passes a verified
result to launch and rechecks the file. User failures are translated categories;
signed URLs, API credentials and raw network diagnostics are not displayed. See ADR-044.

Thumbnail transfers allow at most 16 MiB and 16777216 decoded pixels; cached thumbnails
are genuine PNGs with at most 2048 pixels per edge. Static Maps transfers allow at most
8 MiB and the existing 1280×1280 tile dimensions. Content-Type is insufficient: header
dimensions, structure and full first-frame decoding are checked before use. Responses
close on all paths, HTTP error excerpts are limited to 200 bytes, and Google keys stay
redacted. Existing invalid caches are rejected; valid legacy images normalize on use.
The map's calibration, crop/mosaic math and existing cancellation outcomes are unchanged.

## 8.28 Bounded 2D canvas paint for crafted plans (#472, ADR-057)

`PolygonItem.paint` sizes its work by a vertex bound, not by whatever a plan file happens to hold. `MAX_FULL_DETAIL_VERTICES = 256` is the full-detail budget: at or below it an unselected polygon paints exactly as it always did. Above it, an **interactive** paint draws the exact outline with a **cosmetic 1-px pen and `Qt.BrushStyle.NoBrush`** — and returns, skipping the shadow, grid and status overlays for that frame. "Interactive" is the item's **cache mode**, not Qt's `widget`: every cached paint receives `widget = 0`, and unselected canvas items are cached, so a `widget`-based guess never fires on the canvas (that was the first version's bug — it never degraded anything; see ADR-057). Every export, report, print and agent render path disables caches first, so those stay exact; a **selected** item is excluded and paints the exact fill, so editing sees the truth. The cosmetic pen is load-bearing: Qt strokes a wide solid pen by building a fill, so reusing the item's own pen would leave the degraded frame quadratic (measured 319 ms at 1,024 vertices against 4 ms cosmetic). A **boolean union** result is subject to the same bound: it is selected when the command creates it (so the owner sees a filled result), and a result above 256 vertices draws the outline once deselected - FR-EDIT-19 says so, and the manual checklist re-checks the fill after clicking away.

The load seam is the second half. `ProjectManager._deserialize_item_core` refuses a polygon above `MAX_POLYGON_VERTICES = 16_384` and skips it with a logged warning (counted for the app's existing skipped-item notice), so a hostile `.ogp` cannot stall the loader or exhaust memory; the rest of the plan loads normally. At this ceiling the degraded outline is ~69 ms, and no legible garden outline comes near it. Both constants live in `ui/canvas/items/polygon_item.py` and are the only place to retune the bound. The measured cost table, the pen-width finding and the rejected alternatives (convex-hull / bounding-box fill, a hairline-but-wide pen, reflex counting, a low load ceiling) are in ADR-057; the regression is pinned by `tests/integration/test_polygon_paint_bound.py`.

An "item made from an item" copies a shape's **look** through one seam that the **offset tool and mirror** share, `core/item_look.py::copy_visual_style`. It copies both the serialized attributes (`fill_pattern`, `fill_color`, `fill_transform`, `stroke_color`, `stroke_width`, `stroke_style`) and the live `QPen`/`QBrush`, because a copy that writes only one of the two looks right until the next save (#470). Chamfer, fillet and trim are the same shape of bug (#441); the L1 branch routes chamfer and fillet copies and `PolylineItem.clone_with_points` through the same helper, and gives a trim result its pen through `adopt_pen`, the module's pen writer (§8.29.5).

## 8.29 3D scene pipeline (Phase 17 L1, #385, ADR-059)

How the plan reaches a 3D engine. Each L1 story adds its own `### 8.29.N` subsection at the end;
this section is the map. The decisions and their rejected alternatives are ADR-059; the engine
facts are the `ogp-3d-renderer` skill; the look is `ogp-lush-cinematic`.

### 8.29.1 Scene contract v2 — records, diff, builders, sink (L1.1)

**The pipeline.** Five steps, all Qt-free except the first:

```
live canvas items ──snapshot_records()──▶ {item_id: Record}        ui/view3d/snapshot.py (GUI thread)
                                               │ diff() against the last snapshot       core/scene3d/scene_diff.py
                                               ▼
                          SceneSync.apply ──▶ builders, for added + geometry only       build.py, sync.py
                                               │ MeshPart (item-local frame)             mesh.py, polygon.py
                                               ▼
                                           EngineSink                                    sink.py
                               Qt Quick 3D (L1.2) · RecordingSink (tests)
```

Nothing under `core/scene3d/` imports Qt: an AST scan in `tests/unit/test_scene3d_contract.py`
covers every module of the package, sub-packages included, and follows each `core` module the
package reaches (today `shadow_geometry` and `solar`), so a later story cannot add a sibling that
drags Qt in. The engine is imported by one package only, `ui/view3d/quick3d/` (L1.2).

What that scan does **not** say: that importing the package leaves Qt unloaded. It checks the
source (the AST), not the interpreter — `import open_garden_planner.core.scene3d` runs
`core/__init__.py`, which imports PyQt6 for other `core` modules (commands, the project manager).
"Qt-free" here means *no module of the pipeline uses Qt*, which is what keeps it testable without
a GPU and portable to another engine; a process that must not load Qt at all would first have to
untangle `core/__init__.py`.

**Three frames, each conversion defined once** (`core/scene3d/frame.py`):

| Frame | Axes | Who lives there |
|---|---|---|
| Item-local | cm about the item's anchor; +z up from the item's own ground | records, meshes |
| Scene | x = East, y = North, z = up (ADR-002 + height) | the plan, `item_footprints`, solar vectors |
| Engine | x = East, y = up, z = −North | Qt Quick 3D |

- Local → scene is the record's transform: `scene_xy = (east_cm, north_cm) + R(rotation_deg)·local_xy`,
  `scene_z = base_cm + local_z`; `R` turns counter-clockwise seen from above with north up — the
  sense of Qt's `setRotation` on the Y-up canvas (`pose_point`, `pose_ring`, `pose_points`).
- Scene → engine is `SCENE_TO_ENGINE` (`scene_to_engine_points` / `_vectors` and their inverses):
  determinant +1, so winding survives and nothing is mirrored. Apply it **once**, in the engine
  adapter — a second application mirrors the garden (§8.20's rule, in 3D).
- `engine_pose(transform)` says how a transform reads in the engine frame: position
  `(east_cm, base_cm, −north_cm)` and a turn of `+rotation_deg` about the engine's +Y. A test proves
  it equals posing in the scene and mapping the result; the adapter does not re-derive it.

**The record** (`core/scene3d/record.py`) — one plan item as plain immutable data:

| Field | Meaning | Signature |
|---|---|---|
| `kind` | ObjectType name; picks the builder | geometry |
| `shape` | `circle` / `ellipse` / `rectangle` / `polygon` / `polyline` | geometry |
| `footprints` | the OUTER ring(s) of the ground the item covers, item-local cm: simple polygons, counter-clockwise. How many there are says nothing about how the item was drawn (a self-crossing polygon can resolve into one ring) — `params["outline_resolved"]` does | geometry |
| `holes` | `holes[i]` = the clockwise rings cut out of `footprints[i]`; `()` when there are none. A stroke that closes has them, and so can a polygon drawn crossing itself | geometry |
| `path`, `path_width_cm` | a polyline's centre line and stroke width (fences and walls are built from these) | geometry |
| `height_cm` | `effective_height_cm(..., at_date)`; `None` = no 2D caster (a 3D build at a nominal or estimated height still casts, L4) | geometry |
| `params` | sorted immutable mapping — see below | geometry |
| `transform` | `Transform(east_cm, north_cm, rotation_deg, base_cm)` | transform |
| `material` | `Material(key, fill_rgba, stroke_rgba, pattern)` — the item's own sRGB data | material |
| `item_id`, `name`, `parent_id` | identity, display name, the plant's bed | none |

`params` keys written by the snapshot: `seed` (the item id — the one seed source), `radius_cm`
(circles: the footprint radius, a plant's canopy at the sim date), `ridge` (a HOUSE's two ridge
ends in the HOUSE's local frame, from the live ridge item), `species_key` (ADR-016) and
`species_name` (labels), `sprite_species` (a plant item's own species string, raw — what its
2D sprite is resolved from, and so its 3D recipe: §8.22.4), `plant_category`, `path_style` (a
polyline's `PathFenceStyle`, when set),
`container_material`. Selection and hover are not in the record at all. `transform.base_cm` is
where the item stands: the soil of the bed or container it is linked to and stands inside, 0.0 on the ground (§8.29.6).

**Outer rings and holes — read `regions`, not `footprints` alone.** The ground an item covers is
its outer rings *minus* their holes: `record.regions` yields `(outer, holes)` pairs and
`record.plan_area_cm2` the area. A fence that closes on itself is one outer ring with one hole, a
figure of eight or a ladder drawn as one stroke has several — and a polygon drawn crossing itself
can enclose a pocket, so holes are not a stroke's alone. `Record` enforces both orientations, so a
ring cannot be put on the wrong side by
accident. Whoever turns `footprints` into something with area — a builder, the ground bake, a
picker — iterates `regions`; extruding the outer ring alone turns a 3.6 m² fence into a slab over
the 80 m² it encloses (that was the first version's defect, and `verify_builder` now refuses it).

*When a stroke that almost closes does close.* A stroke has butt ends: it reaches half its width
to either side of the centre line and not at all past its end points. Two ends that stop short of
each other **at a corner** close the loop while the gap is at most half the stroke's width (a
10 cm stroke: up to 5 cm; at 6 cm it stays open, one ring, no hole); a gap in the middle of a
straight run never closes. `scene3d_edge_cases.ogp` holds one fence of each kind.

**Every region can be built — the one predicate.** `polygon.is_buildable_region(outer, holes)` is
true exactly when `polygon.cut_region` — the triangulation `prism_mesh` itself uses — cuts the
region and proves the cut (every triangle counter-clockwise, the areas summing to the region's).
The snapshot hands on only regions for which it holds, so for every record
`all(is_buildable_region(o, h) for o, h in record.regions)` is a fact, and
`prism_mesh(record.footprints, h, record.holes)` never raises. What it implies for a builder of
its own: each outer ring is a simple counter-clockwise polygon, each hole a simple clockwise one
inside it, holes do not overlap, and a triangulation exists — `cut_region(outer, holes)` returns
it (`(vertices, triangles)`, remembered). Rings may *touch* in a point; a region whose rings
touch so that it cannot be cut never arrives. Every region of every record is judged — a
circle's, an ellipse's and a rectangle's ring too (on the record grid a circle of radius 2e-7 cm
is no polygon) — but a ring that is convex BY CONSTRUCTION is judged without being cut: a
circle of 1e-3 cm and more by its radius, an ellipse or a rectangle by arithmetic on its corners
(`polygon.is_convex_ring`: every corner turns left, and the ring is no sliver for its reach),
and only a ring that is not convex on the record grid is asked the cut. The arithmetic implies
the predicate (0 exceptions among 78,874 such rings in a sweep of 120,000 shapes; 2,000 in the
suite), so the promise above holds for them unasked. It is there for the date scrub: every dated
plant has a new radius on every tick, and cutting each 24-gon made that snapshot 2.9 times
slower (`bench_large`, 80 plants changing: 11.6 ms at the base, 33 ms cut, 12.7 ms now).
**Regions can nest:** an island standing in a hole is a region of its own, inside another
region's hole; a builder that fills "the hole" fills the island.

**What an outline may cost — one budget, paid before the work.** An item's outline comes out of
a plan file, anybody can write one, and the snapshot runs on the GUI thread on every edit tick.
Two rules hold for everything between the item and its record (§8.11 has them as patterns):

1. *The input is bounded before the work.* An item's STORED vertex count is asked before one
   vertex is read: more than `polygon.MAX_ITEM_VERTICES` = 16,384 is one comparison (a polyline
   of 200,000 points, a polygon of 100,000 vertices). The same cap holds for what the clipper
   returns for an item, all rings together, counted before one ring is read.
2. *The bound is on the sum.* ONE `polygon.WorkBudget` of `MAX_REGION_WORK` = 150,000,000 work
   units pays for everything one item's outline needs, **each step before it runs**. A unit is a
   count, priced at about a nanosecond on the development box, so the verdict is the same on
   every machine. What is paid for, in the order a stroke pays it:

   | Step | What it is priced from |
   | ---- | ---------------------- |
   | counting the pairs of the path's segments (`polygon.touching_pairs`) | the points, squared; then every pair whose boxes meet — all of them before one is tested |
   | the clipper inflating the path | the points; their **stack** (`polygon.stack_height`: a sweep line carries every edge it crosses — 4,000 teeth standing side by side took the clipper 1.6 s without one crossing, lying down 4 ms — except an exactly LEVEL one, which it walks along: a straight fence costs the same east–west as north–south); the pairs that cross (800 points scribbled across a plan: 73,000, half a second, 53,000 rings) or lie within the stroke's reach of each other |
   | reading what came back | every ring and every vertex, counted first |
   | sorting rings into regions (`group_rings`) | holes × outer rings, each question the outer ring's vertices (2,000 × 2,000 small rings took 3.8 s when nothing asked) |
   | each region's cut (`polygon.pay_for_region`) | the simplicity test (the edges squared, and the pairs it has to look at), a bridge per hole, the ears — cut out of what the ITEM has left, not out of a bound per region: a thousand regions that each fit do not fit together |
   | resolving an outline that crosses or touches itself | each union and each band from the vertices, their stack and the **crossings** (the last reading of 800 scribbled vertices took ten seconds; a bound on the vertex count did not see it); each reading's rings before they are read; sorting the strict union's rings (`group_rings`, as above); each comparison with the drawn outline on its lattice. Both unions are asked for flat lists; only a band's difference is read off a tree (below) |

   What the budget does not cover is refused — `polygon.RegionTooLargeError` inside, the
   skip code `outline_too_large` outside — and the refusal is remembered like any other answer
   for as long as the item is there. The counted work of one item is at most the bound, to the
   unit; a refusal costs at most the bound and usually far less.

   *No union is asked for a tree.* Both unions — the plain one and the one with
   `StrictlySimple` — are asked for a flat list (`Execute`; `snapshot._union_rings`), and
   `group_rings` says which hole is whose. As a tree (`Execute2`) a union costs by the rings it
   makes and JOINS, which no price can be read off beforehand, and twice that was seconds
   INSIDE the budget. The strict union of one outline of 340 vertices, every vertex on one of
   two levels: 3.6 s (pyclipper alone 4,382 ms as a tree, 19 ms as a list; refused in 31 ms
   now). And, one call away — for a tree that was flattened on the next line — the plain union
   of ONE ring with 720 holes bridged to its wall, 4,324 vertices: 5.3 s (pyclipper alone, 801
   rings: 7,078 ms as a tree, 23 ms as a list; the whole item is refused in 0.25 to 0.31 s
   now, the same answer for the same units).

   The one tree left is a band reading's DIFFERENCE (`snapshot._band_tree`), which reads its
   hierarchy. Its price does not count its rings and need not: a band cuts every ring a hair
   free of every other, so nothing is left to join, and the same call costs the same as a list
   and as a tree — pyclipper alone: 801 rings in and out 1.8 / 3.0 ms; 1,600 rings out 123 /
   144 ms; 800 diamonds touching tip to tip 28 / 28 ms; 800 bridges walked back 1 to 8 grid
   units beside the way out, 19 to 33 ms either way.

**In time the bound is a measurement.** A unit of the reference — a plain traced outline — took
0.35 to 1.15 ns on the development box when it was quiet and 0.7 to 2.3 ns beside other test
runs: 0.05 to 0.35 s for the bound. `scripts/measure_region_work.py` prints, for every row of
its tables, what a unit CHARGED took in units of the reference — cost to price. Measured on
2026-10-12 beside other test runs, 61 rows: the strokes and outlines built to hurt the
clipper's sweep stayed at 0.7 or below; a ring with hundreds of bridged holes, refused, at 1.4
to 1.5; the outlines that are accepted between 1.0 and 2.0 (the dearest: a ring with bridged
holes, sheared, and an outline that crosses itself); in the table of single cuts, a region
that hides its bridges at 2.1. **One family stood far above that: a ring whose holes TOUCH its
outer ring, 3.6 to 8.1** — the bridge search of the cut (`polygon._bridge_position`) charged a
block of candidates 60 units per edge, while a hole that touches the wall hides its nearest
boundary vertices and takes block after block: 89 such holes were built in 0.65 to 0.8 s, and
110 — 444 vertices — were refused after 0.6 to 1.5 s.

**Re-priced for issue #451 (2026-10-30): a block of bridge candidates costs 600 units per
edge.** The touching-holes family now stands at 0.8 to 1.5 — the dearest row of the whole
table is 1.3 to 1.5 across runs — and 110 such holes are refused in about 0.07 s (200 in
0.01 s, from their size
alone, before one bridge is searched). What it costs in capacity: a slab with 49 such holes
now fits (89 before), a row of 88 square holes (105) and a slab of 117 triangular ones (146).
The higher block price also raises the **pre-cut floor** for an outlined region with many
holes, and that is a stated loss: a crafted 25 × 25 line grid (625 crossings, resolving into
regions with hundreds of holes) is now refused from its size where it used to resolve; a
22 × 22 grid still resolves (286 regions, 25.6 M units). Real plans are far from this — a
closed fence's one hole costs about 1 M units.
So "one item costs at most the bound" holds in units and in seconds: 0.05 to 0.35 s, measured
up to 0.39 beside other test runs, up to 0.7 where a busy machine meets the dearest ordinary
family.

**The table fails above a ratio of 12** (`MAX_COST_TO_PRICE`; exit code 1, the rows named). A
price list fitted to families is only as good as the families: both times a step ran for
seconds inside the budget, it was a way of ASKING the clipper that no row measured — a union
as a tree, at 14 to 76 times its price — and both times the script could only have printed
it. A ratio is two timings, so the gate is run alone on a quiet machine (§8.10).

Measured (`scripts/measure_region_work.py`, development box, 2026-10-11 and, for the rings with
holes, 2026-10-12; the units are exact):

| What fits, at most | | What it costs |
| ---- | ---- | ---- |
| ONE region: a plain traced outline | 3,557 vertices | 147.8 M units |
| … a comb (the ear clipper's worst case) | 1,648 vertices | 149.9 M |
| … a spiral | 4,334 vertices | 149.9 M |
| a whole outline: a closed fence along a traced outline, 10 cm | 1,321 points | 144.5 M |
| … the same fence, every segment nearly level with every other | 933 points | 148.9 M |
| … a straight fence with a post every 2 m, east–west / north–south | 6,666 / 6,645 points | 150.0 M (the pairs of its posts) |
| … the same at 30° (its outline keeps a vertex per post on the grid) | 4,514 points | 150.0 M |
| … a path 100 cm wide with a point every 25 cm | 900 points, 225 m (the review's generator: 1,011) | 149.9 M |
| … a path 60 cm wide with a point every 50 cm | 962 points, 481 m (the review's: 1,201) | 149.8 M |
| … a ladder drawn as one stroke | 168 rungs | 145.1 M |
| … a square mesh drawn as one stroke | 15 × 15 openings | 146.3 M |
| … a wall 30 cm wide traced with a point every 2 cm | 919 points | 149.9 M |
| … a regular polygon (what a DXF import makes of a circle) | 3,456 vertices | 150.0 M |
| … a traced pond | 3,538 vertices (the review's freehand pond: 3,497) | 148.4 M |
| … a drawn outline that crosses itself | 1,513 vertices | 149.5 M |
| … a two-level zigzag (every tooth crosses the others) | 80 vertices | 146.0 M |
| … ONE ring with holes bridged to its wall (a polygon with holes, exported as one ring): a slab with triangular holes, level or sheared | 117 holes, 706 vertices (146 before #451 re-priced the bridge search) | 149.8 M / 149.9 M |
| … a row of square holes, each bridged to the edge | 88 holes, 708 vertices (105 before #451) | 147.6 M |
| … a row of frames — diamonds touching corner to corner, a bridged hole in each | 112 frames, 1,120 vertices (118 before fix round 4) | 149.2 M |
| … a slab whose holes TOUCH its wall (read off a band: the holes open into notches) | 49 holes, 200 vertices (89 before #451) | 144.6 M — about 0.11 s: 0.8 times its price |
| **what a large plan needs:** a closed fence along 400 traced points | | 24.3 M — 16 % of the bound |
| … a line of 2 km (2 points) | | 31,200 units — 0.02 % |
| … a straight line of 2 km with a post every 5 m | 401 points | 1.5 M — 1 % |
| … the same line with every post 2 cm off it | 401 points | 45.6 M — 30 % (its segments stack) |
| … a traced outline of 400 vertices | | 6.2 M — 4 % |
| … a rectangle drawn as a polygon | | 10,200 units |

**What is refused that somebody could want.** These limits are low enough to meet: a garden
path of more than about 900 points, a closed boundary fence traced with more than 1,321, a DXF
circle of more than 3,456 segments, a traced pond of more than about 3,500 vertices (the fence
was built up to about 2,600 points before the bound existed — in 1.9 s per edit). Such an item
is ABSENT from the 3D view — no solid, no decal — while the 2D canvas draws it as always, and
the direction a wobbly line runs in changes how many points fit (933 nearly level, 1,321 round
a loop): the clipper's sweep is not symmetric, and its price follows it. So the user-visible
message for `outline_too_large` is an **acceptance criterion of the workspace story (L1.3)**,
not a hope: an item that silently is not there reads as a bug of the 3D view.

Outlines that built are refused since fix round 4 — few, and stated: it pays for sorting the
strict union's rings out of the item's budget (holes × outer rings), where a tree's hierarchy
had come unpriced. ONE ring with many bridged holes lost one to five per cent of what fits:
a row of square holes 106 → 105, a row of frames 118 → 112, a slab with triangular holes
148 → 146, holes that touch their wall 90 → 89. No other family of the table moved. **The
re-price of #451 moved the bridge families on purpose:** a slab with triangular holes 146 →
117, a row of square holes 105 → 88, holes that touch their wall 89 → 49; the frames and every
family that does not bridge stayed where they were.

| What is refused | What saying no took | What the clipper alone would have taken |
| ---- | ---- | ---- |
| a stroke scribbled over 800 / 1,600 points | 15 ms / 12 ms | 0.34 s / 1.7 s |
| a stroke of 2,000 / 4,000 teeth standing side by side | 14 ms / 51 ms | 0.26 s / 1.1 s |
| a stroke scribbled over 400 points | 65 ms — its inflation is inside the budget (the clipper is asked, once), what comes back is not | 0.07 s |
| an outline scribbled over 400 / 800 / 1,600 vertices | 30 ms / 32 ms / 12 ms | 0.74 s for the last reading of 400 |
| a two-level zigzag of 200 / 340 / 800 vertices | 43 ms / 27 ms / 34 ms | (as a tree: 1.1 s / 3.6 s) |
| ONE ring with 580 / 720 bridged holes (3,484 / 4,324 vertices) | 0.19 s / 0.25 s — the bridges of a region with 720 holes are beyond the budget | its plain union as a tree: 3.2 s / 7.1 s |
| … the 720, sheared | 0.27 s | 6.7 s |
| a slab with 50 / 110 / 200 holes that touch its wall | 0.10 s / 0.07 s / 0.01 s (refused from the size of the 200 before one bridge) — the price stops the search (#451) | — |
| a plain outline of 10,000 vertices | 2 ms (two linear passes; its size is known from its length) | — |
| an item of more than 16,384 vertices | one comparison; not one vertex is read | — |

Not bounded, and stated — four things:

- A **plan** is the sum of its items: there is no budget across a plan (it would make a record
  depend on what else is on the plan). The FIRST snapshot of a plan costs what its items cost,
  and so does every item again when it is edited: two hundred accepted outlines at the bound
  are 30,000 M units — the review measured 33 to 40 s for such a plan — on the first tick, and
  one bound on a tick that edits one of them.
- An **idle tick is linear in the plan's vertices** even when everything is remembered: every
  ring is read off its item, moved into its frame and looked up (0.25 s at 120,000 polygon
  vertices, the same before this pipeline's bounds existed). Asking only the items that changed
  is a later optimisation; nothing here prevents it.
- **What a LIVE plan holds in memory has no cap** — it is linear in the plan (next paragraph):
  at most about 1.8 MB for one item, 156 MB measured for 400 accepted polygons of 3,000
  vertices. `clear_outline_cache()` gives all of it back.
- The 2D shadow overlay inflates a polyline with no bound at all, as it always has (so did
  the retired Qt 3D view's collector until L1.10 removed it).

**What is remembered: everything the plan asks for, and a bounded rest.** `polygon.ring_keyed`
is the one memory for functions of rings (`ring_area`, the verdict-and-cut of a region, a
record's ring facts, the regions of a polygon and of a stroke). A snapshot is one *generation*
(`polygon.snapshot_generation`; `snapshot_records` runs in it): an answer asked for by the
snapshot being taken or the one before is LIVE and is never dropped, so **an unchanged plan is
answered from memory on every tick, whatever its size** — zero cuts, zero inflations. What is
bounded is the STALE answers — the ring an outline had before its last edit, a builder's own
rings, anything asked outside a snapshot: at most `HELD_VERTICES` = 262,144 vertices of them per
memory, keys and answers together, the least recently asked dropped first, settled at the end
of every snapshot. A ring of more than `MAX_ITEM_VERTICES` is never hashed and never a key.

Two forms came before this one, and both were wrong in a way a green suite did not show. An
`lru_cache` bounds the number of answers — 2,048 answers about an outline of 4,000 vertices
that is being dragged were a gigabyte. A cap on the vertices held, dropping the least recently
asked (fix round 3), bounded the memory and **recomputed the plan on every tick** once the plan
was larger than the cap: a snapshot asks in the same order every time, so each answer was the
oldest when its turn came — 160 polygons of 1,000 vertices re-cut all 160 regions per idle tick
(4.6 to 5.3 s where 0.2 s had been), 110 closed fences took 14 s. *A cache must hold its
working set; bound what is beyond it.*

*What a live plan holds.* No cap: linear in the plan. An accepted outline's rings are its
record's own, and its key is the outline as drawn — the same ring when that turns
counter-clockwise, one more copy when it does not; a REFUSED item has no record, and its key
is all that is kept. Measured (review of fix round 4): 130 bytes a vertex for an accepted
polygon once its record is gone — 400 polygons of 3,000 vertices hold 155.9 MB, and
`_polygon_regions` then counts 2,403,200 vertices, 9.2 times `HELD_VERTICES`; 112 bytes a
point for a refused line — 20 lines of 16,384 points hold 36.8 MB. Per item at most about
1.8 MB (the largest key there can be); an accepted outline of 3,500 vertices about 0.45 MB.
The form before this one capped each memory at 27 MB, and recomputed the plan for it.

*One snapshotting scene per process, and one call that forgets.* The generation is the
PROCESS's clock; nothing says whose snapshot it is. **One snapshotting scene per process is
the supported case.** More are correct and recompute: two scenes snapshotted in turn still
find their answers (the one before counts); three in turn find them stale — measured by the
review of fix round 4, every scene's 160 polygons cut again on every tick. A snapshot that
raises half-way leaves the next ones correct. And because what a snapshot asked for is dropped only by LATER snapshots, a plan
that is gone stays held until two more have run — after `scene.clear()` with the 3D view
closed, forever (measured: 321,280 vertices, about 30 MB). So there is one public call in
`snapshot_records`' module: **`ui.view3d.snapshot.clear_outline_cache()`** drops everything the
outline memories hold, live and stale — every `ring_keyed` memory and the circles' — and the
next snapshot is a first one. The workspace calls it when the document changes (a plan is
opened, a new one made) and when the 3D view closes; it is also how a second scene is
snapshotted in one process without the first one's answers in the way. One consequence
worth knowing: the CUT of a region is asked for when it is made and when the solid is built,
not on idle ticks, so in a plan above the cap it goes stale and may be dropped — a full rebuild
(a new sync, `reset()`) then cuts those regions again, once. `cut_region`,
`is_buildable_region` and `is_region_too_large` share one memory (a refusal is remembered with
its words); `is_simple_ring` is not remembered.

**A resolved outline says so.** A polygon that crosses or touches itself does not arrive as it
was drawn: the snapshot resolves it by the non-zero rule — the rule the 2D shadow fills a
caster's own footprint with (a bow-tie's two lobes, 60,000 cm² both ways) — into buildable
regions. Such a record carries `params["outline_resolved"] = True` (`PARAM_OUTLINE_RESOLVED`; the
key is absent otherwise), and **if it is a HOUSE it carries no `ridge`**: the ridge item was
drawn for the outline as drawn. Do not guess from the ring count — one resolved outline is a
single ring of ten vertices, another three rings, another an outer ring with a hole. The
**The regions of a record stand in a stated order**: by the smallest vertex of their outer ring
(x, then y; `snapshot._in_order`) — not in the order the clipper happened to hand its rings
out, which changed with a clipper mode (seven outlines of 13,740 when the plain union went from
a tree to a list). Every answer of the clipper is put in that order BEFORE it is judged,
because regions are paid for and cut one after the other out of one budget. A region's HOLES
stay as the reading gave them: the cut joins holes from the right, and holes that reach equally
far right in the order they come, so that order is part of the cut that was proven. The
recipe for a builder that needs ONE plain outline (a gable roof, a bed's frame): build your shape
only when the record has one footprint, no holes, and no `outline_resolved`; otherwise build
`record.regions` as a block — `prism_mesh(record.footprints, height, record.holes)` — never
`footprints[:1]`. The resolved vertices sit on pyclipper's 1/1000 cm grid, and parts that met in
a single point stand 0.002 cm apart where the region could not be cut otherwise. A vertex placed
twice in a row (a double click, a closing vertex equal to the first) is dropped and resolves
nothing. The canvas *paints* a self-crossing polygon with Qt's odd-even rule, which agrees with
the non-zero rule for a bow-tie and not for a pentagram (its centre: filled by the shadow and so
by the solid, left open by the paint).

**What the snapshot leaves out.** By design, silently: invisible items, items without an object
type, items that cover no ground (text, groups, a one-point polyline), and `ROOF_RIDGE` items —
a ridge is its HOUSE's `ridge` param, and the Qt 3D view's decal for the ridge line is not carried
over. Because something is wrong, and **reported**: an item whose record cannot be built
(malformed metadata, non-finite geometry — any exception is contained to that item), a second
item carrying an id already taken (the lower one wins), an outline that cannot be made into
buildable regions, one that is too large (above), and one with a length beyond `MAX_LENGTH_CM`
or a height below `MIN_HEIGHT_CM`. The return type is the plain
`dict[str, Record]` it always was; the report is an optional keyword-only out-parameter:
`snapshot_records(scene, at_date, skipped=my_list)` appends one
`SkippedItem(item_id, kind, reason, error_type, error_message)` per such item (the list is the
caller's and is not cleared). A `SkippedItem` is plain data and safe to keep: `reason` is a
`SkipReason` code — `record_failed`, `duplicate_id`, `outline_unbuildable`, `outline_too_large`
(nothing is wrong with its shape; the 2D plan shows it as it is), `out_of_range` (a
length beyond 10 km, a height of 1e300 or of 1e-46) — which the UI maps to
a translated text (never show the value); `error_type` and `error_message` are the exception's
class name and message as strings, empty when nothing was raised. It does not hold the exception
(its traceback would keep the scene and the item alive), and two reports of one failure are
equal. Each is also logged once per item and kind of failure (the exception's type), not once
per edit — `record_failed` as an error with the traceback, the other codes as a warning with
the message; after 2,048 different failures one line says that further ones are
not logged, and none are. The wiring (L1.3) must pass a list and show it (for
`outline_too_large` that is an acceptance criterion, see above) — and
`SceneSync.failures` — where a user can find them.

Where the local frame hangs: the circle's centre; `rect().center()` of an ellipse or rectangle;
the centre of the vertex bounding box of a polygon or polyline (`ui/canvas/footprints.item_outline`).
Two consequences worth knowing before reading a diff: a resize that keeps a corner fixed moves the
centre, so it is geometry *and* transform; and a **measured** plant's footprint is its canopy, not
the circle the user drew, so resizing that circle changes nothing.

**The range of a length.** No length of a record exceeds `MAX_LENGTH_CM` = 1e6 cm (10 km): the
height, a stroke width, every coordinate of `footprints` / `holes` / `path`, the transform's
position and base, every float in `params`. `Record`, `Transform` and `Params` refuse anything
beyond it (`RecordRangeError`), an infinite value included, and the snapshot reports such an item
with the code `out_of_range` instead of making a record. A builder may therefore take every
number it reads for a finite float32 with centimetre resolution to spare — a plan edited by hand
can hold a height of 1e300, and no builder has to know. Two things follow for builders:
`Mesh.from_arrays` raises `MeshError` for a value that is not finite once it is float32 (build an
invalid mesh for a test with `dataclasses.replace(mesh, positions=…)`, not through it; `Mesh.merge`
holds a single part to the same rule), and
`prism_mesh` raises for a height or coordinate beyond float32 before computing with it.
The range has a floor as well: a height below `MIN_HEIGHT_CM` = 1e-3 cm is refused like one
beyond the bound (1e-46 is a positive number and exactly zero in float32 — a solid without a
height), and `prism_mesh` gives no geometry for a height that is zero in float32. **Every float
in `params` is taken for a length** and held to the bound; a builder that needs a float that is
none (a ratio, an angle) names its key in `record.DIMENSIONLESS_PARAMS` — empty today — and the
refusal's message says so.

**The record grid.** Lengths are snapped to 1e-7 cm, angles to 1e-9° (`quantize_cm`,
`quantize_deg`), so the same geometry reached along two float paths is one record. This is
load-bearing, not hygiene: without it a HOUSE with a ridge was rebuilt on 689 of 1,000 moves
(ADR-059 decision 5).

**Signatures and the diff.** `geometry_sig`, `transform_sig` and `material_sig` are hashes of the
three field groups; `Record.same_geometry` / `same_transform` / `same_material` compare the
signature first and then the values, because Python hashes collide on real edits
(`hash(-1.0) == hash(-2.0)`). Use those methods — or `diff` — never `a.geometry_sig == b.geometry_sig`
on its own. A signature compares two snapshots of the *same item*; it is not a content address
across items (the seed is the item id).

`diff(old, new)` returns `SceneDiff(added, removed, transform, material, geometry, reordered)`:

| Edit | Diff |
|---|---|
| move, rotate | `transform` |
| recolour (fill; a polyline's stroke) | `material` |
| height, centred resize, vertex edit inside the bounding box, a plant growing with the date, a ridge edit (on its HOUSE) | `geometry` |
| one-sided resize, vertex edit that grows the bounding box | `geometry` + `transform` |
| a bed's height (on each plant in it), re-parenting a plant onto or off raised soil, a bed resized so that a linked plant is no longer inside it (§8.29.6) | `transform` — the base |
| select, deselect, hover, rename, re-parenting between parents without raised soil, a rotation of a circle about its centre | empty |
| create / delete, hide / show | `added` / `removed` |
| arrange (bring to front …) | `reordered` only — never geometry, no engine call |

The three lists are independent: an item appears under each aspect that changed and no other.

**The sink protocol** (`core/scene3d/sink.py`) — eleven methods: `begin`, `commit`, `add(item_id,
parts, transform, material)`, `remove`, `update_transform`, `update_material`,
`replace_geometry(item_id, parts)`, `set_sun(SunState)`, `set_ground(GroundSpec)`,
`set_selection(Selection)` (the selection ring, since L1.8 — §8.29.8) and `clear()`.
Every call but `clear` sits inside `begin`/`commit`; `add` takes an id the sink does not hold,
every other item call one it does; `parts` may be empty (an item without a solid still has a pose
and a material). A part with `tinted=True` is multiplied with `material.tint_linear()` by the
sink. **`clear()`**: after it the engine holds nothing — no items, no sun, no ground — and no
transaction is open. It is legal at any time: inside a transaction (it aborts it), outside one, on
an empty sink. An engine sink must implement it so that it also works after one of its own calls
failed half way.

**`SceneSync`** (`core/scene3d/sync.py`) owns the last applied snapshot and a sink.
`apply(records, sun=None, ground=None)` diffs, runs builders for `added` + `geometry` only — all
of them *before* the sink is touched — and sends one transaction, or nothing. A sun or ground
handed to the same `apply` travels in that transaction, so a clock tick that moves the sun and
grows the plants is one commit; `set_sun` / `set_ground` send one alone, once per change. A
builder that raises is contained (no parts for that item, listed in `failures`, logged). A builder
registered or replaced after an item was built is noticed: the next `apply` rebuilds that item.
The match is by identity, which is a contract on the registry: `builder_for(kind)` returns the
SAME object for the same kind until a `register` changes it, and every `register` moves
`BuilderRegistry.version`. `SceneSync` looks for items to rebuild only when the version moved, so
an idle `apply` asks the registry nothing (a registry without a `version` is compared on every
apply, as before).

*Failure and recovery.* A sink that raises leaves the engine in an unknown state with its
transaction open; the sync is then *poisoned* and every call raises `SyncStateError`.
`reset()` is the way back: it calls `sink.clear()` and forgets the records, the failures, the
poison flag and the sun and ground it remembered, so the next `apply` re-adds every item and
re-sends sun and ground. If `clear()` raises, the sync stays poisoned.

| Situation | What to call |
|---|---|
| a new plan, or another plan opened | nothing special — `apply(snapshot)`: it removes what is gone and adds what is new |
| a sink call raised (`SyncStateError` afterwards) | `reset()`, then `apply(snapshot, sun=…, ground=…)` |
| the engine's scene was destroyed around the same sink (view rebuilt, device lost) | `reset()`, then `apply(…)` |
| a new sink object | a new `SceneSync` |

`sync.expected_state()` returns what a protocol-abiding sink holds right now (one from-scratch
apply into an empty `RecordingSink`). Tests compare it with the sink's own state — it is the only
way to catch a sink that silently *ignores* a call, `clear()` above all. **Precondition:** nothing
was registered in the registry since the last `apply`. The reference is built with the registry
as it is when asked; between a registration and the next `apply` the sink still holds what the
old builders made, and the two differ until that `apply` has run.

**How to write a builder.** A builder is `Callable[[Record], tuple[MeshPart, ...]]` — a pure
function of the record's *geometry part*.

1. Build in the item-local frame: the anchor is the origin, z = 0 is the item's own ground, the
   top is `record.height_cm`. Never add the item's scene position; never read `record.transform`,
   `record.material`, `item_id`, `name` or `parent_id` (the seed is `record.params["seed"]`, via
   `build.item_seed`).
2. Return `Mesh.from_arrays(positions, normals, colors, uvs, indices)` wrapped in
   `MeshPart(mesh, material_kind, casts_shadow, tinted, name)`. Colours are **linear** RGBA
   (`color.srgb_to_linear`). Where a part takes the item's own colour, leave it neutral and set
   `tinted=True` — then a recolour never calls the builder. Glass, water and ground detail set
   `casts_shadow=False`; every other built part casts, whatever height it was built at (ADR-065).
3. Cover the ground the record covers: iterate `record.regions` (or pass
   `record.footprints, height, record.holes` to `prism_mesh`). A hole is not built over.
4. Register it: `registry.register("HOUSE", build_house)` on the `BuilderRegistry` instance the
   wiring hands to your package. Kinds without a builder get `default_builder` (a prism of the
   outer rings minus their holes up to the height; nothing without one; a `ValueError` — which
   `SceneSync` contains — for a ring that crosses itself, which no record from the snapshot has).
   Register the same function object once; do not hand out a new callable per lookup.

**How to test a builder** — no GPU, no Qt:

```python
from open_garden_planner.core.scene3d import (
    BuilderRegistry, RecordingSink, SceneSync, verify_builder,
)

parts = verify_builder(build_house, record)          # the contract, one call
# tuple of MeshPart · deterministic · ignores transform, material, id, name, parent ·
# every mesh validates · mesh top == record.height_cm (±1 %; height_tolerance=0.03 for plants,
# height_tolerance_cm=0.5 for an absolute gate) · seen from above, two bounds on EXCESS:
# no hole of the footprint built over (hole_cover_limit, default 0.5; None = off; a hole
# narrower than 10 cm is a sliver and is not judged) and nothing
# further than plan_margin_cm outside it (default 50; 0.0 = strictly inside; None = off).
# Neither asks for coverage: a flower, a tuft, the pickets of a fence fill a fraction of their
# footprint and pass.

registry = BuilderRegistry()
registry.register("HOUSE", build_house)
sink = RecordingSink()
sync = SceneSync(sink, registry, validate=True)
sync.apply(records)                                   # e.g. snapshot_records(bench plan)
assert sync.failures == {}
assert sink.item(house_id).parts[1].material_kind == "roof"
sink.clear_calls()
sync.apply(moved_records)                             # a move …
assert sink.ops() == [("begin", None), ("update_transform", house_id), ("commit", None)]
assert sync.build_count == len(records)               # … built nothing
```

Run `verify_builder` over every record your builder handles in all THREE committed plans —
`bench_small.ogp`, `bench_large.ogp` and `scene3d_edge_cases.ogp`, which holds the shapes the bench
plans lack: a closed fence, a nearly closed one, an open U, a turned house with its ridge, an
ellipse, a turned raised bed with plants, a pot, a concave polygon, a ladder drawn as one stroke
(four holes), a fence that stays open, and a house whose outline crosses itself (resolved: three
rings, no ridge)
(`tests/integration/test_scene3d_edge_plan.py` is the template). Assert the invariant that makes
diffs safe after each step of an edit sequence: the sink's `state()` equals
`sync.expected_state()` (`tests/integration/test_scene3d_pipeline.py::Pipeline`). And add a mutant
for each rule your builder must keep to `scripts/mutation_check_scene3d.py`.

**Ported from the spike** (`spike_q3d/meshes.py`, deleted in L1.10): `MeshData` → `Mesh`,
`uv` → `uvs`, flat `indices` → `(m, 3)` (`Mesh.from_arrays` takes either), `MeshData.concat` →
`Mesh.merge`, `translated(mesh, …)` → `mesh.translated(…)` *within the local frame*;
`normal_vs_winding`, `srgb_to_linear` and `item_seed` kept their names. The drift guards that
kept the ported helpers equal to the spike's now compare them with the spike's values frozen in
`tests/data/l0_spike_reference.json` (§8.10.13).

### 8.29.2 The engine package — `ui/view3d/quick3d/` (L1.2)

The other side of the `EngineSink` seam: Qt Quick 3D. The decision, what was ported from the
spike and every measurement are the **ADR-048 addendum "L1.2"**; the engine's traps are PF-E3D-06
and the `ogp-3d-renderer` skill. The workspace (§8.29.3, L1.3) embeds this package's host; since
L1.9 that is the product's 3D view.

**The package.** It is the only place in the product that imports `PyQt6.QtQuick3D`, `QtQuick`,
`QtQml` or `QtQuickWidgets` (it does not import the last one at all), and inside it only two
modules do. Everything that is a decision rather than a Qt call lives in an engine-free module,
which is why the GPU-less test run covers it.

| Module | Engine? | What it is |
|---|---|---|
| `core/scene3d/interleave.py` | Qt-free | `engine_buffers(mesh)`: a `Mesh` as the bytes the engine uploads — stride 48, little-endian (position @0, normal @12, linear colour @24, uv @40), uint32 indices, bounds. THE place a mesh crosses into the engine frame |
| `adapter.py` | no | `Quick3DSink` (the `EngineSink`) and `EngineScene`, the narrow boundary it drives |
| `lifecycle.py` | no | **the host's state contract** — its module docstring is the one place it is written down — the six states as a pure function of the facts (`state_of`), and the words of every refusal |
| `materials.py` | no | material kind → QML part component; the tint rule |
| `look.py` | no | `Look` — a mood as plain data — and `NEUTRAL_DAY`, the one look of L1.2 |
| `shots.py` | no | `PerspectiveShot`, `TopDownShot`; `top_down_pixel`, our own projection |
| `qt_messages.py` | no | Qt's messages recorded and classified (by level first) — for rendering on the calling thread only; the graphics adapter read from Qt's log |
| `runlog.py` | no | a line-flushed log; a watchdog that says why before it ends the process; and the second process that ends what the watchdog cannot |
| `selftest.py` | lazy | the 3D part of `--selftest`: the scene, the judge, the run |
| `geometry.py` | **yes** | `BufferGeometry`: `EngineBuffers` → `QQuick3DGeometry`, one upload per object |
| `host.py` | **yes** | `Quick3DHost`: the `QQuickView`, the facts it reads from Qt, the `EngineScene` (it owns every Model), grab, pick, camera, look, `health()` |
| `offscreen.py` | **yes** | `render_records(...)`: records in, one `QImage` out, no window — for processes that own themselves |
| `qml/Garden.qml` + 4 shaders | — | the scene; one part `Component` per material kind |

Importing the package itself is free (`__init__` is a docstring); the engine loads when `host` or
`offscreen` is imported. Measured in the running app on the dev box: the package 1 ms, the sink
with `core/scene3d` 17 ms, the engine bindings 17 ms.

**One Model per mesh part, one geometry object per Model lifetime.** `Quick3DSink.add` creates
one engine `Model` per `MeshPart` (a part without triangles gets none), each with its OWN
geometry object and its own material instance. `remove` destroys them; `clear()` destroys
everything. `replace_geometry` keeps every Model a new piece of the same reuse key (kind,
surface, ground detail, fill picture) takes and loads the new buffers into that Model's own
geometry object (`BufferGeometry.reload`, #531); only the Models no piece takes are destroyed,
and only the pieces no Model fits get new ones. A geometry object is never handed to a second
Model (the spike: a blank frame and 0 of 20 picks), and a live Model is never handed a second
geometry object (ADR-069: it draws NOTHING while it still picks). Loading into the object the
Model already has draws — pinned in pixels on every render tier (the ADR-069 addendum of
2026-11-24). The sink counts `models_reused`, `models_destroyed` and `items_retired`; the
workspace releases the engine's caches by `items_retired`.

**A move or a recolour uploads nothing.** `update_transform` sets the Models' `position` and
`eulerRotation.y`; `update_material` sets their tint. The upload counter (`BufferGeometry.uploads`,
read by the render tier around each edit) does not move. One exception since L4, and it
is throttled: a lawn's cut-outs are the other items' outlines in its frame, so a move
over a lawn (or of the lawn) changes the lawn's geometry. The controller applies a change
of the context params alone at most once per `CONTEXT_REBUILD_MIN_MS` (400 ms), the
first at once and the last in a trailing pass; the item's own move is never late
(senior review of #388: 30 lawn rebuilds in 30 drag steps before).

**Frames, once.** A mesh is mapped to the engine frame in `engine_buffers`; a record's transform
becomes a Model pose in `engine_pose` — position `(east, base, −north)`, `eulerRotation.y =
+rotation_deg`, measured on the engine to be the counter-clockwise turn seen from above (the
proof L1.1 left open); the sun and the ground are mapped in the sink; camera placements and pick
results are mapped in the host, with the same `core/scene3d/frame.py` functions. `Garden.qml`
converts nothing.

**The tint rule.** For every material kind: `albedo = vertex colour × tint`, in linear light.
The tint is the item's `Material.tint_rgba` for a part with `tinted=True` and white otherwise;
it is a property of the Model, never baked into the vertex buffer. `vc`, `roof` and `glass` take
it as `PrincipledMaterial.baseColor` (the engine linearises it); `foliage`, `grass` and `water`
take it as a linear `vec3` uniform computed in Python. Measured on one swatch per kind: 171 and
169 of 255 for the two paths.

**Light.** `set_sun` hands over the unit vector the light travels along (the negated sun vector
from `core/solar`); the host turns it into the rotation that puts the light's local −Z onto it.
A sun below `MIN_SUN_ELEVATION_DEG` — the 2D shadow overlay's own threshold — switches the sun
off; a flat fill light remains, so a night is dim rather than black (the night rig is L1.4).
L1.2 has ONE look, `NEUTRAL_DAY`: the spike's noon rig (sun `#fff1dc` × 1.9, exposure 0.85), a
plain sky colour and no image-based light probe; the fill is the mean of the noon sky's top and
horizon in linear light times the spike's probe exposure — derived, not chosen. L1.4 replaced it
with `core/scene3d/look.LookSpec` (§8.29.4); the flat fill remains only where no sky texture lights
the view.

**Two views.** The perspective view is the one people look at: filmic tone mapping, exposed by
the look. The **top-down shot** is the truth view: orthographic, north up, NOT tone-mapped — a
pixel is the surface's linear radiance — and its projection is plain arithmetic
(`shots.top_down_pixel`), which is what lets a test say where a box must be.

**The host is a state machine.** `Quick3DHost` is a `QQuickView`; `container()` wraps it for a
QWidget layout (`QWidget.createWindowContainer` — a native window: sibling widgets do not paint
over it). Never a `QQuickWidget`: with the container beside the 2D canvas the top-level window
stays a raster surface and a 2D pan step costs the same (×0.97 measured); a `QQuickWidget` in
the same place turns the window into a Direct3D surface. Create the host once, keep it, hide and
show it.

A Qt Quick window can be asked for a frame at moments when answering kills the process — not
with an exception: the grab returns a correct image and the process dies in the next passes of
the event loop — and at moments when the answer is a picture that is not the scene (PF-E3D-06).
So the host never guesses. `host.state` is derived on every call from facts the host reads
from Qt (`Quick3DHost._facts()` → `lifecycle.state_of`, a pure function whose whole truth table
runs in the unit tests) plus the two things Qt cannot report: the one offscreen frame was
taken, and `close()` ran. There is no "was shown" flag: an embedded host is shown, hidden,
resized and collapsed by its parent, which asks nobody.

**The contract is written down in ONE place: the module docstring of
`src/open_garden_planner/ui/view3d/quick3d/lifecycle.py`** — the facts, the six states, what
each state promises, which call is legal in which state, what `wait_ready()` means and what
raises what. Nothing else restates it — not this section, not ADR-048, not PF-E3D-06, not the
`ogp-3d-renderer` skill, not `host.py`. It stood in nine places once, and three of them were
wrong (review round 3); `tests/unit/test_quick3d_packaging.py` now fails a second copy of the
state table. Read it there before calling the host. What this section adds is how to live
with it:

- **The workspace needs `wait_ready()` nowhere on the GUI thread.** It is a nested event
  loop, and it takes user input: clicks, keys, timers and other objects' slots run inside
  it. A view shows itself — Qt draws it when the platform asks. A click, a hover, a tick
  that draws just calls: `try: host.pick(x, y)` / `except HostStateError` — the host takes
  the frame it needs itself. Never call `wait_ready()` from a timer slot, a sync tick, a
  paint or a resize handler. `grab()`, `pick()` and `project()` never run the event loop.
- **A tick that draws stops at its first `HostStateError`.** In the steady state `pick()`
  and `project()` take no frame at all (500 + 500 calls: 0 frames); after a resize, one.
  While the render target is behind they refuse on the evidence of ONE frame and take no
  other until a sign of progress is counted, the facts change, or 0.25 s have passed — so
  the next call of the same tick would get the same answer. (Review round 5: they took a
  frame per call — a tick that projected 200 labels spent 0.4 to 0.8 s on 200 refusals.)
- **Where a frame must be HAD and the caller can wait — an export, a tool, a test — call
  `wait_ready()` and act on its answer.** Do not reason about passes of the event loop: Qt
  delivers some resizes inside the call that caused them and others later (PF-E3D-06), and
  the main window the workspace is embedded in is put into full screen by
  `application.py`. It starts no pass of the event loop once its timeout — 1 s by default —
  is up, and it returns within that PLUS whatever was queued on the event loop when its
  last pass began: one pass delivers the whole queue (0.2 s asked, 1.80 s taken behind six
  handlers of 0.3 s); only `wait_ready(0)` is bounded by itself. It answers False after
  half a second of silence — time the event loop was idle, not time it was busy with
  something else; False is not "never", the cause may go. The first show of a process is
  the slow one (its first expose creates the graphics device) and overruns the default as a
  rule: True came after 0.70 to 0.92 s for a top-level host and after 0.96 to 1.73 s for an
  embedded one. Where that takes longer the answer is False while the host is on its way:
  pass a longer timeout (it costs nothing when nothing comes), or ask again.
- **A refusal is an answer.** `HostStateError` says "not now", names the fact that is missing
  and what to do; a caller that draws on a timer skips that tick. `EngineError` says the
  engine failed.
- **`grab()` on a live host is the synchronisation point**: it renders the current state now
  and reads it back. Do not wait for `frameSwapped` to be sure of a frame (PF-E3D-06).
- **`pick(x, y)` answers for the frame rendered last** and returns the item id, the part index
  and the hit point in the SCENE frame. "No hit" never means "could not look": a scene
  function that fails is an `EngineError`, not an empty answer.
- **A host is closed by `close()` — and by Qt**, when the widget that parents its container
  is destroyed (closing the main window does that). The host asks Qt on every call, so it
  reads closed either way and never raises sip's `RuntimeError` from a deleted C++ object.
- **A backend that renders no 3D says so.** Under the software scene graph — what
  `QT_QPA_PLATFORM=offscreen` selects — `renders_3d()` is `False` and `grab` / `pick` /
  `project` raise `EngineError`: a frame without the garden must not pass for one. Nothing
  collapses or minimises there either, which is why the default test tier checks the state
  machine's logic with the facts put where a window system would put them, and the render
  tier checks that Qt really reports them (§8.10.8).
- **Every property write is checked.** A name `Garden.qml` does not declare is an
  `EngineError` that names it — not a dynamic property that swallows the value.

The contract is tested from three sides: the truth table over every combination of the facts
(`tests/unit/test_quick3d_lifecycle_states.py`); the host's plumbing, with the facts put in
place (`tests/ui/test_quick3d_host.py`); and Qt itself —
`tests/integration/test_quick3d_lifecycle.py`, one call order per child process, because the
failure it guards against is a dead process, not an exception, judged against a table of what
a truthful host must answer and never against the state the host reports. Its last test is a
seeded random walk: 250 things a parent can do to an embedded host, in an order nobody chose,
and after each one either the scene at the size Qt gives for the window, or a refusal.

**Teardown and recovery: one owner.** The host owns every Model and its geometry —
`EngineScene.clear()` destroys them all, switches the sun off and drops the plan ground — and
the sink holds handles as names. `Quick3DSink.clear()`, the `EngineSink` verb that
`SceneSync.reset()` calls, asks the host once and empties its own books in a `finally`: legal
inside a transaction an engine error broke half way, twice in a row, and on a host that is
closed or destroyed, where it simply forgets.

A LIVE engine that cannot destroy a Model is the other case, and it is exception-safe too. A
Model leaves the host's books only when the engine confirms it — the Model is deleted or
retired — so after a failed `destroy_part` the handle is still a live part, and after a failed
`clear()` (which tries every Model, then the sun, then the ground, and raises one `EngineError`
at the end) `part_count()` still equals what `engine_parts()` reads from the engine. The sync
stays poisoned, the next `reset()` tries the same Models again, and until one `clear()` went
through the sink refuses `begin()`: its books are empty, the engine is not, and nothing is
built on that. `close()` goes through whatever a Model's teardown said (the Model dies with
the view) and counts the host as closed only at its very end — a `close()` that raised can be
called again.

One sink per scene: `Quick3DSink(host)` and `sink.attach(host)` refuse a host that already
holds Models (`SinkProtocolError`). They refuse rather than clear, because clearing would
destroy what another owner is showing.

Recovery after a failed engine call is `sync.reset()`, then `sync.apply(...)`; when the engine
itself died, `sink.attach(fresh_host)` in between points the emptied sink at a new host. It is
proven for every engine call the sink makes — one call fails in mid-transaction, reset, apply
— against `sync.expected_state()` (§8.29.1), on a list-backed engine, on the real host, and in
pixels; and with an engine that REFUSES to destroy, where no `reset()` may report success
while a Model is left.

**Trouble in a live view: `health()`.** `render_records` raises on a shader or QML error; a
SHOWN view has nobody to raise to, and a frozen exe has no stderr. What Qt reports about a
shown host ON THE GUI THREAD is collected in `host.health()` — a frozen `HostHealth` — and
written to the app's log (`app.log`, ADR-052) as it arrives:

| Field | From | Means |
|---|---|---|
| `qml_warnings`, `qml_warning_count` | the QML engine's `warnings` signal | a binding failed at run time, a scene function threw (file and line included); the first 50 are kept and logged, all are counted, and the log says once that further ones are only counted |
| `scene_graph_error` | the window's `sceneGraphError` signal | Qt could not create the graphics device: the host will never be live, and `wait_ready()` says so at once |
| `frames_presented` | `frameSwapped` | 0 some time after `wait_ready()` said yes: nothing reaches the screen. (With the display asleep it stays at 1 — never wait for a count) |
| `ok` | — | no QML warning and no graphics failure |

It is a poll surface: the workspace (L1.3) asks on a timer and turns the answer into a notice;
it answers in every state, also on a closed host. Three things about it are not negotiable:

- **There is no Qt message recorder for a shown host, and none may be added.** Qt renders a
  shown window on a thread of its own; PyQt's message-handler trampoline needs the GIL; and a
  render-thread message that arrives while the GUI thread sits in a Python-called `hide()`
  deadlocks the process for good — every run, on Direct3D 11 and on xcb (ADR-048, review
  round 2; pinned by a control in the lifecycle matrix). What keeps the product clear of it
  is a STATIC guard, an AST scan over all of `src/` (`tests/unit/test_quick3d_boundary.py`):
  the two Qt calls that install a process-wide Python callback (`qInstallMessageHandler`,
  `QLoggingCategory.installFilter`) may be named only by the recorder module, the recorder's
  `install` may be reached only from `offscreen.py`, and a render-thread signal may be
  touched only through the one queued-connect helper. **It is necessary, not sufficient**:
  it cannot see a handler that a third-party package installs (pytest-qt does, in tests),
  nor a Python override of a virtual that Qt calls on the render thread — and the host does
  not refuse to show itself beside such a handler (ruled out in review round 3: it cannot
  know whose it is). The one exception on record — the L0 spike's process-wide Python
  handler beside shown windows, only under `--spike-q3d` — left with the spike in L1.10.
- **`sceneGraphError` is connected, always.** With no slot on it Qt answers a failed graphics
  initialisation with a modal error box and then aborts the process — the whole 2D app.
- **No Python runs on Qt's render thread.** The two signals Qt may emit from it are connected
  QUEUED; the host counts every slot call that arrives on another thread
  (`slot_calls_off_the_gui_thread`), and the render tier requires 0.

What `health()` cannot see: a shader of a shipped material that does not compile — that is a
Qt message, and the frame still renders, without that material. **Shader errors of the shipped
shaders are caught before release, not at run time**: the render tier and the frozen
self-test compile every one of them on the calling thread, under a recorder, and the tier
shows that a shown window draws what that offscreen frame draws.

**The offscreen path — for processes that own themselves.** `offscreen.render_records(records,
shot=…, sun=…, ground=…, size=…)` runs the real `SceneSync` → `Quick3DSink` → `Quick3DHost` on a
host that is never shown — records, sun and ground in one transaction — reads one frame back and
closes the host: one host per frame, because a never-shown host has exactly one (the
contract). It is for the self-test, a tool, a test. **Not for the running app:** each call blocks the GUI thread for 0.4–1.3 s and
creates and destroys a graphics device, the pattern behind the memory growth ADR-048 criterion
10 still has open; the app shows a host and keeps it. The clock (`open_ms`) stops at the
finished readback. Every Qt message of the render is recorded; a QML error or a shader that
does not compile raises `RenderError` (which carries the recorder's report as `.qt`) — the
frame would have rendered anyway, in the wrong colours — and so does a backend that renders no
3D. This is the one place a Qt message recorder is installed, and it is safe only because a
never-shown window is rendered on the calling thread: the recorder counts every message that
arrives on another thread (`frame.qt["other_threads"]`, required to be 0 by the render tier
and by the self-test itself), and the call refuses to run while a Qt Quick window is shown in
the process. A builder that failed is contained by the
pipeline and leaves its item without a solid: `OffscreenFrame.build_failures` names every such
item, and the self-test and the render tests require it to be empty. The call leaves the
process as it found it: no output unless a `log` is passed, the Qt message handler and Qt's
logging rules put back. A process that owns itself wraps the call in `runlog.watchdog`: when
the time is up the reason, then every thread's stack, are written to the log and the process
exits with code 1. With `supervised=True` a second process ends the first from outside ten
seconds later if it is still there — on Windows the in-process exit was measured not to end a
process deadlocked inside Qt (PF-E3D-06). One watchdog per process at a time: a second one
while the first is armed raises `WatchdogError` (the timer behind it is one per process, and
a supervising process acts for exactly one block).

**The self-test.** `--selftest` (`main._run_selftest_bounded` → `quick3d/selftest.py`) renders
one hidden 160 × 120 frame from the bundle's own QML and shaders — a lit box, its shadow, one
swatch per material kind, so every shipped shader is compiled by the real backend — and judges
the pixels with a pure function: the box where our projection puts it, meadow beside it, shadow
where `core/shadow_geometry` puts the 2D shadow, every swatch drawn, no builder failed. It
needs no GPU (§7.4). ONE watchdog bounds the whole command — the Agent API block and the A1
checks as well as the render — and one log records it: after 300 s the reason is written in
words, then every thread's stack, and the process exits with code 1. The watchdog is
supervised: the exe starts itself a second time with the internal flag
`--selftest-supervisor`, and that process terminates the first — exit code 1, the reason in
the log — when it is still alive at 310 s. It acts for ONE block of ONE process and for
nothing else: the process is named by pid and creation time and must be the supervisor's own
parent (in the frozen build: running the same image); the block by a random nonce in the name
of its release event — a name per process let a finished block's late supervisor terminate
the block after it (PF-E3D-06); and arguments it may not act on end it with exit code 2 and one
line, before anything is opened. The safety net is checked like the subsystems it guards: on
Windows the self-test FAILS when that process did not start, refused, never found this block
(exit code 4 — it used to leave with 0, like one that did its job), failed itself (3 — also
when its own wait fails, which read as 0 until review round 5), or did not leave within
15 s of its release (`[selftest_supervisor]` in the log; its line on stdout is `FAIL
self-test supervisor -> …`, so it cannot be mistaken for a render failure). It also fails
when a Qt message of the render arrived on another thread than the one that rendered.

**What is not here.** No input handling and no orbit camera (L1.3); no look presets, sky, fog,
night rig or wind animation (L1.4, now §8.29.4) — `windTime` exists and stands still, and at 0 the wind
shaders move nothing: every vertex is drawn exactly where its mesh puts it, also one with the
full wind weight in a strong wind (the sway eases in over the clock's first two seconds).
"At rest" means the clock IS 0: a clock PAUSED at another value keeps the sway of that moment
in the frame. A truth probe — and the look story, when it animates the clock — pins
`windTime` to 0 or the wind strength to 0, not "paused"; no
ground texture
(L1.5: `set_ground` sizes the bare plan rectangle and the endless meadow, both in the one meadow
albedo); no builders beyond the default prism (L1.6, L1.7); no selection (L1.8).

### 8.29.3 The workspace — Plan / 3D / Split in the main window (L1.3)

Where the pipeline (§8.29.1) and the engine (§8.29.2) meet the app. The decisions and every
measurement are **ADR-060**; how it is tested is §8.10.9; what went wrong on the way is PF-E3D-07.
Since L1.9 the plan area of every main window — no switch; the default and what it costs are
§8.29.9.

**The parts, and which of them needs the engine.**

| Module | Engine? | What it is |
|---|---|---|
| `core/scene3d/camera.py` | Qt-free | `OrbitCamera`: a goal pose that input moves and a pose that follows it as a critically damped spring, integrated exactly; `frame_pose` (the pose that shows ALL of a plan: a stored orbit) and `opening_pose` (the view a plan opens with, #888: as close as keeps 97 % of its ground in view); the clamps |
| `core/plain_text.py` | Qt-free | plan text as text: `normalise_text`, `clip_text` / `clip_line`, `log_text`, `plain_tooltip` (§8.11) |
| `ui/sim_clock_subscription.py` | no | `connect_qobject(channel, slot)`: a QObject on the sim clock, never called after Qt destroyed it (ADR-053 addendum) |
| `ui/view3d/init_guard.py` | stdlib only | `Init3DGuard`: the start marker and the compatibility flag as a state machine |
| `ui/view3d/sync_controller.py` | no | `Scene3DController`: the plan revision, the clock and the net's quiet timer in, at most one pipeline pass per event-loop turn out |
| `ui/canvas/canvas_scene.py` (the 2D scene) | no | the PLAN REVISION: `plan_revision`, `plan_changed(int)`, and THE nudge `note_plan_changed()` (below) |
| `ui/view3d/orbit_input.py` | no | `OrbitInput`: an event filter that turns the 3D window's mouse, wheel and keys into camera calls |
| `ui/view3d/problems_dialog.py` | no | the list of what 3D could not show |
| `ui/view3d/workspace.py` | no | `Workspace`: the modes, the lazily built 3D pane, the notices, the timers |
| `ui/view3d/quick3d/host.py` | **yes** | three things the workspace asked of the host: `prefer_software=`, `install_event_filter()`, `release_cached_resources()` |

`workspace.py` imports no Qt Quick binding: the engine is built by `Workspace.engine_factory`
— by default `quick3d_engine`, which imports `quick3d.host` and `quick3d.adapter` when it is
called. That attribute is THE test seam (§8.10.9).

**Layout.** `Workspace` is a splitter: canvas | 3D pane. *Plan* hides the pane, *3D* hides the
canvas, *Split* shows both, and neither side can be dragged shut. Leaving Split keeps its
position for the next session at once (it used to be kept only by an app closed IN Split). The
pane is a strip above a stacked widget that holds either the engine's window container or a
message page. The strip is two parts: a row of controls (mode switch, "Reset 3D View") and,
below it, the notices, one per line — the status line, "N objects are not shown in 3D" with
"Show List", the compatibility line and, on a row of its own, "Try Hardware Next Time".

> **Rule: a sentence is a label that wraps; a button holds a short command.** A button
> cannot wrap: squeezed, it cuts its text with no ellipsis, and given its way it makes the
> pane as wide as its text. Split in a 1366 px window gives the pane 455 px, and the German
> "Try Hardware Next Time" alone needed 456 px of text. Strip buttons come from
> `workspace._command_button` (never narrower than their text); the outcome of a click is
> said in a label of the strip, never written onto the button (pinned at 1366 px in en / de /
> es).

> **Rule: nothing overlays the 3D view.** It is a native window; a sibling widget does not paint
> over it. A control or a notice for 3D goes into the strip above the view, beside it, or in its
> place — never on top. (The one floating thing in the workspace is the mode switch in Plan and
> Split, and it floats over the canvas — unless the hosting window adopted it, as the main
> window does: ADR-060 addendum, #796.)

**The life of the 3D pane** (`View3DState`): `not_started` → (first switch to 3D or Split: the
start marker is written, the engine factory runs) → `starting` → (the health poll sees the first
presented frame: the marker is removed) → `running`. Two ends beside it: `unavailable` (Qt
reported that it could not create a graphics device — a message, for the session, no retry) and
`failed` (building the engine raised — a message with "Try Again"). The host is never closed
and rebuilt on a mode switch; it is hidden with its pane and its scene stays.

**The pipeline pass.**

```
scene.plan_changed ─┐  (the plan revision moved)
date_changed       ─┴─► dirty ─► ONE posted event per turn ─► snapshot_records(scene, plan_date)
instant_changed ─► sun flag (light only: no snapshot)       ─► ground stage (L1.5's seam)
                                                            ─► SceneSync.apply(records, sun, ground)
scene.changed (a repaint no announcement explains)          ─► applied(TickReport)
    ─► (re)start ONE quiet timer, NET_QUIET_MS = 400 ─► the same pass, ONCE (reconciled=True)
```

**What starts a pass — the plan revision, and the net** (ADR-060 decision 5). A whole-plan
snapshot is O(total vertices) even when every record is cached, and `QGraphicsScene.changed`
fires for every REPAINT — a hover, a selection, a tool's preview under the mouse, the sun's
shadow while "Animate" runs. The first delivery took `changed` as "the plan is dirty": a
snapshot per repaint (a preview mouse-move cost 6.7 ms in Split against 1.0 in Plan on the
small bench plan, 18.3 against 0.7 on the large one). Now:

- **The fast path — what is announced.** `CanvasScene.plan_revision` moves exactly when plan
  CONTENT changed, at the chokepoints the scene and the undo stack already have: an item added
  or removed; a command executed, undone or redone (`set_command_manager` → `stack_changed`);
  a `GardenItem`'s position, transform, visibility, z or parent changing (THE item hook,
  `garden_item.handle_item_change`, which every item's `itemChange` calls first — pinned by a
  census of `ui/canvas/items`); a layer added, removed, reordered, shown, hidden, locked or
  made translucent (`layers_changed`); the canvas resized; the scene cleared; a geometry
  handle's every mouse move; and **THE nudge, `CanvasScene.note_plan_changed()`**, for a writer
  that goes round all of those. A moved revision marks the records dirty AT ONCE.
- **The net — what is not.** A `changed` with no revision move snapshots nothing; it (re)starts
  ONE single-shot timer (`NET_QUIET_MS` = 400 ms — twice the sun animation's tick, pinned),
  only while 3D is visible. Once the scene has been quiet that long, ONE reconciliation pass
  runs after a short settle (`NET_SETTLE_MS` = 50 ms: the quiet time can pass while the 2D
  side holds the GUI thread, and a repaint from before that block is still queued — a repaint
  in the settle restarts the whole quiet time, #452). It normally finds nothing; if it finds
  a difference, an edit path forgot its announcement: the pass applies it,
  `Scene3DController.unannounced_changes` counts it, one
  DEBUG line names the kinds that differed. So no edit stays out of 3D for much longer than the
  quiet time, whatever writes it. No `changed`, no timer; a scene that is never quiet is
  reconciled every `NET_MAX_WAIT_S` (5 s) all the same. An announcement explains repaints for
  ONE turn after its pass, no longer: without that expiry an announcement that repaints nothing
  left "explained" standing, and the next unannounced write was never looked at (ADR-060
  decision 5). Blind spot, stated: a write to an item on an opacity-0 layer repaints nothing.
- **Qt's polish is not an edit.** One turn after an item is added Qt tells it
  `ItemVisibleHasChanged(true)` although it was visible all along; announced, every added item
  cost a second whole-plan pass. The hook remembers at `ItemVisibleChange` what the item was.
- **Qt's empty `changed([])` is not a repaint.** Every `item.update()` is reported twice to a
  listener of `changed`: the region at once, then an empty list (the queued half of the same
  update, finding nothing left). The net ignores the empty one; otherwise an announced write
  whose repaint lands after its pass costs a second snapshot a quiet time later.
- Measured after (real window, Split, recording sink): a time sweep with the sun simulation on,
  20 preview moves, three selections and a clear, a hover over handles, "Animate" for 2 s —
  0 snapshots while each happens, 1 after the quiet time, finding nothing; 31 edit paths, each
  announced (`unannounced_changes == 0`). A preview mouse-move turn costs the same in Split as
  in Plan: median ratio 0.94 (small bench plan) and 0.98 (large) on a quiet machine, 1.01 beside
  other suites (gate: ≤ 2.0, a `perf` test). Hosted CI found the other half of slicing: a quiet
  timer that fires late after a 2D-side block reconciled a preview that changed nothing, and
  its 114 ms whole-plan read was sliced into the following moves (16 reads inside 160 moves,
  ratios 4.6–5.8). The settle above restarts the quiet time on the queued repaint instead; the
  one pass that remains is the net's after the round.

- **Hidden means paused**: with the pane hidden or the window minimised the controller keeps two
  flags and does nothing else. Showing 3D runs ONE catch-up pass — a plain `apply` of the current
  snapshot.
- **A pass owed to a shown pane waits for its notice.** "Building the 3D view…" is set and the
  pass starts after that label PAINTED (an event filter on the label; 250 ms fallback): a first
  pass costs the sum of its items, with the GUI thread inside it.
- **Nothing takes a frame from the live view.** The workspace tells the engine what the plan
  is; Qt draws it when it draws. No steady path — the pass, the health poll, a timer, a
  resize, the splitter — calls `grab()`, `wait_ready()`, `pick()` or `project()` on the shown
  host: a readback renders a frame that is never presented, and what it holds comes back only
  when a presented frame ends (in a view that presents nothing, never — ADR-060 decision 17).
  A picture of the 3D view for a file goes through `quick3d/offscreen.py`. A view that
  presents nothing is NOT held back: the pass applies, nothing is drawn or uploaded, and the
  first frame after the dark spell shows the plan as it is.
- **A document change is a plain apply**, not a reset; it drops what 3D remembers of the old plan
  (`_drop_plan_memories`: the plant builder's shapes, the record layer's outlines) and frames the
  camera once, when the new document is in the engine (`document_shown`). The workspace hears of
  it from `CanvasScene.document_replaced` — the app's ONE "the document was replaced" signal,
  emitted when the old document is about to go and never for an open that failed its validation
  (`Workspace.connect_plan`); the main window tells the workspace nothing by hand. A failed open
  therefore leaves the view, its camera and its memories as they were.
- **A failure is contained.** A sink call that raised, or a poisoned sync: `reset()`, one more
  `apply`, one log line. A second failure gives the pass up; the next CHANGE — of the plan, the
  date or the light — tries again, a repaint does not (the net stands down while a pass is
  owed). A pass that keeps failing writes ONE ERROR line per distinct failure of the outage;
  the same failure again is a DEBUG line, and the next pass in which nothing failed ends the
  outage. No exception of the pipeline reaches the event loop.
- **What a pass reports** (`TickReport`): the diff, whether a snapshot was taken, the time of the
  snapshot and of the apply, whether it had to recover, and `retired` — how many items lost
  their engine Models.

**What moves the camera.** Four things: user input in the 3D window, "Reset 3D View" (Home), the
first open, and a document change. Nothing else has a call site — an edit, an undo, a date or a
time change, a selection, a resized canvas leave the pose exactly as it was (identity, not
"close": gate G3). Home takes the SHORTEST turn to the default side: yaw is free while
orbiting, and aiming at the default yaw itself unwound every turn (six turns: 2,477.5° back to
317.5°); a snap (first open, new document) lands on the default itself.

**3D mode keeps the canvas selection — and shows it.** 3D mode hides the canvas while the
app's shortcuts stay (Delete, Ctrl+X, Ctrl+D). The workspace first cleared the selection on
entering 3D mode (a stopgap, `clear_selection_hidden_by_3d_mode`); the selection story (L1.8)
removed it, because the selection is SHOWN in 3D: the ring round every selected item, and the
info card below the view (§8.29.8). So the shortcuts act on what the user sees.

**When 3D cannot start.** A marker file is written before the first 3D window of a session is
built and removed after the first presented frame. A marker left by a process that is gone means
the driver took the process down: the next session renders 3D on the software adapter
("compatibility mode"), says so in the strip and offers "Try Hardware Next Time". Only the user
switches back. Three outcomes, not two: a start that dies in SOFTWARE mode too switches 3D OFF
(the flag says `off`; nothing is built; the pane says so and keeps the way back) — it used to
start software again and die at every 3D open. A marker carrying this process's own id with no
start of ours pending is a death (the process that had the id before us). And the poll that
confirms the first frame runs only while 3D is shown, so 3D hidden before its first frame takes
its marker away (`abandon`) and showing it again puts it back (`mark_again`) — a marker left
pending was read as a death by a second instance ten minutes later. The notice and "Try
Hardware Next Time" are shown in EVERY state of the pane while the flag is on (a machine that
could not start in software mode had no way back). `Init3DGuard`'s docstring is the state
machine.

**What 3D could not show.** `Scene3DController.skipped` (the record layer refused the item) and
`.failures` (its builder raised) feed a count in the strip and a non-modal list; activating a row
selects the item on the canvas. Fixing the item clears it with the next pass. The list shows at
most `MAX_PROBLEM_ROWS` (200) rows and then "… and N more" (a row that belongs to no item), and a
fill walks the scene ONCE for all the names: it used to walk it per row — rows × items on the
GUI thread, again on every change while the list was open (3,000 rows over 3,000 items: 3.1 s),
and one plan with duplicated ids is enough to get them. A notice of the engine ("The 3D view
reported a problem") stays until that engine is gone; a pass does not erase it.

**What a destroyed Model leaves behind.** Qt keeps graphics state for every Model it once drew.
`Workspace` adds up `TickReport.retired` and calls `host.release_cached_resources()` when
`RELEASE_AFTER_RETIRED` (64) piled up and the pipeline has been quiet for `RELEASE_IDLE_S`
(0.5 s; the health poll looks), or at once at `RELEASE_NOW_RETIRED` (512). A story that makes
the engine create and destroy objects on its own (a ground texture per bake, a selection
outline) must count them the same way, or measure that they leave nothing.

**How to add to it.**

- *A new consumer of the sim clock*: `connect_qobject(clock.date_changed, self._slot)`; never
  `clock.date_changed.connect(...)` (a scan refuses it).
- *The ground* (L1.5, wired — §8.29.5): the workspace builds the controller with
  `ground_baker=GroundBaker()`, which the controller hands to its `SceneSync`; every pass's
  `apply` bakes in the same transaction. While the baker's time budget leaves tiles pending
  the controller owes a GROUND pass (`SceneSync.continue_ground()`: no snapshot), scheduled
  like any pass — NOT `mark_dirty()`, which would snapshot the whole plan per 10-ms slice.
  What the bake could not do joins the problems list where the other sources meet:
  `problems_dialog.problems_of` and `Scene3DController._set_problems` (`ground_problems`).
  `set_ground_stage(stage)` stays the seam for another ground (`stage(previous_records,
  records, width_cm, depth_cm) -> GroundSpec`, run before `apply`; if it raises, the bare
  rectangle is sent and one line is logged).
- *A look, a sky* (L1.4): through the host; not through the pipeline.
- *A click in 3D* (L1.8): `try: host.pick(x, y) except HostStateError` in the input filter. The
  workspace calls `wait_ready()` nowhere and must not start to.
- *A new notice*: a label in the strip's notices, word-wrapped, `Qt.TextFormat.PlainText`, its
  text through `self.tr()`; anything that came out of a plan through `core/plain_text.py`
  first. A button beside it holds a short command (`_command_button`), never a sentence.
- *A writer that changes plan content without a command and without moving an item* (a
  handler that writes `metadata`, a geometry changed in place): call
  `scene.note_plan_changed()` — or `garden_item.note_plan_changed(item.scene())`, which tells a
  plain `QGraphicsScene` nothing — and `item.update()` if the canvas shows it. Forgetting it
  is not invisible: the net applies it after the quiet time and counts it in
  `unannounced_changes`; the announcement matrix (`test_view3d_plan_revision.py`) pins every
  edit path at 0.

### 8.29.4 Looks, sky and the animation policy (L1.4)

How the 3D view LOOKS — and why none of it can move a shadow. The decisions and every number are
the **ADR-059 addendum "looks, sky and the animation policy (L1.4)"**; how it is tested is
§8.10.11; what went wrong on the way is PF-L3D-05; the art direction behind the values is the
`ogp-lush-cinematic` skill (§3 rigs, §5 the Beauty Board, §7 the fix log).

**Truth and look are separate by construction.** Where the sun stands comes from `core/solar`
through the pipeline (`SceneSync.apply(..., sun=)` → `Quick3DSink.set_sun`): the light travels
along the negated sun vector. A LOOK — `core/scene3d/look.LookSpec`, made by
`look_for(sun, preset)` — holds everything else: the key light's colour and brightness, the
exposure, the sky's inputs, the fog, the shadow softness and the preset's cost. A day look has
no direction in it at all; once the sun is down (twilight and night) the look states its moon
(azimuth 165°, elevation 38°: a look, not an ephemeris — the plan's sun is below the horizon and
the scene still needs a key). The host aims the key light in ONE place,
`Quick3DHost._apply_light`: the look's moon if it has one, else the sun the pipeline sent, else
no key light.

| Part | Engine? | What it does |
|---|---|---|
| `core/scene3d/look.py` | Qt-free | the rig by sun elevation (three day anchors and their ramps; night below 0.5°), the presets, `look_for`, `sky_is_stale`, `AutoPreset` |
| `core/scene3d/wind.py` | Qt-free | a plant's sway (#800): the amplitude rule, `sway_frame`, `wind_sway_scene`, `sway_offsets` (the shaders' `plantSway` in numpy) |
| `ui/view3d/look_controller.py` | no | `LookController`: the sun, the settings and the frame count in; `set_look` / `set_sky` / the wind out |
| `ui/view3d/quick3d/look.py` | no | `scene_properties` / `sky_properties` — the mapping onto `Garden.qml`'s properties; `engine_srgb` |
| `ui/view3d/quick3d/host.py` | **yes** | `set_look`, `set_sky`, `set_wind_running`, `rest_wind`, `_apply_light` |
| `quick3d/qml/Garden.qml` | **yes** | the environment, the key light, the flat fill, `buildSky` / `dropSky`, the wind's `FrameAnimation` |

**The mood follows the sun's height without a jump.** Noon at 30° and above, golden at 6°, low
sun at 0.5°, continuous ramps between them (colours mixed in linear light, exposure in stops,
the rest linearly; no step between adjacent half degrees above the bounds pinned in
`test_scene3d_look.py`). At 0.5° — exactly where the 2D shadow overlay stops drawing shadows
(`MIN_SUN_ELEVATION_DEG`), so 2D and 3D never disagree about whether the sun is up — the sun's
key light goes. Civil twilight follows, down to −6° (`TWILIGHT_DEG`): the low-sun rig fades
into the night rig (`twilight_rig`; colours in linear light, exposure in stops — mixed in
stops instead, the sky faded faster than the moon came in and the frame went darker than the
night it ends in, then brighter again), the sky's and the ground hemisphere's energy 1 -> 0.25,
saturation 1.06 -> 0.6, the sky draws no sun, and the key light is the moon fading in (0.32 x
the fraction: no key and no shadow just under 0.5°). Below −6°, night. The key light is never brighter than at noon; a low sun is
warmer and more exposed, not stronger; the light never rises as the sun sinks.

**The garden never brightens as night falls (#802, #953).** The night rig is "day for night" (a 0.32
moon 38° high, exposure 2.4), so a garden lit by a 0.5° sun's sky alone lay about 0.95 EV under
the night it ends in, and twilight sank further before the moon rose to it. Neither anchor
moves: the twilight fill (`look.twilight_fill`, `LookSpec.twilight_fill_linear`) is a flat
ambient in the sky top's colour that `Garden.qml`'s fill light carries where a sky lights the
view — it lights the garden, never the skybox. It lifts a model of the light on open ground
(`look.ground_light`) to a target in units of the same weather's night: in twilight a line
from 1.035 at sunset through 1.02 at −3° to 1 at −6°; by day the ground keeps 40 % of its own
fall down to that sunset level (`TWILIGHT_FILL_DAY_SHARE = 0.4`). At night, `look.night_fill_linear`
(`NIGHT_FILL_SKY_SHARE = 4.5` since #806, radiance-capped at `NIGHT.sky_top` and attenuated by cloud)
supplies a cool, dim ambient floor so faces turned away from the fixed moon retain faint blue
detail instead of crushing to pure black (#953). Black from 6° up (the sunset shot keeps the
rig's own light). The compatibility mode and the top-down truth view, which no sky texture
lights, carry the same floor in their flat fill (`look.floored_fill_linear`, §8.29.16). ADR-059 addenda "a recorded frame's own sky and the twilight fill" and "#883–#965".

**Presets are cost, never mood.** `low` / `medium` / `high` / `ultra` (`PRESET_SPECS`) differ in
the shadow map, cascades, filtering and bias, anti-aliasing, ambient occlusion, glow and (ultra)
screen-space reflections — and no preset costs less than the one below it in any of them
(pinned). Low and medium both use 4x MSAA: FXAA let picket fences alias into a moiré, and 2x
MSAA still did (PF-L3D-05). Fog is on at every preset (low without it drew a one-row cliff where
the meadow meets the sky). Its distances follow the camera, not the preset (L4 owner pass, ADR-065):
`look.fog_depth_cm(distance)` begins it at 1.5× and fills it at 6× the camera's distance to its
target, floors 26 m / 160 m, full by 760 m, inside the meadow's 10 km edge and the 16 km far plane, set with every
`Quick3DHost.set_camera`. Sharpening is 0 everywhere; screen-space GI is never on. A preset
change applies one `set_look` call without moving the camera or rebuilding sky.
Crossing the Medium/High boundary also updates lawn-blade admission through the
existing scene diff (#607).

**Shadows at a low sun (#734, #894).** A low sun stretches two things: every centimetre of a
caster's height into `1 / tan(elevation)` of shadow (3.7 at 15°, 9.7 at 6°), and a shadow
map's texel into `texel / sin(elevation)` on the ground. A frame whose camera does not move
— a picture, the agent's picture, a held camera's time-lapse — fits its cascades to what
CASTS: those paths pass `Quick3DHost.capture(fitted_shadows=True)` by name (the QML
`fittedShadows`, restoring the prior state on exit), while `fitted_shadows=None` (the default)
keeps the view's current fit so a capture at the view's size matches the view pixel for pixel. In the live 3D view (#894),
`Workspace` unlocks to the texel-locked sphere (`fittedShadows = false`) immediately on any
camera motion so orbits and walks stay shimmer-free, and locks to `fittedShadows = true` once
the camera has rested for `SHADOW_FIT_DELAY_MS` (`250 ms`) so the resting preview matches a
saved photo. Qt spans each
cascade by the casters' box in its slice, the plan's own items, about 1 cm texels on a 24 m
plan at every preset, instead of the bounding sphere of the whole slice (8.3 cm on High at the
board's golden hour: long edges stepped, the foot of every caster showed lit teeth, and a
picket fence's slits aliased into streaks at sunset). The live view and a tour whose camera
moves keep the texel-locked sphere: a fitted map moves with the camera through the casters
and its edges crawled two to four times as far in an orbit of the family garden (0.38 / 0.69
px a frame against 0.17 / 0.16). `pcfFactor` is a radius in scene units for
every cascade; Qt turns its kernel per screen pixel, so a moving camera re-dithers a soft
edge — the floor of any frame-to-frame comparison. A caster's own shape is the other half: a
picket fence's tops differ by a hash of the item's seed (0.5–1.5 cm under the posts), never by
a ramp. The board's `--stairs` probe measures both (`--photo-shadows` renders every frame in a
picture's fit); the numbers are the ADR-059 addendum (#734), the rules PF-L3D-24 / PF-L3D-25.

**Automatic quality.** With the setting `auto` (the default), `AutoPreset` chooses among low,
medium and high from the frames the view PRESENTS (`health().frames_presented`, Qt's own frame
signal) — polled every 0.5 s and only while the wind animates, because a view that draws on
demand has no frame rate (so reduced motion freezes the choice). Down when the median frame
time stays over 1/27 s for three seconds; up only after ten seconds since the last change — or
since the session's first poll — with every sample under 1/50 s; a level that proved too slow
is not tried again for five minutes, doubling up to an hour. No frame for ten seconds is NO
DATA — the display asleep, a stall — and never "slow": the preset holds. Where `auto` settled
and which levels it had to leave, until when (`view3d/auto_quality_level`,
`view3d/auto_quality_bars`), are stored and seed the next session — without the bars, "high is
too slow, medium is fine" stepped up and down once in every session. The frames are presented
frames under vsync: on a 30 Hz display or a remote-desktop session `auto` sits in the dead band
or steps down for reasons that are not the GPU's (ADR-059 addendum).

> **Rule: nothing that measures the frame rate takes a frame.** No `grab()`, `wait_ready()`,
> `pick()` or `project()` on the live host from the look (ADR-060 decision 17): a readback is a
> frame that is never presented, and what it holds comes back only when a presented one ends.
> A scan over the look controller pins it.

**The sky follows the sun — when the sun moved noticeably.** A procedural sky is a whole texture
generated on the GUI thread (Medium quality: about 0.1 s on the dev box's GPU) plus a light
probe Qt filters once per Texture (on WARP: 9–13 s on the dev box, 40–85 s on a CI runner). So
the sky is rebuilt only when the sun moved at least 1° (great circle) from where the SHOWN sky
draws it (`sky_is_stale`), and while the time slider is dragged only once the sun has rested
300 ms, with a 1 s ceiling so a playing day (a step every 200 ms) still follows the sun —
the old 150 ms timer fired between every two steps (#722); a change of the sky's PHASE
(`sky_phase`: day with a sun disc, twilight, night) is
built at once — sunset at 0.5°, nightfall at −6°, dawn; through twilight the sky follows the sun
by the degree (its colours do); a night sky is never rebuilt for the sun's position (it draws no
disc). A RECORDED frame (a camera tour, `LookController.settle_sky`) is the exception: it gets
the sky of its own sun exactly (`RECORDING_SKY_REBUILD_DEG` 0, #799) — under the 1° rule a day
lapse, whose sun moves 0.5–0.7° a frame, rebuilt the sky and its probe every second frame and
flickered at dawn and dusk; a flight with a held clock builds nothing. A sky the engine cannot build is logged once and the session goes on with the plain sky
and the flat fill — the look itself is sent separately, so a failing sky never keeps it from
the screen. Light, exposure and fog follow every instant — the fog is computed for the sky
ON SCREEN while the sky lags, so it still meets the horizon. Every build is a FRESH `Texture`
with its OWN data object as its child (inputs at the cheapest quality, the quality raised last);
the old pair is destroyed after the scene shows the new one (a Texture loses its data when a
data object it held earlier is destroyed — #476). `sunLongitude = azimuth + 90°` (measured).
No sky is built before the first sun is known, and no sky input is bound live.

**Compatibility mode: no sky, no wind, auto = low.** ONE render-mode parameter
(`LookController(software=True)`, passed by the workspace) decides the three things a software
adapter cannot afford: no sky texture and so no light probe is ever created; no wind — an
animated view renders every frame (1,351 % of one core on WARP, measured by the review); and
`auto` is `low` (with nothing animated there are no presented frames to choose from). A plain
background in the fog's colour and a flat fill light (the mean of the sky's top and horizon in
linear light × probe exposure × the sky's energy × `FILL_OF_SKY` 0.5 — at full strength the
mode read +22 luma over the GPU's sky-lit frame) stand in. The same plain sky and fill are
what the top-down truth view and the `--selftest` frame render; the self-test FAILS when its
frame built a sky.

**Colours derived in linear light are handed over as the engine reads them.** Qt Quick 3D
linearises a colour property with a polynomial, not the sRGB curve; for a dark colour (a night
fog: linear 0.0015) the two differ threefold. The fog, the plain sky and the fill are therefore
given as `QColor.fromRgbF(engine_srgb(linear))`, the inverse of the engine's own conversion.

**The wind (animation policy).** The foliage and grass shaders sway by `windTime` (uv.x = sway
weight, uv.y = phase). A `FrameAnimation` advances it — only while the 3D pane is shown, reduced
motion is off AND the adapter is not a software one. Hidden: the clock stops where it is and nothing ticks (the engine itself
keeps a hidden window's animation running — measured — so the policy stops the clock rather than
trust "hidden"). Reduced motion (Preferences → 3D View; Qt exposes no operating-system preference
for it) RESTS the clock at 0: every vertex is drawn where its mesh puts it. A paused non-zero
clock is not rest — truth probes and the board pin the clock to 0.

**A plant sways by its own size, as one (#800).** The lawn's blades keep L1.4's sway
(`grass.vert`, `windStrength`); a plant — every part of an item with leaves — is moved by ONE
function, `plantSway` (`foliage.vert`, its screen door, `plant_sway.vert`), which
`core/scene3d/wind.py` states and tests in numpy: 0.5 % of the plant's height at its top under
a clear day's wind (`SWAY_SHARE`, linear in the look's `windSway` = downwind × strength over
the clear day's: calm is still, rain doubles it), a cantilever (`(y/h)²`), a lean and a swing
whose frequency falls with the root of the height (a 9.5 m birch 0.39 Hz, a shrub about 1 Hz,
a herb about 1.5 Hz, each plant ±10 % by its id's phase), a branch term by the reach from the
axis, a leaf flutter along its normal (2–5.1 Hz) and a gust travelling downwind. The per-part
frame (`PartSpec.sway`: height, reach, phase — `wind.sway_frame`, the same for leaves, wood and
fruit) is a uniform, not a vertex attribute. A plant's wood and fruit swap to
`plant_sway.vert` + `built_snow.frag` only while the clock runs, so a frame at rest is the
principled look to the level; the shadow pass runs the same sway, so a crown's shadow moves
with it. Every frequency is a whole number of cycles an hour: the clock's wrap is seamless.
ADR-059 addendum "the wind that shows, and the leaves' stripes"; PF-L3D-32.

**Ambient occlusion has a floor under its bias (#805, #887).** Qt's SSAO normal faces the camera, so a
flat surface seen at a slant occludes itself — on the ground (#687), in diagonal bands across
every micro-leaf from Medium up (#805), and in concentric close-up rings on grazing flat fascia
and plaster (#887). `look.AO_FLAT_BIAS_CM` = 1.4 cm is the floor of every look's AO
bias; a weather's own bias is larger. PF-L3D-33.

**Wiring.** The workspace hands the look controller the sun the pipeline last sent
(`Scene3DController.sync.sun`) after every pass, so the light and the look are computed from one
moment and one solar path; a time-of-day change is a light-only pass — no snapshot of the plan.
The pane's visibility goes to `set_showing`; Preferences' "Save" to `apply_look_settings()`.
A retired sky leaves nothing behind without a cache release (measured: ADR-059 addendum), so it
does not count towards the workspace's release policy for retired Models (ADR-060 decision 15).

**The production Beauty Board.** `scripts/render_beauty_board.py` renders the spike's shots
(golden hour, sunset, noon, morning, December noon, night, walk — same dates, times, cameras)
through the production pipeline, one never-shown host per frame, and writes PNGs and
`metrics.json` with the truth rows (shadow IoU in perspective with cascades, north-up, the sky's
sun azimuth, fog against sky, night against noon, the evening from 6° to −7°, the date each
shot's models were built for, read back from the records rendered) and the look rows (the
fences' aliasing against a supersampled render, the plan's edge, the horizon's hue) and the
frame rate. Procedure:
`ogp-lush-cinematic` §5.

The sky probe (G4) spans the day: four sun elevations (6°, 12°, 30°, 60°) × three
azimuths × two offsets on both sky models, its disc found by a clipped plateau (luma ≥ 250) of
at least 20 pixels first — at a low sun the warm horizon band outscored the disc (#717) — with the
0.25° accuracy gated. The dusk probe also renders a sky-only camera at the sun's own
bearing at +1.0, +0.4, 0.0, −1.0 and −3° under every weather and fails when a pixel
within 10° of that bearing and 1.5° of the sun's elevation is more than 10 luma under the
median at its own elevation 15–45° away (#695: the meadow camera had the sun behind the
poplar; the elevation window keeps an isolated cumulus from reading as a black sun).
The far-row bound is
3.6 luma at 640 × 360, re-derived from the current scene's 3.44 / 3.48 / 3.11 (#714), and
the clear look's per-mood step is gated at the same bound (covering #696's 3.13 low
sunset). `--sky-bands` (#716, #719) renders sky-only frames toward, across and away from a
300° sun, clear and under every closed weather, and bins them by world elevation: the
render tier gates, on both skies, that the clear sky never darkens from 20° down to 0.5°,
that its 6–15° band is at most 1.15× the painted sky's, and that the haze band (3°) is at
most 10 luma brighter than the cloud deck (10°) at a 6° and a 0.5° sun.
`--analysis` places its probe pin on open ground whose whole height is clear and sizes it
from the shot's camera (the dome share raised to at least 60 px, capped at 4×), because
`bench_built`'s distant noon camera showed the product's 52 cm pin in 38 px under the
50 px gate (#704).

### 8.29.5 The ground bake — flat surfaces as ground tiles (L1.5)

A lawn, a terrace, a driveway, a path or an in-ground bed is not geometry in 3D: it is part of the
ground's picture. `ui/view3d/ground_bake.py` paints that picture from the snapshot's **records**
and never from the live scene (the L0 spike hid items and rendered the scene: it toggled item
visibility, cleared the selection and painted the canvas's beige). Building blocks: §5.13.
Decision record: the ADR-059 addendum "ground bake". Traps: PF-L3D-03, PF-L3D-04 and PF-CAN-21. Test pattern: §8.10.10.

**What is painted.** A record is painted when the snapshot gave it a paint description
(`Material.paint` — every item but a plant) **and** the scene holds no solid for it
(`SceneSync.solid_ids`). A lawn is on the ground; a house is not, and what lies UNDER a house is
whatever flat item was drawn there, or meadow (`MEADOW_RGB`, the one albedo the engine's bare
ground has). Ground no item covers is OPEN: its alpha is 0 (`ground_bake.OPEN_ALPHA`, #798) and
the engine lays the meadow's grass there; an item's pixels carry its coverage in the alpha, and
every colour byte is what it was before the alpha meant anything (PF-L3D-31). Records are
painted bottom to top in the snapshot's order — the canvas's stacking order. An item beside the plan rectangle is not on the ground. Not painted, by decision: the
selection, labels, the canvas's drop shadows, a bed's square-foot grid and the diagnostic borders
and badges — they are the 2D view's overlays, not the garden's surface.

**One implementation with the canvas** wherever the canvas has more than a primitive:

| what | the one implementation | who calls it |
|------|------------------------|--------------|
| fill brush (24 textures, tint) | `core.fill_patterns.create_pattern_brush` | the items; `ground_bake._brush` |
| furniture sprite | `core.furniture_renderer.render_furniture_pixmap` | `RectangleItem` / `CircleItem.paint`; `_paint_sprite` |
| path / fence styles | `ui.canvas.items.path_style_paint.PathStylePaint` (extracted from `PolylineItem.paint`) | `PolylineItem.paint`; `_paint_polyline` |
| rectangle, ellipse, polygon, plain line | one `QPainter` call each (`drawRect` / `drawEllipse` / `drawPolygon` / `drawPath`), mirrored | — |

Both `PathStylePaint` callers bound their walk with the same `clip` + `WalkBudget`
contract: the ground bake per tile, the canvas item per visible viewport (#450).
A 19 km gravel path used to generate its 475 001 elements on every canvas repaint (gravel's
dots until L4's owner pass; a 5 cm chain-link path is the densest walk now);
the live paint now generates only what the viewport exposes, while an export
(cache cleared) still gets every element.

Paved path base fills use `Qt.PenJoinStyle.BevelJoin` to align with the outer border chord, and `_offset_path` detects acute inner bends ($offset \cdot (\vec{u}_1 \times \vec{u}_2) > 0$) and trims overlapping segment ends to their exact intersection point, eliminating self-intersecting V-spikes (#605).


**The paint frame.** The canvas paints an item in the item's OWN coordinates: a fill texture is
anchored at the item's coordinate origin, a sprite is aligned to whole centimetres there. A
record's geometry is centred on its anchor, so the record carries where that anchor is in item
coordinates (`params["paint_origin"]`, part of the geometry signature), and `paint_record` poses
the painter with `QTransform(cos, sin, −sin, cos, T − R·origin)` — the item's scene transform.
The style of the pen and the item's opacity are `Material.paint` (`Paint`: width, style, cap,
join, opacity — a restyle is a material change); a polygon AS DRAWN is `Record.outline` where
`footprints` is not that polygon. A record painted from its regions (one that has no
`outline`) is ONE path in ONE painter call — one fill, one stroke, non-zero winding with the
contract's orientations — so the picture depends neither on the order of its regions nor on the
order of a region's holes, and a translucent fill or pen is blended once.

*A circle's turn is paint.* A circle's record does not turn (scene contract: its footprint and
its solid are the same whatever its rotation), but what the canvas paints in the circle's
coordinates does — a fill texture, a dash pattern, a sprite. That turn travels in
`Paint.rotation_deg` (`LocalFrame.paint_turn_deg`; 0.0 for every other shape, whose transform
carries the turn) and `paint_record` adds it to the painter's pose. In the diff matrix a circle
turned about its centre is therefore ONE material change — no geometry, no transform, no builder
(`tests/integration/test_scene3d_pipeline.py`, `test_scene3d_snapshot.py::TestDiffMatrix`); a
plant, which is never painted, still changes nothing.

*Where the two colours come from.* The stroke is read from the LIVE pen; the fill from the item's
`fill_color` / `fill_pattern` ATTRIBUTES — a textured brush cannot be asked for its pattern or
its tint. So the bake is right exactly where an item's attributes describe its brush, and the
canvas, which paints the brush, never showed where they parted: the offset tool and the corner
tools copied the brush alone (an offset copy of a blue brick terrace was baked, and saved, as
default wood). `core/item_look.py` is the ONE place that carries a look from item to item
(`copy_visual_style` — `master`'s since #470, which the corner tools now use too), that writes a
loaded item's attributes (`restore_stored_look`, `master`'s since #502) and that sets a pen
together with the attributes describing it (`adopt_pen`, L1.5). The guard is behavioural: at the end of every integration test, every item of
every scene the test built must state the look it paints (`tests/integration/conftest.py`,
§8.10.10); `tests/integration/test_item_style_in_step.py` walks the shipped operations that build
an item from an item, and the writers that restyle one in place (PF-CAN-21).

**Flat items the solid path refuses.** A path of 3,000 points or a lawn of 5,000 vertices costs
too much to cut into buildable regions (`outline_too_large`) — but painting needs no regions.
Such an item, when it has no height, keeps its record: `footprints == ()`, the centre line or the
drawn outline, and its paint. The SIZE bound stays in front of everything: above
`MAX_ITEM_VERTICES` (16,384) an item is never read, copied, kept or painted.

**Tiles.** `core/scene3d/ground.py::GroundGrid` lays a pixel grid over the plan rectangle: 512 px
tiles at the finest of 1, ½, ¼ … px/cm at which the ground has at most 4096 × 4096 px and 256
tiles (24 × 16 m: 20 tiles at 1 px/cm; 50 × 30 m: 60 tiles; 100 × 100 m: 25 tiles at ¼). Every
tile is a crop of that ONE grid at whole-pixel offsets, so neighbours meet without a seam by
construction; pixels are RGBA8 with row 0 on the tile's NORTH edge. A tile is a pure function of
the records painted into it, in order.

**Dirty tiles.** `SceneSync` hands the baker the diff the geometry path uses — one edit, one
snapshot, one diff, builders and bake in one transaction. The baker looks at the records the diff
names, marks the tiles under their old and new paint bounds (after a re-order: every tile that
holds records), finds each dirty tile's records in one walk down the stack and re-paints a tile
only if its list changed or holds a changed record. Every other tile is handed out as the SAME
object — which is how the sink knows not to upload it. Measured at L1.5 (idle dev box):
bench_small (98 records, 11 painted, 20 tiles) full bake 13 ms, one move of a 3 m item 3.4 ms
median, at most 2 tiles; bench_large (424 records, 45 painted, 60 tiles) 69 ms and 3.3 ms. These
are L1.5 figures. Since L4 builds furniture as solids, 9 and 25 records are painted, and
bench_large's moved item is a stand-in terrace (ADR-065). A move dirties the
tiles under the item's old AND new paint bounds. Each place is at most four tiles for an item of
up to 3 m; together they are at most four when the move is up to 2 m (old and new place then span
less than one tile's width in each direction — what the gate's 31 moves of 44 cm measure), and
up to eight for a longer one.

**The time budget — a bake does not have to finish.** Painting is the one part of a bake whose
cost Qt decides and a plan can drive up, it runs on the GUI thread, and it is paid again for
every edit that shares a tile; only the baker can stop between two tiles. So one `bake` call
paints for `BAKE_BUDGET_S` (10 ms; `GroundBaker(budget_s=…, clock=…)`, `None`: no budget): at
least one tile, a look at the clock after each, and when the budget is spent the tiles it has not
reached stay **pending** — handed out as the objects they were. The picture is STALE there (bare
ground where there was none yet) and never wrong elsewhere. `GroundBaker.pending` says how many;
every later call — whatever it is told, an empty diff too — goes on with them, **nearest to the
last edit first** (so an edit made while a backlog exists is painted before the backlog), and
re-admits only the tiles the new changes touch. A tile without records is never pending: bare
ground is free. **The promise:** once nothing is pending, the tiles are those of one unbudgeted
bake of the same records — with a diff or without one (pinned over random edit sessions through
three bakers at once, §8.10.10).

Why 10 ms: the workspace's gate is 50 ms from an edit to its frame, and the bake's own gate —
10 ms for one small edit on the bench plans — still holds with the budget ON: an edit that fits
the gate is ONE pass (measured: 31 moves on each bench plan, one pass each). That holds for
an edit of two tiles. An edit where four tiles meet can run over the budget by its last tile:
on CI it read ≤ 10 ms in one uninstrumented run and 12.15 ms in the next (run 40407192860),
and 13.29 ms under coverage (run 40405246734). No gate placed an item on a tile corner before
L4 (#388); the readings and the comparison with master are in ADR-065. G3 holds such an edit
to a median of 20 ms in at most two passes. The owner decided #615 on 2026-10-29: the four-tile
bound is not forced down to 10 ms across CI hardware, it follows the `BAKE_BUDGET_S` contract
("the budget plus ONE tile"), i.e. one 10 ms pass plus its last tile. Measured on CI (PR #613,
median per move): 7.29–12.15 ms uninstrumented in one pass, 10.57–14.57 ms under coverage in one
or two passes; two-tile edits keep 10 ms in one pass. Measured with the real clock
at L1.5: bench_small opens in 2 passes (longest 11.6 ms), bench_large in 8 (longest 13.4 ms).
**A tile is painted in slices, and resumed (#475).** Until #475 the budget was checked between
tiles only, so one tile under an expensive item held the GUI thread for as long as it took (two
gravel paths of 16,384 points zigzagging over 16 tiles: 16 passes of 0.73 s; the comb polygon of
the cost table below: 19 s). Now a pass stops between two SLICES of a tile — a record, or a
**band of rows** of a record whose cost (`_cost`: outline vertices × passes) is at least
`BAND_MIN_COST` (2,048) — and a tile it leaves half painted is kept as far as it got
(`_TileJob`: the picture so far, the next record, the next band row, the tile's `WalkBudget` and
its failures) and resumed by the next pass; it is handed out only when it is finished, and
dropped when what the tile is to be painted with changes. A banded record's paint is RECORDED
once into a `QPicture` (every point converted, every path built and stroked, every element and
dash charged to the tile's budget) and each band REPLAYS it into a view of the tile's own bytes
(a `QImage` over the band's rows with the tile's stride), so Qt rasterises only that band's rows.
A band is sized from the time this record's rows took so far to fit what is left of the budget,
at most twice the last band, at least ONE row. Banded: large outlines, plain lines and the
opaque textured paths (gravel, dirt). Not banded: hairlines and dashed pens (their pixels depend
on where the device ends), styles with elements and sprites (made in Python per call), and a
translucent textured path (its rim is masked in tiles of the device, which a replay does not
reproduce pixel for pixel — measured). The promise stays: once nothing is pending the tiles are
one unbudgeted bake, bit for bit (pinned per banded kind in `test_ground_bake_slices.py`).
**What a pass costs now:** the budget plus one slice — and one more when it brings an edit
while older tiles are pending. A slice is one record's paint (a recording at the vertex bound:
25 to 33 ms) or one band (≥ 1 row; one row of the comb below: about 3.6 ms). Measured with
`tests/integration/ground_bake_border_measure.py time` (the pass's `bake` alone, real clock):

| In ONE tile | Before #475: longest pass | After: longest pass | After: passes, total |
|---|---|---|---|
| two gravel paths of 16,384 points (textured since L4) | 238 ms | 51 ms | 6, 0.13 s |
| ONE comb polygon of 16,384 vertices | 1,860 ms | 41 ms (the first: admission and recording); later passes 13 to 16 ms | 163, 2.25 s |
| the same comb, translucent | 1,742 ms | 34 ms | 162, 2.18 s |

(The comb measured here lies inside one tile; the 19 s of the cost table below is L1.5's comb,
measured before Qt 6.12.) Two Qt facts this rests on, measured for #475: a CLIP rect does not
shorten Qt's rasterising — a comb of 4,096 vertices painted in clipped bands of 64 rows cost
10.9 s against 1.36 s whole, every band the whole price — while a band VIEW (a `QImage` over the
band's rows of the same bytes) splits the price by rows (1.32 s in bands of 64 rows, at most
177 ms a band), bit for bit the same picture; and replaying a `QPicture` of a record is bit for
bit its direct paint for fills, plain and wide strokes and textured strokes, but NOT for a
translucent styled path's rim, whose masks are cut in the painter's device tiles.

`SceneSync` reports it: `ground_pending` is true while tiles are pending; `continue_ground()` is
the pass for a caller with nothing new to apply (one bake, no diff, no builder; one transaction
when a tile changed), and any `apply` goes on as well. While work is pending the sink's ground is
behind `expected_state()` in exactly the pending tiles and equal to it in everything else;
`reset()` drops pending work with the tiles; the failure rules do not change (ADR-059 addendum
"ground bake", review round 1).

**The backlog cannot starve.** A call that brings an edit while older tiles are pending paints
the edit's own tiles first (as many as the budget allows, at least one) and then at least ONE
tile of the backlog, whatever the budget says: a pass costs at most the budget plus two tiles.
Without that rule an edit a pass — a drag — kept the budget for itself: with one tile a pass, 14
tiles stayed pending after 1, 5, 10, 20 and 40 edits. Now fifteen edits drain fifteen pending
tiles, and the edit is shown in its own pass also when its middle lies in an older pending tile
(`TestTheTimeBudget::test_an_edit_a_pass_does_not_starve_the_backlog`,
`::test_an_edits_own_tiles_come_before_the_backlog`).

**A tile whose paint fails keeps its picture.** If painting ONE tile raises as a whole (no image
for it: `MemoryError`), that tile keeps the picture it had — the same object — and every other
tile goes on; the bake does not raise and the baker forgets nothing. The tile is listed in
`GroundBaker.tile_failures` (key → the error's type and text), is NOT pending — no pass retries
it on its own — and is tried once more by the next call that brings a change; it is logged once
per tile and kind of error. Before, such a failure cleared the baker: the sink kept its sixteen
painted tiles until the NEXT edit, which took the ground to one painted tile and cost sixteen
tile paints, fifteen passes and a traceback — as did every edit after it
(`TestATileThatCannotBePainted`: two tile paints and one pass an edit, one log line in all).

**A bake that raises anywhere else restarts the baker — it does not clear it.** Such a bake is
the sync's `ground_failure`: the ground the sink shows stays, and the baker's books (which
records, in which order, what was pending) can no longer be trusted. `GroundBaking.restart()`
forgets the books and KEEPS THE PICTURES: the bakes that follow paint every tile anew, within
their budget, and a tile they have not reached is handed out as the object it was. The edit
after such a failure shows the sixteen painted tiles it showed before (cleared, the baker
showed one), a tile whose record went away meanwhile is bare at once, and after fifteen passes
the ground is the finished one — with the same OBJECTS wherever the picture did not change, so
nothing is uploaded twice. `clear()` — a new plan — still forgets the pictures; a restart
followed by another plan rectangle drops them.

**What a bake may cost** — a plan file is untrusted input (§8.11). The criterion: the bake may
cost what the plan file holds, times a stated constant, as the 2D canvas does for the same plan;
it must not AMPLIFY (a small file buying superlinear or unbounded work or memory), and no bound
may sit behind the work it bounds. The baker holds one entry per painted record (its tiles as a
block of four integers, the box of its geometry, whether its fill can cover a tile) plus, per
tile, the ids it was last painted with and — while it is pending — the ids it is to be painted
with. The bounds of one tile, each taken before the work it bounds:

| bound | a tile | what it stops | where it is checked |
|-------|--------|---------------|---------------------|
| `TILE_RECORDS` | 256 | records painted into a tile — beyond it a tile loses its SMALLEST (below) | the walk that hands tiles their records; a record left out is never touched |
| `TILE_VERTICES` | 262,144 | outline vertices × passes (points converted, a path built; a styled path ×8, a dashed stroke ×3) — and once more for a tile's cover tests | the same walk, the same ranking; the highest-ranked record is always painted (≤ 16,384 vertices, styled 131,072) |
| `TILE_ELEMENTS` | 16,384 | stones, planks, posts, dots of path styles — as many as a line is LONG | generated inside the tile only (the walk is clipped, phase kept), each charged in `path_style_paint` before it is handed out |
| `TILE_WALK_STEPS` | 16,384 | steps of the exact walk that finds them | charged before the walk, for the whole segment; beyond: arithmetic |
| `TILE_DASHES` | 32,768 | dashes of dashed pens | a line is cut to the tile; each run's dashes (length / 3 pen widths, a pen at least a pixel) are charged before it is stroked — an unaffordable run is stroked solid |
| `SPRITE_MAX_PIXELS` | 262,144 | the image a furniture sprite is rendered with (its size is the plan's) | before the renderer is asked: a larger one is rendered smaller and stretched |

**What a tile is painted with, and what a capped tile loses** (`GroundBaker._admit`). The rule
is its OUTCOME: **when a bound bites, a tile loses its smallest records, never a large one.**

1. The *members* of a tile are the records whose paint reaches it, from the topmost down to the
   first one whose fill **opaquely covers the whole tile**: nothing under that one can be seen,
   so nothing under it is looked at, charged or painted (50,000 opaque lawns over the whole
   plan: one record a tile, 21 comparisons in all).
2. A tile keeps ALL its members while they are at most 256 and cost at most the vertex bound.
3. Beyond a bound it keeps the members that overlap it MOST. A member's rank is how much of the
   tile its paint box overlaps — box against box, no vertex is read — and ties go to the
   topmost; the lowest-ranked members are left out until both bounds hold, and the tile is
   `capped`.
4. What is kept is painted in z order, bottom to top.

So a tile under 2,000 pavers on a lawn shows the lawn and its 255 largest pavers, wherever the
lawn's edge runs. Pinned by records for four lawns — the plan rectangle, one 10 cm inside the
plan's edge, one half a centimetre inside, one that covers 30 % of the tile — each under 255, 256
and 2,000 pavers: zero lawn pixels bare, and wherever the ground is not the unbounded picture
that picture has a paver. And for a real scene against the canvas's own render (a LAWN rectangle
10 cm inside the plan, pavers of 20 cm): at 256 pavers one paver is missing (484 px, mean 0.032 of
255), at 2,000 the pavers of 145 of 400 places (71,200 px, mean 4.88), no lawn pixel bare
(`TestATileLosesItsSmallestRecords`). Two earlier rules failed exactly here, and both had been
pinned by counts: "the topmost 256" dropped the lawn (138,240 px of a 5.12 m square bare); "the
topmost 256, and under them what covers the WHOLE tile" kept a lawn only when it was the plan
rectangle — 10 cm inside the plan's edge 149,604 px were bare (mean 24.4 against the canvas).

What the rule does not know is a SHAPE. A thin line's paint box is its bounding box, so a long
diagonal line ranks with a lawn (256 of them over a lawn: the lawn is the one left out); a small
item on top of 256 larger ones is left out although it is the topmost; and of members that
overlap the tile equally — 300 translucent lawns over the whole tile — the LOWER ones are left
out.

The work is one pass over a tile's members: per member one overlap (four `min` / `max` and a
product) and at most one push and one pop on a heap of 256. A tile is closed — asked about no
further record — by an opaque cover, by the end of the records, or once it holds 256 members that
each overlap it whole: nothing below can outrank one of them, so the next member only shows that
the tile is capped, and closes it. "Opaquely covers the whole tile" is asked only of a member
whose paint box contains the tile and whose fill is opaque, and it is exact, not a guess: the
tile's four corners inside the rectangle, the true ellipse or the circle; for a polygon no edge
through the tile and its middle filled under the polygon's own fill rule — its rings are read
once per test, within the vertex bound above. "Opaquely" is read off the brush: a fill alpha of
255, an item opacity of 1, and a texture without a translucent pixel (all 24 are opaque).

One `WalkBudget` per tile carries the element, step and dash bounds through all its records; a
spent budget means "no more", never "no bound". A tile painted with a bound in force is in
`GroundBaker.capped` — plain data for whoever tells the user what the 3D view left out (the
workspace's problems list, L1.3). Bounded elsewhere: tiles and pixels of a plan (`GroundGrid`,
refused before any arithmetic for a size that is not a positive finite length up to 10 km), the
brush and sprite caches (200 entries each; a brush texture is 256 × 256 px). A fill, a solid
stroke or a sprite that reaches far beyond a tile costs the tile's pixels: `QPainter` clips to
the image. Memory: the largest ground is 64 MB, held once — the baker's tiles are the very
objects the sync and the sink hold. Measured for 50,000 TRANSLUCENT whole-plan rectangles on 20
tiles, a small square on top: 55,121 entries held (one per record and tile would be 1,000,001);
5,141 comparisons for a full bake — 257 a tile (the 256 it keeps and the one member that shows
it is capped) and one for the square — and 5,120 record paints; 258 comparisons for an edit of
the square. For 50,000 opaque ones: 21 comparisons and 21 record paints.

**The bounds are on COUNTS; what a count costs is the rasteriser's — and that varies by three
orders of magnitude.** One tile at a bound, measured: 256 turned textured rectangles 196 ms;
262,144 polygon vertices of a wavy ring 172 ms (0.7 µs a vertex); five plain lines of 16,384
points folded into the tile 509 ms; two gravel paths of 16,384 points 2.65 s (gravel's dots, before
L4's owner pass made it a texture). And ONE record
whose outline is a COMB — every tooth crossing every scanline of the tile — costs Qt 1.2 ms a
vertex: 1.2 s at 1,024 vertices, 4.8 s at 4,096, 19 s at 16,384, in one tile, and the vertex
bound admits sixteen of the last (not run to the end: about five minutes, extrapolated). The 2D
canvas needs 10.5 s, 38 s and 186 s for ONE paint of the same three items, so the criterion
holds — the bake costs less than the canvas does for the same plan, and nothing amplifies — but
no count here bounds Qt's time for a scanline that crosses 16,000 edges. That is what the time
budget is for, and all it can do: such a tile is one pass. Bounded and linear, not small.

**In the engine** (`quick3d/ground_tiles.py`, `Garden.qml`): one quad per tile in the plan's
plane with its own texture. `flipV: true` (rows are north-up); `ClampToEdge` on both axes (a
repeating texture blends a tile's opposite edge into its border); each quad 0.02 cm wider than
its tile on every side; the bare plan rectangle is not drawn while tiles lie on it; a tile is not
pickable. Only a tile whose picture changed is uploaded — as a **new Model with a new texture**,
and its old Model is destroyed: ONE TEXTURE PER `Texture` ELEMENT, FOR LIFE. (An attached
`QQuick3DTextureData` cannot be updated in place; and a `Texture` pointed at a second data object
forgets it when the first is destroyed — the tile is drawn white: PF-L3D-04.) **Keep-alive rule:**
per tile the texture the scene shows, plus — until the next presented frame, and at the latest
the next update — the one it replaced. `ground_tiles.textures_alive()` counts the objects that
exist on the C++ side.

**How the product wires it** (L1.5 Part B, in the workspace of L1.3 — `ui/view3d/workspace.py`,
`ui/view3d/sync_controller.py`):

- **One baker per engine.** The workspace builds its `Scene3DController` with
  `ground_baker=GroundBaker()` (a budget of 10 ms a pass); the controller hands it to its
  `SceneSync`. Every pass of the plan — an edit, a date, the catch-up, the net — bakes in the
  same transaction as the geometry, with the same diff.
- **A ground pass, not a snapshot.** While tiles are pending (`SceneSync.ground_pending`) the
  controller owes a GROUND pass: `SceneSync.continue_ground()` — one bake, at most one
  transaction with only `set_ground` — scheduled exactly like any pass (the posted event of
  `_schedule`). Measured with a chain of 40 posted events of 10 ms each, offscreen and on the
  Windows platform: a timer due after 5 ms fired after the first slice — the chain starves no
  timer (the 2D side's debouncers, the sun animation) — pinned: a 0 ms timer armed inside
  ground pass 5 fires before pass 7. An edit preempts it (its records pass continues the
  ground itself); a hidden view pauses it (a flag, nothing else); a pass that was given up
  does not schedule it (the next change tries again). `TickReport.ground_pass` marks such a
  pass; `snapshot_count` does not move, and the net never sees one: the bake paints images,
  never the scene. The workspace takes a ground pass for no more than that: it does not hand
  the look a sun (`set_sun` restarts the stale-sky timer) and does not count it as "the
  pipeline worked" (that would push the quiet-time release back while the ground paints).
- **A ground pass that fails is rebuilt ONCE per change** (`GROUND_RECOVERIES`). The sink
  raised: a full pass resets and applies — which paints the first slice again and goes
  through — and the next ground pass fails the same way. Rebuilding again was a busy loop on
  the GUI thread (review 3's probe, an engine that refuses one painted tile: 2,308 ground
  passes and 329 recoveries in 3 s, never idle). So the second failure since the last change
  of the plan (`mark_dirty`, `document_changed`, `reset`) gives up like any pass that cannot
  be rebuilt: records dirty, nothing scheduled, the controller `idle`, ONE ERROR line for the
  whole outage (a records pass whose ground then fails does not end it), and a NOTE in the
  problems list — "3D ground: it could not be finished; it is tried again with the next
  change". A change of the light does not rebuild the ground again (the sun animated over a
  broken ground would rebuild on every step); the next edit, date or document does.
- **What the user is told** (`Scene3DController.ground_problems`, plain `GroundProblems`): items
  whose paint raised (`baker.failures`: a row per item — "it could not be painted completely on
  the 3D ground"); and NOTES of the ground as a whole, rows that belong to no item and come
  first: ground work given up until the next change (`GroundProblems.unfinished`), tiles that
  hold more surfaces than they can show (`baker.capped`), tiles that could not be painted
  (`baker.tile_failures`), a bake that raised (`sync.ground_failure`, not tried again until a
  record, the solids or the plan change). An item whose paint failed IS shown — cut off where
  it failed — so it is not counted with the objects "not shown in 3D" (`problem_count`); like
  every note it makes the ground `incomplete`, and the strip says "… the 3D ground does not
  show all of the plan". The list still names the item.
- **A new document** drops the baker's tiles with the plan's other memories
  (`_drop_plan_memories`): a tile not yet painted is bare, never a picture of the old plan.
- **The release policy does not count tiles.** A re-baked tile is a new Model, but tile Models
  need no cache release (twenty cycles of new tile Models stay flat without one), and every
  release leaves about half of the same-size tile textures behind (#532, known limit 11) — so
  `TickReport.retired` counts items only, and ground work never asks for a release or makes
  one more frequent. It cannot make one rarer either: the releases that item changes cause
  leak whatever the ground did before them.
- **The tile's material is the meadow's** — roughness 1.0, specular amount 0.15
  (`Garden.qml`'s `groundTile`): PrincipledMaterial scales the sky's diffuse light by
  (1 − specular amount), so other values put a luma step where a baked lawn meets the endless
  meadow at the plan's edge (the L1.4 look review measured 2 to 8 luma for 0.92 / 0.2). Since
  #798 it is the meadow's very shader: `ground.frag` draws the tiles, the bare plan rectangle
  and the meadow at every preset (§8.29.12, "The meadow's grass").
- **The frozen `--selftest`** bakes one flat lawn with the product's baker (budget 0, 128-px
  tiles: twelve tiles over as many passes) and judges the lawn's colour where it lies.

Pinned by `tests/integration/test_scene3d_ground_wiring.py` (§8.10.10).

`render_records(..., ground_baker=GroundBaker())` does the same for one offscreen frame — it runs
the passes until nothing is pending — and reports `ground_tiles` / `ground_failure` with it.
A STILL PICTURE of a live view goes that way too, never through repeated `host.grab()`
(limit 6).

**Known limits** (each with what was measured; the manual-test checklist of the story names
1, 7 and 9).

1. **Arcs, Bézier curves and text are not on the ground.** They have no record — the snapshot
   knows rectangles, ellipses, circles, polygons and polylines — so the 3D view shows nothing of
   a construction arc, a curve or a text annotation, flat or not.
2. **Fixed by #475 within a bound: a line up to a pixel wide is the canvas's, pixel for pixel,
   where it crosses tiles.** Qt's cosmetic stroker clips each line at the DEVICE's edge and steps
   it from there, and a dashed pen is dashed from there: a tile is another device than the
   canvas's one image. So a plain line or an outline whose pen is up to a pixel wide, or dashed,
   and that crosses a tile border is painted, in each tile, on a **whole-record device**
   (`GroundBaker._whole_device`): an image of all of the record that lies on the plan, which
   the tile's picture so far is copied into and copied back out of. Qt then clips the record at
   the plan's edge, as the canvas does. Measured (`ground_bake_border_measure.py border`, pixels
   off the canvas by more than 8 of 255): a 1 px dashed line across six tiles 664 → 0 (largest
   225 → 0), a dashed circle of 110 cm across a border 720 → 0 (largest 55 → 0), six random
   solid hairlines of 1 px and of 0.5 px up to 855 and 117 → 0 each; every case bit for bit.
   The bound: a record whose whole box is above `WHOLE_DEVICE_MAX_PIXELS` (4 Mpx, 16 MB for the
   one record a tile paints at a time) is cut to the tile as before (a dashed line of 19 km
   keeps its arithmetic dash phase, which Qt's own dasher loses over kilometres beside the
   image), and so is a hairline INSIDE a path style (a border, a bar, a mesh): mean ≤ 0.016, as
   before. On a whole-record device each tile is charged the whole outline's dashes.
3. Where a dashed outline is CUT to a tile (above the whole-record bound), the one corner where
   its two ends meet is blended twice (a pen-width square: at most 120 px by more than 2). On a
   whole-record device it is the canvas's corner.
4. **A dashed circle or ellipse cut to a tile** (above the whole-record bound) **is stroked along
   chords** (0.02 px from the true curve), Qt's own along four Bézier arcs: the dashes lie up to
   a pixel apart (mean about 0.02, about 1,000 px by more than 8, largest 76, for a circle of
   110 cm). Below the bound it is Qt's own call on the whole-record device: bit for bit (#475).
5. A plan of more than 16.7 million cm² (41 × 41 m) is baked at ½ px/cm, a larger one coarser
   still.
6. **No repeated `grab()` on a live host that is not presenting.** Direct3D 11 frees what was
   released when a frame is PRESENTED, and a frame rendered by `grab()` is never presented: in a
   hardware-adapter window that presents nothing, each grabbed frame leaves what was uploaded for
   it committed until the view closes (PF-L3D-04, the grab() paragraph of archive/07-l1-5-ground-bake.md: a `grab()` after every re-bake of a 16 MB ground
   +16 to +17 MB a cycle; no `grab()` +0.0; flat on WARP and wherever frames are presented).
   Re-bakes themselves do not grow the process — gate G6 is unconditional in the two cells it
   has (a software rasteriser that presents; the hardware adapter, whose window presented
   nothing and so renders nothing: PF-L3D-04, the grab() paragraph of archive/07-l1-5-ground-bake.md). A screenshot goes through the offscreen path,
   which gives everything back when its view closes.
7. **While ground work is pending, tiles are stale.** After opening a plan, and after an edit
   that touches a costly tile, the ground catches up over several passes; a tile not yet painted
   shows its older picture (bare ground on first open). Nothing shows the user WHICH tiles are
   behind; `SceneSync.ground_pending` only says that some are.
8. **A record's coordinates are on the contract's grid (1e-7 cm), the item's are not.** An item
   whose points are not round numbers — a chamfered or filleted corner, a turned item — is
   painted from points up to 5e-8 cm away, and single antialiased pixels of a style's elements
   differ (a chamfered gravel path in ONE tile: 118 px, largest 8, mean 0.0003).
9. **A capped tile holds less than the plan**: its smallest records beyond 256 — ranked by how
   much of the tile their paint box overlaps, so a thin diagonal line counts as large and a
   small item on top of 256 larger ones is lost — a style's elements beyond 16,384, dashes
   beyond 32,768 (drawn solid). `GroundBaker.capped` names the tiles; nothing reaches the user
   until the workspace shows it.
10. **Painted as the EXPORT paints, not as the live canvas clips.** The live canvas paints an
    item through its cache, which cuts whatever a style draws beyond the item's bounding
    rectangle — the bars of a 30 cm metal fence reach 37.5 cm from the line, the rectangle 17 cm.
    Exports paint without the cache and show them whole; so does the ground.
11. **CLOSED upstream ([QTBUG-151940](https://qt-project.atlassian.net/browse/QTBUG-151940);
    TD-040; #532 closed by PR #654) — every cache release leaves about half of the ground's same-size tile
    textures behind, re-baked or not.** *Cause:* a Qt Quick 3D 6.11.0 bug, read in its source
    and proven by measurement (#532): `QSSGBufferManager::clear()`
    (`qssgrenderbuffermanager.cpp` ~2049–2052) walks `customTextureMap` with `++it` while
    `releaseTextureData(it.key())` erases through its own lookup (~1516); Qt 6's `QHash` shifts
    the next entry of a collision run back into the freed slot, `++it` skips it, and
    `customTextureMap.clear()` drops the skipped entries unreleased. The key's hash (~2290,
    `qssgrendertexturedata_p.h` 74–77) covers only size, depth, format and transparency, so
    same-size tiles all collide and about half leak per release (WARP, 16 × 512²: +10.8 /
    +11.7 MB a cycle against a prediction of 8 × 1.333 MiB). *The condition* is "two or more
    same-size tile textures cached at a release" — a re-bake is not needed: static tiles, a
    release and a redraw leak too (the "same textures + release −0.28" control of the first
    measurements below was broken: its frame was white, no texture ever loaded).
    *The exposure in the product.* The bake asks for no release and makes none more frequent
    (tile Models are not counted), but EVERY release the workspace makes leaks (ADR-060): at
    64 items that lost their Models and half a second of quiet, or at once at 512 — a delete
    or a regrow of that many, a document change, and a DATE change on a planted plan (every
    dated plant regrows: an animated date releases each time 512 Models have piled up). Qt can
    also release on its own (read in the source, not tested): `~QQuick3DWindowAttachment()`
    queues `QQuickWindow::releaseResources()` when its pending cleanup queue is not empty
    (`qquick3dscenemanager.cpp`, v6.11.0 line 596). Each
    release keeps about half of the ground's same-size tiles. The largest ground is about
    4096² px (limit 5: larger plans are baked coarser) — ~85 MB with its mip chain, so up to
    ~42 MB per release; bench_small's ground (2400 × 1600 px in 20 tiles, 19.5 MiB with mips)
    read, in the workspace's G7 soak on the RTX 4070 (one release per rebuild), dedicated GPU
    memory +9.3 to +11.4 MB per rebuild (eight runs) with the product's release, against 0.0
    to +0.8 with the bake off. *Tried and rejected:* in-place updates (leak, and a stale
    picture), distinct tile sizes (flat at 16 tiles, not at 32 / 64 — chance neighbour
    buckets), tiles as
    `Texture.sourceItem` images (flat in isolation, one generation per rebuild still kept in the
    workspace). *How it is gated* (§8.10.9, review 3): G7 measures the PRODUCT — the bake on —
    against `LEAK_BOUND_MB_PER_RELOAD` (10) + 0.6 × the soak's own tile-texture bytes per
    release × releases per reload (11.7 MB on bench_small, so 21.7); a non-strict `xfail`
    tripwire holds the GPU slope to the plain 10 and passes the day the leak is gone (not
    strict: the leak reads about as much as the bound on this plan); the bake-off run stays
    as Model churn alone, against the plain bound. *A fix:* upstream Qt, or a tile path outside
    the buffer manager's maps that passes G7. *Upstream:* filed on 2026-10-30 as
    [QTBUG-151940](https://qt-project.atlassian.net/browse/QTBUG-151940) (component Quick: 3D,
    affects 6.11.0 and 6.12.0). Its reproducer is committed as
    `docs/09-architecture-decisions/adr-048-evidence/qtbug-151940/texturedata_release_leak.qml`;
    that folder's README says how to run it. Read on 2026-10-30, the loop is unchanged in
    qtquick3d v6.11.3, v6.12.0 and `dev` (eaf90eeb8c32), and the reproducer leaks the same on
    6.12.0 as on 6.11.0 — a bump to 6.11.3 or 6.12.0 does not fix it. How much leaks depends on
    the process's `QHash` seed: 6 to 8 of 16 same-size 512² textures per release
    (`QT_HASH_SEED=0`: 6 in every run), 26 to 32 of 64 same-size 256² textures — below the
    gate's 0.6 share. A fixed seed in the G7 soak child did not narrow the gate's spread
    (#667, §8.10.9: five runs each way), so the gate keeps the share, the non-strict
    tripwire and the app's random seed.
    *Re-checked on the bump to 6.12.0* (Phase 17 L7, #391, 2026-11-03): the reproducer on the
    PyQt6-Qt6 6.12.0 wheels (WARP, frames presented) still leaks — 16 → 96 textures over 10
    cycles, 8 a cycle.
    *Upstream resolved (2026-11-04):* QTBUG-151940 was closed on merge of commit `fd941509f`
    in `qt/qtquick3d#dev` (Gerrit 785272; target Qt 6.13.0); a backport to `6.12` (Gerrit
    786236; target Qt 6.12.1) has +2/+1 and is pending merge. The leak remains active on our
    current 6.12.0 pin; when PyQt6 6.12.1 wheels land, the bump will run the steps below.
    *Re-check* (this entry and TD-040 replace #532 as the tracker). Triggers: every change of
    the Qt pair's version in `pyproject.toml`, and every change of QTBUG-151940 (the owner
    reported it from their account, which watches it; a "Need More Info" there is answered from
    that account). On a change of the report, record its status and fix version here and in
    TD-040; a fix version is a reason to bump the pin, and the bump runs the steps. Steps on a
    bump: (1) Run the reproducer under the new runtime, every time (about 10 s; WARP presents
    with the display asleep). The leak is gone when `registeredTextures` stays at 16 in all 10
    cycles while `framesRendered` rises. (2) Read `QSSGBufferManager::clear()` at the new pin's
    qtquick3d tag as context. If the reproducer still leaks, only the versions named move:
    here, in TD-040, and in `KNOWN_532` and the comment above it in
    `tests/integration/test_view3d_workspace_render.py`. (3) If it no longer leaks, run G7
    several times on a hardware adapter with the display awake:
    `OGP_RENDER3D=1 OGP_RENDER3D_ARTIFACTS=<dir> venv/Scripts/python.exe -m pytest tests/integration/test_view3d_workspace_render.py -m soak -n 0 -s`.
    Every G7 gate passes with or without the leak (the allowance), so judge the numbers: in
    `<dir>/main/workspace-render-measured.json` (a folder per test process since #1052;
    `<dir>/d-soak/main/` when the runner ran the soaks), `G7["rebuild_on/ground=on"]["gpu_slope_second_half_mb_per_reload"]`
    must fall into the range of the `ground=off` entries (0.0 to +0.8 MB per rebuild). The
    tripwire alone proves nothing: it passes with the leak in most runs (§8.10.9). (4) Remove
    `KNOWN_532_SHARE`, the allowance and the tripwire, set TD-040 to `fixed`, and update every
    hit of `git grep -n -e '#532' -e 'QTBUG-151940' -e 'KNOWN_532'` outside `archive/`. If Qt
    closes the report without a fix, record the reason here and in TD-040 and mark the
    limitation permanent.
    *The first measurements, as taken* (before the cause was known — their "re-baked tiles
    only" reading is superseded above): the workspace calls `QQuickWindow.releaseResources()`
    when items lost their Models (ADR-060). When ground tiles were RE-BAKED before such a
    release — new `QQuick3DTextureData` objects replacing old ones — Qt Quick 3D kept about one
    generation of those textures for good. Measured on WARP, a 16-tile ground, twenty cycles:
    re-bake + release each cycle +10.7 to +13.3 MB a cycle (+7.4 to +8.7 without mipmaps);
    re-bake without release flat; one release, then twenty re-bakes flat; a release every
    fifth cycle a step of 10 to 25 MB at each release. In the workspace's own soak
    (bench_small, every rebuild re-bakes): dedicated GPU memory +7.5 MB per rebuild with the
    release after quiet and +19 with the release in the pass, against 0.0 and −0.1 without the
    baker.

### 8.29.6 Built-world builders and base stacking (L1.6)

The production builders live in `core/scene3d/builders/` (ADR-059 addendum "builders v0"); where an
item stands is one rule shared with the 2D shadows (ADR-037 addendum "base stacking").
`builders.production_registry()` is what the wiring hands to `SceneSync`: the twelve built-world
kinds of this section (`builders.register`) and the three plant kinds (`plants.register`,
§8.29.7) — 15 registered kinds, none in both families, every other kind on the default prism
(`tests/unit/test_scene3d_builders.py::TestRegistration`;
`tests/integration/test_scene3d_built_world.py::test_a_raised_bed_with_two_real_plants_through_the_production_registry`
takes a raised bed and two real plants through both).

**Which kind gets which builder.**

| Kind | Module | Parts (`name`: material kind) | Colour |
|---|---|---|---|
| `HOUSE` | `buildings`, `roofs` | `walls`: vc · `roof`: roof | walls sandstone on every route (`buildings._house_walls`, the `BuiltBuilder` `recolour` step; L4's owner pass), roof = clay tile; no usable ridge → one sandstone `walls` block |
| `GARAGE_SHED`, `TOOL_SHED` | `buildings`, `roofs` | `walls`: vc · `roof`: roof | walls tinted, roof = shingle |
| `FENCE` | `lines` → `fences` / `walls` | `fence`: vc — or `hedge`: foliage (hedge style), `wall`: vc (stone style) | tinted (the item's stroke) |
| `WALL` | `lines` → `walls` / `fences` | `wall`: vc — or the fence of its style | tinted |
| `RAISED_BED` | `beds` | `bed`: vc (default/wood) · `walls` + `soil`: vc (architectural fill, #957) | baked oak planks + soil by default; tinted frame (`corten`/`masonry`/`concrete_wall`/`terracotta`) + baked soil for architectural 2D fills |
| `CONTAINER`, `WALL_PLANTER`, `CONTAINER_ROUND` | `beds` | `walls`: vc · `soil`: vc | walls tinted, soil baked (the palette's soil) |
| a `GARDEN_BED` with a height | `beds` | `walls`: vc · `soil`: vc | walls tinted, soil = the item's own fill (`fill_texture`: its "Boden-Substrat") |
| `HEDGE_SECTION`, `HEDGE_POLYGON` | `hedges` | `hedge`: foliage (the dark core and the leaf shell in one mesh) | baked: the hedge texture's greens |
| `TREE`, `SHRUB`, `PERENNIAL` | `plants` (L1.7, §8.29.7 — registered by `plants.register`, not by this section's `register`) | `wood`: vc · `foliage`: foliage — or `placeholder`: vc for a plant without a height (no shadow) | baked: the recipe's palette, the 2D bark colour |
| everything else | `build.default_builder` | tinted sides (`prism_sides`) + a `fill_texture` cap (`prism`), or nothing without a height | the item's own fill on top, the tint on the edges |

**A solid shows the fill the ground baked (#628 follow-up, ADR-037 addendum).** A lawn, path,
terrace, driveway or generic shape is painted into the ground while it lies flat (§8.29.5); the
moment it is given a height it becomes a solid and that painting stops, so its 3D faces carry the
item's own fill: `MeshPart.fill_texture=True` names such a part, and the sink hands its Model
the canvas's picture (`core.fill_patterns.tinted_pattern_pixels` — the same tinted texture the 2D
brush uses, RGBA8, opaque, its mean the fill colour) through `vcPart`'s `baseColorMap`
(`patternMap`). One picture per (pattern, fill colour), shared and refcounted by the sink
(`release_fill` with the last Model), so a recolour is a material update and a removed object
leaves nothing behind. A SOLID fill has no picture and shows its colour through the same call.
UVs are (position + paint_origin) / 256 on the CAP — the canvas's phase, the record's footprint being centred on its anchor (the forge's 256 px at 1 px = 1 cm, pinned against every texture). The SIDES are the item's tint, not the picture: the canvas paints no texture down an edge, and one fill prism smeared a lawn's grass and a bed's soil down the walls (the owner's second pass). A raised flat item keeps its RELIEF too — a lawn's blades ride the new top, and the height gates (`top_cm`/`fit_scale`, `verify_builder`) ignore `ground_detail` so they are not squashed under the requested height. A raised pool's water takes the same picture WITH plan UVs — without them `texture(uFill, UV0)` read one texel (the committed gate measures luma std 0.000 without the UVs — one value over 194,304 pixels — against 17.25 with them, on a 300 × 220 cm pond at 40 cm): `water.frag` samples it through `uFill` (linearised) and keeps its hue rule and reflection. Measured, Direct3D 11,
1000 × 400 top-down, two 300 cm squares at 40 cm: GRASS reads luma std 26.0, SOLID 0.0, at the
same mean (121.3 / 120.8). The X-ray screen door does not sample the map, so a ghosted solid keeps
its fill colour; PF-L3D-17 holds the two engine traps — a `var` map must bind as
`patternMap ? patternMap : null`, and a `Texture` gets its data at birth because a re-pointed one
goes white (`ogp-3d-renderer` §5).

**What a line becomes is decided in one place**, `builders/lines.py`, from its kind and its style
(`params["path_style"]`, a `PathFenceStyle` name, absent for the plain line); `fences.py` and
`walls.py` are geometry only.

| Kind | Style | Built as |
|---|---|---|
| `FENCE` | none | the default fence: posts, two rails, pickets (`WOODEN_FENCE`) |
| `WALL` | none | the wall (`STONE_WALL`) |
| either | one of the five fence styles | that style, whatever the kind |
| either | anything else — a path style, a name no builder knows | a **plain panel**: the stroke as wide as drawn, up to the height |

The last row is the honest fallback: a style without a solid of its own is never given some other
style's look (it used to become a picket fence). It gets the body the plan itself describes — the
solid the 2D shadow model casts. The five names are a mirror (`fences.FENCE_STYLES`;
`core/object_types.py` imports Qt) pinned against `PATH_FENCE_STYLES`' "fence" category, so a new
fence style fails a test until a builder is chosen for it. At run time the fallback writes ONE
warning per style name to the application's log (`lines._report_plain`), on the first build of a
line in that style — never one per build, and for the first 64 names of a session only: then one
line says that no more follow (starting the memory over would log every name again on every
rebuild pass). A style change sets the stroke's colour
and width too (`apply_style_preset`), so it arrives as `replace_geometry` + `update_material`.

**The rules a builder obeys** (on top of §8.29.1's contract):

1. **The top is the height, by construction.** Build FOR the height: the highest vertex is
   `record.height_cm` to the float32. Give primitives a bottom and a top (`boxes(…, z0, z1)`),
   never a size to add. Wrap the shape function in `common.BuiltBuilder`: it applies the safety
   net (`fit_parts`), and `fit_scale(record)` must be 1.0 — a fit that does something is a bug.
2. **No height: the nominal one.** `BuiltBuilder` builds an item without a height at its kind's
   nominal height — what the 2D resolver answers for the kind alone, `effective_height_cm(kind, None)`;
   the builders hold no table of kinds — and with no nominal height it builds no parts. What is
   built casts in 3D (ADR-065, owner's manual pass). This path is nearly dead in production and is kept as the contract for hand-made records:
   every registered kind but `GARDEN_BED` has a default height, so the snapshot always gives its
   record one. And `GARDEN_BED` is registered for a state the GUI can barely produce — a garden
   bed that carries a height (only through its metadata: the panel offers no Height field for a
   garden bed without one) — so that its plants, which then stand 2 cm under its rim, have soil
   to stand on.
3. **Stand on z = 0.** The lowest vertex is the item's own ground. `transform.base_cm` lifts it;
   a builder never adds it.
4. **Polylines from the centre line.** Use `record.path` and `record.path_width_cm`, per
   segment. Never take `record.footprints` of a polyline for its shape: they are the outline of
   its STROKE — for a closed line one outer ring, with the ground it encloses as a hole in
   `record.holes` — and the outer ring alone lids the garden. Nothing may be built over that
   hole: `verify_builder` refuses a solid that covers more than half of it. That default is for
   loops the size of a garden. A wall or hedge reaches 19–20 cm either side of its line, so a
   small closed loop of one covers over half of what it encloses and is refused although it is
   right: verify such a loop with an explicit `hole_cover_limit` and say why (the test for a
   1 m loop uses 0.65). At the other end the gate has a size floor (`build.HOLE_MIN_WIDTH_CM`,
   10 cm): a hole narrower than that is not judged, so a 12 cm loop of wall — one solid block —
   passes. Measured for square loops at 1 cm steps of the side (6 – 200 cm), the default
   refuses: a WALL 15 – 120 cm, a stone-wall fence 16 – 118 cm, a hedge fence 19 – 111 cm and
   again at 114 cm (the gate samples the hole on a coarse grid; its verdict is not monotonic at
   the edge of a range). The test pins three sides only: 12 cm passes, stroke + 12 cm and 1 m
   are refused.
   **One plain outline, or the plain block**: a builder that needs ONE simple outline — a gable
   roof, a bed's frame, a pot, a hedge — checks that it has one (`common.has_one_plain_ring`;
   `footprint_of` raises otherwise). "One plain outline" is: one outer ring, no hole, and NOT
   `params["outline_resolved"]` — the contract's flag for a polygon drawn crossing or touching
   itself. Any other polygon-footprint record is built as `common.plain_block`: ALL regions,
   holes cut out, up to the height (`BuiltBuilder.uses_the_plain_block` decides before any shape
   function runs). The same function is every builder's fallback block (a house without a
   usable ridge), so no fallback takes `footprints[0]` for the whole. **The ring count is not a
   detector of a self-crossing drawing — the flag is.** A resolved outline can be one plain
   ring (a pentagram, measured), and it is still the block: a resolved ring can come within
   0.002 cm of itself, so nothing is offset from it, and a HOUSE's ridge was drawn for another
   outline — the snapshot hands none on, and the house builder hangs no roof even if one is
   handed in. (Until the flag existed, such a house kept a gable roof.)
5. **Stay on the footprint.** A frame's outer face is the footprint; a round container's rim is
   the footprint's own 24-gon (`lathe` puts its ring vertices on `circle_footprint`'s). Stated
   exceptions: a roof oversails by its overhang; a hedge leaf's tip may pass the outline by a few
   centimetres; a linear item has a nominal thickness (the plan has none). **Corners**: `sweep`
   and `offset_ring` mitre a corner up to `BEVEL_BEYOND` = 2 offsets (a turn of 120°) and bevel a
   sharper one on the side where the edges run apart — no eave spike on an acute-triangle house,
   no spike of coping on a hairpin wall. Where the edges run together (an inset, the inside of
   a bend) the true intersection stays, up to `MITER_LIMIT` = 4 offsets from the joint. **The
   bound and its condition:** nothing lies further than 2 offsets from the line or ring it was
   built on when every leg of a line is at least 4 offsets long (76 cm for a wall). A leg
   shorter than the inside mitre runs back along it puts that corner beyond the leg's other
   end; there the bound is 4 offsets (a wall zigzag with 25 cm legs: 2.6–2.7), and the solid
   overlaps itself.
6. **Flat faces from their winding.** Build flat geometry with `primitives.flat_mesh` (normals
   are computed, never written) and pass `outward=` where you know which way a face looks — the
   winding then follows it.
7. **Colour.** A part that shows the item's own colour is `tinted=True` with `palette.TINT`
   (pure white) vertices. Every other colour is a `palette` entry — mirrored from a 2D table and
   pinned to it. A colour in no 2D table is a finding, not a new entry.
8. **Seed** from `params["seed"]` through `build.item_seed`, nothing else — and name the bit
   generator: `np.random.Generator(np.random.PCG64(seed))`, never `np.random.default_rng(seed)`
   (numpy may change what the default is, and every seeded hedge would reshuffle).
9. **Budget.** State triangles per metre or per corner in the module's `triangle_budget`
   (`builders.triangle_budget(record)` dispatches) and assert it as a ceiling — never pin an
   exact count unless the count is the contract. And make no Python-level call per vertex:
   `tests/perf/test_scene3d_built_world_budget.py` counts calls, so a loop over vertices fails on
   any machine, whatever the clock says.
10. **Name sets.** Import a set of names from its Qt-free home (`container_model.MATERIALS`); ask
    a function rather than copy its table (`nominal_height_cm`); where the home imports Qt, mirror
    it and pin the mirror against the source in a test (`FENCE_STYLES`). An unknown name gets the
    honest fallback, never another name's look.

**Primitives** (`builders/primitives.py`, numpy, no Python loop over vertices): `flat_mesh`,
`boxes`, `bevelled_boxes`, `prism`, `polygon_cap`, `sweep` (a `(lateral, z)` profile along a plan
polyline, mitred or bevelled, open or closed, per-edge colours), `plank`, `lathe`, `tubes`, and
the plan helpers `ccw_ring`, `offset_ring` (may return more points than it was given: a bevelled
corner is two), `polygon_triangles`, `split_triangles_by_line`.

**How to add a builder.**

1. Write `_shape(record, height_cm) -> tuple[MeshPart, ...]` in a module of `builders/` and wrap
   it: `build_x = BuiltBuilder(_shape, "x")`.
2. Register the kind in the module's `register(registry)`, add the module to
   `builders/__init__.register`, and add the kind to `BUILT_WORLD_KINDS`.
3. Add records to `tests/unit/scene3d_builder_cases.py` — sizes, the local geometry turned by
   several angles, with and without a height. `tests/unit/test_scene3d_builders.py` then runs gate
   G1 over them: `verify_builder`, exact top, base 0, fit scale 1, budget, winding, footprint,
   colours.
4. Add what only this archetype has (a ridge, a soil level, a seed) as its own test class.

**Base stacking** (truth gate "Base"). `ui/canvas/footprints.item_base_cm(item, lookup, at_date)`
is the one answer to "how high does this item stand". An item is lifted onto a parent's soil only
when BOTH hold:

1. its `parent_bed_id` names a visible `is_bed_type` parent with a resolved height —
   `object_height.standing_base_cm` → `soil_surface_cm(type, height)`: `SOIL_DROP_CM` (2 cm)
   under the rim of a bed, AT the height of a container (whose height is its soil fill height).
   No base is derived from a height that is not finite or beyond `MAX_PARENT_HEIGHT_CM` (10 km,
   the scene contract's bound on every length): such a base would be out of a record's range
   itself. That is all the height module says;
2. its **stable geometric centre** lies inside that parent's shape —
   `footprints.standing_point(item)` (the outline's anchor in scene coordinates: a plant
   circle's centre, the origin of its record) tested with `footprints.shape_contains`, the
   app's one point-in-bed predicate.

Otherwise 0, as before L1.6. The first condition stays the honest half: an explicit link that
geometry does not support (`set_parent_bed` with `link_is_geometric: false`, or a plan written
before #443) never lifts. Since #443 every edit path keeps the link in step with that same stable
centre — creation, moves (arrow keys, typed coordinates, align/distribute, constraint
propagation), a bed's create/resize/turn/vertex edits, paste/duplicate/array/mirror, the panel
and the agent — inside the SAME undo entry as the edit (ADR-037 addendum "bed membership is
reconciled by geometry"). **Where a linked plant stands follows its centre all the same** — the
second condition is asked on every walk, whatever moved the plant.

**A parent the 3D scene does not hold lifts nothing — settled in the snapshot.** Whether a
parent HAS a record is known in one place, `snapshot_records`, once every record is built: a
parent is left out when one of its lengths is beyond the contract's range (a bed 30 km wide, a
bed 10 km + 1 cm high), when its outline cannot be built, when its record failed. Every record
whose `parent_id` names no record is then put on the ground (`base_cm` 0; `parent_id` stays).
`item_base_cm` itself knows nothing of records, and the 2D casters are not touched: in 2D such a
bed still casts, and its plant casts from its soil — except for the bed TALLER than 10 km, whose
plant casts from the ground there too (the height bound above). Both axes are pinned
(`TestTheOneRule::test_a_parent_the_scene_cannot_hold_is_not_there`,
`::test_a_parent_without_a_record_lifts_nothing`).

**One predicate, one point.** Every link decision and the lift ask `shape_contains` with the SAME
point: `bed_membership_point` returns `standing_point` since issue #443 (iii), so a badge, a
highlight or a selection ring cannot change which bed holds a plant or where it stands. There is
no margin and no disagreement left to pin: `TestLinkAndLiftAskTheSamePoint` asserts the two
functions return the same scene point under a badge, and that the link and the lift agree. A new
caller that asks either question takes `standing_point`; neither writes its own containment test
(a guard counts them).

`item_base_cm` is asked by `snapshot_records` (→ `transform.base_cm`) and by
`collect_identified_casters` (→ `IdentifiedCaster.base_cm` and, flattened, `ShadowCaster.base_cm`,
§8.20); its membership half, `standing_parent`, is asked alone by the sun receivers (§8.27: which
parent's solid a plant stands in). `beds.py` puts the soil at the
same `soil_surface_cm` — one function for the soil mesh, the 3D base and the 2D caster's base. A
bed that changes height reaches each of its plants as one `update_transform`; no plant mesh is
rebuilt. A bed that is resized reaches a plant it no longer contains the same way (38 → 0).
**Cost**: 2.8 µs per lifted plant; the parent's shape is built once per walk
(`ItemLookup.shape_of` — Qt's `contains` rebuilds it per call). bench_large, 240 lifted plants:
the caster walk 3.9 ms before L1.6, 5.0 ms now; `snapshot_records` 8.6 → 10.0 ms.
**An `ItemLookup` lives for ONE walk.** It holds each parent's shape as it was when the walk
asked; kept across an edit it answers from the old shape (measured: a bed shrunk away from its
plant, a kept lookup still says 38). Do not keep "the scene's lookup" on a controller or a view:
a test reads the source and holds three things
(`TestTheParentShapeIsBuiltOncePerWalk::test_a_lookup_lives_for_one_walk_and_is_never_kept`):
the identifier `ItemLookup` appears in `src/` only as an import (under its own name), as the
class, as a parameter's annotation and as a call inside the three walks (the casters, the sun
receivers, the 3D records) — so `make = ItemLookup`,
an alias import and `functools.partial(ItemLookup, …)` fail it; a walk binds its lookup to a
local name and uses that name ONLY as an argument of `item_base_cm` / `standing_parent` /
`_record_of` — so a list,
a dict, `.append(lookup)`, `setattr`, `return lookup, 1` and a closure fail it; and the three
functions that take a lookup use their parameter the same way. What a reading cannot see is
stated in the helpers: a dynamic spelling (`type(lookup)(…)`, `getattr(module, "Item" +
"Lookup")`, `copy.copy(lookup)`), and what a callee that only shares the NAME of a taker does.

**A known smell.** `ui/canvas/footprints.py` is collecting jobs: footprints, the base rule and
the app's point-in-bed test — and `core/commands.py` imports the last one from `ui/` (lazily,
inside the function, as it already imported `GardenItemMixin`). The predicate belongs somewhere
both layers may import without that arrow; it is not restructured in L1.6.

**Remaining limits of base stacking.** The nesting decisions are unchanged: a plant links to the
SMALLEST plant-parent containing it, and parents do not nest. Pinned in
`tests/integration/test_scene3d_base_stacking.py::TestMembershipIsReconciledAndTheLinkAloneNeverLifts`:

| State | What the plan holds | Result |
|---|---|---|
| a climber on a trellis that stands in a raised bed | linked to the trellis (the smallest parent) | the climber at 0, its neighbour in the bed at 38 |
| a pot standing on a raised bed | the pot has no parent (only plants do) | the pot on the ground, its plant at the pot's soil (30), not at 68 |
| a bed whose outline is not one plain outline (several rings, a hole, or a self-crossing drawing: `outline_resolved`) | built as the plain block, top at the rim | its plants stand 2 cm INSIDE the block: "on its soil by construction" holds for the bed builders only |
| an explicit Link action on a plant outside the bed | linked, `link_is_geometric: false` | on the ground until the plant's next move re-decides it |

The states that used to be known limits — a bed drawn around a plant, an array copy carrying its
source's link, a plant mirror-copied without its bed, a bed moved by a typed coordinate or
align/distribute — no longer exist: #443 reconciles all of them in the same undo entry, pinned in
`::TestMembershipIsReconciledAndTheLinkAloneNeverLifts` (a, b) and
`::TestCopiesAndMovesFollowTheLink`.

**3D shadows against the 2D model.** The truth gate "Shadows" (`ogp-lush-cinematic` §1,
IoU ≥ 0.85) is defined on a solid box caster. The built world is not a set of boxes, and the
committed `scripts/measure_built_world_shadows.py` says what that costs — 3D area ÷ 2D area, IoU
of the mesh's ground shadow against the 2D model's, and the REACH (how much further, +, or less
far, −, the 3D shadow extends along the shadow direction: where its tip is), each at a sun of
15° / 35° / 60°:

| Kind | 3D ÷ 2D area | IoU | Reach 3D − 2D (cm) | Why |
|---|---|---|---|---|
| raised bed, box, plain panel | 0.99–1.00 | 0.99–1.00 | −0.6 … 0.0 | none: the same prism (its top edge bevelled) |
| hedge (polygon, section) | 0.94–0.98 | 0.93–0.97 | +2.7 … +4.4 | leaf shell drawn in; leaf tips |
| round tub / terracotta pot | 0.89–0.91 / 0.81–0.83 | the same | −0.6 … −0.3 | taper |
| house, sun square to the ridge | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0.0 / 0.0 / 0.0 | gable roof (#440: shared roof+wall triangles; was −270.0 / −270.0 / −108.2 vs flat prism) |
| shed, sun square to the ridge | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0.0 / 0.0 / 0.0 | gable roof (#440: shared roof+wall triangles; was −150.0 / −81.4 / −21.0 vs flat prism) |
| house, sun along the ridge | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0.0 / 0.0 / 0.0 | gable roof (#440: shared roof+wall triangles; was +30.0 vs flat prism) |
| wall | 1.04 / 1.10 / 1.24 | 0.96 / 0.91 / 0.81 | +15.0 / +15.0 / +15.8 | nominal section: WIDER in 3D |
| stone-wall fence, hedge fence | 1.04–1.06 / 1.13–1.15 / 1.31–1.37 | 0.94–0.96 / 0.87–0.89 / 0.73–0.76 | +14.5 … +15.3, +19.5 … +19.6 | nominal section |
| picket fence | 1.01 / 1.01 / 1.00 | 0.66 / 0.67 / 0.68 | +2.0 / +2.0 / +2.4 | porosity (#440 weighted 2D area; unweighted IoU vs full strip) |
| metal fence | 0.99 / 0.99 / 0.98 | 0.19 / 0.20 / 0.24 | +0.8 / +0.8 / +0.8 | porosity (#440 weighted 2D area; unweighted IoU vs full strip) |
| chain-link fence | 1.09 / 1.03 / 1.08 | 0.12 / 0.13 / 0.19 | +1.5 / +1.5 / +1.5 | porosity (#440 weighted 2D area; unweighted IoU vs full strip) |
| pergola | 0.99 / 0.99 / 0.99 | 0.29 / 0.32 / 0.36 | −0.8 / −0.8 / −0.5 | open frame (#698 weighted, #855 reach-trimmed 2D area; IoU vs trimmed prism) |
| trellis | 1.00 / 1.00 / 1.00 | 0.33 / 0.35 / 0.41 | 0.0 / 0.0 / 0.0 | open frame (#698 weighted, #855 reach-trimmed 2D area; IoU vs trimmed prism) |
| swing | 1.00 / 1.00 / 1.00 | 0.18 / 0.19 / 0.21 | 0.0 / 0.0 / 0.0 | open frame (#698 weighted, #855 reach-trimmed 2D area; IoU vs trimmed prism) |
| hammock | 1.00 / 1.00 / 1.00 | 0.23 / 0.33 / 0.43 | 0.0 / 0.0 / 0.0 | open frame (#698 weighted, #855 reach-trimmed 2D area; IoU vs trimmed prism) |
| garden light | 1.00 / 1.00 / 1.00 | 0.21 / 0.29 / 0.39 | 0.0 / 0.0 / 0.0 | open frame (#698 weighted, #855 reach-trimmed 2D area; IoU vs trimmed prism) |
| greenhouse | 1.00 / 1.00 / 1.00 | 0.33 / 0.28 / 0.29 | 0.0 / 0.0 / 0.0 | glass: the frame alone shades (#830; 3D ÷ weighted 2D) |
| parasol | 1.06 / 1.00 / 0.96 | 0.89 / 0.93 / 0.96 | +60.3 / −2.0 / −2.0 | a raised canopy, not a prism (#830) |

So: a solid line item casts a wider shadow in 3D than the 2D model, more at a high sun; a porous
fence casts a fraction of its solid strip — and since #440 the 2D analysis weights a styled
fence by that transmittance (the table's ratio column). For the complete per-kind narrative of
reach differences, nominal sections and pre-#440 gable geometry, see ADR-059 addendum "builders v0"
("Where the tip is").

**Open frames (#698).** A pergola, a trellis, a swing, a hammock and a garden light are mostly
air, and the 2D analysis casts them as their footprint prism WEIGHTED by a transmittance — the
rule a new object kind has to be placed under:

- **Which kinds** is a recorded decision in `core/object_height.py`: `OPEN_FRAME_TYPE_NAMES`
  (weighted), `SOLID_2D_DECISIONS` (mostly air in 3D, solid in 2D, each with its reason — the
  low furniture), `RAISED_CANOPY_TYPE_NAMES` (#830: a solid top at its own height — the
  parasol), `GLASSHOUSE_TYPE_NAMES` (#830: glass counts as direct sun; only the frame shades —
  the greenhouse) and `NO_2D_SHADOW_TYPE_NAMES` (a string of lights).
  `tests/unit/test_open_frames.py` measures every object kind and fails for one whose 3D model
  shades less than half of its prism and that is on none of the lists. A kind belongs on the
  open-frame list when its shade is thin members spread over the whole prism; a solid top on a
  pole or on legs does not — its shade is dark and lies somewhere else.
- **A raised canopy (#830)** carries `base_cm` = its lower edge and `height_cm` = the band's
  thickness, so the shade starts away from the pole at a low sun. The parasol's band is its rim
  (lower edge to rim, 185.6–193.6 cm on the default): measured IoU 0.89 / 0.93 / 0.96 against
  the 3D model, where the prism reads 0.24 / 0.41 / 0.60. A slab up to the item's top covers
  the cone's air and reads 0.53 / 0.70 / 0.84 — do not grow the band.
- **A glasshouse (#830)** carries the 3D builder's frame triangles
  (`core.scene3d.builders.open_frames.glasshouse_frame_triangles`, its `casts_shadow` parts)
  as an `OpenFrame`, so only the aluminium shades. A plan with a framed glasshouse is on the
  weighted path. A gabled greenhouse whose builder has no shadow-casting frame is transparent
  (transmittance 1.0), exactly as 3D is. A framed glasshouse is NOT a soil parent to spare in
  a plant's estimate or the map's plant cells: its frame is between the plant and the sun.
- **A plant does not shade the cells inside its own footprint (#830).** The map's cell under a
  plant is shaded without that plant and without a `holds_plants` soil solid whose outline
  contains it — the rule the estimate already follows — so the map's cell equals the plant's
  estimate and no dark dot sits under a plant. The cells outside its footprint keep its shade.
  A **tree** spares nothing: the ground under a crown on a trunk is in the tree's shade, and
  its centre cell keeps the ground's value (`IdentifiedCaster.is_tree`, PR #1050). It casts
  from its 3D archetype's crown shell (`crown_shadow_shell` as `roof_triangles`), so a low
  sun reaches under the crown, as in the 3D view.
- **The weight is measured, not tabulated**: `1 − A(frame) ÷ A(prism)` for the item's own size,
  height and turn and the sun of the moment (`core.shadow_geometry.open_frame_transmittance`),
  from the 3D builder's own members (`core/scene3d/builders/open_frames.py`; a pergola's from
  `core/pergola.layout`). To make a kind an open frame, add its name and nothing else — its
  production builder is read. Do not add a table of shares: the members' sizes are capped, so
  a share that is right for one footprint is wrong for the next.
- **The prism is trimmed to the frame's own far member tip (#855).** `height ÷ tan a` reaches
  past a swing's top beam, which is mid-frame, and left the 2D shade 4-71 cm beyond the real
  one. `open_frame_effective_length` shortens the swept prism to the largest
  `x·dx + y·dy + z ÷ tan a` of the frame's members, minus the footprint's own reach; the
  transmittance is measured against that trimmed prism, so its tip is the frame's while
  the frame's own shadow is spread over the smaller prism. The table's reach column is
  0.0 cm for the four frames whose top is their far member and -0.8 cm for the pergola.
- **One hook**: the caster walk sets `IdentifiedCaster.frame` (an `OpenFrame`: the members in
  the item's OWN coordinates, its turn beside them); the overlay, the 3D drape, the
  hours-of-sun grid and the plant estimates read `caster_transmittance`. A consumer that asks
  a caster for its height and footprint alone casts it solid — ask the hook.
- **Identical items share one frame.** The walk hands every item of the same geometry and
  turn the same `OpenFrame` object, so it is weighed once per sun position and its shades
  merge into one weighted region. Do not pose a frame into the scene or give it a per-item
  field: fifty garden lights then cost fifty weighings and fifty regions a sample (measured:
  36 ms a sun position against 6 ms).
- **Testing it**: against the measuring script's own projection, over sizes and suns; and at a
  turn other than 0 (a frame turned with the sun shades the same, turned against it does not —
  a defect proportional to the turn is invisible at 0).

**What the numbers are for.** They are analytic references for the builders: one item, the sun
square to a straight 10 m line (a building: square to or along its ridge), the mesh projected
onto the ground without a shadow map. A builder's number below the listed one is a finding. An
ENGINE render is judged on solid casters (the box gate); thin members — a 0.8 cm wire, a 1.6 cm
bar, about one shadow-map texel — will read lower there through no fault of the builder and are
exempt from a per-pixel IoU. The analysis stays the 2D model's; a 3D reviewer measuring shadow
IoU on these kinds reads this table, not the box gate. The full table is in ADR-059's builders
addendum; `tests/unit/test_scene3d_shadow_agreement.py` holds the builders to it within 0.05
(a reach within 1 cm) and every copy of the table to the script's.

### 8.29.7 Plant v0 — archetype silhouettes from the shared recipes (L1.7)

`core/scene3d/builders/plants.py` is the builder of the plant kinds (`TREE`, `SHRUB`,
`PERENNIAL`). It decides nothing about a plant by itself: the **recipe** comes from the tables the
2D sprites are drawn from, through the rule the 2D renderer uses and from the renderer's own
inputs (§8.22.4), and the **size** from the record.

```
record ──plant_sprite()──▶ SpriteRef ──recipe_for()──▶ recipe {a, pal, leaf_scale, n_out, …}
   │  kind, sprite_species (raw), plant_category             │
   │  height_cm, params["radius_cm"], params["seed"]         ▼
   │                                    _build_shape(form, seed, proportion step)   remembered
   │                                       ARCHETYPE_BUILDERS[a]   form, built TO the size
   │                                       _fit → FitReport        the last millimetre, reported
   │                                       _foliage_colors         colour
   └──────── exact height, exact radius ──▶ scaled ──▶ MeshPart "wood" (vc) · "foliage" (foliage)
```

**What a record gets.** `plant_archetype(record)` answers the same question without building.

| Record | Built |
|---|---|
| a plant kind, a canopy radius, a height | the silhouette of its recipe's archetype |
| a plant kind, a canopy radius, `height_cm is None`, usable `params["estimated_height_cm"]` | the same recipe silhouette at its illustrative category height (#557) |
| a plant kind, a canopy radius, `height_cm is None`, no usable fallback | the placeholder (below) |
| anything else — not a plant kind, or a plant record without a usable radius | `default_builder` (the prism, or nothing) |

**3D builds what 2D draws.** `plant_sprite` hands the shared rule exactly what the 2D renderer
hands it: the kind, `params["sprite_species"]` — the item's OWN species string, as it is, blanks
and all — and `params["plant_category"]`. Not `species_name`: that is the species data's common
name where the item has data, and the two differ (a gallery "pumpkin" carries the data of "Winter
Squash" while its own string is "pumpkin"). A species ASSIGNED from the plant database replaces
the item's string with the name of the species assigned (#445), so the plant is drawn and built
with that species. The 2D rules are therefore 3D's too: "Lemon Balm" takes the lemon tree's
recipe, a string of blanks takes the category's, and the melon is no longer the eggplant's.

**One thing 2D draws and 3D does not: the item's fill colour.** The canvas paints a plant's
sprite and then lays the item's FILL COLOUR over its ink at 60 / 255 opacity
(`core/plant_renderer.render_plant_pixmap`, `tint_color=self.fill_color`). The 3D foliage is the
recipe's palette alone — the parts are not `tinted` — so recolouring a plant reaches the sink as
`update_material` and changes nothing in 3D, and the reference of the hue gate (below) is the
UNTINTED sprite. A plant the owner has recoloured on the plan therefore differs in hue between
the views. Deliberate for v0 and an owner question for the look pass: should a recoloured plant
be tinted in 3D as on the canvas? (The pipeline's own tint is a multiplication of the vertex
colours; the canvas's is a 23.5 % overlay — following it exactly needs that mix, not the flag.)

**The thirteen archetypes** — every `a=` of the tables; `ARCHETYPE_BUILDERS` is pinned to
`plant_art.ARCHETYPES`, and an unknown archetype raises (`SceneSync` contains it: that one item
has no solid and is listed in `failures`).

| Archetype | Silhouette | Recipe keys read | Triangles, measured max |
|---|---|---|---|
| `canopy` | tapered trunk, crown of seven soft lobes (five round it, each reaching the canopy circle; the top one ends at the height), a leaf shell on the lobes | `leaf_scale`, `n_out`, `frilly` | 1,904 |
| `conifer` | short trunk, 3–6 star-rimmed cone tiers by the tree's proportions (each a little higher, shorter or deeper cut per plant), a leader | — | 664 |
| `mound` | six lobes sitting on the ground, leaning to one side, a leaf shell on the lobes | `leaf_scale`, `n_out`, `narrow`, `frilly` | 1,608 |
| `climber` | six lobes on a one-turn helix (a pillar when tall, a mat when wide), a leaf shell on the lobes, tendrils | `leaf_scale`, `n_out`, `frilly` | 1,352 |
| `ground` | nine bumps of uneven height under a dense leaf shell | `leaf_scale`, `n_out`, `narrow`, `frilly` | 1,092 |
| `hedge` | a hand-clipped drum: batter, a shoulder cut higher or lower and squarer or rounder, an uneven top a little out of level, fine leaf shell | `leaf_scale`, `n_out` | 900 |
| `rosette` | three rings of broad folded leaves round a heart that ends at the height, or a fourth ring when `heart=False` | `n_out`, `leaf_scale`, `heart` | 560 |
| `head` | two rings of large leaves — the upper ring's tallest leaf is the height — and a low bud | `frilly` | 400 |
| `grass` | seven tufts of thin arching blades, the tallest as tall as the plant | `n_out`, `leaf_scale` | 1,120 |
| `allium` | one clump: an outer layer of arching blades, an inner upright one | `n_out`, `leaf_scale` | 470 |
| `feathery` | twelve thin arching stems carrying narrow leaflets | `n_out`, `leaf_scale` | 792 |
| `flower` | a stalk, twelve broad leaves up its length, a leaf bud at the height | — | 316 |
| `palm` | ringed slender trunk, arching notched fronds, a spear of young fronds to the height | `n_out` | 356 |

(The largest plant of the tables' recipes over the full sweep — every recipe × every proportion
step × three ids, below — held as ceilings by the sweep test. Only the soles a lobe loses on the
ground depend on the dice; the mound's number is its limit by construction, 6 × 128 + 420 × 2,
and the most a mound in the sweep had was 1,600.)

Every archetype also reads `pal` (through `palette_key`). Nothing else of a recipe is read in v0 —
and nothing else CAN be: a builder is handed only the five keys the shape cache is keyed on
(`_FORM_KEYS`), and reading another raises. No feature key (`plant_art.FEATURE_KEYS` — fruit,
flowers, pods, umbels, bulbs, bloom puffs), not `head` (the curd is a flower head), not
`rib_color`, not the sprite radius `r`. The season gates (`ogp-lush-cinematic` §1) arrive with
Package L3; until then a plant shows nothing a season decides, and a crown is never bare.

**A sprite's tuning numbers move its 3D plant.** `leaf_scale` and `n_out` were tuned for the 2D
sprites; the builders read them (a coarse-leaved recipe gets fewer, larger leaves; a fine-leaved
one more, smaller ones). Retuning a sprite therefore changes the leaf count and size of that
species in 3D — within clipped ranges, so never past the budget.

**The budget** is 2,000 triangles a plant (`TRIANGLE_BUDGET`), per archetype, and holds by
construction: every count is a clipped function of recipe numbers (`_Plan.number`,
`_Plan.shell_leaves`) and never of the plant's size.

**Built TO the data.** A builder works in centimetres at the plant's real height and radius and
keeps to them — it is not allowed to build something else and have it scaled into place:

- *The top.* Every archetype places its highest point AT the height: lobes are topped out
  (`_top_out`: the tallest lobe ends at the height), the canopy's top lobe, the rosette's heart,
  the tallest blade, the tallest leaf of a crown whorl (`crown=True`) and the conifer's leader
  end there. Measured over the full sweep (63,099 plants, below): the builder's own top is
  1.0000 of the height in every one.
- *Leaves stay inside by turning* (`_leaves`). A shell leaf faces the way the lobe's SURFACE
  faces where it sits (the ellipsoid's own normal — on a flat cushion that is up, though the ray
  from the plant's heart leaves nearly level). It grows from at least 4 % of the height above the
  ground. With no headroom it lies down: its plane is turned about its own level line until the
  leaf fits between 1.5 % of the height and the height — a rotation, so it keeps its size (on a
  squash 60 cm tall and 3.6 m wide, 45 cm leaves lie flat). At the canopy's edge it is turned in
  its plane, by quarter turns, to the first heading that keeps it inside the canopy circle. And
  it is never longer than 0.6 canopy radii (a leaf count is fixed by the budget, so leaves grow
  with the surface they cover: on a plant 40 times taller than wide they came out 2.4 radii long).
- *Folded leaves and blades* (`_fronds`, `_ribbons`). A leaf of a rosette is as long as the
  plant is WIDE, and its bow, the ripple of its edges and the fold of its rib are heights — each
  is held to the room the plant has (the bow never lifts the leaf above the height; an edge or
  the rib moves at most half way down to the ground). A blade's arch nods its tip without
  shortening the blade.
- *Volumes on the ground* (`_lobes`). A lobe that reaches below the ground sits on it, and the
  triangles lying wholly within 1 % of the height above the ground — its hidden sole — are not
  built: pressed flat at z = 0 they were up to 6.7 % of a mound's triangles and coplanar with the
  ground texture.

**The fit** (`_fit`) then normalises the last millimetre and RETURNS what that took, as a
`FitReport` (`fit_report(recipe, seed, height, radius)` for a built plant). In order: foliage
still beyond the canopy circle — the corner of a leaf lying along the plant's edge — is pulled
back onto it; the foliage's bounding box is centred on the local origin while wood stays where
it stands (a trunk's foot is the plan position); what dips below the ground is pressed onto it
and a plant above the ground is set down, never lifted; everything is scaled so that the widest
span is the canopy diameter and the top the height.

Each of those steps undoes a little of the one before — centring moves a vertex that was pulled
onto the circle off it again, and the scale carries it further — so none of them says where a
vertex ENDS. **The last step does**: whatever FOLIAGE is further than `REACH_MAX` (1.09) canopy
radii from the axis is put ONTO that circle (`_rein_in`). Nothing follows it. A vertex is moved
along the axis it is not farthest on — its larger coordinate stays — so an extreme of the
bounding box along the widest axis remains one: the widest span is still exactly the canopy
diameter and still centred. (Along the other axis the box can lose a hair when the vertex reined
in was that axis's extreme; `FitReport.reined_share` says when anything was moved.)

**What the plant's reach rests on: foliage is the outermost part.** The last step moves foliage
only. Wood is flat-shaded, and a moved vertex would leave its face with a stored normal that is
no longer its winding normal — a face lit from the wrong side (the third review reined a
hand-made wood triangle beyond the bound and got one). It does not need moving: a trunk is built
within 1.45 × 0.22 = 0.32 canopy radii of the plan position (`_canopy`; a conifer's 0.28, a
palm's 0.24), and the fit's xy scale — 1.11 at most, measured — would have to exceed 3.4 to carry
it to the bound. So "no part of a plant beyond 1.09 canopy radii" is two statements: for the
foliage it holds by construction, for ANY builder output; for the plant it holds because the
trunk builders keep wood inside the foliage — an invariant of theirs, asserted for every recipe
at every proportion step (`WOOD_REACH_MAX` = 0.5 in the tests; 0.32 measured) and visible in
`FitReport.reach`, which measures the wood too. A new archetype with wood has to keep it.

**Two kinds of statement — never mix them.** A truth claim about a plant is either STRUCTURAL
(the code makes it true for any input; tests check the mechanism, also on hand-made and random
input to `_fit` itself) or MEASURED (a number a sample gave; a test may hold a tripwire well clear
of it, and a requirement may quote it only as "measured over …"). The first fix round stated a
sample's maxima as limits twice: "at most 1.092 canopy radii" was 1.1006 for one id in 300,000,
and "z95 at least 0.62" was 0.603 for a rhubarb half as tall as wide.

| Holds for every plant | how | tested by |
|---|---|---|
| the top is the height, the base is the ground | by construction: the fit's scale and set-down | every build; 500 hostile point clouds handed to `_fit` |
| the widest span is the canopy diameter, centred on the plan position | by construction: the fit's centring and scale; the last step keeps a vertex's larger coordinate | the same |
| **no FOLIAGE vertex further than 1.09 canopy radii from the axis** (the gate: 1.10) | by construction: the fit's LAST step | the same; the review's two plants (1.1006 and 1.098 before), validated as meshes |
| no WOOD vertex beyond it either | the trunk builders' invariant: wood is built within 0.32 canopy radii of the axis and is not moved | every recipe × every proportion step: ≤ 0.5; `test_the_last_step_leaves_wood_alone` |
| at most 2,000 triangles | by construction: counts are clipped functions of recipe numbers | hostile recipe numbers |
| the size is exact at every size the builder accepts | by construction: the remembered shape is scaled by (radius, radius, height) | 600 random sizes; the corners of the range |

**The sizes a plant is built at.** `build_silhouette` builds a height and a canopy radius between
`MIN_SIZE_CM` (a micrometre) and `MAX_LENGTH_CM` (10 km, the longest length a record can hold —
§8.29.1) and refuses anything else with a `ValueError`: a NaN, zero, a negative, an infinity,
1e300. Outside that range the arithmetic leaves float32 — before the check a height of 1e300
returned a mesh of NaNs with nothing but two RuntimeWarnings, a radius of 1e-310 raised an
`OverflowError` out of a logarithm, a height of 5e-324 a `MeshError`. Inside it all thirteen
archetypes build an exact, valid, finite plant, the four corners included
(`test_the_edges_of_the_range_build_an_exact_plant`). That is also what the scaled meshes rely
on: `build_silhouette` constructs them directly instead of through `Mesh.from_arrays` (which
would copy the shared colour, uv and index arrays for every plant on every tick), so sealing
and finiteness are established by the remembered arrays having come out of `from_arrays` and by
the bounded factors — stated in one place, `_Arrays.scaled`.

**The sweep.** A shape depends on nothing but (recipe form, id, proportion step) — the cache's
key — so sweeping the steps covers every kind of shape the builders can produce, where a list
of sizes is a sample of them. `scripts/measure_plant_art_3d.py truth --ids 3` builds every
recipe × every proportion step from 1 : 50 to 80 : 1 (171 steps) × three ids, a different id in
every cell: 63,099 plants, 63,099 distinct shapes (round 1's "4,392 builds" were 1,912 shapes on
43 of the steps). The unit test sweeps the same grid with one id per cell (21,033 plants).

| Measured over the 63,099 plants (2026-10-11) | largest | tripwire |
|---|---|---|
| the builder's own top before the fit / the height | 1.0000 in every plant | within 2 % of 1 |
| pressed onto the ground / set down / ground-flat foliage triangles | 0 / 0 / 0 | 0 / 0 / 0 |
| foliage vertices pulled back onto the canopy circle | 2.18 % of a plant's (a mound 66 times taller than wide) | ≤ 4 % |
| … from at most | 1.085 canopy radii | ≤ 1.15 |
| x and y scaled by | 1.108 (a rosette of six leaves: six tips cannot all point along an axis); 1.063 without the rosettes | ≤ 1.16 |
| the foliage moved to its centre by | 0.047 canopy radii (0.056 in the review's own sample) | ≤ 0.09 |
| plants the last step had to rein in | 3 of 63,099 — and 6 of 210,330 with ten ids a cell (`reach --ids 10`) — all rosettes, at most 0.29 % of a plant's vertices | ≤ 2 % of a plant's vertices |
| where a plant ends: the farthest vertex from the axis, over those 210,330 | median 1.017, 99.9th percentile 1.064 canopy radii; the farthest that needed no reining in, 1.086 (a canopy) | — (by construction: 1.09) |

Where the foliage's mass is — the height below which 95 % and 99 % of its surface area lies —
is a MEASURED property too, per archetype (`MASS_REACHES` in
`tests/unit/test_scene3d_plants.py`, each tripwire 0.05 or more under the smallest measured):

| Archetype | smallest z95 / z99 measured | | Archetype | smallest z95 / z99 measured |
|---|---|---|---|---|
| hedge | 0.877 / 0.938 | | head | 0.720 / 0.820 |
| climber | 0.861 / 0.950 | | mound | 0.719 / 0.884 |
| canopy | 0.818 / 0.914 | | grass | 0.711 / 0.813 |
| flower | 0.806 / 0.818 | | allium | 0.699 / 0.823 |
| palm | 0.805 / 0.821 | | conifer | 0.697 / 0.840 |
| feathery | 0.730 / 0.828 | | rosette | 0.605 / 0.719 (the review's rhubarb: 0.603) |
| | | | ground | 0.580 / 0.826 |

They differ by nature: a hedge is a drum, a conifer a cone (95 % of a cone's surface lies below
0.78 of its height), a rosette flat leaves round a small heart — flattest where it is about half
as tall as it is wide. What the tripwire is for: the squash that was built 1.4 to 1.6 times too
tall measured 0.70 / 0.76 where it now measures 0.88 / 0.97. And at least six vertices touch the
ground.

The bounding box alone would not make the plan view honest either: a sparse plant whose few long
leaves point anywhere fits its box and still leaves its canopy circle (1.39 radii, before). So
the elements that draw an outline — a rosette's outer leaves, a palm's fronds, an allium's outer
blades, a grass's longest blades, the lobes round a crown, a mound, a climber or a ground cover —
reach at least `_RIM_REACH` (0.97) of the radius and sit within `_RIM_JITTER` (0.10) of an even
slot round the axis. That is why the last step is rarely needed; the last step is why the bound
does not depend on it.

**The shape cache — a plant that grows is the same shape, scaled.** A shape is built once per
(recipe form, seed, proportion step) and remembered; `build_silhouette` scales it to the plan's
exact height and radius. The proportion — height over canopy radius — is rounded to a whole
power of `PROPORTION_STEP` (1.05) for the BUILD only: the scale is exact, so the top is the
height and the widest span the canopy diameter at every size (600 random sizes from 1 : 25 to
40 : 1, to float32) and no number the plan states can be misstated by the rounding. What the
rounding costs is form: one axis is stretched against the other by at most √1.05 — 2.5 %.
Colours, wind weights and indices are the remembered arrays themselves (read-only, shared by every
mesh scaled from them); only positions are computed, and normals when the stretch is not 1.

- *Pure.* The same record gives the same mesh, cold or warm, bit for bit
  (`test_remembering_changes_nothing`, `test_a_warm_tick_gives_what_a_cold_build_gives`).
- *Bounded in bytes, and it follows the plan.* `SHAPE_CACHE_BYTES` = 256 MB; the NUMBER of
  shapes is not capped. A shape holds 18 … 139 kB (76 kB on average over the 123 recipes at
  mature size), so the cap is about 3,500 average plants or 1,900 of the largest trees; the
  larger bench plan holds 24 MB.
- *No cliff at the cap.* A plain least-recently-used cache falls off one: a scrub asks for every
  growing plant once per tick, in the same order, so the shape it drops is always the one it
  needs next — with room for 1,024 shapes and 1,025 growing plants every plant was rebuilt on
  every tick (the first version: 1.9 s a tick against 0.1 s; 6 s at 2,000). So a new shape gets
  room only from shapes that nobody asked for since this very shape was last asked for: a shape
  never asked for before (a new plan, a plant that grew a step) takes the place of the least
  recently asked ones; a shape that was dropped comes back only in place of shapes not asked for
  since — and if everything held is in use, it is built, handed out and not held. Measured with
  a cap of exactly 1,024 shapes (`scripts/measure_plant_art_3d.py cache --fit 1024`, shapes
  REBUILT per warm tick): 1,024 plants 0; 1,025 plants 1; 1,126 plants 102; 2,048 plants 1,024;
  4,096 plants 3,072 — the overflow, plant for plant. Shapes of a plan no longer shown are the
  least recently asked and give way on the new plan's first tick. Pinned at the boundary by
  `TestShapeCache::test_at_its_cap_the_cache_has_no_cliff` and, through the pipeline, by
  `test_beyond_the_cap_a_tick_rebuilds_the_overflow_not_everything`.
- *What that rule costs — at the cap only; below it nothing is ever dropped.* A shape that was
  dropped comes back in TWO builds: on the tick it is asked for again everything held is still
  "in use", so it is built and not held, and on the next tick it is built once more and takes
  its place. Measured by the third review and pinned with the same numbers: going back to a plan
  whose shapes were dropped costs two cold ticks (64, 64, 0 builds — a new plan costs one); a
  scrub BACKWARD at the cap costs twice the forward one (one plant crossing a step per tick, 40
  ticks: 40 builds forward, 79 back); two plans shown in turn, each filling the cap, rebuild the
  one that came first every time — half of all builds. `clear_shape_cache()` when a plan is
  closed avoids all three for the next plan: it forgets the shapes AND the request log.
- *The request log is outside the cap.* To tell a shape in use from one nobody asks for, the
  cache remembers when each of the last 65,536 keys was asked for. That log is not counted in
  the 256 MB; full, it weighs 15–21 MB on top (14.6 MB measured with one recipe form shared by
  all keys; the third review read 20.8 MB). It is bounded by its count and emptied by
  `clear_shape_cache()`.
- *Threads.* GUI thread only. The cache keeps its bookkeeping under a lock and builds outside
  it, so two threads asking for one new shape at once would both build it, to the same result —
  by reading; it has NOT been tested under threads.
- *Read-only for good.* The arrays of a mesh are shared with the remembered shape and with every
  later mesh scaled from it, so one consumer writing to them would damage every later build of
  that plant. A read-only flag on a view of a writeable array can be switched back on by whoever
  holds it (it could: `colors.setflags(write=True)` succeeded); the memory under a mesh's arrays
  is therefore an immutable `bytes` object (`Mesh.from_arrays`, and the scaled positions), and
  the flag cannot be set on the array or on what it is a view of.
- *What a builder may read.* The cache's key and the recipe a builder is handed are one object
  (`_form`): a builder cannot read a recipe key the key does not hold.

**A growing plant stays the plant it was.** A plant's dice depend on its id alone, so crossing a
proportion step changes its proportions, not its form. Measured as the IoU of the side
silhouettes in the unit box (each normalised to its own height and canopy, so a pure change of
proportion scores 1.0), the same id one step on, every step × four ids
(`scripts/measure_plant_art_3d.py growth`): median 0.991 … 1.000 per archetype, against 0.71 …
0.92 for another id at the same step. How often it happens: the review counted 151 crossings in
a year of daily ticks of the larger bench plan — about two per growing plant; 0.6 per tick over
the season in the scrub below. The smallest single steps: 0.87 for a conifer at the
three proportions where it gains a whorl (the stack of whorls is re-divided), then 0.94
(feathery, flower, palm — single leaves turning to stay inside the canopy circle). The conifer
was the one archetype whose dice did depend on the proportion: it rolled them per whorl BUILT,
so a new whorl moved every later number up the stream and the tree was re-rolled as well (0.86
on the same ids). All six whorls' dice are rolled now, whether the tree has them or not;
`test_a_conifer_that_gains_a_whorl_keeps_the_ones_it_had`. The new whorl itself remains a
visible step — a look question, not a truth one.

**What a date scrub costs** — the numbers L1.3 schedules against. One tick = the plan date moves
by a day and `SceneSync.apply` gets the new records. Measured on the dev box (Windows 11, Python
3.12.9, 2026-10-11) with every core busy — other agents' test runs shared the machine — over 30
ticks from 1 May (`tests/perf/test_scene3d_plants_budget.py`) and over 180 ticks from 1 April
(`scripts/measure_plant_art_3d.py scrub`); medians:

| Plan | Plants that change per tick | Warm tick (the scrub as it happens) | Cold tick (nothing remembered) | A first build of all plants |
|---|---|---|---|---|
| `bench_small` (61 plants) | 31 in May; 25 over the season | 6.5 ms (p95 15 ms); 4.6 ms over the season | 142 ms; 75 ms over the season | 221–236 ms |
| `bench_large` (320 plants) | 80 in May; 74 over the season | 15.2 ms (p95 25 ms); 10.3 ms over the season (p95 17, max 78) | 342 ms; 235 ms over the season | 1,210–1,222 ms |

Warm, 0.5 and 0.9 of the changing plants are REBUILT per tick (their proportion crossed a step;
at most 4 in one tick over the season) and the others scaled — a tick is twenty times cheaper
than without the cache. `snapshot_records` itself took 6 ms and 16 ms a day on the same machine
(§8.29.1's budget, not this one). On a quiet machine every number is lower, by about 3.5 — an
inference, not a reading: the builder before the cache read 329–333 ms for a first build of
`bench_large` on a quiet machine, and this one costs the same per first build to within 12 %
(compared in one process). That is why the test states its budgets in units of a reference
workload timed alongside (§8.10.6), about twice the measured units, and asserts the counts that
cause the time: exactly where they are exact (a first build builds every plant once; a cold tick
builds every plant that changed), and as a bound where they are not (warm, at most 10 % of the
plants that changed are rebuilt — measured 1.6 % and 1.1 %).

What L1.3 should take from this: a warm scrub tick is cheap enough to run synchronously; a first
build of a large plan is not (a second on a busy machine for 320 plants) and wants to be spread
over ticks or moved off the GUI thread, as does the first tick after a plan was opened.

**Colour.** Foliage: `_foliage_colors` mixes the palette's base anchors (`b0`, `b1`) and tip
anchors (`t0`, `t1`) in sRGB, as the 2D gradients do, converts to linear light and multiplies with
a hue-neutral depth shade. Each vertex has an *exposure* (0 deep inside or at the base, 1 at an
outer tip); the tip weight is `FOLIAGE_TIP_WEIGHT[archetype] + 0.9 × (exposure − its weighted
mean)`, the mean taken over the vertices' surface area times their shade^(1/2.4) — roughly how
bright each shows — so that the plant's mean tip tone, as it is seen, is the archetype's constant
whatever its geometry. Those thirteen constants are measured from the rendered sprites — the tip
weight whose mix has the hue of a sprite's foliage, median per archetype: 0.68 for an allium's
light blades, 0.11 for a conifer's dark whorls — and the measurement runs as a test
(`test_the_tip_weights_are_measured_from_the_sprites`). Wood: one colour, `BARK_SRGB` = the mean
of `resources/textures/bark.png` in linear light.

**Conventions for the engine.** Parts are named `wood` (material kind `vc`) and `foliage`
(`foliage`); both cast shadows. In the foliage part `uv.x` is the wind sway weight —
`z / height`, 0 at the ground, 1 at the top — and `uv.y` the sway phase in [0, 1): one base phase
per plant, ± 0.1 per leaf or blade, so a crown moves as one and its leaves flutter. Wood has
`uv = 0`. Foliage normals are bent toward the direction away from the crown's heart (0.6 for
volumes, 0.7 for leaves), so a crown shades as one soft volume. Randomness is uniform numbers from
`numpy.random.Generator(PCG64(seed))` — the bit generator named, so that no numpy release
reshuffles every plant.

**No two alike — as a distribution.** Side silhouettes of two ids of one recipe and size (IoU on
a 32 × 32 grid): over 30 ids per recipe — 53,505 pairs — the most alike pair is 97.5 % alike (two hedge
sections), 99 % of all pairs are less than 95.2 % alike, and two pairs exceed 97 % (both hedges —
0.46 % of the hedge's pairs; `scripts/measure_plant_art_3d.py clones`). A clipped hedge section and a
flat ground cover are the two shapes that repeat by nature; the hedge is cut by hand in five
ways for that reason. The gate (twelve ids a recipe): no pair above 0.985, 95 % of an
archetype's pairs below 0.97, at most 3 % above 0.97.

**Unknown height and the placeholder (#557).** `core/plant_height_estimate.py` is the
canonical illustrative table: tree categories 400 cm, shrub/climber categories 150 cm,
flowers/perennials/ornamental grasses/ground cover 60 cm, vegetables/herbs 50 cm. A known
category wins over the item kind; otherwise TREE/SHRUB/PERENNIAL use 400/150/60 cm. The snapshot
adds estimates only for those plant kinds. Existing explicit, measured/current, growth-projected and species
heights retain their precedence in `effective_height_cm` and suppress the fallback.

The snapshot retains `height_cm=None` and adds `params["estimated_height_cm"]` transiently.
The existing sprite recipe, palette and builder supply the plant form at that estimate; the
info card marks its height as estimated. This changes decorative 3D geometry and its shadows
only: analytical 2D shadows and Hours of Sun still see an unknown height and exclude that
caster. Merely viewing 3D writes no species/instance height, saved value or undo command.
Category/gallery/tool plants and sparse online species therefore show their plant form;
a known species such as bundled Oak retains its recorded 4,000 cm height.

`placeholder_parts(radius)` remains the defensive fallback for a height-less record without a
usable category estimate: one part named `placeholder`, a smooth spherical cap over the canopy
circle (48 sides), `min(0.12 × diameter, 25 cm)` high, in the neutral 2D white × 0.5 linear
(sRGB 170 / 167 / 158), material `vc`, `casts_shadow=False`. It reads only the radius.
A height outside the record contract remains an `out_of_range` snapshot refusal, not an
estimate or marker. The former universal no-guessed-height marker policy is superseded by
issue #557; estimates remain explicitly non-authoritative.

Regression coverage: `tests/integration/test_plant_package_558_559_560_552_557.py` and
`tests/integration/test_scene3d_plants.py`; the independent 3D evidence uses real assignment,
the production registry and engine, representative categories in two moods, and a matching
base-commit board. Exact mesh dimensions are judged against the resolved known height or
separate estimate and the existing canopy, never against altered garden data.

**Adding an archetype** (a new `a=` in the tables): write `_name(p: _Plan) -> (wood | None,
foliage)` from the primitives (`_lobes`, `_leaves`, `_ribbons`, `_fronds`, `_revolve`); place its
highest point at `p.height` and its outline on the canopy circle (a regular rim); hand leaves
the plant's radius and height so they stay inside; clip every count that a recipe number feeds;
add it to `ARCHETYPE_BUILDERS` and its measured tip weight to `FOLIAGE_TIP_WEIGHT`, and its
measured mass quantiles to the test's `MASS_REACHES`; roll every die whether or not the plant's
proportions use it (a count that depends on the proportion must not move the stream). The gates
then run by themselves — `tests/unit/test_scene3d_plants.py` builds every recipe of both tables
at every proportion step and at six real sizes — and `scripts/mutation_check_plant_art.py` says
whether they would notice a broken rule.

### 8.29.8 Selection, the info card and walk mode (L1.8)

What connects the canvas selection with the 3D view, and how the garden is walked. The decisions
and every measurement are the **ADR-060 addendum "selection, info card and walk (L1.8)"**; how it
is tested is §8.10.12; what went wrong on the way is PF-E3D-08. The modules are §5.15.

**One selection.** There is one: the canvas scene's. The 3D view holds none.

```
a click in the 3D window                         the canvas
  OrbitInput._release ── host.pick(x, y) ──▶  selection_bridge.apply_click ──▶ setSelected / clearSelection
  (press + release within 4 px, 0.4 s)        (the canvas's rules)                    │
                                                                         scene.selectionChanged
  the ring in the engine  ◀── SceneSync ◀── Scene3DController.set_selection ◀─────────┤
  (one Model, one geometry)   (apply / send_selection)                    the info card ◀┘
```

> **Rule: a selection never touches a model.** Selection is in none of a record's signatures. A
> selection change makes zero `add` / `remove` / `replace_geometry` / `update_transform` /
> `update_material` calls, creates no engine object and destroys none. It is ONE sink call —
> `set_selection(Selection)` — and one re-load of the ring's geometry.

**The canvas's rules are the rules** (`ui/view3d/selection_bridge.py`, measured with real clicks —
the table is in the ADR): a plain click selects one item; Ctrl and Shift toggle; a click on the
ground or the sky clears; an item on a locked layer is transparent — the click selects what lies
behind it along the ray (`PickHit.behind`), or clears; a member of a group selects the outermost
group, and the ring runs round every member.

> **Rule: selecting by id is ONE path for the whole app** — `ui/canvas/select_by_id.py`
> (`item_with_id`, `click_target`, `is_selectable`, `replace_selection`, `select_by_ids`). The
> Diagnostics, Canopy and Guilds panels, the plant search, the 3D "Not Shown in 3D" list
> (`Workspace.select_item`) and a click in 3D (`selection_bridge`, which adds the ray's rule) go
> through it. A new list that names objects calls `select_by_ids` and writes no resolver, group
> rule or locked-layer rule of its own; a structure scan in `test_view3d_selection_workspace.py`
> refuses a `clearSelection` in the panels or the 3D package outside it.

> **Rule: a replaced document reads no selection.** `CanvasScene.document_replaced` comes while
> the OLD items are still in the scene and still selected; the workspace's slot empties the
> ring's wish (`set_selection(())`) instead of reading the scene. A selection made in the new
> document arrives as `selectionChanged`, like any other.

> **Rule: a selection change reads nothing of the plan.** The selection path is
> `Scene3DController.set_selection` → `SceneSync.send_selection`: no snapshot, no builder, one
> sink call — and, since the workspace's plan revision, none with the canvas visible either: a
> repaint goes to the quiet-time net, which finds nothing (measured: 0 snapshots for 4
> selection changes in Split, `unannounced_changes` 0).

> **Rule: `host.pick` is called in one place.** `OrbitInput._release`, once per click. It takes a
> frame from the live view (ADR-060 decision 17): never on a mouse move, a timer or a resize. The
> scan test allows exactly this call, by module, function and name. `HostStateError` means "not
> now": the click does nothing and says nothing.

**The ring** is the outline of the item's footprint — every outer ring, every hole — at its
standing base plus 1 cm, so a plant on a raised bed is ringed at the bed's soil. It is a band of
3 px ON SCREEN (a vertex shader moves each outline point outward by band widths), in the canvas's
selection blue, unlit, casting no shadow, not pickable, and drawn in front of everything: the
built world is thicker than the plan's strokes, and a depth-tested ring of a wall lies inside
its masonry. `core/scene3d/selection.py` builds the mesh; the engine holds one static Model and
one geometry that is re-loaded in place.

To change what is ringed, change `selection_of` (the mesh) — not the shader, which knows only
"outward" and "up". To change the look (width, colour, depth), the three numbers are in
`selection.py` and `Garden.qml` and are pinned against each other by
`tests/unit/test_quick3d_selection_ring.py`.

**The info card** (`ui/view3d/info_card.py`) says what the 3D view shows of the one selected
item: its name and kind, a plant's species, its height and canopy diameter at the plan date or
a built item's height and footprint, the bed it stands on — and, when it has no model, why.

> **Rule: the card reads the record.** Every number on it comes from the item's APPLIED record
> (`SceneSync.records`): the numbers the model was built from. No second computation — a card
> that resolved a height by itself could disagree with the solid beside it.

> **Rule: nothing that comes and goes may resize the 3D view.** The card lives in
> `View3DCardSlot`, a strip of one constant height that is there card or no card; walk mode's
> eye height is a menu on the Walk button, which takes no room. A view that changes its size re-scales its picture
> under the pointer (the next click misses), gets a new swapchain, and answers no click while it
> is between two sizes. `test_no_selection_change_and_no_walk_resizes_the_3d_view` pins the
> engine widget's geometry through every state.

Plan text on the card is untrusted (§8.11): every label is `Qt.TextFormat.PlainText`, every
plan-derived string goes through `clip_line`, no tooltip carries plan text, and no label asks
for the width of its text.

**Walk mode.** The rules are Qt-free in `core/scene3d/walk.py`; `ui/view3d/walk_mode.py` is an
event filter that holds one `WalkState` and feeds it keys and time.

| | |
|---|---|
| The walker | a cylinder of radius 22.5 cm; eye at 165 / 150 / 110 cm; 140 cm/s, twice that with Shift |
| What blocks | built-world records and greenhouses whose top is more than 25 cm up: their footprint (outer minus holes) and the plan-view edges of their SHOWN mesh between 25 and 200 cm |
| What does not | plants other than hedges, furniture, flat items, anything above 200 cm (eaves) |
| Motion | ticks of 1/120 s whatever the frame rate; move, then be pushed out along the normal (sliding); 8 pushes at most, else the tick is refused |
| The edge | the plan rectangle |
| The camera | field of view 60°, near plane 5 cm — its farthest corner is 6.9 cm from the eye, under the walker's radius |
| Keys | W A S D / arrows walk, Shift runs, a drag looks, Escape leaves; a click still selects; every other key, and every key with Ctrl or Alt, is the app's |
| The keyboard | "Walk" gives the 3D view the keyboard (`Quick3DHost.focus`) and leaving gives it back (while the view still has it) |

> **Rule: while walking, the walk keys belong to the walker** (`walk_mode.WALKER_KEYS`, stated
> once). They are claimed at `ShortcutOverride` — the event Qt sends to the view's window
> before it looks for a shortcut — unless Ctrl, Alt or Meta is held; every other key is passed
> on. A filter that takes only `KeyPress` loses a key to any shortcut of the main window: the
> 3D view is embedded, so the main window stays the active window and its shortcuts are live
> (S was Snap to Grid). A new key for walk mode goes into `WALKER_KEYS` and nowhere else.

> **Rule: the walker collides with what is drawn.** `build_world(records, width, depth,
> parts_of=…)` is handed the registry's own builder. A new builder that makes a solid wider than
> its footprint blocks the walker with no line of walk code; a new KIND that should block is
> added to `WALK_SOLID_KINDS` (it is `BUILT_WORLD_KINDS` plus the greenhouse).

> **Rule: walk mode borrows the camera and gives it back.** `Workspace._apply_camera` is the one
> place that tells the host where the camera is; while walking it asks `WalkMode.camera()`. Walk
> mode never writes the orbit camera, the plan or the undo stack: leaving shows the pose the
> user had, to the last digit.

The walker starts where the orbit camera looks — on the nearest free ground if that spot is
inside a solid — facing the way it looks. A hidden pane lets go of every key and keeps the
walker; an edit while walking rebuilds its world, and the walker is moved to free ground if
something was put where it stands. A new document, "Reset 3D View" and Escape leave walk mode.

Not in v0: plants as obstacles, stairs and slopes (the ground is flat), doors, pointer capture,
a hover highlight, a box selection in 3D.

### 8.29.9 The default, what the old view promised, and its removal (L1.9 / L1.10)

The workspace is the 3D view of every main window. The decision and every measurement are the
**ADR-060 addendum "the default and the removal"**; how it is tested is §8.10.13; what went
wrong on the way is PF-E3D-09.

**One code path.** There is no switch: `app/application.py::_setup_central_widget` builds the
`Workspace` around the canvas view, always. Starting the app imports `ui/view3d/workspace.py`
and what it needs (no Qt Quick, no QML — the engine is loaded on the first switch to 3D or
Split, `Workspace.engine_factory`), and the app starts in Plan mode in every session (the mode
is not saved). View → "3D View" — the direct workspace action, with its icon —
switches Plan to Split (`_on_show_3d_view`); in 3D or Split it does nothing. The safety net is
the start marker and compatibility mode (`ui/view3d/init_guard.py`, FR-3D-WS-07), not a flag:

| What goes wrong | What the user gets |
|---|---|
| the engine cannot be imported (a missing or mismatched Qt Quick 3D DLL in a frozen build — the #277 class) | the 3D pane says so and offers "Try Again"; the rest of the app runs (`Workspace._start_engine` catches it) |
| the graphics device cannot be created | "3D is unavailable on this graphics device", and compatibility mode for the next start |
| the driver kills the process while 3D starts | the marker stays; the next start of 3D is in compatibility mode and says so |
| it dies in compatibility mode too | 3D is switched off, with the way back on screen |
| it fails AFTER the first frame | the app starts in Plan mode next time; "Use Compatibility Mode Next Time" is in the 3D strip |

> **Rule: Plan mode costs nothing of 3D.** No engine module is loaded before the user asks
> for 3D (the import scan, G1 in a fresh process; the render twin in
> `test_view3d_default_render.py`). A change that imports Qt Quick, QML or `quick3d` at
> start-up — or makes the workspace build its pane before it is asked — fails both.

**Date playback is throttled** (#531). Each date regrows the dated plants. Until #531 every
regrowth destroyed their Models, and every Model Qt Quick 3D destroys leaves 15 to 20 kB behind
(ADR-060 decision 16): an arrow key held in the date field (about 30 steps a second) regrew all
of them on every step. Since #531 a regrowth reloads the Models in place (the ADR-069 addendum
has the measured cost); the interval stays until #804 re-measures it. `Scene3DController._on_date_changed` regrows at once if
`DATE_REGROW_MIN_MS` (500) has passed since the last regrowth for a date, and otherwise books ONE
trailing regrowth for the end of the interval, which runs only if the clock's date is not the
one the last records pass read. The light follows every step (a light-only pass, no snapshot).
The trailing check stamps the throttle only when it marks records dirty (#542).
A no-op retains the prior timestamp. Controller integration tests use an explicit
module-scoped clock at three origins, consume a manually fired timer before its
slot, and assert admission through the real date signal plus the resulting snapshot
(PF-TST-25); pytest-qt waits and pipeline performance measurements keep real time.
Hidden, a date is a flag (no timer). Measured below: 1.5 to 1.6 regrowth passes a second while
the date steps.

**A lawn's colour follows a held date late** (#531, owner's manual test of #531). A lawn's
fill follows the plan date on a four-day grid (`seasonal_ground_tint`), so every fourth day a
held key re-coloured every lawn and the ground baker re-baked every tile under it. A re-baked
tile is a new Model with a new texture, and each one the engine destroys keeps memory (#531,
#532); stubbing `set_ground` alone flattened the process on the food-forest example. The
measurements are in the ADR-069 addendum 2 and case study 286 of `debug-verbose`. `Scene3DController._season_date_for` therefore reads the lawns'
colour at the date they last showed while the date keeps changing (a change within
`SEASON_REST_MS` = 800 ms of the one before), and at the plan date when the date has rested
that long, when they have shown the old date for `SEASON_MAX_HOLD_MS` = 10 s, or for a
single pick (the first step of a key applies at once). The held answer books a trailing
pass (`_season_timer`). The meadow's uniform follows the same date
(`Workspace._show_ground_season` reads `controller.season_date`), so lawn and meadow never
disagree in colour; the plants and the light are not held. A recording tour switches the
hold off (`Scene3DController.hold_season`, set by the capture coordinator's `start_tour`): every frame of a
video shows the plan date's lawns, and `idle` waits for a held lawn's trailing pass. The
hold reduces the re-bakes, it does not end them: one lawn re-bake every 10 s at most remains
while a key is held. The in-place alternative does not
work: a tile's texture of 256 x 256 pixels or more does not show data loaded into it again
(the `ground_tiles` docstring has the measurement).

> **Rule: a timer that books a pass is part of "idle".** `Scene3DController.idle` and the
> tests' `pipeline_settled` wait for the posted pass, the tick timer, the date timer AND the season timer.

**The wind's clock is unchanged.** FU-L14-2 (memory growing while the wind runs) did not
reproduce on 2026-10-19: six alternating soaks of 4–5 minutes, three with the `FrameAnimation`
and three with a C++ `NumberAnimation` (no JavaScript per frame), read 0.46–2.03 MB a minute
from the first sample to the last, second-half slopes 0.0–1.51 — the two clocks inside each
other's spread, dedicated GPU memory flat. The clock change was reverted. But a seventh run the same day (the final render tier on the L1.9/L1.10 tree) read a second-half slope of 2.637
MB a minute against the registered bound of 2.0: the growth is intermittent, not gone. The gate
was a non-strict `xfail` citing #534. **Not reproduced on Qt 6.12.0** (#534, 2026-11-24, RTX
4070, timer-paced): the gate five times in a row at 0.0 MB a minute (GPU 0.0, about 7,190
frames each); 6-minute arms of the product (21,634 frames: 1,132.5 → 1,133.9 MB, slope 0.29),
of frames WITHOUT the clock (a 16 ms timer asks for them: 0.70) and of the QML collector every
5 s (0.84); a 3-minute `tracemalloc` arm −0.04, with nothing of the product's Python kept (the
kept blocks were the driver's own memory readings). Whether the bump to 6.12.0 or a later
change removed it is not isolated; the earlier growth was measured on 6.11. The gate is a plain
assertion again; the product's vblank-paced path is still unmeasured.

#### FR-SUN-06 / 07 / 08, clause by clause

Each row is a test of the NEW view, or a stated difference the owner sees.

| What the old view promised | The new view | Evidence |
|---|---|---|
| View → "3D View…" opens a separate window | **differs:** the same entry shows Split in the main window; 3D and Split are modes (Alt+2 / Alt+3) — no second window, so no window to lose behind the main one | `test_view3d_workspace.py::test_the_3d_view_action_shows_the_3d_pane_and_reaches_no_window` |
| every visible object with a footprint, extruded at its effective height | the same objects at the same height — the 2D resolver's (FR-SUN-02) | `test_scene3d_snapshot.py::TestRecordContent::test_height_is_the_2d_resolver_s`, `test_scene3d_built_world.py::test_kinds_builders_heights_and_bases` |
| … as prisms in their fill colour | **differs:** buildings, fences, walls, beds, containers and hedges as built shapes (L1.6); plants as their sprite's archetype (L1.7); the other kinds as prisms in their fill colour | `test_scene3d_built_world.py`, `test_scene3d_plants.py::test_every_gallery_plant_is_built_as_the_sprite_the_canvas_draws`, `test_scene3d_snapshot.py::TestRecordContent::test_material` |
| the same footprints as the 2D shadow overlay | the same footprints (`ui/canvas/footprints`, one caster walk); a prism's shadow is the 2D model's; other shapes differ by the measured amounts of FR-SUN-11 | `test_scene3d_shadow_agreement.py::test_a_prism_casts_the_shadow_the_2d_model_casts`, `::test_prisms_pots_and_post_fences_end_where_the_2d_shadow_ends` |
| height-less objects (lawns, paths, in-ground beds) as thin ground decals | **differs:** no decal — they are painted onto the 3D ground as the plan paints them: the same textures and tints, pens, path and fence styles and sprites, north up, in the plan's stacking order; under a solid the ground shows what was drawn there (FR-3D-GROUND-01 / 02, L1.5) | `test_scene3d_ground_bake.py::TestParityPerPattern`, `::TestParityOfPaths`, `::TestParityOfSprites`, `::TestWhatIsPainted::test_a_solid_is_not_painted_and_the_lawn_runs_on_under_it`, `test_scene3d_ground_wiring.py::test_the_workspace_bakes_the_ground_of_what_is_drawn`, render `test_scene3d_ground_render.py::test_a_real_plan_shows_its_baked_ground_in_the_engine` |
| a ground plane the size of the canvas | the plan ground is the canvas rectangle, baked from the plan, in a meadow; it follows a resized canvas | `test_view3d_sync_controller.py::test_a_resized_canvas_moves_the_ground` |
| an orbit camera (drag rotates, wheel zooms), framed on the plan | **differs in the buttons:** right drag orbits, left drag pans, the wheel zooms, both buttons zoom (Qt 3D's own `QOrbitCameraController` mapping); keys too; framed on the first open and on a new plan, never by an edit | `tests/ui/test_view3d_orbit_input.py`, `test_view3d_workspace_widget.py::test_no_edit_moves_the_camera_and_a_document_change_frames_once` |
| a directional sun from the sim date / time and the location | the same, the one sim clock; shadows from a shadow map | `test_view3d_sync_controller.py::test_a_time_change_moves_the_light_and_takes_no_snapshot`, `tests/ui/test_quick3d_host.py::TestKeyLight` |
| no location → a pleasant southern midday (50°, 180°) | the same sun (`NO_LOCATION_SUN`) | `test_view3d_sync_controller.py::test_without_a_location_the_documented_default_sun_is_sent_once` |
| sun below the horizon → a dim bluish overhead light | **differs:** the light fades through civil twilight (to −6°) into a moonlit night (moon from azimuth 165°, elevation 38°) — darker than noon by more than four times | `test_scene3d_look.py::test_night_begins_at_the_end_of_civil_twilight`, render `test_view3d_looks_render.py::test_night_is_under_a_quarter_of_noons_luminance_on_the_same_shot` |
| a snapshot: rebuilt on open, by Refresh, on a date change — NOT live | **differs:** live — every edit within 50 ms (p95) on the small bench plan; no Refresh button | `test_view3d_workspace.py::test_the_workflow_plan_split_edit_pause_clock_new_open_close`, render `test_view3d_workspace_render.py::test_an_edit_is_in_a_finished_frame_within_50_ms_on_the_small_plan` |
| lighting only, no shadow maps | **differs:** shadow maps whose ground coverage matches the 2D shadow (IoU ≥ 0.85 at 15° / 35° / 60°) | render `test_view3d_looks_render.py::test_the_shadow_of_a_box_matches_the_2d_shadow_in_perspective_with_cascades` |
| read-only (no 3D editing) | the same; a click selects (one selection with the plan) and is no undo step | `test_view3d_selection_workspace.py::test_a_plain_click_selects_only_that_item_on_the_canvas` |
| nothing 3D in the `.ogp` | the same: camera, mode, walk and selection leave the saved file as it was | `test_view3d_workspace.py::test_using_3d_writes_nothing_into_the_plan_file` |
| closing the window | **differs:** there is no window; Plan mode hides 3D and pauses it (no work while hidden), and closing the app with 3D visible, hidden or never opened is clean | `test_view3d_workspace_widget.py::test_the_pipeline_is_paused_in_plan_mode_and_catches_up_once`, render `test_view3d_workspace_render.py::test_the_app_closes_clean_with_3d_visible` (and `…hidden_again`, `…never_opened`) |
| Walk at a fixed 165 cm | 165 cm by default; **differs:** 150 and 110 cm on offer | `test_view3d_selection_workspace.py::test_the_eye_height_presets_move_the_eye_and_are_kept`, `test_scene3d_walk.py::test_the_eye_is_at_eye_height_and_looks_where_the_walker_looks` |
| W A S D / arrow keys move | the same; Shift runs | `test_view3d_selection_workspace.py::test_the_walkers_keys_beat_the_windows_shortcuts_and_no_other_key_does`, `tests/ui/test_view3d_walk_mode.py` |
| holding the left button looks around | **differs:** a drag looks around (a click still selects) | `test_view3d_selection_workspace.py::test_a_flick_that_turns_the_walkers_view_is_no_click`, `::test_a_click_still_selects_while_walking` |
| Esc returns to orbit, the orbit camera restored exactly | the same (Escape or the Walk button) | `test_view3d_selection_workspace.py::test_enter_walk_and_leave_restores_the_orbit_pose_exactly` |
| clamped to the plan + 150 cm, cannot leave eye height | **differs:** the plan's edge is the edge (no margin); the eye height is held | `test_scene3d_walk.py::test_the_canvas_bounds_are_the_worlds_edge` |
| no collision (passes through objects) | **differs:** a body 45 cm wide; walls, fences, buildings, hedges, raised beds and containers stop it; plants and furniture do not | `test_scene3d_walk.py`, `test_view3d_walk_bench.py`, `test_view3d_selection_walk.py::test_a_twenty_centimetre_gap_does_not_let_the_walker_through` |
| the sun stays live while walking | the same | `test_view3d_workspace.py::test_using_3d_writes_nothing_into_the_plan_file` (a time change while walking reaches the engine) |
| measured current size drives the 3D extrusion | the same: the record's height and canopy are the 2D resolver's (FR-3D-PLANT-02) | `test_scene3d_plants.py::test_a_planted_garden_is_built_to_the_plan_and_grows_with_the_date` |
| 3D needs Refresh after a measurement edit | **differs:** follows the edit at once | `test_view3d_plan_revision.py` (the Plant Details fields nudge the plan revision) |
| growth from the planting date, one model, one plan date | the same; dated plants regrow on a date change (at most twice a second while the date keeps changing) | `test_view3d_sync_controller.py::test_a_date_change_regrows_the_dated_plants_and_nothing_else`, `::test_a_date_held_down_regrows_at_once_and_once_more_on_its_last_day` |
| an explicit height override wins; an unmeasured plant stays mature at every date | the same (the 2D resolver) | `test_scene3d_snapshot.py::TestRecordContent::test_height_is_the_2d_resolver_s`, `TestDiffMatrix::test_the_date_changes_nothing_but_dated_plants` |

FR-SUN-06 / 07 / 08 are rewritten to say what the product does now and point to the FR-3D-* requirements.

#### What the default costs (measured, RTX 4070 / Direct3D 11 and WARP, 2026-10-19)

Through the product's own `main()` in a child process (`workspace_default_measure.py`; the
old window through its own slot on the L1.9 tree, before L1.10 deleted it). Window maximised on
a 5120 × 1440 desktop: the 3D pane in Split is 2334 × 1105 px. The new view at the product's
defaults (quality Automatic, the wind running) except where the row says "still" (the workspace
gate's still look: High, reduced motion). Private bytes swing by 100 MB and more within a run
(L1.8): every memory figure is the median of three readings 200 ms apart, and dedicated GPU
memory (DXGI, this process) is the steadier one. "Cold" = the first run after the code changed;
the later runs had the OS's file cache and the GPU driver's own shader cache (Qt's caches are in
each run's throw-away profile).

| Row | Small bench plan (98 records) | Large bench plan (424) | Old Qt 3D window (small / large) |
|---|---|---|---|
| start-up to the first turn of the event loop, no plan, 3D never opened (median of 5) | 2.20 s (2.12–2.24) — the tree before the flip: 2.19 s (2.04–2.24) | — | (the same start: the old window was never loaded at start-up either) |
| engine modules loaded before 3D is asked for | 0 | 0 | 0 Qt 3D modules |
| first 3D click → first presented frame | 1.10 / 1.12 s (cold 1.88) | 1.81 / 1.86 s (cold 1.77) | 0.57 / 0.58 s; 0.74 s (on screen) |
| first 3D click → first finished readback | 2.29 / 2.33 s (cold 4.49) | 3.25 / 3.31 s (cold 3.30) | — (no readback; opening is synchronous: 0.55 / 0.66 s) |
| edit → finished frame, 120 edits (still) | p50 24.1, **p95 45.9**, max 83.9 ms | p50 62.1, p95 180, max 327 ms | — (no live sync: Refresh rebuilds the scene in 32 / 196 ms) |
| snapshot per pass, 100 edits | p50 3.2, p95 3.6 ms (cold 6.7 / 9.4) | p50 13.1, p95 14.6–15.3 ms | — |
| committed memory before 3D → after the first frame | 880 → 1,428–1,677 MB | 901–909 → 1,849–1,858 MB | 877 → 1,203–1,205 MB; 905 → 1,601 MB |
| dedicated GPU memory after the first frame | 312 MB | 312 MB | 45 / 47 MB |
| after 100 more edits (committed / GPU) | 1,415–1,443 / 312–329 MB | 1,682–1,695 / 329 MB | 1,176–1,179 / 45 MB; 1,644 / 50 MB (no Refresh) |
| on WARP (the whole process on the software adapter): first frame / first readback; edit → frame (still) | 0.96 s / 11.6 s (a sky probe: see below); p50 243, p95 429 ms; snapshot p50 5.2 ms; committed 871–881 → 1,685–1,693 MB | — | not measured: Qt 3D ignores Qt Quick's software switch (it rendered on the GPU) |
| date playback, 60 s, a step every 33 ms, 20 dated trees: regrowth passes / Models replaced | the interval (500 ms): 90 / 1,800 and 97 / 1,940 (349 and 501 steps); none (before L1.9): 312 / 6,240 and 452 / 9,040 — every step | — | — |

**Frame cost per preset** (`scripts/render_beauty_board.py --size 1280x720 --presets
low,medium,high,ultra --shots golden_hour --fps-seconds 5`, the wind running; L1.4's table
re-run on the L1.9 tree). The display was asleep: a vblank-paced run presents no frame there, so
the GPU rows are timer-paced (`QT_D3D_NO_VBLANK_THREAD=1`, capped near 60). "rb" is the median
readback of a new frame — an upper bound of a frame's cost on the GPU.

| Plan, device | low | medium | high | ultra |
|---|---|---|---|---|
| small, RTX 4070 (paced) | 59.2 fps, rb 7.9 ms | 57.4, rb 9.1 | 58.8, rb 8.9 | 59.4, rb 14.2 |
| large, RTX 4070 (paced) | 59.4, rb 13.9 | 58.8, rb 12.6 | 59.2, rb 14.8 | 59.4, rb 20.7 |
| small, WARP (vblank / paced) | 23.2 / 19.7 | 13.8 / 5.7 | 9.8 / 4.1 | 4.8 / 1.9 |
| large, WARP (vblank / paced) | 6.0 / 12.8 | 7.7 / 8.3 | 2.5 / 5.8 | 1.2 / 3.1 |

L1.4 measured the same shot with the display awake: RTX 4070 small 57–60 fps at every preset,
large 60 / 51–53 / 45–54 / 36–41; WARP small 22.6 / 14.2 / 9.6 / 4.7, large 10.5 / 7.8 / 5.6 /
2.9. Today's WARP rows scatter by a factor of two between two runs of the same tree (another
process shared the CPU) — the order of the presets holds, the numbers do not repeat. An
integrated GPU is unmeasured.

What the table says, honestly:

- **The new view costs more than the old one did.** It reaches its first frame about twice as
  late (1.1 against 0.6 s on the small plan), keeps 550–800 MB more committed memory and 312
  against 45 MB on the graphics card. It draws a sky with a light probe, two shadow cascades,
  4× multisampling, ambient occlusion, glow and a wind; the old one drew lit prisms. The first
  frame is still inside the 10 s bound of `test_view3d_default_render.py`; nothing else had a
  bound before this story — these are the numbers the owner accepted at the L1 pull request
  (2026-10-19, no lighter default preset; ADR-060 addendum D5).
- **Edit → frame on the small plan is 45.9 ms at p95 in a 2334 × 1105 pane** — under ADR-060's
  50 ms bound, with less room than L1.3 measured (19.7 ms in a 574 × 734 pane, 29.2 maximised);
  L1.4's look made a frame dearer. The large plan has no bound (180 ms p95).
- **A machine whose ONLY adapter is WARP** (no GPU at all, not the workspace's compatibility
  mode) gets the hardware look on the software rasteriser: a sky light probe (the first readback
  11.6 s) and the wind (L1.4 measured the wind on WARP at 1,351 % of one core) — a follow-up
  issue, not fixed here: the look's software rule follows compatibility mode, not the adapter.
- **Date playback**: the interval holds — 1.5 to 1.6 regrowth passes a second however fast the
  date steps; without it every step regrew all 20 trees. Committed and GPU memory could not
  resolve a slope in a minute (private bytes swung by ±100 MB, GPU memory by ±80 MB around
  releases). By the residual L1.3 measured (15–20 kB per destroyed Model), a held key costs at
  most 2 × 20 × 60 = 2,400 Models a minute — 36 to 48 MB a minute — against the 0.7 GB a minute
  estimated for a key that regrows on every one of its 30 steps a second.

#### With the ground (L1.5 joined; measured on the merged tree, 2026-10-19)

L1.5's ground bake joined after the tables above were measured. The same scenarios on the merged
tree (RTX 4070 unless the row says WARP; the small plan one cold and two warm runs, the large one
cold and one warm; dedicated GPU memory is the steady reading, committed memory the median of
three):

| Row | Small bench plan | Large bench plan | Against the tables above |
|---|---|---|---|
| start-up, 3D never opened (3 runs) | 2.12–2.14 s, 0 engine modules | — | unchanged |
| first 3D click → first presented frame | 1.11–1.22 s | 1.91–2.15 s | small unchanged, large +0.1–0.3 s |
| first 3D click → first finished readback | 2.68–2.96 s | 4.21–4.33 s | +0.4–0.6 s and +1.0 s: the ground's first passes |
| dedicated GPU memory after the first frame | 332.5 MB | 427–429 MB | +20 MB and +115 MB: the ground's tile textures |
| committed memory before 3D → after the first frame | 880 → 1,724–1,743 MB | 903–904 → 2,180 MB | higher by ~50–300 and ~320 MB (private bytes swing) |
| after 100 more edits (committed / GPU) | 1,490–1,495 / 332.6 MB | 1,913–1,914 / 408 MB | — |
| snapshot per pass, p50 / p95 | 3.5 / 4.0–6.3 ms | 14.6 / 21.8–24.8 ms | — |
| edit → finished frame (still), 120 edits | p50 22.2, **p95 41.5**, max 64.9 ms | p50 54.7, p95 103, max 235 ms | within run-to-run spread (45.9 and 180 above) |
| WARP, small: first frame / first readback; edit → frame | 1.05 s / 12.8 s; p50 370, p95 427 ms | — | the readback +1.2 s |
| date playback, 60 s, a step every 33 ms, 20 dated trees: regrowth passes / cache releases / dedicated GPU memory | the interval: 101 and 104 passes, 5 and 6 releases, **+41 and +63 MB a minute**; none: 339 and 219 passes, 13 and 9 releases, +112 and +76 MB a minute | — | without the ground (above) no GPU trend could be resolved (−18.6 to +2.7 MB a minute) |

- **#532, measured on the default's own path.** Each cache release now keeps 8.2 to 10.5 MB of
  dedicated GPU memory (the minute's GPU slope over its releases, four runs) — about half of
  bench_small's ground, what L1.5 measured in G7 (+9.3 to +11.4 MB per rebuild). Date playback
  releases about once per 512 retired Models: the interval cut a held key's releases from 9–13 to
  5–6 a minute, so a minute of held date key keeps 41–63 MB on this plan instead of 76–112; on the
  largest ground (~42 MB per release) that would be about 210–250 MB a minute. The interval
  cannot make one release leak less. The owner shipped the default with #532 open (decided at
  the L1 pull request on 2026-10-19; the ADR-060 addendum, D5).
- **The ground's own cost** is GPU memory for its tiles (+20 MB on the small plan, +115 MB on
  the large) and up to a second before the first frame is complete; it changes nothing at
  start-up and nothing measurable per edit.

#### After the removal (L1.10)

The workspace is the only 3D code. What the old view needed and the host does not is the scar
table of the ADR-060 addendum; what left the bundle is ADR-048's closing addendum. Three rules
remain for whoever touches this area:

- **No Qt 3D anywhere but in history.** `tests/unit/test_no_qt3d_left.py` (§8.10.13) fails on a
  Qt 3D module or wheel name in code, the spec, the workflows, `quality/`, the manifest and the
  locks, and on any document not on its history list.
- **The spike's values are data now.** Each spike module has a production successor (docs/05
  §5.8); what the drift guards compared with is `tests/data/l0_spike_reference.json`. A
  production value that leaves it is a deliberate change: update the file only together with
  the ADR or skill row that records why.
- **`--selftest` is three blocks** — the Agent API server, the A1 checks, and the Qt Quick 3D
  render (with L1.5's baked ground and the selection ring). The render block is what now
  catches #277's class: a missing or mismatched Qt Quick 3D library fails the frame in the real
  artifact, as the Qt 3D import used to.


### 8.29.10 Analyze in 3D — the 2D analysis on the ground, sun path, card v1, growth jump, Cutaway (L2)

Decisions: ADR-063 (and its review addendum). Requirements: FR-3D-ANALYZE-01 … 08.
Lessons: PF-L3D-06, PF-L3D-07, PF-L3D-08.

**The rule: the 2D analysis is the truth, and the 3D view lays it on its ground.** The
engine's shadow maps stay illustrative (ADR-048, criterion 8's scope note). Nothing
of L2 computes a shadow or a sun hour a second time:

```
SunShadowController ──shadows_changed / drape_polygons()──┐
SunHeatmapController ──computed(SunHoursMap) / result() / exposure_changed──┤
LiveSunMap ──enabled_changed / set_enabled / is_current()──┤
SimClock ──instant_changed / date_changed─────────────────┤
                                                          ▼
                      ui/view3d/analysis_controller.py  (engine-free; one per engine)
                        core/scene3d/drape.py      shadow_drape · sun_hours_drape
                        core/scene3d/sun_path.py   day_arc · dome_point · compass_mesh · probe_pin_mesh
                        core/scene3d/xray.py       xray_scene · occluders (pick_oracle.cast_segment)
                                                          │ engine_buffers (the one frame mapping)
                                                          ▼
                      Quick3DHost.set_overlay("shade" | "drape" | "lines") · set_roofs_hidden · set_faded_items
                                                          │
                      Garden.qml: shadeOverlay (multiplies) · drapeOverlay · linesOverlay
                                  (one Model each, for the scene's life)
                                  every part Model: fade → a screen door (screen.frag)
                                  roof parts: cut → a screen door with nothing left; walls: no culling
```

**Modules.**

| Module | Role |
|---|---|
| `core/scene3d/drape.py` | The shadow drape (the overlay's polygons cut at the plan, triangulated; a 5 cm raster for a region the triangulator refuses) and the hours-of-sun drape (one vertex per cell centre plus a clamped edge, the canvas's ramp in linear light, block-averaged beyond 262,144 vertices). Scene frame, 1.5 cm above the ground. |
| `core/scene3d/sun_path.py` | One LOCAL day of the sun per arc (the clock's zone), cut at the horizon, solar noon found and inserted; `dome_point` — the one mapping to the dome; tubes, hour beads, the sun ball; the compass rose (ring, ticks, north arrow, letters from outlines); the probe pin. |
| `core/scene3d/xray.py` | `ROOF_KIND`; the items a segment from the eye to nine points of each selected item's box passes through (box-culled, the pick oracle's triangle test) — a flat item's points lie on its posed footprint (`flat_targets`); roof parts are no occluders (Cutaway cuts them). |
| `core/shade_aggregation.py` | `SunHoursMap` (a shown map as plain data: `minutes_at`, `minutes_through`), and per-sample shade masks kept with every run (packed bits, up to 64 MB). |
| `ui/view3d/analysis_controller.py` | The drape mode, the sun path, the probe, the day sweep, Cutaway — paused while the pane is hidden, failures contained. |
| `ui/view3d/analysis_modes.py` | `DrapeMode`, `JUMP_YEARS` — importable at start-up without an engine module (gate G1). |
| `ui/view3d/growth_jump.py` | +N years on the ONE clock, "Back", and the two pictures of a before/after. |
| `ui/view3d/wipe.py` | The before/after, in the view's place in the pane. |
| `ui/view3d/compass_glyphs.py` | The four translated cardinal letters as outlines from the application font. |

**What each piece holds to.**

- *Overlays* are re-loaded into the ONE geometry of their Model (`ReloadableGeometry`,
  as the selection ring since L1.8): a drape, a sun step or a probe creates and
  destroys no Model and no texture (#531, #532). They are not items: the sink's
  `clear()` leaves them; the controller re-sends them when the pane shows again.
- *The overlays' blends.* The 2D shadows MULTIPLY the frame (the `"shade"` layer,
  `DstColor` / `Zero`, a linear multiplier): a shadow darkens in every mood (PF-L3D-07).
  The hours-of-sun map blends over; a blended custom material keeps the frame's alpha —
  `sourceAlphaBlend: Zero`, `destinationAlphaBlend: One` — or the view's texture lets
  the window's white through (PF-L3D-06). Every overlay but the shade divides its colour
  by the exposure (`overlay.frag`), and the arcs are built in pre-compensated colours
  (`ARC_ENGINE_RGBA`; the legend shows `ARC_RGBA`). Outside the truth view the hours-of-sun
  drape goes further (#808, ADR-063 addendum): it writes the radiance whose picture is its
  legend colour (a fit of the measured filmic curve) and covers 1.25 x its legend alpha, as
  Qt blends it before the tone curve - plain, a sunlit deck under it read lavender.
- *A faded or cut part is a screen door* (`screen.frag`; `foliage_door.frag`,
  `water_door.frag` — copies of the look shaders with the discard): an ordered dither
  discards all but its share of the pixels, so it stays opaque, keeps casting its shadow
  and needs no sorting, and it collapses in the depth pass ambient occlusion reads
  (`#if QSSG_ENABLE_DEPTH_PASS`), which does not run the discard (PF-L3D-08). No part
  blends or hides for X-ray or Cutaway; the look materials stay master's while nothing
  fades.
- *The drape is lifted 1.5 cm* (the tiles and the meadow's frame lie at 0): clear of the
  ground's depth from every distance the orbit camera frames a garden at, and below
  everything that stands on the ground.
- *The sweep's map* is the shown map's own samples taken by their local time of day
  (`SunHoursMap.sample_minutes_of_day`), summed incrementally as the sweep passes them
  — the map samples a UTC civil day; at sunset it is the whole map in every zone.
- *The probe* meets the drape's plane where the view ray through the click does
  (`pick_oracle.perspective_ray`, the camera the view is shown from — the walker's in
  walk mode); it reads `SunHoursMap.minutes_at` and `band_of` — only while the shared
  Hours of Sun says the map is current (`is_current()`; a dated preview of a changed
  plan reads `"updating"`, ADR-056). It needs no frame of
  its own: it rides the click's one pick (`OrbitInput.ground_clicked`).
- *X-ray* runs `XRAY_DELAY_MS` (150) after the camera, the selection or the records
  last changed, over the meshes the sink holds (`Workspace._held_parts`, shared with
  walk mode's world). A faded part is not pickable.
- *The hours-of-sun state has one owner*, `LiveSunMap`: the 3D drape follows its
  `enabled_changed` (off → "Nothing on the Ground", the menu follows) and choosing the
  drape switches it on.
- *The sweep gives the time back on every exit* — the end of the day, a stop, the
  engine going, a date change (a turn later: the clock refuses a write from its own
  notification) — except when the user set a time during it: theirs stays.
- *Growth jump*: the before-picture in `jump`, the after-picture in the first
  `applied` pass whose `Scene3DController.pass_date` is the new date — two frames per
  jump, the only frames besides the click's pick (the frame-taker scan in
  `test_view3d_workspace_widget.py` names both). Any change of the plan date that is not
  the jump's own (the toolbar, the year animation, a tour's date range, `set_sun_clock`)
  ends the way back in `GrowthJump._on_date`, and "Back to <date>" is disabled; a jump
  stops the toolbar's year animation (`Workspace.date_wanted`), as it stops a sweep.
- *The strip's control row wraps* (`workspace._WrapRow`): it asks for its widest
  control, not the sum, so the Analyze button fits beside "Reset 3D View" and "Walk"
  in a 455 px Split pane in every language.

**Testing (§8.10).** The default tier holds the cores (`test_scene3d_drape.py`,
`test_scene3d_sun_path.py`, `test_scene3d_xray.py`, `test_plant_card_facts.py`), the QML
scene without a GPU (`tests/ui/test_view3d_analysis_host.py`) and the workflow with the
REAL 2D analysis beside the workspace and a stand-in engine
(`tests/integration/test_view3d_analysis.py`: each drape is compared with the 2D side's
own polygons and map, byte for byte for the hours of sun). The render tier
(`test_view3d_analysis_render.py`, opt-in) holds what only pixels show: the drape
darkens, row 0 is south, north is up, fades let the ground through, the roof goes.
The frozen `--selftest` draws a drape patch and a lines patch: both overlay shaders are
compiled from the bundle and judged by colour. The Beauty Board renders each shot with
the drapes, the sun path and Cutaway (`scripts/render_beauty_board.py --analysis`).

### 8.29.11 Plant Forge — procedural 3D species models, LODs and phenology (L3, #387, ADR-064)

All 128 sprite recipes (113 species, 15 categories) feed the same resolver and
`Traits3D` table in 2D and 3D. The forge covers 14 forms: the 13 recipe archetypes
(canopy, conifer, palm, mound, hedge, rosette, grass, feathery, allium, head, ground,
flower, climber) plus `cactus`, which a `barrel=True` recipe selects (#1196). It uses
no external model assets. Object sprite colours likewise live in one stdlib-only
material table; the SVG byte-conformance gate preserves them.

**The cactus form (#1196).** The cactus sprite's recipe says `a="rosette"` because
that is how the 2D generator draws its top-down disc; a flag, `barrel=True`, is the
only statement that the plant is a cactus. `traits3d` promotes a barrel recipe to
`Traits3D.archetype = "cactus"`, and `core/plant_forge/cactus.py` builds it: a ribbed
lathe whose 11 ridges come from the recipe's `n_out`, a barrel when the height is at
most 2.1 × the radius, 1.05 × the spread (Golden Barrel), and a column otherwise
(Prickly Pear, Saguaro);
side arms are opposite pairs of equal reach, because a lone arm makes the fit's
bounding box lopsided and the fit's `REACH_MAX` clamp then shrinks the whole plant.
Pale areole discs and spines sit on every crest; the body is green from the ground up
and carries no seasonal part. The 2D sprite and its archetype letter do not change.
The 2D sun model reads the same form: `crown_shadow_shell` casts the body's ellipsoid
(0.85 x the canopy radius, from the ground to the top), not the footprint prism that
PR #1050 removed from tree crowns; the arms are not separately cast. The caster walk
asks for that shell for every plant kind, but keeps it only for a TREE or a cactus:
a catalog cactus is a SHRUB and an assigned one can stay a PERENNIAL, while a canopy,
conifer or palm sprite assigned to a shrub or perennial keeps its footprint prism (a
raised crown there would be a new shell, not the old rule). It never sets `is_tree` for
a cactus: the body reaches the ground, so its cells are not ground under a crown.
Measured at LOD0/1/2: Prickly Pear (500 × 200 cm) 2189/1232/396 triangles, Golden
Barrel (100 × 50 cm) 1155/528/220, Saguaro (1500 × 75 cm) 3223/1936/572; the form is
in `tests/unit/test_plant_forge_cactus.py`.

`lod.py` caps total triangles at 25,000 / 6,000 / 800. A plant keeps LOD0 to
`max(18 m, 1.2 x height)` and LOD1 to `max(45 m, 18 x height)` (`lod_reaches`:
about 114 % / 7.6 % of the viewport at the camera's 40 deg FOV, #1209, #1225), so a
30.5 m palm keeps LOD0 to 36.6 m and LOD1 nominally to 549 m (the view's hold band can
keep it to 603.9 m outbound) while a 1.5 m shrub keeps the 18 m / 45 m floors; for a
centred upright plant at the reference 40 deg view, LOD2 begins only where a tree stands
below 7.6 % of the picture (a narrow-FOV shot can show it larger).
The height is the forge's own (`resolved_plant_height_cm`, including the 4 m estimate
of a record without one), and the rule is a heuristic for a centred, upright plant at
that FOV - a narrow-FOV agent shot or a wide, low canopy can show a plant larger. The
view's own camera holds a finer level 10 % beyond each reach (`select_lod_held`, #808):
it remembers its last choice per plant (`LodSelector.camera_lod`) and is never coarser
than `select_lod`. The memory is the view camera's alone - an agent's eyes (#736) and a
tour's flight take the exact size-aware rule and leave nothing held, so a recording or
an agent's picture never depends on where the view's camera was before it. A date tour
freezes each plant's (shortest, tallest) height over its range (`growth_heights_cm`): the
tallest gives the reach, each eye's height clamped into the midpoint span the closest
point, and the live camera's memory is never written by the flight or its grown dates (the
flight ends only after the restored-date pass) - so growth under fixed eyes cannot swap a
crown mid-recording or leave a finer level in the owner's view. A plant whose
flowers stand on its wood (`Traits3D.flowers_on_wood`: the blossom trees, magnolia,
forsythia) keeps LOD0 to 24 m (`BLOSSOM_LOD0_MAX_DISTANCE_CM`) while it blooms, by a
bloom band (`blossom_reach_held`: taken at bloom 0.15, given up below 0.05, remembered
per plant in `ForgeWorker._blossom_held`) - LOD1 cannot carry its blossom cloud. The
blossom reach is a floor: a large blossom tree's size reach can only lengthen it. A
flight takes the 24 m reach for every such plant, bloom or not, so a date tour under
fixed eyes never swaps a crown mid-flight. Cost: +10-18k triangles per plant in the
18-24 m ring (cherry 24.0k against 5.9k, magnolia 16.1k against 5.9k, forsythia 14.1k
against 3.9k); the spring garden's seven blossom plants, all in the ring at once, +87k.
On the bench plan the held rings hold 0-8 of 61 plants per board camera: at most +51k
triangles on 178k (December camera, if the camera came from inside every ring), +0-17k
on the other cameras. `ForgeCache` holds seeded
meshes at most 256 entries and 64 MiB of array data, keyed by 2 % geometric size
buckets (`cache.QUANT_STEP`); a hit is scaled to the requested height and spread
(`Mesh.scaled`, inverse-transpose normals), so a tree that grows a little every
day keeps one shape for a bucket and a 90 % growing season costs about 65 builds,
not 365 (#973). A climber's support distance is bucketed by the same 2 % of its
quantised radius, so a fence-trained climber is not rebuilt every day. Without a cache
the exact size is built. No disk cache:
a local Python 3.11 run over all 123 recipes at height 420 cm, radius 180 cm,
seed 303 (median of three builds per recipe) measured cold median 3.69 ms,
p90 13.07 ms, maximum 23.01 ms and warm median 0.0012 ms - a hit before #973. A hit
now also scales the bucket mesh (0.107 ms for a 1,324-vertex cherry), still far below
a cold build. These describe synthesis,
not first-frame or presentation latency. The acceptance budget is median 150 ms.

Foliage area follows crown surface area (target 1.6); lower counts receive larger
leaves within the same triangle cap. The foliage tip weight that keeps the 3D hue
within 10° of the sprite is measured per archetype; the canopy's is measured over
its GREEN-leaved sprites only (`GREEN_LEAF_PALETTES`), so a red- or purple-leaved
canopy sprite cannot re-tint every green crown (#969). Structural wood independently
keeps its base at zero and top at the resolved height when seasonal leaves disappear.
Normal fitting uses the same axis scale as positions. A sparse LOD2 crown's four
outermost leaves are turned onto the plan's axes AFTER the fit
(`assemble.pin_foliage_spread`): the fit scales the box to the canopy and pulls
diagonal tips onto `REACH_MAX`, which took some climbers to 0.87-0.89 of their
diameter. Before the fit the larger box would scale every leaf down and cost foliage
coverage. Climber support prefers an explicit trellis parent, then a nearby
fence/wall/pergola/trellis within 50 cm of the canopy edge, then a bamboo tripod.

Flower, fruit/pod and tuber parts have independent seasonal controls. Recorded
harvest windows use `core/calendar_windows.py` and the plan's local frost dates,
including cross-year and leap-day anchors. Illustrative bloom/leaf seasons shift
six months in the southern hemisphere; the recorded frost calendar does not.
Outside the plan's frost-free season only a tender plant's flowers are held back,
because it is planted out after the last frost. A hardy species
(`Traits3D.frost_hardy_bloom`: bulbs, hardy perennials and herbs, shrubs, woody
climbers, fruit trees) flowers by its own bloom months, so crocus and daffodil bloom
before the last frost and asters after the first (#940). Category fallbacks stay
gated. The datum is `"frost_hardy_bloom": true` on the species record itself (#968):
it is not derivable from `frost_tolerance` — a beet is hardy and has no bloom to keep,
a camellia is half-hardy and blooms in winter — so `core/plant_art/traits3d.py` reads
it from `resources/data/plant_species.json` and a sprite with no record is not hardy.
Seasonal state changes update shader/Model values without copying mesh buffers.
Plant existence remains the shared lifetime clock's responsibility (#315).

**Flowers (#940).** `Traits3D.flower` (`FlowerTraits`) says where a plant's flowers
stand and how big they really are: half the recipe radius (a fruit tree's spur cluster
3.5 cm, a magnolia's 8 cm), never scaled by the plant. A crown's flowers - and its
clusters (a lilac's panicles, a rhododendron's trusses, 0.6 of the recipe radius) - are
counted by its surface, like its leaves (`foliage.crown_surface_cm2` times the cover,
`accents.blossom_count`), inside the LOD's triangle budget and at most 0.4 of it
(`accents.FLOWER_BUDGET_SHARE`): a LOD that cannot afford them gets fewer, larger ones
(at most 1.8× at LOD0, 3× at LOD1), anchored on the crown's outer shell
(`accents.crown_flower_anchors`). A tree that flowers before its leaves carries them on
its outer twigs (`accents.wood_flower_anchors`), a shrub that does (forsythia) on its
shell, each on a LOD0 twig from its nearest wood. A flowering bulb (tulip, daffodil,
crocus, iris, lily) is a tuft of strap leaves up to 60 % of its height on its neck (its
wood), with one leafless scape per flower in its flowers part - the flower inside the
fit, so the plant's top is a flower's, and out of bloom the bulb is its leaves; its four
outermost leaves (and an allium's) point along the plan's axes, so the fit's pull onto
`REACH_MAX` keeps its spread. A sunflower's builder puts one head on each stem tip. Every
petal is double-sided with normals bent along it and to the sky, an open petal's back
lit like its front: the plant's `vc` material culls back faces, and before #940 every
petal was wound toward the ground. Bloom opens over the first ten days of its window and
fades over the last (`phenology.BLOOM_RAMP_DAYS`): every vertex of one flower carries
the flower's phase in UV.y (`accents.with_phase`), and while the bloom is below 1
`qml/screen.vert` collapses each flower whose phase is not below it, in every pass, its
shadow too - flowers open one by one and no plant pops in or out of flower on the 1st
(the door hands `COLOR` on, as `built_snow.vert` does, so it draws the principled look's
colours). A deciduous plant that
flowers before or with its leaves (`Traits3D.bloom_leaf_density`: magnolia, forsythia,
peach, plum, cherry) carries only that share of its leaf area from budburst until it has
flowered; its leaves unfold over the last quarter of the bloom window
(`phenology.BLOOM_LEAF_UNFOLD_FROM`), and after it nothing changes. A perennial's recorded
harvest window ripens only inside its curated fruit months. Pinned by
`tests/unit/test_plant_forge_bloom.py`.

**Flowers after #940 (#971, #972, #974).** *What a plant part's uvs carry* is stated once,
`core.scene3d.mesh.UV_CONTRACT` - a leaf's UV.y is its sway phase and the order the season
thins it; a flower's (fruit's) its bloom (ripening) phase; every builder and shader that
writes or reads it names the contract, and `accents.with_phase` raises when a geometry's
vertices do not split into one block per phase (it returned it unphased: every flower
opened on day one). *A tender plant at the frost dates*: its bloom is the lower of its
window's ramp and `phenology._frost_season_ramp` - open over the ten days after the last
frost, fade over the ten before the first, 0 outside the season, across New Year for a
southern plan (a product of the two ramps faded twice as steeply where a window ends at
the frost). *Opening flowers in the wind*: while a part's season opacity is between 0
and 1 and the wind's clock runs it draws through `qml/flower_door.vert` - the one
`plantSway` block, then the phase collapse - instead of `screen.vert`, which the roofs',
water's and built parts' doors share and which has no sway uniforms; a still frame keeps
`screen.vert`, and the warmer compiles the swaying door at load. *Flowers in proportion
to the plant*: `accents.flower_triangle_cap` caps a plant's crown flowers and clusters at
its archetype's share of its own wood and foliage (`FLOWER_SHARE_OF_PLANT`), floored at
640 / 240 triangles (LOD0 / LOD1) and never above 0.4 of the budget (0.55 for a blossom
tree that flowers on its wood, the owner's flower cloud, half of a spur tree's flowers on
the crown's shell with a bark twig each, `CLOUD_SHELL_SHARE`); a crown flower up to 2.5 cm
radius draws wedges at LOD0 too. A crown's wedge flower's petals take the flower's facing
bent out by `WEDGE_DOME_BEND` and overlap (`WEDGE_RING_SHARE` 1.2): one domed disc (an
exact single normal would be replaced by each petal's winding normal in
`_fix_vc_flat_normals`); clusters stand in the crown's top half
(`CLUSTER_CROWN_FROM`) as a panicle, a raceme or a truss (`accents.cluster_form`); a
magnolia's tepals are spoons curled in (`FlowerTraits.tepal`). Measured plant triangles at
LOD0, every plant forged: `tests/integration/test_plant_forge_flower_budget.py`'s table;
values and pictures: `ogp-lush-cinematic` reference 023.

**Dormancy, ripening and distance (#948, #963, #973).** A spring bulb - crocus and
daffodil from February, tulip from March, to early summer - carries its own leaf
window (`Traits3D.leaf_months`, faded over `phenology.BULB_LEAF_RAMP_DAYS` = 14) and
is gone after it: a dormant bulb is not `evergreen`, and at LOD2 its scapes live in
the flowers part, so July shows neither leaves nor bare stalks. Each fruit has its
own phase (`accents.with_phase`, UV.y) and the fruit part's season opacity is the
ripeness progress `(ripeness - 0.55) / 0.45`, so a crop appears fruit by fruit across
its harvest window rather than all at once on its first day. Beyond 45 m LOD2 builds
no individual flowers or fruit; instead `accents.build_far_accents` lays up to 64
single-sided colour patches per family (flower 0.16, fruit 0.10 of the canopy radius)
on the crown's outer shell, coloured from the recipe's own `flowers`/`clusters`/
`puffs`/`umbels`/`fruit` table and clamped inside the plant's height and `REACH_MAX`.
The LOD2 foliage reserves 64 triangles for them only when a far family exists; a
leaf-only canopy keeps the old 16 and its full foliage (birch, willow and Japanese maple
lose 24 leaves otherwise). A far flower leans its normal about 30 degrees to the sky and
its colour is lifted by up to ×1.35 with a hue-preserving peak clamp at 0.9 linear, because
a flat vertical patch on the shade side read mauve at golden hour (34 % of its pixels; the
tilt and lift bring it to 27 %). A bulb's far flower is a small double-sided patch at its
scape tip, capped by its
canopy radius - a bed cue at distance, not a single-plant read. A sunflower's head, placed
by its builder, gets the same far patch on each stem tip; pods and root crowns have no far
cue (their green or underground colour does not read at 45 m), and pods ripen by phase like
fruit. A crown tint was rejected
as a second season channel through the host and QML. Pinned by `tests/unit/test_plant_forge_bloom.py`
(`test_a_far_crown_keeps_its_crop_as_patches`, `test_a_far_crop_takes_the_recipe_s_own_colour`,
`test_the_lod2_far_reserve_is_paid_only_by_a_cropping_canopy`),
`tests/unit/test_phenology.py`
(`test_a_spring_bulb_is_gone_after_early_summer`, `test_every_fruit_carries_its_own_phase`),
`tests/unit/test_plant_forge_l31.py` (the year-growth bucket test),
`tests/unit/test_quick3d_qml.py` (the fruit progress in `Garden.qml`) and on the engine
`tests/integration/test_plant_forge_workspace.py::test_a_far_crop_and_a_dormant_bulb_render`
(driver `plant_forge_far_driver.py`: 704 crop pixels in bloom, 147 at ripeness; a tulip
3,458 -> 54 pixels from April to July).

**Live regrowth without v0 silhouette flashes or playback freezes (#995, #996).**
Before #995, a 500 ms `Scene3DController` regrowth pass called `SceneSync.apply(records)`
with `prepared=None`, which built a v0 `build_silhouette` mesh for every growing plant
on the GUI thread, deleted its forged `PhenologyState` in `ForgeWorker.invalidate()`
(leaving winter trees with stale `leaf_density == 0` as bare conical `_trunk` stumps),
and re-queued all growing plants one future per 10 ms timer tick, starving distant trees.
`Scene3DController` now calls `ForgeWorker.prepare_for_sync(records, build_ids)` before
`SceneSync.apply`: (1) a warm 2 % bucket hit in `ForgeCache` is stretched and handed to
`SceneSync.apply` immediately and recorded in `_sync_forged` so `invalidate()` keeps its
`_applied_state` and does not re-queue it; (2) a cold 2 % bucket miss for an already-forged
plant stretches its last forged parts (`_applied_parts`) to the new height and radius for
the immediate frame while `submit_snapshot` queues the new bucket in the background; and
(3) a newly appearing dated plant entering an already-forged scene is forged directly.
`Workspace` connects `SimClock.date_changed` to `ForgeWorker.scrub_date` so seasonal
uniforms update on every 200 ms date step, and batches up to 16 plants per `_step_forge`
turn. While `SunSimToolbar` playback runs (`animation_toggled`), `Workspace.set_playback_active`
holds `LookController.hold_preset` and defers `_release_engine_caches()`, `LookController`
also resets its sample window during pipeline passes and `ForgeWorker` uploads
(`pause_auto_sample`), `CanvasScene.refresh_timeline` invalidates only plants whose canopy
radius actually changed, `SunShadowController` skips 2D shadow polygon solves in pure
`VIEW3D` mode unless `DrapeMode.SHADOWS` is active, and `GardenPlannerApp` defers heavy 2D
date diagnostic sweeps until playback stops (#996; PF-L3D-38). Measured on
`spring-garden.ogp` over a 6 s year playback in `VIEW3D`: `v0_build_plant` calls `132 -> 0`,
`SunShadowController._recompute` calls `26 (1,143 ms) -> 0`, `releaseResources` calls during
playback `2 (10.1 s) -> 0`, preset `high -> high` (no 4.3-5.5 s shader-recompile stalls),
presented frames `69 -> 242 (~40.3 FPS)`, and maximum `processEvents` turn `6,060.6 ms -> 137.2 ms`.
Pinned by `tests/unit/test_plant_forge_l31.py::TestForgeCache::test_prepare_for_sync_never_downgrades_forged_tree_on_warm_or_cold_growth`
and `tests/integration/test_plant_forge_workspace.py`
(`test_live_regrowth_never_downgrades_forged_tree_to_v0_silhouette`,
`test_toolbar_playback_holds_preset_defers_cache_release_and_skips_hidden_2d_shadows`).

Tests exercise actual workspace scheduling and render flags, asynchronous stale
results, camera-only LOD, recovery invalidation, shader-only seasonal updates,
exact calendar dates, winter wood bounds and sparse tall crowns. They live in
`tests/integration/test_plant_forge.py`, `test_plant_forge_workspace.py`,
`test_plant_forge_calendar.py`, and the `test_plant_forge_l31.py` through
`test_plant_forge_l34.py`, `test_phenology.py`, `test_plant_forge_review.py`,
`test_plant_forge_bloom.py`, `test_plant_art.py` and `test_object_sprite_conformance.py`
unit files.
The production Beauty Board and frozen self-test also exercise forged models.

The 300-plant / 100-support callback budget is **typical per-date wall time**,
not an absolute operating-system scheduling deadline. The render driver places
all plants in view on a grid, warms the three dates and settles frames outside
timing. It takes exactly 15 interleaved observations per date (April, June,
October), once, and gates the worst date median at **16.0 ms**. Every raw sample,
per-date median, combined p95 and maximum, and the actual graphics adapter are
published in the render artifacts. No adaptive retries select a passing round.
A negative control adds 20 ms inside the production uniform hop and must fail
the same budget. Geometry-job and Model/buffer-churn checks are independent.
The mixed-species phenology unit budget remains an additional gate.

**Where the callback's time goes, and the headroom (#598, 2026-11-24).** The driver
now reports every sample split into three stages — the worker's states (Python), the
marshalling of the season sink, and the scene's `setPlantSeasons` (timed around the
host's own call) — and the runner's identity (CPU, logical cores, OS, Python, Qt, graphics
API; the adapter is in Qt's log). On the RTX 4070 the scene's hop was 10.5–11.7 ms of a
12.3–13.4 ms step (900 Models, 600 of them seasonal). Measured inside the engine
(`QQmlExpression` probes): with NO value changing it still cost 7.3 ms — 2.7 to turn a
dict of 300 lists into a JS object, 4.6 reading the Models' properties back through
generic lookups — and a `seasonTint` write re-evaluates every material binding that
reads it (600 writes: 10.2 ms, against 1.2 for a plain number). So now
(`host.season_payload`, `Garden.qml`):

- the states cross as the item ids and ONE native float64 buffer (`SEASON_STRIDE` = 23
  numbers per plant), read through `Float64Array` views: 0.11 ms instead of 2.15;
- the scene visits only the seasonal parts (`seasonalParts`, by item: leaves, grass,
  flowers, fruit, lawn blades) — every other part's season values are defaults
  whatever the state;
- it compares against what it last WROTE, kept as numbers in the index entry, and writes
  only what changed (nothing else writes those properties of an indexed Model;
  `destroyPart` unindexes first). A birth, a reload (#531) and a lawn-blade switch write
  everything once.

Worst date medians, three alternating runs per tree: RTX 4070 13.2–13.8 → **5.9–6.3 ms**
(the scene's hop 2.5–3.9), WARP 14.0–15.3 → **6.8–7.6 ms**; p95 7.6–14.7 ms. CI's
software rasterisers, gated at 25 ms since PR #596 (16.1–21.8 measured there), are asserted
against the 16 ms of this protocol again; the render3d job's first runs on llvmpipe and
Windows are the evidence for that (not measured on the dev box). Reference hardware for the numbers: Intel 64
Family 6 Model 183 (20 logical CPUs), Windows 11, Python 3.11.9, Qt 6.12.0, Direct3D 11.


### 8.29.12 The built world complete — objects, roofs, facades, surfaces, ground detail (L4, #388, ADR-065)

**Objects.** The 24 `OBJECT_KINDS` (furniture, play, utility, structures) are built
from the bevelled pieces of `builders/kit.py` in `builders/palette.py`'s colours, which
mirror the 2D object `MATERIALS` (drift guard in `test_scene3d_builders_palette.py`).
Every object goes through `BuiltBuilder` (top = resolved height by construction) and
stays under `OBJECT_TRIANGLE_BUDGET` (4,000) by construction: repeated members (slats,
staves, bays, lattice cells) are capped, and a hostile 9 km object stays bounded. Every
object kind has a default height in `core/object_height.DEFAULT_HEIGHTS_CM` (since the
owner's second pass, ADR-065, the parasol, fire pit, planter pot, cold frame, rain
barrel, water tap, swing, hammock and pergola too), so every object casts in 2D and 3D
and shows its height in the properties panel. How to add an object: a builder function
in the family module, an entry in its `KINDS`, a `DEFAULT_HEIGHTS_CM` row, a row in
`test_scene3d_l4_objects.py`'s parametrised cases (height, footprint margin,
orientation against the sprite's top edge = local +y).

**Roofs and facades.** `core/roof_style.py` owns the three optional metadata keys
(`roof_style`, `roof_pitch_deg`, `roof_overhang_cm`) and their clamping readers; the
snapshot copies them into the record's params for HOUSE, GARAGE_SHED and TOOL_SHED.
`builders/roofs.py` builds gable, hip (lower envelope of the eave planes, convex
footprints only), shed and flat roofs, each returning the walls' top as a function
so the walls meet the roof. `builders/facade.py` puts windows on every wall that can
hold one and the door on the wall `params["door_wall"]` names, batched into one mesh.
The 2D plan, its ridge line and its sun study read none of this.

**Context params.** `core/scene3d/context.py::with_context` runs once at the end of
`snapshot_records`: it writes a building's door wall (the wall facing the nearest
PATH; a garage's nearest DRIVEWAY first), a lawn's cut-outs (flat items painted above
it and enclosed buildings on it, in the lawn's frame, at most 96, largest first) and
a lawn's blade share (220 / m², ≤ 36,000 per lawn, ≤ 60,000 per plan, water-filled by
area; the roots' jittered grid lies over the lawn's bounding box and is bounded by
construction, `surfaces.MAX_SWARD_GRID` points and `MAX_SWARD_WORK` point-in-ring tests,
so a thin lawn in a huge box gets a sparser sward). All are geometry for `SceneSync`,
and all are `record.BUILD_ONLY_PARAMS`: the
ground bake compares records with `Record.same_ground_geometry`, which ignores them,
so a cut-out that moves rebuilds the lawn's blades without re-baking its tiles. The
lawn's blades are remembered whole (`surfaces.SWARD_CACHE_BYTES`, 64 MB, least recently
used first), so that rebuild only re-masks them: a move of a flat item over the lawn
costs 4.6 / 12.8 / 8.0 ms on bench_small / bench_large / bench_built (median of 15,
2026-10-26; 11.7 / 28.2 / 18.1 ms when every blade was regrown). The sync controller
forgets them with the plan (`clear_lawn_cache`).

**Ground detail.** A part that is relief on painted ground sets
`MeshPart.ground_detail` (and must not cast a shadow: `MeshPart.__post_init__`). It is
drawn, but it never makes its item a solid (`SceneSync.solid_ids`), the pick oracle
and QML (`pickable && !groundDetail`) never pick it, and the info card still says the
item lies on the ground. Paths get stones / planks / kerbs / a gravel edging per
style (gravel and dirt are their textures, painted by the bake — L4 manual pass), terraces and driveways kerbs or deck boards (`surface_pattern` DECKING / WOOD),
ponds water and coping, lawns blades. A surface with a height is a solid as before.
Stepping stones follow the 2D painter's walk (`surfaces.walk_path` =
`PathStylePaint._walk_path`); a stone that would hang past the path's end is slid half
a stone along it, one that cannot be slid onto the footprint is left out.

Gravel edging follows the round painted stroke, including outer bends and
caps, through the canonical `shadow_geometry.polyline_round_outline` helper.
Its bevelled profile is swept inward around every boundary; nominal analytical
caster footprints remain square/butt. Visible curves use 0.01 cm arc tolerance
and preflight/output guards cap the outline at 4096 vertices. Beyond that budget
the accurate ground bake remains without relief. The independent Qt oracle in
`tests/integration/test_gravel_rim_relief.py` checks outer arc/cap coverage and
rejects relief over inner texture or outside the painted stroke; the 0.05 cm
painted-outline bound replaces the old nominal-footprint gravel comparison
(#605, PR #645 owner finding).

**Presets.** Lawn blades are synthesized and uploaded only for High/Ultra.
`LookController.preset_changed` updates `Scene3DController.set_lawn_blades`; its
next snapshot adds/removes the geometry through SceneSync. Offscreen rendering
uses the same admission rule. QML `lawnBlades` also gates visibility. The lawn-only
`lawn.frag` folds normals upward; plant grass keeps its original shader. From Medium up the ground tiles use `ground.frag` (`detailNormals`), which
tilts the normal by the tile texture's own luminance gradient (clamped ±0.35). It
flips `v` itself: a `CustomMaterial`'s `TextureInput` ignores `Texture.flipV`
(measured: the tiles drew mirrored north–south). Scene-wide OIT is not used: it broke
L2's multiply drapes (ADR-065 decision 9).

**A flower meadow (#940, ADR-065 addendum).** A LAWN whose fill pattern is WILDFLOWER is a
meadow in 3D; no other lawn and no other kind changes. The snapshot writes `surface_pattern`
into a LAWN's record for that pattern only, so every other lawn's record, mesh and baseline
stays byte for byte. `surfaces._lawn` grows the lawn's own blade share as taller, looser
blades (`MEADOW_BLADE_CM` 24 before variation, 12–38 cm; a tip at most 7 cm off its root; a
darker foot and a mottle following patches of tall and short grass) and puts a flower head on
one blade in `MEADOW_FLOWER_EVERY` (6) on average: a flat, tilted five-cornered polygon in a
`plant_art.FLOWERS` entry's petal colour with a triangle eye in its centre colour (white,
yellow, lilac, blue, red), each kind growing in drifts. A head has one normal and each of its
triangles one colour: a far head is a sub-pixel sliver, and a centre-to-rim gradient that a
multisampled pixel extrapolated came out as pure red, blue or black pixels (PF-L3D-36). The heads are a second, untinted `grass` part under the blades' name
`lawn_blades`, so `lawnBlades` (High and Ultra only), `lawn.frag` and the grass sway apply with
no QML change; a meadow blade's wind weight grows with its height (at the tip `uv.x² = √(h /
7 cm)`). Relief reaches `MEADOW_TOP_CM` (44 cm) and stays inside the footprint plus 10 cm; the
sward memory keys a meadow apart from a lawn. The flowers do not follow the season (the lawn
has no phenology, #943). Pinned by the meadow cases of `test_scene3d_l4_surfaces.py`,
`tests/integration/test_scene3d_meadow.py` and `tests/perf/test_scene3d_meadow_budget.py`.

**The meadow's grass (#798, ADR-048 addendum "the meadow's grass").** The meadow and the plan's
open ground are no longer one flat colour (73–80 % of the default framing was flat green): ONE
shader, `ground.frag`, draws the baked tiles, the bare plan rectangle and the meadow, so the
plan's edge is the same function on both sides. Where ground is open — all of the meadow, and on
the plan the pixels the bake leaves at alpha 0 — it adds the deviation of the meadow's grass
from the flat colour: the canvas's GRASS texture (`resources/textures/grass.png`, untinted, one
texel a centimetre, laid in world space), uploaded once per host as its linear colour over its
own mean less its 2.56 m mottle (`core/scene3d/meadow.grass_detail`, RGBA16F, so every mip keeps
the mean: PF-L3D-30), sampled as it lies and turned 37° at 1.618×, times a variation of mean 1
(brightness at 3.1, 9 and 41 m, hue at 17 m; `GRASS_VARIATION`). Its mean is `MEADOW_ALBEDO`, so
the far meadow, the fog and the horizon keep their colour. The preset chooses the surface
(`PresetSpec.meadow_surface`: flat, grass, grass with its variation); the truth view is always
flat. Whether the plan's open ground takes the grass is the owner's switch
(`look.OPEN_GROUND_GRASS`, `LookSpec.open_ground_grass`); off, open plan ground keeps the flat
colour and only the meadow is grass. The weather reaches the meadow only through the ground's
one tint and cover (`apply_weather` no longer weathers `meadow_albedo`). Measured by the board's
`--meadow` phase (flat share of the default framing and of the walk camera, the meadow's
texture, far-meadow flicker in an orbit and a low flight, the repeat from 60 m above) and gated
per bundled example in `tests/integration/test_meadow_render.py`. Values: `ogp-lush-cinematic`
reference 017.

**Paths.** A line's stroke is its width on the ground in cm: presets 70–100 cm, PATH
default 80 cm, the properties panel up to `MAX_LINE_WIDTH_CM` (500 cm, suffix "cm");
shapes keep `MAX_STROKE_WIDTH` (20 px). Bench plans older than L4 keep their widths
(`make_bench_plans.LEGACY_PATH_WIDTH_CM`); `bench_built.ogp` holds every L4 kind,
path style and roof style for the board.

**Truth details from the 3D review.** The endless meadow is a frame IN the plan's plane
(`core/scene3d/meadow.py`): a 20 km square around the plan in cells of at most 100 m, the
plan cut out less a 1 mm strip under its edge. Nothing lies under the plan. One quad of two
triangles 1 cm, then 5 cm, under the plan lost the depth test to it: its depth, interpolated
across 2 km, was more than 5 cm off at 55–90 m. The 5 cm step also drew an ambient-occlusion
line along every plan edge. The host loads the frame into one geometry when the plan
rectangle changes, like the selection ring. A keyed meadow is gated in 156 views: an orbit
sweep, and the workspace's own camera on the three bench plans. Path relief treats every
path as open, because its outline is: a
rail runs on its own offset line, chorded outside a bend where the outline squares off,
and a boardwalk's end planks stand half a plank in. A deck's boards are 2.5 cm high
(`DECK_TOP_CM`) and lie on the ground, so furniture standing at z 0 does not sink into
them. `kit.beam` and `kit.rod` lift an end that stands on the ground by what its tilted
end cap dips.
A lawn's cut-outs are one keyhole ring per region, so a loop of path keeps the lawn inside
it. A pond's cut-out is grown by its coping (`POND_CLEARANCE_CM`). An open gravel or dirt
path's cut-out is the rounded stroke the canvas paints (`ROUND_PATH_STYLES`). An object
without a height cuts the lawn only when it covers its footprint at the ground
(`GROUND_COVERING_KINDS`, whatever its height: a cold frame's soil and a fire pit's ash
lie under a blade's 7 cm); a pergola or a parasol stands in the grass.
"Painted above the lawn" is the 2D paint order, read from the record order. That order is
right only after the scene restacks its ground band (`CanvasScene._restack_ground_changes`,
PF-CAN-22). The restack runs on every `stack_changed` and scans the items. It skips the
scan when the command manager's `last_command` says it cannot change a band
(`changes_ground_band = False`, #592). That scan is what keeps the cut-outs right.
Two writes defeat it, and both leave 2D and 3D agreeing on a stale order:
- a height written outside a command: it emits no `stack_changed`, so it stays stale until
  the next command that is not marked `changes_ground_band = False`;
- a command wrongly marked `changes_ground_band = False`.
Either way, a terrace on a lowered lawn stays under the lawn and is not cut out.
Tests that change the height of a ground surface use the Properties panel's own command
(`_set_height` in `tests/integration/test_view3d_sync_controller.py`).

**Bounds from the senior review.** A deck's boards are found before a mesh is built,
with numpy row crossings; beyond `MAX_DECK_BOARDS` (2,000) boards, or `MAX_DECK_ROWS`
(1,000) rows scanned over all its regions, a deck gets a kerb, or its plain solid when
raised (a 402-vertex comb had built 446,364 triangles in 14 s; a sawtooth of 601 regions
narrower than 1 cm, which are now skipped, scanned rows for 2.8 s). A
kerb, skirt or coping is swept along at most `MAX_RELIEF_VERTICES` (4,096) outline
vertices; beyond, the surface keeps its painted ground. An overhang never takes a pitched
roof's lowest edge below `EDGE_FLOOR_SHARE` (half) of the eave floor: the overhang is
shortened and the chosen style and pitch kept (a 60 × 100 cm shed at 60° and 150 cm
reached 91.5 cm into the ground). How the overhang is found:
- Two estimates of how much more overhang holds. One is the chord to a roof that sank.
  The other is a line from the last roof that held: through the two last that held, or
  at first at that roof's own `slope`.
- That slope is the edge's fall per cm of overhang only for a hip, and for a gable square
  to its ridge. A gable with an oblique ridge falls faster at its far corner; the HOUSE
  tool's ridge follows the bounding box, so a house drawn turned has one. A shed's edge
  falls twice as fast until its slope clamp and slower after it. So neither estimate is
  sure to be short.
- A guess is the nearer estimate, 1 % short. After a guess sinks, the next goes at most
  halfway. Only a roof that holds is kept.
- The search stops when even the larger estimate (within the bracket) is under a
  centimetre or 2.5 % of the overhang found, or after `OVERHANG_TRIES` (5) guesses.
- On a straight edge the chord finds the root in one guess: three roofs in all.
- A builder returns no roof on an exact coincidence: a U outline's offset edge on the
  ridge line at 100 cm, or the ridge on the inner edge of an L drawn on a grid at no
  overhang. A guess is 1 % short of its estimate, so it never lands on the long end, and
  the short end is tried at half a centimetre too.
- A gable holds its eaves to 0.75 × (top − ridge cap − slab), lower than the eave floor.
  So a gabled building 18–22 cm tall is too low for the floor even without an overhang,
  and keeps that roof (its edge 0.8–3.7 cm above the ground).
- A style that builds no roof at either end is left to the caller: a hip falls back to
  the gable, otherwise the building is its plain block.

`scripts/measure_roof_overhang.py` measures the search over 20,592 cases (the grid in
its docstring, houses turned with the tool's ridge among them). It reports:
- 0 floor violations, and 0 roofs lost, where "lost" means no roof although some overhang
  in range holds;
- 624 gables at 20 cm that keep the walls' own roof;
- for the 1,581 cases it shortens: median 99.0 % of the longest overhang that holds,
  worst 96.5 %. The 3 under 97 % are the single-slope roof of a 100 × 50 cm shed at 4 m,
  60° and 100 cm, whose slope clamp kinks the edge's fall;
- 1.40 roofs built per case, 7 at most;
- 3 roofs for a 64-corner hip at 700 cm, 60° and 150 cm.

Context params change at most once per `CONTEXT_REBUILD_MIN_MS` during a drag (§8.29,
"A move or a recolour uploads nothing"). A held pass keeps the plan's 60,000 blades:
- The old shares are kept while the lawns' total fits, so a resized lawn leaves the
  others alone. Otherwise no held share is above its new one.
- A record that becomes or stops being a lawn (its blade share appears or goes) is not
  held: a lawn turned into a terrace, given a height, or lowered from one. Any other
  context param is held at its old state, an absent one included: a lawn's cut-outs
  come and go as an item crosses the lawn's box.
- A lawn with a height grows no blades and takes no share.

A document change and a pause end the hold, and a recovery from scratch applies the plan
unheld.

**A smooth span is one caster too (#675/#701).** A centreline sampled densely (a filleted
fence, a hand-drawn curve) is grouped into the same `CORNER_DEG` smooth spans the 3D
builder uses: `fence_transmittance` passes the builder's post count for the span, so a
dense straight line reads the same 0.326 / 0.790 / 0.865 as its two-point version and a
360-point wooden circle 0.21 instead of 0.00. The shadow walk caches each building's
local pitched-roof triangles (64 entries, keyed by the complete geometry), so 150
identical sheds build one roof; the per-owner pyclipper union stays, because removing it
made the global union of unmerged triangle paths slower (3.25 s against 1.48 s).

**Materials (#801, #803, #883, #884, #887, #957, #958, #965; ADR-059 addenda).** A built
part reflects by what it is MADE of: `core/scene3d/materials.SURFACES` names each surface's
roughness, specular amount, optional linear `albedo_scale` (#884, curbing noon red-channel
clipping on tiles/plaster/masonry/wood and keeping `flat_roof` charcoal neutral) and, for roofs
and walls, a detail picture. Every built surface stays at roughness `>= 0.70` so Ultra SSR does
not shimmer (#883). ONE path carries
it: a palette entry names its surface (`builders/palette.py`, `SURFACE_BY_COLOUR`), a tinted
part names its own in its builder (a house's walls `plaster`, a shed's `wood_cladding`, a
garden wall `masonry`, a flat roof `flat_roof`, a ridge cap `roof_cap`, a raised bed frame by
its 2D `FillPattern` such as `corten`/`masonry`/`concrete_wall`/`terracotta`, a fence by its style,
a container by its material, a deck `wood`),
`builders.common.with_surfaces` writes a part's `surface` or — a trampoline is a rubber mat,
a plastic pad and a steel frame — its `surface_runs` (its triangles grouped run by run; it
stays one part for everything that reads parts), the sink creates one Model per run
(`mesh.surface_pieces`) with the surface in its `PartSpec`, and the host writes
`quick3d.materials.surface_look` on the Model. `Garden.qml`'s `vcPart` / `roofPart` hold no
table: every material reads `surfaceRough` / `surfaceSpecular` / `surfaceAlbedo` / `surfaceAlbedoSrgb`,
whose defaults are `DEFAULT_SURFACE` (0.78 / 0.35 / 1.0). Qt switches a principled
material's specular off at 0.01 or less and barely scales a grazing highlight above it
(PF-E3D-32): a dull dark surface is specular 0. The detail picture is the canvas's own
texture (`core.scene3d.surface_detail`: a linear albedo multiplier of mean 1 and height
slopes, PF-L3D-35), one `Texture` per picture per scene, drawn by `built_detail.vert/.frag`:
a roof's tile faces carry uvs in cm — a gable's are the 2D brush's frame (u along the ridge
from its middle, v from the ridge, mirrored as the canvas mirrors it), a hip's faces and a
shed's plane run along their own eave — and a wall's face lays its picture by its own plane in
the item's frame; the detail normal fades with distance, the albedo by its mipmaps (Qt's
`Texture` has no anisotropy). The detail material takes the ground's rain tint and the rain's
roughness / specular shift (`wetRoughShift`, `wetSpecularShift`) and the living garden's
snow (`builtSnow`, the same rule as `built_snow.frag`). The pond's glint is GGX soft-capped in
`water.frag` (`SPECULAR_LIGHT`, `uGlintCap`), while `MAIN()` sets `ROUGHNESS = uSsrRough` (`0.40`)
so Ultra SSR renders soft, realistic water reflections instead of sharp building mirrors (#958). How to add a surface: an entry in `SURFACES`
(§4 of `ogp-lush-cinematic` for its range), the palette entries or the builder that name it,
and — with a picture — a pattern the canvas ships; the drift guard is
`test_scene3d_surfaces.py`, the look gate `test_built_materials_render.py` (judged against the
part's own specular-free frame, PF-L3D-34).

**Tests.** `test_scene3d_l4_objects.py`, `test_scene3d_l4_buildings.py`,
`test_scene3d_l4_surfaces.py` (unit, every builder through `verify_builder` on
hostile input), `tests/integration/test_l4_built_world.py` (panel → undo → snapshot →
context → production registry), the ground-bake and render tiers (the "ground alone"
gates take the relief off: `ground_bake_render_driver._without_relief`) and the
frozen self-test, whose High-preset frame compiles `ground.frag` from the bundle.

### 8.29.13 The living garden — playback, weather, particles, garden lights (L5, #389, ADR-070)

The decisions and the measurements are **ADR-070** (and its #687 addendum); the requirements
FR-3D-LIVE-01 … 09; the test patterns §8.10.16; the lessons PF-L3D-18, PF-L3D-26, PF-L3D-27,
PF-E3D-28 and PF-E3D-29.

| Part | Engine? | What it does |
|---|---|---|
| `core/playback.py` | Qt-free | one step of the day or the year playback (`next_step`): the day wraps onto the same date, the year inside its year |
| `ui/widgets/sun_sim_toolbar.py` | no | Animate's menu (The Day / The Year, Slow / Normal / Fast); writes the clock through its slider and `date_requested` |
| `core/scene3d/weather.py` | Qt-free | `WEATHER_SPECS`, `apply_weather`, `living_look`, `dew_amount`, `mood_of`, `weather_from_wmo`, `todays_weather`; the occlusion under cloud (`AO_*_UNDER_CLOUD`) and the snow on built tops (`BUILT_SNOW_FULL_AT`, #687) |
| `core/scene3d/look.py` | Qt-free | `AtmosphereSpec` (`CLEAR_STILL` is every look of L1–L4), `SkySpec.cloud`, `sky_must_build_now`, `sky_phase` by elevation |
| `core/scene3d/particles.py` | Qt-free | the two buffers (`precipitation_buffers`, `ambient_buffers`), `ambient_emitters` (a leaf in its own crown's colours, #687), `precipitation_volume`, the caps |
| `core/scene3d/lights.py`, `builders/lights.py` | Qt-free | the two light kinds' builders, their bulbs (ONE function each), `lamp_sources`, `nearest_lamps`, `lit_lamps` (the slots' faded lights, #687) |
| `ui/view3d/look_controller.py` | no | `set_weather`, `set_todays_weather`, `set_analysing`, `set_southern` (where the place's noon stands: the dew's fade, the fireflies' midnight), `mood` / `mood_changed`: the look is `living_look` |
| `ui/view3d/workspace_living.py` | no | the Weather button and menu, the life switch, the plants' life from the Plant Forge's phenology, the lamps that light (`aim_lamps`: a picture's own, #687), the forecast |
| `ui/view3d/quick3d/host.py` | **yes** | `set_ambient`, `set_life_enabled`, `set_lamps`, the precipitation's one load, the rain's volume with every `set_camera` |
| `qml/Garden.qml`, `precipitation.*`, `ambient.*`, `built_snow.*` | **yes** | the two particle Models, the lamp pool (`lampSlots` point lights made once), the weather's ground and foliage values, its occlusion (`aoStrengthGain`, `aoDistanceGain`, `aoBias`) and the snow on built tops (`builtSnow`) |

**Truth stays where it was.** A weather is a look: `apply_weather` changes the sky's colours
and energy, the key light's strength, the shadows' darkness and softness, the grade, the fog,
the wind and the atmosphere — never a direction. The pipeline's sun aims the key light as
before (`Quick3DHost._apply_light`); the 2D study, the drapes, the board's truth probes run on
clear looks. A clear look outside the morning equals `look_for`'s but for its `atmosphere`
(pinned field for field). And while an Analyze drape lies on the ground the weather and the
dew PAUSE (`LookController.set_analysing`, told by the workspace on every drape change): a
weather recolours the ground under the alpha-blended drape — snow washed the hours of sun to a
pale lavender, a hue shift of up to 59° — so the frame shows `living_look(sun, preset,
"clear", dew=False)`, the sun's own look, and the Weather button says it is paused. Under
cloud the day keeps NOON's exposure (+0.15 EV), not the low sun's lift: that lift makes up for
a clear key light the cloud has taken away — inherited, an overcast sunset was 98 % as bright
as noon (3D review, round 3).

**The particles are on the wind's clock.** Both particle Models are declared once and fed
through a `ReloadableGeometry` — no weather, date or time creates or destroys a Model. The
vertex shaders compute each particle's place from its seeds and `windTime`, so the L1.4 policy
is theirs: hidden, the clock stops; reduced motion rests it at 0 (a photograph; an idle view
presents no frame — the render tier's gate); compatibility mode never runs it. A particle
whose kind is off this instant (`uButterflies` 0 at night) is moved beyond the far plane by its
vertex shader, so a time-of-day step costs a uniform, not a buffer. A share between 0 and 1 is
a COUNT — the particles whose seed lies above it shrink away — never an opacity: blended
in linear light, a butterfly at 9 % still lifted a dark lawn by 39 luma. Near the camera a
leaf or butterfly shrinks to nothing by its anchor's depth (2.5 → 1.5 m); a quad is never cut
per vertex (some corners beyond the far plane tear it into a sliver). A butterfly (#808) flies
at the flowers it visits, at most `particles.BUTTERFLY_CEILING_CM` (150 cm) above its plant's
soil - the data clamps its emitter, the shader hovers -6..+18 cm about it - and its wing pair
is a forewing and a hindwing cut out of one swept quad (`ambient.frag`); at rest each holds a
pose of its own, and every butterfly frequency is whole cycles per wrap of the wind's clock. Rain and snow wrap inside a
box around the camera's target, world-anchored: the box slides, the drops do not. In the
top-down truth view no particle is drawn.

**Under cloud the occlusion is the weather's (#687).** The sky is the light under cloud, and
what an object hides of it is what grounds it; but Qt's pass reads a camera-facing normal, so
flat ground seen at a slant occludes ITSELF everywhere except beside a nearer object — the
clear values greyed open snow 17 levels under Low and drew a 10-level light rim round every
silhouette. A weather takes its light share (`WeatherSpec.light`) of a stronger, wider pass
WITH a bias of 0.3 of its reach (`AtmosphereSpec.ao_strength_gain`, `ao_distance_gain`,
`ao_bias_cm`: 99 / 70 / 21 cm at a full overcast), and the bias follows the capture's AO scale
at every picture size (PF-L3D-26). Clear, the dew and an Analyze drape keep the spike's 55 / 14
/ 0, so no clear frame changes. The board's `--living` measures it (`living_occlusion`: rim,
self-occlusion, open ground, snow against Low, a box caster's foot per weather) and runs
`--far-plan` and `--edge` under every cloudy weather. What Qt's pass leaves is a ring of
self-occluded far meadow whose distance moves with the picture's size (PF-E3D-28, #831).

**Snow lies on built tops (#687).** While snow lies (`AtmosphereSpec.built_snow`, 1 under the
snow weather: smooth tops lie white where the meadow's 0.75 still shows grass), every `vc` part
and every roof swaps to ONE material, `built_snow.vert/.frag`; snowless, every frame keeps the
principled look. The albedo is the principled look's (the vertex colour through its own vertex
stage — `VAR_COLOR` is not it —, the tint and fill picture through the engine's polynomial);
snow mixes in by `built_snow × smoothstep(0.35, 0.75, NORMAL.y)` with the snowy ground's
roughness and specular. A building's floor (under its roof, shown by Cutaway), glass, water and
an X-ray door stay as they are. The material is in the shader warmer.

**A falling leaf is its crown's colour (#687).** `ambient_emitters` gives each dropping tree's
emitter eight samples of the Forge's leaf colours for its own palette
(`plant_forge.palette_leaf_colors`, outer and upper leaves) times the season's tint
(`foliage_tint_linear`, the crown's `seasonTint`), seeded by the item id: a red Japanese maple drops red
leaves, and no palette literal is left.

**When the ambient buffer is rebuilt.** On the Plant Forge's phenology (`season_sink`: a plan
or date change — at most twice a second during the year playback) and when a pass changed the
garden lights; never for a time of day. Equal emitters are not sent again.

**A string of lights is a line.** Drawn like a fence — a post at least 40 cm apart along
the line (at most 512; shorter where a straight wire would cut a drawn arc by more than
`MAX_CHORD_DEVIATION_CM = 2.5`), the wire hanging between two posts, a bulb every 40 cm along the
wire (at most 120), each kept 6 cm clear of the posts of its span and 8.6 cm clear of
every other post (a line that doubles back can put a foreign post in a bulb's way; a span
shorter than two clearances keeps its middle, where no share can clear both), from
ONE layout, `core/string_lights.layout`: the canvas paints its posts and bulbs from it
(sized by the line's width — the 2D symbol only; the wire and posts go under the bulbs,
and the post's drawn side is capped at 12 cm, so a clamped ball is never buried and a
widened stroke cannot swallow it), the 3D builder builds them, the lamps glow where it
hangs them. A filleted corner is a dense run of 2 cm points; the 40 cm gap is what keeps
it from becoming a wall of overlapping posts (#709). It casts no 2D shadow
(`object_height.casts_2d_shadow`, read by the one caster walk); its 3D model keeps its own
thin shadow (ADR-070's owner addendum).

**The lamp pool.** Six `PointLight`s are made once by the scene (`lampSlots`), each bound to
one slot of `root.lamps`; only filled slots are visible, and only after dusk. Which lamps fill
them follows the camera's target, so a large plan's lights are lit where one looks; each is
weighted `smoothstep(0, 200 cm, d_out − d)` by how much nearer it is than the nearest lamp left
out (`lit_lamps`, #687), so a pool fades in and out as the camera turns instead of switching in
one frame — with no clock, so a recorded tour repeats exactly, and with six lamps or fewer every
weight is 1. A picture from another camera (a tour's frame, an agent's view) is lit by ITS
target's lamps (`aim_lamps`, PF-E3D-29). The foliage and lawn shaders light leaves from a point light as from the sun
(`POINT_LIGHT` with `LIGHT_ATTENUATION`). Falloff and strength: `lampNear` (the constant
fade) 4, `lampFade` 3.5, `lampBrightness` 9.4 at `#ffc98a` — the pool of the first cut's
1 / 3.5 / 7 at 1.5 m with a third of its light within the lantern's first centimetres. The light
stands 3 cm under the lantern or, for a string, under the bulb nearest the bulbs' centroid on
an open line and at the centroid itself inside a closed loop (`builders.lights.lamp_light`,
#705): inside the bulb it lit the ball from within. A bulb's glow is drawn 6 cm towards the
camera, in front of its own ball, as a small
hot centre in a warm halo kept under the tone curve's shoulder; the
lantern has no glass pane — lit by its own lamp at the near-field strength, a pane drew a
cream-white box at night exposure whatever its tint.

**What a weather costs.** Measured on the RTX 4070 (bench_small, 1280 × 720, Medium, the cost of
a finished frame read back, interleaved round by round): the look without L5 7.02 ms, clear
with the garden's life 7.06 ms, snow 7.15 ms, rain 7.28 ms. A new weather builds one sky (as a
sunset does); the precipitation's buffer is loaded once per host.

**In the frozen exe.** `--selftest` renders a second 160 × 120 frame — the self-test scene in
perspective on a rainy night with one garden light — so the particle shaders and the lit
materials' point-light path are compiled from the bundle before every release; the judge needs
the lamp's warm glow (`judge_living_frame`). No sky is built in it (WARP's probe cost).

**Limitations (stated).** Roofs and a bed's soil are not snow-covered (principled parts); the
wind's direction is a look (from the west-south-west), not the forecast's; Today's Weather is
the forecast's daily code, not the hour's.

### 8.29.14 The atmosphere sky and Qt 6.12 (L7, #391, ADR-048 addendum L7)

**Two sky models.** `SkySpec.model` is `painted` (Qt's `ProceduralSkyTextureData`, the sky of
L1–L5, the default) or `atmosphere` (a Qt 6.12 `SkyMaterial`: `qml/AtmosphereSky.qml` and
`atmosphere.frag`, ported from Qt's `skymaterial` example). The setting is
`view3d/sky_model` (Preferences → 3D View → Sky); `LookController` turns a look's sky into an
atmosphere sky only when the model is chosen, the adapter is a GPU and the cloud volume is ready
(`sky_model_shown`), and builds a change of model at once (`look.sky_must_build_now`). The host
(`Quick3DHost.set_sky`) always builds the painted sky (`buildSky`, a fresh texture pair, as
before). Its texture is the light probe under BOTH models. For the atmosphere it then calls
`buildAtmosphere`: ONE `AtmosphereSky` per scene, made at the first call and from then on only
written; a painted sky only switches it off.

**The atmosphere never lights and never builds a cube** (PF-E3D-17). It is `enableIBL: false`,
`skyboxMode: ScreenSpaceHalf`, drawn on screen per frame. Qt 6.12.0's pre-filter of a sky
material's light cube used a freed QRhi resource and killed the process. Qt builds that cube for
image-based light, the Cubemap mode, a reflection probe or a material reading the screen
texture, so none of these may appear while a `SkyMaterial` is in the scene. Qt's screen path
applies no exposure under our post effects, so `atmosphere.frag` applies the skybox shader's
`1 − exp(−c × e)` itself (`skyExposed`, `skyExposure` = `probeExposure`).

**The atmosphere is painted over the painted sky.** Per direction the shader computes the painted
sky (Qt's generator formula, `paintedSky()`) and mixes the atmosphere over it by
`(1 − twilight) × smoothstep(0, 6°, elevation)`: the horizon the fog meets and the night are the
painted sky's in every direction. Its scale is not a constant: `atmosphere_lut.atmosphere_gain`
gives it the painted sky's cosine-weighted light on a horizontal surface at every sun, over the
sky as drawn (through the haze band only its share counts), so its brightness matches the light
the painted probe casts. The gain is redistributed per elevation (#716): the sky-view table's
alpha is the sky's profile (`atmosphere_lut.sky_profile`), which gives every ring of the clear
atmosphere the mean luminance of the painted sky's gradient at that elevation (the painted sky
without its sun — normalising on its ring means spread its disc's glow into a bright ring,
PF-L3D-22) times one glow factor that keeps the light on the ground. The atmosphere keeps its
hue and its structure round the azimuth; through the haze band two skies of the same mean
brightness mix, so the sky never darkens toward the horizon. The weather's cloud is the clouds' cover
(Partly cloudy 0.4: scattered clouds; Overcast and Rain 1.0; Snow 0.85); their light is `ATMOSPHERE_CLOUD_GAIN` × the same gain
(`cloud_light_gain`, calibrated against the painted Overcast at noon), their forward scattering,
silver lining and the sun side of their ambient fade with the cover (a thick deck diffuses, so a
cloudy evening dims as under the painted sky), they lose the sun through civil twilight and take
the look's horizon hue except where the cloud is thin and the deck open (`cloud_hue_share`:
1 − (1 − cover) × (1 − closed), Snow 0.955; with the cover alone a Snow deck read pink under a
sun below 1°). A deck (cloud ≥ 0.5, the overcast mood's
boundary) takes an anchor on top (#719, `deck_anchor`): `ATMOSPHERE_DECK_LEVEL` by how closed it
is and `ATMOSPHERE_DECK_SUNSET` per sun elevation, measured in the frame (PF-L3D-23) so that the
deck 10° up reads the painted sky's luminance there and the painted haze band meets it without a
band at any sun. Partly cloudy takes neither. Custom materials that may run under a `SkyMaterial` keep the
widened probe guard (PF-E3D-15). The app no longer reaches it, because the painted probe is
always set.

**Texture data, not render passes.** A `SkyMaterial` compiles its shader only when every texture
it samples exists (PF-E3D-14): both of its textures are made on the CPU and handed over as
`QQuick3DTextureData` (`quick3d/cloud_volume.py`) — the sky-view table
(`core/scene3d/atmosphere_lut.py`, ~0.1 s a sun, refilled in place) and the 64³ cloud noise
volume (`core/scene3d/cloud_noise.py`, ~1 s once, made on the look controller's worker). Neither
`Texture` is ever re-pointed. The example's `QuadTextureProvider` LUT passes are not used.

**What Qt 6.12 changed elsewhere** (ADR-048 addendum L7's table): the pick honours the cull mode
(PF-E3D-13; the selection witness keeps every face of `materials.TWO_SIDED_KINDS`); the
operating system's reduce-motion preference exists and is honoured (FR-3D-LOOK-04); WebEngine
and QtPdf moved (PF-CI-17); one more deferred-delete round frees a closed window's connections
(PF-TST-36); destroying an earlier sky Texture nulls the current light probe, so the environment
restores its own binding in `onLightProbeChanged` (PF-E3D-16). QTBUG-151940 (known limit 11) is
unchanged.

**How it is tested.** GPU-less: the noise volume against a scalar transcription of the C++
(`test_scene3d_cloud_noise.py`), the tables, the gain's definition and the sun's mapping over 30
positions (`test_scene3d_atmosphere_sky.py`), the QML wiring and lifetime and the cube Qt is never
asked for (`test_quick3d_qml.py`), the painted sky built and lighting under the atmosphere on a real
host (`test_quick3d_host.py`'s `TestSky`), the controller's model switch, worker, software rule and its two fallbacks
to the painted sky — a build the scene refuses, a volume that cannot be made; a shader that
silently never compiles is not caught at run time, only by the self-test —
(`test_view3d_look_controller.py`), and the Preferences → workspace flow end to end
(`tests/integration/test_view3d_atmosphere_sky.py`). On the engine: every board gate on both
models (`test_view3d_looks_render.py`'s `board` fixture is parametrized by sky model), the
atmosphere on ONE live host against a fresh host per sun — the sky-view table refilled in place,
model switches both ways, a top-down round trip, a cloud deck coming and going
(`test_the_atmosphere_on_a_live_host_is_the_fresh_hosts_sky`) —, the weather's gates on both
skies (`test_living_garden_render.py`), where the atmosphere meets the painted horizon on both
skies (`--sky-bands`: `test_the_clear_sky_never_darkens_on_the_way_down_to_the_horizon`,
`test_the_atmospheres_low_band_is_as_bright_as_the_painted_skys`,
`test_the_cloud_deck_meets_the_painted_horizon_without_a_band`; the profile's definition and the
light it keeps in the model: `test_scene3d_atmosphere_sky.py`) and the frozen self-test's point 8
(the atmosphere from the bundle, clear and cloudy).

### 8.29.15 The director's cut — pictures, photo mode, tours and video (L6, #390, ADR-072)

**One way to a picture.** `Quick3DHost.capture(size, shot=None, wind_time_s=None, photo=None)`
renders through `captureView`, a second `View3D` of the same scene in `Garden.qml`, and everything
that wants a picture calls it: Save Photo, a tour's frames, `render_3d_view`. It is legal on a
`LIVE` host only (`lifecycle.py`); `HostStateError` otherwise. Callers go through
`WorkspaceCaptureCoordinator` (`workspace_capture.py`), the only module of the workspace that may
call it. A capture is synchronous and renders a frame that is never presented, so the view does
not move, and it costs what a frame costs: bench_small at 1080p about 20 ms and at 4K about 60 ms
on the RTX 4070; 420 ms and 800 ms on WARP. Its selection ring is off; overlays and Cutaway stay
what the owner has on, and the agent's metadata says which.

**Photo mode** (`3D ▸ Capture ▸ Photo Mode`, or View ▸ Workspace) adds a line of controls to the
pane's notices and turns a click into "focus here". `core/scene3d/photo.py` is the Qt-free truth:
`PhotoSettings` (exposure in stops, vignette, grade, blur, a focused POINT), `NO_PHOTO`, and the
procedural 16-level grades. `quick3d/look.py::photo_properties` maps them to the scene; nothing in
the mapping depends on a picture's size. The blur is the app's own effect, `qml/PhotoBlur.qml` (#743,
ADR-072 addendum "photo mode's own depth of field"), never Qt's `depthOfField*`: a Gaussian whose
sigma is a share of the picture's height (`BLUR_SIGMA_SHARE` 0.006 at the slider's end: 6.5 px at
1080p, 13 px at 4K), so the pane previews what a 4K save holds. It splits what lies behind the sharp
band from what lies in front of it, weights each layer by how far out of focus it is, blurs the
premultiplied layers at sigma and at a third of it, and composes them over the sharp scene: no
in-focus colour bleeds into a blurred neighbour, and a blurred foreground edge is soft against a sharp
background. It is in the effect chain only while the blur is drawn, so blur 0 is the view to the level.
The focused point becomes a depth along the view's axis, because that is what the blur compares. The
slider moves the blur and the width of the sharp band together (`focus_range_cm`: 60 % of the depth at a
faint blur, 3 % at the strongest, never under 60 cm, and never under 8 % of the depth at 25 m growing with
the square of the depth beyond: no tilt-shift scale model at the whole-plan camera). At 40 % the whole
garden lay inside the band and the owner saw no difference between a high and a low blur (manual test).
There is no depth of field without a focused point, so the first blur above 0 focuses what
the camera looks at (a click moves it; while walking, the ground under the view's centre), and a new
plan gives the kept blur its point once the new camera is framed. While the blur is drawn the Ultra
preset's screen-space reflections stand down: with glow on, Qt 6.12's effect chain breaks as soon as two
effects run ahead of its own scene effect, reflections and the blur here (PF-E3D-21, #744,
[QTBUG-152289](https://qt-project.atlassian.net/browse/QTBUG-152289)). The pane is
still a few levels brighter than a save below 1080p: Qt's ambient occlusion is pixel-sized (ADR-072
addendum, open). Grades come through
`Quick3DHost._apply_grade`, one `Texture` per (grade, saturation, contrast), held for the host's
life, and re-chosen when the look's adjustments change.

**A tour** is `TourSpec` → `tour_frames` (`core/camera_path.py`): frames computed from their index.
`TourRecorder` runs them one per event-loop pass: move the clock, wait until `_tour_settled`
(the controller idle, no forge pending, the sky of this moment built), capture, offer to the
writer. `start_tour` stops whoever else plays the clock (`clock_wanted` → the toolbar's Animate),
holds the automatic preset, and restores the owner's date and time afterwards **only if the tour
moved the clock**: a flight preview holds nothing, so a date set while it runs survives it. A year
tour holds the **UTC time of day**, not the wall time (the sun is `SimClock.utc`'s function), and
writes the wall reading derived from each date's offset, so the sun moves evenly through both DST
changes. While it records, `ForgeWorker.fly_path` gives each plant the finest detail the flight asks
for (`path_eyes`), so a frame shows what the view would from there and no plant changes its leaves
in mid-flight; the first frame waits for that, up to
`SETTLE_LIMIT_S × FIRST_FRAME_SETTLE_FACTOR`. A recording is
modal, and so is a preview that moves the clock (a time-lapse): the plan behind it must not take that
date for its own. A preview of a flight (small, in real time, skipping what it is late for) is not
modal. While the clock is held, agent reads report the **owner's** date as `as_of_date` and an
agent-created plant is stamped with it (`AgentHost._agent_plan_date`), not with the frame's.
Esc cancels and leaves the dialog
open; after 10 s it asks first, unless the engine is closing the dialog itself. The window's X
asks the same way and closes once a cancelled or saved recording has stopped; a failure
stays to be read. Closing the app aborts the recording and waits (bounded) for its file to
close, naming the unfinished output if it cannot.
`HostStateError` pauses a tour and it goes on without a gap; a view that is no longer
shown pauses it the same way.

**An orbit** (#807) turns at one speed and loops, or eases (`DroneOrbit.ease`: a raised-cosine
speed over the first and last 15 % of its time) and ends at rest on its first view; it never does
both, or a looped video would stop at its seam. Its tilt is one value in the dialog
(`TourDialog._orbit_pitch`), shown by the tilt control, brought exactly by a saved tour, set from
the view by Use Current View, and kept inside `orbit_pitch_range` (the view's 5-89 degrees, the eye
20 cm or more above the ground). A new orbit tilts `DEFAULT_ORBIT_PITCH_DEG` (18) and lasts
`ORBIT_SECONDS_PER_TURN` (30 s) a turn until the user sets a duration (`default_duration_s`; a
time-lapse keeps 12 s). A moving camera keeps the view's locked shadow map (#734): an eased orbit's
slow ends crawl less than its cruise.

**Where the frames go** (`video_writer.py`, the only module that imports Qt Multimedia, on first
use): `Mp4Writer` writes the first free `<stem>.part[<n>].mp4` and renames it on success, so a
cancelled or failed tour never replaces a good video and a render kept because its target was held
open is never deleted by a later recording; `PngSequenceWriter` writes `frame_000001.png` on two
workers and refuses a folder that holds another tour's frames; `NullWriter` is a preview's.
`best_codec` picks from `CODECS`. The encoder runs at constant quality (`VIDEO_QUALITIES`, Qt's High
or Very High: PF-E3D-30); Qt asks for no profile, so H.264 is Constrained Baseline. Before the part
gets the user's name, a worker thread rewrites it once through `core/mp4_stream.py`: BT.709 limited
range in the `colr` box and every SPS, and the level the samples need (PF-E3D-31). A part it cannot
rewrite is renamed as it is; the log names profile, level, bit rate, quality and colour of every
delivered file.

**The agent's picture.** `capture_blocker()` decides without waiting; `agent_picture` renders with
`photo=NO_PHOTO` and reports what the picture shows. See §8.19.

**A lost device or a full memory is an error, never a picture (#809, ADR-072 addendum).** The
host hears `sceneGraphInvalidated` (Qt tore the scene graph down: the device was lost) and
`sceneGraphError` on a receiver of its own, `_DeviceWatch`, and `capture` delivers exactly that
receiver's queued events before and after its frame — never a nested event loop, never a Qt
message handler (which deadlocks beside a shown window). A reset or a graphics error in between,
an empty readback or an all-black picture (nothing drawn into it; a plain sky is a colour) raises `CaptureIncomplete`
(`quick3d/lifecycle.py`): Save Photo saves nothing and says the photo could miss parts of the
garden, a tour frame fails its recording, an agent gets the `device_lost` sentence. The health
poll counts `HostHealth.graphics_resets` and says once per reset that the device was reset, that
and that a picture of that moment was not saved. It offers no remedy: switching to Plan only
hides the pane and keeps its engine, so it would rebuild nothing (senior review)
(Qt's render loop is meant to rebuild the scene graph on the next frame; not observed, no real
loss could be forced); a device that does not come back reports `sceneGraphError`, and the pane
says 3D is unavailable. Before a photo,
a tour or an agent's picture the memory is looked at first: `Quick3DHost.memory_headroom()` is
the smaller of the graphics card's budget left to the process (DXGI 1.4
`QueryVideoMemoryInfo`; measured on the dev box: 23.3 GB on the RTX 3090 with no device open)
and the system's commit headroom, and a picture is expected to take its measured render
targets (a fixed part and a part per pixel, fitted to the 1080p and 4K measurements, with a
quarter's margin) plus 16 bytes a pixel of readback (`capture_need_bytes`). A 4K photo the memory cannot hold is saved
at the largest fixed size that fits and says so; one that nothing fits, a tour and an agent's
picture are refused before Qt is asked — a readback Qt cannot get memory for ends in an access
violation inside Qt ("Failed to create readback staging texture … 0x8007000e"), which no Python
can catch. The pre-flight is best effort (memory can go between the check and the readback). A
real device loss is not forced in a test (no per-process hook on Direct3D 11; a driver reset
would hit every process on the shared card): the render tier emits Qt's own
`sceneGraphInvalidated` inside a real frame (`test_capture_device_loss_render.py`).

Known limits: a tour needs the view open (an agent's picture does not since #736); a tour's keys
live in the session; a capture has the view's quality preset; a year's time-lapse spent #531's 2 MB per regrowth before the Model reuse of 2026-11-24 (about
13 kB of committed memory per regrown tree since, measured on date playback; the tour is not
re-measured, #1013); the H.264
profile is Constrained Baseline (no Qt API for another); a year tour started within an hour of midnight uses the nearest reading within the
missing hour on the frame's date at a DST change (the dates the dialog names are kept, and the
sun moves by at most that hour).

#### Re-check QTBUG-152289 (#916, TD-041)

Re-test on **every Qt pair version bump** and **every change of
[QTBUG-152289](https://qt-project.atlassian.net/browse/QTBUG-152289)**. The owner's
upstream reporting account watches the ticket. Never attach a minidump or an
unscrubbed log; external evidence uses the standalone reproducer only.

Follow [ADR-048 evidence, "Effect chain with glow"](../09-architecture-decisions/adr-048-evidence/README.md)
(search that page for the title): its recipe uses official Qt binaries and
`qml.exe`, about ten WARP repetitions and each of the `--no-glow`, `--no-ssr`
and `--no-dof` controls. Read process exit codes, including exit-time crashes,
rather than accepting an `ALIVE` line. Record the Qt version and file versions
of `d3d11.dll`, `d3d10warp.dll` and `dxgi.dll`: a Windows update can change the
result without changing Qt. Repeat against the locked PyQt6 bundle before
changing the app's workaround.

When the failure is fixed, remove the `depthOfFieldActive` term from `ssrEnabled`
in the production QML, invert the `ultra_blur` regression gate, and verify that
Ultra has reflections while blur is drawn. Until that evidence exists, keep
the workaround and record the re-test under #744. The dependency-bump entry
points link here; the upstream recipe remains in ADR-048's evidence directory.

### 8.29.16 The night — the plan's own moon, the stars, lit windows (#806, ADR-059 addendum)

**Where the moon comes from.** `core/lunar.lunar_position(lat, lon, utc)` (Meeus ch. 47/48,
stdlib only) is read in ONE place: `SunState.at_place`, which the 3D sync controller's
`_sun` and the Beauty Board use. The moon rides in `SunState.moon` (`MoonState`); a
`SunState` without one (no place) is a moonless night. Never call the ephemeris from a
look, a host or a QML file.

**One frame rule.** The moon's compass bearing reaches the plan frame through
`SunState.moon_direction_scene` — `scene_azimuth` with the sun's own north angle (§8.20);
the star field's celestial axes are turned by the same angle. A moon-specific sign or
mirror is the bug.

**What the look says at night** (`core/scene3d/look.py`): the key is
`FULL_MOON_BRIGHTNESS` × the moon's illuminated fraction × its rise fade (0 at the
horizon, 1 from 5°), coming in with the rig's smoothstep `twilight_mix`; below the horizon
`moon_travel_scene` is None and the host draws no key. The night sky's own light
(`NIGHT_SKY_LIFT`, `MOONLIT_SKY_GAIN`) is a live `probe_exposure` term — never a `SkySpec`
change, which would rebuild the sky texture all night — and the cool floor
`NIGHT_FILL_SKY_SHARE` keeps a new-moon night readable. The disc and the stars are
`LookSpec.night_sky` (`NightSkySpec`), mapped onto `Garden.qml`'s `nightDome` by
`quick3d/look.py` (`moonDirection`, `moonSunDirection`, `moonRadius`, `moonGlow`,
`starGlow`, `starAxisX/Y/Z`, engine frame). The dome reads its view direction as
`world − CAMERA_POSITION`, so a capture view beside the shown one sees the same sky.

**Twilight into a darker night.** The rig mixes into the night by `twilight_mix` (a
smoothstep), the night sky's own light comes in last (`NIGHT_SKY_LATE`), and the twilight
fill has three anchors: this night's light (it carries the moon), the sunset's, and the
spike rig's night (`spike_night_light`), which only the DAY's fill (golden anchor to 0.5°)
is held to — so no frame with the sun up changes when the night does. A weather's anchors
are the same three, weathered (`weather._anchor_lights`).

**How to judge it.** `scripts/render_beauty_board.py --night` renders `NIGHT_CASES` (the
board's quarter, a high and a low full moon, a new moon, a crescent, a waning quarter, north
at 45°, Sydney) and records, per case, the eye-level meadow against the sky, the stars,
the disc's lit share and lit side, and the windows lit and dark; the render tier
`tests/integration/test_view3d_night_render.py` gates them. A board's night is a moon's
night: compare like with like (same date, same place).

**Lit windows.** `core/building_lights.windows_lit(metadata)` is the one reader; the
snapshot writes `params["windows_lit"]` only when it is on (a build-only param: a toggle
rebuilds the building, re-paints no tile). The facade then builds its panes as their own
`glass_lit` part; `glass.frag` adds `uGlowColor × surfaceLit × lampGlow`. The glow follows
the living look's garden-light ramp, so `look_for` alone (no `living_look`) shows dark panes.

**Without a sky texture, and at the horizon.** Where no sky texture lights the view
(compatibility mode, the top-down truth view) `Garden.qml`'s ambient is `fillColor` =
`LookSpec.fill_linear`. `look.floored_fill_linear` adds each look's own night floor
(`night_fill_linear`) to it — in `_rig_look` and in every weathered look, from the weathered
sky — so a WARP night reads mean luma 23 instead of 3.5; by day the floor is zero. The fog
meets the night horizon by its own factor: `fog_of_horizon(twilight)` mixes
`NIGHT_FOG_OF_HORIZON` (0.88) over `FOG_OF_HORIZON` (0.8) by `twilight_mix`, because #806's
brighter night sky left one factor's fog 4.41 luma under it at the render tier's size (2.38
after, under the 3.6 gate; master 2.76). The
overcast shares in `weather_fog` are rescaled so a full deck keeps the fog they were fitted
on. ADR-059 addendum (#806), "The package's 3D review".

### 8.29.17 Polish of the look: the opening view, turf, weather and twilight (#888, #895)

**The opening view.** The first open, "Reset 3D View" and an agent's picture of a plan the
owner has not framed take `camera.opening_pose`: the plan's middle, as close as keeps
`OPENING_PLAN_SHOWN` of its ground in view (the side corners cut; an eye over the plan
stays above its tallest thing). `frame_pose` is the rule of a view that must show
everything — a stored orbit; never use it for a view a person works in (PF-L3D-50). A
new board probe that judges "the default framing" takes `opening_pose`; one that judges
the meadow keeps the wide view.

**Turf.** The meadow, the plan's open ground and a planned lawn are toned by ONE function,
`look.turf_tone_linear` (`TURF_CHROMA` of the chroma around the luminance, linear): in
`ground.frag` by the ground's open share (`uTurfChroma`, 1 in the top-down view), in the
snapshot for a LAWN's fill after the season's tint (`_seasonal_fill`; an undated snapshot,
the bake's canvas parity, keeps the fill). `MEADOW_ALBEDO` / `MEADOW_RGB` stay the grass
picture's mean: a new reader of the meadow's colour tones it the same way or opens a seam
at the plan's edge.

**Built round things and bark.** A lathe whose profile is a curve passes `smooth_deg`
(`primitives.lathe`, `kit.turned`) so its rings do not band; a rim stays hard. A plant's
`wood` part names `materials.BARK_SURFACE`.

**The sky toward a low sun and a closed deck (#895).** `atmosphere.frag`'s haze band narrows
to `ATMOSPHERE_SUNWARD_HAZE_DEG` toward a sun under 6° (its 0° row stays the painted
horizon the fog meets); a closed deck shades patches from its own noise volume around the
volume's channel means (`DECK_NOISE_MEAN`, pinned) — a change to `cloud_noise.py` moves
those means. Both live in the app's `MAIN()`; the example's part keeps its four marked
changes. The board measures them with `--sky-bands` (`inversion` toward the sun,
`structure` 18-28° up).

**The twilight fill's colour (#895).** `look.twilight_fill_colour` (the mean of the sky's top
and horizon) colours the lift; its amount is the model's, in meadow-reflected units, so it
moves light onto warm surfaces (PF-L3D-53). After a change to the fill, its model or a
default camera, run `--dusk` on the bench plan, the family garden and the balcony and read
both cameras. Unlit particles take `weather._particle_light`: the key at
`PARTICLE_KEY_SHARE` (the leaf shader's mean), the sky's top, the fill.

**A weather's occlusion bias** is at least `AO_BIAS_SHARE_OF_REACH` of its reach under any
cloud (PF-L3D-51); the clear look keeps #887's 1.4 cm.

## 8.30 Line appearance snapshots and paint containment (#524, #525, #526, #471)

`core/item_look.py` owns `LineLook`, `capture_line_look`, `apply_line_look`,
`line_look_for_type` and `line_look_for_preset`. Commands capture copied Qt pen,
brush and color values. Restoring a snapshot never reapplies preset defaults;
`adopt_pen` updates the live pen and serialized stroke attributes together.
The callback does not retain a Properties panel. The panel's deferred type refresh
uses a parented timer, so destroying the panel also cancels the refresh.

Both type-change surfaces use the new type's defaults and clear the previous
path/fence preset. Undo restores the prior type, preset and exact stroke. Picking
NONE removes decoration while keeping the current stroke. Selecting the existing
type/preset adds no history entry. Context-menu multi-selection retains one command
per affected line. Existing non-line type changes are unchanged.

`ui/canvas/items/path_style_paint.py::style_paint_reach` owns the conservative
styled reach: `max(1.5, default_miter_limit) * width_cm + 4.0`. The canvas unions
that expansion of the path's control bounds with its existing bounds, then retains
its shadow allowance. The ground baker uses the same reach and its existing pixel
spill. No decorative elements are generated to calculate bounds. Pen and preset
changes notify Qt before mutating the values that determine the bounds. Unselected
items retain DeviceCoordinateCache; selection, hit testing and exports keep their
existing policies.

The integration pins are `test_line_appearance_history.py` (real controls, context
actions, command counts, exact history, full-window dirty state, persistence and
ground output) and `test_styled_line_bounds.py` (all ten painters, preset/narrow/wide
strokes, bends and hairpins, transformed cached views and notification order).
The uncached oracle paints into an independent fixed image, never into the bounds
being tested. Rotated Qt device caches may regenerate; the zero-rotation control
proves actual reuse by counting paint calls.
The dynamic cases populate the cache before width/preset edits, undo/redo and a
move, comparing every frame with a separate uncached view and checking that the
old location clears. Contrast is measured against an empty-scene image: absolute
darkness also counts the dark outside-page background, while a white-background
threshold misses the cream page. One device pixel permits antialiasing alignment;
the fixed-image geometric-containment oracle retains its separate exact bound.

The reproducible mutation replay is `scripts/replay_line_appearance_mutations.py`:
five isolated runtime plugins restore the name-only undo, preset overwrite,
square/bevel pen, old bounds and late geometry notification defects. Each must
cause assertion failures without setup errors; an unmodified full integration
control must pass. Plugins do not rewrite production source. Reports go to
`artifacts/line-mutations/`.

## 8.31 Plan date, visibility and lifetime (US-F4, ADR-062)

The shared SimClock local date is the plan date. One permanent Plan & Sun strip
holds the exact calendar and monthly slider, which preserves the preferred day
(clamping short months). Today resets the date and time to the current instant.
Neither date navigation nor visibility filtering adds history or persists a date.

CanvasScene is the layer/date visibility seam: a plant is visible only when its
layer permits it and planting <= plan date < removal (an absent bound is open).
Construction geometry continues to use its tool toggle. Never force-show an absent
plant when updating layers or rendering an explicitly requested API layer. Hidden
plants remain serialized and listed in the API. Marquee selection checks isVisible.
The popover lists hidden plants by name and date bounds and navigates to a present day.

Lifetime fields use the existing Plant Details controls and one undoable command;
the removal minimum is an explicit nonempty unset label with a Clear button. Signals
are blocked during panel refresh. Hiding an edited plant can synchronously clear its
selection, so the command callback keeps its target independently of the panel.

The date-present set drives companion/spacing/capacity, guild and data diagnostics,
independently of drawing-layer visibility. PDF data pages retain hidden beds and
date-present plants. Solar receivers/casters and rendered overlays additionally
honor layer visibility. Use CanvasScene.is_present for data and isVisible for drawing.
Sprite growth, shadow casters, heatmaps and 3D all use the plan date. So do the GUI's
task surfaces: the Tasks tab's buckets (and its Done/Snooze writes), the planting
calendar's "Today" and dashboard, and a new manual task's default read the plan clock.
`build_plan_state` still accepts an explicit reference day; its wall-clock default is
used only by a caller that supplies none (an agent read passes its own). A live frost
forecast is the exception: its alerts name real calendar days, so they are classified
against `PlanState.weather_today` (the wall day) and are never dropped by the plan-day
window on a GUI surface — a plan standing in 2031 still warns about tomorrow's frost.
The Agent API's `get_tasks` stays window-bounded (it returns only tasks inside the
`from_date`/`to_date` window it reports). Plant task
windows stop at removal;
species aggregation keeps the schedule while any instance remains. Manual/succession
dates and Season Manager file copies retain their existing behavior.

Post-clear timeline notification refreshes New Plan only after the old items are gone.
Hidden-layer discovery executes the existing layer visibility command and marks dirty;
the date navigation itself remains runtime-only. Lifetime refresh derives the age
label from stored metadata, including undo and rejected edits. Calendar selectors
ignore wheel edits; new lifetime dates stay within the SimClock range while existing
legacy dates remain unchanged and readable. Only date changes invalidate all plant
paint caches; a lifetime command updates its own item. Automatic API companion
checks use date-present bed members; task soil warnings use presence on their explicit
reference day, independently of the displayed simulation date.


Plant Details treats the form and profile identity as one presentation. Removing
species metadata through undo or selection refresh clears the header labels,
thumbnail, external links, source tooltip and licence line. Redo repopulates them;
the species-free selected item remains the Create Custom target. Pinned through
the real command-stack refresh by
`tests/integration/test_apply_database_species.py::test_undo_species_assignment_clears_the_whole_profile_and_redo_restores_it`.

### 8.31.1 Permanent controls and live-map/export lifecycle

The date/time editors use native QDateEdit/QTimeEdit subclasses so their styling,
typing and calendar popup remain native. Both delegate stepBy/stepEnabled to one
SunSimToolbar wall-reading path (FR-TIMELINE-06, PR #565): day/month/year arithmetic
carries across calendar boundaries; minute/hour arithmetic uses bounded civil
minutes, never timezone-aware elapsed seconds. The whole target date/time is
mirrored with widget signals blocked before emitting one datetime_changed value.
There is no transient midnight on the old date. Month/year steps preserve the
preferred day; direct calendar choices/typing and day steps establish a new one.
Daily animation and the time-of-day slider retain their selected-day behavior.
See PF-UI-26 and ADR-062's chronological-stepping addendum.

SunSimToolbar is the sole toolbar instance for date/time. Atomic groups wrap rather
than disappear into overflow; date width is derived from font metrics. Slider
lengths compact only when the flow's measured groups need it to fit two rows;
group geometry is refreshed before measuring, including on wider platform fonts.
Each row is measured before placement so all group layouts share the row's height
and centre their controls vertically. Date/time fields use the same themed sizing.
The Today button says Past or Future in its own place while the plan date is
elsewhere, at one width for all three texts (`_TodayButton.sizeHint`, each text
measured as `QToolButton` measures it), so no control after it moves while the date
does. The button stays enabled and sends the current instant to the clock in one
write, including when the plan date is already today (ADR-062 addendum). To keep
the strip within two rows the sliders shrink, but no narrower than 70 px (`_MIN_SLIDER_WIDTH`). Map status consumes space only
while needed: a completed current map shares the calendar's date, an updating map
for that date says Updating, and an older preview retains its actual date. The
hidden-plants menu follows the visible map controls without an empty reserved slot.
Themed renders in both themes and all three locales test alignment as well as fit.
The former PlanTimelineToolbar is
removed. The main window restores bounds and splitter preferences, retaining its
application-defined toolbar rows instead of replaying saved toolbar topology.
A legacy state can otherwise put Plan & Sun beside the drawing tools: measured
at a 1707-pixel window, the strip shrank to 259 pixels and stretched its neighbors
to 137 pixels tall. Startup now retains the dedicated full-width row. The legacy
blob stays untouched; generic UiStateStore callers can still restore layout state.
The restart regression saves a shared row with the strip first or last, then checks
full width, separation and containment across two subsequent launches.
Solar and decorative shadows
are automatic; Hours of Sun and daily animation remain opt-in session state.

Never confuse an enabled map with a finished map: LiveSunMap tracks the requested
snapshot; SunHeatmapController keeps its in-flight snapshot and displayed_snapshot
separate. A retained preview names the displayed date, never the requested date.
Only current measurements may reach diagnostics. A failure remains visible as an
unavailable state; changing document/location/grid discards the preview. Repainting
an overlay does not request more daily work: scheduling compares semantic snapshots.

SunExportGate returns readiness through a Future, so API threads wait outside Qt.
Its GUI modal progress loop continues delivering worker results and cancellation.
The 30-second timeout does not widen the generic main-thread bridge timeout.
Generation/revision/wall-time checks protect exports even when no map is enabled.
No output is written until readiness and identity checks succeed. Animation uses
counted pause leases so concurrent exports cannot resume it prematurely. Print
uses the same readiness boundary and holds its lease until preview closes, validating
the snapshot before each paint. Its legend names the plan date. Cancellation closes
quietly; a changed document/date or failed calculation prevents rendering.


Collection itself is debounced: notifications only mark inputs dirty, withdraw
measurements and compare constant-time document/location/grid identity. The timer
collects one latest snapshot; a matching displayed receiver cache restores results
without a worker for requirement-only edits. is_current and UI reflection never
scan the scene. Export readiness and final validation remain explicit trust boundaries.

API export operations own their pause lease across queued calls. A lock coordinates
abandonment with begin and render admission; late calls refuse and queued cleanup
releases an acquired lease exactly once. Already-started rendering returns its actual
outcome. GUI cancellation wins even if readiness completed in the same event turn.

## 8.32 Panel edit boundaries and position locks (#552, #558–#560)

Plant Details species and instance edits use independent deep snapshots in
`PlantSpeciesEditCommand` / `PlantInstanceEditCommand`. Numeric valueChanged ticks
retain live feedback and merge through the command's merge_from method; the same
widget's editingFinished ends that gesture. Re-entering it starts a new undo step.
Shared custom-library writes are intentionally separate from document undo.
An editable-form signature rejects unchanged input before any online-to-custom
conversion or library write, so focus-only flushes cannot create phantom edits.

CommandManager emits before_history_navigation before selecting an undo/redo entry,
including an initially empty stack. Panels flush staged text there. The completed
history_navigated signal forces an in-place model refresh; that refresh never writes
a command. ProjectManager.before_save and application document dirty guards flush
the same editors, so a Save or Close within the notes debounce captures the input.
Ordinary same-selection updates protect the active editor's text/caret while other
fields refresh. Structural changes retain the existing focus/teardown safeguards.
Focus can be reported as the spinbox or its inner editor; both are interpreted
before save and protected during ordinary refresh. Notes retain numeric cursor
and selection offsets across document replacement.

PositionLockMixin is shared by GardenItemMixin and CurveEditMixin. Object menus use
the same Add/RemoveConstraintCommand actions and existing FIXED state. Scene
dimension refresh derives all badges; loading derives them after restoring the graph.
No panel selection is required. LockBadgeItem is hidden by visual exports.
DimensionLineManager suppresses its older center marker for PositionLockMixin
objects, so paths have exactly one upright badge; construction-only markers remain.

The real-widget regressions in test_plant_package_558_559_560_552_557.py exercise
save-before-debounce, pending Name undo/redo, separate spin gestures, focused
unrelated-field refresh, all menu families, and unselected/tool-created locks.
test_plant_dimensions_records.py covers assignment, exact/estimated records,
rotated width edits, overrides, growth and repeated save/load.

The Plan & Sun bar shows an actionable location prerequisite beside Hours of Sun
when either coordinate is missing, including before solar controls are used.
It opens the existing File → Set Garden Location dialog. Project location changes
and document replacement refresh it immediately; valid zero coordinates count as
configured. The hint replaces the generic map-unavailable label while coordinates
are absent. Saving a location lets an already enabled live map recover through its
existing scheduler. Date navigation remains available without a location.



## 8.33 Offline examples and template authoring (US-F5, ADR-066)

Thirteen examples ship (#940). `family-garden` is the 3D view's showcase (the plan of the Beauty
Board, ADR-066 addendum) and has no hint; the other twelve each show one side of the app and say so
in a hint. `scripts/generate_examples.py [slug ...]` regenerates the named ones, or all; `--check`
compares the shipped plans and sidecars with what the generator makes and writes nothing.

| Where | What it holds |
|---|---|
| `scripts/generate_examples.py` | the command line, ids, tours, the three shipped files per plan |
| `scripts/example_plans/<plan>.py` | one plan: `SLUG`, the sidecar's `META`, `build()`; optional `more_tours(framing)`, `THUMBNAIL`, `IDS` |
| `scripts/example_plans/plan.py` | `Plan`, the builder of a new plan (shapes, buildings, plants, guild, succession, guide, distance, hint) |
| `scripts/example_plans/authoring.py` | the helpers of the first three plans, kept as they were |
| `scripts/example_plans/i18n.py`, `sites.py`, `tours.py`, `thumbnails.py` | the words, the places, the stored tours, the gallery picture |
| `tests/example_specs.py` | what each plan is meant to be, stated a second time by hand |

The sidecar's `order` is the gallery's order (`services/example_library.bundled_examples`), the same
in every language. One thumbnail serves every language: it is rendered at the plan's showcase moment
with the hint layer hidden, so it shows no text.

Welcome's Examples & templates tab and File > New from example share
`TemplateGallery`; File > New from template accepts any `.ogp`. Both call the one
normal document-load path with template-copy semantics. Save opens Save As for the
untitled copy. File > Save as template explains the exact data categories removed
and writes by default under `<app-data>/templates/`; that folder is also listed in
the gallery. Export does not rename or clean the live project. **File > Open of a
bundled example takes the same copy semantics** (#865): `_load_project_file` asks
`core.templates.is_bundled_example` (the trusted sidecar predicate) and passes
`as_template=True`, so `current_file` is None, Save is Save As, autosave cannot land
in the install tree, Recent is untouched, and the report cover carries the sidecar's
name.

To author a bundled example, add a module to `scripts/example_plans/`, register it in the
package's `PLANS`, add its row to `tests/example_specs.py` and to `PROVENANCE.md`, run the
generator in the locked environment and look at the plan in 2D and in 3D.
The shipped `.ogp` and `.meta.json` files are never edited by hand:
`tests/integration/test_example_generation.py` fails when one differs from the
generator's `example_content(slug)`, and when the generator and the table of
`tests/example_specs.py` do not name the same plans. Thumbnails are written by the plain run
and are not compared (they are rendered with the machine's fonts).
Use the ordinary constructors and CreateItemsCommand so bed links and child lists
agree. Parents and children must share a layer for the z-order clamp. Every registered locale
needs sidecar name/description text. These content strings follow the existing
localized-data convention; widget text goes through Qt translation as usual.

Authoring rules (#940), each with what holds it:

| Rule | Why | Held by |
|---|---|---|
| A new plan's item id is made from the item's kind, name and place (`Plan._id`). The first three plans keep ids numbered in the order they appear (`IDS = "serial"`); an item added to one of them gets an id of its own (`OWN_IDS`). | A plant's sprite turn and 3D shape are seeded by its id. Tuning one item must not reshuffle a plan, and the food forest's 122 first items kept their ids when the orchard was added. | `_own_ids` in the generator; `test_example_generation.py` |
| A word at a translated field (`i18n.TRANSLATED`) that is not in the table stops the generation. A word anywhere else is never touched. | The translation fell back to English silently; a registered word could have rewritten a value that only read the same. | `test_a_word_without_a_translation_stops_the_generation` |
| A species is named as the plant gallery names it (`GalleryData`), except the names the first plans already shipped. | A plant in an example reads like the same plant dragged from the gallery. | `i18n.SPECIES_NAMES` |
| The builder refuses a shape and type pair the Properties panel does not offer (`get_valid_types_for_shape`). A lawn, a terrace or a hedge is a polygon; a round table, a planter pot or a water tap is a circle; a string of lights is a polyline. | Nobody could have drawn the other pair. A `HEDGE_SECTION` rectangle is an older form the loader converts to a `HEDGE_POLYGON`, which renumbers its anchors: a constraint on it did not survive the load. | `Plan._add`; `test_the_cottage_garden_is_drawn_to_measure` |
| A distance constraint's length is read off the drawing (`Plan.distance`). | A constraint that disagreed with the drawing would move an item on the user's first edit. | the same test |
| A woody plant's size on the showcase date comes from the growth model, not from the size it is given. Give an established plant a recent planting date and the size it has; give a plant that must be old enough for a harvest its real planting year and check its grown size. | A walnut planted in 2014 as a nursery tree is 20 m wide in 2026; an olive in a tub planted in 2021 was 8 m tall. | the author's eyes; `Plan.done` |
| An example opens without a warning: no plant closer than it is meant to be, no container fuller than it holds, no soil that does not suit. The family garden's 22 true spacing overlaps and the food forest's open guild role are stated in the table with their reason (`ExampleSpec.warnings`). | A plan made to be shown must not open with red rings, and a picture must not hide what a user gets. | `test_an_example_opens_with_the_warnings_its_table_row_names_and_no_other` |
| A row, a grid and a drift state their planting distance, and a plant given a size is kept at that spread: the builder stores it as the plant's own spacing radius where it is less than the species' (`Plan.plant(apart=)`). Orchard trees of the food forest keep the species' radius and stand as far apart as their grown crowns need. A later drift gives way to an earlier one. | The spacing check compares the species' grown spread: a lavender edging, a bamboo screen and a sown row are planted closer on purpose, and a check that reports all of them reports nothing. | the same test |
| Every item of every plan builds in 3D with the production builders. | A type or a fill no builder knows is a hole in the 3D view. | `test_every_item_of_an_example_builds_in_3d` |
| The hint is the plan's only text and lies alone on the top layer `Hints`. | Hide that layer and the plan is ready for a picture. | `test_the_hint_lies_alone_on_the_top_layer_and_is_the_plans_only_text`; `test_hiding_the_hint_layer_leaves_the_plan_ready_for_a_picture` |
| Every plan stores an eased orbit computed from its own bounds and its showcase sun (`tours.Framing`), with every number rounded; a plan may add a time-lapse of the day or the year. | No view is open when a plan is authored, and `--check` compares JSON. A tour's time range uses wall time in the plan's zone, with the computer's zone as fallback. | `test_an_examples_stored_tours_are_there_and_can_be_flown` |
| A plan may give its orbit a pitch of its own (`ORBIT_PITCH_DEG`), a start of its own (`ORBIT_SUN_OFFSET_DEG`) and a nearer distance (`ORBIT_CLOSER`). | At the dialog's 18 degrees a wall or a hedge hides the garden behind it; the allotment starts over its see-through front. Values were set from renders. | `Framing`; `test_an_example_is_first_seen_in_3d_from_where_its_stored_orbit_starts` |
| A hedge longer than 8 m is drawn as runs (`authoring.runs`). | A hedge has one budget of leaves per item, and a long one renders as a painted wall (#954). | the generation gate |
| A plant in a pot stands in a container that is its parent, never on a `PLANTER_POT`. | A planter pot is furniture: the plant sinks into it and the pot looks empty. | 3D review of #940 |
| Bundled examples name an IANA zone and use Central European time on their reference dates. | The time zone in the plan's location determines how the clock displays wall time and how tours interpret their time ranges (#945). | `test_an_example_has_its_place_its_plants_and_its_north` |

Keep the field-classification test aligned with ProjectData. New project fields
must be explicitly kept or stripped; unknown serialized top-level keys are dropped.
The filter is not a free-text anonymizer. Succession dates are retained calendar
dates, so authors state their example year rather than claiming climate adaptation.
See `resources/examples/PROVENANCE.md` and `tests/integration/test_templates_gallery.py`.

**The README's pictures (#564).** `scripts/capture_readme_media.py` takes every picture under
`docs/images/readme/` from the app's own main window on the bundled plans: English interface,
light theme, High quality, a temporary profile. The 3D pane is a native window that
`QWidget.grab()` leaves empty, so the script grabs the window and paints the engine's own frame
of the pane into it. It is run by hand on a machine with a graphics card, after a change to the
look or to a plan; `tests/unit/test_readme_showcase.py` holds that every picture the README
shows exists, has alt text, is written by the script and weighs at most 600 KiB, and that no
picture is left over.

### Showcase state (#795)

An example opens as it is meant to be seen, however late it is on the wall clock.

| Part | Where it lives | Rule |
|---|---|---|
| The moment | sidecar `showcase_date` + `showcase_utc_time`; `core/templates.example_showcase_moment`; `core/showcase_moment.ShowcaseMoment` | `_load_project_file` hands the moment of an example opened as a template to `ShowcaseMoment`, which writes the one `SimClock` (`set_utc_time_on`) as the LAST step of the document change (the clock re-raises a listener's error). The showcase ends, and the clock returns to the reading the user had before the first example, with the next document (New, Open, a recovery) and with a successful Save or Save As of the copy (`_end_showcase_after_save`, also the agent's `save_plan`); the status bar says so. An autosave and "Save as template" leave it running. The moment is never persisted: no setting and no plan key. A plant added to the still unsaved copy is planted on the example's date (the plan-date rule) and keeps it; one added after the save gets the user's date. A camera tour's clock hold is the inner holder: the showcase reads and re-bases it (`InnerClockHold`). |
| Harvest history | generator `_harvest`; `core/templates.EXAMPLE_DEMO_FIELDS` | A few fictional records on ONE plant per species, between that plant's planting date and the reference date, with the canonical `species_key` and the common name the Log Harvest dialog caches. Every record's note says it is fictional. No journal note is linked: an example copy carries no journal. An example copy keeps `location`, `soil_tests` and `harvest_logs`; any other template keeps none of them. |
| Seed inventory | none | The user's own store outside every plan. An example never fills it; the empty Seed Inventory tab says what it is and how to start. |
| Plant picture | `PlantDatabasePanel._show_drawn_thumbnail` | The bundled species have no photo. Plant Details show the plant as the plan draws it (`render_plant_pixmap`: species, then category, then the type's default), also while a provider's photo is still loading. No third-party image ships. |

The showcase stores a UTC time of day on the plan's local reference date. The clock
displays that instant in the plan's zone, with the computer's zone as fallback
(ADR-053 addendum). The first four examples use 11:00 UTC, which is 13:00 at their
locations on their reference dates. Since #940 a plan names the
light it is meant to be seen in (`tests/example_specs.LIGHT`: day, morning, afternoon or
golden hour), and the tests read that light off the sun over the plan's own place at its
moment. No plan opens after sunset: the 2D canvas would show its night overlay
(FR-EXAMPLE-08). The modern garden opens at golden hour and stores dusk as a tour.

Data rules the content tests hold (`tests/unit/test_example_content.py`):

- A path is as wide as a path one walks on (40 cm or more). The showcase's two
  polyline paths are 80 and 50 cm; the bench fixture keeps the 8 and 6 cm its
  pinned numbers were measured with.
- Nothing stands in the showcase's stepping-stone walk but the ground it is laid
  on or through (lawn, terrace, the perennial border): every other object keeps
  5 cm or more from its edge. Widening a path is a reason to look at what stands
  beside it; the generator moves four items of the bench plan (`FAMILY_MOVED_CM`).
- A harvest fits the age of its plant: a tree's first record is three years or
  more after its planting date, a shrub's one year, and a year's total is at most
  7 kg per year since planting.
- A tutorial note has no halo, so its ink suits its ground: light and bold on a
  lawn, dark on the balcony's boards.
- An item is turned with `geometry_apply.apply_rotation`, never a bare
  `setRotation` (PF-CAN-56).
- One English string has one translation per language in the generator's table
  (`text()` asserts it).

End to end: `tests/integration/test_example_plans.py` opens every example through the
gallery's path in a real window and checks its day and its light. It checks each
example's hint layer and stored tours on the loaded scene and project manager, and
one example of each also in the window (§8.10.19).
`tests/integration/test_example_showcase.py` opens the first four
through the same path in a window whose clock was seeded at 22:30. It saves
the copy through File > Save, drops a plant through the canvas's creation path and
reads the planting date back from the file; a test of "nothing of the example is
saved" that only looks for key names cannot fail and was replaced by these.

The gallery tab hides Welcome's large banner. A bounded, scrollable details area
keeps a complete card visible at 600 x 500 with 9/12 pt fonts in every locale;
`tests/ui/test_template_gallery.py` pins the actual item/viewport rectangles.

### Orientation-creation lock regression (PR #649 owner pass)

`tests/integration/test_orientation_constraint_locks.py` drives registered
Parallel/Perpendicular tool gestures with a FIXED endpoint or chain member.
It measures the picked edges' scene-space endpoint vectors rather than their
items' stored angles. The full-window test clicks the toolbar button and
viewport midpoints, then checks one-step undo/redo and saved geometry on reload.
Refusals must retain a pre-existing redo entry as well as graph and geometry.

The same suite also reads the actual dashed connector item. Its endpoints
must match the selected scene-space edge midpoints. Index-only matching is
valid for polygon/polyline edges whose classification changes on vertex edits;
rectangle/ellipse/circle edge types are unique but share index 0.

## 8.34 Shared item context-menu capabilities (bed, lock, arrange, group)

An item's right-click menu is built by the item, but a capability that must
appear on every item type lives in ONE shared seam so a new type cannot miss
it. There are five, all reachable from `GardenItemMixin` (and used directly by
the item classes that do not inherit it):

| Capability | Builder / dispatcher | Contract |
|---|---|---|
| Bed-only actions | `build_bed_context_menu` / `dispatch_bed_action` | §8.14, ADR-017; gated by `is_plant_parent_type` |
| Lock / unlock position | `build_lock_context_menu` / `dispatch_lock_action` | FIXED constraint, FR-EDIT-17 |
| Arrange | `_build_arrange_menu` / `_dispatch_arrange` | `build_arrange_command`, ADR-043 |
| Group / Ungroup | `group_menu.build_group_context_menu` / `GroupMenuActions.dispatch` | FR-EDIT-22 |
| Split along a line | `split_menu.build_split_action` (QAction `triggered`) | §8.35, ADR-075, FR-SPLIT; closed shapes only |

**Group/Ungroup matrix.** The entries are decided from `scene.selectedItems()`
at the moment the menu opens, after normalising the selection: a right-click on
an unselected item replaces the selection with it. Zero or one non-group object
offers nothing; 2+ objects offer **Group**. A selected group offers **Ungroup**
when its members have representable poses. Multiple selections offer the same
actions for their eligible items (FR-EDIT-22). Dispatch
calls the view's `group_selected` / `ungroup_selected` — the same methods as
Ctrl+G / Ctrl+Shift+G — so the menu can never offer a row the shortcut would
refuse. `ungroupable_groups` keeps only eligible top-level groups (`parentItem() is
None`; Qt reports a group child as selected when its parent is, PF-CAN-36);
a multi-group ungroup is one `CompoundCommand` (one
undo step). Every menu normalises the selection first — through
`normalize_context_menu_selection`, except the two construction-item menus, which
already did the same two lines inline. The background image is deliberately NOT
groupable (a backdrop grouped with ground surfaces re-bands it above them). The
13-type matrix and the nested one-level rule are pinned by
`tests/integration/test_group_context_menu.py`.

## 8.35 CAD editing: split along a line and group drill-down (#664, #771, ADR-075)

**Split along a line.** `build_split_action` in
`ui/canvas/items/split_menu.py` is the one context-menu seam for every closed
shape (polygon, rectangle, circle, ellipse). It asks the view's
`split_refusal_reason` before enabling the row and starts
`CanvasView.start_split_shape`, which scopes the gesture to that shape. The CAD
toolbar places the same tool next to Trim/Extend, and `Shift+S` reaches it;
both capture the effective selection when activated. The first canvas click
is the line's first point. `SplitShapeTool` uses the selected items, or freezes the
visible closed shapes when started without a selection. Each `mouse_move` tests them with
`shape_split.segment_crosses_item` before previewing pieces. Only the shapes the
DRAWN SEGMENT passes through are candidates — a shape lying on the line's
infinite extension but not reached by it is left alone, and a segment that only
touches an outline (a snapped corner, an edge, a tangent) is not a crossing. On
the second pick the tool cuts every candidate along the segment's supporting
axis, so a fully crossed shape becomes two halves and a clipped one is cut when
both pieces are large enough to keep. The preview draws the bright segment plus
a faint supporting axis, so the user sees the line that actually cuts. Geometry
is `core/shape_split.split_item_into_local_polygons`: the item's LOCAL path is
cut by the two half-planes, so a rotated source keeps its rotation and
fill-pattern direction. All cuts of one gesture share one undo step: a bare
`SplitShapeCommand` when no membership reconciliation is needed, otherwise a
`CompoundCommand` (several sources, or one planted bed plus its plant re-home).
Pieces are ordinary `PolygonItem`s with the source's layer, type (where valid for a
polygon), look, `fill_transform`, label/area state, metadata and stack rank.
Curves flatten to polygons; a concave shape may produce more than two pieces; a
hole is refused. A bed or other plant parent with a polygonal form is eligible: a
`ReconcileBedMembershipCommand` in the same undo step re-homes every linked
plant to the piece containing its standing point. Refused shapes are skipped (a
success message counts them); when nothing can be split the first refusal reason
is shown instead of a command. The refusal list (a plant itself, tracked UUIDs,
constraints, locked layers, group members, containers) is in `ADR-075`
and `CanvasView.split_refusal_reason`, backed by
`ProjectManager.has_item_references`. The shortcut is `Shift+S`, never `S`:
`S` is the main window's Snap to Grid, and two window shortcuts on one key make
Qt fire neither (PF-UI-36).

*What a piece owes its source beyond a copy.* A house or a greenhouse is split
like any other shape: `SplitShapeCommand` removes the source's linked ridge with
the source and builds every piece its own (`build_copy_ridges`); a source without
a ridge gives pieces without one, and a piece never keeps the source's
`ridge_item_id`. A ridge that is constrained or on a locked layer refuses the
split. A piece whose type had to change goes through
`item_look.adopt_rebuilt_type`, the one entry point for a rebuild's type change
(the corner tools and the loader's raised-bed migration call it too): it keeps
the height the source stood at (`object_height.carry_height_across_type_change`:
a raised bed's 40 cm is a type default the garden-bed piece does not have) and
takes the new type's fill pattern. The split passes `keep_fill` for a source
painted by its own brush, so the user's pattern survives the cut; a sprite's
stored fill was never on screen. A new "rebuild this shape" operation calls
`adopt_rebuilt_type`; copying the type and the look alone loses the height.
Since #828 a piece that is an axis-parallel rectangle in the source's own frame
and comes from a sprite-painted, rectangle-only type (a raised bed; a legacy
live `HEDGE_SECTION`, which a saved plan migrates to `HEDGE_POLYGON`) is rebuilt
as a `RectangleItem` of that type instead, so the 2D frame survives a straight
cut; a diagonal cut keeps this polygon path.

**Esc on the canvas, in one order.** `CanvasView._escape_inner_mode` leaves one
narrower mode per press - a running calibration, vertex editing, a group
drill-down. With none active, `return_to_select_tool` ends the tool: it runs
after the active tool's own `key_press`, and deactivating a tool cancels its
gesture, so a new tool needs no Esc code of its own. A focused inline editor (a
text annotation, a callout, a label) is marked `is_inline_text_editor` and is
handed the key through `super().keyPressEvent` first - the view sees keys before
the scene, so the tool switch would otherwise swallow it - and the tool ends on
that same Esc. The main window's `keyPressEvent` calls `CanvasView.handle_escape`
(the same two steps) for an Esc no focused widget consumed: right after a tool is
picked, or while a drilled-down member is edited, the focus is in a panel or the
search field, and one Esc must not depend on where the focus happens to be. In
fullscreen preview the same order applies wherever the focus is: the first Esc
ends a tool picked there and the next leaves the preview. A tool switch through
`CanvasView.set_active_tool` hides the distance/angle prompt.

**Group drill-down.** Qt routes a group child's selection back to the group, so
there is no Qt-level "selected child" state to switch to. The second click on a
member sets `CanvasView.drill_down_item` instead: the group remains the Qt
selection, the member stays its child (same layer, same saved frame), and
`effective_selection()` is the one list every panel consumes. `drill_down_changed`
notifies them because Qt emits no `selectionChanged`. `GroupItem.paint` draws the
focused member's inner outline only while the group is selected. A body drag is
the view's own gesture (`begin_drill_down_drag`), not Qt's group drag; arrow keys
and the Properties panel convert scene deltas through `_delta_in_parent_frame`.
The member's resize/rotation handles are shown, but their own press never reaches
them inside the selected group, so the view replays the gesture through the
handles' `begin_drag` / `apply_drag` / `end_drag` seam. The member cannot change
layer, be cut or be deleted while focused, and a constrained member or ancestor
refuses movement. Clicking outside the member or pressing `Esc` clears the focus
and restores every grouped ancestor's `ItemIsMovable` flag. The focus depends
on the group staying selected, and Qt unselects a group when a flag is set on
a non-selectable descendant that already existed when its parent joined the
group - a member's handles, created when the user selected it before grouping
(PF-CAN-48). The minimap hides such items by opacity, and any new code that
toggles flags on arbitrary scene items has to make the same exception. Test
drill-down in the running window (`GardenPlannerApp`), past a minimap refresh,
with members that were selected before they were grouped; a bare canvas has no
minimap.
## 8.36 Exports — one picture in every format (#787, #788, #789, #836, ADR-076)

PNG, SVG, the PDF report, the printout and the Agent API render all paint the same
scene. Seven rules keep them the same picture.

| Rule | Where | Pinned by |
|---|---|---|
| The scene is prepared for an export in one way: overlays hidden (`ExportService._hide_overlay_items`), item caches off, constant-pixel-size text given a point size for the output | `services/scene_rendering.py`, `ExportService` | `tests/integration/test_export_overlay_hide.py`, `tests/integration/test_export_text_notes.py` |
| Only text that `draws_at_constant_pixel_size` (`ItemIgnoresTransformations` on the item or an ancestor) is retargeted; a text note or a callout keeps its plan size | `scene_rendering.retarget_constant_size_text` | `tests/integration/test_export_text_notes.py` |
| The painter the scene is rendered with carries the true output scale in its world transform — a 300-dpi `QImage` for PNG and for the report's plan pages, 1/300-inch units for SVG, the printer's resolution for print | `ExportService.export_to_png`, `pdf_report_service._scene_to_image`, `svg_export.record_scene`, `GardenPrintManager` | `tests/integration/test_pdf_report_pages.py` |
| The SVG is recorded and replayed, never painted into `QSvgGenerator` directly | `services/svg_export.py` (PF-CAN-53) | `tests/integration/test_svg_export_fidelity.py` |
| Nothing is painted outside its frame: a `paint()` clips with `IntersectClip`, a print tile is an explicit clip, a report picture is its frame | PF-CAN-54 | `tests/integration/test_pdf_report_pages.py` |
| Plan content that is drawn at a constant pixel size by hand (the succession badge) is sized by its font alone, joins the retargeted text through `font()` / `setFont()`, and draws its text with a font sized in pixels | `scene_rendering.retarget_constant_size_text`, `ui/canvas/layout_font.py` (PF-CAN-59) | `tests/integration/test_succession_badge_export.py` |
| A section of the report is cut into its pages by `plan_pages`; no renderer opens a page or stops at the foot of one | `pdf_report_service._section_pages`, `_notes_pages` | `tests/integration/test_export_followups.py` |

**How to test an export.** Measure the rendered output, not the calls: rasterise it and
compare ink. A PDF is rasterised with `QPdfDocument`; an SVG with `QSvgRenderer`, which
is **not a browser** — it ignores `clip-path` and sets large text up to 6 % wide — so
assert a remaining `<clipPath>` and a font size on the file's structure, and check a
browser by hand (`scripts/svg_preview.py`, or headless Edge) when the SVG writer
changes. A texture is resampled differently by every rasteriser: compare block averages
(4 x 4 pixels), not single pixels. Find ink by a colour nothing else has, and take the
extent of an area from lines that are at least a fifth set — a footer's grey text and
hairline rule have a shadow's grey in their antialiasing.

**The report's pages.** `PdfReportService.plan_pages(scene, options, page_rect)` lists
every page as `(type, data)`; `render_page` paints one. A test renders a page into a
`QImage` of one pixel per point and reads it. Bed-detail frames come from `_bed_frame`
(padding, 150 cm minimum extent, minimum aspect, moved into the plan) and `_bed_groups`
(small beds whose frames touch share a page). The plant list names a plant as the plant
panels do: its own name, else `ui.plant_traits.species_display_name`.

**Every list of the report is paged the same way (#836).** The plant list, the Harvest
Summary and the legend are rows cut by `_section_pages(rows, per_page)`; the two tables
are painted by one `_render_table_page`. The Garden Notes are lines of unequal height,
laid out and cut by `_notes_pages`. Each page is one entry of `plan_pages`, so the
page count, the progress callback, the "page 2 of 3" in the title and whatever
`generate` adds to every page (the plan-date stamp) agree. A new section follows the
same shape: rows or lines first, pages second, paint last. Text that is measured before
a painter exists is measured with `_page_metrics`: the page is laid out at 72 units per
inch, and `QFontMetricsF(font)` answers for the screen's 96, a third wider (the notes
wrapped at three quarters of the page). The rasterised PDF is what a test of a section
reads; a page painted into a `QImage` sets the same fonts a third larger.

**The shopping list is a table of the report too (#870).** `export_shopping_list_to_pdf`
uses the same `_section_pages` / `_render_table_page` pair; its grand total is the
footer of the last page, in the row space the paginator reserves. There is no second
pagination loop.

**A printout's grid and page order (#868, #871).** The Grid checkbox draws the canvas
grid in the page's own transform at the canvas's spacing, with a stated 0.15 mm pen
(a cosmetic pixel at 1200 dpi is a hairline nobody sees). Fixed-scale pages run **top
row first**; a plan height that is not a whole number of tiles leaves the short row at
the **bottom of the plan**, drawn at the **top of the last sheet** with blank paper
below it, never first.

**The report's Type column and legend samples (#869, #864).** The plant list's Type is
the species' `cycle` through `core.plant_cycle_label`, not the canvas object type
(every gallery plant is `ObjectType.PERENNIAL`). A plant's legend sample includes the
sprite's 15 % overhang (`_LEGEND_SPRITE_OVERHANG`, pinned to
`CircleItem._PLANT_FILL_SCALE`) and is 9 mm wide.

**The succession badge is plan content (#836).** It names the crops that follow in a
bed, so it is in every picture of the plan, unlike the diagnostic decorations of
§8.9.16. Its text has the object labels' size in an export. On the canvas it keeps
its 7 pt, is painted in the label pass (§8.9.15) and is left out where it would not lie
inside its bed or would cover more than a quarter of it (`label_layout.badge_has_room`).

**A printout's page.** `print_dialog.default_page_layout()` is A4 landscape with
`PRINT_MARGIN_MM` (10 mm) on every side, stated in millimetres. A `QPageLayout` built
without a unit is in points: the 10 that stood there was 3.5 mm, less than most desktop
printers print to. `tile_grid` counts the sheets of a fixed scale for the printout and
for the Print Options dialog, which counts with the legend's height when the legend is
on. A fitted printout states the scale it was fitted at (`_paper_cm_per_plan_cm`), by
its width or by its height (PF-CAN-55).

**A text note has two sizes (#836).** `TextItem.font_size` is the number in the plan
file: the font's point size divided by 28.35, rounded to a whole point. It is not a
length on the plan and its meaning is frozen. `TextItem.em_height_cm` is the note's
size on the plan: a scene item's points are laid out at 96 pixels per inch, and a pixel
of the item is a plan centimetre, so a stored 1.0 is a 28 pt font with an em of 37 cm
(capital letters 27 cm). The Properties panel shows and takes `em_height_cm` and
converts with `font_size_for_em_height`; showing a note writes nothing, and retyping the
shown size keeps the font. Fonts come in whole points (1.33 cm apart), so the field
shows the size the note has after an edit. `ui/canvas/layout_font.py` holds the
arithmetic. The 96 is the screen's logical resolution (`layout_dpi`): on a system that
reports another value a stored size is drawn at another height, as it always was.

## 8.37 Canvas raster caches and repaint cost (#784, #785)

What the plan canvas keeps between paints, what bounds it, and what a frame costs.

**What was measured where.** The two tables below are ONE plan, ONE window and
ONE display: the bundled family-garden example (101 visible items) in a
1453 × 898 viewport at a device pixel ratio of 1 (fit is 56 %), spacing rings
on, sun overlay on / off — medians of the real application on a machine that
was rendering other things, each pair measured in one session, so read the
ratios. "Before" is the same branch without #784 / #785. A cost that grows with
the number of objects or with the viewport's device pixels does not show on
that plan and window. The review of the branch measured both; what it found and
what was done about it is under **"A large plan, a large viewport"** below. Not
measured anywhere: a real high-density display (the ratio 1.5 below is
`QT_SCALE_FACTOR` on the offscreen platform), and the frozen executable.

| At zoom | Repaint, before → after | 40-px pan step | ×1.1 zoom step |
|---|---|---|---|
| 56 % (fit) | 85 / 27 → 5.2 / 4.9 ms | 94 / 30 → 5.1 / 8.5 ms | 93 / 26 → 32 / 25 ms |
| 112 % | 94 / 33 → 4.2 / 3.8 ms | 97 / 32 → 16 / 6.2 ms | 90 / 30 → 32 / 31 ms |
| 224 % | 40 / 17 → 3.1 / 3.1 ms | 63 / 20 → 16 / 15 ms | 52 / 21 → 37 / 16 ms |
| 447 % | 19 / 9.1 → 2.9 / 2.6 ms | 17 / 9.0 → 14 / 9.2 ms | 18 / 11 → 17 / 9.2 ms |
| 1006 % | 14 / 8.2 → 2.9 / 2.7 ms | 14 / 10 → 14 / 10 ms | 21 / 8.8 → 15 / 8.5 ms |

| Interaction | Before | After | Why |
|---|---|---|---|
| Repaint at fit, overlay on / off | 106 / 44 ms (2.7×) | 10.6 / 9.5 ms (1.1×) | the overlay and the items are blits |
| The same, spacing rings off | 90 / 7.3 ms (12×) | 6.9 / 7.3 ms (1.0×) | |
| 60-step zoom sweep, fit → 17 × fit → fit | 2.9–3.8 s | 1.7–2.3 s | the overlay shows its last picture until the zoom settles |
| Timeline scrub step at fit | 100–106 ms | 82–84 ms | unchanged within the noise: one rasterisation per solve is the floor |
| Pan gesture at twice fit, 40 steps at 33 Hz, event loop running | 114 ms a step | 21 ms a step | the minimap no longer renders, and drops every item cache, on a pan |
| Zoom gesture from twice fit, the same | 106 ms a step | 50 ms a step | |

**What is kept, each with a stated bound:**

| Kept | Holds | Bound |
|---|---|---|
| `QPixmapCache` (Qt's, process-wide) | every `DeviceCoordinateCache` item's device picture, the sun overlay's among them | 256 MB — `ui/canvas/item_cache.ITEM_CACHE_BUDGET_KB`, set by `CanvasScene` |
| `core.sprite_raster.SPRITE_CACHE` | plant and object sprites per raster level | 32 bytes for each device pixel of the largest viewport painted, never under 64 MB, never over 256 MB (`sprite_cache_budget`); 4096 entries, 1024 × 1024 px (4 MB) an entry |
| `core.fill_patterns._level_tiles` | tinted detail tiles per (pattern, colour) | 48 MB, 1 MB an entry |
| `SunShadowOverlayItem._picture` | the overlay's last rasterisation, or a reduced picture of it | 2048 px a side, 16 MB |
| `CanvasView._grid_layer` (`sprite_raster.KeptLayer`) | the grid with every standing object cut out of it (§8.9.17) | 4 bytes for each device pixel of the plan in the viewport, with a pan's margin (256 px a side); never over 64 MB (`MAX_LAYER_PIXELS`); dropped with the grid |
| `CanvasScene.standing_covers()` | one path per standing object, plan coordinates (the grid's cut-out, §8.9.17) | grows with the plan: about 0.5 MB for 853 objects; no outline above the paint bound of #472 |
| `plan_labels.LabelPass` | each viewport's label layout (§8.9.15) | one entry per label shown: about 0.1 MB for 170 labels; an entry goes with its viewport |
| `render_plant_pixmap`'s and `render_furniture_pixmap`'s own caches | list icons and thumbnails (chrome, not the canvas) | 32 MB and 64 MB |

**The ceilings summed, and what a session uses.** The bounds above are stated
one by one; together they are 256 (item caches) + 256 (sprites) + 48 (tiles) +
16 (overlay) + 64 (grid layer) + 96 (list icons) = **736 MB**, each constant
read from the code for this sum (second review of the 2D branch; before it the
sum was 672 MB plus a transient grid layer per paint). Every one is a ceiling,
not an allocation, and the two largest follow the viewport. What is actually
held, measured in the real application window on the family-garden example
(101 visible items), offscreen platform, ratio 1, grid and sun overlay on:

| | 1920 × 1080 window (viewport 1453 × 913, fit 57 %) | 3840 × 2000 window (viewport 3373 × 1833, fit 114 %) |
|---|---|---|
| At fit: item caches (estimate) / sprites / tiles / overlay / grid layer | 17.4 / 5.4 / 0 / 4.9 / 4.1 MB = **32 MB** | 71.4 / 27.1 / 11.0 / 10.7 / 17.9 MB = **138 MB** |
| After two zoom sweeps fit → 8 × fit → fit and pans, at twice fit | 21.0 / 59.6 / 8.0 / 4.9 / 4.1 MB = **98 MB** | 103.9 / 89.2 / 11.0 / 10.7 / 19.1 MB = **234 MB** |
| After File → New (the plan closed) | 12 MB (tiles 8.0, the empty plan's grid layer 4.2) | 31 MB (tiles 11.0, grid layer 19.8) |
| The sprite cache's bound at that viewport | 64 MB | 191 MB |
| Working set of the process: start / empty window / at fit / after the sweeps / after New | 86 / 148 / 270 / 556 / 449 MB | 86 / 169 / 410 / 686 / 410 MB |

The item-cache figure is an estimate (the visible cached items' device
rectangles, 4 bytes a pixel): Qt has no accessor for what `QPixmapCache`
holds. The list-icon caches were empty in this session (no plant panel was
opened). So a typical session on a plan of a hundred objects keeps 30 to 100 MB
for the canvas at 1920 × 1080 and 140 to 240 MB at 4K; the 736 MB are reached
only by a plan of many hundreds of sprites, zoomed through every level in a 4K
viewport, with the plant and object panels browsed.

**A closed plan's sprites go with it.** `CanvasScene.clear()` — the one
teardown New, Open and New from example go through — clears the sprite cache
(`clear_sprite_cache()`, which had no caller until the second review: 60 and
89 MB stayed in the two sessions above until the next plan's sprites pushed
them out). Qt drops the item caches with the items; the tiles are per pattern
and colour, not per plan, and stay.

**The next zoom level is made between frames, and a species' turn is not part of
its key (#845).** `paint_plant` lays a cached bitmap down turned
(`rotate_degrees`) instead of baking the turn into the pixmap, so the key is the
species file and the level: six plants of one species at six stable angles share
one entry. The canvas brackets its paint with `sprite_raster.begin_sprite_prefetch`
/ `end_sprite_prefetch`; the bracket queues the same sprites one level finer, and
`CanvasView`'s single-shot timer drains about twelve a tick without forcing a
repaint. An entry is skipped when it would not fit `SPRITE_CACHE`'s budget or its
entry count, so the frame
on screen is never evicted to make room for the next one. Measured on the
family-garden example (1453×898 viewport, RTX 4070, offscreen): after the idle
tick a 100→200 % cross rasterised 1 sprite (52 ms for the whole frame) and
200→400 % rasterised none (17 ms); the 600-plant sharpness fixture's cache fell
from >64 MB to 2.5 MB because its three species now share pixmaps. The
`bytes_used` figure in the table above is a ceiling, not what a plan of a few
species uses.

The covers, the layouts and the grid layer are not caches of pixels that were
painted before. They are what a paint needs of the WHOLE scene, kept until
**`CanvasScene.paint_revision`** moves — the rule of this section, and the sun
overlay's since US-E3: **scene-wide state is taken again at most once per
paint revision, never once per paint.** It is taken lazily: the first paint
after the revision moved collects the covers, lays the labels out and makes
the grid layer, including on a partial paint (#878); every later
paint and pan reads what is kept, and so does a zoom for the covers (the
labels and the grid layer are in device pixels and are taken again for a new
zoom). (The text here used to say "never inside a paint", which the code never
did.)

The revision moves where something those answers are taken from changes, and
each of those places says so itself: every plan change (`plan_changed`), a
selection change, an item of the plan added or removed, `clear`, a label or
badge that says it changed (§8.9.15), the plan date (`refresh_timeline`: a
plant that is not planted yet does not stand on the plan, and that is no plan
change) and what an object is (the `object_type` setter). A repaint, a pan and
a zoom do not move it. **Neither does Qt's `changed`**, which moved it until
the second review: that signal says "a rectangle of the scene must be
repainted" and cannot tell an edit from a tool's preview, a hover or the sun's
shadow moving. An overlay item — one without a stacking rank
(`core.stacking.supports_stacking`): a rubber band, a shape being drawn, a
snap mark, a handle, a dimension line — is no part of either answer, and
adding or removing one does not move the revision. What the signal used to
catch besides was measured before it was let go: a copy of the tree compared,
at every `changed`, what was kept with a fresh answer, over 4,331 canvas tests
of `tests/integration` and `tests/ui`, with the covers kept for every scene.
The signal was the only notice in three tests: the plan date and a bare write
to `object_type` (both chokepoints now), and a test oracle that writes a
line's pen with no command (a product path only through a command, which
announces). A writer that goes round all of them calls
`CanvasScene.note_paint_changed()`; one that does not leaves a stale cut-out
or label until the next announced change — a wrong picture, never wrong data.
PF-CAN-60.

**Qt's item cache lives in `QPixmapCache`, and its default limit is 10 MB**
(PF-CAN-49). #430 made every unselected item `DeviceCoordinateCache`; one lawn
covering this viewport is 5.2 MB and the plan's 101 visible items need 17 MB. Past
the limit Qt evicts, an evicted item is painted again on the next frame, and
the cache thrashes: the 27–44 ms of "repaint with the overlay off" above is what
a hundred *paints* cost, and the 40 ms the survey attributed to the spacing rings
was this too (with room in the cache, rings on and off read 11 and 7 ms). A
picture larger than the whole limit — the lawn on a 4K display is 33 MB — was
never kept at all. `CanvasScene.__init__` calls `ensure_item_cache_budget()`,
which raises the limit to 256 MB (never lowers it). That is a ceiling: the cache
holds what the visible items need (17 MB here, about 110 MB at 4K) and evicts
beyond it.

**The sun-shadow overlay is rasterised once per solve and zoom.** When this
section was measured (#784) its paint was four antialiased wide strokes of the
whole shadow outline, clipped to the area outside the shadow, then the core:
60–130 ms on this plan at fit, 95 % of it the strokes, and almost all of that
Qt's antialiased rasterisation (the stroker took 0.5 ms; the same strokes without
antialiasing 3–5 ms). #784 did not make it cheaper — it made it rarer, as the
list below says, and the numbers in that list are of the strokes. Since #793 the
soft edge is a blurred field (§8.9.18), which is a different cost. Measured on
this plan, the exact paint into 1149 × 821 device pixels, strokes → field, two
alternating rounds: 48 → 17 ms at fit (47 %), 25 → 17 ms at 100 %, 14 → 14 ms
at 200 %, 3.3 → 10 ms at 400 %, 3.4 → 3.7 ms at 1000 %; a 300-dpi A4 picture
196–242 → 165–175 ms. Cheaper where it was dear and dearer where it was cheap:
zoomed in, the strokes covered little, and the field still has the viewport's
lattice to sum. A scrub step at fit should therefore be lighter than the
"60–130 ms" of the list below; that was not measured again in the application.

- `SunShadowOverlayItem` is `DeviceCoordinateCache`: a repaint, a pan and another
  item's update blit its picture (0.3–0.6 ms). Against the direct paint the
  cached picture differs by the rounding of premultiplied alpha, 3 levels at
  most (`TestPixelsUnchanged`: three zooms, two sun positions); an export, a
  print and the Agent API render disable item caches first and get
  the direct paint, bit for bit.
- A **zoom** invalidates a device cache at every wheel step. While steps keep
  coming the overlay paints the picture of its last rasterisation, scaled, and
  asks its controller's 120-ms single-shot timer for `settle()`; then it is
  rasterised for the new zoom, once (`TestZoomGesture`). The kept picture is
  at most 2048 px a side (16 MB: that bound is unchanged) and stands in only
  while it is enlarged at most 4 times — past that it is a blur and the
  rasterisation is cheap, because little of the shadow is in view (the
  overlay's share of a zoom step: 60–130 ms at fit, 25–45 ms at 4 × fit,
  6–13 ms at 8 × fit); a new solve is never shown with an old picture (a scrub
  rasterises at once); an overlay without a controller never defers.
- An overlay **larger than 2048 px** that the device holds whole is painted
  directly, exact, and keeps a picture of itself *reduced* to 2048 px
  (`TestAboveTheCap`). That is every viewport of about 2100 device pixels and
  more at fit: a 4K window, and a 150 % display from about 1365 logical pixels
  (`QPainter.deviceTransform()` carries the ratio). Until the review of #784
  nothing was kept there and every wheel step rasterised the overlay again. The
  reduced picture is not made with the rasterisation but when the settle timer
  next fires with no zoom under way (120 ms later), so a scrub — a
  rasterisation per solve — pays nothing for it; a zoom that begins before then
  makes it at its first step. Its reduction counts as enlargement already
  spent, so it stands in for a shorter zoom than an exact picture would.
  Zoomed in far, where Qt's cache holds only the part in view, nothing is kept
  and every step is rasterised, as before: a picture of the whole overlay would
  cost more there than what it stands in for. Measured on a plan of 60 casters
  and 40 trees (3000 × 1800 cm), 8 wheel steps of 5 %, offscreen platform:

  | Viewport (logical), ratio | Overlay, device px | Before: rasterisations, ms a step | After |
  |---|---|---|---|
  | 1469 × 901, 1.0 | 1380 × 845 | 0, 8 ms | 0, 8 ms |
  | 2560 × 1300, 1.0 | 2032 × 1244 | 0, 14 ms | 0, 17 ms |
  | 3840 × 2000, 1.0 | 3143 × 1925 | 8, 72 ms | 0, 31 ms |
  | 1469 × 901, 1.5 | 2070 × 1268 | 8, 51 ms | 0, 15 ms |
  | 2560 × 1300, 1.5 | 3047 × 1867 | 8, 70 ms | 0, 23 ms |

  A scrub step on the same plan is unchanged (21 → 22 ms at 3840 × 2000,
  23 → 24 ms at 2560 × 1300 and 150 %), and no stand-in is made during one.
  The ratio 1.5 is `QT_SCALE_FACTOR` on the offscreen platform; a real
  high-density display was not measured.

**The minimap renders the plan on a scene change, never on a pan or a zoom.**
It keeps the live items' cache modes (#847): Qt keeps the thumbnail device's
picture separately, so rendering it does not discard the viewport's. The
existing `temporary_walk_cap` scope tells a styled line to use its whole-item
thumbnail clip, rather than the live viewport's clip; its work budget still
applies. Exports retain the separate uncached, full-detail path.
The shared `is_interactive_paint` predicate excludes a capped scene render,
so a polygon above the canvas detail bound retains its filled thumbnail.
Polylines explicitly opt into their new thumbnail outline bound (#848).
The sun overlay also reads that scope: it paints exactly for the thumbnail
without reading or mutating its live zoom/stand-in state. Keeping cache modes
alone let a thumbnail request a settle at its own scale; the live-controller
regression is in `test_sun_overlay_cache.py`.
Pinned by `test_minimap_does_not_reset_body_caches` and the styled-path cases in
`tests/unit/test_minimap_widget.py`.

**Preview movement does not rebuild snapping (#847).** `CanvasView` stamps its
snap index with `CanvasScene.paint_revision` and compares it before each query,
so synchronous geometry edits invalidate before Qt's queued `changed` arrives.
The signal invalidates only when the stamp differs. The rectangle-drag probe
on 853 objects counted ten rebuilds for ten preview moves before, zero after;
under cProfile the ten input dispatches took 731 ms before and 10 ms after
(Windows, Qt 6.12.0, 2026-11-15; event-loop painting measured separately).
`test_rectangle_preview_does_not_rebuild_the_snap_index` counts this and checks
that moving a real object still rebuilds the index.

**The grid keeps exact subpixel phases (#847, #878).** The first nonempty paint
of a new revision builds its visible layer, even if only a small rectangle is
dirty. A pan can retain up to four device-pixel phases under the existing
64 MB total bound; at 125% or 150% scaling, later pans use whole-pixel copies
of the matching phase. No blurred fractional translation is substituted.
A revision or scale change discards all phases. The counting and direct-pixel
controls live in `tests/integration/test_canvas_repaint_package.py`.

**Long polylines share the polygon paint bound (#848).** Above 256 points an
unselected line on the canvas draws its exact path with a solid cosmetic
one-pixel pen, omitting its shadow and style decoration. Selected lines and
uncached exports retain the stored width and style; points, hit geometry and
saved data remain exact. The bound also applies in a minimap thumbnail.
`test_long_unselected_line_uses_a_cosmetic_outline` exercises the real cached
viewport at 256, 257 and 16,000 points; the selected/exported control checks
that the stored stroke returns.

**Pixel tests preserve the window's offset (#877).** `tests/canvas_host.py`
embeds a view below a 180-pixel header. `grab_viewport` captures the owning
window before cropping: grabbing the viewport alone erases the backing-store
offset being tested. The sharpness fixture runs standalone and embedded;
`test_shadow_pixels_reach_the_bottom_in_a_window` compares the lower strip
against a standalone control through both `paint_feather` and the shadow
overlay, plus a selected sprite larger than the 1024-pixel cache threshold.
Reinstating the zero-offset device bounds makes that sprite control fail
(226 levels in the lower strip); the corrected bounds pass. Keep the owning
window's Python wrapper alive for the whole test.

**A large plan, a large viewport (review of the branch).** Measured on a plan of
853 named objects built in code (`tests/large_plan.py`: 746 perennials, 107
raised beds, 50 m × 30 m) at fit in a 1469 × 901 viewport, ratio 1, offscreen
platform, medians of 11 in three interleaved rounds, before and after in one
session on a shared machine — read the ratios:

| | Before the review | After | What changed |
|---|---|---|---|
| Full repaint, grid on | 126–139 ms | 26 ms | the cut-out is kept by the scene (§8.9.17) |
| ... the grid's lines with no cut-out | 36–37 ms | 24–26 ms | (the reference: 1.0–1.1 times it now, 3.5–3.8 before) |
| ... grid off | 27–29 ms | 18–19 ms | no label layout in the repaint |
| 40-px repaint, labels on / off | 14–17 / 3.5–6.7 ms | 5.1–6.7 / 2.8–3.9 ms | the label layout is kept (§8.9.15): the pass itself 10–12 → 0.1 ms |
| 40-px repaint, labels and grid on | 19–23 ms | 5.5–6.3 ms | |
| Scene foreground passes per zoom step | 2 | 1 | the pass asks for the labels that changed, not for the viewport |
| Zoom step of 3 %, labels and grid on | 116 ms | 51 ms | what is left is every visible item's device cache, as on any plan |
| 40-px pan step at 1.5 × fit | 33 ms | 13 ms | a pan reads both kept answers |
| A press on a point of the plan lands on a label nobody sees | 35 % of the plan | none | a label takes no click (§8.9.15) |

The sun overlay above 2048 device pixels is in the list above (72 → 31 ms a
zoom step in a 3840 × 2000 viewport, 70 → 23 ms at 2560 × 1300 and 150 %).

**The second review** measured what the first round's own changes cost where
its measurements had not looked. Same machine, one session, offscreen
platform, before → after its fixes; grid off beside it where that is the
reference:

| | Before | After | What changed |
|---|---|---|---|
| Full repaint, grid on, one zigzag line of 16,000 vertices | 2,742 ms (master 24 ms) | 1.4 ms (grid off 1.1) | an outline above the paint bound is not filled into the cut-out, and the layer is kept (§8.9.17) |
| ... one zigzag outline of 16,000 vertices | 1,283 ms | 1.5 ms (1.1) | |
| ... one line of 60,000 vertices | 1,448 ms | 1.5 ms (1.2) | |
| Full repaint, 853 objects, 1469 × 901, grid on / off | 26 / 18–19 ms | 17.4 / 16.7 ms | the kept grid layer: a repaint blits it |
| ... 3808 × 1968 | 55.9 / 37.5 ms | 31.5 / 30.5 ms | |
| ... 2544 × 1284 at 150 % (`QT_SCALE_FACTOR`) | 69.9 / 41.1 ms | 46.6 / 42.9 ms | |
| Zoom step of 3 %, grid on, 3808 × 1968 | 114 ms | 85 ms | the step still makes the layer once; where the rest of the difference comes from was not analysed |
| Rubber band over 853 objects, a mouse move | 13.2 ms, 15 cover and 15 label rebuilds in 30 moves | 2.8 ms, none | a preview does not move the paint revision |
| Dragging a new rectangle, a move | 68.6 ms, 25 + 25 rebuilds | 38.4 ms, none (39.4 with the grid off) | |
| Measure tool hovering, a move | 27.7 ms, 15 + 15 rebuilds | 15.4 ms, none | |
| The overlay's exact paint, 1149 × 821 px, 40 round and 60 square shades: 100 % / 400 % / 1000 % | 11.9 / 8.2 / 4.6 ms | 12.3 / 9.5 / 5.7 ms | the clamp of the soft edge (§8.9.18): a copy, a saturating add and a fill of the layer |
| ... with two tones | 16 / 13 / 5.8 ms | 18 / 14.5 / 7 ms | ... and a second enlargement, of the tone |

**The sprite cache has to hold one frame.** A sprite is rasterised at the level
its painter shows it at — the zoom rounded UP to a power of two — so one frame's
sprites take up to four pixmap pixels for each device pixel they cover. With the
cache at a fixed 64 MB a frame of a large viewport did not fit and evicted its
own sprites: every zoom step, inside one level, rasterised them again. Measured
in a 3840 × 2000 viewport over a zoom sweep from fit to 8 × fit and back, 45
steps of 10 %, each step painted twice at one level:

| Plan | 64 MB: steps that rasterised again, worst step | Bound by the viewport (232 MB here) |
|---|---|---|
| Family garden (61 plants) | 0 of 45; the cache full at 64.0 MB | 0 of 45 |
| Food forest | 0 of 45; full at 63.9 MB | 0 of 45 |
| 853 objects | 8 of 45; 134 sprites at 207 %, 1.3–1.5 s a step | 0 of 45; 74–107 ms a step |
| 1500 touching crowns | 27 of 45; 523 sprites at 106 %, 2–3.9 s a step | 0 of 45; 88–133 ms a step |

The bound therefore follows the viewport (`sprite_raster.sprite_cache_budget`,
stated by `CanvasView.paintEvent`): 32 bytes for each device pixel — 4 bytes a
pixmap pixel, 4 pixmap pixels a device pixel, sprites two deep (a sprite
reaches past its plant, plants stand under trees). 64 MB up to two megapixels,
as before; 102 MB at 2560 × 1300; 234 MB at 3840 × 2000; never over 256 MB. It
is a ceiling: after the sweep the cache held 229 MB on the 853-object plan and
231 MB on the dense one, and on a plan of a hundred objects it holds what that
plan's sprites are. Raised, never lowered, like the item cache's.

Rejected, with measurements: replacing the strokes by pre-offset ring polygons
(`pyclipper`, once per solve) halves the paint (71 → 32 ms) for 6–34 ms more per
solve and moves pixels by up to 16–52 levels at edges; `QPainterPath.simplified()`
on the stroke outline costs 22–180 ms and is wrong (even-odd holes).

**What still costs, and is not hidden:**

- A zoom step repaints every visible item's device cache: 25–32 ms near fit on
  this plan, overlay on or off (48–64 ms on the machine under load). With the
  spacing rings off it is lower; how the rings are drawn is another change's.
- Returning to a prior zoom scale also steps through the kept stand-in picture
  first and rasterises once `_settle` fires (#846: `_SETTLED_SCALES = 1`).
  Only the active zoom matching `_picture` stays settled.
- The **first** zoom across a raster level (100 %, 200 %, 400 % …) rasterises
  each visible sprite at the new level and tints the detail tiles in use: one
  frame of 0.2–0.5 s on this plan (61 plants; 0.7 s measured once under load),
  once per level while the sprites stay in the cache (42 MB of its 64 after a
  sweep from fit to 17 × fit). Zooming back and forth afterwards is blits. The
  candidate, not built: rasterise the next level in idle time after a zoom
  settles.
- A sprite the device shows more than 1024 px of is drawn from the vector at
  every zoom step, at a cost that grows with the window (10–16 ms per
  megapixel shown): a canopy filling a 4K window is the worst case, not measured.
- A **timeline/Animate** step is no longer uncached (#846, #928, #996): `_on_clock_changed`
  reuses the `(paint_revision, plan_date)` caster snapshot
  (`SunShadowController._caster_cache`) on every matching clock tick regardless of
  interval and throttles caster re-walks across date steps to `_SCRUB_WINDOW_NS = 500 ms`
  while scrubbing (catching up on `_on_scrub_settled`), and in pure `VIEW3D` mode without
  the 2D shadow drape (`set_canvas_shown(False)`, `set_drape_wanted(False)`) skips 2D
  polygon solving altogether until 2D is shown or the drape is requested; rapid consecutive steps (within `_SCRUB_WINDOW_NS = 500 ms`,
  covering slider drags and 200 ms `Animate` ticks) also defer `paint_feather`
  + `_paint_and_keep` pixmap allocation (`SunShadowOverlayItem.set_feather_deferred`)
  until `_scrub_settle` (`260 ms`) fires. Measured on `family-garden.ogp` at fit
  (`1453 × 898`): `test_timeline_scrub_step_ratio` read `0.38×` a settled step at #846 (0.46 on the
dev box at #1107, 0.75-0.83 on CI; it now counts the feather and the caster walk instead, §8.10.4)
  (`31.4/77.5`, `29.3/77.0`, `26.5/72.6`, `24.9/72.3`, `24.8/64.9` ms; standalone
  repaint alone `47.39 → 11.83 ms`). Exports, minimap, and `settle_overlay()`
  always paint full soft edges; `shadow_feather._cut_out_shade` also compensates
  boundary pixels by `(1 - c) / (1 - c * alpha_s)` so `SourceOver` leaves no
  lighter hairline along shade outlines (#854).
- A zoom step on a large plan is every visible item's device cache: 51 ms
  on the 853-object plan with nothing else left in it.
- **Labels no longer bypass Qt's BSP tree (#919):** `PlanLabelItem` tracks
  `ItemIgnoresTransformations` in Python (`_ignores_transformations`) rather than
  setting Qt's C++ flag, keeping all parent objects spatially indexed in
  `QGraphicsSceneBspTreeIndex`, and `CircleItem.boundingRect()` is cached until
  `prepareGeometryChange()` (PF-CAN-64). `test_scene_query_on_large_plan_uses_bsp_index_not_full_walk`
  pins local BSP candidate counts.
- **Selected dense polylines, huge text, rectangle moves, spacing rings, and zoomed-out fills:**
  `PathStylePaint` and `PolylineItem` decimate stroked paths above 256 vertices
  via envelope-preserving `bounded_stroke_points()` and cache selected dense
  bodies per zoom while keeping `self._points` and stored width/style intact
  (#928: 16,000-vertex alternating fence `10,838.6 ms` → `61.1 ms` cold /
  `2.17 ms` warm on Windows/Qt 6.12). `EditableLabel` edits `label_text()`
  (80 chars) and `TextItem` / `CalloutItem` cap Qt document layout at
  `MAX_DISPLAY_TEXT_CHARS = 2_000` with cosmetic selection pens while preserving
  untouched full strings (#873). `CircleItem` caches spacing-warning arcs;
  `CanvasView._set_current_snap` dirties only the 12-px indicator pads; and
  `fill_patterns` provides contrast-preserving periodic mip tiles at `0.5`,
  `0.25`, and `0.125` px/cm (`COARSE_LEVELS`) below 50 % zoom (#849) while
  `SunContourItem` scales cosmetic contour widths for high-DPI PNG/SVG
  exports (#851). PF-CAN-65, PF-CAN-66.
- A pan with the sun map's key on screen lays the labels out at every step:
  the key stays where it is while the labels move under it.
- An edit under way (a drag of an object, a handle) moves the paint revision
  at every step, so both kept answers are taken again per frame: 5 ms for the
  cut-out and 9 ms for the layout on 853 objects — once a frame, where it was
  once a paint (and the layout twice). A tool's preview, a hover and a sun
  scrub no longer do.
- The grid layer is made again at every zoom step and after every scene change
  that repaints the viewport (what every paint cost before); a pan pays for it
  once per 256 px per retained subpixel phase, subject to the shared memory
  bound. A display ratio needing more than four phases can still rebuild.
- An outline of more than 256 vertices is not cut out of the grid and does not
  keep the sun map's hour labels off it (§8.9.17). A traced fence of 300 points
  is such an outline.

Pinned as a ratio, never in milliseconds: `tests/perf/test_sun_overlay_repaint.py`
(marker `perf`; repaint with the overlay on ≤ 2 × off — measured 1.03–1.14 with
the fix, 16.9 before; active timeline scrub step ≤ 0.75 × settled — measured
0.38×), `tests/perf/test_canvas_repaint_ratios.py` (on the
853-object plan: a repaint with the grid's cut-out ≤ 2 × the lines alone,
measured 1.09–1.11 and 1.47 once under load, 3.5 before, and 0.70–0.86 since
the view keeps the finished layer; a 40-pixel repaint with the label pass
≤ 2 × without, measured 1.02–1.09, 2.8 before). Counted, on
any machine: `tests/integration/test_sun_overlay_cache.py` (including `TestTimelineScrub`),
`tests/integration/test_shadow_feather_concave.py`,
`tests/integration/test_plan_label_hits.py`,
`tests/integration/test_plan_label_text_bound.py`,
`tests/integration/test_polyline_style_paint.py`,
`tests/integration/test_canvas_repaint_package.py`,
`tests/integration/test_grid_cover_cache.py`,
`tests/integration/test_label_layout_cache.py`,
`tests/integration/test_polygon_paint_bound.py::TestTheGridCutOutIsBounded`,
`tests/integration/test_tool_preview_repaint.py`,
`tests/integration/test_label_viewport_entries.py`,
`tests/integration/test_sprite_cache_teardown.py`, `TestPanIsCheap` and
`TestALargeViewportKeepsItsSprites` in `tests/integration/test_canvas_sharpness.py`
and `TestViewportChangesDoNotRender` in `tests/unit/test_minimap_widget.py`.

## 8.38 Agent parity gates (#814, #815, ADR-084)

The rule: every user action is one operation in `ui/operations/` that the GUI handler and its
MCP tool both call (not yet true everywhere: the unmigrated GUI sites are TD-043). Seven
gates make the build enforce it; each has planted-violation tests
(`tests/unit/test_agent_parity.py`, `tests/unit/test_agent_parity_tools.py`) and none can
be switched off by a flag, a variable or a marker. They read names, not types: they **catch
mistakes, not deliberate evasion** (Known holes below).

| Gate | Checks | Where |
|---|---|---|
| G1 | `Command` constructions and `execute`/`register_applied`/`register_applied_with_membership` calls outside `ui/operations/`, counted per class and method; **and**, inside it, every construction or push in a helper no `@operation` reaches, keyed `file::function::name` (P1-9, #1176) | `scripts/check_agent_parity.py` |
| G2 | writes that bypass the undo stack outside `ui/operations/` (`ProjectManager` mutators, `mark_dirty`, the app-wide stores, `AppSettings` setters); a new store class fails until listed; **and**, inside it, writes in a helper no `@operation` reaches, keyed `file::function::name` (`G2_operation_sites`, P1-9) | same |
| G3 | `ChangePropertyCommand` constructions outside `ui/object_property_apply.py`, the property table's one applicator (a path rule since #816; baseline zero) | same |
| G4 | every tool names a registered operation; every operation is reached by a tool, resource or prompt, or exempted; no dead exemption; each call names only real operation parameters and every required one (an optional one left out passes — the gate does not force every optional parameter into the tool: `delete_object`'s `delete_contained_plants` was such a gap until #1252 passed it, and a planted probe still proves the allowance; a constant such as `add_manual_task`'s `task_id=None` passes too: G4 proves the name, not that the agent controls the value); a resource or prompt may reach only a read operation | `scripts/agent_parity_tools.py` |
| G5 | every registered tool has a scenario that proves it over real MCP | `tests/parity/` |
| G6 | inside `ui/operations/`: no Qt dialog class, no dialog class of the package (QDialog subclasses found by AST) and no `.exec(` | `scripts/check_agent_parity.py` |
| G7 | new GUI entry points declare `op=` or `view_only=` (§8.9.23) | `scripts/agent_parity_gui_sources.py` |

**The idempotent convention, once.** A changing tool is declared `idempotent=True` when the
same call repeated right after the first changes nothing more, and the usual way a write
achieves that is to **refuse the repeat** (`unchanged`, `already ...`, or an unknown id once
the first call removed it), leaving the plan, the stacks and the files as the first call left
them. The registry test's hand-written `IDEMPOTENT_WRITES` set and the integration test
`tests/integration/test_agent_api_idempotent_hints.py` pin each one; a tool that adds again,
moves on or accumulates on a repeat (`move_object`, `create_plant_grid`,
`create_reference_point`, `set_3d_years_ahead`) is not idempotent.

**Baselines only shrink.** `quality/agent-parity-baseline.json` holds G1-G3 and G7's counts of
old sites, keyed by class or method name, never by file (the G1/G2 operation-site sections are
keyed `file::function::name`). A count above its number fails; a count below fails until
`python scripts/check_agent_parity.py --update-baseline`, which never raises an **existing**
number. A **new** key is different only while its widened section is ABSENT from the
baseline: the bootstrap PR that first adds `G1_operation_sites`/`G2_operation_sites` may
fill them, and `--update-baseline` and the pull-request rule (`--exemptions-vs-base`) allow
that. Once the section is present (even empty), a new key is a new site: it fails like any
other raise (#1176).

**Scanner allow-lists are label-gated (#1177 P2 #5).** `NOT_A_CHOICE`, `GUI_ONLY_KWARGS`,
`NOT_MANAGER_RECEIVERS`, `FOREIGN_RECEIVERS`, `NOT_STORE_MODULES`, each surface's
`readers` and `GUI_ONLY_BY_DESIGN` may not grow against the base without the owner's
`agent-parity-exemption` label. The comparison reads the **base and head source**; a pull
request cannot approve its own entries. A list that does not exist on the base is reviewed
as a new file once, then gated. Agents never apply the label. **A burn-down PR lowers the blind-scan floor it crosses**, in the same change:
`tests/unit/test_agent_parity.py::test_the_scan_is_not_blind` holds per-family floors near the
measured G7 counts (and a raw floor), so a scanner that stops seeing a family fails; a PR that
declares sites lowers only the floor its declarations take it below, never by more. The same
file holds one list:

- `live_preview_exceptions`: a drag that has already changed the item and registers its command
  at mouse release (the resize and rotate handles today). An entry names one function and the
  command classes it constructs, and is valid only for a class some operation also pushes
  (built under `ui/operations/` or recorded in `tests/parity/observed_commands.json`). It
  exempts those constructions and only the pushes whose command is visibly built from one of
  them in that function (`cmd = ResizeItemCommand(...)`, then a push of `cmd`); any other push
  there stays counted. The vertex
  handles and the property table's in-place edits (`register_live_edit`, the name and text
  commits) do not construct their command themselves (they get it from `geometry_apply.py` or
  `property_command(...)`), and the curve edit pushes a class no operation pushes yet, so they
  stay counted.

There is no exemption table for parameters (owner decision, ADR-084 #814 addendum).

Since #822 the G2 counts of the plant-list store, the seed inventory and the guild library are
zero, and the custom plant library's are zero except `PlantLibrary.import_from_dict`: the sync of
a plan's custom plants into the library when a plan is opened (`ProjectManager._sync_custom_plants`)
is a side effect of loading, not a user action.

**Exemptions.** `quality/agent-parity-exemptions.json` lists operations that deliberately have
no tool, with a category from the closed list `security`, `os_dialog`, `help`, `process` and a
reason. In a pull request the CI step `check_agent_parity.py --exemptions-vs-base` fails when an
entry is added without the label `agent-parity-exemption`. The label is a visible barrier, not a
lock: the control that counts is that the owner merges by hand. Agents never apply it. A base
with no baseline file (the pull request that introduces the gates; #814 named its handle
categories, so the owner pre-authorised them) prints a bootstrap notice that lists the
live-preview exceptions it establishes; from the next pull request a new one needs the label.

**The scenario harness (G5).** `tests/parity/harness.py` builds one real `GardenPlannerApp` per
domain test, serves its production dispatcher (`AgentHost.build_dispatcher()`) with writes on and a token, and keeps one
MCP client session in one thread. Each scenario (set-up, call, checks, declared refusals,
optional variants) states only what is particular to its tool; the harness asserts what the
operation's declaration implies: for `one_step`, one push, depth +1, the document (marked clean
just before) dirty, one undo restores the `ProjectManager.snapshot_dict` plan and one redo
reapplies it; for `not_undoable`, no push; a read also leaves the plan, the depth, the app-wide
libraries and every stored setting alone; a not-undoable operation whose effect is not
`plan_write` (view, app-data, file, network) must leave the plan unchanged too, except the
document-boundary tools `save_plan` (its stale-price prune, P2 #12) and `create_season`
(#1177 P2 #8); for a refusal, the plan, both stacks (command by command) and the pushes are
unchanged, and one refusal per domain runs with a step on the redo stack. A refusal's match
is a phrase of the operation's own sentence, three words or more.
`tests/parity/test_harness_self.py` breaks a real operation once per assertion and proves the
harness fails. Four snapshot keys are ignored, each with its scope: `agent_meta.is_dirty` and
`metadata.modified` globally; `agent_meta.as_of_date` only for `set_sun_clock` and
`set_3d_years_ahead`; `agent_meta.active_layer_id` only for `set_active_layer`. The Command classes each tool pushed are compared with the committed
`tests/parity/observed_commands.json`; regenerate it with
`python -m tests.parity.regenerate_observed` and review the diff. Why one app per domain test
and not per session: the root conftest deletes every top-level widget after each test and
`--dist worksteal` interleaves other tests on the worker. The suite (21 tests: the 12 domain
tests, the harness self-tests and the guards) took 53 s under `-n 0` on 2026-11-30 after
package 2 (#817-#820, #832; 127 tools). Before it, 18 tests with 9 domain tests (64 tools) took
10 s under `-n 6`; with 8 domains before #816 it took 10-18 s.

**The state during the close-out (#826 in progress, measured 2026-12-02).** `check_agent_parity.py` passes;
`tests/parity` has one scenario per registered tool (219 at the time; 223 since
#1169, pinned by `test_every_registered_tool_has_exactly_one_scenario`); the exemption list is empty; G3's
baseline is zero. The other baselines are NOT zero; #826's acceptance row asks for zero (apart
from the live-preview entries), so that row is unmet (TD-043) and burns down in follow-up pull
requests: G1 counts 34 constructions of 21 command classes and 26 pushes, G2 34 writes of 27
kinds, after groups A and B below (it started from 60 and 36, 66, 48 and 38); G7 after groups C
and B counts 42 actions and connections and 11 key tables, in the [baseline snapshot](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md) (it started from 378 actions and connections and
57 key tables). What they are, by kind:

- *A data-changing GUI action with NO operation* (16 of the 174 G1/G2 sites; none left): Set
  North Orientation, the saved camera tours (save, rename, delete), the Plant Grid tool's
  commit, placing and editing a reference point, and the unit profile in Preferences. Each now
  has its operation and tool (`set_north_orientation`, `save_camera_tour`,
  `rename_camera_tour`, `delete_camera_tour`, `create_plant_grid`, `create_reference_point`,
  `edit_reference_point`; the units as `set_app_setting` rows), and the GUI calls it
  (FR-AGENT-94 to FR-AGENT-98, ADR-084 group-A addendum).
- *A GUI handler older than its operation that builds the same command* (85 sites, group B,
  burnt down: 63 routed, 21 moved to the kinds below as owner decision items, one left). The
  Layers panel, the Tasks view, the File menu, Preferences, the Properties and Plant Details
  panels, the item menus, the nudge, the CSV exports and Attach Photo run their operations;
  where the GUI reached further than the tool (a locked target layer, a drilled-down member,
  a live slider's old value), an internal keyword no tool passes keeps the GUI's behaviour,
  and where the two refused differently the coordinator decided (a locked layer is not deleted
  from the GUI either). What moved out (the drawing tools' handover, the plant drop, the
  Position fields, the species fields, the document path's manager calls) and the policy calls
  are in the snapshot's "Owner decisions (group B)" and the ADR-084 group B addendum.
- *Command factories that operations call* (`core/commands.py`, `core/guild_commands.py`,
  `ui/canvas/geometry_apply.py`, `ui/object_property_apply.py`): the construction is counted
  where it is written, though the push happens in the operation.
- *Live drags* (vertex handles, drag constraints, the opacity slider): the item has already
  changed and the command is registered at release; the six resize and rotate handles are the
  listed `live_preview_exceptions`.
- *G2 writes that are not plan actions*: the Preferences dialog's API keys and Agent API
  switches (never exposed to an agent, §8.19), a tool's memory of its last value, the window
  geometry, the project lifecycle inside load/save/new and autosave recovery, and the plant
  library sync on load.
- *G7 entry points* (group C, burnt down; the counts are in the snapshot): `view_only=` for
  camera keys, dialog drafts, list filters, tool drafts' Esc and Backspace, windows that only
  open and tools that do not prompt on activation; `op=` where the handler runs the operation
  or the body it shares (Delete reaches `delete_objects`, Edit > Undo and Redo now call `undo`
  and `redo`); group B declared the entries it routed `op=`. What stays counted changes data,
  or is not yet proven not to: a handler that builds its own write (the Properties panel's
  Position and live edits, Plant Details' species fields, the Camera Tour dialog's recording),
  a write with no operation (the shopping list as PDF, the AI client's config, the renderer
  flag, the update download, the Fillet and Chamfer prompts), a key that finishes or commits
  (Return in the drawing tools, Esc in the text editors), and Exit. The list with a reason per site is in the group C section of the
  [baseline snapshot](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md).

**GUI-only by design (#1177 P2 #1).** These change no plan data and have no tool on purpose:
Exit, About, Keyboard Shortcuts, Connect AI Assistant, the update bar's Download & Install,
autosave recovery at start-up, the Preferences "Test" buttons, print page setup, the 3D
software/hardware flag, the split divider and the before/after wipe line. A test checks that
none of them is an operation and that none overlaps `NOT_A_CHOICE`, and that each is stated
here; it does **not** inspect the G7 declarations per entry (that per-entry check is
open on #1177). This list is the record of the owner's decision, and a new entry needs the
owner's `agent-parity-exemption` label in PR mode.

**Accepted asymmetry (#1177 P2 #4).** An agent can place a callout's text box
(`box_dx`, `box_dy`); the GUI has no handles for it. That is recorded here as accepted, not
as a missing tool.

**The owner's five answers, where each lives.** Answer 1 (the GUI-only-by-design list) is
the paragraph above with its guard test; answer 2 (`GUI_ONLY_KWARGS` all stay) is the table
itself in `core/operations.py`, reason per entry; answer 3 (`render_3d_view` stays
token-free) is section 8.19's "Read-only and token-free"; answer 4 (inline suppressions
count as raised allowances) is section 8.11.9's shrink-only baseline gate, whose floor is
`quality/inline-suppressions-baseline.json` and never restated here; answer 5 (the
219-tool budget) is TD-046, closed 2026-12-02.

**What this package measured, and what it changed (2026-12-13).** Two operations
finished their parity work, and each leaves a test behind rather than a comment:

- **`delete_object`'s contained plants (#1252).** The tool now takes
  `delete_contained_plants: bool = False`, so the GUI's "Delete bed and plants" answer is
  reachable by an agent; the default keeps today's behaviour (plants detached, not
  deleted), and both paths are one undo step
  (`tests/integration/test_delete_one_undo_step.py`). The refusal path is pinned too: a
  bed holding a plant on a locked layer is refused and changes nothing
  (`tests/parity/scenarios/objects.py`, the second `delete_object` refusal).
- **A drawn polyline and its snap constraints (#1259).** `PolylineTool._finish_polyline`
  hands the finished points and its snap contexts to the `create_object` operation — the
  same one the agent's tool runs — and `commands_for_polyline` builds the
  `AddConstraintCommand`s without running them, so the create and its constraints are ONE
  `CompoundCommand`. Before this, each emitted constraint was an extra undo step; the
  regression test measured depth 2 before and 1 after
  (`tests/integration/test_auto_constraint_emit.py`). Two rules come with it:
  **a drawn polyline is NOT clamped onto the canvas** — the clamp moves `item.pos()`, which
  drags every scene vertex with it, so a fence snapped to the canvas edge jumped 8.17 cm
  inward and violated the `POINT_ON_EDGE` constraint the same gesture had just emitted
  (pinned by `test_a_drawn_polyline_is_not_clamped_off_its_snapped_vertices`, which reads
  `scene_vertices`, never the local `points`: `moveBy` does not touch those, which is how
  the first measurement of this mistake happened); and **drawing on a LOCKED active layer
  is now refused**, with the polygon tool's own sentence, because the tool now runs
  `create_object`, which refuses it (`test_a_locked_active_layer_refuses_and_resets_the_tool`).
  `test_a_degenerate_polyline_is_refused_and_resets_the_tool` pins the third branch: a
  shape `create_object` cannot build reaches the user as one sentence, and the tool resets.

**Accepted asymmetry: a drawn polyline's snaps (#1259).** The tool passes
`snap_contexts`, and no MCP tool can: the value is a list of live `SnapCandidate`s holding
`QGraphicsItem` references, which is not data an agent can send. An agent that wants the
same result creates the polyline with `create_object(points=...)` and then adds each
constraint with `add_constraint` — two calls, two undo steps. That is recorded here as
accepted, not as a missing tool; the alternative (a serialisable snap description) is a
new data model, not a parameter.

**Measured, not changed.** The remaining drawing tools still hand their built item to
`CanvasView.add_item`, and the Properties panel's Position/Size/align fields still build
their own commands. Both are the audit's group-D state, with the per-site reasons in
`docs/11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md`; the
outcome they owe — one object, one geometry, one undo step, GUI and tool alike — is
pinned by test (`tests/integration/test_drawing_creation_parity.py` for the rectangle,
ellipse and circle, `tests/integration/test_backlog_package_workflows.py` for the house,
`tests/integration/test_move_shared_body.py` for the drag, the nudge and the agent's
move). Whether to rebuild every tool's item through a spec anyway is an owner decision,
tracked on #1258 and #1255.

**save_plan's prune (#1177 P2 #12).** `save_plan` prunes stale shopping-list prices as
maintenance. It is the one plan-data change a save makes, it pushes no undo step, and the
operation's reason says so (ADR-084 addendum, owner decision 2026-12-02).

**Known holes.** The original list is planted as an `xfail(strict=True)` test in
`tests/unit/test_agent_parity.py`; the day one closes, its test fails and this list is updated.
The entries marked *(documented only)* were found by later reviews and have no planted test
yet (they are candidates for the next gate PR). The list is the only copy; the ADR-084 #814
addendum links here.

- a command class held in a dict and called through it (`KINDS["move"](...)`);
- `setattr(...)` writes, `setattr(get_settings(), "language", ...)` among them;
- `getattr(x, name)` with a computed name (a literal name is read as `x.<name>`);
- a push or write moved from one site to another: counts are per name, so one removed and
  one added cancel out;
- a common store mutator (`add`, `save`) in a module that never names the store (in a module
  that names the store's class or accessor it fails closed), or on a receiver the scan reads as
  something else: annotated with a Protocol or alias, built by a CamelCase wrapper, sharing its
  name with a set or list elsewhere in the module (bindings are per module, by name), or named
  `image` (`FOREIGN_RECEIVERS` applies everywhere);
- a common store mutator inside the store's own module (the rule is for the modules using it);
- a `providers.call(...)` that spreads `**kwargs` (G4 cannot read its names);
- a store written through a helper of another name imported from another module (the detector
  knows `write`, `atomic_write`, `_atomic_write` and the standard write calls);
- a factory parameter called as a class (`def f(cls): cls(...)`);
- a dialog returned by a helper and opened with `show()`/`open()` inside an operation (G6
  refuses the package's dialog classes by construction or static call, and `exec()`).
- a key compared by its typed text (`event.text()`) instead of a `Qt.Key` name, or read
  through `nativeVirtualKey()`: G7 sees neither a counted nor a declared key. The canvas's
  bare-letter tool shortcuts (`CanvasView.keyPressEvent`, each tool's `shortcut` against the
  typed letter) are such keys;
- *(documented only)* an aliased import (`from ... import binding as b; b.bind_signal(...)`) or a signal kept in a
  variable before `.connect`: G7 reads the name written at the call;
- *(documented only)* a custom signal that re-emits a click: G7 counts the connection, not the intent;
- *(documented only)* a command executed and never pushed (G1-e), `_undo_stack.append` (G1-f),
  `get_settings()._settings.setValue` (G2-b3), a store whose path comes from another module
  (G2-e), and a dialog opened one call away from an operation (G6-c/G6-d/G6-g);

**Runtime.** Serial (`-n 0`, one Windows machine, 2026-11-30, after #816): the two parity unit
files take about 66 s (216 tests and 14 strict xfails; 322 s before G7 cached its per-file scan
by content hash, as the G1-G3 scanner does); `tests/parity` takes about 28 s (18 tests). This
machine drifts 37-63% between runs, so compare ratios, not seconds. The planted-violation tests share one copy of the
package per worker process (`shared_copy`), restored after each test.

**Reading a failure.** Each line names the file and line, the gate, what it found and the
fix. `has no tool`: add the tool in the same pull request (`ogp-agent-parity`). `is constructed
N times outside ui/operations/, baseline M`: move the change into an operation; never raise
the number. `has no parity scenario`: add it under `tests/parity/scenarios/`. `one undo did not
restore the plan` lists the JSON paths that differ: that is a product defect, not a test to
loosen.

## 8.39 The USDA PLANTS symbol import (#1042)

- **Tool.** `scripts/import_usda_species.py` merges the PLANTS accepted-name list into
  `plant_species.json` offline (tests: `tests/unit/test_import_usda_species.py`). A dry run
  is the default, `--write` rewrites the file in its own LF/2-space format and `--check`
  exits 1 when the file differs from what the import produces. Hand-curated keys are never
  overwritten; only the `usda_*` keys are import-owned. Sources, terms and what each does
  not provide: `resources/data/PROVENANCE.md`.
- **Names.** A record matches the accepted row whose name, with rank and epithet, equals its
  own (`normalize_name` keeps `var.`/`subsp.`/`f.`). A variety is never read as its species,
  a misapplied synonym (`non Mill.`) is skipped, and a homonym, a synonym with two accepted
  symbols, or a name that is both an accepted row and a synonym of a *different* accepted
  symbol stays unmatched, so a symbol is never chosen by row order. A hybrid sign (`×`/`x`)
  before the epithet is ignored on both sides; an `[excluded]` row is accepted (it marks a
  taxon outside USDA's geographic scope, not an invalid name). A row that names a taxon but
  has a blank required `Symbol` is refused (exit 2, nothing written); a row that stops before
  a declared column is refused as truncated; and conflicting duplicate rows (same name, or
  two names sharing one symbol, with different values) are refused while identical repeats
  pass.
- **Unmatched means no symbol.** A record that matches nothing loses every PLANTS-owned key
  and `--check` reports it; a record GRIN knows but the supplied PLANTS checklist lacks loses
  its PLANTS-owned keys too (each source is checked for the keys it owns), and an empty
  supplied checklist is an error (exit 2, nothing written). A supplied characteristics
  column that is blank clears that import-owned key; a column absent from the file leaves it
  alone. `usda_state_presence` belongs to the state checklist alone: `--state XX` is the
  state the `--state-csv` belongs to and adds or removes only that code, and a state list
  that carries the accepted symbol counts as carrying the taxon (its symbols are collected
  before ambiguous names are removed, so a homonymous row still answers for its symbol).
  `--write` goes through `models.atomic_io.atomic_write_bytes`, so an interrupted write
  keeps the previous catalog.
  Name keys never read an author abbreviation (`Hook. f. ex Hemsl.`) as a rank. Downloads
  re-check https and the host allow-list on every redirect. The only hand-set symbol is the named `OVERRIDES` table (the
  cultivated apple, `Malus domestica` -> `MAPU`), which the importer verifies against the
  checklist it reads and refuses to run without.
- **Saved plans keep what they were given.** A plan stores the species snapshot with its
  symbol, so a wrong symbol that ships is copied into users' files: verify with `--check`
  against a fresh checklist before a release. A custom-plant copy keeps the symbol only
  while its scientific name is the bundled taxon the symbol belongs to; renaming the copy
  to another species clears it.
- **Adding species moves pinned numbers.** The sprite-resolution golden 
  (`scripts/make_sprite_resolution_golden.py`), the counts in `test_plant_art.py` and the
  harness figures quoted in the ADR and pitfall docs (`test_retracted_figures.py`) all derive
  from the species count; regenerate or update them in the same change.
