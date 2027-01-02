"""Exercise the CLI in a real disposable repository. All GitHub traffic is in memory."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import review_archive as archive
from scripts import review_candidate as candidate
from scripts import review_history as history
from scripts import review_learning as rl
from scripts import review_lessons as lessons

pytestmark = pytest.mark.guard


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "canonical_remote", lambda _remote: None)
    # Deterministic requirements binding: matches the prep() helper envelope so
    # re-preparing an already prepared report stays byte-identical.
    monkeypatch.setattr(rl, "requirements_digest", lambda _number: "0" * 64)
    target = tmp_path / "checkout"
    target.mkdir()
    for tree in lessons.TREES:
        folder = Path(tree) / lessons.SKILL
        for file in ("SKILL.md", "references/geometry/pivot.md"):
            path = target / folder / file
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(rl.ROOT / folder / file, path)
    reference = target / "docs/11-risks-and-technical-debt/pitfalls/04-ui-panels-dialogs.md"
    reference.parent.mkdir(parents=True)
    reference.write_text("Evidence", encoding="utf-8")
    (target / "quality").mkdir()
    (target / "quality/master-protection.json").write_text(
        json.dumps({"required_status_checks": {"contexts": ["Test"]}}), encoding="utf-8"
    )
    for module in (rl, lessons, history):
        monkeypatch.setattr(module, "ROOT", target)
    lessons.git("init", "-b", "master")
    lessons.git("config", "user.name", "Test")
    lessons.git("config", "user.email", "tests@example.invalid")
    lessons.git("config", "commit.gpgsign", "false")
    (target / "canvas").mkdir()
    (target / "canvas/a.py").write_text("before", encoding="utf-8")
    save()
    remote = tmp_path / "origin.git"
    lessons.git("init", "--bare", str(remote))
    lessons.git("remote", "add", "origin", str(remote))
    lessons.git("push", "origin", "master")
    lessons.git("checkout", "-b", "work")
    return target


def save():
    lessons.git("add", "-A")
    lessons.git("commit", "-m", "fixture")
    return lessons.commit("HEAD")


def test_multi_round_cli(repo, monkeypatch, capsys):
    monkeypatch.setattr(archive.Archive, "load", lambda _self: [])
    rows = []
    check = {"name": "Test", "status": "IN_PROGRESS"}

    def fake(*args, stdin=None):
        if args[0] == "pr":
            return {
                "author": {"login": "tester"},
                "baseRefName": "master",
                "headRefOid": lessons.commit("HEAD"),
                "statusCheckRollup": [check],
            }
        if args[1] == "user":
            return {"login": "tester"}
        if stdin:
            rows.append(
                {
                    **json.loads(stdin),
                    "user": {"login": "tester"},
                    "created_at": "2026-12-29T10:00:00Z",
                    "updated_at": "2026-12-29T10:00:00Z",
                }
            )
            return {}
        return [rows]

    monkeypatch.setattr(rl, "gh", fake)

    def cli(*args, error=None, raw=False):
        full_args = list(args) if raw else [*args, "--json"]
        monkeypatch.setattr(sys, "argv", ["review_learning.py", *full_args])
        status = rl.main()
        out = capsys.readouterr()
        if error:
            assert status and error in out.err, out
            return {}
        assert status == 0, out
        return out.out if raw else json.loads(out.out)

    (repo / "canvas/a.py").rename(repo / "renamed.py")
    assert cli("suggest", "--base", "master", "--role", "author")["suggested"] == ["pivot"]
    human_suggest = cli("suggest", "--base", "master", "--role", "author", raw=True)
    assert "Behavioral index:" in human_suggest and "pivot [geometry]" in human_suggest
    head = save()
    prev = "first"
    path = repo.parent / "report.md"

    def publish(data, body="Verified proposal"):
        nonlocal prev
        report = (
            body
            + history.MARK
            + "```json\n"
            + json.dumps(
                dict(data, version=1, previous=prev, head=head, role="senior", requirements="0" * 64)
            )
            + "\n```"
        )
        path.write_text(report, encoding="utf-8")
        args = ["--role", "senior", "--base", "master", "--head", head, "--report", str(path)]
        if "verdict" in data:
            assert cli("validate-round", *args)["valid"]
        prev = cli("publish", "--legacy", "--pr", "42", *args)["published"]
        assert prev == rl.digest(report)

    def review(n, findings, proposals, result, kind="implementation"):
        matches = cli("suggest", "--base", "master", "--head", head, "--role", "senior")
        assert "canvas/a.py" in matches["paths"] and "renamed.py" in matches["paths"]
        data = {k: matches[k] for k in ("suggested", "catalogue", "base")}
        body = "\n".join(
            f"## {title}\nChecked the fixture.\nSources read:\n| Source | Requirement |"
            for title in history.HEADINGS["senior"]
        )
        if result == "changes":
            body += "\n### P1\nSR-001 position drift"
        publish(
            dict(
                data,
                kind=kind,
                round=n,
                findings=findings,
                proposals=proposals,
                coverage=[
                    {
                        "id": "pivot",
                        "status": "applied",
                        "evidence": "test_resize verified rotation",
                    }
                ],
                scope="Renaming a 2D fixture. No rendering.",
                visual=False,
                verdict=result,
                model="fixture",
                harness="pytest",
                skill="ogp-review-learning",
                index_checked=True,
            ),
            body + "\nReview result: " + result,
        )

    assert cli("check")["lessons"] == ["pivot"]
    base_sha = lessons.commit("master")
    publish(
        {
            "kind": "design",
            "model": "fixture",
            "harness": "pytest",
            "base": base_sha,
            "round": 1,
            "reason": "Review design before coding",
        }
    )
    publish(
        {
            "kind": "invalid",
            "model": "fixture",
            "harness": "pytest",
            "base": base_sha,
            "round": 1,
            "reason": "Missing skill evidence",
        }
    )
    issue = {
        "id": "SR-001",
        "severity": "P1",
        "status": "open",
        "origin": "first",
        "evidence": "Shift after rotation",
        "learning": "Expand existing probe",
        "impact": "Placed items drift from their planned position",
        "action": "Pin the pivot with a rotation regression test",
    }
    review(1, [issue], [], "changes")
    (repo / "renamed.py").write_text("fixed", encoding="utf-8")
    head = save()
    file = "geometry/pivot.md"
    paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    original = (repo / paths[0]).read_text(encoding="utf-8")
    amendment = original + "\nRepeat with a translated parent.\n"
    # SR-008: proposal text with CRLF must still match normalized committed LF file.
    proposal = {
        "file": file,
        "action": "improve",
        "reason": "Cover rotated parents",
        "text": amendment.replace("\n", "\r\n"),
    }
    issue.update(status="resolved", evidence="No drift on reload")
    review(2, [issue], [proposal], "clean")
    start = head
    for p in paths:
        (repo / p).write_text(amendment, encoding="utf-8")
    head = save()
    key = "senior/2/" + file
    publish(
        {
            "kind": "decision",
            "proposal": key,
            "decision": "accepted",
            "base": base_sha,
            "evidence": "Applied the exact check",
        }
    )
    publish(
        {
            "kind": "carry",
            "from": start,
            "exception": "lesson",
            "accepted": [key],
            "paths": paths,
            "base": base_sha,
            "evidence": "Only accepted lesson copies changed",
        }
    )
    args = ["verify-pr", "--pr", "42", "--base", "master", "--head", head]
    cli(*args, "--preliminary", error="not successful")
    check.update(status="COMPLETED", conclusion="SUCCESS")
    assert cli(*args, "--preliminary")["verified_head"] == head
    cli(*args, error="finalization missing")
    # SR-001: owner discovers a manual defect after clean round 2; fixed before round 3 finalization.
    (repo / "renamed.py").write_text("fixed after manual check", encoding="utf-8")
    head = save()
    manual_issue = {
        "id": "SR-002",
        "severity": "P0",
        "status": "resolved",
        "origin": "manual",
        "evidence": "Owner spotted missed edge case; fixed and covered by test_manual_case",
        "learning": "Pinned with deterministic integration test",
    }
    # SR-013: a manual-test failure returns to implementation on the replacement
    # head; finalization may only confirm that same head afterwards.
    review(3, [issue, manual_issue], [], "clean")
    review(4, [issue, manual_issue], [], "clean", "finalization")
    assert cli("verify-pr", "--pr", "42", "--base", "master", "--head", head)["final"]
    summary = cli("summary", "--pr", "42", "42")
    assert summary["aggregate"]["senior.implementation"] == 3
    assert summary["aggregate"]["senior.manual"] == 1
    human_summary = cli("summary", "--pr", "42", raw=True)
    assert "PR #42" in human_summary and "Aggregate:" in human_summary
    (repo / "unreviewed").write_text("new", encoding="utf-8")
    new_head = save()
    cli("verify-pr", "--pr", "42", "--base", "master", "--head", head, error="head changed")
    cli("verify-pr", "--pr", "42", "--base", "master", "--head", new_head, error="stale")
    rows.pop(1)
    cli("summary", "--pr", "42", error="out-of-order")


@pytest.mark.parametrize(
    ("path", "content", "allowed"),
    [
        ("docs/usage.md", "# Usage Guide\n\nKeyboard shortcuts updated.\n", True),
        ("docs/3d.md", "# Guide\n\nUpdated text.\n", False),
        ("docs/09-architecture-decisions/ADR-065-built-world.md", "# Built world\n\nDetails.\n", False),
        (
            "docs/09-architecture-decisions/ADR-070-living-garden.md",
            "# Living garden\n\nWeather and particles in scene3d.\n",
            False,
        ),
        (
            "docs/09-architecture-decisions/ADR-093-plan-context.md",
            "# Plan surroundings\n\nSurroundings update.\n",
            False,
        ),
        (
            "docs/09-architecture-decisions/ADR-053-clock.md",
            "# Simulation clock\n\nUpdates lighting and shadows.\n",
            False,
        ),
        ("docs/notes.md", "# Notes\n\nAdjust shader roughness value.\n", False),
        ("src/height.py", "HEIGHT = 2\n", False),
        ("scripts/check.py", "print('ok')\n", False),
        (".claude/agents/ogp-3d-reviewer.md", "# Prompt\n\nUpdated.\n", False),
    ],
)
def test_visual_exception(repo, path, content, allowed):
    """SR-003: visual carry checks both expanded path exclusions and diff/header content."""
    base = lessons.commit("HEAD")
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    head = save()
    state = rl.History(covered={"3d": base}, last={"3d": {"head": base, "base": base}})
    event = {
        "role": "3d",
        "head": head,
        "from": base,
        "paths": [path],
        "exception": "visual",
        "evidence": "Verified no visual effect",
    }
    if allowed:
        state.carry(event)
        assert state.covered["3d"] == head
    else:
        with pytest.raises(ValueError):
            state.carry(event)


def test_chained_3d_carries_and_exception_a_composition(repo):
    """SR-002: consecutive nonvisual carries and Exception B followed by Exception A both work."""
    h1 = lessons.commit("HEAD")
    (repo / "docs/usage.md").parent.mkdir(parents=True, exist_ok=True)
    (repo / "docs/usage.md").write_text("# Usage\n\nStep one.\n", encoding="utf-8")
    h2 = save()
    state = rl.History(covered={"3d": h1}, last={"3d": {"head": h1, "base": h1}})
    state.carry(
        {
            "role": "3d",
            "head": h2,
            "from": h1,
            "paths": ["docs/usage.md"],
            "exception": "visual",
            "evidence": "Pure keyboard shortcut doc edit",
        }
    )
    assert state.covered["3d"] == h2

    # Second consecutive nonvisual doc commit from direct clean anchor h1.
    (repo / "docs/faq.md").write_text("# FAQ\n\nExport CSV instructions.\n", encoding="utf-8")
    h3 = save()
    state.carry(
        {
            "role": "3d",
            "head": h3,
            "from": h1,
            "paths": ["docs/faq.md", "docs/usage.md"],
            "exception": "visual",
            "evidence": "Both doc files remain nonvisual across h1..h3",
        }
    )
    assert state.covered["3d"] == h3

    # Exception B followed by Exception A (accepted mirrored lesson addition/improvement).
    file = "geometry/pivot.md"
    lesson_paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    amended = (repo / lesson_paths[0]).read_text(encoding="utf-8") + "\nCheck child groups.\n"
    for p in lesson_paths:
        (repo / p).write_text(amended, encoding="utf-8")
    h4 = save()
    key = "senior/1/" + file
    state.proposals[key] = {
        "file": file,
        "action": "improve",
        "text": amended,
        "decision": "accepted",
        "decision_head": h4,
    }
    state.carry(
        {
            "role": "3d",
            "head": h4,
            "from": h1,
            "paths": sorted(["docs/faq.md", "docs/usage.md", *lesson_paths]),
            "exception": "visual",
            "accepted": [key],
            "evidence": "Intervening delta contains only nonvisual docs and accepted lesson",
        }
    )
    assert state.covered["3d"] == h4


def test_consolidate_and_retire_proposal_decisions(repo):
    """SR-007: retire and consolidate decisions verify mirrored deletion/modification."""
    file = "geometry/pivot.md"
    lesson_paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    # Add a second lesson so catalogue stays non-empty when retiring/consolidating.
    for tree in lessons.TREES:
        dup = repo / tree / lessons.REFS / "geometry/dup.md"
        dup.write_text(
            (repo / tree / lessons.REFS / file)
            .read_text(encoding="utf-8")
            .replace('id = "pivot"', 'id = "dup"'),
            encoding="utf-8",
        )
    h1 = save()

    # Retire removes both mirrored copies.
    for tree in lessons.TREES:
        (repo / tree / lessons.REFS / "geometry/dup.md").unlink()
    h2 = save()
    state = rl.History()
    state.proposals["senior/1/geometry/dup.md"] = {
        "file": "geometry/dup.md",
        "action": "retire",
        "role": "senior",
        "head": h1,
    }
    state.decide(
        {
            "role": "senior",
            "head": h2,
            "proposal": "senior/1/geometry/dup.md",
            "decision": "accepted",
            "evidence": "Retired obsolete duplicate lesson",
        }
    )
    assert state.counts["senior.retire"] == 1

    # Consolidate may remove a duplicate file cleanly too.
    for tree in lessons.TREES:
        dup2 = repo / tree / lessons.REFS / "geometry/dup2.md"
        dup2.write_text(
            (repo / tree / lessons.REFS / file)
            .read_text(encoding="utf-8")
            .replace('id = "pivot"', 'id = "dup2"'),
            encoding="utf-8",
        )
    h3 = save()
    for tree in lessons.TREES:
        (repo / tree / lessons.REFS / "geometry/dup2.md").unlink()
    h4 = save()
    state.proposals["senior/2/geometry/dup2.md"] = {
        "file": "geometry/dup2.md",
        "action": "consolidate",
        "role": "senior",
        "head": h3,
    }
    state.decide(
        {
            "role": "senior",
            "head": h4,
            "proposal": "senior/2/geometry/dup2.md",
            "decision": "accepted",
            "evidence": "Consolidated duplicate check into pivot.md",
        }
    )
    assert state.counts["senior.consolidate"] == 1
    assert lesson_paths


def test_lesson_exception_rejects_mixed_and_mismatched(repo):
    base = lessons.commit("HEAD")
    file = "geometry/pivot.md"
    paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    for path in paths:
        (repo / path).write_text("changed", encoding="utf-8")
    state = rl.History(covered={"senior": base}, last={"senior": {"head": base, "base": base}})
    for mixed in (False, True):
        if mixed:
            (repo / "code.py").touch()
        head = save()
        state.proposals["key"] = {
            "file": file,
            "action": "improve",
            "text": "changed" if mixed else "other",
            "decision": "accepted",
            "decision_head": head,
        }
        with pytest.raises(ValueError, match="mixed|differs"):
            state.carry(
                {
                    "role": "senior",
                    "head": head,
                    "from": base,
                    "paths": lessons.changed(base, head),
                    "exception": "lesson",
                    "accepted": ["key"],
                    "evidence": "Requested delta",
                }
            )


def test_invalid_catalogue_and_mirror_drift(repo):
    """SR-007: catalogue rejects .agents/.claude drift as well as invalid TOML."""
    (repo / ".claude" / lessons.REFS / "geometry/pivot.md").write_text(
        (repo / ".claude" / lessons.REFS / "geometry/pivot.md").read_text(encoding="utf-8")
        + "\ndrift\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unequal"):
        rl.catalogue(None)
    for tree in lessons.TREES:
        file = repo / tree / lessons.REFS / "geometry/pivot.md"
        file.write_text("invalid", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected"):
        rl.catalogue(None)
    with pytest.raises(subprocess.CalledProcessError):
        lessons.commit("missing")


def test_new_lesson_retrieval_and_historical_selection(repo):
    (repo / "canvas/a.py").unlink()
    reviewed = save()
    initial = rl.suggest("master", reviewed, "senior")
    assert initial["suggested"] == ["pivot"]
    for tree in lessons.TREES:
        folder = repo / tree / lessons.REFS / "geometry"
        lesson = (folder / "pivot.md").read_text(encoding="utf-8")
        (folder / "anchor.md").write_text(
            lesson.replace('id = "pivot"', 'id = "anchor"').replace(
                "Resize an already rotated object",
                "Compare the original and restored scene anchors",
            ),
            encoding="utf-8",
        )
    new = save()
    (repo / "canvas/b.py").write_text("another path", encoding="utf-8")
    followup = save()
    assert rl.suggest(new, followup, "senior")["suggested"] == ["anchor", "pivot"]
    assert rl.suggest("master", reviewed, "senior") == initial
    assert rl.suggest(new, followup, "3d")["suggested"] == []


def test_broken_reference_or_duplicate_is_invalid(repo):
    for tree in lessons.TREES:
        folder = repo / tree / lessons.REFS / "state"
        folder.mkdir()
        (folder / "pivot.md").write_text(
            (folder.parent / "geometry/pivot.md")
            .read_text(encoding="utf-8")
            .replace('topic = "geometry"', 'topic = "state"'),
            encoding="utf-8",
        )
    with pytest.raises(ValueError, match="duplicate"):
        rl.catalogue(None)
    for tree in lessons.TREES:
        (repo / tree / lessons.REFS / "state/pivot.md").unlink()
    (repo / "docs/11-risks-and-technical-debt/pitfalls/04-ui-panels-dialogs.md").unlink()
    with pytest.raises(ValueError, match="missing lesson reference"):
        rl.catalogue(None)


@pytest.mark.parametrize("version_sync", [False, True])
def test_compact_archive_recovery_and_candidate(repo, monkeypatch, tmp_path, version_sync):
    """Use a real independent bare remote. A crash between push and comment must fail closed."""
    if version_sync:
        (repo / "pyproject.toml").write_text('version = "1.0.1"\n', encoding="utf-8")
    (repo / "README.md").write_text(
        "sync version" if version_sync else "description", encoding="utf-8"
    )
    head = save()
    rows = []
    check = {"name": "Test", "status": "COMPLETED", "conclusion": "SUCCESS"}

    def fake(*args, stdin=None):
        if args[0] == "pr":
            return {
                "headRefOid": head,
                "baseRefName": "master",
                "statusCheckRollup": [check],
                "author": {"login": "tester"},
            }
        if args[1] == "user":
            return {"login": "tester"}
        if stdin:
            rows.append({**json.loads(stdin), "user": {"login": "tester"}})
        return [rows]

    monkeypatch.setattr(rl, "gh", fake)
    base = lessons.commit("master")
    args = rl.argparse.Namespace(
        pr=[42],
        command="publish",
        head=head,
        base="master",
        role="senior",
        compact=True,
        report=tmp_path / "report",
    )
    sections = dict.fromkeys(
        history.HEADINGS["senior"], "Probe passed.\nSources read:\n| Source | Requirement |"
    )
    raw = json.dumps(
        {
            "sections": sections,
            "kind": "implementation",
            "index_checked": True,
            "visual": False,
            "verdict": "clean",
            "scope": "Only README documentation",
            "model": "test",
            "harness": "fixture",
            "coverage": [],
            "findings": [],
            "proposals": [],
        }
    )
    canonical = prep(raw, history.History(), base, head)
    args.report.write_text(canonical, encoding="utf-8")
    store = archive.Archive(42, "tester")
    tip = store.append(canonical, "")
    with pytest.raises(ValueError, match="incomplete"):
        rl.archived(42, "tester", rows)
    with pytest.raises(subprocess.CalledProcessError):
        store.append(canonical + "different", "")
    with pytest.raises(ValueError, match="publisher"):
        archive.Archive(42, "wrong").load()
    rl.execute(args)
    rl.execute(args)
    assert len(rows) == 1 and len(rows[0]["body"]) < 1500 and tip in rows[0]["body"]
    with pytest.raises(ValueError, match="edited"):
        archive.reconcile([{**rows[0], "body": rows[0]["body"] + "!"}], "tester", store.load())
    with pytest.raises(ValueError, match="missing archive"):
        archive.reconcile(rows, "tester", [])
    args.command = "handoff"
    args.exe = tmp_path / "build.exe"
    args.exe.write_bytes(b"candidate")
    calls = []
    monkeypatch.setattr(candidate, "exercise", lambda exe: calls.append(exe))
    with pytest.raises(ValueError, match="finalization"):
        rl.execute(args)
    args.command = "publish"
    args.report.write_text(raw.replace("implementation", "finalization"), encoding="utf-8")
    rl.execute(args)
    args.command = "handoff"
    proof = candidate.receipt_path("review-build.json")
    proof.write_text(
        json.dumps({"head": base, "build": candidate.build_id(args.exe)}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="stale manual build"):
        rl.execute(args)
    proof.write_text(
        json.dumps({"head": head, "build": candidate.build_id(args.exe)}), encoding="utf-8"
    )
    args.approval = rl.execute(args)["candidate"]
    args.command = "confirm"
    assert rl.execute(args)["stage"] == "confirmed"
    assert len(calls) == 1 and len(rows) == 2
    if version_sync:
        # Same gate and candidate receipt under the existing mechanical sync authorization.
        assert rl.execute(args)["stage"] == "confirmed" and len(rows) == 2
        return
    check["status"] = "IN_PROGRESS"
    with pytest.raises(ValueError, match="not successful"):
        rl.execute(args)
    check["status"] = "COMPLETED"
    args.exe.write_bytes(b"different")
    with pytest.raises(ValueError, match="stale manual"):
        rl.execute(args)
    (repo / "README.md").write_text("after manual failure", encoding="utf-8")
    head = save()
    args.head = head
    with pytest.raises(ValueError, match="stale"):
        rl.execute(args)
    # A reported manual defect needs implementation and finalization on the replacement.
    args.command = "publish"
    args.report.write_text(raw, encoding="utf-8")
    rl.execute(args)
    args.command = "handoff"
    args.approval = None
    with pytest.raises(ValueError, match="finalization"):
        rl.execute(args)
    args.command = "publish"
    args.report.write_text(raw.replace("implementation", "finalization"), encoding="utf-8")
    rl.execute(args)
    args.command = "handoff"
    with pytest.raises(ValueError, match="stale manual build"):
        rl.execute(args)
    proof.write_text(
        json.dumps({"head": head, "build": candidate.build_id(args.exe)}), encoding="utf-8"
    )
    args.approval = rl.execute(args)["candidate"]
    args.command = "confirm"
    assert rl.execute(args)["stage"] == "confirmed"
    assert len(rows) == 4 and len(calls) == 2


def test_detached_clone_restores_superseded_revision(repo, tmp_path, monkeypatch):
    remote = lessons.git("remote", "get-url", "origin").strip()
    fresh = tmp_path / "fresh"
    (repo / "changed").write_text("old head", encoding="utf-8")
    old = save()
    lessons.git("push", "origin", "HEAD:refs/heads/topic")
    lessons.git("push", "origin", "--delete", "topic")
    lessons.git(
        "clone", "--no-local", "--single-branch", "--branch", "master", str(remote), str(fresh)
    )
    monkeypatch.setattr(lessons, "ROOT", fresh)
    lessons.git("checkout", "--detach", "HEAD")
    with pytest.raises(subprocess.CalledProcessError):
        lessons.commit(old)
    report = (
        "Archived assessment"
        + history.MARK
        + "\x60\x60\x60json\n"
        + json.dumps({"version": 1, "head": old, "previous": "first"})
        + "\n\x60\x60\x60"
    )
    archive.restore_objects(report)
    assert lessons.commit(old) == old


def github_fake(rows, monkeypatch):
    """In-memory GitHub: PR view, user login, comment list and comment POST."""

    def fake(*args, stdin=None):
        if args[0] == "pr":
            return {
                "author": {"login": "tester"},
                "baseRefName": "master",
                "headRefOid": lessons.commit("HEAD"),
                "statusCheckRollup": [],
            }
        if args[1] == "user":
            return {"login": "tester"}
        if stdin:
            rows.append(
                {
                    **json.loads(stdin),
                    "user": {"login": "tester"},
                    "created_at": "2026-12-29T10:00:00Z",
                    "updated_at": "2026-12-29T10:00:00Z",
                }
            )
            return {}
        return [rows]

    monkeypatch.setattr(rl, "gh", fake)


def raw_report(kind, coverage=None, verdict="clean", findings=None):
    """Structured reviewer input; prepare() supplies base, round and chain link."""
    sections = dict.fromkeys(
        history.HEADINGS["senior"], "Probe passed.\nSources read:\n| Source | Requirement |"
    )
    if findings and any(f["status"] in history.OPEN for f in findings):
        sections["Concrete problems (ranked by severity)"] = (
            "### P0\nSR-001 drift\nSources read:\n| Source | Requirement |"
        )
    return json.dumps(
        {
            "sections": sections,
            "kind": kind,
            "index_checked": True,
            "visual": False,
            "verdict": verdict,
            "scope": "Only fixture documentation",
            "model": "test",
            "harness": "fixture",
            "coverage": coverage or [],
            "findings": findings or [],
            "proposals": [],
        }
    )


def prep(raw, state, base, head, role="senior"):
    """prepare() with the publication envelope a real compact() call computes."""
    bindings = {
        "repository": "cofade/open-garden-planner",
        "pr": 42,
        "requirements": "0" * 64,
        "base": base,
        "catalogue": "v",
        "round": len(state.events) + 1,
    }
    return archive.prepare(raw, state, base, head, role, bindings=bindings)


def senior_v1_report(head_sha, kind, round, previous, findings=None, verdict="clean"):
    """A complete v1-format senior report for direct replay or legacy publication."""
    matches = rl.suggest("master", head_sha, "senior")
    body = "\n\n".join(
        f"## {title}\nChecked.\nSources read:\n| Source | Requirement |"
        for title in history.HEADINGS["senior"]
    )
    if findings and any(f["status"] in history.OPEN for f in findings):
        body += "\n\n### P0\nSR-001 drift"
    data = {
        "version": 1,
        "kind": kind,
        "round": round,
        "head": head_sha,
        "base": matches["base"],
        "previous": previous,
        "role": "senior",
        "requirements": "0" * 64,
        "model": "fixture",
        "harness": "pytest",
        "verdict": verdict,
        "scope": "Fixture documentation change only",
        "visual": False,
        "skill": "ogp-review-learning",
        "index_checked": True,
        "catalogue": matches["catalogue"],
        "suggested": matches["suggested"],
        "coverage": [
            {"id": key, "status": "applied", "evidence": "test_fixture verified the pivot"}
            for key in matches["suggested"]
        ],
        "findings": findings or [],
        "proposals": [],
    }
    return (
        body
        + "\nReview result: "
        + verdict
        + history.MARK
        + "```json\n"
        + json.dumps(data)
        + "\n```"
    )


def test_scope_anchors_only_at_clean_verified_heads(repo):
    """SR-011: blocked, changes or invalid history never narrows review scope."""
    base = lessons.commit("master")
    requirements = "r" * 64

    def data(head, verdict, round=1):
        return {
            "role": "senior",
            "round": round,
            "head": head,
            "kind": "implementation",
            "base": base,
            "verdict": verdict,
            "visual": False,
            "findings": [],
            "proposals": [],
            "requirements": requirements,
        }

    (repo / "canvas/a.py").write_text("one", encoding="utf-8")
    head_a = save()
    state = rl.History()
    state.record(data(head_a, "clean"))
    # Valid control: the clean head itself reuses verified evidence when the
    # requirements are unchanged as well as the Git identity.
    assert candidate.scope(state, "master", head_a, requirements)["senior"][
        "decision"
    ].startswith("verified")
    # SR-011: same head and base with changed requirements escalates instead of
    # reporting verified reuse; unbound requirements fail closed the same way.
    changed_requirements = candidate.scope(state, "master", head_a, "x" * 64)
    assert changed_requirements["senior"]["decision"].startswith("review")
    assert changed_requirements["senior"]["source"] == base
    unbound = candidate.scope(state, "master", head_a)
    assert unbound["senior"]["decision"].startswith("review")
    assert unbound["senior"]["source"] == base

    (repo / "canvas/a.py").write_text("two", encoding="utf-8")
    head_b = save()
    state.record(data(head_b, "blocked", round=2))
    (repo / "canvas/a.py").write_text("three", encoding="utf-8")
    head_c = save()
    # Counterexample: the source is the clean anchor A, never the blocked head B.
    result = candidate.scope(state, "master", head_c)
    assert result["senior"]["source"] == head_a
    assert result["senior"]["paths"] == lessons.changed(head_a, head_c)
    assert result["senior"]["decision"].startswith("review")

    # No clean anchor at all: the full delta from the base.
    fresh = rl.History()
    fresh.record(data(head_b, "changes"))
    assert candidate.scope(fresh, "master", head_c)["senior"]["source"] == base

    # An invalid attempt revokes the anchor and escalates to the full delta.
    state.replay(
        "Invalid attempt"
        + history.MARK
        + "```json\n"
        + json.dumps(
            {
                "version": 1,
                "role": "senior",
                "kind": "invalid",
                "head": head_c,
                "previous": "first",
                "reason": "False test claim",
                "model": "m",
                "harness": "h",
                "base": base,
                "round": 3,
            }
        )
        + "\n```"
    )
    reverted = candidate.scope(state, "master", head_c)
    assert reverted["senior"]["source"] == base
    assert reverted["senior"]["decision"].startswith("full")

    # Changed base: an anchor whose base no longer matches escalates to full.
    anchored = rl.History()
    anchored.record(data(head_a, "clean"))
    url = lessons.git("remote", "get-url", "origin").strip()
    other = repo.parent / "other"
    lessons.git("clone", url, str(other))
    lessons.git("-C", str(other), "config", "user.name", "Test")
    lessons.git("-C", str(other), "config", "user.email", "tests@example.invalid")
    (other / "master-only.txt").write_text("moved", encoding="utf-8")
    lessons.git("-C", str(other), "add", "-A")
    lessons.git("-C", str(other), "commit", "-m", "master advanced")
    lessons.git("-C", str(other), "push", "origin", "master")
    lessons.git("fetch", "origin")
    lessons.git("merge", "origin/master", "-m", "merge master")
    head_d = lessons.commit("HEAD")
    moved = candidate.scope(anchored, "origin/master", head_d)
    assert moved["senior"]["source"] == lessons.commit("origin/master")
    assert moved["senior"]["decision"].startswith("full")


def test_legacy_finalization_refused_without_same_head_clean_round(repo, monkeypatch, tmp_path):
    """SR-013: the legacy route refuses finalization on an unverified head."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"

    def publish(text, head_sha):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head_sha,
                base="master",
                role="senior",
                report=path,
                compact=False,
            )
        )

    first = senior_v1_report(head, "implementation", 1, "first")
    publish(first, head)
    (repo / "README.md").write_text("two", encoding="utf-8")
    head = save()
    # Refused: finalization on a head without a clean implementation round.
    with pytest.raises(ValueError, match="stale"):
        publish(senior_v1_report(head, "finalization", 2, rl.digest(first)), head)
    assert len(rows) == 1
    # Valid control: implementation on the head, then finalization on that head.
    second = senior_v1_report(head, "implementation", 2, rl.digest(first))
    publish(second, head)
    publish(senior_v1_report(head, "finalization", 3, rl.digest(second)), head)
    assert len(rows) == 3


def test_compact_finalization_refused_without_same_head_clean_round(repo, monkeypatch, tmp_path):
    """SR-013: the compact route refuses finalization on an unverified head."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.json"

    def publish(kind, head_sha):
        path.write_text(raw_report(kind), encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head_sha,
                base="master",
                role="senior",
                report=path,
                compact=True,
            )
        )

    publish("implementation", head)
    (repo / "README.md").write_text("two", encoding="utf-8")
    head = save()
    with pytest.raises(ValueError, match="stale"):
        publish("finalization", head)
    assert len(rows) == 1
    publish("implementation", head)
    publish("finalization", head)
    assert len(rows) == 3


def test_publish_refuses_stale_base(repo, monkeypatch, tmp_path):
    """SR-014: publication refuses a report whose base is not current master."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.json"
    path.write_text(raw_report("implementation"), encoding="utf-8")
    args = rl.argparse.Namespace(
        pr=[42],
        command="publish",
        head=head,
        base="master",
        role="senior",
        report=path,
        compact=True,
    )
    # Advance canonical master from a second clone; the local master ref stays.
    url = lessons.git("remote", "get-url", "origin").strip()
    other = tmp_path / "other"
    lessons.git("clone", url, str(other))
    lessons.git("-C", str(other), "config", "user.name", "Test")
    lessons.git("-C", str(other), "config", "user.email", "tests@example.invalid")
    (other / "master-only.txt").write_text("moved", encoding="utf-8")
    lessons.git("-C", str(other), "add", "-A")
    lessons.git("-C", str(other), "commit", "-m", "master advanced")
    lessons.git("-C", str(other), "push", "origin", "master")
    with pytest.raises(ValueError, match="fetch current master"):
        rl.execute(args)
    assert not rows
    # Passing control: fetch, merge the new master and publish against it.
    lessons.git("fetch", "origin")
    lessons.git("merge", "origin/master", "-m", "merge master")
    args.head = lessons.commit("HEAD")
    args.base = "origin/master"
    rl.execute(args)
    assert len(rows) == 1


def test_compact_publish_refuses_forged_round(repo, monkeypatch, tmp_path):
    """SR-015: a forged round on a non-assessment event is refused before any write."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.json"

    def design(round_value):
        payload = {
            "sections": {"Design": "Fixture design note"},
            "kind": "design",
            "model": "fixture-model",
            "harness": "pytest-harness",
            "scope": "Fixture documentation change only",
            "result": "designed",
            "reason": "Review design before coding",
        }
        if round_value is not None:
            payload["round"] = round_value
        path.write_text(json.dumps(payload), encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head,
                base="master",
                role="senior",
                report=path,
                compact=True,
            )
        )

    with pytest.raises(ValueError, match="stale or forged round"):
        design(99)
    assert not rows
    # Valid control: the boundary binds the round when the author omits it.
    design(None)
    assert len(rows) == 1


def test_exercise_uses_canonical_no_inherited_handle_launch(repo, monkeypatch):
    """SR-009: frozen checks run via Start-Process -Wait -PassThru, never a pipe."""
    calls = []
    scripts = []

    def fake_run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        scripts.append(Path(argv[-1]).read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(argv, 124 if len(calls) == 1 else 0)

    monkeypatch.setattr(candidate, "subprocess", type("S", (), {"run": staticmethod(fake_run)}))
    exe = repo / "dist/OpenGardenPlanner/OpenGardenPlanner.exe"
    candidate.exercise(exe)
    assert [call[0][:2] for call in calls] == [["powershell", "-NoProfile"]] * 2
    assert all("-File" in call[0] for call in calls)
    smoke, selftest = scripts
    assert "Start-Process -FilePath $exe -PassThru" in smoke
    assert "Stop-Process -Id $p.Id; exit 124" in smoke
    assert "Start-Process -FilePath $exe -ArgumentList '--selftest' -Wait -PassThru" in selftest
    assert calls[1][1]["env"]["OGP_SELFTEST_LOG"].endswith("review-selftest.log")
    # Faulty controls: an early smoke exit and a failing self-test both refuse.
    monkeypatch.setattr(
        candidate,
        "subprocess",
        type("S", (), {"run": staticmethod(lambda argv, **_kw: subprocess.CompletedProcess(argv, 1))}),
    )
    with pytest.raises(ValueError, match="smoke"):
        candidate.exercise(exe)
    responses = iter([124, 1])
    monkeypatch.setattr(
        candidate,
        "subprocess",
        type(
            "S",
            (),
            {"run": staticmethod(lambda argv, **_kw: subprocess.CompletedProcess(argv, next(responses)))},
        ),
    )
    with pytest.raises(ValueError, match="selftest"):
        candidate.exercise(exe)


@pytest.mark.skipif(os.name != "nt", reason="handle inheritance is a Windows condition")
def test_frozen_launch_handle_controls(tmp_path, monkeypatch):
    """SR-009: a piped launch masks #291; Start-Process reproduces no handle."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pytest.skip("pythonw.exe unavailable")
    result = tmp_path / "result.txt"
    monkeypatch.setenv("OGP_PROBE_RESULT", str(result))
    (tmp_path / "probe.py").write_text(
        "import os, pathlib, sys\n"
        "pathlib.Path(os.environ['OGP_PROBE_RESULT']).write_text("
        "'none' if sys.stdout is None else 'handle', encoding='utf-8')\n",
        encoding="utf-8",
    )
    # Faulty control: an inherited pipe hands the GUI-subsystem probe a handle.
    subprocess.run([str(pythonw), "probe.py"], cwd=tmp_path, stdout=subprocess.PIPE, check=True)
    assert result.read_text(encoding="utf-8") == "handle"
    # Passing control: the canonical Start-Process launch inherits no handle.
    script = tmp_path / "launch.ps1"
    script.write_text(
        f"$pythonw = '{pythonw}'\n"
        f"Set-Location '{tmp_path}'\n"
        "$p = Start-Process -FilePath $pythonw -ArgumentList 'probe.py' -Wait -PassThru\n"
        "exit $p.ExitCode\n",
        encoding="utf-8",
    )
    subprocess.run(["powershell", "-NoProfile", "-File", str(script)], check=True)
    assert result.read_text(encoding="utf-8") == "none"


def test_finalization_anchor_cannot_be_laundered_legacy(repo, monkeypatch, tmp_path):
    """SR-013: a prior bypass finalization never anchors a new one (legacy route)."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head_a = save()
    (repo / "README.md").write_text("two", encoding="utf-8")
    head_b = save()
    path = tmp_path / "report.md"

    def publish(text, head_sha):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head_sha,
                base="master",
                role="senior",
                report=path,
                compact=False,
            )
        )

    # Craft a v1 history containing a bypass finalization: implementation clean
    # only on head A, finalization clean on head B. Replay reads it as published.
    first = senior_v1_report(head_a, "implementation", 1, "first")
    bypass = senior_v1_report(head_b, "finalization", 2, rl.digest(first))
    for report in (first, bypass):
        for chunk in rl.parts(report):
            rows.append(
                {
                    "body": chunk,
                    "user": {"login": "tester"},
                    "created_at": "2026-12-29T10:00:00Z",
                    "updated_at": "2026-12-29T10:00:00Z",
                }
            )
    state, _ = rl.read_history(rows, "tester")
    assert state.covered.get("senior") == head_b
    # SR-013: the bypass finalization round itself revokes the implementation
    # anchor; no provenance record survives it.
    assert state.approved.get("senior") is None
    # The laundered coverage anchors nothing: a new finalization on B is refused.
    with pytest.raises(ValueError, match="implementation review or verified carry"):
        publish(senior_v1_report(head_b, "finalization", 3, rl.digest(bypass)), head_b)
    assert len(rows) == 2
    # Valid control: a fresh implementation round on B anchors the finalization.
    third = senior_v1_report(head_b, "implementation", 3, rl.digest(bypass))
    publish(third, head_b)
    publish(senior_v1_report(head_b, "finalization", 4, rl.digest(third)), head_b)
    assert len(rows) == 4


def test_finalization_anchor_cannot_be_laundered_compact(repo, monkeypatch, tmp_path):
    """SR-013: a prior bypass finalization never anchors a new one (compact route)."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head_a = save()
    (repo / "README.md").write_text("two", encoding="utf-8")
    head_b = save()
    path = tmp_path / "report.json"

    def publish(kind, head_sha):
        path.write_text(raw_report(kind), encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head_sha,
                base="master",
                role="senior",
                report=path,
                compact=True,
            )
        )

    # Craft the bypass history directly in the archive; replay stays permissive.
    state = rl.History()
    first = prep(raw_report("implementation"), state, "master", head_a)
    state.replay(first)
    bypass = prep(raw_report("finalization"), state, "master", head_b)
    state.replay(bypass)
    assert state.covered.get("senior") == head_b
    assert state.approved.get("senior") is None
    store = archive.Archive(42, "tester")
    sha1 = store.append(first, "")
    sha2 = store.append(bypass, sha1)
    for sha, report in ((sha1, first), (sha2, bypass)):
        rows.append(
            {
                "body": archive.verdict(report, sha),
                "user": {"login": "tester"},
                "created_at": "2026-12-29T10:00:00Z",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        )
    with pytest.raises(ValueError, match="implementation review or verified carry"):
        publish("finalization", head_b)
    assert len(rows) == 2
    # Valid control: implementation on B, then finalization on B.
    publish("implementation", head_b)
    publish("finalization", head_b)
    assert len(rows) == 4


def test_legacy_publish_refuses_extra_heading_preamble(repo, monkeypatch, tmp_path):
    """SR-010: an extra heading before the required ones is a local correction."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    report = senior_v1_report(head, "implementation", 1, "first").replace(
        "## Requirements coverage",
        "## Notes\n\nProgress narration.\n\n## Requirements coverage",
        1,
    )
    path = tmp_path / "report.md"
    path.write_text(report, encoding="utf-8")
    with pytest.raises(ValueError, match="exact role headings"):
        rl.execute(
            rl.argparse.Namespace(
                pr=[42],
                command="publish",
                head=head,
                base="master",
                role="senior",
                report=path,
                compact=False,
            )
        )
    assert not rows


def senior_changes_report(head_sha, round, previous, status="open", details=True, origin="first"):
    """A v1-format changes report with one P0 finding for boundary tests."""
    finding = {
        "id": "SR-001",
        "severity": "P0",
        "status": status,
        "origin": origin,
        "evidence": "Observed drift in the fixture",
        "learning": "Pin with a regression test",
    }
    if details:
        finding.update(
            impact="Placed items drift from their planned position",
            action="Pin the pivot with a rotation regression test",
        )
    return senior_v1_report(
        head_sha, "implementation", round, previous, findings=[finding], verdict="changes"
    )


def test_legacy_publish_refuses_open_findings_without_impact_action(
    repo, monkeypatch, tmp_path
):
    """SR-004: every open status needs specific impact/action before any write."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"

    def publish(text):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=False,
            )
        )

    published = publish(senior_changes_report(head, 1, "first"))
    assert len(rows) == 1
    previous = published["published"]
    for status in ("open", "partial", "reintroduced"):
        with pytest.raises(ValueError, match="impact|action"):
            publish(senior_changes_report(head, 2, previous, status=status, details=False))
        assert len(rows) == 1
    # Valid control: the same round with specific impact and action publishes.
    publish(senior_changes_report(head, 2, previous, status="partial", details=True))
    assert len(rows) == 2


def test_finalization_refused_after_same_head_changes_round_legacy(
    repo, monkeypatch, tmp_path
):
    """SR-013: a changes round on the approved head revokes the anchor (legacy)."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"

    def publish(text):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=False,
            )
        )

    published = publish(senior_v1_report(head, "implementation", 1, "first"))
    published = publish(
        senior_changes_report(head, 2, published["published"], origin="fix")
    )
    resolved = {
        "id": "SR-001",
        "severity": "P0",
        "status": "resolved",
        "origin": "fix",
        "evidence": "Fixed and verified in the fixture",
        "learning": "Pinned with a regression test",
    }
    fin = senior_v1_report(head, "finalization", 3, published["published"], findings=[resolved])
    with pytest.raises(ValueError, match="clean review"):
        publish(fin)
    assert len(rows) == 2


def test_finalization_refused_after_same_head_changes_round_compact(
    repo, monkeypatch, tmp_path
):
    """SR-013: a changes round on the approved head revokes the anchor (compact)."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.json"

    def publish(payload):
        path.write_text(payload, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=True,
            )
        )

    publish(raw_report("implementation"))
    open_finding = {
        "id": "SR-001",
        "severity": "P0",
        "status": "open",
        "origin": "fix",
        "evidence": "Observed drift in the fixture",
        "learning": "Pin with a regression test",
        "impact": "Placed items drift from their planned position",
        "action": "Pin the pivot with a rotation regression test",
    }
    publish(raw_report("implementation", verdict="changes", findings=[open_finding]))
    resolved = dict(open_finding, status="resolved")
    with pytest.raises(ValueError, match="clean review"):
        publish(raw_report("finalization", findings=[resolved]))
    assert len(rows) == 2
    assert len(archive.Archive(42, "tester").load()) == 2


def test_fenced_structure_refused_on_publication_routes(repo, monkeypatch, tmp_path):
    """SR-010: fenced headings are refused on the legacy and compact routes."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"
    valid = senior_v1_report(head, "implementation", 1, "first")
    body_text, data = history.unpack(valid)
    fenced = body_text.replace(
        "## Requirements coverage", "```\n## Requirements coverage\n```", 1
    )
    fenced += history.MARK + "```json\n" + json.dumps(data) + "\n```"

    def publish(text, compact):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=compact,
            )
        )

    with pytest.raises(ValueError, match="missing Requirements coverage"):
        publish(fenced, compact=False)
    with pytest.raises(ValueError, match="exact role headings"):
        publish(fenced, compact=True)
    assert rows == []
    assert archive.Archive(42, "tester").load() == []


def test_preflight_refuses_decision_without_provenance_before_write(
    repo, monkeypatch, tmp_path
):
    """SR-015: missing decision provenance is refused before any write."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "decision.json"
    out = tmp_path / "out.md"
    payload = {
        "sections": {"Lesson decision": "Applied the exact check"},
        "kind": "decision",
        "proposal": "senior/1/tests/sensitivity.md",
        "decision": "accepted",
        "model": "fixture-model",
        "harness": "fixture-harness",
        "scope": "Lesson-only delta",
        "result": "accepted",
        "evidence": "Applied the exact check",
    }
    for missing in ("model", "harness", "scope", "result", "evidence"):
        broken = {k: v for k, v in payload.items() if k != missing}
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ValueError, match=missing):
            rl.execute(
                rl.argparse.Namespace(
                    pr=[42], command="preflight", head=head, base="master",
                    role="senior", report=path, output=out,
                )
            )
        assert rows == []
        assert not out.exists()
        assert archive.Archive(42, "tester").load() == []


def test_legacy_route_refuses_multiword_generic_impact_action(repo, monkeypatch, tmp_path):
    """SR-004: multiword complaint-vocabulary placeholders are refused on the
    legacy route for every open status, with specific valid controls."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"

    def publish(text):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=False,
            )
        )

    def changes(status, impact, action, round, previous):
        finding = {
            "id": "SR-001",
            "severity": "P0",
            "status": status,
            "origin": "first",
            "evidence": "Observed drift in the fixture",
            "learning": "Pin with a regression test",
            "impact": impact,
            "action": action,
        }
        return senior_v1_report(
            head, "implementation", round, previous, findings=[finding], verdict="changes"
        )

    good_impact = "Placed items drift from their planned position"
    good_action = "Pin the pivot with a rotation regression test"
    previous = publish(changes("open", good_impact, good_action, 1, "first"))["published"]
    for status in ("open", "partial", "reintroduced"):
        for bad in ("this is a major issue", "fix the bug as soon as possible"):
            with pytest.raises(ValueError, match="generic"):
                publish(changes(status, bad, good_action, 2, previous))
            with pytest.raises(ValueError, match="generic"):
                publish(changes(status, good_impact, bad, 2, previous))
        assert len(rows) == 1
    # Valid controls: specific impact and action publish for every open status.
    round = 2
    for status in ("open", "partial", "reintroduced"):
        previous = publish(changes(status, good_impact, good_action, round, previous))[
            "published"
        ]
        round += 1
    assert len(rows) == 4


def test_compact_route_refuses_multiword_generic_impact_action(repo, monkeypatch, tmp_path):
    """SR-004: the compact route refuses the same placeholders before any write."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.json"

    def finding(status, impact, action):
        return {
            "id": "SR-001",
            "severity": "P0",
            "status": status,
            "origin": "first",
            "evidence": "Observed drift in the fixture",
            "learning": "Pin with a regression test",
            "impact": impact,
            "action": action,
        }

    def publish(findings):
        path.write_text(
            raw_report("implementation", verdict="changes", findings=findings),
            encoding="utf-8",
        )
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head, base="master",
                role="senior", report=path, compact=True,
            )
        )

    good_impact = "Placed items drift from their planned position"
    good_action = "Pin the pivot with a rotation regression test"
    for status in ("open", "partial", "reintroduced"):
        for bad in ("this is a major issue", "fix the bug as soon as possible"):
            with pytest.raises(ValueError, match="generic"):
                publish([finding(status, bad, good_action)])
            with pytest.raises(ValueError, match="generic"):
                publish([finding(status, good_impact, bad)])
    assert not rows
    assert archive.Archive(42, "tester").load() == []
    # Valid control: a specific round-1 open finding publishes.
    publish([finding("open", good_impact, good_action)])
    assert len(rows) == 1


def test_compact_publish_refuses_r1_preflighted_report_under_r2(repo, monkeypatch, tmp_path):
    """SR-011: a report preflighted under requirements R1 cannot be published
    under R2; the unchanged-requirements retry stays byte-identical."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    r1, r2 = "1" * 64, "2" * 64
    monkeypatch.setattr(rl, "requirements_digest", lambda _number: r1)
    raw = tmp_path / "raw.json"
    raw.write_text(raw_report("implementation"), encoding="utf-8")
    out = tmp_path / "canonical.md"

    def run(command, report):
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command=command, head=head, base="master", role="senior",
                report=report, output=out, compact=True,
            )
        )

    run("preflight", raw)
    canonical = out.read_text(encoding="utf-8")
    assert history.unpack(canonical)[1]["requirements"] == r1
    # Changed requirements: republication of the R1-preflighted report is refused.
    monkeypatch.setattr(rl, "requirements_digest", lambda _number: r2)
    with pytest.raises(ValueError, match="stale prepared requirements"):
        run("publish", out)
    assert not rows
    assert archive.Archive(42, "tester").load() == []
    # Valid control: unchanged requirements publish the exact preflighted report.
    monkeypatch.setattr(rl, "requirements_digest", lambda _number: r1)
    run("publish", out)
    assert len(rows) == 1
    archived_rows = archive.Archive(42, "tester").load()
    assert len(archived_rows) == 1 and archived_rows[0][1] == canonical


def test_legacy_route_binds_event_base_for_non_assessment_kinds(repo, monkeypatch, tmp_path):
    """SR-014: the legacy route validates the event's resolved base for every
    event kind, never the author's CLI base string."""
    rows = []
    github_fake(rows, monkeypatch)
    (repo / "README.md").write_text("one", encoding="utf-8")
    head = save()
    path = tmp_path / "report.md"

    def design_report(base_value, head_value):
        data = {
            "version": 1,
            "kind": "design",
            "round": 1,
            "head": head_value,
            "base": base_value,
            "previous": "first",
            "role": "senior",
            "requirements": "0" * 64,
            "model": "fixture",
            "harness": "pytest",
            "reason": "Review design before coding",
            "scope": "Fixture design only",
            "result": "designed",
        }
        return "Design note\n" + history.MARK + "```json\n" + json.dumps(data) + "\n```"

    def publish(text, head_value, base_arg):
        path.write_text(text, encoding="utf-8")
        return rl.execute(
            rl.argparse.Namespace(
                pr=[42], command="publish", head=head_value, base=base_arg,
                role="senior", report=path, compact=False,
            )
        )

    master_sha = lessons.commit("master")
    # Format negative: a non-SHA event base is refused before any write.
    with pytest.raises(ValueError, match="full-SHA base"):
        publish(design_report("master", head), head, "master")
    assert not rows
    # Advance canonical master from a second clone and merge it into the work
    # branch, so the CLI base is current while a stale event base must fail.
    url = lessons.git("remote", "get-url", "origin").strip()
    other = tmp_path / "other"
    lessons.git("clone", url, str(other))
    lessons.git("-C", str(other), "config", "user.name", "Test")
    lessons.git("-C", str(other), "config", "user.email", "tests@example.invalid")
    (other / "master-only.txt").write_text("moved", encoding="utf-8")
    lessons.git("-C", str(other), "add", "-A")
    lessons.git("-C", str(other), "commit", "-m", "master advanced")
    lessons.git("-C", str(other), "push", "origin", "master")
    lessons.git("fetch", "origin")
    new_master = lessons.commit("origin/master")
    lessons.git("merge", "origin/master", "-m", "merge master")
    head = lessons.commit("HEAD")
    # Stale event base with a current CLI base: refused. The old CLI-base guard
    # would have passed this exact publication.
    with pytest.raises(ValueError, match="fetch current master"):
        publish(design_report(master_sha, head), head, "origin/master")
    assert not rows
    # Valid control: the event carries the current canonical master as base.
    publish(design_report(new_master, head), head, "origin/master")
    assert len(rows) == 1
