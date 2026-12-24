"""Weather forecast widget for US-12.1.

Displays a 7-day forecast strip and an expandable 14-day table.
Fetches data in a background QThread and caches results.
"""

from __future__ import annotations

import datetime
from typing import Any

from PyQt6.QtCore import QLocale, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.i18n import current_locale, format_decimal, list_separator
from open_garden_planner.core.measurement_display import precipitation_text, temperature_text
from open_garden_planner.core.unit_preference import Quantity, active_unit_system
from open_garden_planner.core.units import UnitSystem
from open_garden_planner.services.forecast_holder import (
    ForecastHolder,
    WeatherFetchWorker,
)
from open_garden_planner.services.weather_service import (
    WeatherForecast,
    _wmo_to_description,
    get_weather_service,
    wmo_to_icon,
)
from open_garden_planner.ui.icons import get_icon, get_pixmap
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.operations.context import app_operation_context
from open_garden_planner.ui.operations.network import weather_forecast
from open_garden_planner.ui.theme import set_compact, set_text_role
from open_garden_planner.ui.units_notifier import units_notifier

# Alias for backwards compatibility (historical tests patch weather_widget.get_weather_service)
get_weather_service = get_weather_service
_WeatherFetchWorker = WeatherFetchWorker


# ─── Widget ───────────────────────────────────────────────────────────────────

class WeatherWidget(QFrame):
    """Weather forecast widget: 7-day strip + expandable 14-day table."""

    forecast_ready = pyqtSignal()
    forecast_failed = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None, holder: ForecastHolder | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.__lat: float | None = None
        self.__lon: float | None = None
        self._forecast: WeatherForecast | None = None
        self.__worker: WeatherFetchWorker | None = None
        self._holder: ForecastHolder | None = None
        self._expanded = False
        self._build_ui()
        if holder is not None:
            self.set_holder(holder)

    def set_holder(self, holder: ForecastHolder | None) -> None:
        """Bind this widget as a subscriber to an app-level ForecastHolder."""
        self._holder = holder
        if holder is None:
            return
        holder.forecast_ready.connect(self._on_fetch_success)
        holder.forecast_failed.connect(self._on_fetch_error)
        holder.forecast_cleared.connect(self._on_holder_cleared)
        coords = holder.place()
        if coords is not None:
            self.set_location(*coords)
        held_forecast = holder.forecast()
        if held_forecast is not None:
            self._on_fetch_success(held_forecast)

    def _on_holder_cleared(self) -> None:
        self._forecast = None
        self._show_empty_state()

    @property
    def _lat(self) -> float | None:
        if self._holder is not None:
            return self._holder._lat
        return self.__lat

    @_lat.setter
    def _lat(self, val: float | None) -> None:
        self.__lat = val
        if self._holder is not None:
            self._holder._lat = val

    @property
    def _lon(self) -> float | None:
        if self._holder is not None:
            return self._holder._lon
        return self.__lon

    @_lon.setter
    def _lon(self, val: float | None) -> None:
        self.__lon = val
        if self._holder is not None:
            self._holder._lon = val

    @property
    def _worker(self) -> WeatherFetchWorker | None:
        if self._holder is not None:
            return self._holder._worker
        return self.__worker

    @_worker.setter
    def _worker(self, val: WeatherFetchWorker | None) -> None:
        if self._holder is not None:
            self._holder._worker = val
        else:
            self.__worker = val
        self.__worker = val

    # ── construction ────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Header bar ──────────────────────────────────────────────────
        header = QFrame()
        header.setObjectName("weatherWidgetHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 4, 6, 4)

        self._title_lbl = QLabel(self.tr("Weather Forecast"))
        set_text_role(self._title_lbl, "h2")
        header_layout.addWidget(self._title_lbl)

        header_layout.addStretch()

        self._location_lbl = QLabel()
        set_text_role(self._location_lbl, "hint")
        header_layout.addWidget(self._location_lbl)

        self._refresh_btn = QPushButton()  # themed refresh icon (was 🔄, #310)
        self._refresh_btn.setFlat(True)
        self._refresh_btn.setFixedSize(24, 22)
        set_compact(self._refresh_btn)
        self._refresh_btn.setToolTip(self.tr("Refresh forecast"))
        bind_signal(
            self._refresh_btn.clicked,
            self._on_refresh_clicked,
            op="weather_forecast",
        )
        header_layout.addWidget(self._refresh_btn)

        self._expand_btn = QPushButton()  # themed chevron (was ▾/▴, #310)
        self._expand_btn.setFlat(True)
        self._expand_btn.setFixedSize(24, 22)
        set_compact(self._expand_btn)
        self._expand_btn.setToolTip(self.tr("Show / hide full forecast"))
        bind_signal(
            self._expand_btn.clicked,
            self._on_expand_clicked,
            op="weather_forecast",
        )
        header_layout.addWidget(self._expand_btn)
        self._last_forecast: WeatherForecast | None = None
        self.refresh_theme_icons()

        outer.addWidget(header)

        # ── Loading label ───────────────────────────────────────────────
        self._loading_lbl = QLabel(self.tr("Loading forecast …"))
        set_text_role(self._loading_lbl, "hint")
        self._loading_lbl.setStyleSheet("padding: 8px 12px;")
        self._loading_lbl.hide()
        outer.addWidget(self._loading_lbl)

        # ── Empty-state label ───────────────────────────────────────────
        self._empty_lbl = QLabel(
            self.tr(
                "Set a location to enable weather forecast.\n"
                "Use File › Set Garden Location to configure GPS coordinates."
            )
        )
        set_text_role(self._empty_lbl, "hint")
        self._empty_lbl.setStyleSheet("padding: 8px 12px;")
        self._empty_lbl.setWordWrap(True)
        outer.addWidget(self._empty_lbl)

        # ── 7-day strip ─────────────────────────────────────────────────
        self._strip = QWidget()
        strip_layout = QHBoxLayout(self._strip)
        strip_layout.setContentsMargins(4, 4, 4, 4)
        strip_layout.setSpacing(4)
        self._day_cells: list[_DayCell] = []
        for _ in range(7):
            cell = _DayCell()
            self._day_cells.append(cell)
            strip_layout.addWidget(cell)
        outer.addWidget(self._strip)
        self._strip.hide()

        # ── Expandable table ────────────────────────────────────────────
        self._table = QTableWidget()
        self._table.setColumnCount(5)
        self._update_unit_headers()
        self._table.horizontalHeader().setStretchLastSection(False)
        self._table.horizontalHeader().setSectionResizeMode(1, self._table.horizontalHeader().ResizeMode.Stretch)
        self._table.setMaximumHeight(280)
        self._table.hide()
        outer.addWidget(self._table)
        units_notifier().profile_changed.connect(self._on_units_changed)

        # ── Offline / age label ─────────────────────────────────────────
        self._age_lbl = QLabel()
        set_text_role(self._age_lbl, "hint")
        self._age_lbl.setStyleSheet("padding: 2px 12px;")
        self._age_lbl.hide()
        outer.addWidget(self._age_lbl)

        self._show_empty_state()

    # ── public API ──────────────────────────────────────────────────────

    def set_location(self, lat: float | None, lon: float | None) -> None:
        """Set (or clear) the GPS location; reset UI accordingly. Another place (or
        none): the fetch still on its way for the old one is cancelled and its forecast
        forgotten — neither may land on the new place (senior review of L5: File › New
        showed the old plan's strip and computed its frost alerts against it). The
        DISCONNECT is what keeps a result already queued from landing — PF-LIF-12 says
        why and for which slots."""
        if (lat, lon) != (self._lat, self._lon):
            self.shutdown(0)  # cancelled and disconnected; it is not waited for
            self._forecast = None
        self._lat = lat
        self._lon = lon
        if self._holder is not None and self._holder.place() != (lat, lon):
            self._holder.set_location(lat, lon)
        if lat is None or lon is None:
            self._show_empty_state()
        else:
            self._location_lbl.setText(
                f"{format_decimal(lat, 2)}°{list_separator()}{format_decimal(lon, 2)}°")
            if self._forecast is None:
                self._show_loading()

    def place(self) -> tuple[float, float] | None:
        """The coordinates this widget fetches for (``set_location``), or None."""
        if self._holder is not None:
            return self._holder.place()
        if self._lat is None or self._lon is None:
            return None
        return (self._lat, self._lon)

    def refresh(self) -> None:
        """Start a background fetch for the current location."""
        if self._holder is not None:
            self._show_loading()
            self._holder.request_forecast(force=True)
            return

        if self._lat is None or self._lon is None:
            self._show_empty_state()
            return

        # Skip if a fetch for this exact location is already in flight
        if (self._worker is not None and self._worker.isRunning()
                and self._worker._lat == self._lat
                and self._worker._lon == self._lon):
            return

        self._show_loading()
        if self._worker is not None:
            old_worker = self._worker
            self._worker = None
            old_worker.shutdown(100)

        self._worker = _WeatherFetchWorker(self._lat, self._lon)
        self._worker.success.connect(self._on_fetch_success)
        self._worker.error.connect(self._on_fetch_error)
        self._worker.finished.connect(self._on_fetch_finished)
        self._worker.start()

    def shutdown(self, timeout_ms: int = 100) -> None:
        """Cancel and detach/join running worker before teardown (#483)."""
        if self._holder is not None:
            self._holder.shutdown(timeout_ms)
        worker = self.__worker
        if worker is not None:
            self.__worker = None
            worker.shutdown(timeout_ms)

    def closeEvent(self, event: Any) -> None:
        self.shutdown()
        super().closeEvent(event)

    def forecast(self) -> WeatherForecast | None:
        """Return the currently-held forecast, or None."""
        if self._holder is not None:
            return self._holder.forecast()
        return self._forecast

    @property
    def holder(self) -> ForecastHolder | None:
        """The application's forecast source, absent on a standalone widget."""
        return self._holder

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        """Keep the request while loading, without showing rows from an old location."""
        self._expanded = expanded
        self._set_expand_icon()
        self._table.setVisible(expanded and self._last_forecast is not None)

    def apply_frost_thresholds(self, orange_c: float, red_c: float) -> None:
        """Tint the 7-day strip cells that breach a frost threshold."""
        if self._forecast is None:
            return
        for i, cell in enumerate(self._day_cells):
            if i < len(self._forecast.days):
                day = self._forecast.days[i]
                if day.min_c <= red_c:
                    cell.set_frost_severity("red")
                elif day.min_c <= orange_c:
                    cell.set_frost_severity("orange")
                else:
                    cell.set_frost_severity(None)

    # ── slots ───────────────────────────────────────────────────────────

    # Both slots stay UNDECORATED: a @pyqtSlot slot still receives a result queued before
    # its worker was disconnected — the old place's forecast on the new place (PF-LIF-12).
    def _on_fetch_success(self, forecast: WeatherForecast) -> None:
        self._forecast = forecast
        self._render_forecast(forecast)
        self.forecast_ready.emit()

    def _on_fetch_error(self, message: str) -> None:
        self.forecast_failed.emit(message)
        self._show_error(message)

    def _on_fetch_finished(self) -> None:
        if self.sender() is self._worker:
            self._worker = None

    def _on_refresh_clicked(self) -> None:
        if self.place() is None:
            return
        ctx = app_operation_context(self)
        if ctx is None or self._holder is None:
            self.refresh()
        else:
            weather_forecast(ctx, refresh=True)

    def _on_expand_clicked(self) -> None:
        ctx = app_operation_context(self)
        if ctx is None or self._holder is None:
            self.set_expanded(not self._expanded)
        else:
            weather_forecast(ctx, expanded=not self._expanded)

    def _set_expand_icon(self) -> None:
        icon = get_icon("chevron_up" if self._expanded else "chevron_down")
        if icon is not None:
            self._expand_btn.setIcon(icon)

    def refresh_theme_icons(self) -> None:
        """Theme-switch hook: re-tint the header buttons and re-render the
        forecast's condition icons (#310)."""
        refresh_icon = get_icon("refresh")
        if refresh_icon is not None:
            self._refresh_btn.setIcon(refresh_icon)
        self._set_expand_icon()
        if self._last_forecast is not None:
            self._render_forecast(self._last_forecast)

    # ── rendering ───────────────────────────────────────────────────────

    def _update_unit_headers(self) -> None:
        """#907: the table names the reader's temperature and rain units."""
        temperature = self.tr("Max °F") if active_unit_system(
            Quantity.TEMPERATURE
        ) == UnitSystem.IMPERIAL else self.tr("Max °C")
        minimum = self.tr("Min °F") if active_unit_system(
            Quantity.TEMPERATURE
        ) == UnitSystem.IMPERIAL else self.tr("Min °C")
        rain = self.tr("Rain in") if active_unit_system(
            Quantity.PRECIPITATION
        ) == UnitSystem.IMPERIAL else self.tr("Rain mm")
        self._table.setHorizontalHeaderLabels([
            self.tr("Date"),
            self.tr("Weather"),
            temperature,
            minimum,
            rain,
        ])

    def _on_units_changed(self, _profile: object) -> None:
        self._update_unit_headers()
        if self._last_forecast is not None:
            self._render_forecast(self._last_forecast)

    def _render_forecast(self, forecast: WeatherForecast) -> None:
        self._last_forecast = forecast
        self._hide_all_content()

        # 7-day strip
        for i, cell in enumerate(self._day_cells):
            if i < len(forecast.days):
                cell.set_day(forecast.days[i])
                cell.show()
            else:
                cell.hide()
        self._strip.show()

        # 14-day table (data for all days)
        self._table.setRowCount(len(forecast.days))
        for row, day in enumerate(forecast.days):
            self._table.setItem(row, 0, QTableWidgetItem(day.date))
            condition_item = QTableWidgetItem(_wmo_to_description(day.weathercode))
            condition_icon = get_icon(wmo_to_icon(day.weathercode))
            if condition_icon is not None:
                condition_item.setIcon(condition_icon)
            self._table.setItem(row, 1, condition_item)
            self._table.setItem(
                row,
                2,
                QTableWidgetItem(temperature_text(day.max_c, decimals=1, with_unit=False)),
            )
            self._table.setItem(
                row,
                3,
                QTableWidgetItem(temperature_text(day.min_c, decimals=1, with_unit=False)),
            )
            self._table.setItem(
                row,
                4,
                QTableWidgetItem(precipitation_text(day.precipitation_mm, with_unit=False)),
            )
        self._table.setVisible(self._expanded)

        # Age label
        age_text = self._format_age(forecast.fetched_at)
        if age_text:
            self._age_lbl.setText(age_text)
            self._age_lbl.show()
        else:
            self._age_lbl.hide()

    # ── state helpers ───────────────────────────────────────────────────

    def _show_empty_state(self) -> None:
        self._last_forecast = None  # a theme switch must not resurrect a stale strip
        self._hide_all_content()
        self._empty_lbl.show()
        self._location_lbl.setText("")

    def _show_loading(self) -> None:
        self._last_forecast = None
        self._hide_all_content()
        self._loading_lbl.show()

    def _show_error(self, message: str) -> None:
        self._last_forecast = None
        self._hide_all_content()
        self._empty_lbl.setText(self.tr("Weather forecast unavailable:\n{message}").format(message=message))
        self._empty_lbl.show()

    def _hide_all_content(self) -> None:
        self._loading_lbl.hide()
        self._empty_lbl.hide()
        self._strip.hide()
        self._table.hide()
        self._age_lbl.hide()

    @staticmethod
    def _format_age(fetched_at_iso: str) -> str:
        """Return a human-readable age string like 'Last updated 2 h ago'."""
        try:
            fetched = datetime.datetime.fromisoformat(fetched_at_iso)
            # Ensure timezone-aware
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=datetime.UTC)
            now = datetime.datetime.now(datetime.UTC)
            delta = now - fetched
            if delta.total_seconds() < 60:
                return ""
            if delta.total_seconds() < 3600:
                minutes = int(delta.total_seconds() // 60)
                return WeatherWidget.tr("Last updated %1 min ago").replace("%1", str(minutes))
            hours = int(delta.total_seconds() // 3600)
            return WeatherWidget.tr("Last updated %1 h ago").replace("%1", str(hours))
        except Exception:
            return ""


# ─── Day cell (one day in the 7-day strip) ────────────────────────────────────

class _DayCell(QFrame):
    """One cell showing a single day's forecast."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFixedSize(90, 110)
        # Styled by theme.py's QFrame[weatherCard="true"] rules — base card
        # plus frostSeverity="orange"/"red" tints — so the cards follow the
        # active theme (the old hardcoded #fafafa broke dark mode).
        self.setProperty("weatherCard", True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self._day_lbl = QLabel()
        self._day_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_text_role(self._day_lbl, "small", "secondary")
        layout.addWidget(self._day_lbl)

        self._icon_lbl = QLabel()
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_lbl.setFixedSize(40, 40)
        layout.addWidget(self._icon_lbl)

        self._temp_lbl = QLabel()
        self._temp_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Deliberately unstyled: default body size + text_primary from the
        # global QLabel rule is exactly what the card's main line wants.
        layout.addWidget(self._temp_lbl)

        self._rain_lbl = QLabel()
        self._rain_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_text_role(self._rain_lbl, "small", "info")
        layout.addWidget(self._rain_lbl)

    def set_day(self, day: Any) -> None:
        """Populate the cell with forecast data."""
        date = datetime.date.fromisoformat(day.date)
        day_name = current_locale().dayName(date.isoweekday(), QLocale.FormatType.ShortFormat)
        self._day_lbl.setText(day_name)
        pixmap = get_pixmap(wmo_to_icon(day.weathercode), 36)
        if pixmap is not None:
            self._icon_lbl.setPixmap(pixmap)
        high = temperature_text(day.max_c, decimals=0).replace(" °", "°")
        low = temperature_text(day.min_c, decimals=0).replace(" °", "°")
        self._temp_lbl.setText(f"{high} / {low}")
        if day.precipitation_mm > 0:
            self._rain_lbl.setText(precipitation_text(day.precipitation_mm))
            self._rain_lbl.show()
        else:
            self._rain_lbl.hide()

    def set_frost_severity(self, severity: str | None) -> None:
        """Tint the cell via the theme's frostSeverity QSS property.

        Dynamic-property change → unpolish/polish so the new rule applies
        immediately (§8.17.6).
        """
        value = severity or ""
        if self.property("frostSeverity") == value:
            return
        self.setProperty("frostSeverity", value)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
