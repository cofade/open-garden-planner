# Case study: Clipped SVG crossings and locale-dependent command history (#1029, #1112)

The export of two intersecting translucent grid lines darkened at the crossing.
Under the German UI, MCP also returned a translated canvas-resize undo label.

- **Initial explanations.** A cap or clip edge could have changed the stroke's pixel
  coverage. The command history translator appeared to cover every command.
- **Evidence.** A rendered SVG gave alpha 127 on each arm and 191 at the crossing.
  Putting both segments in one stroked path still gave 191. The real MCP client
  returned the German resize label while the constrained-move label was English.
- **Cause.** QSvgRenderer composites the translucent subpaths at the crossing.
  The command translator in `core/commands.py` had module scope, so Qt calls
  in `core/plan_setup_commands.py` used the ordinary GUI translation path.
  A GUI gesture that stored its already-translated label in the command (the drag
  finalizer, the Properties panel's position field) gave that same German text
  back to the English reader; the second round found both paths.
- **Fix.** Export a clipped translucent multi-subpath stroke as one filled outline.
  For resize, guild and permaculture commands, use the same English-description
  selection as the main command module. Keep compound labels explicit when
  they come from a command other than the first. GUI commands that carry a
  pre-translated description now pass its English source beside it.
- **Regression pins.** `tests/unit/test_svg_export_pictures.py` reads the pixels
  of opaque and translucent SVG crossings. `tests/integration/test_constrained_agent_mcp.py`
  verifies the English resize label in both the write result and history while
  the Edit menu still receives the translated label; its parametrized panel/drag
  case pins both GUI constrained-move gestures through the real MCP client.
