"""Pure Qt-free unit tests for ``core/plant_forge/lod.py::LodSelector`` and #1061 follow-ups."""

from __future__ import annotations

import math

from open_garden_planner.core.plant_forge.lod import (
    BLOSSOM_BLOOM_ENTER,
    BLOSSOM_BLOOM_LEAVE,
    BLOSSOM_LOD0_MAX_DISTANCE_CM,
    LOD0,
    LOD0_MAX_DISTANCE_CM,
    LOD0_REACH_PLANT_HEIGHTS,
    LOD1,
    LOD1_MAX_DISTANCE_CM,
    LOD1_REACH_PLANT_HEIGHTS,
    LOD1_TRIANGLE_BUDGET,
    LOD2,
    LodSelector,
    lod_reaches,
    select_lod,
)


def test_a_large_plant_keeps_lod0_and_lod1_farther_than_the_floors() -> None:
    """#1209 owner report: the plan switched to the coarse tree too early. A plant large on
    screen keeps its finer mesh farther (LOD0 while it overfills the view ~114 % / LOD1 to
    7.6 % of the viewport at the camera's 40 deg FOV); small plants keep the 18 m / 45 m
    floors."""
    palm = 3_050.0
    lod0, lod1 = lod_reaches(palm)
    assert lod0 == LOD0_REACH_PLANT_HEIGHTS * palm
    assert lod1 == LOD1_REACH_PLANT_HEIGHTS * palm
    # the owner's 30.5 m date palm: at 50 m it is half the picture and LOD1, not the LOD2
    # crown with the coarse interior tuft
    assert select_lod(5_200.0, height_cm=palm) == LOD1
    assert select_lod(lod0, height_cm=palm) == LOD0
    assert select_lod(lod0 + 1.0, height_cm=palm) == LOD1
    assert select_lod(lod1, height_cm=palm) == LOD1
    assert select_lod(lod1 + 1.0, height_cm=palm) == LOD2
    # a 4.2 m tree at 50 m: LOD1, where the old 45 m floor dropped it to LOD2
    assert select_lod(5_000.0, height_cm=420.0) == LOD1
    # a small plant is never coarser than before
    assert lod_reaches(150.0) == (LOD0_MAX_DISTANCE_CM, LOD1_MAX_DISTANCE_CM)
    assert select_lod(LOD1_MAX_DISTANCE_CM, height_cm=150.0) == LOD1
    assert select_lod(LOD1_MAX_DISTANCE_CM + 1.0, height_cm=150.0) == LOD2


def test_the_selector_passes_the_plant_height_to_the_camera_flight_and_agent() -> None:
    """A tall plant's size reach applies to the view's camera and to a flight's or an
    agent's eyes alike, so all three surfaces agree on where it may turn coarse."""
    palm = 3_050.0
    sel = LodSelector()
    assert sel.select(
        "palm", 3_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm,
    ) == LOD0
    assert sel.lod0_reach(
        "palm", blossoms_on_wood=False, bloom=0.0, height_cm=palm,
    ) == LOD0_REACH_PLANT_HEIGHTS * palm
    assert LodSelector.flight_reach(
        blossoms_on_wood=False, height_cm=palm,
    ) == LOD0_REACH_PLANT_HEIGHTS * palm
    # a 30 m palm at 120 m: LOD1 for the camera; a flight eye 30 m away refines it
    assert sel.select(
        "palm", 12_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm,
    ) == LOD1
    assert sel.select(
        "palm", 12_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm, path_eyes=[(3_000.0, 0.0, 0.0)],
    ) == LOD0
    # ... and an agent's eye 20 m away needs the plant's height to reach LOD0 (20 m is
    # inside the 36.6 m size reach, but outside the 18 m floor)
    assert sel.select(
        "palm", 100_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm, agent_eyes=[(2_000.0, 0.0, 0.0)],
    ) == LOD0


def test_a_dense_mature_palm_grove_at_plan_overview_is_lod1_not_lod0() -> None:
    """#1225 review, P2c: the reach must not turn a plan's palm grove into 64 full-detail
    meshes. An 8x8 grove of 30.5 m palms at 16 m spacing, seen from 60 m above its centre,
    lies 46-91 m from the eye: every palm is LOD1 (the review measured 1.4 M triangles at
    a 40 % LOD0 reach against 64 x the 6,000 budget here)."""
    palm = 3_050.0
    eye = (0.0, 0.0, 6_000.0)
    distances = [
        math.dist(eye, (float(east), float(north), palm * 0.5))
        for east in range(-5_600, 5_601, 1_600)
        for north in range(-5_600, 5_601, 1_600)
    ]
    assert len(distances) == 64
    assert {select_lod(distance, height_cm=palm) for distance in distances} == {LOD1}
    assert 64 * LOD1_TRIANGLE_BUDGET <= 384_000


def test_the_camera_memory_holds_across_a_height_change() -> None:
    """#1225 review round 11, P2: the live hold is per plant, not per height bucket. A
    3.49 m tree that took LOD0 at 17 m holds it at 19 m; growing 1 cm must not reset it
    (its LOD0 reach is still 18 m)."""
    sel = LodSelector()
    assert sel.select(
        "oak", 1_700.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=349.0,
    ) == LOD0
    assert sel.select(
        "oak", 1_900.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=349.0,
    ) == LOD0, "the 3.49 m record's band holds"
    assert sel.select(
        "oak", 1_900.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=350.0,
    ) == LOD0, "one centimetre reset the live hold"


def test_lod_selector_camera_hysteresis_hold_band() -> None:
    sel = LodSelector()
    # Inside LOD0 threshold -> LOD0
    assert sel.select("oak", 1_500.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0) == LOD0
    # Slightly past 18 m (inside 10% hold band -> 19.8 m) holds LOD0
    assert sel.select("oak", 1_900.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0) == LOD0
    # Past 19.8 m drops to LOD1
    assert sel.select("oak", 2_050.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0) == LOD1
    # Returning inside 18 m immediately upgrades back to LOD0
    assert sel.select("oak", 1_750.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0) == LOD0


def test_lod_selector_blossom_reach_hysteresis() -> None:
    sel = LodSelector()
    # Non-blossom plant uses standard LOD0 reach
    assert sel.lod0_reach("oak", blossoms_on_wood=False, bloom=1.0) == LOD0_MAX_DISTANCE_CM
    # Blossom-on-wood below enter threshold starts at standard reach
    assert sel.lod0_reach("cherry", blossoms_on_wood=True, bloom=BLOSSOM_BLOOM_ENTER - 0.01) == LOD0_MAX_DISTANCE_CM
    # Crossing enter threshold activates wider blossom reach
    assert sel.lod0_reach("cherry", blossoms_on_wood=True, bloom=BLOSSOM_BLOOM_ENTER) == BLOSSOM_LOD0_MAX_DISTANCE_CM
    # Between leave and enter holds blossom reach
    assert sel.lod0_reach("cherry", blossoms_on_wood=True, bloom=BLOSSOM_BLOOM_LEAVE + 0.01) == BLOSSOM_LOD0_MAX_DISTANCE_CM
    # Below leave threshold releases blossom reach
    assert sel.lod0_reach("cherry", blossoms_on_wood=True, bloom=BLOSSOM_BLOOM_LEAVE - 0.01) == LOD0_MAX_DISTANCE_CM


def test_lod_selector_flight_and_agent_eyes_and_force_lod() -> None:
    sel = LodSelector()
    # Flight path uses exact rule with flight_reach (blossom reach even when bloom=0)
    assert sel.select(
        "cherry",
        5_000.0,
        (0.0, 0.0, 0.0),
        blossoms_on_wood=True,
        bloom=0.0,
        path_eyes=[(2_200.0, 0.0, 0.0)],
    ) == LOD0
    # Agent eyes may refine LOD (never coarsen)
    assert sel.select(
        "oak",
        5_000.0,
        (0.0, 0.0, 0.0),
        blossoms_on_wood=False,
        bloom=0.0,
        agent_eyes=[(1_000.0, 0.0, 0.0)],
    ) == LOD0
    assert sel.select(
        "oak",
        500.0,
        (0.0, 0.0, 0.0),
        blossoms_on_wood=False,
        bloom=0.0,
        agent_eyes=[(9_000.0, 0.0, 0.0)],
    ) == LOD0
    # force_lod overrides everything
    assert sel.select("oak", 100.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0, force_lod=LOD2) == LOD2


def test_lod_selector_prune_and_forget_and_clear() -> None:
    sel = LodSelector()
    sel.select("a", 1_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=True, bloom=1.0)
    sel.select("b", 1_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=True, bloom=1.0)
    sel.forget("a")
    assert sel.lod0_reach("a", blossoms_on_wood=True, bloom=0.10) == LOD0_MAX_DISTANCE_CM
    assert sel.lod0_reach("b", blossoms_on_wood=True, bloom=0.10) == BLOSSOM_LOD0_MAX_DISTANCE_CM
    sel.prune(["c"])
    assert sel.lod0_reach("b", blossoms_on_wood=True, bloom=0.10) == LOD0_MAX_DISTANCE_CM
    sel.clear()


def test_lod_selector_camera_lod_is_read_only_mapping_proxy() -> None:
    import pytest

    sel = LodSelector()
    sel.select("oak", 1_500.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0)
    view = sel.camera_lod
    assert view["oak"] == LOD0
    with pytest.raises(TypeError):
        view["oak"] = LOD2  # type: ignore[index]
