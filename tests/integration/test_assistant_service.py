"""Integration tests for the Garden Assistant app wiring (ADR-092, #1283).

Exercises the real ``GardenPlannerApp`` window with a scripted PydanticAI
``FunctionModel`` through :class:`AssistantHost`: read and write turns hop to
the Qt main thread through the assistant's own bridge, writes are one undo
step, cancellation and plan switches refuse stale tools, and shutdown leaves
no ``assistant-worker`` thread alive.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from PyQt6.QtCore import QPointF, QThread
from PyQt6.QtWidgets import QApplication, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.assistant_host import AssistantHost, PlanChangedError
from open_garden_planner.app.settings import get_settings
from open_garden_planner.assistant.events import (
    RunFailedEvent,
    ToolCallFinishedEvent,
    TurnFinishedEvent,
)
from open_garden_planner.assistant.worker import WORKER_THREAD_NAME

ROOT = Path(__file__).resolve().parents[2]


def _worker_threads() -> list[threading.Thread]:
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == WORKER_THREAD_NAME and thread.is_alive()
    ]


def _main_thread() -> Any:
    app = QApplication.instance()
    assert app is not None
    return app.thread()


@pytest.fixture(autouse=True)
def _discard_on_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_k: QMessageBox.StandardButton.Discard,
    )


@pytest.fixture()
def window(qtbot: Any) -> Any:
    get_settings().show_welcome_on_startup = False
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._assistant_host.shutdown()
    win._stop_agent_api()
    win.close()


def _tool_step(name: str, args: dict[str, Any], call_id: str) -> Any:
    return ("tool", (name, args, call_id))


def _scripted_model(steps: list[Any]) -> tuple[FunctionModel, dict[str, Any]]:
    state: dict[str, Any] = {
        "index": 0,
        "threads": [],
        "visible_names": [],
        "messages": [],
    }

    async def stream_fn(messages: Any, info: Any) -> Any:
        state["messages"].append(messages)
        state["threads"].append(threading.current_thread().name)
        state["visible_names"].append([tool.name for tool in info.function_tools])
        index = state["index"]
        state["index"] += 1
        step = steps[index] if index < len(steps) else "done"
        if callable(step) and not isinstance(step, type):
            step = step()
        if isinstance(step, str):
            yield step
            return
        kind = step[0]
        if kind == "text":
            for chunk in step[1]:
                yield chunk
        elif kind == "tool":
            _, payload = step
            name, args, call_id = payload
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


def _sleeping_model(started: threading.Event) -> FunctionModel:
    async def stream_fn(messages: Any, info: Any) -> Any:
        started.set()
        await asyncio.sleep(30)
        yield "never"

    return FunctionModel(stream_function=stream_fn)


def _finished_events(events: list[Any]) -> list[TurnFinishedEvent]:
    return [event for event in events if isinstance(event, TurnFinishedEvent)]


def _wait_turn_done(
    qtbot: Any,
    host: AssistantHost,
    events: list[Any],
    *,
    count: int = 1,
    timeout: int = 15000,
) -> None:
    qtbot.waitUntil(
        lambda: host.state == "idle"
        and len(_finished_events(events)) >= count,
        timeout=timeout,
    )


def _add_bed(window: GardenPlannerApp) -> Any:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    bed = RectangleItem(
        100,
        100,
        200,
        100,
        object_type=ObjectType.RAISED_BED,
        name="Tomato Bed",
    )
    window.canvas_scene.addItem(bed)
    return bed


def _field(result: Any, name: str) -> Any:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)


def _scene_items_with_ids(window: GardenPlannerApp) -> list[Any]:
    return [
        item
        for item in window.canvas_scene.items()
        if getattr(item, "item_id", None) is not None
    ]


def test_importing_application_loads_no_assistant_runtime() -> None:
    banned = [
        "pydantic_ai",
        "pydantic_ai_harness",
        "openai",
        "anthropic",
        "google.genai",
        "fastmcp",
        "keyring",
    ]
    code = (
        "import json, sys\n"
        "import open_garden_planner.app.application\n"
        f"banned = {banned!r}\n"
        "found = sorted(m for m in sys.modules if any("
        "m == b or m.startswith(b + '.') for b in banned))\n"
        "print(json.dumps(found))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONUTF8": "1",
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


def test_read_turn_executes_on_main_thread_and_returns_plan_data(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.config.settings import active_language

    assert window.assistant_host is window._assistant_host
    assert window._agent_server is None

    bed = _add_bed(window)
    bed.setSelected(True)
    scene = window.canvas_scene
    active_layer = scene.active_layer
    assert active_layer is not None

    body_threads: list[Any] = []
    original_snapshot = window._project_manager.snapshot_dict

    def recording_snapshot(*args: Any, **kwargs: Any) -> Any:
        body_threads.append(QThread.currentThread())
        return original_snapshot(*args, **kwargs)

    monkeypatch.setattr(window._project_manager, "snapshot_dict", recording_snapshot)

    model, model_state = _scripted_model(
        [_tool_step("get_plan_summary", {}, "read-summary"), "The plan is ready."]
    )
    host = AssistantHost(window, model=model, writes_enabled=False)
    window._assistant_host = host
    events: list[Any] = []
    states: list[str] = []
    failures: list[tuple[str, bool]] = []
    event_threads: list[Any] = []
    state_threads: list[Any] = []

    def on_event(event: Any) -> None:
        event_threads.append(QThread.currentThread())
        events.append(event)

    def on_state(state: str) -> None:
        state_threads.append(QThread.currentThread())
        states.append(state)

    def on_failure(message: str, retryable: bool) -> None:
        failures.append((message, retryable))

    host.event_received.connect(on_event)
    host.state_changed.connect(on_state)
    host.turn_failed.connect(on_failure)

    context = host.sample_context()
    assert context.plan_generation == 0
    assert context.plan_name
    assert context.plan_path is None
    assert context.plan_date == window._agent_host.op_context.plan_date().isoformat()
    assert context.locale == active_language()
    assert context.display_units == "metric"
    assert context.active_layer_id == str(active_layer.id)
    assert context.active_layer_name == active_layer.name
    assert context.object_count >= 1
    assert context.selection_ids == (str(bed.item_id),)
    assert context.selection_count == 1

    assert host.send("Summarise the garden.") is True
    _wait_turn_done(qtbot, host, events)
    qtbot.waitUntil(lambda: states[-1:] == ["idle"], timeout=5000)

    assert window._agent_server is None
    assert failures == []
    assert "running" in states and states[-1] == "idle"
    assert all(thread is _main_thread() for thread in event_threads)
    assert all(thread is _main_thread() for thread in state_threads)
    assert all(name == WORKER_THREAD_NAME for name in model_state["threads"])

    assert body_threads
    assert all(thread is _main_thread() for thread in body_threads)
    finished_tools = [
        event for event in events if isinstance(event, ToolCallFinishedEvent)
    ]
    assert len(finished_tools) == 1
    assert finished_tools[0].tool_name == "get_plan_summary"
    assert finished_tools[0].ok is True
    assert _field(finished_tools[0].result_data, "bed_count") == 1
    final = _finished_events(events)[-1]
    assert final.stop_reason == "completed"
    assert final.final_text == "The plan is ready."

    host.shutdown()
    assert not _worker_threads()


def test_write_turn_runs_on_main_thread_and_is_one_undo_step(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.operations.objects as objects_ops

    bed = _add_bed(window)
    original_pos = QPointF(bed.pos())
    command_manager = window.canvas_view.command_manager
    depth_before = command_manager.undo_depth

    body_threads: list[Any] = []
    original_apply = objects_ops.apply_object_move

    def recording_apply(*args: Any, **kwargs: Any) -> Any:
        body_threads.append(QThread.currentThread())
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(objects_ops, "apply_object_move", recording_apply)

    model, _model_state = _scripted_model(
        [
            _tool_step(
                "move_object",
                {"item_id": str(bed.item_id), "dx": 50.0, "dy": 30.0},
                "move-1",
            ),
            "Moved the bed.",
        ]
    )
    host = AssistantHost(window, model=model, writes_enabled=True)
    window._assistant_host = host
    events: list[Any] = []
    states: list[str] = []
    host.event_received.connect(events.append)
    host.state_changed.connect(states.append)

    assert host.send("Move the bed 50 cm east and 30 cm south.") is True
    _wait_turn_done(qtbot, host, events)

    assert body_threads
    assert all(thread is _main_thread() for thread in body_threads)
    assert bed.pos() == original_pos + QPointF(50.0, 30.0)
    assert command_manager.undo_depth == depth_before + 1
    finished_tools = [
        event for event in events if isinstance(event, ToolCallFinishedEvent)
    ]
    assert len(finished_tools) == 1
    assert finished_tools[0].ok is True
    assert finished_tools[0].tool_name == "move_object"
    assert _finished_events(events)[-1].stop_reason == "completed"

    command_manager.undo()
    assert bed.pos() == original_pos
    assert command_manager.undo_depth == depth_before

    host.shutdown()
    assert not _worker_threads()


def test_cancel_during_in_flight_tool_stops_the_turn(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_dispatch = window._agent_host.dispatch
    started = threading.Event()
    release = threading.Event()

    def blocking_dispatch(operation: str, params: Any, **kwargs: Any) -> Any:
        started.set()
        assert release.wait(10.0)
        return original_dispatch(operation, params, **kwargs)

    monkeypatch.setattr(window._agent_host, "dispatch", blocking_dispatch)

    model, model_state = _scripted_model(
        [_tool_step("get_plan_summary", {}, "slow-read"), "must not stream"]
    )
    host = AssistantHost(window, model=model, writes_enabled=False)
    window._assistant_host = host
    events: list[Any] = []
    states: list[str] = []
    failures: list[tuple[str, bool]] = []
    host.event_received.connect(events.append)
    host.state_changed.connect(states.append)
    host.turn_failed.connect(lambda m, r: failures.append((m, r)))

    assert host.send("Summarise slowly.") is True
    qtbot.waitUntil(started.is_set, timeout=5000)
    assert host.is_busy is True
    assert host.state == "running"

    assert host.cancel() is True
    release.set()
    _wait_turn_done(qtbot, host, events)

    final = _finished_events(events)[-1]
    assert final.stop_reason == "cancelled"
    assert len(model_state["threads"]) == 1
    assert model_state["index"] == 1
    assert failures == []
    assert host.state == "idle"

    host.shutdown()
    assert not _worker_threads()


def test_plan_change_refuses_stale_tool_and_leaves_new_plan_empty(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    original_dispatch = window._agent_host.dispatch
    entered = threading.Event()
    release = threading.Event()
    captured: list[BaseException] = []

    def blocking_dispatch(operation: str, params: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(10.0)
        try:
            return original_dispatch(operation, params, **kwargs)
        except BaseException as exc:
            captured.append(exc)
            raise

    monkeypatch.setattr(window._agent_host, "dispatch", blocking_dispatch)

    model, _model_state = _scripted_model(
        [
            _tool_step(
                "move_object",
                {"item_id": str(bed.item_id), "dx": 40.0, "dy": 0.0},
                "stale-write",
            ),
            "never reached",
        ]
    )
    host = AssistantHost(window, model=model, writes_enabled=True)
    window._assistant_host = host
    events: list[Any] = []
    host.event_received.connect(events.append)

    assert host.send("Move the bed.") is True
    qtbot.waitUntil(entered.is_set, timeout=5000)
    assert host.plan_generation == 0

    window._new_project_document(width_cm=1000, height_cm=1000)
    assert host.plan_generation == 1
    assert window.assistant_host is host

    release.set()
    qtbot.waitUntil(lambda: bool(captured), timeout=5000)
    _wait_turn_done(qtbot, host, events)
    qtbot.waitUntil(lambda: host.state == "idle", timeout=5000)

    assert captured and isinstance(captured[0], PlanChangedError)
    assert _scene_items_with_ids(window) == []
    assert window.canvas_view.command_manager.undo_depth == 0
    assert window.canvas_view.command_manager.can_undo is False

    host.shutdown()
    assert not _worker_threads()


def test_concurrent_send_is_refused_while_turn_is_active(
    qtbot: Any, window: GardenPlannerApp
) -> None:
    started = threading.Event()
    release = threading.Event()

    def pause_step() -> str:
        started.set()
        assert release.wait(10.0)
        return "first done"

    model, model_state = _scripted_model([pause_step, "second done"])
    host = AssistantHost(window, model=model, writes_enabled=False)
    window._assistant_host = host
    events: list[Any] = []
    host.event_received.connect(events.append)

    try:
        assert host.send("first") is True
        qtbot.waitUntil(started.is_set, timeout=5000)
        assert host.is_busy is True
        assert host.send("refused") is False

        release.set()
        _wait_turn_done(qtbot, host, events)
        assert _finished_events(events)[-1].final_text == "first done"

        assert host.send("second") is True
        _wait_turn_done(qtbot, host, events, count=2)
        assert _finished_events(events)[-1].final_text == "second done"
        assert model_state["index"] == 2
    finally:
        release.set()
        host.shutdown()
    assert not _worker_threads()


def test_close_during_active_turn_shuts_worker_down_promptly(
    qtbot: Any, window: GardenPlannerApp
) -> None:
    started = threading.Event()
    host = AssistantHost(window, model=_sleeping_model(started), writes_enabled=False)
    window._assistant_host = host
    events: list[Any] = []
    host.event_received.connect(events.append)

    assert host.send("take your time") is True
    qtbot.waitUntil(started.is_set, timeout=5000)
    assert host.is_busy is True

    window.close()

    assert host.state == "idle"
    assert window.assistant_host is host
    assert not _worker_threads()
    assert not any(isinstance(event, RunFailedEvent) for event in events)
    host.shutdown()
    assert not _worker_threads()


def test_send_with_stale_context_is_refused(
    qtbot: Any, window: GardenPlannerApp
) -> None:
    model, model_state = _scripted_model(["must not run"])
    host = AssistantHost(window, model=model, writes_enabled=False)
    window._assistant_host = host
    context = host.sample_context()

    window._new_project_document(width_cm=1000, height_cm=1000)
    assert host.plan_generation == context.plan_generation + 1

    assert host.send("stale", context=context) is False
    assert host.state == "idle"
    assert host.is_busy is False
    assert model_state["index"] == 0
    assert host._active_turn_generation is None

    host.shutdown()
    assert not _worker_threads()


def test_losing_send_does_not_clear_winning_turn_generation(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    original_dispatch = window._agent_host.dispatch
    entered = threading.Event()
    release = threading.Event()
    captured: list[BaseException] = []

    def blocking_dispatch(operation: str, params: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(10.0)
        try:
            return original_dispatch(operation, params, **kwargs)
        except BaseException as exc:
            captured.append(exc)
            raise

    monkeypatch.setattr(window._agent_host, "dispatch", blocking_dispatch)
    model, _model_state = _scripted_model(
        [
            _tool_step(
                "move_object",
                {"item_id": str(bed.item_id), "dx": 40.0, "dy": 0.0},
                "stale-write",
            ),
            "never reached",
        ]
    )
    host = AssistantHost(window, model=model, writes_enabled=True)
    window._assistant_host = host
    events: list[Any] = []
    host.event_received.connect(events.append)

    assert host.send("Move the bed.") is True
    qtbot.waitUntil(entered.is_set, timeout=5000)

    # A losing send while the winning turn is active must not clear the
    # winning turn's generation guard.
    assert host.send("racing turn") is False
    host.on_plan_changed()
    assert host.plan_generation == 1
    release.set()
    qtbot.waitUntil(lambda: bool(captured), timeout=5000)
    _wait_turn_done(qtbot, host, events)
    assert captured and isinstance(captured[0], PlanChangedError)

    host.shutdown()
    assert not _worker_threads()


def test_close_while_tool_waits_on_main_thread_bridge_unblocks_cleanly(
    qtbot: Any, window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, _model_state = _scripted_model(
        [_tool_step("get_plan_summary", {}, "bridge-wait"), "never streamed"]
    )
    host = AssistantHost(window, model=model, writes_enabled=False)
    window._assistant_host = host
    entered = threading.Event()
    main_thread = threading.main_thread()
    original_run_on_main = host._bridge.run_on_main

    def recording_run_on_main(fn: Any, *, timeout: float = 5.0) -> Any:
        if threading.current_thread() is not main_thread:
            entered.set()
        return original_run_on_main(fn, timeout=timeout)

    monkeypatch.setattr(host._bridge, "run_on_main", recording_run_on_main)
    events: list[Any] = []
    host.event_received.connect(events.append)
    failures: list[tuple[str, bool]] = []
    host.turn_failed.connect(lambda message, retryable: failures.append((message, retryable)))

    assert host.send("wait on main") is True
    # The main thread deliberately does not process Qt events yet, so the
    # worker is parked inside MainThreadBridge.run_on_main waiting on it.
    assert entered.wait(5.0)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with host._bridge._lock:
            if host._bridge._pending:
                break
        time.sleep(0.005)
    with host._bridge._lock:
        assert host._bridge._pending

    window.close()

    assert host.state == "idle"
    assert window.assistant_host is host
    assert not _worker_threads()
    assert not any(isinstance(event, RunFailedEvent) for event in events)
    host.shutdown()
    assert not _worker_threads()


def test_recovery_load_cancels_active_assistant_turn(
    qtbot: Any,
    window: GardenPlannerApp,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _add_bed(window)
    window._project_manager.mark_dirty()
    recovery = tmp_path / "recover.ogp"
    monkeypatch.setattr(
        window._autosave_manager, "_get_autosave_path", lambda: recovery
    )
    assert window._autosave_manager.perform_autosave()
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Ok,
    )
    started = threading.Event()
    host = AssistantHost(window, model=_sleeping_model(started), writes_enabled=False)
    window._assistant_host = host
    events: list[Any] = []
    host.event_received.connect(events.append)

    assert host.send("take your time") is True
    qtbot.waitUntil(started.is_set, timeout=5000)
    before = host.plan_generation
    window._load_recovery_file(recovery)
    assert host.plan_generation == before + 1
    _wait_turn_done(qtbot, host, events)
    final = _finished_events(events)[-1]
    assert final.stop_reason == "cancelled"

    host.shutdown()
    assert not _worker_threads()


def test_closed_bridge_refuses_post_shutdown_tool_entry(
    qtbot: Any, window: GardenPlannerApp
) -> None:
    from open_garden_planner.agent_api.bridge import BridgeClosedError

    host = AssistantHost(window, writes_enabled=False)
    window._assistant_host = host
    host.shutdown()

    errors: list[BaseException] = []

    def try_hop() -> None:
        try:
            host._bridge.run_on_main(lambda: "should not run")
        except BaseException as exc:
            errors.append(exc)

    probe = threading.Thread(target=try_hop)
    probe.start()
    probe.join(timeout=5.0)
    assert not probe.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], BridgeClosedError)
    assert not _worker_threads()
