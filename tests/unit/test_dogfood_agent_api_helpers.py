"""The pure helpers of ``scripts/dogfood_agent_api.py``'s toolset passes (#826).

The live run itself needs the built exe and is run by hand; these pin the parts
that decide what it prints (redaction) and what it calls a pass.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from scripts import dogfood_agent_api as harness

from open_garden_planner.agent_api.registry import TOOLSETS

_SECRET = "s3cr3t-token-value-0123456789"


def test_redact_removes_every_secret_and_any_url_token() -> None:
    text = (f"ConnectError('http://127.0.0.1:1/mcp?token={_SECRET}&toolsets=core') "
            f"and again {_SECRET}; other ?token=abcdefgh123")
    clean = harness.redact(text, [_SECRET, "", "short"])
    assert _SECRET not in clean
    assert "abcdefgh123" not in clean
    assert "toolsets=core" in clean  # only the token's value goes
    assert clean.count(harness.REDACTED) == 3


def test_redact_ignores_short_and_empty_secrets() -> None:
    assert harness.redact("a b c plan", ["", "a", "plan"]) == "a b c plan"


def test_redact_keeps_the_restore_report_readable() -> None:
    """``token=restored`` is the restore line, not a URL: it must stay as it is."""
    line = "enabled=True writes=False port=8765 token=restored"
    assert harness.redact(line, []) == line


def test_redacting_stream_counts_and_never_passes_a_secret_on() -> None:
    target = io.StringIO()
    stream = harness.RedactingStream(target)
    stream.secrets.add(_SECRET)
    stream.write("clean line\n")
    stream.write(f"leaky {_SECRET}\n")
    assert _SECRET not in target.getvalue()
    assert "clean line" in target.getvalue()
    assert stream.leaks == 1


def test_undo_delta() -> None:
    assert harness.undo_delta({"undo_depth": 2}, {"undo_depth": 3}) == 1
    assert harness.undo_delta({"undo_depth": 3}, {"undo_depth": 3}) == 0
    assert harness.undo_delta(None, {"undo_depth": 3}) is None
    assert harness.undo_delta({"undo_depth": "2"}, {"undo_depth": 3}) is None


def test_near_and_the_flip_helpers() -> None:
    assert harness.near(30.0000001, 30, 1e-3)
    assert not harness.near(None, 30)
    assert not harness.near(31, 30, 1e-3)
    assert harness.other_zoom(1.0) == 0.5
    assert harness.other_zoom(0.5) == 1.5
    assert harness.other_zoom(None) == 0.5
    assert harness.other_mode("plan") == "3d"
    assert harness.other_mode("split") == "3d"
    assert harness.other_mode("3d") == "split"


def test_every_toolset_has_exactly_one_pass() -> None:
    assert set(harness.TOOLSET_ORDER) == set(TOOLSETS)
    assert len(harness.TOOLSET_ORDER) == len(set(harness.TOOLSET_ORDER))
    assert set(harness.PASSES) == set(TOOLSETS)


def test_summary_fails_a_failed_missing_or_empty_pass() -> None:
    good = [("a", True, "")]
    reports = dict.fromkeys(harness.TOOLSET_ORDER, good)
    lines, ok = harness.summarise_toolsets(reports)
    assert ok and len(lines) == len(harness.TOOLSET_ORDER)
    assert all("PASS" in line for line in lines)

    _, ok = harness.summarise_toolsets({**reports, "cad": [("a", True, ""), ("b", False, "x")]})
    assert not ok
    _, ok = harness.summarise_toolsets({**reports, "files": []})
    assert not ok
    missing = dict(reports)
    del missing["view"]
    lines, ok = harness.summarise_toolsets(missing)
    assert not ok and any(line.split()[0] == "view" and "FAIL" in line for line in lines)


def test_library_verdict() -> None:
    a = json.dumps({"lists": [1, 2]}, indent=2).encode()
    b = json.dumps({"lists": [1, 2]}).encode()
    c = json.dumps({"lists": [1]}).encode()
    assert harness.library_verdict(a, a) == "identical"
    assert harness.library_verdict(a, b) == "same-content"
    assert harness.library_verdict(a, c) == "changed"
    assert harness.library_verdict(None, None) == "identical"
    assert harness.library_verdict(None, a) == "changed"
    assert harness.library_verdict(b"{", b"}") == "changed"


def test_restore_library_files_puts_the_owner_bytes_back(tmp_path: Path) -> None:
    lists = tmp_path / "plant_lists.json"
    lists.write_bytes(b'{\n  "lists": []\n}')
    backup = harness.backup_library_files(tmp_path)
    assert backup["custom_plants.json"] is None

    lists.write_bytes(b'{"lists": []}')  # a rewrite in another format
    (tmp_path / "custom_plants.json").write_text("{}", encoding="utf-8")  # a new file
    lines, ok = harness.restore_library_files(tmp_path, backup)
    assert not ok  # a file the run created is a change
    assert lists.read_bytes() == b'{\n  "lists": []\n}'
    assert not (tmp_path / "custom_plants.json").exists()
    assert any("same-content" in line for line in lines)

    lines, ok = harness.restore_library_files(tmp_path, backup)
    assert ok and all("identical" in line for line in lines)


def test_recent_backup_round_trip_and_refuses_a_damaged_file(tmp_path: Path) -> None:
    assert harness.read_recent_backup(tmp_path) is None
    harness.write_recent_backup(tmp_path, ["C:/a.ogp", "C:/b.ogp"])
    assert harness.read_recent_backup(tmp_path) == ["C:/a.ogp", "C:/b.ogp"]
    (tmp_path / harness.RECENT_BACKUP).write_text('{"recent": [1]}', encoding="utf-8")
    assert harness.read_recent_backup(tmp_path) is None
    (tmp_path / harness.RECENT_BACKUP).write_text("{", encoding="utf-8")
    assert harness.read_recent_backup(tmp_path) is None


def test_expected_toolsets_cover_the_whole_surface_snapshot() -> None:
    """Every tool of the golden surface (writes on) is in exactly one toolset, so the
    live run's per-toolset listing check covers the whole surface."""
    snapshot = json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "agent_api_surface.json")
        .read_text(encoding="utf-8"))
    names = {t["name"] for t in snapshot["configurations"]["writes_on"]["tools"]}
    per_set = harness.expected_toolsets()
    assert set(per_set) == set(TOOLSETS)
    union = set().union(*per_set.values())
    assert union == names
    assert sum(len(v) for v in per_set.values()) == len(names)  # no tool in two sets
