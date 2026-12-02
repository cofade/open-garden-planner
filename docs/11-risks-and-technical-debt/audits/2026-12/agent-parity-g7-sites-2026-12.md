# Agent parity G7 sites, December 2026 (#826)

One line per site the G7 scan lists without a declaration (`file:line | kind | key`), measured 2026-12-02 after group C of [agent-parity-baseline-2026-12.md](agent-parity-baseline-2026-12.md) was burnt down (the first measurement listed 476 lines; group C declared 299 sites). Every line left changes data: the group C section of the baseline snapshot gives each one's operation or the reason it has none. The 154 lines are 133 actions and connections plus 21 key lines for 19 key codes (a key code can sit on several lines of one handler).

```text
app/application.py:584 | qaction | 
app/application.py:587 | connect:triggered | 
app/application.py:5013 | key:GardenPlannerApp.keyPressEvent | Key_Escape
app/application.py:5027 | key:GardenPlannerApp.keyPressEvent | Key_Escape
core/tools/bezier_tool.py:141 | key:BezierTool.key_press | Key_Return
core/tools/bezier_tool.py:141 | key:BezierTool.key_press | Key_Enter
core/tools/callout_tool.py:101 | key:CalloutTool.key_press | Key_Escape
core/tools/chamfer_tool.py:70 | key:ChamferTool.key_press | Key_D
core/tools/fillet_tool.py:88 | key:FilletTool.key_press | Key_R
core/tools/polygon_tool.py:134 | key:PolygonTool.key_press | Key_Return
core/tools/polygon_tool.py:134 | key:PolygonTool.key_press | Key_Enter
core/tools/polyline_tool.py:118 | key:PolylineTool.key_press | Key_Return
core/tools/polyline_tool.py:118 | key:PolylineTool.key_press | Key_Enter
core/tools/text_tool.py:72 | key:TextTool.key_press | Key_Escape
ui/canvas/canvas_view.py:3681 | key:CanvasView.keyPressEvent | Key_Escape
ui/canvas/canvas_view.py:3786 | key:CanvasView.keyPressEvent | Key_Escape
ui/canvas/items/callout_item.py:55 | key:_CalloutTextChild.keyPressEvent | Key_Escape
ui/canvas/items/circle_item.py:1221 | add_action_text | 
ui/canvas/items/ellipse_item.py:277 | add_action_text | 
ui/canvas/items/garden_item.py:1217 | add_action_text | 
ui/canvas/items/garden_item.py:1238 | add_action_text | 
ui/canvas/items/garden_item.py:1891 | key:GardenItemMixin.start_label_edit.EditableLabel.keyPressEvent | Key_Return
ui/canvas/items/garden_item.py:1891 | key:GardenItemMixin.start_label_edit.EditableLabel.keyPressEvent | Key_Enter
ui/canvas/items/garden_item.py:2030 | add_action_text | 
ui/canvas/items/garden_item.py:2102 | add_action_text | 
ui/canvas/items/polygon_item.py:832 | add_action_text | 
ui/canvas/items/rectangle_item.py:664 | add_action_text | 
ui/canvas/items/text_item.py:344 | key:TextItem.keyPressEvent | Key_Escape
ui/canvas/items/vertex_handles.py:275 | add_action_text | 
ui/canvas/items/vertex_handles.py:277 | add_action_text | 
ui/canvas/items/vertex_handles.py:280 | add_action_text | 
ui/canvas/items/vertex_handles.py:421 | add_action_text | 
ui/canvas/plant_grid_tool.py:336 | connect:clicked | 
ui/dialogs/connect_ai_assistant_dialog.py:240 | connect:clicked | 
ui/dialogs/harvest_log_dialog.py:179 | connect:clicked | 
ui/dialogs/journal_note_dialog.py:110 | connect:clicked | 
ui/dialogs/pest_log_dialog.py:172 | connect:clicked | 
ui/dialogs/preferences_dialog.py:381 | connect:toggled | 
ui/dialogs/preferences_dialog.py:424 | connect:toggled | 
ui/dialogs/preferences_dialog.py:448 | connect:clicked | 
ui/dialogs/preferences_dialog.py:533 | connect:clicked | 
ui/dialogs/season_manager_dialog.py:95 | connect:clicked | 
ui/dialogs/shopping_list_dialog.py:159 | connect:clicked | 
ui/dialogs/shopping_list_dialog.py:163 | connect:clicked | 
ui/dialogs/welcome_dialog.py:152 | connect:clicked | 
ui/dialogs/welcome_dialog.py:181 | connect:clicked | 
ui/dialogs/welcome_dialog.py:188 | connect:clicked | 
ui/dialogs/welcome_dialog.py:196 | connect:clicked | 
ui/dialogs/welcome_dialog.py:222 | connect:stateChanged | 
ui/panels/find_replace_panel.py:105 | connect:clicked | 
ui/panels/layers_panel.py:93 | connect:toggled | 
ui/panels/layers_panel.py:106 | connect:toggled | 
ui/panels/layers_panel.py:123 | connect:editingFinished | 
ui/panels/layers_panel.py:162 | add_action_text | 
ui/panels/layers_panel.py:295 | connect:valueChanged | 
ui/panels/layers_panel.py:297 | connect:sliderReleased | 
ui/panels/layers_panel.py:308 | connect:clicked | 
ui/panels/plant_database_panel.py:170 | connect:editingFinished | 
ui/panels/plant_database_panel.py:180 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:184 | connect:editingFinished | 
ui/panels/plant_database_panel.py:189 | connect:stateChanged | 
ui/panels/plant_database_panel.py:193 | connect:editingFinished | 
ui/panels/plant_database_panel.py:497 | connect:clicked | 
ui/panels/plant_database_panel.py:503 | connect:clicked | 
ui/panels/plant_database_panel.py:572 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:596 | connect:editingFinished | 
ui/panels/plant_database_panel.py:603 | connect:editingFinished | 
ui/panels/plant_database_panel.py:610 | connect:editingFinished | 
ui/panels/plant_database_panel.py:617 | connect:editingFinished | 
ui/panels/plant_database_panel.py:631 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:650 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:667 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:685 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:700 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:715 | connect:valueChanged | 
ui/panels/plant_database_panel.py:726 | connect:valueChanged | 
ui/panels/plant_database_panel.py:737 | connect:valueChanged | 
ui/panels/plant_database_panel.py:748 | connect:valueChanged | 
ui/panels/plant_database_panel.py:755 | connect:stateChanged | 
ui/panels/plant_database_panel.py:762 | connect:editingFinished | 
ui/panels/plant_database_panel.py:782 | connect:valueChanged | 
ui/panels/plant_database_panel.py:796 | connect:valueChanged | 
ui/panels/plant_database_panel.py:817 | connect:valueChanged | 
ui/panels/plant_database_panel.py:830 | connect:valueChanged | 
ui/panels/plant_database_panel.py:856 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:870 | connect:dateChanged | 
ui/panels/plant_database_panel.py:885 | connect:dateChanged | 
ui/panels/plant_database_panel.py:889 | connect:clicked | 
ui/panels/plant_database_panel.py:932 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:953 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:1538 | connect:editingFinished | 
ui/panels/plant_database_panel.py:1545 | connect:editingFinished | 
ui/panels/plant_database_panel.py:1552 | connect:clicked | 
ui/panels/properties_panel.py:212 | connect:clicked | 
ui/panels/properties_panel.py:763 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:816 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:851 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:876 | connect:editingFinished | 
ui/panels/properties_panel.py:894 | connect:toggled | 
ui/panels/properties_panel.py:912 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:1163 | connect:clicked | 
ui/panels/properties_panel.py:1266 | connect:clicked | 
ui/panels/properties_panel.py:1326 | connect:valueChanged | 
ui/panels/properties_panel.py:1329 | connect:valueChanged | 
ui/panels/properties_panel.py:1358 | connect:valueChanged | 
ui/panels/properties_panel.py:1394 | connect:valueChanged | 
ui/panels/properties_panel.py:1397 | connect:valueChanged | 
ui/panels/properties_panel.py:1442 | connect:valueChanged | 
ui/panels/properties_panel.py:1445 | connect:valueChanged | 
ui/panels/properties_panel.py:1507 | connect:toggled | 
ui/panels/properties_panel.py:1508 | connect:valueChanged | 
ui/panels/properties_panel.py:1563 | connect:valueChanged | 
ui/panels/properties_panel.py:1695 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:1696 | connect:toggled | 
ui/panels/properties_panel.py:1697 | connect:valueChanged | 
ui/panels/properties_panel.py:1698 | connect:valueChanged | 
ui/panels/properties_panel.py:1791 | connect:valueChanged | 
ui/panels/properties_panel.py:1836 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:1859 | connect:valueChanged | 
ui/panels/properties_panel.py:1878 | connect:valueChanged | 
ui/panels/properties_panel.py:1897 | connect:toggled | 
ui/panels/properties_panel.py:1955 | connect:valueChanged | 
ui/panels/properties_panel.py:2089 | connect:valueChanged | 
ui/panels/properties_panel.py:2101 | connect:toggled | 
ui/panels/properties_panel.py:2106 | connect:toggled | 
ui/panels/properties_panel.py:2118 | connect:clicked | 
ui/panels/properties_panel.py:2269 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:2297 | connect:clicked | 
ui/panels/properties_panel.py:2343 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:2366 | connect:clicked | 
ui/panels/properties_panel.py:2394 | connect:valueChanged | 
ui/panels/properties_panel.py:2423 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:2499 | connect:valueChanged | 
ui/panels/properties_panel.py:2519 | connect:clicked | 
ui/reference_points.py:425 | connect:triggered | 
ui/reference_points.py:428 | connect:triggered | 
ui/view3d/tour_dialog.py:494 | connect:clicked | 
ui/view3d/tour_dialog.py:497 | connect:clicked | 
ui/view3d/tour_dialog.py:500 | connect:clicked | 
ui/view3d/workspace.py:1019 | connect:clicked | 
ui/view3d/workspace.py:1028 | connect:clicked | 
ui/views/harvest_view.py:79 | connect:clicked | 
ui/views/tasks_view.py:167 | connect:clicked | 
ui/views/tasks_view.py:420 | connect:clicked | 
ui/views/tasks_view.py:422 | connect:clicked | 
ui/widgets/category_toolbar.py:83 | qshortcut | 
ui/widgets/dynamic_input_overlay.py:221 | key:DynamicInputOverlay._finalize_via_tool | Key_Return
ui/widgets/dynamic_input_overlay.py:340 | key:_DynamicLineEdit.keyPressEvent | Key_Return
ui/widgets/dynamic_input_overlay.py:340 | key:_DynamicLineEdit.keyPressEvent | Key_Enter
ui/widgets/sun_sim_toolbar.py:747 | add_action_text | 
ui/widgets/sun_sim_toolbar.py:750 | connect:triggered | 
ui/widgets/template_gallery.py:53 | connect:clicked | 
ui/widgets/update_bar.py:147 | connect:clicked | 
ui/widgets/update_bar.py:152 | connect:clicked | 
```
