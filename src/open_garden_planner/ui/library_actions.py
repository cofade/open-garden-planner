"""What the stars and the "Add to List" menus do, through the library operations (#822).

The plant search dialog, the Plant Details panel and the plant gallery's tiles all toggle
a favourite or add a species to a list. Each of them used to call the store itself; now
they call the same operation the MCP tools do (``ui/operations/libraries.py``), so the
store is written from one place. These helpers hold what is GUI-only: the toggle (the
operation sets a state, a star flips it) and the logging of a refusal, because an
exception must never escape a Qt slot.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.operations import libraries
from open_garden_planner.ui.operations.context import OpContext, library_context

if TYPE_CHECKING:
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.models.plant_lists import PlantListStore

logger = logging.getLogger(__name__)


def _context(store: PlantListStore, widget: Any) -> OpContext:
    """The app's context (when ``widget`` is in the app's window) with ``store`` first."""
    return library_context(widget, plant_list_store=store)


def show_write_failed_warning(parent: Any, code: str) -> bool:
    """Show a translated warning when a plant-list write fails (#1148).

    Returns ``True`` when *code* is ``"write_failed"`` and handled.
    """
    if code != "write_failed":
        return False
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QMessageBox, QWidget

    dialog_parent = parent if isinstance(parent, QWidget) else None
    QMessageBox.warning(
        dialog_parent,
        QCoreApplication.translate("PlantListsPanel", "Save Failed"),
        QCoreApplication.translate(
            "PlantListsPanel",
            "Could not save plant lists. Check that the folder is writable.",
        ),
    )
    return True


def _library_write_error_detail(cause: BaseException | None, window: Any) -> str:
    """The plans' save-error explanation for an optional chained cause."""
    from typing import cast

    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QWidget

    if (
        isinstance(window, QWidget)
        and hasattr(window, "_plan_error_message")
        and isinstance(cause, Exception)
    ):
        return str(cast(Any, window)._plan_error_message(cause, for_save=True))
    if isinstance(cause, Exception):
        return QCoreApplication.translate(
            "GardenPlannerApp",
            "Could not write to this location. Check that the folder is writable.\n\nDetails: {error}",
        ).format(error=str(cause))
    return QCoreApplication.translate(
        "GardenPlannerApp",
        "Could not write to this location. Check that the folder is writable.",
    )


def show_library_save_error(refused: OperationRefused, parent: Any) -> bool:
    """Report a failed library write through the plans' save-error path (#767).

    A write into Documents can fail (Controlled Folder Access, read-only folder, full
    disk). ``refused`` is an ``OperationRefused`` whose code is ``write_failed`` or
    ``save_failed``; the same "Failed to save file" dialog and translated explanation
    the plan save shows is used. Returns whether the code was a write failure.
    """
    if refused.code not in ("write_failed", "save_failed"):
        return False
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QMessageBox, QWidget

    dialog_parent = parent if isinstance(parent, QWidget) else None
    window = dialog_parent.window() if dialog_parent is not None else None
    cause = refused.__cause__
    detail = _library_write_error_detail(cause, window)
    QMessageBox.critical(
        dialog_parent,
        QCoreApplication.translate("GardenPlannerApp", "Error"),
        QCoreApplication.translate("GardenPlannerApp", "Failed to save file:\n{error}").format(
            error=detail
        ),
    )
    return True


def handle_library_refusal(refused: OperationRefused, parent: Any) -> bool:
    """Show the plan-style save error for a library write refusal, else the list warning.

    Returns True when a dialog was shown (the caller skips its generic logging).
    """
    if show_library_save_error(refused, parent):
        return True
    return show_write_failed_warning(parent, refused.code)


def toggle_favorite(
    store: PlantListStore, species: PlantSpeciesData, widget: Any = None
) -> bool:
    """Flip the species' star; returns whether it is a favourite now. ``widget`` is the
    widget the user clicked (its window's app context runs the write)."""
    try:
        libraries.set_favorite(
            _context(store, widget), favorite=not store.is_favorite(species),
            species=species.to_dict(),
        )
    except OperationRefused as refused:
        if not handle_library_refusal(refused, widget):
            logger.warning("Favourite not changed: %s", refused)
    return store.is_favorite(species)


def add_to_list(
    store: PlantListStore, list_id: str, species: PlantSpeciesData, widget: Any = None
) -> None:
    """Add the species to a list; one that is already there stays as it is."""
    try:
        libraries.add_plant_list_entry(
            _context(store, widget), list_id=list_id, species=species.to_dict()
        )
    except OperationRefused as refused:
        if not handle_library_refusal(refused, widget) and refused.code != "already_listed":
            logger.warning("Plant not added to the list: %s", refused)
