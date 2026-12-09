"""Google Geocoding address lookup for the georeference dialog (#1041, ADR-088).

The ONE module that sends an address to Google Geocoding. It is opt-in twice over: the
caller must pass ``enabled=True`` (the Preferences tick, off by default) and a key, and
the lookup refuses before any connection otherwise. Nothing here runs on its own: only a
click on the dialog's *Look up* button reaches it, and no agent tool does.

The key travels in the request URL, so no exception text from ``requests`` is ever
passed on (it can contain the URL); an error carries a fixed, key-free message.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.util.timeout import Timeout as Urllib3Timeout

_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
#: A geocoding answer is a few KB; anything near this is not one.
MAX_RESPONSE_BYTES = 256 * 1024
MAX_ADDRESS_CHARS = 200
_CHUNK_BYTES = 1_024
CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 5.0
#: The whole lookup, from the request start through the last body byte. ``requests`` only
#: bounds each socket operation, so the request runs in a helper thread the caller stops
#: waiting for at this deadline. Once the headers publish the socket, a cancel shuts it
#: down. Before that the abort handle is unavailable, and a peer that trickles headers
#: can keep the helper alive across repeated reads, beyond any single operation timeout
#: (DNS is not covered). It stays below the app's 12 s worker drain
#: (``core/worker_lifecycle.drain_retiring_workers``) so a closed dialog cannot leave a
#: running QThread at Qt teardown.
DEADLINE_S = 10.0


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


@dataclass(frozen=True)
class AddressLookupRequest:
    """What the GUI-only ``prepare_address_lookup`` operation returns (phase 1).

    The key stays out of ``repr`` and out of any tool result; the dialog hands this
    object to its worker, which calls :func:`geocode_address`.
    """

    address: str
    api_key: str = field(repr=False)


class _DropGeocodeRecords(logging.Filter):
    """Keep the request line, which carries the address and the API key, out of any log.

    urllib3 logs ``GET /maps/api/geocode/json?address=...&key=...`` at DEBUG. A debug log
    level must never write that anywhere. The filter matches the Geocoding request target
    only, so unrelated urllib3 records that happen to contain ``key=`` still get through.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
        except Exception:
            return False
        return "maps/api/geocode" not in text.lower()


for _name in ("urllib3.connectionpool", "urllib3.util.retry", "urllib3.response"):
    logging.getLogger(_name).addFilter(_DropGeocodeRecords())


class _NoRedirectBodySession(requests.Session):
    """A Session that never resolves a redirect, so a 3xx body is never read.

    ``requests`` builds ``Response.next`` even when ``allow_redirects=False``, and its
    ``resolve_redirects`` consumes the redirect body before yielding that next request.
    A redirect with a huge body would therefore be read outside the size cap. This
    override makes the ``yield_requests`` call return nothing, so the body is untouched;
    a 3xx is then refused by its status alone.
    """

    def __init__(
        self,
        *,
        holder: dict[str, Any] | None = None,
        cancel: threading.Event | None = None,
        deadline: float | None = None,
    ) -> None:
        super().__init__()
        if holder is not None or cancel is not None or deadline is not None:
            adapter = _AbortableGeocodingAdapter(
                holder=holder, cancel=cancel, deadline=deadline
            )
            self.mount("https://", adapter)
            self.mount("http://", adapter)

    def resolve_redirects(self, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("yield_requests"):
            return iter(())
        return super().resolve_redirects(*args, **kwargs)


def _make_tracked_pool_classes(
    holder: dict[str, Any] | None,
    cancel: threading.Event | None,
    deadline: float | None,
) -> dict[str, type[HTTPConnectionPool]]:
    """Build per-request urllib3 pool/connection classes with early socket publication
    and a total-deadline timeout (#1213)."""

    def _publish_and_check(sock: socket.socket) -> socket.socket:
        if holder is not None:
            holder["sock"] = sock
        if cancel is not None and cancel.is_set():
            with contextlib.suppress(Exception):
                sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(Exception):
                sock.close()
            raise OSError("geocoding request cancelled")
        if deadline is not None and time.monotonic() >= deadline:
            with contextlib.suppress(Exception):
                sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(Exception):
                sock.close()
            raise TimeoutError("geocoding deadline exceeded")
        return sock

    class _TrackedHTTPConnection(HTTPConnection):
        def _new_conn(self) -> socket.socket:
            if cancel is not None and cancel.is_set():
                raise OSError("geocoding request cancelled")
            return _publish_and_check(super()._new_conn())

    class _TrackedHTTPSConnection(HTTPSConnection):
        def _new_conn(self) -> socket.socket:
            if cancel is not None and cancel.is_set():
                raise OSError("geocoding request cancelled")
            return _publish_and_check(super()._new_conn())

    def _bound_timeout(timeout: Any) -> Any:
        if deadline is None:
            return timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("geocoding deadline exceeded")
        connect = min(CONNECT_TIMEOUT_S, remaining)
        read = min(READ_TIMEOUT_S, remaining)
        if isinstance(timeout, Urllib3Timeout):
            if isinstance(timeout.connect_timeout, (int, float)):
                connect = min(float(timeout.connect_timeout), remaining)
            if isinstance(timeout.read_timeout, (int, float)):
                read = min(float(timeout.read_timeout), remaining)
        return Urllib3Timeout(connect=connect, read=read, total=remaining)

    class _TrackedHTTPPool(HTTPConnectionPool):
        ConnectionCls = _TrackedHTTPConnection

        def urlopen(self, method: str, url: str, *args: Any, **kwargs: Any) -> Any:
            kwargs["timeout"] = _bound_timeout(kwargs.get("timeout"))
            return super().urlopen(method, url, *args, **kwargs)

    class _TrackedHTTPSPool(HTTPSConnectionPool):
        ConnectionCls = _TrackedHTTPSConnection

        def urlopen(self, method: str, url: str, *args: Any, **kwargs: Any) -> Any:
            kwargs["timeout"] = _bound_timeout(kwargs.get("timeout"))
            return super().urlopen(method, url, *args, **kwargs)

    return {"http": _TrackedHTTPPool, "https": _TrackedHTTPSPool}


class _AbortableGeocodingAdapter(HTTPAdapter):
    """HTTPAdapter that publishes the raw TCP socket on connect and enforces one total
    deadline across connect, header reads and body reads (#1213)."""

    def __init__(
        self,
        *,
        holder: dict[str, Any] | None,
        cancel: threading.Event | None,
        deadline: float | None,
    ) -> None:
        self._pool_classes = _make_tracked_pool_classes(holder, cancel, deadline)
        super().__init__(pool_connections=1, pool_maxsize=1, max_retries=0)

    def init_poolmanager(
        self,
        connections: int,
        maxsize: int,
        block: bool = False,
        **pool_kwargs: Any,
    ) -> None:
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
        self.poolmanager.pool_classes_by_scheme = dict(self._pool_classes)

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any) -> Any:
        manager = super().proxy_manager_for(proxy, **proxy_kwargs)
        if not proxy.lower().startswith("socks"):
            manager.pool_classes_by_scheme = dict(self._pool_classes)
        return manager


@contextmanager
def _get(
    url: str,
    *,
    holder: dict[str, Any] | None = None,
    cancel: threading.Event | None = None,
    deadline: float | None = None,
    **kwargs: Any,
) -> Iterator[requests.Response]:
    """One GET through the no-redirect-body session, closed with the response.

    ``holder`` publishes the live socket as soon as TCP connects (before headers arrive),
    then the live response, so the caller can shut the socket down immediately on Cancel
    or deadline (#1213). Kept as a module-level seam so unit tests can replace the
    transport without patching ``requests.get``.
    """
    try:
        session = _NoRedirectBodySession(holder=holder, cancel=cancel, deadline=deadline)
    except TypeError:
        # Unit tests that monkeypatch _NoRedirectBodySession with a zero-arg fake.
        session = _NoRedirectBodySession()
    if holder is not None:
        holder["session"] = session
    try:
        with session.get(url, **kwargs) as response:
            if holder is not None:
                # Publish the abort handle before the response: a cancel that sees the
                # response must also see the socket, or it would close a live read.
                sock = _socket_of(response)
                if sock is not None:
                    holder["sock"] = sock
                holder["response"] = response
            yield response
    finally:
        if holder is not None:
            holder.pop("response", None)
            holder.pop("sock", None)
            holder.pop("session", None)
        session.close()


def _socket_of(response: requests.Response) -> Any:
    """The live socket behind a streaming response, or None before headers arrive."""
    raw = getattr(response, "raw", None)
    sock = getattr(getattr(raw, "_connection", None), "sock", None)
    if sock is None:
        fp = getattr(raw, "_fp", None)
        sock = getattr(getattr(getattr(fp, "fp", None), "raw", None), "_sock", None)
    # HTTPS through a proxy is TLS-in-TLS: urllib3 wraps the real socket in an
    # SSLTransport, which has close() but no shutdown(). Only the socket it wraps can
    # wake the read.
    seen: set[int] = set()
    while sock is not None and not hasattr(sock, "shutdown") and id(sock) not in seen:
        seen.add(id(sock))
        sock = getattr(sock, "socket", None)
    return sock


def _close_quietly(live: Any) -> None:
    with contextlib.suppress(Exception):
        live.close()


def _close_all_quietly(live: list[Any]) -> None:
    for item in live:
        _close_quietly(item)


def _abort(out: dict[str, Any]) -> None:
    """End a blocked read without waiting behind it.

    A socket ``shutdown`` is non-blocking and wakes a read blocked in the body or in a
    later header read immediately. A ``close()`` on the response can wait behind the
    read it is ending (and there is no socket to shut down before the first headers), so
    every close runs in one daemon thread: the caller returns at once, and the request's
    own connect/read timeout bounds the helper.
    """
    sock = out.get("sock")
    if sock is not None:
        with contextlib.suppress(Exception):
            sock.shutdown(socket.SHUT_RDWR)
    live = [item for item in (out.get("response"), out.get("session")) if item is not None]
    if live:
        threading.Thread(
            target=_close_all_quietly, args=(live,), daemon=True, name="geocoding-abort"
        ).start()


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


def _fetch(
    text: str,
    key: str,
    cancel: threading.Event,
    out: dict[str, Any],
    deadline: float | None = None,
) -> None:
    """The request, in a helper thread. Leaves ``body`` or ``error`` in ``out``."""
    try:
        if cancel.is_set():
            return
        with _get(
            _GEOCODE_URL,
            holder=out,
            cancel=cancel,
            deadline=deadline,
            params={"address": text, "key": key},
            timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
            stream=True,
            allow_redirects=False,  # one HTTPS destination: a redirect is never followed
        ) as response:
            # A cancel that fired before _get published the socket is not visible to
            # _abort; check again before the first body read, or a trickling peer could
            # keep this helper alive for one more read timeout.
            if cancel.is_set():
                return
            if response.status_code != 200:
                # Includes every 3xx: its body is never read (see _NoRedirectBodySession).
                raise GeocodingError(
                    f"Google Geocoding answered HTTP {response.status_code}.", "http"
                )
            content = bytearray()
            for chunk in response.iter_content(chunk_size=_CHUNK_BYTES):
                if cancel.is_set():
                    return
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError("geocoding deadline exceeded")
                content.extend(chunk)
                if len(content) > MAX_RESPONSE_BYTES:
                    raise GeocodingError("The geocoding answer was too large.", "too_large")
            out["body"] = bytes(content)
    except GeocodingError as exc:
        out["error"] = exc
    except (requests.RequestException, TimeoutError, OSError):
        # Not the exception text: it can contain the request URL, and so the key.
        out["error"] = GeocodingError("Google Geocoding could not be reached.", "unreachable")
    except Exception:
        out["error"] = GeocodingError("The geocoding answer was not understood.")


def geocode_address(
    address: str,
    *,
    api_key: str,
    enabled: bool,
    cancel: threading.Event | None = None,
) -> GeocodeResult:
    """Look an address up with Google Geocoding.

    Raises :class:`GeocodingDisabledError` before any connection when ``enabled`` is not
    exactly ``True``, the key is empty, or the address is blank or over
    :data:`MAX_ADDRESS_CHARS`. The caller gives up after :data:`DEADLINE_S`; a request
    still waiting for headers can outlive it as a daemon, and a trickling header peer can
    stretch that across repeated reads (known limit, #1213).
    ``cancel`` lets the dialog stop a lookup on Close; once headers arrive the helper
    sees it before the first body read and between chunks, and the socket shutdown ends
    a blocked read.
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
    if cancel is None:
        cancel = threading.Event()
    out: dict[str, Any] = {}
    deadline = time.monotonic() + DEADLINE_S
    helper = threading.Thread(
        target=_fetch, args=(text, api_key.strip(), cancel, out, deadline), daemon=True,
        name="geocoding-request",
    )
    helper.start()
    while helper.is_alive() and not cancel.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        helper.join(min(0.05, remaining))
    if helper.is_alive():
        # End the caller's wait and close the live response/session: a read blocked on
        # headers or on a trickling body then fails instead of outliving the lookup.
        cancel.set()
        _abort(out)
        raise GeocodingError("Google Geocoding could not be reached.", "unreachable")
    if time.monotonic() >= deadline:
        # The helper finished inside the last join, after the deadline: its late answer
        # is dropped instead of being accepted.
        cancel.set()
        raise GeocodingError("Google Geocoding could not be reached.", "unreachable")
    if cancel.is_set():
        # A cancel just as the helper stopped is still a cancelled lookup, not an empty
        # answer; the live-request path above already aborted.
        raise GeocodingError("Google Geocoding could not be reached.", "unreachable")
    error = out.get("error")
    if error is not None:
        raise error
    try:
        payload = json.loads(out.get("body", b""))
    except (ValueError, RecursionError):
        raise GeocodingError("The geocoding answer was not understood.") from None
    return parse_response(payload)
