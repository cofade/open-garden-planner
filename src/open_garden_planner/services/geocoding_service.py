"""Google Geocoding address lookup for the georeference dialog (#1041, ADR-087).

The ONE module that sends an address to Google Geocoding. It is opt-in twice over: the
caller must pass ``enabled=True`` (the Preferences tick, off by default) and a key, and
the lookup refuses before any connection otherwise. Nothing here runs on its own: only a
click on the dialog's *Look up* button reaches it, and no agent tool does.

The key travels in the request URL, so no exception text from ``requests`` is ever
passed on (it can contain the URL); an error carries a fixed, key-free message.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from typing import Any

import requests

_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
#: A geocoding answer is a few KB; anything near this is not one.
MAX_RESPONSE_BYTES = 256 * 1024
MAX_ADDRESS_CHARS = 200
TIMEOUT_S = 10.0
#: The whole answer, not one read: a slow trickle cannot hold the lookup open.
DEADLINE_S = 15.0


class GeocodingError(RuntimeError):
    """A lookup that did not produce a position. The text is safe to show (no key).

    ``code`` is a stable reason the dialog translates: ``turned_off``, ``no_key``,
    ``blank``, ``too_long``, ``no_match``, ``refused``, ``http``, ``unreachable``,
    ``too_large`` or ``bad_answer``.
    """

    def __init__(self, message: str, code: str = "bad_answer") -> None:
        super().__init__(message)
        self.code = code


class GeocodingDisabledError(GeocodingError):
    """The lookup was refused before any connection: the opt-in or the key is missing."""


@dataclass(frozen=True)
class GeocodeResult:
    """The best match for an address."""

    lat: float
    lon: float
    formatted_address: str


def _body(response: Any) -> bytes:
    content = bytearray()
    deadline = time.monotonic() + DEADLINE_S
    for chunk in response.iter_content(chunk_size=16_384):
        if time.monotonic() > deadline:
            raise GeocodingError("Google Geocoding could not be reached.", "unreachable")
        content.extend(chunk)
        if len(content) > MAX_RESPONSE_BYTES:
            raise GeocodingError("The geocoding answer was too large.", "too_large")
    return bytes(content)


def parse_response(payload: Any) -> GeocodeResult:
    """The first result of a Geocoding API answer; :class:`GeocodingError` otherwise."""
    if not isinstance(payload, dict):
        raise GeocodingError("The geocoding answer was not understood.")
    status = payload.get("status")
    if status == "ZERO_RESULTS":
        raise GeocodingError("No place matches this address.", "no_match")
    if status != "OK":
        # Only the status code, never the free-text error_message (it can echo the key).
        code = status if isinstance(status, str) and status.isidentifier() else "UNKNOWN"
        raise GeocodingError(f"Google Geocoding refused the request ({code}).", "refused")
    results = payload.get("results")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise GeocodingError("The geocoding answer was not understood.")
    first = results[0]
    location = (first.get("geometry") or {}).get("location") if isinstance(
        first.get("geometry"), dict
    ) else None
    if not isinstance(location, dict):
        raise GeocodingError("The geocoding answer was not understood.")
    lat, lon = location.get("lat"), location.get("lng")
    ok = all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        for v in (lat, lon)
    )
    if not ok or not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):  # type: ignore[operator]
        raise GeocodingError("The geocoding answer was not understood.")
    text = first.get("formatted_address")
    return GeocodeResult(
        lat=float(lat),  # type: ignore[arg-type]
        lon=float(lon),  # type: ignore[arg-type]
        formatted_address=text[:300] if isinstance(text, str) else "",
    )


def geocode_address(address: str, *, api_key: str, enabled: bool) -> GeocodeResult:
    """Look an address up with Google Geocoding.

    Raises :class:`GeocodingDisabledError` before any connection when ``enabled`` is not
    exactly ``True``, the key is empty, or the address is blank or over
    :data:`MAX_ADDRESS_CHARS`.
    """
    if enabled is not True:
        raise GeocodingDisabledError("Address lookup is turned off in Preferences.", "turned_off")
    if not isinstance(api_key, str) or not api_key.strip():
        raise GeocodingDisabledError("Address lookup needs a Google Maps API key.", "no_key")
    text = address.strip() if isinstance(address, str) else ""
    if not text:
        raise GeocodingDisabledError("Type an address first.", "blank")
    if len(text) > MAX_ADDRESS_CHARS:
        raise GeocodingDisabledError("The address is too long.", "too_long")
    try:
        with requests.get(
            _GEOCODE_URL,
            params={"address": text, "key": api_key.strip()},
            timeout=TIMEOUT_S,
            stream=True,
        ) as response:
            if response.status_code != 200:
                raise GeocodingError(f"Google Geocoding answered HTTP {response.status_code}.", "http")
            body = _body(response)
    except GeocodingError:
        raise
    except requests.RequestException:
        # Not the exception text: it can contain the request URL, and so the key.
        raise GeocodingError("Google Geocoding could not be reached.", "unreachable") from None
    try:
        payload = json.loads(body)
    except ValueError:
        raise GeocodingError("The geocoding answer was not understood.") from None
    return parse_response(payload)
