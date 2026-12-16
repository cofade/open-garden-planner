"""#809: a picture the graphics device could not draw whole is an ERROR, never a saved
file, and a picture the memory cannot hold is not asked for.

The default tier: the workspace on its stand-in host (``CapturingHost`` of the director's
cut tests), whose capture is told to fail the way ``Quick3DHost.capture`` fails
(``CaptureIncomplete``) and whose memory headroom is set. HOW THE FAILURE IS FORCED: by
this seam, not by a real device loss — a real one cannot be forced in-process on
Direct3D 11 (Qt has no hook for it, and a driver reset (TDR) would take down every other
process on the shared graphics card). What ``Quick3DHost.capture`` does on the real
engine when Qt reports a loss during the frame is pinned in
``test_capture_device_loss_render.py`` by emitting Qt's own ``sceneGraphInvalidated``
signal inside the frame.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage

from open_garden_planner.core.camera_path import HeldCamera, TourSpec
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.view3d.quick3d.lifecycle import CaptureIncomplete
from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot
from open_garden_planner.ui.view3d.tour_recorder import TourResult
from open_garden_planner.ui.view3d.video_writer import NullWriter
from open_garden_planner.ui.view3d.workspace import WorkspaceMode
from open_garden_planner.ui.view3d.workspace_capture import (
    BLOCKERS,
    READBACK_BYTES_PER_PIXEL,
    TARGET_MARGIN,
    TARGETS_MEASURED,
    CaptureRefused,
    capture_commit_need_bytes,
    capture_gpu_need_bytes,
    capture_need_bytes,
    fitting_photo_key,
)
from tests.integration.test_directors_cut import CapturingHost, Rig


class MemoryHost(CapturingHost):
    """The capturing host with a memory headroom to tell."""

    headroom: int | None = None
    gpu_headroom: int | None = None
    commit_headroom_value: int | None = None

    def memory_headroom(self) -> int | None:
        return self.headroom

    def gpu_memory_headroom(self) -> int | None:
        return self.gpu_headroom

    def commit_headroom(self) -> int | None:
        return self.commit_headroom_value


class MemoryRig(Rig):
    def _factory(self, prefer_software: bool) -> tuple[Any, Any]:
        from open_garden_planner.core.scene3d import RecordingSink

        self.factory_calls.append(prefer_software)
        host, sink = MemoryHost(prefer_software), RecordingSink()
        self.hosts.append(host)
        self.sinks.append(sink)
        return host, sink


@pytest.fixture()
def rig(canvas: CanvasView, qtbot: Any, tmp_path: Path) -> MemoryRig:
    return MemoryRig(canvas, qtbot, tmp_path)


def _save_dialog(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr("open_garden_planner.ui.view3d.workspace_capture.QFileDialog.getSaveFileName",
                        lambda *_a, **_k: (str(path), ""))


# ── an incomplete picture is an error ────────────────────────────────────────


def test_a_photo_across_a_lost_device_is_an_error_and_no_file(
        rig: MemoryRig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rig.open_3d()
    capture, host = rig.workspace.capture, rig.host
    warnings: list[str] = []
    monkeypatch.setattr(capture, "_warn", warnings.append)
    target = tmp_path / "garden.png"
    _save_dialog(monkeypatch, target)
    host.capture_error = CaptureIncomplete("the graphics device was lost while the picture was rendered")
    capture.save_photo()
    assert not target.exists(), "an incomplete picture is never saved"
    assert warnings and "Nothing was saved" in warnings[-1]
    with pytest.raises(CaptureIncomplete):
        capture.write_photo(target, "1080p")
    assert not target.exists()


def test_an_agents_picture_across_a_lost_device_is_refused_and_changes_nothing(rig: MemoryRig) -> None:
    rig.open_3d()
    pose, undo = rig.workspace.camera.pose, rig.commands.can_undo
    rig.host.capture_error = CaptureIncomplete("lost")
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360), PerspectiveShot((1.0, 2.0, 300.0),
                                                                        (4.0, 5.0, 6.0), 50.0))
    assert refused.value.code == "device_lost" and str(refused.value) == BLOCKERS["device_lost"]
    assert "Nothing was changed" in str(refused.value)
    assert rig.workspace.camera.pose == pose and rig.commands.can_undo == undo


def test_a_tour_frame_across_a_lost_device_fails_the_recording(rig: MemoryRig, qtbot: Any) -> None:
    rig.open_3d()
    capture = rig.workspace.capture
    rig.host.capture_error = CaptureIncomplete("lost")
    outcome: list[TourResult] = []
    recorder = capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 1.0, 24), (64, 36),
                                  NullWriter())
    recorder.finished.connect(outcome.append)
    qtbot.waitUntil(lambda: bool(outcome), timeout=20000)
    assert not outcome[0].ok and outcome[0].frames == 0
    assert "CaptureIncomplete" in outcome[0].message


# ── the memory is looked at first ────────────────────────────────────────────


def test_a_4k_photo_the_memory_cannot_hold_is_saved_smaller_and_says_so(
        rig: MemoryRig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rig.open_3d()
    capture, host = rig.workspace.capture, rig.host
    host.headroom = capture_need_bytes((2560, 1440)) + 1   # 1440p fits, 4K does not
    warnings: list[str] = []
    monkeypatch.setattr(capture, "_warn", warnings.append)
    target = tmp_path / "garden.png"
    _save_dialog(monkeypatch, target)
    capture._size_combo.setCurrentIndex(capture._size_combo.findData("4k"))
    capture.save_photo()
    assert host.pictures[-1]["size"] == (2560, 1440), "4K was never asked of Qt"
    assert QImage(str(target)).size().width() == 2560
    assert capture.photo_fallback == ("4k", "1440p")
    assert warnings and "1440" in warnings[-1]


def test_a_photo_no_size_fits_is_refused_before_qt_is_asked(
        rig: MemoryRig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rig.open_3d()
    capture, host = rig.workspace.capture, rig.host
    host.headroom = capture_need_bytes((1920, 1080)) - 1
    warnings: list[str] = []
    monkeypatch.setattr(capture, "_warn", warnings.append)
    target = tmp_path / "garden.png"
    _save_dialog(monkeypatch, target)
    asked = len(host.pictures)
    capture.save_photo()
    assert len(host.pictures) == asked and not target.exists()
    assert warnings and "graphics memory" in warnings[-1]


def test_an_agents_picture_and_a_tour_the_memory_cannot_hold_are_refused(rig: MemoryRig) -> None:
    rig.open_3d()
    capture, host = rig.workspace.capture, rig.host
    host.headroom = capture_need_bytes((640, 360)) - 1
    asked = len(host.pictures)
    with pytest.raises(CaptureRefused) as refused:
        capture.agent_picture((640, 360))
    assert refused.value.code == "memory" and len(host.pictures) == asked
    with pytest.raises(CaptureRefused) as refused:
        capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 1.0, 24), (640, 360), NullWriter())
    assert refused.value.code == "memory" and not capture.recording
    host.headroom = None   # unknown: the picture is taken
    assert capture.agent_picture((640, 360))["image_width_px"] == 640


@pytest.mark.parametrize(("asked", "headroom", "expected"), [
    ("4k", None, "4k"),
    ("4k", capture_need_bytes((3840, 2160)), "4k"),
    ("4k", capture_need_bytes((2560, 1440)), "1440p"),
    ("4k", capture_need_bytes((1920, 1080)), "1080p"),
    ("4k", capture_need_bytes((1920, 1080)) - 1, None),
    ("1080p", capture_need_bytes((2560, 1440)), "1080p"),
    ("window", capture_need_bytes((1600, 900)), "window"),
    ("window", capture_need_bytes((1600, 900)) - 1, None),
])
def test_the_fallback_is_the_largest_fixed_size_below_that_fits(
        asked: str, headroom: int | None, expected: str | None) -> None:
    assert fitting_photo_key(asked, (1280.0, 720.0), 1.25, headroom) == expected


def test_a_view_sized_photo_that_does_not_fit_is_refused_not_reframed() -> None:
    """A wide pane's picture is never swapped for a 16:9 size (ADR-072 decision 5)."""
    wide = (3840.0, 1600.0)
    assert fitting_photo_key("window", wide, 1.0, capture_need_bytes((3840, 1600)) - 1) is None
    assert fitting_photo_key("window", wide, 1.0, capture_need_bytes((3840, 1600))) == "window"


@pytest.mark.parametrize("measured", TARGETS_MEASURED)
def test_the_need_is_the_measured_targets_with_their_margin_and_the_readback(
        measured: tuple[int, int]) -> None:
    """The pre-flight is derived from the stated measurement, never a free constant: at
    both measured sizes it asks for the targets measured there with the margin, plus
    the readback (senior review of #809: one rate per pixel had under-asked 1080p)."""
    pixels, target_bytes = measured
    size = (1920, 1080) if pixels == 1920 * 1080 else (3840, 2160)
    expected = TARGET_MARGIN * target_bytes + pixels * READBACK_BYTES_PER_PIXEL
    assert capture_need_bytes(size) == pytest.approx(expected, abs=2)
    assert capture_gpu_need_bytes(size) + capture_commit_need_bytes(size) == capture_need_bytes(size)


def test_a_tight_pagefile_does_not_refuse_a_small_picture_when_the_gpu_can_hold_it(
        rig: MemoryRig) -> None:
    """#1061: the GPU and system commit budgets are separate limits.

    A tight pagefile used to make ``memory_headroom()`` small and refuse a 640 x 360
    agent picture even though its render targets fit comfortably in VRAM."""
    rig.open_3d()
    capture, host = rig.workspace.capture, rig.host
    host.headroom = 1 * 2 ** 20                       # pooled total: would refuse
    host.gpu_headroom = capture_gpu_need_bytes((640, 360)) + 1
    host.commit_headroom_value = capture_commit_need_bytes((640, 360)) + 1
    assert capture.agent_picture((640, 360))["image_width_px"] == 640

    asked = len(host.pictures)
    host.gpu_headroom = capture_gpu_need_bytes((640, 360)) - 1
    with pytest.raises(CaptureRefused) as refused:
        capture.agent_picture((640, 360))
    assert refused.value.code == "memory" and len(host.pictures) == asked

    host.gpu_headroom = capture_gpu_need_bytes((640, 360)) + 1
    host.commit_headroom_value = capture_commit_need_bytes((640, 360)) - 1
    with pytest.raises(CaptureRefused) as refused:
        capture.agent_picture((640, 360))
    assert refused.value.code == "memory" and len(host.pictures) == asked


def test_the_split_budget_still_checks_targets_against_commit_without_a_gpu_limit() -> None:
    """#1061: when only system commit is known (a software adapter has no DXGI budget),
    the full target + readback need is checked against commit, not readback alone."""
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=None,
                             commit_headroom=capture_need_bytes((3840, 2160))) == "4k"
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=None,
                             commit_headroom=capture_need_bytes((2560, 1440))) == "1440p"


def test_the_split_photo_fallback_checks_each_share() -> None:
    """#1061: with split limits a fixed size falls back only when its own GPU or
    commit need exceeds that share; unknown limits never refuse."""
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=capture_gpu_need_bytes((3840, 2160)) - 1,
                             commit_headroom=capture_commit_need_bytes((3840, 2160))) == "1440p"
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=capture_gpu_need_bytes((3840, 2160)),
                             commit_headroom=capture_commit_need_bytes((2560, 1440))) == "1440p"
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=None, commit_headroom=None) == "4k"
    assert fitting_photo_key("4k", (1280.0, 720.0), 1.0, None,
                             gpu_headroom=capture_gpu_need_bytes((1920, 1080)) - 1,
                             commit_headroom=None) is None


def test_the_darkest_night_look_is_not_an_all_black_readback() -> None:
    """#1061: the all-black heuristic is safe on the darkest night look. Its sky, fog
    and fill colours are nonzero sRGB codes, never the black a dead readback returns."""
    from open_garden_planner.core.scene3d import SunState
    from open_garden_planner.core.scene3d.weather import living_look
    from open_garden_planner.ui.view3d.quick3d import host as host_module

    night = living_look(SunState(elevation_deg=-18.0, azimuth_deg=0.0), "high", "clear")
    for colour in (night.sky.top, night.sky.horizon, night.fog_color):
        code = QColor(colour).rgb() & 0xFFFFFF
        assert code != 0, colour
        image = QImage(320, 180, QImage.Format.Format_RGBX8888)
        image.fill(QColor(colour))
        assert not host_module._nothing_drawn(image), colour


def test_the_need_outside_the_measured_sizes_is_stated() -> None:
    """Outside the two measured points the line is extrapolated: pinned by number, so a
    change to the model shows here (senior review round 2: the fit's own points alone are
    true by construction). An agent's default 640x360 asks ~329 MiB, 1440p ~521 MiB."""
    mib = 2**20
    assert capture_need_bytes((640, 360)) / mib == pytest.approx(329.4, abs=0.5)
    assert capture_need_bytes((2560, 1440)) / mib == pytest.approx(521.0, abs=0.5)
    sizes = [(128, 128), (640, 360), (1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)]
    needs = [capture_need_bytes(size) for size in sizes]
    assert needs == sorted(needs), "a larger picture never asks for less"


# ── the view says when the device was reset ──────────────────────────────────


def test_a_graphics_reset_is_said_once_in_the_pane(rig: MemoryRig) -> None:
    rig.open_3d()
    host = rig.host
    assert rig.workspace.status_text() == ""
    host.health_now.graphics_resets = 1
    rig.workspace._poll_health()
    assert "graphics device was reset" in rig.workspace.status_text()
    assert rig.workspace.mode is WorkspaceMode.VIEW3D


def test_an_all_black_readback_is_no_picture_and_a_plain_sky_is_one() -> None:
    from open_garden_planner.ui.view3d.quick3d import host as host_module

    black = QImage(3840, 2160, QImage.Format.Format_RGBX8888)
    black.fill(Qt.GlobalColor.black)
    assert host_module._nothing_drawn(black)
    black.setPixel(3839, 2159, 0xFF102030)
    assert not host_module._nothing_drawn(black), "a drawn corner is a picture"
    sky = QImage(320, 180, QImage.Format.Format_RGBX8888)
    sky.fill(0xFF9DB8D6)   # compatibility mode's plain sky, one colour: a picture
    assert not host_module._nothing_drawn(sky)
