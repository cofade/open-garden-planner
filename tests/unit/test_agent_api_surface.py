"""The golden snapshot of the Agent API surface (#811, ADR-084).

``scripts/snapshot_agent_surface.py --check`` is the gate: this suite runs it against
the committed ``tests/data/agent_api_surface.json``, and proves on copies in
``tmp_path`` that a planted change to each part of the surface is caught.

If ``test_live_surface_matches_snapshot`` fails, the agent-facing surface changed.
When that is intended, regenerate the file with ``--update`` and commit it, so the
change is visible in the pull request. Epic #810's rule 4: existing tools keep their
names, parameters and description texts unless an issue names the change.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    scripts = str(REPO / "scripts")
    if scripts not in sys.path:  # the script imports its sibling script_isolation
        sys.path.insert(0, scripts)
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


snap = _load("snapshot_agent_surface")


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    return json.loads(snap.SNAPSHOT_PATH.read_text(encoding="utf-8"))


def _write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(snap.render(data), encoding="utf-8", newline="\n")
    return path


def test_live_surface_matches_snapshot() -> None:
    ok, message = snap.check()
    assert ok, message


def test_committed_file_is_canonical() -> None:
    """The file is exactly what ``--update`` writes: sorted keys, LF, final newline."""
    raw = snap.SNAPSHOT_PATH.read_bytes()
    assert b"\r" not in raw, "snapshot has CR bytes; .gitattributes must pin eol=lf"
    text = raw.decode("utf-8")
    assert text == snap.render(json.loads(text))


def test_both_configurations_are_recorded(committed: dict[str, Any]) -> None:
    assert set(committed) == {"writes_off", "writes_on", "writes_on_without_token"}
    off = {t["name"] for t in committed["writes_off"]["tools"]}
    on = {t["name"] for t in committed["writes_on"]["tools"]}
    no_token = {t["name"] for t in committed["writes_on_without_token"]["tools"]}
    # Write tools exist only with writes on AND a token (ADR-036): writes off is a
    # strict subset, never a different surface, and the toggle alone adds nothing.
    assert off < on
    assert no_token == off
    for key in ("tools", "resources", "resource_templates", "prompts"):
        names = [e["name"] for e in committed["writes_on"][key]]
        assert names == sorted(names), f"{key} are not sorted by name"


def _mutations() -> list[tuple[str, Any]]:
    """(label, function(data) -> None) pairs, each a change an agent would see."""

    def tool_description(d: dict[str, Any]) -> None:
        d["writes_off"]["tools"][0]["description"] += " Changed."

    def write_tool_schema(d: dict[str, Any]) -> None:
        tool = next(t for t in d["writes_on"]["tools"] if t["name"] == "move_object")
        tool["inputSchema"]["properties"]["dx"]["type"] = "string"

    def tool_removed(d: dict[str, Any]) -> None:
        d["writes_on"]["tools"].pop()

    def annotations(d: dict[str, Any]) -> None:
        d["writes_off"]["tools"][0]["annotations"] = {"readOnlyHint": True}

    def resource(d: dict[str, Any]) -> None:
        d["writes_on"]["resources"][0]["mimeType"] = "text/plain"

    def tool_meta(d: dict[str, Any]) -> None:
        d["writes_on"]["tools"][0]["_meta"] = {"k": 1}

    def resource_title(d: dict[str, Any]) -> None:
        d["writes_off"]["resources"][0]["title"] = "T"

    def server_name(d: dict[str, Any]) -> None:
        d["writes_off"]["server"]["name"] = "Other"

    def no_token_gains_a_write_tool(d: dict[str, Any]) -> None:
        move = next(t for t in d["writes_on"]["tools"] if t["name"] == "move_object")
        d["writes_on_without_token"]["tools"].append(copy.deepcopy(move))

    def prompt(d: dict[str, Any]) -> None:
        d["writes_off"]["prompts"][0]["description"] = "Something else."

    def instructions(d: dict[str, Any]) -> None:
        d["writes_on"]["server"]["instructions"] += " Extra."

    return [
        ("tool description", tool_description),
        ("write tool schema", write_tool_schema),
        ("tool removed", tool_removed),
        ("annotations", annotations),
        ("resource", resource),
        ("prompt", prompt),
        ("instructions", instructions),
        ("tool meta", tool_meta),
        ("resource title", resource_title),
        ("server name", server_name),
        ("write tool without token", no_token_gains_a_write_tool),
    ]


@pytest.mark.parametrize(("label", "mutate"), _mutations(), ids=[m[0] for m in _mutations()])
def test_planted_change_is_caught(
    label: str, mutate: Any, committed: dict[str, Any], tmp_path: Path
) -> None:
    planted = copy.deepcopy(committed)
    mutate(planted)
    assert planted != committed, f"mutation {label!r} changed nothing"
    ok, message = snap.check(_write(tmp_path / "surface.json", planted))
    assert not ok
    # A readable diff that names the file it compared against.
    assert "--- surface.json (committed)" in message
    assert "+++ live surface" in message


def test_crlf_checkout_of_unchanged_file_passes(committed: dict[str, Any], tmp_path: Path) -> None:
    path = tmp_path / "surface.json"
    path.write_bytes(snap.render(committed).replace("\n", "\r\n").encode("utf-8"))
    ok, message = snap.check(path)
    assert ok, message


def test_missing_file_fails(tmp_path: Path) -> None:
    ok, message = snap.check(tmp_path / "absent.json")
    assert not ok
    assert "--update" in message


def test_listing_never_runs_a_provider() -> None:
    providers = snap._inert_providers()
    with pytest.raises(AssertionError, match="provider ran"):
        providers.snapshot()
