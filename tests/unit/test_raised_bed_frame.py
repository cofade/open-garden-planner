"""Unit tests: raised-bed frame materials are separate from the soil fill (#1322).

The frame material lives in ``metadata["raised_bed_frame_material"]``: an
absent, null or unknown value is the default wooden plank frame. The module is
Qt-free (stdlib + ``core.container_model`` only), so it can be imported by the
3D builder, the property table and the project loader alike.
"""

from __future__ import annotations

import pytest

from open_garden_planner.core import raised_bed_frame as rbf


def test_the_frame_materials_are_the_legacy_architectural_patterns() -> None:
    assert rbf.FRAME_MATERIALS == (
        "CORTEN", "STONE", "BRICK", "FLAGSTONE", "SLATE", "CONCRETE", "CLAY", "TERRACOTTA",
    )
    assert all(rbf.is_frame_material(token) for token in rbf.FRAME_MATERIALS)


@pytest.mark.parametrize("value", [
    None, "", "WOOD", "SOIL", "corten", "Corten", 1, True, ("CORTEN",),
])
def test_only_the_exact_architectural_tokens_are_frame_materials(value: object) -> None:
    assert not rbf.is_frame_material(value)


def test_an_absent_null_or_unknown_frame_material_is_the_wooden_default() -> None:
    for metadata in (None, {}, {"other": "CORTEN"},
                     {rbf.FRAME_MATERIAL_KEY: None},
                     {rbf.FRAME_MATERIAL_KEY: "WOOD"},
                     {rbf.FRAME_MATERIAL_KEY: "corten"},
                     {rbf.FRAME_MATERIAL_KEY: 3},
                     ["CORTEN"]):
        assert rbf.frame_material(metadata) is None, metadata
    for token in rbf.FRAME_MATERIALS:
        assert rbf.frame_material({rbf.FRAME_MATERIAL_KEY: token}) == token


def test_every_frame_material_maps_to_its_own_baked_palette_colour() -> None:
    from open_garden_planner.core.scene3d.builders import palette

    colours = [rbf.frame_material_color(token) for token in rbf.FRAME_MATERIALS]
    assert colours == [getattr(palette, token) for token in rbf.FRAME_MATERIALS]
    assert all(colour is not None for colour in colours)
    assert len({colour.srgb for colour in colours if colour is not None}) == len(rbf.FRAME_MATERIALS)
    for value in (None, "", "WOOD", "corten", 3):
        assert rbf.frame_material_color(value) is None


def test_the_legacy_migration_resets_only_frame_coloured_fills() -> None:
    # The old Modern Garden's rust corten and a palette stone fill are frame colours.
    assert rbf.is_frame_material_fill_colour("CORTEN", (139, 74, 42))
    assert rbf.is_frame_material_fill_colour("CORTEN", (156, 78, 44))
    assert rbf.is_frame_material_fill_colour("STONE", (162, 157, 147))
    # A dark soil brown is not close to any architectural frame's colour
    # (it is 43 from slate, beyond the 32 threshold).
    for token in rbf.FRAME_MATERIALS:
        assert not rbf.is_frame_material_fill_colour(token, (91, 70, 54)), token
    assert not rbf.is_frame_material_fill_colour("SLATE", (91, 70, 54))
    assert not rbf.is_frame_material_fill_colour(None, (139, 90, 43))
    assert rbf.DEFAULT_SOIL_HEX == "#8b5a2b"
    assert rbf.DEFAULT_SOIL_RGB == (139, 90, 43)


def test_every_frame_material_has_its_spec_and_wood_has_none() -> None:
    for token in rbf.FRAME_MATERIALS:
        spec = rbf.frame_material_spec(token)
        assert spec is not None
        thickness, surface = spec
        assert thickness > 0.0 and surface
    assert rbf.frame_material_spec("CORTEN") == (1.5, "corten")
    assert rbf.frame_material_spec("STONE") == (8.0, "masonry")
    assert rbf.frame_material_spec("CONCRETE") == (6.0, "concrete_wall")
    assert rbf.frame_material_spec("TERRACOTTA") == (4.0, "terracotta")
    for value in (None, "", "WOOD", "corten", 4):
        assert rbf.frame_material_spec(value) is None
