"""Canvas scene for the garden planner.

The scene holds all the garden objects and manages their rendering.
Coordinates are in centimeters with Y-axis pointing down (Qt convention).
The view handles the Y-flip for display.
"""

import contextlib
import math
import weakref
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from PyQt6.QtCore import (
    QCoreApplication,
    QLineF,
    QPointF,
    QRectF,
    Qt,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsLineItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QWidget,
)

from open_garden_planner.core import stacking
from open_garden_planner.core.object_height import lies_on_ground
from open_garden_planner.core.object_types import ObjectType, is_plant_type
from open_garden_planner.core.plan_timeline import plant_present
from open_garden_planner.core.sim_clock import SimClock
from open_garden_planner.core.sprite_raster import clear_sprite_cache
from open_garden_planner.core.surroundings import Surroundings
from open_garden_planner.models.layer import Layer, create_default_layers
from open_garden_planner.ui.units_notifier import units_notifier

from .item_cache import ensure_item_cache_budget
from .roof_ridge_link import ridge_cap_is_active

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.footprints import PlantLinkContext
    from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin
    from open_garden_planner.ui.canvas.plan_labels import LabelPass, ShownLabel

#: The z band of the ground surfaces (``object_height.lies_on_ground``: a lawn, a
#: path, a terrace, an in-ground bed with no height): above the background image
#: (-1000), below the sun study's shadow overlay (-500) and hours-of-sun map (-450),
#: so a shadow and the map lie ON them as on the ground. Every other layer item keeps
#: its layer's band ``[z_order * 100, z_order * 100 + 100)`` above the overlays. Until
#: the manual pass of PR #584 a lawn sat in its layer's band and hid both overlays.
GROUND_Z_RANGE: tuple[float, float] = (-990.0, -510.0)


def ground_z(layer_z: float) -> float:
    """A layer-band z moved into ``GROUND_Z_RANGE``, its order kept: strictly
    increasing, so ground surfaces stay stacked among themselves as their layers and
    ranks say — across any number of layers (the map is bounded for every input)."""
    low, high = GROUND_Z_RANGE
    middle, half = (low + high) / 2.0, (high - low) / 2.0
    return middle + half * layer_z / (abs(layer_z) + 1000.0)


def on_ground(item: QGraphicsItem) -> bool:
    """Whether the item or group belongs below the sun-study overlays."""
    if isinstance(item, QGraphicsItemGroup):
        members = [child for child in item.childItems() if stacking.supports_stacking(child)]
        surfaces = [child for child in members if on_ground(child)]
        if not surfaces:
            return False
        if len(surfaces) == len(members):
            return True
        if all(_can_receive_overlay(child) for child in surfaces):
            return False  # The opaque surfaces can receive shade in the layer band.
        # Preserve the ground-band treatment of a planted bed whose own fill
        # shows the overlay beneath it. Drawing it again would darken that fill.
        bed_ids = {getattr(child, "item_id", None) for child in surfaces} - {None}
        return all(
            child in surfaces or (
                is_plant_type(getattr(child, "object_type", None))
                and getattr(child, "parent_bed_id", None) in bed_ids
            )
            for child in members
        )
    return lies_on_ground(getattr(item, "object_type", None), getattr(item, "metadata", None))


def _can_receive_overlay(item: QGraphicsItem) -> bool:
    """A filled shape that hides the original overlay under its body."""
    if isinstance(item, QGraphicsPolygonItem):
        from .items.polygon_item import MAX_FULL_DETAIL_VERTICES

        if item.polygon().count() > MAX_FULL_DETAIL_VERTICES:
            return False
    return (
        isinstance(item, (QGraphicsEllipseItem, QGraphicsPolygonItem, QGraphicsRectItem))
        and item.effectiveOpacity() == 1.0
        and item.brush().isOpaque()
        and item.pen().brush().isOpaque()
    )


def scene_item_z(item: QGraphicsItem) -> float:
    """The z-slot an item is drawn in: its top-level ancestor's z.

    A child's own z orders it among its siblings only; a group paints in ONE
    slot, and that slot is where the whole subtree stands among the scene's
    overlays (#1031). Summing the chain would read a child left in the ground
    band and a group in the layer band as one value below the overlay.
    """
    parent = item.parentItem()
    while parent is not None:
        item = parent
        parent = item.parentItem()
    return item.zValue()


def is_standing_object(item: QGraphicsItem) -> bool:
    """Whether ``item`` is a drawn object that stands on the ground and is shown.

    A body: a rectangle, circle, ellipse, polygon or polyline that is no ground
    surface (``on_ground``). A text note, a callout or a pin is writing on the
    plan, not a body; a group is its members. What such an object covers of the
    plan is its ``grid_cover_path()``. The canvas grid is cut out under these
    (``CanvasView._draw_grid``) and the hours on the sun map's contours keep
    clear of them (``sun_heatmap``): one definition of "something stands here",
    and one walk that collects it (``collect_standing_covers``).
    """
    from open_garden_planner.ui.canvas.items import (
        CircleItem,
        EllipseItem,
        PolygonItem,
        PolylineItem,
        RectangleItem,
    )

    return (
        isinstance(item, (RectangleItem, CircleItem, EllipseItem, PolygonItem, PolylineItem))
        and item.isVisible()
        and not on_ground(item)
    )


def in_plan_picture(item: QGraphicsItem) -> bool:
    """Whether what the scene keeps for painting can be taken from ``item``:
    whether adding or removing it moves ``CanvasScene.paint_revision``.

    Not an overlay. An overlay is an item without a stacking rank
    (``core.stacking.supports_stacking``, the one predicate that tells an item
    of the plan from a tool's preview, a rubber band, a handle, a highlight or
    a dimension line) and without children: a label of the plan is a child of
    its object or of the sun map, and says itself when it enters or leaves a
    scene (``halo_text.note_label_changed``). Something stated to block labels
    (``plan_label_blocker``) counts as well.
    """
    return (
        stacking.supports_stacking(item)
        or bool(item.childItems())
        or hasattr(item, "plan_label_blocker")
    )


#: What one standing object covers of the plan, in scene coordinates, and the
#: rectangle round it. The path keeps its own fill rule: a closed fence is a
#: ring, and two objects' outlines never cancel each other.
StandingCover = tuple[QRectF, QPainterPath]


def collect_standing_covers(scene: QGraphicsScene) -> list[StandingCover]:
    """What stands on the plan right now: one entry for every standing object.

    A walk over every item of ``scene``, so it is taken when the plan changed
    and never for a paint: ``CanvasScene.standing_covers()`` keeps the answer.
    """
    covers: list[StandingCover] = []
    for item in scene.items():
        if is_standing_object(item):
            covered: QPainterPath = cast("GardenItemMixin", item).grid_cover_path()
            if covered.isEmpty():
                continue  # an outline above the paint bound covers nothing (#472)
            cover = item.sceneTransform().map(covered)
            covers.append((cover.boundingRect(), cover))
    return covers


@dataclass
class GuideLine:
    """A persistent guide line for alignment reference.

    Attributes:
        is_horizontal: True = horizontal line (constant Y), False = vertical (constant X).
        position: Position in scene coordinates (Y for horizontal, X for vertical).
    """

    is_horizontal: bool
    position: float



class CanvasScene(QGraphicsScene):
    """Graphics scene for the garden canvas.

    The scene uses centimeters as the coordinate unit.
    Origin is at top-left (Qt convention), with Y increasing downward.
    The CanvasView flips the Y-axis for display (CAD convention).

    Signals:
        layers_changed: Emitted when layers are added, removed, or reordered
        active_layer_changed: Emitted when the active layer changes
        plan_changed: Emitted with the new ``plan_revision`` whenever plan CONTENT
            changed (see ``note_plan_changed``)

    The plan revision (ADR-060 decision 5). ``QGraphicsScene.changed`` says "something
    was repainted": a hover, a selection, a tool's preview, the sun's shadow moving —
    and an edit. Nothing can tell them apart from that signal, so a consumer that must
    follow the PLAN (the 3D view) used to read the whole plan on every repaint.
    ``plan_revision`` is a monotonic content generation; ``plan_changed`` announces
    recorded changes. A pending annotation announces its creation when editing
    ends; only its synchronous creation and withdrawal suppress their own bumps.
    Other writes announce at the scene and undo-stack chokepoints:

    - a garden item enters or leaves the scene, moves, turns, is scaled, is shown or
      hidden, changes its z or its parent — ``items/garden_item.handle_item_change``,
      which every garden item's ``itemChange`` calls first;
    - a command is executed, undone or redone — the undo stack's ``stack_changed``
      (``set_command_manager``);
    - a layer is added, removed, reordered, shown, hidden, locked or made translucent —
      ``layers_changed``;
    - the canvas is resized, the scene is cleared;
    - and ``note_plan_changed()`` — THE nudge — for every writer that goes round all
      of those: a handle drag (Qt has no ``itemChange`` for a geometry), a panel that
      writes ``metadata`` without a command.

    A writer that announces nothing is still not lost: the 3D pipeline reconciles
    after a quiet time and counts what it found (``Scene3DController``). The revision
    is never saved and means nothing across documents; it only ever grows.

    The paint revision (§8.37). A paint must not walk the scene: what a paint needs
    of the WHOLE plan (what stands on it, for the grid's cut-out; which labels have
    room, for the label pass) is taken once and kept until ``paint_revision`` moves.
    It moves where something those answers are taken from changes, and each of
    those places says so itself, at once:

    - every plan change (``plan_changed``: a move, a turn, an object shown or
      hidden, a command, a layer, THE nudge);
    - a selection change (a selected object's label is always shown);
    - an item of the plan added or removed (``addItem`` / ``removeItem``), the
      scene cleared;
    - a label or a succession badge that changed its text, size, visibility or
      scene (``halo_text.note_label_changed``);
    - the plan date (``refresh_timeline``: a plant that is not planted yet does
      not stand on the plan — and that is no plan change);
    - what an object IS (the ``object_type`` setter: a terrace is ground, a
      shed stands on it);
    - and ``note_paint_changed()`` for a writer that goes round all of those.

    A pan, a zoom and a repaint do not move it: they change the view, not the
    scene, and what is kept is in plan coordinates. And Qt's ``changed`` does
    NOT move it, although it did until the second review of the 2D branch: that
    signal says "a rectangle of the scene must be repainted" and cannot tell an
    edit from a tool's preview, a hover or the sun's shadow moving — a rubber
    band took both kept answers again at every mouse move (15 rebuilds in 30
    moves on a plan of 853 objects). An overlay item — one without a stacking
    rank (``core.stacking.supports_stacking``): a tool's preview, a handle, a
    dimension line — is no part of either answer, and adding or removing one
    does not move the revision either. What Qt's signal used to catch besides
    was measured before it was let go (4,331 canvas tests, each ``changed``
    compared against what was kept): the plan date and a bare write to
    ``object_type``, both in the list above.
    """

    # Default canvas colors (overridden by apply_theme_colors)
    CANVAS_COLOR = QColor("#f5f5dc")
    OUTSIDE_COLOR = QColor("#707070")

    # Signals
    layers_changed = pyqtSignal()
    #: Plan content changed; the argument is the new ``plan_revision``.
    plan_changed = pyqtSignal(int)
    document_replaced = pyqtSignal()
    surroundings_changed = pyqtSignal()

    #: The paint revision (class docstring). A class attribute as well as an
    #: instance one: Qt emits signals while it destroys a scene (the selection
    #: changes as its items go), and by then the garbage collector may have
    #: cleared the Python object's attributes — the slot must still find
    #: something to count on (the #230 teardown trap; seen as "'CanvasScene'
    #: object has no attribute" in the group menu tests; PF-CAN-61).
    _paint_revision = 0
    _edit_decoration_covers: tuple[int, tuple[float, ...], QPainterPath] | None = None
    _clipped_spacing_ring_items: weakref.WeakSet[QGraphicsItem] | None = None
    _live_spacing_ring_items: weakref.WeakSet[QGraphicsItem] | None = None
    diagnostics_changed = pyqtSignal()
    timeline_changed = pyqtSignal()
    active_layer_changed = pyqtSignal(object)  # Layer or None
    layer_auto_unhidden = pyqtSignal(UUID)  # emitted when a draw auto-reveals a hidden layer

    def _on_unit_system_changed(self, _profile: object) -> None:
        for item in self.items():
            if hasattr(item, "refresh_measurement_text"):
                item.refresh_measurement_text()
        self._dimension_line_manager.update_all()
        self._paint_revision += 1
        self.update()

    def __init__(
        self,
        width_cm: float = 5000.0,
        height_cm: float = 3000.0,
        parent: object = None,
    ) -> None:
        """Initialize the canvas scene.

        Args:
            width_cm: Width of the canvas in centimeters (default 50m)
            height_cm: Height of the canvas in centimeters (default 30m)
            parent: Parent object
        """
        super().__init__(parent)
        # Qt keeps the items' device caches in QPixmapCache, 10 MB by default:
        # one plan's worth does not fit, and the cache thrashes (#784).
        ensure_item_cache_budget()
        self._plan_clock: SimClock | None = None
        self._painted_plan_date: date | None = None
        self.plant_location: object = None
        self.plant_location_revision = 0
        self.is_animating_timeline = False

        self._width_cm = width_cm
        self._surroundings = Surroundings()
        self._height_cm = height_cm
        # Display-only candidate size while a canvas-size dialog is open (#1315).
        # Never the plan's committed size: see ``preview_canvas_size``.
        self._preview_size_cm: tuple[float, float] | None = None

        # Set scene rectangle (0,0 at top-left, dimensions in cm)
        # We use a larger rect to allow panning beyond canvas edges
        self._update_scene_rect()

        # Calibration mode state
        self._calibration_mode = False
        self._calibration_image = None
        self._calibration_points: list[QPointF] = []
        self._calibration_markers: list[QGraphicsLineItem] = []

        # Shadow state (painted shadows on garden items)
        self._shadows_enabled = True

        # Runtime overlays that lie ON the ground, in z order when painted (the
        # sun shadow, the hours-of-sun fill and contours). See #1031.
        self._ground_overlays: list[QGraphicsItem] = []

        # Labels state
        self._labels_enabled = True

        # Construction geometry visibility state
        self._construction_visible = True

        # Spacing circles visibility state
        self._spacing_circles_visible = True

        # Whether garden items paint their diagnostic decorations (spacing ring,
        # companion ring, warning badges, soil and rotation borders). Runtime only:
        # an export switches it off for the length of its render (§8.9.16).
        self._diagnostic_overlays_visible = True

        # The label pass, with each viewport's kept layout (``plan_labels``);
        # made at the first paint.
        self._label_pass: LabelPass | None = None
        self._suppress_label_pass: bool = False
        # What each viewport's view draws over it that no label may touch
        # (``set_label_blockers``), by the viewport itself, held weakly: an
        # entry goes with its widget. Not by ``id(viewport)``, as it was: an id
        # is an address, and a new widget at a dead one's address was handed
        # the dead one's blockers. And not dropped from a slot on the widget's
        # ``destroyed``: a Python callable there runs during teardown.
        self._label_blockers: weakref.WeakKeyDictionary[QWidget, tuple[QRectF, ...]] = (
            weakref.WeakKeyDictionary()
        )

        # Layer management
        self._layers: list[Layer] = create_default_layers()
        self._active_layer: Layer | None = self._layers[0] if self._layers else None  # Default to first layer

        # Command manager reference (set by CanvasView after construction,
        # through set_command_manager)
        self._command_manager = None

        # The plan revision (class docstring). A layer change is plan content.
        self._plan_revision = 0
        # Synchronous annotation creation/withdrawal (#909) suppresses its own
        # bumps. No hold spans user input; editor completion announces a kept
        # placement separately, so unrelated writers always announce at once.
        self._plan_change_holds = 0
        self._plan_change_held = False
        self._plan_change_commit = False
        self.layers_changed.connect(self.note_plan_changed)

        # The paint revision (class docstring) and what is kept until it moves.
        # Connected here, before any view exists: a slot runs in the order it
        # was connected, so this one runs before any other listener repaints.
        # Not connected: Qt's ``changed`` (class docstring).
        self._paint_revision = 0
        self._standing_covers: tuple[int, list[StandingCover]] | None = None
        self._annotation_covers: tuple[int, QPainterPath] | None = None
        self._edit_decoration_covers: tuple[int, tuple[float, ...], QPainterPath] | None = None
        self._clipped_spacing_ring_items: weakref.WeakSet[QGraphicsItem] = weakref.WeakSet()
        self._live_spacing_ring_items: weakref.WeakSet[QGraphicsItem] = weakref.WeakSet()
        #: How often what stands on the plan was collected — the instrument of
        #: the grid's cut-out (counted, never timed: §8.10.10).
        self.standing_cover_builds = 0
        self.plan_changed.connect(self.note_paint_changed)
        self.selectionChanged.connect(self.note_paint_changed)
        self.selectionChanged.connect(self._invalidate_spacing_ring_caches_for_decorations)

        # Constraint graph for distance constraints
        from open_garden_planner.core.constraints import ConstraintGraph

        self.constraint_graph = ConstraintGraph()

        # Dimension line manager for constraint visualization
        from open_garden_planner.ui.canvas.dimension_lines import DimensionLineManager

        self._dimension_line_manager = DimensionLineManager(self)
        units_notifier().profile_changed.connect(self._on_unit_system_changed)

        # Guide lines (persistent horizontal/vertical reference lines)
        self._guide_lines: list[GuideLine] = []

        # Compare overlay: ghosted plant items from a previous season
        self._compare_items: list[QGraphicsItem] = []
        self._compare_overlay_visible = False

        # Suspends the per-add z-refresh during bulk inserts (issue #338)
        # -- see suspend_z_refresh().
        self._suspend_z_refresh = False
        # Per-layer "next unused rank" cache; a rank writer or a derivation
        # clears it.
        self._next_rank_cache: dict[UUID | None, int] = {}

        # #450: a sequence of single addItem() calls used to sort every layer
        # once per item. The derivation seeds this per-layer cache with the top
        # of its band-space order, and an appended independent item's next
        # fixed-grid value IS the derivation's value, so it is written once and
        # never re-derived.
        self._provisional_z: dict[UUID | None, float] = {}

    def _update_scene_rect(self) -> None:
        """Update the scene rect with padding for panning."""
        # Add padding around canvas (50% of canvas size on each side)
        padding_x = self._width_cm * 0.5
        padding_y = self._height_cm * 0.5
        self.setSceneRect(QRectF(
            -padding_x,
            -padding_y,
            self._width_cm + 2 * padding_x,
            self._height_cm + 2 * padding_y
        ))

    @property
    def surroundings(self) -> Surroundings:
        return self._surroundings

    def set_surroundings(self, value: Surroundings) -> None:
        if value == self._surroundings:
            return
        self._surroundings = value
        self.note_paint_changed()
        self.note_plan_changed()
        self.surroundings_changed.emit()
        self.update()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        """Tint the theme's outside colour, leaving the drawing sheet untouched."""
        painter.fillRect(rect, QBrush(self.OUTSIDE_COLOR))
        tint = QColor(self._surroundings.color_hex)
        tint.setAlpha(155)
        painter.fillRect(rect, tint)

        canvas_rect = self.display_canvas_rect()
        if self._surroundings.elevation_cm and not canvas_rect.contains(rect):
            for overlay in self._live_ground_overlays():
                paint = getattr(overlay, "paint_surroundings", None)
                if paint is not None and overlay.isVisible():
                    paint(painter, rect)

        # Then draw canvas area (beige rectangle) on top
        painter.fillRect(canvas_rect, QBrush(self.CANVAS_COLOR))

    #: Object labels (``PlanLabelItem``) are painted by ``drawForeground`` here,
    #: after every item, and not by the label items themselves.
    paints_plan_labels = True

    def drawForeground(self, painter: QPainter | None, rect: QRectF) -> None:
        """Paint the object labels above every item (§8.9.15, #793).

        A scene-level hook on purpose: the view paints through it and so does
        ``scene.render()``, so an export, a print and the Agent API's picture
        carry the same labels as the canvas.
        """
        super().drawForeground(painter, rect)
        if painter is None or self._suppress_label_pass:
            return
        if self._label_pass is None:
            from open_garden_planner.ui.canvas.plan_labels import LabelPass

            self._label_pass = LabelPass()
        self._label_pass.paint(self, painter, rect)

    @property
    def label_layouts(self) -> int:
        """How often the labels were laid out for a viewport — the instrument
        of the label pass (counted, never timed: §8.10.10)."""
        return self._label_pass.layouts if self._label_pass is not None else 0

    def plan_labels_shown(
        self, world: QTransform, blocked: "Sequence[QRectF]" = ()
    ) -> "list[ShownLabel]":
        """The object labels a paint with the transform ``world`` shows (``plan_labels``)."""
        from open_garden_planner.ui.canvas.plan_labels import plan_labels_shown

        return plan_labels_shown(self, world, blocked)

    def set_label_blockers(self, viewport: QWidget, rects: "Sequence[QRectF]") -> bool:
        """State what a view draws over ``viewport`` that no label may touch (device
        pixels: the key of the sun map). True when that changed — the view then
        paints once more, with the labels that have room now."""
        new = tuple(QRectF(rect) for rect in rects if not rect.isEmpty())
        if self._label_blockers.get(viewport, ()) == new:
            return False
        if new:
            self._label_blockers[viewport] = new
        else:
            self._label_blockers.pop(viewport, None)
        return True

    @property
    def label_viewports_kept(self) -> int:
        """For how many viewports the label pass keeps a layout right now."""
        return self._label_pass.viewports if self._label_pass is not None else 0

    @property
    def label_blocker_viewports(self) -> int:
        """For how many viewports a view has stated blockers right now."""
        return len(self._label_blockers)

    def label_blockers(self, viewport: QWidget) -> "tuple[QRectF, ...]":
        """What ``set_label_blockers`` stated for ``viewport``."""
        return self._label_blockers.get(viewport, ())

    # Shadow management (painted shadows — no QGraphicsEffect overhead)

    @property
    def shadows_enabled(self) -> bool:
        """Whether painted shadows are shown on objects."""
        return self._shadows_enabled

    def set_shadows_enabled(self, enabled: bool) -> None:
        """Enable or disable painted shadows on all garden objects.

        Args:
            enabled: Whether shadows should be shown
        """
        self._shadows_enabled = enabled
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        for item in self.items():
            if isinstance(item, GardenItemMixin):
                item.shadows_enabled = enabled

    # Sun-study overlays on ground surfaces (#1031)

    def register_ground_overlay(self, item: QGraphicsItem) -> None:
        """Register a runtime overlay that lies ON the ground (the shadow overlay,
        the hours-of-sun fill and its contours).

        A ground surface is drawn below such an overlay (``GROUND_Z_RANGE``). A
        group paints in ONE z slot, so a surface grouped with a solid is drawn
        ABOVE the overlay; that surface then paints the overlays on itself
        (``paint_ground_overlays``) instead of losing them.
        """
        if item not in self._ground_overlays:
            self._ground_overlays.append(item)

    def unregister_ground_overlay(self, item: QGraphicsItem) -> None:
        """Forget an overlay that is being removed (``register_ground_overlay``)."""
        with contextlib.suppress(ValueError):
            self._ground_overlays.remove(item)

    def _live_ground_overlays(self) -> list[QGraphicsItem]:
        """The registered overlays still in this scene, bottom to top.

        Drops a wrapper whose C++ object a ``clear`` destroyed (the list is
        cleared there too; this is the belt-and-braces path) so painting a plan
        never touches a dead item.
        """
        live: list[QGraphicsItem] = []
        for overlay in self._ground_overlays:
            try:
                if overlay.scene() is self:
                    live.append(overlay)
            except RuntimeError:
                continue
        if len(live) != len(self._ground_overlays):
            self._ground_overlays[:] = live
        live.sort(key=lambda entry: entry.zValue())
        return live

    def paint_ground_overlays(self, item: QGraphicsItem, painter: QPainter) -> None:
        """Paint the registered ground overlays on ``item``, for a surface drawn
        ABOVE them (#1031).

        Called by the shape items in their own ``paint``. Each overlay
        is painted in its item's frame with the painter clipped to the surface's
        ``grid_cover_path``, so the shade or the sun map lands exactly where it
        would have landed had the surface stayed in the ground band. A surface
        BELOW an overlay is skipped — the overlay already paints there — and so
        is a hidden one (the shadow overlay while the sun map is shown, #794).
        """
        if item.parentItem() is None or not on_ground(item) or not _can_receive_overlay(item):
            return
        overlays = self._live_ground_overlays()
        if not overlays:
            return
        cover_path = getattr(item, "grid_cover_path", None)
        if cover_path is None:
            return
        covers = cover_path()
        if covers.isEmpty():
            return
        z = scene_item_z(item)
        try:
            scene_to_item, invertible = item.sceneTransform().inverted()
        except (RuntimeError, ValueError):
            return
        if not invertible:
            return
        for overlay in overlays:
            try:
                paint = getattr(overlay, "paint_on_ground", None)
                if paint is None or not overlay.isVisible() or z <= overlay.zValue():
                    continue
                painter.save()
                try:
                    painter.setClipPath(covers, Qt.ClipOperation.IntersectClip)
                    # overlay-local → scene → item → device (the painter already
                    # maps this item's own coordinates to the device).
                    painter.setWorldTransform(
                        overlay.sceneTransform()
                        * scene_to_item
                        * painter.worldTransform()
                    )
                    paint(painter, item)
                finally:
                    painter.restore()
            except RuntimeError:
                continue

    def refresh_ground_overlays(self, changed: QGraphicsItem | None = None) -> None:
        """Repaint every ground surface drawn above a registered overlay.

        A surface's own paint reads the overlays (#1031), so a new shade, a new
        sun map or an overlay shown/hidden must invalidate it — the overlay's own
        repaint never reaches the cached surface above it.
        """
        if not self._ground_overlays:
            return
        if changed is not None:
            if not isinstance(changed, QGraphicsItemGroup):
                if changed.parentItem() is not None and on_ground(changed):
                    changed.update()
                return
            from .items.group_item import selection_tree

            # A local or ancestor transform changes what part of the world the
            # item sees. Crossing a z band may remove shade already in its cache.
            for item in selection_tree([changed]):
                if (
                    item.parentItem() is not None
                    and not isinstance(item, QGraphicsItemGroup)
                    and on_ground(item)
                ):
                    item.update()
            return
        overlays = self._live_ground_overlays()
        if not overlays:
            return
        lowest = overlays[0].zValue()
        for item in self.items():
            if (
                item.parentItem() is not None
                and on_ground(item)
                and _can_receive_overlay(item)
                and scene_item_z(item) > lowest
            ):
                item.update()

    # Label management

    @property
    def labels_enabled(self) -> bool:
        """Whether labels are shown on objects."""
        return self._labels_enabled

    def set_labels_visible(self, visible: bool) -> None:
        """Enable or disable labels on all garden objects.

        Args:
            visible: Whether labels should be shown
        """
        self._labels_enabled = visible
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        for item in self.items():
            if isinstance(item, GardenItemMixin):
                item.set_global_labels_visible(visible)

    # Construction geometry visibility management

    @property
    def construction_visible(self) -> bool:
        """Whether construction geometry items are shown."""
        return self._construction_visible

    def set_construction_visible(self, visible: bool) -> None:
        """Show or hide all construction geometry items.

        Args:
            visible: Whether construction geometry should be shown.
        """
        self._construction_visible = visible
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        for item in self.items():
            if isinstance(item, (ConstructionLineItem, ConstructionCircleItem)):
                item.setVisible(visible)

    @property
    def spacing_circles_visible(self) -> bool:
        """Whether spacing circles are shown on plant items."""
        return self._spacing_circles_visible

    def set_spacing_circles_visible(self, visible: bool) -> None:
        """Enable or disable spacing circles on all plant items."""
        self._spacing_circles_visible = visible
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        for item in self.items():
            if isinstance(item, GardenItemMixin):
                item.spacing_circles_visible = visible

    @property
    def diagnostic_overlays_visible(self) -> bool:
        """Whether garden items paint their diagnostic decorations."""
        return self._diagnostic_overlays_visible

    @contextmanager
    def suppress_diagnostic_paint(self) -> Iterator[None]:
        """Omit diagnostics for an auxiliary render without dirtying the scene.

        The minimap paints the live scene. Scheduling item updates while it
        paints would feed its own changed subscription indefinitely (#305).
        This scope changes only the consumer's paint policy, even on failure.
        """
        visible = self._diagnostic_overlays_visible
        self._diagnostic_overlays_visible = False
        try:
            yield
        finally:
            self._diagnostic_overlays_visible = visible

    def set_diagnostic_overlays_visible(self, visible: bool) -> None:
        """Switch every item's painted diagnostic decoration on or off.

        A spacing ring, a companion ring, an antagonist or capacity badge and a
        soil or crop-rotation border are painted by the garden item they belong
        to, so there is no scene item to hide for a picture of the plan. The
        export seam (``ExportService._hide_overlay_items``) switches them off
        here instead and switches them on again afterwards. The diagnostics
        themselves are untouched: this changes what is painted, never the
        flags, the plan or its revision.
        """
        if self._diagnostic_overlays_visible == visible:
            return
        self._diagnostic_overlays_visible = visible
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        for item in self.items():
            if isinstance(item, GardenItemMixin) and item.has_diagnostic_decoration():
                item.update()

    def addItem(self, item: QGraphicsItem) -> None:
        """Add an item to the scene, applying shadow and label state.

        Also auto-unhides the item's layer if it is currently hidden, so that
        drawing on a hidden layer reveals the layer and all its items.

        Args:
            item: The graphics item to add
        """
        super().addItem(item)
        if in_plan_picture(item):
            self._paint_revision += 1
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        if isinstance(item, (ConstructionLineItem, ConstructionCircleItem)):
            item.setVisible(self._construction_visible)
            return

        if isinstance(item, GardenItemMixin):
            item.shadows_enabled = self._shadows_enabled
            item.set_global_labels_visible(self._labels_enabled)
            item.spacing_circles_visible = self._spacing_circles_visible
            self._apply_item_visibility(item)
            for child in item.childItems():
                self._apply_item_visibility(child)

            # Auto-unhide the target layer so drawing on a hidden layer reveals it
            if item.layer_id:
                layer = self.get_layer_by_id(item.layer_id)
                if layer and not layer.visible:
                    layer.visible = True
                    self._update_items_visibility()
                    self.layer_auto_unhidden.emit(item.layer_id)

        # Assign a stacking rank so new items render on top of existing
        # same-layer items, then derive z-values for the whole layer
        # (issue #338). Without this, new items default to z=0, below
        # all layer items.
        # A ``layer_id`` of ``None`` (no active layer at drop time, or a
        # bare test item) is ranked in a pseudo-layer at base z 0 — the
        # band those items always occupied — so the plant-above-bed clamp
        # still holds for them.
        #
        # NOT gated on ``isinstance(item, GardenItemMixin)`` — that would
        # silently skip ``ArcItem``/``BezierItem`` (``CurveEditMixin,
        # QGraphicsPathItem``, never a ``GardenItemMixin``) even though they
        # carry ``stack_order``/``layer_id`` and round-trip them in their own
        # ``to_dict``/``from_dict``. Use the one duck-typed eligibility
        # predicate instead (issue #338 review round 2, P0) so every ranked
        # item type is assigned a rank and refreshed the same way.
        if stacking.supports_stacking(item):
            layer_id = getattr(item, "layer_id", None)
            had_rank = getattr(item, "stack_order", None) is not None
            if not had_rank:
                item.stack_order = self._next_stack_order(layer_id)  # type: ignore[attr-defined]
            # Keep _next_stack_order's per-layer rank cache honest even for an
            # item that already had a rank when it's (re-)added (e.g.
            # DeleteItemsCommand.undo restoring several items, one of which
            # already outranks the cache's current "next" value) -- otherwise a
            # later UNranked add could be assigned a lower rank than this one
            # and sort out of order (review round 2, P2).
            #
            # Seeding an empty cache entry from just this item's own rank (as
            # an earlier revision did) is wrong when OTHER items still in the
            # layer -- untouched -- already carry a higher rank than this one:
            # e.g. a layer holding ranks 1024/2048/3072, only the 1024 item
            # removed and re-added, then an unranked add would seed the cache
            # to 1024 and hand out 2048, colliding with the untouched item
            # that already has that rank (issue #338 review round 3, P1-1).
            # Seed from the real per-layer max instead.
            rank = getattr(item, "stack_order", None)
            if rank is not None:
                cached = self._next_rank_cache.get(layer_id)
                base = (
                    self._max_existing_rank(layer_id)
                    if cached is None
                    else cached
                )
                self._next_rank_cache[layer_id] = max(base, rank)
            if not self._suspend_z_refresh:
                # A pre-ranked, relationship-bearing or ground item can change
                # the order of items already in the layer (a bed lifts its
                # children, a roof ridge sits above its owner, a ground surface
                # sorts into its own band), so it keeps the synchronous
                # derivation. A newly appended independent solid cannot: the
                # next fixed-grid value is exactly what the derivation would
                # assign it (#450).
                if (
                    had_rank
                    or self._needs_synchronous_z_refresh(item)
                    or layer_id not in self._provisional_z
                ):
                    self._refresh_layer_z(layer_id)
                    if layer_id not in self._provisional_z:
                        # An unknown layer derives nothing; seed from the base
                        # so its next add does not re-derive on every call.
                        band_base = self._layer_band_base(layer_id)
                        self._provisional_z[layer_id] = (
                            band_base if band_base is not None else 0.0
                        )
                else:
                    band_base = self._layer_band_base(layer_id)
                    step = 100.0 / stacking.Z_POSITION_SCALE
                    provisional = self._provisional_z[layer_id] + step
                    if band_base is not None and provisional > band_base + 100.0 - step:
                        # The fixed grid supports ~16.7 million ranked items
                        # per layer; past that the derivation's own cap at
                        # Z_POSITION_SCALE - 1 applies deliberately instead of
                        # letting two appends collide at the band top.
                        self._refresh_layer_z(layer_id)
                        provisional = self._provisional_z.get(
                            layer_id, band_base
                        ) + step
                        if band_base is not None:
                            provisional = min(
                                provisional, band_base + 100.0 - step
                            )
                    # This branch only takes a solid: a ground surface sorts
                    # into its own band, so it took the derivation above.
                    item.setZValue(provisional)
                    self._provisional_z[layer_id] = provisional

    def removeItem(self, item: QGraphicsItem) -> None:
        """Drop the layer's provisional-z seed before removing *item*.

        The cached seed is the derivation's top for the layer. After a
        ``removeItem`` call that top is stale: a later append would take a value
        above the one a derivation would give it (invisible, but a full
        re-derivation would then shift the layer). Popping the seed costs O(1)
        and makes the next append derive that layer once (#450 review round 2).
        ``clear()`` resets both caches itself; C++-side destruction of document
        items does not go through here.
        """
        self._provisional_z.pop(getattr(item, "layer_id", None), None)
        concerned = in_plan_picture(item)
        super().removeItem(item)
        if concerned:
            self._paint_revision += 1

    def _needs_synchronous_z_refresh(self, item: QGraphicsItem) -> bool:
        """Whether adding *item* can re-order items already in its layer.

        A plant linked to a bed, a plant INSIDE a bed it was drawn around (#629), a
        bed with children, a plant-parent that can now contain existing plants, a
        roof ridge and its owner, and any child item are all clamped by
        :func:`core.stacking.normalize_order`; their arrival changes ranks
        that already exist. A ground surface sorts into ``GROUND_Z_RANGE``
        ahead of every solid, so its band position is not the next index. A
        plain independent solid only appends.
        """
        if item.parentItem() is not None:
            return True
        if on_ground(item):
            return True
        if getattr(item, "parent_bed_id", None) is not None:
            return True
        if getattr(item, "has_children", False):
            return True
        object_type = getattr(item, "object_type", None)
        if object_type is not None:
            from open_garden_planner.core.object_types import is_plant_parent_type

            # A bed/container/trellis drawn around an existing plant captures it by
            # containment, and the clamp moves the plant above it (#629) - so its
            # arrival re-derives the layer. Only when it really captures one: a parent
            # added elsewhere only appends, and 600 childless beds added one command at
            # a time must not pay 600 full derivations.
            if is_plant_parent_type(object_type):
                return self._parent_captures_a_plant(item)
        elif isinstance(item, QGraphicsItemGroup):
            from open_garden_planner.core.object_types import is_plant_parent_type

            for child in item.childItems():
                child_type = getattr(child, "object_type", None)
                if (
                    child_type is not None
                    and is_plant_parent_type(child_type)
                    and self._parent_captures_a_plant(child)
                ):
                    return True
        if getattr(object_type, "name", "") == "ROOF_RIDGE":
            return True
        metadata = getattr(item, "metadata", None)
        return bool(isinstance(metadata, dict) and "ridge_item_id" in metadata)

    def _parent_captures_a_plant(self, parent: QGraphicsItem) -> bool:
        """Does *parent*'s outline contain a plant already in its layer (#629)?

        The condition that makes an arriving plant-parent re-derive the layer: a plant
        it captures must come above it. Asked of the plants' stable centres and the
        parent's shape (built once), with a scene-rect prefilter - so a parent added
        where no plant stands answers after a few comparisons.

        The centre is asked LAZILY, after the cheap bounding-box overlap: for a
        non-circle it builds the item's outline (8.9 ms at 16 000 vertices), and this
        runs on every plant-parent add.
        """
        from open_garden_planner.core.object_types import is_plant_type
        from open_garden_planner.ui.canvas.footprints import (
            contains_path,
            shape_contains,
            standing_point,
        )

        layer_id = getattr(parent, "layer_id", None)
        rect = parent.sceneBoundingRect()
        shape: Any = None
        for other in self.items():
            if other is parent or other.parentItem() is not None:
                continue
            object_type = getattr(other, "object_type", None)
            if object_type is None or not is_plant_type(object_type):
                continue
            if getattr(other, "layer_id", None) != layer_id:
                continue
            # The plant's centre is inside its own bounding box, so a box that misses
            # the parent's rect cannot hold a captured plant.
            if not other.sceneBoundingRect().intersects(rect):
                continue
            point = standing_point(other)
            if point is None or not rect.contains(point):
                continue
            if shape is None:
                shape = contains_path(parent)
            if shape_contains(parent, point, shape):
                return True
        return False

    def _layer_band_base(self, layer_id: UUID | None) -> float | None:
        """The bottom of *layer_id*'s z band, or None when the layer is unknown."""
        if layer_id is None:
            return 0.0
        layer = self.get_layer_by_id(layer_id)
        if layer is None:
            return None
        return float(layer.z_order * 100)

    # Constraint dimension line management

    @property
    def constraints_visible(self) -> bool:
        """Whether constraint dimension lines are shown."""
        return self._dimension_line_manager.visible

    def set_constraints_visible(self, visible: bool) -> None:
        """Show or hide constraint dimension lines.

        Args:
            visible: Whether dimension lines should be shown
        """
        self._dimension_line_manager.set_visible(visible)

    def reset_constraints(self) -> None:
        """Clear all constraints and their dimension-line visuals.

        Must be called BEFORE scene.clear() so the manager can remove its
        graphics items while the C++ objects are still alive.
        """
        from open_garden_planner.core.constraints import ConstraintGraph

        self._dimension_line_manager.clear()
        self.constraint_graph = ConstraintGraph()

    def update_dimension_lines(self) -> None:
        """Rebuild all dimension line visuals from the constraint graph.

        The lock badge is derived from a FIXED constraint, so only an item that is
        fixed NOW or still shows a badge that may need clearing is refreshed. The
        old loop called ``refresh_lock_badge`` on every item, and each call walked
        the whole constraint dict: 600 single-item commands produced 360 600
        badge refreshes on a 600-item plan (#592).
        """
        from open_garden_planner.ui.canvas.items.garden_item import PositionLockMixin

        self._dimension_line_manager.update_all()
        fixed_ids = self.constraint_graph.fixed_item_ids()
        for item in self.items():
            if not isinstance(item, PositionLockMixin):
                continue
            if (getattr(item, "item_id", None) in fixed_ids
                    or getattr(item, "_lock_badge_item", None) is not None):
                item.refresh_lock_badge()

    def project_vertex_drag(
        self,
        item: QGraphicsItem,
        vertex_index: int,
        desired_scene_pos: QPointF,
    ) -> QPointF:
        """Project a live vertex-drag target onto its constraint feasible set.

        Returns ``desired_scene_pos`` unchanged when no constraint touches this
        vertex, or when the item is not tracked as deformable (rigid items use
        a different drag path).  Otherwise builds the minimum solver state —
        all other items pinned — and delegates to
        :py:meth:`ConstraintGraph.project_to_feasible`.
        """
        from open_garden_planner.core.constraints import AnchorType
        from open_garden_planner.core.measure_snapper import get_anchor_points
        from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        if not isinstance(item, (PolygonItem, PolylineItem)):
            return desired_scene_pos
        item_id = getattr(item, "item_id", None)
        if item_id is None:
            return desired_scene_pos

        graph = self.constraint_graph
        vkey = (item_id, vertex_index)
        vertex_types = {AnchorType.CORNER, AnchorType.ENDPOINT}
        touches = any(
            (
                c.anchor_a.item_id == item_id
                and c.anchor_a.anchor_index == vertex_index
                and c.anchor_a.anchor_type in vertex_types
            )
            or (
                c.anchor_b.item_id == item_id
                and c.anchor_b.anchor_index == vertex_index
                and c.anchor_b.anchor_type in vertex_types
            )
            for c in graph.constraints.values()
        )
        if not touches:
            return desired_scene_pos

        item_positions: dict = {}
        anchor_offsets: dict = {}
        deformable_items: set = set()
        deformable_vertices: dict = {}

        for scene_item in self.items():
            if not isinstance(scene_item, GardenItemMixin):
                continue
            uid = scene_item.item_id
            pos = scene_item.pos()
            item_positions[uid] = (pos.x(), pos.y())
            for anchor in get_anchor_points(scene_item):
                anchor_offsets[(uid, anchor.anchor_type, anchor.anchor_index)] = (
                    anchor.point.x() - pos.x(),
                    anchor.point.y() - pos.y(),
                )
            if isinstance(scene_item, PolygonItem):
                polygon = scene_item.polygon()
                verts = [
                    (
                        scene_item.mapToScene(polygon.at(i)).x(),
                        scene_item.mapToScene(polygon.at(i)).y(),
                    )
                    for i in range(polygon.count())
                ]
                deformable_items.add(uid)
                deformable_vertices[uid] = verts
            elif isinstance(scene_item, PolylineItem):
                verts = [
                    (scene_item.mapToScene(pt).x(), scene_item.mapToScene(pt).y())
                    for pt in scene_item.points
                ]
                deformable_items.add(uid)
                deformable_vertices[uid] = verts

        if item_id not in deformable_vertices:
            return desired_scene_pos

        try:
            x, y = graph.project_to_feasible(
                moving_vertex=vkey,
                desired_scene_pos=(desired_scene_pos.x(), desired_scene_pos.y()),
                item_positions=item_positions,
                anchor_offsets=anchor_offsets,
                deformable_items=deformable_items,
                deformable_vertices=deformable_vertices,
            )
        except Exception:
            return desired_scene_pos
        return QPointF(x, y)

    @property
    def dimension_line_manager(self):
        """Access the dimension line manager."""
        return self._dimension_line_manager

    def apply_theme_colors(self, colors: dict[str, str]) -> None:
        """Update canvas colors from the theme palette.

        Args:
            colors: Theme color dictionary from ThemeColors
        """
        self.CANVAS_COLOR = QColor(colors.get("canvas_background", "#f5f5dc"))
        self.OUTSIDE_COLOR = QColor(colors.get("canvas_outside", "#707070"))
        self.update()

    @property
    def width_cm(self) -> float:
        """Width of the canvas in centimeters."""
        return self._width_cm

    @property
    def height_cm(self) -> float:
        """Height of the canvas in centimeters."""
        return self._height_cm

    @property
    def canvas_rect(self) -> QRectF:
        """Get the actual canvas rectangle (not the scene rect with padding)."""
        return QRectF(0, 0, self._width_cm, self._height_cm)

    def display_canvas_rect(self) -> QRectF:
        """The canvas rectangle the canvas currently shows.

        During a canvas-size dialog this is the preview size (#1315); otherwise
        it is the committed ``canvas_rect``. Only display consumers use it.
        """
        if self._preview_size_cm is not None:
            width, height = self._preview_size_cm
            return QRectF(0, 0, width, height)
        return self.canvas_rect

    def preview_canvas_size(self, width_cm: float, height_cm: float) -> None:
        """Show a candidate canvas size without changing the plan (#1315).

        The committed size (``width_cm``/``height_cm``, ``canvas_rect``,
        ``sceneRect``), the plan revision, undo stack, dirty flag, autosave and
        Agent API all keep the committed size. Only painting changes; values
        outside the shared canvas limits are ignored.
        """
        from open_garden_planner.core.plan_io import MAX_CANVAS_CM, MIN_CANVAS_CM

        try:
            width, height = float(width_cm), float(height_cm)
        except (TypeError, ValueError):
            return
        if not (math.isfinite(width) and math.isfinite(height)):
            return
        if not (
            MIN_CANVAS_CM <= width <= MAX_CANVAS_CM
            and MIN_CANVAS_CM <= height <= MAX_CANVAS_CM
        ):
            return
        if self._preview_size_cm == (width, height):
            return
        self._preview_size_cm = (width, height)
        self.note_paint_changed()
        self._repaint_canvas_sheet()

    def clear_canvas_preview(self) -> None:
        """Go back to showing the committed canvas size (#1315)."""
        if self._preview_size_cm is None:
            return
        self._preview_size_cm = None
        self.note_paint_changed()
        self._repaint_canvas_sheet()

    def _repaint_canvas_sheet(self) -> None:
        """Repaint every view without moving its transform or changing the plan."""
        self.update()
        for view in self.views():
            with contextlib.suppress(RuntimeError):
                viewport = view.viewport()
                if viewport is not None:
                    viewport.update()

    def get_command_manager(self):
        """Get the command manager for undo/redo operations."""
        return self._command_manager

    def set_command_manager(self, command_manager: Any) -> None:
        """Hand the scene its undo stack (``CanvasView`` does, once).

        Every executed, undone or redone command is a change of the plan: the
        stack's ``stack_changed`` moves the plan revision. (A cleared stack is a
        new document; ``clear()`` moves it.)
        """
        previous = self._command_manager
        if previous is command_manager:
            return
        if previous is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                previous.stack_changed.disconnect(self._restack_ground_changes)
            with contextlib.suppress(RuntimeError, TypeError):
                previous.stack_changed.disconnect(self._on_stack_changed_containment)
            with contextlib.suppress(RuntimeError, TypeError):
                previous.stack_changed.disconnect(self.note_plan_changed)
        self._command_manager = command_manager
        if command_manager is not None:
            command_manager.stack_changed.connect(self._restack_ground_changes)
            command_manager.stack_changed.connect(self._on_stack_changed_containment)
            command_manager.stack_changed.connect(self.note_plan_changed)

    @property
    def plan_revision(self) -> int:
        """Monotonic generation of announced plan content (class docstring)."""
        return self._plan_revision

    def note_plan_changed(self) -> None:
        """THE nudge: the content of the plan just changed.

        Called by the chokepoints named in the class docstring, and by every
        writer that goes round them — one that changes what an item IS (its
        geometry, its ``metadata``, its name, its colours) without a command and
        without moving it. Cheap: one integer and one signal; safe to call many
        times in one turn of the event loop (listeners coalesce). It repaints
        nothing — a writer whose change shows on the canvas still calls
        ``item.update()`` itself.

        Annotation creation and withdrawal suppress their own synchronous bumps
        with ``begin_plan_change_hold``. No hold spans user input: unrelated
        writers during inline editing reach this fast path immediately (#909).
        """
        if self._plan_change_holds:
            self._plan_change_held = True
            return
        self._plan_revision += 1
        self.plan_changed.emit(self._plan_revision)

    def begin_plan_change_hold(self) -> None:
        """Hold announcements for a synchronous placement/withdrawal scope (#909).

        Used by ``CanvasView.add_cancellable_item``: the placement's
        ``CreateItemCommand`` runs immediately (the execute-immediately
        contract every placement tool relies on). The view drops those immediate
        bumps and announces the placement separately at editor completion. Never
        keep a hold open across user input or unrelated plan writes.

        Holds nest; a commit at any level wins when the outermost releases.
        """
        self._plan_change_holds += 1

    def end_plan_change_hold(self, *, commit: bool) -> None:
        """Release a hold from :meth:`begin_plan_change_hold` (#909).

        Args:
            commit: ``True`` when the gesture became a real change: its held
                changes are announced as one plan revision. ``False`` when it
                was cancelled: a net-zero gesture leaves the revision alone.

        Releasing a hold that no longer exists is a no-op: ``clear()`` drops
        every hold when the document is replaced, and the tool's pending
        placement then dies with it.
        """
        if self._plan_change_holds <= 0:
            return
        self._plan_change_commit = self._plan_change_commit or commit
        self._plan_change_holds -= 1
        if self._plan_change_holds:
            return
        announce = self._plan_change_held and self._plan_change_commit
        self._plan_change_held = False
        self._plan_change_commit = False
        if announce:
            self.note_plan_changed()

    @property
    def paint_revision(self) -> int:
        """Moves whenever a picture of the scene may differ (class docstring)."""
        return self._paint_revision

    @pyqtSlot()
    def note_paint_changed(self) -> None:
        """Something that is kept for painting was taken from has changed (class
        docstring): it is taken again at the next paint. One integer; it
        repaints nothing — a writer whose change shows on the canvas still
        calls ``item.update()`` itself."""
        self._paint_revision += 1
        if self._clipped_spacing_ring_items:
            self._invalidate_spacing_ring_caches_for_decorations()
        else:
            with contextlib.suppress(RuntimeError):
                if self.selectedItems():
                    self._invalidate_spacing_ring_caches_for_decorations()

    def standing_covers(self) -> list[StandingCover]:
        """What stands on the plan (``collect_standing_covers``), kept until the
        paint revision moves: a paint, a pan and a zoom read it, an edit
        rebuilds it."""
        kept = self._standing_covers
        if kept is None or kept[0] != self._paint_revision:
            kept = (self._paint_revision, collect_standing_covers(self))
            self._standing_covers = kept
            self.standing_cover_builds += 1
        return kept[1]

    def annotation_covers(self) -> QPainterPath:
        """The plan-space room of text notes, kept for contour painting (#867)."""
        kept = self._annotation_covers
        if kept is None or kept[0] != self._paint_revision:
            from .items.text_item import TextItem

            covered = QPainterPath()
            covered.setFillRule(Qt.FillRule.WindingFill)
            for item in self.items():
                if isinstance(item, TextItem) and item.isVisible():
                    path = QPainterPath()
                    path.addRect(item.boundingRect())
                    covered.addPath(item.sceneTransform().map(path))
            kept = (self._paint_revision, covered)
            self._annotation_covers = kept
        return QPainterPath(kept[1])

    @pyqtSlot()
    def _invalidate_spacing_ring_caches_for_decorations(self) -> None:
        """Invalidate cached warning-ring items so they re-clip against current handles."""
        clipped = self._clipped_spacing_ring_items
        if clipped is not None:
            for item in list(clipped):
                clipped.discard(item)
                with contextlib.suppress(RuntimeError):
                    if item.scene() is self:
                        item.update()
        live = self._live_spacing_ring_items
        if not live:
            return
        try:
            selected = self.selectedItems()
        except RuntimeError:
            return
        if not selected:
            return
        views = self.views()
        if not views:
            for item in list(live):
                with contextlib.suppress(RuntimeError):
                    if item.scene() is not self or not getattr(item, "_needs_live_spacing_paint", False):
                        live.discard(item)
                    else:
                        item.update()
            return
        from .items.group_item import selection_tree

        decorations = [
            child
            for child in selection_tree(selected)
            if (
                child.isVisible()
                and child.parentItem() is not None
                and bool(child.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            )
        ]
        if not decorations:
            return
        scene_bounds = QRectF()
        for view in views:
            world = view.viewportTransform()
            inv, invertible = world.inverted()
            if not invertible:
                continue
            for child in decorations:
                box = child.deviceTransform(world).mapRect(child.boundingRect()).adjusted(-2, -2, 2, 2)
                scene_bounds = scene_bounds.united(inv.mapRect(box))
        if not scene_bounds.isEmpty():
            # Iterate the scene's warmed warning-ring set rather than querying
            # self.items(scene_bounds) inside selectionChanged / itemChange /
            # note_paint_changed, which would flush Qt's BSP index mid-mutation.
            for item in list(live):
                with contextlib.suppress(RuntimeError):
                    if item.scene() is not self or not getattr(item, "_needs_live_spacing_paint", False):
                        live.discard(item)
                    elif item.sceneBoundingRect().intersects(scene_bounds):
                        item.update()

    def invalidate_edit_decoration_covers(self) -> None:
        """Handle visibility can change without a document edit (zoom/drill-down)."""
        had_covers = self._edit_decoration_covers is not None
        self._edit_decoration_covers = None
        try:
            has_selected = bool(self.selectedItems())
        except RuntimeError:
            has_selected = False
        if had_covers or bool(self._clipped_spacing_ring_items) or has_selected:
            self._invalidate_spacing_ring_caches_for_decorations()

    def edit_decoration_covers(self, world: QTransform) -> QPainterPath:
        """Device-space selected decorations, prepared once rather than per tree.

        Normalise inverse-composition floating-point noise in the cache key;
        the paths themselves keep the full supplied transform precision.
        Cache at zero translation so ``DeviceCoordinateCache`` items with
        per-item offscreen pixmap origins share one simplified path per zoom.
        """
        pose = tuple(round(value, 12) for value in (
            world.m11(), world.m12(), world.m21(), world.m22(),
        ))
        kept = self._edit_decoration_covers
        if kept is None or kept[0] != self._paint_revision or kept[1] != pose:
            from .items.group_item import selection_tree

            world_zero = QTransform(
                world.m11(), world.m12(), world.m21(), world.m22(), 0.0, 0.0,
            )
            covered = QPainterPath()
            covered.setFillRule(Qt.FillRule.WindingFill)
            for child in selection_tree(self.selectedItems()):
                if (child.isVisible() and child.parentItem() is not None
                        and child.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations):
                    box = child.deviceTransform(world_zero).mapRect(child.boundingRect())
                    covered.addRect(box.adjusted(-2, -2, 2, 2))
            kept = (self._paint_revision, pose, covered.simplified())
            self._edit_decoration_covers = kept
        if kept[2].isEmpty():
            return QPainterPath()
        return kept[2].translated(world.dx(), world.dy())

    @property
    def guide_lines(self) -> list[GuideLine]:
        """List of persistent guide lines."""
        return self._guide_lines

    def set_guide_lines(self, guides: list[GuideLine]) -> None:
        """Replace the guide line list (used when loading a project).

        Args:
            guides: New list of guide lines.
        """
        self._guide_lines = list(guides)

    def resize_canvas(self, width_cm: float, height_cm: float) -> None:
        """Resize the canvas.

        Args:
            width_cm: New width in centimeters
            height_cm: New height in centimeters
        """
        self._width_cm = width_cm
        self._height_cm = height_cm
        self._preview_size_cm = None
        self._update_scene_rect()
        self.update()  # Trigger redraw
        self.note_plan_changed()

    def start_image_calibration(self, image_item) -> None:
        """Start inline calibration mode for an image.

        Args:
            image_item: The BackgroundImageItem to calibrate
        """
        self._calibration_mode = True
        self._calibration_image = image_item
        self._calibration_points.clear()
        self._clear_calibration_markers()

        # Notify views that calibration started
        if self.views():
            self.views()[0].set_status_message(
                QCoreApplication.translate(
                    "CanvasScene",
                    "Calibration: Click first point on the image",
                )
            )

    def _clear_calibration_markers(self) -> None:
        """Remove calibration visual markers from the scene."""
        for marker in self._calibration_markers:
            self.removeItem(marker)
        self._calibration_markers.clear()

    def add_calibration_point(self, point: QPointF) -> None:
        """Add a calibration point.

        Args:
            point: The point in scene coordinates
        """
        if not self._calibration_mode or len(self._calibration_points) >= 2:
            return

        self._calibration_points.append(point)
        self._draw_calibration_marker(point)

        if len(self._calibration_points) == 1:
            # After first point, update status
            if self.views():
                self.views()[0].set_status_message(
                    QCoreApplication.translate(
                        "CanvasScene",
                        "Calibration: Click second point on the image",
                    )
                )
        elif len(self._calibration_points) == 2:
            # After second point, draw line and show input
            self._draw_calibration_line()
            if self.views():
                self.views()[0].show_calibration_input(point)

    def _draw_calibration_marker(self, point: QPointF) -> None:
        """Draw a calibration crosshair marker at the given point.

        Args:
            point: The point in scene coordinates
        """
        pen = QPen(Qt.GlobalColor.red, 2)

        # Draw crosshair
        size = 15
        line_h = QGraphicsLineItem(point.x() - size, point.y(), point.x() + size, point.y())
        line_h.setPen(pen)
        self.addItem(line_h)
        self._calibration_markers.append(line_h)

        line_v = QGraphicsLineItem(point.x(), point.y() - size, point.x(), point.y() + size)
        line_v.setPen(pen)
        self.addItem(line_v)
        self._calibration_markers.append(line_v)


    def _draw_calibration_line(self) -> None:
        """Draw a line between the two calibration points."""
        if len(self._calibration_points) != 2:
            return

        pen = QPen(Qt.GlobalColor.red, 2, Qt.PenStyle.DashLine)
        line = QGraphicsLineItem(QLineF(self._calibration_points[0], self._calibration_points[1]))
        line.setPen(pen)
        line.setZValue(999)
        self.addItem(line)
        self._calibration_markers.append(line)

    def finish_calibration(self, distance_cm: float) -> None:
        """Complete the calibration with the entered distance.

        Args:
            distance_cm: The real-world distance in centimeters
        """
        if not self._calibration_mode or len(self._calibration_points) != 2:
            return

        # The same body the agent's calibrate_background_image runs: it works out the
        # scale from the two points and the typed distance, and is one undo step (#833).
        image = self._calibration_image
        views = self.views()
        if image is not None and views:
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.plan_setup import (
                calibrate_background_image,
                refusal_messages,
            )

            first, second = self._calibration_points
            try:
                calibrate_background_image(
                    views[0].operation_context,
                    image_id=str(image.image_id),
                    x1=first.x(),
                    y1=first.y(),
                    x2=second.x(),
                    y2=second.y(),
                    real_distance_cm=distance_cm,
                )
            except OperationRefused as refused:
                # "Unchanged" (the same scale again) finishes quietly; anything else
                # leaves the measurement open so the distance can be corrected.
                if refused.code != "unchanged":
                    views[0].set_status_message(message_for(refusal_messages(), refused))
                    return

        # Clean up calibration mode
        self.cancel_calibration()

        # Notify view
        if self.views():
            self.views()[0].set_status_message(
                QCoreApplication.translate("CanvasScene", "Calibration complete")
            )

    def cancel_calibration(self) -> None:
        """Cancel calibration mode."""
        self._calibration_mode = False
        self._calibration_image = None
        self._calibration_points.clear()
        self._clear_calibration_markers()

        if self.views():
            self.views()[0].hide_calibration_input()
            self.views()[0].set_status_message("")

    @property
    def is_calibrating(self) -> bool:
        """Whether calibration mode is active."""
        return self._calibration_mode

    # Layer Management

    @property
    def layers(self) -> list[Layer]:
        """Get all layers."""
        return self._layers

    def set_layers(self, layers: list[Layer]) -> None:
        """Set the layers list.

        Args:
            layers: New list of layers
        """
        self._layers = layers
        # Set active layer to first layer if not set or invalid
        if not self._active_layer or self._active_layer not in self._layers:
            self._active_layer = self._layers[0] if self._layers else None
        self.layers_changed.emit()
        self._update_items_visibility()

    def add_layer(self, layer: Layer) -> None:
        """Append a layer at the bottom of the order (lowest z_order).

        This is the low-level primitive used for bulk/import flows (e.g. DXF
        import) where the incoming layer order must be preserved as-is. The
        user-facing "Add Layer" action does NOT use this — it inserts at the top
        of the order via LayersPanel (see FR-LAYER-08 / issue #201).

        Args:
            layer: Layer to add
        """
        self._layers.append(layer)
        self.layers_changed.emit()

    def get_layer_replacement(self, layer_id: UUID) -> Layer | None:
        """Return the sibling layer used when ``layer_id`` is removed.

        The replacement rule is shared by the GUI primitive and the undoable
        delete command: deleting a non-bottom layer uses the top layer;
        deleting the top layer uses the next layer. ``None`` means that the
        requested layer is absent or is the only remaining layer.
        """
        for index, layer in enumerate(self._layers):
            if layer.id != layer_id:
                continue
            if len(self._layers) <= 1:
                return None
            return self._layers[0] if index > 0 else self._layers[1]
        return None

    def remove_layer(self, layer_id: UUID) -> bool:
        """Remove a layer by ID.

        Args:
            layer_id: ID of layer to remove

        Returns:
            True if layer was removed, False if not found
        """
        for i, layer in enumerate(self._layers):
            if layer.id == layer_id:
                # Don't allow removing the last layer
                if len(self._layers) <= 1:
                    return False
                # Move items from this layer to another layer. The replacement
                # is protected by the same invariant as DeleteLayerCommand.
                replacement_layer = self.get_layer_replacement(layer_id)
                if replacement_layer is None or replacement_layer.locked:
                    return False
                self._move_items_to_layer(layer_id, replacement_layer.id)
                # Remove the layer
                del self._layers[i]
                # Update active layer if needed
                if self._active_layer and self._active_layer.id == layer_id:
                    self._active_layer = replacement_layer
                    self.active_layer_changed.emit(self._active_layer)
                self.layers_changed.emit()
                return True
        return False

    def _move_items_to_layer(self, from_layer_id: UUID, to_layer_id: UUID) -> None:
        """Move all items from one layer to another.

        Args:
            from_layer_id: Source layer ID
            to_layer_id: Destination layer ID
        """
        for item in self.items():
            if hasattr(item, 'layer_id') and item.layer_id == from_layer_id:
                item.layer_id = to_layer_id

    def reorder_layers(self, new_order: list[Layer]) -> None:
        """Reorder layers.

        Args:
            new_order: New layer order (first in list = top, last = bottom)
        """
        self._layers = new_order
        # Update z_order values based on new position
        # Reverse order: first item in list gets highest z_order (on top)
        for i, layer in enumerate(self._layers):
            layer.z_order = len(self._layers) - 1 - i
        self.layers_changed.emit()
        self._update_items_z_order()

    def _max_existing_rank(self, layer_id: UUID | None) -> int:
        """The highest ``stack_order`` currently used in *layer_id*, or 0.

        One O(n) walk of the scene, run only when the per-layer rank cache is
        empty (the first unranked add after a derivation, a rank writer or a
        bulk scope); :meth:`_next_stack_order` then serves every further add.
        """
        existing = [
            item.stack_order
            for item in self.items()
            if item.parentItem() is None
            and getattr(item, "layer_id", None) == layer_id
            and getattr(item, "stack_order", None) is not None
        ]
        return max(existing) if existing else 0

    def _next_stack_order(self, layer_id: UUID | None) -> int:
        """Smallest never-used rank above every existing top-level item in
        *layer_id* (issue #338). Returns ``STACK_STEP`` for an empty layer.

        The per-layer "next rank" is cached in ``self._next_rank_cache``
        instead of re-walking ``self.items()`` (:meth:`_max_existing_rank`)
        on every single unranked add: that O(n) walk per item made loading N
        legacy (no ``stack_order`` key) objects from an old file O(n^2)
        (review round 2, P2 performance finding) and made a loop of 2 000
        ``addItem`` calls quadratic (#450). The cache is seeded once per layer
        from one O(n) walk on first use, then bumped by ``STACK_STEP`` on
        every further call; it is cleared when the deferred refresh runs and
        at the start of every new (non-nested) suspended scope.
        :meth:`addItem` also keeps the cache honest against an item that
        already had a rank when it's re-added (e.g. ``DeleteItemsCommand.undo``)
        — see the comment there — so ranked and unranked adds can interleave
        without a later unranked item getting assigned a lower rank than an
        already-ranked item added earlier.
        """
        cached = self._next_rank_cache.get(layer_id)
        base = cached if cached is not None else self._max_existing_rank(layer_id)
        next_rank = base + stacking.STACK_STEP
        self._next_rank_cache[layer_id] = next_rank
        return next_rank

    @contextmanager
    def suspend_z_refresh(self, *, renumber: bool = False) -> Iterator[None]:
        """Suspend the per-``addItem`` z-refresh for a batch of adds (issue #338).

        Wrap a loop of ``scene.addItem(...)`` calls in
        ``with scene.suspend_z_refresh(): ...`` so each add only assigns a
        ``stack_order`` rank (as usual, for an item that doesn't have one
        yet) without doing a full per-layer z recompute; one full refresh
        runs once at the end instead of once per item — even if the loop
        raises partway through, since the refresh runs in a ``finally``.
        Used both by the bulk re-add paths that re-insert several items in
        one command (``CreateItemsCommand.execute``, ``DeleteItemsCommand.undo``,
        ``MirrorItemsCommand.execute``/``undo``, ...) and by
        ``ProjectManager.load``'s item-creation loop (``renumber=True``,
        below) — so loading N items does one z-refresh pass instead of N,
        exception-safely (review round 2, P1-1).

        ``renumber=True`` additionally renumbers every layer's items (in
        their current normalized order) to clean ``STACK_STEP`` multiples
        before the refresh. This is for the file-load path only — it is
        what gives a file saved without ``stack_order`` keys (an older app
        version) honest, evenly-spaced ranks the first time the current app
        loads it. Every other bulk re-add path must NOT renumber, since that
        would silently overwrite the exact ranks a command's undo/redo
        snapshot depends on being restored unchanged.

        Nests safely: an inner suspend inside an already-suspended scope is
        a no-op (the outer scope still does the one refresh on exit).
        """
        already_suspended = self._suspend_z_refresh
        self._suspend_z_refresh = True
        if not already_suspended:
            # Fresh (non-nested) scope: the one refresh on exit covers every
            # layer, so a pending deferred refresh (and the per-layer rank
            # cache -- see _next_stack_order()) starts over.
            self._next_rank_cache = {}
            self._provisional_z = {}
        try:
            yield
        finally:
            if not already_suspended:
                self._end_suspend_z_refresh(renumber=renumber)

    def _end_suspend_z_refresh(self, *, renumber: bool) -> None:
        """Resume z-refresh and run the one deferred refresh (issue #338).

        Shared tail for :meth:`suspend_z_refresh`, always run from its
        ``finally`` block.
        """
        self._suspend_z_refresh = False
        self._next_rank_cache = {}
        self._provisional_z = {}
        if renumber:
            for layer_id in self._stacking_layer_ids():
                order = self._normalized_layer_order(layer_id)
                for i, item in enumerate(order):
                    if hasattr(item, "stack_order"):
                        item.stack_order = (i + 1) * stacking.STACK_STEP
        self._update_items_z_order()

    def _stacking_layer_ids(self) -> list[UUID | None]:
        """Every layer id that can carry ranked items: the real layers plus
        the ``None`` pseudo-layer for items that have no layer (issue #338).
        """
        return [layer.id for layer in self._layers] + [None]

    @staticmethod
    def _stack_identity(item: QGraphicsItem) -> object:
        """Stable identity used as ``StackEntry.item_id`` (issue #338).

        The item's UUID when it has one (``item_id``), else Python object
        identity. Any other ``layer_id`` carrier (e.g. a bare
        ``QGraphicsItem`` in a test double) degrades gracefully this way: it
        has no ``item_id``, so it falls back to its object identity, and no
        ``_parent_bed_id``/ROOF_RIDGE metadata, so it never participates in
        the parent/child clamp.
        """
        return getattr(item, "item_id", None) or id(item)

    def _layer_top_level_items(self, layer_id: UUID | None) -> list[QGraphicsItem]:
        """Top-level items of one layer, in raw rank order (issue #338).

        Sort key: ``(stack_order is None, stack_order, current bottom-to-top
        scene index)`` — an unranked item sorts to the top of the layer's
        band; ranked items sort by rank; ties fall back to the scene's
        current stacking so the result is stable. This is NOT yet passed
        through :func:`core.stacking.normalize_order` — see
        :meth:`_normalized_layer_order` and :meth:`_stack_entries`.

        Requires :func:`core.stacking.supports_stacking` — the same
        eligibility predicate :meth:`addItem` uses to decide whether an item
        participates in ranking at all. Without it, ``layer_id=None`` would
        match every top-level item that simply lacks a ``layer_id``
        attribute — the overlay items (dimension lines, measure/constraint
        previews, highlights, offset preview) — and a z-refresh of the
        ``None`` pseudo-layer would sweep them into band ``[0, 100)``,
        destroying their much higher fixed z-values (900-9999) (issue #338
        P0-1).
        """
        bottom_to_top = list(reversed(self.items()))
        scene_index = {id(item): i for i, item in enumerate(bottom_to_top)}

        candidates = [
            item
            for item in bottom_to_top
            if item.parentItem() is None
            and stacking.supports_stacking(item)
            and getattr(item, "layer_id", None) == layer_id
        ]

        def _sort_key(item: QGraphicsItem) -> tuple[bool, int, int]:
            rank = getattr(item, "stack_order", None)
            return (rank is None, rank or 0, scene_index[id(item)])

        candidates.sort(key=_sort_key)
        return candidates

    def _stack_entries(
        self,
        candidates: list[QGraphicsItem],
    ) -> list[stacking.StackEntry]:
        """Build one BAND's raw (not-yet-normalized) ``StackEntry`` list (issue #338).

        This is the ONE place that derives ``StackEntry.parent_id``/``rect``
        from live Qt items — used by both :meth:`_normalized_layer_order`
        (for the z-value refresh) and
        ``ui.canvas.arrange.build_arrange_command`` (through :meth:`_band_entries`).
        There must be exactly one way to build entries.

        *candidates* is required, and is always one band's top-level items from
        :meth:`_layer_top_level_items` via :meth:`_band_entries`: a reader of a layer's
        stacking order goes through :meth:`_normalized_layer_order` or
        :meth:`_band_entries`, never through this method on a whole layer (that
        disagreed with the drawing, PR #584 — the ground band would leak into the
        clamp's parent set). It used to be optional, for a caller that computed the
        list itself; no such caller exists.
        """
        from open_garden_planner.core.object_types import (
            ObjectType,
            is_plant_parent_type,
            is_plant_type,
        )

        from .items.group_item import selection_tree

        items_by_id: dict[object, QGraphicsItem] = {}
        bounds = {id(item): item.sceneBoundingRect() for item in candidates}
        plant_parents: list[tuple[QRectF, QGraphicsItem]] = []
        for item in candidates:
            items_by_id[self._stack_identity(item)] = item
            item_type = getattr(item, "object_type", None)
            if item_type is not None and is_plant_parent_type(item_type):
                plant_parents.append((bounds[id(item)], item))
            elif isinstance(item, QGraphicsItemGroup):
                for child in selection_tree([item])[1:]:
                    child_id = getattr(child, "item_id", None)
                    if child_id is not None:
                        items_by_id[child_id] = item
                    child_type = getattr(child, "object_type", None)
                    if child_type is not None and is_plant_parent_type(child_type):
                        plant_parents.append((child.sceneBoundingRect(), child))
        shapes: dict[int, Any] = {}

        entries: list[stacking.StackEntry] = []
        for item in candidates:
            parent: QGraphicsItem | None = None
            object_type = getattr(item, "object_type", None)
            if object_type is not None and is_plant_type(object_type):
                parent = self._derived_plant_parent(
                    item, None, items_by_id, plant_parents, shapes
                )
            elif (
                object_type == ObjectType.ROOF_RIDGE
                and hasattr(item, "get_metadata")
            ):
                owner_id_str = item.get_metadata("owner_polygon_id")
                if owner_id_str:
                    owner_uuid: UUID | None
                    try:
                        owner_uuid = UUID(owner_id_str)
                    except (ValueError, TypeError):
                        owner_uuid = None
                    if owner_uuid is not None:
                        parent = items_by_id.get(owner_uuid)
            rect = bounds[id(item)]
            entries.append(
                stacking.StackEntry(
                    item_id=self._stack_identity(item),
                    parent_id=None if parent is None else self._stack_identity(parent),
                    rect=(rect.x(), rect.y(), rect.width(), rect.height()),
                )
            )
        return entries

    def _derived_plant_parent(
        self,
        plant: QGraphicsItem,
        point: QPointF | None,
        items_by_id: dict[object, QGraphicsItem],
        plant_parents: list[tuple[QRectF, QGraphicsItem]],
        shapes: dict[int, Any],
    ) -> QGraphicsItem | None:
        """The parent the z DERIVATION puts *plant* above, or None (#629).

        The LINK wins when ``parent_bed_id`` names an item of the same band (the
        shipped clamp — a plant created inside a bed), else the SMALLEST plant-parent
        whose outline contains *point* (a bed drawn around a standing plant makes no
        link, #443; before this the plant stayed under it — visible in 3D, gone in
        2D, its sun badge with it).

        ONE answer for the derivation (:meth:`_stack_entries`) and for the per-command
        check (:meth:`_restack_plant_containment`): the check compares the plant's z
        against this parent's, so it cannot drift from what it checks.

        Asked of the plant's STABLE centre (``footprints.standing_point``) and the
        app's one containment predicate (``footprints.shape_contains``), which is what
        the lift and the sun estimate ask. The caller passes each parent with its
        scene rect and a *shapes* cache — a scan asks every parent about every plant,
        and Qt rebuilds an item's shape on every ``contains``
        (``ItemLookup.shape_of`` has the same reason; without the cache the adversarial
        200-plant plan cost 1 661 ms at 1 200 vertices, against 133 ms with it). A
        plant outside every parent is the common case and costs one rect comparison
        each.
        """
        from open_garden_planner.ui.canvas.footprints import (
            contains_path,
            shape_contains,
            standing_point,
        )

        parent_bed_id = getattr(plant, "_parent_bed_id", None)
        if parent_bed_id is not None:
            linked = items_by_id.get(parent_bed_id)
            if linked is not None:
                return linked
        if point is None:
            point = standing_point(plant)
        if point is None:
            return None
        best: QGraphicsItem | None = None
        best_area = float("inf")
        for rect, parent in plant_parents:
            if not rect.contains(point):
                continue
            key = id(parent)
            shape = shapes.get(key)
            if shape is None:
                shape = shapes[key] = contains_path(parent)
            if not shape_contains(parent, point, shape):
                continue
            box = parent.boundingRect()
            area = box.width() * box.height()
            if area < best_area:
                best, best_area = parent, area
        if best is not None and best.parentItem() is not None:
            return items_by_id.get(self._stack_identity(best.topLevelItem()))
        return best

    def _band_entries(
        self,
        layer_id: UUID | None,
        candidates: list[QGraphicsItem] | None = None,
    ) -> list[tuple[list[QGraphicsItem], list[stacking.StackEntry]]]:
        """One layer's two bands, ground surfaces first (``on_ground``): each band's
        top-level items in raw rank order and their raw ``StackEntry`` list.

        The ONE split both orders are built from — the drawing
        (:meth:`_normalized_layer_order`) and arrange
        (``ui/canvas/arrange.build_arrange_command``) — so the two cannot disagree:
        a ground surface is drawn under every other item whatever its rank, so a rank
        orders an item only among its own band, and the derive-only clamp acts inside
        a band (a plant on an in-ground bed is above it by the band; review round 2 of
        the owner's manual pass found arrange and drawing apart exactly there).
        """
        if candidates is None:
            candidates = self._layer_top_level_items(layer_id)
        bands = []
        for ground in (True, False):
            members = [item for item in candidates if on_ground(item) is ground]
            bands.append((members, self._stack_entries(members)))
        return bands

    def _normalized_layer_order(self, layer_id: UUID | None) -> list[QGraphicsItem]:
        """Bottom-to-top order for one layer's top-level items (issue #338).

        For each band of :meth:`_band_entries` — the ground surfaces first — passes
        the raw rank-ordered :class:`~core.stacking.StackEntry` list through
        :func:`core.stacking.normalize_order` (which moves every plant to
        immediately above its parent bed and every ROOF_RIDGE to immediately
        above its owner polygon, only when that parent is in the same band of
        this same layer — the derive-only clamp), then maps the normalized
        entries back to live items.
        """
        order: list[QGraphicsItem] = []
        for members, entries in self._band_entries(layer_id):
            items_by_id = {self._stack_identity(item): item for item in members}
            order.extend(items_by_id[entry.item_id] for entry in stacking.normalize_order(entries))
        return order

    def _refresh_layer_z(self, layer_id: UUID | None) -> None:
        """Set every top-level item in *layer_id* to a derived z-value,
        strictly inside that layer's ``[z_order*100, z_order*100+100)``
        band, per its normalized bottom-to-top position (issue #338).

        ``layer_id=None`` is the pseudo-layer of items without a layer; its
        band is base 0 (where such items always rendered). An id that no
        longer resolves to a layer is left untouched.

        A ground surface (``on_ground``) takes that value moved into
        ``GROUND_Z_RANGE`` (``ground_z``): under the sun study's overlays, in
        the same order among the ground surfaces of every layer.
        """
        if layer_id is None:
            base = 0
        else:
            layer = self.get_layer_by_id(layer_id)
            if layer is None:
                return
            base = layer.z_order * 100
        order = self._normalized_layer_order(layer_id)
        n = len(order)
        self._provisional_z.pop(layer_id, None)
        if n == 0:
            self._provisional_z[layer_id] = float(base)
            return
        # The provisional cache is seeded with the TOP of the band-space order
        # (not the highest zValue): a ground surface's zValue lives in
        # GROUND_Z_RANGE, and a layer of ground surfaces alone must not seed the
        # next in-band value from a negative number.
        top = float(base)
        for i, item in enumerate(order):
            position = min(i + 1, stacking.Z_POSITION_SCALE - 1)
            top = base + 100 * position / stacking.Z_POSITION_SCALE
            item.setZValue(ground_z(top) if on_ground(item) else top)
        self._provisional_z[layer_id] = top

    def _update_items_z_order(self) -> None:
        """Refresh the derived z-value of every item in every layer.

        A full re-derivation also invalidates the per-layer rank cache and any
        provisional values: a sweep caller (arrange, move-to-layer, add/delete/
        reorder layers, and the flatten direction of group/ungroup) may have
        moved items above what the cache recorded, so the next ``addItem`` must
        reseed from this derivation's own top for the layer again (#450). The
        group-forming direction relies on ``addItem``'s append, and relinking
        refreshes one layer (``_refresh_layer_z``, or this sweep when the item
        has no layer), which reseeds that layer's entry.
        """
        self._next_rank_cache = {}
        self._provisional_z = {}
        for layer_id in self._stacking_layer_ids():
            self._refresh_layer_z(layer_id)

    def _restack_ground_changes(self) -> None:
        """A command may have made an item a ground surface or a solid (a type
        changed, a group made or broken, a height set): restack each layer whose
        items' bands no longer say what they are. Runs after every executed, undone
        or redone command (``set_command_manager``) — every writer of a type, a group
        or a height in the app commits through one; O(items), about 1 ms on 500
        items, and it restacks nothing when nothing moved between the bands.

        A command that cannot reclassify anything says so with
        ``Command.changes_ground_band = False`` (#592), and the O(items) scan is
        skipped: an agent or a user adding one item per command used to pay
        O(items) per command for a classification that could not have changed.
        The base default is True, so an unclassified command keeps the old,
        safe scan.
        """
        command = getattr(self._command_manager, "last_command", None)
        if command is not None and not getattr(command, "changes_ground_band", True):
            return
        stale = {
            getattr(item, "layer_id", None)
            for item in self.items()
            if item.parentItem() is None
            and stacking.supports_stacking(item)
            and self._ground_band_is_stale(item)
        }
        for layer_id in stale:
            self._refresh_layer_z(layer_id)

    def _on_stack_changed_containment(self) -> None:
        """`stack_changed` slot: restack for a command that can change containment.

        Adds and deletes declare `Command.changes_containment = False`: a
        plant-parent's arrival is derived synchronously by `addItem` and a new plant
        already lands on top, so the O(items) scan would buy nothing (#629).
        """
        command = getattr(self._command_manager, "last_command", None)
        if command is not None and not getattr(command, "changes_containment", True):
            return
        self._restack_plant_containment()

    def _restack_plant_containment(self) -> None:
        """Restack a layer where the drawing disagrees with the plant clamp (#629).

        The geometric clamp is derived on ADD (``_needs_synchronous_z_refresh``) and
        on arrange, but a command can also create the condition: a bed RESIZED or
        MOVED around a standing plant, a vertex edit that swallows it, or a plant
        dragged into a bed. This runs after every executed/undone/redone command — NOT
        gated by ``changes_ground_band`` (#592), because the commands that change
        containment (move/resize/rotate/vertex) are exactly the ones that set it False.

        The test is the derivation's own answer compared with the drawing: for each
        plant, ``_derived_plant_parent`` (the link, else the smallest parent whose
        outline contains its stable centre) must not be ABOVE it. One O(items) pass,
        no geometry for a layer whose plants are linked to a parent **of their own
        band** (the band-local index cannot resolve a link into the ground band, and
        then the centre is asked as for any unlinked plant), and only a layer that
        disagrees is re-derived (once). The parents' shapes are cached for the pass (a
        scan asks every parent about every plant — without the cache it rebuilt each
        one per pair, measured 1 661 ms at 1 200 vertices); at 200 plants under 50
        concave beds this is tens of milliseconds, and a realistic 300-plant garden
        2 ms.

        The plant's stable centre is asked LAZILY — only for a plant that gets past the
        per-layer z test — because ``standing_point`` builds the item's outline for a
        non-circle (8.9 ms for a 16 000-vertex polygon, and a polygon can be typed as a
        tree in two clicks).
        """
        from open_garden_planner.core.object_types import (
            is_plant_parent_type,
            is_plant_type,
        )

        from .items.group_item import selection_tree

        items_by_layer: dict[Any, dict[object, QGraphicsItem]] = {}
        parents_by_layer: dict[Any, list[tuple[QRectF, QGraphicsItem]]] = {}
        top_parent_z: dict[Any, float] = {}
        plants: list[QGraphicsItem] = []
        for item in self.items():
            if item.parentItem() is not None:
                continue
            # The clamp acts inside ONE band: a plant is a solid, so a ground surface
            # (an in-ground bed) lies under it by the band, not by the clamp — asking
            # about it would re-derive forever and never change anything.
            if on_ground(item) or not stacking.supports_stacking(item):
                continue
            layer_id = getattr(item, "layer_id", None)
            # Every band item, as `_stack_entries` indexes them: the link lookup below
            # must resolve exactly what the derivation resolves.
            layer_map = items_by_layer.setdefault(layer_id, {})
            layer_map[self._stack_identity(item)] = item
            if isinstance(item, QGraphicsItemGroup):
                for child in selection_tree([item])[1:]:
                    child_id = getattr(child, "item_id", None)
                    if child_id is not None:
                        layer_map[child_id] = item
                    child_type = getattr(child, "object_type", None)
                    if child_type is not None and is_plant_parent_type(child_type):
                        parents_by_layer.setdefault(layer_id, []).append(
                            (child.sceneBoundingRect(), child)
                        )
                        top_parent_z[layer_id] = max(
                            top_parent_z.get(layer_id, float("-inf")), item.zValue()
                        )
            object_type = getattr(item, "object_type", None)
            if object_type is None:
                continue
            if is_plant_type(object_type):
                plants.append(item)
            elif is_plant_parent_type(object_type):
                parents_by_layer.setdefault(layer_id, []).append(
                    (item.sceneBoundingRect(), item)
                )
                top_parent_z[layer_id] = max(
                    top_parent_z.get(layer_id, float("-inf")), item.zValue()
                )
        if not parents_by_layer or not plants:
            return

        shapes: dict[int, Any] = {}
        stale: set[Any] = set()
        for plant in plants:
            layer_id = getattr(plant, "layer_id", None)
            if layer_id in stale:
                continue
            parents = parents_by_layer.get(layer_id)
            if not parents:
                continue
            # A layer whose highest parent is below this plant cannot have anything to
            # fix: the derived parent would have to be above it to hide it. This is
            # what keeps a garden whose plants are planted above its beds at one
            # comparison per plant, with no geometry.
            if top_parent_z[layer_id] <= plant.zValue():
                continue
            parent = self._derived_plant_parent(
                plant, None, items_by_layer[layer_id], parents, shapes
            )
            if parent is not None and parent.zValue() > plant.zValue():
                stale.add(layer_id)
        for layer_id in stale:
            self._refresh_layer_z(layer_id)

    @staticmethod
    def _ground_band_is_stale(item: QGraphicsItem) -> bool:
        """Whether *item*'s z band disagrees with what it now is (#592).

        Extracted so a test can count the classification work itself: a check
        that runs while the scan is skipped is a check that did not happen.
        """
        low, high = GROUND_Z_RANGE
        return (low < item.zValue() < high) != on_ground(item)

    def get_layer_by_id(self, layer_id: UUID) -> Layer | None:
        """Get a layer by its ID.

        Args:
            layer_id: Layer ID to find

        Returns:
            Layer if found, None otherwise
        """
        for layer in self._layers:
            if layer.id == layer_id:
                return layer
        return None

    def is_layer_locked(self, layer_id: UUID | None) -> bool:
        """Return whether ``layer_id`` refers to a locked layer (#1128)."""
        if layer_id is None:
            return False
        layer = self.get_layer_by_id(layer_id)
        return bool(layer is not None and layer.locked)

    @property
    def active_layer(self) -> Layer | None:
        """Get the active layer."""
        return self._active_layer

    def set_active_layer(self, layer: Layer | None) -> None:
        """Set the active layer.

        Args:
            layer: Layer to set as active
        """
        if layer != self._active_layer:
            self._active_layer = layer
            self.active_layer_changed.emit(layer)

    @property
    def plan_date(self) -> date | None:
        """Read the shared clock; standalone scenes need no timeline."""
        return self._plan_clock.plan_date if self._plan_clock is not None else None

    @property
    def drawn_plan_date(self) -> date | None:
        """The date plants are drawn for, and their bounding rects with them. It follows
        ``plan_date`` in ``refresh_timeline``, not when the clock moves: Qt must hear about a new
        rect while the old one still stands (PF-CAN-43)."""
        return self._painted_plan_date or self.plan_date

    def bind_plan_clock(self, clock: SimClock) -> None:
        self._plan_clock = clock
        self.refresh_timeline()

    def set_plant_location(self, location: object) -> None:
        """A new hemisphere or frost window can change a sprite on the same day."""
        self.plant_location = location
        self.plant_location_revision += 1
        for item in self.items():
            if is_plant_type(getattr(item, "object_type", None)):
                item.update()

    def is_present(self, item: QGraphicsItem) -> bool:
        """Whether the item participates at the current time and roof style."""
        if isinstance(item, QGraphicsItemGroup):
            members = [child for child in item.childItems() if hasattr(child, "item_id")]
            return not members or any(self.is_present(child) for child in members)
        kind = getattr(item, "object_type", None)
        if kind == ObjectType.ROOF_RIDGE:
            owner = getattr(item, "_find_owner_polygon", lambda: None)()
            return ridge_cap_is_active(owner)
        return not is_plant_type(kind) or plant_present(
            getattr(item, "metadata", None), self.plan_date)

    def refresh_timeline(self) -> None:
        """Apply the current date after edits/undo/load without changing history."""
        from open_garden_planner.ui.canvas.footprints import plant_canopy_radius_cm
        from open_garden_planner.ui.canvas.items.circle_item import CircleItem

        day = self.plan_date
        prev_day = self._painted_plan_date
        if day != prev_day:
            plants = [item for item in self.items()
                      if is_plant_type(getattr(item, "object_type", None))]
            if prev_day is None or not self.is_animating_timeline:
                changed_plants = plants
                unchanged_plants: list[Any] = []
            else:
                changed_plants = []
                unchanged_plants = []
                for item in plants:
                    if plant_canopy_radius_cm(item, prev_day) != plant_canopy_radius_cm(item, day):
                        changed_plants.append(item)
                    else:
                        unchanged_plants.append(item)
            # Before the rects move: Qt's index takes an item out of the leaves of the rect it has
            # NOW, and any leaf left behind dangles once the item is gone (PF-CAN-43)
            for item in changed_plants:
                item.prepareGeometryChange()
            self._painted_plan_date = day
            for item in changed_plants:
                if isinstance(item, CircleItem) and item.isSelected():
                    item.refresh_growth_visuals()
            for item in unchanged_plants:
                if getattr(item, "_cached_bounding_rect", None) is not None:
                    item._cached_bounding_rect_date = day
                if isinstance(item, CircleItem):
                    item.refresh_plant_season()
                else:
                    item.update()
            for item in changed_plants:
                item.update()
        # Presence is a view of the clock, not a plan edit. In particular its
        # ItemVisibleHasChanged notices must not bypass the 3D controller's
        # throttled date-regrowth path. Other item changes keep announcing edits.
        previous = getattr(self, "_applying_timeline_visibility", False)
        self._applying_timeline_visibility = True
        try:
            self._update_items_visibility()
        finally:
            self._applying_timeline_visibility = previous
        # ... but which plants stand on the plan, and how large, is what the
        # grid's cut-out and the labels are kept from.
        self.note_paint_changed()
        self.timeline_changed.emit()

    def _apply_item_visibility(self, item: QGraphicsItem) -> None:
        if not hasattr(item, "layer_id"):
            return
        # A group is the layered unit: a member follows its ancestor group's
        # layer even while its own saved ``layer_id`` still names the layer it
        # was drawn on. Without this, moving a group to another layer and
        # hiding the old one hid the members one by one while the group and
        # its derived ridge stayed visible (manual test 2.7 of PR #713).
        layer_id = item.layer_id
        parent = item.parentItem()
        while parent is not None:
            parent_layer = getattr(parent, "layer_id", None)
            if parent_layer:
                layer_id = parent_layer
            parent = parent.parentItem()
        kind = getattr(item, "object_type", None)
        is_ridge = kind == ObjectType.ROOF_RIDGE
        # A roof cap follows the owner's group (issue #741) and only participates
        # in the canvas while its stored ridge is the roof's visible axis (#946).
        if is_ridge:
            owner = getattr(item, "_find_owner_polygon", lambda: None)()
            present = ridge_cap_is_active(owner)
            if owner is not None:
                owner_parent = owner.parentItem()
                while owner_parent is not None:
                    pl = getattr(owner_parent, "layer_id", None)
                    if pl:
                        layer_id = pl
                    owner_parent = owner_parent.parentItem()
        else:
            present = self.is_present(item)
        layer = self.get_layer_by_id(layer_id) if layer_id else None
        if is_ridge or layer is not None or isinstance(item, QGraphicsItemGroup) or is_plant_type(kind):
            item.setVisible(present and (layer is None or layer.visible))
        if layer is not None and item.group() is None:
            # A group's opacity is inherited by its members; setting the same
            # opacity on both would square it (0.5 -> 0.25).
            item.setOpacity(layer.opacity)
        if (layer is not None or is_ridge) and item.group() is None:
            editable = (not is_ridge or present) and (layer is None or not layer.locked)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, editable)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, editable)

    def _update_items_visibility(self) -> None:
        """Combine layer and plant-date visibility; construction has its own toggle."""
        for item in self.items():
            self._apply_item_visibility(item)

    def update_layer_visibility(self, layer_id: UUID, visible: bool) -> None:
        """Update visibility of a layer and its items.

        Args:
            layer_id: Layer ID
            visible: New visibility state
        """
        layer = self.get_layer_by_id(layer_id)
        if layer:
            layer.visible = visible
            self._update_items_visibility()
            self.layers_changed.emit()

    def update_layer_lock(self, layer_id: UUID, locked: bool) -> None:
        """Update lock state of a layer and its items.

        Args:
            layer_id: Layer ID
            locked: New lock state
        """
        layer = self.get_layer_by_id(layer_id)
        if layer:
            layer.locked = locked
            self._update_items_visibility()
            self.layers_changed.emit()

    def update_layer_opacity(self, layer_id: UUID, opacity: float) -> None:
        """Update opacity of a layer and its items.

        Args:
            layer_id: Layer ID
            opacity: New opacity (0.0 to 1.0)
        """
        layer = self.get_layer_by_id(layer_id)
        if layer:
            self._apply_layer_opacity(layer, opacity)
            self.layers_changed.emit()

    def preview_layer_opacity(self, layer_id: UUID, opacity: float) -> None:
        """Live, NON-undoable opacity preview during slider drags.

        Same mutation as :meth:`update_layer_opacity` but does NOT emit
        ``layers_changed``, so the layers panel is not rebuilt on every slider
        tick. The final value is committed as one undoable
        ``SetLayerPropertyCommand`` on slider release.

        Args:
            layer_id: Layer ID
            opacity: Preview opacity (0.0 to 1.0)
        """
        layer = self.get_layer_by_id(layer_id)
        if layer:
            self._apply_layer_opacity(layer, opacity)

    def _apply_layer_opacity(self, layer: Layer, opacity: float) -> None:
        was_opaque = layer.opacity == 1.0
        layer.opacity = max(0.0, min(1.0, opacity))
        self._update_items_visibility()
        if was_opaque != (layer.opacity == 1.0):
            # The group can now be in a different band. A child's cache may
            # still contain the shade it received in the old band.
            self._refresh_layer_z(layer.id)
            for item in self.items():
                if (
                    item.parentItem() is not None
                    and getattr(item, "layer_id", None) == layer.id
                    and on_ground(item)
                ):
                    item.update()
            self.note_paint_changed()

    # ── Compare overlay (US-10.7) ─────────────────────────────────────────

    @property
    def compare_overlay_visible(self) -> bool:
        """Whether the previous-season compare overlay is shown."""
        return self._compare_overlay_visible

    def set_compare_overlay(self, objects: list[dict[str, Any]]) -> None:
        """Replace the compare overlay with ghosted plant items from objects.

        Only circle-type objects (plants) are shown in the overlay.
        Existing overlay items are removed first.

        Args:
            objects: List of serialized object dicts from a season file
        """
        self.clear_compare_overlay()

        from open_garden_planner.core.object_types import ObjectType, get_translated_display_name
        from open_garden_planner.core.plant_renderer import is_plant_type

        for obj in objects:
            if obj.get("type") != "circle":
                continue
            obj_type_name = obj.get("object_type")
            try:
                obj_type = ObjectType[obj_type_name] if obj_type_name else None
            except KeyError:
                obj_type = None
            if not is_plant_type(obj_type):
                continue

            cx = obj.get("center_x", 0.0)
            cy = obj.get("center_y", 0.0)
            r = obj.get("radius", 50.0)

            # Draw as a ghost ellipse
            ellipse = QGraphicsEllipseItem(cx - r, cy - r, r * 2, r * 2)
            fill_hex = obj.get("fill_color", "#88aaccaa")
            fill = QColor(fill_hex)
            fill.setAlpha(80)  # ~30% opacity
            ellipse.setBrush(QBrush(fill))
            stroke = QColor(fill_hex)
            stroke.setAlpha(160)
            pen = QPen(stroke, 4.0)
            pen.setStyle(Qt.PenStyle.DashLine)
            ellipse.setPen(pen)
            ellipse.setZValue(1000)  # Render on top
            ellipse.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
            ellipse.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            ellipse.setVisible(self._compare_overlay_visible)
            super().addItem(ellipse)
            self._compare_items.append(ellipse)

            # Small label showing the plant name.
            # ItemIgnoresTransformations keeps the text right-side-up despite the
            # canvas Y-flip. Position at (cx, cy + r) — above the circle visually
            # because higher scene Y = visually higher in the flipped canvas.
            name = obj.get("name") or (get_translated_display_name(obj_type) if obj_type else "")
            if name:
                label = QGraphicsSimpleTextItem(name)
                label.setPos(cx, cy + r)
                label_color = QColor(stroke)
                label_color.setAlpha(200)
                label.setBrush(QBrush(label_color))
                label.setZValue(1001)
                label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
                label.setVisible(self._compare_overlay_visible)
                super().addItem(label)
                self._compare_items.append(label)

    def clear_compare_overlay(self) -> None:
        """Remove all compare overlay ghost items."""
        for item in self._compare_items:
            super().removeItem(item)
        self._compare_items.clear()

    def clear(self) -> None:
        """Remove all items from the scene.

        Overridden so no private tracking list can outlive the C++ objects
        it references: ``QGraphicsScene.clear()`` destroys every item's
        C++ side, and a Python wrapper left in a tracking list afterwards
        would be dangling — the root cause of #337. Dropping every such
        list here, in one chokepoint, makes every subsequent reader safe
        by construction instead of relying on each call site to guard
        itself. Covers both trackers that hold ``QGraphicsItem``
        references: the compare overlay (``_compare_items``,
        ``_compare_overlay_visible``) and image calibration
        (``_calibration_markers``, ``_calibration_points``,
        ``_calibration_image``, ``_calibration_mode``).

        What was kept for painting the plan goes here too: the standing
        covers, the label layouts and the plan's sprites
        (``core.sprite_raster.clear_sprite_cache``).
        """
        self.reset_document_diagnostics()
        # A document replacement ends every cancellable gesture's hold: the
        # pending annotation died with the old document, and the next document's
        # changes must be announced normally. The tool's later release is then a
        # documented no-op (#909).
        self._plan_change_holds = 0
        self._plan_change_held = False
        self._plan_change_commit = False
        self._compare_items.clear()
        self._compare_overlay_visible = False
        self._preview_size_cm = None
        self._calibration_markers.clear()
        self._calibration_points.clear()
        self._calibration_image = None
        self._calibration_mode = False
        # #450: both caches describe items this call destroys.
        self._next_rank_cache = {}
        self._provisional_z = {}
        # What is kept for painting describes them too.
        self._standing_covers = None
        self._annotation_covers = None
        self._edit_decoration_covers = None
        self._ground_overlays.clear()
        old_surroundings = self._surroundings
        self._surroundings = Surroundings()
        if self._clipped_spacing_ring_items is not None:
            self._clipped_spacing_ring_items.clear()
        if self._live_spacing_ring_items is not None:
            self._live_spacing_ring_items.clear()
        if self._label_pass is not None:
            self._label_pass.clear()
        self._paint_revision += 1
        # ... and so do their sprites: the plan is closed or replaced, and
        # what it painted must not stay until the next plan pushes it out.
        clear_sprite_cache()
        super().clear()
        if old_surroundings != self._surroundings:
            self.surroundings_changed.emit()
        self.timeline_changed.emit()  # readers must see the empty, completed document

        # Qt destroys the items without an ``itemChange`` for any of them: the
        # plan's content is gone, and this is the one place that knows.
        self.note_plan_changed()

    @property
    def document_generation(self) -> int:
        """Counter bumped each time the document is cleared or replaced.

        A modal reply captured under an older generation belongs to a plan that
        is gone and must be discarded.
        """
        return getattr(self, "_document_generation", 0)

    def reset_document_diagnostics(self) -> None:
        """Drop document-owned caches at clear and successful load commit."""
        self._guild_diagnostics: list[dict[str, Any]] = []
        self._sun_diagnostics: list[dict[str, Any]] = []
        self._document_generation = getattr(self, "_document_generation", 0) + 1
        self.document_replaced.emit()

    def set_compare_overlay_visible(self, visible: bool) -> None:
        """Show or hide the compare overlay without removing items.

        Args:
            visible: Whether overlay items should be shown
        """
        self._compare_overlay_visible = visible
        for item in self._compare_items:
            item.setVisible(visible)

    # ------------------------------------------------------------------
    # Plant-bed parent-child helpers
    # ------------------------------------------------------------------

    def find_item_by_id(self, item_id: UUID) -> QGraphicsItem | None:
        """Find a garden item by its UUID.

        Args:
            item_id: The UUID to search for.

        Returns:
            The matching item, or None if not found.
        """
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        for item in self.items():
            if isinstance(item, GardenItemMixin) and item.item_id == item_id:
                return item
        return None

    def plant_link_context(self) -> "PlantLinkContext":
        """The scene's plant-parents for a batch of link decisions, gathered in one walk
        (see :class:`PlantLinkContext`). Build one per reconcile: geometry and items may
        change between two."""
        from open_garden_planner.core.object_types import is_plant_parent_type
        from open_garden_planner.ui.canvas.footprints import PlantLinkContext
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        by_id: dict[UUID, Any] = {}
        parents: list[Any] = []
        for item in self.items():  # topmost first, the order a tie used to fall to
            if not isinstance(item, GardenItemMixin):
                continue
            by_id.setdefault(item.item_id, item)  # the first, as find_item_by_id
            if is_plant_parent_type(item.object_type):
                parents.append(item)
        return PlantLinkContext(by_id=by_id, parents=parents)

    def plants_standing_in(self, shape: QGraphicsItem) -> list[QGraphicsItem]:
        """The plants whose link point (``footprints.bed_membership_point``) ``shape``'s
        own outline contains, whatever ``shape``'s type: the plants a shape about to
        become a plant-parent would take (a type change, round-6 review)."""
        from open_garden_planner.ui.canvas.footprints import (
            bed_membership_point,
            contains_path,
            shape_contains,
        )
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        path = contains_path(shape)
        return [
            item
            for item in self.items()
            if isinstance(item, GardenItemMixin)
            and is_plant_type(item.object_type)
            and item is not shape
            and shape_contains(shape, bed_membership_point(item), path)
        ]

    def plant_parent_holds(self, parent: QGraphicsItem, scene_point: QPointF) -> bool:
        """Whether ``parent`` is a plant-parent on this scene whose shape contains
        ``scene_point``: the test :meth:`find_smallest_bed_containing` applies to each
        candidate, for a caller that asks about ONE parent.

        Eligibility is part of the question (round-4 review P1): a bed whose type was
        changed to a plain shape holds no plant, so a link to it is not kept."""
        from open_garden_planner.core.object_types import is_plant_parent_type
        from open_garden_planner.ui.canvas.footprints import shape_contains

        return (
            parent.scene() is self
            and is_plant_parent_type(getattr(parent, "object_type", None))
            and bool(shape_contains(parent, scene_point))
        )

    def find_smallest_bed_containing(
        self, scene_point: QPointF, context: "PlantLinkContext | None" = None
    ) -> QGraphicsItem | None:
        """Find the smallest plant-parent whose shape contains *scene_point*.

        Plant-parents are beds, containers, wall planters, and trellises
        (:func:`is_plant_parent_type`). When they are nested (e.g. a raised
        bed inside a garden bed, or a pot inside a bed), the smallest enclosing
        parent is returned so the plant is parented to the most specific one.
        Sizes are model areas (``footprints.plant_parent_area``), never
        ``boundingRect`` (its pen and selection-only margin). Equal sizes keep the
        first (topmost) candidate; :meth:`decide_plant_link` settles a tie by the
        link a plant holds. ``context`` reuses one walk and one area per parent.

        Args:
            scene_point: Point in scene coordinates.
            context: A :meth:`plant_link_context` for a batch of decisions.

        Returns:
            The best-matching plant-parent item, or None.
        """
        from open_garden_planner.ui.canvas.footprints import shape_contains

        if context is None:
            context = self.plant_link_context()
        best_bed: QGraphicsItem | None = None
        best_area = float("inf")
        for item in context.parents:
            if shape_contains(item, scene_point):
                area = context.area(item)
                if area < best_area * (1.0 - 1e-9):
                    best_area = area
                    best_bed = item
        return best_bed

    def decide_plant_link(
        self,
        scene_point: QPointF,
        held: UUID | None = None,
        context: "PlantLinkContext | None" = None,
    ) -> UUID | None:
        """The ONE bed-link decision for a plant whose link point is ``scene_point``.

        The smallest plant-parent holding the point wins (#443, ADR-037 addendum); an
        exact tie keeps ``held``, the link the plant holds, while that parent is still
        a plant-parent holding the point (:meth:`plant_parent_holds`). Every command's
        reconcile (``BedMembershipChange``), auto-parenting (``held=None``) and the
        drag, arrow-key and agent moves (``bed_link_change``) ask this.
        """
        from open_garden_planner.ui.canvas.footprints import strictly_smaller_parent

        if context is None:
            context = self.plant_link_context()
        target = self.find_smallest_bed_containing(scene_point, context)
        target_id: UUID | None = getattr(target, "item_id", None)
        if held is not None and (target is None or target_id != held):
            holder = context.by_id.get(held)
            if (
                holder is not None
                and self.plant_parent_holds(holder, scene_point)
                and (
                    target is None
                    or not strictly_smaller_parent(
                        target, holder, context.area(target), context.area(holder)
                    )
                )
            ):
                return held
        return target_id

    def plant_link_target(
        self,
        plant: QGraphicsItem,
        held: UUID | None = None,
        context: "PlantLinkContext | None" = None,
        delta: QPointF | None = None,
    ) -> UUID | None:
        """:meth:`decide_plant_link` at ``plant``'s link point
        (``footprints.bed_membership_point``), shifted by ``delta`` when given."""
        from open_garden_planner.ui.canvas.footprints import bed_membership_point

        point = bed_membership_point(plant)
        if delta is not None:
            point = point + delta
        return self.decide_plant_link(point, held, context)
