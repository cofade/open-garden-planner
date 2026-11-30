"""The rules every operation body module keeps (#813, ADR-084).

``scripts/check_import_boundaries.py`` sees module-level imports only, so these scans
look at every scope: ``ui/operations`` imports nothing from ``agent_api`` or ``app``
(the bodies reach the agent's helpers through ``core.agent``/``services.agent``), and
no body opens a window (a dialog's answer is a parameter of the operation).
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
    assert names >= {"__init__", "context", "resolve", "files", "garden", "geometry",
                     "history", "layers", "objects", "plan", "properties", "render"}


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
    assert domains == {"files", "garden", "geometry", "history", "layers", "objects",
                       "plan", "properties", "render"}
    for spec in OPERATIONS.values():
        assert spec.fn.__module__ == f"open_garden_planner.ui.operations.{spec.domain}"
        assert next(iter(spec.params), None) != "ctx"
