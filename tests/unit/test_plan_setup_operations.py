"""The plan-setup operations (#833): location, canvas size, guides, background images,
seasons and the two permaculture switches.

For each: the registry spec, the success path with exactly ONE undo step that restores
the plan, and every refusal with the plan and the undo depth untouched.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtGui import QColor, QImage

from open_garden_planner.core.operations import AGENT_CALL, OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import BackgroundImageItem
from open_garden_planner.ui.operations import plan_setup as ops
from open_garden_planner.ui.operations.context import OpContext

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    pm = ProjectManager()
    view.command_manager.stack_changed.connect(pm.mark_dirty)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=pm))


@pytest.fixture
def png(tmp_path: Path) -> Path:
    path = tmp_path / "site.png"
    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(path))
    return path


def _plan(ctx: OpContext) -> dict[str, Any]:
    """The plan as saved, without the clock and the dirty flag the snapshot also carries."""
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    return data


def _refuses(ctx: OpContext, code: str, call: Any, **params: Any) -> OperationRefused:
    """Run ``call`` and require a refusal with ``code`` that changes nothing."""
    depth = ctx.command_manager.undo_depth
    before = _plan(ctx)
    with pytest.raises(OperationRefused) as caught:
        call(ctx, **params)
    assert caught.value.code == code, caught.value.message
    assert ctx.command_manager.undo_depth == depth
    assert _plan(ctx) == before
    return caught.value


def _one_undo_restores(ctx: OpContext, call: Any, **params: Any) -> dict[str, Any]:
    manager = ctx.command_manager
    depth = manager.undo_depth
    before = _plan(ctx)
    result = call(ctx, **params)
    assert manager.undo_depth == depth + 1
    assert result["undo_description"] == manager.undo_description
    manager.undo()
    assert manager.undo_depth == depth
    assert _plan(ctx) == before
    manager.redo()
    assert manager.undo_depth == depth + 1
    return result


# --------------------------------------------------------------------------- specs


@pytest.mark.parametrize(
    ("name", "effect", "gate", "undo"),
    [
        ("get_garden_location", "read", "open", "not_undoable"),
        ("set_garden_location", "plan_write", "write_token", "one_step"),
        ("clear_garden_location", "plan_write", "write_token", "one_step"),
        ("set_canvas_size", "plan_write", "write_token", "one_step"),
        ("get_surroundings", "read", "open", "not_undoable"),
        ("set_surroundings", "plan_write", "write_token", "one_step"),
        ("list_guides", "read", "open", "not_undoable"),
        ("set_guides", "plan_write", "write_token", "one_step"),
        ("list_background_images", "read", "write_token", "not_undoable"),
        ("import_background_image", "plan_write", "write_token", "one_step"),
        ("set_background_image", "plan_write", "write_token", "one_step"),
        ("move_background_image", "plan_write", "write_token", "one_step"),
        ("calibrate_background_image", "plan_write", "write_token", "one_step"),
        ("remove_background_image", "plan_write", "write_token", "one_step"),
        ("list_seasons", "read", "write_token", "not_undoable"),
        ("create_season", "file", "write_token", "not_undoable"),
        ("create_food_forest_layers", "plan_write", "write_token", "one_step"),
        ("set_permaculture_auto_assign", "plan_write", "write_token", "one_step"),
        ("get_north_orientation", "read", "open", "not_undoable"),
        ("set_north_orientation", "plan_write", "write_token", "one_step"),
    ],
)
def test_the_registered_specs(name: str, effect: str, gate: str, undo: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == ("plan_setup", effect, gate, undo)


# --------------------------------------------------------------------------- north (#826)


def test_set_north_is_one_step_and_tells_the_solar_consumers(ctx: OpContext) -> None:
    heard: list[float] = []
    ctx.project_manager.north_angle_changed.connect(heard.append)

    result = _one_undo_restores(ctx, ops.set_north_orientation, angle_deg=45.0)

    assert result == {
        "action": "set_north_orientation",
        "undo_description": ctx.command_manager.undo_description,
        "north_angle_deg": 45.0,
        "previous_north_angle_deg": 0.0,
    }
    assert ctx.project_manager.north_angle_deg == 45.0
    assert ops.get_north_orientation(ctx) == {"north_angle_deg": 45.0}
    assert heard[0] == 45.0 and heard[1:] == [0.0, 45.0], "execute, undo, redo"


def test_set_north_keeps_the_angle_in_one_turn(ctx: OpContext) -> None:
    ops.set_north_orientation(ctx, angle_deg=-90)
    assert ops.get_north_orientation(ctx) == {"north_angle_deg": 270.0}
    _refuses(ctx, "unchanged", ops.set_north_orientation, angle_deg=630.0)


@pytest.mark.parametrize("bad", [math.inf, -math.inf, math.nan, True, "45", None, 10**400])
def test_set_north_refuses_what_is_not_a_finite_number(ctx: OpContext, bad: Any) -> None:
    _refuses(ctx, "invalid_angle", ops.set_north_orientation, angle_deg=bad)


def test_set_north_refuses_the_angle_it_already_has(ctx: OpContext) -> None:
    error = _refuses(ctx, "unchanged", ops.set_north_orientation, angle_deg=0.0)
    assert "nothing to change" in error.message


# --------------------------------------------------------------------------- location


BERLIN: dict[str, Any] = {
    "latitude": 52.52,
    "longitude": 13.405,
    "elevation_m": 34.0,
    "last_spring_frost": "05-10",
    "first_fall_frost": "10-15",
    "hardiness_zone": "7b",
    "timezone": "Europe/Berlin",
}


def test_set_location_stores_the_dialogs_dict_and_is_one_step(ctx: OpContext) -> None:
    heard: list[Any] = []
    ctx.project_manager.location_changed.connect(heard.append)

    result = _one_undo_restores(ctx, ops.set_garden_location, **BERLIN)

    assert ctx.project_manager.location == {
        "latitude": 52.52,
        "longitude": 13.405,
        "elevation_m": 34.0,
        "frost_dates": {
            "last_spring_frost": "05-10",
            "first_fall_frost": "10-15",
            "hardiness_zone": "7b",
        },
        "timezone": "Europe/Berlin",
    }
    assert result["details"]["location"] == BERLIN
    # set, undo to none, redo: the sun and the calendar hear all three.
    assert [h["latitude"] if h else None for h in heard] == [52.52, None, 52.52]
    assert ctx.project_manager.is_dirty


def test_set_location_replaces_the_whole_location(ctx: OpContext) -> None:
    ops.set_garden_location(ctx, **BERLIN)
    ops.set_garden_location(ctx, latitude=-33.9, longitude=151.2)
    assert ctx.project_manager.location == {"latitude": -33.9, "longitude": 151.2}


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("latitude_out_of_range", {"latitude": 91, "longitude": 0}),
        ("longitude_out_of_range", {"latitude": 0, "longitude": 181}),
        ("invalid_number", {"latitude": float("nan"), "longitude": 0}),
        ("invalid_number", {"latitude": True, "longitude": 0}),
        ("invalid_number", {"latitude": "52", "longitude": 0}),
        ("elevation_out_of_range", {"latitude": 1, "longitude": 1, "elevation_m": 9001}),
        ("invalid_frost_date", {"latitude": 1, "longitude": 1, "last_spring_frost": "02-30"}),
        ("invalid_frost_date", {"latitude": 1, "longitude": 1, "first_fall_frost": "13-01"}),
        ("invalid_frost_date", {"latitude": 1, "longitude": 1, "last_spring_frost": 510}),
        ("unknown_timezone", {"latitude": 1, "longitude": 1, "timezone": "Mars/Olympus"}),
        ("invalid_zone", {"latitude": 1, "longitude": 1, "hardiness_zone": "x" * 65}),
    ],
)
def test_set_location_refusals(ctx: OpContext, code: str, params: dict[str, Any]) -> None:
    ops.set_garden_location(ctx, **BERLIN)
    _refuses(ctx, code, ops.set_garden_location, **params)


def test_set_location_refuses_an_identical_location(ctx: OpContext) -> None:
    ops.set_garden_location(ctx, **BERLIN)
    _refuses(ctx, "unchanged", ops.set_garden_location, **BERLIN)


def test_a_leap_day_frost_date_is_accepted(ctx: OpContext) -> None:
    ops.set_garden_location(ctx, latitude=1, longitude=1, last_spring_frost="02-29")
    assert ctx.project_manager.location["frost_dates"]["last_spring_frost"] == "02-29"


def test_a_stored_unknown_timezone_is_kept(ctx: OpContext) -> None:
    """The dialog keeps a zone this machine does not know; so does the operation."""
    ctx.project_manager.set_location({"latitude": 1.0, "longitude": 1.0, "timezone": "Old/Zone"})
    ops.set_garden_location(ctx, latitude=2, longitude=2, timezone="Old/Zone")
    assert ctx.project_manager.location["timezone"] == "Old/Zone"


def test_clear_location_and_its_refusal(ctx: OpContext) -> None:
    _refuses(ctx, "no_location", ops.clear_garden_location)
    ops.set_garden_location(ctx, **BERLIN)
    stored = ctx.project_manager.location
    _one_undo_restores(ctx, ops.clear_garden_location)
    assert ctx.project_manager.location is None
    ctx.command_manager.undo()
    assert ctx.project_manager.location == stored


def test_get_location_reads_none_then_the_values(ctx: OpContext) -> None:
    assert ops.get_garden_location(ctx) == {"location": None}
    ops.set_garden_location(ctx, **BERLIN)
    assert ops.get_garden_location(ctx)["location"] == BERLIN


# --------------------------------------------------------------------------- canvas size


@pytest.mark.parametrize(("kind", "cm"), [("meadow", 300), ("gravel", 0), ("paved", 10000)])
def test_surroundings_are_one_step(ctx: OpContext, kind: str, cm: int) -> None:
    assert "surroundings" not in _plan(ctx)
    values = {"kind": kind, "elevation_cm": cm}
    result = _one_undo_restores(ctx, ops.set_surroundings, **values)
    assert result["details"] == ops.get_surroundings(ctx) == _plan(ctx)["surroundings"] == values
    assert ctx.project_manager.is_dirty
    _refuses(ctx, "unchanged", ops.set_surroundings, **values)


@pytest.mark.parametrize(("kind", "cm"), [
    ("sea", 900), ("paved", -1), ("gravel", 10001), ("meadow", True),
    ("paved", float("inf")), ("paved", float("nan")), ("gravel", "9"),
])
def test_invalid_surroundings_are_atomic(ctx: OpContext, kind: str, cm: object) -> None:
    _refuses(ctx, "invalid_surroundings", ops.set_surroundings, kind=kind, elevation_cm=cm)


def test_set_canvas_size_is_one_step_and_marks_the_plan_changed(ctx: OpContext) -> None:
    ctx.project_manager._dirty = False
    result = _one_undo_restores(ctx, ops.set_canvas_size, width_cm=2000, height_cm=1500)
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == (2000.0, 1500.0)
    assert result["details"]["previous_width_cm"] == 1000.0
    assert ctx.project_manager.is_dirty, "the defect: resizing never marked the plan changed"


def test_undoing_a_resize_restores_the_size(ctx: OpContext) -> None:
    ops.set_canvas_size(ctx, width_cm=2000, height_cm=1500)
    ctx.command_manager.undo()
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == (1000.0, 800.0)


def test_a_smaller_canvas_moves_no_object(ctx: OpContext) -> None:
    from open_garden_planner.ui.canvas.items import RectangleItem

    rect = RectangleItem(900, 700, 50, 50)
    ctx.scene.addItem(rect)
    pos = rect.pos()
    ops.set_canvas_size(ctx, width_cm=500, height_cm=500)
    assert rect.pos() == pos


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("invalid_size", {"width_cm": 49, "height_cm": 800}),
        ("invalid_size", {"width_cm": 1000, "height_cm": 100_001}),
        ("invalid_size", {"width_cm": float("inf"), "height_cm": 800}),
        ("invalid_size", {"width_cm": True, "height_cm": 800}),
        ("unchanged", {"width_cm": 1000, "height_cm": 800}),
    ],
)
def test_set_canvas_size_refusals(ctx: OpContext, code: str, params: dict[str, Any]) -> None:
    _refuses(ctx, code, ops.set_canvas_size, **params)


# --------------------------------------------------------------------------- guides


def test_set_guides_replaces_all_and_is_one_step(ctx: OpContext) -> None:
    ctx.project_manager._dirty = False
    guides = [
        {"orientation": "vertical", "position_cm": 200},
        {"orientation": "vertical", "position_cm": 400},
        {"orientation": "horizontal", "position_cm": 100},
    ]
    result = _one_undo_restores(ctx, ops.set_guides, guides=guides)
    assert [(g.is_horizontal, g.position) for g in ctx.scene.guide_lines] == [
        (False, 200.0), (False, 400.0), (True, 100.0),
    ]
    assert ops.list_guides(ctx)["guides"] == guides
    assert result["details"]["guides"] == guides
    assert ctx.project_manager.is_dirty, "the defect: a guide edit never marked the plan changed"


def test_an_empty_list_removes_every_guide_in_one_step(ctx: OpContext) -> None:
    ops.set_guides(ctx, guides=[{"orientation": "vertical", "position_cm": 10}] * 3)
    _one_undo_restores(ctx, ops.set_guides, guides=[])
    assert ctx.scene.guide_lines == []


def test_a_horizontal_guide_position_is_a_y_value_north_of_the_origin(ctx: OpContext) -> None:
    """The ruler reads y with north up: a guide at 100 lies above the one at 0."""
    ops.set_guides(ctx, guides=[{"orientation": "horizontal", "position_cm": 100}])
    view = ctx.view
    guide = ctx.scene.guide_lines[0]
    assert guide.is_horizontal and guide.position == 100.0
    assert view.mapFromScene(0, guide.position).y() < view.mapFromScene(0, 0).y()


@pytest.mark.parametrize(
    ("code", "guides"),
    [
        ("not_a_list", "vertical"),
        ("invalid_guide", ["vertical"]),
        ("invalid_guide", [{"orientation": "vertical"}]),
        ("invalid_guide", [{"orientation": "vertical", "position_cm": 1, "colour": "red"}]),
        ("invalid_orientation", [{"orientation": "diagonal", "position_cm": 1}]),
        ("invalid_number", [{"orientation": "vertical", "position_cm": float("nan")}]),
        ("invalid_number", [{"orientation": "vertical", "position_cm": "5"}]),
        ("guide_off_canvas", [{"orientation": "vertical", "position_cm": 1001}]),
        ("guide_off_canvas", [{"orientation": "horizontal", "position_cm": 801}]),
        ("guide_off_canvas", [{"orientation": "horizontal", "position_cm": -1}]),
        ("unchanged", []),
    ],
)
def test_set_guides_refusals(ctx: OpContext, code: str, guides: Any) -> None:
    _refuses(ctx, code, ops.set_guides, guides=guides)


def test_the_axis_limit_follows_the_orientation(ctx: OpContext) -> None:
    """900 is on a 1000 wide canvas as a vertical guide but off a 800 high one as horizontal."""
    ops.set_guides(ctx, guides=[{"orientation": "vertical", "position_cm": 900}])
    _refuses(ctx, "guide_off_canvas", ops.set_guides,
             guides=[{"orientation": "horizontal", "position_cm": 900}])


def test_the_gui_may_place_a_guide_off_the_canvas(ctx: OpContext) -> None:
    ops.set_guides(ctx, guides=[{"orientation": "vertical", "position_cm": -50}], bounded=False)
    assert ctx.scene.guide_lines[0].position == -50.0


def test_an_identical_list_is_refused_even_after_a_change(ctx: OpContext) -> None:
    guides = [{"orientation": "vertical", "position_cm": 10}]
    ops.set_guides(ctx, guides=guides)
    _refuses(ctx, "unchanged", ops.set_guides, guides=guides)


def test_too_many_guides_are_refused(ctx: OpContext) -> None:
    _refuses(ctx, "too_many_guides", ops.set_guides,
             guides=[{"orientation": "vertical", "position_cm": 1}] * 1001)


# --------------------------------------------------------------------------- background images


def _import(ctx: OpContext, png: Path) -> str:
    return str(ops.import_background_image(ctx, file_path=str(png))["details"]["image"]["image_id"])


def test_import_centres_the_image_in_one_step(ctx: OpContext, png: Path) -> None:
    result = _one_undo_restores(ctx, ops.import_background_image, file_path=str(png))
    image = result["details"]["image"]
    assert (image["width_cm"], image["height_cm"]) == (200.0, 100.0)
    # Centred as the dialog's import always did (by the item's bounding rect).
    assert image["x_cm"] == pytest.approx(400.0, abs=1.5)
    assert image["y_cm"] == pytest.approx(350.0, abs=1.5)
    assert (image["opacity"], image["locked"], image["file_name"]) == (1.0, False, "site.png")
    assert len(ops.list_background_images(ctx)["images"]) == 1


def test_import_refusals(ctx: OpContext, png: Path, tmp_path: Path) -> None:
    text = tmp_path / "notes.txt"
    text.write_text("x")
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a png")
    _refuses(ctx, "no_file", ops.import_background_image, file_path="")
    _refuses(ctx, "no_such_file", ops.import_background_image, file_path=str(tmp_path / "no.png"))
    _refuses(ctx, "unsupported_image_type", ops.import_background_image, file_path=str(text))
    _refuses(ctx, "unreadable_image", ops.import_background_image, file_path=str(broken))
    folder = tmp_path / "folder.png"
    folder.mkdir()
    _refuses(ctx, "not_a_file", ops.import_background_image, file_path=str(folder))


def test_remove_and_undo_restore_the_image_exactly(ctx: OpContext, png: Path) -> None:
    image_id = _import(ctx, png)
    ops.set_background_image(ctx, image_id=image_id, opacity=0.4, locked=True)
    ops.calibrate_background_image(ctx, image_id=image_id, x1=0, y1=0, x2=100, y2=0,
                                   real_distance_cm=400)
    before = ops.list_background_images(ctx)["images"]

    _one_undo_restores(ctx, ops.remove_background_image, image_id=image_id)  # ends redone

    assert ops.list_background_images(ctx)["images"] == []
    ctx.command_manager.undo()
    assert ops.list_background_images(ctx)["images"] == before, "an undo brings it back as it was"
    ctx.command_manager.redo()
    assert ops.list_background_images(ctx)["images"] == []
    ctx.command_manager.undo()
    assert ops.list_background_images(ctx)["images"] == before


def test_remove_save_load_keeps_position_opacity_lock_scale_and_id(
    ctx: OpContext, png: Path, tmp_path: Path
) -> None:
    image_id = _import(ctx, png)
    ops.set_background_image(ctx, image_id=image_id, opacity=0.4, locked=True)
    ops.calibrate_background_image(ctx, image_id=image_id, x1=0, y1=0, x2=100, y2=0,
                                   real_distance_cm=400)
    ops.remove_background_image(ctx, image_id=image_id)
    ctx.command_manager.undo()
    expected = ops.list_background_images(ctx)["images"]

    target = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, target)
    other_scene = CanvasScene()
    ProjectManager().load(other_scene, target)

    assert ops.list_background_images(OpContext(SimpleNamespace(canvas_scene=other_scene)))[
        "images"
    ] == expected


def test_set_background_image_is_one_step_for_both_properties(ctx: OpContext, png: Path) -> None:
    image_id = _import(ctx, png)
    result = _one_undo_restores(ctx, ops.set_background_image, image_id=image_id,
                                opacity=0.5, locked=True)
    image = result["details"]["image"]
    assert (image["opacity"], image["locked"]) == (0.5, True)
    item = ops.resolve_image(ctx, image_id)
    assert not item.flags() & item.GraphicsItemFlag.ItemIsMovable, "a locked image cannot be dragged"


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("nothing_to_change", {}),
        ("opacity_out_of_range", {"opacity": 1.5}),
        ("opacity_out_of_range", {"opacity": -0.1}),
        ("invalid_number", {"opacity": float("nan")}),
        ("invalid_locked", {"locked": "yes"}),
        ("unchanged", {"opacity": 1.0, "locked": False}),
        ("unchanged", {"locked": False}),
    ],
)
def test_set_background_image_refusals(
    ctx: OpContext, png: Path, code: str, params: dict[str, Any]
) -> None:
    image_id = _import(ctx, png)
    _refuses(ctx, code, ops.set_background_image, image_id=image_id, **params)


@pytest.mark.parametrize("call", ["set_background_image", "calibrate_background_image",
                                  "remove_background_image"])
def test_an_unknown_or_malformed_image_id_is_refused(ctx: OpContext, call: str) -> None:
    extra = {"set_background_image": {"opacity": 0.5},
             "calibrate_background_image": {"x1": 0, "y1": 0, "x2": 1, "y2": 0, "real_distance_cm": 5},
             "remove_background_image": {}}[call]
    _refuses(ctx, "unknown_image", getattr(ops, call), image_id=UNKNOWN, **extra)
    _refuses(ctx, "invalid_id", getattr(ops, call), image_id="nope", **extra)


@pytest.mark.parametrize("calibrated_before", [False, True])
def test_calibrating_makes_the_two_points_the_real_distance_apart(
    ctx: OpContext, png: Path, calibrated_before: bool
) -> None:
    """The measured points are ``real`` cm apart on the image afterwards, from a fresh
    image and from an already calibrated one (the scale-aware pixel distance: the old
    dialog code used the scene distance as if it were pixels)."""
    image_id = _import(ctx, png)
    item = ops.resolve_image(ctx, image_id)
    if calibrated_before:  # 3 image pixels per cm
        ops.calibrate_background_image(ctx, image_id=image_id, x1=0, y1=0, x2=60, y2=0,
                                       real_distance_cm=20.0)
        assert item.scale_factor == pytest.approx(3.0)
    # Two image pixels 100 px apart, where they lie in the scene now.
    p1 = item.mapToScene(10, 10)
    p2 = item.mapToScene(110, 10)
    assert math.hypot(p2.x() - p1.x(), p2.y() - p1.y()) == pytest.approx(100 * item.scale())

    result = _one_undo_restores(
        ctx, ops.calibrate_background_image, image_id=image_id,
        x1=p1.x(), y1=p1.y(), x2=p2.x(), y2=p2.y(), real_distance_cm=250.0,
    )

    after1 = item.mapToScene(10, 10)
    after2 = item.mapToScene(110, 10)
    assert math.hypot(after2.x() - after1.x(), after2.y() - after1.y()) == pytest.approx(250.0)
    assert result["details"]["image"]["width_cm"] == pytest.approx(200 * 2.5)


def test_calibration_keeps_the_images_centre(ctx: OpContext, png: Path) -> None:
    image_id = _import(ctx, png)
    item = ops.resolve_image(ctx, image_id)
    centre = item.sceneBoundingRect().center()
    ops.calibrate_background_image(ctx, image_id=image_id, x1=0, y1=0, x2=100, y2=0,
                                   real_distance_cm=400)
    assert item.sceneBoundingRect().center().x() == pytest.approx(centre.x())
    assert item.sceneBoundingRect().center().y() == pytest.approx(centre.y())


def test_move_background_image_moves_the_south_west_corner_in_one_step(
    ctx: OpContext, png: Path
) -> None:
    image_id = _import(ctx, png)
    item = ops.resolve_image(ctx, image_id)
    before = ops.list_background_images(ctx)["images"][0]
    before_dict = item.to_dict()

    result = _one_undo_restores(
        ctx, ops.move_background_image, image_id=image_id, dx=50.0, dy=-20.0
    )

    image = result["details"]["image"]
    assert image["x_cm"] == pytest.approx(before["x_cm"] + 50.0)
    assert image["y_cm"] == pytest.approx(before["y_cm"] - 20.0), "positive dy is NORTH"
    assert (image["width_cm"], image["height_cm"]) == (
        before["width_cm"], before["height_cm"]
    )
    assert image["image_id"] == image_id
    moved = item.to_dict()
    ctx.command_manager.undo()
    assert item.to_dict() == before_dict, "one undo restores the saved image exactly"
    ctx.command_manager.redo()
    assert item.to_dict() == moved


def test_move_background_image_is_not_clamped_to_the_canvas(ctx: OpContext, png: Path) -> None:
    """The app's drag and arrow keys leave a background image free to overhang (#1170)."""
    image_id = _import(ctx, png)
    item = ops.resolve_image(ctx, image_id)

    ops.move_background_image(ctx, image_id=image_id, dx=10_000.0, dy=10_000.0)

    assert item.pos().x() > ctx.scene.width_cm
    assert item.pos().y() > ctx.scene.height_cm


def test_move_background_image_refuses_a_locked_image(ctx: OpContext, png: Path) -> None:
    image_id = _import(ctx, png)
    ops.set_background_image(ctx, image_id=image_id, locked=True)
    _refuses(
        ctx, "locked", ops.move_background_image, image_id=image_id, dx=10.0, dy=0.0
    )


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("unknown_image", {"image_id": UNKNOWN, "dx": 10.0, "dy": 0.0}),
        ("invalid_id", {"image_id": "not-an-id", "dx": 10.0, "dy": 0.0}),
        ("unchanged", {"image_id": "<image>", "dx": 0.0, "dy": 0.0}),
        ("invalid_number", {"image_id": "<image>", "dx": float("nan"), "dy": 0.0}),
        ("invalid_number", {"image_id": "<image>", "dx": float("inf"), "dy": 0.0}),
        ("invalid_number", {"image_id": "<image>", "dx": True, "dy": 0.0}),
        ("invalid_number", {"image_id": "<image>", "dx": "10", "dy": 0.0}),
    ],
)
def test_move_background_image_refusals(
    ctx: OpContext, png: Path, code: str, params: dict[str, Any]
) -> None:
    image_id = _import(ctx, png) if params.get("image_id") == "<image>" else None
    if image_id is not None:
        params = {**params, "image_id": image_id}
    _refuses(ctx, code, ops.move_background_image, **params)


@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("same_points", {"x1": 5, "y1": 5, "x2": 5, "y2": 5, "real_distance_cm": 100}),
        ("invalid_distance", {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "real_distance_cm": 0}),
        ("invalid_distance", {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "real_distance_cm": -5}),
        ("invalid_number", {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "real_distance_cm": float("nan")}),
        ("invalid_number", {"x1": float("inf"), "y1": 0, "x2": 10, "y2": 0, "real_distance_cm": 5}),
        ("unchanged", {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "real_distance_cm": 10}),
    ],
)
def test_calibration_refusals(ctx: OpContext, png: Path, code: str, params: dict[str, Any]) -> None:
    image_id = _import(ctx, png)
    _refuses(ctx, code, ops.calibrate_background_image, image_id=image_id, **params)


def test_an_image_has_its_own_id_that_survives_a_round_trip(png: Path, qtbot: Any) -> None:
    item = BackgroundImageItem(str(png))
    again = BackgroundImageItem.from_dict(item.to_dict())
    assert again.image_id == item.image_id
    assert "item_id" not in item.to_dict(), "it is not a garden object: no item_id"
    legacy = item.to_dict()
    del legacy["image_id"]
    assert BackgroundImageItem.from_dict(legacy).image_id != item.image_id


# --------------------------------------------------------------------------- seasons


def _saved(ctx: OpContext, tmp_path: Path) -> Path:
    plan = tmp_path / "Garden_2025.ogp"
    ctx.project_manager.set_season(2025)
    ctx.project_manager.save(ctx.scene, plan)
    return plan


def test_create_season_writes_and_links_the_files_and_pushes_no_step(
    ctx: OpContext, tmp_path: Path
) -> None:
    plan = _saved(ctx, tmp_path)
    depth = ctx.command_manager.undo_depth

    result = ops.create_season(ctx, year=2026)

    new_file = tmp_path / "Garden_2026.ogp"
    assert new_file.exists() and result["undo_description"] is None
    assert result["details"]["new_file_path"] == str(new_file)
    assert ctx.command_manager.undo_depth == depth
    assert json.loads(new_file.read_text(encoding="utf-8"))["season_year"] == 2026
    linked = json.loads(plan.read_text(encoding="utf-8"))["linked_seasons"]
    assert {"year": 2026, "file": "Garden_2026.ogp"} in linked
    assert ctx.project_manager.current_file == plan
    listed = ops.list_seasons(ctx)
    assert listed["season_year"] == 2025
    assert [(s["year"], s["exists"]) for s in listed["seasons"]] == [(2026, True)]


def test_create_season_refuses_a_remote_plan_for_an_agent_before_probing_it(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saved(ctx, tmp_path)
    ctx.project_manager._current_file = Path("//10.0.0.1/share/garden.ogp")

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote plan folder was probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "is_dir", fail)
            _refuses(ctx, "network_path", ops.create_season, year=2026)
    finally:
        AGENT_CALL.reset(token)


def test_create_season_refuses_a_remote_source_plan_for_an_agent_before_probing(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saved(ctx, tmp_path)
    ctx.project_manager._current_file = Path("//10.0.0.1/share/garden.ogp")

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote source plan was probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", fail)
            _refuses(
                ctx, "network_path", ops.create_season, year=2026,
                file_path=str(tmp_path / "next.ogp"),
            )
    finally:
        AGENT_CALL.reset(token)


def test_create_season_refuses_a_remote_linked_season_for_an_agent_before_probing(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saved(ctx, tmp_path)
    ctx.project_manager._linked_seasons = [
        {"year": 2024, "file": "//10.0.0.1/share/2024.ogp"}
    ]

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote linked season was probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", fail)
            _refuses(
                ctx, "network_path", ops.create_season, year=2026,
                file_path=str(tmp_path / "next.ogp"),
            )
    finally:
        AGENT_CALL.reset(token)


def test_list_seasons_refuses_a_remote_linked_season_for_an_agent_before_probing(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saved(ctx, tmp_path)
    ctx.project_manager._linked_seasons = [
        {"year": 2024, "file": "//10.0.0.1/share/2024.ogp"}
    ]

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote linked season was probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", fail)
            _refuses(ctx, "network_path", ops.list_seasons)
    finally:
        AGENT_CALL.reset(token)


def test_create_season_opens_nothing_and_keeps_the_plan_clean(ctx: OpContext, tmp_path: Path) -> None:
    plan = _saved(ctx, tmp_path)
    ops.create_season(ctx, year=2027, file_path=str(tmp_path / "next.ogp"), keep_plants=True)
    assert ctx.project_manager.current_file == plan
    assert not ctx.project_manager.is_dirty


@pytest.mark.parametrize("year", [1999, 2101, 2026.5, "2026", True, None])
def test_create_season_refuses_a_bad_year(ctx: OpContext, tmp_path: Path, year: Any) -> None:
    _saved(ctx, tmp_path)
    _refuses(ctx, "year_out_of_range", ops.create_season, year=year)
    assert not (tmp_path / "Garden_2026.ogp").exists()


def test_create_season_refusals(ctx: OpContext, tmp_path: Path) -> None:
    _refuses(ctx, "plan_not_saved", ops.create_season, year=2026)
    plan = _saved(ctx, tmp_path)
    taken = tmp_path / "taken.ogp"
    taken.write_text("keep me")
    _refuses(ctx, "file_exists", ops.create_season, year=2026, file_path=str(taken))
    assert taken.read_text() == "keep me"
    _refuses(ctx, "current_file", ops.create_season, year=2026, file_path=str(plan), overwrite=True)
    _refuses(ctx, "no_folder", ops.create_season, year=2026,
             file_path=str(tmp_path / "missing" / "x.ogp"))
    _refuses(ctx, "no_file", ops.create_season, year=2026, file_path="  ")
    _refuses(ctx, "invalid_keep_plants", ops.create_season, year=2026, keep_plants="yes")
    assert not (tmp_path / "Garden_2026.ogp").exists()


def test_create_season_forces_the_ogp_suffix(ctx: OpContext, tmp_path: Path) -> None:
    _saved(ctx, tmp_path)
    result = ops.create_season(ctx, year=2026, file_path=str(tmp_path / "next.txt"))
    assert (tmp_path / "next.ogp").exists()
    assert not (tmp_path / "next.txt").exists()
    assert result["details"]["new_file_path"] == str(tmp_path / "next.ogp")


def test_create_season_refuses_a_case_variant_of_an_existing_file(
    ctx: OpContext, tmp_path: Path
) -> None:
    """bed.OGP must not pass the checks and then overwrite bed.ogp (#1175 review)."""
    _saved(ctx, tmp_path)
    existing = tmp_path / "bed.ogp"
    existing.write_text("keep me", encoding="utf-8")
    _refuses(
        ctx, "file_exists", ops.create_season, year=2026,
        file_path=str(tmp_path / "bed.OGP"),
    )
    assert existing.read_text(encoding="utf-8") == "keep me"


def test_create_season_refuses_the_plans_own_or_a_linked_year(
    ctx: OpContext, tmp_path: Path
) -> None:
    """A second file for a year the plan is or links was written and never
    reachable (the link is keyed by year)."""
    _saved(ctx, tmp_path)
    _refuses(ctx, "year_exists", ops.create_season, year=2025,
             file_path=str(tmp_path / "again_2025.ogp"))
    ops.create_season(ctx, year=2026)
    _refuses(ctx, "year_exists", ops.create_season, year=2026,
             file_path=str(tmp_path / "other_2026.ogp"))
    assert not (tmp_path / "again_2025.ogp").exists()
    assert not (tmp_path / "other_2026.ogp").exists()
    # The linked season's own file may be written again (the GUI's confirmed overwrite).
    ops.create_season(ctx, year=2026, file_path=str(tmp_path / "Garden_2026.ogp"),
                      overwrite=True)


def test_an_unsaved_plan_is_refused_before_its_year(ctx: OpContext) -> None:
    """The first thing to fix is saving the plan: an unsaved plan whose season is the
    asked year is refused as not saved."""
    ctx.project_manager.set_season(2025)
    _refuses(ctx, "plan_not_saved", ops.create_season, year=2025)


def test_relative_paths_are_taken_from_the_plans_folder_not_the_working_folder(
    ctx: OpContext, tmp_path: Path, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative path resolved against the process's working folder (the
    install folder in the frozen build, #199)."""
    plan = _saved(ctx, tmp_path)
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    picture = plan.parent / "relative.tif"
    picture.write_bytes(png.read_bytes())
    image = ops.import_background_image(ctx, file_path="relative.tif")["details"]["image"]
    assert image["file_name"] == "relative.tif"
    result = ops.create_season(ctx, year=2027, file_path="relative_2027.ogp")
    assert result["details"]["new_file_path"] == str(plan.parent / "relative_2027.ogp")
    assert (plan.parent / "relative_2027.ogp").exists()
    assert not (elsewhere / "relative_2027.ogp").exists()


def test_the_gui_may_overwrite_what_its_dialog_confirmed(ctx: OpContext, tmp_path: Path) -> None:
    _saved(ctx, tmp_path)
    target = tmp_path / "again.ogp"
    target.write_text("old")
    ops.create_season(ctx, year=2026, file_path=str(target), overwrite=True)
    assert json.loads(target.read_text(encoding="utf-8"))["season_year"] == 2026


def test_list_seasons_of_an_unsaved_plan(ctx: OpContext) -> None:
    assert ops.list_seasons(ctx) == {"season_year": None, "file_path": None, "seasons": []}


# --------------------------------------------------------------------------- permaculture


def test_food_forest_layers_are_one_step_and_a_second_call_is_refused(ctx: OpContext) -> None:
    layers_before = len(ctx.scene.layers)
    result = _one_undo_restores(ctx, ops.create_food_forest_layers)
    assert len(ctx.scene.layers) > layers_before
    assert len(result["details"]["layer_ids"]) == len(ctx.scene.layers) - layers_before
    _refuses(ctx, "no_new_layers", ops.create_food_forest_layers)


@pytest.mark.parametrize("start", [False, True])
def test_auto_assign_toggles_in_one_step(ctx: OpContext, start: bool) -> None:
    ctx.project_manager.auto_assign_permaculture_layers = start
    result = _one_undo_restores(ctx, ops.set_permaculture_auto_assign, enabled=not start)
    assert ctx.project_manager.auto_assign_permaculture_layers is (not start)
    assert result["details"] == {"enabled": not start}
    _refuses(ctx, "unchanged", ops.set_permaculture_auto_assign, enabled=not start)
    _refuses(ctx, "invalid_enabled", ops.set_permaculture_auto_assign, enabled="yes")


# --------------------------------------------------------------------------- GUI texts


def test_every_gui_code_has_a_status_text(qtbot: Any) -> None:
    messages = ops.refusal_messages()
    assert set(messages) == set(ops.GUI_CODES)
    assert all(text for text in messages.values())
