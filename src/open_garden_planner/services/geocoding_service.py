"""Google Geocoding address lookup for the georeference dialog (#1041, ADR-088).

The ONE module that sends an address to Google Geocoding. It is opt-in twice over: the
caller must pass ``enabled=True`` (the Preferences tick, off by default) and a key, and
the lookup refuses before any connection otherwise. Nothing here runs on its own: only a
click on the dialog's *Look up* button reaches it, and no agent tool does.

The key travels in the request URL, so no exception text from ``requests`` is ever
passed on (it can contain the URL); an error carries a fixed, key-free message.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass
from typing import Any

import requests

_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
#: A geocoding answer is a few KB; anything near this is not one.
MAX_RESPONSE_BYTES = 256 * 1024
MAX_ADDRESS_CHARS = 200
_CHUNK_BYTES = 1_024
CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 5.0
#: The whole lookup, from the request start through the last body byte. ``requests`` only
#: bounds each socket operation, so the request runs in a helper thread the caller stops
#: waiting for at this deadline; the helper then sees ``cancel`` between chunks and ends
#: within one read timeout.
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


class _DropGeocodeRecords(logging.Filter):
    """Keep the request line, which carries the address and the API key, out of any log.

    urllib3 logs ``GET /maps/api/geocode/json?address=...&key=...`` at DEBUG. A debug log
    level must never write that anywhere.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
        except Exception:
            return False
        return "geocode" not in text.lower() and "key=" not in text.lower()


for _name in ("urllib3.connectionpool", "urllib3.util.retry", "urllib3.response"):
    logging.getLogger(_name).addFilter(_DropGeocodeRecords())


def _number(value: Any) -> float:
    """``value`` as a float, only after it is known to be a real number in range.

    The type and the range are checked on the JSON value itself: ``float(10**400)`` and
    ``math.isfinite(10**400)`` raise OverflowError, a comparison does not.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeocodingError("The geocoding answer was not understood.")
    if isinstance(value, float) and not math.isfinite(value):
        raise GeocodingError("The geocoding answer was not understood.")
    return float(value) if -1e9 <= value <= 1e9 else float("nan")


def parse_response(payload: Any) -> GeocodeResult:
    """The first result of a Geocoding API answer; :class:`GeocodingError` otherwise."""
    if not isinstance(payload, dict):
        raise GeocodingError("The geocoding answer was not understood.")
    status = payload.get("status")
    if status == "ZERO_RESULTS":
        raise GeocodingError("No place matches this address.", "no_match")
    if status != "OK":
        # A fixed text: neither the provider's status string nor its free-text
        # error_message is shown or logged (they can echo the request, and so the key).
        raise GeocodingError("Google Geocoding refused the request.", "refused")
    results = payload.get("results")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise GeocodingError("The geocoding answer was not understood.")
    first = results[0]
    geometry = first.get("geometry")
    location = geometry.get("location") if isinstance(geometry, dict) else None
    if not isinstance(location, dict):
        raise GeocodingError("The geocoding answer was not understood.")
    lat, lon = _number(location.get("lat")), _number(location.get("lng"))
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):  # False for the NaN of a huge int
        raise GeocodingError("The geocoding answer was not understood.")
    text = first.get("formatted_address")
    return GeocodeResult(
        lat=lat, lon=lon, formatted_address=text[:300] if isinstance(text, str) else ""
    )


def _fetch(text: str, key: str, cancel: threading.Event, out: dict[str, Any]) -> None:
    """The request, in a helper thread. Leaves ``body`` or ``error`` in ``out``."""
    try:
        with requests.get(
            _GEOCODE_URL,
            params={"address": text, "key": key},
            timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
            stream=True,
            allow_redirects=False,  # one HTTPS destination: a redirect is never followed
        ) as response:
            if response.status_code != 200:
                # Includes every 3xx: its body is never read.
                raise GeocodingError(
                    f"Google Geocoding answered HTTP {response.status_code}.", "http"
                )
            content = bytearray()
            for chunk in response.iter_content(chunk_size=_CHUNK_BYTES):
                if cancel.is_set():
                    return
                content.extend(chunk)
                if len(content) > MAX_RESPONSE_BYTES:
                    raise GeocodingError("The geocoding answer was too large.", "too_large")
            out["body"] = bytes(content)
    except GeocodingError as exc:
        out["error"] = exc
    except requests.RequestException:
        # Not the exception text: it can contain the request URL, and so the key.
        out["error"] = GeocodingError("Google Geocoding could not be reached.", "unreachable")
    except Exception:
        out["error"] = GeocodingError("The geocoding answer was not understood.")


def geocode_address(address: str, *, api_key: str, enabled: bool) -> GeocodeResult:
    """Look an address up with Google Geocoding.

    Raises :class:`GeocodingDisabledError` before any connection when ``enabled`` is not
    exactly ``True``, the key is empty, or the address is blank or over
    :data:`MAX_ADDRESS_CHARS`. The whole lookup is over after :data:`DEADLINE_S`.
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
    cancel = threading.Event()
    out: dict[str, Any] = {}
    helper = threading.Thread(
        target=_fetch, args=(text, api_key.strip(), cancel, out), daemon=True,
        name="geocoding-request",
    )
    helper.start()
    helper.join(DEADLINE_S)
    if helper.is_alive():
        cancel.set()
        raise GeocodingError("Google Geocoding could not be reached.", "unreachable")
    error = out.get("error")
    if error is not None:
        raise error
    try:
        payload = json.loads(out.get("body", b""))
    except (ValueError, RecursionError):
        raise GeocodingError("The geocoding answer was not understood.") from None
    return parse_response(payload)
