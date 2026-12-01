"""Temporary app-wide libraries for the tests of #822 (plant lists, seeds, custom plants, guilds).

``tests/conftest.py`` already points the app's data folder at a per-process temporary root,
but the libraries are module singletons that outlive a test (and a worker runs many). A test
that changes one must start from an empty library and leave nothing behind, so it builds its
own under ``tmp_path`` and either hands them to an operation through a stand-in source
(``library_context``) or, for a real app, swaps the singletons (``isolate_app_libraries``).

Nothing here touches the user's real data: every path is under ``root``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.models import plant_lists, seed_inventory
from open_garden_planner.models.plant_lists import PlantListStore
from open_garden_planner.models.seed_inventory import SeedInventoryStore
from open_garden_planner.services import guild_library, plant_library
from open_garden_planner.services.guild_library import GuildLibrary
from open_garden_planner.services.plant_library import PlantLibrary
from open_garden_planner.ui.operations.context import OpContext


@dataclass
class Libraries:
    """One temporary instance of each store."""

    root: Path
    plant_lists: PlantListStore
    seeds: SeedInventoryStore
    plants: PlantLibrary
    guilds: GuildLibrary

    def state(self) -> dict[str, Any]:
        """Everything the stores hold, as plain data, for "a refusal changed nothing"."""
        return {
            "lists": [pl.to_dict() for pl in self.plant_lists.all_lists()],
            "seeds": [p.to_dict() for p in self.seeds.all()],
            "plants": {pid: plant.to_dict() for pid, plant in self.plants.get_all_plants()},
            "guilds": sorted(self.guilds.user_paths),
            "files": {
                f"{path.parent.name}/{path.name}": path.read_bytes()
                for folder in (self.root, self.root / "guilds")
                for path in sorted(folder.glob("*.json"))
            },
        }


def make_libraries(root: Path, monkeypatch: pytest.MonkeyPatch) -> Libraries:
    """Empty libraries under ``root``; the modules that default to the app data folder follow."""
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(plant_library, "get_app_data_dir", lambda: root)
    monkeypatch.setattr(guild_library, "get_app_data_dir", lambda: root)
    return Libraries(
        root=root,
        plant_lists=PlantListStore(root / "plant_lists.json"),
        seeds=SeedInventoryStore(root / "seed_inventory.json"),
        plants=PlantLibrary(),
        guilds=GuildLibrary(user_dir=root / "guilds"),
    )


def isolate_app_libraries(root: Path, monkeypatch: pytest.MonkeyPatch) -> Libraries:
    """Swap the app-wide singletons for temporary ones, so a real app uses them."""
    libs = make_libraries(root, monkeypatch)
    monkeypatch.setattr(plant_lists, "_STORE", libs.plant_lists)
    monkeypatch.setattr(seed_inventory, "_store", libs.seeds)
    monkeypatch.setattr(plant_library, "_library_instance", libs.plants)
    return libs


def library_context(libs: Libraries, **extra: Any) -> OpContext:
    """An ``OpContext`` over ``libs`` and nothing else (``extra``: ``canvas_scene`` ...)."""
    return OpContext(
        SimpleNamespace(
            plant_list_store=libs.plant_lists,
            seed_inventory=libs.seeds,
            plant_library=libs.plants,
            guild_library=libs.guilds,
            **extra,
        )
    )
