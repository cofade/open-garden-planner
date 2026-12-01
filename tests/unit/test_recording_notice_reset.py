"""The recording notice forgets a finished run (#835 review r3).

When a run ends, the notice drops everything it kept about it: the refused Cancel's
reason, the frame it was said at and the frames done. A frame count left from the last
run would decide when the NEXT run's refusal reason is cleared.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from open_garden_planner.ui.view3d.workspace_recording import RecordingNotice


def _capture(recording: bool, done: int = 0) -> Any:
    return SimpleNamespace(
        recording_file="tour.mp4" if recording else "",
        tour_progress=(done, 100) if recording else None,
        tour_finishing=False, tour_paused=False, held_reading=lambda: None,
    )


def test_a_finished_run_leaves_nothing_for_the_next(qtbot: Any) -> None:
    notice = RecordingNotice()
    qtbot.addWidget(notice)
    notice.refresh(_capture(True, done=42))
    notice.say_refused("too_late")
    assert notice._done == 42 and notice._problem_at == 42
    notice.refresh(_capture(False))
    assert notice._done == 0
    assert notice._problem == "" and notice._problem_at is None
