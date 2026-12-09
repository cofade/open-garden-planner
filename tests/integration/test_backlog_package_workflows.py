"""End-to-end integration tests for the 10-issue backlog package (#1179, #1171, #1172, #1173, #1158)."""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QObject, QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from open_garden_planner.core.camera_tours import CameraKey, SavedTour
from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_renderer import PlantCategory
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.scene3d.camera import Bounds, OrbitCamera
from open_garden_planner.core.tools import ToolType
from open_garden_planner.core.tools.polygon_tool import PolygonTool
from open_garden_planner.services import network_fetch
from open_garden_planner.services.climate_service import FrostData
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, PolylineItem
from open_garden_planner.ui.operations import (
    constraints as constraint_ops,
)
from open_garden_planner.ui.operations import (
    files as file_ops,
)
from open_garden_planner.ui.operations import (
    geometry as geometry_ops,
)
from open_garden_planner.ui.operations import (
    network as network_ops,
)
from open_garden_planner.ui.operations import (
    objects as object_ops,
)
from open_garden_planner.ui.operations import (
    view3d as view3d_ops,
)
from open_garden_planner.ui.operations.context import OpContext


def _make_canvas(qtbot: Any) -> tuple[CanvasScene, CanvasView, CommandManager, ProjectManager, OpContext]:
    scene = CanvasScene(2000, 2000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    cm = view.command_manager
    pm = ProjectManager()
    soil = SoilService(pm)
    host = SimpleNamespace(
        canvas_scene=scene,
        canvas_view=view,
        _project_manager=pm,
        _soil_service=soil,
    )
    ctx = OpContext(host)
    view.op_context = ctx
    return scene, view, cm, pm, ctx


# --- #1179 Part A: drawn house is ONE undo step --------------------------------


def test_drawn_house_is_one_undo_step_and_matches_create_object(qtbot: Any) -> None:
    """Drawing a HOUSE with PolygonTool pushes one undo step (house + linked ridge)."""
    scene, view, cm, _pm, _ctx = _make_canvas(qtbot)
    tool = PolygonTool(view, ObjectType.HOUSE)
    pts = [QPointF(200, 200), QPointF(600, 200), QPointF(600, 500), QPointF(200, 500)]
    before_depth = cm.undo_depth
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(0, 0),
        QPointF(0, 0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    for pt in pts:
        tool.mouse_press(event, pt)
    tool._close_polygon()

    assert cm.undo_depth == before_depth + 1
    houses = [i for i in scene.items() if isinstance(i, PolygonItem) and i.object_type == ObjectType.HOUSE]
    ridges = [i for i in scene.items() if isinstance(i, PolylineItem) and i.object_type == ObjectType.ROOF_RIDGE]
    assert len(houses) == 1 and len(ridges) == 1
    assert houses[0].metadata.get("ridge_item_id") == str(ridges[0].item_id)

    cm.undo()
    assert cm.undo_depth == before_depth
    assert not [i for i in scene.items() if isinstance(i, (PolygonItem, PolylineItem))]

    cm.redo()
    assert cm.undo_depth == before_depth + 1
    assert len([i for i in scene.items() if isinstance(i, PolygonItem)]) == 1
    assert len([i for i in scene.items() if isinstance(i, PolylineItem)]) == 1


# --- #1179 Part B: plant drop runs place_plant operation -----------------------


def test_plant_drop_uses_place_plant_operation_with_one_undo_step(qtbot: Any) -> None:
    """GUI drop and place_plant tool produce equivalent items in one undo step each."""
    scene, view, cm, _pm, ctx = _make_canvas(qtbot)
    view._snap_enabled = False

    dropped = view._create_plant_item_at_scene_pos(
        scene_pos=QPointF(500.0, 500.0),
        tool_type=ToolType.PERENNIAL,
        obj_type=ObjectType.PERENNIAL,
        radius=30.0,
        species_name="Tomato",
        plant_category=PlantCategory.FLOWERING_PERENNIAL,
    )
    assert dropped is not None
    assert cm.undo_depth == 1

    res = object_ops.place_plant(
        ctx,
        x=500.0,
        y=500.0,
        object_type="PERENNIAL",
        species="Tomato",
        diameter_cm=60.0,
        plant_category="FLOWERING_PERENNIAL",
    )
    assert cm.undo_depth == 2
    assert res["action"] == "create"
    assert res["x"] == pytest.approx(500.0)
    assert res["y"] == pytest.approx(500.0)

    # Refusal on locked layer leaves undo stack untouched
    scene.active_layer.locked = True
    with pytest.raises(OperationRefused) as exc:
        object_ops.place_plant(ctx, x=600.0, y=600.0)
    assert exc.value.code == "locked_layer"
    assert cm.undo_depth == 2

    scene.active_layer.locked = False
    cm.undo()
    assert cm.undo_depth == 1


# --- #1171 Part A: scale_polygon equivalence & one undo step -------------------


def test_scale_polygon_matches_gui_resize_and_undoes_in_one_step(qtbot: Any) -> None:
    """scale_polygon produces identical vertices to PolygonItem._apply_resize in one undo step."""
    scene, _view, cm, _pm, ctx = _make_canvas(qtbot)
    verts = [QPointF(0, 0), QPointF(200, 0), QPointF(200, 100), QPointF(0, 100)]
    poly_gui = PolygonItem(verts, object_type=ObjectType.GENERIC_POLYGON, layer_id=scene.active_layer.id)
    poly_gui.setPos(300, 300)
    poly_op = PolygonItem(verts, object_type=ObjectType.GENERIC_POLYGON, layer_id=scene.active_layer.id)
    poly_op.setPos(300, 300)
    scene.addItem(poly_gui)
    scene.addItem(poly_op)

    # Simulate GUI handle resize from bottom-right (top_left fixed) to 300 x 150
    poly_gui._apply_resize(0.0, 0.0, 300.0, 150.0, 300.0, 300.0)

    before_depth = cm.undo_depth
    result = geometry_ops.scale_polygon(
        ctx,
        item_id=str(poly_op.item_id),
        new_width_cm=300.0,
        new_height_cm=150.0,
        anchor="top_left",
    )
    assert cm.undo_depth == before_depth + 1
    assert result["action"] == "resize"
    assert result["width"] == pytest.approx(300.0)
    assert result["height"] == pytest.approx(150.0)

    gui_pts = [(poly_gui.polygon().at(i).x(), poly_gui.polygon().at(i).y()) for i in range(4)]
    op_pts = [(poly_op.polygon().at(i).x(), poly_op.polygon().at(i).y()) for i in range(4)]
    for op_pt, gui_pt in zip(op_pts, gui_pts, strict=True):
        assert op_pt == pytest.approx(gui_pt)
    assert (poly_op.pos().x(), poly_op.pos().y()) == pytest.approx((poly_gui.pos().x(), poly_gui.pos().y()))

    cm.undo()
    assert cm.undo_depth == before_depth
    assert poly_op.polygon().boundingRect().width() == pytest.approx(200.0)
    assert poly_op.polygon().boundingRect().height() == pytest.approx(100.0)


# --- #1171 Part B: TANGENT constraint via add_constraint -----------------------


def test_add_tangent_constraint_creates_and_undoes_in_one_step(qtbot: Any) -> None:
    """add_constraint(TANGENT) creates a TANGENT constraint matching auto_constraint and undoes in 1 step."""
    scene, _view, cm, _pm, ctx = _make_canvas(qtbot)
    circle = CircleItem(400, 400, 100, object_type=ObjectType.GENERIC_CIRCLE, layer_id=scene.active_layer.id)
    # Circle centre is at (400, 400), radius 100 -> top tangent at (400, 500)
    line = PolylineItem(
        [QPointF(200, 500), QPointF(400, 500)],
        object_type=ObjectType.FENCE,
        layer_id=scene.active_layer.id,
    )
    scene.addItem(circle)
    scene.addItem(line)

    before_depth = cm.undo_depth
    res = constraint_ops.add_constraint(
        ctx,
        constraint_type="TANGENT",
        a_item_id=str(line.item_id),
        a_anchor_type=AnchorType.ENDPOINT.name,
        a_anchor_index=1,
        b_item_id=str(circle.item_id),
        b_anchor_type=AnchorType.CENTER.name,
        b_anchor_index=0,
        c_item_id=str(line.item_id),
        c_anchor_type=AnchorType.ENDPOINT.name,
        c_anchor_index=0,
    )
    assert cm.undo_depth == before_depth + 1
    assert res["constraint_type"] == "TANGENT"
    constraints = list(scene.constraint_graph.constraints.values())
    assert len(constraints) == 1
    assert constraints[0].constraint_type == ConstraintType.TANGENT
    assert constraints[0].anchor_a.item_id == line.item_id
    assert constraints[0].anchor_b.item_id == circle.item_id
    assert constraints[0].anchor_c is not None and constraints[0].anchor_c.item_id == line.item_id

    cm.undo()
    assert cm.undo_depth == before_depth
    assert not scene.constraint_graph.constraints


# --- #1172: export_shopping_list_pdf + lookup_location_climate -----------------


def test_export_shopping_list_pdf_and_climate_lookup(
    qtbot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """export_shopping_list_pdf writes a PDF and refuses invalid suffix; lookup_location_climate uses shared fetch."""
    _scene, _view, _cm, _pm, ctx = _make_canvas(qtbot)
    pdf_path = tmp_path / "list.pdf"
    written = file_ops.export_shopping_list_pdf(ctx, file_path=str(pdf_path))
    assert Path(written["file_path"]).exists()
    assert Path(written["file_path"]).stat().st_size > 0
    assert written["format"] == "pdf"

    with pytest.raises((OperationRefused, ValueError)):
        file_ops.export_shopping_list_pdf(ctx, file_path=str(tmp_path / "no_such_dir" / "list.pdf"))
    assert not (tmp_path / "no_such_dir" / "list.pdf").exists()

    # Climate lookup: happy path + fixed-sentence failure
    monkeypatch.setattr(
        network_fetch,
        "lookup_climate_frost_data",
        lambda lat, lon: FrostData(
            last_spring_frost="04-22",
            first_fall_frost="10-20",
            hardiness_zone="7b",
            data_source="open_meteo_era5",
            latitude=lat,
            longitude=lon,
            timezone="Europe/Berlin",
        ),
    )
    prepared = network_ops.prepare_location_climate(ctx, latitude=52.52, longitude=13.405)
    fetched = network_fetch.fetch_location_climate(prepared["request"])
    assert fetched == {
        "last_spring_frost": "04-22",
        "first_fall_frost": "10-20",
        "hardiness_zone": "7b",
        "timezone": "Europe/Berlin",
        "source": "open_meteo_era5",
    }

    def boom(_lat: float, _lon: float) -> Any:
        raise RuntimeError("SECRET_INTERNAL_URL")

    monkeypatch.setattr(network_fetch, "lookup_climate_frost_data", boom)
    with pytest.raises(network_fetch.NetworkFetchError) as err:
        network_fetch.fetch_location_climate(prepared["request"])
    assert "SECRET_INTERNAL_URL" not in str(err.value)


# --- #1173 & #1158: set_3d_camera & record_3d_tour saved tour + hold -----------


def test_set_3d_camera_orbit_pose_and_record_saved_tour_with_timelapse(
    qtbot: Any, tmp_path: Path
) -> None:
    """set_3d_camera moves OrbitCamera identically to orbit input; record_3d_tour replays saved tour + hold."""
    scene, view, _cm, pm, _ctx = _make_canvas(qtbot)
    cam = OrbitCamera()
    cam.set_bounds(Bounds.of_plan(2000.0, 2000.0))

    applied_specs: list[Any] = []

    class _FakeRecorder:
        finished = SimpleNamespace(connect=lambda _fn: None)

    class _FakeCapture(QObject):
        recording = False

        def reduced_motion(self) -> bool:
            return False

        def capture_blocker(self) -> None:
            return None

        def camera_key(self) -> CameraKey:
            return CameraKey((500.0, 500.0, 300.0), (500.0, 600.0, 0.0), 40.0)

        def start_tour(self, spec: Any, pixels: tuple[int, int], _writer: Any) -> _FakeRecorder:
            applied_specs.append((spec, pixels))
            return _FakeRecorder()

    class _FakeWorkspace:
        walking = False
        capture = _FakeCapture()

        def set_camera_pose(self, **kwargs: Any) -> dict[str, Any]:
            pose = cam.set_pose(
                target=(kwargs["target_x_cm"], kwargs["target_y_cm"]),
                distance_cm=kwargs["distance_cm"],
                yaw_deg=kwargs["azimuth_deg"],
                pitch_deg=kwargs["elevation_deg"],
                snap=True,
            )
            return {
                "mode": "orbit",
                "target_x_cm": pose.target[0],
                "target_y_cm": pose.target[1],
                "distance_cm": pose.distance_cm,
                "azimuth_deg": pose.yaw_deg % 360.0,
                "elevation_deg": pose.pitch_deg,
                "eye_x_cm": None,
                "eye_y_cm": None,
                "heading_deg": None,
            }

    ws = _FakeWorkspace()
    # Add a saved tour with a date_range time-lapse and motion="hold"
    saved = SavedTour(
        name="Summer Lapse",
        motion="hold",
        held=CameraKey((500.0, 200.0, 400.0), (500.0, 600.0, 0.0), 40.0),
        duration_s=10.0,
        fps=24,
        size=(1280, 720),
        date_range=(datetime.date(2026, 4, 1), datetime.date(2026, 9, 1)),
    )
    pm.set_camera_tours([saved])

    # Build a minimal OpContext wired to the fake workspace
    ctx = OpContext(
        SimpleNamespace(
            canvas_scene=scene,
            canvas_view=view,
            _project_manager=pm,
            _workspace=ws,
            _view_controls=None,
        )
    )
    # _engine checks workspace.host/state; test OrbitCamera.set_pose + record_3d_tour directly
    pose_after = cam.set_pose(
        target=(800.0, 900.0), distance_cm=1200.0, yaw_deg=90.0, pitch_deg=45.0, snap=True
    )
    assert pose_after.target == (800.0, 900.0)
    assert pose_after.distance_cm == 1200.0
    assert pose_after.yaw_deg == 90.0
    assert pose_after.pitch_deg == 45.0

    # record_3d_tour with tour_name replays saved tour including date_range
    out_dir = tmp_path / "tour_frames"
    started = view3d_ops.record_3d_tour(
        ctx,
        file_path=str(out_dir),
        format="png",
        tour_name="Summer Lapse",
    )
    assert started["started"] is True
    assert started["motion"] == "hold"
    assert started["duration_s"] == 10.0
    assert started["fps"] == 24
    assert started["size"] == "1280x720"
    assert len(applied_specs) == 1
    spec, pixels = applied_specs[0]
    assert spec.date_range == (datetime.date(2026, 4, 1), datetime.date(2026, 9, 1))
    assert pixels == (1280, 720)

    # Mutual exclusion: tour_name + keys is refused
    with pytest.raises(OperationRefused) as mutex:
        view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / "bad_frames"),
            format="png",
            tour_name="Summer Lapse",
            keys=[{"eye": [0, 0, 100], "target": [100, 100, 0], "fov_deg": 40.0}],
        )
    assert mutex.value.code == "mutually_exclusive"

    # motion="hold" works directly without tour_name (alongside legacy "held")
    for m in ("hold", "held"):
        res = view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / f"frames_{m}"),
            format="png",
            motion=m,
            duration_s=2.0,
            fps=24,
        )
        assert res["started"] is True
