"""Embedded MCP server for the Agent API (US-D1.1–D1.6, US-D2.0–D2.6).

Runs an MCP streamable-HTTP server inside the running GUI on a background daemon
thread, bound to loopback only. Structural, spatial, diagnostics, and vision
(render) query tools are read-only. US-D1.4 adds four file-producing tools
(``save_plan``/``export_pdf``/``export_dxf``/``export_csv``) that write a file
to disk via the same services the GUI's File > Export/Save menu already calls
— they don't need the token auth D2's scene-mutating write tools use
(ADR-033): ``save_plan`` persists exactly what's already on screen (the same
effect as Ctrl+S), and the export tools produce a new deliverable file without
touching the live plan. The D2 write surface and its global ``undo``/``redo``
providers reuse the same ``MainThreadBridge`` boundary (via the injected
``AgentProviders`` callables) for every scene edit. US-D1.5 adds read-only
resources (``garden://plan``,
``garden://plan/raw``, ``garden://canvas.png``, ``garden://diagnostics``,
``garden://species``, ``garden://plant-lists``) and 2 read-analysis prompts (``audit-plan``,
``describe-garden``) — see the resource/prompt registrations at the bottom of
``build_server()`` below.

``FastMCP``/``uvicorn`` are imported lazily inside functions so importing the
``agent_api`` package costs nothing until the server is actually started (see
``agent_api/__init__.py``'s own lazy ``__getattr__`` gate, which is what keeps
importing *this* module itself deferred). ``Image`` is imported eagerly at
module level: with ``from __future__ import annotations`` in effect, every
``@mcp.tool()`` registration calls ``inspect.signature(func, eval_str=True)``
inside the SDK's ``func_metadata`` (this runs unconditionally, regardless of
``structured_output``) to resolve each stringified annotation via the
*function's own* ``__globals__`` — not the enclosing ``build_server()``
call's locals — so a tool parameter/return type must be a real module-level
name, not merely imported inside ``build_server()`` (empirically confirmed:
the latter raises ``NameError`` at server-build time). Both names live under
the same ``mcp.server.fastmcp`` package, so this costs nothing extra beyond
what ``FastMCP`` already pays the moment the server actually starts.

**Resources are simpler than tools** (verified by reading ``mcp`` 1.28.1's
``fastmcp/server.py``/``fastmcp/resources/types.py``/``lowlevel/server.py``
source directly, US-D1.5): ``@mcp.resource(uri)`` only calls plain
``inspect.signature(fn)`` (no ``eval_str``) to detect URI/function params, and
every resource here is zero-argument, so the tool-only ``NameError`` gotcha
above does not apply. ``FunctionResource.read()`` returns ``bytes`` as-is,
``str`` as-is, and anything else (a pydantic model, a plain ``dict``/``list``)
via ``pydantic_core.to_json(..., fallback=str)`` — no manual
``json.dumps``/``model_dump_json()`` needed for ``garden://plan``/``garden://
plan/raw``/``garden://diagnostics``/``garden://species``. The lowlevel
``read_resource`` handler then pattern-matches the result: ``bytes`` ->
``BlobResourceContents`` (base64-encoded, using the resource's declared
``mime_type``), ``str`` -> ``TextResourceContents``. So ``garden://
canvas.png`` just returns raw PNG ``bytes`` with ``mime_type="image/png"`` on
the decorator — **no** ``Image``/``structured_output=False`` workaround (that
was specifically a tool-dispatch quirk, D1.3). ``@mcp.prompt()`` is equally
direct: a plain ``str`` return is wrapped as
``[UserMessage(TextContent(text=result))]`` automatically.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import math
import secrets
import socket
import threading
import time
import urllib.parse
from typing import TYPE_CHECKING, Any, Literal

from mcp.server.fastmcp.utilities.types import Image

from open_garden_planner.agent_api import prompts as agent_prompts
from open_garden_planner.agent_api import queries
from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.agent_api.mapping import (
    plan_summary_from_snapshot,
)
from open_garden_planner.agent_api.providers import AgentProviders
from open_garden_planner.agent_api.registry import Registrar
from open_garden_planner.agent_api.render import (
    DEFAULT_IMAGE_PX,
    MAX_IMAGE_PX,
    MIN_IMAGE_PX,
)
from open_garden_planner.agent_api.schema import (
    AmendmentPlanView,
    CompatibleSet,
    Diagnostic,
    ExportResult,
    PlanLifecycleResult,
    PlanSummary,
    Render3DMeta,
    RenderMeta,
    SoilMismatchBedsView,
    SoilStatusListView,
    SuccessionGap,
    SuccessionPlanView,
    SuccessionSuggestion,
    TaskCalendarView,
    TaskListView,
)
from open_garden_planner.agent_api.tools import garden as garden_tools
from open_garden_planner.agent_api.tools import geometry as geometry_tools
from open_garden_planner.agent_api.tools import history as history_tools
from open_garden_planner.agent_api.tools import layers as layers_tools
from open_garden_planner.agent_api.tools import objects as objects_tools
from open_garden_planner.agent_api.tools import plan as plan_tools
from open_garden_planner.services.bundled_species_db import get_species_db

if TYPE_CHECKING:
    import uvicorn
    from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

# --- Write-tool bearer-token gate (US-D2.0) --------------------------------
#
# Reads stay open (loopback trust, ADR-033) so D1 clients onboarded without a
# token keep working; only the scene-mutating write tools require the token. We
# therefore gate PER TOOL, not with a blanket middleware over the whole server.
#
# ``_bearer_token_middleware`` (applied to the ASGI app in ``_start_locked``)
# reads the token off every HTTP request (from the ``Authorization: Bearer``
# header or a ``?token=`` URL query param) and stashes it in this ContextVar.
# Each write tool's ``async``
# handler then calls ``_require_write_auth`` — which runs in the SAME request
# task as the middleware, so it sees that request's token — BEFORE any thread
# offload. Verified end-to-end against mcp 1.28.1 with ``stateless_http=True``.
_presented_token: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agent_api_presented_token", default=None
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
            qs = scope.get("query_string") or b""
            if qs:
                params = urllib.parse.parse_qsl(qs.decode("latin-1"))
                for key, value in params:
                    if key == "token":
                        query_token = value
                        break
                if query_token is not None:
                    scope["query_string"] = urllib.parse.urlencode(
                        [(k, v) for k, v in params if k != "token"]
                    ).encode("latin-1")
            _presented_token.set(query_token if query_token is not None else header_token)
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
#: How far from the plan's origin ``render_3d_view`` lets a camera stand, cm: the orbit
#: camera's own limit (600 m) with room to spare, and it keeps out what no plan can mean.
_MAX_CAMERA_CM = 1_000_000.0


class PortInUseError(RuntimeError):
    """Raised when the configured Agent API port is already bound."""

    def __init__(self, port: int) -> None:
        super().__init__(f"Port {port} is already in use")
        self.port = port


def build_server(
    providers: AgentProviders,
    *,
    stateless_http: bool = True,
    write_token: str | None = None,
    writes_enabled: bool = False,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> FastMCP:
    """Create a configured ``FastMCP`` instance with the read/query tools registered.

    Decoupled from the GUI: the only dependency is ``providers``, a bundle of
    callables returning plain data or applying one command to the live plan (in
    the app each hops to the Qt main thread via ``MainThreadBridge``).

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
        writes_enabled: When true AND ``write_token`` is set, the scene-mutating
            write tools (``create_object``/``move_object``/
            ``set_object_position``/``delete_object``/``resize_object``/
            ``rotate_object``/``set_vertex``/``add_vertex``/``delete_vertex``/
            ``set_species``/``set_parent_bed``/``arrange_object``, the US-D2.4 layer tools
            ``set_object_layer``/``create_layer``/``rename_layer``/
            ``delete_layer``/``set_active_layer``/``set_layer_property``, and
            the global history tools ``undo``/``redo``) are registered. When
            either is missing the write tools are omitted entirely — they don't
            appear in the agent's tool list. This gating (plus the per-call
            token check) is the D2 write gate ADR-033 requires.
        write_token: The bearer token every write call must present (see
            ``_require_write_auth``). Read tools never require it.
        host: The loopback address the server binds. Used to build the
            Host/Origin allow-lists below (#396).
        port: The port the server binds. Same purpose.
    """
    import anyio
    from mcp.server.fastmcp import FastMCP, Image
    from mcp.server.transport_security import TransportSecuritySettings

    writes_active = bool(writes_enabled and write_token)
    write_note = (
        " scene-mutating tools (including move_object/delete_object and "
        "undo/redo) edit the live plan (the history is the same global LIFO "
        "stack used by the GUI) and require the write token, delivered in the "
        "server URL as '?token=<token>' "
        "(the 'Connect AI Assistant' dialog sets this up for a client)."
        if writes_active
        else ""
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
    mcp = FastMCP(
        "Open Garden Planner",
        transport_security=transport_security,
        instructions=(
            "Read and reason about the garden plan currently open in Open Garden "
            "Planner. Objects are addressed by a stable UUID (item_id) and "
            "located in centimetres on the canvas. Use list_objects/get_object to "
            "inspect structure, get_geometry for stable low-level vertices, curves, "
            "extents and constraints, the spatial tools to locate and measure, and "
            "get_diagnostics for the plan's current warnings. save_plan/"
            "export_pdf/export_dxf/export_csv write a file to disk (the "
            "project's own .ogp, or a PDF/DXF/CSV deliverable) but do not "
            "otherwise modify the plan. All lengths are in centimetres and all areas "
            "in square centimetres, whatever unit system the user has chosen for display." + write_note
        ),
        stateless_http=stateless_http,
        log_level="WARNING",
    )
    r = Registrar(
        mcp,
        writes_active=writes_active,
        check_write_auth=lambda: _require_write_auth(write_token),
    )

    # --- US-D3.1: domain-intelligence tools (read-only) ----------------------

    # structured_output=False: Image is not pydantic-representable, so the
    # default schema-generation path crashes build_server() at decoration time
    # (verified against mcp 1.28.1). This skips schema/model creation and lets
    # _convert_to_content() flatten the list into [ImageContent, TextContent]
    # directly — unlike most tools, this one has no structuredContent.
    @mcp.tool(structured_output=False)
    async def render_canvas_image(
        x: float | None = None,
        y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        layers: list[str] | None = None,
        image_width_px: int = DEFAULT_IMAGE_PX,
    ) -> list[Image | RenderMeta]:
        """Render a PNG screenshot of the garden plan canvas, plus render metadata.

        Args:
            x: West (minimum-x) edge of the region to render, scene cm. Must be
                given together with y/width/height, or all four omitted (full
                canvas).
            y: South (minimum-y) edge of the region to render, scene cm; the
                region extends north to y + height (the scene is Y-up).
            width: Region width in cm.
            height: Region height in cm.
            layers: Optional allowlist of layer NAMES or layer IDS — both are
                accepted (the id, from list_layers, is the unambiguous address
                since names need not be unique); unknown entries are ignored.
                Omit to render the current live layer visibility as-is.
            image_width_px: Output width in pixels, clamped to [128, 2048];
                default 1024. Output height is derived from the region's
                aspect ratio and independently clamped to the same bounds.
        """
        region: tuple[float, float, float, float] | None
        if x is None and y is None and width is None and height is None:
            region = None
        elif x is not None and y is not None and width is not None and height is not None:
            region = (x, y, width, height)
        else:
            raise ValueError(
                "x, y, width, and height must all be given together, or all omitted."
            )
        result = await anyio.to_thread.run_sync(
            lambda: providers.render(region, layers, image_width_px)
        )
        return [
            Image(data=result["png_bytes"], format="png"),
            RenderMeta(
                region_x_cm=result["region"][0],
                region_y_cm=result["region"][1],
                region_width_cm=result["region"][2],
                region_height_cm=result["region"][3],
                image_width_px=result["image_width_px"],
                image_height_px=result["image_height_px"],
                px_per_cm=result["px_per_cm"],
                layers_rendered=result["layers_rendered"],
            ),
        ]

    # structured_output=False for the same reason as render_canvas_image above.
    @mcp.tool(structured_output=False)
    async def render_3d_view(
        eye_x: float | None = None,
        eye_y: float | None = None,
        eye_z: float | None = None,
        target_x: float | None = None,
        target_y: float | None = None,
        target_z: float | None = None,
        fov_deg: float = 40.0,
        image_width_px: int = 1280,
        image_height_px: int = 720,
    ) -> list[Image | Render3DMeta]:
        """Render a PNG of the garden in the 3D view, plus what the picture shows.

        Read-only: it never moves the owner's camera or date, never switches the owner's
        view, and it needs no token. The picture shows the plan on the date and at the time
        the owner has set (see plan_date and time_of_day in the result), under the view's
        own weather and quality, without photo mode's development and without a selection
        highlight. Plants near the picture's camera get the leaf detail that camera needs.

        It works while the user sees only the 2D plan: the first call then starts the 3D
        view out of sight and waits up to about 20 seconds for it (and for the plants'
        detail). If it is not ready by then, it says so: call again in a few seconds.
        Nothing has changed then. It also says so at once while the user records a camera
        tour, or when 3D is not available on this computer.

        Args:
            eye_x: Camera position east, scene cm. Give all six of eye_* and target_*, or
                none of them for the owner's current view.
            eye_y: Camera position north, scene cm.
            eye_z: Camera height above the ground, cm.
            target_x: The point looked at, east, scene cm.
            target_y: The point looked at, north, scene cm.
            target_z: The point looked at, height above the ground, cm.
            fov_deg: Vertical field of view, degrees, 5 to 120. Only used with a camera
                given here.
            image_width_px: Output width, clamped to [128, 2048]; default 1280.
            image_height_px: Output height, clamped to [128, 2048]; default 720.
        """
        render_3d = providers.render_3d
        if render_3d is None:
            raise RuntimeError("This server has no 3D view to render. Nothing was changed.")
        camera = (eye_x, eye_y, eye_z, target_x, target_y, target_z)
        shot: tuple[tuple[float, float, float], tuple[float, float, float], float] | None
        if all(value is None for value in camera):
            shot = None
        elif any(value is None for value in camera):
            raise ValueError("eye_x, eye_y, eye_z, target_x, target_y and target_z must all be "
                             "given together, or all omitted.")
        else:
            numbers = tuple(float(value) for value in camera if value is not None)
            if not all(math.isfinite(value) and abs(value) <= _MAX_CAMERA_CM for value in numbers):
                raise ValueError(f"The camera's coordinates must be finite and within "
                                 f"{_MAX_CAMERA_CM:.0f} cm of the plan's origin.")
            if not 5.0 <= fov_deg <= 120.0:
                raise ValueError("fov_deg must lie between 5 and 120.")
            if numbers[:3] == numbers[3:]:
                raise ValueError("The eye and the target must not be the same point.")
            shot = (numbers[:3], numbers[3:], float(fov_deg))
        size = (max(MIN_IMAGE_PX, min(MAX_IMAGE_PX, int(image_width_px))),
                max(MIN_IMAGE_PX, min(MAX_IMAGE_PX, int(image_height_px))))
        result = await anyio.to_thread.run_sync(lambda: render_3d(shot, size))
        return [
            Image(data=result["png_bytes"], format="png"),
            Render3DMeta(**{key: value for key, value in result.items() if key != "png_bytes"}),
        ]

    @mcp.tool()
    async def save_plan(file_path: str | None = None) -> ExportResult:
        """Save the live plan to its ``.ogp`` file (Save), or to a new path (Save As).

        Args:
            file_path: Optional destination path. Omit to save to the
                currently open file — this requires a project already open,
                otherwise an error is raised (mirrors the GUI: a brand-new
                project always needs an explicit Save As first). Given a
                path, this becomes the project's file going forward, same as
                File > Save As.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.save_plan(file_path))
        return ExportResult(**result)

    @mcp.tool()
    async def export_pdf(
        file_path: str | None = None,
        paper_size: Literal["A4", "A3", "Letter", "Legal"] = "A4",
        orientation: Literal["landscape", "portrait"] = "landscape",
    ) -> ExportResult:
        """Export the full garden PDF report (cover, overview, plant list, legend).

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
            paper_size: 'A4', 'A3', 'Letter', or 'Legal'.
            orientation: 'landscape' or 'portrait'.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.export_pdf(file_path, paper_size, orientation)
        )
        return ExportResult(**result)

    @mcp.tool()
    async def export_dxf(file_path: str | None = None) -> ExportResult:
        """Export the plan to a DXF drawing (visible, non-construction items only).

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
        """
        result = await anyio.to_thread.run_sync(lambda: providers.export_dxf(file_path))
        return ExportResult(**result)

    @mcp.tool()
    async def export_csv(
        kind: Literal["shopping_list", "harvest"] = "shopping_list",
        file_path: str | None = None,
    ) -> ExportResult:
        """Export a CSV: the shopping list, or garden-wide harvest totals.

        Args:
            kind: 'shopping_list' (plants/seeds/materials to buy) or
                'harvest' (per-species/year totals from the harvest log).
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.export_csv(kind, file_path)
        )
        return ExportResult(**result)

    # --- US-D2.0: scene-mutating write tools (token-gated) ------------------
    # Registered only when writes are enabled AND a token is configured. Each
    # tool checks the token first (in this async task, before the thread hop),
    # then routes through a provider that runs ONE undoable command on the Qt
    # main thread — invariants #3/#4/#13: one agent write = one Ctrl-Z step.
    if writes_active:

        # --- US-D3.2: succession write --------------------------------------

        # --- US-D3.3: manual-task writes ------------------------------------

        # --- US-D3.4: soil-test write ----------------------------------------

        # --- US-D2.2: resize / rotate --------------------------------------

        # --- US-D2.6: low-level vertex geometry ----------------------------

        # --- US-D2.3: species / parent bed ---------------------------------

        # --- issue #338: stacking order -------------------------------------

        # --- US-D2.4: layer tools -------------------------------------------
        #
        # Read side is list_layers (unauthenticated, registered with the other
        # reads). Every tool here runs the SAME core/commands.py layer command
        # the GUI's own surfaces run (invariant #5) — exactly one undo step per
        # call, except set_active_layer, which is session state and says so.

        # --- issue #365: document lifecycle (token-gated) ---------------------
        # Placed HERE, inside the writes-active block, rather than beside
        # save_plan: save_plan only writes a new file, but new_plan and
        # open_plan REPLACE the open document and can discard unsaved work —
        # strictly more destructive than delete_object, so they take the same
        # double gate (tool registered only when writes are on, plus a token
        # on every call).

        @mcp.tool()
        async def new_plan(
            width_cm: float | None = None,
            height_cm: float | None = None,
            force: bool = False,
        ) -> PlanLifecycleResult:
            """Discard the open plan and start a fresh, empty one.

            Without this an agent can only ever work on whatever plan the user
            happens to have open, so every session either inherits the user's
            document or is useless. The canvas keeps the current size unless
            you give one.

            This DISCARDS the open document, so it is refused when the plan
            has unsaved changes unless force=true. The GUI asks the user at
            that point; an agent cannot raise a prompt, so it must be told
            explicitly. Save first with save_plan if the work matters.

            Not an undo step: a new document resets the undo stack, so there is
            nothing to Ctrl+Z back to. The new plan starts clean and is not
            marked dirty until something is added to it.

            Fails if a dimension is not finite or is outside 50-100000 cm, or
            if the plan is dirty and force is not set.

            Args:
                width_cm: Canvas width in centimetres. Omit to keep the
                    current width.
                height_cm: Canvas height in centimetres. Omit to keep the
                    current height.
                force: Discard unsaved changes instead of refusing.
            """
            _require_write_auth(write_token)
            result = await anyio.to_thread.run_sync(
                lambda: providers.new_plan(width_cm, height_cm, force)
            )
            return PlanLifecycleResult(**result)

        @mcp.tool()
        async def open_plan(file_path: str, force: bool = False) -> PlanLifecycleResult:
            """Load an existing ``.ogp`` garden plan from disk.

            Closes the round trip: with this, save_plan and new_plan, an agent
            can open a file the user names, work on it, and verify its own
            work without touching the GUI.

            This REPLACES the open document, so it is refused when the plan
            has unsaved changes unless force=true. The GUI asks the user at
            that point; an agent cannot raise a prompt, so it must be told
            explicitly.

            Not an undo step: loading a document resets the undo stack, so
            there is nothing to Ctrl+Z back to. Use force=false unless you are
            certain the open plan is disposable.

            Fails if the path is empty, is not a ``.ogp`` file, does not
            exist, is not a file, or if the file cannot be parsed; and if the
            plan is dirty and force is not set.

            A bundled example opens as an untitled copy: the result then has
            ``file_path: null`` and ``opened_as_copy: true``, because the first
            save must be a save-as and the installed file must never be written.

            Args:
                file_path: Path to the ``.ogp`` file to load.
                force: Discard unsaved changes instead of refusing.
            """
            _require_write_auth(write_token)
            result = await anyio.to_thread.run_sync(
                lambda: providers.open_plan(file_path, force)
            )
            return PlanLifecycleResult(**result)

    # --- US-D1.5: resources + read-analysis prompts -------------------------

    @mcp.resource("garden://plan", mime_type="application/json")
    async def plan_resource() -> PlanSummary:
        """The curated plan summary — same data as get_plan_summary()."""
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        return plan_summary_from_snapshot(snapshot)

    @mcp.resource("garden://plan/raw", mime_type="application/json")
    async def plan_raw_resource() -> dict[str, Any]:
        """The underlying .ogp-shaped snapshot dict, uncurated."""
        return await anyio.to_thread.run_sync(providers.snapshot)

    @mcp.resource("garden://canvas.png", mime_type="image/png")
    async def canvas_png_resource() -> bytes:
        """A PNG render of the full live canvas (no region/layer filtering)."""
        result = await anyio.to_thread.run_sync(
            lambda: providers.render(None, None, DEFAULT_IMAGE_PX)
        )
        return result["png_bytes"]

    @mcp.resource("garden://diagnostics", mime_type="application/json")
    async def diagnostics_resource() -> list[Diagnostic]:
        """The plan's current warnings — same data as get_diagnostics()."""
        records = await anyio.to_thread.run_sync(providers.diagnostics)
        return diagnostics_from_records(records)

    @mcp.resource("garden://species", mime_type="application/json")
    async def species_resource() -> list[dict[str, Any]]:
        """The bundled species database (static data — no main-thread hop needed).

        Still offloaded to a worker thread (not called inline) so the
        first-call JSON load/parse can never block the uvicorn event loop,
        matching every other resource/tool handler here.
        """
        return await anyio.to_thread.run_sync(lambda: list(get_species_db().values()))

    @mcp.resource("garden://examples", mime_type="application/json")
    async def examples_resource() -> list[dict[str, Any]]:
        """Bundled offline examples; opening remains a GUI action."""
        from open_garden_planner.config.settings import active_language
        from open_garden_planner.services.example_library import examples_resource as catalog

        return catalog(active_language())

    @mcp.resource("garden://plant-lists", mime_type="application/json")
    async def plant_lists_resource() -> list[dict[str, Any]]:
        """User-defined plant lists and favorites catalog (US-G4)."""
        get_lists_fn = providers.get_plant_lists
        if get_lists_fn is not None:
            return await anyio.to_thread.run_sync(get_lists_fn)

        def _get_lists() -> list[dict[str, Any]]:
            from open_garden_planner.models.plant_lists import (
                get_plant_list_store,
            )

            store = get_plant_list_store()
            result: list[dict[str, Any]] = []
            for pl in store.all_lists():
                result.append(
                    {
                        "id": pl.id,
                        "name": pl.name,
                        "description": pl.description,
                        "entries": [
                            {
                                "id": entry.id,
                                "species_key": entry.species_key,
                                "common_name": entry.species.common_name
                                if entry.species
                                else "",
                                "scientific_name": entry.species.scientific_name
                                if entry.species
                                else "",
                                "note": entry.note,
                                "added_at": entry.added_at,
                            }
                            for entry in pl.entries
                        ],
                    }
                )
            return result

        return await anyio.to_thread.run_sync(_get_lists)

    @mcp.prompt(name="audit-plan")
    async def audit_plan() -> str:
        """Summarise the plan's layout + diagnostics and suggest improvements."""
        # Two separate main-thread hops (benign TOCTOU): this is read-only
        # advisory text, not an atomic action — unlike render's single-hop
        # region+layers+encode, a snapshot/diagnostics pair drifting by one
        # scene edit between hops has no correctness consequence here.
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        records = await anyio.to_thread.run_sync(providers.diagnostics)
        return agent_prompts.render_audit_plan_prompt(
            plan_summary_from_snapshot(snapshot), diagnostics_from_records(records)
        )

    @mcp.prompt(name="describe-garden")
    async def describe_garden() -> str:
        """A narrative description of the garden plan for a human or agent."""
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        return agent_prompts.render_describe_garden_prompt(
            plan_summary_from_snapshot(snapshot), queries.list_objects(snapshot)
        )

    @mcp.prompt(name="plan-polyculture-bed")
    async def plan_polyculture_bed(bed_id: str) -> str:
        """Plan a polyculture bed using compatible sets (US-D3.1).

        Finds compatible sets among the bed's current plants plus common
        companions, then asks the agent to choose the best set.
        """
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        # Find the bed and its plants
        bed_obj = queries.get_object(snapshot, bed_id)
        existing_plants: list[str] = []
        if bed_obj and hasattr(bed_obj, "child_item_ids"):
            for child_id in bed_obj.child_item_ids:
                child = queries.get_object(snapshot, child_id)
                # species_NAME, not species_key: ObjectDetail.species_key is
                # populated from the top-level `plant_species` ATTRIBUTE, which
                # only a gallery-picked plant has — a plant assigned by species
                # search, or by the agent's own set_species tool, stores the
                # record in metadata and leaves the attribute unset, so
                # species_key is None. queries._species_name covers both cases
                # and is exactly what this needs (P1-2). Reading species_key
                # here silently dropped every search-assigned plant, so a bed
                # of them rendered as empty AND the corn/tomato antagonism this
                # prompt exists to surface was never reported.
                if child is not None:
                    name = child.species_name or child.species_key
                    if name:
                        existing_plants.append(name)

        # Rank sets by bed coverage and surface conflicts. NOT
        # find_compatible_sets(must_include=existing_plants) — that returns
        # nothing unless the bed already is a complete clique (P0-2), and then
        # the prompt advises "add more species", which cannot help.
        result = await anyio.to_thread.run_sync(
            lambda: providers.find_sets_for_bed(existing_plants, 3)
        )

        return agent_prompts.render_plan_polyculture_bed_prompt(
            bed_id,
            [CompatibleSet(**s) for s in result["sets"]],
            result["bed_plants"],
            result["conflicts"],
            result["uncovered"],
            result["searched_size"],
        )

    @mcp.prompt(name="plan-succession")
    async def plan_succession(bed_id: str) -> str:
        """Compose a full-season succession brief for one bed (US-D3.2).

        Gathers the bed's current plan, its uncovered windows, and ranked
        candidates for the first open window, then asks the agent for a complete
        slot list it can write back with set_succession_plan.
        """
        plan_raw = await anyio.to_thread.run_sync(
            lambda: providers.get_succession_plan(bed_id, None, None)
        )
        plan = SuccessionPlanView(**plan_raw)
        gaps = [
            SuccessionGap(**g)
            for g in await anyio.to_thread.run_sync(
                lambda: providers.find_succession_gaps(bed_id, None, None)
            )
        ]

        suggestions: list[SuccessionSuggestion] = []
        if gaps:
            first = gaps[0]
            names = [record.get("common_name", "") for record in get_species_db().values()]
            suggestions = [
                SuccessionSuggestion(**s)
                for s in await anyio.to_thread.run_sync(
                    lambda: providers.suggest_succession(
                        bed_id, first.start_date, first.end_date, names
                    )
                )
            ]

        return agent_prompts.render_plan_succession_prompt(
            bed_id, plan, gaps, suggestions
        )

    @mcp.prompt(name="plan-my-week")
    async def plan_my_week(today: str | None = None) -> str:
        """Compose a prioritised seven-day garden brief (US-D3.3).

        Gathers the current task window, the month-bucketed overview, the plan
        summary and the open diagnostics, then asks for the coming week ranked
        by what is time-critical.

        When the plan has no geo-location there are no frost dates and no
        calendar tasks; the brief says so explicitly rather than presenting an
        empty week.

        Args:
            today: ISO reference date. Defaults to the plan's simulated date (or
                the real current date if no plan date is active); pass an explicit
                ISO date to override or render a reproducible brief (#724).
        """
        if today is None:
            if getattr(providers, "plan_date", None) is not None:
                today = await anyio.to_thread.run_sync(providers.plan_date)
            if not today:
                import datetime

                today = datetime.date.today().isoformat()

        task_raw = await anyio.to_thread.run_sync(
            lambda: providers.get_tasks(
                None, None, None, None, None, None, today
            )
        )
        task_list = TaskListView(**task_raw)
        calendar = TaskCalendarView(
            **await anyio.to_thread.run_sync(
                lambda: providers.get_task_calendar(None, today)
            )
        )
        # Two separate hops (benign TOCTOU), exactly as `audit-plan` does: this is
        # read-only advisory text, so a snapshot drifting by one scene edit
        # between hops has no correctness consequence here.
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        records = await anyio.to_thread.run_sync(providers.diagnostics)
        return agent_prompts.render_plan_my_week_prompt(
            task_list,
            calendar,
            plan_summary_from_snapshot(snapshot),
            diagnostics_from_records(records),
        )

    @mcp.prompt(name="plan-soil-amendments")
    async def plan_soil_amendments(bed_id: str) -> str:
        """Compose a prioritised soil-amendment brief for one bed (US-D3.4).

        Gathers the bed's effective soil record, its amendment recommendations,
        the plants that disagree with that soil and what is growing there, then
        asks for a prioritised amendment plan with timing.

        An untested bed yields a brief that asks for a test. It is never
        presented as healthy.
        """
        status = SoilStatusListView(
            **await anyio.to_thread.run_sync(
                lambda: providers.get_soil_status(bed_id, None)
            )
        ).beds[0]
        plan = AmendmentPlanView(
            **await anyio.to_thread.run_sync(
                lambda: providers.recommend_amendments(bed_id, None)
            )
        )
        mismatches = SoilMismatchBedsView(
            **await anyio.to_thread.run_sync(
                lambda: providers.get_soil_mismatches(bed_id, None)
            )
        ).beds[bed_id]
        # "What is growing here" comes from the snapshot + queries, the same
        # path `plan-polyculture-bed` uses. `child.species_name or
        # child.species_key`, because ObjectDetail.species_key is populated only
        # from the top-level attribute a gallery-picked plant carries — a
        # search-assigned or agent-assigned plant keeps its record in metadata
        # and leaves the attribute unset.
        snapshot = await anyio.to_thread.run_sync(providers.snapshot)
        planted: list[str] = []
        bed_obj = queries.get_object(snapshot, bed_id)
        if bed_obj is not None:
            for child_id in getattr(bed_obj, "child_item_ids", ()) or ():
                child = queries.get_object(snapshot, child_id)
                if child is None:
                    continue
                name = child.species_name or child.species_key
                if name:
                    planted.append(name)
        return agent_prompts.render_plan_soil_amendments_prompt(
            status, plan, mismatches, planted
        )

    plan_tools.register(r, providers)
    objects_tools.register(r, providers)
    geometry_tools.register(r, providers)
    layers_tools.register(r, providers)
    history_tools.register(r, providers)
    garden_tools.register(r, providers)
    return mcp


class AgentApiServer:
    """Lifecycle wrapper around an embedded MCP streamable-HTTP server."""

    def __init__(
        self,
        providers: AgentProviders,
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
