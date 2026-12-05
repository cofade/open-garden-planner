"""#1168 - applying a custom-library species to a placed plant.

``apply_custom_species`` (``ui/operations/libraries.py``) is driven here without the app,
over a scene, one undo stack and a temporary custom-plant library. Its rule is the Plant
Details panel's field edit (``merge_calendar_data``, the edited ``family``/
``nutrient_demand`` kept, ``PlantSpeciesEditCommand``, the panel's
``_species_resize_radii`` footprint rule), for every caller; the command also changes the
plant's species STRING so the picture follows a different species. Every refusal leaves the
plan, the undo stack and the library untouched; every write is ONE undo step.
"""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services import plant_library as plant_library_module
from open_garden_planner.services.plant_library import PlantLibrary
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations import libraries as ops
from open_garden_planner.ui.operations.context import OpContext

TREE = ObjectType.TREE


@pytest.fixture()
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PlantLibrary:
    """An empty custom-plant library under ``tmp_path`` (never the user's data folder)."""
    monkeypatch.setattr(plant_library_module, "get_app_data_dir", lambda: tmp_path)
    return PlantLibrary()


@pytest.fixture()
def ctx(qtbot: Any, library: PlantLibrary) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view, plant_library=library)
    )


def _species(*, spread: float = 60.0, family: str = "Solanaceae") -> dict[str, Any]:
    return PlantSpeciesData(
        scientific_name="Solanum lycopersicum",
        common_name="Tomato",
        family=family,
        max_spread_cm=spread,
        max_height_cm=200.0,
        nutrient_demand="heavy",
        data_source="custom",
    ).to_dict()


def _plant(ctx: OpContext, *, radius: float | None = None, **species: Any) -> CircleItem:
    from open_garden_planner.services.bundled_species_db import merge_calendar_data

    data = merge_calendar_data(_species(**species))
    item = CircleItem(
        200.0, 200.0, radius if radius is not None else float(data["max_spread_cm"]) / 2.0,
        object_type=TREE,
    )
    item.metadata["plant_species"] = data
    item.plant_species = "Tomato"
    item.layer_id = ctx.scene.active_layer.id
    ctx.scene.addItem(item)
    return item


def _bare_plant(ctx: OpContext, radius: float = 30.0) -> CircleItem:
    item = CircleItem(200.0, 200.0, radius, object_type=TREE)
    item.layer_id = ctx.scene.active_layer.id
    ctx.scene.addItem(item)
    return item


def _bed(ctx: OpContext) -> RectangleItem:
    item = RectangleItem(600.0, 200.0, 200.0, 100.0, object_type=ObjectType.RAISED_BED)
    item.layer_id = ctx.scene.active_layer.id
    ctx.scene.addItem(item)
    return item


def _record(
    library: PlantLibrary, *, spread: float | None = 45.0, family: str = "Solanaceae",
    nutrient_demand: str = "heavy", scientific_name: str = "Solanum lycopersicum",
    common_name: str = "Tomato",
) -> str:
    return library.add_plant(
        PlantSpeciesData(
            scientific_name=scientific_name,
            common_name=common_name,
            family=family,
            max_spread_cm=spread,
            max_height_cm=200.0,
            nutrient_demand=nutrient_demand,
            data_source="custom",
        )
    )


def _state(item: Any) -> tuple[dict[str, Any], float | None, float | None]:
    radius = getattr(item, "radius", None)
    return (
        copy.deepcopy(item.metadata.get("plant_species")),
        float(radius) if isinstance(radius, (int, float)) else None,
        getattr(item, "spacing_radius_cm", None),
    )


def _refused(
    code: str, ctx: OpContext, call: Any, *, item: Any, library: PlantLibrary
) -> None:
    before, depth = _state(item), ctx.command_manager.undo_depth
    stored = {pid: p.to_dict() for pid, p in library.get_all_plants()}
    with pytest.raises(OperationRefused) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, str(caught.value))
    assert _state(item) == before, "a refusal changed the plant"
    assert ctx.command_manager.undo_depth == depth, "a refusal pushed a step"
    assert {pid: p.to_dict() for pid, p in library.get_all_plants()} == stored, (
        "a refusal changed the library"
    )


# -- declaration ------------------------------------------------------------------------


def test_apply_custom_species_is_registered() -> None:
    spec = OPERATIONS["apply_custom_species"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo, spec.params) == (
        "libraries", "plan_write", "write_token", "one_step",
        ("item_id", "plant_id", "merge_into_last", "allow_constrained",
         "allow_group_member"),
    )


# -- the panel's field-edit rule --------------------------------------------------------


def test_the_field_edit_follows_the_species_size(ctx: OpContext, library: PlantLibrary) -> None:
    """The tomato acceptance: max spread 60 -> 45 shrinks the footprint to 22.5."""
    plant_id = _record(library, spread=45.0)
    item = _plant(ctx, spread=60.0)
    item.metadata["plant_instance"] = {"notes": "keep me"}
    item.metadata["seed_packet"] = {"species_name": "Tomato"}
    original_id = item.item_id
    manager = ctx.command_manager
    depth = manager.undo_depth

    result = ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    assert result["item_id"] == str(item.item_id)
    assert result["plant_id"] == plant_id
    assert result["changed_fields"] == ["max_spread_cm"]
    assert result["radius_cm"] == pytest.approx(22.5)
    assert result["max_spread_cm"] == 45.0
    assert item.item_id == original_id, "the plant keeps its id"
    assert item.metadata["plant_instance"]["notes"] == "keep me"
    assert item.metadata["seed_packet"] == {"species_name": "Tomato"}
    assert item.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert item.metadata["plant_species"]["source_id"] == plant_id
    assert item.radius == pytest.approx(22.5)
    assert manager.undo_depth == depth + 1

    manager.undo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert item.radius == pytest.approx(30.0)
    assert item.metadata["plant_instance"]["notes"] == "keep me"
    manager.redo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert item.radius == pytest.approx(22.5)


def test_the_edited_family_and_demand_are_kept(ctx: OpContext, library: PlantLibrary) -> None:
    """The bundled Tomato overlay must not discard the library record's edited fields."""
    plant_id = _record(library, family="Customaceae", nutrient_demand="light")
    item = _plant(ctx)

    ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    species = item.metadata["plant_species"]
    assert species["family"] == "Customaceae", species
    assert species["nutrient_demand"] == "light", species


def test_a_manual_spacing_override_keeps_the_footprint(
    ctx: OpContext, library: PlantLibrary
) -> None:
    plant_id = _record(library, spread=45.0)
    item = _plant(ctx, spread=60.0)
    item.spacing_radius_cm = 20.0

    result = ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    assert item.radius == pytest.approx(30.0), "the manual override wins"
    assert item.spacing_radius_cm == 20.0
    assert result["radius_cm"] == pytest.approx(30.0)
    assert result["changed_fields"] == ["max_spread_cm"]


def test_a_measured_current_spread_keeps_the_footprint(
    ctx: OpContext, library: PlantLibrary
) -> None:
    plant_id = _record(library, spread=45.0)
    item = _plant(ctx, spread=60.0)
    item.metadata["plant_instance"] = {"current_spread_cm": 50.0}

    ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    assert item.radius == pytest.approx(30.0)
    assert item.metadata["plant_instance"]["current_spread_cm"] == 50.0


def test_a_hand_placed_footprint_keeps_its_size(ctx: OpContext, library: PlantLibrary) -> None:
    plant_id = _record(library, spread=45.0)
    item = _plant(ctx, spread=60.0, radius=45.0)  # not max_spread / 2

    ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    assert item.radius == pytest.approx(45.0)
    assert item.metadata["plant_species"]["max_spread_cm"] == 45.0


def test_a_plant_without_a_species_adopts_the_record(ctx: OpContext, library: PlantLibrary) -> None:
    plant_id = _record(library, spread=45.0)
    item = _bare_plant(ctx, radius=30.0)

    ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)

    assert item.metadata["plant_species"]["source_id"] == plant_id
    assert item.radius == pytest.approx(22.5)


def test_a_keystroke_merges_into_the_gesture(ctx: OpContext, library: PlantLibrary) -> None:
    first = _record(library, spread=45.0)
    second = _record(library, spread=50.0)
    item = _plant(ctx, spread=60.0)
    manager = ctx.command_manager
    depth = manager.undo_depth

    ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=first, merge_into_last=True
    )
    ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=second, merge_into_last=True
    )

    assert manager.undo_depth == depth + 1
    assert item.metadata["plant_species"]["max_spread_cm"] == 50.0
    assert item.radius == pytest.approx(25.0)
    manager.undo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert item.radius == pytest.approx(30.0)


def test_a_merge_gesture_that_clears_max_spread_redoes_the_committed_footprint(
    ctx: OpContext, library: PlantLibrary
) -> None:
    """A merged tick that leaves geometry alone must keep the gesture's last radius.

    Shrinking 60 -> 45 applies 22.5; clearing Max Spread in the same gesture keeps the
    footprint. Redo must restore the COMMITTED 22.5, not the undone 30 (#1168).
    """
    shrink = _record(library, spread=45.0)
    cleared = _record(library, spread=None)
    item = _plant(ctx, spread=60.0)
    manager = ctx.command_manager
    depth = manager.undo_depth

    ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=shrink, merge_into_last=True
    )
    ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=cleared, merge_into_last=True
    )

    assert manager.undo_depth == depth + 1
    committed_species = copy.deepcopy(item.metadata["plant_species"])
    committed_radius = item.radius
    assert committed_species["max_spread_cm"] is None
    assert committed_radius == pytest.approx(22.5)

    manager.undo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert item.radius == pytest.approx(30.0)

    manager.redo()
    assert item.metadata["plant_species"] == committed_species
    assert item.radius == pytest.approx(committed_radius)


# -- a genuine species change ------------------------------------------------------------


def test_a_different_species_changes_the_plant_name_and_picture(
    ctx: OpContext, library: PlantLibrary
) -> None:
    """#1168 P0: the plant's species STRING (what the sprite resolver paints) changes."""
    from open_garden_planner.ui.plant_species_assignment import species_display_name

    plant_id = _record(
        library, spread=80.0, scientific_name="Mentha spicata", common_name="Mint",
        family="Lamiaceae", nutrient_demand="light",
    )
    item = _plant(ctx, spread=60.0)
    assert item.plant_species == "Tomato"
    manager = ctx.command_manager
    depth = manager.undo_depth
    expected_name = species_display_name(
        item, library.get_plant(plant_id).to_dict()
    )

    result = ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=plant_id
    )

    assert {
        "scientific_name", "common_name", "family", "nutrient_demand", "max_spread_cm",
    } <= set(result["changed_fields"]), result["changed_fields"]
    assert item.plant_species == expected_name != "Tomato"
    assert item.metadata["plant_species"]["scientific_name"] == "Mentha spicata"
    assert item.radius == pytest.approx(40.0)  # old species 60 -> new 80
    assert manager.undo_depth == depth + 1

    manager.undo()
    assert item.plant_species == "Tomato"
    assert item.metadata["plant_species"]["scientific_name"] == "Solanum lycopersicum"
    assert item.radius == pytest.approx(30.0)
    manager.redo()
    assert item.plant_species == expected_name
    assert item.metadata["plant_species"]["scientific_name"] == "Mentha spicata"
    assert item.radius == pytest.approx(40.0)


def test_undo_of_a_legacy_empty_sprite_name_restores_the_exact_state(
    ctx: OpContext, library: PlantLibrary
) -> None:
    """A loaded plant may have species data and NO sprite string; undo must keep it that
    way, not write a metadata-derived name into the saved file (#1168 final review)."""
    from open_garden_planner.core.project import ProjectManager

    plant_id = _record(library, spread=45.0)
    item = _plant(ctx, spread=60.0)
    item.plant_species = ""  # valid legacy state: metadata present, no sprite name
    before = copy.deepcopy(ProjectManager._serialize_item(item))
    assert "plant_species" not in before

    ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)
    assert item.plant_species, "the applied record names the plant"
    applied = ProjectManager._serialize_item(item)
    assert applied["plant_species"] == item.plant_species

    ctx.command_manager.undo()
    after = copy.deepcopy(ProjectManager._serialize_item(item))
    assert item.plant_species == ""
    assert "plant_species" not in after, "undo wrote a name the plant never had"
    assert after == before


# -- refusals ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["unknown", "bed", "locked", "unchanged"])
def test_apply_custom_species_refusals(
    ctx: OpContext, library: PlantLibrary, kind: str
) -> None:
    plant_id = _record(library)
    if kind == "bed":
        item = _bed(ctx)
        target = plant_id
        code = "not_a_plant"
    elif kind == "locked":
        item = _plant(ctx)
        ctx.scene.get_layer_by_id(item.layer_id).locked = True
        target = plant_id
        code = "locked_layer"
    elif kind == "unchanged":
        item = _plant(ctx)
        ops.apply_custom_species(ctx, item_id=str(item.item_id), plant_id=plant_id)
        target = plant_id
        code = "unchanged"
    else:
        item = _plant(ctx)
        target = "no-such-plant"
        code = "unknown_plant"
    _refused(
        code, ctx,
        lambda: ops.apply_custom_species(
            ctx, item_id=str(item.item_id), plant_id=target
        ),
        item=item, library=library,
    )
