"""Parity scenarios: the libraries kept outside the plan (``agent_api/tools/libraries.py``, #822).

Plant lists, the favourites, the seed inventory and the custom plants are app-wide, so
every write is declared ``not_undoable``: the harness asserts that no command was pushed
and that a refusal changes neither the plan nor the undo stack; each check proves the
store changed (through the read tools an agent has). The harness builds its app on
temporary stores (``tests/library_helpers.isolate_app_libraries``); they are NOT reset
between scenarios, so a set-up makes what it needs and a check looks for it by id.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import make, plant, rectangle


def _lists(h: Harness) -> dict[str, dict[str, Any]]:
    return {pl["list_id"]: pl for pl in h.setup("list_plant_lists")["lists"]}


def _list(h: Harness, bag: Bag, key: str = "list", name: str = "Scenario list") -> None:
    bag[key] = h.setup("create_plant_list", {"name": name})["list_id"]


def _entry(h: Harness, bag: Bag) -> None:
    _list(h, bag)
    bag["entry"] = h.setup(
        "add_plant_list_entry", {"list_id": bag["list"], "species_key": "tomato", "note": "n"}
    )["entry_id"]


def _two_lists_and_entry(h: Harness, bag: Bag) -> None:
    _entry(h, bag)
    _list(h, bag, "other", "Other list")


def _list_and_plant(h: Harness, bag: Bag) -> None:
    _list(h, bag)
    plant(h, bag)
    rectangle(h, bag)


def _no_favourite(h: Harness, bag: Bag) -> None:
    """The favourites list is app-wide and survives ``h.reset()``: start without tomato."""
    h.call("set_favorite", {"species_key": "tomato", "favorite": False})  # refused if absent


def _favourite(h: Harness, bag: Bag) -> None:
    _no_favourite(h, bag)
    h.setup("set_favorite", {"species_key": "tomato", "favorite": True})


def _packet(h: Harness, bag: Bag) -> None:
    bag["packet"] = h.setup(
        "save_seed_packet", {"species_name": "Carrot", "quantity": 40}
    )["packet_id"]


def _custom(h: Harness, bag: Bag) -> None:
    bag["custom"] = h.setup(
        "save_custom_plant", {"common_name": "Scenario thyme", "max_height_cm": 30}
    )["plant_id"]


def _listed(name: str) -> object:
    def check(h: Harness, bag: Bag, result: Result) -> None:
        assert name in {pl["name"] for pl in _lists(h).values()}

    return check


def _check_create(h: Harness, bag: Bag, result: Result) -> None:
    made = _lists(h)[result.value()["list_id"]]
    assert (made["name"], made["description"], made["entries"]) == ("Summer", "warm", [])
    assert result.value()["undoable"] is False


def _check_rename(h: Harness, bag: Bag, result: Result) -> None:
    assert _lists(h)[bag["list"]]["name"] == "Renamed"


def _check_delete(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["list"] not in _lists(h)
    assert "favorites" in _lists(h)


def _check_add_from_plant(h: Harness, bag: Bag, result: Result) -> None:
    entries = _lists(h)[bag["list"]]["entries"]
    assert [e["entry_id"] for e in entries] == [result.value()["entry_id"]]
    assert entries[0]["common_name"].lower() == "tomato"


def _check_add_by_key(h: Harness, bag: Bag, result: Result) -> None:
    entries = _lists(h)[bag["list"]]["entries"]
    assert [e["note"] for e in entries] == ["by key"]


def _check_update(h: Harness, bag: Bag, result: Result) -> None:
    lists = _lists(h)
    assert lists[bag["list"]]["entries"] == []
    moved = lists[bag["other"]]["entries"]
    assert [(e["entry_id"], e["note"]) for e in moved] == [(bag["entry"], "moved")]
    assert result.value()["list_id"] == bag["other"]


def _check_update_note(h: Harness, bag: Bag, result: Result) -> None:
    assert _lists(h)[bag["list"]]["entries"][0]["note"] == "only the note"


def _check_remove(h: Harness, bag: Bag, result: Result) -> None:
    assert _lists(h)[bag["list"]]["entries"] == []


def _check_favourite_on(h: Harness, bag: Bag, result: Result) -> None:
    names = [e["common_name"].lower() for e in _lists(h)["favorites"]["entries"]]
    assert "tomato" in names


def _check_favourite_off(h: Harness, bag: Bag, result: Result) -> None:
    names = [e["common_name"].lower() for e in _lists(h)["favorites"]["entries"]]
    assert "tomato" not in names


def _check_import(h: Harness, bag: Bag, result: Result) -> None:
    copy = _lists(h)[result.value()["list_id"]]
    assert copy["list_id"] != bag["list"]
    assert [e["note"] for e in copy["entries"]] == ["n"]


def _export(h: Harness, bag: Bag) -> None:
    _entry(h, bag)
    bag["json"] = h.setup("export_plant_list", {"list_id": bag["list"]})["json_text"]


def _check_export(h: Harness, bag: Bag, result: Result) -> None:
    document = json.loads(result.value()["json_text"])
    assert document["type"] == "open_garden_planner_plant_list"
    assert [e["note"] for e in document["list"]["entries"]] == ["n"]
    assert result.value()["name"] == "Scenario list"


def _check_lists_read(h: Harness, bag: Bag, result: Result) -> None:
    lists = result.value()["lists"]
    assert lists[0]["list_id"] == "favorites" and lists[0]["is_favorites"] is True
    assert bag["list"] in {pl["list_id"] for pl in lists}


def _packets(h: Harness) -> dict[str, dict[str, Any]]:
    return {p["packet_id"]: p for p in h.setup("list_seed_packets")["packets"]}


def _check_packet_added(h: Harness, bag: Bag, result: Result) -> None:
    packet = _packets(h)[result.value()["packet_id"]]
    assert (packet["species_name"], packet["quantity"], packet["quantity_unit"]) == (
        "Tomato", 20.0, "seeds")


def _check_packet_used(h: Harness, bag: Bag, result: Result) -> None:
    packet = _packets(h)[bag["packet"]]
    assert packet["quantity"] == 0.0 and packet["species_name"] == "Carrot"


def _check_packet_deleted(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["packet"] not in _packets(h)


def _check_packets_read(h: Harness, bag: Bag, result: Result) -> None:
    packets = {p["packet_id"]: p for p in result.value()["packets"]}
    assert packets[bag["packet"]]["species_name"] == "Carrot"
    assert packets[bag["packet"]]["viability"] in ("good", "reduced", "expired", "unknown")


def _customs(h: Harness) -> dict[str, dict[str, Any]]:
    return {p["plant_id"]: p["species"] for p in h.setup("list_custom_plants")["plants"]}


def _check_custom_added(h: Harness, bag: Bag, result: Result) -> None:
    species = _customs(h)[result.value()["plant_id"]]
    assert (species["common_name"], species["max_height_cm"]) == ("Scenario sage", 60)
    assert species["data_source"] == "custom"


def _check_custom_changed(h: Harness, bag: Bag, result: Result) -> None:
    species = _customs(h)[bag["custom"]]
    assert species["max_height_cm"] == 45 and species["common_name"] == "Scenario thyme"


def _check_custom_deleted(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["custom"] not in _customs(h)


def _check_customs_read(h: Harness, bag: Bag, result: Result) -> None:
    plants = {p["plant_id"]: p["species"] for p in result.value()["plants"]}
    assert plants[bag["custom"]]["common_name"] == "Scenario thyme"


def _custom_and_plant(h: Harness, bag: Bag) -> None:
    """A Tomato plant whose footprint follows the species, and a custom mint record."""
    make(h, bag, "plant", object_type="PERENNIAL", x=500.0, y=500.0, radius=20.0)
    h.setup("set_species", {"item_id": bag["plant"], "species": "Tomato"})
    bag["custom"] = h.setup(
        "save_custom_plant",
        {"common_name": "Scenario mint", "scientific_name": "Mentha scenario",
         "family": "Lamiaceae", "max_spread_cm": 80},
    )["plant_id"]


def _custom_and_rect(h: Harness, bag: Bag) -> None:
    _custom_and_plant(h, bag)
    rectangle(h, bag)


def _custom_applied(h: Harness, bag: Bag) -> None:
    _custom_and_plant(h, bag)
    h.setup("apply_custom_species", {"item_id": bag["plant"], "plant_id": bag["custom"]})


def _locked_custom_and_plant(h: Harness, bag: Bag) -> None:
    layer = h.setup("create_layer", {"name": "Locked"})["layer_id"]
    _custom_and_plant(h, bag)
    h.setup("set_layer_property", {"layer_id": layer, "locked": True})


def _check_custom_applied(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert (value["item_id"], value["plant_id"]) == (bag["plant"], bag["custom"]), value
    assert value["scientific_name"] == "Mentha scenario", value
    assert value["radius_cm"] == 40.0, value  # the footprint followed max_spread 80
    assert "max_spread_cm" in value["changed_fields"], value
    species = h.setup("get_plant_details", {"item_id": bag["plant"]})["species"]
    assert species["source_id"] == bag["custom"], species
    assert species["scientific_name"] == "Mentha scenario", species


def _edited_tomato_record(h: Harness, bag: Bag) -> None:
    """A custom copy of Tomato whose family and demand differ from the bundled record."""
    make(h, bag, "plant", object_type="PERENNIAL", x=500.0, y=500.0, radius=20.0)
    h.setup("set_species", {"item_id": bag["plant"], "species": "Tomato"})
    bag["custom"] = h.setup(
        "save_custom_plant",
        {"common_name": "Custom tomato", "scientific_name": "Solanum lycopersicum",
         "family": "Customaceae", "nutrient_demand": "light", "max_spread_cm": 45},
    )["plant_id"]


def _hand_placed_tomato(h: Harness, bag: Bag) -> None:
    """A Tomato whose footprint was resized by hand (not the species' own size)."""
    make(h, bag, "plant", object_type="PERENNIAL", x=500.0, y=500.0, radius=20.0)
    h.setup("set_species", {"item_id": bag["plant"], "species": "Tomato"})
    h.setup("resize_object", {"item_id": bag["plant"], "radius": 60.0})
    bag["custom"] = h.setup(
        "save_custom_plant",
        {"common_name": "Scenario mint", "scientific_name": "Mentha scenario",
         "max_spread_cm": 80},
    )["plant_id"]


def _check_family_kept(h: Harness, bag: Bag, result: Result) -> None:
    """The library record's edited family and demand win over the bundled overlay."""
    species = h.setup("get_plant_details", {"item_id": bag["plant"]})["species"]
    assert species["family"] == "Customaceae", species
    assert species["nutrient_demand"] == "light", species


def _check_hand_placed_kept(h: Harness, bag: Bag, result: Result) -> None:
    """A hand-placed footprint is not shrunk by a species edit, as in the panel."""
    value = result.value()
    assert value["radius_cm"] == 60.0, value
    assert value["changed_fields"], value


def _export_pack(h: Harness, bag: Bag) -> None:
    """A custom plant and a seed packet, exported to a .ogplib file."""
    bag["export_plant"] = h.setup(
        "save_custom_plant", {"common_name": "Export thyme", "max_height_cm": 30}
    )["plant_id"]
    bag["export_packet"] = h.setup(
        "save_seed_packet", {"species_name": "Export tomato", "quantity": 12}
    )["packet_id"]
    bag["archive"] = str(Path(bag["files"]) / "library-export.ogplib")
    h.setup("export_library", {"file_path": bag["archive"]})


def _check_export_library(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["format"] == "ogplib"
    assert Path(value["file_path"]) == Path(bag["archive"])
    assert value["counts"]["custom_plants"] >= 1
    assert value["counts"]["seed_inventory"] >= 1
    with zipfile.ZipFile(bag["archive"]) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
    assert {"manifest.json", "custom_plants.json", "seed_inventory.json"} <= names
    assert manifest["format"] == "open-garden-planner-library"
    assert manifest["format_version"] == 1
    assert manifest["counts"] == value["counts"]


def _importable_archive(h: Harness, bag: Bag) -> None:
    """An archive whose custom plant and seed packet were then deleted from the library."""
    _export_pack(h, bag)
    h.setup("delete_custom_plant", {"plant_id": bag["export_plant"]})
    h.setup("delete_seed_packet", {"packet_id": bag["export_packet"]})
    assert bag["export_plant"] not in _customs(h)
    assert bag["export_packet"] not in _packets(h)


def _check_import_library(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["format"] == "ogplib"
    assert value["added"]["custom_plants"] >= 1
    assert value["added"]["seed_inventory"] >= 1
    assert value["total_added"] == sum(value["added"].values())
    assert bag["export_plant"] in _customs(h)
    assert bag["export_packet"] in _packets(h)


def _already_imported(h: Harness, bag: Bag) -> None:
    _importable_archive(h, bag)
    h.setup("import_library", {"file_path": bag["archive"]})


def _check_import_all_skipped(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["total_added"] == 0
    assert value["skipped"]["custom_plants"] >= 1
    assert value["skipped"]["seed_inventory"] >= 1
    assert bag["export_plant"] in _customs(h)
    assert bag["export_packet"] in _packets(h)


def _bad_archive(h: Harness, bag: Bag) -> None:
    path = Path(bag["files"]) / "bad.ogplib"
    path.write_text("not a zip archive", encoding="utf-8")
    bag["bad"] = str(path)


SCENARIOS: dict[str, Scenario] = {
    "list_plant_lists": Scenario(
        setup=_list, call={}, check=_check_lists_read,
    ),
    "export_plant_list": Scenario(
        setup=_export,
        call=lambda bag: {"list_id": bag["list"]},
        check=_check_export,
        refusals=(Refusal({"list_id": "no-such-list"}, "No plant list has the id"),),
    ),
    "create_plant_list": Scenario(
        call={"name": "Summer", "description": "warm"},
        check=_check_create,
        refusals=(
            Refusal({"name": "   "}, "A plant list needs a name", redo=True),
        ),
    ),
    "rename_plant_list": Scenario(
        setup=_list,
        call=lambda bag: {"list_id": bag["list"], "name": "Renamed"},
        check=_check_rename,
        refusals=(
            Refusal({"list_id": "favorites", "name": "x"}, "favourites list cannot be renamed"),
            Refusal(lambda bag: {"list_id": bag["list"], "name": "Scenario list"},
                    "is already called", setup=_list),
            Refusal({"list_id": "no-such-list", "name": "x"}, "No plant list has the id"),
        ),
    ),
    "delete_plant_list": Scenario(
        setup=_list,
        call=lambda bag: {"list_id": bag["list"]},
        check=_check_delete,
        refusals=(
            Refusal({"list_id": "favorites"}, "favourites list cannot be deleted"),
            Refusal({"list_id": "no-such-list"}, "No plant list has the id"),
        ),
    ),
    "add_plant_list_entry": Scenario(
        setup=_list_and_plant,
        call=lambda bag: {"list_id": bag["list"], "item_id": bag["plant"]},
        check=_check_add_from_plant,
        variants=(
            Variant(
                lambda bag: {"list_id": bag["list"], "species_key": "Tomato", "note": "by key"},
                check=_check_add_by_key,
            ),
        ),
        refusals=(
            Refusal(lambda bag: {"list_id": bag["list"]}, "Pass exactly one of species_key",
                    setup=_list_and_plant),
            Refusal(lambda bag: {"list_id": bag["list"], "item_id": bag["rect"]},
                    "does not apply to it", setup=_list_and_plant),
            Refusal(lambda bag: {"list_id": bag["list"], "species_key": "no such species at all"},
                    "No species in the catalogue", setup=_list_and_plant),
        ),
    ),
    "update_plant_list_entry": Scenario(
        setup=_two_lists_and_entry,
        call=lambda bag: {"list_id": bag["list"], "entry_id": bag["entry"],
                          "move_to_list_id": bag["other"], "note": "moved"},
        check=_check_update,
        variants=(
            Variant(
                lambda bag: {"list_id": bag["list"], "entry_id": bag["entry"],
                             "note": "only the note"},
                check=_check_update_note,
            ),
        ),
        refusals=(
            Refusal(lambda bag: {"list_id": bag["list"], "entry_id": bag["entry"]},
                    "Pass at least one of note", setup=_two_lists_and_entry),
            Refusal(lambda bag: {"list_id": bag["list"], "entry_id": "gone", "note": "x"},
                    "has no entry", setup=_two_lists_and_entry),
        ),
    ),
    "remove_plant_list_entry": Scenario(
        setup=_entry,
        call=lambda bag: {"list_id": bag["list"], "entry_id": bag["entry"]},
        check=_check_remove,
        refusals=(
            Refusal(lambda bag: {"list_id": bag["list"], "entry_id": "gone"},
                    "has no entry", setup=_entry),
        ),
    ),
    "set_favorite": Scenario(
        setup=_no_favourite,
        call={"species_key": "tomato", "favorite": True},
        check=_check_favourite_on,
        variants=(
            Variant({"species_key": "tomato", "favorite": False}, setup=_favourite,
                    check=_check_favourite_off),
        ),
        refusals=(
            Refusal({"species_key": "tomato", "favorite": True}, "is already a favourite",
                    setup=_favourite),
            Refusal({"species_key": "tomato", "favorite": False}, "is not a favourite",
                    setup=_no_favourite),
            Refusal({"species_key": "no such species at all", "favorite": True},
                    "No species in the catalogue"),
        ),
    ),
    "import_plant_list": Scenario(
        setup=_export,
        call=lambda bag: {"json_text": bag["json"]},
        check=_check_import,
        refusals=(
            Refusal({"json_text": "this is not json"}, "not a plant list the app can import"),
            Refusal({"json_text": "[1, 2, 3]"}, "not a plant list the app can import"),
        ),
    ),
    "list_seed_packets": Scenario(setup=_packet, call={}, check=_check_packets_read),
    "save_seed_packet": Scenario(
        call={"species_name": "Tomato", "quantity": 20},
        check=_check_packet_added,
        variants=(
            Variant(lambda bag: {"packet_id": bag["packet"], "quantity": 0}, setup=_packet,
                    check=_check_packet_used),
        ),
        refusals=(
            Refusal({"species_name": "Tomato", "quantity_unit": "bags"}, "must be 'seeds' or 'grams'"),
            Refusal({"quantity": 3}, "needs a species_name"),
            Refusal({"packet_id": "no-such-packet", "quantity": 1}, "No seed packet has the id"),
        ),
    ),
    "delete_seed_packet": Scenario(
        setup=_packet,
        call=lambda bag: {"packet_id": bag["packet"]},
        check=_check_packet_deleted,
        refusals=(Refusal({"packet_id": "no-such-packet"}, "No seed packet has the id"),),
    ),
    "list_custom_plants": Scenario(setup=_custom, call={}, check=_check_customs_read),
    "save_custom_plant": Scenario(
        call={"common_name": "Scenario sage", "max_height_cm": 60},
        check=_check_custom_added,
        variants=(
            Variant(lambda bag: {"plant_id": bag["custom"], "max_height_cm": 45}, setup=_custom,
                    check=_check_custom_changed),
        ),
        refusals=(
            Refusal({"family": "Lamiaceae"}, "needs a scientific_name or a common_name"),
            Refusal({"common_name": "X", "cycle": "forever"}, "cycle must be one of"),
            Refusal({"common_name": "X", "min_height_cm": 90, "max_height_cm": 10},
                    "is greater than max_height_cm"),
            Refusal({"plant_id": "no-such-plant", "family": "x"}, "No custom plant has the id"),
        ),
    ),
    "delete_custom_plant": Scenario(
        setup=_custom,
        call=lambda bag: {"plant_id": bag["custom"]},
        check=_check_custom_deleted,
        refusals=(Refusal({"plant_id": "no-such-plant"}, "No custom plant has the id"),),
    ),
    "apply_custom_species": Scenario(
        setup=_custom_and_plant,
        call=lambda bag: {"item_id": bag["plant"], "plant_id": bag["custom"]},
        check=_check_custom_applied,
        variants=(
            # #1168: the library record's edited family/demand win over the bundled overlay
            Variant(lambda bag: {"item_id": bag["plant"], "plant_id": bag["custom"]},
                    setup=_edited_tomato_record, check=_check_family_kept),
            # ... and a hand-placed footprint is not shrunk by the edit
            Variant(lambda bag: {"item_id": bag["plant"], "plant_id": bag["custom"]},
                    setup=_hand_placed_tomato, check=_check_hand_placed_kept),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["plant"], "plant_id": "no-such-plant"},
                    "No custom plant has the id", setup=_custom_and_plant, redo=True),
            Refusal(lambda bag: {"item_id": bag["rect"], "plant_id": bag["custom"]},
                    "not a plant, so apply_custom_species does not apply",
                    setup=_custom_and_rect),
            Refusal(lambda bag: {"item_id": bag["plant"], "plant_id": bag["custom"]},
                    "is on a locked layer", setup=_locked_custom_and_plant),
            Refusal(lambda bag: {"item_id": bag["plant"], "plant_id": bag["custom"]},
                    "already has exactly this species record", setup=_custom_applied),
        ),
    ),
    # -- #767: export / import the whole user library as one .ogplib --------------------
    "export_library": Scenario(
        setup=_export_pack,
        call=lambda bag: {"file_path": bag["archive"]},
        check=_check_export_library,
        refusals=(
            Refusal(lambda bag: {"file_path": str(Path(bag["files"]) / "missing" / "x.ogplib")},
                    "Parent directory does not exist", redo=True),
        ),
    ),
    "import_library": Scenario(
        setup=_importable_archive,
        call=lambda bag: {"file_path": bag["archive"]},
        check=_check_import_library,
        variants=(
            Variant(lambda bag: {"file_path": bag["archive"]}, setup=_already_imported,
                    check=_check_import_all_skipped),
        ),
        refusals=(
            Refusal(lambda bag: {"file_path": str(Path(bag["files"]) / "missing.ogplib")},
                    "No such file"),
            Refusal(lambda bag: {"file_path": bag["bad"]},
                    "not an Open Garden Planner library archive", setup=_bad_archive),
        ),
    ),
}
