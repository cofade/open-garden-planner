"""Gallery exposure for the #947 water plants and the #1223 date palm.

The manual test of the package found all three species missing from the
toolbar picker: the gallery keeps its species lists by hand, and the new
catalog records had no gallery entry. These tests pin the picker entries
(German search in the tree and flower dropdowns), the gallery drop through
the real ``dropEvent``, the pond link of a floating water lily and the 2D/3D
sprite both views build.
"""

from __future__ import annotations

from datetime import date

import pytest
from PyQt6.QtCore import QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent

from open_garden_planner.core import plant_renderer
from open_garden_planner.core.commands import CreateItemCommand
from open_garden_planner.core.i18n import load_translator
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_art import SpriteRef
from open_garden_planner.core.scene3d.builders.plants import plant_sprite
from open_garden_planner.services.bundled_species_db import lookup_species
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem
from open_garden_planner.ui.plant_region_state import plant_region_state
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from open_garden_planner.ui.widgets.category_toolbar import CategoryToolbar
from open_garden_planner.ui.widgets.gallery_data import (
    GalleryItem,
    all_items,
    build_toolbar_categories,
)

JUNE = date(2026, 6, 21)


def _entries() -> dict[str, GalleryItem]:
    return {
        item.species: item
        for item in all_items(build_toolbar_categories())
        if item.species
    }


def _drop(view: CanvasView, entry: GalleryItem, at: QPointF) -> CircleItem:
    data = f"gallery:{entry.tool_type.name}"
    if entry.species:
        data += f":species={entry.species}"
    if entry.plant_category:
        data += f":category={entry.plant_category.name}"
    before = {id(item) for item in view.scene().items()}
    mime = QMimeData()
    mime.setText(data)
    view.dropEvent(QDropEvent(
        QPointF(view.mapFromScene(at)), Qt.DropAction.CopyAction, mime,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    new = [item for item in view.scene().items()
           if isinstance(item, CircleItem) and id(item) not in before]
    assert len(new) == 1
    return new[0]


def _drawn(item: CircleItem) -> SpriteRef:
    path = plant_renderer._resolve_svg_path(
        item.object_type, item.plant_species, item.plant_category)
    assert path is not None
    return SpriteRef(path.parent.name, path.stem)


def _pond(canvas: CanvasView) -> PolygonItem:
    vertices = [
        QPointF(700.0, 500.0), QPointF(1100.0, 500.0),
        QPointF(1100.0, 800.0), QPointF(700.0, 800.0),
    ]
    pond = PolygonItem(
        vertices, object_type=ObjectType.POND_POOL,
        layer_id=canvas.scene().active_layer.id, name="Pond",
    )
    canvas.command_manager.execute(CreateItemCommand(canvas.scene(), pond, "pond"))
    return pond


def test_the_german_picker_finds_the_water_plants_and_date_palm(qtbot, qapp) -> None:
    """The owner searched the Bäume and Blumen & Stauden pickers in German."""
    plant_region_state.reset()
    assert load_translator(qapp, "de")
    try:
        toolbar = CategoryToolbar()
        qtbot.addWidget(toolbar)
        toolbar.show()
        cases = (
            ("tree", "Dattel", "Dattelpalme", "date palm", "Phoenix dactylifera"),
            ("flower", "Seerose", "Weiße Seerose", "water lily", "Nymphaea alba"),
            ("flower", "Rohrkolben", "Breitblättriger Rohrkolben",
             "broadleaf cattail", "Typha latifolia"),
        )
        for icon_name, query, label, species, scientific in cases:
            index = next(
                i for i, category in enumerate(toolbar._categories)
                if category.icon_name == icon_name
            )
            anchor = toolbar._category_buttons[index]
            dropdown = toolbar._category_dropdowns[index]
            qtbot.mouseClick(anchor, Qt.MouseButton.LeftButton)
            dropdown._search_box.setText(query)
            matches = [button for button in dropdown._buttons if button.isVisible()]
            assert [button.item.name for button in matches] == [label]
            [button] = matches
            assert button.item.species == species
            assert button.item.thumbnail is not None and not button.item.thumbnail.isNull()
            with qtbot.waitSignal(toolbar.item_selected) as selected:
                qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
            chosen = selected.args[0]
            assert (chosen.name, chosen.species) == (label, species)
            record = lookup_species(chosen.species)
            assert record is not None and record["scientific_name"] == scientific
    finally:
        load_translator(qapp, "en")
        plant_region_state.reset()


def test_gallery_drops_link_the_water_lily_to_the_pond(canvas: CanvasView) -> None:
    entries = _entries()
    pond = _pond(canvas)

    lily = _drop(canvas, entries["water lily"], QPointF(900.0, 650.0))
    species = lily.metadata["plant_species"]
    assert species["scientific_name"] == "Nymphaea alba"
    assert species["data_source"] == "bundled"
    assert lily.parent_bed_id == pond.item_id
    assert lily.item_id in pond.child_item_ids
    assert _drawn(lily) == SpriteRef("species", "water_lily")
    record = snapshot_records(canvas.scene(), JUNE)[str(lily.item_id)]
    assert record.transform.base_cm == pytest.approx(1.0)
    assert plant_sprite(record) == SpriteRef("species", "water_lily")

    cattail = _drop(canvas, entries["broadleaf cattail"], QPointF(1300.0, 650.0))
    reed = cattail.metadata["plant_species"]
    assert reed["scientific_name"] == "Typha latifolia"
    assert reed["data_source"] == "bundled"
    assert cattail.parent_bed_id is None
    assert _drawn(cattail) == SpriteRef("species", "cattail")
    reed_record = snapshot_records(canvas.scene(), JUNE)[str(cattail.item_id)]
    assert plant_sprite(reed_record) == SpriteRef("species", "cattail")


def test_gallery_drop_plants_the_date_palm_as_a_tree(canvas: CanvasView) -> None:
    entry = _entries()["date palm"]
    assert entry.object_type is ObjectType.TREE
    palm = _drop(canvas, entry, QPointF(2500.0, 1500.0))
    species = palm.metadata["plant_species"]
    assert species["scientific_name"] == "Phoenix dactylifera"
    assert species["data_source"] == "bundled"
    assert palm.radius == pytest.approx(species["max_spread_cm"] / 2.0)
    assert _drawn(palm) == SpriteRef("categories", "palm")
    record = snapshot_records(canvas.scene(), JUNE)[str(palm.item_id)]
    assert record.height_cm == pytest.approx(3050.0)
    assert plant_sprite(record) == SpriteRef("categories", "palm")
