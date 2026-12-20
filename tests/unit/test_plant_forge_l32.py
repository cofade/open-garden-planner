"""Unit tests for Plant Forge L3.2: conifers (tiered whorls), palms, shrubs, and leaf-hull hedges (#387)."""

from __future__ import annotations

import colorsys
import math
import time
from dataclasses import replace

import numpy as np
import pytest

from open_garden_planner.core.plant_art import (
    CATEGORIES,
    PALETTES,
    SPECIES,
    SpriteRef,
    palette_key,
    recipe_for,
    traits_for,
)
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD0_TRIANGLE_BUDGET,
    LOD1,
    LOD1_TRIANGLE_BUDGET,
    LOD2,
    LOD2_TRIANGLE_BUDGET,
    PART_FOLIAGE,
    PART_WOOD,
    build_forged_palm,
    forge_plant,
    forge_record,
    silhouette_iou,
    triangle_budget_for_lod,
)
from open_garden_planner.core.plant_forge.foliage import crown_surface_cm2
from open_garden_planner.core.scene3d import (
    Material,
    Params,
    Record,
    Transform,
    verify_builder,
)

L32_ARCHETYPES = frozenset({"conifer", "palm", "mound", "hedge"})

L32_SPRITES: tuple[SpriteRef, ...] = tuple(
    [SpriteRef("species", k) for k, r in sorted(SPECIES.items()) if r["a"] in L32_ARCHETYPES]
    + [SpriteRef("categories", k) for k, r in sorted(CATEGORIES.items()) if r["a"] in L32_ARCHETYPES]
)


def _circle_ring(radius_cm: float, n: int = 32) -> tuple[tuple[float, float], ...]:
    return tuple(
        (radius_cm * math.cos(2.0 * math.pi * i / n), radius_cm * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    )


def _size_for_archetype(archetype: str) -> tuple[float, float, str]:
    if archetype == "conifer":
        return 520.0, 140.0, "TREE"
    if archetype == "palm":
        return 480.0, 160.0, "TREE"
    if archetype == "hedge":
        return 160.0, 75.0, "SHRUB"
    return 140.0, 65.0, "SHRUB"


def _linear_to_srgb01(lin: np.ndarray) -> np.ndarray:
    c = np.clip(lin, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def _hue_deg(rgb01: np.ndarray) -> float:
    h, _s, _v = colorsys.rgb_to_hsv(float(rgb01[0]), float(rgb01[1]), float(rgb01[2]))
    return h * 360.0


class TestL32ConifersPalmsShrubsHedges:
    """Verify all 52 conifer, palm, shrub (mound), and hedge recipes."""

    def test_l32_recipe_coverage(self) -> None:
        archetypes_seen = {recipe_for(s)["a"] for s in L32_SPRITES}
        assert archetypes_seen == L32_ARCHETYPES
        assert len(L32_SPRITES) == 58

    @pytest.mark.parametrize("sprite", L32_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_dimensional_truth_and_verify_builder(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r, kind = _size_for_archetype(arch)
        rec = Record(
            item_id=f"{sprite.group}-{sprite.name}",
            kind=kind,
            name=sprite.name,
            shape="circle",
            footprints=(_circle_ring(r),),
            height_cm=h,
            transform=Transform(),
            material=Material(key="plant"),
            params=Params(
                {
                    "sprite_species": sprite.name if sprite.group == "species" else "",
                    "plant_category": sprite.name if sprite.group == "categories" else "shrub",
                    "radius_cm": r,
                    "seed": 101,
                }
            ),
        )
        parts = verify_builder(forge_record, rec, height_tolerance=0.03)
        names = {p.name for p in parts}
        assert PART_WOOD in names
        assert PART_FOLIAGE in names

        all_pos = np.concatenate([p.mesh.positions for p in parts], axis=0)
        z_min = float(all_pos[:, 2].min())
        z_max = float(all_pos[:, 2].max())
        span_x = float(all_pos[:, 0].max() - all_pos[:, 0].min())
        span_y = float(all_pos[:, 1].max() - all_pos[:, 1].min())
        max_span = max(span_x, span_y)

        assert z_min == pytest.approx(0.0, abs=1e-4)
        assert abs(z_max - h) <= 0.03 * h
        assert abs(max_span - 2.0 * r) <= 0.10 * (2.0 * r)

    def test_a_scots_pine_is_an_umbrella_not_a_spruce_cone(self) -> None:
        """#960: a long bare trunk carrying a broad, flat-topped head."""
        traits = traits_for(SpriteRef("species", "pine"))
        assert traits.crown.shape == "umbrella"
        assert traits.crown.trunk_share > 0.5
        parts = forge_plant(SpriteRef("species", "pine"), 480.0, 160.0, seed=101,
                            lod=LOD0, cache=None)
        foliage = next(part for part in parts if part.name == PART_FOLIAGE)
        z = foliage.mesh.positions[:, 2]
        assert float(z.min()) > 0.35 * 480.0, "the crown begins above a long bare trunk"
        bands = []
        for low, high in ((0.4, 0.6), (0.6, 0.8), (0.8, 0.95)):
            band = foliage.mesh.positions[(z >= low * 480.0) & (z < high * 480.0)]
            bands.append(float(np.ptp(band[:, 0])) if len(band) else 0.0)
        assert bands[1] >= 0.8 * bands[0], "the head stays broad instead of tapering at once"
        wood = next(part for part in parts if part.name == PART_WOOD).mesh.positions
        for low, high in ((0.5, 0.7), (0.7, 0.9)):
            branch = wood[(wood[:, 2] >= low * 480.0) & (wood[:, 2] < high * 480.0)]
            needles = foliage.mesh.positions[
                (foliage.mesh.positions[:, 2] >= low * 480.0)
                & (foliage.mesh.positions[:, 2] < high * 480.0)]
            assert len(branch) and len(needles)
            assert (np.hypot(branch[:, 0], branch[:, 1]).max()
                    <= np.hypot(needles[:, 0], needles[:, 1]).max()), (
                "the branch wood stays inside the needle spray, not outside it")

    def test_a_dwarf_palm_is_trunkless_and_a_tall_palm_is_not(self) -> None:
        """#949: the trunk height follows the plant, not one 0.64-trunk-height look,
        and the trunk base always stays grounded at z = 0 across all LODs."""
        palm = SpriteRef("categories", "palm")
        traits = traits_for(palm)
        tall = build_forged_palm(traits, 480.0, 160.0, seed=101, lod=LOD0)
        dwarf = build_forged_palm(traits, 90.0, 85.0, seed=101, lod=LOD0)

        def foliage_height(parts: tuple) -> tuple[float, float]:
            foliage = next(part for part in parts if part.name == PART_FOLIAGE)
            z = foliage.mesh.positions[:, 2]
            return float(z.min()), float(z.max())

        tall_low, tall_high = foliage_height(tall)
        dwarf_low, dwarf_high = foliage_height(dwarf)
        assert tall_low > 0.45 * 480.0, "the tall windmill palm keeps its bare trunk"
        assert dwarf_low < 0.25 * 90.0, "the dwarf's fronds begin near the ground"
        assert dwarf_high <= 90.0 + 1e-3 and tall_high <= 480.0 + 1e-3
        for height, radius in ((90.0, 85.0), (150.0, 120.0), (480.0, 160.0)):
            for lod in (LOD0, LOD1, LOD2):
                parts = build_forged_palm(traits, height, radius, seed=101, lod=lod)
                wood = next(part for part in parts if part.name == PART_WOOD)
                assert float(wood.mesh.positions[:, 2].min()) == pytest.approx(0.0, abs=1e-3), (
                    height, radius, lod)

    def test_a_palm_crown_is_pinnate_feathers_not_a_few_cards(self) -> None:
        """#1209: the date palm's crown is a radial rosette of many small pinnate
        fronds, and a tall palm's trunk is palm-slender (not scaled from its height
        like a tree's, which made a 30 m date palm's trunk 2.4 m across)."""
        palm = SpriteRef("categories", "palm")
        traits = traits_for(palm)
        parts = build_forged_palm(traits, 3050.0, 762.0, seed=101, lod=LOD0)
        foliage = next(part for part in parts if part.name == PART_FOLIAGE).mesh
        wood = next(part for part in parts if part.name == PART_WOOD).mesh

        # The old crown was 15 fronds x 12 leaflets x 2 sides = 720 triangles; the
        # feather crown is several times that: many small pinnae, not a few cards.
        assert foliage.triangle_count >= 2500
        # The crown fills the spread and reaches the plant's height (no bare pole).
        x, y, z = foliage.positions[:, 0], foliage.positions[:, 1], foliage.positions[:, 2]
        assert float(np.hypot(x, y).max()) >= 0.90 * 762.0
        assert float(z.max()) >= 0.95 * 3050.0
        # Radial rosette: at LOD0 every 15-degree sector around the trunk holds fronds.
        angle = np.degrees(np.arctan2(y, x)) % 360.0
        sectors = np.zeros(24, dtype=bool)
        sectors[np.clip((angle // 15.0).astype(int), 0, 23)] = True
        assert int(sectors.sum()) == 24
        # A palm's trunk, not a tree's: the old 0.028 x height x 1.4 ratio gave
        # 1.2 m at the base of this 30.5 m palm. The FR states at most 30 cm radius.
        base = wood.positions[wood.positions[:, 2] <= 0.01 * 3050.0]
        assert float(np.hypot(base[:, 0], base[:, 1]).max()) <= 30.1

    def test_a_palm_recipe_trunk_ratio_still_thins_the_trunk(self) -> None:
        """#1209 review: the slender default must not swallow a saved override."""
        palm = SpriteRef("categories", "palm")
        traits = traits_for(palm)
        thin = replace(
            traits,
            branching=replace(traits.branching, trunk_base_ratio=0.014),
        )

        def base_radius(built: tuple) -> float:
            wood = next(part for part in built if part.name == PART_WOOD).mesh
            base = wood.positions[wood.positions[:, 2] <= 0.01 * 3050.0]
            return float(np.hypot(base[:, 0], base[:, 1]).max())

        plain = base_radius(build_forged_palm(traits, 3050.0, 762.0, seed=101, lod=LOD0))
        halved = base_radius(build_forged_palm(thin, 3050.0, 762.0, seed=101, lod=LOD0))
        assert halved < 0.8 * plain, (plain, halved)

    def test_palm_crown_is_layered_volume_with_short_pinnae_and_ringed_trunk(self) -> None:
        """#1209 follow-up: deep layered date-palm crown (depth ~0.35-0.45 x height,
        widest around mid-crown with a hanging lower skirt), compact pinnae
        (<= 0.18 x radius and <= 140 cm at r=762), flat dorsal rachis normals
        (no wind-flutter tube blink), gentle kink-free ringed trunk (<= 2% height
        lean + smooth signed centreline slope), dark closed crown boot with bottom
        cap, and emitted LOD2 interior tuft roots anchored inside the emitted boot."""
        from open_garden_planner.core.plant_forge.woody import (
            _PALM_CORE_BLADES,
            _PALM_LOD,
        )

        traits = traits_for(SpriteRef("categories", "palm"))
        for height_cm, radius_cm in ((2500.0, 625.0), (3050.0, 762.0)):
            counts: list[int] = []
            for lod, cap in (
                (LOD0, LOD0_TRIANGLE_BUDGET),
                (LOD1, LOD1_TRIANGLE_BUDGET),
                (LOD2, LOD2_TRIANGLE_BUDGET),
            ):
                parts = build_forged_palm(traits, height_cm, radius_cm, seed=101, lod=lod)
                wood = next(p.mesh for p in parts if p.name == PART_WOOD)
                fol = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
                total = wood.triangle_count + fol.triangle_count
                assert 0 < total <= cap
                counts.append(total)

                # Deep layered volume (0.35-0.45 x height), widest around mid-crown
                fz_min = float(fol.positions[:, 2].min())
                fz_max = float(fol.positions[:, 2].max())
                depth = fz_max - fz_min
                width = max(
                    float(np.ptp(fol.positions[:, 0])),
                    float(np.ptp(fol.positions[:, 1])),
                )
                assert 0.35 * height_cm <= depth <= 0.48 * height_cm, (height_cm, lod, depth)
                assert 0.65 <= depth / width <= 0.95, (height_cm, lod, depth, width)

                low_band = fol.positions[fol.positions[:, 2] < fz_min + depth / 3.0]
                mid_band = fol.positions[
                    (fol.positions[:, 2] >= fz_min + depth / 3.0)
                    & (fol.positions[:, 2] < fz_min + 2.0 * depth / 3.0)
                ]
                assert len(low_band) and len(mid_band)
                assert float(np.hypot(mid_band[:, 0], mid_band[:, 1]).max()) > float(
                    np.hypot(low_band[:, 0], low_band[:, 1]).max()
                )

                # Uniform per-ring dorsal normals on rachis tubes (prevents ~1 Hz wind blink)
                n_main, n_spear, _pp, r_segs, r_sides, _tr, t_sides, _pw, mode = _PALM_LOD[lod]
                s_segs = max(2, r_segs - 2)
                rachis_verts = (n_main * r_segs + n_spear * s_segs) * 2 * r_sides
                rachis_nrm = fol.normals[:rachis_verts].reshape(-1, 2, r_sides, 3)
                assert float(np.max(np.ptp(rachis_nrm, axis=2))) < 1e-4, (height_cm, lod)
                assert float(rachis_nrm[:, :, 0, 2].mean()) > 0.2, (height_cm, lod)

                # Pinnae stay compact (<= 0.18 x radius and <= 140 cm on the 7.62 m Date Palm)
                core_blades = _PALM_CORE_BLADES[lod]
                core_verts = core_blades * 4
                pin_pos = fol.positions[rachis_verts : len(fol.positions) - core_verts]
                if mode == "folded":
                    pv = pin_pos.reshape(-1, 5, 3)
                    pin_lengths = np.linalg.norm(pv[:, 4] - pv[:, 0], axis=1)
                    # Dorsal normals point upward on average (P2-1 + matched dorsal root normal)
                    pin_nrm = fol.normals[rachis_verts : len(fol.normals) - core_verts].reshape(-1, 5, 3)
                    assert float(pin_nrm[:, 0, 2].mean()) > 0.2, (height_cm, lod)
                    assert float(pin_nrm[:, 1, 2].mean()) > 0.2, (height_cm, lod)
                elif mode == "diamond":
                    pv = pin_pos.reshape(-1, 4, 3)
                    pin_lengths = np.linalg.norm(pv[:, 2] - pv[:, 0], axis=1)
                else:
                    pv = pin_pos.reshape(-1, 3, 3)
                    pin_lengths = np.linalg.norm(pv[:, 2] - 0.5 * (pv[:, 0] + pv[:, 1]), axis=1)
                longest_pinna = float(pin_lengths.max())
                assert longest_pinna <= 0.18 * radius_cm, (height_cm, lod, longest_pinna)
                assert longest_pinna <= 140.0, (height_cm, lod, longest_pinna)

                # Gentle kink-free trunk: <= 2% height lean AND smooth signed centreline slope
                wz_max = float(wood.positions[:, 2].max())
                centres: list[tuple[float, np.ndarray]] = []
                for zf in np.linspace(0.03, 0.80, 14):
                    zc = zf * wz_max
                    sl = wood.positions[np.abs(wood.positions[:, 2] - zc) <= 0.025 * wz_max]
                    if len(sl):
                        centres.append((float(sl[:, 2].mean()), sl[:, :2].mean(axis=0)))
                max_lean = max((float(np.hypot(c[0], c[1])) for _, c in centres), default=0.0)
                assert max_lean <= 0.02 * height_cm, (height_cm, lod, max_lean)
                slopes: list[tuple[float, float]] = []
                for (z0, c0), (z1, c1) in zip(centres[:-1], centres[1:], strict=True):
                    dz = max(z1 - z0, 1e-3)
                    sx, sy = float((c1[0] - c0[0]) / dz), float((c1[1] - c0[1]) / dz)
                    assert math.hypot(sx, sy) <= 0.08, (height_cm, lod, z0, z1, sx, sy)
                    slopes.append((sx, sy))
                for (sx0, sy0), (sx1, sy1) in zip(slopes[:-1], slopes[1:], strict=True):
                    assert math.hypot(sx1 - sx0, sy1 - sy0) <= 0.05, (
                        height_cm, lod, (sx0, sy0), (sx1, sy1),
                    )

                if lod in (LOD0, LOD1):
                    # Visible alternating leaf-scar relief + dark/tan tonal banding along shaft
                    shaft_mask = (wood.positions[:, 2] >= 0.10 * wz_max) & (
                        wood.positions[:, 2] <= 0.80 * wz_max
                    )
                    shaft_luma = wood.colors[shaft_mask, :3].mean(axis=1)
                    assert float(shaft_luma.max() - shaft_luma.min()) >= 0.04, (height_cm, lod)

                # P1-1: Dark closed crown boot sits in PART_WOOD with downward-facing bottom cap
                boot_mask = wood.positions[:, 2] >= 0.94 * wz_max
                assert np.any(boot_mask)
                assert float(wood.colors[boot_mask, :3].mean()) < float(
                    fol.colors[:, :3].mean()
                )
                tri_pts = wood.positions[wood.indices]
                tri_z = tri_pts[:, :, 2].mean(axis=1)
                tri_n = wood.normals[wood.indices].mean(axis=1)
                tri_winding = np.cross(
                    tri_pts[:, 1] - tri_pts[:, 0], tri_pts[:, 2] - tri_pts[:, 0]
                )
                boot_bottom_caps = (
                    (tri_z >= 0.70 * wz_max)
                    & (tri_n[:, 2] < -0.9)
                    & (tri_winding[:, 2] < 0.0)
                )
                assert int(boot_bottom_caps.sum()) >= t_sides, (
                    height_cm, lod, int(boot_bottom_caps.sum()), t_sides,
                )

                # P1-2: Emitted LOD2 interior tuft roots lie strictly inside the emitted boot
                if core_blades > 0:
                    tuft_start = len(fol.positions) - core_verts
                    tuft_triangles = int((fol.indices >= tuft_start).all(axis=1).sum())
                    assert tuft_triangles == core_blades * 2 == 64, (
                        height_cm, lod, tuft_triangles,
                    )
                    bot_pts = tri_pts[boot_bottom_caps].reshape(-1, 3)
                    boot_z_lo = float(bot_pts[:, 2].mean())
                    boot_axis = bot_pts[:, :2].mean(axis=0)
                    boot_top_caps = (
                        (tri_z >= wz_max - 1.0)
                        & (tri_n[:, 2] > 0.99)
                        & (tri_winding[:, 2] > 0.0)
                    )
                    assert int(boot_top_caps.sum()) >= t_sides
                    top_pts = tri_pts[boot_top_caps].reshape(-1, 3)
                    boot_z_hi = float(top_pts[:, 2].mean())
                    top_ring_r = np.hypot(top_pts[:, 0] - boot_axis[0], top_pts[:, 1] - boot_axis[1])
                    top_ring_r = top_ring_r[top_ring_r > 1.0]
                    emitted_boot_inradius = float(top_ring_r.min()) * math.cos(
                        math.pi / max(t_sides, 3)
                    )
                    emitted_roots = fol.positions[len(fol.positions) - core_verts :][0::4]
                    root_r = np.hypot(
                        emitted_roots[:, 0] - boot_axis[0], emitted_roots[:, 1] - boot_axis[1]
                    )
                    assert float(root_r.max()) < emitted_boot_inradius, (
                        height_cm, lod, float(root_r.max()), emitted_boot_inradius,
                    )
                    assert boot_z_lo <= float(emitted_roots[:, 2].min()), (height_cm, lod)
                    assert float(emitted_roots[:, 2].max()) <= boot_z_hi, (height_cm, lod)

            assert counts[2] < counts[1] < counts[0]

        # All bundled palm proportions (including narrow Mexican Fan Palm & dwarf) stay in budget
        for h, r in ((3050.0, 183.0), (480.0, 160.0), (90.0, 85.0)):
            for lod, cap in (
                (LOD0, LOD0_TRIANGLE_BUDGET),
                (LOD1, LOD1_TRIANGLE_BUDGET),
                (LOD2, LOD2_TRIANGLE_BUDGET),
            ):
                parts = build_forged_palm(traits, h, r, seed=101, lod=lod)
                assert 0 < sum(p.mesh.triangle_count for p in parts) <= cap

    def test_the_lod1_palm_has_no_dark_interior_tuft(self) -> None:
        """#1225 second manual test: LOD1 carries no dark interior tuft (it read as
        a coarse second crown at plan distance); LOD2 keeps its 32-blade far fill."""
        from open_garden_planner.core.plant_forge.woody import _PALM_CORE_BLADES

        assert _PALM_CORE_BLADES[LOD1] == 0
        assert _PALM_CORE_BLADES[LOD2] == 32

        traits = traits_for(SpriteRef("categories", "palm"))
        parts = build_forged_palm(traits, 3050.0, 762.0, seed=101, lod=LOD1)
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        fol = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        assert wood.triangle_count == 612
        assert fol.triangle_count == 4_698
        total = wood.triangle_count + fol.triangle_count
        assert total == 5_310
        assert total <= LOD1_TRIANGLE_BUDGET, total

    def test_the_lod1_wood_is_unchanged_by_the_removed_tuft(self) -> None:
        """#1225 review: removing the LOD1 tuft replays its RNG draws so a seed's
        LOD1 wood mesh stays bit-identical."""
        from open_garden_planner.core.plant_forge.woody import (
            _PALM_CORE_BLADES,
            _REMOVED_LOD1_CORE_BLADES,
        )

        traits = traits_for(SpriteRef("categories", "palm"))
        without_tuft = build_forged_palm(traits, 3050.0, 762.0, seed=101, lod=LOD1)
        wood_without = next(p.mesh for p in without_tuft if p.name == PART_WOOD)

        saved = _PALM_CORE_BLADES[LOD1]
        _PALM_CORE_BLADES[LOD1] = _REMOVED_LOD1_CORE_BLADES
        try:
            with_tuft = build_forged_palm(traits, 3050.0, 762.0, seed=101, lod=LOD1)
        finally:
            _PALM_CORE_BLADES[LOD1] = saved
        wood_with = next(p.mesh for p in with_tuft if p.name == PART_WOOD)

        np.testing.assert_array_equal(wood_without.positions, wood_with.positions)
        np.testing.assert_array_equal(wood_without.colors, wood_with.colors)

    def test_palm_custom_bark_color_and_shade_drive_trunk_color(self) -> None:
        """P1-3: saved bark_color and bark_shade visibly recolour the palm trunk."""
        traits = traits_for(SpriteRef("categories", "palm"))
        blue = replace(traits, branching=replace(traits.branching, bark_color="#0000ff"))
        dim = replace(traits, branching=replace(traits.branching, bark_shade=0.5))

        def shaft_rgb(built: tuple) -> np.ndarray:
            wood = next(p.mesh for p in built if p.name == PART_WOOD)
            wz_max = float(wood.positions[:, 2].max())
            mask = (wood.positions[:, 2] >= 0.10 * wz_max) & (wood.positions[:, 2] <= 0.70 * wz_max)
            return wood.colors[mask, :3].mean(axis=0)

        base_rgb = shaft_rgb(build_forged_palm(traits, 2500.0, 625.0, seed=101, lod=LOD0))
        blue_rgb = shaft_rgb(build_forged_palm(blue, 2500.0, 625.0, seed=101, lod=LOD0))
        dim_rgb = shaft_rgb(build_forged_palm(dim, 2500.0, 625.0, seed=101, lod=LOD0))

        # Blue override dominates R/G on the trunk instead of being diluted by a hardcoded tan blend
        assert float(blue_rgb[2]) > 0.55 and float(blue_rgb[0]) < 0.02 and float(blue_rgb[1]) < 0.02, (
            blue_rgb,
        )
        # bark_shade applies once (~0.5x linear), not twice (~0.25x)
        ratio = float(dim_rgb.mean() / base_rgb.mean())
        assert 0.45 <= ratio <= 0.55, (base_rgb, dim_rgb, ratio)

    def test_palm_custom_trunk_share_moves_crown_and_trunk_top(self) -> None:
        """P1-4: a custom crown.trunk_share visibly moves both the crown and the
        trunk-to-boot joint, including on a narrow mature Mexican Fan Palm (3050 / 183)."""
        traits = traits_for(SpriteRef("categories", "palm"))
        low_share = replace(traits, crown=replace(traits.crown, trunk_share=0.50))
        high_share = replace(traits, crown=replace(traits.crown, trunk_share=0.85))

        def crown_and_joint_z(t, height_cm: float, radius_cm: float) -> tuple[float, float]:
            parts = build_forged_palm(t, height_cm, radius_cm, seed=101, lod=LOD0)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD)
            fol = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
            wz_max = float(wood.positions[:, 2].max())
            tri_pts = wood.positions[wood.indices]
            tri_z = tri_pts[:, :, 2].mean(axis=1)
            tri_n = wood.normals[wood.indices].mean(axis=1)
            tri_w = np.cross(tri_pts[:, 1] - tri_pts[:, 0], tri_pts[:, 2] - tri_pts[:, 0])
            caps = (tri_z >= 0.25 * wz_max) & (tri_n[:, 2] < -0.9) & (tri_w[:, 2] < 0.0)
            assert int(caps.sum()) > 0
            return float(fol.positions[:, 2].min()), float(tri_z[caps].mean())

        for h, r in ((3050.0, 183.0), (3050.0, 762.0)):
            z_default, j_default = crown_and_joint_z(traits, h, r)
            z_low, j_low = crown_and_joint_z(low_share, h, r)
            z_high, j_high = crown_and_joint_z(high_share, h, r)
            assert z_high - z_low > 0.15 * h, (h, r, z_low, z_high)
            assert abs(z_high - z_default) > 0.03 * h, (h, r, z_default, z_high)
            assert j_high - j_low > 0.20 * h, (h, r, j_low, j_high)
            assert abs(j_high - j_default) > 0.02 * h, (h, r, j_default, j_high)

    def test_palm_low_custom_trunk_share_keeps_trunk_grounded(self) -> None:
        """Wide palm with a low custom trunk_share (1000 / 749 / 0.35, seed 0) must keep
        the trunk base grounded at z = 0 and all foliage above ground across all LODs."""
        traits = traits_for(SpriteRef("categories", "palm"))
        low_share = replace(traits, crown=replace(traits.crown, trunk_share=0.35))
        for lod in (LOD0, LOD1, LOD2):
            parts = build_forged_palm(low_share, 1000.0, 749.0, seed=0, lod=lod)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD)
            fol = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
            assert float(wood.positions[:, 2].min()) <= 1e-4, (lod, float(wood.positions[:, 2].min()))
            assert float(fol.positions[:, 2].min()) >= 0.0, (lod, float(fol.positions[:, 2].min()))

    def test_palm_rachis_joints_and_pinna_roots_share_wind_flutter_normals(self) -> None:
        """Rachis segment joints share node dorsal normals (zero joint opening under
        foliage.vert flutter) and pinna roots interpolate those same node normals on
        twisted fronds across LOD0/LOD1/LOD2, including the narrow Mexican Fan Palm."""
        from open_garden_planner.core.plant_forge.woody import _PALM_CORE_BLADES, _PALM_LOD

        traits = traits_for(SpriteRef("categories", "palm"))
        for height_cm, radius_cm in ((2500.0, 625.0), (3050.0, 762.0), (3050.0, 183.0)):
            for lod in (LOD0, LOD1, LOD2):
                parts = build_forged_palm(traits, height_cm, radius_cm, seed=101, lod=lod)
                fol = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
                n_main, n_spear, pp, r_segs, r_sides, _tr, _ts, _pw, mode = _PALM_LOD[lod]
                s_segs = max(2, r_segs - 2)
                r_s = max(int(r_sides), 3)
                verts_per_seg = 2 * r_s

                cursor = 0
                frond_ranges: list[tuple[int, int]] = []
                for f_segs in [r_segs] * n_main + [s_segs] * n_spear:
                    end = cursor + f_segs * verts_per_seg
                    frond_ranges.append((cursor, f_segs))
                    f_pos = fol.positions[cursor:end].reshape(f_segs, 2, r_s, 3)
                    f_nrm = fol.normals[cursor:end].reshape(f_segs, 2, r_s, 3)
                    # Every ring keeps a uniform normal (no radial tube inflation/inversion)
                    assert float(np.max(np.ptp(f_nrm, axis=2))) < 1e-4, (height_cm, radius_cm, lod)
                    # Adjacent segment rings at each joint share centre, normal, and flutter offset
                    for j in range(f_segs - 1):
                        c_end = f_pos[j, 1].mean(axis=0)
                        c_start = f_pos[j + 1, 0].mean(axis=0)
                        assert float(np.linalg.norm(c_end - c_start)) < 1e-3, (
                            height_cm, radius_cm, lod, j,
                        )
                        n_end = f_nrm[j, 1, 0]
                        n_start = f_nrm[j + 1, 0, 0]
                        nd = float(np.linalg.norm(n_end - n_start))
                        assert nd < 1e-5, (height_cm, radius_cm, lod, j, nd)
                        amp = 0.005 * height_cm * 0.25 * min(max(float(c_end[2]) / height_cm, 0.0), 1.0)
                        assert amp * nd < 1e-4, (height_cm, radius_cm, lod, j, amp * nd)
                    cursor = end

                # Every pinna root normal matches the interpolated rachis node normal at the same s
                core_verts = _PALM_CORE_BLADES[lod] * 4
                v_per_pin = {"folded": 5, "diamond": 4, "serrated": 3}[mode]
                pin_nrm = fol.normals[cursor : len(fol.normals) - core_verts].reshape(
                    -1, v_per_pin, 3
                )
                root_slots = (0, 1) if mode == "serrated" else (0,)

                n_old = max(4, round(n_main * 0.31))
                n_mid = max(5, round(n_main * 0.40))
                n_young = max(3, n_main - n_old - n_mid)
                frond_pin_specs = (
                    [(0.13, pp)] * n_old
                    + [(0.14, pp)] * n_mid
                    + [(0.12, max(6, int(pp * 0.90)))] * n_young
                    + [(0.07, max(5, int(pp * 0.55)))] * n_spear
                )
                p_cursor = 0
                for (start, f_segs), (s_start, f_pinnae) in zip(
                    frond_ranges, frond_pin_specs, strict=True
                ):
                    f_nrm = fol.normals[start : start + f_segs * verts_per_seg].reshape(
                        f_segs, 2, r_s, 3
                    )
                    sp = np.linspace(s_start, 0.96, f_pinnae)
                    pos_f = np.clip(sp, 1e-6, 1.0) * f_segs
                    seg_idx = np.minimum(pos_f.astype(int), f_segs - 1)
                    seg_frac = (pos_f - seg_idx)[:, None]
                    r_interp = f_nrm[seg_idx, 0, 0] * (1.0 - seg_frac) + f_nrm[seg_idx, 1, 0] * seg_frac
                    r_interp /= np.maximum(np.linalg.norm(r_interp, axis=1, keepdims=True), 1e-12)
                    for _side in range(2):
                        for slot in root_slots:
                            rn = pin_nrm[p_cursor : p_cursor + f_pinnae, slot, :]
                            max_diff = float(np.linalg.norm(rn - r_interp, axis=1).max())
                            assert max_diff < 0.015, (height_cm, radius_cm, lod, max_diff)
                        p_cursor += f_pinnae
                assert p_cursor == len(pin_nrm)

    @pytest.mark.parametrize("sprite", L32_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_lod_triangle_caps_and_ordering(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r, _kind = _size_for_archetype(arch)
        p0 = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        p1 = forge_plant(sprite, h, r, seed=101, lod=LOD1, cache=None)
        p2 = forge_plant(sprite, h, r, seed=101, lod=LOD2, cache=None)

        t0 = sum(p.mesh.triangle_count for p in p0)
        t1 = sum(p.mesh.triangle_count for p in p1)
        t2 = sum(p.mesh.triangle_count for p in p2)

        assert 0 < t2 <= LOD2_TRIANGLE_BUDGET == 800
        assert t2 < t1 <= LOD1_TRIANGLE_BUDGET == 6_000
        assert t1 < t0 <= LOD0_TRIANGLE_BUDGET == 25_000

    @pytest.mark.parametrize("sprite", L32_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_no_clones_across_seeds(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r, _kind = _size_for_archetype(arch)
        p_a = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        p_b = forge_plant(sprite, h, r, seed=202, lod=LOD0, cache=None)
        iou = silhouette_iou(p_a, p_b, h, r)
        assert iou < 0.95, f"{sprite} ({arch}): silhouette IoU {iou:.4f} >= 0.95"

    @pytest.mark.parametrize("sprite", L32_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_foliage_hue_and_albedo(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r, _kind = _size_for_archetype(arch)
        parts = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        srgb = _linear_to_srgb01(foliage.colors[:, :3].astype(np.float64))

        luma = srgb @ np.array([0.2126, 0.7152, 0.0722]) * 255.0
        assert float(luma.min()) >= 40.0
        assert float(luma.max()) <= 240.0

        pal = PALETTES[palette_key(recipe_for(sprite))]
        anchor_hues = [
            _hue_deg(
                np.array(
                    [int(pal[k][1:3], 16), int(pal[k][3:5], 16), int(pal[k][5:7], 16)],
                    dtype=np.float64,
                )
                / 255.0
            )
            for k in ("t0", "t1", "b0", "b1")
        ]
        centre = anchor_hues[0]
        anchor_offsets = [(ah - centre + 180.0) % 360.0 - 180.0 for ah in anchor_hues]
        mean_hue = _hue_deg(srgb.mean(axis=0))
        mean_offset = (mean_hue - centre + 180.0) % 360.0 - 180.0
        assert min(anchor_offsets) - 5.0 <= mean_offset <= max(anchor_offsets) + 5.0

    @pytest.mark.perf
    def test_median_build_time_under_150ms(self) -> None:
        durations_ms: list[float] = []
        for sprite in L32_SPRITES:
            arch = str(recipe_for(sprite)["a"])
            h, r, _kind = _size_for_archetype(arch)
            t0 = time.perf_counter()
            forge_plant(sprite, h, r, seed=303, lod=LOD0, cache=None)
            t1 = time.perf_counter()
            durations_ms.append((t1 - t0) * 1000.0)
        median_ms = float(np.median(durations_ms))
        assert median_ms <= 150.0, f"Median cold build time {median_ms:.2f} ms > 150 ms"


# ── #1242: boughs, folded sprays, tier coverage and conifer separation ─────────────

CONIFER_SPECIES = ("spruce", "pine", "juniper")


def _conifer_plan(species: str, h: float, r: float, seed: int, lod: int = LOD0):
    from open_garden_planner.core.plant_forge.woody import _plan_conifer

    sprite = (
        SpriteRef("categories", "conifer")
        if species == "conifer"
        else SpriteRef("species", species)
    )
    traits = traits_for(sprite)
    return _plan_conifer(traits, h, r, seed, lod=lod)


def _conifer_raster(mesh, h: float, r: float, width: int = 256, height: int = 512):
    from PIL import Image, ImageDraw

    image = Image.new("1", (width, height))
    draw = ImageDraw.Draw(image)
    projected = mesh.positions[:, [0, 2]] * [
        (width - 1) / (2.0 * r), (height - 1) / h,
    ] + [(width - 1) / 2.0, 0.0]
    for triangle in mesh.indices:
        draw.polygon([tuple(projected[index]) for index in triangle], fill=1)
    return np.asarray(image)


def _conifer_silhouette_metrics(mesh, h: float, r: float) -> dict[str, float]:
    """Ovoid/gap measurements of a conifer's side-projection silhouette."""
    mask = _conifer_raster(mesh, h, r)
    rows_any = mask.any(axis=1)
    cols_any = mask.any(axis=0)
    rows = np.flatnonzero(rows_any)
    cols = np.flatnonzero(cols_any)
    bbox = mask[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    n_rows, n_cols = mask.shape

    def band_width(lo: float, hi: float) -> float:
        y0 = int(lo * n_rows)
        y1 = max(y0 + 1, int(hi * n_rows))
        sub = mask[y0:y1]
        occupied = np.flatnonzero(sub.any(axis=0))
        return float(occupied[-1] - occupied[0] + 1) / n_cols if len(occupied) else 0.0

    mid = int(0.05 * n_rows)
    high = int(0.95 * n_rows)
    return {
        "bbox_occupancy": float(bbox.mean()),
        "empty_rows_5_95": float((~rows_any[mid:high]).sum()),
        "mid": band_width(0.30, 0.65),
        "upper": band_width(0.80, 0.90),
        "top": band_width(0.95, 1.00),
        "low": band_width(0.05, 0.15),
    }


@pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
@pytest.mark.parametrize("seed", [7, 77, 101, 202, 303, 1024])
def test_tall_spruce_rows_gap_leader_and_wood_ends(seed: int, lod: int) -> None:
    """#1242: the 877/127 spruce keeps occupied rows and a bounded vertical gap across
    seeds/LODs, a straight leader reaching the measured top, and each branch's 85 %
    wood end covered by its primary folded bough (no brown spoke past the foliage)."""
    sprite = SpriteRef("species", "spruce")
    plan, _wood = _conifer_plan("spruce", 877.0, 127.0, seed, lod=lod)
    parts = forge_plant(sprite, 877.0, 127.0, seed=seed, lod=lod, cache=None)
    foliage = next(part.mesh for part in parts if part.name == PART_FOLIAGE)
    projected = foliage.positions[:, [0, 2]] * [255 / 254, 511 / 877] + [127.5, 0]
    from PIL import Image, ImageDraw

    image = Image.new("1", (256, 512))
    draw = ImageDraw.Draw(image)
    for triangle in foliage.indices:
        draw.polygon([tuple(projected[index]) for index in triangle], fill=1)
    widths = np.asarray(image).sum(axis=1)
    assert int((widths > 0).sum()) >= 430
    narrow = widths[int(512 * 0.2):int(512 * 0.85)] < 20
    transitions = np.flatnonzero(np.diff(np.r_[False, narrow, False]))
    runs = transitions[1::2] - transitions[::2]
    assert max(runs, default=0) <= 20, (seed, lod, runs.tolist())
    # the leader plume covers the top 8 % of rows
    assert int((widths[512 - int(512 * 0.08):] > 0).sum()) >= 32
    leaders = [s for s in plan.sprays if s.role == "leader"]
    assert len(leaders) >= 3
    central = max(
        leaders, key=lambda s: float(s.origin[2] + s.length * s.axis[2])
    )
    tip = central.origin + central.axis * central.length
    assert float(tip[2]) == pytest.approx(877.0, abs=0.5)
    assert float(central.axis[2]) > 0.98
    assert all(float(s.axis[2]) > 0.85 for s in leaders)
    # every branch has a primary bough whose tip is the branch tip and whose width
    # contains the 85 % wood end
    primary = {s.branch_id: s for s in plan.sprays if s.role == "primary"}
    assert len(primary) == len(plan.branches) > 0
    for branch in plan.branches:
        spray = primary[branch.branch_id]
        spray_tip = spray.origin + spray.axis * spray.length
        assert float(np.linalg.norm(spray_tip - branch.end)) < 1e-4
        wood_end = branch.point(0.85)
        rel = wood_end - spray.origin
        closest = spray.origin + spray.axis * float(
            np.clip(np.dot(rel, spray.axis), 0.0, spray.length)
        )
        distance = float(np.linalg.norm(wood_end - closest))
        assert distance <= 0.30 * spray.width + 0.5, (seed, lod, distance, spray.width)


def test_conifer_area_allowance_is_recalculated_and_whole_secondaries_thin() -> None:
    """#1242: available triangles are measured after the changed wood cost; the area
    allowance fills whole secondary units and only whole secondary units are thinned
    first when more wood/accent triangles leave less room."""
    for lod in (LOD0, LOD1, LOD2):
        plan, wood = _conifer_plan("spruce", 877.0, 127.0, 77, lod=lod)
        budget = triangle_budget_for_lod(lod)
        assert plan.available_triangles == budget - wood.triangle_count - 16
        assert wood.triangle_count + plan.foliage_triangles <= budget
        assert plan.foliage_triangles <= plan.available_triangles
        secondary = [s for s in plan.sprays if s.role == "secondary"]
        assert secondary
        unit_cost = 2 if lod == LOD2 else 6
        assert all(
            (1 if s.lobes == 1 else 3) * (4 * s.segments - 2) == unit_cost
            for s in secondary
        )
        assert plan.foliage_triangles == sum(
            (1 if s.lobes == 1 else 3) * (4 * s.segments - 2) for s in plan.sprays
        )
        assert plan.thinned_units == max(0, plan.nominal_secondary - len(secondary))
    # tall narrow spruce thins whole units; adding accent cost thins more
    plan_a, _ = _conifer_plan("spruce", 877.0, 127.0, 7, lod=LOD0)
    from open_garden_planner.core.plant_forge.woody import _plan_conifer

    traits = traits_for(SpriteRef("species", "spruce"))
    _pa, wood_a = _plan_conifer(traits, 877.0, 127.0, 7, lod=LOD0, accent_triangles=0)
    plan_c, wood_c = _plan_conifer(
        traits, 877.0, 127.0, 7, lod=LOD0, accent_triangles=5000
    )
    assert plan_c.available_triangles == plan_a.available_triangles - 5000
    assert wood_c.triangle_count == wood_a.triangle_count
    assert [
        (round(float(s.origin[0]), 9), round(float(s.length), 9), round(float(s.width), 9))
        for s in plan_a.sprays if s.role in ("leader", "primary")
    ] == [
        (round(float(s.origin[0]), 9), round(float(s.length), 9), round(float(s.width), 9))
        for s in plan_c.sprays if s.role in ("leader", "primary")
    ]
    sec_a = sum(1 for s in plan_a.sprays if s.role == "secondary")
    sec_c = sum(1 for s in plan_c.sprays if s.role == "secondary")
    assert sec_c < sec_a
    assert (plan_a.foliage_triangles - plan_c.foliage_triangles) % 6 == 0
    assert plan_c.foliage_triangles <= plan_c.available_triangles
    assert plan_c.thinned_units > plan_a.thinned_units


@pytest.mark.parametrize(
    "species,height,radius",
    [
        ("juniper", 600.0, 50.0),
        ("juniper", 500.0, 40.0),
        ("juniper", 1500.0, 100.0),
        ("spruce", 1500.0, 100.0),
        ("spruce", 2500.0, 180.0),
    ],
)
@pytest.mark.parametrize("seed", [7, 77, 303, 1024])
def test_tall_narrow_conifer_lod2_stays_in_triangle_cap(
    species: str, height: float, radius: float, seed: int
) -> None:
    """#1242 review P0: tall/narrow crowns with many tiers never let trunk-hugging
    fans push the hard LOD2 800-triangle ceiling; the emitted parts match the plan."""
    parts = forge_plant(
        SpriteRef("species", species), height, radius, seed=seed, lod=LOD2, cache=None
    )
    counts = {p.name: p.mesh.triangle_count for p in parts}
    plan, wood = _conifer_plan(species, height, radius, seed, lod=LOD2)
    assert wood.triangle_count == plan.wood_triangles == counts[PART_WOOD]
    assert plan.foliage_triangles == counts[PART_FOLIAGE]
    assert plan.foliage_triangles <= plan.available_triangles
    total = sum(counts.values())
    assert total == plan.wood_triangles + plan.foliage_triangles
    assert total <= LOD2_TRIANGLE_BUDGET == 800


@pytest.mark.parametrize("species", CONIFER_SPECIES)
@pytest.mark.parametrize("seed", [7, 303, 1024])
def test_conifer_stratified_sprays_unique_boughs_and_jittered_tiers(
    species: str, seed: int,
) -> None:
    """#1242: secondary units sit at deterministic equal-stratum centres along their
    branch, every tier has coverage, tier pitch is jittered and no two boughs are
    identical rotated copies."""
    from open_garden_planner.core.plant_forge.woody import _CONIFER_SECONDARY_BOUNDS

    for h, r in ((877.0, 127.0), (480.0, 160.0)):
        plan, _wood = _conifer_plan(species, h, r, seed, lod=LOD0)
        primary = [s for s in plan.sprays if s.role == "primary"]
        secondary = [s for s in plan.sprays if s.role == "secondary"]
        assert primary and secondary
        keys = {
            (
                round(s.length, 6), round(s.width, 6), round(s.spread, 6),
                round(s.side_a, 6), round(s.side_b, 6), round(s.ascend, 6),
            )
            for s in primary
        }
        assert len(keys) == len(primary), "primary boughs must not repeat as rotated copies"
        sec_keys = {
            (
                round(s.length, 6), round(s.width, 6), round(s.spread, 6),
                round(s.side_a, 6), round(s.side_b, 6),
            )
            for s in secondary
        }
        assert len(sec_keys) >= 0.98 * len(secondary)
        # deterministic equal-stratum positions per branch
        s0, s1 = _CONIFER_SECONDARY_BOUNDS[plan.kind]
        by_branch: dict[int, list[float]] = {}
        for spray in secondary:
            by_branch.setdefault(spray.branch_id, []).append(spray.root_s)
        assert by_branch
        for positions in by_branch.values():
            ordered = sorted(positions)
            count = len(ordered)
            expected = [s0 + (j + 0.5) / count * (s1 - s0) for j in range(count)]
            np.testing.assert_allclose(ordered, expected, atol=1e-9)
            assert len({round(value, 9) for value in ordered}) == count
        tier_prim = {s.tier for s in primary}
        tier_sec = {s.tier for s in secondary}
        assert tier_prim == set(range(plan.n_tiers))
        assert tier_sec == set(range(plan.n_tiers))
        # no repeated rings at a single pitch: height gaps and branch lengths vary
        gaps = np.diff(plan.tier_heights)
        assert gaps.size >= 3
        assert float(np.ptp(gaps)) > 0.002 * h
        assert float(np.std(gaps) / max(float(np.mean(gaps)), 1e-9)) > 0.01
        tier_lengths = [
            [br.length for br in plan.branches if br.tier == tier]
            for tier in range(plan.n_tiers)
        ]
        assert all(len(row) == len(tier_lengths[0]) for row in tier_lengths)
        assert all(max(row) > 1.05 * min(row) for row in tier_lengths if len(row) > 1)


def test_conifer_kind_axes_pine_bands_and_juniper_upright_sprays() -> None:
    """#1242: spruce secondaries hang downward in narrow sprays, pine fans ascend under
    the broad umbrella, and juniper's upright-leaning sprays radiate in 3-D to fill the
    gaps between tiers. Pine needles are the slimmest sprays; juniper's upright fur is a
    little broader than the hanging spruce twigs."""
    axis_z: dict[str, list[float]] = {kind: [] for kind in CONIFER_SPECIES}
    spreads: dict[str, list[float]] = {kind: [] for kind in CONIFER_SPECIES}
    aspects: dict[str, list[float]] = {kind: [] for kind in CONIFER_SPECIES}
    juniper_low: list[float] = []
    juniper_neg: list[float] = []
    for species in CONIFER_SPECIES:
        for seed in (7, 303, 1024):
            for h, r in ((877.0, 127.0), (480.0, 160.0)):
                plan, _wood = _conifer_plan(species, h, r, seed, lod=LOD0)
                sprays = [s for s in plan.sprays if s.role in ("primary", "secondary")]
                weights = np.asarray([s.length for s in sprays], dtype=np.float64)
                zs = np.asarray([s.axis[2] for s in sprays], dtype=np.float64)
                axis_z[species].append(float((weights * zs).sum() / weights.sum()))
                sec = [s for s in sprays if s.role == "secondary"]
                spreads[species].extend(s.spread for s in sec)
                aspects[species].extend(s.width / max(s.length, 1e-9) for s in sec)
                if species == "juniper":
                    sec_z = np.asarray([s.axis[2] for s in sec], dtype=np.float64)
                    juniper_low.append(float((sec_z < 0.30).mean()))
                    juniper_neg.append(float((sec_z < 0.0).mean()))
    mean_z = {kind: float(np.mean(values)) for kind, values in axis_z.items()}
    # Juniper stays upright-leaning overall, but its secondary sprays radiate in 3-D
    # (measured mean z 0.30, 23 % pointing downward) instead of forming vertical comb
    # teeth with empty slits below each tier.
    assert 0.20 < mean_z["juniper"] < 0.55
    assert mean_z["pine"] > 0.55
    assert mean_z["spruce"] < -0.10
    assert mean_z["pine"] > mean_z["juniper"] > mean_z["spruce"]
    assert float(np.mean(spreads["spruce"])) < float(np.mean(spreads["juniper"]))
    assert float(np.mean(spreads["juniper"])) < float(np.mean(spreads["pine"]))
    assert float(np.mean(aspects["pine"])) < float(np.mean(aspects["spruce"]))
    assert float(np.mean(aspects["spruce"])) < float(np.mean(aspects["juniper"]))
    assert 0.35 <= float(np.mean(juniper_low)) <= 0.70
    assert float(np.mean(juniper_neg)) >= 0.10
    # Scots pine stays a broad umbrella, but with a gently domed crown: branch tips end
    # below the ceiling, no plume is sheared flat at z = height_cm, and every band's
    # branch wood sits inside its needle sprays.
    for seed in (7, 303, 1024):
        for lod in (LOD0, LOD1, LOD2):
            plan, _wood = _conifer_plan("pine", 480.0, 160.0, seed, lod=lod)
            assert max(float(br.end[2]) for br in plan.branches) <= 0.93 * 480.0
            parts = forge_plant(
                SpriteRef("species", "pine"), 480.0, 160.0, seed=seed, lod=lod, cache=None
            )
            foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
            z = foliage.positions[:, 2]
            assert float(z.min()) > 0.35 * 480.0
            # Only the leader's central tip vertex may sit at the top; the old flat-cut
            # crown clamped 600-1,200 needle vertices into one plane at height_cm.
            at_top = z >= float(z.max()) - 1e-3
            assert int(at_top.sum()) <= 2, (seed, lod, int(at_top.sum()))
            top_r = np.hypot(foliage.positions[at_top, 0], foliage.positions[at_top, 1])
            assert float(top_r.max()) <= 0.25 * 160.0, (seed, lod, float(top_r.max()))
            if lod == LOD0:
                metrics = _conifer_silhouette_metrics(foliage, 480.0, 160.0)
                # The old sheared ceiling left a 0.90-1.04 R wide top band; the domed
                # umbrella tapers to 0.52-0.64 R (width as a fraction of 2 R).
                assert metrics["top"] <= 0.80, (seed, lod, metrics)
            bands = []
            for low, high in ((0.4, 0.6), (0.6, 0.8), (0.8, 0.95)):
                band = foliage.positions[(z >= low * 480.0) & (z < high * 480.0)]
                bands.append(float(np.ptp(band[:, 0])) if len(band) else 0.0)
            assert bands[1] >= 0.8 * bands[0], (seed, lod, bands)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD).positions
            for low, high in ((0.5, 0.7), (0.7, 0.9)):
                branch = wood[(wood[:, 2] >= low * 480.0) & (wood[:, 2] < high * 480.0)]
                needles = foliage.positions[
                    (foliage.positions[:, 2] >= low * 480.0)
                    & (foliage.positions[:, 2] < high * 480.0)
                ]
                assert len(branch) and len(needles)
                assert float(np.hypot(branch[:, 0], branch[:, 1]).max()) <= float(
                    np.hypot(needles[:, 0], needles[:, 1]).max()
                ), (seed, lod, low, high)


@pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
@pytest.mark.parametrize(
    "height,radius,seed",
    [
        (480.0, 130.0, 7),
        (480.0, 195.0, 303),
        (320.0, 120.0, 303),
        (300.0, 110.0, 303),
    ],
)
def test_pine_apex_is_a_dense_conical_tuft_above_a_shortened_trunk(
    height: float, radius: float, seed: int, lod: int,
) -> None:
    """#1242 owner retest 4: the old crown ended as a bare brown trunk pole (wood to
    0.94 h) ringed by flat horizontal tier spokes: above 0.95 h its foliage spanned
    up to 0.99-1.00 R at LOD2 (0.57-0.63 R at LOD0), and at 0.90-0.95 h it still
    reached 0.88-1.04 R. The apex is now whorls of ascending needle-tufted shoots
    over a trunk that stops at 0.84 h; every upper band tapers inward (<= 0.78 R at
    0.90-0.95 h, <= 0.62 R above 0.95 h), the top wraps the axis in all twelve
    azimuth sectors, and still one central tip reaches height_cm inside 0.25 R."""
    plan, _wood = _conifer_plan("pine", height, radius, seed, lod=lod)
    assert max(float(br.end[2]) for br in plan.branches) <= 0.93 * height
    parts = forge_plant(
        SpriteRef("species", "pine"), height, radius, seed=seed, lod=lod, cache=None
    )
    wood = next(p.mesh for p in parts if p.name == PART_WOOD).positions.astype(np.float64)
    sides = 6
    trunk_segs = 8 if lod == LOD0 else 3
    trunk_top = float(wood[: trunk_segs * 2 * sides, 2].max())
    assert trunk_top <= 0.86 * height, (
        height, radius, seed, lod, trunk_top / height
    )
    foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
    positions = foliage.positions.astype(np.float64)
    z = positions[:, 2]
    r_xy = np.hypot(positions[:, 0], positions[:, 1])
    at_top = z >= float(z.max()) - 1e-3
    assert int(at_top.sum()) <= 2, (height, radius, seed, lod, int(at_top.sum()))
    assert float(r_xy[at_top].max()) <= 0.25 * radius
    apex = z >= 0.96 * height
    assert float(r_xy[apex].max()) <= 0.72 * radius, (
        height, radius, seed, lod, float(r_xy[apex].max()) / radius
    )
    upper = (z >= 0.90 * height) & (z < 0.95 * height)
    top = z >= 0.95 * height
    assert upper.any() and top.any()
    assert float(r_xy[upper].max()) <= 0.78 * radius, (
        height, radius, seed, lod, float(r_xy[upper].max()) / radius
    )
    assert float(r_xy[top].max()) <= 0.62 * radius, (
        height, radius, seed, lod, float(r_xy[top].max()) / radius
    )
    high = positions[z >= 0.88 * height]
    azimuth = np.degrees(np.arctan2(high[:, 1], high[:, 0])) % 360.0
    sectors = np.histogram(azimuth, bins=12, range=(0.0, 360.0))[0]
    assert int(sectors.min()) >= (8 if lod == LOD2 else 20), (
        height, radius, seed, lod, sectors.tolist()
    )


@pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
@pytest.mark.parametrize("seed", [7, 303, 1024])
@pytest.mark.parametrize("species", CONIFER_SPECIES)
def test_conifer_narrow_and_wide_examples_hold_truth_and_palette(
    species: str, seed: int, lod: int,
) -> None:
    """#1242 acceptance sweep: narrow and wide examples of all three conifers over
    seeds 7/303/1024 at every LOD stay inside caps/dimensions, keep the palette
    albedo band and hue anchors, and carry seasonless geometry with a real top."""
    sprite = SpriteRef("species", species)
    pal = PALETTES[palette_key(recipe_for(sprite))]
    anchor_hues = [
        _hue_deg(
            np.array(
                [int(pal[k][1:3], 16), int(pal[k][3:5], 16), int(pal[k][5:7], 16)],
                dtype=np.float64,
            ) / 255.0
        )
        for k in ("t0", "t1", "b0", "b1")
    ]
    centre = anchor_hues[0]
    anchor_offsets = [(ah - centre + 180.0) % 360.0 - 180.0 for ah in anchor_hues]
    cap = triangle_budget_for_lod(lod)
    for h, r in ((877.0, 127.0), (480.0, 160.0)):
        parts = forge_plant(sprite, h, r, seed=seed, lod=lod, cache=None)
        assert sum(p.mesh.triangle_count for p in parts) <= cap
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        assert foliage.triangle_count > 0 and wood.triangle_count > 0
        all_pos = np.concatenate([p.mesh.positions for p in parts]).astype(np.float64)
        assert float(all_pos[:, 2].min()) == pytest.approx(0.0, abs=1e-3)
        assert abs(float(all_pos[:, 2].max()) - h) <= 0.03 * h
        assert float(np.hypot(foliage.positions[:, 0], foliage.positions[:, 1]).max()) <= (
            1.10 * r
        )
        assert float(np.hypot(wood.positions[:, 0], wood.positions[:, 1]).max()) <= (
            1.10 * r
        )
        span = max(float(np.ptp(all_pos[:, 0])), float(np.ptp(all_pos[:, 1])))
        assert abs(span - 2.0 * r) <= 0.10 * 2.0 * r
        srgb = _linear_to_srgb01(foliage.colors[:, :3].astype(np.float64))
        luma = srgb @ np.array([0.2126, 0.7152, 0.0722]) * 255.0
        assert float(luma.min()) >= 40.0
        assert float(luma.max()) <= 240.0
        mean_hue = _hue_deg(srgb.mean(axis=0))
        mean_offset = (mean_hue - centre + 180.0) % 360.0 - 180.0
        assert min(anchor_offsets) - 5.0 <= mean_offset <= max(anchor_offsets) + 5.0
        # a real leader reaches the top
        assert float(foliage.positions[:, 2].max()) == pytest.approx(h, abs=0.03 * h)
        # every conifer keeps its seasonal/area coverage: surface area ratio guard
        surface = crown_surface_cm2(h, r, traits_for(sprite).crown.trunk_share)
        tri = foliage.positions.astype(np.float64)[foliage.indices]
        area = float(
            np.linalg.norm(
                np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
            ).sum() / 2.0
        )
        assert area / surface >= 0.8


@pytest.mark.parametrize(
    "species,height,radius,seed",
    [
        ("spruce", 877.0, 127.0, 7),
        ("spruce", 480.0, 160.0, 202),
        ("pine", 480.0, 130.0, 7),
        ("pine", 480.0, 195.0, 303),
        ("juniper", 150.0, 50.0, 7),
        ("juniper", 150.0, 95.0, 1024),
    ],
)
def test_conifer_trunk_base_has_no_dogleg_kink(
    species: str, height: float, radius: float, seed: int,
) -> None:
    """#1242 P1: cubic smoothstep collar over the lower half keeps every trunk segment
    bend small (the old short linear collar kinked 16-45 degrees at the base)."""
    parts = forge_plant(
        SpriteRef("species", species), height, radius, seed=seed, lod=LOD0, cache=None
    )
    wood = next(p.mesh for p in parts if p.name == PART_WOOD).positions.astype(np.float64)
    sides = 6
    trunk_segs = 8
    rings: list[np.ndarray] = []
    for j in range(trunk_segs):
        seg = wood[j * 2 * sides:(j + 1) * 2 * sides]
        r0 = seg[:sides].mean(axis=0)
        r1 = seg[sides:].mean(axis=0)
        if j == 0:
            rings.append(r0)
        rings.append(r1)
    deltas = np.diff(np.asarray(rings), axis=0)
    unit = deltas / np.maximum(np.linalg.norm(deltas, axis=1, keepdims=True), 1e-9)
    angles = [
        float(np.degrees(np.arccos(np.clip(float(unit[i] @ unit[i - 1]), -1.0, 1.0))))
        for i in range(1, len(unit))
    ]
    assert max(angles) < 12.0, (species, seed, angles)


def _trunk_slice_is_hidden(
    origin: np.ndarray, directions: np.ndarray, triangles: np.ndarray,
) -> bool:
    """True when every camera ray from ``origin`` reaches foliage before the sky."""
    v0 = triangles[:, 0]
    e1 = triangles[:, 1] - v0
    e2 = triangles[:, 2] - v0
    for direction in directions:
        pvec = np.cross(direction[None, :], e2)
        det = (e1 * pvec).sum(axis=1)
        ok = np.abs(det) > 1e-10
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        tvec = origin - v0
        u = (tvec * pvec).sum(axis=1) * inv
        qvec = np.cross(tvec, e1)
        v = (qvec @ direction) * inv
        t = (e2 * qvec).sum(axis=1) * inv
        hit = (
            ok & (u >= -1e-5) & (v >= -1e-5) & (u + v <= 1.0 + 1e-5) & (t > 1e-4)
        )
        if not bool(hit.any()):
            return False
    return True


def _trunk_centres(wood_positions: np.ndarray) -> np.ndarray:
    """Centreline ring centres of the LOD0 eight-segment, six-sided trunk tube."""
    sides, trunk_segs = 6, 8
    rings: list[np.ndarray] = []
    for j in range(trunk_segs):
        seg = wood_positions[j * 2 * sides:(j + 1) * 2 * sides]
        if j == 0:
            rings.append(seg[:sides].mean(axis=0))
        rings.append(seg[sides:].mean(axis=0))
    return np.asarray(rings, dtype=np.float64)


def _trunk_unshrouded_share(
    wood_positions: np.ndarray,
    foliage,
    height: float,
    z_fractions: np.ndarray,
) -> float:
    """Share of trunk samples where at least one horizontal/25-degree ray misses foliage."""
    centres = _trunk_centres(wood_positions.astype(np.float64))
    zs = centres[:, 2]
    tri = foliage.positions.astype(np.float64)[foliage.indices]
    azimuths = np.linspace(0.0, 2.0 * math.pi, 6, endpoint=False)
    elevations = (0.0, math.radians(25.0))
    unshrouded = 0
    samples = 0
    for fraction in z_fractions:
        zq = float(fraction) * height
        origin = np.array([
            np.interp(zq, zs, centres[:, 0]),
            np.interp(zq, zs, centres[:, 1]),
            zq,
        ])
        for elevation in elevations:
            directions = np.column_stack([
                np.sin(azimuths) * math.cos(elevation),
                np.cos(azimuths) * math.cos(elevation),
                np.full(len(azimuths), math.sin(elevation)),
            ])
            samples += 1
            if not _trunk_slice_is_hidden(origin, directions, tri):
                unshrouded += 1
    return unshrouded / max(samples, 1)


def test_conifer_trunk_is_shrouded_by_foliage() -> None:
    """#1242 P1: juniper and spruce foliage hides the central trunk from every sampled
    horizontal/oblique view between 25 % and 84 % height; an umbrella pine keeps its
    intentional bare lower trunk."""
    z_samples = np.linspace(0.25, 0.84, 5)
    cases = (
        ("juniper", 150.0, 50.0, 303, 0.30),
        ("juniper", 150.0, 95.0, 303, 0.30),
        ("spruce", 877.0, 127.0, 77, 0.30),
        ("spruce", 480.0, 160.0, 303, 0.30),
        ("pine", 480.0, 160.0, 303, 0.80),
    )
    for species, height, radius, seed, limit in cases:
        parts = forge_plant(
            SpriteRef("species", species), height, radius, seed=seed, lod=LOD0, cache=None
        )
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        share = _trunk_unshrouded_share(wood.positions, foliage, height, z_samples)
        if species == "pine":
            assert share > limit, (species, share)
        else:
            assert share < limit, (species, radius, share)


@pytest.mark.parametrize("species", CONIFER_SPECIES)
def test_conifer_sprays_carry_own_wind_phase_and_rebuild_identically(
    species: str,
) -> None:
    """#1242: every spray owns a distinct wind phase (no whole-crown flash) and a
    rebuild of the same seed is byte-stable (no shape change on wind/season updates)."""
    plan, _wood = _conifer_plan(species, 480.0, 160.0, 303, lod=LOD0)
    phases = [sp.phase for sp in plan.sprays]
    assert len({round(value, 6) for value in phases}) >= 0.95 * len(phases)
    assert min(phases) >= 0.0 and max(phases) < 1.0
    sprite = SpriteRef("species", species)
    first = forge_plant(sprite, 480.0, 160.0, seed=303, lod=LOD0, cache=None)
    second = forge_plant(sprite, 480.0, 160.0, seed=303, lod=LOD0, cache=None)
    assert [p.name for p in first] == [p.name for p in second]
    for a, b in zip(first, second, strict=True):
        assert np.array_equal(a.mesh.positions, b.mesh.positions)
        assert np.array_equal(a.mesh.indices, b.mesh.indices)
        assert np.array_equal(a.mesh.uvs, b.mesh.uvs)
    foliage = next(p.mesh for p in first if p.name == PART_FOLIAGE)
    uv_phase = foliage.uvs[:, 1]
    assert len(np.unique(np.round(uv_phase, 6))) >= 0.5 * len(plan.sprays)


@pytest.mark.parametrize("lod", [LOD0, LOD1])
@pytest.mark.parametrize(
    "species,height,radius,seed",
    [
        ("spruce", 877.0, 127.0, 77),
        ("spruce", 800.0, 120.0, 101),
        ("spruce", 480.0, 160.0, 7),
        ("pine", 480.0, 130.0, 7),
        ("pine", 480.0, 195.0, 303),
        ("juniper", 150.0, 50.0, 7),
        ("juniper", 150.0, 95.0, 303),
        ("juniper", 160.0, 55.0, 303),
        ("conifer", 520.0, 140.0, 101),
    ],
)
def test_conifer_sprays_stay_narrow_without_palm_blades(
    species: str, height: float, radius: float, seed: int, lod: int,
) -> None:
    """#1242 owner manual test: no spray reads as a broad palm blade. Primary boughs,
    leader spire, trunk-hugging 3-lobed fans and secondary needle volume all stay slim
    folded ribbons at LOD0/LOD1, including the conservative generic conifer."""
    plan, _wood = _conifer_plan(species, height, radius, seed, lod=lod)
    limits = {"leader": 0.12, "primary": 0.09, "trunk": 0.25, "secondary": 0.281}
    for role, limit in limits.items():
        sprays = [s for s in plan.sprays if s.role == role]
        if role in ("leader", "primary", "secondary"):
            assert sprays, (species, lod, role)
        for spray in sprays:
            aspect = spray.width / max(spray.length, 1e-9)
            assert aspect <= limit, (species, lod, role, aspect, spray.width, spray.length)
    if species == "spruce":
        # Wide spruce trunk fans are capped at 10 cm (3-lobed at LOD0/LOD1), so the
        # upper trunk no longer wears a 23 cm smooth single-blade green wrap.
        trunk = [s for s in plan.sprays if s.role == "trunk"]
        assert trunk and max(s.width for s in trunk) <= 10.1
    primaries = [s for s in plan.sprays if s.role == "primary"]
    for spray in primaries:
        fork_span = (
            abs(math.sin(spray.spread)) * max(spray.side_a, spray.side_b) * spray.length
            + 0.5 * spray.width
        ) / max(spray.length, 1e-9)
        assert fork_span <= 0.24, (species, lod, fork_span, spray.spread)


@pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
@pytest.mark.parametrize(
    "height,radius,seed",
    [
        (480.0, 195.0, 303),
        (480.0, 130.0, 7),
        (320.0, 120.0, 303),
        (877.0, 127.0, 303),
    ],
)
def test_pine_secondaries_are_slim_terminal_single_needles(
    height: float, radius: float, seed: int, lod: int,
) -> None:
    """#1242 owner manual retests 1-4: the pine's palm-frond/plank look came from
    3-lobe folded primary boughs and leader ribbon (up to 6.4 cm wide x 2 m), wide
    folded needles (4.5 cm x 63 cm) and then a coarse blade look at LOD1/LOD2.
    Every pine spray is now one slim flat 1-triangle needle at every LOD (budget
    cost 1): the apex is a central shoot plus whorls of ascending terminal shoots
    each carrying slim needles, primaries are bare inner boughs carrying a single
    terminal shoot from root_s 0.50, secondaries are terminal needles at raw aspect
    <= 0.07 (final aspect <= 0.06, max fitted width <= 8 cm). Post-fit area coverage
    stays >= 0.9 crown surface at every LOD, and the LOD2 fixed-point solve stays
    below the 8.0 runaway cap."""
    from open_garden_planner.core.plant_forge.woody import (
        _CONIFER_SECONDARY_BOUNDS,
        _spray_cost,
    )

    plan, _wood = _conifer_plan("pine", height, radius, seed, lod=lod)
    secondary = [s for s in plan.sprays if s.role == "secondary"]
    assert secondary
    assert _CONIFER_SECONDARY_BOUNDS["pine"] == (0.55, 0.99)
    for spray in plan.sprays:
        if spray.role not in ("leader", "primary", "secondary"):
            continue
        assert spray.lobes == 1, (lod, spray.role, spray.lobes)
        assert spray.segments == 1, (lod, spray.role, spray.segments)
        assert spray.flat is True, (lod, spray.role, spray.flat)
        aspect = spray.width / max(spray.length, 1e-9)
        assert aspect <= 0.07, (
            lod, spray.role, aspect, spray.width, spray.length,
        )
    for spray in secondary:
        assert 0.55 - 1e-9 <= spray.root_s <= 0.99 + 1e-9, (lod, spray.root_s)
        if lod == LOD2:
            assert spray.width * plan.scale < spray.length
    primaries = [s for s in plan.sprays if s.role == "primary"]
    assert all(s.root_s == pytest.approx(0.50) for s in primaries)
    if lod == LOD2:
        # A runaway solve hits the 8.0 cap with only ~0.3-0.5 surface coverage; the
        # radial-headroom cap and fixed-point guard keep every case <= 4.0.
        assert 1.5 <= plan.scale <= 4.5, (height, radius, seed, plan.scale)
    unit_cost = 1
    assert {_spray_cost(s.lobes, s.segments, s.flat) for s in secondary} == {unit_cost}
    assert plan.foliage_triangles == sum(
        _spray_cost(s.lobes, s.segments, s.flat) for s in plan.sprays
    )
    parts = forge_plant(
        SpriteRef("species", "pine"), height, radius, seed=seed, lod=lod, cache=None
    )
    foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
    assert foliage.triangle_count == plan.foliage_triangles
    assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(lod)
    tri = foliage.positions.astype(np.float64)[foliage.indices]
    area = float(
        0.5 * np.linalg.norm(
            np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
        ).sum()
    )
    surface = crown_surface_cm2(
        height, radius, traits_for(SpriteRef("species", "pine")).crown.trunk_share
    )
    assert area / surface >= 0.9, (height, radius, seed, lod, area / surface)
    # The emitted mesh itself carries no broad blade: every foliage triangle stays
    # a long slim needle (aspect <= 0.06, at most 8 cm wide across these cases).
    tri_area = 0.5 * np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
    )
    edges = np.stack(
        [
            np.linalg.norm(tri[:, 1] - tri[:, 0], axis=1),
            np.linalg.norm(tri[:, 2] - tri[:, 1], axis=1),
            np.linalg.norm(tri[:, 0] - tri[:, 2], axis=1),
        ],
        axis=1,
    )
    longest = edges.max(axis=1)
    width = 2.0 * tri_area / np.maximum(longest, 1e-9)
    assert float((width / np.maximum(longest, 1e-9)).max()) <= 0.06, (
        height, radius, seed, lod,
    )
    assert float(width.max()) <= 8.0, (height, radius, seed, lod, float(width.max()))


@pytest.mark.parametrize(
    "species,height,radius,seed",
    [
        ("spruce", 877.0, 127.0, 77),
        ("spruce", 800.0, 240.0, 77),
        ("spruce", 800.0, 120.0, 101),
    ],
)
def test_lod2_non_secondary_widths_are_capped_so_spires_stay_slim(
    species: str, height: float, radius: float, seed: int,
) -> None:
    """#1242 review P2: tall-spruce LOD2 widths used to multiply leader/trunk fans by
    13x into a 90 cm bowtie; only secondary needles carry the full far-LOD scale, while
    leader, primary boughs and trunk fans are capped at 3.5x and never exceed ~35 cm."""
    plan, _wood = _conifer_plan(species, height, radius, seed, lod=LOD2)
    assert plan.scale > 3.5, (height, radius, seed, plan.scale)
    other = min(plan.scale, 3.5)
    for role in ("leader", "primary"):
        sprays = [s for s in plan.sprays if s.role == role]
        assert sprays
        max_aspect = max(s.width * other / max(s.length, 1e-9) for s in sprays)
        assert max_aspect <= 0.23, (role, max_aspect, plan.scale)
    for spray in (s for s in plan.sprays if s.role == "trunk"):
        assert spray.width * other <= 35.1, (spray.width, plan.scale)
    parts = forge_plant(
        SpriteRef("species", species), height, radius, seed=seed, lod=LOD2, cache=None
    )
    foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
    tri = foliage.positions.astype(np.float64)[foliage.indices]
    area = float(
        0.5 * np.linalg.norm(
            np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
        ).sum()
    )
    surface = crown_surface_cm2(
        height, radius, traits_for(SpriteRef("species", species)).crown.trunk_share
    )
    assert area / surface >= 0.8


@pytest.mark.parametrize(
    "height,radius,seed",
    [(150.0, 50.0, 7), (150.0, 95.0, 303), (160.0, 55.0, 303), (160.0, 55.0, 101)],
)
def test_juniper_is_a_dense_ovoid_bush_not_a_bare_pole(
    height: float, radius: float, seed: int,
) -> None:
    """#1242 owner manual test: the juniper reads as a dense ovoid/columnar bush full
    from near the soil, with a rounded (not inverted-trapezoid) crown, no horizontal
    comb slits, 3-D needle fill between tiers and a shrouded trunk."""
    parts = forge_plant(
        SpriteRef("species", "juniper"), height, radius, seed=seed, lod=LOD0, cache=None
    )
    foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
    wood = next(p.mesh for p in parts if p.name == PART_WOOD)
    z = foliage.positions[:, 2]
    assert float(z.min()) <= 0.06 * height, (height, radius, seed, float(z.min()))
    assert float(z.max()) == pytest.approx(height, abs=0.03 * height)
    at_top = z >= float(z.max()) - 1e-3
    assert int(at_top.sum()) <= 2, (height, radius, seed, int(at_top.sum()))
    metrics = _conifer_silhouette_metrics(foliage, height, radius)
    # Dense silhouette with no empty horizontal rows between 5 % and 95 % height,
    # full from near the ground, widest in the middle and rounded at the top (the old
    # comb had top bands 0.73-0.84 of the mid width and a flat ceiling cut).
    assert metrics["bbox_occupancy"] >= 0.49, (height, radius, seed, metrics)
    assert metrics["empty_rows_5_95"] == 0, (height, radius, seed, metrics)
    mid = metrics["mid"]
    assert mid > 0.0
    assert metrics["top"] <= 0.60 * mid, (height, radius, seed, metrics)
    assert metrics["upper"] <= 0.95 * mid, (height, radius, seed, metrics)
    assert metrics["low"] >= 0.35 * mid, (height, radius, seed, metrics)
    plan, _wood = _conifer_plan("juniper", height, radius, seed, lod=LOD0)
    assert len([s for s in plan.sprays if s.role == "primary"]) >= 90
    secondary = [s for s in plan.sprays if s.role == "secondary"]
    assert len(secondary) >= 2_000
    sec_z = np.asarray([s.axis[2] for s in secondary], dtype=np.float64)
    assert 0.15 <= float(sec_z.mean()) <= 0.55
    assert float((sec_z < 0.30).mean()) >= 0.35
    assert float((sec_z < 0.0).mean()) >= 0.10
    share = _trunk_unshrouded_share(
        wood.positions, foliage, height, np.linspace(0.20, 0.86, 7)
    )
    assert share <= 0.40, (height, radius, seed, share)
