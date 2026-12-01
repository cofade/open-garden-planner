"""``get_selection`` / ``set_selection`` / ``set_active_tool`` (#824).

The selection goes through ``select_by_ids`` (the one path from ids to the canvas
selection): a group member selects its group, an object on a locked layer is skipped with a
reason, an empty list clears. The active tool is checked for EVERY registered tool type.
None of these is an undo step or dirties the document.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.tools.base_tool import ToolType
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.items import RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.selection import group_objects
from open_garden_planner.ui.operations.view_state import (
    get_selection,
    get_view_state,
    set_active_tool,
    set_selection,
)


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    return win


@pytest.fixture
def ctx(window: GardenPlannerApp) -> OpContext:
    return window._agent_host.op_context


def _rect(ctx: OpContext, x: float, y: float, *, layer: Any = None) -> Any:
    item = RectangleItem(x, y, 80, 60, object_type=ObjectType.GENERIC_RECTANGLE,
                         layer_id=(layer or ctx.scene.active_layer).id)
    ctx.scene.addItem(item)
    return item


def _id(item: Any) -> str:
    return str(item.item_id)


def _steady(ctx: OpContext, window: GardenPlannerApp) -> tuple[int, bool]:
    return ctx.command_manager.undo_depth, window._project_manager.is_dirty


def test_the_specs() -> None:
    expected = {
        "get_selection": ("read", "open", ()),
        "set_selection": ("view", "write_token", ("item_ids", "center")),
        "set_active_tool": ("view", "write_token", ("tool",)),
    }
    for name, (effect, gate, params) in expected.items():
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "view_state", effect, gate, "not_undoable"), name
        assert spec.params == params, name


def test_get_selection_lists_what_is_selected(ctx: OpContext) -> None:
    assert get_selection(ctx) == {"item_ids": [], "count": 0}
    a, b = _rect(ctx, 100, 100), _rect(ctx, 400, 400)
    a.setSelected(True)
    b.setSelected(True)
    result = get_selection(ctx)
    assert result["item_ids"] == sorted([_id(a), _id(b)]) and result["count"] == 2


def test_set_selection_selects_and_reads_back(window: GardenPlannerApp, ctx: OpContext) -> None:
    a, b, c = _rect(ctx, 100, 100), _rect(ctx, 400, 400), _rect(ctx, 700, 700)
    steady = _steady(ctx, window)
    result = set_selection(ctx, item_ids=[_id(a), _id(c)])
    assert sorted(result["selected_ids"]) == sorted([_id(a), _id(c)])
    assert result["skipped"] == [] and result["selected_groups"] == []
    assert set(get_selection(ctx)["item_ids"]) == {_id(a), _id(c)}
    assert not b.isSelected()
    assert _steady(ctx, window) == steady
    # the next call REPLACES the selection
    set_selection(ctx, item_ids=[_id(b)])
    assert get_selection(ctx)["item_ids"] == [_id(b)]


def test_an_uppercase_id_and_a_repeated_id_are_one_object(ctx: OpContext) -> None:
    a = _rect(ctx, 100, 100)
    result = set_selection(ctx, item_ids=[_id(a).upper(), _id(a)])
    assert result["selected_ids"] == [_id(a)] and result["skipped"] == []


def test_an_empty_list_clears_the_selection(ctx: OpContext) -> None:
    a = _rect(ctx, 100, 100)
    set_selection(ctx, item_ids=[_id(a)])
    result = set_selection(ctx, item_ids=[])
    assert result["selected_ids"] == [] and get_selection(ctx)["count"] == 0


def test_a_group_member_selects_its_group_and_says_so(window: GardenPlannerApp, ctx: OpContext) -> None:
    a, b = _rect(ctx, 100, 100), _rect(ctx, 300, 100)
    group_id = group_objects(ctx, item_ids=[_id(a), _id(b)])["created_ids"][0]
    ctx.scene.clearSelection()
    result = set_selection(ctx, item_ids=[_id(a)])
    assert result["selected_ids"] == [group_id]
    assert result["selected_groups"] == [{"requested_id": _id(a), "group_id": group_id}]
    assert get_selection(ctx)["item_ids"] == [group_id]


def test_a_locked_layer_unknown_id_and_hidden_object_are_skipped_with_a_reason(
    ctx: OpContext,
) -> None:
    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    on_locked = _rect(ctx, 100, 100, layer=locked)
    free = _rect(ctx, 400, 100)
    hidden = _rect(ctx, 700, 100)
    ctx.scene.update_layer_lock(locked.id, True)
    hidden.setVisible(False)
    ghost = str(uuid4())
    result = set_selection(ctx, item_ids=[_id(on_locked), _id(free), ghost, _id(hidden)])
    assert result["selected_ids"] == [_id(free)]
    reasons = {row["item_id"]: row["reason"] for row in result["skipped"]}
    assert reasons[ghost] == "not_found"
    assert reasons[_id(hidden)] == "not_selectable"
    assert reasons[_id(on_locked)] == "locked_layer"
    assert all(row["hint"] for row in result["skipped"])


def test_when_nothing_is_selectable_the_old_selection_is_cleared(ctx: OpContext) -> None:
    a = _rect(ctx, 100, 100)
    set_selection(ctx, item_ids=[_id(a)])
    result = set_selection(ctx, item_ids=[str(uuid4())])
    assert result["selected_ids"] == [] and get_selection(ctx)["count"] == 0
    assert result["skipped"][0]["reason"] == "not_found"


def test_center_scrolls_to_the_selection_in_the_scene_frame(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations.view_state import set_view_state

    set_view_state(ctx, zoom=2.0, center_x=200.0, center_y=200.0)
    far = _rect(ctx, 1800, 900)
    result = set_selection(ctx, item_ids=[_id(far)], center=True)
    assert result["selected_ids"] == [_id(far)]
    rect = get_view_state(ctx)["visible_rect"]
    middle = QPointF(1840.0, 930.0)
    assert rect["x"] <= middle.x() <= rect["x"] + rect["width"]
    assert rect["y"] <= middle.y() <= rect["y"] + rect["height"]
    assert ctx.view.zoom_factor == pytest.approx(2.0)  # the zoom is not touched


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"item_ids": ["not-a-uuid"]}, "invalid_id"),
        ({"item_ids": [str(uuid4()), "42"]}, "invalid_id"),
        ({"item_ids": "abc"}, "not_a_list"),
        ({"item_ids": [1]}, "not_a_list"),
        ({"item_ids": [], "center": "yes"}, "wrong_type"),
    ],
)
def test_a_refusal_leaves_the_selection_alone(
    window: GardenPlannerApp, ctx: OpContext, args: dict[str, Any], code: str
) -> None:
    a = _rect(ctx, 100, 100)
    set_selection(ctx, item_ids=[_id(a)])
    steady = _steady(ctx, window)
    with pytest.raises(OperationRefused) as caught:
        set_selection(ctx, **args)
    assert caught.value.code == code
    assert get_selection(ctx)["item_ids"] == [_id(a)]
    assert _steady(ctx, window) == steady


def test_a_long_list_of_ids_selects_all_and_one_more_is_refused(ctx: OpContext) -> None:
    """The most ids one call takes (1000) is accepted and selects every real object among
    them; 1001 are refused. An id that names nothing counts toward the cap as a real one
    does (it is skipped, not an error), so 50 real objects carry the "all selected" half
    and the rest are unknown ids; 1000 real objects selected in time are the perf set's
    (``test_a_long_list_of_ids_selects_in_time``), kept out of the 20 s budget (#1059)."""
    items = [_rect(ctx, 20.0 * (i % 10), 20.0 * (i // 10)) for i in range(50)]
    real = [_id(item) for item in items]
    unknown = [str(uuid4()) for _ in range(1000 - len(real))]
    result = set_selection(ctx, item_ids=[*real, *unknown])
    assert sorted(result["selected_ids"]) == sorted(real)
    assert [s["item_id"] for s in result["skipped"]] == unknown
    assert {s["reason"] for s in result["skipped"]} == {"not_found"}
    assert get_selection(ctx)["count"] == len(real)
    with pytest.raises(OperationRefused) as caught:
        set_selection(ctx, item_ids=[*real, *unknown, str(uuid4())])
    assert caught.value.code == "too_many"
    assert get_selection(ctx)["count"] == len(real), "a refused call keeps the selection"


@pytest.mark.perf
def test_a_long_list_of_ids_selects_in_time(ctx: OpContext) -> None:
    """Ids are resolved in one pass over the scene, so 1000 ids on a 1000-object plan stay
    well inside the operation's 20 s wait. Wall-clock: the perf set only (section 11.4, #354)."""
    import time

    items = [_rect(ctx, 20.0 * (i % 100), 20.0 * (i // 100)) for i in range(1000)]
    ids = [_id(item) for item in items]
    started = time.perf_counter()
    result = set_selection(ctx, item_ids=ids)
    elapsed = time.perf_counter() - started
    assert elapsed < OPERATIONS["set_selection"].timeout_s / 2, f"1000 ids took {elapsed:.2f} s"
    assert len(result["selected_ids"]) == 1000 and result["skipped"] == []
    assert get_selection(ctx)["count"] == 1000


# -- the active tool -------------------------------------------------------------------


def _registered(ctx: OpContext) -> list[ToolType]:
    return sorted(ctx.view.tool_manager.registered_types, key=lambda t: t.name)


def test_every_registered_tool_can_be_activated_by_name(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    types = _registered(ctx)
    assert len(types) > 40 and ToolType.SELECT in types
    steady = _steady(ctx, window)
    for tool_type in types:
        previous = get_view_state(ctx)["active_tool"]
        result = set_active_tool(ctx, tool=tool_type.name.lower())
        assert ctx.view.tool_manager.active_tool_type is tool_type, tool_type
        assert result["tool"] == tool_type.name.lower() and result["previous_tool"] == previous
        assert get_view_state(ctx)["active_tool"] == tool_type.name.lower()
        set_active_tool(ctx, tool="select")
    assert _steady(ctx, window) == steady


def _record_modal_windows(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every modal window a call would open, recorded instead of shown; and every tool's
    "interactive platform" check made true, so a prompt the offscreen platform hides
    would be asked (the dialogs of Fillet and Chamfer, #824 dogfood)."""
    import importlib
    import pkgutil

    from PyQt6.QtWidgets import QDialog, QFileDialog, QInputDialog

    import open_garden_planner.core.tools as tools_package

    opened: list[str] = []
    for info in pkgutil.iter_modules(tools_package.__path__):
        module = importlib.import_module(f"{tools_package.__name__}.{info.name}")
        if hasattr(module, "_is_interactive_platform"):
            monkeypatch.setattr(module, "_is_interactive_platform", lambda: True)

    def recorder(name: str, cancelled: Any) -> Any:
        def opened_instead(*_args: Any, **_kwargs: Any) -> Any:
            opened.append(name)
            return cancelled   # as if the user pressed Cancel at once
        return opened_instead

    monkeypatch.setattr(QDialog, "exec", recorder("QDialog.exec", 0))
    for name in ("getDouble", "getInt", "getText", "getItem", "getMultiLineText"):
        monkeypatch.setattr(QInputDialog, name, recorder(f"QInputDialog.{name}", (None, False)))
    for name in ("question", "warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, recorder(f"QMessageBox.{name}", QMessageBox.StandardButton.Cancel))
    for name in ("getOpenFileName", "getSaveFileName", "getExistingDirectory"):
        monkeypatch.setattr(QFileDialog, name, recorder(f"QFileDialog.{name}", ("", "")))
    return opened


def test_no_tool_set_active_tool_accepts_opens_a_window(
    window: GardenPlannerApp, ctx: OpContext, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An operation never opens a window: a modal dialog would hold the main thread, and
    every later agent call would wait for the user to close it (#824 dogfood: Fillet and
    Chamfer asked for their radius on activation)."""
    from PyQt6.QtWidgets import QApplication

    opened = _record_modal_windows(monkeypatch)
    for tool_type in _registered(ctx):
        set_active_tool(ctx, tool=tool_type.name.lower())
        qtbot.wait(5)   # a prompt deferred to the next event-loop pass would run now
        assert opened == [], tool_type
        assert QApplication.activeModalWidget() is None, tool_type
        set_active_tool(ctx, tool="select")
    # the instrument sees a prompt: the owner's own pick of Fillet and Chamfer still asks
    for tool_type in (ToolType.FILLET, ToolType.CHAMFER):
        opened.clear()
        window.canvas_view.set_active_tool(tool_type)
        qtbot.wait(5)
        assert opened and opened[0] in ("QDialog.exec", "QInputDialog.getDouble"), tool_type
        window.canvas_view.set_active_tool(ToolType.SELECT)


def test_the_toolbar_highlight_follows(window: GardenPlannerApp, ctx: OpContext) -> None:
    set_active_tool(ctx, tool="measure")
    assert window.main_toolbar._buttons[ToolType.MEASURE].isChecked()
    set_active_tool(ctx, tool="select")
    assert window.main_toolbar._buttons[ToolType.SELECT].isChecked()
    assert not window.main_toolbar._buttons[ToolType.MEASURE].isChecked()


def test_the_name_is_case_insensitive_and_select_is_the_pointer(ctx: OpContext) -> None:
    set_active_tool(ctx, tool=" MEASURE ")
    assert get_view_state(ctx)["active_tool"] == "measure"
    assert set_active_tool(ctx, tool="Select")["tool"] == "select"


@pytest.mark.parametrize("name", ["pencil", "", "SELECT_ALL", 5])
def test_an_unknown_tool_is_refused_with_the_list(
    window: GardenPlannerApp, ctx: OpContext, name: Any
) -> None:
    set_active_tool(ctx, tool="measure")
    steady = _steady(ctx, window)
    with pytest.raises(OperationRefused) as caught:
        set_active_tool(ctx, tool=name)
    assert caught.value.code == "unknown_tool"
    assert "Use one of" in str(caught.value) or name == 5
    assert get_view_state(ctx)["active_tool"] == "measure"
    assert _steady(ctx, window) == steady


def test_a_type_without_a_tool_is_refused_not_left_toolless(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``ToolManager.set_active_tool`` of a type with no tool leaves NO tool active; the
    operation refuses it before that can happen."""
    monkeypatch.delitem(ctx.view.tool_manager._tools, ToolType.MEASURE)
    with pytest.raises(OperationRefused) as caught:
        set_active_tool(ctx, tool="measure")
    assert caught.value.code == "unknown_tool"
    assert "measure" not in str(caught.value).split("Use one of:")[1]
    assert ctx.view.tool_manager.active_tool_type is ToolType.SELECT


@pytest.mark.guard
def test_only_the_view_state_operations_reach_the_selection_controls() -> None:
    """``ui/operations`` never reads the selection (the contract test), except the two
    selection tools; their accessors live in ``selection_controls`` and nothing else in
    ``ui/operations`` may import that module."""
    from pathlib import Path

    import open_garden_planner

    operations = Path(open_garden_planner.__file__).parent / "ui" / "operations"
    importers = sorted(
        path.name for path in operations.glob("*.py")
        if "selection_controls" in path.read_text(encoding="utf-8")
    )
    assert importers == ["view_state.py"]
