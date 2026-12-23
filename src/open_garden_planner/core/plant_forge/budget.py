"""Immutable Plant Forge budget allocation and pure seasonal unit helpers (#1232).

Prediction is split from emission: every seasonal family exposes its existing
unit demand, triangle cost, vertex cost and triangle cap as pure helpers that
the geometry emitters share.  A canopy first protects its reference coarse
crown and its baseline complete seasonal units (and the LOD2 far reserve);
only spare capacity is offered to requested extra branch/leaf detail.  All
arithmetic runs on integer triangles and a fixed number of family steps, with
no geometry forging and no random draws.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from ..plant_art import recipe_for
from ..plant_art.traits3d import FlowerTraits, Traits3D
from .foliage import (
    LEAF_TRIANGLES,
    LEAF_VERTICES,
    REFERENCE_LEAF_TRIANGLES,
    crown_leaf_area_cm2,
    crown_leaf_budget,
    crown_surface_cm2,
    leaf_profile_for_traits,
    leaf_template,
    leaf_template_cost,
)
from .lod import LOD0, LOD1, LOD2, triangle_budget_for_lod, validate_lod

#: Seasonal part names (re-exported by ``accents``).
FLOWER_PART: Final[str] = "flowers"
FRUIT_PART: Final[str] = "fruits"
TUBER_PART: Final[str] = "tubers"
SEASONAL_PARTS: Final[frozenset[str]] = frozenset({FLOWER_PART, FRUIT_PART, TUBER_PART})

#: Share of the protected reference leaf triangle budget exchanged for folded recipe
#: leaves when spare capacity alone cannot make them legible at LOD0 (#1235/#1236).
#: The exchange keeps the crown's planned leaf area constant by enlarging each remaining
#: organ, so fewer organs carry the same cover with folded outlines instead of filler.
AUTO_TEMPLATE_REFERENCE_SHARE: Final[float] = 0.5

#: A recipe template profile is legible only when the spare-only upgrade covers at least
#: this share of the reference leaf triangle budget; otherwise the trade above runs.
AUTO_TEMPLATE_SPARE_MIN_SHARE: Final[float] = 0.5

#: Estimated vertex bytes of a forged part (position, normal, colour, uv arrays).
VERTEX_BYTES: Final[int] = 3 * 4 + 3 * 4 + 4 * 4 + 2 * 4
#: One twig is one 3-sided frustum segment: 6 triangles and 6 vertices.
TWIG_VERTICES: Final[int] = 6
#: The number of patches a far crop may show at LOD2 (#948).
FAR_PATCHES_MAX: Final[int] = 64
FAR_PATCH_TRIANGLES: Final[int] = 1
FAR_PATCH_VERTICES: Final[int] = 3

#: The recipe keys that give a canopy a far crop (#948).
FAR_CROP_KEYS: Final[tuple[str, ...]] = (
    "fruit", "fruit2", "flowers", "clusters", "puffs", "umbels",
)


def has_far_crop(traits: Traits3D) -> bool:
    """Whether the plant has a crop ``build_far_accents`` will draw at LOD2 (#948)."""
    recipe = recipe_for(traits.sprite)
    return any(key in recipe for key in FAR_CROP_KEYS)


def has_far_accent_colour(traits: Traits3D, family: str) -> bool:
    """Whether ``build_far_accents`` would emit a colour for ``family`` (#948)."""
    recipe = recipe_for(traits.sprite)
    if family == FLOWER_PART:
        flower = traits.flower
        if flower is not None and flower.habit != "crown":
            return False
        if any(isinstance(recipe.get(key), Mapping) for key in ("clusters", "puffs", "umbels")):
            return True
        flowers = recipe.get("flowers")
        spec = (str(flowers.get("spec", "white")) if isinstance(flowers, Mapping)
                else traits.blossom_spec)
        return bool(spec)
    if family == FRUIT_PART:
        return any(isinstance(recipe.get(key), Mapping) for key in ("fruit", "fruit2"))
    return False


# ── tree crown reference helpers ──────────────────────────────────────────────

def tree_base_leaf_length(traits: Traits3D, height_cm: float, lod: int) -> float:
    """The recipe's coarse requested leaf length at ``lod`` (before crown budgeting)."""
    leaf_scale = 1.0 if lod == LOD0 else (1.6 if lod == LOD1 else 3.3)
    scale_factor = max(float(height_cm) / 320.0, 0.35) * leaf_scale
    return max(traits.leaf.length_cm * scale_factor * 1.45, 2.2)


def tree_leaf_reserve(traits: Traits3D, lod: int) -> int:
    """Triangles a canopy keeps clear of foliage for accents/far crop."""
    if lod == LOD0:
        return 512
    if lod == LOD1:
        return 128
    return 64 if has_far_crop(traits) else 16


# ── blossom / cluster pure helpers (moved from accents, re-exported there) ───

#: Petals drawn per flower at LOD0 (quads) and LOD1 (one triangle each, single whorl).
PETALS_MAX_LOD0: Final[int] = 10
PETALS_MAX_LOD1: Final[int] = 6
#: How far a flower may grow when its LOD cannot afford the crown's count.
FLOWER_ENLARGE_MAX: Final[dict[int, float]] = {LOD0: 1.8, LOD1: 3.0}
#: Triangles kept free of a LOD's budget when the flowers are counted.
FLOWER_BUDGET_RESERVE: Final[int] = 64
#: A plant's flowers take at most this share of its LOD's triangle budget (#940).
FLOWER_BUDGET_SHARE: Final[float] = 0.4
#: ... and at most this many times the plant's OWN wood and foliage triangles (#972).
FLOWER_SHARE_OF_PLANT: Final[dict[str, float]] = {
    "canopy": 1.0,
    "mound": 1.0,
    "feathery": 1.0,
    "allium": 1.0,
    "climber": 0.8,
    "ground": 1.0,
    "rosette": 1.0,
}
#: A blossom tree's flower cloud may take this share of the LOD's budget (#974).
FLOWER_CLOUD_BUDGET_SHARE: Final[float] = 0.55
FLOWER_SHARE_DEFAULT: Final[float] = 1.0
FLOWER_TRIANGLES_FLOOR: Final[dict[int, int]] = {LOD0: 640, LOD1: 240}
#: A crown's flower at most this wide draws wedge petals at LOD0 too (#972).
SMALL_FLOWER_WEDGE_CM: Final[float] = 2.5
#: A cluster's radius and crown cover (#940, #974).
CLUSTER_CM_PER_RECIPE_RADIUS: Final[float] = 0.6
CLUSTER_COVER: Final[float] = 0.15
#: A twig tying a flower to its parent: one 3-sided segment (#940).
TWIG_TRIANGLES: Final[int] = 6
#: Where a canopy's flower cloud anchors on the crown shell (#974).
CLOUD_SHELL_SHARE: Final[float] = 0.5
#: A cluster's florets and body sides at LOD0/1 (#940, #974).
_CLUSTER_FLORETS: Final[dict[int, int]] = {LOD0: 8, LOD1: 4}
_CLUSTER_FLORET_SIDES: Final[int] = 4
_CLUSTER_BODY_SIDES: Final[dict[int, int]] = {LOD0: 6, LOD1: 4}


def flower_lod_form(flower: FlowerTraits, lod: int) -> tuple[int, bool, bool, int]:
    """``(petals, quad petals, second whorl, disc sides)`` of one flower at ``lod``."""
    if lod == LOD0:
        small = flower.habit == "crown" and flower.radius_cm <= SMALL_FLOWER_WEDGE_CM
        return min(flower.petals, PETALS_MAX_LOD0), not (flower.wedge or small), flower.double, 5
    return min(flower.petals, PETALS_MAX_LOD1), False, False, 4


def flower_triangles(flower: FlowerTraits, lod: int) -> int:
    """Triangles one flower costs at ``lod`` (both faces of every petal, and its disc)."""
    petals, quad, double, disc_sides = flower_lod_form(flower, lod)
    per_whorl = petals * (4 if quad else 2)
    disc = 4 * disc_sides if flower.disc_radius > 0.0 else 0
    return per_whorl * (2 if double else 1) + disc


def flower_vertices(flower: FlowerTraits, lod: int) -> int:
    """Vertices one flower costs at ``lod`` (shared with ``flowers_geo``)."""
    petals, quad, double, disc_sides = flower_lod_form(flower, lod)
    p = max(int(petals), 3)
    k = 4 if quad else 3
    per_whorl = 2 * p * k
    disc = spheroid_vertex_count(disc_sides) if flower.disc_radius > 0.0 else 0
    return per_whorl * (2 if double else 1) + disc


# ── sculpted close-view bulb flowers (#1243) ──────────────────────────────────

#: Bulb species whose LOD0 flowers use the sculpted tepal/corona layout (#1243).
SCULPTED_BULB_SPECIES: Final[frozenset[str]] = frozenset({"tulip", "crocus", "daffodil"})


@dataclass(frozen=True, slots=True)
class BulbFlowerLayout:
    """Fixed topology of one sculpted LOD0 bulb flower unit (#1243).

    A unit is one complete flower with its scape and centre. Every flower of a clump
    has the same topology, so one bloom phase spans its scape, both faces of every
    tepal and its centre (``with_phase`` needs equal vertex blocks). ``rings`` holds the
    tepal count of each whorl: two staggered rings for tulip and crocus with six or more
    petals, one ring for the daffodil's six flat petals. The daffodil's corona is a
    hollow double-sided trumpet with a front floor and a back cap; the goblets carry a
    small closed centre bud.
    """

    kind: str
    rings: tuple[int, ...]
    tepal_segments: int
    corona_sides: int
    corona_segments: int
    centre_sides: int
    scape_sides: int
    scape_segments: int

    @property
    def petal_count(self) -> int:
        return sum(self.rings)

    @property
    def tepal_vertices(self) -> int:
        """Both faces of one three-rail strip: 2 sides x 3 rails x (segments + 1)."""
        return 2 * 3 * (self.tepal_segments + 1)

    @property
    def tepal_triangles(self) -> int:
        """Both faces of one strip: 2 sides x 2 halves x 2 tris x segments."""
        return 2 * 4 * self.tepal_segments

    @property
    def scape_vertices(self) -> int:
        return (self.scape_segments + 1) * self.scape_sides

    @property
    def scape_triangles(self) -> int:
        return self.scape_segments * 2 * self.scape_sides

    @property
    def centre_vertices(self) -> int:
        if self.corona_sides > 0:   # double-sided trumpet + front floor + back cap
            return (2 * self.corona_sides * (self.corona_segments + 1)
                    + 2 * (self.corona_sides + 1))
        return self.centre_sides + 2   # closed bipyramid bud: ring + 2 tips

    @property
    def centre_triangles(self) -> int:
        if self.corona_sides > 0:
            return 4 * self.corona_sides * self.corona_segments + 2 * self.corona_sides
        return 2 * self.centre_sides

    @property
    def vertices(self) -> int:
        return (self.scape_vertices + self.petal_count * self.tepal_vertices
                + self.centre_vertices)

    @property
    def triangles(self) -> int:
        return (self.scape_triangles + self.petal_count * self.tepal_triangles
                + self.centre_triangles)


def sculpted_bulb_kind(stem: str, flower: FlowerTraits | None) -> str | None:
    """The sculpted LOD0 bulb layout for ``stem``, or None for the existing bulb path."""
    if flower is None or flower.habit != "scape":
        return None
    return stem if stem in SCULPTED_BULB_SPECIES else None


def bulb_flower_layout(
    kind: str, flower: FlowerTraits, *, scape_sides: int = 5, scape_segments: int = 2,
) -> BulbFlowerLayout:
    """The fixed unit topology of a sculpted LOD0 bulb flower ``kind`` (#1243)."""
    if kind not in SCULPTED_BULB_SPECIES:
        raise ValueError(f"unknown sculpted bulb kind: {kind!r}")
    petals = max(int(flower.petals), 3)
    if kind == "daffodil":
        # One ring of flat petals around the hollow trumpet; eight-sided corona.
        return BulbFlowerLayout(kind, (petals,), 4, 8, 3, 8, scape_sides, scape_segments)
    rings: tuple[int, ...]
    if petals >= 6:
        outer = petals // 2
        rings = (outer, petals - outer)
    else:
        rings = (petals,)
    return BulbFlowerLayout(kind, rings, 5, 0, 0, 4, scape_sides, scape_segments)


def bulb_unit_geometry(
    kind: str | None, flower: FlowerTraits, lod: int, *, scape_sides: int | None = None,
) -> tuple[int, int]:
    """``(triangles, vertices)`` of one whole bulb flower unit at ``lod`` (#1243).

    A unit is the flower with both petal faces, its centre (bud or hollow trumpet) and
    its complete scape. Generation shares ``BulbFlowerLayout`` for the sculpted LOD0
    path; LOD1 keeps the economical petal patch and a straight scape, and LOD2 keeps a
    straight scape with one double-sided far patch (6 vertices / 2 triangles).
    """
    validate_lod(lod)
    sides = (5 if lod == LOD0 else 4) if scape_sides is None else max(int(scape_sides), 3)
    if lod == LOD0 and kind in SCULPTED_BULB_SPECIES:
        layout = bulb_flower_layout(kind, flower, scape_sides=sides)
        return layout.triangles, layout.vertices
    if lod == LOD2:
        return (frustum_triangle_count(1, sides) + 2,
                frustum_vertex_count(1, sides) + 6)
    return (
        flower_triangles(flower, lod) + frustum_triangle_count(1, sides),
        flower_vertices(flower, lod) + frustum_vertex_count(1, sides),
    )


def blossom_count(
    surface_cm2: float, cover: float, radius_cm: float, affordable: int, *, enlarge_max: float,
) -> tuple[int, float]:
    """``(count, radius_cm)`` of the flowers that cover ``cover`` of ``surface_cm2`` (#940)."""
    if affordable <= 0 or cover <= 0.0 or surface_cm2 <= 0.0:
        return 0, radius_cm
    wanted = max(1, math.ceil(cover * surface_cm2 / (math.pi * radius_cm * radius_cm)))
    count = min(wanted, int(affordable))
    return count, radius_cm * min(math.sqrt(wanted / count), enlarge_max)


def cluster_form(traits: Traits3D) -> str:
    """How a plant's ``clusters`` stand (#974): panicle, raceme or truss."""
    name = traits.sprite.name
    return "raceme" if name == "wisteria" else "panicle" if name == "lilac" else "truss"


def cluster_triangles(form: str, lod: int) -> int:
    """Triangles one cluster of ``form`` costs at ``lod``."""
    florets = _CLUSTER_FLORETS.get(lod, 4) * 4 * _CLUSTER_FLORET_SIDES
    return florets + (0 if form == "raceme" else 4 * _CLUSTER_BODY_SIDES.get(lod, 4))


def cluster_vertices(form: str, lod: int) -> int:
    """Vertices one cluster of ``form`` costs at ``lod``."""
    florets = _CLUSTER_FLORETS.get(lod, 4) * spheroid_vertex_count(_CLUSTER_FLORET_SIDES)
    return florets + (0 if form == "raceme"
                      else spheroid_vertex_count(_CLUSTER_BODY_SIDES.get(lod, 4)))


def flower_triangle_cap(traits: Traits3D, lod: int, plant_tris: int | None) -> int:
    """The most triangles ``traits``' flowers may take at ``lod`` (#972)."""
    cloud = traits.flowers_on_wood and traits.archetype == "canopy"
    cap = int((FLOWER_CLOUD_BUDGET_SHARE if cloud else FLOWER_BUDGET_SHARE)
              * triangle_budget_for_lod(lod))
    if plant_tris is None or traits.flowers_on_wood:
        return cap
    share = FLOWER_SHARE_OF_PLANT.get(traits.archetype, FLOWER_SHARE_DEFAULT)
    floor = FLOWER_TRIANGLES_FLOOR.get(lod, 0)
    return min(cap, max(floor, int(share * plant_tris)))


def _flower_budget(lod: int, max_tris: int | None, traits: Traits3D,
                   plant_tris: int | None) -> int:
    """The triangles a plant's flowers may take at ``lod``."""
    cap = flower_triangle_cap(traits, lod, plant_tris)
    return cap if max_tris is None else min(int(max_tris), cap)


# ── geometry cost helpers shared with emitters ───────────────────────────────

def spheroid_triangle_count(sides: int) -> int:
    return 4 * max(int(sides), 4)


def spheroid_vertex_count(sides: int) -> int:
    return 2 * max(int(sides), 4) + 2


def frustum_triangle_count(segments: int, sides: int) -> int:
    return max(0, int(segments)) * 2 * max(int(sides), 3)


def frustum_vertex_count(segments: int, sides: int) -> int:
    return max(0, int(segments)) * 2 * max(int(sides), 3)


def fruit_spheroid_sides(lod: int) -> int:
    return 6 if lod == LOD0 else 5


def pod_tube_sides(lod: int) -> int:
    return 5 if lod == LOD0 else 4


def umbel_ray_sides() -> int:
    return 3


def umbel_ray_count_per_umbel(lod: int) -> int:
    return 1 + (6 if lod == LOD0 else 4)


def umbel_floret_sides(lod: int) -> int:
    return 5 if lod == LOD0 else 4


def puff_tube_sides(lod: int) -> int:
    return 5 if lod == LOD0 else 4


def tuber_spheroid_sides(lod: int) -> int:
    return 8 if lod == LOD0 else 6


def fruit_unit_geometry(lod: int) -> tuple[int, int]:
    sides = fruit_spheroid_sides(lod)
    return spheroid_triangle_count(sides), spheroid_vertex_count(sides)


def pod_unit_geometry(lod: int) -> tuple[int, int]:
    sides = pod_tube_sides(lod)
    # Two frustum segments per pod, each 2*sides triangles/vertices.
    return frustum_triangle_count(2, sides), frustum_vertex_count(2, sides)


def umbel_unit_geometry(lod: int) -> tuple[int, int]:
    rays = umbel_ray_count_per_umbel(lod)
    ray_sides = umbel_ray_sides()
    disc_sides = umbel_floret_sides(lod)
    tris = rays * (frustum_triangle_count(1, ray_sides) + spheroid_triangle_count(disc_sides))
    verts = rays * (frustum_vertex_count(1, ray_sides) + spheroid_vertex_count(disc_sides))
    return tris, verts


def puff_unit_geometry(lod: int) -> tuple[int, int]:
    sides = puff_tube_sides(lod)
    return frustum_triangle_count(1, sides), frustum_vertex_count(1, sides)


def tuber_unit_geometry(lod: int) -> tuple[int, int]:
    sides = tuber_spheroid_sides(lod)
    return spheroid_triangle_count(sides), spheroid_vertex_count(sides)


def fruit_layout(spec: Mapping[str, Any], lod: int) -> tuple[int, int]:
    """``(clusters, fruits_per_cluster)`` of one ``fruit``/``fruit2`` spec."""
    base_n = int(spec.get("n", 4))
    cluster_mult = 2 if lod == LOD0 else 1
    total_clusters = max(2, int(round(base_n * cluster_mult)))
    kind = str(spec.get("kind", "apple"))
    if kind in ("pumpkin", "butternut"):
        items = 1
    else:
        per = spec.get("per", (1, 2))
        if isinstance(per, Sequence) and len(per) >= 2:
            per_mean = 0.5 * (int(per[0]) + int(per[1]))
        else:
            per_mean = 1.5
        items = max(1, int(round(per_mean)))
    return total_clusters, items


def fruit_spec_units(spec: Mapping[str, Any], lod: int) -> int:
    clusters, items = fruit_layout(spec, lod)
    return clusters * items


def pod_spec_units(spec: Mapping[str, Any], lod: int) -> int:
    return max(3, int(spec.get("n", 6)) * (2 if lod == LOD0 else 1))


def umbel_spec_units(spec: Mapping[str, Any], lod: int) -> int:
    return max(1, int(spec.get("n", 3)) * (2 if lod == LOD0 else 1))


def puff_spec_units(spec: Mapping[str, Any], lod: int) -> int:
    return max(5, int(spec.get("n", 9)) * (2 if lod == LOD0 else 1))


def crown_flower_tied_count(
    count: int, lod: int, *, on_wood: bool, twigs: bool, shell_share: float,
) -> int:
    """How many of ``count`` flowers carry a twig to the nearest wood."""
    if count <= 0:
        return 0
    if twigs:
        return count
    if on_wood and lod == LOD0:
        return max(0, min(count, int(round(shell_share * count))))
    return 0


def crown_flower_twig_shares(
    traits: Traits3D, flower: FlowerTraits, lod: int, *,
    wood_present: bool, anchors_present: bool,
) -> tuple[bool, bool, float, float]:
    """``(on_wood, twigs, shell_share, twig_share)`` of a crown's flowers."""
    bare_wood = traits.flowers_on_wood and wood_present
    on_wood = bare_wood and traits.archetype == "canopy"
    twigs = bare_wood and not on_wood and lod == LOD0
    shell_share = (CLOUD_SHELL_SHARE
                   if on_wood and anchors_present and flower.wedge else 0.0)
    twig_share = 1.0 if twigs else (shell_share if lod == LOD0 else 0.0)
    return on_wood, twigs, shell_share, twig_share


# ── immutable allocation records ─────────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class AccentAllocation:
    """One complete-unit seasonal family allocation.

    ``units * unit_triangles`` is the repeated part of a family's cost and
    ``support_triangles`` any twigs tying those flowers to the wood; ``triangles``
    sums both.  ``vertices`` is the complete-unit vertex count used by the byte
    estimate.
    """

    kind: str
    family: str
    units: int
    requested_units: int
    unit_triangles: int
    support_triangles: int
    vertices: int
    radius_cm: float = 0.0

    @property
    def triangles(self) -> int:
        return self.units * self.unit_triangles + self.support_triangles


@dataclass(frozen=True, slots=True)
class DetailDemand:
    """Complete extra detail units requested beyond the protected reference plan.

    All-zero is the original forge: nothing extra is requested.  ``leaf_triangles``
    is the current leaf template's cost and ``leaf_fallback_triangles`` its cheaper
    complete representation; changing either never changes the reference crown
    count because that is estimated with the original coarse template.
    """

    extra_leaf_units: int = 0
    leaf_triangles: int = LEAF_TRIANGLES
    leaf_fallback_triangles: int = REFERENCE_LEAF_TRIANGLES
    structural_spray_units: int = 0
    structural_spray_triangles: int = 0

    def __post_init__(self) -> None:
        if any(value < 0 for value in (
            self.extra_leaf_units, self.leaf_triangles, self.leaf_fallback_triangles,
            self.structural_spray_units, self.structural_spray_triangles,
        )):
            raise ValueError("detail demand values must be non-negative")
        if self.leaf_triangles < REFERENCE_LEAF_TRIANGLES or self.leaf_fallback_triangles < REFERENCE_LEAF_TRIANGLES:
            raise ValueError("leaf units need at least the complete coarse template cost")
        if self.leaf_fallback_triangles > self.leaf_triangles:
            raise ValueError("leaf fallback must not cost more than the detailed template")

    def signature(self) -> str:
        return (f"leaf:{self.extra_leaf_units}:{self.leaf_triangles}:"
                f"{self.leaf_fallback_triangles};spray:{self.structural_spray_units}:"
                f"{self.structural_spray_triangles}")


NO_DETAIL_DEMAND: Final[DetailDemand] = DetailDemand()


@dataclass(frozen=True, slots=True)
class ForgeAllocation:
    """Local immutable budget plan for one forged canopy plant (#1232).

    ``wood`` is the actual wood triangle cost; ``structural_sprays`` and
    ``structural_spray_units`` are complete fine-structure spray units granted from
    spare capacity; ``leaf_area`` is the planned diamond-leaf area (cm²);
    ``accents`` holds the protected complete seasonal units; ``reserved_triangles``
    is the untouched LOD2 far reserve; ``discretionary_triangles`` is unspent spare;
    ``estimated_vertex_bytes`` counts the planned vertex buffers at 48 bytes each.
    """

    lod: int
    budget: int
    wood: int
    structural_sprays: int
    structural_spray_units: int
    leaf_count: int
    leaf_area: float
    leaf_triangles: int
    reference_leaf_count: int
    reference_leaf_triangles: int
    reference_leaf_length_cm: float
    leaf_vertices: int
    detailed_leaf_count: int
    accents: tuple[AccentAllocation, ...]
    reserved_triangles: int
    discretionary_triangles: int
    estimated_vertex_bytes: int
    include_accents: bool = True
    #: Recipe leaf template profile used by the detailed share (#1236).
    leaf_profile: str = "diamond"
    #: Total foliage vertices emitted (mixed templates have different vertex costs).
    leaf_vertex_total: int = 0
    #: Reference-crown vertices appended first (used to slice baseline accents).
    reference_leaf_vertex_count: int = 0
    #: Detailed reference and extra leaves within ``detailed_leaf_count``.
    reference_detailed_leaf_count: int = 0
    extra_detailed_leaf_count: int = 0
    #: Leaves emitted in the protected reference batch before any extra demand (#1235).
    #: Equals ``reference_leaf_count`` unless the LOD0 recipe-template trade exchanges
    #: filler diamonds for fewer, larger area-preserving detailed leaves.
    baseline_leaf_count: int = 0

    @property
    def accent_triangles(self) -> int:
        return sum(entry.triangles for entry in self.accents)

    @property
    def accent_vertices(self) -> int:
        return sum(entry.vertices for entry in self.accents)

    @property
    def leaf_area_cm2(self) -> float:
        """Alias for the planned leaf area in square centimetres."""
        return self.leaf_area

    @property
    def leaf_template_vertices(self) -> int:
        return leaf_template(self.leaf_profile).vertex_count

    @property
    def leaf_mix(self) -> tuple[tuple[str, int], ...]:
        """``(profile, leaf count)`` complete-unit mix for the emitted foliage (#1236)."""
        detailed = max(0, min(self.leaf_count, int(self.detailed_leaf_count)))
        fallback = max(0, self.leaf_count - detailed)
        entries: list[tuple[str, int]] = []
        profile = self.leaf_profile if self.leaf_profile in ("diamond",) or detailed > 0 else "diamond"
        if profile != "diamond" and detailed:
            entries.append((profile, detailed))
            if fallback:
                entries.append(("diamond", fallback))
        elif self.leaf_count > 0:
            entries.append(("diamond", self.leaf_count))
        return tuple(entries)

    @property
    def total_planned_triangles(self) -> int:
        return (self.wood + self.structural_sprays + self.leaf_triangles
                + self.accent_triangles + self.reserved_triangles)

    def accent_units(self, kind: str) -> int:
        """Planned complete units of ``kind`` (0 when the recipe has none)."""
        return sum(entry.units for entry in self.accents if entry.kind == kind)

    def summary_units(self) -> tuple[tuple[str, int], ...]:
        """Immutable ``(kind, planned units)`` diagnostics."""
        return tuple((entry.kind, entry.units) for entry in self.accents)


def _fixed_allocation(
    kind: str, family: str, demand: int, unit_triangles: int, unit_vertices: int,
    *,
    radius_cm: float = 0.0,
) -> AccentAllocation:
    return AccentAllocation(
        kind=kind,
        family=family,
        units=demand,
        requested_units=demand,
        unit_triangles=unit_triangles,
        support_triangles=0,
        vertices=demand * unit_vertices,
        radius_cm=radius_cm,
    )


def _crown_flower_count(
    traits: Traits3D, height_cm: float, radius_cm: float, lod: int,
    *, budget_tris: int | None, plant_tris: int | None,
    wood_present: bool, anchors_present: bool,
) -> tuple[int, float]:
    flower = traits.flower
    if flower is None or flower.habit != "crown":
        return 0, 0.0
    budget = _flower_budget(lod, budget_tris, traits, plant_tris)
    on_wood, twigs, shell_share, twig_share = crown_flower_twig_shares(
        traits, flower, lod, wood_present=wood_present, anchors_present=anchors_present,
    )
    per_flower = flower_triangles(flower, lod) + int(math.ceil(TWIG_TRIANGLES * twig_share))
    affordable = max(0, budget - FLOWER_BUDGET_RESERVE) // per_flower
    surface = crown_surface_cm2(height_cm, radius_cm, traits.crown.trunk_share)
    return blossom_count(
        surface, flower.cover, flower.radius_cm, affordable,
        enlarge_max=FLOWER_ENLARGE_MAX.get(lod, 1.0),
    )


def _cluster_count(
    traits: Traits3D, clusters_spec: Mapping[str, Any], height_cm: float, radius_cm: float,
    lod: int, *, budget_tris: int | None, plant_tris: int | None,
) -> tuple[int, float]:
    form = cluster_form(traits)
    budget = _flower_budget(lod, budget_tris, traits, plant_tris)
    unit = cluster_triangles(form, lod)
    affordable = max(0, budget - FLOWER_BUDGET_RESERVE) // max(unit, 1)
    surface = crown_surface_cm2(height_cm, radius_cm, traits.crown.trunk_share)
    base_radius = CLUSTER_CM_PER_RECIPE_RADIUS * float(clusters_spec.get("radius", 7.0))
    return blossom_count(
        surface, CLUSTER_COVER, base_radius, affordable,
        enlarge_max=FLOWER_ENLARGE_MAX.get(lod, 1.0),
    )


def plan_accent_family(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int,
    family: str | None,
    max_tris: int | None,
    plant_tris: int | None,
    wood_present: bool = True,
    anchors_present: bool = True,
) -> tuple[AccentAllocation, ...]:
    """Plan complete seasonal units for ``family`` within ``max_tris``.

    Reproduces the existing per-family demand, cost and cap arithmetic, but
    spends only complete units in the emitters' crop order.  ``max_tris=None``
    means only the LOD budget bounds the family (direct ``build_accents`` calls).
    """
    validate_lod(lod)
    if lod == LOD2:
        return ()
    recipe = recipe_for(traits.sprite)
    remaining = (triangle_budget_for_lod(lod) if max_tris is None
                 else max(0, int(max_tris)))
    entries: list[AccentAllocation] = []

    def add_fixed(kind: str, fam: str, demand: int, unit_triangles: int,
                  unit_vertices: int) -> None:
        nonlocal remaining
        if demand <= 0 or unit_triangles <= 0:
            return
        count = min(demand, remaining // unit_triangles)
        entries.append(AccentAllocation(
            kind=kind,
            family=fam,
            units=count,
            requested_units=demand,
            unit_triangles=unit_triangles,
            support_triangles=0,
            vertices=count * unit_vertices,
        ))
        remaining -= count * unit_triangles

    if family in (None, TUBER_PART):
        bulb_spec = recipe.get("bulb")
        if isinstance(bulb_spec, Mapping):
            tris, verts = tuber_unit_geometry(lod)
            add_fixed("tubers", TUBER_PART, 1, tris, verts)

    if family in (None, FRUIT_PART):
        pod_spec = recipe.get("pods")
        if isinstance(pod_spec, Mapping):
            tris, verts = pod_unit_geometry(lod)
            add_fixed("pods", FRUIT_PART, pod_spec_units(pod_spec, lod), tris, verts)

    if family in (None, FLOWER_PART):
        umbel_spec = recipe.get("umbels")
        if isinstance(umbel_spec, Mapping):
            tris, verts = umbel_unit_geometry(lod)
            add_fixed("umbels", FLOWER_PART, umbel_spec_units(umbel_spec, lod), tris, verts)

    if family in (None, FRUIT_PART):
        for key in ("fruit", "fruit2"):
            fruit_spec = recipe.get(key)
            if isinstance(fruit_spec, Mapping):
                tris, verts = fruit_unit_geometry(lod)
                add_fixed(key, FRUIT_PART, fruit_spec_units(fruit_spec, lod), tris, verts)

    if family in (None, FLOWER_PART):
        crown_flower = traits.flower is not None and traits.flower.habit == "crown"
        clusters_spec = recipe.get("clusters")
        puffs_spec = recipe.get("puffs")
        if crown_flower or isinstance(clusters_spec, Mapping) or isinstance(puffs_spec, Mapping):
            blossom_budget = remaining
            if crown_flower and traits.flower is not None:
                flower = traits.flower
                count, flower_radius = _crown_flower_count(
                    traits, height_cm, radius_cm, lod,
                    budget_tris=blossom_budget, plant_tris=plant_tris,
                    wood_present=wood_present, anchors_present=anchors_present,
                )
                requested_flowers = count
                on_wood, twigs, shell_share, _twig_share = crown_flower_twig_shares(
                    traits, flower, lod, wood_present=wood_present,
                    anchors_present=anchors_present,
                )
                tied = crown_flower_tied_count(
                    count, lod, on_wood=on_wood, twigs=twigs, shell_share=shell_share,
                )
                unit_tris = flower_triangles(flower, lod)
                support = tied * TWIG_TRIANGLES
                cost = count * unit_tris + support
                if cost > remaining:
                    # Bounded binary search for the largest complete flower count
                    # fitting the remaining triangles (kept in fixed steps).
                    low, high = 0, count
                    for _ in range(24):
                        mid = (low + high + 1) // 2
                        mid_tied = crown_flower_tied_count(
                            mid, lod, on_wood=on_wood, twigs=twigs, shell_share=shell_share,
                        )
                        mid_cost = mid * unit_tris + mid_tied * TWIG_TRIANGLES
                        if mid_cost <= remaining:
                            low = mid
                        else:
                            high = mid - 1
                    count = low
                    tied = crown_flower_tied_count(
                        count, lod, on_wood=on_wood, twigs=twigs, shell_share=shell_share,
                    )
                    support = tied * TWIG_TRIANGLES
                    cost = count * unit_tris + support
                entries.append(AccentAllocation(
                    kind="crown_flowers",
                    family=FLOWER_PART,
                    units=count,
                    requested_units=requested_flowers,
                    unit_triangles=unit_tris,
                    support_triangles=support,
                    vertices=count * flower_vertices(flower, lod) + tied * TWIG_VERTICES,
                    radius_cm=flower_radius,
                ))
                remaining -= min(cost, remaining)

            if isinstance(clusters_spec, Mapping):
                form = cluster_form(traits)
                unit_tris = cluster_triangles(form, lod)
                count, cluster_radius = _cluster_count(
                    traits, clusters_spec, height_cm, radius_cm, lod,
                    budget_tris=blossom_budget, plant_tris=plant_tris,
                )
                requested = count
                count = min(count, remaining // max(unit_tris, 1))
                entries.append(AccentAllocation(
                    kind="clusters",
                    family=FLOWER_PART,
                    units=count,
                    requested_units=requested,
                    unit_triangles=unit_tris,
                    support_triangles=0,
                    vertices=count * cluster_vertices(form, lod),
                    radius_cm=cluster_radius,
                ))
                remaining -= count * unit_tris

            if isinstance(puffs_spec, Mapping):
                tris, verts = puff_unit_geometry(lod)
                add_fixed("puffs", FLOWER_PART, puff_spec_units(puffs_spec, lod), tris, verts)

    return tuple(entries)


def plan_forge_allocation(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int,
    wood_triangles: int,
    wood_vertices: int = 0,
    detail_demand: DetailDemand | None = None,
    include_accents: bool = True,
    _auto_leaf_profile: bool = True,
) -> ForgeAllocation:
    """Plan one canopy's integer triangle allocation without forging geometry.

    The original coarse crown (``reference_leaf_count`` at the original
    two-triangle leaf cost) and every baseline complete seasonal unit are
    protected first.  Requested extra structural sprays and leaf detail spend
    only the remaining spare triangles; a unit too large for the spare uses its
    cheaper complete representation or is skipped whole.

    ``include_accents=False`` is recorded on the returned allocation only: the
    baseline seasonal reserves above stay planned and counted in
    ``estimated_vertex_bytes`` for the structural-cache contract, so direct
    callers must not expect a smaller accent plan from this flag.
    """
    validate_lod(lod)
    demand = NO_DETAIL_DEMAND if detail_demand is None else detail_demand
    if not isinstance(demand, DetailDemand):
        raise TypeError("detail_demand must be a DetailDemand or None")
    budget = triangle_budget_for_lod(lod)
    wood = max(0, int(wood_triangles))
    reserve = tree_leaf_reserve(traits, lod)

    # 1. Reference coarse crown from the original formula and template cost.  A later
    # leaf template may cost more triangles per leaf; it must never change this estimate.
    base_len = tree_base_leaf_length(traits, height_cm, lod)
    max_leaves = max(1, (budget - wood - reserve) // REFERENCE_LEAF_TRIANGLES)
    reference_count, reference_length = crown_leaf_budget(
        height_cm, radius_cm, traits.crown.trunk_share, base_len,
        traits.leaf.width_ratio, max_leaves,
    )
    # Guard an extreme caller whose wood alone leaves no room for a reference leaf.
    fit_count = max(0, (budget - wood) // REFERENCE_LEAF_TRIANGLES)
    if reference_count > fit_count:
        if fit_count == 0:
            reference_count = 0
        else:
            reference_count, reference_length = crown_leaf_budget(
                height_cm, radius_cm, traits.crown.trunk_share, base_len,
                traits.leaf.width_ratio, fit_count,
            )
    reference_cost = reference_count * REFERENCE_LEAF_TRIANGLES
    remaining = max(0, budget - wood - reference_cost)
    reference_plant_tris = wood + reference_cost

    # 2. Baseline seasonal units complete within the reference budget.
    accents: list[AccentAllocation] = []
    reserved = 0
    if lod == LOD2:
        if remaining >= 1:
            families = [family for family in (FRUIT_PART, FLOWER_PART)
                        if has_far_accent_colour(traits, family)]
            if families:
                each = remaining // len(families)
                far_cost = 0
                for family in families:
                    count = min(each, FAR_PATCHES_MAX) if each >= 1 else 0
                    if count <= 0:
                        continue
                    kind = "far_fruits" if family == FRUIT_PART else "far_flowers"
                    accents.append(AccentAllocation(
                        kind=kind,
                        family=family,
                        units=count,
                        requested_units=FAR_PATCHES_MAX,
                        unit_triangles=FAR_PATCH_TRIANGLES,
                        support_triangles=0,
                        vertices=count * FAR_PATCH_VERTICES,
                    ))
                    far_cost += count
                remaining -= far_cost
        # Keep the LOD2 far reserve (64 with a crop, 16 for a leaf-only crown).
        reserved = min(remaining, max(0, reserve - sum(e.triangles for e in accents)))
        remaining -= reserved
    elif remaining >= 24:
        for family in (TUBER_PART, FRUIT_PART, FLOWER_PART):
            family_entries = plan_accent_family(
                traits, height_cm, radius_cm, lod=lod, family=family,
                max_tris=remaining, plant_tris=reference_plant_tris,
                wood_present=wood > 0, anchors_present=reference_count > 0,
            )
            accents.extend(family_entries)
            remaining -= sum(entry.triangles for entry in family_entries)

    # 3. Spare capacity only, in fixed order: structural sprays, detailed recipe
    #    leaf outlines (#1236), then extra whole leaves.  A non-default demand keeps
    #    the original #1232 complete-unit arithmetic; the default forge spends its
    #    spare allowance on the resolved recipe's private leaf template.
    spare = max(0, remaining)
    spray_units = 0
    spray_triangles = 0
    if demand.structural_spray_units > 0 and demand.structural_spray_triangles > 0:
        spray_units = min(
            demand.structural_spray_units,
            spare // demand.structural_spray_triangles,
        )
        spray_triangles = spray_units * demand.structural_spray_triangles
        spare -= spray_triangles

    recipe_profile = leaf_profile_for_traits(traits) if lod == LOD0 else "diamond"
    profile_tris, profile_verts = leaf_template_cost(recipe_profile)
    explicit_changed_template = (
        demand.leaf_triangles != REFERENCE_LEAF_TRIANGLES
        or demand.leaf_fallback_triangles != REFERENCE_LEAF_TRIANGLES
    )
    auto_recipe = (
        _auto_leaf_profile and lod == LOD0
        and profile_tris > REFERENCE_LEAF_TRIANGLES and reference_count > 0
        and not explicit_changed_template
        and demand.structural_spray_units == 0
    )
    detailed = 0
    extra_units = 0
    extra_upgrades = 0
    reference_cost_plus = 0
    extra_cost = 0
    baseline_count = reference_count
    baseline_length = reference_length
    baseline_cost = reference_cost
    if auto_recipe:
        # #1236: a default forge spends up to 75 % of its spare allowance on the resolved
        # recipe outline for the reference crown. Remaining spare still covers whole extra
        # coarse leaves when a demand asks for them (#1232); extra leaves stay cheap so
        # the protected reference crown is unchanged as demand grows.
        delta = profile_tris - REFERENCE_LEAF_TRIANGLES
        auto_cap = (spare * 3) // 4
        solo_detailed = min(reference_count, auto_cap // delta)
        # #1235/#1236: when spare alone cannot buy even half the reference leaf triangle
        # budget as folded recipe organs, trade the protected coarse budget itself:
        # half the triangles carry recipe organs and half stay cheap diamonds, with a
        # length scale preserving total crown leaf area.  Oak/walnut (rich spare) keep
        # their direct spare-only upgrade unchanged.
        trade_detailed = 0
        if solo_detailed * profile_tris < AUTO_TEMPLATE_SPARE_MIN_SHARE * reference_cost:
            trade_budget = int(round(AUTO_TEMPLATE_REFERENCE_SHARE * reference_cost))
            trade_detailed = min(reference_count, trade_budget // profile_tris)
        if trade_detailed > 0:
            trade_spend = trade_detailed * profile_tris
            trade_diamonds = (
                reference_cost - trade_spend
            ) // REFERENCE_LEAF_TRIANGLES
            baseline_count = trade_detailed + trade_diamonds
            baseline_cost = (
                trade_spend + trade_diamonds * REFERENCE_LEAF_TRIANGLES
            )
            baseline_length = reference_length * math.sqrt(
                reference_count / baseline_count
            )
            reference_cost_plus = baseline_cost - reference_cost
            spare += reference_cost - baseline_cost
            reference_detailed = trade_detailed
            if demand.extra_leaf_units > 0 and spare >= REFERENCE_LEAF_TRIANGLES:
                extra_units = min(
                    demand.extra_leaf_units, spare // REFERENCE_LEAF_TRIANGLES
                )
                extra_cost = extra_units * REFERENCE_LEAF_TRIANGLES
                spare -= extra_cost
            extra_detailed = 0
            leaf_profile = recipe_profile
        else:
            detailed = solo_detailed
            reference_cost_plus = detailed * delta
            baseline_cost = reference_cost + reference_cost_plus
            spare -= reference_cost_plus
            if demand.extra_leaf_units > 0 and spare >= REFERENCE_LEAF_TRIANGLES:
                extra_units = min(
                    demand.extra_leaf_units, spare // REFERENCE_LEAF_TRIANGLES
                )
                extra_cost = extra_units * REFERENCE_LEAF_TRIANGLES
                spare -= extra_cost
            reference_detailed = detailed
            extra_detailed = 0
            leaf_profile = recipe_profile if detailed > 0 else "diamond"
    else:
        leaf_hi = max(REFERENCE_LEAF_TRIANGLES, demand.leaf_triangles)
        leaf_lo = max(REFERENCE_LEAF_TRIANGLES, min(leaf_hi, demand.leaf_fallback_triangles))
        if leaf_hi > REFERENCE_LEAF_TRIANGLES and reference_count > 0 and _auto_leaf_profile:
            delta = leaf_hi - REFERENCE_LEAF_TRIANGLES
            detailed = min(reference_count, spare // delta)
            reference_cost_plus = detailed * delta
            spare -= reference_cost_plus
        reference_detailed = detailed
        if demand.extra_leaf_units > 0 and leaf_lo > 0:
            extra_units = min(demand.extra_leaf_units, spare // leaf_lo)
            if leaf_hi > leaf_lo:
                upgrade_delta = leaf_hi - leaf_lo
                extra_upgrades = min(
                    extra_units,
                    (spare - extra_units * leaf_lo) // upgrade_delta,
                )
            extra_cost = extra_units * leaf_lo + extra_upgrades * (leaf_hi - leaf_lo)
            spare -= extra_cost
        extra_detailed = extra_upgrades
        # Only a demand matching the resolved recipe template can be emitted by the
        # current builder; other planner-only template costs stay refused at the forge.
        can_emit_recipe = (
            lod == LOD0 and _auto_leaf_profile
            and demand.leaf_triangles == profile_tris
            and demand.leaf_fallback_triangles == REFERENCE_LEAF_TRIANGLES
            and detailed + extra_upgrades > 0
        )
        leaf_profile = recipe_profile if can_emit_recipe else "diamond"
        baseline_cost = reference_cost + reference_cost_plus
    leaf_triangles = baseline_cost + extra_cost
    leaf_count = baseline_count + extra_units
    detailed_total = reference_detailed + extra_detailed
    if leaf_profile == "diamond":
        leaf_vertex_total = leaf_count * LEAF_VERTICES
        reference_vertices = baseline_count * LEAF_VERTICES
    else:
        tpl_verts = profile_verts
        leaf_vertex_total = (
            detailed_total * tpl_verts + (leaf_count - detailed_total) * LEAF_VERTICES
        )
        reference_vertices = (
            reference_detailed * tpl_verts
            + (baseline_count - reference_detailed) * LEAF_VERTICES
        )
    leaf_area = crown_leaf_area_cm2(leaf_count, baseline_length, traits.leaf.width_ratio)
    discretionary = max(0, spare)
    vertices = (max(0, int(wood_vertices))
                + leaf_vertex_total
                + sum(entry.vertices for entry in accents))
    return ForgeAllocation(
        lod=lod,
        budget=budget,
        wood=wood,
        structural_sprays=spray_triangles,
        structural_spray_units=spray_units,
        leaf_count=leaf_count,
        leaf_area=leaf_area,
        leaf_triangles=leaf_triangles,
        reference_leaf_count=reference_count,
        reference_leaf_triangles=reference_cost,
        reference_leaf_length_cm=baseline_length,
        leaf_vertices=LEAF_VERTICES,
        detailed_leaf_count=detailed_total,
        accents=tuple(accents),
        reserved_triangles=reserved,
        discretionary_triangles=discretionary,
        estimated_vertex_bytes=vertices * VERTEX_BYTES,
        include_accents=include_accents,
        leaf_profile=leaf_profile,
        leaf_vertex_total=leaf_vertex_total,
        reference_leaf_vertex_count=reference_vertices,
        reference_detailed_leaf_count=reference_detailed,
        extra_detailed_leaf_count=extra_detailed,
        baseline_leaf_count=baseline_count,
    )


def canopy_wood_detail_spare(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int,
    wood_triangles: int,
    wood_vertices: int = 0,
    detail_demand: DetailDemand | None = None,
) -> int:
    """Spare LOD0 triangles available for extra wood rings (#1234).

    Runs the pure planner with reference diamond leaves and no automatic leaf-template
    upgrade, so the trunk builder can spend at most half of the canopy's spare capacity
    on structural rings without touching the protected reference crown or accents.
    """
    if lod != LOD0:
        return 0
    demand = NO_DETAIL_DEMAND if detail_demand is None else detail_demand
    if demand != NO_DETAIL_DEMAND:
        # Explicit #1232 demand owns the spare capacity completely.
        return 0
    return canopy_baseline_plan(
        traits, height_cm, radius_cm, lod=lod,
        wood_triangles=wood_triangles, wood_vertices=wood_vertices,
    ).discretionary_triangles


def canopy_baseline_plan(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int = LOD0,
    wood_triangles: int,
    wood_vertices: int = 0,
) -> ForgeAllocation:
    """Baseline canopy plan with reference diamond leaves and no spare detail.

    The reference coarse crown and the complete baseline seasonal units are fixed
    here.  Optional wood rings must be checked against this plan so they never evict
    the protected blossom/fruit cloud (#1232/#1234).
    """
    return plan_forge_allocation(
        traits, height_cm, radius_cm, lod=lod,
        wood_triangles=wood_triangles, wood_vertices=wood_vertices,
        detail_demand=NO_DETAIL_DEMAND, _auto_leaf_profile=False,
    )


def canopy_crop_wood_budget(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int = LOD0,
) -> int | None:
    """Largest wood triangle cost that still funds the baseline crop plan (#1233-1237).

    A blossom tree's flowers and fruit are planned after its wood.  The broad apple
    scaffold's optional descendants can otherwise consume the seasonal allowance and
    shrink the blossom cloud (FR-3D-FORGE-10).  This bound holds the reference crown,
    the pre-blossom seasonal units (fruit, pods, umbels) and the largest attainable
    crown blossom count before optional wood detail is grown.  ``None`` when the
    species carries no crown blossom cloud or is at LOD2 (where far patches are fixed).
    """
    if lod == LOD2 or traits.flower is None or traits.flower.habit != "crown":
        return None
    flower = traits.flower
    budget = triangle_budget_for_lod(lod)
    reserve = tree_leaf_reserve(traits, lod)
    # The zero-wood baseline gives the maximal reference crown and the pre-blossom
    # seasonal units.  The reference count must stay inside the leaf reserve bound.
    base = plan_forge_allocation(
        traits, height_cm, radius_cm, lod=lod,
        wood_triangles=0, wood_vertices=0,
        detail_demand=NO_DETAIL_DEMAND, _auto_leaf_profile=False,
    )
    reference_count = base.reference_leaf_count
    if reference_count <= 0 or base.reference_leaf_length_cm <= 0.0:
        return None
    reference_cost = base.reference_leaf_triangles
    prior_cost = sum(
        entry.triangles for entry in base.accents if entry.kind != "crown_flowers"
    )
    _, _, _, twig_share = crown_flower_twig_shares(
        traits, flower, lod, wood_present=True, anchors_present=True,
    )
    per_flower = flower_triangles(flower, lod) + int(math.ceil(TWIG_TRIANGLES * twig_share))
    if per_flower <= 0:
        return None
    cap_max = flower_triangle_cap(traits, lod, plant_tris=None)
    affordable_max = max(0, cap_max - FLOWER_BUDGET_RESERVE) // per_flower
    surface = crown_surface_cm2(height_cm, radius_cm, traits.crown.trunk_share)
    wanted = max(
        1,
        int(math.ceil(
            max(float(flower.cover), 0.0) * surface
            / (math.pi * max(float(flower.radius_cm), 1e-6) ** 2)
        )),
    )
    target = min(wanted, affordable_max)
    if target <= 0:
        return None
    is_cloud = bool(traits.flowers_on_wood and traits.archetype == "canopy")
    floor = int(FLOWER_TRIANGLES_FLOOR.get(lod, 0))
    leaf_cap = budget - reserve - reference_cost

    def ceiling_for(count: int) -> int:
        needed = FLOWER_BUDGET_RESERVE + count * per_flower
        # Wood plus the pre-blossom units plus the flower cloud must fit the budget.
        upper = budget - reference_cost - prior_cost - needed
        if upper < 0:
            return -1
        # A non-cloud crown's flower cap also includes its own wood + reference crown.
        if not is_cloud and needed > floor and upper + reference_cost < needed:
            return -1
        return min(upper, leaf_cap)

    best = ceiling_for(target)
    if best < 0:
        # Extra root/collar detail may not be able to afford the theoretical maximum;
        # keep the largest attainable count that still fits both budget constraints.
        low, high = 0, target
        while low < high:
            mid = (low + high + 1) // 2
            if ceiling_for(mid) >= 0:
                low = mid
            else:
                high = mid - 1
        best = ceiling_for(low) if low > 0 else -1
    return int(best) if best >= 0 else None


def canopy_ring_budget(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    *,
    lod: int = LOD0,
    wood_triangles: int,
    wood_vertices: int = 0,
    sides: int = 7,
    detail_demand: DetailDemand | None = None,
) -> int:
    """LOD0 triangle allowance for extra wood rings that protects seasonal units.

    Spends at most half of the baseline spare capacity (``#1234``), and for a canopy
    with baseline seasonal accents caps the ring count at the largest one whose
    pure plan still keeps exactly the same seasonal units and costs as the un-raised
    wood.  The final allocation therefore stays a pure function of the actual wood
    triangle count and the builder never evicts a protected flower/fruit family.
    """
    if lod != LOD0:
        return 0
    demand = NO_DETAIL_DEMAND if detail_demand is None else detail_demand
    if demand != NO_DETAIL_DEMAND:
        # Explicit #1232 demand owns the spare capacity completely.
        return 0
    step = 2 * max(int(sides), 3)
    baseline = canopy_baseline_plan(
        traits, height_cm, radius_cm, lod=lod,
        wood_triangles=wood_triangles, wood_vertices=wood_vertices,
    )
    max_rings = max(0, baseline.discretionary_triangles) // 2 // step
    if max_rings <= 0:
        return 0
    if not baseline.accents:
        return max_rings * step
    low, high = 0, max_rings
    while low < high:
        mid = (low + high + 1) // 2
        candidate = canopy_baseline_plan(
            traits, height_cm, radius_cm, lod=lod,
            wood_triangles=wood_triangles + mid * step,
            wood_vertices=wood_vertices,
        )
        if candidate.accents == baseline.accents:
            low = mid
        else:
            high = mid - 1
    return low * step


__all__ = [
    "AccentAllocation",
    "BulbFlowerLayout",
    "CLOUD_SHELL_SHARE",
    "CLUSTER_CM_PER_RECIPE_RADIUS",
    "CLUSTER_COVER",
    "DetailDemand",
    "FAR_CROP_KEYS",
    "FAR_PATCHES_MAX",
    "FLOWER_BUDGET_RESERVE",
    "FLOWER_BUDGET_SHARE",
    "FLOWER_CLOUD_BUDGET_SHARE",
    "FLOWER_ENLARGE_MAX",
    "FLOWER_PART",
    "FLOWER_SHARE_DEFAULT",
    "FLOWER_SHARE_OF_PLANT",
    "FLOWER_TRIANGLES_FLOOR",
    "FRUIT_PART",
    "ForgeAllocation",
    "NO_DETAIL_DEMAND",
    "PETALS_MAX_LOD0",
    "PETALS_MAX_LOD1",
    "SEASONAL_PARTS",
    "SCULPTED_BULB_SPECIES",
    "SMALL_FLOWER_WEDGE_CM",
    "TUBER_PART",
    "TWIG_TRIANGLES",
    "TWIG_VERTICES",
    "VERTEX_BYTES",
    "blossom_count",
    "bulb_flower_layout",
    "bulb_unit_geometry",
    "sculpted_bulb_kind",
    "cluster_form",
    "cluster_triangles",
    "cluster_vertices",
    "crown_flower_tied_count",
    "crown_flower_twig_shares",
    "canopy_baseline_plan",
    "canopy_crop_wood_budget",
    "canopy_ring_budget",
    "canopy_wood_detail_spare",
    "flower_lod_form",
    "flower_triangle_cap",
    "flower_triangles",
    "flower_vertices",
    "fruit_layout",
    "fruit_spec_units",
    "fruit_unit_geometry",
    "has_far_accent_colour",
    "has_far_crop",
    "plan_accent_family",
    "plan_forge_allocation",
    "pod_spec_units",
    "pod_unit_geometry",
    "puff_spec_units",
    "puff_unit_geometry",
    "spheroid_triangle_count",
    "spheroid_vertex_count",
    "tree_base_leaf_length",
    "tree_leaf_reserve",
    "tuber_unit_geometry",
    "umbel_spec_units",
    "umbel_unit_geometry",
    "frustum_triangle_count",
    "frustum_vertex_count",
]
