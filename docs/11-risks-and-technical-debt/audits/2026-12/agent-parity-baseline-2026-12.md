# Agent parity baseline, December 2026 (#826)

A dated snapshot (ADR-047) of what gates G1, G2 and G7 still count in
`quality/agent-parity-baseline.json`, classified for the burn-down of TD-043. #826 part 2
requires every G1, G2 and G7 count to be zero apart from the six live-preview entries; this
row is not met. The counts may only shrink (`scripts/check_agent_parity.py
--update-baseline`).

**Closed with evidence on 2026-12-17 (#1177):** the follow-ups #1254–#1260 are closed and
every remaining count has its reason below; see "P1-1 closing evidence" at the end. The
widened scans of #1176 (`g7_v2`, `G2_flat_writes`) stay as that next routing backlog under
the owner's 2026-12-13 decision.

Measured on 2026-12-02 at the #826 close-out branch (after the scaffolding deletion; the
deletion removed no gated site). Re-measure: `check_agent_parity.run(root).counts.sites` for
G1/G2, `agent_parity_gui_sources.scan(root)` for G7.

## Counts

The second column is the measurement above; the third is after group A was burnt down (#826
group A pull request, same day): each of its 16 sites now calls an operation. The fourth is
after group C (#826 group C pull request, same day): the G7 entry points were declared. The
fifth is after group B (#826 group B pull request, same day): the GUI handlers run the
operations (see the group B section).

| Gate | Measured | After group A | After group C | After group B |
|---|---|---|---|---|
| G1 constructions | 60 (36 command classes) | 52 (31 command classes) | 52 (unchanged) | 34 (21 command classes) |
| G1 pushes | 66 (`execute` 51, `register_applied` 8, `register_applied_with_membership` 7) | 59 (`execute` 44, the others unchanged) | 59 (unchanged) | 26 (`execute` 11, the others unchanged) |
| G2 writes | 48 (38 keys) | 47 (37 keys) | 47 (unchanged) | 34 (27 keys) |
| G3 | 0 | 0 | 0 | 0 |
| G7 | 378 actions and connections, plus 57 key tables holding 95 key codes (the scan lists 476 lines: 378 plus 98 key lines, because one key code can sit on several lines) | 372 actions and connections (the north menu entry and the four tour buttons are declared), the same 57 key tables | 134 actions and connections, plus 12 key tables holding 17 key codes (296 declarations added: 245 `view_only=`, 51 `op=`) | 42 actions and connections, plus 11 key tables holding 15 key codes (92 declarations added: 91 `op=`, 1 `view_only=`) |
| Live-preview exceptions | 6 (resize and rotate handles, listed in the baseline file) | 6 | 6 | 6 |
| Exemptions | 0 (`quality/agent-parity-exemptions.json` is empty) | 0 | 0 | 0 |

**Routed by #1257 (2026-12-14):** the vertex handles (drag release, midpoint click, vertex
menus) and the curve control-point handles now run `set_vertex`, `add_vertex`,
`delete_vertex` and `set_curve_geometry`; the drag release restores the pre-drag geometry
and lets the operation apply the change, the constrained release corrections and a bed's
membership reconcile as ONE undo step, and `curve_edits.register_curve_edit` is gone.
Against the baseline of `master` (measured: G1 constructions 32 of 20 classes, G1 stack
calls 23, G1 operation sites 10, G2 writes 33 of 27 keys, G7 unchanged), the updated
baseline holds **G1 constructions 31 (19 classes), G1 stack calls 16 (`execute` 8,
`register_applied` 8), G1 operation sites 8, G2 writes 33, exemptions 0**; the six
live-preview exceptions are unchanged.

## Groups

| Group | Sites |
|---|---|
| A. Changes data, NO operation | **16** (G1/G2); burnt down, 0 left |
| B. Operation exists; routing needs a policy decision or translated GUI refusal texts | 85 (G1/G2); burnt down: 63 routed, 21 moved to D (20 owner decision items and one shared builder), 1 left (the drill-down nudge of a group member) |
| C. G7 entry points needing an `op=` / `view_only=` / `declare_key` declaration | 476 scan lines; burnt down to 134 actions and connections and 12 key tables, each of which changes data or is not yet proven not to (see the group C section) |
| D. Allowed by design or must stay | 93 (G1/G2: the 73, plus 21 from group B, less `run_property`, deleted in group B), plus the 6 live-preview entries |

Group A, by action: Set North Orientation (2), the saved camera tours save/rename/delete (6),
the Plant Grid tool's commit (4), placing and editing a reference point (3), the unit profile in
Preferences (1). Each now has an operation and a tool, and the GUI calls the operation (see the
list below). Group B's policy calls (a locked layer is not deleted from the GUI either, and the
rest) and its owner decision items are in the group B section.

Group C was classified site by site; what is left is listed in its section below, each site
with the operation it waits for or the reason it has none.

## G7 entry points (group C)

Burnt down on 2026-12-02 (#826 group C pull request): every one of the 470 scan lines left
after group A (of the 476 first measured) was classified by reading its handler. 296
declarations were added, 245 `view_only=` and 51 `op=`, and 317 lines went (fewer
declarations than lines: one `bind_action` replaces a `QAction` line and its connection line,
and one `declare_key` covers every test of that key in its handler). The G7 section went from
372 actions and connections and 57 key tables (95 key codes) to **134** and **12** (17 key
codes). Every site left changes data, or is not yet proven not to, and is listed below; [agent-parity-g7-sites-2026-12.md](agent-parity-g7-sites-2026-12.md) lists the counted
lines as they now stand.

| Family | Before | After group C | After group B |
|---|---|---|---|
| `qaction` | 16 | 1 | 1 |
| `qshortcut` | 1 | 1 | 1 |
| `add_action_text` | 59 | 14 | 0 |
| `connect:clicked` | 107 | 40 | 11 |
| `connect:triggered` | 30 | 4 | 1 |
| `connect:toggled` | 25 | 10 | 2 |
| `connect:currentIndexChanged` | 46 | 19 | 7 |
| `connect:valueChanged` | 44 | 27 | 13 |
| `connect:editingFinished` | 16 | 12 | 5 |
| `connect:stateChanged` | 6 | 3 | 1 |
| `connect:dateChanged` | 10 | 2 | 0 |
| `connect:timeChanged` | 3 | 0 | 0 |
| `connect:textEdited` | 4 | 0 | 0 |
| `connect:activated` | 2 | 0 | 0 |
| `connect:currentTextChanged` | 1 | 0 | 0 |
| `connect:sliderReleased` | 2 | 1 | 0 |
| key tables (key codes) | 57 (95) | 12 (17) | 11 (15) |

**Outcome by area.** `view_only=`: the 3D camera keys (orbit, walk, the before/after wipe) and
the Camera Tour dialog's draft controls and Preview; the toolbars, gallery, search field,
minimap, sun clock controls (the clock is view state, as `set_sun_clock` declares), weather and
reminder bars; dialog fields that edit an unsaved draft or a preview, clipboard copies, close
buttons, key tests and the frost-date and plant searches (they write only an on-disk lookup
cache); Preferences' fields until Save, and the Preferences entry itself (a window whose
writes are counted at its own Save); list
filters and navigation in the panels and views; the canvas items' vertex-mode, label and
text-edit entries and the split tool entry; the drawing and CAD tools' Esc and Backspace on a
draft; the constraint toolbar's constraint and CAD editing tools (arming a tool is view-only
only for a tool that does not prompt on activation: Fillet and Chamfer do, so they stay
counted; `tests/unit/test_tool_arming_declarations.py` checks the wiring, as section 8.9.23 of
[the crosscutting concepts](../../../08-crosscutting-concepts/README.md#8923-a-gui-entry-point-declares-its-operation-gate-g7-815-adr-084) describes, with what it does not see); the window's and the canvas's Esc rule (it leaves the preview or
the innermost mode, or ends the active tool as picking another tool does, and the agent's
`set_active_tool` runs the same `deactivate`; a pending text note is settled by that tool's
`cancel()`, and the Esc inside the Text and Callout tools' own `key_press` stays counted. This
Esc classification is the agent's call under the owner's authorisation of the autonomous
#826 run, open to the owner's overruling); the sun clock controls (the plan date is not
saved: the `as_of_date` in `ProjectManager`'s agent read is a read-time annotation in
`agent_meta`, not part of the file); the
main window's Select All, About and window-opening entries and the tab shortcuts. `op=` (the handler runs the operation or the body it shares): `delete_objects` (the
items' Delete entries and keys, the Edit menu's Delete connection, the reference point's
Delete), `group_objects`, `ungroup_objects`, `change_object_type`, `copy_objects`,
`duplicate_objects`, `edit_reference_point`, `add_to_guild`, `remove_from_guild`,
`insert_guild`, `record_soil_test`, `add_pest_log`, `add_harvest_record`, `edit_journal_note`,
`delete_journal_note`, `set_favorite`, `add_plant_list_entry`, `set_propagation_dates`,
`reset_propagation_dates`, `create_plant_grid`, `import_background_image`,
`apply_satellite_background`, `set_garden_location`, and `undo` and `redo` (Edit > Undo and
Redo called the command manager directly and now call the two operations; the can-undo check
and the status texts stayed). Each entry is declared once: a menu entry is one
`bind_action(..., triggered=...)`.

**Wiring.** `bind_signal(sig, slot)` is `sig.connect(slot)`; `bind_action(text, parent=menu,
triggered=...)` plus `menu.addAction(action)` replaces `menu.addAction(text)` with the same
parent, so the menus' `action.parent() is submenu` tests hold. `bind_signal` now accepts a
signal as its slot (three connections forward to a widget's own signal). Code under `core/`
imports `declare_key` inside the key handler (the layering forbids a module-level `ui` import).

### Undeclared: what stays counted

Each site below changes data, or is not yet proven not to.

Group B: an operation exists, the handler builds its own write.

- `app/application.py:387, 395, 401, 409, 425, 434, 3287`: declared before group C as `op="new_plan"`, `new_plan_from_template`, `open_plan` and `save_plan` (the File menu's New Project, New from example, New from template, Open, Save, Save As and the recent files), but their handlers (`_new_project_document` at 2908, `_load_project_file` at 3131, `_save_to_file` at 3449) do not run the operation yet. G7 does not count them, being declared; they are listed so group B routes them. **Routed (#826 group B1)**: Open, Open Recent and the Welcome and Season Manager entries run `open_plan` (`force=True` after the question, `any_suffix=True`: the dialog offers All Files); Save and Save As run `save_plan`; New, New from example and New from template already ran theirs.

- `ui/panels/layers_panel.py:93, 106, 123, 162, 295, 297, 308`: visibility, lock, rename commit, Delete Layer, the opacity slider (live, then committed) and Add: `set_layer_property`, `rename_layer`, `delete_layer` (policy: it refuses a locked layer), `create_layer`. **Routed (#826 group B1)**: declared and run through `GardenPlannerApp._run_layer_operation`; the opacity commit passes the drag's start as `previous_opacity`.
- `ui/panels/properties_panel.py:212, 763, 816, 851, 876, 894, 912, 1163, 1266, 1326, 1329, 1358, 1394, 1397, 1442, 1445, 1507, 1508, 1563, 1695-1698, 1791, 1836, 1859, 1878, 1897, 1955, 2089, 2101, 2106, 2118, 2269, 2297, 2343, 2366, 2394, 2423, 2499, 2519`: every field that commits (PropertyEdits, the colour buttons' `color_changed`, unlink, arrange, position and size, transform): `set_object_properties`, `set_object_layer`, `change_object_type`, `set_parent_bed`, `arrange_object`, `move_objects`, `resize_object`, `set_object_height`. **Group B2:** routed and declared (`op=`): the colour buttons, Layer, Type, Show label, Unlink, Arrange, grid, soil depth, container, object height, roof and windows, spacing, frost, the text style and colour, the line style, fill, pattern, stroke and the pattern transform rows; the ColorButton's own `clicked` is `view_only` (it opens the dialog; the owner's connection writes). Position fields are routed to `set_object_position(frame="geometric_top_left")` and Size fields to `resize_object(panel_edit=True)` (#1255; all seven spin boxes are declared `bind_signal(..., op=...)`); the only panel live edits still registered at commit are Name and text content (group D, owner decision #1177).
- `ui/panels/plant_database_panel.py:170, 180, 184, 189, 193, 497, 503, 572, 596, 603, 610, 617, 631, 650, 667, 685, 700, 715, 726, 737, 748, 755, 762, 782, 796, 817, 830, 856, 870, 885, 889, 932, 953, 1538, 1545, 1552`: species and instance fields, dates, the seed packet, custom fields, Create/Load custom plant: `set_plant_details`, `set_species`, `save_custom_plant`. **Group B2:** the five `EditableField` lines are gone (the class was unused, deleted); the instance fields, dates, traits, seed packet and custom fields are routed to `set_plant_details` and declared, Create/Load Custom Plant to `apply_species_record` (with the GUI-only `allow_constrained` and `allow_group_member`: a constrained plant and a drilled-down member take the record as before). Left counted: the species fields (`_on_field_changed`, owner decision, see group D).
- `ui/canvas/items/circle_item.py:1221`, `ellipse_item.py:277`, `polygon_item.py:832`, `rectangle_item.py:664` (Show Area) and `garden_item.py:1217` (Show/Hide Grid): `run_property`, not `set_object_properties`' applicator. **Group B2:** routed (`properties.edit_item_properties`; `run_property` deleted) and declared `op="set_object_properties"`.
- `ui/canvas/items/garden_item.py:2030` (Move to Layer) and `2102` (Arrange), `ui/reference_points.py:425, 428`: `MoveToLayerCommand` and `_dispatch_arrange`: `set_object_layer`, `arrange_object(s)`. **Group B2:** routed (`set_objects_layer`, `arrange_items`) and declared.
- `ui/canvas/items/garden_item.py:1238` (Plan Succession): the app builds `SetSuccessionPlanCommand`: `set_succession_plan`. **Group B2:** declared `op="set_succession_plan"`; the app's handler (`_open_succession_plan_dialog`) runs `set_succession_plan` since group B1 (`plan=`, GUI-only), so the declaration is honest.
- `ui/canvas/items/garden_item.py:1891` (label editor Return/Enter): the name commit is a registered live edit: `set_object_properties`. **Group B2:** routed (`edit_item_properties`) and declared.
- `ui/canvas/items/vertex_handles.py:275, 277, 280, 421`: insert, delete and add a vertex through `register_applied_with_membership`: `add_vertex`, `delete_vertex`. **Group B2:** routed (`vertex_handles.run_vertex_operation`: `add_vertex`, `delete_vertex`; `test_constrained_vertex_equivalence` pins the same plan through both paths) and declared. A refusal (the vertex limit, an object locked in place) shows the common status text.
- `core/tools/polygon_tool.py:134`, `bezier_tool.py:141` (Return/Enter) - the polyline's Return/Enter now declares `op="create_object"` and is off the count since #1259 and `ui/widgets/dynamic_input_overlay.py:221, 340` (Return): finish the shape through `CanvasView.add_item`: `create_object`, `create_bezier`. **Group B3: moved to group D** with `add_item` (below): `add_item` is the one handover of every drawing tool. Measured (#826 group B3 probe): a rectangle drawn with the tool and one made by `create_object` serialise alike, but on a locked active layer `RectangleTool`/`CircleTool`/`EllipseTool` still draw while `create_object` refuses (`locked_layer`); `PolygonTool` refuses with its own sentence, and the polyline since #1259 - and the arc/bezier already - commit through an operation, and the house's second step and the polyline's per-constraint steps are gone (#1179, #1259: a drawn polyline now goes through `create_object` with its snap contexts, one `CompoundCommand`), while the bare-`add_item` handover of the other tools stays counted (owner decision on #1258).
- `core/tools/text_tool.py:72`, `callout_tool.py:101` (Esc), `ui/canvas/items/text_item.py:344` and `callout_item.py:55` (Esc): commit the text, or withdraw the pending placement with its command: `create_text`, `set_object_properties`. **Group B3: moved to group D** with `add_cancellable_item`: the annotation is placed empty before its text is typed and withdrawn without a trace on cancel, while `create_text` takes the finished text. Owner decision.
- `ui/views/tasks_view.py:167, 420, 422`: add, edit and delete a manual task: `add_manual_task`, `edit_manual_task`, `delete_manual_task`. **Routed (#826 group B1)**: declared; the dialog passes `allow_untitled=True`.
- `ui/panels/find_replace_panel.py:105`: apply a layer to the matches: `set_object_layer`. **Routed (#826 group B, at integration)**: declared `op="set_objects_layer"`; Apply runs `set_objects_layer` as one step with the GUI-only `onto_locked` and `allow_journal_pin`. A match inside a group or on a locked layer is now skipped and counted in the status bar (the old command moved it), as Replace species in the same panel skips one; owner decision item.
- `ui/widgets/sun_sim_toolbar.py:747, 750`: reveal a plant hidden by the plan date (shows its layer): `set_layer_property`. **Routed (#826 group B1)**: one `bind_action`; `_show_layer` runs `set_layer_property` with the app's context.
- `ui/dialogs/welcome_dialog.py:152, 181, 188, 196, 222`, `ui/dialogs/season_manager_dialog.py:95`, `ui/widgets/template_gallery.py:53`: clear the recent list, new, open, open a season, open a template, the start-up switch: `clear_recent_plans`, `new_plan`, `open_plan`, `new_plan_from_template`, `set_app_setting`. **Routed (#826 group B1)**: all declared; Clear Recent and the switch run their operations in the dialog.
- `ui/dialogs/preferences_dialog.py:533` (Save) and `ui/widgets/update_bar.py:152` (Skip this version): settings written directly: `set_app_setting` (the keys and Agent API switches among them stay never exposed). **Routed (#826 group B1)**: Save is declared `op="set_app_setting"` and stores the frost, overdue, touch and 3D settings through it; the API keys and the Agent API switches it also writes stay direct (group D, never exposed). Skip this version runs `set_app_setting(skipped_version)`.
- `ui/dialogs/shopping_list_dialog.py:159` and `ui/views/harvest_view.py:79`: CSV exports written by the dialog: `export_csv`. **Group B3: routed** (`op="export_csv"`); the agent's shopping-list CSV now leaves out the rows ticked Have, as the dialog did; the Harvest view gets the app's context.
- `ui/view3d/tour_dialog.py:494, 497, 500`: Save Video, Save PNG Sequence and Cancel: `record_3d_tour`, `cancel_3d_recording`. **Group B3: left counted** (#1158): `record_3d_tour` takes no date or time range, saved tour or video quality, and the dialog owns the recorder's progress signals; Cancel stops the dialog's own run (the same `recorder.cancel()` the operation reaches) and waits with them.
- `ui/dialogs/harvest_log_dialog.py:179`, `pest_log_dialog.py:172`, `journal_note_dialog.py:110`: Attach photo copies the file into the plan folder at once; the operations take `photo_file` and store it themselves. **Group B3: routed** (`op=` `add_harvest_record`, `add_pest_log`, `add_journal_note`): the copy is `records.attach_photo`, the operations' own check and copy, still made at attach time; a file that is no readable image is now refused.

No operation (a parity gap, or a write never offered to an agent).

- `ui/dialogs/shopping_list_dialog.py:163`: the shopping list as PDF (`export_pdf` writes the plan report only).
- `ui/dialogs/connect_ai_assistant_dialog.py:240`: Add to an AI client writes that client's config file (never exposed).
- `ui/dialogs/preferences_dialog.py:381, 424, 448`: the Agent API switches (reading the token creates and stores one) and Regenerate token (never exposed, section 8.19): group D, must stay (#826 group B1).
- `ui/view3d/workspace.py:1019, 1028`: the renderer compatibility switches write the flag file for the next start.
- `ui/widgets/update_bar.py:147`: Download and install the update (a process, not plan data).
- `core/tools/chamfer_tool.py:70` (D), `fillet_tool.py:88` (R), `ui/widgets/constraint_toolbar.py:204` (the Fillet and Chamfer buttons: arming either opens the same prompt), `ui/canvas/plant_grid_tool.py:336` (the rows-and-columns button): the tool's memory in the settings (group D's `NOT_A_CHOICE`).
- `ui/widgets/category_toolbar.py:83`: the Ctrl+F `QShortcut` (focuses the search field; its `activated` connection is declared view_only, but `binding.py` has no helper for a `QShortcut` construction).

A blind spot of G7: a key compared by its typed text is neither counted nor declared. The
canvas's bare-letter tool shortcuts (`ui/canvas/canvas_view.py`, `CanvasView.keyPressEvent`,
each tool's `shortcut` against `event.text()`) arm a tool that way; the hole is planted as an
`xfail(strict=True)` test and listed in section 8.38's known holes.

Not sure it is view-only, so left counted.

- `app/application.py:584, 587` (Exit): closing the window can save through the unsaved-changes prompt (`_save_to_file`, which runs `save_plan` since #826 group B1; Exit itself has no operation).

Declared, with a judgement worth a second look: `ui/widgets/unit_spin_box.py:119` (Return in
a unit field is view-only; the field's owner writes on `editingFinished`, counted there),
`ui/views/planting_calendar_view.py:1049-1054` and the bed menu's soil, pest and harvest entries
(`op=` for a handler that runs the operation's shared body after its own input:
`apply_propagation_steps`, `add_soil_record`, `add_pest_record`, `add_harvest_record`, as the
Garden menu's "Set default soil test" already was), Preferences (view-only: its Save is the
counted write; the handler only applies the settings to the running app), and the online plant
search (view-only: it spends the user's quota but writes nothing).

## Group B (#826)

Burnt down on 2026-12-02 (#826 group B pull request) in three areas merged into one branch:
B1 (the window's File, layer, succession, weather and update handlers, the Layers panel, the
Tasks tab, the Welcome and Preferences dialogs, the sun toolbar's hidden-plant menu), B2 (the
Properties panel, Plant Details, the canvas items' menus, the species helpers) and B3 (the
arrow-key nudge, the CSV exports, Attach Photo). Of the 85 G1/G2 sites, 63 now run their
operation, 21 moved to group D and one is left counted. G1 constructions went from 52 to 34,
G1 pushes from 59 to 26, G2 writes from 47 to 34; the G7 section from 134 actions and
connections and 12 key tables to 42 and 11, with 92 declarations added (91 `op=`, 1
`view_only=`). One operation and tool is new, `set_objects_layer` (FR-AGENT-99): 219 tools
with editing on. The policy calls are recorded in the ADR-084 group B addendum.

This pull request is part of #1162 (the File menu's declarations claimed a parity the
handlers did not have). Open, Open Recent, Save and Save As now run `open_plan` and
`save_plan`; New, New from example and New from template already ran `new_plan` and
`new_plan_from_template`. Each entry has a test that it ends where the tool ends:
`tests/integration/test_file_menu_equivalence.py` (Open, Open Recent, Save, Save As, the
document read back from the file and the live plan after an open) and
`tests/integration/test_agent_file_actions.py` (New, the template entries). Nothing of
#1162's request remains open in code; the window's own `ProjectManager` calls inside the one
document path stay as owner decision 14 below, which #1162 does not ask for.

### Owner decisions (group B)

The coordinator and the area agents made these calls under the owner's authorisation of the
autonomous #826 run; each is open to the owner's overruling.

Policy calls that change what the user or an agent sees:

1. A locked layer is not deleted from the Layers panel either; the user unlocks it first
   (before: the panel deleted it and moved its objects to a replacement layer).
2. Renaming a layer to its own name, and any other request that changes nothing, is silent in
   the GUI (the operation's coded `unchanged` refusal).
3. A live slider (layer opacity) previews; the commit runs the operation with the drag's
   start as the old value, one undo step.
4. Plant Details' spin drags still merge into one undo step: each tick runs
   `set_plant_details`, and its step is folded into the gesture's first and discarded.
5. The GUI-only keywords keep the GUI's reach and no tool passes them: `GUI_ONLY_KWARGS` in
   `core/operations.py` is the one list, and gate G4 fails a tool that passes one. The
   drawing/panel-only optional keywords added later (`snap_contexts`, `panel_edit`,
   `plant_category`, `item_type`, `clamp_to_canvas`) stay outside that label-gated list
   until #1176 PR (B) and are guarded by tests in `test_agent_parity_tools.py`.
6. Find & Replace's layer Apply skips a match inside a group or on a locked layer and says how
   many it skipped (before: it moved them); when every match is already on the layer it adds
   no undo step (before: an empty one).
7. The agent's `export_csv(kind="shopping_list")` leaves out the rows ticked "Have", as the
   dialog's export did and as `set_shopping_item`'s description promised (before: the tool
   wrote them). The tool's name, parameters and description are unchanged.
8. The shopping list's and the Harvest tab's Export CSV now write through `export_csv`, which
   gives the file the `.csv` suffix (`resolve_export_path`): a name typed with another suffix
   is saved as `.csv` (before: the dialogs wrote the name as typed).
9. Attach Photo refuses a file that is not a readable image (the record operations' own
   check).
10. The arrow-key nudge of a top-level selection is `move_objects`: a constraint that reaches
    into a group is refused and a deformable partner keeps its vertex corrections (the nudge
    defects pinned in #825's matrix).
11. The vertex handles' Insert Before/After, Delete Vertex and Add Vertex Here run
    `add_vertex` / `delete_vertex`, so a shape locked in place (FIXED) is refused there with
    its own text (before: the menus edited it). Each refusal has its own text
    (`geometry.VERTEX_MENU_CODES`).
12. `set_succession_plan(plan=)` stores the dialog's plan as it is, species outside the
    roster the agent's entry builder accepts included; the agent stays held to the roster.
13. Smaller GUI changes from B1's routing: a layer, task or bed removed while its control was
    open is said in words; File > Open refuses a missing path before the load; Preferences
    stores its settings at Save; Save ends a showcase inside the operation, after the file is
    written, and an error there is logged, not reported as a failed save.

Sites moved to group D or left counted, each waiting for a decision:

14. The document path's `ProjectManager.new_project`, `set_season` and `load` stay in the
    window (`_new_project_document`, `_load_project_file`): move them into the operations with
    before and after hooks, or keep them.
15. `main.py`'s `--benchmark-startup` switch (not a user action).
16. The Properties panel's Position and Size fields: **routed (#1255)**. Position runs
    `set_object_position(frame="geometric_top_left")` and moves like a drag (carries a bed's
    plants, relinks a planted bed edge and solves constraints); Size runs
    `resize_object(panel_edit=True)`, keeping the panel's anchor and live-constraint solve in
    one undo step. Only the Name and text-content live edits stay registered at commit
    (group D, owner decision #1177); the diameter/width/height/radii fields are routed.
17. Plant Details' species fields: ADR-084 answered #816's option (c) with "no tool edits a
    placed plant's species fields"; routing needs that reversed and a new operation.
18. The drawing tools' handover (`RectangleTool`, `CircleTool`, `EllipseTool`,
    `PolygonTool`, `ArcTool`'s fallback), the plant drop and the polyline auto-constraints:
    **routed (#1258, #1179, #1259)** through `create_object` / `place_plant` (including
    the Garden Bed polygon, which `create_object` now supports for `GARDEN_BED` with
    `points`). `CanvasView.add_item` / `add_cancellable_item` remain for the Text and
    Callout placement pair and stay honestly counted; their cancellation and Esc keys
    remain the annotation owner decision.
19. The drill-down nudge and body drag of one group member: **routed (#1256)** to
    `move_object` (with the operation's bed-link reconcile and constrained preflight).
20. The Camera Tour dialog's Save Video, Save PNG Sequence and Cancel (left counted, #1158):
    `record_3d_tour` takes no date or time range, saved tour or quality.
21. The Properties panel's live edits (Name, text content) stay registered at commit
    (G7 counted, group D: a live preview); the diameter/width/height/radii fields now run
    `resize_object(panel_edit=True)` (#1255).
22. Preferences' API keys and Agent API switches stay direct writes (group D, never exposed
    to an agent, section 8.19); Save stores the other settings through `set_app_setting`.
23. `delete_layer` does not refuse a locked REPLACEMENT layer, so an agent can move a layer's
    objects onto one (the panel checks it); closing that gap changes an existing tool.

24. The live-edit commit helpers under `ui/operations/` that no `@operation` reaches (P1-9,
    #1176; the baseline's `G1_operation_sites`): three sites remain -
    `records.journal_delete_commands::DeleteJournalNoteCommand` and
    `objects.execute_combined`'s `CompoundCommand` and `execute`. `execute_combined` is
    called only by the image-only selection branch in `CanvasView._finalize_drag_move`;
    `_update_plant_bed_relationships` executes each link command directly through
    `self._command_manager.execute`, and `apply_object_move` executes directly rather
    than through `execute_combined`. **Routed by #1255/#1256:**
    `constrained.register_live_edit_with_solve` is reached by
    `resize_object(panel_edit=True)` and `objects.bed_link_command` by
    `reconcile_bed_membership_command`. `curve_edits.register_curve_edit` was **routed and
    deleted by #1257** (the curve handle now runs `set_curve_geometry`).
    Nested closures are part of their enclosing function
    for the scan (`plan_vertex_edit.release`, `_library_writer.write`), so they are not sites.

`build_species_command` (B2), the builder `set_species`, `apply_species_record` and
`replace_species` share, moved to group D's shared builders: no decision waits on it.

## Sites (G1/G2)

### A. Data-changing sites with NO operation: 16 sites (burnt down)

Each site below now calls an operation; the lines are as measured, before the change.

| Action | Operation and tool | FR |
|---|---|---|
| Set North Orientation | `set_north_orientation` (+ the read `get_north_orientation`) | FR-AGENT-94 |
| Saved camera tours | `save_camera_tour`, `rename_camera_tour`, `delete_camera_tour` (+ the read `list_camera_tours`) | FR-AGENT-95 |
| Reference points | `create_reference_point`, `edit_reference_point` | FR-AGENT-96 |
| Plant Grid commit | `create_plant_grid` | FR-AGENT-97 |
| Unit profile | `set_app_setting` with `unit_preset` and the six `unit_*` rows | FR-AGENT-98 |

- `app/application.py:6142` G1 `execute` in `GardenPlannerApp._on_set_north_orientation`: Set North Orientation: no operation writes `north_angle_deg`
- `app/application.py:6143` G1 `SetPlanNorthCommand` in `GardenPlannerApp._on_set_north_orientation`: Set North Orientation: no operation writes `north_angle_deg`
- `ui/canvas/plant_grid_tool.py:682` G1 `CreateItemsCommand` in `PlantGridTool._commit`: Plant Grid tool: no operation creates a grouped grid of plants
- `ui/canvas/plant_grid_tool.py:685` G1 `CompoundCommand` in `PlantGridTool._commit`: Plant Grid tool: no operation creates a grouped grid of plants
- `ui/canvas/plant_grid_tool.py:685` G1 `GroupCommand` in `PlantGridTool._commit`: Plant Grid tool: no operation creates a grouped grid of plants
- `ui/canvas/plant_grid_tool.py:686` G1 `execute` in `PlantGridTool._commit`: Plant Grid tool: no operation creates a grouped grid of plants
- `ui/dialogs/preferences_dialog.py:727` G2 `AppSettings.unit_profile=` in `PreferencesDialog._save_and_accept`: measurement units: `NOT_A_CHOICE`, no tool yet
- `ui/reference_points.py:413` G1 `execute` in `place_reference_point`: place a reference point (its dialog): no operation creates one
- `ui/reference_points.py:414` G1 `CreateItemCommand` in `place_reference_point`: place a reference point (its dialog): no operation creates one
- `ui/reference_points.py:459` G1 `execute` in `edit_reference_point`: edit a reference point: no operation
- `ui/view3d/workspace_capture.py:809` G1 `SaveCameraTourCommand` in `WorkspaceCaptureCoordinator.save_tour`: save a camera tour to the plan: no operation (ADR-084 #835: 'not offered')
- `ui/view3d/workspace_capture.py:809` G1 `execute` in `WorkspaceCaptureCoordinator.save_tour`: save a camera tour to the plan: no operation (ADR-084 #835: 'not offered')
- `ui/view3d/workspace_capture.py:813` G1 `RenameCameraTourCommand` in `WorkspaceCaptureCoordinator.rename_tour`: rename a saved camera tour: no operation
- `ui/view3d/workspace_capture.py:813` G1 `execute` in `WorkspaceCaptureCoordinator.rename_tour`: rename a saved camera tour: no operation
- `ui/view3d/workspace_capture.py:817` G1 `DeleteCameraTourCommand` in `WorkspaceCaptureCoordinator.delete_tour`: delete a saved camera tour: no operation
- `ui/view3d/workspace_capture.py:817` G1 `execute` in `WorkspaceCaptureCoordinator.delete_tour`: delete a saved camera tour: no operation

### B. Operation exists; routing needs a policy decision or GUI refusal texts: 85 sites (burnt down: 63 routed, 21 moved to D, 1 left)

- `app/application.py:2530` G2 `AppSettings.skipped_version=` in `GardenPlannerApp._on_skip_version`: set_app_setting(skipped_version) **Routed (#826 group B1)**: set_app_setting.
- `app/application.py:3170` G2 `ProjectManager.set_plan_weather` in `GardenPlannerApp._store_plan_weather`: set_3d_weather **Routed (#826 group B1)**: the write moved into `set_3d_weather`; the window's `weather_chosen` listener is gone.
- `app/application.py:3401` G2 `ProjectManager.save` in `GardenPlannerApp._save_to_file`: save_plan **Routed (#826 group B1)**: save_plan.
- `app/application.py:5231` G1 `execute` in `GardenPlannerApp._on_layer_add_requested`: create_layer **Routed (#826 group B1)**: create_layer.
- `app/application.py:5232` G1 `AddLayerCommand` in `GardenPlannerApp._on_layer_add_requested`: create_layer **Routed (#826 group B1)**: create_layer.
- `app/application.py:5277` G1 `execute` in `GardenPlannerApp._on_layer_renamed`: rename_layer (the op refuses an unchanged name with a code-less ValueError) **Routed (#826 group B1)**: rename_layer (`unchanged` is now a coded refusal, silent in the GUI).
- `app/application.py:5278` G1 `RenameLayerCommand` in `GardenPlannerApp._on_layer_renamed`: rename_layer (the op refuses an unchanged name with a code-less ValueError) **Routed (#826 group B1)**: rename_layer.
- `app/application.py:5307` G1 `execute` in `GardenPlannerApp._on_layer_deleted`: delete_layer (POLICY: the op refuses a locked layer, the panel deletes it) **Routed (#826 group B1)**: delete_layer (a locked layer is refused in the GUI too).
- `app/application.py:5308` G1 `DeleteLayerCommand` in `GardenPlannerApp._on_layer_deleted`: delete_layer (POLICY: the op refuses a locked layer, the panel deletes it) **Routed (#826 group B1)**: delete_layer.
- `app/application.py:5327` G1 `execute` in `GardenPlannerApp._on_layer_visibility_change_requested`: set_layer_property(visible) **Routed (#826 group B1)**: set_layer_property(visible).
- `app/application.py:5328` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_visibility_change_requested`: set_layer_property(visible) **Routed (#826 group B1)**: set_layer_property(visible).
- `app/application.py:5349` G1 `execute` in `GardenPlannerApp._on_layer_lock_change_requested`: set_layer_property(locked) **Routed (#826 group B1)**: set_layer_property(locked).
- `app/application.py:5350` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_lock_change_requested`: set_layer_property(locked) **Routed (#826 group B1)**: set_layer_property(locked).
- `app/application.py:5372` G1 `execute` in `GardenPlannerApp._on_layer_opacity_committed`: set_layer_property(opacity) (live slider, old value snapshotted) **Routed (#826 group B1)**: set_layer_property(opacity, `previous_opacity`).
- `app/application.py:5373` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_opacity_committed`: set_layer_property(opacity) (live slider, old value snapshotted) **Routed (#826 group B1)**: set_layer_property(opacity, `previous_opacity`).
- `app/application.py:6357` G1 `SetSuccessionPlanCommand` in `GardenPlannerApp._open_succession_plan_dialog`: set_succession_plan **Routed (#826 group B1)**: set_succession_plan (`plan`, the dialog's result).
- `app/application.py:6358` G1 `execute` in `GardenPlannerApp._open_succession_plan_dialog`: set_succession_plan **Routed (#826 group B1)**: set_succession_plan (`plan`).
- `app/application.py:6550` G1 `execute` in `GardenPlannerApp._on_journal_notes_batch_delete`: delete_journal_note (one note per call; the GUI deletes a batch in one step) **Routed (#826 group B1)**: deleted: the app always sets the view's journal command factory, so this fallback slot was never reached in the app.
- `core/auto_constraint.py:108` G1 `AddConstraintCommand` in `emit_for_polyline`: add_constraint (auto-constraints while drawing). **Routed (#1259):** `commands_for_polyline` builds the same command objects without running them, and `create_object` runs them with the create in one `CompoundCommand` — one gesture, one undo step (see the group D note below).
- `core/auto_constraint.py:117` G1 `execute` in `emit_for_polyline`: add_constraint (auto-constraints while drawing). **Routed (#1259)**: `emit_for_polyline` is gone; `commands_for_polyline` builds the commands and `create_object` runs them (`G1_stack_calls.execute` fell 9 -> 8).
- `ui/canvas/canvas_view.py:1030` G1 `CreateItemCommand` in `CanvasView.add_item`: create_object (drawing tools hand over a built item). **Still counted (#1258):** the shape drawing tools now call `create_object` directly, but `add_item` remains the Text/Callout placement handover (owner decision); no shared create-command helper hides it.
- `ui/canvas/canvas_view.py:1031` G1 `execute` in `CanvasView.add_item`: create_object (drawing tools hand over a built item). **Still counted (#1258)**, as above.
- `ui/canvas/canvas_view.py:1054` G1 `CreateItemCommand` in `CanvasView.add_cancellable_item`: create_object. **Still counted (#1258)** for Text/Callout empty-placement cancellation.
- `ui/canvas/canvas_view.py:1055` G1 `execute` in `CanvasView.add_cancellable_item`: create_object. **Still counted (#1258)**, as above.
- `ui/canvas/canvas_view.py:2721` G1 `CreateItemCommand` in `CanvasView._create_plant_item_at_scene_pos`: create_object (plant drop). Group B3: moved to group D
- `ui/canvas/canvas_view.py:2722` G1 `execute` in `CanvasView._create_plant_item_at_scene_pos`: create_object (plant drop). Group B3: moved to group D
- `ui/canvas/canvas_view.py:4158` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained). **Routed (#1256):** the drill-down nudge calls `move_object` in the member's group frame (scene delta mapped by the operation, PF-CAN-70); the drill-down arrow keys declare `op="move_object"`.
- `ui/canvas/canvas_view.py:4188` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained). **Group B3: routed**: the top-level nudge is `move_objects` (`CanvasView._nudge_through_operation`)
- `ui/canvas/canvas_view.py:4195` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained). **Group B3: routed**, as the line above
- `ui/canvas/items/circle_item.py:82` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer` (`layers.move_items_to_layer`).
- `ui/canvas/items/circle_item.py:85` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer`.
- `ui/canvas/items/garden_item.py:2039` G1 `MoveToLayerCommand` in `GardenItemMixin._dispatch_move_to_layer`: set_object_layer **Routed (group B2):** `set_objects_layer`, a NEW operation and tool (the menu moves the whole selection in one step); the menu still offers a locked layer (`onto_locked`, GUI-only).
- `ui/canvas/items/garden_item.py:2041` G1 `execute` in `GardenItemMixin._dispatch_move_to_layer`: set_object_layer **Routed (group B2):** `set_objects_layer`.
- `ui/canvas/items/garden_item.py:2135` G1 `execute` in `GardenItemMixin._dispatch_arrange`: arrange_object / arrange_objects **Routed (group B2):** `selection.arrange_items`, the body `arrange_objects` and the canvas's `arrange_selected` share.
- `ui/canvas/items/polygon_item.py:139` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer` (`layers.move_items_to_layer`).
- `ui/canvas/items/polygon_item.py:142` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer`.
- `ui/canvas/items/rectangle_item.py:79` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer` (`layers.move_items_to_layer`).
- `ui/canvas/items/rectangle_item.py:82` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog) **Routed (group B2):** `set_objects_layer`.
- `ui/dialogs/preferences_dialog.py:738` G2 `AppSettings.frost_warning_orange_c=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:739` G2 `AppSettings.frost_warning_red_c=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:740` G2 `AppSettings.notify_overdue_tasks_on_startup=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:741` G2 `AppSettings.touch_gestures_enabled=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:745` G2 `AppSettings.view3d_quality=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:746` G2 `AppSettings.view3d_reduced_motion=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/preferences_dialog.py:747` G2 `AppSettings.view3d_sky_model=` in `PreferencesDialog._save_and_accept`: set_app_setting **Routed (#826 group B1)**: set_app_setting.
- `ui/dialogs/welcome_dialog.py:308` G2 `AppSettings.clear_recent_files` in `WelcomeDialog._on_clear_recent`: clear_recent_plans **Routed (#826 group B1)**: clear_recent_plans.
- `ui/dialogs/welcome_dialog.py:315` G2 `AppSettings.show_welcome_on_startup=` in `WelcomeDialog._on_checkbox_changed`: set_app_setting(show_welcome_on_startup) **Routed (#826 group B1)**: set_app_setting.
- `ui/panels/find_replace_panel.py:273` G1 `MoveToLayerCommand` in `FindReplacePanel._on_apply_layer`: set_object_layer (several items, one step) **Routed (#826 group B, at integration)**: `set_objects_layer`.
- `ui/panels/find_replace_panel.py:276` G1 `execute` in `FindReplacePanel._on_apply_layer`: set_object_layer (several items, one step) **Routed (#826 group B, at integration)**: `set_objects_layer`.
- `ui/panels/plant_database_panel.py:991` G1 `execute` in `PlantDatabasePanel._push_or_merge_species_cmd`: set_plant_details (merges keystrokes into one step) **Moved to group D (group B2, owner decision):** a placed plant's SPECIES fields have no operation: ADR-084 answers #816's option (c) with "no tool edits a placed plant's species fields"; routing needs that decision reversed and a new operation. The keystroke merge stays.
- `ui/panels/plant_database_panel.py:1018` G1 `execute` in `PlantDatabasePanel._push_or_merge_instance_cmd`: set_plant_details **Routed (group B2):** `set_plant_details`; a spin drag's ticks still merge into one step (policy 4): each tick runs the operation, and its step is folded into the gesture's first (`PlantInstanceEditCommand.absorb_applied`) and taken off with `CommandManager.discard`, which writes nothing.
- `ui/panels/plant_database_panel.py:1159` G1 `PlantSpeciesEditCommand` in `PlantDatabasePanel._on_field_changed`: set_plant_details **Moved to group D (group B2, owner decision):** species fields, as at line 991.
- `ui/panels/plant_database_panel.py:1190` G2 `ProjectManager.mark_dirty` in `PlantDatabasePanel._on_field_changed`: set_plant_details **Moved to group D (group B2, owner decision):** species fields, as at line 991.
- `ui/panels/plant_database_panel.py:1629` G2 `ProjectManager.mark_dirty` in `PlantDatabasePanel._update_instance_metadata`: set_plant_details **Routed (group B2):** removed: the operation's step marks the plan dirty (`stack_changed`).
- `ui/panels/properties_panel.py:694` G1 `execute` in `PropertiesPanel._commit_edit`: set_object_properties **Routed (group B2):** `set_object_properties` (`properties.edit_item_properties`); `unchanged` is silent.
- `ui/panels/properties_panel.py:1148` G1 `SetParentBedCommand` in `PropertiesPanel._do_unlink`: set_parent_bed **Routed (group B2):** `set_parent_bed` (the panel passes the GUI-only `allow_group_member`: its Unlink shows for a drilled-down member too).
- `ui/panels/properties_panel.py:1151` G1 `execute` in `PropertiesPanel._do_unlink`: set_parent_bed **Routed (group B2):** `set_parent_bed`.
- `ui/panels/properties_panel.py:1205` G1 `execute` in `PropertiesPanel._do_arrange`: arrange_object **Routed (group B2):** `selection.arrange_items` (the body of `arrange_objects`).
- `ui/panels/properties_panel.py:1795` G1 `execute` in `PropertiesPanel._on_object_height_changed`: set_object_height **Routed (group B2):** `set_object_properties` with `object_height_cm` (the row `set_object_height` writes; the panel's 0 is "Auto").
- `ui/panels/properties_panel.py:2001` G1 `execute` in `PropertiesPanel._on_frost_protection_changed`: set_object_properties **Routed (group B2):** `set_object_properties`.
- `ui/panels/properties_panel.py:2010` G1 `execute` in `PropertiesPanel._on_spacing_changed`: set_object_properties **Routed (group B2):** `set_object_properties`.
- `ui/panels/properties_panel.py:2210` G1 `execute` in `PropertiesPanel._run_text_edit`: set_object_properties **Routed (group B2):** `set_object_properties`.
- `ui/panels/properties_panel.py:2692` G1 `AlignItemsCommand` in `PropertiesPanel._on_position_changed`: align_objects / move_objects **Routed (#1255):** `PropertiesPanel._on_position_changed` runs `set_object_position(frame="geometric_top_left")`; the bed carries its plants and a plant crossing a bed edge relinks in the same one undo step (see `tests/integration/test_properties_position_routing.py`).
- `ui/panels/properties_panel.py:2700` G1 `execute` in `PropertiesPanel._on_position_changed`: align_objects / move_objects **Routed (#1255):** shared `set_object_position` body.
- `ui/panels/properties_panel.py:2705` G1 `MoveItemsCommand` in `PropertiesPanel._on_position_changed`: align_objects / move_objects **Routed (#1255):** shared `set_object_position` body.
- `ui/panels/properties_panel.py:2707` G1 `execute` in `PropertiesPanel._on_position_changed`: align_objects / move_objects **Routed (#1255):** shared `set_object_position` body.
- `ui/panels/property_edits.py:42` G1 `execute` in `PropertyEdits._run`: set_object_properties **Routed (group B2):** `set_object_properties` (`properties.edit_item_properties`).
- `ui/panels/property_edits.py:139` G1 `MoveToLayerCommand` in `PropertyEdits._change_layer_id`: set_object_layer **Routed (group B2):** `set_objects_layer` (`layers.move_items_to_layer`).
- `ui/panels/property_edits.py:140` G1 `execute` in `PropertyEdits._change_layer_id`: set_object_layer **Routed (group B2):** `set_objects_layer`.
- `ui/plant_lifetime.py:22` G1 `execute` in `change_lifetime_date`: set_plant_details **Routed (group B2):** `set_plant_details` (`properties.edit_plant_details`).
- `ui/plant_species_assignment.py:239` G1 `ApplySpeciesCommand` in `build_species_command`: set_species / apply_species_record **Moved to group D (group B2), a shared builder:** `build_species_command` is the shared builder of `set_species`, `apply_species_record` and `replace_species` (as `geometry_apply`'s builders are).
- `ui/plant_species_assignment.py:287` G1 `execute` in `apply_species_to_item`: set_species **Routed (group B2):** `apply_species_record` (the helper now runs the operation; `set_species` builds and executes its own command). Load and Create Custom Plant run it too.
- `ui/plant_traits.py:44` G1 `execute` in `change_trait`: set_plant_details **Routed (group B2):** `set_plant_details` (`properties.edit_plant_details`).
- `ui/views/tasks_view.py:495` G1 `DeleteManualTaskCommand` in `TasksView._delete_manual`: delete_manual_task **Routed (#826 group B1)**: delete_manual_task.
- `ui/views/tasks_view.py:497` G1 `execute` in `TasksView._delete_manual`: delete_manual_task **Routed (#826 group B1)**: delete_manual_task.
- `ui/views/tasks_view.py:508` G1 `EditManualTaskCommand` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows) **Routed (#826 group B1)**: edit_manual_task (`allow_untitled`).
- `ui/views/tasks_view.py:510` G1 `AddManualTaskCommand` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows) **Routed (#826 group B1)**: add_manual_task (`allow_untitled`).
- `ui/views/tasks_view.py:513` G1 `execute` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows) **Routed (#826 group B1)**: add_manual_task / edit_manual_task.
- `ui/widgets/sun_sim_toolbar.py:745` G1 `SetLayerPropertyCommand` in `SunSimToolbar._reveal`: set_layer_property(visible) (reveals a hidden layer) **Routed (#826 group B1)**: set_layer_property(visible).
- `ui/widgets/sun_sim_toolbar.py:745` G1 `execute` in `SunSimToolbar._reveal`: set_layer_property(visible) (reveals a hidden layer) **Routed (#826 group B1)**: set_layer_property(visible).

### D. Allowed by design / must stay: 93 sites (73, plus 21 from group B, less `run_property`)

Moved here by group B3 (#826; owner decision items, the agent's call under the autonomous run):

- `ui/canvas/canvas_view.py` (`add_item`, `add_cancellable_item`) with the drawing tools' Return/Enter and Text/Callout Esc keys: **Routed (#1258)** for `RectangleTool`, `CircleTool`, `EllipseTool`, `PolygonTool` (including the Garden Bed polygon; `GARDEN_BED` with `points` is accepted by `creates`) and `ArcTool`'s collinear fallback - each calls `create_object`, and every registered shape tool is tested. `add_item` / `add_cancellable_item` remain the Text/Callout placement pair and stay honestly counted (G1 constructions `CreateItemCommand` 2; G1 stack calls `execute` 2); a `ValueError` from the operation is logged and shown in the status bar. The polyline commits through `create_object` with its snap constraints (#1259); the plant drop uses `place_plant` (#1179). The Text and Callout tools' empty-placement cancellation and Esc keys remain the annotation owner decision (`create_text` takes the finished text).
- `ui/canvas/canvas_view.py:2725, 2726` (`_create_plant_item_at_scene_pos`, the plant drop): **Routed (#1179)**: now calls the `place_plant` operation (`ui/operations/objects.py`), lowering G1 in `canvas_view.py` and unifying gallery/Plant Lists drops with the `place_plant` MCP tool.
- `core/auto_constraint.py:108, 117` (`emit_for_polyline`): **Routed (#1259)**: part of drawing a polyline, with no conflict scan and no solve (the vertex sits on the snap point). `commands_for_polyline` builds the commands and `create_object` runs them with the create in ONE `CompoundCommand`; the regression test measured depth 2 before the change and 1 after.

- `app/application.py:2902` G2 `ProjectManager.new_project` in `GardenPlannerApp._new_project_document`: the one document path `new_plan` / `open_plan` / `new_plan_from_template` call back into (`OpContext.new_document` / `load_project_file`); every GUI entry runs the operation since #826 group B1, but the manager call sits among the window's rewiring (owner decision: move it into the operation with before/after hooks, or keep it here)
- `app/application.py:2908` G2 `ProjectManager.set_season` in `GardenPlannerApp._new_project_document`: the one document path `new_plan` / `open_plan` / `new_plan_from_template` call back into (`OpContext.new_document` / `load_project_file`); every GUI entry runs the operation since #826 group B1, but the manager call sits among the window's rewiring (owner decision: move it into the operation with before/after hooks, or keep it here)
- `app/application.py:3096` G2 `ProjectManager.load` in `GardenPlannerApp._load_project_file`: the one document path `new_plan` / `open_plan` / `new_plan_from_template` call back into (`OpContext.new_document` / `load_project_file`); every GUI entry runs the operation since #826 group B1, but the manager call sits among the window's rewiring (owner decision: move it into the operation with before/after hooks, or keep it here)
- `app/application.py:3098` G2 `ProjectManager.load` in `GardenPlannerApp._load_project_file`: the one document path `new_plan` / `open_plan` / `new_plan_from_template` call back into (`OpContext.new_document` / `load_project_file`); every GUI entry runs the operation since #826 group B1, but the manager call sits among the window's rewiring (owner decision: move it into the operation with before/after hooks, or keep it here)
- `main.py:617` G2 `AppSettings.show_welcome_on_startup=` in `main`: not a user action: a `--benchmark-startup` run turns the Welcome dialog off in its throwaway test-mode settings before any window or operation context exists (#826 group B1)
- `app/application.py:1900` G2 `ProjectManager.mark_dirty` in `GardenPlannerApp._setup_central_widget`: dirty flag hook
- `app/application.py:2661` G2 `ProjectManager.load` in `GardenPlannerApp._load_recovery_file`: autosave recovery
- `app/application.py:2670` G2 `ProjectManager.mark_dirty` in `GardenPlannerApp._load_recovery_file`: autosave recovery
- `app/application.py:3944` G2 `UiStateStore.save_geometry` in `GardenPlannerApp._save_ui_state`: window state
- `app/application.py:3945` G2 `UiStateStore.save_splitter` in `GardenPlannerApp._save_ui_state`: window state
- `app/application.py:5395` G2 `ProjectManager.mark_dirty` in `GardenPlannerApp._on_layer_auto_unhidden`: side effect of the scene auto-unhiding a layer
- `core/commands.py:827` G1 `register_applied` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:836` G1 `register_applied` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:840` G1 `ReconcileBedMembershipCommand` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:844` G1 `ReconcileBedMembershipCommand` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:847` G1 `CompoundCommand` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:847` G1 `register_applied` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:849` G1 `register_applied` in `register_applied_with_membership`: shared builder (the undo path's own helper)
- `core/commands.py:1178` G1 `GuildMembershipCommand` in `DeleteItemsCommand.execute`: inside a command
- `core/commands.py:1871` G1 `RemoveConstraintCommand` in `_capture_and_remove_constraints`: shared builder
- `core/guild_commands.py:43` G1 `CreateItemsCommand` in `InsertGuildCommand.__init__`: inside a command
- `core/guild_commands.py:44` G1 `GuildMembershipCommand` in `InsertGuildCommand.__init__`: inside a command
- `core/guild_commands.py:117` G1 `InsertGuildCommand` in `prepare_guild`: shared builder (insert_guild calls it)
- `core/guild_commands.py:145` G1 `GuildMembershipCommand` in `remove_membership`: shared builder
- `core/project.py:1137` G2 `AppSettings.add_recent_file` in `ProjectManager.save`: lifecycle internal (recent list)
- `core/project.py:1414` G2 `AppSettings.add_recent_file` in `ProjectManager.load`: lifecycle internal (recent list)
- `core/project.py:1720` G2 `PlantLibrary.import_from_dict` in `ProjectManager._sync_custom_plants`: lifecycle internal (load)
- `core/tools/chamfer_tool.py:89` G2 `AppSettings.chamfer_last_distance_cm=` in `ChamferTool._prompt_for_distance`: tool memory (NOT_A_CHOICE)
- `core/tools/fillet_tool.py:107` G2 `AppSettings.fillet_last_radius_cm=` in `FilletTool._prompt_for_radius`: tool memory (NOT_A_CHOICE)
- `services/agent/exports.py:324` G2 `ProjectManager.save` in `save_plan_file`: the save_plan operation's own helper
- `services/shopping_list_service.py:398` G2 `ProjectManager.set_shopping_list_prices` in `ShoppingListService.prune_stale_prices`: service internal
- `services/soil_service.py:381` G2 `ProjectManager.set_soil_test_history` in `SoilService.add_record`: service internal
- `ui/canvas/arrange.py:143` G1 `ArrangeItemsCommand` in `build_arrange_command`: shared builder (arrange_object(s))
- `ui/canvas/canvas_view.py:1140` G2 `ProjectManager.restore_dirty` in `CanvasView.discard_cancellable_placement`: cancelled placement restores the dirty flag
- `ui/canvas/canvas_view.py:4335` G1 `execute` in `CanvasView._finalize_drag_move`: live drag. **Partly routed (#1256):** a lone object drag restores the start and calls `move_object`; a multi-selection drag commits through the shared `move_command` builder and `self._command_manager.execute(command)` and stays counted in `G1_stack_calls.execute` (one of the four).
- `ui/canvas/canvas_view.py:4429` G1 `execute` in `CanvasView._update_plant_bed_relationships`: live drag (bed links at release). **Still counted (#1256):** this test-facing helper runs each `bed_link_command` through `self._command_manager.execute(command)` (the other of the four `execute` sites); it does not call an `@operation`.
- `ui/canvas/canvas_view.py:5729` G1 `execute` in `CanvasView._finish_drill_down_drag`: live drag. **Routed (#1256):** the focused member's drag calls `move_object` (scene delta, `clamp_to_canvas=False`).
- `ui/canvas/canvas_view.py:5730` G1 `MoveItemsCommand` in `CanvasView._finish_drill_down_drag`: live drag. **Routed (#1256)**, as above.
- `ui/canvas/drag_constraints.py:549` G1 `MultiVertexMoveCommand` in `DragConstraints._enforce_after_vertex_drag`: live drag. **Routed (#1257):** `_enforce_after_vertex_drag` now calls `commit_vertex_drag` → `set_vertex`; the construction and push are gone.
- `ui/canvas/drag_constraints.py:554` G1 `register_applied_with_membership` in `DragConstraints._enforce_after_vertex_drag`: live drag. **Routed (#1257):** as above.
- `ui/canvas/geometry_apply.py:436` G1 `MoveVertexCommand` in `build_move_vertex_command`: shared builder (set_vertex)
- `ui/canvas/geometry_apply.py:464` G1 `AddVertexCommand` in `build_add_vertex_command`: shared builder (add_vertex)
- `ui/canvas/geometry_apply.py:504` G1 `DeleteVertexCommand` in `build_delete_vertex_command`: shared builder (delete_vertex)
- `ui/canvas/items/vertex_handles.py:1204` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_move_end`: live drag. **Routed (#1257):** the drag release runs `set_vertex`.
- `ui/canvas/items/vertex_handles.py:1237` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_add`: live handle edit. **Routed (#1257):** the midpoint click and menu run `add_vertex`.
- `ui/canvas/items/vertex_handles.py:1270` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_delete`: live handle edit. **Routed (#1257):** the menu runs `delete_vertex`.
- `ui/canvas/items/vertex_handles.py:2308` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_move_end`: live drag. **Routed (#1257):** as above.
- `ui/canvas/items/vertex_handles.py:2335` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_add`: live handle edit. **Routed (#1257):** as above.
- `ui/canvas/items/vertex_handles.py:2362` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_delete`: live handle edit. **Routed (#1257):** as above.
- `ui/canvas/plant_grid_tool.py:140` G2 `AppSettings.plant_grid_dimensions=` in `PlantGridTool._edit_dimensions`: tool memory (NOT_A_CHOICE)
- `ui/dialogs/preferences_dialog.py:677` G2 `AppSettings.regenerate_agent_api_token` in `PreferencesDialog._on_regenerate_agent_api_token`: never exposed
- `ui/dialogs/preferences_dialog.py:733` G2 `AppSettings.trefle_api_token=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:734` G2 `AppSettings.perenual_api_key=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:735` G2 `AppSettings.permapeople_key_id=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:736` G2 `AppSettings.permapeople_key_secret=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:737` G2 `AppSettings.google_maps_api_key=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:742` G2 `AppSettings.agent_api_enabled=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:743` G2 `AppSettings.agent_api_port=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/dialogs/preferences_dialog.py:744` G2 `AppSettings.agent_api_writes_enabled=` in `PreferencesDialog._save_and_accept`: never exposed
- `ui/object_property_apply.py:570` G1 `ChangePropertyCommand` in `_command`: G3 applicator
- `ui/object_property_apply.py:653` G1 `execute` in `run_property`: G3 applicator. **Deleted (#826 group B2)**: the Show Area and Show Grid entries run `set_object_properties`' applicator; not counted in the 93.
- `ui/object_property_apply.py:669` G1 `register_applied` in `register_live_edit`: G3 applicator, live edit
- `ui/object_property_apply.py:799` G1 `CompoundCommand` in `apply_object_properties`: G3 applicator
- `ui/object_property_apply.py:871` G1 `ChangePropertyCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:884` G1 `ChangeObjectTypeCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:888` G1 `CompoundCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:942` G1 `ChangePropertyCommand` in `trait_command`: G3 applicator
- `ui/object_property_apply.py:1035` G1 `ChangePropertyCommand` in `lifetime_date_command`: G3 applicator
- `ui/object_property_apply.py:1045` G1 `ChangePropertyCommand` in `reference_point_command`: G3 applicator
- `ui/panels/properties_panel.py:2186` G1 `register_applied` in `PropertiesPanel._on_text_content_commit`: live edit registered at commit
- `ui/panels/properties_panel.py:2883` G1 `ResizeItemCommand` in `PropertiesPanel._on_dimension_changed`: live edit registered at commit. **Routed (#1255):** the Size fields run `resize_object(panel_edit=True)`; the panel keeps its anchor and live-constraint solve in the operation's one step (`resize_detached_item` for loose test items).
- `ui/panels/properties_panel.py:2889` G1 `register_applied` in `PropertiesPanel._on_dimension_changed`: live edit registered at commit. **Routed (#1255)**, as above.
- `ui/panels/properties_panel.py:2966` G1 `register_applied` in `PropertiesPanel._on_name_commit`: live edit registered at commit
- `ui/plant_details_apply.py:125` G1 `PlantInstanceEditCommand` in `_instance_edit`: shared builder (set_plant_details)
- `ui/plant_details_apply.py:201` G1 `CompoundCommand` in `plant_details_command`: shared builder (set_plant_details)
- `ui/plant_species_assignment.py:239` G1 `ApplySpeciesCommand` in `build_species_command`: shared builder (set_species, apply_species_record, replace_species; moved here by #826 group B2)
- `ui/view3d/look_controller.py:266` G2 `AppSettings.view3d_auto_level=` in `LookController.keep_level`: app-written (NOT_A_CHOICE)
- `ui/view3d/look_controller.py:269` G2 `AppSettings.view3d_auto_bars=` in `LookController.keep_bars`: app-written (NOT_A_CHOICE)
- `ui/view3d/workspace.py:953` G2 `UiStateStore.save_splitter` in `Workspace.save_state`: window state

## Widened scans of #1176 (2026-12-15)
The owner decision of 2026-12-13 replaced each widened scan's baseline section
under a new name absent from the base, so the bootstrap rule admits the first
PR's keys without a gate exemption or label. The two new sections, with every
key and count, follow. The old `g7` section was removed when `g7_v2` replaced it.

### Final package baseline against master (2026-12-16)
G1 constructions outside `ui/operations/`: 31 -> 27 (19 -> 16 classes;
`MoveItemsCommand`, `AlignItemsCommand` and `ResizeItemCommand` zero;
`CreateItemCommand` stays 2 for `CanvasView.add_item` / `add_cancellable_item`,
equal to master). G1 stack calls: `execute` 8 -> 4 (the two add helpers, the
multi-selection drag and the test-facing `_update_plant_bed_relationships`) and
`register_applied` 8 -> 7. `G1_operation_sites`: 8 -> 3 -
`execute_combined::CompoundCommand` (1), `execute_combined::execute` (1) and the
journal delete helper (1); `execute_combined` is called only by the image-only
selection branch and is no longer reached by any `@operation`. G7
`connect:valueChanged`: 13 -> 6 (all seven panel Position/Size spin boxes bound
by #1255). No existing baseline key rose against master;
`--exemptions-vs-base` passes with labels `[]`.

### G2_flat_writes (P1-12, new sub-scan)
Keys are the receiver/attribute or method counts from `scripts/check_agent_parity.py`
(`_flat_write_key`): attribute stores on plan receivers, `.metadata[...]` stores,
collection mutators on scene/manager attributes, and canvas items writing their
own plan fields. Transient/cache prefixes are excluded only for canvas-item
receivers (`ITEM_ATTRIBUTE_RECEIVERS` or `self`), never for a scene or
project-manager write; `COMMAND_LIFECYCLE` is a tuple the allow-list reader
enumerates, and both lists are label-gated with a parse/growth test. These keys
stay counted as the audit's next routing backlog; no site was routed in this
package.

- `ArcItem._center=`: 2
- `ArcItem._layer_id=`: 1
- `ArcItem._name=`: 1
- `ArcItem._radius=`: 2
- `ArcItem._span_deg=`: 2
- `ArcItem._stack_order=`: 1
- `ArcItem._stroke_color=`: 1
- `ArcItem._stroke_width=`: 1
- `ArcItem._through=`: 2
- `BackgroundImageItem._encoded_png_b64=`: 1
- `BackgroundImageItem._encoded_png_cache_key=`: 1
- `BackgroundImageItem._locked=`: 1
- `BackgroundImageItem._opacity=`: 1
- `BackgroundImageItem._scale_factor=`: 1
- `BezierItem._anchors=`: 1
- `BezierItem._layer_id=`: 1
- `BezierItem._name=`: 1
- `BezierItem._stack_order=`: 1
- `BezierItem._stroke_color=`: 1
- `BezierItem._stroke_width=`: 1
- `CalloutItem._content=`: 2
- `CircleItem._center=`: 2
- `CircleItem._center_label=`: 1
- `CircleItem._diameter_label=`: 1
- `CircleItem._plant_category=`: 1
- `CircleItem._plant_species=`: 1
- `CircleItem._radius=`: 2
- `CircleItem._tint_cache=`: 1
- `GroupItem._drill_down_child=`: 1
- `GroupItem._gesture_pivot=`: 2
- `GroupItem._pivot_initialized=`: 2
- `GroupItem._pivot_state_before=`: 2
- `GroupItem._rotation_angle=`: 1
- `GroupItem._rotation_followers=`: 2
- `GroupItem._rotation_initial_angle=`: 1
- `GroupItem._rotation_plan_active=`: 2
- `HaloTextItem._halo_color=`: 1
- `HaloTextItem._outline=`: 1
- `HaloTextItem._outline_key=`: 1
- `HaloTextItem._screen_offset=`: 1
- `HaloTextItem._stacked_under=`: 1
- `PlanLabelItem._ignores_transformations=`: 2
- `PolylineItem._dense_selected_cache=`: 3
- `PolylineItem._dense_shape_cache=`: 2
- `PolylineItem._dense_stroke_cache=`: 2
- `PolylineItem._lights_cache=`: 1
- `PolylineItem._path_fence_style=`: 1
- `ReferencePointItem._center=`: 1
- `ReferencePointItem._projection_suspended=`: 2
- `ReferencePointItem._radius=`: 1
- `ReferencePointItem.stroke_color=`: 1
- `ReferencePointItem.stroke_width=`: 1
- `SuccessionBadgeItem._ascent=`: 1
- `SuccessionBadgeItem._line_h=`: 1
- `SuccessionBadgeItem._lines=`: 1
- `SunBadgeItem._icon_name=`: 1
- `TextItem._bold=`: 1
- `TextItem._content=`: 2
- `TextItem._italic=`: 1
- `TextItem._text_color=`: 1
- `_project_manager._current_file=`: 1
- `item._center=`: 1
- `item._child_item_ids=`: 1
- `item._dense_sample_pose=`: 2
- `item._dense_sample_scene_rect=`: 2
- `item._dense_sample_zoom=`: 2
- `item._frost_protection_needed=`: 1
- `item._guild_badge=`: 1
- `item._guild_badge_signature=`: 1
- `item._image_id=`: 1
- `item._item_id=`: 7
- `item._metadata=`: 1
- `item._name=`: 1
- `item._parent_bed_id=`: 1
- `item._pivot_initialized=`: 1
- `item._radius=`: 1
- `item._soil_mismatch_level=`: 1
- `item._spacing_radius_cm=`: 1
- `item.area_label_visible=`: 4
- `item.content=`: 1
- `item.fill_color=`: 2
- `item.fill_pattern=`: 3
- `item.fill_transform=`: 1
- `item.label_visible=`: 5
- `item.layer_id=`: 3
- `item.name=`: 2
- `item.object_type=`: 1
- `item.path_fence_style=`: 1
- `item.plant_category=`: 2
- `item.plant_species=`: 2
- `item.price_each=`: 3
- `item.rotation_angle=`: 1
- `item.shadows_enabled=`: 2
- `item.spacing_circles_visible=`: 2
- `item.stack_order=`: 3
- `item.stroke_color=`: 3
- `item.stroke_style=`: 2
- `item.stroke_width=`: 3
- `item.thumbnail=`: 1
- `itm.fill_color=`: 1
- `itm.fill_pattern=`: 1
- `itm.fill_transform=`: 1
- `itm.name=`: 1
- `itm.stroke_color=`: 1
- `itm.stroke_style=`: 1
- `itm.stroke_width=`: 1
- `metadata:_apply_date`: 2
- `metadata:_apply_windows_lit`: 1
- `metadata:_metadata_writer.apply`: 1
- `metadata:apply_explicit_height`: 1
- `metadata:build_plant`: 1
- `mutate:scene._dimension_line_manager.clear`: 1
- `scene._export_dpi=`: 2
- `scene._guild_diagnostics=`: 1
- `scene._sun_diagnostics=`: 1
- `scene.constraint_graph=`: 1

### g7_v2 (P1-11, widened G7 replacing `g7`)
G7 now counts the 27 input signals (14 added) and the five widget event overrides
(`declare_event`). The nine view-only declarations are recorded in §8.38; the
keys below remain counted for a later routing issue. (`connect:valueChanged` fell
13 -> 6 because #1255 bound all seven Properties-panel Position/Size spin boxes
with `bind_signal(..., op=...)`; #1267's two scrollbar connections were added
already declared `view_only`, so they never entered the raw count. `PolygonTool`'s
Return/Enter keys declare `op="create_object"` (#1258) and are off the list.)

- `add_action_text`: 0
- `connect:activated`: 0
- `connect:checkStateChanged`: 0
- `connect:clicked`: 7
- `connect:currentIndexChanged`: 7
- `connect:currentItemChanged`: 3
- `connect:currentRowChanged`: 2
- `connect:currentTextChanged`: 0
- `connect:dateChanged`: 0
- `connect:doubleClicked`: 1
- `connect:editingFinished`: 5
- `connect:idClicked`: 2
- `connect:itemActivated`: 1
- `connect:itemChanged`: 1
- `connect:itemClicked`: 8
- `connect:itemDoubleClicked`: 9
- `connect:pressed`: 2
- `connect:released`: 2
- `connect:returnPressed`: 3
- `connect:selectionChanged`: 14
- `connect:sliderReleased`: 0
- `connect:stateChanged`: 1
- `connect:textChanged`: 10
- `connect:textEdited`: 0
- `connect:timeChanged`: 0
- `connect:toggled`: 2
- `connect:triggered`: 1
- `connect:valueChanged`: 6
- `event:CalloutItem.mouseDoubleClickEvent`: 1
- `event:CanvasView.dropEvent`: 1
- `event:CanvasView.mouseDoubleClickEvent`: 1
- `event:CanvasView.mousePressEvent`: 1
- `event:CanvasView.mouseReleaseEvent`: 1
- `event:CircleItem.mouseDoubleClickEvent`: 1
- `event:CurveControlHandle.mousePressEvent`: 1
- `event:CurveControlHandle.mouseReleaseEvent`: 1
- `event:EllipseItem.mouseDoubleClickEvent`: 1
- `event:JournalPinItem.mouseDoubleClickEvent`: 1
- `event:MidpointHandle.mousePressEvent`: 1
- `event:NorthCompassWidget.mousePressEvent`: 1
- `event:NorthCompassWidget.mouseReleaseEvent`: 1
- `event:PolygonItem.mouseDoubleClickEvent`: 1
- `event:PolylineItem.mouseDoubleClickEvent`: 1
- `event:RectCornerHandle.mousePressEvent`: 1
- `event:RectCornerHandle.mouseReleaseEvent`: 1
- `event:RectangleItem.mouseDoubleClickEvent`: 1
- `event:ReferencePointItem.mouseDoubleClickEvent`: 1
- `event:ResizeHandle.mousePressEvent`: 1
- `event:ResizeHandle.mouseReleaseEvent`: 1
- `event:RotationHandle.mousePressEvent`: 1
- `event:RotationHandle.mouseReleaseEvent`: 1
- `event:SoilBadgeItem.mousePressEvent`: 1
- `event:TextItem.mouseDoubleClickEvent`: 1
- `event:TextItem.mousePressEvent`: 1
- `event:VertexHandle.mousePressEvent`: 1
- `event:VertexHandle.mouseReleaseEvent`: 1
- `key:BezierTool.key_press`: Key_Enter, Key_Return
- `key:CalloutTool.key_press`: Key_Escape
- `key:ChamferTool.key_press`: Key_D
- `key:DynamicInputOverlay._finalize_via_tool`: Key_Return
- `key:FilletTool.key_press`: Key_R
- `key:TextItem.keyPressEvent`: Key_Escape
- `key:TextTool.key_press`: Key_Escape
- `key:_CalloutTextChild.keyPressEvent`: Key_Escape
- `key:_DynamicLineEdit.keyPressEvent`: Key_Enter, Key_Return
- `qaction`: 1
- `qml_input`: 0
- `qshortcut`: 1

## P1-1 closing evidence (2026-12-17, #1177)

The closing rule of #1177 asks for the G1/G2/G7 counts at zero **or every remaining site
declared with a reason**. Every follow-up #1254-#1260 is closed and the parity gate passes
(`scripts/check_agent_parity.py`); `quality/agent-parity-baseline.json` holds these measured
counts, with every nonzero key and its classification named above in this audit:

| Gate | Remaining | Where its reason is |
|---|---|---|
| G3 constructions | 0 | - |
| G1 constructions | 27 (16 command classes) | Group D shared builders and the owner-confirmed annotation/create handovers; each site is listed in section "D. Allowed by design / must stay" and the group-B routed notes |
| G1 stack calls | 11 (`execute` 4, `register_applied` 7) | Group D (annotation handover, test-facing helper, shared builders); listed in section D |
| G1 operation sites | 3 (`execute_combined` x2, `DeleteJournalNoteCommand`) | Group D's shared live-edit builders; listed in section D and in item 24 above |
| G2 writes | 33 (27 keys) | Group D: never-exposed settings (API keys, Agent API switches), tool memories, window state, document-path manager calls; each key is listed in section D |
| G7 (`g7_v2`) | 117 counted sites over 50 keys, plus the 9 key tables listed above | The counted sites are the group-C/owner-decision entries listed in this section; every key has its reason in the group-C "Undeclared: what stays counted" notes or in the group-D list (the Properties panel's live edits, the tour dialog's own buttons, canvas item overrides, etc.) |
| G2 flat writes (`G2_flat_writes`) | 172 sites over 116 keys | #1176 P1-12 widened scan, the next routing backlog; every key and count is listed above in "G2_flat_writes (P1-12, new sub-scan)" |
| Live-preview exceptions | 6 | Listed with their reasons in `quality/agent-parity-baseline.json` (resize/rotate handles) |
| Exemptions | 2 | `quality/agent-parity-exemptions.json`: the two address-lookup security exemptions from ADR-088 (owner-labelled PR); no exemption is used for a group-D site |

**Widened scans are not an unmet P1-1 row.** Under the owner's 2026-12-13 decision, #1176's
`g7_v2` and `G2_flat_writes` replaced the old G7 section and were accepted as the next
routing backlog, never routed in this package. They are listed with their keys above; no
count rose against the base (`--exemptions-vs-base`, labels `[]`).

**Owner-confirmed group-B items:** the policy calls 1-13 and the group-D stays are recorded
in ADR-084's #1177 addendum and in sections B/D above; #1177's own remaining rows (the
per-entry G7 check of the GUI-only-by-design list, and the later #1255/#1256 routes) are
done: `tests/unit/test_agent_parity.py::test_each_gui_only_by_design_entry_matches_its_g7_declarations`
maps all 11 GUI-only entries to their G7 declarations/raw sites/non-G7 anchors, and
`test_the_gui_only_by_design_list_is_real_and_documented` checks operations and
`NOT_A_CHOICE`.

## Final #826 scan (2026-12-23)

The comparison against `cd594609` preserves every existing key and count. G1 has 27
constructions, 11 stack calls and three unreachable helper sites. G2 has 33 writes,
zero unreachable helper writes and 172 flat writes. G3 is zero. The six live-preview
exceptions are unchanged. The two security exemptions (PR #1197) cover user consent
and the actual geocoding request. Neither is a preview.

The two wider scans add 132 sites under the 2026-12-13 decision (ADR-084).
`G2_in_place_writes` adds 36 writes in 21 keys. They are implementation details
of existing actions. They remain counted so that a new write fails the gate.

| Sites | Where | Why counted |
|---:|---|---|
| 10 | `plant_library.py`, `library_transfer.py` | Stamp source and source ID when saving or importing a record |
| 5 | `canvas_scene.py` | Set visibility twice, opacity, lock and layer order |
| 5 | `object_property_apply.py`, `object_height.py` | Remove metadata on property reset |
| 3 | `background_image_item.py` | Restore opacity, lock and scale |
| 2 | `roof_ridge_link.py` | Link the two records |
| 2 | `guild_copy.py` | Clear and restore metadata during a copy |
| 2 | `reference_point_model.py` | Remove or update reference-point metadata |
| 2 | `sun_exposure_coordinator.py` | Cache a badge and its signature |
| 2 | `minimap_widget.py` | Hide and restore opacity during rendering |
| 2 | `print_dialog.py` | Hide and restore visibility during rendering |
| 1 | `export_service.py` | Clear temporary export DPI |

`g7_v3` inherits the 117 counted sites and nine key tables from `g7_v2`.
It adds 96 input sites for **213 sites plus nine key tables**. Use
`scripts/agent_parity_gui_sources.py --sites <key>` to list their current locations.

| Sites | Key or group | Action behind the input |
|---:|---|---|
| 25 | `set_shortcut` | Existing application and toolbar actions, including the four Arrange key sets |
| 38 | `connect:accepted` | Confirm a dialog draft, including constraints, records and import/export |
| 20 | `contextMenuEvent` | Open a context menu on the canvas, handles, tools and controls |
| 5 | `raw_key` | Three coordinate input reads and two tool-letter reads inside `CanvasView.keyPressEvent` |
| 4 | `connect:itemSelectionChanged` | Welcome, companion check, custom plant and plant search selection |
| 2 | `connect:currentChanged` | Application and Welcome tabs |
| 1 | `connect:sliderPressed` | Start a layer opacity drag |
| 1 | `connect:customContextMenuRequested` | Open the plant list menu |

The scanner also counts zero-site routes such as `cellChanged`. Regression tests
plant a panel that stores metadata on acceptance and a table that edits a layer.
Treat a new input as a request to check the resulting state over MCP. The independent
agent review and G5 exercise outcomes that a declaration or count cannot establish.
