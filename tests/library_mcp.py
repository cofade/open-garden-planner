"""A real MCP client against a production-wired app, for the integration tests of #822.

``run(app, body, qtbot)`` serves the app's own provider graph with writes on and a token,
runs ``async def body(session)`` in a client thread against it (the test's main thread
keeps pumping Qt, which every operation needs to hop onto), and fails the test with the
client's exception. ``ok`` is a call that must succeed, ``refused`` one that must be an
error naming ``phrase``.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from tests.agent_api_helpers import start_server

TOKEN = "agent-libraries-token"
Body = Callable[[Any], Awaitable[None]]


def _drive(url: str, body: Body, out: dict[str, Any]) -> None:
    async def run_client() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client as http_client

        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await body(session)

    try:
        asyncio.run(run_client())
    except Exception as exc:
        out["error"] = exc
    finally:
        out["done"] = True


def run(app: Any, body: Body, qtbot: Any) -> None:
    server, _ = start_server(
        app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
    )
    out: dict[str, Any] = {}
    try:
        threading.Thread(target=_drive, args=(server.url, body, out), name="mcp-libraries").start()
        qtbot.waitUntil(lambda: out.get("done", False), timeout=30000)
    finally:
        server.stop()
    assert out.get("error") is None, out.get("error")


async def ok(session: Any, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    result = await session.call_tool(name, args or {})
    assert not result.isError, (name, [getattr(c, "text", c) for c in result.content])
    return dict(result.structuredContent)


async def refused(session: Any, name: str, args: dict[str, Any], phrase: str) -> None:
    result = await session.call_tool(name, args)
    text = " ".join(getattr(c, "text", "") for c in result.content)
    assert result.isError and phrase in text, (name, text)


def depth(app: Any) -> int:
    return int(app.canvas_view.command_manager.undo_depth)
