"""One cached view of the repository's files for the guard tests (#1055).

A guard test reads the repository's files and fails when a rule is broken. Many
guards read the same files - every ``src/**/*.py`` parsed, every tracked document
read - and some read them several times in one file. This module reads and parses
each file once per process and hands every caller the same object.

Rules (ADR-085 addendum, section 8.10):

* The cache lives in memory, one per process (one per xdist worker). Nothing is
  stored on disk.
* Only files inside the repository go through it: :func:`text` and :func:`tree`
  refuse a path outside ``REPO`` (a ``tmp_path`` file a test wrote, for example).
  No test writes into the repository's own tree, so a cached text cannot go stale
  within a run; a guard that plants a file plants it under ``tmp_path``.
* The returned trees are shared. Do not change one; copy it first with
  ``copy.deepcopy`` if a guard must.

The module imports nothing from ``open_garden_planner``.
"""

from __future__ import annotations

import ast
import functools
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: Folders never listed by :func:`files`: byte-code caches and virtual environments.
SKIPPED_FOLDERS = frozenset({"__pycache__", ".venv", "venv"})


def _inside(path: Path) -> Path:
    """``path`` as an absolute path inside ``REPO``, or ``ValueError``."""
    absolute = path if path.is_absolute() else path.absolute()
    if not absolute.is_relative_to(REPO):
        raise ValueError(
            f"{path} is not a repository file; the source index caches only the "
            "repository's own files - parse a planted file yourself")
    return absolute


@functools.cache
def files(root: str, pattern: str = "*.py") -> tuple[Path, ...]:
    """Sorted paths under ``REPO / root`` that match ``pattern`` (recursive).

    Skips every path with a folder of :data:`SKIPPED_FOLDERS` below ``REPO``.
    ``root`` is a POSIX path relative to the repository (``"src"``, ``"docs"``,
    ``"src/open_garden_planner/ui"``); ``""`` is the whole repository.
    """
    base = REPO / root if root else REPO
    found = []
    for path in base.rglob(pattern):
        if SKIPPED_FOLDERS.isdisjoint(path.relative_to(REPO).parts) and path.is_file():
            found.append(path)
    return tuple(sorted(found))


@functools.cache
def tracked_files() -> tuple[Path, ...]:
    """The repository's tracked files (``git ls-files``), absolute, one time per process.

    A tracked file deleted in the working tree is still listed, as git lists it.
    """
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, check=True, capture_output=True,
    ).stdout.decode("utf-8")
    return tuple(REPO / rel for rel in out.split("\0") if rel)


@functools.cache
def text(path: Path) -> str:
    """The file's text, read as UTF-8. Only a repository file (``ValueError`` else)."""
    return _inside(path).read_text(encoding="utf-8")


@functools.cache
def tree(path: Path) -> ast.Module:
    """The parsed module. Do not change it: every caller gets the same object.

    Only a repository file (``ValueError`` else). A file that does not parse raises
    ``SyntaxError``; the error is not cached, so each call raises it again.
    """
    return ast.parse(text(path), filename=str(path))
