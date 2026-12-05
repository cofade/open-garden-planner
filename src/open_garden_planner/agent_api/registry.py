"""The Agent API's registrar: every tool, resource and prompt is registered here (#812).

``build_server()`` (``agent_api/server.py``) creates the ``FastMCP`` object and one
:class:`Registrar` around it, then calls ``register(r, providers)`` of each module under
``agent_api/tools/`` in a fixed order. A module declares its handlers with the
registrar's decorators instead of ``@mcp.tool()``:

* ``r.tool(effect=..., gate=..., toolset=...)`` registers a tool. Every tool states
  all three (ADR-084):

  - ``effect``, what a call changes: ``read`` (nothing), ``plan_write`` (the open
    plan), ``app_data`` (app-wide libraries), ``view`` (session state such as the
    active layer), ``file`` (a file on disk), ``network`` (something outside this
    computer).
  - ``gate``: ``open`` (every client sees it) or ``write_token``: the tool exists
    only while writes are active (allowed in Preferences AND a token configured,
    ADR-036). It is **not registered at all** otherwise, and every call runs the
    write-token check first, in the request's own task, before the handler body
    and so before any thread hop.
  - ``toolset``: the named group a client may ask for (``core``, ``cad``,
    ``garden``, ``library``, ``files``, ``view``, ``settings``).

  A tool that changes something (any effect but ``read``) also states two hints,
  both required, both refused on a ``read`` tool (a read is idempotent and
  destroys nothing by definition):

  - ``additive``: the call only ADDS (a new object, layer, task, soil record) and
    changes or removes nothing that already exists. ``False`` for everything that
    edits, reorders, re-links, replaces, deletes or overwrites, and for ``undo`` /
    ``redo`` (each reverses or re-applies an arbitrary earlier change).
  - ``idempotent``: a second call with the SAME arguments, made right after the
    first, leaves the plan, the files on disk, the app-wide data and the session
    view state as the first call left them (a file rewritten at the same path
    with the same content counts as unchanged, even if it embeds the time it was
    written; fresh ids for the same objects do not). A repeat that is refused
    ("already on that layer", "unknown id") or that pushes another undo step
    holding no change still counts as idempotent: the undo history's depth is not
    part of that state. The hint is per tool, not per argument, so a tool that
    accumulates for SOME arguments (``rotate_object`` with ``relative=True``,
    ``arrange_object`` with ``bring_forward``, ``delete_vertex`` whose index then
    names the next vertex) is ``False``. When in doubt, ``False``: a wrong
    ``True`` invites a client to retry a call blindly.
* ``r.resource(uri, mime_type=...)`` and ``r.prompt(name=...)``.

From ``effect``, ``additive`` and ``idempotent`` the registrar derives the MCP
``ToolAnnotations`` every tool carries, with all four hints stated (an absent
``destructiveHint`` or ``openWorldHint`` means *true* in the MCP specification):
``readOnlyHint`` for a ``read`` tool; ``destructiveHint`` for a tool that changes
something and is not ``additive`` (the specification reads ``destructiveHint:
false`` as "performs only additive updates"); ``idempotentHint`` for a read and
for a tool declared ``idempotent``; ``openWorldHint`` for a ``network`` tool.
Hints are hints: a client may use them to ask the user before a risky call; they
are not a permission system.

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
is refused (the SDK would run it inline and block the server's event loop), an
unknown effect, gate or toolset is refused, so is a changing tool that leaves
``additive`` or ``idempotent`` unstated (or a read that states one), and every registration is recorded in
:attr:`Registrar.registrations` for tests and the later parity gates (epic #810).
Our metadata stays in that record; the SDK's ``meta=`` argument is not used.

Qt-free: this module imports nothing from PyQt6, ``ui`` or ``app``.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from mcp.types import ToolAnnotations

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

#: ``open``: listed and callable by every client. ``write_token``: registered only
#: while writes are active, and every call must present the write token.
Gate = Literal["open", "write_token"]
GATES: frozenset[str] = frozenset({"open", "write_token"})

#: What a tool call changes (ADR-084). Separate from the gate: the effect does not
#: decide who may call the tool.
Effect = Literal["read", "plan_write", "app_data", "view", "file", "network"]
EFFECTS: frozenset[str] = frozenset({"read", "plan_write", "app_data", "view", "file", "network"})

#: The named tool groups a client may ask for (names confirmed by the owner,
#: 2026-11-09, ADR-084). A visibility convenience, not a security boundary.
Toolset = Literal["core", "cad", "garden", "library", "files", "view", "settings"]
TOOLSETS: frozenset[str] = frozenset(
    {"core", "cad", "garden", "library", "files", "view", "settings"}
)

#: What a registration registers. Each kind is its own namespace: a tool and a
#: prompt may share a name, two tools may not. A resource is keyed by its URI.
Kind = Literal["tool", "resource", "prompt"]

Handler = TypeVar("Handler", bound=Callable[..., Awaitable[Any]])


class RegistrationError(ValueError):
    """A registration the registrar refuses (duplicate name, sync handler, bad metadata)."""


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
        effect: The tool's effect; ``None`` for a resource or prompt.
        toolset: The tool's toolset; ``None`` for a resource or prompt.
        additive: Whether a changing tool only adds; ``None`` for a read tool,
            a resource or a prompt.
        idempotent: Whether a repeat of the same call changes nothing more;
            ``True`` for a read tool, ``None`` for a resource or prompt.
        paths: The parameters holding a filesystem path, checked by
            ``check_agent_path`` before the body runs (#1175).
    """

    kind: Kind
    name: str
    gate: Gate
    registered: bool
    module: str
    effect: Effect | None = None
    toolset: Toolset | None = None
    additive: bool | None = None
    idempotent: bool | None = None
    paths: tuple[str, ...] = ()

    @property
    def destructive(self) -> bool:
        """A tool that changes something and is not additive (``destructiveHint``)."""
        return self.kind == "tool" and self.effect != "read" and self.additive is False


def tool_annotations(
    effect: Effect, *, additive: bool | None, idempotent: bool | None
) -> ToolAnnotations:
    """The MCP hints for a tool, every one stated (see the module docstring).

    ``additive`` and ``idempotent`` are ignored for a ``read`` tool, which is
    idempotent and not destructive by definition.
    """
    read_only = effect == "read"
    return ToolAnnotations(
        readOnlyHint=read_only,
        destructiveHint=not read_only and not additive,
        idempotentHint=read_only or bool(idempotent),
        openWorldHint=effect == "network",
    )


def doc_values(**values: object) -> Callable[[Handler], Handler]:
    """Fill ``{name}`` placeholders in a tool's docstring from code constants.

    A description that quotes a limit (the vertex ceiling of a polygon) takes the number
    from the constant the refusal uses, so the two cannot drift. Apply it BELOW
    ``@r.tool(...)``: decorators run bottom-up, and the registrar reads ``__doc__``.
    A placeholder that does not occur is a ``RegistrationError``, not a silent no-op.
    """

    def apply(fn: Handler) -> Handler:
        doc = fn.__doc__ or ""
        for name, value in values.items():
            token = "{" + name + "}"
            if token not in doc:
                raise RegistrationError(f"{fn.__name__}'s docstring has no {token}.")
            doc = doc.replace(token, str(value))
        fn.__doc__ = doc
        return fn

    return apply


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
        self,
        *,
        effect: Effect,
        gate: Gate,
        toolset: Toolset,
        additive: bool | None = None,
        idempotent: bool | None = None,
        structured_output: bool | None = None,
        paths: tuple[str, ...] = (),
    ) -> Callable[[Handler], Handler]:
        """Register the decorated ``async def`` as an MCP tool named after it.

        Args:
            effect: What a call changes (see the module docstring).
            gate: ``open`` or ``write_token``.
            toolset: The named group the tool belongs to.
            additive: Required unless ``effect="read"`` (and refused there): the
                tool only adds and changes nothing that exists. ``False`` makes
                the tool ``destructiveHint``.
            idempotent: Required unless ``effect="read"`` (and refused there): a
                repeat of the same call changes nothing more (the rule is in the
                module docstring).
            structured_output: Passed to ``FastMCP.add_tool`` unchanged. ``False``
                for a tool that returns an ``Image``, which has no output schema.
            paths: The parameter names that hold a filesystem path. Each value is
                checked by ``services/agent/paths.check_agent_path`` before the tool
                body and before any filesystem call (#1175): a colon after the drive
                specifier (an NTFS stream) or a UNC / ``\\\\?\\`` path is refused.
        """
        if effect not in EFFECTS:
            raise RegistrationError(f"Unknown effect {effect!r}; expected one of {sorted(EFFECTS)}.")
        if gate not in GATES:
            raise RegistrationError(f"Unknown gate {gate!r}; expected one of {sorted(GATES)}.")
        if toolset not in TOOLSETS:
            raise RegistrationError(
                f"Unknown toolset {toolset!r}; expected one of {sorted(TOOLSETS)}."
            )
        if effect == "read":
            if additive is not None or idempotent is not None:
                raise RegistrationError(
                    "A read tool states neither 'additive' nor 'idempotent': it "
                    "changes nothing, so both hints are derived."
                )
        elif additive is None or idempotent is None:
            raise RegistrationError(
                f"A tool with effect {effect!r} must state both 'additive' and "
                "'idempotent' (see agent_api/registry.py)."
            )

        def decorator(fn: Handler) -> Handler:
            self._require_async(fn)
            signature = inspect.signature(fn)
            missing = [name for name in paths if name not in signature.parameters]
            if missing:
                raise RegistrationError(
                    f"{fn.__name__} declares no parameter named {missing[0]!r} to check as "
                    "a path."
                )
            name = fn.__name__
            self._claim("tool", name)
            registered = gate == "open" or self._writes_active
            if registered:
                handler: Callable[..., Awaitable[Any]] = (
                    self._paths_checked(fn, paths) if paths else fn
                )
                if gate != "open":
                    handler = self._token_checked(handler)
                self._mcp.add_tool(
                    handler,
                    annotations=tool_annotations(
                        effect, additive=additive, idempotent=idempotent
                    ),
                    structured_output=structured_output,
                )
            self._records.append(
                Registration(kind="tool", name=name, gate=gate, registered=registered,
                             module=fn.__module__, effect=effect, toolset=toolset,
                             additive=additive,
                             idempotent=True if effect == "read" else idempotent,
                             paths=paths)
            )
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
            self._records.append(
                Registration(kind="resource", name=uri, gate="open", registered=True,
                             module=fn.__module__)
            )
            return fn

        return decorator

    def prompt(self, *, name: str) -> Callable[[Handler], Handler]:
        """Register the decorated ``async def`` as the prompt ``name``."""

        def decorator(fn: Handler) -> Handler:
            self._require_async(fn)
            self._claim("prompt", name)
            self._mcp.prompt(name=name)(fn)
            self._records.append(
                Registration(kind="prompt", name=name, gate="open", registered=True,
                             module=fn.__module__)
            )
            return fn

        return decorator

    def _paths_checked(
        self, fn: Callable[..., Awaitable[Any]], paths: tuple[str, ...]
    ) -> Callable[..., Awaitable[Any]]:
        """``fn`` behind the agent path policy, with ``fn``'s signature and docstring.

        The check runs inside the tool call and before the body, so the app never
        touches a filesystem for a path the policy refuses (#1175). The import is
        local: this module stays importable without Qt.
        """
        from open_garden_planner.services.agent.paths import check_agent_path

        signature = inspect.signature(fn)

        @functools.wraps(fn)
        async def paths_checked(*args: Any, **kwargs: Any) -> Any:
            bound = signature.bind_partial(*args, **kwargs)
            for name in paths:
                value = bound.arguments.get(name)
                if isinstance(value, str):
                    check_agent_path(value)
            return await fn(*args, **kwargs)

        return paths_checked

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
