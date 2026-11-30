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
    """A planted tree through the uncached walk, so it enters no cache.

    ``__pycache__`` is skipped at any depth; ``venv`` and ``.venv`` and the worktrees
    only where they lie under the repository root. A nested ``venv`` folder is source:
    the guards' own ``rglob`` over ``src`` saw it, so the index lists it too.
    """
    for rel in ("a.py", "pkg/b.py", "pkg/__pycache__/c.py", "venv/Lib/d.py",
                ".venv/e.py", ".claude/worktrees/x/f.py", ".claude/skills/g.py", "pkg/h.txt",
                "src/pkg/venv/x.py", "src/pkg/.venv/y.py", "src/pkg/__pycache__/z.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "SKIPPED_PATHS",
                        frozenset({tmp_path / ".claude" / "worktrees"}))
    found = source_index._files.__wrapped__(".", "*.py")
    assert [path.relative_to(tmp_path).as_posix() for path in found] == [
        ".claude/skills/g.py", "a.py", "pkg/b.py", "src/pkg/.venv/y.py", "src/pkg/venv/x.py"]
    assert [p.name for p in source_index._files.__wrapped__("pkg", "*")] == ["b.py", "h.txt"]
    assert [p.relative_to(tmp_path).as_posix()
            for p in source_index._files.__wrapped__("src", "*.py")] == [
        "src/pkg/.venv/y.py", "src/pkg/venv/x.py"]


def test_files_refuse_a_root_outside_the_repository(tmp_path: Path) -> None:
    """The root is checked before the walk is cached: a sibling folder and an absolute
    path outside the repository raise, and nothing about them is cached."""
    before = source_index._files.cache_info().currsize
    sibling = source_index.REPO.parent / (source_index.REPO.name + "-sibling")
    for outside in ("../" + sibling.name, "..", str(tmp_path), str(sibling)):
        with pytest.raises(ValueError, match="outside the repository"):
            source_index.files(outside)
    assert source_index._files.cache_info().currsize == before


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


def test_tree_raises_for_a_file_that_does_not_parse_and_parses_once_repaired(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The error is raised on every call and cached nowhere: the repaired file (a
    different size) parses, and the planted file is under ``tmp_path`` with ``REPO``
    pointed there, so no repository scan sees it."""
    broken = tmp_path / "broken.py"
    broken.write_text("def f(:\n", encoding="utf-8")
    with pytest.raises(SyntaxError):
        source_index.parse(broken)
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "SKIPPED_PATHS", frozenset())
    for _ in range(2):
        with pytest.raises(SyntaxError):
            source_index.tree(broken)
    broken.write_text("def f():\n    return 1\n", encoding="utf-8")
    assert isinstance(source_index.tree(broken), ast.Module)
    assert "return 1" in source_index.text(broken)


def test_a_rewritten_file_is_read_again_and_a_deleted_file_raises(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    planted = tmp_path / "planted.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "SKIPPED_PATHS", frozenset())
    assert source_index.text(planted) == "x = 1\n"
    assert source_index.tree(planted) is source_index.tree(planted)
    planted.write_text("x = 12345\n", encoding="utf-8")
    assert source_index.text(planted) == "x = 12345\n"
    assert "12345" in ast.unparse(source_index.tree(planted))
    planted.unlink()
    with pytest.raises(FileNotFoundError):
        source_index.text(planted)
    with pytest.raises(FileNotFoundError):
        source_index.tree(planted)


def test_warm_populates_text_cache_and_keeps_ast_parsing_lazy(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1106: warm() fills file listings and text caches without eagerly parsing ASTs."""
    import functools

    (tmp_path / "src").mkdir()
    py_file = tmp_path / "src" / "sample.py"
    py_file.write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Sample\n", encoding="utf-8")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "ignored.md").write_text("# Ignored\n", encoding="utf-8")

    fresh_files = functools.cache(source_index._files.__wrapped__)
    fresh_text = functools.cache(source_index._text.__wrapped__)
    fresh_tree = functools.cache(source_index._tree.__wrapped__)

    monkeypatch.setattr(source_index, "REPO", tmp_path)
    monkeypatch.setattr(source_index, "WARM_ROOTS", ("src",))
    monkeypatch.setattr(source_index, "SKIPPED_PATHS", frozenset())
    monkeypatch.setattr(source_index, "_files", fresh_files)
    monkeypatch.setattr(source_index, "_text", fresh_text)
    monkeypatch.setattr(source_index, "_tree", fresh_tree)

    source_index.warm()

    # Text is cached for src/sample.py and README.md, build/ignored.md is skipped,
    # and AST parsing stayed lazy (0 entries in _tree until tree() is called).
    assert fresh_text.cache_info().currsize == 2
    assert fresh_tree.cache_info().currsize == 0
    assert isinstance(source_index.tree(py_file), ast.Module)
    assert fresh_tree.cache_info().currsize == 1
