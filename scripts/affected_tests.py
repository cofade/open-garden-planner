"""Select the local tests that the changed files can affect (#1054, ADR-085).

CI runs the full suite. Before a push, a developer runs the tests this tool
selects and the guard set (``-m guard``). Run it, then the two commands it
prints::

    venv/Scripts/python.exe scripts/affected_tests.py

The changed files are ``git diff --name-only $(git merge-base origin/master HEAD)``
plus the staged, unstaged and untracked files. ``--base REF`` replaces
``origin/master``; ``--files a b c`` replaces the git commands. ``--root DIR``
reads another checkout of the repository (the replay of old pull requests).

Each rule is applied to each changed file and the selection is the union:

1. a ``conftest.py``, ``pyproject.toml``, ``uv.lock`` or ``pylock.toml``: FULL;
2. a ``tests/**/test_*.py`` file: that file;
3. another ``.py`` file under ``tests/`` (a helper): every test file that reaches it;
4. a ``src/open_garden_planner/**/*.py`` module: every test file that reaches it;
5. a ``scripts/**/*.py`` or ``installer/*.py`` file: every test file that reaches it;
6. any other file under ``src/`` (and, beyond the issue's table, a data file
   under ``tests/`` or ``scripts/``): every test file that names it or its parent
   folder, or reaches a module that does; FULL when there is none;
7. ``docs/**``, ``*.md``, ``.claude/**``, ``.agents/**``, ``.codex/**``,
   ``.github/**``, ``quality/**``, ``installer/**``: the test files that name the
   file (the guard set covers the rest: ``tests/unit/test_guard_marker.py``);
8. anything else: FULL.

"Reaches" is the import closure: every ``import`` at any depth of the syntax
tree (also inside functions and ``if TYPE_CHECKING``), every string constant that
names a first-party module (``monkeypatch.setattr("open_garden_planner.x.y", ...)``,
``-m open_garden_planner``), every script or installer module named by its file
name (a subprocess), and the non-autouse ``conftest.py`` fixtures the file asks
for by name. A module that a ``conftest.py`` imports itself - at module level, in
a hook or in an autouse fixture - selects every test under that conftest. A
changed ``__init__.py`` counts as a change of every module in its package. A
change under ``src/`` never selects nothing: when no test file reaches it, the
answer is FULL.

The exit code is 0, also for FULL. Only a usage error exits non-zero.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess  # nosec B404 - fixed git commands, no shell
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "venv/Scripts/python.exe"
FULL_COMMAND = f"{PYTHON} -m pytest tests/ -v"
GUARD_COMMAND = f'{PYTHON} -m pytest tests/ -m "guard and not perf"'
#: A selection of this many test files or fewer runs serially: worker start-up
#: costs more than it saves (8.10.4, "Small targeted runs are slower").
SERIAL_LIMIT = 10
#: Rule 1. Any ``conftest.py`` belongs here too (``_rule``).
FULL_FILES = frozenset({"pyproject.toml", "uv.lock", "pylock.toml"})
#: Rule 7.
NO_TEST_PREFIXES = (
    "docs/", ".claude/", ".agents/", ".codex/", ".github/", "quality/", "installer/",
)
#: Top-level first-party packages and the folder each one lives in.
PACKAGES = {
    "open_garden_planner": "src/open_garden_planner",
    "tests": "tests",
    "scripts": "scripts",
    "installer": "installer",
}
#: Folders whose ``.py`` files a test can start as a subprocess by file name.
RUNNABLE = ("scripts/", "installer/")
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
        runnable = {rel.rsplit("/", 1)[-1]: rel for rel in repo.texts if rel.startswith(RUNNABLE)}
        for rel, tree in trees.items():
            name = module_name(rel) or ""
            edges = repo.resolve_all(import_targets(tree, name, rel.endswith("__init__.py")))
            if _RUNS_APP.search(repo.texts[rel]):
                edges |= repo.resolve("open_garden_planner.__main__")
            if is_test_file(rel):
                text = repo.texts[rel]
                edges |= {target for file, target in runnable.items() if file in text}
                if module_marked(tree, "guard"):
                    repo.guard_files.add(rel)
            edges.discard(rel)
            repo.edges[rel] = edges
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
            if conftest.direct & targets:
                selected |= {test for test in self.tests if test.startswith(conftest.folder + "/")}
        return selected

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


def module_marked(tree: ast.Module, marker: str) -> bool:
    """True when the module's ``pytestmark`` carries ``pytest.mark.<marker>``."""
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            value = node.value
            for child in ast.walk(value) if value is not None else ():
                if isinstance(child, ast.Attribute) and child.attr == marker and (
                    isinstance(child.value, ast.Attribute) and child.value.attr == "mark"
                ):
                    return True
    return False


@dataclass
class Change:
    file: str
    rules: list[int] = field(default_factory=list)
    selected: set[str] = field(default_factory=set)
    full: str | None = None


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


def classify(repo: Repository, rel: str) -> Change:
    """Apply every rule to one changed file."""
    change = Change(rel)
    name = rel.rsplit("/", 1)[-1]
    exists = (repo.root / rel).is_file()
    is_py = rel.endswith(".py")
    matched = False
    if name == "conftest.py" or rel in FULL_FILES:
        change.rules.append(1)
        change.full = f"{rel} configures every test"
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
        if not exists and not is_test_file(rel):
            change.full = f"{rel} was deleted or moved; its importers are not known"
            return change
        if exists:
            change.selected |= repo.tests_reaching(_rule_targets(repo, rel))
        if rule == 4 and not change.selected:
            change.full = f"no test file reaches {rel}"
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
        if not change.selected:
            change.full = f"no test file or module names {name} or its folder"
            return change
    if rel.startswith(NO_TEST_PREFIXES) or rel.endswith(".md"):
        matched = True
        change.rules.append(7)
        change.selected |= {t for t in repo.tests if _names_file(repo.texts[t], rel)}
    if not matched:
        change.rules.append(8)
        change.full = f"no rule decides for {rel}"
    return change


@dataclass
class Selection:
    changes: list[Change]
    selected: list[str]
    full: list[str]
    guard_files: list[str]
    commands: list[str]


def select(repo: Repository, files: Iterable[str]) -> Selection:
    changes = [classify(repo, rel) for rel in sorted(set(files))]
    full = [change.full for change in changes if change.full]
    selected = sorted(set().union(*(change.selected for change in changes)))
    if not full and selected and len(selected) == len(repo.tests):
        full.append("the selection is every test file")
    if full:
        commands = [FULL_COMMAND]
    else:
        # A file whose pytestmark is `guard` runs in the second command.
        own = [test for test in selected if test not in repo.guard_files]
        commands = []
        if own:
            serial = " -n 0" if len(own) <= SERIAL_LIMIT else ""
            commands.append(f'{PYTHON} -m pytest {" ".join(own)} -m "not perf"{serial}')
        commands.append(GUARD_COMMAND)
    return Selection(changes, selected, full, sorted(repo.guard_files), commands)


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
        "reasons": selection.full,
        "selected": selection.selected,
        "test_files": len(repo.tests),
        "guard_files": selection.guard_files,
        "commands": selection.commands,
        "changes": [
            {"file": c.file, "rules": c.rules, "selected": len(c.selected), "full": c.full}
            for c in selection.changes
        ],
    }


def report(selection: Selection) -> str:
    lines = []
    if selection.full:
        lines.append("FULL")
        lines += [f"  reason: {reason}" for reason in selection.full]
    lines += selection.commands
    lines.append("")
    lines.append("| Changed file | Rule | Selected test files |")
    lines.append("|---|---|---|")
    for change in selection.changes:
        count = "FULL" if change.full else str(len(change.selected))
        rules = ", ".join(str(rule) for rule in change.rules)
        lines.append(f"| {change.file} | {rules} | {count} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default="origin/master", help="the ref to diff against")
    parser.add_argument("--files", nargs="+", help="the changed files (no git)")
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository checkout")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not (root / "tests").is_dir():
        parser.error(f"{root} has no tests/ folder")
    files = [f.replace("\\", "/") for f in args.files] if args.files else changed_files(root, args.base)
    repo = Repository.scan(root)
    selection = select(repo, files)
    print(json.dumps(as_json(selection, repo), indent=2) if args.json else report(selection))
    return 0


if __name__ == "__main__":
    sys.exit(main())
