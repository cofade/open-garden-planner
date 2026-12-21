"""The production Beauty Board's own data and arithmetic (Phase 17 L1.4, #385).

``scripts/render_beauty_board.py`` renders nothing in the default tier (no GPU); what
can be checked without one is what it would render: the shot list (the L0 spike's,
so that a board of today can be laid beside an L0 board), the probes' cameras (do
they see what they measure?), and that a mistyped argument is an error and never
another experiment. The frames themselves are judged by
``tests/integration/test_view3d_looks_render.py``.
"""

from __future__ import annotations

import ast
import json
import math
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scripts import render_beauty_board as board

from open_garden_planner.core.scene3d import pose_ring
from open_garden_planner.core.scene3d.look import fog_depth_cm
from open_garden_planner.core.shadow_geometry import compute_scene_shadows

#: What the L0 spike measured, frozen when L1.10 deleted it (its provenance field says how).
SPIKE = json.loads((Path(__file__).resolve().parents[1] / "data" / "l0_spike_reference.json")
                   .read_text(encoding="utf-8"))

SCRIPT = Path(board.__file__)


def test_cloudy_daytime_horizon_probes_are_reported_without_aborting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1271: ``--living --horizon`` finishes under cloudy weather and records the far
    probe answers honestly; the clear-sky gate still raises."""
    from datetime import UTC, datetime

    args = board._parse(["--living", "--horizon", "--shots", "none", "--presets", "low"])
    logged: list[tuple[str, dict]] = []
    instance = board.Board(args, tmp_path, lambda phase, **fields: logged.append((phase, fields)), {})
    instance.width, instance.depth, instance.size = 1000.0, 800.0, (320, 180)
    instance.sun_at = lambda _utc: SimpleNamespace(azimuth_deg=180.0, elevation_deg=40.0)
    instance.plan_ground = lambda: None
    instance.write = lambda: None
    monkeypatch.setattr(board, "weather_look", lambda _sun, _preset, _weather: None)
    monkeypatch.setattr(board.probes, "horizon_step",
                        lambda _rgb, _camera: {"step": 0.1, "dip": 0.1, "ridge": 0.1})
    monkeypatch.setattr(board.probes, "outer_row_step",
                        lambda _rgb: {"step": 5.0, "dip": 0.1, "ridge": 0.1})
    monkeypatch.setattr(instance, "frame",
                        lambda *_args, **_kwargs: (np.zeros((2, 2, 3), np.uint8), None,
                                                   {"file": "x.png"}))
    shots = [SimpleNamespace(name=name, when_utc=datetime(2026, 6, 21, 12, tzinfo=UTC))
             for name in (*board.HORIZON_SHOTS, "golden_hour")]
    instance.horizon(shots, ["low"], "overcast")
    out = instance.metrics["horizon_overcast"]
    assert out["far_ok"] is False
    assert all(not row["ok"] for rows in out["distance_rows"].values() for row in rows)
    assert any(phase == "horizon_far_over_bound" and fields["weather"] == "overcast"
               for phase, fields in logged)
    with pytest.raises(RuntimeError, match="distant horizon exceeds"):
        instance.horizon(shots, ["low"], "clear")


def test_distant_horizon_cameras_exercise_the_fog_distance_and_low_pitch() -> None:
    from open_garden_planner.core.scene3d.camera import DEFAULT_PITCH_DEG

    cameras = board.distant_horizon_cameras(5000.0, 3000.0, (960, 540), 225.0)
    assert len(cameras) == 8
    assert {pitch for _distance, pitch, _camera in cameras} == {15.0, DEFAULT_PITCH_DEG}
    assert {distance for distance, _pitch, _camera in cameras} == {67, 202, 403, 600}
    for distance, pitch, camera in cameras:
        assert math.dist(camera.eye, camera.target) == pytest.approx(distance * 100.0)
        assert math.degrees(math.asin(camera.eye[2] / (distance * 100.0))) == pytest.approx(pitch)
    assert fog_depth_cm(600 * 100.0)[0] > fog_depth_cm(67 * 100.0)[0]


@pytest.mark.parametrize(("label", "turn"), board.SKY_BAND_DIRECTIONS)
def test_the_sky_band_cameras_see_every_band_they_judge(label: str, turn: float) -> None:
    """#716/#719: the sky-band frames must hold the meadow (−6…−3°), the haze band (3°),
    the deck (10°), the low band (6–15°) and the top of the inversion range (20°) in the
    probe's own window round the bearing — at the render tier's size."""
    from scripts import board_probes as probes

    size = (640, 360)
    bearing = (board.SKY_BAND_AZIMUTH + turn) % 360.0
    camera = board.sky_band_camera(bearing, size)
    flat = np.full((size[1], size[0], 3), 128.0)
    profile = probes.sky_profile(flat, camera, bearing, lowest_deg=-10.0, highest_deg=30.0)
    for elevation in (-6.0, -3.0, board.SKY_BAND_INVERSION_RANGE[0], board.SKY_BAND_HAZE_DEG,
                      board.SKY_BAND_LOW[0], board.SKY_BAND_DECK_DEG, board.SKY_BAND_LOW[1],
                      board.SKY_BAND_INVERSION_RANGE[1]):
        assert probes.profile_at(profile, elevation) == 128.0, (label, elevation)
    assert min(profile["count"]) >= 20
    args = board._parse(["--sky-bands", "--sky", "atmosphere"])
    assert args.sky_bands is True and args.sky == "atmosphere"


def test_the_recipe_phase_renders_one_recipe_close_up_and_restores_the_tree(
    tmp_path, monkeypatch
) -> None:
    """#1215 item 5: the board has an evidence shot of a plant carrying a recipe."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.items.circle_item import CircleItem

    args = board._parse(["--recipe", "--shots", "none"])
    instance = board.Board(args, tmp_path, lambda *_a, **_k: None, {})
    instance.scene = CanvasScene(width_cm=1000, height_cm=800)
    instance.width, instance.depth = 1000.0, 800.0
    tree = CircleItem(400, 400, 150, object_type=ObjectType.TREE)
    tree.metadata["plant_species"] = {"max_height_cm": 500}
    instance.scene.addItem(tree)

    from datetime import date

    from open_garden_planner.core.scene3d import PARAM_TRAITS3D_OVERRIDE

    # Prime June 21 the way a real board run does before --recipe.
    plain = instance.records_for(date(2026, 6, 21))
    assert PARAM_TRAITS3D_OVERRIDE not in plain[str(tree.item_id)].params

    seen: list[dict] = []

    def fake_frame(name, records, **_kwargs):
        seen.append(records)
        return np.zeros((1, 1, 4), np.uint8), None, {
            "file": f"{name}.png", "px": [1, 1], "open_ms": 0.0,
            "build_failures": [],
        }

    monkeypatch.setattr(instance, "frame", fake_frame)
    monkeypatch.setattr(board.probes, "frame_stats",
                        lambda _rgb: {"mean_luma": 0.0, "isolated_dark_px": 0,
                                      "clipped_pct": 0.0})
    instance.recipe(["high", "low"])

    assert len(seen) == 2 and all(records is not plain for records in seen)
    for records in seen:
        override = records[str(tree.item_id)].params[PARAM_TRAITS3D_OVERRIDE]
        assert json.loads(override) == {"palette": "redleaf"}
    # The cache the later June 21 phases read is untouched.
    assert PARAM_TRAITS3D_OVERRIDE not in instance.records_for(date(2026, 6, 21))[
        str(tree.item_id)
    ].params
    assert len(instance.metrics["recipe_shots"]) == 2
    assert all(row["recipe"] == "redleaf" for row in instance.metrics["recipe_shots"])
    assert len(instance._snapshot_day) == 1  # only the primed plain snapshot
    # The evidence change is the board's, not the plan's.
    assert "traits3d_override" not in (tree.metadata.get("plant_instance") or {})
    assert "plant_instance" not in tree.metadata  # no empty dict left behind


@pytest.mark.parametrize("size", [(2400.0, 1600.0), (5000.0, 4000.0), (800.0, 3000.0)])
def test_the_shots_are_the_spikes(size: tuple[float, float]) -> None:
    """Same dates, times and cameras as the L0 board (frozen when L1.10 deleted the
    spike): before / after is like for like only while this holds."""
    ours, theirs = board.default_shots(*size), SPIKE["shots"][f"{size[0]:g}x{size[1]:g}"]
    assert [shot.name for shot in ours] == [
        "golden_hour", "sunset", "noon", "morning", "december_noon", "night", "walk"]
    assert len(ours) == len(theirs)
    for mine, spike in zip(ours, theirs, strict=True):
        assert (mine.name, mine.when_utc.isoformat(), mine.fov_deg) == (
            spike["name"], spike["when_utc"], spike["fov"])
        assert mine.eye == pytest.approx(spike["eye"]) and mine.target == pytest.approx(
            spike["target"])


def test_the_probes_scene_is_the_spikes_caster() -> None:
    """The L0 probes' caster and sky look, frozen when L1.10 deleted the spike."""
    spike = SPIKE["probes"]
    assert spike["caster_in_source"] is True
    caster = spike["caster"]
    assert (board.CASTER_SIDE, board.CASTER_HEIGHT, board.IOU_AZIMUTH) == (
        caster["side"], caster["height"], caster["azimuth"]) == (100.0, 200.0, 225.0)
    assert list(board.IOU_ELEVATIONS) == caster["elevations"] == [15.0, 35.0, 60.0]
    assert list(board.SKY_OFFSETS_DEG) == spike["sky_look_offsets_deg"]
    # the spike's 14° camera was 2° above its 12° sun; the probe now pitches every sun
    # by the same offset (#717)
    assert spike["sky_pitch_deg"] == 12.0 + board.SKY_PITCH_OFFSET_DEG
    assert board.SKY_MAX_ERROR_DEG == 6.0
    record = board.caster_record()
    ring = pose_ring(record.transform, record.footprints[0])
    assert sorted(ring) == sorted(board.caster_footprint()) and record.height_cm == 200.0


def test_shadow_iou_forces_flat_ground_even_with_grass_requested(monkeypatch, tmp_path) -> None:
    from open_garden_planner.ui.view3d.quick3d import offscreen

    instance = board.Board(board._parse(["--open-ground", "grass", "--meadow-surface", "2"]),
                           tmp_path, lambda *_args, **_kwargs: None, {})
    instance.location = {}
    monkeypatch.setattr(board.probes, "shadow_iou", lambda *_args, **_kwargs: {"iou": 1.0})

    def render(_records, *, look, sun, **_kwargs):
        assert look.preset.meadow_surface == board.MEADOW_FLAT
        assert not look.open_ground_grass
        assert look.shadow == board.look_for(sun, "high").shadow
        return SimpleNamespace(
            image=SimpleNamespace(save=lambda _path: True, width=lambda: 1, height=lambda: 1),
            rgba=lambda: np.zeros((1, 1, 4)), qt={}, graphics_api="", adapter="",
            device_pixel_ratio=1.0, open_ms=0.0, breakdown_ms={}, items=1, parts=1,
            build_failures={}, sky_builds=0, forged_plants=0)

    monkeypatch.setattr(offscreen, "render_records", render)
    instance.shadow_iou(["high"])


def test_each_enabled_board_phase_has_its_own_watchdog(monkeypatch, qtbot, tmp_path) -> None:
    from open_garden_planner.ui.view3d.quick3d import offscreen, runlog

    completed: list[str] = []
    active: list[str] = []

    @contextmanager
    def watchdog(seconds, _log, *, what, supervised):
        assert seconds == 780 and supervised
        assert not active
        active.append(what)
        try:
            yield
        finally:
            completed.append(active.pop())

    def record(name):
        def run(_instance, *_args):
            assert active == [f"beauty board: {name}"]
        run.__name__ = name
        return run

    def ensure_application():
        assert active == ["beauty board: startup"]

    def load(instance):
        assert active == ["beauty board: startup"]
        instance.width, instance.depth = 2400.0, 1600.0

    monkeypatch.setattr(runlog, "watchdog", watchdog)
    monkeypatch.setattr(offscreen, "ensure_application", ensure_application)
    monkeypatch.setattr(board.Board, "load", load)
    monkeypatch.setattr(board.Board, "shadow_iou", record("shadow_iou"))
    monkeypatch.setattr(board.Board, "dusk", record("dusk"))
    args = board._parse(["--shots", "none", "--iou", "--dusk", "--phase-watchdog-s", "780"])
    board.run(args, tmp_path, lambda *_args, **_kwargs: None, {})
    assert completed == ["beauty board: startup", "beauty board: shadow_iou", "beauty board: dusk"]


@pytest.mark.parametrize("size", [(640, 360), (960, 540), (1280, 720)])
@pytest.mark.parametrize("elevation", board.IOU_ELEVATIONS)
def test_the_shadow_camera_sees_the_caster_and_the_whole_shadow(
        elevation: float, size: tuple[int, int]) -> None:
    """A gate that measures a shadow cut off by the frame's edge measures the edge."""
    camera = board.iou_camera(elevation, size)
    footprint = board.caster_footprint()
    points = [(x, y, 0.0) for polygon in compute_scene_shadows(
        [(footprint, board.CASTER_HEIGHT)], elevation, board.IOU_AZIMUTH) for x, y in polygon]
    points += [(x, y, z) for x, y in footprint for z in (0.0, board.CASTER_HEIGHT)]
    px, py, front = camera.project(points)
    margin = 0.04 * size[1]
    assert front.all()
    assert px.min() > margin and px.max() < size[0] - margin, (px.min(), px.max())
    assert py.min() > margin and py.max() < size[1] - margin, (py.min(), py.max())
    # … from the side: the caster does not stand between the camera and its shadow
    reach = board.CASTER_HEIGHT / math.tan(math.radians(elevation))
    assert reach > 100.0 and camera.eye[2] > 0.5 * reach
    # … and at about two centimetres of ground per pixel or better where the frame is large
    spread = float(np.hypot(px.max() - px.min(), py.max() - py.min()))
    assert spread > 0.35 * size[1], "the shadow is a speck in the frame"
    ground = board.IOU_GROUND
    assert min(x for x, _y, _z in points) > 0.0 and max(x for x, _y, _z in points) < ground.width_cm
    assert min(y for _x, y, _z in points) > 0.0 and max(y for _x, y, _z in points) < ground.depth_cm
    # … and near enough that its shadow map is the spike's: a perspective camera's map
    # reaches as far as the fog begins once that is further (Garden.qml, ADR-065)
    (shadow_far,) = SPIKE["qml"]["environment"]["shadowMapFar"]
    assert fog_depth_cm(math.dist(camera.eye, camera.target))[0] <= shadow_far


def test_a_distant_camera_gets_a_pin_that_shows_in_the_gate() -> None:
    """#704: the noon camera's 52 cm pin read 38 px on bench_built, under the board's
    50 px gate. The pin is sized from the camera at the point the whole-pin search
    chooses, so the gate holds without moving the measurement off the ground."""
    from open_garden_planner.core.scene3d.sun_path import dome_radius

    width, depth, size = 2600.0, 1800.0, (1280, 720)
    shot = next(shot for shot in board.default_shots(width, depth) if shot.name == "noon")
    world = type("World", (), {"pick": object()})()
    radius = dome_radius(width, depth)
    point, height = board._open_ground(world, shot, {}, lambda *_args: False, size, radius)
    camera = board.probes.Pinhole(shot.eye, shot.target, shot.fov_deg, size)
    assert height > 0.03 * radius, "the dome share was too short for this camera"
    assert board._pin_projected_px(camera, point, height) >= board.PROBE_PIN_MIN_PX - 1e-6


def test_a_pin_whose_ball_is_hidden_is_not_the_probe_point() -> None:
    """#704's other half: the old search only checked the first 30 cm, so a point under
    a canopy could win. The candidate seen without blocking is blocked at its top and
    a different, clear point is chosen."""
    from open_garden_planner.core.scene3d.sun_path import dome_radius

    width, depth, size = 2600.0, 1800.0, (1280, 720)
    shot = next(shot for shot in board.default_shots(width, depth) if shot.name == "noon")
    world = type("World", (), {"pick": object()})()
    radius = dome_radius(width, depth)
    point, height = board._open_ground(world, shot, {}, lambda *_args: False, size, radius)

    def canopy(_pick: object, _eye: tuple[float, float, float],
               target: tuple[float, float, float]) -> bool:
        return (round(target[0], 6) == round(point[0], 6)
                and round(target[1], 6) == round(point[1], 6)
                and target[2] > 100.0)      # only the ball is under the canopy

    other, other_height = board._open_ground(world, shot, {}, canopy, size, radius)
    assert other != point, "the hidden pin was chosen again"
    camera = board.probes.Pinhole(shot.eye, shot.target, shot.fov_deg, size)
    assert board._pin_projected_px(camera, other, other_height) >= board.PROBE_PIN_MIN_PX - 1e-6


def test_a_mistyped_argument_is_an_error_not_another_experiment(capsys) -> None:
    for argv in (["--iuo"], ["--preset", "high"], ["--ori"], ["--shots"]):
        with pytest.raises(SystemExit) as stop:
            board._parse(argv)
        assert stop.value.code == 2, argv
    capsys.readouterr()
    args = board._parse(["--presets", "low,high", "--shots", "noon,walk", "--iou"])
    shots, presets = board._chosen(args, board.default_shots(2400.0, 1600.0))
    assert [shot.name for shot in shots] == ["noon", "walk"] and presets == ["low", "high"]
    for bad in (["--presets", "hi"], ["--presets", ""], ["--shots", "dusk"], ["--presets", "auto"]):
        with pytest.raises(ValueError, match="unknown"):
            board._chosen(board._parse(bad), board.default_shots(2400.0, 1600.0))


def test_the_defaults_are_the_bench_plan_at_high() -> None:
    args = board._parse([])
    assert args.plan == board.DEFAULT_PLAN and args.plan.name == "bench_small.ogp"
    assert args.plan.is_file()
    assert (args.presets, args.shots, args.size) == ("high", "all", "1280x720")
    assert args.watchdog_s == 1800.0 and not (args.iou or args.orient or args.horizon or args.software)


def test_every_frame_goes_through_the_production_pipeline_and_no_shown_host() -> None:
    """Read from the source: frames come from ``render_records`` (a never-shown host per
    frame, Qt's messages recorded), the plan's items from ``snapshot_records`` and
    ``production_registry``; the one shown host is the frame-rate phase's; and the wind
    never runs while a frame is taken."""
    source = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert "render_records" in calls and "snapshot_records" in calls
    assert calls.count("production_registry") >= 3
    assert calls.count("Quick3DHost") == 1, "one shown host: the frame-rate phase"
    methods = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    shown = ast.unparse(methods["frame_rate"])
    assert "Quick3DHost(" in shown and "set_wind_running(True)" in shown and "rest_wind()" in shown
    for name in ("_shoot_one", "mood_strip", "shadow_iou", "orientation", "sky_azimuth",
                 "horizon", "restore_check"):
        body = ast.unparse(methods[name])
        assert "self.frame(" in body and "Quick3DHost" not in body and "wind" not in body, name
    for name in ("shoot", "recipe"):
        body = ast.unparse(methods[name])
        assert "Quick3DHost" not in body and "wind" not in body, name
    # every frame that shows the plan paints its ground with the product's baker (#586);
    # the probes whose oracles are the records' own footprints stay bare
    assert "ground_baker=GroundBaker(budget_s=None) if baked else None" in ast.unparse(methods["frame"])
    for name in ("_shoot_one", "mood_strip", "horizon", "restore_check"):
        assert "baked=True" in ast.unparse(methods[name]), name
    for name in ("shadow_iou", "orientation", "sky_azimuth"):
        assert "baked=True" not in ast.unparse(methods[name]), name


def test_plan_derived_text_is_logged_through_the_plain_text_helper() -> None:
    """A plan's file name is text somebody else chose (security add-on, §8.11)."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "log_text(self.args.plan.name)" in source
    assert "plan=str(" not in source and 'f"{self.args.plan' not in source


def test_a_shots_day_is_the_plans_local_day_not_the_utc_date() -> None:
    """Review P2: the board took the UTC date where ADR-053 says the plan's LOCAL day
    (the sim clock's ``tz=None``: the system zone)."""
    from datetime import UTC, datetime

    late = datetime(2026, 6, 21, 23, 30, tzinfo=UTC)
    assert board.plan_day(late) == late.astimezone().date()


def test_the_date_row_can_fail(qtbot, tmp_path: Path) -> None:  # noqa: ARG001 - Qt must be up
    """Review P2: ``sun_date`` and ``build_date`` were the same variable written twice.
    Now ``build_date`` is read back from the records actually rendered, and every
    snapshot carries a digest of its (item, height): the board's two dates grow the
    bench plan's plants differently, so a board that rendered June's models for
    December could not hide behind equal date strings."""
    import argparse
    from datetime import date

    args = argparse.Namespace(plan=board.DEFAULT_PLAN, size="320x180", software=False,
                              qml_dir=None, list=True)
    run = board.Board(args, tmp_path, lambda *_a, **_k: None, {})
    run.load()
    june, december = run.records_for(date(2026, 6, 21)), run.records_for(date(2026, 12, 21))
    assert run.snapshot_day(june) == date(2026, 6, 21)
    assert run.snapshot_day(december) == date(2026, 12, 21)
    assert run.records_for(date(2026, 6, 21)) is june, "one snapshot per date"
    digests = {day: block["digest"] for day, block in run.metrics["builds"].items()}
    assert digests["2026-06-21"] != digests["2026-12-21"]
    assert board.records_digest(june) == digests["2026-06-21"]
    with pytest.raises(KeyError):
        run.snapshot_day(dict(june))                  # records nobody snapshotted


def _painted_edge(camera, elevation: float, azimuth: float, width: float) -> np.ndarray:
    """A frame of bare ground with the ``--stairs`` panel's analytic shadow painted dark:
    everything between its face and its far edge (no engine — the cameras' geometry)."""
    cols, rows = np.meshgrid(np.arange(camera.size[0]) + 0.5, np.arange(camera.size[1]) + 0.5)
    rays = camera.rays(cols, rows)
    eye = np.asarray(camera.eye)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(rays[..., 2] < -1e-9, -eye[2] / rays[..., 2], np.nan)
    north = eye[1] + t * rays[..., 1]
    reach = board.STAIRS_HEIGHT_CM / math.tan(math.radians(elevation))
    edge = board.STAIRS_NORTH_CM - board.STAIRS_PANEL_CM / 2.0 + math.cos(math.radians(azimuth + 180.0)) * reach
    frame = np.full(rays.shape[:2] + (3,), 120.0)
    frame[np.isfinite(t) & (north > edge) & (north < board.STAIRS_NORTH_CM)] = 50.0
    return frame


def test_the_stairs_probe_sees_the_edges_its_gate_judges() -> None:
    """#734 (PF-L3D-20): a gate that reads a shadow edge outside its frame reads nothing.
    The board's two cameras see the panel's long shadow edge where the render tier judges
    it (20-40 m out in the default framing, under both suns; the golden-hour camera up
    close at 15.2°), and at 1080p a picket pitch spans the streak instrument's 8 px on the
    lines it reads inside the fence's 6° shadow."""
    width, depth, size = 2400.0, 1600.0, (1920, 1080)
    cameras = board.stairs_cameras(width, depth, size)
    assert set(cameras) == {"hero", "framed"}
    for elevation, azimuth in board.STAIRS_SUNS:
        frame = _painted_edge(cameras["framed"], elevation, azimuth, width)
        rows = board.stairs_measure(frame, cameras["framed"], "PLAIN", elevation, azimuth, width)
        (far,) = [row for row in rows["edge"] if row["depth_m"] == [20.0, 40.0]]
        assert far["stations"] > 500 and far["wobble_cm"] < 1.5, (elevation, far)
        assert rows["foot"]["samples"] > 300 and rows["foot"]["lit_share"] < 0.02, rows["foot"]
    golden = max(board.STAIRS_SUNS)
    hero = board.stairs_measure(_painted_edge(cameras["hero"], *golden, width), cameras["hero"],
                                "PLAIN", *golden, width)
    assert sum(row["stations"] for row in hero["edge"] if row["depth_m"][1] <= 20.0) > 500
    sunset = min(board.STAIRS_SUNS)
    lines = [board.probes.shadow_streaks(
        np.full((size[1], size[0], 3), 80.0), cameras["hero"], (board.STAIRS_INSET_CM, -offset),
        (width - board.STAIRS_INSET_CM, -offset), period_cm=12.0, lit_luma=120.0)
        for offset in board.STAIRS_STREAK_OFFSETS_CM]
    assert sum(line["streak"] is not None for line in lines) >= 2, (sunset, lines)
    record = board.stairs_record("WOODEN_FENCE", board.STAIRS_INSET_CM, width - board.STAIRS_INSET_CM)
    assert record.kind == "FENCE" and record.height_cm == board.STAIRS_HEIGHT_CM
    assert record.params["path_style"] == "WOODEN_FENCE"
    (start, end) = record.path
    assert end[0] - start[0] == pytest.approx(width - 2 * board.STAIRS_INSET_CM)


def test_the_stairs_timelapse_holds_its_camera_while_the_sun_steps() -> None:
    """#734: a held camera's time-lapse is fitted because the fitted grid crawls less while
    the light turns; the board measures that with the golden-hour camera held. Its suns start
    at the golden hour and step a day's time-lapse frame, staying above the sunset anchor, and
    the held camera sees the panel's edge under every one of them (each frame is traced
    against its own sun), in the scene the orbit moves through."""
    width, depth, size = 2400.0, 1600.0, (1920, 1080)
    suns = board.stairs_timelapse_suns()
    assert len(suns) == board.STAIRS_ORBIT_FRAMES
    assert suns[0] == max(board.STAIRS_SUNS)
    steps = np.diff(np.asarray(suns), axis=0)
    assert np.allclose(steps, board.STAIRS_TIMELAPSE_STEP_DEG, atol=2e-3)
    assert suns[-1][0] > min(board.STAIRS_SUNS)[0]
    hero = board.stairs_cameras(width, depth, size)["hero"]
    for elevation, azimuth in suns:
        trace = board.stairs_trace(_painted_edge(hero, elevation, azimuth, width), hero, "PLAIN",
                                   elevation, azimuth, width)
        near = np.asarray(trace["valid"], dtype=bool) & (np.asarray(trace["depth_cm"]) <= 2000.0)
        assert near.sum() > 500, (elevation, int(near.sum()))
        assert np.nanpercentile(np.abs(np.asarray(trace["offset_cm"])[near]), 95) < 1.5, elevation
    records = board.stairs_motion_records(width, depth)
    assert set(records) == {"stairs", "column_0", "column_1", "column_2", "column_3"}
    corners = {(r.transform.east_cm, r.transform.north_cm) for key, r in records.items() if key != "stairs"}
    assert corners == {(0.0, 0.0), (width, 0.0), (0.0, depth), (width, depth)}


@pytest.mark.parametrize("plan", [(2400.0, 1600.0, 900.0), (2000.0, 1000.0, 1200.0),
                                  (900.0, 650.0, 400.0), (600.0, 300.0, 250.0)])
def test_the_meadow_probes_see_the_meadow_they_judge(plan: tuple[float, float, float]) -> None:
    """#798: the default framing sees a large field of meadow; the orbit and the flight see
    far meadow in their first frame and keep at least 100 of those points in every frame;
    the camera above looks straight down at the meadow, one grass repeat ~42 px at 720p.
    Sizes: the bench plan and the family garden (24 x 16 m), the food forest, the raised
    bed and the balcony (with about their tallest parts)."""
    from scripts import board_probes as probes

    width, depth, top = plan
    size = (1280, 720)
    cameras = board.meadow_cameras(width, depth, top, size)
    box = (0.0, 0.0, width, depth)
    meadow = probes.meadow_mask(cameras["default"], box, margin_cm=board.meadow_margin(width, depth))
    assert meadow.mean() > 0.2, meadow.mean()          # the felt table is most of the view
    for move in ("orbit", "flight"):
        views = cameras[move]
        assert len(views) == board.MEADOW_FRAMES
        far = board.far_meadow_points(views[0], box, board.meadow_margin(width, depth))
        assert len(far) == board.MEADOW_TRACK_POINTS, (move, len(far))
        points = np.column_stack([far, np.zeros(len(far))])
        kept = np.ones(len(points), dtype=bool)
        for view in views:   # in view in EVERY frame (a small plan's far band is the top rows)
            x, y, front = view.project(points)
            kept &= front & (x >= 1) & (x < size[0] - 1) & (y >= 1) & (y < size[1] - 1)
        assert kept.sum() >= 100, (move, int(kept.sum()))
    # the orbit turns about the plan's middle, the flight flies level and east
    assert cameras["orbit"][1].target == cameras["orbit"][0].target
    assert {view.eye[2] for view in cameras["flight"]} == {board.MEADOW_FLIGHT_EYE_CM}
    assert cameras["flight"][1].eye[0] - cameras["flight"][0].eye[0] == board.MEADOW_FLIGHT_STEP_CM
    above = cameras["above"]
    assert above.horizon_row() < 0 and above.eye[2] == board.MEADOW_REPEAT_HEIGHT_CM
    period = board.MEADOW_REPEAT_CM * above._focal / board.MEADOW_REPEAT_HEIGHT_CM
    assert 40.0 < period < 45.0, period
    walk = next(shot for shot in board.default_shots(width, depth) if shot.name == "walk")
    assert (cameras["eye"].eye, cameras["eye"].target) == (walk.eye, walk.target)


def test_the_meadow_overrides_change_only_what_they_name() -> None:
    """#798: ``--open-ground`` sets the owner's switch and ``--meadow-surface`` the preset's
    surface in every frame of a run; without them the look is the look."""
    from open_garden_planner.core.scene3d import SunState
    from open_garden_planner.core.scene3d.look import look_for

    look = look_for(SunState(elevation_deg=40.0, azimuth_deg=180.0), "high")
    plain = board.Board(board._parse([]), Path("."), lambda *_a, **_k: None, {})
    assert plain.with_meadow(look) is look
    varied = board.Board(board._parse(["--open-ground", "flat", "--meadow-surface", "1"]),
                         Path("."), lambda *_a, **_k: None, {})
    changed = varied.with_meadow(look)
    assert changed.open_ground_grass is False and changed.preset.meadow_surface == 1
    assert changed.preset.name == look.preset.name and changed.mood == look.mood
    with pytest.raises(SystemExit):
        board._parse(["--meadow-surface", "3"])


def test_the_ao_bias_override_changes_only_what_it_names() -> None:
    """#1012: ``--ao-bias`` sets the look's AO flat-surface bias in every frame, for
    the owner's matched 1.4 vs 1.0 comparison; without it the look is the look."""
    from open_garden_planner.core.scene3d import SunState
    from open_garden_planner.core.scene3d.look import look_for

    look = look_for(SunState(elevation_deg=15.2, azimuth_deg=288.8), "high")
    plain = board.Board(board._parse([]), Path("."), lambda *_a, **_k: None, {})
    assert plain.with_ao_bias(look) is look
    varied = board.Board(board._parse(["--ao-bias", "1.0"]),
                         Path("."), lambda *_a, **_k: None, {})
    changed = varied.with_ao_bias(look)
    assert changed.atmosphere.ao_bias_cm == 1.0
    assert changed.preset == look.preset and changed.mood == look.mood and changed.sky == look.sky
    assert changed.open_ground_grass == look.open_ground_grass
    assert look.atmosphere.ao_bias_cm != 1.0, "the source look must not be mutated"


def test_the_ao_fascia_probe_is_the_golden_hour_alley_truck() -> None:
    """#1012: the fascia probe is tied to bench_built.ogp's 26 x 18 m plan, looks north
    along the studio wall from the alley at 10 cm a frame for 8 frames, and is run at
    the board's golden-hour sun."""
    assert board.AO_FASCIA_PLAN_SIZE == (2600.0, 1800.0)
    assert board.AO_FASCIA_FRAMES == 8 and board.AO_FASCIA_STEP_CM == 10.0
    assert board.AO_FASCIA_TARGET_CM[1] > board.AO_FASCIA_EYE_CM[1]
    args = board._parse(["--ao-fascia", "--ao-bias", "1.0"])
    assert args.ao_fascia and args.ao_bias == 1.0
