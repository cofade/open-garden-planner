"""Call an operation the way an agent's tool does, from a test (#826).

A tool handler reaches its operation through the app's dispatcher:
``providers.call(name, **params)`` -> ``AgentHost.call_operation`` ->
``OperationSpec.bind`` (named arguments only, unknown names refused) ->
``AgentHost.dispatch`` (one hop to the main thread, with the spec's timeout, the
sun-map gate or the warm-up retry) -> the body. :func:`call_op` takes the same path,
so a test drives exactly what an agent drives, minus the MCP transport. Called from
the main thread, as a test is, the hop runs inline.

It replaces the ``_agent_<x>`` / ``_do_agent_<x>`` shims of ``AgentHost`` and their
forwarders on ``GardenPlannerApp``, which issue #826 removes.

A test that has no app (a scene, a view and a project of its own) passes an
:class:`~open_garden_planner.ui.operations.context.OpContext` instead
(``tests/op_context.standalone_context``); the call is then checked by the same
``bind`` and runs the body on that context.

A server without the app uses ``agent_api.providers.stub_dispatcher`` instead.
"""

from __future__ import annotations

from typing import Any

# Importing the agent host registers every operation module, as the app does.
from open_garden_planner.app import agent_host as _agent_host  # noqa: F401
from open_garden_planner.core.operations import OPERATIONS
from open_garden_planner.ui.operations.context import OpContext


def call_op(target: Any, operation: str, /, **params: Any) -> Any:
    """Run ``operation`` with named ``params`` through the dispatcher; return its result.

    ``target`` is the app (``GardenPlannerApp``), its ``AgentHost``, or an
    ``OpContext`` for a test without the app. A refusal raises exactly as it does for
    an agent (``OperationRefused``, a ``ValueError``).
    """
    if isinstance(target, OpContext):
        spec = OPERATIONS[operation]
        return spec.fn(target, **spec.bind(**params))
    host = getattr(target, "_agent_host", target)
    return host.call_operation(operation, **params)


def op_context(target: Any) -> OpContext:
    """The app's one operation context (``AgentHost.op_context``), for a shared helper
    of ``ui/operations/`` that a test calls directly (``resolve.item_center``)."""
    host = getattr(target, "_agent_host", target)
    context: OpContext = host.op_context
    return context
