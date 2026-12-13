"""The parity harness fails when an operation breaks the contract it declares (G5, #814).

A scenario author states only the set-up, the call and the checks; ``run_scenario``
asserts the undo contract from the operation's declaration. This file proves that the
harness can fail at all: it breaks one real operation at a time, through its entry in
``OPERATIONS`` (``AgentHost.dispatch`` and ``OperationSpec.bind`` read the registry per
call), and asserts that ``run_scenario`` fails with the expected text. An unbroken run of
the same scenarios first passes, so each failure is the planted break's.
"""

from __future__ import annotations

import dataclasses
import functools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tests.parity.harness import Harness, harness
from tests.parity.scenario import Bag, Refusal, Scenario, run_scenario
from tests.parity.scenarios._common import layer_ids, new_layer

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_LAYER = f"No layer with id {UNKNOWN}"

Wrap = Callable[[Callable[..., Any]], Callable[..., Any]]


@contextmanager
def broken(name: str, wrap: Wrap) -> Iterator[None]:
    """Replace the body of operation ``name`` with ``wrap(original body)`` for the block."""
    from open_garden_planner.core.operations import OPERATIONS

    specs = OPERATIONS._specs
    spec = specs[name]
    specs[name] = dataclasses.replace(spec, fn=wrap(spec.fn))
    try:
        yield
    finally:
        specs[name] = spec


def _layer(h: Harness, bag: Bag) -> None:
    new_layer(h, bag)


RENAME = Scenario(setup=_layer, call=lambda bag: {"layer_id": bag["layer"], "name": "Herbs"})
CREATE = Scenario(call={"name": "Vegetables"})
READ = Scenario(call={})
def _second_layer(h: Harness, bag: Bag) -> None:
    bag["first"] = layer_ids(h)[0]
    new_layer(h, bag)  # the new layer becomes the active one


ACTIVATE = Scenario(setup=_second_layer, call=lambda bag: {"layer_id": bag["first"]})
REFUSE = Scenario(
    call=None,
    why="only the refusal is under test",
    refusals=(Refusal({"layer_id": UNKNOWN, "name": "Herbs"}, NO_LAYER),),
)
REFUSE_WITH_REDO = Scenario(
    call=None,
    why="only the refusal is under test",
    refusals=(Refusal({"layer_id": UNKNOWN, "name": "Herbs"}, NO_LAYER, redo=True),),
)


# -- the breaks ----------------------------------------------------------------


def undo_does_nothing(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        ctx.command_manager.last_command.undo = lambda: None
        return result

    return body


def pushes_twice(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        fn(ctx, **params)
        return fn(ctx, **{**params, "name": params["name"] + " 2"})

    return body


def changes_then_refuses(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        ctx.scene.layers[0].name = "Changed before the refusal"
        raise ValueError(f"{NO_LAYER}. Use list_layers to see the plan's layer ids.")

    return body


def clears_redo_then_refuses(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        ctx.command_manager._redo_stack.clear()
        raise ValueError(f"{NO_LAYER}. Use list_layers to see the plan's layer ids.")

    return body


def not_undoable_but_pushes(fn: Callable[..., Any]) -> Callable[..., Any]:
    from open_garden_planner.core.operations import OPERATIONS

    create = OPERATIONS["create_layer"].fn

    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        create(ctx, name="Pushed by a not_undoable operation")
        return result

    return body


def not_undoable_but_changes_the_plan(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        ctx.scene.layers[0].name = "Changed behind a view operation"
        return result

    return body


def read_writes_a_library(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        ctx.plant_list_store.save()
        return result

    return body


def read_writes_a_setting(fn: Callable[..., Any]) -> Callable[..., Any]:
    from open_garden_planner.app.settings import get_settings

    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        settings = get_settings()
        settings.show_scale_bar = not settings.show_scale_bar
        return result

    return body


def leaves_the_document_clean(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)  # bind() reads the parameters through __wrapped__
    def body(ctx: Any, **params: Any) -> Any:
        result = fn(ctx, **params)
        ctx.project_manager.mark_clean()
        return result

    return body


#: (label, operation broken, its break, tool called, scenario, expected failure text)
CASES = [
    ("an undo that does nothing", "rename_layer", undo_does_nothing, "rename_layer", RENAME,
     "one undo did not restore the plan"),
    ("two pushes", "create_layer", pushes_twice, "create_layer", CREATE,
     "pushed 2 commands"),
    ("a refusal that changes state first", "rename_layer", changes_then_refuses,
     "rename_layer", REFUSE, "changed the plan"),
    ("a refusal that clears the redo stack", "rename_layer", clears_redo_then_refuses,
     "rename_layer", REFUSE_WITH_REDO, "the redo stack changed (1 -> 0 steps)"),
    ("a not_undoable operation that pushes", "set_active_layer", not_undoable_but_pushes,
     "set_active_layer", ACTIVATE, "a not_undoable operation pushed"),
    ("a one-step call that leaves the document clean", "rename_layer",
     leaves_the_document_clean, "rename_layer", RENAME,
     "the one-step call left the document clean"),
    ("a view operation that changes the plan", "set_active_layer",
     not_undoable_but_changes_the_plan, "set_active_layer", ACTIVATE,
     "changed garden://plan/raw"),
    ("a read that writes a library", "snapshot", read_writes_a_library,
     "list_layers", READ, "a read changed the app-wide libraries"),
    ("a read that writes a setting", "snapshot", read_writes_a_setting,
     "list_layers", READ, "a read changed a stored setting"),
]


def test_every_break_names_a_registered_operation_of_the_declared_kind() -> None:
    """The breaks only prove something if the operations are declared as assumed."""
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every operation)
    from open_garden_planner.core.operations import OPERATIONS

    assert OPERATIONS["rename_layer"].undo == "one_step"
    assert OPERATIONS["create_layer"].undo == "one_step"
    assert OPERATIONS["set_active_layer"].undo == "not_undoable"
    assert OPERATIONS["snapshot"].effect == "read"


def test_the_harness_fails_on_every_planted_break(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, subtests: Any
) -> None:
    with harness(qtbot, monkeypatch, tmp_path) as h:
        # Positive control: the same scenarios pass while nothing is broken.
        for label, _op, _wrap, tool, scenario, _text in CASES:
            with subtests.test(control=label):
                run_scenario(h, tool, scenario)
        for label, op, wrap, tool, scenario, text in CASES:
            with subtests.test(broken=label), broken(op, wrap):
                with pytest.raises(AssertionError) as caught:
                    run_scenario(h, tool, scenario)
                assert text in str(caught.value), (label, str(caught.value))
