"""The set_garden_location operation's region parameters (#1250, ADR-091)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import plan_setup as ops
from open_garden_planner.ui.operations.context import OpContext

BERLIN = {
    "latitude": 52.52,
    "longitude": 13.405,
    "elevation_m": 34.0,
    "last_spring_frost": "05-10",
    "first_fall_frost": "10-15",
    "hardiness_zone": "7b",
    "timezone": "Europe/Berlin",
}


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    pm = ProjectManager()
    view.command_manager.stack_changed.connect(pm.mark_dirty)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=pm))


def test_region_params_are_passed_through_in_one_undo_step(ctx: OpContext) -> None:
    pm = ctx.project_manager
    ops.set_garden_location(ctx, **BERLIN)
    before = dict(pm.location)
    depth = ctx.command_manager.undo_depth

    result = ops.set_garden_location(
        ctx,
        latitude=33.4484,
        longitude=-112.074,
        last_spring_frost="02-15",
        region=ARIZONA_LOWER_DESERT,
        region_source="user",
    )

    assert ctx.command_manager.undo_depth == depth + 1
    assert pm.location["region"] == ARIZONA_LOWER_DESERT
    assert pm.location["region_source"] == "user"
    assert result["details"]["location"]["region"] == ARIZONA_LOWER_DESERT
    assert result["details"]["location"]["region_source"] == "user"
    assert ops.get_garden_location(ctx)["location"]["region"] == ARIZONA_LOWER_DESERT

    ctx.command_manager.undo()
    assert ctx.command_manager.undo_depth == depth
    assert pm.location == before
    ctx.command_manager.redo()
    assert pm.location["region"] == ARIZONA_LOWER_DESERT
    assert pm.location["region_source"] == "user"


def test_omitted_region_params_derive_from_coordinates(ctx: OpContext) -> None:
    ops.set_garden_location(ctx, latitude=33.4484, longitude=-112.074)
    assert ctx.project_manager.location["region"] == ARIZONA_LOWER_DESERT
    assert ctx.project_manager.location["region_source"] == "derived"


def test_explicit_unset_region_is_stored_without_a_region(ctx: OpContext) -> None:
    ops.set_garden_location(
        ctx, latitude=33.4484, longitude=-112.074, region_source="unset"
    )
    assert "region" not in ctx.project_manager.location
    assert ctx.project_manager.location["region_source"] == "unset"


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("unknown_region", {"region": "moon", "region_source": "user"}),
        ("unknown_region", {"region": "moon", "region_source": "unset"}),
        ("invalid_region_source", {"region_source": "guessed"}),
        ("invalid_region_source", {"region": ARIZONA_LOWER_DESERT, "region_source": 7}),
    ],
)
def test_invalid_region_params_are_refused_and_change_nothing(
    ctx: OpContext, code: str, params: dict[str, Any]
) -> None:
    ops.set_garden_location(ctx, **BERLIN)
    before = dict(ctx.project_manager.location)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as caught:
        ops.set_garden_location(
            ctx, latitude=33.4484, longitude=-112.074, **params
        )
    assert caught.value.code == code
    assert ctx.project_manager.location == before
    assert ctx.command_manager.undo_depth == depth
