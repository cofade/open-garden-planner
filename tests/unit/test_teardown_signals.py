"""The process-wide Qt senders must not accumulate dead connections across tests (#1262).

A serial full suite builds a full ``GardenPlannerApp`` per test. Each app connects ~94
widgets to the ``PlantListStore`` singleton's ``changed`` signal and ~12 objects to
``UnitsNotifier``'s signals. Qt keeps each destroyed receiver's slot in the sender's
list as a dead entry until the list is compacted, and compacting N dead entries on the
next receiver deletion is quadratic (measured, PyQt6 6.12: 20 000 dead slots 0.61 s):
by ``test_plant_lists.py`` the list held hundreds of thousands of entries and
``_reclaim_widgets``'s ``sendPostedEvents(DeferredDelete)`` crossed the 180 s timeout.
``tests/teardown_signals.drop_process_signal_connections()`` clears both lists after
every test in linear time; these tests pin the helper's effect and its call site.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject
from PyQt6.QtWidgets import QApplication

from open_garden_planner.models import plant_lists
from open_garden_planner.models.plant_lists import PlantListStore
from open_garden_planner.ui import units_notifier as units_module
from tests.teardown_signals import drop_process_signal_connections


class _Receiver(QObject):
    """A receiver whose bound slot is a dead entry once its C++ object is deleted."""

    def __init__(self, sender: Any, signal_name: str) -> None:
        super().__init__()
        self.calls = 0
        getattr(sender, signal_name).connect(self._on_signal)

    def _on_signal(self, *_args: object) -> None:
        self.calls += 1


def _flush_deferred_deletes() -> None:
    app = QApplication.instance()
    assert app is not None
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _dead_receivers(sender: Any, signal_name: str, count: int) -> list[_Receiver]:
    receivers = [_Receiver(sender, signal_name) for _ in range(count)]
    for receiver in receivers:
        receiver.deleteLater()
    _flush_deferred_deletes()
    return receivers


def test_the_store_sender_drops_dead_receivers_and_keeps_its_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = PlantListStore(storage_path=tmp_path / "lists.json")
    monkeypatch.setattr(plant_lists, "_STORE", store)
    receivers = _dead_receivers(store, "changed", 64)
    assert all(sip.isdeleted(receiver) for receiver in receivers)
    assert store.receivers(store.changed) == 64, "Qt kept the dead slots as the probe expects"

    drop_process_signal_connections()

    assert store.receivers(store.changed) == 0
    fresh = _Receiver(store, "changed")
    store.save()
    assert fresh.calls == 1, "the store still emits to new receivers"
    fresh.deleteLater()
    _flush_deferred_deletes()


def test_the_units_notifier_drops_both_of_its_signals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier = units_module.UnitsNotifier()
    monkeypatch.setattr(units_module, "_notifier", notifier)
    changed = _dead_receivers(notifier, "changed", 16)
    profiles = _dead_receivers(notifier, "profile_changed", 16)
    assert all(sip.isdeleted(receiver) for receiver in changed + profiles)
    assert notifier.receivers(notifier.changed) == 16
    assert notifier.receivers(notifier.profile_changed) == 16

    drop_process_signal_connections()

    assert notifier.receivers(notifier.changed) == 0
    assert notifier.receivers(notifier.profile_changed) == 0
    fresh = _Receiver(notifier, "profile_changed")
    notifier.profile_changed.emit(object())
    assert fresh.calls == 1
    fresh.deleteLater()
    _flush_deferred_deletes()


def test_cleaning_after_each_cycle_keeps_the_sender_list_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A receiver connected, emitted to, deleted and cleaned per test leaves no dead
    backlog behind, so no later deletion has a backlog to compact."""
    store = PlantListStore(storage_path=tmp_path / "lists.json")
    monkeypatch.setattr(plant_lists, "_STORE", store)
    for _ in range(20):
        receiver = _Receiver(store, "changed")
        store.save()
        assert receiver.calls == 1
        receiver.deleteLater()
        _flush_deferred_deletes()
        drop_process_signal_connections()
        assert store.receivers(store.changed) == 0


@pytest.mark.guard  # reads tests/conftest.py: the reclaim fixture clears the senders (#1262)
def test_the_reclaim_fixture_clears_the_process_senders_after_the_flush() -> None:
    source = (Path(__file__).resolve().parents[1] / "conftest.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    fixture = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_reclaim_widgets"
    )
    lines: dict[str, int] = {}
    for node in ast.walk(fixture):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        called = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else "")
        if called in {"sendPostedEvents", "drop_process_signal_connections"}:
            lines[called] = node.lineno
    assert "drop_process_signal_connections" in lines
    assert lines["drop_process_signal_connections"] > lines["sendPostedEvents"]
    assert "from tests.teardown_signals import drop_process_signal_connections" in source
