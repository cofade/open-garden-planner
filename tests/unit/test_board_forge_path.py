"""The board's frame and FPS instruments must render the same forged plants."""

import ast
from pathlib import Path

import pytest


def test_board_fps_and_frames_share_the_forged_scene_upgrade():
    root = Path(__file__).resolve().parents[2]
    paths_and_functions = [
        (root / "scripts/render_beauty_board.py", "frame_rate"),
        (root / "src/open_garden_planner/ui/view3d/quick3d/offscreen.py", "render_records"),
    ]
    for path, function in paths_and_functions:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        (body,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function]
        calls = [n for n in ast.walk(body) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "forge_scene_plants"]
        assert len(calls) == 1, f"{function} bypasses the shared production forge upgrade"
        assert "plant_date" in {kw.arg for kw in calls[0].keywords}


def _forges(call: ast.Call) -> bool:
    """A ``render_records`` call that forges: it names the plant date, or it takes the
    board's one set of forge options (``Board.forge_options``)."""
    for keyword in call.keywords:
        if keyword.arg == "plant_date":
            return True
        if (keyword.arg is None and isinstance(keyword.value, ast.Call)
                and isinstance(keyword.value.func, ast.Attribute)
                and keyword.value.func.attr == "forge_options"):
            return True
    return False


@pytest.mark.guard
def test_every_board_frame_renders_the_forged_plants():
    """#808: the ``--analysis`` frames called ``render_records`` without a plant date, so
    they showed the synchronous placeholder plants, not the forged trees every other
    board frame and the product show. Every frame of the board forges."""
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / "scripts/render_beauty_board.py").read_text(encoding="utf-8"))
    calls = [(function.name, node) for function in ast.walk(tree)
             if isinstance(function, ast.FunctionDef)
             for node in ast.walk(function) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "render_records"]
    assert len(calls) >= 2, "the board's frame and analysis_frame both render"
    bypass = sorted(name for name, call in calls if not _forges(call))
    assert not bypass, f"these board frames show the placeholder plants: {bypass}"
