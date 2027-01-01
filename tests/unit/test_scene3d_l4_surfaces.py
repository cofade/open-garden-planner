"""Surfaces, context and ground detail (Phase 17 L4.2 / L4.5, #388) — Qt-free.

- ``builders.surfaces``: relief on the painted ground — every part a
  ``ground_detail`` part (no shadow, never picked, the item still painted) —
  stones, planks, kerbs and edging per path style, kerbs and decks on a
  terrace or a driveway, a pond's water and coping, a lawn's blades; and what a
  surface the user gave a HEIGHT is (a raised deck, a raised pool, the prism).
- ``core/scene3d/context``: the params one record needs from the others (a
  building's door wall, a lawn's cut-outs and blade share).
- ``MeshPart.ground_detail`` through ``SceneSync`` (no solid), the pick oracle
  (not picked) and the record's ground comparison (no re-bake).
"""

from __future__ import annotations

import dataclasses
import math
from types import SimpleNamespace

import numpy as np
import pyclipper
import pytest

from open_garden_planner.core import shadow_geometry
from open_garden_planner.core.scene3d import (
    Material,
    Mesh,
    MeshPart,
    Paint,
    RecordingSink,
    SceneSync,
    Transform,
    default_builder,
    verify_builder,
)
from open_garden_planner.core.scene3d import (
    context as C,
)
from open_garden_planner.core.scene3d.build import BuilderRegistry
from open_garden_planner.core.scene3d.builders import (
    OBJECT_KINDS,
    SURFACE_KINDS,
    production_registry,
    surfaces,
)
from open_garden_planner.core.scene3d.context import (
    ENCLOSED_KINDS,
    GROUND_COVERING_KINDS,
    MAX_CUTOUTS,
    MAX_PLAN_BLADES,
    POND_CLEARANCE_CM,
    ROUND_PATH_STYLES,
    with_context,
)
from open_garden_planner.core.scene3d.materials import SURFACES
from open_garden_planner.core.scene3d.pick_oracle import pick_scene
from open_garden_planner.core.scene3d.polygon import (
    RegionTooLargeError,
    cw,
    group_rings,
    point_in_ring,
)
from open_garden_planner.core.scene3d.record import BUILD_ONLY_PARAMS, Params
from open_garden_planner.core.shadow_geometry import polyline_round_outline
from tests.unit.scene3d_builder_cases import (
    BENT_PATH,
    CLOSED_PATH,
    HAIRPIN_PATH,
    L_SHAPE,
    ZIGZAG_PATH,
    circle_record,
    distance_to_path,
    line_record,
    polygon_record,
    rectangle,
)

REGISTRY = production_registry()


@pytest.mark.parametrize("size_cm", [0.1, 0.5, 1.0, 2.0, 3.0])
@pytest.mark.parametrize("height_cm", [0.1, 0.5, 1.0, 30.0])
def test_tiny_raised_ponds_are_valid_prisms(size_cm, height_cm) -> None:
    record = polygon_record("POND_POOL", rectangle(size_cm, size_cm), height_cm)
    parts = verify_builder(REGISTRY.builder_for("POND_POOL"), record, plan_margin_cm=10.0)
    assert parts
    assert max(float(part.mesh.positions[:, 2].max()) for part in parts) == pytest.approx(height_cm)


def test_moss_is_a_low_dense_cushion_and_sand_is_raked() -> None:
    """#960: the Japanese garden's moss and raked-sand court have looks of their own,
    moss gets MOSS_BLADES_PER_M2 through with_context, and hostile comb sand is capped."""
    lawn = polygon_record("LAWN", rectangle(400.0, 300.0), None,
                          params={"surface_pattern": "MOSS"})
    records = {lawn.item_id: lawn}
    with_context(records)
    # 12 m² at 1800/m² = 21,600 (clamped by MAX_BLADES), well above regular 220/m² (2,640)
    assert records[lawn.item_id].params["lawn_blades"] > int(surfaces.BLADES_PER_M2 * 12.0) * 3
    blades = REGISTRY.build(records[lawn.item_id])
    assert len(blades) == 1 and blades[0].name == surfaces.LAWN_BLADES
    assert float(blades[0].mesh.positions[:, 2].max()) <= surfaces.MOSS_BLADE_CM * 1.3 + 0.31

    zen = polygon_record("TERRACE_PATIO", rectangle(600.0, 420.0), None,
                         params={"surface_pattern": "SAND"})
    parts = REGISTRY.build(zen)
    ridges = [part for part in parts if part.name == "raked_sand"]
    assert ridges and ridges[0].ground_detail and ridges[0].casts_shadow is False
    assert float(ridges[0].mesh.positions[:, 2].max()) <= surfaces.RAKED_SAND_HEIGHT_CM + 1e-4
    assert len(ridges[0].mesh.positions) > 200

    # Hostile comb polygon: stays under MAX_RELIEF_VERTICES but exceeds MAX_RAKED_RIDGES.
    # The ridges run along the pattern's texture-v axis (local y, #1333), so the comb's
    # teeth lie across that axis.
    teeth = 60
    comb = [(0.0, 0.0), (teeth * 20.0, 0.0)]
    for i in range(teeth - 1, -1, -1):
        x = i * 20.0
        comb.extend([(x + 15.0, 1200.0), (x + 5.0, 1200.0), (x + 5.0, 20.0), (x, 20.0)])
    comb = [(y, x) for x, y in comb]
    hostile = polygon_record("TERRACE_PATIO", tuple(comb), None, params={"surface_pattern": "SAND"})
    assert REGISTRY.build(hostile) == ()


def test_a_raked_court_does_not_draw_a_ridge_across_an_island_above_it() -> None:
    """#960 review round 2: the SAND court's cut-outs split the ridge rows, so no beam
    crosses a moss island painted above it (the board's tan bands)."""
    court = polygon_record("TERRACE_PATIO", rectangle(600.0, 420.0), None,
                           params={"surface_pattern": "SAND"}, item_id="court")
    island = dataclasses.replace(
        polygon_record("LAWN", rectangle(100.0, 100.0), None,
                       params={"surface_pattern": "MOSS"}, item_id="island"),
        material=Material("LAWN", (200, 180, 140, 255), paint=Paint()))
    records = {court.item_id: court, island.item_id: island}
    with_context(records)
    assert records[court.item_id].params.get("lawn_cutouts")
    beams = surfaces._raked_sand(records[court.item_id])
    assert beams
    for beam in beams:
        x0, x1 = float(beam.positions[:, 0].min()), float(beam.positions[:, 0].max())
        y0, y1 = float(beam.positions[:, 1].min()), float(beam.positions[:, 1].max())
        # The island is x/y in [-50, 50]; a beam may be beside it, never through it.
        assert not (y0 < 50.0 and y1 > -50.0 and x0 < 50.0 and x1 > -50.0), (
            x0, x1, y0, y1)


def test_a_stepping_stone_paths_painted_stone_is_cut_out_of_the_rake() -> None:
    """#998: the canvas paints a stepping stone centred on the path's end, so its
    picture reaches 0.4 widths (22 cm at 55 cm) beyond the footprint. The court's
    cut-out covers that painted stone, so no ridge is drawn across it."""
    width = 55.0
    court = polygon_record("TERRACE_PATIO", rectangle(600.0, 420.0), None,
                           params={"surface_pattern": "SAND"}, item_id="court")
    path = dataclasses.replace(
        line_record("PATH", ((0.0, 0.0), (250.0, 0.0)), None, width=width,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {court.item_id: court, path.item_id: path}
    with_context(records)
    rings = records[court.item_id].params.get("lawn_cutouts", ())
    half_along = 0.4 * width   # a stone is 0.8 widths long, centred on the walk
    half_across = 0.3 * width  # and 0.6 widths across
    walked = surfaces.walk_path(np.asarray(path.path, dtype=float), width * 1.8)[0]
    # One cut-out per painted stone, not one corridor through the court.
    assert len(rings) == len(walked)
    assert any(point_in_ring(-half_along, 0.0, ring) for ring in rings), (
        "the cut-out stops at the path footprint, not at the painted stone")
    beams = surfaces._raked_sand(records[court.item_id])
    assert beams
    # The painted stone is a rounded rectangle (radius 2 cm): compare against its
    # straight-sided core, not the corner the ridge's own 2.4 cm width may graze.
    core_along, core_across = half_along - 2.0, half_across - 2.0
    for beam in beams:
        x0, x1 = float(beam.positions[:, 0].min()), float(beam.positions[:, 0].max())
        y0, y1 = float(beam.positions[:, 1].min()), float(beam.positions[:, 1].max())
        assert not (y0 < core_across and y1 > -core_across
                    and x0 < core_along and x1 > -core_along), (
            "a ridge crosses the painted stone", x0, x1, y0, y1)
    # And the rake still runs between two stones: the corridor is not cut out.
    assert any(x0 > 0.0 and x1 < 80.0 for x0, x1, *_ in (
        (float(beam.positions[:, 0].min()), float(beam.positions[:, 0].max()))
        for beam in beams)), "the whole stepping-stone corridor is cut out"


def test_a_long_stepping_stone_path_still_cuts_the_stones_on_a_small_bed() -> None:
    """2nd review of #1046: a candidate's rings are filtered against the target BEFORE
    the MAX_CUTOUTS cap. A 40.4 m stepping-stone path contributes 113 stones, and the
    three that lie on a small mulch bed used to be dropped as the 97th-113th largest,
    so chips were laid where the stones are painted."""
    bed = at(polygon_record("MULCH", rectangle(200.0, 200.0), None, item_id="bed",
                            params={"seed": "bed", "surface_pattern": "MULCH"}), 4040.0, 0.0)
    path = dataclasses.replace(
        line_record("PATH", ((0.0, 0.0), (4040.0, 0.0)), None, width=20.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"bed": bed, "steps": path}
    with_context(records)
    rings = records["bed"].params.get("lawn_cutouts", ())
    assert rings
    # the params are in the bed's own frame; its centre is local (0, 0), so the stone
    # painted over the centre must be one of the kept cut-outs
    assert any(min(x for x, _y in ring) <= 0.0 <= max(x for x, _y in ring) for ring in rings), (
        "the stones painted on the bed fell outside MAX_CUTOUTS")


def test_a_stone_path_crossing_a_rotated_strip_keeps_the_stones_on_it() -> None:
    """3rd review of #1046: the per-ring filter runs in the TARGET's frame. A rotated
    strip's scene box is loose, so a path across its upper end admitted every stone
    inside that box and the cap kept the first 96, missing the 162nd at the crossing."""
    bed = at(polygon_record("MULCH", rectangle(200.0, 8000.0), None, item_id="bed",
                            params={"seed": "bed", "surface_pattern": "MULCH"}),
             2000.0, 2000.0, rotation=45.0)
    path = dataclasses.replace(
        line_record("PATH", ((5000.0, 4828.0), (-5000.0, 4828.0)), None, width=20.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"bed": bed, "steps": path}
    with_context(records)
    rings = records["bed"].params.get("lawn_cutouts", ())
    # the strip's upper end is local (0, 4000) and scene (-828, 4828)
    assert any(point_in_ring(0.0, 4000.0, ring) for ring in rings), (
        "the stone at the strip's upper end fell outside MAX_CUTOUTS")


def test_one_oversized_ring_does_not_discard_the_masks_after_it() -> None:
    """3rd review of #1046: a ring larger than the whole vertex budget used to break the
    keep loop, so a four-vertex lawn painted over a mulch bed kept nothing."""
    count = C.MAX_CUTOUT_VERTICES + 1
    huge = tuple((2000.0 * np.cos(2 * np.pi * k / count), 2000.0 * np.sin(2 * np.pi * k / count))
                 for k in range(count))
    bed = polygon_record("MULCH", rectangle(400.0, 400.0), None, item_id="bed",
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    big = painted(polygon_record("TERRACE_PATIO", huge, None, item_id="big"))
    small = painted(polygon_record("LAWN", rectangle(100.0, 100.0), None, item_id="small"))
    records = {"bed": bed, "big": big, "small": small}
    with_context(records)
    cuts = records["bed"].params.get("lawn_cutouts", ())
    assert any(len(ring) == 4 for ring in cuts), "the small mask was discarded"
    assert all(len(ring) <= C.MAX_CUTOUT_VERTICES for ring in cuts)


def test_a_raised_stepping_stone_path_cuts_its_footprint_not_its_stones() -> None:
    """3rd review of #1046: a raised stepping-stone path is built as the continuous
    prism, so a lawn under it must be cut by the whole footprint, not by stone masks."""
    flat = line_record("PATH", ((0.0, 0.0), (1000.0, 0.0)), None, width=20.0,
                       style="STEPPING_STONES", item_id="steps")
    raised = dataclasses.replace(flat, height_cm=5.0)
    assert len(C._cutout_rings(flat)) > 20
    (corridor,) = C._cutout_rings(raised)
    assert point_in_ring(500.0, 0.0, corridor)


def test_a_concave_mulch_entrance_that_closes_when_grown_keeps_its_courtyard() -> None:
    """3rd review of #1046: growing a C-shaped bed by 6.4 cm closes a 10 cm entrance and
    returns an outer PLUS a hole; keyholing each contour on its own cleared the whole
    (unpainted) courtyard. The grown outlines and holes are one region."""
    c_shape = (
        (0.0, 0.0), (300.0, 0.0), (300.0, 300.0), (0.0, 300.0),
        (0.0, 155.0), (100.0, 155.0), (100.0, 200.0), (200.0, 200.0),
        (200.0, 100.0), (100.0, 100.0), (100.0, 145.0), (0.0, 145.0),
    )
    bed = polygon_record("MULCH", c_shape, None, item_id="bed",
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    masks = C._cutout_rings(bed)
    assert masks
    assert not any(point_in_ring(150.0, 150.0, mask) for mask in masks), (
        "the courtyard is masked although no mulch lies there")
    assert any(point_in_ring(50.0, 50.0, mask) for mask in masks)


def test_stones_in_a_u_bed_s_courtyard_do_not_take_the_arm_s_mask_slots() -> None:
    """4th review of #1046: a concave bed's courtyard is inside its scene box but
    outside its outline. 200 stones run down the courtyard before crossing the bottom
    arm; without the exact outline test the first 96 (all in the courtyard) took the
    cap and the stones on the arm were dropped."""
    u_shape = ((0.0, 0.0), (300.0, 0.0), (300.0, 8000.0), (200.0, 8000.0),
               (200.0, 100.0), (100.0, 100.0), (100.0, 8000.0), (0.0, 8000.0))
    bed = polygon_record("MULCH", u_shape, None, item_id="bed",
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    path = dataclasses.replace(
        line_record("PATH", ((150.0, 7900.0), (150.0, -1000.0)), None, width=20.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"bed": bed, "steps": path}
    with_context(records)
    rings = records["bed"].params.get("lawn_cutouts", ())
    assert any(point_in_ring(150.0, 50.0, ring) for ring in rings), (
        "the stones on the bed's bottom arm fell outside MAX_CUTOUTS")


def test_a_raised_gravel_path_ends_where_its_prism_ends() -> None:
    """4th review of #1046: a raised gravel path is the butt-ended prism, so its
    cut-out must not use the flat painter's round end caps (40 cm past each end at
    an 80 cm width) — and it must still cut the prism's own ground."""
    flat = line_record("PATH", ((0.0, 0.0), (1000.0, 0.0)), None, width=80.0,
                       style="GRAVEL_PATH", item_id="steps")
    raised = dataclasses.replace(flat, height_cm=5.0)
    assert any(min(x for x, _y in ring) < -0.5 for ring in C._cutout_rings(flat))
    raised_rings = C._cutout_rings(raised)
    assert raised_rings
    assert all(min(x for x, _y in ring) >= -0.5 for ring in raised_rings)
    assert any(point_in_ring(500.0, 0.0, ring) for ring in raised_rings)


def test_a_ring_inside_a_target_hole_does_not_meet_its_ground() -> None:
    """4th review of #1046: a hole is not painted, so a ring wholly inside it is not a
    cut-out — otherwise 96 stones in a pond hole could take the cap from the stones on
    the bed itself."""
    outer = ((0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0))
    hole = cw(((20.0, 20.0), (80.0, 20.0), (80.0, 80.0), (20.0, 80.0)))
    region = [(outer, (hole,))]
    inside_hole = [(50.0, 50.0), (55.0, 50.0), (55.0, 55.0), (50.0, 55.0)]
    on_the_bed = [(10.0, 50.0), (15.0, 50.0), (15.0, 55.0), (10.0, 55.0)]
    containing = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert not C._ring_meets_regions(inside_hole, region)
    assert C._ring_meets_regions(on_the_bed, region)
    assert C._ring_meets_regions(containing, region)


def test_a_stone_path_below_the_relief_width_cuts_nothing_of_a_low_lawn() -> None:
    """4th review of #1046: the builder lays no stones on a path narrower than
    ``MIN_RELIEF_WIDTH_CM``, so a low raised lawn must not be cut by a stone that
    does not exist (the 2D pattern only)."""
    lawn = polygon_record("LAWN", rectangle(3000.0, 400.0), 1.0, item_id="lawn")
    path = dataclasses.replace(
        line_record("PATH", ((0.0, 0.0), (2000.0, 0.0)), None, width=19.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"lawn": lawn, "steps": path}
    with_context(records)
    assert not records["lawn"].params.get("lawn_cutouts")


def test_a_low_raised_lawn_is_cut_by_a_flat_stone_path_s_stones() -> None:
    """4th review of #1046: a flat stepping stone stands up to 4 cm above the ground,
    so a 2 cm raised lawn grows no blades through it - the stones are masks, not a
    corridor."""
    lawn = polygon_record("LAWN", rectangle(3000.0, 400.0), 2.0, item_id="lawn")
    path = dataclasses.replace(
        line_record("PATH", ((0.0, 0.0), (2000.0, 0.0)), None, width=50.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"lawn": lawn, "steps": path}
    with_context(records)
    cuts = records["lawn"].params.get("lawn_cutouts", ())
    assert len(cuts) > 1, "the stones were replaced by one corridor"
    assert any(point_in_ring(990.0, 0.0, ring) for ring in cuts)
    assert not any(point_in_ring(1035.0, 0.0, ring) for ring in cuts), (
        "a gap between two stones was cut out")


def test_the_box_fallback_never_ranks_a_set_it_could_not_filter(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """5th review of #1046: once the exact filter's budget is spent, the box fallback
    can admit courtyard stones. If that set is bigger than the cap, ranking it would
    evict the stones on the lawn, so the target gets no optional relief at all."""
    monkeypatch.setattr(C, "MAX_CUTOUT_FILTER_WORK", 10)
    u_shape = ((0.0, 0.0), (300.0, 0.0), (300.0, 8000.0), (200.0, 8000.0),
               (200.0, 100.0), (100.0, 100.0), (100.0, 8000.0), (0.0, 8000.0))
    lawn = polygon_record("LAWN", u_shape, None, item_id="lawn")
    path = dataclasses.replace(
        line_record("PATH", ((150.0, 7900.0), (150.0, -1000.0)), None, width=20.0,
                    style="STEPPING_STONES", item_id="steps"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {"lawn": lawn, "steps": path}
    with_context(records)
    assert not records["lawn"].params.get("lawn_cutouts")
    assert records["lawn"].params.get("lawn_blades") == 0, (
        "no blades may show through a cover the budget could not mask")


def test_a_cover_crossing_a_u_shaped_hole_is_still_a_cut_out() -> None:
    """5th review of #1046: all four corners of a cover can lie in the two arms of a
    U-shaped pond hole while its body crosses the painted peninsula. The even-odd
    region clip sees the peninsula; a per-vertex hole test called it a miss."""
    bed = polygon_record("MULCH", rectangle(400.0, 400.0), None, item_id="bed",
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    u_hole = cw(((-50.0, -100.0), (50.0, -100.0), (50.0, 100.0), (30.0, 100.0),
                 (30.0, -80.0), (-30.0, -80.0), (-30.0, 100.0), (-50.0, 100.0)))
    bed = dataclasses.replace(bed, holes=((u_hole,),))
    cover = at(painted(polygon_record("TERRACE_PATIO", rectangle(80.0, 20.0), None,
                                      item_id="cover")), 0.0, 55.0)
    records = {"bed": bed, "cover": cover}
    with_context(records)
    cuts = records["bed"].params.get("lawn_cutouts", ())
    assert any(point_in_ring(0.0, 55.0, ring) for ring in cuts), (
        "the cover over the painted peninsula was dropped")


def test_a_cover_in_a_c_shaped_bed_s_courtyard_is_not_its_cut_out() -> None:
    """5th review of #1046: the target's own grown hole (the courtyard of a C-shaped
    bed whose entrance closes at 6.4 cm) must be built by the context pass, not just by
    ``_cutout_rings``."""
    c_shape = (
        (0.0, 0.0), (300.0, 0.0), (300.0, 300.0), (0.0, 300.0),
        (0.0, 155.0), (100.0, 155.0), (100.0, 200.0), (200.0, 200.0),
        (200.0, 100.0), (100.0, 100.0), (100.0, 145.0), (0.0, 145.0),
    )
    bed = polygon_record("MULCH", c_shape, None, item_id="bed",
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    court = at(painted(polygon_record("TERRACE_PATIO", rectangle(60.0, 60.0), None,
                                      item_id="court")), 150.0, 150.0)
    crossing = at(painted(polygon_record("TERRACE_PATIO", rectangle(100.0, 100.0), None,
                                         item_id="cross")), 50.0, 50.0)
    records = {"bed": bed, "court": court, "cross": crossing}
    with_context(records)
    cuts = records["bed"].params.get("lawn_cutouts", ())
    assert cuts
    assert not any(point_in_ring(150.0, 150.0, ring) for ring in cuts)
    assert any(point_in_ring(50.0, 50.0, ring) for ring in cuts)


def test_a_chip_bed_and_a_raised_lawn_declare_the_cutout_context() -> None:
    """3rd review of #1046: both consume ``lawn_cutouts``, so the sync controller holds
    their rebuild to its throttle instead of rebuilding at every drag step. Whether a
    key may actually be held is ``sync_controller.holdable_context``'s decision."""
    bed = polygon_record("MULCH", rectangle(400.0, 400.0), None,
                         params={"seed": "bed", "surface_pattern": "MULCH"})
    assert C.PARAM_LAWN_CUTOUTS in C.context_params_for(bed)
    assert C.PARAM_LAWN_BLADES not in C.context_params_for(bed)
    raised = polygon_record("LAWN", rectangle(400.0, 400.0), 2.0)
    assert C.PARAM_LAWN_CUTOUTS in C.context_params_for(raised)
    assert C.PARAM_LAWN_BLADES not in C.context_params_for(raised)
    flat = polygon_record("LAWN", rectangle(400.0, 400.0), None)
    assert {C.PARAM_LAWN_CUTOUTS, C.PARAM_LAWN_BLADES} <= C.context_params_for(flat)



def test_a_closed_stepping_stone_loop_cuts_its_stones_not_its_ring() -> None:
    """#998: a closed stepping-stone loop is not a continuous surface either. Each
    painted stone is cut out; the ground between stones stays raked and grassed."""
    court = polygon_record("TERRACE_PATIO", rectangle(1000.0, 800.0), None,
                           params={"surface_pattern": "SAND"}, item_id="court")
    path = dataclasses.replace(
        line_record("PATH", CLOSED_PATH, None, width=55.0, style="STEPPING_STONES",
                    item_id="loop"),
        material=Material("PATH", (200, 180, 140, 255), paint=Paint()))
    records = {court.item_id: court, path.item_id: path}
    with_context(records)
    rings = records[court.item_id].params.get("lawn_cutouts", ())
    line = np.asarray(CLOSED_PATH[:-1], dtype=float)
    walked = surfaces.walk_path(np.concatenate([line, line[:1]]), 55.0 * 1.8)[0]
    assert len(rings) == len(walked)
    between = (walked[0] + walked[1]) / 2.0
    assert not any(point_in_ring(float(between[0]), float(between[1]), ring) for ring in rings), (
        "the loop's whole stroke is cut out, not its stones")


def test_batched_lawn_mask_matches_even_odd_at_edges_holes_and_self_crossings() -> None:
    rng = np.random.default_rng(607)
    points = np.concatenate([rng.uniform(-200, 200, (2000, 2)),
                             np.array([[0, 0], [100, 0], [0, 100], [100, 100]])])
    rings = [rectangle(200, 200), L_SHAPE,
             ((0, 0), (100, 100), (0, 100), (100, 0)),
             ((-100, -100), (100, -100), (100, 100), (-100, 100), (-100, -100),
              (-50, -50), (-50, 50), (50, 50), (50, -50), (-50, -50), (-100, -100))]
    for ring in rings:
        expected = []
        for x, y in points:
            inside = False
            for (x1, y1), (x2, y2) in zip(ring, (*ring[1:], ring[0]), strict=True):
                if (y1 > y) != (y2 > y) and x < x1 + (y-y1)*(x2-x1)/(y2-y1):
                    inside = not inside
            expected.append(inside)
        assert np.array_equal(surfaces._inside(points, np.array(ring)), expected)


def test_zero_lawn_share_never_synthesizes_a_sward(monkeypatch) -> None:
    def forbidden(*args):
        pytest.fail("Low/Medium must not synthesize lawn blades")

    monkeypatch.setattr(surfaces, "_sward", forbidden)
    record = polygon_record("LAWN", rectangle(2000.0, 2000.0), None, params={"lawn_blades": 0})
    assert REGISTRY.build(record) == ()


def test_long_lawn_ring_uses_the_same_even_odd_mask_as_a_dense_circle() -> None:
    theta = np.linspace(0.0, 2.0 * np.pi, 2048, endpoint=False)
    ring = np.stack([100.0 * np.cos(theta), 100.0 * np.sin(theta)], axis=1)
    points = np.random.default_rng(607).uniform(-110, 110, (2048, 2))
    radius = np.linalg.norm(points, axis=1)
    away_from_edge = np.abs(radius - 100.0) > 0.01
    assert np.array_equal(surfaces._inside(points[away_from_edge], ring), radius[away_from_edge] < 100.0)
PATH_STYLES = ["STEPPING_STONES", "WOODEN_BOARDWALK", "PAVED_PATH", "GRAVEL_PATH", "DIRT_PATH", None]


def test_the_surface_kinds() -> None:
    assert {"PATH", "TERRACE_PATIO", "DRIVEWAY", "POND_POOL", "LAWN",
            "GENERIC_POLYGON", "MULCH"} == SURFACE_KINDS


# ── paths ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("style", PATH_STYLES)
@pytest.mark.parametrize("path", [BENT_PATH, CLOSED_PATH, HAIRPIN_PATH, ZIGZAG_PATH],
                         ids=["bent", "closed", "hairpin", "zigzag"])
@pytest.mark.parametrize("width", [60.0, 100.0, 8.0])
def test_a_path_s_relief_is_ground_detail_on_its_footprint(style, path, width) -> None:
    record = line_record("PATH", path, None, width=width, style=style)
    # A stepping stone is centred on the 2D painter's walk, so an end stone stands
    # 0.4 widths beyond the stroke; every other relief stays within 10 cm (#998).
    margin = 0.5 * width + 1.0 if style == "STEPPING_STONES" else 10.0
    parts = verify_builder(REGISTRY.builder_for("PATH"), record, plan_margin_cm=margin)
    assert all(part.ground_detail and not part.casts_shadow and part.tinted for part in parts)
    if style in (None, "DIRT_PATH") or width < surfaces.MIN_RELIEF_WIDTH_CM:
        assert parts == ()  # flat, or a 2D pattern rather than a path one walks on
    else:
        assert parts
        assert float(max(part.mesh.positions[:, 2].max() for part in parts)) <= surfaces.BOARD_TOP_CM


def reach_outside(record) -> float:
    """How far any relief of ``record`` lies outside its ground (the regions less
    their holes), in plan cm — per vertex and per triangle, which ``verify_builder``'s
    area check is not (3D review of #388: a boardwalk 15 cm, a gravel edging 18.6 cm
    past the path)."""
    regions = record.regions
    if record.kind == "PATH" and record.params.get("path_style") == "GRAVEL_PATH":
        # The caster's nominal square/butt footprint is not the painted ground.
        # Round caps extend half a width beyond it. This analytical comparison
        # is independently pinned against Qt's stroke in test_gravel_rim_relief.
        regions = group_rings([tuple(ring) for ring in polyline_round_outline(
            record.path, record.path_width_cm,
            arc_tolerance_cm=surfaces.GRAVEL_ARC_TOLERANCE_CM)])
    parts = REGISTRY.build(record)
    if not parts:
        return 0.0
    samples = []
    for part in parts:  # every vertex, and every triangle's edge midpoints and centre: a
        # face may span a notch whose corners both lie on the outline
        corners = part.mesh.positions[:, :2].astype(np.float64)[part.mesh.indices.astype(np.int64)]
        samples += [corners.reshape(-1, 2), corners.mean(axis=1),
                    (corners + np.roll(corners, -1, axis=1)).reshape(-1, 2) / 2.0]
    points = np.concatenate(samples)
    inside = np.zeros(len(points), dtype=bool)
    for outer, holes in regions:
        here = surfaces._inside(points, np.asarray(outer, dtype=np.float64))
        for hole in holes:
            here &= ~surfaces._inside(points, np.asarray(hole, dtype=np.float64))
        inside |= here
    if inside.all():
        return 0.0
    rest = points[~inside]
    rings = [ring for outer, holes in regions for ring in (outer, *holes)]
    return float(np.min([distance_to_path(rest, ring, closed=True) for ring in rings], axis=0).max())


@pytest.mark.parametrize("style", PATH_STYLES[:4])
@pytest.mark.parametrize("path", [BENT_PATH, CLOSED_PATH, HAIRPIN_PATH, ZIGZAG_PATH],
                         ids=["bent", "closed", "hairpin", "zigzag"])
@pytest.mark.parametrize("width", [40.0, 90.0, 150.0])
def test_no_relief_vertex_lies_more_than_10_cm_past_the_path(style, path, width) -> None:
    record = line_record("PATH", path, None, width=width, style=style)
    # A stepping stone is centred on the painter's walk, so a corner of an end stone
    # is at most half a width (its half-diagonal) past the stroke (#998).
    allowed = 0.05 if style == "GRAVEL_PATH" else (
        0.5 * width + 1.0 if style == "STEPPING_STONES" else 10.0)
    assert reach_outside(record) <= allowed


@pytest.mark.parametrize("kind,params", [("TERRACE_PATIO", {}), ("TERRACE_PATIO", {"surface_pattern": "DECKING"}),
                                         ("DRIVEWAY", {}), ("POND_POOL", {}), ("MULCH", {}),
                                         ("MULCH", {"surface_pattern": "MULCH"})])
@pytest.mark.parametrize("ring", [rectangle(400.0, 300.0), L_SHAPE], ids=["box", "L"])
def test_no_relief_vertex_lies_more_than_10_cm_past_a_surface(kind, params, ring) -> None:
    assert reach_outside(polygon_record(kind, ring, None, params=params)) <= 10.0


def test_the_stones_lie_where_the_2d_painter_draws_them() -> None:
    """``walk_path`` is ``PathStylePaint._walk_path``: a point every ``spacing`` along the
    line, each segment starting where the last one's spacing left off."""
    line = np.array([[0.0, 0.0], [100.0, 0.0], [100.0, 50.0]])
    points, along = surfaces.walk_path(line, 40.0)
    assert np.allclose(points, [[0, 0], [40, 0], [80, 0], [100, 20]])
    assert np.allclose(along, [[1, 0], [1, 0], [1, 0], [0, 1]])
    one = line_record("PATH", ((0.0, 0.0), (50.0, 0.0)), None, width=60.0, style="STEPPING_STONES")
    per_stone = REGISTRY.build(one)[0].mesh.triangle_count
    record = line_record("PATH", ((-500.0, 0.0), (500.0, 0.0)), None, width=60.0, style="STEPPING_STONES")
    (stones,) = REGISTRY.build(record)
    walked = surfaces.walk_path(np.array(record.path), 108.0)[0]
    assert stones.mesh.triangle_count == per_stone * len(walked)  # every stone the 2D plan draws


def test_an_open_end_stone_is_where_the_2d_painter_draws_it() -> None:
    """#998: the 3D stone mirrors the painter's walk, including the first stone centred
    on an open end, half of it beyond the footprint (22 cm at 55 cm wide)."""
    record = line_record("PATH", ((-500.0, 0.0), (500.0, 0.0)), None, width=60.0,
                         style="STEPPING_STONES")
    (stones,) = REGISTRY.build(record)
    east = stones.mesh.positions[:, 0]
    assert float(east.min()) == pytest.approx(-500.0 - 0.4 * 60.0, abs=0.5)
    assert float(east.max()) <= 500.0 + 0.5


def test_every_stone_the_2d_painter_draws_on_a_tight_bend_is_built() -> None:
    one = line_record("PATH", ((0.0, 0.0), (100.0, 0.0)), None, width=100.0, style="STEPPING_STONES")
    per_stone = REGISTRY.build(one)[0].mesh.triangle_count
    record = line_record("PATH", HAIRPIN_PATH, None, width=100.0, style="STEPPING_STONES")
    walked = len(surfaces.walk_path(np.array(record.path), 180.0)[0])
    # The painted stone may stand beyond the stroke at an end or a bend; the cut-out
    # that keeps grass and rake off it is the same walk (context._cutout_rings).
    (stones,) = verify_builder(REGISTRY.builder_for("PATH"), record,
                               plan_margin_cm=0.5 * 100.0 + 1.0)
    assert stones.mesh.triangle_count == per_stone * walked


def test_a_path_kilometres_long_gets_no_relief() -> None:
    record = line_record("PATH", ((-500_000.0, 0.0), (500_000.0, 0.0)), None, width=60.0,
                         style="STEPPING_STONES")
    assert REGISTRY.build(record) == ()


def test_a_path_the_user_gave_a_height_is_the_prism() -> None:
    record = line_record("PATH", BENT_PATH, 30.0, width=80.0, style="PAVED_PATH")
    assert REGISTRY.build(record) == default_builder(record)


# ── terraces, driveways, decks ───────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["TERRACE_PATIO", "DRIVEWAY"])
@pytest.mark.parametrize("pattern", ["DECKING", "WOOD", "FLAGSTONE", None])
@pytest.mark.parametrize("ring", [rectangle(400.0, 300.0), L_SHAPE], ids=["box", "L"])
def test_a_terrace_has_kerbs_or_deck_boards_inside_its_outline(kind, pattern, ring) -> None:
    params = {"surface_pattern": pattern} if pattern else {}
    record = polygon_record(kind, ring, None, params=params)
    (part,) = verify_builder(REGISTRY.builder_for(kind), record, plan_margin_cm=0.5)
    assert part.ground_detail and not part.casts_shadow and part.tinted
    assert part.name == ("deck" if pattern in surfaces.DECK_PATTERNS else "kerb")
    top = float(part.mesh.positions[:, 2].max())
    assert top == pytest.approx(surfaces.DECK_TOP_CM if part.name == "deck" else surfaces.KERB_CM)
    # on the ground, not above it (3D review of #388: the deck's boards were 1.25 cm off it)
    assert float(part.mesh.positions[:, 2].min()) == pytest.approx(0.0, abs=1e-3)


@pytest.mark.parametrize("pattern", ["DECKING", "STONE"])
def test_a_terrace_the_user_gave_a_height_is_a_solid_whose_top_is_it(pattern) -> None:
    record = polygon_record("TERRACE_PATIO", rectangle(400.0, 300.0), 45.0,
                            params={"surface_pattern": pattern})
    parts = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), record, plan_margin_cm=0.5)
    assert parts and not any(part.ground_detail for part in parts)
    assert all(part.casts_shadow for part in parts)
    assert max(float(part.mesh.positions[:, 2].max()) for part in parts) == pytest.approx(45.0)


def test_a_deck_s_boards_stay_inside_an_l() -> None:
    record = polygon_record("TERRACE_PATIO", L_SHAPE, None, params={"surface_pattern": "DECKING"})
    (deck,) = REGISTRY.build(record)
    points = deck.mesh.positions.astype(np.float64)
    inner_corner = (points[:, 0] > 5.0) & (points[:, 1] > 105.0)  # the L's missing quarter
    assert not inner_corner.any()


@pytest.mark.parametrize("pattern", ["DECKING", "WOOD"])
@pytest.mark.parametrize("height", [None, 30.0], ids=["ground", "raised"])
def test_a_wooden_terrace_relief_follows_the_fill_transform(
    pattern: str, height: float | None,
) -> None:
    """#1320 / 3D review of #1326: board rows turn, scale and shift with the
    pattern transform; the identity (absent or explicit) keeps exact geometry
    and a raised deck's skirt stays on the footprint."""
    ring = rectangle(400.0, 300.0)
    identity = polygon_record("TERRACE_PATIO", ring, height,
                              params={"surface_pattern": pattern})
    explicit_identity = polygon_record(
        "TERRACE_PATIO", ring, height,
        params={"surface_pattern": pattern,
                "surface_fill_transform": (0.0, 1.0, 0.0, 0.0)},
    )
    turned = polygon_record(
        "TERRACE_PATIO", ring, height,
        params={"surface_pattern": pattern,
                "surface_fill_transform": (45.0, 1.5, 25.0, -15.0)},
    )
    (base,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), identity,
                             plan_margin_cm=0.5)
    (twin,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), explicit_identity,
                             plan_margin_cm=0.5)
    (turned_part,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), turned,
                                    plan_margin_cm=0.5)
    assert base.name == turned_part.name == "deck"
    assert np.array_equal(base.mesh.positions, twin.mesh.positions)
    assert not np.array_equal(base.mesh.positions, turned_part.mesh.positions)
    # A turned deck really turns and re-spaces: the board count changes.
    assert base.mesh.triangle_count != turned_part.mesh.triangle_count


def test_a_raked_sand_relief_follows_the_fill_transform() -> None:
    """#1320 / 3D review of #1326: sand ridges turn, scale and shift too."""
    ring = rectangle(600.0, 420.0)
    identity = polygon_record("TERRACE_PATIO", ring, None,
                              params={"surface_pattern": "SAND"})
    explicit_identity = polygon_record(
        "TERRACE_PATIO", ring, None,
        params={"surface_pattern": "SAND",
                "surface_fill_transform": (0.0, 1.0, 0.0, 0.0)},
    )
    turned = polygon_record(
        "TERRACE_PATIO", ring, None,
        params={"surface_pattern": "SAND",
                "surface_fill_transform": (30.0, 1.75, 20.0, 10.0)},
    )
    (base,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), identity,
                             plan_margin_cm=0.5)
    (twin,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), explicit_identity,
                             plan_margin_cm=0.5)
    (turned_part,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), turned,
                                    plan_margin_cm=0.5)
    assert base.name == turned_part.name == "raked_sand"
    assert np.array_equal(base.mesh.positions, twin.mesh.positions)
    assert not np.array_equal(base.mesh.positions, turned_part.mesh.positions)
    assert base.mesh.triangle_count != turned_part.mesh.triangle_count


def _top_face_direction_deg(mesh: Mesh, top: float) -> tuple[float, float] | None:
    """Principal axis of *mesh*'s table-top at z == top: (degrees mod 180, weight)."""
    positions = mesh.positions.astype(np.float64)
    triangles = positions[mesh.indices].reshape(-1, 3, 3)
    on_top = np.abs(triangles[:, :, 2] - top).max(axis=1) < 1e-4
    tris = triangles[on_top][:, :, :2]
    areas = np.abs(
        (tris[:, 1, 0] - tris[:, 0, 0]) * (tris[:, 2, 1] - tris[:, 0, 1])
        - (tris[:, 1, 1] - tris[:, 0, 1]) * (tris[:, 2, 0] - tris[:, 0, 0])
    ) / 2.0
    keep = areas > 1e-9
    tris, areas = tris[keep], areas[keep]
    if not len(areas):
        return None
    first = np.zeros(2)
    second = np.zeros((2, 2))
    total = 0.0
    for tri, area in zip(tris, areas, strict=True):
        corner_sum = tri.sum(axis=0)
        first += area * corner_sum / 3.0
        second += (area / 12.0) * (
            sum(np.outer(vertex, vertex) for vertex in tri)
            + np.outer(corner_sum, corner_sum)
        )
        total += area
    centre = first / total
    covariance = second / total - np.outer(centre, centre)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    major = eigenvectors[:, 1]
    spread = float(eigenvalues[1] - eigenvalues[0])
    if spread <= 0.0:
        return None
    angle = math.degrees(math.atan2(major[1], major[0])) % 180.0
    return angle, total * spread


def _relief_direction_deg(meshes: list[Mesh], top: float) -> float:
    """Area-weighted dominant board/ridge direction of the relief pieces, mod 180."""
    sum_cos = 0.0
    sum_sin = 0.0
    for mesh in meshes:
        found = _top_face_direction_deg(mesh, top)
        if found is None:
            continue
        angle, weight = found
        radians = math.radians(2.0 * angle)
        sum_cos += weight * math.cos(radians)
        sum_sin += weight * math.sin(radians)
    assert abs(sum_cos) + abs(sum_sin) > 0.0
    return 0.5 * math.degrees(math.atan2(sum_sin, sum_cos)) % 180.0


@pytest.mark.parametrize(
    ("pattern", "height"),
    [
        ("WOOD", None),
        ("WOOD", 30.0),
        ("DECKING", None),
        ("DECKING", 30.0),
        ("SAND", None),
    ],
    ids=["wood-ground", "wood-raised", "decking-ground", "decking-raised", "sand"],
)
@pytest.mark.parametrize("angle", [0.0, 35.0, 45.0, 90.0, 135.0, 180.0, 270.0])
def test_relief_runs_along_the_2d_pattern_axis(
    pattern: str, height: float | None, angle: float,
) -> None:
    """#1333: the 3D boards/ridges follow the 2D texture axis at every angle.

    The 2D texture's +v axis under the brush transform is the plank/ridge direction;
    the relief top faces must run along that same undirected line (mod 180 degrees),
    including the identity at 0 degrees (which used to sit 90 degrees off).
    """
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.fill_patterns import FillTransform

    record = polygon_record(
        "TERRACE_PATIO", rectangle(400.0, 300.0), height,
        params={"surface_pattern": pattern,
                "surface_fill_transform": (angle, 1.0, 0.0, 0.0)},
    )
    if pattern == "SAND":
        meshes = surfaces._raked_sand(record)
        top = surfaces.RAKED_SAND_HEIGHT_CM
    else:
        top = height if height is not None else surfaces.DECK_TOP_CM
        meshes = surfaces._deck(record, top, solid=height is not None)
    assert meshes, f"{pattern} built no relief at {angle} degrees"
    got = _relief_direction_deg(meshes, top)

    brush = FillTransform(angle_deg=angle).brush_transform()
    origin = brush.map(QPointF(0.0, 0.0))
    axis = brush.map(QPointF(0.0, 1.0)) - origin
    expected = math.degrees(math.atan2(axis.y(), axis.x())) % 180.0
    difference = abs((got - expected + 90.0) % 180.0 - 90.0)
    assert difference <= 0.5, (
        f"{pattern} at {angle} deg runs at {got:.2f} deg, 2D planks at {expected:.2f}"
    )


def _rect_overhang(points: np.ndarray, width: float, depth: float) -> float:
    """How far any plan point stands outside a centred ``width`` x ``depth`` rect."""
    return float(max(0.0,
                     np.max(np.abs(points[:, 0])) - width / 2.0,
                     np.max(np.abs(points[:, 1])) - depth / 2.0))


def _covered_points(points: np.ndarray, meshes: list[Mesh]) -> np.ndarray:
    """Which plan ``points`` lie under any triangle of ``meshes`` (seen from above)."""
    points = np.asarray(points, dtype=np.float64)
    hit = np.zeros(len(points), dtype=bool)
    for mesh in meshes:
        positions = mesh.positions.astype(np.float64)
        triangles = positions[mesh.indices].reshape(-1, 3, 3)[:, :, :2]
        for triangle in triangles:
            a, b, c = triangle
            v0, v1 = b - a, c - a
            den = float(v0[0] * v1[1] - v0[1] * v1[0])
            if abs(den) < 1e-12:
                continue
            dx, dy = points[:, 0] - a[0], points[:, 1] - a[1]
            u = (dx * v1[1] - dy * v1[0]) / den
            v = (v0[0] * dy - v0[1] * dx) / den
            hit |= (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7)
    return hit


def _top_x_spans(meshes: list[Mesh], top: float, min_width: float) -> list[tuple[float, float]]:
    """``(xmin, xmax)`` of every relief piece's top face at least ``min_width`` wide."""
    spans: list[tuple[float, float]] = []
    for mesh in meshes:
        positions = mesh.positions.astype(np.float64)
        triangles = positions[mesh.indices].reshape(-1, 3, 3)
        on_top = np.abs(triangles[:, :, 2] - top).max(axis=1) < 1e-4
        if not on_top.any():
            continue
        xs = triangles[on_top][:, :, 0]
        low, high = float(xs.min()), float(xs.max())
        if high - low >= min_width:
            spans.append((low, high))
    return sorted(spans)


def _raised_deck_cap_area(mesh: Mesh, cap_z: float) -> float:
    positions = mesh.positions.astype(np.float64)
    triangles = positions[mesh.indices].reshape(-1, 3, 3)
    at_cap = triangles[np.abs(triangles[:, :, 2] - cap_z).max(axis=1) < 1e-4]
    if not len(at_cap):
        return 0.0
    xy = at_cap[:, :, :2]
    cross = ((xy[:, 1, 0] - xy[:, 0, 0]) * (xy[:, 2, 1] - xy[:, 0, 1])
             - (xy[:, 1, 1] - xy[:, 0, 1]) * (xy[:, 2, 0] - xy[:, 0, 0]))
    return float(np.abs(cross).sum() / 2.0)


def _max_row_gap_cm(mesh: Mesh, top: float, angle_deg: float, width: float,
                    depth: float) -> tuple[float, float]:
    """Longest uncovered stretch and covered share along the pattern-row centre line
    inside the deck footprint, from the topmost board triangles only."""
    positions = mesh.positions.astype(np.float64)
    triangles = positions[mesh.indices].reshape(-1, 3, 3)
    board_tops = triangles[np.abs(triangles[:, :, 2] - top).max(axis=1) < 1e-4]
    step = 0.05
    limit = math.hypot(width, depth) / 2.0
    samples = np.arange(-limit + step, limit, step)
    radians = math.radians(surfaces._row_frame_angle(angle_deg))
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    # Pattern-row centre line (x_row = 0) mapped back into the record's frame.
    px = -sin_a * samples
    py = cos_a * samples
    inside = (np.abs(px) <= width / 2.0 - 1e-6) & (np.abs(py) <= depth / 2.0 - 1e-6)
    covered = np.zeros(len(samples), dtype=bool)
    for triangle in board_tops:
        a, b, c = triangle[0, :2], triangle[1, :2], triangle[2, :2]
        v0, v1 = b - a, c - a
        den = float(v0[0] * v1[1] - v0[1] * v1[0])
        if abs(den) < 1e-12:
            continue
        dx, dy = px - a[0], py - a[1]
        u = (dx * v1[1] - dy * v1[0]) / den
        v = (v0[0] * dy - v0[1] * dx) / den
        covered |= (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7)
    longest = 0.0
    run = 0.0
    for is_inside, is_covered in zip(inside, covered, strict=True):
        if not is_inside:
            run = 0.0
            continue
        if is_covered:
            run = 0.0
        else:
            run += step
            longest = max(longest, run)
    share = float(covered[inside].mean()) if inside.any() else 0.0
    return longest, share


@pytest.mark.parametrize(
    ("transform", "scale"),
    [
        # rows repeat along texture u: at 0 degrees an x offset shifts the rows
        ((0.0, 1.0, 10.0, 0.0), 1.0),
        ((0.0, 1.0, 0.0, 10.0), 1.0),
        ((45.0, 1.0, 0.0, 0.0), 1.0),
        ((35.0, 1.5, 20.0, 15.0), 1.5),
    ],
    ids=["offset-x10", "offset-y10", "angle45", "angle35-scale1.5"],
)
@pytest.mark.parametrize("height", [None, 40.0], ids=["ground", "raised"])
def test_transformed_deck_relief_stays_inside_and_closes_a_raised_floor(
    transform: tuple[float, float, float, float], scale: float, height: float | None,
) -> None:
    """3D review round 2 of #1326 (3D-007): a turned, scaled or offset deck must
    not drop partial edge boards or open perimeter/offset holes through a raised
    deck. Every clipped vertex stays in the footprint, the solid deck has a full
    sub-deck floor, and board gaps stay at the pattern's 0.8 cm * scale."""
    width, depth = 380.0, 300.0
    record = polygon_record(
        "TERRACE_PATIO", rectangle(width, depth), height,
        params={"surface_pattern": "DECKING", "surface_fill_transform": transform},
    )
    (part,) = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), record,
                             plan_margin_cm=0.5)
    positions = part.mesh.positions.astype(np.float64)
    assert _rect_overhang(positions, width, depth) <= 5e-5
    top = 40.0 if height is not None else surfaces.DECK_TOP_CM
    longest, share = _max_row_gap_cm(part.mesh, top, transform[0], width, depth)
    assert longest <= 0.8 * scale + 1.0
    assert share >= 0.9
    if height is not None:
        thick = min(3.0, 0.5 * height)
        cap_z = max(height - thick - 0.05, 0.0)
        assert _raised_deck_cap_area(part.mesh, cap_z) == pytest.approx(width * depth,
                                                                       rel=0.01)


@pytest.mark.parametrize("kind", ["TERRACE_PATIO", "DRIVEWAY"])
@pytest.mark.parametrize("pattern", ["DECKING", "WOOD"])
def test_a_scaled_deck_gap_keeps_the_raised_declared_height(
    kind: str, pattern: str,
) -> None:
    """3D review round 8 of #1326 (3D-009): at scale 20 a 16 cm gap can push every
    board row outside a narrow raised footprint; the solid must still reach its
    declared height through the full-height textured platform fallback. Since #1333
    board rows repeat along the pattern's texture-u axis, which is +x at 0° in the
    record's frame; at scale 20 the 16 cm gap pushed across the 15 cm footprint by a
    +15 cm offset leaves every row outside it."""
    narrow = polygon_record(
        kind, rectangle(15.0, 380.0), 40.0,
        params={"surface_pattern": pattern,
                "surface_fill_transform": (0.0, 20.0, 15.0, 0.0)},
    )
    parts = REGISTRY.build(narrow)
    top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
    assert top == pytest.approx(40.0, rel=0.01)
    sides, cap = parts
    assert cap.name == "platform" and cap.fill_texture and not cap.tinted
    assert sides.name == "platform_sides" and sides.tinted
    for transform in ((0.0, 1.0, 0.0, 0.0), (0.0, 20.0, 10.0, 0.0)):
        record = polygon_record(
            kind, rectangle(15.0, 380.0), 40.0,
            params={"surface_pattern": pattern, "surface_fill_transform": transform},
        )
        (part,) = verify_builder(REGISTRY.builder_for(kind), record, plan_margin_cm=0.5)
        assert float(part.mesh.positions[:, 2].max()) == pytest.approx(40.0, rel=0.01)


@pytest.mark.parametrize(
    "transform",
    [
        (0.0, 1.0, 0.0, 7.0),
        (35.0, 1.4, 0.0, 6.0),
        (45.0, 2.0, 0.0, 0.0),
        (30.0, 1.75, 20.0, 10.0),
    ],
    ids=["offset-y7", "angle35-scale1.4", "angle45-scale2", "angle30-scale1.75"],
)
def test_transformed_raked_sand_ridges_stay_inside_the_court(
    transform: tuple[float, float, float, float],
) -> None:
    """3D review round 2 of #1326 (3D-008): transformed rake ridges are clipped to
    the court footprint on both edges, never protruding onto the surrounding lawn."""
    width, depth = 480.0, 340.0
    record = polygon_record(
        "TERRACE_PATIO", rectangle(width, depth), None,
        params={"surface_pattern": "SAND", "surface_fill_transform": transform},
    )
    beams = surfaces._raked_sand(record)
    assert beams
    positions = np.concatenate([beam.positions for beam in beams]).astype(np.float64)
    assert _rect_overhang(positions, width, depth) <= 5e-5


def test_a_transformed_raked_court_still_cuts_its_island() -> None:
    """The clipped ridge strips subtract the rotatable cut-out rings too."""
    ring = ((-40.0, 30.0), (40.0, 30.0), (40.0, -30.0), (-40.0, -30.0))
    base = polygon_record(
        "TERRACE_PATIO", rectangle(480.0, 340.0), None,
        params={"surface_pattern": "SAND", "surface_fill_transform": (30.0, 1.75, 20.0, 10.0)},
    )
    record = dataclasses.replace(
        base, params=base.params.merged({"lawn_cutouts": (ring,)}),
    )
    beams = surfaces._raked_sand(record)
    assert beams
    grid_x, grid_y = np.meshgrid(
        np.arange(-38.0, 39.0, 2.0), np.arange(-28.0, 29.0, 2.0))
    sample_x, sample_y = grid_x.reshape(-1), grid_y.reshape(-1)
    for beam in beams:
        positions = beam.positions.astype(np.float64)
        triangles = positions[beam.indices].reshape(-1, 3, 3)
        for triangle in triangles:
            a, b, c = triangle[0, :2], triangle[1, :2], triangle[2, :2]
            v0, v1 = b - a, c - a
            den = float(v0[0] * v1[1] - v0[1] * v1[0])
            if abs(den) < 1e-12:
                continue
            dx, dy = sample_x - a[0], sample_y - a[1]
            u = (dx * v1[1] - dy * v1[0]) / den
            v = (v0[0] * dy - v0[1] * dx) / den
            covered = (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7)
            assert not covered.any(), "a transformed ridge crosses the cut-out island"


@pytest.mark.parametrize(
    ("pattern", "height"),
    [
        ("DECKING", None),
        ("DECKING", 30.0),
        ("WOOD", None),
        ("WOOD", 30.0),
        ("SAND", None),
    ],
    ids=["decking-ground", "decking-raised", "wood-ground", "wood-raised", "sand"],
)
def test_identity_relief_keeps_a_narrow_perimeter_notch_clear(
    pattern: str, height: float | None,
) -> None:
    """3D review of #1343 (3D-001): the identity path clips every whole strip, so a
    6 cm wide, 200 cm deep perimeter notch has no board or ridge across it."""
    notch_ring = ((-200.0, -150.0), (200.0, -150.0), (200.0, 150.0), (3.0, 150.0),
                  (3.0, -50.0), (-3.0, -50.0), (-3.0, 150.0), (-200.0, 150.0))
    record = polygon_record("TERRACE_PATIO", notch_ring, height,
                            params={"surface_pattern": pattern})
    parts = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), record,
                           plan_margin_cm=0.5)
    assert parts
    if height is not None:
        top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
        assert top == pytest.approx(height)
    samples = np.stack(np.meshgrid(np.linspace(-2.5, 2.5, 5),
                                   np.linspace(-48.0, 148.0, 20)), axis=-1).reshape(-1, 2)
    assert not _covered_points(samples, [part.mesh for part in parts]).any(), (
        "identity relief covers the excluded notch")


@pytest.mark.parametrize(
    ("pattern", "height"),
    [
        ("DECKING", None),
        ("DECKING", 30.0),
        ("WOOD", None),
        ("WOOD", 30.0),
        ("SAND", None),
    ],
    ids=["decking-ground", "decking-raised", "wood-ground", "wood-raised", "sand"],
)
def test_identity_relief_keeps_a_narrow_hole_clear(
    pattern: str, height: float | None,
) -> None:
    """3D review of #1343 (3D-001): a 6 x 200 cm hole inside a board's old sample
    lines is subtracted by the whole-strip clip as well."""
    hole = cw(((0.4, -100.0), (6.4, -100.0), (6.4, 100.0), (0.4, 100.0)))
    record = polygon_record("TERRACE_PATIO", rectangle(400.0, 300.0), height,
                            params={"surface_pattern": pattern})
    record = dataclasses.replace(record, holes=((hole,),))
    parts = verify_builder(REGISTRY.builder_for("TERRACE_PATIO"), record,
                           plan_margin_cm=0.5)
    assert parts
    samples = np.array([[x, y] for x in np.linspace(0.7, 6.1, 6)
                        for y in np.linspace(-98.0, 98.0, 30)])
    assert not _covered_points(samples, [part.mesh for part in parts]).any(), (
        "identity relief covers the excluded hole")


def test_identity_sand_ridges_stay_inside_a_triangular_footprint() -> None:
    """3D review of #1343 (3D-001): identity ridges clip their whole strip to the
    triangular court; the old identity path overhung its diagonal by 1.043 cm."""
    triangle = ((0.0, 0.0), (100.0, 0.0), (100.0, 400.0))
    record = polygon_record("TERRACE_PATIO", triangle, None,
                            params={"surface_pattern": "SAND"})
    meshes = surfaces._raked_sand(record)
    assert meshes
    positions = np.concatenate([mesh.positions for mesh in meshes]).astype(np.float64)
    overhang = max(
        0.0,
        float(-positions[:, 0].min()),
        float(-positions[:, 1].min()),
        float((positions[:, 1] - 4.0 * positions[:, 0]).max()),
        float(positions[:, 0].max() - 100.0),
    )
    assert overhang <= 5e-5


def test_identity_sand_ridges_avoid_a_triangular_island_cutout() -> None:
    """3D review of #1343 (3D-001): identity ridges subtract the overlaid island
    cut-out with the same whole-strip clip as transformed ridges."""
    island = ((-60.0, -40.0), (60.0, -40.0), (0.0, 80.0))
    base = polygon_record("TERRACE_PATIO", rectangle(400.0, 300.0), None,
                          params={"surface_pattern": "SAND"})
    record = dataclasses.replace(base, params=base.params.merged({"lawn_cutouts": (island,)}))
    meshes = surfaces._raked_sand(record)
    assert meshes
    inner = ((-50.0, -33.0), (50.0, -33.0), (0.0, 66.0))
    samples = np.array([[x, y] for x in np.arange(-55.0, 56.0, 2.0)
                        for y in np.arange(-36.0, 70.0, 2.0)
                        if point_in_ring(x, y, inner)])
    assert len(samples) > 100
    assert not _covered_points(samples, meshes).any(), (
        "identity ridge crosses the triangular island cut-out")


@pytest.mark.parametrize("pattern", ["WOOD", "DECKING"])
@pytest.mark.parametrize("height", [None, 30.0], ids=["ground", "raised"])
def test_deck_identity_phase_survives_small_offsets(
    pattern: str, height: float | None,
) -> None:
    """3D review of #1343 (3D-002): at identity a 0.01 cm longitudinal offset must
    leave the board rows where they are; a 0.01 cm transverse offset moves every row
    by 0.01 cm. The old +90 row frame jumped every seam by half a spacing."""
    width, depth = 407.2, 303.0

    def spans(transform: tuple[float, float, float, float] | None) -> np.ndarray:
        params: dict[str, object] = {"surface_pattern": pattern}
        if transform is not None:
            params["surface_fill_transform"] = transform
        record = polygon_record("TERRACE_PATIO", rectangle(width, depth), height,
                                params=params)
        top = height if height is not None else surfaces.DECK_TOP_CM
        found = _top_x_spans(
            surfaces._deck(record, top, solid=height is not None) or [], top, 13.5)
        assert found
        return np.asarray(found)

    base = spans(None)
    longitudinal = spans((0.0, 1.0, 0.0, 0.01))
    transverse = spans((0.0, 1.0, 0.01, 0.0))
    np.testing.assert_allclose(longitudinal, base, atol=1e-5)
    np.testing.assert_allclose(transverse, base + 0.01, atol=1e-5)


def test_sand_identity_phase_survives_small_offsets() -> None:
    """3D review of #1343 (3D-002): the raked-sand identity rows keep their phase on
    a longitudinal 0.01 cm offset and move by 0.01 cm on a transverse one."""
    width, depth = 396.5, 300.0

    def spans(transform: tuple[float, float, float, float] | None) -> np.ndarray:
        params: dict[str, object] = {"surface_pattern": "SAND"}
        if transform is not None:
            params["surface_fill_transform"] = transform
        record = polygon_record("TERRACE_PATIO", rectangle(width, depth), None,
                                params=params)
        found = _top_x_spans(
            surfaces._raked_sand(record),
            surfaces.RAKED_SAND_HEIGHT_CM,
            surfaces.RAKED_SAND_WIDTH_CM - 0.05,
        )
        assert found
        return np.asarray(found)

    base = spans(None)
    longitudinal = spans((0.0, 1.0, 0.0, 0.01))
    transverse = spans((0.0, 1.0, 0.01, 0.0))
    np.testing.assert_allclose(longitudinal, base, atol=1e-5)
    np.testing.assert_allclose(transverse, base + 0.01, atol=1e-5)


def test_sand_relief_prepares_cutouts_once_and_clips_only_strip_candidates(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """3D review of #1343 (3D-003): a 96-island sand court builds its cut-out
    paths and boundary rings once and clips/snaps against only the masks meeting
    each strip, not all 96 per ridge row."""
    width, height = 2000.0, 1000.0
    cols, rows = 12, 8
    dx, dy = width / (cols + 1), height / (rows + 1)
    radius = min(dx, dy) * 0.18
    centres = [(-width / 2 + dx * (idx % cols + 1), -height / 2 + dy * (idx // cols + 1))
               for idx in range(96)]
    cutouts = tuple(
        tuple((cx + radius * math.cos(2.0 * math.pi * k / 60),
               cy + radius * math.sin(2.0 * math.pi * k / 60)) for k in range(60))
        for cx, cy in centres
    )
    record = polygon_record("TERRACE_PATIO", rectangle(width, height), None,
                            params={"surface_pattern": "SAND", "lawn_cutouts": cutouts})
    prepared: list[int] = []
    boundary_rings: list[int] = []
    added: list[int] = []
    real_init = surfaces.ReliefCutouts.__init__
    real_add = surfaces.ReliefCutouts.add_candidates
    real_boundary = surfaces._BoundaryRing.__init__

    def counting_init(self: object, rings: tuple[object, ...] = ()) -> None:
        prepared.append(len(rings))
        real_init(self, rings)  # type: ignore[arg-type]

    def counting_add(self: object, clipper: object, row_bounds: tuple[float, float],
                     y_padding: float) -> int:
        count = real_add(self, clipper, row_bounds, y_padding)  # type: ignore[arg-type]
        added.append(count)
        return count

    def counting_boundary(self: object, ring: tuple[object, ...]) -> None:
        boundary_rings.append(len(ring))
        real_boundary(self, ring)  # type: ignore[arg-type]

    monkeypatch.setattr(surfaces.ReliefCutouts, "__init__", counting_init)
    monkeypatch.setattr(surfaces.ReliefCutouts, "add_candidates", counting_add)
    monkeypatch.setattr(surfaces._BoundaryRing, "__init__", counting_boundary)
    meshes = surfaces._raked_sand(record)
    assert meshes
    assert prepared == [96]
    assert len(boundary_rings) == 1 + 96
    assert len(added) > 100
    assert sum(added) <= 4 * len(added)
    assert max(added) <= cols
    assert sum(added) < len(cutouts) * len(added) // 10
    samples = np.asarray(centres)
    assert not _covered_points(samples, meshes).any(), "a ridge crosses an island centre"


def _nested_ellipses(width: float, height: float, count: int = 96,
                     vertices: int = 62) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Nested elliptical masks centred on one point, each 0.2 % smaller than the
    previous (the 3D-003 round-3 overlapping arrangement)."""
    rings = []
    for index in range(count):
        rx = 0.45 * width * (1.0 - 0.002 * index)
        ry = 0.30 * height * (1.0 - 0.002 * index)
        rings.append(tuple((rx * math.cos(2.0 * math.pi * k / vertices),
                            ry * math.sin(2.0 * math.pi * k / vertices))
                           for k in range(vertices)))
    return tuple(rings)


def test_nested_cutout_masks_union_to_the_outer_path() -> None:
    """3D-003 round 3: row filtering cannot help when every nested mask meets every
    strip, so the masks are unioned once — 96 nested ellipses become one clip path."""
    assert len(surfaces.ReliefCutouts(_nested_ellipses(2000.0, 1000.0))) == 1


def test_disjoint_cutout_masks_keep_their_individual_paths() -> None:
    """The union must not merge disjoint masks: spaced islands keep one path each,
    so per-strip row filtering behaves exactly as before."""
    circles = tuple(
        tuple((cx + 10.0 * math.cos(2.0 * math.pi * k / 12),
               cy + 10.0 * math.sin(2.0 * math.pi * k / 12)) for k in range(12))
        for cx, cy in ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0))
    )
    assert len(surfaces.ReliefCutouts(circles)) == 4


def test_union_clipping_matches_sequential_mask_subtraction() -> None:
    """Subtracting the prepared union excludes the same region as subtracting every
    mask one by one. The clipper's XOR area compares the regions independent of
    path and vertex ordering; only integer-grid dust is allowed."""
    scale = shadow_geometry.RELIEF_CLIPPER_SCALE
    rect = rectangle(2000.0, 1000.0)
    disjoint = tuple((950.0 + 30.0 * math.cos(2.0 * math.pi * k / 20),
                      450.0 + 30.0 * math.sin(2.0 * math.pi * k / 20))
                     for k in range(20))
    masks = _nested_ellipses(2000.0, 1000.0, count=8) + (disjoint,)
    reference = pyclipper.Pyclipper()
    reference.AddPath(shadow_geometry._relief_path(rect), pyclipper.PT_SUBJECT, True)
    reference.AddPath(shadow_geometry._relief_path(rect), pyclipper.PT_CLIP, True)
    paths = reference.Execute(pyclipper.CT_INTERSECTION, pyclipper.PFT_EVENODD,
                              pyclipper.PFT_EVENODD)
    for mask in masks:
        difference = pyclipper.Pyclipper()
        difference.AddPaths(paths, pyclipper.PT_SUBJECT, True)
        path = shadow_geometry._relief_path(mask)
        if pyclipper.Area(path) < 0:
            path.reverse()
        difference.AddPath(path, pyclipper.PT_CLIP, True)
        paths = difference.Execute(pyclipper.CT_DIFFERENCE, pyclipper.PFT_NONZERO,
                                   pyclipper.PFT_NONZERO)
    prepared = surfaces.ReliefStripClipper(rect, (), masks).clip(rect)
    xor = pyclipper.Pyclipper()
    xor.AddPaths([shadow_geometry._relief_path(path) for path in prepared],
                 pyclipper.PT_SUBJECT, True)
    xor.AddPaths(paths, pyclipper.PT_CLIP, True)
    remainder = xor.Execute(pyclipper.CT_XOR, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    area_cm2 = sum(abs(pyclipper.Area(path)) for path in remainder) / (scale * scale)
    assert area_cm2 < 1e-6, f"union changed the excluded region by {area_cm2} cm^2"


def _ring_area(ring: tuple[tuple[float, float], ...]) -> float:
    return 0.5 * abs(sum(
        ring[index][0] * ring[(index + 1) % len(ring)][1]
        - ring[(index + 1) % len(ring)][0] * ring[index][1]
        for index in range(len(ring))))


def _phantom_wall_triangles(parts, y_cm: float, x_low: float, x_high: float) -> int:
    """Vertical extrusion triangles running along ``y_cm`` across the whole excluded
    interval — the 3D-004 phantom-wall signature (coincident opposing walls)."""
    count = 0
    for part in parts:
        mesh = part if hasattr(part, "positions") else part.mesh
        positions = np.asarray(mesh.positions, dtype=np.float64)
        indices = np.asarray(mesh.indices).reshape(-1, 3)
        for tri in positions[indices]:
            if not np.all(np.abs(tri[:, 1] - y_cm) < 1e-6):
                continue
            xs = tri[:, 0]
            zs = tri[:, 2]
            if (xs.min() <= x_low + 1e-6 and xs.max() >= x_high - 1e-6
                    and zs.max() - zs.min() > 1e-6):
                count += 1
    return count


@pytest.mark.parametrize("angle_deg", [0.0, 35.0, 90.0])
def test_hole_edge_aligned_clip_is_normalized_under_rotation(angle_deg: float) -> None:
    """3D-004: when a strip edge aligns exactly with a hole edge and no cut-out
    candidate meets the strip, the intersection's zero-width bridge (overlapping
    collinear edges) must not survive. Rotating the whole arrangement preserves the
    alignment; the clip must yield two clean rings with the same area."""
    theta = math.radians(angle_deg)

    def rotated(ring):
        return tuple((x * math.cos(theta) - y * math.sin(theta),
                      x * math.sin(theta) + y * math.cos(theta)) for x, y in ring)

    outer = rotated(rectangle(200.0, 200.0))
    hole = rotated(cw(((-20.0, -81.7), (20.0, -81.7), (20.0, -60.0), (-20.0, -60.0))))
    cutout = rotated(((40.0, 60.0), (60.0, 60.0), (60.0, 80.0), (40.0, 80.0)))
    rect = rotated(((-103.4, -81.7), (103.4, -81.7), (103.4, -79.3), (-103.4, -79.3)))
    pieces = surfaces.ReliefStripClipper(outer, (hole,), (cutout,)).clip(rect)
    assert len(pieces) == 2, "the aligned strip splits into two clean rings, not one bridged ring"
    assert sum(_ring_area(ring) for ring in pieces) == pytest.approx(384.0, abs=1e-4)


def test_sand_hole_edge_alignment_has_no_phantom_walls() -> None:
    """3D-004: the production sand builder extrudes no coincident vertical walls
    across the excluded hole interval when the strip edge aligns with the hole."""
    outer = rectangle(200.0, 200.0)
    hole = cw(((-20.0, -81.7), (20.0, -81.7), (20.0, -60.0), (-20.0, -60.0)))
    cutout = ((40.0, 60.0), (60.0, 60.0), (60.0, 80.0), (40.0, 80.0))
    record = polygon_record("TERRACE_PATIO", outer, None,
                            params={"surface_pattern": "SAND",
                                    "surface_fill_transform": (90.0, 1.0, 0.0, 0.0),
                                    "lawn_cutouts": (cutout,)})
    record = dataclasses.replace(record, holes=((hole,),))
    parts = surfaces._raked_sand(record)
    assert parts
    assert len(parts) == 19, "the aligned strip splits into two clean ridges (round 2: 19)"
    assert _phantom_wall_triangles(parts, -81.7, -20.0, 20.0) == 0


def test_hole_edge_aligned_clip_without_cutouts_is_normalized() -> None:
    """3D-004: hole-bearing strips normalize even with no contextual cut-outs at
    all (the raised-deck path has none); skipping the difference pass would leave
    the zero-width bridge along the hole edge in the clipped ring."""
    outer = rectangle(200.0, 200.0)
    hole = cw(((-20.0, -81.7), (20.0, -81.7), (20.0, -60.0), (-20.0, -60.0)))
    rect = ((-103.4, -81.7), (103.4, -81.7), (103.4, -79.3), (-103.4, -79.3))
    pieces = surfaces.ReliefStripClipper(outer, (hole,), ()).clip(rect)
    assert len(pieces) == 2, "no cut-out pass must not skip hole-edge normalization"
    assert sum(_ring_area(ring) for ring in pieces) == pytest.approx(384.0, abs=1e-4)


def test_dense_outline_deck_snaps_only_strip_local_boundary_segments(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """3D review of #1343 (3D-003): a 4,094-vertex circular terrace clips and snaps
    each board strip against only the boundary segments that can meet that strip."""
    count = 4094
    ring = tuple((500.0 * math.cos(2.0 * math.pi * k / count),
                  500.0 * math.sin(2.0 * math.pi * k / count)) for k in range(count))
    record = polygon_record("TERRACE_PATIO", ring, 30.0,
                            params={"surface_pattern": "DECKING"})
    work: list[tuple[int, int]] = []
    real_snap = surfaces._BoundarySnap.snap

    def counting_snap(self: object, piece_ring: tuple[object, ...]) -> object:
        work.append((len(self.segments), len(piece_ring)))  # type: ignore[attr-defined]
        return real_snap(self, piece_ring)  # type: ignore[arg-type]

    monkeypatch.setattr(surfaces._BoundarySnap, "snap", counting_snap)
    meshes = surfaces._deck(record, 30.0, True)
    assert meshes
    assert work
    assert max(segments for segments, _vertices in work) <= 512
    assert sum(segments * vertices for segments, vertices in work) <= 500_000


def comb(teeth: int, width: float = 4000.0, depth: float = 3000.0) -> list[tuple[float, float]]:
    """A 40 x 30 m outline with ``teeth`` teeth across the row axis: since #1333
    board rows repeat along local x, so every row crosses every tooth when the teeth
    lie along local y."""
    points = [(0.0, 0.0), (width, 0.0), (width, 300.0)]
    step = width / teeth
    for k in range(teeth - 1, -1, -1):
        x0 = k * step
        points += [(x0 + 0.6 * step, 300.0), (x0 + 0.6 * step, depth),
                   (x0 + 0.2 * step, depth), (x0 + 0.2 * step, 300.0)]
    points = [*points, (0.0, 300.0)]
    return [(y, x) for x, y in points]


@pytest.mark.parametrize("teeth", [5, 100, 2000])
@pytest.mark.parametrize("height", [None, 40.0])
def test_a_hostile_deck_is_bounded_by_construction(teeth: int, height: float | None) -> None:
    """Senior review of #388, P1: the boards were rows x runs and each run was found by
    a Python loop over every edge, per run — a 402-vertex comb built 446,364 triangles
    in 14 s, an 8,002-vertex one never finished. Every strip is now clipped whole
    through ``ReliefStripClipper`` and a deck that would need more than
    ``MAX_DECK_BOARDS`` pieces gets none: a kerb on the ground, the plain solid when
    raised (which refuses what its own bound refuses)."""
    record = polygon_record("TERRACE_PATIO", comb(teeth), height, params={"surface_pattern": "DECKING"})
    try:
        parts = REGISTRY.build(record)
    except RegionTooLargeError:   # the raised plain solid's own bound: a contained build failure
        assert height is not None and teeth == 2000
        return
    triangles = sum(part.mesh.triangle_count for part in parts)
    assert triangles <= surfaces.MAX_DECK_BOARDS * 12 + 12 * surfaces.MAX_RELIEF_VERTICES
    names = {part.name for part in parts}
    if teeth == 100:   # 4 runs a row over 100 teeth: far beyond the cap
        assert names == ({"platform", "platform_sides"} if height is not None else {"kerb"})


@pytest.mark.parametrize("pattern", [None, "FLAGSTONE", "STONE"])
def test_a_raised_terrace_platform_shows_its_own_fill(pattern: str | None) -> None:
    """#628 follow-up: a terrace given a height keeps the fill the ground bake painted
    ("platform", ``fill_texture``) instead of turning into a flat slab; a raised DECK
    keeps its boards, which are geometry of their own."""
    params = {"surface_pattern": pattern} if pattern is not None else {}
    record = polygon_record("TERRACE_PATIO", rectangle(200.0, 120.0), 30.0, params=params)
    sides, cap = REGISTRY.build(record)
    assert cap.name == "platform" and cap.fill_texture and not cap.tinted
    # the canvas paints no texture down an edge: the sides are the item's tint (#627)
    assert sides.name == "platform_sides" and sides.tinted and not sides.fill_texture


@pytest.mark.parametrize("width", [0.8, 20.0])
def test_a_deck_of_many_regions_scans_a_bounded_number_of_rows(
        width: float, monkeypatch: pytest.MonkeyPatch) -> None:
    """Senior review of #388, round 2: the board cap counted boards, not the rows
    scanned to find them — a self-crossing sawtooth resolved into 601 regions narrower
    than a board scanned 400 rows each and built nothing in 2.8 s. Rows are budgeted
    over ALL regions (``MAX_DECK_ROWS``), and a region narrower than 1 cm is skipped."""
    regions = tuple(((0.0, y), (3000.0, y), (3000.0, y + width), (0.0, y + width))
                    for y in np.arange(601) * (width + 5.0))
    record = dataclasses.replace(
        polygon_record("TERRACE_PATIO", regions[0], None, params={"surface_pattern": "DECKING"}),
        footprints=regions, holes=tuple(() for _ in regions))
    clips: list[tuple[object, ...]] = []
    real = surfaces._clipped_regions

    def counting(*args: object, **kwargs: object) -> object:
        clips.append(args)
        return real(*args, **kwargs)   # type: ignore[arg-type]

    monkeypatch.setattr(surfaces, "_clipped_regions", counting)
    parts = REGISTRY.build(record)
    assert len(clips) <= surfaces.MAX_DECK_ROWS
    if width < 1.0:
        assert clips == [] and parts == ()   # no region can hold a board: none scanned
    else:
        assert clips and {part.name for part in parts} == {"kerb"}   # beyond the budget: the kerb


@pytest.mark.parametrize("height", [None, 60.0])
def test_a_pond_of_many_small_regions_gets_no_sweep_along_all_of_them(height: float | None) -> None:
    """Security review of #388: the water's work bound holds per REGION, so a pond of
    many small regions passes it — and its coping, or a raised pool's walls, would be
    swept along all their vertices. Beyond ``MAX_RELIEF_VERTICES`` in all: the water
    alone (flat), the plain prism (raised)."""
    angle = np.linspace(0.0, 2.0 * np.pi, 16, endpoint=False)
    regions = tuple(tuple((float(x + 30.0 * np.cos(a)), float(30.0 * np.sin(a))) for a in angle)
                    for x in np.arange(300) * 80.0)
    assert sum(len(ring) for ring in regions) > surfaces.MAX_RELIEF_VERTICES
    record = dataclasses.replace(polygon_record("POND_POOL", regions[0], height),
                                 footprints=regions, holes=tuple(() for _ in regions))
    parts = REGISTRY.build(record)
    names = {part.name for part in parts}
    assert "coping" not in names and "walls" not in names, names
    triangles = sum(part.mesh.triangle_count for part in parts)
    assert triangles <= 64 * len(regions), triangles


@pytest.mark.parametrize("kind", ["TERRACE_PATIO", "DRIVEWAY"])
def test_an_outline_of_too_many_vertices_gets_no_relief(kind: str) -> None:
    """A kerb or a skirt is 12 triangles a vertex: beyond ``MAX_RELIEF_VERTICES`` the
    surface keeps its painted ground and no relief (an outline of 64,000 vertices built
    a kerb of 768,000 triangles). (A pond's water refuses such an outline first: its
    triangulation's own work bound.)"""
    count = surfaces.MAX_RELIEF_VERTICES + 4
    ring = [(2000.0 * np.cos(2 * np.pi * k / count), 2000.0 * np.sin(2 * np.pi * k / count))
            for k in range(count)]
    assert REGISTRY.build(polygon_record(kind, ring, None)) == ()
    small = ring[::2]   # half the vertices: under the cap, the relief is there
    assert REGISTRY.build(polygon_record(kind, small, None)) != ()


# ── mulch ────────────────────────────────────────────────────────────────────


def _mulch(ring, height=None, **params):  # noqa: ANN001, ANN202
    return polygon_record("MULCH", ring, height, params={"seed": "mulch-bed", **params})


#: A chip: a bevelled slab, 38 triangles, 114 vertices (``bevelled_boxes``).
CHIP_TRIANGLES = 38
#: How far a chip may reach past the outline or into a hole: the builder leaves out a
#: border chip any corner of which would reach further (``_within_reach``).
CHIP_REACH_CM = surfaces.MULCH_REACH_CM
#: A 300 x 250 bed with a 100 x 110 hole off its centre (the hole's lawn is the ground).
HOLED_RING = rectangle(300.0, 250.0)
HOLE = ((-60.0, -45.0), (-60.0, 65.0), (40.0, 65.0), (40.0, -45.0))   # clockwise


def _chips(part) -> np.ndarray:  # noqa: ANN001 - a MeshPart
    return part.mesh.positions.astype(np.float64).reshape(-1, 3 * CHIP_TRIANGLES, 3)


@pytest.mark.parametrize("ring", [rectangle(400.0, 300.0), L_SHAPE, rectangle(30.0, 12.0)],
                         ids=["box", "L", "tiny"])
def test_a_mulch_bed_is_low_relief_of_ground_detail(ring) -> None:
    (part,) = verify_builder(REGISTRY.builder_for("MULCH"), _mulch(ring), plan_margin_cm=10.0)
    assert part.name == "mulch_layer" and part.ground_detail and not part.casts_shadow and part.tinted
    assert part.material_kind == "vc" and part.surface == "mulch" and part.surface in SURFACES
    assert part.mesh.triangle_count % CHIP_TRIANGLES == 0      # chips, and nothing else
    z = part.mesh.positions[:, 2]
    assert float(z.min()) == pytest.approx(0.0, abs=1e-4)      # lying on the painted ground
    assert float(z.max()) <= surfaces.CHIP_LIFT_CM + 1e-4 < surfaces.DECK_TOP_CM
    # nothing faces down: a culled vc face turned away would show the ground through it
    assert float(part.mesh.normals[:, 2].min()) >= -1e-6
    assert CHIP_REACH_CM <= 10.0
    assert reach_outside(_mulch(ring)) <= CHIP_REACH_CM + 1e-4


def test_the_mulch_border_is_ragged_chips_not_a_kerb() -> None:
    """Round 2's soft heap along the border read as a picture frame round the bed: the
    border is a ragged row of chips, about one every ``EDGE_CHIP_EVERY_CM``, some past
    the outline."""
    record = _mulch(rectangle(400.0, 300.0))
    rng = np.random.Generator(np.random.PCG64(1))
    centres, sizes, angles = surfaces._edge_chips(record, rng)
    assert 0.7 < len(centres) / (1400.0 / surfaces.EDGE_CHIP_EVERY_CM) < 0.9   # one in five left out
    past = np.maximum(np.abs(centres[:, 0]) - 200.0, np.abs(centres[:, 1]) - 150.0)
    assert float(past.max()) <= surfaces.MULCH_SPILL_CM + 1e-9 and float(past.max()) > 0.0
    assert float(past.min()) >= -3.0 - 1e-9
    assert sizes.shape == (len(centres), 2) and angles.shape == (len(centres),)


def test_the_mulch_chips_are_deterministic_bounded_and_differ_per_item() -> None:
    ring = rectangle(400.0, 300.0)
    (one,) = REGISTRY.build(_mulch(ring))
    (again,) = REGISTRY.build(_mulch(ring))
    assert np.array_equal(one.mesh.positions, again.mesh.positions)
    other = polygon_record("MULCH", ring, None, params={"seed": "another-bed"})
    (two,) = REGISTRY.build(other)
    assert not np.array_equal(one.mesh.positions, two.mesh.positions)   # two beds are no clones
    huge = _mulch(rectangle(20_000.0, 20_000.0))                       # 400 m²: the cap holds
    (big,) = REGISTRY.build(huge)
    assert big.mesh.triangle_count <= CHIP_TRIANGLES * surfaces.MAX_MULCH_CHIPS


def test_no_mulch_chip_hangs_over_the_edge_or_stands_up() -> None:
    record = _mulch(L_SHAPE)
    (part,) = REGISTRY.build(record)
    chips = _chips(part)
    ring = record.footprints[0]
    outside = ~surfaces._inside(chips.reshape(-1, 3)[:, :2], np.asarray(ring, dtype=np.float64))
    reach = distance_to_path(chips.reshape(-1, 3)[outside, :2], ring, closed=True)
    assert float(reach.max()) <= CHIP_REACH_CM + 1e-4      # a border chip spills, never further
    assert float(chips[:, :, 2].min()) == pytest.approx(0.0)
    assert float(chips[:, :, 2].max()) <= surfaces.CHIP_LIFT_CM + 1e-6
    width = np.array([min(np.ptp(chip[:, 0]), np.ptp(chip[:, 1])) for chip in chips])
    height = np.ptp(chips[:, :, 2], axis=1)
    assert (height < 0.75 * width).all()                   # lying flat, never a tent
    area_m2 = record.plan_area_cm2 / 10_000.0
    assert len(chips) >= 0.7 * surfaces.CHIPS_PER_M2 * area_m2   # the interior's share, at least


def test_a_mulch_bed_with_a_hole_keeps_its_hole() -> None:
    outer = rectangle(400.0, 400.0)
    hole = tuple(reversed(rectangle(100.0, 100.0)))
    record = dataclasses.replace(_mulch(outer), footprints=(outer,), holes=((hole,),))
    (part,) = verify_builder(REGISTRY.builder_for("MULCH"), record, plan_margin_cm=10.0)
    pos = part.mesh.positions.astype(np.float64)
    deep_in_hole = (np.abs(pos[:, 0]) < 50.0 - CHIP_REACH_CM - 0.01) \
        & (np.abs(pos[:, 1]) < 50.0 - CHIP_REACH_CM - 0.01)
    assert not deep_in_hole.any()
    assert ((np.abs(pos[:, 0]) < 50.0) & (np.abs(pos[:, 1]) < 50.0)).any()   # its border chips spill in


@pytest.mark.parametrize("pattern", ["SOLID", "GRAVEL", "WOOD"])
def test_a_mulch_item_of_another_pattern_is_painted_flat_as_drawn(pattern: str) -> None:
    """The relief is bark: on an item the user gave another fill it would invent chips
    the 2D plan does not show. Its painted ground stays as drawn."""
    assert REGISTRY.build(_mulch(rectangle(400.0, 300.0), surface_pattern=pattern)) == ()
    assert REGISTRY.build(_mulch(rectangle(400.0, 300.0), surface_pattern="MULCH")) != ()


def test_a_mulch_outline_of_too_many_vertices_gets_no_relief() -> None:
    count = surfaces.MAX_RELIEF_VERTICES + 4
    ring = [(2000.0 * np.cos(2 * np.pi * k / count), 2000.0 * np.sin(2 * np.pi * k / count))
            for k in range(count)]
    assert REGISTRY.build(_mulch(ring)) == ()
    assert REGISTRY.build(_mulch(ring[::2])) != ()


def test_a_bed_with_a_border_past_the_chip_cap_keeps_its_interior_chips() -> None:
    """A border longer than ``MAX_MULCH_CHIPS`` chips gets none along it (checked before
    the walk allocates), and the chip cap holds in all."""
    record = _mulch(rectangle(30_000.0, 30.0))   # 600 m of border, 9 m² of bed
    (part,) = REGISTRY.build(record)
    assert part.mesh.triangle_count <= CHIP_TRIANGLES * surfaces.MAX_MULCH_CHIPS
    assert reach_outside(record) <= 1e-4          # no border chip: nothing spills


def test_a_comb_of_mulch_is_bounded_and_on_its_footprint() -> None:
    """A hostile outline: 100 teeth, 402 vertices, under the relief cap."""
    record = _mulch(comb(100))
    (part,) = REGISTRY.build(record)
    assert part.mesh.triangle_count <= CHIP_TRIANGLES * surfaces.MAX_MULCH_CHIPS
    assert reach_outside(record) <= 10.0


@pytest.mark.parametrize("height", [2.0, 25.0])
def test_a_mulch_bed_the_user_gave_a_height_is_a_raised_solid_that_casts(height: float) -> None:
    record = _mulch(rectangle(400.0, 300.0), height)
    parts = verify_builder(REGISTRY.builder_for("MULCH"), record, plan_margin_cm=0.5)
    sides, cap = parts
    assert (sides.name, cap.name) == ("mulch_sides", "mulch")
    assert cap.fill_texture and not cap.tinted and sides.tinted     # its top shows its own fill
    assert all(part.casts_shadow and not part.ground_detail for part in parts)
    assert max(float(part.mesh.positions[:, 2].max()) for part in parts) == pytest.approx(height)


def test_flat_mulch_on_a_lawn_cuts_its_blades_out_with_the_spill() -> None:
    bed = at(polygon_record("MULCH", rectangle(400.0, 400.0), None, item_id="bed",
                            params={"seed": "bed", "surface_pattern": "MULCH"}), 0.0, 0.0)
    whole, cut = _blade_roots_cut(bed)
    inside = lambda roots, grow: (np.abs(roots[:, 0]) < 200.0 + grow) & (np.abs(roots[:, 1]) < 200.0 + grow)  # noqa: E731
    clear = surfaces.MULCH_LAWN_CLEARANCE_CM
    assert clear == pytest.approx(surfaces.MULCH_SPILL_CM + surfaces.EDGE_CHIP_WIDTH_CM[1])
    assert inside(whole, 0.0).sum() > 100                  # there were blades under it …
    assert not inside(cut, clear - 0.6).any()              # … none grows through it or its chips
    assert len(cut) > 0.9 * len(whole) - inside(whole, clear + 0.6).sum()
    # another pattern has no spill: its cut-out is the outline
    gravel = dataclasses.replace(bed, params=Params({"seed": "bed", "surface_pattern": "GRAVEL"}))
    _whole, cut = _blade_roots_cut(gravel)
    assert not inside(cut, -0.01).any()
    assert inside(cut, surfaces.MULCH_SPILL_CM).any()


def _under_chips(points: np.ndarray, part) -> np.ndarray:  # noqa: ANN001 - a MeshPart
    """Which plan ``points`` lie under a chip: inside one of its triangles seen from above."""
    tris = part.mesh.positions.astype(np.float64)[:, :2].reshape(-1, 3, 2)
    under = np.zeros(len(points), dtype=bool)
    for chip in tris.reshape(-1, CHIP_TRIANGLES, 3, 2):
        low, high = chip.reshape(-1, 2).min(axis=0), chip.reshape(-1, 2).max(axis=0)
        near = np.flatnonzero(((points >= low) & (points <= high)).all(axis=1))
        for a, b, c in chip:
            p = points[near]
            d1 = (p[:, 0] - b[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (p[:, 1] - b[1])
            d2 = (p[:, 0] - c[0]) * (b[1] - c[1]) - (b[0] - c[0]) * (p[:, 1] - c[1])
            d3 = (p[:, 0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (p[:, 1] - a[1])
            neg, pos = (d1 < 0) | (d2 < 0) | (d3 < 0), (d1 > 0) | (d2 > 0) | (d3 > 0)
            under[near[~(neg & pos)]] = True
    return under


def _holed_mulch(seed: str = "bed", item_id: str = "bed"):  # noqa: ANN202 - a Record
    record = polygon_record("MULCH", HOLED_RING, None, item_id=item_id,
                            params={"seed": seed, "surface_pattern": "MULCH"})
    return dataclasses.replace(record, holes=((HOLE,),))


def _outside_ground(points: np.ndarray, record) -> np.ndarray:  # noqa: ANN001 - a Record
    """How far each plan point lies off ``record``'s ground (past its outline or into a
    hole); 0 on it."""
    on = np.array([point_in_ring(x, y, record.footprints[0])
                   and not any(point_in_ring(x, y, hole) for hole in (record.holes[0] if record.holes else ()))
                   for x, y in points])
    rings = [np.asarray(ring, dtype=np.float64) for outer, holes in record.regions for ring in (outer, *holes)]
    gap = np.full(len(points), np.inf)
    for ring in rings:
        a, edge = ring, np.roll(ring, -1, axis=0) - ring
        t = np.clip(((points[:, None] - a) * edge).sum(axis=2) / (edge * edge).sum(axis=1), 0.0, 1.0)
        gap = np.minimum(gap, np.linalg.norm(points[:, None] - (a + t[..., None] * edge), axis=2).min(axis=1))
    return np.where(on, 0.0, gap)


@pytest.mark.parametrize("shape", [
    "box",
    pytest.param(
        "L",
        marks=pytest.mark.slow_ok(
            reason="the 40-seed L-shaped reach sweep takes ~21 s on a CI runner; "
                   "the box and holed shapes stay inside the budget"),
    ),
    "holed",
])
def test_no_chip_reaches_further_than_the_proven_reach(shape: str) -> None:
    """2nd review of #1046: a border chip turned up to 60 degrees off a straight edge
    reached 7.9 cm past it, 9.3 cm past a corner — beyond the lawn's 6.4 cm cut-out. Over
    40 seeds, no chip vertex lies more than ``MULCH_REACH_CM`` past the outline or into a
    hole, and the reach stays inside the lawn's cut-out by its arc tolerance."""
    assert pytest.approx(surfaces.MULCH_LAWN_CLEARANCE_CM - 0.5) == CHIP_REACH_CM
    assert 2.0 + 5.5 * np.sin(np.radians(60.0)) + 2.2 * 0.5 > surfaces.MULCH_LAWN_CLEARANCE_CM  # unchecked
    worst = 0.0
    for seed in range(40):
        if shape == "holed":
            record = _holed_mulch(f"reach-{seed}")
        else:
            record = _mulch(rectangle(400.0, 300.0) if shape == "box" else L_SHAPE, seed=f"reach-{seed}")
        (part,) = REGISTRY.build(record)
        corners = np.unique(part.mesh.positions[:, :2].astype(np.float64).round(4), axis=0)
        worst = max(worst, float(_outside_ground(corners, record).max()))
    assert worst <= CHIP_REACH_CM + 1e-3
    assert worst > CHIP_REACH_CM - 1.5            # the border still spills: not clamped to the outline


@pytest.mark.parametrize("holed", [False, True], ids=["plain", "with-hole"])
def test_no_lawn_blade_grows_out_of_a_border_chip(holed: bool) -> None:
    """3D review of #1046: the lawn's cut-out grown by the 2 cm spill alone left 6-14 blade
    roots a bed under the border chips. 2nd review: at 6.4 cm two roots were still left
    under chips turned across the edge, and a hole kept its lawn at full size under the
    chips spilling into it. With the reach bounded and the holes shrunk, none."""
    bed = at(_holed_mulch() if holed else polygon_record(
        "MULCH", rectangle(400.0, 400.0), None, item_id="bed",
        params={"seed": "bed", "surface_pattern": "MULCH"}), 0.0, 0.0)
    whole, cut = _blade_roots_cut(bed)
    (chips,) = REGISTRY.build(painted(bed))
    assert _under_chips(whole, chips).sum() > 50          # the uncut lawn grew under the chips …
    assert _under_chips(cut, chips).sum() == 0            # … the cut one never does
    if holed:   # the hole keeps its lawn away from the chips
        clear = surfaces.MULCH_LAWN_CLEARANCE_CM + 0.6
        in_hole = lambda roots: ((roots[:, 0] > -60.0 + clear) & (roots[:, 0] < 40.0 - clear)  # noqa: E731
                                 & (roots[:, 1] > -45.0 + clear) & (roots[:, 1] < 65.0 - clear))
        assert in_hole(whole).sum() > 20 and in_hole(cut).sum() == in_hole(whole).sum()


def _flat_mulch(item_id: str = "bed") -> object:
    return at(painted(polygon_record("MULCH", rectangle(200.0, 200.0), None, item_id=item_id,
                                     params={"seed": item_id, "surface_pattern": "MULCH"})), 0.0, 0.0)


def test_the_mulch_clearances_are_the_documented_numbers() -> None:
    """Pin the two numbers the FRs and ADR-087 state, independently of each other:
    the lawn clears 6.4 cm (2 cm spill + the widest 4.4 cm edge chip) and no chip
    reaches more than 5.9 cm past the outline (the 0.5 cm arc tolerance inside it)."""
    assert surfaces.MULCH_SPILL_CM == 2.0
    assert surfaces.EDGE_CHIP_WIDTH_CM[1] == 4.4
    assert pytest.approx(6.4) == surfaces.MULCH_LAWN_CLEARANCE_CM
    assert pytest.approx(5.9) == surfaces.MULCH_REACH_CM


def test_a_narrow_ring_slicing_a_chip_is_met_with_its_vertices_outside_the_chip() -> None:
    """2nd review of #1046: the edge-crossing half of ``_chips_meet_rings`` must see a
    thin surface that passes through a chip even when none of the ring's vertices is
    inside the chip and the chip's centre is outside the ring (the containment test
    alone must not pass this)."""
    bar = np.array([(-20.0, 0.5), (20.0, 0.5), (20.0, 0.75), (-20.0, 0.75)])
    met = surfaces._chips_meet_rings(
        np.array([[0.0, 0.0]]), np.array([[4.0, 2.0]]), np.array([0.0]), [bar], 0.0)
    assert met[0]
    clear = surfaces._chips_meet_rings(
        np.array([[0.0, 0.0]]), np.array([[4.0, 2.0]]), np.array([0.0]),
        [bar + np.array([0.0, 30.0])], 0.0)
    assert not clear[0]


def test_a_keyholed_cutout_does_not_treat_its_join_as_a_wall() -> None:
    """2nd review of #1046: ``context._keyhole`` joins a hole to the outline by a
    segment walked out and back. That doubled segment is not painted, so a chip wholly
    inside the opening may cross it; only the ring's real edges are walls."""
    ring = np.array([
        (0.0, 0.0), (80.0, 80.0),                       # bridge out to the hole
        (20.0, 80.0), (20.0, 20.0), (80.0, 20.0), (80.0, 80.0),
        (0.0, 0.0),                                     # bridge back
        (100.0, 0.0), (100.0, 100.0), (0.0, 100.0),
    ])
    walls = surfaces._wall_edges(ring)
    assert int((~walls).sum()) == 2                     # only the doubled bridge
    chip = surfaces._chips_meet_rings(
        np.array([[50.0, 50.0]]), np.array([[10.0, 10.0]]), np.array([0.0]), [ring], 0.0)
    assert not chip[0], "a chip inside the opening was rejected by the artificial join"



def _chip_centres(parts) -> np.ndarray:  # noqa: ANN001 - the built parts
    if not parts:
        return np.zeros((0, 2))
    (part,) = parts
    return _chips(part)[:, :, :2].mean(axis=1)


@pytest.mark.parametrize("bed_first", [True, False], ids=["under-lawn", "over-lawn"])
def test_a_mulch_bed_under_a_later_lawn_grows_no_chips(bed_first: bool) -> None:
    """3D review of #1046: a bed drawn before the lawn is hidden by it in 2D, but its
    chips lay on the grass in 3D. The later lawn is the bed's cut-out: no chip."""
    lawn = at(painted(polygon_record("LAWN", rectangle(800.0, 800.0), None, item_id="lawn")), 0.0, 0.0)
    bed = _flat_mulch()
    records = {r.item_id: r for r in ((bed, lawn) if bed_first else (lawn, bed))}
    with_context(records)
    assert bool(records["bed"].params.get("lawn_cutouts")) is bed_first
    chips = _chip_centres(REGISTRY.build(records["bed"]))
    assert (len(chips) == 0) is bed_first


def _chip_mesh_meets(parts, ring, margin: float) -> int:  # noqa: ANN001 - the built parts
    """How many chips' real meshes come within ``margin`` of ``ring`` (plan cm): a chip
    vertex inside or near it, or a ring vertex under the chip."""
    if not parts:
        return 0
    (part,) = parts
    poly = np.asarray(ring, dtype=np.float64)
    met = 0
    for chip in _chips(part)[:, :, :2]:
        near = any(point_in_ring(float(x), float(y), ring) for x, y in chip) \
            or float(_segment_gap(chip, poly).min()) < margin
        one = SimpleNamespace(mesh=SimpleNamespace(positions=chip))   # _under_chips reads x, y
        under = _under_chips(poly, one).any()
        met += bool(near or under)
    return met


def _segment_gap(points: np.ndarray, ring: np.ndarray) -> np.ndarray:
    a, edge = ring, np.roll(ring, -1, axis=0) - ring
    t = np.clip(((points[:, None] - a) * edge).sum(axis=2) / (edge * edge).sum(axis=1), 0.0, 1.0)
    return np.linalg.norm(points[:, None] - (a + t[..., None] * edge), axis=2).min(axis=1)


@pytest.mark.parametrize("offset", [0.0, 31.0], ids=["across", "1cm-beyond"])
def test_no_mulch_chip_lies_on_a_path_painted_over_the_bed(offset: float) -> None:
    """3D review of #1046: a gravel path painted across a bed kept the bed's chips on its
    gravel and kerb. 2nd review: a chip was tested by its centre alone, so a 14 cm chip
    centred 3 cm off the path lay across it, and a path 1 cm past the bed was no cut-out
    at all. No chip's MESH comes within ``MULCH_CUTOUT_CLEARANCE_CM`` of the path's
    stroke; the rest of the bed keeps its chips."""
    bed = _flat_mulch()
    y = 100.0 + offset if offset else 0.0     # the bed is 200 x 200 round the origin
    path = painted(line_record("PATH", ((-300.0, y), (300.0, y)), None, width=60.0,
                               style="GRAVEL_PATH", item_id="path"))
    records = {"bed": bed, "path": path}
    with_context(records)
    (stroke,) = records["bed"].params.get("lawn_cutouts")
    before = REGISTRY.build(bed)
    after = REGISTRY.build(records["bed"])
    margin = surfaces.MULCH_CUTOUT_CLEARANCE_CM - 1e-3
    assert _chip_mesh_meets(before, stroke, margin) > (10 if not offset else 2)   # the uncut bed's did …
    assert _chip_mesh_meets(after, stroke, margin) == 0                          # … the cut one's never
    assert len(_chip_centres(after)) > 0.5 * len(_chip_centres(before))
    # a path painted UNDER the bed is hidden by it: the bed keeps every chip
    records = {"path": path, "bed": bed}
    with_context(records)
    assert not records["bed"].params.get("lawn_cutouts")


@pytest.mark.parametrize(("mulch_cm", "cut"), [(5.0, True), (1.0, False)])
def test_a_raised_lawn_grows_no_blade_through_a_taller_raised_mulch(mulch_cm: float, cut: bool) -> None:
    """2nd review of #1046: a 2 cm lawn over a 5 cm mulch solid grew its blades on its
    top, through the mulch. A raised covering standing above a raised lawn cuts its blades
    out whatever their paint order; a lower one is under the lawn's top and cuts nothing."""
    lawn = at(painted(polygon_record("LAWN", rectangle(600.0, 600.0), 2.0, item_id="lawn")), 0.0, 0.0)
    mulch = at(painted(polygon_record("MULCH", rectangle(200.0, 200.0), mulch_cm, item_id="mulch",
                                      params={"seed": "mulch", "surface_pattern": "MULCH"})), 0.0, 0.0)
    for order in ((lawn, mulch), (mulch, lawn)):
        records = {r.item_id: r for r in order}
        with_context(records)
        assert bool(records["lawn"].params.get("lawn_cutouts")) is cut
        assert "lawn_blades" not in records["lawn"].params      # still no share of the plan's
        blades = next(p for p in REGISTRY.build(records["lawn"]) if p.name == surfaces.LAWN_BLADES)
        roots = _roots(blades)
        under = (np.abs(roots[:, 0]) < 100.0) & (np.abs(roots[:, 1]) < 100.0)
        assert (not under.any()) if cut else under.sum() > 100
        assert float(blades.mesh.positions[:, 2].min()) >= 2.0 - 1e-4     # they ride the lawn's top


def test_the_mulch_presets_stay_dark_enough_not_to_clip_at_noon() -> None:
    """3D review of #1046: the MULCH picture's bright chips reach several times its mean,
    and pine (#a87d52) and cedar (#9a5a3a) clipped 19 % and 16 % of their beds' pixels
    to white at noon on High (bark, its brightest channel 122, 3.5 %); at 138 they clip
    7.6 % and 7.1 %. Each preset's brightest channel stays at most 138; the four stay
    apart and recognised."""
    from PyQt6.QtGui import QColor

    from open_garden_planner.core.fill_patterns import (
        GRAVEL_COLOR_MATCH,
        MULCH_COLORS,
        mulch_color_key,
    )

    colours = {key: QColor(hex_rgb) for key, _name, hex_rgb in MULCH_COLORS}
    for key, colour in colours.items():
        assert max(colour.red(), colour.green(), colour.blue()) <= 138, key
        assert mulch_color_key(colour) == key
    rgb = {key: np.array([c.red(), c.green(), c.blue()], dtype=float) for key, c in colours.items()}
    for one in rgb:
        for other in rgb:
            if one < other:
                assert np.linalg.norm(rgb[one] - rgb[other]) > 2.0 * GRAVEL_COLOR_MATCH, (one, other)


# ── ponds ────────────────────────────────────────────────────────────────────


def test_a_pond_is_water_inside_a_stone_coping() -> None:
    record = dataclasses.replace(
        polygon_record("POND_POOL", rectangle(400.0, 300.0), None),
        params=Params({"seed": "pond", "paint_origin": (137.0, -42.0)}))
    water, coping = verify_builder(REGISTRY.builder_for("POND_POOL"), record, plan_margin_cm=10.0)
    assert (water.material_kind, water.name, water.tinted) == ("water", "water", False)
    assert water.fill_texture, "a ground pond shows the plan's water picture (#1273)"
    assert coping.material_kind == "vc" and not coping.tinted
    assert all(part.ground_detail and not part.casts_shadow for part in (water, coping))
    assert float(water.mesh.positions[:, 2].max()) == pytest.approx(surfaces.WATER_CM)
    assert float(coping.mesh.positions[:, 2].max()) == pytest.approx(surfaces.COPING_UP_CM)
    # the picture sits in the canvas's phase, like a raised pool's (#627)
    from open_garden_planner.core.scene3d import PATTERN_TILE_CM

    expected = (water.mesh.positions[:, :2] + np.asarray([137.0, -42.0])) / PATTERN_TILE_CM
    assert np.allclose(water.mesh.uvs, expected)


def test_a_round_pond_is_round_not_the_records_24_facets() -> None:
    record = circle_record("POND_POOL", 150.0, None)
    assert len(record.footprints[0]) < surfaces.ROUND_POND_SEGMENTS
    water, coping = verify_builder(REGISTRY.builder_for("POND_POOL"), record, plan_margin_cm=10.0)
    rim = coping.mesh.positions[np.isclose(coping.mesh.positions[:, 2], 0.0), :2]
    angles = np.unique(np.round(np.degrees(np.arctan2(rim[:, 1], rim[:, 0])), 3))
    assert len(angles) >= surfaces.ROUND_POND_SEGMENTS
    assert reach_outside(record) <= 10.0


def test_a_pond_the_user_gave_a_height_is_a_raised_pool() -> None:
    # a NON-zero anchor: the water's picture must sit in the canvas's phase, and with
    # (0, 0) a builder that dropped the origin would still compare equal
    record = dataclasses.replace(polygon_record("POND_POOL", rectangle(400.0, 300.0), 60.0),
                                 params=Params({"seed": "pond", "paint_origin": (137.0, -42.0)}))
    walls, water = verify_builder(REGISTRY.builder_for("POND_POOL"), record, plan_margin_cm=0.5)
    assert walls.casts_shadow and not walls.ground_detail
    assert float(walls.mesh.positions[:, 2].max()) == pytest.approx(60.0)
    assert 50.0 < float(water.mesh.positions[:, 2].max()) < 60.0
    # #627's manual pass: the water shows the plan's own water, not the flat fill
    # colour - the water shader samples the picture (uFill) and still lights it
    assert water.material_kind == "water" and water.fill_texture and not water.tinted
    # ... and it samples it with the plan's UVs: one texel would be a flat colour
    # (the render gate: luma std 17.25 with the plan UVs, 0.000 without - one texel)
    from open_garden_planner.core.scene3d import PATTERN_TILE_CM

    uvs = water.mesh.uvs
    assert np.ptp(uvs[:, 0]) > 0.5 and np.ptp(uvs[:, 1]) > 0.5
    expected = (water.mesh.positions[:, :2] + np.asarray([137.0, -42.0])) / PATTERN_TILE_CM
    assert np.allclose(uvs, expected)  # the cap's own rule, the anchor included


# ── lawns ────────────────────────────────────────────────────────────────────


def lawn(params=None, ring=None):
    return polygon_record("LAWN", ring if ring is not None else rectangle(800.0, 600.0), None,
                          params=params)


def blades_of(record) -> int:
    parts = REGISTRY.build(record)
    return sum(part.mesh.triangle_count for part in parts) // 3


def test_a_lawn_grows_blades_as_ground_detail() -> None:
    (blades,) = verify_builder(REGISTRY.builder_for("LAWN"), lawn(), plan_margin_cm=10.0)
    assert (blades.material_kind, blades.name) == ("grass", surfaces.LAWN_BLADES)
    assert blades.ground_detail and blades.tinted and not blades.casts_shadow
    assert 0.8 * 220.0 * 48.0 <= blades.mesh.triangle_count / 3 <= 1.2 * 220.0 * 48.0
    tips = blades.mesh.uvs[:, 0]
    assert np.round(np.unique(tips).astype(np.float64), 2).tolist() == [0.0, 0.45, 1.0]  # sway weight


def test_a_cutout_clears_the_blades_under_it_and_nothing_else() -> None:
    whole = blades_of(lawn())
    cut = ((-200.0, -150.0), (200.0, -150.0), (200.0, 150.0), (-200.0, 150.0))  # a quarter
    with_cut = blades_of(lawn({"lawn_cutouts": (cut,)}))
    assert with_cut == pytest.approx(0.75 * whole, rel=0.05)
    (part,) = REGISTRY.build(lawn({"lawn_cutouts": (cut,)}))
    roots = part.mesh.positions[::5, :2]
    assert not ((np.abs(roots[:, 0]) < 195.0) & (np.abs(roots[:, 1]) < 145.0)).any()


def test_the_plan_s_share_caps_a_lawn_s_blades() -> None:
    assert blades_of(lawn({"lawn_blades": 1000})) == pytest.approx(1000, rel=0.1)
    assert REGISTRY.build(lawn({"lawn_blades": 0})) == ()


@pytest.mark.parametrize("ring", [
    # a strip 10 km long and 20 cm wide, on the diagonal: 20 m2 of lawn in a 7 x 7 km box
    ((0.0, 0.0), (707_100.0, 707_100.0), (707_085.9, 707_114.1), (-14.1, 14.1)),
    # a strip 10 km long and 1 cm deep: a grid one row high
    ((0.0, 0.0), (1_000_000.0, 0.0), (1_000_000.0, 1.0), (0.0, 1.0)),
    # a round lawn of 16,000 edges, 2 km across: the point-in-ring work bounds the grid
    tuple((100_000.0 * np.cos(a), 100_000.0 * np.sin(a))
          for a in np.linspace(0.0, 2.0 * np.pi, 16_000, endpoint=False)),
], ids=["diagonal strip", "thin box", "many edges"])
def test_a_lawn_with_a_small_area_in_a_huge_box_grows_a_bounded_grid(
        ring, monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review of #388: the roots' grid lies over the bounding box, so its
    size is bounded by construction (``MAX_SWARD_GRID``, ``MAX_SWARD_WORK``), not by
    the lawn's area."""
    surfaces.clear_lawn_cache()
    calls: list[int] = []
    real = np.meshgrid

    def counting(*arrays, **kwargs):
        calls.append(int(np.prod([len(a) for a in arrays])))
        return real(*arrays, **kwargs)

    monkeypatch.setattr(np, "meshgrid", counting)
    try:
        parts = REGISTRY.build(polygon_record("LAWN", ring, None))
    finally:
        surfaces.clear_lawn_cache()
    bound = min(surfaces.MAX_SWARD_GRID, surfaces.MAX_SWARD_WORK // len(ring))
    assert calls and max(calls) <= bound
    assert sum(part.mesh.triangle_count for part in parts) <= 3 * surfaces.MAX_BLADES


def test_a_lawn_the_user_gave_a_height_is_a_solid_that_still_grows_its_blades() -> None:
    """#627's manual pass: a raised lawn was a flat textured slab - its blades are
    what made the ground lawn read as grass. The solid is the default one (tinted
    sides, fill cap) and the sward rides its new top."""
    record = polygon_record("LAWN", rectangle(800.0, 600.0), 20.0)
    parts = REGISTRY.build(record)
    sides, cap, blades = parts
    assert (sides.name, cap.name, blades.name) == ("lawn_sides", "lawn", "lawn_blades")
    assert cap.fill_texture and sides.tinted and blades.fill_texture is False
    assert 20.0 <= float(blades.mesh.positions[:, 2].min()) < 21.0  # rooted on the new top
    assert float(blades.mesh.positions[:, 2].max()) > 20.0
    assert blades.ground_detail and not blades.casts_shadow


def test_a_lawn_s_blades_are_remembered_by_its_own_geometry() -> None:
    surfaces.clear_lawn_cache()
    REGISTRY.build(lawn())
    REGISTRY.build(lawn({"lawn_cutouts": (((-10.0, -10.0), (10.0, -10.0), (0.0, 10.0)),)}))
    info = surfaces.sward_cache_info()
    assert info["misses"] == 1 and info["hits"] == 1  # the cut-out re-masks the same sward
    assert 0 < info["bytes"] <= surfaces.SWARD_CACHE_BYTES
    surfaces.clear_lawn_cache()
    assert surfaces.sward_cache_info() == {"hits": 0, "misses": 0, "entries": 0, "bytes": 0}


# ── lawn tufts (#1246) ───────────────────────────────────────────────────────


def _blade_pairs(roots: np.ndarray, near_cm: float = 12.0, far_cm: float = 100.0
                 ) -> tuple[tuple[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray]]:
    """Near blade pairs (i < j, at most ``near_cm`` apart, found through bucket
    neighbourhoods) and distant control pairs (at least ``far_cm`` apart, drawn
    deterministically)."""
    points = np.asarray(roots, dtype=np.float64)
    buckets: dict[tuple[int, int], list[int]] = {}
    for index, (x, y) in enumerate(np.floor(points / near_cm).astype(np.int64)):
        buckets.setdefault((int(x), int(y)), []).append(index)
    near_i: list[np.ndarray] = []
    near_j: list[np.ndarray] = []
    for (cx, cy), own in buckets.items():
        candidates = np.concatenate([np.asarray(other) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                                     if (other := buckets.get((cx + dx, cy + dy)))])
        mine = np.asarray(own)
        delta = points[mine][:, None, :] - points[candidates][None, :, :]
        close = (delta * delta).sum(axis=2) <= near_cm * near_cm
        close &= candidates[None, :] > mine[:, None]
        left, right = np.nonzero(close)
        if len(left):
            near_i.append(mine[left])
            near_j.append(candidates[right])
    near = (np.concatenate(near_i), np.concatenate(near_j))
    rng = np.random.default_rng(1246)
    first = rng.integers(0, len(points), 200_000)
    second = rng.integers(0, len(points), 200_000)
    ordered = first < second
    first, second = first[ordered], second[ordered]
    far = np.linalg.norm(points[first] - points[second], axis=1) >= far_cm
    return near, (first[far], second[far])


def _heading_dot(heading: np.ndarray, pair: tuple[np.ndarray, np.ndarray]) -> float:
    vectors = np.stack([np.cos(heading), np.sin(heading)], axis=1)
    return float((vectors[pair[0]] * vectors[pair[1]]).sum(axis=1).mean())


def _pair_correlation(values: np.ndarray, pair: tuple[np.ndarray, np.ndarray]) -> float:
    return float(np.corrcoef(values[pair[0]], values[pair[1]])[0, 1])


def test_lawn_tufts_keep_the_drawn_stream_heights_shades_counts_and_reach() -> None:
    """#1246: the grouping draws from the same stream after the six per-blade
    draws, so roots, lean, width and sway phase are untouched; the height and
    shade weights are the same multiset — individual irregularity, mean, minimum
    and maximum preserved — never moving a blade more than 8 % off its own draw;
    topology, vertex/index counts and the 10 cm broad-phase reach bound hold."""
    record = lawn({"seed": "tufts"})
    plain = surfaces._blades(record.footprints, record.holes, "tufts", None, tufted=False)
    roots, height, heading, lean, width, shade, phase = surfaces._blades(
        record.footprints, record.holes, "tufts", None)
    p_roots, p_height, _p_heading, p_lean, p_width, p_shade, p_phase = plain
    assert len(roots) > 1000
    assert np.array_equal(roots, p_roots)
    assert np.array_equal(lean, p_lean) and np.array_equal(width, p_width)
    assert np.array_equal(phase, p_phase)
    assert np.array_equal(np.sort(height), np.sort(p_height))
    assert np.array_equal(np.sort(shade), np.sort(p_shade))
    for values, reference in ((height, p_height), (shade, p_shade)):
        assert (values.mean(), values.min(), values.max()) == pytest.approx(
            (reference.mean(), reference.min(), reference.max()), rel=0.0, abs=1e-12)
    assert float(np.abs(height / p_height - 1).max()) <= surfaces.LAWN_TUFT_LIMIT + 1e-12
    assert float(np.abs(shade / p_shade - 1).max()) <= surfaces.LAWN_TUFT_LIMIT + 1e-12
    assert not np.array_equal(heading, plain[2])
    (part,) = REGISTRY.build(record)
    plain_sward = surfaces._grow(*plain)
    plain_part = surfaces._relief_part(
        (plain_sward.positions, plain_sward.normals, plain_sward.colors, plain_sward.uvs),
        surfaces._BLADE_CORNERS, 0.0, tinted=True)
    assert part.mesh.vertex_count == plain_part.mesh.vertex_count == 5 * len(roots)
    assert part.mesh.triangle_count == plain_part.mesh.triangle_count == 3 * len(roots)
    assert np.array_equal(part.mesh.indices, plain_part.mesh.indices)
    assert np.array_equal(part.mesh.uvs[:, 1], plain_part.mesh.uvs[:, 1])  # wind phase
    assert np.array_equal(np.sort(part.mesh.colors[:, 0]), np.sort(plain_part.mesh.colors[:, 0]))
    assert part.mesh.colors.mean(axis=0) == pytest.approx(
        plain_part.mesh.colors.mean(axis=0), rel=0.0, abs=1e-5)
    assert surfaces._grow(*surfaces._blades(
        record.footprints, record.holes, "tufts", None)).nbytes == plain_sward.nbytes
    blades = part.mesh.positions.astype(np.float64).reshape(-1, 5, 3)
    mesh_roots = blades[:, :2, :2].mean(axis=1)
    reach = np.linalg.norm(blades[:, 4, :2] - mesh_roots, axis=1)
    assert float(reach.max()) <= 0.45 * 1.3 * surfaces.BLADE_CM + 1e-4
    assert float(reach.max()) < 10.0     # the broad-phase margin verify_builder uses


def test_lawn_tufts_align_near_headings_against_distant_controls() -> None:
    """On a fixed lawn the grouped headings correlate with near neighbours
    (at most 12 cm) while distant controls (at least 1 m) and the ungrouped
    headings stay uncorrelated; the blades stay individual and no radial ring
    pattern appears."""
    record = lawn({"seed": "tufts"})
    plain = surfaces._blades(record.footprints, record.holes, "tufts", None, tufted=False)
    roots, _height, heading, _lean, _width, _shade, _phase = surfaces._blades(
        record.footprints, record.holes, "tufts", None)
    near, far = _blade_pairs(roots)
    assert len(near[0]) > 1000 and len(far[0]) > 5000
    base_near, base_far = _heading_dot(plain[2], near), _heading_dot(plain[2], far)
    near_cos, far_cos = _heading_dot(heading, near), _heading_dot(heading, far)
    assert abs(base_near) < 0.05 and abs(base_far) < 0.05
    assert near_cos > 0.15
    assert near_cos > base_near + 0.15
    assert abs(far_cos) < 0.05
    assert near_cos - far_cos > 0.15
    assert float(np.hypot(np.cos(heading).mean(), np.sin(heading).mean())) < 0.05
    radial = roots - roots.mean(axis=0)
    radial /= np.maximum(np.linalg.norm(radial, axis=1, keepdims=True), 1e-12)
    direction = np.stack([np.cos(heading), np.sin(heading)], axis=1)
    radial_share = float(((direction * radial).sum(axis=1) ** 2).mean())
    assert 0.35 < radial_share < 0.65     # isotropic ~0.5: neither radial nor tangential rings


def test_lawn_tufts_patch_height_and_value_without_a_tiling_echo() -> None:
    """The tuft field groups height (taller) and shade (a little darker) in the
    same soft patches — near pairs correlate, distant controls do not — and the
    incommensurate waves leave no positive echo or tiling peak beyond 20 cm."""
    record = lawn({"seed": "tufts"})
    plain = surfaces._blades(record.footprints, record.holes, "tufts", None, tufted=False)
    roots, height, heading, _lean, _width, shade, _phase = surfaces._blades(
        record.footprints, record.holes, "tufts", None)
    near, far = _blade_pairs(roots)
    assert _pair_correlation(height, near) > _pair_correlation(plain[1], near) + 0.03
    assert abs(_pair_correlation(plain[1], near)) < 0.06 and abs(_pair_correlation(height, far)) < 0.05
    assert _pair_correlation(shade, near) > _pair_correlation(plain[5], near) + 0.2
    assert abs(_pair_correlation(plain[5], near)) < 0.06 and abs(_pair_correlation(shade, far)) < 0.05
    assert float(np.corrcoef(height, shade)[0, 1]) < -0.1     # the tall side is darker
    assert float(np.corrcoef(height[near[0]], shade[near[1]])[0, 1]) < -0.05
    rng = np.random.default_rng(1246)
    first = rng.integers(0, len(roots), 150_000)
    second = rng.integers(0, len(roots), 150_000)
    apart = first != second
    first, second = first[apart], second[apart]
    distance = np.linalg.norm(roots[first] - roots[second], axis=1)
    vectors = np.stack([np.cos(heading), np.sin(heading)], axis=1)
    for low, high in ((20.0, 40.0), (40.0, 60.0), (60.0, 120.0), (120.0, 300.0),
                      (300.0, 800.0)):
        band = (distance >= low) & (distance < high)
        assert int(band.sum()) > 200
        assert abs(float(np.corrcoef(height[first[band]], height[second[band]])[0, 1])) < 0.08
        assert abs(float(np.corrcoef(shade[first[band]], shade[second[band]])[0, 1])) < 0.08
        assert abs(float((vectors[first[band]] * vectors[second[band]]).sum(axis=1).mean())) < 0.08


@pytest.mark.parametrize("ring", [
    pytest.param(rectangle(30.0, 30.0), id="tiny-square"),
    pytest.param(rectangle(100.0, 50.0), id="small-bed"),
    pytest.param(((-1000.0, -10.0), (1000.0, -10.0), (1000.0, 10.0), (-1000.0, 10.0)),
                 id="narrow-strip"),
])
def test_lawn_tufts_stay_bounded_on_small_plots_and_narrow_strips(ring) -> None:
    record = polygon_record("LAWN", ring, None, params={"seed": "small"})
    plain = surfaces._blades(record.footprints, record.holes, "small", None, tufted=False)
    roots, height, heading, lean, width, shade, phase = surfaces._blades(
        record.footprints, record.holes, "small", None)
    assert len(roots) == len(plain[0]) > 0
    for got, want in ((roots, plain[0]), (lean, plain[3]), (width, plain[4]), (phase, plain[6])):
        assert np.array_equal(got, want)
    assert np.all(np.isfinite(np.concatenate([height, heading, shade])))
    assert float(np.abs(height / plain[1] - 1).max()) <= surfaces.LAWN_TUFT_LIMIT + 1e-12
    assert height.mean() == pytest.approx(plain[1].mean(), rel=0.005)
    assert float(height.min()) >= surfaces.BLADE_CM * 0.7 - 1e-9
    assert float(height.max()) <= surfaces.BLADE_CM * 1.3 + 1e-9
    assert np.array_equal(np.sort(shade), np.sort(plain[5]))
    (part,) = verify_builder(REGISTRY.builder_for("LAWN"), record, plan_margin_cm=10.0)
    assert part.mesh.vertex_count == 5 * len(roots)
    assert part.mesh.triangle_count == 3 * len(roots)


def test_moss_and_meadow_keep_their_own_swaths(monkeypatch: pytest.MonkeyPatch) -> None:
    """#1246 applies only to the ordinary lawn: moss and a flower meadow never
    call ``_tufts``; moss's blades stay its exact plain draws and the meadow's
    stay ``_meadow``'s own blades and heads."""
    surfaces.clear_lawn_cache()
    try:
        called: list[str] = []
        original = surfaces._tufts

        def spy(*args, **kwargs):
            called.append("tufts")
            return original(*args, **kwargs)

        monkeypatch.setattr(surfaces, "_tufts", spy)
        moss = polygon_record("LAWN", rectangle(400.0, 300.0), None,
                              params={"seed": "moss", "surface_pattern": surfaces.MOSS_PATTERN})
        meadow = polygon_record("LAWN", rectangle(400.0, 300.0), None,
                                params={"seed": "meadow", "surface_pattern": surfaces.MEADOW_PATTERN})
        (moss_blades,) = REGISTRY.build(moss)
        meadow_blades, flowers = REGISTRY.build(meadow)
        assert called == []
        plain_moss = surfaces._grow(*surfaces._blades(
            moss.footprints, moss.holes, "moss", None, surfaces.MOSS_BLADE_CM,
            surfaces.MOSS_BLADES_PER_M2, tufted=False))
        assert np.array_equal(moss_blades.mesh.positions, plain_moss.positions.reshape(-1, 3))
        assert np.array_equal(moss_blades.mesh.colors, plain_moss.colors.reshape(-1, 4))
        assert np.array_equal(moss_blades.mesh.uvs, plain_moss.uvs.reshape(-1, 2))
        roots, rng = surfaces._rooted(meadow.footprints, meadow.holes, "meadow", None)
        expected = surfaces._meadow(roots, rng)
        assert np.array_equal(meadow_blades.mesh.positions, expected.positions.reshape(-1, 3))
        assert np.array_equal(meadow_blades.mesh.uvs, expected.uvs.reshape(-1, 2))
        assert flowers.name == surfaces.LAWN_BLADES and flowers.mesh.triangle_count > 0
        assert called == []
        REGISTRY.build(lawn({"seed": "plain"}))
        assert called == ["tufts"]
    finally:
        surfaces.clear_lawn_cache()


@pytest.mark.parametrize("holed", [False, True], ids=["plain", "with-hole"])
def test_lawn_tufts_keep_roots_out_of_cutouts_and_ride_a_raised_top(holed: bool) -> None:
    hole = ((-50.0, -40.0), (-50.0, 60.0), (40.0, 60.0), (40.0, -40.0))
    record = polygon_record("LAWN", rectangle(400.0, 300.0), 20.0, params={"seed": "raised"})
    if holed:
        record = dataclasses.replace(record, holes=((hole,),))
    plain = surfaces._blades(record.footprints, record.holes, "raised", None, tufted=False)
    grouped = surfaces._blades(record.footprints, record.holes, "raised", None)
    assert np.array_equal(grouped[0], plain[0]) and len(grouped[0]) > 100
    if holed:
        assert not surfaces._inside(grouped[0], np.asarray(hole, dtype=np.float64)).any()
    cut = ((-80.0, -60.0), (80.0, -60.0), (80.0, 60.0), (-80.0, 60.0))
    cut_record = dataclasses.replace(record, params=record.params.merged({"lawn_cutouts": (cut,)}))
    sides, cap, blades = REGISTRY.build(cut_record)
    assert (sides.name, cap.name, blades.name) == ("lawn_sides", "lawn", surfaces.LAWN_BLADES)
    assert blades.ground_detail and not blades.casts_shadow and blades.tinted
    points = blades.mesh.positions.astype(np.float64).reshape(-1, 5, 3)
    assert 20.0 <= float(points[..., 2].min()) < 21.0
    assert float(points[..., 2].max()) > 20.0
    cut_mask = surfaces._inside(grouped[0], np.asarray(cut, dtype=np.float64))
    assert int(cut_mask.sum()) > 20
    assert len(points) == int((~cut_mask).sum())
    roots = points[:, 0:2, :2].mean(axis=1)
    assert not surfaces._inside(roots, np.asarray(cut, dtype=np.float64)).any()
    reach = np.linalg.norm(points[:, 4, :2] - roots, axis=1)
    assert float(reach.max()) <= 0.45 * 1.3 * surfaces.BLADE_CM + 1e-4 < 10.0


# ── a flower meadow (#940): a lawn whose fill pattern is WILDFLOWER ──────────


def meadow(params=None, ring=None, height=None):
    return polygon_record("LAWN", ring if ring is not None else rectangle(800.0, 600.0), height,
                          params={"seed": "meadow", "surface_pattern": surfaces.MEADOW_PATTERN, **(params or {})})


def _heads(part) -> np.ndarray:  # noqa: ANN001 - a MeshPart
    """Each head's vertices: its polygon's corners, then its eye's."""
    return part.mesh.positions.astype(np.float64).reshape(-1, surfaces.HEAD_VERTICES, 3)


def _rims(heads: np.ndarray) -> np.ndarray:
    return heads[:, :surfaces.HEAD_PETALS]


def test_a_wildflower_lawn_is_a_meadow_of_taller_blades_and_flower_heads() -> None:
    blades, flowers = verify_builder(REGISTRY.builder_for("LAWN"), meadow(), plan_margin_cm=10.0)
    for part in (blades, flowers):  # the same name: the engine shows both from High, sways and lights both
        assert (part.material_kind, part.name) == ("grass", surfaces.LAWN_BLADES)
        assert part.ground_detail and not part.casts_shadow and not part.fill_texture
    assert blades.tinted and not flowers.tinted  # the heads carry their own colours
    # the plan's blade density, the same as a lawn's — one in MEADOW_FLOWER_EVERY a stem
    count = blades.mesh.triangle_count // 3
    assert 0.8 * 220.0 * 48.0 <= count <= 1.2 * 220.0 * 48.0
    heads = _heads(flowers)
    assert len(heads) == pytest.approx(count / surfaces.MEADOW_FLOWER_EVERY, rel=0.15)
    assert flowers.mesh.triangle_count == surfaces.HEAD_TRIANGLES * len(heads)
    # taller: a lawn's blades end below 10 cm, a meadow's stand about 24 cm, up to its top
    tips = blades.mesh.positions.astype(np.float64).reshape(-1, 5, 3)[:, 4, 2]
    lawn_top = max(float(part.mesh.positions[:, 2].max()) for part in REGISTRY.build(lawn()))
    assert lawn_top < 10.0 and 20.0 < float(np.median(tips)) < 28.0
    assert float(heads[:, :, 2].max()) <= surfaces.MEADOW_TOP_CM
    # the heads stand over the grass, each on the tip of a stem
    assert float(np.median(_rims(heads).mean(axis=1)[:, 2])) > float(np.percentile(tips, 75))
    stem_tips = blades.mesh.positions.astype(np.float64).reshape(-1, 5, 3)[:, 4]
    centres = _rims(heads).mean(axis=1)    # the rim's middle is the stem's tip
    gap = np.linalg.norm(centres[:, None, :] - stem_tips[None, :, :], axis=2).min(axis=1)
    assert float(gap.max()) < 0.01
    # every vertex of a head sways with its stem: one uv a head; and one normal a head,
    # one colour a triangle (a far head is a sliver: nothing to extrapolate across it)
    uvs = flowers.mesh.uvs.reshape(len(heads), -1, 2)
    assert np.all(uvs == uvs[:, :1])
    normals = flowers.mesh.normals.reshape(len(heads), -1, 3)
    assert np.all(normals == normals[:, :1])
    corners = flowers.mesh.colors[flowers.mesh.indices]
    assert np.all(corners == corners[:, :1])
    # the eye stands over the dome's apex, inside the rim
    eye, middle = heads[:, surfaces.HEAD_PETALS:], centres[:, None, :]
    assert np.all(eye.mean(axis=1)[:, 2] > centres[:, 2] + 0.1)
    reach = np.linalg.norm(eye - middle, axis=2).max(axis=1)
    assert np.all(reach < np.linalg.norm(_rims(heads) - middle, axis=2).min(axis=1))


@pytest.mark.parametrize("drift", [0.0, surfaces.MEADOW_DRIFT])
def test_a_meadow_s_flowers_are_the_2d_sprites_colours_in_their_shares(
        drift: float, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without drifts every kind takes its share; with them (the default) a kind grows
    in patches, so a 20 x 15 m sample strays from the shares, but every kind is there."""
    monkeypatch.setattr(surfaces, "MEADOW_DRIFT", drift)
    surfaces.clear_lawn_cache()
    (_blades, flowers) = REGISTRY.build(meadow(ring=rectangle(2000.0, 1500.0)))
    surfaces.clear_lawn_cache()
    petals, centres = surfaces.flower_colours()
    colours = flowers.mesh.colors.astype(np.float64).reshape(-1, surfaces.HEAD_VERTICES, 4)[:, :, :3]
    rim, middle = colours[:, 1], colours[:, -1]   # a corner's petal colour, the eye's centre colour

    def kind_of(colour, table):  # the entry whose colour this is, times the head's brightness
        ratio = colour[:, None, :] / table[None, :, :]
        spread = ratio.max(axis=2) - ratio.min(axis=2)
        return spread.argmin(axis=1), spread.min(axis=1), ratio.mean(axis=2)[np.arange(len(colour)), spread.argmin(axis=1)]

    kind, spread, bright = kind_of(rim, petals)
    assert float(spread.max()) < 1e-4
    assert bright.min() >= 0.9 - 1e-6 and bright.max() <= 1.05 + 1e-6
    assert np.allclose(middle, centres[kind] * bright[:, None], atol=1e-5)  # its centre, the same entry
    shares = np.bincount(kind, minlength=len(surfaces.MEADOW_FLOWERS)) / len(kind)
    wanted = np.asarray([share for _key, share, _radius in surfaces.MEADOW_FLOWERS])
    assert np.allclose(shares, wanted / wanted.sum(), atol=0.025 if drift == 0.0 else 0.06)
    assert shares.min() > 0.04
    from open_garden_planner.core.plant_art import FLOWERS
    from open_garden_planner.core.scene3d.color import srgb_to_linear

    assert np.allclose(petals, [srgb_to_linear(FLOWERS[key][0]) for key, _s, _r in surfaces.MEADOW_FLOWERS])


def test_a_cut_out_takes_a_meadow_s_flowers_with_their_stems() -> None:
    cut = ((-200.0, -150.0), (200.0, -150.0), (200.0, 150.0), (-200.0, 150.0))  # a quarter
    whole = _heads(REGISTRY.build(meadow())[1])
    blades, flowers = REGISTRY.build(meadow({"lawn_cutouts": (cut,)}))
    heads = _heads(flowers)

    def under(points, margin):   # a stem's tip (its rim's middle) is at most STEM_REACH_CM off its root
        return (np.abs(points[:, 0]) < 200.0 + margin) & (np.abs(points[:, 1]) < 150.0 + margin)

    reach = surfaces.STEM_REACH_CM + 0.01
    assert not under(_rims(heads).mean(axis=1), -reach).any()
    tips = _rims(whole).mean(axis=1)
    # every head whose stem is surely outside stays, every one surely inside goes
    assert int((~under(tips, reach)).sum()) <= len(heads) <= int((~under(tips, -reach)).sum())
    assert len(heads) < len(whole)
    assert blades.tinted and not flowers.tinted


def test_a_raised_meadow_s_flowers_ride_its_top() -> None:
    sides, cap, blades, flowers = REGISTRY.build(meadow(height=20.0))
    assert (sides.name, cap.name) == ("lawn_sides", "lawn")
    assert 20.0 <= float(blades.mesh.positions[:, 2].min()) < 21.0
    assert float(flowers.mesh.positions[:, 2].min()) > 20.0 + surfaces.MEADOW_BLADE_CM


def test_a_meadow_without_a_share_of_the_plan_s_blades_grows_nothing() -> None:
    assert REGISTRY.build(meadow({"lawn_blades": 0})) == ()
    blades, flowers = REGISTRY.build(meadow({"lawn_blades": 600}))
    assert blades.mesh.triangle_count // 3 == pytest.approx(600, rel=0.1)
    assert len(_heads(flowers)) == pytest.approx(600 / surfaces.MEADOW_FLOWER_EVERY, rel=0.35)


@pytest.mark.parametrize("pattern", [None, "GRASS", "SOLID", "CLAY", "wildflower"])
def test_only_wildflower_makes_a_meadow_and_a_lawn_stays_the_lawn_it_was(pattern) -> None:
    """Every other lawn builds exactly what it built before #940 — the plain blades,
    array for array."""
    params = {} if pattern is None else {"surface_pattern": pattern}
    built = REGISTRY.build(lawn({"seed": "same", **params}))
    plain = REGISTRY.build(lawn({"seed": "same"}))
    assert len(built) == len(plain) == 1 and built[0] == plain[0]
    assert not surfaces.is_meadow(lawn(params))


@pytest.mark.parametrize("kind", ["TERRACE_PATIO", "DRIVEWAY"])
def test_another_surface_with_the_wildflower_pattern_is_no_meadow(kind) -> None:
    def build(pattern):
        return REGISTRY.build(polygon_record(kind, rectangle(500.0, 400.0), None,
                                             params={"seed": "t", "surface_pattern": pattern}))

    assert build(surfaces.MEADOW_PATTERN) == build("STONE")
    assert not surfaces.is_meadow(polygon_record(kind, rectangle(500.0, 400.0), None,
                                                 params={"surface_pattern": surfaces.MEADOW_PATTERN}))


def test_the_sward_memory_keeps_a_meadow_apart_from_a_lawn() -> None:
    surfaces.clear_lawn_cache()
    plain = REGISTRY.build(lawn({"seed": "s"}))
    flowered = REGISTRY.build(meadow({"seed": "s"}))
    assert surfaces.sward_cache_info()["misses"] == 2  # the same outline, seed and share: two swards
    assert REGISTRY.build(lawn({"seed": "s"})) == plain and REGISTRY.build(meadow({"seed": "s"})) == flowered
    info = surfaces.sward_cache_info()
    assert (info["hits"], info["entries"]) == (2, 2)
    assert info["bytes"] > surfaces._sward((rectangle(800.0, 600.0),), (), "s", None).nbytes
    surfaces.clear_lawn_cache()


def test_a_meadow_s_triangles_are_the_lawn_s_and_its_heads_at_most() -> None:
    """The budget: the same blades as a lawn of the same share (the plan's
    ``MAX_PLAN_BLADES`` bounds them), and a head on at most one blade in
    ``MEADOW_FLOWER_EVERY / (1 + MEADOW_RICHNESS)`` — measured: +18 to +24 % on 15 x 10 m."""
    ring = rectangle(1500.0, 1000.0)
    (plain,) = REGISTRY.build(lawn({"seed": "budget"}, ring=ring))
    blades, flowers = REGISTRY.build(meadow({"seed": "budget"}, ring=ring))
    assert blades.mesh.triangle_count == plain.mesh.triangle_count
    most = surfaces.HEAD_TRIANGLES * (plain.mesh.triangle_count // 3) * (1.0 + surfaces.MEADOW_RICHNESS) \
        / surfaces.MEADOW_FLOWER_EVERY
    assert flowers.mesh.triangle_count <= most
    assert blades.mesh.triangle_count + flowers.mesh.triangle_count <= 1.3 * plain.mesh.triangle_count


def test_two_meadows_are_no_clones() -> None:
    first, second = (REGISTRY.build(meadow({"seed": seed})) for seed in ("one", "two"))
    for a, b in zip(first, second, strict=True):
        assert a.mesh.positions.shape != b.mesh.positions.shape or not np.array_equal(a.mesh.positions, b.mesh.positions)


def test_the_sward_memory_is_capped_in_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    surfaces.clear_lawn_cache()
    one = surfaces._sward((rectangle(800.0, 600.0),), (), "a", None).nbytes
    monkeypatch.setattr(surfaces, "SWARD_CACHE_BYTES", int(2.5 * one))
    for seed in "bcdef":
        surfaces._sward((rectangle(800.0, 600.0),), (), seed, None)
    info = surfaces.sward_cache_info()
    assert info["entries"] == 2 and info["bytes"] <= 2.5 * one
    surfaces.clear_lawn_cache()


# ── the context pass ─────────────────────────────────────────────────────────


def painted(record):
    return dataclasses.replace(record, material=Material(record.kind, (90, 160, 70, 255), paint=Paint()))


def at(record, east: float, north: float, rotation: float = 0.0):
    return dataclasses.replace(record, transform=Transform(east, north, rotation))


def test_a_house_s_door_faces_the_nearest_path_and_a_garage_s_the_driveway() -> None:
    house = at(polygon_record("HOUSE", rectangle(900.0, 540.0), 450.0, item_id="house"), 0.0, 0.0)
    garage = at(polygon_record("GARAGE_SHED", rectangle(400.0, 300.0), 250.0, item_id="garage"),
                2000.0, 0.0)
    path = at(line_record("PATH", ((-200.0, 0.0), (200.0, 0.0)), None, width=80.0, item_id="path"),
              0.0, -800.0)  # south of both
    drive = at(polygon_record("DRIVEWAY", rectangle(300.0, 300.0), None, item_id="drive"), 2000.0, 900.0)
    records = {r.item_id: r for r in (house, garage, path, drive)}
    with_context(records)
    assert records["house"].params["door_wall"] == 0       # the south wall
    assert records["garage"].params["door_wall"] == 2      # the north wall: the driveway first


def test_a_turned_house_reads_the_path_in_its_own_frame() -> None:
    house = at(polygon_record("HOUSE", rectangle(900.0, 540.0), 450.0, item_id="house"), 0.0, 0.0, 90.0)
    path = at(line_record("PATH", ((-100.0, 0.0), (100.0, 0.0)), None, width=80.0, item_id="path"),
              0.0, -800.0)
    records = {r.item_id: r for r in (house, path)}
    with_context(records)
    # turned 90° counter-clockwise, the house's local +x faces the scene's north: the path in
    # the scene's south lies on its local -x side — wall 3 (walls 0..3: south, east, north, west)
    assert records["house"].params["door_wall"] == 3


def test_moving_a_house_along_its_path_keeps_its_door_param() -> None:
    path = at(line_record("PATH", ((-2000.0, 0.0), (2000.0, 0.0)), None, width=80.0, item_id="path"),
              0.0, -800.0)
    params = []
    for east in (0.0, 137.25, 500.0):
        house = at(polygon_record("HOUSE", rectangle(900.0, 540.0), 450.0, item_id="house"), east, 0.0)
        records = {r.item_id: r for r in (house, path)}
        with_context(records)
        params.append(records["house"].params)
    assert params[0] == params[1] == params[2]


def test_a_lawn_is_cut_by_flat_items_painted_above_it_and_by_enclosed_buildings() -> None:
    lawn_record = painted(at(polygon_record("LAWN", rectangle(2000.0, 2000.0), None, item_id="lawn"), 0.0, 0.0))
    under = painted(at(polygon_record("TERRACE_PATIO", rectangle(200.0, 200.0), None, item_id="under"),
                       -500.0, 0.0))
    above = painted(at(polygon_record("TERRACE_PATIO", rectangle(200.0, 200.0), None, item_id="above"),
                       500.0, 0.0))
    tree = painted(at(polygon_record("TREE", rectangle(100.0, 100.0), 400.0, item_id="tree"), 0.0, 500.0))
    table = painted(at(polygon_record("TABLE_RECTANGULAR", rectangle(150.0, 100.0), 75.0, item_id="table"),
                       0.0, -500.0))
    greenhouse = at(polygon_record("GREENHOUSE", rectangle(300.0, 200.0), 220.0, item_id="glass"), 0.0, 0.0)
    far = painted(at(polygon_record("TERRACE_PATIO", rectangle(200.0, 200.0), None, item_id="far"), 9000.0, 0.0))
    records = {r.item_id: r for r in (greenhouse, under, lawn_record, above, tree, table, far)}
    with_context(records)
    cutouts = records["lawn"].params["lawn_cutouts"]
    centres = sorted((round(float(np.mean([p[0] for p in ring]))), round(float(np.mean([p[1] for p in ring]))))
                     for ring in cutouts)
    assert centres == [(0, 0), (500, 0)]  # the terrace above and the greenhouse (drawn below it)
    assert {"HOUSE", "GARAGE_SHED", "TOOL_SHED", "GREENHOUSE"} == ENCLOSED_KINDS


def _blade_roots_cut(cutter) -> tuple[np.ndarray, np.ndarray]:  # noqa: ANN001 - a Record
    """A lawn under ``cutter``: the roots of its blades with and without the cut-out."""
    lawn_record = painted(at(polygon_record("LAWN", rectangle(2400.0, 2400.0), None, item_id="lawn"), 0.0, 0.0))
    records = {"lawn": lawn_record, cutter.item_id: painted(cutter)}
    with_context(records)
    cut = records["lawn"]
    whole = dataclasses.replace(cut, params=Params({k: v for k, v in cut.params.items() if k != "lawn_cutouts"}))
    return tuple(_roots(next(part for part in REGISTRY.build(record) if part.name == surfaces.LAWN_BLADES))
                 for record in (whole, cut))


def _roots(part) -> np.ndarray:  # noqa: ANN001 - a MeshPart
    """Where each blade stands: the middle of its vertices on the ground (5 a blade)."""
    blades = part.mesh.positions.astype(np.float64).reshape(-1, 5, 3)
    base = blades[:, :, 2] <= blades[:, :, 2].min(axis=1, keepdims=True) + 1e-6
    return np.stack([(blades[..., axis] * base).sum(axis=1) / base.sum(axis=1) for axis in (0, 1)], axis=1)


def test_no_blade_grows_through_a_pond_s_coping() -> None:
    """3D review of #388: blades rooted under the coping's 7 cm overhang grew through it."""
    pond = circle_record("POND_POOL", 300.0, None, item_id="pond")
    whole, cut = _blade_roots_cut(pond)
    reach = np.hypot(cut[:, 0], cut[:, 1])
    assert reach.min() >= 300.0 + POND_CLEARANCE_CM - 0.6  # the grown ring's arcs (0.5 cm)
    assert POND_CLEARANCE_CM == surfaces.COPING_OUT_CM + 2.0
    kept = np.hypot(whole[:, 0], whole[:, 1])
    assert ((kept > 300.0) & (kept < 300.0 + surfaces.COPING_OUT_CM)).sum() > 10  # there were some


@pytest.mark.parametrize("style", ["GRAVEL_PATH", "DIRT_PATH", "PAVED_PATH"])
def test_a_gravel_or_dirt_path_s_cutout_has_the_round_ends_the_canvas_paints(style) -> None:
    """3D review of #388: the canvas paints a gravel and a dirt path with round caps half
    a width past each end; the square-ended outline let blades grow there."""
    path = line_record("PATH", ((-500.0, 0.0), (500.0, 0.0)), None, width=80.0, style=style, item_id="p")
    _whole, cut = _blade_roots_cut(path)
    beyond_end = (cut[:, 0] > 505.0) & (cut[:, 0] < 535.0) & (np.abs(cut[:, 1]) < 10.0)
    assert bool(beyond_end.any()) is (style == "PAVED_PATH"), style  # a paved path ends square
    assert not ((np.abs(cut[:, 0]) < 500.0) & (np.abs(cut[:, 1]) < 40.0)).any()
    assert style in ROUND_PATH_STYLES or style == "PAVED_PATH"


def test_a_closed_gravel_loop_keeps_its_outline() -> None:
    """A loop's rounded stroke would be two rings, and a cut-out ring is filled: the
    garden inside the loop would lose its blades. A loop keeps its outline."""
    loop = line_record("PATH", CLOSED_PATH, None, width=80.0, style="GRAVEL_PATH", item_id="loop")
    _whole, cut = _blade_roots_cut(loop)
    inside = (np.abs(cut[:, 0]) < 300.0) & (np.abs(cut[:, 1]) < 200.0)
    assert inside.any(), "the blades inside the loop stay"


@pytest.mark.parametrize("kind,cuts", [("PERGOLA", False), ("PARASOL", False), ("HAMMOCK", False),
                                       ("SWING", False), ("WATER_TAP", False), ("PLANTER_POT", True),
                                       ("FIRE_PIT", True), ("COLD_FRAME", True)])
def test_an_object_cuts_the_lawn_only_where_it_covers_the_ground(kind, cuts) -> None:
    """Senior review of #388: an object that had no height was BUILT (at an illustrative
    height, its default since the owner's second pass) and so no longer painted, but
    its outline still cut the lawn — a pergola
    left 12 m² of bald lawn, a parasol 6 m². Only an object that covers its footprint
    at the ground cuts it, with a height or without one."""
    for height in (None, 30.0):   # round 2: a cold frame's soil is a few cm up, with a height too
        lawn_record = painted(at(polygon_record("LAWN", rectangle(2000.0, 2000.0), None, item_id="lawn"),
                                 0.0, 0.0))
        thing = painted(at(polygon_record(kind, rectangle(200.0, 200.0), height, item_id="thing"), 300.0, 0.0))
        records = {r.item_id: r for r in (thing, lawn_record)}   # drawn under the lawn, even
        with_context(records)
        assert ("lawn_cutouts" in records["lawn"].params) is cuts, height
    assert GROUND_COVERING_KINDS <= OBJECT_KINDS


def test_the_cutouts_are_in_the_lawn_s_own_frame() -> None:
    lawn_record = painted(at(polygon_record("LAWN", rectangle(2000.0, 2000.0), None, item_id="lawn"),
                             1000.0, 1000.0, 90.0))
    path = painted(at(polygon_record("TERRACE_PATIO", rectangle(100.0, 100.0), None, item_id="t"),
                      1500.0, 1000.0))  # 500 east of the lawn's centre
    records = {r.item_id: r for r in (lawn_record, path)}
    with_context(records)
    (ring,) = records["lawn"].params["lawn_cutouts"]
    centre = np.mean(np.asarray(ring), axis=0)
    assert np.allclose(centre, (0.0, -500.0), atol=1e-6)  # east of it is its local -y, turned 90°


def test_the_plan_s_blades_are_shared_and_none_is_wasted() -> None:
    big = painted(at(polygon_record("LAWN", rectangle(6000.0, 6000.0), None, item_id="big"), 0.0, 0.0))
    small = painted(at(polygon_record("LAWN", rectangle(600.0, 600.0), None, item_id="small"), 9000.0, 0.0))
    records = {r.item_id: r for r in (big, small)}
    with_context(records)
    a, b = records["big"].params["lawn_blades"], records["small"].params["lawn_blades"]
    assert a + b <= MAX_PLAN_BLADES and a == surfaces.MAX_BLADES  # the big lawn: capped
    assert b == int(220.0 * 36.0)  # the small one gets its own density from what the big one cannot use


def test_a_raised_lawn_takes_no_share_of_the_plan_s_blades() -> None:
    """A lawn with a height is the plain prism and grows no blades, yet it took a share:
    beside a raised 30 x 30 m lawn the real one got 30,000 blades, alone 36,000
    (senior review of #388, round 4)."""
    real = painted(at(polygon_record("LAWN", rectangle(3000.0, 3000.0), None, item_id="real"), 0.0, 0.0))
    raised = painted(at(polygon_record("LAWN", rectangle(3000.0, 3000.0), 50.0, item_id="raised"), 4000.0, 0.0))
    records = {r.item_id: r for r in (real, raised)}
    with_context(records)
    assert records["real"].params["lawn_blades"] == surfaces.MAX_BLADES
    assert "lawn_blades" not in records["raised"].params and "lawn_cutouts" not in records["raised"].params


def test_lawns_past_the_plan_budget_share_it_by_area() -> None:
    lawns = [painted(at(polygon_record("LAWN", rectangle(side, side), None, item_id=f"l{i}"), 10_000.0 * i, 0.0))
             for i, side in enumerate((1500.0, 1500.0, 3000.0))]
    records = {r.item_id: r for r in lawns}
    with_context(records)
    blades = [records[f"l{i}"].params["lawn_blades"] for i in range(3)]
    assert sum(blades) <= MAX_PLAN_BLADES and sum(blades) >= MAX_PLAN_BLADES - 3
    assert blades[0] == blades[1] and blades[2] == pytest.approx(min(surfaces.MAX_BLADES, 4 * blades[0]), abs=4)


def test_too_many_cutouts_keep_the_largest() -> None:
    lawn_record = painted(at(polygon_record("LAWN", rectangle(40000.0, 40000.0), None, item_id="lawn"), 0.0, 0.0))
    records = {"lawn": lawn_record}
    for index in range(MAX_CUTOUTS + 20):
        size = 50.0 + index
        records[f"t{index}"] = painted(at(polygon_record("TERRACE_PATIO", rectangle(size, size), None,
                                                         item_id=f"t{index}"), 300.0 * (index % 50), 300.0 * (index // 50)))
    with_context(records)
    kept = records["lawn"].params["lawn_cutouts"]
    assert len(kept) == MAX_CUTOUTS
    smallest_kept = min(abs(np.ptp(np.asarray(ring)[:, 0])) for ring in kept)
    assert smallest_kept >= 50.0 + 20 - 1e-6


def test_the_context_params_are_build_only() -> None:
    assert {"door_wall", "hedge_leaves", "lawn_cutouts", "lawn_blades", "roof_style",
            "roof_pitch_deg", "roof_overhang_cm", "surface_pattern",
            "surface_fill_transform", "windows_lit", "traits3d_override",
            } == BUILD_ONLY_PARAMS   # #806: lit windows are geometry, not paint
    lawn_record = polygon_record("LAWN", rectangle(800.0, 600.0), None)
    cut = dataclasses.replace(lawn_record, params=lawn_record.params.merged({"lawn_cutouts": ()}))
    assert not lawn_record.same_geometry(cut) and lawn_record.same_ground_geometry(cut)
    moved = dataclasses.replace(lawn_record, footprints=(rectangle(801.0, 600.0),))
    assert not lawn_record.same_ground_geometry(dataclasses.replace(moved, params=cut.params))
    other = dataclasses.replace(lawn_record, params=lawn_record.params.merged({"seed": "x"}))
    assert not lawn_record.same_ground_geometry(other)
    assert isinstance(cut.params, Params)


# ── ground detail through the pipeline ───────────────────────────────────────


def test_a_ground_detail_part_casts_no_shadow_by_construction() -> None:
    mesh = Mesh.empty()
    with pytest.raises(ValueError, match="casts no shadow"):
        MeshPart(mesh, ground_detail=True)
    assert MeshPart(mesh, casts_shadow=False, ground_detail=True).ground_detail


def test_ground_detail_is_no_solid_and_is_never_picked() -> None:
    path = line_record("PATH", BENT_PATH, None, width=80.0, style="STEPPING_STONES", item_id="path")
    table = polygon_record("TABLE_RECTANGULAR", rectangle(150.0, 100.0), 75.0, item_id="table")
    sync = SceneSync(RecordingSink(), REGISTRY)
    sync.apply({"path": path, "table": table})
    assert sync.solid_ids == frozenset({"table"})  # the path is still painted on the ground
    assert sync.sink.item("path").parts  # … and its stones are in the engine
    scene = pick_scene({"path": path, "table": table}, REGISTRY.build)
    assert scene.item_ids == ("table",)


def test_an_item_with_a_solid_part_and_relief_is_a_solid() -> None:
    def mixed(record):
        relief = REGISTRY.build(line_record("PATH", BENT_PATH, None, width=80.0, style="PAVED_PATH"))
        return (*relief, *default_builder(dataclasses.replace(record, height_cm=50.0)))

    registry = BuilderRegistry()
    registry.register("PATH", mixed)
    sync = SceneSync(RecordingSink(), registry)
    record = line_record("PATH", BENT_PATH, None, width=80.0, style="PAVED_PATH", item_id="p")
    sync.apply({"p": record})
    assert sync.solid_ids == frozenset({"p"})


@pytest.mark.parametrize("mulch_first", [True, False], ids=["under-lawn", "over-lawn"])
def test_a_raised_mulch_bed_clears_the_lawn_blades_under_it(mulch_first: bool) -> None:
    """A mulch bed given a height (a 5 cm layer under 7 cm blades) cuts the lawn like a
    flat one does — whatever its paint order, as a raised solid: no blade pokes through its
    top (3D review of the mulch surface). A flat one drawn UNDER the lawn is covered by it."""
    lawn = at(painted(polygon_record("LAWN", rectangle(800.0, 800.0), None, item_id="lawn")), 0.0, 0.0)
    bed = at(painted(polygon_record("MULCH", rectangle(200.0, 200.0), 5.0, item_id="bed")), 0.0, 0.0)
    flat = at(painted(polygon_record("MULCH", rectangle(200.0, 200.0), None, item_id="flat")), 0.0, 0.0)
    order = (bed, lawn) if mulch_first else (lawn, bed)
    records = {r.item_id: r for r in order}
    with_context(records)
    assert records["lawn"].params.get("lawn_cutouts"), "the raised bed left the lawn uncut"
    records = {r.item_id: r for r in ((flat, lawn) if mulch_first else (lawn, flat))}
    with_context(records)
    assert bool(records["lawn"].params.get("lawn_cutouts")) is (not mulch_first)
