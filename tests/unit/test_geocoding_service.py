"""Google Geocoding address lookup: opt-in, bounded, never leaks the key (#1041)."""

from __future__ import annotations

import contextlib
import threading
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from open_garden_planner.config.settings import AppSettings
from open_garden_planner.core.i18n import format_lat_lon
from open_garden_planner.services import geocoding_service as svc

KEY = "AIzaSyTESTKEY-not-real"


class _FakeSocket:
    """The socket an abort shuts down; a blocked read waits on ``closed``."""

    def __init__(self) -> None:
        self.closed = threading.Event()

    def shutdown(self, how: int) -> None:
        self.closed.set()


def _with_socket(response: _Response, sock: _FakeSocket) -> _Response:
    response.raw = SimpleNamespace(_connection=SimpleNamespace(sock=sock))
    return response


def _with_proxy_tls(response: _Response, sock: _FakeSocket) -> _Response:
    """A proxy response whose socket pointer is a TLS wrapper without ``shutdown``."""
    response.raw = SimpleNamespace(
        _connection=SimpleNamespace(sock=SimpleNamespace(socket=sock))
    )
    return response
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
        self.raw: Any = None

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

    monkeypatch.setattr(svc, "_get", boom)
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


def test_prepare_address_lookup_is_gui_only_and_hides_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from open_garden_planner.app.settings import get_settings
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.services import google_maps_service
    from open_garden_planner.ui.operations.network import prepare_address_lookup

    settings = get_settings()
    monkeypatch.setattr(settings, "geocoding_enabled", False)
    with pytest.raises(OperationRefused) as off:
        prepare_address_lookup(None, address="Berlin", api_key="KEY")
    assert off.value.code == "turned_off"

    monkeypatch.setattr(settings, "geocoding_enabled", True)
    monkeypatch.setattr(google_maps_service, "resolve_api_key", lambda: "")
    with pytest.raises(OperationRefused) as no_key:
        prepare_address_lookup(None, address="Berlin", api_key="")
    assert no_key.value.code == "no_key"

    result = prepare_address_lookup(None, address=" Berlin ", api_key="KEY")
    request = result["request"]
    assert (request.address, request.api_key) == ("Berlin", "KEY")
    assert "KEY" not in repr(request)

    with pytest.raises(OperationRefused) as blank:
        prepare_address_lookup(None, address="   ", api_key="KEY")
    assert blank.value.code == "blank"

    with pytest.raises(OperationRefused) as too_long:
        prepare_address_lookup(None, address="x" * 201, api_key="KEY")
    assert too_long.value.code == "too_long"


def test_a_good_answer_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    seen: dict[str, Any] = {}

    def fake_get(url: str, **kwargs: Any) -> _Response:
        seen.update(url=url, **kwargs)
        return _Response(json.dumps(OK).encode())

    monkeypatch.setattr(svc, "_get", fake_get)
    hit = svc.geocode_address("  Brandenburg Gate ", api_key=KEY, enabled=True)
    assert (hit.lat, hit.lon) == (52.5163, 13.3777)
    assert hit.formatted_address == "Brandenburg Gate, Berlin"
    assert seen["url"].startswith("https://maps.googleapis.com/")
    assert seen["params"]["address"] == "Brandenburg Gate"
    assert seen["timeout"] == (svc.CONNECT_TIMEOUT_S, svc.READ_TIMEOUT_S)
    assert seen["allow_redirects"] is False


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"status": "ZERO_RESULTS", "results": []}, "no_match"),
        ({"status": "REQUEST_DENIED", "error_message": f"bad key {KEY}"}, "refused"),
        ({"status": f"EVIL {KEY}"}, "refused"),
        ({"status": "OK", "results": [{"geometry": {"location": {"lat": 10**400, "lng": 0}}}]}, "bad_answer"),
        ({"status": "OK", "results": [{"geometry": {"location": {"lat": 0, "lng": -(10**400)}}}]}, "bad_answer"),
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

    monkeypatch.setattr(svc, "_get", fail)
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
    assert KEY not in str(caught.value)
    assert caught.value.__cause__ is None


def test_an_oversized_answer_and_a_non_200_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        svc, "_get", lambda *_a, **_k: _Response(b"x" * (svc.MAX_RESPONSE_BYTES + 1))
    )
    with pytest.raises(svc.GeocodingError) as big:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert big.value.code == "too_large"
    monkeypatch.setattr(svc, "_get", lambda *_a, **_k: _Response(b"{}", status=500))
    with pytest.raises(svc.GeocodingError) as http:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert http.value.code == "http"


def test_a_non_json_answer_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc, "_get", lambda *_a, **_k: _Response(b"<html>"))
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "bad_answer"


def test_format_lat_lon_is_signed_decimal_degrees(qtbot: Any) -> None:
    assert format_lat_lon(52.5, -13.25) == "52.500000, -13.250000"


def test_the_refusal_text_never_carries_the_provider_status() -> None:
    with pytest.raises(svc.GeocodingError) as caught:
        svc.parse_response({"status": f"EVIL_{KEY}"})
    assert KEY not in str(caught.value) and "EVIL" not in str(caught.value)


def test_a_deeply_nested_answer_is_a_bad_answer_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    nested = b"[" * 20_000 + b"]" * 20_000
    monkeypatch.setattr(svc, "_get", lambda *_a, **_k: _Response(nested))
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "bad_answer"


def test_a_huge_integer_coordinate_is_a_bad_answer_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b'{"status":"OK","results":[{"geometry":{"location":{"lat":' + b"9" * 400 + b',"lng":1}}}]}'
    monkeypatch.setattr(svc, "_get", lambda *_a, **_k: _Response(body))
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "bad_answer"


# --- the whole lookup is bounded, from the request start --------------------------------


def _fast_deadline(monkeypatch: pytest.MonkeyPatch, seconds: float = 0.3) -> None:
    monkeypatch.setattr(svc, "DEADLINE_S", seconds)


@pytest.mark.perf
def test_delayed_headers_hit_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    _fast_deadline(monkeypatch)

    def slow_headers(*_a: Any, **_k: Any) -> _Response:
        time.sleep(1.0)  # the server accepts the connection and sends nothing
        return _Response(b"{}")

    monkeypatch.setattr(svc, "_get", slow_headers)
    started = time.monotonic()
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
    assert time.monotonic() - started < 0.9  # not the full header delay


@pytest.mark.perf
def test_a_stalled_body_hits_the_deadline_and_the_socket_ends_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    _fast_deadline(monkeypatch)
    sock = _FakeSocket()
    started_read = threading.Event()

    class _Stalled(_Response):
        def __init__(self) -> None:
            super().__init__(b"")
            _with_proxy_tls(self, sock)

        def iter_content(self, chunk_size: int = 1) -> Any:
            started_read.set()
            sock.closed.wait(10)  # only the caller's shutdown ends this read
            yield b""

    response = _Stalled()

    class _Session:
        def get(self, *_a: Any, **_k: Any) -> _Stalled:
            return response

        def close(self) -> None:
            pass

    monkeypatch.setattr(svc, "_NoRedirectBodySession", _Session)
    started = time.monotonic()
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
    assert time.monotonic() - started < 1.0
    assert started_read.is_set()
    assert sock.closed.is_set()


def test_a_redirect_is_never_followed_and_its_body_never_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class _Redirect(_Response):
        def iter_content(self, chunk_size: int = 1) -> Any:
            raise AssertionError("a redirect's body must not be read")

    def fake_get(url: str, **kwargs: Any) -> _Redirect:
        seen.update(kwargs)
        return _Redirect(b"x" * (svc.MAX_RESPONSE_BYTES * 4), status=302)

    monkeypatch.setattr(svc, "_get", fake_get)
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "http"
    assert seen["allow_redirects"] is False
    assert isinstance(seen["timeout"], tuple)


def test_the_request_line_never_reaches_a_debug_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import json
    import logging

    def noisy(url: str, **kwargs: Any) -> _Response:
        # what urllib3 writes at DEBUG for this request
        logging.getLogger("urllib3.connectionpool").debug(
            '%s://%s "GET /maps/api/geocode/json?address=%s&key=%s HTTP/1.1" 200 None',
            "https", "maps.googleapis.com", kwargs["params"]["address"], kwargs["params"]["key"],
        )
        return _Response(json.dumps(OK).encode())

    monkeypatch.setattr(svc, "_get", noisy)
    with caplog.at_level(logging.DEBUG):
        svc.geocode_address("Secret Street 1", api_key=KEY, enabled=True)
    text = " | ".join(record.getMessage() for record in caplog.records)
    assert KEY not in text and "Secret Street" not in text


def test_an_unrelated_urllib3_debug_record_still_passes(caplog: pytest.LogCaptureFixture) -> None:
    """The filter targets the Geocoding request, not every line that contains key=."""
    import logging

    with caplog.at_level(logging.DEBUG, logger="urllib3.connectionpool"):
        logging.getLogger("urllib3.connectionpool").debug("pool cache key=diagnostic")
    assert "cache key=diagnostic" in caplog.text


def test_a_redirect_body_is_never_read_when_redirects_are_off() -> None:
    class _Redirect:
        @property
        def content(self) -> bytes:
            raise AssertionError("a redirect body must never be read")

    session = svc._NoRedirectBodySession()
    request = requests.Request("GET", svc._GEOCODE_URL).prepare()
    assert list(session.resolve_redirects(_Redirect(), request, yield_requests=True)) == []


def test_a_caller_cancel_closes_a_blocked_read(monkeypatch: pytest.MonkeyPatch) -> None:
    cancel = threading.Event()
    started_read = threading.Event()
    sock = _FakeSocket()

    class _Blocked(_Response):
        def __init__(self) -> None:
            super().__init__(b"")
            _with_proxy_tls(self, sock)

        def iter_content(self, chunk_size: int = 1) -> Any:
            started_read.set()  # headers have arrived and the socket is published
            sock.closed.wait(10)  # only the caller's shutdown ends this read
            yield b""

    response = _Blocked()

    class _Session:
        def get(self, *_a: Any, **_k: Any) -> _Blocked:
            return response

        def close(self) -> None:
            pass

    monkeypatch.setattr(svc, "_NoRedirectBodySession", _Session)
    finished = threading.Event()

    def run() -> None:
        try:
            svc.geocode_address("Berlin", api_key=KEY, enabled=True, cancel=cancel)
        except svc.GeocodingError:
            pass
        finally:
            finished.set()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert started_read.wait(2.0)
    cancel.set()
    assert finished.wait(2.0)
    assert sock.closed.is_set()  # the caller shut the blocked socket down


def test_get_publishes_the_socket_before_the_live_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production _get must publish the socket before the response, not merely by the end."""
    sock = _FakeSocket()

    class _Holder(dict[str, Any]):
        def __setitem__(self, key: str, value: Any) -> None:
            if key == "response":
                assert "sock" in self, "the abort handle must exist when the response appears"
            super().__setitem__(key, value)

    class _Session:
        def get(self, *_a: Any, **_k: Any) -> _Response:
            return _with_socket(_Response(b""), sock)

        def close(self) -> None:
            pass

    monkeypatch.setattr(svc, "_NoRedirectBodySession", _Session)
    holder = _Holder()
    with svc._get("https://example.invalid", holder=holder) as response:
        assert holder["response"] is response
        assert holder["sock"] is sock
    assert "response" not in holder and "sock" not in holder


def test_socket_of_unwraps_the_proxy_tls_transport() -> None:
    """TLS-in-TLS has no shutdown(); the real socket it wraps does."""
    sock = _FakeSocket()
    response = _Response(b"")
    response.raw = SimpleNamespace(
        _connection=SimpleNamespace(sock=SimpleNamespace(socket=sock))
    )
    assert svc._socket_of(response) is sock


def test_abort_closes_the_response_and_session_off_the_caller_thread() -> None:
    sock = _FakeSocket()
    caller = threading.get_ident()
    seen: list[threading.Thread] = []
    done = threading.Event()

    class _Resp:
        def close(self) -> None:
            seen.append(threading.current_thread())

    class _Session:
        def close(self) -> None:
            seen.append(threading.current_thread())
            done.set()

    svc._abort({"sock": sock, "response": _Resp(), "session": _Session()})
    assert sock.closed.is_set()
    assert done.wait(2.0)
    assert len(seen) == 2
    assert all(thread.daemon for thread in seen)
    assert seen[0] is seen[1]  # both closes share the one cleanup thread
    assert all(thread.ident != caller for thread in seen)


def test_abort_before_the_headers_closes_the_session_in_a_daemon() -> None:
    caller = threading.get_ident()
    seen: list[threading.Thread] = []
    done = threading.Event()

    class _Session:
        def close(self) -> None:
            seen.append(threading.current_thread())
            done.set()

    svc._abort({"session": _Session()})
    assert done.wait(2.0)
    assert len(seen) == 1
    assert seen[0].daemon
    assert seen[0].ident != caller


def test_fetch_checks_cancel_after_the_headers_before_the_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    cancel = threading.Event()
    body_reads: list[int] = []

    class _NoRead(_Response):
        def iter_content(self, chunk_size: int = 1) -> Any:
            body_reads.append(1)
            raise AssertionError("the body must not be read after a cancel")

    @contextmanager
    def fake_get(*_a: Any, **_k: Any) -> Any:
        cancel.set()  # headers arrived, but the cancel missed the socket publication
        yield _with_socket(_NoRead(b""), _FakeSocket())

    monkeypatch.setattr(svc, "_get", fake_get)
    out: dict[str, Any] = {}
    svc._fetch("Berlin", KEY, cancel, out)
    assert body_reads == []
    assert "error" not in out and "body" not in out


def test_fetch_stops_before_a_connection_when_cancel_was_already_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancel = threading.Event()
    cancel.set()

    def no_request(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a cancelled lookup must not open a connection")

    monkeypatch.setattr(svc, "_get", no_request)
    out: dict[str, Any] = {}
    svc._fetch("Berlin", KEY, cancel, out)
    assert out == {}


def _inline_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the request target synchronously, so the caller always sees it stopped."""

    class _Inline:
        def __init__(self, *, target: Any, args: Any, daemon: bool, name: str) -> None:
            self.target = target
            self.args = args

        def start(self) -> None:
            self.target(*self.args)

        def is_alive(self) -> bool:
            return False

        def join(self, timeout: float | None = None) -> None:
            pass

    monkeypatch.setattr(
        svc, "threading", SimpleNamespace(Thread=_Inline, Event=threading.Event)
    )


def test_a_cancelled_lookup_reports_unreachable_not_bad_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A helper that stopped before the caller checks is still a cancelled lookup."""
    cancel = threading.Event()
    cancel.set()

    def fetch(_text: str, _key: str, _cancel: Any, out: dict[str, Any], *_rest: Any) -> None:
        out["body"] = b"{}"  # a body with no status must not become the reported reason

    _inline_thread(monkeypatch)
    monkeypatch.setattr(svc, "_fetch", fetch)
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True, cancel=cancel)
    assert caught.value.code == "unreachable"


def test_a_result_finished_after_the_deadline_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A helper that stops inside the final sub-50 ms join, after the deadline, is still late (#1213)."""
    join_timeouts: list[float | None] = []
    clock_values = iter([100.0, 109.98, 110.01])  # deadline = 110.0; remaining = 0.02 (< 0.05)
    current_time = [100.0]

    def fake_monotonic() -> float:
        with contextlib.suppress(StopIteration):
            current_time[0] = next(clock_values)
        return current_time[0]

    class _LateHelper:
        def __init__(self, *, target: Any, args: Any, daemon: bool, name: str) -> None:
            self._args = args
            self._alive = False

        def start(self) -> None:
            self._alive = True

        def is_alive(self) -> bool:
            return self._alive

        def join(self, timeout: float | None = None) -> None:
            join_timeouts.append(timeout)
            # Helper finishes during join, right as the clock crosses the deadline.
            self._args[3]["body"] = b'{"status": "ZERO_RESULTS", "results": []}'
            self._alive = False

    monkeypatch.setattr(
        svc, "threading", SimpleNamespace(Thread=_LateHelper, Event=threading.Event)
    )
    monkeypatch.setattr(svc, "time", SimpleNamespace(monotonic=fake_monotonic))
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "unreachable"
    assert len(join_timeouts) == 1
    assert join_timeouts[0] == pytest.approx(0.02, abs=1e-6)


def test_a_302_is_refused_through_the_production_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The redirect body stays unread through Session.send, not just the helper."""
    from requests.adapters import BaseAdapter

    body_reads: list[int] = []

    class _BoomRaw:
        def read(self, *_a: Any, **_k: Any) -> bytes:
            body_reads.append(1)
            raise AssertionError("a redirect body must not be read")

        def close(self) -> None:
            pass

    class _Adapter(BaseAdapter):
        calls = 0

        def send(self, request: Any, **_k: Any) -> requests.Response:
            type(self).calls += 1
            response = requests.Response()
            response.status_code = 302
            response.headers["Location"] = "https://example.invalid/next"
            response.request = request
            response.url = request.url
            response.raw = _BoomRaw()
            return response

        def close(self) -> None:
            pass

    class _Session(svc._NoRedirectBodySession):
        def __init__(self) -> None:
            super().__init__()
            self.mount("https://", _Adapter())

    monkeypatch.setattr(svc, "_NoRedirectBodySession", _Session)
    with pytest.raises(svc.GeocodingError) as caught:
        svc.geocode_address("Berlin", api_key=KEY, enabled=True)
    assert caught.value.code == "http"
    assert _Adapter.calls == 1
    assert body_reads == []


# --- #1213: loopback partial-header and trickling-body total-deadline / cancel tests ---


def _start_loopback_server(
    handler: Any,
) -> tuple[str, threading.Event, threading.Thread]:
    """Start a minimal loopback TCP server on an ephemeral port."""
    import socket as stdlib_socket

    srv = stdlib_socket.socket(stdlib_socket.AF_INET, stdlib_socket.SOCK_STREAM)
    srv.setsockopt(stdlib_socket.SOL_SOCKET, stdlib_socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    srv.settimeout(0.1)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def serve() -> None:
        try:
            while not stop.is_set():
                try:
                    conn, _ = srv.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                threading.Thread(
                    target=handler, args=(conn, stop), daemon=True
                ).start()
        finally:
            srv.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{port}/maps/api/geocode/json", stop, thread


def _capture_helper_thread(monkeypatch: pytest.MonkeyPatch) -> list[threading.Thread]:
    """Record every geocoding-request helper thread spawned by geocode_address."""
    real_thread = threading.Thread
    created: list[threading.Thread] = []

    def tracking_thread(*args: Any, **kwargs: Any) -> threading.Thread:
        t = real_thread(*args, **kwargs)
        if kwargs.get("name") == "geocoding-request":
            created.append(t)
        return t

    monkeypatch.setattr(svc.threading, "Thread", tracking_thread)
    return created


@pytest.mark.perf
@pytest.mark.parametrize("mode", ["deadline", "cancel"])
def test_loopback_partial_headers_exits_caller_and_helper(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """#1213: partial/trickling headers must stop BOTH caller and helper on deadline/cancel."""
    import time

    connected = threading.Event()

    def partial_header_handler(conn: Any, stop: threading.Event) -> None:
        try:
            conn.settimeout(1.0)
            try:
                conn.recv(4096)
            except OSError:
                return
            conn.sendall(b"HTTP/1.1 200 OK\r\n")
            connected.set()
            # Trickle header lines well past the deadline if not shut down
            i = 0
            while not stop.is_set() and i < 60:
                try:
                    conn.sendall(f"X-Slow-{i}: value\r\n".encode())
                except OSError:
                    break
                i += 1
                stop.wait(0.05)
        finally:
            conn.close()

    url, stop, srv_thread = _start_loopback_server(partial_header_handler)
    helpers = _capture_helper_thread(monkeypatch)
    monkeypatch.setattr(svc, "_GEOCODE_URL", url)
    monkeypatch.setattr(svc, "READ_TIMEOUT_S", 5.0)
    monkeypatch.setattr(svc, "CONNECT_TIMEOUT_S", 5.0)
    monkeypatch.setattr(svc, "DEADLINE_S", 0.35 if mode == "deadline" else 5.0)

    cancel = threading.Event()
    if mode == "cancel":
        def trigger_cancel() -> None:
            connected.wait(2.0)
            time.sleep(0.05)
            cancel.set()

        threading.Thread(target=trigger_cancel, daemon=True).start()

    try:
        started = time.monotonic()
        with pytest.raises(svc.GeocodingError) as caught:
            svc.geocode_address("Berlin", api_key=KEY, enabled=True, cancel=cancel)
        elapsed = time.monotonic() - started
        assert caught.value.code == "unreachable"
        assert elapsed < 1.5
        assert len(helpers) == 1
        helpers[0].join(timeout=1.5)
        assert not helpers[0].is_alive(), "helper thread outlived partial-header abort"
    finally:
        stop.set()
        srv_thread.join(timeout=1.0)


@pytest.mark.perf
@pytest.mark.parametrize("mode", ["deadline", "cancel"])
def test_loopback_trickling_body_exits_caller_and_helper(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """#1213: a trickling response body must stop BOTH caller and helper on deadline/cancel."""
    import time

    body_started = threading.Event()

    def trickling_body_handler(conn: Any, stop: threading.Event) -> None:
        try:
            conn.settimeout(1.0)
            try:
                conn.recv(4096)
            except OSError:
                return
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Content-Length: 4096\r\n\r\n{\"status\":"
            )
            body_started.set()
            i = 0
            while not stop.is_set() and i < 60:
                try:
                    conn.sendall(b" ")
                except OSError:
                    break
                i += 1
                stop.wait(0.05)
        finally:
            conn.close()

    url, stop, srv_thread = _start_loopback_server(trickling_body_handler)
    helpers = _capture_helper_thread(monkeypatch)
    monkeypatch.setattr(svc, "_GEOCODE_URL", url)
    monkeypatch.setattr(svc, "READ_TIMEOUT_S", 5.0)
    monkeypatch.setattr(svc, "CONNECT_TIMEOUT_S", 5.0)
    monkeypatch.setattr(svc, "DEADLINE_S", 0.35 if mode == "deadline" else 5.0)

    cancel = threading.Event()
    if mode == "cancel":
        def trigger_cancel() -> None:
            body_started.wait(2.0)
            time.sleep(0.05)
            cancel.set()

        threading.Thread(target=trigger_cancel, daemon=True).start()

    try:
        started = time.monotonic()
        with pytest.raises(svc.GeocodingError) as caught:
            svc.geocode_address("Berlin", api_key=KEY, enabled=True, cancel=cancel)
        elapsed = time.monotonic() - started
        assert caught.value.code == "unreachable"
        assert elapsed < 1.5
        assert len(helpers) == 1
        helpers[0].join(timeout=1.5)
        assert not helpers[0].is_alive(), "helper thread outlived trickling-body abort"
    finally:
        stop.set()
        srv_thread.join(timeout=1.0)


