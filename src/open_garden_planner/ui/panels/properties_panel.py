"""Properties panel for live editing of selected objects."""

import contextlib
import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QCoreApplication, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFocusEvent, QIcon
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QGraphicsItem,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.commands import (
    CommandManager,
)
from open_garden_planner.core.fill_patterns import (
    GRAVEL_COLORS,
    MULCH_COLORS,
    FillPattern,
    FillTransform,
    gravel_color_display_name,
    gravel_color_key,
    mulch_color_key,
)
from open_garden_planner.core.furniture_renderer import get_furniture_svg_path
from open_garden_planner.core.item_geometry import scene_frame_rect
from open_garden_planner.core.item_look import (
    MAX_FENCE_WIDTH_CM,
    MAX_LINE_WIDTH_CM,
    MAX_STROKE_WIDTH,
    MIN_STROKE_WIDTH,
)
from open_garden_planner.core.measurement_display import length_text, volume_text
from open_garden_planner.core.object_types import (
    PATH_FENCE_STYLES,
    ObjectType,
    PathFenceStyle,
    StrokeStyle,
    get_translated_display_name,
    get_translated_path_fence_style_name,
    is_bed_type,
)
from open_garden_planner.core.plain_text import clip_line
from open_garden_planner.core.plant_renderer import is_plant_type
from open_garden_planner.core.unit_preference import UnitProfile
from open_garden_planner.core.units import LengthStyle
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    EllipseItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.canvas.items.garden_item import note_plan_changed
from open_garden_planner.ui.canvas.items.text_item import bound_display_text
from open_garden_planner.ui.dialogs.surroundings_dialog import surface_names
from open_garden_planner.ui.object_property_apply import property_command
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.panels.property_edits import PropertyEdits
from open_garden_planner.ui.theme import set_compact, set_text_role, theme_color
from open_garden_planner.ui.units_notifier import units_notifier
from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox, VolumeSpinBox

# Clean, translatable description fragments for TextItem font properties.
#: The largest stored text size the size field offers (letters 38 m tall), and
#: its step in plan centimetres: wider than the 1.33 cm between two font sizes,
#: so one step always changes the text.
_TEXT_MAX_FONT_SIZE = 100.0
_TEXT_SIZE_STEP_CM = 5.0
_MAX_FULL_EDITOR_CHARS = 32_767

# The raw attribute names (font_family, font_size) make ugly undo labels
# ("Change text font_family"); these map them to nouns registered under the
# "Commands" i18n context (scripts/fill_translations.py).
_TOOL_ICONS: dict[ObjectType, str] = {
    ObjectType.GENERIC_RECTANGLE: "rectangle",
    ObjectType.GENERIC_POLYGON: "polygon",
    ObjectType.GENERIC_CIRCLE: "circle",
    ObjectType.GENERIC_ELLIPSE: "ellipse",
    ObjectType.GENERIC_TEXT: "text_annotation",
    ObjectType.GENERIC_CALLOUT: "callout_annotation",
    ObjectType.GARDEN_JOURNAL_PIN: "journal_pin",
    ObjectType.ROOF_RIDGE: "path",
    ObjectType.WALL_PLANTER: "vertical_container",
    ObjectType.HOUSE: "house",
    ObjectType.GARAGE_SHED: "shed",
    ObjectType.TOOL_SHED: "shed",
    ObjectType.GREENHOUSE: "greenhouse",
    ObjectType.TERRACE_PATIO: "terrace",
    ObjectType.DRIVEWAY: "driveway",
    ObjectType.POND_POOL: "pond",
    ObjectType.GARDEN_BED: "garden_bed",
    ObjectType.LAWN: "lawn",
    ObjectType.MULCH: "mulch",
    ObjectType.FENCE: "fence",
    ObjectType.WALL: "wall",
    ObjectType.PATH: "path",
    ObjectType.TREE: "tree",
    ObjectType.SHRUB: "shrub",
    ObjectType.PERENNIAL: "flower",
}

_EXTRA_SVG_FILES: dict[ObjectType, Path] = {
    ObjectType.CONTAINER: Path(__file__).resolve().parent.parent.parent / "resources" / "objects" / "furniture" / "planter_pot.svg",
    ObjectType.CONTAINER_ROUND: Path(__file__).resolve().parent.parent.parent / "resources" / "objects" / "furniture" / "planter_pot.svg",
    ObjectType.TRELLIS: Path(__file__).resolve().parent.parent.parent / "resources" / "plants" / "categories" / "climbing_plant.svg",
    ObjectType.HEDGE_POLYGON: Path(__file__).resolve().parent.parent.parent / "resources" / "plants" / "categories" / "hedge_section.svg",
}

FIELD_WIDTH = 120

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.items.reference_point_item import (
        ReferencePointItem,
    )

_logger = logging.getLogger(__name__)


def _style_numeric_field(field: QAbstractSpinBox) -> None:
    """Give a single-row numeric field the shared width and right alignment.

    The #596 manual pass showed four widths and three alignments for adjacent
    rows (grid spacing, stroke width, soil depth, object height); the
    object-height field's shape is the reference. Composite widgets (the
    position X/Y pair) keep their own layout.
    """
    field.setFixedWidth(FIELD_WIDTH)
    field.setAlignment(Qt.AlignmentFlag.AlignRight)


def _style_combo(combo: QComboBox) -> None:
    """Give a combo box the same width as every other short input (#596).

    A fixed width clips a long selected value (Qt draws no ellipsis), so the
    full text stays reachable as a tooltip; the popup already shows every item
    in full.
    """
    combo.setFixedWidth(FIELD_WIDTH)
    combo.setToolTip(combo.currentText())
    bind_signal(
        combo.currentTextChanged,
        combo.setToolTip,
        view_only="Shows the combo's text as its tooltip.",
    )



# Free-text fields (Name, Text Content) live-update the item on every keystroke
# but only commit ONE undo command per typing burst. The command is committed
# after the user pauses for this long, or immediately on focus-out — whichever
# comes first. The debounce (rather than focus-out only) is what lets Ctrl+Z
# work while the field still has focus: without a committed command the Undo
# action stays disabled and Ctrl+Z is a no-op (issue #210 manual-test finding).
_TEXT_COMMIT_DEBOUNCE_MS = 600


class FocusOutTextEdit(QTextEdit):
    """QTextEdit that emits ``editing_finished`` when it loses focus.

    QTextEdit (unlike QLineEdit) has no ``editingFinished`` signal. Mirrors the
    focus-out pattern used by the in-canvas text editors (text_item.py,
    callout_item.py) so a multi-line edit can be committed as a single undo
    step on click-away instead of one command per keystroke.
    """

    editing_finished = pyqtSignal()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Emit ``editing_finished`` after the default focus-out handling."""
        super().focusOutEvent(event)
        self.editing_finished.emit()


class ColorButton(QPushButton):
    """A button that displays a color and opens a color picker when clicked."""

    def __init__(self, color: QColor, parent: QWidget | None = None) -> None:
        """Initialize the color button.

        Args:
            color: Initial color
            parent: Parent widget
        """
        super().__init__(parent)
        self._color = color
        self.setFixedWidth(FIELD_WIDTH)
        self.setFixedHeight(30)
        # Without this the app stylesheet's button minimum (110 px) replaces
        # the fixed width's own, and the swatch is 10 px narrower than every
        # other field of the column (PF-UI-38). A stylesheet minimum still
        # replaces the code's, so the fixed width is only the maximum from
        # here on: the size hint says the rest.
        set_compact(self)
        self._update_style()
        bind_signal(
            self.clicked,
            self._pick_color,
            view_only=(
                "opens the colour dialog; the field's owner writes the chosen colour on "
                "its own clicked connection"
            ),
        )

    def sizeHint(self) -> QSize:
        return QSize(FIELD_WIDTH, 30)

    @property
    def color(self) -> QColor:
        """Get the current color."""
        return self._color

    def set_color(self, color: QColor) -> None:
        """Set the button color.

        Args:
            color: New color
        """
        self._color = color
        self._update_style()

    def _update_style(self) -> None:
        """Update the button style to show the current color.

        Uses Qt's stylesheet rgba() with **integer 0-255 alpha** — Qt 6's CSS
        parser rejects the long-float CSS-standard form (e.g. ``0.50196…``)
        and logs ``Could not parse stylesheet of object QPushButton`` for each
        repaint cycle. Integer alpha avoids the warning entirely.
        """
        self.setStyleSheet(
            f"background-color: rgba({self._color.red()}, {self._color.green()}, "
            f"{self._color.blue()}, {self._color.alpha()}); "
            f"border: 1px solid {theme_color('border')};"
        )

    def _pick_color(self) -> None:
        """Open color picker dialog."""
        dialog = QColorDialog()
        dialog.setCurrentColor(self._color)
        dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)
        dialog.setWindowTitle(self.tr("Choose Color"))

        if dialog.exec():
            color = dialog.selectedColor()
            if color.isValid():
                self.set_color(color)




class PropertiesPanel(QWidget):
    """Panel for live editing of selected object properties.

    Shows properties of currently selected objects and allows immediate editing.
    Changes are applied in real-time to the canvas with undo support.
    """

    # Signal emitted when an object's type changes (for updating other panels)
    object_type_changed = pyqtSignal()
    surroundings_requested = pyqtSignal()

    def __init__(
        self,
        command_manager: CommandManager | None = None,
        parent: QWidget | None = None,
        *,
        scene: "CanvasScene | None" = None,
    ) -> None:
        """Initialize the properties panel.

        Args:
            command_manager: Optional command manager for undo support
            parent: Parent widget
            scene: Live source for the plan summary when nothing is selected.
        """
        super().__init__(parent)
        self._property_edits = PropertyEdits(self)
        self._command_manager = command_manager
        self._scene = scene
        self._current_items: list[QGraphicsItem] = []
        self._updating = False  # Prevent feedback loops
        # True after an undo/redo (stack_changed): the next refresh is an
        # explicit history transition and must update even a focused editor
        # (#560). Ordinary notifications keep protecting uncommitted typing.
        self._history_pending = False
        self._history_refresh = False
        # Identity of the currently built form. set_selected_items rebuilds only
        # when this changes; an unchanged selection takes the in-place value
        # refresh path instead of tearing down and recreating every widget (#206).
        self._current_identity: tuple | None = None
        # Closures that re-read the model and push fresh values into the live
        # form widgets (one per editable field, registered as the field is
        # built). Run by _refresh_field_values; cleared by _clear_form (#206).
        self._field_refreshers: list[Callable[[], None]] = []
        # Commit callbacks for the free-text fields with a pending debounce
        # (Name, Text Content). Flushed before any form rebuild so a pending
        # edit is not destroyed with its widget and lost from undo (#210).
        self._pending_text_commits: list[Callable[[], None]] = []
        self._setup_ui()
        if scene is not None:
            scene.surroundings_changed.connect(self._on_surroundings_changed)
        # ``profile_changed`` covers every quantity; the legacy length-only
        # signal would leave the volume label stale when only Volume moved
        # (#907). It fires once for a length change too, so nothing replays.
        units_notifier().profile_changed.connect(self._on_unit_system_changed)
        # Wire history_navigated at construction: the application hands the
        # manager to the constructor and never calls set_command_manager(), so
        # connecting only there left the #560 history refresh dead in production.
        if command_manager is not None:
            command_manager.before_history_navigation.connect(self.flush_pending_edits)
            command_manager.history_navigated.connect(self._on_history_changed)

    def set_command_manager(self, command_manager: CommandManager) -> None:
        """Set the command manager for undo support.

        Args:
            command_manager: The command manager to use
        """
        try:
            if self._command_manager is not None:
                self._command_manager.before_history_navigation.disconnect(self.flush_pending_edits)
                with contextlib.suppress(Exception):
                    self._command_manager.history_navigated.disconnect(
                        self._on_history_changed
                    )
        except Exception:
            pass
        self._command_manager = command_manager
        if command_manager is not None:
            command_manager.before_history_navigation.connect(self.flush_pending_edits)
            with contextlib.suppress(Exception):
                command_manager.history_navigated.connect(self._on_history_changed)

    def _on_history_changed(self) -> None:
        """Mark the next refresh as history-driven (#560).

        Connected to ``history_navigated`` (undo/redo only), never to the
        every-commit ``stack_changed`` — an own commit must not masquerade as
        a history transition and clobber the focused editor.
        """
        self._history_pending = True

    def _setup_ui(self) -> None:
        """Set up the UI components."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Scroll area for properties
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        # Content widget
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(8)

        # Form layout for properties
        self._form_layout = QFormLayout()
        self._form_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self._content_layout.addLayout(self._form_layout)
        self._content_layout.addStretch()

        scroll.setWidget(self._content)
        layout.addWidget(scroll)

        # Initially show "no selection" message
        self._show_no_selection()

    def refresh_theme_icons(self) -> None:
        """Re-tint the form on theme switch (§8.21.3) — DEFERRED.

        The object-type combo icons and the color-swatch border are baked at
        build time; without this hook they kept the previous theme's ink —
        near-invisible after a light→dark switch. The rebuild runs via
        singleShot(0), never inside the apply_theme allWidgets() walk that
        invoked this hook (a rebuild destroys form widgets the walk's
        snapshot still lists). The #200 focus guard in set_selected_items
        still skips the rebuild while a panel field holds focus — the icons
        then re-tint on the next rebuild instead of stealing the caret.
        """
        QTimer.singleShot(0, self._rebuild_for_theme)

    def _on_unit_system_changed(self, _profile: UnitProfile) -> None:
        # Unit fields reformat themselves. Reuse the normal in-place refresh
        # for derived labels: it protects the focused editor and never has to
        # destroy a form whose focus was just restored by Preferences.
        QTimer.singleShot(0, self._refresh_field_values)

    def refresh_plan_date(self) -> None:
        """Refresh plan-date-dependent plant size fields (height, canopy diameter)."""
        if self._current_items:
            self._refresh_field_values()

    def _rebuild_for_theme(self) -> None:
        if not self._current_items:
            return
        try:
            self._current_identity = None
            self.set_selected_items(list(self._current_items))
        except RuntimeError:
            # §11.4 teardown class: a cached item's C++ object died between
            # the deferred call and now (project close mid-switch).
            return

    def _clear_form(self) -> None:
        """Clear all widgets from the form.

        Also drops the field refreshers: they reference the widgets being
        destroyed here, and the rebuild re-registers fresh ones (#206).

        The widgets are **detached and deleted later**, never destroyed inside
        ``QFormLayout.removeRow`` (#658).  A rebuild can be triggered from a
        widget's own signal — the Layer combo moving its item to a hidden or
        locked layer deselects the item, and the selection change rebuilds the
        panel synchronously — and ``removeRow`` deleted the combo box while Qt
        was still delivering its ``currentIndexChanged``.  On macOS that aborted
        the process (exit 139); on Windows the signal was silently dropped.
        """
        self._field_refreshers = []
        self._pending_text_commits = []
        while self._form_layout.rowCount() > 0:
            row = self._form_layout.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                self._dispose_form_item(item)

    @staticmethod
    def _dispose_form_item(item: object) -> None:
        """Hide, detach and schedule deletion of one taken form row item."""
        if item is None:
            return
        layout = item.layout() if hasattr(item, "layout") else None  # type: ignore[attr-defined]
        if layout is not None:
            while layout.count():
                child = layout.takeAt(0)
                PropertiesPanel._dispose_form_item(child)
            layout.deleteLater()
            return
        widget = item.widget() if hasattr(item, "widget") else None  # type: ignore[attr-defined]
        if widget is None:
            return
        widget.hide()
        widget.setParent(None)
        widget.deleteLater()

    def _on_surroundings_changed(self) -> None:
        if not self._current_items:
            self._refresh_field_values()

    def _show_no_selection(self) -> None:
        """Show message when nothing is selected."""
        self._clear_form()
        label = QLabel(self.tr("No objects selected"))
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setProperty("secondary", True)
        label.setStyleSheet("padding: 20px;")
        self._form_layout.addRow(label)
        scene = self._scene
        if scene is not None:
            summary = QLabel()
            summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
            summary.setWordWrap(True)

            def refresh() -> None:
                value = scene.surroundings
                height = length_text(value.elevation_cm, style=LengthStyle.METRES)
                summary.setText("\n".join((surface_names()[value.kind], height)))

            refresh()
            self._field_refreshers.append(refresh)
            self._form_layout.addRow(summary)
        surroundings = QPushButton(self.tr("Surroundings..."))
        bind_signal(surroundings.clicked, self.surroundings_requested, op="set_surroundings")
        self._form_layout.addRow(surroundings)

    def _show_multi_selection(self, count: int) -> None:
        """Show message for multiple selection.

        Args:
            count: Number of selected objects
        """
        self._clear_form()
        label = QLabel(self.tr("{count} objects selected").format(count=count))
        set_text_role(label, "h2")
        self._form_layout.addRow(label)

        # TODO: Show common properties for batch editing
        info = QLabel(self.tr("Multi-selection editing\nnot yet implemented"))
        info.setProperty("secondary", True)
        info.setStyleSheet("padding: 10px;")
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._form_layout.addRow(info)

        # Arrange (stacking order) acts on the full current selection — issue #338.
        # self._current_items is already the full selection by the time this
        # runs (set_selected_items assigns it before dispatching here).
        self._add_arrange_section(self._current_items)

    def set_selected_items(self, items: list[QGraphicsItem]) -> None:
        """Set the selected items to display properties for.

        Args:
            items: List of selected graphics items
        """
        # Since #206 a pure property edit on the *same* selection no longer
        # tears down the form (it takes the in-place refresh path below, which
        # skips a focused text editor), so this focus guard is now a defensive
        # backstop rather than the primary mechanism: it still protects the rare
        # case where the selection genuinely *changed* to a different item while
        # a panel field holds focus, where a full rebuild would delete the
        # focused widget mid-input and drop focus + caret (issue #200).
        # QAbstractSpinBox covers QSpinBox/QDoubleSpinBox and each widget's
        # internal QLineEdit. Trade-off: such a rebuild is skipped, so the panel
        # briefly shows the previous item until the next trigger — keeping focus
        # is worth it; do NOT remove the guard to "fix" it.
        fw = QApplication.focusWidget()
        new_identity = self._compute_identity(items)
        same_form = new_identity == self._current_identity and bool(self._field_refreshers)
        history = self._history_pending
        self._history_pending = False
        # Keep the FIXED padlock truthful across undo/redo and reloads: the
        # badge is derived state, so re-derive it whenever the selection (or
        # history) is re-presented (#552). Cheap and idempotent.
        for _it in items:
            try:
                _refresh = getattr(_it, "refresh_lock_badge", None)
                if callable(_refresh):
                    _refresh()
            except Exception:
                pass
        if (
            not history
            and fw is not None
            and isinstance(fw, (QAbstractSpinBox, QLineEdit, QTextEdit))
            and self.isAncestorOf(fw)
            and not same_form
        ):
            return

        # Commit any pending debounced free-text edit BEFORE rebuilding — the
        # rebuild deletes the field and its debounce timer synchronously, so an
        # un-flushed edit would be applied to the model but never recorded as a
        # command (lost from undo history). The fields are still alive here.
        if not history and not same_form:
            self._flush_pending_text_commits()

        # Incremental update (#206): when the selection set and form structure
        # are unchanged (a pure scalar property edit, a canvas drag/resize, or
        # undo/redo on the same item), keep the widgets alive and push fresh
        # model values into them instead of rebuilding. Rebuild only on a
        # genuine selection/structure change. This removes the per-signal
        # teardown that was the root cause of the #200 focus loss.
        # A single editable item and the plan summary have refreshers.
        # Multi-selection and GroupItem register none, so they harmlessly
        # fall through to a (cheap, no editable fields) rebuild on every signal.
        if new_identity == self._current_identity and self._field_refreshers:
            self._current_items = items
            self._history_refresh = bool(history)
            try:
                self._refresh_field_values()
            finally:
                self._history_refresh = False
            return

        self._current_identity = new_identity
        self._current_items = items

        if not items:
            self._show_no_selection()
        elif len(items) > 1:
            self._show_multi_selection(len(items))
        else:
            self._show_single_item(items[0])

    def _compute_identity(self, items: list[QGraphicsItem]) -> tuple:
        """A stable key for the structure of the form needed by ``items``.

        Rebuild only when this key changes; an unchanged key takes the in-place
        value-refresh path. It folds in everything that alters the *set* of
        fields or the read-only summary rows — the item identity, its class and
        ``object_type`` (which fields exist), the bed's contained-plant ids
        (Contained Plants summary) and a plant's parent bed (Parent Bed summary)
        — so any of those forces a rebuild while pure scalar edits do not (#206).

        It also folds in the *rendered text* of the read-only summary rows
        (`_relationship_summary_key`): those rows show a **related** item's name,
        which the id set alone does not capture, so a rename/undo of the related
        item while this item stays selected would otherwise leave them stale on
        the refresh path (no refresher covers a variable-row summary list).

        Keying on ``id(item)`` is correct only because every command mutates the
        selected item *in place* and reuses the same object across undo/redo (see
        CreateItemCommand/DeleteItemsCommand). A command that ever *replaces* the
        object for the same selection must add a discriminator here or it will
        wrongly take the stale refresh path.
        """
        if len(items) != 1:
            return tuple(id(it) for it in items)
        item = items[0]
        parts: list[object] = [
            id(item),
            type(item).__name__,
            getattr(item, "object_type", None),
        ]
        child_ids = getattr(item, "child_item_ids", None)
        if child_ids is not None:
            parts.append(tuple(child_ids))
        parts.append(getattr(item, "parent_bed_id", None))
        parts.append(self._relationship_summary_key(item))
        return tuple(parts)

    def _relationship_summary_key(self, item: QGraphicsItem) -> object:
        """Text signature of the read-only Parent Bed / Contained Plants rows.

        Follows the same name derivation as `_add_parent_bed_section` /
        `_add_bed_children_section` (a related item's ``name``, falling back to
        its translated type name) for the cases those rows actually render — a
        related item gated by `is_bed_type`/`is_plant_type` always has an
        ``object_type``, so the typeless "Plant"/"Bed" fallback in the renderers
        is unreachable here. Folded into the identity so a rename of the related
        item forces a rebuild and the summary can't go stale (#206).
        """
        from open_garden_planner.core.object_types import is_bed_type
        from open_garden_planner.core.plant_renderer import is_plant_type
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if not isinstance(item, GardenItemMixin):
            return None
        scene = item.scene()
        if scene is None:
            return None

        def _label(it: GardenItemMixin) -> str:
            if it.name:
                return it.name
            return get_translated_display_name(it.object_type) if it.object_type else ""

        by_id = {
            si.item_id: si for si in scene.items() if isinstance(si, GardenItemMixin)
        }
        if is_bed_type(item.object_type):
            return tuple(
                sorted(
                    _label(by_id[cid]) for cid in item.child_item_ids if cid in by_id
                )
            )
        if is_plant_type(item.object_type) and item.parent_bed_id is not None:
            parent = by_id.get(item.parent_bed_id)
            return _label(parent) if parent is not None else None
        return None

    def _is_focused(self, widget: QWidget) -> bool:
        """True when ``widget`` (or a child, e.g. a spin box's editor) has focus."""
        fw = QApplication.focusWidget()
        return fw is not None and (fw is widget or widget.isAncestorOf(fw))

    def _refresh_widget(self, widget: QWidget, setter: Callable[[], object]) -> None:
        """Push a fresh model value into ``widget`` via ``setter`` in place.

        Protects focused text editors so a refresh never stomps an active edit.
        A checkbox, non-editable combo or color button has already committed
        its choice: retaining focus must not keep its pre-undo value on screen.
        Block signals while writing so the value push cannot register a command.
        """
        edits_text = isinstance(widget, (QLineEdit, QAbstractSpinBox, QTextEdit)) or (
            isinstance(widget, QComboBox) and widget.isEditable()
        )
        if edits_text and self._is_focused(widget) and not self._history_refresh:
            return
        widget.blockSignals(True)
        try:
            setter()
        finally:
            widget.blockSignals(False)

    def _register_refresh(self, widget: QWidget, setter: Callable[[], object]) -> None:
        """Register an in-place value refresher for ``widget`` (see #206)."""
        self._field_refreshers.append(lambda: self._refresh_widget(widget, setter))

    @staticmethod
    def _announce_edit(item: QGraphicsItem) -> None:
        """An edit of ``item`` has happened - tell the followers that a write
        into ``metadata`` does not.

        A write into ``metadata`` repaints nothing and moves no revision: without
        this, a container's height or material typed here never reached the 3D
        view, and its shadow kept the old height (measured: 30 → 70 cm and
        plastic → metal through this panel, 0 engine calls after 400 ms). Two
        things, for the two kinds of follower:

        - the scene's plan revision moves (``CanvasScene.note_plan_changed``, ADR-060
          decision 5) — what follows the PLAN, the 3D view, is told at once. A
          command moves it by itself (the scene connects ``stack_changed`` to
          the nudge), so this is the second nudge for a command and the only
          one for a panel with no command manager; listeners coalesce, so it
          costs nothing.
        - the item is repainted — what follows the scene's REPAINTS, the sun's
          shadow, sees it too (``plant_database_panel``'s rule, §11.4).

        The undo stack is told by the command that carries the edit
        (``_commit_edit``), not by this.
        """
        item.update()
        note_plan_changed(item.scene())

    def _commit_edit(self, item: QGraphicsItem, values: dict[str, Any]) -> bool:
        """Run one undoable property edit and announce it (#530).

        The command carries the edit to the undo stack, which is what marks the
        plan modified — a direct write marked nothing, so closing the app asked
        nothing and the edit was lost. The two notices the edit still needs are
        made by ``_announce_edit``. Returns ``False`` (nothing announced) when the
        value is already set.

        The edit is the agent's ``set_object_properties`` (#826): the property
        table's command (``ui/object_property_apply``, #816), whose undo label is
        the entry's text.
        """
        if not self._run_properties(item, values):
            return False
        self._announce_edit(item)
        return True

    def _run_properties(self, item: Any, values: dict[str, Any]) -> bool:
        """Set table properties of ``item`` as ONE undo step: ``set_object_properties``.

        The operation the agent's tool runs (#826, ADR-084), through
        ``edit_item_properties``. Returns ``False`` when nothing was changed (the value
        already set pushes no step and shows nothing, as before).
        """
        from open_garden_planner.ui.operations.properties import edit_item_properties

        return edit_item_properties(self, item, values, self._command_manager)

    def _refresh_field_values(self) -> None:
        """Re-read the model and push fresh values into the live form widgets.

        Runs every refresher registered by the field builders, with ``_updating``
        set so any handler that does slip through (signals are also blocked
        per-widget) is a no-op. Keeps the displayed values correct after a canvas
        drag/resize or undo/redo without tearing down the form (#206).
        """
        if not self._field_refreshers:
            return
        self._updating = True
        try:
            for refresh in self._field_refreshers:
                refresh()
        finally:
            self._updating = False

    def _force_refresh_field_values(self) -> None:
        """Refresh every field, including one that currently has keyboard focus.

        A refusal (Position, Size or a rigid edge-length resize) must put the
        rejected value back even while the user's spin box still owns focus;
        ``_refresh_widget`` deliberately protects a focused editor unless
        ``_history_refresh`` says this refresh is authoritative.
        """
        self._history_refresh = True
        try:
            self._refresh_field_values()
        finally:
            self._history_refresh = False

    def _flush_pending_text_commits(self) -> None:
        """Commit active free-text edits; retain callbacks until form teardown.

        Each commit is idempotent (no-op when the value is unchanged) and stops
        its own debounce timer, so this is safe to call on every rebuild. New
        fields re-register their callbacks as they are built. See #210.
        """
        for commit in tuple(self._pending_text_commits):
            commit()

    def flush_pending_edits(self) -> None:
        """Commit active input before persistence or history navigation."""
        focused = QApplication.focusWidget()
        if focused is not None and self.isAncestorOf(focused):
            parent = focused.parentWidget()
            if isinstance(focused, QAbstractSpinBox):
                focused.interpretText()
            elif isinstance(parent, QAbstractSpinBox):
                parent.interpretText()
        self._flush_pending_text_commits()

    def _show_single_item(self, item: QGraphicsItem) -> None:
        """Show properties for a single selected item.

        Args:
            item: The selected graphics item
        """
        self._clear_form()
        self._updating = True

        # TextItem — show text-specific properties
        if isinstance(item, TextItem):
            self._add_text_properties(item)
            # Layer
            if hasattr(item, 'layer_id'):
                layer_combo = QComboBox()
                _style_combo(layer_combo)
                self._populate_layer_combo(layer_combo, item)
                if item.parentItem() is not None:
                    layer_combo.setEnabled(False)
                    layer_combo.setToolTip(
                        self.tr("A group member stays on its group's layer")
                    )
                bind_signal(
                    layer_combo.currentIndexChanged,
                    lambda: self._on_property_changed(item, 'layer_id', layer_combo.currentData()),
                    op="set_objects_layer",
                )
                self._form_layout.addRow(self.tr("Layer:"), layer_combo)
                self._register_refresh(
                    layer_combo,
                    lambda c=layer_combo, it=item: self._refresh_layer_combo(c, it),
                )
            self._add_arrange_section([item])
            self._updating = False
            return

        # Reference point — ONE editor (ADR-080 decision 7). The generic Type,
        # name and styling controls are second write paths (a Type change would
        # turn the datum into a tree), so the panel stops here (#666 review).
        from open_garden_planner.core import reference_points as ref

        if ref.is_reference_point(getattr(item, "metadata", None)):
            from open_garden_planner.ui.reference_points import (
                edit_reference_point,
                reference_summary,
            )

            reference = cast("ReferencePointItem", item)
            summary = QLabel(reference_summary(reference))
            summary.setWordWrap(True)
            summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._form_layout.addRow(summary)
            edit_button = QPushButton(
                QCoreApplication.translate("ReferencePoints", "Edit reference point…")
            )
            bind_signal(
                edit_button.clicked,
                lambda: edit_reference_point(reference),
                op="edit_reference_point",
            )
            self._form_layout.addRow(edit_button)
            if hasattr(item, "layer_id"):
                layer_combo = QComboBox()
                _style_combo(layer_combo)
                self._populate_layer_combo(layer_combo, item)
                if item.parentItem() is not None:
                    layer_combo.setEnabled(False)
                    layer_combo.setToolTip(
                        self.tr("A group member stays on its group's layer")
                    )
                def _change_layer(
                    _index: int,
                    target: QGraphicsItem = item,
                    combo: QComboBox = layer_combo,
                ) -> None:
                    self._on_property_changed(target, "layer_id", combo.currentData())

                bind_signal(layer_combo.currentIndexChanged, _change_layer, op="set_objects_layer")
                self._form_layout.addRow(self.tr("Layer:"), layer_combo)

                def _refresh_layer(
                    combo: QComboBox = layer_combo, target: QGraphicsItem = item
                ) -> None:
                    self._refresh_layer_combo(combo, target)

                self._register_refresh(layer_combo, _refresh_layer)
            self._add_arrange_section([item])
            self._updating = False
            return

        # GroupItem — show a compact summary
        from open_garden_planner.ui.canvas.items.group_item import GroupItem
        if isinstance(item, GroupItem):
            count = sum(
                1 for child in item.childItems() if hasattr(child, "item_id")
            )
            info = QLabel(self.tr("Group ({n} items)").format(n=count))
            info.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._form_layout.addRow(info)
            hint = QLabel(self.tr("Ctrl+Shift+G to ungroup"))
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            set_text_role(hint, "hint")
            self._form_layout.addRow(hint)
            self._add_arrange_section([item])
            self._updating = False
            return

        # Object Type (if applicable)
        if hasattr(item, 'object_type'):
            type_combo = QComboBox()
            _style_combo(type_combo)
            self._populate_object_type_combo(type_combo, item)
            bind_signal(
                type_combo.currentIndexChanged,
                lambda: self._on_property_changed(item, 'object_type', type_combo.currentData()),
                op="change_object_type",
            )
            self._form_layout.addRow(self.tr("Type:"), type_combo)
            self._register_refresh(
                type_combo,
                lambda c=type_combo, it=item: c.setCurrentIndex(max(0, c.findData(it.object_type))),
            )

        # Name/Label
        if hasattr(item, 'name'):
            name_edit = QLineEdit()
            self._form_layout.addRow(self.tr("Name:"), name_edit)
            self._add_editor_replacement_action(name_edit)
            # Live-update the canvas label on every keystroke, but commit a
            # single undo command after a typing pause (debounce) or on
            # focus-out — whichever first (issue #210). The start value is
            # captured here because the field is rebuilt per selection.
            self._load_name_editor(name_edit, item.name)
            self._attach_commit_timer(
                name_edit, lambda: self._on_name_commit(item, name_edit)
            )
            name_edit.textChanged.connect(
                lambda text, it=item, edit=name_edit: self._on_name_text_changed(it, text, edit)
            )
            name_edit.editingFinished.connect(
                lambda it=item, edit=name_edit: self._on_name_commit(it, edit)
            )
            # Refresh keeps the start marker in sync so a later focus-edit diffs
            # against the displayed value, not a stale one (#206/#210).
            self._register_refresh(
                name_edit,
                lambda e=name_edit, it=item: self._load_name_editor(e, it.name),
            )

        # Show Label checkbox: where the property table says the object has one (a
        # callout draws no name label, #816)
        from open_garden_planner.core.object_properties import BY_KEY
        from open_garden_planner.ui.object_property_apply import item_facts

        if hasattr(item, 'label_visible') and BY_KEY["label_visible"].applies(item_facts(item)):
            label_check = QCheckBox(self.tr("Show label on canvas"))
            label_check.setChecked(item.label_visible)
            bind_signal(
                label_check.toggled,
                lambda checked: self._on_property_changed(item, 'label_visible', checked),
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Label:"), label_check)
            self._register_refresh(
                label_check, lambda c=label_check, it=item: c.setChecked(it.label_visible)
            )

        # Layer
        if hasattr(item, 'layer_id'):
            layer_combo = QComboBox()
            _style_combo(layer_combo)
            self._populate_layer_combo(layer_combo, item)
            if item.parentItem() is not None:
                layer_combo.setEnabled(False)
                layer_combo.setToolTip(
                    self.tr("A group member stays on its group's layer")
                )
            bind_signal(
                layer_combo.currentIndexChanged,
                lambda: self._on_property_changed(item, 'layer_id', layer_combo.currentData()),
                op="set_objects_layer",
            )
            self._form_layout.addRow(self.tr("Layer:"), layer_combo)
            self._register_refresh(
                layer_combo,
                lambda c=layer_combo, it=item: self._refresh_layer_combo(c, it),
            )

        # Geometry section
        self._add_geometry_properties(item)

        # Grid overlay section (for bed types only)
        self._add_grid_properties(item)

        # Soil depth section (for bed types only)
        self._add_soil_depth_properties(item)

        # Container section (material/drainage/height/soil volume) — US-C3
        self._add_container_properties(item)

        # Object height (sun/shade simulation) — US-E2
        self._add_object_height_properties(item)

        # Roof style, pitch and overhang (3D view) — Phase 17 L4.1, #388
        self._add_roof_properties(item)

        # Spacing radius section (for plant types only)
        self._add_spacing_properties(item)

        # Custom 3D recipe (trees, shrubs, perennials) - ADR-089, FR-RECIPE-06
        self._add_plant_recipe_properties(item)

        # Styling section
        self._add_styling_properties(item)

        # Arrange (stacking order within the item's layer) — issue #338
        self._add_arrange_section([item])

        # Plant-bed relationship sections
        self._add_bed_children_section(item)
        self._add_parent_bed_section(item)

        self._updating = False

    def _populate_object_type_combo(self, combo: QComboBox, item: QGraphicsItem) -> None:
        """Populate object type combobox with all valid types for the item shape.

        Args:
            combo: Combobox to populate
            item: Item to get valid types for
        """
        from open_garden_planner.core.object_types import get_valid_types_for_shape

        if isinstance(item, RectangleItem):
            valid_types = get_valid_types_for_shape("rectangle")
        elif isinstance(item, EllipseItem):
            valid_types = get_valid_types_for_shape("ellipse")
        elif isinstance(item, CircleItem):
            valid_types = get_valid_types_for_shape("circle")
        elif isinstance(item, PolygonItem):
            valid_types = get_valid_types_for_shape("polygon")
        elif isinstance(item, PolylineItem):
            valid_types = get_valid_types_for_shape("polyline")
        else:
            valid_types = list(ObjectType)

        # Populate combo with translated names and SVG icons
        combo.setIconSize(combo.iconSize())  # default icon size
        current_idx = 0
        for idx, obj_type in enumerate(valid_types):
            icon = self._get_object_type_icon(obj_type)
            if icon is not None:
                combo.addItem(icon, get_translated_display_name(obj_type), obj_type)
            else:
                combo.addItem(get_translated_display_name(obj_type), obj_type)
            if hasattr(item, 'object_type') and item.object_type == obj_type:
                current_idx = idx

        combo.setCurrentIndex(current_idx)

    @staticmethod
    def _get_object_type_icon(obj_type: ObjectType) -> QIcon:
        """Return a small QIcon from the SVG file for the given object type."""
        from open_garden_planner.core.plant_renderer import _resolve_svg_path
        from open_garden_planner.ui.icons import get_icon

        # 0. A type with no sprite (a string of lights is a line, L5.4; #708; a
        #    pergola is parametric, #769): painted thumbnail beside its painter
        if obj_type is ObjectType.STRING_LIGHTS:
            from open_garden_planner.ui.canvas.items.string_lights_paint import (
                render_string_lights_thumbnail,
            )

            return QIcon(render_string_lights_thumbnail())
        if obj_type is ObjectType.PERGOLA:
            from open_garden_planner.ui.canvas.items.pergola_paint import (
                render_pergola_thumbnail,
            )

            return QIcon(render_pergola_thumbnail())

        # 1. Furniture / infrastructure SVGs (objects/ directory — full-color art)
        svg_path = get_furniture_svg_path(obj_type)
        if svg_path is not None and svg_path.exists():
            icon = QIcon(str(svg_path))
            if not icon.isNull():
                return icon

        # 2. Plant categories (resources/plants/categories/)
        plant_path = _resolve_svg_path(obj_type)
        if plant_path is not None and plant_path.exists():
            icon = QIcon(str(plant_path))
            if not icon.isNull():
                return icon

        # 3. Extra SVGs (planters, trellises, hedge polygons)
        extra_path = _EXTRA_SVG_FILES.get(obj_type)
        if extra_path is not None and extra_path.exists():
            icon = QIcon(str(extra_path))
            if not icon.isNull():
                return icon

        # 4. Themed UI icons (resources/icons/ui/ via the central provider)
        tool_name = _TOOL_ICONS.get(obj_type)
        if tool_name is not None:
            icon = get_icon(tool_name)
            if icon is not None and not icon.isNull():
                return icon

        fallback = get_icon("warning")
        return fallback if fallback is not None else QIcon()

    def _populate_layer_combo(self, combo: QComboBox, item: QGraphicsItem) -> None:
        """Populate layer combobox.

        Args:
            combo: Combobox to populate
            item: Item to get current layer for
        """
        scene = item.scene()
        if scene and hasattr(scene, 'layers'):
            current_idx = 0
            for idx, layer in enumerate(scene.layers):
                combo.addItem(layer.name, layer.id)
                if hasattr(item, 'layer_id') and item.layer_id == layer.id:
                    current_idx = idx
            combo.setCurrentIndex(current_idx)

    def _refresh_layer_combo(self, combo: QComboBox, item: QGraphicsItem) -> None:
        """Re-populate the Layer combo from the (mutable) scene layer list.

        Unlike the other combos, this one's *items* — not just its selected
        index — come from external mutable state (`scene.layers`). A plain
        re-index refresher would leave a renamed layer showing its old name, or
        omit a newly-added layer, on the in-place refresh path. So the refresher
        must clear + repopulate the list (#206/#222). The refresher wrapper runs
        this under `blockSignals`, so the clear()+addItem()+setCurrentIndex fire
        no `currentIndexChanged` (no spurious layer-change command).
        """
        combo.clear()
        self._populate_layer_combo(combo, item)

    def _add_bed_children_section(self, item: QGraphicsItem) -> None:
        """Show contained plants list when a plant-parent is selected.

        Covers beds, containers, wall planters, and trellises
        (:func:`is_plant_parent_type`).
        """
        from open_garden_planner.core.object_types import is_plant_parent_type
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if not isinstance(item, GardenItemMixin):
            return
        if not is_plant_parent_type(item.object_type):
            return

        children = item.child_item_ids
        scene = item.scene()

        # Header
        header = QLabel(self.tr("Contained Plants"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 6px;")
        self._form_layout.addRow(header)

        if not children or scene is None:
            self._form_layout.addRow(QLabel(self.tr("No plants in this bed")))
            return

        # Group by name/species and count
        plant_counts: dict[str, int] = {}
        for child_id in children:
            child = None
            for si in scene.items():
                if isinstance(si, GardenItemMixin) and si.item_id == child_id:
                    child = si
                    break
            if child is not None:
                label = child.name or get_translated_display_name(child.object_type) if child.object_type else "Plant"
                plant_counts[label] = plant_counts.get(label, 0) + 1

        total = sum(plant_counts.values())
        total_label = QLabel(self.tr("Total: {count} plant(s)").format(count=total))
        self._form_layout.addRow(total_label)

        for name, count in sorted(plant_counts.items()):
            self._form_layout.addRow(QLabel(f"  {clip_line(name)}: {count}"))

    def _add_parent_bed_section(self, item: QGraphicsItem) -> None:
        """Show parent bed info when a plant is selected."""
        from open_garden_planner.core.plant_renderer import is_plant_type
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if not isinstance(item, GardenItemMixin):
            return
        if not is_plant_type(item.object_type):
            return
        if item.parent_bed_id is None:
            return

        scene = item.scene()
        if scene is None:
            return

        # Find parent bed
        parent_bed = None
        for si in scene.items():
            if isinstance(si, GardenItemMixin) and si.item_id == item.parent_bed_id:
                parent_bed = si
                break

        if parent_bed is None:
            return

        bed_name = parent_bed.name or (
            get_translated_display_name(parent_bed.object_type) if parent_bed.object_type else "Bed"
        )

        row = QHBoxLayout()
        row.addWidget(QLabel(clip_line(bed_name)))

        unlink_btn = QPushButton(self.tr("Unlink"))
        unlink_btn.setFixedWidth(60)

        def _do_unlink() -> None:
            # The agent's set_parent_bed with no bed (#826): one SetParentBedCommand.
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.ui.operations.context import item_context
            from open_garden_planner.ui.operations.garden import set_parent_bed

            context = item_context(self, item, self._command_manager)
            if context is None:
                return
            try:
                set_parent_bed(
                    context, item_id=str(item.item_id), bed_id=None, allow_group_member=True
                )
            except OperationRefused as refused:
                # The button is shown only for a linked plant; a refusal (already
                # unlinked by another edit) changes nothing and needs no message.
                _logger.warning("Unlink refused: %s", refused)
            # Refresh panel
            self.set_selected_items([item])

        bind_signal(unlink_btn.clicked, _do_unlink, op="set_parent_bed")
        row.addWidget(unlink_btn)

        header = QLabel(self.tr("Parent Bed"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 6px;")
        self._form_layout.addRow(header)
        self._form_layout.addRow(row)

    def _add_arrange_section(self, items: list[QGraphicsItem]) -> None:
        """Add the Arrange row: Bring to Front/Forward, Send Backward/to Back.

        Shown for a single layered item and for the full multi-selection
        (issue #338) — follows the ``_add_parent_bed_section`` recipe (bold
        header + one button row). Journal pins are never arrangeable
        (ADR-043) and get no section at all.

        Every click funnels through the one apply seam,
        :func:`ui.canvas.arrange.build_arrange_command` — never a second
        implementation. When the scene's view already has this exact
        selection live (the common case: these are the currently selected
        canvas items), delegate to ``view.arrange_selected`` so it also
        posts the canvas status message; otherwise build + execute the
        command directly and refresh the panel the way ``_do_unlink`` does.
        """
        from open_garden_planner.core.stacking import ArrangeMode
        from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
        from open_garden_planner.ui.icons import get_icon

        if not items or all(isinstance(it, JournalPinItem) for it in items):
            return

        def _make_handler(mode: "ArrangeMode") -> Callable[[], None]:
            def _do_arrange() -> None:
                scene = items[0].scene()
                if scene is None:
                    return

                for view in scene.views():
                    if hasattr(view, "arrange_selected") and set(
                        scene.selectedItems()
                    ) == set(items):
                        view.arrange_selected(mode)
                        return

                # The body arrange_objects and every arrange surface share (#817, #826).
                from open_garden_planner.ui.operations.context import item_context
                from open_garden_planner.ui.operations.selection import arrange_items

                context = item_context(self, items[0], self._command_manager)
                if context is None:
                    return
                if arrange_items(context, list(items), mode).command is None:
                    return
                # Refresh panel
                self.set_selected_items(list(items))

            return _do_arrange

        header = QLabel(self.tr("Arrange"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 6px;")
        self._form_layout.addRow(header)

        row = QHBoxLayout()
        for object_name, icon_name, mode, label in (
            (
                "arrange_front_button",
                "arrange_front",
                ArrangeMode.BRING_TO_FRONT,
                self.tr("Bring to Front"),
            ),
            (
                "arrange_forward_button",
                "arrange_forward",
                ArrangeMode.BRING_FORWARD,
                self.tr("Bring Forward"),
            ),
            (
                "arrange_backward_button",
                "arrange_backward",
                ArrangeMode.SEND_BACKWARD,
                self.tr("Send Backward"),
            ),
            (
                "arrange_back_button",
                "arrange_back",
                ArrangeMode.SEND_TO_BACK,
                self.tr("Send to Back"),
            ),
        ):
            btn = QPushButton()
            icon = get_icon(icon_name)
            if icon is not None:
                btn.setIcon(icon)
            else:
                btn.setText(label)
            btn.setToolTip(label)
            btn.setAccessibleName(label)
            btn.setObjectName(object_name)
            # Four dialog-width buttons (4 x 110 px) are wider than the panel,
            # and the form has no horizontal scroll bar: the row and every
            # field above it were cut at the right edge (#796).
            set_compact(btn)
            bind_signal(btn.clicked, _make_handler(mode), op="arrange_objects")
            row.addWidget(btn)

        self._form_layout.addRow(row)

    @staticmethod
    def _position_xy(item: QGraphicsItem) -> tuple[float, float]:
        """Scene-space top-left of the item's geometric frame (CAD bottom-left).

        In scene coords (Y-down) the geometric frame's topLeft is the visual
        bottom-left after the Y-flip, matching the datum used by the canvas
        clamp (``scene_frame_rect``, #1044/#1119) so a plant's spacing ring
        does not shift its reported Position. Shared by the field builder and
        its refresher so a canvas drag/undo updates the spin boxes without a
        rebuild (#206).
        """
        top_left_scene = scene_frame_rect(item).topLeft()
        return top_left_scene.x(), top_left_scene.y()

    def _add_geometry_properties(self, item: QGraphicsItem) -> None:
        """Add geometry property fields.

        Args:
            item: Item to show geometry for
        """
        # Position (editable X, Y) - use top-left corner of bounding box in scene coords
        # This corresponds to visual bottom-left after Y-flip (CAD origin)
        bottom_left_x, bottom_left_y = self._position_xy(item)

        # Create horizontal layout for X and Y spin boxes
        pos_layout = QHBoxLayout()
        pos_layout.setSpacing(8)
        pos_layout.setContentsMargins(0, 0, 0, 0)
        pos_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        # X coordinate
        x_spin = LengthSpinBox(LengthStyle.AUTO)
        x_spin.setRange(-100000.0, 100000.0)
        x_spin.setDecimals(1)
        x_spin.setSingleStep(10.0)
        x_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        x_spin.setPrefix("X: ")
        x_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        _style_numeric_field(x_spin)
        x_spin.setValue(bottom_left_x)
        pos_layout.addWidget(x_spin)

        # Y coordinate
        y_spin = LengthSpinBox(LengthStyle.AUTO)
        y_spin.setRange(-100000.0, 100000.0)
        y_spin.setDecimals(1)
        y_spin.setSingleStep(10.0)
        y_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        y_spin.setPrefix("Y: ")
        y_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        _style_numeric_field(y_spin)
        y_spin.setValue(bottom_left_y)
        pos_layout.addWidget(y_spin)

        # Connect after both spin boxes are created
        bind_signal(
            x_spin.valueChanged,
            lambda _: self._on_position_changed(item, x_spin, y_spin),
            op="set_object_position",
        )
        bind_signal(
            y_spin.valueChanged,
            lambda _: self._on_position_changed(item, x_spin, y_spin),
            op="set_object_position",
        )

        # Hug the two 120 px fields rather than stretching across the column.
        pos_widget = QWidget()
        pos_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        pos_widget.setLayout(pos_layout)
        self._form_layout.addRow(self.tr("Position:"), pos_widget)

        # Keep Position in sync after a canvas drag / undo (no rebuild) (#206).
        self._register_refresh(
            x_spin, lambda s=x_spin, it=item: s.setValue(self._position_xy(it)[0])
        )
        self._register_refresh(
            y_spin, lambda s=y_spin, it=item: s.setValue(self._position_xy(it)[1])
        )

        # Type-specific geometry (editable — read-only when timeline growth governs a plant)
        if isinstance(item, CircleItem):
            diameter_spin = LengthSpinBox(LengthStyle.PLANT_SIZE if is_plant_type(item.object_type) else LengthStyle.AUTO)
            diameter_spin.setRange(1.0, 100000.0)
            diameter_spin.setDecimals(1)
            diameter_spin.setSingleStep(10.0)
            diameter_spin.setSuffix(" cm")
            _style_numeric_field(diameter_spin)
            diameter_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            diameter_spin.setAlignment(Qt.AlignmentFlag.AlignRight)

            growth_diameter_tip = self.tr(
                "Controlled by the growth curve at the plan date — edit in Plant Details."
            )

            def refresh_diameter(s: QDoubleSpinBox = diameter_spin, it: CircleItem = item) -> None:
                from open_garden_planner.core.growth_model import decimals_for_display_cm

                size_locked = is_plant_type(it.object_type) and it._is_size_locked_by_details()
                s.setReadOnly(size_locked)
                s.setButtonSymbols(
                    QDoubleSpinBox.ButtonSymbols.NoButtons
                    if size_locked
                    else QDoubleSpinBox.ButtonSymbols.UpDownArrows
                )
                s.setToolTip(growth_diameter_tip if size_locked else "")
                if is_plant_type(it.object_type):
                    disp_d = it._visual_plant_diameter_cm(it.radius * 2)
                    s.setMinimum(min(1.0, disp_d / 2.0) if (size_locked and disp_d > 0.0) else 1.0)
                    s.setDecimals(decimals_for_display_cm(disp_d, default=1))
                    s.setValue(disp_d)
                else:
                    s.setMinimum(1.0)
                    s.setDecimals(1)
                    s.setValue(it.radius * 2)

            def on_diameter_changed(val: float, it: CircleItem = item) -> None:
                if is_plant_type(it.object_type) and it._is_size_locked_by_details():
                    return
                self._on_dimension_changed(it, 'circle_diameter', val)

            refresh_diameter()
            bind_signal(
                diameter_spin.valueChanged,
                on_diameter_changed,
                op="resize_object",
            )
            self._form_layout.addRow(self.tr("Diameter:"), diameter_spin)
            self._register_refresh(diameter_spin, refresh_diameter)
        elif isinstance(item, RectangleItem):
            rect = item.rect()
            size_layout = QHBoxLayout()
            size_layout.setSpacing(8)
            size_layout.setContentsMargins(0, 0, 0, 0)
            size_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

            w_spin = LengthSpinBox(LengthStyle.AUTO)
            w_spin.setRange(1.0, 100000.0)
            w_spin.setDecimals(1)
            w_spin.setSingleStep(10.0)
            w_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            w_spin.setPrefix(self.tr("W: "))
            w_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            _style_numeric_field(w_spin)
            w_spin.setValue(rect.width())
            size_layout.addWidget(w_spin)

            h_spin = LengthSpinBox(LengthStyle.AUTO)
            h_spin.setRange(1.0, 100000.0)
            h_spin.setDecimals(1)
            h_spin.setSingleStep(10.0)
            h_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            h_spin.setPrefix(self.tr("H: "))
            h_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            _style_numeric_field(h_spin)
            h_spin.setValue(rect.height())
            size_layout.addWidget(h_spin)

            bind_signal(
                w_spin.valueChanged,
                lambda _: self._on_dimension_changed(item, 'rect_size', None, w_spin, h_spin),
                op="resize_object",
            )
            bind_signal(
                h_spin.valueChanged,
                lambda _: self._on_dimension_changed(item, 'rect_size', None, w_spin, h_spin),
                op="resize_object",
            )

            size_widget = QWidget()
            size_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            size_widget.setLayout(size_layout)
            self._form_layout.addRow(self.tr("Size:"), size_widget)
            self._register_refresh(
                w_spin, lambda s=w_spin, it=item: s.setValue(it.rect().width())
            )
            self._register_refresh(
                h_spin, lambda s=h_spin, it=item: s.setValue(it.rect().height())
            )
        elif isinstance(item, EllipseItem):
            rect = item.rect()
            axes_layout = QHBoxLayout()
            axes_layout.setSpacing(8)
            axes_layout.setContentsMargins(0, 0, 0, 0)
            axes_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

            rx_spin = LengthSpinBox(LengthStyle.AUTO)
            rx_spin.setRange(0.5, 100000.0)
            rx_spin.setDecimals(1)
            rx_spin.setSingleStep(5.0)
            rx_spin.setSuffix(" cm")
            rx_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            rx_spin.setPrefix("X: ")
            rx_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            _style_numeric_field(rx_spin)
            rx_spin.setValue(rect.width() / 2)
            axes_layout.addWidget(rx_spin)

            ry_spin = LengthSpinBox(LengthStyle.AUTO)
            ry_spin.setRange(0.5, 100000.0)
            ry_spin.setDecimals(1)
            ry_spin.setSingleStep(5.0)
            ry_spin.setSuffix(" cm")
            ry_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            ry_spin.setPrefix("Y: ")
            ry_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            _style_numeric_field(ry_spin)
            ry_spin.setValue(rect.height() / 2)
            axes_layout.addWidget(ry_spin)

            bind_signal(
                rx_spin.valueChanged,
                lambda _: self._on_dimension_changed(item, 'ellipse_axes', None, rx_spin, ry_spin),
                op="resize_object",
            )
            bind_signal(
                ry_spin.valueChanged,
                lambda _: self._on_dimension_changed(item, 'ellipse_axes', None, rx_spin, ry_spin),
                op="resize_object",
            )

            axes_widget = QWidget()
            axes_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            axes_widget.setLayout(axes_layout)
            self._form_layout.addRow(self.tr("Semi-axes:"), axes_widget)
            self._register_refresh(
                rx_spin, lambda s=rx_spin, it=item: s.setValue(it.rect().width() / 2)
            )
            self._register_refresh(
                ry_spin, lambda s=ry_spin, it=item: s.setValue(it.rect().height() / 2)
            )

    def _add_grid_properties(self, item: QGraphicsItem) -> None:
        """Add grid overlay controls (bed types only)."""
        if not hasattr(item, "object_type") or not is_bed_type(item.object_type):
            return

        separator = QLabel(self.tr("Grid Overlay"))
        set_text_role(separator, "h2")
        separator.setStyleSheet("margin-top: 8px;")
        self._form_layout.addRow(separator)

        # Enable checkbox
        grid_check = QCheckBox(self.tr("Show grid"))
        grid_check.setChecked(item.grid_enabled)

        # Cell count (read-only)
        cell_count_label: QLabel | None = None
        if hasattr(item, "grid_cell_count"):
            cell_count_label = QLabel(str(item.grid_cell_count()))

        # Spacing spinbox
        spacing_spin = LengthSpinBox(LengthStyle.AUTO)
        spacing_spin.setRange(1.0, 200.0)
        spacing_spin.setSuffix(" cm")
        spacing_spin.setDecimals(1)
        _style_numeric_field(spacing_spin)
        spacing_spin.setValue(item.grid_spacing)

        def on_grid_check(checked: bool) -> None:
            if self._updating:
                return
            if not self._commit_edit(item, {"grid_enabled": checked}):
                return
            if cell_count_label is not None:
                cell_count_label.setText(str(item.grid_cell_count()))

        def on_spacing_changed(val: float) -> None:
            if self._updating:
                return
            if not self._commit_edit(item, {"grid_spacing_cm": val}):
                return
            if cell_count_label is not None:
                cell_count_label.setText(str(item.grid_cell_count()))

        bind_signal(grid_check.toggled, on_grid_check, op="set_object_properties")
        bind_signal(spacing_spin.valueChanged, on_spacing_changed, op="set_object_properties")

        self._form_layout.addRow(self.tr("Grid:"), grid_check)
        self._form_layout.addRow(self.tr("Spacing:"), spacing_spin)
        if cell_count_label is not None:
            self._form_layout.addRow(self.tr("Cells:"), cell_count_label)

        self._register_refresh(
            grid_check, lambda c=grid_check, it=item: c.setChecked(it.grid_enabled)
        )
        self._register_refresh(
            spacing_spin, lambda s=spacing_spin, it=item: s.setValue(it.grid_spacing)
        )
        if cell_count_label is not None:
            self._register_refresh(
                cell_count_label,
                lambda lbl=cell_count_label, it=item: lbl.setText(str(it.grid_cell_count())),
            )

    def _add_soil_depth_properties(self, item: QGraphicsItem) -> None:
        """Add soil fill depth control (beds only, issue #177).

        Containers are excluded: their fill is measured by container height
        (litres) via :meth:`_add_container_properties`, not bed soil-depth.
        """
        from open_garden_planner.core.object_types import is_container_type

        if not hasattr(item, "object_type") or not is_bed_type(item.object_type):
            return
        if is_container_type(item.object_type):
            return
        if not hasattr(item, "metadata"):
            return

        separator = QLabel(self.tr("Soil Fill"))
        set_text_role(separator, "h2")
        separator.setStyleSheet("margin-top: 8px;")
        self._form_layout.addRow(separator)

        depth_spin = LengthSpinBox(LengthStyle.AUTO)
        depth_spin.setDecimals(0)
        depth_spin.setRange(1, 200)
        depth_spin.setSuffix(" cm")
        _style_numeric_field(depth_spin)
        depth_spin.setValue(float(item.metadata.get("soil_depth_cm", 30)))
        depth_spin.setToolTip(self.tr("Fill depth used to calculate soil volume in the Shopping List"))

        def on_depth_changed(val: float) -> None:
            if self._updating:
                return
            if not self._commit_edit(item, {"soil_depth_cm": val}):
                return

        bind_signal(depth_spin.valueChanged, on_depth_changed, op="set_object_properties")
        self._form_layout.addRow(self.tr("Soil depth:"), depth_spin)
        self._register_refresh(
            depth_spin,
            lambda s=depth_spin, it=item: s.setValue(float(it.metadata.get("soil_depth_cm", 30))),
        )

    def _add_container_properties(self, item: QGraphicsItem) -> None:
        """Add container material/drainage/height/soil-volume controls (US-C3).

        Containers (pots, wall planters) measure their fill by height in litres
        and carry a material + drainage that drive a watering hint. Values live
        in ``metadata`` (additive, like bed ``soil_depth_cm``); each edit is one
        undoable command, like :meth:`_add_soil_depth_properties` (#530).
        """
        from open_garden_planner.core import container_model as cm
        from open_garden_planner.core.object_types import is_container_type

        if not hasattr(item, "object_type") or not is_container_type(item.object_type):
            return
        if not hasattr(item, "metadata"):
            return

        meta = item.metadata

        header = QLabel(self.tr("Container"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 8px;")
        self._form_layout.addRow(header)

        # Material combo — value stored is the cm.* identifier, label translated.
        material_labels = {
            cm.TERRACOTTA: self.tr("Terracotta"),
            cm.PLASTIC: self.tr("Plastic"),
            cm.WOOD: self.tr("Wood"),
            cm.METAL: self.tr("Metal"),
        }
        material_combo = QComboBox()
        _style_combo(material_combo)
        for ident in cm.MATERIALS:
            material_combo.addItem(material_labels[ident], ident)
        material_combo.setCurrentIndex(cm.MATERIALS.index(cm.container_material(meta)))
        self._form_layout.addRow(self.tr("Material:"), material_combo)

        # Drainage checkbox
        drainage_check = QCheckBox(self.tr("Has drainage holes"))
        drainage_check.setChecked(cm.container_has_drainage(meta))
        self._form_layout.addRow(self.tr("Drainage:"), drainage_check)

        # Height spin (drives auto soil volume)
        height_spin = LengthSpinBox(LengthStyle.AUTO)
        height_spin.setDecimals(0)
        height_spin.setRange(1, 300)
        height_spin.setSuffix(" cm")
        _style_numeric_field(height_spin)
        height_spin.setValue(float(cm.container_height_cm(meta)))
        self._form_layout.addRow(self.tr("Height:"), height_spin)

        # Soil volume override — 0 means "auto-compute from footprint × height".
        volume_spin = VolumeSpinBox()
        volume_spin.setRange(0.0, 100000.0)
        volume_spin.setDecimals(1)
        volume_spin.setSuffix(" L")
        _style_numeric_field(volume_spin)
        volume_spin.setSpecialValueText(self.tr("Auto"))
        override = meta.get("container_soil_volume_l")
        volume_spin.setValue(float(override) if override else 0.0)
        volume_spin.setToolTip(
            self.tr("0 = auto-compute from footprint × height; set a value to override")
        )
        self._form_layout.addRow(self.tr("Soil volume:"), volume_spin)

        # Effective volume + watering hint (read-only feedback labels)
        effective_label = QLabel()
        set_text_role(effective_label, color_role="secondary")
        self._form_layout.addRow(self.tr("Effective:"), effective_label)

        hint_label = QLabel()
        hint_label.setWordWrap(True)
        set_text_role(hint_label, color_role="success")
        hint_label.setStyleSheet("font-style: italic;")
        self._form_layout.addRow(hint_label)

        def footprint_cm2() -> float:
            area = item._compute_area_cm2() if hasattr(item, "_compute_area_cm2") else None
            return float(area) if area else 0.0

        def update_feedback() -> None:
            litres = cm.effective_soil_volume_litres(meta, footprint_cm2())
            effective_label.setText(
                volume_text(litres))
            # Translate the two atoms separately and join — never translate a
            # runtime-concatenated combined string (keeps the registered source
            # set small + non-combinatorial; see container_model.material_hint).
            hint = QCoreApplication.translate(
                "ContainerModel", cm.material_hint(cm.container_material(meta))
            )
            if not cm.container_has_drainage(meta):
                hint = hint + " " + QCoreApplication.translate(
                    "ContainerModel", cm.NO_DRAINAGE_HINT
                )
            hint_label.setText(hint)

        # These four write ``metadata`` - each through a command, so the edit is
        # one undoable step and the plan is marked modified (#530), and each
        # announces itself and repaints the item (``_commit_edit``). The
        # material and the height are what the 3D view builds a container from,
        # and the height is what its shadow is cast from. The commands come from
        # the property table (#816): an undo of a value that was never set makes
        # the key ABSENT again.
        def commit(key: str, value: Any) -> None:
            if self._updating:
                return
            if not self._commit_edit(item, {key: value}):
                return
            update_feedback()

        def on_material_changed(_index: int) -> None:
            commit("container_material", material_combo.currentData())

        def on_drainage_changed(checked: bool) -> None:
            commit("container_drainage", bool(checked))

        def on_height_changed(val: float) -> None:
            commit("container_height_cm", float(val))

        def on_volume_changed(val: float) -> None:
            # 0 is the spin's "Auto": no override
            commit("container_soil_volume_l", None if val <= 0 else float(val))

        bind_signal(
            material_combo.currentIndexChanged,
            on_material_changed,
            op="set_object_properties",
        )
        bind_signal(drainage_check.toggled, on_drainage_changed, op="set_object_properties")
        bind_signal(height_spin.valueChanged, on_height_changed, op="set_object_properties")
        bind_signal(volume_spin.valueChanged, on_volume_changed, op="set_object_properties")
        update_feedback()

        # Incremental-refresh registration (#206): push fresh model values back
        # into the live widgets without rebuilding the form.
        self._register_refresh(
            material_combo,
            lambda c=material_combo, it=item: c.setCurrentIndex(
                cm.MATERIALS.index(cm.container_material(it.metadata))
            ),
        )
        self._register_refresh(
            drainage_check,
            lambda c=drainage_check, it=item: c.setChecked(
                cm.container_has_drainage(it.metadata)
            ),
        )
        self._register_refresh(
            height_spin,
            lambda s=height_spin, it=item: s.setValue(float(cm.container_height_cm(it.metadata))),
        )
        self._register_refresh(
            volume_spin,
            lambda s=volume_spin, it=item: s.setValue(
                float(it.metadata.get("container_soil_volume_l") or 0.0)
            ),
        )
        # The derived feedback labels have no input signal of their own, so an
        # incremental refresh (e.g. after a canvas resize changes the footprint)
        # must re-run update_feedback() to keep "Effective" volume honest.
        self._register_refresh(effective_label, update_feedback)

    def _add_object_height_properties(self, item: QGraphicsItem) -> None:
        """Add the above-ground object height control (US-E2, #257).

        The spin displays the *effective* height from the Qt-free resolver
        (``core/object_height``): an explicit ``object_height_cm`` metadata
        value, else container fill height / species ``max_height_cm`` / the
        per-type default. Setting a value stores an explicit override;
        setting 0 clears it (back to automatic) — the same semantics as the
        spacing-radius field above. Edits go through ``ChangePropertyCommand``
        (one undo step, #209); the container section's edits are the same shape
        now (#530), so there is no direct metadata write left in this panel.
        """
        from open_garden_planner.core import object_height as oh
        from open_garden_planner.ui.canvas.footprints import item_has_footprint

        if not hasattr(item, "object_type") or not hasattr(item, "metadata"):
            return
        # Every item with a footprint can be GIVEN a height (#628): the field is the
        # only way to set one, so gating it on "has a height semantic already" left a
        # generic shape, an in-ground bed, a terrace or a pond unreachable. "Auto" (0)
        # stays no height, so nothing changes until the user types one.
        if not oh.shows_height_field(
            item.object_type, item.metadata, has_footprint=item_has_footprint(item)
        ):
            return

        height_spin = LengthSpinBox(LengthStyle.PLANT_SIZE if is_plant_type(item.object_type) else LengthStyle.AUTO)
        height_spin.setRange(0.0, oh.MAX_EXPLICIT_HEIGHT_CM)
        height_spin.setDecimals(0)
        height_spin.setSingleStep(10.0)
        height_spin.setSuffix(" cm")
        # Commit typed values once on Return/focus-out so typing >5,000 cm
        # (e.g. "6000") never writes intermediate prefixes ("6", "60", "600").
        height_spin.setKeyboardTracking(False)
        # Non-empty special-value text — an empty string DISABLES the feature
        # (the #231/#232 Qt trap).
        height_spin.setSpecialValueText(self.tr("Auto"))
        _style_numeric_field(height_spin)

        source_texts = {
            oh.SOURCE_CUSTOM: self.tr("Custom height (0 = back to automatic)"),
            oh.SOURCE_CONTAINER: self.tr("From container fill height"),
            oh.SOURCE_GROWN: self.tr("Grown to the plan date (0 = back to automatic)"),
            oh.SOURCE_CURRENT: self.tr("From measured current height"),
            oh.SOURCE_TARGET: self.tr("From pruned / target height"),
            oh.SOURCE_SPECIES: self.tr("From assigned species (max height)"),
            oh.SOURCE_DEFAULT: self.tr("Default for this object type"),
            # a plant without species data: 3D builds it at an estimated height (#557)
            oh.SOURCE_NONE: self.tr("No height — no shadow on the 2D plan"),
        }

        def _plan_day_for(it: QGraphicsItem) -> date | None:
            from open_garden_planner.core.sim_clock import plan_day_of

            scene = it.scene()
            return plan_day_of(scene) if scene is not None else None

        def refresh_height(s: QDoubleSpinBox = height_spin, it: QGraphicsItem = item) -> None:
            from open_garden_planner.core.growth_model import decimals_for_display_cm

            day = _plan_day_for(it)
            effective, src = oh.resolve_height(it.object_type, it.metadata, at_date=day)
            # Keep display range wide enough for tall species/pruned targets
            # (up to 10,000 cm) while user-entered overrides stay validated at
            # MAX_EXPLICIT_HEIGHT_CM (5,000 cm) (#1309).
            display_max = (
                max(oh.MAX_EXPLICIT_HEIGHT_CM, float(effective))
                if effective is not None and src != oh.SOURCE_CUSTOM
                else oh.MAX_EXPLICIT_HEIGHT_CM
            )
            if s.maximum() != display_max:
                s.setMaximum(display_max)
            s.setDecimals(decimals_for_display_cm(effective, default=0))
            s.setValue(effective if effective is not None else 0.0)
            s.setToolTip(source_texts.get(src, ""))

        def update_height_source() -> None:
            day = _plan_day_for(item)
            height_spin.setToolTip(
                source_texts.get(oh.height_source_at(item.object_type, item.metadata, day), "")
            )

        def on_height_changed(val: float) -> None:
            changed = self._on_object_height_changed(item, val)
            if not changed and val > oh.MAX_EXPLICIT_HEIGHT_CM:
                # Explicit overrides are capped at MAX_EXPLICIT_HEIGHT_CM (5,000 cm);
                # snap the readout back to the real effective height and explain why.
                with QSignalBlocker(height_spin):
                    refresh_height()
                height_spin.setToolTip(
                    self.tr("Custom height override cannot exceed {limit}").format(
                        limit=length_text(oh.MAX_EXPLICIT_HEIGHT_CM, style=LengthStyle.PLANT_SIZE)
                    )
                )
                return
            update_height_source()

        refresh_height()
        bind_signal(height_spin.valueChanged, on_height_changed, op="set_object_properties")
        self._form_layout.addRow(self.tr("Object height:"), height_spin)
        self._register_refresh(height_spin, refresh_height)

    def _on_object_height_changed(self, item: QGraphicsItem, value: float) -> bool:
        """Handle object height change with undo support (US-E2)."""
        if self._updating:
            return False

        # 0 means "no override" → clear the key (reverts to the resolver chain).
        # The table's ``object_height_cm`` row, the write ``set_object_height`` makes
        # too; ``set_object_properties`` takes the panel's 0 as "Auto" (None).
        return self._run_properties(
            item, {"object_height_cm": float(value) if value > 0.0 else None}
        )

    def _add_roof_properties(self, item: QGraphicsItem) -> None:
        """Add a building's roof style, pitch and overhang (Phase 17 L4.1, #388).

        The 3D view and sun study use the optional ``core/roof_style`` keys. The
        2D plan uses the style to draw the roof within the building outline. A
        greenhouse gets style and pitch only (#1316: no overhang row, no windows
        switch). "Automatic" (style) and "Auto" (pitch, overhang) remove the
        key, so the building falls back to the style's own value. Each edit is
        one ``ChangePropertyCommand`` (#530: ``_commit_edit``).
        """
        from open_garden_planner.core import roof_style as rs

        object_type = getattr(item, "object_type", None)
        if object_type is None or object_type.name not in rs.ROOF_STYLE_KINDS or not hasattr(item, "metadata"):
            return
        building: Any = item  # a building item: its ``metadata`` dict is the roof's home
        has_overhang = object_type.name in rs.OVERHANG_KINDS
        hint = (
            self.tr(
                "The 2D plan draws the roof style. The sun study and 3D view also use pitch and overhang."
            )
            if has_overhang
            else self.tr(
                "The 2D plan draws the roof style. The sun study and 3D view also use pitch."
            )
        )

        style_combo = QComboBox()
        _style_combo(style_combo)
        for value, text in ((None, self.tr("Automatic")), (rs.GABLE, self.tr("Gable")),
                            (rs.HIP, self.tr("Hip")), (rs.SHED, self.tr("Single slope")),
                            (rs.FLAT, self.tr("Flat"))):
            style_combo.addItem(text, value)

        def refresh_style(c: QComboBox = style_combo, it: Any = building) -> None:
            index = c.findData(rs.roof_style(it.metadata))
            c.setCurrentIndex(index if index >= 0 else 0)

        refresh_style()
        bind_signal(
            style_combo.currentIndexChanged,
            lambda _index, it=item, c=style_combo: self._on_roof_style_changed(it, c.currentData()),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Roof style:"), style_combo)
        self._explain_row(style_combo, hint)
        self._register_refresh(style_combo, refresh_style)

        pitch_spin = QDoubleSpinBox()
        # one below the least pitch: "Auto" (the spin shows only pitches it stores — 1-4°
        # read as themselves but were stored as 5°: senior review of #388)
        pitch_spin.setRange(rs.MIN_PITCH_DEG - 1.0, rs.MAX_PITCH_DEG)
        pitch_spin.setDecimals(0)
        pitch_spin.setSingleStep(1.0)
        pitch_spin.setSuffix("°")
        # Non-empty special-value text — an empty string DISABLES the feature (#231/#232)
        pitch_spin.setSpecialValueText(self.tr("Auto"))
        pitch_spin.setToolTip(hint)
        _style_numeric_field(pitch_spin)

        def refresh_pitch(s: QDoubleSpinBox = pitch_spin, it: Any = building) -> None:
            s.setValue(rs.roof_pitch_deg(it.metadata) or s.minimum())

        refresh_pitch()
        bind_signal(
            pitch_spin.valueChanged,
            lambda value,
            it=item: self._on_roof_pitch_changed(it, value),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Roof pitch:"), pitch_spin)
        self._explain_row(pitch_spin, hint)
        self._register_refresh(pitch_spin, refresh_pitch)

        if has_overhang:
            overhang_spin = LengthSpinBox(LengthStyle.AUTO)
            overhang_spin.setRange(-1.0, rs.MAX_OVERHANG_CM)  # -1: "Auto" (0 is a real overhang)
            overhang_spin.setDecimals(0)
            overhang_spin.setSingleStep(5.0)
            overhang_spin.setSuffix(" cm")
            overhang_spin.setSpecialValueText(self.tr("Auto"))
            overhang_spin.setToolTip(hint)
            _style_numeric_field(overhang_spin)

            def refresh_overhang(s: QDoubleSpinBox = overhang_spin, it: Any = building) -> None:
                overhang = rs.roof_overhang_cm(it.metadata)
                s.setValue(-1.0 if overhang is None else overhang)

            refresh_overhang()
            bind_signal(
                overhang_spin.valueChanged,
                lambda value,
                it=item: self._on_roof_overhang_changed(it, value),
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Roof overhang:"), overhang_spin)
            self._explain_row(overhang_spin, hint)
            self._register_refresh(overhang_spin, refresh_overhang)

            # #806: lit windows at night (3D view) - off unless the user says so
            from open_garden_planner.core.building_lights import windows_lit

            lit_check = QCheckBox(self.tr("Lit at night"))
            lit_hint = self.tr(
                "The 3D view shows this building's windows glowing warm at night, "
                "when the garden lights come on."
            )
            lit_check.setToolTip(lit_hint)

            def refresh_lit(c: QCheckBox = lit_check, it: Any = building) -> None:
                c.setChecked(windows_lit(it.metadata))

            refresh_lit()
            bind_signal(
                lit_check.toggled,
                lambda checked,
                it=item: self._on_windows_lit_changed(it, checked),
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Windows:"), lit_check)
            self._explain_row(lit_check, lit_hint)
            self._register_refresh(lit_check, refresh_lit)

    def _explain_row(self, field: QWidget, hint: str) -> None:
        """Put ``hint`` on the row label Qt made for ``field`` (its buddy) and on the
        field's accessible description: a combo's own tooltip is its current text (#596),
        so the label carries what the row is for."""
        label = self._form_layout.labelForField(field)
        assert label is not None, "call after addRow(text, field)"
        label.setToolTip(hint)
        field.setAccessibleDescription(hint)

    def _commit_property(self, item: Any, key: str, value: object) -> None:
        """One table property edit (#816) as one undoable, announced step."""
        if self._updating:
            return
        self._commit_edit(item, {key: value})

    def _on_windows_lit_changed(self, item: Any, checked: bool) -> None:
        self._commit_property(item, "windows_lit", bool(checked))

    def _on_roof_style_changed(self, item: Any, value: object) -> None:
        self._commit_property(item, "roof_style", value)

    def _on_roof_pitch_changed(self, item: Any, value: float) -> None:
        from open_garden_planner.core import roof_style as rs

        # below the least pitch is the spin's "Auto"
        new = min(rs.MAX_PITCH_DEG, float(value)) if value >= rs.MIN_PITCH_DEG else None
        self._commit_property(item, "roof_pitch_deg", new)

    def _on_roof_overhang_changed(self, item: Any, value: float) -> None:
        # -1 is the spin's "Auto" (0 is a real overhang)
        self._commit_property(item, "roof_overhang_cm", float(value) if value >= 0.0 else None)

    def _add_spacing_properties(self, item: QGraphicsItem) -> None:
        """Add plant spacing radius control (plant types only)."""
        if not isinstance(item, CircleItem):
            return
        from open_garden_planner.core.plant_renderer import is_plant_type

        if not is_plant_type(getattr(item, 'object_type', None)):
            return

        spacing_spin = LengthSpinBox(LengthStyle.PLANT_SIZE)
        spacing_spin.setRange(0.0, 10000.0)
        spacing_spin.setDecimals(1)
        spacing_spin.setSingleStep(5.0)
        spacing_spin.setSuffix(" cm")
        spacing_spin.setSpecialValueText(self.tr("—"))  # Show dash when 0 (no data)
        _style_numeric_field(spacing_spin)
        effective = item.effective_spacing_radius()
        spacing_spin.setValue(effective if effective is not None else 0.0)
        spacing_spin.setToolTip(self.tr("Recommended spacing radius (half of plant spread)"))
        bind_signal(
            spacing_spin.valueChanged,
            lambda val, it=item: self._on_spacing_changed(it, val),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Spacing radius:"), spacing_spin)
        self._register_refresh(
            spacing_spin,
            lambda s=spacing_spin, it=item: s.setValue(
                eff if (eff := it.effective_spacing_radius()) is not None else 0.0
            ),
        )

        # Frost protection tristate checkbox (US-12.2)
        frost_check = QCheckBox(self.tr("Needs frost protection"))
        frost_check.setTristate(True)
        state_map = {
            True: Qt.CheckState.Checked,
            False: Qt.CheckState.Unchecked,
            None: Qt.CheckState.PartiallyChecked,
        }
        frost_check.setCheckState(
            state_map.get(
                getattr(item, "frost_protection_needed", None),
                Qt.CheckState.PartiallyChecked,
            )
        )
        frost_check.setToolTip(
            self.tr(
                "Override frost sensitivity:\n"
                "checked = always protect, unchecked = never protect, "
                "indeterminate = use the plant database default"
            )
        )
        bind_signal(
            frost_check.checkStateChanged,
            lambda state, it=item: self._on_frost_protection_changed(it, state),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Frost protection:"), frost_check)
        self._register_refresh(
            frost_check,
            lambda c=frost_check, sm=state_map, it=item: c.setCheckState(
                sm.get(getattr(it, "frost_protection_needed", None), Qt.CheckState.PartiallyChecked)
            ),
        )

    # ── Custom 3D plant recipe (ADR-089, FR-RECIPE-06) ────────────────────────

    @staticmethod
    def _recipe_inputs(item: QGraphicsItem) -> tuple[str, str, str | None, object, object] | None:
        """``(kind, species, category, species_override, instance_override)`` of a plant
        item that can carry a recipe, else ``None``."""
        from open_garden_planner.core.plant_art.recipe_edit import recipe_inputs

        return recipe_inputs(item)

    def _add_plant_recipe_properties(self, item: QGraphicsItem) -> None:
        """Show and edit the plant's effective 3D recipe (specimen over species).

        Every edit becomes ONE ``SetPlantRecipeCommand`` writing the specimen override
        (``plant_instance``); "Reset to species default" clears it, leaving the species
        recipe (or the bundled one). The values are validated by
        ``plant_art.recipe_edit`` - the same bounds the agent tool enforces.
        """
        from open_garden_planner.core.plant_art import recipe_edit as re_

        inputs = self._recipe_inputs(item)
        if inputs is None or re_.effective_recipe(*inputs) is None:
            return

        def view() -> re_.RecipeView:
            fresh = self._recipe_inputs(item)
            current = re_.effective_recipe(*fresh) if fresh is not None else None
            assert current is not None
            return current

        header = QLabel(self.tr("3D Recipe"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 6px;")
        self._form_layout.addRow(header)

        status = QLabel()
        self._form_layout.addRow(status)

        def status_text(v: re_.RecipeView) -> str:
            if v.specimen_overridden:
                return self.tr("Custom recipe for this plant")
            if v.species_overridden:
                return self.tr("Species recipe")
            return self.tr("Species default")

        initial = view()
        status.setText(status_text(initial))

        archetype = QComboBox()
        labels = {
            "allium": self.tr("Allium (round flower head)"),
            "canopy": self.tr("Tree (canopy)"),
            "climber": self.tr("Climber"),
            "conifer": self.tr("Conifer"),
            "feathery": self.tr("Feathery plant"),
            "flower": self.tr("Flower"),
            "grass": self.tr("Grass"),
            "ground": self.tr("Ground cover"),
            "head": self.tr("Flower head"),
            "hedge": self.tr("Hedge"),
            "mound": self.tr("Bush (mound)"),
            "palm": self.tr("Palm"),
            "rosette": self.tr("Rosette"),
        }
        for key in re_.archetype_choices():
            archetype.addItem(labels.get(key, key), key)
        archetype.setToolTip(self.tr("Overall growth form of the plant in the 3D view"))
        archetype.setCurrentIndex(max(0, archetype.findData(initial.archetype)))
        bind_signal(archetype.currentIndexChanged, lambda _i, it=item, c=archetype: self._on_recipe_field_changed(
                it, re_.FIELD_ARCHETYPE, c.currentData()
            ), op="set_plant_recipe")
        self._form_layout.addRow(self.tr("Growth form:"), archetype)

        stems = QSpinBox()
        lo, hi = re_.field_bounds(re_.FIELD_BASAL_STEMS)
        stems.setRange(int(lo), int(hi))
        stems.setValue(initial.basal_stems)
        stems.setKeyboardTracking(False)
        stems.setToolTip(self.tr("Number of main stems from the base (1 = single trunk)"))
        _style_numeric_field(stems)
        bind_signal(stems.valueChanged, lambda val, it=item: self._on_recipe_field_changed(it, re_.FIELD_BASAL_STEMS, int(val)), op="set_plant_recipe")
        self._form_layout.addRow(self.tr("Basal stems:"), stems)

        def percent_spin(field: tuple[str | None, str], value: float, tip: str) -> QDoubleSpinBox:
            flo, fhi = re_.field_bounds(field)
            spin = QDoubleSpinBox()
            spin.setRange(flo * 100.0, fhi * 100.0)
            spin.setDecimals(0)
            spin.setSuffix(" %")
            spin.setValue(round(value * 100.0))
            spin.setKeyboardTracking(False)
            spin.setToolTip(tip)
            _style_numeric_field(spin)
            bind_signal(spin.valueChanged, lambda val, it=item, f=field: self._on_recipe_field_changed(it, f, val / 100.0), op="set_plant_recipe")
            return spin

        fork = percent_spin(
            re_.FIELD_FORK_HEIGHT, initial.fork_height_share,
            self.tr("Height of the first fork, as a share of the plant height (0 = at the soil)"),
        )
        self._form_layout.addRow(self.tr("Fork height:"), fork)

        lean_az = QDoubleSpinBox()
        azlo, azhi = re_.field_bounds(re_.FIELD_LEAN_AZIMUTH)
        lean_az.setRange(azlo, azhi)
        lean_az.setDecimals(0)
        lean_az.setSuffix("°")
        lean_az.setObjectName("recipe_lean_azimuth")
        lean_az.setValue(round(initial.lean_azimuth_deg))
        lean_az.setKeyboardTracking(False)
        lean_az.setToolTip(
            self.tr("Direction the canopy leans towards (0° = plan up, clockwise)")
        )
        _style_numeric_field(lean_az)
        bind_signal(lean_az.valueChanged, lambda val, it=item: self._on_recipe_field_changed(it, re_.FIELD_LEAN_AZIMUTH, float(val)), op="set_plant_recipe")
        self._form_layout.addRow(self.tr("Canopy lean direction:"), lean_az)

        lean_strength = percent_spin(
            re_.FIELD_LEAN_STRENGTH, initial.lean_strength,
            self.tr("How strongly the canopy leans (0 = symmetric)"),
        )
        self._form_layout.addRow(self.tr("Canopy lean:"), lean_strength)

        reset = QPushButton(self.tr("Reset to species default"))
        reset.setEnabled(initial.specimen_overridden)
        reset.setToolTip(self.tr("Remove this plant's own recipe and use the species recipe"))
        bind_signal(reset.clicked, lambda _checked=False, it=item: self._on_recipe_reset(it), op="set_plant_recipe")
        self._form_layout.addRow(reset)

        structure_rows = (stems, fork, lean_az, lean_strength)
        structure_tip = self.tr("Only the Tree (canopy) form uses this setting.")
        own_tips = {id(widget): widget.toolTip() for widget in structure_rows}

        def sync_structure(v: re_.RecipeView) -> None:
            # Stems, fork and lean are read by the tree builder alone: for any other
            # growth form they would change nothing in 3D, so they are not offered.
            for widget in structure_rows:
                widget.setEnabled(v.reads_structure)
                widget.setToolTip(own_tips[id(widget)] if v.reads_structure else structure_tip)

        sync_structure(initial)

        def refresh_all() -> None:
            v = view()
            status.setText(status_text(v))
            reset.setEnabled(v.specimen_overridden)
            sync_structure(v)

        self._register_refresh(
            archetype, lambda: archetype.setCurrentIndex(max(0, archetype.findData(view().archetype)))
        )
        self._register_refresh(stems, lambda: stems.setValue(view().basal_stems))
        self._register_refresh(fork, lambda: fork.setValue(round(view().fork_height_share * 100.0)))
        self._register_refresh(lean_az, lambda: lean_az.setValue(round(view().lean_azimuth_deg)))
        self._register_refresh(
            lean_strength, lambda: lean_strength.setValue(round(view().lean_strength * 100.0))
        )
        self._register_refresh(status, refresh_all)

    def _write_recipe(self, item: QGraphicsItem, override: dict[str, Any] | None) -> None:
        """Set the specimen's recipe through the agent's ``set_plant_recipe`` operation.

        One body for the panel and the tool (ADR-084): it validates, refuses a group
        member, a locked layer and a no-op, and pushes ONE undo step.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.context import item_context
        from open_garden_planner.ui.operations.recipes import set_plant_recipe

        context = item_context(self, item, self._command_manager)
        if context is None:
            return
        try:
            set_plant_recipe(
                context, item_id=str(getattr(item, "item_id", "")), recipe=override, target="instance"
            )
        except OperationRefused as refused:
            _logger.info("Recipe edit refused: %s", refused)  # nothing changed
        self._refresh_field_values()

    def _on_recipe_field_changed(
        self, item: QGraphicsItem, field: tuple[str | None, str], value: Any
    ) -> None:
        """One panel edit -> the specimen's new override -> the operation."""
        if self._updating:
            return
        from open_garden_planner.core.plant_art import recipe_edit as re_

        inputs = self._recipe_inputs(item)
        if inputs is None:
            return
        current = inputs[4]
        try:
            new = re_.override_with_field(current, field, value)
        except ValueError:
            return  # out of bounds: leave the stored recipe alone
        if re_.same_recipe(new, current if isinstance(current, dict) else None):
            return
        self._write_recipe(item, new)

    def _on_recipe_reset(self, item: QGraphicsItem) -> None:
        """Clear the specimen override (back to the species recipe) as one undo step."""
        if self._updating:
            return
        inputs = self._recipe_inputs(item)
        if inputs is None or not inputs[4]:
            return
        self._write_recipe(item, None)

    def _on_frost_protection_changed(self, item: QGraphicsItem, state: Qt.CheckState) -> None:
        """Handle frost protection tristate change with undo support."""
        if self._updating:
            return
        value_map = {
            Qt.CheckState.Checked: True,
            Qt.CheckState.Unchecked: False,
            Qt.CheckState.PartiallyChecked: None,
        }
        self._run_properties(item, {"frost_protection_needed": value_map.get(state)})

    def _on_spacing_changed(self, item: QGraphicsItem, value: float) -> None:
        """Handle spacing radius change with undo support."""
        if self._updating:
            return
        # 0.0 means "no override" → clear to None (reverts to database value)
        self._run_properties(item, {"spacing_radius_cm": value if value > 0.0 else None})

    def _add_text_properties(self, item: "TextItem") -> None:
        """Add text annotation property fields.

        Args:
            item: TextItem to show properties for
        """
        header = QLabel(self.tr("Text"))
        set_text_role(header, "h2")
        header.setStyleSheet("margin-top: 4px;")
        self._form_layout.addRow(header)

        # Content (multi-line). Live-update the item on every keystroke but
        # commit one undo command after a typing pause (debounce) or on focus-out
        # (issue #210) — FocusOutTextEdit adds the editing_finished signal
        # QTextEdit lacks. Start value is captured here (field rebuilt per
        # selection). Enter inserts a newline as usual — it does not commit.
        content_edit = FocusOutTextEdit()
        self._form_layout.addRow(self.tr("Content:"), content_edit)
        self._add_editor_replacement_action(content_edit)
        self._load_content_editor(content_edit, item.content)
        content_edit.setFixedHeight(80)
        self._attach_commit_timer(
            content_edit, lambda: self._on_text_content_commit(item, content_edit)
        )
        content_edit.textChanged.connect(
            lambda: self._on_text_content_live(item, content_edit.toPlainText(), content_edit)
        )
        content_edit.editing_finished.connect(
            lambda it=item, edit=content_edit: self._on_text_content_commit(it, edit)
        )
        # Keep the start marker in sync so a later focus-edit diffs against the
        # displayed value (#206/#210).
        self._register_refresh(
            content_edit,
            lambda e=content_edit, it=item: self._load_content_editor(e, it.content),
        )

        # Font family
        font_combo = QFontComboBox()
        _style_combo(font_combo)
        font_combo.setCurrentFont(item.font())
        bind_signal(
            font_combo.currentFontChanged,
            lambda f: self._on_text_property_changed(item, "font_family", f.family()),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Font:"), font_combo)
        self._register_refresh(
            font_combo, lambda c=font_combo, it=item: c.setCurrentFont(it.font())
        )

        # Font size: the font's height on the plan, in centimetres (#836). The
        # stored ``font_size`` is another number (points / 28.35) and stays what
        # it is; the conversion happens here, at the edge. Fonts come in whole
        # points, 1.33 cm apart, so the field shows the size the note HAS after
        # an edit (its refresher), and one step is wider than that gap.
        size_spin = LengthSpinBox(LengthStyle.AUTO)
        size_spin.setRange(
            item.em_height_for_font_size(item.MIN_FONT_SIZE),
            item.em_height_for_font_size(_TEXT_MAX_FONT_SIZE),
        )
        size_spin.setSingleStep(_TEXT_SIZE_STEP_CM)
        size_spin.setDecimals(0)
        size_spin.setSuffix(" cm")
        size_spin.setToolTip(self.tr(
            "Font height on the plan. Capital letters are about 70 % as tall. "
            "The text takes the nearest available size."
        ))
        _style_numeric_field(size_spin)
        size_spin._ogp_text_size = True  # type: ignore[attr-defined]
        size_spin.setValue(item.em_height_cm)
        bind_signal(
            size_spin.valueChanged,
            lambda v: self._on_text_property_changed(item, "font_size_cm", v),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Size:"), size_spin)
        self._register_refresh(
            size_spin, lambda s=size_spin, it=item: s.setValue(it.em_height_cm)
        )

        # Bold / Italic row
        style_row = QHBoxLayout()
        bold_check = QCheckBox(self.tr("Bold"))
        bold_check.setChecked(item.bold)
        bind_signal(
            bold_check.toggled,
            lambda v: self._on_text_property_changed(item, "bold", v),
            op="set_object_properties",
        )
        italic_check = QCheckBox(self.tr("Italic"))
        italic_check.setChecked(item.italic)
        bind_signal(
            italic_check.toggled,
            lambda v: self._on_text_property_changed(item, "italic", v),
            op="set_object_properties",
        )
        style_row.addWidget(bold_check)
        style_row.addWidget(italic_check)
        style_row.addStretch()
        self._form_layout.addRow(self.tr("Style:"), style_row)
        self._register_refresh(bold_check, lambda c=bold_check, it=item: c.setChecked(it.bold))
        self._register_refresh(italic_check, lambda c=italic_check, it=item: c.setChecked(it.italic))

        # Text color
        color_btn = ColorButton(item.text_color)
        bind_signal(
            color_btn.clicked,
            lambda: self._on_text_color_changed(item, color_btn),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Color:"), color_btn)
        self._register_refresh(
            color_btn, lambda b=color_btn, it=item: b.set_color(it.text_color)
        )

    def _add_editor_replacement_action(self, edit: QLineEdit | QTextEdit) -> None:
        """A long record stays intact until the user opts into replacing it."""
        replace = QPushButton(self.tr("Replace full value"))
        self._form_layout.addRow(replace)
        edit._ogp_replace_button = replace  # type: ignore[attr-defined]

        def start_replacement() -> None:
            with QSignalBlocker(edit):
                edit.clear()
            edit._ogp_editor_display = ""  # type: ignore[attr-defined]
            edit.setReadOnly(False)
            replace.hide()
            edit.setFocus()

        bind_signal(
            replace.clicked,
            start_replacement,
            view_only="Unlocks the field for a new value; the field's own commit writes.",
        )

    @staticmethod
    def _editor_value(edit: QLineEdit | QTextEdit, value: str) -> str:
        oversized = len(value) > _MAX_FULL_EDITOR_CHARS
        if isinstance(edit, QLineEdit) and not oversized:
            # Qt's maxLength counts UTF-16 code units, not Python characters.
            units = len(value.encode("utf-16-le", errors="surrogatepass")) // 2
            oversized = units > edit.maxLength()
        edit.setReadOnly(oversized)
        edit._ogp_replace_button.setVisible(oversized)  # type: ignore[attr-defined]
        return bound_display_text(value) if oversized else value

    @staticmethod
    def _load_content_editor(edit: QTextEdit, content: str) -> None:
        edit.setPlainText(PropertiesPanel._editor_value(edit, content))
        edit._ogp_content_start = content  # type: ignore[attr-defined]
        edit._ogp_editor_display = edit.toPlainText()  # type: ignore[attr-defined]

    def _on_text_content_live(self, item: "TextItem", value: str, edit: QTextEdit) -> None:
        """Live-apply text content as the user types (visual only, no command).

        The single undo command is committed by _on_text_content_commit after a
        typing pause (debounce) or on focus-out (issue #210). Guarded by
        _updating so the programmatic setPlainText during a rebuild does not
        mutate the item.
        """
        if self._updating or edit.isReadOnly():
            return
        if value == getattr(edit, "_ogp_editor_display", None):
            value = getattr(edit, "_ogp_content_start", value)
        item.content = value
        timer = getattr(edit, '_ogp_commit_timer', None)
        if timer is not None:
            timer.start()  # (re)start the debounce — commit when typing pauses

    def _on_text_content_commit(self, item: "TextItem", edit: QTextEdit) -> None:
        """Commit a text-content edit as one undo step (debounce or focus-out)."""
        timer = getattr(edit, '_ogp_commit_timer', None)
        if timer is not None:
            timer.stop()
        if self._updating or self._command_manager is None or edit.isReadOnly():
            return
        old_content = getattr(edit, '_ogp_content_start', item.content)
        new_content = edit.toPlainText()
        if new_content == getattr(edit, "_ogp_editor_display", None):
            return
        if new_content == old_content:
            return

        # The live edit already applied new_content; register without
        # re-executing so undo restores old_content in a single step.
        cmd = property_command(item, "text_content", new_content, old=old_content)
        if cmd is not None:
            self._command_manager.register_applied(cmd)
        edit._ogp_content_start = new_content  # type: ignore[attr-defined]
        edit._ogp_editor_display = new_content  # type: ignore[attr-defined]

    def _on_text_property_changed(self, item: "TextItem", key: str, value: object) -> None:
        """A font edit from the panel: one table property (#816), one undo step.

        ``font_size_cm`` is the font's height on the plan, what the Size field
        shows (#836); the table turns it into the stored ``font_size``.
        """
        if self._updating:
            return
        self._run_text_edit(item, {key: value})

    def _on_text_color_changed(self, item: "TextItem", btn: "ColorButton") -> None:
        """Handle text color change from the color button (a cancelled dialog: no step)."""
        if self._updating:
            return
        self._run_text_edit(item, {"text_color": btn.color})

    def _run_text_edit(self, item: "TextItem", values: dict[str, Any]) -> None:
        if not self._run_properties(item, values):
            return
        scene = item.scene()
        if scene:
            scene.update()

    def _add_styling_properties(self, item: QGraphicsItem) -> None:
        """Add styling property fields.

        Args:
            item: Item to show styling for
        """
        if not isinstance(item, (RectangleItem, EllipseItem, PolygonItem, CircleItem, PolylineItem)):
            return

        # Path/fence style preset (only for polylines; a string of lights has none, L5.4)
        if isinstance(item, PolylineItem) and item.object_type != ObjectType.STRING_LIGHTS:
            style_combo = QComboBox()
            _style_combo(style_combo)
            # Add "Paths" group
            style_combo.addItem(self.tr("── Paths ──"), None)
            idx = style_combo.count() - 1
            model = style_combo.model()
            if model:
                model.item(idx).setEnabled(False)
            for pfs in [
                PathFenceStyle.NONE,
                *(style for style, info in PATH_FENCE_STYLES.items() if info.category == "path"),
            ]:
                style_combo.addItem(get_translated_path_fence_style_name(pfs), pfs)
            # Add "Fences" group
            style_combo.addItem(self.tr("── Fences ──"), None)
            idx = style_combo.count() - 1
            if model:
                model.item(idx).setEnabled(False)
            for pfs in [
                style for style, info in PATH_FENCE_STYLES.items() if info.category == "fence"
            ]:
                style_combo.addItem(get_translated_path_fence_style_name(pfs), pfs)

            current_pfs = item.path_fence_style if hasattr(item, 'path_fence_style') else PathFenceStyle.NONE
            for i in range(style_combo.count()):
                if style_combo.itemData(i) == current_pfs:
                    style_combo.setCurrentIndex(i)
                    break

            bind_signal(
                style_combo.currentIndexChanged,
                lambda: self._on_property_changed(item, 'path_fence_style', style_combo.currentData())
                if style_combo.currentData() is not None else None,
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Style:"), style_combo)
            self._register_refresh(
                style_combo,
                lambda c=style_combo, it=item: c.setCurrentIndex(
                    idx if (idx := c.findData(getattr(it, 'path_fence_style', PathFenceStyle.NONE))) >= 0
                    else c.currentIndex()
                ),
            )

        # A textured path carries the same display transform as a filled
        # object; gravel and dirt are the styles that use a pattern stroke.
        if (
            isinstance(item, PolylineItem)
            and getattr(item, "path_fence_style", None)
            in (PathFenceStyle.GRAVEL_PATH, PathFenceStyle.DIRT_PATH)
        ):
            self._add_pattern_transform_rows(item)

        # Fill color (not for polylines)
        if not isinstance(item, PolylineItem):
            def _read_fill(it=item) -> QColor:
                return it.fill_color if getattr(it, 'fill_color', None) else it.brush().color()

            fill_btn = ColorButton(_read_fill())
            bind_signal(
                fill_btn.clicked,
                lambda: self._on_color_changed(item, 'fill_color', fill_btn),
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Fill Color:"), fill_btn)
            self._register_refresh(fill_btn, lambda b=fill_btn: b.set_color(_read_fill()))

            # Fill pattern
            pattern_combo = QComboBox()
            _style_combo(pattern_combo)
            _pattern_names = {
                FillPattern.SOLID: self.tr("Solid"),
                FillPattern.GRASS: self.tr("Grass"),
                FillPattern.GRAVEL: self.tr("Gravel"),
                FillPattern.CONCRETE: self.tr("Concrete"),
                FillPattern.WOOD: self.tr("Wood"),
                FillPattern.WATER: self.tr("Water"),
                FillPattern.SOIL: self.tr("Soil"),
                FillPattern.MULCH: self.tr("Mulch"),
                FillPattern.ROOF_TILES: self.tr("Roof Tiles"),
                FillPattern.SAND: self.tr("Sand"),
                FillPattern.STONE: self.tr("Stone"),
                FillPattern.GLASS: self.tr("Glass"),
                FillPattern.HEDGE: self.tr("Hedge"),
                FillPattern.BRICK: self.tr("Brick"),
                FillPattern.BARK: self.tr("Bark"),
                FillPattern.WILDFLOWER: self.tr("Wildflower Meadow"),
                FillPattern.TERRACOTTA: self.tr("Terracotta"),
                FillPattern.PEBBLES: self.tr("Pebbles"),
                FillPattern.SLATE: self.tr("Slate"),
                FillPattern.LATTICE: self.tr("Lattice"),
                FillPattern.COMPOST: self.tr("Compost"),
                FillPattern.FLAGSTONE: self.tr("Flagstone"),
                FillPattern.CLAY: self.tr("Clay"),
                FillPattern.DECKING: self.tr("Decking"),
                FillPattern.CORTEN: self.tr("Corten steel"),
                FillPattern.MOSS: self.tr("Moss"),
            }
            for pattern in FillPattern:
                pattern_combo.addItem(_pattern_names.get(pattern, pattern.name), pattern)

            current_pattern = item.fill_pattern if hasattr(item, 'fill_pattern') else FillPattern.SOLID
            for i in range(pattern_combo.count()):
                if pattern_combo.itemData(i) == current_pattern:
                    pattern_combo.setCurrentIndex(i)
                    break

            bind_signal(
                pattern_combo.currentIndexChanged,
                lambda: self._on_property_changed(item, 'fill_pattern', pattern_combo.currentData()),
                op="set_object_properties",
            )
            self._form_layout.addRow(self.tr("Fill Pattern:"), pattern_combo)
            self._add_gravel_color_row(item, fill_btn, pattern_combo)
            self._add_mulch_color_row(item, fill_btn, pattern_combo)
            self._register_refresh(
                pattern_combo,
                lambda c=pattern_combo, it=item: c.setCurrentIndex(
                    idx if (idx := c.findData(getattr(it, 'fill_pattern', FillPattern.SOLID))) >= 0
                    else c.currentIndex()
                ),
            )

            # #1322: a raised bed's frame is its own material; its fill (colour,
            # pattern, transform) is the soil shown in 3D.
            if getattr(item, "object_type", None) == ObjectType.RAISED_BED:
                from open_garden_planner.core import raised_bed_frame as rbf

                frame_labels = {
                    "CORTEN": self.tr("Corten steel"),
                    "STONE": self.tr("Stone"),
                    "BRICK": self.tr("Brick"),
                    "FLAGSTONE": self.tr("Flagstone"),
                    "SLATE": self.tr("Slate"),
                    "CONCRETE": self.tr("Concrete"),
                    "CLAY": self.tr("Clay"),
                    "TERRACOTTA": self.tr("Terracotta"),
                }
                frame_combo = QComboBox()
                _style_combo(frame_combo)
                frame_combo.addItem(self.tr("Wood"), None)
                for material in rbf.FRAME_MATERIALS:
                    frame_combo.addItem(frame_labels[material], material)
                frame_combo.setCurrentIndex(
                    max(0, frame_combo.findData(rbf.frame_material(item.metadata)))
                )
                bind_signal(
                    frame_combo.currentIndexChanged,
                    lambda *_args: self._on_property_changed(
                        item, "raised_bed_frame_material", frame_combo.currentData()
                    ),
                    op="set_object_properties",
                )
                self._form_layout.addRow(self.tr("Frame Material:"), frame_combo)
                self._register_refresh(
                    frame_combo,
                    lambda c=frame_combo, it=item: c.setCurrentIndex(
                        max(0, c.findData(rbf.frame_material(it.metadata)))
                    ),
                )

            # A sprite paints its own art and ignores the brush, so the four
            # pattern controls are inert there (round-8 review P2). A raised
            # bed is the exception (#1322): its 3D soil shows the item's fill.
            if (
                not getattr(item, "paints_sprite", False)
                or getattr(item, "object_type", None) == ObjectType.RAISED_BED
            ):
                self._add_pattern_transform_rows(item)

        # Stroke color
        def _read_stroke(it=item) -> QColor:
            return it.stroke_color if getattr(it, 'stroke_color', None) else it.pen().color()

        stroke_btn = ColorButton(_read_stroke())
        bind_signal(
            stroke_btn.clicked,
            lambda: self._on_color_changed(item, 'stroke_color', stroke_btn),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Stroke Color:"), stroke_btn)
        self._register_refresh(stroke_btn, lambda b=stroke_btn: b.set_color(_read_stroke()))
        if isinstance(item, PolylineItem) and item.object_type != ObjectType.STRING_LIGHTS:
            # a gravel path paints its pattern in its stroke colour: the same presets
            def is_gravel_path(it: QGraphicsItem = item) -> bool:
                return getattr(it, 'path_fence_style', None) == PathFenceStyle.GRAVEL_PATH

            self._add_gravel_color_row(
                item, stroke_btn, style_combo, property_name='stroke_color',
                applies=is_gravel_path,
            )

        # Stroke width — a line's (a path's, a fence's) is its width on the ground, in cm
        is_line = isinstance(item, PolylineItem)
        width_spin = LengthSpinBox() if is_line else QDoubleSpinBox()
        is_path = is_line and getattr(item, "object_type", None) == ObjectType.PATH
        width_spin.setRange(MIN_STROKE_WIDTH, MAX_LINE_WIDTH_CM if is_path
                            else MAX_FENCE_WIDTH_CM if is_line else MAX_STROKE_WIDTH)
        width_spin.setSingleStep(5.0 if is_line else 0.5)
        width_spin.setDecimals(1)
        width_spin.setSuffix(" cm" if is_line else " px")
        _style_numeric_field(width_spin)
        width_spin.setValue(
            item.stroke_width if hasattr(item, 'stroke_width') and item.stroke_width else item.pen().widthF()
        )
        bind_signal(
            width_spin.valueChanged,
            lambda val: self._on_property_changed(item, 'stroke_width', val),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Stroke Width:"), width_spin)
        self._register_refresh(
            width_spin,
            lambda s=width_spin, it=item: s.setValue(
                it.stroke_width if getattr(it, 'stroke_width', None) else it.pen().widthF()
            ),
        )

        # Stroke style
        stroke_style_combo = QComboBox()
        _style_combo(stroke_style_combo)
        _style_names = {
            StrokeStyle.SOLID: self.tr("Solid"),
            StrokeStyle.DASHED: self.tr("Dashed"),
            StrokeStyle.DOTTED: self.tr("Dotted"),
            StrokeStyle.DASH_DOT: self.tr("Dash Dot"),
        }
        for style in StrokeStyle:
            stroke_style_combo.addItem(_style_names.get(style, style.name), style)

        current_style = item.stroke_style if hasattr(item, 'stroke_style') else StrokeStyle.SOLID
        for i in range(stroke_style_combo.count()):
            if stroke_style_combo.itemData(i) == current_style:
                stroke_style_combo.setCurrentIndex(i)
                break

        bind_signal(
            stroke_style_combo.currentIndexChanged,
            lambda: self._on_property_changed(item, 'stroke_style', stroke_style_combo.currentData()),
            op="set_object_properties",
        )
        self._form_layout.addRow(self.tr("Stroke Style:"), stroke_style_combo)
        self._register_refresh(
            stroke_style_combo,
            lambda c=stroke_style_combo, it=item: c.setCurrentIndex(
                idx if (idx := c.findData(getattr(it, 'stroke_style', StrokeStyle.SOLID))) >= 0
                else c.currentIndex()
            ),
        )

    def _add_pattern_transform_rows(self, item: QGraphicsItem) -> None:
        """The display-only pattern angle/scale/offset controls (issue #665)."""
        # Pattern transform (issue #665): move/turn/resize the texture only,
        # never the object. Geometry, area and snapping are untouched.
        transform = getattr(item, 'fill_transform', FillTransform())

        angle_spin = QDoubleSpinBox()
        angle_spin.setRange(-360.0, 360.0)
        angle_spin.setDecimals(1)
        angle_spin.setSingleStep(5.0)
        angle_spin.setSuffix("°")  # a unit symbol, not translated (cf. " cm")
        angle_spin.setToolTip(
            self.tr(
                "Turns the 2D texture only; the object's geometry and "
                "measurements stay unchanged"
            )
        )
        angle_spin.setValue(transform.angle_deg)
        self._form_layout.addRow(self.tr("Pattern Angle:"), angle_spin)

        scale_spin = QDoubleSpinBox()
        scale_spin.setRange(0.1, 20.0)
        scale_spin.setDecimals(2)
        scale_spin.setSingleStep(0.1)
        scale_spin.setValue(transform.scale)
        self._form_layout.addRow(self.tr("Pattern Scale:"), scale_spin)

        x_spin = LengthSpinBox(LengthStyle.AUTO)
        x_spin.setRange(-10000.0, 10000.0)
        x_spin.setDecimals(1)
        x_spin.setSingleStep(1.0)
        x_spin.setSuffix(" cm")
        x_spin.setPrefix("X ")  # an axis label, not translated
        x_spin.setValue(transform.offset_x_cm)
        y_spin = LengthSpinBox(LengthStyle.AUTO)
        y_spin.setRange(-10000.0, 10000.0)
        y_spin.setDecimals(1)
        y_spin.setSingleStep(1.0)
        y_spin.setSuffix(" cm")
        y_spin.setPrefix("Y ")  # an axis label, not translated
        y_spin.setValue(transform.offset_y_cm)
        for spin in (angle_spin, scale_spin, x_spin, y_spin):
            _style_numeric_field(spin)
        offset_row = QHBoxLayout()
        offset_row.addWidget(x_spin)
        offset_row.addWidget(y_spin)
        offset_widget = QWidget()
        offset_widget.setLayout(offset_row)
        self._form_layout.addRow(self.tr("Pattern Offset:"), offset_widget)

        def _read_transform(
            angle=angle_spin, scale=scale_spin, x=x_spin, y=y_spin
        ) -> FillTransform:
            return FillTransform(
                angle_deg=angle.value(),
                scale=scale.value(),
                offset_x_cm=x.value(),
                offset_y_cm=y.value(),
            )

        def _commit_transform() -> None:
            self._on_property_changed(item, 'fill_transform', _read_transform())

        for spin in (angle_spin, scale_spin, x_spin, y_spin):
            bind_signal(
                spin.valueChanged,
                lambda *_args: _commit_transform(),
                op="set_object_properties",
            )

        reset_btn = QPushButton(self.tr("Reset Pattern"))
        reset_btn.setToolTip(
            self.tr("Restore the pattern's original angle, scale and offset")
        )

        def _reset_transform() -> None:
            default = FillTransform()
            for spin, value in (
                (angle_spin, default.angle_deg),
                (scale_spin, default.scale),
                (x_spin, default.offset_x_cm),
                (y_spin, default.offset_y_cm),
            ):
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
            self._on_property_changed(item, 'fill_transform', default)

        bind_signal(reset_btn.clicked, _reset_transform, op="set_object_properties")
        self._form_layout.addRow("", reset_btn)

        def _refresh_transform(
            angle=angle_spin, scale=scale_spin, x=x_spin, y=y_spin, it=item
        ) -> None:
            value = getattr(it, 'fill_transform', FillTransform())
            for spin, field in (
                (angle, value.angle_deg),
                (scale, value.scale),
                (x, value.offset_x_cm),
                (y, value.offset_y_cm),
            ):
                spin.blockSignals(True)
                spin.setValue(field)
                spin.blockSignals(False)

        self._register_refresh(angle_spin, _refresh_transform)

    def _restore_position_spins(
        self, item: QGraphicsItem, x_spin: QDoubleSpinBox, y_spin: QDoubleSpinBox
    ) -> None:
        """Write the item's real position back into the edited fields (no signals)."""
        self._force_refresh_field_values()
        with contextlib.suppress(Exception):
            actual_x, actual_y = self._position_xy(item)
            x_spin.blockSignals(True)
            x_spin.setValue(actual_x)
            x_spin.blockSignals(False)
            y_spin.blockSignals(True)
            y_spin.setValue(actual_y)
            y_spin.blockSignals(False)

    def _on_position_changed(
        self, item: QGraphicsItem, x_spin: QDoubleSpinBox, y_spin: QDoubleSpinBox
    ) -> None:
        """Handle position change through ``set_object_position`` (#1255).

        The Position fields edit the geometric frame's top-left (CAD bottom-left,
        #1119). They run the same operation as the agent's tool with
        ``frame="geometric_top_left"``: moving a bed carries its plants, a plant
        crossing a bed edge relinks, and constraints solve in ONE undo step, as a
        drag or the nudge does. A refusal leaves the plan and stack untouched and
        puts the shown values back.
        """
        if self._updating:
            return

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.canvas.items import BackgroundImageItem
        from open_garden_planner.ui.operations.context import item_context
        from open_garden_planner.ui.operations.objects import set_object_position
        from open_garden_planner.ui.operations.plan_setup import move_background_image

        scene = item.scene()
        if scene is None:
            return

        new_scene_x = x_spin.value()
        new_scene_y = y_spin.value()

        if isinstance(item, BackgroundImageItem):
            # A background image has image_id, not item_id (#833/#1255): use its
            # operation, which holds the lock refusal and pushes one MoveItemsCommand.
            context = item_context(self, item, self._command_manager)
            if context is None:
                return
            old_x, old_y = self._position_xy(item)
            try:
                move_background_image(
                    context,
                    image_id=str(item.image_id),
                    dx=float(new_scene_x) - old_x,
                    dy=float(new_scene_y) - old_y,
                )
            except OperationRefused as refused:
                if refused.code != "unchanged":
                    view = next(
                        (v for v in scene.views() if hasattr(v, "nudge_refusal_messages")),
                        None,
                    )
                    if refused.code == "locked":
                        from open_garden_planner.core.tools.refusal_messages import (
                            common_messages,
                        )

                        self._show_status_message(common_messages()["locked_layer"], item)
                    elif view is not None:
                        self._show_status_message(
                            message_for(view.nudge_refusal_messages(), refused), item
                        )
                    else:
                        _logger.warning("Background image move refused: %s", refused)
                self._restore_position_spins(item, x_spin, y_spin)
                return
            except ValueError as error:
                _logger.debug("Background image move did not move: %s", error)
                self._restore_position_spins(item, x_spin, y_spin)
                return
            with contextlib.suppress(Exception):
                actual_x, actual_y = self._position_xy(item)
                x_spin.blockSignals(True)
                x_spin.setValue(actual_x)
                x_spin.blockSignals(False)
                y_spin.blockSignals(True)
                y_spin.setValue(actual_y)
                y_spin.blockSignals(False)
            return

        drill_view = scene.views()[0] if scene.views() else None
        movement_reason = getattr(drill_view, "drill_down_movement_reason", None)
        if (
            drill_view is not None
            and getattr(drill_view, "drill_down_item", None) is item
            and callable(movement_reason)
        ):
            reason = movement_reason(item)
            if reason is not None:
                show_message = getattr(drill_view, "set_status_message", None)
                if callable(show_message):
                    show_message(reason)
                self._restore_position_spins(item, x_spin, y_spin)
                return

        context = item_context(self, item, self._command_manager)
        if context is None:
            return
        try:
            set_object_position(
                context,
                item_id=str(item.item_id),
                x=float(new_scene_x),
                y=float(new_scene_y),
                frame="geometric_top_left",
            )
        except OperationRefused as refused:
            if refused.code == "fixed":
                self._show_status_message(
                    QCoreApplication.translate(
                        "PropertiesPanel",
                        "Locked in place: unlock to move (Fix in place constraint).",
                    ),
                    item,
                )
            elif refused.code != "unchanged":
                view = next(
                    (v for v in scene.views() if hasattr(v, "nudge_refusal_messages")),
                    None,
                )
                if view is not None:
                    self._show_status_message(
                        message_for(view.nudge_refusal_messages(), refused), item
                    )
                else:
                    _logger.warning("Position edit refused: %s", refused)
            self._restore_position_spins(item, x_spin, y_spin)
            return
        except ValueError as error:
            # apply_object_move refuses a move the canvas clamp erased (at the edge).
            _logger.debug("Position edit did not move the object: %s", error)
            self._restore_position_spins(item, x_spin, y_spin)
            return
        # Write back the actual (possibly clamped) position into the focused field.
        with contextlib.suppress(Exception):
            actual_x, actual_y = self._position_xy(item)
            x_spin.blockSignals(True)
            x_spin.setValue(actual_x)
            x_spin.blockSignals(False)
            y_spin.blockSignals(True)
            y_spin.setValue(actual_y)
            y_spin.blockSignals(False)

    def _refuse_rigid_edge_length_resize(
        self,
        item: QGraphicsItem,
        dimension_type: str,
        value: float | None,  # noqa: ARG002 - part of the shared signature
        width_spin: QDoubleSpinBox | None,
        height_spin: QDoubleSpinBox | None,
    ) -> bool:
        """Refuse only a resize that would change a rigid self edge length.

        The solver cannot enforce a rigid item's self edge length (its anchors
        translate together), and silently moving the item outside the resize
        command was the #670 round-5 P0.  A resize that leaves the constrained
        edge's own length untouched is still allowed: a TOP/BOTTOM edge survives
        a height-only change, a LEFT/RIGHT edge survives a width-only change, and
        a circle's diameter edit is refused.  The edge's axis is classified in
        the ITEM's local frame, because a rotated rectangle's scene-space edges
        are not axis-aligned (round-7 review P1).
        """
        from open_garden_planner.core.constraints import ConstraintType
        from open_garden_planner.core.measure_snapper import is_vertex_deformable

        scene = item.scene()
        graph = getattr(scene, "constraint_graph", None)
        item_id = getattr(item, "item_id", None)
        if graph is None or item_id is None or is_vertex_deformable(item):
            return False
        constraints = [
            constraint
            for constraint in graph.get_item_constraints(item_id)
            if constraint.constraint_type == ConstraintType.EDGE_LENGTH
            and constraint.anchor_a.item_id == item_id
            and constraint.anchor_b.item_id == item_id
        ]
        if not constraints:
            return False

        if dimension_type != "rect_size" or width_spin is None or height_spin is None:
            changes_any = True
        else:
            current = item.rect()  # type: ignore[attr-defined]
            changes_width = abs(float(width_spin.value()) - current.width()) > 1e-6
            changes_height = abs(float(height_spin.value()) - current.height()) > 1e-6
            changes_any = False
            from open_garden_planner.core.measure_snapper import resolve_anchor_point

            for constraint in constraints:
                first = resolve_anchor_point(
                    item,
                    constraint.anchor_a.anchor_type,
                    constraint.anchor_a.anchor_index,
                )
                second = resolve_anchor_point(
                    item,
                    constraint.anchor_b.anchor_type,
                    constraint.anchor_b.anchor_index,
                )
                if first is None or second is None:
                    changes_any = True  # unknown geometry → keep the refusal
                    break
                # Local frame: a rotated rectangle's scene-space edge is not
                # axis-aligned, so width/height must be judged before the item
                # transform (round-7 review P1).
                first_local = item.mapFromScene(first)
                second_local = item.mapFromScene(second)
                edge_is_horizontal = abs(first_local.x() - second_local.x()) >= abs(
                    first_local.y() - second_local.y()
                )
                if (changes_width if edge_is_horizontal else changes_height):
                    changes_any = True
                    break

        if not changes_any:
            return False
        self._show_status_message(
            self.tr(
                "Cannot resize this shape: its edge length is constrained. "
                "Remove the constraint first."
            ),
            item,
        )
        # The typed value was never applied; put the field back on the model.
        self._force_refresh_field_values()
        return True

    def _show_status_message(self, message: str, item: QGraphicsItem) -> None:
        """Show *message* in the canvas view's status bar, if one is attached."""
        scene = item.scene()
        if scene is None:
            return
        views = scene.views()
        target = views[0] if views else None
        if target is not None and hasattr(target, "set_status_message"):
            target.set_status_message(message)

    def _on_dimension_changed(
        self,
        item: QGraphicsItem,
        dimension_type: str,
        value: float | None = None,
        width_spin: QDoubleSpinBox | None = None,
        height_spin: QDoubleSpinBox | None = None,
    ) -> None:
        """Handle dimension (width/height/diameter) change with undo support.

        Args:
            item: Item being resized
            dimension_type: 'circle_diameter' or 'rect_size'
            value: New diameter value (for circles)
            width_spin: Width spin box (for rectangles)
            height_spin: Height spin box (for rectangles)
        """
        if self._updating:
            return
        if self._refuse_rigid_edge_length_resize(
            item, dimension_type, value, width_spin, height_spin
        ):
            return

        # The three dimension branches resolve the shape's target dimensions and
        # then run resize_object(panel_edit=True), the same operation the agent's
        # resize_object tool uses (#1255). panel_edit keeps the panel's own
        # anchor and live-constraint semantics (#825 step 4: the solve rides in
        # the resize's ONE undo step; #443: bed membership re-decides too).
        width: float | None = None
        height: float | None = None
        radius: float | None = None
        if dimension_type == 'circle_diameter' and isinstance(item, CircleItem):
            new_diameter = value
            if new_diameter is None or new_diameter <= 0:
                return
            radius = new_diameter / 2.0

        elif (
            dimension_type == 'rect_size'
            and isinstance(item, RectangleItem)
            and width_spin is not None
            and height_spin is not None
        ):
            width = float(width_spin.value())
            height = float(height_spin.value())
            if width <= 0 or height <= 0:
                return

        elif (
            dimension_type == 'ellipse_axes'
            and isinstance(item, EllipseItem)
            and width_spin is not None
            and height_spin is not None
        ):
            # The spin boxes hold SEMI-axes; everything stored is a full extent.
            new_rx = float(width_spin.value())
            new_ry = float(height_spin.value())
            if new_rx <= 0 or new_ry <= 0:
                return
            width, height = new_rx * 2.0, new_ry * 2.0

        else:
            return

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import (
            common_messages,
            message_for,
        )
        from open_garden_planner.ui.operations.context import item_context
        from open_garden_planner.ui.operations.geometry import (
            resize_detached_item,
            resize_object,
        )

        scene = item.scene()
        if scene is None:
            resize_detached_item(
                item,
                width=width,
                height=height,
                radius=radius,
                command_manager=self._command_manager,
            )
            return
        context = item_context(self, item, self._command_manager)
        if context is None:
            return
        try:
            resize_object(
                context,
                item_id=str(item.item_id),
                width=width,
                height=height,
                radius=radius,
                panel_edit=True,
            )
        except OperationRefused as refused:
            view = next((v for v in scene.views() if hasattr(v, "nudge_refusal_messages")), None)
            messages = view.nudge_refusal_messages() if view is not None else common_messages()
            self._show_status_message(message_for(messages, refused), item)
            _logger.debug("Resize edit refused: %s", refused)
            self._force_refresh_field_values()
        except ValueError as error:
            _logger.debug("Resize edit did not resize: %s", error)
            self._force_refresh_field_values()

    def _attach_commit_timer(self, edit: QWidget, on_commit: Callable[[], None]) -> None:
        """Attach a single-shot debounce timer that commits a free-text edit.

        The timer is stored on the widget as ``_ogp_commit_timer`` (restarted on
        each keystroke by the live handler, stopped by the commit handler). The
        same ``on_commit`` callback is also queued in ``_pending_text_commits``
        so a rebuild flushes the edit before the widget is destroyed. See
        _TEXT_COMMIT_DEBOUNCE_MS (issue #210).
        """
        timer = QTimer(edit)
        timer.setSingleShot(True)
        timer.setInterval(_TEXT_COMMIT_DEBOUNCE_MS)
        timer.timeout.connect(on_commit)
        edit._ogp_commit_timer = timer  # type: ignore[attr-defined]
        self._pending_text_commits.append(on_commit)

    @staticmethod
    def _load_name_editor(edit: QLineEdit, name: str | None) -> None:
        edit.setText(PropertiesPanel._editor_value(edit, name or ""))
        edit._ogp_name_start = name  # type: ignore[attr-defined]
        edit._ogp_editor_display = edit.text()  # type: ignore[attr-defined]

    def _on_name_text_changed(self, item: QGraphicsItem, text: str, edit: QLineEdit) -> None:
        """Live-update the canvas label as the user types the Name field.

        Visual feedback only — no undo command and no calendar refresh; the
        single command is committed by _on_name_commit after a typing pause
        (debounce) or on focus-out (issue #210). Guarded by _updating so
        programmatic setText during a panel rebuild does not mutate the item.
        """
        if self._updating or edit.isReadOnly():
            return
        if text == getattr(edit, "_ogp_editor_display", None):
            text = getattr(edit, "_ogp_name_start", text)
        item.name = text  # type: ignore[attr-defined]
        if hasattr(item, '_update_label'):
            item._update_label()
        timer = getattr(edit, '_ogp_commit_timer', None)
        if timer is not None:
            timer.start()  # (re)start the debounce — commit when typing pauses

    def _on_name_commit(self, item: QGraphicsItem, edit: QLineEdit) -> None:
        """Commit a Name edit as one undo step (debounce timeout or focus-out).

        Compares against the value captured when the field was built; registers
        a single ChangePropertyCommand only if it actually changed, then resets
        the captured start so the debounce-then-focus-out double fire (or a no-op
        focus-out) does not push a duplicate command.
        """
        timer = getattr(edit, '_ogp_commit_timer', None)
        if timer is not None:
            timer.stop()
        if self._updating or self._command_manager is None or edit.isReadOnly():
            return
        old_name = getattr(edit, '_ogp_name_start', item.name)
        new_name = edit.text()
        if new_name == getattr(edit, "_ogp_editor_display", None):
            return
        if new_name == old_name:
            return

        # The live edit already applied new_name to the item; register without
        # re-executing so undo restores old_name in a single step.
        cmd = property_command(item, "name", new_name, old=old_name)
        if cmd is not None:
            self._command_manager.register_applied(cmd)
        edit._ogp_name_start = new_name  # type: ignore[attr-defined]
        edit._ogp_editor_display = new_name  # type: ignore[attr-defined]

    def _add_gravel_color_row(
        self,
        item: QGraphicsItem,
        color_btn: ColorButton,
        trigger_combo: QComboBox,
        *,
        property_name: str = 'fill_color',
        applies: Callable[[], bool] | None = None,
    ) -> None:
        """A small combo of the gravel colours under the colour swatch ``color_btn``, shown
        while ``applies()`` is true: the fill pattern is gravel (an area, ``fill_color``) or
        the path style is gravel (a line, ``stroke_color``: a gravel path paints its pattern
        in its stroke colour). A colour that is none of the presets reads "Custom" and is
        left as stored; choosing a preset sets the colour (one undo step, like the swatch).
        ``trigger_combo`` is the pattern or style combo whose change re-evaluates ``applies``."""
        if applies is None:
            def applies() -> bool:
                return getattr(item, 'fill_pattern', FillPattern.SOLID) == FillPattern.GRAVEL

        combo = QComboBox()
        _style_combo(combo)
        combo.addItem(self.tr("Custom"), None)
        for key, _name, _hex_rgb in GRAVEL_COLORS:
            combo.addItem(gravel_color_display_name(key), key)
        combo.setObjectName("gravel_color_combo")
        label = QLabel(self.tr("Gravel Color:"))
        self._form_layout.addRow(label, combo)

        def read_state() -> None:
            gravel = applies()
            key = gravel_color_key(color_btn.color)
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(key), 0))
            combo.blockSignals(False)
            combo.setToolTip(combo.currentText())
            combo.setVisible(gravel)
            label.setVisible(gravel)

        def chosen() -> None:
            key = combo.currentData()
            if key is None or self._updating:
                return
            hex_rgb = next(h for k, _n, h in GRAVEL_COLORS if k == key)
            color_btn.set_color(QColor(hex_rgb))
            self._on_color_changed(item, property_name, color_btn)

        # a preset is a colour edit: the property table's fill_color / stroke_color
        bind_signal(combo.currentIndexChanged, lambda _i: chosen(), op="set_object_properties")
        bind_signal(trigger_combo.currentIndexChanged, lambda _i: read_state(),
                    view_only="shows or hides the gravel colour row")
        self._register_refresh(combo, read_state)
        read_state()

    def _add_mulch_color_row(self, item: QGraphicsItem, fill_btn: ColorButton,
                             pattern_combo: QComboBox) -> None:
        """The gravel colour row's twin for mulch: a combo of the mulch types under the
        fill colour, shown while the fill pattern is mulch. Choosing one sets the fill
        colour (one undo step); a fill that is none of them reads "Custom"."""
        combo = QComboBox()
        _style_combo(combo)
        names = {"bark": self.tr("Bark"), "cedar": self.tr("Cedar"),
                 "pine": self.tr("Pine"), "black": self.tr("Black")}
        combo.addItem(self.tr("Custom"), None)
        for key, _name, _hex_rgb in MULCH_COLORS:
            combo.addItem(names[key], key)
        combo.setObjectName("mulch_color_combo")
        label = QLabel(self.tr("Mulch Type:"))
        self._form_layout.addRow(label, combo)

        def read_state() -> None:
            mulch = getattr(item, 'fill_pattern', FillPattern.SOLID) == FillPattern.MULCH
            key = mulch_color_key(fill_btn.color)
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(key), 0))
            combo.blockSignals(False)
            combo.setToolTip(combo.currentText())
            combo.setVisible(mulch)
            label.setVisible(mulch)

        def chosen() -> None:
            if self._updating:
                return
            key = combo.currentData()
            if key is None:
                # Custom opens the colour picker; an accepted colour is a fill edit and a
                # cancelled one puts the combo back on what the plan still holds
                before = QColor(fill_btn.color)
                fill_btn._pick_color()
                if fill_btn.color.rgba() != before.rgba():
                    self._on_color_changed(item, 'fill_color', fill_btn)
                read_state()
                return
            hex_rgb = next(h for k, _n, h in MULCH_COLORS if k == key)
            fill_btn.set_color(QColor(hex_rgb))
            self._on_color_changed(item, 'fill_color', fill_btn)

        # a type is a fill colour edit: the property table's fill_color. `activated`
        # rather than `currentIndexChanged`: re-choosing Custom on a plan that already
        # holds a custom colour leaves the index unchanged but must still open the
        # picker (2nd review of #1046).
        bind_signal(combo.activated, lambda _i: chosen(), op="set_object_properties")
        bind_signal(pattern_combo.currentIndexChanged, lambda _i: read_state(),
                    view_only="shows or hides the mulch type row")
        self._register_refresh(combo, read_state)
        read_state()

    def _on_property_changed(self, item: QGraphicsItem, property_name: str, value) -> None:
        return self._property_edits._on_property_changed(item, property_name, value)

    def _on_color_changed(self, item: QGraphicsItem, property_name: str, button: ColorButton) -> None:
        return self._property_edits._on_color_changed(item, property_name, button)
