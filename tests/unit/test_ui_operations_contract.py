"""The rules every operation body module keeps (#813, ADR-084).

``scripts/check_import_boundaries.py`` sees module-level imports only, so these scans
look at every scope: ``ui/operations`` imports nothing from ``agent_api`` or ``app``
(the bodies reach the agent's helpers through ``core.agent``/``services.agent``), no
body opens a window (a dialog's answer is a parameter of the operation) and no body
reads the selection (the items arrive as ids or as a list).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import open_garden_planner
from open_garden_planner.core.operations import OPERATIONS
from tests.unit.test_operations_registry import forbidden, imports_at_any_scope

SRC = Path(open_garden_planner.__file__).parent
PACKAGE = SRC / "ui" / "operations"
MODULES = sorted(PACKAGE.glob("*.py"))
FORBIDDEN = ("open_garden_planner.agent_api", "open_garden_planner.app")
#: Names that open a window or run a nested event loop.
WINDOW_NAMES = {"QMessageBox", "QFileDialog", "QInputDialog", "QDialog", "QColorDialog",
                "exec", "exec_"}
#: The package every scanned module is in, for resolving relative imports.
PACKAGE_PARTS = ["open_garden_planner", "ui", "operations"]


@pytest.mark.guard
def test_the_scan_covers_every_domain() -> None:
    names = {path.stem for path in MODULES}
    assert names >= {"__init__", "context", "resolve", "constraints", "files", "garden",
                     "geometry", "history", "layers", "objects", "plan", "properties", "render"}


@pytest.mark.guard
@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_agent_api_or_app_import_at_any_scope(path: Path) -> None:
    names = imports_at_any_scope(path.read_text(encoding="utf-8"), PACKAGE_PARTS)
    assert forbidden(names, FORBIDDEN) == []


@pytest.mark.guard
@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_body_opens_a_window(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    used |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    used |= {alias.name.split(".")[-1] for node in ast.walk(tree)
             if isinstance(node, ast.ImportFrom | ast.Import) for alias in node.names}
    assert sorted(used & WINDOW_NAMES) == []


#: The accessors that read (or set) the current selection. An operation receives its
#: items as ids or as a list; it never asks the scene, the view or a panel what is
#: selected. ``selection_tree`` and ``top_level_selection`` are not here on purpose:
#: they are pure functions of the list they are handed (``delete_items`` walks its
#: own items' subtrees with ``selection_tree``), whatever their names suggest.
#: The scan is by name and not transitive: it catches a direct accessor in
#: ``ui/operations``, not a helper defined elsewhere that reads the selection inside.
SELECTION_NAMES = {
    "sole_selected",            # ui/view3d/selection_bridge: scene.selectedItems() read
    "select_by_ids",            # ui/canvas/select_by_id: writes the selection
    "replace_selection",        # ui/canvas/select_by_id: writes the selection
    "selectedIndexes",          # an item view's selection
    "currentItem",              # an item view's current row
    "currentRow",               # an item view's current row
    "selectedItems",            # QGraphicsScene: what is selected now
    "selectionArea",            # QGraphicsScene: the rubber band
    "isSelected",               # QGraphicsItem: one item's selected flag
    "setSelected",              # QGraphicsItem: change the selection
    "clearSelection",           # QGraphicsScene: change the selection
    "effective_selection",      # CanvasView: the selection the panels act on (#771)
    "_effective_selection",     # GardenPlannerApp: the same, with a test fallback
    "selected_record_ids",      # ui/view3d/selection_bridge: the 3D view's selection
    "selection_hint",           # 3D workspace: counts scene.selectedItems()
    "selectionModel",           # an item view's selection
    "normalize_context_menu_selection",  # makes a right-clicked item the selection
}


def selection_reads(source: str) -> set[str]:
    """The selection accessors ``source`` uses as an attribute, a call or an import.

    A docstring or comment that mentions ``selectedItems()`` is not code and is not
    seen; nor is a local variable that happens to be named like one (``selected_ids``).
    """
    tree = ast.parse(source)
    used = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    used |= {node.func.id for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    used |= {alias.asname or alias.name.split(".")[-1] for node in ast.walk(tree)
             if isinstance(node, ast.ImportFrom | ast.Import) for alias in node.names}
    return used & SELECTION_NAMES


@pytest.mark.guard
@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_body_reads_the_selection(path: Path) -> None:
    """``ui/operations`` never reads the selection (docs/05 §5.6, §8.19, ADR-084)."""
    assert sorted(selection_reads(path.read_text(encoding="utf-8"))) == []


@pytest.mark.guard
@pytest.mark.parametrize(
    "planted",
    [
        "def body(ctx):\n    return ctx.scene.selectedItems()\n",
        "def body(ctx):\n    return [i for i in ctx.view.effective_selection()]\n",
        "def body(ctx, item):\n    return item.isSelected()\n",
        "from open_garden_planner.ui.view3d.selection_bridge import selected_record_ids\n",
    ],
)
def test_the_selection_scan_is_not_blind(planted: str) -> None:
    assert selection_reads(planted)


@pytest.mark.guard
def test_the_selection_scan_ignores_docstrings_and_list_helpers() -> None:
    source = (
        'def body(ctx, items):\n'
        '    """Unlike the GUI, which works off selectedItems(), this takes ids."""\n'
        '    selected_ids = {1}\n'
        '    return selection_tree(items), top_level_selection(items), selected_ids\n'
    )
    assert selection_reads(source) == set()


@pytest.mark.guard
def test_the_window_scan_is_not_blind() -> None:
    planted = ast.parse("from PyQt6.QtWidgets import QMessageBox\nQMessageBox(None).exec()\n")
    used = {alias.name for node in ast.walk(planted) if isinstance(node, ast.ImportFrom)
            for alias in node.names}
    used |= {node.attr for node in ast.walk(planted) if isinstance(node, ast.Attribute)}
    assert used & WINDOW_NAMES == {"QMessageBox", "exec"}


def test_every_body_module_registers_into_the_one_registry() -> None:
    """Importing the app's host registers every domain; each spec names its module."""
    import open_garden_planner.app.agent_host  # noqa: F401  (imports every domain)

    domains = {spec.domain for spec in OPERATIONS.values()}
    assert domains == {"constraints", "editing", "files", "garden", "geometry", "guilds",
                       "history", "layers", "libraries", "network", "objects", "plan",
                       "plan_data", "plan_setup", "properties", "recipes", "render", "selection",
                       "settings", "sun_clock", "view3d", "view_state"}
    for spec in OPERATIONS.values():
        assert spec.fn.__module__ == f"open_garden_planner.ui.operations.{spec.domain}"
        assert next(iter(spec.params), None) != "ctx"
