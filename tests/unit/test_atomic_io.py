"""Tests for bounded single-attempt atomic file I/O (issue #1148).

Pins that plan saves, plant-list saves and MP4 tour delivery never use
``tempfile.mkstemp`` (which loops up to ``os.TMP_MAX`` on Windows ACL-protected
folders) and fail after exactly one ``open(..., "xb")`` attempt.
"""

from __future__ import annotations

import builtins
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from open_garden_planner.core.plan_io import write_plan
from open_garden_planner.models.atomic_io import (
    atomic_write_bytes,
    atomic_write_text,
    create_bounded_temp_file,
    probe_directory_writable,
)
from open_garden_planner.models.plant_lists import PlantListStore
from open_garden_planner.ui.view3d.video_writer import Mp4Writer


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
    real_open = builtins.open

    def _deny_xb(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        nonlocal attempts
        if "x" in mode:
            attempts += 1
            raise PermissionError(13, "Access is denied", str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", _deny_xb)

    with pytest.raises(PermissionError):
        write_plan(tmp_path / "garden.ogp", _minimal_plan())

    assert attempts == 1


def test_plant_lists_save_never_calls_tempfile_and_fails_on_first_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    store = PlantListStore(storage_path=tmp_path / "plant_lists.json")

    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("tempfile must not be used")

    monkeypatch.setattr(tempfile, "mkstemp", _forbid)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid)

    attempts = 0
    real_open = builtins.open

    def _deny_xb(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        nonlocal attempts
        if "x" in mode:
            attempts += 1
            raise PermissionError(13, "Access is denied", str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", _deny_xb)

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
    real_open = builtins.open

    def _deny_xb(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        nonlocal attempts
        if "x" in mode:
            attempts += 1
            raise PermissionError(13, "Access is denied", str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", _deny_xb)

    fake_stream = object()
    with (
        patch("open_garden_planner.ui.view3d.video_writer.read_stream", return_value=fake_stream),
        patch("open_garden_planner.ui.view3d.video_writer.os.replace", side_effect=PermissionError("denied")),
    ):
        ok, message = writer._deliver()

    assert not ok
    assert message
    assert attempts == 1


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
