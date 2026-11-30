"""Gate G4: every operation has a tool and every tool has an operation (#814, ADR-084).

Three kinds of test:

- the gate on the real repository passes, and its static scan is not blind: it
  equals the live registrar's tool list and ``core.operations.OPERATIONS``, names
  and parameters, so an ``ast`` reading that drifts from the runtime fails here;
- one planted violation per rule, in the shared copy of the package from
  ``test_agent_parity.py``, fails with its exact message;
- the shrink-only ``gui_only_parameters`` table: a dead entry fails, and a new
  entry against the base branch fails whatever the labels.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from scripts import agent_parity_tools as g4
from scripts.check_agent_parity import BASELINE, EXEMPTIONS, LABEL, check, compare_with_base

from tests.unit import test_agent_parity as base

pytestmark = pytest.mark.guard

GUI_ONLY_ENTRY = {
    "operation": "delete_object",
    "parameter": "delete_contained_plants",
    "reason": "a reason",
    "issue": "#817",
}


PKG = base.PKG
REPO = base.REPO
plant = base.plant
baseline = base.baseline
write_baseline = base.write_baseline


@pytest.fixture(scope="module")
def _copy_state(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, set]:
    root = base.project(tmp_path_factory.mktemp("parity_g4"))
    return root, base._state(root), {p for p in root.rglob("*") if p.is_dir()}


@pytest.fixture
def copy(_copy_state: tuple[Path, dict, set]) -> Iterator[Path]:
    """The package copy of ``test_agent_parity.py``, restored after every test."""
    root, state, directories = _copy_state
    yield root
    base.restore(root, state, directories)


def _write(root: Path, rel: str, data: Any) -> None:
    (root / rel).write_text(json.dumps(data, indent=2), encoding="utf-8")


# --------------------------------------------------------- the real repository


def test_the_scan_is_not_blind() -> None:
    surface = g4.scan_surface(REPO)
    assert surface.errors == ()
    assert surface.tool_modules >= 10
    assert surface.operation_modules >= 9
    assert len(surface.tools()) >= 59
    assert len(surface.operations) >= 50
    assert all(tool.calls for tool in surface.tools())


def _live_tools() -> dict[str, Any]:
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.server import build_server

    def stub(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no tool runs in this test")

    fields = [f.name for f in dataclasses.fields(AgentProviders)]
    mcp = build_server(
        AgentProviders(**dict.fromkeys(fields, stub)), writes_enabled=True, write_token="tok"
    )
    return {x.name: x for x in mcp.registrations if x.kind == "tool"}


def test_the_static_tool_list_equals_the_live_registrar() -> None:
    surface = g4.scan_surface(REPO)
    assert {tool.name for tool in surface.tools()} == set(_live_tools())


def test_the_static_operations_equal_the_live_registry() -> None:
    import open_garden_planner.app.agent_host  # noqa: F401  (imports every operations module)
    from open_garden_planner.core.operations import OPERATIONS

    surface = g4.scan_surface(REPO)
    assert set(surface.operations) == set(OPERATIONS)
    for name, decl in surface.operations.items():
        assert tuple(p.name for p in decl.params) == OPERATIONS[name].params, name


def test_the_live_delete_object_gap_is_the_one_gui_only_parameter() -> None:
    data = json.loads((REPO / BASELINE).read_text(encoding="utf-8"))
    assert [(e["operation"], e["parameter"]) for e in data["gui_only_parameters"]] == [
        ("delete_object", "delete_contained_plants")
    ]


# ------------------------------------------------------------ planted, per rule


def test_an_operation_without_a_tool_fails(copy: Path) -> None:
    plant(copy, "ui/operations/probe.py", (
        "from open_garden_planner.core.operations import operation\n\n"
        "@operation(domain='probe', effect='plan_write', gate='write_token')\n"
        "def lonely_operation(ctx, *, item_id: str) -> dict:\n"
        "    return {}\n"
    ))
    assert check(copy) == [
        f"{PKG}/ui/operations/probe.py:4: G4: the operation lonely_operation has no tool. "
        "Fix: add the MCP tool that calls it in the same pull request (ogp-agent-parity "
        "skill); only the owner may exempt it, in quality/agent-parity-exemptions.json"
    ]


def test_an_exempted_operation_without_a_tool_passes(copy: Path) -> None:
    plant(copy, "ui/operations/probe.py", (
        "from open_garden_planner.core.operations import operation\n\n"
        "@operation(domain='probe', effect='view', gate='open', undo='not_undoable',"
        " reason='x')\n"
        "def show_about(ctx) -> dict:\n"
        "    return {}\n"
    ))
    _write(copy, EXEMPTIONS, [{"operation": "show_about", "category": "help", "reason": "About"}])
    assert check(copy) == []


TOOL_MODULE = (
    "async def register(r, providers):\n"
    "    @r.tool(effect='read', gate='open', toolset='core')\n"
    "    async def probe_tool(item_id: str) -> dict:\n"
    "        {body}\n"
)


def test_a_tool_without_an_operation_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(body="return {}"))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:3: G4: the tool probe_tool reaches no operation. Fix: "
        f"put the logic in an operation in {PKG}/ui/operations/ and call it with "
        'providers.call("<operation>", ...) (ADR-084)'
    ]


def test_a_tool_naming_an_unknown_operation_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('no_such_operation', item_id=item_id)"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: tool probe_tool names the operation "
        "'no_such_operation', which is not registered. Fix: declare it with @operation in "
        f"{PKG}/ui/operations/, or call an existing one"
    ]


def test_a_non_literal_operation_name_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call(item_id)"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool calls providers.call without a "
        "literal operation name. Fix: name the operation as a string literal, the first argument"
    ]


def test_a_missing_required_parameter_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('rename_layer', layer_id=item_id)"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool does not pass rename_layer's "
        "required parameter name"
    ]


def test_an_unknown_keyword_and_a_positional_argument_fail(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('rename_layer', item_id, name='n', colour='red')"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool passes 1 positional argument(s) to "
        "rename_layer; OperationSpec.bind takes arguments by name only (layer_id, name). "
        "Fix: pass each one as name=value",
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool passes colour= to rename_layer, "
        "which has no such parameter",
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool does not pass rename_layer's "
        "required parameter layer_id",
    ]


def test_an_unlisted_gui_only_parameter_fails(copy: Path) -> None:
    data = baseline(copy)
    data["gui_only_parameters"] = []
    write_baseline(copy, data)
    errors = check(copy)
    assert len(errors) == 1
    assert errors[0].startswith(f"{PKG}/ui/operations/objects.py:")
    assert errors[0].endswith(
        "G4: the parameter delete_contained_plants of the operation delete_object reaches no "
        "tool (a call leaves it at its default). Fix: add it to the tool and pass it on, so "
        "the agent can give the answer the GUI gives; the gui_only_parameters table in the "
        "baseline file is shrink-only"
    )


def test_a_dead_gui_only_parameter_fails(copy: Path) -> None:
    path = copy / PKG / "agent_api/tools/objects.py"
    text = path.read_text(encoding="utf-8")
    old = 'providers.call("delete_object", item_id=item_id)'
    assert old in text
    new = 'providers.call("delete_object", item_id=item_id, delete_contained_plants=True)'
    path.write_text(text.replace(old, new), encoding="utf-8")
    assert check(copy) == [
        f"{BASELINE}: gui_only_parameters names delete_object.delete_contained_plants, which "
        "every tool now passes; drop the dead entry"
    ]


@pytest.mark.parametrize(
    ("entry", "fragment"),
    [
        ({**GUI_ONLY_ENTRY, "parameter": "nope"}, "which does not exist; drop the entry"),
        ({**GUI_ONLY_ENTRY, "issue": "817"}, "issue must name the issue that exposes it"),
        ({**GUI_ONLY_ENTRY, "reason": " "}, "every value must be non-empty text"),
        ({"operation": "delete_object"}, "needs exactly the keys"),
    ],
)
def test_a_malformed_gui_only_entry_fails(copy: Path, entry: dict, fragment: str) -> None:
    data = baseline(copy)
    data["gui_only_parameters"] = [GUI_ONLY_ENTRY, entry]
    write_baseline(copy, data)
    errors = check(copy)
    assert any(fragment in error for error in errors), errors


def test_a_dead_exemption_fails(copy: Path) -> None:
    _write(copy, EXEMPTIONS, [{"operation": "rename_layer", "category": "help", "reason": "x"}])
    assert check(copy) == [
        "quality/agent-parity-exemptions.json: rename_layer is exempted but rename_layer "
        "reaches it; drop the dead exemption"
    ]


def test_an_exemption_for_no_operation_fails(copy: Path) -> None:
    _write(copy, EXEMPTIONS, [{"operation": "no_such_op", "category": "help", "reason": "x"}])
    assert check(copy) == [
        "quality/agent-parity-exemptions.json: no_such_op is exempted but is not an "
        "operation; drop the entry"
    ]


def test_a_resource_counts_as_reaching_an_operation(copy: Path) -> None:
    """``get_plant_lists`` is reached only through the resource garden://plant-lists."""
    path = copy / PKG / "agent_api/tools/resources.py"
    text = path.read_text(encoding="utf-8")
    old = 'providers.call("get_plant_lists")'
    assert old in text
    path.write_text(text.replace(old, "[]"), encoding="utf-8")
    errors = check(copy)
    assert len(errors) == 1
    assert "G4: the operation get_plant_lists has no tool" in errors[0]


# ------------------------------------------------------ against the base branch


def _baseline_text(entries: list[dict]) -> str:
    return json.dumps({"gui_only_parameters": entries})


def test_a_new_gui_only_parameter_fails_even_with_the_label() -> None:
    for labels in ([], [LABEL]):
        errors = compare_with_base(
            "[]", "[]", _baseline_text([]), _baseline_text([GUI_ONLY_ENTRY]), labels, "origin/master"
        )
        assert errors == [
            f"{BASELINE}: the GUI-only parameter 'delete_object.delete_contained_plants' is new "
            "against origin/master. The gui_only_parameters table only ever shrinks, whatever "
            "the labels: give the tool the parameter instead"
        ]


def test_a_reworded_gui_only_parameter_is_not_new() -> None:
    reworded = {**GUI_ONLY_ENTRY, "reason": "a better reason", "issue": "#826"}
    assert compare_with_base(
        "[]", "[]", _baseline_text([GUI_ONLY_ENTRY]), _baseline_text([reworded]), [],
        "origin/master",
    ) == []


def test_a_removed_gui_only_parameter_passes() -> None:
    assert compare_with_base(
        "[]", "[]", _baseline_text([GUI_ONLY_ENTRY]), _baseline_text([]), [], "origin/master"
    ) == []
