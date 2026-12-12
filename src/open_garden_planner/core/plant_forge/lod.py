"""Level-of-Detail (LOD) budgets and distance thresholds for Plant Forge (Phase 17 L3.1, #387).

Qt-free: standard library only.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from types import MappingProxyType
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

#: Camera distance floors (cm) for automatic LOD selection: no plant gives up a level
#: closer than this, however small it stands. A taller plant keeps its detail farther
#: (``lod_reaches``): a 30 m palm at the plan's usual orbit distance is half the picture,
#: and LOD2's coarse crown inside it was exactly what the owner saw (#1209 manual test,
#: #1225).
LOD0_MAX_DISTANCE_CM: Final[float] = 1_800.0
LOD1_MAX_DISTANCE_CM: Final[float] = 4_500.0
#: A plant keeps LOD0 while the camera is no farther than this many times its own height
#: (about 114 % of the viewport's height at the workspace camera's 40 deg vertical FOV:
#: the plant overfills the frame), and LOD1 while no farther than 18 times its height
#: (7.6 %). A plant below the floors keeps 18 m / 45 m, so small plants are exactly as
#: before; only a plant large on screen earns the finer mesh farther out (#1209 owner
#: report, #1225). LOD0 is deliberately close: an 8x8 grove of mature palms at a plan's
#: overview is LOD1, not 64 full-detail meshes (the review measured 1.4 M triangles at a
#: 40 % LOD0 reach against 347 k at LOD1).
LOD0_REACH_PLANT_HEIGHTS: Final[float] = 1.2
LOD1_REACH_PLANT_HEIGHTS: Final[float] = 18.0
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


def lod_reaches(
    height_cm: float = 0.0,
    *,
    lod0_max_cm: float = LOD0_MAX_DISTANCE_CM,
    lod1_max_cm: float = LOD1_MAX_DISTANCE_CM,
) -> tuple[float, float]:
    """The ``(LOD0, LOD1)`` camera reaches (cm) of a plant ``height_cm`` tall.

    The floors apply to every plant; a plant taller than ``floor / factor`` keeps the
    level farther, so the switch follows the plant's size on screen rather than the
    camera-metre count alone. A blossom plant passes its own LOD0 floor while it blooms.
    """
    height = max(float(height_cm), 0.0)
    return (
        max(float(lod0_max_cm), LOD0_REACH_PLANT_HEIGHTS * height),
        max(float(lod1_max_cm), LOD1_REACH_PLANT_HEIGHTS * height),
    )


def select_lod(
    distance_cm: float,
    *,
    height_cm: float = 0.0,
    lod0_max_cm: float = LOD0_MAX_DISTANCE_CM,
    lod1_max_cm: float = LOD1_MAX_DISTANCE_CM,
) -> int:
    """Select ``LOD0``, ``LOD1`` or ``LOD2`` for a plant at ``distance_cm`` from the camera.

    ``height_cm`` is the plant's own height: a large plant keeps its finer levels farther
    (``lod_reaches``). ``lod0_max_cm`` is the plant's own LOD0 floor
    (``BLOSSOM_LOD0_MAX_DISTANCE_CM`` for a blossom tree in bloom); ``lod1_max_cm`` is
    the LOD1 floor, the same for every plant."""
    lod0_reach, lod1_reach = lod_reaches(
        height_cm, lod0_max_cm=lod0_max_cm, lod1_max_cm=lod1_max_cm
    )
    if distance_cm <= lod0_reach:
        return LOD0
    if distance_cm <= lod1_reach:
        return LOD1
    return LOD2


#: #808: the view's camera gives up a plant's finer detail only this share BEYOND the
#: threshold (18 m -> 19.8 m, 45 m -> 49.5 m), so a camera moving to and fro across a
#: threshold does not swap the mesh on every move. One-sided: a plant still takes the
#: finer detail at the nominal threshold, so it is never coarser than ``select_lod``.
LOD_HOLD_BAND: Final[float] = 0.10


def select_lod_held(
    distance_cm: float,
    previous: int | None,
    *,
    height_cm: float = 0.0,
    lod0_max_cm: float = LOD0_MAX_DISTANCE_CM,
    lod1_max_cm: float = LOD1_MAX_DISTANCE_CM,
) -> int:
    """``select_lod`` with a one-sided hold band (#808, ``LOD_HOLD_BAND``).

    ``previous`` is the detail the same camera chose last time (``None``: none yet). The
    answer lies between ``select_lod(distance_cm)`` (never coarser) and
    ``select_lod(distance_cm / (1 + LOD_HOLD_BAND))`` (finer only within the band): the
    finer ``previous`` is kept while it lies in that range. Idempotent: asked again with
    its own answer, it gives the same answer.
    """
    exact = select_lod(
        distance_cm, height_cm=height_cm, lod0_max_cm=lod0_max_cm, lod1_max_cm=lod1_max_cm
    )
    if previous is None:
        return exact
    finest_held = select_lod(
        distance_cm / (1.0 + LOD_HOLD_BAND),
        height_cm=height_cm,
        lod0_max_cm=lod0_max_cm,
        lod1_max_cm=lod1_max_cm,
    )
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


def _min_eye_distance(
    eyes: Iterable[Iterable[float]],
    point_xyz: tuple[float, float, float],
) -> float:
    px, py, pz = point_xyz
    best = math.inf
    for eye in eyes:
        ex, ey, ez = eye
        d = math.sqrt((float(ex) - px) ** 2 + (float(ey) - py) ** 2 + (float(ez) - pz) ** 2)
        if d < best:
            best = d
    return best


class LodSelector:
    """Pure, Qt-free per-plant LOD policy state object (#1061, #808, #971).

    Owns the camera LOD hold-band memory, blossom-reach hysteresis memory,
    flight-path exact selection, and agent-eye detail refinement in one place so
    every rule can be unit-tested without spinning up ``ForgeWorker``.
    """

    def __init__(self) -> None:
        #: The hold band per (item, 50 cm height bucket) (#1225 review round 10): a date
        #: tour's grown heights must not overwrite the owner's own date's history.
        self._camera_lod: dict[tuple[str, int], int] = {}
        self._camera_by_item: dict[str, int] = {}
        self._blossom_held: dict[str, bool] = {}

    @staticmethod
    def _camera_bucket(height_cm: float) -> int:
        """A coarse height bucket for the camera memory (50 cm; growth shares it)."""
        return int(max(float(height_cm), 0.0) // 50.0)

    @property
    def camera_lod(self) -> Mapping[str, int]:
        """Read-only view of the last LOD chosen by the view camera per plant."""
        return MappingProxyType(self._camera_by_item)

    def clear(self) -> None:
        """Reset all remembered per-plant LOD and blossom-reach state."""
        self._camera_lod.clear()
        self._camera_by_item.clear()
        self._blossom_held.clear()

    def forget(self, item_id: str) -> None:
        """Drop remembered state for one removed plant."""
        for key in [key for key in self._camera_lod if key[0] == item_id]:
            del self._camera_lod[key]
        self._camera_by_item.pop(item_id, None)
        self._blossom_held.pop(item_id, None)

    def prune(self, active_ids: Collection[str]) -> None:
        """Drop remembered state for every plant no longer in *active_ids*."""
        active = set(active_ids)
        for stale in [key for key in self._camera_lod if key[0] not in active]:
            del self._camera_lod[stale]
        for stale in [key for key in self._camera_by_item if key not in active]:
            del self._camera_by_item[stale]
        for stale in [key for key in self._blossom_held if key not in active]:
            del self._blossom_held[stale]

    def lod0_reach(
        self,
        item_id: str,
        *,
        blossoms_on_wood: bool,
        bloom: float,
        height_cm: float = 0.0,
        update_memory: bool = True,
    ) -> float:
        """How far *item_id* keeps LOD0 for the view camera and agent cameras.

        ``update_memory=False`` reads the bloom band without writing it: a flight's dates
        are not the owner's view (#1225 review round 8)."""
        floor = LOD0_MAX_DISTANCE_CM
        if blossoms_on_wood:
            held = blossom_reach_held(bloom, self._blossom_held.get(item_id))
            if update_memory:
                self._blossom_held[item_id] = held
            if held:
                floor = BLOSSOM_LOD0_MAX_DISTANCE_CM
        return max(floor, LOD0_REACH_PLANT_HEIGHTS * max(float(height_cm), 0.0))

    @staticmethod
    def flight_reach(*, blossoms_on_wood: bool, height_cm: float = 0.0) -> float:
        """Flight reach: blossom reach for every blossom-on-wood plant, bloom or not."""
        floor = BLOSSOM_LOD0_MAX_DISTANCE_CM if blossoms_on_wood else LOD0_MAX_DISTANCE_CM
        return max(floor, LOD0_REACH_PLANT_HEIGHTS * max(float(height_cm), 0.0))

    def select(
        self,
        item_id: str,
        dist_cm: float,
        point_xyz: tuple[float, float, float],
        *,
        blossoms_on_wood: bool,
        bloom: float,
        height_cm: float = 0.0,
        record_camera: bool = True,
        force_lod: int | None = None,
        path_eyes: Iterable[Iterable[float]] | None = None,
        path_point_xyz: tuple[float, float, float] | None = None,
        path_height_cm: float | None = None,
        agent_eyes: Iterable[Iterable[float]] | None = None,
        path_min_dist_cm: float | None = None,
        agent_min_dist_cm: float | None = None,
    ) -> int:
        """Choose the target LOD for *item_id*, updating camera hysteresis memory.

        ``point_xyz``/``height_cm`` are the LIVE plant (the view camera's own memory and an
        agent's eyes). A flight may pass its own pair: ``path_height_cm`` is the tallest
        height over the tour's dates (the reach must cover every date) and
        ``path_point_xyz`` the fallback point. ``path_min_dist_cm`` is preferred: the
        worker computes it by clamping each eye's height into the plant's midpoint span
        (the closest point the plant ever stands to that eye)."""
        if force_lod is not None:
            return force_lod
        reach = self.lod0_reach(
            item_id,
            blossoms_on_wood=blossoms_on_wood,
            bloom=bloom,
            height_cm=height_cm,
            update_memory=record_camera,
        )
        camera_key = (item_id, self._camera_bucket(height_cm))
        camera_lod = select_lod_held(
            dist_cm,
            self._camera_lod.get(camera_key),
            height_cm=height_cm,
            lod0_max_cm=reach,
        )
        if record_camera:
            self._camera_lod[camera_key] = camera_lod
            self._camera_by_item[item_id] = camera_lod
        path_height = height_cm if path_height_cm is None else path_height_cm
        path_point = point_xyz if path_point_xyz is None else path_point_xyz
        if path_min_dist_cm is not None:
            lod = select_lod(
                path_min_dist_cm,
                height_cm=path_height,
                lod0_max_cm=self.flight_reach(
                    blossoms_on_wood=blossoms_on_wood, height_cm=path_height
                ),
            )
        elif path_eyes is not None:
            lod = select_lod(
                _min_eye_distance(path_eyes, path_point),
                height_cm=path_height,
                lod0_max_cm=self.flight_reach(
                    blossoms_on_wood=blossoms_on_wood, height_cm=path_height
                ),
            )
        else:
            lod = camera_lod
        if agent_min_dist_cm is not None:
            lod = min(
                lod,
                select_lod(
                    agent_min_dist_cm, height_cm=height_cm, lod0_max_cm=reach
                ),
            )
        elif agent_eyes is not None:
            lod = min(
                lod,
                select_lod(
                    _min_eye_distance(agent_eyes, point_xyz),
                    height_cm=height_cm,
                    lod0_max_cm=reach,
                ),
            )
        return lod


__all__ = [
    "BLOSSOM_BLOOM_ENTER",
    "BLOSSOM_BLOOM_LEAVE",
    "BLOSSOM_LOD0_MAX_DISTANCE_CM",
    "LOD0",
    "LOD0_MAX_DISTANCE_CM",
    "LOD0_REACH_PLANT_HEIGHTS",
    "LOD0_TRIANGLE_BUDGET",
    "LOD1",
    "LOD1_MAX_DISTANCE_CM",
    "LOD1_REACH_PLANT_HEIGHTS",
    "LOD1_TRIANGLE_BUDGET",
    "LOD2",
    "LOD2_TRIANGLE_BUDGET",
    "LOD_HOLD_BAND",
    "LOD_LEVELS",
    "LOD_TRIANGLE_BUDGETS",
    "LodSelector",
    "blossom_reach_held",
    "lod_reaches",
    "lod_skeleton_budget",
    "select_lod",
    "select_lod_held",
    "triangle_budget_for_lod",
    "validate_lod",
]
