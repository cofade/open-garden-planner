"""What a parity scenario is, and the runner that applies the generic assertions (G5).

A scenario module ``tests/parity/scenarios/<domain>.py`` holds ``SCENARIOS``, a dict
from tool name to :class:`Scenario`. A scenario states only what is particular to
its tool: the set-up, the arguments of the call, the checks on the outcome, and the
refusals it declares. :func:`run_scenario` adds every assertion the operation's
declaration implies (see ``tests/parity/harness.py``), so a scenario author cannot
forget the undo and redo proof.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.parity.harness import Harness, Result, plan_diff

#: Not-undoable operations that replace or write the document itself: their plan
#: changes are the point, not a hidden plan edit (#1177 P2 #8). `save_plan` prunes stale
#: prices; `create_season` links the new season file into the plan.
DOCUMENT_BOUNDARY_TOOLS = frozenset({"save_plan", "create_season"})

#: The values a set-up stores for the call: ``bag["bed"]`` is an object id, and so on.
Bag = dict[str, Any]
Args = Mapping[str, Any] | Callable[[Bag], Mapping[str, Any]]
SetUp = Callable[[Harness, Bag], None]
Check = Callable[[Harness, Bag, Result], None]


@dataclass(frozen=True)
class Refusal:
    """A call the tool must refuse, leaving the plan and the undo stack untouched.

    ``setup`` replaces the scenario's set-up for this refusal (a fresh plan first
    either way); ``match`` is a distinctive phrase of the operation's refusal sentence
    (never a bare word or the echoed argument, which a schema error or a crash would
    also contain). ``redo`` runs the refusal with one step on the redo stack
    (``Harness.seed_redo``), so a refusal that clears it fails; every domain with
    refusals has at least one such refusal.
    """

    args: Args
    match: str
    setup: SetUp | None = None
    redo: bool = False


@dataclass(frozen=True)
class Variant:
    """A further successful call of the same tool, from its own set-up, with the
    same generic assertions as the main call (a bed with plants, a building with
    its ridge: the cases where one undo step is easiest to get wrong)."""

    args: Args
    setup: SetUp | None = None
    check: Check | None = None


@dataclass(frozen=True)
class Scenario:
    """One tool's proof. ``call`` is None only when the tool cannot succeed in the
    test environment at all (``render_3d_view`` under the offscreen platform);
    ``why`` then says so and the refusals carry the proof."""

    call: Args | None
    setup: SetUp | None = None
    check: Check | None = None
    refusals: tuple[Refusal, ...] = ()
    why: str = ""
    variants: tuple[Variant, ...] = ()

    def __post_init__(self) -> None:
        if self.call is None and not (self.why and self.refusals):
            raise ValueError("a scenario without a successful call needs why= and refusals")


def resolve(args: Args, bag: Bag) -> dict[str, Any]:
    return dict(args(bag) if callable(args) else args)


def _prepare(h: Harness, setup: SetUp | None) -> Bag:
    h.reset()
    bag: Bag = {"files": h.files}
    if setup is not None:
        setup(h, bag)
    return bag


def _same(h: Harness, before: dict[str, Any], what: str) -> None:
    now = h.plan()
    if now != before:  # not `assert ==`: pytest's diff of two whole plans is very slow
        raise AssertionError(f"{what}; the plan differs at: {plan_diff(before, now)}")


def run_scenario(
    h: Harness, tool: str, scenario: Scenario, dispatched: set[str] | None = None
) -> list[str]:
    """Run ``scenario`` for ``tool``; return the Command classes its call pushed.

    ``dispatched``, when given, receives the operations the successful call ran."""
    observed: set[str] = set()
    for index, refusal in enumerate(scenario.refusals):
        bag = _prepare(h, refusal.setup or scenario.setup)
        if refusal.redo:
            h.seed_redo()
        before, depth, stacks = h.plan(), h.depth(), h.stacks()
        result = h.call(tool, resolve(refusal.args, bag))
        where = f"{tool} refusal {index} ({refusal.match!r})"
        assert result.is_error, f"{where}: the call succeeded: {result.data}"
        assert refusal.match in result.text, f"{where}: refused with {result.text!r}"
        assert result.pushes == 0, f"{where}: pushed {result.commands}"
        assert h.depth() == depth, f"{where}: the undo depth went {depth} -> {h.depth()}"
        undo_now, redo_now = h.stacks()
        assert undo_now == stacks[0], f"{where}: the undo stack changed"
        assert redo_now == stacks[1], (
            f"{where}: the redo stack changed ({len(stacks[1])} -> {len(redo_now)} steps)"
        )
        _same(h, before, f"{where} changed the plan")
    if scenario.call is None:
        return []
    calls = [(scenario.call, scenario.setup, scenario.check, tool)] + [
        (v.args, v.setup or scenario.setup, v.check, f"{tool} variant {i}")
        for i, v in enumerate(scenario.variants)
    ]
    for args, setup, check, where in calls:
        observed.update(_succeed(h, where, args, setup, check, dispatched))
    return sorted(observed)


def _succeed(
    h: Harness,
    tool_label: str,
    args: Args,
    setup: SetUp | None,
    check: Check | None,
    dispatched: set[str] | None,
) -> list[str]:
    from open_garden_planner.core.operations import OPERATIONS

    tool = tool_label.split(" ", 1)[0]
    bag = _prepare(h, setup)
    if _all_one_step(tool):
        # Clean just before the call, so "the call dirtied the document" is a real
        # check (the set-up calls have already dirtied it). Only for a tool whose
        # operations are all one_step: new_plan reports whether the plan was dirty.
        h.project.mark_clean()
    before, depth = h.plan(), h.depth()
    raw_before = before
    libraries_before = h.app_data_hash()
    settings_before = h.settings_hash()
    result = h.call(tool, resolve(args, bag))
    label = tool_label
    assert not result.is_error, f"{label}: the call was refused: {result.text}"
    assert result.operations, f"{label}: the call dispatched no operation"
    if dispatched is not None:
        dispatched.update(result.operations)
    specs = [OPERATIONS[name] for name in result.operations]
    specs_names = list(result.operations)
    one_step = [spec for spec in specs if spec.undo == "one_step"]
    if check is not None:
        check(h, bag, result)
    if one_step:
        assert len(one_step) == 1, f"{label}: dispatched several one-step operations {result.operations}"
        assert result.pushes == 1, f"{label}: pushed {result.pushes} commands {result.commands}"
        assert h.depth() == depth + 1, f"{label}: the undo depth went {depth} -> {h.depth()}"
        assert h.project.is_dirty, f"{label}: the one-step call left the document clean"
        after = h.plan()
        if after == before:
            raise AssertionError(f"{label}: the one undo step changed nothing in the plan")
        h.commands.undo()
        _same(h, before, f"{label}: one undo did not restore the plan")
        h.commands.redo()
        _same(h, after, f"{label}: one redo did not reapply the call")
    else:
        assert result.pushes == 0, (
            f"{label}: a not_undoable operation pushed {result.commands} "
            f"({result.operations})"
        )
        if all(spec.effect == "read" for spec in specs):
            assert h.depth() == depth, f"{label}: a read changed the undo depth"
            _same(h, before, f"{label}: a read changed the plan")
            assert h.app_data_hash() == libraries_before, (
                f"{label}: a read changed the app-wide libraries"
            )
            assert h.settings_hash() == settings_before, (
                f"{label}: a read changed a stored setting"
            )
        elif (
            not any(spec.effect == "plan_write" for spec in specs)
            and not (set(specs_names) & DOCUMENT_BOUNDARY_TOOLS)
        ):
            # #1177 P2 #8: a view, file, app-data or network operation must not change
            # the plan behind an undo step. The two document-boundary tools are the declared
            # it prunes stale prices as maintenance (owner decision 2026-12-02 on P2
            # #12, recorded in ADR-084 and the operation's reason).
            changed = plan_diff(
                _comparable_plan(raw_before, specs_names),
                _comparable_plan(h.plan(), specs_names),
            )
            assert not changed, (
                f"{label}: a not-undoable {', '.join(spec.effect for spec in specs)} "
                f"operation changed garden://plan/raw without an undo step: "
                f"{changed[:6]}"
            )
    return list(result.commands)


@functools.cache
def _static_map() -> dict[str, tuple[str, ...]]:
    from scripts.agent_parity_tools import scan_surface, tool_operation_map

    return dict(tool_operation_map(scan_surface(Path(__file__).resolve().parents[2])))


def _all_one_step(tool: str) -> bool:
    from open_garden_planner.core.operations import OPERATIONS

    names = _static_map().get(tool, ())
    return bool(names) and all(OPERATIONS[name].undo == "one_step" for name in names)


def coverage(scenarios: Mapping[str, Scenario], tools: set[str]) -> list[str]:
    """The mismatches between the scenario names and the registered tools."""
    problems = [
        f"the tool {name} has no parity scenario. Fix: add one to "
        f"tests/parity/scenarios/<domain>.py (ogp-agent-parity skill, step 6b)"
        for name in sorted(tools - set(scenarios))
    ]
    problems += [
        f"the parity scenario {name} names no registered tool; drop it or fix its name"
        for name in sorted(set(scenarios) - tools)
    ]
    return problems

#: Not-undoable view tools and the one persisted view key each owns. Their plan check
#: ignores that key only: a mutation to the other key is still a finding.
VIEW_STATE_KEYS: dict[str, tuple[tuple[str, str], ...]] = {
    "set_sun_clock": (("agent_meta", "as_of_date"),),
    "set_3d_years_ahead": (("agent_meta", "as_of_date"),),
    "set_active_layer": (("agent_meta", "active_layer_id"),),
}


def _comparable_plan(plan: dict[str, Any], tools: list[str]) -> dict[str, Any]:
    """A deep copy of ``plan`` without the view keys the called tools own."""
    keys = [key for tool in tools for key in VIEW_STATE_KEYS.get(tool, ())]
    if not keys:
        return plan
    import copy

    result = copy.deepcopy(plan)
    for path in keys:
        node = result
        for key in path[:-1]:
            node = node.get(key, {})
        node.pop(path[-1], None)
    return result
