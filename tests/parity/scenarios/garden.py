"""Parity scenarios: garden (``agent_api/tools/garden.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import (
    bed,
    grouped_pair,
    hold_distance,
    make,
    plant,
    rectangle,
)

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_TASK = f"No manual task has id '{UNKNOWN}'"
YEAR = 2026
SLOT = {
    "species_key": "lactuca sativa",
    "common_name": "Lettuce",
    "start_date": "2026-04-01",
    "end_date": "2026-05-31",
    "notes": "",
}


def _bed(h: Harness, bag: Bag) -> None:
    bed(h, bag)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _plant_and_rect(h: Harness, bag: Bag) -> None:
    plant(h, bag, x=1500.0, y=1500.0)
    rectangle(h, bag)


def _bed_and_loose_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag, x=1500.0, y=1500.0)
    rectangle(h, bag)


def _planned_bed(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    h.setup("set_succession_plan", {"bed_id": bag["bed"], "entries": [SLOT], "year": YEAR})


def _task(h: Harness, bag: Bag) -> None:
    bag["task"] = h.setup("add_manual_task", {"title": "Order seed", "date": "2026-03-01"})[
        "task_id"
    ]


def _check_value(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() is not None


# -- garden records (#820) ----------------------------------------------------------
NO_PEST = "has no pest or disease entry with id"
NO_HARVEST = "has no harvest entry with id"
NO_SOIL = "has no soil test with id"
NO_NOTE = f"No journal note has id {UNKNOWN}"


def _bed_with_pest(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    bag["pest"] = h.setup(
        "add_pest_log", {"target_id": bag["bed"], "name": "Aphids", "date": "2026-05-01"}
    )["record_id"]


def _bed_with_harvest(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    bag["harvest"] = h.setup(
        "add_harvest_record", {"target_id": bag["bed"], "quantity": 2, "date": "2026-05-01"}
    )["record_id"]


def _check_harvest_listed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert [r["quantity"] for r in value["records"]] == [2.0]
    assert value["records"][0]["record_id"] == bag["harvest"]


def _bed_with_soil_test(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    h.setup("record_soil_test",
            {"bed_id": bag["bed"], "ph": 6.5, "n_level": 2, "test_date": "2026-04-01"})
    bag["soil"] = h.setup("list_soil_tests", {"bed_id": bag["bed"]})["records"][0]["record_id"]


def _bed_with_lab_soil_test(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    h.setup("record_lab_soil_test",
            {"bed_id": bag["bed"], "date": "2026-04-01",
             "ppm": {"n_ppm": 40.0, "p_ppm": 12.5}, "ph": 6.5})
    bag["lab_soil"] = h.setup("list_soil_tests", {"bed_id": bag["bed"]})["records"][0][
        "record_id"
    ]


def _check_soil_listed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert [r["ph"] for r in value["records"]] == [6.5]
    assert value["records"][0]["record_id"] == bag["soil"]


def _journal_note(h: Harness, bag: Bag) -> None:
    added = h.setup("add_journal_note", {"x": 400.0, "y": 300.0, "text": "Frogs",
                                         "date": "2026-05-01"})
    bag["note"], bag["pin"] = added["record_id"], added["pin_id"]


def _journal_note_and_harvest(h: Harness, bag: Bag) -> None:
    """A pinned note, and the pin-less note a harvest entry keeps (``bag["harvest_note"]``)."""
    _journal_note(h, bag)
    bed(h, bag)
    h.setup("add_harvest_record", {"target_id": bag["bed"], "quantity": 2, "date": "2026-06-01"})
    bag["harvest_note"] = h.setup("list_harvest_records", {})["records"][0]["journal_note_id"]


def _check_journal_listed(h: Harness, bag: Bag, result: Result) -> None:
    notes = result.value()["notes"]
    pinned = [n for n in notes if n["has_pin"]]
    assert [(n["note_id"], n["pin_id"], n["x"], n["y"]) for n in pinned] == [
        (bag["note"], bag["pin"], 400.0, 300.0)]
    assert len(notes) - len(pinned) == (1 if "harvest_note" in bag else 0)  # the pin-less one


def _check_journal_added(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["pin_id"] and value["target_id"] is None
    [note] = h.setup("list_journal_notes")["notes"]
    assert (note["note_id"], note["pin_id"], note["x"], note["y"]) == (
        value["record_id"], value["pin_id"], 400.0, 300.0)


def _check_pest_listed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert [r["name"] for r in value["records"]] == ["Aphids"]
    assert value["records"][0]["record_id"] == bag["pest"]


def _check_record_result(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["record_id"] and value["undo_description"]
    assert value["action"] == result.tool


def _held_plant(h: Harness, bag: Bag) -> None:
    """A plant held at its distance from a rectangle (#825)."""
    _plant_and_rect(h, bag)
    hold_distance(h, bag["plant"], bag["rect"])


_GRID = {"species": "Tomato", "x": 500.0, "y": 500.0, "rows": 2, "columns": 3,
         "width_cm": 300.0, "height_cm": 200.0}


def _a_bed(h: Harness, bag: Bag) -> None:
    """A raised bed of 300 x 200 cm centred where the grid is: it holds all six plants."""
    bed(h, bag)


def _check_grid(bed_key: str | None, *, grouped: bool):  # type: ignore[no-untyped-def]
    def check(h: Harness, bag: Bag, result: Result) -> None:
        value = result.value()
        assert len(value["item_ids"]) == 6
        assert (value["group_id"] is not None) is grouped
        wanted = bag[bed_key] if bed_key is not None else None
        assert value["parent_bed_ids"] == [wanted] * 6, value["parent_bed_ids"]

    return check


def _recipe_tree(h: Harness, bag: Bag) -> None:
    tree = make(h, bag, "tree", object_type="TREE", x=800.0, y=600.0, radius=80.0)
    h.setup("set_species", {"item_id": tree, "species": "Apple Tree"})


SCENARIOS: dict[str, Scenario] = {
    # -- reads -----------------------------------------------------------------
    # -- the custom 3D recipe (#1040) --------------------------------------------
    "list_plant_archetypes": Scenario(call={}, check=_check_value),
    "set_plant_recipe": Scenario(
        setup=_recipe_tree,
        call=lambda bag: {
            "item_id": bag["tree"], "target": "instance",
            "recipe": {"crown": {"shape": "vase", "lobe_bias_strength": 0.25}},
        },
        refusals=(
            Refusal(lambda bag: {"item_id": bag["bed"], "recipe": {"archetype": "mound"}},
                    "so set_plant_recipe does not apply to it", setup=_bed),
            Refusal(lambda bag: {"item_id": bag["tree"], "recipe": {"crown": {"shape": "nope"}}},
                    "crown.shape must be one of", setup=_recipe_tree, redo=True),
        ),
    ),
    "suggest_companions": Scenario(call={"species_key": "Tomato"}, check=_check_value),
    "find_compatible_sets": Scenario(
        call={"candidates": ["Tomato", "Basil", "Carrot", "Lettuce"], "size": 2},
        check=_check_value,
    ),
    "find_sets_for_bed": Scenario(call={"bed_plants": ["Tomato"], "size": 2}, check=_check_value),
    "check_placement": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"species_key": "Basil", "bed_id": bag["bed"]},
        check=_check_value,
    ),
    "get_succession_plan": Scenario(
        setup=_bed, call=lambda bag: {"bed_id": bag["bed"], "year": YEAR}, check=_check_value
    ),
    "find_succession_gaps": Scenario(
        setup=_bed, call=lambda bag: {"bed_id": bag["bed"], "year": YEAR}, check=_check_value
    ),
    "suggest_succession": Scenario(
        setup=_bed,
        call=lambda bag: {
            "bed_id": bag["bed"], "gap_start": "2026-06-01", "gap_end": "2026-08-31"
        },
        check=_check_value,
    ),
    "get_tasks": Scenario(setup=_task, call={}, check=_check_value),
    "get_task_calendar": Scenario(call={"year": YEAR}, check=_check_value),
    "get_soil_status": Scenario(setup=_bed, call={}, check=_check_value),
    "recommend_amendments": Scenario(
        setup=_bed, call=lambda bag: {"bed_id": bag["bed"]}, check=_check_value
    ),
    "get_soil_mismatches": Scenario(setup=_bed_with_plant, call={}, check=_check_value),
    # -- writes ----------------------------------------------------------------
    "set_succession_plan": Scenario(
        setup=_bed,
        call=lambda bag: {"bed_id": bag["bed"], "entries": [SLOT], "year": YEAR},
        variants=(
            Variant(lambda bag: {"bed_id": bag["bed"], "entries": [], "year": YEAR},
                    setup=_planned_bed),
        ),
        refusals=(
            Refusal(
                lambda bag: {"bed_id": bag["bed"], "entries": [SLOT, SLOT], "year": YEAR},
                "Entries 0 and 1 overlap",
            ),
            Refusal({"bed_id": UNKNOWN, "entries": [SLOT], "year": YEAR},
                    f"No object with id '{UNKNOWN}' exists in this plan", redo=True),
        ),
    ),
    "add_manual_task": Scenario(
        call={"title": "Order seed", "date": "2026-03-01", "notes": "early"},
        refusals=(
            Refusal({"title": "   "}, "title is required and must not be empty"),
            Refusal({"title": "Order seed", "date": "tomorrow"}, "date='tomorrow' is not an ISO date"),
        ),
    ),
    "edit_manual_task": Scenario(
        setup=_task,
        call=lambda bag: {"task_id": bag["task"], "title": "Order more seed"},
        refusals=(Refusal({"task_id": UNKNOWN, "title": "x"}, NO_TASK, setup=_task),),
    ),
    "delete_manual_task": Scenario(
        setup=_task,
        call=lambda bag: {"task_id": bag["task"]},
        refusals=(Refusal({"task_id": UNKNOWN}, NO_TASK, setup=_task),),
    ),
    "record_soil_test": Scenario(
        setup=_bed,
        call=lambda bag: {
            "bed_id": bag["bed"], "ph": 6.5, "n_level": 2, "test_date": "2026-04-01"
        },
        variants=(Variant({"ph": 7.1, "test_date": "2026-05-01"}),),
        refusals=(Refusal(lambda bag: {"bed_id": bag["bed"], "n_level": 40},
                            "is outside the Rapitest kit scale (0-4)"),),
    ),
    "set_species": Scenario(
        setup=_plant_and_rect,
        call=lambda bag: {"item_id": bag["plant"], "species": "Basil"},
        variants=(
            Variant(lambda bag: {"item_id": bag["plant"], "species": "Basil",
                                 "apply_database_size": True}),
            Variant(lambda bag: {"item_id": bag["plant"], "species": None}),
            # #825: a plant that is a member of a turned group takes a species
            Variant(lambda bag: {"item_id": bag["bench"], "species": "Basil"},
                    setup=grouped_pair),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "species": "Basil"},
                    "is a GENERIC_RECTANGLE, not a plant, so set_species does not apply"),
            # #825: a species resizes the plant; a DISTANCE blocks a resize
            Refusal(lambda bag: {"item_id": bag["plant"], "species": "Zucchini"},
                    "which a resize would break", setup=_held_plant),
        ),
    ),
    "set_parent_bed": Scenario(
        setup=_bed_and_loose_plant,
        call=lambda bag: {"item_id": bag["plant"], "bed_id": bag["bed"]},
        variants=(
            Variant(lambda bag: {"item_id": bag["plant"], "bed_id": None}, setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["plant"], "bed_id": bag["rect"]},
                    "is a GENERIC_RECTANGLE, which cannot hold plants"),
        ),
    ),
    # -- garden records (#820): pest and disease --------------------------------------
    "list_pest_logs": Scenario(
        setup=_bed_with_pest,
        call=lambda bag: {"target_id": bag["bed"]},
        check=_check_pest_listed,
        refusals=(Refusal({"target_id": UNKNOWN}, "exists in this plan"),),
    ),
    "add_pest_log": Scenario(
        setup=_bed,
        call=lambda bag: {"target_id": bag["bed"], "name": "Aphids", "severity": "medium"},
        check=_check_record_result,
        variants=(
            Variant(lambda bag: {"target_id": bag["plant"], "name": "Mildew",
                                 "entry_type": "disease", "resolved": True},
                    setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"target_id": bag["bed"], "name": "  "},
                    "name must say what was seen", redo=True),
            Refusal(lambda bag: {"target_id": bag["bed"], "name": "Aphids", "severity": "severe"},
                    "is not one of low, medium, high"),
            Refusal(lambda bag: {"target_id": bag["rect"], "name": "Aphids"},
                    "not a bed, container, trellis or plant", setup=_plant_and_rect),
        ),
    ),
    "edit_pest_log": Scenario(
        setup=_bed_with_pest,
        call=lambda bag: {"target_id": bag["bed"], "record_id": bag["pest"], "resolved": True},
        check=_check_record_result,
        variants=(
            Variant(lambda bag: {"target_id": bag["bed"], "record_id": bag["pest"],
                                 "name": "Mildew", "entry_type": "disease", "severity": "high"}),
        ),
        refusals=(
            Refusal(lambda bag: {"target_id": bag["bed"], "record_id": UNKNOWN, "resolved": True},
                    NO_PEST, setup=_bed_with_pest, redo=True),
            Refusal(lambda bag: {"target_id": bag["bed"], "record_id": bag["pest"]},
                    "Pass at least one field to change"),
        ),
    ),
    "delete_pest_log": Scenario(
        setup=_bed_with_pest,
        call=lambda bag: {"target_id": bag["bed"], "record_id": bag["pest"]},
        check=_check_record_result,
        refusals=(Refusal(lambda bag: {"target_id": bag["bed"], "record_id": UNKNOWN},
                          NO_PEST, setup=_bed_with_pest),),
    ),
    # -- garden records (#820): harvest ----------------------------------------------
    "list_harvest_records": Scenario(
        setup=_bed_with_harvest,
        call=lambda bag: {"target_id": bag["bed"]},
        check=_check_harvest_listed,
        refusals=(Refusal({"target_id": UNKNOWN}, "exists in this plan"),),
    ),
    "add_harvest_record": Scenario(
        setup=_bed,
        call=lambda bag: {"target_id": bag["bed"], "quantity": 2, "unit": "kg"},
        check=_check_record_result,
        variants=(
            # a plant with a species: the entry caches it, and the journal note rides along
            Variant(lambda bag: {"target_id": bag["plant"], "quantity": 1.5, "unit": "bunch",
                                 "date": "2026-06-01"},
                    setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"target_id": bag["bed"], "quantity": 0},
                    "must be a finite number above 0", redo=True),
            Refusal(lambda bag: {"target_id": bag["bed"], "quantity": 1, "unit": " "},
                    "unit must name what the quantity is counted in"),
            Refusal(lambda bag: {"target_id": bag["rect"], "quantity": 1},
                    "not a bed, container, trellis or plant", setup=_plant_and_rect),
        ),
    ),
    "edit_harvest_record": Scenario(
        setup=_bed_with_harvest,
        call=lambda bag: {"target_id": bag["bed"], "record_id": bag["harvest"], "quantity": 3},
        check=_check_record_result,
        variants=(
            Variant(lambda bag: {"target_id": bag["bed"], "record_id": bag["harvest"],
                                 "date": "2026-07-01", "unit": "pcs", "notes": "ripe"}),
        ),
        refusals=(
            Refusal(lambda bag: {"target_id": bag["bed"], "record_id": UNKNOWN, "quantity": 3},
                    NO_HARVEST, setup=_bed_with_harvest, redo=True),
            Refusal(lambda bag: {"target_id": bag["bed"], "record_id": bag["harvest"]},
                    "Pass at least one field to change"),
        ),
    ),
    "delete_harvest_record": Scenario(
        setup=_bed_with_harvest,
        call=lambda bag: {"target_id": bag["bed"], "record_id": bag["harvest"]},
        check=_check_record_result,
        refusals=(Refusal(lambda bag: {"target_id": bag["bed"], "record_id": UNKNOWN},
                          NO_HARVEST, setup=_bed_with_harvest),),
    ),
    # -- garden records (#820): soil tests --------------------------------------------
    "list_soil_tests": Scenario(
        setup=_bed_with_soil_test,
        call=lambda bag: {"bed_id": bag["bed"]},
        check=_check_soil_listed,
        refusals=(Refusal({"bed_id": UNKNOWN}, "exists in this plan"),),
    ),
    "edit_soil_test": Scenario(
        setup=_bed_with_soil_test,
        call=lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"], "ph": 7.2, "n_level": 3},
        check=_check_record_result,
        variants=(
            Variant(lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"],
                                 "k_level": 4, "soil_texture": "loamy", "test_date": "2026-04-20"}),
        ),
        refusals=(
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": UNKNOWN, "ph": 7.0},
                    NO_SOIL, setup=_bed_with_soil_test, redo=True),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"], "n_level": 40},
                    "is outside the Rapitest kit scale (0-4)"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"], "ph": 6.5,
                                 "n_level": 2},
                    "already has those values"),
        ),
    ),
    "record_lab_soil_test": Scenario(
        setup=_bed,
        call=lambda bag: {"bed_id": bag["bed"], "date": "2026-04-01",
                          "ppm": {"n_ppm": 40.0, "p_ppm": 12.5}, "ph": 6.5},
        check=_check_record_result,
        variants=(
            Variant({"date": "2026-05-01", "ppm": {"k_ppm": 180.0},
                     "soil_texture": "loamy"}, setup=_bed),
        ),
        refusals=(
            Refusal({"bed_id": None, "date": "2026-04-01", "ppm": {}},
                    "ppm is empty", redo=True),
            Refusal(lambda bag: {"bed_id": bag["bed"], "date": "2026-04-01",
                                 "ppm": {"n_ppm": -1.0}},
                    "outside the supported range 0 to 100000 ppm"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "date": "2026-04-01",
                                 "ppm": {"nitrogen": 40.0}},
                    "unknown key 'nitrogen'"),
        ),
    ),
    "convert_lab_soil_test_to_kit": Scenario(
        setup=_bed_with_lab_soil_test,
        call=lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                          "ph": 6.5, "n_level": 1, "k_level": 0},
        check=_check_record_result,
        refusals=(
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": UNKNOWN, "ph": 6.5},
                    NO_SOIL, setup=_bed_with_lab_soil_test, redo=True),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"]},
                    "no readings is noise"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                                 "n_level": 40},
                    "is outside the Rapitest kit scale (0-4)"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"], "ph": 7.0},
                    "is not a laboratory test", setup=_bed_with_soil_test),
        ),
    ),
    "edit_lab_soil_test": Scenario(
        setup=_bed_with_lab_soil_test,
        call=lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                          "ppm": {"n_ppm": 55.0, "p_ppm": 12.5}, "ph": 6.5},
        check=_check_record_result,
        variants=(
            Variant(lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                                 "ppm": {"k_ppm": 180.0}, "date": "2026-04-20"}),
            # #1169 review: a kit record converts when an explicit ppm is given.
            Variant(lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"],
                                 "ppm": {"n_ppm": 40.0}},
                    setup=_bed_with_soil_test),
        ),
        refusals=(
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": UNKNOWN,
                                 "ppm": {"n_ppm": 50.0}},
                    NO_SOIL, setup=_bed_with_lab_soil_test, redo=True),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                                 "ppm": {}},
                    "ppm is empty"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": bag["lab_soil"],
                                 "ppm": {"n_ppm": 40.0, "p_ppm": 12.5}, "ph": 6.5},
                    "already has those values"),
        ),
    ),
    "delete_soil_test": Scenario(
        setup=_bed_with_soil_test,
        call=lambda bag: {"bed_id": bag["bed"], "record_id": bag["soil"]},
        check=_check_record_result,
        refusals=(Refusal(lambda bag: {"bed_id": bag["bed"], "record_id": UNKNOWN},
                          NO_SOIL, setup=_bed_with_soil_test),),
    ),
    # -- garden records (#820): journal notes -----------------------------------------
    "list_journal_notes": Scenario(
        setup=_journal_note,
        call={},
        check=_check_journal_listed,
        variants=(Variant({}, setup=_journal_note_and_harvest),),
    ),
    "add_journal_note": Scenario(
        call={"x": 400.0, "y": 300.0, "text": "Frogs returned", "date": "2026-05-01"},
        check=_check_journal_added,
        refusals=(
            Refusal({"x": 400.0, "y": 300.0, "text": "  "}, "text must say what the note is about",
                    redo=True),
            Refusal({"x": -50.0, "y": 300.0, "text": "Frogs"}, "is outside the canvas"),
            Refusal({"x": 400.0, "y": 300.0, "text": "Frogs", "date": "May"}, "is not an ISO date"),
        ),
    ),
    "edit_journal_note": Scenario(
        setup=_journal_note,
        call=lambda bag: {"note_id": bag["note"], "text": "Frogs and a heron"},
        check=_check_record_result,
        variants=(Variant(lambda bag: {"note_id": bag["note"], "date": "2026-07-01"}),),
        refusals=(
            Refusal({"note_id": UNKNOWN, "text": "x"}, NO_NOTE,
                    setup=_journal_note, redo=True),
            Refusal(lambda bag: {"note_id": bag["note"]}, "Pass at least one field to change"),
            Refusal(lambda bag: {"note_id": bag["note"], "text": "Frogs"},
                    "already has those values"),
        ),
    ),
    "delete_journal_note": Scenario(
        setup=_journal_note,
        call=lambda bag: {"note_id": bag["note"]},
        check=_check_record_result,
        refusals=(
            Refusal({"note_id": UNKNOWN}, NO_NOTE, setup=_journal_note),
            Refusal(lambda bag: {"note_id": bag["harvest_note"]}, "has no pin",
                    setup=_journal_note_and_harvest),
        ),
    ),
    # #826 group A: the Plant Grid tool's commit
    "create_plant_grid": Scenario(
        call=_GRID,
        check=_check_grid(None, grouped=False),
        variants=(
            Variant({**_GRID, "group": True}, setup=_a_bed, check=_check_grid("bed", grouped=True)),
        ),
        refusals=(
            Refusal({**_GRID, "x": 50.0}, "plant centres lie outside the plan", redo=True),
            Refusal({**_GRID, "species": "Moon Cactus Of Nowhere"}, "in the plant catalogue"),
        ),
    ),
}

