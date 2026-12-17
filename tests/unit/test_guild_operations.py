"""The guild operations: templates and guilds in the plan (#822).

``insert_guild``, ``add_to_guild`` and ``remove_from_guild`` are one undo step each and
refuse before the plan changes; ``save_guild_template`` and the reads touch no undo stack.
Every library lives in a temporary folder (``tests/library_helpers.py``).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.services.species_catalog import offline_catalog
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import guilds as ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.plant_creation import build_species_plant
from tests.library_helpers import Libraries, library_context, make_libraries

APPLE = "apple-guild"


@pytest.fixture
def libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Libraries:
    return make_libraries(tmp_path / "data", monkeypatch)


@pytest.fixture
def ctx(qtbot: Any, libs: Libraries) -> OpContext:
    scene = CanvasScene(width_cm=4000, height_cm=4000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return library_context(
        libs, canvas_scene=scene, canvas_view=view,
        _project_manager=SimpleNamespace(auto_assign_permaculture_layers=False),
    )


def snapshot(ctx: OpContext) -> list[Any]:
    """Every plant's id and guild link, which is all a guild operation may change."""
    return sorted(
        (str(item.item_id), json.dumps(item.metadata.get("guild"), sort_keys=True, default=str))
        for item in ctx.scene.items() if hasattr(item, "item_id")
    )


def refused(code: str, fn: Any, ctx: OpContext, **params: Any) -> str:
    """Call ``fn``; require a refusal with ``code`` that changed nothing at all."""
    before, depth = snapshot(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as caught:
        fn(ctx, **params)
    assert caught.value.code == code, (caught.value.code, str(caught.value))
    assert snapshot(ctx) == before, "a refusal changed the plan"
    assert ctx.command_manager.undo_depth == depth, "a refusal pushed an undo step"
    return str(caught.value)


def insert(ctx: OpContext, name: str = "Orchard", x: float = 1500.0, y: float = 1500.0) -> dict[str, Any]:
    return ops.insert_guild(ctx, template_id=APPLE, name=name, x=x, y=y)


def a_plant(ctx: OpContext, x: float = 800.0, y: float = 800.0, key: str = "solanum lycopersicum") -> Any:
    species = offline_catalog()[key]
    item = build_species_plant(ctx.scene, QPointF(x, y), species)
    ctx.scene.addItem(item)
    return item


# -- declarations ---------------------------------------------------------------------


def test_declarations() -> None:
    specs = {name: OPERATIONS[name] for name in (
        "list_guild_templates", "save_guild_template", "list_guilds", "insert_guild",
        "add_to_guild", "remove_from_guild")}
    assert {n: (s.domain, s.effect, s.gate, s.undo) for n, s in specs.items()} == {
        "list_guild_templates": ("guilds", "read", "write_token", "not_undoable"),
        "save_guild_template": ("guilds", "app_data", "write_token", "not_undoable"),
        "list_guilds": ("guilds", "read", "open", "not_undoable"),
        "insert_guild": ("guilds", "plan_write", "write_token", "one_step"),
        "add_to_guild": ("guilds", "plan_write", "write_token", "one_step"),
        "remove_from_guild": ("guilds", "plan_write", "write_token", "one_step"),
    }


# -- insert_guild ---------------------------------------------------------------------


def test_insert_is_one_undo_step_and_undo_removes_every_plant(ctx: OpContext) -> None:
    before = snapshot(ctx)
    depth = ctx.command_manager.undo_depth
    result = insert(ctx)
    assert ctx.command_manager.undo_depth == depth + 1
    assert result["action"] == "insert_guild" and len(result["item_ids"]) == 4
    assert result["undo_description"] == "Insert guild"
    guild = ops.list_guilds(ctx)["guilds"][0]
    assert guild["guild_id"] == result["guild_id"] and guild["complete"] is True
    assert guild["name"] == "Orchard" and guild["template_id"] == APPLE
    assert [m["role"] for m in guild["members"]][0] == "centre"
    assert len(guild["members"]) == 4 and guild["missing"] == {}
    assert guild["centre"] == pytest.approx([1500.0, 1500.0], abs=0.5)
    ctx.command_manager.undo()
    assert snapshot(ctx) == before
    assert ops.list_guilds(ctx) == {"guilds": []}
    ctx.command_manager.redo()
    assert len(ops.list_guilds(ctx)["guilds"][0]["members"]) == 4


def test_a_member_species_can_be_chosen_and_a_name_works(ctx: OpContext) -> None:
    catalog = offline_catalog()
    fixer = next(k for k, v in catalog.items()
                 if "nitrogen_fixer" in v.get("functions", []) and k != "phaseolus coccineus")
    result = ops.insert_guild(ctx, template_id=APPLE, name="Mixed", x=1500, y=1500,
                              selections={"nitrogen_fixer": fixer})
    members = {m["item_id"]: m for m in ops.list_guilds(ctx)["guilds"][0]["members"]}
    assert fixer in {members[i]["species_key"] for i in result["item_ids"]}


def test_an_existing_plant_can_be_the_centre(ctx: OpContext) -> None:
    centre = a_plant(ctx, 2000, 2000, "malus domestica")
    result = ops.insert_guild(ctx, template_id=APPLE, name="Mine",
                              existing_centre_id=str(centre.item_id))
    assert len(result["item_ids"]) == 4 and result["item_ids"][0] == str(centre.item_id)
    assert centre.metadata["guild"]["role"] == "centre"
    ctx.command_manager.undo()
    assert "guild" not in centre.metadata and centre.scene() is ctx.scene


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"template_id": "nope", "name": "X", "x": 1500, "y": 1500}, "unknown_template"),
        ({"template_id": APPLE, "name": "  ", "x": 1500, "y": 1500}, "name"),
        ({"template_id": APPLE, "name": "X"}, "position_required"),
        ({"template_id": APPLE, "name": "X", "x": "a", "y": 1}, "not_a_number"),
        ({"template_id": APPLE, "name": "X", "x": float("nan"), "y": 1}, "not_a_number"),
        ({"template_id": APPLE, "name": "X", "x": 5, "y": 5}, "bounds"),
        ({"template_id": APPLE, "name": "X", "x": 1500, "y": 1500, "centre_species": "zzz"},
         "unresolved_centre"),
        ({"template_id": APPLE, "name": "X", "x": 1500, "y": 1500,
          "selections": {"nitrogen_fixer": "malus domestica"}}, "member_function"),
        ({"template_id": APPLE, "name": "X", "x": 1500, "y": 1500,
          "selections": {"ground_cover": "zzz"}}, "unresolved"),
        ({"template_id": APPLE, "name": "X", "x": 1500, "y": 1500, "selections": ["a"]},
         "invalid_selections"),
        ({"template_id": APPLE, "name": "X", "existing_centre_id": "not-a-uuid"}, "invalid_id"),
        ({"template_id": APPLE, "name": "X",
          "existing_centre_id": "00000000-0000-0000-0000-000000000000"}, "unknown_object"),
    ],
)
def test_insert_refuses_before_the_plan_changes(
    ctx: OpContext, params: dict[str, Any], code: str
) -> None:
    refused(code, ops.insert_guild, ctx, **params)


def test_insert_refuses_a_centre_that_is_not_a_plant_or_is_taken(ctx: OpContext) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    rect = RectangleItem(100, 100, 100, 100, object_type=ObjectType.GENERIC_RECTANGLE)
    ctx.scene.addItem(rect)
    refused("centre", ops.insert_guild, ctx, template_id=APPLE, name="X",
            existing_centre_id=str(rect.item_id))
    insert(ctx)
    taken = next(m for m in ops.list_guilds(ctx)["guilds"][0]["members"] if m["role"] == "centre")
    refused("occupied", ops.insert_guild, ctx, template_id=APPLE, name="Y",
            existing_centre_id=taken["item_id"])


def test_a_locked_layer_refuses_the_whole_insert(ctx: OpContext) -> None:
    for layer in ctx.scene.layers:
        layer.locked = True
    text = refused("layer", ops.insert_guild, ctx, template_id=APPLE, name="X", x=1500, y=1500)
    assert "unlock" in text.lower()


# -- add_to_guild / remove_from_guild ---------------------------------------------------


def test_a_plant_joins_and_leaves_a_guild_in_one_step_each(ctx: OpContext) -> None:
    guild_id = insert(ctx)["guild_id"]
    extra = a_plant(ctx)
    before = snapshot(ctx)
    depth = ctx.command_manager.undo_depth
    result = ops.add_to_guild(ctx, item_id=str(extra.item_id), guild_id=guild_id, role="windbreak")
    assert ctx.command_manager.undo_depth == depth + 1
    assert extra.metadata["guild"] == {"guild_id": guild_id, "role": "windbreak"}
    assert result["item_ids"] == [str(extra.item_id)] and result["dissolved_guild_id"] is None
    ctx.command_manager.undo()
    assert snapshot(ctx) == before
    ctx.command_manager.redo()
    removal = ops.remove_from_guild(ctx, item_id=str(extra.item_id))
    assert ctx.command_manager.undo_depth == depth + 2
    assert "guild" not in extra.metadata and removal["dissolved_guild_id"] is None
    ctx.command_manager.undo()
    assert extra.metadata["guild"]["role"] == "windbreak"


def test_a_centre_added_to_another_guild_dissolves_its_own_in_the_same_step(ctx: OpContext) -> None:
    first = insert(ctx, "A", 1000, 1000)
    second = insert(ctx, "B", 3000, 3000)
    centre = next(m for m in ops.list_guilds(ctx)["guilds"] if m["guild_id"] == second["guild_id"]
                  )["centre_id"]
    before = snapshot(ctx)
    depth = ctx.command_manager.undo_depth
    result = ops.add_to_guild(ctx, item_id=centre, guild_id=first["guild_id"], role="medicinal")
    assert ctx.command_manager.undo_depth == depth + 1
    assert result["dissolved_guild_id"] == second["guild_id"]
    guilds = {g["guild_id"]: g for g in ops.list_guilds(ctx)["guilds"]}
    assert set(guilds) == {first["guild_id"]}
    ctx.command_manager.undo()
    assert snapshot(ctx) == before, "one undo restores the dissolved guild"


def test_removing_a_centre_dissolves_the_guild_in_one_step(ctx: OpContext) -> None:
    made = insert(ctx)
    centre = made["item_ids"][0]
    before = snapshot(ctx)
    depth = ctx.command_manager.undo_depth
    result = ops.remove_from_guild(ctx, item_id=centre)
    assert ctx.command_manager.undo_depth == depth + 1
    assert result["dissolved_guild_id"] == made["guild_id"] and len(result["item_ids"]) == 4
    assert ops.list_guilds(ctx) == {"guilds": []}
    ctx.command_manager.undo()
    assert snapshot(ctx) == before


def test_membership_refusals_change_nothing(ctx: OpContext) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    made = insert(ctx)
    guild_id, centre = made["guild_id"], made["item_ids"][0]
    extra = a_plant(ctx)
    rect = RectangleItem(100, 100, 100, 100, object_type=ObjectType.GENERIC_RECTANGLE)
    ctx.scene.addItem(rect)
    refused("invalid_id", ops.add_to_guild, ctx, item_id="x", guild_id=guild_id, role="windbreak")
    refused("unknown_object", ops.add_to_guild, ctx,
            item_id="00000000-0000-0000-0000-000000000000", guild_id=guild_id, role="windbreak")
    refused("not_a_plant", ops.add_to_guild, ctx, item_id=str(rect.item_id), guild_id=guild_id,
            role="windbreak")
    refused("unknown_guild", ops.add_to_guild, ctx, item_id=str(extra.item_id), guild_id="nope",
            role="windbreak")
    text = refused("invalid_role", ops.add_to_guild, ctx, item_id=str(extra.item_id),
                   guild_id=guild_id, role="flying")
    assert "nitrogen_fixer" in text
    refused("invalid_role", ops.add_to_guild, ctx, item_id=str(extra.item_id), guild_id=guild_id,
            role="centre")
    refused("own_guild", ops.add_to_guild, ctx, item_id=centre, guild_id=guild_id, role="dye")
    ops.add_to_guild(ctx, item_id=str(extra.item_id), guild_id=guild_id, role="dye")
    refused("unchanged", ops.add_to_guild, ctx, item_id=str(extra.item_id), guild_id=guild_id,
            role="dye")
    refused("not_in_guild", ops.remove_from_guild, ctx, item_id=str(a_plant(ctx, 600, 600).item_id))
    refused("not_a_plant", ops.remove_from_guild, ctx, item_id=str(rect.item_id))
    refused("invalid_id", ops.remove_from_guild, ctx, item_id="x")


def test_membership_works_on_a_plant_on_a_locked_layer_as_the_menu_does(ctx: OpContext) -> None:
    """The right-click entries never checked the lock: a guild link is metadata."""
    guild_id = insert(ctx)["guild_id"]
    extra = a_plant(ctx)
    layer = ctx.scene.get_layer_by_id(extra.layer_id)
    layer.locked = True
    ops.add_to_guild(ctx, item_id=str(extra.item_id), guild_id=guild_id, role="dye")
    assert extra.metadata["guild"]["role"] == "dye"


# -- templates -----------------------------------------------------------------------


def _template(**changes: Any) -> dict[str, Any]:
    template = {
        "id": "my-guild", "version": 1, "name": "Mine", "description": "d",
        "centre": "malus domestica",
        "roles": [{"function": "nitrogen_fixer", "count_min": 2, "ring_radius_cm": 80,
                   "suggested_species": ["phaseolus coccineus"]}],
        "license": "CC0-1.0", "attribution": "me", "sources": [], "name_de": "", "description_de": "",
    }
    template.update(changes)
    return template


def test_templates_are_listed_with_their_origin(ctx: OpContext, libs: Libraries) -> None:
    listed = ops.list_guild_templates(ctx)
    assert {t["template_id"]: t["bundled"] for t in listed["templates"]} == {
        APPLE: True, "three-sisters-mound": True, "walnut-tolerant-guild": True}
    assert listed["errors"] == []
    ops.save_guild_template(ctx, template=_template())
    (libs.guilds.user_dir / "broken.json").write_text("{not json", encoding="utf-8")
    listed = ops.list_guild_templates(ctx)
    mine = next(t for t in listed["templates"] if t["template_id"] == "my-guild")
    assert mine["bundled"] is False and mine["roles"][0]["count_min"] == 2
    assert [e["file"] for e in listed["errors"]] == ["broken.json"]
    assert str(libs.root) not in json.dumps(listed)


def test_save_writes_a_user_file_and_replaces_only_on_request(ctx: OpContext, libs: Libraries) -> None:
    ops.save_guild_template(ctx, template=_template())
    saved = json.loads((libs.guilds.user_dir / "my-guild.json").read_text(encoding="utf-8"))
    assert saved["name"] == "Mine" and saved["roles"][0]["count_min"] == 2
    assert ctx.command_manager.undo_depth == 0, "a template is no undo step"
    refused_before = libs.state()
    with pytest.raises(OperationRefused) as caught:
        ops.save_guild_template(ctx, template=_template(name="Other"))
    assert caught.value.code == "template_exists" and libs.state() == refused_before
    ops.save_guild_template(ctx, template=_template(name="Other", version=2), replace_existing=True)
    again = json.loads((libs.guilds.user_dir / "my-guild.json").read_text(encoding="utf-8"))
    assert (again["name"], again["version"]) == ("Other", 2)
    # the new template is insertable at once
    assert ops.insert_guild(ctx, template_id="my-guild", name="Mine", x=1500, y=1500)["item_ids"]


def test_a_new_template_saved_with_replace_existing_is_saved_not_replaced(
    ctx: OpContext, libs: Libraries
) -> None:
    """The detail was computed after the save, so a NEW template saved with
    replace_existing=True was reported as 'replaced'."""
    first = ops.save_guild_template(ctx, template=_template(), replace_existing=True)
    assert first["detail"] == "saved"
    second = ops.save_guild_template(ctx, template=_template(version=2), replace_existing=True)
    assert second["detail"] == "replaced"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"id": APPLE}, "bundled_template"),
        ({"id": "has space"}, "id"),
        ({"version": 0}, "version"),
        ({"name": ""}, "field"),
        ({"centre": "no such species"}, "unresolved_centre"),
        ({"centre": "function:flying"}, "function"),
        ({"roles": [{"function": "nitrogen_fixer", "count_min": 0, "ring_radius_cm": 80,
                     "suggested_species": ["phaseolus coccineus"]}]}, "count"),
        ({"roles": [{"function": "nitrogen_fixer", "count_min": 1, "ring_radius_cm": -3,
                     "suggested_species": ["phaseolus coccineus"]}]}, "radius"),
        ({"roles": [{"function": "flying", "count_min": 1, "ring_radius_cm": 3,
                     "suggested_species": ["phaseolus coccineus"]}]}, "function"),
        ({"roles": [{"function": "nitrogen_fixer", "count_min": 1, "ring_radius_cm": 3,
                     "suggested_species": []}]}, "unresolved"),
        ({"roles": [{"function": "nitrogen_fixer", "count_min": 1, "ring_radius_cm": 3,
                     "suggested_species": ["malus domestica"]}]}, "member_function"),
        ({"roles": [{"function": "nitrogen_fixer", "count_min": 1, "ring_radius_cm": 3,
                     "suggested_species": ["no such species"]}]}, "member_function"),
        ({"roles": "oops"}, "roles"),
        ({"roles": [5]}, "invalid_template"),
    ],
)
def test_a_bad_template_is_refused_and_no_file_is_written(
    ctx: OpContext, libs: Libraries, changes: dict[str, Any], code: str
) -> None:
    before = libs.state()
    with pytest.raises(OperationRefused) as caught:
        ops.save_guild_template(ctx, template=_template(**changes))
    assert caught.value.code == code, (caught.value.code, str(caught.value))
    assert libs.state() == before


def test_a_template_that_is_not_a_dict_is_refused(ctx: OpContext, libs: Libraries) -> None:
    for bad in (None, [], "x", 5):
        with pytest.raises(OperationRefused):
            ops.save_guild_template(ctx, template=bad)  # type: ignore[arg-type]


def test_a_template_file_error_never_names_a_folder_on_disk(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs.guilds.user_dir.mkdir(parents=True, exist_ok=True)
    (libs.guilds.user_dir / "locked.json").write_text("{}", encoding="utf-8")
    real_read_text = Path.read_text

    def unreadable(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name == "locked.json":
            raise PermissionError(13, "Permission denied", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", unreadable)
    listed = ops.list_guild_templates(ctx)
    [error] = listed["errors"]
    assert error["file"] == "locked.json" and "Permission denied" in error["reason"]
    assert str(libs.root) not in json.dumps(listed)
