"""Pure Qt-free unit tests for ``core/plant_forge/lod.py::LodSelector`` and #1061 follow-ups."""

from __future__ import annotations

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
    LOD2,
    LodSelector,
    lod_reaches,
    select_lod,
)


def test_a_large_plant_keeps_lod0_and_lod1_farther_than_the_floors() -> None:
    """#1209 owner report: the plan switched to the coarse tree too early. A plant large on
    screen keeps its finer mesh farther (40 % / 7.6 % of the viewport at the camera's 40
    deg FOV); small plants keep the 18 m / 45 m floors."""
    palm = 3_050.0
    lod0, lod1 = lod_reaches(palm)
    assert lod0 == LOD0_REACH_PLANT_HEIGHTS * palm
    assert lod1 == LOD1_REACH_PLANT_HEIGHTS * palm
    # the owner's 30.5 m date palm: at 50 m it is half the picture, not a LOD2 crown
    assert select_lod(5_000.0, height_cm=palm) == LOD0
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
        "palm", 5_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm,
    ) == LOD0
    assert sel.lod0_reach(
        "palm", blossoms_on_wood=False, bloom=0.0, height_cm=palm,
    ) == LOD0_REACH_PLANT_HEIGHTS * palm
    assert LodSelector.flight_reach(
        blossoms_on_wood=False, height_cm=palm,
    ) == LOD0_REACH_PLANT_HEIGHTS * palm
    # a 30 m palm at 120 m: LOD1 for the camera, and a flight eye 50 m away refines it
    assert sel.select(
        "palm", 12_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm,
    ) == LOD1
    assert sel.select(
        "palm", 12_000.0, (0.0, 0.0, 0.0), blossoms_on_wood=False, bloom=0.0,
        height_cm=palm, path_eyes=[(5_000.0, 0.0, 0.0)],
    ) == LOD0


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
