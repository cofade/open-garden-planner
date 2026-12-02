"""Tests pinning the public constraint-solving boundary (issue #1132).

Ensures ``ui/operations/constraints.py`` and ``ui/constraint_solving.py`` use
the public interface instead of reaching into private ``CanvasView._*``,
``DragConstraints._*``, ``AddConstraintCommand._*`` or ``constraint_tool._*``
internals, and that the dead ``CanvasView.commit_command`` shim is gone.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from open_garden_planner.ui.canvas.canvas_view import CanvasView

pytestmark = pytest.mark.guard

REPO_ROOT = Path(__file__).resolve().parents[2]
OPS_CONSTRAINTS = (
    REPO_ROOT / "src" / "open_garden_planner" / "ui" / "operations" / "constraints.py"
)
CONSTRAINT_SOLVING = (
    REPO_ROOT / "src" / "open_garden_planner" / "ui" / "constraint_solving.py"
)


def _private_attr_accesses(path: Path, target_names: set[str]) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr.startswith("_")
            and isinstance(node.value, ast.Name)
            and node.value.id in target_names
        ):
            found.append(f"{node.value.id}.{node.attr} (line {node.lineno})")
    return found


def _private_imports_from(path: Path, module_suffix: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith(module_suffix):
            for alias in node.names:
                if alias.name.startswith("_"):
                    found.append(f"{node.module}.{alias.name} (line {node.lineno})")
    return found


def test_constraint_operations_have_no_private_view_command_or_tool_calls() -> None:
    bad_attrs = _private_attr_accesses(OPS_CONSTRAINTS, {"view", "command", "constraint_tool"})
    assert bad_attrs == [], f"Private accesses in ui/operations/constraints.py: {bad_attrs}"

    bad_imports = _private_imports_from(OPS_CONSTRAINTS, "constraint_tool")
    assert bad_imports == [], f"Private constraint_tool imports: {bad_imports}"


def test_constraint_solving_module_uses_public_interfaces() -> None:
    bad_attrs = _private_attr_accesses(
        CONSTRAINT_SOLVING, {"view", "DragConstraints", "constraint_tool"}
    )
    assert bad_attrs == [], f"Private accesses in ui/constraint_solving.py: {bad_attrs}"

    bad_imports = _private_imports_from(CONSTRAINT_SOLVING, "constraint_tool")
    assert bad_imports == [], f"Private constraint_tool imports: {bad_imports}"


def test_commit_command_shim_is_removed() -> None:
    assert not hasattr(CanvasView, "commit_command")
    assert "commit_command" not in OPS_CONSTRAINTS.read_text(encoding="utf-8")


def _function_node(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {path}")


def test_solver_implementations_do_not_reach_into_private_command_or_view_state() -> None:
    drag_path = (
        REPO_ROOT / "src" / "open_garden_planner" / "ui" / "canvas" / "drag_constraints.py"
    )
    for fn_name in ("compute_edge_length_constraint_moves", "solve_with_convergence"):
        fn = _function_node(drag_path, fn_name)
        bad = [
            f"{n.value.id}.{n.attr} (line {n.lineno})"
            for n in ast.walk(fn)
            if isinstance(n, ast.Attribute)
            and n.attr.startswith("_")
            and isinstance(n.value, ast.Name)
            and n.value.id in {"command", "host"}
        ]
        assert bad == [], f"Private accesses in {fn_name}: {bad}"

    tool_path = (
        REPO_ROOT / "src" / "open_garden_planner" / "core" / "tools" / "constraint_tool.py"
    )
    rot_fn = _function_node(tool_path, "plan_edge_rotation")
    bad_rot = [
        f"{n.value.id}.{n.attr} (line {n.lineno})"
        for n in ast.walk(rot_fn)
        if isinstance(n, ast.Attribute)
        and n.attr.startswith("_")
        and isinstance(n.value, ast.Name)
        and n.value.id == "view"
    ]
    assert bad_rot == [], f"Private view accesses in plan_edge_rotation: {bad_rot}"
