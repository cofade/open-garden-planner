"""The two measurement scripts of #1109 and #1182 answer without a live client."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import scripts.measure_agent_tool_context as context
import scripts.measure_coverage_map_selection as replay


def test_the_surface_measurement_counts_definitions_and_names(tmp_path: Path) -> None:
    surface = tmp_path / "surface.json"
    surface.write_text(
        json.dumps(
            {
                "configurations": {
                    "full": {
                        "tools": [
                            {"name": "one", "description": "a", "inputSchema": {}},
                            {"name": "two", "description": "b", "inputSchema": {}},
                        ]
                    },
                    "read": {
                        "tools": [{"name": "one", "description": "a", "inputSchema": {}}]
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    measured = context.measure(surface)
    assert measured["full"]["tools"] == 2
    assert measured["read"]["tools"] == 1
    assert measured["full"]["definition_chars"] > measured["full"]["name_chars"] > 0
    assert measured["full"]["definition_tokens_est"] == (
        measured["full"]["definition_chars"] // context.CHARS_PER_TOKEN
    )


@pytest.mark.guard
def test_the_readme_publishes_the_measured_surface_numbers() -> None:
    """The README's surface figures stay tied to the committed snapshot (#1182)."""
    root = Path(__file__).resolve().parents[2]
    measured = context.measure(root / "tests/data/agent_api_surface.json")
    prose = " ".join((root / "README.md").read_text(encoding="utf-8").split())
    writes_on = measured["writes_on"]
    writes_off = measured["writes_off"]
    assert (
        f"write-enabled surface is {writes_on['tools']} tools, "
        f"{writes_on['definition_chars']:,} characters"
    ) in prose
    assert (
        f"read-only is {writes_off['tools']} tools, "
        f"{writes_off['definition_chars']:,} characters"
    ) in prose
    assert (
        f"the names alone are {writes_on['name_tokens_est']} and "
        f"{writes_off['name_tokens_est']} tokens"
    ) in prose


def test_the_replay_reports_no_rows_without_merged_prs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(replay, "merged_prs", lambda _root, _count: [])
    result = replay.measure(tmp_path, 0, None)
    assert result["prs"] == 0
    assert result["rows"] == []
    assert result["map_used"] is False

def test_the_replay_help_runs_as_documented() -> None:
    """The script is documented as `python scripts/...`; its imports must resolve."""
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "scripts/measure_coverage_map_selection.py", "--help"],
        cwd=root, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "--prs" in result.stdout

def test_the_replay_counts_a_harness_pr_as_the_whole_suite(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        replay, "merged_prs",
        lambda _root, _count: [
            {"number": 1, "title": "x", "files": [{"path": "pyproject.toml"}]}
        ],
    )
    monkeypatch.setattr(
        replay, "select",
        lambda *_args, **_kwargs: SimpleNamespace(
            level="harness", selected=[], direct=[], commands=["pytest tests/ -v"]
        ),
    )
    monkeypatch.setattr(
        replay.Repository, "scan",
        classmethod(lambda _cls, _root: SimpleNamespace(tests={"a.py", "b.py", "c.py"})),
    )
    result = replay.measure(tmp_path, 1, None)
    assert result["rows"][0]["union_effective"] == result["repository_tests"]
    assert result["mean_union_share"] == 1.0


def test_the_replay_counts_a_closure_pr_by_its_direct_set(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        replay, "merged_prs",
        lambda _root, _count: [
            {"number": 2, "title": "y", "files": [{"path": "src/x.py"}]}
        ],
    )
    monkeypatch.setattr(
        replay, "select",
        lambda *_args, **_kwargs: SimpleNamespace(
            level="closure", selected=["a.py", "b.py"], direct=["a.py"], commands=[]
        ),
    )
    result = replay.measure(tmp_path, 1, None)
    assert result["rows"][0]["union_effective"] == 1

def test_a_closure_map_promotion_counts_as_an_extra(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        replay, "merged_prs",
        lambda _root, _count: [
            {"number": 3, "title": "z", "files": [{"path": "src/x.py"}]}
        ],
    )
    replies = iter(
        [
            SimpleNamespace(level="closure", selected=["a.py", "b.py"], direct=["a.py"]),
            SimpleNamespace(level="closure", selected=["a.py", "b.py"], direct=["a.py", "b.py"]),
        ]
    )
    monkeypatch.setattr(replay, "select", lambda *_args, **_kwargs: next(replies))
    result = replay.measure(tmp_path, 1, None)
    row = result["rows"][0]
    assert row["static_effective"] == 1
    assert row["union_effective"] == 2
    assert row["extra"] == ["b.py"]
