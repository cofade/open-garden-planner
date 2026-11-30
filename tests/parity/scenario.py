"""What a parity scenario is, and the runner that applies the generic assertions (G5).

A scenario module ``tests/parity/scenarios/<domain>.py`` holds ``SCENARIOS``, a dict
from tool name to :class:`Scenario`. A scenario states only what is particular to
its tool: the set-up, the arguments of the call, the checks on the outcome, and the
refusals it declares. :func:`run_scenario` adds every assertion the operation's
declaration implies (see ``tests/parity/harness.py``), so a scenario author cannot
forget the undo and redo proof.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from tests.parity.harness import Harness, Result, plan_diff

#: The values a set-up stores for the call: ``bag["bed"]`` is an object id, and so on.
Bag = dict[str, Any]
Args = Mapping[str, Any] | Callable[[Bag], Mapping[str, Any]]
SetUp = Callable[[Harness, Bag], None]
Check = Callable[[Harness, Bag, Result], None]


@dataclass(frozen=True)
class Refusal:
    """A call the tool must refuse, leaving the plan and the undo stack untouched.

    ``setup`` replaces the scenario's set-up for this refusal (a fresh plan first
    either way); ``match`` is a fragment of the refusal text the agent receives.
    """

    args: Args
    match: str
    setup: SetUp | None = None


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
    #: Command classes the call may push that are not a fixed set (none so far).
    notes: str = field(default="", compare=False)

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


def run_scenario(h: Harness, tool: str, scenario: Scenario) -> list[str]:
    """Run ``scenario`` for ``tool``; return the Command classes its call pushed."""
    from open_garden_planner.core.operations import OPERATIONS

    observed: set[str] = set()
    for index, refusal in enumerate(scenario.refusals):
        bag = _prepare(h, refusal.setup or scenario.setup)
        before, depth = h.plan(), h.depth()
        result = h.call(tool, resolve(refusal.args, bag))
        where = f"{tool} refusal {index} ({refusal.match!r})"
        assert result.is_error, f"{where}: the call succeeded: {result.data}"
        assert refusal.match in result.text, f"{where}: refused with {result.text!r}"
        assert result.pushes == 0, f"{where}: pushed {result.commands}"
        assert h.depth() == depth, f"{where}: the undo depth went {depth} -> {h.depth()}"
        _same(h, before, f"{where} changed the plan")
    if scenario.call is None:
        return []
    bag = _prepare(h, scenario.setup)
    before, depth = h.plan(), h.depth()
    result = h.call(tool, resolve(scenario.call, bag))
    assert not result.is_error, f"{tool}: the call was refused: {result.text}"
    assert result.operations, f"{tool}: the call dispatched no operation"
    specs = [OPERATIONS[name] for name in result.operations]
    one_step = [spec for spec in specs if spec.undo == "one_step"]
    if scenario.check is not None:
        scenario.check(h, bag, result)
    observed.update(result.commands)
    if one_step:
        assert len(one_step) == 1, f"{tool}: dispatched several one-step operations {result.operations}"
        assert result.pushes == 1, f"{tool}: pushed {result.pushes} commands {result.commands}"
        assert h.depth() == depth + 1, f"{tool}: the undo depth went {depth} -> {h.depth()}"
        after = h.plan()
        if after == before:
            raise AssertionError(f"{tool}: the one undo step changed nothing in the plan")
        h.commands.undo()
        _same(h, before, f"{tool}: one undo did not restore the plan")
        h.commands.redo()
        _same(h, after, f"{tool}: one redo did not reapply the call")
    else:
        assert result.pushes == 0, (
            f"{tool}: a not_undoable operation pushed {result.commands} "
            f"({result.operations})"
        )
        if all(spec.effect == "read" for spec in specs):
            assert h.depth() == depth, f"{tool}: a read changed the undo depth"
            _same(h, before, f"{tool}: a read changed the plan")
    return sorted(observed)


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
