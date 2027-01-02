"""Decide whether a CI run tests the whole suite or only a subset (#1060, ADR-058).

The ``changes`` job of ``.github/workflows/ci.yml`` runs this script. It prints one
line, ``scope=docs``, ``scope=review`` or ``scope=full``, and appends the same
line to the file that ``GITHUB_OUTPUT`` names.

The answer is ``docs`` only when all of these are true:

* the event is ``pull_request``;
* the list of changed files between the merge base and the head is not empty;
* every changed file is a documents-only file: a path under ``docs/`` or a ``*.md``
  file in the repository root.

The answer is ``review`` (#1352, D3) when the event is ``pull_request`` and every
changed file is review-tooling-only: ``scripts/review_*.py``, their tests under
``tests/unit/test_review_*.py`` and ``tests/integration/test_review_*.py``, and
the review skill files under ``.agents/skills/ogp-review-learning/`` and
``.claude/skills/ogp-review-learning/``. A ``review`` scope runs the review tests
plus the guard set, the parity and context gates — not the full suite.

In every other case the answer is ``full``: a push to ``master``, an empty list, one
file outside the patterns (``.claude/``, ``.agents/``, ``.codex/``, ``.github/``,
``tests/``, ``scripts/``, ``src/``, ``quality/``, ``installer/`` and everything else),
and every error (a git command that fails, a missing variable). The decision reads only
the list of changed files, never a label, a title or a commit message.

``git diff --raw -z --no-renames`` gives the list:

* ``--no-renames``: with rename detection only the new path is listed, so a move of
  ``src/x.py`` to ``docs/x.py`` would look like a documents-only change;
* ``--raw``: the file modes. A symbolic link (``120000``) or a submodule (``160000``) on
  either side gives ``full``: a link under ``docs/`` can point at any file, and a
  submodule is not a document;
* ``-z``: NUL-separated paths, never quoted, so ``docs/café.md`` stays ``docs/café.md``.

``ci.yml`` runs the copy of this file at the event's immutable base commit (``git show
"${BASE_SHA}:scripts/ci_change_scope.py"``, ``BASE_SHA`` = ``pull_request.base.sha``), so a
pull request cannot change the rule that decides its own scope; when there is no SHA or no
copy at it, the job prints ``scope=full``.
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
REVIEW = "review"
FULL = "full"

#: The modes that make any change full: a symbolic link and a gitlink (submodule).
SPECIAL_MODES = frozenset({"120000", "160000"})

#: A branch name as GitHub sends it in ``GITHUB_BASE_REF``. Anything else is an error.
_BASE_REF = re.compile(r"[A-Za-z0-9._/-]+")

#: Review-tooling-only paths (#1352, D3): these map to ``scope=review``.
_REVIEW_PATTERNS = (
    re.compile(r"^scripts/review_[a-z_]+\.py$"),
    re.compile(r"^tests/unit/test_review_[a-z_]+\.py$"),
    re.compile(r"^tests/integration/test_review_[a-z_]+\.py$"),
    re.compile(r"^\.agents/skills/ogp-review-learning/"),
    re.compile(r"^\.claude/skills/ogp-review-learning/"),
    re.compile(r"^\.codex/agents/(?:senior-reviewer|ogp-3d-reviewer)\.toml$"),
    re.compile(r"^\.claude/agents/(?:senior-reviewer|ogp-3d-reviewer)\.md$"),
)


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


def is_review_tooling_only(path: str) -> bool:
    """True when ``path`` is a review-tooling file (#1352, D3)."""
    if not path or "\\" in path or path.startswith("/"):
        return False
    normal = posixpath.normpath(path)
    if normal == ".." or normal.startswith("../"):
        return False
    return any(pattern.match(normal) for pattern in _REVIEW_PATTERNS)


def scope(event: str, files: Sequence[str]) -> str:
    """``docs``/``review`` for a pull request that changes only those files, else ``full``."""
    if event != "pull_request":
        return FULL
    if not files:
        return FULL
    if all(is_documents_only(path) for path in files):
        return DOCS
    if all(is_review_tooling_only(path) for path in files):
        return REVIEW
    return FULL


def parse_raw(output: str) -> list[tuple[str, str, str]]:
    """``(old mode, new mode, path)`` per record of ``git diff --raw -z --no-renames``.

    A record is ``:<old> <new> <old sha> <new sha> <status>`` NUL ``<path>`` NUL. Any other
    shape (a rename's second path, a truncated record) raises, and an error is ``full``.
    """
    fields = output.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 2:
        raise ValueError("an odd number of fields in git diff --raw -z")
    entries: list[tuple[str, str, str]] = []
    for meta, path in zip(fields[::2], fields[1::2], strict=True):
        parts = meta.split()
        if not meta.startswith(":") or len(parts) != 5 or not path:
            raise ValueError(f"unexpected git diff --raw record: {meta!r}")
        entries.append((parts[0][1:], parts[1], path))
    return entries


def changed_entries(base_ref: str) -> list[tuple[str, str, str]]:
    """The changes between the merge base with ``origin/<base_ref>`` and HEAD."""
    if not _BASE_REF.fullmatch(base_ref) or base_ref.startswith("-"):
        raise ValueError(f"unexpected base ref: {base_ref!r}")
    result = subprocess.run(  # nosec B603 B607 - fixed argv, no shell
        ["git", "diff", "--raw", "-z", "--no-renames", f"origin/{base_ref}...HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return parse_raw(result.stdout)


def changed_files(base_ref: str) -> list[str]:
    """The changed paths; a symbolic link or a submodule on either side raises."""
    entries = changed_entries(base_ref)
    special = [path for old, new, path in entries if {old, new} & SPECIAL_MODES]
    if special:
        raise ValueError(f"a symbolic link or submodule changed: {special}")
    return [path for _old, _new, path in entries]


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
