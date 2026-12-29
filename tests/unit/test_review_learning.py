"""Protocol and evidence checks independent of GitHub."""

import copy
import json
from pathlib import Path

import pytest
from scripts import review_history as history
from scripts import review_learning as rl
from scripts import review_lessons as lessons

pytestmark = pytest.mark.guard


def test_current_catalogue_and_prompts():
    root = Path(__file__).resolve().parents[2]
    version, index = rl.catalogue(None)
    assert len(version) == 64
    assert {"pivot", "signals", "sensitivity", "silhouette", "spread"} <= index.keys()
    for role in ("senior-reviewer", "ogp-3d-reviewer", "ogp-3d-creator"):
        for folder, ext in ((".claude", "md"), (".codex", "toml")):
            text = (root / folder / "agents" / f"{role}.{ext}").read_text(encoding="utf-8")
            assert "ogp-review-learning" in text
    for name in ("deliver-package", "finalize-us", "ogp-change-control"):
        assert "ogp-review-learning" in (root / ".agents/skills" / name / "SKILL.md").read_text(
            encoding="utf-8"
        )


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("tests/a.py", "tests/**/*.py", True),
        ("tests/a/b.py", "tests/*.py", False),
        ("a/b/c.py", "**/c.py", True),
        ("test.py", "**/test.py", True),
        ("docs/p.md", "docs/**", True),
        ("docs/p.md", "docs/*.py", False),
    ],
)
def test_pattern(path, pattern, expected):
    assert lessons.matches(path, pattern) is expected


def encode(data, body="Full report"):
    return body + history.MARK + "```json\n" + json.dumps(data) + "\n```"


def comments(report):
    return [{"body": chunk, "user": {"login": "author"}} for chunk in rl.parts(report)]


@pytest.fixture
def verdict(monkeypatch):
    metadata = {
        "base": "a",
        "head": "b",
        "catalogue": "v",
        "role": "senior",
        "suggested": ["pivot"],
    }
    monkeypatch.setattr(
        history, "selection", lambda *_: dict(**metadata, index={"pivot": {}}, paths=[])
    )
    return dict(
        **metadata,
        version=1,
        kind="implementation",
        round=1,
        visual=False,
        scope="Resize through species editor",
        previous="first",
        model="model",
        harness="local",
        skill="ogp-review-learning",
        index_checked=True,
        verdict="clean",
        coverage=[{"id": "pivot", "status": "applied", "evidence": "test_resize kept pivot fixed"}],
        proposals=[],
        findings=[],
    )


def body(role="senior", result="clean"):
    return (
        "\n".join(
            f"## {h}\nIndependent inspection.\nSources read:\n| Source | Requirement |"
            for h in history.HEADINGS[role]
        )
        + f"\nReview result: {result}"
    )


def test_evidence_and_structure(verdict):
    def validate(data):
        return rl.validate_round(encode(data, body()), "a", "b", "senior")

    assert validate(verdict) == verdict
    for key in verdict:
        incomplete = verdict.copy()
        del incomplete[key]
        with pytest.raises((ValueError, KeyError)):
            validate(incomplete)
    for field, value in [
        ("role", "3d"),
        ("head", "stale"),
        ("skill", "skipped"),
        ("index_checked", False),
        ("coverage", []),
        ("suggested", []),
        ("coverage", verdict["coverage"] * 2),
        ("catalogue", "wrong"),
    ]:
        with pytest.raises(ValueError):
            validate({**verdict, field: value})
    for key, value in [
        ("status", "unable"),
        ("id", "unknown"),
        ("evidence", "passed without evidence"),
    ]:
        draft = copy.deepcopy(verdict)
        draft["coverage"][0][key] = value
        with pytest.raises(ValueError):
            validate(draft)
    for text in [
        body() + "\n### P1\nblocker",
        body().replace("## Overall verdict", ""),
        body().replace("result: clean", "result: changes"),
        "REQUIREMENTS NOT READ\n" + body(),
    ]:
        with pytest.raises(ValueError):
            rl.validate_round(encode(verdict, text), "a", "b", "senior")


def test_multipart_and_retry(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda sha: sha)
    monkeypatch.setattr(rl, "LIMIT", 200)
    report = encode(verdict, body())
    rows = comments(report)
    assert len(rows) > 2
    state, seen = rl.read_history(rows, "author")
    assert state.covered == {"senior": "b"} and len(seen) == 1
    assert not rl.read_history(rows, "someone else")[1]
    for broken in (
        rows[1:],
        rows[:-1],
        list(reversed(rows)),
        rows + rows,
        [{**rows[0], "body": rows[0]["body"].replace("##", "XX")}, *rows[1:]],
    ):
        with pytest.raises(ValueError):
            rl.read_history(broken, "author")
    posted = rows[:1]
    monkeypatch.setattr(rl, "view", lambda _: {"headRefOid": "b"})
    monkeypatch.setattr(rl, "comments", lambda _: posted)

    def fake(*args, stdin=None):
        if stdin is None:
            return {"login": "author"}
        posted.append({**json.loads(stdin), "user": {"login": "author"}})

    monkeypatch.setattr(rl, "gh", fake)
    for _ in range(2):
        rl.publish(1, "author", "b", report, posted)
        assert posted == rows


def test_round_metrics_and_lineage(monkeypatch, verdict):
    monkeypatch.setattr(history, "selection", lambda *_: {"paths": []})
    state = rl.History()

    def finding(key, origin="first", status="open", **extra):
        return dict(
            id=key,
            severity="P1",
            status=status,
            origin=origin,
            evidence="Checked fixture",
            learning="Check rotation",
            **extra,
        )

    a = finding("SR-001")
    b = finding("SR-002")
    state.record({**verdict, "findings": [a, b], "verdict": "changes"})
    second = {**verdict, "round": 2, "head": "c", "verdict": "changes"}
    with pytest.raises(ValueError, match="prior"):
        state.record(second)
    first_two = [dict(a, status="partial"), dict(b, status="refuted")]
    with pytest.raises(ValueError, match="earlier"):
        state.record({**second, "findings": [*first_two, finding("SR-003", "missed", earlier="x")]})
    state = rl.History()
    state.record({**verdict, "findings": [a, b], "verdict": "changes"})
    findings = [
        *first_two,
        finding("SR-003", "missed", earlier="b", probe="resize rotated object"),
        finding("SR-004", "fix"),
        finding("SR-005", "unknown"),
        finding("SR-006", "scope"),
        finding("SR-007", "new-evidence"),
    ]
    state.record({**second, "findings": findings})
    third = [dict(f, status="resolved") if f["status"] != "refuted" else f for f in findings]
    state.record({**verdict, "round": 3, "head": "d", "findings": third})
    state.record(
        {
            **second,
            "round": 4,
            "head": "e",
            "kind": "finalization",
            "findings": [
                dict(third[0], status="reintroduced"),
                *third[1:],
                finding("SR-008", "manual"),
                finding("SR-009", "missed", earlier="d", probe="second probe"),
            ],
        }
    )
    stats = rl.statistics(state.metrics())
    assert stats["senior.P0/P1.rate"] == 0.5
    assert stats["senior.P0/P1.excluded"] == 7
    assert stats["senior.P2.rate"] is None
    assert stats["senior.implementation"] == 3 and stats["senior.finalization"] == 1
    for label in ("manual", "fix", "partial", "reintroduced", "refuted", "unknown"):
        assert stats[f"senior.{label}"] == 1
    assert not state.covered


def test_3d_must_precede_senior(monkeypatch, verdict):
    monkeypatch.setattr(history, "selection", lambda *_: {"paths": ["src/app/core/phenology.py"]})
    state = rl.History()
    with pytest.raises(ValueError, match="3D"):
        state.record(verdict)
    state.record({**verdict, "role": "3d"})
    state.record(verdict)
    state.verify("b", "a", final=False)
    with pytest.raises(ValueError, match="finalization"):
        state.verify("b", "a", final=True)
    state.record({**verdict, "round": 2, "kind": "finalization"})
    state.verify("b", "a", final=True)
    with pytest.raises(ValueError, match="stale"):
        state.verify("c", "a", final=True)


def test_pagination_and_changed_head(monkeypatch):
    pages = [[{"body": "a"}] * 100, [{"body": "last"}]]
    monkeypatch.setattr(rl, "gh", lambda *_args: pages)
    assert rl.comments(12)[100]["body"] == "last"
    monkeypatch.setattr(rl, "commit", lambda x: x)
    monkeypatch.setattr(rl, "comments", lambda _: [])
    monkeypatch.setattr(rl, "verify", lambda *_args, **_kwargs: None)
    responses = iter(["b", "c"])
    monkeypatch.setattr(
        rl, "view", lambda _n: {"headRefOid": next(responses), "author": {"login": "user"}}
    )
    with pytest.raises(ValueError, match="moved"):
        rl.execute(
            rl.argparse.Namespace(
                pr=[1], command="verify-pr", head="b", base="a", preliminary=False
            )
        )


def test_visual_review_needs_its_own_measurements(monkeypatch, verdict):
    verdict.update(
        role="3d",
        visual=True,
        suggested=["silhouette"],
        coverage=[
            {"id": "silhouette", "status": "applied", "evidence": "pine.png shows a bare tip"}
        ],
    )
    monkeypatch.setattr(history, "selection", lambda *_: {**verdict, "index": {"silhouette": {}}})
    with pytest.raises(ValueError, match="measurements"):
        rl.validate_round(encode(verdict, body("3d")), "a", "b", "3d")
    report = body("3d") + "\n| Gate | Measured | Pass |\n| Shot | Preset | One-line read |"
    assert rl.validate_round(encode(verdict, report), "a", "b", "3d")["visual"]


def test_invalid_attempt_revokes_old_pass(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda sha: sha)
    state = rl.History()
    state.replay(encode(verdict, body()))
    state.replay(
        encode(
            {
                "version": 1,
                "role": "senior",
                "kind": "invalid",
                "head": "b",
                "previous": state.previous,
                "reason": "Missing skill application",
            }
        )
    )
    assert state.counts["senior.invalid"] == 1
    with pytest.raises(ValueError, match="missing"):
        state.verify("b", "a", final=False)
