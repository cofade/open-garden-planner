"""``replace_species``: many plants, ONE undo step, through the assignment ``set_species`` uses (#832)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.services.bundled_species_db import lookup_species, merge_calendar_data
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import replace_species
from open_garden_planner.ui.plant_species_assignment import apply_species_to_item

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _plant(ctx: OpContext, species: str | None, x: float = 300.0) -> CircleItem:
    plant = CircleItem(center_x=x, center_y=x, radius=15.0, object_type=ObjectType.PERENNIAL)
    ctx.scene.addItem(plant)
    if species is not None:
        apply_species_to_item(plant, merge_calendar_data(dict(lookup_species(species))))
    ctx.command_manager.clear()
    return plant


def _ids(*items: Any) -> list[str]:
    return [str(i.item_id) for i in items]


def _key(plant: Any) -> str | None:
    species = plant.metadata.get("plant_species")
    return species.get("scientific_name") if isinstance(species, dict) else None


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def test_registered_as_a_token_gated_plan_write() -> None:
    spec = OPERATIONS["replace_species"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "editing", "plan_write", "write_token", "one_step")


def test_many_plants_change_in_one_undo_step_and_one_undo_restores_them(ctx: OpContext) -> None:
    plants = [_plant(ctx, "Lettuce", 300.0 * (i + 1)) for i in range(3)]
    before = [(p.radius, p.plant_species, dict(p.metadata["plant_species"])) for p in plants]

    result = replace_species(ctx, item_ids=_ids(*plants), species="Spinach")

    assert result["action"] == "replace_species" and result["species_key"] == "Spinacia oleracea"
    assert result["item_ids"] == _ids(*plants) and result["skipped_item_ids"] == []
    assert _depth(ctx) == 1, "three plants, one step"
    assert ctx.command_manager.undo_description == "Apply species data"
    for plant in plants:
        assert _key(plant) == "Spinacia oleracea"
        assert plant.radius == 15.0, "Spinach spreads 30 cm: the footprint adopts it"
    ctx.command_manager.undo()
    assert [(p.radius, p.plant_species, p.metadata["plant_species"]) for p in plants] == before
    assert _depth(ctx) == 0


def test_the_footprint_follows_the_species_unless_a_manual_override_conflicts(
    ctx: OpContext,
) -> None:
    kept, applied = _plant(ctx, "Lettuce", 300.0), _plant(ctx, "Lettuce", 900.0)
    for plant in (kept, applied):
        plant.spacing_radius_cm = 99.0  # a manual spacing override that differs from the database
    replace_species(ctx, item_ids=_ids(kept), species="Tomato", apply_database_size=False)
    assert kept.spacing_radius_cm == 99.0, "false keeps the user's value"
    ctx.command_manager.undo()
    replace_species(ctx, item_ids=_ids(applied), species="Tomato", apply_database_size=True)
    assert applied.spacing_radius_cm is None, "true clears the override"
    assert applied.radius == 45.0, "Tomato spreads 90 cm"


def test_a_plant_that_already_has_the_species_is_skipped_and_reported(ctx: OpContext) -> None:
    done, todo = _plant(ctx, "Spinach", 300.0), _plant(ctx, "Lettuce", 900.0)
    result = replace_species(ctx, item_ids=_ids(done, todo), species="Spinach")
    assert result["item_ids"] == _ids(todo) and result["skipped_item_ids"] == _ids(done)
    assert _depth(ctx) == 1


@pytest.mark.parametrize("by", ["Spinach", "spinach", "Spinacia oleracea"])
def test_the_species_is_found_by_common_scientific_name_or_alias(
    ctx: OpContext, by: str
) -> None:
    plant = _plant(ctx, "Lettuce")
    replace_species(ctx, item_ids=_ids(plant), species=by)
    assert _key(plant) == "Spinacia oleracea"


def test_a_plant_without_a_species_gets_one(ctx: OpContext) -> None:
    plant = _plant(ctx, None)
    replace_species(ctx, item_ids=_ids(plant), species="Basil")
    assert _key(plant) == "Ocimum basilicum"


def _untouched(ctx: OpContext, plants: list[Any], code: str | None, **call: Any) -> None:
    depth = _depth(ctx)
    keys = [_key(p) for p in plants]
    with pytest.raises(ValueError) as refused:
        replace_species(ctx, **call)
    if code is not None:
        assert isinstance(refused.value, OperationRefused) and refused.value.code == code
    assert str(refused.value)
    assert _depth(ctx) == depth and [_key(p) for p in plants] == keys


def test_every_refusal_leaves_the_plan_alone(ctx: OpContext) -> None:
    a, b = _plant(ctx, "Lettuce", 300.0), _plant(ctx, "Lettuce", 900.0)
    plants = [a, b]
    _untouched(ctx, plants, "unknown_species", item_ids=_ids(a, b), species="Moon cheese")
    _untouched(ctx, plants, "unknown_species", item_ids=_ids(a), species="")
    _untouched(ctx, plants, "empty_list", item_ids=[], species="Spinach")
    _untouched(ctx, plants, "repeated_id", item_ids=_ids(a, a), species="Spinach")
    _untouched(ctx, plants, "not_a_bool", item_ids=_ids(a), species="Spinach",
               apply_database_size="yes")
    _untouched(ctx, plants, None, item_ids=[UNKNOWN], species="Spinach")
    # a half-valid list is refused whole: the unknown id comes after a valid plant
    _untouched(ctx, plants, None, item_ids=[*_ids(a), UNKNOWN], species="Spinach")
    # every plant already has it: nothing to change, no empty step
    _untouched(ctx, plants, "unchanged", item_ids=_ids(a, b), species="Lettuce")


def test_a_non_plant_is_refused_by_name(ctx: OpContext) -> None:
    plant = _plant(ctx, "Lettuce")
    bed = RectangleItem(x=100.0, y=100.0, width=100.0, height=80.0,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    depth = _depth(ctx)
    with pytest.raises(ValueError, match="not a plant"):
        replace_species(ctx, item_ids=_ids(plant, bed), species="Spinach")
    assert _depth(ctx) == depth and _key(plant) == "Lactuca sativa"


def test_a_constrained_plant_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    a, b = _plant(ctx, "Lettuce", 300.0), _plant(ctx, "Lettuce", 900.0)
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(a.item_id, AnchorType.CENTER), AnchorRef(b.item_id, AnchorType.CENTER), 600.0)
    with pytest.raises(OperationRefused, match="constraint") as refused:
        replace_species(ctx, item_ids=_ids(a), species="Spinach")
    assert refused.value.code == "constrained"  # the shared preflight's code
    assert _key(a) == "Lactuca sativa" and _depth(ctx) == 0


def test_a_plant_on_a_locked_layer_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    plant = _plant(ctx, "Lettuce")
    plant.layer_id = layer.id
    layer.locked = True
    with pytest.raises(ValueError, match="locked layer"):
        replace_species(ctx, item_ids=_ids(plant), species="Spinach")
    assert _depth(ctx) == 0


def test_set_species_still_assigns_one_plant_in_one_step(ctx: OpContext) -> None:
    """The split of ``apply_species_to_item`` into builder + runner changed nothing for it."""
    plant = _plant(ctx, "Lettuce")
    apply_species_to_item(plant, merge_calendar_data(dict(lookup_species("Basil"))))
    assert _key(plant) == "Ocimum basilicum" and _depth(ctx) == 1
    assert ctx.scene.find_item_by_id(UUID(str(plant.item_id))) is plant
    ctx.command_manager.undo()
    assert _key(plant) == "Lactuca sativa"
