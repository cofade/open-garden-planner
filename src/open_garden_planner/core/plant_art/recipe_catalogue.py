"""Qt-free catalogue of what a custom 3D plant recipe may contain (#1040, ADR-089).

The operations ``list_plant_archetypes`` and ``set_plant_recipe`` (``ui/operations/recipes``)
serve it to agents; it lives in ``core`` so the operation body and the unit tests share it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from open_garden_planner.core.plant_art.recipes import ARCHETYPES, FLOWERS, FRUITS, PALETTES
from open_garden_planner.core.plant_art.traits3d import (
    BARK_COLORS,
    BRANCHING_BOUNDS,
    CROWN_BOUNDS,
    CROWN_SHAPES,
    LEAF_BOUNDS,
    LEAF_SHAPES,
    MAX_OVERRIDE_JSON_CHARS,
    BranchingTraits,
    CrownTraits,
    LeafTraits,
)

#: Where ``set_plant_recipe`` stores a recipe (see its tool description).
RECIPE_TARGETS = ("instance", "species", "plan_species", "library")


def _bounds_schema(
    bounds: Mapping[str, tuple[float, float]], defaults: object
) -> dict[str, dict[str, Any]]:
    return {
        key: {"min": lo, "max": hi, "default": getattr(defaults, key)}
        for key, (lo, hi) in bounds.items()
    }


def plant_archetype_catalogue() -> dict[str, Any]:
    """Everything an agent needs to write a valid ``set_plant_recipe`` payload."""
    return {
        "archetypes": sorted(ARCHETYPES),
        "palettes": sorted(PALETTES),
        "autumn_palettes": sorted(PALETTES),
        "blossom_specs": sorted(FLOWERS),
        # Fruit styles are part of the 2D recipe, not of the 3D override: listed for reference.
        "fruit_styles_reference_only": sorted(FRUITS),
        "crown_shapes": sorted(CROWN_SHAPES),
        "leaf_shapes": sorted(LEAF_SHAPES),
        "bark_colors": sorted(BARK_COLORS),
        "recipe_schema": {
            "archetype": "one of archetypes: the form builder (canopy = lollipop/standard "
            "tree, mound = bush/shrub, conifer, palm, hedge, climber, ...)",
            "palette": "one of palettes (leaf colour family)",
            "autumn_palette": "one of palettes (colour in autumn; deciduous only)",
            "deciduous": "bool: sheds its leaves in winter",
            "blossom_spec": "one of blossom_specs. null means INHERIT (an absent field and "
            "null are the same), not 'no blossom'; to suppress the species' seasonal bloom "
            "set bloom_months to [].",
            "bloom_months": "list of months 1..12 (Northern-Hemisphere calendar); [] = no "
            "seasonal bloom",
            "fruit_months": "list of months 1..12",
            "crown": {
                "shape": "one of crown_shapes",
                **_bounds_schema(CROWN_BOUNDS, CrownTraits()),
                "_notes": "trunk_share = clear-trunk fraction of the height; "
                "lobe_bias_az_deg = scene azimuth (0 = plan-up, clockwise) the heavier "
                "side of the canopy faces, lobe_bias_strength how strongly (0 = symmetric). "
                "The crown is fitted to the planned canopy diameter (FR-3D-PLANT-02, "
                "+/-10 %); a leaning crown keeps that diameter and shifts off-centre by at "
                "most 10 % of the radius, and no part lies more than 10 % outside the circle "
                "(a centred plant stays within 4 %)",
            },
            "branching": {
                "bark_color": "one of bark_colors or a #rrggbb hex",
                "_structure": "basal_stems, fork_height_share, fork_spread_deg and the "
                "crown lobe_bias_* fields are read ONLY by archetype 'canopy'; the other "
                "archetypes (mound, conifer, palm, hedge, ...) draw a fixed structure and "
                "ignore them",
                **_bounds_schema(BRANCHING_BOUNDS, BranchingTraits()),
                "_notes": "basal_stems 1 = single trunk, 2 = V-fork, 3..5 = multi-stem "
                "tree (archetype canopy only); fork_height_share = where the split starts as a fraction of the "
                "height (0 = at the soil); fork_spread_deg = each stem's outward lean",
            },
            "leaf": {
                "shape": "one of leaf_shapes",
                **_bounds_schema(LEAF_BOUNDS, LeafTraits()),
                "frilly": "bool",
                "narrow": "bool",
            },
        },
        "max_recipe_json_chars": MAX_OVERRIDE_JSON_CHARS,
        "precedence": "specimen recipe (target 'instance') over species recipe (target "
        "'species' / 'plan_species' / 'library') over the bundled species match over the "
        "bundled category fallback; crown/branching/leaf merge field by field, so send "
        "only what differs. Send recipe=null to clear.",
        "targets": {
            "instance": "this plant only (plant_instance metadata)",
            "species": "this plant's own species record on the plan",
            "plan_species": "every plant of this plant's species on the plan",
            "library": "also the species record in the local custom plant library "
            "(future plants added from it keep the recipe)",
        },
        "examples": {
            "v_forked_leaning_tree": {
                "crown": {"shape": "vase", "trunk_share": 0.34,
                          "lobe_bias_az_deg": 225.0, "lobe_bias_strength": 0.25},
                "branching": {"basal_stems": 2, "fork_height_share": 0.18,
                              "fork_spread_deg": 34.0, "gnarl": 0.16},
            },
            "bush_form_instead_of_standard": {
                "archetype": "mound",
                "crown": {"shape": "mound", "trunk_share": 0.06, "droop": 0.22},
            },
        },
    }


__all__ = ["RECIPE_TARGETS", "plant_archetype_catalogue"]
