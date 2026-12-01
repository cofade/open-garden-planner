"""Tool manager for coordinating drawing tools."""

from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, pyqtSignal

from .base_tool import BaseTool, ToolType

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class ToolManager(QObject):
    """Manages the active drawing tool and tool switching.

    Signals:
        tool_changed: Emitted when the active tool changes (tool_name: str)
        tool_type_changed: Emitted when the active tool changes (tool_type: ToolType).
            Carries the actual ToolType rather than the (possibly translated)
            display name, so listeners can key off it reliably — see #304.
    """

    tool_changed = pyqtSignal(str)
    tool_type_changed = pyqtSignal(ToolType)

    def __init__(self, view: "CanvasView") -> None:
        """Initialize the tool manager.

        Args:
            view: The canvas view tools operate on.
        """
        super().__init__()
        self._view = view
        self._tools: dict[ToolType, BaseTool] = {}
        self._active_tool: BaseTool | None = None

    def register_tool(self, tool: BaseTool) -> None:
        """Register a tool with the manager.

        Args:
            tool: The tool to register.
        """
        self._tools[tool.tool_type] = tool

    @property
    def registered_types(self) -> frozenset[ToolType]:
        """The tool types that have a tool (``set_active_tool`` with any other type
        leaves NO tool active)."""
        return frozenset(self._tools)

    def set_active_tool(self, tool_type: ToolType, *, prompts: bool = True) -> None:
        """Switch to the specified tool.

        Args:
            tool_type: The type of tool to activate.
            prompts: False when the activation must not open a window (an agent's
                ``set_active_tool``, #824): Fillet and Chamfer then keep their stored
                radius / distance instead of asking for one.
        """
        if self._active_tool:
            self._active_tool.deactivate()

        self._active_tool = self._tools.get(tool_type)
        if self._active_tool:
            self._active_tool.prompts_allowed = prompts
            try:
                self._active_tool.activate()
            finally:
                self._active_tool.prompts_allowed = True
            self.tool_changed.emit(self._active_tool.localized_name())
            self.tool_type_changed.emit(self._active_tool.tool_type)

    @property
    def active_tool(self) -> BaseTool | None:
        """The currently active tool."""
        return self._active_tool

    @property
    def active_tool_type(self) -> ToolType | None:
        """The type of the currently active tool."""
        if self._active_tool:
            return self._active_tool.tool_type
        return None
