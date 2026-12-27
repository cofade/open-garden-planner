"""The network actions end to end (#834): over a real MCP client, and through the GUI.

Every test runs against fake services (``tests/network_fakes.py``) and behind a socket
guard that fails the test if anything reached for a host other than this computer.
The keys in the settings are recognisable fakes; no tool result, no error text and no
log line may show them.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

import pytest
from PIL import Image
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.services.plant_api.perenual_client import PerenualClient
from open_garden_planner.services.plant_api.trefle_client import TrefleClient
from open_garden_planner.ui.canvas.items import BackgroundImageItem, CircleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN
from tests.network_fakes import (
    FAKE_KEY,
    FAKE_SECRET,
    SMALL_AREA,
    FakeServices,
    block_internet,
    configure_keys,
    install_fake_services,
)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    guard = block_internet(monkeypatch)
    services = install_fake_services(monkeypatch, cache_dir=tmp_path)
    configure_keys(trefle=True, permapeople=True, google=True)
    yield services
    assert guard.attempts == [], f"a test reached for the network: {guard.attempts}"


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch, fake: FakeServices) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _plant(win: GardenPlannerApp) -> CircleItem:
    plant = CircleItem(center_x=400.0, center_y=400.0, radius=20.0,
                       object_type=ObjectType.TREE)
    win.canvas_scene.addItem(plant)
    win.canvas_view.command_manager.clear()
    return plant


def _start(win: GardenPlannerApp, calls: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """Make ``calls`` in order on one MCP session in a client thread; return its record."""
    server, _ = start_server(win._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    record: dict[str, Any] = {"server": server, "results": []}

    async def run() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client as http_client

        async with (
            http_client(server.url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                outcome = await session.call_tool(name, args)
                text = "\n".join(getattr(p, "text", "") for p in outcome.content or [])
                record["results"].append((bool(outcome.isError), outcome.structuredContent, text))

    def drive() -> None:
        try:
            asyncio.run(run())
        except Exception as exc:  # pragma: no cover - reported by the assert below
            record["error"] = exc
        finally:
            record["done"] = True

    # A daemon: a client whose server was stopped under it (the shutdown test) never
    # returns, and must not hold the test process at exit.
    threading.Thread(target=drive, name="mcp-network-test-client", daemon=True).start()
    return record


def _finish(record: dict[str, Any], qtbot: Any) -> list[tuple[bool, Any, str]]:
    try:
        qtbot.waitUntil(lambda: record.get("done", False), timeout=30000)
    finally:
        record["server"].stop()
    assert record.get("error") is None, record.get("error")
    for _error, data, text in record["results"]:
        assert FAKE_KEY not in text and FAKE_KEY not in repr(data), "a key reached the agent"
        assert FAKE_SECRET not in text and FAKE_SECRET not in repr(data)
    return list(record["results"])


def _call(win: GardenPlannerApp, qtbot: Any, *calls: tuple[str, dict[str, Any]]) -> Any:
    return _finish(_start(win, list(calls)), qtbot)


@pytest.mark.real_weather_worker
def test_calendar_forecast_over_mcp_and_from_the_buttons(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from open_garden_planner.ui.widgets import weather_widget
    from tests.integration.test_weather_widget import _make_forecast

    forecast = _make_forecast(16)
    workers: list[threading.Thread] = []

    class Service:
        def fetch_forecast(self, lat: float, lon: float) -> Any:
            assert (lat, lon) == (52.5, 13.4)
            workers.append(threading.current_thread())
            return forecast

    monkeypatch.setattr(weather_widget, "get_weather_service", Service)
    window._project_manager.set_location({"latitude": 52.5, "longitude": 13.4})
    widget = window.calendar_view._weather
    depth = window.canvas_view.command_manager.undo_depth
    tool = "weather_forecast"
    [requested] = _call(window, qtbot, (tool, {"refresh": True, "expanded": True}))
    assert not requested[0] and requested[1]["status"] == "loading"
    qtbot.waitUntil(lambda: window._forecast_holder.status() == "ready")
    assert len(workers) == 1 and workers[0] is not threading.current_thread()
    assert widget._table.rowCount() == 16 and not widget._table.isHidden()
    widget._expand_btn.click()
    [read] = _call(window, qtbot, (tool, {}))
    assert not read[0] and read[1]["expanded"] is False
    assert read[1]["days"] == forecast.to_dict()["days"]
    assert read[1]["fresh"] and len(workers) == 1
    widget._refresh_btn.click()
    qtbot.waitUntil(lambda: window._forecast_holder.status() == "ready")
    assert len(workers) == 2
    window._project_manager.set_location(None)
    [empty, refused] = _call(window, qtbot, (tool, {}), (tool, {"refresh": True, "expanded": True}))
    assert empty[1]["status"] == "no_location" and empty[1]["days"] == []
    assert refused[0] and "set_garden_location" in refused[2]
    assert widget._table.isHidden() and not widget.expanded
    assert window.canvas_view.command_manager.undo_depth == depth


# ------------------------------------------------------------------ plant search


def test_the_catalog_and_the_online_search_over_mcp(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    catalog, online, empty = _call(
        window, qtbot,
        ("search_plant_catalog", {"text": "tomato", "limit": 3}),
        ("search_plants_online", {"query": "apple"}),
        ("search_plants_online", {"query": " "}),
    )
    assert not catalog[0] and catalog[1]["total"] >= 1 and len(catalog[1]["results"]) <= 3
    assert not online[0]
    assert online[1]["answered_by"] == "trefle"
    assert online[1]["configured_sources"] == ["trefle", "permapeople"]
    assert [r["plant_id"] for r in online[1]["results"] if r["source"] == "trefle"] == ["101", "102"]
    assert empty[0] and "query must be a non-empty text" in empty[2]
    assert fake.calls == ["trefle.search:apple"]


def test_the_catalog_region_metadata_and_filter_over_mcp(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.services.species_catalog import search_offline
    from open_garden_planner.ui.operations.plan_setup import set_garden_location

    no_region, bad_region = _call(
        window, qtbot,
        ("search_plant_catalog", {"text": "tomato", "limit": 5}),
        ("search_plant_catalog", {"text": "okra", "region": "moon"}),
    )
    assert not no_region[0], no_region[2]
    plain = search_offline("tomato")[:5]
    assert [r["scientific_name"] for r in no_region[1]["results"]] == [
        r.scientific_name for r in plain
    ]
    assert no_region[1]["total"] == len(search_offline("tomato"))
    for match in no_region[1]["results"]:
        assert isinstance(match["regions"], list)
        assert match["region_match"] is None
    assert bad_region[0] and "region must be one of" in bad_region[2]

    set_garden_location(
        window._agent_host.op_context, latitude=33.4484, longitude=-112.074,
        region=ARIZONA_LOWER_DESERT, region_source="user",
    )
    okra, unscoped, filtered, unfiltered_unscoped = _call(
        window, qtbot,
        ("search_plant_catalog", {"text": "okra"}),
        ("search_plant_catalog", {"text": "tomato", "limit": 1}),
        ("search_plant_catalog", {"text": "okra", "region": ARIZONA_LOWER_DESERT}),
        ("search_plant_catalog", {
            "text": "tomato", "limit": 1, "region": ARIZONA_LOWER_DESERT,
        }),
    )
    assert not okra[0], okra[2]
    okra_hit = next(
        r for r in okra[1]["results"] if "Abelmoschus" in r["scientific_name"]
    )
    assert okra_hit["regions"] == [ARIZONA_LOWER_DESERT]
    assert okra_hit["region_match"] is True
    assert unscoped[1]["results"][0]["regions"] == []
    assert unscoped[1]["results"][0]["region_match"] is False
    assert not filtered[0], filtered[2]
    ui = search_offline(
        "okra", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
    )
    assert [r["scientific_name"] for r in filtered[1]["results"]] == [
        r.scientific_name for r in ui
    ]
    assert not unfiltered_unscoped[0], unfiltered_unscoped[2]
    assert unfiltered_unscoped[1]["total"] >= 1, "an unscoped record is never filtered out"


def test_without_a_key_the_search_names_the_settings_page_not_a_key(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    configure_keys(trefle=False, perenual=False, permapeople=False)
    [refused] = _call(window, qtbot, ("search_plants_online", {"query": "apple"}))
    assert refused[0] and "Preferences > Online services" in refused[2]
    assert fake.calls == []



#: The real client methods, kept before any fake replaces them.
_REAL = {
    (cls.__name__, name): getattr(cls, name)
    for cls in (TrefleClient, PerenualClient)
    for name in ("search", "get_by_id")
}


@pytest.mark.parametrize("client", [TrefleClient, PerenualClient], ids=["trefle", "perenual"])
@pytest.mark.parametrize("method", ["search", "get_by_id"])
def test_a_failing_provider_reaches_the_agent_without_the_key(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture, client: Any, method: str,
) -> None:
    """The REAL client runs, and the fake is the HTTP layer below it: the request fails
    with the key in its URL, as a ``requests`` error names it (Trefle sends ``token=``,
    Perenual ``key=``). The key reaches no tool text, no result and no log line."""
    import requests

    monkeypatch.setattr(client, method, _REAL[(client.__name__, method)])

    def fail(self: Any, url: str, **kwargs: Any) -> Any:
        query = "&".join(f"{k}={v}" for k, v in (kwargs.get("params") or {}).items())
        raise requests.HTTPError(f"401 Client Error: Unauthorized for url: {url}?{query}")

    monkeypatch.setattr(requests.Session, "get", fail)
    source = "trefle" if client is TrefleClient else "perenual"
    configure_keys(trefle=source == "trefle", perenual=source == "perenual",
                   permapeople=False)
    caplog.set_level(logging.DEBUG)
    if method == "search":
        [refused] = _call(window, qtbot, ("search_plants_online", {"query": "apple"}))
        assert refused[0] and "Every configured plant database failed" in refused[2]
    else:
        plant = _plant(window)
        [refused] = _call(window, qtbot, ("apply_online_species", {
            "item_id": str(plant.item_id), "source": source, "plant_id": "101"}))
        assert refused[0] and "did not return plant '101'" in refused[2]
        assert "plant_species" not in plant.metadata
    assert FAKE_KEY not in caplog.text, "the key reached a log line"


@pytest.mark.perf
def test_stopping_the_server_during_a_fetch_returns_promptly_and_applies_nothing(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """Closing the app with a request in flight: the stop does not wait for the
    provider, and the answer that arrives afterwards is dropped."""
    import time

    plant = _plant(window)
    fake.gate = threading.Event()
    record = _start(window, [("apply_online_species", {
        "item_id": str(plant.item_id), "source": "trefle", "plant_id": "101"})])
    try:
        qtbot.waitUntil(lambda: "trefle.get:101" in fake.calls, timeout=20000)
        window._agent_server = record["server"]  # the app's own stop path
        started = time.monotonic()
        window._stop_agent_api()
        assert time.monotonic() - started < 15.0, "the stop waited for the provider"
    finally:
        fake.gate.set()
    # The client's call never gets an answer (its server is gone); the held fetch ends
    # now, and nothing may apply its answer.
    qtbot.wait(500)
    assert window.canvas_view.command_manager.undo_depth == 0
    assert "plant_species" not in plant.metadata


# ------------------------------------------------------------------ species


def test_apply_online_species_is_one_undo_step(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    plant = _plant(window)
    before = (plant.radius, dict(plant.metadata))
    [applied, again] = _call(
        window, qtbot,
        ("apply_online_species", {"item_id": str(plant.item_id), "source": "trefle",
                                  "plant_id": "101"}),
        ("apply_online_species", {"item_id": str(plant.item_id), "source": "trefle",
                                  "plant_id": "101"}),
    )
    assert not applied[0], applied[2]
    assert applied[1]["scientific_name"] == "Malus domestica"
    assert plant.metadata["plant_species"]["scientific_name"] == "Malus domestica"
    assert again[0] and "already has exactly this species record" in again[2]
    manager = window.canvas_view.command_manager
    assert manager.undo_depth == 1
    manager.undo()
    assert (plant.radius, dict(plant.metadata)) == before


def test_a_plant_removed_during_the_fetch_is_refused_and_nothing_applied(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """Phase 3 checks again: the user deleted the plant while the record was fetched."""
    plant = _plant(window)
    fake.gate = threading.Event()
    record = _start(window, [("apply_online_species", {
        "item_id": str(plant.item_id), "source": "trefle", "plant_id": "101"})])
    qtbot.waitUntil(lambda: "trefle.get:101" in fake.calls, timeout=20000)
    window.canvas_scene.removeItem(plant)  # the main thread is free during the fetch
    fake.gate.set()
    [refused] = _finish(record, qtbot)
    assert refused[0] and "No object with id" in refused[2]
    assert window.canvas_view.command_manager.undo_depth == 0
    assert "plant_species" not in plant.metadata


def test_a_fetch_past_its_deadline_ends_the_call_and_changes_nothing(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.agent_api import network

    monkeypatch.setattr(network, "PLANT_FETCH_TIMEOUT_S", 0.3)
    plant = _plant(window)
    fake.gate = threading.Event()
    try:
        [timed_out] = _call(window, qtbot, ("apply_online_species", {
            "item_id": str(plant.item_id), "source": "trefle", "plant_id": "101"}))
    finally:
        fake.gate.set()
    assert timed_out[0] and "did not finish within 0.3 seconds" in timed_out[2]
    qtbot.wait(100)  # the abandoned fetch ends; its answer is dropped
    assert window.canvas_view.command_manager.undo_depth == 0
    assert "plant_species" not in plant.metadata


# ------------------------------------------------------------------ companions


def test_fetch_companion_data_then_from_the_cache(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    first, second = _call(
        window, qtbot,
        ("fetch_companion_data", {"species_name": "Malus domestica"}),
        ("fetch_companion_data", {"species_name": "Malus domestica"}),
    )
    assert not first[0] and first[1]["from_cache"] is False
    assert (first[1]["companion_count"], first[1]["antagonistic"]) == (2, 1)
    assert not second[0] and second[1]["from_cache"] is True
    assert window._companion_service.get_provider_companions_count() >= 2
    assert window.canvas_view.command_manager.undo_depth == 0
    assert fake.calls.count("permapeople.companions:pp-7") == 1, "the second came from the cache"


def test_an_unknown_plant_is_refused(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    fake.permapeople_knows_plant = False
    [refused] = _call(window, qtbot, ("fetch_companion_data", {"species_name": "Nonsense"}))
    assert refused[0] and "Permapeople has no plant named" in refused[2]


def test_the_window_stays_responsive_during_a_companion_fetch(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """The panel fetches off the main thread: Qt keeps processing events meanwhile."""
    from PyQt6.QtCore import QTimer

    panel = window.companion_panel
    fake.gate = threading.Event()
    ticks: list[int] = []
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    try:
        panel._fetch_permapeople_companions("Malus domestica")  # returns at once
        assert panel._fetch_outcome is not None, "the fetch is running"
        assert not panel._fetch_permapeople_btn.isEnabled()
        qtbot.waitUntil(lambda: len(ticks) >= 5, timeout=5000)  # events while it runs
    finally:
        fake.gate.set()
        timer.stop()
    qtbot.waitUntil(lambda: panel._fetch_outcome is None, timeout=10000)
    assert panel._fetch_permapeople_btn.isEnabled()
    assert window._companion_service.get_provider_companions_count() == 2


# ------------------------------------------------------------------ satellite


def _old_background(win: GardenPlannerApp) -> BackgroundImageItem:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (60, 40), (200, 0, 0)).save(buffer, format="PNG")
    old = BackgroundImageItem.from_fetch_result(
        "old.png", buffer.getvalue(), meters_per_pixel=0.5, bbox_nw=(1.0, 1.0),
        bbox_se=(0.0, 2.0), zoom=12)
    old.setPos(123.0, 45.0)
    old.opacity = 0.4
    win.canvas_scene.addItem(old)
    return old


def _backgrounds(win: GardenPlannerApp) -> list[Any]:
    return [i for i in win.canvas_scene.items() if isinstance(i, BackgroundImageItem)]


def test_load_satellite_background_is_one_undo_step(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    old = _old_background(window)
    scene = window.canvas_scene
    size = (scene.width_cm, scene.height_cm)
    [too_big, loaded] = _call(
        window, qtbot,
        ("load_satellite_background", {**SMALL_AREA, "south": 52.0}),
        ("load_satellite_background", SMALL_AREA),
    )
    assert not loaded[0], loaded[2]
    assert loaded[1]["replaced_images"] == 1 and loaded[1]["tile_grid"] == [1, 1]
    assert 2500 < scene.width_cm < 3500 and 1500 < scene.height_cm < 2500
    [new] = _backgrounds(window)
    assert new is not old and new.geo_metadata["zoom"] == 20
    assert too_big[0] and "each side must be from 0.5 m to 1000 m" in too_big[2]
    assert fake.calls == ["google.tile"], "the refused area cost no request"
    manager = window.canvas_view.command_manager
    assert manager.undo_depth == 1
    manager.undo()
    assert _backgrounds(window) == [old]
    assert (old.pos().x(), old.pos().y(), old.opacity) == (123.0, 45.0, 0.4)
    assert (scene.width_cm, scene.height_cm) == size
    assert window._project_manager.georeference is None  # the binding went with it


def test_the_gui_satellite_import_is_undone_by_one_ctrl_z(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys
    import types

    from open_garden_planner.services.google_maps_service import BoundingBox, FetchResult

    result = FetchResult(
        image=Image.new("RGB", (300, 200), (0, 90, 0)), meters_per_pixel=0.1, zoom=19,
        bbox=BoundingBox(52.5202, 13.4049, 52.5200, 13.4053), tile_grid=(1, 1),
    )

    class _Picker:
        DialogCode = QDialog.DialogCode

        def __init__(self, *_a: Any, **_k: Any) -> None:
            self.fetch_result = result

        @staticmethod
        def is_available(_key: Any = None) -> bool:
            return True

        def exec(self) -> Any:
            return QDialog.DialogCode.Accepted

    # A stand-in module: the real one imports QtWebEngine, which must load before the
    # QApplication exists. The handler imports the dialog from the module at call time.
    picker_module = types.ModuleType("open_garden_planner.ui.dialogs.map_picker_dialog")
    picker_module.MapPickerDialog = _Picker  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, picker_module.__name__, picker_module)
    old = _old_background(window)
    scene = window.canvas_scene
    size = (scene.width_cm, scene.height_cm)
    window._on_load_satellite_background()
    assert len(_backgrounds(window)) == 1 and _backgrounds(window) != [old]
    assert scene.width_cm == pytest.approx(3000.0, abs=11) and window._project_manager.is_dirty
    window.canvas_view.command_manager.undo()
    assert _backgrounds(window) == [old] and (scene.width_cm, scene.height_cm) == size


def test_load_satellite_background_binds_the_georeference_as_the_menu_does(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """With bind_georeference=true the agent's import binds the plan's georeference to the
    picture, as File > Load Satellite Background does (#1041); replacing an existing one
    needs replace_georeference=true, and one undo brings both back with the canvas."""
    from open_garden_planner.ui.operations.plan import set_georeference

    pm, scene = window._project_manager, window.canvas_scene
    [loaded] = _call(window, qtbot,
                     ("load_satellite_background", {**SMALL_AREA, "bind_georeference": True}))
    assert not loaded[0], loaded[2]
    bound = pm.georeference
    assert bound is not None and loaded[1]["georeference_bound"] is True
    assert loaded[1]["georeference"] == bound.to_dict() and bound.fit_north_angle_deg == 0.0
    from PyQt6.QtCore import QRectF

    picture_item = _backgrounds(window)[0]
    picture = picture_item.mapRectToScene(QRectF(picture_item.pixmap().rect()))
    assert (bound.origin_x_cm, bound.origin_y_cm) == (
        picture.center().x(), picture.center().y()
    )

    set_georeference(window._agent_host.op_context, origin_lat=52.52, origin_lon=13.405)
    kept, size = pm.georeference, (scene.width_cm, scene.height_cm)
    requests = len(fake.calls)
    [refused] = _call(
        window, qtbot,
        ("load_satellite_background", {**SMALL_AREA, "bind_georeference": True}),
    )
    assert refused[0] and "replace_georeference=true" in refused[2]
    assert pm.georeference == kept and len(fake.calls) == requests, "refused before the fetch"

    depth = window.canvas_view.command_manager.undo_depth
    [again] = _call(window, qtbot,
                    ("load_satellite_background", {
                        **SMALL_AREA,
                        "bind_georeference": True,
                        "replace_georeference": True,
                    }))
    assert not again[0], again[2]
    assert pm.georeference == bound
    assert window.canvas_view.command_manager.undo_depth == depth + 1
    window.canvas_view.command_manager.undo()
    assert pm.georeference == kept and (scene.width_cm, scene.height_cm) == size


def test_a_four_argument_load_leaves_the_georeference_untouched(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """The published pre-#1041 call keeps its old outcome: replace the background and
    resize the canvas, but do not bind or refuse because of a georeference."""
    from open_garden_planner.ui.operations.plan import set_georeference

    pm = window._project_manager
    set_georeference(window._agent_host.op_context, origin_lat=52.52, origin_lon=13.405)
    kept = pm.georeference
    requests = len(fake.calls)
    [loaded] = _call(window, qtbot, ("load_satellite_background", SMALL_AREA))
    assert not loaded[0], loaded[2]
    assert loaded[1]["georeference_bound"] is False
    assert loaded[1]["georeference"] == kept.to_dict()
    assert pm.georeference == kept and len(fake.calls) == requests + 1
    # The published retry behavior: a SECOND four-argument import is not refused just
    # because the plan has an anchor; it replaces the picture and leaves the anchor.
    [again] = _call(
        window, qtbot,
        ("load_satellite_background", {**SMALL_AREA, "south": SMALL_AREA["south"] + 0.0001}),
    )
    assert not again[0], again[2]
    assert again[1]["georeference_bound"] is False and pm.georeference == kept
    assert len(fake.calls) == requests + 2


def test_the_georeference_switches_are_not_coerced_from_numbers_or_strings(
    window: GardenPlannerApp, qtbot: Any, fake: FakeServices
) -> None:
    """StrictBool: 1 / "yes" / "true" must not become consent to a billed replacement.

    The bind cases run on a plan WITHOUT a georeference, so a coerced ``true`` would
    succeed and fetch instead of being masked by the existing-anchor refusal.
    """
    from open_garden_planner.ui.operations.plan import set_georeference

    pm = window._project_manager
    backgrounds = len(_backgrounds(window))
    requests = len(fake.calls)
    results = _call(
        window, qtbot,
        ("load_satellite_background", {**SMALL_AREA, "bind_georeference": 1}),
        ("load_satellite_background", {**SMALL_AREA, "bind_georeference": "yes"}),
    )
    for refused in results:
        assert refused[0] and not refused[1]
    assert pm.georeference is None and len(fake.calls) == requests
    assert len(_backgrounds(window)) == backgrounds

    # The replacement switch likewise must not turn a string into consent.
    set_georeference(window._agent_host.op_context, origin_lat=52.52, origin_lon=13.405)
    kept = pm.georeference
    requests = len(fake.calls)
    [refused] = _call(
        window, qtbot,
        ("load_satellite_background", {
            **SMALL_AREA,
            "bind_georeference": True,
            "replace_georeference": "true",
        }),
    )
    assert refused[0] and not refused[1]
    assert pm.georeference == kept and len(fake.calls) == requests


# ------------------------------------------------------------------ the search dialog


def _dialog_returning(monkeypatch: pytest.MonkeyPatch, record: Any) -> None:
    from open_garden_planner.ui import dialogs

    class _Dialog:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            self.selected_plant = record

        def exec(self) -> bool:
            return True

    monkeypatch.setattr(dialogs, "PlantSearchDialog", _Dialog)


def test_the_search_dialog_applies_through_the_same_operation(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.models.plant_data import PlantSpeciesData

    plant = _plant(window)
    before = (plant.radius, dict(plant.metadata))
    record = PlantSpeciesData(scientific_name="Malus domestica", common_name="Apple",
                              max_spread_cm=500.0, data_source="trefle", source_id="101")
    _dialog_returning(monkeypatch, record)
    window.canvas_scene.clearSelection()
    plant.setSelected(True)
    shown: list[str] = []
    monkeypatch.setattr(window.statusBar(), "showMessage", lambda text, *_a: shown.append(text))

    window._on_search_plant_database()
    assert plant.metadata["plant_species"]["scientific_name"] == "Malus domestica"
    assert plant.radius == pytest.approx(250.0)
    manager = window.canvas_view.command_manager
    assert manager.undo_depth == 1

    window._on_search_plant_database()  # the same record again: refused, said so
    assert manager.undo_depth == 1 and "already has this species data" in shown[-1]
    manager.undo()
    assert (plant.radius, dict(plant.metadata)) == before


@pytest.mark.parametrize("state", ["constrained", "locked", "grouped"])
def test_a_plant_that_cannot_take_the_species_is_refused_in_the_users_language(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """A constrained plant raised a plain ValueError past the handler's
    ``except OperationRefused`` (the crash dialog), and the "apply database values?"
    question came before the plant was checked. Now every such plant is refused first,
    with translated text, and nothing changes."""
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.ui import plant_species_assignment
    from open_garden_planner.ui.operations.constraints import lock_object_position
    from open_garden_planner.ui.operations.selection import group_items

    plant = _plant(window)
    plant.spacing_radius_cm = 40.0  # a conflicting override: the question would be asked
    context = window._agent_host.op_context
    if state == "constrained":
        lock_object_position(context, item_id=str(plant.item_id))
    elif state == "grouped":
        other = CircleItem(center_x=600.0, center_y=600.0, radius=20.0,
                           object_type=ObjectType.TREE)
        window.canvas_scene.addItem(other)
        group_items(context, [plant, other])
    else:
        layer = window.canvas_scene.active_layer
        plant.layer_id = layer.id
        layer.locked = True
    depth = window.canvas_view.command_manager.undo_depth
    asked: list[bool] = []
    monkeypatch.setattr(plant_species_assignment, "confirm_apply_database_values",
                        lambda _parent: asked.append(True) or True)
    shown: list[str] = []
    monkeypatch.setattr(window.statusBar(), "showMessage", lambda text, *_a: shown.append(text))
    record = PlantSpeciesData(scientific_name="Malus domestica", common_name="Apple",
                              max_spread_cm=500.0, data_source="trefle", source_id="101")

    window._apply_searched_species(plant, record)

    assert asked == []
    assert window.canvas_view.command_manager.undo_depth == depth
    assert "plant_species" not in plant.metadata
    expected = {
        "constrained": "geometric constraints",
        "locked": "locked layer",
        "grouped": "inside a group",
    }[state]
    assert shown and expected in shown[-1]
    assert "_" not in shown[-1], "an agent's text (it names tools) reached the user"


def test_the_dialog_asks_about_a_conflicting_override_before_the_operation(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.ui import plant_species_assignment

    plant = _plant(window)
    plant.spacing_radius_cm = 40.0
    asked: list[bool] = []

    def keep(_parent: Any) -> bool:
        asked.append(True)
        return False  # "Keep custom values"

    monkeypatch.setattr(plant_species_assignment, "confirm_apply_database_values", keep)
    _dialog_returning(monkeypatch, PlantSpeciesData(
        scientific_name="Malus domestica", common_name="Apple", max_spread_cm=500.0,
        data_source="trefle", source_id="101"))
    window.canvas_scene.clearSelection()
    plant.setSelected(True)
    window._on_search_plant_database()
    assert asked == [True]
    assert plant.spacing_radius_cm == 40.0 and plant.radius == 20.0


def test_assign_species_keeps_the_usda_symbol_through_save_and_reopen(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """The offline search turns a bundled record into a ``PlantSpeciesData``; its
    serializer dropped ``usda_symbol``, so Assign Species lost the symbol the gallery
    drop kept (tomato, SOLY2)."""
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.services.species_catalog import search_offline
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

    record = next(r for r in search_offline("Solanum lycopersicum")
                  if r.scientific_name == "Solanum lycopersicum")
    assert record.usda_symbol == "SOLY2"
    plant = _plant(window)
    _dialog_returning(monkeypatch, record)
    window.canvas_scene.clearSelection()
    plant.setSelected(True)

    window._on_search_plant_database()
    assert plant.metadata["plant_species"]["usda_symbol"] == "SOLY2"

    path = tmp_path / "tomato.ogp"
    window._project_manager.save(window.canvas_scene, path)
    reopened = CanvasScene()
    ProjectManager().load(reopened, path)
    species = [i.metadata["plant_species"] for i in reopened.items()
               if isinstance(getattr(i, "metadata", None), dict) and i.metadata.get("plant_species")]
    assert [s["usda_symbol"] for s in species] == ["SOLY2"]
