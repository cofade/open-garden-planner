"""Tests for release classification and chore-concealed executable checks (AUD-090)."""

from __future__ import annotations

import subprocess
from typing import Any
from unittest.mock import patch

import pytest
from scripts.check_release_classification import (
    classify_commit,
    is_executable_path,
    is_version_sync_diff,
    main,
)


@pytest.mark.guard
@pytest.mark.parametrize(
    "path,expected",
    [
        ("src/open_garden_planner/main.py", True),
        ("src/open_garden_planner/core/geometry.py", True),
        ("installer/ogp.spec", True),
        ("installer/build_installer.py", True),
        ("pyproject.toml", True),
        ("uv.lock", True),
        ("pylock.toml", True),
        ("docs/roadmap.md", False),
        ("docs/09-architecture-decisions/README.md", False),
        ("tests/unit/test_foo.py", False),
        ("scripts/check_something.py", False),
        (".github/workflows/ci.yml", False),
        ("AGENTS.md", False),
    ],
)
def test_is_executable_path(path: str, expected: bool) -> None:
    assert is_executable_path(path) is expected


def test_is_version_sync_diff_valid() -> None:
    diff_output = """
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -10,3 +10,3 @@
-version = "1.34.0"
+version = "1.34.1"
--- a/src/open_garden_planner/__init__.py
+++ b/src/open_garden_planner/__init__.py
@@ -1,3 +1,3 @@
-__version__ = "1.34.0"
+__version__ = "1.34.1"
"""

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout=diff_output, stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        assert is_version_sync_diff("git", "commit123") is True


def test_is_version_sync_diff_invalid_added_code() -> None:
    diff_output = """
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -10,3 +10,4 @@
-version = "1.34.0"
+version = "1.34.1"
+some_extra_setting = "oops"
"""

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout=diff_output, stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        assert is_version_sync_diff("git", "commit123") is False


def test_classify_commit_docs_only() -> None:
    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="docs: update roadmap\n", stderr="")
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="docs/roadmap.md\nAGENTS.md\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        res = classify_commit("abc12345")

    assert res["classification"] == "METADATA_OR_DOCS"
    assert res["release_required"] is False
    assert res["policy_violation"] is False


def test_classify_commit_version_sync_chore() -> None:
    diff_output = """
--- a/pyproject.toml
+++ b/pyproject.toml
-version = "1.34.0"
+version = "1.34.1"
"""

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="chore: sync version to v1.34.1\n", stderr="")
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pyproject.toml\nAGENTS.md\n", stderr="")
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=diff_output, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        res = classify_commit("abc12345")

    assert res["classification"] == "VERSION_SYNC_CHORE"
    assert res["release_required"] is False
    assert res["policy_violation"] is False


def test_classify_commit_executable_feature() -> None:
    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="feat(US-1.1): add plant feature\n", stderr="")
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="src/open_garden_planner/core/plant.py\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        res = classify_commit("abc12345")

    assert res["classification"] == "EXECUTABLE_RELEASE"
    assert res["release_required"] is True
    assert res["policy_violation"] is False


def test_classify_commit_chore_concealing_executable_violation() -> None:
    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="chore: tidy up files\n", stderr="")
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="src/open_garden_planner/ui/canvas.py\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        res = classify_commit("abc12345")

    assert res["classification"] == "EXECUTABLE_RELEASE"
    assert res["release_required"] is True
    assert res["policy_violation"] is True
    assert "AUD-090 VIOLATION" in res["message"]


def test_main_enforce_fails_on_violation() -> None:
    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="chore: sneak in code\n", stderr="")
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="src/open_garden_planner/core/foo.py\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        code = main(["--commit", "badc0de", "--enforce"])

    assert code == 1


def test_shallow_merge_commit_fails_closed_without_base_and_classifies_with_base(
    tmp_path: Any,
) -> None:
    """#1111: on a depth-1 clone of a PR merge commit, diff-tree is empty.
    Without --base the script must refuse instead of classifying METADATA_OR_DOCS;
    with --base origin/master it must see every modified executable file."""
    origin = tmp_path / "origin"
    origin.mkdir()

    def git(cwd: Any, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)

    git(origin, "init", "-b", "master")
    git(origin, "config", "user.email", "test@example.com")
    git(origin, "config", "user.name", "Test")
    (origin / "src" / "open_garden_planner").mkdir(parents=True)
    (origin / "src" / "open_garden_planner" / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(origin, "add", ".")
    git(origin, "commit", "-m", "init")

    git(origin, "checkout", "-b", "feature")
    (origin / "src" / "open_garden_planner" / "app.py").write_text("x = 2\n", encoding="utf-8")
    git(origin, "add", ".")
    git(origin, "commit", "-m", "feat: change app")

    git(origin, "checkout", "master")
    (origin / "README.md").write_text("base\n", encoding="utf-8")
    git(origin, "add", "README.md")
    git(origin, "commit", "-m", "docs: base")

    git(origin, "checkout", "-b", "pr-merge")
    git(origin, "merge", "--no-ff", "feature", "-m", "Merge feature into master")

    base_sha = subprocess.run(
        ["git", "rev-parse", "master"], cwd=origin, check=True, capture_output=True, text=True
    ).stdout.strip()

    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "--depth=1", "--branch", "pr-merge", origin.as_uri(), str(shallow))

    # Without --base: shallow merge commit has no parents in clone -> must fail closed.
    with pytest.raises(RuntimeError, match="shallow clone"):
        classify_commit("HEAD", cwd=shallow)

    # Fetch immutable base SHA with depth=1 (as CI does) and classify with --base + --subject.
    git(shallow, "fetch", "--no-tags", "--depth=1", "origin", base_sha)
    res = classify_commit(
        "HEAD",
        cwd=shallow,
        base_ref=base_sha,
        subject_override="chore: conceal executable change behind PR title",
    )
    assert res["classification"] == "EXECUTABLE_RELEASE"
    assert "src/open_garden_planner/app.py" in res["executable_files"]
    assert res["policy_violation"] is True


def test_is_version_sync_diff_rejects_deletion_only_change() -> None:
    """#1111 review: removing a dependency from pyproject.toml must not pass as version sync."""
    diff_output = """
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -20,2 +20,1 @@
-    "requests>=2.31",
"""

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout=diff_output, stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        assert is_version_sync_diff("git", "commit123") is False


def test_rename_out_of_src_is_still_classified_executable(tmp_path: Any) -> None:
    """#1111 review: --no-renames ensures moving src/foo.py -> docs/foo.md reports src/foo.py."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)

    git("init", "-b", "master")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (repo / "src" / "open_garden_planner").mkdir(parents=True)
    (repo / "src" / "open_garden_planner" / "moved.py").write_text("value = 42\n" * 10, encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "init")
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()

    (repo / "docs").mkdir()
    git("mv", "src/open_garden_planner/moved.py", "docs/moved.md")
    git("commit", "-m", "chore: move file to docs")

    res = classify_commit("HEAD", cwd=repo, base_ref=base_sha, subject_override="chore: move file to docs")
    assert res["classification"] == "EXECUTABLE_RELEASE"
    assert "src/open_garden_planner/moved.py" in res["executable_files"]
    assert res["policy_violation"] is True


def test_uppercase_chore_title_is_caught_case_insensitively() -> None:
    """#1111 review: GitHub Actions startsWith() is case-insensitive (`Chore:` skips release.yml)."""
    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "diff-tree" in cmd:
            return subprocess.CompletedProcess(
                cmd, 0, stdout="src/open_garden_planner/app.py\0", stderr=""
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        res = classify_commit("abc12345", subject_override="Chore: update toolbar")

    assert res["is_chore_title"] is True
    assert res["policy_violation"] is True


def test_non_ascii_path_rename_out_of_src_is_not_quoted_away(tmp_path: Any) -> None:
    """#1111 review: -z prevents git quoting from hiding `src/open_garden_planner/été.json`."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8"
        )

    git("init", "-b", "master")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (repo / "src" / "open_garden_planner").mkdir(parents=True)
    (repo / "src" / "open_garden_planner" / "été.json").write_text('{"a": 1}\n', encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "init")
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()

    (repo / "docs").mkdir()
    git("mv", "src/open_garden_planner/été.json", "docs/été.json")
    git("commit", "-m", "chore: move data")

    res = classify_commit("HEAD", cwd=repo, base_ref=base_sha, subject_override="chore: move data")
    assert res["classification"] == "EXECUTABLE_RELEASE"
    assert "src/open_garden_planner/été.json" in res["executable_files"]
    assert res["policy_violation"] is True


def test_is_version_sync_diff_rejects_deleted_dunder_version_and_foreign_lock_bump() -> None:
    """#1111 review: per-file balanced replacement + uv.lock open-garden-planner stanza only."""
    unbalanced = """
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -10,1 +10,1 @@
-version = "1.44.0"
+version = "1.45.0"
--- a/src/open_garden_planner/__init__.py
+++ b/src/open_garden_planner/__init__.py
@@ -1,1 +1,0 @@
-__version__ = "1.44.0"
"""
    foreign_lock = """
--- a/uv.lock
+++ b/uv.lock
@@ -10,3 +10,3 @@
 # name = "open-garden-planner"
-version = "2.31.0"
+version = "2.32.0"
"""
    indented = """
--- a/src/open_garden_planner/__init__.py
+++ b/src/open_garden_planner/__init__.py
@@ -1,1 +1,1 @@
-__version__ = "1.44.0"
+    __version__ = "1.45.0"
"""
    for diff_output in (unbalanced, foreign_lock, indented):
        def fake_run(
            cmd: list[str], *args: Any, _out: str = diff_output, **kwargs: Any
        ) -> subprocess.CompletedProcess[str]:
            if "show" in cmd:
                if cmd[-1].endswith("~1:uv.lock"):
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='[[package]]\nname = "requests"\nversion = "2.31.0"\n',
                        stderr="",
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='[[package]]\nname = "requests"\nversion = "2.32.0"\n',
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout=_out, stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            assert is_version_sync_diff("git", "commit123") is False


def test_lock_version_bump_rejects_type_change_and_non_semver() -> None:
    """#1111 review: uv.lock comparison must be type-sensitive (1 != True) and enforce semver."""
    lock_diff = "--- a/uv.lock\n+++ b/uv.lock\n@@ -1 +1 @@\n-version = \"1.44.0\"\n+version = \"1.45.0\"\n"
    base_lock = (
        'version = 1\n[[package]]\nname = "open-garden-planner"\n'
        'version = "1.44.0"\nsource = { editable = "." }\n'
    )
    bad_type_lock = (
        'version = true\n[[package]]\nname = "open-garden-planner"\n'
        'version = "1.45.0"\nsource = { editable = "." }\n'
    )
    bad_semver_lock = (
        'version = 1\n[[package]]\nname = "open-garden-planner"\n'
        'version = "invalid"\nsource = { editable = "." }\n'
    )
    bad_newline_lock = (
        'version = 1\n[[package]]\nname = "open-garden-planner"\n'
        'version = "1.45.0\\n"\nsource = { editable = "." }\n'
    )
    bad_unicode_lock = (
        'version = 1\n[[package]]\nname = "open-garden-planner"\n'
        'version = "\u0661.45.0"\nsource = { editable = "." }\n'
    )
    for after_lock in (bad_type_lock, bad_semver_lock, bad_newline_lock, bad_unicode_lock):
        def fake_run(
            cmd: list[str], *args: Any, _after: str = after_lock, **kwargs: Any
        ) -> subprocess.CompletedProcess[str]:
            if "show" in cmd:
                body = base_lock if cmd[-1].endswith("~1:uv.lock") else _after
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout=lock_diff, stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            assert is_version_sync_diff("git", "commit123") is False




