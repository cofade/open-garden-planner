"""End-to-end tests for the Mirror tool (Phase 13 Package B — US-B4).

The tool reflects the current selection across a two-click axis, in either
**Copy** (keep originals) or **Move** (replace originals, preserving identity)
mode. The modal Copy/Move chooser is skipped under the offscreen Qt platform
(see ``MirrorTool._choose_mode_and_apply``); tests set ``tool._copy_mode``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from open_garden_planner.core.cad_geometry import reflect_point
from open_garden_planner.core.constraints import AnchorRef
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.tools.base_tool import ToolType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.canvas.roof_ridge_link import (
    build_linked_ridge,
    linked_ridge,
    outline_polygon,
)

# A vertical mirror axis at x = 100.
_AXIS_A = QPointF(100, 0)
_AXIS_B = QPointF(100, 200)


@pytest.fixture()
def canvas(qtbot: object) -> CanvasView:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)  # type: ignore[attr-defined]
    view.set_snap_enabled(False)
    return view


def _click(shift: bool = False) -> MagicMock:
    event = MagicMock(spec=QMouseEvent)
    event.button.return_value = Qt.MouseButton.LeftButton
    event.buttons.return_value = Qt.MouseButton.LeftButton
    event.modifiers.return_value = (
        Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    )
    return event


def _activate(canvas: CanvasView, copy: bool) -> object:
    canvas.tool_manager.set_active_tool(ToolType.MIRROR)
    tool = canvas.tool_manager.active_tool
    tool._copy_mode = copy
    return tool


def _drive_axis(
    tool: object, a: QPointF, b: QPointF, shift: bool = False
) -> None:
    tool.mouse_press(_click(), a)  # axis start
    tool.mouse_press(_click(shift=shift), b)  # axis end → applies


def _polygons(canvas: CanvasView) -> list[PolygonItem]:
    return [i for i in canvas.scene().items() if isinstance(i, PolygonItem)]


class TestMirrorCopy:
    def test_copy_adds_reflected_polygon_keeps_original(
        self, canvas: CanvasView
    ) -> None:
        # Interior geometry + axis so the reflection stays comfortably inside
        # the canvas (no edge clamp), letting us assert exact reflected coords.
        verts = [QPointF(200, 200), QPointF(240, 200), QPointF(240, 230)]
        poly = PolygonItem(vertices=list(verts))
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, QPointF(400, 0), QPointF(400, 400))  # vertical axis x=400

        polys = _polygons(canvas)
        assert len(polys) == 2  # original + reflected copy
        # Identify the copy (the one that is not the original object).
        copy = next(p for p in polys if p is not poly)
        got = {
            (round(copy.mapToScene(copy.polygon().at(i)).x(), 4),
             round(copy.mapToScene(copy.polygon().at(i)).y(), 4))
            for i in range(copy.polygon().count())
        }
        ax1, ax2 = QPointF(400, 0), QPointF(400, 400)
        expected = {
            (round(reflect_point(poly.mapToScene(v), ax1, ax2).x(), 4),
             round(reflect_point(poly.mapToScene(v), ax1, ax2).y(), 4))
            for v in [poly.polygon().at(i) for i in range(poly.polygon().count())]
        }
        assert got == expected
        # The copy has a fresh identity.
        assert copy.item_id != poly.item_id

    def test_copy_is_one_undo_step(self, canvas: CanvasView) -> None:
        poly = PolygonItem(vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 30)])
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)
        assert len(_polygons(canvas)) == 2
        assert len(canvas.command_manager._undo_stack) == 1

        canvas.command_manager.undo()
        remaining = _polygons(canvas)
        assert len(remaining) == 1
        assert remaining[0] is poly

    def test_copy_gives_a_house_its_own_fresh_ridge(
        self, canvas: CanvasView
    ) -> None:
        """A copied HOUSE gets a fresh linked ridge, never the source's.

        The copy has a new UUID, so the inherited ``ridge_item_id`` must be
        stripped and a ridge built on the reflected outline, in the same undo
        step. Redo must re-add the same ridge item, not mint a second one.
        """
        house = PolygonItem(
            vertices=[
                QPointF(500, 500),
                QPointF(700, 500),
                QPointF(700, 650),
                QPointF(500, 650),
            ],
            object_type=ObjectType.HOUSE,
        )
        canvas.scene().addItem(house)
        ridge = build_linked_ridge(house, house.layer_id)
        assert ridge is not None
        canvas.scene().addItem(ridge)
        house.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, QPointF(400, 0), QPointF(400, 400))

        copy = next(p for p in _polygons(canvas) if p is not house)
        copy_ridge = linked_ridge(copy)
        assert copy_ridge is not None, "the mirrored house lost its roof"
        assert copy_ridge is not ridge
        assert copy.metadata["ridge_item_id"] == str(copy_ridge.item_id)
        assert copy_ridge.metadata["owner_polygon_id"] == str(copy.item_id)
        ridges = {
            i
            for i in canvas.scene().items()
            if isinstance(i, PolylineItem)
            and i.object_type == ObjectType.ROOF_RIDGE
        }
        assert ridges == {ridge, copy_ridge}
        assert linked_ridge(house) is ridge

        canvas.command_manager.undo()
        assert linked_ridge(house) is ridge
        assert copy_ridge.scene() is None
        assert copy.scene() is None

        ridge_id = copy_ridge.item_id
        canvas.command_manager.redo()
        assert copy.scene() is canvas.scene()
        assert copy_ridge.scene() is canvas.scene()
        assert copy_ridge.item_id == ridge_id, "redo minted a second ridge"
        assert linked_ridge(copy) is copy_ridge

    def test_copy_of_a_rectangle_house_gets_its_own_ridge(
        self, canvas: CanvasView
    ) -> None:
        """The manual-test case: a rectangle converted to HOUSE, then mirrored."""
        house = RectangleItem(500, 500, 200, 150, object_type=ObjectType.HOUSE)
        canvas.scene().addItem(house)
        ridge = build_linked_ridge(house, house.layer_id)
        assert ridge is not None
        canvas.scene().addItem(ridge)
        house.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, QPointF(400, 0), QPointF(400, 400))

        copies = [
            i
            for i in canvas.scene().items()
            if isinstance(i, RectangleItem)
            and i is not house
            and i.object_type == ObjectType.HOUSE
        ]
        assert len(copies) == 1
        copy_ridge = linked_ridge(copies[0])
        assert copy_ridge is not None
        assert copy_ridge is not ridge
        assert copy_ridge.metadata["owner_polygon_id"] == str(copies[0].item_id)


class TestMirrorMove:
    def test_move_replaces_original_preserving_item_id(
        self, canvas: CanvasView
    ) -> None:
        poly = PolygonItem(vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 30)])
        canvas.scene().addItem(poly)
        poly.setSelected(True)
        original_id = poly.item_id

        tool = _activate(canvas, copy=False)
        _drive_axis(tool, _AXIS_A, _AXIS_B)

        polys = _polygons(canvas)
        assert len(polys) == 1  # original replaced, not duplicated
        assert polys[0] is not poly
        # Identity preserved so constraints stay bound.
        assert polys[0].item_id == original_id

    def test_move_undo_restores_original(self, canvas: CanvasView) -> None:
        poly = PolygonItem(vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 30)])
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=False)
        _drive_axis(tool, _AXIS_A, _AXIS_B)
        assert len(canvas.command_manager._undo_stack) == 1

        canvas.command_manager.undo()
        remaining = _polygons(canvas)
        assert len(remaining) == 1
        assert remaining[0] is poly  # exact original object restored

    def test_move_re_derives_a_house_ridge_and_undo_restores_it(
        self, canvas: CanvasView
    ) -> None:
        """Move mode keeps the house's UUID, so its ridge is still its own —
        but the reflected outline is a new shape and the ridge must follow."""
        from open_garden_planner.core.roof_ridge import (
            compute_roof_ridge_endpoints,
        )

        house = PolygonItem(
            vertices=[
                QPointF(500, 500),
                QPointF(700, 500),
                QPointF(700, 650),
                QPointF(500, 650),
            ],
            object_type=ObjectType.HOUSE,
        )
        canvas.scene().addItem(house)
        ridge = build_linked_ridge(house, house.layer_id)
        assert ridge is not None
        canvas.scene().addItem(ridge)
        before = [QPointF(p) for p in ridge.points]
        house.setSelected(True)

        tool = _activate(canvas, copy=False)
        _drive_axis(tool, QPointF(400, 0), QPointF(400, 400))

        moved = next(p for p in _polygons(canvas) if p is not house)
        assert moved.item_id == house.item_id
        assert linked_ridge(moved) is ridge
        polygon = outline_polygon(moved)
        assert polygon is not None
        p1, p2 = compute_roof_ridge_endpoints(polygon, QPointF(0.0, 0.0))
        assert ridge.points[0] == moved.mapToScene(p1)
        assert ridge.points[-1] == moved.mapToScene(p2)
        assert [QPointF(p) for p in ridge.points] != before

        canvas.command_manager.undo()
        assert [QPointF(p) for p in ridge.points] == before
        assert linked_ridge(house) is ridge


class TestMirrorAxisConstraint:
    def test_shift_snaps_axis_to_45(self, canvas: CanvasView) -> None:
        # Interior geometry + axis at y=300 keeps the reflection on-canvas, so
        # this test isolates the Shift snap from the separate edge-clamp.
        poly = PolygonItem(
            vertices=[QPointF(200, 200), QPointF(240, 200), QPointF(240, 230)]
        )
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=True)
        tool.mouse_press(_click(), QPointF(0, 300))
        # End near 9°; Shift snaps the axis to horizontal (0°) through y = 300.
        tool.mouse_press(_click(shift=True), QPointF(50, 308))
        assert tool._axis_end is None  # state reset after applying

        # Reflecting across y = 300 maps (x, y) -> (x, 600 - y).
        copy = next(p for p in _polygons(canvas) if p is not poly)
        got = {
            (round(copy.mapToScene(copy.polygon().at(i)).x(), 4),
             round(copy.mapToScene(copy.polygon().at(i)).y(), 4))
            for i in range(copy.polygon().count())
        }
        assert got == {(200.0, 400.0), (240.0, 400.0), (240.0, 370.0)}


class TestMirrorCanvasClamp:
    def test_reflection_off_canvas_is_pulled_back(self, canvas: CanvasView) -> None:
        # Polygon near the left edge; mirror across x = 20 sends it to negative x.
        poly = PolygonItem(vertices=[QPointF(40, 50), QPointF(80, 50), QPointF(80, 90)])
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, QPointF(20, 0), QPointF(20, 200))  # vertical axis x=20

        copy = next(p for p in _polygons(canvas) if p is not poly)
        xs = [copy.mapToScene(copy.polygon().at(i)).x() for i in range(3)]
        # Raw reflection would land at x in [-40, 0]; clamp shifts it to x >= 0.
        assert min(xs) >= -1e-6
        # Shape is undistorted: width preserved (40 cm) after the group shift.
        assert max(xs) - min(xs) == pytest.approx(40.0, abs=1e-4)


class TestMirrorUnsupported:
    def test_text_item_is_skipped(self, canvas: CanvasView) -> None:
        text = TextItem(10, 10, content="Bed A")
        canvas.scene().addItem(text)
        text.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)

        # No mirror performed → nothing on the undo stack, text untouched.
        assert len(canvas.command_manager._undo_stack) == 0
        texts = [i for i in canvas.scene().items() if isinstance(i, TextItem)]
        assert len(texts) == 1

    def test_a_roof_ridge_is_not_a_mirror_source(self, canvas: CanvasView) -> None:
        """A ridge is derived geometry owned by its house; reflecting the ridge
        itself would either clone a source-owned ridge or leave it behind."""
        house = PolygonItem(
            vertices=[
                QPointF(500, 500),
                QPointF(700, 500),
                QPointF(700, 650),
                QPointF(500, 650),
            ],
            object_type=ObjectType.HOUSE,
        )
        canvas.scene().addItem(house)
        ridge = build_linked_ridge(house, house.layer_id)
        assert ridge is not None
        canvas.scene().addItem(ridge)
        ridge.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, QPointF(400, 0), QPointF(400, 400))

        assert len(canvas.command_manager._undo_stack) == 0
        assert ridge.scene() is canvas.scene()
        assert len(_polygons(canvas)) == 1

    def test_mixed_selection_mirrors_supported_only(self, canvas: CanvasView) -> None:
        poly = PolygonItem(vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 30)])
        text = TextItem(10, 10, content="label")
        canvas.scene().addItem(poly)
        canvas.scene().addItem(text)
        poly.setSelected(True)
        text.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)

        # Polygon mirrored (now 2), text skipped (still 1), one undo step.
        assert len(_polygons(canvas)) == 2
        assert len([i for i in canvas.scene().items() if isinstance(i, TextItem)]) == 1
        assert len(canvas.command_manager._undo_stack) == 1


class TestMirrorConstraintsAndChildren:
    def test_move_of_a_constrained_object_is_refused_and_says_why(
        self, canvas: CanvasView
    ) -> None:
        """Move mode reflects the objects under their constraints without the solver, so
        it is refused, as every geometry write is until #825 (package-2 review P1.3); the
        status bar says why. Nothing changes. (Before the review this test pinned that a
        move kept the constraint bound by id.)"""
        a = PolygonItem(vertices=[QPointF(0, 0), QPointF(20, 0), QPointF(20, 20)])
        b = PolygonItem(vertices=[QPointF(40, 0), QPointF(60, 0), QPointF(60, 20)])
        canvas.scene().addItem(a)
        canvas.scene().addItem(b)
        graph = canvas.scene().constraint_graph
        graph.add_constraint(
            AnchorRef(item_id=a.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=b.item_id, anchor_type=AnchorType.CENTER),
            50.0,
        )
        a.setSelected(True)
        b.setSelected(True)
        before = [a.polygon().at(i) for i in range(3)]
        messages: list[str] = []
        canvas.set_status_message = messages.append  # type: ignore[method-assign]

        tool = _activate(canvas, copy=False)
        _drive_axis(tool, _AXIS_A, _AXIS_B)

        assert len(canvas.command_manager._undo_stack) == 0
        assert [a.polygon().at(i) for i in range(3)] == before
        assert len(graph.constraints) == 1
        assert messages and "constraint" in messages[-1].lower(), messages

    def test_copy_of_a_constrained_object_is_made_unconstrained(
        self, canvas: CanvasView
    ) -> None:
        a = PolygonItem(vertices=[QPointF(0, 0), QPointF(20, 0), QPointF(20, 20)])
        b = PolygonItem(vertices=[QPointF(40, 0), QPointF(60, 0), QPointF(60, 20)])
        canvas.scene().addItem(a)
        canvas.scene().addItem(b)
        graph = canvas.scene().constraint_graph
        graph.add_constraint(
            AnchorRef(item_id=a.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=b.item_id, anchor_type=AnchorType.CENTER),
            50.0,
        )
        a.setSelected(True)
        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)
        assert len(canvas.command_manager._undo_stack) == 1
        assert len(graph.constraints) == 1
        assert len(_polygons(canvas)) == 3

    def test_copy_relinks_bed_children(self, canvas: CanvasView) -> None:
        bed = PolygonItem(
            vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 40), QPointF(0, 40)],
            object_type=ObjectType.GARDEN_BED,
        )
        plant = CircleItem(20, 20, 5)
        canvas.scene().addItem(bed)
        canvas.scene().addItem(plant)
        plant.parent_bed_id = bed.item_id
        bed.add_child_id(plant.item_id)

        bed.setSelected(True)  # only the bed — the child is auto-included
        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)

        beds = [
            p for p in _polygons(canvas) if p.object_type == ObjectType.GARDEN_BED
        ]
        plants = [i for i in canvas.scene().items() if isinstance(i, CircleItem)]
        assert len(beds) == 2 and len(plants) == 2
        bed_copy = next(p for p in beds if p is not bed)
        plant_copy = next(p for p in plants if p is not plant)
        # The copied plant is re-parented onto the copied bed (not the original).
        assert plant_copy.parent_bed_id == bed_copy.item_id
        assert plant_copy.item_id in bed_copy.child_item_ids


class TestMirrorRedo:
    def test_redo_after_undo_restores_copy(self, canvas: CanvasView) -> None:
        poly = PolygonItem(vertices=[QPointF(0, 0), QPointF(40, 0), QPointF(40, 30)])
        canvas.scene().addItem(poly)
        poly.setSelected(True)

        tool = _activate(canvas, copy=True)
        _drive_axis(tool, _AXIS_A, _AXIS_B)
        assert len(_polygons(canvas)) == 2

        canvas.command_manager.undo()
        assert len(_polygons(canvas)) == 1
        canvas.command_manager.redo()
        assert len(_polygons(canvas)) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
