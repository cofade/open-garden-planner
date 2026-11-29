"""#736 on the real engine — render tier (``OGP_RENDER3D=1``; it opens windows).

1. **While only the plan is shown** an agent's ``render_3d_view`` starts an engine in a
   window nobody sees, answers once it is built, changes nothing the owner sees (mode,
   pane, camera, clock, undo, the windows on the desktop), and the engine goes after its
   warm time; the owner's next 3D view is built as always.
2. **An agent's own camera has its own plant detail, upgrade only**: measured as the issue
   did, against the view moved to that camera (before #736: a mean of 2.27 to 17 levels
   on a close camera far from the view).

    OGP_RENDER3D=1 venv/Scripts/python.exe -m pytest -n 0 tests/integration/test_agent_render_while_planned_render.py
"""

from __future__ import annotations

from pathlib import Path

from tests.integration.quick3d_render_support import render_alone, render_tier
from tests.integration.test_directors_cut_render import drive

pytestmark = render_tier

#: How far the agent's close picture may lie from the view moved to its camera, levels:
#: the same detail and the same frame, the wind at rest.
SAME_DETAIL_MEAN = 0.5


@render_alone("asserts the longest GUI stall in ms and a bounded teardown")
def test_an_agent_gets_pictures_while_the_owner_sees_only_the_plan(tmp_path: Path) -> None:
    result = drive(tmp_path, "agent_unseen")
    assert not result["host_before"]
    assert "warming_up" in result["refusals"], "the first call starts the build"
    # the owner is told in the status bar while it starts, and the notice goes with the picture
    assert result["notices"][0].startswith("An AI assistant is preparing")
    assert result["notices"][-1] == ""
    # (a newer message - the Agent API's own line - may stand there; never the notice)
    assert not result["status_after_picture"].startswith("An AI assistant is preparing")
    # #736 follow-up: the unseen window holds Qt's update requests while a frame is in flight
    # (``_UnseenPacer``): the longest GUI stall is the window's first exposure, not the
    # first full-scene frame (measured 2.0-2.5 s, from 6.9-9.4 s without it)
    assert result["longest_gui_stall_ms"] < 4000.0, result["longest_gui_stall_ms"]
    assert result["picture"]["w"] == 640 and result["picture"]["std"] > 2.0
    assert result["unseen"] and result["mode_kept"] and result["pane_hidden"]
    assert result["camera_kept"] and result["clock_kept"] and result["undo_kept"]
    assert result["tab_kept"] and result["windows_kept"]
    assert result["other"] is not None and result["other"][0] == 1024
    assert result["camera_kept_after_other"]
    assert result["last"] == 320
    assert result["torn_down_s"] is not None, "the warm engine goes"
    assert result["state_after"] == "not_started" and result["mode_after"] == "plan"
    assert result["owner_settled_s"] is not None and not result["owner_unseen"]


def test_an_agents_close_camera_has_its_own_plant_detail(tmp_path: Path) -> None:
    result = drive(tmp_path, "agent_detail")
    assert result["finer_for_the_agent"] > 0 and result["coarser_for_the_agent"] == 0
    assert result["agent_has_its_cameras_detail"]
    assert result["after_the_picture_the_view_decides"], result
    assert result["coarse_vs_view_there"]["mean"] > result["agent_vs_view_there"]["mean"]
    assert result["agent_vs_view_there"]["mean"] <= SAME_DETAIL_MEAN, result
    assert result["after_it_the_camera_decides"], result
