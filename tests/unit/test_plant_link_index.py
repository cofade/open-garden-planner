"""One answer for a duplicate id across the link lookups (round-8 review of #832).

A plan can carry two items with one id (a hand-edited or a damaged file). The batch
id indexes the bed-link decisions use (``commands._garden_index``,
``CanvasScene.plant_link_context().by_id``) must resolve it to the same item as
``find_item_by_id`` does, the FIRST one ``scene.items()`` yields, or a reconcile and
the rest of the app would follow the same link to different beds.
"""

from __future__ import annotations

from typing import Any

from open_garden_planner.core.commands import _garden_index
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import RectangleItem


def test_a_duplicate_id_resolves_to_one_item_everywhere(qtbot: Any) -> None:
    scene = CanvasScene(width_cm=2000, height_cm=2000)
    first = RectangleItem(x=0.0, y=0.0, width=100.0, height=100.0,
                          object_type=ObjectType.GARDEN_BED)
    second = RectangleItem(x=500.0, y=0.0, width=100.0, height=100.0,
                           object_type=ObjectType.RAISED_BED)
    second._item_id = first.item_id  # the duplicate
    scene.addItem(first)
    scene.addItem(second)
    first.setZValue(second.zValue() + 10.0)  # distinct order: first and last differ
    order = [item for item in scene.items() if getattr(item, "item_id", None) == first.item_id]
    assert len(order) == 2 and order[0] is not order[-1]

    found = scene.find_item_by_id(first.item_id)
    assert found is order[0]
    assert _garden_index(scene)[first.item_id] is found
    assert scene.plant_link_context().by_id[first.item_id] is found
