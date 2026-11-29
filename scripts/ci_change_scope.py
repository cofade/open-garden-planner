"""Decide whether a CI run tests the whole suite or only the guard set (#1060, ADR-058).

The ``changes`` job of ``.github/workflows/ci.yml`` runs this script. It prints one
line, ``scope=docs`` or ``scope=full``, and appends the same line to the file that
``GITHUB_OUTPUT`` names.

The answer is ``docs`` only when all of these are true:

* the event is ``pull_request``;
* the list of changed files between the merge base and the head is not empty;
* every changed file is a documents-only file: a path under ``docs/`` or a ``*.md``
  file in the repository root.

In every other case the answer is ``full``: a push to ``master``, an empty list, one
file outside the patterns (``.claude/``, ``.agents/``, ``.codex/``, ``.github/``,
``tests/``, ``scripts/``, ``src/``, ``quality/``, ``installer/`` and everything else),
and every error (a git command that fails, a missing variable). The decision reads only
the list of changed files, never a label, a title or a commit message.

``git diff`` runs with ``--no-renames``: with rename detection, ``--name-only`` lists
only the new path, so a move of ``src/x.py`` to ``docs/x.py`` would look like a
documents-only change.
"""

from __future__ import annotations

import os
import posixpath
import re
import subprocess  # nosec B404 - fixed git command, no shell
import sys
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase

DOCS = "docs"
FULL = "full"

#: A branch name as GitHub sends it in ``GITHUB_BASE_REF``. Anything else is an error.
_BASE_REF = re.compile(r"[A-Za-z0-9._/-]+")


def is_documents_only(path: str) -> bool:
    """True when ``path`` matches ``docs/**`` or a root ``*.md`` after normalisation."""
    if not path or "\\" in path or path.startswith("/"):
        return False
    # `docs/../src/x.py` is `src/x.py`: the pattern is matched on the normalised path.
    normal = posixpath.normpath(path)
    if normal == ".." or normal.startswith("../"):
        return False
    if normal.startswith("docs/"):
        return True
    return "/" not in normal and fnmatchcase(normal, "*.md")


def scope(event: str, files: Sequence[str]) -> str:
    """``docs`` for a pull request that changes documents only, else ``full``."""
    if event != "pull_request":
        return FULL
    if not files:
        return FULL
    if all(is_documents_only(path) for path in files):
        return DOCS
    return FULL


def changed_files(base_ref: str) -> list[str]:
    """The files that differ between the merge base with ``origin/<base_ref>`` and HEAD."""
    if not _BASE_REF.fullmatch(base_ref) or base_ref.startswith("-"):
        raise ValueError(f"unexpected base ref: {base_ref!r}")
    result = subprocess.run(  # nosec B603 B607 - fixed argv, no shell
        ["git", "diff", "--name-only", "--no-renames", f"origin/{base_ref}...HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def decide(environ: Mapping[str, str]) -> str:
    """The scope for this run. Every error gives ``full``."""
    try:
        event = environ.get("GITHUB_EVENT_NAME", "")
        if event != "pull_request":
            return FULL
        files = changed_files(environ.get("GITHUB_BASE_REF", ""))
        return scope(event, files)
    except Exception as error:  # every error is the full suite
        print(f"change scope: {error!r}; running the full suite", file=sys.stderr)
        return FULL


def main() -> int:
    line = f"scope={decide(os.environ)}"
    print(line)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
