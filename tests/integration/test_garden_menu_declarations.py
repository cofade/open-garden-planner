"""The Garden menu, G7's worked example, behaves exactly as before (#815, §8.10).

Built through ``ui/operations/binding.py``, the menu keeps its entries, texts, status
tips, icons and handlers; each entry now also carries its declaration.
"""

# ruff: noqa: ARG005

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from open_garden_planner.ui.operations.binding import OP_PROPERTY, VIEW_ONLY_PROPERTY

#: Entry text, status tip, handler, declared operation (None = view-only).
ENTRIES = [
    (
        "&Set default soil test…",
        "Set a project-wide soil test used when individual beds have none",
        "_on_set_default_soil_test",
        "record_soil_test",
    ),
    (
        "&Amendment Plan…",
        "View amendment recommendations for deficient beds",
        "_on_amendment_plan",
        None,
    ),
    (
        "S&hopping List…",
        "Generate a shopping list of plants, seeds, and materials",
        "_on_shopping_list",
        None,
    ),
    ("Reference point", "", "_on_reference_point_tool", None),
]


@pytest.fixture
def window(qtbot, monkeypatch) -> Any:
    from open_garden_planner.app.application import GardenPlannerApp

    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard
    )
    monkeypatch.setattr(QApplication, "focusWidget", lambda: None)
    monkeypatch.setattr(GardenPlannerApp, "_show_welcome_dialog", lambda self: None)
    calls: list[str] = []
    for _text, _tip, handler, _op in ENTRIES:
        # Patched on the class before the window exists: the menu connects the bound
        # method at build time, so this is what a click reaches.
        monkeypatch.setattr(
            GardenPlannerApp, handler, lambda self, *_a, name=handler: calls.append(name)
        )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.garden_menu_calls = calls
    return win


def _garden_actions(win: Any) -> list[Any]:
    menu = next(a.menu() for a in win.menuBar().actions() if a.text() == "&Garden")
    return [a for a in menu.actions() if not a.isSeparator()]


def test_the_garden_menu_keeps_its_entries_and_handlers(window: Any) -> None:
    actions = _garden_actions(window)
    assert [a.text() for a in actions] == [text for text, *_ in ENTRIES]
    assert [a.statusTip() for a in actions] == [tip for _t, tip, *_ in ENTRIES]
    assert all(not a.icon().isNull() for a in actions)
    assert all(a.shortcut().isEmpty() for a in actions)
    assert all(a.parent() is window for a in actions)
    for action in actions:
        action.trigger()
    assert window.garden_menu_calls == [handler for _t, _s, handler, _o in ENTRIES]


def test_every_garden_entry_carries_its_declaration(window: Any) -> None:
    for action, (_text, _tip, _handler, op) in zip(_garden_actions(window), ENTRIES, strict=True):
        if op is not None:
            assert action.property(OP_PROPERTY) == op
            assert action.property(VIEW_ONLY_PROPERTY) is None
        else:
            assert action.property(OP_PROPERTY) is None
            assert str(action.property(VIEW_ONLY_PROPERTY)).strip()
