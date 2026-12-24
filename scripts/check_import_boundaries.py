"""Enforce module-level layering, allowing local and TYPE_CHECKING adapters.

The empty exception set is a shrink-only baseline. A future exception requires
an ADR and independent review; never regenerate it from violations.

A second rule holds the modules that are Qt-free logic with QtCore only
(``QT_CORE_ONLY``): none of them may reach ``PyQt6.QtWidgets`` or
``PyQt6.QtGui`` through the eager imports of the modules it names. The layer
rule cannot see that: ``core`` may use QtGui freely, so a widget class added to
``core/i18n.py`` made the task generator and the soil service depend on widgets
without one forbidden edge (#792, review round 1).
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Iterator
from pathlib import Path

LAYERS = {
    "models": {"models"},
    "config": {"config", "models"},
    "core": {"core", "models", "config"},
    "services": {"services", "core", "models", "config"},
    "agent_api": {"agent_api", "services", "core", "models", "config"},
    "assistant": {"assistant", "agent_api", "services", "core", "models", "config"},
    "ui": {"ui", "assistant", "services", "core", "models", "config"},
}
# Compatibility paths are part of the same leaf, not an app dependency.
COMPATIBILITY = {"app.settings": "config.settings", "app.paths": "config.paths"}
EXCEPTIONS: frozenset[tuple[str, str]] = frozenset()
#: Function-level imports that cross a layer, shrink-only (#1177 P2 #17). A core module
#: may import ``ui`` inside a function to avoid a cycle; that is a debt, not a licence to
#: grow. The baseline is the measured total; ``--update-baseline`` only lowers it.
FUNCTION_BASELINE = Path("quality/import-boundaries-baseline.json")
#: Modules whose own eager import closure stays off the widget modules. What a
#: PARENT package's ``__init__`` imports is not part of a module's closure:
#: ``services/__init__.py`` loads the autosave service, a different debt.
QT_CORE_ONLY = (
    "core/i18n.py",
    "services/soil_service.py",
    "services/task_generator.py",
)
WIDGET_MODULES = ("PyQt6.QtWidgets", "PyQt6.QtGui")
#: Packages that must not import PyQt6 at all, at any guard or nesting level.
QT_FREE_PACKAGES: frozenset[str] = frozenset({"assistant"})


def _type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def eager_imports(tree: ast.AST, module: str) -> Iterator[tuple[int, str]]:
    """Imports executed at module/class scope, including try/if/with blocks."""

    def visit(node: ast.AST) -> Iterator[tuple[int, str]]:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            return
        if isinstance(node, ast.If) and _type_checking(node.test):
            for child in node.orelse:
                yield from visit(child)
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".")[: -node.level]
                target = ".".join([*base, *([node.module] if node.module else [])])
            else:
                target = node.module or ""
            # Include imported names, so `from open_garden_planner import ui`
            # and `from . import ui` cannot escape the rule.
            for alias in node.names:
                yield node.lineno, target + "." + alias.name
        for child in ast.iter_child_nodes(node):
            yield from visit(child)

    yield from visit(tree)


def check_source(source: str, relative: str) -> list[str]:
    layer = relative.split("/")[0]
    if layer not in LAYERS:
        return []
    module = "open_garden_planner." + relative.removesuffix(".py").replace("/", ".")
    errors = []
    for line, target in eager_imports(ast.parse(source), module):
        if not target.startswith("open_garden_planner."):
            continue
        target = target.removeprefix("open_garden_planner.")
        for old, new in COMPATIBILITY.items():
            if target == old or target.startswith(old + "."):
                target = new + target[len(old) :]
                break
        destination = target.split(".")[0]
        if (
            destination in {*LAYERS, "app"}
            and destination not in LAYERS[layer]
            and (relative, target) not in EXCEPTIONS
        ):
            errors.append(f"{relative}:{line}: {layer} -> {target}")
    return errors


def _first_party_file(root: Path, target: str) -> Path | None:
    """The file an eager import target loads: the longest module path that exists."""
    parts = target.removeprefix("open_garden_planner.").split(".")
    for length in range(len(parts), 0, -1):
        base = root.joinpath(*parts[:length])
        if base.with_suffix(".py").is_file():
            return base.with_suffix(".py")
        if (base / "__init__.py").is_file():
            return base / "__init__.py"
    return None


def check_qt_core_only(root: Path, modules: tuple[str, ...] = QT_CORE_ONLY) -> list[str]:
    """Widget imports reachable through the eager imports of a QtCore-only module."""
    errors = []
    for start in modules:
        via: dict[Path, Path | None] = {}
        pending: list[tuple[Path, Path | None]] = [(root / start, None)]
        while pending:
            path, parent = pending.pop()
            if path in via or not path.is_file():
                continue
            via[path] = parent
            relative = path.relative_to(root).as_posix()
            module = "open_garden_planner." + relative.removesuffix(".py").replace("/", ".")
            for line, target in eager_imports(ast.parse(path.read_text(encoding="utf-8")), module):
                if target.startswith(WIDGET_MODULES):
                    chain, step = [f"{relative}:{line}"], parent
                    while step is not None:
                        chain.append(step.relative_to(root).as_posix())
                        step = via[step]
                    errors.append(
                        f"{start}: QtCore-only, but reaches {target.rsplit('.', 1)[0]} at "
                        + " <- ".join(chain))
                elif target.startswith("open_garden_planner."):
                    found = _first_party_file(root, target)
                    if found is not None:
                        pending.append((found, path))
    return sorted(set(errors))


def check_qt_free_packages(
    root: Path, packages: frozenset[str] = QT_FREE_PACKAGES
) -> list[str]:
    """Every PyQt6 import inside a Qt-free package, in any import form."""
    errors: list[str] = []
    for pkg in sorted(packages):
        directory = root / pkg
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                targets: list[str] = []
                if isinstance(node, ast.Import):
                    targets = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    targets = [node.module]
                for target in targets:
                    if target == "PyQt6" or target.startswith("PyQt6."):
                        errors.append(
                            f"{relative}:{node.lineno}: {pkg} is Qt-free, must not "
                            f"import {target}"
                        )
    return sorted(errors)


def check_repo(root: Path) -> list[str]:
    errors = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        errors.extend(check_source(path.read_text(encoding="utf-8"), relative))
    errors.extend(check_qt_core_only(root))
    errors.extend(check_qt_free_packages(root))
    return errors


# ------------------------------------------------- function-level cross-layer budget


def _function_imports(tree: ast.AST, module: str) -> Iterator[tuple[int, str]]:
    """Imports written inside a function body (not a TYPE_CHECKING block).

    ``eager_imports`` deliberately skips function bodies. They still create a layer
    edge at call time, and the count is what #1177 P2 #17 puts under a shrink-only
    budget. Each import is yielded once, however deeply nested the function is.
    """

    def visit(node: ast.AST, in_function: bool) -> Iterator[tuple[int, str]]:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            in_function = True
        if not in_function and isinstance(node, ast.If) and _type_checking(node.test):
            for child in node.orelse:
                yield from visit(child, in_function)
            return
        if in_function and isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
            return
        if in_function and isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".")[: -node.level]
                target = ".".join([*base, *([node.module] if node.module else [])])
            else:
                target = node.module or ""
            for alias in node.names:
                yield node.lineno, target + "." + alias.name
            return
        for child in ast.iter_child_nodes(node):
            yield from visit(child, in_function)

    yield from visit(tree, False)


def _cross_layer(relative: str, target: str) -> bool:
    """Whether an import target crosses the declaring module's layer."""
    layer = relative.split("/")[0]
    if layer not in LAYERS:
        return False
    if not target.startswith("open_garden_planner."):
        return False
    target = target.removeprefix("open_garden_planner.")
    for old, new in COMPATIBILITY.items():
        if target == old or target.startswith(old + "."):
            target = new + target[len(old) :]
            break
    destination = target.split(".")[0]
    return (
        destination in {*LAYERS, "app"}
        and destination not in LAYERS[layer]
        and (relative, target) not in EXCEPTIONS
    )


def function_level_counts(root: Path) -> dict[str, int]:
    """Cross-layer imports written inside functions, per file."""
    counts: dict[str, int] = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative.split("/")[0] not in LAYERS:
            continue
        module = "open_garden_planner." + relative.removesuffix(".py").replace("/", ".")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found = sum(
            1 for _line, target in _function_imports(tree, module)
            if _cross_layer(relative, target)
        )
        if found:
            counts[relative] = found
    return counts


def load_function_baseline(root: Path) -> int:
    path = root / FUNCTION_BASELINE
    if not path.is_file():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    total = data.get("total") if isinstance(data, dict) else None
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise ValueError(f"{FUNCTION_BASELINE}: expected {{'total': <non-negative int>}}")
    return total


def check_function_budget(
    package_root: Path, repo_root: Path, *, counts: dict[str, int] | None = None
) -> list[str]:
    """The function-level cross-layer count against its shrink-only baseline."""
    counts = counts if counts is not None else function_level_counts(package_root)
    total = sum(counts.values())
    baseline = load_function_baseline(repo_root)
    if total > baseline:
        files = ", ".join(
            f"{name} ({count})" for name, count in sorted(
                counts.items(), key=lambda item: (-item[1], item[0])
            )[:8]
        )
        return [
            f"function-level cross-layer imports grew from {baseline} to {total} "
            f"({files}). A core module reaches ui only through a function to break a "
            "cycle; extract the shared code into core, or, if the new edge is the only "
            "option, raise it deliberately in review (the baseline is shrink-only)."
        ]
    if total < baseline:
        return [
            f"function-level cross-layer imports fell from {baseline} to {total}; "
            "lower the baseline with --update-baseline"
        ]
    return []


def write_function_baseline(package_root: Path, repo_root: Path) -> tuple[int, list[str]]:
    """Lower the baseline to the current count; refuse to raise it."""
    counts = function_level_counts(package_root)
    total = sum(counts.values())
    baseline = load_function_baseline(repo_root)
    if total > baseline:
        return baseline, [
            f"refusing to raise the function-level baseline from {baseline} to {total}"
        ]
    (repo_root / FUNCTION_BASELINE).parent.mkdir(parents=True, exist_ok=True)
    (repo_root / FUNCTION_BASELINE).write_text(
        json.dumps({"total": total}, indent=2) + "\n", encoding="utf-8"
    )
    return total, []


def _package_and_repo(root: Path) -> tuple[Path, Path]:
    """The package source root and the repository root for ``root``."""
    if (root / "src/open_garden_planner").is_dir():
        return root / "src/open_garden_planner", root
    if root.name == "open_garden_planner" and len(root.parents) > 1:
        return root, root.parents[1]
    return root, root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1] / "src/open_garden_planner"
    )
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--count", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    package_root, repo_root = _package_and_repo(root)
    if args.count:
        counts = function_level_counts(package_root)
        print(f"{sum(counts.values())} function-level cross-layer import(s)")
        for name, count in sorted(counts.items()):
            print(f"  {count:3d} {name}")
        return 0
    if args.update_baseline:
        total, errors = write_function_baseline(package_root, repo_root)
        for error in errors:
            print(error)
        if errors:
            return 1
        print(f"wrote {FUNCTION_BASELINE.as_posix()} ({total} function-level imports)")
        return 0
    counts = function_level_counts(package_root)
    errors = check_repo(package_root)
    errors += check_function_budget(package_root, repo_root, counts=counts)
    if errors:
        print("\n".join(errors))
        return 1
    total = sum(counts.values())
    print(
        f"Import boundaries passed (zero exceptions; {len(QT_CORE_ONLY)} QtCore-only "
        f"modules; {total} function-level cross-layer import(s))."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
