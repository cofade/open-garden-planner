"""Single property write path for selected-plant species trait snapshots."""

from copy import deepcopy
from typing import Any

from PyQt6.QtCore import QCoreApplication


def species_display_name(species: dict[str, Any]) -> str:
    """Translate catalog labels without changing saved names or species identity."""
    name = species.get("common_name") or species.get("scientific_name", "")
    return QCoreApplication.translate("GalleryData", name)


def apply_trait(item: Any, value: Any, *, field: str) -> None:
    """Write one trait into the plant's species snapshot (a trait command's apply).

    ``None`` removes the key: the undo of a trait the snapshot never stored puts
    the snapshot back exactly as it was (#816).
    """
    species = item.metadata.get("plant_species")
    if isinstance(species, dict):
        if value is None:
            species.pop(field, None)
        else:
            species[field] = deepcopy(value)
        item.update()


def change_trait(item: Any, field: str, value: Any) -> bool:
    """One gesture, one undo step, no mutation of the machine-wide library.

    The agent's ``set_plant_details`` (#826), whose trait command comes from
    ``object_property_apply.trait_command`` (#816). Returns ``False`` when nothing
    changed. A refusal is not one the panel's layer combo and function list produce
    (they offer the table's own values): it is logged, never raised out of a Qt slot.
    """
    import logging

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.properties import edit_plant_details

    try:
        return edit_plant_details(None, item, {field: value})
    except OperationRefused as refused:
        logging.getLogger(__name__).warning("Trait edit refused: %s", refused)
        return False
