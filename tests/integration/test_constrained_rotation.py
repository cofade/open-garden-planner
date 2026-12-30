"""#485: a rotation gesture must keep distance constraints satisfied (one undo step).

The owner reported (2026-10-12) that rotating an object that shares a
corner-to-corner DISTANCE constraint with a partner leaves the dimension red:
the partner does not follow, the relation stays violated after release and
deselection, and only a later 1 cm nudge makes the partner jump into place —
with the nudge and the rotation each holding their own undo entry, so undoing
the nudge resurrects the broken relation.

These tests drive the REAL viewport gesture: QTest mouse events on the green
rotation handle, the real ``CanvasView``/``CanvasScene``/constraint graph and
the real command stack. Only geometry setup is direct.
"""

from __future__ import annotations

import math

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from open_garden_planner.core.commands import AddConstraintCommand
from open_garden_planner.core.constraints import AnchorRef, ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas import footprints
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.geometry_apply import (
    apply_rotation,
)
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, RectangleItem
from open_garden_planner.ui.canvas.items.resize_handle import RotationHandle
from open_garden_planner.ui.constraint_presentation import constraint_satisfied


def _anchor(item: object, anchor_type: AnchorType, index: int = 0) -> QPointF:
    for anchor in get_anchor_points(item):  # type: ignore[arg-type]
        if anchor.anchor_type is anchor_type and anchor.anchor_index == index:
            return QPointF(anchor.point)
    raise AssertionError(f"{type(item).__name__} has no {anchor_type.name}[{index}] anchor")


def _distance(a: object, ai: int, b: object, bi: int) -> float:
    pa = _anchor(a, AnchorType.CORNER, ai)
    pb = _anchor(b, AnchorType.CORNER, bi)
    return math.hypot(pb.x() - pa.x(), pb.y() - pa.y())


def _rotation_handle(item: object) -> RotationHandle:
    handle = next(
        child
        for child in item.childItems()  # type: ignore[attr-defined]
        if isinstance(child, RotationHandle)
    )
    return handle


def _rotate(
    canvas: CanvasView,
    item: object,
    degrees: float,
    qtbot: object,
    *,
    release: bool = True,
) -> QPointF:
    """Drag ``item``'s rotation handle by ``degrees``; return the release point."""
    handle = _rotation_handle(item)
    centre_local = (
        item.rect().center()  # type: ignore[attr-defined]
        if hasattr(item, "rect")
        else item.boundingRect().center()  # type: ignore[attr-defined]
    )
    centre = item.mapToScene(centre_local)  # type: ignore[attr-defined]
    start_scene = handle.scenePos()
    start = canvas.mapFromScene(start_scene)
    QTest.mousePress(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        start,
    )
    vector = start_scene - centre
    radians = math.radians(degrees)
    target_scene = centre + QPointF(
        vector.x() * math.cos(radians) - vector.y() * math.sin(radians),
        vector.x() * math.sin(radians) + vector.y() * math.cos(radians),
    )
    target = canvas.mapFromScene(target_scene)
    QTest.mouseMove(canvas.viewport(), target)
    if release:
        QTest.mouseRelease(
            canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            target,
        )
    return target


def _show(canvas: CanvasView, qtbot: object) -> None:
    canvas.resize(1000, 800)
    canvas.show()
    qtbot.waitExposed(canvas)  # type: ignore[attr-defined]


def _bedded_plant(
    canvas: CanvasView, bed_x: float, plant_x: float
) -> tuple[RectangleItem, CircleItem]:
    """A raised bed with a linked perennial inside it (base 38)."""
    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem

    bed = RectangleItem(
        bed_x, 300.0, 300.0, 200.0,
        object_type=ObjectType.RAISED_BED,
        layer_id=canvas.scene().active_layer.id,
    )
    canvas.command_manager.execute(CreateItemCommand(canvas.scene(), bed, "bed"))
    plant = CircleItem(
        plant_x, 400.0, 15.0,
        object_type=ObjectType.PERENNIAL,
        layer_id=canvas.scene().active_layer.id,
    )
    canvas.command_manager.execute(CreateItemCommand(canvas.scene(), plant, "plant"))
    assert plant.parent_bed_id == bed.item_id
    return bed, plant


def _base(canvas: CanvasView, plant: CircleItem) -> float:
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    return snapshot_records(canvas.scene())[str(plant.item_id)].transform.base_cm


def _distance_between_points(a: QPointF, b: QPointF) -> float:
    return math.hypot(b.x() - a.x(), b.y() - a.y())


def _all_vertices(item: object) -> list[QPointF]:
    count = int(item._get_vertex_count())  # type: ignore[attr-defined]
    return [
        QPointF(item._get_vertex_position(i))  # type: ignore[attr-defined]
        for i in range(count)
    ]


class TestConstrainedRotationFollows:
    """The partner follows the rotated corner and the relation stays satisfied."""

    def test_distance_partner_follows_the_rotated_corner(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Rect-to-rect corner distance: satisfied during and after the gesture."""
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)

        # A's top-right corner to B's top-left corner.
        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        partner_before = QPointF(rect_b.pos())
        undo_before = len(canvas.command_manager._undo_stack)

        _rotate(canvas, rect_a, 45.0, qtbot)

        assert rect_a.rotation() == pytest.approx(45.0, abs=2.0)
        assert rect_b.pos() != partner_before, (
            "the constrained partner must move with the rotated corner"
        )
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0), (
            "the distance relation must be satisfied on release"
        )
        assert len(canvas.command_manager._undo_stack) == undo_before + 1, (
            "one completed rotation is exactly one undo entry"
        )

        # Undo restores the angle AND the partner - one atomic step.
        canvas.command_manager.undo()
        assert rect_a.rotation() == pytest.approx(0.0, abs=0.01)
        assert rect_b.pos().x() == pytest.approx(partner_before.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(partner_before.y(), abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        # Redo restores the completed geometry.
        canvas.command_manager.redo()
        assert rect_a.rotation() == pytest.approx(45.0, abs=2.0)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

    def test_partner_follows_DURING_the_gesture_not_only_on_release(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The relation is satisfied while the handle is still held (#485)."""
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)

        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        release_point = _rotate(canvas, rect_a, 50.0, qtbot, release=False)
        try:
            assert rect_a.rotation() == pytest.approx(50.0, abs=2.0)
            assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0), (
                "the partner must follow during the gesture, not after a later move"
            )
        finally:
            QTest.mouseRelease(
                canvas.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                release_point,
            )

    def test_a_partner_plant_moved_out_of_its_bed_is_unlinked(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """A rotation correction that moves a partner plant re-decides ITS link.

        The rotated rectangle pushes the plant east of its raised bed's edge.
        Before the fix only the rotated item was tracked, so the plant kept a
        link to a bed it no longer stood in (#443/#485 review).
        """
        bed, plant = _bedded_plant(canvas, bed_x=400.0, plant_x=698.0)
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(1200.0, 400.0)  # east of the bed
        canvas.scene().addItem(rect_a)

        anchor = _anchor(rect_a, AnchorType.CORNER, 1)
        target = math.hypot(
            anchor.x() - _anchor(plant, AnchorType.CENTER).x(),
            anchor.y() - _anchor(plant, AnchorType.CENTER).y(),
        )
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(plant.item_id, AnchorType.CENTER),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]
        assert plant.parent_bed_id == bed.item_id

        undo_before = canvas.command_manager.undo_depth
        _rotate(canvas, rect_a, 90.0, qtbot)

        assert canvas.command_manager.undo_depth == undo_before + 1
        assert not footprints.shape_contains(
            bed, footprints.standing_point(plant)
        )
        assert plant.parent_bed_id is None
        assert plant.item_id not in bed.child_item_ids
        assert _base(canvas, plant) == 0.0

        canvas.command_manager.undo()
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids
        assert _base(canvas, plant) == 38.0

    @pytest.mark.parametrize("child_constraint", ["none", "fixed", "distance"])
    def test_a_partner_bed_moved_by_the_solver_takes_its_plants(
        self, canvas: CanvasView, qtbot: object, child_constraint: str
    ) -> None:
        """A bed the solver moves carries its plants, as any other move does.

        Before the fix the bed was corrected and its plant stayed behind —
        linked, but standing outside it (#443 (vi) applied to the solver path).
        """
        bed, plant = _bedded_plant(canvas, bed_x=800.0, plant_x=900.0)
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        canvas.scene().addItem(rect_a)

        target = _distance(rect_a, 1, bed, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(bed.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        bed_before = QPointF(bed.pos())
        plant_before = QPointF(plant.pos())
        if child_constraint == "fixed":
            ref = AnchorRef(plant.item_id, AnchorType.CENTER)
            graph.add_constraint(
                ref, ref, 0.0, constraint_type=ConstraintType.FIXED,
                target_x=plant.pos().x(), target_y=plant.pos().y(),
            )
        child_target = _distance_between_points(
            _anchor(rect_a, AnchorType.CORNER, 0), _anchor(plant, AnchorType.CENTER),
        )
        if child_constraint == "distance":
            graph.add_constraint(
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 0),
                AnchorRef(plant.item_id, AnchorType.CENTER), child_target,
                constraint_type=ConstraintType.DISTANCE,
            )
        depth_before = canvas.command_manager.undo_depth
        _rotate(canvas, rect_a, 45.0, qtbot)
        assert canvas.command_manager.undo_depth == depth_before + 1

        bed_after = QPointF(bed.pos())
        plant_after = QPointF(plant.pos())
        bed_delta = bed.pos() - bed_before
        plant_delta = plant.pos() - plant_before
        assert bed_delta.x() != 0.0 or bed_delta.y() != 0.0
        if child_constraint == "distance":
            assert _distance_between_points(
                _anchor(rect_a, AnchorType.CORNER, 0), _anchor(plant, AnchorType.CENTER),
            ) == pytest.approx(child_target, abs=1.0)
        else:
            expected_delta = QPointF() if child_constraint == "fixed" else bed_delta
            assert plant_delta.x() == pytest.approx(expected_delta.x(), abs=0.01)
            assert plant_delta.y() == pytest.approx(expected_delta.y(), abs=0.01)
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids
        assert _base(canvas, plant) == 38.0

        canvas.command_manager.undo()
        assert plant.pos().x() == pytest.approx(plant_before.x(), abs=0.01)
        assert plant.pos().y() == pytest.approx(plant_before.y(), abs=0.01)
        assert bed.pos().x() == pytest.approx(bed_before.x(), abs=0.01)
        assert plant.parent_bed_id == bed.item_id
        canvas.command_manager.redo()
        assert bed.pos() == bed_after
        assert plant.pos() == plant_after
        assert canvas.command_manager.undo_depth == depth_before + 1

    @pytest.mark.parametrize("round_trip", [False, True])
    def test_a_live_rotation_moves_a_rigid_partner_without_shearing(
        self, canvas: CanvasView, qtbot: object, round_trip: bool
    ) -> None:
        """A polygon partner follows rigidly (#1317): shape preserved, one undo.

        Two constrained corners used to make the polygon deformable and shear
        its local vertices.  Inter-object constraints now move the item
        rigidly; the local vertices stay untouched and the partner's new pose
        (and carried plant) rides in the gesture's one undo entry.  A drag
        returned to its starting angle leaves no command behind.
        """
        bed = PolygonItem(
            [QPointF(0.0, 0.0), QPointF(400.0, 0.0), QPointF(400.0, 200.0), QPointF(0.0, 200.0)],
            object_type=ObjectType.RAISED_BED,
            layer_id=canvas.scene().active_layer.id,
        )
        bed.setPos(700.0, 300.0)
        canvas.scene().addItem(bed)
        plant = CircleItem(
            750.0, 400.0, 15.0,
            object_type=ObjectType.PERENNIAL,
            layer_id=canvas.scene().active_layer.id,
        )
        canvas.scene().addItem(plant)
        from open_garden_planner.core.commands import CreateItemCommand

        canvas.command_manager.execute(CreateItemCommand(canvas.scene(), bed, "bed"))
        canvas.command_manager.execute(CreateItemCommand(canvas.scene(), plant, "plant"))
        assert plant.parent_bed_id == bed.item_id

        rect = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect.setPos(300.0, 300.0)
        canvas.scene().addItem(rect)
        graph = canvas._canvas_scene.constraint_graph
        # Two distinct vertex anchors make the bed deformable.
        for corner_index in (0, 1):
            target = _distance_between_points(
                _anchor(rect, AnchorType.CORNER, corner_index),
                _anchor(bed, AnchorType.CORNER, corner_index),
            )
            canvas._execute_constraint_with_solve(
                AddConstraintCommand(
                    graph,
                    AnchorRef(rect.item_id, AnchorType.CORNER, corner_index),
                    AnchorRef(bed.item_id, AnchorType.CORNER, corner_index),
                    target,
                    constraint_type=ConstraintType.DISTANCE,
                )
            )
        _show(canvas, qtbot)
        canvas.centerOn(rect.mapToScene(rect.rect().center()))
        rect.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]
        vertices_before = [QPointF(p) for p in _all_vertices(bed)]
        bed_before = (QPointF(bed.pos()), float(bed.rotation()))
        plant_before = QPointF(plant.pos())

        depth_before = canvas.command_manager.undo_depth
        start = canvas.mapFromScene(_rotation_handle(rect).scenePos())
        _rotate(canvas, rect, 60.0 if round_trip else 40.0, qtbot, release=not round_trip)
        if round_trip:
            QTest.mouseMove(canvas.viewport(), start)
            QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
            assert rect.rotation() == pytest.approx(0.0)
        vertices_after = _all_vertices(bed)
        assert vertices_after == vertices_before, (
            "an inter-object constrained polygon must keep its local shape"
        )
        assert all(
            constraint_satisfied(canvas.scene(), c)
            for c in graph.constraints.values()
        ), "the rotation must leave every constraint satisfied"

        if round_trip:
            assert canvas.command_manager.undo_depth == depth_before, (
                "a rotation returned to its starting angle is no net change"
            )
            assert (QPointF(bed.pos()), float(bed.rotation())) == bed_before
            assert QPointF(plant.pos()) == plant_before
            assert plant.parent_bed_id == bed.item_id
            return

        assert canvas.command_manager.undo_depth == depth_before + 1
        bed_after = (QPointF(bed.pos()), float(bed.rotation()))
        assert bed_after != bed_before, "the partner must follow the rotated corner"
        assert plant.parent_bed_id == bed.item_id
        assert QPointF(plant.pos()) != plant_before, "the bed's plant must follow it"

        last = canvas.command_manager._undo_stack[-1]
        assert last._partner_vertex_moves == [], (
            "a rigid partner must not be recorded as per-vertex shear"
        )
        rigid_items = {
            id(item)
            for item, *_rest in [*last._partner_moves, *last._partner_rotations]
        }
        assert id(bed) in rigid_items, "the live gesture must record the partner's pose"

        canvas.command_manager.undo()
        assert _all_vertices(bed) == vertices_before
        assert (QPointF(bed.pos()), float(bed.rotation())) == bed_before
        assert QPointF(plant.pos()) == plant_before
        assert plant.parent_bed_id == bed.item_id
        canvas.command_manager.redo()
        assert _all_vertices(bed) == vertices_before
        assert (QPointF(bed.pos()), float(bed.rotation())) == bed_after
        assert all(
            constraint_satisfied(canvas.scene(), c)
            for c in graph.constraints.values()
        )

    def test_a_rotation_that_deforms_a_partner_bed_redecides_its_plants(
        self, canvas: CanvasView
    ) -> None:
        """Vertex-level partner corrections must re-decide a deformed bed's plants."""
        from open_garden_planner.core.commands import RotateItemCommand
        from open_garden_planner.core.object_types import ObjectType

        bed = PolygonItem(
            [QPointF(0.0, 0.0), QPointF(300.0, 0.0), QPointF(300.0, 200.0), QPointF(0.0, 200.0)],
            object_type=ObjectType.RAISED_BED,
            layer_id=canvas.scene().active_layer.id,
        )
        bed.setPos(400.0, 300.0)
        canvas.scene().addItem(bed)
        plant = CircleItem(
            690.0, 310.0, 15.0,
            object_type=ObjectType.PERENNIAL,
            layer_id=canvas.scene().active_layer.id,
        )
        canvas.scene().addItem(plant)
        from open_garden_planner.core.commands import CreateItemCommand

        canvas.command_manager.execute(CreateItemCommand(canvas.scene(), bed, "bed"))
        canvas.command_manager.execute(CreateItemCommand(canvas.scene(), plant, "plant"))
        assert plant.parent_bed_id == bed.item_id
        other = RectangleItem(0.0, 0.0, 100.0, 100.0)
        other.setPos(1200.0, 900.0)
        canvas.scene().addItem(other)

        command = RotateItemCommand(
            other, 0.0, 45.0, apply_rotation,
            partner_vertex_moves=[
                (bed, 1, QPointF(300.0, 0.0), QPointF(180.0, 0.0)),
                (bed, 2, QPointF(300.0, 200.0), QPointF(180.0, 200.0)),
            ],
        )
        canvas.command_manager.execute(command)

        assert plant.parent_bed_id is None
        assert plant.item_id not in bed.child_item_ids
        canvas.command_manager.undo()
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids

    def test_triangle_to_rectangle_corner_distance(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The owner's shape: rotating a triangle moves its corner anchor."""
        triangle = PolygonItem(
            [QPointF(0.0, 0.0), QPointF(120.0, 0.0), QPointF(60.0, 90.0)]
        )
        triangle.setPos(300.0, 400.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(900.0, 400.0)
        canvas.scene().addItem(triangle)
        canvas.scene().addItem(rect_b)

        target = _distance(triangle, 0, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(triangle.item_id, AnchorType.CORNER, 0),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(triangle.mapToScene(triangle.boundingRect().center()))
        triangle.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        undo_before = len(canvas.command_manager._undo_stack)
        _rotate(canvas, triangle, 74.0, qtbot)

        assert _distance(triangle, 0, rect_b, 0) == pytest.approx(target, abs=1.0)
        assert len(canvas.command_manager._undo_stack) == undo_before + 1
        canvas.command_manager.undo()
        assert triangle.rotation() == pytest.approx(0.0, abs=0.01)
        assert _distance(triangle, 0, rect_b, 0) == pytest.approx(target, abs=1.0)

    @pytest.mark.parametrize("degrees", [215.0, -75.5])
    def test_wrap_around_rotation_keeps_the_relation(
        self, canvas: CanvasView, qtbot: object, degrees: float
    ) -> None:
        """The owner's 284.5 degree report is a wrap-around case, not a special one."""
        rect_a = RectangleItem(0.0, 0.0, 120.0, 80.0)
        rect_a.setPos(400.0, 500.0)
        rect_b = RectangleItem(0.0, 0.0, 60.0, 90.0)
        rect_b.setPos(900.0, 700.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)

        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        _rotate(canvas, rect_a, degrees, qtbot)

        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

    def test_rotation_then_nudge_then_successive_undo(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Owner's full sequence: rotation -> tiny move -> undo, undo, redo, redo.

        Each undo must restore a COHERENT configuration; undoing the nudge must
        not resurrect a relation the rotation itself left broken.
        """
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 400.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)

        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        start_a = QPointF(rect_a.pos())
        start_b = QPointF(rect_b.pos())
        undo_before = len(canvas.command_manager._undo_stack)

        _rotate(canvas, rect_a, 60.0, qtbot)
        rotated_a = rect_a.rotation()
        rotated_b = QPointF(rect_b.pos())
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        # A tiny 1 cm move through the real arrow-key path (Shift = 1 cm).
        QTest.keyClick(
            canvas, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier
        )
        post_move_b = QPointF(rect_b.pos())
        assert len(canvas.command_manager._undo_stack) == undo_before + 2
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        # 1st undo: the move only - relation still satisfied, rotation intact.
        canvas.command_manager.undo()
        assert rect_a.rotation() == pytest.approx(rotated_a, abs=0.01)
        assert rect_b.pos().x() == pytest.approx(rotated_b.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(rotated_b.y(), abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        # 2nd undo: the rotation plus its partner correction.
        canvas.command_manager.undo()
        assert rect_a.rotation() == pytest.approx(0.0, abs=0.01)
        assert rect_a.pos().x() == pytest.approx(start_a.x(), abs=0.01)
        assert rect_a.pos().y() == pytest.approx(start_a.y(), abs=0.01)
        assert rect_b.pos().x() == pytest.approx(start_b.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(start_b.y(), abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        # 3rd undo: the constraint itself (owner's reported ordering).
        assert len(graph.constraints) == 1
        canvas.command_manager.undo()
        assert len(graph.constraints) == 0

        # Redo everything back.
        canvas.command_manager.redo()
        assert len(graph.constraints) == 1
        canvas.command_manager.redo()
        assert rect_a.rotation() == pytest.approx(rotated_a, abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)
        canvas.command_manager.redo()
        assert rect_b.pos().x() == pytest.approx(post_move_b.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(post_move_b.y(), abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)


class TestRotationUndoDiscipline:
    """A rotation is exactly one undo entry - even when the release path is lost."""

    def test_no_op_rotation_registers_nothing(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        rect = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect.setPos(300.0, 300.0)
        canvas.scene().addItem(rect)
        _show(canvas, qtbot)
        canvas.centerOn(rect.mapToScene(rect.rect().center()))
        rect.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        undo_before = canvas.command_manager.undo_depth
        handle = _rotation_handle(rect)
        point = canvas.mapFromScene(handle.scenePos())
        QTest.mousePress(
            canvas.viewport(), Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, point,
        )
        QTest.mouseRelease(
            canvas.viewport(), Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, point,
        )

        assert rect.rotation() == pytest.approx(0.0)
        assert canvas.command_manager.undo_depth == undo_before

    def test_a_release_a_tool_swallows_still_records_the_rotation(
        self, canvas: CanvasView, qtbot: object, monkeypatch: object
    ) -> None:
        """The view's safety net, on the real swallowed-release path, with a partner.

        Before the ordering fix the start tracking was cleared first, so the
        safety-net command lost its partner corrections.
        """
        class _SwallowRelease:
            def mouse_press(self, *_args: object) -> bool:
                return False

            def mouse_move(self, *_args: object) -> bool:
                return False

            def mouse_release(self, *_args: object) -> bool:
                return True

            def paint_foreground(self, *_args: object) -> None:
                """The view paints the active tool's draft (ADR-082)."""

        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)
        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        partner_before = QPointF(rect_b.pos())
        undo_before = canvas.command_manager.undo_depth
        point = _rotate(canvas, rect_a, 45.0, qtbot, release=False)
        # A tool consumes the release before the handle can see it.
        monkeypatch.setattr(  # type: ignore[attr-defined]
            canvas._tool_manager, "_active_tool", _SwallowRelease()
        )
        QTest.mouseRelease(
            canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            point,
        )

        assert canvas.command_manager.undo_depth == undo_before + 1
        assert rect_a.rotation() == pytest.approx(45.0, abs=2.0)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)
        assert rect_b.pos() != partner_before
        canvas.command_manager.undo()
        assert rect_a.rotation() == pytest.approx(0.0, abs=0.01)
        assert rect_b.pos().x() == pytest.approx(partner_before.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(partner_before.y(), abs=0.01)

    def test_lost_release_still_yields_one_undo_entry(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The view's safety net registers the rotation the handle never saw."""
        rect = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect.setPos(300.0, 300.0)
        canvas.scene().addItem(rect)
        _show(canvas, qtbot)
        rect.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        undo_before = canvas.command_manager.undo_depth
        rect.rotation_angle = 42.0
        rect.setRotation(42.0)
        canvas._ensure_rotation_undo(rect, 0.0, undo_before)

        assert canvas.command_manager.undo_depth == undo_before + 1
        canvas.command_manager.undo()
        assert rect.rotation() == pytest.approx(0.0)


class TestRotationPoliciesPreserved:
    """The fix must not reverse established constraint policy."""

    def test_interobject_parallel_refuses_the_rotation(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)
        graph = canvas._canvas_scene.constraint_graph
        graph.add_constraint(
            AnchorRef(rect_a.item_id, AnchorType.EDGE_TOP),
            AnchorRef(rect_b.item_id, AnchorType.EDGE_TOP),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        partner_before = QPointF(rect_b.pos())
        undo_before = canvas.command_manager.undo_depth
        _rotate(canvas, rect_a, 40.0, qtbot)

        assert rect_a.rotation() == pytest.approx(0.0), (
            "an inter-object PARALLEL constraint keeps rotation blocked"
        )
        assert rect_b.pos().x() == pytest.approx(partner_before.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(partner_before.y(), abs=0.01)
        assert canvas.command_manager.undo_depth == undo_before
        assert len(graph.constraints) == 1
        assert canvas._rotating_item is None

    def test_fixed_partner_stays_pinned_and_the_failure_is_real(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """FIXED keeps its meaning: the relation reads violated, not 'corrected'."""
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        canvas.scene().addItem(rect_a)
        canvas.scene().addItem(rect_b)

        target = _distance(rect_a, 1, rect_b, 0)
        graph = canvas._canvas_scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        fixed_ref = AnchorRef(rect_b.item_id, AnchorType.CENTER)
        graph.add_constraint(
            fixed_ref,
            fixed_ref,
            0.0,
            constraint_type=ConstraintType.FIXED,
            target_x=rect_b.pos().x(),
            target_y=rect_b.pos().y(),
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        partner_before = QPointF(rect_b.pos())
        undo_before = canvas.command_manager.undo_depth
        _rotate(canvas, rect_a, 35.0, qtbot)

        assert rect_b.pos().x() == pytest.approx(partner_before.x(), abs=0.01)
        assert rect_b.pos().y() == pytest.approx(partner_before.y(), abs=0.01)
        assert _distance(rect_a, 1, rect_b, 0) != pytest.approx(target, abs=1.0), (
            "a FIXED partner cannot follow, so the relation is genuinely violated"
        )
        assert canvas.command_manager.undo_depth == undo_before + 1
        canvas.command_manager.undo()
        assert rect_a.rotation() == pytest.approx(0.0)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)


@pytest.fixture
def window(qtbot: object, monkeypatch: object, _reset_app_settings: object) -> object:
    """The real application window: #485's workflow through the app's own stack."""
    from PyQt6.QtWidgets import QMessageBox

    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.app.settings import get_settings

    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(  # type: ignore[attr-defined]
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)  # type: ignore[attr-defined]
    yield win
    win._stop_agent_api()


class TestFullApplicationRotationWorkflow:
    """#485's full-application workflow, including save/reload of the result."""

    def test_rotate_then_save_and_reload_keeps_the_relation(
        self, window: object, qtbot: object, tmp_path: object
    ) -> None:
        from open_garden_planner.core import ProjectManager

        canvas = window.canvas_view  # type: ignore[attr-defined]
        scene = window.canvas_scene  # type: ignore[attr-defined]
        rect_a = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_a.setPos(300.0, 300.0)
        rect_b = RectangleItem(0.0, 0.0, 100.0, 100.0)
        rect_b.setPos(800.0, 300.0)
        scene.addItem(rect_a)
        scene.addItem(rect_b)
        a_id, b_id = rect_a.item_id, rect_b.item_id

        target = _distance(rect_a, 1, rect_b, 0)
        graph = scene.constraint_graph
        canvas._execute_constraint_with_solve(
            AddConstraintCommand(
                graph,
                AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
                AnchorRef(rect_b.item_id, AnchorType.CORNER, 0),
                target,
                constraint_type=ConstraintType.DISTANCE,
            )
        )
        _show(canvas, qtbot)
        canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
        rect_a.setSelected(True)
        qtbot.wait(20)  # type: ignore[attr-defined]

        _rotate(canvas, rect_a, 60.0, qtbot)
        assert _distance(rect_a, 1, rect_b, 0) == pytest.approx(target, abs=1.0)

        path = tmp_path / "rotated.ogp"  # type: ignore[operator]
        manager = ProjectManager()
        manager.save(scene, path)
        # load() clears/replaces the scene itself; a manual scene.clear() here
        # would delete the dimension-line items the manager still clears through.
        manager.load(scene, path)

        loaded_a = scene.find_item_by_id(a_id)
        loaded_b = scene.find_item_by_id(b_id)
        assert loaded_a is not None and loaded_b is not None
        assert loaded_a.rotation() == pytest.approx(60.0, abs=2.0)
        assert len(scene.constraint_graph.constraints) == 1
        assert _distance(loaded_a, 1, loaded_b, 0) == pytest.approx(target, abs=1.0)


@pytest.mark.parametrize("gesture_state", [Qt.GestureState.GestureStarted, Qt.GestureState.GestureUpdated])
def test_touch_takeover_commits_rotation_and_partner_as_one_step(canvas, qtbot, gesture_state):
    """#649/#650 integration: a pinch commits a handle without losing its partner."""
    from tests.integration.test_touch_gestures import _send

    rect_a = RectangleItem(0, 0, 100, 100)
    rect_a.setPos(300, 300)
    rect_b = RectangleItem(0, 0, 100, 100)
    rect_b.setPos(800, 300)
    canvas.scene().addItem(rect_a)
    canvas.scene().addItem(rect_b)
    graph = canvas.scene().constraint_graph
    target = _distance(rect_a, 1, rect_b, 0)
    canvas._execute_constraint_with_solve(AddConstraintCommand(
        graph, AnchorRef(rect_a.item_id, AnchorType.CORNER, 1),
        AnchorRef(rect_b.item_id, AnchorType.CORNER, 0), target,
        constraint_type=ConstraintType.DISTANCE,
    ))
    _show(canvas, qtbot)
    canvas.set_touch_gestures_enabled(True)
    canvas.centerOn(rect_a.mapToScene(rect_a.rect().center()))
    rect_a.setSelected(True)
    qtbot.wait(20)
    before = QPointF(rect_b.pos())
    depth = canvas.command_manager.undo_depth
    _rotate(canvas, rect_a, 45, qtbot, release=False)
    after = QPointF(rect_b.pos())
    assert after != before
    center = QPointF(canvas.viewport().rect().center())
    assert _send(canvas, gesture_state, 1, center)
    assert _send(canvas, Qt.GestureState.GestureFinished, 1, center)
    assert canvas.command_manager.undo_depth == depth + 1
    assert canvas._constraint_propagated_starts == {}
    assert canvas._rotating_item is None
    canvas.command_manager.undo()
    assert rect_a.rotation() == pytest.approx(0)
    assert rect_b.pos() == before
    canvas.command_manager.redo()
    assert rect_b.pos() == after
