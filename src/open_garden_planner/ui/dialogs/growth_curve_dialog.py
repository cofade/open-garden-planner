"""Interactive Paint.NET-style Growth Curve editor & compact preview (#1309).

Provides:
* :class:`GrowthCurvePreviewWidget` — compact live sparkline embedded in the
  Plant Details panel; clicking it opens the full editor.
* :class:`GrowthCurveCanvas` — interactive 2D graph showing height & canopy
  spread curves (solid PCHIP history through measured control points + dashed
  calibrated Gompertz forecast + faint biological species reference + draggable
  pruning caps + vertical plan-date marker).
* :class:`GrowthCurveDialog` — modal dialog combining the interactive canvas
  with channel toggles, time-horizon selector, exact ``(date, cm)`` editor for
  the selected control point, pruning-cap spinboxes and calibrated pace
  readout. Returns a plain ``details`` dict for one undoable
  ``set_plant_details`` commit.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from copy import deepcopy
from datetime import date, timedelta
from typing import Any

from PyQt6.QtCore import QDate, QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.growth_model import (
    MAX_GROWTH_SIZE_CM,
    Dimension,
    PreparedGrowthCurve,
    current_height_from_metadata,
    current_spread_from_metadata,
    decimals_for_display_cm,
    default_horizon_years,
    move_observation,
    normalize_plant_instance_growth,
    observations_for_dimension,
    planting_date_from_metadata,
    prepare_growth_curve,
    raw_observations_from_metadata,
    remove_observation,
    reset_growth_curve,
    sample_growth_curve,
    target_height_from_metadata,
    target_spread_from_metadata,
    upsert_observation,
)
from open_garden_planner.core.i18n import format_short_date, month_abbreviation
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE
from open_garden_planner.core.units import LengthStyle
from open_garden_planner.ui.date_fields import as_date_field
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_signal, declare_event
from open_garden_planner.ui.widgets.unit_spin_box import GrowthSizeSpinBox

_POINT_HIT_RADIUS_PX = 10.0
_CAP_HIT_HALF_HEIGHT_PX = 8.0
_MIN_CM = 1.0


def series_color_for_palette(role: str, palette: QPalette) -> QColor:
    """Resolve a WCAG-legible series colour against ``palette.base()`` (light or dark)."""
    is_dark = palette.base().color().lightnessF() < 0.5
    if role == "height":
        return (
            QColor.fromHslF(145.0 / 360.0, 0.65, 0.58)
            if is_dark
            else QColor.fromHslF(145.0 / 360.0, 0.68, 0.27)
        )
    if role == "spread":
        return (
            QColor.fromHslF(35.0 / 360.0, 0.90, 0.62)
            if is_dark
            else QColor.fromHslF(32.0 / 360.0, 0.85, 0.31)
        )
    return (
        QColor.fromHslF(212.0 / 360.0, 0.90, 0.68)
        if is_dark
        else QColor.fromHslF(216.0 / 360.0, 0.80, 0.42)
    )


def _safe_add_days(base: date, days: int) -> date:
    """Add ``days`` to ``base`` without raising ``OverflowError`` near calendar limits."""
    if days >= 0:
        return base + timedelta(days=min(days, (date.max - base).days))
    return base - timedelta(days=min(-days, (base - date.min).days))


def _chart_date_bounds(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    plan_date: date,
    object_type_name: str,
    horizon_years: float | None = None,
) -> tuple[date, date]:
    """Compute ``(start_date, end_date)`` covering planting, observations and forecast."""
    planted = planting_date_from_metadata(metadata)
    obs_dates: list[date] = []
    for dim in ("height", "spread"):
        obs_dates.extend(d for d, _ in observations_for_dimension(metadata, dim))
    anchors = [d for d in (planted, *obs_dates) if d is not None]
    start = min(anchors) if anchors else plan_date
    if plan_date < start:
        start = plan_date
    years = (
        horizon_years
        if horizon_years is not None and horizon_years > 0
        else default_horizon_years(species, object_type_name)
    )
    span_days = max(30, round(years * 365.0))
    end = _safe_add_days(start, span_days)
    latest = max([plan_date, *obs_dates])
    if latest >= end:
        pad_days = max(30, round(years * 365.0 * 0.25))
        end = _safe_add_days(latest, pad_days)
    # Ordinary forecasts cap at MAX_PLAN_DATE; if pre-existing legacy points lie
    # past MAX_PLAN_DATE, expand the display window to include them so they remain
    # visible and directly clickable in the editor (#1309).
    display_max = (
        _safe_add_days(latest, max(30, round(years * 365.0 * 0.1)))
        if latest > MAX_PLAN_DATE
        else MAX_PLAN_DATE
    )
    end = min(end, display_max)
    if start >= display_max:
        start = _safe_add_days(display_max, -365)
        end = display_max
    elif end <= start:
        end = min(display_max, _safe_add_days(start, 365))
        if end <= start:
            start = _safe_add_days(end, -365)
    return start, end


def _chart_max_y_cm(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    show_height: bool,
    show_spread: bool,
    *,
    fallback_spread_cm: float | None = None,
) -> float:
    """Compute a clean ceiling (cm) for the Y axis."""
    candidates: list[float] = [50.0]
    if isinstance(species, Mapping):
        if show_height and isinstance(species.get("max_height_cm"), (int, float)):
            candidates.append(float(species["max_height_cm"]))
        if show_spread and isinstance(species.get("max_spread_cm"), (int, float)):
            candidates.append(float(species["max_spread_cm"]))
    if show_height:
        th = target_height_from_metadata(metadata)
        if th:
            candidates.append(th)
        ch = current_height_from_metadata(metadata)
        if ch:
            candidates.append(ch)
        candidates.extend(v for _, v in observations_for_dimension(metadata, "height"))
    if show_spread:
        tw = target_spread_from_metadata(metadata)
        if tw:
            candidates.append(tw)
        cw = current_spread_from_metadata(metadata)
        if cw:
            candidates.append(cw)
        if fallback_spread_cm is not None and fallback_spread_cm > 0:
            candidates.append(float(fallback_spread_cm))
        candidates.extend(v for _, v in observations_for_dimension(metadata, "spread"))
    peak = max(candidates) * 1.12
    # Snap nicely upward for readable grid divisions.
    if peak <= 100.0:
        step = 20.0
    elif peak <= 400.0:
        step = 50.0
    elif peak <= 1200.0:
        step = 100.0
    else:
        step = 500.0
    return min(MAX_GROWTH_SIZE_CM, max(step, math.ceil(peak / step) * step))


def _curve_path(
    samples: list[tuple[date, float]],
    plot: QRectF,
    start: date,
    total_days: float,
    max_y: float,
) -> QPainterPath:
    path = QPainterPath()
    if not samples:
        return path
    for idx, (day, val) in enumerate(samples):
        tx = (day - start).days / total_days
        ty = max(0.0, min(1.0, val / max_y))
        px = plot.left() + tx * plot.width()
        py = plot.bottom() - ty * plot.height()
        if idx == 0:
            path.moveTo(px, py)
        else:
            path.lineTo(px, py)
    return path


class GrowthCurvePreviewWidget(QWidget):
    """Compact clickable sparkline shown inside the Plant Details panel."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._species: dict[str, Any] = {}
        self._metadata: dict[str, Any] = {}
        self._plan_date: date = date.today()
        self._object_type_name: str = "TREE"
        self._fallback_spread_cm: float | None = None
        self.setMinimumHeight(74)
        self.setMaximumHeight(82)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(self.tr("Click to open the interactive growth curve editor"))

    def set_plant_state(
        self,
        species: Mapping[str, Any] | None,
        metadata: Mapping[str, Any] | None,
        plan_date: date,
        object_type_name: str = "",
        *,
        fallback_spread_cm: float | None = None,
    ) -> None:
        self._species = dict(species) if isinstance(species, Mapping) else {}
        self._metadata = deepcopy(dict(metadata)) if isinstance(metadata, Mapping) else {}
        self._plan_date = plan_date
        self._object_type_name = object_type_name
        self._fallback_spread_cm = fallback_spread_cm
        self.update()

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        declare_event(
            "GrowthCurvePreviewWidget.mousePressEvent",
            view_only="Emits clicked to open the growth curve editor dialog; OK commits via set_plant_details.",
        )
        if event is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self.palette()
        bg = pal.base().color()
        border = pal.mid().color()
        grid = QColor(border)
        grid.setAlpha(70)

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(outer, 4.0, 4.0)

        plot = outer.adjusted(6.0, 8.0, -6.0, -8.0)
        if plot.width() <= 4 or plot.height() <= 4:
            return

        start, end = _chart_date_bounds(
            self._species, self._metadata, self._plan_date, self._object_type_name
        )
        total_days = float(max(1, (end - start).days))
        max_y = _chart_max_y_cm(
            self._species,
            self._metadata,
            True,
            True,
            fallback_spread_cm=self._fallback_spread_cm,
        )

        # Light 2×2 grid.
        grid_pen = QPen(grid, 1.0, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        painter.drawLine(
            QPointF(plot.left(), plot.center().y()),
            QPointF(plot.right(), plot.center().y()),
        )
        painter.drawLine(
            QPointF(plot.center().x(), plot.top()),
            QPointF(plot.center().x(), plot.bottom()),
        )

        # Vertical plan-date marker.
        plan_date_color = series_color_for_palette("plan_date", pal)
        if start <= self._plan_date <= end:
            px = plot.left() + ((self._plan_date - start).days / total_days) * plot.width()
            date_pen = QPen(plan_date_color, 1.0, Qt.PenStyle.DashLine)
            painter.setPen(date_pen)
            painter.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))

        # Curves + control points.
        series: tuple[tuple[Dimension, QColor, float | None], ...] = (
            ("height", series_color_for_palette("height", pal), target_height_from_metadata(self._metadata)),
            ("spread", series_color_for_palette("spread", pal), target_spread_from_metadata(self._metadata)),
        )
        for dim, color, cap in series:
            if cap is not None and cap <= max_y:
                cy = plot.bottom() - (cap / max_y) * plot.height()
                cap_color = QColor(color)
                cap_color.setAlpha(130)
                painter.setPen(QPen(cap_color, 1.0, Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(plot.left(), cy), QPointF(plot.right(), cy))

            samples = sample_growth_curve(
                self._species,
                self._metadata,
                start,
                end,
                dim,
                self._object_type_name,
                steps=36,
                fallback_spread_cm=self._fallback_spread_cm if dim == "spread" else None,
            )
            if samples:
                painter.setPen(QPen(color, 1.8))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(_curve_path(samples, plot, start, total_days, max_y))

            for obs_date, val in observations_for_dimension(self._metadata, dim):
                if start <= obs_date <= end:
                    ox = plot.left() + ((obs_date - start).days / total_days) * plot.width()
                    oy = plot.bottom() - max(0.0, min(1.0, val / max_y)) * plot.height()
                    painter.setBrush(color)
                    painter.setPen(QPen(bg, 1.2))
                    painter.drawEllipse(QPointF(ox, oy), 3.2, 3.2)


class GrowthCurveCanvas(QWidget):
    """Paint.NET-style interactive growth curve editor canvas."""

    state_changed = pyqtSignal()
    selection_changed = pyqtSignal(object)  # (Dimension, date) or None
    cursor_readout = pyqtSignal(str)

    def __init__(
        self,
        species: Mapping[str, Any] | None,
        instance: Mapping[str, Any] | None,
        plan_date: date,
        object_type_name: str,
        *,
        fallback_spread_cm: float | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._species: dict[str, Any] = dict(species) if isinstance(species, Mapping) else {}
        self._instance: dict[str, Any] = deepcopy(dict(instance or {}))
        self._plan_date = plan_date
        self._object_type_name = object_type_name
        self._fallback_spread_cm = fallback_spread_cm

        self._active_channel: str = "both"  # "both" | "height" | "spread"
        self._show_height: bool = True
        self._show_spread: bool = True
        self._horizon_years: float | None = None

        self._selected_point: tuple[Dimension, date] | None = None
        self._drag_mode: str | None = None  # "point" | "cap_height" | "cap_spread"
        self._drag_point: tuple[Dimension, date] | None = None
        self._drag_origin_pos: QPointF | None = None
        self._drag_origin_date: date | None = None
        self._drag_origin_value: float | None = None
        self._hover_point: tuple[Dimension, date] | None = None
        self._prepared_cache: dict[Dimension, PreparedGrowthCurve] = {}
        self._rebuild_prepared_curves()

        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)

    # ── State accessors ───────────────────────────────────────────────────

    def _rebuild_prepared_curves(self) -> None:
        meta = self._metadata()
        self._prepared_cache = {
            "height": prepare_growth_curve(
                self._species, meta, "height", self._object_type_name
            ),
            "spread": prepare_growth_curve(
                self._species,
                meta,
                "spread",
                self._object_type_name,
                fallback_spread_cm=self._fallback_spread_cm,
            ),
        }

    def prepared_curve(self, dim: Dimension) -> PreparedGrowthCurve:
        return self._prepared_cache[dim]

    def instance_dict(self) -> dict[str, Any]:
        return deepcopy(self._instance)

    def set_instance_dict(self, instance: Mapping[str, Any]) -> None:
        self._instance = deepcopy(dict(instance))
        self._rebuild_prepared_curves()
        self._validate_selection()
        self.update()
        self.state_changed.emit()

    def _metadata(self) -> dict[str, Any]:
        return {"plant_species": self._species, "plant_instance": self._instance}

    def selected_point(self) -> tuple[Dimension, date] | None:
        return self._selected_point

    def set_selected_point(self, selection: tuple[Dimension, date] | None) -> None:
        self._selected_point = selection
        self.update()
        self.selection_changed.emit(selection)

    def set_active_channel(self, channel: str) -> None:
        self._active_channel = channel
        if channel == "height":
            self._show_height = True
            self._show_spread = False
        elif channel == "spread":
            self._show_height = False
            self._show_spread = True
        else:
            self._show_height = True
            self._show_spread = True
        self._validate_selection()
        self.update()

    def set_channel_visibility(self, *, show_height: bool, show_spread: bool) -> None:
        self._show_height = show_height
        self._show_spread = show_spread
        if show_height and show_spread:
            self._active_channel = "both"
        elif show_height:
            self._active_channel = "height"
        elif show_spread:
            self._active_channel = "spread"
        self._validate_selection()
        self.update()

    def set_horizon_years(self, years: float | None) -> None:
        self._horizon_years = years
        self.update()

    def set_target_cap(self, dimension: Dimension, value_cm: float | None) -> None:
        key = "target_height_cm" if dimension == "height" else "target_spread_cm"
        if value_cm is None or value_cm <= 0:
            self._instance.pop(key, None)
        else:
            self._instance[key] = float(value_cm)
        self._rebuild_prepared_curves()
        self.update()
        self.state_changed.emit()

    def _apply_point_edit(
        self,
        dim: Dimension,
        old_date: date | None,
        new_date: date,
        new_value_cm: float,
        *,
        keep_old_on_collision: bool = False,
        preserve_exact_value: bool = False,
    ) -> tuple[bool, date]:
        """Single path for inserting or moving a control point with collision checks."""
        if preserve_exact_value:
            val_f = float(new_value_cm)
            if not (0.0 < val_f <= MAX_GROWTH_SIZE_CM):
                return False, old_date or new_date
            clamped_val = val_f
        else:
            clamped_val = max(_MIN_CM, min(MAX_GROWTH_SIZE_CM, float(new_value_cm)))

        in_range = MIN_PLAN_DATE <= new_date <= MAX_PLAN_DATE
        old_out_of_range = old_date is not None and not (MIN_PLAN_DATE <= old_date <= MAX_PLAN_DATE)

        # Legacy out-of-range anchor (e.g. 1960 planting date or >2100 date):
        # size-only edits stay on the original legacy date without fabricating
        # an out-of-range observation; unsupported moves to an out-of-range
        # target date are explicitly refused.
        if not in_range:
            if old_date is not None and (
                new_date == old_date or (keep_old_on_collision and old_out_of_range)
            ):
                planted = planting_date_from_metadata(self._metadata())
                key = "height_cm" if dim == "height" else "spread_cm"
                has_raw_on_old = any(
                    entry.get("date") == old_date.isoformat() and key in entry
                    for entry in self._instance.get("size_observations", [])
                    if isinstance(entry, Mapping)
                )
                if planted == old_date and not has_raw_on_old:
                    inst = dict(self._instance)
                    if dim == "height":
                        inst["current_height_cm"] = clamped_val
                    else:
                        inst["current_spread_cm"] = clamped_val
                        inst.pop("current_diameter_cm", None)
                else:
                    inst = upsert_observation(
                        self._instance,
                        old_date,
                        height_cm=clamped_val if dim == "height" else None,
                        spread_cm=clamped_val if dim == "spread" else None,
                        set_height=(dim == "height"),
                        set_spread=(dim == "spread"),
                    )
                self._instance = inst
                self._rebuild_prepared_curves()
                self._selected_point = (dim, old_date)
                self.update()
                self.state_changed.emit()
                self.selection_changed.emit(self._selected_point)
                return True, old_date
            if not keep_old_on_collision:
                return False, old_date or max(MIN_PLAN_DATE, min(MAX_PLAN_DATE, new_date))

        clamped_date = max(MIN_PLAN_DATE, min(MAX_PLAN_DATE, new_date))
        existing = dict(observations_for_dimension(self._metadata(), dim))
        if clamped_date != old_date and clamped_date in existing:
            if keep_old_on_collision and old_date is not None:
                clamped_date = old_date
            else:
                return False, clamped_date

        if old_date is not None and clamped_date != old_date:
            inst = move_observation(self._instance, old_date, clamped_date, dim, clamped_val)
        else:
            inst = upsert_observation(
                self._instance,
                clamped_date,
                height_cm=clamped_val if dim == "height" else None,
                spread_cm=clamped_val if dim == "spread" else None,
                set_height=(dim == "height"),
                set_spread=(dim == "spread"),
            )
        self._instance = inst
        self._rebuild_prepared_curves()
        self._selected_point = (dim, clamped_date)
        self.update()
        self.state_changed.emit()
        self.selection_changed.emit(self._selected_point)
        return True, clamped_date

    def update_selected_point(
        self,
        new_date: date,
        new_value_cm: float,
        *,
        preserve_exact_value: bool = False,
    ) -> bool:
        """Move/edit the currently selected control point to exact ``(new_date, new_value_cm)``."""
        if self._selected_point is None:
            return False
        dim, old_date = self._selected_point
        ok, _final_date = self._apply_point_edit(
            dim,
            old_date,
            new_date,
            new_value_cm,
            preserve_exact_value=preserve_exact_value,
        )
        return ok

    def remove_point(self, dim: Dimension, obs_date: date) -> None:
        self._instance = remove_observation(self._instance, obs_date, dimension=dim)
        self._rebuild_prepared_curves()
        if self._selected_point == (dim, obs_date):
            self._selected_point = None
            self.selection_changed.emit(None)
        self.update()
        self.state_changed.emit()

    def _validate_selection(self) -> None:
        if self._selected_point is None:
            return
        dim, obs_date = self._selected_point
        if (dim == "height" and not self._show_height) or (
            dim == "spread" and not self._show_spread
        ):
            self._selected_point = None
            self.selection_changed.emit(None)
            return
        pts = dict(observations_for_dimension(self._metadata(), dim))
        if obs_date not in pts:
            self._selected_point = None
            self.selection_changed.emit(None)

    # ── Coordinate transforms ─────────────────────────────────────────────

    def _plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(56.0, 16.0, -18.0, -32.0)

    def _axis_bounds(self) -> tuple[date, date, float, float]:
        meta = self._metadata()
        start, end = _chart_date_bounds(
            self._species,
            meta,
            self._plan_date,
            self._object_type_name,
            self._horizon_years,
        )
        total_days = float(max(1, (end - start).days))
        max_y = _chart_max_y_cm(
            self._species,
            meta,
            self._show_height or not self._show_spread,
            self._show_spread or not self._show_height,
            fallback_spread_cm=self._fallback_spread_cm,
        )
        return start, end, total_days, max_y

    def _to_pixel(
        self, day: date, cm: float, plot: QRectF, start: date, total_days: float, max_y: float
    ) -> QPointF:
        tx = (day - start).days / total_days
        ty = max(0.0, min(1.0, cm / max_y))
        return QPointF(plot.left() + tx * plot.width(), plot.bottom() - ty * plot.height())

    def _from_pixel(
        self,
        pos: QPointF,
        plot: QRectF,
        start: date,
        total_days: float,
        max_y: float,
        *,
        snap: bool = False,
    ) -> tuple[date, float]:
        tx = max(0.0, min(1.0, (pos.x() - plot.left()) / max(1.0, plot.width())))
        ty = max(0.0, min(1.0, (plot.bottom() - pos.y()) / max(1.0, plot.height())))
        day = start + timedelta(days=round(tx * total_days))
        day = max(MIN_PLAN_DATE, min(MAX_PLAN_DATE, day))
        cm = max(_MIN_CM, min(MAX_GROWTH_SIZE_CM, round(ty * max_y)))
        if snap:
            day = date(day.year, day.month, 1)
            day = max(MIN_PLAN_DATE, min(MAX_PLAN_DATE, day))
            cm = max(_MIN_CM, min(MAX_GROWTH_SIZE_CM, round(cm / 10.0) * 10.0))
        return day, float(cm)

    def _visible_dims(self) -> list[Dimension]:
        dims: list[Dimension] = []
        if self._show_height:
            dims.append("height")
        if self._show_spread:
            dims.append("spread")
        return dims

    def _hit_test_point(self, pos: QPointF) -> tuple[Dimension, date] | None:
        plot = self._plot_rect()
        start, _end, total_days, max_y = self._axis_bounds()
        meta = self._metadata()
        best: tuple[Dimension, date] | None = None
        best_dist = _POINT_HIT_RADIUS_PX
        for dim in self._visible_dims():
            for obs_date, val in observations_for_dimension(meta, dim):
                pt = self._to_pixel(obs_date, val, plot, start, total_days, max_y)
                dist = math.hypot(pos.x() - pt.x(), pos.y() - pt.y())
                if dist <= best_dist:
                    best_dist = dist
                    best = (dim, obs_date)
        return best

    def _hit_test_cap(self, pos: QPointF) -> Dimension | None:
        plot = self._plot_rect()
        if pos.x() < plot.right() - 28.0 or pos.x() > plot.right() + 14.0:
            return None
        _start, _end, _total_days, max_y = self._axis_bounds()
        meta = self._metadata()
        best: Dimension | None = None
        best_dy = _CAP_HIT_HALF_HEIGHT_PX
        for dim in self._visible_dims():
            cap = (
                target_height_from_metadata(meta)
                if dim == "height"
                else target_spread_from_metadata(meta)
            )
            if cap is None:
                continue
            cy = plot.bottom() - max(0.0, min(1.0, cap / max_y)) * plot.height()
            dy = abs(pos.y() - cy)
            if dy <= best_dy:
                best_dy = dy
                best = dim
        return best

    def _pick_dimension_for_click(self, pos: QPointF) -> Dimension:
        dims = self._visible_dims()
        if len(dims) == 1:
            return dims[0]
        if not dims:
            return "height"
        plot = self._plot_rect()
        start, _end, total_days, max_y = self._axis_bounds()
        day, cm = self._from_pixel(pos, plot, start, total_days, max_y)
        h = self._prepared_cache["height"].evaluate(day).value_cm
        w = self._prepared_cache["spread"].evaluate(day).value_cm
        if h is not None and w is not None:
            return "height" if abs(cm - h) <= abs(cm - w) else "spread"
        if h is not None:
            return "height"
        if w is not None:
            return "spread"
        return "height"

    def axis_tick_labels(self) -> list[str]:
        """Return the exact X-axis tick labels painted for the current bounds."""
        start, _end, total_days, _max_y = self._axis_bounds()
        labels: list[str] = []
        for i in range(5):
            frac = i / 4.0
            day = start + timedelta(days=round(frac * total_days))
            labels.append(
                str(day.year)
                if total_days >= 540
                else f"{month_abbreviation(day.month)} {day.year % 100:02d}"
            )
        return labels

    # ── Mouse interaction ─────────────────────────────────────────────────

    def _emit_readout(self, day: date, cm: float) -> None:
        self.cursor_readout.emit(
            f"{format_short_date(day)}  \u00b7  {length_text(cm, style=LengthStyle.PLANT_SIZE)}"
        )

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        declare_event(
            "GrowthCurveCanvas.mousePressEvent",
            view_only="Edits the dialog's draft growth curve; OK commits via set_plant_details.",
        )
        if event is None:
            return
        pos = event.position()
        hit = self._hit_test_point(pos)

        if event.button() == Qt.MouseButton.RightButton:
            if hit is not None:
                self.remove_point(hit[0], hit[1])
                event.accept()
                return
            super().mousePressEvent(event)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        if hit is not None:
            self._drag_mode = "point"
            self._drag_point = hit
            self._drag_origin_pos = QPointF(pos)
            self._drag_origin_date = hit[1]
            self._drag_origin_value = dict(
                observations_for_dimension(self._metadata(), hit[0])
            ).get(hit[1])
            self.set_selected_point(hit)
            event.accept()
            return

        cap_hit = self._hit_test_cap(pos)
        if cap_hit is not None:
            self._drag_mode = f"cap_{cap_hit}"
            event.accept()
            return

        plot = self._plot_rect()
        if not plot.contains(pos):
            self.set_selected_point(None)
            super().mousePressEvent(event)
            return

        # Left-click inside plot: add a new control point (or select existing same-day point).
        start, _end, total_days, max_y = self._axis_bounds()
        snap = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        day, cm = self._from_pixel(pos, plot, start, total_days, max_y, snap=snap)
        dim = self._pick_dimension_for_click(pos)
        ok, final_day = self._apply_point_edit(dim, None, day, cm)
        if not ok:
            # Click landed on an existing observation date: select and drag it rather than overwriting.
            self._drag_mode = "point"
            self._drag_point = (dim, final_day)
            self._drag_origin_pos = QPointF(pos)
            self._drag_origin_date = final_day
            self._drag_origin_value = dict(
                observations_for_dimension(self._metadata(), dim)
            ).get(final_day)
            self.set_selected_point((dim, final_day))
            event.accept()
            return
        self._drag_mode = "point"
        self._drag_point = (dim, final_day)
        self._drag_origin_pos = QPointF(pos)
        self._drag_origin_date = final_day
        self._drag_origin_value = cm
        self._emit_readout(final_day, cm)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:
        if event is None:
            return
        pos = event.position()
        plot = self._plot_rect()
        start, _end, total_days, max_y = self._axis_bounds()
        snap = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        if self._drag_mode == "point" and self._drag_point is not None:
            dim, old_date = self._drag_point
            _abs_date, pixel_cm = self._from_pixel(pos, plot, start, total_days, max_y, snap=snap)
            preserve_val = False
            if self._drag_origin_pos is not None and self._drag_origin_date is not None:
                dx = pos.x() - self._drag_origin_pos.x()
                dy = pos.y() - self._drag_origin_pos.y()
                if abs(dx) < 3.0:
                    # Pure vertical drag: preserve the exact original date (including legacy anchors).
                    new_date = self._drag_origin_date
                else:
                    delta_days = round((dx / max(1.0, plot.width())) * total_days)
                    new_date = _safe_add_days(self._drag_origin_date, delta_days)
                    if snap:
                        new_date = date(new_date.year, new_date.month, 1)
                    new_date = max(MIN_PLAN_DATE, min(MAX_PLAN_DATE, new_date))
                horizontal_dominant = abs(dx) >= abs(dy) and abs(dx) >= 3.0
                if self._drag_origin_value is not None and (
                    abs(dy) < 3.0
                    or (self._drag_origin_value < _MIN_CM and horizontal_dominant)
                ):
                    # Horizontal or horizontal-dominant drag: preserve exact stored value (including sub-1 cm).
                    new_cm = self._drag_origin_value
                    preserve_val = True
                elif dy > 0.0 and self._drag_origin_value is not None and pixel_cm > self._drag_origin_value:
                    # Dragging downward on a sub-1 cm point must never jump UP to _MIN_CM.
                    new_cm = self._drag_origin_value
                    preserve_val = True
                else:
                    new_cm = pixel_cm
            else:
                new_date = _abs_date
                new_cm = pixel_cm
            _ok, final_date = self._apply_point_edit(
                dim,
                old_date,
                new_date,
                new_cm,
                keep_old_on_collision=True,
                preserve_exact_value=preserve_val,
            )
            self._drag_point = (dim, final_date)
            self._emit_readout(final_date, new_cm)
            event.accept()
            return

        if self._drag_mode in ("cap_height", "cap_spread"):
            cap_dim: Dimension = "height" if self._drag_mode == "cap_height" else "spread"
            day, new_cm = self._from_pixel(pos, plot, start, total_days, max_y, snap=snap)
            self.set_target_cap(cap_dim, new_cm)
            self._emit_readout(day, new_cm)
            event.accept()
            return

        # Hover feedback.
        hit = self._hit_test_point(pos)
        cap_hit = self._hit_test_cap(pos) if hit is None else None
        if hit != self._hover_point:
            self._hover_point = hit
            self.update()
        if hit is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif cap_hit is not None:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif plot.contains(pos):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

        if plot.contains(pos):
            day, cm = self._from_pixel(pos, plot, start, total_days, max_y)
            self._emit_readout(day, cm)
        else:
            self.cursor_readout.emit("")
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:
        declare_event(
            "GrowthCurveCanvas.mouseReleaseEvent",
            view_only="Ends a draft control-point or cap drag inside the growth curve dialog.",
        )
        if event is None:
            return
        if self._drag_mode is not None:
            self._drag_mode = None
            self._drag_point = None
            self._drag_origin_pos = None
            self._drag_origin_date = None
            self._drag_origin_value = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ── Painting ──────────────────────────────────────────────────────────

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self.palette()
        bg = pal.base().color()
        text_color = pal.text().color()
        muted_text = QColor(text_color)
        muted_text.setAlpha(155)
        border = pal.mid().color()
        grid_color = QColor(border)
        grid_color.setAlpha(85)

        plot = self._plot_rect()
        start, end, total_days, max_y = self._axis_bounds()
        meta = self._metadata()

        # Plot background + frame.
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawRect(plot)

        # Horizontal Y grid & labels (4 intervals).
        label_font = QFont(self.font())
        label_font.setPointSize(max(7, label_font.pointSize() - 1))
        painter.setFont(label_font)
        grid_pen = QPen(grid_color, 1.0, Qt.PenStyle.DashLine)
        for i in range(5):
            frac = i / 4.0
            cm = max_y * frac
            py = plot.bottom() - frac * plot.height()
            if 0 < i < 4:
                painter.setPen(grid_pen)
                painter.drawLine(QPointF(plot.left(), py), QPointF(plot.right(), py))
            painter.setPen(muted_text)
            label_rect = QRectF(2.0, py - 8.0, plot.left() - 6.0, 16.0)
            painter.drawText(
                label_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                length_text(cm, style=LengthStyle.PLANT_SIZE),
            )

        # Vertical X grid & labels (4 intervals).
        tick_labels = self.axis_tick_labels()
        for i, text in enumerate(tick_labels):
            frac = i / 4.0
            px = plot.left() + frac * plot.width()
            if 0 < i < 4:
                painter.setPen(grid_pen)
                painter.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))
            painter.setPen(muted_text)
            lbl = QRectF(px - 28.0, plot.bottom() + 4.0, 56.0, 18.0)
            align = (
                Qt.AlignmentFlag.AlignLeft
                if i == 0
                else Qt.AlignmentFlag.AlignRight
                if i == 4
                else Qt.AlignmentFlag.AlignHCenter
            )
            painter.drawText(lbl, align | Qt.AlignmentFlag.AlignTop, text)

        # Vertical plan-date line.
        plan_date_color = series_color_for_palette("plan_date", pal)
        if start <= self._plan_date <= end:
            px = plot.left() + ((self._plan_date - start).days / total_days) * plot.width()
            date_pen = QPen(plan_date_color, 1.2, Qt.PenStyle.DashLine)
            painter.setPen(date_pen)
            painter.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))

        # Draw each visible dimension: natural reference, history, forecast, cap, control points.
        for dim in ("height", "spread"):
            if dim not in self._visible_dims():
                continue
            color = series_color_for_palette(dim, pal)
            prepared = self._prepared_cache[dim]

            # 1. Pale biological reference curve (like Paint.NET's reference diagonal).
            ref_samples = sample_growth_curve(
                self._species,
                meta,
                start,
                end,
                dim,
                self._object_type_name,
                steps=56,
                natural_reference=True,
            )
            if ref_samples:
                ref_color = QColor(color)
                ref_color.setAlpha(75)
                painter.setPen(QPen(ref_color, 1.2, Qt.PenStyle.DotLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(_curve_path(ref_samples, plot, start, total_days, max_y))

            # 2. Optional pruning cap horizontal line + right-edge drag handle.
            cap = (
                target_height_from_metadata(meta)
                if dim == "height"
                else target_spread_from_metadata(meta)
            )
            if cap is not None and cap <= max_y:
                cy = plot.bottom() - (cap / max_y) * plot.height()
                cap_color = QColor(color)
                cap_color.setAlpha(185)
                painter.setPen(QPen(cap_color, 1.2, Qt.PenStyle.DashDotLine))
                painter.drawLine(QPointF(plot.left(), cy), QPointF(plot.right(), cy))
                # Small triangular grip at the right edge.
                grip = QPainterPath()
                grip.moveTo(plot.right() - 8.0, cy)
                grip.lineTo(plot.right() + 2.0, cy - 5.0)
                grip.lineTo(plot.right() + 2.0, cy + 5.0)
                grip.closeSubpath()
                painter.setBrush(cap_color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(grip)

            # 3. Active curve split at BOTH observation boundaries:
            #    back-projection (< first) = dashed, measured history [first, last] = solid,
            #    forecast (> last) = dashed.
            obs = observations_for_dimension(meta, dim)
            samples = sample_growth_curve(
                self._species,
                meta,
                start,
                end,
                dim,
                self._object_type_name,
                steps=64,
                prepared=prepared,
            )
            if samples:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                if obs:
                    first_obs_date = obs[0][0]
                    last_obs_date = obs[-1][0]
                    back = [pt for pt in samples if pt[0] <= first_obs_date]
                    hist = [pt for pt in samples if first_obs_date <= pt[0] <= last_obs_date]
                    fore = [pt for pt in samples if pt[0] >= last_obs_date]
                    dashed_pen = QPen(color, 2.0, Qt.PenStyle.DashLine)
                    if len(back) >= 2:
                        painter.setPen(dashed_pen)
                        painter.drawPath(_curve_path(back, plot, start, total_days, max_y))
                    if len(hist) >= 2:
                        painter.setPen(QPen(color, 2.4))
                        painter.drawPath(_curve_path(hist, plot, start, total_days, max_y))
                    if len(fore) >= 2:
                        painter.setPen(dashed_pen)
                        painter.drawPath(_curve_path(fore, plot, start, total_days, max_y))
                else:
                    painter.setPen(QPen(color, 2.0, Qt.PenStyle.DashLine))
                    painter.drawPath(_curve_path(samples, plot, start, total_days, max_y))

            # 4. Control points.
            for obs_date, val in obs:
                if not (start <= obs_date <= end):
                    continue
                pt = self._to_pixel(obs_date, val, plot, start, total_days, max_y)
                is_sel = self._selected_point == (dim, obs_date)
                is_hov = self._hover_point == (dim, obs_date)
                r = 6.0 if is_sel else 5.0 if is_hov else 4.5
                if is_sel:
                    halo = QColor(color)
                    halo.setAlpha(70)
                    painter.setBrush(halo)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(pt, r + 3.5, r + 3.5)
                painter.setBrush(bg if is_sel else color)
                painter.setPen(QPen(color if is_sel else bg, 2.0))
                painter.drawEllipse(pt, r, r)


class GrowthCurveDialog(QDialog):
    """Modal Paint.NET-inspired growth curve editor dialog."""

    def __init__(
        self,
        *,
        plant_name: str,
        species: Mapping[str, Any] | None,
        instance: Mapping[str, Any] | None,
        plan_date: date,
        object_type_name: str = "TREE",
        fallback_spread_cm: float | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._species = dict(species) if isinstance(species, Mapping) else {}
        self._initial_instance = deepcopy(dict(instance or {}))
        self._plan_date = plan_date
        self._object_type_name = object_type_name
        self._syncing_controls = False
        self._selected_point_exact_value: float | None = None

        title = (
            self.tr("Growth Curve — {name}").format(name=plant_name)
            if plant_name
            else self.tr("Growth Curve")
        )
        self.setWindowTitle(title)
        self.resize(620, 480)

        root = QVBoxLayout(self)
        root.setSpacing(8)

        # ── Top bar: channel selector, checkboxes, horizon, live readout ──
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        top_row.addWidget(QLabel(self.tr("Curve:")))
        self.channel_combo = QComboBox()
        self.channel_combo.addItem(self.tr("Both"), "both")
        self.channel_combo.addItem(self.tr("Height"), "height")
        self.channel_combo.addItem(self.tr("Spread"), "spread")
        bind_signal(
            self.channel_combo.currentIndexChanged,
            self._on_channel_combo_changed,
            view_only="Switches visible curve channels in the dialog draft.",
        )
        top_row.addWidget(self.channel_combo)

        self.show_height_cb = QCheckBox(self.tr("Height"))
        self.show_height_cb.setChecked(True)
        bold_font = QFont(self.show_height_cb.font())
        bold_font.setBold(True)
        self.show_height_cb.setFont(bold_font)
        bind_signal(
            self.show_height_cb.toggled,
            self._on_visibility_toggled,
            view_only="Toggles height curve visibility in the dialog draft.",
        )
        top_row.addWidget(self.show_height_cb)

        self.show_spread_cb = QCheckBox(self.tr("Spread"))
        self.show_spread_cb.setChecked(True)
        self.show_spread_cb.setFont(bold_font)
        bind_signal(
            self.show_spread_cb.toggled,
            self._on_visibility_toggled,
            view_only="Toggles spread curve visibility in the dialog draft.",
        )
        top_row.addWidget(self.show_spread_cb)

        top_row.addSpacing(8)
        top_row.addWidget(QLabel(self.tr("Horizon:")))
        self.horizon_combo = QComboBox()
        self.horizon_combo.addItem(self.tr("Auto"), None)
        self.horizon_combo.addItem(self.tr("1 yr"), 1.0)
        self.horizon_combo.addItem(self.tr("5 yr"), 5.0)
        self.horizon_combo.addItem(self.tr("10 yr"), 10.0)
        self.horizon_combo.addItem(self.tr("20 yr"), 20.0)
        self.horizon_combo.addItem(self.tr("30 yr"), 30.0)
        bind_signal(
            self.horizon_combo.currentIndexChanged,
            self._on_horizon_changed,
            view_only="Changes the displayed chart time horizon in the dialog.",
        )
        top_row.addWidget(self.horizon_combo)

        top_row.addStretch(1)
        self.readout_label = QLabel("")
        self.readout_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top_row.addWidget(self.readout_label)
        root.addLayout(top_row)

        # ── Central interactive curve canvas ──────────────────────────────
        self.canvas = GrowthCurveCanvas(
            species=self._species,
            instance=self._initial_instance,
            plan_date=plan_date,
            object_type_name=object_type_name,
            fallback_spread_cm=fallback_spread_cm,
            parent=self,
        )
        self.canvas.cursor_readout.connect(self.readout_label.setText)
        self.canvas.selection_changed.connect(self._sync_selected_point_controls)
        self.canvas.state_changed.connect(self._sync_summary_and_caps)
        root.addWidget(self.canvas, 1)

        # ── Selected control point precision row ──────────────────────────
        point_row = QHBoxLayout()
        point_row.setSpacing(6)
        self.point_header = QLabel(self.tr("Selected point:"))
        point_row.addWidget(self.point_header)

        self.point_dim_label = QLabel(self.tr("—"))
        point_row.addWidget(self.point_dim_label)

        point_row.addWidget(QLabel(self.tr("Date:")))
        self.point_date_edit = as_date_field(QDateEdit())
        self.point_date_edit.setMinimumDate(
            QDate(MIN_PLAN_DATE.year, MIN_PLAN_DATE.month, MIN_PLAN_DATE.day)
        )
        self.point_date_edit.setMaximumDate(
            QDate(MAX_PLAN_DATE.year, MAX_PLAN_DATE.month, MAX_PLAN_DATE.day)
        )
        bind_signal(
            self.point_date_edit.dateChanged,
            self._on_point_date_changed,
            view_only="Edits the selected draft point date; OK commits via set_plant_details.",
        )
        point_row.addWidget(self.point_date_edit)

        point_row.addWidget(QLabel(self.tr("Size:")))
        self.point_size_spin = GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.point_size_spin.setRange(0.01, MAX_GROWTH_SIZE_CM)
        self.point_size_spin.setDecimals(1)
        self.point_size_spin.setSingleStep(10.0)
        self.point_size_spin.setSuffix(" cm")
        self.point_size_spin.setKeyboardTracking(False)
        bind_signal(
            self.point_size_spin.valueChanged,
            self._on_point_size_changed,
            view_only="Edits the selected draft point size; OK commits via set_plant_details.",
        )
        point_row.addWidget(self.point_size_spin)

        self.remove_point_btn = QToolButton()
        self.remove_point_btn.setText(self.tr("Remove"))
        bind_signal(
            self.remove_point_btn.clicked,
            self._on_remove_selected_point,
            view_only="Removes the selected draft point; OK commits via set_plant_details.",
        )
        point_row.addWidget(self.remove_point_btn)
        point_row.addStretch(1)
        root.addLayout(point_row)

        # ── Pruning / target caps row ─────────────────────────────────────
        cap_row = QHBoxLayout()
        cap_row.setSpacing(6)
        cap_row.addWidget(QLabel(self.tr("Pruning cap:")))

        cap_row.addWidget(QLabel(self.tr("Height:")))
        self.cap_height_spin = GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.cap_height_spin.setRange(0.0, MAX_GROWTH_SIZE_CM)
        self.cap_height_spin.setDecimals(1)
        self.cap_height_spin.setSingleStep(10.0)
        self.cap_height_spin.setSuffix(" cm")
        self.cap_height_spin.setKeyboardTracking(False)
        bind_signal(
            self.cap_height_spin.valueChanged,
            self._on_cap_height_changed,
            view_only="Edits the draft height pruning cap; OK commits via set_plant_details.",
        )
        cap_row.addWidget(self.cap_height_spin)

        self.cap_height_reset = QToolButton()
        self.cap_height_reset.setToolTip(self.tr("Reset height cap to species maximum"))
        bind_signal(
            self.cap_height_reset.clicked,
            lambda: self.cap_height_spin.setValue(0.0),
            view_only="Resets the draft height pruning cap; OK commits via set_plant_details.",
        )
        cap_row.addWidget(self.cap_height_reset)

        cap_row.addSpacing(10)
        cap_row.addWidget(QLabel(self.tr("Spread:")))
        self.cap_spread_spin = GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.cap_spread_spin.setRange(0.0, MAX_GROWTH_SIZE_CM)
        self.cap_spread_spin.setDecimals(1)
        self.cap_spread_spin.setSingleStep(10.0)
        self.cap_spread_spin.setSuffix(" cm")
        self.cap_spread_spin.setKeyboardTracking(False)
        bind_signal(
            self.cap_spread_spin.valueChanged,
            self._on_cap_spread_changed,
            view_only="Edits the draft spread pruning cap; OK commits via set_plant_details.",
        )
        cap_row.addWidget(self.cap_spread_spin)

        self.cap_spread_reset = QToolButton()
        self.cap_spread_reset.setToolTip(self.tr("Reset spread cap to species maximum"))
        self.refresh_theme_icons()
        bind_signal(
            self.cap_spread_reset.clicked,
            lambda: self.cap_spread_spin.setValue(0.0),
            view_only="Resets the draft spread pruning cap; OK commits via set_plant_details.",
        )
        cap_row.addWidget(self.cap_spread_reset)
        cap_row.addStretch(1)
        root.addLayout(cap_row)

        # ── Calibrated pace + tip line ────────────────────────────────────
        self.pace_label = QLabel("")
        self.pace_label.setProperty("secondary", True)
        root.addWidget(self.pace_label)

        tip = QLabel(
            self.tr(
                "Tip: Left-click to add or drag control points (hold Shift to snap); right-click a point to remove it."
            )
        )
        tip.setWordWrap(True)
        tip.setProperty("secondary", True)
        root.addWidget(tip)

        # ── Bottom buttons ────────────────────────────────────────────────
        bottom_row = QHBoxLayout()
        self.reset_btn = QPushButton(self.tr("Reset"))
        self.reset_btn.setToolTip(
            self.tr("Clear extra control points and pruning caps to restore the species curve")
        )
        bind_signal(
            self.reset_btn.clicked,
            self._on_reset_curve,
            view_only="Resets the draft growth curve in the dialog; OK commits via set_plant_details.",
        )
        bottom_row.addWidget(self.reset_btn)
        bottom_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        bind_signal(buttons.accepted, self.accept, op="set_plant_details")
        bind_signal(
            buttons.rejected,
            self.reject,
            view_only="Cancels the growth curve dialog without modifying the plan.",
        )
        bottom_row.addWidget(buttons)
        root.addLayout(bottom_row)

        self._apply_palette_series_colors()
        self._sync_selected_point_controls(None)
        self._sync_summary_and_caps()

    def _apply_palette_series_colors(self) -> None:
        """Apply theme-legible palette foreground colours to the curve toggles."""
        pal = self.palette()
        for cb, role in ((self.show_height_cb, "height"), (self.show_spread_cb, "spread")):
            cb_pal = QPalette(cb.palette())
            color = series_color_for_palette(role, pal)
            cb_pal.setColor(QPalette.ColorRole.WindowText, color)
            cb_pal.setColor(QPalette.ColorRole.Text, color)
            cb.setPalette(cb_pal)

    def changeEvent(self, event: QEvent | None) -> None:
        super().changeEvent(event)
        if event is not None and event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._apply_palette_series_colors()

    # ── Control handlers ──────────────────────────────────────────────────

    def _on_channel_combo_changed(self) -> None:
        if self._syncing_controls:
            return
        self._syncing_controls = True
        try:
            channel = str(self.channel_combo.currentData() or "both")
            self.show_height_cb.setChecked(channel in ("both", "height"))
            self.show_spread_cb.setChecked(channel in ("both", "spread"))
            self.canvas.set_active_channel(channel)
        finally:
            self._syncing_controls = False

    def _on_visibility_toggled(self) -> None:
        if self._syncing_controls:
            return
        self._syncing_controls = True
        try:
            sh = self.show_height_cb.isChecked()
            sw = self.show_spread_cb.isChecked()
            if not sh and not sw:
                # Keep at least one curve visible.
                self.show_height_cb.setChecked(True)
                sh = True
            channel = "both" if (sh and sw) else ("height" if sh else "spread")
            idx = self.channel_combo.findData(channel)
            if idx >= 0:
                self.channel_combo.setCurrentIndex(idx)
            self.canvas.set_channel_visibility(show_height=sh, show_spread=sw)
        finally:
            self._syncing_controls = False

    def _on_horizon_changed(self) -> None:
        self.canvas.set_horizon_years(self.horizon_combo.currentData())

    def _sync_selected_point_controls(self, selection: Any) -> None:
        self._syncing_controls = True
        try:
            has_sel = isinstance(selection, tuple) and len(selection) == 2
            self.point_date_edit.setEnabled(has_sel)
            self.point_size_spin.setEnabled(has_sel)
            self.remove_point_btn.setEnabled(has_sel)
            if not has_sel:
                self._selected_point_exact_value = None
                self.point_date_edit.setMinimumDate(
                    QDate(MIN_PLAN_DATE.year, MIN_PLAN_DATE.month, MIN_PLAN_DATE.day)
                )
                self.point_date_edit.setMaximumDate(
                    QDate(MAX_PLAN_DATE.year, MAX_PLAN_DATE.month, MAX_PLAN_DATE.day)
                )
                self.point_dim_label.setText(self.tr("None"))
                return
            dim, obs_date = selection
            pts = dict(observations_for_dimension({"plant_instance": self.canvas.instance_dict()}, dim))
            val = pts.get(obs_date)
            if val is None:
                self._selected_point_exact_value = None
                self.point_date_edit.setEnabled(False)
                self.point_size_spin.setEnabled(False)
                self.remove_point_btn.setEnabled(False)
                self.point_dim_label.setText(self.tr("None"))
                return
            self._selected_point_exact_value = float(val)
            self.point_dim_label.setText(
                self.tr("Height") if dim == "height" else self.tr("Spread")
            )
            min_d = min(MIN_PLAN_DATE, obs_date)
            max_d = max(MAX_PLAN_DATE, obs_date)
            self.point_date_edit.setMinimumDate(QDate(min_d.year, min_d.month, min_d.day))
            self.point_date_edit.setMaximumDate(QDate(max_d.year, max_d.month, max_d.day))
            self.point_date_edit.setDate(QDate(obs_date.year, obs_date.month, obs_date.day))
            self.point_size_spin.setMinimum(min(0.01, float(val) / 2.0))
            self.point_size_spin.setDecimals(decimals_for_display_cm(val, default=1))
            self.point_size_spin.setValue(val)
        finally:
            self._syncing_controls = False

    def _on_point_date_changed(self) -> None:
        """Move selected point's date while preserving its exact fractional value."""
        if self._syncing_controls or self.canvas.selected_point() is None:
            return
        qd = self.point_date_edit.date()
        new_date = date(qd.year(), qd.month(), qd.day())
        exact_val = (
            self._selected_point_exact_value
            if self._selected_point_exact_value is not None
            else self.point_size_spin.value()
        )
        if not self.canvas.update_selected_point(
            new_date, exact_val, preserve_exact_value=True
        ):
            self._sync_selected_point_controls(self.canvas.selected_point())

    def _on_point_size_changed(self) -> None:
        sel = self.canvas.selected_point()
        if self._syncing_controls or sel is None:
            return
        _dim, old_date = sel
        new_val = float(self.point_size_spin.value())
        self._selected_point_exact_value = new_val
        if not self.canvas.update_selected_point(
            old_date, new_val, preserve_exact_value=True
        ):
            self._sync_selected_point_controls(self.canvas.selected_point())

    def _on_remove_selected_point(self) -> None:
        sel = self.canvas.selected_point()
        if sel is not None:
            self.canvas.remove_point(sel[0], sel[1])

    def _on_cap_height_changed(self, value: float) -> None:
        if self._syncing_controls:
            return
        self.canvas.set_target_cap("height", value if value > 0 else None)

    def _on_cap_spread_changed(self, value: float) -> None:
        if self._syncing_controls:
            return
        self.canvas.set_target_cap("spread", value if value > 0 else None)

    def _on_reset_curve(self) -> None:
        """Clear caps and extra points while keeping in-range or legacy planting anchors."""
        self.canvas.set_instance_dict(reset_growth_curve(self.canvas.instance_dict()))

    def _sync_summary_and_caps(self) -> None:
        self._syncing_controls = True
        try:
            inst = self.canvas.instance_dict()
            meta = {"plant_species": self._species, "plant_instance": inst}

            sp_h = self._species.get("max_height_cm")
            sp_w = self._species.get("max_spread_cm")
            self.cap_height_spin.setSpecialValueText(
                self.tr("Auto ({size})").format(
                    size=length_text(float(sp_h), style=LengthStyle.PLANT_SIZE)
                )
                if isinstance(sp_h, (int, float)) and sp_h > 0
                else self.tr("Auto")
            )
            self.cap_spread_spin.setSpecialValueText(
                self.tr("Auto ({size})").format(
                    size=length_text(float(sp_w), style=LengthStyle.PLANT_SIZE)
                )
                if isinstance(sp_w, (int, float)) and sp_w > 0
                else self.tr("Auto")
            )

            th = target_height_from_metadata(meta)
            tw = target_spread_from_metadata(meta)
            self.cap_height_spin.setDecimals(decimals_for_display_cm(th, default=1))
            self.cap_spread_spin.setDecimals(decimals_for_display_cm(tw, default=1))
            self.cap_height_spin.setValue(th if th is not None else 0.0)
            self.cap_spread_spin.setValue(tw if tw is not None else 0.0)
            self.cap_height_reset.setEnabled(th is not None)
            self.cap_spread_reset.setEnabled(tw is not None)

            # Calibrated pace summary.
            h_sample = self.canvas.prepared_curve("height").evaluate(self._plan_date)
            w_sample = self.canvas.prepared_curve("spread").evaluate(self._plan_date)
            parts: list[str] = []
            if h_sample.calibrated_rate_ratio is not None:
                parts.append(
                    self.tr("Height {pct}%").format(
                        pct=round(h_sample.calibrated_rate_ratio * 100.0)
                    )
                )
            if w_sample.calibrated_rate_ratio is not None:
                parts.append(
                    self.tr("Spread {pct}%").format(
                        pct=round(w_sample.calibrated_rate_ratio * 100.0)
                    )
                )
            if parts:
                self.pace_label.setText(
                    self.tr("Calibrated growth pace: {parts} of species rate").format(
                        parts="  \u00b7  ".join(parts)
                    )
                )
            else:
                self.pace_label.setText(
                    self.tr("Static size — click inside the graph to add a measurement point.")
                )
        finally:
            self._syncing_controls = False

    def refresh_theme_icons(self) -> None:
        """Re-tint the reset buttons when the app switches theme."""
        icon = get_icon("undo", 14)
        if icon is not None:
            self.cap_height_reset.setIcon(icon)
            self.cap_spread_reset.setIcon(icon)

    def has_changes(self) -> bool:
        """True when the draft differs from the instance passed into the dialog."""
        return self.canvas.instance_dict() != self._initial_instance

    def result_details(self) -> dict[str, Any]:
        """Return the ``set_plant_details`` payload representing the edited curve."""
        inst = normalize_plant_instance_growth(self.canvas.instance_dict())
        inst_meta = {"plant_instance": inst}
        obs = raw_observations_from_metadata(inst_meta)
        planted = planting_date_from_metadata(inst_meta)
        if planted is not None:
            planted_entry = next((e for e in obs if e.get("date") == planted.isoformat()), None)
            cur_h = (
                planted_entry["height_cm"]
                if planted_entry is not None and "height_cm" in planted_entry
                else current_height_from_metadata(inst_meta)
            )
            cur_w = (
                planted_entry["spread_cm"]
                if planted_entry is not None and "spread_cm" in planted_entry
                else current_spread_from_metadata(inst_meta)
            )
        else:
            # Preserve undated static legacy measurements unless Reset explicitly cleared them.
            cur_h = current_height_from_metadata(inst_meta)
            cur_w = current_spread_from_metadata(inst_meta)
        payload: dict[str, Any] = {
            "current_height_cm": cur_h,
            "current_spread_cm": cur_w,
            "target_height_cm": inst.get("target_height_cm"),
            "target_spread_cm": inst.get("target_spread_cm"),
        }
        # Only transmit size_observations when observations exist or were present
        # initially so accepting an untouched or cap-only legacy plant never
        # materializes a synthetic size_observations list (#1309).
        if obs or "size_observations" in self._initial_instance:
            payload["size_observations"] = obs if obs else None
        return payload
