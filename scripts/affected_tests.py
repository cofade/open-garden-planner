"""Select the local tests that the changed files can affect (#1054, ADR-085).

CI runs the full suite. Before a push, a developer runs the tests this tool
selects and the guard set (``-m guard``). Run it, then the commands it
prints::

    venv/Scripts/python.exe scripts/affected_tests.py

The changed files are ``git diff --name-only $(git merge-base origin/master HEAD)``
plus the staged, unstaged and untracked files. ``--base REF`` replaces
``origin/master``; ``--files a b c`` replaces the git commands. ``--root DIR``
reads another checkout of the repository (the replay of old pull requests).

Each rule is applied to each changed file and the selection is the union:

1. a ``conftest.py``, ``pyproject.toml``, ``uv.lock``, ``pylock.toml``, a file under
   ``.github/workflows/`` or ``.github/actions/``, or a pytest plug-in module (named by
   ``-p`` in ``pyproject.toml`` or a workflow, or in a conftest's ``pytest_plugins``):
   FULL;
2. a ``tests/**/test_*.py`` file: that file;
3. another ``.py`` file under ``tests/`` (a helper): every test file that reaches it;
4. a ``src/open_garden_planner/**/*.py`` module: every test file that reaches it;
5. a ``scripts/**/*.py`` or ``installer/*.py`` file: every test file that reaches it;
6. any other file under ``src/`` (and, beyond the issue's table, a data file
   under ``tests/`` or ``scripts/``): every test file that names it or its parent
   folder, or reaches a module that does, and every test file beside a ``tests/`` data
   file that builds a path from ``__file__``; FULL when there is none;
7. ``docs/**``, ``*.md``, ``.claude/**``, ``.agents/**``, ``.codex/**``,
   ``.github/**``, ``quality/**``, ``installer/**``: the test files that name the
   file (the guard set covers the rest: ``tests/unit/test_guard_marker.py``);
8. anything else: FULL.

"Reaches" is the import closure: every ``import`` at any depth of the syntax
tree (also inside functions and ``if TYPE_CHECKING``), every string constant that
names a first-party module (``monkeypatch.setattr("open_garden_planner.x.y", ...)``,
``-m open_garden_planner``), every script or installer module named by its file
name (a subprocess), and the non-autouse ``conftest.py`` fixtures the file asks
for by name. A computed import (``import_module("pkg." + name)``) depends on every
module under its longest literal prefix; one with no literal prefix in the test
harness makes every ``src/`` change FULL. A file under ``tests/`` that names a
``.py`` file of ``tests/``, ``scripts/`` or ``installer/`` (a subprocess, a driver,
``spec_from_file_location``) depends on it. What a ``conftest.py`` reaches itself -
at module level, in a hook or in an autouse fixture, through its whole import
closure - selects every test under that conftest. A changed ``__init__.py`` counts
as a change of every module in its package. A deleted or moved ``.py`` file is
FULL. A change under ``src/`` never selects nothing: when no test file reaches it,
the answer is FULL. The rules err toward FULL: a test the selection misses is
still run by CI's full suite.

FULL comes in two kinds. ``FULL (harness)`` is a global harness change (rule 1, a
file a conftest loads itself, a deleted or moved ``.py`` file, a file no rule
decides): run ``pytest tests/ -v`` locally. ``FULL (closure)`` means only that the
import closure, or a computed import with no literal prefix, reaches every test:
the tool then prints the direct set - the changed test files, the test files that
import a changed module directly (one hop, ``from pkg import changed`` and a
computed-import prefix included) and the test files that name a changed file -
with the guard set and the selected perf tests; CI's full run is the gate for
the rest.

The exit code is 0, also for FULL. Only a usage error exits non-zero.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import sqlite3
import subprocess  # nosec B404 - fixed git commands, no shell
import sys
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "venv/Scripts/python.exe"
FULL_COMMAND = f"{PYTHON} -m pytest tests/ -v"
GUARD_COMMAND = f'{PYTHON} -m pytest tests/ -m "guard and not perf"'
#: A selection of this many test files or fewer runs serially: worker start-up
#: costs more than it saves (8.10.4, "Small targeted runs are slower").
SERIAL_LIMIT = 10
#: Rule 1. Any ``conftest.py`` belongs here too (``classify``).
FULL_FILES = frozenset({"pyproject.toml", "uv.lock", "pylock.toml"})
FULL_PREFIXES = (".github/workflows/", ".github/actions/")
#: ``-p name`` on a pytest command line (``-p no:x`` disables a plug-in).
_PLUGIN = re.compile(r"(?<![\w-])-p\s*([A-Za-z_][\w.]*)")
#: A test CI never runs: Windows-only (CI's test runners are Linux) or the opt-in
#: render tier, when no workflow names the file.
_WINDOWS_ONLY = re.compile(
    r"""sys\.platform\s*!=\s*["']win32["']|not\s+sys\.platform\.startswith\(["']win""")
_RENDER_TIER = re.compile(r"\brender_tier\b|OGP_RENDER3D")
PERF_COMMAND = f"{PYTHON} -m pytest {{files}} -m perf -n 0"
#: The two kinds of FULL: a global harness change (run the full suite locally), and
#: an import closure that reaches every test (run the direct set; CI runs the rest).
HARNESS, CLOSURE = "harness", "closure"
#: Rule 7.
NO_TEST_PREFIXES = (
    "docs/", ".claude/", ".agents/", ".codex/", ".github/", "quality/", "installer/",
)

#: Review-tooling-only patterns (#1352, D3): when every changed file matches one
#: of these, the selection is the review tests + guard set, not the full closure.
_REVIEW_TOOLING = (
    re.compile(r"^scripts/review_[a-z_]+\.py$"),
    re.compile(r"^scripts/ci_(?:timing_followup|flake_rerun)\.py$"),
    re.compile(r"^tests/unit/test_review_[a-z_]+\.py$"),
    re.compile(r"^tests/integration/test_review_[a-z_]+\.py$"),
    re.compile(r"^tests/unit/test_ci_(?:change_scope|timing_followup|flake_rerun)\.py$"),
    re.compile(r"^\.agents/skills/ogp-review-learning/"),
    re.compile(r"^\.claude/skills/ogp-review-learning/"),
    re.compile(r"^\.codex/agents/(?:senior-reviewer|ogp-3d-reviewer)\.toml$"),
    re.compile(r"^\.claude/agents/(?:senior-reviewer|ogp-3d-reviewer)\.md$"),
)


def _is_review_tooling(rel: str) -> bool:
    """True when ``rel`` is a review-tooling-only file (#1352, D3)."""
    return any(pattern.match(rel) for pattern in _REVIEW_TOOLING)


def _review_test_files(repo: Repository) -> set[str]:
    """The test files that exercise the review tooling (#1352, D3)."""
    return {
        test for test in repo.tests
        if re.match(r"^tests/(?:unit|integration)/test_(?:review|ci_)[a-z_]+\.py$", test)
    }
#: Top-level first-party packages and the folder each one lives in.
PACKAGES = {
    "open_garden_planner": "src/open_garden_planner",
    "tests": "tests",
    "scripts": "scripts",
    "installer": "installer",
}
#: Folders whose ``.py`` files the test harness can name by file name: a
#: subprocess, a driver, ``spec_from_file_location``.
RUNNABLE = ("scripts/", "installer/", "tests/")
#: A ``.py`` file name in text, as a name of its own.
_PY_NAME = re.compile(r"(?<![\w.-])(\w+\.py)(?![\w-])")
#: File names too common to stand for one file.
_COMMON_NAMES = frozenset({"__init__.py", "__main__.py", "conftest.py", "main.py"})
#: Marker targets ``import_targets`` yields for a computed import.
PREFIX, DYNAMIC = "\0prefix:", "\0dynamic"
_DOTTED = re.compile(r"(?:open_garden_planner|tests|scripts|installer)(?:\.\w+)+")
#: `[python, "-m", "open_garden_planner"]` starts the whole application.
_RUNS_APP = re.compile(r"""["']-m["']\s*,\s*["']open_garden_planner["']""")


def module_name(rel: str) -> str | None:
    """The dotted module name of a repository-relative ``.py`` path."""
    if not rel.endswith(".py"):
        return None
    for package, folder in PACKAGES.items():
        if rel.startswith(folder + "/"):
            parts = [package, *rel[len(folder) + 1 : -3].split("/")]
            if parts[-1] == "__init__":
                parts.pop()
            return ".".join(parts)
    return None


def is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return rel.startswith("tests/") and name.startswith("test_") and name.endswith(".py")


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _is_fixture(decorator: ast.expr) -> tuple[bool, bool]:
    """(is a pytest fixture, is autouse) for one decorator."""
    call = decorator if isinstance(decorator, ast.Call) else None
    target = call.func if call else decorator
    name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
    if name != "fixture":
        return False, False
    autouse = any(
        keyword.arg == "autouse" and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in (call.keywords if call else [])
    )
    return True, autouse


def import_targets(node: ast.AST, module: str, is_package: bool) -> Iterator[str]:
    """Every dotted name that ``node`` imports, at every depth of its tree.

    ``from package import name`` yields ``package`` and ``package.name``: the
    caller keeps whichever of the two is a module.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Import):
            for alias in child.names:
                yield alias.name
        elif isinstance(child, ast.ImportFrom):
            if child.level:
                package = module.split(".") if is_package else module.split(".")[:-1]
                base = package[: len(package) - (child.level - 1)]
                target = ".".join([*base, *([child.module] if child.module else [])])
            else:
                target = child.module or ""
            yield target
            for alias in child.names:
                yield f"{target}.{alias.name}"
        elif (isinstance(child, ast.Constant) and isinstance(child.value, str)
              and _DOTTED.fullmatch(child.value)):
            yield child.value
        elif isinstance(child, ast.Call) and _is_import_call(child) and child.args:
            first = child.args[0]
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                prefix = _literal_prefix(first)
                yield PREFIX + prefix if prefix else DYNAMIC


def _is_import_call(call: ast.Call) -> bool:
    """``importlib.import_module(...)``, ``import_module(...)`` or ``__import__(...)``."""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    return name in {"import_module", "__import__"}


def _literal_prefix(node: ast.expr) -> str:
    """The literal start of a computed module name: ``"pkg." + x`` or ``f"pkg.{x}"``."""
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        node = node.left
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        head = node.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            return head.value
    return ""


@dataclass
class Conftest:
    """What one ``conftest.py`` makes every test under it, or some tests, depend on."""

    folder: str
    #: Modules it imports itself: at module level, in a hook, in an autouse fixture.
    direct: set[str] = field(default_factory=set)
    #: Non-autouse fixture name -> (the fixtures it requests, the modules it uses).
    fixtures: dict[str, tuple[set[str], set[str]]] = field(default_factory=dict)


@dataclass
class Repository:
    """The import graph of ``src/open_garden_planner``, ``tests``, ``scripts`` and ``installer``."""

    root: Path
    texts: dict[str, str] = field(default_factory=dict)
    modules: dict[str, str] = field(default_factory=dict)
    edges: dict[str, set[str]] = field(default_factory=dict)
    tests: list[str] = field(default_factory=list)
    conftests: list[Conftest] = field(default_factory=list)
    guard_files: set[str] = field(default_factory=set)
    #: Test files whose every test is marked ``perf`` / that hold any ``perf`` test.
    perf_only: set[str] = field(default_factory=set)
    perf_files: set[str] = field(default_factory=set)
    #: Test files whose every test carries either ``guard`` or ``perf`` (#1080).
    excluded_only: set[str] = field(default_factory=set)
    #: pytest plug-in modules (rule 1).
    plugins: set[str] = field(default_factory=set)
    #: Harness files under ``tests/`` with a computed import no prefix resolves.
    dynamic: set[str] = field(default_factory=set)
    #: Test files CI never runs (Windows-only, or the render tier outside the matrix).
    ci_never: set[str] = field(default_factory=set)
    workflow_text: str = ""
    _closures: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def scan(cls, root: Path) -> Repository:
        repo = cls(root=root)
        trees: dict[str, ast.Module] = {}
        for folder in PACKAGES.values():
            base = root / folder
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                rel = path.relative_to(root).as_posix()
                text = path.read_text(encoding="utf-8", errors="replace")
                try:
                    tree = ast.parse(text)
                except SyntaxError:
                    tree = ast.Module(body=[], type_ignores=[])
                repo.texts[rel] = text
                trees[rel] = tree
                name = module_name(rel)
                if name is not None:
                    repo.modules[name] = rel
        repo.tests = sorted(rel for rel in repo.texts if is_test_file(rel))
        runnable: dict[str, set[str]] = {}
        for rel in repo.texts:
            base = rel.rsplit("/", 1)[-1]
            if rel.startswith(RUNNABLE) and base not in _COMMON_NAMES:
                runnable.setdefault(base, set()).add(rel)
        for rel, tree in trees.items():
            name = module_name(rel) or ""
            targets = list(import_targets(tree, name, rel.endswith("__init__.py")))
            edges = repo.resolve_all(t for t in targets if not t.startswith("\0"))
            for target in targets:
                if target.startswith(PREFIX):
                    found = repo.under_prefix(target[len(PREFIX):])
                    edges |= found
                    if not found and rel.startswith("tests/"):
                        repo.dynamic.add(rel)
                elif target == DYNAMIC and rel.startswith("tests/"):
                    repo.dynamic.add(rel)
            text = repo.texts[rel]
            if _RUNS_APP.search(text):
                edges |= repo.resolve("open_garden_planner.__main__")
            if rel.startswith("tests/"):
                for base in set(_PY_NAME.findall(text)) & runnable.keys():
                    edges |= runnable[base]
            if is_test_file(rel):
                if module_marked(tree, "guard") or _all_tests_marked(tree, "guard"):
                    repo.guard_files.add(rel)
                if "mark.perf" in text:
                    repo.perf_files.add(rel)
                    if module_marked(tree, "perf") or _all_tests_marked(tree, "perf"):
                        repo.perf_only.add(rel)
                if _all_tests_marked_any(tree, ("guard", "perf")):
                    repo.excluded_only.add(rel)
            edges.discard(rel)
            repo.edges[rel] = edges
        repo.plugins = repo._plugins(trees)
        repo.ci_never = {
            test for test in repo.tests
            if (_WINDOWS_ONLY.search(repo.texts[test]) or _RENDER_TIER.search(repo.texts[test]))
            and test not in repo.workflow_text}
        for rel, tree in trees.items():
            if rel.rsplit("/", 1)[-1] == "conftest.py":
                repo.conftests.append(repo._read_conftest(rel, tree))
        for test in repo.tests:
            for conftest in repo.conftests_of(test):
                requested = _requested_names(trees[test])
                repo.edges[test] |= conftest_fixture_modules(conftest, requested)
        return repo

    def resolve(self, dotted: str) -> set[str]:
        """The files that importing ``dotted`` runs: each package on the way, then the module."""
        parts = dotted.split(".")
        found = set()
        for length in range(1, len(parts) + 1):
            rel = self.modules.get(".".join(parts[:length]))
            if rel is not None:
                found.add(rel)
        return found

    def under_prefix(self, prefix: str) -> set[str]:
        """Every module whose dotted name starts with ``prefix`` (a computed import)."""
        dotted = prefix.rstrip(".")
        if not dotted or not _DOTTED.match(dotted + ".x"):
            return set()
        found = self.resolve(dotted)
        start = dotted + "." if prefix.endswith(".") else dotted
        return found | {rel for name, rel in self.modules.items() if name.startswith(start)}

    def _plugins(self, trees: dict[str, ast.Module]) -> set[str]:
        """pytest plug-in modules: ``-p`` in ``pyproject.toml`` and the workflows, and
        every conftest's ``pytest_plugins``."""
        texts = []
        workflows = sorted([*(self.root / ".github").rglob("*.yml"),
                            *(self.root / ".github").rglob("*.yaml")])
        for path in [self.root / "pyproject.toml", *workflows]:
            if path.is_file():
                texts.append(path.read_text(encoding="utf-8", errors="replace"))
        self.workflow_text = "\n".join(texts[1:])
        names = {name for text in texts for name in _PLUGIN.findall(text)}
        pyproject = self.root / "pyproject.toml"
        if pyproject.is_file():
            try:
                data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError:
                data = {}
            entry = data.get("project", {}).get("entry-points", {}).get("pytest11", {})
            names |= {str(value).split(":")[0].strip() for value in entry.values()}
        for rel, tree in trees.items():
            if rel.rsplit("/", 1)[-1] != "conftest.py":
                continue
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "pytest_plugins" for t in node.targets):
                    names |= {c.value for c in ast.walk(node.value)
                              if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        found = set()
        for name in names:
            rel = self.modules.get(name)
            if rel is not None:
                found.add(rel)
        return found

    def resolve_all(self, names: Iterable[str]) -> set[str]:
        found: set[str] = set()
        for dotted in names:
            found |= self.resolve(dotted)
        return found

    def _read_conftest(self, rel: str, tree: ast.Module) -> Conftest:
        folder = rel.rsplit("/", 1)[0]
        name = module_name(rel) or ""
        conftest = Conftest(folder=folder)
        bindings: dict[str, set[str]] = {}
        for node in tree.body:
            if isinstance(node, ast.Import | ast.ImportFrom):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    if isinstance(node, ast.Import):
                        targets = [alias.name if alias.asname else bound]
                    else:
                        targets = list(import_targets(ast.Module(body=[node], type_ignores=[]),
                                                      name, False))
                    bindings.setdefault(bound, set()).update(self.resolve_all(targets))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                flags = [_is_fixture(decorator) for decorator in node.decorator_list]
                fixture = any(is_fixture for is_fixture, _ in flags)
                autouse = any(auto for _, auto in flags)
                used = self.resolve_all(import_targets(node, name, False))
                used |= {target for word in _names_in(node) for target in bindings.get(word, ())}
                if fixture and not autouse:
                    params = {arg.arg for arg in node.args.args}
                    conftest.fixtures[node.name] = (params, used)
                else:  # a hook, an autouse fixture or a helper run at import
                    conftest.direct |= used
            else:
                conftest.direct |= self.resolve_all(
                    import_targets(node, name, False))
        conftest.direct |= self.edges.get(rel, set())  # incl. files it names by path
        conftest.direct.discard(rel)
        return conftest

    def conftests_of(self, test: str) -> list[Conftest]:
        return [c for c in self.conftests if test.startswith(c.folder + "/")]

    def closure(self, start: str) -> set[str]:
        """Every file reachable from ``start``, ``start`` included."""
        if start not in self._closures:
            seen = {start}
            pending = [start]
            while pending:
                for target in self.edges.get(pending.pop(), ()):
                    if target not in seen:
                        seen.add(target)
                        pending.append(target)
            self._closures[start] = seen
        return self._closures[start]

    def tests_reaching(self, targets: set[str]) -> set[str]:
        """The test files whose closure contains one of ``targets``, plus the tests
        under each ``conftest.py`` that imports one of them itself."""
        selected = {test for test in self.tests if self.closure(test) & targets}
        for conftest in self.conftests:
            if self.conftest_reach(conftest) & targets:
                selected |= {test for test in self.tests if test.startswith(conftest.folder + "/")}
        return selected

    def direct_tests(self, rel: str) -> set[str]:
        """One hop from a changed file: the test file itself, the test files whose own
        imports name it (a parent ``__init__.py`` counts for its package), and the test
        files that name its file name."""
        targets = _rule_targets(self, rel) if rel.endswith(".py") else {rel}
        name = rel.rsplit("/", 1)[-1]
        found = {test for test in self.tests if test == rel or self.edges[test] & targets}
        if name not in _COMMON_NAMES:
            found |= {test for test in self.tests if name in self.texts[test]}
        return found

    def conftest_loading(self, rel: str) -> str | None:
        """The conftest or plug-in whose dependency closure holds a ``tests/``,
        ``scripts/`` or ``installer/`` file (``src/`` modules go through the closure rule)."""
        if rel.startswith("src/"):
            return None
        for conftest in self.conftests:
            if rel in self.conftest_reach(conftest):
                return f"{conftest.folder}/conftest.py"
        for plugin in sorted(self.plugins):
            if rel in self.closure(plugin):
                return f"the pytest plug-in {plugin}"
        return None

    def conftest_reach(self, conftest: Conftest) -> set[str]:
        """The whole import closure of what a conftest reaches itself."""
        reach: set[str] = set()
        for start in conftest.direct:
            reach |= self.closure(start)
        return reach

    def naming(self, word: str, among: Iterable[str], *, whole: bool = False) -> set[str]:
        """Files whose text contains ``word``; with ``whole``, as a name of its own
        (``data`` matches ``"data"`` and ``/data/``, not ``data.json``)."""
        if not whole:
            return {rel for rel in among if word in self.texts[rel]}
        pattern = re.compile(rf"(?<![\w.-]){re.escape(word)}(?![\w.-])")
        return {rel for rel in among if pattern.search(self.texts[rel])}


def _names_in(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _requested_names(tree: ast.Module) -> set[str]:
    """Fixture names a test file can request: every argument name and string."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
    return names


def conftest_fixture_modules(conftest: Conftest, requested: set[str]) -> set[str]:
    """The modules the requested non-autouse fixtures use, through their own requests."""
    modules: set[str] = set()
    pending = [name for name in requested if name in conftest.fixtures]
    seen = set(pending)
    while pending:
        params, used = conftest.fixtures[pending.pop()]
        modules |= used
        for param in params:
            if param in conftest.fixtures and param not in seen:
                seen.add(param)
                pending.append(param)
    return modules


def _all_tests_marked_any(tree: ast.Module, markers: tuple[str, ...]) -> bool:
    """Every test function (also in ``Test*`` classes) carries at least one of ``markers``."""
    if any(module_marked(tree, m) for m in markers):
        return True

    def marked(node: ast.AST) -> bool:
        return any(
            _is_mark(d, m) for d in getattr(node, "decorator_list", []) for m in markers
        )

    tests = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
            tests.append(marked(node))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            whole = marked(node) or any(body_marked(node.body, m) for m in markers)
            tests += [whole or marked(item) for item in node.body
                      if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                      and item.name.startswith("test")]
    return bool(tests) and all(tests)


def _all_tests_marked(tree: ast.Module, marker: str) -> bool:
    """Every test function (also in ``Test*`` classes) carries ``pytest.mark.<marker>``."""
    def marked(node: ast.AST) -> bool:
        return any(_is_mark(d, marker) for d in getattr(node, "decorator_list", []))
    tests = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
            tests.append(marked(node))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            whole = marked(node)
            tests += [whole or marked(item) for item in node.body
                      if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                      and item.name.startswith("test")]
    return bool(tests) and all(tests)


def _is_mark(node: ast.expr, marker: str) -> bool:
    """``pytest.mark.<marker>`` itself (or called) - not a mark inside ``pytest.param``."""
    if isinstance(node, ast.Call):
        node = node.func
    return (isinstance(node, ast.Attribute) and node.attr == marker
            and isinstance(node.value, ast.Attribute) and node.value.attr == "mark")


def body_marked(body: list[ast.stmt], marker: str) -> bool:
    """True when ``body``'s ``pytestmark`` (a mark, or a list/tuple of marks) carries
    ``pytest.mark.<marker>`` — the one canonical definition shared with test_guard_marker (#1080)."""
    for node in body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            value = node.value
            marks = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
            if any(mark is not None and _is_mark(mark, marker) for mark in marks):
                return True
    return False


def module_marked(tree: ast.Module, marker: str) -> bool:
    """True when the module's ``pytestmark`` carries ``pytest.mark.<marker>``."""
    return body_marked(tree.body, marker)


@dataclass
class Change:
    file: str
    rules: list[int] = field(default_factory=list)
    selected: set[str] = field(default_factory=set)
    full: str | None = None
    #: ``harness`` (a global change: run the full suite) or ``closure`` (the closure
    #: reaches everything: run the direct set, CI runs the rest).
    level: str | None = None
    #: One hop: the changed test file, test files that import the changed module
    #: directly (also through a computed-import prefix) and test files that name it.
    direct: set[str] = field(default_factory=set)


def _rule_targets(repo: Repository, rel: str) -> set[str]:
    """The files a changed ``.py`` file stands for: a package's modules for ``__init__.py``."""
    if rel.endswith("/__init__.py"):
        folder = rel.rsplit("/", 1)[0] + "/"
        return {other for other in repo.texts if other.startswith(folder)}
    return {rel}


def _parent_name(rel: str) -> str:
    parts = rel.split("/")
    return parts[-2] if len(parts) > 1 else ""


def _names_file(text: str, rel: str) -> bool:
    """Rule 7: the text names the path, or both the file name and its folder's name."""
    name = rel.rsplit("/", 1)[-1]
    parent = _parent_name(rel)
    return rel in text or (name in text and (not parent or parent in text))


def _normalize_rel(path_str: str, root: Path) -> str | None:
    """Normalize a coverage file path to a repo-relative forward-slash path, or None if outside."""
    cleaned = path_str.replace("\\", "/")
    root_norm = str(root.resolve()).replace("\\", "/").rstrip("/")
    if cleaned.lower().startswith(root_norm.lower() + "/"):
        return cleaned[len(root_norm) + 1 :]
    p = Path(path_str)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None
    return cleaned.lstrip("./")


def _test_file_from_context(context: str) -> str | None:
    """Extract a test file path (``tests/...py``) from a pytest-cov dynamic context string."""
    if not context:
        return None
    node_id = context.split("|", 1)[0].strip()
    file_part = node_id.split("::", 1)[0].replace("\\", "/").lstrip("./")
    if is_test_file(file_part):
        return file_part
    return None


def build_coverage_map(coverage_db: Path, root: Path) -> dict[str, list[str]]:
    """Build a compact ``{source_rel: [test_file_rel, ...]}`` map from a ``--cov-context=test`` DB (#1109)."""
    mapping: dict[str, set[str]] = {}
    conn = sqlite3.connect(f"{coverage_db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        files_by_id: dict[int, str] = {}
        for fid, fpath in conn.execute("SELECT id, path FROM file"):
            rel = _normalize_rel(str(fpath), root)
            if rel is not None:
                files_by_id[int(fid)] = rel
        contexts_by_id: dict[int, str] = {}
        for cid, ctx in conn.execute("SELECT id, context FROM context"):
            test_rel = _test_file_from_context(str(ctx))
            if test_rel is not None:
                contexts_by_id[int(cid)] = test_rel
        for table in ("line_bits", "arc"):
            if table not in tables:
                continue
            for fid, cid in conn.execute(f"SELECT DISTINCT file_id, context_id FROM {table}"):  # nosec B608 - fixed allowlisted table names
                src_rel = files_by_id.get(int(fid))
                test_rel = contexts_by_id.get(int(cid))
                if src_rel is not None and test_rel is not None:
                    mapping.setdefault(src_rel, set()).add(test_rel)
    finally:
        conn.close()
    return {src: sorted(tests) for src, tests in sorted(mapping.items())}


def load_coverage_map(path: Path, root: Path) -> dict[str, set[str]]:
    """Load a compact JSON coverage map or a raw ``.coverage`` SQLite database (#1109)."""
    with path.open("rb") as stream:
        raw_head = stream.read(16)
    if raw_head.startswith(b"SQLite format 3"):
        built = build_coverage_map(path, root)
        return {src: set(tests) for src, tests in built.items()}
    data = json.loads(path.read_text(encoding="utf-8"))
    files_map = data.get("files", data) if isinstance(data, dict) else {}
    out: dict[str, set[str]] = {}
    if isinstance(files_map, dict):
        for src, tests in files_map.items():
            if isinstance(src, str) and isinstance(tests, list):
                out[src.replace("\\", "/")] = {
                    str(t).replace("\\", "/") for t in tests if isinstance(t, str)
                }
    return out


def classify(
    repo: Repository,
    rel: str,
    *,
    coverage_map: Mapping[str, set[str]] | None = None,
) -> Change:
    """Apply every rule to one changed file."""
    change = Change(rel)
    name = rel.rsplit("/", 1)[-1]
    exists = (repo.root / rel).is_file()
    is_py = rel.endswith(".py")
    matched = False
    change.direct = repo.direct_tests(rel) if exists else set()
    if name == "conftest.py" or rel in FULL_FILES or rel.startswith(FULL_PREFIXES):
        change.rules.append(1)
        change.full, change.level = f"{rel} configures every test", HARNESS
        return change
    if rel in repo.plugins:
        change.rules.append(1)
        change.full, change.level = f"{rel} is a pytest plug-in", HARNESS
        return change
    loader = repo.conftest_loading(rel)
    if loader is not None:
        change.rules.append(1)
        change.full, change.level = f"{rel} is loaded by {loader}", HARNESS
        return change
    if is_test_file(rel):
        matched = True
        change.rules.append(2)
        if exists:
            change.selected.add(rel)
    if is_py and rel.startswith(("tests/", "src/open_garden_planner/", "scripts/", "installer/")):
        rule = 3 if rel.startswith("tests/") else 4 if rel.startswith("src/") else 5
        if not (rule == 3 and is_test_file(rel)):
            matched = True
            change.rules.append(rule)
        if not exists:
            change.full = f"{rel} was deleted or moved; its importers are not known"
            change.level = HARNESS
            return change
        static_selected = repo.tests_reaching(_rule_targets(repo, rel))
        change.selected |= static_selected
        if coverage_map and rel in coverage_map:
            cov_tests = {t for t in coverage_map[rel] if t in repo.tests}
            change.selected |= cov_tests
            change.direct |= cov_tests
        if rule == 4 and repo.dynamic:
            change.full = (f"a computed import with no literal prefix in "
                           f"{sorted(repo.dynamic)[0]} can load any module")
            change.level = CLOSURE
            return change
        # The map may ADD evidence, never suppress the static floor: a source no
        # static test reaches is still a FULL (harness) run even when a stale map
        # happens to name one test (#1109 review).
        if rule == 4 and not static_selected:
            change.full, change.level = f"no test file reaches {rel}", HARNESS
            return change
    elif rel.startswith(("src/", "tests/", "scripts/")):
        matched = True
        change.rules.append(6)
        everything = list(repo.texts)
        # Both names, not the first that matches: a module that builds the path at run
        # time (`core/i18n.py` and the `.qm` catalogs) names only the folder.
        change.selected = repo.tests_reaching(repo.naming(name, everything))
        if _parent_name(rel):
            change.selected |= repo.tests_reaching(
                repo.naming(_parent_name(rel), everything, whole=True))
        if rel.startswith("tests/"):
            # A data file beside a test module: `Path(__file__).with_suffix(...)`,
            # `Path(__file__).parent / name`.
            folder = rel.rsplit("/", 1)[0] + "/"
            beside = {t for t in repo.tests if t.startswith(folder)
                      and "/" not in t[len(folder):] and "__file__" in repo.texts[t]}
            change.selected |= beside
            change.direct |= beside
        if not change.selected:
            change.full = f"no test file or module names {name} or its folder"
            change.level = HARNESS
            return change
    if rel.startswith(NO_TEST_PREFIXES) or rel.endswith(".md"):
        matched = True
        change.rules.append(7)
        change.selected |= {t for t in repo.tests if _names_file(repo.texts[t], rel)}
    if not matched:
        change.rules.append(8)
        change.full, change.level = f"no rule decides for {rel}", HARNESS
    return change


@dataclass
class Selection:
    changes: list[Change]
    selected: list[str]
    full: list[str]
    guard_files: list[str]
    commands: list[str]
    #: ``harness``, ``closure`` or ``None`` (a selection).
    level: str | None = None
    #: The direct set, printed as the commands of a ``closure`` FULL.
    direct: list[str] = field(default_factory=list)


def _commands(repo: Repository, files: list[str]) -> list[str]:
    """The selection command, the guard set and the selected perf tests."""
    # A file whose pytestmark is `guard` runs in the guard command; a file whose every
    # test is `perf` would collect nothing under `not perf`.
    own = [
        test for test in files
        if test not in repo.guard_files
        and test not in repo.perf_only
        and test not in repo.excluded_only
    ]
    commands = []
    if own:
        serial = " -n 0" if len(own) <= SERIAL_LIMIT else ""
        # Exclude `guard` here so per-function guard tests in a mixed file run
        # once (in GUARD_COMMAND) rather than in both printed commands (#1080).
        commands.append(f'{PYTHON} -m pytest {" ".join(own)} -m "not perf and not guard"{serial}')
    commands.append(GUARD_COMMAND)
    perf = [test for test in files if test in repo.perf_files]
    if perf:
        commands.append(PERF_COMMAND.format(files=" ".join(perf)))
    return commands


def select(
    repo: Repository,
    files: Iterable[str],
    *,
    coverage_map: Mapping[str, set[str]] | None = None,
) -> Selection:
    file_list = sorted(set(files))
    # #1352 D3: when every changed file is review-tooling-only, select the
    # review tests + guard set instead of the full import closure. Fail-closed:
    # any non-review file falls through to the normal rules.
    if file_list and all(_is_review_tooling(rel) for rel in file_list):
        review_tests = _review_test_files(repo)
        selected = sorted(review_tests)
        direct = sorted(review_tests)
        commands = _commands(repo, selected)
        changes = [
            Change(rel, rules=[9], selected=review_tests, direct=review_tests)
            for rel in file_list
        ]
        return Selection(
            changes, selected, [], sorted(repo.guard_files), commands, None, direct,
        )
    changes = [classify(repo, rel, coverage_map=coverage_map) for rel in file_list]
    full = [change.full for change in changes if change.full]
    selected = sorted(set().union(*(change.selected for change in changes)))
    direct = set().union(*(change.direct for change in changes))
    level = None
    if any(change.level == HARNESS for change in changes):
        level = HARNESS
    elif full or (selected and len(selected) == len(repo.tests)):
        level = CLOSURE
        if not full:
            full.append("the selection is every test file")
        # A test CI never runs (Windows-only, the render tier outside the matrix) has no
        # full run behind it: keep every one the closure reaches.
        direct |= set(selected) & repo.ci_never
    direct = sorted(direct)
    if level == HARNESS:
        commands = [FULL_COMMAND]
    elif level == CLOSURE:
        commands = _commands(repo, direct)
    else:
        commands = _commands(repo, selected)
    return Selection(changes, selected, full, sorted(repo.guard_files), commands, level, direct)


def changed_files(root: Path, base: str) -> list[str]:
    def git(*args: str) -> list[str]:
        out = subprocess.run(  # nosec B603 B607 - fixed git command, no shell
            ["git", *args], cwd=root, capture_output=True, text=True, check=True,
        ).stdout
        return [line.strip() for line in out.splitlines() if line.strip()]

    merge_base = git("merge-base", base, "HEAD")[0]
    files = set(git("diff", "--name-only", "--no-renames", merge_base, "HEAD"))
    files |= set(git("diff", "--name-only", "--no-renames"))
    files |= set(git("diff", "--name-only", "--no-renames", "--cached"))
    files |= set(git("ls-files", "--others", "--exclude-standard"))
    return sorted(files)


def as_json(selection: Selection, repo: Repository) -> dict[str, object]:
    return {
        "full": bool(selection.full),
        "level": selection.level,
        "reasons": selection.full,
        "direct": selection.direct,
        "selected": selection.selected,
        "test_files": len(repo.tests),
        "guard_files": selection.guard_files,
        "commands": selection.commands,
        "changes": [
            {"file": c.file, "rules": c.rules, "selected": len(c.selected), "full": c.full,
             "level": c.level, "direct": len(c.direct)}
            for c in selection.changes
        ],
    }


def report(selection: Selection) -> str:
    lines = []
    if selection.full:
        lines.append(f"FULL ({selection.level})")
        lines += [f"  reason: {reason}" for reason in selection.full]
        if selection.level == CLOSURE:
            lines.append(f"  run the direct set ({len(selection.direct)} test files); "
                         "CI's full run is the gate for the rest:")
    lines += selection.commands
    lines.append("")
    lines.append("| Changed file | Rule | Selected test files |")
    lines.append("|---|---|---|")
    for change in selection.changes:
        count = f"FULL ({change.level}), direct {len(change.direct)}" if change.full else str(
            len(change.selected))
        rules = ", ".join(str(rule) for rule in change.rules)
        lines.append(f"| {change.file} | {rules} | {count} |")
    return "\n".join(lines)




#: The CI workflow that publishes the compact map (#1109) and its artifact name.
COVERAGE_MAP_WORKFLOW = "coverage-map.yml"
COVERAGE_MAP_ARTIFACT = "coverage-map"
COVERAGE_MAP_CACHE = Path(".cache/coverage-map")


def fetch_coverage_map(
    root: Path, *, workflow: str = COVERAGE_MAP_WORKFLOW, branch: str = "master"
) -> Path | None:
    """Download the newest ``coverage-map`` artifact from ``branch``; never fatal.

    The trial's map is published by ``.github/workflows/coverage-map.yml``. A checkout
    without ``gh``, or with no successful run, falls back to the cached copy (if any), so
    the selection keeps working offline and the static graph remains the floor.
    """
    cache = root / COVERAGE_MAP_CACHE
    cached = cache / "coverage-map.json"
    gh = shutil.which("gh")
    if gh is None:
        return cached if cached.is_file() else None
    try:
        listed = subprocess.run(  # nosec B603 - fixed argv, no shell
            [gh, "run", "list", "--workflow", workflow, "--branch", branch,
             "--status", "success", "--limit", "1", "--json", "databaseId"],
            cwd=root, capture_output=True, text=True, timeout=60, check=False,
        )
        runs = json.loads(listed.stdout or "[]") if listed.returncode == 0 else []
        if not runs:
            return cached if cached.is_file() else None
        run_id = str(runs[0]["databaseId"])
        cache.mkdir(parents=True, exist_ok=True)
        downloaded = subprocess.run(  # nosec B603 - fixed argv, no shell
            [gh, "run", "download", run_id, "--name", COVERAGE_MAP_ARTIFACT,
             "--dir", str(cache)],
            cwd=root, capture_output=True, text=True, timeout=300, check=False,
        )
        if downloaded.returncode != 0 or not cached.is_file():
            return cached if cached.is_file() else None
        return cached
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return cached if cached.is_file() else None

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default="origin/master", help="the ref to diff against")
    parser.add_argument("--files", nargs="+", help="the changed files (no git)")
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository checkout")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--coverage-map",
        type=Path,
        default=None,
        help="optional per-test coverage map (JSON or .coverage SQLite DB) to union with the static graph (#1109)",
    )
    parser.add_argument(
        "--fetch-coverage-map",
        action="store_true",
        help="download the newest coverage map published by the coverage-map workflow and use it (#1109)",
    )
    parser.add_argument(
        "--build-coverage-map",
        type=Path,
        default=None,
        help="build a compact JSON coverage map from a --cov-context=test .coverage SQLite DB and exit (#1109)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="output path for --build-coverage-map (stdout if omitted)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.build_coverage_map is not None:
        cov_files = build_coverage_map(args.build_coverage_map, root)
        payload = json.dumps({"version": 1, "files": cov_files}, indent=2)
        if args.output is not None:
            args.output.write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
        return 0
    if not (root / "tests").is_dir():
        parser.error(f"{root} has no tests/ folder")
    files = [f.replace("\\", "/") for f in args.files] if args.files else changed_files(root, args.base)
    map_path = args.coverage_map
    if map_path is None and args.fetch_coverage_map:
        map_path = fetch_coverage_map(root)
        if map_path is None:
            print(
                "No coverage map is available (gh missing, no successful coverage-map run, "
                "or no cached copy); using the static import graph only.",
                file=sys.stderr,
            )
    cov_map = load_coverage_map(map_path, root) if map_path is not None else None
    repo = Repository.scan(root)
    selection = select(repo, files, coverage_map=cov_map)
    print(json.dumps(as_json(selection, repo), indent=2) if args.json else report(selection))
    return 0


if __name__ == "__main__":
    sys.exit(main())
