"""End-to-end test of the read-only site-measurement and height tools (real MCP).

Builds a small plan in a real scene (a driveway, a house and an open boundary wall),
serves it through the real Agent API server and calls every new tool over streamable
HTTP. Expected values are hand-computed from the geometry built here (see the
comments) or taken from ``core.object_height`` directly, so the tools are pinned to
the geometry and to the ladder the 3D view reads.
"""

from __future__ import annotations

import math
import threading
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core import object_height as oh
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import PolylineItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_server import _drive, _providers


def _call(server: Any, qtbot: Any, body: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    threading.Thread(target=_drive, args=(server, body, result), name="mcp-test-client").start()
    qtbot.waitUntil(lambda: result.get("done", False), timeout=20000)
    assert result.get("error") is None, result.get("error")
    return result


def test_site_measure_tools_over_the_real_transport(canvas: Any, qtbot: Any) -> None:
    scene = canvas.scene()
    layer = scene.layers[0].id
    # Driveway: an axis-aligned 1186 x 1587 cm rectangle (x 1237..2423, y 84..1671).
    scene.addItem(RectangleItem(1237, 84, 1186, 1587, ObjectType.DRIVEWAY, "Driveway", layer_id=layer))
    # House: x 306..3315, y 919..3426 (west face x=306, NW corner (306, 3426)).
    scene.addItem(RectangleItem(306, 919, 3009, 2507, ObjectType.HOUSE, "House", layer_id=layer))
    # Boundary wall: an open 4-point line, legs 4699 + 3799 + 4699.
    scene.addItem(PolylineItem(
        [QPointF(52, 9), QPointF(52, 4708), QPointF(3851, 4708), QPointF(3851, 9)],
        ObjectType.WALL, "Boundary wall", layer_id=layer))
    providers = _providers(scene)

    snapshot = providers.call("snapshot")
    assert snapshot["agent_meta"]["is_dirty"] is False
    driveway = next(o for o in snapshot["objects"] if o.get("object_type") == "DRIVEWAY")
    house = next(o for o in snapshot["objects"] if o.get("object_type") == "HOUSE")
    wall = next(o for o in snapshot["objects"] if o.get("object_type") == "WALL")
    assert not any(o.get("rotation_angle") for o in (driveway, house, wall))

    server, _ = start_server(providers)
    out: dict[str, Any] = {}

    async def body(session: Any) -> None:
        class _Reply:
            def __init__(self, res: Any) -> None:
                self.raw = res
                sc = res.structuredContent
                self.structuredContent = sc["result"] if sc and set(sc) == {"result"} else sc
                self.isError = res.isError
                self.content = res.content

        async def call(name: str, args: dict[str, Any]) -> Any:
            return _Reply(await session.call_tool(name, args))

        out["tools"] = [t.name for t in (await session.list_tools()).tools]
        out["area"] = (await call("measure_area", {"item_id": driveway["item_id"]})).structuredContent
        out["length"] = (await call("measure_length", {"item_id": wall["item_id"]})).structuredContent
        out["clear"] = (await call(
            "measure_clearance", {"id_a": house["item_id"], "id_b": wall["item_id"]})).structuredContent
        out["clear_alias"] = (await call(
            "measure_clearance", {"id_a": house["item_id"], "id_b": "boundary"})).structuredContent
        out["points"] = (await call("measure_points", {
            "a": {"x_cm": 1237.0, "y_cm": 84.0}, "b": {"x_cm": 2423.0, "y_cm": 1671.0}})).structuredContent
        out["to_obj"] = (await call("measure_to_object", {
            "point": {"x_cm": 0.0, "y_cm": 3426.0}, "item_id": house["item_id"]})).structuredContent
        out["path"] = (await call("measure_path", {"points": [
            {"x_cm": 0.0, "y_cm": 0.0}, {"x_cm": 300.0, "y_cm": 0.0}, {"x_cm": 300.0, "y_cm": 400.0}],
            "closed": True})).structuredContent
        out["extents"] = (await call("site_extents", {})).structuredContent
        out["h_house"] = (await call("get_object_height", {"item_id": house["item_id"]})).structuredContent
        out["rows"] = (await call("list_object_heights", {"limit": 3})).structuredContent
        out["bad_nan"] = await call("measure_points", {
            "a": {"x_cm": 0.0, "y_cm": 0.0}, "b": {"x_cm": 1e12, "y_cm": 0.0}})
        out["bad_geo"] = await call("measure_points", {
            "a": {"lat": 33.0, "lon": -111.0}, "b": {"x_cm": 0.0, "y_cm": 0.0}})
        out["unknown"] = (await call("measure_clearance", {"id_a": "nope", "id_b": "boundary"})).structuredContent
        out["unknown_point"] = await call("measure_points", {
            "a": "nope", "b": {"x_cm": 0.0, "y_cm": 0.0}})

    try:
        result = _call(server, qtbot, body)
        assert result.get("error") is None
    finally:
        server.stop()

    for name in ("measure_area", "measure_length", "measure_clearance", "measure_points",
                 "measure_path", "measure_to_object", "site_extents", "get_object_height",
                 "list_object_heights"):
        assert name in out["tools"], name

    # Driveway: axis-aligned 1186 x 1587 cm rectangle (x 1237..2423, y 84..1671).
    assert out["area"]["area_cm2"] == pytest.approx(1186 * 1587)  # 1 882 182
    assert out["area"]["perimeter_cm"] == pytest.approx(2 * (1186 + 1587))
    # Boundary wall: open 4-point line, legs 4699 + 3799 + 4699.
    assert out["length"]["length_cm"] == pytest.approx(4699 + 3799 + 4699)
    assert out["length"]["vertex_count"] == 4 and out["length"]["closed"] is False
    # House west face x=306 against the wall's west run x=52: 254 cm, the smallest gap
    # (east 3851-3315=536, north 4708-3426=1282, south 919-9=910).
    assert out["clear"]["distance_cm"] == pytest.approx(254.0)
    assert out["clear"]["relation"] == "disjoint" and out["clear"]["overlaps"] is False
    assert out["clear"]["point_b"]["x_cm"] == pytest.approx(52.0)
    assert out["clear"]["point_a"]["x_cm"] == pytest.approx(306.0)
    assert out["clear_alias"]["distance_cm"] == pytest.approx(254.0)
    # Driveway SW corner to NE corner: sqrt(1186^2 + 1587^2).
    assert out["points"]["distance_cm"] == pytest.approx(math.hypot(1186, 1587))
    assert out["points"]["dx_cm"] == pytest.approx(1186.0) and out["points"]["dy_cm"] == pytest.approx(1587.0)
    assert out["points"]["compass_bearing_deg"] == pytest.approx(math.degrees(math.atan2(1186, 1587)))
    # (0, 3426) is 306 cm west of the house's NW corner (306, 3426).
    assert out["to_obj"]["distance_cm"] == pytest.approx(306.0) and out["to_obj"]["inside"] is False
    assert out["path"]["leg_lengths_cm"] == pytest.approx([300.0, 400.0, 500.0])
    # Boundary: 3799 x 4699 rectangle once the open line is closed.
    ext = out["extents"]
    assert ext["boundary"]["area_cm2"] == pytest.approx(3799 * 4699)
    assert ext["boundary"]["closed_implicitly"] is True
    assert ext["min_x_cm"] == pytest.approx(52.0) and ext["min_y_cm"] == pytest.approx(9.0)
    assert sum(ext["layer_counts"].values()) == ext["object_count"] == 3
    assert ext["tallest"]["item_id"] == house["item_id"]
    # Heights equal what core.object_height computes from the loaded metadata.
    plan_date = None
    iso = snapshot["agent_meta"].get("as_of_date")
    if iso:
        from datetime import date

        plan_date = date.fromisoformat(iso)
    for key, obj in (("h_house", house),):
        expected, source = oh.resolve_height(obj["object_type"], obj.get("metadata"), plan_date)
        assert out[key]["height_cm"] == expected and out[key]["source"] == source
    assert out["h_house"]["height_cm"] == 450.0 and out["h_house"]["source"] == "default"
    assert [r["height_cm"] for r in out["rows"]] == sorted(
        (r["height_cm"] for r in out["rows"]), reverse=True)
    # Untrusted input is an MCP tool error, not a crash; unknown ids are null.
    assert out["bad_nan"].isError and "beyond" in out["bad_nan"].content[0].text
    assert out["bad_geo"].isError
    bad_geo_text = out["bad_geo"].content[0].text
    assert "not supported yet" in bad_geo_text and "x_cm" in bad_geo_text
    assert out["unknown"] is None
    assert out["unknown_point"].isError and "unknown object id" in out["unknown_point"].content[0].text
    # Read-only (#1117): no object mutated, no undo entry pushed, no dirty flag set.
    after = providers.call("snapshot")
    assert after["objects"] == snapshot["objects"]
    assert after["agent_meta"]["is_dirty"] is False
    assert canvas.command_manager.undo_depth == 0
    assert not canvas.command_manager.can_undo


# --- the measured geometry is the geometry Qt gives the item ----------------------------------


def _qt_polygon_item(vertices: list[tuple[float, float]], pen_width: float, angle: float, layer: Any) -> Any:
    from PyQt6.QtGui import QPen

    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.canvas.items import PolygonItem

    item = PolygonItem([QPointF(x, y) for x, y in vertices], ObjectType.GENERIC_POLYGON, "sliver",
                       layer_id=layer)
    pen = QPen(item.pen())
    pen.setWidthF(pen_width)
    item.setPen(pen)
    item.stroke_width = pen_width
    apply_rotation(item, angle)
    return item


@pytest.mark.parametrize("pen_width", [2.0, 20.0, 50.0])
@pytest.mark.parametrize("angle", [0.0, 37.0, 180.0])
def test_a_rotated_stroked_acute_polygon_is_measured_where_qt_puts_it(
    canvas: Any, pen_width: float, angle: float
) -> None:
    """The pivot Qt turns a polygon about includes its pen, and an acute vertex's mitre makes
    the pen asymmetric: re-deriving the pivot from the vertices put a 1000 x 60 cm sliver up
    to half its pen width off. The snapshot carries ``mapToScene`` vertices instead."""
    from open_garden_planner.core import site_measure as sm
    from open_garden_planner.core.agent import site_queries
    from open_garden_planner.core.item_geometry import attach_scene_vertices
    from open_garden_planner.core.project import ProjectManager

    scene = canvas.scene()
    item = _qt_polygon_item([(0, 0), (1000, 0), (500, 60)], pen_width, angle, scene.layers[0].id)
    scene.addItem(item)
    snapshot = ProjectManager().snapshot_dict(scene)
    attach_scene_vertices(snapshot, scene)
    obj = next(o for o in snapshot["objects"] if o["item_id"] == str(item.item_id))
    shape = sm.shape_from_object(obj)
    assert shape is not None
    qt_vertices = [item.mapToScene(p) for p in item.polygon()][:3]
    for (mx, my), q in zip(shape.parts[0].points, qt_vertices, strict=True):
        assert mx == pytest.approx(q.x(), abs=1e-6) and my == pytest.approx(q.y(), abs=1e-6)
    # and through the real tool path: the area of the sliver is its own, wherever it was turned
    area = site_queries.measure_area(snapshot, str(item.item_id))
    assert area is not None and area.area_cm2 == pytest.approx(0.5 * 1000 * 60)


def test_rotated_rectangle_ellipse_and_polyline_match_map_to_scene(canvas: Any) -> None:
    from open_garden_planner.core import site_measure as sm
    from open_garden_planner.core.item_geometry import attach_scene_vertices
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.canvas.items import EllipseItem

    scene = canvas.scene()
    layer = scene.layers[0].id
    rect = RectangleItem(500, 200, 400, 100, ObjectType.GENERIC_RECTANGLE, "bar", layer_id=layer)
    ellipse = EllipseItem(1200, 300, 300, 120, ObjectType.GENERIC_ELLIPSE, "oval", layer_id=layer)
    line = PolylineItem([QPointF(100, 100), QPointF(400, 160), QPointF(700, 90)],
                        ObjectType.FENCE, "fence", layer_id=layer)
    for item, angle in ((rect, 33.0), (ellipse, 61.0), (line, 40.0)):
        scene.addItem(item)
        apply_rotation(item, angle)
    snapshot = ProjectManager().snapshot_dict(scene)
    attach_scene_vertices(snapshot, scene)
    by_id = {o["item_id"]: o for o in snapshot["objects"]}

    corners = [rect.mapToScene(p) for p in (rect.rect().topLeft(), rect.rect().topRight(),
                                            rect.rect().bottomRight(), rect.rect().bottomLeft())]
    shape = sm.shape_from_object(by_id[str(rect.item_id)])
    assert shape is not None
    for (mx, my), q in zip(shape.parts[0].points, corners, strict=True):
        assert mx == pytest.approx(q.x(), abs=1e-6) and my == pytest.approx(q.y(), abs=1e-6)

    shape = sm.shape_from_object(by_id[str(ellipse.item_id)])
    assert shape is not None
    centre = ellipse.mapToScene(ellipse.rect().center())
    x0, y0, x1, y1 = shape.bbox
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((centre.x(), centre.y()), abs=1e-3)

    shape = sm.shape_from_object(by_id[str(line.item_id)])
    assert shape is not None
    for (mx, my), p in zip(shape.parts[0].points, line.points, strict=True):
        q = line.mapToScene(p)
        assert mx == pytest.approx(q.x(), abs=1e-6) and my == pytest.approx(q.y(), abs=1e-6)
