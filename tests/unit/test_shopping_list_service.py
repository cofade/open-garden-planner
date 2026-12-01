"""Unit tests for ShoppingListService (US-12.6)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.shopping_list import (
    ShoppingListCategory,
    ShoppingListItem,
)
from open_garden_planner.models.soil_test import SoilTestRecord
from open_garden_planner.services.shopping_list_service import (
    ShoppingListService,
    aggregate_amendments,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from tests.op_context import standalone_context


def _set_price(service: ShoppingListService, item: object, price: float | None) -> None:
    """Price a row through the operation the dialog and the agent run (one undo step);
    ``ShoppingListService.update_price`` had no production caller and is gone."""
    from open_garden_planner.ui.operations.plan_data import apply_shopping_item

    context = standalone_context(
        scene=service.scene, project_manager=service.project_manager,
        soil_service=service.soil_service,
    )
    if price is None:
        apply_shopping_item(context, item.id, clear_price=True)
    else:
        apply_shopping_item(context, item.id, price=price)

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_scene() -> CanvasScene:
    return CanvasScene(width_cm=5000, height_cm=3000)


def _add_plant(scene: CanvasScene, *, common_name: str, source_id: str | None = None,
               object_type: ObjectType = ObjectType.PERENNIAL,
               spread: float | None = 30.0) -> CircleItem:
    plant = CircleItem(
        center_x=100, center_y=100, radius=20,
        object_type=object_type,
        name=common_name,
    )
    species: dict = {"common_name": common_name}
    if source_id:
        species["source_id"] = source_id
    instance: dict = {}
    if spread is not None:
        instance["current_spread_cm"] = spread
    plant.metadata["plant_species"] = species
    plant.metadata["plant_instance"] = instance
    scene.addItem(plant)
    return plant


# ── ShoppingListItem model ────────────────────────────────────────────────────


class TestShoppingListItem:
    def test_total_cost_none_when_no_price(self) -> None:
        item = ShoppingListItem(
            id="x", category=ShoppingListCategory.PLANTS,
            name="Tomato", quantity=3.0, unit="plants",
        )
        assert item.total_cost is None

    def test_total_cost_multiplies(self) -> None:
        item = ShoppingListItem(
            id="x", category=ShoppingListCategory.PLANTS,
            name="Tomato", quantity=3.0, unit="plants",
            price_each=2.5,
        )
        assert item.total_cost == pytest.approx(7.5)

    def test_export_row_contains_all_fields(self) -> None:
        item = ShoppingListItem(
            id="x", category=ShoppingListCategory.MATERIALS,
            name="Compost", quantity=10.0, unit="kg", price_each=5.0,
            notes="Bed 1",
        )
        row = item.to_export_row()
        assert row["category"] == "materials"
        assert row["price_each"] == 5.0
        assert row["total_cost"] == pytest.approx(50.0)
        assert row["notes"] == "Bed 1"


# ── Plant aggregation ─────────────────────────────────────────────────────────


class TestPlantAggregation:
    def test_groups_plants_by_species_id(self, qtbot) -> None:
        scene = _make_scene()
        for _ in range(3):
            _add_plant(scene, common_name="Tomato", source_id="solanum_lycopersicum")
        _add_plant(scene, common_name="Basil", source_id="ocimum_basilicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        plants = [i for i in svc.build() if i.category is ShoppingListCategory.PLANTS]
        names = {i.name: i.quantity for i in plants}
        assert names == {"Tomato": 3.0, "Basil": 1.0}

    def test_falls_back_to_scientific_name(self, qtbot) -> None:
        scene = _make_scene()
        plant = CircleItem(
            center_x=50, center_y=50, radius=20,
            object_type=ObjectType.SHRUB, name="rose",
        )
        plant.metadata["plant_species"] = {"scientific_name": "Rosa rugosa"}
        scene.addItem(plant)
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        plants = [i for i in svc.build() if i.category is ShoppingListCategory.PLANTS]
        assert len(plants) == 1
        assert plants[0].name == "Rosa rugosa"

    def test_size_descriptor_averages_spread(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t", spread=20.0)
        _add_plant(scene, common_name="Tomato", source_id="t", spread=40.0)
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        plants = [i for i in svc.build() if i.category is ShoppingListCategory.PLANTS]
        assert plants[0].size_descriptor == "~30 cm spread"

    def test_non_plant_items_ignored(self, qtbot) -> None:
        scene = _make_scene()
        bed = RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED)
        scene.addItem(bed)
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = None
        pm = ProjectManager()
        svc = ShoppingListService(scene, soil_service, pm)
        plants = [i for i in svc.build() if i.category is ShoppingListCategory.PLANTS]
        assert plants == []


# ── Seed gap aggregation ──────────────────────────────────────────────────────


class TestSeedGaps:
    def test_species_with_no_packet_becomes_gap(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        seeds = [i for i in svc.build() if i.category is ShoppingListCategory.SEEDS]
        assert len(seeds) == 1
        assert seeds[0].name == "Tomato"
        assert seeds[0].unit == "packet"

    def test_species_with_inventory_packet_no_gap(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="solanum_lycopersicum")
        pm = ProjectManager()
        pm.set_seed_inventory([
            {"species_id": "solanum_lycopersicum", "species_name": "Tomato", "quantity": 10}
        ])
        svc = ShoppingListService(scene, MagicMock(), pm)
        seeds = [i for i in svc.build() if i.category is ShoppingListCategory.SEEDS]
        assert seeds == []


# ── Materials (amendments) ────────────────────────────────────────────────────


class TestMaterialsAggregation:
    def test_aggregates_amendments_across_beds(self, qtbot) -> None:
        scene = _make_scene()
        # Two beds, both deficient with the same low pH so one amendment will
        # apply to both → aggregated quantity sums.
        bed1 = RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED, name="Bed A")
        bed2 = RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED, name="Bed B")
        scene.addItem(bed1)
        scene.addItem(bed2)

        record = SoilTestRecord(date="2026-04-01", ph=5.8, n_level=3, p_level=3, k_level=3)
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = record

        agg = aggregate_amendments(scene, soil_service)
        assert len(agg) == 1
        assert "Bed A" in agg[0].bed_names
        assert "Bed B" in agg[0].bed_names
        assert agg[0].total_g > 0

        pm = ProjectManager()
        svc = ShoppingListService(scene, soil_service, pm)
        materials = [i for i in svc.build() if i.category is ShoppingListCategory.MATERIALS]
        amendments = [m for m in materials if m.id.startswith("amendment:")]
        assert len(amendments) == 1
        # Two 2 m² beds at pH 5.8 push the lime total over 1 kg → auto-promoted.
        assert amendments[0].unit == "kg"


class TestMaterialsKgAutoFormat:
    """Quantities below 1 kg stay in grams; ≥ 1000 g auto-promotes to kg."""

    def test_materials_stay_in_g_below_threshold(self, qtbot) -> None:
        scene = _make_scene()
        # Tiny bed → recommendation comfortably below 1 kg.
        bed = RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED, name="Bed A")
        scene.addItem(bed)

        record = SoilTestRecord(date="2026-04-01", ph=5.8, n_level=3, p_level=3, k_level=3)
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = record

        pm = ProjectManager()
        svc = ShoppingListService(scene, soil_service, pm)
        materials = [i for i in svc.build() if i.category is ShoppingListCategory.MATERIALS]
        amendments = [m for m in materials if m.id.startswith("amendment:")]
        assert amendments, "expected at least one amendment recommendation"
        for mat in amendments:
            assert mat.unit == "g", f"{mat.name} should stay in g below 1 kg ({mat.quantity})"
            assert mat.quantity < 1000.0

    def test_materials_auto_kg_above_threshold(self, qtbot) -> None:
        scene = _make_scene()
        # Large bed → at least one amendment crosses the 1 kg threshold.
        bed = RectangleItem(
            0, 0, 1000, 500, object_type=ObjectType.GARDEN_BED, name="Big Bed"
        )
        scene.addItem(bed)

        record = SoilTestRecord(date="2026-04-01", ph=5.8, n_level=3, p_level=3, k_level=3)
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = record

        pm = ProjectManager()
        svc = ShoppingListService(scene, soil_service, pm)
        materials = [i for i in svc.build() if i.category is ShoppingListCategory.MATERIALS]
        assert materials, "expected at least one material recommendation"
        # The biggest item should be promoted to kg with two-decimal precision.
        kg_items = [m for m in materials if m.unit == "kg"]
        assert kg_items, "expected at least one kg-formatted amendment"
        biggest = max(kg_items, key=lambda m: m.quantity)
        # 1.00–999.99 kg sanity range.
        assert 1.0 <= biggest.quantity < 1000.0
        # Two-decimal rounding (no third decimal place leaking through).
        assert round(biggest.quantity, 2) == biggest.quantity


# ── Price persistence ─────────────────────────────────────────────────────────


class TestPricePersistence:
    def test_a_price_set_through_the_operation_is_stored_and_rebuilt(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant, 2.50)

        assert pm.shopping_list_prices == {plant.id: 2.50}
        # Rebuilding picks up the saved price.
        rebuilt = svc.build()
        plant2 = next(i for i in rebuilt if i.id == plant.id)
        assert plant2.price_each == pytest.approx(2.50)

    def test_clearing_price_removes_entry(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        plant = next(i for i in svc.build() if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant, 2.50)
        _set_price(svc, plant, None)
        assert pm.shopping_list_prices == {}

    def test_zero_price_is_persisted_as_real_value(self, qtbot) -> None:
        """Zero is a valid price (free); only None clears the entry."""
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        plant = next(i for i in svc.build() if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant, 0.0)
        assert pm.shopping_list_prices == {plant.id: 0.0}
        rebuilt = next(i for i in svc.build() if i.id == plant.id)
        assert rebuilt.price_each == 0.0
        assert rebuilt.total_cost == 0.0


# ── Edge cases & robustness ───────────────────────────────────────────────────


class TestEdgeCases:
    def test_plant_with_empty_metadata_does_not_crash(self, qtbot) -> None:
        scene = _make_scene()
        plant = CircleItem(
            center_x=50, center_y=50, radius=20,
            object_type=ObjectType.PERENNIAL, name="orphan",
        )
        # plant_species absent → service falls back to item.name then "Unknown plant"
        scene.addItem(plant)
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        plants = [i for i in svc.build() if i.category is ShoppingListCategory.PLANTS]
        assert len(plants) == 1
        assert plants[0].name == "orphan"

    def test_seed_packet_with_no_keys_is_skipped(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        pm.set_seed_inventory([
            {"quantity": 10},  # neither species_id nor species_name
        ])
        svc = ShoppingListService(scene, MagicMock(), pm)
        seeds = [i for i in svc.build() if i.category is ShoppingListCategory.SEEDS]
        assert len(seeds) == 1  # gap still present

    def test_seed_gap_match_is_case_insensitive(self, qtbot) -> None:
        scene = _make_scene()
        plant = CircleItem(
            center_x=50, center_y=50, radius=20,
            object_type=ObjectType.PERENNIAL, name="Tomato",
        )
        plant.metadata["plant_species"] = {
            "scientific_name": "Solanum lycopersicum",
        }
        scene.addItem(plant)
        pm = ProjectManager()
        pm.set_seed_inventory([
            {"species_id": "  solanum LYCOPERSICUM ", "quantity": 10},
        ])
        svc = ShoppingListService(scene, MagicMock(), pm)
        seeds = [i for i in svc.build() if i.category is ShoppingListCategory.SEEDS]
        assert seeds == []


# ── Orphan price pruning (issue #178) ─────────────────────────────────────────


class TestPricePrune:
    def test_prune_removes_stale_keys(self, qtbot) -> None:
        scene = _make_scene()
        plant = _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant_item = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant_item, 3.00)
        assert pm.shopping_list_prices  # price recorded

        scene.removeItem(plant)  # remove the plant
        svc.prune_stale_prices()

        assert pm.shopping_list_prices == {}

    def test_prune_keeps_prices_for_current_items(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant_item = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant_item, 3.00)
        svc.prune_stale_prices()

        assert pm.shopping_list_prices == {plant_item.id: 3.00}

    def test_prune_does_not_mark_dirty_when_nothing_stale(self, qtbot) -> None:
        scene = _make_scene()
        _add_plant(scene, common_name="Tomato", source_id="t")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant_item = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant_item, 3.00)
        pm.mark_clean()  # reset dirty flag

        svc.prune_stale_prices()  # nothing stale

        assert not pm.is_dirty  # no spurious dirty mark


# ── Soil fill + mulch materials (issue #177) ──────────────────────────────────


def _add_bed(scene: CanvasScene, width: float, height: float,
             name: str = "Bed", object_type: ObjectType = ObjectType.GARDEN_BED) -> RectangleItem:
    bed = RectangleItem(0, 0, width, height, object_type=object_type, name=name)
    scene.addItem(bed)
    return bed


def _no_amendments_soil_service() -> MagicMock:
    """Return a mock SoilService that skips amendment calculation (record=None)."""
    svc = MagicMock()
    svc.get_effective_record.return_value = None
    return svc


class TestSoilFillMaterials:
    def test_soil_fill_default_depth(self, qtbot) -> None:
        """100 cm × 100 cm bed with default 30 cm depth → 1 m² × 0.3 m = 0.3 m³."""
        scene = _make_scene()
        _add_bed(scene, 100, 100)  # 1 m²
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        materials = [i for i in svc.build() if i.category is ShoppingListCategory.MATERIALS]
        soil = next((m for m in materials if m.id == "soil_fill:m3"), None)
        assert soil is not None
        assert soil.unit == "m³"
        assert soil.quantity == pytest.approx(0.3, abs=0.001)

    def test_soil_fill_custom_depth(self, qtbot) -> None:
        """Per-bed soil_depth_cm=50 → 1 m² × 0.5 m = 0.5 m³."""
        scene = _make_scene()
        bed = _add_bed(scene, 100, 100)
        bed.metadata["soil_depth_cm"] = 50
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        soil = next(
            (m for m in svc.build() if m.id == "soil_fill:m3"), None
        )
        assert soil is not None
        assert soil.quantity == pytest.approx(0.5, abs=0.001)

    def test_soil_fill_aggregates_multiple_beds(self, qtbot) -> None:
        """Two 1 m² beds → combined 2 m² × 0.3 m = 0.6 m³ in one row."""
        scene = _make_scene()
        _add_bed(scene, 100, 100, "Bed A")
        _add_bed(scene, 100, 100, "Bed B")
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        soil_rows = [m for m in svc.build() if m.id == "soil_fill:m3"]
        assert len(soil_rows) == 1  # always one aggregate row
        assert soil_rows[0].quantity == pytest.approx(0.6, abs=0.001)

    def test_no_soil_fill_when_no_beds(self, qtbot) -> None:
        scene = _make_scene()
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        soil_rows = [m for m in svc.build() if m.id == "soil_fill:m3"]
        assert soil_rows == []

    def test_soil_fill_price_survives_rebuild(self, qtbot) -> None:
        """Stable item ID means a saved price is reattached on subsequent builds."""
        scene = _make_scene()
        _add_bed(scene, 100, 100)
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        soil = next(m for m in svc.build() if m.id == "soil_fill:m3")
        _set_price(svc, soil, 12.50)
        rebuilt = next(m for m in svc.build() if m.id == "soil_fill:m3")
        assert rebuilt.price_each == pytest.approx(12.50)


class TestMulchMaterials:
    def test_mulch_area_single_bed(self, qtbot) -> None:
        """100 cm × 100 cm bed → 1 m² mulch row."""
        scene = _make_scene()
        _add_bed(scene, 100, 100)
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        mulch = next((m for m in svc.build() if m.id == "mulch:m2"), None)
        assert mulch is not None
        assert mulch.unit == "m²"
        assert mulch.quantity == pytest.approx(1.0, abs=0.01)

    def test_mulch_area_aggregates_beds(self, qtbot) -> None:
        """Two 1 m² beds → 2 m² mulch in one row."""
        scene = _make_scene()
        _add_bed(scene, 100, 100, "A")
        _add_bed(scene, 100, 100, "B")
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        mulch_rows = [m for m in svc.build() if m.id == "mulch:m2"]
        assert len(mulch_rows) == 1
        assert mulch_rows[0].quantity == pytest.approx(2.0, abs=0.01)

    def test_no_mulch_when_no_beds(self, qtbot) -> None:
        scene = _make_scene()
        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        assert [m for m in svc.build() if m.id == "mulch:m2"] == []
