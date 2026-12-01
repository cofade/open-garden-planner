"""Parity scenarios: guild templates and guilds in the plan (``agent_api/tools/guilds.py``, #822).

``insert_guild``, ``add_to_guild`` and ``remove_from_guild`` are one undo step each (the
harness proves undo and redo against the whole plan snapshot); the variants are the cases
where one step is easiest to get wrong: a guild around an existing centre, a centre that
joins another guild (and so dissolves its own), a centre that leaves. ``save_guild_template``
writes a file outside the plan and pushes nothing.
"""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import plant, rectangle

APPLE = "apple-guild"


def _guild(h: Harness, bag: Bag, key: str = "guild", x: float = 1500.0, y: float = 1500.0,
           name: str = "Orchard") -> None:
    made = h.setup("insert_guild", {"template_id": APPLE, "name": name, "x": x, "y": y})
    bag[key] = made["guild_id"]
    bag[key + "_ids"] = made["item_ids"]


def _guild_and_plant(h: Harness, bag: Bag) -> None:
    _guild(h, bag)
    plant(h, bag, "plant", x=3000.0, y=1500.0)


def _two_guilds(h: Harness, bag: Bag) -> None:
    _guild(h, bag, "guild", 1000.0, 1500.0, "A")
    _guild(h, bag, "other", 2500.0, 1500.0, "B")


def _member_of_a_guild(h: Harness, bag: Bag) -> None:
    _guild_and_plant(h, bag)
    h.setup("add_to_guild", {"item_id": bag["plant"], "guild_id": bag["guild"], "role": "dye"})


def _template(name: str = "Scenario guild") -> dict[str, object]:
    return {
        "template_id": "scenario-guild", "name": name, "centre": "malus domestica",
        "license": "CC0-1.0", "attribution": "scenario",
        "roles": [{"function": "nitrogen_fixer", "count_min": 2, "ring_radius_cm": 80,
                   "suggested_species": ["phaseolus coccineus"]}],
    }


def _own_template(h: Harness, bag: Bag) -> None:
    h.call("save_guild_template", {**_template(), "replace_existing": True})


def _guilds(h: Harness) -> dict[str, dict]:
    return {g["guild_id"]: g for g in h.setup("list_guilds")["guilds"]}


def _check_insert(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    guild = _guilds(h)[value["guild_id"]]
    assert len(value["item_ids"]) == 4 and guild["complete"] is True
    assert guild["name"] == "Scenario orchard"
    assert result.pushes == 1 and result.commands.count("InsertGuildCommand") == 1


def _check_insert_around(h: Harness, bag: Bag, result: Result) -> None:
    guild = _guilds(h)[result.value()["guild_id"]]
    assert result.value()["item_ids"][0] == bag["tree"]
    assert guild["centre_id"] == bag["tree"] and len(guild["members"]) == 4


def _check_add(h: Harness, bag: Bag, result: Result) -> None:
    members = {m["item_id"]: m for m in _guilds(h)[bag["guild"]]["members"]}
    assert members[bag["plant"]]["role"] == "windbreak"


def _check_add_dissolves(h: Harness, bag: Bag, result: Result) -> None:
    guilds = _guilds(h)
    assert result.value()["dissolved_guild_id"] == bag["other"]
    assert set(guilds) == {bag["guild"]}, "the centre's own guild is gone in the same step"
    assert bag["other_ids"][0] in {m["item_id"] for m in guilds[bag["guild"]]["members"]}


def _check_remove(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["plant"] not in {m["item_id"] for m in _guilds(h)[bag["guild"]]["members"]}
    assert result.value()["dissolved_guild_id"] is None


def _check_remove_centre(h: Harness, bag: Bag, result: Result) -> None:
    assert _guilds(h) == {} and result.value()["dissolved_guild_id"] == bag["guild"]


def _check_templates(h: Harness, bag: Bag, result: Result) -> None:
    templates = {t["template_id"]: t for t in result.value()["templates"]}
    assert templates[APPLE]["bundled"] is True and templates[APPLE]["roles"]
    assert templates["scenario-guild"]["bundled"] is False
    assert result.value()["errors"] == []


def _check_saved(h: Harness, bag: Bag, result: Result) -> None:
    saved = {t["template_id"]: t for t in h.setup("list_guild_templates")["templates"]}
    assert saved["scenario-guild"]["name"] == "Scenario guild"
    assert saved["scenario-guild"]["bundled"] is False and saved[APPLE]["bundled"] is True


def _check_guilds(h: Harness, bag: Bag, result: Result) -> None:
    guilds = {g["guild_id"]: g for g in result.value()["guilds"]}
    assert set(guilds) == {bag["guild"]}
    guild = guilds[bag["guild"]]
    assert guild["members"][0]["role"] == "centre" and guild["centre_id"] == bag["guild_ids"][0]
    assert guild["template_id"] == APPLE and guild["complete"] is True


def _tree_at_centre(h: Harness, bag: Bag) -> None:
    made = h.setup("create_object", {
        "object_type": "TREE", "x": 2000.0, "y": 2000.0, "radius": 150.0, "species": "Apple tree",
    })
    bag["tree"] = made["item_id"]


SCENARIOS: dict[str, Scenario] = {
    "list_guild_templates": Scenario(
        setup=_own_template, call={}, check=_check_templates,
    ),
    "save_guild_template": Scenario(
        setup=_own_template,
        call={**_template("Scenario guild"), "replace_existing": True},
        check=_check_saved,
        refusals=(
            Refusal({**_template(), "template_id": APPLE}, "is a bundled template"),
            Refusal({**_template(), "replace_existing": False}, "A template with the id",
                    setup=_own_template),
            Refusal({**_template(), "centre": "no such species", "replace_existing": True},
                    "not in the catalogue"),
        ),
    ),
    "list_guilds": Scenario(setup=_guild, call={}, check=_check_guilds),
    "insert_guild": Scenario(
        call={"template_id": APPLE, "name": "Scenario orchard", "x": 1500.0, "y": 1500.0},
        check=_check_insert,
        variants=(
            Variant(
                lambda bag: {"template_id": APPLE, "name": "Around", "existing_centre_id": bag["tree"]},
                setup=_tree_at_centre, check=_check_insert_around,
            ),
        ),
        refusals=(
            Refusal({"template_id": "nope", "name": "X", "x": 1500.0, "y": 1500.0},
                    "No guild template has the id", redo=True),
            Refusal({"template_id": APPLE, "name": " ", "x": 1500.0, "y": 1500.0},
                    "A guild needs an instance name"),
            Refusal({"template_id": APPLE, "name": "X", "x": 5.0, "y": 5.0},
                    "extends outside the canvas"),
            Refusal({"template_id": APPLE, "name": "X"}, "Pass x and y"),
            Refusal({"template_id": APPLE, "name": "X", "x": 1500.0, "y": 1500.0,
                     "selections": {"nitrogen_fixer": "malus domestica"}},
                    "does not record its required function"),
        ),
    ),
    "add_to_guild": Scenario(
        setup=_guild_and_plant,
        call=lambda bag: {"item_id": bag["plant"], "guild_id": bag["guild"], "role": "windbreak"},
        check=_check_add,
        variants=(
            Variant(
                lambda bag: {"item_id": bag["other_ids"][0], "guild_id": bag["guild"],
                             "role": "medicinal"},
                setup=_two_guilds, check=_check_add_dissolves,
            ),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["plant"], "guild_id": "nope", "role": "dye"},
                    "No guild in the plan has the id", setup=_guild_and_plant),
            Refusal(lambda bag: {"item_id": bag["plant"], "guild_id": bag["guild"], "role": "flying"},
                    "is not a plant function", setup=_guild_and_plant),
            Refusal(lambda bag: {"item_id": bag["rect"], "guild_id": bag["guild"], "role": "dye"},
                    "belong to guilds", setup=lambda h, bag: (_guild(h, bag), rectangle(h, bag))),
            Refusal(lambda bag: {"item_id": bag["plant"], "guild_id": bag["guild"], "role": "dye"},
                    "already has that role", setup=_member_of_a_guild),
        ),
    ),
    "remove_from_guild": Scenario(
        setup=_member_of_a_guild,
        call=lambda bag: {"item_id": bag["plant"]},
        check=_check_remove,
        variants=(
            Variant(lambda bag: {"item_id": bag["guild_ids"][0]}, setup=_member_of_a_guild,
                    check=_check_remove_centre),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["plant"]}, "is in no guild",
                    setup=_guild_and_plant),
        ),
    ),
}
