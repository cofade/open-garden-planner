"""Toolbar with object-category dropdowns and the global search field.

Sits to the right of the MainToolbar and ConstraintToolbar — gives one-click
access to every placeable object, organised by category. Mirrors the click
flow that used to live in the sidebar's `GalleryPanel`.
"""

import contextlib

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QHideEvent, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import QSizePolicy, QToolBar, QToolButton, QWidget

from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import CATEGORY_ICON_TINTS, is_dark_theme
from open_garden_planner.ui.widgets.category_dropdown import CategoryDropdown
from open_garden_planner.ui.widgets.gallery_data import (
    GalleryCategory,
    GalleryItem,
    build_toolbar_categories,
    refresh_icon_thumbnails,
)
from open_garden_planner.ui.widgets.global_search import GlobalSearchField


class CategoryToolbar(QToolBar):
    """Category-buttons + global search, positioned right of constraints."""

    tool_selected = pyqtSignal(ToolType)
    item_selected = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(self.tr("Categories"), parent)

        self._categories: list[GalleryCategory] = build_toolbar_categories()
        self._category_buttons: list[QToolButton] = []
        self._category_dropdowns: list[CategoryDropdown] = []
        # The hover prefetch (#1057): ONE queue for the window, one render per
        # event-loop turn in total, the last hovered category first.
        self._hover_categories: dict[QObject, GalleryCategory] = {}
        self._prefetch: list[GalleryItem] = []
        self._prefetch_timer = QTimer(self)
        self._prefetch_timer.setInterval(0)
        self._prefetch_timer.timeout.connect(self._prefetch_step)
        self._search_field: GlobalSearchField | None = None
        self._focus_shortcut: QShortcut | None = None

        self._setup_toolbar()

    def _load_icon(self, icon_name: str) -> QIcon | None:
        """Themed icon with this category's muted identity tint (ADR-039)."""
        if not icon_name:
            return None
        return get_icon(icon_name, color=self._category_tint(icon_name))

    @staticmethod
    def _category_tint(icon_name: str) -> str | None:
        tints = CATEGORY_ICON_TINTS.get(icon_name)
        if tints is None:
            return None
        return tints[1] if is_dark_theme() else tints[0]

    def _setup_toolbar(self) -> None:
        self.setObjectName("CategoryToolbar")  # required for QMainWindow.saveState
        self.setMovable(False)
        self.setOrientation(Qt.Orientation.Horizontal)
        self.setIconSize(QSize(24, 24))

        for category in self._categories:
            self._add_category_button(category)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.addWidget(spacer)

        self._search_field = GlobalSearchField(self._categories, self)
        self._search_field.tool_selected.connect(self.tool_selected)
        self._search_field.item_selected.connect(self.item_selected)
        self.addWidget(self._search_field)

        self._focus_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        bind_signal(
            self._focus_shortcut.activated,
            self._focus_search,
            view_only="Moves the keyboard focus to the search field.",
        )

    def _add_category_button(self, category: GalleryCategory) -> None:
        button = QToolButton()
        button.setCheckable(False)
        button.setToolTip(category.name)
        button.setFixedSize(36, 36)

        icon = self._load_icon(category.icon_name)
        if icon:
            button.setIcon(icon)
            button.setIconSize(QSize(24, 24))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            button.setText(category.name[:2])

        dropdown = CategoryDropdown(category, parent=self)
        dropdown.tool_selected.connect(self.tool_selected)
        dropdown.item_selected.connect(self.item_selected)

        bind_signal(
            button.clicked,
            lambda _checked, b=button, d=dropdown: d.show_below(b),
            view_only="Opens the category's item gallery.",
        )
        # The pointer entering the button queues the category's deferred
        # thumbnails for idle time (#1057), so a click a moment later finds them.
        self._hover_categories[button] = category
        button.installEventFilter(self)

        self.addWidget(button)
        self._category_buttons.append(button)
        self._category_dropdowns.append(dropdown)

    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:
        if (event is not None and event.type() == QEvent.Type.Enter
                and watched is not None and watched in self._hover_categories):
            self._queue_prefetch(watched, self._hover_categories[watched])
        return super().eventFilter(watched, event)

    def _queue_prefetch(self, button: QObject, category: GalleryCategory) -> None:
        """Put a hovered category's deferred pictures at the head of the queue.

        It only renders: a tile still pulls its picture on its first show, and
        renders it then if the prefetch has not reached it.
        """
        pending = [item for item in category.items if not item.thumbnail_rendered]
        if not pending:
            # Fully rendered: nothing is left to do for this button.
            self._hover_categories.pop(button, None)
            button.removeEventFilter(self)
            return
        queued = set(map(id, pending))
        self._prefetch = pending + [i for i in self._prefetch if id(i) not in queued]
        self._prefetch_timer.start()

    def _prefetch_step(self) -> None:
        """Render one queued picture; stop when the queue is empty."""
        while self._prefetch:
            item = self._prefetch.pop(0)
            if not item.thumbnail_rendered:
                # A raising factory is left for the tile's first show, which logs
                # it and shows "?": an idle prefetch must not raise into the loop.
                with contextlib.suppress(Exception):
                    _ = item.thumbnail
                break
        if not self._prefetch:
            self._prefetch_timer.stop()

    def stop_prefetch(self) -> None:
        """Drop the queue; the next hover queues again."""
        self._prefetch_timer.stop()
        self._prefetch.clear()

    def hideEvent(self, event: QHideEvent | None) -> None:
        # Hidden or its window closed: idle renders would only cost time.
        self.stop_prefetch()
        super().hideEvent(event)

    def _focus_search(self) -> None:
        if self._search_field is not None:
            self._search_field.setFocus()
            self._search_field.selectAll()

    def refresh_theme_icons(self) -> None:
        """Re-tint category buttons + dropdown thumbnails after a theme switch."""
        for button, category in zip(
            self._category_buttons, self._categories, strict=True
        ):
            icon = self._load_icon(category.icon_name)
            if icon is not None:
                button.setIcon(icon)
        refresh_icon_thumbnails(self._categories)
        for dropdown in self._category_dropdowns:
            dropdown.refresh_thumbnails()
