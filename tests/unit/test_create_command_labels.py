"""The create commands' undo texts translate their item label (dogfood I).

"duplicated objects erstellen", "construction_line erstellen", "arc erstellen": the label
an operation passed reached the undo text as a raw key. ``item_type_label`` names each
label the package-2 operations pass in the UI language.
"""

from __future__ import annotations

from typing import Any

import pytest

from open_garden_planner.core.commands import CreateItemCommand, CreateItemsCommand
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene


@pytest.mark.parametrize(("key", "text"), [
    ("duplicated objects", "duplicated objects"),
    ("pasted objects", "pasted objects"),
    ("construction_line", "helper line"),
    ("construction_circle", "helper circle"),
    ("arc", "arc"),
    ("bezier", "Bezier curve"),
    ("offset", "offset shape"),
    ("text", "text"),
])
def test_every_operation_label_has_a_readable_name(qtbot: Any, key: str, text: str) -> None:
    scene = CanvasScene()
    assert CreateItemCommand(scene, object(), key).description == f"Create {text}"  # type: ignore[arg-type]
    assert CreateItemsCommand(scene, [object(), object()], key).description == (  # type: ignore[list-item]
        f"Create 2 {text}")
    assert "_" not in CreateItemCommand(scene, object(), key).description  # type: ignore[arg-type]
