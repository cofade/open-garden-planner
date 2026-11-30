"""Parity scenarios: history (``agent_api/tools/history.py``).

``undo`` and ``redo`` are declared ``not_undoable``: they move an existing step
between the two stacks and push none, which the harness asserts. Their checks prove
the move itself.
"""

from __future__ import annotations

from tests.parity.harness import Harness, Result, plan_diff
from tests.parity.scenario import Bag, Refusal, Scenario
from tests.parity.scenarios._common import rectangle


def _one_step(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    bag["with_rect"] = h.plan()
    assert [o for o in bag["with_rect"]["objects"] if o["item_id"] == bag["rect"]]


def _one_undone_step(h: Harness, bag: Bag) -> None:
    _one_step(h, bag)
    h.commands.undo()


def _nothing(h: Harness, bag: Bag) -> None:
    return None


def _check_history(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["undo_depth"] == 1 and value["redo_depth"] == 0


def _check_undo(h: Harness, bag: Bag, result: Result) -> None:
    assert (h.depth(), h.commands.redo_depth) == (0, 1)
    assert not [o for o in h.plan()["objects"] if o["item_id"] == bag["rect"]]


def _check_redo(h: Harness, bag: Bag, result: Result) -> None:
    assert (h.depth(), h.commands.redo_depth) == (1, 0)
    now = h.plan()
    if now != bag["with_rect"]:
        raise AssertionError(f"redo did not bring the rectangle back: {plan_diff(bag['with_rect'], now)}")


SCENARIOS: dict[str, Scenario] = {
    "get_history": Scenario(call={}, setup=_one_step, check=_check_history),
    "undo": Scenario(
        call={},
        setup=_one_step,
        check=_check_undo,
        # The redo stack holds one step and the undo stack none: still nothing to undo.
        refusals=(Refusal({}, "Nothing to undo.", setup=_nothing, redo=True),),
    ),
    "redo": Scenario(
        call={},
        setup=_one_undone_step,
        check=_check_redo,
        refusals=(Refusal({}, "Nothing to redo.", setup=_nothing),),
    ),
}
