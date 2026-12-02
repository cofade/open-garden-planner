"""The #813 scaffolding has no callers left but itself (issue #826, part 1).

``AgentProviders``, the ``_agent_<x>`` / ``_do_agent_<x>`` shims on ``AgentHost`` and
their forwarders on ``GardenPlannerApp`` were kept while the tools moved onto the
operation dispatcher. #826 removes them in two pull requests: the tests first (they
call an operation through the dispatcher, ``tests/operation_calls.call_op``, or serve a
``stub_dispatcher``), then the deletion.

This file is the gate between the two. A test calls none of it; the only tests that
still name it are the ones whose subject IS the scaffolding, and they go with it. Every
reference, the shims' own definitions included, is counted file by file in
``quality/agent-scaffolding-baseline.json`` under the repository's never-raise rule (as
``quality/agent-parity-baseline.json``): a count above the file fails, a count below it
fails until the file is lowered, and the file may not rise over the base branch's. The
deletion pull request can only lower it; it ends with both sections empty.

Names are matched exactly (a definition, an attribute or a name in the syntax tree, not
a text pattern), so ``_agent_frost_alerts``, ``_agent_api_*`` widgets or
``_agent_engine``, which are not scaffolding, are never counted.
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

# Importing the agent host registers every operation module, so OPERATIONS is complete.
from open_garden_planner.app import agent_host as _agent_host  # noqa: F401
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

#: Shrink-only counts, file by file, in two sections. The deletion pull request lowers
#: them to nothing; no number may rise (see the module docstring).
BASELINE = "quality/agent-scaffolding-baseline.json"
SECTIONS = {"tests": ("tests",), "production": ("src", "scripts", "installer")}

#: The classes that carry the shims: a method with a shim's prefix on either must be a
#: name the gate knows, so a new ``_agent_<x>`` cannot slip past the counts.
SHIM_CLASSES = {
    "src/open_garden_planner/app/agent_host.py": "AgentHost",
    "src/open_garden_planner/app/application.py": "GardenPlannerApp",
}
_SHIM_PREFIXES = ("_agent_", "_do_agent_", "_resolve_agent_", "_clamp_agent_")

Counts = dict[str, dict[str, int]]


def _references(source: str) -> int:
    """How many definitions, attributes, names and imported names are scaffolding.

    A definition counts wherever it is (a method of any class, a function, a class): a
    shim left defined on ``AgentHost`` is scaffolding as much as a call of it.
    """
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            count += node.name in SCAFFOLDING
        elif isinstance(node, ast.Attribute):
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
            found = _references(path.read_text(encoding="utf-8"))
            if found:
                table[path.relative_to(ROOT).as_posix()] = found
    return dict(table)


def _counts() -> Counts:
    return {section: _table(*folders) for section, folders in SECTIONS.items()}


def _baseline(text: str) -> Counts:
    data = json.loads(text)
    return {section: dict(data.get(section, {})) for section in SECTIONS}


def _committed() -> Counts:
    return _baseline((ROOT / BASELINE).read_text(encoding="utf-8"))


def _rises(now: Counts, then: Counts) -> list[str]:
    """Every count in ``now`` above ``then`` (a file absent from ``then`` counts 0)."""
    return [
        f"{section}: {path}: {count} > {then[section].get(path, 0)}"
        for section, table in now.items()
        for path, count in sorted(table.items())
        if count > then[section].get(path, 0)
    ]


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git") or "git"
    return subprocess.run(  # fixed argv, no shell
        [git, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        check=False,
    )


def _base_baseline() -> Counts | None:
    """The baseline file at the merge base with ``origin/master`` (else ``master``),
    found as ``scripts/check_agent_parity.py`` finds its base; None when the base has
    no such file (the pull request that introduces it) or there is no git history."""
    for branch in ("origin/master", "master"):
        if _git("rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}").returncode:
            continue
        merge_base = _git("merge-base", "HEAD", branch)
        ref = merge_base.stdout.strip() if merge_base.returncode == 0 else branch
        shown = _git("show", f"{ref}:{BASELINE}")
        return _baseline(shown.stdout) if shown.returncode == 0 else None
    return None


def test_the_counts_are_the_committed_baseline() -> None:
    """Above the file: a test or production code took up the scaffolding again; never
    raise the file, call the operation (``call_op``) instead. Below it: lower the file
    (``python -m tests.unit.test_agent_scaffolding_retired --update-baseline``), so it
    always states the truth. Only the scaffolding's own tests may still name it."""
    now = _counts()
    committed = _committed()
    assert not _rises(now, committed), (
        "the scaffolding is used again; never raise the baseline", _rises(now, committed)
    )
    assert now == committed, f"lower {BASELINE} to the counts with --update-baseline"


def test_the_baseline_never_rises_above_the_base_branch() -> None:
    """The committed file itself may only shrink, compared with the merge base's file.
    There is nothing to compare in the pull request that introduces it."""
    base = _base_baseline()
    if base is not None:
        assert not _rises(_committed(), base), "a scaffolding count was raised over the base"


def test_every_shim_on_the_hosts_is_a_name_the_gate_knows() -> None:
    """A new ``_agent_<x>`` method on ``AgentHost`` or ``GardenPlannerApp`` would
    otherwise be counted nowhere."""
    for rel, class_name in SHIM_CLASSES.items():
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        cls = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        shims = {
            node.name for node in cls.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith(_SHIM_PREFIXES)
        }
        assert not shims - SCAFFOLDING, (class_name, sorted(shims - SCAFFOLDING))


def test_the_scan_sees_a_call_an_attribute_and_an_import() -> None:
    """The scan is live: each form a reference can take is counted, a look-alike is not."""
    assert _references(
        "from open_garden_planner.agent_api import AgentProviders\n"
        "window._do_agent_move_object('id', 1.0, 0.0)\n"
        "slot = window._agent_set_frost_alerts\n"
        "window._agent_frost_alerts = []\n"
        "window._agent_api_check.setChecked(True)\n"
    ) == 3


def test_the_scan_sees_a_leftover_shim_definition() -> None:
    """A deletion that removes every call but leaves a shim defined is caught: the
    definition itself counts, on any class, sync or async; a look-alike does not."""
    assert _references(
        "class AgentHost:\n"
        "    def _do_agent_move_object(self, item_id, dx, dy):\n"
        "        return None\n"
        "    async def _agent_undo(self):\n"
        "        return None\n"
        "    def _agent_api_port(self):\n"
        "        return 1\n"
        "class AgentProviders:\n"
        "    pass\n"
    ) == 3


def test_a_rise_is_reported_and_a_fall_is_not() -> None:
    then: Counts = {"tests": {"a.py": 2}, "production": {}}
    assert _rises({"tests": {"a.py": 1}, "production": {}}, then) == []
    assert _rises({"tests": {"a.py": 3}, "production": {}}, then) == ["tests: a.py: 3 > 2"]
    assert _rises({"tests": {}, "production": {"b.py": 1}}, then) == [
        "production: b.py: 1 > 0"
    ]


def _update_baseline() -> int:
    """Write the counts into the file, refusing any rise over it (never raise)."""
    path = ROOT / BASELINE
    data = json.loads(path.read_text(encoding="utf-8"))
    now = _counts()
    rises = _rises(now, _baseline(json.dumps(data)))
    if rises:
        print("refused, a count rose:\n  " + "\n  ".join(rises))
        return 1
    data.update(now)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["--update-baseline"]:
        raise SystemExit(
            "usage: python -m tests.unit.test_agent_scaffolding_retired --update-baseline"
        )
    raise SystemExit(_update_baseline())
