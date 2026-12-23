"""Embedded MCP server for the Agent API (US-D1.1–D1.6, US-D2.0–D2.6, #812).

Runs an MCP streamable-HTTP server inside the running GUI on a background daemon
thread, bound to loopback only. This module owns what is about the server rather
than about any one tool: ``build_server()`` (the ``FastMCP`` object, its
instructions and its Host/Origin allow-lists), the write-token gate
(``_presented_token``, ``_bearer_token_middleware``, ``_require_write_auth``,
``WriteAuthError``), and the lifecycle (``AgentApiServer``, its timeouts, its
logger and every socket it opens).

The tools, resources and prompts themselves live one module per domain under
``agent_api/tools/`` and are registered through the
:class:`~open_garden_planner.agent_api.registry.Registrar` (#812, ADR-084). Read
tools are open (loopback trust, ADR-033); a write tool exists only when writes are
allowed AND a token is configured, and every call checks the token (ADR-036). The
file-producing tools (``save_plan``, ``export_pdf``, ``export_dxf``,
``export_csv``, US-D1.4) write a file through the same services as the GUI's
File menu; since #812 they are write tools too, because they can overwrite a file
at a path the caller chooses (ADR-084). The resources (``garden://...``, US-D1.5)
and the read-analysis prompts are registered from ``tools/resources.py`` and
``tools/prompts.py``.

``uvicorn`` is imported inside a function; what keeps importing the
``agent_api`` package cheap is ``agent_api/__init__.py``'s lazy ``__getattr__``,
which defers importing *this* module (and with it the tool modules and the SDK)
until the server is built. A tool's parameter and return types must be real
module-level names of the module that defines the tool: every registration calls
``inspect.signature(func, eval_str=True)`` inside the SDK's ``func_metadata``,
which resolves each stringified annotation via the function's own
``__globals__`` (empirically confirmed: a name imported only inside a function
raises ``NameError`` at server-build time).
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import secrets
import socket
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ContentBlock
from mcp.types import Tool as MCPTool
from pydantic import ValidationError

from open_garden_planner.agent_api.providers import OperationDispatcher
from open_garden_planner.agent_api.registry import TOOLSETS, Registrar, Registration
from open_garden_planner.agent_api.tools import constraints as constraints_tools
from open_garden_planner.agent_api.tools import editing as editing_tools
from open_garden_planner.agent_api.tools import files as files_tools
from open_garden_planner.agent_api.tools import garden as garden_tools
from open_garden_planner.agent_api.tools import geometry as geometry_tools
from open_garden_planner.agent_api.tools import guilds as guilds_tools
from open_garden_planner.agent_api.tools import history as history_tools
from open_garden_planner.agent_api.tools import layers as layers_tools
from open_garden_planner.agent_api.tools import libraries as libraries_tools
from open_garden_planner.agent_api.tools import network as network_tools
from open_garden_planner.agent_api.tools import objects as objects_tools
from open_garden_planner.agent_api.tools import plan as plan_tools
from open_garden_planner.agent_api.tools import plan_data as plan_data_tools
from open_garden_planner.agent_api.tools import plan_setup as plan_setup_tools
from open_garden_planner.agent_api.tools import prompts as prompts_tools
from open_garden_planner.agent_api.tools import properties as properties_tools
from open_garden_planner.agent_api.tools import render as render_tools
from open_garden_planner.agent_api.tools import resources as resources_tools
from open_garden_planner.agent_api.tools import selection as selection_tools
from open_garden_planner.agent_api.tools import settings as settings_tools
from open_garden_planner.agent_api.tools import sun_clock as sun_clock_tools
from open_garden_planner.agent_api.tools import view3d as view3d_tools
from open_garden_planner.agent_api.tools import view_state as view_state_tools

if TYPE_CHECKING:
    import uvicorn

logger = logging.getLogger(__name__)

# --- Write-tool bearer-token gate (US-D2.0) --------------------------------
#
# Reads stay open (loopback trust, ADR-033) so D1 clients onboarded without a
# token keep working; only the ``write_token`` tools (plan writes, undo/redo, and
# since #812 saving and exporting) require it. So the gate is PER TOOL.
#
# ``_bearer_token_middleware`` (applied to the ASGI app in ``_start_locked``)
# reads the token off every HTTP request (from the ``Authorization: Bearer``
# header or a ``?token=`` URL query param) and stashes it in this ContextVar.
# The registrar (``agent_api/registry.py``) then runs ``_require_write_auth``
# first in every write tool's call — in the SAME request task as the
# middleware, so it sees that request's token — BEFORE the handler body and any
# thread offload. Verified end-to-end against mcp 1.28.1 with
# ``stateless_http=True``.
_presented_token: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agent_api_presented_token", default=None
)

# The toolsets a request asked for with ``?toolsets=core,garden`` (#812), set by the
# same middleware, read by ``AgentMCP.list_tools``. ``None``: no such parameter, so
# every tool is listed. A visibility filter only, never an access check.
_requested_toolsets: contextvars.ContextVar[frozenset[str] | None] = contextvars.ContextVar(
    "agent_api_requested_toolsets", default=None
)


class WriteAuthError(Exception):
    """Raised when a write tool is called without a valid bearer token.

    Surfaces to the MCP client as a failed tool call (the SDK renders a raised
    exception as an error result), telling the agent the token is missing/wrong
    without leaking the expected value.
    """


def _require_write_auth(expected_token: str | None) -> None:
    """Reject the current write-tool call unless the request bore the token.

    ``expected_token`` is the server's configured token; ``None`` means writes
    are not configured at all (defensive — the write tools aren't even
    registered in that case). Comparison is constant-time. ``secrets.
    compare_digest`` raises ``TypeError`` on non-ASCII ``str`` input — our own
    tokens are always ASCII (``secrets.token_urlsafe``), but a malformed or
    hostile token (from either the ``Authorization`` header or the ``?token=``
    query param) is untrusted input and must fail closed (a rejection), not
    propagate an unhandled exception; the ``isascii()`` guard short-circuits
    before ever calling it with unsupported input.
    """
    presented = _presented_token.get()
    valid = (
        bool(expected_token)
        and presented is not None
        and presented.isascii()
        and expected_token.isascii()
        and secrets.compare_digest(presented, expected_token)
    )
    if not valid:
        raise WriteAuthError(
            "This tool requires the Agent API write token, but this request "
            "didn't send a valid one. The reliable way to supply it is in the "
            "server URL as a query parameter — 'http://127.0.0.1:<port>/mcp"
            "?token=<token>' — which every MCP client transmits on every "
            "request. Open Garden Planner's 'Connect AI Assistant' dialog (Help "
            "menu) sets this up for you; after (re)registering, reconnect or "
            "restart the client so it picks up the new URL. (An 'Authorization: "
            "Bearer <token>' header also works for clients that reliably send "
            "it, but some — notably Claude Code on streamable-HTTP — store the "
            "header yet omit it on tool-call requests, so prefer the URL token.)"
        )


def _bearer_token_middleware(app: Any) -> Any:
    """Wrap an ASGI ``app`` so each request's presented token lands in the ContextVar.

    Pure ASGI (no Starlette ``BaseHTTPMiddleware``) so it adds no per-request
    task hop and can't interfere with the streamable-HTTP body streaming. Only
    HTTP scopes carry a token; anything else passes straight through.

    A client may present the token two ways, checked in this order:

    1. ``Authorization: Bearer <token>`` header — the conventional route.
    2. A ``?token=<token>`` URL query parameter — the fallback, because some
       MCP clients (notably Claude Code on streamable-HTTP, anthropics/
       claude-code#50464 / #28293) store a configured header but omit it on
       tool-call POSTs, while the configured URL (query string included) is
       always transmitted since it's the request target. Delivering the secret
       in the URL preserves the same threat model (a caller without the token
       still can't write) without depending on header transmission.

    The **URL query token wins** when both are present: it is the reliable
    primary channel (some clients drop configured headers on tool calls), so a
    stale legacy ``Authorization`` header left in a config can't shadow a fresh
    URL token. Validation (constant-time compare, ASCII guard) happens later in
    ``_require_write_auth``.

    A query token is **stripped from ``scope["query_string"]`` immediately**
    (whether or not a header is also present) so no downstream ASGI handler or
    access log can observe the secret (defense-in-depth; the MCP app routes on
    the path, not the query, so nothing after us needs the ``token`` param).

    The same middleware reads ``?toolsets=core,garden`` (#812): the comma-separated
    names (several ``toolsets`` parameters are joined) land in
    ``_requested_toolsets`` for ``AgentMCP.list_tools``, and the parameter is
    stripped from the query string exactly like ``token``. It only narrows what
    the tool list shows; it is not part of the write gate.
    """

    async def wrapped(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            header_token: str | None = None
            for key, value in scope.get("headers") or []:
                if key == b"authorization":
                    raw = value.decode("latin-1")
                    if raw[:7].lower() == "bearer ":
                        header_token = raw[7:].strip()
                    break
            query_token: str | None = None
            toolsets: frozenset[str] | None = None
            qs = scope.get("query_string") or b""
            if qs:
                params = urllib.parse.parse_qsl(qs.decode("latin-1"))
                for key, value in params:
                    if key == "token":
                        query_token = value
                        break
                for key, value in params:
                    if key == "toolsets":
                        names = {name.strip() for name in value.split(",") if name.strip()}
                        toolsets = (toolsets or frozenset()) | names
                if query_token is not None or toolsets is not None:
                    scope["query_string"] = urllib.parse.urlencode(
                        [(k, v) for k, v in params if k not in ("token", "toolsets")]
                    ).encode("latin-1")
            _presented_token.set(query_token if query_token is not None else header_token)
            _requested_toolsets.set(toolsets)
        await app(scope, receive, send)

    return wrapped

# Max time start() blocks the caller waiting for uvicorn to report "listening".
_READY_TIMEOUT_S = 5.0
# Max time stop() waits to join the server thread. Callers should abort the
# MainThreadBridge first (see app wiring) so an in-flight tool handler cannot
# stall this join on a main-thread hop that will never be serviced during close.
_STOP_TIMEOUT_S = 5.0
# How long stop() lets uvicorn shut down GRACEFULLY (should_exit only: lifespan
# shutdown, connection drain) before escalating to cancelling the loop's tasks.
# A healthy stop with no client measures ~0.2 s; only a client holding an SSE
# stream open (issue #373) ever outlasts this. Escalating instead of always
# forcing keeps the common path free of the CancelledError tracebacks that
# cancelling uvicorn's lifespan task logs at ERROR.
_GRACEFUL_STOP_S = 1.0
# Grace period AFTER the main join expires. `should_exit` asks uvicorn to finish
# gracefully; it then still has to unwind the ASGI stack and close its loop, and
# on a loaded machine that can take longer than the join allows. Without this,
# stop() returned with the thread STILL RUNNING and merely logged a warning —
# and a uvicorn loop left running keeps its sockets and its Qt main-thread bridge
# alive, which is how an unrelated Qt test segfaulted at interpreter teardown on
# CI (the crash stack named this module's `_run`). Bounded, and only reached when
# the first join already expired.
_STOP_GRACE_S = 5.0
# The thread name, so a leak is identifiable in a thread dump and assertable.
SERVER_THREAD_NAME = "agent-api-mcp"


class PortInUseError(RuntimeError):
    """Raised when the configured Agent API port is already bound."""

    def __init__(self, port: int) -> None:
        super().__init__(f"Port {port} is already in use")
        self.port = port


def _format_error_loc(loc: Sequence[Any]) -> str:
    """Format a Pydantic error location tuple as a dotted/indexed argument path."""
    if not loc:
        return "arguments"
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            if parts:
                parts[-1] = f"{parts[-1]}[{item}]"
            else:
                parts.append(f"[{item}]")
        else:
            parts.append(str(item))
    return ".".join(parts)


def _short_input_repr(value: Any, *, max_len: int = 60) -> str:
    text = repr(value)
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


_UNION_BRANCH_TAGS = frozenset({"bool", "dict", "float", "int", "list", "none", "str"})


def _strip_union_branch_tag(loc: Sequence[str | int]) -> tuple[str | int, ...]:
    """Drop Pydantic's trailing union-branch tag (e.g. ``('height_cm', 'float')`` -> ``('height_cm',)``)."""
    if len(loc) >= 2 and isinstance(loc[-1], str):
        tail = loc[-1]
        if tail in _UNION_BRANCH_TAGS or "[" in tail or tail.startswith("function-"):
            return tuple(loc[:-1])
    return tuple(loc)


def _is_argument_validation(exc: ValidationError) -> bool:
    """Whether ``exc`` validated the tool's arguments, not its own result (#1146 review).

    FastMCP names the generated argument model ``{tool name}Arguments``; an output
    model keeps its own class name. A malformed tool RESULT is a server bug and must
    not be reported to the agent as a bad argument.
    """
    title = getattr(exc, "title", None)
    return bool(title) and str(title).endswith("Arguments")


def format_validation_error(exc: ValidationError) -> str:
    """Turn a Pydantic schema ValidationError into one clean sentence per bad argument (#1146)."""
    grouped: dict[str, dict[str, Any]] = {}
    for err in exc.errors(include_url=False):
        field = _format_error_loc(_strip_union_branch_tag(err.get("loc") or ()))
        err_type = str(err.get("type") or "")
        msg = str(err.get("msg") or "Invalid value").strip().rstrip(".")
        entry = grouped.get(field)
        if entry is None:
            grouped[field] = {
                "type": err_type,
                "input": err.get("input"),
                "msgs": [msg],
            }
        elif msg not in entry["msgs"]:
            entry["msgs"].append(msg)

    sentences: list[str] = []
    for field, entry in grouped.items():
        err_type = entry["type"]
        if err_type == "missing":
            sentences.append(f"Missing required argument '{field}'.")
        elif err_type == "extra_forbidden":
            sentences.append(f"Unexpected argument '{field}': extra arguments are not allowed.")
        else:
            given = _short_input_repr(entry["input"])
            reason = " or ".join(entry["msgs"])
            sentences.append(f"Invalid argument '{field}': got {given}; {reason}.")
    return " ".join(sentences) if sentences else "Invalid tool arguments."


class AgentMCP(FastMCP):
    """The Agent API's ``FastMCP`` server: it keeps its registrations and filters the
    tool list by toolset (#812).

    ``registrations`` is the registrar's record (``agent_api/registry.py``): every
    tool, resource and prompt ``build_server()`` declared, in order, each tool with
    its effect, gate and toolset. Tests and the parity gates of epic #810 read it.
    """

    registrations: tuple[Registration, ...] = ()

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> Sequence[ContentBlock] | dict[str, Any]:
        """Translate Pydantic schema validation dumps into concise one-sentence refusals (#1146)."""
        try:
            return await super().call_tool(name, arguments)
        except ValidationError as exc:
            if _is_argument_validation(exc):
                raise ToolError(format_validation_error(exc)) from None
            raise
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(cause, ValidationError) and _is_argument_validation(cause):
                raise ToolError(format_validation_error(cause)) from None
            raise

    async def list_tools(self) -> list[MCPTool]:
        """The tools of the toolsets this request asked for, or every tool.

        A client asks with ``?toolsets=core,garden`` in its connect URL (read by
        ``_bearer_token_middleware``). No parameter lists every tool; unknown names
        are ignored; when no name is known, every tool is listed rather than none.

        **A visibility filter only, not a permission system** (ADR-084): a tool that
        is not listed can still be called by name, and the write-token check is the
        same with or without the parameter. The SDK looks a called tool up in what
        this listing returned, so a call to an unlisted tool skips the SDK's own
        JSON-schema checks of the arguments and of the result (it logs a warning
        that the tool is not listed); the tool's own argument validation still
        refuses a malformed call.
        """
        tools = await super().list_tools()
        requested = _requested_toolsets.get()
        known = (requested or frozenset()) & TOOLSETS
        if not known:
            return tools
        toolset_of = {x.name: x.toolset for x in self.registrations if x.kind == "tool"}
        return [tool for tool in tools if toolset_of.get(tool.name) in known]


def build_server(
    providers: OperationDispatcher,
    *,
    stateless_http: bool = True,
    write_token: str | None = None,
    writes_enabled: bool = False,
    write_auth: Callable[[], None] | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> AgentMCP:
    """Create a configured ``FastMCP`` instance with every tool, resource and prompt.

    Decoupled from the GUI: the only dependency is ``providers``, the
    :class:`OperationDispatcher` every tool calls by operation name (in the app it
    hops to the Qt main thread once via ``MainThreadBridge``, ``AgentHost.dispatch``).

    Every Qt-touching tool is ``async def`` and offloads its provider via
    ``anyio.to_thread.run_sync`` — see the :class:`MainThreadBridge` house rule:
    the SDK runs *sync* handlers inline on the event loop, so a sync handler that
    blocks on a main-thread hop would stall the uvicorn loop.

    Coordinates throughout are the plan's native scene frame: centimetres, CAD
    **Y-up** (ADR-002) — origin at the south-west (bottom-left) corner, +x is
    east/right and **+y is north/up** (a larger y is further north / higher on
    the canvas). Read-only ``raw=True`` switches a tool from the curated agent
    schema to the underlying ``.ogp`` serialiser dict(s).

    Args:
        writes_enabled: When true AND ``write_token`` is set, every tool declared
            ``gate="write_token"`` is registered: the plan writes (objects,
            geometry, layers, garden data), ``set_active_layer``, the global
            history tools ``undo``/``redo``, ``new_plan``/``open_plan``, and since
            #812 the file tools ``save_plan``/``export_pdf``/``export_dxf``/
            ``export_csv``. When either is missing those tools are omitted
            entirely: they do not appear in the agent's tool list. This gating
            (plus the per-call token check the registrar adds) is the D2 write
            gate ADR-033 requires. The hand-written list of them is
            ``WRITE_TOOL_NAMES`` in ``tests/unit/test_agent_api_auth.py``.
        write_token: The bearer token every ``write_token`` tool call must
            present (see ``_require_write_auth``). Read tools never require it.
        write_auth: When given (with ``writes_enabled=True``), write tools are
            registered without needing ``write_token`` and every write call
            invokes this callback instead of the bearer-token check (the in-app
            assistant's write switch). Raises :class:`WriteAuthError` to refuse.
            When ``None`` (default), the bearer-token gate applies.
        host: The loopback address the server binds. Used to build the
            Host/Origin allow-lists below (#396).
        port: The port the server binds. Same purpose.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    writes_active = bool(writes_enabled and (write_auth is not None or write_token))
    if not writes_active:
        write_note = ""
    elif write_auth is None:
        write_note = (
            " scene-mutating tools (including move_object/delete_object and "
            "undo/redo) edit the live plan (the history is the same global LIFO "
            "stack used by the GUI) and require the write token, delivered in the "
            "server URL as '?token=<token>' "
            "(the 'Connect AI Assistant' dialog sets this up for a client). "
            "save_plan/export_pdf/export_dxf/export_csv write a file to disk (the "
            "project's own .ogp, or a PDF/DXF/CSV deliverable) without otherwise "
            "modifying the plan; they need the write token as well, because they can "
            "overwrite a file at the path given."
        )
    else:
        write_note = (
            " scene-mutating tools (including move_object/delete_object and "
            "undo/redo) edit the live plan (the history is the same global LIFO "
            "stack used by the GUI), and save_plan/export_pdf/export_dxf/export_csv "
            "write a file to disk; write access is controlled by the in-app "
            "assistant write switch."
        )
    # Host/Origin validation (DNS-rebinding protection, #396).
    #
    # The Agent API is loopback-only and reads are unauthenticated by design
    # (ADR-033 loopback trust), so the ONLY thing stopping a web page from
    # reaching it via DNS rebinding is that a browser sends the page's Host and
    # Origin. The SDK auto-enables this for loopback hosts from mcp 1.23.0, and
    # the declared floor (>=1.12) admitted SDKs that leave it OFF — measured: on
    # mcp 1.22.0 a crafted `Host: evil.example` initialize returned HTTP 200
    # with a full result, where 1.30.0 answers 421. That made the protection a
    # property of whichever wheel resolved at build time rather than of the
    # product, so it is now configured explicitly here and asserted by
    # tests/integration/test_agent_api_dns_rebinding.py.
    #
    # The allow-lists name the exact loopback origins this server can be reached at:
    # the bind address, 127.0.0.1 and localhost on the bound port (a browser client
    # and the "Connect AI Assistant" dialog both use the loopback URL), plus the
    # IPv6 loopback literal the SDK matches as a string. Deliberately NO ``:*``
    # port wildcard: the port is fixed for the life of the server, so a wildcard
    # would only widen the barrier to any port on loopback, which is the breadth
    # the SDK's own default has and the reason this is configured here at all.
    # ``dict.fromkeys`` de-duplicates because ``host`` defaults to 127.0.0.1.
    loopback_hosts = dict.fromkeys(
        [f"{host}:{port}", f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"]
    )
    loopback_origins = dict.fromkeys(
        [
            f"http://{host}:{port}",
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        ]
    )
    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(loopback_hosts),
        allowed_origins=list(loopback_origins),
    )
    mcp = AgentMCP(
        "Open Garden Planner",
        transport_security=transport_security,
        instructions=(
            "Read and reason about the garden plan currently open in Open Garden "
            "Planner. Objects are addressed by a stable UUID (item_id) and "
            "located in centimetres on the canvas. Use list_objects/get_object to "
            "inspect structure, get_geometry for stable low-level vertices, curves, "
            "extents and constraints, the spatial tools to locate and measure, and "
            "get_diagnostics for the plan's current warnings. All lengths are in "
            "centimetres and all areas "
            "in square centimetres, whatever unit system the user has chosen for display." + write_note
        ),
        stateless_http=stateless_http,
        log_level="WARNING",
    )
    # Every tool, resource and prompt is defined in a module under agent_api/tools/
    # and registered through this registrar, in this fixed order. A write_token
    # tool is registered only while writes are active, and its every call runs
    # _require_write_auth first, in the request's own task (ADR-036).
    check_write_auth: Callable[[], None] = (
        write_auth
        if write_auth is not None
        else (lambda: _require_write_auth(write_token))
    )
    r = Registrar(
        mcp,
        writes_active=writes_active,
        check_write_auth=check_write_auth,
    )
    plan_tools.register(r, providers)
    objects_tools.register(r, providers)
    selection_tools.register(r, providers)
    geometry_tools.register(r, providers)
    constraints_tools.register(r, providers)
    properties_tools.register(r, providers)
    layers_tools.register(r, providers)
    history_tools.register(r, providers)
    garden_tools.register(r, providers)
    plan_data_tools.register(r, providers)
    libraries_tools.register(r, providers)
    guilds_tools.register(r, providers)
    files_tools.register(r, providers)
    render_tools.register(r, providers)
    editing_tools.register(r, providers)
    plan_setup_tools.register(r, providers)
    network_tools.register(r, providers)
    settings_tools.register(r, providers)
    view_state_tools.register(r, providers)
    sun_clock_tools.register(r, providers)
    view3d_tools.register(r, providers)
    resources_tools.register(r, providers)
    prompts_tools.register(r, providers)
    mcp.registrations = r.registrations
    return mcp


class AgentApiServer:
    """Lifecycle wrapper around an embedded MCP streamable-HTTP server."""

    def __init__(
        self,
        providers: OperationDispatcher,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        path: str = "/mcp",
        write_token: str | None = None,
        writes_enabled: bool = False,
    ) -> None:
        self._providers = providers
        self._host = host
        self._port = port
        self._path = path if path.startswith("/") else f"/{path}"
        self._write_token = write_token
        self._writes_enabled = writes_enabled
        self._thread: threading.Thread | None = None
        self._server: uvicorn.Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Set by stop() immediately before it forces the loop down (#373), so
        # _run can tell the deliberate "Event loop stopped" RuntimeError from a
        # genuine crash without matching CPython's message text.
        self._forced_stop = False
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        """The streamable-HTTP endpoint MCP clients connect to."""
        return f"http://{self._host}:{self._port}{self._path}"

    @property
    def write_token(self) -> str | None:
        """The bearer token this server was started with, or None if writes are off.

        This — not the current settings value — is the authoritative token a
        client must present, because the running server validates the token it
        was *built* with. Regenerating the settings token without a restart
        doesn't change what this server accepts (mirrors ``url`` deriving from
        the live server, US-D1.6 round 3).
        """
        return self._write_token if self._writes_enabled else None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the server (idempotent). Raises ``PortInUseError`` if bound."""
        with self._lock:
            if self.is_running:
                return
            self._check_port_free()
            self._start_locked()

    def _check_port_free(self) -> None:
        # Pre-bind so we can surface a precise error instead of uvicorn dying on
        # a background thread. 127.0.0.1 only — never 0.0.0.0 (loopback policy).
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind((self._host, self._port))
        except OSError as exc:
            raise PortInUseError(self._port) from exc
        finally:
            probe.close()

    def _start_locked(self) -> None:
        import uvicorn

        mcp = build_server(
            self._providers,
            write_token=self._write_token,
            writes_enabled=self._writes_enabled,
            host=self._host,
            port=self._port,
        )
        mcp.settings.streamable_http_path = self._path
        # Wrap so each request's bearer token reaches the write tools' auth check
        # via the module ContextVar. Reads ignore it (loopback trust unchanged).
        app = _bearer_token_middleware(mcp.streamable_http_app())

        config = uvicorn.Config(
            app,
            host=self._host,
            port=self._port,
            log_level="warning",
            # Never write an access log: request URLs carry the write token as a
            # ?token= query param (ADR-036 URL-delivery addendum), so logging the
            # request line would persist the secret. Explicit, not merely implied
            # by the warning log level.
            access_log=False,
            # Do NOT let uvicorn install its default logging config (issue #291).
            # uvicorn's default formatter does `sys.stdout.isatty()` at dictConfig
            # time (uvicorn/logging.py), and a PyInstaller **windowed** build
            # launched with no inherited stdout handle (a double-click, or CI's
            # Start-Process) has sys.stdout/sys.stderr None -- so Config.__init__
            # raises
            # "ValueError: Unable to configure formatter 'default'" and the server
            # never starts. That is invisible from source and from a console=True
            # build, which is why it shipped: the Agent API was dead in every
            # released exe. We want none of uvicorn's logging anyway (log_level and
            # access_log above already say so), so pass None and keep our own.
            log_config=None,
            lifespan="on",
        )
        server = uvicorn.Server(config)
        # No signal-handler handling needed: uvicorn's serve() installs them via
        # capture_signals(), which is a no-op off the main thread — and we run
        # the event loop on a worker thread.
        self._server = server
        self._forced_stop = False

        thread = threading.Thread(target=self._run, args=(server,),
                                  name=SERVER_THREAD_NAME, daemon=True)
        self._thread = thread
        thread.start()

        # Block briefly until uvicorn is listening (or the thread dies), so the
        # caller knows the endpoint is reachable on return.
        deadline = time.monotonic() + _READY_TIMEOUT_S
        while time.monotonic() < deadline:
            if not thread.is_alive():
                self._thread = None
                self._server = None
                raise RuntimeError("Agent API server failed to start")
            if getattr(server, "started", False):
                return
            time.sleep(0.02)
        logger.warning("Agent API server did not report ready within %.0fs",
                       _READY_TIMEOUT_S)

    def _run(self, server: uvicorn.Server) -> None:
        """Own the server's event loop on this background thread.

        The loop handle is stored on ``self`` so :meth:`stop` can reach across
        the thread boundary (``call_soon_threadsafe``) to unwind it — see the
        shutdown fix in :meth:`stop` (issue #373).
        """
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(server.serve())
        except RuntimeError:
            # A forced stop() calls loop.stop(), which makes run_until_complete
            # raise "Event loop stopped before Future completed". That is the
            # expected escalation path (#373), not a crash, so it must not be
            # logged as one — but only when stop() actually forced it.
            if not self._forced_stop:
                logger.exception("Agent API server crashed")
        except Exception:
            logger.exception("Agent API server crashed")
        finally:
            # Drain any tasks left pending by the ASGI stack (e.g. sse-starlette's
            # shutdown watcher) so the loop closes without "Task was destroyed".
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )
            loop.close()

    def _cancel_loop_tasks(self) -> None:
        """Cancel every task on the server loop and ask it to stop.

        Runs ON the loop thread (via ``call_soon_threadsafe``). Cancelling the
        outstanding MCP session / SSE / lifespan tasks is what lets
        ``run_until_complete(server.serve())`` return, so the thread can be
        joined promptly even while a client holds the SSE stream open (#373).
        """
        loop = self._loop
        if loop is None:
            return
        for task in asyncio.all_tasks(loop):
            task.cancel()
        loop.stop()

    def _force_stop(
        self,
        server: uvicorn.Server | None,
        loop: asyncio.AbstractEventLoop | None,
    ) -> None:
        """Escalate a shutdown the graceful path did not finish (#373)."""
        self._forced_stop = True
        if server is not None:
            # Skips uvicorn's connection drain. Alone it does NOT fix #373 (the
            # MCP session/SSE tasks keep the loop alive past it), hence the
            # task cancellation below.
            server.force_exit = True
        if loop is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                # Loop closed between the check and the call — nothing to do.
                loop.call_soon_threadsafe(self._cancel_loop_tasks)

    def stop(self, timeout: float = _STOP_TIMEOUT_S) -> None:
        """Stop the server (idempotent), joining the background thread.

        Leaving a uvicorn thread running is not a cosmetic problem: it keeps its
        listening socket and its main-thread bridge alive, so the process can
        crash later, somewhere unrelated, during Qt teardown. So a join that
        expires gets a second bounded chance, and surviving THAT is an ERROR
        rather than a warning — a leak nobody can see is a leak nobody fixes.

        An MCP client holding the SSE stream open used to defeat that: uvicorn's
        graceful shutdown waits for open connections, which such a client never
        closes, so ``serve()`` never returned and both joins expired (measured
        2026-10-02: 10.0 s with a client streaming, 0.19 s without — issue #373).
        So shutdown ESCALATES: ``should_exit`` first (clean, ~0.2 s when no
        client is attached), and only if the thread outlasts
        ``_GRACEFUL_STOP_S`` are the loop's tasks cancelled and the loop
        stopped. A dropped client stream at shutdown is the correct outcome.
        Cancelling unconditionally would also cancel uvicorn's lifespan task and
        log a CancelledError traceback at ERROR on every close.
        """
        with self._lock:
            server = self._server
            thread = self._thread
            loop = self._loop
            if server is not None:
                server.should_exit = True
            if thread is not None:
                thread.join(timeout=min(_GRACEFUL_STOP_S, timeout))
                if thread.is_alive():
                    self._force_stop(server, loop)
                thread.join(timeout=timeout)
                if thread.is_alive():
                    logger.warning(
                        "Agent API server thread did not stop within %.1fs; "
                        "giving it a further %.1fs to unwind",
                        timeout,
                        _STOP_GRACE_S,
                    )
                    thread.join(timeout=_STOP_GRACE_S)
                if thread.is_alive():
                    logger.error(
                        "Agent API server thread %r is STILL RUNNING after "
                        "%.1fs + %.1fs; the process may crash during teardown",
                        SERVER_THREAD_NAME,
                        timeout,
                        _STOP_GRACE_S,
                    )
            self._thread = None
            self._server = None
            self._loop = None
