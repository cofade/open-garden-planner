"""Parity scenarios: pictures (``agent_api/tools/render.py``).

Both tools return MCP content, not structured output; the harness's read assertions
(nothing pushed, the plan and the undo depth unchanged) still apply.
"""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario
from tests.parity.scenarios._common import rectangle


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _check_png(h: Harness, bag: Bag, result: Result) -> None:
    assert "px_per_cm" in result.text


SCENARIOS: dict[str, Scenario] = {
    "render_canvas_image": Scenario(
        setup=_rect,
        call={"x": 0.0, "y": 0.0, "width": 800.0, "height": 600.0, "image_width_px": 256},
        check=_check_png,
        refusals=(
            Refusal({"x": 0.0}, "x, y, width, and height must all be given together",
                    redo=True),
        ),
    ),
    "render_3d_view": Scenario(
        call=None,
        why=(
            "the suite runs under QT_QPA_PLATFORM=offscreen (tests/conftest.py), where Qt "
            "Quick 3D cannot render; the tool states that refusal, which is proven here, "
            "and the picture itself is proven by the render tier (#1052)"
        ),
        refusals=(
            Refusal({"image_width_px": 320, "image_height_px": 240},
                    "is not available on this computer"),
        ),
    ),
}
