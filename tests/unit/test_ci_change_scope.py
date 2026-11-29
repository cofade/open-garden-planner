"""The documents-only decision of CI's `changes` job (#1060, scripts/ci_change_scope.py)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from scripts import ci_change_scope
from scripts.ci_change_scope import scope


@pytest.mark.parametrize(
    ("event", "files", "expected"),
    [
        ("pull_request", ["docs/roadmap.md"], "docs"),
        ("pull_request", ["docs/roadmap.md", "src/open_garden_planner/app.py"], "full"),
        ("pull_request", [], "full"),
        ("push", ["docs/roadmap.md"], "full"),
        ("pull_request", [".claude/skills/x/SKILL.md"], "full"),
        ("pull_request", ["README.md"], "docs"),
        ("pull_request", ["docs/../src/x.py"], "full"),
        # Beyond the issue's list: the other excluded folders and the edges of the patterns.
        ("pull_request", ["README.md", "docs/wiki/Home.md", "docs/a/b/c.png"], "docs"),
        ("pull_request", [".agents/skills/x/SKILL.md"], "full"),
        ("pull_request", [".codex/agents/x.toml"], "full"),
        ("pull_request", [".github/workflows/ci.yml"], "full"),
        ("pull_request", ["tests/unit/README.md"], "full"),
        ("pull_request", ["scripts/notes.md"], "full"),
        ("pull_request", ["quality/context-migration.json"], "full"),
        ("pull_request", ["installer/README.md"], "full"),
        ("pull_request", ["pyproject.toml"], "full"),
        ("pull_request", ["docs"], "full"),
        ("pull_request", ["docsx/a.md"], "full"),
        ("pull_request", ["README.MD"], "full"),
        ("pull_request", ["/docs/a.md"], "full"),
        ("pull_request", ["../docs/a.md"], "full"),
        ("pull_request", ["docs\\..\\src\\x.py"], "full"),
        ("pull_request", ['"docs/\\303\\244.md"'], "full"),
        ("pull_request_target", ["docs/roadmap.md"], "full"),
        ("workflow_dispatch", ["docs/roadmap.md"], "full"),
    ],
)
def test_scope(event: str, files: list[str], expected: str) -> None:
    assert scope(event, files) == expected


def test_a_push_never_runs_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("git ran for a push")

    monkeypatch.setattr(ci_change_scope.subprocess, "run", fail)
    assert ci_change_scope.decide({"GITHUB_EVENT_NAME": "push"}) == "full"


@pytest.mark.parametrize("base", ["", "-x", "master;rm", "master..HEAD "])
def test_a_bad_base_ref_gives_full(base: str) -> None:
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": base}
    assert ci_change_scope.decide(env) == "full"


def test_a_failing_git_command_gives_full(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **_kwargs: object) -> None:
        raise subprocess.CalledProcessError(128, args[0])

    monkeypatch.setattr(ci_change_scope.subprocess, "run", fail)
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}
    assert ci_change_scope.decide(env) == "full"


def test_the_git_command_disables_rename_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    """With renames on, `--name-only` lists only the new path of `src/x.py -> docs/x.py`."""
    seen: list[list[str]] = []

    class Done:
        stdout = "docs/a.md\n"

    def record(argv: list[str], **_kwargs: object) -> Done:
        seen.append(argv)
        return Done()

    monkeypatch.setattr(ci_change_scope.subprocess, "run", record)
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}
    assert ci_change_scope.decide(env) == "docs"
    assert seen == [["git", "diff", "--name-only", "--no-renames", "origin/master...HEAD"]]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_a_move_from_src_into_docs_is_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On a real repository: the move lists the deleted `src/` path, so the scope is full."""
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "config", "user.email", "ci@example.invalid")
    _git(tmp_path, "config", "user.name", "ci")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "x.py").write_text("VALUE = 1\n" * 20, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/master", "HEAD")
    _git(tmp_path, "checkout", "-q", "-b", "work")
    (tmp_path / "docs").mkdir()
    _git(tmp_path, "mv", "src/x.py", "docs/x.py")
    _git(tmp_path, "commit", "-q", "-m", "move")
    monkeypatch.chdir(tmp_path)
    assert sorted(ci_change_scope.changed_files("master")) == ["docs/x.py", "src/x.py"]
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}
    assert ci_change_scope.decide(env) == "full"


def test_main_prints_and_appends_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "github_output"
    output.write_text("earlier=1\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert ci_change_scope.main() == 0
    assert capsys.readouterr().out == "scope=full\n"
    assert output.read_text(encoding="utf-8") == "earlier=1\nscope=full\n"
