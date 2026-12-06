"""Google Geocoding address lookup: opt-in, bounded, never leaks the key (#1041)."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from open_garden_planner.config.settings import AppSettings
from open_garden_planner.core.i18n import format_lat_lon
from open_garden_planner.services import geocoding_service as svc

KEY = "AIzaSyTESTKEY-not-real"
OK = {
    "status": "OK",
    "results": [
        {
            "formatted_address": "Brandenburg Gate, Berlin",
            "geometry": {"location": {"lat": 52.5163, "lng": 13.3777}},
        }
    ],
}


class _Response:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self._body = body
        self.status_code = status

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def iter_content(self, chunk_size: int = 1) -> Any:
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def boom(*_a: Any, **_k: Any) -> Any:
        calls.append("get")
        raise AssertionError("the network must not be contacted")

    monkeypatch.setattr(svc.requests, "get", boom)
    return calls


@pytest.mark.parametrize(
    ("enabled", "key", "address", "code"),
    [
        (False, KEY, "Berlin", "turned_off"),
        (None, KEY, "Berlin", "turned_off"),
        (1, KEY, "Berlin", "turned_off"),  # truthy but not True
        (True, "", "Berlin", "no_key"),
        (True, "   ", "Berlin", "no_key"),
        (True, KEY, "   ", "blank"),
        (True, KEY, "x" * (svc.MAX_ADDRESS_CHARS + 1), "too_long"),
    ],
)
def test_a_refused_lookup_never_contacts_google(
    monkeypatch: pytest.MonkeyPatch, enabled: Any, key: str, address: str, code: str
) -> None:
    calls = _forbid_network(monkeypatch)
    with pytest.raises(svc.GeocodingDisabledError) as caught:
        svc.geocode_address(address, api_key=key, enabled=enabled)
    assert caught.value.code == code
    assert calls == []


def test_the_opt_in_setting_is_off_by_default(qtbot: Any) -> None:
    assert AppSettings.DEFAULT_GEOCODING_ENABLED is False
    assert AppSettings.KEY_GEOCODING_ENABLED == "online/google_geocoding_enabled"


def test_a_good_answer_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    seen: dict[str, Any] = {}

    def fake_get(url: str, **kwargs: Any) -> _Response:
        seen.update(url=url, **kwargs)
        return _Response(json.dumps(OK).encode())

    monkeypatch.setattr(svc.requests, "get", fake_get)
    hit = svc.geocode_address("  Brandenburg Gate ", api_key=KEY, enabled=True)
    assert (hit.lat, hit.lon) == (52.5163, 13.3777)
    assert hit.formatted_address == "Brandenburg Gate, Berlin"
    assert seen["url"].startswith("https://maps.googleapis.com/")
    assert seen["params"]["address"] == "Brandenburg Gate"
    assert seen["timeout"] == svc.TIMEOUT_S


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"status": "ZERO_RESULTS", "results": []}, "no_match"),
        ({"status": "REQUEST_DENIED", "error_message": f"bad key {KEY}"}, "refused"),
        ({"status": "OK", "results": []}, "bad_answer"),
        ([], "bad_answer"),
        ({"status": "OK", "results": [{"geometry": {"location": {"lat": 91, "lng": 0}}}]}, "bad_answer"),
        ({"status": "OK", "results": [{"geometry": {"location": {"lat": True, "lng": 0}}}]}, "bad_answer"),
        ({"status": "OK", "results": [{"geometry": {"location": {"lat": float("nan"), "lng": 0}}}]}, "bad_answer"),
    ],
)
def test_a_bad_answer_is_refused_without_echoing_google_text(payload: Any, code: str) -> None:
    with pytest.raises(svc.GeocodingError) as caught:
        svc.parse_response(payload)
    assert caught.value.code == code
    assert KEY not in str(caught.value)


def test_a_network_error_does_not_leak_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(url: str, **_k: Any) -> Any:
        raise requests.ConnectionError(f"failed for {url}?key={KEY}")

    monkeypatch.setattr(svc.requests, "get", fail)
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
    assert KEY not in str(caught.value)
    assert caught.value.__cause__ is None


def test_an_oversized_answer_and_a_non_200_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        svc.requests, "get", lambda *_a, **_k: _Response(b"x" * (svc.MAX_RESPONSE_BYTES + 1))
    )
    with pytest.raises(svc.GeocodingError) as big:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert big.value.code == "too_large"
    monkeypatch.setattr(svc.requests, "get", lambda *_a, **_k: _Response(b"{}", status=500))
    with pytest.raises(svc.GeocodingError) as http:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert http.value.code == "http"


def test_a_non_json_answer_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc.requests, "get", lambda *_a, **_k: _Response(b"<html>"))
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "bad_answer"


def test_format_lat_lon_is_signed_decimal_degrees(qtbot: Any) -> None:
    assert format_lat_lon(52.5, -13.25) == "52.500000, -13.250000"


def test_a_slow_trickle_hits_the_overall_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0.0, 1.0, 100.0, 200.0])
    monkeypatch.setattr(svc.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(
        svc.requests, "get", lambda *_a, **_k: _Response(b"x" * 100_000)
    )
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
