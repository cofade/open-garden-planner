"""The shared source index of the guard tests (#1055): one cached read per process."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests import source_index

pytestmark = pytest.mark.guard


def test_files_are_sorted_and_skip_byte_code_and_environments() -> None:
    found = source_index.files("tests")
    assert list(found) == sorted(found)
    assert Path(source_index.__file__).resolve() in found
    assert all(source_index.SKIPPED_FOLDERS.isdisjoint(path.relative_to(source_index.REPO).parts)
               for path in found)
    assert all(path.suffix == ".py" and path.is_file() for path in found)


def test_files_of_the_whole_repository_skip_the_virtual_environment() -> None:
    found = source_index.files("", "pyvenv.cfg")
    assert found == ()


def test_files_answers_the_same_tuple_twice() -> None:
    assert source_index.files("src") is source_index.files("src")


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
    with pytest.raises(ValueError, match="not a repository file"):
        source_index.text(planted)
    with pytest.raises(ValueError, match="not a repository file"):
        source_index.tree(planted)


def test_tree_raises_for_a_file_that_does_not_parse(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the uncached functions, so the planted file enters no cache."""
    broken = tmp_path / "broken.py"
    broken.write_text("def f(:\n", encoding="utf-8")
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "text", source_index.text.__wrapped__)
    with pytest.raises(SyntaxError):
        source_index.tree.__wrapped__(broken)
