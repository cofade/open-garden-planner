"""Phase 2 of the network actions (#834): the fetches and their one deadline.

The fetches (``services/network_fetch.py``) turn every failure into their own sentence;
``agent_api/network.fetch_off_main`` runs one in a worker thread under one deadline and
sets the cancel flag the fetch polls. A recognisable fake key, put where a real HTTP
library puts it (the request URL in an exception's text), appears in no result, no
error text and no log line.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import anyio
import pytest
import requests

from open_garden_planner.agent_api.network import fetch_off_main
from open_garden_planner.services.google_maps_service import BoundingBox
from open_garden_planner.services.network_fetch import (
    CompanionRequest,
    NetworkFetchError,
    PlantSearchRequest,
    SatelliteRequest,
    SpeciesDetailRequest,
    fetch_permapeople_companions,
    fetch_satellite_image,
    fetch_species_detail,
    search_plants_online,
)
from open_garden_planner.services.plant_api.base import PlantDetailUnavailableError
from open_garden_planner.services.plant_api.manager import PlantAPIManager
from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient
from tests.network_fakes import (
    FAKE_KEY,
    FAKE_SECRET,
    FakeServices,
    block_internet,
    install_fake_services,
)

AREA = BoundingBox(52.52018, 13.40490, 52.52000, 13.40534)


@pytest.fixture(autouse=True)
def guard(monkeypatch: pytest.MonkeyPatch) -> Any:
    guard = block_internet(monkeypatch)
    yield guard
    assert guard.attempts == [], "a test reached for the network"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeServices:
    return install_fake_services(monkeypatch)


def _manager(**keys: str) -> PlantAPIManager:
    return PlantAPIManager(
        trefle_api_token=keys.get("trefle"),
        perenual_api_key=keys.get("perenual"),
        permapeople_key_id=keys.get("permapeople"),
        permapeople_key_secret=FAKE_SECRET if keys.get("permapeople") else None,
    )


def _search(manager: PlantAPIManager, query: str = "zz-fake-834") -> dict[str, Any]:
    request = PlantSearchRequest(manager, query, 10, tuple(manager.configured_sources))
    return search_plants_online(request)


# ------------------------------------------------------------------ search


def test_the_search_names_the_one_database_that_answered(fake: FakeServices) -> None:
    found = _search(_manager(trefle=FAKE_KEY, permapeople=FAKE_KEY))
    assert found["answered_by"] == "trefle"
    assert found["configured_sources"] == ["trefle", "permapeople"]
    online = [m for m in found["results"] if m["source"] == "trefle"]
    assert [m["plant_id"] for m in online] == ["101", "102"]
    assert online[0] == {
        "source": "trefle", "plant_id": "101", "scientific_name": "Malus domestica",
        "common_name": "Apple", "family": "Rosaceae", "max_height_cm": 800.0,
        "max_spread_cm": 600.0, "regions": [], "region_match": None,
    }
    assert not any(c.startswith("permapeople") for c in fake.calls), "stops at the first"


def test_a_failing_database_is_reported_while_the_next_answers(fake: FakeServices) -> None:
    from open_garden_planner.services.plant_api.base import PlantAPIError

    fake.trefle_error = PlantAPIError("down")
    found = _search(_manager(trefle=FAKE_KEY, permapeople=FAKE_KEY), "Malus domestica")
    assert found["answered_by"] == "permapeople"
    assert found["failed_sources"] == ["trefle"]


def test_no_match_is_an_honest_empty_answer(fake: FakeServices) -> None:
    fake.trefle_results = []
    found = _search(_manager(trefle=FAKE_KEY))
    assert (found["answered_by"], found["results"]) == (None, [])


def test_the_key_in_a_failing_request_url_reaches_no_text_and_no_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Fake at the HTTP layer: Trefle sends its token in the URL, and a ``requests``
    error names the URL. The key must not come out of any layer above."""

    def fail(self: Any, url: str, **kwargs: Any) -> Any:
        params = kwargs.get("params") or {}
        query = "&".join(f"{k}={v}" for k, v in params.items())
        raise requests.HTTPError(f"401 Client Error: Unauthorized for url: {url}?{query}")

    monkeypatch.setattr(requests.Session, "get", fail)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(NetworkFetchError) as caught:
        _search(_manager(trefle=FAKE_KEY))
    assert caught.value.code == "fetch_failed"
    assert FAKE_KEY not in str(caught.value)
    assert FAKE_KEY not in caplog.text, "the key reached a log line"
    assert caught.value.__cause__ is None and caught.value.__context__ is not None
    assert FAKE_KEY not in repr(caught.value.__context__), "a logged traceback would show it"


# ------------------------------------------------------------------ species detail


def _detail(manager: PlantAPIManager, plant_id: str = "101") -> Any:
    return fetch_species_detail(SpeciesDetailRequest(manager, "x", "trefle", plant_id))


def test_the_detail_record_is_the_one_asked_for(fake: FakeServices) -> None:
    detail = _detail(_manager(trefle=FAKE_KEY))
    assert (detail.source_id, detail.scientific_name) == ("101", "Malus domestica")


@pytest.mark.parametrize(("case", "code"), [
    ("unknown", "fetch_failed"),
    ("unavailable", "detail_unavailable"),
    ("other_record", "wrong_record"),
])
def test_a_detail_failure_is_its_own_sentence(
    fake: FakeServices, monkeypatch: pytest.MonkeyPatch, case: str, code: str
) -> None:
    manager = _manager(trefle=FAKE_KEY)
    if case == "unavailable":
        def unavailable(*_a: Any, **_k: Any) -> Any:
            raise PlantDetailUnavailableError(f"paid plan, token={FAKE_KEY}")
        monkeypatch.setattr(manager, "get_by_id", unavailable)
    elif case == "other_record":
        from open_garden_planner.models.plant_data import PlantSpeciesData

        other = PlantSpeciesData(scientific_name="Pyrus", common_name="Pear", source_id="999")
        monkeypatch.setattr(manager, "get_by_id", lambda *_a: other)
    with pytest.raises(NetworkFetchError) as caught:
        _detail(manager, "555" if case == "unknown" else "101")
    assert caught.value.code == code and FAKE_KEY not in str(caught.value)


# ------------------------------------------------------------------ companions


def _client() -> PermapeopleClient:
    return PermapeopleClient(key_id=FAKE_KEY, key_secret=FAKE_SECRET)


def test_companions_come_from_the_named_plant(fake: FakeServices) -> None:
    rows = fetch_permapeople_companions(CompanionRequest("Malus domestica", None, _client()))
    assert [r["plant_b"] for r in rows] == ["Allium schoenoprasum", "Juglans nigra"]
    assert fake.calls == ["permapeople.search:Malus domestica", "permapeople.companions:pp-7"]


def test_a_cached_answer_makes_no_request(fake: FakeServices) -> None:
    rows = fetch_permapeople_companions(CompanionRequest("Malus", [{"plant_b": "x"}]))
    assert rows == [{"plant_b": "x"}] and fake.calls == []


def test_an_unknown_plant_and_a_failure_are_refused(
    fake: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.permapeople_knows_plant = False
    with pytest.raises(NetworkFetchError) as caught:
        fetch_permapeople_companions(CompanionRequest("Nonsense", None, _client()))
    assert caught.value.code == "no_such_plant"

    def boom(*_a: Any, **_k: Any) -> Any:
        raise requests.ConnectionError(f"https://permapeople.org/api?secret={FAKE_SECRET}")

    fake.permapeople_knows_plant = True
    monkeypatch.setattr(PermapeopleClient, "get_companions", boom)
    with pytest.raises(NetworkFetchError) as caught:
        fetch_permapeople_companions(CompanionRequest("Malus", None, _client()))
    assert caught.value.code == "fetch_failed" and FAKE_SECRET not in str(caught.value)
    with pytest.raises(NetworkFetchError):
        fetch_permapeople_companions(CompanionRequest("Malus", None, None))


# ------------------------------------------------------------------ satellite


def test_the_satellite_fetch_runs_the_real_mosaic_logic_on_a_fake_tile(
    fake: FakeServices,
) -> None:
    image = fetch_satellite_image(SatelliteRequest(AREA, FAKE_KEY))
    assert image.png_bytes.startswith(b"\x89PNG") and image.zoom == 20
    assert image.tile_grid == (1, 1) and fake.calls == ["google.tile"]
    assert FAKE_KEY not in repr(image) and FAKE_KEY not in repr(SatelliteRequest(AREA, FAKE_KEY))


def test_a_cancelled_or_failed_satellite_fetch_is_refused(
    fake: FakeServices, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(NetworkFetchError) as caught:
        fetch_satellite_image(SatelliteRequest(AREA, FAKE_KEY), lambda: True)
    assert caught.value.code == "cancelled"
    fake.tile_error = RuntimeError(f"403 for url https://maps.googleapis.com/?key={FAKE_KEY}")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(NetworkFetchError) as caught:
        fetch_satellite_image(SatelliteRequest(AREA, FAKE_KEY))
    assert caught.value.code == "fetch_failed"
    assert FAKE_KEY not in str(caught.value) and FAKE_KEY not in caplog.text


# ------------------------------------------------------------------ the deadline


def _run(fetch: Any, timeout_s: float = 5.0) -> Any:
    async def body() -> Any:
        return await fetch_off_main(fetch, timeout_s=timeout_s, what="The test fetch")

    return anyio.run(body)


def test_the_fetch_runs_on_a_daemon_thread_off_the_calling_one() -> None:
    """A daemon: an abandoned request must never hold the app's exit."""
    caller = threading.get_ident()
    ident, daemon = _run(lambda _cancelled: (threading.get_ident(),
                                             threading.current_thread().daemon))
    assert ident != caller and daemon is True


@pytest.mark.perf
def test_a_fetch_that_outlasts_the_deadline_is_cancelled_and_reported() -> None:
    seen: dict[str, Any] = {}

    def slow(cancelled: Any) -> str:
        deadline = time.monotonic() + 5.0
        while not cancelled() and time.monotonic() < deadline:
            time.sleep(0.01)
        seen["cancelled"] = cancelled()
        return "late"

    started = time.monotonic()
    with pytest.raises(ValueError, match="did not finish within 0.2 seconds; nothing was changed"):
        _run(slow, timeout_s=0.2)
    assert time.monotonic() - started < 3.0, "the call waited for the abandoned fetch"
    deadline = time.monotonic() + 5.0
    while "cancelled" not in seen and time.monotonic() < deadline:
        time.sleep(0.01)
    assert seen["cancelled"] is True, "the fetch was not told to stop"


def test_a_fetch_error_becomes_its_own_sentence() -> None:
    def failing(_cancelled: Any) -> None:
        raise NetworkFetchError("fetch_failed", "It failed politely.")

    with pytest.raises(ValueError, match="^It failed politely.$"):
        _run(failing)


def test_an_unexpected_error_never_passes_its_text_on(caplog: pytest.LogCaptureFixture) -> None:
    def leaking(_cancelled: Any) -> None:
        raise RuntimeError(f"GET https://trefle.io/?token={FAKE_KEY}")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(ValueError) as caught:
        _run(leaking)
    assert "failed unexpectedly; nothing was changed" in str(caught.value)
    assert FAKE_KEY not in str(caught.value) and FAKE_KEY not in caplog.text
