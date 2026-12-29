"""3D morphological and phenological traits per plant recipe (Phase 17 L3.0, #387).

The 2D sprite recipes in ``recipes.py`` describe a plant from straight above: its
archetype, leaf palette, and feature accents. Building the same plant in 3D and
animating it across the year requires the vertical and seasonal traits a top-down
sprite never needed:

- **Crown shape** (``CrownTraits``): crown form name, clear-trunk fraction, vertical
  taper (pyramid/egg vs. vase), leaf/twig droop, and horizontal aspect.
- **Branching** (``BranchingTraits``): space-colonisation attractor count, pipe-model
  exponent, trunk base radius ratio, apical tropism, branch gnarl, and 2D-sourced
  bark colour + linear-light shade (``WHITE_BARK_SHADE = 0.7`` for birch so sun-lit
  white bark never clips).
- **Leaves** (``LeafTraits``): leaf shape kind, reference leaf length (cm),
  width-to-length ratio, recipe ``leaf_scale``, ``frilly`` and ``narrow`` flags.
- **Season & phenology** (on ``Traits3D``): ``deciduous`` flag, Northern-Hemisphere
  illustrative ``bloom_months`` (1..12) and ``blossom_spec``, ``harvest_weeks``
  (weeks relative to last spring frost from ``plant_species.json``), ``fruit_months``
  derived from the harvest window via ``fruit_months_from_harvest_window``,
  ``autumn_palette`` (always a key of ``recipes.PALETTES``) and ``frost_hardy_bloom``
  (does the plant flower before the last frost and after the first one: #940).
- **Flowers** (``FlowerTraits``, #940): where they stand (on the crown's surface, on
  scapes above a bulb's leaves, on stem tips), their real size, cup and facing, and the
  share of the crown they cover in full bloom; ``bloom_leaf_density``: the leaves a
  plant that flowers before or with them carries while it is in flower.

Standard library only (no Qt, no numpy — pinned by ``tests/unit/test_plant_art.py``).
"""

from __future__ import annotations

import datetime
import functools
import json
import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Final

from .recipes import ARCHETYPES, CATEGORIES, FLOWERS, PALETTES, SPECIES, Recipe, palette_key
from .resolve import GROUP_CATEGORIES, GROUP_SPECIES, SpriteRef, resolve_sprite

#: Linear-light multiplier for birch white bark (``FLOWERS["white"][0] == "#e8e4d8"``)
#: so a low winter sun (14° elevation, n·l ≈ 0.97) never clips trunk pixels to 255.
WHITE_BARK_SHADE: Final[float] = 0.7

#: Reference temperate Northern-Hemisphere last spring frost date (25 April) used when
#: converting ``(harvest_start, harvest_end)`` week offsets to default ``fruit_months``
#: without a plan-specific frost date.
REFERENCE_LAST_FROST: Final[datetime.date] = datetime.date(2026, 4, 25)

#: Allowed crown shape names.
CROWN_SHAPES: Final[frozenset[str]] = frozenset({
    "round",
    "oval",
    "pyramidal",
    "columnar",
    "vase",
    "spreading",
    "weeping",
    "conical",
    "tiered",
    "umbrella",
    "fan",
    "mound",
    "flat",
    "upright",
})

#: Allowed 3D leaf shape names.
LEAF_SHAPES: Final[frozenset[str]] = frozenset({
    "diamond",
    "ovate",
    "lobed",
    "needle",
    "strap",
    "frond",
    "pinnate",
    "cordate",
    "cupped",
})

#: Allowed 2D-sourced bark hex colours (from ``object_art.materials.MATERIALS`` and
#: ``plant_art.recipes``; drift-guarded in ``tests/unit/test_plant_art.py``).
BARK_WALNUT: Final[str] = "#66432c"       # MATERIALS["walnut"]["mid"]
BARK_WALNUT_DARK: Final[str] = "#3f2617"  # MATERIALS["walnut"]["dark"]
BARK_OAK: Final[str] = "#7d5029"          # MATERIALS["oak"]["dark"]
BARK_TEAK: Final[str] = "#69401c"         # MATERIALS["teak"]["dark"]
BARK_PINE: Final[str] = "#54401e"         # MATERIALS["pine"]["occ"]
BARK_SHINGLE: Final[str] = "#78695a"      # MATERIALS["shingle"]["mid"]
BARK_GREY: Final[str] = "#5f584b"         # MATERIALS["grey_wood"]["dark"]
BARK_BIRCH: Final[str] = FLOWERS["white"][0]  # "#e8e4d8", shaded by WHITE_BARK_SHADE
BARK_STEM: Final[str] = PALETTES["olive"]["b0"]  # "#46601f", herbaceous green stem

BARK_COLORS: Final[frozenset[str]] = frozenset({
    BARK_WALNUT,
    BARK_WALNUT_DARK,
    BARK_OAK,
    BARK_TEAK,
    BARK_PINE,
    BARK_SHINGLE,
    BARK_GREY,
    BARK_BIRCH,
    BARK_STEM,
})


@dataclass(frozen=True, slots=True)
class CrownTraits:
    """3D crown envelope parameters."""

    shape: str = "round"
    trunk_share: float = 0.30
    taper: float = 0.0
    droop: float = 0.15
    aspect_xy: float = 1.0
    #: Directional lean of the canopy (a tree growing away from a wall): the scene
    #: azimuth the heavier side faces (0 = +y/plan-up, clockwise, degrees) and how
    #: strongly (0 = symmetric, the bundled default).
    lobe_bias_az_deg: float = 0.0
    lobe_bias_strength: float = 0.0


@dataclass(frozen=True, slots=True)
class BranchingTraits:
    """Space-colonisation and pipe-model branching parameters."""

    attractors: int = 520
    pipe_exponent: float = 2.5
    trunk_base_ratio: float = 0.018
    apical_bias: float = 0.12
    gnarl: float = 0.08
    bark_color: str = BARK_WALNUT
    bark_shade: float = 1.0
    #: Multi-stem / forked form: 1 = a single trunk (the bundled default), 2 = a V-fork,
    #: 3..5 = a multi-stem bush. ``fork_height_share`` is where the split starts as a
    #: fraction of the plant's height (0 = at the soil line); ``fork_spread_deg`` is
    #: each stem's outward lean from vertical.
    basal_stems: int = 1
    fork_height_share: float = 0.0
    fork_spread_deg: float = 28.0


@dataclass(frozen=True, slots=True)
class LeafTraits:
    """3D micro-leaf / blade / frond geometry traits."""

    shape: str = "ovate"
    length_cm: float = 12.0
    width_ratio: float = 0.60
    leaf_scale: float = 1.0
    frilly: bool = False
    narrow: bool = False


#: The four named rosette habits (#1238) plus the neutral fallback for every other
#: ``a="rosette"`` recipe. All angles and ratios are dimensionless; the forge maps
#: them to the plant's measured height and radius.
ROSETTE_PROFILES: Final[frozenset[str]] = frozenset(
    {"closed_heart", "open_whorl", "upright_ribbed", "ruffled", "neutral"}
)


@dataclass(frozen=True, slots=True)
class RosetteTraits:
    """How a rosette builds its whorl in 3D (#1238): one small immutable habit record.

    ``profile``: one of :data:`ROSETTE_PROFILES`. ``inner_wrap``: how far the inner
    blades return inward over the heart (0 = none, ~0.85 = closed cabbage heart).
    ``arch_drop``: how much lower the outer blades sit than the inner heart, as a share
    of the height. ``leaf_width``: blade width multiplier on the measured radius;
    ``cup``: signed edge lift (positive edges above the centre rib, negative droop);
    ``roll``: signed twist of the blade across its length; ``waviness``: margin curl
    amplitude; ``stalk_share``: petiole share of the blade length before it widens;
    ``tip_width``: rounded tip breadth as a share of the widest blade width (a high
    value gives the broad rounded leaf of cabbage/lettuce, a lower one a softer or
    lobed taper, never a spike); ``rib_width``: centre rib prominence; ``rib_color``:
    an explicit ``#rrggbb`` from the recipe, or ``None`` to tint the leaf colour;
    ``outer_count``: the recipe's ``n_out`` as an outer-fan count cue, or ``None``
    for the default; ``stagger``: the azimuth offset between successive whorls so
    inner faces cannot lie coplanar.
    """

    profile: str = "neutral"
    inner_wrap: float = 0.20
    arch_drop: float = 0.45
    leaf_width: float = 1.0
    cup: float = 0.14
    roll: float = 0.05
    waviness: float = 0.16
    stalk_share: float = 0.10
    tip_width: float = 0.50
    rib_width: float = 1.0
    rib_color: str | None = None
    outer_count: int | None = None
    stagger: float = 0.44
    #: Relative blade count against the builder's base count: a dense closed
    #: cabbage heart versus a loose open lettuce whorl or a sparse upright chard.
    blade_density: float = 1.0
    #: One-sided reach bias around the plant: closed cabbage stays compact and
    #: round, while lettuce and kale show the irregular spread of their open fans.
    asymmetry: float = 0.22


#: Base habits for the four named rosette recipes; every other rosette uses the
#: neutral record (safe fallback: open whorl with gentle cup, roll and waviness).
_ROSETTE_PROFILES: Final[dict[str, RosetteTraits]] = {
    "closed_heart": RosetteTraits(
        profile="closed_heart", inner_wrap=0.86, arch_drop=0.30, leaf_width=1.22,
        cup=0.30, roll=0.02, waviness=0.04, stalk_share=0.06, tip_width=0.64,
        rib_width=1.0, stagger=0.55, blade_density=1.0, asymmetry=0.10,
    ),
    "open_whorl": RosetteTraits(
        profile="open_whorl", inner_wrap=0.22, arch_drop=0.52, leaf_width=1.10,
        cup=0.22, roll=0.10, waviness=0.30, stalk_share=0.10, tip_width=0.48,
        rib_width=0.9, stagger=0.42, blade_density=0.68, asymmetry=0.24,
    ),
    "upright_ribbed": RosetteTraits(
        profile="upright_ribbed", inner_wrap=0.30, arch_drop=0.38, leaf_width=1.12,
        cup=0.16, roll=0.03, waviness=0.10, stalk_share=0.24, tip_width=0.58,
        rib_width=1.6, stagger=0.36, blade_density=0.56, asymmetry=0.16,
    ),
    "ruffled": RosetteTraits(
        profile="ruffled", inner_wrap=0.26, arch_drop=0.36, leaf_width=0.80,
        cup=0.14, roll=0.36, waviness=1.0, stalk_share=0.22, tip_width=0.42,
        rib_width=1.1, stagger=0.48, blade_density=0.82, asymmetry=0.24,
    ),
    "neutral": RosetteTraits(),
}

#: The named vegetable species mapped first; every other rosette takes ``neutral``.
_ROSETTE_SPECIES_PROFILES: Final[dict[str, str]] = {
    "cabbage": "closed_heart",
    "lettuce": "open_whorl",
    "chard": "upright_ribbed",
    "kale": "ruffled",
}


def _rosette_traits_for(stem: str, recipe: Mapping[str, object]) -> RosetteTraits:
    """Resolve a rosette's 3D habit: explicit recipe cues over the species profile.

    Precedence (highest first): a key the recipe supplies explicitly (``heart``,
    ``rib_color``, ``rib_width``, ``n_out``; ``leaf_scale`` rides on ``LeafTraits``),
    then the named species profile, then the neutral fallback. ``heart=False`` caps
    ``inner_wrap`` at 0.28 so a recipe that draws no closed heart never gets a closed
    3D heart. Unknown keys and non-numeric values are ignored safely.
    """
    base = _ROSETTE_PROFILES[_ROSETTE_SPECIES_PROFILES.get(stem, "neutral")]
    stagger = base.stagger
    cup = base.cup
    inner_wrap = base.inner_wrap
    rib_color_value = base.rib_color
    rib_width_value = base.rib_width
    outer_count_value = base.outer_count
    if base.profile == "neutral":
        # Give each neutral rosette species its own deterministic whorl character so
        # recipes sharing palette/leaf cues never emit byte-identical foliage (#1238).
        seed_word = sum((i + 1) * ord(ch) for i, ch in enumerate(stem))
        stagger_salt = ((seed_word * 37) % 101) / 100.0 * 2.0 - 1.0
        cup_salt = ((seed_word * 61) % 97) / 96.0 * 2.0 - 1.0
        stagger = round(min(max(base.stagger + 0.12 * stagger_salt, 0.28), 0.62), 4)
        cup = round(min(max(base.cup + 0.10 * cup_salt, 0.04), 0.30), 4)
    if "heart" in recipe and not bool(recipe["heart"]):
        inner_wrap = min(base.inner_wrap, 0.28)
    rib_color = recipe.get("rib_color")
    if isinstance(rib_color, str) and len(rib_color) == 7 and rib_color.startswith("#"):
        rib_color_value = rib_color.lower()
    rib_width = recipe.get("rib_width")
    if (
        isinstance(rib_width, (int, float))
        and not isinstance(rib_width, bool)
        and rib_width > 0.0
    ):
        rib_width_value = float(rib_width)
    n_out = recipe.get("n_out")
    if (
        isinstance(n_out, (int, float))
        and not isinstance(n_out, bool)
        and n_out >= 4.0
    ):
        outer_count_value = int(round(float(n_out)))
    return replace(
        base,
        inner_wrap=inner_wrap,
        cup=cup,
        rib_color=rib_color_value,
        rib_width=rib_width_value,
        outer_count=outer_count_value,
        stagger=stagger,
    )


#: Where a plant's flowers stand (``FlowerTraits.habit``, #940).
FLOWER_HABITS: Final[frozenset[str]] = frozenset({"crown", "scape", "head"})


@dataclass(frozen=True, slots=True)
class FlowerTraits:
    """How a plant's flowers stand in 3D (#940). The 2D recipe draws them from above only.

    ``habit``: ``"crown"`` - on the crown's outer surface; ``"scape"`` - one flower on each
    leafless stalk above the leaves (a bulb); ``"head"`` - one on each stem tip (the
    ``flower`` archetype). ``cover``: the share of the crown's outer surface in flower at
    full bloom (crown), or of the clump's ground seen from above (scape) - it sets how
    many flowers there are (``plant_forge.accents.blossom_count``). ``radius_cm``: one
    flower's real radius - for a blossom tree, one spur's cluster of flowers. ``cup``:
    how far the petals rise (0 a flat star, ~1 a goblet); ``face_up`` turns the flower
    from straight out of the crown (0) to the sky (1). ``disc_radius`` / ``disc_depth``:
    its centre (stamens, a daisy's eye, a daffodil's trumpet) as shares of ``radius_cm``
    across and along its facing; 0: no visible centre. ``tip_light``: how far a petal's
    tip turns toward the 2D light colour (the sprite's 0.45). ``shade``: a scalar on the
    petal's linear colour, hue kept (as ``WHITE_BARK_SHADE`` keeps white from clipping): a
    bright purple goblet facing the sun went magenta under the filmic curve - a crocus read
    pale lilac, its hue rising from 268 to 280 degrees with its brightness (review 2).
    ``wedge``: one triangle a petal at every LOD - a mass of small flowers (a fruit tree's
    spurs, a forsythia) buys twice the flowers within its triangle budget. ``tepal``: its
    petals are spoon-shaped tepals curled in, widest past their middle, overlapping into a
    goblet (a magnolia's, #974) - not fans, which read as paper from 3 m.
    """

    habit: str = "crown"
    radius_cm: float = 3.0
    petals: int = 5
    double: bool = False
    cup: float = 0.28
    face_up: float = 0.45
    disc_radius: float = 0.26
    disc_depth: float = 0.16
    cover: float = 0.10
    tip_light: float = 0.45
    shade: float = 1.0
    wedge: bool = False
    tepal: bool = False


@dataclass(frozen=True, slots=True)
class Traits3D:
    """Complete 3D morphological and phenological traits for one sprite recipe."""

    sprite: SpriteRef
    archetype: str
    palette: str
    crown: CrownTraits
    branching: BranchingTraits
    leaf: LeafTraits
    deciduous: bool
    bloom_months: tuple[int, ...]
    blossom_spec: str | None
    fruit_months: tuple[int, ...]
    harvest_weeks: tuple[int, int] | None
    autumn_palette: str
    #: The plant flowers by its own ``bloom_months``, frost season or not: it stays in
    #: the ground over winter (``FROST_HARDY_BLOOM_STEMS``, read from the species
    #: records). False: its flowers wait
    #: for the plan's frost-free season (``core/phenology.py``), as a tender plant is
    #: planted out after the last frost.
    frost_hardy_bloom: bool = False
    #: How its flowers stand in 3D, or None: no ``flowers`` recipe and no fruit-tree
    #: blossom (``FlowerTraits``; clusters, puffs and umbels have their own builders).
    flower: FlowerTraits | None = None
    #: The share of its leaves a deciduous plant carries while it flowers (#940): below
    #: 1.0 it flowers before or with its leaves (``_PRECOCIOUS_BLOOM_LEAF_DENSITY``), and
    #: ``core/phenology.py`` holds its leaves at this share until the last quarter of the
    #: bloom window, when they unfold. 1.0: flowering does not change its leaves.
    bloom_leaf_density: float = 1.0
    #: Its flowers stand on its wood, not on its leaves (#940, #974): it flowers before them
    #: (``_PRECOCIOUS_BLOOM_LEAF_DENSITY``) - in bloom its leaves are a twentieth to a tenth
    #: out, and its flowers are its crown.
    flowers_on_wood: bool = False
    #: Northern-Hemisphere months in which the plant has leaves, for a plant whose
    #: foliage follows a season of its own rather than ``deciduous`` (#963): a spring
    #: bulb is up from late winter to early summer and gone after. Empty: the
    #: deciduous/evergreen rule decides.
    leaf_months: tuple[int, ...] = ()
    #: The 3D leaf-whorl habit of an ``a="rosette"`` recipe (#1238); ``None`` for every
    #: other archetype (the head builder keeps its own curd/wrapper form).
    rosette: RosetteTraits | None = None

    @property
    def evergreen(self) -> bool:
        """True when the plant retains its foliage through winter. A spring bulb that
        dies back in summer (#963) is dormant, not evergreen."""
        return not self.deciduous and not self.leaf_months


def fruit_months_from_harvest_window(
    harvest_start: int | float | None,
    harvest_end: int | float | None,
    last_frost: datetime.date = REFERENCE_LAST_FROST,
) -> tuple[int, ...]:
    """Derive sorted calendar months ``(1..12)`` from frost-relative harvest weeks.

    ``harvest_start`` and ``harvest_end`` are week offsets relative to ``last_frost``
    (matching ``plant_species.json`` and ``task_generator.calendar_windows``). Multi-year
    establishment offsets (``harvest_start >= 52``, e.g. asparagus or rhubarb) are folded
    into the annual cycle while preserving window duration.
    """
    if harvest_start is None or harvest_end is None:
        return ()
    start_w = float(harvest_start)
    end_w = float(harvest_end)
    if end_w < start_w:
        start_w, end_w = end_w, start_w
    duration_w = min(end_w - start_w, 52.0)
    if start_w >= 52.0:
        start_w = start_w % 52.0
        end_w = start_w + duration_w
    start_date = last_frost + datetime.timedelta(weeks=start_w)
    end_date = last_frost + datetime.timedelta(weeks=end_w)
    months: set[int] = {start_date.month, end_date.month}
    cursor = start_date
    while cursor <= end_date:
        months.add(cursor.month)
        cursor += datetime.timedelta(days=5)
    return tuple(sorted(months))


#: Harvest windows ``(harvest_start, harvest_end)`` in weeks relative to last spring frost
#: from ``resources/data/plant_species.json`` for species recipes with harvestable parts.
HARVEST_WINDOWS_WEEKS: Final[dict[str, tuple[int, int]]] = {
    # fruiting vegetables & cucurbits
    "tomato": (10, 20),
    "pepper": (12, 20),
    "eggplant": (14, 20),
    "zucchini": (6, 10),
    "cucumber": (8, 12),
    "pumpkin": (14, 20),
    "squash": (14, 20),
    "bean": (7, 16),
    "pea": (8, 14),
    "corn": (10, 14),
    "okra": (10, 16),
    # roots, tubers & alliums
    "carrot": (10, 16),
    "radish": (3, 5),
    "beet": (8, 12),
    "turnip": (6, 10),
    "potato": (10, 18),
    "onion": (18, 24),
    "garlic": (12, 16),
    "leek": (22, 36),
    # brassicas, heads & leafy greens
    "celery": (16, 22),
    "broccoli": (10, 16),
    "cauliflower": (12, 18),
    "cabbage": (12, 20),
    "kale": (8, 20),
    "spinach": (5, 8),
    "lettuce": (6, 10),
    "arugula": (4, 8),
    "chard": (8, 20),
    "artichoke": (18, 26),
    "asparagus": (2, 8),
    "rhubarb": (4, 12),
    "sunflower": (14, 18),
}

#: Curated Northern-Hemisphere fruiting months for perennial trees and shrubs that carry
#: ``fruit`` in their recipe (perennials in ``plant_species.json`` do not define frost-week
#: sowing/harvest offsets).
_PERENNIAL_FRUIT_MONTHS: Final[dict[str, tuple[int, ...]]] = {
    "apple_tree": (8, 9, 10),
    "pear_tree": (8, 9, 10),
    "plum_tree": (7, 8, 9),
    "peach_tree": (7, 8),
    "cherry_tree": (6, 7),
    "fig_tree": (8, 9, 10),
    "olive_tree": (9, 10, 11),
    "lemon_tree": (1, 2, 3, 10, 11, 12),
    "orange_tree": (1, 2, 11, 12),
    "walnut_tree": (9, 10),
    "holly": (1, 2, 10, 11, 12),
    "barberry": (9, 10, 11),
    "blueberry": (6, 7, 8),
    "raspberry": (6, 7, 8, 9),
    "blackberry": (7, 8, 9),
    "gooseberry": (6, 7, 8),
    "currant": (6, 7, 8),
    "grape_vine": (9, 10),
    "fruit_tree": (8, 9, 10),
}

#: Spring bulbs that die back (#963): their leaves follow a window of their own, not
#: the deciduous rule (they would be bare in December-February and leafed all summer).
#: Crocus and daffodil are up from late winter; a tulip follows in March; all are gone
#: by July. Illustrative like the bloom months, and read on the same seasonal month.
_BULB_LEAF_MONTHS: Final[dict[str, tuple[int, ...]]] = {
    "crocus": (2, 3, 4, 5, 6),
    "daffodil": (2, 3, 4, 5, 6),
    "tulip": (3, 4, 5, 6),
}

#: Curated Northern-Hemisphere illustrative bloom months ``(1..12)`` per recipe stem.
_BLOOM_MONTHS: Final[dict[str, tuple[int, ...]]] = {
    # spring-blossoming fruit & ornamental trees
    "apple_tree": (4, 5),
    "pear_tree": (4, 5),
    "plum_tree": (3, 4),
    "peach_tree": (3, 4),
    "cherry_tree": (4, 5),
    "olive_tree": (5, 6),
    "lemon_tree": (4, 5, 6),
    "orange_tree": (4, 5),
    "magnolia": (3, 4, 5),
    "fruit_tree": (4, 5),
    # flowering & berry shrubs
    "forsythia": (3, 4),
    "camellia": (2, 3, 4),
    # Rhododendron ponticum, the bundled species (the sprite is shared with azalea):
    # May-June, not April (#964: the spring example showed it in bloom on 18 April).
    "rhododendron": (5, 6),
    "lilac": (5, 6),
    "viburnum": (5, 6),
    "spirea": (5, 6, 7),
    "elderberry": (5, 6),
    "privet": (6, 7),
    "barberry": (4, 5),
    "blueberry": (4, 5),
    "raspberry": (5, 6),
    "blackberry": (5, 6),
    "gooseberry": (4, 5),
    "currant": (4, 5),
    "rose": (5, 6, 7, 8, 9),
    "hydrangea": (6, 7, 8, 9),
    "hibiscus": (7, 8, 9),
    # climbers
    "wisteria": (4, 5, 6),
    "clematis": (5, 6, 7, 8),
    "jasmine": (6, 7, 8, 9),
    "climbing_plant": (5, 6, 7, 8),
    # vegetables with blossoms
    "tomato": (5, 6, 7),
    "pepper": (6, 7),
    "eggplant": (6, 7),
    "zucchini": (6, 7, 8),
    "cucumber": (6, 7, 8),
    "pumpkin": (6, 7),
    "squash": (6, 7),
    "bean": (6, 7),
    "pea": (5, 6),
    "potato": (6, 7),
    "okra": (7, 8),
    "corn": (7, 8),
    # herbs with flowers/umbels/clusters
    "rosemary": (4, 5, 6),
    "thyme": (5, 6, 7),
    "sage": (5, 6, 7),
    "cilantro": (6, 7),
    "dill": (6, 7, 8),
    "chives": (5, 6, 7),
    "oregano": (6, 7, 8),
    "chamomile": (5, 6, 7, 8),
    "fennel": (7, 8),
    "marjoram": (6, 7, 8),
    "borage": (5, 6, 7, 8),
    "herb": (5, 6, 7),
    # ornamentals & bulbs
    "crocus": (2, 3, 4),
    "daffodil": (3, 4),
    "tulip": (4, 5),
    "pansy": (3, 4, 5, 6, 9, 10),
    "peony": (5, 6),
    "iris": (5, 6),
    "lily": (6, 7, 8),
    "lavender": (6, 7, 8),
    "geranium": (5, 6, 7, 8, 9),
    "petunia": (5, 6, 7, 8, 9),
    "marigold": (6, 7, 8, 9, 10),
    "zinnia": (6, 7, 8, 9),
    "cosmos": (6, 7, 8, 9, 10),
    "sunflower": (7, 8, 9),
    "dahlia": (7, 8, 9, 10),
    "aster": (8, 9, 10),
    "chrysanthemum": (9, 10, 11),
    "flowering_perennial": (5, 6, 7, 8),
    "ground_cover": (4, 5, 6, 7),
    # the floating water lily (#947): summer bloom on the pond
    "water_lily": (6, 7, 8),
}

#: Blossoming species whose recipe carries ``fruit`` rather than ``flowers`` still have a
#: spring blossom colour in ``recipes.FLOWERS``.
_FRUIT_BLOSSOM_SPEC: Final[dict[str, str]] = {
    "apple_tree": "pink",
    "pear_tree": "white",
    "plum_tree": "white",
    "peach_tree": "pink",
    "cherry_tree": "pink",
    "olive_tree": "cream",
    "lemon_tree": "white",
    "orange_tree": "white",
    "barberry": "yellow",
    "blueberry": "white",
    "raspberry": "white",
    "blackberry": "white",
    "gooseberry": "cream",
    "currant": "cream",
    "fruit_tree": "pink",
}

#: Species whose bloom tolerates frost (#940), read from the bundled records (#968).
#:
#: It was a hand-kept list of stems BESIDE ``frost_tolerance`` in
#: ``plant_species.json``, and a drift guard in one direction was all that held the
#: two together. It is not derivable from ``frost_tolerance``: a beet is hardy and
#: has no bloom to keep through a frost, while a camellia is only half-hardy and
#: flowers in winter. So the datum moved into the record that already describes the
#: plant (``"frost_hardy_bloom": true``), and the record is now the one source.
#:
#: A record that draws a species sprite and omits the key is not bloom-hardy; a
#: sprite with no record is not either, and says so in ``tests/unit/test_phenology.py``.
def _bloom_hardy_stems() -> frozenset[str]:
    """The species sprites whose bundled record keeps its bloom through frost.

    The record is found the way the gallery finds it (``resolve_sprite`` on its
    common name, then its scientific name), so a name an alias carries cannot
    drift from the sprite. A record whose name resolves to a CATEGORY sprite (an
    ``EXACT_CATEGORY_ALIASES`` entry such as Miscanthus) contributes nothing: the
    flag is a species-sprite datum and a category has no record. A file that cannot
    be read leaves the set empty — the same stance
    ``services/bundled_species_db`` takes, which then has no species data at all.
    Never Qt, never a second table.
    """
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "resources" / "data" / "plant_species.json"
    try:
        records = json.loads(path.read_text(encoding="utf-8")).get("plants", [])
    except (OSError, ValueError):
        return frozenset()
    hardy: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or not record.get("frost_hardy_bloom"):
            continue
        for field in ("common_name", "scientific_name"):
            name = str(record.get(field) or "")
            if not name:
                continue
            sprite = resolve_sprite("PERENNIAL", name)
            if sprite is not None and sprite.group == GROUP_SPECIES:
                hardy.add(sprite.name)
                break
    return frozenset(hardy)


FROST_HARDY_BLOOM_STEMS: Final[frozenset[str]] = _bloom_hardy_stems()


#: Deciduous plants that flower before or with their leaves, and the share of their
#: leaves out while they flower (#940): magnolia and forsythia flower on bare wood,
#: peach, plum and cherry as their buds break. The share is of leaf AREA: the leaves
#: that have broken by then are a few centimetres long, the model's are full-grown.
#: Their flowers stand on their wood (``Traits3D.flowers_on_wood``).
#:
#: The owner's decision of 2026-11-19 (#974, ``ogp-lush-cinematic`` §8): a tree in bloom
#: reads as a CLOUD of flowers, a little exaggerated on purpose ("botanisch etwas
#: überzeichnet"), not a green crown with pink along its branches - cherry 0.18 -> 0.10,
#: plum 0.12 -> 0.08, peach 0.10 -> 0.07; magnolia and forsythia, on nearly bare wood
#: already, 0.08 -> 0.06 and 0.06 -> 0.05 so the group reads alike.
_PRECOCIOUS_BLOOM_LEAF_DENSITY: Final[dict[str, float]] = {
    "magnolia": 0.06,
    "forsythia": 0.05,
    "peach_tree": 0.07,
    "plum_tree": 0.08,
    "cherry_tree": 0.10,
}
#: Plants that flower AMONG leaves still unfolding, and the share of their leaves out in
#: bloom (#974): their flowers stay on the crown's leaves, not on bare wood. Apple and
#: pear at 0.5, the owner's suggestion judged on an A/B at 3 m: their blossom shows more
#: (flower pixels of the spring garden's apple close-up 24.8 -> 28.7 %, the family
#: garden's pear 7.4 -> 10.2 %) and the crown stays a leafy crown, not a cherry's cloud.
_UNFOLDING_BLOOM_LEAF_DENSITY: Final[dict[str, float]] = {"apple_tree": 0.5, "pear_tree": 0.5}

#: One flower's real radius is half its recipe radius: the 2D recipes draw a flower
#: about as many sprite units across as it measures in centimetres (#940).
FLOWER_CM_PER_RECIPE_RADIUS: Final[float] = 0.5

#: The share of a crown's outer surface in flower at full bloom, per archetype (#940).
#: A blossom tree is a cloud of flowers; a shrub or a perennial shows one flower in ten.
_BLOOM_COVER: Final[dict[str, float]] = {
    "canopy": 0.30,
    "mound": 0.10,
    "feathery": 0.10,
    "climber": 0.10,
    "ground": 0.15,
    "rosette": 0.10,
}

#: The blossom of a fruit tree (or a berry shrub) whose recipe draws fruit, not flowers:
#: one spur's cluster of three to five flowers on a tree, single small flowers on a shrub.
_TREE_SPUR_BLOSSOM: Final[FlowerTraits] = FlowerTraits(
    radius_cm=3.5, petals=5, cup=0.35, face_up=0.45, disc_radius=0.0,
    cover=_BLOOM_COVER["canopy"], wedge=True,
)
_SHRUB_SPUR_BLOSSOM: Final[FlowerTraits] = FlowerTraits(
    radius_cm=1.5, petals=5, cup=0.30, face_up=0.45, disc_radius=0.0, cover=0.08, wedge=True,
)
#: A bulb's flowers cover this share of its clump's ground seen from above (#940): five
#: tulips on a clump of 10 cm radius, two crocuses on one of 5 cm.
SCAPE_COVER: Final[float] = 0.45

#: Per-species departures from the habit's flower (#940). Masses of small flowers cover
#: more of a crown (forsythia, spirea, asters), a few big ones less (peony, hibiscus);
#: bulbs hold goblets to the sky, while the daffodil's trumpet and the lily look out
#: sideways; a magnolia's flower is twice its recipe radius (15-25 cm across).
_FLOWER_OVERRIDES: Final[dict[str, dict[str, float | int | bool]]] = {
    "magnolia": {"radius_cm": 8.0, "petals": 6, "cup": 1.0, "face_up": 0.75, "disc_radius": 0.0,
                 "cover": 0.14, "tepal": True},
    "olive_tree": {"radius_cm": 1.5, "cover": 0.06},
    # the owner's flower cloud (#974): a blossom tree in bloom is more flower than crown
    "cherry_tree": {"cover": 0.45},
    "plum_tree": {"cover": 0.45},
    "peach_tree": {"cover": 0.45},
    "lemon_tree": {"cover": 0.10},
    "orange_tree": {"cover": 0.10},
    "forsythia": {"petals": 4, "cup": 0.2, "face_up": 0.2, "disc_radius": 0.0, "cover": 0.45,
                  "wedge": True},
    "spirea": {"disc_radius": 0.0, "cover": 0.30},
    "rose": {"cup": 0.55, "cover": 0.18},
    "peony": {"cup": 0.6, "cover": 0.06},
    "hibiscus": {"cover": 0.05},
    "dahlia": {"cover": 0.06},
    "aster": {"cup": 0.12, "cover": 0.25},
    "chrysanthemum": {"cover": 0.25},
    "pansy": {"cover": 0.25},
    "petunia": {"cover": 0.20},
    "thyme": {"cover": 0.20},
    "chamomile": {"cover": 0.20},
    "tulip": {"cup": 1.15, "disc_radius": 0.2},
    "crocus": {"cup": 1.0, "tip_light": 0.25, "shade": 0.5},
    "daffodil": {"cup": 0.12, "face_up": 0.15, "disc_radius": 0.34, "disc_depth": 0.55},
    "iris": {"cup": 0.7, "face_up": 0.6},
    "lily": {"cup": 0.45, "face_up": 0.25},
    # #1311: small crop blossoms, smaller than the ripe fruit and low-shaded so noon
    # sun does not blow the yellow/white petals out (3D review of the first pass:
    # without these the mound cover/radius produced 7.7 cm tomato pentagons).
    "tomato": {"radius_cm": 1.1, "cover": 0.012, "cup": 0.15, "shade": 0.78},
    "pepper": {"radius_cm": 1.0, "cover": 0.025, "cup": 0.15, "shade": 0.78},
    "sunflower": {"radius_cm": 11.0, "cup": 0.05, "disc_radius": 0.45, "disc_depth": 0.12},
    # The floating water lily (#947): a few upward-facing flowers on a low pad rosette.
    "water_lily": {"radius_cm": 5.0, "cover": 0.038, "cup": 0.35, "face_up": 0.9},
}


def _flower_traits_for(stem: str, recipe: Recipe, archetype: str,
                       blossom_spec: str | None) -> FlowerTraits | None:
    """The 3D flower of a recipe (#940): its ``flowers`` key read as real sizes, or a
    fruit tree's spur blossom; None for clusters, puffs and umbels (their own builders)."""
    flowers = recipe.get("flowers")
    if isinstance(flowers, dict):
        habit = "scape" if archetype == "grass" else "head" if archetype == "flower" else "crown"
        flower = FlowerTraits(
            habit=habit,
            radius_cm=FLOWER_CM_PER_RECIPE_RADIUS * float(flowers.get("radius", 5.0)),
            petals=int(flowers.get("petals", 5)),
            double=bool(flowers.get("double", False)),
            cup=0.8 if habit == "scape" else 0.28,
            face_up={"scape": 1.0, "head": 0.35}.get(habit, 0.45),
            cover=SCAPE_COVER if habit == "scape" else _BLOOM_COVER.get(archetype, 0.10),
        )
    elif stem in _FRUIT_BLOSSOM_SPEC and blossom_spec is not None:
        flower = _TREE_SPUR_BLOSSOM if archetype == "canopy" else _SHRUB_SPUR_BLOSSOM
    else:
        return None
    override = _FLOWER_OVERRIDES.get(stem)
    return replace(flower, **override) if override else flower  # type: ignore[arg-type]


#: Evergreen recipes (never shed leaves in winter).
_EVERGREEN_STEMS: Final[frozenset[str]] = frozenset({
    # conifers, palms & bamboo
    "pine",
    "spruce",
    "juniper",
    "conifer",
    "palm",
    "bamboo",
    # evergreen trees
    "olive_tree",
    "lemon_tree",
    "orange_tree",
    # evergreen shrubs, hedges & woody Mediterranean herbs
    "boxwood",
    "holly",
    "camellia",
    "rhododendron",
    "bay_laurel",
    "rosemary",
    "lavender",
    "thyme",
    "sage",
    "compact_shrub",
    "hedge_section",
    "ground_cover",
})

#: Woody deciduous stems (shed leaves in winter; turn autumn colours in fall).
_DECIDUOUS_WOODY_STEMS: Final[frozenset[str]] = frozenset({
    # deciduous trees
    "apple_tree",
    "pear_tree",
    "plum_tree",
    "peach_tree",
    "cherry_tree",
    "fig_tree",
    "walnut_tree",
    "oak",
    "maple",
    "birch",
    "willow",
    "magnolia",
    "japanese_maple",
    "round_deciduous",
    "columnar_tree",
    "weeping_tree",
    "fruit_tree",
    # deciduous shrubs & woody climbers
    "privet",
    "forsythia",
    "lilac",
    "viburnum",
    "barberry",
    "spirea",
    "elderberry",
    "blueberry",
    "raspberry",
    "blackberry",
    "gooseberry",
    "currant",
    "rose",
    "hydrangea",
    "hibiscus",
    "spreading_shrub",
    "jasmine",
    "clematis",
    "wisteria",
    "grape_vine",
    "climbing_plant",
})

#: Per-species crown & branching overrides for canopy and conifer trees.
#: Preserves the dendrological habits measured in the L0 spike and L1.7.
_TREE_OVERRIDES: Final[dict[str, tuple[CrownTraits, BranchingTraits, str, str]]] = {
    # stem: (CrownTraits, BranchingTraits, leaf_shape, autumn_palette)
    "apple_tree": (
        CrownTraits("spreading", trunk_share=0.20, taper=0.15, droop=0.45, aspect_xy=1.05),
        BranchingTraits(520, 2.5, 0.020, 0.08, 0.12, BARK_WALNUT, 1.0),
        "ovate",
        "autumn",
    ),
    "pear_tree": (
        CrownTraits("pyramidal", trunk_share=0.24, taper=0.70, droop=0.10, aspect_xy=0.88),
        BranchingTraits(520, 2.5, 0.018, 0.24, 0.06, BARK_WALNUT_DARK, 1.0),
        "ovate",
        "redleaf",
    ),
    "plum_tree": (
        CrownTraits("round", trunk_share=0.28, taper=0.05, droop=0.25, aspect_xy=1.0),
        BranchingTraits(500, 2.5, 0.018, 0.12, 0.09, BARK_WALNUT_DARK, 1.0),
        "ovate",
        "yellow",
    ),
    "peach_tree": (
        CrownTraits("spreading", trunk_share=0.22, taper=-0.10, droop=0.30, aspect_xy=1.04),
        BranchingTraits(480, 2.5, 0.017, 0.10, 0.10, BARK_TEAK, 1.0),
        "diamond",
        "autumn",
    ),
    "cherry_tree": (
        CrownTraits("oval", trunk_share=0.30, taper=0.10, droop=0.15, aspect_xy=1.0),
        BranchingTraits(520, 2.5, 0.019, 0.14, 0.08, BARK_TEAK, 1.0),
        "ovate",
        "autumn",
    ),
    "fig_tree": (
        CrownTraits("spreading", trunk_share=0.18, taper=-0.20, droop=0.20, aspect_xy=1.08),
        BranchingTraits(460, 2.4, 0.022, 0.06, 0.13, BARK_GREY, 1.0),
        "lobed",
        "yellow",
    ),
    "olive_tree": (
        CrownTraits("spreading", trunk_share=0.26, taper=-0.12, droop=0.22, aspect_xy=1.05),
        BranchingTraits(500, 2.4, 0.024, 0.05, 0.15, BARK_SHINGLE, 1.0),
        "diamond",
        "silver",
    ),
    "lemon_tree": (
        CrownTraits("round", trunk_share=0.22, taper=0.05, droop=0.18, aspect_xy=1.0),
        BranchingTraits(480, 2.5, 0.017, 0.12, 0.08, BARK_GREY, 1.0),
        "ovate",
        "dark",
    ),
    "orange_tree": (
        CrownTraits("round", trunk_share=0.24, taper=0.0, droop=0.15, aspect_xy=1.0),
        BranchingTraits(500, 2.5, 0.018, 0.12, 0.07, BARK_GREY, 1.0),
        "ovate",
        "dark",
    ),
    "walnut_tree": (
        CrownTraits("spreading", trunk_share=0.40, taper=-0.20, droop=0.15, aspect_xy=1.06),
        BranchingTraits(540, 2.5, 0.022, 0.10, 0.10, BARK_SHINGLE, 1.0),
        "pinnate",
        "yellow",
    ),
    "oak": (
        CrownTraits("spreading", trunk_share=0.32, taper=-0.10, droop=0.12, aspect_xy=1.08),
        BranchingTraits(560, 2.5, 0.024, 0.08, 0.14, BARK_WALNUT_DARK, 1.0),
        "lobed",
        "autumn",
    ),
    "maple": (
        CrownTraits("oval", trunk_share=0.30, taper=-0.15, droop=0.15, aspect_xy=1.02),
        BranchingTraits(540, 2.5, 0.020, 0.14, 0.08, BARK_GREY, 1.0),
        "lobed",
        # #942: a Norway maple's summer crown is green, so its autumn shift is the
        # yellow-orange every green deciduous tree uses. Red belongs to #940's
        # Japanese maple, which is its own species.
        "autumn",
    ),
    "birch": (
        CrownTraits("oval", trunk_share=0.20, taper=0.25, droop=0.65, aspect_xy=0.88),
        BranchingTraits(500, 2.5, 0.014, 0.20, 0.06, BARK_BIRCH, WHITE_BARK_SHADE),
        "diamond",
        "yellow",
    ),
    "willow": (
        CrownTraits("weeping", trunk_share=0.22, taper=0.18, droop=0.82, aspect_xy=1.06),
        BranchingTraits(540, 2.5, 0.021, -0.08, 0.11, BARK_OAK, 1.0),
        "strap",
        "yellow",
    ),
    "magnolia": (
        CrownTraits("vase", trunk_share=0.12, taper=-0.45, droop=0.05, aspect_xy=1.04),
        BranchingTraits(480, 2.5, 0.018, 0.16, 0.09, BARK_SHINGLE, 1.0),
        "ovate",
        "autumn",
    ),
    # #940: low-branched and layered, as wide as tall; twisting limbs, fine lobed
    # leaves. Its summer palette is already red (the red-leaved garden forms), so its
    # autumn palette is the same one: the season tint warms it, never muddies it.
    "japanese_maple": (
        CrownTraits("spreading", trunk_share=0.14, taper=-0.20, droop=0.30, aspect_xy=1.06),
        BranchingTraits(500, 2.4, 0.016, 0.06, 0.13, BARK_GREY, 1.0),
        "lobed",
        "redleaf",
    ),
    "round_deciduous": (
        CrownTraits("round", trunk_share=0.30, taper=0.0, droop=0.15, aspect_xy=1.0),
        BranchingTraits(520, 2.5, 0.018, 0.12, 0.08, BARK_WALNUT, 1.0),
        "ovate",
        "autumn",
    ),
    "columnar_tree": (
        CrownTraits("columnar", trunk_share=0.16, taper=0.35, droop=0.08, aspect_xy=0.72),
        BranchingTraits(500, 2.5, 0.016, 0.32, 0.05, BARK_GREY, 1.0),
        "ovate",
        "yellow",
    ),
    "weeping_tree": (
        CrownTraits("weeping", trunk_share=0.22, taper=0.18, droop=0.80, aspect_xy=1.05),
        BranchingTraits(520, 2.5, 0.020, -0.06, 0.10, BARK_OAK, 1.0),
        "strap",
        "yellow",
    ),
    "fruit_tree": (
        CrownTraits("spreading", trunk_share=0.22, taper=0.12, droop=0.38, aspect_xy=1.04),
        BranchingTraits(520, 2.5, 0.019, 0.10, 0.10, BARK_WALNUT, 1.0),
        "ovate",
        "autumn",
    ),
}


#: Grass recipes that are a clump of woody culms, not a tuft of basal blades (#940).
#: Their crown is a ``vase`` — what ``plant_forge.herbaceous.build_forged_grass``
#: builds as culms with leaf sprays: the lowest fifth of each culm bare, arching over
#: at the top under its leaves.
_CULM_CLUMP_STEMS: Final[frozenset[str]] = frozenset({"bamboo"})
_CULM_CLUMP_CROWN: Final[CrownTraits] = CrownTraits(
    "vase", trunk_share=0.20, taper=-0.30, droop=0.45, aspect_xy=1.0,
)


def _blossom_spec_for(stem: str, recipe: Recipe) -> str | None:
    flowers = recipe.get("flowers")
    if isinstance(flowers, dict) and isinstance(flowers.get("spec"), str):
        return str(flowers["spec"])
    if "clusters" in recipe or "puffs" in recipe:
        if stem in ("lilac", "wisteria", "lavender", "chives"):
            return "lilac"
        if stem == "hydrangea":
            return "blue"
        if stem == "rhododendron":
            return "pink"
        if stem == "geranium":
            return "red"
        return "white"
    if "umbels" in recipe:
        return "yellow" if stem in ("dill", "fennel", "corn") else "cream"
    return _FRUIT_BLOSSOM_SPEC.get(stem)


def _build_traits(group: str, stem: str, recipe: Recipe) -> Traits3D:
    ref = SpriteRef(group, stem)
    archetype = str(recipe["a"])
    pal = palette_key(recipe)
    leaf_scale = float(recipe.get("leaf_scale", 1.0))
    frilly = bool(recipe.get("frilly", False))
    narrow = bool(recipe.get("narrow", False))
    deciduous = stem in _DECIDUOUS_WOODY_STEMS and stem not in _EVERGREEN_STEMS

    harvest_weeks = HARVEST_WINDOWS_WEEKS.get(stem)
    if harvest_weeks is not None and any(k in recipe for k in ("fruit", "fruit2", "pods", "bulb", "head")):
        fruit_months = fruit_months_from_harvest_window(harvest_weeks[0], harvest_weeks[1])
    elif stem in _PERENNIAL_FRUIT_MONTHS:
        fruit_months = _PERENNIAL_FRUIT_MONTHS[stem]
    else:
        fruit_months = ()

    bloom_months = _BLOOM_MONTHS.get(stem, ())
    blossom_spec = _blossom_spec_for(stem, recipe)

    if stem in _TREE_OVERRIDES:
        crown, branching, leaf_shape, autumn_pal = _TREE_OVERRIDES[stem]
        width_ratio = 0.28 if leaf_shape == "strap" else (0.72 if leaf_shape == "lobed" else 0.60)
        leaf = LeafTraits(
            shape=leaf_shape,
            length_cm=round(13.0 * leaf_scale, 2),
            width_ratio=width_ratio,
            leaf_scale=leaf_scale,
            frilly=frilly,
            narrow=narrow,
        )
        return Traits3D(
            sprite=ref,
            archetype=archetype,
            palette=pal,
            crown=crown,
            branching=branching,
            leaf=leaf,
            deciduous=deciduous,
            bloom_months=bloom_months,
            blossom_spec=blossom_spec,
            fruit_months=fruit_months,
            harvest_weeks=harvest_weeks,
            autumn_palette=autumn_pal if deciduous else pal,
        )

    if archetype == "conifer":
        is_pine = stem == "pine"
        is_juniper = stem == "juniper"
        crown = CrownTraits(
            # #960: a Scots pine is an umbrella, not a spruce cone: a long bare trunk
            # (its crown starts above half its height) and a broad, flat-topped head.
            shape="umbrella" if is_pine else ("conical" if is_juniper else "tiered"),
            trunk_share=0.55 if is_pine else (0.08 if is_juniper else 0.12),
            taper=0.30 if is_pine else 0.82,
            droop=0.15 if is_pine else 0.48,
            aspect_xy=1.0,
        )
        branching = BranchingTraits(220, 2.4, 0.020, 0.25, 0.05, BARK_PINE, 1.0)
        # #960 review: pine needles are short and narrow, not the broad blades a
        # generic conifer leaf gets; the umbrella builder keeps this scale.
        leaf = LeafTraits("needle", round(6.0 * leaf_scale, 2), 0.18, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype == "palm":
        crown = CrownTraits("fan", trunk_share=0.62, taper=-0.35, droop=0.55, aspect_xy=1.0)
        branching = BranchingTraits(32, 2.2, 0.028, 0.35, 0.04, BARK_SHINGLE, 1.0)
        leaf = LeafTraits("frond", round(42.0 * leaf_scale, 2), 0.26, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype == "hedge":
        crown = CrownTraits("flat", trunk_share=0.0, taper=0.04, droop=0.10, aspect_xy=1.0)
        branching = BranchingTraits(140, 2.4, 0.012, 0.15, 0.06, BARK_WALNUT_DARK, 1.0)
        leaf = LeafTraits("ovate", 6.5, 0.62, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype == "climber":
        crown = CrownTraits("upright", trunk_share=0.04, taper=0.0, droop=0.25, aspect_xy=0.75)
        branching = BranchingTraits(180, 2.3, 0.010, 0.28, 0.12, BARK_OAK if deciduous else BARK_STEM, 1.0)
        leaf = LeafTraits(
            "cordate" if frilly else "ovate",
            round(8.5 * leaf_scale, 2),
            0.65,
            leaf_scale,
            frilly,
            narrow,
        )
        autumn_pal = "autumn" if deciduous else pal
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, deciduous,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, autumn_pal,
        )

    if recipe.get("barrel"):
        # #1196: ``barrel`` is the 2D cactus disc, and it is the tables' only statement
        # that this recipe is a cactus. The forge builds its own ribbed form from the
        # flag (a rosette of broad leaves read as a shrub at eye level, not a cactus).
        # The recipe's archetype letter stays "rosette" for the 2D sprite generator;
        # ``Traits3D.archetype`` is the 3D form and may name one of its own.
        crown = CrownTraits("mound", trunk_share=0.0, taper=0.0, droop=0.0, aspect_xy=1.0)
        branching = BranchingTraits(0, 2.2, 0.010, 0.20, 0.03, BARK_STEM, 1.0)
        leaf = LeafTraits(
            "ovate",
            round(8.0 * leaf_scale, 2),
            0.30,
            leaf_scale,
            frilly,
            narrow,
        )
        return Traits3D(
            ref, "cactus", pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype in ("rosette", "head"):
        crown = CrownTraits("mound", trunk_share=0.0, taper=0.10, droop=-0.10, aspect_xy=1.0)
        branching = BranchingTraits(0, 2.2, 0.010, 0.20, 0.03, BARK_STEM, 1.0)
        leaf = LeafTraits(
            "cupped" if recipe.get("heart", True) else "lobed" if frilly else "ovate",
            round(10.0 * leaf_scale, 2),
            0.74,
            leaf_scale,
            frilly,
            narrow,
        )
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
            rosette=_rosette_traits_for(stem, recipe) if archetype == "rosette" else None,
        )

    if archetype in ("grass", "allium"):
        crown = (_CULM_CLUMP_CROWN if stem in _CULM_CLUMP_STEMS
                 else CrownTraits("upright", trunk_share=0.0, taper=-0.20, droop=0.35, aspect_xy=1.0))
        branching = BranchingTraits(0, 2.2, 0.010, 0.35, 0.03, BARK_STEM, 1.0)
        leaf = LeafTraits("strap", round(18.0 * leaf_scale, 2), 0.18, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
            leaf_months=_BULB_LEAF_MONTHS.get(stem, ()),
        )

    if archetype == "feathery":
        crown = CrownTraits("mound", trunk_share=0.04, taper=-0.10, droop=0.28, aspect_xy=1.0)
        branching = BranchingTraits(64, 2.2, 0.010, 0.22, 0.06, BARK_STEM, 1.0)
        leaf = LeafTraits("pinnate", round(11.0 * leaf_scale, 2), 0.38, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype == "flower":
        crown = CrownTraits("upright", trunk_share=0.12, taper=0.15, droop=0.18, aspect_xy=1.0)
        branching = BranchingTraits(24, 2.3, 0.016, 0.38, 0.04, BARK_STEM, 1.0)
        leaf = LeafTraits("cordate", round(14.0 * leaf_scale, 2), 0.72, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    if archetype == "ground":
        crown = CrownTraits("flat", trunk_share=0.0, taper=0.25, droop=0.08, aspect_xy=1.08)
        branching = BranchingTraits(48, 2.2, 0.008, 0.04, 0.10, BARK_STEM, 1.0)
        leaf = LeafTraits("ovate", round(4.5 * leaf_scale, 2), 0.68, leaf_scale, frilly, narrow)
        return Traits3D(
            ref, archetype, pal, crown, branching, leaf, False,
            bloom_months, blossom_spec, fruit_months, harvest_weeks, pal,
        )

    # archetype == "mound" (shrubs, herbs, bushy vegetables & perennials)
    is_woody_shrub = deciduous or stem in ("boxwood", "holly", "camellia", "rhododendron", "bay_laurel", "compact_shrub")
    crown = CrownTraits(
        shape="mound" if not narrow else "upright",
        trunk_share=0.08 if is_woody_shrub else 0.04,
        taper=-0.08 if is_woody_shrub else 0.05,
        droop=0.18 if not narrow else 0.08,
        aspect_xy=1.0,
    )
    branching = BranchingTraits(
        attractors=180 if is_woody_shrub else 90,
        pipe_exponent=2.4,
        trunk_base_ratio=0.014 if is_woody_shrub else 0.010,
        apical_bias=0.14,
        gnarl=0.10,
        bark_color=BARK_WALNUT if is_woody_shrub else BARK_STEM,
        bark_shade=1.0,
    )
    leaf = LeafTraits(
        shape="strap" if narrow else ("lobed" if frilly else "ovate"),
        length_cm=round(7.5 * leaf_scale, 2),
        width_ratio=0.30 if narrow else (0.72 if frilly else 0.60),
        leaf_scale=leaf_scale,
        frilly=frilly,
        narrow=narrow,
    )
    autumn_pal = (
        "redleaf"
        if stem in ("blueberry", "viburnum", "barberry", "currant")
        else ("autumn" if deciduous else pal)
    )
    return Traits3D(
        ref, archetype, pal, crown, branching, leaf, deciduous,
        bloom_months, blossom_spec, fruit_months, harvest_weeks, autumn_pal,
    )


def _with_flowering(traits: Traits3D, stem: str, recipe: Recipe) -> Traits3D:
    """``traits`` with how it flowers in 3D (#940): its flower and its leaves in bloom."""
    precocious = traits.deciduous and stem in _PRECOCIOUS_BLOOM_LEAF_DENSITY
    in_bloom = (_PRECOCIOUS_BLOOM_LEAF_DENSITY.get(stem) or _UNFOLDING_BLOOM_LEAF_DENSITY.get(stem)
                or 1.0)
    return replace(
        traits,
        flower=_flower_traits_for(stem, recipe, traits.archetype, traits.blossom_spec),
        bloom_leaf_density=in_bloom if traits.deciduous else 1.0,
        flowers_on_wood=precocious,
    )


def _species_traits(stem: str, recipe: Recipe) -> Traits3D:
    traits = _with_flowering(_build_traits(GROUP_SPECIES, stem, recipe), stem, recipe)
    return replace(traits, frost_hardy_bloom=True) if stem in FROST_HARDY_BLOOM_STEMS else traits


#: 3D traits for every species recipe (115).
SPECIES_TRAITS: Final[dict[str, Traits3D]] = {
    stem: _species_traits(stem, recipe) for stem, recipe in SPECIES.items()
}

#: 3D traits for every category recipe (15).
CATEGORY_TRAITS: Final[dict[str, Traits3D]] = {
    stem: _with_flowering(_build_traits(GROUP_CATEGORIES, stem, recipe), stem, recipe)
    for stem, recipe in CATEGORIES.items()
}


def traits_for(sprite: SpriteRef) -> Traits3D:
    """Return the ``Traits3D`` for ``sprite``, or raise ``KeyError``."""
    if sprite.group == GROUP_SPECIES:
        return SPECIES_TRAITS[sprite.name]
    if sprite.group == GROUP_CATEGORIES:
        return CATEGORY_TRAITS[sprite.name]
    raise KeyError(sprite)


# --- Custom recipes (per species / per specimen) --------------------------------------

_LOG = logging.getLogger(__name__)

_HEX_COLOR_RE: Final[re.Pattern[str]] = re.compile(r"^#[0-9a-fA-F]{6}$")

#: Longest override JSON accepted (a hostile file must not park megabytes in a record).
MAX_OVERRIDE_JSON_CHARS: Final[int] = 4096

#: Top-level keys of a ``traits3d_override``.
OVERRIDE_TOP_KEYS: Final[frozenset[str]] = frozenset({
    "archetype", "palette", "autumn_palette", "deciduous", "blossom_spec",
    "bloom_months", "fruit_months", "crown", "branching", "leaf",
})
#: ``(lo, hi)`` per numeric field of each sub-recipe: THE bounds, also served to agents.
CROWN_BOUNDS: Final[dict[str, tuple[float, float]]] = {
    "trunk_share": (0.0, 0.85),
    "taper": (-1.0, 1.0),
    "droop": (-0.5, 1.0),
    "aspect_xy": (0.4, 2.5),
    "lobe_bias_az_deg": (0.0, 360.0),
    "lobe_bias_strength": (0.0, 0.55),
}
BRANCHING_BOUNDS: Final[dict[str, tuple[float, float]]] = {
    "attractors": (0, 1200),
    "pipe_exponent": (1.5, 3.5),
    "trunk_base_ratio": (0.005, 0.08),
    "apical_bias": (-0.5, 0.8),
    "gnarl": (0.0, 0.5),
    "bark_shade": (0.2, 1.0),
    "basal_stems": (1, 5),
    "fork_height_share": (0.0, 0.65),
    "fork_spread_deg": (5.0, 55.0),
}
LEAF_BOUNDS: Final[dict[str, tuple[float, float]]] = {
    "length_cm": (1.0, 120.0),
    "width_ratio": (0.05, 1.5),
    "leaf_scale": (0.2, 3.0),
}
_INT_FIELDS: Final[frozenset[str]] = frozenset({"attractors", "basal_stems"})
_BOOL_LEAF_FIELDS: Final[frozenset[str]] = frozenset({"frilly", "narrow"})


def _num(value: Any, name: str, lo: float, hi: float, *, integer: bool = False) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if integer and not isinstance(value, int) and not float(value).is_integer():
        raise ValueError(f"{name} must be a whole number")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite") from error
    if not math.isfinite(number) or not lo <= number <= hi:
        raise ValueError(f"{name} must be within [{lo}, {hi}], got {value!r}")
    return int(number) if integer else number


def _months(value: Any, name: str) -> tuple[int, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of months 1..12")
    return tuple(sorted({int(_num(m, f"{name}[]", 1, 12, integer=True)) for m in value}))


def _check_section(
    raw: Any,
    name: str,
    bounds: Mapping[str, tuple[float, float]],
    extra: frozenset[str],
) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{name} must be an object")
    allowed = set(bounds) | set(extra)
    clean: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in allowed:
            raise ValueError(f"unknown {name} field {key!r}")
        if value is None:
            continue  # null = "keep the base value"
        if key in bounds:
            lo, hi = bounds[key]
            clean[key] = _num(value, f"{name}.{key}", lo, hi, integer=key in _INT_FIELDS)
        elif key in _BOOL_LEAF_FIELDS:
            if not isinstance(value, bool):
                raise ValueError(f"{name}.{key} must be a bool")
            clean[key] = value
        elif key == "shape":
            shapes = CROWN_SHAPES if name == "crown" else LEAF_SHAPES
            if not isinstance(value, str) or value not in shapes:
                raise ValueError(f"{name}.shape must be one of {sorted(shapes)}")
            clean[key] = value
        elif key == "bark_color":
            if not isinstance(value, str) or not (
                value in BARK_COLORS or _HEX_COLOR_RE.fullmatch(value)
            ):
                raise ValueError("branching.bark_color must be a known bark colour or #rrggbb")
            clean[key] = value.lower()
    return clean


def validate_traits3d_override(raw: Any) -> dict[str, Any] | None:
    """Validate a per-species / per-specimen recipe override and return a clean copy.

    ``None`` (or ``{}``) means "no override". Anything else must be an object whose
    every field is known and in bounds: ``archetype`` one of ``ARCHETYPES``, palettes
    keys of ``PALETTES``, ``blossom_spec`` a key of ``FLOWERS``, months 1..12, every
    number finite (no booleans) and within the bounds above. Raises ``ValueError``
    otherwise: the write path (agent tool, command) fails closed; the reader
    (:func:`traits_with_override_json`) logs and ignores a bad stored override.
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("traits3d_override must be an object or null")
    unknown = set(raw) - OVERRIDE_TOP_KEYS
    if unknown:
        raise ValueError(f"unknown traits3d_override field(s): {sorted(unknown)}")
    clean: dict[str, Any] = {}
    for key in ("archetype", "palette", "autumn_palette", "blossom_spec"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            raise ValueError(f"{key} must be a string")  # never an unhashable TypeError
    if raw.get("archetype") is not None:
        if raw["archetype"] not in ARCHETYPES:
            raise ValueError(f"archetype must be one of {sorted(ARCHETYPES)}")
        clean["archetype"] = raw["archetype"]
    for key in ("palette", "autumn_palette"):
        if raw.get(key) is not None:
            if raw[key] not in PALETTES:
                raise ValueError(f"{key} must be one of {sorted(PALETTES)}")
            clean[key] = raw[key]
    if raw.get("deciduous") is not None:
        if not isinstance(raw["deciduous"], bool):
            raise ValueError("deciduous must be a bool")
        clean["deciduous"] = raw["deciduous"]
    if raw.get("blossom_spec") is not None:
        if raw["blossom_spec"] not in FLOWERS:
            raise ValueError(f"blossom_spec must be one of {sorted(FLOWERS)}")
        clean["blossom_spec"] = raw["blossom_spec"]
    for key in ("bloom_months", "fruit_months"):
        if raw.get(key) is not None:
            clean[key] = list(_months(raw[key], key))
    for key, bounds, extra in (
        ("crown", CROWN_BOUNDS, frozenset({"shape"})),
        ("branching", BRANCHING_BOUNDS, frozenset({"bark_color"})),
        ("leaf", LEAF_BOUNDS, frozenset({"shape", "frilly", "narrow"})),
    ):
        if raw.get(key) is not None:
            section = _check_section(raw[key], key, bounds, extra)
            if section:
                clean[key] = section
    if len(override_signature(clean)) > MAX_OVERRIDE_JSON_CHARS:
        raise ValueError("traits3d_override is too large")
    return clean or None


def merge_overrides(
    species: Mapping[str, Any] | None,
    instance: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Layer a specimen override over a species override (instance wins, key by key).

    The whole recipe resolves as: instance override -> species override -> bundled
    ``SPECIES`` match -> ``CATEGORIES`` fallback. Sub-recipes (``crown``,
    ``branching``, ``leaf``) merge field by field, so a vision model describing one
    tree need only state what differs from its species.
    """
    merged: dict[str, Any] = {}
    for layer in (species, instance):
        if not isinstance(layer, Mapping):
            continue
        for key, value in layer.items():
            if isinstance(value, Mapping):
                previous = merged.get(key)
                merged[key] = {**(previous if isinstance(previous, dict) else {}), **value}
            else:
                merged[key] = value
    return merged or None


def override_signature(override: Mapping[str, Any] | None) -> str:
    """Canonical JSON of an override: the cache / record-signature string ("" = none)."""
    if not override:
        return ""
    return json.dumps(override, sort_keys=True, separators=(",", ":"))


def layered_recipe_json(species_raw: object, instance_raw: object) -> str:
    """The canonical JSON of the recipe a plant item carries ("" = none): THE one reader.

    ``species_raw`` / ``instance_raw`` are the stored ``traits3d_override`` values of the
    item's ``plant_species`` and ``plant_instance`` metadata. Each layer is validated on
    its own - a bad one is logged and dropped, never the other - then the specimen is
    layered over the species. Used by the 3D snapshot so ``Record.params`` (and with it
    ``geometry_sig`` and the Plant Forge cache key) change exactly when a recipe does.
    """
    layers: list[Mapping[str, Any] | None] = []
    for raw in (species_raw, instance_raw):
        try:
            layers.append(validate_traits3d_override(raw))
        except (ValueError, TypeError):
            _LOG.warning("plant recipe: ignoring an invalid stored traits3d_override")
            layers.append(None)
    return override_signature(merge_overrides(layers[0], layers[1]))


def _apply_clean_override(base: Traits3D, clean: Mapping[str, Any]) -> Traits3D:
    """``base`` with an already-validated override applied (the one body, no re-check)."""
    fields: dict[str, Any] = {
        key: clean[key]
        for key in ("archetype", "palette", "autumn_palette", "deciduous", "blossom_spec")
        if key in clean
    }
    for key in ("bloom_months", "fruit_months"):
        if key in clean:
            fields[key] = tuple(clean[key])
    deciduous = bool(clean.get("deciduous", base.deciduous))
    if "palette" in clean and "autumn_palette" not in clean and not deciduous:
        fields["autumn_palette"] = clean["palette"]  # an evergreen keeps its one colour
    return replace(
        base,
        crown=replace(base.crown, **clean.get("crown", {})),
        branching=replace(base.branching, **clean.get("branching", {})),
        leaf=replace(base.leaf, **clean.get("leaf", {})),
        **fields,
    )


def apply_traits_override(base: Traits3D, override: Mapping[str, Any] | None) -> Traits3D:
    """Return ``base`` with a validated ``override`` applied (``ValueError`` if invalid)."""
    clean = validate_traits3d_override(override)
    return base if clean is None else _apply_clean_override(base, clean)


@functools.lru_cache(maxsize=256)
def _validated_override_from_json(raw: str) -> Mapping[str, Any] | None:
    """The validated override a canonical recipe JSON carries (#1215 item 4).

    The same record string is read on every camera tick and every panel refresh; the
    cache makes the parse and validation happen once per distinct recipe, not once per
    call. A malformed string is not cached (its exception is the caller's to log).
    """
    return validate_traits3d_override(json.loads(raw))


def traits_with_override_json(base: Traits3D, raw: object) -> Traits3D:
    """``base`` with the override carried as JSON text (a record param), tolerantly.

    The 3D view must never crash on a hand-edited file: a missing, malformed or
    out-of-bounds override is logged and ignored, leaving the bundled recipe. A valid
    recipe's parse/validation is cached per canonical JSON string (#1215 item 4).
    """
    if not isinstance(raw, str) or not raw:
        return base
    try:
        clean = _validated_override_from_json(raw)
    except (ValueError, TypeError, RecursionError):
        _LOG.warning("plant recipe: ignoring an invalid traits3d_override")
        return base
    return base if clean is None else _apply_clean_override(base, clean)


def resolve_traits(
    kind: str,
    species: str | None = None,
    category: str | None = None,
    *,
    override: Mapping[str, Any] | None = None,
) -> Traits3D | None:
    """Resolve ``(kind, species, category)`` through ``resolve_sprite`` to its ``Traits3D``.

    ``override`` (already layered by :func:`merge_overrides`) is applied on top.
    """
    sprite = resolve_sprite(kind, species or "", category)
    if sprite is None:
        return None
    return apply_traits_override(traits_for(sprite), override)


__all__ = [
    "BARK_BIRCH",
    "BRANCHING_BOUNDS",
    "CROWN_BOUNDS",
    "LEAF_BOUNDS",
    "MAX_OVERRIDE_JSON_CHARS",
    "OVERRIDE_TOP_KEYS",
    "BARK_COLORS",
    "BARK_GREY",
    "BARK_OAK",
    "BARK_PINE",
    "BARK_SHINGLE",
    "BARK_STEM",
    "BARK_TEAK",
    "BARK_WALNUT",
    "BARK_WALNUT_DARK",
    "CATEGORY_TRAITS",
    "CROWN_SHAPES",
    "FLOWER_CM_PER_RECIPE_RADIUS",
    "FLOWER_HABITS",
    "FROST_HARDY_BLOOM_STEMS",
    "ROSETTE_PROFILES",
    "SCAPE_COVER",
    "FlowerTraits",
    "RosetteTraits",
    "HARVEST_WINDOWS_WEEKS",
    "LEAF_SHAPES",
    "REFERENCE_LAST_FROST",
    "SPECIES_TRAITS",
    "WHITE_BARK_SHADE",
    "BranchingTraits",
    "CrownTraits",
    "LeafTraits",
    "Traits3D",
    "apply_traits_override",
    "fruit_months_from_harvest_window",
    "layered_recipe_json",
    "merge_overrides",
    "override_signature",
    "resolve_traits",
    "traits_for",
    "traits_with_override_json",
    "validate_traits3d_override",
]
