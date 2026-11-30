"""A tool and the operation of the same name state the same effect and gate (#813).

``effect`` and ``gate`` are written twice: on the MCP tool (``@r.tool``) and on its
operation (``@operation``). The words are one vocabulary
(``test_operations_registry.test_the_vocabulary_is_the_tool_registrars``); this pins
the values too, so a tool can never be open while its operation is a write, or the
other way round.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from open_garden_planner.agent_api.providers import AgentProviders
from open_garden_planner.agent_api.server import build_server


def _surface() -> Any:
    def _never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no provider runs while the surface is listed")

    providers = AgentProviders(**{f.name: _never for f in dataclasses.fields(AgentProviders)})
    return build_server(providers, writes_enabled=True, write_token="tok")


def _tools() -> dict[str, tuple[str, str]]:
    return {reg.name: (reg.effect, reg.gate) for reg in _surface().registrations
            if reg.kind == "tool"}


def test_every_tool_named_like_an_operation_has_its_effect_and_gate() -> None:
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every operation)
    from open_garden_planner.core.operations import OPERATIONS

    tools = _tools()
    shared = sorted(set(tools) & set(OPERATIONS))
    mismatched = {name: {"tool": tools[name],
                         "operation": (OPERATIONS[name].effect, OPERATIONS[name].gate)}
                  for name in shared
                  if tools[name] != (OPERATIONS[name].effect, OPERATIONS[name].gate)}
    assert mismatched == {}
    # The comparison is not vacuous: most tools are named after their operation.
    assert len(shared) >= 45 and {"reorder_layers", "list_creatable_types",
                                  "delete_object", "save_plan"} <= set(shared)
