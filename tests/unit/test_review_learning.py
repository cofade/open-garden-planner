"""Protocol and evidence checks independent of GitHub."""

import copy
import io
import json
import subprocess
from pathlib import Path

import pytest
from scripts import review_archive as archive
from scripts import review_history as history
from scripts import review_learning as rl
from scripts import review_lessons as lessons

pytestmark = pytest.mark.guard


def test_current_catalogue_and_prompts():
    root = Path(__file__).resolve().parents[2]
    version, index = rl.catalogue(None)
    assert len(version) == 64
    assert {"pivot", "signals", "sensitivity", "silhouette", "spread", "boundary"} <= index.keys()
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
    return [
        {
            "body": chunk,
            "user": {"login": "author"},
            "created_at": "2026-12-29T10:00:00Z",
            "updated_at": "2026-12-29T10:00:00Z",
        }
        for chunk in rl.parts(report)
    ]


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


BINDINGS = {
    "repository": "cofade/open-garden-planner",
    "pr": 42,
    "requirements": "0" * 64,
    "base": "a",
    "catalogue": "v",
    "round": 1,
}


def prep(raw, state, base="a", head="b", role="senior"):
    return archive.prepare(raw, state, base, head, role, bindings=BINDINGS)


def test_evidence_and_structure(verdict):
    def validate(data, text=None):
        return rl.validate_round(
            encode(data, text or body(result=data.get("verdict", "clean"))), "a", "b", "senior"
        )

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
        ("verdict", "changes"),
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
        body() + "\nOverall: needs significant rework before merge.",
        body() + "\nAPPROVE WITH CHANGES",
        body() + "\nMergeable with changes.",
    ]:
        with pytest.raises(ValueError):
            rl.validate_round(encode(verdict, text), "a", "b", "senior")

    # SR-004: standalone validate_round enforces finding origin, round-1 rules, and missed fields.
    base_finding = {
        "id": "SR-001",
        "severity": "P1",
        "status": "open",
        "origin": "first",
        "evidence": "Verified with probe",
        "learning": "Pin with regression test",
    }
    changes_body = body(result="changes") + "\n### P1\nSR-001 defect"
    for bad_finding, round_num in [
        ({k: v for k, v in base_finding.items() if k != "origin"}, 1),
        ({**base_finding, "origin": "bogus-origin"}, 1),
        ({**base_finding, "origin": "missed"}, 1),
        ({**base_finding, "origin": "manual"}, 1),
        ({**base_finding, "status": "resolved"}, 1),
        ({**base_finding, "origin": "missed"}, 2),
        ({**base_finding, "origin": "missed", "earlier": "b"}, 2),
    ]:
        with pytest.raises(ValueError):
            rl.validate_round(
                encode(
                    {
                        **verdict,
                        "round": round_num,
                        "verdict": "changes",
                        "findings": [bad_finding],
                    },
                    changes_body,
                ),
                "a",
                "b",
                "senior",
            )


def test_multipart_and_retry(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda sha: sha)
    monkeypatch.setattr(rl, "LIMIT", 200)
    report = encode(verdict, body())
    rows = comments(report)
    assert len(rows) > 2
    state, seen = rl.read_history(rows, "author")
    assert state.covered == {"senior": "b"} and len(seen) == 1
    assert not rl.read_history(rows, "someone else")[1]
    edited_row = {**rows[0], "updated_at": "2026-12-29T10:05:00Z"}
    for broken in (
        rows[1:],
        rows[:-1],
        list(reversed(rows)),
        rows + rows,
        [{**rows[0], "body": rows[0]["body"].replace("##", "XX")}, *rows[1:]],
        [edited_row, *rows[1:]],
    ):
        with pytest.raises(ValueError):
            rl.read_history(broken, "author")
    posted = rows[:1]
    monkeypatch.setattr(rl, "view", lambda _: {"headRefOid": "b"})
    monkeypatch.setattr(rl, "comments", lambda _: posted)

    def fake(*args, stdin=None):
        if stdin is None:
            return {"login": "author"}
        posted.append(
            {
                **json.loads(stdin),
                "user": {"login": "author"},
                "created_at": "2026-12-29T10:00:00Z",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        )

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
    sup = finding("SR-010")
    state.record({**verdict, "findings": [a, b, sup], "verdict": "changes"})
    second = {**verdict, "round": 2, "head": "c", "verdict": "changes"}
    with pytest.raises(ValueError, match="prior"):
        state.record(second)
    first_three = [
        dict(a, status="partial"),
        dict(b, status="refuted"),
        dict(sup, status="superseded"),
    ]
    with pytest.raises(ValueError, match="earlier"):
        state.record(
            {**second, "findings": [*first_three, finding("SR-003", "missed", earlier="x")]}
        )
    state = rl.History()
    state.record({**verdict, "findings": [a, b, sup], "verdict": "changes"})
    findings = [
        *first_three,
        finding("SR-003", "missed", earlier="b", probe="resize rotated object"),
        finding("SR-004", "fix"),
        finding("SR-005", "unknown"),
        finding("SR-006", "scope"),
        finding("SR-007", "new-evidence"),
    ]
    state.record({**second, "findings": findings})
    third = [
        dict(f, status="resolved") if f["status"] not in {"refuted", "superseded"} else f
        for f in findings
    ]
    state.record({**verdict, "round": 3, "head": "d", "findings": third})
    # SR-013: a finalization may only confirm the head that carries the clean
    # implementation round; a changed head without one is refused (see the
    # dedicated refusal test). Here the finalization re-review on the same head
    # finds a reintroduced defect, so the verdict is changes.
    state.record(
        {
            **second,
            "round": 4,
            "head": "d",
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
    assert stats["senior.P0/P1.excluded"] == 8
    assert stats["senior.superseded"] == 1
    assert stats["senior.P2.rate"] is None
    assert stats["senior.implementation"] == 3 and stats["senior.finalization"] == 1
    for label in ("manual", "fix", "partial", "reintroduced", "refuted", "superseded", "unknown"):
        assert stats[f"senior.{label}"] == 1
    assert not state.covered


def test_manual_finding_resolved_on_clean_rereview(monkeypatch, verdict):
    """SR-001: owner-discovered defect fixed before round 2 enters resolved on clean round 2."""
    monkeypatch.setattr(history, "selection", lambda *_: {"paths": []})
    state = rl.History()
    state.record(verdict)
    assert state.covered == {"senior": "b"}
    manual = {
        "id": "SR-001",
        "severity": "P0",
        "status": "resolved",
        "origin": "manual",
        "evidence": "Owner reproduced on build; fixed in commit c and pinned by test_manual_fix",
        "learning": "Add deterministic regression test for manual escape",
    }
    state.record({**verdict, "round": 2, "head": "c", "findings": [manual], "verdict": "clean"})
    assert state.covered == {"senior": "c"}
    stats = rl.statistics(state.metrics())
    assert stats["senior.manual"] == 1
    assert stats["senior.P0/P1.excluded"] == 1
    assert stats["senior.P0/P1.rate"] is None


def test_needs_visual_covers_indirect_3d_modules_and_assets():
    """SR-003: real 3D-consumed modules, assets, render scripts, and 3D skills trigger visual."""
    visual_paths = [
        "src/open_garden_planner/core/growth_model.py",
        "src/open_garden_planner/core/object_height.py",
        "src/open_garden_planner/core/plant_height_estimate.py",
        "src/open_garden_planner/core/roof_style.py",
        "src/open_garden_planner/core/surroundings.py",
        "src/open_garden_planner/core/building_lights.py",
        "src/open_garden_planner/core/fill_patterns.py",
        "src/open_garden_planner/core/shadow_geometry.py",
        "src/open_garden_planner/core/sim_clock.py",
        "src/open_garden_planner/core/camera_path.py",
        "src/open_garden_planner/resources/textures/grass.png",
        "src/open_garden_planner/resources/examples/demo.ogp",
        "scripts/render_plant_forge_shots.py",
        "scripts/run_render_tier.py",
        ".claude/skills/ogp-lush-cinematic/SKILL.md",
        ".agents/skills/ogp-3d-renderer/SKILL.md",
    ]
    for path in visual_paths:
        assert history.needs_visual([path]), f"expected needs_visual({path!r}) to be True"
    assert not history.needs_visual(
        ["docs/05-building-block-view/README.md", "scripts/review_learning.py"]
    )


def test_3d_must_precede_senior(monkeypatch, verdict):
    monkeypatch.setattr(history, "selection", lambda *_: {"paths": ["src/app/core/phenology.py"]})
    state = rl.History()
    with pytest.raises(ValueError, match="3D"):
        state.record(verdict)
    clean = {**verdict, "requirements": "r" * 64}
    state.record({**clean, "role": "3d"})
    state.record(clean)
    state.verify("b", "a", final=False, requirements="r" * 64)
    with pytest.raises(ValueError, match="finalization"):
        state.verify("b", "a", final=True, requirements="r" * 64)
    state.record({**clean, "round": 2, "kind": "finalization"})
    state.verify("b", "a", final=True, requirements="r" * 64)
    with pytest.raises(ValueError, match="stale"):
        state.verify("c", "a", final=True, requirements="r" * 64)
    # SR-011: changed requirements refuse readiness on the same head.
    with pytest.raises(ValueError, match="requirements"):
        state.verify("b", "a", final=True, requirements="s" * 64)


def test_pagination_rest_fallback_and_legacy_summary(monkeypatch):
    monkeypatch.setattr(rl, "requirements_digest", lambda _n: "0" * 64)
    pages = [[{"body": "a"}] * 100, [{"body": "last"}]]
    monkeypatch.setattr(rl, "gh", lambda *_args: pages)
    assert rl.comments(12)[100]["body"] == "last"

    # SR-007: anonymous REST pagination fallback and fail-closed on retrieval error.
    monkeypatch.setattr(
        rl, "comments", lambda _n: (_ for _ in ()).throw(subprocess.SubprocessError("no gh"))
    )
    rest_pages = iter([json.dumps([{"body": "x"}] * 100), json.dumps([{"body": "end"}])])

    class FakeResp:
        def __init__(self, payload: str) -> None:
            self._buf = io.StringIO(payload)

        def __enter__(self):
            return self._buf

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(rl.urllib.request, "urlopen", lambda *_a, **_k: FakeResp(next(rest_pages)))
    fetched = rl.history_text(12)
    assert len(fetched) == 101 and fetched[-1]["body"] == "end"

    monkeypatch.setattr(
        rl.urllib.request, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline"))
    )
    with pytest.raises(OSError, match="offline"):
        rl.history_text(12)

    # SR-007: legacy PR exclusion in summary.
    monkeypatch.setattr(
        rl,
        "comments",
        lambda _n: [{"body": "Legacy manual comment", "user": {"login": "user"}}],
    )
    monkeypatch.setattr(rl, "view", lambda _n: {"headRefOid": "b", "author": {"login": "user"}})
    monkeypatch.setattr(archive.Archive, "load", lambda _self: [])
    summary = rl.execute(rl.argparse.Namespace(pr=[1321], command="summary"))
    assert summary["pull_requests"][1321] == {
        "excluded": "No v1 review history",
        "previous": "first",
    }
    assert summary["aggregate"]["senior.P0/P1.rate"] is None

    # Changed head check during verify-pr.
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


def test_publish_rejects_role_mismatch_on_non_round_events(monkeypatch, tmp_path):
    """SR-004: publish enforces --role == data['role'] for every event kind."""
    report = tmp_path / "design.md"
    report.write_text(
        encode(
            {
                "version": 1,
                "kind": "design",
                "previous": "first",
                "role": "3d",
                "model": "m",
                "harness": "h",
                "round": 1,
                "head": "b",
                "base": "a",
                "reason": "Design review for 3D",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(rl, "view", lambda _n: {"headRefOid": "b", "author": {"login": "u"}})
    monkeypatch.setattr(rl, "comments", lambda _n: [])
    with pytest.raises(ValueError, match="role mismatch"):
        rl.execute(
            rl.argparse.Namespace(
                command="publish",
                pr=[1],
                role="senior",
                base="a",
                head="b",
                report=report,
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


def test_invalid_attempt_revokes_old_pass_and_requires_fields(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda sha: sha)
    state = rl.History()
    state.replay(encode(verdict, body()))
    # SR-008: missing model/harness/base/round in invalid event is rejected.
    with pytest.raises(ValueError, match="missing model"):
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
    state.replay(
        encode(
            {
                "version": 1,
                "role": "senior",
                "kind": "invalid",
                "model": "model",
                "harness": "local",
                "base": "a",
                "round": 1,
                "head": "b",
                "previous": state.previous,
                "reason": "Missing skill application",
            }
        )
    )
    assert state.counts["senior.invalid"] == 1
    with pytest.raises(ValueError, match="missing"):
        state.verify("b", "a", final=False, requirements="r" * 64)


def test_compact_large_history_format_and_privacy(verdict):
    text = encode(verdict, body()).replace(history.MARK, history.MARK + "\n")
    canonical = prep(text, history.History())
    validated = history.validate_round(canonical, "a", "b", "senior")
    assert {key: validated[key] for key in verdict} == verdict
    assert validated["repository"] == BINDINGS["repository"]
    assert validated["requirements"] == BINDINGS["requirements"]
    with pytest.raises(ValueError, match="redact"):
        prep("/home/example/private\n" + text, history.History())
    verdict["findings"] = [
        {"id": f"SR-{n:03}", "status": "resolved", "evidence": "Verified regression test" * 30}
        for n in range(500)
    ]
    comment = archive.verdict(encode(verdict), "a" * 40)
    assert "500 resolved" in comment and len(comment) < 1500
    verdict.update(verdict="changes")
    verdict["findings"].append(
        {
            "id": "SR-600",
            "status": "reintroduced",
            "severity": "P0",
            "origin": "first",
            "evidence": "undo loses the ridge",
            "action": "restore ridge",
        }
    )
    comment = archive.verdict(encode(verdict), "a" * 40)
    assert "P0 SR-600" in comment and "restore ridge" in comment and "reintroduced" in comment


def test_replay_mixed_archived_history(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda ref: ref)
    legacy = encode(verdict, body())
    following = encode(
        {**verdict, "round": 2, "kind": "finalization", "previous": rl.digest(legacy)}, body()
    )
    rows = [("f" * 40, following)]
    monkeypatch.setattr(archive.Archive, "load", lambda _self: rows)
    records = [
        *comments(legacy),
        {"body": archive.verdict(following, "f" * 40), "user": {"login": "author"}},
    ]
    replay, seen, _ = rl.archived(42, "author", records)
    assert len(seen) == 2 and replay.last["senior"]["round"] == 2
    with pytest.raises(ValueError, match="legacy event"):
        rl.archived(42, "author", records + comments(legacy))
    records[-1]["user"]["login"] = "other"
    with pytest.raises(ValueError, match="unauthorized"):
        rl.archived(42, "author", records)


def test_overlapping_run_intervals(monkeypatch):
    """SR-006: intervals are per workflow; a frozen-only run never mixes into CI."""
    state = history.History(events=[{"head": "a"}, {"head": "b"}])

    def run(head, name, start, finish):
        return {
            "head_sha": head,
            "html_url": "link",
            "name": name,
            "event": "pull_request",
            "conclusion": "success",
            "status": "completed",
            "run_attempt": 1,
            "created_at": f"2026-01-01T10:00:{start:02}Z",
            "updated_at": f"2026-01-01T10:00:{finish:02}Z",
        }

    def fake(*args):
        head = "a" if "head_sha=a" in args[-1] else "b"
        runs = [run(head, "CI", 0 if head == "a" else 10, 20 if head == "a" else 30)]
        if head == "a":
            # A frozen-only first attempt must not widen the regular CI union.
            runs.append(run(head, "Frozen self-test", 0, 50))
        return [{"workflow_runs": runs}]

    monkeypatch.setattr(rl, "gh", fake)
    result = rl.ci_intervals(state)
    assert result["first_attempt_seconds_by_workflow"] == {
        "CI": 30,
        "Frozen self-test": 50,
    }
    assert result["regular_ci_union_seconds"] == 30
    assert result["frozen_selftest_union_seconds"] == 50


def test_tail_blocks_first_migration(monkeypatch, verdict):
    monkeypatch.setattr(history, "commit", lambda ref: ref)
    first = encode(verdict, body())
    last = encode(
        {**verdict, "round": 2, "kind": "finalization", "previous": rl.digest(first)}, body()
    )
    invalid = encode(
        {
            **verdict,
            "round": 3,
            "kind": "invalid",
            "reason": "False test claim",
            "previous": rl.digest(last),
        }
    )
    records = comments(first) + comments(last)
    monkeypatch.setattr(rl, "comments", lambda _: records)
    monkeypatch.setattr(rl, "view", lambda _: {"author": {"login": "author"}, "headRefOid": "b"})
    monkeypatch.setattr(archive.Archive, "load", lambda _self: [("a" * 40, invalid)])
    for name in ("summary", "verify-pr", "history", "handoff", "confirm"):
        with pytest.raises(ValueError, match="incomplete publication"):
            rl.execute(rl.argparse.Namespace(pr=[42], command=name))


def test_preflight_rejects_reordered_and_unactionable(verdict):
    bad = body().replace("## Overall verdict", "## Wrong title")
    with pytest.raises(ValueError, match="exact role headings"):
        prep(encode(verdict, bad), history.History())
    item = {"id": "SR-001", "status": "open", "severity": "P0", "origin": "first"}
    for field in ("impact", "action"):
        with pytest.raises(ValueError, match=field):
            prep(encode({**verdict, "findings": [item]}, body()), history.History())
        item[field] = "Undo loses the original geometry"
    # SR-004: generic placeholders and too-short non-statements are refused.
    for bad_text in ("it broke", "fixed it", "Undo goes wrong", "see above"):
        with pytest.raises(ValueError, match="impact|action|generic|specific"):
            prep(
                encode({**verdict, "findings": [{**item, "impact": bad_text}]}, body()),
                history.History(),
            )
    # SR-004: impact and action must be distinct and must not reuse text.
    with pytest.raises(ValueError, match="distinct|reuse"):
        prep(
            encode({**verdict, "findings": [{**item, "action": item["impact"]}]}, body()),
            history.History(),
        )
    with pytest.raises(ValueError, match="distinct|reuse"):
        prep(
            encode(
                {
                    **verdict,
                    "findings": [
                        {**item, "action": item["impact"] + " and pin a regression test for it"}
                    ],
                },
                body(),
            ),
            history.History(),
        )
    # Valid control: distinct, specific impact and action pass the boundary.
    ok = {**item, "action": "Pin the geometry with an undo regression test"}
    prep(encode({**verdict, "findings": [ok]}, body()), history.History())


def test_reintroduced_metrics_and_unavailable_times(verdict):
    state = history.History()

    def event(head, status, result):
        item = {
            "id": "SR-001",
            "severity": "P0",
            "status": status,
            "origin": "first",
            "evidence": "undo loses the ridge",
        }
        return {
            **verdict,
            "report_length": 100,
            "head": head,
            "findings": [item],
            "verdict": result,
        }

    state.events = [
        event("a", "open", "changes"),
        event("b", "resolved", "clean"),
        event("c", "reintroduced", "changes"),
        event("c", "reintroduced", "changes"),
    ]
    pr = {"headRefOid": "c"}
    result = rl.observations(state, [], pr)
    assert result["late.changed_head"] == 1 and result["dispositions"] == {"reintroduced": 1}
    assert result["owner_handoff_seconds"] is result["review_seconds"] is None
    state.events[1]["head"] = "c"
    state.events[-1].update(
        review_started="2026-01-01T10:00:00Z",
        review_finished="2026-01-01T10:00:09Z",
        handoff_at="2026-01-01T12:00:00Z",
        owner_confirmed_at="2026-01-01T12:03:00Z",
    )
    result = rl.observations(state, [], pr)
    assert result["late.same_head"] == 1 and "late.changed_head" not in result
    assert result["review_seconds"] == 9 and result["owner_handoff_seconds"] == 180


def test_wrong_push_remote(monkeypatch):
    def remote(*args):
        return "https://github.com/" + ("wrong/repo" if "--push" in args else archive.REPO)

    monkeypatch.setattr(archive, "git", remote)
    with pytest.raises(ValueError, match="canonical"):
        archive.canonical_remote("origin")


def test_workflow_inventory_and_scope_language():
    root = rl.ROOT
    docs = (
        (root / "docs/07-deployment-view/README.md")
        .read_text(encoding="utf-8")
        .split("## 7.4 CI/CD Pipeline")[1]
        .split("### CI Workflow")[0]
    )
    for path in (root / ".github/workflows").glob("*.yml"):
        assert path.name in docs
    for tree in lessons.TREES:
        folder = root / tree / "skills"
        change = (folder / "ogp-change-control/SKILL.md").read_text(encoding="utf-8")
        assert "full updated branch" not in change and "only workflows" not in change
        assert "ADR-094 scope" in (folder / "deliver-package/SKILL.md").read_text(encoding="utf-8")


def test_preflight_refuses_preamble_without_new_round(verdict):
    """SR-010: redundant preamble is a local correction, never a new review round."""
    for text in ("Progress narration\n\n" + body(), "Status update\n" + body()):
        with pytest.raises(ValueError, match="before the first"):
            rl.validate_round(encode(verdict, text), "a", "b", "senior")
        with pytest.raises(ValueError, match="before the first"):
            prep(encode(verdict, text), history.History())
    # The #1338 regression: the refused draft creates no round; the locally
    # corrected report keeps round 1 instead of forcing a fresh assessment.
    state = history.History()
    with pytest.raises(ValueError, match="before the first"):
        prep(encode(verdict, "Progress narration\n\n" + body()), state)
    assert state.rounds == {"senior": [], "3d": []}
    corrected = prep(encode(verdict, body()), state)
    assert history.validate_round(corrected, "a", "b", "senior")["round"] == 1


def test_legacy_publish_refuses_finalization_without_same_head_clean(
    monkeypatch, verdict, tmp_path
):
    """SR-013: the legacy route enforces the compact route's finalization prerequisite.

    Record/replay stays permissive so v1 history is read as published; the
    prerequisite binds at both publication boundaries.
    """
    report = tmp_path / "report.md"
    report.write_text(
        encode({**verdict, "kind": "finalization", "round": 2}, body()), encoding="utf-8"
    )
    monkeypatch.setattr(rl, "gh", lambda *_args, **_kwargs: {"login": "author"})
    state = rl.History()
    monkeypatch.setattr(rl, "read_history", lambda _records, _owner: (state, set()))
    with pytest.raises(ValueError, match="stale"):
        rl.publish(1, "author", "b", report.read_text(encoding="utf-8"), [])
    with pytest.raises(ValueError, match="senior role"):
        rl.publish(
            1,
            "author",
            "b",
            encode({**verdict, "kind": "finalization", "round": 2, "role": "3d"}, body("3d")),
            [],
        )


def test_history_full_interleaves_chronologically(monkeypatch, verdict):
    """SR-012: --full merges comments and archived assessments into one chronology."""
    monkeypatch.setattr(history, "commit", lambda ref: ref)
    first = encode(verdict, body())
    second = encode({**verdict, "round": 2, "previous": rl.digest(first)}, body())
    rows = [("a" * 40, first), ("b" * 40, second)]
    monkeypatch.setattr(archive.Archive, "load", lambda _self: rows)

    def comment(text, moment):
        return {
            "body": text,
            "user": {"login": "owner"},
            "created_at": moment,
            "updated_at": moment,
        }

    records = [
        comment("kickoff note", "2026-12-29T09:00:00Z"),
        comment(archive.verdict(first, "a" * 40), "2026-12-29T10:00:00Z"),
        comment("ordinary owner comment between rounds", "2026-12-29T11:00:00Z"),
        comment(archive.verdict(second, "b" * 40), "2026-12-29T12:00:00Z"),
    ]
    monkeypatch.setattr(rl, "comments", lambda _n: records)
    monkeypatch.setattr(rl, "view", lambda _n: {"author": {"login": "owner"}, "headRefOid": "b"})
    full = rl.execute(rl.argparse.Namespace(pr=[42], command="history", full=True))
    assert [row["kind"] for row in full["comments"]] == [
        "comment",
        "comment",
        "assessment",
        "comment",
        "comment",
        "assessment",
    ]
    assessments = [row for row in full["comments"] if row["kind"] == "assessment"]
    assert [row["sha"] for row in assessments] == ["a" * 40, "b" * 40]
    assert assessments[0]["event"]["pr"] == 42
    assert assessments[0]["body"] == first and assessments[1]["body"] == second
    brief = rl.execute(rl.argparse.Namespace(pr=[42], command="history", full=False))
    assert [row["kind"] for row in brief["comments"]] == ["comment"] * 4
    human = rl.format_human("history", full)
    assert "Assessment 3 (owner, archive aaaaaaaaaa)" in human


def test_visible_text_excludes_markup_and_link_destinations():
    """SR-006: visible sizes count rendered text, not Markdown destinations."""
    link = (
        "See [Full assessment](https://github.com/cofade/open-garden-planner"
        "/blob/abc123/assessment.md) now"
    )
    assert rl.visible_text(link) == "See Full assessment now"
    assert rl.visible_text("<!-- hidden -->\n**bold** and `code`") == "bold and code"
    assert rl.visible_text("![shot](https://example.invalid/x.png)") == "shot"


def test_human_summary_reports_ci_block():
    """SR-006: human --ci output carries the same CI evidence as the JSON."""
    info = {
        "previous": "x",
        "covered": {},
        "observations": {},
        "findings": {},
        "pending": [],
        "stats": {},
        "ci": {
            "first_attempt_seconds_by_workflow": {"CI": 30.0, "Frozen self-test": 50.0},
            "regular_ci_union_seconds": 30.0,
            "frozen_selftest_union_seconds": 50.0,
        },
    }
    text = rl.format_human("summary", {"pull_requests": {1350: info}, "aggregate": {}})
    assert "CI first-attempt seconds by workflow" in text
    assert "Frozen self-test" in text
    assert "frozen self-test union: 50.0 s" in text


def test_validate_round_extra_heading_and_replay_tolerance(verdict):
    """SR-010: extra headings are refused for new reports; replay reads history as published."""
    extra = "## Notes\n\nProgress narration.\n\n" + body()
    with pytest.raises(ValueError, match="exact role headings"):
        rl.validate_round(encode(verdict, extra), "a", "b", "senior")
    # The append-only record still reads a historical plain-prose preamble.
    historical = encode(verdict, "Progress narration\n\n" + body())
    assert rl.validate_round(historical, "a", "b", "senior", replay=True)["verdict"] == "clean"


def test_invalid_legacy_verdict_field_contributes_no_metrics(verdict):
    """SR-006: an invalid event carrying a legacy verdict field counts nothing."""
    state = history.History()
    state.events = [
        {
            **verdict,
            "kind": "invalid",
            "reason": "False test claim",
            "report_length": 100,
            "head": "a",
            "verdict": "clean",
        },
        {**verdict, "kind": "implementation", "report_length": 100, "head": "b"},
    ]
    result = rl.observations(state, [], {"headRefOid": "b"})
    assert result["senior.clean"] == 1
    assert result["senior.first_clean"] == 1
    assert result["invalid: False test claim"] == 1


def test_visible_text_renders_entities_and_reference_links():
    """SR-006: entities, reference-style and nested-destination links render visibly."""
    assert rl.visible_text("Fish &amp; Chips &lt;3") == "Fish & Chips <3"
    text = "See [the assessment][1] now\n\n[1]: https://example.invalid/very/long/destination"
    assert rl.visible_text(text) == "See the assessment now"
    nested = "Open [the report](https://example.invalid/a_(b)) today"
    assert rl.visible_text(nested) == "Open the report today"


def test_visible_totals_match_independent_rendering(verdict):
    """SR-006: machine and human visible sizes agree with independent rendering."""
    comment = archive.verdict(encode(verdict, body()), "a" * 40)
    independent = len(rl.visible_text(comment))
    assert independent < len(comment)
    state = history.History(
        events=[{**verdict, "kind": "implementation", "report_length": 100, "head": "b"}]
    )
    result = rl.observations(state, [{"body": comment}], {"headRefOid": "b"})
    assert result["visible_chars"] == independent
    assert result["raw_chars"] == len(comment)
    human = rl.format_human(
        "summary",
        {
            "pull_requests": {
                1: {
                    "previous": "x",
                    "covered": {},
                    "observations": result,
                    "findings": {},
                    "pending": [],
                    "stats": {},
                }
            },
            "aggregate": {},
        },
    )
    assert str(independent) in human


def test_visible_text_code_spans_shortcuts_and_numeric_entities():
    """SR-006: literal code spans, shortcut references and numeric entities render."""
    assert rl.visible_text("Use `#define` and `*ptr` literally") == "Use #define and *ptr literally"
    shortcut = "Read [the report] now\n\n[the report]: https://example.invalid/dest"
    assert rl.visible_text(shortcut) == "Read the report now"
    assert rl.visible_text("See [undefined] here") == "See [undefined] here"
    assert rl.visible_text("Fish &#38; Chips &#x3c;3") == "Fish & Chips <3"
    # SR-006: entities decode after markup stripping, so decoded markup
    # characters survive; code-span content stays literal and never decodes.
    assert rl.visible_text("### Heading &#35; &#42;") == "Heading # *"
    assert rl.visible_text("Use `&#35;` literally") == "Use &#35; literally"
    assert rl.visible_text("&lt;tag&gt; &amp; &#x26;") == "<tag> & &"


def _independent_visible(text):
    """Test-local independent renderer/decoder for visible-text oracles.

    Uses a different renderer preset (default with raw HTML enabled) and a
    manual per-reference decoding path instead of the production bulk
    convert_charrefs extraction; never calls rl.visible_text.
    """
    import html as independent_html
    from html.parser import HTMLParser

    from markdown_it import MarkdownIt

    class _Oracle(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.parts = []

        def handle_data(self, data):
            self.parts.append(data)

        def handle_entityref(self, name):
            self.parts.append(independent_html.unescape(f"&{name};"))

        def handle_charref(self, name):
            self.parts.append(independent_html.unescape(f"&#{name};"))

        def handle_starttag(self, tag, attrs):
            if tag == "img":
                self.parts.append(dict(attrs).get("alt") or "")

    parser = _Oracle()
    parser.feed(MarkdownIt("default", {"html": True}).render(text))
    parser.close()
    return " ".join("".join(parser.parts).split())


def test_visible_totals_match_independent_rendering_oracle(verdict):
    """SR-006: the production renderer is never its own control."""
    comment = archive.verdict(encode(verdict, body()), "a" * 40)

    def oracle(text):
        return _independent_visible(text)

    expected = len(oracle(comment))
    assert expected < len(comment)
    state = history.History(
        events=[{**verdict, "kind": "implementation", "report_length": 100, "head": "b"}]
    )
    result = rl.observations(state, [{"body": comment}], {"headRefOid": "b"})
    assert result["visible_chars"] == expected
    assert result["raw_chars"] == len(comment)

    def human_for(observations):
        return rl.format_human(
            "summary",
            {
                "pull_requests": {
                    1: {
                        "previous": "x",
                        "covered": {},
                        "observations": observations,
                        "findings": {},
                        "pending": [],
                        "stats": {},
                    }
                },
                "aggregate": {},
            },
        )

    human = human_for(result)
    assert str(expected) in human
    # SR-006: a planted wrong total demonstrably surfaces — the human output
    # reports the machine value and never silently recomputes or masks it.
    wrong = expected + 1000003
    tampered = dict(result, visible_chars=wrong)
    assert tampered["visible_chars"] != len(oracle(comment))
    tampered_human = human_for(tampered)
    assert str(wrong) in tampered_human
    assert str(wrong) not in human
    # SR-006: the counterexample family routes through the independent oracle
    # too, so production and the independent renderer/decoder must agree on
    # every raw-HTML quoting, attribute-boundary and entity variant.
    for case in (
        "<img alt='shot' src='x'>",
        '<img alt="shot" src="x">',
        "<img alt=shot src=x>",
        '<span title="1 > 0">x</span>',
        "<span title='a > b'>y</span>",
        "malformed &#abc; entity",
        "out of range &#1114112; here",
        "zero &#0; and surrogate &#55296;",
        "C# and 5 > 3 and snake_case stay",
        "**bold** and `code`",
    ):
        assert oracle(case) == rl.visible_text(case), case


def test_format_retries_unavailable_not_false_zero(verdict):
    """SR-006: missing retry history is unavailable, never a measured zero."""
    state = history.History(
        events=[
            {
                **verdict,
                "kind": "implementation",
                "report_length": 100,
                "head": "b",
                "format_retries": 2,
            },
            {**verdict, "kind": "implementation", "report_length": 100, "head": "b", "round": 2},
        ]
    )
    result = rl.observations(state, [], {"headRefOid": "b"})
    assert result["format_retries"] == 2
    assert result["format_retries_recorded"] == 1
    assert result["format_retries_unavailable"] == 1
    human = rl.format_human(
        "summary",
        {
            "pull_requests": {
                1: {
                    "previous": "x",
                    "covered": {},
                    "observations": result,
                    "findings": {},
                    "pending": [],
                    "stats": {},
                }
            },
            "aggregate": {},
        },
    )
    assert "format_retries_unavailable" in human


def test_anchor_base_mismatch_and_same_head_changes_revoked(verdict):
    """SR-013/SR-011: the anchor binds head, base, kind and requirements."""
    state = history.History()
    clean = {**verdict, "head": "b", "base": "a1", "requirements": "r" * 64}
    state.record(clean)
    state.verify_implementation_anchor("b", "a1", "r" * 64)
    with pytest.raises(ValueError, match="anchor base"):
        state.verify_implementation_anchor("b", "a2", "r" * 64)
    with pytest.raises(ValueError, match="requirements"):
        state.verify_implementation_anchor("b", "a1", "s" * 64)
    # SR-013: a clean finalization on the same head preserves the anchor it confirms.
    state.record({**clean, "round": 2, "kind": "finalization"})
    state.verify_implementation_anchor("b", "a1", "r" * 64)
    state.verify("b", "a1", final=True, requirements="r" * 64)
    # A changes round on the same head revokes both coverage and the anchor.
    state.record(
        {
            **clean,
            "round": 3,
            "verdict": "changes",
            "findings": [
                {
                    "id": "SR-002",
                    "severity": "P0",
                    "status": "open",
                    "origin": "fix",
                    "evidence": "Observed regression in the fixture",
                    "learning": "Pin with a regression test",
                    "impact": "Behavior regresses on the same head",
                    "action": "Fix and re-review the same head",
                }
            ],
        }
    )
    with pytest.raises(ValueError, match="clean review"):
        state.verify_implementation_anchor("b", "a1", "r" * 64)
    # SR-013: implementation on A plus a clean finalization on B (bypass) is
    # recorded as published, but readiness on B refuses: no anchor covers B.
    bypass = history.History()
    bypass.record({**clean, "head": "a9"})
    bypass.record({**clean, "head": "b", "round": 2, "kind": "finalization"})
    assert bypass.covered.get("senior") == "b"
    with pytest.raises(ValueError, match="implementation anchor"):
        bypass.verify("b", "a1", final=True, requirements="r" * 64)


def test_prepare_binds_envelope_and_refuses_missing_provenance(verdict):
    """SR-015: every new event kind carries the envelope; author fakes are overwritten."""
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
        "repository": "evil/fake",
        "pr": 999,
        "requirements": "f" * 64,
        "base": "evil-base",
        "catalogue": "evil-catalogue",
    }
    report = prep(json.dumps(payload), history.History())
    data = history.unpack(report)[1]
    assert data["repository"] == BINDINGS["repository"]
    assert data["pr"] == BINDINGS["pr"]
    assert data["requirements"] == BINDINGS["requirements"]
    # SR-015: base and catalogue are overwritten from the boundary too. Round
    # forgery is refused at the compact boundary (pinned in the integration
    # tests); prepare keeps the value so retries stay byte-identical.
    assert data["base"] == BINDINGS["base"]
    assert data["catalogue"] == BINDINGS["catalogue"]
    for missing in ("model", "harness", "scope", "result", "evidence"):
        broken = {k: v for k, v in payload.items() if k != missing}
        with pytest.raises(ValueError, match=missing):
            prep(json.dumps(broken), history.History())
    carry = {
        "sections": {"Carry": "Lesson-only delta carried forward"},
        "kind": "carry",
        "from": "a",
        "exception": "lesson",
        "paths": ["x.md"],
        "model": "fixture-model",
        "harness": "fixture-harness",
        "scope": "Lesson-only delta",
        "result": "carried forward",
        "evidence": "Only accepted lesson copies changed",
    }
    prep(json.dumps(carry), history.History())
    with pytest.raises(ValueError, match="model"):
        prep(json.dumps({k: v for k, v in carry.items() if k != "model"}), history.History())


def test_outside_fences_commonmark_syntax():
    """SR-010: only CommonMark-valid closers end a fence."""
    # An info-string line inside an open fence is content, not a closer.
    assert history.outside_fences("```\ncode\n```python\nmore\n```\nafter").splitlines() == [
        "",
        "",
        "",
        "",
        "",
        "after",
    ]
    # A mismatched fence character does not close.
    assert history.outside_fences("```\nx\n~~~\ny\n```\nz").splitlines() == [
        "",
        "",
        "",
        "",
        "",
        "z",
    ]
    # A shorter closer does not close.
    assert history.outside_fences("````\nx\n```\ny\n````\nz").splitlines() == [
        "",
        "",
        "",
        "",
        "",
        "z",
    ]
    # Indented lines (4+ spaces) are indented code, never fences.
    assert history.outside_fences("    ```\nx").splitlines() == ["    ```", "x"]
    # A backtick info string containing a backtick is not an opener.
    assert history.outside_fences("```a`b\nx").splitlines() == ["```a`b", "x"]
    # Trailing text after a closer candidate keeps the fence open.
    assert history.outside_fences("```\nx\n``` trailing\ny") == "\n\n\n"


def test_fenced_headings_and_verdict_are_not_structure(verdict, monkeypatch):
    """SR-010: fenced headings and verdict lines are presentation, not structure."""
    monkeypatch.setattr(history, "commit", lambda ref: ref)
    valid = encode(verdict, body())
    text, data = history.unpack(valid)
    fenced_headings = text.replace(
        "## Requirements coverage", "```\n## Requirements coverage\n```", 1
    )
    fenced = fenced_headings + history.MARK + "```json\n" + json.dumps(data) + "\n```"
    with pytest.raises(ValueError, match="missing Requirements coverage"):
        history.validate_round(fenced, "a", "b", "senior")
    with pytest.raises(ValueError, match="exact role headings"):
        prep(fenced, history.History())
    fenced_verdict = text.replace("Review result: clean", "```\nReview result: clean\n```")
    fenced_verdict += history.MARK + "```json\n" + json.dumps(data) + "\n```"
    with pytest.raises(ValueError, match="missing matching verdict"):
        history.validate_round(fenced_verdict, "a", "b", "senior")
    # Replay keeps the historical raw-text tolerance.
    state = history.History()
    state.replay(fenced)
    assert state.rounds["senior"] == ["b"]
    # SR-010: an info-string line never closes a fence, so structure that exists
    # only inside an actual fenced block is refused on new publications.
    sneaky = "```\n```python\n" + text
    sneaky_report = sneaky + history.MARK + "```json\n" + json.dumps(data) + "\n```"
    with pytest.raises(ValueError, match="missing Requirements coverage"):
        history.validate_round(sneaky_report, "a", "b", "senior")
    with pytest.raises(ValueError, match="exact role headings"):
        prep(sneaky_report, history.History())


def test_specific_refuses_multiword_generic_vocabulary(verdict):
    """SR-004: word count never proves specificity; texts built only from
    generic complaint/fix vocabulary are refused for every open status."""
    for bad in (
        "this is a major issue",
        "fix the bug as soon as possible",
        "the bug is really bad and broken",
    ):
        with pytest.raises(ValueError, match="generic"):
            lessons.specific(bad, "impact")
    for good in (
        "Placed items drift from their planned position",
        "Undo loses the original geometry",
        "Behavior regresses on the same head",
        "The compact verdict still publishes blockers without observed impact",
    ):
        assert lessons.specific(good, "impact") == good
    item = {
        "id": "SR-001",
        "status": "open",
        "severity": "P0",
        "origin": "first",
        "evidence": "Observed drift in the fixture",
        "learning": "Pin with a regression test",
        "impact": "Undo loses the original geometry",
        "action": "Pin the geometry with an undo regression test",
    }
    for status in ("open", "partial", "reintroduced"):
        for field in ("impact", "action"):
            for bad in ("this is a major issue", "fix the bug as soon as possible"):
                finding = {**item, "status": status, field: bad}
                with pytest.raises(ValueError, match="generic"):
                    prep(encode({**verdict, "findings": [finding]}, body()), history.History())
        # Valid control: concrete referents pass for every open status.
        prep(
            encode({**verdict, "findings": [{**item, "status": status}]}, body()),
            history.History(),
        )
    # The standalone validation boundary refuses the same placeholder.
    with pytest.raises(ValueError, match="generic"):
        history.validate_round(
            encode(
                {
                    **verdict,
                    "verdict": "changes",
                    "findings": [{**item, "impact": "this is a major issue"}],
                },
                body(result="changes") + "\n### P0\nSR-001 drift",
            ),
            "a",
            "b",
            "senior",
        )


def test_prepare_refuses_stale_prepared_envelope(verdict):
    """SR-011: prepared input keeps its bound envelope; a changed publication
    binding is refused instead of silently rebinding the stale assessment."""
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
    state = history.History()
    canonical = archive.prepare(json.dumps(payload), state, "a", "b", "senior", bindings=BINDINGS)
    assert history.unpack(canonical)[1]["requirements"] == BINDINGS["requirements"]
    # Byte-identical retry with unchanged bindings stays untouched.
    assert archive.prepare(canonical, state, "a", "b", "senior", bindings=BINDINGS) == canonical
    # A changed binding refuses republication of the stale prepared report.
    with pytest.raises(ValueError, match="stale prepared requirements"):
        archive.prepare(
            canonical, state, "a", "b", "senior", bindings={**BINDINGS, "requirements": "1" * 64}
        )
    with pytest.raises(ValueError, match="stale prepared pr"):
        archive.prepare(canonical, state, "a", "b", "senior", bindings={**BINDINGS, "pr": 43})
    with pytest.raises(ValueError, match="stale prepared repository"):
        archive.prepare(
            canonical,
            state,
            "a",
            "b",
            "senior",
            bindings={**BINDINGS, "repository": "evil/fake"},
        )
    # Fresh JSON author input still receives the current boundary envelope.
    fresh = archive.prepare(
        json.dumps({**payload, "requirements": "f" * 64}),
        state,
        "a",
        "b",
        "senior",
        bindings={**BINDINGS, "requirements": "1" * 64},
    )
    assert history.unpack(fresh)[1]["requirements"] == "1" * 64


def test_finalization_anchor_requires_matching_requirements(verdict, monkeypatch):
    """SR-011: a clean finalization preserves the implementation anchor only
    when head, base and requirements all match."""
    monkeypatch.setattr(history, "commit", lambda ref: ref)
    r1, r2 = "1" * 64, "2" * 64
    first = encode({**verdict, "requirements": r1}, body())
    state = history.History()
    state.replay(first)
    assert state.approved["senior"]["requirements"] == r1
    # Mismatched requirements: the finalization confirms nothing.
    state.replay(
        encode(
            {
                **verdict,
                "kind": "finalization",
                "round": 2,
                "previous": rl.digest(first),
                "requirements": r2,
            },
            body(),
        )
    )
    assert state.approved.get("senior") is None
    with pytest.raises(ValueError, match="anchor"):
        state.verify("b", "a", final=False, requirements=r2)
    # Valid control: matching requirements preserve the anchor.
    control = history.History()
    control.replay(first)
    control.replay(
        encode(
            {
                **verdict,
                "kind": "finalization",
                "round": 2,
                "previous": rl.digest(first),
                "requirements": r1,
            },
            body(),
        )
    )
    assert control.approved["senior"]["requirements"] == r1
    control.verify("b", "a", final=False, requirements=r1)


def test_visible_text_literal_punctuation_and_invalid_entities():
    """SR-006 reintroduced: literal punctuation survives rendering and invalid
    numeric references follow the specification instead of raising."""
    assert rl.visible_text("C# and 5 > 3 and snake_case stay") == (
        "C# and 5 > 3 and snake_case stay"
    )
    assert rl.visible_text("a * b unpaired") == "a * b unpaired"
    assert rl.visible_text("malformed &#abc; entity") == "malformed &#abc; entity"
    assert rl.visible_text("out of range &#1114112; here") == "out of range \ufffd here"
    assert rl.visible_text("zero &#0; and surrogate &#55296;") == (
        "zero \ufffd and surrogate \ufffd"
    )
    assert rl.visible_text("hex &#x110000;") == "hex \ufffd"
    # Valid controls: block markup still strips and valid entities still decode.
    assert rl.visible_text("> quoted line") == "quoted line"
    assert rl.visible_text("# Heading") == "Heading"
    assert rl.visible_text("Fish &#38; Chips") == "Fish & Chips"


def test_visible_text_raw_html_quoting_forms():
    """SR-006 partial: raw-HTML extraction preserves alt for every valid quoting
    form and never leaks attribute text or attribute-boundary fragments."""
    assert rl.visible_text("<img alt='shot' src='x'>") == "shot"
    assert rl.visible_text('<img alt="shot" src="x">') == "shot"
    assert rl.visible_text("<img alt=shot src=x>") == "shot"
    assert rl.visible_text('<span title="1 > 0">x</span>') == "x"
    assert rl.visible_text("<span title='a > b'>y</span>") == "y"
    # Valid controls: Markdown images and emphasis still render visibly.
    assert rl.visible_text("![shot](https://example.invalid/x.png)") == "shot"
    assert rl.visible_text("**bold** and `code`") == "bold and code"


def test_visible_totals_cover_literal_punctuation_and_invalid_entities(verdict, monkeypatch):
    """SR-006: machine and human outputs measure the counterexample family
    against the independent oracle, never a production-derived expectation, and
    a faulty production renderer fails for the intended reason in both output
    forms."""
    cases = [
        "<img alt='shot' src='x'>",
        '<img alt="shot" src="x">',
        "<img alt=shot src=x>",
        '<span title="1 > 0">x</span>',
        "<span title='a > b'>y</span>",
        "malformed &#abc; entity",
        "out of range &#1114112; here",
        "zero &#0; and surrogate &#55296;",
        "C# and 5 > 3 and snake_case stay",
        "**bold** and `code`",
    ]
    state = history.History(
        events=[{**verdict, "kind": "implementation", "report_length": 100, "head": "b"}]
    )

    def measure(comment):
        result = rl.observations(state, [{"body": comment}], {"headRefOid": "b"})
        human = rl.format_human(
            "summary",
            {
                "pull_requests": {
                    1: {
                        "previous": "x",
                        "covered": {},
                        "observations": result,
                        "findings": {},
                        "pending": [],
                        "stats": {},
                    }
                },
                "aggregate": {},
            },
        )
        return result, human

    # Every counterexample and valid control routes through the independent
    # oracle in the machine output.
    for case in cases:
        expected = len(_independent_visible(case))
        result, _ = measure(case)
        assert result["visible_chars"] == expected, case
        assert result["raw_chars"] == len(case)

    # The combined comment pins both output forms against the oracle.
    comment = (
        "C# drift and 5 > 3 plus &#abc; and &#1114112; in one comment "
        "with <img alt='shot' src='x'> and <span title=\"1 > 0\">x</span> "
        "plus **bold** and `code`"
    )
    expected = len(_independent_visible(comment))
    result, human = measure(comment)
    assert result["visible_chars"] == expected
    assert result["raw_chars"] == len(comment)
    assert str(expected) in human

    # Faulty-production control: a renderer that drops literal punctuation must
    # deviate from the oracle in the machine output and surface its wrong total
    # in the human output (which reports the machine value, never recomputes).
    def faulty(markdown):
        import re as _re

        return " ".join(_re.sub(r"[*_`#>~]", "", markdown).split())

    monkeypatch.setattr(rl, "visible_text", faulty)
    faulty_result, faulty_human = measure(comment)
    assert faulty_result["visible_chars"] != expected
    assert str(faulty_result["visible_chars"]) in faulty_human
