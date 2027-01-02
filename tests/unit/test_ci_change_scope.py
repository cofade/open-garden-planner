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
        # #1352 D3: review-tooling-only changes map to scope=review
        ("pull_request", ["scripts/review_learning.py"], "review"),
        ("pull_request", ["scripts/review_candidate.py", "scripts/review_history.py"], "review"),
        ("pull_request", ["tests/unit/test_review_learning.py"], "review"),
        ("pull_request", ["tests/integration/test_review_learning.py"], "review"),
        ("pull_request", [".agents/skills/ogp-review-learning/SKILL.md"], "review"),
        ("pull_request", [".claude/skills/ogp-review-learning/references/geometry/pivot.md"], "review"),
        ("pull_request", ["scripts/review_learning.py", "docs/roadmap.md"], "full"),
        ("pull_request", ["scripts/review_learning.py", "src/open_garden_planner/app.py"], "full"),
        ("pull_request", ["scripts/affected_tests.py"], "full"),
        ("push", ["scripts/review_learning.py"], "full"),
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
        stdout = f":100644 100644 {'a' * 40} {'b' * 40} M\0docs/a.md\0"

    def record(argv: list[str], **_kwargs: object) -> Done:
        seen.append(argv)
        return Done()

    monkeypatch.setattr(ci_change_scope.subprocess, "run", record)
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}
    assert ci_change_scope.decide(env) == "docs"
    assert seen == [["git", "diff", "--raw", "-z", "--no-renames", "origin/master...HEAD"]]


@pytest.mark.parametrize("output", [
    "docs/a.md\n",  # the --name-only shape: no record header
    f":100644 100644 {'a' * 40} {'b' * 40} M\0",  # a header without its path
    f":100644 100644 {'a' * 40} {'b' * 40} R100\0src/x.py\0docs/x.py\0",  # a rename's two paths
])
def test_an_unexpected_raw_record_gives_full(output: str, monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        stdout = output

    monkeypatch.setattr(ci_change_scope.subprocess, "run", lambda *_a, **_k: Done())
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}
    assert ci_change_scope.decide(env) == "full"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _repository(tmp_path: Path) -> None:
    """A repository with one commit on `master`, `origin/master` at it, on branch `work`."""
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "config", "user.email", "ci@example.invalid")
    _git(tmp_path, "config", "user.name", "ci")
    _git(tmp_path, "config", "core.quotePath", "true")  # git's default: quote non-ASCII
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "x.py").write_text("VALUE = 1\n" * 20, encoding="utf-8")
    (tmp_path / "README.md").write_text("# readme\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/master", "HEAD")
    _git(tmp_path, "checkout", "-q", "-b", "work")


_PR = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "master"}


def test_a_non_ascii_document_name_is_documents_only(tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """`-z` keeps `docs/café.md` unquoted; `--name-only` would print `"docs/caf\\303\\251.md"`."""
    _repository(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "café.md").write_text("text\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "doc")
    monkeypatch.chdir(tmp_path)
    assert ci_change_scope.changed_files("master") == ["docs/café.md"]
    assert ci_change_scope.decide(_PR) == "docs"


@pytest.mark.parametrize("mode", ["120000", "160000"])
def test_a_symbolic_link_or_submodule_under_docs_is_full(
        mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A link under docs/ can point at any file, and a submodule is not a document.

    The index entry is written with `update-index --cacheinfo`, so the test needs no
    symbolic-link permission on Windows and no second repository.
    """
    _repository(tmp_path)
    if mode == "120000":
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=tmp_path, input="../src/x.py",
                              capture_output=True, text=True, check=True).stdout.strip()
    else:
        blob = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path,
                              capture_output=True, text=True, check=True).stdout.strip()
    _git(tmp_path, "update-index", "--add", "--cacheinfo", f"{mode},{blob},docs/entry")
    _git(tmp_path, "commit", "-q", "-m", "special")
    monkeypatch.chdir(tmp_path)
    entries = ci_change_scope.changed_entries("master")
    assert entries == [("000000", mode, "docs/entry")], entries
    with pytest.raises(ValueError, match="symbolic link or submodule"):
        ci_change_scope.changed_files("master")
    assert ci_change_scope.decide(_PR) == "full"


def test_a_plain_document_change_on_a_real_repository_is_docs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _repository(tmp_path)
    (tmp_path / "README.md").write_text("# readme, edited\n", encoding="utf-8")
    _git(tmp_path, "commit", "-q", "-am", "edit")
    monkeypatch.chdir(tmp_path)
    assert ci_change_scope.decide(_PR) == "docs"


def test_a_move_from_src_into_docs_is_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On a real repository: the move lists the deleted `src/` path, so the scope is full."""
    _repository(tmp_path)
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
