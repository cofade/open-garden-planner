"""The saved camera tours as operations (#826 group A; #737): list, save, rename, delete.

For each: the registry spec, the success path with exactly ONE undo step that restores
the plan, and every refusal with the plan and the undo depth untouched. The strict request
reader (``camera_tours.tour_from_request``) gives back every tour ``to_dict`` wrote, so
the dialog's save through the operation loses nothing.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.camera_tours import (
    MAX_TOURS,
    SavedTour,
    dump_tours,
    tour_from_request,
)
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import view3d as ops
from open_garden_planner.ui.operations.context import OpContext
from tests.unit.test_camera_tours import EVERY_KIND, flight, held, orbit, through_json


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    pm = ProjectManager()
    view.command_manager.stack_changed.connect(pm.mark_dirty)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=pm))


def _tours(ctx: OpContext) -> list[dict[str, Any]]:
    return dump_tours(ctx.project_manager.camera_tours)


def _refuses(ctx: OpContext, code: str, call: Any, **params: Any) -> OperationRefused:
    depth = ctx.command_manager.undo_depth
    before = _tours(ctx)
    with pytest.raises(OperationRefused) as caught:
        call(ctx, **params)
    assert caught.value.code == code, caught.value.message
    assert ctx.command_manager.undo_depth == depth
    assert _tours(ctx) == before
    return caught.value


def _one_step(ctx: OpContext, call: Any, **params: Any) -> dict[str, Any]:
    manager = ctx.command_manager
    depth, before = manager.undo_depth, _tours(ctx)
    result = call(ctx, **params)
    after = _tours(ctx)
    assert manager.undo_depth == depth + 1
    assert result["undo_description"] == manager.undo_description
    manager.undo()
    assert _tours(ctx) == before
    manager.redo()
    assert _tours(ctx) == after
    return result


def _keep(ctx: OpContext, *tours: SavedTour) -> None:
    ctx.project_manager.set_camera_tours(tours)


@pytest.mark.parametrize(
    ("name", "effect", "gate", "undo"),
    [
        ("list_camera_tours", "read", "open", "not_undoable"),
        ("save_camera_tour", "plan_write", "write_token", "one_step"),
        ("rename_camera_tour", "plan_write", "write_token", "one_step"),
        ("delete_camera_tour", "plan_write", "write_token", "one_step"),
    ],
)
def test_the_registered_specs(name: str, effect: str, gate: str, undo: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == ("view3d", effect, gate, undo)


# ── the strict reader ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("tour", EVERY_KIND)
def test_every_tour_the_dialog_can_hold_comes_back_equal(tour: SavedTour) -> None:
    """The dialog saves ``**tour.to_dict()`` through the operation: nothing is lost."""
    assert tour_from_request(tour.to_dict()) == tour
    assert tour_from_request(through_json(tour.to_dict())) == tour


def _orbit_dict(**changes: Any) -> dict[str, Any]:
    data = orbit().to_dict()
    data["orbit"] = {**data["orbit"], **changes}
    return data


@pytest.mark.parametrize(
    ("raw", "phrase"),
    [
        ({**flight().to_dict(), "name": "  "}, "name must be a non-empty text"),
        ({**flight().to_dict(), "motion": "held"}, "motion must be one of"),
        ({**flight().to_dict(), "keys": flight().to_dict()["keys"][:1]}, "at least two"),
        ({**flight().to_dict(), "fps": 29}, "fps must be one of"),
        ({**flight().to_dict(), "size": [800, 600]}, "size must be one of"),
        ({**flight().to_dict(), "duration_s": 601}, "duration_s must be a number from 1"),
        ({**flight().to_dict(), "closed": "yes"}, "closed must be true or false"),
        ({**flight().to_dict(), "held": held().to_dict()["held"]}, "held belongs to motion"),
        ({**orbit().to_dict(), "orbit": None}, "motion 'orbit' needs its orbit"),
        (_orbit_dict(turns=5), "orbit.turns must be a number from 0.25 to 4"),
        (_orbit_dict(turns=1.255), "orbit.turns takes at most two decimals"),
        (_orbit_dict(clockwise=1), "orbit.clockwise must be true or false"),
        (_orbit_dict(fov_deg=150.0), "orbit.fov_deg must be a number from 5 to 120"),
        ({**flight().to_dict(), "keys": [{**k, "fov_deg": 2.0} for k in flight().to_dict()["keys"]]},
         re.escape("keys[0].fov_deg must be a number from 5 to 120")),
        ({**held().to_dict(), "held": None}, "motion 'hold' needs its held"),
        ({**held().to_dict(), "time_range": ["6 am", "9 pm"]}, "time_range must be two texts"),
        ({**flight().to_dict(), "date_range": ["2026-03-01", "2026-10-31"],
          "time_range": ["06:00", "21:00"]}, "the year or the day"),
    ],
)
def test_the_strict_reader_refuses_what_the_file_reader_would_repair(
    raw: dict[str, Any], phrase: str
) -> None:
    with pytest.raises(ValueError, match=phrase):
        tour_from_request(raw)


# ── list ──────────────────────────────────────────────────────────────────────────────


def test_list_reads_the_plans_tours_in_the_files_shape(ctx: OpContext) -> None:
    assert ops.list_camera_tours(ctx) == {"tours": [], "max_tours": MAX_TOURS}
    _keep(ctx, flight(), orbit())
    assert ops.list_camera_tours(ctx)["tours"] == [flight().to_dict(), orbit().to_dict()]


# ── save ──────────────────────────────────────────────────────────────────────────────


def test_save_adds_a_tour_as_one_step(ctx: OpContext) -> None:
    result = _one_step(ctx, ops.save_camera_tour, **flight().to_dict())
    assert result["name"] == "Promo Flight" and result["replaced"] is False
    assert ctx.project_manager.camera_tours == (flight(),)
    assert result["tour"] == flight().to_dict()


def test_save_replaces_a_tour_of_its_name_only_when_asked(ctx: OpContext) -> None:
    _keep(ctx, flight(), held())
    changed = flight("promo flight", duration_s=20.0)
    error = _refuses(ctx, "name_taken", ops.save_camera_tour, **changed.to_dict())
    assert "replace=true" in error.message
    result = _one_step(ctx, ops.save_camera_tour, **changed.to_dict(), replace=True)
    assert result["replaced"] is True
    assert ctx.project_manager.camera_tours == (changed, held()), "replaced in place"


def test_save_refuses_the_tour_the_plan_already_keeps(ctx: OpContext) -> None:
    _keep(ctx, orbit())
    _refuses(ctx, "unchanged", ops.save_camera_tour, **orbit().to_dict(), replace=True)


def test_save_refuses_a_fifty_first_tour_but_replaces_one(ctx: OpContext) -> None:
    _keep(ctx, *(held(f"Tour {n}") for n in range(MAX_TOURS)))
    _refuses(ctx, "too_many_tours", ops.save_camera_tour, **flight().to_dict())
    _one_step(ctx, ops.save_camera_tour, **held("tour 7", fps=60).to_dict(), replace=True)


@pytest.mark.parametrize(
    "changes",
    [{"motion": "spin"}, {"fps": 31}, {"replace": "yes"}, {"keys": [{"eye": [0, 0, 0]}]}],
)
def test_save_refuses_a_request_out_of_its_rules(ctx: OpContext, changes: dict[str, Any]) -> None:
    _refuses(ctx, "invalid_tour", ops.save_camera_tour, **{**flight().to_dict(), **changes})


# ── rename / delete ───────────────────────────────────────────────────────────────────


def test_rename_is_one_step_and_a_change_of_case_is_a_rename(ctx: OpContext) -> None:
    _keep(ctx, flight(), held())
    result = _one_step(ctx, ops.rename_camera_tour, name="promo flight", new_name="Morning")
    assert (result["name"], result["previous_name"]) == ("Morning", "Promo Flight")
    _one_step(ctx, ops.rename_camera_tour, name="morning", new_name="MORNING")
    assert [t.name for t in ctx.project_manager.camera_tours] == ["MORNING", "Time-lapse"]


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"name": "Nope", "new_name": "X"}, "unknown_tour"),
        ({"name": "Promo Flight", "new_name": " \n "}, "invalid_name"),
        ({"name": "Promo Flight", "new_name": "Promo Flight"}, "unchanged"),
        ({"name": "Promo Flight", "new_name": "time-lapse"}, "name_taken"),
    ],
)
def test_rename_refusals(ctx: OpContext, params: dict[str, Any], code: str) -> None:
    _keep(ctx, flight(), held())
    _refuses(ctx, code, ops.rename_camera_tour, **params)


def test_delete_is_one_step_and_refuses_an_unknown_tour(ctx: OpContext) -> None:
    _keep(ctx, flight(), held())
    result = _one_step(ctx, ops.delete_camera_tour, name="TIME-LAPSE")
    assert result["name"] == "Time-lapse"
    assert ctx.project_manager.camera_tours == (flight(),)
    _refuses(ctx, "unknown_tour", ops.delete_camera_tour, name="Time-lapse")


@pytest.mark.parametrize("fov", [1.0, 4.9, 121.0, 179.0])
def test_a_hand_edited_lens_is_put_back_on_load_so_the_tour_can_be_saved_again(
    ctx: OpContext, fov: float
) -> None:
    """A plan file's lens outside 5..120 (edited by hand) loads at the nearest limit, so
    the listed tour passes the strict request reader and save_camera_tour takes it back."""
    from open_garden_planner.core.camera_tours import SavedTour, load_tours

    raw = orbit().to_dict()
    raw["orbit"]["fov_deg"] = fov
    raw["keys"] = [{**key, "fov_deg": fov} for key in flight().to_dict()["keys"]]
    (loaded,), skipped = load_tours([raw])
    assert skipped == 0
    expected = 5.0 if fov < 5.0 else 120.0
    assert loaded.orbit is not None and loaded.orbit.fov_deg == expected
    assert {key.fov_deg for key in loaded.keys} == {expected}
    assert tour_from_request(loaded.to_dict()) == loaded
    _keep(ctx, loaded)
    listed = ops.list_camera_tours(ctx)["tours"][0]
    _one_step(ctx, ops.save_camera_tour, **{**listed, "duration_s": 20.0}, replace=True)
    assert isinstance(ctx.project_manager.camera_tours[0], SavedTour)
