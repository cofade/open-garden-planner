"""The board's frame and FPS instruments must render the same forged plants."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from scripts import forge_control as fc


def test_board_fps_and_frames_share_the_forged_scene_upgrade():
    root = Path(__file__).resolve().parents[2]
    paths_and_functions = [
        (root / "scripts/render_beauty_board.py", "frame_rate"),
        (root / "src/open_garden_planner/ui/view3d/quick3d/offscreen.py", "render_records"),
    ]
    for path, function in paths_and_functions:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        (body,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function]
        calls = [n for n in ast.walk(body) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "forge_scene_plants"]
        assert len(calls) == 1, f"{function} bypasses the shared production forge upgrade"
        assert "plant_date" in {kw.arg for kw in calls[0].keywords}


def _forges(call: ast.Call) -> bool:
    """A ``render_records`` call that forges: it names the plant date, or it takes the
    board's one set of forge options (``Board.forge_options``)."""
    for keyword in call.keywords:
        if keyword.arg == "plant_date":
            return True
        if (keyword.arg is None and isinstance(keyword.value, ast.Call)
                and isinstance(keyword.value.func, ast.Attribute)
                and keyword.value.func.attr == "forge_options"):
            return True
    return False


@pytest.mark.guard
def test_every_board_frame_renders_the_forged_plants():
    """#808: the ``--analysis`` frames called ``render_records`` without a plant date, so
    they showed the synchronous placeholder plants, not the forged trees every other
    board frame and the product show. Every frame of the board forges."""
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / "scripts/render_beauty_board.py").read_text(encoding="utf-8"))
    calls = [(function.name, node) for function in ast.walk(tree)
             if isinstance(function, ast.FunctionDef)
             for node in ast.walk(function) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "render_records"]
    assert len(calls) >= 2, "the board's frame and analysis_frame both render"
    bypass = sorted(name for name, call in calls if not _forges(call))
    assert not bypass, f"these board frames show the placeholder plants: {bypass}"


def test_mask_metrics_empty_solid_and_perforated() -> None:
    empty = np.zeros((6, 8), dtype=bool)
    assert fc.mask_metrics(empty) == {"area_px": 0, "holes": 0, "extent": None}

    solid = np.zeros((10, 12), dtype=bool)
    solid[2:7, 3:10] = True
    result = fc.mask_metrics(solid)
    assert result["area_px"] == 35
    assert result["holes"] == 0
    assert result["extent"] == {
        "x_min": 3,
        "y_min": 2,
        "x_max": 9,
        "y_max": 6,
        "width": 7,
        "height": 5,
    }
    full = np.ones((4, 4), dtype=bool)
    assert fc.mask_metrics(full)["area_px"] == 16
    assert fc.mask_metrics(full)["holes"] == 0
    assert fc.mask_metrics(full)["extent"]["width"] == 4

    perforated = np.zeros((12, 12), dtype=bool)
    perforated[2:10, 2:10] = True
    perforated[4:7, 4:7] = False
    result = fc.mask_metrics(perforated)
    assert result["area_px"] == 55
    assert result["holes"] == 1
    assert result["extent"]["width"] == 8 and result["extent"]["height"] == 8
    perforated[8, 8] = False
    assert fc.mask_metrics(perforated)["holes"] == 2
    # A notch open to the border is background, not an inner hole.
    notch = np.zeros((6, 6), dtype=bool)
    notch[1:5, 1:5] = True
    notch[1:3, 2] = False
    assert fc.mask_metrics(notch)["holes"] == 0


def _diamond_parts() -> list[SimpleNamespace]:
    positions = np.array(
        [
            [0, 0, 0], [1, 0, 5], [0, 0, 10], [-1, 0, 5],
            [10, 0, 0], [11, 0, 3], [10, 0, 6], [9, 0, 3],
        ],
        dtype=np.float32,
    )
    indices = np.array(
        [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=np.uint32
    )
    mesh = SimpleNamespace(
        positions=positions,
        indices=indices,
        vertex_count=len(positions),
        triangle_count=len(indices),
    )
    return [SimpleNamespace(name="wood", mesh=mesh), SimpleNamespace(name="foliage", mesh=mesh)]


def test_leaf_chords_require_explicit_layout_or_landmarks() -> None:
    parts = _diamond_parts()
    foliage = parts[1].mesh
    assert fc.diamond_quad_indices_match(foliage)
    result = fc.foliage_leaf_chords(parts, layout=fc.DIAMOND_QUAD_LAYOUT)
    assert result["measured"] is True
    assert result["count"] == 2
    assert result["median_cm"] == pytest.approx(8.0)
    assert result["min_cm"] == pytest.approx(6.0)
    assert result["max_cm"] == pytest.approx(10.0)

    with pytest.raises(ValueError, match="explicit layout or emitter-provided landmarks"):
        fc.foliage_leaf_chords(parts)
    with pytest.raises(ValueError, match="explicit layout or emitter-provided landmarks"):
        fc.foliage_leaf_chords(parts, layout="some-other-layout")

    non_diamond = SimpleNamespace(
        positions=foliage.positions,
        indices=np.array([[0, 1, 3], [0, 3, 2], [4, 5, 7], [4, 7, 6]], dtype=np.uint32),
        vertex_count=foliage.vertex_count,
        triangle_count=foliage.triangle_count,
    )
    other = [SimpleNamespace(name="foliage", mesh=non_diamond)]
    assert not fc.diamond_quad_indices_match(non_diamond)
    with pytest.raises(ValueError, match="explicit layout or emitter-provided landmarks"):
        fc.foliage_leaf_chords(other, layout=fc.DIAMOND_QUAD_LAYOUT)
    with pytest.raises(ValueError, match="explicit layout or emitter-provided landmarks"):
        fc.foliage_leaf_chords(other)

    landmarks = {"foliage": ([0, 4], [2, 6])}
    explicit = fc.foliage_leaf_chords(other, landmarks=landmarks)
    assert explicit["measured"] is True
    assert explicit["layout"] == "emitter-landmarks"
    assert explicit["median_cm"] == pytest.approx(8.0)


def _shot_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "item_id": "species/oak",
        "date": "2026-06-21",
        "build_date": "2026-06-21",
        "actual_lod": 0,
        "forged_plants": 1,
        "mask": {"area_px": 100, "holes": 2, "extent": {"width": 10, "height": 10}},
    }
    row.update(overrides)
    return row


def test_shot_validation_fails_missing_plant_mismatched_date_and_zero_forge() -> None:
    row = _shot_row()
    fc.validate_shot_rows([row], expected_ids=["species/oak"], expected_date="2026-06-21")
    with pytest.raises(ValueError, match="missing plant"):
        fc.validate_shot_rows([], expected_ids=["species/oak"], expected_date="2026-06-21")
    with pytest.raises(ValueError, match="mismatched date"):
        fc.validate_shot_rows(
            [_shot_row(date="2026-12-21")],
            expected_ids=["species/oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="mismatched date"):
        fc.validate_shot_rows(
            [_shot_row(build_date="2026-12-21")],
            expected_ids=["species/oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="missing plant"):
        fc.validate_shot_rows(
            [_shot_row(forged_plants=0)],
            expected_ids=["species/oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="missing plant"):
        fc.validate_shot_rows(
            [_shot_row(mask={"area_px": 0, "holes": 0, "extent": None})],
            expected_ids=["species/oak"],
            expected_date="2026-06-21",
        )


def _sweep(levels: list[int], *, plant_ids: list[str] | None = None,
           date_text: str = "2026-06-21") -> dict[str, Any]:
    ids = list(plant_ids if plant_ids is not None else ["oak"])
    return {
        "plant_ids": ids,
        "target_id": "oak",
        "date": date_text,
        "build_date": date_text,
        "steps": [
            {
                "frame": index,
                "target_lod": level,
                "applied_levels": {"oak": level} if "oak" in ids else {},
            }
            for index, level in enumerate(levels)
        ],
    }


def test_live_sweep_validation_fails_stuck_at_lod0_missing_plant_and_mismatched_date() -> None:
    fc.validate_live_sweep(
        _sweep([0, 1, 2, 1, 0]),
        expected_ids=["oak"],
        expected_date="2026-06-21",
    )
    with pytest.raises(ValueError, match="stuck at LOD0"):
        fc.validate_live_sweep(
            _sweep([0, 0, 0, 0]),
            expected_ids=["oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="never reached LOD"):
        fc.validate_live_sweep(
            _sweep([0, 1, 0]),
            expected_ids=["oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="did not return"):
        fc.validate_live_sweep(
            _sweep([0, 1, 2, 1]),
            expected_ids=["oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="missing plant"):
        fc.validate_live_sweep(
            _sweep([0, 1, 2, 1, 0], plant_ids=[]),
            expected_ids=["oak"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="missing plant"):
        fc.validate_live_sweep(
            _sweep([0, 1, 2, 1, 0], plant_ids=["oak", "birch"]),
            expected_ids=["oak", "birch"],
            expected_date="2026-06-21",
        )
    with pytest.raises(ValueError, match="mismatched date"):
        fc.validate_live_sweep(
            _sweep([0, 1, 2, 1, 0], date_text="2026-12-21"),
            expected_ids=["oak"],
            expected_date="2026-06-21",
        )


def test_digest_groups_compare_only_like_size_seed_and_lod() -> None:
    rows = [
        {"recipe": "species/a", "archetype": "rosette", "height_cm": 80,
         "radius_cm": 40, "seed": 303, "lod": 0, "foliage_position_digest": "d1"},
        {"recipe": "species/b", "archetype": "rosette", "height_cm": 80,
         "radius_cm": 40, "seed": 303, "lod": 0, "foliage_position_digest": "d1"},
        {"recipe": "species/a", "archetype": "rosette", "height_cm": 80,
         "radius_cm": 40, "seed": 7, "lod": 0, "foliage_position_digest": "d1"},
        {"recipe": "species/a", "archetype": "rosette", "height_cm": 80,
         "radius_cm": 40, "seed": 303, "lod": 1, "foliage_position_digest": "d2"},
    ]
    comparisons = fc.digest_groups_by_comparison(rows)
    assert len(comparisons) == 3
    same = fc.find_digest_comparison(
        comparisons, archetype="rosette", height_cm=80, radius_cm=40, seed=303, lod=0
    )
    assert same["recipes"] == 2 and same["distinct_foliage_position_digests"] == 1
    other_seed = fc.find_digest_comparison(
        comparisons, archetype="rosette", height_cm=80, radius_cm=40, seed=7, lod=0
    )
    assert other_seed["recipes"] == 1
    assert same["digests"] != {} and same["digests"]["d1"] == ["species/a", "species/b"]


def test_cost_table_marks_unknown_hardware_untested() -> None:
    measured = fc.measured_cost_row(
        hardware="test gpu",
        driver="Direct3D11",
        size="960x540",
        wind="running",
        ao="on",
        cold_creation_p50_ms=1.0,
        cold_creation_p90_ms=2.0,
        warm_lookup_median_ms=0.1,
        edit_p95_ms=3.0,
        presentation_gap_p50_ms=4.0,
        presentation_gap_p95_ms=5.0,
        peak_resident_mesh_bytes=1024,
        swap_count=2,
    )
    untested = fc.untested_cost_row("low-power laptop")
    assert set(fc.COST_TABLE_COLUMNS) <= set(measured)
    assert measured["status"] == "measured" and measured["peak_resident_mesh_bytes"] == 1024
    assert untested["status"] == "untested" and untested["hardware"] == "low-power laptop"
    for column in fc.COST_TABLE_COLUMNS:
        if column not in {"hardware", "status", "driver", "size", "wind", "ao", "note"}:
            assert untested[column] is None, column


def test_shot_cameras_are_fixed_by_nominal_size_and_crop_inside_frame() -> None:
    from scripts import render_plant_forge_shots as shots

    size = (640, 480)
    margin = 0.08 * size[0]
    for view in shots.VIEWS:
        first = shots.fit_camera(view, 420.0, 180.0, size)
        again = shots.fit_camera(view, 420.0, 180.0, size)
        assert first == again
        bbox = first["nominal_bbox_px"]
        if view != "above":
            assert bbox[0] >= margin - 1e-6 and bbox[1] >= 0.08 * size[1] - 1e-6
            assert bbox[2] <= size[0] - margin + 1e-6
            assert bbox[3] <= size[1] - 0.08 * size[1] + 1e-6
        crop = first["crop_box"]
        assert 0 <= crop[0] < crop[2] <= size[0]
        assert 0 <= crop[1] < crop[3] <= size[1]
        assert crop[2] - crop[0] >= 8 and crop[3] - crop[1] >= 8
    assert len(shots.parse_recipes("all")) == 128
    paths = [
        shots.fit_camera("path", h, r, size)
        for h, r in ((80.0, 40.0), (950.0, 260.0))
    ]
    assert paths[0] != paths[1]


def test_benchmark_pair_ratios_and_cost_table_label_untested_hardware() -> None:
    from scripts import benchmark_forge_control as bench

    base = dict.fromkeys(bench.RATIO_METRICS, 10.0)
    candidate = dict.fromkeys(bench.RATIO_METRICS, 20.0)
    ratios = bench._pair_ratios([base, base], [candidate, candidate])
    assert ratios["creation_cold_p50_ms"]["median"] == pytest.approx(2.0)
    assert ratios["peak_resident_mesh_bytes"]["min"] == pytest.approx(2.0)
    summary = {
        "protocol": {"size": [960, 540]},
        "hardware": {
            "processor": "test-cpu",
            "graphics_api": "Direct3D11",
            "qt": "6.12.0",
            "adapter_names": ["test-gpu"],
        },
        "sweeps": {
            "candidate": [{
                "presentation_mode": "readback",
                "wind_strength": 2.5,
                "ao_bias_cm": 1.4,
            }]
        },
    }
    rows = bench._cost_table_rows(summary, candidate, base)
    assert rows[0]["status"] == "measured"
    untested = [row for row in rows if row["status"] == "untested"]
    assert len(untested) >= 3
    assert all("untested" in str(row["hardware"]) for row in untested)
    markdown = bench._cost_table_markdown(rows, fc.COST_TABLE_COLUMNS)
    assert "| low-power laptop" in markdown
    assert "untested" in markdown


@pytest.mark.guard
def test_plant_forge_control_tools_use_production_pipeline_and_fail_closed() -> None:
    root = Path(__file__).resolve().parents[2]
    shots_source = (root / "scripts/render_plant_forge_shots.py").read_text(encoding="utf-8")
    shots_tree = ast.parse(shots_source)
    assert "script_isolation.isolate()" in shots_source
    assert "production_registry()" in shots_source
    assert "validate_shot_rows" in shots_source
    assert '"plant_date": day' in shots_source
    direct_forge_calls = [
        node for node in ast.walk(shots_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "forge_scene_plants"
    ]
    assert not direct_forge_calls
    render_calls = [
        node for node in ast.walk(shots_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "render_records"
    ]
    assert len(render_calls) >= 2
    for call in render_calls:
        stars = [kw for kw in call.keywords if kw.arg is None]
        assert stars and ast.unparse(stars[0].value).startswith("_render_args("), call.lineno

    shape_source = (root / "scripts/measure_plant_forge_shape.py").read_text(encoding="utf-8")
    assert "recipe_refs()" in shape_source
    assert "forge_plant(" in shape_source
    assert "foliage_leaf_chords(" in shape_source
    assert "digest_groups_by_comparison(" in shape_source

    live_source = (
        root / "tests/integration/view3d_forge_live_driver.py"
    ).read_text(encoding="utf-8")
    assert "worker.update_camera(" in live_source
    assert "validate_live_sweep(" in live_source
    assert "submit_snapshot(" in live_source and "plan_date=day" in live_source
    assert "mesh_array_bytes" in live_source and "geometry_uploads" in live_source

    bench_source = (root / "scripts/benchmark_forge_control.py").read_text(encoding="utf-8")
    assert "--pairs" in bench_source and "warmup" in bench_source
    assert "untested_cost_row" in bench_source
    assert "min..max across the paired samples" in bench_source
