"""One cached view of the repository's files for the guard tests (#1055).

A guard test reads the repository's files and fails when a rule is broken. Many
guards read the same files - every ``src/**/*.py`` parsed, every tracked document
read - and some read them several times in one file. This module lists and reads
and parses each file once per process and hands every caller the same object
(section 8.10.4, the ADR-085 addendum).

* The cache lives in memory, one per process (one per xdist worker); nothing is
  stored on disk. Texts cost about 25 MB; parsed trees cost about 40 times their
  text (920 MB for ``src``, ``tests`` and ``scripts`` together). The measured cost is
  in the ADR-085 addendum: the four largest workers' peaks sum to 5.92 GB instead of
  4.04 GB (about 0.45 GB more each).
* Only files inside the repository go through the cache. :func:`text` and
  :func:`tree` refuse a path outside ``REPO`` on every call (a ``tmp_path`` file a
  test planted, for example); :func:`parse` parses any file without the cache. No
  test writes into the repository's own tree, so a cached text cannot go stale
  within a run.
* No symlink or junction may lie under a scanned root: :func:`files` returns the walked
  paths, while :func:`text` and :func:`tree` key by the ``resolve()``d path.
* The returned trees are shared. Do not change one; copy it first with
  ``copy.deepcopy`` if a guard must.

The module imports nothing from ``open_garden_planner``.
"""

from __future__ import annotations

import ast
import functools
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: Folders never listed by :func:`files`: byte-code caches and virtual environments.
SKIPPED_FOLDERS = frozenset({"__pycache__", ".venv", "venv"})
#: Folders below ``REPO`` never listed: the agents' own worktrees (whole checkouts).
SKIPPED_PATHS = frozenset({REPO / ".claude" / "worktrees"})


def in_repository(path: Path) -> bool:
    """Whether ``path`` (made absolute and resolved) lies inside ``REPO``, outside the
    skipped folders - that is, whether the index may serve it."""
    resolved = path.resolve()
    if not resolved.is_relative_to(REPO):
        return False
    relative = resolved.relative_to(REPO)
    return (SKIPPED_FOLDERS.isdisjoint(relative.parts)
            and not any(resolved.is_relative_to(skipped) for skipped in SKIPPED_PATHS))


def _inside(path: Path) -> Path:
    """``path`` resolved, or ``ValueError`` when the index may not serve it."""
    if not in_repository(path):
        raise ValueError(
            f"{path} is not a repository file; the source index caches only the "
            "repository's own files - use source_index.parse for a planted file")
    return path.resolve()


@functools.cache
def files(root: str, pattern: str = "*.py") -> tuple[Path, ...]:
    """Sorted paths under ``REPO / root`` whose name matches ``pattern`` (recursive).

    ``root`` is a POSIX path relative to the repository (``"src"``, ``"docs"``,
    ``"src/open_garden_planner/ui"``); ``""`` is the whole repository. The walk does
    not enter :data:`SKIPPED_FOLDERS` or :data:`SKIPPED_PATHS`.
    """
    base = REPO / root if root else REPO
    found = []
    for folder, dirnames, filenames in os.walk(base):
        here = Path(folder)
        dirnames[:] = [name for name in dirnames if name not in SKIPPED_FOLDERS
                       and here / name not in SKIPPED_PATHS]
        found += [here / name for name in filenames if Path(name).match(pattern)]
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


def text(path: Path) -> str:
    """The file's text, read as UTF-8 once per process. Only a repository file
    (``ValueError`` else; checked on every call, also on a cache hit)."""
    return _text(_inside(path))


def tree(path: Path) -> ast.Module:
    """The parsed module, shared by every caller for the process. Do not change it.
    Only a repository file (``ValueError`` else, on every call).

    A file that does not parse raises ``SyntaxError``; the error is not cached.
    """
    return _tree(_inside(path))


def parse(path: Path) -> ast.Module:
    """The parsed file without the cache: for a file outside the repository."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def tree_or_parse(path: Path) -> ast.Module:
    """:func:`tree` for a repository file, :func:`parse` for any other (a planted one)."""
    return tree(path) if in_repository(path) else parse(path)


def text_or_read(path: Path) -> str:
    """:func:`text` for a repository file, a plain read for any other (a planted one)."""
    return text(path) if in_repository(path) else path.read_text(encoding="utf-8")


@functools.cache
def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@functools.cache
def _tree(path: Path) -> ast.Module:
    return ast.parse(_text(path), filename=str(path))
