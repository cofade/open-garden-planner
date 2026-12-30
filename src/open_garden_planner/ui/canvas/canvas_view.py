"""Canvas view for the garden planner.

The view handles rendering, pan, zoom, and coordinate transformation.
It flips the Y-axis to provide CAD-style coordinates (origin at bottom-left,
Y increasing upward).
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.core.plant_renderer import PlantCategory
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.canvas.items.soil_badge_item import SoilBadgeItem
    from open_garden_planner.ui.widgets.dynamic_input_overlay import DynamicInputOverlay

from PyQt6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QTransform,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QGestureEvent,
    QGraphicsItem,
    QGraphicsView,
    QLineEdit,
    QMenu,
    QPinchGesture,
    QWidget,
)

from open_garden_planner.core import (
    AddConstraintCommand,
    CommandManager,
    CreateItemCommand,
)
from open_garden_planner.core.alignment import (
    AlignMode,
    DistributeMode,
)
from open_garden_planner.core.commands import (
    iter_plant_parents,
)
from open_garden_planner.core.coordinate_input import CoordinateInputBuffer
from open_garden_planner.core.i18n import format_decimal
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.object_types import (
    ObjectType,
    is_bed_type,
)
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.snap import (
    PointSnapper,
    SnapCandidate,
    SnapCandidateKind,
    SnapRegistry,
)
from open_garden_planner.core.snap.providers import (
    CenterSnapProvider,
    EdgeCardinalSnapProvider,
    EndpointSnapProvider,
    IntersectionSnapProvider,
    MidpointSnapProvider,
    NearestSnapProvider,
    PerpendicularSnapProvider,
    TangentSnapProvider,
)
from open_garden_planner.core.snapping import ObjectSnapper, SnapGuide
from open_garden_planner.core.sprite_raster import (
    KeptLayer,
    begin_sprite_prefetch,
    end_sprite_prefetch,
    ensure_sprite_cache_room,
    paint_layer,
    pending_sprite_count,
    prefetch_sprites,
)
from open_garden_planner.core.stacking import ArrangeMode, ArrangeOutcome
from open_garden_planner.core.tools import (
    AngleConstraintTool,
    ArcTool,
    BezierTool,
    CalloutTool,
    ChamferTool,
    CircleTool,
    CoincidentConstraintTool,
    ConstraintTool,
    ConstructionCircleTool,
    ConstructionLineTool,
    EdgeLengthConstraintTool,
    EllipseTool,
    EqualConstraintTool,
    FilletTool,
    FixedConstraintTool,
    HorizontalConstraintTool,
    HorizontalDistanceConstraintTool,
    JournalPinTool,
    MeasureTool,
    MirrorTool,
    OffsetTool,
    ParallelConstraintTool,
    PerpendicularConstraintTool,
    PolygonTool,
    PolylineTool,
    RectangleTool,
    ReferencePointTool,
    SelectTool,
    SplitShapeTool,
    SymmetryConstraintTool,
    TextTool,
    ToolManager,
    ToolType,
    TrimExtendTool,
    VerticalConstraintTool,
    VerticalDistanceConstraintTool,
)
from open_garden_planner.core.unit_preference import active_unit_system
from open_garden_planner.core.units import (
    LengthStyle,
    UnitSystem,
    grid_size_cm,
    nice_distances,
    nudge_fine_cm,
    parse_length,
)
from open_garden_planner.core.view_state import MAX_ZOOM, MIN_ZOOM
from open_garden_planner.services.soil_service import (
    ALL_PARAMS,
    PARAM_OVERALL,
    HealthLevel,
    SoilService,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene, GuideLine
from open_garden_planner.ui.canvas.clipboard_operations import (
    ClipboardOperations,
)
from open_garden_planner.ui.canvas.clipboard_operations import (
    _offset_item_dict as _offset_item_dict,
)
from open_garden_planner.ui.canvas.clipboard_operations import (
    _strip_item_ids as _strip_item_ids,
)
from open_garden_planner.ui.canvas.drag_constraints import DragConstraints
from open_garden_planner.ui.canvas.items.resize_handle import (
    DRAG_HANDLE_TYPES,
    ResizeHandle,
    RotationHandle,
    VertexHandle,
)
from open_garden_planner.ui.canvas.sun_legend import (
    SunLegendKey,
    legend_font,
    sun_legend_picture,
    sun_legend_size,
)
from open_garden_planner.ui.operations.binding import (
    bind_action,
    bind_signal,
    declare_event,
    declare_key,
)
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.objects import (
    bed_link_command,
    contained_plants,
    delete_items,
    move_command,
)
from open_garden_planner.ui.operations.selection import (
    align_selection,
    arrange_items,
    carried_plants,
    distribute_selection,
)
from open_garden_planner.ui.theme import theme_qcolor
from open_garden_planner.ui.units_notifier import units_notifier

_log = logging.getLogger(__name__)








@dataclass(frozen=True)
class CancellablePlacement:
    """A placed item whose creating tool may still cancel it (#827, #904, #909).

    ``item`` and ``command`` are the pair that must leave together — the
    CreateItemCommand is already on the undo stack. ``dirty_before`` is the
    document's unsaved-changes flag before the placement (``None`` when the
    view is not embedded in an application window), ``mutation_serial`` is the
    undo stack's counter right after the placement's ``execute`` and
    ``dirty_serial`` the project's count of dirty requests: a cancellation
    restores the flag only when neither counter moved except by its own
    discard, and no other scene content revision was announced.
    """

    item: QGraphicsItem
    command: CreateItemCommand
    dirty_before: bool | None
    mutation_serial: int
    dirty_serial: int
    plan_revision: int = 0


class CanvasView(QGraphicsView):
    """Graphics view for the garden canvas.

    Provides pan, zoom, and coordinate transformation.
    Coordinates shown to user are in CAD convention (Y-up, origin bottom-left).

    Signals:
        coordinates_changed: Emitted when mouse moves, provides (x, y) in cm
        zoom_changed: Emitted when zoom changes, provides zoom percentage
    """

    # Signals
    coordinates_changed = pyqtSignal(float, float)
    zoom_changed = pyqtSignal(float)
    tool_changed = pyqtSignal(str)  # Emitted when active tool changes
    #: Emitted alongside tool_changed, carrying the ToolType rather than the
    #: (possibly translated) display name — see #304.
    tool_type_changed = pyqtSignal(ToolType)
    #: Emitted when group drill-down focus changes (#771). Qt does not fire
    #: ``selectionChanged`` because the group stays the selected item.
    drill_down_changed = pyqtSignal()
    #: A one-line message for the main window's status bar.
    #:
    #: This is a SIGNAL, not a parent lookup, and that is the whole point. The
    #: previous implementation asked ``self.parent().statusBar()``, but in the
    #: production layout this view's parent is the ``QSplitter`` built in
    #: ``application.py`` — which has no ``statusBar`` — so the ``hasattr`` guard
    #: silently failed and EVERY ``set_status_message`` caller (two dozen, from
    #: canvas_scene's calibration feedback to garden_item's command descriptions)
    #: was a silent no-op. The #415 propagation-date refusal surfaced it: it
    #: appeared to be refused visibly and delivered nothing at all.
    status_message = pyqtSignal(str)
    import_background_image_requested = pyqtSignal()  # Emitted from empty-canvas right-click
    surroundings_requested = pyqtSignal()
    # US-12.10a: emitted when a bed's "Add soil test…" action is invoked.
    # Args: target_id (bed UUID string or "global"), display_name (informational)
    soil_test_requested = pyqtSignal(str, str)
    # US-12.10e: emitted when the seasonal reminder badge on a bed is clicked.
    # Args: bed_id (UUID string).
    soil_test_badge_clicked = pyqtSignal(str)
    # US-12.7: emitted when a bed/plant's "Log Pest/Disease…" action fires.
    # Args: target_id (UUID string), display_name (informational)
    pest_log_requested = pyqtSignal(str, str)
    # US-C1: emitted when a bed/plant's "Log Harvest…" action fires.
    # Args: target_id (UUID string), display_name (informational)
    harvest_log_requested = pyqtSignal(str, str)
    # US-12.8: emitted when a bed's "Plan Succession…" action fires.
    # Args: bed_id (UUID string), display_name (informational)
    succession_plan_requested = pyqtSignal(str, str)
    # US-12.9: emitted when the Journal Pin tool drops a new pin.
    # Args: scene_x, scene_y (canvas coords, cm).
    journal_note_requested = pyqtSignal(float, float)
    # US-12.9: emitted when an existing pin is double-clicked or the user picks
    # "Edit Note…" from its context menu. Args: note_id (string).
    journal_note_edit_requested = pyqtSignal(str)
    # US-12.9: emitted when an existing pin's "Delete" context-menu entry fires
    # (single pin, with confirmation dialog).
    journal_note_delete_requested = pyqtSignal(str)

    #: Where the sun map's key was last painted. A class attribute as well as
    #: an instance one, like ``CanvasScene._paint_revision``: when the cyclic
    #: collector takes a dropped view with its scene, it clears this object's
    #: attributes first, and Qt, destroying the scene, takes it from the view —
    #: which moves the scroll bars and calls ``scrollContentsBy`` on a view
    #: that has none of its own left. An ``AttributeError`` in a virtual that
    #: Qt calls ends the process (PyQt calls ``qFatal``; PF-CAN-61).
    _sun_legend_rect = QRect()
    #: The viewport can call the filter after the view's instance state is gone.
    _touch_gestures_enabled = False
    # US-12.9: emitted when one or more journal pins are part of a keyboard
    # Delete-key batch (no per-pin confirmation; matches Delete-key UX for
    # regular items and is undoable). Args: list[str] of note ids.
    journal_notes_batch_delete_requested = pyqtSignal(list)
    # US-12.9: emitted when the sidebar requests viewport centering on a pin.
    journal_note_focus_requested = pyqtSignal(str)
    #: Set by ``GardenPlannerApp``: note ids -> the ProjectData-linked note
    #: commands. The view wraps them with the item delete in ONE compound so a
    #: grouped pin's note and pin survive the first undo together.
    journal_note_command_factory: Callable[[list[str]], list[Any]] | None = None

    #: Set by ``GardenPlannerApp``: the app's one operation context (#813). A bare
    #: view (tests) builds one over itself (``operation_context``).
    op_context: OpContext | None = None

    # Zoom limits
    # the one source of the limits, shared with set_view_state (core/view_state.py)
    min_zoom: float = MIN_ZOOM  # 1% - very zoomed out
    max_zoom: float = MAX_ZOOM  # 5000% - very zoomed in

    def __init__(self, scene: CanvasScene, parent: object = None) -> None:
        """Initialize the canvas view.

        Args:
            scene: The CanvasScene to display
            parent: Parent widget
        """
        super().__init__(scene, parent)
        self._drag_constraints = DragConstraints(self)
        self._clipboard_guild_members: dict[str, set[str]] = {}
        self._clipboard_operations = ClipboardOperations(self)

        self._canvas_scene = scene
        self._zoom_factor = 1.0
        self._grid_visible = False
        self._snap_enabled = True
        self._object_snap_enabled = True
        self._midpoint_snap_enabled = True
        self._intersection_snap_enabled = True
        # Phase 13 Package B (US-B4): nearest-point fallback snap, off by
        # default to preserve the existing free-placement-near-edges UX.
        self._nearest_snap_enabled = False
        # Phase 13 Package B (US-B5): perpendicular snap from tool's
        # last_point, off by default.
        self._perpendicular_snap_enabled = False
        # Phase 13 Package B (US-B6): tangent snap from tool's last_point
        # onto circles / arcs, off by default.
        self._tangent_snap_enabled = False
        self._dynamic_input_enabled = True
        self._grid_size = grid_size_cm(active_unit_system())
        units_notifier().changed.connect(self._on_unit_system_changed)
        self._scale_bar_visible = True
        # The plan's north orientation (#663), degrees clockwise from plan-up.
        self._north_angle_deg = 0.0
        # The key of the hours-of-sun map (#794): what it shows while a map is
        # shown, and where it was last painted (viewport pixels).
        self._sun_legend: SunLegendKey | None = None
        self._sun_legend_rect = QRect()
        # The grid with every standing object cut out of it, kept until the
        # scene or the zoom changes (``_draw_grid``).
        self._grid_layer = KeptLayer()
        #: How many outlines the grid's cut-out filled, and how many path
        #: elements they had — the instruments of the paint bound with the
        #: grid on (counted, never timed: §8.10.10).
        self.grid_cover_fills = 0
        self.grid_cover_elements = 0
        # Touch gestures (#321): enabled by default, a sitting of the view; the app
        # applies the saved preference after construction, as for the scale bar.
        # ``_pinch_scale`` / ``_pinch_center`` carry the last values of Qt's own
        # pinch gesture (cumulative scale, viewport centre) while it is active.
        self._touch_gestures_enabled = True
        self._pinch_scale: float | None = None
        self._pinch_center: QPointF | None = None
        #: The press Qt synthesised from the first finger (viewport point, button),
        #: so a pinch that starts on an item can release it instead of dragging it.
        self._touch_mouse_press: tuple[QPointF, Qt.MouseButton] | None = None
        #: What was selected before that press, and whether it landed on an item:
        #: a pinch over empty canvas restores the selection the press cleared.
        self._touch_press_selection: list[QGraphicsItem] = []
        self._touch_press_on_item = False

        # Drag-time bounding-box snapping engine and visual guides
        self._object_snapper = ObjectSnapper(threshold=10.0)
        self._snap_guides: list[SnapGuide] = []
        self._snap_guide_color = QColor(255, 0, 128, 180)  # Magenta

        # Click-time point snapper (Package A US-A3): endpoint/center/edge
        # come from the legacy anchor system, midpoint/intersection are
        # new providers.  Provider activation tracks the View menu toggles.
        self._snap_registry = SnapRegistry(
            [
                EndpointSnapProvider(),
                IntersectionSnapProvider(),
                MidpointSnapProvider(),
                CenterSnapProvider(),
                EdgeCardinalSnapProvider(),
            ]
        )
        self._point_snapper = PointSnapper(self._snap_registry)
        self._current_snap: SnapCandidate | None = None
        self._snap_indicator_item = None  # QGraphicsItem placeholder
        self._snap_index_dirty = True
        self._snap_index_revision = -1
        scene.changed.connect(self._on_scene_changed_for_snap)

        # Shared typed-coordinate buffer (Package A US-A1/A2/A4).
        self._input_buffer = CoordinateInputBuffer(self)
        # Lazily-created cursor overlay (US-A4).
        self._dynamic_overlay: DynamicInputOverlay | None = None

        # Pan state
        self._panning = False
        self._pan_start = QPointF()

        # Command manager for undo/redo
        self._command_manager = CommandManager(self)
        self._cancellable_placement: CancellablePlacement | None = None
        #: The context a view with no app around it operates with (see
        #: ``operation_context``); built once, on first use.
        self._bare_operation_context: Any = None
        self._command_manager.before_history_navigation.connect(self.finish_annotation_edits)
        # the scene's plan revision moves with every executed / undone / redone command
        self._canvas_scene.set_command_manager(self._command_manager)

        # Update dimension lines after any command (constraint add/remove, item move, etc.)
        self._command_manager.command_executed.connect(
            lambda _desc: self._canvas_scene.update_dimension_lines()
        )
        # Also update after undo/redo (these don't emit command_executed)
        self._command_manager.can_undo_changed.connect(
            lambda _: self._canvas_scene.update_dimension_lines()
        )
        self._command_manager.can_redo_changed.connect(
            lambda _: self._canvas_scene.update_dimension_lines()
        )

        # Drag tracking for undo support
        self._drag_start_positions: dict[QGraphicsItem, QPointF] = {}
        # Set when the solver moved a bed that carries a plant on a locked layer:
        # the release reverts the gesture and pushes no step (#1174 review).
        self._drag_locked_refusal = False
        # Undo depth when the current drag started. A resize/rotate command
        # already on the stack from an EARLIER gesture must not swallow this
        # drag's own move (see _finalize_drag_move).
        self._drag_start_undo_depth = 0
        # Items whose ItemIsMovable this drag took away because they are FIXED
        # (#662), with the flag value to restore.
        self._fixed_drag_flag_restore: dict[QGraphicsItem, bool] = {}
        # Constraint-propagated items' start positions during drag
        self._constraint_propagated_starts: dict[QGraphicsItem, QPointF] = {}
        # Child items moved during bed drag (original positions)
        self._child_drag_origins: dict[QGraphicsItem, QPointF] = {}
        # Rotation tracking (#1317): selected items' angles at press, propagated/soft
        # items' angles before the solver first turned them, and carried children's
        # original angles.
        self._drag_rotation_starts: dict[QGraphicsItem, float] = {}
        self._constraint_propagated_rotation_starts: dict[QGraphicsItem, float] = {}
        self._child_drag_angle_origins: dict[QGraphicsItem, float] = {}
        # Parents whose rotation has carried children this drag (#1317), so
        # children are restored when a later frame no longer turns the parent.
        self._drag_rotation_carried_parents: set[QGraphicsItem] = set()
        # (point, carrier) bound points carried by the drag; built once per
        # gesture, not on every mouse move (a 5,000-item scene scan is ~3 ms).
        self._drag_carried_points: dict[QGraphicsItem, QGraphicsItem] = {}
        self._drag_carried_points_built = False
        # Active handle being dragged — used to re-grab if Qt silently drops it
        self._active_drag_handle: QGraphicsItem | None = None
        # A journal pin dragged through the view's undo/lost-release path.
        # Its screen-sized glyph needs a device-aware query (PF-CAN-40).
        self._pin_drag_item: QGraphicsItem | None = None

        # Group drill-down (#771): the one member that receives edit focus
        # after a second click inside a selected group, and its owning group.
        self._drill_down_item: QGraphicsItem | None = None
        self._drill_down_group: QGraphicsItem | None = None
        # Every grouped ancestor and the ItemIsMovable value to restore, so a
        # nested drill-down never leaves the outer group draggable (#771).
        self._drill_down_ancestors: list[tuple[QGraphicsItem, bool]] = []
        # A body drag of the drilled member is handled here, not by Qt: the
        # group owns Qt's drag machinery while it is selected (#771).
        self._drill_drag_item: QGraphicsItem | None = None
        self._drill_drag_start_scene: QPointF | None = None
        self._drill_drag_start_pos: QPointF | None = None
        # A resize/rotation handle of the drilled member. Qt does not deliver
        # its moves while the group is selected, so the view replays them.
        self._drill_handle: QGraphicsItem | None = None
        self._drill_handle_start_scene: QPointF | None = None
        self._drill_handle_parent_frame = False
        self._drill_handle_rotation_item: QGraphicsItem | None = None
        self._drill_handle_initial_angle = 0.0
        self._drill_handle_undo_depth = 0
        self._canvas_scene.selectionChanged.connect(
            self._on_selection_changed_for_group_drill
        )
        self._canvas_scene.selectionChanged.connect(self._refresh_edit_handles)
        self.drill_down_changed.connect(self._refresh_edit_handles)
        self._canvas_scene.document_replaced.connect(self._reset_group_drill_down)
        self._pin_drag_offset = QPointF()
        # The item a rotation gesture is turning (issue #485). During rotation
        # only THIS item is pinned in the constraint solver; every other item —
        # selected or not — may be moved by a constraint correction.
        self._rotating_item: QGraphicsItem | None = None
        # Angle the rotating item had when the gesture started. Kept here as a
        # safety net: if a release never reaches the handle's own
        # ``_on_rotation_end`` (a swallowed release, a handle destroyed
        # mid-drag), the view still turns the gesture into one undo entry
        # rather than leaving a rotation no Ctrl+Z can reverse (#485).
        self._rotation_initial_angle: float = 0.0
        # Vertex-level solver corrections applied to a deformable partner during
        # a drag or rotation, recorded once per vertex: (id(item), index) -> (item,
        # index, local_before). Their final local position is read at release.
        self._drag_vertex_starts: dict[
            tuple[int, int], tuple[QGraphicsItem, int, QPointF]
        ] = {}

        # Clipboard for copy/paste
        self._clipboard: list[dict] = []
        self._paste_offset = 20.0  # Offset in cm for pasted items

        # Tool manager
        self._tool_manager = ToolManager(self)
        self._setup_tools()

        # Calibration input widget (hidden by default)
        self._calibration_input = QLineEdit(self)
        self._set_calibration_unit_hint()
        self._calibration_input.setFixedWidth(150)
        self._calibration_input.hide()
        self._calibration_input.returnPressed.connect(
            self._on_calibration_input_entered
        )

        # Guide lines (drag from ruler to create; stored on the scene for persistence)
        self._guides_visible: bool = True
        self._guide_color: QColor = QColor(0, 100, 220, 160)  # Blue, semi-transparent
        self._guide_highlight_color: QColor = QColor(
            255, 120, 0, 200
        )  # Orange highlight
        # Guide dragging state: (guide, is_new_guide_not_yet_in_list)
        self._dragging_guide: GuideLine | None = None
        self._dragging_guide_is_new: bool = False
        # While a guide is dragged, the gesture works on this COPY of the plan's guides
        # and paints it; the scene's list changes only when the gesture ends, as ONE
        # set_guides operation = one undo step (#833). None outside a gesture.
        self._guide_draft: list[GuideLine] | None = None
        self._hovered_guide: GuideLine | None = None  # guide under cursor

        # Theme colors for overlays (defaults; overridden by apply_theme_colors)
        self._grid_color = QColor(200, 200, 200, 100)
        self._grid_major_color = QColor(180, 180, 180, 150)
        self._canvas_border_color = QColor("#666666")
        self._scale_bar_fg = QColor(40, 40, 40)
        self._scale_bar_outline = QColor(255, 255, 255, 220)

        # Soil health overlay (US-12.10b) — view-level so it's excluded from
        # exports (PNG/SVG/PDF/print) which all go through scene.render().
        self._soil_overlay_visible: bool = False
        self._soil_overlay_param: str = PARAM_OVERALL
        self._soil_service: SoilService | None = None
        # US-12.10e: seasonal reminder badges, keyed by bed UUID.
        self._soil_badges: dict[str, SoilBadgeItem] = {}

        # Set up view properties
        self._setup_view()

    def _setup_tools(self) -> None:
        """Register and initialize drawing tools."""
        from open_garden_planner.ui.canvas.plant_grid_tool import PlantGridTool

        # Register basic tools
        self._tool_manager.register_tool(SelectTool(self))
        self._tool_manager.register_tool(PlantGridTool(self, self._canvas_scene))
        self._tool_manager.register_tool(MeasureTool(self))
        self._tool_manager.register_tool(ConstraintTool(self))
        self._tool_manager.register_tool(EdgeLengthConstraintTool(self))
        self._tool_manager.register_tool(HorizontalConstraintTool(self))
        self._tool_manager.register_tool(VerticalConstraintTool(self))
        self._tool_manager.register_tool(CoincidentConstraintTool(self))
        self._tool_manager.register_tool(EqualConstraintTool(self))
        self._tool_manager.register_tool(FixedConstraintTool(self))
        self._tool_manager.register_tool(HorizontalDistanceConstraintTool(self))
        self._tool_manager.register_tool(VerticalDistanceConstraintTool(self))
        self._tool_manager.register_tool(ParallelConstraintTool(self))
        self._tool_manager.register_tool(PerpendicularConstraintTool(self))
        self._tool_manager.register_tool(AngleConstraintTool(self))
        self._tool_manager.register_tool(SymmetryConstraintTool(self))

        # Register construction geometry tools
        self._tool_manager.register_tool(ConstructionLineTool(self))
        self._tool_manager.register_tool(ConstructionCircleTool(self))

        # Register CAD editing tools
        self._tool_manager.register_tool(TrimExtendTool(self))
        self._tool_manager.register_tool(OffsetTool(self))
        # Split a closed shape along a two-point cutting line (#664).
        self._split_tool = SplitShapeTool(self)
        self._tool_manager.register_tool(self._split_tool)
        # Phase 13 Package B (US-B3): fillet & chamfer corner editors.
        self._tool_manager.register_tool(FilletTool(self))
        self._tool_manager.register_tool(ChamferTool(self))
        # Phase 13 Package B (US-B4): mirror selection across an axis.
        self._tool_manager.register_tool(MirrorTool(self))

        # Register generic shape tools
        rect_tool = RectangleTool(self, object_type=ObjectType.GENERIC_RECTANGLE)
        rect_tool.shortcut = "R"
        self._tool_manager.register_tool(rect_tool)

        poly_tool = PolygonTool(self, object_type=ObjectType.GENERIC_POLYGON)
        poly_tool.shortcut = "P"
        self._tool_manager.register_tool(poly_tool)

        circle_tool = CircleTool(self, object_type=ObjectType.GENERIC_CIRCLE)
        circle_tool.shortcut = "C"
        self._tool_manager.register_tool(circle_tool)

        ellipse_tool = EllipseTool(self, object_type=ObjectType.GENERIC_ELLIPSE)
        ellipse_tool.shortcut = "E"
        self._tool_manager.register_tool(ellipse_tool)

        # Phase 13 Package B (US-B2): 3-point arc tool.
        arc_tool = ArcTool(self)
        self._tool_manager.register_tool(arc_tool)

        # Phase 13 Package B (US-B1): cubic Bezier pen tool.
        bezier_tool = BezierTool(self)
        self._tool_manager.register_tool(bezier_tool)

        text_tool = TextTool(self)
        self._tool_manager.register_tool(text_tool)

        callout_tool = CalloutTool(self)
        self._tool_manager.register_tool(callout_tool)

        journal_pin_tool = JournalPinTool(self)
        self._tool_manager.register_tool(journal_pin_tool)

        self._tool_manager.register_tool(ReferencePointTool(self))

        # Register property object tools (polygon-based)
        house_tool = PolygonTool(self, object_type=ObjectType.HOUSE)
        house_tool.tool_type = ToolType.HOUSE
        house_tool.display_name = self.tr("House")
        house_tool.shortcut = "H"
        self._tool_manager.register_tool(house_tool)

        garage_tool = PolygonTool(self, object_type=ObjectType.GARAGE_SHED)
        garage_tool.tool_type = ToolType.GARAGE_SHED
        garage_tool.display_name = self.tr("Garage/Shed")
        self._tool_manager.register_tool(garage_tool)

        terrace_tool = PolygonTool(self, object_type=ObjectType.TERRACE_PATIO)
        terrace_tool.tool_type = ToolType.TERRACE_PATIO
        terrace_tool.display_name = self.tr("Terrace/Patio")
        terrace_tool.shortcut = "T"
        self._tool_manager.register_tool(terrace_tool)

        driveway_tool = PolygonTool(self, object_type=ObjectType.DRIVEWAY)
        driveway_tool.tool_type = ToolType.DRIVEWAY
        driveway_tool.display_name = self.tr("Driveway")
        driveway_tool.shortcut = "D"
        self._tool_manager.register_tool(driveway_tool)

        pond_tool = PolygonTool(self, object_type=ObjectType.POND_POOL)
        pond_tool.tool_type = ToolType.POND_POOL
        pond_tool.display_name = self.tr("Pond/Pool")
        self._tool_manager.register_tool(pond_tool)

        greenhouse_tool = PolygonTool(self, object_type=ObjectType.GREENHOUSE)
        greenhouse_tool.tool_type = ToolType.GREENHOUSE
        greenhouse_tool.display_name = self.tr("Greenhouse")
        self._tool_manager.register_tool(greenhouse_tool)

        garden_bed_tool = PolygonTool(self, object_type=ObjectType.GARDEN_BED)
        garden_bed_tool.tool_type = ToolType.GARDEN_BED
        garden_bed_tool.display_name = self.tr("Garden Bed")
        # Shortcut freed in Phase 13 B1 — "B" now maps to Bezier per the
        # CAD-tool convention (Inkscape / Illustrator / Figma). Garden
        # Bed remains accessible from the Beds & Surfaces gallery.
        garden_bed_tool.shortcut = ""
        self._tool_manager.register_tool(garden_bed_tool)

        lawn_tool = PolygonTool(self, object_type=ObjectType.LAWN)
        lawn_tool.tool_type = ToolType.LAWN
        lawn_tool.display_name = self.tr("Lawn")
        self._tool_manager.register_tool(lawn_tool)

        mulch_tool = PolygonTool(self, object_type=ObjectType.MULCH)
        mulch_tool.tool_type = ToolType.MULCH
        mulch_tool.display_name = self.tr("Mulch")
        self._tool_manager.register_tool(mulch_tool)

        # Register property object tools (polyline-based)
        fence_tool = PolylineTool(self, object_type=ObjectType.FENCE)
        fence_tool.tool_type = ToolType.FENCE
        fence_tool.display_name = self.tr("Fence")
        fence_tool.shortcut = "F"
        self._tool_manager.register_tool(fence_tool)

        wall_tool = PolylineTool(self, object_type=ObjectType.WALL)
        wall_tool.tool_type = ToolType.WALL
        wall_tool.display_name = self.tr("Wall")
        wall_tool.shortcut = "W"
        self._tool_manager.register_tool(wall_tool)

        path_tool = PolylineTool(self, object_type=ObjectType.PATH)
        path_tool.tool_type = ToolType.PATH
        path_tool.display_name = self.tr("Path")
        path_tool.shortcut = "L"
        self._tool_manager.register_tool(path_tool)

        # A string of lights is a line: a post at every click (L5.4, #389)
        string_tool = PolylineTool(self, object_type=ObjectType.STRING_LIGHTS)
        string_tool.tool_type = ToolType.STRING_LIGHTS
        string_tool.display_name = self.tr("String Lights")
        self._tool_manager.register_tool(string_tool)

        # Register plant tools (circle-based)
        tree_tool = CircleTool(self, object_type=ObjectType.TREE)
        tree_tool.tool_type = ToolType.TREE
        tree_tool.display_name = self.tr("Tree")
        tree_tool.shortcut = "1"
        self._tool_manager.register_tool(tree_tool)

        shrub_tool = CircleTool(self, object_type=ObjectType.SHRUB)
        shrub_tool.tool_type = ToolType.SHRUB
        shrub_tool.display_name = self.tr("Shrub")
        shrub_tool.shortcut = "2"
        self._tool_manager.register_tool(shrub_tool)

        perennial_tool = CircleTool(self, object_type=ObjectType.PERENNIAL)
        perennial_tool.tool_type = ToolType.PERENNIAL
        perennial_tool.display_name = self.tr("Perennial")
        perennial_tool.shortcut = "3"
        self._tool_manager.register_tool(perennial_tool)

        # Register hedge polygon tool (polygon-based, tiled texture)
        hedge_tool = PolygonTool(self, object_type=ObjectType.HEDGE_POLYGON)
        hedge_tool.tool_type = ToolType.HEDGE_POLYGON
        hedge_tool.display_name = self.tr("Hedge")
        self._tool_manager.register_tool(hedge_tool)

        # Register outdoor furniture tools (rectangle-based, SVG-rendered)
        rect_furniture = [
            (
                ObjectType.TABLE_RECTANGULAR,
                ToolType.TABLE_RECTANGULAR,
                self.tr("Table (Rectangular)"),
            ),
            (ObjectType.CHAIR, ToolType.CHAIR, self.tr("Chair")),
            (ObjectType.BENCH, ToolType.BENCH, self.tr("Bench")),
            (ObjectType.LOUNGER, ToolType.LOUNGER, self.tr("Lounger")),
            (ObjectType.SANDBOX, ToolType.SANDBOX, self.tr("Sandbox")),
            (ObjectType.HOT_TUB, ToolType.HOT_TUB, self.tr("Hot Tub")),
            (ObjectType.SWING, ToolType.SWING, self.tr("Swing")),
            (ObjectType.PICNIC_TABLE, ToolType.PICNIC_TABLE, self.tr("Picnic Table")),
            (ObjectType.HAMMOCK, ToolType.HAMMOCK, self.tr("Hammock")),
        ]
        for obj_type, tool_type, display_name in rect_furniture:
            tool = RectangleTool(self, object_type=obj_type)
            tool.tool_type = tool_type
            tool.display_name = display_name
            self._tool_manager.register_tool(tool)

        # Register round furniture tools (circle-based, SVG-rendered)
        circle_furniture = [
            (ObjectType.TABLE_ROUND, ToolType.TABLE_ROUND, self.tr("Table (Round)")),
            (ObjectType.PARASOL, ToolType.PARASOL, self.tr("Parasol")),
            (ObjectType.BBQ_GRILL, ToolType.BBQ_GRILL, self.tr("BBQ/Grill")),
            (ObjectType.FIRE_PIT, ToolType.FIRE_PIT, self.tr("Fire Pit")),
            (ObjectType.PLANTER_POT, ToolType.PLANTER_POT, self.tr("Planter/Pot")),
            (ObjectType.TRAMPOLINE, ToolType.TRAMPOLINE, self.tr("Trampoline")),
            (ObjectType.GARDEN_LIGHT, ToolType.GARDEN_LIGHT, self.tr("Garden Light")),
        ]
        for obj_type, tool_type, display_name in circle_furniture:
            tool = CircleTool(self, object_type=obj_type)
            tool.tool_type = tool_type
            tool.display_name = display_name
            self._tool_manager.register_tool(tool)

        # Register garden infrastructure tools (SVG-rendered)
        rect_infrastructure = [
            (ObjectType.RAISED_BED, ToolType.RAISED_BED, self.tr("Raised Bed")),
            (ObjectType.COMPOST_BIN, ToolType.COMPOST_BIN, self.tr("Compost Bin")),
            (ObjectType.COLD_FRAME, ToolType.COLD_FRAME, self.tr("Cold Frame")),
            (ObjectType.TOOL_SHED, ToolType.TOOL_SHED, self.tr("Tool Shed")),
            (ObjectType.WHEELBARROW, ToolType.WHEELBARROW, self.tr("Wheelbarrow")),
            (ObjectType.PERGOLA, ToolType.PERGOLA, self.tr("Pergola")),
        ]
        for obj_type, tool_type, display_name in rect_infrastructure:
            tool = RectangleTool(self, object_type=obj_type)
            tool.tool_type = tool_type
            tool.display_name = display_name
            self._tool_manager.register_tool(tool)

        circle_infrastructure = [
            (ObjectType.RAIN_BARREL, ToolType.RAIN_BARREL, self.tr("Rain Barrel")),
            (ObjectType.WATER_TAP, ToolType.WATER_TAP, self.tr("Water Tap")),
            (ObjectType.BIRD_BATH, ToolType.BIRD_BATH, self.tr("Bird Bath")),
        ]
        for obj_type, tool_type, display_name in circle_infrastructure:
            tool = CircleTool(self, object_type=obj_type)
            tool.tool_type = tool_type
            tool.display_name = display_name
            self._tool_manager.register_tool(tool)

        # Register vertical & container gardening tools (US-C3). Containers,
        # wall planters, and trellises are plain shape items tagged with their
        # ObjectType (same pattern as raised beds), so they ride the existing
        # RectangleTool / CircleTool.
        rect_containers = [
            (ObjectType.CONTAINER, ToolType.CONTAINER_RECT, self.tr("Container")),
            (ObjectType.WALL_PLANTER, ToolType.WALL_PLANTER, self.tr("Wall Planter")),
            (ObjectType.TRELLIS, ToolType.TRELLIS, self.tr("Trellis")),
        ]
        for obj_type, tool_type, display_name in rect_containers:
            tool = RectangleTool(self, object_type=obj_type)
            tool.tool_type = tool_type
            tool.display_name = display_name
            self._tool_manager.register_tool(tool)

        round_container = CircleTool(self, object_type=ObjectType.CONTAINER_ROUND)
        round_container.tool_type = ToolType.CONTAINER_ROUND
        round_container.display_name = self.tr("Round Container")
        self._tool_manager.register_tool(round_container)

        # Connect tool change signal
        self._tool_manager.tool_changed.connect(self.tool_changed.emit)
        self._tool_manager.tool_type_changed.connect(self.tool_type_changed.emit)

        # Set default tool
        self._tool_manager.set_active_tool(ToolType.SELECT)

    @property
    def is_interacting(self) -> bool:
        """True while a pointer drag, handle drag, or pan is actively in progress."""
        buttons = QApplication.mouseButtons()
        if self._panning and bool(buttons & Qt.MouseButton.MiddleButton):
            return True
        return bool(buttons & Qt.MouseButton.LeftButton) and bool(
            self._drag_start_positions
            or self._drill_drag_item is not None
            or self._active_drag_handle is not None
            or self._panning
        )

    def _setup_view(self) -> None:
        """Configure view properties."""
        # Rendering quality
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # View behavior
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)

        # Scrollbars
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # Enable mouse tracking for coordinate updates
        self.setMouseTracking(True)

        # Enable keyboard focus for key events (arrows)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Flip Y-axis for CAD convention (origin bottom-left, Y up)
        self._apply_transform()

        # Use minimal updates — only repaint dirty regions
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate
        )

        # Accept drops from gallery panel
        self.setAcceptDrops(True)

        # Pinch-to-zoom and two-finger pan (#321): the viewport is the widget the
        # touch points land on, so it is where touch events are accepted and where
        # the gesture filter sits. Off means Qt keeps synthesising mouse events.
        self.set_touch_gestures_enabled(self._touch_gestures_enabled)

    def apply_theme_colors(self, colors: dict[str, str]) -> None:
        """Update overlay colors from the theme palette.

        Args:
            colors: Theme color dictionary from ThemeColors
        """
        if "grid_line" in colors:
            c = QColor(colors["grid_line"])
            c.setAlpha(100)
            self._grid_color = c
        if "grid_line_major" in colors:
            c = QColor(colors["grid_line_major"])
            c.setAlpha(150)
            self._grid_major_color = c
        if "canvas_border" in colors:
            self._canvas_border_color = QColor(colors["canvas_border"])
        if "scale_bar_fg" in colors:
            self._scale_bar_fg = QColor(colors["scale_bar_fg"])
        if "scale_bar_outline" in colors:
            c = QColor(colors["scale_bar_outline"])
            c.setAlpha(220)
            self._scale_bar_outline = c

        # Also propagate to the scene
        self._canvas_scene.apply_theme_colors(colors)
        self.viewport().update()

    def _apply_transform(self) -> None:
        """Apply the current transform including Y-flip and zoom."""
        transform = QTransform()
        # Scale for zoom
        transform.scale(self._zoom_factor, -self._zoom_factor)  # Negative Y for flip
        # Translate to put origin at bottom-left after flip
        transform.translate(0, -self._canvas_scene.height_cm)
        self.setTransform(transform)
        self._refresh_dense_vertex_overlays()
        self._refresh_edit_handles()

    def _refresh_edit_handles(self) -> None:
        """Refresh screen-sized editing affordances after selection or zoom (#840)."""
        if not hasattr(self, "_drill_down_item"):
            return
        scene = self.scene()
        if not isinstance(scene, CanvasScene):
            return
        from .items.group_item import selection_tree

        scene.invalidate_edit_decoration_covers()
        for item in selection_tree(scene.selectedItems()):
            for name in ("update_resize_handles", "update_rotation_handle"):
                refresh = getattr(item, name, None)
                if refresh is not None:
                    refresh()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        """Keep a dense vertex-edit sample tied to the visible viewport pixels."""
        super().scrollContentsBy(dx, dy)
        self._refresh_dense_vertex_overlays()
        if not self._sun_legend_rect.isEmpty():
            # Qt scrolls the viewport's pixels and repaints the strip that
            # came into view. The key stands still on the viewport: what was
            # scrolled away with the plan and where it belongs are painted again.
            stale = self._sun_legend_rect.adjusted(-2, -2, 2, 2)
            viewport = self.viewport()
            if viewport is not None:
                viewport.update(stale.united(stale.translated(dx, dy)))

    def _refresh_dense_vertex_overlays(self) -> None:
        """Ask every selected item with a bounded overlay to re-sample (#551)."""
        scene = self.scene()
        if scene is None:
            return
        for item in scene.selectedItems():
            refresh = getattr(item, "refresh_vertex_edit_overlay", None)
            if callable(refresh):
                refresh()

    # Properties

    # Ruler strip width/height in viewport pixels
    RULER_SIZE: int = 20

    @property
    def zoom_factor(self) -> float:
        """Current zoom factor (1.0 = 100%)."""
        return self._zoom_factor

    @property
    def zoom_percent(self) -> float:
        """Current zoom as percentage."""
        return self._zoom_factor * 100.0

    @property
    def guides_visible(self) -> bool:
        """Whether guide lines and rulers are visible."""
        return self._guides_visible

    def set_guides_visible(self, visible: bool) -> None:
        """Show or hide guide lines and rulers.

        Args:
            visible: Whether guides should be shown.
        """
        self._guides_visible = visible
        self.viewport().update()

    @property
    def grid_visible(self) -> bool:
        """Whether the grid is visible."""
        return self._grid_visible

    @property
    def snap_enabled(self) -> bool:
        """Whether snap to grid is enabled."""
        return self._snap_enabled

    @property
    def object_snap_enabled(self) -> bool:
        """Whether snap to objects is enabled."""
        return self._object_snap_enabled

    @property
    def auto_assign_permaculture_layers(self) -> bool:
        """Whether a new plant gets its species' permaculture layer.

        One view-level seam for the window's project manager: the drop path
        and the Plant Grid both ask here instead of each reaching through
        ``window()._project_manager`` (#1005).
        """
        manager = getattr(self.window(), "_project_manager", None)
        return bool(getattr(manager, "auto_assign_permaculture_layers", False))

    @property
    def grid_size(self) -> float:
        """Current grid size in centimeters."""
        return self._grid_size

    @property
    def scale_bar_visible(self) -> bool:
        """Whether the scale bar is visible."""
        return self._scale_bar_visible

    @property
    def tool_manager(self) -> ToolManager:
        """The tool manager for this view."""
        return self._tool_manager

    @property
    def command_manager(self) -> CommandManager:
        """The command manager for undo/redo."""
        return self._command_manager

    def add_item(
        self,
        item: QGraphicsItem,
        item_type: str = "item",
        *,
        linked_items: list[QGraphicsItem] | None = None,
    ) -> CreateItemCommand:
        """Add an item (and any linked siblings, e.g. a HOUSE roof ridge) with undo support.

        Only the annotation placement tools still call this: the shape drawing
        tools commit through ``create_object`` (#1258), while Text/Callout keep
        their empty-placement cancellation (owner decision). It stays honestly
        counted by gate G1 until those tools are routed.
        """
        command = CreateItemCommand(self.scene(), item, item_type, linked_items=linked_items)
        self._command_manager.execute(command)
        return command

    def add_cancellable_item(
        self, item: QGraphicsItem, item_type: str = "item"
    ) -> CancellablePlacement:
        """Add an item whose creating tool may still cancel it (#904, #909).

        Same immediate execute as :meth:`add_item` — every placement tool
        relies on that contract — plus two bookkeeping facts that make a
        cancellation truly net-zero:

        * the scene suppresses only the synchronous placement's announcements.
          The editor's completion announces a kept annotation; other writers
          between placement and completion announce normally;
        * the document's unsaved-changes flag and the undo stack's mutation
          counter are snapshotted, so :meth:`discard_cancellable_placement`
          can put the flag back when nothing else happened.
        """
        project = getattr(self.window(), "_project_manager", None)
        dirty_before = project.is_dirty if project is not None else None
        self._canvas_scene.begin_plan_change_hold()
        try:
            command = CreateItemCommand(self._canvas_scene, item, item_type)
            self._command_manager.execute(command)
        finally:
            self._canvas_scene.end_plan_change_hold(commit=False)
        placement = CancellablePlacement(
            item=item,
            command=command,
            dirty_before=dirty_before,
            mutation_serial=self._command_manager.mutation_serial,
            dirty_serial=project.dirty_serial if project is not None else 0,
            plan_revision=self._canvas_scene.plan_revision,
        )
        self._cancellable_placement = placement
        return placement

    def commit_cancellable_placement(self, placement: CancellablePlacement) -> None:
        """Finish a placement that became a real annotation: announce its change."""
        if self._cancellable_placement is not placement:
            return
        self._cancellable_placement = None
        try:
            if placement.item.scene() is self._canvas_scene:
                self._canvas_scene.note_plan_changed()
        except RuntimeError:
            # A replaced document already destroyed the pending item.
            pass

    def finish_annotation_edits(self) -> None:
        """Flush inline text before save/history chooses the content to use."""
        from open_garden_planner.ui.canvas.items.callout_item import CalloutItem
        from open_garden_planner.ui.canvas.items.text_item import TextItem

        for item in self._canvas_scene.items():
            if isinstance(item, (TextItem, CalloutItem)):
                item.finish_editing()

    def discard_cancellable_placement(self, placement: CancellablePlacement) -> bool:
        """Take a cancelled placement off scene and stack, leaving no trace (#827, #909).

        The command is discarded FIRST and the item is removed only when the
        discard succeeded, so scene and history always move together. A
        refused discard (another command was pushed in between) keeps the
        item-plus-command pair and announces the gesture as the real change it
        then is. On success only the withdrawal's synchronous revision bumps
        are suppressed. The dirty flag is restored only if neither command
        nor project state changed in between.

        Returns ``True`` when the pair was fully withdrawn.
        """
        if self._cancellable_placement is not placement:
            return False
        # Suppress only our own synchronous withdrawal. Unrelated writers while
        # the user edits have already announced their changes normally.
        self._canvas_scene.begin_plan_change_hold()
        try:
            discarded = self._command_manager.discard(placement.command)
            if discarded:
                try:
                    still_in_scene = placement.item.scene() is self._canvas_scene
                except RuntimeError:
                    still_in_scene = False
                if still_in_scene:
                    self._canvas_scene.removeItem(placement.item)
        finally:
            self._canvas_scene.end_plan_change_hold(commit=False)
        if not discarded:
            self.commit_cancellable_placement(placement)
            return False
        self._cancellable_placement = None
        project = getattr(self.window(), "_project_manager", None)
        no_other_mutation = (
            self._command_manager.mutation_serial == placement.mutation_serial + 1
        )
        # The discard itself is one fresh dirty request; any other one is a
        # direct project edit (location, soil, tasks) made during the gesture.
        no_other_dirty_request = (
            project is not None
            and project.dirty_serial == placement.dirty_serial + 1
        )
        if (
            project is not None
            and placement.dirty_before is not None
            and no_other_mutation
            and no_other_dirty_request
            and self._canvas_scene.plan_revision == placement.plan_revision
        ):
            project.restore_dirty(placement.dirty_before)
        return True

    def request_soil_test(self, target_id: str, display_name: str = "") -> None:
        """Forward a soil-test request from a bed's context menu (US-12.10a).

        Emits ``soil_test_requested`` so the application (which owns the
        ``ProjectManager``) can open ``SoilTestDialog`` and execute the
        resulting ``AddSoilTestCommand``.
        """
        self.soil_test_requested.emit(target_id, display_name or "")

    def request_pest_log(self, target_id: str, display_name: str = "") -> None:
        """Forward a pest/disease-log request from an item's context menu (US-12.7)."""
        self.pest_log_requested.emit(target_id, display_name or "")

    def request_harvest_log(self, target_id: str, display_name: str = "") -> None:
        """Forward a harvest-log request from an item's context menu (US-C1)."""
        self.harvest_log_requested.emit(target_id, display_name or "")

    def request_succession_plan(self, bed_id: str, display_name: str = "") -> None:
        """Forward a succession-plan request from a bed's context menu (US-12.8)."""
        self.succession_plan_requested.emit(bed_id, display_name or "")

    def request_journal_note(self, scene_x: float, scene_y: float) -> None:
        """Forward a new-journal-note request from :class:`JournalPinTool` (US-12.9)."""
        self.journal_note_requested.emit(float(scene_x), float(scene_y))

    def request_journal_note_edit(self, note_id: str) -> None:
        """Forward an edit request for an existing pin's note (US-12.9)."""
        self.journal_note_edit_requested.emit(str(note_id))

    def request_journal_note_delete(self, note_id: str) -> None:
        """Forward a delete request for an existing pin's note (US-12.9)."""
        self.journal_note_delete_requested.emit(str(note_id))

    def drag_handle_at(self, scene_pos: QPointF) -> QGraphicsItem | None:
        """The visible drag handle under *scene_pos*, or None.

        ``QGraphicsScene.itemAt`` returns only the topmost item.  Constraint
        overlays are top-level scene items above the plan layer, while a
        polygon's vertex handles are children of the polygon item; an overlay
        at the same point therefore hides the handle from ``itemAt`` even
        though the handle is drawn above and must receive the press (#1319).
        Walk the stack and prefer the handle, exactly as ``_journal_pin_at``
        does for pins.
        """
        from open_garden_planner.ui.canvas.items.resize_handle import (
            DRAG_HANDLE_TYPES,
        )

        scene = self.scene()
        if scene is None:
            return None
        for candidate in scene.items(
            scene_pos, Qt.ItemSelectionMode.IntersectsItemShape,
            Qt.SortOrder.DescendingOrder, self.viewportTransform(),
        ):
            if isinstance(candidate, DRAG_HANDLE_TYPES) and candidate.isVisible():
                return candidate
        return None

    def _journal_pin_at(self, scene_pos: QPointF) -> QGraphicsItem | None:
        """The top-level journal pin under *scene_pos*, or None.

        The pin's local units are screen pixels. Supply the view's device
        transform so the query hits its painted head under zoom and the Y flip;
        an untransformed query tests a different place (#923). This walk
        it stops at a drag handle or another selectable item above the pin, and
        ignores a pin inside a group (the group is the click target there).
        """
        from open_garden_planner.ui.canvas.items.journal_pin_item import (
            JournalPinItem,
        )
        from open_garden_planner.ui.canvas.items.resize_handle import (
            DRAG_HANDLE_TYPES,
        )

        scene = self.scene()
        if scene is None:
            return None
        selectable = QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        for candidate in scene.items(
            scene_pos, Qt.ItemSelectionMode.IntersectsItemShape,
            Qt.SortOrder.DescendingOrder, self.viewportTransform(),
        ):
            if isinstance(candidate, DRAG_HANDLE_TYPES):
                return None
            if isinstance(candidate, JournalPinItem):
                if (
                    candidate.parentItem() is None
                    and candidate.isVisible()
                    and candidate.flags() & selectable
                ):
                    return candidate
                continue
            if candidate.parentItem() is None and candidate.flags() & selectable:
                return None
        return None

    def _finish_pin_drag(self) -> None:
        """Close a pin gesture and commit its one undo step, if it is open.

        Release normally arrives, but a release outside the viewport is not
        delivered to this widget. The next press closes a stale gesture so a
        later move cannot drag the previous pin.
        """
        if self._pin_drag_item is None:
            return
        self._pin_drag_item = None
        self._pin_drag_offset = QPointF()
        self._finalize_drag_move()

    def _begin_pin_interaction(
        self, pin: QGraphicsItem, scene_pos: QPointF, event: QMouseEvent
    ) -> None:
        """Select/toggle *pin* and start its drag, the way QGraphicsView would.

        Shift/Ctrl use the same toggle rule as every other item. A plain press
        replaces the selection and records the pin for :meth:`mouseMoveEvent`;
        release commits one ``MoveItemsCommand`` through the normal drag path.
        """
        multi = event.modifiers() & (
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        )
        if multi:
            pin.setSelected(not pin.isSelected())
        else:
            self.scene().clearSelection()
            pin.setSelected(True)
            if pin.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable:
                self._pin_drag_item = pin
                self._pin_drag_offset = pin.pos() - scene_pos
                self._drag_start_positions = {pin: pin.pos()}
                self._drag_start_undo_depth = self._command_manager.undo_depth
                self._constraint_propagated_starts.clear()
                self._drag_rotation_starts.clear()
                self._constraint_propagated_rotation_starts.clear()
                self._child_drag_angle_origins.clear()
                self._drag_rotation_carried_parents.clear()
        self.refresh_input_anchor()
        event.accept()

    def focus_on_journal_pin(self, note_id: str) -> None:
        """Center the viewport on the pin matching ``note_id`` (US-12.9)."""
        from open_garden_planner.ui.canvas.items.journal_pin_item import (
            JournalPinItem,
        )

        scene = self.scene()
        if scene is None:
            return
        for item in scene.items():
            if isinstance(item, JournalPinItem) and item.note_id == note_id:
                self.centerOn(item.pos())
                scene.clearSelection()
                item.setSelected(True)
                return

    @property
    def active_tool(self) -> object | None:
        """The currently active drawing tool."""
        return self._tool_manager.active_tool

    def set_active_tool(self, tool_type: ToolType, *, prompts: bool = True) -> None:
        """Set the active drawing tool.

        A toolbar click or ``Shift+S`` arms Split for the current selection.
        An empty selection arms it for the whole scene. ``prompts`` False: the
        activation opens no window (an agent's ``set_active_tool``, #824).
        """
        if tool_type is ToolType.SPLIT:
            selected = self.effective_selection()
            self._activate_tool_direct(ToolType.SPLIT, prompts=prompts)
            self._split_tool.prepare(selected or None)
            return
        self._activate_tool_direct(tool_type, prompts=prompts)

    def _escape_inner_mode(self) -> bool:
        """Leave ONE of Esc's narrower modes; False when none is active.

        In this order: a running calibration is cancelled, a shape in vertex
        editing leaves it (the drilled-down member when a drill-down is
        active), a group drill-down returns to the group. One mode per press.
        """
        if self._canvas_scene.is_calibrating:
            self._canvas_scene.cancel_calibration()
            return True
        for item in self.effective_selection():
            if hasattr(item, "is_vertex_edit_mode") and item.is_vertex_edit_mode:
                item.exit_vertex_edit_mode()
                return True
        if self._drill_down_item is not None:
            self.end_group_drill_down()
            return True
        return False

    def handle_escape(self) -> bool:
        """What an Esc means to the canvas when the canvas does not have the key.

        The main window calls this for an Esc no focused widget consumed: the
        keyboard focus is usually in a panel right after a tool was picked or
        while a drilled-down member is being edited, and one Esc must do the
        same thing there as on the canvas - leave the innermost mode, else end
        the tool. Returns False when there was nothing to leave.
        """
        return self._escape_inner_mode() or self.return_to_select_tool()

    def return_to_select_tool(self) -> bool:
        """End the active tool and make Select active; False if it already is.

        This is Esc's last meaning for every tool - drawing, object placing,
        CAD and constraint tools alike. Deactivating a tool cancels its
        gesture, so no half-drawn preview survives.
        """
        tool = self._tool_manager.active_tool
        if getattr(tool, "tool_type", None) is ToolType.SELECT:
            return False
        self.set_active_tool(ToolType.SELECT)
        return True

    def _activate_tool_direct(self, tool_type: ToolType, *, prompts: bool = True) -> None:
        """Switch tools without any extra policy around the target tool."""
        self._tool_manager.set_active_tool(tool_type, prompts=prompts)
        # Refresh the typed-input anchor (Package A US-A1/A2): previous
        # tool's last_point is stale when switching tools.
        self.refresh_input_anchor()
        # Clear any pending typed input from the previous tool.
        self._input_buffer.clear()
        # The Dist/Angle prompt belongs to the previous tool's gesture. It is
        # re-shown by the next mouse move if the new tool wants one; without
        # this an Esc pressed with the mouse at rest left it over Select.
        if self._dynamic_overlay is not None:
            self._dynamic_overlay.hide_overlay()

    # Zoom methods

    def set_zoom(self, factor: float) -> None:
        """Set zoom to a specific factor.

        Args:
            factor: Zoom factor (1.0 = 100%)
        """
        factor = max(self.min_zoom, min(self.max_zoom, factor))
        self._zoom_factor = factor
        self._apply_transform()
        self.zoom_changed.emit(self.zoom_percent)

    def zoom_in(self, factor: float = 1.1) -> None:
        """Zoom in by the given factor.

        Args:
            factor: Zoom multiplier (default 1.1 for smooth zooming)
        """
        self.set_zoom(self._zoom_factor * factor)

    def zoom_out(self, factor: float = 1.1) -> None:
        """Zoom out by the given factor.

        Args:
            factor: Zoom divisor (default 1.1 for smooth zooming)
        """
        self.set_zoom(self._zoom_factor / factor)

    def _zoom_at(self, anchor: QPointF, factor: float) -> None:
        """Zoom by ``factor``, keeping the scene point under ``anchor`` fixed.

        THE one anchored-zoom path: the mouse wheel and the pinch gesture both
        call it, so anchoring, clamping and the ``zoom_changed`` signal stay
        identical (issue #321). ``anchor`` is in viewport pixels.

        The body is the wheel's, with two differences stated here: a zoom that a
        limit did not change returns early (nothing to re-apply or re-emit), and
        the scrollbar compensation rounds rather than truncates its integer step.
        """
        new_zoom = max(self.min_zoom, min(self.max_zoom, self._zoom_factor * factor))
        if new_zoom == self._zoom_factor:
            return
        old_scene_pos = self.mapToScene(anchor.toPoint())
        self._zoom_factor = new_zoom
        self._apply_transform()
        self.zoom_changed.emit(self.zoom_percent)
        # Scroll so the point under the anchor stays in the same screen position.
        new_scene_pos = self.mapToScene(anchor.toPoint())
        scroll_delta = old_scene_pos - new_scene_pos
        self.horizontalScrollBar().setValue(
            self.horizontalScrollBar().value()
            + round(scroll_delta.x() * self._zoom_factor)
        )
        self.verticalScrollBar().setValue(
            self.verticalScrollBar().value()
            - round(scroll_delta.y() * self._zoom_factor)
        )

    def _pan_by(self, delta: QPointF) -> None:
        """Scroll the plan by a drag of ``delta`` viewport pixels.

        THE one pan path: the middle mouse button and the two-finger gesture both
        call it, so scrollbars (and the minimap that listens to them) move alike
        (issue #321). Map two points to scene so any transform — zoom, Y-flip —
        is handled, and move opposite the finger.
        """
        center = self.viewport().rect().center()
        scene_before = self.mapToScene(center)
        scene_after = self.mapToScene(
            QPoint(round(center.x() + delta.x()), round(center.y() + delta.y()))
        )
        scene_delta = scene_before - scene_after
        self.centerOn(self.mapToScene(center) + scene_delta)

    # Touch gestures (issue #321)

    def set_touch_gestures_enabled(self, enabled: bool) -> None:
        """Accept pinch-to-zoom and two-finger pan on the canvas viewport.

        Qt's **own pinch recognizer** does the arbitration a hand-written state
        machine gets wrong: it starts only when a second finger arrives, so a
        single-finger tap or drag is never claimed and keeps arriving as a
        synthesised mouse event — the tools' own path. With the preference off
        nothing is grabbed and the viewport is exactly as it was before #321.
        """
        self._touch_gestures_enabled = enabled
        viewport = self.viewport()
        if enabled:
            viewport.grabGesture(Qt.GestureType.PinchGesture)
            viewport.installEventFilter(self)
        else:
            viewport.ungrabGesture(Qt.GestureType.PinchGesture)
            viewport.removeEventFilter(self)
            self._end_pinch()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Route pinch gestures and native trackpad gestures to the handlers."""
        if self._touch_gestures_enabled and watched is self.viewport():
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress:
                # The first finger of a pinch is Qt's synthesised mouse press; remember
                # where it landed and what it is about to change, so the pinch can
                # release it (and put back a move) instead of dragging. PyQt6 has no
                # source() accessor, so a real mouse press is tracked too: a mouse
                # button held while a pinch starts is an interaction the gesture owns.
                mouse = cast(QMouseEvent, event)
                self._touch_mouse_press = (mouse.position(), mouse.button())
                scene = self.scene()
                self._touch_press_selection = list(scene.selectedItems()) if scene else []
                # The selection is cleared only when no SELECTABLE item is under the
                # press (the SelectTool rule); labels, badges and locked items do not
                # count, or a pinch over one would fail to restore the selection.
                self._touch_press_on_item = bool(scene) and any(
                    item.isVisible()
                    and item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                    for item in scene.items(self.mapToScene(mouse.position().toPoint()))
                )
                return False
            if kind == QEvent.Type.MouseButtonRelease:
                self._touch_mouse_press = None
                return False
            if kind == QEvent.Type.Gesture:
                return self._gesture(cast(QGestureEvent, event))
            if kind == QEvent.Type.NativeGesture:
                return self._native_gesture(cast(QNativeGestureEvent, event))
        return super().eventFilter(watched, event)

    def _gesture(self, event: QGestureEvent) -> bool:
        """Apply an active pinch: pan by the fingers' movement, then zoom about them.

        ``totalScaleFactor`` is cumulative over the gesture, so the factor applied
        per step is the ratio to the last one; the fingers' centre moves with a
        plain two-finger drag, which is the pan. Pan first (the content follows
        the fingers), then zoom about their new centre — the other order leaves
        a ``(1 - ratio) * delta`` drift on a pinch that also moves.

        Qt reports the centre in **global** coordinates (its recognizer averages
        ``globalPosition``), so it is mapped to the viewport here, once, before
        anything treats it as a viewport point.
        """
        handled = False
        for gesture in event.gestures():
            if gesture.gestureType() != Qt.GestureType.PinchGesture:
                continue
            if not isinstance(gesture, QPinchGesture):
                # A garbage-collected synthetic Python gesture can come back as a
                # bare QGesture; treating it as a pinch would abort the process.
                event.accept(gesture)
                handled = True
                continue
            pinch = gesture
            state = pinch.state()
            if state == Qt.GestureState.GestureStarted:
                # A pinch must not drag what the first finger touched: release the
                # press Qt synthesised for it, at the point it was made.
                self._cancel_touch_press()
                self._pinch_scale = pinch.totalScaleFactor()
                self._pinch_center = self._viewport_point(pinch)
            elif state in (
                Qt.GestureState.GestureFinished,
                Qt.GestureState.GestureCanceled,
            ):
                self._end_pinch()
            else:
                self._apply_pinch(pinch)
            event.accept(pinch)
            handled = True
        return handled

    def _apply_pinch(self, pinch: QPinchGesture) -> None:
        """One update of an active pinch (or the first one seen after enabling)."""
        center = self._viewport_point(pinch)
        total = pinch.totalScaleFactor()
        if self._pinch_scale is None or self._pinch_center is None:
            # Enabled while the fingers were already down (or a GestureStarted was
            # missed): adopt them, move nothing — but still cancel the first finger.
            self._cancel_touch_press()
            self._pinch_scale, self._pinch_center = total, center
            return
        delta = center - self._pinch_center
        if not delta.isNull():
            self._pan_by(delta)
        if self._pinch_scale > 0.0 and total > 0.0:
            factor = total / self._pinch_scale
            if factor != 1.0:
                self._zoom_at(center, factor)
            self._pinch_scale = total
        self._pinch_center = center

    def _viewport_point(self, pinch: QPinchGesture) -> QPointF:
        """The gesture's centre in viewport pixels (Qt reports it in global ones)."""
        return QPointF(self.viewport().mapFromGlobal(pinch.centerPoint().toPoint()))

    def _cancel_touch_press(self) -> None:
        """Release the synthesised press of the first finger, at its own press point.

        Qt synthesises a mouse press for the first touch point before a second
        finger can start a pinch. Without this the whole pinch drags (or draws
        with) whatever the first finger landed on. The live half is undone
        first — a moved item is put back and its pending undo step never exists —
        then the tool rolls back its pointer press, and the
        release ends the interaction where it began. A resize/rotate/vertex handle is
        the one thing not reverted: its normal release finalizes the edit as one
        undo step (§8.9.12).
        """
        press = self._touch_mouse_press
        self._touch_mouse_press = None
        if press is None:
            return
        self._cancel_pointer_interaction()
        tool = self._tool_manager.active_tool
        if tool is not None:
            tool.cancel_pointer_press()
        position, button = press
        if button != Qt.MouseButton.NoButton:
            QApplication.sendEvent(
                self.viewport(),
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    position,
                    QPointF(self.viewport().mapToGlobal(position.toPoint())),
                    button,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                ),
            )
        # A rotation handle's release has now recorded its partner corrections.
        self._constraint_propagated_starts.clear()
        self._constraint_propagated_rotation_starts.clear()
        self._child_drag_angle_origins.clear()
        self._drag_rotation_carried_parents.clear()
        self._drag_rotation_starts.clear()
        scene = self.scene()
        if not self._touch_press_on_item and scene is not None:
            for item in self._touch_press_selection:
                if item.scene() is scene:
                    item.setSelected(True)
        self._touch_press_selection = []
        self._touch_press_on_item = False

    def _cancel_pointer_interaction(self) -> None:
        """Undo the live part of a drag the first finger began, before its release.

        Items are put back where the drag started; the dictionaries are cleared so
        the release's ``_finalize_drag_move`` sees no delta and pushes no undo step.
        Constraint-propagated partners and plants moved with a parent are restored
        too. A **handle** drag is the exception: its live edit (which may move the
        parent's ``pos`` while resizing about the opposite corner) must keep the
        geometry the handle applied, so only the move bookkeeping is cleared and
        the handle's own release commits the anchored edit as one step.
        """
        from open_garden_planner.core.commands import _apply_item_angle

        if self._active_drag_handle is None:
            for moved in (
                self._drag_start_positions,
                self._constraint_propagated_starts,
                self._child_drag_origins,
            ):
                for item, start in moved.items():
                    if item.scene() is not None:
                        item.setPos(start)
            for item, start_angle in (
                self._drag_rotation_starts
                | self._constraint_propagated_rotation_starts
                | self._child_drag_angle_origins
            ).items():
                if item.scene() is not None:
                    _apply_item_angle(item, start_angle)
        self._drag_start_positions.clear()
        # Rotation history collects these snapshots on the synthetic release.
        # Keep them until the handle has committed angle and partners together.
        if self._rotating_item is None:
            self._constraint_propagated_starts.clear()
            self._constraint_propagated_rotation_starts.clear()
            self._child_drag_origins.clear()
            self._child_drag_angle_origins.clear()
            self._drag_rotation_carried_parents.clear()
        self._drag_rotation_starts.clear()
        self._drag_carried_points.clear()
        self._drag_carried_points_built = False
        self._thaw_fixed_drag_items()

    def _end_pinch(self) -> None:
        """Forget the active pinch's last values (finished, cancelled or disabled)."""
        self._pinch_scale = None
        self._pinch_center = None
        self._touch_mouse_press = None
        self._touch_press_selection = []
        self._touch_press_on_item = False

    def _native_gesture(self, event: QNativeGestureEvent) -> bool:
        """A trackpad pinch arrives as Qt's native zoom gesture, not as touch."""
        if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            factor = 1.0 + event.value()
            if factor > 0.0:
                self._zoom_at(event.position(), factor)
            event.accept()
            return True
        return False

    def reset_zoom(self) -> None:
        """Reset zoom to 100%."""
        self.set_zoom(1.0)

    def fit_in_view(self) -> None:
        """Fit the plan into the viewport area below and right of its rulers."""
        self._fit_scene_rect(self._canvas_scene.canvas_rect, clamp=False)

    def fit_rect_in_view(self, rect: QRectF) -> bool:
        """Fit a scene rectangle (centimetres, y north) into the viewport, as
        ``fit_in_view`` fits the plan (#824).

        The zoom is clamped to ``min_zoom``..``max_zoom``, so a tiny rectangle shows
        centred at the largest zoom instead of leaving ``zoom_factor`` out of range.

        Returns:
            True when the view changed; False for an empty rectangle or viewport.
        """
        return self._fit_scene_rect(rect, clamp=True)

    def _fit_scene_rect(self, rect: QRectF, *, clamp: bool) -> bool:
        viewport = self.viewport()
        if viewport is None:
            return False
        # The 8 px margin keeps edge strokes clear of chrome and scroll rounding.
        ruler = self.RULER_SIZE if self._guides_visible else 0
        available = QRectF(viewport.rect()).adjusted(ruler + 8, ruler + 8, -8, -8)
        if available.isEmpty() or rect.isEmpty():
            return False
        factor = min(available.width() / rect.width(), available.height() / rect.height())
        self._zoom_factor = max(self.min_zoom, min(self.max_zoom, factor)) if clamp else factor
        self._apply_transform()
        delta = (self.mapToScene(viewport.rect().center())
                 - self.mapToScene(available.center().toPoint()))
        self.centerOn(rect.center() + delta)
        self.zoom_changed.emit(self.zoom_percent)
        return True

    # Soil health overlay (US-12.10b)

    @property
    def soil_overlay_visible(self) -> bool:
        """Whether the soil-health canvas overlay is on."""
        return self._soil_overlay_visible

    @property
    def soil_overlay_param(self) -> str:
        """Current overlay parameter (one of :data:`ALL_PARAMS`)."""
        return self._soil_overlay_param

    def set_soil_service(self, service: SoilService | None) -> None:
        """Inject the long-lived ``SoilService`` used by the overlay.

        The overlay is a no-op until a service is supplied; the application
        wires this once after constructing both objects.
        """
        self._soil_service = service
        if not hasattr(self, "_soil_mismatch_timer"):
            self._soil_mismatch_timer = QTimer(self)
            self._soil_mismatch_timer.setSingleShot(True)
            self._soil_mismatch_timer.setInterval(500)
            self._soil_mismatch_timer.timeout.connect(self._on_soil_debounce_tick)
            if self._canvas_scene is not None:
                self._canvas_scene.changed.connect(self._on_scene_changed_for_soil)
        if self._soil_overlay_visible:
            self.viewport().update()
        self._update_soil_mismatches()
        self._update_soil_badges()

    def refresh_soil_mismatches(self) -> None:
        """Force an immediate mismatch recompute (call after a soil test is saved)."""
        self._update_soil_mismatches()

    def refresh_soil_badges(self) -> None:
        """Force an immediate overdue-badge recompute (call after a soil test is saved)."""
        self._update_soil_badges()

    def _on_scene_changed_for_soil(self, _rects: object = None) -> None:
        """Restart the soil-mismatch debounce on any scene change.

        Guarded against the C++ ``QTimer`` having been torn down already: during
        widget/app teardown the scene can still emit ``changed`` after the view's
        timer is deleted, and an unguarded access raises ``RuntimeError`` inside a
        Qt slot — which aborts the interpreter. (Was a bare lambda before.)
        """
        with contextlib.suppress(RuntimeError):
            self._soil_mismatch_timer.start()

    def _on_soil_debounce_tick(self) -> None:
        """Run by the 500 ms debounce timer; refreshes mismatch borders + badges."""
        if self.is_interacting:
            with contextlib.suppress(RuntimeError):
                self._soil_mismatch_timer.start()
            return
        self._update_soil_mismatches()
        self._update_soil_badges()

    def _update_soil_mismatches(self) -> None:
        """Recompute plant-soil mismatches for every bed and update their borders."""
        if self._soil_service is None or self._canvas_scene is None:
            return
        from open_garden_planner.core.object_types import is_bed_type
        from open_garden_planner.models.plant_data import PlantSpeciesData
        from open_garden_planner.services.soil_service import SoilService
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        all_items = list(self._canvas_scene.items())
        present_by_id = {
            str(iid): it
            for it in all_items
            if (iid := getattr(it, "item_id", None)) is not None
            and self._canvas_scene.is_present(it)
        }
        for item in all_items:
            if not isinstance(item, GardenItemMixin):
                continue
            if not is_bed_type(getattr(item, "object_type", None)):
                continue
            bed_id = str(getattr(item, "item_id", ""))
            record = self._soil_service.get_effective_record(bed_id)
            child_ids = {str(c) for c in getattr(item, "_child_item_ids", [])}
            specs: list[PlantSpeciesData] = []
            for cid in child_ids:
                child = present_by_id.get(cid)
                if child is None:
                    continue
                ps_dict = getattr(child, "metadata", {}).get("plant_species")
                if ps_dict and isinstance(ps_dict, dict):
                    with contextlib.suppress(Exception):
                        specs.append(PlantSpeciesData.from_dict(ps_dict))
            mismatches = SoilService.get_mismatched_plants(record, specs)
            total_reasons = sum(len(reasons) for _, reasons in mismatches)
            level: str | None = None
            if total_reasons == 1:
                level = "warning"
            elif total_reasons >= 2:
                level = "critical"
            if mismatches:
                tip_lines = [r for _, reasons in mismatches for r in reasons]
                new_tooltip = "\n".join(tip_lines)
            else:
                new_tooltip = ""

            # Idempotent: this method is called unconditionally every
            # soil-debounce tick (~500 ms). An unconditional update() makes
            # the scene emit `changed`, which restarts the same debounce
            # timer that called us — a self-sustaining idle loop (issue
            # #305; measured: one never-selected bed = 16 `changed`/4 s
            # forever). Only touch the item when something the user could
            # observe actually changed. (setToolTip alone does not emit
            # `changed` — measured — but is guarded for the same invariant.)
            prev_level = getattr(item, "_soil_mismatch_level", None)
            item._soil_mismatch_level = level
            if item.toolTip() != new_tooltip:
                item.setToolTip(new_tooltip)
            if level != prev_level:
                item.update()

    def _update_soil_badges(self, today: date | None = None) -> None:
        """Recompute seasonal-reminder badges for every bed (US-12.10e)."""
        if self._soil_service is None or self._canvas_scene is None:
            return
        from open_garden_planner.ui.canvas.items.soil_badge_item import SoilBadgeItem

        eval_date = today if today is not None else date.today()
        present_bed_ids: set[str] = set()

        for item in list(self._canvas_scene.items()):
            if not is_bed_type(getattr(item, "object_type", None)):
                continue
            bed_id = str(getattr(item, "item_id", ""))
            if not bed_id:
                continue
            present_bed_ids.add(bed_id)

            history = self._soil_service.get_history(bed_id)
            overdue = SoilService.is_test_overdue(history, eval_date)
            existing = self._soil_badges.get(bed_id)

            if overdue and existing is None:
                badge = SoilBadgeItem(item, bed_id)
                bind_signal(
                    badge.clicked,
                    self.soil_test_badge_clicked.emit,
                    op="record_soil_test",
                )
                self._canvas_scene.addItem(badge)
                badge.update_position()
                self._soil_badges[bed_id] = badge
            elif overdue and existing is not None:
                existing.update_position()
            elif not overdue and existing is not None:
                self._canvas_scene.removeItem(existing)
                self._soil_badges.pop(bed_id, None)

        # Garbage-collect badges for beds no longer in the scene.
        for stale_id in [bid for bid in self._soil_badges if bid not in present_bed_ids]:
            badge = self._soil_badges.pop(stale_id)
            with contextlib.suppress(Exception):
                self._canvas_scene.removeItem(badge)

    def set_soil_overlay_visible(self, visible: bool) -> None:
        """Show or hide the soil-health overlay."""
        if self._soil_overlay_visible == visible:
            return
        self._soil_overlay_visible = visible
        self.viewport().update()

    def set_soil_overlay_param(self, parameter: str) -> None:
        """Set the parameter the overlay colours by (one of :data:`ALL_PARAMS`)."""
        if parameter not in ALL_PARAMS:
            return
        if self._soil_overlay_param == parameter:
            return
        self._soil_overlay_param = parameter
        if self._soil_overlay_visible:
            self.viewport().update()

    # Grid methods

    def set_grid_visible(self, visible: bool) -> None:
        """Set grid visibility."""
        self._grid_visible = visible
        if not visible:
            self._grid_layer.clear()  # nothing is kept for a grid that is not shown
        self.viewport().update()

    @property
    def grid_layer_builds(self) -> int:
        """How often the grid's kept layer was made (``_draw_grid``; §8.10.10)."""
        return self._grid_layer.builds

    @property
    def grid_layer_bytes(self) -> int:
        """What the grid's kept layer holds right now, in bytes (§8.37)."""
        return self._grid_layer.bytes_used

    def set_snap_enabled(self, enabled: bool) -> None:
        """Set snap to grid enabled."""
        self._snap_enabled = enabled

    def set_object_snap_enabled(self, enabled: bool) -> None:
        """Set snap to objects enabled."""
        self._object_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_midpoint_snap_enabled(self, enabled: bool) -> None:
        """Set midpoint snap (Package A US-A3) enabled."""
        self._midpoint_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_intersection_snap_enabled(self, enabled: bool) -> None:
        """Set intersection snap (Package A US-A3) enabled."""
        self._intersection_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_nearest_snap_enabled(self, enabled: bool) -> None:
        """Set nearest-point fallback snap (Package B US-B4) enabled."""
        self._nearest_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_perpendicular_snap_enabled(self, enabled: bool) -> None:
        """Set perpendicular snap (Package B US-B5) enabled."""
        self._perpendicular_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_tangent_snap_enabled(self, enabled: bool) -> None:
        """Set tangent snap (Package B US-B6) enabled."""
        self._tangent_snap_enabled = enabled
        self._refresh_snap_registry()

    def set_dynamic_input_enabled(self, enabled: bool) -> None:
        """Set dynamic input (Package A US-A4) enabled."""
        self._dynamic_input_enabled = enabled
        if not enabled and self._dynamic_overlay is not None:
            self._dynamic_overlay.hide_overlay()

    def _ensure_dynamic_overlay(self) -> DynamicInputOverlay:
        """Create the cursor overlay on first use."""
        if self._dynamic_overlay is None:
            from open_garden_planner.ui.widgets.dynamic_input_overlay import (
                DynamicInputOverlay,
            )

            self._dynamic_overlay = DynamicInputOverlay(self, self._input_buffer)
            self._dynamic_overlay.commit_requested.connect(self.commit_typed_coordinate)
        return self._dynamic_overlay

    def _update_dynamic_overlay(self, viewport_pos: QPoint) -> None:
        """Show or hide the Dynamic Input overlay based on context."""
        if not self._dynamic_input_enabled:
            if self._dynamic_overlay is not None:
                self._dynamic_overlay.hide_overlay()
            return
        tool = self._tool_manager.active_tool
        if tool is None or getattr(tool, "tool_type", None) == ToolType.SELECT:
            if self._dynamic_overlay is not None:
                self._dynamic_overlay.hide_overlay()
            return
        if not getattr(tool, "accepts_typed_coordinates", True):
            # Tools whose next click is a geometric pick (3-point arc,
            # etc.) opt out so users don't see a misleading Dist/Angle
            # prompt.
            if self._dynamic_overlay is not None:
                self._dynamic_overlay.hide_overlay()
            return
        if getattr(tool, "last_point", None) is None:
            # Hide until the first click anchors the polar input.
            if self._dynamic_overlay is not None:
                self._dynamic_overlay.hide_overlay()
            return
        overlay = self._ensure_dynamic_overlay()
        # Freeze the overlay in place once the user starts typing — otherwise
        # ``show_near`` on every mouseMove slides it ahead of the cursor and
        # the user can never reach (or finish typing in) the fields.
        if overlay.is_capturing_input() and overlay.isVisible():
            return
        overlay.show_near(viewport_pos)

    @property
    def dynamic_input_enabled(self) -> bool:
        return self._dynamic_input_enabled

    @staticmethod
    def _is_coord_input_char(text: str) -> bool:
        """Bare characters that should route into the Dynamic Input overlay.

        Covers every character the coordinate parser understands: digits,
        decimal/separator marks, polar/relative prefixes, sign, and space.
        """
        if not text or len(text) != 1:
            return False
        return text in "0123456789.,;@<-+ "

    def forward_synthetic_key(self, key: Qt.Key) -> bool:
        """Forward a synthetic ``QKeyEvent(KeyPress, key)`` to the active tool.

        Public surface so the Dynamic Input overlay can ask the active tool
        to handle Enter (empty-buffer finalize) without reaching into
        ``_tool_manager`` directly.  Returns the tool's ``key_press`` result
        (True iff the event was handled).  Anchor is refreshed on success.

        Caveat: this bypasses ``QApplication.sendEvent``.  Tools that inspect
        event metadata (``event.timestamp()``, ``event.spontaneous()``, or
        the current ``QApplication.focusWidget()`` at delivery time) will
        see a stripped event.  Today's tools only read ``event.key()`` so
        the synthetic path is equivalent; revisit if a future tool needs
        more than that.
        """
        tool = self._tool_manager.active_tool
        if tool is None:
            return False
        event = QKeyEvent(
            QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier
        )
        handled = bool(tool.key_press(event))
        if handled:
            self.refresh_input_anchor()
        return handled

    @property
    def point_snapper(self) -> PointSnapper:
        """The shared click-time point snapper (Package A US-A3)."""
        return self._point_snapper

    def _refresh_snap_registry(self) -> None:
        """Sync provider activation with the four user-toggles."""
        reg = self._snap_registry
        if self._object_snap_enabled and not reg.has(EndpointSnapProvider):
            reg.add(EndpointSnapProvider())
            reg.add(CenterSnapProvider())
            reg.add(EdgeCardinalSnapProvider())
        elif not self._object_snap_enabled and reg.has(EndpointSnapProvider):
            reg.remove(EndpointSnapProvider)
            reg.remove(CenterSnapProvider)
            reg.remove(EdgeCardinalSnapProvider)
        if self._midpoint_snap_enabled and not reg.has(MidpointSnapProvider):
            reg.add(MidpointSnapProvider())
        elif not self._midpoint_snap_enabled and reg.has(MidpointSnapProvider):
            reg.remove(MidpointSnapProvider)
        if self._intersection_snap_enabled and not reg.has(IntersectionSnapProvider):
            reg.add(IntersectionSnapProvider())
        elif (
            not self._intersection_snap_enabled
            and reg.has(IntersectionSnapProvider)
        ):
            reg.remove(IntersectionSnapProvider)
        if self._nearest_snap_enabled and not reg.has(NearestSnapProvider):
            reg.add(NearestSnapProvider())
        elif not self._nearest_snap_enabled and reg.has(NearestSnapProvider):
            reg.remove(NearestSnapProvider)
        if (
            self._perpendicular_snap_enabled
            and not reg.has(PerpendicularSnapProvider)
        ):
            reg.add(PerpendicularSnapProvider())
        elif (
            not self._perpendicular_snap_enabled
            and reg.has(PerpendicularSnapProvider)
        ):
            reg.remove(PerpendicularSnapProvider)
        if self._tangent_snap_enabled and not reg.has(TangentSnapProvider):
            reg.add(TangentSnapProvider())
        elif not self._tangent_snap_enabled and reg.has(TangentSnapProvider):
            reg.remove(TangentSnapProvider)

    def set_grid_size(self, size: float) -> None:
        """Set grid size in centimeters."""
        self._grid_size = size
        if self._grid_visible:
            self.viewport().update()

    def set_scale_bar_visible(self, visible: bool) -> None:
        """Set scale bar visibility."""
        self._scale_bar_visible = visible
        self.viewport().update()

    def north_angle_deg(self) -> float:
        """The plan's north orientation, degrees clockwise from plan-up (#663)."""
        return self._north_angle_deg

    def set_north_angle(self, angle_deg: float) -> None:
        """Turn the canvas's north arrow with the plan's north orientation (#663)."""
        from open_garden_planner.core.plan_north import normalize_north_angle

        angle = normalize_north_angle(angle_deg)
        if angle == self._north_angle_deg:
            return
        self._north_angle_deg = angle
        viewport = self.viewport()
        if viewport is not None:
            viewport.update()

    def set_constraints_visible(self, visible: bool) -> None:
        """Set constraint dimension line visibility."""
        self._canvas_scene.set_constraints_visible(visible)

    def update_dimension_lines(self) -> None:
        """Trigger a rebuild of all constraint dimension lines."""
        self._canvas_scene.update_dimension_lines()

    def apply_constraint_solver(self, item: object | None = None) -> None:
        """Run the constraint solver and move items to satisfy all constraints.

        Call this after adding a new constraint (or changing target distances)
        so objects immediately snap to the required positions.  The resulting
        item moves are NOT recorded on the undo stack; they are folded into
        the subsequent drag or treated as the "initial state" for the newly
        created constraint.

        Args:
            item: When given, only the connected component that item belongs to
                is solved.  A size edit must not move an unrelated, broken
                component (round-2 review P2).
        """
        scope_ids = None
        item_id = getattr(item, "item_id", None)
        if item_id is not None:
            scope_ids = self._canvas_scene.constraint_graph.get_connected_component(
                item_id
            )
        moves, vertex_moves, rotations = self._compute_constraint_solve_moves(
            scope_ids=scope_ids
        )
        # A one-shot solve is a parent translation too: carry the attached
        # points and place every captured item exactly (FR-REF-03, #666 review).
        from open_garden_planner.core.commands import (
            _apply_captured_position,
            _apply_rotation_child_moves,
            _capture_bed_child_moves,
            _capture_rotation_child_moves,
        )

        rotation_children = _capture_rotation_child_moves(rotations, moves)
        excluded = {id(row[0]) for row in rotation_children}
        carried = _capture_bed_child_moves(moves, exclude_ids=excluded)
        for move_item, _old, new in moves:
            _apply_captured_position(move_item, new)
        for item, _old_angle, new_angle, apply_func in rotations:
            apply_func(item, new_angle)
        _apply_rotation_child_moves(rotation_children)
        for child, _old, new in carried:
            _apply_captured_position(child, new)
        for item, idx, _old_local, new_local in vertex_moves:
            if hasattr(item, "_move_vertex_to"):
                item._move_vertex_to(idx, new_local)
        if moves or vertex_moves or rotations:
            self._canvas_scene.update_dimension_lines()

    def _constraint_reference_pins(
        self, anchor_a: object, anchor_b: object
    ) -> set:
        """Item IDs a new constraint must treat as immovable (CAD convention)."""
        from open_garden_planner.ui.constraint_solving import constraint_reference_pins

        return constraint_reference_pins(self._canvas_scene, anchor_a, anchor_b)

    def _find_any_item(self, item_id: object) -> object | None:
        """Find any scene item (garden OR construction) by UUID."""
        from open_garden_planner.ui.constraint_solving import find_any_item

        return find_any_item(self._canvas_scene, item_id)

    def _constraint_uses_attached_datum(self, *anchors: object) -> bool:
        from open_garden_planner.core.reference_points import is_attached_reference_point

        for anchor in anchors:
            item_id = getattr(anchor, "item_id", None)
            if item_id is None:
                continue
            item = self._canvas_scene.find_item_by_id(item_id)
            if is_attached_reference_point(item):
                return True
        return False

    def _execute_constraint_with_solve(
        self, command: AddConstraintCommand, *, conflicts_checked: bool = False
    ) -> None:
        """Commit a hand-built constraint command with its solver moves, one undo step."""
        from open_garden_planner.ui.operations.constraints import (
            ConstraintPlan,
            _mode_for,
            commit_plan,
        )

        plan = ConstraintPlan(
            constraint_type=command.constraint_type,
            anchor_a=command.anchor_a,
            anchor_b=command.anchor_b,
            target=command.target_distance,
            anchor_c=command.anchor_c,
            target_x=command.target_x,
            target_y=command.target_y,
            item_moves=command.item_moves,
            item_rotations=command.item_rotations,
            vertex_moves=command.vertex_moves,
            mode=_mode_for(command.constraint_type),
            conflicts_checked=conflicts_checked,
        )
        self.run_constraint_operation(commit_plan, plan=plan)

    def apply_constraint(
        self,
        constraint_type: object,
        a: object,
        b: object = None,
        c: object = None,
        *,
        value: float | None = None,
    ) -> OperationRefused | None:
        """Create one constraint from picked anchors, for a constraint tool (#819).

        Runs ``ui.operations.constraints.apply_constraint`` (the agent's
        ``add_constraint`` body) through :meth:`run_constraint_operation`. Returns
        the refusal the tool must report in its own words, or ``None``.
        """
        from open_garden_planner.ui.operations.constraints import apply_constraint

        return self.run_constraint_operation(
            apply_constraint, constraint_type=constraint_type, a=a, b=b, c=c, value=value
        )

    def run_constraint_operation(
        self, body: Callable[..., object], /, **params: object
    ) -> OperationRefused | None:
        """Run a constraint operation body for the GUI, with the GUI's answers.

        A conflict asks the user (``ConstraintConflictDialog``); Override calls the
        body again with the chosen ids, whose removals then join the new constraint
        in ONE undo step (#819; before, they were removed outside any command). An
        attached reference point shows the status message. Every other refusal is
        returned for the caller to report; ``None`` means done or cancelled.
        """
        from open_garden_planner.ui.operations.constraints import ConstraintConflict

        context = self.operation_context
        try:
            body(context, **params)
        except ConstraintConflict as conflict:
            selected = self._ask_constraint_override(conflict.conflict_ids)
            if selected is None:
                return None  # The user cancelled.
            try:
                body(context, **params, remove_constraint_ids=selected)
            except OperationRefused as refused:
                return self._report_constraint_refusal(refused)
        except OperationRefused as refused:
            return self._report_constraint_refusal(refused)
        return None

    def _report_constraint_refusal(self, refused: OperationRefused) -> OperationRefused | None:
        if refused.code in ("carries_locked", "locked_layer"):
            from open_garden_planner.core.tools.refusal_messages import message_for

            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
            return None
        if refused.code == "group_member":
            self.set_status_message(
                self.tr(
                    "Cannot add a constraint to a group member; ungroup first or constrain the group itself."
                )
            )
            return None
        if refused.code == "attached_reference_point":
            from open_garden_planner.ui.reference_points import attachment_constraint_message

            self.set_status_message(attachment_constraint_message())
            return None
        if refused.code == "conflict_scan_failed":
            self.set_status_message(
                self.tr("Could not check for conflicting constraints; no constraint was added.")
            )
            return None
        return refused

    def _ask_constraint_override(self, conflict_ids: list) -> list | None:
        """Ask which conflicting constraints to remove; ``None`` when cancelled."""
        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.ui.dialogs.constraint_conflict_dialog import (
            ConstraintConflictDialog,
        )

        graph = self._canvas_scene.constraint_graph
        type_names: dict = {
            ConstraintType.DISTANCE: self.tr("Distance"),
            ConstraintType.EDGE_LENGTH: self.tr("Edge length"),
            ConstraintType.HORIZONTAL: self.tr("Horizontal"),
            ConstraintType.VERTICAL: self.tr("Vertical"),
            ConstraintType.HORIZONTAL_DISTANCE: self.tr("Horizontal distance"),
            ConstraintType.VERTICAL_DISTANCE: self.tr("Vertical distance"),
            ConstraintType.ANGLE: self.tr("Angle"),
            ConstraintType.PARALLEL: self.tr("Parallel"),
            ConstraintType.PERPENDICULAR: self.tr("Perpendicular"),
            ConstraintType.EQUAL: self.tr("Equal"),
            ConstraintType.FIXED: self.tr("Fixed"),
            ConstraintType.COINCIDENT: self.tr("Coincident"),
            ConstraintType.SYMMETRY_HORIZONTAL: self.tr("Horizontal symmetry"),
            ConstraintType.SYMMETRY_VERTICAL: self.tr("Vertical symmetry"),
            ConstraintType.POINT_ON_EDGE: self.tr("Point on edge"),
            ConstraintType.POINT_ON_CIRCLE: self.tr("Point on circle"),
            ConstraintType.TANGENT: self.tr("Tangent"),
        }
        rows: list[tuple] = []
        for cid in conflict_ids:
            c = graph.constraints.get(cid)
            if c is None:
                continue
            name = type_names.get(c.constraint_type, str(c.constraint_type.name))
            if c.constraint_type in (
                ConstraintType.EDGE_LENGTH,
                ConstraintType.DISTANCE,
                ConstraintType.HORIZONTAL_DISTANCE,
                ConstraintType.VERTICAL_DISTANCE,
                ConstraintType.POINT_ON_CIRCLE,
                ConstraintType.TANGENT,
            ):
                # abs() is defensive; TANGENT's target is the (non-negative) radius.
                rows.append((cid, f"{name} — {length_text(abs(c.target_distance), style=LengthStyle.METRES)}"))
            elif c.constraint_type == ConstraintType.ANGLE:
                rows.append((cid, f"{name} — {format_decimal(c.target_distance, 1)}°"))
            else:
                rows.append((cid, name))

        return ConstraintConflictDialog.ask(rows, parent=self)

    def is_constraint_feasible(
        self,
        anchor_a: object,
        anchor_b: object,
        target_distance: float,
        constraint_type: object,
        anchor_c: object = None,
    ) -> bool:
        """Test whether adding a constraint would conflict with existing constraints.

        Builds the current item positions and anchor offsets from the scene, then
        asks the constraint graph to validate the proposed constraint without
        permanently modifying the graph or any item positions.

        Args:
            anchor_a: AnchorRef for the first anchor.
            anchor_b: AnchorRef for the second anchor (vertex for ANGLE).
            target_distance: Desired distance in cm, or degrees for ANGLE.
            constraint_type: ConstraintType.
            anchor_c: Optional third AnchorRef for ANGLE constraints.

        Returns:
            True  — the constraint is compatible with the existing system.
            False — adding it would create an irresolvable conflict.
        """
        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.core.measure_snapper import (
            anchor_offset_table,
            constraint_solver_metadata,
        )
        from open_garden_planner.core.reference_points import constraint_pins
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        if constraint_type != ConstraintType.FIXED and self._constraint_uses_attached_datum(
            anchor_a, anchor_b, anchor_c,
        ):
            return False

        graph = self._canvas_scene.constraint_graph

        # Collect all item IDs that need positions
        constrained_ids: set = {anchor_a.item_id, anchor_b.item_id}
        if anchor_c is not None:
            constrained_ids.add(anchor_c.item_id)
        for c in graph.constraints.values():
            constrained_ids.add(c.anchor_a.item_id)
            constrained_ids.add(c.anchor_b.item_id)
            if c.anchor_c is not None:
                constrained_ids.add(c.anchor_c.item_id)

        item_positions: dict = {}
        item_map: dict = {}
        anchor_offsets: dict = {}
        construction_ids: set = set()

        for item in self.scene().items():
            is_garden = isinstance(item, GardenItemMixin)
            is_construction = isinstance(
                item, (ConstructionLineItem, ConstructionCircleItem)
            )
            if (is_garden or is_construction) and item.item_id in constrained_ids:
                uid = item.item_id
                item_map[uid] = item
                pos = item.pos()
                item_positions[uid] = (pos.x(), pos.y())
                for (anchor_type, anchor_index), offset in anchor_offset_table(
                    item
                ).items():
                    anchor_offsets[(uid, anchor_type, anchor_index)] = offset
                if is_construction:
                    construction_ids.add(uid)

        deformable_items, deformable_vertices = self._gather_deformable_info(item_map)
        metadata = constraint_solver_metadata(item_map)

        return graph.validate_constraint(
            anchor_a=anchor_a,  # type: ignore[arg-type]
            anchor_b=anchor_b,  # type: ignore[arg-type]
            target_distance=target_distance,
            constraint_type=constraint_type,  # type: ignore[arg-type]
            item_positions=item_positions,
            anchor_offsets=anchor_offsets,
            anchor_c=anchor_c,  # type: ignore[arg-type]
            deformable_items=deformable_items,
            deformable_vertices=deformable_vertices,
            # #670 cause 2: the trial must pin what the application pins.
            pinned_items=construction_ids | constraint_pins(item_map)
            | self._constraint_reference_pins(anchor_a, anchor_b),
            **metadata,
        )

    # Coordinate conversion

    def scene_to_canvas(self, scene_point: QPointF) -> QPointF:
        """Convert scene coordinates to canvas coordinates (Y-flip).

        Scene: Y-down, origin top-left (Qt's abstract convention for the raw
            numbers). NOTE: OGP's view flip renders the same raw scene frame
            Y-up, so a larger scene y is visually north (§11.4 "Canvas Y-axis
            flip") — the frame the Agent API describes to agents.
        Canvas: Y-up, origin bottom-left (CAD convention)

        Args:
            scene_point: Point in scene coordinates

        Returns:
            Point in canvas coordinates (cm, Y-up)
        """
        return QPointF(
            scene_point.x(),
            self._canvas_scene.height_cm - scene_point.y(),
        )

    def canvas_to_scene(self, canvas_point: QPointF) -> QPointF:
        """Convert canvas coordinates to scene coordinates (Y-flip).

        Args:
            canvas_point: Point in canvas coordinates (cm, Y-up)

        Returns:
            Point in scene coordinates (Qt convention)
        """
        return QPointF(
            canvas_point.x(),
            self._canvas_scene.height_cm - canvas_point.y(),
        )

    def clamp_to_canvas(self, point: QPointF) -> QPointF:
        """Clamp a point to stay within canvas boundaries.

        Args:
            point: Point in scene coordinates

        Returns:
            Point clamped to canvas rect
        """
        canvas_rect = self._canvas_scene.canvas_rect
        x = max(canvas_rect.left(), min(point.x(), canvas_rect.right()))
        y = max(canvas_rect.top(), min(point.y(), canvas_rect.bottom()))
        return QPointF(x, y)

    def _clamp_items_to_canvas(self, items: list[QGraphicsItem]) -> None:
        """Push items back so their combined object frame stays inside the canvas.

        Computes how far the selection overflows each edge and shifts all items
        together by the smallest correction needed.
        Background images are excluded from clamping.

        Args:
            items: The items to constrain.
        """
        from open_garden_planner.core.canvas_bounds import clamp_shift_within_canvas
        from open_garden_planner.core.item_geometry import scene_frame_tuple
        from open_garden_planner.ui.canvas.items import BackgroundImageItem

        # Filter out background images — they should move freely beyond the canvas
        clampable = [i for i in items if not isinstance(i, BackgroundImageItem)]
        if not clampable:
            return

        canvas = self._canvas_scene.canvas_rect
        rects = [scene_frame_tuple(item) for item in clampable]
        dx, dy = clamp_shift_within_canvas(rects, canvas.width(), canvas.height())

        if dx != 0 or dy != 0:
            for item in items:
                item.moveBy(dx, dy)

    def _clamp_delta_to_canvas(
        self, items: list[QGraphicsItem], delta: QPointF
    ) -> QPointF:
        """Restrict a proposed movement delta so items stay inside the canvas.

        Background images are excluded from clamping.

        Args:
            items: The items that would be moved.
            delta: The proposed movement (dx, dy).

        Returns:
            A clamped delta that keeps all items within the canvas boundary.
        """
        from open_garden_planner.core.canvas_bounds import clamp_delta_within_canvas
        from open_garden_planner.core.item_geometry import scene_frame_tuple
        from open_garden_planner.ui.canvas.items import BackgroundImageItem

        clampable = [i for i in items if not isinstance(i, BackgroundImageItem)]
        if not clampable:
            return delta

        canvas = self._canvas_scene.canvas_rect
        rects = [scene_frame_tuple(item) for item in clampable]
        dx, dy = clamp_delta_within_canvas(
            rects, delta.x(), delta.y(), canvas.width(), canvas.height()
        )
        return QPointF(dx, dy)

    def snap_point(self, point: QPointF) -> QPointF:
        """Snap a point to the grid if snap is enabled, and clamp to canvas.

        Args:
            point: Point in canvas coordinates

        Returns:
            Point snapped to grid (if enabled) and clamped to canvas borders.

        Anchor-snap takes precedence (Package A US-A3): if the dispatcher
        already matched a midpoint / intersection / endpoint candidate
        for this event, applying grid snap would round it back to the
        grid (e.g. a midpoint at (175, 50) becomes (200, 50) with a
        50 cm grid) and silently override the user's intent.  When
        ``_current_snap`` is set, grid snap is skipped and only the
        canvas-bounds clamp remains.
        """
        # Always clamp to canvas borders first
        clamped = self.clamp_to_canvas(point)

        if not self._snap_enabled or self._current_snap is not None:
            return clamped

        snapped = QPointF(
            round(clamped.x() / self._grid_size) * self._grid_size,
            round(clamped.y() / self._grid_size) * self._grid_size,
        )

        # Re-clamp after snapping (grid snap near border could push outside)
        return self.clamp_to_canvas(snapped)

    def _on_scene_changed_for_snap(self, _rects: object) -> None:
        """Invalidate for plan changes, never for a tool's preview (#847).

        The paint revision also covers timeline visibility. Checking it at
        query time below catches edits before Qt emits its queued ``changed``.
        """
        if self._snap_index_revision != self._canvas_scene.paint_revision:
            self._snap_index_dirty = True

    def _ensure_snap_index(self) -> None:
        """Lazily rebuild the spatial index from the current scene."""
        revision = self._canvas_scene.paint_revision
        if not self._snap_index_dirty and self._snap_index_revision == revision:
            return
        from PyQt6.QtWidgets import QGraphicsItem as _QGI

        items = [
            it
            for it in self._canvas_scene.items()
            if it.isVisible() and (it.flags() & _QGI.GraphicsItemFlag.ItemIsSelectable)
        ]
        self._point_snapper.update_scene(items, scene_bounds=self.scene().sceneRect())
        self._snap_index_dirty = False
        self._snap_index_revision = revision

    @property
    def current_snap_candidate(self) -> SnapCandidate | None:
        """The most recent snap result, or ``None`` if the cursor isn't snapped.

        Drawing tools read this in `mouse_press` to record *which* snap kind
        and source item produced each committed vertex, so the auto-
        constraint emitter (Package B follow-up) can decide whether to
        attach a POINT_ON_EDGE / POINT_ON_CIRCLE / PERPENDICULAR constraint
        on finalization.
        """
        return self._current_snap

    def anchor_snap(
        self,
        scene_pos: QPointF,
        threshold: float = 15.0,
    ) -> tuple[QPointF, SnapCandidate | None]:
        """Snap ``scene_pos`` to the closest enabled anchor candidate.

        Returns the (possibly unchanged) point and the snap candidate that
        produced it (``None`` if no provider matched within ``threshold``).
        Caller can use the candidate's ``kind`` to render a glyph.

        Phase 13 B5: the active drawing tool's ``last_point`` is
        forwarded to the registry as ``reference_point`` so the
        perpendicular and tangent providers can operate against it.
        """
        if not self._snap_registry.providers():
            return scene_pos, None
        self._ensure_snap_index()
        ref = self._active_tool_reference_point()
        hit = self._point_snapper.snap(
            scene_pos, threshold=threshold, reference_point=ref
        )
        if hit is None:
            return scene_pos, None
        return QPointF(hit.point), hit

    def _active_tool_reference_point(self) -> QPointF | None:
        """Return the active drawing tool's anchor for perpendicular/tangent.

        Reads ``last_point`` from the tool — ``None`` when no tool is
        active, the tool exposes no anchor, or the select tool is up.
        """
        tool = self._tool_manager.active_tool
        if tool is None:
            return None
        last = getattr(tool, "last_point", None)
        if last is None:
            return None
        return QPointF(last)

    @property
    def coordinate_input_buffer(self) -> CoordinateInputBuffer:
        """The shared typed-coordinate buffer (Package A US-A1/A2/A4)."""
        return self._input_buffer

    def refresh_input_anchor(self) -> None:
        """Sync the shared input buffer's anchor with the active tool."""
        tool = self._tool_manager.active_tool
        if tool is None:
            self._input_buffer.set_anchor(None)
            return
        self._input_buffer.set_anchor(getattr(tool, "last_point", None))

    def commit_typed_coordinate(self, point: QPointF) -> bool:
        """Forward a parsed coordinate to the active drawing tool.

        Returns ``True`` when accepted; refreshes the input anchor either
        way so the next input is anchored correctly.
        """
        tool = self._tool_manager.active_tool
        if tool is None:
            return False
        try:
            accepted = bool(tool.commit_typed_coordinate(point))
        finally:
            self.refresh_input_anchor()
        return accepted

    def _maybe_apply_anchor_snap(self, tool: object, scene_pos: QPointF) -> QPointF:
        """Apply Package A point snap unless the tool opts out.

        Tools that run their own anchor logic (select, measure,
        constraint family) set ``BaseTool.skip_anchor_snap = True``.
        Using a class flag avoids the fragile string-prefix match on
        ``tool_type.name`` that would have silently mis-classified a
        future tool type whose name happens to share a prefix.
        """
        if tool is None or getattr(tool, "skip_anchor_snap", False):
            self._set_current_snap(None)
            return scene_pos
        snapped, candidate = self.anchor_snap(scene_pos)
        self._set_current_snap(candidate)
        return snapped

    def _set_current_snap(self, candidate: SnapCandidate | None) -> None:
        """Update the current snap candidate; trigger dirty-rect redraw on change."""
        previous = self._current_snap
        self._current_snap = candidate
        if previous == candidate:
            return
        viewport = self.viewport()
        if viewport is None:
            return
        from PyQt6.QtCore import QRect

        pad = 12
        for snap in (previous, candidate):
            if snap is not None:
                vp = self.mapFromScene(snap.point)
                viewport.update(QRect(vp.x() - pad, vp.y() - pad, pad * 2 + 1, pad * 2 + 1))

    # Drag-and-drop from gallery panel and plant lists panel

    def dragEnterEvent(self, event) -> None:
        """Accept drag events from the gallery panel or plant lists panel."""
        if event.mimeData().hasText() and (
            event.mimeData().text().startswith("gallery:")
            or event.mimeData().text().startswith("plant_list:")
        ):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        """Accept drag move events from the gallery panel or plant lists panel."""
        if event.mimeData().hasText() and (
            event.mimeData().text().startswith("gallery:")
            or event.mimeData().text().startswith("plant_list:")
        ):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def _create_plant_item_at_scene_pos(
        self,
        scene_pos: QPointF,
        tool_type: ToolType,
        obj_type: ObjectType,
        radius: float,
        species_name: str = "",
        plant_category: PlantCategory | None = None,
        species_dict: dict[str, Any] | None = None,
    ) -> CircleItem | None:
        """Create a plant item directly at scene_pos via the ``place_plant`` operation (#1179).

        Shared canonical drop path for gallery drops and Plant Lists panel drops.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools import ToolType as TT
        from open_garden_planner.ui.canvas.items import CircleItem
        from open_garden_planner.ui.operations.objects import place_plant

        self.set_active_tool(tool_type)
        if self._snap_enabled:
            scene_pos = self.snap_point(scene_pos)

        try:
            result = place_plant(
                self.operation_context,
                x=scene_pos.x(),
                y=scene_pos.y(),
                object_type=obj_type.name,
                species=species_name or None,
                diameter_cm=radius * 2.0,
                plant_category=plant_category.name if plant_category is not None else None,
                species_record=species_dict,
            )
        except OperationRefused as refused:
            messages = {
                "locked_layer": self.tr(
                    "The active layer is locked; unlock it before placing a plant."
                ),
                "outside_plan": self.tr(
                    "Drop the plant inside the garden plan boundary."
                ),
            }
            self.set_status_message(
                messages.get(refused.code, self.tr("Could not place the plant here."))
            )
            self.set_active_tool(TT.SELECT)
            return None

        created_id = result["item_id"]
        item: CircleItem | None = None
        for candidate in self._canvas_scene.items():
            if (
                isinstance(candidate, CircleItem)
                and str(getattr(candidate, "item_id", "")) == created_id
            ):
                item = candidate
                break

        # Switch to select tool and select the new item
        self.set_active_tool(TT.SELECT)
        self._canvas_scene.clearSelection()
        if item is not None:
            item.setSelected(True)
        return item

    def dropEvent(self, event) -> None:
        """Handle drop from gallery panel or plant lists panel."""
        text = event.mimeData().text()
        if not (text.startswith("gallery:") or text.startswith("plant_list:")):
            super().dropEvent(event)
            return

        event.acceptProposedAction()
        scene_pos = self.mapToScene(event.position().toPoint())

        from open_garden_planner.core.plant_renderer import PlantCategory
        from open_garden_planner.core.tools import ToolType as TT

        # Branch A: Drop from Plant Lists panel (US-G4, issue #320)
        if text.startswith("plant_list:"):
            species_dict = None
            if event.mimeData().hasFormat("application/x-ogp-plant-data"):
                try:
                    species_dict = json.loads(bytes(event.mimeData().data("application/x-ogp-plant-data")).decode("utf-8"))
                except Exception:
                    species_dict = None

            if species_dict is not None:
                from open_garden_planner.models.plant_data import PlantSpeciesData
                species_obj = PlantSpeciesData.from_dict(species_dict)
            else:
                parts = text.split(":")
                entry_id = parts[1] if len(parts) > 1 else ""
                if not entry_id:
                    return

                from open_garden_planner.models.plant_lists import (
                    get_plant_list_store,
                )
                store = get_plant_list_store()
                _pl, entry = store.get_entry(entry_id)
                if entry is None or not entry.species:
                    return
                species_obj = entry.species

            from open_garden_planner.core.plant_sizing import (
                species_drop_diameter_cm,
            )
            from open_garden_planner.services.bundled_species_db import (
                merge_calendar_data,
            )

            name_lower = f"{species_obj.common_name or ''} {species_obj.scientific_name or ''}".lower()
            height = species_obj.max_height_cm or 0.0

            if height >= 350 or any(kw in name_lower for kw in ("tree", "baum", "arbor", "palm", "conifer")):
                tool_type = TT.TREE
                obj_type = ObjectType.TREE
                cat = PlantCategory.ROUND_DECIDUOUS
            elif height >= 100 or any(kw in name_lower for kw in ("shrub", "bush", "strauch", "busch")):
                tool_type = TT.SHRUB
                obj_type = ObjectType.SHRUB
                cat = PlantCategory.SPREADING_SHRUB
            else:
                tool_type = TT.PERENNIAL
                obj_type = ObjectType.PERENNIAL
                cat = PlantCategory.FLOWERING_PERENNIAL

            diameter = species_drop_diameter_cm(species_obj.to_dict(), obj_type.name)

            merged_dict = merge_calendar_data(species_obj.to_dict())
            self._create_plant_item_at_scene_pos(
                scene_pos=scene_pos,
                tool_type=tool_type,
                obj_type=obj_type,
                radius=diameter / 2,
                species_name=species_obj.common_name or species_obj.scientific_name,
                plant_category=cat,
                species_dict=merged_dict,
            )
            return

        # Branch B: Drop from Gallery panel
        # Parse the gallery data: "gallery:TOOL_TYPE:species=xxx:category=YYY"
        parts = text.split(":")
        tool_name = parts[1] if len(parts) > 1 else ""

        # Extract species and category from drag data
        species = ""
        plant_category = None
        for part in parts[2:]:
            if part.startswith("species="):
                species = part[len("species=") :]
            elif part.startswith("category="):
                cat_name = part[len("category=") :]
                with contextlib.suppress(KeyError, ValueError):
                    plant_category = PlantCategory[cat_name]

        # Find the matching ToolType
        try:
            tool_type = TT[tool_name]
        except (KeyError, ValueError):
            return

        # For plant tools (circle-based), create the item directly at the drop location
        if tool_type in (TT.TREE, TT.SHRUB, TT.PERENNIAL):
            obj_map = {
                TT.TREE: ObjectType.TREE,
                TT.SHRUB: ObjectType.SHRUB,
                TT.PERENNIAL: ObjectType.PERENNIAL,
            }
            obj_type = obj_map.get(tool_type, ObjectType.TREE)

            # A gallery entry that names a known species is planted at its real
            # mature spread, exactly like a Plant Database or Plant Lists drop;
            # the type default is only for an unknown/custom name. An 8 m apple
            # tree dropped 2 m wide made the 3D tree unnaturally slim while its
            # height came from the species (#596).
            from open_garden_planner.core.plant_sizing import species_drop_diameter_cm
            from open_garden_planner.services.bundled_species_db import lookup_species

            record = lookup_species(species) if species else None
            diameter = species_drop_diameter_cm(record, obj_type.name)

            self._create_plant_item_at_scene_pos(
                scene_pos=scene_pos,
                tool_type=tool_type,
                obj_type=obj_type,
                radius=diameter / 2,
                species_name=species,
                plant_category=plant_category,
            )
        else:
            # Non-plant tool: activate tool
            self.set_active_tool(tool_type)

    # Event handlers

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Handle mouse wheel for smooth zooming."""
        declare_event("CanvasView.wheelEvent",
                      view_only="zooms the view around the cursor; no plan data changes")
        # Get the scroll amount (typically 120 per notch, but can vary)
        delta = event.angleDelta().y()

        if delta == 0:
            event.accept()
            return

        # Apply immediate zoom: 1.15x per standard wheel notch (120 units). The
        # anchor and clamp live in ``_zoom_at``, shared with the pinch gesture.
        factor = 1.15 ** (delta / 120.0)
        self._zoom_at(event.position(), factor)
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Show context menu on empty-canvas right-click."""
        scene_pos = self.mapToScene(event.pos())
        items_at = [
            i for i in self.scene().items(scene_pos)
            if i.isVisible() and i.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        ]
        if items_at:
            super().contextMenuEvent(event)
            return
        menu = QMenu(self)
        import_action = bind_action(
            self.tr("Import Background Image..."),
            op="import_background_image",
            parent=menu,
        )
        menu.addAction(import_action)
        surroundings = bind_action(self.tr("Surroundings..."), op="set_surroundings", parent=menu)
        menu.addAction(surroundings)
        selected = menu.exec(event.globalPos())
        if selected == import_action:
            self.import_background_image_requested.emit()
        elif selected == surroundings:
            self.surroundings_requested.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse press for panning and tool operations."""
        # Grab keyboard focus so Delete/arrow keys work
        self.setFocus()

        # A release outside the viewport never reaches us; close that gesture.
        self._finish_pin_drag()

        # ── Guide line handling ─────────────────────────────────────────────
        if self._guides_visible and event.button() == Qt.MouseButton.LeftButton:
            vp_pos = event.position()
            rs = self.RULER_SIZE
            in_top_ruler = vp_pos.y() < rs and vp_pos.x() >= rs
            in_left_ruler = vp_pos.x() < rs and vp_pos.y() >= rs

            if in_top_ruler:
                # Dragging from top ruler → new horizontal guide
                scene_pos = self.mapToScene(vp_pos.toPoint())
                guide = GuideLine(is_horizontal=True, position=scene_pos.y())
                self._begin_guide_gesture(guide, is_new=True)
                event.accept()
                return

            if in_left_ruler:
                # Dragging from left ruler → new vertical guide
                scene_pos = self.mapToScene(vp_pos.toPoint())
                guide = GuideLine(is_horizontal=False, position=scene_pos.x())
                self._begin_guide_gesture(guide, is_new=True)
                event.accept()
                return

            # Check if pressing on an existing guide
            hit = self._guide_hit_test(vp_pos)
            if hit:
                self._begin_guide_gesture(hit, is_new=False)
                event.accept()
                return

        # Handle calibration mode
        if (
            self._canvas_scene.is_calibrating
            and event.button() == Qt.MouseButton.LeftButton
        ):
            scene_pos = self.mapToScene(event.position().toPoint())
            self._canvas_scene.add_calibration_point(scene_pos)
            event.accept()
            return

        if event.button() == Qt.MouseButton.MiddleButton:
            # Start panning
            self._panning = True
            self._pan_start = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        # A focused group member's handle must be handled here: Qt delivers
        # the press to the selected group instead of the ItemIgnoresTransforms
        # handle, so the view owns the whole gesture (#771). The same is true
        # of a selected group's OWN rotation handle (#1022). Only Select owns
        # that gesture: another active tool (Split, Measure, a drawing tool)
        # must receive the click it was asked for.
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._tool_manager.active_tool is not None
            and getattr(self._tool_manager.active_tool, "tool_type", None)
            is ToolType.SELECT
        ):
            scene_pos = self.mapToScene(event.position().toPoint())
            candidate = self.drag_handle_at(scene_pos)
            if isinstance(candidate, DRAG_HANDLE_TYPES):
                parent = candidate.parentItem()
                from .items.group_item import GroupItem

                own_group_handle = (
                    isinstance(candidate, RotationHandle)
                    and isinstance(parent, GroupItem)
                    and parent.isSelected()
                    and self.effective_selection() == [parent]
                )
                focused_member_handle = (
                    self._drill_down_item is not None
                    and parent is self._drill_down_item
                )
                if (own_group_handle or focused_member_handle) and self.begin_drill_handle_drag(
                    candidate, scene_pos
                ):
                    event.accept()
                    return

        # A journal pin uses our selection/undo path at its device-sized head
        # (PF-CAN-40), including lost-release recovery.
        tool = self._tool_manager.active_tool
        if (
            event.button() == Qt.MouseButton.LeftButton
            and tool is not None
            and getattr(tool, "tool_type", None) == ToolType.SELECT
        ):
            scene_pos = self.mapToScene(event.position().toPoint())
            pin = self._journal_pin_at(scene_pos)
            if pin is not None:
                self._begin_pin_interaction(pin, scene_pos, event)
                return

        # Delegate to active tool
        if tool:
            scene_pos = self.mapToScene(event.position().toPoint())
            scene_pos = self._maybe_apply_anchor_snap(tool, scene_pos)
            if tool.mouse_press(event, scene_pos):
                # Tool consumed a click - refresh the typed-input anchor.
                self.refresh_input_anchor()
                event.accept()
                return

        super().mousePressEvent(event)

        # Track which handle (if any) just grabbed the mouse.
        # Qt silently drops the grab on ItemIgnoresTransformations child items
        # between event dispatches, so we re-establish it ourselves in mouseMoveEvent.
        if event.button() == Qt.MouseButton.LeftButton:
            grabber = self.scene().mouseGrabberItem()
            if isinstance(grabber, DRAG_HANDLE_TYPES):
                self._active_drag_handle = grabber
                # Block rotation for items that have an inter-object PARALLEL or
                # PERPENDICULAR constraint — rotating would violate the constraint.
                if isinstance(grabber, RotationHandle):
                    parent = grabber.parentItem()
                    if (parent is not None
                            and hasattr(parent, "item_id")
                            and self._canvas_scene.constraint_graph
                                .has_interobject_rotation_constraint(parent.item_id)):
                        grabber.ungrabMouse()
                        self._active_drag_handle = None
                        self._rotating_item = None
                    else:
                        self._rotating_item = parent
                        if parent is not None:
                            self._rotation_initial_angle = float(
                                parent.rotation_angle
                                if hasattr(parent, "rotation_angle")
                                else parent.rotation()
                            )
                else:
                    self._rotating_item = None
            else:
                self._active_drag_handle = None
                self._rotating_item = None

        # Store positions of selected items for drag undo tracking
        # Must be AFTER super() so item selection is updated. A drilled handle
        # owns its own gesture, so it must not seed a group move command.
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._drill_handle is None
        ):
            self._drag_start_positions = {
                item: item.pos() for item in self.scene().selectedItems()
            }
            from open_garden_planner.core.commands import _item_angle

            self._drag_rotation_starts = {
                item: _item_angle(item) for item in self._drag_start_positions
            }
            self._constraint_propagated_rotation_starts.clear()
            self._child_drag_angle_origins.clear()
            self._drag_rotation_carried_parents.clear()
            self._drag_locked_refusal = False
            self._drag_vertex_starts.clear()
            self._drag_start_undo_depth = self._command_manager.undo_depth
            self._freeze_fixed_drag_items()

    def _freeze_fixed_drag_items(self) -> None:
        """Take ``ItemIsMovable`` away from FIXED items for this drag (#662).

        Qt's own drag handler moves every selected movable item *before* the view
        gets a chance to reset a locked one, so every listener of
        ``ItemPositionHasChanged`` — constraint propagation, snapping, the
        shadow/3D refresh, bed membership, undo watchers — saw positions the
        object never really had.  A locked datum must be inert, not merely
        restored afterwards.

        The flag is put back on release (and on a cancelled/pinched gesture), so
        unlocking keeps working and layer-lock interplay is unchanged.
        """
        from PyQt6.QtWidgets import QGraphicsItem

        from open_garden_planner.core.constraints import ConstraintType

        self._thaw_fixed_drag_items()
        self._freeze_locked_carrier_drags()
        graph = self._canvas_scene.constraint_graph
        fixed_ids = {
            c.anchor_a.item_id
            for c in graph.constraints.values()
            if c.constraint_type == ConstraintType.FIXED
        }
        if not fixed_ids:
            return
        movable = QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        for item in self._drag_start_positions:
            if getattr(item, "item_id", None) not in fixed_ids:
                continue
            if item.flags() & movable:
                self._fixed_drag_flag_restore[item] = True
                item.setFlag(movable, False)

    def _freeze_locked_carrier_drags(self) -> None:
        """Stop a drag that would carry a plant on a locked layer (#1174, option A).

        The mouse drag is a second implementation of the move, so it applies the same
        rule as ``move_object`` / ``move_objects``: a bed, container or trellis may not
        carry a child on a locked layer. Every selected movable item is frozen for this
        gesture (the operation is all-or-nothing), so nothing moves and no step is pushed;
        release thaws them. The status bar says the translated ``carries_locked`` text.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.objects import (
            require_carried_children_unlocked,
        )

        if not self._drag_start_positions:
            return
        try:
            require_carried_children_unlocked(
                self.operation_context,
                list(self._drag_start_positions),
                moved=set(self._drag_start_positions),
            )
        except OperationRefused as refused:
            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
            movable = QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            for item in self._drag_start_positions:
                if item.flags() & movable:
                    self._fixed_drag_flag_restore[item] = True
                    item.setFlag(movable, False)

    def _thaw_fixed_drag_items(self) -> None:
        """Give a drag-frozen FIXED item its ``ItemIsMovable`` flag back (#662)."""
        from PyQt6.QtWidgets import QGraphicsItem

        movable = QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        for item, was_movable in self._fixed_drag_flag_restore.items():
            # Restore the recorded value even when the item left the scene
            # during the gesture (delete + undo must not come back frozen), but
            # never overrule a layer that became locked in the meantime.
            allowed = was_movable and not self._layer_is_locked_for(item)
            item.setFlag(movable, allowed)
        self._fixed_drag_flag_restore.clear()

    def _layer_is_locked_for(self, item: QGraphicsItem) -> bool:
        """Whether *item*'s current layer is locked (the scene's movable rule)."""
        layer_id = getattr(item, "layer_id", None)
        get_layer = getattr(self._canvas_scene, "get_layer_by_id", None)
        if layer_id is None or not callable(get_layer):
            return False
        layer = get_layer(layer_id)
        return bool(getattr(layer, "locked", False))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Handle mouse move for panning, tool operations, and coordinate updates."""
        # Update coordinates display
        scene_pos = self.mapToScene(event.position().toPoint())
        self.coordinates_changed.emit(scene_pos.x(), scene_pos.y())

        # Dynamic Input overlay (Package A US-A4): track the cursor.
        self._update_dynamic_overlay(event.position().toPoint())

        # A pin drag runs without Qt's mouse grabber (PF-CAN-40).
        if self._pin_drag_item is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._pin_drag_item.setPos(scene_pos + self._pin_drag_offset)
                self.viewport().update()
                event.accept()
                return
            # The release happened outside the viewport; commit the move the
            # gesture made instead of dropping its undo step.
            self._finish_pin_drag()
            event.accept()
            return

        # A drill-down member drag is ours too: Qt would move the group (#771).
        if self._drill_drag_item is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._move_drill_down_item(scene_pos)
                self.viewport().update()
                event.accept()
                return
            self._finish_drill_down_drag()
            event.accept()
            return

        # A focused member's handle drag is replayed into its own handlers.
        if self._drill_handle is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._move_drill_handle(scene_pos)
                self.viewport().update()
                event.accept()
                return
            self._finish_drill_handle()
            event.accept()
            return

        # ── Guide drag ─────────────────────────────────────────────────────
        if self._dragging_guide is not None:
            guide = self._dragging_guide
            if guide.is_horizontal:
                guide.position = scene_pos.y()
                self.setCursor(Qt.CursorShape.SplitVCursor)
            else:
                guide.position = scene_pos.x()
                self.setCursor(Qt.CursorShape.SplitHCursor)

            # Add to the gesture's list on first move (lazy: avoids phantom guide on click)
            # (By identity: two guides at one position are equal but are not the same.)
            if (
                self._dragging_guide_is_new
                and self._guide_draft is not None
                and not any(g is guide for g in self._guide_draft)
            ):
                self._guide_draft.append(guide)

            self.scene().update()
            self.viewport().update()
            event.accept()
            return

        # ── Guide hover cursor ─────────────────────────────────────────────
        if self._guides_visible:
            prev_hovered = self._hovered_guide
            self._hovered_guide = self._guide_hit_test(event.position())
            if self._hovered_guide is not None:
                if self._hovered_guide.is_horizontal:
                    self.setCursor(Qt.CursorShape.SplitVCursor)
                else:
                    self.setCursor(Qt.CursorShape.SplitHCursor)
            elif prev_hovered is not None:
                self.unsetCursor()
            if self._hovered_guide is not prev_hovered:
                self.viewport().update()

        if self._panning:
            # Pan the view by translating (the one pan path, shared with #321's
            # two-finger gesture).
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self._pan_by(delta)
            event.accept()
            return

        # Re-establish the mouse grab if Qt silently dropped it between events.
        # This happens with ItemIgnoresTransformations child items in PyQt6.
        if (
            self._active_drag_handle is not None
            and self.scene().mouseGrabberItem() is None
            and self._active_drag_handle.scene() is not None
        ):
            self._active_drag_handle.grabMouse()

        # Delegate to active tool (with anchor snap pre-applied for non-select
        # drawing tools, Package A US-A3).
        tool = self._tool_manager.active_tool
        if tool:
            scene_pos = self._maybe_apply_anchor_snap(tool, scene_pos)
            if tool.mouse_move(event, scene_pos):
                event.accept()
                return

        super().mouseMoveEvent(event)

        # Propagate bed movement to child plants during drag
        self._propagate_bed_children_during_drag()

        # Revert any FIXED-constrained items to their pinned position
        self._enforce_fixed_positions()

        # Clamp POINT_ON_EDGE-constrained items to their edge line during drag
        self._enforce_point_on_edge_positions()

        # Apply object snapping and canvas boundary clamping during drag.
        # A rotation is not a translation: snapping/clamping the selection would
        # move the turned item's pivot and record no undo for it (#485 review).
        if self._rotating_item is None:
            self._apply_object_snap_during_drag()
            self._clamp_dragged_items_to_canvas()
        else:
            self._snap_guides = []

        # Propagate constraints to connected items during drag AND rotation.
        # A rotation moves an item's anchor points (a corner swings), so the
        # partner of a DISTANCE constraint must follow the gesture — otherwise
        # the relation stays red until some later move happens to solve it
        # (#485). During rotation only the rotating item is pinned; see
        # DragConstraints._propagate_constraints_during_drag.
        self._propagate_constraints_during_drag()

        # Update dimension lines in real-time during drag
        if self._drag_start_positions:
            self._canvas_scene.update_dimension_lines()

    def _apply_object_snap_during_drag(self) -> None:
        """Apply object snapping to items being dragged.

        Called after super().mouseMoveEvent() has already moved items.
        Computes snap offsets and adjusts positions accordingly.
        Background images are excluded from snapping.
        """
        from open_garden_planner.ui.canvas.items import BackgroundImageItem

        if not self._object_snap_enabled or not self._drag_start_positions:
            self._snap_guides = []
            return

        selected = self.scene().selectedItems()
        if not selected:
            self._snap_guides = []
            return

        # Don't snap background images
        if all(isinstance(i, BackgroundImageItem) for i in selected):
            self._snap_guides = []
            return

        # Check that at least one item has actually moved (is being dragged)
        any_moved = False
        for item in selected:
            if (
                item in self._drag_start_positions
                and item.pos() != self._drag_start_positions[item]
            ):
                any_moved = True
                break

        if not any_moved:
            self._snap_guides = []
            return

        # Compute combined bounding rect of all selected items
        from open_garden_planner.core.item_geometry import scene_frame_rect

        combined = scene_frame_rect(selected[0])
        for item in selected[1:]:
            combined = combined.united(scene_frame_rect(item))

        # Compute snap against other items (exclude background images as targets)
        exclude = set(selected)
        for scene_item in self.scene().items():
            if isinstance(scene_item, BackgroundImageItem):
                exclude.add(scene_item)
        # Add guide lines as additional snap targets
        guide_x: list[float] = []
        guide_y: list[float] = []
        if self._guides_visible:
            for guide in self._canvas_scene.guide_lines:
                if guide.is_horizontal:
                    guide_y.append(guide.position)
                else:
                    guide_x.append(guide.position)

        snap_result = self._object_snapper.snap(
            combined,
            list(self.scene().items()),
            exclude=exclude,
            canvas_rect=self._canvas_scene.canvas_rect,
            extra_x=guide_x if guide_x else None,
            extra_y=guide_y if guide_y else None,
        )

        # Apply snap offset to all dragged items
        dx = snap_result.snapped_pos.x()
        dy = snap_result.snapped_pos.y()
        if dx != 0 or dy != 0:
            for item in selected:
                item.moveBy(dx, dy)

        # Store guides for rendering and trigger repaint
        self._snap_guides = snap_result.guides
        self.viewport().update()

    def _enforce_fixed_positions(self) -> None:
        return self._drag_constraints._enforce_fixed_positions()

    def _enforce_point_on_edge_positions(self) -> None:
        return self._drag_constraints._enforce_point_on_edge_positions()

    def _clamp_dragged_items_to_canvas(self) -> None:
        """Clamp items to canvas boundaries during mouse drag.

        Called after super().mouseMoveEvent() and object snapping.
        Only acts when a drag is in progress (drag_start_positions is populated).
        """
        if not self._drag_start_positions:
            return

        selected = self.scene().selectedItems()
        if not selected:
            return

        # Only clamp if items have actually moved
        any_moved = any(
            item in self._drag_start_positions
            and item.pos() != self._drag_start_positions[item]
            for item in selected
        )
        if not any_moved:
            return

        self._clamp_items_to_canvas(selected)

    def _compute_constraint_propagation(
        self,
        moved_items: list[QGraphicsItem],
        delta: QPointF,
    ) -> list[tuple[QGraphicsItem, QPointF]]:
        return self._drag_constraints._compute_constraint_propagation(moved_items, delta)

    def _propagate_constraints_during_drag(self) -> None:
        return self._drag_constraints._propagate_constraints_during_drag()

    def _rotation_partner_moves(
        self, rotated_item: QGraphicsItem
    ) -> list[tuple[QGraphicsItem, QPointF, QPointF]]:
        """Partner corrections a rotation gesture applied, as ``(item, before, after)``.

        ``_propagate_constraints_during_drag`` records every constraint-corrected
        item's pre-gesture position the first time it moves it. A finished
        rotation hands those records to ``RotateItemCommand`` so one Ctrl+Z
        reverses the angle AND the corrections (#485). Items the solver left
        where they started are omitted — they need no command entry.
        """
        moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
        for item, before in self._constraint_propagated_starts.items():
            if item is rotated_item:
                continue
            after = item.pos()
            if after.x() == before.x() and after.y() == before.y():
                continue
            moves.append((item, QPointF(before), QPointF(after)))
        return moves

    def _rotation_partner_vertex_moves(
        self,
    ) -> list[tuple[QGraphicsItem, int, QPointF, QPointF]]:
        """Vertex-level solver corrections a rotation or drag applied to a deformable partner.

        A polygon with two or more constrained vertices is deformable, so the
        solver can move individual vertices instead of translating it. Those
        corrections are recorded per vertex during the gesture and replayed by
        ``RotateItemCommand`` with the angle (#485) or by the drag's move step (#826).
        """
        moves: list[tuple[QGraphicsItem, int, QPointF, QPointF]] = []
        for item, index, before in self._drag_vertex_starts.values():
            if not hasattr(item, "_get_vertex_position"):
                continue
            after = item._get_vertex_position(index)  # type: ignore[attr-defined]
            if (
                abs(after.x() - before.x()) <= 1e-9
                and abs(after.y() - before.y()) <= 1e-9
            ):
                continue
            moves.append((item, index, QPointF(before), QPointF(after)))
        return moves

    def _rotation_partner_rotations(
        self, rotated_item: QGraphicsItem
    ) -> list[tuple[QGraphicsItem, float, float, Any]]:
        """Rigid partner rotations a rotation gesture applied (#1317)."""
        from open_garden_planner.core.commands import _item_angle
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

        out: list[tuple[QGraphicsItem, float, float, Any]] = []
        for item, start_angle in self._constraint_propagated_rotation_starts.items():
            if item is rotated_item:
                continue
            if not callable(getattr(item, "_apply_rotation", None)):
                continue
            current = _item_angle(item)
            if abs(current - start_angle) <= 1e-9:
                continue
            out.append((item, start_angle, current, apply_rotation))
        return out

    def _rotation_child_moves(
        self,
    ) -> list[tuple[QGraphicsItem, QPointF, QPointF, float, float]]:
        """Plant-parent children / bound points moved by a rotation, old -> new."""
        from open_garden_planner.core.commands import _item_angle

        out: list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] = []
        for child, start_angle in self._child_drag_angle_origins.items():
            old_pos = self._child_drag_origins.get(child)
            if old_pos is None:
                continue
            new_pos = QPointF(child.pos())
            current_angle = _item_angle(child)
            if old_pos == new_pos and abs(current_angle - start_angle) <= 1e-9:
                continue
            out.append(
                (child, QPointF(old_pos), new_pos, start_angle, current_angle)
            )
        return out

    def _drag_rotation_changes(
        self,
    ) -> list[tuple[QGraphicsItem, float, float, Any]]:
        """Every angle the live solve changed during the current drag (#1317)."""
        from open_garden_planner.core.commands import _item_angle
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

        starts: dict[QGraphicsItem, float] = {}
        starts.update(self._constraint_propagated_rotation_starts)
        starts.update(self._drag_rotation_starts)
        out: list[tuple[QGraphicsItem, float, float, Any]] = []
        for item, start_angle in starts.items():
            if not callable(getattr(item, "_apply_rotation", None)):
                continue
            current = _item_angle(item)
            if abs(current - start_angle) <= 1e-9:
                continue
            out.append((item, start_angle, current, apply_rotation))
        return out

    def _record_propagated_rotation_start(self, item: QGraphicsItem) -> None:
        """Record ``item``'s pre-solver angle the first time the solver turns it."""
        if item in self._constraint_propagated_rotation_starts:
            return
        from open_garden_planner.core.commands import _item_angle

        start = self._drag_rotation_starts.get(item)
        if start is None:
            start = _item_angle(item)
        self._constraint_propagated_rotation_starts[item] = start

    def _propagate_rotated_children_during_drag(
        self, rotated_parents: list[QGraphicsItem]
    ) -> None:
        """Turn the plants and bound points carried by rotated plant parents (#1317).

        Also restores a parent's carried children to their start orientation when
        a later frame no longer turns it, so the live preview never keeps a
        rotation the solver withdrew.
        """
        from open_garden_planner.core.commands import (
            _apply_item_angle,
            _canonical_local_pivot,
            _item_angle,
            _rotated_child_position,
        )
        from open_garden_planner.core.object_types import is_plant_parent_type
        from open_garden_planner.core.reference_points import carried_by_moved
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.group_item import GroupItem

        for parent in rotated_parents:
            if parent is None or getattr(parent, "item_id", None) is None:
                continue
            if isinstance(parent, GroupItem):
                continue
            start_angle = self._drag_rotation_starts.get(parent)
            if start_angle is None:
                start_angle = self._constraint_propagated_rotation_starts.get(parent)
            if start_angle is None and parent is self._rotating_item:
                start_angle = self._rotation_initial_angle
            if start_angle is None:
                continue
            current_angle = _item_angle(parent)
            delta_deg = current_angle - start_angle
            pivot_local = _canonical_local_pivot(parent)
            if pivot_local is None:
                continue
            start_pos = self._drag_start_positions.get(parent)
            if start_pos is None:
                start_pos = self._constraint_propagated_starts.get(parent)
            if start_pos is None:
                start_pos = QPointF(parent.pos())
            current_pos = QPointF(parent.pos())
            pivot = QPointF(
                start_pos.x() + pivot_local[0], start_pos.y() + pivot_local[1]
            )
            angle_rad = math.radians(delta_deg)
            cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)
            shift = current_pos - start_pos

            children: list[QGraphicsItem] = []
            finder = getattr(self._canvas_scene, "find_item_by_id", None)
            if (
                isinstance(parent, GardenItemMixin)
                and is_plant_parent_type(parent.object_type)
                and callable(finder)
            ):
                from open_garden_planner.core.commands import bed_child_has_constraints

                for child_id in parent.child_item_ids:
                    child = finder(child_id)
                    if (
                        child is None
                        or child in self._drag_start_positions
                        or bed_child_has_constraints(self._canvas_scene, child_id)
                    ):
                        continue
                    children.append(child)
            for point, _carrier in carried_by_moved(self._canvas_scene, [parent]):
                if point in self._drag_start_positions:
                    continue
                if all(point is not child for child in children):
                    children.append(point)

            if not children:
                continue
            self._drag_rotation_carried_parents.add(parent)
            for child in children:
                if child not in self._child_drag_origins:
                    self._child_drag_origins[child] = QPointF(child.pos())
                if child not in self._child_drag_angle_origins:
                    self._child_drag_angle_origins[child] = _item_angle(child)
                origin = self._child_drag_origins[child]
                target_pos = _rotated_child_position(
                    child, origin, pivot, cos_a, sin_a, shift
                )
                target_angle = self._child_drag_angle_origins[child] + delta_deg
                if abs(target_angle - _item_angle(child)) > 1e-12:
                    _apply_item_angle(child, target_angle)
                exact = getattr(child, "set_pos_exact", None)
                if callable(exact):
                    exact(target_pos)
                else:
                    child.setPos(target_pos)

    def _ensure_rotation_undo(
        self,
        rotating_item: QGraphicsItem | None,
        initial_angle: float,
        undo_depth_before: int,
    ) -> None:
        """Guarantee a finished rotation gesture produced its one undo entry.

        The item's own ``_on_rotation_end`` normally registers the command while
        the handle handles the release. This safety net covers the paths where
        that cannot happen — a tool consumes the release before Qt dispatches
        it, or the handle was destroyed mid-drag — so the scene can never be
        left with an angle change the undo stack does not know about (the
        shape of the owner's skipped-undo report on #485). It registers only
        when the stack did NOT grow during the release, so an ordinary rotation
        still has exactly one entry.
        """
        if rotating_item is None:
            return
        if self._command_manager.undo_depth != undo_depth_before:
            return

        from open_garden_planner.ui.canvas.geometry_apply import (
            register_rotation_command,
        )

        register_rotation_command(rotating_item, initial_angle)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Handle mouse release to stop panning and finish tool operations."""
        # A pin drag has no Qt grabber; its release is the one undo step.
        if self._pin_drag_item is not None:
            self._finish_pin_drag()
            event.accept()
            return

        # A drill-down member drag is committed here (#771).
        if self._drill_drag_item is not None and event.button() == Qt.MouseButton.LeftButton:
            self._finish_drill_down_drag()
            event.accept()
            return

        # A focused member's handle drag is committed through its own release
        # handler (#771).
        if self._drill_handle is not None and event.button() == Qt.MouseButton.LeftButton:
            self._finish_drill_handle()
            event.accept()
            return

        # Capture the rotation state before any path below can clear it (#485):
        # a release that never reaches the handle must still become one undo
        # entry, or a rotation would be left that no Ctrl+Z can reverse.
        rotating_item = self._rotating_item
        rotation_initial_angle = self._rotation_initial_angle
        undo_depth_before = self._command_manager.undo_depth

        # Clear snap guides
        if self._snap_guides:
            self._snap_guides = []
            self.viewport().update()

        # ── Finalize guide drag ─────────────────────────────────────────────
        if (
            self._dragging_guide is not None
            and event.button() == Qt.MouseButton.LeftButton
        ):
            guide = self._dragging_guide
            vp_pos = event.position()
            rs = self.RULER_SIZE

            # Dragged back into ruler area → remove guide
            dropped_on_ruler = (guide.is_horizontal and vp_pos.y() < rs) or (
                not guide.is_horizontal and vp_pos.x() < rs
            )
            if dropped_on_ruler and self._guide_draft is not None:
                # By identity: a new guide dropped back on the ruler must not take an
                # existing guide at the same position with it.
                self._guide_draft[:] = [g for g in self._guide_draft if g is not guide]

            self._end_guide_gesture()
            self.unsetCursor()
            self.scene().update()
            self.viewport().update()
            event.accept()
            return

        if event.button() == Qt.MouseButton.MiddleButton:
            self._panning = False
            # Restore tool cursor
            tool = self._tool_manager.active_tool
            if tool:
                self.setCursor(tool.cursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return

        # Re-establish mouse grab if Qt dropped it (ItemIgnoresTransformations bug).
        # Must happen BEFORE super() so the handle receives the release event.
        if (self._active_drag_handle is not None
                and self.scene().mouseGrabberItem() is None
                and self._active_drag_handle.scene() is not None):
            self._active_drag_handle.grabMouse()

        # Capture whether a vertex drag is ending so we can enforce constraints below.
        was_vertex_drag = (
            isinstance(self._active_drag_handle, VertexHandle)
            and event.button() == Qt.MouseButton.LeftButton
        )
        if was_vertex_drag:
            self._deferring_vertex_undo = True
            self._deferred_vertex_move = None

        # Qt can register a rotation inside the handle's release, and a tool
        # can consume the release. Both must see a no-op on refusal (#826).
        if self._drag_locked_refusal and event.button() == Qt.MouseButton.LeftButton:
            if rotating_item is not None:
                from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

                apply_rotation(rotating_item, rotation_initial_angle)
            self._revert_drag_to_starts()
            self._clear_drag_tracking()

        # Clear the handle tracking regardless of what handles the release
        self._active_drag_handle = None
        self._rotating_item = None

        # Delegate to active tool
        tool = self._tool_manager.active_tool
        if tool:
            scene_pos = self.mapToScene(event.position().toPoint())
            scene_pos = self._maybe_apply_anchor_snap(tool, scene_pos)
            if tool.mouse_release(event, scene_pos):
                self.refresh_input_anchor()
                event.accept()
                # Register BEFORE the tracking is cleared: a rotation that the
                # handle never saw still needs its partner corrections (#485).
                self._ensure_rotation_undo(
                    rotating_item, rotation_initial_angle, undo_depth_before
                )
                self._clear_drag_tracking()
                if was_vertex_drag:
                    self._deferring_vertex_undo = False
                self._thaw_fixed_drag_items()
                return

        super().mouseReleaseEvent(event)
        self._ensure_rotation_undo(
            rotating_item, rotation_initial_angle, undo_depth_before
        )
        if rotating_item is not None:
            self._drag_vertex_starts.clear()

        if was_vertex_drag:
            self._deferring_vertex_undo = False
            self._enforce_after_vertex_drag()

        any_dragged = any(
            item.pos() != pos for item, pos in self._drag_start_positions.items()
        )
        # Check if items were dragged and create undo command
        if event.button() == Qt.MouseButton.LeftButton and self._drag_start_positions:
            self._finalize_drag_move()
        self._thaw_fixed_drag_items()
        finish_drill = getattr(tool, "finish_pending_drill_down", None)
        if callable(finish_drill):
            finish_drill(event, any_dragged)

    def _enforce_after_vertex_drag(self) -> None:
        return self._drag_constraints._enforce_after_vertex_drag()

    def _reenforce_parallel_after_vertex_move(self, item: object, vertex_index: int) -> None:
        return self._drag_constraints._reenforce_parallel_after_vertex_move(item, vertex_index)

    def apply_vertex_release_corrections(
        self, item: object, vertex_index: int, drop_below: float = 0.01
    ) -> list[tuple[Any, int, QPointF, QPointF]]:
        """The corrections a vertex drag's release applies, applied; see DragConstraints."""
        return self._drag_constraints.apply_vertex_release_corrections(
            item, vertex_index, drop_below=drop_below
        )

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Handle mouse double click for tool operations and constraint editing."""
        scene_pos = self.mapToScene(event.position().toPoint())

        # Double-click on a guide line → edit its position numerically
        if self._guides_visible and event.button() == Qt.MouseButton.LeftButton:
            hit = self._guide_hit_test(event.position())
            if hit:
                self._edit_guide_position(hit)
                event.accept()
                return

        # Check if double-click is on a dimension line to edit constraint.
        # While a polygon is in vertex edit mode its handles own the clicks;
        # a constraint overlay near a vertex must not steal them (#1319).
        editing_items = list(self._canvas_scene.selectedItems())
        effective = getattr(self, "effective_selection", None)
        if callable(effective):
            editing_items.extend(effective())
        vertex_editing = any(
            getattr(item, "is_vertex_edit_mode", False) for item in editing_items
        )
        if event.button() == Qt.MouseButton.LeftButton and not vertex_editing:
            cid = self._canvas_scene.dimension_line_manager.get_constraint_at(scene_pos)
            if cid is not None:
                self._edit_constraint_distance(cid)
                event.accept()
                return

        # Open a note through the same device-aware pin query (PF-CAN-40).
        if event.button() == Qt.MouseButton.LeftButton:
            tool = self._tool_manager.active_tool
            if (
                tool is not None
                and getattr(tool, "tool_type", None) == ToolType.SELECT
            ):
                pin = self._journal_pin_at(scene_pos)
                if pin is not None:
                    self.request_journal_note_edit(pin.note_id)
                    event.accept()
                    return

        tool = self._tool_manager.active_tool
        if tool and tool.mouse_double_click(event, scene_pos):
            self.refresh_input_anchor()
            event.accept()
            return

        # Snapshot positions and scroll state before delegating:
        # Qt's QGraphicsView::mouseDoubleClickEvent internally re-runs its press handler
        # (mousePressEventHandler), which can interact with ItemIsMovable and AnchorUnderMouse
        # under the Y-flip transform to produce spurious position jumps and view panning (issue #108).
        _pre_dbl = {item: item.pos() for item in self.scene().selectedItems()}
        _hbar = self.horizontalScrollBar().value()
        _vbar = self.verticalScrollBar().value()

        super().mouseDoubleClickEvent(event)

        # Restore any position that shifted during double-click processing.
        for item, pos in _pre_dbl.items():
            if item.pos() != pos:
                _log.warning(
                    "Double-click caused position drift on %s: %s → %s (zoom=%.2f) — restoring.",
                    type(item).__name__,
                    pos,
                    item.pos(),
                    self._zoom_factor,
                )
                item.setPos(pos)

        # Restore scroll position if the internal press handler panned the view.
        if self.horizontalScrollBar().value() != _hbar:
            _log.warning(
                "Double-click caused H-scroll drift: %d → %d (zoom=%.2f) — restoring.",
                _hbar,
                self.horizontalScrollBar().value(),
                self._zoom_factor,
            )
            self.horizontalScrollBar().setValue(_hbar)
        if self.verticalScrollBar().value() != _vbar:
            _log.warning(
                "Double-click caused V-scroll drift: %d → %d (zoom=%.2f) — restoring.",
                _vbar,
                self.verticalScrollBar().value(),
                self._zoom_factor,
            )
            self.verticalScrollBar().setValue(_vbar)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle key press for tool operations and editing."""
        # One declaration for both Esc tests in this handler (gate G7 counts a key per
        # handler): the inner-mode branch here and ``escape_ends_tool`` below.
        is_escape = event.key() == declare_key(
            "CanvasView.keyPressEvent", Qt.Key.Key_Escape,
            view_only=(
                "Leaves the innermost mode, or ends the active tool as picking another tool "
                "does (the agent's set_active_tool runs the same deactivate). The active "
                "tool's own key_press sees the Esc first; the Text and Callout tools' Esc "
                "settles a pending note there and is counted at those tools."
            ),
        )
        # Esc's narrower meanings (calibration, vertex editing, group
        # drill-down) take an Esc of their own before a tool is ended.
        if is_escape and self._escape_inner_mode():
            event.accept()
            return

        # Handle Copy (Ctrl+C)
        if (
            event.key()
            == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_C, op="copy_objects")
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.copy_selected()
            event.accept()
            return

        # Handle Cut (Ctrl+X)
        if (
            event.key()
            == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_X, op="cut_objects")
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.cut_selected()
            event.accept()
            return

        # Handle Paste (Ctrl+V)
        if (
            event.key()
            == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_V, op="paste_objects")
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.paste()
            event.accept()
            return

        # Handle Duplicate (Ctrl+D)
        if (
            event.key()
            == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_D, op="duplicate_objects")
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.duplicate_selected()
            event.accept()
            return

        # Handle Group (Ctrl+G) / Ungroup (Ctrl+Shift+G)
        # (Ctrl+Shift+G is ungroup_objects: the same key with Shift.)
        if (
            event.key() == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_G,
                                       op="group_objects")
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.ungroup_selected()
            else:
                self.group_selected()
            event.accept()
            return

        # Dispatch bare letter/digit keys to registered tools via their shortcut attribute.
        # Guard: no modifier keys; scene not editing text (label edit in progress).
        _focus = self._canvas_scene.focusItem()
        # Only the three inline editors declare the marker; a focused panel or a
        # scene item that happens to have a text-like attribute is not an edit
        # (#829).
        _in_text_edit = _focus is not None and bool(
            getattr(_focus, "is_inline_text_editor", False)
        )

        # Route coordinate-input characters (Package A US-A4) into the Dynamic
        # Input overlay so the user can type `@500,0`, `@300<45`, etc. without
        # ever clicking into the floating fields.  Runs before the tool-shortcut
        # dispatcher: coordinate characters never overlap with tool letters,
        # but explicit ordering avoids surprises if a future tool grabs e.g. ','.
        # ``not event.modifiers()`` mirrors the guard on the tool-shortcut
        # dispatcher below so e.g. a future ``Ctrl+,`` menu accelerator is not
        # silently swallowed here.
        if (
            self._dynamic_input_enabled
            and not event.modifiers()
            and not _in_text_edit
            and event.text()
            and self._is_coord_input_char(event.text())
        ):
            tool = self._tool_manager.active_tool
            if (
                tool is not None
                and getattr(tool, "tool_type", None) != ToolType.SELECT
                and getattr(tool, "last_point", None) is not None
            ):
                overlay = self._ensure_dynamic_overlay()
                overlay.forward_keystroke(event.text())
                event.accept()
                return

        if not event.modifiers() and not _in_text_edit and event.text():
            _key = event.text().upper()
            for _tool in self._tool_manager._tools.values():
                if _tool.shortcut and _tool.shortcut.upper() == _key:
                    self.set_active_tool(_tool.tool_type)
                    event.accept()
                    return

        # Delegate to active tool first
        tool = self._tool_manager.active_tool
        escape_ends_tool = (
            is_escape   # declared at the top of this handler
            and getattr(tool, "tool_type", None) is not ToolType.SELECT
        )
        if escape_ends_tool and _in_text_edit:
            # Innermost consumer first: the focused inline editor (a text
            # annotation, a label) finishes its edit on this same Esc. The
            # view sees keys before the scene, so without this the tool
            # switch below would swallow the key and the edit would need a
            # second Esc (senior review of PR #783).
            super().keyPressEvent(event)
        handled = bool(tool and tool.key_press(event))
        # Esc always ends the active tool, whatever the tool cancelled itself:
        # the canvas is back on Select, as after V (manual test, PR #783).
        if escape_ends_tool and self.return_to_select_tool():
            handled = True
        if handled:
            self.refresh_input_anchor()
            event.accept()
            return

        # Handle Delete key
        if event.key() == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_Delete,
                                      op="delete_objects"):
            self._delete_selected_items()
            event.accept()
            return

        # Handle arrow keys for moving selected items
        if event.key() in (
            declare_key("CanvasView.keyPressEvent", Qt.Key.Key_Left, op="move_objects"),
            declare_key("CanvasView.keyPressEvent", Qt.Key.Key_Right, op="move_objects"),
            declare_key("CanvasView.keyPressEvent", Qt.Key.Key_Up, op="move_objects"),
            declare_key("CanvasView.keyPressEvent", Qt.Key.Key_Down, op="move_objects"),
        ):
            self._move_selected_items(event)
            event.accept()
            return

        super().keyPressEvent(event)

    def _edit_constraint_distance(self, constraint_id) -> None:
        """Open dialog to edit a constraint's target distance.

        After the user confirms a new distance, the shared body
        (``ui.operations.constraints.edit_constraint_value``, the agent's tool too,
        #819) runs the solver so objects move to satisfy the new value; the change
        and the moves are a single undo step.

        Args:
            constraint_id: UUID of the constraint to edit
        """
        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.core.measure_snapper import is_vertex_deformable
        from open_garden_planner.core.tools.constraint_tool import DistanceInputDialog
        from open_garden_planner.ui.operations.constraints import (
            EDITABLE_TYPES,
            edit_constraint_value,
        )

        graph = self._canvas_scene.constraint_graph
        constraint = graph.constraints.get(constraint_id)
        if constraint is None:
            return
        if constraint.constraint_type == ConstraintType.EDGE_LENGTH:
            # A rigid shape cannot change its own edge length through the
            # positional solver (round-4 review P0): asked before the dialog.
            item = self._find_any_item(constraint.anchor_a.item_id)
            if item is None or not is_vertex_deformable(item):
                self.set_status_message(
                    self.tr(
                        "This edge length belongs to a rigid shape. Remove the constraint and resize the shape instead."
                    )
                )
                return
        if constraint.constraint_type not in EDITABLE_TYPES:
            return

        dialog = DistanceInputDialog(constraint.target_distance, self)
        if not dialog.exec():
            return
        try:
            edit_constraint_value(
                self.operation_context,
                constraint_id=str(constraint_id),
                value=dialog.distance_cm(),
            )
        except OperationRefused as refused:
            # An unchanged value pushes nothing, silently, as before #819.
            if refused.code == "not_feasible":
                from PyQt6.QtCore import QCoreApplication
                from PyQt6.QtWidgets import QMessageBox

                QMessageBox.warning(
                    self,
                    QCoreApplication.translate("ConstraintTool", "Conflicting Constraint"),
                    QCoreApplication.translate(
                        "ConstraintTool",
                        "This constraint conflicts with existing constraints "
                        "and cannot be applied. The existing constraints are unchanged.",
                    ),
                )
            elif refused.code != "unchanged" and self._report_constraint_refusal(refused) is not None:
                _log.warning("Constraint edit refused: %s", refused)

    @staticmethod
    def _get_vertex_local(item: QGraphicsItem, index: int) -> QPointF | None:
        """Get a vertex position in item-local coordinates."""
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

        if isinstance(item, PolygonItem):
            polygon = item.polygon()
            if 0 <= index < polygon.count():
                return polygon.at(index)
        elif isinstance(item, PolylineItem):
            points = item.points
            if 0 <= index < len(points):
                return QPointF(points[index])
        return None

    @staticmethod
    def _iter_item_vertices(item: QGraphicsItem) -> list[QPointF]:
        """Return current vertices of a deformable item in item-local coords.

        Dispatches on item type so callers don't have to special-case the
        polygon ``polygon().at(i)`` API vs the polyline ``_points`` list.
        """
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

        if isinstance(item, PolygonItem):
            pg = item.polygon()
            return [QPointF(pg.at(i)) for i in range(pg.count())]
        if isinstance(item, PolylineItem):
            return [QPointF(p) for p in item.points]
        return []

    @property
    def drag_constraints(self) -> DragConstraints:
        """Public constraint-solving collaborator for this view (#1132)."""
        return self._drag_constraints

    @staticmethod
    def _gather_deformable_info(
        item_map: dict,
    ) -> tuple[set, dict[..., list[tuple[float, float]]]]:
        return DragConstraints.gather_deformable_info(item_map)

    def _compute_edge_length_constraint_moves(
        self, command: AddConstraintCommand
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
    ]:
        from open_garden_planner.ui.constraint_solving import (
            compute_edge_length_constraint_moves,
        )

        return compute_edge_length_constraint_moves(self, command)

    def _compute_constraint_solve_moves(
        self,
        extra_pinned: set | None = None,
        scope_ids: set | None = None,
        *,
        require_converged: bool = False,
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
    ]:
        from open_garden_planner.ui.constraint_solving import (
            compute_constraint_solve_moves,
        )

        return compute_constraint_solve_moves(
            self, extra_pinned, scope_ids=scope_ids, require_converged=require_converged
        )

    def constraint_solve(
        self,
        extra_pinned: set | None = None,
        scope_ids: set | None = None,
        drop_below: float = 0.01,
    ) -> tuple[
        list[tuple[QGraphicsItem, QPointF, QPointF]],
        list[tuple[QGraphicsItem, int, QPointF, QPointF]],
        list[tuple[QGraphicsItem, float, float, Any]],
        bool,
    ]:
        """The committed solve with its verdict: moves, vertex moves, rotations, converged (#825).

        ``drop_below``: moves no longer than this (cm, per axis) are left out; the GUI's
        0.01, the agent's 0."""
        return self._drag_constraints.solve_with_convergence(
            extra_pinned, scope_ids=scope_ids, drop_below=drop_below
        )

    def _delete_selected_items(self) -> None:
        """Delete the selection as ONE undo step (``ui.operations.objects.delete_items``).

        The view collects the input and asks the question; the shared operation body
        does the delete, so the Delete key and the agent's ``delete_object`` cannot
        drift (#813). It also removes every constraint referencing the deleted items,
        their linked roof ridges and their journal notes, all in that one step. If a
        bed with children is selected, the user is asked whether the plants go too.
        """
        from open_garden_planner.ui.canvas.items.group_item import top_level_selection

        if self._drill_down_item is not None:
            self.set_status_message(
                self.tr(
                    "Press Esc to leave the group before cutting or deleting "
                    "one of its members"
                )
            )
            return
        selected = top_level_selection(list(self.scene().selectedItems()))
        if not selected:
            return

        delete_contained_plants = self._ask_delete_contained_plants(selected)
        if delete_contained_plants is None:
            return

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for

        try:
            delete_items(
                self.operation_context,
                selected,
                delete_contained_plants=delete_contained_plants,
                note_commands=self._journal_note_commands,
            )
        except OperationRefused as refused:
            self.set_status_message(message_for(self.delete_refusal_messages(), refused))

    @staticmethod
    def delete_refusal_messages() -> dict[str, str]:
        """The status text for each code the Delete key's shared body can raise (#1174)."""
        from open_garden_planner.core.tools.refusal_messages import common_messages

        return {
            **common_messages(),
            "contains_locked": QCoreApplication.translate(
                "CanvasView",
                "The bed or container holds a plant on a locked layer; unlock the layer first, or keep the plants. Nothing was deleted",
            ),
        }

    @staticmethod
    def paste_refusal_messages() -> dict[str, str]:
        """The status text for each code a paste can raise (#1174)."""
        from open_garden_planner.core.tools.refusal_messages import common_messages

        return {
            **common_messages(),
            "clipboard_empty": QCoreApplication.translate("CanvasView", "Nothing to paste"),
            "ridge_only": QCoreApplication.translate("CanvasView", "Nothing to paste"),
            "nothing_created": QCoreApplication.translate("CanvasView", "Nothing to paste"),
            "layer_locked": QCoreApplication.translate(
                "CanvasView",
                "The copied objects' layer is locked; unlock it before pasting",
            ),
        }

    def _ask_delete_contained_plants(self, selected: list[Any]) -> bool | None:
        """The "Delete Bed" question for a delete or a cut: ``True`` deletes the plants too.

        Asked only when a selected plant-parent (bed, container, trellis) holds plants.
        Returns ``False`` for "Keep plants" (``DeleteItemsCommand`` detaches the children
        on execute and reattaches them on undo), and ``None`` when the user cancels.
        """
        beds_with_children = [
            item
            for item in iter_plant_parents(selected)
            if item.has_children
        ]
        if not beds_with_children:
            return False
        from PyQt6.QtWidgets import QMessageBox

        msg = QMessageBox(self)
        msg.setWindowTitle(self.tr("Delete Bed"))
        msg.setText(
            self.tr(
                "The selected bed(s) contain plants. What would you like to do?"
            )
        )
        delete_all_btn = msg.addButton(
            self.tr("Delete bed and plants"),
            QMessageBox.ButtonRole.DestructiveRole,
        )
        msg.addButton(
            self.tr("Keep plants"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        cancel_btn = msg.addButton(QMessageBox.StandardButton.Cancel)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == cancel_btn:
            return None
        return bool(clicked == delete_all_btn)

    def _journal_note_commands(self, pins: list[Any]) -> list[Any]:
        """The ProjectData-linked note commands for deleted journal pins.

        Each pin goes through ``DeleteJournalNoteCommand``, which also prunes the
        matching note dict from ProjectData; a bare item delete would orphan the
        note. The app provides the commands through ``journal_note_command_factory``
        and the delete wraps them in its ONE compound (a separate command left a
        zombie: one undo restored the group and pin but not the note, round-8
        review P1). A bare view without the factory falls back to the signal.
        """
        note_ids = [pin.note_id for pin in pins]
        factory = self.journal_note_command_factory
        if callable(factory):
            return list(factory(note_ids))
        self.journal_notes_batch_delete_requested.emit(note_ids)
        return []

    @property
    def operation_context(self) -> OpContext:
        """The context the view's operations run with (#813).

        The app's own context (``op_context``, set by ``GardenPlannerApp``), or, for
        a bare view, one over this view, its scene and a document of its own. The
        fallback carries a real ``ProjectManager`` because an operation that BUILDS an
        object does so through the file loader's factory (``create_object``), and a
        drawing tool reaches that operation: a bare view used to hand it a namespace
        without one and the polyline's Enter raised ``AttributeError`` (#1259's
        first run, 13 tests). Built once per view; the app path never uses it.
        """
        if self.op_context is not None:
            return self.op_context
        if self._bare_operation_context is None:
            from open_garden_planner.core.project import ProjectManager
            from open_garden_planner.core.sim_clock import SimClock
            from open_garden_planner.services.soil_service import SoilService

            project = ProjectManager()
            self._bare_operation_context = OpContext(
                SimpleNamespace(
                    canvas_scene=self._canvas_scene,
                    canvas_view=self,
                    _project_manager=project,
                    _soil_service=SoilService(project),
                    _sim_clock=SimClock(),
                )
            )
        return cast("OpContext", self._bare_operation_context)

    def run_operation(self, name: str, **params: Any) -> dict[str, Any]:
        """Run the registered operation ``name`` with this view's context (#818).

        The way a drawing tool (``core/tools``, which may not import ``ui`` at module
        level) reaches the SAME operation the agent's MCP tool of that name runs: one
        undo step, one set of refusals. Raises ``OperationRefused`` (a ``ValueError``)
        when the operation refuses; the plan is then untouched.
        """
        from open_garden_planner.core.operations import OPERATIONS
        from open_garden_planner.ui.operations import geometry  # noqa: F401  (registers them)

        result: dict[str, Any] = OPERATIONS[name].fn(self.operation_context, **params)
        return result

    def _move_selected_items(self, event: QKeyEvent) -> None:
        """Move selected items based on arrow key with undo support.

        Normal: move by grid size (default 50cm)
        Shift: move by 1cm (precision mode)

        This method has no explicit handling for Ctrl / Ctrl+Shift
        modifiers on purpose: ``keyPressEvent`` routes every arrow key here
        regardless of modifiers, but Ctrl+Up/Down and Ctrl+Shift+Up/Down
        never actually arrive here in practice, because the Edit ▸ Arrange
        QAction shortcuts (``Bring Forward`` / ``Send Backward`` / etc.,
        issue #338) register those exact key combinations at the window
        level; Qt's shortcut system consumes them before this widget's
        ``keyPressEvent`` is even called. Only bare and Shift+arrow ever
        reach this function's ``event.modifiers()`` check below.
        """
        from open_garden_planner.ui.canvas.items.group_item import top_level_selection

        if self._drill_down_item is not None:
            selected = [self._drill_down_item]
        else:
            selected = top_level_selection(list(self.scene().selectedItems()))
        if not selected:
            return

        # Exclude items that are FIXED (pinned in place)
        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        fixed_ids = {
            c.anchor_a.item_id
            for c in self._canvas_scene.constraint_graph.constraints.values()
            if c.constraint_type == ConstraintType.FIXED
        }
        selected = [
            item
            for item in selected
            if not (isinstance(item, GardenItemMixin) and item.item_id in fixed_ids)
        ]
        if not selected:
            return

        # Determine move distance: 1cm precision with Shift, otherwise grid size
        distance = (
            nudge_fine_cm(active_unit_system())
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            else self._grid_size
        )

        # Determine direction (scene Y increases downward, but we want
        # Up arrow to move items up visually, which means negative Y)
        dx, dy = 0.0, 0.0
        if event.key() == declare_key(
            "CanvasView._move_selected_items", Qt.Key.Key_Left, op="move_objects"
        ):
            dx = -distance
        elif event.key() == declare_key(
            "CanvasView._move_selected_items", Qt.Key.Key_Right, op="move_objects"
        ):
            dx = distance
        elif event.key() == declare_key(
            "CanvasView._move_selected_items", Qt.Key.Key_Up, op="move_objects"
        ):
            dy = distance  # Up arrow = positive Y (up in our flipped view)
        elif event.key() == declare_key(
            "CanvasView._move_selected_items", Qt.Key.Key_Down, op="move_objects"
        ):
            dy = -distance  # Down arrow = negative Y (down in our flipped view)

        if self._drill_down_item is None:
            self._nudge_through_operation(selected, dx, dy)
            return

        # Include child plants of the focused member (a bed inside the group):
        # the same answer the drag and the agent's moves use (#813).
        selected.extend(
            carried_plants(self.operation_context, selected, skip_constrained=True)
        )
        # Clamp delta to keep items inside the canvas
        delta = self._clamp_delta_to_canvas(selected, QPointF(dx, dy))
        if delta.x() == 0 and delta.y() == 0:
            return

        reason = self.drill_down_movement_reason()
        if reason is None:
            reason = self._drill_down_carried_locked_reason(self._drill_down_item)
        if reason is not None:
            self.set_status_message(reason)
            return
        # The focused member moves through the agent's move_object (#1256). The
        # operation maps the scene delta into the member's group frame (PF-CAN-70)
        # and carries its bed children with the member's net scene delta (#1021).
        declare_key("CanvasView._move_selected_items", Qt.Key.Key_Left, op="move_object")
        declare_key("CanvasView._move_selected_items", Qt.Key.Key_Right, op="move_object")
        declare_key("CanvasView._move_selected_items", Qt.Key.Key_Up, op="move_object")
        declare_key("CanvasView._move_selected_items", Qt.Key.Key_Down, op="move_object")
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.objects import move_object

        member = self._drill_down_item
        try:
            move_object(
                self.operation_context,
                item_id=str(member.item_id),
                dx=delta.x(),
                dy=delta.y(),
                clamp_to_canvas=False,
            )
        except OperationRefused as refused:
            if refused.code in ("at_edge", "no_offset"):
                return
            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
        except ValueError:
            return

    def _nudge_through_operation(
        self, selected: list[QGraphicsItem], dx: float, dy: float
    ) -> None:
        """The arrow-key nudge of a top-level selection: the agent's ``move_objects``.

        One body for both (#826 group B): the plants a moved bed holds ride along, one
        common offset is clamped to the canvas, and a constrained object's partners follow
        in the same undo step (``plan_constrained``). The GUI's own keywords: a selected
        journal pin moves too, and a selected item without an object id (a background
        image) rides along by the same offset. A move the canvas edge cancels stays
        silent, as it always was; any other refusal is said in the status bar.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.resolve import item_uuid
        from open_garden_planner.ui.operations.selection import move_objects

        addressed = [item for item in selected if item_uuid(item) is not None]
        riders = [item for item in selected if item_uuid(item) is None]
        try:
            move_objects(
                self.operation_context,
                item_ids=[str(item_uuid(item)) for item in addressed],
                dx=dx,
                dy=dy,
                allow_journal_pins=True,
                riders=riders,
            )
        except OperationRefused as refused:
            if refused.code in ("at_edge", "no_offset"):
                return
            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))

    @staticmethod
    def nudge_refusal_messages() -> dict[str, str]:
        """The status text for each code ``move_objects`` can raise at the nudge
        (``selection.MOVE_OBJECTS_CODES``; ``test_gui_refusal_messages``)."""
        from open_garden_planner.core.tools.refusal_messages import common_messages

        gone = QCoreApplication.translate("CanvasView", "An object of the selection is no longer in the plan")
        unkept = QCoreApplication.translate("CanvasView", "The move would break a constraint that cannot be kept; nothing was moved")
        return {
            **common_messages(),
            "not_a_list": gone,
            "empty_list": gone,
            "repeated_id": gone,
            "duplicate_uuid": QCoreApplication.translate("CanvasView", "Two objects of the plan share one id; nothing was moved"),
            "bad_offset": QCoreApplication.translate("CanvasView", "The step is not a number; nothing was moved"),
            "no_offset": QCoreApplication.translate("CanvasView", "The step is zero; nothing was moved"),
            "at_edge": QCoreApplication.translate("CanvasView", "The selection is already at the edge of the plan"),
            "fixed": QCoreApplication.translate("CanvasView", "An object of the selection is locked in place; nothing was moved"),
            "carries_locked": QCoreApplication.translate(
                "CanvasView",
                "The bed or container holds a plant on a locked layer; unlock the layer first. Nothing was moved",
            ),
            "constrained_group_member": QCoreApplication.translate(
                "CanvasView",
                "A constraint reaches into a group; remove it or ungroup first. Nothing was moved",
            ),
            "constraint_unverifiable": QCoreApplication.translate(
                "CanvasView",
                "A constraint holds an object that cannot follow the move; nothing was moved",
            ),
            "constraints_unsatisfiable": unkept,
            "constraint_broken": unkept,
        }

    def _finalize_drag_move(self) -> None:
        """Create undo command for mouse drag movement if items moved.

        Captures both directly dragged items and constraint-propagated items
        in a single compound undo command with per-item deltas.
        """
        if not self._drag_start_positions:
            self._constraint_propagated_starts.clear()
            self._drag_vertex_starts.clear()
            self._constraint_propagated_rotation_starts.clear()
            self._drag_rotation_starts.clear()
            self._child_drag_angle_origins.clear()
            self._drag_rotation_carried_parents.clear()
            return

        # If a resize or rotate command was just pushed to the undo stack, the
        # position/angle change is already captured by that command. Creating a
        # separate MoveItemsCommand would duplicate the delta and cause undo to
        # only revert the position without restoring the size/angle. The check
        # looks through a CompoundCommand: a bed edit that also re-linked plants
        # is one compound whose first step is still the resize/rotate (#443).
        from open_garden_planner.core.commands import (
            ResizeItemCommand,
            RotateItemCommand,
            command_is,
        )

        if (
            self._command_manager.can_undo
            and self._command_manager.undo_depth > self._drag_start_undo_depth
        ):
            last_cmd = self._command_manager._undo_stack[-1]
            if command_is(last_cmd, (ResizeItemCommand, RotateItemCommand)):
                self._drag_start_positions.clear()
                self._constraint_propagated_starts.clear()
                self._drag_vertex_starts.clear()
                self._constraint_propagated_rotation_starts.clear()
                self._drag_rotation_starts.clear()
                self._child_drag_angle_origins.clear()
                self._drag_rotation_carried_parents.clear()
                self._drag_carried_points.clear()
                self._drag_carried_points_built = False
                self._thaw_fixed_drag_items()
                return

        # Collect per-item deltas for both dragged and propagated items
        item_deltas: list[tuple[QGraphicsItem, QPointF]] = []

        for item, start_pos in self._drag_start_positions.items():
            current_pos = item.pos()
            delta = current_pos - start_pos
            if delta.x() != 0 or delta.y() != 0:
                _log.debug(
                    "Item drag delta: start=%s current=%s delta=%s zoom=%.2f",
                    start_pos,
                    current_pos,
                    delta,
                    self._zoom_factor,
                )
                item_deltas.append((item, delta))

        for item, start_pos in self._constraint_propagated_starts.items():
            current_pos = item.pos()
            delta = current_pos - start_pos
            if delta.x() != 0 or delta.y() != 0:
                item_deltas.append((item, delta))

        rotations = self._drag_rotation_changes()
        rotation_children = self._rotation_child_moves()
        has_rotations = bool(rotations or rotation_children)

        # A lone object drag commits through the agent's move_object (#1256): the
        # live preview stays, the object goes back to where the gesture started, and
        # the operation makes the one MoveItemsCommand (links, children and the
        # canvas clamp included). A lone background image keeps its own operation
        # (#1170); a drag that carries other items builds its command through the
        # shared move body and operations helpers and rides the selection's one step
        # (#1188, split below).
        if (
            len(item_deltas) == 1
            and len(self._drag_start_positions) == 1
            and not self._constraint_propagated_starts
            and not rotations
            and not rotation_children
        ):
            from open_garden_planner.ui.canvas.items import BackgroundImageItem

            dragged, delta = item_deltas[0]
            if isinstance(dragged, BackgroundImageItem):
                self._set_position_exact(dragged, self._drag_start_positions[dragged])
                self._commit_background_image_drag(dragged, delta)
                self._clear_drag_tracking()
                return
            if getattr(dragged, "item_id", None) is not None:
                from open_garden_planner.core.operations import OperationRefused
                from open_garden_planner.core.tools.refusal_messages import message_for
                from open_garden_planner.ui.operations.objects import move_object

                self._set_position_exact(dragged, self._drag_start_positions[dragged])
                for child, origin in self._child_drag_origins.items():
                    self._set_position_exact(child, origin)
                try:
                    move_object(
                        self.operation_context,
                        item_id=str(dragged.item_id),
                        dx=delta.x(),
                        dy=delta.y(),
                    )
                except OperationRefused as refused:
                    if refused.code not in ("at_edge", "no_offset"):
                        self.set_status_message(
                            message_for(self.nudge_refusal_messages(), refused)
                        )
                except ValueError:
                    pass
                self._clear_drag_tracking()
                return

        # A MIXED selection (an image with objects, #1188): the image leaves the generic
        # builder and its move is the operation's own command, built by the same helper,
        # so it rides in the selection's ONE undo step and saves the tool's position.
        image_commands, item_deltas = self._split_background_image_moves(item_deltas)
        if image_commands and not item_deltas and not rotations and not rotation_children:
            # No object moved (a pinned one): the accepted images still commit as ONE step.
            from open_garden_planner.ui.operations.objects import execute_combined

            count = len(image_commands)
            execute_combined(
                self.operation_context,
                image_commands,
                description=(
                    QCoreApplication.translate("Commands", "Move {count} items").format(
                        count=count
                    )
                    if count > 1
                    else None
                ),
                english_description=f"Move {count} items" if count > 1 else None,
            )
            self._clear_drag_tracking()
            return

        # Propagate parent (bed/container/trellis) movement to child plants: the
        # same contained plants the nudge and the agent's moves take (#813).
        from open_garden_planner.core.commands import (
            bed_child_move_delta,
            net_scene_deltas,
        )

        moved_items = {item for item, _delta in item_deltas}
        net_scene = net_scene_deltas(item_deltas, frame="local")
        child_start_positions: dict[QGraphicsItem, QPointF] = {}
        for item, _delta in list(item_deltas):
            for parent in iter_plant_parents([item]):
                for child in contained_plants(
                    self._canvas_scene, parent, moved=moved_items, skip_constrained=True
                ):
                    # Skip if child is already being dragged independently
                    if child in self._drag_start_positions:
                        continue
                    if child in self._constraint_propagated_starts:
                        continue
                    if child in child_start_positions:
                        continue
                    # Use the original position tracked during drag, not
                    # child.pos() which already includes the visual offset.
                    child_start_pos = self._child_drag_origins.get(child, child.pos())
                    child_start_positions[child] = child_start_pos
                    item_deltas.append((child, bed_child_move_delta(parent, child, net_scene)))
                    moved_items.add(child)

        # Bound reference points moved with a parent are reset here and moved
        # again by the command's own expansion, so the whole gesture is one
        # undo step (#666, ADR-080).
        from open_garden_planner.core.reference_points import carried_by_moved

        # A moved group carries the points bound to its descendants too; the
        # live propagation moved them, so the reset must know them or the
        # command's second delta doubles the move (#666 review).
        for point, _carrier in carried_by_moved(
            self._canvas_scene, [item for item, _delta in item_deltas]
        ):
            if point in self._drag_start_positions or point in child_start_positions:
                continue
            child_start_positions[point] = self._child_drag_origins.get(point, point.pos())

        if item_deltas or has_rotations:
            # Ask the LINK question where the drag left everything - the FINAL
            # positions: a bed dragged in the same gesture is at its new place, and
            # a plant that went with it keeps its bed (the old path's answer). Only
            # then reset for the move command, which re-applies the deltas.
            links = self._plant_bed_link_commands()

            # Reset angles and positions to the gesture start. A bound point goes
            # back EXACTLY: the parent is still at its dragged place here, so a
            # projected setPos would snap the point onto the wrong contour before
            # the command re-applies the parent's delta (#666 review).
            from open_garden_planner.core.commands import (
                _apply_item_angle,
                _item_angle,
            )

            angle_starts: dict[QGraphicsItem, float] = {}
            angle_starts.update(self._drag_rotation_starts)
            angle_starts.update(self._constraint_propagated_rotation_starts)
            angle_starts.update(self._child_drag_angle_origins)
            for item, start_angle in angle_starts.items():
                if item.scene() is not None and abs(
                    _item_angle(item) - start_angle
                ) > 1e-12:
                    _apply_item_angle(item, start_angle)
            for item, start_pos in self._drag_start_positions.items():
                self._set_position_exact(item, start_pos)
            for item, start_pos in self._constraint_propagated_starts.items():
                self._set_position_exact(item, start_pos)
            for item, start_pos in child_start_positions.items():
                self._set_position_exact(item, start_pos)
            for child, old_pos, _new_pos, _old_a, _new_a in rotation_children:
                if (
                    child not in self._drag_start_positions
                    and child not in child_start_positions
                ):
                    self._set_position_exact(child, old_pos)

            if item_deltas:
                # Use AlignItemsCommand for per-item deltas (supports undo)
                has_propagated = len(self._constraint_propagated_starts) > 0
                has_children = len(child_start_positions) > 0
                desc = (
                    QCoreApplication.translate("Commands", "Move items (constrained)")
                    if has_propagated or has_rotations
                    else QCoreApplication.translate("Commands", "Move item")
                )
                # A single item with a uniform delta is a MoveItemsCommand, anything
                # else an AlignItemsCommand of per-item deltas; a plant dragged into
                # (or out of) a bed is linked in the SAME step: two stack entries made
                # the first Ctrl+Z undo only the link (#627). The builder is the
                # agent's too.
                command = move_command(
                    item_deltas,
                    delta_frame="local",
                    uniform=(
                        len(item_deltas) == 1
                        and not has_propagated
                        and not has_children
                        and not has_rotations
                    ),
                    description=desc,
                    english_description=(
                        "Move items (constrained)"
                        if has_propagated or has_rotations
                        else "Move item"
                    ),
                    links=[*links, *image_commands],
                    vertex_moves=self._rotation_partner_vertex_moves(),
                    rotations=rotations,
                    rotation_children=rotation_children,
                )
                self._command_manager.execute(command)
            else:
                # A solver-rotated item can stay at its start position; its angle
                # still needs its own undo step (#1317).
                from open_garden_planner.core.commands import (
                    CompoundCommand,
                    MultiRotationCommand,
                    MultiVertexMoveCommand,
                )

                parts: list[Any] = []
                if rotations or rotation_children:
                    parts.append(
                        MultiRotationCommand(rotations, children=rotation_children)
                    )
                vertex_moves = self._rotation_partner_vertex_moves()
                if vertex_moves:
                    parts.append(MultiVertexMoveCommand(vertex_moves))
                parts.extend(links)
                parts.extend(image_commands)
                if parts:
                    if len(parts) == 1:
                        self._command_manager.execute(parts[0])
                    else:
                        desc = QCoreApplication.translate(
                            "Commands", "Move items (constrained)"
                        )
                        self._command_manager.execute(
                            CompoundCommand(
                                parts,
                                desc,
                                english_description="Move items (constrained)",
                            )
                        )
        elif self._drag_vertex_starts:
            # Returning to the origin creates no command. Discard any remaining
            # solver preview so the gesture cannot leave an unrecorded edit.
            self._revert_drag_to_starts()
        # A click (not a drag) used to re-evaluate the selection's links here.
        # Since #443 every command that moves/reshapes an item reconciles its own
        # links, so doing it on a bare click would overrule an explicit Link
        # action the user made on purpose (ADR-037 addendum decision 5).
        self._clear_drag_tracking()

    def _split_background_image_moves(
        self, item_deltas: list[tuple[QGraphicsItem, QPointF]]
    ) -> tuple[list[Command], list[tuple[QGraphicsItem, QPointF]]]:
        """Validate background image deltas and split mixed-selection moves (#1188).

        Any image locked or removed mid-gesture is put back at its drag start with the
        operation's refusal text and dropped from the deltas, whether the selection is
        image-only or mixed. For a mixed selection, kept images become
        ``MoveItemsCommand``s built by ``background_image_move_command``; for an
        image-only selection, the kept image deltas return to the generic builder.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.canvas.items import BackgroundImageItem
        from open_garden_planner.ui.operations.plan_setup import (
            background_image_move_command,
            refusal_messages,
        )

        images = [(i, d) for i, d in item_deltas if isinstance(i, BackgroundImageItem)]
        rest = [(i, d) for i, d in item_deltas if not isinstance(i, BackgroundImageItem)]
        if not images:
            return [], item_deltas
        messages = refusal_messages()
        kept_images: list[tuple[BackgroundImageItem, QPointF]] = []
        for image, delta in images:
            if image.scene() is not self._canvas_scene:
                self._set_position_exact(image, self._drag_start_positions[image])
                self.set_status_message(messages["unknown_image"])
                continue
            if image.locked:
                self._set_position_exact(image, self._drag_start_positions[image])
                self.set_status_message(messages["locked"])
                continue
            kept_images.append((image, delta))
        # Mixed is decided by who was in the gesture at press, not by who moved: an
        # object a FIXED constraint pins has no delta but is still in the selection.
        tracked = [*self._drag_start_positions, *self._constraint_propagated_starts]
        selection_is_mixed = any(not isinstance(i, BackgroundImageItem) for i in tracked)
        if not (rest or selection_is_mixed):
            return [], [(i, d) for i, d in kept_images]
        commands: list[Command] = []
        for image, delta in kept_images:
            self._set_position_exact(image, self._drag_start_positions[image])
            try:
                _item, command = background_image_move_command(
                    self.operation_context,
                    image_id=str(image.image_id),
                    dx=delta.x(),
                    dy=delta.y(),
                )
            except OperationRefused as refused:
                self.set_status_message(message_for(messages, refused))
                continue
            commands.append(command)
        return commands, rest

    def _revert_drag_to_starts(self) -> None:
        """Put every item a refused drag moved back where the gesture started (#1174)."""
        from open_garden_planner.core.commands import _apply_item_angle, _item_angle

        angle_starts: dict[QGraphicsItem, float] = {}
        angle_starts.update(self._drag_rotation_starts)
        angle_starts.update(self._constraint_propagated_rotation_starts)
        angle_starts.update(self._child_drag_angle_origins)
        for item, start_angle in angle_starts.items():
            if item.scene() is not None and abs(_item_angle(item) - start_angle) > 1e-12:
                _apply_item_angle(item, start_angle)
        starts: dict[QGraphicsItem, QPointF] = {}
        starts.update(self._drag_start_positions)
        starts.update(self._constraint_propagated_starts)
        starts.update(self._child_drag_origins)
        for item, position in starts.items():
            self._set_position_exact(item, position)
        for item, index, before in self._drag_vertex_starts.values():
            if hasattr(item, "_move_vertex_to"):
                item._move_vertex_to(index, before)

    def _clear_drag_tracking(self) -> None:
        """Forget the drag's start positions after its one command (or a refusal)."""
        self._drag_start_positions.clear()
        self._constraint_propagated_starts.clear()
        self._drag_vertex_starts.clear()
        self._drag_rotation_starts.clear()
        self._constraint_propagated_rotation_starts.clear()
        self._child_drag_angle_origins.clear()
        self._drag_rotation_carried_parents.clear()
        self._drag_carried_points.clear()
        self._drag_carried_points_built = False
        self._drag_locked_refusal = False
        if hasattr(self, "_child_drag_origins"):
            self._child_drag_origins.clear()

    def _commit_background_image_drag(self, item: QGraphicsItem, delta: QPointF) -> None:
        """Commit a lone background image drag through ``move_background_image`` (#1170).

        The live preview is kept; the caller has already put the image back where the
        gesture started, so the operation's one ``MoveItemsCommand`` makes exactly the
        undo step the generic drag would have made. A refusal (the image was locked or
        removed while the drag was in flight) leaves it at its start and says why.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.canvas.items import BackgroundImageItem
        from open_garden_planner.ui.operations.plan_setup import (
            move_background_image,
            refusal_messages,
        )

        if not isinstance(item, BackgroundImageItem):  # defensive: the caller checks
            return
        try:
            move_background_image(
                self.operation_context,
                image_id=str(item.image_id),
                dx=delta.x(),
                dy=delta.y(),
            )
        except OperationRefused as refused:
            self.set_status_message(message_for(refusal_messages(), refused))

    @staticmethod
    def _set_position_exact(item: QGraphicsItem, position: QPointF) -> None:
        """Restore a drag start position without a bound point's projection."""
        exact = getattr(item, "set_pos_exact", None)
        if callable(exact):
            exact(position)
        else:
            item.setPos(position)

    def _propagate_bed_children_during_drag(self) -> None:
        """Move child plants and bound reference points with their parent."""
        if not self._drag_start_positions:
            return

        from open_garden_planner.core.commands import (
            bed_child_move_delta,
            bound_owner_net,
            net_scene_deltas,
            to_parent_frame,
        )
        from open_garden_planner.core.reference_points import carried_by_moved, carried_delta

        applied = {
            item: item.pos() - start_pos
            for item, start_pos in self._drag_start_positions.items()
        }
        net_scene = net_scene_deltas(list(applied.items()), frame="local")
        moved_items = set(self._drag_start_positions)
        if not self._drag_carried_points_built:
            self._drag_carried_points = dict(
                carried_by_moved(self._canvas_scene, list(self._drag_start_positions))
            )
            self._drag_carried_points_built = True
        for item, _start_pos in self._drag_start_positions.items():
            for parent in iter_plant_parents([item]):
                # The same contained plants the drop, the nudge and the agent's
                # moves take (#813).
                for child in contained_plants(
                    self._canvas_scene, parent, moved=moved_items, skip_constrained=True
                ):
                    if child in self._drag_start_positions:
                        continue
                    # Track the child's original position only once. On the first sighting
                    # it has NOT moved yet, so its position IS that origin - subtracting
                    # the parent's cumulative delta made the child lag the bed by the
                    # first frame's movement and put it back short on undo (#627 review).
                    if child not in self._child_drag_origins:
                        self._child_drag_origins[child] = child.pos()
                    child_delta = bed_child_move_delta(parent, child, net_scene)
                    child.setPos(self._child_drag_origins[child] + child_delta)
        for point, carrier in self._drag_carried_points.items():
            start_pos = self._drag_start_positions.get(carrier)
            if start_pos is None or point in self._drag_start_positions:
                continue
            if point not in self._child_drag_origins:
                self._child_drag_origins[point] = point.pos()
            exact = getattr(point, "set_pos_exact", None)
            net = bound_owner_net(self._canvas_scene, point, carrier, net_scene)
            if net is None:
                point_delta = carried_delta(
                    point, carrier, carrier.pos() - start_pos
                )
            else:
                point_delta = to_parent_frame(point, net)
            target = self._child_drag_origins[point] + point_delta
            if callable(exact):
                exact(target)
            else:
                point.setPos(target)

    def _update_plant_bed_relationships(self) -> None:
        """Re-evaluate parent-child links for all selected plants at their CURRENT
        positions — an EXPLICIT re-evaluation helper (used by tests).

        Production edit paths now reconcile membership inside their own command
        (issue #443), so a bare click no longer calls this: doing so would
        overrule an explicit Link action the user made on purpose.
        """
        for command in self._plant_bed_link_commands():
            self._command_manager.execute(command)

    def _plant_bed_link_commands(self) -> list[Command]:
        """The parent links the selection's positions ask for, as commands - NOT run.

        Asked where the items ARE: a finished drag calls it before resetting them
        for its move command, so the answer is the one the drag produced - a bed
        dragged in the same gesture is at its new place, and the link commands ride
        together with the move in ONE undoable step (``CompoundCommand``). The
        decision per plant is ``bed_link_command``, the agent's moves' too (#813).
        """
        commands: list[Command] = []
        context = self._canvas_scene.plant_link_context()  # one scene walk per release
        for item in self.scene().selectedItems():
            command = bed_link_command(self._canvas_scene, item, context=context)
            if command is not None:
                commands.append(command)
        return commands

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the background."""
        super().drawBackground(painter, rect)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the foreground including canvas border, grid overlay, and snap guides."""
        # Soil-health overlay (US-12.10b) — painted before grid/guides so the
        # grid and guide lines stay legible above the tint. Drawn at view
        # level so scene.render() (PNG/SVG/PDF/print) excludes it.
        if self._soil_overlay_visible and self._soil_service is not None:
            self._draw_soil_overlay(painter)

        # Draw canvas border
        self._draw_canvas_border(painter)

        # The grid lies on the ground: inside the plan, over the ground
        # surfaces, under every object that stands on them (#793).
        if self._grid_visible:
            self._draw_grid(painter, rect)

        # The scene's own foreground: the object labels, above the grid.
        super().drawForeground(painter, rect)
        # The active tool's view-only draft (ADR-082), above the labels.
        # The view owns the painter state, so a tool cannot leak a transform
        # or pen into the guides painted after it.
        active_tool = self._tool_manager.active_tool
        if active_tool is not None:
            painter.save()
            try:
                active_tool.paint_foreground(painter)
            finally:
                painter.restore()

        # Draw snap alignment guides
        if self._snap_guides:
            self._draw_snap_guides(painter, rect)

        # Draw the live point-snap glyph (Package A US-A3).
        if self._current_snap is not None:
            self._draw_point_snap_glyph(painter)

        # Draw persistent guide lines
        if self._guides_visible and self._live_guides():
            self._draw_guide_lines(painter, rect)

    def _draw_canvas_border(self, painter: QPainter) -> None:
        """Draw a border around the canvas area."""
        # Get the displayed canvas rect (preview size while the size dialog is open)
        canvas_rect = self._canvas_scene.display_canvas_rect()

        # Set up pen for border
        border_pen = QPen(self._canvas_border_color)
        border_pen.setWidth(2)
        border_pen.setCosmetic(True)  # Constant width regardless of zoom
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Draw rectangle around canvas
        painter.drawRect(canvas_rect)

    def _draw_soil_overlay(self, painter: QPainter) -> None:
        """Tint each bed by the current soil-health parameter (US-12.10b).

        Beds with no effective soil test get a hatched grey fill so the
        absence of data reads visually distinct from POOR.
        """
        service = self._soil_service
        if service is None:
            return

        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)

        param = self._soil_overlay_param
        for item in self._canvas_scene.items():
            if not is_bed_type(getattr(item, "object_type", None)):
                continue
            target_id = str(getattr(item, "item_id", ""))
            if not target_id:
                continue
            record = service.get_effective_record(target_id)
            level = service.health_level(record, param)
            scene_path = item.mapToScene(item.shape())
            if level is HealthLevel.UNKNOWN:
                painter.setBrush(QBrush(QColor(*service.unknown_rgba()),
                                        Qt.BrushStyle.DiagCrossPattern))
            else:
                rgba = service.overlay_rgba(level)
                if rgba is None:
                    continue
                painter.setBrush(QBrush(QColor(*rgba)))
            painter.drawPath(scene_path)

        painter.restore()

    def _draw_grid(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the grid: inside the plan and under the objects.

        The grid is painted after the items (a view-level pass, so no export
        carries it), yet it must read as lying UNDER the objects: a line
        across a tree's crown or a table looks like a scratch on the picture
        (#793). Painting it before the items instead would hide it under every
        lawn, terrace and bed, which is where it is needed. So the lines are
        drawn into a layer in device pixels (``core.sprite_raster.paint_layer``)
        and every object that stands on the ground is cut out of that layer
        before it is laid down. A ground surface (``canvas_scene.on_ground``:
        lawn, path, terrace, in-ground bed) is no object here; the grid lies on
        it as the sun study's shadows do.

        What stands on the plan is the scene's to know and is not asked of the
        objects here (``CanvasScene.standing_covers``, kept until the plan
        changes). Until the review of #793 this method united one region per
        object on every paint — 70 ms of a 120 ms repaint on a plan of 853
        objects.

        And the finished layer is the view's to keep (``KeptLayer``): the
        lines with the objects cut out are the same picture until the scene,
        the zoom or the grid itself changes, so a repaint lays the kept layer
        down and a pan lays it down moved — neither draws a line or fills an
        outline. Until the second review every paint made the layer afresh,
        which cost 25 ms of a 55 ms repaint in a 3824 x 1984 viewport and,
        with one outline of 16,000 zigzag vertices on the plan, 2.7 s
        (an outline above the paint bound of #472 is no longer filled at all:
        ``PolygonItem.grid_cover_path``). A picture of the viewport that is
        not the viewport (``render()`` into an image) is painted through the
        same ``draw``, for itself.
        """
        scene = self._canvas_scene
        plan = scene.display_canvas_rect()
        exposed = plan.intersected(rect)
        if exposed.isEmpty():
            return
        hints = painter.renderHints()
        erase = QColor(0, 0, 0)

        def draw(layer: QPainter, part: QRectF) -> None:
            part = plan.intersected(part)
            # The lines as the viewport's own painter would draw them. With a
            # clip: Qt's raster engine draws a cosmetic line without one ten
            # times slower (measured: 196 lines, 28 ms against 2.5 ms).
            layer.setRenderHints(hints)
            layer.setClipRect(part, Qt.ClipOperation.IntersectClip)
            self._draw_grid_lines(layer, part)
            # ... and the objects out of them, each with its own fill rule, on
            # whole pixels: the cut is the edge of a body, not a soft edge.
            layer.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            layer.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            for bounds, cover in scene.standing_covers():
                if bounds.intersects(part):
                    layer.fillPath(cover, erase)
                    self.grid_cover_fills += 1
                    self.grid_cover_elements += cover.elementCount()

        if painter.device() is not self.viewport():
            paint_layer(painter, exposed, draw)
            return
        # What the layer is made from, besides the zoom (the layer knows the
        # painter's transform itself).
        key = (
            scene.paint_revision,
            self._grid_size,
            self._grid_color.rgba(),
            self._grid_major_color.rgba(),
            (plan.x(), plan.y(), plan.width(), plan.height()),
        )
        self._grid_layer.paint(painter, plan, exposed, key, draw)

    def _draw_grid_lines(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the grid lines across ``rect`` (scene coordinates)."""
        # Determine grid line spacing based on zoom
        grid_size = self._grid_size

        # Make grid adaptive - show coarser grid when zoomed out
        while grid_size * self._zoom_factor < 10:  # Less than 10 pixels
            grid_size *= 2
        while grid_size * self._zoom_factor > 100:  # More than 100 pixels
            grid_size /= 2

        # Set up pen for grid lines
        pen = QPen(self._grid_color)
        pen.setWidth(0)  # Cosmetic pen (1 pixel regardless of transform)
        painter.setPen(pen)

        # Calculate grid bounds
        left = int(rect.left() / grid_size) * grid_size
        top = int(rect.top() / grid_size) * grid_size
        right = rect.right()
        bottom = rect.bottom()

        # Draw vertical lines
        x = left
        while x <= right:
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += grid_size

        # Draw horizontal lines
        y = top
        while y <= bottom:
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += grid_size

        # Draw major grid lines (every 5th line) slightly darker
        major_pen = QPen(self._grid_major_color)
        major_pen.setWidth(0)
        painter.setPen(major_pen)

        major_grid = grid_size * 5

        x = int(rect.left() / major_grid) * major_grid
        while x <= right:
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += major_grid

        y = int(rect.top() / major_grid) * major_grid
        while y <= bottom:
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += major_grid

    def _draw_snap_guides(self, painter: QPainter, rect: QRectF) -> None:
        """Draw snap alignment guide lines.

        Args:
            painter: QPainter in scene coordinates.
            rect: Current visible rect.
        """
        pen = QPen(self._snap_guide_color)
        pen.setWidth(0)  # Cosmetic (1px regardless of zoom)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for guide in self._snap_guides:
            # Clip guide to visible rect
            if guide.is_horizontal:
                painter.drawLine(
                    QPointF(rect.left(), guide.start.y()),
                    QPointF(rect.right(), guide.start.y()),
                )
            else:
                painter.drawLine(
                    QPointF(guide.start.x(), rect.top()),
                    QPointF(guide.start.x(), rect.bottom()),
                )

    def _draw_point_snap_glyph(self, painter: QPainter) -> None:
        """Render the Package A point-snap glyph at the current candidate.

        Each snap kind uses a distinct mark so users can tell which mode
        produced the snap without reading the menu.  The glyph size is
        scaled by 1/zoom so it stays at a constant on-screen size.
        """
        candidate = self._current_snap
        if candidate is None:
            return
        size = 8.0 / max(self._zoom_factor, 0.01)
        pen = QPen(QColor(0, 180, 0, 220))
        pen.setWidth(0)
        pen.setCosmetic(True)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(QColor(0, 180, 0, 90))
        cx = candidate.point.x()
        cy = candidate.point.y()
        kind = candidate.kind
        if kind == SnapCandidateKind.ENDPOINT:
            painter.drawRect(QRectF(cx - size / 2, cy - size / 2, size, size))
        elif kind == SnapCandidateKind.CENTER:
            painter.drawEllipse(QPointF(cx, cy), size / 2, size / 2)
        elif kind == SnapCandidateKind.MIDPOINT:
            from PyQt6.QtGui import QPolygonF

            tri = QPolygonF(
                [
                    QPointF(cx, cy - size / 2),
                    QPointF(cx + size / 2, cy + size / 2),
                    QPointF(cx - size / 2, cy + size / 2),
                ]
            )
            painter.drawPolygon(tri)
        elif kind == SnapCandidateKind.INTERSECTION:
            painter.drawLine(
                QPointF(cx - size / 2, cy - size / 2),
                QPointF(cx + size / 2, cy + size / 2),
            )
            painter.drawLine(
                QPointF(cx - size / 2, cy + size / 2),
                QPointF(cx + size / 2, cy - size / 2),
            )
        elif kind == SnapCandidateKind.NEAREST:
            # Hourglass — two triangles meeting at the snap point.
            from PyQt6.QtGui import QPolygonF

            top = QPolygonF(
                [
                    QPointF(cx - size / 2, cy - size / 2),
                    QPointF(cx + size / 2, cy - size / 2),
                    QPointF(cx, cy),
                ]
            )
            bot = QPolygonF(
                [
                    QPointF(cx - size / 2, cy + size / 2),
                    QPointF(cx + size / 2, cy + size / 2),
                    QPointF(cx, cy),
                ]
            )
            painter.drawPolygon(top)
            painter.drawPolygon(bot)
        elif kind == SnapCandidateKind.PERPENDICULAR:
            # ⊥ symbol — short horizontal base + vertical stem upward.
            painter.drawLine(
                QPointF(cx - size / 2, cy + size / 3),
                QPointF(cx + size / 2, cy + size / 3),
            )
            painter.drawLine(
                QPointF(cx, cy + size / 3),
                QPointF(cx, cy - size / 2),
            )
        elif kind == SnapCandidateKind.TANGENT:
            # Small circle with a horizontal tangent line above it.
            painter.drawEllipse(QPointF(cx, cy + size / 4), size / 3, size / 3)
            painter.drawLine(
                QPointF(cx - size / 2, cy - size / 2),
                QPointF(cx + size / 2, cy - size / 2),
            )
        else:  # EDGE
            painter.drawEllipse(QPointF(cx, cy), size / 3, size / 3)
        painter.restore()

    def _draw_guide_lines(self, painter: QPainter, rect: QRectF) -> None:
        """Draw persistent guide lines in scene coordinates.

        Args:
            painter: QPainter in scene coordinates.
            rect: Current visible rect.
        """
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for guide in self._live_guides():
            is_hovered = guide is self._hovered_guide or guide is self._dragging_guide
            color = self._guide_highlight_color if is_hovered else self._guide_color
            pen = QPen(color)
            pen.setWidth(0)  # Cosmetic 1px
            pen.setStyle(Qt.PenStyle.SolidLine)
            painter.setPen(pen)

            if guide.is_horizontal:
                painter.drawLine(
                    QPointF(rect.left(), guide.position),
                    QPointF(rect.right(), guide.position),
                )
            else:
                painter.drawLine(
                    QPointF(guide.position, rect.top()),
                    QPointF(guide.position, rect.bottom()),
                )

    def _schedule_sprite_prefetch(self) -> None:
        """Start the idle drain of deferred sprite rasterisations (#845)."""
        if pending_sprite_count() <= 0:
            return
        timer = getattr(self, "_sprite_prefetch_timer", None)
        if timer is None:
            from PyQt6.QtCore import QTimer

            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._drain_sprite_prefetch)
            self._sprite_prefetch_timer = timer
        if not timer.isActive():
            timer.start(0)

    def _drain_sprite_prefetch(self) -> None:
        """Rasterise one small batch of deferred sprites; never force a repaint.

        The prefetched pictures are for the next zoom step. Repainting after
        each batch would put a full scene paint into a hover or a drag, which is
        the very cost the prefetch exists to remove; the next natural paint
        shows them.
        """
        remaining, _made = prefetch_sprites(12)
        timer = getattr(self, "_sprite_prefetch_timer", None)
        if remaining > 0 and timer is not None:
            timer.start(1)

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the view, then draw overlays in viewport coordinates."""
        # The sprites of one frame must fit their cache, and a frame is as
        # large as the viewport in DEVICE pixels. Stated here: a paint is the
        # one event that follows a resize, a move to another screen and a
        # change of the display's scaling alike (one comparison when unchanged).
        viewport = self.viewport()
        if viewport is not None:
            ratio = viewport.devicePixelRatioF()
            ensure_sprite_cache_room(viewport.width() * viewport.height() * ratio * ratio)
        # A zoom level crossed for the first time may defer its new sprite
        # bitmaps to the idle timer instead of rasterising them in this frame
        # (#845). Exports and image renders do not bracket their paints, so
        # they still get every picture synchronously.
        begin_sprite_prefetch()
        try:
            super().paintEvent(event)
        finally:
            end_sprite_prefetch()
        self._schedule_sprite_prefetch()

        painter = QPainter(self.viewport())
        painter.setClipping(False)

        if self._scale_bar_visible:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._draw_scale_bar(painter)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._draw_north_arrow(painter)

        self._draw_sun_legend(painter)

        if self._guides_visible:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            self._draw_rulers(painter)

        painter.end()

    # ------------------------------------------------------------------
    # The key of the hours-of-sun map (#794)
    # ------------------------------------------------------------------

    def set_sun_legend(self, key: SunLegendKey | None) -> None:
        """Show the key of the hours-of-sun map over the viewport; ``None``
        takes it away (no map is shown).

        Drawn over the viewport, not in the scene: it stays in sight at any
        zoom and pan, like the scale bar whose strip it shares. A picture of
        the plan gets its key from ``sun_legend.SunMapLegendItem``.
        """
        if key == self._sun_legend:
            return
        self._sun_legend = key
        viewport = self.viewport()
        if viewport is not None:
            viewport.update()

    def sun_legend(self) -> SunLegendKey | None:
        """The key that is shown, or ``None``."""
        return self._sun_legend

    def sun_legend_rect(self) -> QRect:
        """Where the key was last painted, in viewport pixels; empty while no
        key is shown or the viewport has no room for one."""
        return QRect(self._sun_legend_rect)

    def _scale_bar_rect(self) -> QRectF:
        """What the scale bar takes of the viewport: its line, ticks and label."""
        widget = self.viewport()
        if not self._scale_bar_visible or widget is None:
            return QRectF()
        viewport = widget.rect()
        margin = self._SCALE_BAR_MARGIN
        width = self._pick_scale_bar_distance() * self._zoom_factor
        return QRectF(
            viewport.width() - margin - width,
            viewport.height() - self.SCALE_BAR_RESERVED_PX,
            width,
            self.SCALE_BAR_RESERVED_PX - margin,
        ).adjusted(-4.0, 0.0, 4.0, 4.0)

    def _taken_viewport_rects(self) -> list[QRectF]:
        """What already lies over the viewport where the key could go: the
        scale bar and every overlay widget (the minimap)."""
        taken = [self._scale_bar_rect()]
        viewport = self.viewport()
        if viewport is None:
            return []
        # The scroll area's own parts are no overlays: the viewport, and the
        # containers of the two scroll bars, which keep a rectangle (and stay
        # "visible") while their bar is hidden.
        own: set[QObject | None] = {viewport, self.cornerWidget()}
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            if bar is not None:
                own.add(bar.parentWidget())
        for child in self.children():
            if isinstance(child, QWidget) and child not in own and child.isVisible():
                corner = viewport.mapFrom(self, child.geometry().topLeft())
                taken.append(QRectF(QRect(corner, child.size())))
        return [rect for rect in taken if not rect.isEmpty()]

    def _draw_sun_legend(self, painter: QPainter) -> None:
        """Draw the key in the bottom-left corner of the viewport.

        In the strip the scale bar stands in (``SCALE_BAR_RESERVED_PX``), which
        the overlay widgets already keep clear, so it covers nothing a fitted
        plan leaves a margin for. Where the full key does not fit beside the
        scale bar it is drawn without its title, then one strip higher; where
        even that would lie on the scale bar or the minimap it is left out
        rather than drawn over them.
        """
        self._sun_legend_rect = QRect()
        key = self._sun_legend
        widget = self.viewport()
        if widget is None:
            return
        if key is None:
            self._keep_labels_off_the_key(widget)
            return
        font = legend_font()
        viewport = widget.rect()
        margin = self._SCALE_BAR_MARGIN
        left = margin + (self.RULER_SIZE if self._guides_visible else 0)
        taken = self._taken_viewport_rects()
        gap = float(margin)
        for lift in (0, self.SCALE_BAR_RESERVED_PX):
            for with_title in (True, False):
                size = sun_legend_size(key, font, with_title=with_title)
                rect = QRectF(
                    left, viewport.height() - margin - size.height() - lift,
                    size.width(), size.height(),
                )
                if rect.right() > viewport.width() - margin or rect.top() < margin:
                    continue
                if any(rect.adjusted(-gap, -gap, gap, gap).intersects(other) for other in taken):
                    continue
                rect = QRectF(rect.toAlignedRect())      # on whole pixels: the key is a picture
                painter.drawPixmap(rect.topLeft(), sun_legend_picture(
                    key, font, QColor(self._scale_bar_fg), QColor(self._canvas_scene.CANVAS_COLOR),
                    with_title=with_title, pixel_ratio=widget.devicePixelRatioF(),
                ))
                self._sun_legend_rect = rect.toRect()
                self._keep_labels_off_the_key(widget)
                return
        self._keep_labels_off_the_key(widget)

    def _keep_labels_off_the_key(self, viewport: QWidget) -> None:
        """Tell the scene's label pass where the key lies (``plan_labels``): a
        label of the plan half under the key reads as one of its numbers. The
        labels were painted before the key in this very paint, so a key that
        moved or went away costs one more paint."""
        rects = [] if self._sun_legend_rect.isEmpty() else [QRectF(self._sun_legend_rect)]
        if self._canvas_scene.set_label_blockers(viewport, rects):
            viewport.update()

    # Ruler tick intervals (cm), used to pick a nice spacing based on zoom

    _RULER_MIN_TICK_PX = 50  # Minimum pixels between labelled ticks
    # The rulers are chrome around the plan, not part of it: their colours are
    # theme tokens read while painting (#791). Opaque: drawn translucent over
    # the bright plan, the dark theme's strip turned muddy and its labels fell
    # under 4.5:1.

    def _set_calibration_unit_hint(self) -> None:
        self._calibration_input.setPlaceholderText(
            self.tr("Distance in cm") if active_unit_system() == UnitSystem.METRIC
            else self.tr("Distance, e.g. 12' 6\""))

    def _on_unit_system_changed(self, system: UnitSystem) -> None:
        from open_garden_planner.core.tools.measure_tool import MeasureTool

        self.set_grid_size(grid_size_cm(system))
        self._set_calibration_unit_hint()
        tool = self._tool_manager.active_tool
        if isinstance(tool, MeasureTool):
            tool.refresh_unit_text()
        viewport = self.viewport()
        if viewport is not None:
            viewport.update()

    def _pick_ruler_interval(self) -> float:
        """Choose a tick interval in cm so ticks are at least _RULER_MIN_TICK_PX apart."""
        for interval in nice_distances(active_unit_system()):
            if interval * self._zoom_factor >= self._RULER_MIN_TICK_PX:
                return float(interval)
        return float(nice_distances(active_unit_system())[-1])

    def _draw_rulers(self, painter: QPainter) -> None:
        """Draw horizontal (top) and vertical (left) rulers in viewport coordinates.

        Args:
            painter: QPainter targeting the viewport (pixel coordinates).
        """
        import math

        rs = self.RULER_SIZE
        vp = self.viewport().rect()
        font = QFont()
        font.setPointSize(7)
        painter.setFont(font)

        interval = self._pick_ruler_interval()

        # ── Background strips ──────────────────────────────────────────────
        strip = theme_qcolor("surface")
        corner = theme_qcolor("surface_alt")
        painter.fillRect(rs, 0, vp.width() - rs, rs, strip)  # top
        painter.fillRect(0, rs, rs, vp.height() - rs, strip)  # left
        painter.fillRect(0, 0, rs, rs, corner)  # corner box

        # ── Border lines ───────────────────────────────────────────────────
        border_pen = QPen(theme_qcolor("border"))
        border_pen.setWidth(1)
        painter.setPen(border_pen)
        painter.drawLine(rs, rs - 1, vp.width(), rs - 1)  # bottom of top ruler
        painter.drawLine(rs - 1, rs, rs - 1, vp.height())  # right of left ruler

        # ── Horizontal ruler (X axis) ──────────────────────────────────────
        painter.setPen(QPen(theme_qcolor("text_secondary")))
        # Determine scene X range visible in the ruler strip
        left_x = self.mapToScene(rs, rs // 2).x()
        right_x = self.mapToScene(vp.width(), rs // 2).x()

        first_tick = math.floor(left_x / interval) * interval
        x = first_tick
        while x <= right_x:
            vp_x = int(self.mapFromScene(x, 0).x())
            if rs <= vp_x <= vp.width():
                painter.drawLine(vp_x, rs - 4, vp_x, rs - 1)  # tick mark
                lbl = self._ruler_label(x)
                # Center label horizontally on the tick (40px box centered at vp_x)
                painter.drawText(
                    vp_x - 20,
                    0,
                    40,
                    rs - 5,
                    int(Qt.AlignmentFlag.AlignHCenter),
                    lbl,
                )
            x += interval

        # ── Vertical ruler (Y axis) ────────────────────────────────────────
        # Scene Y at top of the viewport is the LARGER value (Y-axis is flipped)
        top_y = self.mapToScene(rs // 2, rs).y()
        bottom_y = self.mapToScene(rs // 2, vp.height()).y()
        # Ensure correct iteration order (bottom_y < top_y due to Y-flip)
        y_min, y_max = min(bottom_y, top_y), max(bottom_y, top_y)

        first_tick_y = math.floor(y_min / interval) * interval
        y = first_tick_y
        while y <= y_max:
            vp_y = int(self.mapFromScene(0, y).y())
            if rs <= vp_y <= vp.height():
                painter.drawLine(rs - 4, vp_y, rs - 1, vp_y)  # tick mark
                lbl = self._ruler_label(y)
                # Draw label rotated 90° for vertical ruler.
                # After rotate(-90) at (tx, ty), screen_y_center = ty - 20 for a
                # 40px-tall rotated box.  Set ty = vp_y + 20 so the text centers on
                # the tick.  tx = 1 keeps the 15px-wide box inside the 20px ruler.
                painter.save()
                painter.translate(1, vp_y + 20)
                painter.rotate(-90)
                painter.drawText(
                    0,
                    0,
                    40,
                    rs - 5,
                    int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                    lbl,
                )
                painter.restore()
            y += interval

        # ── Guide line markers on rulers ──────────────────────────────────
        guide_pen = QPen(self._guide_color)
        guide_pen.setWidth(2)
        painter.setPen(guide_pen)
        for guide in self._live_guides():
            if guide.is_horizontal:
                vp_y = int(self.mapFromScene(0, guide.position).y())
                if rs <= vp_y <= vp.height():
                    painter.drawLine(0, vp_y, rs - 1, vp_y)
            else:
                vp_x = int(self.mapFromScene(guide.position, 0).x())
                if rs <= vp_x <= vp.width():
                    painter.drawLine(vp_x, 0, vp_x, rs - 1)

    @staticmethod
    def _ruler_label(value: float) -> str:
        """Format a ruler tick label compactly (cm values), in the UI locale."""
        return length_text(value, style=LengthStyle.RULER)

    # Guide line interaction helpers

    def _guide_hit_test(self, vp_pos: QPointF, hit_px: int = 5) -> GuideLine | None:
        """Return the guide line under vp_pos (viewport coords), or None."""
        for guide in self._live_guides():
            if guide.is_horizontal:
                scene_pt = self.mapFromScene(0, guide.position)
                if abs(scene_pt.y() - vp_pos.y()) <= hit_px:
                    return guide
            else:
                scene_pt = self.mapFromScene(guide.position, 0)
                if abs(scene_pt.x() - vp_pos.x()) <= hit_px:
                    return guide
        return None

    def _live_guides(self) -> list[GuideLine]:
        """The guides to paint and hit-test: the gesture's draft while one is dragged,
        else the plan's own."""
        if self._guide_draft is not None and self._dragging_guide is not None:
            return self._guide_draft
        return self._canvas_scene.guide_lines

    def _begin_guide_gesture(self, guide: GuideLine, *, is_new: bool) -> None:
        """Start dragging ``guide``: work on a copy of the plan's guides (#833)."""
        draft = [GuideLine(g.is_horizontal, g.position) for g in self._canvas_scene.guide_lines]
        if not is_new:
            # ``guide`` is the plan's own object (a hit test); take its copy.
            index = next(
                i for i, g in enumerate(self._canvas_scene.guide_lines) if g is guide
            )
            guide = draft[index]
        self._guide_draft = draft
        self._dragging_guide = guide
        self._dragging_guide_is_new = is_new

    def _end_guide_gesture(self) -> None:
        """Finish a guide gesture: ONE ``set_guides`` operation, or nothing when no guide moved."""
        draft = self._guide_draft
        self._guide_draft = None
        self._dragging_guide = None
        self._dragging_guide_is_new = False
        if draft is not None:
            self._set_guides([(g.is_horizontal, g.position) for g in draft])

    def _set_guides(self, guides: list[tuple[bool, float]]) -> None:
        """Replace the plan's guides through the operation the agent's set_guides runs.

        Guides may lie off the canvas here (a ruler reaches past its edge), so the call is
        not bounded. Unchanged guides push no step.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.plan_setup import guide_view
        from open_garden_planner.ui.operations.plan_setup import set_guides

        try:
            set_guides(
                self.operation_context,
                guides=[guide_view(horizontal, position) for horizontal, position in guides],
                bounded=False,
            )
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logging.getLogger(__name__).warning("Guides not changed: %s", refused)

    def _edit_guide_position(self, guide: GuideLine) -> None:
        """Show input dialog to set guide position numerically."""
        axis = self.tr("Y") if guide.is_horizontal else self.tr("X")
        label = (self.tr("{axis} position (cm)") if active_unit_system() == UnitSystem.METRIC else self.tr("{axis} position")).format(axis=axis)
        from open_garden_planner.ui.widgets.unit_spin_box import get_length
        value, ok = get_length(
            self,
            self.tr("Guide position"),
            label,
            guide.position,
            -1_000_000.0,
            1_000_000.0,
        )
        if ok:
            # One undo step; the guide object is replaced by the operation.
            self._set_guides(
                [
                    (g.is_horizontal, value if g is guide else g.position)
                    for g in self._canvas_scene.guide_lines
                ]
            )
            self.scene().update()
            self.viewport().update()

    # Scale bar constants
    _SCALE_BAR_MARGIN = 12
    _SCALE_BAR_TICK_H = 5
    _SCALE_BAR_LINE_WIDTH = 2
    # Total vertical space reserved at viewport bottom for the scale bar
    # (margin + tick + gap + ~8pt text). Used by overlay widgets for clearance.
    SCALE_BAR_RESERVED_PX: int = 40

    @staticmethod
    def _format_distance(cm: float) -> str:
        """Format a distance in cm as a human-readable string.

        Args:
            cm: Distance in centimeters

        Returns:
            Formatted string (e.g., "50 cm", "2 m", "1.5 km")
        """
        return length_text(cm, style=LengthStyle.SCALE_BAR)

    def _pick_scale_bar_distance(self) -> float:
        """Pick the best round distance for the scale bar at current zoom.

        Returns:
            Distance in cm that produces a bar of reasonable pixel width.
        """
        target_px = 150.0
        best = nice_distances(active_unit_system())[0]
        best_diff = abs(best * self._zoom_factor - target_px)

        for d in nice_distances(active_unit_system()):
            px = d * self._zoom_factor
            diff = abs(px - target_px)
            if diff < best_diff:
                best = d
                best_diff = diff

        return float(best)

    def _draw_scale_bar(self, painter: QPainter) -> None:
        """Draw a Google Maps-style scale bar in the bottom-left corner.

        Minimal design: text label above a horizontal line with end ticks,
        drawn with a white outline for legibility over any background.

        Args:
            painter: QPainter targeting the viewport (pixel coordinates)
        """
        distance_cm = self._pick_scale_bar_distance()
        bar_width_px = distance_cm * self._zoom_factor
        label = self._format_distance(distance_cm)

        margin = self._SCALE_BAR_MARGIN
        tick_h = self._SCALE_BAR_TICK_H
        lw = self._SCALE_BAR_LINE_WIDTH

        # Text setup
        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        painter.setFont(font)
        # Position: bottom-right corner
        vp = self.viewport().rect()
        bar_x = vp.width() - margin - bar_width_px
        bar_y = vp.height() - margin
        text_x = bar_x
        text_y = bar_y - tick_h - 4  # gap between text baseline and tick top

        # Draw outline pass (thicker, behind the foreground)
        outline_pen = QPen(self._scale_bar_outline)
        outline_pen.setWidth(lw + 3)
        outline_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(outline_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Outline: horizontal line
        painter.drawLine(
            int(bar_x),
            int(bar_y),
            int(bar_x + bar_width_px),
            int(bar_y),
        )
        # Outline: left tick
        painter.drawLine(
            int(bar_x),
            int(bar_y),
            int(bar_x),
            int(bar_y - tick_h),
        )
        # Outline: right tick
        painter.drawLine(
            int(bar_x + bar_width_px),
            int(bar_y),
            int(bar_x + bar_width_px),
            int(bar_y - tick_h),
        )

        # Draw foreground pass
        fg_color = QColor(self._scale_bar_fg)
        fg_pen = QPen(fg_color)
        fg_pen.setWidth(lw)
        fg_pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(fg_pen)

        # Foreground: horizontal line
        painter.drawLine(
            int(bar_x),
            int(bar_y),
            int(bar_x + bar_width_px),
            int(bar_y),
        )
        # Foreground: left tick
        painter.drawLine(
            int(bar_x),
            int(bar_y),
            int(bar_x),
            int(bar_y - tick_h),
        )
        # Foreground: right tick
        painter.drawLine(
            int(bar_x + bar_width_px),
            int(bar_y),
            int(bar_x + bar_width_px),
            int(bar_y - tick_h),
        )

        # Text: the glyphs over a stroked halo, so the label reads on soil,
        # lawn, a roof and the grey around the plan alike. Before #793 the
        # "outline" was drawText with a 3 px pen, which outlines nothing: the
        # label measured 1.25:1 on soil.
        from open_garden_planner.ui.canvas.items.halo_text import paint_halo_text

        paint_halo_text(painter, QPointF(int(text_x), int(text_y)), label, font, fg_color)

    def _draw_north_arrow(self, painter: QPainter) -> None:
        """A small compass arrow at the top-right: where true north lies (#663).

        A viewport overlay, like the scale bar: it stays in sight at any zoom and
        pan and is never part of an export (the PDF report draws its own arrow
        with the same angle).
        """
        from open_garden_planner.core.plan_north import north_direction

        viewport = self.viewport()
        if viewport is None:
            return
        size = 26.0
        margin = 14.0
        top = margin + (float(self.RULER_SIZE) if self._guides_visible else 0.0)
        centre = QPointF(viewport.width() - margin - size / 2.0, top + size / 2.0)
        outline = QColor(self._scale_bar_outline)
        fg = QColor(self._scale_bar_fg)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(outline, 4.0))
        painter.drawEllipse(centre, size / 2.0, size / 2.0)
        painter.setPen(QPen(fg, 1.2))
        painter.drawEllipse(centre, size / 2.0, size / 2.0)

        east, north = north_direction(self._north_angle_deg)
        up = QPointF(east, -north)  # screen y grows down
        tip = QPointF(
            centre.x() + up.x() * size * 0.32,
            centre.y() + up.y() * size * 0.32,
        )
        tail = QPointF(
            centre.x() - up.x() * size * 0.22,
            centre.y() - up.y() * size * 0.22,
        )
        painter.setPen(QPen(fg, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(tail, tip)

        head = size * 0.16
        across = QPointF(-up.y(), up.x())
        left = QPointF(tip.x() - up.x() * head + across.x() * head * 0.6,
                       tip.y() - up.y() * head + across.y() * head * 0.6)
        right = QPointF(tip.x() - up.x() * head - across.x() * head * 0.6,
                        tip.y() - up.y() * head - across.y() * head * 0.6)
        painter.setBrush(fg)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([tip, left, right]))

        label_font = QFont()
        label_font.setPointSize(7)
        label_font.setBold(True)
        painter.setFont(label_font)
        painter.setPen(QPen(fg))
        anchor = QPointF(tip.x() + up.x() * size * 0.28,
                         tip.y() + up.y() * size * 0.28)
        painter.drawText(
            QRectF(anchor.x() - 8.0, anchor.y() - 7.0, 16.0, 14.0),
            Qt.AlignmentFlag.AlignCenter,
            self.tr("N"),
        )

    # ------------------------------------------------------------------
    # Group / Ungroup
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Group drill-down (#771)
    # ------------------------------------------------------------------

    @property
    def drill_down_item(self) -> QGraphicsItem | None:
        """The group member currently receiving edit focus, or None (#771)."""
        return self._drill_down_item

    def effective_selection(self) -> list[QGraphicsItem]:
        """The selection the panels act on (#771).

        Qt reports a selected ``QGraphicsItemGroup`` as the only selected item
        even though its members carry the selected flag. When a drill-down is
        active, the *member* is what the Properties, plant and rotation panels
        must show and edit, so this is the one seam every panel selection
        consumer uses.
        """
        item = self._drill_down_item
        try:
            if (
                item is not None
                and item.scene() is self._canvas_scene
                and item.isSelected()
            ):
                return [item]
        except RuntimeError:
            # The focused member was deleted during teardown/undo.
            self._clear_group_drill_down()
        return list(self._canvas_scene.selectedItems())

    def drill_target_at(self, scene_pos: QPointF) -> QGraphicsItem | None:
        """The group member a second click should focus, if any (#771).

        Only when exactly one drillable group is selected and the click lands
        on one of its members. A drag handle returns None so the handle's own
        gesture keeps its meaning.
        """
        from open_garden_planner.ui.canvas.items.group_item import (
            group_child_at,
            is_drillable_group,
        )

        focused = self._drill_down_item
        try:
            focused_is_group = (
                focused is not None
                and is_drillable_group(focused)
                and focused.isSelected()
            )
        except RuntimeError:
            self._clear_group_drill_down()
            focused = None
            focused_is_group = False
        if focused_is_group:
            # A nested group is the drill target after the first level; the
            # click that focused it did not change the outer group's Qt
            # selection, so the focused group is the next context.
            group = cast(QGraphicsItem, focused)
        elif focused is not None and focused.isSelected():
            # A focused leaf keeps its own parent as the hit context, so a
            # press on it resolves to the leaf (body drag), not to the group
            # that happens to be the Qt selection.
            parent = focused.parentItem()
            if parent is None:
                return None
            group = parent
        else:
            selected = [
                item
                for item in self._canvas_scene.selectedItems()
                if item.parentItem() is None
            ]
            if len(selected) != 1:
                return None
            group = selected[0]
        if not is_drillable_group(group):
            return None
        return group_child_at(self._canvas_scene, group, scene_pos)

    def begin_group_drill_down(self, child: QGraphicsItem) -> None:
        """Give edit focus to one member of the selected group (#771).

        Qt routes a selected child back to its group, so the group stays the
        Qt selection and this method supplies the *logical* focus: the group's
        painted outline marks the member, its own handles are shown, and
        ``effective_selection`` makes every panel edit it. The child keeps its
        group membership, so its layer cannot be changed (a group's members
        share its layer).
        """
        if self._drill_down_item is child:
            return
        self._clear_group_drill_down()
        self._drill_down_item = child
        group = child.parentItem()
        self._drill_down_group = group
        if group is not None and hasattr(group, "hide_rotation_handle"):
            # The member's handle is the only one shown while it is the edit
            # target (#1022); the group stays Qt-selected underneath.
            group.hide_rotation_handle()
        ancestors: list[tuple[QGraphicsItem, bool]] = []
        node = group
        while node is not None:
            ancestors.append(
                (
                    node,
                    bool(
                        node.flags()
                        & QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                    ),
                )
            )
            # Every ancestor stays still while a descendant is being edited;
            # restore each flag in reverse order on exit.
            node.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            node = node.parentItem()
        self._drill_down_ancestors = ancestors
        if group is not None and hasattr(group, "set_drill_down_child"):
            group.set_drill_down_child(child)
        if hasattr(child, "show_resize_handles"):
            child.show_resize_handles()
        if hasattr(child, "show_rotation_handle"):
            child.show_rotation_handle()
        self.drill_down_changed.emit()

    def drill_down_movement_reason(self, item: QGraphicsItem | None = None) -> str | None:
        """Why the focused member cannot move, or None (#771).

        A FIXED or other constraint on the member, its group or any grouped
        ancestor is owned by the group frame. Refusing the movement is safer
        than silently bypassing it; clear the drill-down to move the group.
        """
        from open_garden_planner.ui.canvas.items.group_item import constrained_frame_chain

        target = item if item is not None else self._drill_down_item
        if target is None:
            return None
        # The one rule the agent's moves of a member share (#825).
        if constrained_frame_chain(self._canvas_scene.constraint_graph, target):
            return self.tr(
                "A constrained member or group cannot be moved while drilled down"
            )
        return None

    def _drill_down_carried_locked_reason(self, item: QGraphicsItem | None) -> str | None:
        """The translated ``carries_locked`` text for a drilled member, or None (#1174).

        The drill-down's body drag and nudge build a ``MoveItemsCommand`` themselves;
        its child expansion would carry a bed's linked external plants. Run the ONE
        shared carrier preflight before the move commits.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.objects import (
            require_carried_children_unlocked,
        )

        if item is None:
            return None
        try:
            require_carried_children_unlocked(
                self.operation_context, [item], moved={item}
            )
        except OperationRefused as refused:
            return message_for(self.nudge_refusal_messages(), refused)
        return None

    def begin_drill_down_drag(
        self, item: QGraphicsItem, scene_pos: QPointF
    ) -> bool:
        """Start a body drag of the drilled member (#771). False when refused."""
        reason = self.drill_down_movement_reason(item) or (
            self._drill_down_carried_locked_reason(item)
        )
        if reason is not None:
            self.set_status_message(reason)
            return False
        self._drill_drag_item = item
        self._drill_drag_start_scene = QPointF(scene_pos)
        self._drill_drag_start_pos = QPointF(item.pos())
        return True

    def begin_drill_handle_drag(
        self, handle: QGraphicsItem, scene_pos: QPointF
    ) -> bool:
        """Take over a focused member's handle drag (#771); False when refused.

        Qt does not deliver the press or moves to a handle inside a selected
        group, so the view initialises the handle's own drag state and replays
        the moves and release into its handlers. The handle's end handler is
        what registers the one undo command. A constrained member or ancestor
        never starts the gesture.
        """
        parent = handle.parentItem()
        if parent is None:
            return False
        if isinstance(handle, RotationHandle):
            refusal = getattr(parent, "rotation_refusal_reason", None)
            if callable(refusal):
                reason = refusal()
                if reason:
                    self.set_status_message(reason)
                    return False
        reason = self.drill_down_movement_reason(parent)
        if reason is not None:
            self.set_status_message(reason)
            return False
        begin = getattr(handle, "begin_drag", None)
        if not callable(begin):
            return False
        # A resize handle works in the member's parent (group) frame; a
        # rotation handle works in scene coordinates, where its centre and
        # sampled points must share one frame (#771 review).
        parent_frame = not isinstance(handle, RotationHandle)
        point = (
            parent.mapFromScene(scene_pos) if parent_frame else QPointF(scene_pos)
        )
        rotation_item = parent if isinstance(handle, RotationHandle) else None
        rotation_start = (
            float(getattr(parent, "rotation_angle", parent.rotation()))
            if rotation_item is not None
            else 0.0
        )
        if not begin(point, parent_frame=parent_frame):
            return False
        self._drill_handle = handle
        self._drill_handle_start_scene = QPointF(scene_pos)
        self._drill_handle_parent_frame = parent_frame
        self._drill_handle_rotation_item = rotation_item
        self._drill_handle_initial_angle = rotation_start
        self._drill_handle_undo_depth = self._command_manager.undo_depth
        self._drag_start_positions.clear()
        self._rotating_item = None
        self._active_drag_handle = handle
        return True

    def _move_drill_handle(self, scene_pos: QPointF) -> None:
        handle = self._drill_handle
        if handle is None:
            return
        with contextlib.suppress(RuntimeError):
            if handle.scene() is not self._canvas_scene:
                return
            apply = getattr(handle, "apply_drag", None)
            if callable(apply):
                parent = handle.parentItem()
                if (
                    isinstance(handle, ResizeHandle)
                    and self._drill_handle_parent_frame
                    and parent is not None
                ):
                    apply(
                        parent.mapFromScene(self._clamp_to_canvas(scene_pos)),
                        parent_frame=True,
                    )
                else:
                    apply(scene_pos)
            group = self._drill_down_group
            if group is not None:
                group.update()

    def _finish_drill_handle(self) -> None:
        handle = self._drill_handle
        rotating_item = self._drill_handle_rotation_item
        initial_angle = self._drill_handle_initial_angle
        undo_depth = self._drill_handle_undo_depth
        self._drill_handle = None
        self._drill_handle_start_scene = None
        self._drill_handle_parent_frame = False
        self._drill_handle_rotation_item = None
        self._active_drag_handle = None
        if handle is None:
            return
        with contextlib.suppress(RuntimeError):
            if handle.scene() is not self._canvas_scene:
                return
            end = getattr(handle, "end_drag", None)
            if callable(end):
                end()
        if rotating_item is not None:
            with contextlib.suppress(RuntimeError):
                self._ensure_rotation_undo(rotating_item, initial_angle, undo_depth)

    def _clamp_to_canvas(self, scene_pos: QPointF) -> QPointF:
        """Clamp a scene point to the plan's canvas rectangle."""
        rect = self._canvas_scene.canvas_rect
        return QPointF(
            min(max(scene_pos.x(), rect.left()), rect.right()),
            min(max(scene_pos.y(), rect.top()), rect.bottom()),
        )

    def _delta_in_parent_frame(
        self, item: QGraphicsItem, delta: QPointF
    ) -> QPointF:
        """A scene-space delta expressed in *item*'s parent (group) frame."""
        parent = item.parentItem()
        if parent is None:
            return QPointF(delta)
        inverse, invertible = parent.sceneTransform().inverted()
        if not invertible:
            return QPointF(delta)
        origin = inverse.map(QPointF(0.0, 0.0))
        return inverse.map(delta) - origin

    def _delta_in_scene_from_parent(
        self, item: QGraphicsItem, delta: QPointF
    ) -> QPointF:
        """The inverse of :meth:`_delta_in_parent_frame`: parent delta -> scene delta."""
        parent = item.parentItem()
        if parent is None:
            return QPointF(delta)
        transform = parent.sceneTransform()
        origin = transform.map(QPointF(0.0, 0.0))
        return transform.map(QPointF(delta)) - origin

    def _move_drill_down_item(self, scene_pos: QPointF) -> None:
        item = self._drill_drag_item
        if item is None or self._drill_drag_start_scene is None:
            return
        if self._drill_drag_start_pos is None:
            return
        with contextlib.suppress(RuntimeError):
            if item.scene() is not self._canvas_scene:
                return
            delta = self._delta_in_parent_frame(
                item, scene_pos - self._drill_drag_start_scene
            )
            item.setPos(self._drill_drag_start_pos + delta)
            item.update()
            group = self._drill_down_group
            if group is not None:
                group.update()

    def _finish_drill_down_drag(self) -> None:
        item = self._drill_drag_item
        start_pos = self._drill_drag_start_pos
        self._drill_drag_item = None
        self._drill_drag_start_scene = None
        self._drill_drag_start_pos = None
        if item is None or start_pos is None:
            return
        try:
            if item.scene() is not self._canvas_scene:
                return
        except RuntimeError:
            return
        delta = item.pos() - start_pos
        item.setPos(start_pos)
        if delta.x() == 0 and delta.y() == 0:
            return
        # The layer may have been locked while the drag was in flight; the release
        # is the commit point, so re-run the carrier preflight here (#1174).
        reason = self._drill_down_carried_locked_reason(item)
        if reason is not None:
            self.set_status_message(reason)
            return
        # Commit through move_object (#1256): the live drag was parent-relative, so
        # map that displacement back to a scene delta; the operation maps it into
        # the group frame again and makes the one undo step.
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.objects import move_object

        scene_delta = self._delta_in_scene_from_parent(item, delta)
        try:
            move_object(
                self.operation_context,
                item_id=str(item.item_id),
                dx=scene_delta.x(),
                dy=scene_delta.y(),
                clamp_to_canvas=False,
            )
        except OperationRefused as refused:
            if refused.code not in ("at_edge", "no_offset"):
                self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
        except ValueError:
            pass

    def end_group_drill_down(self) -> None:
        """Leave drill-down focus and restore the group's normal selection."""
        self._clear_group_drill_down()

    def group_drill_should_end_on_press(self, scene_pos: QPointF) -> bool:
        """Whether a press while drilled down should leave the member (#771).

        A click on one of the member's own handles must keep the focus (the
        handle drag is the edit). Anything else that is not a member retires
        the drill-down; ``drill_target_at`` handles a click on another member.
        """
        if self._drill_down_item is None:
            return False
        item = self.drag_handle_at(scene_pos)
        return not isinstance(item, DRAG_HANDLE_TYPES)

    def _on_selection_changed_for_group_drill(self) -> None:
        if self._drill_down_item is None:
            return
        # Qt fires selectionChanged between deselecting the group and selecting
        # its members, so judge the final state on the next event-loop turn.
        with contextlib.suppress(RuntimeError):
            QTimer.singleShot(0, self._finish_group_drill_down)

    def _finish_group_drill_down(self) -> None:
        item = self._drill_down_item
        if item is None:
            return
        try:
            still_selected = item.isSelected()
        except RuntimeError:
            self._clear_group_drill_down()
            return
        top_level = [
            candidate
            for candidate in self._canvas_scene.selectedItems()
            if candidate.parentItem() is None
        ]
        if still_selected and len(top_level) == 1:
            return
        self._clear_group_drill_down()

    def _clear_group_drill_down(self) -> None:
        had_focus = self._drill_down_item is not None
        # A live gesture is committed before the focus is torn down; otherwise
        # the applied geometry would have no undo step (#771 review).
        self._finish_drill_down_drag()
        self._finish_drill_handle()
        item = self._drill_down_item
        group = self._drill_down_group
        ancestors = self._drill_down_ancestors
        group_was_selected = False
        if group is not None:
            with contextlib.suppress(RuntimeError):
                group_was_selected = group.isSelected()
        self._drill_down_item = None
        self._drill_down_group = None
        self._drill_down_ancestors = []
        if item is not None:
            with contextlib.suppress(RuntimeError):
                if hasattr(item, "hide_resize_handles"):
                    item.hide_resize_handles()
                if hasattr(item, "hide_rotation_handle"):
                    item.hide_rotation_handle()
        if group is not None:
            with contextlib.suppress(RuntimeError):
                if hasattr(group, "set_drill_down_child"):
                    group.set_drill_down_child(None)
        for ancestor, was_movable in reversed(ancestors):
            with contextlib.suppress(RuntimeError):
                ancestor.setFlag(
                    QGraphicsItem.GraphicsItemFlag.ItemIsMovable, was_movable
                )
        # Hiding a handle that Qt marked selected clears the whole group
        # selection. A focus that ended while the group was selected (Esc or
        # a click on the group body) must leave it selected.
        if group_was_selected and group is not None:
            with contextlib.suppress(RuntimeError):
                if group.scene() is self._canvas_scene and not group.isSelected():
                    group.setSelected(True)
                if group.isSelected() and hasattr(group, "show_rotation_handle"):
                    group.show_rotation_handle()
        if had_focus:
            self.drill_down_changed.emit()

    def _reset_group_drill_down(self) -> None:
        """Forget a drilled item when a new document replaces the scene."""
        self._clear_group_drill_down()

    def group_selected(self) -> None:
        """Group all currently selected items (Ctrl+G and the Group menu entry).

        The selection filter is ``group_item.groupable_selection`` — the same
        one every context menu asks — so the shortcut and the menu can never
        disagree about whether Group is available (issue #674).
        """
        from open_garden_planner.ui.canvas.items.group_item import groupable_selection
        from open_garden_planner.ui.operations.selection import group_items

        selected = groupable_selection(list(self.scene().selectedItems()))
        # Need at least 2 items (or 1 group child) — sensible minimum is 2
        if len(selected) < 2:
            self.set_status_message(self.tr("Select 2 or more items to group"))
            return

        # The one body Ctrl+G and the agent's group_objects share (#817). Its
        # refusals are status-bar messages, never the process-wide error dialog
        # (#1145: a constrained object cannot become a member).
        try:
            group_items(self.operation_context, selected)
        except OperationRefused as refused:
            if refused.code != "constrained":
                raise
            self.set_status_message(
                self.tr(
                    "A constrained object cannot be grouped; remove its constraints first."
                )
            )
            return
        self.set_status_message(self.tr("Grouped {n} items").format(n=len(selected)))

    def ungroup_selected(self) -> None:
        """Ungroup all selected groups in ONE undo step (Ctrl+Shift+G).

        Dissolving several selected groups used to push one ``UngroupCommand``
        per group, so Ctrl+Z restored them one at a time for a single gesture
        (issue #674). A ``CompoundCommand`` makes the whole gesture one step;
        a single group still uses the plain command so its undo label and
        stack entry are unchanged.
        """
        from open_garden_planner.ui.canvas.items.group_item import ungroupable_groups
        from open_garden_planner.ui.operations.selection import ungroup_groups

        groups = ungroupable_groups(list(self.scene().selectedItems()))
        if not groups:
            from open_garden_planner.ui.canvas.group_poses import can_ungroup
            from open_garden_planner.ui.canvas.items.group_item import GroupItem

            unsupported = any(
                item.parentItem() is None
                and isinstance(item, GroupItem)
                and not can_ungroup(item)
                for item in self.scene().selectedItems()
            )
            if unsupported:
                self.set_status_message(
                    self.tr(
                        "This group has an unsupported transform and cannot be edited"
                    )
                )
            else:
                self.set_status_message(self.tr("No group selected"))
            return
        # The one body Ctrl+Shift+G and the agent's ungroup_objects share (#817).
        ungroup_groups(self.operation_context, groups)
        self.set_status_message(
            self.tr("Ungrouped")
            if len(groups) == 1
            else self.tr("Ungrouped {n} groups").format(n=len(groups))
        )

    def copy_selected(self) -> None:
        return self._clipboard_operations.copy_selected()

    def cut_selected(self) -> None:
        if self._drill_down_item is not None:
            self.set_status_message(
                self.tr(
                    "Press Esc to leave the group before cutting or deleting "
                    "one of its members"
                )
            )
            return
        return self._clipboard_operations.cut_selected()

    def paste(self) -> None:
        return self._clipboard_operations.paste()

    def duplicate_selected(self) -> None:
        return self._clipboard_operations.duplicate_selected()

    def create_linear_array(self) -> None:
        return self._clipboard_operations.create_linear_array()

    def create_grid_array(self) -> None:
        return self._clipboard_operations.create_grid_array()

    def create_circular_array(self) -> None:
        return self._clipboard_operations.create_circular_array()

    def split_refusal_reason(self, item: QGraphicsItem) -> str | None:
        """Why *item* cannot be split along a line, or None when it can (#664).

        The translated sentence for :meth:`split_refusal_code`'s code: the status bar
        shows it. The ``split_objects`` operation maps the SAME codes to English
        sentences for an agent (``ui/operations/cad_edits.SPLIT_REFUSALS``), so a
        refusal reads in the app's language here and in English there (#818).
        """
        code = self.split_refusal_code(item)
        if code is None:
            return None
        return {
            "not_closed_shape": self.tr(
                "Only closed shapes (polygon, rectangle, circle, or ellipse) can be split"
            ),
            "not_in_plan": self.tr("The shape is no longer in this plan"),
            "grouped": self.tr("Ungroup the shape before splitting it"),
            "no_outline": self.tr("This shape has no closed outline to split"),
            "locked_layer": self.tr("The shape is on a locked layer"),
            "constrained": self.tr("A constrained shape cannot be split"),
            "plant_or_linked": self.tr("Plants and linked objects cannot be split"),
            "ridge_locked_layer": self.tr("The roof ridge is on a locked layer"),
            "links": self.tr("The shape carries links that a split cannot preserve"),
            "no_polygon_form": self.tr("This shape type has no polygonal form to split into"),
            "tracking_records": self.tr(
                "The shape has tracking records that a split cannot preserve"
            ),
        }[code]

    def split_refusal_code(self, item: QGraphicsItem) -> str | None:
        """Why *item* cannot be split along a line, as a stable code, or None (#664, #818).

        The split replaces the source by ordinary polygons, so anything keyed to
        the source's UUID (soil/pest/harvest history, succession, crop rotation,
        journal/task links) would be orphaned. Those references, plus a plant
        itself, constraints, group membership and locked layers, are refused
        before any mutation. A bed or other plant parent with a polygonal form
        IS splittable: its linked plants are re-homed to the piece that holds
        their standing point in the same undo step. So is a building with a
        roof ridge (a house, a greenhouse), like a garage: the ridge is derived
        from the outline, so every piece gets its own (``SplitShapeCommand``).
        Only a ridge that is constrained or on a locked layer keeps its
        building whole.
        """
        from open_garden_planner.core.object_types import is_plant_type
        from open_garden_planner.core.shape_boolean import item_to_local_painter_path
        from open_garden_planner.core.shape_split import polygon_type_for_split
        from open_garden_planner.ui.canvas.items import (
            CircleItem,
            EllipseItem,
            PolygonItem,
            RectangleItem,
        )
        from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridges_under

        if not isinstance(item, (PolygonItem, RectangleItem, CircleItem, EllipseItem)):
            return "not_closed_shape"
        if item.scene() is not self._canvas_scene:
            return "not_in_plan"
        if item.parentItem() is not None:
            return "grouped"
        if item_to_local_painter_path(item) is None:
            return "no_outline"

        layer = (
            self._canvas_scene.get_layer_by_id(item.layer_id)
            if item.layer_id
            else None
        )
        if layer is not None and layer.locked:
            return "locked_layer"
        if (
            item.item_id is not None
            and self._canvas_scene.constraint_graph.get_item_constraints(item.item_id)
        ):
            return "constrained"
        if is_plant_type(item.object_type) or item.parent_bed_id is not None:
            return "plant_or_linked"
        # The split removes the building's linked ridge with it, so the ridge
        # is held to the same two rules as the shape itself.
        for ridge in linked_ridges_under(item):
            if self._layer_is_locked_for(ridge):
                # The shape itself is editable; it is the derived ridge that
                # keeps the building whole (#829).
                return "ridge_locked_layer"
            ridge_id = getattr(ridge, "item_id", None)
            if (
                ridge_id is not None
                and self._canvas_scene.constraint_graph.get_item_constraints(ridge_id)
            ):
                return "constrained"
        metadata = item.metadata
        if any(
            key in metadata
            for key in (
                "plant_species",
                "guild",
                "garden_tracking",
                "owner_polygon_id",
            )
        ):
            return "links"
        if polygon_type_for_split(item.object_type) is None:
            return "no_polygon_form"

        manager = getattr(self.window(), "_project_manager", None)
        if (
            manager is not None
            and item.item_id is not None
            and manager.has_item_references(item.item_id)
        ):
            return "tracking_records"
        return None

    def start_split_shape(self, item: QGraphicsItem) -> bool:
        """Arm the split tool for *item* from its context menu (#664).

        The context menu always uses the clicked shape as its scope.
        """
        reason = self.split_refusal_reason(item)
        if reason is not None:
            self.set_status_message(reason)
            return False
        if item.item_id is None:
            return False
        self._activate_tool_direct(ToolType.SPLIT)
        self._split_tool.prepare([item])
        self._canvas_scene.clearSelection()
        item.setSelected(True)
        self.set_status_message(
            self.tr("Click the first point of the cutting line. Esc cancels.")
        )
        return True

    def boolean_operation(self, operation: str) -> None:
        """Apply union (any count) or intersect/subtract (exactly two) shapes.

        The validation, the maths and the change are the shared bodies
        ``plan_boolean`` and ``apply_boolean`` of ``ui/operations/editing.py`` (the agent's
        ``boolean_objects`` runs the same two); this method keeps what is GUI-only: the
        selection, the preview and the confirmation.

        Qt does not define the order of ``selectedItems()``, and subtract cuts the SECOND
        shape out of the FIRST, so the selection is ordered by stacking order, bottom
        first: the shape in front is the one that cuts into the one behind it.
        """
        from PyQt6.QtGui import QColor, QPen
        from PyQt6.QtWidgets import QMessageBox

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.editing import (
            BOOLEAN_OPERATIONS,
            apply_boolean,
            plan_boolean,
        )

        if operation not in BOOLEAN_OPERATIONS:
            return

        selected = sorted(
            self.scene().selectedItems(),
            key=lambda item: (item.zValue(), str(getattr(item, "item_id", ""))),
        )
        if len(selected) < 2 or (operation != "union" and len(selected) != 2):
            self.set_status_message(
                self.tr(
                    "Select at least two shapes "
                    "(intersection and subtraction need exactly two)"
                )
            )
            return

        try:
            plan = plan_boolean(self.operation_context, selected, operation)
        except OperationRefused as refused:
            self.set_status_message(self._boolean_refusal_text(refused, operation))
            return

        # Preview
        from PyQt6.QtWidgets import QGraphicsPolygonItem as QGPolyItem

        preview = QGPolyItem(plan.result_polygon)
        preview.setPen(QPen(QColor(60, 130, 200), 2.0, Qt.PenStyle.DashLine))
        preview.setBrush(QColor(60, 130, 200, 50))
        preview.setZValue(9999)
        self.scene().addItem(preview)

        answer = QMessageBox.question(
            self,
            self.tr("Boolean {op}").format(op=operation.capitalize()),
            self.tr("Apply boolean {op}?").format(op=operation),
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
        )

        self.scene().removeItem(preview)

        if answer != QMessageBox.StandardButton.Ok:
            return

        outcome = apply_boolean(self.operation_context, plan)
        outcome.result.setSelected(True)
        self.set_status_message(self.tr("Applied boolean {op}").format(op=operation))

    def _boolean_refusal_text(self, refused: Any, operation: str) -> str:
        """The translated status text for one refusal of ``plan_boolean``.

        The agent gets a sentence per cause; the window keeps the sentences it always showed
        (the eight "linked" causes share one).
        """
        from open_garden_planner.ui.operations.editing import BOOLEAN_LINKED_CODES

        code = refused.code
        if code in BOOLEAN_LINKED_CODES:
            return self.tr(
                "Boolean operations refuse plants, linked objects, "
                "constraints, and locked layers"
            )
        if code == "different_layers":
            return self.tr("All shapes must be on the same layer")
        if code == "different_data":
            return self.tr(
                "The shapes contain different data; keep them separate or "
                "make their data consistent"
            )
        if code == "not_closed":
            return self.tr(
                "Boolean operations require closed shapes "
                "(polygon, rectangle, circle, or ellipse)"
            )
        if code == "not_connected":
            return self.tr("Shapes must touch or overlap")
        if code == "has_hole" and operation == "subtract":
            return self.tr(
                "The second shape lies inside the first; subtracting it would leave "
                "a hole, so keep the shapes separate"
            )
        if code == "has_hole":
            return self.tr(
                "The merged outline would contain a hole; "
                "keep the shapes separate"
            )
        if code == "no_overlap":
            return self.tr("Shapes must overlap for this operation")
        if code == "empty_result":
            return self.tr("Boolean {op} produced an empty result").format(op=operation)
        if code == "too_many_vertices":
            return self.tr(
                "The result would have {count} vertices; the plan supports "
                "at most {limit}. Keep the shapes separate."
            ).format(**refused.details)
        # An unmapped code: the generic sentence (logged), never the agent's text.
        from open_garden_planner.core.tools.refusal_messages import message_for

        return message_for({}, refused)

    def create_array_along_path(self) -> None:
        return self._clipboard_operations.create_array_along_path()

    def mirror_items(self, sources: list[QGraphicsItem], a: QPointF, b: QPointF, copy: bool) -> Any:
        """Reflect ``sources`` across the axis ``a`` to ``b`` as ONE undo step (the Mirror tool).

        The shared body of the tool and of ``mirror_objects``
        (``ui.operations.editing.mirror_items``); the tool lives in ``core/`` and reaches it
        through the view. A shape the reflection cannot build is skipped and reported.

        Raises:
            OperationRefused: nothing could be mirrored.
        """
        from open_garden_planner.ui.operations.editing import mirror_items

        return mirror_items(
            self.operation_context,
            sources,
            (a.x(), a.y(), b.x(), b.y()),
            copy=copy,
            skip_unsupported=True,
        )

    def _serialize_item(self, item: QGraphicsItem) -> dict | None:
        return self._clipboard_operations._serialize_item(item)

    def _restore_layer_id(self, item: QGraphicsItem, obj: dict) -> None:
        return self._clipboard_operations._restore_layer_id(item, obj)

    def _serialize_item_core(self, item: QGraphicsItem) -> dict | None:
        return self._clipboard_operations._serialize_item_core(item)

    def _remap_guild_copy(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._clipboard_operations._remap_guild_copy(records)

    def _deserialize_item(self, obj: dict) -> QGraphicsItem | None:
        return self._clipboard_operations._deserialize_item(obj)

    def show_calibration_input(self, scene_pos: QPointF) -> None:
        """Show calibration input widget near the given scene position.

        Args:
            scene_pos: Position in scene coordinates
        """
        # Convert scene position to view coordinates
        view_pos = self.mapFromScene(scene_pos)

        # Position the input widget near the cursor (offset to the right and down)
        x = view_pos.x() + 20
        y = view_pos.y() + 20

        # Keep within view bounds
        if x + self._calibration_input.width() > self.width():
            x = view_pos.x() - self._calibration_input.width() - 20
        if y + self._calibration_input.height() > self.height():
            y = view_pos.y() - self._calibration_input.height() - 20

        self._calibration_input.move(int(x), int(y))
        self._calibration_input.clear()
        self._calibration_input.show()
        self._calibration_input.setFocus()

    def hide_calibration_input(self) -> None:
        """Hide the calibration input widget."""
        self._calibration_input.hide()

    def _on_calibration_input_entered(self) -> None:
        """Handle Enter key in calibration input."""
        text = self._calibration_input.text().strip()
        try:
            distance_cm = parse_length(text, active_unit_system())
            if distance_cm > 0:
                self._canvas_scene.finish_calibration(distance_cm)
            else:
                self.set_status_message(self.tr("Distance must be positive"))
        except ValueError:
            self.set_status_message(
                self.tr("Invalid distance. Enter a number in centimeters.") if active_unit_system() == UnitSystem.METRIC
                else self.tr("Invalid distance. Enter a length such as 12' 6\" or 150 in.")
            )

    def align_selected(self, mode: AlignMode) -> None:
        """Align selected items using the given mode.

        Args:
            mode: The alignment mode (LEFT, RIGHT, TOP, BOTTOM, CENTER_H, CENTER_V).
        """
        selected = self.scene().selectedItems()
        if len(selected) < 2:
            self.set_status_message(self.tr("Select at least 2 objects to align"))
            return

        # The one body the Align menu and the agent's align_objects share (#817);
        # nothing to move is a silent no-op here, a refusal for the agent.
        try:
            command = align_selection(self.operation_context, list(selected), mode)
        except OperationRefused as refused:
            from open_garden_planner.core.tools.refusal_messages import message_for

            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
            return
        if command is not None:
            self.set_status_message(command.description)

    def arrange_selected(self, mode: ArrangeMode) -> None:
        """Arrange the selected items' stacking order within their layer(s).

        Args:
            mode: Which of the four arrange gestures to perform (bring to
                front/forward, send backward/to back).
        """
        # The one body every arrange surface and the agent's arrange_objects share (#817).
        result = arrange_items(
            self.operation_context, list(self.scene().selectedItems()), mode
        )
        command, outcome = result.command, result.outcome
        if command is None:
            messages = {
                ArrangeOutcome.NOTHING_SELECTED: self.tr("Select an object to arrange"),
                ArrangeOutcome.ALREADY_AT_FRONT: self.tr("Already at front"),
                ArrangeOutcome.ALREADY_AT_BACK: self.tr("Already at back"),
                ArrangeOutcome.NO_OVERLAP_ABOVE: self.tr("No overlapping object in front"),
                ArrangeOutcome.NO_OVERLAP_BELOW: self.tr("No overlapping object behind"),
            }
            self.set_status_message(
                messages.get(outcome, self.tr("Select an object to arrange"))
            )
            return

        self.set_status_message(command.description)

    def distribute_selected(self, mode: DistributeMode) -> None:
        """Distribute selected items using the given mode.

        Args:
            mode: The distribution mode (HORIZONTAL or VERTICAL).
        """
        selected = self.scene().selectedItems()
        if len(selected) < 3:
            self.set_status_message(self.tr("Select at least 3 objects to distribute"))
            return

        try:
            command = distribute_selection(self.operation_context, list(selected), mode)
        except OperationRefused as refused:
            from open_garden_planner.core.tools.refusal_messages import message_for

            self.set_status_message(message_for(self.nudge_refusal_messages(), refused))
            return
        if command is not None:
            self.set_status_message(command.description)

    def set_status_message(self, message: str) -> None:
        """Ask the main window to show ``message`` in its status bar.

        Routes through the :attr:`status_message` signal, which
        ``GardenPlannerApp`` connects to ``QMainWindow.statusBar()``. It used to
        reach for ``self.parent().statusBar()`` instead, which never resolved in
        the production layout (the parent is a ``QSplitter``), so this call was a
        silent no-op for every caller — see the signal's docstring.

        Args:
            message: The status message to display.
        """
        self.status_message.emit(message)
