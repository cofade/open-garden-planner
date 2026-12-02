"""Garden journal note dialog (US-12.9).

Opens for a single :class:`JournalNote` — both when placing a new pin via
:class:`JournalPinTool` and when double-clicking an existing pin. On
accept, ``result_note()`` returns the populated note ready to be wrapped
in either :class:`AddJournalNoteCommand` or
:class:`EditJournalNoteCommand`.
"""
from __future__ import annotations

import uuid
from datetime import date as _date
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QDate, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QPixmap
from PyQt6.QtWidgets import (
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.app.paths import default_dialog_dir
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.models.journal_note import JournalNote
from open_garden_planner.ui.date_fields import as_date_field
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import theme_color


class JournalNoteDialog(QDialog):
    """Modal dialog for adding or editing a single garden-journal note."""

    def __init__(
        self,
        parent: QWidget | None = None,
        note: JournalNote | None = None,
        project_manager: Any | None = None,
        edit_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self._project_manager = project_manager
        self._edit_mode = edit_mode
        self._note_id: str = note.id if note is not None else str(uuid.uuid4())
        self._scene_x: float = note.scene_x if note is not None else 0.0
        self._scene_y: float = note.scene_y if note is not None else 0.0
        # Preserve any tags (e.g. ["harvest"] for harvest-linked notes) so an
        # edit through this dialog never silently strips them (US-C1).
        self._tags: list[str] = list(note.tags) if note is not None else []
        self._photo_path: str | None = note.photo_path if note is not None else None
        # The files THIS dialog copied into journal_photos/ (unique names), so a note
        # that is never stored can take them back (discard_copied_photos).
        self._copied_photos: list[str] = []

        self.setWindowTitle(
            self.tr("Edit Journal Note") if edit_mode else self.tr("New Journal Note")
        )
        self.setModal(True)
        self.setMinimumWidth(420)

        self._setup_ui()
        # Always start at today; _populate overrides this only if the note
        # actually carries a date string (a freshly built JournalNote has
        # ``date=""`` and would otherwise leave the QDateEdit at its Qt
        # default of 2000-01-01).
        today = _date.today()
        self._date_edit.setDate(QDate(today.year, today.month, today.day))
        if note is not None:
            self._populate(note)

    # ── UI construction ──────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self._date_edit = as_date_field(QDateEdit())
        form.addRow(self.tr("Date"), self._date_edit)
        layout.addLayout(form)

        layout.addWidget(QLabel(self.tr("Note")))
        self._text_edit = QPlainTextEdit()
        self._text_edit.setPlaceholderText(
            self.tr("What happened here? Observations, weather, plans…")
        )
        self._text_edit.setMinimumHeight(140)
        layout.addWidget(self._text_edit)

        # Photo attachment row.
        photo_row = QHBoxLayout()
        self._photo_label = QLabel()
        self._photo_label.setFixedSize(80, 80)
        self._photo_label.setStyleSheet(f"border: 1px solid {theme_color('border')};")
        self._photo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._photo_label.setText(self.tr("(no photo)"))
        photo_row.addWidget(self._photo_label)

        btn_col = QVBoxLayout()
        self._attach_photo_btn = QPushButton(self.tr("Attach Photo…"))
        bind_signal(self._attach_photo_btn.clicked, self._on_attach_photo, op="add_journal_note")
        btn_col.addWidget(self._attach_photo_btn)

        self._remove_photo_btn = QPushButton(self.tr("Remove Photo"))
        bind_signal(
            self._remove_photo_btn.clicked,
            self._on_remove_photo,
            view_only="Clears the photo from the dialog's unsaved note.",
        )
        self._remove_photo_btn.setEnabled(False)
        btn_col.addWidget(self._remove_photo_btn)

        photo_row.addLayout(btn_col)
        photo_row.addStretch(1)
        layout.addLayout(photo_row)

        # Disable attach until the project is saved (so we have a directory to
        # copy the photo into).
        if self._project_directory() is None:
            self._attach_photo_btn.setEnabled(False)
            self._attach_photo_btn.setToolTip(
                self.tr("Save project first to attach photos")
            )

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    # ── Population / behaviour ───────────────────────────────────────────────

    def _populate(self, note: JournalNote) -> None:
        if note.date:
            try:
                yyyy, mm, dd = (int(p) for p in note.date.split("-"))
                self._date_edit.setDate(QDate(yyyy, mm, dd))
            except (ValueError, TypeError):
                pass
        self._text_edit.setPlainText(note.text)
        self._photo_path = note.photo_path
        self._update_photo_thumbnail()

    # ── Photo handling ───────────────────────────────────────────────────────

    def _project_directory(self) -> Path | None:
        """Return the project's directory if saved, else ``None``."""
        if self._project_manager is None:
            return None
        cur = getattr(self._project_manager, "current_file", None)
        if cur is None:
            return None
        try:
            return Path(cur).resolve().parent
        except Exception:
            return None

    def _on_attach_photo(self) -> None:
        project_dir = self._project_directory()
        if project_dir is None:
            return
        path_str, _filter = QFileDialog.getOpenFileName(
            self,
            self.tr("Select photo"),
            str(default_dialog_dir()),
            self.tr("Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)"),
        )
        if not path_str:
            return
        from open_garden_planner.core.tools.refusal_messages import message_for, photo_messages
        from open_garden_planner.ui.operations.records import attach_photo

        try:
            # The operation's own photo half: the same checks and the same copy (#826).
            rel = attach_photo(self._project_manager, path_str, "journal")
        except OperationRefused as refused:
            QMessageBox.warning(
                self, self.tr("Photo attach failed"), message_for(photo_messages(), refused)
            )
            return
        self._copied_photos.append(rel)
        self._photo_path = rel
        self._update_photo_thumbnail()

    def _on_remove_photo(self) -> None:
        # Mirror the pest-log dialog: drop the reference only, leave the file
        # on disk in case another note links the same image.
        self._photo_path = None
        self._update_photo_thumbnail()

    def _update_photo_thumbnail(self) -> None:
        self._photo_label.mousePressEvent = lambda _e: None
        self._photo_label.setCursor(Qt.CursorShape.ArrowCursor)
        self._photo_label.setToolTip("")

        if self._photo_path is None:
            self._photo_label.setPixmap(QPixmap())
            self._photo_label.setText(self.tr("(no photo)"))
            self._remove_photo_btn.setEnabled(False)
            return
        project_dir = self._project_directory()
        if project_dir is None:
            self._photo_label.setText(self.tr("(unsaved)"))
            self._remove_photo_btn.setEnabled(True)
            return
        full = project_dir / self._photo_path
        pix = QPixmap(str(full))
        if pix.isNull():
            self._photo_label.setPixmap(QPixmap())
            self._photo_label.setText(self.tr("(missing)"))
        else:
            self._photo_label.setPixmap(
                pix.scaled(
                    80, 80,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self._photo_label.setText("")
            self._photo_label.setCursor(Qt.CursorShape.PointingHandCursor)
            self._photo_label.setToolTip(
                self.tr("Click to open in image viewer")
            )
            _jail = (project_dir / "journal_photos").resolve()

            def _open_photo(_e: Any, _path: Path = full, _jail: Path = _jail) -> None:
                if _e.button() != Qt.MouseButton.LeftButton:
                    return
                try:
                    _path.resolve().relative_to(_jail)
                except ValueError:
                    return
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(_path)))

            self._photo_label.mousePressEvent = _open_photo
        self._remove_photo_btn.setEnabled(True)

    # ── Public API ───────────────────────────────────────────────────────────

    def accept(self) -> None:
        """Close as saved; the copies this dialog made and then replaced or removed belong
        to no note, so they are deleted now. The photo the note keeps stays a copy of this
        dialog's, so a caller whose save is refused can still take it back."""
        self._discard_copies([rel for rel in self._copied_photos if rel != self._photo_path])
        super().accept()

    def reject(self) -> None:
        """Close unsaved (Cancel, Esc, the window's close): every photo this dialog copied
        belongs to no note and is deleted."""
        self.discard_copied_photos()
        super().reject()

    def discard_copied_photos(self) -> list[str]:
        """Delete the photos this dialog copied into ``journal_photos/``; return them.

        For a caller whose note was refused after the dialog closed: the copies belong to
        no note. Only this dialog's own copies are touched (each has a fresh random name),
        never a photo an existing note already links, and only inside the folder.
        """
        return self._discard_copies(list(self._copied_photos))

    def _discard_copies(self, rels: list[str]) -> list[str]:
        """Delete ``rels`` (copies this dialog made) inside ``journal_photos/``; forget
        them; return the ones deleted."""
        self._copied_photos = [rel for rel in self._copied_photos if rel not in rels]
        project_dir = self._project_directory()
        if project_dir is None:
            return []
        jail = (project_dir / "journal_photos").resolve()
        removed: list[str] = []
        for rel in rels:
            path = (project_dir / rel).resolve()
            try:
                path.relative_to(jail)
            except ValueError:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            removed.append(rel)
        return removed

    def result_note(self) -> JournalNote:
        """Return a populated ``JournalNote`` matching the dialog's state."""
        qd = self._date_edit.date()
        date_iso = f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}"
        return JournalNote(
            id=self._note_id,
            date=date_iso,
            text=self._text_edit.toPlainText().rstrip(),
            photo_path=self._photo_path,
            scene_x=self._scene_x,
            scene_y=self._scene_y,
            tags=list(self._tags),
        )

    # Test helper — populate the editor without going through user input.
    def set_values(
        self,
        *,
        date: str | None = None,
        text: str | None = None,
    ) -> None:
        if date is not None:
            try:
                yyyy, mm, dd = (int(p) for p in date.split("-"))
                self._date_edit.setDate(QDate(yyyy, mm, dd))
            except (ValueError, TypeError):
                pass
        if text is not None:
            self._text_edit.setPlainText(text)


__all__ = ["JournalNoteDialog"]
