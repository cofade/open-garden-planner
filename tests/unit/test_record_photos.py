"""The one photo copy of the record dialogs and the agent tools (#820)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.record_photos import (
    PHOTO_EXTENSIONS,
    PHOTO_FOLDERS,
    copy_photo_into_project,
    has_photo_extension,
    is_project_photo_path,
    project_directory,
)

DIALOGS = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner" / "ui" / "dialogs"


@pytest.mark.guard
@pytest.mark.parametrize("dialog", ["pest_log_dialog.py", "harvest_log_dialog.py", "journal_note_dialog.py"])
def test_every_dialog_offers_exactly_the_extensions_the_tools_accept(dialog: str) -> None:
    text = (DIALOGS / dialog).read_text(encoding="utf-8")
    match = re.search(r'self\.tr\("Images \(([^)]*)\)"\)', text)
    assert match, dialog
    offered = tuple(part.removeprefix("*") for part in match.group(1).split())
    assert offered == PHOTO_EXTENSIONS


@pytest.mark.guard
@pytest.mark.parametrize("dialog", ["pest_log_dialog.py", "harvest_log_dialog.py", "journal_note_dialog.py"])
def test_no_dialog_keeps_its_own_copy_of_the_copy(dialog: str) -> None:
    text = (DIALOGS / dialog).read_text(encoding="utf-8")
    assert "shutil" not in text and "copy2" not in text
    # The copy is the operations' own photo half (records.attach_photo, which calls
    # copy_photo_into_project), not a copy of the dialog's own (#826 group B).
    assert "attach_photo(" in text and "copy_photo_into_project" not in text


def test_the_copy_is_unique_relative_and_posix(tmp_path: Path) -> None:
    source = tmp_path / "leaf.png"
    source.write_bytes(b"x")
    plan = tmp_path / "plan"
    plan.mkdir()
    first = copy_photo_into_project(plan, source, "pest")
    second = copy_photo_into_project(plan, source, "pest")
    assert first != second
    assert first.startswith("pest_photos/") and first.endswith("_leaf.png") and "\\" not in first
    assert (plan / first).read_bytes() == b"x"


@pytest.mark.parametrize("kind", sorted(PHOTO_FOLDERS))
def test_each_kind_has_its_own_folder(tmp_path: Path, kind: str) -> None:
    source = tmp_path / "a.jpg"
    source.write_bytes(b"x")
    assert copy_photo_into_project(tmp_path, source, kind).startswith(PHOTO_FOLDERS[kind] + "/")


def test_an_unknown_kind_is_a_key_error(tmp_path: Path) -> None:
    source = tmp_path / "a.png"
    source.write_bytes(b"x")
    with pytest.raises(KeyError):
        copy_photo_into_project(tmp_path, source, "soil")


def test_a_missing_source_is_an_os_error(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        copy_photo_into_project(tmp_path, tmp_path / "gone.png", "pest")


@pytest.mark.parametrize(
    ("path", "ok"),
    [
        ("pest_photos/abc_leaf.png", True),
        ("harvest_photos/abc.png", False),
        ("pest_photos/sub/abc.png", False),
        ("pest_photos/../secret.png", False),
        ("/pest_photos/abc.png", False),
        ("pest_photos\\abc.png", False),
        ("pest_photos/", False),
        ("", False),
    ],
)
def test_a_stored_path_must_sit_directly_in_the_kinds_folder(path: str, ok: bool) -> None:
    assert is_project_photo_path(path, "pest") is ok


def test_project_directory_and_extension_helpers(tmp_path: Path) -> None:
    assert project_directory(None) is None
    assert project_directory(tmp_path / "plan.ogp") == tmp_path.resolve()
    assert has_photo_extension(Path("a.PNG")) and not has_photo_extension(Path("a.txt"))


def test_a_mixed_case_extension_is_accepted_by_the_tools(qtbot: Any, tmp_path: Path) -> None:
    from open_garden_planner.ui.operations.records import check_photo_file
    from tests.records_helpers import make_context, save_plan, write_image

    ctx = make_context(qtbot)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "Photo.PNG")
    assert check_photo_file(ctx, str(image)) == image


@pytest.mark.parametrize("dialog_name", ["pest", "harvest", "journal"])
def test_attach_photo_refuses_a_file_that_is_not_an_image(
    dialog_name: str, tmp_path: Path, qtbot: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#826 group B: Attach Photo runs the operations' check, so a file named .png that
    is no image is refused in the user's language and nothing is copied."""
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QFileDialog, QMessageBox

    from open_garden_planner.core.tools.refusal_messages import photo_messages
    from open_garden_planner.ui.dialogs.harvest_log_dialog import HarvestLogDialog
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog
    from open_garden_planner.ui.dialogs.pest_log_dialog import PestLogDialog

    fake = tmp_path / "leaf.png"
    fake.write_bytes(b"not a picture")
    manager = SimpleNamespace(current_file=tmp_path / "plan.ogp")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(fake), ""))
    warned: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda _parent, _title, text, *_a, **_k: warned.append(text))
    if dialog_name == "journal":
        dialog = JournalNoteDialog(project_manager=manager)
    else:
        cls = PestLogDialog if dialog_name == "pest" else HarvestLogDialog
        dialog = cls(target_id="t", target_name="T", project_manager=manager)
    qtbot.addWidget(dialog)  # type: ignore[attr-defined]
    dialog._on_attach_photo()
    assert warned == [photo_messages()["not_an_image"]]
    assert dialog._photo_path is None
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []
