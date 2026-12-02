"""Pure Qt-free unit tests for ``core/plant_forge/lod.py::LodSelector`` and #1061 follow-ups."""

from __future__ import annotations

from open_garden_planner.core.plant_forge.lod import (
    BLOSSOM_BLOOM_ENTER,
    BLOSSOM_BLOOM_LEAVE,
    BLOSSOM_LOD0_MAX_DISTANCE_CM,
    LOD0,
    LOD0_MAX_DISTANCE_CM,
    LOD1,
    LOD2,
    LodSelector,
)
from open_garden_planner.ui.view3d.workspace_capture import (
    TARGET_BASE_BYTES,
    TARGET_BYTES_PER_PIXEL,
    TARGET_MARGIN,
    TARGETS_MEASURED,
    capture_need_bytes,
)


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


def test_capture_need_bytes_scales_sub_1080p_and_preserves_1080p_and_4k() -> None:
    # 1080p and 4K match the measured formula exactly
    for pixels_size in ((1920, 1080), (3840, 2160)):
        px = pixels_size[0] * pixels_size[1]
        expected = int(TARGET_MARGIN * (TARGET_BASE_BYTES + TARGET_BYTES_PER_PIXEL * px)) + px * 16
        assert capture_need_bytes(pixels_size) == expected
    # 640x360 asks well below the old 329 MiB 1080p extrapolation
    need_small = capture_need_bytes((640, 360))
    assert need_small < 150 * 2**20
    assert need_small > 64 * 2**20
    assert TARGETS_MEASURED[0][0] == 1920 * 1080
