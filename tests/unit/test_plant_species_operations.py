"""#1168 - a placed plant's species fields and a custom-library species.

``set_plant_species_fields`` and ``apply_custom_species`` (``ui/operations/properties.py``
and ``ui/operations/libraries.py``) are driven here without the app, over a scene, one
undo stack and a temporary custom-plant library. Every refusal leaves the plan, the
undo stack and the library untouched; every write is ONE undo step; the panel reads the
same species-field table the operation validates against (the drift test).
"""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.plant_species_fields import (
    SPECIES_FIELD_KEYS,
    SPECIES_FIELDS,
)
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services import plant_library as plant_library_module
from open_garden_planner.services.plant_library import PlantLibrary
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations import libraries as libraries_ops
from open_garden_planner.ui.operations import properties as properties_ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.panels.plant_database_panel import PlantDatabasePanel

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


def _species(*, spread: float = 60.0, data_source: str = "custom",
             source_id: str = "", family: str = "Solanaceae") -> dict[str, Any]:
    return PlantSpeciesData(
        scientific_name="Solanum lycopersicum",
        common_name="Tomato",
        family=family,
        max_spread_cm=spread,
        max_height_cm=200.0,
        data_source=data_source,
        source_id=source_id,
    ).to_dict()


def _plant(ctx: OpContext, **species: Any) -> CircleItem:
    data = _species(**species)
    item = CircleItem(200.0, 200.0, float(data["max_spread_cm"]) / 2.0, object_type=TREE)
    item.metadata["plant_species"] = data
    item.layer_id = ctx.scene.active_layer.id
    ctx.scene.addItem(item)
    return item


def _bed(ctx: OpContext) -> RectangleItem:
    item = RectangleItem(600.0, 200.0, 200.0, 100.0, object_type=ObjectType.RAISED_BED)
    item.layer_id = ctx.scene.active_layer.id
    ctx.scene.addItem(item)
    return item


def _state(item: Any) -> tuple[dict[str, Any], float | None]:
    """What a refusal must leave as it was: the whole species dict and the radius."""
    radius = getattr(item, "radius", None)
    return (
        copy.deepcopy(item.metadata.get("plant_species")),
        float(radius) if isinstance(radius, (int, float)) else None,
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


# -- declarations -----------------------------------------------------------------------


def test_set_plant_species_fields_is_registered() -> None:
    spec = OPERATIONS["set_plant_species_fields"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo, spec.params) == (
        "properties", "plan_write", "write_token", "one_step",
        ("item_id", "fields", "merge_into_last"),
    )


def test_apply_custom_species_is_registered() -> None:
    spec = OPERATIONS["apply_custom_species"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo, spec.params) == (
        "libraries", "plan_write", "write_token", "one_step",
        ("item_id", "plant_id", "apply_database_size", "allow_constrained",
         "allow_group_member"),
    )


# -- set_plant_species_fields -----------------------------------------------------------


def test_a_max_spread_edit_is_one_undo_step(ctx: OpContext) -> None:
    item = _plant(ctx)
    manager = ctx.command_manager
    depth = manager.undo_depth

    result = properties_ops.set_plant_species_fields(
        ctx, item_id=str(item.item_id), fields={"max_spread_cm": 45.0}
    )

    assert result["changed_fields"] == ["max_spread_cm"]
    assert result["max_spread_cm"] == 45.0
    assert result["radius_cm"] == pytest.approx(22.5)
    assert item.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert item.radius == pytest.approx(22.5)
    assert manager.undo_depth == depth + 1

    manager.undo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert item.radius == pytest.approx(30.0)
    manager.redo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert item.radius == pytest.approx(22.5)


def test_the_library_write_is_not_undone(ctx: OpContext, library: PlantLibrary) -> None:
    """An API-sourced record becomes a custom plant; undo restores the plan only."""
    item = _plant(ctx, data_source="perenual", source_id="api-7")
    manager = ctx.command_manager

    result = properties_ops.set_plant_species_fields(
        ctx, item_id=str(item.item_id), fields={"family": "Solanaceae edited"}
    )

    assert result["custom_plant_detail"] == "created"
    assert result["custom_plant_id"] == item.metadata["plant_species"]["source_id"]
    assert item.metadata["plant_species"]["data_source"] == "custom"
    stored = library.get_plant(result["custom_plant_id"])
    assert stored is not None and stored.family == "Solanaceae edited"
    assert library.stored_record(result["custom_plant_id"]) is not None

    manager.undo()
    assert item.metadata["plant_species"]["data_source"] == "perenual"
    assert item.metadata["plant_species"]["source_id"] == "api-7"
    assert library.get_plant(result["custom_plant_id"]) is not None, (
        "the library write is deliberately outside undo (#559)"
    )


def test_an_existing_custom_record_is_updated(ctx: OpContext, library: PlantLibrary) -> None:
    record = PlantSpeciesData.from_dict(_species())
    plant_id = library.add_plant(record)
    item = _plant(ctx, data_source="custom", source_id=plant_id)

    result = properties_ops.set_plant_species_fields(
        ctx, item_id=str(item.item_id), fields={"family": "Solanaceae edited"}
    )

    assert (result["custom_plant_id"], result["custom_plant_detail"]) == (
        plant_id, "updated")
    stored = library.get_plant(plant_id)
    assert stored.family == "Solanaceae edited"


def test_a_keystroke_merges_into_the_gesture(ctx: OpContext) -> None:
    """``merge_into_last`` folds a spin tick into the first step (the panel's rule)."""
    item = _plant(ctx)
    manager = ctx.command_manager
    depth = manager.undo_depth

    properties_ops.set_plant_species_fields(
        ctx, item_id=str(item.item_id), fields={"max_spread_cm": 45.0},
        merge_into_last=True,
    )
    properties_ops.set_plant_species_fields(
        ctx, item_id=str(item.item_id), fields={"max_spread_cm": 50.0},
        merge_into_last=True,
    )

    assert manager.undo_depth == depth + 1
    assert item.metadata["plant_species"]["max_spread_cm"] == 50.0
    assert item.radius == pytest.approx(25.0)
    manager.undo()
    assert item.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert item.radius == pytest.approx(30.0)


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"moon_phase": 3}, "unknown_field"),
        ({"max_spread_cm": "wide"}, "invalid_value"),
        ({"max_spread_cm": 20000}, "invalid_value"),
        ({"edible": 1}, "invalid_value"),
        ({"ph_min": 15.0}, "invalid_value"),
        ({"cycle": "forever"}, "invalid_value"),
        ({"nutrient_demand": "high"}, "invalid_value"),
        ({}, "unchanged"),
        ({"max_spread_cm": 60.0}, "unchanged"),
    ],
)
def test_bad_species_fields_are_refused(
    ctx: OpContext, library: PlantLibrary, fields: dict[str, Any], code: str
) -> None:
    item = _plant(ctx)
    _refused(
        code, ctx,
        lambda: properties_ops.set_plant_species_fields(
            ctx, item_id=str(item.item_id), fields=fields
        ),
        item=item, library=library,
    )


@pytest.mark.parametrize("kind", ["bed", "locked", "no_species"])
def test_a_non_target_plant_is_refused(
    ctx: OpContext, library: PlantLibrary, kind: str
) -> None:
    if kind == "bed":
        item = _bed(ctx)
        code = "not_a_plant"
    elif kind == "locked":
        item = _plant(ctx)
        ctx.scene.get_layer_by_id(item.layer_id).locked = True
        code = "locked_layer"
    else:
        item = CircleItem(200.0, 200.0, 20.0, object_type=TREE)
        ctx.scene.addItem(item)
        code = "no_species"
    _refused(
        code, ctx,
        lambda: properties_ops.set_plant_species_fields(
            ctx, item_id=str(item.item_id), fields={"family": "X"}
        ),
        item=item, library=library,
    )


def test_a_refused_library_write_changes_nothing(
    ctx: OpContext, library: PlantLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _plant(ctx)

    def refuse(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise OperationRefused("save_failed", "The custom plant could not be written")

    monkeypatch.setattr(libraries_ops, "save_custom_plant", refuse)
    _refused(
        "save_failed", ctx,
        lambda: properties_ops.set_plant_species_fields(
            ctx, item_id=str(item.item_id), fields={"family": "X"}
        ),
        item=item, library=library,
    )


# -- apply_custom_species ---------------------------------------------------------------


def _custom_record(library: PlantLibrary, *, spread: float = 80.0) -> str:
    return library.add_plant(
        PlantSpeciesData(
            scientific_name="Mentha scenario",
            common_name="Scenario mint",
            family="Lamiaceae",
            max_spread_cm=spread,
            max_height_cm=60.0,
            data_source="custom",
        )
    )


def test_a_custom_species_keeps_the_plant_and_is_one_undo_step(
    ctx: OpContext, library: PlantLibrary
) -> None:
    plant_id = _custom_record(library)
    item = _plant(ctx, spread=100.0)
    item.metadata["plant_instance"] = {"notes": "keep me"}
    item.metadata["seed_packet"] = {"species_name": "Tomato"}
    original_id = item.item_id
    manager = ctx.command_manager
    depth = manager.undo_depth

    result = libraries_ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=plant_id
    )

    assert result["action"] == "apply_custom_species"
    assert (result["item_id"], result["plant_id"]) == (str(original_id), plant_id)
    assert item.item_id == original_id, "the plant keeps its id"
    assert item.metadata["plant_instance"]["notes"] == "keep me"
    assert item.metadata["seed_packet"] == {"species_name": "Tomato"}
    species = item.metadata["plant_species"]
    assert (species["scientific_name"], species["source_id"]) == (
        "Mentha scenario", plant_id)
    assert item.radius == pytest.approx(40.0), "the footprint adopts max_spread_cm"
    assert manager.undo_depth == depth + 1

    manager.undo()
    assert item.metadata["plant_species"]["scientific_name"] == "Solanum lycopersicum"
    assert item.radius == pytest.approx(50.0)
    assert item.metadata["plant_instance"]["notes"] == "keep me"
    manager.redo()
    assert item.metadata["plant_species"]["scientific_name"] == "Mentha scenario"
    assert item.radius == pytest.approx(40.0)


@pytest.mark.parametrize(
    ("apply_database_size", "radius", "override"),
    [(False, 50.0, 25.0), (True, 40.0, None)],
)
def test_apply_database_size_settles_a_spacing_override(
    ctx: OpContext, library: PlantLibrary, apply_database_size: bool,
    radius: float, override: float | None,
) -> None:
    plant_id = _custom_record(library)
    item = _plant(ctx, spread=100.0)
    item.spacing_radius_cm = 25.0  # a manual override the record disagrees with

    libraries_ops.apply_custom_species(
        ctx, item_id=str(item.item_id), plant_id=plant_id,
        apply_database_size=apply_database_size,
    )

    assert item.radius == pytest.approx(radius)
    assert item.spacing_radius_cm == override


@pytest.mark.parametrize("kind", ["unknown", "bed", "locked", "unchanged"])
def test_apply_custom_species_refusals(
    ctx: OpContext, library: PlantLibrary, kind: str
) -> None:
    plant_id = _custom_record(library)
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
        libraries_ops.apply_custom_species(
            ctx, item_id=str(item.item_id), plant_id=plant_id
        )
        target = plant_id
        code = "unchanged"
    else:
        item = _plant(ctx)
        target = "no-such-plant"
        code = "unknown_plant"
    _refused(
        code, ctx,
        lambda: libraries_ops.apply_custom_species(
            ctx, item_id=str(item.item_id), plant_id=target
        ),
        item=item, library=library,
    )


# -- the one table ----------------------------------------------------------------------


def test_the_panel_edits_exactly_the_table(qtbot: Any) -> None:
    """The drift test: every table row has its panel widget, and no row is forgotten."""
    panel = PlantDatabasePanel()
    qtbot.addWidget(panel)
    for field in SPECIES_FIELDS:
        assert getattr(panel, field.widget, None) is not None, field
    values = panel._species_form_values()
    assert tuple(values) == SPECIES_FIELD_KEYS
    assert len(panel._species_form_signature()) == len(SPECIES_FIELDS)
