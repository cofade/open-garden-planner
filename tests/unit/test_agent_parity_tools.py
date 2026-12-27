"""Gate G4: every operation has a tool and every tool has an operation (#814, ADR-084).

Three kinds of test:

- the gate on the real repository passes, and its static scan is not blind: it
  equals the live registrar's tool list and ``core.operations.OPERATIONS``, names
  and parameters, so an ``ast`` reading that drifts from the runtime fails here;
- one planted violation per rule, in the shared copy of the package from
  ``test_agent_parity.py``, fails with its exact message;
- the parameter rule: unknown names and missing required parameters fail, an
  optional parameter a tool leaves out passes (no exemption table, ADR-084 #814
  addendum).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from scripts import agent_parity_tools as g4
from scripts.check_agent_parity import EXEMPTIONS, check

from tests.unit import test_agent_parity as base

pytestmark = pytest.mark.guard

PKG = base.PKG
REPO = base.REPO
plant = base.plant


@pytest.fixture(scope="module")
def _copy_state(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, set]:
    return base.shared_copy(tmp_path_factory)


@pytest.fixture
def copy(_copy_state: tuple[Path, dict, set]) -> Iterator[Path]:
    """The package copy of ``test_agent_parity.py``, restored after every test."""
    root, state, directories = _copy_state
    yield root
    base.restore(root, state, directories)


def _write(root: Path, rel: str, data: Any) -> None:
    (root / rel).write_text(json.dumps(data, indent=2), encoding="utf-8")


def _plant_exemptions(root: Path, *planted: dict[str, str]) -> None:
    """Write the planted entries BESIDE the real ones, so a test sees only its own violation."""
    real = json.loads((root / EXEMPTIONS).read_text(encoding="utf-8"))
    _write(root, EXEMPTIONS, [*real, *planted])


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
    from open_garden_planner.agent_api.providers import stub_dispatcher
    from open_garden_planner.agent_api.server import build_server

    mcp = build_server(stub_dispatcher(), writes_enabled=True, write_token="tok")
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
        assert decl.effect == OPERATIONS[name].effect, name


def test_the_delete_object_gap_is_closed_by_the_tool_passing_the_parameter() -> None:
    """#1252 closed #817's gap: ``delete_object``'s optional ``delete_contained_plants``
    is passed by its tool. G4 allows an optional parameter to be left out, so this test
    is what pins that this one is NOT left out."""
    surface = g4.scan_surface(REPO)
    params = {p.name: p.has_default for p in surface.operations["delete_object"].params}
    assert params.get("delete_contained_plants") is True
    calls = [
        call for handler in surface.tools() for call in handler.calls
        if call.operation == "delete_object"
    ]
    assert calls, "no tool reaches delete_object"
    for call in calls:
        assert "item_id" in call.keywords, call.keywords
        assert "delete_contained_plants" in call.keywords, (
            "delete_object's tool must pass delete_contained_plants (#1252)"
        )


def test_no_tool_passes_the_polyline_only_snap_contexts() -> None:
    """#1259: ``snap_contexts`` is the drawing tools' reach, never an agent's.

    It is listed in ``GUI_ONLY_KWARGS`` (#1176 P1-10), so G4 catches a tool that
    passes it; this test is the direct guard on create_object's tool calls.
    """
    surface = g4.scan_surface(REPO)
    calls = [
        call for handler in surface.tools() for call in handler.calls
        if call.operation == "create_object"
    ]
    assert calls, "no tool reaches create_object"
    assert all("snap_contexts" not in call.keywords for call in calls), (
        "a tool passes create_object's GUI-only snap_contexts"
    )
    assert all("gallery_category" not in call.keywords for call in calls), (
        "a tool passes create_object's GUI-only gallery_category"
    )
    assert all("item_type" not in call.keywords for call in calls), (
        "a tool passes create_object's GUI-only item_type"
    )


def test_no_tool_passes_the_panel_only_resize_keyword() -> None:
    """#1255: ``panel_edit`` is the Properties panel's reach, never an agent's.

    Like ``snap_contexts`` it is listed in ``GUI_ONLY_KWARGS`` (#1176 P1-10), so G4
    catches a tool that passes it; this test is the direct guard on move_object's and
    resize_object's tool calls.
    """
    surface = g4.scan_surface(REPO)
    calls = [
        call for handler in surface.tools() for call in handler.calls
        if call.operation == "resize_object"
    ]
    assert calls, "no tool reaches resize_object"
    assert all("panel_edit" not in call.keywords for call in calls), (
        "a tool passes resize_object's GUI-only panel_edit"
    )
    move_calls = [
        call for handler in surface.tools() for call in handler.calls
        if call.operation == "move_object"
    ]
    assert move_calls, "no tool reaches move_object"
    assert all("clamp_to_canvas" not in call.keywords for call in move_calls), (
        "a tool passes move_object's GUI-only clamp_to_canvas"
    )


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
        "skill); only the owner may exempt it, in quality/agent-parity-exemptions.json",
        f"{PKG}/ui/operations/probe.py:4: G4: the operation lonely_operation has "
        "parameter(s) item_id that no tool passes and GUI_ONLY_KWARGS does not list. Fix: "
        "pass each one from its MCP tool if an agent may set it, or list it in "
        f"{PKG}/core/operations.py GUI_ONLY_KWARGS with its reason (the list is label-gated)",
    ]


def test_an_exempted_operation_without_a_tool_passes(copy: Path) -> None:
    plant(copy, "ui/operations/probe.py", (
        "from open_garden_planner.core.operations import operation\n\n"
        "@operation(domain='probe', effect='view', gate='open', undo='not_undoable',"
        " reason='x')\n"
        "def show_about(ctx) -> dict:\n"
        "    return {}\n"
    ))
    _plant_exemptions(copy, {"operation": "show_about", "category": "help", "reason": "About"})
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


def test_an_optional_parameter_left_out_passes(copy: Path) -> None:
    """A tool that leaves an optional parameter out is allowed (ADR-084 #814 addendum)."""
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('delete_object', item_id=item_id)"
    ))
    assert check(copy) == []


def test_a_misspelt_optional_parameter_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('delete_object', item_id=item_id, "
        "delete_contained_plant=True)"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool passes delete_contained_plant= to "
        "delete_object, which has no such parameter"
    ]


def test_a_dead_exemption_fails(copy: Path) -> None:
    _plant_exemptions(copy, {"operation": "rename_layer", "category": "help", "reason": "x"})
    assert check(copy) == [
        "quality/agent-parity-exemptions.json: rename_layer is exempted but rename_layer "
        "reaches it; drop the dead exemption"
    ]


def test_an_exemption_for_no_operation_fails(copy: Path) -> None:
    _plant_exemptions(copy, {"operation": "no_such_op", "category": "help", "reason": "x"})
    assert check(copy) == [
        "quality/agent-parity-exemptions.json: no_such_op is exempted but is not an "
        "operation; drop the entry"
    ]


def test_the_gui_only_table_is_read_and_every_name_is_taken_somewhere() -> None:
    """#826 group B: G4 reads ``GUI_ONLY_KWARGS`` from the source (the one list), and each
    name in it is a keyword an operation takes (``prompts`` is ``CanvasView.set_active_tool``'s,
    the GUI's arming switch an operation never sets)."""
    from open_garden_planner.core.operations import GUI_ONLY_KWARGS

    surface = g4.scan_surface(REPO)
    assert surface.gui_only == frozenset(GUI_ONLY_KWARGS)
    taken = {p.name for spec in surface.operations.values() for p in spec.params}
    assert set(GUI_ONLY_KWARGS) - taken == {"prompts"}
    # every one has a default: the tool's call, which leaves it out, still binds
    for spec in surface.operations.values():
        assert all(p.has_default for p in spec.params if p.name in GUI_ONLY_KWARGS), spec.name


def test_a_tool_passing_a_gui_only_keyword_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('set_objects_layer', item_ids=[item_id], layer_id='x', "
        "onto_locked=True)"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool passes the GUI-only onto_locked= "
        f"to set_objects_layer. Fix: drop it; the GUI keeps that reach, an agent never gets "
        f"it ({PKG}/core/operations.py GUI_ONLY_KWARGS)"
    ]


def test_a_tool_spreading_kwargs_into_a_gui_only_operation_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('set_objects_layer', **{'item_ids': [item_id]})"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: probe_tool spreads arguments into "
        "set_objects_layer, which takes the GUI-only allow_journal_pin, onto_locked; the gate "
        "cannot read what it passes. Fix: pass each argument by name"
    ]


def test_a_missing_gui_only_table_fails(copy: Path) -> None:
    path = copy / PKG / "core/operations.py"
    text = path.read_text(encoding="utf-8")
    assert "GUI_ONLY_KWARGS: dict[str, str] = {" in text
    path.write_text(text.replace("GUI_ONLY_KWARGS: dict", "GUI_ONLY_RENAMED: dict"),
                    encoding="utf-8")
    assert check(copy) == [
        f"{PKG}/core/operations.py: G4: GUI_ONLY_KWARGS not found; the GUI-only rule cannot run"
    ]


# ------------------------------------------ #1176 P1-10: every parameter accounted for


def _plant_sparkle_parameter(root: Path) -> None:
    """Add ``sparkle: bool = False`` to ``reorder_layers``' signature and body."""
    path = root / PKG / "ui/operations/layers.py"
    text = path.read_text(encoding="utf-8")
    old = "def reorder_layers(ctx: OpContext, *, layer_ids: list[str]) -> dict[str, Any]:"
    new = (
        "def reorder_layers(ctx: OpContext, *, layer_ids: list[str], "
        "sparkle: bool = False) -> dict[str, Any]:"
    )
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_an_operation_parameter_no_tool_passes_or_lists_fails(copy: Path) -> None:
    """#1176 P1-10 route G4-b: a new optional parameter with no tool and no listing."""
    _plant_sparkle_parameter(copy)
    line = g4.scan_surface(copy).operations["reorder_layers"].line
    assert check(copy) == [
        f"{PKG}/ui/operations/layers.py:{line}: G4: the operation reorder_layers has "
        "parameter(s) sparkle that no tool passes and GUI_ONLY_KWARGS does not list. Fix: "
        "pass each one from its MCP tool if an agent may set it, or list it in "
        f"{PKG}/core/operations.py GUI_ONLY_KWARGS with its reason (the list is label-gated)"
    ]


def test_listing_the_parameter_in_gui_only_kwargs_with_its_reason_passes(copy: Path) -> None:
    _plant_sparkle_parameter(copy)
    path = copy / PKG / "core/operations.py"
    text = path.read_text(encoding="utf-8")
    old = 'GUI_ONLY_KWARGS: dict[str, str] = {\n'
    assert old in text
    path.write_text(text.replace(old, old + '    "sparkle": "reorder_layers: a GUI-only test",\n', 1),
                    encoding="utf-8")
    assert check(copy) == []


def test_a_tool_passing_the_parameter_passes_the_completeness_check(copy: Path) -> None:
    _plant_sparkle_parameter(copy)
    path = copy / PKG / "agent_api/tools/layers.py"
    text = path.read_text(encoding="utf-8")
    old = 'lambda: providers.call("reorder_layers", layer_ids=layer_ids)'
    assert old in text
    path.write_text(
        text.replace(old, 'lambda: providers.call("reorder_layers", layer_ids=layer_ids, '
                          "sparkle=True)", 1),
        encoding="utf-8",
    )
    assert check(copy) == []


def test_a_gui_only_kwargs_entry_needs_a_reason(copy: Path) -> None:
    path = copy / PKG / "core/operations.py"
    text = path.read_text(encoding="utf-8")
    old = '"onto_locked": "set_objects_layer: the layer menus list a locked target layer too",'
    assert old in text
    path.write_text(text.replace(old, '"onto_locked": "",', 1), encoding="utf-8")
    assert check(copy) == [
        f"{PKG}/core/operations.py: G4: GUI_ONLY_KWARGS entry 'onto_locked' needs a "
        "non-empty reason string"
    ]


def test_an_exempt_operation_needs_no_tool_parameter(copy: Path) -> None:
    """The two security-exempt operations take parameters no tool passes; the real
    repository check passes because an exempted operation is skipped. Plant one more
    exempted operation with a parameter and prove it is skipped too."""
    plant(copy, "ui/operations/probe.py", (
        "from open_garden_planner.core.operations import operation\n\n"
        "@operation(domain='probe', effect='network', gate='write_token',"
        " undo='not_undoable', reason='network')\n"
        "def probe_network(ctx, *, address: str) -> dict:\n"
        "    return {}\n"
    ))
    _plant_exemptions(copy, {"operation": "probe_network", "category": "security",
                             "reason": "test only"})
    assert check(copy) == []


def test_a_required_parameter_cannot_be_filled_only_with_a_literal(copy: Path) -> None:
    path = copy / PKG / "agent_api/tools/layers.py"
    text = path.read_text(encoding="utf-8")
    old = 'providers.call("reorder_layers", layer_ids=layer_ids)'
    assert old in text
    path.write_text(text.replace(old, 'providers.call("reorder_layers", layer_ids=[])'),
                    encoding="utf-8")
    [error] = check(copy)
    assert "required parameter reorder_layers.layer_ids receives only one fixed literal" in error


def test_a_call_spreading_kwargs_fails(copy: Path) -> None:
    plant(copy, "agent_api/tools/probe.py", TOOL_MODULE.format(
        body="return providers.call('rename_layer', **{'colour': item_id})"
    ))
    [error] = check(copy)
    assert "spreads arguments into rename_layer" in error


def test_a_resource_reaching_a_write_operation_fails(copy: Path) -> None:
    """A resource or prompt may only read; ``rename_layer`` is a plan write."""
    plant(copy, "agent_api/tools/probe.py", (
        "async def register(r, providers):\n"
        "    @r.resource('garden://probe')\n"
        "    async def probe_resource() -> dict:\n"
        "        return providers.call('rename_layer', layer_id='x', name='y')\n"
    ))
    assert check(copy) == [
        f"{PKG}/agent_api/tools/probe.py:4: G4: the resource garden://probe reaches the "
        "operation rename_layer, whose effect is 'plan_write'. Fix: only a tool may reach an "
        "operation that changes something; a resource or prompt may only read"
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
