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
    """One gesture, one command, no mutation of the machine-wide library.

    The command comes from ``object_property_apply.trait_command`` (#816).
    """
    from open_garden_planner.ui.object_property_apply import trait_command

    command = trait_command(item, field, value, checked=False)
    if command is None:
        return False
    scene = item.scene()
    views = scene.views() if scene is not None else []
    if not views:
        return False
    views[0].command_manager.execute(command)
    return True
