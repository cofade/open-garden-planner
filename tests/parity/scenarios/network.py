"""Parity scenarios: the network actions (``agent_api/tools/network.py``, #834).

The services are fakes and the internet is blocked for every parity test
(``tests/parity/conftest.py``); each set-up puts recognisable fake keys into the
settings, or clears them for the refusals that need no key.
"""

from __future__ import annotations

from typing import Any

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
    for match in value["results"]:
        assert isinstance(match["regions"], list)
        assert match["region_match"] is None


def _phoenix_region(h: Harness, bag: Bag) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT

    h.setup("set_garden_location", {
        "latitude": 33.4484,
        "longitude": -112.074,
        "region": ARIZONA_LOWER_DESERT,
        "region_source": "user",
    })


def _check_catalog_plan_region(h: Harness, bag: Bag, result: Result) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT

    value = result.value()
    hit = next(m for m in value["results"] if "Abelmoschus" in m["scientific_name"])
    assert hit["regions"] == [ARIZONA_LOWER_DESERT]
    assert hit["region_match"] is True


def _check_catalog_region_filter(h: Harness, bag: Bag, result: Result) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.services.species_catalog import search_offline

    value = result.value()
    expected = search_offline(
        "okra", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
    )
    assert [m["scientific_name"] for m in value["results"]] == [
        p.scientific_name for p in expected
    ]
    hit = next(m for m in value["results"] if "Abelmoschus" in m["scientific_name"])
    assert hit["regions"] == [ARIZONA_LOWER_DESERT]
    assert hit["region_match"] is None


def _check_catalog_unscoped_filter(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["total"] >= 1 and value["results"], "unscoped records are never filtered out"
    for match in value["results"]:
        assert match["regions"] == []
        assert match["region_match"] is None
    assert any("Solanum lycopersicum" in m["scientific_name"] for m in value["results"])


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


#: A hand-set georeference (Munich), far from the satellite area.
MUNICH = {"origin_lat": 48.137, "origin_lon": 11.575, "origin_x_cm": 100.0, "origin_y_cm": 200.0}


def _backgrounds(h: Harness) -> list[Any]:
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    return [i for i in h.scene.items() if isinstance(i, BackgroundImageItem)]


def _import_state(h: Harness) -> tuple[Any, ...]:
    """What a satellite import changes: the pictures, the canvas and the anchor."""
    rect = h.scene.canvas_rect
    return (
        sorted(str(getattr(i, "item_id", id(i))) for i in _backgrounds(h)),
        (rect.width(), rect.height()),
        h.project.georeference,
    )


def _remember(h: Harness, bag: Bag) -> None:
    bag["before_import"] = _import_state(h)


def _check_satellite(h: Harness, bag: Bag, result: Result) -> None:
    _no_leak(result)
    value = result.value()
    assert value["tile_grid"] == [1, 1]
    assert 2500 < h.scene.width_cm < 3500
    # The import binds the plan's georeference to the picture's centre (#1041) ...
    georef = h.project.georeference
    assert value["georeference_bound"] is True and georef is not None
    assert value["georeference"] == georef.to_dict()
    assert georef.fit_north_angle_deg is not None
    from PyQt6.QtCore import QRectF

    [picture_item] = _backgrounds(h)
    picture = picture_item.mapRectToScene(QRectF(picture_item.pixmap().rect()))
    assert (georef.origin_x_cm, georef.origin_y_cm) == (
        picture.center().x(), picture.center().y()
    )
    # ... and ONE undo brings the pictures, the canvas size and the anchor back together.
    after = _import_state(h)
    h.commands.undo()
    assert _import_state(h) == bag["before_import"]
    h.commands.redo()
    assert _import_state(h) == after


def _fresh(h: Harness, bag: Bag) -> None:
    _keys(h, bag)
    _remember(h, bag)


def _with_old_background(h: Harness, bag: Bag) -> None:
    """A plan that already has a satellite background (and so its georeference): the
    call replaces both, with the user's consent."""
    _keys(h, bag)
    h.setup("load_satellite_background", {
        **SMALL_AREA,
        "east": SMALL_AREA["east"] + 0.0002,
        "bind_georeference": True,
    })
    _remember(h, bag)


def _georeferenced(h: Harness, bag: Bag) -> None:
    """A plan with a hand-set georeference and an imported picture."""
    from tests.parity.scenarios.plan_setup import _image

    _keys(h, bag)
    _image(h, bag)
    h.setup("set_georeference", MUNICH)
    _remember(h, bag)


def _forecast(h: Harness, bag: Bag) -> None:
    from tests.integration.test_weather_widget import _make_forecast

    h.setup("set_garden_location", {"latitude": 52.5, "longitude": 13.4})
    holder = h.app._forecast_holder
    forecast = _make_forecast(16)
    holder._on_worker_success(forecast, holder._generation, 52.5, 13.4)
    bag["days"] = forecast.to_dict()["days"]
    h.app.calendar_view._weather.set_expanded(False)


def _check_forecast(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["status"] == "ready" and value["fresh"]
    assert value["expanded"] and not h.app.calendar_view._weather._table.isHidden()
    assert value["days"] == bag["days"]


SCENARIOS: dict[str, Scenario] = {
    "search_plant_catalog": Scenario(
        call={"text": "tomato", "limit": 5},
        check=_check_catalog,
        variants=(
            Variant(
                {"text": "okra", "region": "arizona_lower_desert"},
                check=_check_catalog_region_filter,
            ),
            Variant(
                {"text": "okra"},
                setup=_phoenix_region,
                check=_check_catalog_plan_region,
            ),
            Variant(
                {"text": "tomato", "limit": 5, "region": "arizona_lower_desert"},
                check=_check_catalog_unscoped_filter,
            ),
        ),
        refusals=(
            Refusal({"text": " "}, "text must be a non-empty text"),
            Refusal({"text": "tomato", "region": "moon"}, "region must be one of"),
        ),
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
        setup=_fresh,
        call={**SMALL_AREA, "bind_georeference": True},
        check=_check_satellite,
        variants=(
            Variant({**SMALL_AREA, "bind_georeference": True,
                     "replace_georeference": True}, setup=_with_old_background),
            Variant({**SMALL_AREA, "bind_georeference": True,
                     "replace_georeference": True}, setup=_georeferenced),
        ),
        refusals=(
            Refusal({**SMALL_AREA, "bind_georeference": True},
                    "already has a georeference", setup=_georeferenced, redo=True),
            Refusal({**SMALL_AREA, "bind_georeference": True, "replace_georeference": False},
                    "then call again with replace_georeference=true",
                    setup=_with_old_background),
            Refusal({**SMALL_AREA, "south": 52.0}, "each side must be from 0.5 m to 1000 m"),
            Refusal({**SMALL_AREA, "bind_georeference": True},
                    "No Google Maps API key is set", setup=_no_keys),
            Refusal({**SMALL_AREA, "north": 52.4}, "north must be north of south"),
        ),
    ),
    "lookup_location_climate": Scenario(
        setup=lambda h, bag: _stub_climate(h, bag),
        call={"latitude": 52.52, "longitude": 13.405},
        check=lambda h, bag, result: _check_climate(h, bag, result),
        refusals=(
            Refusal({"latitude": 95.0, "longitude": 13.4}, "latitude must be a finite number"),
            Refusal({"latitude": 52.5, "longitude": 200.0}, "longitude must be a finite number"),
        ),
    ),
    "weather_forecast": Scenario(
        setup=_forecast,
        call={"expanded": True},
        check=_check_forecast,
        refusals=(
            Refusal({"refresh": True}, "Use set_garden_location before refreshing",
                    setup=lambda h, _bag: h.app._forecast_holder.invalidate()),
            Refusal({"expanded": False}, "table is already in that state"),
        ),
    ),
}


def _stub_climate(h: Harness, bag: Bag) -> None:
    from open_garden_planner.services import network_fetch
    from open_garden_planner.services.climate_service import FrostData

    h.monkeypatch.setattr(
        network_fetch,
        "lookup_climate_frost_data",
        lambda lat, lon: FrostData(
            last_spring_frost="04-20",
            first_fall_frost="10-25",
            hardiness_zone="7b",
            data_source="cached",
            latitude=lat,
            longitude=lon,
            timezone="Europe/Berlin",
        ),
    )


def _check_climate(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["hardiness_zone"] == "7b" and value["timezone"] == "Europe/Berlin"
