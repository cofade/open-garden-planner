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
