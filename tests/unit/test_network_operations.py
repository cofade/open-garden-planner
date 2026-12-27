"""The operations of the network actions (#834): validation first, one undo step after.

Every refusal leaves the plan and the undo stack untouched; every successful apply is
ONE undo step that one undo reverses exactly. No test here reaches the network: the
prepare operations only read settings, and the apply operations take the fetched answer
as a value.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.services.companion_planting_service import CompanionPlantingService
from open_garden_planner.services.network_fetch import (
    CompanionRequest,
    PlantSearchRequest,
    SatelliteImage,
    SatelliteRequest,
    SpeciesDetailRequest,
    encode_satellite_image,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import BackgroundImageItem, CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.network import (
    APPLY_SPECIES_CODES,
    apply_satellite_background,
    apply_species_record,
    prepare_companion_fetch,
    prepare_online_species,
    prepare_plant_search,
    prepare_satellite_background,
    search_plant_catalog,
    store_companion_data,
)
from tests.network_fakes import FAKE_KEY, SMALL_AREA, block_internet, configure_keys

UNKNOWN = "00000000-0000-0000-0000-000000000000"

APPLE = {
    "scientific_name": "Malus domestica", "common_name": "Apple", "family": "Rosaceae",
    "max_spread_cm": 600.0, "max_height_cm": 800.0, "data_source": "trefle",
    "source_id": "101",
}


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> Any:
    guard = block_internet(monkeypatch)
    yield
    assert guard.attempts == [], "an operation tried to reach the network"


class _Panel:
    def __init__(self) -> None:
        self.refreshed = 0

    def refresh(self) -> None:
        self.refreshed += 1


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=2000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(
        canvas_scene=scene, canvas_view=view,
        _companion_service=CompanionPlantingService(), companion_panel=_Panel(),
        _project_manager=ProjectManager(),
    ))


def _plant(ctx: OpContext, x: float = 300.0) -> CircleItem:
    plant = CircleItem(center_x=x, center_y=x, radius=15.0, object_type=ObjectType.PERENNIAL)
    ctx.scene.addItem(plant)
    ctx.command_manager.clear()
    return plant


def _rect(ctx: OpContext) -> RectangleItem:
    rect = RectangleItem(100.0, 100.0, 200.0, 100.0)
    ctx.scene.addItem(rect)
    return rect


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _refused(code: str, fn: Any, ctx: OpContext, **kwargs: Any) -> OperationRefused:
    depth = _depth(ctx)
    with pytest.raises(OperationRefused) as caught:
        fn(ctx, **kwargs)
    assert caught.value.code == code, caught.value
    assert _depth(ctx) == depth, "a refusal pushed an undo step"
    assert FAKE_KEY not in str(caught.value)
    return caught.value


# ------------------------------------------------------------------ registry


@pytest.mark.parametrize(("name", "effect", "gate", "undo"), [
    ("search_plant_catalog", "read", "open", "not_undoable"),
    ("prepare_plant_search", "network", "write_token", "not_undoable"),
    ("prepare_online_species", "network", "write_token", "not_undoable"),
    ("apply_species_record", "plan_write", "write_token", "one_step"),
    ("prepare_companion_fetch", "network", "write_token", "not_undoable"),
    ("weather_forecast", "network", "write_token", "not_undoable"),
    ("store_companion_data", "app_data", "write_token", "not_undoable"),
    ("prepare_satellite_background", "network", "write_token", "not_undoable"),
    ("apply_satellite_background", "plan_write", "write_token", "one_step"),
])
def test_each_operation_is_declared(name: str, effect: str, gate: str, undo: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == ("network", effect, gate, undo)


# ------------------------------------------------------------- calendar forecast


def test_weather_validates_before_toggling_or_refreshing(ctx: OpContext, qtbot: Any) -> None:
    from open_garden_planner.services.forecast_holder import ForecastHolder
    from open_garden_planner.ui.operations.network import weather_forecast
    from open_garden_planner.ui.widgets.weather_widget import WeatherWidget

    holder = ForecastHolder()
    widget = WeatherWidget(holder=holder)
    qtbot.addWidget(widget)
    ctx._source.calendar_view = SimpleNamespace(_weather=widget)
    assert weather_forecast(ctx)["status"] == "no_location"
    _refused("no_location", weather_forecast, ctx, refresh=True, expanded=True)
    holder.set_location(1.0, 2.0)
    _refused("not_a_bool", weather_forecast, ctx, expanded=1, refresh=True)
    _refused("not_a_bool", weather_forecast, ctx, expanded=True, refresh="yes")
    assert not widget.expanded and holder.status() == "empty"
    _refused("unchanged", weather_forecast, ctx, expanded=False)
    holder._on_worker_failed("private error", holder._generation, 1.0, 2.0)
    failed = weather_forecast(ctx)
    assert failed["status"] == "failed" and failed["days"] == []
    assert "private error" not in repr(failed)
    holder.set_location(1.0, 3.0)
    assert weather_forecast(ctx)["status"] == "empty"


def test_weather_freshness_uses_original_time_even_after_cache_reload(ctx: OpContext, qtbot: Any) -> None:
    from datetime import UTC, datetime, timedelta

    from open_garden_planner.services.forecast_holder import ForecastHolder
    from open_garden_planner.services.weather_service import DayForecast, WeatherForecast
    from open_garden_planner.ui.operations.network import weather_forecast
    from open_garden_planner.ui.widgets.weather_widget import WeatherWidget

    holder = ForecastHolder()
    widget = WeatherWidget(holder=holder)
    qtbot.addWidget(widget)
    ctx._source.calendar_view = SimpleNamespace(_weather=widget)
    holder.set_location(1.0, 2.0)
    old = (datetime.now(UTC) - timedelta(hours=4)).isoformat()
    forecast = WeatherForecast([DayForecast("2026-03-31", 20, 2, 0, 0)], old)
    holder._on_worker_success(forecast, holder._generation, 1.0, 2.0)
    result = weather_forecast(ctx, expanded=True)
    assert result["status"] == "ready" and not result["fresh"] and result["fetched_at"] == old
    holder.invalidate()
    weather_forecast(ctx, expanded=False)
    weather_forecast(ctx, expanded=True)
    assert widget._table.isHidden(), "expansion must not show rows from the previous plan"


# ------------------------------------------------------------------ catalog


def test_the_catalog_search_reads_the_contexts_custom_plants(qtbot: Any) -> None:
    """The search read the app-wide library, not the context's, so a test or
    a second library could not be searched."""
    from open_garden_planner.models.plant_data import PlantSpeciesData

    class _Library:
        def get_all_plants(self) -> list[tuple[str, PlantSpeciesData]]:
            return [("custom-1", PlantSpeciesData(
                scientific_name="Zzyzxia injecta", common_name="Injected plant",
                data_source="custom", source_id="custom-1"))]

    context = OpContext(SimpleNamespace(
        plant_library=_Library(), _project_manager=ProjectManager()
    ))
    found = search_plant_catalog(context, text="zzyzxia")
    assert [match["scientific_name"] for match in found["results"]] == ["Zzyzxia injecta"]


def test_the_catalog_search_is_offline_and_honours_the_limit(ctx: OpContext) -> None:
    result = search_plant_catalog(ctx, text="tomato", limit=1)
    assert result["total"] >= 1 and len(result["results"]) == 1
    hit = result["results"][0]
    assert "Solanum lycopersicum" in hit["scientific_name"]
    assert hit["source"] in ("bundled", "custom", "")
    assert hit["regions"] == [] and hit["region_match"] is None


def test_the_catalog_search_reports_regions_and_the_plan_match(ctx: OpContext) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.ui.operations.plan_setup import set_garden_location

    no_plan_region = search_plant_catalog(ctx, text="okra")
    [okra] = [m for m in no_plan_region["results"] if "Abelmoschus" in m["scientific_name"]]
    assert okra["regions"] == [ARIZONA_LOWER_DESERT]
    assert okra["region_match"] is None

    set_garden_location(
        ctx, latitude=33.4484, longitude=-112.074,
        region=ARIZONA_LOWER_DESERT, region_source="user",
    )
    okra = next(
        m for m in search_plant_catalog(ctx, text="okra")["results"]
        if "Abelmoschus" in m["scientific_name"]
    )
    assert okra["regions"] == [ARIZONA_LOWER_DESERT] and okra["region_match"] is True
    tomato = search_plant_catalog(ctx, text="tomato", limit=1)["results"][0]
    assert tomato["regions"] == [] and tomato["region_match"] is False


def test_the_region_filter_matches_the_ui_and_never_drops_unscoped_records(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.services import species_catalog
    from open_garden_planner.services.species_catalog import search_offline

    raw = {
        "alpha testus": {
            "scientific_name": "Alpha testus", "common_name": "Alpha Test",
            "data_source": "bundled", "regions": [ARIZONA_LOWER_DESERT],
        },
        "beta testus": {
            "scientific_name": "Beta testus", "common_name": "Beta Test",
            "data_source": "bundled", "regions": ["another_region"],
        },
        "gamma testus": {
            "scientific_name": "Gamma testus", "common_name": "Gamma Test",
            "data_source": "bundled",
        },
    }
    def fake_offline_catalog(library: Any = None) -> dict[str, dict[str, Any]]:
        del library
        return raw

    monkeypatch.setattr(species_catalog, "offline_catalog", fake_offline_catalog)

    ui_names = [
        record.scientific_name for record in search_offline(
            "testus", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
        )
    ]
    filtered = search_plant_catalog(
        ctx, text="testus", region=ARIZONA_LOWER_DESERT
    )
    names = [match["scientific_name"] for match in filtered["results"]]
    assert names == ui_names == ["Alpha testus", "Gamma testus"]
    assert filtered["total"] == 2, "an unscoped record is never filtered out"
    assert "Beta testus" not in names, "a record scoped elsewhere is filtered out"

    limited = search_plant_catalog(
        ctx, text="testus", region=ARIZONA_LOWER_DESERT, limit=1
    )
    assert limited["total"] == 2 and len(limited["results"]) == 1

    unfiltered = search_plant_catalog(ctx, text="testus")
    assert [m["scientific_name"] for m in unfiltered["results"]] == [
        "Alpha testus", "Beta testus", "Gamma testus"
    ]
    assert all(m["region_match"] is None for m in unfiltered["results"])


@pytest.mark.parametrize(("kwargs", "code"), [
    ({"text": "  "}, "empty_text"),
    ({"text": "tomato", "limit": 0}, "invalid_limit"),
    ({"text": "tomato", "limit": 201}, "invalid_limit"),
    ({"text": "tomato", "limit": True}, "invalid_limit"),
    ({"text": "tomato", "region": "moon"}, "unknown_region"),
    ({"text": "tomato", "region": ""}, "unknown_region"),
    ({"text": "tomato", "region": 7}, "unknown_region"),
])
def test_the_catalog_search_refuses(ctx: OpContext, kwargs: dict[str, Any], code: str) -> None:
    _refused(code, search_plant_catalog, ctx, **kwargs)


# ------------------------------------------------------------------ online search


def test_a_search_needs_a_configured_database(ctx: OpContext) -> None:
    configure_keys(trefle=False, perenual=False, permapeople=False)
    refused = _refused("not_configured", prepare_plant_search, ctx, query="apple")
    assert "Preferences > Online services" in str(refused)


def test_the_prepared_search_carries_the_key_only_inside_the_manager(ctx: OpContext) -> None:
    configure_keys(trefle=True, perenual=False, permapeople=True)
    prepared = prepare_plant_search(ctx, query=" apple ", limit=5)
    request = prepared["request"]
    assert isinstance(request, PlantSearchRequest)
    assert (request.query, request.limit) == ("apple", 5)
    assert request.configured_sources == ("trefle", "permapeople")
    assert FAKE_KEY not in repr(request), "a request's repr must not show the key"


@pytest.mark.parametrize(("kwargs", "code"), [
    ({"query": ""}, "empty_query"),
    ({"query": "apple", "limit": 0}, "invalid_limit"),
    ({"query": "apple", "limit": 51}, "invalid_limit"),
])
def test_the_search_refuses_bad_input(ctx: OpContext, kwargs: dict[str, Any], code: str) -> None:
    configure_keys()
    _refused(code, prepare_plant_search, ctx, **kwargs)


# ------------------------------------------------------------------ species


def test_prepare_species_checks_the_plant_and_the_database(ctx: OpContext) -> None:
    configure_keys(trefle=True)
    plant = _plant(ctx)
    prepared = prepare_online_species(ctx, item_id=str(plant.item_id), source="Trefle",
                                      plant_id="101")
    request = prepared["request"]
    assert isinstance(request, SpeciesDetailRequest)
    assert (request.source, request.plant_id) == ("trefle", "101")
    assert FAKE_KEY not in repr(request)


@pytest.mark.parametrize(("case", "code"), [
    ("rectangle", "not_a_plant"),
    ("unknown", "unknown_object"),
    ("bad_id", "invalid_id"),
    ("custom", "not_online_source"),
    ("empty_plant_id", "empty_plant_id"),
    ("perenual_without_key", "not_configured"),
])
def test_prepare_species_refuses(ctx: OpContext, case: str, code: str) -> None:
    configure_keys(trefle=True, perenual=False)
    plant = _plant(ctx)
    args: dict[str, Any] = {"item_id": str(plant.item_id), "source": "trefle", "plant_id": "101"}
    if case == "rectangle":
        args["item_id"] = str(_rect(ctx).item_id)
    elif case == "unknown":
        args["item_id"] = UNKNOWN
    elif case == "bad_id":
        args["item_id"] = "nope"
    elif case == "custom":
        args["source"] = "custom"
    elif case == "empty_plant_id":
        args["plant_id"] = " "
    else:
        args["source"] = "perenual"
    _refused(code, prepare_online_species, ctx, **args)


def test_a_species_record_is_one_undo_step_that_one_undo_reverses(ctx: OpContext) -> None:
    plant = _plant(ctx)
    before = (plant.radius, plant.plant_species, dict(plant.metadata))

    result = apply_species_record(ctx, item_id=str(plant.item_id), species=dict(APPLE))

    assert result["action"] == "apply_online_species"
    assert (result["scientific_name"], result["source"]) == ("Malus domestica", "trefle")
    assert plant.metadata["plant_species"]["scientific_name"] == "Malus domestica"
    assert plant.radius == pytest.approx(300.0), "the footprint adopts the 600 cm spread"
    assert _depth(ctx) == 1
    assert result["undo_description"] == ctx.command_manager.undo_description
    ctx.command_manager.undo()
    assert (plant.radius, plant.plant_species, dict(plant.metadata)) == before
    ctx.command_manager.redo()
    assert plant.metadata["plant_species"]["scientific_name"] == "Malus domestica"


@pytest.mark.parametrize("apply_database_size", [True, False])
def test_a_conflicting_override_is_settled_by_the_answer(
    ctx: OpContext, apply_database_size: bool
) -> None:
    plant = _plant(ctx)
    plant.spacing_radius_cm = 40.0
    apply_species_record(ctx, item_id=str(plant.item_id), species=dict(APPLE),
                         apply_database_size=apply_database_size)
    if apply_database_size:
        assert plant.spacing_radius_cm is None and plant.radius == pytest.approx(300.0)
    else:
        assert plant.spacing_radius_cm == 40.0 and plant.radius == 15.0


def test_applying_the_same_record_again_is_refused(ctx: OpContext) -> None:
    plant = _plant(ctx)
    apply_species_record(ctx, item_id=str(plant.item_id), species=dict(APPLE))
    _refused("unchanged", apply_species_record, ctx, item_id=str(plant.item_id),
             species=dict(APPLE))


def test_the_same_record_again_resets_a_resized_footprint(ctx: OpContext) -> None:
    """The dialog always let the user re-apply a species to reset a plant
    resized by hand; the "unchanged" refusal blocked that. It is refused only when
    nothing at all would change."""
    plant = _plant(ctx)
    apply_species_record(ctx, item_id=str(plant.item_id), species=dict(APPLE))
    assert plant.radius == pytest.approx(300.0)
    plant.set_radius_centered(120.0)  # resized by hand
    assert plant.radius == pytest.approx(120.0)
    depth = _depth(ctx)
    apply_species_record(ctx, item_id=str(plant.item_id), species=dict(APPLE))
    assert plant.radius == pytest.approx(300.0) and _depth(ctx) == depth + 1


def test_a_plant_removed_meanwhile_is_refused_cleanly(ctx: OpContext) -> None:
    """Phase 3 checks again: the user may have deleted the plant during the fetch."""
    plant = _plant(ctx)
    item_id = str(plant.item_id)
    ctx.scene.removeItem(plant)
    _refused("unknown_object", apply_species_record, ctx, item_id=item_id, species=dict(APPLE))


@pytest.mark.parametrize(("kwargs", "code"), [
    ({"species": {}}, "invalid_species"),
    ({"species": "Malus"}, "invalid_species"),
    ({"species": dict(APPLE), "apply_database_size": "yes"}, "not_a_bool"),
])
def test_the_species_apply_refuses_bad_input(
    ctx: OpContext, kwargs: dict[str, Any], code: str
) -> None:
    plant = _plant(ctx)
    _refused(code, apply_species_record, ctx, item_id=str(plant.item_id), **kwargs)
    assert code in APPLY_SPECIES_CODES


# ------------------------------------------------------------------ companions


@pytest.fixture
def cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    from open_garden_planner.services import companion_cache

    monkeypatch.setattr(companion_cache, "get_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(companion_cache, "_memory_cache", None)
    return companion_cache


def test_a_cached_answer_needs_no_key_and_no_request(ctx: OpContext, cache: Any) -> None:
    configure_keys(permapeople=False)
    cache.set_cached_companions("Malus domestica", [{"plant_a": "a", "plant_b": "b"}])
    request = prepare_companion_fetch(ctx, species_name="Malus domestica")["request"]
    assert isinstance(request, CompanionRequest)
    assert request.cached == [{"plant_a": "a", "plant_b": "b"}] and request.client is None


def test_force_skips_the_cache_and_needs_the_key(ctx: OpContext, cache: Any) -> None:
    cache.set_cached_companions("Malus domestica", [{"plant_a": "a", "plant_b": "b"}])
    configure_keys(permapeople=False)
    _refused("not_configured", prepare_companion_fetch, ctx, species_name="Malus domestica",
             force=True)
    configure_keys(permapeople=True)
    request = prepare_companion_fetch(ctx, species_name="Malus domestica", force=True)["request"]
    assert request.cached is None and request.client is not None
    assert FAKE_KEY not in repr(request) and "SECRET" not in repr(request)


@pytest.mark.parametrize(("kwargs", "code"), [
    ({"species_name": " "}, "empty_species"),
    ({"species_name": "Malus", "force": 1}, "not_a_bool"),
])
def test_prepare_companions_refuses(ctx: OpContext, cache: Any, kwargs: dict[str, Any],
                                    code: str) -> None:
    _refused(code, prepare_companion_fetch, ctx, **kwargs)


@pytest.mark.parametrize("count", [0, 1, 3])
def test_storing_companions_fills_the_cache_and_refreshes_the_panel(
    ctx: OpContext, cache: Any, count: int
) -> None:
    rows = [{"plant_a": "malus domestica", "plant_b": f"plant {i}",
             "type": "antagonistic" if i == 2 else "beneficial", "source": "permapeople"}
            for i in range(count)]
    result = store_companion_data(ctx, species_name="Malus domestica", companions=rows,
                                  from_cache=False)
    assert result["companion_count"] == count
    assert result["antagonistic"] == (1 if count == 3 else 0)
    assert _depth(ctx) == 0, "the cache is app data, not an undo step"
    assert ctx._source.companion_panel.refreshed == 1
    assert (cache.get_cached_companions("Malus domestica") is not None) == bool(count)


def test_storing_refuses_a_malformed_answer(ctx: OpContext, cache: Any) -> None:
    _refused("invalid_companions", store_companion_data, ctx, species_name="Malus",
             companions=["x"], from_cache=False)


# ------------------------------------------------------------------ satellite


def test_a_satellite_area_is_checked_before_a_billed_request(ctx: OpContext) -> None:
    configure_keys(google=True)
    prepared = prepare_satellite_background(ctx, **SMALL_AREA)
    request = prepared["request"]
    assert isinstance(request, SatelliteRequest)
    assert FAKE_KEY not in repr(request), "the key is in the request, never in its repr"
    assert 25 < prepared["width_m"] < 35 and 15 < prepared["height_m"] < 25


@pytest.mark.parametrize(("area", "code"), [
    ({"north": 52.5, "south": 52.6}, "invalid_area"),          # north below south
    ({"west": 13.5, "east": 13.4}, "invalid_area"),            # crosses the antimeridian
    ({"north": 89.0}, "invalid_area"),                         # beyond Web Mercator
    ({"west": -181.0}, "invalid_area"),
    ({"north": float("nan")}, "invalid_area"),
    ({"north": True}, "invalid_area"),
    ({"south": 52.52018 - 1e-7}, "invalid_area"),              # below the picker's 1e-6
    ({"south": 52.0}, "invalid_area_size"),                    # about 58 km tall
    ({"south": 52.520178, "east": 13.405}, "invalid_area_size"),  # 0.2 m tall
])
def test_a_bad_satellite_area_is_refused(ctx: OpContext, area: dict[str, Any], code: str) -> None:
    configure_keys(google=True)
    _refused(code, prepare_satellite_background, ctx, **{**SMALL_AREA, **area})


def test_without_a_key_the_satellite_fetch_is_refused(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_keys(google=False)
    monkeypatch.delenv("OGP_GOOGLE_MAPS_KEY", raising=False)
    refused = _refused("no_key", prepare_satellite_background, ctx, **SMALL_AREA)
    assert "Preferences > Online services" in str(refused)


def _satellite(width_px: int = 400, height_px: int = 200, mpp: float = 0.05) -> SatelliteImage:
    from open_garden_planner.services.google_maps_service import BoundingBox, FetchResult

    result = FetchResult(
        image=Image.new("RGB", (width_px, height_px), (10, 200, 10)),
        meters_per_pixel=mpp, zoom=20,
        bbox=BoundingBox(52.52018, 13.40490, 52.52000, 13.40534), tile_grid=(1, 1),
        attribution="Imagery (c) Google",
    )
    return encode_satellite_image(result)


def _backgrounds(ctx: OpContext) -> list[Any]:
    return [i for i in ctx.scene.items() if isinstance(i, BackgroundImageItem)]


@pytest.mark.parametrize("existing", [0, 1, 2])
def test_the_satellite_import_is_one_undo_step_with_the_old_images_and_size(
    ctx: OpContext, existing: int
) -> None:
    old = []
    for i in range(existing):
        image = BackgroundImageItem.from_fetch_result(
            "old.png", _satellite(50, 50).png_bytes, meters_per_pixel=0.1,
            bbox_nw=(1.0, 1.0), bbox_se=(0.0, 2.0), zoom=10)
        image.setPos(10.0 * i, 20.0)
        image.opacity = 0.5
        ctx.scene.addItem(image)
        old.append(image)
    before_size = (ctx.scene.width_cm, ctx.scene.height_cm)

    result = apply_satellite_background(ctx, image=_satellite())

    assert result["replaced_images"] == existing
    assert (result["canvas_width_cm"], result["canvas_height_cm"]) == pytest.approx((2000.0, 1000.0), abs=5.5)
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == pytest.approx((2000.0, 1000.0), abs=5.5)
    [new] = _backgrounds(ctx)
    assert new.geo_metadata["attribution"] == "Imagery (c) Google"
    assert new.sceneBoundingRect().center().x() == pytest.approx(result["canvas_width_cm"] / 2, abs=5.5)
    assert new.sceneBoundingRect().center().y() == pytest.approx(result["canvas_height_cm"] / 2, abs=5.5)
    assert _depth(ctx) == 1

    ctx.command_manager.undo()
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == before_size
    assert set(_backgrounds(ctx)) == set(old)
    for i, image in enumerate(old):
        assert (image.pos().x(), image.pos().y(), image.opacity) == (10.0 * i, 20.0, 0.5)
    ctx.command_manager.redo()
    assert _backgrounds(ctx) == [new]
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == pytest.approx((2000.0, 1000.0), abs=5.5)


@pytest.mark.parametrize("image", [None, "picture", "broken"])
def test_an_unusable_picture_is_refused(ctx: OpContext, image: Any) -> None:
    if image == "broken":
        image = SatelliteImage(b"not a png", 0.05, 20, (1.0, 1.0), (0.0, 2.0), (1, 1),
                               "google_static_maps", "")
    _refused("invalid_image", apply_satellite_background, ctx, image=image)
    assert _backgrounds(ctx) == []


def test_a_picture_for_another_plan_is_refused(ctx: OpContext) -> None:
    """A plan opened during the fetch must not receive the picture."""
    generation = ctx.scene.document_generation
    ctx.scene.reset_document_diagnostics()
    _refused("plan_changed", apply_satellite_background, ctx, image=_satellite(),
             document_generation=generation)
    assert _backgrounds(ctx) == []
    apply_satellite_background(ctx, image=_satellite(),
                               document_generation=ctx.scene.document_generation)
    assert len(_backgrounds(ctx)) == 1


def test_a_picture_larger_than_a_canvas_can_be_is_refused(ctx: OpContext) -> None:
    """A stitched mosaic can overshoot the area; a canvas over the limit
    would make the saved plan unopenable (``validate_plan_data``)."""
    before = (ctx.scene.width_cm, ctx.scene.height_cm)
    _refused("invalid_area_size", apply_satellite_background, ctx,
             image=_satellite(400, 200, mpp=5.0))  # 2000 m x 1000 m
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == before
    assert _backgrounds(ctx) == []


def test_replacing_an_image_under_calibration_stops_the_calibration(ctx: OpContext) -> None:
    """The satellite import removes the old images as remove_background_image
    does, so a calibration of one of them ends first."""
    old = BackgroundImageItem.from_fetch_result(
        "old.png", _satellite(50, 50).png_bytes, meters_per_pixel=0.1,
        bbox_nw=(1.0, 1.0), bbox_se=(0.0, 2.0), zoom=10)
    ctx.scene.addItem(old)
    ctx.scene.start_image_calibration(old)
    assert ctx.scene.is_calibrating
    apply_satellite_background(ctx, image=_satellite())
    assert not ctx.scene.is_calibrating


# ------------------------------------------- the satellite image and #833's image tools


def test_a_satellite_image_is_addressable_by_the_background_image_tools(
    ctx: OpContext, tmp_path: Any
) -> None:
    """#834 x #833: the satellite import builds its image outside #833's import, so pin
    that it still gets an ``image_id`` the image tools resolve, that their steps stack on
    the satellite step and unwind in order, and that the id survives a save and a load."""
    from open_garden_planner.ui.operations.plan_setup import (
        import_background_image,
        list_background_images,
        remove_background_image,
        set_background_image,
    )

    picture = tmp_path / "survey.png"
    Image.new("RGB", (40, 20), (200, 10, 10)).save(picture)
    old = import_background_image(ctx, file_path=str(picture))["details"]["image"]["image_id"]
    old_size = (ctx.scene.width_cm, ctx.scene.height_cm)

    apply_satellite_background(ctx, image=_satellite())
    [listed] = list_background_images(ctx)["images"]
    new = listed["image_id"]
    assert new != old and listed["geo_referenced"] is True
    [item] = _backgrounds(ctx)
    assert str(item.image_id) == new

    set_background_image(ctx, image_id=new, opacity=0.3)
    remove_background_image(ctx, image_id=new)
    assert list_background_images(ctx)["images"] == []
    assert _depth(ctx) == 4  # import, satellite, opacity, remove

    ctx.command_manager.undo()  # the removal
    assert [i["image_id"] for i in list_background_images(ctx)["images"]] == [new]
    ctx.command_manager.undo()  # the opacity
    assert list_background_images(ctx)["images"][0]["opacity"] == pytest.approx(1.0)
    ctx.command_manager.undo()  # the satellite import: the imported image is back, same id
    assert [i["image_id"] for i in list_background_images(ctx)["images"]] == [old]
    assert (ctx.scene.width_cm, ctx.scene.height_cm) == old_size
    ctx.command_manager.redo()  # the satellite import again: the same image, the same id
    assert [i["image_id"] for i in list_background_images(ctx)["images"]] == [new]
    ctx.command_manager.undo()
    set_background_image(ctx, image_id=old, locked=True)  # still resolvable after the undo
    assert list_background_images(ctx)["images"][0]["locked"] is True
    ctx.command_manager.undo()  # the lock
    ctx.command_manager.undo()  # the import: an empty plan
    assert list_background_images(ctx)["images"] == []
    ctx.command_manager.redo()  # the import, with its id
    assert [i["image_id"] for i in list_background_images(ctx)["images"]] == [old]

    reloaded = BackgroundImageItem.from_dict(item.to_dict())
    assert str(reloaded.image_id) == new and reloaded.geo_metadata is not None
