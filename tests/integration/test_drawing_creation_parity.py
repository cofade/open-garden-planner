"""Drawing tools and ``create_object`` build the same object (#1258, part of #826).

The drawing tools build their QGraphicsItem directly and hand it to
``CanvasView.add_item``; the agent's ``create_object`` builds it from a spec through
the file loader's own factory. Two construction paths for one object type is the
repo's recurring drift risk, so this file pins what #1258's acceptance asks for and
what can be checked today:

* per shape kind, a drawn object and a ``create_object`` call give the same object
  type, the same stored geometry and the same serialised record; and
* each is exactly ONE undo step, and one undo removes exactly what that step added.

The named regression of #1258 - a HOUSE drawn in the GUI used to be TWO undo steps -
is pinned by
``tests/integration/test_backlog_package_workflows.py::test_drawn_house_is_one_undo_step_and_matches_create_object``
(#1179). This file extends the same proof to the rectangle, ellipse and circle tools
and to the plain (non-plant) object types, which is where a quiet divergence would
otherwise survive.

The drawing tools now commit through ``create_object`` (#1258): the live preview stays
local to the tool, and the finished shape is built by the same operation the agent's tool
runs. This file still pins the result the routing must preserve - one object, one undo
step, identical stored geometry - and adds the locked-layer refusal the old handover
lacked. The audit row records the handover as routed (#1258).
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.sim_clock import SimClock
from open_garden_planner.core.tools.circle_tool import CircleTool
from open_garden_planner.core.tools.ellipse_tool import EllipseTool
from open_garden_planner.core.tools.polygon_tool import PolygonTool
from open_garden_planner.core.tools.polyline_tool import PolylineTool
from open_garden_planner.core.tools.rectangle_tool import RectangleTool
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import objects as object_ops
from open_garden_planner.ui.operations.context import OpContext


def _canvas(
    qtbot: Any,
) -> tuple[CanvasScene, CanvasView, CommandManager, OpContext, ProjectManager]:
    scene = CanvasScene(2000, 2000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    # The two paths must be compared on the same coordinates: the tools snap their
    # press/release points to the grid, `create_object` takes the values it is given.
    view.set_snap_enabled(False)
    manager = view.command_manager
    project = ProjectManager()
    host = SimpleNamespace(
        canvas_scene=scene,
        canvas_view=view,
        _project_manager=project,
        _soil_service=SoilService(project),
        _sim_clock=SimClock(),
    )
    ctx = OpContext(host)
    view.op_context = ctx
    return scene, view, manager, ctx, project


def _mouse(kind: QMouseEvent.Type) -> QMouseEvent:
    return QMouseEvent(
        kind,
        QPointF(0, 0),
        QPointF(0, 0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _drag(tool: Any, start: QPointF, end: QPointF) -> None:
    """A press-drag-release gesture (the rectangle and ellipse tools)."""
    tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), start)
    tool.mouse_move(_mouse(QMouseEvent.Type.MouseMove), end)
    tool.mouse_release(_mouse(QMouseEvent.Type.MouseButtonRelease), end)


def _two_clicks(tool: Any, start: QPointF, end: QPointF) -> None:
    """Two presses (the circle tool: centre, then rim)."""
    tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), start)
    tool.mouse_move(_mouse(QMouseEvent.Type.MouseMove), end)
    tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), end)


#: create_object has no defaults on its extent parameters: the caller states all of
#: them, and the shape's own form keeps the ones that apply.
_NO_EXTENT: dict[str, Any] = {
    "x": None,
    "y": None,
    "width": None,
    "height": None,
    "radius": None,
}


def _snapshot(project: ProjectManager, scene: CanvasScene, item: Any) -> dict[str, Any]:
    """The item's serialised record, minus the two facts that must differ.

    ``item_id`` is the object's identity. ``stack_order`` is WHEN it was added (the
    drawn one first, the created one second) - a real difference between the two
    records, and not one this test is about: it compares construction, not stacking.
    """
    record = next(
        row
        for row in project.snapshot_dict(scene)["objects"]
        if row["item_id"] == str(item.item_id)
    )
    return {
        key: value
        for key, value in record.items()
        if key not in ("item_id", "stack_order")
    }


class _Case:
    def __init__(
        self,
        *,
        object_type: ObjectType,
        tool: type,
        drive: Callable[[Any, QPointF, QPointF], None],
        start: QPointF,
        end: QPointF,
        created: dict[str, Any],
    ) -> None:
        self.object_type = object_type
        self.tool = tool
        self.drive = drive
        self.start = start
        self.end = end
        self.created = created


#: shape -> the gesture, and the same object asked for through create_object.
CASES = {
    "rectangle": _Case(
        object_type=ObjectType.GENERIC_RECTANGLE,
        tool=RectangleTool,
        drive=_drag,
        start=QPointF(200.0, 200.0),
        end=QPointF(600.0, 500.0),
        created={"x": 400.0, "y": 350.0, "width": 400.0, "height": 300.0},
    ),
    "ellipse": _Case(
        object_type=ObjectType.GENERIC_ELLIPSE,
        tool=EllipseTool,
        drive=_drag,
        start=QPointF(300.0, 300.0),
        end=QPointF(700.0, 560.0),
        created={"x": 500.0, "y": 430.0, "width": 400.0, "height": 260.0},
    ),
    "circle": _Case(
        object_type=ObjectType.GENERIC_CIRCLE,
        tool=CircleTool,
        drive=_two_clicks,
        start=QPointF(900.0, 900.0),
        end=QPointF(975.0, 900.0),
        created={"x": 900.0, "y": 900.0, "radius": 75.0},
    ),
}


@pytest.mark.parametrize("shape", sorted(CASES))
def test_a_drawn_shape_matches_create_object(shape: str, qtbot: Any) -> None:
    case = CASES[shape]
    scene, view, manager, ctx, project = _canvas(qtbot)
    tool = case.tool(view, case.object_type)

    depth = manager.undo_depth
    case.drive(tool, case.start, case.end)
    assert manager.undo_depth == depth + 1, "a drawn shape is exactly one undo step"

    drawn = [
        item
        for item in scene.items()
        if getattr(item, "object_type", None) == case.object_type
    ]
    assert len(drawn) == 1, f"the {shape} tool created {len(drawn)} objects"
    drawn_record = _snapshot(project, scene, drawn[0])

    result = object_ops.create_object(
        ctx,
        object_type=case.object_type.name,
        **{**_NO_EXTENT, **case.created},
        name=None,
        species=None,
    )
    created = scene.find_item_by_id(UUID(result["item_id"]))
    assert created is not None
    assert manager.undo_depth == depth + 2, "create_object is exactly one undo step"

    assert type(created) is type(drawn[0]), (
        f"{shape}: the tool built a {type(drawn[0]).__name__} and create_object a "
        f"{type(created).__name__}"
    )
    assert _snapshot(project, scene, created) == drawn_record, (
        f"{shape}: the two construction paths serialise differently"
    )

    # Each step removes only its own object: the created one sits on top of the drawn one.
    manager.undo()
    assert created.scene() is None, "create_object's own undo did not remove the item"
    assert scene.find_item_by_id(UUID(result["item_id"])) is None
    assert drawn[0].scene() is scene
    manager.undo()
    assert drawn[0].scene() is None
    assert manager.undo_depth == depth


@pytest.mark.parametrize("shape", ["rectangle", "ellipse", "circle"])
def test_a_drawing_tool_on_a_locked_layer_goes_through_create_object(
    shape: str, qtbot: Any
) -> None:
    """#1258: the routed tools refuse a locked layer like create_object, with no step."""
    case = CASES[shape]
    scene, view, manager, _ctx, _project = _canvas(qtbot)
    tool = case.tool(view, case.object_type)
    scene.active_layer.locked = True
    said: list[str] = []
    view.status_message.connect(said.append)
    depth = manager.undo_depth
    case.drive(tool, case.start, case.end)
    assert manager.undo_depth == depth
    assert not [
        item for item in scene.items()
        if getattr(item, "object_type", None) == case.object_type
    ]
    assert said and "locked" in said[-1].lower()


def test_the_polygon_tool_commits_through_create_object(qtbot: Any) -> None:
    """#1258: the polygon tool (house ridge included) now commits via the operation."""
    scene, view, manager, _ctx, _project = _canvas(qtbot)
    tool = PolygonTool(view, ObjectType.HOUSE)
    depth = manager.undo_depth
    for point in (QPointF(200, 200), QPointF(600, 200), QPointF(600, 500), QPointF(200, 500)):
        tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), point)
    tool._close_polygon()
    assert manager.undo_depth == depth + 1
    houses = [i for i in scene.items() if getattr(i, "object_type", None) == ObjectType.HOUSE]
    ridges = [i for i in scene.items() if getattr(i, "object_type", None) == ObjectType.ROOF_RIDGE]
    assert len(houses) == 1 and len(ridges) == 1
    assert houses[0].metadata.get("ridge_item_id") == str(ridges[0].item_id)


_SHAPE_TOOL_CLASSES = (RectangleTool, CircleTool, EllipseTool, PolygonTool, PolylineTool)


def _drive_registered_tool(tool: Any) -> None:
    """One valid gesture for each shape tool kind registered in CanvasView._setup_tools."""
    if isinstance(tool, (RectangleTool, EllipseTool)):
        _drag(tool, QPointF(300.0, 300.0), QPointF(500.0, 450.0))
    elif isinstance(tool, CircleTool):
        _two_clicks(tool, QPointF(400.0, 400.0), QPointF(460.0, 400.0))
    elif isinstance(tool, PolygonTool):
        for point in (
            QPointF(300.0, 300.0),
            QPointF(600.0, 300.0),
            QPointF(600.0, 520.0),
            QPointF(300.0, 520.0),
        ):
            tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), point)
        tool._close_polygon()
    elif isinstance(tool, PolylineTool):
        tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), QPointF(300.0, 300.0))
        tool.mouse_press(_mouse(QMouseEvent.Type.MouseButtonPress), QPointF(700.0, 500.0))
        tool._finish_polyline()


def test_every_registered_shape_tool_draws_its_object_through_create_object(
    qtbot: Any,
) -> None:
    """#1258 review P0: every (tool, object_type) pair CanvasView registers works.

    The Garden Bed PolygonTool was silently broken because its GARDEN_BED polygon
    form was refused by creates.build_create_dict; a single HOUSE polygon test could
    not see it. Driving every registered shape tool catches that class of breakage,
    and each draw is exactly one undo step that one undo removes completely.
    """
    scene, view, manager, _ctx, _project = _canvas(qtbot)
    shape_tools = [
        tool
        for tool in view.tool_manager._tools.values()
        if isinstance(tool, _SHAPE_TOOL_CLASSES)
    ]
    unhandled = [
        (type(tool).__name__, getattr(tool, "_object_type", None))
        for tool in view.tool_manager._tools.values()
        if getattr(tool, "_object_type", None) is not None and tool not in shape_tools
    ]
    assert unhandled == [], f"a registered object tool kind is not driven by this test: {unhandled}"
    assert len(shape_tools) >= 40, f"only {len(shape_tools)} registered shape tools found"

    for tool in shape_tools:
        object_type = tool._object_type
        before = len(
            [i for i in scene.items() if getattr(i, "object_type", None) == object_type]
        )
        depth = manager.undo_depth
        _drive_registered_tool(tool)
        assert manager.undo_depth == depth + 1, (
            f"{type(tool).__name__}({object_type.name}) did not make exactly one undo step"
        )
        after = [
            i for i in scene.items() if getattr(i, "object_type", None) == object_type
        ]
        assert len(after) == before + 1, (
            f"{type(tool).__name__}({object_type.name}) created {len(after) - before} objects"
        )
        manager.undo()
        assert manager.undo_depth == depth
        assert not [
            i for i in scene.items() if getattr(i, "object_type", None) == object_type
        ], f"one undo did not remove the {object_type.name} drawn by {type(tool).__name__}"


def test_a_shape_that_cannot_be_built_reports_instead_of_dropping_silently(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1258 review P1: a ValueError from create_object is shown, not swallowed."""
    scene, view, manager, _ctx, _project = _canvas(qtbot)
    tool = RectangleTool(view, ObjectType.GENERIC_RECTANGLE)

    def _refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("probe: the shape is outside the plan's sanity bounds")

    monkeypatch.setattr(object_ops, "create_object", _refuse)
    said: list[str] = []
    view.status_message.connect(said.append)
    depth = manager.undo_depth
    _drag(tool, QPointF(300.0, 300.0), QPointF(500.0, 450.0))
    assert manager.undo_depth == depth
    assert not [
        i for i in scene.items() if getattr(i, "object_type", None) == ObjectType.GENERIC_RECTANGLE
    ]
    assert said and "could not draw the shape" in said[-1].lower()
