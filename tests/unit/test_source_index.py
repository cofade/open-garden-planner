"""The shared source index of the guard tests (#1055): one cached read per process."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests import source_index

pytestmark = pytest.mark.guard


def test_files_are_sorted_python_files_of_the_folder() -> None:
    found = source_index.files("tests")
    assert list(found) == sorted(found)
    assert Path(source_index.__file__).resolve() in found
    assert all(path.suffix == ".py" and path.is_file() for path in found)
    assert found is source_index.files("tests")


def test_files_skip_byte_code_environments_and_worktrees(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A planted tree through the uncached function, so it enters no cache."""
    for rel in ("a.py", "pkg/b.py", "pkg/__pycache__/c.py", "venv/Lib/d.py",
                ".venv/e.py", ".claude/worktrees/x/f.py", ".claude/skills/g.py", "pkg/h.txt"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "SKIPPED_PATHS",
                        frozenset({tmp_path / ".claude" / "worktrees"}))
    found = source_index.files.__wrapped__("")
    assert [path.relative_to(tmp_path).as_posix() for path in found] == [
        ".claude/skills/g.py", "a.py", "pkg/b.py"]
    assert [p.name for p in source_index.files.__wrapped__("pkg", "*")] == ["b.py", "h.txt"]


def test_tracked_files_are_absolute_repository_paths() -> None:
    tracked = source_index.tracked_files()
    assert tracked is source_index.tracked_files()
    assert source_index.REPO / "pyproject.toml" in tracked
    assert all(path.is_relative_to(source_index.REPO) for path in tracked)


def test_text_and_tree_return_the_same_object_on_the_second_call() -> None:
    path = Path(source_index.__file__).resolve()
    assert source_index.text(path) is source_index.text(path)
    assert source_index.tree(path) is source_index.tree(path)
    assert isinstance(source_index.tree(path), ast.Module)


def test_a_file_outside_the_repository_is_refused(tmp_path: Path) -> None:
    """A planted file is never cached: the index serves the repository's own tree."""
    planted = tmp_path / "planted.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    for refused in (planted, source_index.REPO / ".." / planted.name):
        with pytest.raises(ValueError, match="not a repository file"):
            source_index.text(refused)
        with pytest.raises(ValueError, match="not a repository file"):
            source_index.tree(refused)
    assert source_index.text_or_read(planted) == "x = 1\n"
    assert isinstance(source_index.tree_or_parse(planted), ast.Module)


def test_a_relative_path_is_checked_on_every_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cache hit does not skip the check: a relative path means the current folder."""
    monkeypatch.chdir(source_index.REPO)
    assert source_index.text(Path("pyproject.toml")) is source_index.text(
        source_index.REPO / "pyproject.toml")
    (tmp_path / "pyproject.toml").write_text("planted\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="not a repository file"):
        source_index.text(Path("pyproject.toml"))


def test_tree_raises_for_a_file_that_does_not_parse(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The error is raised on every call (functools.cache stores no exception), and the
    planted text is dropped again so nothing planted outlives the test."""
    broken = tmp_path / "broken.py"
    broken.write_text("def f(:\n", encoding="utf-8")
    with pytest.raises(SyntaxError):
        source_index.parse(broken)
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "SKIPPED_PATHS", frozenset())
    try:
        for _ in range(2):
            with pytest.raises(SyntaxError):
                source_index.tree(broken)
    finally:
        source_index._text.cache_clear()
