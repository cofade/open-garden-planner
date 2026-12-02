"""Unit tests for ``scripts/read_requirements.py`` and the reviewer definition (#1062).

Covers all 12 required cases without touching the network or invoking real ``gh``.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.guard

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "read_requirements.py"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("read_requirements", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["read_requirements"] = mod
    spec.loader.exec_module(mod)
    return mod


rr = _load_module()


def test_reference_extraction_closing_mentioned_and_non_matches() -> None:
    ck, mn = rr.extract_references(
        "Closes #12, fixes: #34, Resolved #56, see #78, (#90), "
        "#fff, abc#12, &#12;, owner/repo#99, https://github.com/a/b/issues/123"
    )
    assert ck == {12, 34, 56}
    assert mn == {78, 90}


def test_branch_name_extraction() -> None:
    assert rr.extract_branch_number("feature/736-walk-mode") == 736
    assert rr.extract_branch_number("fix/1030_shadow") == 1030
    assert rr.extract_branch_number("feature/US-12.3-thing") is None
    assert rr.extract_branch_number("feature/3d-backlog-package") is None


def test_relation_precedence() -> None:
    pr = rr.PrInfo(number=500, title="work (#42)", body="See #42", is_draft=True, closing_issues=[42])
    commits = [rr.CommitEntry("abc1234", "fix: stuff (#42)", "")]
    cands = rr.collect_candidates(requested=[], branch="fix/42-bug", pr=pr, commits=commits)
    assert cands[42] == ["closing", "branch-name", "mentioned"]
    assert rr.format_relation(cands[42]) == "closing (also: branch-name, mentioned)"


def test_fallback_order_gh_to_rest(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("deadbeef" * 5, "fix/7-x", []))
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)

    def _gh_fail(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("gh failed")

    def _rest_ok(number: int, _repo: str, *, include_comments: bool = True) -> Any:
        return rr.IssueRecord(
            number=number,
            title="Rest Title",
            state="OPEN",
            labels=["bug"],
            url=f"https://github.com/cofade/open-garden-planner/issues/{number}",
            body="Body text",
            comments=[],
            is_pr=False,
            route="rest",
        )

    monkeypatch.setattr(rr, "fetch_via_gh", _gh_fail)
    monkeypatch.setattr(rr, "fetch_via_rest", _rest_ok)

    rc = rr.main(["--repo", "cofade/open-garden-planner"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "read through: rest" in out
    assert "failed route gh: gh failed" in out
    assert "=== ISSUE #7 — Rest Title ===" in out

    # JSON output also records the failed route alongside the succeeding route.
    import json

    rc_json = rr.main(["--repo", "cofade/open-garden-planner", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    assert payload["issues"][0]["route"] == "rest"
    assert payload["issues"][0]["failed_routes"] == [{"route": "gh", "error": "gh failed"}]


def test_partial_unread_exits_3_and_prints_hint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("deadbeef" * 5, "master", []))
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)

    def _gh(number: int, _repo: str, *, include_comments: bool = True) -> Any:
        if number == 10:
            return rr.IssueRecord(
                number=10,
                title="Readable",
                state="OPEN",
                labels=[],
                url="https://github.com/cofade/open-garden-planner/issues/10",
                body="Full body",
                comments=[],
                is_pr=False,
                route="gh",
            )
        raise RuntimeError("gh offline")

    def _rest(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("rest offline")

    monkeypatch.setattr(rr, "fetch_via_gh", _gh)
    monkeypatch.setattr(rr, "fetch_via_rest", _rest)

    rc = rr.main(["--repo", "cofade/open-garden-planner", "10", "20"])
    out = capsys.readouterr().out
    assert rc == 3
    assert "=== ISSUE #10 — Readable ===" in out
    assert "Full body" in out
    assert "REQUIREMENTS NOT READ: #20" in out
    assert rr.OFFLINE_HINT in out


def test_no_candidates_exits_0_with_stated_intent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        rr,
        "get_git_context",
        lambda _b, _h: ("1234567" * 5, "chore/cleanup", [rr.CommitEntry("1234567", "chore: tidy", "details")]),
    )
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)

    rc = rr.main(["--repo", "cofade/open-garden-planner"])
    out = capsys.readouterr().out
    assert rc == 0
    assert rr.NO_LINKED_ISSUE_LINE in out
    assert "=== AUTHOR'S STATED INTENT" in out
    assert "1234567 chore: tidy" in out


def test_referenced_pull_requests_detected_by_url_and_rest_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1234567" * 5, "master", []))
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)

    def _gh(number: int, _repo: str, *, include_comments: bool = True) -> Any:
        if number == 101:
            return rr.IssueRecord(
                number=101,
                title="PR via gh",
                state="MERGED",
                labels=[],
                url="https://github.com/cofade/open-garden-planner/pull/101",
                body="",
                comments=[],
                is_pr=True,
                route="gh",
            )
        raise RuntimeError("fallback to rest")

    def _rest_get(url: str) -> tuple[Any, str | None]:
        return {
            "number": 102,
            "title": "PR via rest",
            "state": "closed",
            "labels": [],
            "html_url": "https://github.com/cofade/open-garden-planner/issues/102",
            "pull_request": {"url": "https://api.github.com/repos/x/y/pulls/102"},
            "body": "",
        }, None

    monkeypatch.setattr(rr, "fetch_via_gh", _gh)
    monkeypatch.setattr(rr, "_rest_get_json", _rest_get)

    rc = rr.main(["--repo", "cofade/open-garden-planner", "101", "102"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "=== ISSUE #" not in out
    assert "Referenced pull requests (not requirement sources): #101, #102" in out
    assert "#102 read through: rest" in out
    assert "failed route gh: fallback to rest" in out

    import json

    rc_json = rr.main(["--repo", "cofade/open-garden-planner", "--format", "json", "101", "102"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    assert payload["referenced_pull_requests"] == [101, 102]
    pr102 = [r for r in payload["referenced_pull_request_routes"] if r["number"] == 102][0]
    assert pr102["route"] == "rest"
    assert pr102["failed_routes"] == [{"route": "gh", "error": "fallback to rest"}]


def test_verbatim_body_unicode_crlf_table_code_and_empty_body(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw_body = "Line 1 — äöü\r\n| A | B |\r\n|---|---|\r\n```python\r\nx = 1\r\n```"
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1234567" * 5, "master", []))
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)

    def _gh(number: int, _repo: str, *, include_comments: bool = True) -> Any:
        return rr.IssueRecord(
            number=number,
            title=f"Issue {number}",
            state="OPEN",
            labels=[],
            url=f"https://github.com/cofade/open-garden-planner/issues/{number}",
            body=raw_body if number == 1 else "",
            comments=[],
            is_pr=False,
            route="gh",
        )

    monkeypatch.setattr(rr, "fetch_via_gh", _gh)
    rc = rr.main(["--repo", "cofade/open-garden-planner", "1", "2"])
    out = capsys.readouterr().out
    assert rc == 0
    assert raw_body in out
    assert "(empty body)" in out


def test_rest_comment_paging(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def _fake_get(url: str) -> tuple[Any, str | None]:
        calls.append(url)
        if url.endswith("/issues/5"):
            return {
                "number": 5,
                "title": "Paged",
                "state": "open",
                "labels": [],
                "html_url": "https://github.com/cofade/open-garden-planner/issues/5",
                "body": "Body",
            }, None
        if "page=2" not in url:
            return (
                [{"user": {"login": "alice"}, "created_at": "2026-01-01T00:00:00Z", "body": "c1"}],
                "https://api.github.com/repos/cofade/open-garden-planner/issues/5/comments?page=2",
            )
        return (
            [{"user": {"login": "bob"}, "created_at": "2026-01-02T00:00:00Z", "body": "c2"}],
            None,
        )

    monkeypatch.setattr(rr, "_rest_get_json", _fake_get)
    rec = rr.fetch_via_rest(5, "cofade/open-garden-planner", include_comments=True)
    assert [c.body for c in rec.comments] == ["c1", "c2"]
    assert len(calls) == 3


def test_failing_pr_lookup_is_non_fatal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1234567" * 5, "master", []))
    monkeypatch.setattr(rr, "fetch_pr_info", lambda _p, _r: None)
    rc = rr.main(["--repo", "cofade/open-garden-planner"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Pull request: none found" in out


def test_script_never_touches_credentials() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert "GH_TOKEN" not in source
    assert "GITHUB_TOKEN" not in source


@pytest.mark.parametrize("bad_repo", ["a/b/c", "x y/z", "../evil", "onlyone", "a/b\n"])
def test_invalid_repo_returns_exit_code_2(bad_repo: str) -> None:
    assert rr.main(["--repo", bad_repo]) == 2


@pytest.mark.parametrize("bad_issue", ["abc", "²", "#²", ""])
def test_invalid_issue_number_returns_exit_code_2(bad_issue: str) -> None:
    assert rr.main(["--repo", "cofade/open-garden-planner", bad_issue]) == 2


def test_reviewer_definition_pins_requirements_first_contract() -> None:
    text = (REPO_ROOT / ".claude" / "agents" / "senior-reviewer.md").read_text(encoding="utf-8")
    for token in (
        "## Requirements first",
        "scripts/read_requirements.py",
        "REQUIREMENTS NOT READ",
        "## Requirements coverage",
        "github_fetch_issue",
        "github_fetch_issue_comments",
        "no issue",
    ):
        assert token in text, f"missing required contract marker: {token}"


def test_reference_extraction_preserves_mentioned_alongside_closing() -> None:
    ck, mn = rr.extract_references("Closes #12, see #12 for background")
    assert ck == {12}
    assert mn == {12}


def test_fetch_pr_info_omits_repo_flag_when_pr_number_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import subprocess

    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        payload = {
            "number": 999,
            "title": "My PR",
            "body": "Closes #10",
            "isDraft": True,
            "closingIssuesReferences": [{"number": 10}],
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rr, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(rr.subprocess, "run", _fake_run)

    pr_auto = rr.fetch_pr_info(None, "cofade/open-garden-planner")
    assert pr_auto is not None and pr_auto.number == 999
    assert "-R" not in seen_cmds[0]

    pr_explicit = rr.fetch_pr_info(999, "cofade/open-garden-planner")
    assert pr_explicit is not None and pr_explicit.number == 999
    assert "-R" in seen_cmds[1] and "cofade/open-garden-planner" in seen_cmds[1]


def test_fetch_via_gh_classifies_pull_url_as_pr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import subprocess

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        payload = {
            "number": 77,
            "title": "Some PR",
            "state": "MERGED",
            "labels": [],
            "url": "https://github.com/cofade/open-garden-planner/pull/77",
            "body": "PR body",
            "comments": [],
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rr, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(rr.subprocess, "run", _fake_run)

    rec = rr.fetch_via_gh(77, "cofade/open-garden-planner")
    assert rec.is_pr is True
    assert rec.route == "gh"


def test_get_git_context_resolves_checked_out_branch_for_full_sha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    full_sha = "a" * 40

    def _ok(out: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git"], 0, stdout=out, stderr="")

    def _fake_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        if args == ["rev-parse", "--is-inside-work-tree"]:
            return _ok("true\n")
        if args == ["rev-parse", "--verify", f"{full_sha}^{{commit}}"]:
            return _ok(full_sha + "\n")
        if args == ["rev-parse", "--verify", "origin/master^{commit}"]:
            return _ok("b" * 40 + "\n")
        if args == ["rev-parse", "--abbrev-ref", full_sha]:
            return _ok("HEAD\n")
        if args == ["rev-parse", "--verify", "HEAD"]:
            return _ok(full_sha + "\n")
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return _ok("fix/1062-read-reqs\n")
        if args[0] == "log":
            return _ok("")
        raise RuntimeError(f"unexpected git args: {args}")

    monkeypatch.setattr(rr, "_run_git", _fake_git)
    sha, branch, commits = rr.get_git_context("origin/master", full_sha)
    assert sha == full_sha
    assert branch == "fix/1062-read-reqs"
    assert commits == []


def test_redirected_subprocess_preserves_crlf_bytes_verbatim(tmp_path: Path) -> None:
    """Redirected Windows stdout must not double-translate CRLF into CRCRLF."""
    import subprocess

    harness = tmp_path / "run_rr.py"
    harness.write_text(
        f"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("read_requirements", {str(SCRIPT_PATH)!r})
mod = importlib.util.module_from_spec(spec)
sys.modules["read_requirements"] = mod
spec.loader.exec_module(mod)
mod.get_git_context = lambda _b, _h: (
    "1" * 40,
    "master",
    [mod.CommitEntry("1111111", "feat: x  ", "body  ", raw_message="feat: x  \\r\\n\\r\\nbody  \\r\\n")],
)
mod.fetch_pr_info = lambda _p, _r: None
mod.fetch_via_gh = lambda n, _r, include_comments=True: mod.IssueRecord(
    number=n, title="CRLF", state="OPEN", labels=[],
    url=f"https://github.com/cofade/open-garden-planner/issues/{{n}}",
    body="alpha\\r\\nbeta\\n", comments=[], is_pr=False, route="gh",
)
raise SystemExit(mod.main(["--repo", "cofade/open-garden-planner", "1"]))
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(harness)],
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    assert b"alpha\r\nbeta\n" in proc.stdout
    assert b"alpha\r\r\nbeta" not in proc.stdout
    assert b"1111111 feat: x  \r\n\r\nbody  \r\n" in proc.stdout


def test_cross_repo_closing_reference_is_fetched_from_own_repo_and_unread_exits_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1062: closingIssuesReferences pointing to another repo must be fetched from
    that repo (never --repo), and an unreadable cross-repo closing issue exits 3."""
    import json
    import subprocess

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        payload = {
            "number": 500,
            "title": "PR with cross-repo close",
            "body": "",
            "isDraft": True,
            "url": "https://github.com/cofade/open-garden-planner/pull/500",
            "closingIssuesReferences": [
                {"number": 42, "url": "https://github.com/other/repo/issues/42"},
                {
                    "number": 99,
                    "url": "https://github.com/cofade/open-garden-planner/issues/99",
                },
            ],
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rr, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(rr.subprocess, "run", _fake_run)
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1" * 40, "fix/cross", []))

    fetched: list[tuple[str, int]] = []

    def _fake_gh(num: int, repo: str, *, include_comments: bool = True) -> Any:
        fetched.append((repo, num))
        if repo == "other/repo":
            raise RuntimeError("offline")
        return rr.IssueRecord(
            number=num,
            title=f"Target #{num}",
            state="OPEN",
            labels=[],
            url=f"https://github.com/{repo}/issues/{num}",
            body="Body",
            comments=[],
            is_pr=False,
            route="gh",
        )

    monkeypatch.setattr(rr, "fetch_via_gh", _fake_gh)
    monkeypatch.setattr(
        rr,
        "fetch_via_rest",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("offline")),
    )

    rc = rr.main(["--repo", "cofade/open-garden-planner", "--pr", "500"])
    out = capsys.readouterr().out
    assert rc == 3
    assert fetched == [("cofade/open-garden-planner", 99), ("other/repo", 42)]
    assert "REQUIREMENTS NOT READ: other/repo#42" in out
    assert "=== ISSUE #42" not in out
    assert "=== ISSUE #99 — Target #99 ===" in out


def test_auto_discovered_pr_from_other_repo_is_ignored(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1062: auto-discovered PR belonging to another repo must not feed bare
    references from its body into --repo."""
    import json
    import subprocess

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        payload = {
            "number": 7,
            "title": "Origin PR",
            "body": "Closes #30",
            "isDraft": True,
            "url": "https://github.com/origin/repo/pull/7",
            "closingIssuesReferences": [
                {"number": 30, "url": "https://github.com/origin/repo/issues/30"},
            ],
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rr, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(rr.subprocess, "run", _fake_run)
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1" * 40, "chore/x", []))

    fetched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        rr, "fetch_via_gh", lambda num, repo, **_kw: fetched.append((repo, num))
    )

    rc = rr.main(["--repo", "requested/repo"])
    out = capsys.readouterr().out
    assert rc == 0
    assert fetched == []
    assert rr.NO_LINKED_ISSUE_LINE in out


def test_same_number_in_two_repos_keeps_distinct_relations(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1062: when both local #42 (requested) and other/repo#42 (closing) succeed,
    each keeps its own repository-qualified relation in both text and JSON."""
    import json
    import subprocess

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        payload = {
            "number": 501,
            "title": "PR closing foreign issue",
            "body": "",
            "isDraft": True,
            "url": "https://github.com/cofade/open-garden-planner/pull/501",
            "closingIssuesReferences": [
                {"number": 42, "url": "https://github.com/other/repo/issues/42"},
            ],
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rr, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(rr.subprocess, "run", _fake_run)
    monkeypatch.setattr(rr, "get_git_context", lambda _b, _h: ("1" * 40, "fix/same-num", []))

    def _fake_gh(num: int, repo: str, *, include_comments: bool = True) -> Any:
        return rr.IssueRecord(
            number=num,
            title=f"{repo} #{num}",
            state="OPEN",
            labels=[],
            url=f"https://github.com/{repo}/issues/{num}",
            body=f"Body for {repo}#{num}",
            comments=[],
            is_pr=False,
            route="gh",
        )

    monkeypatch.setattr(rr, "fetch_via_gh", _fake_gh)

    rc = rr.main(["--repo", "cofade/open-garden-planner", "--pr", "501", "42"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "=== ISSUE #42 — cofade/open-garden-planner #42 ===\nrelation: requested" in out
    assert "=== ISSUE other/repo#42 — other/repo #42 ===\nrelation: closing" in out

    rc_json = rr.main(["--repo", "cofade/open-garden-planner", "--pr", "501", "--format", "json", "42"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    by_repo = {(i["repo"], i["number"]): i["relations"] for i in payload["issues"]}
    assert by_repo == {
        ("cofade/open-garden-planner", 42): ["requested"],
        ("other/repo", 42): ["closing"],
    }


def test_non_commit_blob_endpoints_return_exit_code_2() -> None:
    """#1062: blobs/trees at --base or --head must fail with exit code 2, never exit 0."""
    assert rr.main(["--repo", "cofade/open-garden-planner", "--base", "HEAD:AGENTS.md", "--head", "HEAD"]) == 2
    assert rr.main(["--repo", "cofade/open-garden-planner", "--base", "HEAD", "--head", "HEAD:AGENTS.md"]) == 2
