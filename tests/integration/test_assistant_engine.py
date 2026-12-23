"""Integration test for the offline Garden Assistant workflow (#1282).

Exercises the real in-process ``build_server`` registry through
``AssistantSession``: core read -> deferred ``ToolSearch`` -> write -> history
export/reload into a fresh session -> read-only switch/refusal, while the
external Agent API settings remain untouched.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai.messages import ModelRequest, UserPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from open_garden_planner.agent_api.providers import OperationDispatcher, stub_dispatcher
from open_garden_planner.assistant.config import AssistantConfig
from open_garden_planner.assistant.engine import AssistantSession
from open_garden_planner.assistant.events import (
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnFinishedEvent,
)
from open_garden_planner.assistant.toolset import READ_ONLY_ERROR_MESSAGE
from open_garden_planner.config.settings import get_settings


class _Dispatcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def list_creatable_types(self) -> list[dict[str, Any]]:
        self.calls.append(("list_creatable_types", {}))
        return [{"type": "bed", "geometry": "rectangle"}]

    def undo(self) -> dict[str, Any]:
        self.calls.append(("undo", {}))
        return {
            "action": "undo",
            "command_description": "Move bed-1",
            "can_undo": True,
            "can_redo": True,
        }

    def move_object(self, item_id: str, dx: float, dy: float) -> dict[str, Any]:
        self.calls.append(("move_object", {"item_id": item_id, "dx": dx, "dy": dy}))
        return {
            "item_id": item_id,
            "action": "move",
            "undo_description": "Move object",
            "x": 100.0 + dx,
            "y": 200.0 + dy,
            "children_moved": 0,
            "bed_membership_changed": False,
            "new_parent_bed_id": None,
            "moved_objects": [
                {
                    "item_id": item_id,
                    "old_x": 100.0,
                    "old_y": 200.0,
                    "new_x": 100.0 + dx,
                    "new_y": 200.0 + dy,
                }
            ],
        }

    def providers(self) -> OperationDispatcher:
        return stub_dispatcher(
            list_creatable_types=self.list_creatable_types,
            undo=self.undo,
            move_object=self.move_object,
        )


def _scripted_model(
    steps: list[tuple[str, Any]],
) -> tuple[FunctionModel, dict[str, Any]]:
    state: dict[str, Any] = {"index": 0, "visible_names": []}

    async def stream_fn(messages: Any, info: Any) -> Any:
        state["visible_names"].append([tool.name for tool in info.function_tools])
        index = state["index"]
        state["index"] += 1
        step = steps[index] if index < len(steps) else ("text", "done")
        if step[0] == "text":
            yield step[1]
        else:
            _, payload = step
            name, args, call_id = payload
            yield {
                0: DeltaToolCall(
                    name=name,
                    json_args=json.dumps(args),
                    tool_call_id=call_id,
                )
            }

    return FunctionModel(stream_function=stream_fn), state


def _tool(name: str, args: dict[str, Any], call_id: str) -> tuple[str, Any]:
    return ("tool", (name, args, call_id))


def test_offline_assistant_workflow_through_real_in_process_server() -> None:
    settings = get_settings()
    settings_before = (
        settings.agent_api_enabled,
        settings.agent_api_port,
        settings.agent_api_writes_enabled,
    )

    dispatcher = _Dispatcher()
    session_a_model, session_a_state = _scripted_model(
        [
            _tool("list_creatable_types", {}, "c-read"),
            _tool("search_tools", {"queries": ["undo"]}, "c-search"),
            _tool("undo", {}, "c-undo"),
            _tool(
                "move_object",
                {"item_id": "bed-1", "dx": 50, "dy": 0},
                "c-write",
            ),
            ("text", "All changes complete."),
        ]
    )
    session_a = AssistantSession(
        dispatcher.providers(),
        config=AssistantConfig(model="test-model", writes_enabled=True),
        model=session_a_model,
    )
    events = asyncio.run(
        session_a.run_turn("Read the plan, undo once and move bed-1.")
    )

    assert len(session_a_state["visible_names"][0]) == 20
    assert "undo" not in session_a_state["visible_names"][0]
    assert "undo" not in session_a_state["visible_names"][1]
    assert "undo" in session_a_state["visible_names"][2]

    started = [e for e in events if isinstance(e, ToolCallStartedEvent)]
    finished = [e for e in events if isinstance(e, ToolCallFinishedEvent)]
    assert [e.tool_name for e in started] == [
        "list_creatable_types",
        "search_tools",
        "undo",
        "move_object",
    ]
    assert len(finished) == 4
    assert all(e.ok for e in finished)
    assert started[0].effect == "read"
    assert started[1].effect == "read"
    assert started[1].toolset == "discovery"
    assert "undo" in finished[1].result_data["discovered_tools"][0]["name"]
    assert started[2].effect == "plan_write"
    assert finished[3].affected_item_ids == ("bed-1",)
    assert finished[3].result_data["action"] == "move"
    assert dispatcher.calls == [
        ("list_creatable_types", {}),
        ("undo", {}),
        ("move_object", {"item_id": "bed-1", "dx": 50.0, "dy": 0.0}),
    ]
    assert "".join(e.delta for e in events if isinstance(e, TextDeltaEvent)) == (
        "All changes complete."
    )
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "completed"
    assert final.final_text == "All changes complete."
    assert final.usage.tool_calls == 4

    exported = session_a.export_history_json()
    original_history = session_a.history
    assert len(original_history) >= 8

    # Reload into a fresh session: history is preserved and no tool is replayed.
    fresh_dispatcher = _Dispatcher()
    fresh_model, fresh_state = _scripted_model(
        [
            _tool(
                "move_object",
                {"item_id": "bed-1", "dx": 10, "dy": 0},
                "c-write-refused",
            ),
            ("text", "read-only answer"),
        ]
    )
    fresh = AssistantSession(
        fresh_dispatcher.providers(),
        config=AssistantConfig(model="test-model", writes_enabled=True),
        model=fresh_model,
    )
    fresh.load_history_json(exported)
    assert len(fresh.history) == len(original_history)
    assert fresh.export_history_json() == exported
    assert fresh_dispatcher.calls == []

    # Switch the loaded session to read-only without rebuilding yet: the write
    # callback must refuse the call and the stub must never be reached.
    fresh.set_writes_allowed(False)
    refused_events = asyncio.run(fresh.run_turn("Try to move it again."))
    refused = [
        e
        for e in refused_events
        if isinstance(e, ToolCallFinishedEvent) and e.tool_name == "move_object"
    ]
    assert len(refused) == 1
    assert refused[0].ok is False
    assert refused[0].error is not None
    assert READ_ONLY_ERROR_MESSAGE in refused[0].error
    assert fresh_dispatcher.calls == []
    assert fresh_state["visible_names"][0].count("move_object") == 1
    assert any(
        isinstance(part, UserPromptPart)
        and "Read the plan, undo once and move bed-1." in str(part.content)
        for message in fresh.history
        if isinstance(message, ModelRequest)
        for part in message.parts
    )

    # Rebuilding the server in read-only mode removes the write tools while
    # keeping history intact.
    history_before_rebuild = fresh.export_history_json()
    fresh.rebuild_for_write_mode(False)
    assert fresh.writes_enabled is False
    assert fresh.writes_allowed is False
    assert len(fresh.catalog.visible) == 13
    assert len(fresh.catalog.deferred) == 54
    assert "move_object" not in fresh.catalog.registrations
    assert "undo" not in fresh.catalog.registrations
    assert fresh.export_history_json() == history_before_rebuild
    assert len(asyncio.run(fresh.toolset.server.list_tools())) == 67

    # The external Agent API settings were never modified by the assistant.
    settings_after = (
        settings.agent_api_enabled,
        settings.agent_api_port,
        settings.agent_api_writes_enabled,
    )
    assert settings_after == settings_before
