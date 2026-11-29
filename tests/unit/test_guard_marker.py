"""Every test that walks the repository carries the ``guard`` marker (#1054, ADR-085).

A guard test reads the files of the repository (source, tests, documents,
workflows) and fails when a rule is broken; it does not run product code. Before
a push, the developer runs ``pytest tests/ -m "guard and not perf"`` beside the
tests that ``scripts/affected_tests.py`` selects, so a guard the marker misses
would run only on CI.

The scan parses each ``tests/**/test_*.py`` file. A test walks when its body, its
decorators or a fixture it requests - followed through the module's own
functions, methods and module-level names - calls ``rglob``, ``os.walk`` or runs
``git ls-files``. Each walking test needs the marker: on the module
(``pytestmark``), on its class or on the test itself. A file that only walks a
``tmp_path`` tree, or that walks with a stated reason not to be a guard, is in
``NOT_A_GUARD``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"

#: Files that walk a tree but are not guards: file -> reason. Exact: a stale key fails.
NOT_A_GUARD: dict[str, str] = {
    "tests/integration/test_download_stats_report.py": "walks the tmp_path site it builds",
    "tests/integration/test_scene3d_plants.py": "walks tmp_path profile folders",
    "tests/integration/test_script_isolation.py": "walks the tmp_path home of a script run",
    "tests/integration/test_translation_gate.py": "walks a tmp_path copy of the project",
    "tests/integration/test_wiki_publication.py": "walks a tmp_path source repository",
    "tests/unit/test_download_stats.py": "walks tmp_path output",
    "tests/unit/test_download_stats_report.py": "walks tmp_path output",
    "tests/unit/test_frozen_inventory.py": "walks tmp_path wheels",
}


def _is_walk(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "rglob":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "walk" and (
                isinstance(func.value, ast.Name) and func.value.id == "os"):
            return True
    return isinstance(node, ast.Constant) and node.value == "ls-files"


def _has_guard(decorators: list[ast.expr]) -> bool:
    for decorator in decorators:
        for child in ast.walk(decorator):
            if isinstance(child, ast.Attribute) and child.attr == "guard":
                return True
    return False


def _pytestmark_guard(body: list[ast.stmt]) -> bool:
    for node in body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            value = node.value
            if value is not None and any(
                    isinstance(c, ast.Attribute) and c.attr == "guard" for c in ast.walk(value)):
                return True
    return False


def _references(node: ast.AST, owner: str | None) -> set[str]:
    """Module names and same-class methods a definition uses."""
    found = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.add(child.id)
        elif isinstance(child, ast.arg):
            found.add(child.arg)  # a fixture requested by name
        elif (owner and isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
              and child.value.id in {"self", "cls", owner}):
            found.add(f"{owner}.{child.attr}")
    return found


def walking_tests(source: str) -> dict[str, bool]:
    """Each test that walks the tree -> whether it carries the ``guard`` marker.

    The key ``*`` stands for a walk at module level outside any definition.
    """
    tree = ast.parse(source)
    module_guard = _pytestmark_guard(tree.body)
    definitions: dict[str, tuple[bool, set[str]]] = {}
    tests: dict[str, bool] = {}  # name -> marked
    loose_walk = False

    def define(name: str, node: ast.AST, owner: str | None) -> None:
        direct = any(_is_walk(child) for child in ast.walk(node))
        definitions[name] = (direct, _references(node, owner))

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            define(node.name, node, None)
            if node.name.startswith("test"):
                tests[node.name] = module_guard or _has_guard(node.decorator_list)
        elif isinstance(node, ast.ClassDef):
            class_guard = module_guard or _has_guard(node.decorator_list) or _pytestmark_guard(
                node.body)
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    name = f"{node.name}.{item.name}"
                    define(name, item, node.name)
                    if node.name.startswith("Test") and item.name.startswith("test"):
                        tests[name] = class_guard or _has_guard(item.decorator_list)
                else:
                    define(f"{node.name}.<body>", item, node.name)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        define(name.id, node, None)
        elif any(_is_walk(child) for child in ast.walk(node)):
            loose_walk = True

    walking = {name for name, (direct, _) in definitions.items() if direct}
    changed = True
    while changed:
        changed = False
        for name, (_, references) in definitions.items():
            owner = name.split(".")[0] if "." in name else None
            uses = references | ({f"{owner}.<body>"} if owner else set())
            if name not in walking and uses & walking:
                walking.add(name)
                changed = True
    result = {name: marked for name, marked in tests.items() if name in walking}
    if loose_walk:
        result["*"] = module_guard
    return result


def unmarked_walkers(root: Path = ROOT) -> dict[str, list[str]]:
    """Files under ``tests/`` with walking tests that lack the marker."""
    found: dict[str, list[str]] = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or rel in NOT_A_GUARD:
            continue
        missing = [name for name, marked in walking_tests(path.read_text(encoding="utf-8")).items()
                   if not marked]
        if missing:
            found[rel] = missing
    return found


def test_every_walking_test_carries_the_guard_marker() -> None:
    assert unmarked_walkers() == {}, (
        "these tests walk the repository: add `pytestmark = pytest.mark.guard` to the module, "
        "or @pytest.mark.guard to the test or its class, or a reason in NOT_A_GUARD")


def test_the_exemptions_are_exact() -> None:
    stale = []
    for rel in NOT_A_GUARD:
        path = ROOT / rel
        if not path.is_file() or not walking_tests(path.read_text(encoding="utf-8")):
            stale.append(rel)
    assert stale == [], f"NOT_A_GUARD names files that no longer walk: {stale}"


@pytest.mark.parametrize("walk", [
    'sorted(ROOT.rglob("*.py"))',
    'list(os.walk(ROOT))',
    'subprocess.run(["git", "ls-files", "-z"], cwd=ROOT)',
])
def test_a_planted_walk_without_the_marker_is_reported(tmp_path: Path, walk: str) -> None:
    """The control: the scan finds an unmarked walker, through a helper and a fixture."""
    (tmp_path / "tests").mkdir()
    planted = tmp_path / "tests" / "test_planted.py"
    planted.write_text(
        "import os, subprocess\nimport pytest\n\n"
        f"def _files():\n    return {walk}\n\n"
        "@pytest.fixture\ndef tree():\n    return _files()\n\n"
        "def test_direct():\n    assert _files()\n\n"
        "def test_by_fixture(tree):\n    assert tree\n\n"
        "class TestRule:\n    def _scan(self):\n        return _files()\n\n"
        "    def test_method(self):\n        assert self._scan()\n\n"
        "def test_does_not_walk():\n    assert True\n",
        encoding="utf-8")
    assert unmarked_walkers(tmp_path) == {
        "tests/test_planted.py": ["test_direct", "test_by_fixture", "TestRule.test_method"]}


def test_the_marker_on_the_module_the_class_or_the_test_satisfies_the_scan() -> None:
    source = (
        "import pytest\nfrom pathlib import Path\nR = Path('.')\n\n"
        "@pytest.mark.guard\ndef test_marked():\n    assert list(R.rglob('*'))\n\n"
        "@pytest.mark.guard\nclass TestRule:\n    def test_m(self):\n        assert list(R.rglob('*'))\n\n"
        "def test_unmarked():\n    assert list(R.rglob('*'))\n")
    assert walking_tests(source) == {"test_marked": True, "TestRule.test_m": True,
                                     "test_unmarked": False}
    marked_module = "import pytest\npytestmark = [pytest.mark.guard]\n" + source
    assert set(walking_tests(marked_module).values()) == {True}


def test_a_module_level_walk_feeds_the_tests_that_use_it() -> None:
    source = (
        "import pytest\nfrom pathlib import Path\n"
        "MODULES = sorted(Path('.').rglob('*.py'))\n\n"
        "@pytest.mark.parametrize('path', MODULES)\ndef test_each(path):\n    assert path\n\n"
        "def test_other():\n    assert True\n")
    assert walking_tests(source) == {"test_each": False}
