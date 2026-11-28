"""Child of ``test_capture_device_loss_render.py`` (#809): a real ``Quick3DHost`` shown
behind the other windows, the self-test's scene, and three captures:

1. a plain one (the control: a picture),
2. one during whose frame Qt's own ``sceneGraphInvalidated`` signal is emitted — the
   signal Qt's render loop sends when it lost the graphics device and tore the scene
   graph down — through the real queued connection,
3. a plain one again (the host is still usable).

Prints one JSON line. A real device loss cannot be forced in-process on Direct3D 11
(no Qt hook; a driver reset would take down every process on the graphics card): the
signal is the seam, ``Quick3DHost.capture``'s handling of it is real.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if __name__ == "__main__":  # run as a script: make this checkout's code importable
    for entry in (str(REPO / "src"), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()  # run by hand: no start-up hook did this

from open_garden_planner.core.scene3d import SceneSync  # noqa: E402 - after the path
from open_garden_planner.ui.view3d.quick3d import selftest as st  # noqa: E402
from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink  # noqa: E402
from open_garden_planner.ui.view3d.quick3d.host import CaptureIncomplete, Quick3DHost  # noqa: E402
from open_garden_planner.ui.view3d.quick3d.offscreen import ensure_application  # noqa: E402


def main() -> int:
    ensure_application()
    host = Quick3DHost(st.SIZE)
    result: dict[str, object] = {"api": host.graphics_api()}
    try:
        if not host.renders_3d():
            result["skipped"] = f"the {host.graphics_api()} backend draws no 3D"
            print(json.dumps(result))
            return 0
        host.show_behind()
        result["ready"] = host.wait_ready(30.0)
        sync = SceneSync(Quick3DSink(host), st.registry())
        sync.apply(st.records(), sun=st.SUN, ground=st.GROUND)
        host.set_camera(st.LIVING_EYE, st.LIVING_TARGET, 40.0)
        result["ready_again"] = host.wait_ready(10.0)
        first = host.capture((320, 180), label="control")
        result["control"] = [first.width(), first.height()]
        render = host._render

        def lost_in_the_frame(call: str, label: str, state: object) -> object:
            image = render(call, label, state)
            host._view.sceneGraphInvalidated.emit()   # what Qt's render loop says on a loss
            return image

        host._render = lost_in_the_frame  # type: ignore[method-assign]
        try:
            host.capture((320, 180), label="lost")
            result["lost"] = "a picture"
        except CaptureIncomplete as error:
            result["lost"] = f"CaptureIncomplete: {error}"
        finally:
            host._render = render  # type: ignore[method-assign]
        result["resets"] = host.graphics_resets
        result["health_resets"] = host.health().graphics_resets
        again = host.capture((320, 180), label="after")
        result["after"] = [again.width(), again.height()]
        result["headroom_mb"] = (None if host.memory_headroom() is None
                                 else int(host.memory_headroom() or 0) >> 20)
    finally:
        host.close()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
