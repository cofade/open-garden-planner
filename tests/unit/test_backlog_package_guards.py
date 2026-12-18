"""Unit tests covering defensive branches whose `# pragma: no cover` was removed in #1180."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from open_garden_planner.core.agent import site_queries
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.operations import (
    context as op_context_mod,
)
from open_garden_planner.ui.operations import (
    layers as layer_ops,
)
from open_garden_planner.ui.operations import (
    libraries as library_ops,
)
from open_garden_planner.ui.operations import (
    properties as property_ops,
)
from open_garden_planner.ui.operations.context import OpContext


def test_move_items_to_layer_returns_false_when_item_context_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """layers.move_items_to_layer returns False when in_plan_scene is True but context is None."""
    item = SimpleNamespace(layer_id=uuid4())
    monkeypatch.setattr(op_context_mod, "in_plan_scene", lambda _i: True)
    monkeypatch.setattr(op_context_mod, "item_context", lambda *_a, **_kw: None)
    assert layer_ops.move_items_to_layer(None, [item], uuid4()) is False


def test_edit_item_properties_and_plant_details_return_false_without_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """properties.edit_item_properties and edit_plant_details return False when item_context is None."""
    item = SimpleNamespace()
    monkeypatch.setattr(op_context_mod, "in_plan_scene", lambda _i: True)
    monkeypatch.setattr(op_context_mod, "item_context", lambda *_a, **_kw: None)
    assert property_ops.edit_item_properties(None, item, {"name": "X"}) is False
    assert property_ops.edit_plant_details(None, item, {"notes": "Y"}) is False


def test_clean_seed_and_plant_value_reject_unknown_field() -> None:
    """_clean_seed_value and _clean_plant_value raise OperationRefused(unknown_field)."""
    with pytest.raises(OperationRefused) as err:
        library_ops._clean_seed_value("nonexistent_seed_field", "val")
    assert err.value.code == "unknown_field"

    with pytest.raises(OperationRefused) as err:
        library_ops._clean_plant_value("nonexistent_plant_field", "val")
    assert err.value.code == "unknown_field"


def test_add_plant_list_entry_raises_when_store_returns_none() -> None:
    """add_plant_list_entry refuses unknown_list if plant_list_store.add_entry returns None."""
    fake_list = SimpleNamespace(id="list-1", name="Spring", entries=[])
    fake_store = SimpleNamespace(
        get_list=lambda _lid: fake_list,
        add_entry=lambda *_a, **_kw: None,
    )
    ctx = OpContext(SimpleNamespace(_plant_list_manager=fake_store))
    with pytest.raises(OperationRefused) as err:
        library_ops.add_plant_list_entry(
            ctx, list_id="list-1", species_record_data={"common_name": "Basil"}
        )
    assert err.value.code == "unknown_list"


def test_set_object_height_raises_when_snapshot_query_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """set_object_height refuses unknown_id if site_queries.get_object_height returns None."""
    fake_item = SimpleNamespace(
        object_type=ObjectType.HOUSE,
        metadata={},
        layer_id=None,
    )
    fake_cm = SimpleNamespace(execute=lambda _cmd: None)
    fake_pm = SimpleNamespace(snapshot_dict=lambda *_a, **_kw: {})
    ctx = OpContext(
        SimpleNamespace(
            canvas_scene=SimpleNamespace(),
            canvas_view=SimpleNamespace(command_manager=fake_cm),
            _project_manager=fake_pm,
            _sim_clock=SimpleNamespace(plan_date=datetime.date(2026, 6, 15)),
        )
    )
    monkeypatch.setattr(property_ops, "resolve_item", lambda _ctx, _id, **_kw: fake_item)
    monkeypatch.setattr(site_queries, "get_object_height", lambda *_a, **_kw: None)
    with pytest.raises(OperationRefused) as err:
        property_ops.set_object_height(ctx, item_id="abc", height_cm=150.0)
    assert err.value.code == "unknown_id"
