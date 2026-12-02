"""Arming a tool is view-only only for a tool that does not prompt on activation (#826 group C).

A tool that opens a prompt when the GUI arms it (``prompts=True``) writes the tool's memory
to the settings when the prompt is answered (Fillet's radius, Chamfer's distance). An entry
that arms such a tool changes app data, so it may not be declared ``view_only=`` (gate G7,
section 8.9.23 of docs/08-crosscutting-concepts/README.md).

The prompting tools are found by running: every tool the canvas registers is activated with
``prompts=True`` on a platform patched to look interactive, and a tool that opens a dialog or
writes a setting counts as prompting. The wiring is then checked where it is made: the
constraint toolbar is built with ``bind_signal`` replaced by a recorder that does NOT
connect, so a button that still arms its tool when clicked was connected undeclared, and one
that does not was declared. Menu entries declared ``view_only=`` are read from the source and
every tool their handler arms is resolved.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QInputDialog, QMessageBox

from open_garden_planner.core.tools import ToolType

# It reads the package source from the repository.
pytestmark = pytest.mark.guard

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "src/open_garden_planner"

#: Arming helpers named by a declared menu entry's handler, and the tool each arms.
ARMING_HELPERS = {"start_split_shape": ToolType.SPLIT}


@pytest.fixture
def prompting_tools(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> set[ToolType]:
    """Every registered tool that prompts or writes a setting when the GUI arms it."""
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("open_garden_planner") and hasattr(
            module, "_is_interactive_platform"
        ):
            monkeypatch.setattr(module, "_is_interactive_platform", lambda: True)
    events: list[str] = []

    def record(what: str, result: Any) -> Any:
        def fake(*_args: Any, **_kwargs: Any) -> Any:
            events.append(what)
            return result
        return fake

    monkeypatch.setattr(QDialog, "exec", record("dialog", 0))
    monkeypatch.setattr(QMessageBox, "exec", record("dialog", 0))
    for name in ("getDouble", "getInt", "getText", "getItem"):
        monkeypatch.setattr(QInputDialog, name, record("dialog", (0, False)))
    # Every AppSettings write goes through its one store (issue #285's chokepoint).
    from open_garden_planner.config.settings import get_settings

    monkeypatch.setattr(get_settings()._settings, "setValue", record("setting", None))

    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    manager = view._tool_manager
    found: set[ToolType] = set()
    for tool_type in sorted(manager.registered_types, key=lambda t: t.name):
        if tool_type is ToolType.SELECT:
            continue
        events.clear()
        manager.set_active_tool(tool_type, prompts=True)
        qtbot.wait(20)   # an activation prompt is deferred to the next event-loop tick
        if events:
            found.add(tool_type)
        manager.set_active_tool(ToolType.SELECT, prompts=True)
        qtbot.wait(5)
    assert len(manager.registered_types) > 20, "the canvas registers its tools"
    return found


def test_fillet_and_chamfer_prompt_on_activation(prompting_tools: set[ToolType]) -> None:
    """Not blind: the two tools known to prompt are found by running them."""
    assert {ToolType.FILLET, ToolType.CHAMFER} <= prompting_tools
    assert ToolType.PLANT_GRID not in prompting_tools   # it asks only when a grid is drawn


def test_no_prompting_tool_has_a_single_letter_shortcut(
    qtbot: Any, prompting_tools: set[ToolType]
) -> None:
    """``CanvasView.keyPressEvent`` arms a tool by its bare-letter shortcut, compared with
    the key's typed text, which gate G7 neither counts nor sees declared (section 8.38's
    known holes). A prompting tool armed that way would write the settings unseen, so none
    may have a one-character shortcut (Fillet's is Shift+F, Chamfer's Shift+C)."""
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

    view = CanvasView(scene=CanvasScene())
    qtbot.addWidget(view)
    tools = view._tool_manager._tools
    assert prompting_tools and prompting_tools <= set(tools)
    single = {
        tool_type.name for tool_type in prompting_tools
        if len((tools[tool_type].shortcut or "").strip()) == 1
    }
    assert not single, f"a prompting tool has a bare-letter shortcut: {sorted(single)}"


def test_constraint_toolbar_wiring(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, prompting_tools: set[ToolType]
) -> None:
    """Each prompting button is connected undeclared; every other button is declared."""
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView
    from open_garden_planner.ui.widgets import constraint_toolbar

    view = CanvasView(scene=CanvasScene())
    qtbot.addWidget(view)
    registered = view._tool_manager.registered_types
    declared_reasons: list[str | None] = []

    def recorder(_signal: Any, _slot: Any, *, op: str | None = None,
                 view_only: str | None = None) -> None:
        declared_reasons.append(view_only)   # recorded, NOT connected

    monkeypatch.setattr(constraint_toolbar, "bind_signal", recorder)
    toolbar = constraint_toolbar.ConstraintToolbar()
    qtbot.addWidget(toolbar)
    assert toolbar._buttons, "the toolbar has tool buttons"
    armed: list[ToolType] = []
    toolbar.tool_selected.connect(armed.append)
    for tool_type, button in toolbar._buttons.items():
        assert tool_type in registered, f"{tool_type} has no registered tool"
        armed.clear()
        button.click()
        connected_undeclared = armed == [tool_type]
        if tool_type in prompting_tools:
            assert connected_undeclared, f"{tool_type} prompts, its button may not be view_only"
        else:
            assert not connected_undeclared, f"{tool_type} is connected without a declaration"
    assert declared_reasons and all(declared_reasons), "every declaration is view_only"


def test_main_toolbar_and_gallery_arm_no_prompting_tool(
    qtbot: Any, prompting_tools: set[ToolType]
) -> None:
    """No main-toolbar button or gallery item (dropdowns, search) arms a prompting tool, so
    their ``view_only=`` declarations hold."""
    from open_garden_planner.ui.widgets import MainToolbar
    from open_garden_planner.ui.widgets.gallery_data import all_items, build_toolbar_categories

    toolbar = MainToolbar()
    qtbot.addWidget(toolbar)
    gallery = {item.tool_type for item in all_items(build_toolbar_categories())}
    assert toolbar._buttons and gallery
    assert not (set(toolbar._buttons) | gallery) & prompting_tools


def _armed_by(node: ast.AST, functions: dict[str, ast.AST]) -> set[ToolType]:
    """The tools an expression arms: ``ToolType.X`` in it, one level into a same-file
    function it names, or an arming helper. An unknown ``ToolType`` name fails."""
    armed: set[ToolType] = set()
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) \
                and sub.value.id == "ToolType":
            armed.add(ToolType[sub.attr])
        if isinstance(sub, ast.Attribute):
            names.add(sub.attr)
        elif isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            names.add(sub.value)
    for name in names:
        if name in ARMING_HELPERS:
            armed.add(ARMING_HELPERS[name])
        target = functions.get(name)
        if target is not None and target is not node:
            for sub in ast.walk(target):
                if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) \
                        and sub.value.id == "ToolType" and _arms(target):
                    armed.add(ToolType[sub.attr])
                if isinstance(sub, ast.Attribute) and sub.attr in ARMING_HELPERS:
                    armed.add(ARMING_HELPERS[sub.attr])
    return armed


def _arms(function: ast.AST) -> bool:
    return any(
        isinstance(sub, ast.Attribute) and sub.attr in {"set_active_tool", "start_split_shape"}
        for sub in ast.walk(function)
    )


def test_view_only_menu_entries_arm_no_prompting_tool(prompting_tools: set[ToolType]) -> None:
    """Every ``view_only=`` action or connection whose handler arms a tool arms a tool that
    does not prompt (the Reference point entry and the shapes' split entry today)."""
    found: set[ToolType] = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = {
            n.name: n for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        enclosing: dict[ast.AST, list[ast.Assign]] = {}
        for fn in functions.values():
            assigns = [n for n in ast.walk(fn) if isinstance(n, ast.Assign)]
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Call):
                    enclosing[sub] = assigns
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(
                call.func, "id", None)
            keywords = {k.arg: k.value for k in call.keywords}
            if name == "bind_action":
                slot = keywords.get("triggered")
            elif name == "bind_signal":
                slot = call.args[1] if len(call.args) > 1 else None
            else:
                continue
            if "view_only" not in keywords or slot is None:
                continue
            armed = _armed_by(slot, functions)
            # A local the slot uses (``start = getattr(view, "start_split_shape")``) is read
            # from its assignment in the enclosing function.
            used = {n.id for n in ast.walk(slot) if isinstance(n, ast.Name)}
            for assign in enclosing.get(call, ()):
                if any(isinstance(t, ast.Name) and t.id in used for t in assign.targets):
                    armed |= _armed_by(assign.value, functions)
            assert not armed & prompting_tools, (
                f"{path.relative_to(REPO)}:{call.lineno}: a view_only entry arms "
                f"{sorted(t.name for t in armed & prompting_tools)}, which prompts"
            )
            found |= armed
    assert {ToolType.REFERENCE_POINT, ToolType.SPLIT} <= found, "the scan resolves the entries"
