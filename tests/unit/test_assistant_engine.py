"""Unit tests for the Garden Assistant engine (#1282)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from open_garden_planner.agent_api.providers import OperationDispatcher, stub_dispatcher
from open_garden_planner.assistant.config import AssistantConfig, SecretKey, TurnContext
from open_garden_planner.assistant.engine import (
    AssistantSession,
    _is_retryable_error,
    _stringify_content,
    _usage_from_run_usage,
)
from open_garden_planner.assistant.events import (
    AssistantUsage,
    RunFailedEvent,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnFinishedEvent,
    decode_json_container,
)
from open_garden_planner.assistant.toolset import READ_ONLY_ERROR_MESSAGE


def _move_result(item_id: str, dx: float, dy: float) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "action": "move",
        "undo_description": "Move object",
        "x": 10.0 + dx,
        "y": 20.0 + dy,
        "children_moved": 0,
        "bed_membership_changed": False,
        "new_parent_bed_id": None,
        "moved_objects": [
            {
                "item_id": item_id,
                "old_x": 10.0,
                "old_y": 20.0,
                "new_x": 10.0 + dx,
                "new_y": 20.0 + dy,
            }
        ],
    }


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def list_creatable_types(self) -> list[dict[str, Any]]:
        self.calls.append(("list_creatable_types", {}))
        return [{"type": "bed", "geometry": "rectangle"}]

    def get_geometry(self, item_id: str) -> dict[str, Any]:
        self.calls.append(("get_geometry", {"item_id": item_id}))
        return {
            "item_id": item_id,
            "type": "circle",
            "center_x_cm": 10.0,
            "center_y_cm": 20.0,
        }

    def move_object(self, item_id: str, dx: float, dy: float) -> dict[str, Any]:
        self.calls.append(
            ("move_object", {"item_id": item_id, "dx": dx, "dy": dy})
        )
        return _move_result(item_id, dx, dy)

    def undo(self) -> dict[str, Any]:
        self.calls.append(("undo", {}))
        return {
            "action": "undo",
            "command_description": "Move object",
            "can_undo": True,
            "can_redo": True,
        }


def _providers(recorder: Recorder | None = None) -> OperationDispatcher:
    rec = recorder or Recorder()
    return stub_dispatcher(
        list_creatable_types=rec.list_creatable_types,
        get_geometry=rec.get_geometry,
        move_object=rec.move_object,
        undo=rec.undo,
    )


Step = (
    str
    | tuple[str, list[str]]
    | tuple[str, str, dict[str, Any], str]
    | BaseException
    | Callable[[], Any]
)


def _scripted_model(
    steps: Sequence[Step],
) -> tuple[FunctionModel, dict[str, Any]]:
    state: dict[str, Any] = {
        "index": 0,
        "visible_names": [],
        "messages": [],
        "instructions": [],
    }

    async def stream_fn(messages: Any, info: Any) -> Any:
        state["messages"].append(messages)
        state["instructions"].append(getattr(info, "instructions", None))
        state["visible_names"].append([tool.name for tool in info.function_tools])
        index = state["index"]
        state["index"] += 1
        step: Any = steps[index] if index < len(steps) else "done"
        if callable(step) and not isinstance(step, type):
            step = step()
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, str):
            yield step
            return
        kind = step[0]
        if kind == "text":
            for chunk in step[1]:
                yield chunk
        elif kind == "tool":
            _, name, args, call_id = step
            yield {
                0: DeltaToolCall(
                    name=name,
                    json_args=json.dumps(args),
                    tool_call_id=call_id,
                )
            }
        else:  # pragma: no cover - test helper misuse
            raise AssertionError(f"unknown step {step!r}")

    return FunctionModel(stream_function=stream_fn), state


def _tool_step(
    name: str,
    args: dict[str, Any] | None = None,
    call_id: str | None = None,
) -> tuple[str, str, dict[str, Any], str]:
    return ("tool", name, args or {}, call_id or f"call-{name}")


def _texts(events: Sequence[Any]) -> str:
    return "".join(event.delta for event in events if isinstance(event, TextDeltaEvent))


def test_streaming_text_deltas_and_exact_event_order() -> None:
    model, state = _scripted_model([("text", ["Hello ", "wide ", "world!"])])
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
    )
    context = TurnContext(
        plan_name="Backyard",
        plan_date="2026-12-23",
        display_units="imperial",
        active_layer_name="Vegetable beds",
        object_count=7,
        selection_count=2,
    )
    callback_events: list[Any] = []
    events = asyncio.run(
        session.run_turn("hi", context=context, on_event=callback_events.append)
    )
    assert [type(event) for event in events] == [
        TextDeltaEvent,
        TextDeltaEvent,
        TextDeltaEvent,
        TurnFinishedEvent,
    ]
    assert events[0] == TextDeltaEvent(delta="Hello ")
    # The first chunk comes from PartStartEvent and must not be dropped.
    assert events[0].delta == "Hello "
    assert [event.delta for event in events[:3]] == ["Hello ", "wide ", "world!"]
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.final_text == "Hello wide world!"
    assert final.stop_reason == "completed"
    assert final.usage.requests == 1
    assert final.usage.tool_calls == 0
    assert final.usage.input_tokens > 0
    assert final.usage.output_tokens > 0
    assert final.usage.total_tokens >= final.usage.input_tokens
    assert callback_events == events
    assert recorder.calls == []
    assert len(session.history) == 2
    copy = session.history
    copy.append("not internal")
    assert len(session.history) == 2

    # Plan context was sent as user-role data, not system instructions.
    first_request = state["messages"][0][0]
    assert isinstance(first_request, ModelRequest)
    user_part = first_request.parts[0]
    assert isinstance(user_part, UserPromptPart)
    assert "Backyard" in str(user_part.content)
    assert "Vegetable beds" in str(user_part.content)
    instructions = state["instructions"][0] or ""
    assert "Backyard" not in instructions
    assert "Vegetable beds" not in instructions


def test_read_tool_call_through_real_server() -> None:
    model, _state = _scripted_model(
        [_tool_step("get_geometry", {"item_id": "plant-7"}, "read-1"), "ready"]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=False,
    )
    events = asyncio.run(session.run_turn("where is plant-7?"))
    assert isinstance(events[0], ToolCallStartedEvent)
    assert events[0].call_id == "read-1"
    assert events[0].tool_name == "get_geometry"
    assert events[0].args == {"item_id": "plant-7"}
    assert events[0].effect == "read"
    assert events[0].toolset == "cad"
    assert isinstance(events[1], ToolCallFinishedEvent)
    assert events[1].call_id == "read-1"
    assert events[1].tool_name == "get_geometry"
    assert events[1].ok is True
    assert events[1].error is None
    assert events[1].affected_item_ids == ("plant-7",)
    assert events[1].result_data["item_id"] == "plant-7"
    assert events[1].summary.startswith("get_geometry:")
    assert isinstance(events[2], TextDeltaEvent)
    assert events[2].delta == "ready"
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "completed"
    assert final.final_text == "ready"
    assert final.usage.tool_calls == 1
    assert final.usage.requests == 2
    assert recorder.calls == [("get_geometry", {"item_id": "plant-7"})]


def test_write_tool_call_reaches_stub_dispatcher() -> None:
    model, _state = _scripted_model(
        [
            _tool_step(
                "move_object",
                {"item_id": "bed-1", "dx": 50, "dy": 0},
                "write-1",
            ),
            "moved",
        ]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=True,
    )
    events = asyncio.run(session.run_turn("move the bed east"))
    started = events[0]
    assert isinstance(started, ToolCallStartedEvent)
    assert started.effect == "plan_write"
    assert started.toolset == "core"
    finished = events[1]
    assert isinstance(finished, ToolCallFinishedEvent)
    assert finished.ok is True
    assert finished.affected_item_ids == ("bed-1",)
    assert finished.result_data["action"] == "move"
    assert finished.error is None
    assert recorder.calls == [
        ("move_object", {"item_id": "bed-1", "dx": 50.0, "dy": 0.0})
    ]
    assert isinstance(events[-1], TurnFinishedEvent)
    assert events[-1].stop_reason == "completed"


def test_write_tool_absent_when_writes_disabled() -> None:
    model, state = _scripted_model(
        [
            _tool_step(
                "move_object",
                {"item_id": "bed-1", "dx": 50, "dy": 0},
                "write-off",
            ),
            "after",
        ]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=False,
    )
    events = asyncio.run(session.run_turn("move the bed"))
    assert recorder.calls == []
    finished = [
        event
        for event in events
        if isinstance(event, ToolCallFinishedEvent)
        and event.tool_name == "move_object"
    ]
    assert len(finished) == 1
    assert finished[0].ok is False
    assert "move_object" not in session.catalog.registrations
    assert len(state["visible_names"][0]) == 14
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "completed"


def test_set_writes_allowed_mid_session_refuses_write() -> None:
    model, _state = _scripted_model(
        [
            "hello",
            _tool_step(
                "move_object",
                {"item_id": "bed-1", "dx": 50, "dy": 0},
                "blocked",
            ),
            "refused",
        ]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model", writes_enabled=True),
        model=model,
    )
    first = asyncio.run(session.run_turn("hi"))
    assert isinstance(first[-1], TurnFinishedEvent)
    assert session.toolset.writes_allowed is True
    session.set_writes_allowed(False)
    assert session.toolset.writes_allowed is False
    events = asyncio.run(session.run_turn("move the bed"))
    finished = [
        event
        for event in events
        if isinstance(event, ToolCallFinishedEvent)
    ]
    assert len(finished) == 1
    assert finished[0].ok is False
    assert finished[0].error is not None
    assert READ_ONLY_ERROR_MESSAGE in finished[0].error
    assert READ_ONLY_ERROR_MESSAGE in finished[0].summary
    assert finished[0].affected_item_ids == ()
    assert recorder.calls == []
    assert _texts(events) == "refused"
    assert isinstance(events[-1], TurnFinishedEvent)
    assert events[-1].stop_reason == "completed"


def test_set_writes_allowed_before_initialization_is_applied() -> None:
    model, _state = _scripted_model(["ok"])
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(model="test-model", writes_enabled=True),
        model=model,
    )
    session.set_writes_allowed(False)
    assert session.writes_allowed is False
    session.ensure_initialized()
    assert session.toolset.writes_allowed is False
    session.set_writes_allowed(True)
    assert session.toolset.writes_allowed is True
    assert session.catalog.visible
    assert session.toolset.registration_for("move_object") is not None


def test_deferred_tool_discovery_flow() -> None:
    model, state = _scripted_model(
        [
            _tool_step("search_tools", {"queries": ["undo"]}, "search-1"),
            _tool_step("undo", {}, "undo-1"),
            "done",
        ]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=True,
    )
    events = asyncio.run(session.run_turn("undo the last change"))
    first_visible = state["visible_names"][0]
    assert len(first_visible) == 20
    assert "undo" not in first_visible
    assert "search_tools" in first_visible
    second_visible = state["visible_names"][1]
    assert len(second_visible) == 30
    assert "undo" in second_visible

    search_started = events[0]
    assert isinstance(search_started, ToolCallStartedEvent)
    assert search_started.tool_name == "search_tools"
    assert search_started.effect == "read"
    assert search_started.toolset == "discovery"
    search_finished = events[1]
    assert isinstance(search_finished, ToolCallFinishedEvent)
    assert search_finished.tool_name == "search_tools"
    assert search_finished.ok is True
    assert "undo" in search_finished.result_data["discovered_tools"][0]["name"]
    undo_started = events[2]
    assert isinstance(undo_started, ToolCallStartedEvent)
    assert undo_started.tool_name == "undo"
    assert undo_started.effect == "plan_write"
    assert undo_started.toolset == "core"
    undo_finished = events[3]
    assert isinstance(undo_finished, ToolCallFinishedEvent)
    assert undo_finished.tool_name == "undo"
    assert undo_finished.ok is True
    assert recorder.calls == [("undo", {})]
    assert _texts(events) == "done"


def test_usage_limit_produces_usage_limit_turn_finished() -> None:
    model, _state = _scripted_model(
        [_tool_step("list_creatable_types", {}, "read-1"), "never streamed"]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(
            model="test-model", request_limit=1, writes_enabled=True
        ),
        model=model,
    )
    events = asyncio.run(session.run_turn("list types"))
    assert isinstance(events[0], ToolCallStartedEvent)
    assert isinstance(events[1], ToolCallFinishedEvent)
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "usage_limit"
    assert final.final_text == ""
    assert not any(isinstance(event, TextDeltaEvent) for event in events)
    assert recorder.calls == [("list_creatable_types", {})]
    assert session.history == []


def test_cancellation_during_in_flight_slow_tool_preserves_history() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_types() -> list[dict[str, Any]]:
        started.set()
        release.wait(10)
        return [{"type": "bed"}]

    providers = stub_dispatcher(list_creatable_types=slow_types)
    model, _state = _scripted_model(
        [
            "first turn",
            _tool_step("list_creatable_types", {}, "slow-1"),
            "never streamed",
        ]
    )
    session = AssistantSession(
        providers,
        config=AssistantConfig(model="test-model"),
        model=model,
    )

    async def scenario() -> list[Any]:
        first = await session.run_turn("hello")
        assert isinstance(first[-1], TurnFinishedEvent)
        assert first[-1].stop_reason == "completed"
        history_before = session.export_history_json()

        task = asyncio.create_task(session.run_turn("second"))
        await asyncio.to_thread(started.wait, 5)
        assert started.is_set()
        assert session.cancel() is True
        release.set()
        second = await task
        assert session.export_history_json() == history_before
        assert session.cancel() is False
        return second

    events = asyncio.run(scenario())
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "cancelled"
    assert not any(
        isinstance(event, TurnFinishedEvent)
        and event.stop_reason == "completed"
        for event in events
    )


def test_cancelling_outer_task_stops_inner_turn_and_preserves_history() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_types() -> list[dict[str, Any]]:
        started.set()
        release.wait(10)
        return [{"type": "bed"}]

    providers = stub_dispatcher(list_creatable_types=slow_types)
    model, state = _scripted_model(
        [
            "first turn",
            _tool_step("list_creatable_types", {}, "slow-1"),
            "never streamed",
        ]
    )
    session = AssistantSession(
        providers,
        config=AssistantConfig(model="test-model"),
        model=model,
    )

    async def scenario() -> list[Any]:
        first = await session.run_turn("hello")
        assert isinstance(first[-1], TurnFinishedEvent)
        assert first[-1].stop_reason == "completed"
        history_before = session.export_history_json()

        outer = asyncio.create_task(session.run_turn("second"))
        await asyncio.to_thread(started.wait, 5)
        assert started.is_set()
        outer.cancel()
        release.set()
        events = await outer
        assert session._active_task is None
        assert [
            task
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task()
        ] == []
        assert session.export_history_json() == history_before
        assert session.cancel() is False
        return events

    events = asyncio.run(scenario())
    final = events[-1]
    assert isinstance(final, TurnFinishedEvent)
    assert final.stop_reason == "cancelled"
    assert sum(isinstance(event, TurnFinishedEvent) for event in events) == 1
    assert _texts(events) == ""
    assert state["index"] == 2


def test_cancel_when_idle_returns_false() -> None:
    model, _state = _scripted_model(["ok"])
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(model="test-model"),
        model=model,
    )
    assert session.cancel() is False


def test_history_json_round_trip_preserves_messages() -> None:
    model, _state = _scripted_model(
        [_tool_step("get_geometry", {"item_id": "plant-7"}, "g-1"), "done"]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=False,
    )
    asyncio.run(session.run_turn("remember this"))
    raw = session.export_history_json()
    assert isinstance(raw, bytes)
    original_len = len(session.history)
    assert original_len >= 4

    other_model, _other_state = _scripted_model(["unused"])
    fresh = AssistantSession(
        _providers(),
        config=AssistantConfig(model="test-model"),
        model=other_model,
    )
    fresh.load_history_json(raw)
    assert len(fresh.history) == original_len
    assert fresh.export_history_json() == raw

    messages = fresh.history
    requests = [m for m in messages if isinstance(m, ModelRequest)]
    responses = [m for m in messages if isinstance(m, ModelResponse)]
    assert any(
        isinstance(part, UserPromptPart) and "remember this" in str(part.content)
        for request in requests
        for part in request.parts
    )
    assert any(
        isinstance(part, ToolCallPart) and part.tool_name == "get_geometry"
        for response in responses
        for part in response.parts
    )
    assert any(
        isinstance(part, ToolReturnPart)
        and isinstance(part.content, dict)
        and part.content.get("item_id") == "plant-7"
        for request in requests
        for part in request.parts
    )
    assert any(
        isinstance(part, TextPart) and part.content == "done"
        for response in responses
        for part in response.parts
    )

    fresh.clear_history()
    assert fresh.history == []
    fresh.load_history_json(raw.decode("utf-8"))
    assert len(fresh.history) == original_len

    with pytest.raises(ValidationError):
        fresh.load_history_json(b"not-json")
    assert len(fresh.history) == original_len


def test_rebuild_for_write_mode_switches_modes_and_keeps_history() -> None:
    model, state = _scripted_model(
        [
            _tool_step("list_creatable_types", {}, "r-1"),
            "read done",
            _tool_step(
                "move_object",
                {"item_id": "bed-1", "dx": 5, "dy": 0},
                "w-1",
            ),
            "write done",
            _tool_step(
                "move_object",
                {"item_id": "bed-1", "dx": 5, "dy": 0},
                "w-2",
            ),
            "readonly done",
        ]
    )
    recorder = Recorder()
    session = AssistantSession(
        _providers(recorder),
        config=AssistantConfig(model="test-model"),
        model=model,
        writes_enabled=False,
    )
    first = asyncio.run(session.run_turn("read"))
    assert isinstance(first[-1], TurnFinishedEvent)
    assert first[-1].stop_reason == "completed"
    history_after_read = session.export_history_json()
    assert len(state["visible_names"][0]) == 14

    session.rebuild_for_write_mode(True)
    assert session.writes_enabled is True
    assert session.writes_allowed is True
    assert len(session.catalog.visible) == 19
    assert len(session.catalog.deferred) == 222
    assert session.export_history_json() == history_after_read

    second = asyncio.run(session.run_turn("write"))
    assert isinstance(second[-1], TurnFinishedEvent)
    assert second[-1].stop_reason == "completed"
    assert recorder.calls == [
        ("list_creatable_types", {}),
        ("move_object", {"item_id": "bed-1", "dx": 5.0, "dy": 0.0}),
    ]
    history_after_write = session.export_history_json()
    assert len(state["visible_names"][2]) == 20

    session.rebuild_for_write_mode(False)
    assert session.writes_enabled is False
    assert session.writes_allowed is False
    assert len(session.catalog.visible) == 13
    assert len(session.catalog.deferred) == 54
    assert session.export_history_json() == history_after_write

    third = asyncio.run(session.run_turn("try write"))
    assert isinstance(third[-1], TurnFinishedEvent)
    assert third[-1].stop_reason == "completed"
    assert len(recorder.calls) == 2
    failed = [
        e
        for e in third
        if isinstance(e, ToolCallFinishedEvent) and e.tool_name == "move_object"
    ]
    assert len(failed) == 1 and failed[0].ok is False
    assert len(state["visible_names"][4]) == 14


def test_secret_scrubbing_on_run_failed_event() -> None:
    secret = "sk-secret-value-123"
    model, _state = _scripted_model(
        [RuntimeError(f"provider rejected key {secret} for request")]
    )
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(
            provider="openai",
            model="gpt-5",
            api_key=SecretKey(secret),
        ),
        model=model,
    )
    events = asyncio.run(session.run_turn("hi"))
    assert len(events) == 1
    failed = events[0]
    assert isinstance(failed, RunFailedEvent)
    assert secret not in failed.message
    assert "***" in failed.message
    assert failed.error_code == "RuntimeError"
    assert failed.retryable is False


@pytest.mark.parametrize(
    "error,retryable,error_code",
    [
        (TimeoutError("timed out waiting for provider"), True, "TimeoutError"),
        (ConnectionError("connection reset"), True, "ConnectionError"),
        (ValueError("bad validation"), False, "ValueError"),
        (RuntimeError("rate limit exceeded 429"), True, "RuntimeError"),
        (RuntimeError("authentication failed"), False, "RuntimeError"),
    ],
)
def test_run_failed_retryable_classification(
    error: BaseException, retryable: bool, error_code: str
) -> None:
    model, _state = _scripted_model([error])
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(model="test-model"),
        model=model,
    )
    events = asyncio.run(session.run_turn("hi"))
    failed = events[-1]
    assert isinstance(failed, RunFailedEvent)
    assert failed.retryable is retryable
    assert failed.error_code == error_code
    assert failed.message


def test_resolved_api_key_is_scrubbed_from_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-resolved-secret-987"
    model, _state = _scripted_model(
        [RuntimeError(f"failed with {secret}")]
    )

    def fake_build_model(
        config: Any,
        *,
        resolve_api_key: Callable[[Any], str | None] | None = None,
    ) -> Any:
        assert resolve_api_key is not None
        assert resolve_api_key(config) == secret
        return model

    monkeypatch.setattr(
        "open_garden_planner.assistant.engine.build_model", fake_build_model
    )
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(provider="openai", model="gpt-5"),
        resolve_api_key=lambda _config: secret,
    )
    events = asyncio.run(session.run_turn("hi"))
    failed = events[-1]
    assert isinstance(failed, RunFailedEvent)
    assert secret not in failed.message
    assert "***" in failed.message


def test_concurrent_run_turn_raises_runtime_error() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_types() -> list[dict[str, Any]]:
        started.set()
        release.wait(10)
        return [{"type": "bed"}]

    providers = stub_dispatcher(list_creatable_types=slow_types)
    model, _state = _scripted_model(
        [_tool_step("list_creatable_types", {}, "slow-1"), "done"]
    )
    session = AssistantSession(
        providers,
        config=AssistantConfig(model="test-model"),
        model=model,
    )

    async def scenario() -> list[Any]:
        task = asyncio.create_task(session.run_turn("first"))
        await asyncio.to_thread(started.wait, 5)
        with pytest.raises(RuntimeError, match="already running"):
            await session.run_turn("second")
        release.set()
        return await task

    events = asyncio.run(scenario())
    assert isinstance(events[-1], TurnFinishedEvent)
    assert events[-1].stop_reason == "completed"


def test_session_builds_real_local_model_without_network() -> None:
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(
            provider="openai-compatible",
            model="local-model",
            base_url="http://localhost:11434/v1",
        ),
    )
    session.ensure_initialized()
    assert session._agent is not None
    assert session.writes_enabled is False
    assert len(session.catalog.visible) == 13


def test_session_without_config_defaults_to_read_only() -> None:
    model, _state = _scripted_model(["ok"])
    session = AssistantSession(_providers(), model=model)
    assert session.writes_enabled is False
    assert session._config.provider == "openai"
    asyncio.run(session.run_turn("hi"))
    assert session.toolset.writes_enabled is False


def test_engine_helper_edge_cases() -> None:
    assert decode_json_container('{"item_id": "a"}') == {"item_id": "a"}
    assert decode_json_container('[{"item_id": "a"}]') == [{"item_id": "a"}]
    assert decode_json_container("[not json") == "[not json"
    assert decode_json_container("plain") == "plain"
    assert decode_json_container(None) is None

    assert _stringify_content("text") == "text"
    assert _stringify_content(None) == ""
    assert _stringify_content({"a": 1}) == '{"a": 1}'
    cyclic: list[Any] = []
    cyclic.append(cyclic)
    assert _stringify_content(cyclic) == str(cyclic)

    assert _usage_from_run_usage(None) == AssistantUsage()

    class FakeUsage:
        requests = 2
        tool_calls = 1
        input_tokens = 10
        output_tokens = 5

        def total_tokens(self) -> int:
            return 15

    usage = _usage_from_run_usage(FakeUsage())
    assert usage == AssistantUsage(2, 1, 10, 5, 15)
    assert _is_retryable_error(TimeoutError()) is True
    assert _is_retryable_error(ValueError("nope")) is False


def test_initialization_failure_emits_scrubbed_run_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-init-secret-555"

    def failing_build_model(config: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"could not create provider with {secret}")

    monkeypatch.setattr(
        "open_garden_planner.assistant.engine.build_model", failing_build_model
    )
    session = AssistantSession(
        _providers(),
        config=AssistantConfig(
            provider="openai", model="gpt-5", api_key=SecretKey(secret)
        ),
    )
    events = asyncio.run(session.run_turn("hello"))
    failed = events[-1]
    assert isinstance(failed, RunFailedEvent)
    assert secret not in failed.message
    assert "***" in failed.message
    assert failed.error_code == "RuntimeError"
    assert failed.retryable is False
