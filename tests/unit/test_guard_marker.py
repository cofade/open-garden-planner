"""Every test that walks the repository carries the ``guard`` marker (#1054, ADR-085).

A guard test reads the files of the repository (source, tests, documents,
workflows) and fails when a rule is broken; it does not run product code. Before
a push, the developer runs ``pytest tests/ -m "guard and not perf"`` beside the
tests that ``scripts/affected_tests.py`` selects, so a guard the marker misses
would run only on CI.

The scan parses each ``tests/**/test_*.py`` file. A test walks when its body, its
decorators or a fixture it requests - followed through the module's own
functions, methods and module-level names - calls ``rglob``, ``os.walk``, a
``glob`` over a repository folder, or runs ``git ls-files``. It also walks when
it calls a helper that walks (a function of a ``scripts/``, ``installer/`` or
``tests/`` module, such as ``scripts.check_skill_citations.check_repo``) or names
a walking script's file (a subprocess), unless it takes ``tmp_path``: then the
helper walks a temporary tree. Each walking test needs the marker: on the
module (``pytestmark``), on its class or on the test itself. A file that only
walks a ``tmp_path`` tree itself is in ``NOT_A_GUARD``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]

#: Walking tests that are not guards: ``file::test`` (or a whole ``file``) -> reason.
#: Exact: a key whose test or file no longer walks fails ``test_the_exemptions_are_exact``.
NOT_A_GUARD: dict[str, str] = {
    # Whole files: render-tier product tests (skipped without OGP_RENDER3D).
    "tests/integration/test_view3d_default_render.py": (
        "render-tier product tests; the workspace-gate helper they call reads its own run's log"),
    "tests/integration/test_view3d_workspace_render.py": (
        "render-tier product tests; the workspace-gate helper they call reads its own run's log"),
    # Single tests: each walks only a tree it planted.
    "tests/integration/test_download_stats_report.py::test_saved_snapshot_to_static_site_and_rebuild": "walks the tmp_path site it builds",
    "tests/integration/test_scene3d_plants.py::test_the_measuring_script_keeps_out_of_the_owner_s_stores": "walks tmp_path profile folders",
    "tests/integration/test_translation_gate.py::test_real_cli_refuses_incomplete_third_locale_without_writes": "walks a tmp_path copy of the project",
    "tests/integration/test_wiki_publication.py::test_check_is_offline_and_read_only": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_missing_canonical_section_fails_before_output": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_output_cannot_overwrite_source_or_directory": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_published_comparison_reports_changes_and_never_writes": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_render_is_deterministic_preserves_other_files_and_tracks_source": "walks a tmp_path source repository",
    "tests/unit/test_download_stats.py::test_a_rerun_with_the_same_answer_changes_no_byte": "walks tmp_path output",
    "tests/unit/test_download_stats.py::test_a_snapshot_older_than_the_latest_stored_one_is_refused": "walks tmp_path output",
    "tests/unit/test_download_stats_report.py::test_a_same_date_rerun_freezes_seed_before_replacing_snapshot": "walks tmp_path output",
    "tests/unit/test_frozen_inventory.py::test_hook_owner_outside_required_closure_is_included": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_non_pyz_inputs_also_select_their_wheel_owner": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_uninstalled_required_wheel_refuses_build": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_unowned_collected_wheel_file_refuses_build": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_vendored_record_precedes_container_and_preserves_both_versions": "walks tmp_path wheels",
    "tests/integration/test_script_isolation.py::test_a_script_run_as_a_script_reaches_none_of_the_users_stores": (
        "runs each script with a tmp_path home and walks that home"),
}
#: A test that takes one of these works on a temporary tree, so a walking helper
#: it calls walks that tree and not the repository.
TEMPORARY = frozenset({"tmp_path", "tmp_path_factory", "tmpdir"})
#: Folders whose modules a test calls as helpers: their walks count for the test.
HELPER_FOLDERS = ("scripts", "tests", "installer")


def _is_walk(node: ast.AST) -> bool:
    """``rglob``, ``os.walk``, ``git ls-files``, or a ``glob`` over a repository folder.

    A ``glob`` counts when its pattern recurses (``**``) or its receiver names a
    module constant (``ROOT``, ``DOCS``, ``WORKFLOWS``); a ``tmp_path`` glob does not.
    """
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "rglob":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "walk" and (
                isinstance(func.value, ast.Name) and func.value.id == "os"):
            return True
        if isinstance(func, ast.Attribute) and func.attr in {"glob", "iglob"}:
            recursive = any(isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                            and "**" in arg.value for arg in node.args)
            constant = any(isinstance(n, ast.Name) and n.id.isupper() and len(n.id) > 1
                           for n in ast.walk(func.value))
            return recursive or constant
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


def _module_of(rel: str) -> str:
    parts = rel.removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _bindings(tree: ast.Module, module: str) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Names imported at any depth: ``name -> (module, attribute)`` and ``alias -> module``."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    package = module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                kept = package[: len(package) - (node.level - 1)]
                base = ".".join([*kept, *([base] if base else [])])
            for alias in node.names:
                bound = alias.asname or alias.name
                names[bound] = (base, alias.name)
                modules.setdefault(bound, f"{base}.{alias.name}")
    return names, modules


def _definitions(tree: ast.Module) -> tuple[dict[str, ast.AST], list[ast.AST]]:
    """Top-level functions, classes, methods (``Class.method``) and assigned names;
    then the other statements of the module body."""
    found: dict[str, ast.AST] = {}
    loose: list[ast.AST] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found[node.name] = node
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        found[f"{node.name}.{item.name}"] = item
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        found[name.id] = node
        elif not isinstance(node, ast.Import | ast.ImportFrom):
            loose.append(node)
    return found, loose


def _walk_code(node: ast.AST) -> list[ast.AST]:
    """``ast.walk`` without type annotations: naming a class in a hint runs none of it."""
    found: list[ast.AST] = []
    pending = [node]
    while pending:
        current = pending.pop()
        found.append(current)
        for name, value in ast.iter_fields(current):
            if name in {"annotation", "returns"}:
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    pending.append(child)
    return found


def _temporary(node: ast.AST) -> bool:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return bool(TEMPORARY & {arg.arg for arg in node.args.args})
    return False


def _walking(tree: ast.Module, module: str, helpers: dict[str, set[str]],
             scripts: set[str]) -> tuple[set[str], set[str], dict[str, ast.AST]]:
    """(definitions that walk themselves, definitions that call a walking helper, all)."""
    names, modules = _bindings(tree, module)
    definitions, _ = _definitions(tree)

    def helper_call(node: ast.AST) -> bool:
        """A call of a walking helper function, or a string naming a walking script."""
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                if isinstance(func, ast.Name) and func.id in names:
                    source, attribute = names[func.id]
                    if attribute in helpers.get(source, ()):
                        return True
                elif (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                      and func.value.id in modules
                      and func.attr in helpers.get(modules[func.value.id], ())):
                    return True
            elif (isinstance(child, ast.Constant) and isinstance(child.value, str)
                  and any(re.search(rf"(?<![\w.-]){re.escape(script)}\b", child.value)
                          for script in scripts)):
                return True
        return False

    refs: dict[str, set[str]] = {}
    own: set[str] = set()
    borrowed: set[str] = set()
    for name, node in definitions.items():
        owner = name.split(".")[0] if "." in name else None
        used = set()
        for child in _walk_code(node):
            if isinstance(child, ast.Name):
                used.add(child.id)
            elif isinstance(child, ast.arg):
                used.add(child.arg)  # a fixture requested by name
            elif (owner and isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                  and child.value.id in {"self", "cls", owner}):
                used.add(f"{owner}.{child.attr}")
        refs[name] = used
        if any(_is_walk(child) for child in ast.walk(node)):
            own.add(name)
        elif not _temporary(node) and helper_call(node):
            borrowed.add(name)
    for found in (own, borrowed):
        changed = True
        while changed:
            changed = False
            for name, used in refs.items():
                if name in found or not used & found:
                    continue
                if found is borrowed and _temporary(definitions[name]):
                    continue
                found.add(name)
                changed = True
    return own, borrowed, definitions


def walking_helpers(root: Path = ROOT) -> tuple[dict[str, set[str]], set[str]]:
    """Helper module -> its walking top-level names, and the file names of walking scripts.

    A helper is a ``.py`` file under ``scripts/``, ``installer/`` or ``tests/`` that is
    not a test file; a name walks when it walks itself or calls another walking helper.
    """
    trees: dict[str, ast.Module] = {}
    for folder in HELPER_FOLDERS:
        for path in sorted((root / folder).rglob("*.py")):
            if "__pycache__" in path.parts or path.name.startswith("test_"):
                continue
            rel = path.relative_to(root).as_posix()
            trees[_module_of(rel)] = ast.parse(path.read_text(encoding="utf-8"))
    helpers: dict[str, set[str]] = {}
    changed = True
    while changed:
        changed = False
        for module, tree in trees.items():
            own, borrowed, _ = _walking(tree, module, helpers, set())
            names = {name.split(".")[0] for name in own | borrowed}
            if names - helpers.get(module, set()):
                helpers[module] = helpers.get(module, set()) | names
                changed = True
    scripts = {module.rsplit(".", 1)[-1] + ".py" for module in helpers
               if module.startswith(("scripts.", "installer."))}
    return helpers, scripts


def walking_tests(source: str, helpers: dict[str, set[str]] | None = None,
                  scripts: set[str] | None = None, module: str = "tests.probe") -> dict[str, bool]:
    """Each test that walks the tree -> whether it carries the ``guard`` marker.

    The key ``*`` stands for a walk at module level outside any definition.
    """
    tree = ast.parse(source)
    module_guard = _pytestmark_guard(tree.body)
    own, borrowed, definitions = _walking(tree, module, helpers or {}, scripts or set())
    _, loose = _definitions(tree)
    result: dict[str, bool] = {}
    for name, node in definitions.items():
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        owner, _, method = name.rpartition(".")
        if not method.startswith("test") or (owner and not owner.startswith("Test")):
            continue
        if name not in own | borrowed:
            continue
        marked = module_guard or _has_guard(node.decorator_list)
        if owner:
            cls = definitions[owner]
            assert isinstance(cls, ast.ClassDef)
            marked = marked or _has_guard(cls.decorator_list) or _pytestmark_guard(cls.body)
        result[name] = marked
    if any(_is_walk(child) for node in loose for child in ast.walk(node)):
        result["*"] = module_guard
    return result


def unmarked_walkers(root: Path = ROOT) -> dict[str, list[str]]:
    """Files under ``tests/`` with walking tests that lack the marker."""
    helpers, scripts = walking_helpers(root)
    found: dict[str, list[str]] = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or rel in NOT_A_GUARD:
            continue
        walks = walking_tests(path.read_text(encoding="utf-8"), helpers, scripts, _module_of(rel))
        missing = [name for name, marked in walks.items()
                   if not marked and f"{rel}::{name}" not in NOT_A_GUARD]
        if missing:
            found[rel] = missing
    return found


def test_every_walking_test_carries_the_guard_marker() -> None:
    assert unmarked_walkers() == {}, (
        "these tests walk the repository: add `pytestmark = pytest.mark.guard` to the module, "
        "or @pytest.mark.guard to the test or its class, or a reason in NOT_A_GUARD")


def test_the_exemptions_are_exact() -> None:
    helpers, scripts = walking_helpers()
    stale = []
    for key in NOT_A_GUARD:
        rel, _, name = key.partition("::")
        path = ROOT / rel
        walks = walking_tests(path.read_text(encoding="utf-8"), helpers, scripts,
                              _module_of(rel)) if path.is_file() else {}
        if not walks or (name and name not in walks):
            stale.append(key)
    assert stale == [], f"NOT_A_GUARD names files that no longer walk: {stale}"


@pytest.mark.parametrize("walk", [
    'sorted(ROOT.rglob("*.py"))',
    'list(os.walk(ROOT))',
    'subprocess.run(["git", "ls-files", "-z"], cwd=ROOT)',
    'sorted(DOCS.glob("*.md"))',
    'sorted(Path(".").glob("docs/**/*.md"))',
])
def test_a_planted_walk_without_the_marker_is_reported(tmp_path: Path, walk: str) -> None:
    """The control: the scan finds an unmarked walker, through a helper and a fixture."""
    (tmp_path / "tests").mkdir()
    planted = tmp_path / "tests" / "test_planted.py"
    planted.write_text(
        "import os, subprocess\nfrom pathlib import Path\nimport pytest\n\n"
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


def test_a_walk_inside_an_imported_helper_is_reported(tmp_path: Path) -> None:
    """The control for helpers: a test that calls a walking script function, or runs
    the script, walks; a test that hands the helper ``tmp_path`` does not."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check_tree.py").write_text(
        "from pathlib import Path\n\ndef _files(root):\n    return sorted(root.rglob('*.md'))\n\n"
        "def check_repo(root):\n    return [p for p in _files(root) if not p.read_text()]\n\n"
        "def unrelated():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_uses.py").write_text(
        "import subprocess\nfrom scripts.check_tree import check_repo, unrelated\n"
        "from scripts import check_tree as ct\n\nREPO = None\n\n"
        "def test_real_tree():\n    assert check_repo(REPO) == []\n\n"
        "def test_through_the_module():\n    assert ct.check_repo(REPO) == []\n\n"
        "def test_by_subprocess():\n    subprocess.run(['python', 'scripts/check_tree.py'])\n\n"
        "def test_planted_tree(tmp_path):\n    assert check_repo(tmp_path) == []\n\n"
        "def test_unrelated():\n    assert unrelated() == 1\n", encoding="utf-8")
    assert unmarked_walkers(tmp_path) == {"tests/test_uses.py": [
        "test_real_tree", "test_through_the_module", "test_by_subprocess"]}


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
