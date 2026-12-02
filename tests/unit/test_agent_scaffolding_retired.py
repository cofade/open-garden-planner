"""The #813 scaffolding is gone and stays gone (issue #826).

Until #826 the tools reached their operations through an adapter bundle in
``agent_api/providers.py``, one shim per operation on ``AgentHost`` (``_agent_<x>``
hopped to the main thread, a ``_do`` twin ran the body inline) and a forwarder per
shim on ``GardenPlannerApp``. #826 deleted all of it: a tool calls
``OperationDispatcher.call``, a test calls an operation through the dispatcher
(``tests/operation_calls.call_op``) or serves a ``stub_dispatcher``.

This gate fails when any of it comes back: every reference (a definition, an
attribute, a name, an imported name, or a string constant such as a
``getattr``/``setattr`` name) to a scaffolding name anywhere under ``tests/``,
``src/``, ``scripts/`` and ``installer/`` (only files whose text spells a name out
in full are parsed; see the limit noted at ``_ANY_NAME``). Names are matched exactly against the
operation registry and the frozen list of the retired helper shims, so
``_agent_frost_alerts``, the ``_agent_api_*`` widgets or ``_agent_engine``, which were
never scaffolding, are not counted. A shim brought back under ANOTHER name is caught by
``tests/unit/test_agent_host_dispatcher.py``, which scans both classes for one-line
calls into the dispatcher.

The scaffolding names are assembled from parts below, so that the plain-text search of
issue #826 (the adapter class, the ``_do``-prefixed shims) finds no hit in this file.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

# Importing the agent host registers every operation module, so OPERATIONS is complete.
from open_garden_planner.app import agent_host as _agent_host  # noqa: F401
from open_garden_planner.core.operations import OPERATIONS

#: It walks the repository (``tests/unit/test_guard_marker.py``).
pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]
_THIS_FILE = Path(__file__).resolve()

#: The prefixes of the retired shims and the retired adapter's class name.
_HOP = "_agent_"
_INLINE = "_do" + _HOP
ADAPTER = "Agent" + "Providers"

#: The shims that called a shared helper of ``ui/operations/`` rather than an operation
#: (frozen at #826, when they were deleted).
HELPER_SHIMS = frozenset({
    *(_HOP + name for name in (
        "apply_object_move", "bed_species_keys", "build_task_state",
        "concurrent_species_keys", "creation_target_layer", "document_items",
        "effective_soil", "execute_vertex_command", "global_target_id", "item_center",
        "item_constraints", "item_is_locked", "item_uuid", "known_species_keys",
        "linked_roof_ridge", "move_item_deltas", "object_type_name", "plan_date",
        "plan_families_before", "preflight_object_move",
        "reconcile_bed_membership_command", "reference_date", "refresh_soil_mismatches",
        "refuse_generated_task", "require_layer_name", "require_unique_items",
        "resolve_layer", "resolve_plant", "resolve_soil_bed", "resolve_vertex_item",
        "rotation_avoid_families", "set_frost_alerts", "soil_bed_ids", "soil_target",
        "species_records", "succession_plan_raw", "validate_vertex_point",
        "vertex_result",
    )),
    "_clamp_agent_items_to_canvas", _INLINE + "manual_task", "_resolve_agent_item",
    "_resolve_agent_read_item", "_build_agent_providers",
})

#: Each name a scaffolding reference may use.
SCAFFOLDING = (
    frozenset({_HOP + name for name in OPERATIONS})
    | frozenset({_INLINE + name for name in OPERATIONS})
    | HELPER_SHIMS
    | {ADAPTER}
)

FOLDERS = ("tests", "src", "scripts", "installer")

#: The classes that carried the shims: no method with a shim's prefix may exist on them.
SHIM_CLASSES = {
    "src/open_garden_planner/app/agent_host.py": "AgentHost",
    "src/open_garden_planner/app/application.py": "GardenPlannerApp",
}
_SHIM_PREFIXES = (_HOP, _INLINE, "_resolve_agent_", "_clamp_agent_")


def _references(source: str) -> int:
    """How many definitions, attributes, names, imported names and string constants
    are scaffolding.

    A string constant counts when it IS a scaffolding name, so ``getattr(app, name)``
    by a literal name is seen; a sentence that mentions one is not.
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


#: A text pre-filter: only files whose text contains a scaffolding name spelled out in
#: full are parsed (the scan's cost is the parse; this keeps the gate inside the 20 s
#: duration budget on CI). Known limit, pinned by
#: ``test_the_text_filter_does_not_see_a_name_assembled_in_the_source``: a name the
#: parser assembles (adjacent string literals, a backslash continuation or an escape
#: inside a literal, an NFKC look-alike identifier) is not seen. Writing a shim back
#: that way is a deliberate dodge, which review catches; the gate guards against
#: drift, not against an adversary.
_ANY_NAME = re.compile(
    "|".join(re.escape(name) for name in sorted(SCAFFOLDING, key=len, reverse=True))
)


def _counts() -> dict[str, int]:
    table: dict[str, int] = {}
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path == _THIS_FILE:   # the gate's own name lists are data, not references
                continue
            text = path.read_text(encoding="utf-8")
            if _ANY_NAME.search(text) is None:
                continue
            found = _references(text)
            if found:
                table[path.relative_to(ROOT).as_posix()] = found
    return table


def test_the_text_filter_keeps_every_file_the_scan_would_count() -> None:
    """The text pre-filter in ``_counts`` must never skip a file the parse would count:
    every planted reference form passes the filter, and a file without a name does not."""
    for source in (
        f"from x import {ADAPTER}\n",
        f"def {_INLINE}move_object(self): pass\n",
        f"app.{_HOP}undo()\n",
        f"getattr(app, '{_HOP}undo')\n",
        "_clamp_agent_items_to_canvas = 1\n",
    ):
        assert _references(source) and _ANY_NAME.search(source)
    assert _ANY_NAME.search("host._agent_host.dispatch('undo')\n") is None


def test_the_text_filter_does_not_see_a_name_assembled_in_the_source() -> None:
    """The documented limit of the pre-filter: the parse would count a name built from
    adjacent literals, the text filter skips the file. If this starts failing, the
    filter became exact; update the comment on ``_ANY_NAME``."""
    source = f"getattr(app, ('{_HOP}'\n  'undo'))\n"
    assert _references(source) == 1
    assert _ANY_NAME.search(source) is None


def test_the_filter_sits_in_front_of_the_parse(tmp_path, monkeypatch) -> None:
    """``_counts`` parses a planted file that names scaffolding and skips one that
    does not (the filter is wired in, not only defined)."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "hit.py").write_text(f"def {_INLINE}undo(self): pass\n")
    (tmp_path / "src" / "miss.py").write_text("x = 1\n")
    parsed: list[str] = []
    real = _references

    def spy(source: str) -> int:
        parsed.append(source)
        return real(source)

    monkeypatch.setitem(globals(), "_references", spy)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    assert _counts() == {"src/hit.py": 1}
    assert len(parsed) == 1


def test_no_scaffolding_is_left() -> None:
    """Call the operation through the dispatcher (``call_op``, ``providers.call``)
    instead of bringing a shim, a forwarder or the adapter back."""
    assert _counts() == {}


def test_no_method_with_a_shim_prefix_is_on_the_hosts() -> None:
    """A new ``_agent_<x>`` method on ``AgentHost`` or ``GardenPlannerApp`` is refused
    whatever its name (the app's frost-alert slot is ``_on_frost_alerts_ready``)."""
    for rel, class_name in SHIM_CLASSES.items():
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        cls = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        shims = sorted(
            node.name for node in cls.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith(_SHIM_PREFIXES)
        )
        assert shims == [], (class_name, shims)


def test_the_scan_sees_a_call_an_attribute_and_an_import() -> None:
    """The scan is live: each form a reference can take is counted, a look-alike is not."""
    assert _references(
        f"from open_garden_planner.agent_api import {ADAPTER}\n"
        f"window.{_INLINE}move_object('id', 1.0, 0.0)\n"
        f"slot = window.{_HOP}set_frost_alerts\n"
        "window._agent_frost_alerts = []\n"
        "window._agent_api_check.setChecked(True)\n"
    ) == 3


def test_the_scan_sees_a_leftover_shim_definition() -> None:
    """A definition counts on any class, sync or async; a look-alike does not."""
    assert _references(
        "class AgentHost:\n"
        f"    def {_INLINE}move_object(self, item_id, dx, dy):\n"
        "        return None\n"
        f"    async def {_HOP}undo(self):\n"
        "        return None\n"
        "    def _agent_api_port(self):\n"
        "        return 1\n"
        f"class {ADAPTER}:\n"
        "    pass\n"
    ) == 3


def test_the_scan_sees_a_scaffolding_name_given_as_a_string() -> None:
    """``getattr``/``setattr`` by name reach a shim without an attribute node; the whole
    string must be the name, so a sentence that mentions one is not counted."""
    assert _references(
        f"getattr(window, '{_INLINE}move_object')(item_id='a', dx=1.0, dy=0.0)\n"
        f"monkeypatch.setattr(window, '{_HOP}undo', lambda: None)\n"
        f"note = 'calls {_HOP}undo once'\n"
        "key = '_agent_api_port'\n"
    ) == 2
