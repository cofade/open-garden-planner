"""Print dialog for printing garden plans with scaling and page layout options."""

import math
from collections.abc import Callable
from datetime import date
from typing import Any

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QMarginsF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPen
from PyQt6.QtPrintSupport import QPrinter, QPrintPreviewDialog
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGraphicsScene,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.ui.operations.binding import bind_signal

# Scale presets: display name -> scale denominator (0 = fit to page)
SCALE_PRESETS = [
    (QT_TR_NOOP("Fit to Page"), 0),
    ("1:20", 20),
    ("1:50", 50),
    ("1:100", 100),
    ("1:200", 200),
    ("1:500", 500),
]

#: The margin of a printout on every side, in millimetres. One constant for the
#: printer's page layout and for the page count the Print Options dialog states
#: (#836). Until then the layout was built without a unit, which Qt reads as
#: points: 10 pt, 3.5 mm, less than most desktop printers can print to, while
#: the dialog counted pages for 10 mm. 10 mm is inside what common desktop
#: printers print to, so the sheet that comes out is the sheet the preview showed.
PRINT_MARGIN_MM = 10.0

#: Height of the footer (project name, scale, date) under the plan, millimetres.
LEGEND_HEIGHT_MM = 12


def default_page_layout(
    page_size: QPageSize.PageSizeId = QPageSize.PageSizeId.A4,
) -> QPageLayout:
    """The page a printout starts from: *page_size* landscape, ``PRINT_MARGIN_MM`` all round.

    The ONE page-layout chokepoint: the printout, the Print Options dialog and the
    print tests ask here, so the sheet the dialog counted is the sheet that comes
    out (#870's second half).
    """
    return QPageLayout(
        QPageSize(page_size),
        QPageLayout.Orientation.Landscape,
        QMarginsF(PRINT_MARGIN_MM, PRINT_MARGIN_MM, PRINT_MARGIN_MM, PRINT_MARGIN_MM),
        QPageLayout.Unit.Millimeter,
    )


def tile_grid(
    canvas_w_cm: float,
    canvas_h_cm: float,
    scale_denominator: int,
    printable_w_mm: float,
    content_h_mm: float,
) -> tuple[int, int]:
    """(columns, rows) of sheets a plan needs at 1:*scale_denominator*.

    *printable_w_mm* x *content_h_mm* is what one sheet shows of the plan: the
    page inside its margins, less the footer. The printout and the dialog's
    page count both ask here.
    """
    paper_w_mm = canvas_w_cm * 10.0 / scale_denominator
    paper_h_mm = canvas_h_cm * 10.0 / scale_denominator
    return (
        max(1, math.ceil(paper_w_mm / printable_w_mm)),
        max(1, math.ceil(paper_h_mm / content_h_mm)),
    )


class PrintOptionsDialog(QDialog):
    """Dialog for configuring print options before showing print preview.

    Allows user to select scale, and toggle grid/labels/legend inclusion.
    """

    def __init__(
        self,
        canvas_width_cm: float,
        canvas_height_cm: float,
        grid_visible: bool,
        labels_visible: bool,
        parent: object = None,
    ) -> None:
        """Initialize the Print Options dialog.

        Args:
            canvas_width_cm: Canvas width in centimeters
            canvas_height_cm: Canvas height in centimeters
            grid_visible: Whether grid is currently visible
            labels_visible: Whether labels are currently visible
            parent: Parent widget
        """
        super().__init__(parent)

        self._canvas_width_cm = canvas_width_cm
        self._canvas_height_cm = canvas_height_cm

        self.setWindowTitle(self.tr("Print Options"))
        self.setModal(True)
        self.setMinimumWidth(400)

        self._setup_ui(grid_visible, labels_visible)
        self._update_page_info()

    def _setup_ui(self, grid_visible: bool, labels_visible: bool) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)

        # Scale group
        scale_group = QGroupBox(self.tr("Scale"))
        scale_layout = QVBoxLayout(scale_group)

        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel(self.tr("Print scale:")))
        self._scale_combo = QComboBox()
        for display_name, _denom in SCALE_PRESETS:
            self._scale_combo.addItem(self.tr(display_name))
        self._scale_combo.setCurrentIndex(0)  # Default: Fit to Page
        bind_signal(
            self._scale_combo.currentIndexChanged,
            self._update_page_info,
            view_only="Updates the page count shown in the print options.",
        )
        scale_row.addWidget(self._scale_combo)
        scale_layout.addLayout(scale_row)

        # Page count info
        self._page_info_label = QLabel()
        self._page_info_label.setProperty("secondary", True)
        scale_layout.addWidget(self._page_info_label)

        layout.addWidget(scale_group)

        # Include options group
        include_group = QGroupBox(self.tr("Include"))
        include_layout = QVBoxLayout(include_group)

        self._grid_check = QCheckBox(self.tr("Grid"))
        self._grid_check.setChecked(grid_visible)
        include_layout.addWidget(self._grid_check)

        self._labels_check = QCheckBox(self.tr("Object labels"))
        self._labels_check.setChecked(labels_visible)
        include_layout.addWidget(self._labels_check)

        self._legend_check = QCheckBox(self.tr("Legend (project name, scale, date)"))
        self._legend_check.setChecked(True)
        # The legend takes its height from every sheet, so it changes the count.
        bind_signal(
            self._legend_check.toggled,
            self._update_page_info,
            view_only="Updates the page count shown in the print options.",
        )
        include_layout.addWidget(self._legend_check)

        layout.addWidget(include_group)

        # Canvas info
        info_label = QLabel(
            self.tr("Canvas: {w} × {h}").format(
                w=length_text(self._canvas_width_cm),
                h=length_text(self._canvas_height_cm),
            )
        )
        info_label.setProperty("secondary", True)
        layout.addWidget(info_label)

        layout.addSpacing(10)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _update_page_info(self) -> None:
        """Update the page count estimation label."""
        idx = self._scale_combo.currentIndex()
        _name, denom = SCALE_PRESETS[idx]

        if denom == 0:
            self._page_info_label.setText(self.tr("Single page (scaled to fit)"))
        else:
            # The sheets of the page the preview starts with, counted the way
            # the printout tiles them: same margin, same footer (#836).
            printable = default_page_layout().paintRect(QPageLayout.Unit.Millimeter)
            legend_h_mm = LEGEND_HEIGHT_MM if self._legend_check.isChecked() else 0
            cols, rows = tile_grid(
                self._canvas_width_cm,
                self._canvas_height_cm,
                denom,
                printable.width(),
                printable.height() - legend_h_mm,
            )
            total = cols * rows

            if total == 1:
                self._page_info_label.setText(
                    self.tr("1 page at {scale}").format(scale=f"1:{denom}")
                )
            else:
                self._page_info_label.setText(
                    self.tr("{total} pages ({cols} × {rows}) at {scale}").format(
                        total=total, cols=cols, rows=rows, scale=f"1:{denom}"
                    )
                )

    @property
    def scale_denominator(self) -> int:
        """Get the selected scale denominator (0 = fit to page)."""
        idx = self._scale_combo.currentIndex()
        return SCALE_PRESETS[idx][1]

    @property
    def include_grid(self) -> bool:
        """Whether to include the grid in the printout."""
        return self._grid_check.isChecked()

    @property
    def include_labels(self) -> bool:
        """Whether to include object labels in the printout."""
        return self._labels_check.isChecked()

    @property
    def include_legend(self) -> bool:
        """Whether to include a legend in the printout."""
        return self._legend_check.isChecked()


class GardenPrintManager:
    """Manages printing of the garden scene with scaling and multi-page support."""

    # Legend bar height in mm
    LEGEND_HEIGHT_MM = LEGEND_HEIGHT_MM

    def __init__(
        self,
        scene: QGraphicsScene,
        project_name: str = "Garden Plan",
        *,
        snapshot_validator: Callable[[], None] | None = None,
        grid_size_cm: float = 50.0,
    ) -> None:
        """Initialize the print manager.

        Args:
            scene: The canvas scene to print
            project_name: Name of the project for the legend
            grid_size_cm: The canvas's grid spacing, used when "Grid" is on
        """
        self._scene = scene
        self._project_name = project_name
        self._snapshot_validator = snapshot_validator
        self._preview: QPrintPreviewDialog | None = None
        self._render_error: Exception | None = None
        self._painter_failed = False
        self._scale_denom = 0
        self._include_grid = False
        self._include_labels = True
        self._include_legend = True
        self._grid_size_cm = float(grid_size_cm) if grid_size_cm > 0 else 50.0

        # State saved/restored during printing
        self._saved_labels_visible: bool | None = None
        self._saved_bg_clips: list[tuple] = []

    def configure(
        self,
        scale_denominator: int,
        include_grid: bool,
        include_labels: bool,
        include_legend: bool,
    ) -> None:
        """Configure print options.

        Args:
            scale_denominator: Scale denominator (0 = fit to page)
            include_grid: Whether to include grid
            include_labels: Whether to include object labels
            include_legend: Whether to include legend bar
        """
        self._scale_denom = scale_denominator
        self._include_grid = include_grid
        self._include_labels = include_labels
        self._include_legend = include_legend

    def print_preview(self, parent=None) -> None:
        """Show the print preview dialog.

        Args:
            parent: Parent widget for the dialog
        """
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)

        # A4 landscape, a stated margin in millimetres (``PRINT_MARGIN_MM``).
        printer.setPageLayout(default_page_layout())

        preview = QPrintPreviewDialog(printer, parent)
        preview.setWindowTitle(
            QCoreApplication.translate("GardenPrintManager", "Print Preview - {name}").format(
                name=self._project_name
            )
        )
        preview.paintRequested.connect(self._render_to_printer)
        self._preview, self._render_error = preview, None
        try:
            preview.exec()
        finally:
            self._preview = None
        if self._render_error is not None:
            raise self._render_error

    def print_to(self, printer: QPrinter) -> None:
        """Print the plan on ``printer`` with no preview window (#823).

        The one paint routine the preview dialog also runs for every page it asks
        for, so a printout and its preview are the same drawing. The caller owns
        the printer (its name, its page layout, a PDF file name); the page layout
        of a printer built for this call is ``default_page_layout()``.

        Raises:
            RuntimeError: the printer could not be opened for painting (an unknown
                device, a file that cannot be written); nothing was printed.
        """
        self._preview, self._render_error = None, None
        self._painter_failed = False
        self._render_to_printer(printer)
        if self._painter_failed:
            raise RuntimeError(
                QCoreApplication.translate(
                    "GardenPrintManager", "The printer could not be opened."
                )
            )

    def _render_to_printer(self, printer: QPrinter) -> None:
        """Render the scene to the printer.

        Args:
            printer: The QPrinter to render to
        """
        if self._snapshot_validator is not None:
            try:
                self._snapshot_validator()
            except Exception as error:
                self._render_error = error
                if self._preview is None:
                    raise
                self._preview.reject()
                return
        scene = self._scene
        canvas_rect = scene.canvas_rect if hasattr(scene, "canvas_rect") else scene.sceneRect()

        # Get printable area in mm from the printer
        page_layout = printer.pageLayout()
        page_rect_mm = page_layout.paintRect(QPageLayout.Unit.Millimeter)
        printable_w_mm = page_rect_mm.width()
        printable_h_mm = page_rect_mm.height()

        # Reserve space for legend if enabled
        legend_h_mm = self.LEGEND_HEIGHT_MM if self._include_legend else 0
        content_h_mm = printable_h_mm - legend_h_mm

        # Prepare scene state for printing (labels, selection)
        self._prepare_scene_for_print()
        saved_text: list[tuple[Any, QFont]] = []

        try:
            painter = QPainter()
            if not painter.begin(printer):
                self._painter_failed = True
                return

            # A constant-pixel-size label is 13 device pixels tall: a quarter of
            # a millimetre on a 1200-dpi printer. Give labels the size they have
            # in every other export; a text note keeps its size on the plan (#789).
            from open_garden_planner.services.export_service import ExportService

            saved_text = ExportService._prepare_text_for_export(
                scene,
                self._paper_cm_per_plan_cm(canvas_rect, printable_w_mm, content_h_mm),
                printer.resolution(),
            )

            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

            if self._scale_denom == 0:
                # Fit to single page
                self._render_fit_to_page(
                    painter, printer, canvas_rect,
                    printable_w_mm, content_h_mm, legend_h_mm,
                )
            else:
                # Specific scale - may require multiple pages
                self._render_scaled(
                    painter, printer, canvas_rect,
                    printable_w_mm, content_h_mm, legend_h_mm,
                )

            painter.end()
        finally:
            from open_garden_planner.services.export_service import ExportService

            ExportService._restore_text_after_export(saved_text)
            self._restore_scene_after_print()

    def _paper_cm_per_plan_cm(
        self, canvas_rect: QRectF, printable_w_mm: float, content_h_mm: float
    ) -> float:
        """The scale the plan is printed at: 1/denominator, or the fit-to-page scale."""
        if self._scale_denom > 0:
            return 1.0 / self._scale_denom
        if canvas_rect.width() <= 0 or canvas_rect.height() <= 0:
            return 0.01
        return min(
            printable_w_mm / 10.0 / canvas_rect.width(),
            content_h_mm / 10.0 / canvas_rect.height(),
        )

    def _prepare_scene_for_print(self) -> None:
        """Prepare the scene for printing by adjusting labels and clearing selection.

        Also temporarily crops background images to canvas bounds because
        QGraphicsScene.render() does not apply ItemClipsToShape.
        """
        from open_garden_planner.ui.canvas.items.background_image_item import (
            BackgroundImageItem,
        )

        scene = self._scene

        # Save and set labels
        if hasattr(scene, "labels_enabled"):
            self._saved_labels_visible = scene.labels_enabled
            scene.set_labels_visible(self._include_labels)

        # Hide background images during printing.
        # scene.render() ignores ItemClipsToShape, so background images
        # that extend beyond the canvas would overflow into the print.
        # We hide them and instead render them manually with clipping.
        self._saved_bg_clips = []
        for item in scene.items():
            if isinstance(item, BackgroundImageItem) and item.isVisible():
                self._saved_bg_clips.append(item)
                item.setVisible(False)

        # Hide persistent overlay items and selection-tied handles while
        # capturing user selection so it can be restored afterward. (US-12.10/F7).
        from open_garden_planner.services.export_service import ExportService

        self._saved_overlay, self._saved_selection = ExportService._hide_overlay_items(scene)
        self._saved_caches = ExportService._disable_item_caches(scene)

    def _restore_scene_after_print(self) -> None:
        """Restore the scene state after printing."""
        scene = self._scene

        if self._saved_labels_visible is not None and hasattr(scene, "set_labels_visible"):
            scene.set_labels_visible(self._saved_labels_visible)
            self._saved_labels_visible = None

        # Restore background image visibility
        for item in self._saved_bg_clips:
            item.setVisible(True)
        self._saved_bg_clips = []

        # Restore overlay items and canvas selection hidden by _prepare_scene_for_print.
        from open_garden_planner.services.export_service import ExportService

        ExportService._restore_overlay_items(
            getattr(self, "_saved_overlay", []), getattr(self, "_saved_selection", [])
        )
        self._saved_overlay = []
        self._saved_selection = []
        ExportService._restore_item_caches(getattr(self, "_saved_caches", []))
        self._saved_caches = []

    def _render_fit_to_page(
        self,
        painter: QPainter,
        printer: QPrinter,
        canvas_rect: QRectF,
        printable_w_mm: float,
        content_h_mm: float,
        legend_h_mm: float,
    ) -> None:
        """Render the entire garden fitted to a single page.

        Args:
            painter: Active QPainter on the printer
            printer: The QPrinter device
            canvas_rect: Scene canvas rectangle (in cm)
            printable_w_mm: Printable width in mm
            content_h_mm: Printable height for content (excluding legend) in mm
            legend_h_mm: Height reserved for legend in mm
        """
        resolution = printer.resolution()  # DPI
        canvas_w = canvas_rect.width()

        # Convert printable area to pixels
        content_w_px = printable_w_mm / 25.4 * resolution
        content_h_px = content_h_mm / 25.4 * resolution

        # Calculate scale to fit, preserving aspect ratio
        scale_x = content_w_px / canvas_w
        scale_y = content_h_px / canvas_rect.height()
        scale = min(scale_x, scale_y)

        # Calculate the target rect centered in the content area
        target_w = canvas_w * scale
        target_h = canvas_rect.height() * scale
        offset_x = (content_w_px - target_w) / 2
        offset_y = (content_h_px - target_h) / 2

        target_rect = QRectF(offset_x, offset_y, target_w, target_h)

        # Render the scene with Y-flip.
        # The CanvasView displays with a Y-flip (CAD convention: Y-up).
        # scene.render() uses native Qt coords (Y-down), so we flip the
        # painter to match what the user sees on screen.
        painter.save()
        # Nothing of the plan is painted outside its frame (#788): the clip is
        # set here, on the page, and every item intersects it (PF-CAN-54).
        painter.setClipRect(target_rect, Qt.ClipOperation.IntersectClip)
        painter.translate(0, 2 * offset_y + target_h)
        painter.scale(1, -1)
        self._scene.render(painter, target_rect, canvas_rect)
        painter.restore()

        if self._include_grid:
            self._draw_print_grid(painter, canvas_rect, target_rect, resolution)

        # Draw legend (outside the flip)
        if legend_h_mm > 0:
            # The scale the plan was fitted at — by its width or by its height,
            # whichever was short of room (PF-CAN-55). Taken from the width
            # alone, a plan fitted by its height was printed with a wrong 1:N.
            fitted = self._paper_cm_per_plan_cm(canvas_rect, printable_w_mm, content_h_mm)
            effective_scale_denom = round(1.0 / fitted) if fitted > 0 else 100
            self._draw_legend(
                painter, printer, printable_w_mm, content_h_mm,
                legend_h_mm, effective_scale_denom,
            )

    def _render_scaled(
        self,
        painter: QPainter,
        printer: QPrinter,
        canvas_rect: QRectF,
        printable_w_mm: float,
        content_h_mm: float,
        legend_h_mm: float,
    ) -> None:
        """Render the garden at a specific scale, potentially across multiple pages.

        Args:
            painter: Active QPainter on the printer
            printer: The QPrinter device
            canvas_rect: Scene canvas rectangle (in cm)
            printable_w_mm: Printable width in mm
            content_h_mm: Printable height for content (excluding legend) in mm
            legend_h_mm: Height reserved for legend in mm
        """
        resolution = printer.resolution()  # DPI
        canvas_w = canvas_rect.width()  # cm
        canvas_h = canvas_rect.height()  # cm

        # How many sheets: the count the Print Options dialog stated.
        cols, rows = tile_grid(
            canvas_w, canvas_h, self._scale_denom, printable_w_mm, content_h_mm
        )

        # Real-world cm covered per page tile
        tile_w_cm = printable_w_mm * self._scale_denom / 10.0
        tile_h_cm = content_h_mm * self._scale_denom / 10.0

        # Convert printable area to pixels
        content_w_px = printable_w_mm / 25.4 * resolution
        content_h_px = content_h_mm / 25.4 * resolution

        first_page = True
        # Page 1 is the plan's TOP row, in reading order. The rows are anchored
        # at the top so a height that is not a whole number of tiles leaves the
        # plan's short BOTTOM row on the LAST page — its strip at the top of that
        # sheet, with blank paper below it. The old bottom-to-top mapping put the
        # remainder first and left sheets 1 and 2 blank below their strip (#871).
        for row in range(rows):
            top_cm = max(0.0, canvas_h - row * tile_h_cm)
            bottom_cm = max(0.0, canvas_h - (row + 1) * tile_h_cm)
            for col in range(cols):
                if not first_page:
                    printer.newPage()
                first_page = False

                # Source rect in scene coordinates (cm)
                src_x = canvas_rect.x() + col * tile_w_cm
                src_y = canvas_rect.y() + bottom_cm
                src_w = min(tile_w_cm, canvas_w - col * tile_w_cm)
                src_h = max(0.0, top_cm - bottom_cm)
                source_rect = QRectF(src_x, src_y, src_w, src_h)

                # Target rect in printer pixels (proportional to source)
                tgt_w = src_w / tile_w_cm * content_w_px
                tgt_h = src_h / tile_h_cm * content_h_px
                target_rect = QRectF(0, 0, tgt_w, tgt_h)

                # Render this tile with Y-flip to match screen view
                painter.save()
                # The tile is the frame: a shadow or a roof that reaches past it
                # belongs on the next sheet, not on this one's margin and footer
                # (#788). Every item intersects this clip (PF-CAN-54).
                painter.setClipRect(target_rect, Qt.ClipOperation.IntersectClip)
                painter.translate(0, tgt_h)
                painter.scale(1, -1)
                self._scene.render(painter, target_rect, source_rect)
                painter.restore()

                if self._include_grid:
                    self._draw_print_grid(painter, source_rect, target_rect, resolution)

                # Draw legend on each page (outside the flip)
                if legend_h_mm > 0:
                    page_label = ""
                    if cols * rows > 1:
                        page_label = QCoreApplication.translate(
                            "GardenPrintManager", " (Page {current}/{total})"
                        ).format(current=row * cols + col + 1, total=cols * rows)
                    self._draw_legend(
                        painter, printer, printable_w_mm, content_h_mm,
                        legend_h_mm, self._scale_denom, page_label,
                    )

    def _draw_print_grid(
        self,
        painter: QPainter,
        source_rect: QRectF,
        target_rect: QRectF,
        resolution: float,
    ) -> None:
        """The canvas grid on a printed page, in the page's own transform (#868).

        Drawn after the scene so it reads over the plan, at the canvas's own
        spacing: every grid line, every fifth one darker. The pen is a stated
        width in mm (0.15 mm) converted to device pixels, because a cosmetic
        pixel at 1200 dpi is a hairline a reader cannot see.
        """
        if source_rect.width() <= 0 or source_rect.height() <= 0:
            return
        step = self._grid_size_cm
        if step <= 0:
            return
        scale_x = target_rect.width() / source_rect.width()
        scale_y = target_rect.height() / source_rect.height()
        minor = QColor(200, 200, 200, 110)
        major = QColor(170, 170, 170, 150)
        width = max(1.0, resolution * 0.15 / 25.4)
        painter.save()
        painter.setClipRect(target_rect, Qt.ClipOperation.IntersectClip)

        line = math.ceil(source_rect.left() / step) * step
        while line <= source_rect.right() + 1e-9:
            x = target_rect.left() + (line - source_rect.left()) * scale_x
            painter.setPen(QPen(major if round(line / step) % 5 == 0 else minor, width))
            painter.drawLine(QPointF(x, target_rect.top()), QPointF(x, target_rect.bottom()))
            line += step

        line = math.ceil(source_rect.top() / step) * step
        while line <= source_rect.top() + source_rect.height() + 1e-9:
            y = (target_rect.top() + target_rect.height()
                 - (line - source_rect.top()) * scale_y)
            painter.setPen(QPen(major if round(line / step) % 5 == 0 else minor, width))
            painter.drawLine(QPointF(target_rect.left(), y), QPointF(target_rect.right(), y))
            line += step
        painter.restore()

    def _draw_legend(
        self,
        painter: QPainter,
        printer: QPrinter,
        printable_w_mm: float,
        content_h_mm: float,
        legend_h_mm: float,
        scale_denom: int,
        extra_text: str = "",
    ) -> None:
        """Draw a legend bar at the bottom of the page.

        Args:
            painter: Active QPainter on the printer
            printer: The QPrinter device
            printable_w_mm: Printable width in mm
            content_h_mm: Content height in mm (legend is drawn below this)
            legend_h_mm: Legend height in mm
            scale_denom: Scale denominator for display
            extra_text: Additional text to append (e.g., page number)
        """
        resolution = printer.resolution()

        # Convert mm to pixels
        legend_y_px = content_h_mm / 25.4 * resolution
        legend_h_px = legend_h_mm / 25.4 * resolution
        legend_w_px = printable_w_mm / 25.4 * resolution

        # Draw separator line
        painter.save()
        pen = QPen(QColor(100, 100, 100))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.drawLine(
            0, int(legend_y_px),
            int(legend_w_px), int(legend_y_px),
        )

        # Draw legend text - use setPixelSize since legend_h_px is in device pixels
        font = QFont("Segoe UI")
        font.setStyleHint(QFont.StyleHint.SansSerif)
        font.setPixelSize(max(8, int(legend_h_px * 0.55)))
        painter.setFont(font)
        painter.setPen(QColor(60, 60, 60))

        text_y = legend_y_px + legend_h_px * 0.7

        # Left: project name
        painter.drawText(
            4, int(text_y),
            self._project_name,
        )

        # Center: scale
        fit_to_page_str = QCoreApplication.translate("GardenPrintManager", "Fit to Page")
        scale_text = f"1:{scale_denom}" if scale_denom > 0 else fit_to_page_str
        scale_text += extra_text
        fm = painter.fontMetrics()
        scale_w = fm.horizontalAdvance(scale_text)
        painter.drawText(
            int((legend_w_px - scale_w) / 2), int(text_y),
            scale_text,
        )

        # Right: date
        date_text = (getattr(self._scene, "plan_date", None) or date.today()).isoformat()
        date_w = fm.horizontalAdvance(date_text)
        painter.drawText(
            int(legend_w_px - date_w - 4), int(text_y),
            date_text,
        )

        painter.restore()
