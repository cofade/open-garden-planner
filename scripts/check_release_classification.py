"""Classify commits for release relevance and detect unreleased changes (AUD-090).

Differentiates:
1. Executable changes (src/open_garden_planner, installer, dependencies) requiring a release.
2. Version-sync chores (mechanical post-release version bumps).
3. Documentation, test, tooling and CI-only changes.

Guards against:
- A chore commit concealing executable code changes (which would bypass release.yml).
- Unnecessary release triggers on doc-only/test-only commits.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# Files that participate in mechanical version-sync chores (pylock.toml is
# project-free and must never change in a pure version sync, #1111 review).
VERSION_SYNC_FILES = frozenset({
    "pyproject.toml",
    "src/open_garden_planner/__init__.py",
    "uv.lock",
    "AGENTS.md",
    "CLAUDE.md",
    "docs/roadmap.md",
    "docs/wiki/Roadmap.md",
    "docs/07-deployment-view/README.md",
    "docs/09-architecture-decisions/README.md",
})


def is_executable_path(path: str) -> bool:
    """Check if a repository path affects shipped application runtime or packaging."""
    norm = path.replace("\\", "/")
    if norm.startswith("src/open_garden_planner/"):
        return True
    if norm.startswith("installer/"):
        return True
    return norm in ("pyproject.toml", "uv.lock", "pylock.toml")


_SEMVER_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+", re.ASCII)


def _exact_equal(left: Any, right: Any) -> bool:
    """Type-sensitive structural equality (so ``1``, ``1.0`` and ``True`` differ)."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return False
        return all(_exact_equal(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _exact_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def _is_editable_project_lock_version_bump(
    git_cmd: str, left: str, commit_sha: str, cwd: Path
) -> bool:
    """Verify via tomllib that ``uv.lock`` only bumps ``open-garden-planner``'s editable version."""
    before_proc = subprocess.run(
        [git_cmd, "show", f"{left}:uv.lock"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    after_proc = subprocess.run(
        [git_cmd, "show", f"{commit_sha}:uv.lock"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if before_proc.returncode != 0 or after_proc.returncode != 0:
        return False
    before = tomllib.loads(before_proc.stdout)
    after = tomllib.loads(after_proc.stdout)
    # Every top-level key other than `package` must be type-sensitively identical.
    if not _exact_equal(
        {k: v for k, v in before.items() if k != "package"},
        {k: v for k, v in after.items() if k != "package"},
    ):
        return False
    before_pkgs = before.get("package", [])
    after_pkgs = after.get("package", [])
    if len(before_pkgs) != len(after_pkgs):
        return False
    bumped = 0
    for old_pkg, new_pkg in zip(before_pkgs, after_pkgs, strict=True):
        if _exact_equal(old_pkg, new_pkg):
            continue
        if (
            old_pkg.get("name") != "open-garden-planner"
            or new_pkg.get("name") != "open-garden-planner"
            or not _exact_equal(old_pkg.get("source"), {"editable": "."})
            or not _exact_equal(new_pkg.get("source"), {"editable": "."})
        ):
            return False
        old_rest = {k: v for k, v in old_pkg.items() if k != "version"}
        new_rest = {k: v for k, v in new_pkg.items() if k != "version"}
        if not _exact_equal(old_rest, new_rest):
            return False
        old_ver = old_pkg.get("version")
        new_ver = new_pkg.get("version")
        if (
            not isinstance(old_ver, str)
            or not isinstance(new_ver, str)
            or _SEMVER_RE.fullmatch(old_ver) is None
            or _SEMVER_RE.fullmatch(new_ver) is None
            or old_ver == new_ver
        ):
            return False
        bumped += 1
    return bumped == 1


def is_version_sync_diff(
    git_cmd: str,
    commit_sha: str,
    cwd: Path = ROOT,
    base_ref: str | None = None,
) -> bool:
    """Verify that changes in version-sync files are strictly balanced version bumps."""
    try:
        left = base_ref if base_ref else f"{commit_sha}~1"
        proc = subprocess.run(
            [
                git_cmd,
                "diff",
                left,
                commit_sha,
                "--",
                "src/open_garden_planner/__init__.py",
                "pyproject.toml",
                "uv.lock",
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            return False
        diff = proc.stdout
        patterns = {
            "pyproject.toml": re.compile(
                r'version\s*=\s*["\'][0-9]+\.[0-9]+\.[0-9]+["\']', re.ASCII
            ),
            "src/open_garden_planner/__init__.py": re.compile(
                r'__version__\s*=\s*["\'][0-9]+\.[0-9]+\.[0-9]+["\']', re.ASCII
            ),
        }
        # Split unified diff per file so each changed file must replace its own
        # version declaration in balance (#1111 review).
        sections: dict[str, list[str]] = {}
        current_file: str | None = None
        for line in diff.splitlines():
            if line.startswith("+++ "):
                path = line[4:].strip()
                if path.startswith("b/"):
                    path = path[2:]
                current_file = path
                sections.setdefault(current_file, [])
                continue
            if line.startswith("--- ") or line.startswith("diff --git "):
                continue
            if current_file is not None:
                sections[current_file].append(line)

        if not sections:
            return False

        replaced_any = False
        for path, lines in sections.items():
            if path == "uv.lock":
                if not _is_editable_project_lock_version_bump(git_cmd, left, commit_sha, cwd):
                    return False
                replaced_any = True
                continue
            pat = patterns.get(path)
            if pat is None:
                return False
            added = 0
            removed = 0
            for line in lines:
                if line.startswith("+"):
                    # Preserve leading indentation so an indented `__version__`
                    # (which raises IndentationError) never passes (#1111 review).
                    raw = line[1:].rstrip()
                    if not raw or raw.lstrip().startswith("#"):
                        continue
                    if pat.fullmatch(raw) is None:
                        return False
                    added += 1
                elif line.startswith("-"):
                    raw = line[1:].rstrip()
                    if not raw or raw.lstrip().startswith("#"):
                        continue
                    if pat.fullmatch(raw) is None:
                        return False
                    removed += 1
            if added == 0 or added != removed:
                return False
            replaced_any = True
        return replaced_any
    except Exception:
        return False


def classify_commit(
    commit_sha: str,
    git_cmd: str | None = None,
    cwd: Path = ROOT,
    base_ref: str | None = None,
    subject_override: str | None = None,
) -> dict[str, Any]:
    """Classify the release category of a commit."""
    git = git_cmd or shutil.which("git") or "git"

    # Get subject (on GitHub PRs, HEAD is a synthetic `Merge ... into ...` commit,
    # so CI passes the PR title via --subject, #1111).
    if subject_override is not None:
        subject = subject_override.strip()
    else:
        sub_proc = subprocess.run(
            [git, "log", "-1", "--format=%s", commit_sha],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
        subject = sub_proc.stdout.strip()
    # GitHub Actions startsWith() is case-insensitive, so match case-insensitively
    # here too (#1111 review: `Chore: ...` would otherwise skip release.yml).
    lowered_subject = subject.lower()
    is_chore_title = lowered_subject.startswith("chore:") or lowered_subject.startswith("chore(")

    # Get changed files (#1111: --no-renames ensures a rename out of src/ still
    # reports the removed src/ path; -z prevents git from quoting non-ASCII
    # paths; --base diffs base..commit on shallow PRs; without --base, fail
    # closed if a shallow clone hides the commit's parents).
    if base_ref:
        files_proc = subprocess.run(
            [git, "diff", "--no-renames", "--name-only", "-z", base_ref, commit_sha],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    else:
        files_proc = subprocess.run(
            [
                git,
                "diff-tree",
                "--no-renames",
                "--no-commit-id",
                "--name-only",
                "-r",
                "-m",
                "-z",
                commit_sha,
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    raw_files = files_proc.stdout
    changed_files = [
        entry.strip()
        for entry in (raw_files.split("\0") if "\0" in raw_files else raw_files.splitlines())
        if entry.strip()
    ]

    if not changed_files and not base_ref:
        shallow_proc = subprocess.run(
            [git, "rev-parse", "--is-shallow-repository"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        if shallow_proc.returncode == 0 and shallow_proc.stdout.strip() == "true":
            raise RuntimeError(
                f"Cannot classify {commit_sha} in a shallow clone without parent history "
                "or --base (empty diff-tree would be vacuous, #1111)."
            )

    executable_files = [f for f in changed_files if is_executable_path(f)]
    non_executable_files = [f for f in changed_files if not is_executable_path(f)]

    is_sync = False
    if (
        executable_files
        and all(f in VERSION_SYNC_FILES for f in executable_files)
        and is_version_sync_diff(git, commit_sha, cwd=cwd, base_ref=base_ref)
    ):
        is_sync = True

    if not executable_files:
        classification = "METADATA_OR_DOCS"
        release_required = False
        policy_violation = False
        message = "Commit touches only documentation, tests, tooling or non-executable metadata."
    elif is_sync:
        classification = "VERSION_SYNC_CHORE"
        release_required = False
        policy_violation = False
        message = "Commit is a mechanical version-sync chore."
    else:
        classification = "EXECUTABLE_RELEASE"
        release_required = True
        if is_chore_title:
            policy_violation = True
            message = (
                f"AUD-090 VIOLATION: Commit has chore prefix ('{subject}') "
                f"but modifies executable files: {executable_files}"
            )
        else:
            policy_violation = False
            message = f"Commit contains executable modifications in: {executable_files}"

    return {
        "commit_sha": commit_sha,
        "subject": subject,
        "is_chore_title": is_chore_title,
        "classification": classification,
        "release_required": release_required,
        "policy_violation": policy_violation,
        "executable_files": executable_files,
        "non_executable_files": non_executable_files,
        "message": message,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", default="HEAD", help="Commit SHA to classify (default: HEAD)")
    parser.add_argument("--base", default=None, help="Optional base ref/SHA to diff against (e.g. PR base SHA)")
    parser.add_argument("--subject", default=None, help="Optional commit/PR title override (for PR synthetic merge commits)")
    parser.add_argument("--json", action="store_true", help="Print json output")
    parser.add_argument("--enforce", action="store_true", help="Fail with exit code 1 on policy violation")
    args = parser.parse_args(argv)

    result = classify_commit(args.commit, base_ref=args.base, subject_override=args.subject)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Commit: {result['commit_sha'][:8]} - {result['subject']}")
        print(f"Category: {result['classification']} | Release required: {result['release_required']}")
        print(result["message"])

    if args.enforce and result["policy_violation"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

