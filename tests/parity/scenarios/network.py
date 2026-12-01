"""Parity scenarios: the network actions (``agent_api/tools/network.py``, #834).

The services are fakes and the internet is blocked for every parity test
(``tests/parity/conftest.py``); each set-up puts recognisable fake keys into the
settings, or clears them for the refusals that need no key.
"""

from __future__ import annotations

from tests.network_fakes import FAKE_KEY, SMALL_AREA, configure_keys
from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import plant, rectangle


def _keys(h: Harness, bag: Bag) -> None:
    configure_keys(trefle=True, permapeople=True, google=True)


def _no_keys(h: Harness, bag: Bag) -> None:
    configure_keys(trefle=False, perenual=False, permapeople=False, google=False)


def _plant_and_rect(h: Harness, bag: Bag) -> None:
    _keys(h, bag)
    plant(h, bag, species="Tomato")
    rectangle(h, bag)


def _no_leak(result: Result) -> None:
    assert FAKE_KEY not in result.text and FAKE_KEY not in repr(result.data)


def _check_catalog(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["total"] >= 1 and value["results"]


def _check_search(h: Harness, bag: Bag, result: Result) -> None:
    _no_leak(result)
    value = result.value()
    # The user's custom plants come first; another test in this worker may have left
    # some, so only the online hits are pinned.
    online = [r["plant_id"] for r in value["results"] if r["source"] == "trefle"]
    assert value["answered_by"] == "trefle" and online == ["101", "102"], value


def _check_species(h: Harness, bag: Bag, result: Result) -> None:
    _no_leak(result)
    assert result.value()["scientific_name"] == "Malus domestica"


def _check_companions(h: Harness, bag: Bag, result: Result) -> None:
    _no_leak(result)
    assert result.value()["companion_count"] == 2


def _check_satellite(h: Harness, bag: Bag, result: Result) -> None:
    _no_leak(result)
    assert result.value()["tile_grid"] == [1, 1]
    assert 2500 < h.scene.width_cm < 3500


def _with_old_background(h: Harness, bag: Bag) -> None:
    """A plan that already has a satellite background: the call replaces it."""
    _keys(h, bag)
    h.setup("load_satellite_background", {**SMALL_AREA, "east": SMALL_AREA["east"] + 0.0002})


SCENARIOS: dict[str, Scenario] = {
    "search_plant_catalog": Scenario(
        call={"text": "tomato", "limit": 5},
        check=_check_catalog,
        refusals=(Refusal({"text": " "}, "text must be a non-empty text"),),
    ),
    "search_plants_online": Scenario(
        setup=_keys,
        # A query no custom plant matches: the fake Trefle answers any query.
        call={"query": "zz-fake-834"},
        check=_check_search,
        refusals=(
            Refusal({"query": "apple"}, "No online plant database is configured",
                    setup=_no_keys, redo=True),
            Refusal({"query": "apple", "limit": 0}, "limit must be a whole number"),
        ),
    ),
    "apply_online_species": Scenario(
        setup=_plant_and_rect,
        call=lambda bag: {"item_id": bag["plant"], "source": "trefle", "plant_id": "101"},
        check=_check_species,
        variants=(
            Variant(lambda bag: {"item_id": bag["plant"], "source": "Trefle",
                                 "plant_id": "101", "apply_database_size": False}),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "source": "trefle", "plant_id": "101"},
                    "not a plant, so apply_online_species does not apply"),
            Refusal(lambda bag: {"item_id": bag["plant"], "source": "custom", "plant_id": "1"},
                    "source must be one of trefle, perenual, permapeople"),
            Refusal(lambda bag: {"item_id": bag["plant"], "source": "trefle", "plant_id": "555"},
                    "did not return plant '555'"),
        ),
    ),
    "fetch_companion_data": Scenario(
        setup=_keys,
        call={"species_name": "Malus domestica"},
        check=_check_companions,
        variants=(Variant({"species_name": "Malus domestica", "force": True}),),
        refusals=(
            Refusal({"species_name": "Malus domestica", "force": True},
                    "Permapeople is not configured", setup=_no_keys),
            Refusal({"species_name": " "}, "species_name must be a non-empty text"),
        ),
    ),
    "load_satellite_background": Scenario(
        setup=_keys,
        call=SMALL_AREA,
        check=_check_satellite,
        variants=(Variant(SMALL_AREA, setup=_with_old_background),),
        refusals=(
            Refusal({**SMALL_AREA, "south": 52.0}, "each side must be from 0.5 m to 1000 m"),
            Refusal(SMALL_AREA, "No Google Maps API key is set", setup=_no_keys),
            Refusal({**SMALL_AREA, "north": 52.4}, "north must be north of south"),
        ),
    ),
}
