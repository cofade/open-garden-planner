"""Pure helpers for the Plant Forge shape, shot and live-cost controls (#1230).

The developer tools around the plant forge share a small amount of arithmetic:
mesh summaries, the old diamond leaf layout's base-to-tip chord, silhouette mask
area / holes / extent, and the validators that must fail a missing plant, a
mismatched plan date or a live sweep that never leaves LOD0. They live here with
numpy and the standard library only, so the unit tests can exercise them without
a Qt application, a plan or a GPU.

Nothing here decides whether a mesh looks good: digests only group identical
buffers within one size/seed/LOD comparison, never across different sizes or
seeds, and never stand in for visual review.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

import numpy as np
from numpy.typing import NDArray

#: The old ``micro_leaves`` diamond topology: four vertices per leaf (base, side,
#: tip, side) and two triangles ``[0, 1, 2]`` / ``[0, 2, 3]``. The base-to-tip chord
#: is the final distance between vertices 0 and 2 of each four.
DIAMOND_QUAD_LAYOUT = "diamond-quad:v0=base,v2=tip"
DIAMOND_LEAF_QUAD = 4

#: Columns of the cost table exported for #1229. Unknown hardware is a row with
#: ``status == "untested"`` and ``None`` in every measured field.
COST_TABLE_COLUMNS: tuple[str, ...] = (
    "hardware",
    "status",
    "driver",
    "size",
    "wind",
    "ao",
    "cold_creation_p50_ms",
    "cold_creation_p90_ms",
    "warm_lookup_median_ms",
    "edit_p95_ms",
    "presentation_gap_p50_ms",
    "presentation_gap_p95_ms",
    "peak_resident_mesh_bytes",
    "swap_count",
    "note",
)


def _iso_day(value: object) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def mesh_array_bytes(mesh: Any) -> int:
    """Total bytes of the five attribute/index arrays of one ``Mesh``."""
    return int(
        sum(
            int(array.nbytes)
            for array in (mesh.positions, mesh.normals, mesh.colors, mesh.uvs, mesh.indices)
        )
    )


def parts_summary(parts: Sequence[Any]) -> dict[str, Any]:
    """Per-part vertex/triangle counts, bytes and the summed mesh bytes."""
    rows: list[dict[str, Any]] = []
    total_v = total_t = total_bytes = 0
    for part in parts:
        mesh = part.mesh
        vertices = int(mesh.vertex_count)
        triangles = int(mesh.triangle_count)
        nbytes = mesh_array_bytes(mesh)
        rows.append(
            {
                "name": str(part.name),
                "vertices": vertices,
                "triangles": triangles,
                "nbytes": nbytes,
            }
        )
        total_v += vertices
        total_t += triangles
        total_bytes += nbytes
    return {
        "parts": rows,
        "vertices": total_v,
        "triangles": total_t,
        "nbytes": total_bytes,
    }


def parts_bounds(parts: Sequence[Any]) -> dict[str, list[float]]:
    """Axis-aligned bounds of every vertex of every part (item-local cm)."""
    positions = [np.asarray(part.mesh.positions, dtype=np.float64) for part in parts]
    nonempty = [p for p in positions if len(p)]
    if not nonempty:
        zero = [0.0, 0.0, 0.0]
        return {"min": zero, "max": zero, "size": zero}
    all_pos = np.concatenate(nonempty, axis=0)
    low = all_pos.min(axis=0)
    high = all_pos.max(axis=0)
    return {
        "min": [round(float(v), 4) for v in low],
        "max": [round(float(v), 4) for v in high],
        "size": [round(float(v), 4) for v in (high - low)],
    }


def _digest(array: NDArray[Any]) -> str:
    contiguous = np.ascontiguousarray(array)
    return hashlib.sha256(contiguous.tobytes()).hexdigest()[:16]


def phases_summary(parts: Sequence[Any]) -> list[dict[str, Any]]:
    """UV.y phase channel summary per part (flutter/bloom/ripening phases)."""
    rows: list[dict[str, Any]] = []
    for part in parts:
        uvs = np.asarray(part.mesh.uvs, dtype=np.float32)
        if uvs.size == 0:
            rows.append(
                {
                    "part": str(part.name),
                    "values": 0,
                    "min": None,
                    "max": None,
                    "digest": None,
                }
            )
            continue
        phase = uvs[:, 1]
        unique = np.unique(phase)
        rows.append(
            {
                "part": str(part.name),
                "values": int(unique.size),
                "min": round(float(phase.min()), 6),
                "max": round(float(phase.max()), 6),
                "digest": _digest(phase),
            }
        )
    return rows


def foliage_position_digest(
    parts: Sequence[Any], *, part_name: str = "foliage"
) -> str | None:
    """First 16 hex digits of SHA-256 over the foliage positions' float32 bytes."""
    for part in parts:
        if part.name == part_name:
            positions = np.ascontiguousarray(part.mesh.positions, dtype=np.float32)
            return _digest(positions)
    return None


def diamond_quad_indices_match(mesh: Any) -> bool:
    """Whether ``mesh`` is exactly the old diamond-leaf index pattern.

    Every four vertices form two triangles ``[0, 1, 2]`` and ``[0, 2, 3]``. A mesh
    with any other topology (blades, fronds, shells, mixed parts) returns False so
    the caller cannot silently treat vertex 0 and 2 of arbitrary groups of four as
    a leaf base and tip.
    """
    count = int(mesh.vertex_count)
    if count == 0 or count % DIAMOND_LEAF_QUAD != 0:
        return False
    leaves = count // DIAMOND_LEAF_QUAD
    if int(mesh.triangle_count) != leaves * 2:
        return False
    indices = np.asarray(mesh.indices, dtype=np.uint32).reshape(-1, 3)
    offsets = (np.arange(leaves, dtype=np.uint32) * DIAMOND_LEAF_QUAD)[:, None, None]
    pattern = np.array([[[0, 1, 2], [0, 2, 3]]], dtype=np.uint32)
    expected = (pattern + offsets).reshape(-1, 3)
    return bool(np.array_equal(indices, expected))


def _chord_stats(chords: NDArray[np.float64], *, layout: str) -> dict[str, Any]:
    if chords.size == 0:
        return {
            "measured": True,
            "layout": layout,
            "count": 0,
            "median_cm": None,
            "min_cm": None,
            "max_cm": None,
            "p90_cm": None,
        }
    ordered = np.sort(chords)
    p90 = float(ordered[int(0.9 * (len(ordered) - 1))])
    return {
        "measured": True,
        "layout": layout,
        "count": int(chords.size),
        "median_cm": round(float(np.median(chords)), 3),
        "min_cm": round(float(ordered[0]), 3),
        "max_cm": round(float(ordered[-1]), 3),
        "p90_cm": round(p90, 3),
    }


def foliage_leaf_chords(
    parts: Sequence[Any],
    *,
    layout: str | None = None,
    landmarks: Mapping[str, tuple[Sequence[int], Sequence[int]]] | None = None,
    part_name: str = "foliage",
) -> dict[str, Any]:
    """Final base-to-tip leaf chords of the foliage part.

    The old diamond path requires the explicit ``DIAMOND_QUAD_LAYOUT`` declaration
    and a mesh whose index buffer is exactly that emitter's quad pattern; vertices
    0 and 2 of each four are base and tip. Any other topology must provide
    emitter-owned landmarks: ``landmarks[part_name] = (base_indices, tip_indices)``.
    Without either an explicit layout or landmarks this raises ``ValueError``.
    """
    part = next((p for p in parts if p.name == part_name), None)
    if part is None:
        raise ValueError(f"no {part_name!r} part to measure leaf chords")
    positions = np.asarray(part.mesh.positions, dtype=np.float64)
    if landmarks is not None:
        if part_name not in landmarks:
            raise ValueError(
                f"landmarks have no entry for part {part_name!r}; "
                "require an explicit layout or emitter-provided landmarks"
            )
        base_indices, tip_indices = landmarks[part_name]
        base = np.asarray(base_indices, dtype=np.int64).reshape(-1)
        tip = np.asarray(tip_indices, dtype=np.int64).reshape(-1)
        if base.shape != tip.shape or base.size == 0:
            raise ValueError("leaf landmarks need equal, non-empty base and tip index lists")
        if base.min() < 0 or tip.min() < 0 or base.max() >= len(positions) or tip.max() >= len(positions):
            raise ValueError("leaf landmark index is outside the foliage vertices")
        chords = np.linalg.norm(positions[tip] - positions[base], axis=1)
        return _chord_stats(chords, layout="emitter-landmarks")
    if layout != DIAMOND_QUAD_LAYOUT:
        raise ValueError(
            "foliage topology requires an explicit layout or emitter-provided landmarks "
            f"(expected {DIAMOND_QUAD_LAYOUT!r}, got {layout!r})"
        )
    if not diamond_quad_indices_match(part.mesh):
        raise ValueError(
            "foliage mesh is not the old diamond quad topology; "
            "require an explicit layout or emitter-provided landmarks"
        )
    quads = positions.reshape(-1, DIAMOND_LEAF_QUAD, 3)
    chords = np.linalg.norm(quads[:, 2] - quads[:, 0], axis=1)
    return _chord_stats(chords, layout=DIAMOND_QUAD_LAYOUT)


def _flood_false(
    false_mask: NDArray[np.bool_],
    visited: NDArray[np.bool_],
    seeds: Sequence[int],
) -> None:
    height, width = false_mask.shape
    flat_false = false_mask.reshape(-1)
    flat_visited = visited.reshape(-1)
    stack = list(seeds)
    while stack:
        index = stack.pop()
        y, x = divmod(index, width)
        if y > 0:
            n = index - width
            if flat_false[n] and not flat_visited[n]:
                flat_visited[n] = True
                stack.append(n)
        if y + 1 < height:
            n = index + width
            if flat_false[n] and not flat_visited[n]:
                flat_visited[n] = True
                stack.append(n)
        if x > 0:
            n = index - 1
            if flat_false[n] and not flat_visited[n]:
                flat_visited[n] = True
                stack.append(n)
        if x + 1 < width:
            n = index + 1
            if flat_false[n] and not flat_visited[n]:
                flat_visited[n] = True
                stack.append(n)


def mask_metrics(mask: Any) -> dict[str, Any]:
    """Boolean silhouette mask area (px), number of inner holes and extent.

    ``holes`` counts enclosed False components (four-connected) not reachable from
    the image border. An empty mask has area 0, no holes and ``extent`` None.
    """
    boolean = np.asarray(mask, dtype=bool)
    if boolean.ndim != 2:
        raise ValueError(f"mask must be 2-D, got shape {boolean.shape}")
    height, width = boolean.shape
    area = int(boolean.sum())
    if area == 0:
        return {"area_px": 0, "holes": 0, "extent": None}
    ys, xs = np.nonzero(boolean)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    extent = {
        "x_min": x0,
        "y_min": y0,
        "x_max": x1,
        "y_max": y1,
        "width": x1 - x0 + 1,
        "height": y1 - y0 + 1,
    }
    if area == height * width:
        return {"area_px": area, "holes": 0, "extent": extent}

    false_mask = ~boolean
    visited = np.zeros_like(boolean, dtype=bool)
    flat_false = false_mask.reshape(-1)
    flat_visited = visited.reshape(-1)
    border: list[int] = []
    if height == 1 or width == 1:
        for y in range(height):
            for x in range(width):
                index = y * width + x
                if flat_false[index] and not flat_visited[index]:
                    flat_visited[index] = True
                    border.append(index)
    else:
        for x in range(width):
            top = x
            bottom = (height - 1) * width + x
            if flat_false[top] and not flat_visited[top]:
                flat_visited[top] = True
                border.append(top)
            if flat_false[bottom] and not flat_visited[bottom]:
                flat_visited[bottom] = True
                border.append(bottom)
        for y in range(1, height - 1):
            left = y * width
            right = y * width + width - 1
            if flat_false[left] and not flat_visited[left]:
                flat_visited[left] = True
                border.append(left)
            if flat_false[right] and not flat_visited[right]:
                flat_visited[right] = True
                border.append(right)
    _flood_false(false_mask, visited, border)

    holes = 0
    inner = false_mask & ~visited
    for index in np.flatnonzero(inner.reshape(-1)):
        if flat_visited[index]:
            continue
        holes += 1
        flat_visited[index] = True
        _flood_false(false_mask, visited, [int(index)])
    return {"area_px": area, "holes": holes, "extent": extent}


def validate_shot_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    expected_ids: Sequence[str],
    expected_date: str | date | datetime,
    require_forged: bool = True,
) -> None:
    """Fail a shot result set with a missing plant or a mismatched date."""
    expected = {str(item) for item in expected_ids}
    if not expected:
        raise ValueError("shot validation needs at least one expected plant id")
    day = _iso_day(expected_date)
    present = {str(row.get("item_id", "")) for row in rows}
    missing = sorted(expected - present)
    if missing:
        raise ValueError(f"missing plant(s) in shot results: {missing}")
    for row in rows:
        item_id = str(row.get("item_id", ""))
        if item_id not in expected:
            continue
        row_day = row.get("date")
        build_day = row.get("build_date")
        if _iso_day(row_day) != day or _iso_day(build_day) != day:
            raise ValueError(
                f"mismatched date for {item_id}: expected {day}, "
                f"got date={row_day!r} build_date={build_day!r}"
            )
        lod = row.get("actual_lod")
        if isinstance(lod, bool) or lod not in (0, 1, 2):
            raise ValueError(f"{item_id}: missing or invalid actual_lod {lod!r}")
        if require_forged and int(row.get("forged_plants", 0) or 0) <= 0:
            raise ValueError(
                f"missing plant {item_id}: forged_plants={row.get('forged_plants')!r} "
                "(must be nonzero)"
            )
        mask = row.get("mask")
        if not isinstance(mask, Mapping) or int(mask.get("area_px", 0) or 0) <= 0:
            raise ValueError(f"missing plant {item_id}: silhouette mask area is 0")


def validate_live_sweep(
    sweep: Mapping[str, Any],
    *,
    expected_ids: Sequence[str],
    expected_date: str | date | datetime,
    require_lods: Sequence[int] = (0, 1, 2),
) -> None:
    """Fail a live sweep stuck at LOD0, missing a plant or carrying a wrong date."""
    expected = {str(item) for item in expected_ids}
    if not expected:
        raise ValueError("live sweep validation needs at least one expected plant id")
    day = _iso_day(expected_date)
    plant_ids = {str(item) for item in sweep.get("plant_ids", ())}
    missing = sorted(expected - plant_ids)
    if missing:
        raise ValueError(f"missing plant(s) in live sweep: {missing}")
    target_id = str(sweep.get("target_id", ""))
    if target_id not in expected:
        raise ValueError(f"missing plant in live sweep: target_id={target_id!r}")
    sweep_day = sweep.get("date")
    build_day = sweep.get("build_date")
    if _iso_day(sweep_day) != day or _iso_day(build_day) != day:
        raise ValueError(
            f"mismatched date in live sweep: expected {day}, "
            f"got date={sweep_day!r} build_date={build_day!r}"
        )
    steps = list(sweep.get("steps", ()))
    if not steps:
        raise ValueError("live sweep has no steps")
    target_levels: list[int] = []
    for index, step in enumerate(steps):
        levels = step.get("applied_levels")
        if not isinstance(levels, Mapping):
            raise ValueError(f"live sweep step {index} has no applied_levels map")
        missing_at_step = sorted(expected - {str(k) for k in levels})
        if missing_at_step:
            raise ValueError(
                f"missing plant(s) at live sweep step {index}: {missing_at_step}"
            )
        raw_target_lod = step.get("target_lod", levels.get(target_id))
        if isinstance(raw_target_lod, bool) or raw_target_lod not in (0, 1, 2):
            raise ValueError(f"live sweep step {index} has invalid target_lod {raw_target_lod!r}")
        target_levels.append(int(raw_target_lod))
    seen = set(target_levels)
    required = {int(level) for level in require_lods}
    if not required <= seen:
        if seen <= {0}:
            raise ValueError(
                f"live sweep stuck at LOD0: target {target_id!r} applied only LOD0 "
                f"across {len(steps)} steps"
            )
        absent = sorted(required - seen)
        raise ValueError(
            f"live sweep never reached LOD(s) {absent}: target {target_id!r} saw {sorted(seen)}"
        )
    if target_levels[0] != target_levels[-1]:
        raise ValueError(
            f"live sweep did not return to its starting LOD: "
            f"{target_levels[0]} -> {target_levels[-1]}"
        )


def digest_groups_by_comparison(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Group foliage position digests by resolved archetype and one size/seed/LOD.

    A comparison only ever contains rows with identical ``(height_cm, radius_cm,
    seed, lod)`` and the same archetype; rows of different sizes or seeds are never
    compared with each other.
    """
    grouped: dict[tuple[str, float, float, int, int], dict[str, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        digest = row.get("foliage_position_digest")
        if digest is None:
            continue
        key = (
            str(row.get("archetype", "")),
            round(float(row["height_cm"]), 6),
            round(float(row["radius_cm"]), 6),
            int(row["seed"]),
            int(row["lod"]),
        )
        grouped[key][str(digest)].append(str(row.get("recipe", "")))
    result: list[dict[str, Any]] = []
    for key in sorted(grouped):
        archetype, height, radius, seed, lod = key
        digests = grouped[key]
        ordered = {digest: sorted(names) for digest, names in sorted(digests.items())}
        result.append(
            {
                "archetype": archetype,
                "height_cm": height,
                "radius_cm": radius,
                "seed": seed,
                "lod": lod,
                "recipes": sum(len(names) for names in ordered.values()),
                "distinct_foliage_position_digests": len(ordered),
                "digests": ordered,
            }
        )
    return result


def find_digest_comparison(
    comparisons: Sequence[Mapping[str, Any]],
    *,
    archetype: str,
    height_cm: float,
    radius_cm: float,
    seed: int,
    lod: int,
) -> Mapping[str, Any]:
    """One comparison row from ``digest_groups_by_comparison`` (KeyError if absent)."""
    for row in comparisons:
        if (
            row["archetype"] == archetype
            and math.isclose(float(row["height_cm"]), float(height_cm), abs_tol=1e-6)
            and math.isclose(float(row["radius_cm"]), float(radius_cm), abs_tol=1e-6)
            and int(row["seed"]) == int(seed)
            and int(row["lod"]) == int(lod)
        ):
            return row
    raise KeyError((archetype, height_cm, radius_cm, seed, lod))


def measured_cost_row(
    *,
    hardware: str,
    driver: str,
    size: str,
    wind: str,
    ao: str,
    cold_creation_p50_ms: float,
    cold_creation_p90_ms: float,
    warm_lookup_median_ms: float,
    edit_p95_ms: float,
    presentation_gap_p50_ms: float,
    presentation_gap_p95_ms: float,
    peak_resident_mesh_bytes: int,
    swap_count: int,
    note: str = "",
) -> dict[str, Any]:
    """One measured hardware row of the #1229 cost table."""
    return {
        "hardware": hardware,
        "status": "measured",
        "driver": driver,
        "size": size,
        "wind": wind,
        "ao": ao,
        "cold_creation_p50_ms": cold_creation_p50_ms,
        "cold_creation_p90_ms": cold_creation_p90_ms,
        "warm_lookup_median_ms": warm_lookup_median_ms,
        "edit_p95_ms": edit_p95_ms,
        "presentation_gap_p50_ms": presentation_gap_p50_ms,
        "presentation_gap_p95_ms": presentation_gap_p95_ms,
        "peak_resident_mesh_bytes": peak_resident_mesh_bytes,
        "swap_count": swap_count,
        "note": note,
    }


def untested_cost_row(
    hardware: str,
    *,
    driver: str = "unknown",
    size: str = "unknown",
    wind: str = "unknown",
    ao: str = "unknown",
    note: str = "not measured on this hardware",
) -> dict[str, Any]:
    """One explicitly untested hardware row of the #1229 cost table."""
    row: dict[str, Any] = dict.fromkeys(COST_TABLE_COLUMNS)
    row.update(
        {
            "hardware": hardware,
            "status": "untested",
            "driver": driver,
            "size": size,
            "wind": wind,
            "ao": ao,
            "note": note,
        }
    )
    return row
