"""Custom plant library for storing user-defined plant species."""

import contextlib
import json
import uuid
from pathlib import Path
from typing import Any

from open_garden_planner.models import storage_paths
from open_garden_planner.models.atomic_io import atomic_write_text
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.models.storage_paths import get_app_data_dir as get_app_data_dir


class PlantLibrary:
    """Manages a library of custom plant species.

    Stores user-defined plants in a JSON file in the user's Documents library
    (``<Documents>/Open Garden Planner/Library/custom_plants.json``, #767).
    Plants are indexed by a unique ID for easy retrieval and deletion.
    """

    LIBRARY_FILENAME = "custom_plants.json"

    def __init__(self) -> None:
        """Initialize the plant library."""
        self._plants: dict[str, PlantSpeciesData] = {}
        self._library_path = storage_paths.get_library_dir() / self.LIBRARY_FILENAME
        self._load()

    def copy_for_staging(self, directory: Path) -> "PlantLibrary":
        """A private copy of this library for a dialog that stages its edits (#1219).

        The copy owns a JSON file under ``directory`` and deep-copies every plant, so a
        staged add, update or delete is written only there. The dialog replays the
        difference through the real library's operations on OK; Cancel simply drops the
        copy, and the real ``custom_plants.json`` was never touched.
        """
        staged: PlantLibrary = PlantLibrary.__new__(PlantLibrary)
        staged._plants = {
            plant_id: PlantSpeciesData.from_dict(plant.to_dict())
            for plant_id, plant in self._plants.items()
        }
        staged._library_path = Path(directory) / self.LIBRARY_FILENAME
        # The temp file is created by the first staged write; a dialog that only
        # browses or cancels writes nothing at all.
        return staged

    def _load(self) -> None:
        """Load custom plants from the library file."""
        if not self._library_path.exists():
            return

        try:
            with open(self._library_path, encoding="utf-8") as f:
                data = json.load(f)

            # Load plants from the file
            for plant_id, plant_data in data.get("plants", {}).items():
                try:
                    self._plants[plant_id] = PlantSpeciesData.from_dict(plant_data)
                except (KeyError, ValueError):
                    # Skip invalid entries
                    continue

        except (json.JSONDecodeError, OSError):
            # If file is corrupted, start with empty library
            self._plants = {}

    def save_checked(self) -> None:
        """Write the library file and RAISE ``OSError`` when that fails.

        ``_save`` (used by every UI caller) deliberately swallows a write error; a caller
        that must not report success without persistence (the agent's
        ``set_plant_recipe`` ``library`` target) uses this instead.

        The file is replaced atomically (issue #1040 senior review): the previous bytes
        stay intact if serialising or writing fails, so a full disk can never leave a
        truncated library that the tolerant loader would read as empty.
        """
        data = {
            "version": "1.0",
            "plants": {
                plant_id: plant.to_dict() for plant_id, plant in self._plants.items()
            },
        }
        text = json.dumps(data, indent=2)
        self._library_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self._library_path, text, fsync=True)

    def _save(self) -> None:
        """Save custom plants to the library file (a write failure is ignored)."""
        # Silently fail if we can't write
        with contextlib.suppress(OSError):
            self.save_checked()

    def add_plant(self, plant: PlantSpeciesData) -> str:
        """Add a custom plant to the library.

        Args:
            plant: The plant species data to add

        Returns:
            The unique ID assigned to the plant
        """
        # Ensure it's marked as custom
        plant.data_source = "custom"
        if not plant.source_id:
            plant.source_id = str(uuid.uuid4())

        plant_id = plant.source_id
        self._plants[plant_id] = plant
        self._save()
        return plant_id

    def update_plant(self, plant_id: str, plant: PlantSpeciesData) -> bool:
        """Update an existing plant in the library.

        Args:
            plant_id: The ID of the plant to update
            plant: The updated plant data

        Returns:
            True if the plant was found and updated, False otherwise
        """
        if plant_id not in self._plants:
            return False

        plant.data_source = "custom"
        plant.source_id = plant_id
        self._plants[plant_id] = plant
        self._save()
        return True

    def update_plant_checked(self, plant_id: str, plant: PlantSpeciesData) -> bool:
        """``update_plant`` that treats the write as part of the operation.

        Returns False when the plant is unknown. When the file cannot be written the
        in-memory entry is put back and ``OSError`` is raised, so the library never holds
        a value the disk does not (the agent's ``set_plant_recipe`` ``library`` target,
        including its undo, uses this instead of the swallowing ``update_plant``).
        """
        previous = self._plants.get(plant_id)
        if previous is None:
            return False
        plant.data_source = "custom"
        plant.source_id = plant_id
        self._plants[plant_id] = plant
        try:
            self.save_checked()
        except OSError:
            self._plants[plant_id] = previous
            raise
        return True

    def remove_plant(self, plant_id: str) -> bool:
        """Remove a plant from the library.

        Args:
            plant_id: The ID of the plant to remove

        Returns:
            True if the plant was found and removed, False otherwise
        """
        if plant_id not in self._plants:
            return False

        del self._plants[plant_id]
        self._save()
        return True

    def remove_plant_checked(self, plant_id: str) -> bool:
        """Remove a plant and RAISE ``OSError`` when the write fails.

        The removed record is put back in memory on failure, so the library never
        holds a value the disk does not (the delete operation reports the cause).
        """
        previous = self._plants.get(plant_id)
        if previous is None:
            return False
        del self._plants[plant_id]
        try:
            self.save_checked()
        except OSError:
            self._plants[plant_id] = previous
            raise
        return True

    def stored_record(self, plant_id: str) -> dict[str, Any] | None:
        """The plant as the library FILE holds it now, or ``None`` when it is not there.

        ``_save`` swallows a failed write, so the in-memory entry says nothing about the
        disk. A caller that must know (an operation that refuses when the write was lost)
        reads the file back with this."""
        try:
            with open(self._library_path, encoding="utf-8") as f:
                stored = json.load(f).get("plants", {}).get(plant_id)
        except (OSError, ValueError, AttributeError):
            return None
        return stored if isinstance(stored, dict) else None

    def get_plant(self, plant_id: str) -> PlantSpeciesData | None:
        """Get a plant by its ID.

        Args:
            plant_id: The ID of the plant to retrieve

        Returns:
            The plant data, or None if not found
        """
        return self._plants.get(plant_id)

    def get_all_plants(self) -> list[tuple[str, PlantSpeciesData]]:
        """Get all plants in the library with their IDs.

        Returns:
            List of tuples (plant_id, plant_data) for all custom plants
        """
        return list(self._plants.items())

    def search_plants(self, query: str) -> list[PlantSpeciesData]:
        """Search for plants by name.

        Args:
            query: Search query (matches scientific name, common name, or family)

        Returns:
            List of matching plants
        """
        query_lower = query.lower()
        results = []

        for plant in self._plants.values():
            if (
                query_lower in plant.scientific_name.lower()
                or query_lower in plant.common_name.lower()
                or query_lower in plant.family.lower()
            ):
                results.append(plant)

        return results

    @property
    def count(self) -> int:
        """Get the number of plants in the library."""
        return len(self._plants)

    def to_dict(self) -> dict[str, Any]:
        """Export the library as a dictionary for project file inclusion.

        Returns:
            Dictionary representation of the library
        """
        return {
            plant_id: plant.to_dict() for plant_id, plant in self._plants.items()
        }

    def import_from_dict(self, data: dict[str, Any]) -> int:
        """Import plants from a dictionary (e.g., from a project file).

        Only imports plants that don't already exist in the library.

        Args:
            data: Dictionary mapping plant IDs to plant data

        Returns:
            Number of plants imported
        """
        imported = 0
        for plant_id, plant_data in data.items():
            if plant_id not in self._plants:
                try:
                    plant = PlantSpeciesData.from_dict(plant_data)
                    plant.data_source = "custom"
                    plant.source_id = plant_id
                    self._plants[plant_id] = plant
                    imported += 1
                except (KeyError, ValueError):
                    continue

        if imported > 0:
            self._save()

        return imported

    def _merge_imported_plants(
        self, incoming: dict[str, PlantSpeciesData]
    ) -> tuple[int, int]:
        """Merge validated library-export plants: keep existing ids, add missing ones.

        Private on purpose: the library import operation in ``ui/operations/libraries.py``
        is the one caller. Saves once, atomically; an ``OSError`` restores memory.
        """
        added = 0
        skipped = 0
        added_ids: list[str] = []
        for plant_id, plant in incoming.items():
            if plant_id in self._plants:
                skipped += 1
                continue
            copy = PlantSpeciesData.from_dict(plant.to_dict())
            copy.data_source = "custom"
            copy.source_id = plant_id
            self._plants[plant_id] = copy
            added_ids.append(plant_id)
            added += 1
        if added:
            try:
                self.save_checked()
            except OSError:
                for plant_id in added_ids:
                    self._plants.pop(plant_id, None)
                raise
        return added, skipped


# Singleton instance for app-wide access
_library_instance: PlantLibrary | None = None


def get_plant_library() -> PlantLibrary:
    """Get the singleton plant library instance.

    Returns:
        The global PlantLibrary instance
    """
    global _library_instance
    if _library_instance is None:
        _library_instance = PlantLibrary()
    return _library_instance
