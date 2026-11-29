"""Level-of-Detail (LOD) budgets and distance thresholds for Plant Forge (Phase 17 L3.1, #387).

Qt-free: standard library only.
"""

from __future__ import annotations

from typing import Final

#: Full-detail close-up model: space-colonisation skeleton + micro-leaves + seasonal accents.
LOD0: Final[int] = 0
#: Medium-distance model: coarsened skeleton + clustered micro-leaves.
LOD1: Final[int] = 1
#: Far-distance model: simplified trunk + low-poly crown shell.
LOD2: Final[int] = 2

LOD_LEVELS: Final[tuple[int, int, int]] = (LOD0, LOD1, LOD2)

#: Per-plant total triangle caps (wood + foliage + accents) per LOD level (L3.1 gate).
LOD0_TRIANGLE_BUDGET: Final[int] = 25_000
LOD1_TRIANGLE_BUDGET: Final[int] = 6_000
LOD2_TRIANGLE_BUDGET: Final[int] = 800

LOD_TRIANGLE_BUDGETS: Final[dict[int, int]] = {
    LOD0: LOD0_TRIANGLE_BUDGET,
    LOD1: LOD1_TRIANGLE_BUDGET,
    LOD2: LOD2_TRIANGLE_BUDGET,
}

#: Camera distance thresholds (cm) for automatic LOD selection.
LOD0_MAX_DISTANCE_CM: Final[float] = 1_800.0
LOD1_MAX_DISTANCE_CM: Final[float] = 4_500.0
#: #971 (3D review of the 3D backlog package): a plant whose flowers stand on its wood
#: (``Traits3D.flowers_on_wood``: the blossom trees, magnolia, forsythia) keeps its full
#: detail this far WHILE IT BLOOMS. At LOD1 its flowers get only the triangles its wood
#: and foliage leave (``accents.attach_accents``), so the blossom cloud became a green
#: crown with ~50 cm discs; the spring garden's own stored orbit passes its trees at
#: 12.4-22.9 m, and at 18 m they swapped twice a loop (cherry at LOD1 for 36 % of it).
BLOSSOM_LOD0_MAX_DISTANCE_CM: Final[float] = 2_400.0
#: The bloom share at which a blossom plant TAKES the blossom reach, and the one below
#: which it GIVES it up (``blossom_reach_held``): a band, so a date scrubbed to and fro
#: over the first days of a bloom does not swap the crown at every crossing (senior
#: review round 2: ``bloom > 0`` fired at 0.7 %, two days before the flowers show).
BLOSSOM_BLOOM_ENTER: Final[float] = 0.15
BLOSSOM_BLOOM_LEAVE: Final[float] = 0.05


def validate_lod(lod: int) -> int:
    """Validate that ``lod`` is one of ``LOD0``, ``LOD1``, ``LOD2``."""
    if lod not in LOD_TRIANGLE_BUDGETS:
        raise ValueError(f"lod must be one of {LOD_LEVELS}, got {lod!r}")
    return lod


def triangle_budget_for_lod(lod: int) -> int:
    """Return the maximum triangle count allowed for ``lod``."""
    validate_lod(lod)
    return LOD_TRIANGLE_BUDGETS[lod]


def select_lod(distance_cm: float, *, lod0_max_cm: float = LOD0_MAX_DISTANCE_CM) -> int:
    """Select ``LOD0``, ``LOD1`` or ``LOD2`` for a plant at ``distance_cm`` from the camera.

    ``lod0_max_cm`` is the plant's own LOD0 reach (``BLOSSOM_LOD0_MAX_DISTANCE_CM`` for
    a blossom tree in bloom); the LOD1 reach is the same for every plant."""
    if distance_cm <= max(float(lod0_max_cm), 0.0):
        return LOD0
    if distance_cm <= LOD1_MAX_DISTANCE_CM:
        return LOD1
    return LOD2


#: #808: the view's camera gives up a plant's finer detail only this share BEYOND the
#: threshold (18 m -> 19.8 m, 45 m -> 49.5 m), so a camera moving to and fro across a
#: threshold does not swap the mesh on every move. One-sided: a plant still takes the
#: finer detail at the nominal threshold, so it is never coarser than ``select_lod``.
LOD_HOLD_BAND: Final[float] = 0.10


def select_lod_held(distance_cm: float, previous: int | None, *,
                    lod0_max_cm: float = LOD0_MAX_DISTANCE_CM) -> int:
    """``select_lod`` with a one-sided hold band (#808, ``LOD_HOLD_BAND``).

    ``previous`` is the detail the same camera chose last time (``None``: none yet). The
    answer lies between ``select_lod(distance_cm)`` (never coarser) and
    ``select_lod(distance_cm / (1 + LOD_HOLD_BAND))`` (finer only within the band): the
    finer ``previous`` is kept while it lies in that range. Idempotent: asked again with
    its own answer, it gives the same answer.
    """
    exact = select_lod(distance_cm, lod0_max_cm=lod0_max_cm)
    if previous is None:
        return exact
    finest_held = select_lod(distance_cm / (1.0 + LOD_HOLD_BAND), lod0_max_cm=lod0_max_cm)
    return min(exact, max(int(previous), finest_held))


def blossom_reach_held(bloom: float, previous: bool | None) -> bool:
    """Whether a blossom plant at ``bloom`` keeps ``BLOSSOM_LOD0_MAX_DISTANCE_CM``.

    It takes the reach at ``BLOSSOM_BLOOM_ENTER`` and gives it up below
    ``BLOSSOM_BLOOM_LEAVE``; between them it keeps ``previous`` (``None``: not yet).
    Idempotent: asked again with its own answer, it gives the same answer."""
    if bloom >= BLOSSOM_BLOOM_ENTER:
        return True
    if bloom < BLOSSOM_BLOOM_LEAVE:
        return False
    return bool(previous)


def lod_skeleton_budget(lod: int, base_attractors: int) -> tuple[int, int, int]:
    """Return ``(max_nodes, attractors, limb_sides)`` for ``lod``."""
    validate_lod(lod)
    if lod == LOD0:
        return (720, max(120, min(base_attractors, 520)), 7)
    if lod == LOD1:
        return (180, max(48, min(base_attractors // 3, 140)), 5)
    return (28, max(16, min(base_attractors // 10, 28)), 4)


__all__ = [
    "BLOSSOM_BLOOM_ENTER",
    "BLOSSOM_BLOOM_LEAVE",
    "BLOSSOM_LOD0_MAX_DISTANCE_CM",
    "LOD0",
    "LOD0_MAX_DISTANCE_CM",
    "LOD0_TRIANGLE_BUDGET",
    "LOD1",
    "LOD1_MAX_DISTANCE_CM",
    "LOD1_TRIANGLE_BUDGET",
    "LOD2",
    "LOD2_TRIANGLE_BUDGET",
    "LOD_HOLD_BAND",
    "LOD_LEVELS",
    "LOD_TRIANGLE_BUDGETS",
    "blossom_reach_held",
    "lod_skeleton_budget",
    "select_lod",
    "select_lod_held",
    "triangle_budget_for_lod",
    "validate_lod",
]

