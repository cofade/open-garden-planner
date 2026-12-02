"""The operation dispatcher the Agent API's tool handlers call (Qt-free, #813, #826).

The server thread must never touch Qt. A tool handler reaches the plan only through
:meth:`OperationDispatcher.call`, by operation name: in the app the dispatcher is
``app/agent_host.AgentHost.call_operation``, which checks the arguments against the
operation's spec, hops to the Qt main thread once and runs the body registered in
``core.operations.OPERATIONS``. ``agent_api`` may not import ``ui``, which is why a
tool knows its operation only by name.

The module keeps its name: the tool modules call their dispatcher ``providers``
(``register(r, providers)``), and gate G4 (``scripts/agent_parity_tools.py``) reads
``providers.call("<operation>", ...)`` sites.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from open_garden_planner.core.operations import OPERATIONS

#: The capabilities a tool, a resource or a prompt asks the dispatcher about. The app
#: has both. A server without the app (:func:`stub_dispatcher`) has one only when it
#: answers the operation of that name:
#:
#: - ``render_3d``: the server has a 3D view; without it ``render_3d_view`` refuses
#:   ("This server has no 3D view to render").
#: - ``get_plant_lists``: the app holds the plant lists; without it the
#:   ``garden://plant-lists`` resource reads the library store itself.
CAPABILITIES = frozenset({"render_3d", "get_plant_lists"})


@dataclass(frozen=True)
class OperationDispatcher:
    """The app's operation dispatcher, as the tool handlers reach it (#813, ADR-084).

    Args:
        run: ``run(operation, **params)`` looks ``operation`` up in
            ``core.operations.OPERATIONS``, hops to the Qt main thread once (with the
            operation's own ``timeout_s`` and waits) and returns the body's result. The
            arguments are by name, the body's own parameter names; an unknown name is a
            ``TypeError`` before anything runs.
        capabilities: The names of :data:`CAPABILITIES` this server has.
        plan_date: Returns the plan's date as ISO text, for the ``weekly_garden_brief``
            prompt (not an operation: the prompt needs only the date). ``None``: the
            prompt uses today's date.
    """

    run: Callable[..., Any]
    capabilities: frozenset[str] = frozenset()
    plan_date: Callable[[], str] | None = None

    def __post_init__(self) -> None:
        unknown = sorted(self.capabilities - CAPABILITIES)
        if unknown:
            raise ValueError(f"Unknown dispatcher capabilities: {unknown}")

    def call(self, operation: str, /, **params: Any) -> Any:
        """Run ``operation`` by name: what every tool handler calls (#813).

        Arguments are by name only, the body's own parameter names: a positional
        argument would bind by order and could swap two values of one type silently
        (``tests/unit/test_agent_api_dispatcher.py`` scans every handler).
        """
        return self.run(operation, **params)

    def has(self, capability: str) -> bool:
        """Whether this server has ``capability`` (one of :data:`CAPABILITIES`)."""
        if capability not in CAPABILITIES:
            raise ValueError(f"Unknown dispatcher capability: {capability!r}")
        return capability in self.capabilities


class StubDispatcherRefusal(LookupError):
    """An operation a :func:`stub_dispatcher` was not given an answer for."""


def stub_dispatcher(**answers: Callable[..., Any]) -> OperationDispatcher:
    """A dispatcher that answers only the operations named (#826).

    For a server without the app: ``--selftest`` and ``scripts/snapshot_agent_surface.py``
    (which name none, so any tool call fails loudly) and the tests that serve a
    stand-in plan. Each keyword of ``answers`` is an operation name; its value receives
    the operation's named arguments, as :meth:`OperationDispatcher.call` passes them,
    and returns the operation's result. Any other operation raises
    :class:`StubDispatcherRefusal`, naming the operations it answers.

    Answering ``render_3d`` or ``get_plant_lists`` also gives the stub that capability
    (:data:`CAPABILITIES`), as the app has; left out, the 3D tool refuses and the
    plant-lists resource reads the library store itself. ``plan_date``, which is not an
    operation, gives the prompt the plan's date (left out, it uses today).

    A name that is neither a registered operation nor ``plan_date`` raises ``LookupError``
    at once (a misspelt answer would otherwise never run). The check needs the operation
    registry, which the app's operation modules fill when they are imported; in a
    process that has not imported them (``--selftest``, which names nothing) there is
    nothing to check against.
    """
    registered = set(OPERATIONS)
    unknown = sorted(set(answers) - registered - {"plan_date"})
    if registered and unknown:
        raise LookupError(
            f"stub_dispatcher: {', '.join(map(repr, unknown))} is not a registered "
            "operation (nor 'plan_date'); name the operation as the tool calls it."
        )
    plan_date = answers.pop("plan_date", None)
    named = sorted(answers)

    def run(operation: str, /, **params: Any) -> Any:
        answer = answers.get(operation)
        if answer is None:
            raise StubDispatcherRefusal(
                f"This stub dispatcher refuses {operation!r}; it answers only "
                f"{', '.join(named) or 'no operation'}."
            )
        return answer(**params)

    return OperationDispatcher(
        run=run,
        capabilities=frozenset(answers) & CAPABILITIES,
        plan_date=plan_date,
    )
