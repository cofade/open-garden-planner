# Agent parity baseline, December 2026 (#826)

A dated snapshot (ADR-047) of what gates G1, G2 and G7 still count in
`quality/agent-parity-baseline.json`, classified for the burn-down of TD-043. #826 part 2
requires every G1, G2 and G7 count to be zero apart from the six live-preview entries; this
row is not met. The counts may only shrink (`scripts/check_agent_parity.py
--update-baseline`).

Measured on 2026-12-02 at the #826 close-out branch (after the scaffolding deletion; the
deletion removed no gated site). Re-measure: `check_agent_parity.run(root).counts.sites` for
G1/G2, `agent_parity_gui_sources.scan(root)` for G7.

## Counts

The second column is the measurement above; the third is after group A was burnt down (#826
group A pull request, same day): each of its 16 sites now calls an operation.

| Gate | Measured | After group A |
|---|---|---|
| G1 constructions | 60 (36 command classes) | 52 (31 command classes) |
| G1 pushes | 66 (`execute` 51, `register_applied` 8, `register_applied_with_membership` 7) | 59 (`execute` 44, the others unchanged) |
| G2 writes | 48 (38 keys) | 47 (37 keys) |
| G3 | 0 | 0 |
| G7 | 378 actions and connections, plus 57 key tables holding 95 key codes (the scan lists 476 lines: 378 plus 98 key lines, because one key code can sit on several lines) | 372 actions and connections (the north menu entry and the four tour buttons are declared), the same 57 key tables |
| Live-preview exceptions | 6 (resize and rotate handles, listed in the baseline file) | 6 |
| Exemptions | 0 (`quality/agent-parity-exemptions.json` is empty) | 0 |

## Groups

| Group | Sites |
|---|---|
| A. Changes data, NO operation | **16** (G1/G2); burnt down, 0 left |
| B. Operation exists; routing needs a policy decision or translated GUI refusal texts | 85 (G1/G2) |
| C. G7 entry points needing an `op=` / `view_only=` / `declare_key` declaration | 476 scan lines, in [agent-parity-g7-sites-2026-12.md](agent-parity-g7-sites-2026-12.md) |
| D. Allowed by design or must stay | 73 (G1/G2), plus the 6 live-preview entries |

Group A, by action: Set North Orientation (2), the saved camera tours save/rename/delete (6),
the Plant Grid tool's commit (4), placing and editing a reference point (3), the unit profile in
Preferences (1). Each now has an operation and a tool, and the GUI calls the operation (see the
list below). The clearest policy
question in group B: `delete_layer` refuses a locked layer, while the Layers panel deletes it.

Group C is not classified site by site. 256 of the 476 lines are in files with no G1/G2 site
(dialog fields, 3D walk and orbit input, the tour dialog, widgets): these are the likely
pure-UI declarations. 220 are in the files that host the group A and B handlers; their
declarations follow each handler's migration.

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

### B. Operation exists; routing needs a policy decision or GUI refusal texts: 85 sites

- `app/application.py:2530` G2 `AppSettings.skipped_version=` in `GardenPlannerApp._on_skip_version`: set_app_setting(skipped_version)
- `app/application.py:2902` G2 `ProjectManager.new_project` in `GardenPlannerApp._new_project_document`: new_plan / new_plan_from_template
- `app/application.py:2908` G2 `ProjectManager.set_season` in `GardenPlannerApp._new_project_document`: new_plan / new_plan_from_template
- `app/application.py:3096` G2 `ProjectManager.load` in `GardenPlannerApp._load_project_file`: open_plan (the GUI keeps its file dialog and unsaved prompt)
- `app/application.py:3098` G2 `ProjectManager.load` in `GardenPlannerApp._load_project_file`: open_plan (the GUI keeps its file dialog and unsaved prompt)
- `app/application.py:3170` G2 `ProjectManager.set_plan_weather` in `GardenPlannerApp._store_plan_weather`: set_3d_weather
- `app/application.py:3401` G2 `ProjectManager.save` in `GardenPlannerApp._save_to_file`: save_plan
- `app/application.py:5231` G1 `execute` in `GardenPlannerApp._on_layer_add_requested`: create_layer
- `app/application.py:5232` G1 `AddLayerCommand` in `GardenPlannerApp._on_layer_add_requested`: create_layer
- `app/application.py:5277` G1 `execute` in `GardenPlannerApp._on_layer_renamed`: rename_layer (the op refuses an unchanged name with a code-less ValueError)
- `app/application.py:5278` G1 `RenameLayerCommand` in `GardenPlannerApp._on_layer_renamed`: rename_layer (the op refuses an unchanged name with a code-less ValueError)
- `app/application.py:5307` G1 `execute` in `GardenPlannerApp._on_layer_deleted`: delete_layer (POLICY: the op refuses a locked layer, the panel deletes it)
- `app/application.py:5308` G1 `DeleteLayerCommand` in `GardenPlannerApp._on_layer_deleted`: delete_layer (POLICY: the op refuses a locked layer, the panel deletes it)
- `app/application.py:5327` G1 `execute` in `GardenPlannerApp._on_layer_visibility_change_requested`: set_layer_property(visible)
- `app/application.py:5328` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_visibility_change_requested`: set_layer_property(visible)
- `app/application.py:5349` G1 `execute` in `GardenPlannerApp._on_layer_lock_change_requested`: set_layer_property(locked)
- `app/application.py:5350` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_lock_change_requested`: set_layer_property(locked)
- `app/application.py:5372` G1 `execute` in `GardenPlannerApp._on_layer_opacity_committed`: set_layer_property(opacity) (live slider, old value snapshotted)
- `app/application.py:5373` G1 `SetLayerPropertyCommand` in `GardenPlannerApp._on_layer_opacity_committed`: set_layer_property(opacity) (live slider, old value snapshotted)
- `app/application.py:6357` G1 `SetSuccessionPlanCommand` in `GardenPlannerApp._open_succession_plan_dialog`: set_succession_plan
- `app/application.py:6358` G1 `execute` in `GardenPlannerApp._open_succession_plan_dialog`: set_succession_plan
- `app/application.py:6550` G1 `execute` in `GardenPlannerApp._on_journal_notes_batch_delete`: delete_journal_note (one note per call; the GUI deletes a batch in one step)
- `core/auto_constraint.py:108` G1 `AddConstraintCommand` in `emit_for_polyline`: add_constraint (auto-constraints while drawing)
- `core/auto_constraint.py:117` G1 `execute` in `emit_for_polyline`: add_constraint (auto-constraints while drawing)
- `main.py:617` G2 `AppSettings.show_welcome_on_startup=` in `main`: set_app_setting(show_welcome_on_startup)
- `ui/canvas/canvas_view.py:1030` G1 `CreateItemCommand` in `CanvasView.add_item`: create_object (drawing tools hand over a built item)
- `ui/canvas/canvas_view.py:1031` G1 `execute` in `CanvasView.add_item`: create_object (drawing tools hand over a built item)
- `ui/canvas/canvas_view.py:1054` G1 `CreateItemCommand` in `CanvasView.add_cancellable_item`: create_object
- `ui/canvas/canvas_view.py:1055` G1 `execute` in `CanvasView.add_cancellable_item`: create_object
- `ui/canvas/canvas_view.py:2721` G1 `CreateItemCommand` in `CanvasView._create_plant_item_at_scene_pos`: create_object (plant drop)
- `ui/canvas/canvas_view.py:2722` G1 `execute` in `CanvasView._create_plant_item_at_scene_pos`: create_object (plant drop)
- `ui/canvas/canvas_view.py:4158` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained)
- `ui/canvas/canvas_view.py:4188` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained)
- `ui/canvas/canvas_view.py:4195` G1 `execute` in `CanvasView._move_selected_items`: move_objects (keyboard nudge, constrained)
- `ui/canvas/items/circle_item.py:82` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/canvas/items/circle_item.py:85` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/canvas/items/garden_item.py:2039` G1 `MoveToLayerCommand` in `GardenItemMixin._dispatch_move_to_layer`: set_object_layer
- `ui/canvas/items/garden_item.py:2041` G1 `execute` in `GardenItemMixin._dispatch_move_to_layer`: set_object_layer
- `ui/canvas/items/garden_item.py:2135` G1 `execute` in `GardenItemMixin._dispatch_arrange`: arrange_object / arrange_objects
- `ui/canvas/items/polygon_item.py:139` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/canvas/items/polygon_item.py:142` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/canvas/items/rectangle_item.py:79` G1 `MoveToLayerCommand` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/canvas/items/rectangle_item.py:82` G1 `execute` in `_show_properties_dialog`: set_object_layer (item properties dialog)
- `ui/dialogs/preferences_dialog.py:738` G2 `AppSettings.frost_warning_orange_c=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:739` G2 `AppSettings.frost_warning_red_c=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:740` G2 `AppSettings.notify_overdue_tasks_on_startup=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:741` G2 `AppSettings.touch_gestures_enabled=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:745` G2 `AppSettings.view3d_quality=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:746` G2 `AppSettings.view3d_reduced_motion=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/preferences_dialog.py:747` G2 `AppSettings.view3d_sky_model=` in `PreferencesDialog._save_and_accept`: set_app_setting
- `ui/dialogs/welcome_dialog.py:308` G2 `AppSettings.clear_recent_files` in `WelcomeDialog._on_clear_recent`: clear_recent_plans
- `ui/dialogs/welcome_dialog.py:315` G2 `AppSettings.show_welcome_on_startup=` in `WelcomeDialog._on_checkbox_changed`: set_app_setting(show_welcome_on_startup)
- `ui/panels/find_replace_panel.py:273` G1 `MoveToLayerCommand` in `FindReplacePanel._on_apply_layer`: set_object_layer (several items, one step)
- `ui/panels/find_replace_panel.py:276` G1 `execute` in `FindReplacePanel._on_apply_layer`: set_object_layer (several items, one step)
- `ui/panels/plant_database_panel.py:991` G1 `execute` in `PlantDatabasePanel._push_or_merge_species_cmd`: set_plant_details (merges keystrokes into one step)
- `ui/panels/plant_database_panel.py:1018` G1 `execute` in `PlantDatabasePanel._push_or_merge_instance_cmd`: set_plant_details
- `ui/panels/plant_database_panel.py:1159` G1 `PlantSpeciesEditCommand` in `PlantDatabasePanel._on_field_changed`: set_plant_details
- `ui/panels/plant_database_panel.py:1190` G2 `ProjectManager.mark_dirty` in `PlantDatabasePanel._on_field_changed`: set_plant_details
- `ui/panels/plant_database_panel.py:1629` G2 `ProjectManager.mark_dirty` in `PlantDatabasePanel._update_instance_metadata`: set_plant_details
- `ui/panels/properties_panel.py:694` G1 `execute` in `PropertiesPanel._commit_edit`: set_object_properties
- `ui/panels/properties_panel.py:1148` G1 `SetParentBedCommand` in `PropertiesPanel._do_unlink`: set_parent_bed
- `ui/panels/properties_panel.py:1151` G1 `execute` in `PropertiesPanel._do_unlink`: set_parent_bed
- `ui/panels/properties_panel.py:1205` G1 `execute` in `PropertiesPanel._do_arrange`: arrange_object
- `ui/panels/properties_panel.py:1795` G1 `execute` in `PropertiesPanel._on_object_height_changed`: set_object_height
- `ui/panels/properties_panel.py:2001` G1 `execute` in `PropertiesPanel._on_frost_protection_changed`: set_object_properties
- `ui/panels/properties_panel.py:2010` G1 `execute` in `PropertiesPanel._on_spacing_changed`: set_object_properties
- `ui/panels/properties_panel.py:2210` G1 `execute` in `PropertiesPanel._run_text_edit`: set_object_properties
- `ui/panels/properties_panel.py:2692` G1 `AlignItemsCommand` in `PropertiesPanel._on_position_changed`: align_objects / move_objects
- `ui/panels/properties_panel.py:2700` G1 `execute` in `PropertiesPanel._on_position_changed`: align_objects / move_objects
- `ui/panels/properties_panel.py:2705` G1 `MoveItemsCommand` in `PropertiesPanel._on_position_changed`: align_objects / move_objects
- `ui/panels/properties_panel.py:2707` G1 `execute` in `PropertiesPanel._on_position_changed`: align_objects / move_objects
- `ui/panels/property_edits.py:42` G1 `execute` in `PropertyEdits._run`: set_object_properties
- `ui/panels/property_edits.py:139` G1 `MoveToLayerCommand` in `PropertyEdits._change_layer_id`: set_object_layer
- `ui/panels/property_edits.py:140` G1 `execute` in `PropertyEdits._change_layer_id`: set_object_layer
- `ui/plant_lifetime.py:22` G1 `execute` in `change_lifetime_date`: set_plant_details
- `ui/plant_species_assignment.py:239` G1 `ApplySpeciesCommand` in `build_species_command`: set_species / apply_species_record
- `ui/plant_species_assignment.py:287` G1 `execute` in `apply_species_to_item`: set_species
- `ui/plant_traits.py:44` G1 `execute` in `change_trait`: set_plant_details
- `ui/views/tasks_view.py:495` G1 `DeleteManualTaskCommand` in `TasksView._delete_manual`: delete_manual_task
- `ui/views/tasks_view.py:497` G1 `execute` in `TasksView._delete_manual`: delete_manual_task
- `ui/views/tasks_view.py:508` G1 `EditManualTaskCommand` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows)
- `ui/views/tasks_view.py:510` G1 `AddManualTaskCommand` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows)
- `ui/views/tasks_view.py:513` G1 `execute` in `TasksView._commit_manual`: add_manual_task / edit_manual_task (the op can refuse what the dialog allows)
- `ui/widgets/sun_sim_toolbar.py:745` G1 `SetLayerPropertyCommand` in `SunSimToolbar._reveal`: set_layer_property(visible) (reveals a hidden layer)
- `ui/widgets/sun_sim_toolbar.py:745` G1 `execute` in `SunSimToolbar._reveal`: set_layer_property(visible) (reveals a hidden layer)

### D. Allowed by design / must stay: 73 sites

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
- `ui/canvas/canvas_view.py:4335` G1 `execute` in `CanvasView._finalize_drag_move`: live drag
- `ui/canvas/canvas_view.py:4429` G1 `execute` in `CanvasView._update_plant_bed_relationships`: live drag (bed links at release)
- `ui/canvas/canvas_view.py:5729` G1 `execute` in `CanvasView._finish_drill_down_drag`: live drag
- `ui/canvas/canvas_view.py:5730` G1 `MoveItemsCommand` in `CanvasView._finish_drill_down_drag`: live drag
- `ui/canvas/drag_constraints.py:549` G1 `MultiVertexMoveCommand` in `DragConstraints._enforce_after_vertex_drag`: live drag
- `ui/canvas/drag_constraints.py:554` G1 `register_applied_with_membership` in `DragConstraints._enforce_after_vertex_drag`: live drag
- `ui/canvas/geometry_apply.py:436` G1 `MoveVertexCommand` in `build_move_vertex_command`: shared builder (set_vertex)
- `ui/canvas/geometry_apply.py:464` G1 `AddVertexCommand` in `build_add_vertex_command`: shared builder (add_vertex)
- `ui/canvas/geometry_apply.py:504` G1 `DeleteVertexCommand` in `build_delete_vertex_command`: shared builder (delete_vertex)
- `ui/canvas/items/vertex_handles.py:1204` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_move_end`: live drag
- `ui/canvas/items/vertex_handles.py:1237` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_add`: live handle edit
- `ui/canvas/items/vertex_handles.py:1270` G1 `register_applied_with_membership` in `VertexEditMixin._on_vertex_delete`: live handle edit
- `ui/canvas/items/vertex_handles.py:2308` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_move_end`: live drag
- `ui/canvas/items/vertex_handles.py:2335` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_add`: live handle edit
- `ui/canvas/items/vertex_handles.py:2362` G1 `register_applied_with_membership` in `PolylineVertexEditMixin._on_vertex_delete`: live handle edit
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
- `ui/object_property_apply.py:653` G1 `execute` in `run_property`: G3 applicator
- `ui/object_property_apply.py:669` G1 `register_applied` in `register_live_edit`: G3 applicator, live edit
- `ui/object_property_apply.py:799` G1 `CompoundCommand` in `apply_object_properties`: G3 applicator
- `ui/object_property_apply.py:871` G1 `ChangePropertyCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:884` G1 `ChangeObjectTypeCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:888` G1 `CompoundCommand` in `object_type_command`: G3 applicator
- `ui/object_property_apply.py:942` G1 `ChangePropertyCommand` in `trait_command`: G3 applicator
- `ui/object_property_apply.py:1035` G1 `ChangePropertyCommand` in `lifetime_date_command`: G3 applicator
- `ui/object_property_apply.py:1045` G1 `ChangePropertyCommand` in `reference_point_command`: G3 applicator
- `ui/panels/properties_panel.py:2186` G1 `register_applied` in `PropertiesPanel._on_text_content_commit`: live edit registered at commit
- `ui/panels/properties_panel.py:2883` G1 `ResizeItemCommand` in `PropertiesPanel._on_dimension_changed`: live edit registered at commit
- `ui/panels/properties_panel.py:2889` G1 `register_applied` in `PropertiesPanel._on_dimension_changed`: live edit registered at commit
- `ui/panels/properties_panel.py:2966` G1 `register_applied` in `PropertiesPanel._on_name_commit`: live edit registered at commit
- `ui/plant_details_apply.py:125` G1 `PlantInstanceEditCommand` in `_instance_edit`: shared builder (set_plant_details)
- `ui/plant_details_apply.py:201` G1 `CompoundCommand` in `plant_details_command`: shared builder (set_plant_details)
- `ui/view3d/look_controller.py:266` G2 `AppSettings.view3d_auto_level=` in `LookController.keep_level`: app-written (NOT_A_CHOICE)
- `ui/view3d/look_controller.py:269` G2 `AppSettings.view3d_auto_bars=` in `LookController.keep_bars`: app-written (NOT_A_CHOICE)
- `ui/view3d/workspace.py:953` G2 `UiStateStore.save_splitter` in `Workspace.save_state`: window state
