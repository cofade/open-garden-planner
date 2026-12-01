"""The real window's half of the 3D remote control's render tier (#835) — not a test module.

``test_agent_3d_control_render.py`` starts this file with a real window system. It drives
the app's real workspace, on the real Qt Quick 3D engine, through the operations the agent's
tools run (``AgentHost.run_operation``), and writes raw answers to ``result.json`` (a photo
and a video beside it); the test judges.

    python tests/integration/view3d_control_driver.py --out <dir> --scenario control

``control``   Plan only -> ``set_workspace_mode`` split -> the engine runs; one analysis
              switch; a 1080p photo; a three-second orbit into an MP4 (the call returns at
              once; ``get_3d_state`` follows it), read back with Qt.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
if __name__ == "__main__":  # run as a script: make this checkout's code importable
    for entry in (str(REPO / "src"), str(REPO / "scripts"), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    import script_isolation

    script_isolation.isolate_profile()

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

#: How long the call that STARTS a recording may take: it must not wait for the recording.
RETURN_AT_ONCE_S = 5.0


def read_photo(path: Path) -> dict[str, Any]:
    """The saved photo as read back: its pixel size, and whether it is one flat colour.

    ``image_rgba`` keeps the converted copy alive while it reads the bits. A chained
    ``image.convertToFormat(...).constBits().asstring(...)`` read a temporary QImage that
    was already freed - an access violation on a 1080p photo, which killed the driver
    before ``result.json`` (#835; ``tests/unit/test_view3d_control_driver.py``)."""
    from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba

    image = QImage(str(path))
    if image.isNull():
        return {"size": [0, 0], "flat": True}
    return {"size": [image.width(), image.height()],
            "flat": bool(image_rgba(image)[..., :3].std() < 1.0)}


def scenario_control(out: Path) -> dict[str, Any]:
    from tests.integration.view3d_capture_driver import (
        main_window_on_plan,
        pump,
        read_video,
        settled,
        wait_until,
    )

    window, workspace = main_window_on_plan(in_3d=False)   # the owner sees only the plan
    host = window._agent_host
    try:
        result: dict[str, Any] = {}
        before = host.run_operation("get_3d_state")
        result["before"] = {key: before[key] for key in ("mode", "engine_state", "blocker")}
        window._tab_widget.setCurrentIndex(window._tab_widget.count() - 1)
        answer = host.run_operation("set_workspace_mode", mode="split")
        result["mode"] = answer["mode"]
        result["tab_after_switch"] = window._tab_widget.currentIndex()
        result["settled"] = settled(workspace, 180.0) is not None
        running = host.run_operation("get_3d_state")
        result["running"] = {key: running[key] for key in ("engine_state", "picture_ready", "mode")}

        host.run_operation("set_3d_analysis", ground_overlay="shadows")
        result["overlay"] = host.run_operation("get_3d_state")["ground_overlay"]
        result["overlay_in_engine"] = workspace.analysis.drape_mode.value
        result["settled_again"] = settled(workspace, 120.0) is not None

        photo_path = out / "photo.png"
        photo = host.run_operation("save_3d_photo", file_path=str(photo_path), size="1080p")
        result["photo"] = {**read_photo(photo_path),
                           "reported": [photo["width_px"], photo["height_px"]]}

        result["settled_for_tour"] = settled(workspace, 120.0) is not None
        tour_path = out / "tour.mp4"
        asked = time.monotonic()
        started = host.run_operation(
            "record_3d_tour", file_path=str(tour_path), format="mp4", motion="orbit",
            duration_s=3.0, fps=30, size="1280x720")
        result["returned_at_once"] = (time.monotonic() - asked) < RETURN_AT_ONCE_S
        result["started"] = started["started"]
        result["frames_asked"] = started["frames"]
        during = host.run_operation("get_3d_state")
        result["during"] = {key: during[key] for key in
                            ("recording", "recording_to_file", "blocker", "frames_total")}
        capture = workspace.capture
        result["over"] = wait_until(lambda: not capture.recording, 300.0) is not None
        last = host.run_operation("get_3d_state")["last_recording"]
        result["last"] = last
        read = read_video(tour_path)
        read.pop("first", None)
        read.pop("last", None)
        result["video"] = read
        result["part_left"] = (out / "tour.part.mp4").exists()
        pump(100)
        return result
    finally:
        workspace.shutdown()
        window.close()
        pump(100)


SCENARIOS = {"control": scenario_control}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--limit-s", default=600.0, type=float,
                        help="dump every thread's stack and exit after this long")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    import faulthandler

    import script_isolation

    script_isolation.isolate()
    faulthandler.enable()   # a native crash leaves a Python stack on stderr (the test shows it)
    faulthandler.dump_traceback_later(float(args.limit_s), exit=True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        result = SCENARIOS[args.scenario](out)
        status = 0
    except Exception as error:  # noqa: BLE001 - the test reads the failure from the file
        result = {"failed": f"{type(error).__name__}: {error}", "trace": traceback.format_exc()}
        status = 1
    del app
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
