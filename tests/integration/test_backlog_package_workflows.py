"""End-to-end integration tests for the 10-issue backlog package (#1179, #1171, #1172, #1173, #1158)."""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QDate, QObject, QPointF, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QFileDialog

from open_garden_planner.core.camera_tours import CameraKey, SavedTour
from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_renderer import PlantCategory
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.scene3d.camera import Bounds, OrbitCamera
from open_garden_planner.core.scene3d.walk import WalkState
from open_garden_planner.core.tools import ToolType
from open_garden_planner.core.tools.polygon_tool import PolygonTool
from open_garden_planner.services import network_fetch, pdf_report_service
from open_garden_planner.services.climate_service import FrostData
from open_garden_planner.services.shopping_list_service import ShoppingListService
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    ConstructionCircleItem,
    PolygonItem,
    PolylineItem,
)
from open_garden_planner.ui.dialogs.shopping_list_dialog import ShoppingListDialog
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
from open_garden_planner.ui.view3d.tour_dialog import TourDialog
from open_garden_planner.ui.view3d.workspace import Workspace, WorkspaceMode


def _make_canvas(
    qtbot: Any,
) -> tuple[CanvasScene, CanvasView, CommandManager, ProjectManager, OpContext]:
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


# --- #1179 Part A: drawn house is ONE undo step & matches create_object -------


def test_drawn_house_is_one_undo_step_and_matches_create_object(qtbot: Any) -> None:
    """Drawing a HOUSE with PolygonTool pushes 1 undo step and matches create_object(HOUSE)."""
    scene, view, cm, _pm, ctx = _make_canvas(qtbot)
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
    drawn_houses = [
        i for i in scene.items() if isinstance(i, PolygonItem) and i.object_type == ObjectType.HOUSE
    ]
    drawn_ridges = [
        i for i in scene.items() if isinstance(i, PolylineItem) and i.object_type == ObjectType.ROOF_RIDGE
    ]
    assert len(drawn_houses) == 1 and len(drawn_ridges) == 1
    drawn_house = drawn_houses[0]
    drawn_ridge = drawn_ridges[0]
    assert drawn_house.metadata.get("ridge_item_id") == str(drawn_ridge.item_id)
    snap_drawn = _pm.snapshot_dict(scene)
    drawn_dict = next(o for o in snap_drawn["objects"] if o["item_id"] == str(drawn_house.item_id))

    # Undo and redo must remove and restore BOTH house and linked ridge atomically
    cm.undo()
    assert cm.undo_depth == before_depth
    assert not [i for i in scene.items() if isinstance(i, (PolygonItem, PolylineItem))]

    cm.redo()
    assert cm.undo_depth == before_depth + 1
    assert len([i for i in scene.items() if isinstance(i, PolygonItem)]) == 1
    assert len([i for i in scene.items() if isinstance(i, PolylineItem)]) == 1

    # Compare serialised output against create_object(HOUSE) with the same vertices
    created = object_ops.create_object(
        ctx,
        object_type="HOUSE",
        x=None,
        y=None,
        width=None,
        height=None,
        radius=None,
        name="",
        species="",
        points=[[200.0, 200.0], [600.0, 200.0], [600.0, 500.0], [200.0, 500.0]],
    )
    snap_both = _pm.snapshot_dict(scene)
    op_dict = next(o for o in snap_both["objects"] if o["item_id"] == created["item_id"])
    assert drawn_dict["object_type"] == op_dict["object_type"] == "HOUSE"
    assert drawn_dict["points"] == op_dict["points"]
    assert bool(drawn_dict.get("metadata", {}).get("ridge_item_id"))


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


# --- #1171 Part A: scale_polygon equivalence, constraints & refusals -----------


def test_scale_polygon_matches_gui_resize_and_refuses_invalid_inputs(qtbot: Any) -> None:
    """scale_polygon matches PolygonItem._apply_resize, solves constraints, and refuses bad inputs."""
    scene, _view, cm, _pm, ctx = _make_canvas(qtbot)
    verts = [QPointF(0, 0), QPointF(200, 0), QPointF(200, 100), QPointF(0, 100)]
    poly_gui = PolygonItem(
        verts, object_type=ObjectType.GENERIC_POLYGON, layer_id=scene.active_layer.id
    )
    poly_gui.setPos(300, 300)
    poly_op = PolygonItem(
        verts, object_type=ObjectType.GENERIC_POLYGON, layer_id=scene.active_layer.id
    )
    poly_op.setPos(300, 300)
    circle = CircleItem(800, 800, 50, object_type=ObjectType.GENERIC_CIRCLE, layer_id=scene.active_layer.id)
    scene.addItem(poly_gui)
    scene.addItem(poly_op)
    scene.addItem(circle)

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
    assert (poly_op.pos().x(), poly_op.pos().y()) == pytest.approx(
        (poly_gui.pos().x(), poly_gui.pos().y())
    )

    cm.undo()
    assert cm.undo_depth == before_depth
    assert poly_op.polygon().boundingRect().width() == pytest.approx(200.0)
    assert poly_op.polygon().boundingRect().height() == pytest.approx(100.0)

    # Refusal cases: non-polygon, missing dims, out-of-range, unchanged, locked layer
    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(ctx, item_id=str(circle.item_id), new_width_cm=120.0)
    assert err.value.code == "not_a_polygon"

    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(ctx, item_id=str(poly_op.item_id))
    assert err.value.code == "missing_dimension"

    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(ctx, item_id=str(poly_op.item_id), new_width_cm=-10.0)
    assert err.value.code == "invalid_dimension"

    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(
            ctx, item_id=str(poly_op.item_id), new_width_cm=200.0, new_height_cm=100.0
        )
    assert err.value.code == "unchanged"

    scene.active_layer.locked = True
    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(ctx, item_id=str(poly_op.item_id), new_width_cm=250.0)
    assert err.value.code == "locked_layer"
    scene.active_layer.locked = False

    # Blocking DISTANCE constraint refuses scale_polygon (same rule as GUI resize handle)
    constraint_ops.add_constraint(
        ctx,
        constraint_type="DISTANCE",
        a_item_id=str(poly_op.item_id),
        a_anchor_type=AnchorType.CORNER.name,
        a_anchor_index=1,
        b_item_id=str(circle.item_id),
        b_anchor_type=AnchorType.CENTER.name,
        b_anchor_index=0,
        value=100.0,
    )
    with pytest.raises(OperationRefused) as err:
        geometry_ops.scale_polygon(
            ctx,
            item_id=str(poly_op.item_id),
            new_width_cm=280.0,
            anchor="top_left",
        )
    assert err.value.code == "blocked_by_constraint"


# --- #1171 Part B: TANGENT constraint via add_constraint -----------------------


def test_add_tangent_constraint_supports_circle_and_construction_circle_and_refuses_invalid(
    qtbot: Any,
) -> None:
    """add_constraint(TANGENT) works on CircleItem and ConstructionCircleItem, undoes in 1 step, and refuses non-edges."""
    scene, _view, cm, _pm, ctx = _make_canvas(qtbot)
    circle = CircleItem(
        400, 400, 100, object_type=ObjectType.GENERIC_CIRCLE, layer_id=scene.active_layer.id
    )
    ccircle = ConstructionCircleItem(700.0, 400.0, 80.0)
    line = PolylineItem(
        [QPointF(200, 500), QPointF(400, 500)],
        object_type=ObjectType.FENCE,
        layer_id=scene.active_layer.id,
    )
    quad = PolygonItem(
        [QPointF(100, 100), QPointF(300, 100), QPointF(300, 300), QPointF(100, 300)],
        object_type=ObjectType.GENERIC_POLYGON,
        layer_id=scene.active_layer.id,
    )
    scene.addItem(circle)
    scene.addItem(ccircle)
    scene.addItem(line)
    scene.addItem(quad)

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

    cm.undo()
    assert cm.undo_depth == before_depth
    assert not scene.constraint_graph.constraints

    # ConstructionCircleItem target is also supported
    cc_res = constraint_ops.add_constraint(
        ctx,
        constraint_type="TANGENT",
        a_item_id=str(line.item_id),
        a_anchor_type=AnchorType.ENDPOINT.name,
        a_anchor_index=1,
        b_item_id=str(ccircle.item_id),
        b_anchor_type=AnchorType.CENTER.name,
        b_anchor_index=0,
        c_item_id=str(line.item_id),
        c_anchor_type=AnchorType.ENDPOINT.name,
        c_anchor_index=0,
    )
    assert cc_res["constraint_type"] == "TANGENT"
    cm.undo()

    # Non-adjacent polygon diagonal (0 -> 2) must be refused
    with pytest.raises(OperationRefused) as err:
        constraint_ops.add_constraint(
            ctx,
            constraint_type="TANGENT",
            a_item_id=str(quad.item_id),
            a_anchor_type=AnchorType.CORNER.name,
            a_anchor_index=0,
            b_item_id=str(circle.item_id),
            b_anchor_type=AnchorType.CENTER.name,
            b_anchor_index=0,
            c_item_id=str(quad.item_id),
            c_anchor_type=AnchorType.CORNER.name,
            c_anchor_index=2,
        )
    assert err.value.code == "not_an_edge"

    # Non-circle/arc b_item must be refused
    with pytest.raises(OperationRefused) as err:
        constraint_ops.add_constraint(
            ctx,
            constraint_type="TANGENT",
            a_item_id=str(line.item_id),
            a_anchor_type=AnchorType.ENDPOINT.name,
            a_anchor_index=0,
            b_item_id=str(quad.item_id),
            b_anchor_type=AnchorType.CENTER.name,
            b_anchor_index=0,
            c_item_id=str(line.item_id),
            c_anchor_type=AnchorType.ENDPOINT.name,
            c_anchor_index=1,
        )
    assert err.value.code == "not_a_circle"


# --- #1172: export_shopping_list_pdf + lookup_location_climate -----------------


def test_export_shopping_list_pdf_matches_dialog_and_climate_lookup(
    qtbot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ShoppingListDialog._on_export_pdf and export_shopping_list_pdf export identical non-excluded rows."""
    scene, _view, _cm, pm, ctx = _make_canvas(qtbot)
    # Seed two real plants; mark one as excluded ("Have")
    object_ops.place_plant(ctx, x=300.0, y=300.0, object_type="PERENNIAL", species="Lavender")
    object_ops.place_plant(ctx, x=500.0, y=300.0, object_type="PERENNIAL", species="Sage")
    service = ShoppingListService(scene, SoilService(pm), pm)
    all_rows = service.build()
    assert len(all_rows) >= 2
    excluded_id = all_rows[0].id
    pm.set_shopping_item_excluded(excluded_id, True)

    captured_calls: list[tuple[list[str], Path]] = []
    real_export = pdf_report_service.PdfReportService.export_shopping_list_to_pdf

    def _spy_export(items: Any, file_path: Path, **kwargs: Any) -> Any:
        captured_calls.append(([item.id for item in items], Path(file_path)))
        return real_export(items, file_path, **kwargs)

    monkeypatch.setattr(
        pdf_report_service.PdfReportService, "export_shopping_list_to_pdf", staticmethod(_spy_export)
    )

    op_pdf = tmp_path / "op_list.pdf"
    written = file_ops.export_shopping_list_pdf(ctx, file_path=str(op_pdf))
    assert Path(written["file_path"]).exists()
    assert Path(written["file_path"]).stat().st_size > 0
    assert written["format"] == "pdf"

    # Drive the real ShoppingListDialog._on_export_pdf through the same scene & project manager
    dialog_pdf = tmp_path / "dialog_list.pdf"
    dlg = ShoppingListDialog(service)
    qtbot.addWidget(dlg)
    monkeypatch.setattr(dlg, "_context", lambda: ctx)
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *_a, **_kw: (str(dialog_pdf), "PDF files (*.pdf)")),
    )
    dlg._on_export_pdf()
    assert dialog_pdf.exists() and dialog_pdf.stat().st_size > 0

    assert len(captured_calls) == 2
    op_ids, _ = captured_calls[0]
    dlg_ids, _ = captured_calls[1]
    assert op_ids == dlg_ids
    assert excluded_id not in op_ids
    assert len(op_ids) == len(all_rows) - 1

    # Invalid parent directory is refused cleanly
    with pytest.raises((OperationRefused, ValueError)):
        file_ops.export_shopping_list_pdf(
            ctx, file_path=str(tmp_path / "no_such_dir" / "list.pdf")
        )
    assert not (tmp_path / "no_such_dir" / "list.pdf").exists()

    # Climate lookup: happy path + fixed-sentence failure (no secret leakage)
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


# --- #1173 & #1158: set_3d_camera & record_3d_tour + TourDialog wiring ---------


def test_set_3d_camera_orbit_walk_reset_and_refusals(qtbot: Any) -> None:
    """set_3d_camera runs Workspace.set_camera_pose for orbit/walk, enforces refusals, and reset_3d_view restores framing."""
    scene, view, _cm, pm, _ctx = _make_canvas(qtbot)
    cam = OrbitCamera()
    bounds = Bounds.of_plan(2000.0, 2000.0)
    cam.frame(bounds, 16.0 / 9.0)
    cam.snap()
    reset_pose = cam.pose
    class _WalkHolder:
        def __init__(self) -> None:
            self.state: WalkState | None = WalkState(400.0, 500.0, 90.0, 0.0, 0.0, (400.0, 500.0))

        def place(self, st: WalkState) -> None:
            self.state = st

    walk = _WalkHolder()
    applied: list[str] = []

    class _FakeCapture(QObject):
        recording = False
        recording_file = False

        def capture_blocker(self) -> None:
            return None

    class _RealPoseWorkspace:
        mode = WorkspaceMode("3d")
        walking = False
        capture = _FakeCapture()
        controller = SimpleNamespace(plan_bounds=lambda: bounds)
        analysis = None
        _camera = cam
        _walk = walk
        _camera_timer = QTimer()
        _carried = None

        def _apply_camera(self) -> None:
            applied.append("walk" if self.walking else "orbit")

        def reset_view(self) -> None:
            self.walking = False
            self._camera.frame(bounds, 16.0 / 9.0)
            self._camera.snap()
            self._apply_camera()

    # Bind the real Workspace.set_camera_pose implementation onto the stub
    ws = _RealPoseWorkspace()
    ws.set_camera_pose = Workspace.set_camera_pose.__get__(ws, _RealPoseWorkspace)  # type: ignore[attr-defined]
    ctx = OpContext(
        SimpleNamespace(
            canvas_scene=scene,
            canvas_view=view,
            _project_manager=pm,
            _workspace=ws,
            _view_controls=None,
        )
    )

    # Orbit pose via operation pushes through Workspace.set_camera_pose -> _apply_camera
    orbit_res = view3d_ops.set_3d_camera(
        ctx,
        target_x_cm=800.0,
        target_y_cm=900.0,
        distance_cm=1200.0,
        azimuth_deg=90.0,
        elevation_deg=45.0,
    )
    assert orbit_res["mode"] == "orbit"
    assert orbit_res["target_x_cm"] == pytest.approx(800.0)
    assert orbit_res["target_y_cm"] == pytest.approx(900.0)
    assert orbit_res["distance_cm"] == pytest.approx(1200.0)
    assert orbit_res["azimuth_deg"] == pytest.approx(90.0)
    assert orbit_res["elevation_deg"] == pytest.approx(45.0)
    assert applied[-1] == "orbit"

    # Walk params refused while not walking
    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx, eye_x_cm=300.0)
    assert err.value.code == "not_walking"

    # Switch to walk mode: walk pose succeeds; orbit params refused
    ws.walking = True
    walk_res = view3d_ops.set_3d_camera(ctx, eye_x_cm=650.0, eye_y_cm=750.0, heading_deg=180.0)
    assert walk_res["mode"] == "walk"
    assert walk_res["eye_x_cm"] == pytest.approx(650.0)
    assert walk_res["eye_y_cm"] == pytest.approx(750.0)
    assert walk_res["heading_deg"] == pytest.approx(180.0)
    assert applied[-1] == "walk"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx, azimuth_deg=45.0)
    assert err.value.code == "walking"

    # reset_3d_view leaves walk mode and restores the reset orbit framing
    reset_res = view3d_ops.reset_3d_view(ctx)
    assert reset_res["walking"] is False
    assert cam.pose.target == pytest.approx(reset_pose.target)
    assert cam.pose.distance_cm == pytest.approx(reset_pose.distance_cm)

    # Input validation refusals
    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx)
    assert err.value.code == "nothing_given"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx, azimuth_deg=10.0, eye_x_cm=100.0)
    assert err.value.code == "mixed_modes"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx, distance_cm=1.0)
    assert err.value.code == "invalid_value"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.set_3d_camera(ctx, elevation_deg=95.0)
    assert err.value.code == "invalid_value"


def test_record_3d_tour_matches_tour_dialog_and_enforces_refusals(
    qtbot: Any, tmp_path: Path
) -> None:
    """TourDialog.record_video and record_3d_tour send identical specs, sizes and quality to start_tour."""
    scene, view, _cm, pm, _ctx = _make_canvas(qtbot)
    applied_calls: list[tuple[Any, tuple[int, int], Any]] = []

    class _FakeRecorder(QObject):
        def __init__(self) -> None:
            super().__init__()
            self.finished = SimpleNamespace(connect=lambda _fn: None)
            self.finishing = SimpleNamespace(connect=lambda _fn: None)
            self.progress = SimpleNamespace(connect=lambda _fn: None)
            self.paused_changed = SimpleNamespace(connect=lambda _fn: None)
            self.running = True

        def cancel(self) -> None:
            self.running = False

    class _FakeCapture(QObject):
        recording = False
        tours_connected = False
        tours_changed = SimpleNamespace(connect=lambda _fn: None)

        def reduced_motion(self) -> bool:
            return False

        def capture_blocker(self) -> None:
            return None

        def plan_date(self) -> datetime.date:
            return datetime.date(2026, 6, 15)

        def default_path(self, name: str) -> str:
            return str(tmp_path / name)

        def camera_key(self) -> CameraKey:
            return CameraKey((500.0, 200.0, 400.0), (500.0, 600.0, 0.0), 40.0)

        def orbit_pose(self) -> Any:
            return SimpleNamespace(
                distance_cm=1000.0, pitch_deg=35.0, yaw_deg=0.0, target=(500.0, 500.0)
            )

        def orbit_start(self) -> Any:
            return (self.orbit_pose(), 16.0 / 9.0)

        def saved_tours(self) -> list[SavedTour]:
            return list(pm.camera_tours)

        def start_tour(self, spec: Any, pixels: tuple[int, int], writer: Any) -> _FakeRecorder:
            applied_calls.append((spec, pixels, writer))
            return _FakeRecorder()

    capture = _FakeCapture()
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
    ctx = OpContext(
        SimpleNamespace(
            canvas_scene=scene,
            canvas_view=view,
            _project_manager=pm,
            _workspace=SimpleNamespace(capture=capture),
            _view_controls=None,
        )
    )

    # 1. record_3d_tour with time_lapse_start/end + quality="best"
    op_mp4 = tmp_path / "op_lapse.mp4"
    started = view3d_ops.record_3d_tour(
        ctx,
        file_path=str(op_mp4),
        format="mp4",
        motion="hold",
        duration_s=10.0,
        fps=24,
        size="1280x720",
        quality="best",
        time_lapse_start="2026-04-01",
        time_lapse_end="2026-09-01",
    )
    assert started["started"] is True
    assert started["motion"] == "hold"
    assert started["duration_s"] == 10.0
    assert started["fps"] == 24

    # 2. Drive TourDialog.record_video with the exact same settings
    dlg = TourDialog(capture)
    qtbot.addWidget(dlg)
    dlg.motion_combo.setCurrentIndex(dlg.motion_combo.findData("hold"))
    dlg.time_combo.setCurrentIndex(dlg.time_combo.findData("year"))
    dlg.date_from.setDate(QDate(2026, 4, 1))
    dlg.date_to.setDate(QDate(2026, 9, 1))
    dlg.duration_spin.setValue(10)
    dlg.fps_combo.setCurrentIndex(dlg.fps_combo.findData(24))
    dlg.size_combo.setCurrentIndex(0)  # 1280x720
    dlg.quality_combo.setCurrentIndex(dlg.quality_combo.findData("best"))
    dlg.record_video(tmp_path / "dlg_lapse.mp4")

    assert len(applied_calls) == 2
    op_spec, op_pixels, op_writer = applied_calls[0]
    dlg_spec, dlg_pixels, dlg_writer = applied_calls[1]
    assert op_pixels == dlg_pixels == (1280, 720)
    assert op_spec.date_range == dlg_spec.date_range == (
        datetime.date(2026, 4, 1),
        datetime.date(2026, 9, 1),
    )
    assert op_spec.duration_s == dlg_spec.duration_s == 10.0
    assert op_spec.fps == dlg_spec.fps == 24
    assert op_writer.quality == dlg_writer.quality == "best"

    # 3. Saved tour replay by tour_name
    replayed = view3d_ops.record_3d_tour(
        ctx, file_path=str(tmp_path / "saved_frames"), format="png", tour_name="Summer Lapse"
    )
    assert replayed["motion"] == "hold"
    assert applied_calls[-1][0].date_range == (
        datetime.date(2026, 4, 1),
        datetime.date(2026, 9, 1),
    )

    # 4. Refusals: unknown tour_name, tour_name + keys, tour_name + time_lapse, reversed range, bad quality
    with pytest.raises(OperationRefused) as err:
        view3d_ops.record_3d_tour(
            ctx, file_path=str(tmp_path / "r1"), format="png", tour_name="No Such Tour"
        )
    assert err.value.code == "unknown_tour"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / "r2"),
            format="png",
            tour_name="Summer Lapse",
            keys=[{"eye": [0, 0, 100], "target": [100, 100, 0], "fov_deg": 40.0}],
        )
    assert err.value.code == "mutually_exclusive"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / "r3"),
            format="png",
            tour_name="Summer Lapse",
            time_lapse_start="2026-04-01",
            time_lapse_end="2026-09-01",
        )
    assert err.value.code == "mutually_exclusive"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / "r4"),
            format="png",
            motion="hold",
            time_lapse_start="2026-09-01",
            time_lapse_end="2026-04-01",
        )
    assert err.value.code == "bad_time_lapse"

    with pytest.raises(OperationRefused) as err:
        view3d_ops.record_3d_tour(
            ctx,
            file_path=str(tmp_path / "r5.mp4"),
            format="mp4",
            motion="hold",
            quality="ultra",
        )
    assert err.value.code == "bad_quality"
