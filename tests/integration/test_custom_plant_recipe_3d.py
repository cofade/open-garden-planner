"""Custom 3D plant recipes end to end: command, snapshot, forge worker, files, MCP tools."""

from __future__ import annotations

import asyncio
import datetime
import json
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.phenology import evaluate_phenology
from open_garden_planner.core.plant_forge import ForgeCache
from open_garden_planner.core.scene3d import PARAM_TRAITS3D_OVERRIDE
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services import plant_library as plant_library_module
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from tests.agent_api_helpers import start_server

TOKEN = "recipe-transport-token-abcdef123456"
OAK = "Quercus robur"
V_FORK: dict[str, Any] = {
    "crown": {"shape": "vase", "lobe_bias_az_deg": 225.0, "lobe_bias_strength": 0.25},
    "branching": {"basal_stems": 2, "fork_height_share": 0.18, "fork_spread_deg": 34.0},
}
BUSH: dict[str, Any] = {"archetype": "mound", "branching": {"basal_stems": 3}}


@pytest.fixture()
def app(qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        GardenPlannerApp, "_confirm_discard_changes", lambda _self: True, raising=False
    )
    # An isolated custom plant library: never the user's real one.
    library = plant_library_module.PlantLibrary.__new__(plant_library_module.PlantLibrary)
    library._plants = {}  # type: ignore[attr-defined]
    library._library_path = tmp_path / "custom_plants.json"  # type: ignore[attr-defined]
    monkeypatch.setattr(plant_library_module, "_library_instance", library)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


def _run(win: Any, operation: str, **params: Any) -> Any:
    """Run an operation as the Agent API does (the host's dispatcher, inline on the main thread)."""
    return win._agent_host.dispatch(operation, params)


def _set_recipe(win: Any, item_id: str, recipe: Any, target: str) -> Any:
    return _run(win, "set_plant_recipe", item_id=item_id, recipe=recipe, target=target)


def _tree(win: Any, species: str | None = OAK) -> Any:
    item = CircleItem(300, 300, 150, object_type=ObjectType.TREE)
    win.canvas_scene.addItem(item)
    if species is not None:
        _run(win, "set_species", item_id=str(item.item_id), species=species, apply_database_size=True)
    return item


def _record(win: Any, item: Any) -> Any:
    return snapshot_records(win.canvas_scene)[str(item.item_id)]


def _depth(win: Any) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


class _Sink:
    """The slice of ``EngineSink`` the forge worker drives."""

    def __init__(self) -> None:
        self.geometry: dict[str, tuple[Any, ...]] = {}
        self.replaced = 0

    def begin(self) -> None: ...
    def commit(self) -> None: ...

    def replace_geometry(self, item_id: str, parts: Any) -> None:
        self.geometry[item_id] = tuple(parts)
        self.replaced += 1


def _bytes(parts: Any) -> bytes:
    return b"".join(np.ascontiguousarray(p.mesh.positions).tobytes() for p in parts)


def test_camera_scoring_does_not_reparse_the_recipe_for_flowers_on_wood(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1215 item 3: ``flowers_on_wood`` is not an override field."""
    from open_garden_planner.ui.view3d import forge_worker as worker_module

    item = _tree(app)
    record = _record(app, item)

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("camera scoring re-parsed the recipe")

    monkeypatch.setattr(worker_module, "recipe_traits", refuse)
    assert isinstance(worker_module.ForgeWorker._blossoms_on_wood(record), bool)


# --- the command ---------------------------------------------------------------------


def test_setting_a_recipe_is_one_undo_step_that_the_snapshot_sees(app: Any) -> None:
    item = _tree(app)
    before_record = _record(app, item)
    assert PARAM_TRAITS3D_OVERRIDE not in before_record.params
    depth = _depth(app)

    result = _set_recipe(app, str(item.item_id), V_FORK, "instance")

    assert _depth(app) == depth + 1
    assert result["action"] == "set_plant_recipe" and result["undo_description"]
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK
    record = _record(app, item)
    assert json.loads(record.params[PARAM_TRAITS3D_OVERRIDE]) == V_FORK
    assert record.geometry_sig != before_record.geometry_sig  # the plant must be re-forged
    assert record.same_ground_geometry(before_record)  # ... but no ground tile is repainted

    app.canvas_view.command_manager.undo()
    assert "traits3d_override" not in item.metadata.get("plant_instance", {})
    assert _record(app, item).geometry_sig == before_record.geometry_sig
    app.canvas_view.command_manager.redo()
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK


def test_clearing_and_noops(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    with pytest.raises(ValueError, match="nothing to change"):
        _set_recipe(app, pid, None, "instance")  # nothing to clear
    _set_recipe(app, pid, V_FORK, "instance")
    depth = _depth(app)
    with pytest.raises(ValueError, match="nothing to change"):
        _set_recipe(app, pid, dict(V_FORK), "instance")
    assert _depth(app) == depth
    _set_recipe(app, pid, None, "instance")
    assert "traits3d_override" not in item.metadata["plant_instance"]
    assert PARAM_TRAITS3D_OVERRIDE not in _record(app, item).params


@pytest.mark.parametrize(
    "bad",
    [
        {"archetype": "bogus"},
        {"crown": {"droop": float("nan")}},
        {"crown": {"droop": True}},
        {"branching": {"basal_stems": 9}},
        {"unknown": 1},
        "text",
    ],
)
def test_an_invalid_recipe_leaves_the_plan_and_the_undo_stack_alone(app: Any, bad: Any) -> None:
    item = _tree(app)
    depth = _depth(app)
    with pytest.raises(ValueError):
        _set_recipe(app, str(item.item_id), bad, "instance")
    assert _depth(app) == depth
    assert "traits3d_override" not in (item.metadata.get("plant_instance") or {})


def test_non_plants_locked_layers_and_bad_targets_are_refused(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    bed = RectangleItem(0, 0, 200, 100)
    bed.object_type = ObjectType.RAISED_BED
    app.canvas_scene.addItem(bed)
    with pytest.raises(ValueError, match="not a plant"):
        _set_recipe(app, str(bed.item_id), V_FORK, "instance")
    with pytest.raises(ValueError, match="target"):
        _set_recipe(app, pid, V_FORK, "everywhere")
    with pytest.raises(ValueError, match="valid object id"):
        _set_recipe(app, "not-a-uuid", V_FORK, "instance")

    layer = app.canvas_scene.layers[0]
    item.layer_id = layer.id
    layer.locked = True
    try:
        with pytest.raises(ValueError, match="locked"):
            _set_recipe(app, pid, V_FORK, "instance")
    finally:
        layer.locked = False
    assert "traits3d_override" not in (item.metadata.get("plant_instance") or {})


def test_species_target_needs_a_species_and_layers_under_the_specimen(app: Any) -> None:
    bare = _tree(app, species=None)
    with pytest.raises(ValueError, match="species"):
        _set_recipe(app, str(bare.item_id), V_FORK, "species")

    item = _tree(app)
    pid = str(item.item_id)
    _set_recipe(app, pid, {"crown": {"droop": 0.6, "shape": "weeping"}}, "species")
    assert item.metadata["plant_species"]["traits3d_override"]["crown"]["droop"] == 0.6
    _set_recipe(app, pid, {"crown": {"droop": 0.1}, "deciduous": False}, "instance")
    layered = json.loads(_record(app, item).params[PARAM_TRAITS3D_OVERRIDE])
    # the specimen wins field by field; the species still supplies what it did not override
    assert layered == {"crown": {"droop": 0.1, "shape": "weeping"}, "deciduous": False}


def test_library_target_mirrors_into_the_custom_library_in_one_undo_step(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    with pytest.raises(ValueError, match="custom plant"):
        _set_recipe(app, pid, BUSH, "library")  # not in the library yet

    plant = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    plant_id = library.add_plant(plant)
    depth = _depth(app)
    _set_recipe(app, pid, BUSH, "library")

    assert _depth(app) == depth + 1
    assert item.metadata["plant_species"]["traits3d_override"] == BUSH
    stored = library.get_plant(plant_id)
    assert stored is not None and stored.traits3d_override == BUSH
    saved = json.loads(Path(library._library_path).read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    assert saved["plants"][plant_id]["traits3d_override"] == BUSH

    app.canvas_view.command_manager.undo()
    assert "traits3d_override" not in item.metadata["plant_species"]
    again = library.get_plant(plant_id)
    assert again is not None and again.traits3d_override is None


def test_undoing_the_library_target_restores_the_librarys_own_prior_recipe(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    prior = {"crown": {"droop": 0.7}}
    plant = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    plant.traits3d_override = prior
    plant_id = library.add_plant(plant)

    _set_recipe(app, pid, BUSH, "library")
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]
    # The user edits another field of the library entry before undoing.
    edited = library.get_plant(plant_id)
    edited.common_name = "Edited"  # type: ignore[union-attr]
    library.update_plant(plant_id, edited)  # type: ignore[arg-type]

    app.canvas_view.command_manager.undo()
    back = library.get_plant(plant_id)
    assert back is not None and back.traits3d_override == prior
    assert back.common_name == "Edited"  # the user's edit survives the undo
    app.canvas_view.command_manager.redo()
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]


def test_a_recipe_with_an_unhashable_value_in_a_file_never_breaks_the_snapshot(app: Any) -> None:
    item = _tree(app)
    item.metadata["plant_species"]["traits3d_override"] = {"palette": ["x"]}
    assert PARAM_TRAITS3D_OVERRIDE not in _record(app, item).params


# --- the 3D rebuild ---------------------------------------------------------------------


def test_editing_a_recipe_re_forges_the_plant_and_undo_restores_the_old_mesh(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    sink = _Sink()
    worker = ForgeWorker(sink, cache=ForgeCache())

    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.drain() == [pid]
    original = _bytes(sink.geometry[pid])

    # Same plan again: nothing to do (the cache and applied-state hold).
    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.pending_count == 0

    _set_recipe(app, pid, V_FORK, "instance")
    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.pending_count == 1  # the recipe edit alone queued a rebuild
    assert worker.drain() == [pid]
    forked = _bytes(sink.geometry[pid])
    assert forked != original

    app.canvas_view.command_manager.undo()
    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.drain() == [pid]
    assert _bytes(sink.geometry[pid]) == original  # back to the bundled oak, from the cache
    assert sink.replaced == 3


def test_a_recipe_can_turn_a_tree_into_a_bush_and_changes_the_season(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    winter = datetime.date(2026, 1, 15)
    assert evaluate_phenology(_record(app, item), winter).leaf_density == 0.0  # bare oak
    _set_recipe(app, pid, {"deciduous": False, **BUSH}, "instance")
    state = evaluate_phenology(_record(app, item), winter)
    assert state.leaf_density == 1.0  # the recipe says evergreen
    sink = _Sink()
    worker = ForgeWorker(sink, cache=None)
    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.drain() == [pid] and sink.geometry[pid]


def test_a_corrupt_recipe_in_a_file_never_breaks_the_view(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    item.metadata.setdefault("plant_instance", {})["traits3d_override"] = {"archetype": "bogus"}
    assert PARAM_TRAITS3D_OVERRIDE not in _record(app, item).params  # dropped on the way in
    item.metadata["plant_instance"]["traits3d_override"] = {"crown": {"droop": float("nan")}}
    assert PARAM_TRAITS3D_OVERRIDE not in _record(app, item).params
    worker = ForgeWorker(_Sink(), cache=None)
    worker.submit_snapshot(snapshot_records(app.canvas_scene).values())
    assert worker.drain() == [pid]


# --- files ------------------------------------------------------------------------------


def test_recipes_survive_a_save_and_load(app: Any, tmp_path: Path) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    _set_recipe(app, pid, V_FORK, "instance")
    _set_recipe(app, pid, {"leaf": {"length_cm": 20.0}}, "species")
    before = _record(app, item).params[PARAM_TRAITS3D_OVERRIDE]
    path = tmp_path / "recipes.ogp"
    app._project_manager.save(app.canvas_scene, path)
    stored = json.loads(path.read_text(encoding="utf-8"))
    meta = next(o for o in stored["objects"] if o.get("id") == pid or o.get("item_id") == pid)["metadata"]
    assert meta["plant_instance"]["traits3d_override"] == V_FORK
    assert meta["plant_species"]["traits3d_override"] == {"leaf": {"length_cm": 20.0}}

    app._project_manager.new_project()
    app.canvas_scene.clear()
    app._project_manager.load(app.canvas_scene, path)
    reloaded = next(
        i for i in app.canvas_scene.items()
        if getattr(i, "object_type", None) is ObjectType.TREE
    )
    assert _record(app, reloaded).params[PARAM_TRAITS3D_OVERRIDE] == before


# --- the MCP surface ---------------------------------------------------------------------


def _call(server: Any, qtbot: Any, calls: list[tuple[str, dict[str, Any]]],
          token: str | None = TOKEN) -> list[Any]:
    out: list[Any] = []
    state: dict[str, Any] = {}

    async def body() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with (
            streamablehttp_client(server.url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                out.append(await session.call_tool(name, args))

    def run() -> None:
        try:
            asyncio.run(body())
        except Exception as exc:
            state["error"] = exc
        finally:
            state["done"] = True

    threading.Thread(target=run, name="mcp-recipe-test-client").start()
    qtbot.waitUntil(lambda: state.get("done", False), timeout=20000)
    assert state.get("error") is None, state.get("error")
    return out


def test_recipe_tools_over_the_real_transport(app: Any, qtbot: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    try:
        depth = _depth(app)
        catalogue, setter = _call(server, qtbot, [
            ("list_plant_archetypes", {}),
            ("set_plant_recipe", {"item_id": pid, "recipe": V_FORK}),
        ])
        cat = catalogue.structuredContent
        assert len(cat["archetypes"]) == 13 and "mound" in cat["archetypes"]
        assert cat["recipe_schema"]["branching"]["basal_stems"]["max"] == 5
        assert setter.isError is False and setter.structuredContent["action"] == "set_plant_recipe"
        assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK
        assert _depth(app) == depth + 1

        bad = _call(server, qtbot, [
            ("set_plant_recipe", {"item_id": pid, "recipe": {"archetype": "nope"}}),
            ("set_plant_recipe", {"item_id": pid, "recipe": {"crown": {"droop": True}}}),
            ("set_plant_recipe", {"item_id": pid, "recipe": V_FORK, "target": "galaxy"}),
            ("set_plant_recipe", {"item_id": "nope", "recipe": V_FORK}),
        ])
        assert all(c.isError for c in bad)
        assert _depth(app) == depth + 1

        (clear,) = _call(server, qtbot, [("set_plant_recipe", {"item_id": pid, "recipe": None})])
        assert clear.isError is False
        assert "traits3d_override" not in item.metadata["plant_instance"]
    finally:
        server.stop()


def test_set_plant_recipe_needs_the_write_token(app: Any, qtbot: Any) -> None:
    item = _tree(app)
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    try:
        (denied,) = _call(server, qtbot, [("set_plant_recipe",
                                           {"item_id": str(item.item_id), "recipe": V_FORK})],
                          token="wrong-token")
        assert denied.isError
        assert "traits3d_override" not in (item.metadata.get("plant_instance") or {})
        # the read tool needs no token and is there with writes disabled too
        reader, _ = start_server(app._agent_host.build_dispatcher(), write_token=None, writes_enabled=False)
        try:
            (listed,) = _call(reader, qtbot, [("list_plant_archetypes", {})], token=None)
            assert listed.isError is False
        finally:
            reader.stop()
    finally:
        server.stop()


# --- review fixes: ambiguity, persistence, undo hygiene, plan-wide species -----------


def test_library_target_refuses_an_unnamed_or_ambiguous_species(app: Any) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    first = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    second = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    second.source_id = ""
    library.add_plant(first)
    library.add_plant(second)
    depth = _depth(app)
    with pytest.raises(ValueError, match="match"):
        _set_recipe(app, pid, BUSH, "library")
    assert _depth(app) == depth and "traits3d_override" not in item.metadata["plant_species"]

    nameless = _tree(app)
    nameless.metadata["plant_species"] = {"scientific_name": "", "common_name": ""}
    with pytest.raises(ValueError, match="no scientific or common name"):
        _set_recipe(app, str(nameless.item_id), BUSH, "library")


def test_library_write_is_checked_end_to_end_including_undo(app: Any, tmp_path: Path) -> None:
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    plant_id = library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    good_path = library._library_path
    manager = app.canvas_view.command_manager

    # 1. the write fails on apply: error surfaced, plan + library + history untouched
    library._library_path = tmp_path  # a directory: opening it for writing raises OSError
    depth = _depth(app)
    with pytest.raises(ValueError, match="cannot be saved"):
        _set_recipe(app, pid, BUSH, "library")
    assert _depth(app) == depth
    assert library.get_plant(plant_id).traits3d_override is None  # type: ignore[union-attr]
    assert "traits3d_override" not in item.metadata["plant_species"]

    # 2. apply works, then the disk goes bad: undo is refused loudly and stays undoable
    library._library_path = good_path
    _set_recipe(app, pid, BUSH, "library")
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]
    library._library_path = tmp_path
    with pytest.raises(ValueError, match="cannot be saved"):
        manager.undo()
    assert item.metadata["plant_species"]["traits3d_override"] == BUSH  # plan unchanged
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]
    assert manager.undo_depth == depth + 1  # still on the stack
    library._library_path = good_path
    manager.undo()
    assert "traits3d_override" not in item.metadata["plant_species"]
    assert library.get_plant(plant_id).traits3d_override is None  # type: ignore[union-attr]

    library._library_path = tmp_path
    library._save()  # other callers still swallow the failure
    with pytest.raises(OSError):
        library.save_checked()


def test_gui_undo_with_a_bad_library_disk_shows_a_status_message(app: Any, tmp_path: Path) -> None:
    """Ctrl+Z on a recipe whose library write now fails must not escape the slot as an
    'Unexpected Error' crash (review P2): the command stays undoable and the status bar says so."""
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    good_path = library._library_path
    _set_recipe(app, pid, BUSH, "library")
    manager = app.canvas_view.command_manager
    depth = manager.undo_depth

    library._library_path = tmp_path  # a directory: the write raises OSError
    app._on_undo()  # must not raise
    assert "Undo refused" in app.statusBar().currentMessage()
    assert manager.undo_depth == depth
    assert item.metadata["plant_species"]["traits3d_override"] == BUSH

    library._library_path = good_path
    app._on_undo()
    assert "traits3d_override" not in item.metadata["plant_species"]


def test_gui_redo_with_a_bad_library_disk_shows_a_status_message(app: Any, tmp_path: Path) -> None:
    """A redo whose library write fails raises UndoRefused from SetPlantRecipeCommand.execute:
    the command stays on the redo stack, the plan is untouched and the status bar says so."""
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    good_path = library._library_path
    _set_recipe(app, pid, BUSH, "library")
    manager = app.canvas_view.command_manager
    manager.undo()
    assert manager.redo_depth == 1

    library._library_path = tmp_path  # a directory: the write raises OSError
    app._on_redo()  # must not raise
    assert "Redo refused" in app.statusBar().currentMessage()
    assert manager.redo_depth == 1  # still redoable
    assert "traits3d_override" not in item.metadata["plant_species"]  # plan unchanged

    library._library_path = good_path
    app._on_redo()
    assert item.metadata["plant_species"]["traits3d_override"] == BUSH
    assert manager.redo_depth == 0


def test_a_trusted_library_save_never_writes_the_recipe(app: Any) -> None:
    """The GUI's trusted save owns every field except the 3D recipe (#1040 review P0).

    A stale snapshot carrying an invalid or older recipe is ignored rather than applied;
    the library keeps the recipe the recipe editor wrote. ``set_plant_recipe`` is the one
    writer of ``traits3d_override``, so a bad recipe cannot reach the library this way."""
    from open_garden_planner.ui.operations.context import library_context
    from open_garden_planner.ui.operations.libraries import save_custom_plant

    item = _tree(app)
    library = plant_library_module.get_plant_library()
    stored = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    stored.traits3d_override = BUSH
    plant_id = library.add_plant(stored)

    fields = dict(item.metadata["plant_species"])
    fields["traits3d_override"] = {"archetype": "nope"}  # stale or invalid: not ours to write
    save_custom_plant(library_context(app), plant_id=plant_id, fields=fields, trusted=True)
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]


def test_an_agent_save_cannot_write_the_recipe(app: Any) -> None:
    """An untrusted save must refuse the recipe, not silently ignore it (#1040 review P1)."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.context import library_context
    from open_garden_planner.ui.operations.libraries import save_custom_plant

    with pytest.raises(OperationRefused) as refused:
        save_custom_plant(
            library_context(app),
            fields={"common_name": "Olive", "traits3d_override": BUSH},
            trusted=False,
        )
    assert refused.value.code == "unknown_field"
    assert not plant_library_module.get_plant_library().get_all_plants()


def test_set_plant_recipe_schema_offers_every_target_the_host_accepts(
    app: Any, qtbot: Any
) -> None:
    """The MCP input schema is derived from RECIPE_TARGETS, so plan_species is reachable
    through the registered tool (review P0) - not just through the host method."""
    from open_garden_planner.core.plant_art.recipe_catalogue import RECIPE_TARGETS

    a, b = _tree(app), _tree(app)
    server, _ = start_server(app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    state: dict[str, Any] = {}

    async def body() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async with (
            streamablehttp_client(server.url, headers={"Authorization": f"Bearer {TOKEN}"})
            as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            tool = next(t for t in tools if t.name == "set_plant_recipe")
            state["schema"] = tool.inputSchema
            state["call"] = await session.call_tool(
                "set_plant_recipe",
                {"item_id": str(a.item_id), "recipe": BUSH, "target": "plan_species"},
            )

    def run() -> None:
        try:
            asyncio.run(body())
        except Exception as exc:
            state["error"] = exc
        finally:
            state["done"] = True

    try:
        threading.Thread(target=run, name="mcp-recipe-schema-client").start()
        qtbot.waitUntil(lambda: state.get("done", False), timeout=20000)
    finally:
        server.stop()
    assert state.get("error") is None, state.get("error")
    enum = state["schema"]["properties"]["target"]["enum"]
    assert set(enum) == set(RECIPE_TARGETS) and "plan_species" in enum
    assert state["call"].isError is False, state["call"]
    for item in (a, b):
        assert item.metadata["plant_species"]["traits3d_override"] == BUSH


def test_redo_then_undo_twice_leaves_no_trace_and_does_not_raise(app: Any) -> None:
    from open_garden_planner.core.commands import SetPlantRecipeCommand

    item = _tree(app)
    item.metadata.pop("plant_instance", None)
    cmd = SetPlantRecipeCommand(item, V_FORK, target="instance")
    cmd.execute()
    cmd.undo()
    cmd.execute()  # redo
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK
    cmd.undo()
    assert "plant_instance" not in item.metadata
    cmd.undo()  # a second undo is a harmless no-op
    assert "plant_instance" not in item.metadata
    cmd.execute()
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK


def test_undo_removes_a_plant_instance_dict_the_command_created(app: Any) -> None:
    item = _tree(app)
    item.metadata.pop("plant_instance", None)
    _set_recipe(app, str(item.item_id), V_FORK, "instance")
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK
    app.canvas_view.command_manager.undo()
    assert "plant_instance" not in item.metadata
    app.canvas_view.command_manager.redo()
    assert item.metadata["plant_instance"]["traits3d_override"] == V_FORK

    # a container that already held other data is kept
    other = _tree(app)
    other.metadata["plant_instance"] = {"planted": "2026-05-01"}
    _set_recipe(app, str(other.item_id), V_FORK, "instance")
    app.canvas_view.command_manager.undo()
    assert other.metadata["plant_instance"] == {"planted": "2026-05-01"}


def test_plan_species_target_reaches_every_plant_of_the_species_in_one_undo_step(
    app: Any,
) -> None:
    a, b = _tree(app), _tree(app)
    other_species = _tree(app, species="Malus domestica")
    c, d = _tree(app), _tree(app)  # same species, but only touched by 'species' below
    depth = _depth(app)
    result = _set_recipe(app, str(a.item_id), BUSH, "plan_species")
    assert _depth(app) == depth + 1 and result["action"] == "set_plant_recipe"
    for item in (a, b, c, d):
        assert item.metadata["plant_species"]["traits3d_override"] == BUSH
    assert "traits3d_override" not in other_species.metadata["plant_species"]

    # plain 'species' stays this plant's own snapshot
    _set_recipe(app, str(c.item_id), V_FORK, "species")
    assert d.metadata["plant_species"]["traits3d_override"] == BUSH
    assert c.metadata["plant_species"]["traits3d_override"] == V_FORK

    app.canvas_view.command_manager.undo()  # the single-plant 'species' step
    assert c.metadata["plant_species"]["traits3d_override"] == BUSH
    app.canvas_view.command_manager.undo()  # the whole plan-wide step at once
    for item in (a, b, c, d):
        assert "traits3d_override" not in item.metadata["plant_species"]


# --- the 1040 senior-review regressions ---------------------------------------------


def test_a_plant_details_save_preserves_the_library_recipe(app: Any) -> None:
    """An unrelated field edit must not erase the library recipe (#1040 review P0)."""
    from open_garden_planner.ui.operations.context import library_context
    from open_garden_planner.ui.operations.libraries import save_custom_plant, species_edit_values

    item = _tree(app)
    library = plant_library_module.get_plant_library()
    stored = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    stored.traits3d_override = BUSH
    plant_id = library.add_plant(stored)

    # the second plant's older snapshot: no recipe, one field changed in Plant Details
    stale = dict(item.metadata["plant_species"])
    stale["traits3d_override"] = None
    stale["max_height_cm"] = 321
    save_custom_plant(library_context(app), plant_id=plant_id, fields=stale, trusted=True)
    kept = library.get_plant(plant_id)
    assert kept is not None and kept.traits3d_override == BUSH  # the library recipe survived
    assert kept.max_height_cm == 321  # the edit itself was saved

    # applying that record back to the item's own snapshot keeps the recipe too
    item.metadata["plant_species"]["traits3d_override"] = BUSH
    _old, new = species_edit_values(item, kept.to_dict())
    assert new["traits3d_override"] == BUSH


def test_the_library_target_follows_the_custom_source_id_after_a_rename(app: Any) -> None:
    """A renamed custom entry is still the same entry; its old name on another entry must
    not capture the write (#1040 review P1)."""
    item = _tree(app)
    library = plant_library_module.get_plant_library()
    plant_id = library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    snapshot = item.metadata["plant_species"]
    snapshot["data_source"] = "custom"
    snapshot["source_id"] = plant_id
    old_common = snapshot["common_name"]

    renamed = library.get_plant(plant_id)
    renamed.common_name = "Renamed oak"  # type: ignore[union-attr]
    library.update_plant(plant_id, renamed)  # type: ignore[arg-type]
    decoy = PlantSpeciesData.from_dict(item.metadata["plant_species"])
    decoy.common_name = old_common
    decoy.source_id = ""
    decoy_id = library.add_plant(decoy)

    _set_recipe(app, str(item.item_id), BUSH, "library")
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]
    assert library.get_plant(decoy_id).traits3d_override is None  # type: ignore[union-attr]


def test_a_repeated_library_recipe_is_refused_before_touching_anything(app: Any) -> None:
    """An identical library request changes neither record and pushes no step."""
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    plant_id = library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    _set_recipe(app, pid, BUSH, "library")
    depth = _depth(app)
    with pytest.raises(ValueError, match="already have this recipe"):
        _set_recipe(app, pid, BUSH, "library")
    assert _depth(app) == depth
    assert library.get_plant(plant_id).traits3d_override == BUSH  # type: ignore[union-attr]


def test_a_library_redo_refuses_when_the_entry_was_deleted_after_undo(app: Any) -> None:
    """A redo must not silently change only the plan (#1040 review P1)."""
    item = _tree(app)
    pid = str(item.item_id)
    library = plant_library_module.get_plant_library()
    plant_id = library.add_plant(PlantSpeciesData.from_dict(item.metadata["plant_species"]))
    _set_recipe(app, pid, BUSH, "library")
    manager = app.canvas_view.command_manager
    manager.undo()
    assert "traits3d_override" not in item.metadata["plant_species"]

    library.remove_plant(plant_id)
    redo_depth = manager.redo_depth
    with pytest.raises(ValueError, match="no longer exists"):
        manager.redo()
    assert manager.redo_depth == redo_depth  # still redoable
    assert "traits3d_override" not in item.metadata["plant_species"]  # plan untouched


def test_plan_species_refuses_when_a_matching_plant_is_locked(app: Any) -> None:
    """Every matching plant is preflighted: one locked peer refuses the compound edit
    instead of being silently skipped (#1040 review P1)."""
    from open_garden_planner.models.layer import Layer

    a, b = _tree(app), _tree(app)
    locked = Layer(name="Locked", locked=True)
    app.canvas_scene.add_layer(locked)
    b.layer_id = locked.id
    depth = _depth(app)
    with pytest.raises(ValueError, match="locked layer"):
        _set_recipe(app, str(a.item_id), BUSH, "plan_species")
    assert _depth(app) == depth
    for item in (a, b):
        assert "traits3d_override" not in item.metadata["plant_species"]


def test_a_library_entry_with_a_deep_recipe_still_loads(tmp_path: Path) -> None:
    """A stored recipe nested past the validator's depth drops that recipe; the library
    entry around it still loads (#1040 review P1)."""
    node: dict[str, Any] = {}
    root: dict[str, Any] = node
    for _ in range(600):
        child: dict[str, Any] = {}
        node["x"] = child
        node = child
    data = {
        "version": "1.0",
        "plants": {
            "deep": {
                "scientific_name": "Quercus robur",
                "common_name": "Oak",
                "traits3d_override": root,
            }
        },
    }
    path = tmp_path / "custom_plants.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    library = plant_library_module.PlantLibrary.__new__(plant_library_module.PlantLibrary)
    library._plants = {}
    library._library_path = path
    library._load()
    loaded = library.get_plant("deep")
    assert loaded is not None and loaded.scientific_name == "Quercus robur"
    assert loaded.traits3d_override is None
