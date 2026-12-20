"""The library operations: plant lists, favourites, seed packets and custom plants (#822).

Every operation runs against stores in a temporary folder (``tests/library_helpers.py``):
its declaration, the success path, and every refusal, which must leave the stores and the
files behind them byte for byte as they were.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.seed_inventory import SeedPacket
from open_garden_planner.ui.operations import libraries as ops
from open_garden_planner.ui.operations.context import OpContext
from tests.library_helpers import Libraries, library_context, make_libraries

WRITES = (
    "create_plant_list", "rename_plant_list", "delete_plant_list", "add_plant_list_entry",
    "update_plant_list_entry", "remove_plant_list_entry", "set_favorite", "import_plant_list",
    "save_seed_packet", "delete_seed_packet", "save_custom_plant", "delete_custom_plant",
)
READS = ("list_plant_lists", "export_plant_list", "list_seed_packets", "list_custom_plants")


@pytest.fixture
def libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Libraries:
    return make_libraries(tmp_path / "data", monkeypatch)


@pytest.fixture
def ctx(libs: Libraries) -> OpContext:
    return library_context(libs)


def refused(code: str, fn: Any, ctx: OpContext, libs: Libraries, **params: Any) -> str:
    """Call ``fn`` and require a refusal with ``code`` that changed no store and no file."""
    before = libs.state()
    with pytest.raises(OperationRefused) as caught:
        fn(ctx, **params)
    assert caught.value.code == code, (caught.value.code, str(caught.value))
    assert libs.state() == before, "a refusal changed a store or a file"
    return str(caught.value)


# -- declarations -----------------------------------------------------------------------


@pytest.mark.parametrize("name", WRITES)
def test_a_write_is_an_app_data_write_that_pushes_no_undo_step(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "libraries", "app_data", "write_token", "not_undoable")
    assert spec.reason and "not on the undo stack" in spec.reason


@pytest.mark.parametrize("name", READS)
def test_a_read_is_open_and_changes_nothing(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "libraries", "read", "open", "not_undoable")


# -- plant lists ------------------------------------------------------------------------


def test_create_rename_delete_a_list(ctx: OpContext, libs: Libraries) -> None:
    made = ops.create_plant_list(ctx, name="  Summer  ", description="Warm crops")
    list_id = made["list_id"]
    assert libs.plant_lists.get_list(list_id).name == "Summer"
    ops.rename_plant_list(ctx, list_id=list_id, name="Autumn")
    assert libs.plant_lists.get_list(list_id).name == "Autumn"
    ops.delete_plant_list(ctx, list_id=list_id)
    assert libs.plant_lists.get_list(list_id) is None
    # what it wrote is on disk
    saved = json.loads(libs.plant_lists.path.read_text(encoding="utf-8"))
    assert [pl["id"] for pl in saved["lists"]] == ["favorites"]


@pytest.mark.parametrize("name", ["", "   ", "\n"])
def test_a_list_needs_a_name(ctx: OpContext, libs: Libraries, name: str) -> None:
    refused("empty_name", ops.create_plant_list, ctx, libs, name=name)


def test_the_favourites_list_cannot_be_renamed_or_deleted(ctx: OpContext, libs: Libraries) -> None:
    refused("favorites_reserved", ops.rename_plant_list, ctx, libs, list_id="favorites", name="x")
    refused("favorites_reserved", ops.delete_plant_list, ctx, libs, list_id="favorites")


def test_unknown_lists_are_refused_with_the_next_step(ctx: OpContext, libs: Libraries) -> None:
    text = refused("unknown_list", ops.delete_plant_list, ctx, libs, list_id="nope")
    assert "list_plant_lists" in text
    refused("unknown_list", ops.rename_plant_list, ctx, libs, list_id="nope", name="x")
    refused("unknown_list", ops.add_plant_list_entry, ctx, libs, list_id="nope",
            species_key="tomato")


def test_rename_to_the_same_name_changes_nothing(ctx: OpContext, libs: Libraries) -> None:
    list_id = ops.create_plant_list(ctx, name="Same")["list_id"]
    refused("unchanged", ops.rename_plant_list, ctx, libs, list_id=list_id, name="Same")


def test_add_update_move_remove_an_entry(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    b = ops.create_plant_list(ctx, name="B")["list_id"]
    added = ops.add_plant_list_entry(ctx, list_id=a, species_key="Tomato", note="early")
    entry = libs.plant_lists.get_list(a).entries[0]
    assert added["entry_id"] == entry.id and entry.note == "early"
    assert entry.species.common_name.lower() == "tomato"
    ops.update_plant_list_entry(ctx, list_id=a, entry_id=entry.id, note="late")
    assert libs.plant_lists.get_list(a).entries[0].note == "late"
    moved = ops.update_plant_list_entry(ctx, list_id=a, entry_id=entry.id, move_to_list_id=b,
                                        note="moved")
    assert moved["list_id"] == b
    assert libs.plant_lists.get_list(a).entries == []
    assert libs.plant_lists.get_list(b).entries[0].note == "moved"
    ops.remove_plant_list_entry(ctx, list_id=b, entry_id=entry.id)
    assert libs.plant_lists.get_list(b).entries == []


def test_an_entry_needs_exactly_one_source(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    refused("one_source", ops.add_plant_list_entry, ctx, libs, list_id=a)
    refused("one_source", ops.add_plant_list_entry, ctx, libs, list_id=a, species_key="tomato",
            item_id="00000000-0000-0000-0000-000000000000")
    text = refused("unknown_species", ops.add_plant_list_entry, ctx, libs, list_id=a,
                   species_key="not a plant at all")
    assert "garden://species" in text


def test_a_species_already_listed_is_refused_not_duplicated(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato", note="x")
    text = refused("already_listed", ops.add_plant_list_entry, ctx, libs, list_id=a,
                   species_key="tomato", note="x")
    assert "update_plant_list_entry" in text
    # a different note is an update of the entry, not a second entry
    ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato", note="y")
    assert [e.note for e in libs.plant_lists.get_list(a).entries] == ["y"]


def test_update_refuses_nothing_unknown_and_no_change(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    entry = ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato", note="n")["entry_id"]
    refused("nothing_to_change", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id=entry)
    refused("unchanged", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id=entry,
            note="n")
    refused("unknown_entry", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id="x",
            note="q")
    refused("unknown_list", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id=entry,
            move_to_list_id="gone")
    refused("same_list", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id=entry,
            move_to_list_id=a)


def test_update_checks_everything_before_it_changes_anything(ctx: OpContext, libs: Libraries) -> None:
    """A good note with a bad move target must not apply the note."""
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    entry = ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato")["entry_id"]
    refused("unknown_list", ops.update_plant_list_entry, ctx, libs, list_id=a, entry_id=entry,
            note="applied?", move_to_list_id="gone")
    assert libs.plant_lists.get_list(a).entries[0].note == ""


def test_remove_an_unknown_entry_is_refused(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="A")["list_id"]
    refused("unknown_entry", ops.remove_plant_list_entry, ctx, libs, list_id=a, entry_id="gone")


def test_favourites_are_set_to_the_requested_state(ctx: OpContext, libs: Libraries) -> None:
    ops.set_favorite(ctx, species_key="tomato", favorite=True)
    fav = libs.plant_lists.get_list("favorites")
    assert [e.species.common_name.lower() for e in fav.entries] == ["tomato"]
    refused("already_in_state", ops.set_favorite, ctx, libs, species_key="tomato", favorite=True)
    ops.set_favorite(ctx, species_key="tomato", favorite=False)
    assert libs.plant_lists.get_list("favorites").entries == []
    refused("already_in_state", ops.set_favorite, ctx, libs, species_key="tomato", favorite=False)
    refused("unknown_species", ops.set_favorite, ctx, libs, species_key="zzz-nope", favorite=True)


def test_a_favourite_outside_the_catalogue_can_be_removed_by_its_key(
    ctx: OpContext, libs: Libraries
) -> None:
    """An online plant is starred from its search result; it is in no catalogue."""
    online = {"scientific_name": "Onlinea plantae", "common_name": "Online plant",
              "data_source": "perenual", "source_id": "perenual-42"}
    ops.set_favorite(ctx, favorite=True, species_record_data=online)
    assert libs.plant_lists.is_favorite(online)
    ops.set_favorite(ctx, species_key="perenual-42", favorite=False)
    assert not libs.plant_lists.is_favorite(online)


def test_export_then_import_round_trips_a_list(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="Herbs")["list_id"]
    ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato", note="keep")
    exported = ops.export_plant_list(ctx, list_id=a)
    assert exported["name"] == "Herbs"
    imported = ops.import_plant_list(ctx, json_text=exported["json_text"])
    copy = libs.plant_lists.get_list(imported["list_id"])
    assert copy.id != a and copy.name == "Herbs (1)"
    assert [e.note for e in copy.entries] == ["keep"]
    assert [e.id for e in copy.entries] != [e.id for e in libs.plant_lists.get_list(a).entries]


@pytest.mark.parametrize(
    "text",
    ["", "   ", "not json", "[1, 2]", "42", '{"list": 5}', '{"list": {"entries": [1]}}',
     '{"list": {"entries": {"a": 1}}}', "null",
     '{"list": {"name": "X", "entries": null}}',
     '{"type": "open_garden_planner_plant_list", "list": {"entries": null}}', '{"list": {"entries": [{"species": 3}]}}'],
)
def test_an_import_of_anything_else_is_refused_and_changes_nothing(
    ctx: OpContext, libs: Libraries, text: str
) -> None:
    refused("invalid_import", ops.import_plant_list, ctx, libs, json_text=text)


@pytest.mark.parametrize(
    "text",
    [
        '{"hello":"world"}',  # valid JSON, not a plant list: used to import an empty list
        '{"type":"something_else","list":{"name":"X"}}',  # another document type
        '{"type":"something_else","list":{"name":"X","entries":[]}}',
        '{"type":"open_garden_planner_plant_list"}',  # declares the type, carries no list
        '{"list":{"name":"X"}}',  # no entries array and no declared type
        '{"name":"X"}',
        '{"name":5,"entries":[]}',
        '{"list":{"name":"X","description":[],"entries":[]}}',
    ],
)
def test_json_that_is_not_a_plant_list_is_refused_and_changes_nothing(
    ctx: OpContext, libs: Libraries, text: str
) -> None:
    message = refused("invalid_import", ops.import_plant_list, ctx, libs, json_text=text)
    assert "not a plant list the app can import" in message


@pytest.mark.parametrize(
    "text, name, count",
    [
        ('{"type":"open_garden_planner_plant_list","list":{"name":"Typed"}}', "Typed", 0),
        ('{"name":"Bare","entries":[]}', "Bare", 0),  # the bare list record, no wrapper
        ('{"list":{"name":"Untyped","entries":[]}}', "Untyped", 0),  # a wrapper, no type
        ('{"version":"1.0","type":"open_garden_planner_plant_list",'
         '"list":{"entries":[]}}', "Imported List", 0),
    ],
)
def test_every_plant_list_shape_the_gui_accepted_still_imports(
    ctx: OpContext, libs: Libraries, text: str, name: str, count: int
) -> None:
    result = ops.import_plant_list(ctx, json_text=text)
    imported = libs.plant_lists.get_list(result["list_id"])
    assert (imported.name, len(imported.entries)) == (name, count)


def test_an_import_that_cannot_be_written_leaves_no_list_behind(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = ops.export_plant_list(ctx, list_id="favorites")["json_text"]
    real_write = libs.plant_lists._atomic_write
    calls = {"n": 0}

    def failing(text: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        real_write(text)

    monkeypatch.setattr(libs.plant_lists, "_atomic_write", failing)
    with pytest.raises(OperationRefused) as caught:
        ops.import_plant_list(ctx, json_text=good)
    assert caught.value.code == "write_failed"
    assert [pl.id for pl in libs.plant_lists.all_lists()] == ["favorites"]


def test_an_oversized_import_is_refused(ctx: OpContext, libs: Libraries) -> None:
    refused("too_large", ops.import_plant_list, ctx, libs,
            json_text="x" * (ops.MAX_IMPORT_CHARS + 1))


def test_the_default_import_limit_is_the_guis_and_a_caller_may_pass_a_stricter_one(
    ctx: OpContext, libs: Libraries
) -> None:
    """The operation's default (what the Plant Lists panel uses) has no transport in front of
    it; the MCP tool passes its own, smaller ``max_chars`` (``tools/libraries.py``)."""
    assert ops.MAX_IMPORT_CHARS == 5_000_000
    exported = ops.export_plant_list(ctx, list_id="favorites")["json_text"]
    refused("too_large", ops.import_plant_list, ctx, libs, json_text=exported,
            max_chars=len(exported) - 1)
    assert ops.import_plant_list(ctx, json_text=exported, max_chars=len(exported))["list_id"]


def test_the_tools_import_limit_stays_under_the_transports_for_an_exported_list(
    ctx: OpContext, libs: Libraries
) -> None:
    """The MCP transport answers HTTP 413 to a body over 4 MiB before any tool runs. An export
    is ASCII (``ensure_ascii``: a non-ASCII character is written ``\\uXXXX``), and JSON-RPC
    escaping inflates it again (a quote, a newline or the backslash of an escape costs one
    more byte). The ratio of the request body to the exported text is measured on an English
    export and on one with German umlauts and Cyrillic names; the tool's limit times the
    worst of them stays under the transport's. A text of mostly quotes or escapes can still
    reach the 413, which changes nothing either."""
    from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE

    from open_garden_planner.agent_api.tools.libraries import MCP_IMPORT_MAX_CHARS
    from open_garden_planner.models.plant_data import PlantSpeciesData

    def ratio(list_id: str) -> float:
        text = ops.export_plant_list(ctx, list_id=list_id)["json_text"]
        assert text.isascii()
        return len(json.dumps({"json_text": text}).encode("utf-8")) / len(text)

    assert MCP_IMPORT_MAX_CHARS < ops.MAX_IMPORT_CHARS
    english = ops.create_plant_list(ctx, name="Herbs")["list_id"]
    for key in ("tomato", "basil", "carrot"):
        ops.add_plant_list_entry(ctx, list_id=english, species_key=key)
    foreign = ops.create_plant_list(ctx, name="Gr\u00fcne Br\u00e4ute / \u0422\u0440\u0430\u0432\u044b")["list_id"]
    for index, common in enumerate(
        ("M\u00f6hre \u00fcber Gr\u00f6\u00dfe", "\u041f\u043e\u043c\u0438\u0434\u043e\u0440 \u043a\u0440\u0430\u0441\u043d\u044b\u0439",
         "Kr\u00e4uter-Mischung", "\u0421\u0432\u0435\u043a\u043b\u0430")
    ):
        libs.plant_lists.add_entry(
            foreign,
            PlantSpeciesData(
                scientific_name=f"Species {index}", common_name=common,
                description=f"{common}: \u00dcbersicht / \u043e\u043f\u0438\u0441\u0430\u043d\u0438\u0435 " * 20),
        )
    ratios = {"english": ratio(english), "foreign": ratio(foreign)}
    assert all(1.0 < value < 1.5 for value in ratios.values()), ratios
    worst = max(ratios.values())
    assert MCP_IMPORT_MAX_CHARS * worst < DEFAULT_MAX_REQUEST_BODY_SIZE, (ratios, worst)


def test_reads_show_what_the_store_holds(ctx: OpContext, libs: Libraries) -> None:
    a = ops.create_plant_list(ctx, name="Zeta")["list_id"]
    ops.add_plant_list_entry(ctx, list_id=a, species_key="tomato")
    lists = ops.list_plant_lists(ctx)["lists"]
    assert [pl["list_id"] for pl in lists] == ["favorites", a]
    assert lists[0]["is_favorites"] and not lists[1]["is_favorites"]
    assert lists[1]["entries"][0]["species_key"]
    # no disk location is exposed anywhere in a result
    assert str(libs.root) not in json.dumps(lists)


# -- seed packets -----------------------------------------------------------------------


def test_add_change_clear_and_delete_a_packet(ctx: OpContext, libs: Libraries) -> None:
    made = ops.save_seed_packet(ctx, fields={"species_name": "Tomato", "variety": "Cherry",
                                             "quantity": 30, "germination_days_min": 5})
    packet_id = made["packet_id"]
    stored = libs.seeds.get(packet_id)
    assert (stored.species_name, stored.variety, stored.quantity) == ("Tomato", "Cherry", 30.0)
    assert stored.quantity_unit == "seeds" and stored.purchase_year >= 2024
    # "mark as used": only the quantity changes
    ops.save_seed_packet(ctx, packet_id=packet_id, fields={"quantity": 0})
    changed = libs.seeds.get(packet_id)
    assert changed.quantity == 0.0 and changed.variety == "Cherry"
    assert changed.germination_days_min == 5
    ops.save_seed_packet(ctx, packet_id=packet_id, fields={},
                         clear_fields=["germination_days_min"])
    assert libs.seeds.get(packet_id).germination_days_min is None
    ops.delete_seed_packet(ctx, packet_id=packet_id)
    assert libs.seeds.get(packet_id) is None
    assert json.loads(libs.seeds._path.read_text(encoding="utf-8")) == []


def test_a_save_keeps_the_photo_the_date_and_the_species_link(ctx: OpContext, libs: Libraries) -> None:
    libs.seeds.add(SeedPacket(id="p1", species_name="Pea", species_id="pisum sativum",
                              photo_path="photo.png", created_date="2026-01-02"))
    ops.save_seed_packet(ctx, packet_id="p1", fields={"notes": "n"})
    kept = libs.seeds.get("p1")
    assert (kept.photo_path, kept.created_date, kept.species_id) == (
        "photo.png", "2026-01-02", "pisum sativum")


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"species_name": ""}, "species_name_required"),
        ({"variety": "x"}, "species_name_required"),
        ({"species_name": "A", "quantity_unit": "bags"}, "invalid_unit"),
        ({"species_name": "A", "quantity": -1}, "out_of_range"),
        ({"species_name": "A", "quantity": "5"}, "not_a_number"),
        ({"species_name": "A", "quantity": True}, "not_a_number"),
        ({"species_name": "A", "purchase_year": 1800}, "out_of_range"),
        ({"species_name": "A", "purchase_year": 2024.5}, "not_an_integer"),
        ({"species_name": "A", "germination_temp_min_c": -50}, "out_of_range"),
        ({"species_name": "A", "germination_days_max": -2}, "out_of_range"),
        ({"species_name": "A", "stratification_days": 0}, "out_of_range"),
        ({"species_name": "A", "viability_shelf_life_override": 99}, "out_of_range"),
        ({"species_name": "A", "cold_stratification": "yes"}, "not_a_boolean"),
        ({"species_name": "A", "photo_path": "x.png"}, "unknown_field"),
        ({"species_name": "A", "id": "x"}, "unknown_field"),
        ({"species_name": "A", "notes": "n" * 100_001}, "too_long"),
        ({"species_name": None}, "invalid_value"),
    ],
)
def test_a_bad_packet_is_refused_and_nothing_is_written(
    ctx: OpContext, libs: Libraries, fields: dict[str, Any], code: str
) -> None:
    refused(code, ops.save_seed_packet, ctx, libs, fields=fields)


def test_packet_refusals_on_existing_packets(ctx: OpContext, libs: Libraries) -> None:
    packet_id = ops.save_seed_packet(ctx, fields={"species_name": "Pea"})["packet_id"]
    refused("unknown_packet", ops.save_seed_packet, ctx, libs, packet_id="nope",
            fields={"notes": "x"})
    refused("nothing_to_change", ops.save_seed_packet, ctx, libs, packet_id=packet_id, fields={})
    refused("not_clearable", ops.save_seed_packet, ctx, libs, packet_id=packet_id, fields={},
            clear_fields=["species_name"])
    refused("conflicting_fields", ops.save_seed_packet, ctx, libs, packet_id=packet_id,
            fields={"germination_days_min": 3}, clear_fields=["germination_days_min"])
    refused("species_name_required", ops.save_seed_packet, ctx, libs, packet_id=packet_id,
            fields={"species_name": "  "})
    refused("unknown_packet", ops.delete_seed_packet, ctx, libs, packet_id="nope")


def test_a_lost_packet_write_is_refused_and_rolled_back(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = ops.save_seed_packet(ctx, fields={"species_name": "Pea", "quantity": 5})["packet_id"]
    monkeypatch.setattr(libs.seeds, "save", lambda: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OperationRefused) as caught:
        ops.save_seed_packet(ctx, packet_id=kept, fields={"quantity": 99})
    assert caught.value.code == "save_failed"
    assert libs.seeds.get(kept).quantity == 5.0
    with pytest.raises(OperationRefused):
        ops.save_seed_packet(ctx, fields={"species_name": "Bean"})
    assert [p.species_name for p in libs.seeds.all()] == ["Pea"]
    with pytest.raises(OperationRefused):
        ops.delete_seed_packet(ctx, packet_id=kept)
    assert libs.seeds.get(kept) is not None


def test_listing_packets_reports_every_field_and_the_viability(ctx: OpContext, libs: Libraries) -> None:
    ops.save_seed_packet(ctx, fields={"species_name": "Tomato", "purchase_year": 1990,
                                      "light_germinator": True})
    packet = ops.list_seed_packets(ctx)["packets"][0]
    assert packet["viability"] == "expired" and packet["light_germinator"] is True
    assert set(packet) >= {"packet_id", "quantity_unit", "has_photo", "created_date"}
    assert "photo_path" not in packet


# -- custom plants ----------------------------------------------------------------------


def test_add_change_and_delete_a_custom_plant(ctx: OpContext, libs: Libraries) -> None:
    made = ops.save_custom_plant(ctx, fields={"common_name": "Lemon thyme",
                                              "scientific_name": "Thymus citriodorus",
                                              "max_height_cm": 30, "functions": ["pest_deterrent"]})
    plant_id = made["plant_id"]
    plant = libs.plants.get_plant(plant_id)
    assert plant.data_source == "custom" and plant.source_id == plant_id
    assert plant.max_height_cm == 30 and [f.value for f in plant.functions] == ["pest_deterrent"]
    assert libs.plants.stored_record(plant_id) == plant.to_dict()
    ops.save_custom_plant(ctx, plant_id=plant_id, fields={"min_height_cm": 10, "family": "Lamiaceae"})
    changed = libs.plants.get_plant(plant_id)
    assert (changed.min_height_cm, changed.max_height_cm, changed.family) == (10, 30, "Lamiaceae")
    assert changed.common_name == "Lemon thyme", "a field that was not passed is kept"
    ops.save_custom_plant(ctx, plant_id=plant_id, fields={}, clear_fields=["max_height_cm"])
    assert libs.plants.get_plant(plant_id).max_height_cm is None
    listed = ops.list_custom_plants(ctx)["plants"]
    assert [p["plant_id"] for p in listed] == [plant_id]
    assert listed[0]["species"]["common_name"] == "Lemon thyme"
    ops.delete_custom_plant(ctx, plant_id=plant_id)
    assert libs.plants.get_plant(plant_id) is None
    assert libs.plants.stored_record(plant_id) is None


def test_a_trusted_save_keeps_the_import_owned_usda_symbol(
    ctx: OpContext, libs: Libraries
) -> None:
    """A custom copy of a bundled species keeps its symbol; an agent cannot set it.

    ``usda_symbol`` is import-owned, like the provider identity fields: the GUI's trusted
    save carries it through, while the agent's untrusted save is refused (the parametrised
    refusal list above).
    """
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Tomato copy",
            "scientific_name": "Solanum lycopersicum",
            "usda_symbol": "SOLY2",
        },
        trusted=True,
    )
    plant = libs.plants.get_plant(made["plant_id"])
    assert plant is not None and plant.usda_symbol == "SOLY2"
    assert libs.plants.stored_record(made["plant_id"])["usda_symbol"] == "SOLY2"


def test_a_trusted_save_preserves_the_records_frost_anchor(
    ctx: OpContext, libs: Libraries
) -> None:
    """The GUI's trusted save carries the record's ``anchor`` through (#1249)."""
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Desert X",
            "scientific_name": "Desertus x",
            "anchor": "first_frost",
        },
        trusted=True,
    )
    plant = libs.plants.get_plant(made["plant_id"])
    assert plant is not None and plant.anchor == "first_frost"
    assert libs.plants.stored_record(made["plant_id"])["anchor"] == "first_frost"


@pytest.mark.parametrize("trusted", [False, True])
def test_a_renamed_custom_plant_drops_the_previous_usda_symbol(
    ctx: OpContext, libs: Libraries, trusted: bool
) -> None:
    """The symbol belongs to the taxon; renaming the copy to another species clears it."""
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Tomato copy",
            "scientific_name": "Solanum lycopersicum",
            "usda_symbol": "SOLY2",
        },
        trusted=True,
    )
    plant_id = made["plant_id"]
    ops.save_custom_plant(
        ctx, plant_id=plant_id, fields={"scientific_name": "Lactuca sativa"}, trusted=trusted
    )
    assert libs.plants.get_plant(plant_id).usda_symbol == ""
    assert "usda_symbol" not in libs.plants.stored_record(plant_id)


def test_a_first_trusted_save_does_not_keep_another_species_symbol(
    ctx: OpContext, libs: Libraries
) -> None:
    """A new custom copy whose name was edited before its first save has no old symbol."""
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Lettuce copy",
            "scientific_name": "Lactuca sativa",
            "usda_symbol": "SOLY2",
        },
        trusted=True,
    )
    assert libs.plants.get_plant(made["plant_id"]).usda_symbol == ""


@pytest.mark.parametrize("symbol", [123, ["SOLY2"], "   "])
def test_an_invalid_usda_symbol_value_is_dropped(
    ctx: OpContext, libs: Libraries, symbol: object
) -> None:
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Lettuce copy",
            "scientific_name": "Lactuca sativa",
            "usda_symbol": symbol,
        },
        trusted=True,
    )
    assert libs.plants.get_plant(made["plant_id"]).usda_symbol == ""


@pytest.mark.parametrize("record", [False, []])
def test_a_falsy_bundled_lookup_drops_the_symbol_instead_of_raising(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch, record: object
) -> None:
    """The lookup is typed ``dict | None``; a stray falsy value still means no record."""
    monkeypatch.setattr(
        "open_garden_planner.services.bundled_species_db.get_species_entry",
        lambda _name: record,
    )
    made = ops.save_custom_plant(
        ctx,
        fields={
            "common_name": "Tomato copy",
            "scientific_name": "Solanum lycopersicum",
            "usda_symbol": "SOLY2",
        },
        trusted=True,
    )
    assert libs.plants.get_plant(made["plant_id"]).usda_symbol == ""


def test_a_custom_plant_joins_the_catalogue_the_tools_use(ctx: OpContext, libs: Libraries) -> None:
    plant_id = ops.save_custom_plant(ctx, fields={"common_name": "Moonflower X"})["plant_id"]
    a = ops.create_plant_list(ctx, name="Mine")["list_id"]
    ops.add_plant_list_entry(ctx, list_id=a, species_key=plant_id)
    assert libs.plant_lists.get_list(a).entries[0].species.common_name == "Moonflower X"


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({}, "name_required"),
        ({"family": "Rosaceae"}, "name_required"),
        ({"common_name": "A", "cycle": "forever"}, "invalid_value"),
        ({"common_name": "A", "sun_requirement": "very_sunny"}, "invalid_value"),
        ({"common_name": "A", "functions": ["flying"]}, "invalid_value"),
        ({"common_name": "A", "max_height_cm": -5}, "out_of_range"),
        ({"common_name": "A", "hardiness_zone_min": 40}, "out_of_range"),
        ({"common_name": "A", "ph_max": 20}, "out_of_range"),
        ({"common_name": "A", "min_height_cm": 200, "max_height_cm": 100}, "range_inverted"),
        ({"common_name": "A", "ph_min": 9, "ph_max": 5}, "range_inverted"),
        ({"common_name": "A", "edible": "yes"}, "not_a_boolean"),
        ({"common_name": "A", "frost_tolerance": "icy"}, "invalid_value"),
        ({"common_name": "A", "source_id": "x"}, "unknown_field"),
        ({"common_name": "A", "raw_data": {}}, "unknown_field"),
        ({"common_name": "A", "data_source": "perenual"}, "unknown_field"),
        ({"common_name": "A", "usda_symbol": "SOLY2"}, "unknown_field"),
        ({"common_name": "A", "nonsense": 1}, "unknown_field"),
        ({"common_name": None}, "invalid_value"),
    ],
)
def test_a_bad_custom_plant_is_refused_and_nothing_is_written(
    ctx: OpContext, libs: Libraries, fields: dict[str, Any], code: str
) -> None:
    refused(code, ops.save_custom_plant, ctx, libs, fields=fields)


def test_custom_plant_refusals_on_existing_plants(ctx: OpContext, libs: Libraries) -> None:
    plant_id = ops.save_custom_plant(ctx, fields={"common_name": "A", "max_height_cm": 50})["plant_id"]
    refused("unknown_plant", ops.save_custom_plant, ctx, libs, plant_id="nope",
            fields={"family": "x"})
    refused("unknown_plant", ops.delete_custom_plant, ctx, libs, plant_id="nope")
    refused("range_inverted", ops.save_custom_plant, ctx, libs, plant_id=plant_id,
            fields={"min_height_cm": 80})
    refused("not_clearable", ops.save_custom_plant, ctx, libs, plant_id=plant_id, fields={},
            clear_fields=["common_name"])
    refused("name_required", ops.save_custom_plant, ctx, libs, plant_id=plant_id,
            fields={"common_name": ""})


def test_a_lost_library_write_is_refused_and_the_memory_is_put_back(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``PlantLibrary._save`` swallows an OSError; the operation reads the file back."""
    plant_id = ops.save_custom_plant(ctx, fields={"common_name": "Keep", "max_height_cm": 50})["plant_id"]

    def refusing_write(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.atomic_write_text", refusing_write
    )
    before = libs.state()
    for call in (
        lambda: ops.save_custom_plant(ctx, plant_id=plant_id, fields={"max_height_cm": 99}),
        lambda: ops.save_custom_plant(ctx, fields={"common_name": "New"}),
        lambda: ops.delete_custom_plant(ctx, plant_id=plant_id),
    ):
        with pytest.raises(OperationRefused) as caught:
            call()
        assert caught.value.code == "save_failed"
        assert libs.state() == before
    with pytest.raises(OperationRefused) as delete_caught:
        ops.delete_custom_plant(ctx, plant_id=plant_id)
    assert delete_caught.value.code == "save_failed"
    assert isinstance(delete_caught.value.__cause__, OSError), (
        "the delete operation keeps the OS error as its cause for the save-error dialog"
    )
    assert libs.plants.get_plant(plant_id).max_height_cm == 50


def test_deleting_a_custom_plant_leaves_a_placed_plants_data_alone(
    ctx: OpContext, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.items import CircleItem

    plant_id = ops.save_custom_plant(ctx, fields={"common_name": "Placed"})["plant_id"]
    scene = CanvasScene()
    item = CircleItem(center_x=500, center_y=500, radius=30, object_type=ObjectType.PERENNIAL)
    item.metadata["plant_species"] = libs.plants.get_plant(plant_id).to_dict()
    scene.addItem(item)
    ops.delete_custom_plant(ctx, plant_id=plant_id)
    assert item.metadata["plant_species"]["common_name"] == "Placed"
    assert item.metadata["plant_species"]["source_id"] == plant_id


def test_a_record_that_json_changes_is_not_mistaken_for_a_lost_write(
    ctx: OpContext, libs: Libraries
) -> None:
    """to_dict() may hold a tuple; the file holds a list. The read-back compares as JSON."""
    made = ops.save_custom_plant(
        ctx, fields={"common_name": "Tuple", "raw_data": {"pair": (1, 2)}}, trusted=True)
    assert libs.plants.stored_record(made["plant_id"])["raw_data"] == {"pair": [1, 2]}


def test_a_record_that_cannot_be_written_as_json_is_refused_before_the_file_is_touched(
    ctx: OpContext, libs: Libraries
) -> None:
    before = libs.state()
    with pytest.raises(OperationRefused) as caught:
        ops.save_custom_plant(
            ctx, fields={"common_name": "Set", "raw_data": {"bad": {1, 2}}}, trusted=True)
    assert caught.value.code == "invalid_value" and "raw_data" in str(caught.value)
    assert libs.state() == before, "not even the file was opened for writing"


def test_a_trusted_save_over_an_existing_provider_id_restores_it_when_the_write_is_lost(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = ops.save_custom_plant(ctx, fields={"common_name": "First"})["plant_id"]
    before = libs.state()

    def refusing_write(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.atomic_write_text", refusing_write
    )
    with pytest.raises(OperationRefused):
        ops.save_custom_plant(
            ctx, fields={"common_name": "Second", "source_id": made}, trusted=True)
    assert libs.state() == before
    assert libs.plants.get_plant(made).common_name == "First"


def test_a_failed_import_never_names_a_folder_on_disk(
    ctx: OpContext, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(_text: str) -> None:
        raise OSError(13, "Permission denied", str(libs.root / "plant_lists.json"))

    monkeypatch.setattr(libs.plant_lists, "import_list_from_json", failing)
    with pytest.raises(OperationRefused) as caught:
        ops.import_plant_list(ctx, json_text="{}")
    assert str(libs.root) not in str(caught.value) and "PermissionError" in str(caught.value)


def test_a_long_gui_text_is_still_taken(ctx: OpContext, libs: Libraries) -> None:
    """The limits guard a runaway agent; a person never reaches them in a field."""
    ops.create_plant_list(ctx, name="n" * 1500)
    ops.save_seed_packet(ctx, fields={"species_name": "Pea", "notes": "x" * 50_000})
    assert libs.seeds.all()[0].notes == "x" * 50_000
    refused("too_long", ops.create_plant_list, ctx, libs, name="n" * (ops.MAX_NAME + 1))
