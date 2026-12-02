"""Arming a tool is view-only only for a tool that does not prompt on activation (#826 group C).

A tool whose ``activate()`` reads ``prompts_allowed`` opens a prompt when the GUI arms it,
and that prompt writes the tool's memory to the settings (Fillet's radius, Chamfer's
distance). An entry that arms such a tool changes app data, so it may not be declared
``view_only=`` (gate G7, section 8.9.23 of docs/08-crosscutting-concepts/README.md). The
prompting tools are read from the source here, so a tool that starts prompting later fails
this test until its arming entries are split off.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.tools import ToolType

# It reads the tools' source from the repository.
pytestmark = pytest.mark.guard

TOOLS_DIR = Path(__file__).resolve().parents[2] / "src/open_garden_planner/core/tools"


def _class_tool_type(cls: ast.ClassDef) -> str | None:
    """``X`` for a class-level ``tool_type = ToolType.X``."""
    for node in cls.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "tool_type" for t in node.targets)
            and isinstance(node.value, ast.Attribute)
        ):
            return node.value.attr
    return None


def prompting_tools() -> set[ToolType]:
    """Every tool whose ``activate()`` reads ``prompts_allowed``, by its tool type."""
    found: set[ToolType] = set()
    for path in sorted(TOOLS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            for fn in cls.body:
                if not (isinstance(fn, ast.FunctionDef) and fn.name == "activate"):
                    continue
                reads = any(
                    isinstance(n, ast.Attribute) and n.attr == "prompts_allowed"
                    for n in ast.walk(fn)
                )
                name = _class_tool_type(cls)
                if reads and name is not None:
                    found.add(ToolType[name])
    return found


def test_the_prompting_tools_are_found() -> None:
    """The scan is not blind: Fillet and Chamfer prompt on activation today."""
    assert {ToolType.FILLET, ToolType.CHAMFER} <= prompting_tools()


def test_the_constraint_toolbar_keeps_every_prompting_tool_out_of_view_only() -> None:
    from open_garden_planner.ui.widgets import constraint_toolbar

    armed = {
        entry.tool_type
        for entry in constraint_toolbar._TOOLBAR_ENTRIES
        if entry is not None and entry.tool_type is not None
    }
    prompting = prompting_tools()
    # Every prompting tool this toolbar arms is in the set its loop leaves undeclared ...
    assert armed & prompting <= constraint_toolbar.PROMPTING_TOOLS
    # ... and the view_only branches arm none of them.
    view_only_armed = armed - constraint_toolbar.PROMPTING_TOOLS
    assert not view_only_armed & prompting


def test_the_main_toolbar_arms_no_prompting_tool(qtbot: Any) -> None:
    from open_garden_planner.ui.widgets import MainToolbar

    toolbar = MainToolbar()
    qtbot.addWidget(toolbar)
    assert toolbar._buttons, "the toolbar has buttons"
    assert not set(toolbar._buttons) & prompting_tools()


def test_gallery_items_arm_no_prompting_tool(qtbot: Any) -> None:
    """The category dropdowns and the search field arm a gallery item's tool, view-only."""
    from open_garden_planner.ui.widgets.gallery_data import all_items, build_toolbar_categories

    tools = {item.tool_type for item in all_items(build_toolbar_categories())}
    assert tools, "the gallery has items"
    assert not tools & prompting_tools()


def test_the_menu_entries_that_arm_a_tool_arm_no_prompting_tool() -> None:
    """The split entry of the shape menus and the Reference point entry are view_only."""
    assert not {ToolType.SPLIT, ToolType.REFERENCE_POINT} & prompting_tools()
