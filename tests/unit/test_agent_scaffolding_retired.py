"""The #813 scaffolding has no callers left but itself (issue #826, part 1).

``AgentProviders``, the ``_agent_<x>`` / ``_do_agent_<x>`` shims on ``AgentHost`` and
their forwarders on ``GardenPlannerApp`` were kept while the tools moved onto the
operation dispatcher. #826 removes them in two pull requests: the tests first (they
call an operation through the dispatcher, ``tests/operation_calls.call_op``, or serve a
``stub_dispatcher``), then the deletion.

This file is the gate between the two, and it is transitional. A test calls none of
the scaffolding; the only tests that still name it are the ones whose subject IS the
scaffolding, and they go with it. Every reference (a definition, an attribute, a name,
an imported name, or a string constant such as a ``getattr``/``setattr`` name) is
counted file by file in ``quality/agent-scaffolding-baseline.json`` under the
repository's never-raise rule: a count above the file fails, and a count below it fails
until the file is lowered.

**The deletion pull request's obligation:** replace the equality-with-baseline check by
a hard ``assert _counts() == {"tests": {}, "production": {}}`` and delete the JSON file.
Until then the baseline only shrinks.

**Limits, for the deletion pull request's reviewer.** Names are matched exactly against
the operation registry and a frozen helper list, so ``_agent_frost_alerts``,
``_agent_api_*`` widgets or ``_agent_engine``, which are not scaffolding, are never
counted; but a shim RENAMED to a name outside that set is not counted either (the host
classes' prefix check catches only the usual prefixes on ``AgentHost`` and
``GardenPlannerApp``), and only ``tests/``, ``src/``, ``scripts/`` and ``installer/``
are scanned. The comparison of the file with the base branch's copy runs only where
``origin/master`` or ``master`` exists (locally, or a full clone); CI's shallow test
shards have neither, and there the comparison does not run.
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
_THIS_FILE = Path(__file__).resolve()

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
#: name the gate knows (a renamed shim without such a prefix is not seen; see above).
SHIM_CLASSES = {
    "src/open_garden_planner/app/agent_host.py": "AgentHost",
    "src/open_garden_planner/app/application.py": "GardenPlannerApp",
}
_SHIM_PREFIXES = ("_agent_", "_do_agent_", "_resolve_agent_", "_clamp_agent_")

Counts = dict[str, dict[str, int]]


def _references(source: str) -> int:
    """How many definitions, attributes, names, imported names and string constants
    are scaffolding.

    A definition counts wherever it is (a method of any class, a function, a class): a
    shim left defined on ``AgentHost`` is scaffolding as much as a call of it. A string
    constant counts when it IS a scaffolding name, so ``getattr(app, "_do_agent_x")``
    and ``setattr`` by name are seen (a docstring that mentions one in a sentence is
    not, since the whole string must be the name).
    """
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            count += node.name in SCAFFOLDING
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            count += node.value in SCAFFOLDING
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
            if path == _THIS_FILE:   # the gate's own name lists are data, not references
                continue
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


#: What :func:`_base_baseline` found besides a file: the base is there but has no
#: baseline file (the pull request that introduces it), or there is no base to read.
NO_FILE = "no file"
UNAVAILABLE = "unavailable"


def _base_baseline() -> Counts | str:
    """The baseline file at the merge base with ``origin/master`` (else ``master``).

    :data:`NO_FILE` when that commit has no such file; :data:`UNAVAILABLE` when neither
    branch exists in this checkout (CI's shallow test shards) or git cannot run.
    """
    for branch in ("origin/master", "master"):
        try:
            if _git("rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}").returncode:
                continue
        except OSError:
            return UNAVAILABLE
        merge_base = _git("merge-base", "HEAD", branch)
        ref = merge_base.stdout.strip() if merge_base.returncode == 0 else branch
        if _git("cat-file", "-e", f"{ref}:{BASELINE}").returncode != 0:
            return NO_FILE
        shown = _git("show", f"{ref}:{BASELINE}")
        return _baseline(shown.stdout) if shown.returncode == 0 else UNAVAILABLE
    return UNAVAILABLE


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

    This comparison runs ONLY where ``origin/master`` or ``master`` exists (locally, or
    a full clone). In CI's shallow test shards neither exists and the test passes
    without comparing anything; the deletion pull request removes the file altogether.
    The pull request that introduces the file has no base file to compare with.
    """
    base = _base_baseline()
    if isinstance(base, str):
        assert base in (NO_FILE, UNAVAILABLE), base
        print(
            "agent-scaffolding baseline: not compared with the base branch "
            f"({'the base has no baseline file' if base == NO_FILE else 'no origin/master or master in this checkout'})"
        )
        return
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


def test_the_scan_sees_a_scaffolding_name_given_as_a_string() -> None:
    """``getattr``/``setattr`` by name reach a shim without an attribute node; the whole
    string must be the name, so a sentence that mentions one is not counted."""
    assert _references(
        "getattr(window, '_do_agent_move_object')(item_id='a', dx=1.0, dy=0.0)\n"
        "monkeypatch.setattr(window, '_agent_undo', lambda: None)\n"
        "note = 'calls _agent_undo once'\n"
        "key = '_agent_api_port'\n"
    ) == 2


def test_the_base_lookup_says_which_case_it_met() -> None:
    """A base without the file and no base at all are told apart, never mixed up."""
    base = _base_baseline()
    assert isinstance(base, dict) or base in (NO_FILE, UNAVAILABLE), base


def test_a_checkout_without_the_base_branch_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CI's shallow shards: no ``origin/master``, no ``master``. Unavailable, not "no
    file", so the message cannot claim the base was read."""
    def no_branches(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(args), 1, "", "")

    monkeypatch.setattr(sys.modules[__name__], "_git", no_branches)
    assert _base_baseline() == UNAVAILABLE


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
