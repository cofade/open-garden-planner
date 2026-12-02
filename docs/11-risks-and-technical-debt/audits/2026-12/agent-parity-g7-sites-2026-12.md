# Agent parity G7 sites, December 2026 (#826)

One line per site the G7 scan lists without a declaration (`file:line | kind | key`), measured 2026-12-02 after groups C and B of [agent-parity-baseline-2026-12.md](agent-parity-baseline-2026-12.md) were burnt down (the first measurement listed 476 lines; 151 after group C). Every line left changes data, or is not yet proven not to: the group C section of the baseline snapshot gives each one's operation or the reason it has none. The 58 lines are 42 actions and connections plus 16 key lines (a key code can sit on several lines of one handler).

```text
app/application.py:584 | qaction | 
app/application.py:587 | connect:triggered | 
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
ui/canvas/items/callout_item.py:55 | key:_CalloutTextChild.keyPressEvent | Key_Escape
ui/canvas/items/text_item.py:344 | key:TextItem.keyPressEvent | Key_Escape
ui/canvas/plant_grid_tool.py:336 | connect:clicked | 
ui/dialogs/connect_ai_assistant_dialog.py:240 | connect:clicked | 
ui/dialogs/preferences_dialog.py:381 | connect:toggled | 
ui/dialogs/preferences_dialog.py:424 | connect:toggled | 
ui/dialogs/preferences_dialog.py:448 | connect:clicked | 
ui/dialogs/shopping_list_dialog.py:162 | connect:clicked | 
ui/panels/plant_database_panel.py:488 | connect:editingFinished | 
ui/panels/plant_database_panel.py:495 | connect:editingFinished | 
ui/panels/plant_database_panel.py:502 | connect:editingFinished | 
ui/panels/plant_database_panel.py:527 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:546 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:563 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:581 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:596 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:611 | connect:valueChanged | 
ui/panels/plant_database_panel.py:622 | connect:valueChanged | 
ui/panels/plant_database_panel.py:659 | connect:stateChanged | 
ui/panels/plant_database_panel.py:666 | connect:editingFinished | 
ui/panels/plant_database_panel.py:686 | connect:valueChanged | 
ui/panels/plant_database_panel.py:700 | connect:valueChanged | 
ui/panels/plant_database_panel.py:721 | connect:valueChanged | 
ui/panels/plant_database_panel.py:734 | connect:valueChanged | 
ui/panels/plant_database_panel.py:760 | connect:currentIndexChanged | 
ui/panels/plant_database_panel.py:872 | connect:currentIndexChanged | 
ui/panels/properties_panel.py:900 | connect:editingFinished | 
ui/panels/properties_panel.py:1366 | connect:valueChanged | 
ui/panels/properties_panel.py:1369 | connect:valueChanged | 
ui/panels/properties_panel.py:1398 | connect:valueChanged | 
ui/panels/properties_panel.py:1434 | connect:valueChanged | 
ui/panels/properties_panel.py:1437 | connect:valueChanged | 
ui/panels/properties_panel.py:1482 | connect:valueChanged | 
ui/panels/properties_panel.py:1485 | connect:valueChanged | 
ui/view3d/tour_dialog.py:494 | connect:clicked | 
ui/view3d/tour_dialog.py:497 | connect:clicked | 
ui/view3d/tour_dialog.py:500 | connect:clicked | 
ui/view3d/walk_mode.py:313 | key:WalkMode._key | Key_Shift
ui/view3d/workspace.py:1019 | connect:clicked | 
ui/view3d/workspace.py:1028 | connect:clicked | 
ui/widgets/category_toolbar.py:83 | qshortcut | 
ui/widgets/constraint_toolbar.py:206 | connect:clicked | 
ui/widgets/dynamic_input_overlay.py:221 | key:DynamicInputOverlay._finalize_via_tool | Key_Return
ui/widgets/dynamic_input_overlay.py:340 | key:_DynamicLineEdit.keyPressEvent | Key_Return
ui/widgets/dynamic_input_overlay.py:340 | key:_DynamicLineEdit.keyPressEvent | Key_Enter
ui/widgets/update_bar.py:147 | connect:clicked | 
```
