"""The process-wide Qt senders must not accumulate dead connections across tests (#1262).

A serial full suite builds a full ``GardenPlannerApp`` per test. Each app connects ~94
widgets to the ``PlantListStore`` singleton's ``changed`` signal, ~12 objects to
``UnitsNotifier``'s signals and each gallery dropdown to the region session state
(#1250). Qt keeps each destroyed receiver's slot in the sender's list as a dead entry
until the list is compacted, and compacting N dead entries on the next receiver
deletion is quadratic (measured, PyQt6 6.12: 20 000 dead slots 0.61 s): by
``test_plant_lists.py`` the list held hundreds of thousands of entries and
``_reclaim_widgets``'s ``sendPostedEvents(DeferredDelete)`` crossed the 180 s timeout.
``tests/teardown_signals.drop_process_signal_connections()`` clears all three lists
after every test in linear time, and the region session state is reset; these tests
pin the helpers' effect and the call site.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject
from PyQt6.QtWidgets import QApplication

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.models import plant_lists
from open_garden_planner.models.plant_lists import PlantListStore
from open_garden_planner.ui import units_notifier as units_module
from open_garden_planner.ui.plant_region_state import plant_region_state
from tests.teardown_signals import (
    _PROCESS_SENDERS,
    drop_process_signal_connections,
    reset_process_signal_state,
)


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


def test_the_plant_region_state_sender_drops_dead_receivers_and_is_reset() -> None:
    """#1250's session state is a third process sender; #1262 must cover it."""
    assert (
        "open_garden_planner.ui.plant_region_state",
        "plant_region_state",
    ) in _PROCESS_SENDERS
    plant_region_state.reset()
    receivers = _dead_receivers(plant_region_state, "changed", 64)
    assert all(sip.isdeleted(receiver) for receiver in receivers)
    assert plant_region_state.receivers(plant_region_state.changed) == 64

    plant_region_state.set_my_region_only(True)
    drop_process_signal_connections()
    assert plant_region_state.receivers(plant_region_state.changed) == 0

    fresh = _Receiver(plant_region_state, "changed")
    plant_region_state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert fresh.calls == 1
    reset_process_signal_state()
    assert plant_region_state.plan_region is None
    assert plant_region_state.my_region_only is False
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


@pytest.mark.guard  # reads .github/workflows/ci.yml: the serial-order regression step exists (#1262)
def test_ci_runs_the_serial_order_regressions_together_serially() -> None:
    import yaml

    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["test-perf"]["steps"]
    step = next(
        s for s in steps
        if s.get("name") == "Run serial-order regression guard (#1262)"
    )
    run = step["run"]
    assert "-n 0" in run
    for test in (
        "tests/unit/test_teardown_signals.py",
        "tests/integration/test_plant_lists.py::TestPlantListsIntegration::"
        "test_plant_database_panel_favorite_state_and_deselect",
        "tests/integration/test_plant_lists.py::TestPlantListsIntegration::"
        "test_category_dropdown_favorites_tooltip_and_toggle",
        "tests/ui/test_quick3d_host.py::TestHealth::"
        "test_showing_a_host_leaves_the_installed_message_handler_alone",
    ):
        assert test in run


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
    assert "from tests.teardown_signals import" in source
    assert "drop_process_signal_connections" in source
    assert "reset_process_signal_state" in source
