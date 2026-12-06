"""The 3D workspace operations (#835): their declarations, the checks that need no engine,
the camera maths of a tour and the path rules (the engine's own behaviour is in
``tests/integration/test_agent_3d_control.py``)."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.camera_path import CameraKey, DroneOrbit
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.operations import view3d as operations
from open_garden_planner.ui.operations.context import OpContext, workspace_context

NAMES = ("get_3d_state", "set_workspace_mode", "reset_3d_view", "set_3d_walk", "set_3d_analysis",
         "set_3d_years_ahead", "set_3d_weather", "set_3d_photo_mode", "save_3d_photo",
         "record_3d_tour", "cancel_3d_recording")


@pytest.fixture()
def no_workspace() -> OpContext:
    return OpContext(SimpleNamespace(_workspace=None))


def test_the_eleven_operations_are_declared() -> None:
    assert set(NAMES) <= set(OPERATIONS)
    for name in NAMES:
        spec = OPERATIONS[name]
        assert spec.domain == "view3d", name
        assert spec.undo == "not_undoable" and spec.reason, name
        assert spec.gate == ("open" if name == "get_3d_state" else "write_token"), name
    assert OPERATIONS["get_3d_state"].effect == "read"
    for name in ("save_3d_photo", "record_3d_tour"):
        assert OPERATIONS[name].effect == "file"
        assert OPERATIONS[name].timeout_s == 30.0 and "warming_up" in OPERATIONS[name].retry_codes
    # the weather is the one setting the plan keeps: it must not be called a plain view change
    assert OPERATIONS["set_3d_weather"].effect == "plan_write"
    assert "plan also remembers" in (OPERATIONS["set_3d_weather"].reason or "")


@pytest.mark.parametrize("name", [n for n in NAMES if n != "set_3d_weather"])
def test_without_a_workspace_each_operation_says_3d_is_unavailable(
        no_workspace: OpContext, name: str, tmp_path: Path) -> None:
    arguments = {"set_workspace_mode": {"mode": "3d"}, "set_3d_walk": {"on": True},
                 "set_3d_years_ahead": {"years": 1}, "set_3d_photo_mode": {"on": True},
                 "set_3d_analysis": {"cutaway": True}}.get(name, {})
    if name == "save_3d_photo":
        arguments = {"file_path": str(tmp_path / "photo.png")}
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS[name].fn(no_workspace, **arguments)
    assert caught.value.code == "unavailable"


@pytest.mark.parametrize(("name", "params", "code"), [
    ("set_workspace_mode", {"mode": "sideways"}, "unknown_mode"),
    ("set_workspace_mode", {"mode": None}, "unknown_mode"),
    ("set_3d_walk", {"on": "yes"}, "not_a_flag"),
    ("set_3d_walk", {"on": True, "eye_height_cm": 175}, "bad_eye_height"),
    ("set_3d_walk", {"on": True, "eye_height_cm": True}, "bad_eye_height"),
    ("set_3d_analysis", {}, "nothing_given"),
    ("set_3d_analysis", {"ground_overlay": "mud"}, "bad_overlay"),
    ("set_3d_analysis", {"sun_path": "on"}, "not_a_flag"),
    ("set_3d_analysis", {"sweep_day": True, "ground_overlay": "none"}, "conflict"),
    ("set_3d_years_ahead", {"years": 2}, "bad_years"),
    ("set_3d_years_ahead", {"years": True}, "bad_years"),
    ("set_3d_years_ahead", {"years": "1"}, "bad_years"),
    ("set_3d_weather", {}, "nothing_given"),
    ("set_3d_weather", {"weather": "fog"}, "unknown_weather"),
    ("set_3d_weather", {"wildlife": 1}, "not_a_flag"),
    ("set_3d_photo_mode", {"on": 1}, "not_a_flag"),
    ("save_3d_photo", {"size": "8k"}, "bad_size"),
    ("record_3d_tour", {"format": "avi"}, "unknown_format"),
    ("record_3d_tour", {"size": "640x480"}, "bad_size"),
    ("set_3d_walk", {"on": True, "eye_height_cm": math.nan}, "bad_eye_height"),
    ("set_3d_walk", {"on": True, "eye_height_cm": math.inf}, "bad_eye_height"),
    ("set_3d_years_ahead", {"years": math.nan}, "bad_years"),
    ("save_3d_photo", {"file_path": ""}, "bad_path"),
    ("save_3d_photo", {"file_path": "   "}, "bad_path"),
])
def test_a_request_the_values_alone_refuse_is_refused_before_any_engine_is_asked(
        no_workspace: OpContext, name: str, params: dict[str, Any], code: str) -> None:
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS[name].fn(no_workspace, **params)
    assert caught.value.code == code
    assert "Nothing was changed" in str(caught.value) or code == "bad_key"


class _Capture:
    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)


@pytest.mark.parametrize(("exposure", "vignette", "grade", "blur", "code"), [
    (2.0, None, None, None, "exposure_out_of_range"),
    (-2.5, None, None, None, "exposure_out_of_range"),
    (math.inf, None, None, None, "bad_exposure_ev"),
    (True, None, None, None, "bad_exposure_ev"),
    (None, 1.01, None, None, "vignette_out_of_range"),
    (None, None, None, -0.01, "blur_out_of_range"),
    (None, None, "sepia", None, "unknown_grade"),
])
def test_photo_settings_are_checked_against_their_ranges(
        exposure: Any, vignette: Any, grade: Any, blur: Any, code: str) -> None:
    from open_garden_planner.core.scene3d.photo import NO_PHOTO

    with pytest.raises(OperationRefused) as caught:
        operations._photo_settings(NO_PHOTO, exposure_ev=exposure, vignette=vignette,
                                   grade=grade, blur=blur)
    assert caught.value.code == code


class _FailingWriteCapture:
    """A capture that renders nothing, so ``save_3d_photo`` reports ``write_failed``."""

    recording_file = None

    @staticmethod
    def capture_blocker() -> None:
        return None

    @staticmethod
    def write_photo(_path: Path, _size: str) -> bool:
        return False


def test_a_photo_that_cannot_be_written_is_refused_with_write_failed(tmp_path: Path) -> None:
    """#1181: the refusal the description now lists."""
    workspace = SimpleNamespace(capture=_FailingWriteCapture())
    ctx = OpContext(SimpleNamespace(_workspace=workspace))
    with pytest.raises(OperationRefused) as refused:
        OPERATIONS["save_3d_photo"].fn(
            ctx, file_path=str(tmp_path / "photo.png"), size="1080p"
        )
    assert refused.value.code == "write_failed"
    assert "another path" in str(refused.value)


def test_photo_settings_keep_what_was_not_given_and_the_focus() -> None:
    from open_garden_planner.core.scene3d.photo import PhotoSettings

    current = PhotoSettings(exposure_ev=0.5, vignette=0.2, grade="film", blur=0.4,
                            focus_scene=(1.0, 2.0, 3.0))
    changed = operations._photo_settings(current, exposure_ev=None, vignette=0.9, grade=None,
                                         blur=None)
    assert changed == PhotoSettings(0.5, 0.9, "film", 0.4, (1.0, 2.0, 3.0))


# ── the years ahead ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("origin", "today", "years"), [
    (None, date(2026, 6, 21), 0),
    (date(2026, 6, 21), date(2026, 6, 21), 0),
    (date(2026, 6, 21), date(2027, 6, 21), 1),
    (date(2026, 6, 21), date(2029, 6, 21), 3),
    (date(2026, 2, 28), date(2036, 2, 28), 10),
    (date(2026, 6, 21), date(2020, 1, 1), 0),   # the owner moved the date back: never negative
])
def test_the_years_ahead_are_whole_years_since_the_start_date(
        origin: date | None, today: date, years: int) -> None:
    assert operations._years_ahead(origin, today) == years


# ── a tour's camera ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("eye", [
    (1500.0, -800.0, 400.0), (-300.0, 900.0, 1200.0), (700.0, 700.0, 250.0), (0.0, 2000.0, 900.0),
    (-1000.0, -1000.0, 600.0)])
@pytest.mark.parametrize("turns", [0.25, 1.0, 3.5])
def test_an_orbit_starts_exactly_at_the_camera_it_was_given_and_circles_its_target(
        eye: tuple[float, float, float], turns: float) -> None:
    target = (900.0, 700.0, 0.0)
    orbit = operations._orbit_from(CameraKey(eye, target, 45.0), turns, clockwise=True)
    assert isinstance(orbit, DroneOrbit) and orbit.fov_deg == 45.0 and orbit.turns == turns
    start = orbit.at(0.0)
    assert start.eye == pytest.approx(eye, abs=1e-6) and start.target == pytest.approx(target)
    distance = math.dist(eye[:2], target[:2])
    for u in (0.1, 0.5, 0.9):
        key = orbit.at(u)
        assert key.target == pytest.approx(target)
        assert math.dist(key.eye[:2], target[:2]) == pytest.approx(distance, rel=1e-9)
        assert key.eye[2] == pytest.approx(eye[2], abs=1e-6), "the height is kept"


def test_an_orbit_turns_the_way_it_is_asked_to() -> None:
    eye, target = (1000.0, 0.0, 500.0), (0.0, 0.0, 0.0)
    clockwise = operations._orbit_from(CameraKey(eye, target), 0.25, clockwise=True).at(1.0).eye
    counter = operations._orbit_from(CameraKey(eye, target), 0.25, clockwise=False).at(1.0).eye
    assert clockwise[1] == pytest.approx(-counter[1]) and clockwise[1] != pytest.approx(0.0)


@pytest.mark.parametrize(("eye", "target", "code"), [
    ((0.0, 0.0, 100.0), (500.0, 0.0, 30.0), "orbit_target_not_on_ground"),
    ((0.0, 0.0, 0.0), (500.0, 0.0, 0.0), "orbit_pitch"),
    ((0.0, 0.0, 5.0), (3000.0, 0.0, 0.0), "orbit_pitch"),
    ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), "bad_key"),
])
def test_an_orbit_that_cannot_look_down_at_its_ground_point_is_refused(
        eye: tuple[float, float, float], target: tuple[float, float, float], code: str) -> None:
    with pytest.raises(OperationRefused) as caught:
        key = operations._camera_key({"eye": list(eye), "target": list(target)}, "keys[0]",
                                     fov_default=40.0)
        operations._orbit_from(key, 1.0, clockwise=True)
    assert caught.value.code == code


@pytest.mark.parametrize("raw", [
    "a key", {"eye": [0, 0, 1]}, {"eye": [0, 0, 1], "target": [0, 1]},
    {"eye": [0, 0, "1"], "target": [0, 5, 0]}, {"eye": [0, 0, 1e12], "target": [0, 5, 0]},
    {"eye": [0, 0, 1], "target": [0, 5, 0], "fov_deg": 200},
    {"eye": [0, 0, 1], "target": [0, 5, 0], "fov_deg": float("nan")},
    {"eye": [0, 0, True], "target": [0, 5, 0]}])
def test_a_camera_key_must_be_two_points_of_three_numbers_and_a_field_of_view(raw: Any) -> None:
    with pytest.raises(OperationRefused) as caught:
        operations._camera_key(raw, "keys[0]", fov_default=40.0)
    assert caught.value.code == "bad_key"


# ── where a file goes ────────────────────────────────────────────────────────


def _context(tmp_path: Path) -> OpContext:
    manager = SimpleNamespace(current_file=tmp_path / "garden.ogp", file_stem="garden")
    return OpContext(SimpleNamespace(_workspace=None, _project_manager=manager))


def test_a_relative_path_is_taken_next_to_the_plan_and_the_suffix_is_the_formats(
        tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    assert operations._file_path(ctx, "shot.bmp", default_name="x.png",
                                 suffixes=operations._PHOTO_SUFFIXES) == tmp_path / "shot.png"
    assert operations._file_path(ctx, "shot.JPG", default_name="x.png",
                                 suffixes=operations._PHOTO_SUFFIXES) == tmp_path / "shot.jpg"
    assert operations._file_path(ctx, "film", default_name="x.mp4",
                                 suffixes=(".mp4",)) == tmp_path / "film.mp4"


def test_a_folder_that_does_not_exist_is_refused_with_the_path_rule_of_the_exports(
        tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    with pytest.raises(OperationRefused) as caught:
        operations._file_path(ctx, str(tmp_path / "missing" / "a.png"), default_name="x.png",
                              suffixes=operations._PHOTO_SUFFIXES)
    assert caught.value.code == "bad_path" and "does not exist" in str(caught.value)
    with pytest.raises(OperationRefused) as folder:
        operations._file_path(ctx, str(tmp_path / "missing" / "frames"), default_name="f",
                              suffixes=(".mp4",), folder=True)
    assert folder.value.code == "bad_path"


def test_a_png_folder_is_the_path_itself_and_its_name_is_not_rewritten(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    assert operations._file_path(ctx, "frames.v2", default_name="f", suffixes=(".mp4",),
                                 folder=True) == tmp_path / "frames.v2"


def test_an_absolute_path_needs_no_plan(tmp_path: Path) -> None:
    ctx = OpContext(SimpleNamespace(_workspace=None))   # no project manager at all
    assert operations._file_path(ctx, str(tmp_path / "a.png"), default_name="x.png",
                                 suffixes=operations._PHOTO_SUFFIXES) == tmp_path / "a.png"


def test_a_workspace_on_its_own_gets_a_context_over_itself_and_its_clock() -> None:
    workspace, clock = object(), SimpleNamespace(plan_date=date(2026, 6, 21))
    ctx = workspace_context(workspace, clock=clock)
    assert ctx.workspace is workspace and ctx.sim_clock is clock
    assert ctx.plan_tab_showing() is True and ctx.show_plan_tab() is False


_KEY = {"eye": [0, 0, 100], "target": [10, 10, 0]}


def _tour_context(tmp_path: Path) -> OpContext:
    """A workspace whose capture runs no tour: enough for the checks before a start."""
    capture = _Capture(recording=False, recording_file=False, reduced_motion=lambda: False,
                       capture_blocker=lambda: None)
    return OpContext(SimpleNamespace(
        _workspace=SimpleNamespace(capture=capture),
        _project_manager=SimpleNamespace(current_file=None, file_stem="plan")))


@pytest.mark.parametrize(("params", "code"), [
    ({"duration_s": math.nan}, "bad_duration"),
    ({"duration_s": math.inf}, "bad_duration"),
    ({"turns": math.nan}, "bad_turns"),
    ({"keys": [{"eye": [0, 0, math.nan], "target": [10, 10, 0]}]}, "bad_key"),
    ({"keys": [{"eye": [0, 0, 100], "target": [10, 10, 0], "fov_deg": math.inf}]}, "bad_key"),
    ({"file_path": ""}, "bad_path"),
])
def test_a_tour_refuses_a_number_that_is_not_finite_and_an_empty_path(
        tmp_path: Path, params: dict[str, Any], code: str) -> None:
    """A NaN or an infinity is refused, never taken as the default (#835 dogfood)."""
    params.setdefault("file_path", str(tmp_path / "t"))
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS["record_3d_tour"].fn(_tour_context(tmp_path), format="png", motion="held",
                                        **{"keys": [_KEY], **params})
    assert caught.value.code == code


def _probes(monkeypatch: pytest.MonkeyPatch, error: OSError | None = None) -> list[Path]:
    """Every file the write probe tried to create, and the probe made to fail with
    ``error``: the module's own ``open`` (its global), nothing patched process-wide."""
    tried: list[Path] = []

    def probe_open(path: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        tried.append(Path(path))
        if error is not None:
            raise error
        return open(path, mode, *args, **kwargs)

    monkeypatch.setattr(operations, "open", probe_open, raising=False)
    return tried


def test_a_folder_no_file_can_be_written_to_is_refused_before_the_tour_starts(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``C:/Windows/System32/x.mp4`` used to start and then fail with no frames and no
    reason (#835 dogfood): a probe file is written first."""
    _probes(monkeypatch, PermissionError(13, "Access is denied"))
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS["record_3d_tour"].fn(_tour_context(tmp_path), format="mp4",
                                        file_path=str(tmp_path / "x.mp4"), duration_s=1.0,
                                        motion="held", keys=[_KEY])
    assert caught.value.code == "not_writable" and "Nothing was changed" in str(caught.value)
    monkeypatch.undo()
    operations._require_writable(tmp_path)   # a folder that is writable passes
    assert list(tmp_path.iterdir()) == [], "the probe file went again"


def test_the_probe_tries_once_and_never_uses_tempfile(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The exe hung on ``C:/Windows/System32``: ``tempfile`` on Windows takes a
    ``PermissionError`` in a folder ``os.access`` calls writable for a name clash and tries
    again up to ``os.TMP_MAX`` (2**31 - 1) names (CPython #66305). The probe makes ONE
    attempt, and ``tempfile`` is never asked (#835 exe check)."""
    import tempfile

    def no_tempfile(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the write probe must not use tempfile")

    for name in ("TemporaryFile", "NamedTemporaryFile", "mkstemp", "_mkstemp_inner"):
        monkeypatch.setattr(tempfile, name, no_tempfile)
    tried = _probes(monkeypatch, PermissionError(13, "Access is denied"))
    with pytest.raises(OperationRefused) as caught:
        operations._require_writable(tmp_path)
    assert caught.value.code == "not_writable"
    assert len(tried) == 1 and tried[0].parent == tmp_path


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="a Windows ACL")
def test_a_real_folder_that_denies_writing_is_refused_at_once(tmp_path: Path) -> None:
    """A real folder whose ACL denies the user the right to create files, as System32 does:
    refused, not after a loop over names. No clock is read here (a wall-clock assertion
    belongs to the perf set): the old ``tempfile`` probe looped over 2**31 names in such a
    folder and so ran into the per-test timeout instead of returning."""
    import getpass
    import subprocess

    folder = tmp_path / "locked"
    folder.mkdir()
    user = getpass.getuser()
    deny = subprocess.run(["icacls", str(folder), "/deny", f"{user}:(W)"],
                          capture_output=True, text=True, check=False)
    if deny.returncode != 0:
        pytest.skip(f"icacls could not set a deny ACL here: {deny.stderr.strip()}")
    try:
        with pytest.raises(OperationRefused) as caught:
            operations._require_writable(folder)
        assert caught.value.code == "not_writable"
    finally:
        subprocess.run(["icacls", str(folder), "/remove:d", user],
                       capture_output=True, check=False)
    assert list(folder.iterdir()) == [], "no probe file was left"


def test_a_tour_the_view_cannot_render_yet_writes_no_probe_file(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The blocker is asked first: a warming-up retry (the dispatcher asks again) leaves
    no file behind (#835 review r5)."""
    tried = _probes(monkeypatch)
    ctx = _tour_context(tmp_path)
    ctx.workspace.capture.capture_blocker = lambda: "warming_up"
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS["record_3d_tour"].fn(ctx, format="png", motion="held", keys=[_KEY],
                                        file_path=str(tmp_path / "t"))
    assert caught.value.code == "warming_up" and tried == []


def test_a_png_tour_into_a_folder_that_exists_probes_that_folder(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "frames"
    folder.mkdir()
    tried = _probes(monkeypatch, PermissionError(13, "Access is denied"))
    ctx = _tour_context(tmp_path)
    ctx.workspace.capture.capture_blocker = lambda: None
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS["record_3d_tour"].fn(ctx, format="png", motion="held", keys=[_KEY],
                                        file_path=str(folder))
    assert caught.value.code == "not_writable" and [t.parent for t in tried] == [folder]


def test_a_folder_that_vanished_is_reported_as_missing_not_protected(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _probes(monkeypatch, FileNotFoundError(2, "No such directory"))
    with pytest.raises(OperationRefused) as caught:
        operations._require_writable(tmp_path / "gone")
    assert caught.value.code == "bad_path" and "does not exist" in str(caught.value)
