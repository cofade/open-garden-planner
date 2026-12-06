"""Plan georeference end to end: undo, ``.ogp`` persistence, satellite binding, MCP tools."""

from __future__ import annotations

import asyncio
import json
import math
import threading
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core import georeference as geo
from open_garden_planner.core.georeference import PlanGeoreference
from tests.agent_api_helpers import start_server

TOKEN = "georef-transport-token-abcdef123456"
BERLIN = {
    "origin_lat": 52.52, "origin_lon": 13.405, "origin_x_cm": 100.0, "origin_y_cm": 200.0,
    "cm_per_meter_x": 100.0, "cm_per_meter_y": 100.0, "rotation_deg": 0.0,
}


@pytest.fixture()
def app(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        GardenPlannerApp, "_confirm_discard_changes", lambda _self: True, raising=False
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


def gps_to_scene(
    lat: float, lon: float, georef: PlanGeoreference | None, north: float
) -> tuple[float, float]:
    """``core.georeference.gps_to_scene``; ``north`` is required, as it is there."""
    assert georef is not None
    return geo.gps_to_scene(lat, lon, georef, north_angle_deg=north)


def scene_to_gps(
    x: float, y: float, georef: PlanGeoreference | None, north: float
) -> tuple[float, float]:
    """``core.georeference.scene_to_gps``; ``north`` is required, as it is there."""
    assert georef is not None
    return geo.scene_to_gps(x, y, georef, north_angle_deg=north)


def _ctx(app: Any) -> Any:
    return app._agent_host.op_context


def _set_georef(app: Any, georef: dict[str, Any] | None) -> dict[str, Any]:
    """The ``set_georeference`` operation (``clear_georeference`` for None): the bodies the
    MCP tools, the satellite import and the menu run."""
    from open_garden_planner.ui.operations.plan import clear_georeference, set_georeference

    if georef is None:
        return clear_georeference(_ctx(app))
    return set_georeference(_ctx(app), **georef)


def _calibrate(
    app: Any, points: list[dict[str, Any]], append: bool, fit: str = "similarity"
) -> dict[str, Any]:
    from open_garden_planner.ui.operations.plan import calibrate_georeference

    return calibrate_georeference(_ctx(app), control_points=points, append=append, fit=fit)


def _get_georef(app: Any) -> dict[str, Any]:
    from open_garden_planner.ui.operations.plan import get_georeference

    return get_georeference(_ctx(app))


def _depth(win: Any) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


# --- commands and the project manager --------------------------------------------


def test_setting_a_georeference_is_one_undo_step(app: Any) -> None:
    pm, cm = app._project_manager, app.canvas_view.command_manager
    seen: list[Any] = []
    pm.georeference_changed.connect(seen.append)
    before = _depth(app)

    result = _set_georef(app, dict(BERLIN))

    assert _depth(app) == before + 1
    assert result["action"] == "set_georeference" and result["undo_description"]
    assert pm.georeference == PlanGeoreference.from_dict(BERLIN)
    assert pm.georeference is not None and seen[-1] == pm.georeference

    cm.undo()
    assert pm.georeference is None and seen[-1] is None
    cm.redo()
    assert pm.georeference == PlanGeoreference.from_dict(BERLIN)


def test_clearing_is_one_undo_step_and_a_noop_is_refused(app: Any) -> None:
    _set_georef(app, dict(BERLIN))
    depth = _depth(app)
    with pytest.raises(ValueError, match="already has"):
        _set_georef(app, dict(BERLIN))
    assert _depth(app) == depth  # a refusal leaves the undo stack untouched

    result = _set_georef(app, None)
    assert result["action"] == "clear_georeference" and result["georeference"] is None
    assert _depth(app) == depth + 1
    with pytest.raises(ValueError, match="nothing to clear"):
        _set_georef(app, None)  # a second clear is refused, not an empty undo step
    assert _depth(app) == depth + 1
    app.canvas_view.command_manager.undo()
    assert app._project_manager.georeference == PlanGeoreference.from_dict(BERLIN)


def test_north_lock_keeps_the_conversion_when_the_plans_north_changes(app: Any) -> None:
    from open_garden_planner.core.commands import SetPlanNorthCommand

    pm, cm = app._project_manager, app.canvas_view.command_manager
    cm.execute(SetPlanNorthCommand(pm, 30.0))
    locked = _set_georef(app, {**BERLIN, "north_lock": True})
    assert locked["georeference"]["fit_north_angle_deg"] == 30.0
    assert _get_georef(app)["north_locked"] is True
    probe = (2500.0, 1800.0)
    before = scene_to_gps(*probe, pm.georeference, pm.north_angle_deg)
    cm.execute(SetPlanNorthCommand(pm, 0.0))
    assert scene_to_gps(*probe, pm.georeference, pm.north_angle_deg) == pytest.approx(
        before, abs=1e-12)
    # without the lock the same anchor follows the plan's north
    _set_georef(app, dict(BERLIN))
    assert pm.georeference is not None and pm.georeference.fit_north_angle_deg is None
    cm.execute(SetPlanNorthCommand(pm, 30.0))
    assert scene_to_gps(*probe, pm.georeference, pm.north_angle_deg) == pytest.approx(
        before, abs=1e-12)
    cm.execute(SetPlanNorthCommand(pm, 0.0))
    assert scene_to_gps(*probe, pm.georeference, pm.north_angle_deg) != pytest.approx(
        before, abs=1e-9)
    with pytest.raises(ValueError, match="north_lock"):
        _set_georef(app, {**BERLIN, "north_lock": 1})


def test_an_invalid_georeference_changes_nothing(app: Any) -> None:
    depth = _depth(app)
    for bad in (
        {**BERLIN, "origin_lat": float("nan")},
        {**BERLIN, "origin_lat": True},
        {**BERLIN, "origin_lon": 200.0},
        {**BERLIN, "cm_per_meter_x": -1.0},
    ):
        with pytest.raises(ValueError):
            _set_georef(app, bad)
    with pytest.raises(TypeError):  # origin_lat and origin_lon are required
        _set_georef(app, {"origin_lat": 1.0})
    assert _depth(app) == depth and app._project_manager.georeference is None
    assert not app._project_manager.is_dirty


def test_calibration_reports_residuals_in_one_undo_step(app: Any) -> None:
    _set_georef(app, dict(BERLIN))
    base = app._project_manager.georeference
    assert base is not None
    depth = _depth(app)
    points = []
    for x, y in ((0.0, 0.0), (4000.0, 0.0), (0.0, 2500.0), (4000.0, 2500.0)):
        lat, lon = scene_to_gps(x, y, base, 0.0)
        points.append({"lat": lat, "lon": lon, "x_cm": x + 30.0, "y_cm": y - 10.0, "label": f"p{x}"})

    result = _calibrate(app, points, False)

    assert _depth(app) == depth + 1
    assert result["calibration"]["method"] == "similarity"
    assert result["calibration"]["redundancy"] == 4
    assert result["calibration"]["rms_error_cm"] < 1e-3
    assert [r["label"] for r in result["calibration"]["residuals_cm"]] == [p["label"] for p in points]
    cal = app._project_manager.georeference
    assert cal is not None and len(cal.control_points) == 4 and cal.affine_matrix is not None
    lat, lon = scene_to_gps(2000.0, 1000.0, base, 0.0)
    assert gps_to_scene(lat, lon, cal, 0.0) == pytest.approx((2030.0, 990.0), abs=1e-2)

    app.canvas_view.command_manager.undo()
    assert app._project_manager.georeference == base


def test_calibrating_a_bare_plan_uses_the_first_point_as_the_origin(app: Any) -> None:
    result = _calibrate(app,
        [{"lat": 48.0, "lon": 11.0, "x_cm": 500.0, "y_cm": 700.0}], False
    )
    assert result["calibration"]["method"] == "translation"
    georef = app._project_manager.georeference
    assert georef is not None and (georef.origin_lat, georef.origin_x_cm) == (48.0, 500.0)
    # appending a second point refits as a similarity and keeps the first
    lat, lon = scene_to_gps(1500.0, 700.0, georef, 0.0)
    result = _calibrate(app,
        [{"lat": lat, "lon": lon, "x_cm": 1500.0, "y_cm": 700.0}], True
    )
    assert result["calibration"]["method"] == "similarity"
    assert result["calibration"]["point_count"] == 2
    # two points fit a similarity exactly: no redundancy, so no error figure to report
    assert result["calibration"]["rms_error_cm"] is None and result["calibration"]["note"]
    with pytest.raises(ValueError):
        _calibrate(app, [], False)
    with pytest.raises(ValueError):
        _calibrate(app, [{"lat": 1.0, "lon": 2.0, "x_cm": "a", "y_cm": 0}], False)


def test_a_one_point_refit_on_the_first_point_moves_nothing(app: Any) -> None:
    """Two points fit rotation and scale; refitting on the unchanged first point alone
    changes only the translation, so the second point keeps its scene position."""
    p1 = {"lat": 48.0, "lon": 11.0, "x_cm": 0.0, "y_cm": 0.0}
    p2 = {"lat": 48.0 + 10.0 / geo.meters_per_degree(48.0)[0], "lon": 11.0,
          "x_cm": 0.0, "y_cm": 2000.0}  # 10 m north drawn 20 m up: the fit scales by 2
    _calibrate(app, [p1, p2], False)
    pm = app._project_manager
    before = gps_to_scene(p2["lat"], p2["lon"], pm.georeference, pm.north_angle_deg)
    assert before == pytest.approx((0.0, 2000.0), abs=1e-6)
    depth = _depth(app)

    report = _calibrate(app, [p1], False)

    assert report["calibration"]["method"] == "translation"
    assert _depth(app) == depth + 1
    after = gps_to_scene(p2["lat"], p2["lon"], pm.georeference, pm.north_angle_deg)
    assert after == pytest.approx(before, abs=1e-6)


def test_the_read_view_follows_the_plans_north_angle(app: Any) -> None:
    assert _get_georef(app)["configured"] is False
    _set_georef(app, dict(BERLIN))
    flat = _get_georef(app)
    assert flat["configured"] is True and flat["calibrated"] is False
    assert flat["bounds"]["max_lat"] > flat["bounds"]["min_lat"]
    app._project_manager.set_north_angle(90.0)
    turned = _get_georef(app)
    assert turned["north_angle_deg"] == 90.0
    assert turned["bounds"]["corners"]["north_east"] != flat["bounds"]["corners"]["north_east"]


# --- persistence --------------------------------------------------------------------


def _save_and_read(app: Any, path: Path) -> dict[str, Any]:
    app._project_manager.save(app.canvas_scene, path)
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_georeference_round_trips_through_an_ogp_file(app: Any, tmp_path: Path) -> None:
    from open_garden_planner.core.project import FILE_VERSION_GEOREFERENCE

    _set_georef(app, dict(BERLIN))
    lat, lon = scene_to_gps(300.0, 400.0, app._project_manager.georeference, 0.0)
    _calibrate(app,
        [{"lat": lat, "lon": lon, "x_cm": 310.0, "y_cm": 395.0, "label": "gate"}], False
    )
    stored = app._project_manager.georeference
    path = tmp_path / "geo.ogp"

    data = _save_and_read(app, path)

    # A georeferenced file is stamped 1.5: an older build refuses it instead of
    # dropping the anchor on save (ADR-086).
    assert data["version"] == FILE_VERSION_GEOREFERENCE == "1.5"
    assert stored is not None
    # a top-level key next to north_angle_deg, not a metadata entry
    assert data["georeference"] == stored.to_dict()
    assert "georeference" not in data["metadata"]
    assert "modified" in data["metadata"]

    app._project_manager.new_project()
    assert app._project_manager.georeference is None
    app._project_manager.load(app.canvas_scene, path)
    assert app._project_manager.georeference == stored


def test_a_plan_without_a_georeference_writes_no_key_and_loads_none(app: Any, tmp_path: Path) -> None:
    from open_garden_planner.core.project import FILE_VERSION

    path = tmp_path / "plain.ogp"
    data = _save_and_read(app, path)
    assert "georeference" not in data and "georeference" not in data["metadata"]
    # No georeference: the file stays at the old format and opens in older builds.
    assert data["version"] == FILE_VERSION == "1.4"
    app._project_manager.load(app.canvas_scene, path)
    assert app._project_manager.georeference is None


def test_a_file_from_a_format_newer_than_the_georeference_format_is_refused(
    app: Any, tmp_path: Path
) -> None:
    from open_garden_planner.core.project import MAX_SUPPORTED_FILE_VERSION

    assert MAX_SUPPORTED_FILE_VERSION == "1.5"
    path = tmp_path / "future.ogp"
    data = _save_and_read(app, path)
    data["version"] = "1.6"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="newer version"):
        app._project_manager.load(app.canvas_scene, path)


def test_a_template_from_a_georeferenced_plan_stays_format_1_4(
    app: Any, tmp_path: Path
) -> None:
    """The template strips the georeference, so it must also drop the 1.5 stamp an
    older build would refuse."""
    _set_georef(app, dict(BERLIN))
    path = tmp_path / "template.ogp"
    app._project_manager.save_template(app.canvas_scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == "1.4" and "georeference" not in data


def test_a_georeference_under_metadata_is_ignored_and_the_plan_opens(
    app: Any, tmp_path: Path
) -> None:
    """Only the top-level key is read: a ``metadata.georeference`` entry is not a
    georeference, and a plan carrying one still opens."""
    path = tmp_path / "under-metadata.ogp"
    data = _save_and_read(app, path)
    data["metadata"]["georeference"] = dict(BERLIN)
    path.write_text(json.dumps(data), encoding="utf-8")
    app._project_manager.new_project()
    app._project_manager.load(app.canvas_scene, path)
    assert app._project_manager.georeference is None
    data["georeference"] = dict(BERLIN)
    path.write_text(json.dumps(data), encoding="utf-8")
    app._project_manager.load(app.canvas_scene, path)
    assert app._project_manager.georeference == PlanGeoreference.from_dict(BERLIN)


def test_an_unreadable_stored_georeference_still_opens_the_plan(
    app: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "bad.ogp"
    data = _save_and_read(app, path)
    for bad in (
        {"origin_lat": "x"},
        {"origin_lat": 999.0, "origin_lon": 0.0},
        [1, 2],
        "no",
        False,  # a falsey non-object used to become "none" before the parser could log it
    ):
        data["georeference"] = bad
        path.write_text(json.dumps(data), encoding="utf-8")
        app._project_manager.new_project()
        with caplog.at_level("WARNING", logger="open_garden_planner.core.georeference"):
            app._project_manager.load(app.canvas_scene, path)
        assert app._project_manager.georeference is None
        assert "plan georeference" in caplog.text
        caplog.clear()


def test_a_non_finite_stored_number_rejects_the_whole_file(app: Any, tmp_path: Path) -> None:
    from open_garden_planner.core.plan_io import PlanValidationError

    path = tmp_path / "nan.ogp"
    data = _save_and_read(app, path)
    data["georeference"] = {**BERLIN, "origin_lat": 1e999}  # -> Infinity in JSON
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises((PlanValidationError, ValueError)):
        app._project_manager.load(app.canvas_scene, path)


def test_new_plan_forgets_the_georeference(app: Any) -> None:
    _set_georef(app, dict(BERLIN))
    app._project_manager.new_project()
    assert app._project_manager.georeference is None


# --- satellite import auto-binding --------------------------------------------------


def test_the_satellite_import_has_no_private_binding_helper(app: Any) -> None:
    """The import binds inside apply_satellite_background through the builder the
    set_georeference operation uses, not through a GUI-only helper."""
    from open_garden_planner.ui.operations import plan as plan_operations

    assert not hasattr(plan_operations, "bind_satellite_georeference")
    assert not hasattr(app, "_bind_satellite_georeference")


def _fake_picker(monkeypatch: pytest.MonkeyPatch, app: Any) -> None:
    """Make the satellite menu action import a fixed picture, with no map and no network."""
    import sys
    import types

    from PIL import Image
    from PyQt6.QtWidgets import QDialog

    from open_garden_planner.services.google_maps_service import BoundingBox, FetchResult

    # A 120 m x 90 m picture at 48.137 N, with the WGS84 corners the real fetch produces
    # from 400 x 300 pixels at 0.3 m/px (Web Mercator ground metres).
    spherical_m_per_deg = 111319.49079327358
    half_lat = 45.0 / spherical_m_per_deg
    half_lon = 60.0 / (spherical_m_per_deg * math.cos(math.radians(48.137)))
    result = FetchResult(
        image=Image.new("RGB", (400, 300), (60, 90, 50)),
        meters_per_pixel=0.3,
        zoom=19,
        bbox=BoundingBox(
            nw_lat=48.137 + half_lat,
            nw_lng=11.575 - half_lon,
            se_lat=48.137 - half_lat,
            se_lng=11.575 + half_lon,
        ),
        tile_grid=(1, 1),
    )

    class _Picker:
        DialogCode = QDialog.DialogCode
        fetch_result = result

        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        @staticmethod
        def is_available(_key: Any = None) -> bool:
            return True

        def exec(self) -> Any:
            return QDialog.DialogCode.Accepted

    # the real module needs QtWebEngine before the application exists: stand in for it whole
    module = types.ModuleType("open_garden_planner.ui.dialogs.map_picker_dialog")
    module.MapPickerDialog = _Picker  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "open_garden_planner.ui.dialogs.map_picker_dialog", module)
    monkeypatch.setattr(app, "_resolved_google_maps_api_key", lambda: "test-key")


def _backgrounds(app: Any) -> list[Any]:
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    return [i for i in app.canvas_scene.items() if isinstance(i, BackgroundImageItem)]


def test_the_import_menu_action_binds_the_georeference_end_to_end(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_picker(monkeypatch, app)
    canvas_before = app.canvas_scene.canvas_rect
    depth = _depth(app)
    app._on_load_satellite_background()
    georef = app._project_manager.georeference
    assert georef is not None and len(_backgrounds(app)) == 1
    # the picture, the canvas size and the georeference are ONE undo step (#834, #1041)
    assert _depth(app) == depth + 1
    from PyQt6.QtCore import QRectF

    picture = _backgrounds(app)[0].mapRectToScene(
        QRectF(_backgrounds(app)[0].pixmap().rect())
    )
    assert gps_to_scene(48.137, 11.575, georef, 0.0) == pytest.approx(
        (picture.center().x(), picture.center().y()), abs=1e-3)
    app.canvas_view.command_manager.undo()
    assert app._project_manager.georeference is None and _backgrounds(app) == []
    assert app.canvas_scene.canvas_rect == canvas_before
    assert _depth(app) == depth


def test_the_gui_binding_is_what_set_georeference_with_north_lock_stores(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One builder: the GUI's binding and set_georeference(north_lock=true) with the same
    arguments store the identical georeference, so an agent can reach it."""
    from open_garden_planner.core.commands import SetPlanNorthCommand
    from open_garden_planner.ui.operations.plan import set_georeference

    pm, cm = app._project_manager, app.canvas_view.command_manager
    cm.execute(SetPlanNorthCommand(pm, 25.0))
    _fake_picker(monkeypatch, app)
    app._on_load_satellite_background()
    bound = pm.georeference
    assert bound is not None and bound.fit_north_angle_deg == 25.0
    assert bound.rotation_deg == -25.0
    cm.undo()
    assert pm.georeference is None
    _fake_picker(monkeypatch, app)  # the same picture again, then the agent's way
    app._on_load_satellite_background()
    _set_georef(app, None)
    set_georeference(
        _ctx(app),
        origin_lat=bound.origin_lat,
        origin_lon=bound.origin_lon,
        origin_x_cm=bound.origin_x_cm,
        origin_y_cm=bound.origin_y_cm,
        cm_per_meter_x=bound.cm_per_meter_x,
        cm_per_meter_y=bound.cm_per_meter_y,
        rotation_deg=-pm.north_angle_deg,
        north_lock=True,
    )
    assert pm.georeference == bound


def test_the_imported_picture_corners_keep_their_source_lat_lon(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old binding assumed 100 cm per metre on both axes; a Web-Mercator picture's
    northing scale differs from WGS84, so an off-centre pixel drifted by metres. Every
    picture corner must map back to its own bbox lat/lon."""
    _fake_picker(monkeypatch, app)
    app._on_load_satellite_background()
    pm = app._project_manager
    georef = pm.georeference
    from PyQt6.QtCore import QRectF

    image = _backgrounds(app)[0]
    nw = image.geo_metadata["bbox_nw"]
    se = image.geo_metadata["bbox_se"]
    picture = image.mapRectToScene(QRectF(image.pixmap().rect()))
    assert georef is not None
    # The binding uses the picture's own rectangle, not Qt's padded item bounds. Scene
    # y=0 is the picture's south edge; QRectF.bottom() is the larger (north) y.
    assert scene_to_gps(
        picture.left(), picture.bottom(), georef, pm.north_angle_deg
    ) == pytest.approx((nw[0], nw[1]), abs=1e-9)
    assert scene_to_gps(
        picture.right(), picture.top(), georef, pm.north_angle_deg
    ) == pytest.approx((se[0], se[1]), abs=1e-9)
    # The canvas is the legacy padded item size; the picture sits inside it.
    canvas = app.canvas_scene.canvas_rect
    assert canvas.width() > picture.width() and canvas.height() > picture.height()
    # Each axis gets the source projection's own scale, not a rounded 100 on both.
    assert georef.cm_per_meter_x == pytest.approx(100.0, rel=5e-3)
    assert georef.cm_per_meter_y == pytest.approx(100.0, rel=5e-3)
    assert georef.cm_per_meter_y > georef.cm_per_meter_x


def test_a_picture_pixel_keeps_its_gps_position_when_the_plans_north_changes(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app._project_manager.set_north_angle(30.0)
    _fake_picker(monkeypatch, app)
    app._on_load_satellite_background()
    pm = app._project_manager
    georef = pm.georeference
    assert georef is not None and georef.fit_north_angle_deg == 30.0
    centre = app.canvas_scene.canvas_rect.center()
    probe = (centre.x() + 800.0, centre.y() - 500.0)  # a pixel 8 m east, 5 m south of the centre
    before = scene_to_gps(*probe, georef, pm.north_angle_deg)

    pm.set_north_angle(0.0)  # the user edits the plan's north afterwards

    assert scene_to_gps(*probe, pm.georeference, pm.north_angle_deg) == pytest.approx(
        before, abs=1e-12)
    # and the picture is still north-up: 8 m east of the centre is east of it in GPS
    assert before[1] > 11.575 and before[0] < 48.137


def test_a_one_point_recalibration_after_a_north_change_keeps_the_picture_in_place(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind at plan north 30, set the plan's north to 0 (the lock holds), recalibrate on
    the one point that is already right: no picture pixel may move in lat/lon."""
    from open_garden_planner.core.commands import SetPlanNorthCommand

    pm, cm = app._project_manager, app.canvas_view.command_manager
    cm.execute(SetPlanNorthCommand(pm, 30.0))
    _fake_picker(monkeypatch, app)
    app._on_load_satellite_background()
    assert pm.georeference is not None and pm.georeference.fit_north_angle_deg == 30.0
    centre = app.canvas_scene.canvas_rect.center()
    probe = (centre.x(), centre.y() + 3000.0)  # a picture pixel 30 m north of the centre
    before = scene_to_gps(*probe, pm.georeference, pm.north_angle_deg)
    cm.execute(SetPlanNorthCommand(pm, 0.0))
    assert scene_to_gps(*probe, pm.georeference, pm.north_angle_deg) == pytest.approx(
        before, abs=1e-9)

    bound = pm.georeference
    assert bound is not None
    report = _calibrate(app, [{
        "lat": bound.origin_lat,
        "lon": bound.origin_lon,
        "x_cm": bound.origin_x_cm,
        "y_cm": bound.origin_y_cm,
    }], False)

    assert report["calibration"]["method"] == "translation"
    after = scene_to_gps(*probe, pm.georeference, pm.north_angle_deg)
    assert after == pytest.approx(before, abs=1e-9)
    assert pm.georeference.fit_north_angle_deg == 30.0


def test_declining_the_replacement_changes_nothing(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_georef(app, dict(BERLIN))
    kept = app._project_manager.georeference
    canvas_before = app.canvas_scene.canvas_rect
    depth = _depth(app)
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *_a, **_k: asked.append("asked") or QMessageBox.StandardButton.No,
    )
    _fake_picker(monkeypatch, app)

    app._on_load_satellite_background()

    assert asked == ["asked"]
    assert app._project_manager.georeference == kept  # the anchor is kept ...
    assert _backgrounds(app) == []  # ... and no picture was dropped beside it
    assert app.canvas_scene.canvas_rect == canvas_before
    assert _depth(app) == depth


def test_a_plan_switch_during_the_replacement_question_discards_the_answer(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The consent is for the plan that was open when the question appeared. An agent
    that opens another plan while the modal question is up must not get plan A's "Yes"
    applied to plan B, and the picker must not fetch at all."""
    import sys
    import types

    from PyQt6.QtWidgets import QDialog

    _set_georef(app, dict(BERLIN))
    opened: list[bool] = []

    class _Picker:
        DialogCode = QDialog.DialogCode
        fetch_result = None

        @staticmethod
        def is_available(_key: Any = None) -> bool:
            return True

        def __init__(self, *_a: Any, **_k: Any) -> None:
            opened.append(True)

        def exec(self) -> Any:
            return QDialog.DialogCode.Accepted

    module = types.ModuleType("open_garden_planner.ui.dialogs.map_picker_dialog")
    module.MapPickerDialog = _Picker  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(app, "_resolved_google_maps_api_key", lambda: "test-key")

    asked: list[bool] = []

    def switch_plan(*_a: Any, **_k: Any) -> Any:
        asked.append(True)
        # The agent opens another plan while the modal question is up.
        app._project_manager.new_project()
        app.canvas_scene.reset_document_diagnostics()
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", switch_plan)
    app._on_load_satellite_background()

    assert asked == [True]
    assert opened == []  # aborted before the billable picker
    assert _backgrounds(app) == [] and app._project_manager.georeference is None


def test_agreeing_replaces_the_georeference_with_the_pictures(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_georef(app, dict(BERLIN))
    kept = app._project_manager.georeference
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    _fake_picker(monkeypatch, app)

    app._on_load_satellite_background()

    georef = app._project_manager.georeference
    assert georef != kept and georef is not None and len(_backgrounds(app)) == 1
    assert georef.origin_lat == pytest.approx(48.137)


def test_one_undo_after_a_replacing_import_restores_the_old_georeference_picture_and_canvas(
    app: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from PIL import Image

    from open_garden_planner.ui.operations.plan_setup import import_background_image

    old_png = tmp_path / "old.png"
    Image.new("RGB", (40, 30), (200, 0, 0)).save(old_png)
    import_background_image(_ctx(app), file_path=str(old_png))
    (old,) = _backgrounds(app)
    _set_georef(app, dict(BERLIN))
    kept = app._project_manager.georeference
    canvas_before = app.canvas_scene.canvas_rect
    depth = _depth(app)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    _fake_picker(monkeypatch, app)

    app._on_load_satellite_background()

    assert app._project_manager.georeference != kept and _backgrounds(app) != [old]
    assert _depth(app) == depth + 1
    app.canvas_view.command_manager.undo()
    assert app._project_manager.georeference == kept
    assert _backgrounds(app) == [old]
    assert app.canvas_scene.canvas_rect == canvas_before


def test_a_plan_without_a_georeference_is_not_asked(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: Any, **_k: Any) -> None:
        raise AssertionError("no question belongs here: there is nothing to replace")

    monkeypatch.setattr(QMessageBox, "question", refuse)
    _fake_picker(monkeypatch, app)
    app._on_load_satellite_background()
    assert app._project_manager.georeference is not None


def test_clear_georeference_is_one_undo_step_and_follows_the_state(app: Any) -> None:
    action = app._clear_georef_action
    assert not action.isEnabled()
    _set_georef(app, dict(BERLIN))
    assert action.isEnabled()
    depth = _depth(app)
    action.trigger()
    assert app._project_manager.georeference is None and not action.isEnabled()
    assert _depth(app) == depth + 1
    app.canvas_view.command_manager.undo()
    assert app._project_manager.georeference is not None and action.isEnabled()


def test_a_season_copy_keeps_the_georeference(app: Any, tmp_path: Path) -> None:
    _set_georef(app, dict(BERLIN))
    nxt = tmp_path / "next-season.ogp"
    app._project_manager.create_new_season(app.canvas_scene, 2027, nxt)
    data = json.loads(nxt.read_text(encoding="utf-8"))
    assert data["georeference"]["origin_lat"] == 52.52


def test_a_fit_option_other_than_the_two_is_refused(app: Any) -> None:
    pts = [{"lat": 48.0, "lon": 11.0, "x_cm": 0.0, "y_cm": 0.0},
           {"lat": 48.001, "lon": 11.0, "x_cm": 0.0, "y_cm": 1000.0}]
    with pytest.raises(ValueError):
        _calibrate(app, pts, False, "skew")
    with pytest.raises(ValueError, match="at least three"):
        _calibrate(app, pts, False, "affine")
    assert app._project_manager.georeference is None


def test_an_identical_refit_pushes_no_empty_undo_step(app: Any) -> None:
    pts = [{"lat": 48.0, "lon": 11.0, "x_cm": 500.0, "y_cm": 700.0}]
    _calibrate(app, pts, False)
    depth = _depth(app)
    with pytest.raises(ValueError, match="nothing to change"):
        _calibrate(app, pts, False)
    assert _depth(app) == depth


# --- the MCP surface over the real transport ----------------------------------------


def _call(server: Any, qtbot: Any, calls: list[tuple[str, dict[str, Any]]],
          token: str | None = TOKEN) -> list[Any]:
    out: list[Any] = []
    state: dict[str, Any] = {}

    async def body() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with (
            streamablehttp_client(server.url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                call = await session.call_tool(name, args)
                out.append(call)

    def run() -> None:
        try:
            asyncio.run(body())
        except Exception as exc:
            state["error"] = exc
        finally:
            state["done"] = True

    threading.Thread(target=run, name="mcp-georef-test-client").start()
    qtbot.waitUntil(lambda: state.get("done", False), timeout=20000)
    assert state.get("error") is None, state.get("error")
    return out


def test_georeference_tools_over_the_real_transport(app: Any, qtbot: Any) -> None:
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    try:
        depth = _depth(app)
        first, setter, after = _call(server, qtbot, [
            ("get_georeference", {}),
            ("set_georeference", {"origin_lat": 52.52, "origin_lon": 13.405,
                                  "origin_x_cm": 100, "origin_y_cm": 200.0}),
            ("get_georeference", {}),
        ])
        assert first.structuredContent["configured"] is False
        assert setter.isError is False and setter.structuredContent["action"] == "set_georeference"
        assert after.structuredContent["configured"] is True
        assert after.structuredContent["georeference"]["cm_per_meter_y"] == 100.0  # defaults to x
        assert _depth(app) == depth + 1

        lat, lon = scene_to_gps(1000.0, 600.0, app._project_manager.georeference, 0.0)
        (cal,) = _call(server, qtbot, [("calibrate_georeference", {"control_points": [
            {"lat": lat, "lon": lon, "x_cm": 1005.0, "y_cm": 600.0, "label": "corner"}]})])
        assert cal.isError is False
        report = cal.structuredContent["calibration"]
        assert report["method"] == "translation" and report["residuals_cm"][0]["label"] == "corner"
        assert _depth(app) == depth + 2

        (cleared, again) = _call(server, qtbot, [("clear_georeference", {}),
                                                 ("clear_georeference", {})])
        assert cleared.structuredContent["action"] == "clear_georeference"
        assert app._project_manager.georeference is None
        assert again.isError and _depth(app) == depth + 3
    finally:
        server.stop()


def test_bad_arguments_are_refused_before_any_change(app: Any, qtbot: Any) -> None:
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    try:
        depth = _depth(app)
        calls = _call(server, qtbot, [
            ("set_georeference", {"origin_lat": True, "origin_lon": 13.0}),
            ("set_georeference", {"origin_lat": 91.0, "origin_lon": 13.0}),
            ("set_georeference", {"origin_lat": 1.0, "origin_lon": 1.0, "cm_per_meter_x": 0}),
            ("set_georeference", {"origin_lat": 1.0}),
            ("set_georeference", {"origin_lat": 1.0, "origin_lon": 1.0, "north_lock": 1}),
            ("clear_georeference", {}),
            ("calibrate_georeference", {"control_points": []}),
            ("calibrate_georeference", {"control_points": [{"lat": 1, "lon": 1, "x_cm": "a", "y_cm": 0}]}),
            # StrictBool: a valid calibration must not become an append (or a replace)
            # because the caller sent 1/"yes" instead of true/false.
            ("calibrate_georeference", {
                "control_points": [{"lat": 52.52, "lon": 13.405, "x_cm": 0, "y_cm": 0}],
                "append": 1,
            }),
        ])
        assert all(c.isError for c in calls)
        assert _depth(app) == depth and app._project_manager.georeference is None
    finally:
        server.stop()


def test_the_write_tools_refuse_a_missing_or_wrong_token(app: Any, qtbot: Any) -> None:
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    try:
        calls = _call(server, qtbot, [("set_georeference", {"origin_lat": 1.0, "origin_lon": 1.0})],
                      token="not-the-token")
        assert calls[0].isError
        assert app._project_manager.georeference is None
    finally:
        server.stop()


def test_a_calibrated_read_view_reports_the_locked_fit_north(app: Any) -> None:
    app._project_manager.set_north_angle(20.0)
    _set_georef(app, dict(BERLIN))
    lat, lon = scene_to_gps(300.0, 400.0, app._project_manager.georeference, 20.0)
    _calibrate(app,
        [{"lat": lat, "lon": lon, "x_cm": 310.0, "y_cm": 395.0}], False
    )
    before = _get_georef(app)
    assert before["north_locked"] is True and before["fit_north_angle_deg"] == 20.0
    app._project_manager.set_north_angle(80.0)
    after = _get_georef(app)
    assert after["north_angle_deg"] == 80.0 and after["fit_north_angle_deg"] == 20.0
    assert after["bounds"] == before["bounds"]  # the north change did not skew the fit
    flat = _set_georef(app, dict(BERLIN))
    assert flat["georeference"].get("fit_north_angle_deg") is None
    assert _get_georef(app)["north_locked"] is False


def test_calibrating_a_bare_plan_keeps_rotation_zero_like_set_georeference(app: Any) -> None:
    app._project_manager.set_north_angle(35.0)
    _calibrate(app,
        [{"lat": 48.0, "lon": 11.0, "x_cm": 500.0, "y_cm": 700.0}], False
    )
    georef = app._project_manager.georeference
    assert georef is not None and georef.rotation_deg == 0.0
    assert georef.fit_north_angle_deg == 35.0


def test_huge_control_point_coordinates_are_refused_by_the_operation(app: Any) -> None:
    depth = _depth(app)
    for points in (
        [{"lat": 52.5, "lon": 13.4, "x_cm": 0, "y_cm": 0},
         {"lat": 52.5, "lon": 13.5, "x_cm": 1e308, "y_cm": 0}],
        [{"lat": 52.5, "lon": 13.4, "x_cm": 1e200, "y_cm": 1e200},
         {"lat": 52.5, "lon": 13.5, "x_cm": -1e200, "y_cm": 1e200},
         {"lat": 52.6, "lon": 13.4, "x_cm": 1e200, "y_cm": -1e200}],
        [{"lat": 52.5, "lon": 13.4, "x_cm": 100000.01, "y_cm": 0}],
    ):
        with pytest.raises(ValueError, match="x_cm"):
            _calibrate(app, points, False)
    assert _depth(app) == depth and app._project_manager.georeference is None
    edge = _calibrate(app, [{"lat": 52.5, "lon": 13.4, "x_cm": 100000.0, "y_cm": -100000.0}],
                      False)
    assert edge["calibration"]["method"] == "translation"


def test_the_read_view_survives_a_canvas_corner_beyond_the_pole(app: Any) -> None:
    _set_georef(app, {"origin_lat": 89.0, "origin_lon": 10.0, "cm_per_meter_x": 0.1})
    app.canvas_scene.resize_canvas(1000.0, 100000.0)  # 1000 km north at 0.1 cm per metre
    view = _get_georef(app)
    assert view["configured"] is True and view["bounds"] is None
    assert "unavailable" in view["bounds_note"]
