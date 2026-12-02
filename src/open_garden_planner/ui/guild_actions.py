"""Centrally built plant membership actions and one-step transfers."""

import contextlib
import logging
from typing import Any
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QVBoxLayout

from open_garden_planner.core.object_types import is_plant_type
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.models.plant_data import PlantFunction
from open_garden_planner.ui.operations import guilds as guild_operations
from open_garden_planner.ui.operations.binding import bind_action, bind_signal
from open_garden_planner.ui.widgets.trait_filters import trait_label

logger = logging.getLogger(__name__)


def add_to_guild(item: Any, view: Any) -> None:
    scene = item.scene()
    if scene is None:
        return
    generation = scene.document_generation
    centres = [plant for plant in scene.items() if isinstance(getattr(plant, "metadata", {}).get("guild"), dict)
               and plant.metadata["guild"].get("role") == "centre" and plant is not item]
    dialog = QDialog(view)
    dialog.setWindowTitle(QCoreApplication.translate("GuildActions", "Add to guild…"))
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    guild_combo, role_combo = QComboBox(), QComboBox()
    for centre in centres:
        guild_combo.addItem(centre.metadata["guild"].get("name", ""), centre.metadata["guild"].get("guild_id"))
    for function in PlantFunction:
        role_combo.addItem(trait_label(function.value), function.value)
    form.addRow(QCoreApplication.translate("GuildActions", "Guild:"), guild_combo)
    form.addRow(QCoreApplication.translate("GuildActions", "Intended role:"), role_combo)
    layout.addLayout(form)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
    if ok is not None:
        ok.setEnabled(bool(centres))
    layout.addWidget(buttons)
    if not dialog.exec() or generation != scene.document_generation or item.scene() is not scene:
        return
    # The dialog's two answers are the operation's parameters. A guild that is gone, or
    # the same role again, is refused and ignored, as the old handler returned silently.
    try:
        guild_operations.add_to_guild(
            view.operation_context, item_id=str(item.item_id),
            guild_id=guild_combo.currentData(), role=role_combo.currentData(),
        )
    except OperationRefused as refused:
        if refused.code not in ("unchanged", "unknown_guild"):
            logger.warning("Plant not added to the guild: %s", refused)


def _remove_from_guild(view: Any, item: Any) -> None:
    """The 'Remove from guild' entry: the operation, never an exception out of a Qt slot."""
    try:
        guild_operations.remove_from_guild(view.operation_context, item_id=str(item.item_id))
    except OperationRefused as refused:
        if refused.code != "not_in_guild":
            logger.warning("Plant not removed from the guild: %s", refused)


def build_guild_actions(menu: Any, item: Any) -> None:
    """One builder shared by plant context menus, separate from bed actions."""
    if not is_plant_type(item.object_type) or item.scene() is None or not item.scene().views():
        return
    view = item.scene().views()[0]
    menu.addSeparator()
    add = bind_action(
        QCoreApplication.translate("GuildActions", "Add to guild…"),
        op="add_to_guild",
        parent=menu,
    )
    menu.addAction(add)
    identity = item.item_id
    scene = item.scene()
    generation = scene.document_generation
    def defer_add() -> None:
        timer = QTimer(view)
        timer.setSingleShot(True)
        def navigate() -> None:
            try:
                if generation != scene.document_generation:
                    return
                current = scene.find_item_by_id(UUID(str(identity)))
                if current is not None:
                    add_to_guild(current, view)
            except RuntimeError:
                pass
            finally:
                with contextlib.suppress(RuntimeError):
                    timer.deleteLater()
        timer.timeout.connect(navigate)
        timer.start(0)
    bind_signal(add.triggered, defer_add, op="add_to_guild")
    remove = bind_action(
        QCoreApplication.translate("GuildActions", "Remove from guild"),
        op="remove_from_guild",
        parent=menu,
    )
    menu.addAction(remove)
    remove.setEnabled(item.metadata.get("guild") is not None)
    bind_signal(remove.triggered, lambda: _remove_from_guild(view, item), op="remove_from_guild")
