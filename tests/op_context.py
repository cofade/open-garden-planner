"""An operation context for a widget a test builds on its own (#821, r1 review).

The app gives every view and dialog that writes plan data its ONE context
(``AgentHost.op_context``). A widget a test builds without the app has none, and since
the r1 review a widget never makes one for itself (a write without a context is dropped
and logged as an error). A test gives it this one, as the app would give it its own.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from open_garden_planner.ui.operations.context import OpContext


def standalone_context(
    *,
    scene: Any,
    project_manager: Any,
    command_manager: Any | None = None,
    soil_service: Any | None = None,
    **extra: Any,
) -> OpContext:
    """A context over the scene, the project and, when given, the undo stack (a stack of
    its own otherwise, so a write is still undoable on it). ``extra`` names more
    attributes the operation may read (``tasks_view``, ``_agent_frost_alerts``)."""
    from open_garden_planner.core.commands import CommandManager

    manager = command_manager if command_manager is not None else CommandManager()
    return OpContext(
        SimpleNamespace(
            canvas_scene=scene,
            canvas_view=SimpleNamespace(command_manager=manager),
            _project_manager=project_manager,
            _soil_service=soil_service,
            **extra,
        )
    )


class _ViewSource:
    """The app-like source of :func:`give_view_context`: the view's own members, read
    when an operation asks (the frost alerts change after the view is built)."""

    def __init__(self, view: Any, scene: Any, project_manager: Any,
                 command_manager: Any, soil_service: Any) -> None:
        self._view = view
        self.canvas_scene = scene
        self.canvas_view = SimpleNamespace(command_manager=command_manager)
        self._project_manager = project_manager
        self._soil_service = soil_service

    @property
    def tasks_view(self) -> Any:
        return self._view if type(self._view).__name__ == "TasksView" else None

    @property
    def _agent_frost_alerts(self) -> Any:
        alerts = getattr(self._view, "_frost_alerts", None)
        if alerts is None:
            alerts = getattr(self._view, "_current_frost_alerts", None)
        return alerts


def give_view_context(
    view: Any,
    *,
    scene: Any,
    project_manager: Any,
    command_manager: Any | None = None,
    soil_service: Any | None = None,
) -> OpContext:
    """Give a Tasks tab, planting calendar or crop-rotation panel built by a test the
    context the app would give it (``set_operation_context``); returns it."""
    from open_garden_planner.core.commands import CommandManager

    if command_manager is None:
        # The Tasks tab's own stack when it was given one, as the app's is the same.
        command_manager = getattr(view, "_cmd", None) or CommandManager()
    manager = command_manager
    context = OpContext(_ViewSource(view, scene, project_manager, manager, soil_service))
    view.set_operation_context(context)
    return context
