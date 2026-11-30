"""The G7 declaration helpers refuse a malformed declaration at run time (#815)."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence

from open_garden_planner.ui.operations.binding import (
    OP_PROPERTY,
    VIEW_ONLY_PROPERTY,
    bind_action,
    bind_signal,
    check_declaration,
    declare_key,
)


class _Emitter(QObject):
    clicked = pyqtSignal()


@pytest.mark.parametrize(
    "op,view_only,error",
    [
        ("go", "because", TypeError),
        (None, None, TypeError),
        ("", None, ValueError),
        ("not a name", None, ValueError),
        (None, "", ValueError),
        (None, "   ", ValueError),
    ],
)
def test_a_malformed_declaration_is_refused(op, view_only, error) -> None:
    with pytest.raises(error):
        check_declaration(op, view_only)


@pytest.mark.parametrize(
    "build",
    [
        lambda: bind_action("x", op="go", view_only="y"),
        lambda: bind_action("x"),
        lambda: bind_action("x", view_only=""),
        lambda: bind_signal(_Emitter().clicked, print),
        lambda: declare_key("V.keyPressEvent", Qt.Key.Key_F),
        lambda: declare_key("", Qt.Key.Key_F, view_only="y"),
    ],
)
def test_every_helper_refuses_before_building(qtbot, build) -> None:
    with pytest.raises((TypeError, ValueError)):
        build()


def test_bind_action_builds_the_action_it_declares(qtbot) -> None:
    parent = QObject()
    calls: list[bool] = []
    action = bind_action(
        "&Go", op="go", shortcut="Ctrl+G", parent=parent, triggered=lambda: calls.append(True)
    )
    assert action.text() == "&Go"
    assert action.parent() is parent
    assert action.shortcut() == QKeySequence("Ctrl+G")
    assert action.property(OP_PROPERTY) == "go"
    assert action.property(VIEW_ONLY_PROPERTY) is None
    action.trigger()
    assert calls == [True]


def test_bind_action_view_only_and_without_a_slot(qtbot) -> None:
    action = bind_action("Zoom", view_only="Zooms.", shortcut=QKeySequence.StandardKey.ZoomIn)
    assert action.property(VIEW_ONLY_PROPERTY) == "Zooms."
    assert action.property(OP_PROPERTY) is None
    assert action.shortcut() == QKeySequence(QKeySequence.StandardKey.ZoomIn)
    action.trigger()  # no slot: nothing to call, nothing raised


def test_bind_signal_connects(qtbot) -> None:
    emitter = _Emitter()
    calls: list[int] = []
    bind_signal(emitter.clicked, lambda: calls.append(1), view_only="Counts clicks.")
    emitter.clicked.emit()
    assert calls == [1]


def test_declare_key_returns_the_key(qtbot) -> None:
    assert declare_key("V.keyPressEvent", Qt.Key.Key_F, op="frame") == Qt.Key.Key_F
