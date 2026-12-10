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
import io
import json
import re
import sys
import tomllib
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


@pytest.fixture(scope="module")
def live() -> dict[str, Any]:
    """The live surface, built once: three in-process servers take seconds."""
    return snap.build_surface()


def _write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(snap.render(data), encoding="utf-8", newline="\n")
    return path


def test_live_surface_matches_snapshot(live: dict[str, Any]) -> None:
    ok, message = snap.check(live=live)
    assert ok, message


def test_get_history_text_promises_stable_english(live: dict[str, Any]) -> None:
    """#1112: the published history contract must not claim the GUI's translated strings."""
    for configuration in live["configurations"].values():
        tool = next(t for t in configuration["tools"] if t["name"] == "get_history")
        assert "same strings the GUI" not in tool["description"]
        assert "English" in tool["description"]
        for field in ("next_undo_text", "next_redo_text"):
            description = tool["outputSchema"]["properties"][field]["description"]
            assert "English" in description
            assert "same string the GUI" not in description


def test_the_type_change_result_alone_names_relinked_plants(live: dict[str, Any]) -> None:
    """#1135: the field rides on change_object_type's own model, not the shared one."""
    seen = 0
    for configuration in live["configurations"].values():
        tools = {tool["name"]: tool for tool in configuration["tools"]}
        if "change_object_type" not in tools:
            continue
        seen += 1
        assert "relinked_plant_ids" in tools["change_object_type"]["outputSchema"]["properties"]
        for name in ("set_object_properties", "set_plant_details"):
            assert "relinked_plant_ids" not in tools[name]["outputSchema"]["properties"]
    assert seen, "no configuration offered change_object_type"


def test_property_write_text_promises_stable_english(live: dict[str, Any]) -> None:
    """#1112 review: PropertyWriteResult returns English, not the undo menu's text."""
    for configuration in live["configurations"].values():
        tools = {t["name"]: t for t in configuration["tools"]}
        for name in ("set_object_properties", "change_object_type", "set_plant_details"):
            if name not in tools:
                continue
            description = tools[name]["outputSchema"]["properties"]["undo_description"][
                "description"
            ]
            assert "English" in description, (name, description)
            assert "undo menu" not in description, (name, description)


#: Capitals in a description that look like a type name but are not one, each for
#: its reason: prose ("a resize of a BED", "a DISPLAY STRING"), a date format, and
#: SEASON_SEGMENTS, an internal constant named in an existing succession tool's
#: output schema; that description may not change without its own issue (CLAUDE.md).
_NOT_TYPE_NAMES = frozenset({"BED", "STRING", "SEASON_SEGMENTS", "YYYY"})


def _descriptions(node: Any) -> list[str]:
    if isinstance(node, dict):
        out = [v for k, v in node.items() if k == "description" and isinstance(v, str)]
        return out + [d for v in node.values() for d in _descriptions(v)]
    if isinstance(node, list):
        return [d for v in node for d in _descriptions(v)]
    return []


def test_every_type_name_a_description_mentions_is_a_real_one(live: dict[str, Any]) -> None:
    """A capitalised word that looks like an enum member name is one (#816 review:
    change_object_type's example named "TERRACE", which is TERRACE_PATIO).

    It looks like one when it holds an underscore, is quoted, or is one word of an
    ``ObjectType`` member's name (TERRACE of TERRACE_PATIO). It must then be a member
    of ``ObjectType`` or of the published choice lists (fill pattern, stroke style,
    path/fence style, constraint type, anchor type), or be one of the few listed
    exceptions.

    Not caught: an invented word that is unquoted, has no underscore and is no word
    of a member's name (a made-up "SHEDLET" in prose passes).
    """
    from open_garden_planner.core import object_properties as op
    from open_garden_planner.core.alignment import AlignMode, DistributeMode
    from open_garden_planner.core.constraints import ConstraintType
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.core.object_types import ObjectType

    members = set(ObjectType.__members__)
    known = members | set(op.FILL_PATTERNS) | set(op.STROKE_STYLES) | set(op.PATH_FENCE_STYLES)
    # the fixed choices of align_objects and distribute_objects (#817): AlignMode and
    # DistributeMode member names, which the tool descriptions quote
    known |= {m.name for m in AlignMode} | {m.name for m in DistributeMode}
    # The constraint tools' published choice lists (#819).
    known |= set(ConstraintType.__members__) | set(AnchorType.__members__)
    words = {part for name in members for part in name.split("_")}
    wrong = set()
    for text in set(_descriptions(live)):
        for match in re.finditer(r"[A-Z][A-Z0-9_]{2,}", text):
            token, before = match.group(), text[match.start() - 1: match.start()]
            looks_like = "_" in token or before in ("'", '"') or token in words
            if looks_like and token not in known and token not in _NOT_TYPE_NAMES:
                wrong.add((token, text[max(0, match.start() - 50): match.end()]))
    assert not wrong, sorted(wrong)


def test_committed_file_is_canonical() -> None:
    """The file is exactly what ``--update`` writes: sorted keys, LF, final newline."""
    raw = snap.SNAPSHOT_PATH.read_bytes()
    assert b"\r" not in raw, "snapshot has CR bytes; .gitattributes must pin eol=lf"
    text = raw.decode("utf-8")
    assert text == snap.render(json.loads(text))


def test_every_configuration_is_recorded(committed: dict[str, Any]) -> None:
    cfgs = committed["configurations"]
    assert set(cfgs) == set(snap.CONFIGURATIONS)
    off = {t["name"] for t in cfgs["writes_off"]["tools"]}
    on = {t["name"] for t in cfgs["writes_on"]["tools"]}
    no_token = {t["name"] for t in cfgs["writes_on_without_token"]["tools"]}
    # Write tools exist only with writes on AND a token (ADR-036): writes off is a
    # strict subset, never a different surface, and the toggle alone adds nothing.
    assert off < on
    assert no_token == off
    for key in ("tools", "resources", "resource_templates", "prompts"):
        names = [e["name"] for e in cfgs["writes_on"][key]]
        assert names == sorted(names), f"{key} are not sorted by name"
    # The listing order is recorded as well, as a permutation of the sorted tools.
    for name, cfg in cfgs.items():
        order = cfg["tool_order"]
        assert sorted(order) == [t["name"] for t in cfg["tools"]], name
    assert cfgs["writes_on"]["tool_order"] != sorted(cfgs["writes_on"]["tool_order"])


def _mutations() -> list[tuple[str, Any]]:
    """(label, function(configurations) -> None) pairs, each a change an agent would see."""

    def tool_description(c: dict[str, Any]) -> None:
        c["writes_off"]["tools"][0]["description"] += " Changed."

    def write_tool_schema(c: dict[str, Any]) -> None:
        tool = next(t for t in c["writes_on"]["tools"] if t["name"] == "move_object")
        tool["inputSchema"]["properties"]["dx"]["type"] = "string"

    def tool_removed(c: dict[str, Any]) -> None:
        c["writes_on"]["tools"].pop()

    def annotations(c: dict[str, Any]) -> None:
        c["writes_off"]["tools"][0]["annotations"] = {"readOnlyHint": True}

    def resource(c: dict[str, Any]) -> None:
        c["writes_on"]["resources"][0]["mimeType"] = "text/plain"

    def tool_meta(c: dict[str, Any]) -> None:
        c["writes_on"]["tools"][0]["_meta"] = {"k": 1}

    def resource_title(c: dict[str, Any]) -> None:
        c["writes_off"]["resources"][0]["title"] = "T"

    def server_name(c: dict[str, Any]) -> None:
        c["writes_off"]["server"]["name"] = "Other"

    def no_token_gains_a_write_tool(c: dict[str, Any]) -> None:
        move = next(t for t in c["writes_on"]["tools"] if t["name"] == "move_object")
        c["writes_on_without_token"]["tools"].append(copy.deepcopy(move))

    def prompt(c: dict[str, Any]) -> None:
        c["writes_off"]["prompts"][0]["description"] = "Something else."

    def instructions(c: dict[str, Any]) -> None:
        c["writes_on"]["server"]["instructions"] += " Extra."

    def tool_order(c: dict[str, Any]) -> None:
        order = c["writes_on"]["tool_order"]
        order[0], order[1] = order[1], order[0]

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
        ("tool order", tool_order),
    ]


@pytest.mark.parametrize(("label", "mutate"), _mutations(), ids=[m[0] for m in _mutations()])
def test_planted_change_is_caught(
    label: str, mutate: Any, committed: dict[str, Any], live: dict[str, Any], tmp_path: Path
) -> None:
    planted = copy.deepcopy(committed)
    mutate(planted["configurations"])
    assert planted != committed, f"mutation {label!r} changed nothing"
    ok, message = snap.check(_write(tmp_path / "surface.json", planted), live=live)
    assert not ok
    # A readable diff that names the file it compared against.
    assert "--- surface.json (committed)" in message
    assert "+++ live surface" in message


TOOLCHAIN_KEYS = ("python", "mcp", "pydantic")


@pytest.mark.parametrize("key", TOOLCHAIN_KEYS)
def test_toolchain_move_with_identical_surface_passes(
    key: str, committed: dict[str, Any], live: dict[str, Any], tmp_path: Path
) -> None:
    """A patch bump that leaves the surface alone must not turn the Test check red."""
    planted = copy.deepcopy(committed)
    planted["generated_with"][key] = "0.0-other"
    ok, message = snap.check(_write(tmp_path / "surface.json", planted), live=live)
    assert ok, message
    assert "0.0-other" in message  # the stale stamp is reported, not hidden


@pytest.mark.parametrize("key", TOOLCHAIN_KEYS)
def test_toolchain_move_with_changed_surface_is_refused_not_diffed(
    key: str, committed: dict[str, Any], live: dict[str, Any], tmp_path: Path
) -> None:
    """Another Python/SDK plus a difference: say it may be the toolchain, no 58-tool diff."""
    planted = copy.deepcopy(committed)
    planted["generated_with"][key] = "0.0-other"
    planted["configurations"]["writes_off"]["tools"][0]["description"] += " Changed."
    ok, message = snap.check(_write(tmp_path / "surface.json", planted), live=live)
    assert not ok
    assert "may be the toolchain's" in message
    assert "writes_off/tools/" in message  # names what differs, without a full diff
    assert "+++ live surface" not in message


def test_a_tool_order_difference_is_labelled_as_the_order(
    committed: dict[str, Any], live: dict[str, Any]
) -> None:
    """The short summary points at what differs: the listing order, not the server block."""
    planted = copy.deepcopy(committed)
    order = planted["configurations"]["writes_on"]["tool_order"]
    order[0], order[1] = order[1], order[0]
    assert snap._differing(planted, live) == ["writes_on/tool_order"]


def test_file_without_stamp_is_refused_as_wrong_layout(
    committed: dict[str, Any], live: dict[str, Any], tmp_path: Path
) -> None:
    old_layout = copy.deepcopy(committed["configurations"])  # #811's first, flat layout
    ok, message = snap.check(_write(tmp_path / "surface.json", old_layout), live=live)
    assert not ok
    assert "not in this script's layout" in message


def test_toolchain_names_the_three_inputs() -> None:
    assert set(snap.toolchain()) == set(TOOLCHAIN_KEYS)


def _locked_version(package: str) -> str:
    lock = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))
    versions = {p["version"] for p in lock["package"] if p["name"] == package}
    assert len(versions) == 1, (package, versions)
    return versions.pop()


@pytest.mark.guard
def test_stamp_moves_with_the_lock_and_the_ci_python(committed: dict[str, Any]) -> None:
    """An identical surface passes under any toolchain, so the stamp could go stale
    silently; then the next intended tool change would have to regenerate toolchain
    and source in one commit, which ADR-084 forbids. Pin the stamp to what CI runs,
    so a lock refresh that moves mcp or pydantic regenerates the snapshot itself."""
    stamp = committed["generated_with"]
    assert stamp["mcp"] == _locked_version("mcp")
    assert stamp["pydantic"] == _locked_version("pydantic")
    action = (REPO / ".github/actions/setup-locked-env/action.yml").read_text(encoding="utf-8")
    match = re.search(r"python-version:\s*'(\d+)\.(\d+)\.\d+'", action)
    assert match, "CI Python pin not found in setup-locked-env"
    assert stamp["python"] == f"{match.group(1)}.{match.group(2)}"


def test_missing_file_fails(tmp_path: Path) -> None:
    ok, message = snap.check(tmp_path / "absent.json")
    assert not ok
    assert "--update" in message


def test_check_prints_a_diff_a_cp1252_console_cannot_encode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Windows console's stdout is cp1252; a diff of a description holding a
    character outside it ("→") crashed ``--check`` with UnicodeEncodeError instead
    of printing the drift. ``main`` now writes UTF-8 (unencodable text replaced)."""
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="\n")
    with pytest.raises(UnicodeEncodeError):  # the precondition: such a console refuses it
        console.write("→")
    message = "--- surface.json (committed)\n+++ live surface\n-a → b\n+a ✓ b"
    monkeypatch.setattr(snap.script_isolation, "isolate", lambda: None)
    monkeypatch.setattr(snap, "check", lambda: (False, message))
    monkeypatch.setattr(sys, "stdout", console)
    assert snap.main(["--check"]) == 1
    console.flush()
    assert raw.getvalue().decode("utf-8") == message + "\n"
