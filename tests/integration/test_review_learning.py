"""Exercise the CLI in a real disposable repository. All GitHub traffic is in memory."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import review_history as history
from scripts import review_learning as rl
from scripts import review_lessons as lessons

pytestmark = pytest.mark.guard


@pytest.fixture
def repo(tmp_path, monkeypatch):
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
    for module in (rl, lessons):
        monkeypatch.setattr(module, "ROOT", target)
    lessons.git("init", "-b", "master")
    lessons.git("config", "user.name", "Test")
    lessons.git("config", "user.email", "tests@example.invalid")
    lessons.git("config", "commit.gpgsign", "false")
    (target / "canvas").mkdir()
    (target / "canvas/a.py").write_text("before", encoding="utf-8")
    save()
    lessons.git("checkout", "-b", "work")
    return target


def save():
    lessons.git("add", "-A")
    lessons.git("commit", "-m", "fixture")
    return lessons.commit("HEAD")


def test_multi_round_cli(repo, monkeypatch, capsys):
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
            rows.append({**json.loads(stdin), "user": {"login": "tester"}})
            return {}
        return [rows]

    monkeypatch.setattr(rl, "gh", fake)

    def cli(*args, error=None):
        monkeypatch.setattr(sys, "argv", ["review_learning.py", *args])
        status = rl.main()
        out = capsys.readouterr()
        if error:
            assert status and error in out.err, out
            return {}
        assert status == 0, out
        return json.loads(out.out)

    (repo / "canvas/a.py").rename(repo / "renamed.py")
    assert cli("suggest", "--base", "master", "--role", "author")["suggested"] == ["pivot"]
    head = save()
    prev = "first"
    path = repo.parent / "report.md"

    def publish(data, body="Verified proposal"):
        nonlocal prev
        report = (
            body
            + history.MARK
            + "```json\n"
            + json.dumps(dict(data, version=1, previous=prev, head=head, role="senior"))
            + "\n```"
        )
        path.write_text(report, encoding="utf-8")
        args = ["--role", "senior", "--base", "master", "--head", head, "--report", str(path)]
        if "verdict" in data:
            assert cli("validate-round", *args)["valid"]
        prev = cli("publish", "--pr", "42", *args)["published"]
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
    publish({"kind": "design", "reason": "Review design before coding"})
    publish({"kind": "invalid", "reason": "Missing skill evidence"})
    issue = {
        "id": "SR-001",
        "severity": "P1",
        "status": "open",
        "origin": "first",
        "evidence": "Shift after rotation",
        "learning": "Expand existing probe",
    }
    review(1, [issue], [], "changes")
    (repo / "renamed.py").write_text("fixed", encoding="utf-8")
    head = save()
    file = "geometry/pivot.md"
    paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    original = (repo / paths[0]).read_text(encoding="utf-8")
    amendment = original + "\nRepeat with a translated parent.\n"
    proposal = {
        "file": file,
        "action": "improve",
        "reason": "Cover rotated parents",
        "text": amendment,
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
            "evidence": "Only accepted lesson copies changed",
        }
    )
    args = ["verify-pr", "--pr", "42", "--base", "master", "--head", head]
    cli(*args, "--preliminary", error="not successful")
    check.update(status="COMPLETED", conclusion="SUCCESS")
    assert cli(*args, "--preliminary")["verified_head"] == head
    cli(*args, error="finalization missing")
    review(3, [issue], [], "clean", "finalization")
    assert cli(*args)["final"]
    assert cli("summary", "--pr", "42", "42")["aggregate"]["senior.implementation"] == 2
    (repo / "unreviewed").write_text("new", encoding="utf-8")
    head = save()
    cli(*args, error="head changed")
    cli(*args[:-1], head, error="stale")
    rows.pop(1)
    cli("summary", "--pr", "42", error="out-of-order")


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("docs/usage.md", True),
        ("docs/3d.md", False),
        ("src/height.py", False),
        ("scripts/check.py", False),
    ],
)
def test_visual_exception(repo, path, allowed):
    base = lessons.commit("HEAD")
    (repo / path).parent.mkdir(exist_ok=True)
    (repo / path).write_text("changed", encoding="utf-8")
    head = save()
    state = rl.History(covered={"3d": base}, last={"3d": {"head": base}})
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


def test_lesson_exception_rejects_mixed_and_mismatched(repo):
    base = lessons.commit("HEAD")
    file = "geometry/pivot.md"
    paths = [f"{t}/{lessons.REFS}/{file}" for t in lessons.TREES]
    for path in paths:
        (repo / path).write_text("changed", encoding="utf-8")
    state = rl.History(covered={"senior": base}, last={"senior": {"head": base}})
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


def test_invalid_catalogue(repo):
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
