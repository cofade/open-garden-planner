"""#736: ``render_3d_view``'s provider waits for a view that is warming up — on its own
worker thread, in short main-thread hops — for at most ``AGENT_BUILD_WAIT_S``.

The ``render_3d`` operation through the dispatcher (``AgentHost.dispatch``) against a
stand-in capture coordinator and the real main-thread bridge: a worker thread calls it
as the MCP server does, the GUI thread keeps running its event loop meanwhile.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.agent_api.bridge import MainThreadBridge
from open_garden_planner.app import agent_host as agent_host_module
from open_garden_planner.app.agent_host import AgentHost
from open_garden_planner.ui.view3d.workspace_capture import CaptureRefused
from tests.operation_calls import call_op


class Coordinator:
    """Refuses ``code`` the first ``refusals`` times, then answers."""

    def __init__(self, refusals: int, code: str = "warming_up") -> None:
        self.refusals, self.code = refusals, code
        self.calls: list[float] = []
        self.threads: set[int] = set()

    def agent_picture(self, size: tuple[int, int], shot: Any = None) -> dict[str, Any]:
        self.calls.append(time.monotonic())
        self.threads.add(threading.get_ident())
        if len(self.calls) <= self.refusals:
            raise CaptureRefused(self.code)
        return {"png_bytes": b"\x89PNG", "image_width_px": size[0]}


def _provider(qtbot: Any, coordinator: Coordinator) -> tuple[AgentHost, MainThreadBridge]:
    bridge = MainThreadBridge()
    window = SimpleNamespace(_agent_bridge=bridge,
                             _workspace=SimpleNamespace(capture=coordinator))
    return AgentHost(window), bridge  # type: ignore[arg-type]


def _call_from_a_worker(qtbot: Any, host: AgentHost) -> dict[str, Any]:
    outcome: dict[str, Any] = {}

    def run() -> None:
        started = time.monotonic()
        try:
            outcome["answer"] = call_op(host, "render_3d", camera=None, size=(320, 180))
        except CaptureRefused as refused:
            outcome["refused"] = refused.code
        outcome["seconds"] = time.monotonic() - started

    worker = threading.Thread(target=run)
    worker.start()
    qtbot.waitUntil(lambda: "seconds" in outcome, timeout=20000)
    worker.join()
    return outcome


def test_a_view_that_is_built_meanwhile_answers_the_same_call(qtbot: Any,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_host_module, "AGENT_POLL_S", 0.05)
    coordinator = Coordinator(refusals=3)
    host, _bridge = _provider(qtbot, coordinator)
    outcome = _call_from_a_worker(qtbot, host)
    assert outcome["answer"]["image_width_px"] == 320
    assert len(coordinator.calls) == 4
    assert coordinator.threads == {threading.main_thread().ident}, "every ask on the GUI thread"


def test_the_wait_is_bounded_and_then_the_refusal_goes_out(qtbot: Any,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_host_module, "AGENT_POLL_S", 0.05)
    monkeypatch.setattr(agent_host_module, "AGENT_BUILD_WAIT_S", 0.5)
    coordinator = Coordinator(refusals=10_000)
    host, _bridge = _provider(qtbot, coordinator)
    outcome = _call_from_a_worker(qtbot, host)
    assert outcome["refused"] == "warming_up"
    assert 0.5 <= outcome["seconds"] < 2.0


@pytest.mark.parametrize("code", ["recording", "unavailable", "memory", "device_lost", "hidden_view"])
def test_any_other_refusal_goes_out_at_once(qtbot: Any, code: str) -> None:
    coordinator = Coordinator(refusals=10_000, code=code)
    host, _bridge = _provider(qtbot, coordinator)
    outcome = _call_from_a_worker(qtbot, host)
    assert outcome["refused"] == code and len(coordinator.calls) == 1
    assert outcome["seconds"] < 1.0
