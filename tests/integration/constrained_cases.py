"""Shared cases of the #825 tests: constrained objects built through the real operations.

``test_constrained_gui_matrix`` drives the GUI's paths over these cases and
``test_constrained_agent_tools`` the agent's tools, so the two compare like with like.
Every case builds three rectangles: ``A`` is the one acted on, ``B`` its partner and
``C`` a third object (only ANGLE uses it). The constraint is created with the
``add_constraint`` operation, which solves it, so every case starts satisfied.
"""

from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDoubleSpinBox

from open_garden_planner.ui.canvas.items import RectangleItem
from open_garden_planner.ui.canvas.items.resize_handle import RotationHandle
from open_garden_planner.ui.constraint_presentation import constraint_satisfied
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel

#: The constraint types the issue names, each as (a anchor, b anchor, c anchor, value).
SETUPS: dict[str, tuple[tuple[str, int], tuple[str, int] | None, tuple[str, int] | None,
                        float | None]] = {
    "DISTANCE": (("CENTER", 0), ("CENTER", 0), None, 500.0),
    "HORIZONTAL": (("CENTER", 0), ("CENTER", 0), None, None),
    "VERTICAL": (("CENTER", 0), ("CENTER", 0), None, None),
    "COINCIDENT": (("CORNER", 1), ("CORNER", 0), None, None),
    "EQUAL": (("EDGE_TOP", 0), ("EDGE_TOP", 0), None, None),
    "PARALLEL": (("EDGE_TOP", 0), ("EDGE_TOP", 0), None, None),
    "FIXED": (("CENTER", 0), None, None, None),
    "ANGLE": (("CENTER", 0), ("CENTER", 0), ("CENTER", 0), 90.0),
}

PATHS = ("nudge", "panel_position", "panel_size", "rotation")



def rect(ctx: OpContext, x: float, y: float, w: float, h: float, angle: float = 0.0) -> Any:
    item = RectangleItem(0, 0, w, h, layer_id=ctx.scene.active_layer.id)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    item._apply_rotation(angle)
    ctx.scene.addItem(item)
    return item


def build_case(ctx: OpContext, kind: str) -> dict[str, Any]:
    """Three rectangles with one constraint of ``kind``, solved; A is acted on."""
    a = rect(ctx, 1000.0, 1000.0, 200.0, 100.0)
    b_y = 1500.0 if kind == "VERTICAL" else 1000.0
    b_x = 1000.0 if kind == "VERTICAL" else 1500.0
    b = rect(ctx, b_x, b_y, 300.0 if kind == "EQUAL" else 200.0, 100.0,
              angle=30.0 if kind == "PARALLEL" else 0.0)
    c = rect(ctx, 1500.0, 1600.0, 200.0, 100.0)
    a_anchor, b_anchor, c_anchor, value = SETUPS[kind]
    if kind == "FIXED":
        constraint_ops.lock_object_position(ctx, item_id=str(a.item_id))
    else:
        params: dict[str, Any] = {
            "constraint_type": kind,
            "a_item_id": str(a.item_id), "a_anchor_type": a_anchor[0],
            "a_anchor_index": a_anchor[1],
        }
        if b_anchor is not None:
            params.update(b_item_id=str(b.item_id), b_anchor_type=b_anchor[0],
                          b_anchor_index=b_anchor[1])
        if c_anchor is not None:
            # ANGLE: a - vertex - c; the vertex is B, the far arm C.
            params.update(c_item_id=str(c.item_id), c_anchor_type=c_anchor[0],
                          c_anchor_index=c_anchor[1])
        if value is not None:
            params["value"] = value
        constraint_ops.add_constraint(ctx, **params)
    assert all_satisfied(ctx), f"{kind}: the case must start satisfied"
    return {"A": a, "B": b, "C": c}


def all_satisfied(ctx: OpContext) -> bool:
    graph = ctx.scene.constraint_graph
    return all(constraint_satisfied(ctx.scene, c) for c in graph.constraints.values())


def pose(item: Any) -> tuple[float, float, float, float, float]:
    rect = item.rect()
    return (item.pos().x(), item.pos().y(), float(item.rotation_angle),
            rect.width(), rect.height())


def poses(items: dict[str, Any]) -> dict[str, tuple[float, ...]]:
    return {name: pose(item) for name, item in items.items()}


def changes(before: dict[str, tuple[float, ...]],
            after: dict[str, tuple[float, ...]]) -> dict[str, tuple[float, ...]]:
    """Per object that changed: (dx, dy, dangle, dwidth, dheight), rounded to 0.1."""
    out: dict[str, tuple[float, ...]] = {}
    for name, old in before.items():
        new = after[name]
        diff = tuple(round(n - o, 1) + 0.0 for n, o in zip(new, old, strict=True))
        if any(abs(d) > 0.05 for d in diff):
            out[name] = diff
    return out


# --------------------------------------------------------------------------- GUI paths


def nudge(ctx: OpContext, item: Any, *, fine: bool = False) -> None:
    """Right arrow on the selection (50 cm grid step; Shift = 1 cm)."""
    ctx.scene.clearSelection()
    item.setSelected(True)
    mods = (Qt.KeyboardModifier.ShiftModifier if fine else Qt.KeyboardModifier.NoModifier)
    ctx.view._move_selected_items(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, mods))


def panel_position(ctx: OpContext, item: Any, panel: PropertiesPanel) -> None:
    """The Properties panel's X field: 50 cm east."""
    x, y = panel._position_xy(item)
    x_spin, y_spin = QDoubleSpinBox(), QDoubleSpinBox()
    for spin in (x_spin, y_spin):
        spin.setRange(-1e6, 1e6)
        spin.setDecimals(3)
    x_spin.setValue(x + 50.0)
    y_spin.setValue(y)
    panel._on_position_changed(item, x_spin, y_spin)


def panel_size(ctx: OpContext, item: Any, panel: PropertiesPanel) -> None:
    """The Properties panel's width field: 50 cm wider."""
    width, height = QDoubleSpinBox(), QDoubleSpinBox()
    for spin in (width, height):
        spin.setRange(0, 1e6)
        spin.setDecimals(3)
    width.setValue(item.rect().width() + 50.0)
    height.setValue(item.rect().height())
    panel._on_dimension_changed(item, "rect_size", width_spin=width, height_spin=height)


def rotate(ctx: OpContext, item: Any, qtbot: Any, degrees: float = 30.0) -> None:
    """Drag the item's rotation handle through ``degrees`` in the real viewport."""
    view = ctx.view
    view.resize(1000, 800)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item)
    ctx.scene.clearSelection()
    item.setSelected(True)
    handle = next(child for child in item.childItems() if isinstance(child, RotationHandle))
    if not handle.isVisible():
        return
    centre = item.mapToScene(item.rect().center())
    start_scene = handle.scenePos()
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, view.mapFromScene(start_scene))
    vector = start_scene - centre
    rad = math.radians(degrees)
    target = centre + QPointF(vector.x() * math.cos(rad) - vector.y() * math.sin(rad),
                              vector.x() * math.sin(rad) + vector.y() * math.cos(rad))
    QTest.mouseMove(view.viewport(), view.mapFromScene(target))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, view.mapFromScene(target))


def run_path(ctx: OpContext, path: str, kind: str, qtbot: Any, *,
             fine: bool = False) -> dict[str, Any]:
    items = build_case(ctx, kind)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    manager = ctx.command_manager
    before, depth = poses(items), manager.undo_depth
    if path == "nudge":
        nudge(ctx, items["A"], fine=fine)
    elif path == "panel_position":
        panel_position(ctx, items["A"], panel)
    elif path == "panel_size":
        panel_size(ctx, items["A"], panel)
    else:
        rotate(ctx, items["A"], qtbot)
    after = poses(items)
    steps = manager.undo_depth - depth
    observed = {
        "changes": changes(before, after),
        "steps": steps,
        "satisfied": all_satisfied(ctx),
    }
    if steps:
        manager.undo()
    observed["undo_restores"] = changes(before, poses(items)) == {}
    return observed


def grouped_partner(ctx: OpContext) -> tuple[Any, Any, Any]:
    """A free; B a member of a group that is offset and turned 20 degrees; A-B 5 m."""
    from open_garden_planner.core.commands import RotateItemCommand
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.operations.selection import group_items

    a = rect(ctx, 1000.0, 1000.0, 200.0, 100.0)
    b = rect(ctx, 1500.0, 1000.0, 200.0, 100.0)
    other = rect(ctx, 1600.0, 1300.0, 100.0, 100.0)
    group = group_items(ctx, [b, other]).group
    ctx.command_manager.execute(RotateItemCommand(group, 0.0, 20.0, apply_rotation))
    # Legacy-plan setup (#1145): add_constraint now refuses group members, so attach
    # directly to the constraint graph to simulate a pre-#1145 plan whose constraint
    # reaches into a turned group.
    from PyQt6.QtCore import QLineF

    from open_garden_planner.core.constraints import AnchorRef, AnchorType, ConstraintType

    a_ref = AnchorRef(a.item_id, AnchorType.CENTER, 0)
    b_ref = AnchorRef(b.item_id, AnchorType.CENTER, 0)
    dist = QLineF(a.sceneBoundingRect().center(), b.sceneBoundingRect().center()).length()
    ctx.scene.constraint_graph.add_constraint(
        a_ref, b_ref, dist, constraint_type=ConstraintType.DISTANCE
    )
    assert all_satisfied(ctx)
    return a, b, group


def deformable_partner(ctx: OpContext) -> tuple[Any, Any]:
    """A polygon with two constrained corners (deformable), one of them on A's corner."""
    from open_garden_planner.ui.canvas.items import PolygonItem

    a = rect(ctx, 1000.0, 1000.0, 200.0, 100.0)
    c = rect(ctx, 1000.0, 2000.0, 200.0, 100.0)
    poly = PolygonItem([QPointF(1300, 1000), QPointF(1500, 1000), QPointF(1500, 1300),
                        QPointF(1300, 1300)], layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(poly)
    for corner, other, other_corner in ((0, a, 1), (3, c, 0)):
        constraint_ops.add_constraint(
            ctx, constraint_type="COINCIDENT", a_item_id=str(poly.item_id),
            a_anchor_type="CORNER", a_anchor_index=corner, b_item_id=str(other.item_id),
            b_anchor_type="CORNER", b_anchor_index=other_corner)
    assert all_satisfied(ctx)
    return a, poly
