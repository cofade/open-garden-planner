"""Drop the Qt connections a reclaimed widget graph left on process-wide senders (#1262).

Qt 6.12 does not remove a destroyed receiver's connection from its sender's connection
list at once: it marks the slot dead and compacts the list later, when the signal has
been emitted and the list is next modified. A test suite that builds a full
``GardenPlannerApp`` per test therefore accumulates thousands of dead slots on the
three process-wide singletons every app connects to:

* ``PlantListStore.changed`` - every ``PlantDatabasePanel``, ``PlantListsPanel``,
  ``PlantSearchDialog`` and each of the ~94 ``_ThumbnailButton`` tiles of an app's
  gallery dropdowns (measured: 94 dead connections per built app);
* ``UnitsNotifier.changed`` / ``profile_changed`` - every app, canvas scene and
  ``_UnitSpinBox`` (measured: 12 per built app);
* ``PlantRegionState.changed`` - every ``CategoryDropdown``, the global search field
  and each open ``PlantSearchDialog`` (#1250; one connection per dropdown, not per
  tile, since #1262's review).

Compacting a list of N dead slots on the next receiver deletion is quadratic in N
(measured in PyQt6 6.12: 2 000 dead slots 0.0068 s, 5 000 0.0412 s, 10 000 0.1555 s,
20 000 0.6115 s). In the serial full suite the list reached hundreds of thousands of
entries, so the first delete after an emit took longer than pytest-timeout's 180 s guard
inside ``_reclaim_widgets``'s ``sendPostedEvents(DeferredDelete)`` - in whichever test
happened to emit and then destroy a receiver (``test_plant_database_panel_...`` or
``TestPlantListsIntegration.test_category_dropdown_...``).

Calling ``QObject.disconnect()`` on a sender removes every one of its connections,
dead and live, in linear time (20 000 dead slots: 0.0024 s), leaving the sender object
and its state untouched; widgets built later connect afresh. Called after every test's
widgets are deleted, it keeps the lists at one test's handful of connections.
"""

from __future__ import annotations

import contextlib
import sys

#: Modules and attributes owning the app-wide Qt senders a built app connects to.
_PROCESS_SENDERS: tuple[tuple[str, str], ...] = (
    ("open_garden_planner.models.plant_lists", "_STORE"),
    ("open_garden_planner.ui.units_notifier", "_notifier"),
    ("open_garden_planner.ui.plant_region_state", "plant_region_state"),
)


def drop_process_signal_connections() -> None:
    """Disconnect every signal of the live process-wide Qt senders.

    Only modules already imported are inspected: a sender that was never created has
    no connections to clean and is not instantiated here. ``QObject.disconnect()`` is
    a no-op only in C++; PyQt raises ``TypeError`` when the object has no connection
    at all, which is the ordinary case for an early unit test.
    """
    from PyQt6 import sip

    for module_name, attribute in _PROCESS_SENDERS:
        module = sys.modules.get(module_name)
        if module is None:
            continue
        sender = getattr(module, attribute, None)
        if sender is None or sip.isdeleted(sender):
            continue
        with contextlib.suppress(TypeError):
            sender.disconnect()


def reset_process_signal_state() -> None:
    """Reset the in-memory session state of process-wide senders after each test.

    ``PlantRegionState`` carries the plan region and the session's opt-in
    "my region only" filter; without a reset a widget test that sets either leaks
    the value into every later test in a serial run (#1250, #1262).
    """
    module = sys.modules.get("open_garden_planner.ui.plant_region_state")
    if module is None:
        return
    state = getattr(module, "plant_region_state", None)
    if state is not None:
        state.reset()
