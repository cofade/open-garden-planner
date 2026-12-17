"""Water plants can live on a pond (#947).

A pond is a plant-parent (``is_plant_parent_type``) but not a soil container
(``is_bed_type`` stays false): a water lily or a pond-edge reed placed inside a
pond links to it, moves with it, and unlinks when it leaves — exactly as a plant
in a bed or pot, with no soil readings or soil-mismatch border. These tests drive
the real commands, the real scene, the duplicate operation and the agent's
``set_parent_bed`` operation.
"""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.commands import CreateItemCommand, MoveItemsCommand
from open_garden_planner.core.object_types import ObjectType, is_bed_type, is_plant_parent_type
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.soil_test import SoilTestRecord
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem
from open_garden_planner.ui.operations.editing import duplicate_objects
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from tests.op_context import standalone_context
from tests.operation_calls import call_op


def _pond(
    canvas: CanvasView, x: float = 800.0, y: float = 600.0,
    width: float = 300.0, height: float = 200.0,
) -> PolygonItem:
    vertices = [
        QPointF(x, y),
        QPointF(x + width, y),
        QPointF(x + width, y + height),
        QPointF(x, y + height),
    ]
    pond = PolygonItem(
        vertices, object_type=ObjectType.POND_POOL,
        layer_id=canvas.scene().active_layer.id, name="Pond",
    )
    canvas.command_manager.execute(CreateItemCommand(canvas.scene(), pond, "pond"))
    return pond


def _plant(
    canvas: CanvasView, x: float, y: float, *, species: str = "Water Lily",
    radius: float = 20.0,
) -> CircleItem:
    plant = CircleItem(
        x, y, radius, object_type=ObjectType.PERENNIAL,
        layer_id=canvas.scene().active_layer.id, name=species,
    )
    plant.plant_species = species
    canvas.command_manager.execute(CreateItemCommand(canvas.scene(), plant, "plant"))
    return plant


def _base(canvas: CanvasView, plant: CircleItem) -> float:
    return snapshot_records(canvas.scene())[str(plant.item_id)].transform.base_cm


class TestPondIsAPlantParentNotSoil:
    def test_pond_is_a_plant_parent_but_not_a_soil_container(self) -> None:
        assert is_plant_parent_type(ObjectType.POND_POOL) is True
        assert is_bed_type(ObjectType.POND_POOL) is False

    def test_a_pond_is_a_drop_target_like_a_bed(self, canvas: CanvasView) -> None:
        pond = _pond(canvas)
        found = canvas.scene().find_smallest_bed_containing(QPointF(950.0, 700.0))
        assert found is pond

    def test_a_pond_gets_no_soil_mismatch(self, canvas: CanvasView) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 950.0, 700.0)
        assert lily.parent_bed_id == pond.item_id
        lily.metadata["plant_species"] = {
            "common_name": "Water Lily",
            "scientific_name": "Nymphaea alba",
            "ph_min": 6.0,
            "ph_max": 7.5,
        }
        service = MagicMock()
        service.get_effective_record.return_value = SoilTestRecord(
            date="2026-05-01", ph=5.0
        )
        canvas.set_soil_service(service)
        canvas.refresh_soil_mismatches()
        assert getattr(pond, "_soil_mismatch_level", None) is None


class TestPlantsInAPond:
    def test_a_water_lily_inside_a_pond_floats_on_the_water_surface(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 950.0, 700.0)
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids
        # A ground pond's water stands 1 cm above the ground (#947).
        assert _base(canvas, lily) == pytest.approx(1.0)
        # A raised pond's water is min(6 cm, 25 %) below its rim.
        pond.metadata["object_height_cm"] = 20.0
        assert _base(canvas, lily) == pytest.approx(15.0)

    def test_moving_a_pond_carries_its_plant_and_undoes_in_one_step(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 950.0, 700.0)
        outside = _plant(canvas, 100.0, 100.0, species="Broadleaf Cattail")
        assert outside.parent_bed_id is None
        lily_before = QPointF(lily.scenePos())
        pond_before = QPointF(pond.scenePos())
        outside_before = QPointF(outside.scenePos())
        depth = canvas.command_manager.undo_depth

        canvas.command_manager.execute(MoveItemsCommand([pond], QPointF(180.0, 90.0)))

        assert canvas.command_manager.undo_depth == depth + 1
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids
        assert lily.scenePos() == pytest.approx(lily_before + QPointF(180.0, 90.0))
        assert pond.scenePos() == pytest.approx(pond_before + QPointF(180.0, 90.0))
        assert outside.scenePos() == pytest.approx(outside_before)
        assert outside.parent_bed_id is None

        canvas.command_manager.undo()
        assert lily.scenePos() == pytest.approx(lily_before)
        assert pond.scenePos() == pytest.approx(pond_before)
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids

        canvas.command_manager.redo()
        assert lily.parent_bed_id == pond.item_id
        assert lily.scenePos() == pytest.approx(lily_before + QPointF(180.0, 90.0))

    def test_moving_a_plant_out_of_a_pond_unlinks_it_and_undo_relinks(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 950.0, 700.0)
        assert lily.parent_bed_id == pond.item_id
        before = QPointF(lily.scenePos())

        canvas.command_manager.execute(MoveItemsCommand([lily], QPointF(1500.0, 0.0)))

        assert lily.parent_bed_id is None
        assert lily.item_id not in pond.child_item_ids
        assert lily.scenePos() == pytest.approx(before + QPointF(1500.0, 0.0))

        canvas.command_manager.undo()
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids
        assert lily.scenePos() == pytest.approx(before)

    def test_moving_an_outside_plant_into_a_pond_links_it_and_undo_unlinks(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 200.0, 200.0)
        assert lily.parent_bed_id is None
        before = QPointF(lily.pos())

        canvas.command_manager.execute(MoveItemsCommand([lily], QPointF(750.0, 500.0)))

        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids
        assert lily.pos() == pytest.approx(before + QPointF(750.0, 500.0))

        canvas.command_manager.undo()
        assert lily.parent_bed_id is None
        assert lily.item_id not in pond.child_item_ids
        assert lily.pos() == pytest.approx(before)

    def test_a_reed_at_the_pond_edge_can_stand_alone(self, canvas: CanvasView) -> None:
        pond = _pond(canvas)
        reed = _plant(canvas, 1150.0, 700.0, species="Broadleaf Cattail")
        assert reed.parent_bed_id is None
        assert reed.item_id not in pond.child_item_ids

        canvas.command_manager.execute(MoveItemsCommand([reed], QPointF(-200.0, 0.0)))
        assert reed.parent_bed_id == pond.item_id
        assert reed.item_id in pond.child_item_ids
        canvas.command_manager.undo()
        assert reed.parent_bed_id is None
        assert reed.item_id not in pond.child_item_ids


class TestPondCopiesAndAgentLink:
    def test_duplicating_a_pond_copies_its_plant_and_relinks_it_to_the_copy(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        lily = _plant(canvas, 950.0, 700.0)
        ctx = standalone_context(
            scene=canvas.scene(), project_manager=ProjectManager(),
            command_manager=canvas.command_manager,
        )

        result = duplicate_objects(
            ctx, item_ids=[str(pond.item_id)], dx=1200.0, dy=0.0
        )

        assert result["action"] == "duplicate_objects"
        assert result["count"] == 2, "the pond and its water lily"
        copies = [canvas.scene().find_item_by_id(UUID(item_id))
                  for item_id in result["item_ids"]]
        new_pond = next(item for item in copies if item.object_type is ObjectType.POND_POOL)
        new_lily = next(item for item in copies if item.object_type is ObjectType.PERENNIAL)
        assert new_pond.item_id != pond.item_id
        assert new_lily.item_id != lily.item_id
        assert new_lily.parent_bed_id == new_pond.item_id
        assert new_lily.item_id in new_pond.child_item_ids
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids

        canvas.command_manager.undo()
        assert canvas.scene().find_item_by_id(new_pond.item_id) is None
        assert canvas.scene().find_item_by_id(new_lily.item_id) is None
        assert lily.parent_bed_id == pond.item_id
        assert lily.item_id in pond.child_item_ids

    def test_agent_set_parent_bed_accepts_a_pond_for_a_pond_edge_reed(
        self, canvas: CanvasView
    ) -> None:
        pond = _pond(canvas)
        reed = _plant(canvas, 1200.0, 700.0, species="Broadleaf Cattail")
        assert reed.parent_bed_id is None
        ctx = standalone_context(
            scene=canvas.scene(), project_manager=ProjectManager(),
            command_manager=canvas.command_manager,
        )

        result = call_op(
            ctx, "set_parent_bed",
            item_id=str(reed.item_id), bed_id=str(pond.item_id),
        )

        assert result["new_parent_bed_id"] == str(pond.item_id)
        assert result["link_is_geometric"] is False
        assert reed.parent_bed_id == pond.item_id
        assert reed.item_id in pond.child_item_ids

        canvas.command_manager.undo()
        assert reed.parent_bed_id is None
        assert reed.item_id not in pond.child_item_ids

        result = call_op(
            ctx, "set_parent_bed",
            item_id=str(reed.item_id), bed_id=str(pond.item_id),
        )
        assert result["new_parent_bed_id"] == str(pond.item_id)
        assert reed.parent_bed_id == pond.item_id
