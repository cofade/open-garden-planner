"""The #813 scaffolding has no callers left but itself (issue #826, part 1).

``AgentProviders``, the ``_agent_<x>`` / ``_do_agent_<x>`` shims on ``AgentHost`` and
their forwarders on ``GardenPlannerApp`` were kept while the tools moved onto the
operation dispatcher. #826 removes them in two pull requests: the tests first (they
call an operation through the dispatcher, ``tests/operation_calls.call_op``, or serve a
``stub_dispatcher``), then the deletion.

This file is the gate between the two. A test calls none of it; the only tests that
still name it are the ones whose subject IS the scaffolding, and they go with it. Every
other reference is in production code and is pinned here exactly, file by file, so the
deletion pull request can only make the table smaller: it ends with both tables empty.
The comparison is equality, never "at most", so a stale entry fails too.

Names are matched exactly (an attribute or a name in the syntax tree, not a text
pattern), so ``_agent_frost_alerts``, ``_agent_api_*`` widgets or ``_agent_engine``,
which are not scaffolding, are never counted.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

from open_garden_planner.app import agent_host
from open_garden_planner.core.operations import OPERATIONS

#: It walks the repository (``tests/unit/test_guard_marker.py``).
pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]

#: The shims that call a shared helper of ``ui/operations/`` rather than an operation
#: (frozen at #826: after the deletion they no longer exist to be read from the class).
HELPER_SHIMS = frozenset({
    "_agent_apply_object_move", "_agent_bed_species_keys", "_agent_build_task_state",
    "_agent_concurrent_species_keys", "_agent_creation_target_layer",
    "_agent_document_items", "_agent_effective_soil", "_agent_execute_vertex_command",
    "_agent_global_target_id", "_agent_item_center", "_agent_item_constraints",
    "_agent_item_is_locked", "_agent_item_uuid", "_agent_known_species_keys",
    "_agent_linked_roof_ridge", "_agent_move_item_deltas", "_agent_object_type_name",
    "_agent_plan_date", "_agent_plan_families_before", "_agent_preflight_object_move",
    "_agent_reconcile_bed_membership_command", "_agent_reference_date",
    "_agent_refresh_soil_mismatches", "_agent_refuse_generated_task",
    "_agent_require_layer_name", "_agent_require_unique_items", "_agent_resolve_layer",
    "_agent_resolve_plant", "_agent_resolve_soil_bed", "_agent_resolve_vertex_item",
    "_agent_rotation_avoid_families", "_agent_set_frost_alerts", "_agent_soil_bed_ids",
    "_agent_soil_target", "_agent_species_records", "_agent_succession_plan_raw",
    "_agent_validate_vertex_point", "_agent_vertex_result", "_clamp_agent_items_to_canvas",
    "_do_agent_manual_task", "_resolve_agent_item", "_resolve_agent_read_item",
})

#: Each name a scaffolding reference may use.
SCAFFOLDING = (
    frozenset({f"_agent_{name}" for name in OPERATIONS})
    | frozenset({f"_do_agent_{name}" for name in OPERATIONS})
    | HELPER_SHIMS
    | {"AgentProviders"}
)

#: Tests whose subject is the scaffolding itself; deleted with it.
SCAFFOLDING_TESTS: dict[str, int] = {
    "tests/unit/test_agent_api_providers_call.py": 4,
    "tests/unit/test_agent_host_forwarders.py": 4,
}

#: Production references outside the shims' own definitions, as left by #826's first
#: pull request: the forwarders, the app's provider bundle, the frost-alert slot and
#: the adapter's own module. The deletion pull request empties this table.
PRODUCTION: dict[str, int] = {
    "src/open_garden_planner/agent_api/__init__.py": 1,
    "src/open_garden_planner/agent_api/providers.py": 3,
    "src/open_garden_planner/agent_api/server.py": 3,
    # Each tool module's ``register(r, providers: AgentProviders)``: import and annotation.
    "src/open_garden_planner/agent_api/tools/constraints.py": 2,
    "src/open_garden_planner/agent_api/tools/editing.py": 2,
    "src/open_garden_planner/agent_api/tools/files.py": 2,
    "src/open_garden_planner/agent_api/tools/garden.py": 2,
    "src/open_garden_planner/agent_api/tools/geometry.py": 2,
    "src/open_garden_planner/agent_api/tools/guilds.py": 2,
    "src/open_garden_planner/agent_api/tools/history.py": 2,
    "src/open_garden_planner/agent_api/tools/layers.py": 2,
    "src/open_garden_planner/agent_api/tools/libraries.py": 2,
    "src/open_garden_planner/agent_api/tools/network.py": 2,
    "src/open_garden_planner/agent_api/tools/objects.py": 2,
    "src/open_garden_planner/agent_api/tools/plan.py": 2,
    "src/open_garden_planner/agent_api/tools/plan_data.py": 2,
    "src/open_garden_planner/agent_api/tools/plan_setup.py": 2,
    "src/open_garden_planner/agent_api/tools/prompts.py": 2,
    "src/open_garden_planner/agent_api/tools/properties.py": 2,
    "src/open_garden_planner/agent_api/tools/render.py": 2,
    "src/open_garden_planner/agent_api/tools/resources.py": 2,
    "src/open_garden_planner/agent_api/tools/selection.py": 2,
    "src/open_garden_planner/agent_api/tools/settings.py": 2,
    "src/open_garden_planner/agent_api/tools/sun_clock.py": 2,
    "src/open_garden_planner/agent_api/tools/view3d.py": 2,
    "src/open_garden_planner/agent_api/tools/view_state.py": 2,
    "src/open_garden_planner/app/agent_host.py": 53,
    "src/open_garden_planner/app/application.py": 128,
}

_SHIM_PREFIXES = ("_agent_", "_do_agent_", "_resolve_agent_", "_clamp_agent_")


def _references(path: Path) -> int:
    """How many attributes, names and imported names in ``path`` are scaffolding."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            count += node.attr in SCAFFOLDING
        elif isinstance(node, ast.Name):
            count += node.id in SCAFFOLDING
        elif isinstance(node, ast.ImportFrom):
            count += sum(alias.name in SCAFFOLDING for alias in node.names)
    return count


def _table(*folders: str) -> dict[str, int]:
    table: Counter[str] = Counter()
    for folder in folders:
        for path in sorted((ROOT / folder).rglob("*.py")):
            found = _references(path)
            if found:
                table[path.relative_to(ROOT).as_posix()] = found
    return dict(table)


def test_no_test_calls_the_scaffolding() -> None:
    """A test reaches an operation through the dispatcher (``call_op``) or serves a
    ``stub_dispatcher``; only the scaffolding's own tests still name it."""
    assert _table("tests") == SCAFFOLDING_TESTS


def test_production_references_are_exactly_the_ones_left_for_the_deletion() -> None:
    """Lower an entry when a reference goes; the deletion pull request ends at ``{}``."""
    assert _table("src", "scripts", "installer") == PRODUCTION


def test_every_shim_on_the_agent_host_is_a_name_the_gate_knows() -> None:
    """A new ``_agent_<x>`` method would otherwise slip past both tables."""
    tree = ast.parse(Path(agent_host.__file__).read_text(encoding="utf-8"))
    host = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "AgentHost"
    )
    shims = {
        node.name for node in host.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith(_SHIM_PREFIXES)
    }
    assert not shims - SCAFFOLDING


def test_the_scan_sees_a_call_an_attribute_and_an_import(tmp_path: Path) -> None:
    """The scan is live: each form a reference can take is counted, a look-alike is not."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from open_garden_planner.agent_api import AgentProviders\n"
        "window._do_agent_move_object('id', 1.0, 0.0)\n"
        "slot = window._agent_set_frost_alerts\n"
        "window._agent_frost_alerts = []\n"
        "window._agent_api_check.setChecked(True)\n",
        encoding="utf-8",
    )
    assert _references(sample) == 3
