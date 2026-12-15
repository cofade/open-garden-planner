"""Plant search dialog for finding species from online databases."""

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import MISSING, fields, replace
from html import escape
from typing import Any

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.plant_cycle_label import plant_cycle_label
from open_garden_planner.core.plant_regions import badge_regions
from open_garden_planner.core.units import LengthStyle
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services.plant_api import (
    PlantAPIManager,
    PlantDetailUnavailableError,
)
from open_garden_planner.ui.edible_parts import display_edible_parts
from open_garden_planner.ui.library_actions import toggle_favorite
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.plant_region_names import region_display_name
from open_garden_planner.ui.plant_region_state import plant_region_state
from open_garden_planner.ui.plant_species_assignment import plant_source_label
from open_garden_planner.ui.theme import set_text_role, theme_color

logger = logging.getLogger(__name__)


class PlantSearchDialog(QDialog):
    """Dialog for searching plant species from online databases.

    Allows users to search for plants using the PlantAPIManager,
    which automatically tries multiple APIs with fallback.
    """

    _ONLINE_PROVIDERS = frozenset({"trefle", "perenual", "permapeople"})

    def __init__(
        self,
        api_manager: PlantAPIManager,
        parent: QWidget | None = None,
        plan_region: str | None = None,
    ) -> None:
        """Initialize the plant search dialog.

        Args:
            api_manager: PlantAPIManager instance for searching
            parent: Parent widget
            plan_region: The plan's advisory plant region id, or ``None`` when unset
        """
        super().__init__(parent)

        self._api_manager = api_manager
        self._plan_region = plan_region
        self._selected_plant: PlantSpeciesData | None = None
        self._generation = 0
        self._closed = False
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="species-search")
        self._requests: list[tuple[int, Future[list[PlantSpeciesData]]]] = []
        self._detail_request: tuple[int, PlantSpeciesData, Future[PlantSpeciesData]] | None = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(50)
        self._poll_timer.timeout.connect(self._poll_results)
        # PARENTED to the dialog: an unparented QTimer outlives the C++ widget
        # (qtbot/close deletes the dialog, the Python-owned timer keeps ticking)
        # and 500 ms later fires _perform_search() on a dead dialog — which
        # opens a modal QMessageBox.warning(self) → heap corruption
        # (0xc0000374) inside whatever test/event loop is running by then
        # (#310 battery, 2026-08-18; §11.4). done() also stops it explicitly.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._perform_search)

        self.setWindowTitle(self.tr("Search Plant Species"))
        self.setModal(True)
        self.setMinimumSize(700, 500)

        from open_garden_planner.models.plant_lists import get_plant_list_store

        self._list_store = get_plant_list_store()
        self._list_store.changed.connect(self._on_list_store_changed)

        self._setup_ui()
        plant_region_state.changed.connect(self._on_region_state_changed)
        self._perform_search()

    def _setup_ui(self) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)

        # Search input area
        search_layout = QHBoxLayout()
        search_label = QLabel(self.tr("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(self.tr("Enter plant common or scientific name..."))
        self.search_input.textChanged.connect(self._on_search_text_changed)
        self.search_input.returnPressed.connect(self._perform_search)

        self.search_button = QPushButton(self.tr("Search"))
        bind_signal(
            self.search_button.clicked,
            self._perform_search,
            view_only="Searches the plant catalogue and lists the results; nothing is written.",
        )

        search_layout.addWidget(search_label)
        search_layout.addWidget(self.search_input)
        search_layout.addWidget(self.search_button)
        layout.addLayout(search_layout)
        self.online_button = QPushButton(self.tr("Search online"))
        bind_signal(
            self.online_button.clicked,
            lambda: self._perform_search(online=True),
            view_only="Searches the online plant databases and lists the results; nothing is written.",
        )
        search_layout.addWidget(self.online_button)
        self.region_filter = QCheckBox(self.tr("My region only"))
        self.region_filter.setToolTip(
            self.tr(
                "Hides records that belong to a different plant region. "
                "Off by default; records with no region stay visible."
            )
        )
        self.region_filter.setChecked(plant_region_state.my_region_only)
        bind_signal(
            self.region_filter.toggled,
            self._on_region_filter_toggled,
            view_only=(
                "Shows or hides search results by plant region; session UI state "
                "only, nothing is written."
            ),
        )
        layout.addWidget(self.region_filter)
        from open_garden_planner.ui.widgets.trait_filters import TraitFilters

        self.trait_filters = TraitFilters(self)
        self.trait_filters.changed.connect(self._perform_search)
        layout.addWidget(self.trait_filters)

        # Status/info label
        self.status_label = QLabel(self.tr("Enter a plant name to search"))
        self.status_label.setStyleSheet(f"color: {theme_color('text_secondary')};")
        layout.addWidget(self.status_label)

        # Main content area
        content_layout = QHBoxLayout()

        # Left side: Search results list
        results_layout = QVBoxLayout()
        results_label = QLabel(self.tr("Results:"))
        set_text_role(results_label, "h2")
        self.results_list = QListWidget()
        self.results_list.itemSelectionChanged.connect(self._on_selection_changed)
        self.results_list.itemDoubleClicked.connect(self._on_result_double_clicked)
        results_layout.addWidget(results_label)
        results_layout.addWidget(self.results_list)

        # Right side: Plant details
        details_layout = QVBoxLayout()
        details_header = QHBoxLayout()
        details_label = QLabel(self.tr("Plant Details:"))
        set_text_role(details_label, "h2")
        details_header.addWidget(details_label, 1)

        self.favorite_btn = QToolButton()
        from open_garden_planner.ui.icons import get_icon

        star_icon = get_icon("star")
        if star_icon is not None:
            self.favorite_btn.setIcon(star_icon)
        self.favorite_btn.setToolTip(self.tr("Add to Favorites"))
        self.favorite_btn.setEnabled(False)
        self.favorite_btn.setCheckable(True)
        self.favorite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_signal(self.favorite_btn.clicked, self._on_toggle_favorite, op="set_favorite")
        details_header.addWidget(self.favorite_btn)

        details_layout.addLayout(details_header)
        self.details_text = QTextEdit()
        self.details_text.setReadOnly(True)
        self.details_text.setPlaceholderText(self.tr("Select a plant to view details"))
        details_layout.addWidget(self.details_text)

        content_layout.addLayout(results_layout, 2)  # 40% width
        content_layout.addLayout(details_layout, 3)  # 60% width
        layout.addLayout(content_layout)

        # Dialog buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self._on_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.ok_button = button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert self.ok_button is not None
        self.ok_button.setEnabled(False)  # Disabled until a plant is selected

        # Focus on search input
        self.search_input.setFocus()

    def _active_plan_region(self) -> str | None:
        """The explicit plan region, else the shared session region."""
        return (
            self._plan_region
            if self._plan_region is not None
            else plant_region_state.plan_region
        )

    def _on_region_filter_toggled(self, checked: bool) -> None:
        if plant_region_state.my_region_only == checked:
            self._perform_search()
        else:
            plant_region_state.set_my_region_only(checked)

    def _on_region_state_changed(self) -> None:
        if self._closed:
            return
        with QSignalBlocker(self.region_filter):
            self.region_filter.setChecked(plant_region_state.my_region_only)
        self._perform_search()

    def _on_search_text_changed(self, text: str) -> None:
        """Handle search text changes with debouncing.

        Args:
            text: New search text
        """
        # Debounce: wait 500ms after user stops typing before searching
        self._search_timer.stop()
        self._generation += 1
        if text.strip():
            self._search_timer.start(500)
        else:
            self._perform_search()

    def _perform_search(self, *, online: bool = False) -> None:
        """Offline first; online requests never block the GUI event loop."""
        from open_garden_planner.services.species_catalog import search_offline

        self._search_timer.stop()
        self._generation += 1
        query = self.search_input.text().strip()
        local = search_offline(
            query,
            layers=self.trait_filters.layers,
            functions=self.trait_filters.functions,
            plan_region=self._active_plan_region(),
            my_region_only=plant_region_state.my_region_only,
        )
        self._show_results(local)
        if not query or (local and not online):
            return
        if self._api_manager.configured_source_count == 0:
            self.status_label.setText(self.tr(
                "No plant databases are configured. Add API credentials in Preferences to search online."))
            return
        self.status_label.setText(self.tr("Searching for '{query}'...").format(query=query))
        self._requests.append((self._generation, self._executor.submit(
            self._api_manager.search, query, limit=100)))
        self._poll_timer.start()

    def _poll_results(self) -> None:
        from open_garden_planner.services.permaculture import matches_traits

        pending = []
        for generation, future in self._requests:
            if not future.done():
                pending.append((generation, future))
                continue
            if generation != self._generation or self._closed:
                continue
            try:
                records = future.result()
                records = [r for r in records if matches_traits(
                    r.to_dict(), layers=self.trait_filters.layers,
                    functions=self.trait_filters.functions)]
                self._show_results(records)
                if not records:
                    if not (self.trait_filters.layers or self.trait_filters.functions):
                        self.status_label.setText(self.tr("No plants matched '{query}'. Try another spelling or the scientific name.").format(query=self.search_input.text().strip()))
                    failed = self._api_manager.last_search_failed_sources
                    if failed:
                        self.status_label.setText(self.status_label.text() + " " + self.tr("({sources} unavailable — check Preferences.)").format(sources=", ".join(failed)))
            except Exception as error:
                logger.exception("Online species search failed")
                self.status_label.setText(self.tr("Search failed: {error}").format(error=str(error)))
                self._requests = pending
                QMessageBox.warning(self, self.tr("Search Failed"), self.tr(
                    "Failed to search plant database:\n{error}\n\nPlease check your internet connection and API credentials.").format(error=str(error)))
        self._requests = pending
        request = self._detail_request
        if request is not None and request[2].done():
            self._detail_request = None
            generation, plant, future = request
            if generation == self._generation and not self._closed and self._selected_plant is plant:
                try:
                    detail = future.result()
                    if detail.source_id != plant.source_id:
                        raise ValueError("Provider returned a different species")
                    self._selected_plant = self._merge_detail_into_search_result(plant, detail)
                except PlantDetailUnavailableError:
                    self._selected_plant = plant
                except Exception:
                    logger.exception("Selected species enrichment failed")
                    self._selected_plant = plant
                    self._warn_enrichment_failed(plant)
                self.accept()
        if not pending and self._detail_request is None:
            self._poll_timer.stop()

    def _show_results(self, results: list[PlantSpeciesData]) -> None:
        self.results_list.clear()
        self.details_text.clear()
        self._selected_plant = None
        self.ok_button.setEnabled(False)
        for data in results[:100]:
            row = QListWidgetItem(self._format_result_text(data))
            row.setData(Qt.ItemDataRole.UserRole, data)
            self.results_list.addItem(row)
        self._on_list_store_changed()
        if results:
            self.status_label.setText(self.tr("Found {count} results").format(count=len(results)))
        elif self.trait_filters.layers or self.trait_filters.functions:
            self.status_label.setText(self.tr("No matches with these filters."))
        else:
            self.status_label.setText(self.tr("No matches."))

    def done(self, result: int) -> None:
        """Settle the debounced search before the dialog goes away — a pending
        timer must never fire into a closed dialog (see __init__)."""
        self._search_timer.stop()
        self._poll_timer.stop()
        self._closed = True
        self._generation += 1
        with suppress(TypeError, RuntimeError):
            plant_region_state.changed.disconnect(self._on_region_state_changed)
        self._executor.shutdown(wait=False, cancel_futures=True)
        super().done(result)

    def _region_badge_names(self, plant_data: PlantSpeciesData) -> list[str]:
        """Translated display names of the regions this result should badge.

        Only bundled records carry catalogue region metadata; custom plants and
        online-sourced species stay unbadged even when their name matches a
        bundled species (#1250, FR-PLANT-27).
        """
        if (plant_data.data_source or "").strip().lower() != "bundled":
            return []
        from open_garden_planner.services.bundled_species_db import lookup_species

        record = lookup_species(plant_data.scientific_name) or lookup_species(
            plant_data.common_name
        )
        badges = badge_regions(
            (record or {}).get("regions"), self._active_plan_region()
        )
        return [region_display_name(region) for region in badges]

    def _format_result_text(self, plant_data: PlantSpeciesData) -> str:
        """Format a search result list entry label, including a region badge."""
        text = self.tr("{name} ({scientific}) — {source}").format(
            name=plant_data.common_name,
            scientific=plant_data.scientific_name,
            source=plant_source_label(plant_data.data_source),
        )
        for region_name in self._region_badge_names(plant_data):
            text = f"{text} · {region_name}"
        return text

    def _on_selection_changed(self) -> None:
        """Handle result selection change."""
        if self._detail_request is not None:
            self._generation += 1
            self._detail_request[2].cancel()
            self._detail_request = None
        selected_items = self.results_list.selectedItems()
        if not selected_items:
            self.details_text.clear()
            self.ok_button.setEnabled(False)
            self._selected_plant = None
            self._update_favorite_button()
            return

        # Get plant data from selected item
        item = selected_items[0]
        plant_data: PlantSpeciesData = item.data(Qt.ItemDataRole.UserRole)
        self._selected_plant = plant_data
        self.ok_button.setEnabled(True)

        # Display plant details
        self._display_plant_details(plant_data)
        self._update_favorite_button()

    def _on_toggle_favorite(self) -> None:
        """Toggle favorite status for currently selected plant."""
        if self._selected_plant:
            toggle_favorite(self._list_store, self._selected_plant, self)
            self._update_favorite_button()

    def _update_favorite_button(self) -> None:
        """Update favorite button state from store."""
        if not self._selected_plant:
            self.favorite_btn.setEnabled(False)
            self.favorite_btn.setChecked(False)
            return
        self.favorite_btn.setEnabled(True)
        is_fav = self._list_store.is_favorite(self._selected_plant)
        self.favorite_btn.setChecked(is_fav)
        self.favorite_btn.setToolTip(
            self.tr("Remove from Favorites") if is_fav else self.tr("Add to Favorites")
        )

    def _on_list_store_changed(self) -> None:
        """React to plant list store changes (update button and star icons in list)."""
        self._update_favorite_button()
        from open_garden_planner.ui.icons import get_icon

        s_icon = get_icon("star")
        for i in range(self.results_list.count()):
            item = self.results_list.item(i)
            if item is not None:
                pdata = item.data(Qt.ItemDataRole.UserRole)
                if pdata:
                    text = self._format_result_text(pdata)
                    item.setText(text)
                    badge_names = self._region_badge_names(pdata)
                    item.setToolTip(
                        self.tr("Region: {regions}").format(
                            regions=" · ".join(badge_names)
                        )
                        + f"\n{text}"
                        if badge_names
                        else ""
                    )
                    if self._list_store.is_favorite(pdata) and s_icon is not None:
                        item.setIcon(s_icon)
                    else:
                        item.setIcon(QIcon())

    def _display_plant_details(self, plant: PlantSpeciesData) -> None:
        """Display detailed information about a plant.

        Args:
            plant: Plant species data to display
        """
        html = "<html><body style='font-family: sans-serif;'>"

        # Title
        html += f"<h2>{plant.common_name}</h2>"
        html += f"<p><i>{plant.scientific_name}</i></p>"

        if plant.description:
            html += f"<p>{plant.description}</p>"

        html += "<hr>"

        # Botanical info
        if plant.family or plant.genus:
            html += f"<h3>{self.tr('Botanical Classification')}</h3><ul>"
            if plant.family:
                html += f"<li><b>{self.tr('Family:')}</b> {plant.family}</li>"
            if plant.genus:
                html += f"<li><b>{self.tr('Genus:')}</b> {plant.genus}</li>"
            html += "</ul>"

        # Growing requirements
        cycle_name = plant_cycle_label(plant.cycle, unknown=self.tr("Unknown"))
        _sun_names = {
            "unknown": self.tr("Unknown"),
            "full_sun": self.tr("Full Sun"),
            "partial_sun": self.tr("Partial Sun"),
            "partial_shade": self.tr("Partial Shade"),
            "full_shade": self.tr("Full Shade"),
        }
        _water_names = {
            "unknown": self.tr("Unknown"),
            "low": self.tr("Low"),
            "medium": self.tr("Medium"),
            "high": self.tr("High"),
        }
        html += f"<h3>{self.tr('Growing Requirements')}</h3><ul>"
        html += f"<li><b>{self.tr('Cycle:')}</b> {cycle_name}</li>"
        html += f"<li><b>{self.tr('Sun:')}</b> {_sun_names.get(plant.sun_requirement.value, plant.sun_requirement.value)}</li>"
        html += f"<li><b>{self.tr('Water:')}</b> {_water_names.get(plant.water_needs.value, plant.water_needs.value)}</li>"

        if plant.hardiness_zone_min and plant.hardiness_zone_max:
            html += f"<li><b>{self.tr('Hardiness Zones:')}</b> {plant.hardiness_zone_min}-{plant.hardiness_zone_max}</li>"
        elif plant.hardiness_zone_min:
            html += f"<li><b>{self.tr('Hardiness Zone:')}</b> {plant.hardiness_zone_min}</li>"

        if plant.soil_type:
            html += f"<li><b>{self.tr('Soil:')}</b> {plant.soil_type}</li>"

        html += "</ul>"

        # Size info
        if plant.max_height_cm or plant.max_spread_cm:
            html += f"<h3>{self.tr('Size')}</h3><ul>"
            if plant.max_height_cm:
                html += f"<li><b>{self.tr('Max Height:')}</b> {length_text(plant.max_height_cm, style=LengthStyle.PLANT_METRES)}</li>"
            if plant.max_spread_cm:
                html += f"<li><b>{self.tr('Max Spread:')}</b> {length_text(plant.max_spread_cm, style=LengthStyle.PLANT_METRES)}</li>"
            html += "</ul>"

        # Additional attributes
        if plant.edible or plant.flowering or plant.flower_color:
            html += f"<h3>{self.tr('Attributes')}</h3><ul>"
            if plant.edible:
                html += f"<li><b>{self.tr('Edible:')}</b> {self.tr('Yes')}"
                if plant.edible_parts:
                    html += f" ({escape(display_edible_parts(plant.edible_parts))})"
                html += "</li>"
            if plant.flowering:
                html += f"<li><b>{self.tr('Flowering:')}</b> {self.tr('Yes')}"
                if plant.flower_color:
                    html += f" ({plant.flower_color})"
                html += "</li>"
            html += "</ul>"

        # Data source
        html += "<hr><p style='opacity: 0.6; font-size: small;'>"
        html += self.tr("Source: {source}").format(source=plant_source_label(plant.data_source))
        if plant.source_id:
            html += f" (ID: {plant.source_id})"
        html += "</p>"

        html += "</body></html>"

        self.details_text.setHtml(html)

    def _on_result_double_clicked(self, _item: QListWidgetItem) -> None:
        """Handle double-click on a result (accept immediately).

        Args:
            _item: Clicked list item (unused)
        """
        self._on_accept()

    def _on_accept(self) -> None:
        """Handle OK button click."""
        # Stop the pending 500ms search-debounce timer FIRST. _enrich_selected_plant()
        # can open a modal QMessageBox on a failed fetch, and a modal spins its own
        # nested Qt event loop in which a still-pending timer WILL fire -- calling
        # _perform_search(), which nulls self._selected_plant and re-populates the
        # results list out from under this method, right before `accept()` commits
        # whatever selection is left. Same failure class as the #210 debounce/flush
        # incident (docs/11-risks-and-technical-debt/README.md §11.4): a pending
        # debounced action must be settled before anything destructive commits.
        self._search_timer.stop()

        if self._selected_plant is None:
            QMessageBox.warning(
                self,
                self.tr("No Selection"),
                self.tr("Please select a plant from the search results."),
            )
            return

        plant = self._selected_plant
        if plant.data_source in self._ONLINE_PROVIDERS and plant.source_id:
            self._generation += 1
            self._detail_request = (self._generation, plant, self._executor.submit(
                self._api_manager.get_by_id, plant.source_id, plant.data_source))
            self.ok_button.setEnabled(False)
            self.status_label.setText(self.tr("Loading species details…"))
            self._poll_timer.start()
        else:
            self.accept()

    def _enrich_selected_plant(self) -> None:
        """Fetch the full per-species detail record for the confirmed plant.

        Search results are sparse for most providers -- Trefle's
        `/plants/search` in particular carries only identity/taxonomy fields
        and omits `growth`/`specifications`/`foliage` entirely, so
        sun/water/pH/nutrient/foliage stay UNKNOWN on the search-result object
        no matter how correct `_parse_species()` is (issue #297). The richer
        data only exists behind `get_by_id()`. Runs once, on confirm rather
        than per browsed result, to keep this to one extra request instead of
        one per visible row (Trefle/Permapeople rate-limit concern raised in
        #297) -- and skipped for anything that isn't a known online provider
        (locally-stored custom/bundled plants have no online detail endpoint
        and are already complete).

        Guards on an *allowlist* of online providers, not a `!= "custom"`
        blocklist: a legacy or hand-edited custom-library entry can carry an
        empty `data_source` (`PlantLibrary._load()` doesn't force it to
        `"custom"` the way `add_plant`/`update_plant`/`import_from_dict` do),
        and a blocklist would let that fall through to `get_by_id("", ...)`,
        which matches no client and surfaces a spurious "Limited Plant Data"
        warning for a plant that was never supposed to be fetched at all.
        """
        plant = self._selected_plant
        if plant is None or plant.data_source not in self._ONLINE_PROVIDERS or not plant.source_id:
            return

        # setCursor (not a button disable) is the only user-visible feedback
        # this can give: get_by_id() is a synchronous, blocking call on the
        # GUI thread, so no Qt events -- including a repaint of a disabled
        # button -- are processed until it returns. The cursor still changes
        # immediately (an OS-level property, not something that needs a
        # paint event), matching the working precedent in
        # connect_ai_assistant_dialog.py / preferences_dialog.py.
        self.setCursor(Qt.CursorShape.WaitCursor)
        detail: PlantSpeciesData | None = None
        error: Exception | None = None
        unavailable = False
        try:
            detail = self._api_manager.get_by_id(plant.source_id, plant.data_source)
        except PlantDetailUnavailableError:
            # Not a failure -- a provider (e.g. Perenual's free tier, which
            # gates some species behind a paid plan and signals it as a 429
            # with a healthy rate-limit budget remaining, #297 round 4) has
            # no richer data for this specific record. Nothing is wrong; the
            # search result already has everything there is to have. Quiet:
            # no user-facing warning for something that isn't an error.
            unavailable = True
        except Exception as e:
            # PlantAPIError is documented, but a 200 response with an unexpected
            # shape reaches _parse_species() uncaught here (unlike search(), which
            # already wraps per-item parsing in `except Exception` -- manager.py).
            # Losing the user's confirmed selection to an unhandled crash would be
            # worse than falling back to the sparse search result.
            error = e
        finally:
            self.unsetCursor()

        if unavailable:
            logger.info(
                f"No richer detail available for {plant.common_name} "
                f"({plant.data_source}#{plant.source_id}); using search result as-is"
            )
            return

        if error is not None or detail is None:
            logger.warning(
                f"Failed to fetch full details for {plant.common_name} "
                f"({plant.data_source}#{plant.source_id}), using search result as-is: {error}"
            )
            self._warn_enrichment_failed(plant)
            return

        # A "successful" response can still be empty, truncated, or describe a
        # different record than the one requested. Validate identity via
        # source_id (the contract PlantAPIClient.get_by_id() documents: the
        # returned record's source_id equals the id requested) before
        # replacing a known-good sparse result with it. Deliberately NOT also
        # rejecting an empty/"Unknown" common_name here: Trefle genuinely omits
        # common_name for many real (scientific-name-only) species, and
        # rejecting on that basis would throw away a fully-populated,
        # correctly-identified detail record for exactly the plants this fix
        # exists to help.
        if detail.source_id != plant.source_id:
            logger.warning(
                f"Detail fetch for {plant.common_name} ({plant.data_source}#{plant.source_id}) "
                "returned an unexpected or empty record, using search result as-is"
            )
            self._warn_enrichment_failed(plant)
            return

        self._selected_plant = self._merge_detail_into_search_result(plant, detail)

    _ALWAYS_FROM_DETAIL = frozenset({"source_id", "data_source", "raw_data"})

    @classmethod
    def _merge_detail_into_search_result(
        cls, plant: PlantSpeciesData, detail: PlantSpeciesData
    ) -> PlantSpeciesData:
        """Overlay `detail`'s populated fields onto `plant`, not the other way
        around -- a wholesale swap silently destroyed `common_name`/`family`/
        `genus`/`image_url` whenever the detail response validly omitted them
        (senior review round 3). A hand-picked list of "identity fields" to
        protect just relocates the same risk to every OTHER field a future
        provider might leave sparse (round 4) -- generic instead: for every
        field, keep `detail`'s value UNLESS it's empty/default and `plant`'s
        isn't. The detail record and the search record are not guaranteed to
        be a superset/subset of each other in either direction, only to
        describe the same plant (already validated by the source_id check in
        `_enrich_selected_plant()`).
        """
        overrides: dict[str, Any] = {}
        for f in fields(PlantSpeciesData):
            if f.name in cls._ALWAYS_FROM_DETAIL:
                continue
            detail_value = getattr(detail, f.name)
            if detail_value is None:
                # Always empty, regardless of the field's own default --
                # correct even for fields whose real default IS None
                # (redundant with the branch below for those), and
                # necessary for fields whose default is ""/a sentinel:
                # `None == ""` is False, so without this check a client
                # that emits a present-but-null value for a str field
                # (round 5 found exactly this live in Trefle's own parser)
                # would defeat the emptiness check entirely and silently
                # blank a good search-result value.
                is_empty = True
            elif f.default is not MISSING:
                is_empty = detail_value == f.default
            elif f.default_factory is not MISSING:
                is_empty = detail_value == f.default_factory()
            else:
                # scientific_name/common_name are required (no dataclass
                # default) -- their "no data" sentinel is the parser-level
                # "Unknown" string every client falls back to, not a field
                # default.
                is_empty = detail_value in ("", "Unknown")
            if is_empty:
                plant_value = getattr(plant, f.name)
                if plant_value != detail_value:
                    overrides[f.name] = plant_value
        return replace(detail, **overrides)

    def _warn_enrichment_failed(self, plant: PlantSpeciesData) -> None:
        """Tell the user their selection will use only the basic search data.

        A silent fallback would reproduce #297's exact symptom (sun/water/pH/
        foliage stuck at UNKNOWN) with no indication anything went wrong.
        """
        # Trefle omits common_name for many scientific-name-only species --
        # exactly the plants this fix exists to help -- so fall back to
        # scientific_name rather than showing the user "...for Unknown from
        # Trefle" (#297 round 4).
        display_name = (
            plant.common_name
            if plant.common_name not in ("", "Unknown")
            else plant.scientific_name
        )
        QMessageBox.warning(
            self,
            self.tr("Limited Plant Data"),
            self.tr(
                "Could not load full details for {name} from {source}. "
                "The plant will be added with basic information only "
                "(sun, water, pH, and foliage data may be missing)."
            ).format(name=display_name, source=plant_source_label(plant.data_source)),
        )

    @property
    def selected_plant(self) -> PlantSpeciesData | None:
        """Get the selected plant species data.

        Returns:
            Selected plant data, or None if dialog was cancelled
        """
        return self._selected_plant
