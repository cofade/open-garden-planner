"""Base class for drawing and editing tools."""

from abc import ABC, abstractmethod
from enum import Enum, auto
from typing import TYPE_CHECKING

from PyQt6.QtCore import QCoreApplication, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QPainter

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class ToolType(Enum):
    """Enumeration of available tool types."""

    SELECT = auto()
    MEASURE = auto()
    CONSTRAINT = auto()  # Distance constraint
    CONSTRAINT_EDGE_LENGTH = auto()  # Edge-length constraint
    CONSTRAINT_HORIZONTAL = auto()  # Horizontal alignment constraint
    CONSTRAINT_VERTICAL = auto()  # Vertical alignment constraint
    CONSTRAINT_ANGLE = auto()  # Angle constraint (3-point)
    CONSTRAINT_SYMMETRY = auto()  # Symmetry constraint (mirror across H/V axis)
    CONSTRAINT_COINCIDENT = auto()  # Coincident constraint (merge two anchor points)
    CONSTRAINT_PARALLEL = auto()  # Parallel constraint (two edges stay parallel)
    CONSTRAINT_PERPENDICULAR = auto()  # Perpendicular constraint (two edges at 90°)
    CONSTRAINT_EQUAL = auto()  # Equal size constraint (same radius/width/height)
    CONSTRAINT_FIXED = (
        auto()
    )  # Fix in place / Block constraint (pin item to current position)
    CONSTRAINT_H_DISTANCE = (
        auto()
    )  # Horizontal distance constraint (fixed X-axis distance)
    CONSTRAINT_V_DISTANCE = (
        auto()
    )  # Vertical distance constraint (fixed Y-axis distance)

    # Property object types (polygon-based)
    HOUSE = auto()
    GARAGE_SHED = auto()
    TERRACE_PATIO = auto()
    DRIVEWAY = auto()
    POND_POOL = auto()
    GREENHOUSE = auto()
    GARDEN_BED = auto()
    LAWN = auto()
    MULCH = auto()
    HEDGE_POLYGON = auto()

    # Property object types (polyline-based)
    FENCE = auto()
    WALL = auto()
    PATH = auto()

    # Plant types (circle-based)
    TREE = auto()
    SHRUB = auto()
    PERENNIAL = auto()
    PLANT_GRID = auto()

    # Hedge section (rectangle-based, SVG-rendered)
    HEDGE_SECTION = auto()

    # Outdoor furniture (rectangle-based, SVG-rendered)
    TABLE_RECTANGULAR = auto()
    TABLE_ROUND = auto()
    CHAIR = auto()
    BENCH = auto()
    PARASOL = auto()
    LOUNGER = auto()
    BBQ_GRILL = auto()
    FIRE_PIT = auto()
    PLANTER_POT = auto()

    # Garden infrastructure (SVG-rendered)
    RAISED_BED = auto()
    COMPOST_BIN = auto()
    COLD_FRAME = auto()
    RAIN_BARREL = auto()
    WATER_TAP = auto()
    TOOL_SHED = auto()

    # Package 3a roster growth (#308) — names mirror ObjectType 1:1
    SANDBOX = auto()
    TRAMPOLINE = auto()
    HOT_TUB = auto()
    SWING = auto()
    PICNIC_TABLE = auto()
    HAMMOCK = auto()
    WHEELBARROW = auto()
    PERGOLA = auto()
    BIRD_BATH = auto()
    # Garden lights (Phase 17 L5.4, #389)
    GARDEN_LIGHT = auto()
    STRING_LIGHTS = auto()

    # Vertical & container gardening (US-C3)
    CONTAINER_RECT = auto()
    CONTAINER_ROUND = auto()
    WALL_PLANTER = auto()
    TRELLIS = auto()

    # Generic geometric shapes (backwards compatibility)
    RECTANGLE = auto()
    POLYGON = auto()
    CIRCLE = auto()
    ELLIPSE = auto()

    # Text annotation
    TEXT = auto()
    # Callout / leader line annotation
    CALLOUT = auto()
    # Garden journal map-linked note pin (US-12.9)
    JOURNAL_PIN = auto()

    # Construction geometry (helper lines/circles, not in exports)
    CONSTRUCTION_LINE = auto()
    CONSTRUCTION_CIRCLE = auto()

    # CAD editing tools
    TRIM_EXTEND = auto()
    OFFSET = auto()
    # Split a closed shape along a two-point cutting line (#664)
    SPLIT = auto()
    # Phase 13 Package B (US-B1/B2/B3)
    BEZIER = auto()
    ARC = auto()
    FILLET = auto()
    CHAMFER = auto()
    # Phase 13 Package B (US-B4) — reflect selection across an axis
    MIRROR = auto()
    # Named survey stake / measurement datum (#666); appended so no existing
    # ToolType value moves (settings and action data may carry the number).
    REFERENCE_POINT = auto()


class BaseTool(ABC):
    """Abstract base class for all drawing tools.

    Tools handle mouse and keyboard events to create or modify
    items on the canvas.
    """

    tool_type: ToolType
    display_name: str
    shortcut: str
    cursor: Qt.CursorShape = Qt.CursorShape.ArrowCursor

    def localized_name(self) -> str:
        """The tool's name in the UI language — what the status bar shows (#792).

        A tool's ``display_name`` is one of three things: a text the view set on
        the INSTANCE, already translated ("House"); a property that translates
        on every read (the constraint tools); or a CLASS attribute holding the
        English source (``QT_TR_NOOP("Select")``, or a ``translate()`` call that
        ran at import, before any translator was loaded). Only the last still
        needs its catalog entry: such a class overrides :meth:`_translated_name`
        with a lookup in its own context (a literal one — the translation gate
        reads the call).
        """
        if "display_name" in vars(self):
            return self.display_name
        return self._translated_name()

    def _translated_name(self) -> str:
        """The class's own name, translated now. The default is for a tool whose
        ``display_name`` already is (a property that translates on every read)."""
        return self.display_name

    #: If ``True``, CanvasView's Package A point-snap is skipped before
    #: dispatching mouse events to this tool.  Tools that run their own
    #: anchor logic (measure, constraint, select) set this to avoid
    #: double-snapping.  Defaults to ``False`` so new drawing tools get
    #: anchor snap automatically.
    skip_anchor_snap: bool = False

    #: If ``True``, the Dynamic Input overlay (Package A US-A2/A4 —
    #: polar `dist`/`angle` input) shows once this tool has a
    #: ``last_point``. Tools whose second click is a *geometric* pick
    #: rather than a polar offset (e.g. 3-point arc — the second click
    #: is the through-point, not a vector from p1) override this to
    #: ``False`` so the overlay does not appear.
    accepts_typed_coordinates: bool = True

    def __init__(self, view: "CanvasView") -> None:
        """Initialize the tool.

        Args:
            view: The canvas view this tool operates on.
        """
        self._view = view
        self._active = False
        #: False while an activation must not ask anything (``set_active_tool`` from an
        #: operation, #824): a tool that prompts on activation skips its dialog then.
        self.prompts_allowed = True

    @property
    def view(self) -> "CanvasView":
        """The canvas view this tool operates on."""
        return self._view

    @property
    def is_active(self) -> bool:
        """Whether this tool is currently active."""
        return self._active

    def active_layer_is_locked(self) -> bool:
        """Whether the scene's active layer is locked (a drawing tool must refuse).

        Layer locking is the user's protection against edits, and the Agent API's
        ``create_object`` refuses a locked active layer before it builds a command.
        The arc and bezier tools run operations and inherit the same refusal; a tool
        that commits through ``CanvasView.add_item`` has to ask this itself, or it
        writes an item the user cannot then select, move or delete (#1046 review).
        """
        scene = self._view.scene()
        layer = getattr(scene, "active_layer", None) if scene is not None else None
        return bool(layer is not None and getattr(layer, "locked", False))

    def activate(self) -> None:
        """Called when this tool becomes the active tool."""
        self._active = True
        self._view.setCursor(self.cursor)

    def deactivate(self) -> None:
        """Called when switching away from this tool."""
        self._active = False
        self.cancel()

    @abstractmethod
    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse press.

        Args:
            event: The mouse event.
            scene_pos: Position in scene coordinates (optionally snapped).

        Returns:
            True if the event was handled.
        """
        pass

    @abstractmethod
    def mouse_move(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse move.

        Args:
            event: The mouse event.
            scene_pos: Position in scene coordinates (optionally snapped).

        Returns:
            True if the event was handled.
        """
        pass

    @abstractmethod
    def mouse_release(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse release.

        Args:
            event: The mouse event.
            scene_pos: Position in scene coordinates (optionally snapped).

        Returns:
            True if the event was handled.
        """
        pass

    def mouse_double_click(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        """Handle mouse double click.

        Args:
            _event: The mouse event.
            _scene_pos: Position in scene coordinates (optionally snapped).

        Returns:
            True if the event was handled.
        """
        return False

    def key_press(self, _event: QKeyEvent) -> bool:
        """Handle key press.

        Args:
            _event: The key event.

        Returns:
            True if the event was handled.
        """
        return False

    def cancel(self) -> None:  # noqa: B027
        """Cancel the current drawing operation.

        Override in subclasses to clean up any in-progress operations.
        Default implementation does nothing.
        """

    def cancel_pointer_press(self) -> None:
        """Revert the first finger's press when a pinch begins (§8.9.12).

        ``CanvasView._cancel_touch_press`` calls this instead of ``cancel()``.
        The default discards the whole in-progress operation, which is right
        for a tool whose operation *is* one press-drag-release. A tool that
        keeps a draft across several presses (Plant Grid) overrides it to undo
        only that one press and keep the draft.
        """
        self.cancel()

    def paint_foreground(self, painter: QPainter) -> None:  # noqa: B027
        """Paint this tool's transient draft above the plan (ADR-082).

        ``CanvasView.drawForeground`` calls it for the active tool only, with
        the painter in scene coordinates. What is painted here is view-only:
        it never reaches ``scene.render()`` exports, the minimap capture or
        hit testing. Tools whose preview is a set of scene items use
        ``preview_z`` instead. Default: nothing. Must not change widgets or
        scene state; a paint only reads.
        """

    # ------------------------------------------------------------------
    # Typed coordinate input (Package A US-A1/A2/A4)
    # ------------------------------------------------------------------

    @property
    def last_point(self) -> QPointF | None:
        """Return the tool's anchor point for relative/polar typed input.

        For multi-click tools (polyline, polygon, ...) this is the most
        recently placed vertex.  Returns ``None`` when no anchor exists
        yet, in which case typed coordinates are treated as absolute.
        """
        return None

    def commit_typed_coordinate(self, _point: QPointF) -> bool:
        """Commit a typed coordinate as if the user had clicked at it.

        Subclasses override this to extend the same code path used by
        ``mouse_press``.  Returns ``True`` if the input was accepted.
        Default no-op returns ``False`` so unsupported tools can be
        detected by the caller (status-bar input shows an error).
        """
        return False


def creation_refusal_text(code: str) -> str:
    """The translated status text for a ``create_object`` refusal (#1258).

    The drawing tools all route through the operation; a locked active layer is
    the one refusal a user can trigger while drawing. It reuses the polygon
    tool's existing catalog key so every tool says the same sentence.
    """
    if code == "locked_layer":
        return QCoreApplication.translate(
            "PolygonTool", "The active layer is locked; unlock it before drawing."
        )
    return ""


def creation_failure_text(tool: object, error: Exception) -> str:
    """Log why a drawing tool's shape could not be built and return its status text.

    ``create_object`` raises ``ValueError`` for a shape outside its sanity bounds
    (for example an implausibly large or unreachable footprint) or a building whose
    ridge cannot be built. A Qt tool must not let that escape a slot; it also must
    not drop the gesture silently, so the failure is logged and the user is told
    (#1258 review). The context reuses the shared drawing-tool catalog key.
    """
    import logging

    logging.getLogger(__name__).warning(
        "%s could not create the shape: %s", type(tool).__name__, error
    )
    return QCoreApplication.translate(
        "PolygonTool", "Could not draw the shape here."
    )
