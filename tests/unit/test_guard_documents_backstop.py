"""A blunt backstop: a test that names a document carries the ``guard`` marker (#1060).

A documents-only pull request runs the guard set alone on CI (ADR-058, #1060), so a
test that reads a document and is not a guard first runs on ``master``.
``tests/unit/test_guard_marker.py`` finds walking tests by their shape and has known
gaps (#1080, #1090, #1096). This file is cruder on purpose: a test whose body, whose
fixtures in the same module or whose module-level constants contain a string that names
``docs/`` or a root ``*.md`` file must carry the marker, or be listed in
:data:`NOT_A_DOCUMENT_READER` with the reason. The list is exact: an entry that no
longer matches fails.

Known limits (none occurs today; #1096 owns the precise scan): a script helper that is
handed the root (``gdi.check(REPO)``) names no document, so only its hand mark protects
it; a root constant imported from another module, a cwd-relative ``Path("docs/...")``,
``async def`` tests and nested classes are not seen.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]

#: A ``docs`` path segment, or a ``*.md`` name with no folder (a root document).
DOCUMENT = re.compile(r"(^|/)docs(/|$)|^[^/\s]+\.md$")

#: Tests that name a document but do not read the repository's copy -> reason.
NOT_A_DOCUMENT_READER: dict[str, str] = {
    "tests/integration/test_ci_quality_workflows.py::test_lock_cli_rejects_altered_export_and_stale_manifest_without_repairs": (
        "copies README.md into a lock fixture because the package build needs the file"),
    "tests/integration/test_ci_quality_workflows.py::test_version_sync_cli_is_offline_transactional_and_idempotent": (
        "copies README.md into a lock fixture because the package build needs the file"),
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_generates_and_verifies_a_bundle": (
        "writes THIRD_PARTY_NOTICES.md into tmp_path"),
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_records_the_version_it_was_told": (
        "writes THIRD_PARTY_NOTICES.md into tmp_path"),
    "tests/integration/test_download_stats_report.py::test_saved_snapshot_to_static_site_and_rebuild": (
        "SUMMARY.md of a generated site in tmp_path"),
    "tests/unit/test_audit_metrics.py::test_metrics_snapshot_offline": (
        "counts files under docs/ for a metrics snapshot; asserts no document content"),
    "tests/unit/test_data_file_licenses.py::TestDataFileLicenses::test_provenance_md_exists": (
        "PROVENANCE.md under src/, not a document"),
    "tests/unit/test_download_stats_git.py::test_a_shallow_clone_publishes_onto_existing_history": (
        "SUMMARY.md of a tmp_path repository"),
    "tests/unit/test_download_stats_git.py::test_first_run_creates_an_orphan_branch_with_no_history_of_master": (
        "SUMMARY.md of a tmp_path repository"),
    "tests/unit/test_download_stats_git.py::test_next_run_extends_the_branch_and_an_unchanged_run_commits_nothing": (
        "SUMMARY.md of a tmp_path repository"),
    "tests/unit/test_download_stats_git.py::test_publish_never_force_pushes_over_a_diverged_remote": (
        "SUMMARY.md of a tmp_path repository"),
    "tests/unit/test_download_stats_git.py::test_publish_refuses_to_commit_when_data_is_not_the_data_worktree": (
        "SUMMARY.md of a tmp_path repository"),
    "tests/unit/test_doc_indexes.py::test_the_split_refuses_to_overwrite_an_edited_adr_file": (
        "a docs/ tree built in tmp_path"),
}


def _is_guard(decorators: list[ast.expr]) -> bool:
    for decorator in decorators:
        node = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(node, ast.Attribute) and node.attr == "guard":
            return True
    return False


def _module_marked(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.Assign) and "guard" in ast.unparse(node.value) and any(
                isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets):
            return True
    return False


def _strings(node: ast.AST) -> list[str]:
    return [c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str)]


def _names_a_document(strings: list[str]) -> bool:
    return any(DOCUMENT.search(text) for text in strings if "\n" not in text)


def _unmarked_document_tests() -> set[str]:
    """Unmarked tests that reach the repository and a string naming a document.

    A document named under ``tmp_path`` alone is a fixture, not a read: a test counts only
    when its reach also touches ``__file__`` or a module constant built from it.
    """
    found: set[str] = set()
    for path in sorted((ROOT / "tests").rglob("test_*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if _module_marked(tree):
            continue
        constants: dict[str, list[str]] = {}
        #: Module constants built from ``__file__``: the repository or a folder of it.
        rooted: set[str] = set()
        fixtures: dict[str, ast.FunctionDef] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                source = ast.unparse(node.value)
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        constants[target.id] = _strings(node.value)
                        if "__file__" in source or any(
                                re.search(rf"\b{name}\b", source) for name in rooted):
                            rooted.add(target.id)
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("test"):
                fixtures[node.name] = node
            if isinstance(node, ast.ClassDef):
                for member in node.body:
                    if isinstance(member, ast.FunctionDef) and not member.name.startswith("test"):
                        fixtures.setdefault(member.name, member)

        def reached(function: ast.FunctionDef, seen: set[str], constants: dict[str, list[str]] = constants,
                    rooted: set[str] = rooted, fixtures: dict[str, ast.FunctionDef] = fixtures,
                    ) -> tuple[list[str], bool]:
            # The docstring is prose, not a read.
            body = function.body[1:] if ast.get_docstring(function) else function.body
            nodes = [n for statement in body for n in ast.walk(statement)]
            texts = [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            texts += [text for decorator in function.decorator_list for text in _strings(decorator)]
            repository = False
            for node in nodes:
                if isinstance(node, ast.Name) and node.id in constants:
                    texts += constants[node.id]
                    repository = repository or node.id in rooted
                if isinstance(node, ast.Name) and node.id == "__file__":
                    repository = True
            requested = [arg.arg for arg in function.args.args]
            calls = {n.func.id for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            calls |= {n.func.attr for n in nodes if isinstance(n, ast.Call)
                      and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                      and n.func.value.id in {"self", "cls"}}
            for name in [*requested, *sorted(calls)]:
                if name in fixtures and name not in seen:
                    seen.add(name)
                    more, more_repository = reached(fixtures[name], seen)
                    texts += more
                    repository = repository or more_repository
            return texts, repository

        def visit(function: ast.FunctionDef, key: str, marked: bool) -> None:
            if marked or _is_guard(function.decorator_list):
                return
            texts, repository = reached(function, set())
            if repository and _names_a_document(texts):
                found.add(key)

        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test"):
                visit(node, f"{rel}::{node.name}", False)
            elif isinstance(node, ast.ClassDef):
                marked = _is_guard(node.decorator_list)
                for member in node.body:
                    if isinstance(member, ast.FunctionDef) and member.name.startswith("test"):
                        visit(member, f"{rel}::{node.name}::{member.name}", marked)
    return found


def test_every_test_that_names_a_document_is_a_guard() -> None:
    unmarked = _unmarked_document_tests() - set(NOT_A_DOCUMENT_READER)
    assert not unmarked, (
        "these tests name a document (docs/ or a root *.md) without the `guard` marker. A "
        "documents-only pull request runs the guard set alone (#1060), so mark each one, or "
        "list it in NOT_A_DOCUMENT_READER with the reason:\n  " + "\n  ".join(sorted(unmarked)))


def test_the_exemptions_are_exact() -> None:
    stale = set(NOT_A_DOCUMENT_READER) - _unmarked_document_tests()
    assert not stale, f"these exemptions no longer match a test: {sorted(stale)}"


_ROOTED = "from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\n"


@pytest.mark.parametrize(("source", "flagged"), [
    (_ROOTED + 'def test_x():\n    assert (ROOT / "docs/roadmap.md").read_text()\n', 1),
    (_ROOTED + 'README = ROOT / "README.md"\n\ndef test_x():\n    assert README.exists()\n', 1),
    # The review's wiki shape: a fixture copies the real docs/ into tmp_path.
    (_ROOTED + "import shutil\n\n@pytest.fixture\ndef repo(tmp_path):\n"
     '    shutil.copytree(ROOT / "docs", tmp_path / "docs")\n    return tmp_path\n\n'
     "def test_x(repo):\n    assert repo\n", 1),
    # The review's README shape: a class fixture built from __file__.
    ("class TestA:\n    @pytest.fixture\n    def path(self):\n"
     '        return Path(__file__).parent.parent.parent / "README.md"\n\n'
     "    def test_x(self, path):\n        assert path.exists()\n", 1),
    # The control: a document built under tmp_path alone.
    ('def test_x(tmp_path):\n    (tmp_path / "docs").mkdir()\n'
     '    (tmp_path / "README.md").write_text("")\n', 0),
    # Marked: not reported.
    (_ROOTED + '@pytest.mark.guard\ndef test_x():\n    assert (ROOT / "docs").is_dir()\n', 0),
])
def test_the_sweep_sees_the_shapes_it_was_written_for(
        source: str, flagged: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_planted.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert len(_unmarked_document_tests()) == flagged
