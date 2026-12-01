"""Unified Tasks dashboard tab (US-C2, #188).

Aggregates auto-generated tasks (planting-calendar windows, succession sow/clear,
soil amendments, frost protection) plus user-created manual tasks into one
grouped list (Overdue / Today / This Week / Upcoming / No date, plus Snoozed and
Done sections). Each task can be navigated-to, completed, snoozed, dismissed and
— for manual tasks — edited/deleted.

The task *generation* is delegated to the pure, Qt-free
:mod:`open_garden_planner.services.task_generator`; this module only builds the
:class:`~open_garden_planner.services.task_generator.PlanState` snapshot from the
live scene/project (``build_plan_state``) and renders the result. Per-task status
(done/snooze/dismiss) lives in the project's ``task_states`` and is resolved at
render time via :func:`open_garden_planner.services.task_status.effective_status`,
so simply reopening the project the next day re-buckets and un-snoozes correctly.
"""
from __future__ import annotations

import datetime
import logging
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.sim_clock import plan_day_of
from open_garden_planner.services.task_generator import (
    Task,
    build_plan_state,
    classify_urgency,
    generate_actionable_for_surface,
)
from open_garden_planner.services.task_status import effective_status
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_action, bind_signal
from open_garden_planner.ui.theme import (
    URGENCY_TOKENS,
    set_compact,
    set_text_role,
    theme_color,
    urgency_dot,
)
from open_garden_planner.ui.units_notifier import units_notifier
from open_garden_planner.ui.views.task_text import task_row_text
from open_garden_planner.ui.widgets.elided_label import ElidedLabel

logger = logging.getLogger(__name__)

# ``build_plan_state`` lives in the (Qt-free) task_generator module now and is
# shared with the planting-calendar dashboard (#228); re-exported here for the
# Tasks tab's own use and for callers/tests importing it from this module.

# Refresh debounce — coalesce edit bursts to at most one regeneration/second.
_REFRESH_DEBOUNCE_MS = 1000

# Active urgency buckets in display order, with translatable headers resolved
# lazily (so QCoreApplication picks up the installed translator).
_BUCKET_ORDER = ("overdue", "today", "this_week", "upcoming", "no_date")

def _urgency_color(bucket: str) -> str:
    """Hex for an urgency bucket — the ONE shared map in theme.py, so this
    tab and the calendar dashboard can never color the same urgency
    differently (#228 convergence, ADR-039 review round)."""
    return theme_color(URGENCY_TOKENS.get(bucket, "text_disabled"))


class TasksView(QWidget):
    """The Tasks dashboard tab."""

    #: Switch to the canvas and select the bed with this UUID string.
    navigate_to_bed = pyqtSignal(str)
    #: Switch to the canvas and select all items of this species key.
    navigate_to_species = pyqtSignal(str)
    #: Switch to the canvas and select the items with these UUID strings.
    navigate_to_items = pyqtSignal(object)

    def __init__(
        self,
        canvas_scene: Any,
        project_manager: Any,
        command_manager: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scene = canvas_scene
        self._pm = project_manager
        self._cmd = command_manager
        self._soil_service: Any | None = None
        self._frost_alerts: list = []
        #: The app's operation context (``set_operation_context``); a view built on its
        #: own (a test) writes through one made from its own members.
        self._op_context: Any | None = None
        #: Each row's action buttons sit in a box; all boxes get one width after
        #: a rebuild, so the columns left of them line up (#796).
        self._action_boxes: list[QWidget] = []

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(_REFRESH_DEBOUNCE_MS)
        self._refresh_timer.timeout.connect(self._on_refresh_timer)

        self._build_ui()
        # Frost titles are generated text (#907): a live unit switch must
        # regenerate them, not wait for the next unrelated refresh.
        units_notifier().profile_changed.connect(self._on_units_profile_changed)
        self.refresh()

    # ── setup ────────────────────────────────────────────────────────────────
    def set_soil_service(self, service: Any) -> None:
        """Inject the soil service used to compute amendment tasks."""
        self._soil_service = service

    def set_operation_context(self, context: Any) -> None:
        """Give the view the app's operation context, the one the agent's tools run with."""
        self._op_context = context

    def _operation_context(self) -> Any:
        """The context a task-status write runs with (#821)."""
        if self._op_context is not None:
            return self._op_context
        from open_garden_planner.core.commands import CommandManager
        from open_garden_planner.ui.operations.plan_data import standalone_context

        if self._cmd is None:
            self._cmd = CommandManager()  # a view built on its own gets a stack of its own
        return standalone_context(
            scene=self._scene,
            project_manager=self._pm,
            command_manager=self._cmd,
            soil_service=self._soil_service,
            tasks_view=self,
            _agent_frost_alerts=self._frost_alerts,
        )

    def _set_status(self, task: Task, status: str, snooze_until: str | None = None) -> None:
        """Run the one task-status body on ``task`` (one undo step), or do nothing.

        A request that changes nothing ("unchanged") does nothing, silently; any other
        refusal is logged, never raised out of a Qt slot.
        """
        from open_garden_planner.ui.operations.plan_data import apply_task_status

        try:
            apply_task_status(self._operation_context(), task.task_id, status, snooze_until)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logger.warning("Task status change refused: %s", refused)

    def set_frost_alerts(self, alerts: list) -> None:
        """Receive frost alerts from the calendar view's single weather fetch."""
        self._frost_alerts = list(alerts or [])
        self.schedule_refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        title = QLabel(self.tr("Tasks"))
        set_text_role(title, "h1")
        header.addWidget(title)
        header.addStretch()
        add_btn = QPushButton(self.tr("Add Task"))
        add_btn.clicked.connect(self._on_add_task)
        header.addWidget(add_btn)
        layout.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(4)
        self._content_layout.addStretch()
        scroll.setWidget(self._content)
        layout.addWidget(scroll)

    # ── refresh ──────────────────────────────────────────────────────────────
    def schedule_refresh(self) -> None:
        """Coalesce refresh requests to at most one per second (#188)."""
        self._refresh_timer.start()

    def apply_theme_colors(self, _colors: dict[str, str]) -> None:
        """Re-render on theme switch — urgency colors are palette-driven."""
        self.schedule_refresh()

    def _on_units_profile_changed(self, _profile: object) -> None:
        self.schedule_refresh()

    def _on_refresh_timer(self) -> None:
        """Debounced refresh — skip the heavy rebuild while the tab is hidden
        (the tab-switch handler refreshes it when it next becomes visible)."""
        if not self.isVisible():
            return
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the task list from current project state."""
        self._clear_content()
        self._action_boxes = []
        try:
            state = build_plan_state(
                self._scene, self._pm, self._frost_alerts, self._soil_service,
                today=plan_day_of(self._scene),
                weather_today=datetime.date.today(),
            )
        except RuntimeError:
            return  # scene torn down (shutdown)
        # generate_actionable_for_surface, not generate_all: the frost-relative
        # windows are anchored on EVERY year whose frost can reach "now", not on
        # this year only (#414). The old single-anchor read meant a tomato
        # harvest running 29 Nov – 7 Feb vanished from this tab on 1 January,
        # and a plan could read "No tasks — you're all caught up." while open.
        # The helper re-applies this tab's own urgency rule after the multi-anchor
        # pass, so the listing stays as narrow as before.
        tasks = generate_actionable_for_surface(state)
        today = state.today
        task_states = self._pm.task_states

        buckets: dict[str, list[Task]] = {b: [] for b in _BUCKET_ORDER}
        snoozed: list[Task] = []
        done: list[Task] = []
        for task in tasks:
            eff = effective_status(task_states.get(task.task_id), today)
            if eff in ("archived", "dismissed"):
                continue
            if eff == "snoozed":
                snoozed.append(task)
            elif eff == "done":
                done.append(task)
            else:
                buckets[self._bucket(task, today)].append(task)

        headers = {
            "overdue": self.tr("Overdue"),
            "today": self.tr("Today"),
            "this_week": self.tr("This Week"),
            "upcoming": self.tr("Upcoming"),
            "no_date": self.tr("No date"),
        }
        any_rows = False
        for bucket in _BUCKET_ORDER:
            rows = buckets[bucket]
            if rows:
                any_rows = True
                self._add_section(headers[bucket], _urgency_color(bucket), rows)
        if snoozed:
            self._add_section(
                self.tr("Snoozed"), theme_color("text_disabled"), snoozed, snoozed=True
            )
        if done:
            self._add_section(
                self.tr("Done"), theme_color("text_disabled"), done, is_done=True
            )

        self._align_action_columns()

        if not any_rows and not snoozed and not done:
            empty = QLabel(self.tr("No tasks — you're all caught up."))
            set_text_role(empty, color_role="secondary")
            empty.setStyleSheet("padding: 24px;")
            self._content_layout.insertWidget(self._content_layout.count() - 1, empty)

    def _align_action_columns(self) -> None:
        """Give every row's action box the width of the widest one.

        A row has one to four buttons (Done / Snooze, then Dismiss or Edit +
        Delete). Right-aligned as they were, each extra button pushed the date
        and the arrow of ITS row to the left, so those two columns zig-zagged
        down the list (#796). The boxes are measured, never a constant: the
        button texts are translated.
        """
        if not self._action_boxes:
            return
        width = max(box.sizeHint().width() for box in self._action_boxes)
        for box in self._action_boxes:
            box.setFixedWidth(width)

    @staticmethod
    def _bucket(task: Task, today: datetime.date) -> str:
        """Render-time urgency bucket for a task (manual tasks may fall outside
        the generators' actionable window, so re-derive defensively).

        A frost alert is REAL-WORLD data (#859): it is bucketed against the wall
        day, not the plan's simulated day, or a live warning would read as years
        overdue on a plan standing in 2031.
        """
        if task.start_date is not None and task.end_date is not None:
            reference = datetime.date.today() if task.source == "frost" else today
            urgency = classify_urgency(task.start_date, task.end_date, reference)
            if urgency is not None:
                return urgency
            return "overdue" if task.end_date < reference else "upcoming"
        return "no_date"

    def _clear_content(self) -> None:
        while self._content_layout.count() > 1:  # keep the trailing stretch
            item = self._content_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)  # detach now so findChildren reflects the rebuild
                w.deleteLater()

    # ── rendering ─────────────────────────────────────────────────────────────
    def _add_section(
        self,
        title: str,
        color: str,
        tasks: list[Task],
        *,
        snoozed: bool = False,
        is_done: bool = False,
    ) -> None:
        header = QLabel(f"{title} ({len(tasks)})")
        header.setStyleSheet(f"font-weight: bold; color: {color}; margin-top: 6px;")
        self._content_layout.insertWidget(self._content_layout.count() - 1, header)
        for task in sorted(tasks, key=lambda t: (t.start_date or datetime.date.max)):
            self._content_layout.insertWidget(
                self._content_layout.count() - 1,
                self._build_row(task, color, snoozed=snoozed, is_done=is_done),
            )

    def _build_row(
        self,
        task: Task,
        color: str,
        *,
        snoozed: bool,
        is_done: bool,
    ) -> QFrame:
        row = QFrame()
        row.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(6)

        dot = QLabel()  # painted urgency marker (was the "●" text glyph, #310)
        dot.setFixedSize(14, 14)
        dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dot.setPixmap(urgency_dot(QColor(color)))
        layout.addWidget(dot)

        # Elided: a long title and its notes must not push the row's date,
        # arrow and buttons out of view (a label is never narrower than its text).
        label = ElidedLabel(self._row_text(task))
        if is_done:
            set_text_role(label, color_role="disabled")
            label.setStyleSheet("text-decoration: line-through;")
        layout.addWidget(label, 1)

        # The date, the arrow and the action box are three COLUMNS: every row
        # has all three at the same width, filled or not (#796).
        date_lbl = QLabel(task.start_date.isoformat() if task.start_date is not None else "")
        set_text_role(date_lbl, color_role="secondary")
        date_lbl.setFixedWidth(QFontMetrics(date_lbl.font()).horizontalAdvance("8888-88-88") + 6)
        layout.addWidget(date_lbl)

        # Navigate
        go = QPushButton()
        go_icon = get_icon("go_to")
        if go_icon is not None:
            go.setIcon(go_icon)
        go.setFixedWidth(28)
        set_compact(go)
        go.setToolTip(self.tr("Show on canvas"))
        policy = go.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        go.setSizePolicy(policy)
        layout.addWidget(go)
        if task.bed_id or task.species_key or task.item_ids:
            go.clicked.connect(lambda _=False, t=task: self._navigate(t))
        else:
            go.hide()

        actions = QWidget()
        action_layout = QHBoxLayout(actions)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(6)
        layout.addWidget(actions)
        self._action_boxes.append(actions)

        def add_action(text: str) -> QPushButton:
            # No fixed width: the 56 px of "Done" cut "Erledigt". A row button
            # is as wide as its text, without the dialog-button minimum.
            button = QPushButton(text)
            set_compact(button)
            action_layout.addWidget(button)
            return button

        if snoozed:
            unsnooze = add_action(self.tr("Un-snooze"))
            bind_signal(
                unsnooze.clicked,
                lambda _=False, t=task: self._set_status(t, "open"),
                op="set_task_status",
            )
        elif not is_done:
            done_btn = add_action(self.tr("Done"))
            bind_signal(
                done_btn.clicked, lambda _=False, t=task: self._mark_done(t), op="set_task_status"
            )

            snooze_btn = add_action(self.tr("Snooze"))
            snooze_btn.clicked.connect(lambda _=False, t=task, b=snooze_btn: self._snooze_menu(t, b))

            if task.source == "manual":
                edit_btn = add_action(self.tr("Edit"))
                edit_btn.clicked.connect(lambda _=False, t=task: self._edit_manual(t))
                del_btn = add_action(self.tr("Delete"))
                del_btn.clicked.connect(lambda _=False, t=task: self._delete_manual(t))
            elif task.dismissible:
                dismiss_btn = add_action(self.tr("Dismiss"))
                bind_signal(
                    dismiss_btn.clicked,
                    lambda _=False, t=task: self._set_status(t, "dismissed"),
                    op="set_task_status",
                )
        else:
            reopen = add_action(self.tr("Reopen"))
            bind_signal(
                reopen.clicked,
                lambda _=False, t=task: self._set_status(t, "open"),
                op="set_task_status",
            )
        action_layout.addStretch(1)
        return row

    def _row_text(self, task: Task) -> str:
        label = task_row_text(task.task_type, task.title)
        if task.notes:
            return f"{label} — {task.notes}"
        return label

    # ── actions ───────────────────────────────────────────────────────────────
    def _navigate(self, task: Task) -> None:
        if task.bed_id:
            self.navigate_to_bed.emit(task.bed_id)
        elif task.item_ids:
            self.navigate_to_items.emit(list(task.item_ids))
        elif task.species_key:
            self.navigate_to_species.emit(task.species_key)

    def _mark_done(self, task: Task) -> None:
        self._set_status(task, "done")

    def _snooze_menu(self, task: Task, anchor: QWidget) -> None:
        from PyQt6.QtCore import Qt

        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        today = plan_day_of(self._scene)
        options = [
            (self.tr("1 day"), 1),
            (self.tr("1 week"), 7),
            (self.tr("2 weeks"), 14),
        ]
        for label, days in options:
            until = (today + datetime.timedelta(days=days)).isoformat()
            menu.addAction(
                bind_action(
                    label,
                    op="set_task_status",
                    parent=menu,
                    triggered=lambda _=False, t=task, u=until: self._set_status(t, "snoozed", u),
                )
            )
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _on_add_task(self) -> None:
        from open_garden_planner.ui.dialogs.task_dialog import TaskDialog

        dialog = TaskDialog(self, scene=self._scene)
        if dialog.exec():
            self._commit_manual(dialog.result_task(), edit=False)

    def _edit_manual(self, task: Task) -> None:
        from open_garden_planner.ui.dialogs.task_dialog import TaskDialog

        existing = self._pm.get_manual_task(task.task_id)
        if existing is None:
            return
        dialog = TaskDialog(self, task=existing, scene=self._scene, edit_mode=True)
        if dialog.exec():
            self._commit_manual(dialog.result_task(), edit=True)

    def _delete_manual(self, task: Task) -> None:
        from open_garden_planner.core.commands import (
            DeleteManualTaskCommand,
        )

        cmd = DeleteManualTaskCommand(self._pm, task.task_id)
        if self._cmd is not None:
            self._cmd.execute(cmd)
        else:
            cmd.execute()

    def _commit_manual(self, task: Any, *, edit: bool) -> None:
        from open_garden_planner.core.commands import (
            AddManualTaskCommand,
            EditManualTaskCommand,
        )

        cmd = (
            EditManualTaskCommand(self._pm, task)
            if edit
            else AddManualTaskCommand(self._pm, task)
        )
        if self._cmd is not None:
            self._cmd.execute(cmd)
        else:
            cmd.execute()
