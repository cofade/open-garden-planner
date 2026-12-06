"""Unit tests for the Agent API history module (US-D2.7, issue #362)."""

from __future__ import annotations

from open_garden_planner.agent_api.history import history_from_command_manager
from open_garden_planner.agent_api.schema import HistoryState


class _FakeManager:
    """Minimal stand-in for CommandManager with the four properties we read."""

    def __init__(
        self,
        undo_depth: int = 0,
        redo_depth: int = 0,
        undo_description: str | None = None,
        redo_description: str | None = None,
    ) -> None:
        self._undo_depth = undo_depth
        self._redo_depth = redo_depth
        self._undo_description = undo_description
        self._redo_description = redo_description

    @property
    def undo_depth(self) -> int:
        return self._undo_depth

    @property
    def redo_depth(self) -> int:
        return self._redo_depth

    @property
    def undo_description(self) -> str | None:
        return self._undo_description

    @property
    def redo_description(self) -> str | None:
        return self._redo_description


class TestHistoryFromCommandManager:
    """Tests for history_from_command_manager."""

    def test_empty_stack(self) -> None:
        manager = _FakeManager()
        result = history_from_command_manager(manager)
        assert result.undo_depth == 0
        assert result.redo_depth == 0
        assert result.next_undo_text is None
        assert result.next_redo_text is None

    def test_with_undo_only(self) -> None:
        manager = _FakeManager(
            undo_depth=3,
            undo_description="Move object",
        )
        result = history_from_command_manager(manager)
        assert result.undo_depth == 3
        assert result.redo_depth == 0
        assert result.next_undo_text == "Move object"
        assert result.next_redo_text is None

    def test_with_redo_only(self) -> None:
        manager = _FakeManager(
            redo_depth=2,
            redo_description="Delete object",
        )
        result = history_from_command_manager(manager)
        assert result.undo_depth == 0
        assert result.redo_depth == 2
        assert result.next_undo_text is None
        assert result.next_redo_text == "Delete object"

    def test_with_both_stacks(self) -> None:
        manager = _FakeManager(
            undo_depth=5,
            redo_depth=1,
            undo_description="Resize bed",
            redo_description="Create plant",
        )
        result = history_from_command_manager(manager)
        assert result.undo_depth == 5
        assert result.redo_depth == 1
        assert result.next_undo_text == "Resize bed"
        assert result.next_redo_text == "Create plant"

    def test_returns_history_state_model(self) -> None:
        manager = _FakeManager(undo_depth=1, undo_description="Test")
        result = history_from_command_manager(manager)
        assert isinstance(result, HistoryState)

    def test_does_not_mutate_manager(self) -> None:
        """get_history must not change the stack (read-only contract)."""
        manager = _FakeManager(
            undo_depth=2,
            redo_depth=1,
            undo_description="Move",
            redo_description="Delete",
        )
        history_from_command_manager(manager)
        # Verify the manager is unchanged
        assert manager.undo_depth == 2
        assert manager.redo_depth == 1
        assert manager.undo_description == "Move"
        assert manager.redo_description == "Delete"


def test_agent_undo_descriptions_stay_english_under_de_locale(qtbot: object) -> None:
    """#1112: Agent API tool results return stable English undo descriptions under German UI."""
    from pathlib import Path
    from types import SimpleNamespace

    from PyQt6.QtCore import QCoreApplication, QTranslator

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.operations.context import OpContext
    from open_garden_planner.ui.operations.history import get_history, redo, undo
    from open_garden_planner.ui.operations.objects import delete_object, set_object_position
    from open_garden_planner.ui.operations.properties import set_object_properties

    qm_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "open_garden_planner"
        / "resources"
        / "translations"
        / "open_garden_planner_de.qm"
    )
    translator = QTranslator()
    assert translator.load(str(qm_path)), f"Failed to load {qm_path}"

    app = QCoreApplication.instance()
    assert app is not None
    app.installTranslator(translator)
    try:
        scene = CanvasScene()
        view = CanvasView(scene=scene)
        qtbot.addWidget(view)  # type: ignore[attr-defined]
        manager = view.command_manager
        item = RectangleItem(100, 100, 100, 100, ObjectType.GARDEN_BED, "Bed", layer_id=scene.layers[0].id)
        scene.addItem(item)
        from open_garden_planner.core.project import ProjectManager

        project = ProjectManager()
        ctx = OpContext(SimpleNamespace(
            canvas_scene=scene, canvas_view=view, _project_manager=project
        ))

        moved = set_object_position(ctx, item_id=str(item.item_id), x=300.0, y=300.0)
        assert moved["undo_description"] == "Move item"
        # GUI Edit menu still sees the translated German string.
        assert manager.undo_description == "Objekt verschieben"
        assert get_history(ctx)["next_undo_text"] == "Move item"

        deleted = delete_object(ctx, item_id=str(item.item_id))
        assert deleted["undo_description"] == "Delete item"
        assert manager.undo_description == "Objekt löschen"
        assert get_history(ctx)["next_undo_text"] == "Delete item"

        undone = undo(ctx)
        assert undone["command_description"] == "Delete item"
        assert get_history(ctx)["next_redo_text"] == "Delete item"

        redone = redo(ctx)
        assert redone["command_description"] == "Delete item"
        undo(ctx)  # the redo deleted it; restore it for the property write

        properties = set_object_properties(
            ctx, item_ids=[str(item.item_id)], properties={"fill_color": "#FF0000"}
        )
        assert properties["undo_description"] == "Change fill color"
        assert manager.undo_description != "Change fill color"
        assert get_history(ctx)["next_undo_text"] == "Change fill color"

        from open_garden_planner.ui.operations.plan import (
            calibrate_georeference,
            clear_georeference,
            set_georeference,
        )

        anchored = set_georeference(ctx, origin_lat=52.52, origin_lon=13.405)
        assert anchored["undo_description"] == "Set plan georeference"
        assert manager.undo_description == "Georeferenz des Plans festlegen"
        calibrated = calibrate_georeference(
            ctx,
            control_points=[
                {"lat": 52.52, "lon": 13.405, "x_cm": 0.0, "y_cm": 0.0},
                {"lat": 52.52, "lon": 13.406, "x_cm": 1000.0, "y_cm": 0.0},
            ],
            append=False,
        )
        assert calibrated["undo_description"] == "Calibrate plan georeference"
        assert manager.undo_description != "Calibrate plan georeference"
        cleared = clear_georeference(ctx)
        assert cleared["undo_description"] == "Clear plan georeference"
        assert manager.undo_description == "Georeferenz des Plans entfernen"
    finally:
        app.removeTranslator(translator)
