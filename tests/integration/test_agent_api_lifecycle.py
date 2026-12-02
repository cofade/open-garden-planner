"""Issue #365: ``new_plan`` / ``open_plan`` over the REAL MCP transport.

Why this file exists separately from ``test_agent_api_default_on.py`` (which
covers the same tools at the main-thread-body level): both tools originally
returned ``ExportResult(**result)`` while their providers returned a dict with
no ``format`` key and a ``None`` ``file_path`` against a ``str`` field. So both
raised a pydantic ``ValidationError`` on **every successful call over the
wire** — while all 22 body-level tests passed, because the body never builds
the result model. Only the transport crosses that boundary.

The lesson is general: a tool's declared return model is a contract, and
testing the provider is not the same as testing the tool. These are per-tool
tests, honestly described — they cover the two models #365 added, not every
model in the server. (Enumerating every ``X(**result)`` site in ``server.py``
against its model's required fields found no other live tool in violation, so
the remaining models are covered by the existing transport suites.)
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import SERVER_THREAD_NAME, AgentApiServer
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from tests.agent_api_helpers import start_server
from tests.operation_calls import call_op

_TOKEN = "lifecycle-transport-token-abcdef123456"


def _drive(server: AgentApiServer, body: Any, result: dict[str, Any]) -> None:
    async def run() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client as http_client

        await body((http_client, ClientSession, server.url))

    try:
        asyncio.run(run())
    except Exception as exc:
        result["error"] = exc
    finally:
        result["done"] = True


def _run(server: AgentApiServer, body: Any, qtbot: Any) -> None:
    result: dict[str, Any] = {}
    threading.Thread(
        target=_drive, args=(server, body, result), name="mcp-lifecycle-test-client"
    ).start()
    qtbot.waitUntil(lambda: result.get("done", False), timeout=20000)
    assert result.get("error") is None, result.get("error")


@pytest.fixture()
def app(qtbot: Any, monkeypatch: Any) -> Any:
    """A real GardenPlannerApp with the welcome dialog suppressed.

    Uses the app's OWN ``_agent_host.build_dispatcher()`` rather than a stub, because
    the bug lived in the seam between the real provider and the tool's declared
    return model — a stub would have hidden it a second time.
    """
    get_settings().show_welcome_on_startup = False
    # The agent path does its own dirty check and never calls this GUI
    # confirmation; stub it so a stray call cannot raise a modal in a test.
    monkeypatch.setattr(
        GardenPlannerApp, "_confirm_discard_changes", lambda _self: True, raising=False
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


def _server(win: Any) -> AgentApiServer:
    server, _ = start_server(win._agent_host.build_dispatcher(), write_token=_TOKEN,
        writes_enabled=True)
    return server


def _caller(result: dict[str, Any]) -> Any:
    """A body that makes one authenticated tool call and captures the payload."""

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {_TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(result["tool"], result["args"])
            assert not call.isError, f"{result['tool']} returned an error: {call.content}"
            result["payload"] = call.structuredContent

    return body


def test_new_plan_returns_a_valid_payload_over_the_transport(
    app: Any, qtbot: Any
) -> None:
    """The P0 regression. `new_plan` used to raise ValidationError here on
    every SUCCESSFUL call, because the plan was already replaced before the
    model rejected the result."""
    server = _server(app)
    try:
        result = {"tool": "new_plan", "args": {"width_cm": 900.0, "height_cm": 700.0}}
        _run(server, _caller(result), qtbot)
    finally:
        server.stop()

    payload = result["payload"]
    assert payload["width_cm"] == pytest.approx(900.0)
    assert payload["height_cm"] == pytest.approx(700.0)
    # A new plan has never been saved, so there is no file - and the model must
    # accept that rather than demanding a string.
    assert payload["file_path"] is None
    assert payload["was_dirty"] is False
    assert app.canvas_scene.width_cm == pytest.approx(900.0)


def test_open_plan_returns_a_valid_payload_over_the_transport(
    app: Any, qtbot: Any, tmp_path: Path
) -> None:
    """Same contract for `open_plan`, whose result carries the loaded path."""
    target = tmp_path / "transport.ogp"
    call_op(app, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
    call_op(
        app, "create_object",
        object_type="TREE",
        x=10.0,
        y=10.0,
        width=None,
        height=None,
        radius=None,
        name=None,
        species=None,
    )
    from open_garden_planner.agent_api.exports import save_plan_file

    save_plan_file(
        app.canvas_scene, app._project_manager, app._soil_service, str(target)
    )
    assert target.exists()
    # Saving cleared the dirty flag, so make it dirty AGAIN. This is what makes
    # the `was_dirty` assertion below meaningful rather than trivially False.
    call_op(
        app, "create_object",
        object_type="TREE",
        x=200.0,
        y=200.0,
        width=None,
        height=None,
        radius=None,
        name=None,
        species=None,
    )
    assert app._project_manager.is_dirty is True

    server = _server(app)
    try:
        result = {
            "tool": "open_plan",
            "args": {"file_path": str(target), "force": True},
        }
        _run(server, _caller(result), qtbot)
    finally:
        server.stop()

    payload = result["payload"]
    assert payload["file_path"] == str(target)
    assert payload["width_cm"] == pytest.approx(900.0)
    # Reported from BEFORE the load, which resets the flag — this is the one
    # fact an agent needs when it passed force=true and may have just discarded
    # work. Read after the load it would always be False.
    assert payload["was_dirty"] is True
    assert len(app.canvas_scene.items()) == 1  # back to the saved state


def test_open_plan_reports_a_bundled_example_copy_over_the_transport(
    app: Any, qtbot: Any
) -> None:
    """#865: the copy identity must survive the model, not only the main-thread body."""
    from open_garden_planner.services.example_library import bundled_examples

    entry = bundled_examples()[0]
    call_op(app, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
    server = _server(app)
    try:
        result = {
            "tool": "open_plan",
            "args": {"file_path": str(entry.path), "force": True},
        }
        _run(server, _caller(result), qtbot)
    finally:
        server.stop()

    payload = result["payload"]
    assert payload["file_path"] is None
    assert payload["opened_as_copy"] is True
    assert app._project_manager.current_file is None


def test_lifecycle_tools_refuse_a_dirty_plan_over_the_transport(
    app: Any, qtbot: Any
) -> None:
    """The refusal is reported as a tool error, not a success payload — and the
    document survives it."""
    call_op(
        app, "create_object",
        object_type="TREE",
        x=10.0,
        y=10.0,
        width=None,
        height=None,
        radius=None,
        name=None,
        species=None,
    )
    before = len(app.canvas_scene.items())

    server = _server(app)
    try:
        seen: dict[str, Any] = {}

        async def body(ctx: Any) -> None:
            http_client, ClientSession, url = ctx
            headers = {"Authorization": f"Bearer {_TOKEN}"}
            async with (
                http_client(url, headers=headers) as (r, w, _),
                ClientSession(r, w) as session,
            ):
                await session.initialize()
                call = await session.call_tool("new_plan", {})
                seen["is_error"] = call.isError
                seen["text"] = "".join(
                    getattr(c, "text", "") for c in call.content
                )

        _run(server, body, qtbot)
    finally:
        server.stop()

    assert seen["is_error"] is True
    assert "unsaved changes" in seen["text"]
    assert len(app.canvas_scene.items()) == before
    assert app._project_manager.is_dirty is True


def _alive_server_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == SERVER_THREAD_NAME and t.is_alive()]


class TestServerTeardownLeavesNothingRunning:
    """`stop()` must actually stop the thread.

    This is not hygiene for its own sake. These three tests are the first in the
    suite to run a REAL in-process uvicorn server, and CI segfaulted twice at
    interpreter teardown with this module's `_run` — i.e. `loop.run_until_complete
    (server.serve())` — on the stack, during an unrelated Qt test. A uvicorn loop
    left running keeps its sockets and its main-thread bridge alive, which is a
    crash waiting for a bystander to trigger it.

    `stop()` used to join once, log a warning, and return with the thread still
    alive. That is invisible by construction, so it is pinned here instead.

    Each assertion is about the server THIS test started, never "no such thread
    exists anywhere on the machine". A global check is not a stronger test, it is
    an order-dependent one: it fails whenever any *other* suite leaks, which is
    that suite's bug to own, and it fails this file for it. (The first draft of
    this test did exactly that, and duly failed in the full run while passing
    alone.)
    """

    def test_stop_leaves_no_server_thread_behind(self) -> None:
        srv, _ = start_server(
            stub_dispatcher(), write_token=_TOKEN, writes_enabled=True
        )
        thread = srv._thread
        assert thread is not None and thread.is_alive(), "should run while started"

        srv.stop()

        assert not thread.is_alive(), (
            "stop() returned with the uvicorn thread still running; that is what "
            "segfaulted unrelated Qt tests on CI"
        )

    def test_stop_is_idempotent(self) -> None:
        """It is documented as idempotent and the app calls it from both the
        quit path and the teardown fixtures, so a second call must be a no-op
        rather than an error."""
        srv, _ = start_server(
            stub_dispatcher(), write_token=_TOKEN, writes_enabled=True
        )
        thread = srv._thread
        srv.stop()
        srv.stop()  # must not raise
        assert thread is not None and not thread.is_alive()

    def test_repeated_start_stop_does_not_accumulate_threads(self) -> None:
        """Run it several times: a teardown that leaks only under load is exactly
        the kind that passes a single local run and fails on a busy CI box.

        Counted before and after, so it measures what THIS loop leaked."""
        before = len(_alive_server_threads())
        for _ in range(3):
            srv, _ = start_server(
                stub_dispatcher(), write_token=_TOKEN, writes_enabled=True
            )
            srv.stop()
        assert len(_alive_server_threads()) == before
