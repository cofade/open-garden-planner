"""Tests for bounded single-attempt atomic file I/O (issue #1148).

Pins that plan saves, plant-list saves and MP4 tour delivery never use
``tempfile.mkstemp`` (which loops up to ``os.TMP_MAX`` on Windows ACL-protected
folders) and fail after exactly one ``os.open(..., O_CREAT | O_EXCL, 0o600)``
attempt.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plan_io import write_plan
from open_garden_planner.models.atomic_io import (
    atomic_write_bytes,
    atomic_write_text,
    create_bounded_temp_file,
    probe_directory_writable,
)
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.models.plant_lists import PlantListStore
from open_garden_planner.ui.view3d.video_writer import Mp4Writer, VideoError


def _minimal_plan() -> dict[str, Any]:
    return {
        "version": "1.4",
        "canvas": {"width": 1000.0, "height": 800.0},
        "layers": [],
        "objects": [],
    }


def _deny_write_acl(folder: Path) -> bool:
    """Apply a Windows deny-write ACL for the current user; return True if applied."""
    if sys.platform != "win32":
        return False
    user = os.environ.get("USERNAME", "")
    if not user:
        return False
    res = subprocess.run(
        ["icacls", str(folder), "/deny", f"{user}:(W,WD,AD)"],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def _restore_acl(folder: Path) -> None:
    if sys.platform != "win32":
        return
    user = os.environ.get("USERNAME", "")
    if not user:
        return
    subprocess.run(
        ["icacls", str(folder), "/remove:d", user],
        capture_output=True,
        text=True,
        check=False,
    )


def test_atomic_write_bytes_roundtrip_and_cleanup(tmp_path: Path) -> None:
    target = tmp_path / "sample.bin"
    atomic_write_bytes(target, b"hello", fsync=True, preserve_mode=True)
    assert target.read_bytes() == b"hello"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_write_text_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "sample.txt"
    atomic_write_text(target, "Grünfläche\n")
    assert target.read_text(encoding="utf-8") == "Grünfläche\n"


def test_write_plan_never_calls_tempfile_and_fails_on_first_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("tempfile must not be used")

    monkeypatch.setattr(tempfile, "mkstemp", _forbid)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid)

    attempts = 0
    seen_modes: list[int] = []
    real_os_open = os.open

    def _deny_excl(path: Any, flags: int, mode: int = 0o777, *args: Any, **kwargs: Any) -> int:
        nonlocal attempts
        if flags & os.O_EXCL:
            attempts += 1
            seen_modes.append(mode)
            raise PermissionError(13, "Access is denied", str(path))
        return real_os_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", _deny_excl)

    with pytest.raises(PermissionError):
        write_plan(tmp_path / "garden.ogp", _minimal_plan())

    assert attempts == 1
    assert seen_modes == [0o600]


def test_plant_lists_save_never_calls_tempfile_and_fails_on_first_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    store = PlantListStore(storage_path=tmp_path / "plant_lists.json")

    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("tempfile must not be used")

    monkeypatch.setattr(tempfile, "mkstemp", _forbid)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid)

    attempts = 0
    real_os_open = os.open

    def _deny_excl(path: Any, flags: int, mode: int = 0o777, *args: Any, **kwargs: Any) -> int:
        nonlocal attempts
        if flags & os.O_EXCL:
            attempts += 1
            raise PermissionError(13, "Access is denied", str(path))
        return real_os_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", _deny_excl)

    with pytest.raises(PermissionError):
        store.save()

    assert attempts == 1


def test_video_writer_deliver_never_calls_tempfile_and_fails_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    target = tmp_path / "tour.mp4"
    writer = Mp4Writer(target, (640, 360), fps=30)
    writer.part_path.write_bytes(b"fake-mp4")

    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("tempfile must not be used")

    monkeypatch.setattr(tempfile, "mkstemp", _forbid)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid)

    attempts = 0
    real_os_open = os.open

    def _deny_excl(path: Any, flags: int, mode: int = 0o777, *args: Any, **kwargs: Any) -> int:
        nonlocal attempts
        if flags & os.O_EXCL:
            attempts += 1
            raise PermissionError(13, "Access is denied", str(path))
        return real_os_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", _deny_excl)

    fake_stream = object()
    with (
        patch("open_garden_planner.ui.view3d.video_writer.read_stream", return_value=fake_stream),
        patch("open_garden_planner.ui.view3d.video_writer.os.replace", side_effect=PermissionError("denied")),
    ):
        ok, message = writer._deliver()

    assert not ok
    assert message
    assert attempts == 1


def test_video_writer_start_refuses_unwritable_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    writer = Mp4Writer(tmp_path / "tour.mp4", (640, 360), fps=30)
    probe_called = False

    def _deny_probe(path: Path, **_kw: Any) -> None:
        nonlocal probe_called
        probe_called = True
        raise PermissionError(13, "Access is denied", str(path))

    # Stub encoder discovery so this test always reaches probe_directory_writable
    # even on headless runners without an MP4 encoder.
    monkeypatch.setattr("open_garden_planner.ui.view3d.video_writer.best_codec", lambda: "H264")
    monkeypatch.setattr("open_garden_planner.ui.view3d.video_writer._multimedia", MagicMock())
    monkeypatch.setattr(
        "open_garden_planner.ui.view3d.video_writer.probe_directory_writable",
        _deny_probe,
    )
    with pytest.raises(VideoError) as exc_info:
        writer.start()
    assert probe_called is True
    assert "Access is denied" in str(exc_info.value)


def test_combined_entry_edit_rolls_back_atomically_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    from open_garden_planner.ui.operations import libraries as lib_ops

    storage = tmp_path / "plant_lists.json"
    store = PlantListStore(storage_path=storage)
    list_a = store.create_list("Herbs")
    list_b = store.create_list("Perennials")
    species = PlantSpeciesData(scientific_name="Ocimum basilicum", common_name="Basil")
    entry = store.add_entry(list_a.id, species, note="initial")
    assert entry is not None
    file_before = storage.read_text(encoding="utf-8")

    changed_calls = 0
    store.changed.connect(lambda: globals().__setitem__("_unused_flag", True))

    def _on_changed() -> None:
        nonlocal changed_calls
        changed_calls += 1

    store.changed.connect(_on_changed)

    monkeypatch.setattr(
        store, "save", lambda: (_ for _ in ()).throw(PermissionError(13, "Access is denied"))
    )
    ctx = MagicMock()
    ctx.plant_list_store = store
    updated_species = PlantSpeciesData(
        scientific_name="Ocimum basilicum", common_name="Sweet Basil"
    )
    with pytest.raises(OperationRefused) as exc_info:
        lib_ops.update_plant_list_entry(
            ctx,
            list_id=list_a.id,
            entry_id=entry.id,
            note="changed",
            move_to_list_id=list_b.id,
            refresh_species=updated_species.to_dict(),
        )
    assert exc_info.value.code == "write_failed"
    assert changed_calls == 0
    assert storage.read_text(encoding="utf-8") == file_before
    # Both lists and the entry's note/species are unchanged in memory
    assert len(store.get_list(list_a.id).entries) == 1  # type: ignore[union-attr]
    assert store.get_list(list_a.id).entries[0].note == "initial"  # type: ignore[union-attr]
    assert store.get_list(list_a.id).entries[0].species.common_name == "Basil"  # type: ignore[union-attr]
    assert len(store.get_list(list_b.id).entries) == 0  # type: ignore[union-attr]


def test_import_plant_list_maps_oserror_to_write_failed_and_gui_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from open_garden_planner.ui import library_actions
    from open_garden_planner.ui.operations import libraries as lib_ops

    store = PlantListStore(storage_path=tmp_path / "plant_lists.json")
    src_list = store.create_list("ExportMe")
    exported_json = store.export_list_to_json(src_list.id)

    monkeypatch.setattr(
        store, "save", lambda: (_ for _ in ()).throw(PermissionError(13, "Access is denied"))
    )
    ctx = MagicMock()
    ctx.plant_list_store = store

    with pytest.raises(OperationRefused) as exc_imp:
        lib_ops.import_plant_list(ctx, json_text=exported_json)
    assert exc_imp.value.code == "write_failed"

    warnings: list[tuple[Any, ...]] = []
    errors: list[tuple[Any, ...]] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **_kw: warnings.append(a))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **_kw: errors.append(a))
    species = PlantSpeciesData(scientific_name="Lavandula", common_name="Lavender")
    library_actions.toggle_favorite(store, species)
    # #767: the library surfaces use the plan-style save error and keep the OS cause.
    assert warnings == []
    assert len(errors) == 1
    assert "Failed to save file" in errors[0][2]
    assert "Access is denied" in errors[0][2]


def test_plant_list_store_rolls_back_in_memory_state_on_save_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    store = PlantListStore(storage_path=tmp_path / "plant_lists.json")
    created = store.create_list("Herbs", "Kitchen herbs")
    species = PlantSpeciesData(scientific_name="Ocimum basilicum", common_name="Basil")
    entry = store.add_entry(created.id, species, note="initial")
    assert entry is not None

    def _fail_save() -> None:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(store, "save", _fail_save)

    with pytest.raises(PermissionError):
        store.create_list("Blocked")
    assert [pl.name for pl in store.all_lists() if pl.id != store.FAVORITES_ID] == ["Herbs"]

    with pytest.raises(PermissionError):
        store.rename_list(created.id, "Renamed")
    assert store.get_list(created.id).name == "Herbs"  # type: ignore[union-attr]

    with pytest.raises(PermissionError):
        store.update_entry_note(created.id, entry.id, "changed")
    assert store.get_list(created.id).entries[0].note == "initial"  # type: ignore[union-attr]

    with pytest.raises(PermissionError):
        store.remove_entry(created.id, entry.id)
    assert len(store.get_list(created.id).entries) == 1  # type: ignore[union-attr]

    with pytest.raises(PermissionError):
        store.delete_list(created.id)
    assert store.get_list(created.id) is not None


def test_operations_map_oserror_to_write_failed_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    from open_garden_planner.ui.operations import files as file_ops
    from open_garden_planner.ui.operations import libraries as lib_ops

    store = PlantListStore(storage_path=tmp_path / "plant_lists.json")
    created = store.create_list("Veggies")
    monkeypatch.setattr(
        store, "save", lambda: (_ for _ in ()).throw(PermissionError(13, "Access is denied"))
    )
    ctx = MagicMock()
    ctx.plant_list_store = store

    with pytest.raises(OperationRefused) as exc_create:
        lib_ops.create_plant_list(ctx, name="Blocked")
    assert exc_create.value.code == "write_failed"

    with pytest.raises(OperationRefused) as exc_rename:
        lib_ops.rename_plant_list(ctx, list_id=created.id, name="Other")
    assert exc_rename.value.code == "write_failed"

    with pytest.raises(OperationRefused) as exc_delete:
        lib_ops.delete_plant_list(ctx, list_id=created.id)
    assert exc_delete.value.code == "write_failed"

    # save_plan maps OSError from project_manager.save to write_failed
    ctx.project_manager.current_file = tmp_path / "garden.ogp"
    ctx.project_manager.save.side_effect = PermissionError(13, "Access is denied")
    with pytest.raises(OperationRefused) as exc_save:
        file_ops.save_plan(ctx, file_path=None)
    assert exc_save.value.code == "write_failed"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ACL test")
def test_real_windows_acl_protected_folder_refuses_immediately(
    tmp_path: Path, qtbot: Any
) -> None:
    locked = tmp_path / "acl_locked"
    locked.mkdir()
    if not _deny_write_acl(locked):
        pytest.skip("icacls /deny unavailable in this environment")
    try:
        with pytest.raises(PermissionError):
            write_plan(locked / "garden.ogp", _minimal_plan())
        with pytest.raises(PermissionError):
            probe_directory_writable(locked)
        with pytest.raises(PermissionError):
            create_bounded_temp_file(locked, prefix="tour.", suffix=".tmp.mp4")
        store = PlantListStore(storage_path=locked / "plant_lists.json")
        with pytest.raises(PermissionError):
            store.save()
    finally:
        _restore_acl(locked)


def test_write_plan_valid_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "garden.ogp"
    plan = _minimal_plan()
    write_plan(target, plan)
    loaded = json.loads(target.read_text(encoding="utf-8"))
    assert loaded == plan


def test_write_plan_long_basename_uses_short_temp_name(tmp_path: Path) -> None:
    """#1148: long Save As filenames must not overflow a 255-char path component."""
    seen_names: list[str] = []
    real_os_open = os.open

    def _record_excl(path: Any, flags: int, mode: int = 0o777, *args: Any, **kwargs: Any) -> int:
        if flags & os.O_EXCL:
            seen_names.append(Path(path).name)
        return real_os_open(path, flags, mode, *args, **kwargs)

    # Keep total path comfortably under Windows MAX_PATH while basename is long
    long_name = "g" * 140 + ".ogp"
    target = tmp_path / long_name
    with patch.object(os, "open", side_effect=_record_excl):
        write_plan(target, _minimal_plan())
    assert target.exists()
    assert len(seen_names) == 1
    assert len(seen_names[0]) <= 45


def test_video_writer_deliver_long_stem_uses_short_temp_name(
    tmp_path: Path, qtbot: Any
) -> None:
    """#1148: long tour filenames must use a short fixed temp prefix during tagging."""
    long_target = tmp_path / ("t" * 120 + ".mp4")
    writer = Mp4Writer(long_target, (640, 360), fps=30)
    writer.part_path.write_bytes(b"fake-mp4")

    seen_names: list[str] = []
    real_os_open = os.open

    def _record_excl(path: Any, flags: int, mode: int = 0o777, *args: Any, **kwargs: Any) -> int:
        if flags & os.O_EXCL:
            seen_names.append(Path(path).name)
        return real_os_open(path, flags, mode, *args, **kwargs)

    fake_stream = MagicMock()
    with (
        patch.object(os, "open", side_effect=_record_excl),
        patch("open_garden_planner.ui.view3d.video_writer.read_stream", return_value=fake_stream),
        patch(
            "open_garden_planner.ui.view3d.video_writer.tag_colour",
            side_effect=lambda _src, dst: (dst.write_bytes(b"tagged"), fake_stream)[1],
        ),
    ):
        ok, message = writer._deliver()

    assert ok, message
    assert long_target.read_bytes() == b"tagged"
    assert len(seen_names) == 1
    assert len(seen_names[0]) <= 50


def test_plan_error_message_distinguishes_save_from_open(qtbot: Any) -> None:
    """#1148: writability guidance appears on save errors only, never on open errors."""
    from open_garden_planner.app.application import GardenPlannerApp

    app = GardenPlannerApp()
    qtbot.addWidget(app)
    err = PermissionError(13, "Access is denied")

    save_msg = app._plan_error_message(err, for_save=True)
    open_msg = app._plan_error_message(err, for_save=False)

    assert "writable" in save_msg.lower()
    assert "Access is denied" in save_msg
    assert "writable" not in open_msg.lower()
    assert "Access is denied" in open_msg
