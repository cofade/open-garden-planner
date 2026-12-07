"""Soil test entry dialog (US-12.10a).

Right-click a bed → "Add soil test…" or Garden → "Set default soil test…"
to open this dialog. On accept, ``result_record()`` returns a populated
``SoilTestRecord`` ready to be wrapped in an ``AddSoilTestCommand``.

Two entry modes:
  * Kit  — categorical Rapitest labels (Depleted/Deficient/...)
  * Lab  — numeric ppm input for each macronutrient

The categorical levels are always populated; in Lab mode the dialog also
records the raw ppm values on the record for later use by the amendment
calculator (US-12.10c). pH and notes apply to both modes.
"""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from datetime import date as _date
from typing import Any

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.i18n import LocalizedNumber, format_decimal
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.models.amendment import AmendmentRecommendation
from open_garden_planner.models.soil_test import (
    KIT_LEVEL_SCALES,
    LAB_PPM_KEYS,
    LAB_PPM_RANGE,
    SOIL_PH_RANGE,
    SoilTestHistory,
    SoilTestRecord,
)
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.date_fields import as_date_field
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.widgets import SoilSparklineWidget

# Categorical labels for the kit scale. Index = stored level value. N, P and K share
# the 0-4 scale (Depleted/Deficient/Adequate/Sufficient/Surplus); Ca/Mg/S use
# Low/Medium/High (0-2). ``KIT_LEVEL_LABELS_KEY`` is the one per-nutrient table the entry
# combos, the target combos, the History row and the trend legends read; its lengths are
# ``high + 1`` (indexed by the stored ordinal) and drift-tested against
# ``models.soil_test.KIT_LEVEL_SCALES`` (#1191).
_NPK_LABELS_KEY = ("Depleted", "Deficient", "Adequate", "Sufficient", "Surplus")
_SECONDARY_LABELS_KEY = ("Low", "Medium", "High")
KIT_LEVEL_LABELS_KEY: dict[str, tuple[str, ...]] = {
    "n": _NPK_LABELS_KEY,
    "p": _NPK_LABELS_KEY,
    "k": _NPK_LABELS_KEY,
    "ca": _SECONDARY_LABELS_KEY,
    "mg": _SECONDARY_LABELS_KEY,
    "s": _SECONDARY_LABELS_KEY,
}


class SoilTestDialog(QDialog):
    """Modal dialog for entering a single soil test record."""

    def __init__(
        self,
        parent: QWidget | None = None,
        target_id: str = "",
        target_name: str = "",
        existing_latest: SoilTestRecord | None = None,
        existing_history: SoilTestHistory | None = None,
        existing_default_history: SoilTestHistory | None = None,
        bed_area_m2: float = 0.0,
        edit_mode: bool = False,
        project_manager: Any | None = None,
        operation_context: Any | None = None,
        save_handler: Callable[[SoilTestRecord], bool | None] | None = None,
        refusal_messages: Mapping[str, str] | None = None,
    ) -> None:
        """Initialise the dialog.

        Args:
            parent: Parent widget for centring/modal behaviour.
            target_id: Bed UUID string or the literal ``"global"`` (informational).
            target_name: Human-readable name of the bed (used in the title); empty
                or ``"global"`` is displayed as the default-soil-test title.
            existing_latest: Optional record to pre-populate the form (e.g. when
                editing or re-opening for an existing target). In edit_mode this
                is the record being edited; its ``id`` is preserved on save.
            existing_history: Optional full history used to render the History
                tab (sparklines + past-tests list, US-12.10e). When ``None`` or
                empty the History tab shows placeholders. Ignored in edit_mode.
            bed_area_m2: Bed area in square metres. When > 0 the inline
                "Amendments for this bed" section is shown (US-12.10c). The
                global default test passes 0 to keep the section hidden.
            edit_mode: When True, the dialog is editing an existing record:
                History tab is hidden, the title reads "Edit Soil Test", and
                ``result_record()`` preserves ``existing_latest.id`` instead of
                generating a new uuid.
            project_manager: Optional ``ProjectManager`` — used by Edit/Delete
                buttons in the History tab to run undoable commands.
            operation_context: Optional ``OpContext`` the History tab's Edit and Delete
                run through (issue #171, #820): they call the soil record helpers, so a
                dialog edit and an agent edit are the same undo step.
            save_handler: The callable that writes the accepted record (the window's
                new-record save, or the History tab's edit). It runs BEFORE the dialog
                accepts and returns whether it wrote a record (``False``: nothing
                changed, for the status bar). It may raise ``OperationRefused``; the
                dialog then stays open with the entered values and shows the translated
                refusal instead of accepting.
            refusal_messages: The ``code -> translated text`` map ``save_handler``'s
                refusals are shown with (the window's ``lab_soil_refusal_messages``).
        """
        super().__init__(parent)
        self._target_id = target_id
        self._bed_area_m2 = bed_area_m2
        self._edit_mode = edit_mode
        self._edit_record_id = existing_latest.id if (edit_mode and existing_latest) else None
        self._edit_original_mode = existing_latest.mode if (edit_mode and existing_latest) else None
        # Whether the record being edited STORES any ppm reading (a measured 0.0 or a
        # 0.01 that the one-decimal spin shows as 0.0 included): saving it as Kit drops
        # them, so the prompt asks from the stored record, never from what the spins show.
        self._edit_original_has_ppm = bool(
            edit_mode
            and existing_latest is not None
            and any(getattr(existing_latest, key) is not None for key in LAB_PPM_KEYS)
        )
        self._project_manager = project_manager
        self._operation_context = operation_context
        self._save_handler = save_handler
        self._refusal_messages = dict(refusal_messages or {})
        self._last_save_result: bool | None = None
        self._existing_history = existing_history
        # F6: global default records merged into the History tab list (sparklines
        # plot bed records only). None when this dialog is for the global target.
        self._existing_default_history = existing_default_history
        # What the one-decimal lab pH/ppm widgets were loaded with. A widget still
        # showing its loaded value is untouched, so result_record() keeps the stored
        # value EXACTLY: a measured 0.0 is not the blank sentinel, and 12.345 is not
        # rounded to 12.3 by a notes-only save (#1169 review round 2).
        self._loaded_ph_value: float | None = None
        self._loaded_ph_widget = 0.0
        self._loaded_ppm_values: dict[str, float | None] = dict.fromkeys(LAB_PPM_KEYS)
        self._loaded_ppm_widgets: dict[str, float] = dict.fromkeys(LAB_PPM_KEYS, 0.0)
        # The mode the form opened in and every mode the user visited. An add form that
        # opens on Lab and is explicitly switched away and back is a Lab attempt, not an
        # untouched no-op, even when the final fields are blank (#1190 review).
        self._initial_mode_index = 0
        self._visited_mode_indexes: set[int] = {0}

        if edit_mode:
            self.setWindowTitle(self.tr("Edit Soil Test"))
        elif not target_name or target_id == "global":
            self.setWindowTitle(self.tr("Default Soil Test"))
        else:
            self.setWindowTitle(self.tr("Soil Test — {name}").format(name=target_name))
        self.setModal(True)
        self.setMinimumWidth(450)

        self._setup_ui(existing_history)
        if existing_latest is not None:
            self._populate(existing_latest)
        self._initial_mode_index = self._mode_combo.currentIndex()
        self._visited_mode_indexes = {self._initial_mode_index}
        self._remember_loaded_widgets()
        self._refresh_amendments()

    # ── UI construction ──────────────────────────────────────────────────────

    def _setup_ui(self, existing_history: SoilTestHistory | None) -> None:
        layout = QVBoxLayout(self)

        if self._edit_mode:
            # Edit mode: no tabs, just the entry form.
            layout.addWidget(self._build_entry_tab())
        else:
            self._tabs = QTabWidget()
            self._tabs.addTab(self._build_entry_tab(), self.tr("Entry"))
            self._tabs.addTab(
                self._build_history_tab(existing_history), self.tr("History")
            )
            layout.addWidget(self._tabs)

        # OK / Cancel — at dialog level, outside the tabs.
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        # The window writes an accepted laboratory add through record_lab_soil_test;
        # the History editor's Save writes through edit_lab_soil_test (or the kit
        # helper) in its save_handler (#1169).
        if self._edit_mode:
            bind_signal(
                button_box.accepted,
                self._on_save,
                op="edit_lab_soil_test",
            )
        else:
            bind_signal(
                button_box.accepted,
                self._on_save,
                op="record_lab_soil_test",
            )
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _on_save(self) -> None:
        """Accept the dialog, or let an edit's handler validate before accepting.

        The History editor's handler runs the operation; a refusal keeps the editor
        open and shows the translated text (never the agent's English sentence).
        """
        if (
            self._edit_mode
            and self._edit_original_has_ppm
            and self._mode_combo.currentData() == "kit"
        ):
            # Saving a laboratory record on the Kit page drops its ppm readings.
            answer = QMessageBox.question(
                self,
                self.tr("Replace laboratory readings?"),
                self.tr(
                    "Saving on the Kit page removes the ppm readings of this "
                    "laboratory record. Continue?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if self._save_handler is not None:
            from open_garden_planner.core.tools.refusal_messages import message_for

            try:
                self._last_save_result = self._save_handler(self.result_record())
            except OperationRefused as refused:
                text = message_for(self._refusal_messages, refused)
                QMessageBox.warning(self, self.tr("Soil test not saved"), text)
                return
        self.accept()

    @property
    def last_save_result(self) -> bool | None:
        """Whether the last Save wrote a record (``False``: nothing changed)."""
        return self._last_save_result

    @property
    def explicit_lab_attempt(self) -> bool:
        """True when a Lab-opening add form was switched away and back to Lab.

        A blank form that simply opened on a Lab record is an untouched no-op; one the
        user deliberately left Lab and returned to is a Lab save attempt, so the caller
        routes it through the missing-ppm validation (#1190 review).
        """
        return (
            self._initial_mode_index == 1
            and 0 in self._visited_mode_indexes
            and self._mode_combo.currentIndex() == 1
        )

    def _remember_loaded_widgets(self) -> None:
        """Snapshot what the one-decimal pH/ppm widgets display after loading."""
        self._loaded_ph_widget = self._ph_spin.value()
        self._loaded_ppm_widgets = {
            key: self._ppm_spins[key].value() for key in LAB_PPM_KEYS
        }

    def _build_entry_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        # Date row
        meta_form = QFormLayout()
        self._date_edit = as_date_field(QDateEdit())
        today = _date.today()
        self._date_edit.setDate(QDate(today.year, today.month, today.day))
        meta_form.addRow(self.tr("Date"), self._date_edit)

        # Mode toggle (Kit categorical vs Lab ppm)
        self._mode_combo = QComboBox()
        self._mode_combo.addItem(self.tr("Kit (categorical)"), userData="kit")
        self._mode_combo.addItem(self.tr("Lab (ppm)"), userData="lab")
        bind_signal(
            self._mode_combo.currentIndexChanged,
            self._on_mode_changed,
            view_only="Switches the dialog's input page.",
        )
        meta_form.addRow(self.tr("Mode"), self._mode_combo)

        # Soil texture (US-12.11) — drives structural amendment recommendations.
        self._soil_texture_combo = QComboBox()
        self._soil_texture_combo.addItem(self.tr("(unknown)"), userData=None)
        self._soil_texture_combo.addItem(self.tr("Sandy"), userData="sandy")
        self._soil_texture_combo.addItem(self.tr("Loamy"), userData="loamy")
        self._soil_texture_combo.addItem(self.tr("Clayey"), userData="clayey")
        self._soil_texture_combo.addItem(self.tr("Compacted"), userData="compacted")
        meta_form.addRow(self.tr("Soil texture"), self._soil_texture_combo)
        layout.addLayout(meta_form)

        # pH (shared between both modes)
        ph_form = QFormLayout()
        self._ph_spin = QDoubleSpinBox()
        self._ph_spin.setRange(*SOIL_PH_RANGE)
        self._ph_spin.setDecimals(1)
        self._ph_spin.setSingleStep(0.1)
        self._ph_spin.setSpecialValueText(self.tr("—"))  # 0.0 = "not entered"
        self._ph_spin.setValue(0.0)
        ph_form.addRow(self.tr("pH (0–14)"), self._ph_spin)
        layout.addLayout(ph_form)

        # Stacked: index 0 = Kit (categorical combos), index 1 = Lab (ppm spins)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_kit_panel())
        self._stack.addWidget(self._build_lab_panel())
        layout.addWidget(self._stack)

        # Amendments for this bed (US-12.10c) — hidden when bed_area_m2 == 0.
        self._amendments_box = self._build_amendments_panel()
        if self._bed_area_m2 > 0.0:
            layout.addWidget(self._amendments_box)
        else:
            self._amendments_box.setVisible(False)

        # Wire any field that affects the recommendation list.
        bind_signal(
            self._ph_spin.valueChanged,
            self._refresh_amendments,
            view_only="Recomputes the amendment preview in the dialog.",
        )
        for combo in (
            self._n_combo, self._p_combo, self._k_combo,
            self._ca_combo, self._mg_combo, self._s_combo,
        ):
            bind_signal(
                combo.currentIndexChanged,
                self._refresh_amendments,
                view_only="Recomputes the amendment preview in the dialog.",
            )
        # US-12.11: structural picks update when texture changes.
        bind_signal(
            self._soil_texture_combo.currentIndexChanged,
            self._refresh_amendments,
            view_only="Recomputes the amendment preview in the dialog.",
        )

        # Notes
        notes_label = QLabel(self.tr("Notes"))
        layout.addWidget(notes_label)
        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setFixedHeight(80)
        layout.addWidget(self._notes_edit)

        return page

    def _build_history_tab(self, history: SoilTestHistory | None) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)

        layout.addWidget(QLabel(self.tr("Past tests")))

        # Container that we rebuild on edit/delete (issue #171).
        self._history_records_container = QWidget()
        self._history_records_layout = QVBoxLayout(self._history_records_container)
        self._history_records_layout.setContentsMargins(0, 0, 0, 0)
        self._history_records_layout.setSpacing(2)
        layout.addWidget(self._history_records_container)

        layout.addWidget(QLabel(self.tr("Trends")))
        # Single QGridLayout so every label cell shares one column width and
        # every sparkline cell shares the other (F11). Per-row QFormLayout
        # auto-sizes its label column to that one row's label only, which is
        # why "pH" rows had a much narrower margin than "Stickstoff (N)" rows.
        sparkline_grid = QGridLayout()
        sparkline_grid.setColumnStretch(1, 1)  # let the chart column expand
        self._sparklines: dict[str, SoilSparklineWidget] = {}
        for grid_row, (param, label) in enumerate((
            ("ph", self.tr("pH")),
            ("n", self.tr("Nitrogen (N)")),
            ("p", self.tr("Phosphorus (P)")),
            ("k", self.tr("Potassium (K)")),
        )):
            label_widget = QLabel(label)
            sparkline_grid.addWidget(label_widget, grid_row, 0)
            widget = SoilSparklineWidget(param)
            if param != "ph":  # the axis shows the stored number; the tooltip names it
                widget.setToolTip(self._scale_legend(param))
            self._sparklines[param] = widget
            sparkline_grid.addWidget(widget, grid_row, 1)
        layout.addLayout(sparkline_grid)

        layout.addStretch(1)
        scroll.setWidget(page)

        self._refresh_history_view(history)
        return scroll

    def _refresh_history_view(self, history: SoilTestHistory | None) -> None:
        """Rebuild the past-tests rows + sparklines from ``history`` (issue #171)."""
        # Clear existing rows
        while self._history_records_layout.count():
            item = self._history_records_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

        bed_records = list(history.records) if history is not None else []
        # F6 / F2.10b: the default test only applies until the bed has its own
        # record. Once the bed is tested, the default is irrelevant — and if
        # all bed records are later deleted, the default reappears here.
        # Sparklines always plot bed records only (locked design). Default
        # rows are NOT editable from this dialog (they belong to "global").
        default_records = (
            list(self._existing_default_history.records)
            if (self._existing_default_history is not None and not bed_records)
            else []
        )
        merged: list[tuple[SoilTestRecord, bool]] = [
            (r, False) for r in bed_records
        ] + [(r, True) for r in default_records]
        merged.sort(key=lambda pair: pair[0].date, reverse=True)

        if not merged:
            self._history_records_layout.addWidget(
                QLabel(self.tr("No past tests yet"))
            )
        else:
            for rec, is_default in merged:
                self._history_records_layout.addWidget(
                    self._build_history_row(rec, is_default=is_default)
                )

        # Sparklines re-feed (bed records only).
        for widget in self._sparklines.values():
            widget.set_data(bed_records)

        # Cache the latest history reference so edit/delete handlers can replay
        # off the current state instead of the original constructor arg.
        self._existing_history = history

    def _build_history_row(
        self, rec: SoilTestRecord, *, is_default: bool = False
    ) -> QWidget:
        """One row in the past-tests list: text + Edit + Delete buttons.

        ``is_default=True`` means the record is from the global default test
        (F6) — the row gets a "(default)" suffix and no Edit/Delete buttons,
        because those operations would target the wrong history.
        """
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)

        text = self._format_history_row(rec)
        if is_default:
            text = text + self.tr(" (default)")
        label = QLabel(text)
        label.setSizePolicy(
            label.sizePolicy().horizontalPolicy(),
            label.sizePolicy().verticalPolicy(),
        )
        h.addWidget(label, 1)

        # Edit/Delete only available for bed-owned rows AND when wired with
        # both managers. Default rows are read-only here.
        if (
            not is_default
            and self._project_manager is not None
            and self._operation_context is not None
        ):
            edit_btn = QPushButton(self.tr("Edit"))
            edit_btn.setFixedWidth(60)
            if rec.mode == "lab":
                # The editor's Save runs edit_lab_soil_test for a lab record.
                bind_signal(
                    edit_btn.clicked,
                    lambda _, r=rec: self._on_edit_record(r),
                    op="edit_lab_soil_test",
                )
            else:
                bind_signal(
                    edit_btn.clicked,
                    lambda _, r=rec: self._on_edit_record(r),
                    op="edit_soil_test",
                )
            h.addWidget(edit_btn)

            del_btn = QPushButton(self.tr("Delete"))
            del_btn.setFixedWidth(60)
            bind_signal(
                del_btn.clicked, lambda _, r=rec: self._on_delete_record(r), op="delete_soil_test"
            )
            h.addWidget(del_btn)

        return row

    def _on_edit_record(self, rec: SoilTestRecord) -> None:
        """Open a sub-dialog in edit mode for ``rec`` (issue #171).

        The editor's Save runs ``_save_edited_record`` BEFORE the dialog accepts, so
        a refused save shows its translated text and keeps the editor open. Every
        Lab-mode answer runs ``edit_lab_soil_test`` - a kit record switched to Lab
        included - so the dialog and the Agent API share one validation and write.
        The date is passed only when the user changed it: an older stored date
        outside the plan's supported range therefore survives an unrelated edit.
        """
        sub = SoilTestDialog(
            parent=self,
            target_id=self._target_id,
            target_name="",
            existing_latest=rec,
            existing_history=None,
            bed_area_m2=self._bed_area_m2,
            edit_mode=True,
            save_handler=lambda new_record: self._save_edited_record(rec, new_record),
            refusal_messages=self._refusal_messages,
        )
        sub.exec()
        self._reload_history_after_change()

    def _save_edited_record(
        self, rec: SoilTestRecord, new_record: SoilTestRecord
    ) -> None:
        """Write one History edit; a refusal propagates to the editor's Save dialog."""
        from open_garden_planner.ui.operations import records
        from open_garden_planner.ui.operations.garden import (
            convert_lab_soil_test_to_kit,
            edit_lab_soil_test,
        )

        operation_context = self._operation_context
        if operation_context is None:  # the History buttons are only built with it
            return
        live = records.find_record(
            operation_context.soil_service.get_history(self._target_id).records, rec.id
        )
        if live is None or live.to_dict() != rec.to_dict():
            raise OperationRefused(
                "stale_record",
                "This soil test changed while the editor was open. Close it and open the test again.",
            )
        if new_record.mode == "lab":
            ppm: dict[str, float] = {
                key: getattr(new_record, key)
                for key in LAB_PPM_KEYS
                if getattr(new_record, key) is not None
            }
            level_fields = (
                "n_level", "p_level", "k_level", "ca_level", "mg_level", "s_level",
            )
            kit_levels: dict[str, int | None] = {
                name: getattr(new_record, name) for name in level_fields
            }
            edit_lab_soil_test(
                operation_context,
                record_id=rec.id,
                bed_id=None if self._target_id == "global" else self._target_id,
                ppm=ppm,
                ph=new_record.ph,
                soil_texture=new_record.soil_texture,
                date=new_record.date if new_record.date != rec.date else None,
                notes=new_record.notes,
                kit_levels=kit_levels,
            )
        elif rec.mode == "lab":
            # The ONE conversion the agent's convert_lab_soil_test_to_kit tool runs too:
            # it reuses the kit reading checks, so a conversion with no reading is
            # refused here as it is there.
            try:
                convert_lab_soil_test_to_kit(
                    operation_context,
                    record_id=rec.id,
                    bed_id=None if self._target_id == "global" else self._target_id,
                    ph=new_record.ph,
                    n_level=new_record.n_level,
                    p_level=new_record.p_level,
                    k_level=new_record.k_level,
                    ca_level=new_record.ca_level,
                    mg_level=new_record.mg_level,
                    s_level=new_record.s_level,
                    soil_texture=new_record.soil_texture,
                    test_date=new_record.date if new_record.date != rec.date else None,
                    notes=new_record.notes,
                )
            except OperationRefused:
                raise
            except ValueError as invalid:  # a date outside the plan's range
                raise OperationRefused("date_out_of_range", str(invalid)) from invalid
        else:
            records.edit_soil_record(operation_context, self._target_id, new_record)

    def _on_delete_record(self, rec: SoilTestRecord) -> None:
        """Delete ``rec`` after a confirmation prompt (issue #171)."""
        prompt = self.tr("Delete the soil test from {date}?").format(
            date=rec.date or "?"
        )
        reply = QMessageBox.question(
            self,
            self.tr("Delete soil test"),
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        from open_garden_planner.ui.operations.garden import delete_soil_test

        bed_id = None if self._target_id == "global" else self._target_id
        with contextlib.suppress(ValueError):  # gone or its bed is: the reload shows the truth
            delete_soil_test(self._operation_context, record_id=rec.id, bed_id=bed_id)
        self._reload_history_after_change()

    def _reload_history_after_change(self) -> None:
        """Reload history from the project manager after edit/delete (issue #171).

        The canvas overlays (mismatch borders, badges), the planting calendar and the
        Tasks tab are refreshed by the record helper that ran the edit or delete (#820), so
        they follow even when the user then cancels the outer dialog.
        """
        if self._project_manager is None:
            return
        from open_garden_planner.models.soil_test import SoilTestHistory

        raw = self._project_manager.soil_tests.get(self._target_id)
        history = SoilTestHistory.from_dict(raw) if raw else SoilTestHistory(
            target_id=self._target_id
        )
        self._refresh_history_view(history)

    def _format_history_row(self, rec: SoilTestRecord) -> str:
        ph = format_decimal(rec.ph, 1) if rec.ph is not None else self.tr("(no pH)")
        n = self._level_text("n", rec.n_level, compact=True)
        p = self._level_text("p", rec.p_level, compact=True)
        k = self._level_text("k", rec.k_level, compact=True)
        text = self.tr("{date} — pH {ph}, N{n} P{p} K{k}").format(
            date=rec.date or "?", ph=ph, n=n, p=p, k=k
        )
        # The badge follows the STORED mode, never the presence of ppm (#1190).
        if rec.mode == "lab":
            return text + self.tr(" [Lab]")
        return text + self.tr(" [Kit]")

    def _level_text(self, nutrient: str, level: int | None, *, compact: bool = False) -> str:
        """``"1 – Deficient"`` for a stored level (``"1 (Deficient)"`` when ``compact``).

        The number is the stored ordinal the amendment engine reads, so ``N1`` is
        explainable (#1191). An unset level, or one outside the nutrient's scale (a
        hand-edited file), shows as the dash / the bare number.
        """
        if level is None:
            return "—"
        if isinstance(level, float) and level.is_integer():
            level = int(level)  # a saved ``1.0`` is level 1, not a tuple index
        if isinstance(level, bool) or not isinstance(level, int):
            return str(level)
        labels = KIT_LEVEL_LABELS_KEY[nutrient]
        low, high = KIT_LEVEL_SCALES[nutrient]
        if not low <= level <= high:
            return str(level)
        label = self.tr(labels[level])
        return f"{level} ({label})" if compact else f"{level} – {label}"

    def _scale_legend(self, nutrient: str) -> str:
        """The whole scale of one nutrient, for a trend tooltip."""
        low, high = KIT_LEVEL_SCALES[nutrient]
        return " · ".join(self._level_text(nutrient, v) for v in range(low, high + 1))

    def _build_kit_panel(self) -> QWidget:
        """Build the Kit-mode panel: categorical comboboxes for N/P/K and Ca/Mg/S."""
        panel = QGroupBox(self.tr("Kit (categorical)"))
        form = QFormLayout(panel)

        # N, P and K share one 0-4 scale; every combo reads KIT_LEVEL_SCALES (#1191).
        self._n_combo = self._make_level_combo("n")
        self._p_combo = self._make_level_combo("p")
        self._k_combo = self._make_level_combo("k")
        form.addRow(self.tr("Nitrogen (N)"), self._n_combo)
        form.addRow(self.tr("Phosphorus (P)"), self._p_combo)
        form.addRow(self.tr("Potassium (K)"), self._k_combo)

        # Secondary nutrients (Ca/Mg/S): 0–2 Low/Medium/High
        self._ca_combo = self._make_level_combo("ca")
        self._mg_combo = self._make_level_combo("mg")
        self._s_combo = self._make_level_combo("s")
        form.addRow(self.tr("Calcium (Ca)"), self._ca_combo)
        form.addRow(self.tr("Magnesium (Mg)"), self._mg_combo)
        form.addRow(self.tr("Sulfur (S)"), self._s_combo)

        return panel

    def _build_lab_panel(self) -> QWidget:
        """Build the Lab-mode panel: numeric ppm spinboxes for each nutrient.

        The fields come from :data:`models.soil_test.LAB_PPM_FIELDS`, the one table
        the Agent API's lab tools read too (#1169). The labels stay literal
        ``self.tr()`` calls so Qt Linguist extracts them.
        """
        panel = QGroupBox(self.tr("Lab (ppm)"))
        form = QFormLayout(panel)

        labels = {
            "n_ppm": self.tr("Nitrogen (N)"),
            "p_ppm": self.tr("Phosphorus (P)"),
            "k_ppm": self.tr("Potassium (K)"),
            "ca_ppm": self.tr("Calcium (Ca)"),
            "mg_ppm": self.tr("Magnesium (Mg)"),
            "s_ppm": self.tr("Sulfur (S)"),
        }
        self._ppm_spins: dict[str, QDoubleSpinBox] = {}
        for field in LAB_PPM_KEYS:
            spin = self._make_ppm_spin()
            self._ppm_spins[field] = spin
            form.addRow(labels[field], spin)

        return panel

    def _make_level_combo(self, nutrient: str) -> QComboBox:
        """Build a combobox whose ``userData`` is the integer level (or None).

        The entries are the nutrient's whole scale from ``KIT_LEVEL_SCALES``, each
        shown with its number (``"1 – Deficient"``).
        """
        combo = QComboBox()
        combo.addItem(self.tr("—"), userData=None)
        low, high = KIT_LEVEL_SCALES[nutrient]
        for level in range(low, high + 1):
            combo.addItem(self._level_text(nutrient, level), userData=level)
        return combo

    def _build_amendments_panel(self) -> QGroupBox:
        """Build the inline 'Amendments for this bed' section (US-12.10c).

        Contains target spinboxes (pH, N, P, K) plus a list widget that
        recomputes from the form's current values whenever any field changes.
        """
        panel = QGroupBox(self.tr("Amendments for this bed"))
        layout = QVBoxLayout(panel)

        targets_form = QFormLayout()
        self._target_ph_spin = QDoubleSpinBox()
        self._target_ph_spin.setRange(4.0, 9.0)
        self._target_ph_spin.setDecimals(1)
        self._target_ph_spin.setSingleStep(0.1)
        self._target_ph_spin.setValue(6.5)
        bind_signal(
            self._target_ph_spin.valueChanged,
            self._refresh_amendments,
            view_only="Recomputes the amendment preview in the dialog.",
        )
        targets_form.addRow(self.tr("Target pH"), self._target_ph_spin)

        self._target_n_combo = self._make_target_level_combo("n")
        self._target_p_combo = self._make_target_level_combo("p")
        self._target_k_combo = self._make_target_level_combo("k")
        targets_form.addRow(self.tr("Target N"), self._target_n_combo)
        targets_form.addRow(self.tr("Target P"), self._target_p_combo)
        targets_form.addRow(self.tr("Target K"), self._target_k_combo)
        layout.addLayout(targets_form)

        self._amendments_list = QListWidget()
        self._amendments_list.setMinimumHeight(80)
        layout.addWidget(self._amendments_list)
        return panel

    def _make_target_level_combo(self, nutrient: str) -> QComboBox:
        """Build a target combo for ``nutrient``, defaulted to "Sufficient" (level 3).

        It reads the same ``KIT_LEVEL_SCALES`` entry as the nutrient's entry combo, so
        "current state" and "target" cannot disagree on the scale (#1191).
        """
        combo = QComboBox()
        low, high = KIT_LEVEL_SCALES[nutrient]
        for level in range(low, high + 1):
            combo.addItem(self._level_text(nutrient, level), userData=level)
        combo.setCurrentIndex(combo.findData(3))
        bind_signal(
            combo.currentIndexChanged,
            self._refresh_amendments,
            view_only="Recomputes the amendment preview in the dialog.",
        )
        return combo

    @staticmethod
    def _make_ppm_spin() -> QDoubleSpinBox:
        """Build a ppm spinbox. 0.0 with special-value text means 'not entered'."""
        spin = QDoubleSpinBox()
        spin.setRange(*LAB_PPM_RANGE)
        spin.setDecimals(1)
        spin.setSingleStep(1.0)
        spin.setSuffix(" ppm")
        spin.setSpecialValueText("—")
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        return spin

    # ── Behaviour ────────────────────────────────────────────────────────────

    def _on_mode_changed(self, index: int) -> None:
        self._visited_mode_indexes.add(index)
        self._stack.setCurrentIndex(index)
        self._refresh_amendments()

    def _refresh_amendments(self) -> None:
        """Recompute and re-render the inline amendments list."""
        if self._bed_area_m2 <= 0.0:
            return
        record = self._form_record()
        recs = SoilService.calculate_amendments(
            record,
            target_ph=self._target_ph_spin.value(),
            target_n=self._target_n_combo.currentData(),
            target_p=self._target_p_combo.currentData(),
            target_k=self._target_k_combo.currentData(),
            bed_area_m2=self._bed_area_m2,
        )
        self._amendments_list.clear()
        if not recs:
            self._amendments_list.addItem(
                QListWidgetItem(self.tr("No deficiencies — soil is adequate."))
            )
            return
        for rec in recs:
            self._amendments_list.addItem(
                QListWidgetItem(format_amendment_line(rec, dialog=self))
            )

    def _populate(self, record: SoilTestRecord) -> None:
        """Populate the form from ``record``.

        In add mode (``not self._edit_mode``), only the opening entry mode is taken
        from ``record.mode`` so a new sample starts blank (today's date, empty pH,
        empty levels/ppm, empty notes, no texture). Stored sample values are loaded
        only in edit mode.
        """
        if not self._edit_mode:
            if record.mode == "lab":
                self._mode_combo.setCurrentIndex(1)
            return
        self._loaded_ph_value = record.ph
        load_ppm = record.mode == "lab"
        self._loaded_ppm_values = {
            key: (getattr(record, key) if load_ppm else None) for key in LAB_PPM_KEYS
        }
        if record.date:
            try:
                yyyy, mm, dd = (int(p) for p in record.date.split("-"))
                self._date_edit.setDate(QDate(yyyy, mm, dd))
            except (ValueError, TypeError):
                pass
        if record.ph is not None:
            self._ph_spin.setValue(record.ph)
        self._set_combo_value(self._n_combo, record.n_level)
        self._set_combo_value(self._p_combo, record.p_level)
        self._set_combo_value(self._k_combo, record.k_level)
        self._set_combo_value(self._ca_combo, record.ca_level)
        self._set_combo_value(self._mg_combo, record.mg_level)
        self._set_combo_value(self._s_combo, record.s_level)
        if load_ppm:
            for field in LAB_PPM_KEYS:
                value = getattr(record, field)
                if value is not None:
                    self._ppm_spins[field].setValue(value)
        if record.notes:
            self._notes_edit.setPlainText(record.notes)
        # The dialog opens in the STORED mode of the record; ``SoilTestRecord.from_dict``
        # already gave a pre-``mode`` record its mode (#1190).
        if record.mode == "lab":
            self._mode_combo.setCurrentIndex(1)
        # US-12.11: restore soil-texture selection (None → index 0).
        for idx in range(self._soil_texture_combo.count()):
            if self._soil_texture_combo.itemData(idx) == record.soil_texture:
                self._soil_texture_combo.setCurrentIndex(idx)
                break

    @staticmethod
    def _set_combo_value(combo: QComboBox, level: int | None) -> None:
        """Select the combo entry whose userData matches ``level``."""
        for idx in range(combo.count()):
            if combo.itemData(idx) == level:
                combo.setCurrentIndex(idx)
                return

    # ── Public API ───────────────────────────────────────────────────────────

    def result_record(self) -> SoilTestRecord:
        """Return a ``SoilTestRecord`` populated from the dialog fields.

        In edit mode the existing record id is preserved so EditSoilTestCommand
        can update the record in place rather than appending a new one. A new Lab
        record or a kit record converted to Lab carries no Kit-page levels; an edit
        of an existing Lab record keeps the visible Kit combos so paired levels can
        be edited.
        """
        return self._form_record()

    def _form_record(self) -> SoilTestRecord:
        """Build the ``SoilTestRecord`` Save stores (also used for the amendment preview).

        In Kit mode every ``*_ppm`` field is cleared. In Lab mode, kit levels are
        all ``None`` for a new record or a kit-to-Lab conversion; only an edit of an
        existing Lab record reads the visible Kit combos so paired levels can be edited.
        """
        qd = self._date_edit.date()
        date_iso = f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}"
        ph = self._ph_spin.value()
        # 0.0 is the "not entered" sentinel (special-value text active) for a NEW
        # value; an untouched field keeps what was loaded, so a stored measured 0.0
        # (or an out-of-display-precision reading) is not rewritten by an edit.
        if ph == self._loaded_ph_widget:
            ph_value = self._loaded_ph_value
        else:
            ph_value = ph if ph > 0.0 else None
        mode = "lab" if self._mode_combo.currentIndex() == 1 else "kit"
        ppm_values: dict[str, float | None] = {}
        for field in LAB_PPM_KEYS:
            spin = self._ppm_spins[field]
            if mode == "kit":
                # A kit record stores no ppm: the hidden Lab page's values must not
                # leak into it (#1190).
                ppm_values[field] = None
            elif spin.value() == self._loaded_ppm_widgets[field]:
                ppm_values[field] = self._loaded_ppm_values[field]
            else:
                ppm_values[field] = self._ppm_value(spin)
        level_fields = (
            "n_level", "p_level", "k_level", "ca_level", "mg_level", "s_level",
        )
        combos: dict[str, int | None] = {
            "n_level": self._n_combo.currentData(),
            "p_level": self._p_combo.currentData(),
            "k_level": self._k_combo.currentData(),
            "ca_level": self._ca_combo.currentData(),
            "mg_level": self._mg_combo.currentData(),
            "s_level": self._s_combo.currentData(),
        }
        if mode == "lab" and not (self._edit_mode and self._edit_original_mode == "lab"):
            levels: dict[str, int | None] = dict.fromkeys(level_fields)
        else:
            levels = combos
        kwargs: dict[str, Any] = {
            "date": date_iso,
            "ph": ph_value,
            **levels,
            **ppm_values,
            "notes": self._notes_edit.toPlainText().strip(),
            "mode": mode,
            "soil_texture": self._soil_texture_combo.currentData(),
        }
        if self._edit_record_id is not None:
            kwargs["id"] = self._edit_record_id
        return SoilTestRecord(**kwargs)

    @staticmethod
    def _ppm_value(spin: QDoubleSpinBox) -> float | None:
        """Return the ppm value, or None when the field is at the 'not entered' sentinel."""
        v = spin.value()
        return v if v > 0.0 else None

    # ── Test helpers ─────────────────────────────────────────────────────────

    def set_values(
        self,
        *,
        date: str | None = None,
        ph: float | None = None,
        n_level: int | None = None,
        p_level: int | None = None,
        k_level: int | None = None,
        ca_level: int | None = None,
        mg_level: int | None = None,
        s_level: int | None = None,
        ppm: dict[str, float] | None = None,
        mode: str | None = None,
        soil_texture: str | None = None,
        notes: str | None = None,
    ) -> None:
        """Programmatic field-setter for tests."""
        if date is not None:
            try:
                yyyy, mm, dd = (int(p) for p in date.split("-"))
                self._date_edit.setDate(QDate(yyyy, mm, dd))
            except (ValueError, TypeError):
                pass
        if ph is not None:
            self._ph_spin.setValue(ph)
        if n_level is not None:
            self._set_combo_value(self._n_combo, n_level)
        if p_level is not None:
            self._set_combo_value(self._p_combo, p_level)
        if k_level is not None:
            self._set_combo_value(self._k_combo, k_level)
        if ca_level is not None:
            self._set_combo_value(self._ca_combo, ca_level)
        if mg_level is not None:
            self._set_combo_value(self._mg_combo, mg_level)
        if s_level is not None:
            self._set_combo_value(self._s_combo, s_level)
        for field, value in (ppm or {}).items():
            self._ppm_spins[field].setValue(value)
        if mode is not None:
            self._mode_combo.setCurrentIndex(1 if mode == "lab" else 0)
        if soil_texture is not None:
            for idx in range(self._soil_texture_combo.count()):
                if self._soil_texture_combo.itemData(idx) == soil_texture:
                    self._soil_texture_combo.setCurrentIndex(idx)
                    break
        if notes is not None:
            self._notes_edit.setPlainText(notes)


def _amendment_display_lang() -> str:
    """Return the active app language code, defaulting to "en" (US-12.10/F4).

    Delegates to the one shared resolver so the dialog and the task generator
    cannot disagree about the current UI language.
    """
    from open_garden_planner.app.settings import active_language

    return active_language()


def format_amendment_line(
    rec: AmendmentRecommendation, dialog: QWidget | None = None
) -> str:
    """Render one ``AmendmentRecommendation`` as a localisable display string.

    ``dialog`` is used purely for ``self.tr`` lookup so the format strings get
    extracted with the dialog's translation context. Falls back to the
    English defaults from ``rec.rationale_en`` if no dialog is supplied.
    """
    name = rec.amendment.display_name(_amendment_display_lang())
    qty = _format_quantity(rec.quantity_g)
    if dialog is None:
        return f"{name}: {qty} — {rec.rationale_en}"
    if rec.target_kind == "ph":
        if rec.target_value > rec.current_value:
            rationale = dialog.tr("Raises pH {cur:.1f} → {tgt:.1f}").format(
                cur=LocalizedNumber(rec.current_value), tgt=LocalizedNumber(rec.target_value)
            )
        else:
            rationale = dialog.tr("Lowers pH {cur:.1f} → {tgt:.1f}").format(
                cur=LocalizedNumber(rec.current_value), tgt=LocalizedNumber(rec.target_value)
            )
    else:
        nutrient = rec.target_kind.upper()
        cur_label = _level_label(int(rec.current_value), rec.target_kind, dialog)
        tgt_label = _level_label(int(rec.target_value), rec.target_kind, dialog)
        rationale = dialog.tr(
            "Raises {nutrient} level {cur} → {tgt}"
        ).format(nutrient=nutrient, cur=cur_label, tgt=tgt_label)
    return f"{name}: {qty} — {rationale}"


def _level_label(level: int, kind: str, dialog: QWidget) -> str:
    """Return the localised Rapitest label for ``level`` matching the kit (F2.9).

    NPK shares the 5-step scale ("Depleted" → "Surplus"); Ca/Mg/S use the
    3-step ("Low" / "Medium" / "High") scale.
    """
    labels = (
        _SECONDARY_LABELS_KEY if kind in ("ca", "mg", "s") else _NPK_LABELS_KEY
    )
    if 0 <= level < len(labels):
        return dialog.tr(labels[level])
    return str(level)


def _format_quantity(grams: float) -> str:
    """Format a gram quantity. ≥1000 g shown in kg; else g."""
    if grams >= 1000.0:
        return f"{format_decimal(grams / 1000.0, 2)} kg"
    return f"{grams:.0f} g"


__all__: list[str] = ["SoilTestDialog", "format_amendment_line"]
