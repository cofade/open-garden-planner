"""The Agent API's registrar: every tool, resource and prompt is registered here (#812).

``build_server()`` (``agent_api/server.py``) creates the ``FastMCP`` object and one
:class:`Registrar` around it, then calls ``register(r, providers)`` of each module under
``agent_api/tools/`` in a fixed order. A module declares its handlers with the
registrar's decorators instead of ``@mcp.tool()``:

* ``r.tool(gate="open")``: a tool every client sees.
* ``r.tool(gate="write_token")``: a tool that exists only while writes are active
  (allowed in Preferences AND a token configured, ADR-036). It is **not registered at
  all** otherwise, and every call runs the write-token check first, in the request's
  own task, before the handler body and so before any thread hop.
* ``r.resource(uri, mime_type=...)`` and ``r.prompt(name=...)``.

What the registrar keeps exactly as ``@mcp.tool()`` had it, because the SDK reads it
off the function: the handler stays an explicit, typed ``async def`` with its own
docstring. The SDK builds the input schema from the parameters, the description from
``fn.__doc__`` and the output schema from the return annotation, evaluating the
annotations with the handler's own module globals, so every type in a signature must
be a module-level name of the module that defines the tool. The write wrapper uses
``functools.wraps``, so the SDK sees the handler's signature, name and docstring
through it (``inspect.signature`` follows ``__wrapped__``).

What it adds: a duplicate name is refused with :class:`RegistrationError` (the SDK
itself only logs a warning and keeps the first), a handler that is not ``async def``
is refused (the SDK would run it inline and block the server's event loop), and
every registration is recorded in :attr:`Registrar.registrations` for tests and the
later parity gates (epic #810, ADR-084).

Qt-free: this module imports nothing from PyQt6, ``ui`` or ``app``.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeVar

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

#: ``open``: listed and callable by every client. ``write_token``: registered only
#: while writes are active, and every call must present the write token.
Gate = Literal["open", "write_token"]
GATES: frozenset[str] = frozenset({"open", "write_token"})

#: What a registration registers. Each kind is its own namespace: a tool and a
#: prompt may share a name, two tools may not. A resource is keyed by its URI.
Kind = Literal["tool", "resource", "prompt"]

Handler = TypeVar("Handler", bound=Callable[..., Awaitable[Any]])


class RegistrationError(ValueError):
    """A registration the registrar refuses (duplicate name, sync handler, bad gate)."""


@dataclass(frozen=True)
class Registration:
    """One call of a registrar decorator, as recorded in ``Registrar.registrations``.

    Attributes:
        kind: ``tool``, ``resource`` or ``prompt``.
        name: The tool or prompt name; for a resource, its URI.
        gate: The tool's gate. Resources and prompts are always ``open``.
        registered: Whether it was added to the server. ``False`` only for a
            ``write_token`` tool declared while writes are off.
        module: The module that defines the handler.
    """

    kind: Kind
    name: str
    gate: Gate
    registered: bool
    module: str


class Registrar:
    """Registers the Agent API's handlers on one ``FastMCP`` server.

    Args:
        mcp: The server to register on.
        writes_active: Whether write tools exist on this server (writes allowed AND a
            token configured). Tool modules read it as ``r.writes_active``.
        check_write_auth: Raises when the current request did not present the
            write token. Called first in every ``write_token`` tool call.
    """

    def __init__(
        self,
        mcp: FastMCP,
        *,
        writes_active: bool,
        check_write_auth: Callable[[], None],
    ) -> None:
        self._mcp = mcp
        self._writes_active = writes_active
        self._check_write_auth = check_write_auth
        self._records: list[Registration] = []
        self._claimed: set[tuple[Kind, str]] = set()

    @property
    def writes_active(self) -> bool:
        """True when ``write_token`` tools are registered on this server."""
        return self._writes_active

    @property
    def registrations(self) -> tuple[Registration, ...]:
        """Every registration so far, in registration order."""
        return tuple(self._records)

    def tool(
        self, *, gate: Gate, structured_output: bool | None = None
    ) -> Callable[[Handler], Handler]:
        """Register the decorated ``async def`` as an MCP tool named after it.

        Args:
            gate: ``open`` or ``write_token`` (see the module docstring).
            structured_output: Passed to ``FastMCP.add_tool`` unchanged. ``False``
                for a tool that returns an ``Image``, which has no output schema.
        """
        if gate not in GATES:
            raise RegistrationError(f"Unknown gate {gate!r}; expected one of {sorted(GATES)}.")

        def decorator(fn: Handler) -> Handler:
            self._require_async(fn)
            name = fn.__name__
            self._claim("tool", name)
            registered = gate == "open" or self._writes_active
            if registered:
                handler = fn if gate == "open" else self._token_checked(fn)
                self._mcp.add_tool(handler, structured_output=structured_output)
            self._record("tool", name, gate, registered, fn)
            return fn

        return decorator

    def resource(
        self, uri: str, *, mime_type: str | None = None
    ) -> Callable[[Handler], Handler]:
        """Register the decorated ``async def`` as the resource at ``uri``."""

        def decorator(fn: Handler) -> Handler:
            self._require_async(fn)
            self._claim("resource", uri)
            self._mcp.resource(uri, mime_type=mime_type)(fn)
            self._record("resource", uri, "open", True, fn)
            return fn

        return decorator

    def prompt(self, *, name: str) -> Callable[[Handler], Handler]:
        """Register the decorated ``async def`` as the prompt ``name``."""

        def decorator(fn: Handler) -> Handler:
            self._require_async(fn)
            self._claim("prompt", name)
            self._mcp.prompt(name=name)(fn)
            self._record("prompt", name, "open", True, fn)
            return fn

        return decorator

    def _token_checked(self, fn: Handler) -> Callable[..., Awaitable[Any]]:
        """``fn`` behind the write-token check, with ``fn``'s signature and docstring."""
        check = self._check_write_auth

        @functools.wraps(fn)
        async def token_checked(*args: Any, **kwargs: Any) -> Any:
            # In the request's own task: the token was stored per request by the
            # server's middleware and is checked here, before the body leaves the
            # event loop (ADR-036).
            check()
            return await fn(*args, **kwargs)

        return token_checked

    def _require_async(self, fn: Callable[..., Any]) -> None:
        if not inspect.iscoroutinefunction(fn):
            raise RegistrationError(
                f"{getattr(fn, '__name__', fn)!r} must be an 'async def': the SDK runs a "
                "synchronous handler inline on the server's event loop, so a blocking "
                "call in it would stall every other request."
            )

    def _claim(self, kind: Kind, name: str) -> None:
        if (kind, name) in self._claimed:
            raise RegistrationError(f"The {kind} {name!r} is registered twice.")
        self._claimed.add((kind, name))

    def _record(
        self, kind: Kind, name: str, gate: Gate, registered: bool, fn: Callable[..., Any]
    ) -> None:
        self._records.append(
            Registration(kind=kind, name=name, gate=gate, registered=registered,
                         module=fn.__module__)
        )
