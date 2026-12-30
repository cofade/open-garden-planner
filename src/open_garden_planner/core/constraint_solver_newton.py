"""Newton-Raphson refinement for the constraint solver.

The primary ``solve_anchored`` routine in :mod:`constraints` uses Gauss-Seidel
relaxation — each constraint is resolved by a 1D projection along its own
direction.  That works for isolated constraints but fails for coupled systems
where the same free variable appears in multiple constraints with independent
geometric directions.  The canonical failure case is two EDGE_LENGTH
constraints sharing a vertex: the feasible position for the shared vertex is
the intersection of two circles, which cannot be reached by alternating 1D
projections.

This module runs AFTER Gauss-Seidel as a refinement step.  It treats the free
item translations, free vertex positions, and (when rotation is unlocked, #1317)
free item rotation deltas as a single variable vector ``x``, builds a residual
vector ``F(x)`` from the constraints, and performs damped Newton-Raphson steps
on ``J · Δx = −F`` (solved via ``numpy.linalg.lstsq`` so rank-deficient systems
yield a minimum-norm step) with Armijo backtracking.  The Jacobian is computed
numerically by central differences.

Every constraint type except FIXED contributes a residual: PARALLEL,
PERPENDICULAR, EQUAL and ANGLE use the same definitions and scales as
``core.constraints.constraint_scalar_residual`` and the Constraints panel.
Rotation-aware anchors rotate their entry offset around the item's canonical
pivot by the item's rotation delta, matching Qt's item transform.

See ``docs/08-crosscutting-concepts/README.md`` §8.12 and ADR-012 for the
architectural rationale.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from uuid import UUID

import numpy as np

from open_garden_planner.core.constraints import (
    ANGLE_RESIDUAL_SCALE,
    AnchorRef,
    Constraint,
    angle_error_radians,
    orientation_error_radians,
)
from open_garden_planner.core.measure_snapper import EDGE_ANCHOR_TYPES, AnchorType

_VERTEX_TYPES = {AnchorType.CORNER, AnchorType.ENDPOINT}

# Central-difference step for the numerical Jacobian (scene units = cm).
# Small enough for 2nd-order accuracy, large enough to keep rounding noise
# well below the cm-scale tolerances the planner cares about.
_JACOBIAN_H = 1e-3


def two_circle_intersection(
    c1: tuple[float, float],
    r1: float,
    c2: tuple[float, float],
    r2: float,
    seed: tuple[float, float],
) -> tuple[float, float] | None:
    """Closed-form intersection of two circles; returns the root nearest ``seed``.

    Returns ``None`` if the circles don't intersect (too far apart or one
    contains the other with no touch).  Tangent circles return their single
    contact point.
    """
    dx = c2[0] - c1[0]
    dy = c2[1] - c1[1]
    d = math.sqrt(dx * dx + dy * dy)
    if d < 1e-9:
        return None
    if d > r1 + r2 + 1e-9 or d + min(r1, r2) + 1e-9 < max(r1, r2):
        return None
    a = (r1 * r1 - r2 * r2 + d * d) / (2.0 * d)
    h_sq = r1 * r1 - a * a
    h = math.sqrt(h_sq) if h_sq > 0.0 else 0.0
    mx = c1[0] + a * dx / d
    my = c1[1] + a * dy / d
    if h < 1e-9:
        return (mx, my)
    ox = -dy * h / d
    oy = dx * h / d
    root1 = (mx + ox, my + oy)
    root2 = (mx - ox, my - oy)
    d1 = (root1[0] - seed[0]) ** 2 + (root1[1] - seed[1]) ** 2
    d2 = (root2[0] - seed[0]) ** 2 + (root2[1] - seed[1]) ** 2
    return root1 if d1 <= d2 else root2


def newton_refine(
    positions: dict[UUID, list[float]],
    vertex_pos: dict[tuple[UUID, int], list[float]],
    anchor_offsets: dict[tuple[UUID, AnchorType, int], tuple[float, float]],
    deformable_items: set[UUID],
    deformable_vkeys: dict[UUID, list[tuple[UUID, int]]],
    constraints: list[Constraint],
    pinned_items: set[UUID],
    max_iter: int = 25,
    tol: float = 0.1,
    *,
    rotation_pivots: Mapping[UUID, tuple[float, float]] | None = None,
    rotations: dict[UUID, float] | None = None,
    rotation_items: set[UUID] | frozenset[UUID] | None = None,
    anchor_edge_endpoints: Mapping[
        tuple[UUID, AnchorType, int],
        tuple[tuple[AnchorType, int], tuple[AnchorType, int]],
    ]
    | None = None,
    anchor_sizes: Mapping[tuple[UUID, AnchorType, int], float] | None = None,
) -> tuple[bool, float]:
    """Refine ``positions``, ``vertex_pos`` and ``rotations`` by damped Newton-Raphson.

    Mutates ``positions``, ``vertex_pos`` and ``rotations`` in place.  Returns
    ``(converged, max_residual)`` after the final step.

    The input state is expected to be warm-started by Gauss-Seidel relaxation;
    Newton converges quickly near the feasible set but can diverge from a poor
    initial guess.

    Keyword arguments (all optional, #1317) extend the variable layout for
    rotation-aware rigid items without changing direct Newton callers:

    * ``rotation_pivots``: local pivot per item; an item without a pivot never
      gets a rotation variable even when listed in ``rotation_items``.
    * ``rotations``: mutable ``{item_id: total delta degrees}``; read as the
      initial rotation delta and written back after the solve.
    * ``rotation_items``: free rigid items allowed to rotate.  Empty/None keeps
      the historical vertex-and-translation-only layout.
    * ``anchor_edge_endpoints``: edge-anchor endpoint map used for orientation
      and EQUAL residuals and rotated edge midpoints.
    * ``anchor_sizes``: fallback EQUAL size (circle radius) where no endpoints
      exist.
    """
    from open_garden_planner.core.constraints import ConstraintType

    pivots: Mapping[UUID, tuple[float, float]] = rotation_pivots or {}
    rotations = {} if rotations is None else rotations
    rotation_set = set(rotation_items or ())
    edge_endpoints = anchor_edge_endpoints or {}
    sizes = anchor_sizes or {}

    # ── Variable layout ────────────────────────────────────────────────────
    # Each free rigid item contributes a 2-DOF translation (plus an optional
    # 1-DOF rotation delta in degrees when rotation is unlocked).
    # Each free deformable vertex contributes a 2-DOF vertex-position variable.
    # For deformable items per-vertex variables only — the rigid
    # ``positions[uid]`` slot is not exposed, mirroring ``solve_anchored``.
    col_index: dict[tuple[str, UUID, int], int] = {}
    n_vars = 0
    for uid in positions:
        if uid in pinned_items:
            continue
        if uid in deformable_items:
            for vk in deformable_vkeys.get(uid, []):
                key = ("vertex", vk[0], vk[1])
                if key in col_index:
                    continue
                col_index[key] = n_vars
                n_vars += 2
        else:
            col_index[("item", uid, 0)] = n_vars
            n_vars += 2
            if uid in rotation_set and uid in pivots:
                col_index[("rot", uid, 0)] = n_vars
                n_vars += 1

    # ── Constraint filter ──────────────────────────────────────────────────
    # FIXED is enforced by the pre-pass; every other type (ANGLE, PARALLEL,
    # PERPENDICULAR and EQUAL included) contributes its own residual.
    active: list[Constraint] = [
        c for c in constraints if c.constraint_type != ConstraintType.FIXED
    ]
    if not active:
        return True, 0.0

    # ── State accessors ────────────────────────────────────────────────────
    def read_x() -> np.ndarray:
        x = np.zeros(n_vars)
        for key, col in col_index.items():
            kind, uid, idx = key
            if kind == "item":
                p = positions[uid]
                x[col] = p[0]
                x[col + 1] = p[1]
            elif kind == "vertex":
                p = vertex_pos[(uid, idx)]
                x[col] = p[0]
                x[col + 1] = p[1]
            else:
                x[col] = float(rotations.get(uid, 0.0))
        return x

    def write_x(x: np.ndarray) -> None:
        for key, col in col_index.items():
            kind, uid, idx = key
            if kind == "item":
                p = positions[uid]
                p[0] = float(x[col])
                p[1] = float(x[col + 1])
            elif kind == "vertex":
                p = vertex_pos[(uid, idx)]
                p[0] = float(x[col])
                p[1] = float(x[col + 1])
            else:
                rotations[uid] = float(x[col])

    def item_position(x: np.ndarray, item_id: UUID) -> tuple[float, float]:
        col = col_index.get(("item", item_id, 0))
        if col is not None:
            return float(x[col]), float(x[col + 1])
        p = positions.get(item_id)
        if p is not None:
            return float(p[0]), float(p[1])
        return 0.0, 0.0

    def rotation_delta(x: np.ndarray, item_id: UUID) -> float:
        col = col_index.get(("rot", item_id, 0))
        if col is not None:
            return float(x[col])
        if item_id in rotation_set:
            return float(rotations.get(item_id, 0.0))
        return 0.0

    def rotated_offset(
        item_id: UUID, off: tuple[float, float], delta_deg: float
    ) -> tuple[float, float]:
        if abs(delta_deg) < 1e-12 or item_id not in pivots:
            return off
        ox, oy = pivots[item_id]
        angle = math.radians(delta_deg)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        vx, vy = off[0] - ox, off[1] - oy
        return (
            ox + cos_a * vx - sin_a * vy,
            oy + sin_a * vx + cos_a * vy,
        )

    def anchor_xy(
        x: np.ndarray, item_id: UUID, anchor: AnchorRef
    ) -> tuple[float, float]:
        if (
            item_id in deformable_items
            and anchor.anchor_type in _VERTEX_TYPES
            and ("vertex", item_id, anchor.anchor_index) in col_index
        ):
            idx = col_index[("vertex", item_id, anchor.anchor_index)]
            return float(x[idx]), float(x[idx + 1])
        key = (item_id, anchor.anchor_type, anchor.anchor_index)
        if (
            item_id in deformable_items
            and anchor.anchor_type in EDGE_ANCHOR_TYPES
            and key in edge_endpoints
        ):
            (t1, i1), (t2, i2) = edge_endpoints[key]
            p1 = anchor_xy(x, item_id, AnchorRef(item_id, t1, i1))
            p2 = anchor_xy(x, item_id, AnchorRef(item_id, t2, i2))
            return ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
        off = anchor_offsets.get(key, (0.0, 0.0))
        delta_deg = rotation_delta(x, item_id)
        off = rotated_offset(item_id, off, delta_deg)
        px, py = item_position(x, item_id)
        return px + off[0], py + off[1]

    def edge_angle_xy(x: np.ndarray, item_id: UUID, anchor: AnchorRef) -> float | None:
        key = (item_id, anchor.anchor_type, anchor.anchor_index)
        ends = edge_endpoints.get(key)
        if ends is None:
            return None
        (t1, i1), (t2, i2) = ends
        p1 = anchor_xy(x, item_id, AnchorRef(item_id, t1, i1))
        p2 = anchor_xy(x, item_id, AnchorRef(item_id, t2, i2))
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        if math.hypot(dx, dy) < 1e-9:
            return None
        return math.atan2(dy, dx)

    def anchor_size_xy(x: np.ndarray, item_id: UUID, anchor: AnchorRef) -> float | None:
        key = (item_id, anchor.anchor_type, anchor.anchor_index)
        ends = edge_endpoints.get(key)
        if ends is not None:
            (t1, i1), (t2, i2) = ends
            p1 = anchor_xy(x, item_id, AnchorRef(item_id, t1, i1))
            p2 = anchor_xy(x, item_id, AnchorRef(item_id, t2, i2))
            return math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if key in sizes:
            return float(sizes[key])
        return None

    def eval_residuals(x: np.ndarray) -> np.ndarray:
        F: list[float] = []
        for c in active:
            ct = c.constraint_type
            ax, ay = anchor_xy(x, c.anchor_a.item_id, c.anchor_a)
            bx, by = anchor_xy(x, c.anchor_b.item_id, c.anchor_b)

            if ct in (ConstraintType.EDGE_LENGTH, ConstraintType.DISTANCE):
                F.append(
                    math.sqrt((ax - bx) ** 2 + (ay - by) ** 2) - c.target_distance
                )
            elif ct == ConstraintType.HORIZONTAL:
                F.append(ay - by)
            elif ct == ConstraintType.VERTICAL:
                F.append(ax - bx)
            elif ct == ConstraintType.HORIZONTAL_DISTANCE:
                current = bx - ax
                sign = 1.0 if current >= 0.0 else -1.0
                F.append(current - sign * c.target_distance)
            elif ct == ConstraintType.VERTICAL_DISTANCE:
                current = by - ay
                sign = 1.0 if current >= 0.0 else -1.0
                F.append(current - sign * c.target_distance)
            elif ct == ConstraintType.COINCIDENT:
                F.append(ax - bx)
                F.append(ay - by)
            elif ct == ConstraintType.SYMMETRY_HORIZONTAL:
                axis_y = c.target_distance
                F.append(bx - ax)
                F.append(ay + by - 2.0 * axis_y)
            elif ct == ConstraintType.SYMMETRY_VERTICAL:
                axis_x = c.target_distance
                F.append(by - ay)
                F.append(ax + bx - 2.0 * axis_x)
            elif ct == ConstraintType.POINT_ON_EDGE:
                if c.anchor_c is None:
                    F.append(0.0)
                    continue
                cx, cy = anchor_xy(x, c.anchor_c.item_id, c.anchor_c)
                edx, edy = cx - bx, cy - by
                edge_sq = edx * edx + edy * edy
                if edge_sq < 1e-12:
                    F.append(0.0)
                    continue
                cross = (ax - bx) * edy - (ay - by) * edx
                F.append(cross / math.sqrt(edge_sq))
            elif ct == ConstraintType.POINT_ON_CIRCLE:
                F.append(
                    math.sqrt((ax - bx) ** 2 + (ay - by) ** 2) - c.target_distance
                )
            elif ct == ConstraintType.TANGENT:
                # Tangent at the contact: the edge (anchor_a→anchor_c) is
                # perpendicular to the radius (anchor_b−anchor_a), i.e. the
                # projection of the radius onto the edge is zero. Paired with
                # POINT_ON_CIRCLE (which pins the radial distance) this is
                # non-degenerate: this residual's gradient is along the edge,
                # orthogonal to POINT_ON_CIRCLE's radial gradient. target is
                # unused (stored only for display).
                if c.anchor_c is None:
                    F.append(0.0)
                    continue
                cx, cy = anchor_xy(x, c.anchor_c.item_id, c.anchor_c)
                edx, edy = cx - ax, cy - ay  # edge = anchor_c − anchor_a
                edge_len = math.sqrt(edx * edx + edy * edy)
                if edge_len < 1e-6:
                    F.append(0.0)
                    continue
                # radius·edge / |edge|  (== 0 when edge ⟂ radius)
                F.append(((bx - ax) * edx + (by - ay) * edy) / edge_len)
            elif ct == ConstraintType.ANGLE:
                if c.anchor_c is None:
                    F.append(0.0)
                    continue
                cx, cy = anchor_xy(x, c.anchor_c.item_id, c.anchor_c)
                error = angle_error_radians(
                    ax - bx, ay - by, cx - bx, cy - by, c.target_distance
                )
                # Fixed scale matching solve_anchored / constraint_scalar_residual
                # (#1127): scaling by ray length let Newton shrink a ray to ~0.
                F.append(
                    1e6 if error is None else error * ANGLE_RESIDUAL_SCALE
                )
            elif ct in (ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR):
                angle_a = edge_angle_xy(x, c.anchor_a.item_id, c.anchor_a)
                angle_b = edge_angle_xy(x, c.anchor_b.item_id, c.anchor_b)
                if angle_a is None or angle_b is None:
                    F.append(0.0)
                    continue
                F.append(
                    orientation_error_radians(ct, angle_a, angle_b)
                    * ANGLE_RESIDUAL_SCALE
                )
            elif ct == ConstraintType.EQUAL:
                size_a = anchor_size_xy(x, c.anchor_a.item_id, c.anchor_a)
                size_b = anchor_size_xy(x, c.anchor_b.item_id, c.anchor_b)
                if size_a is None or size_b is None:
                    F.append(0.0)
                    continue
                F.append(size_a - size_b)
            # Unhandled types contribute no residual.
        return np.asarray(F, dtype=float)

    # ── Main Newton loop ───────────────────────────────────────────────────
    x = read_x()
    F = eval_residuals(x)
    max_err = float(np.max(np.abs(F))) if F.size > 0 else 0.0
    # No movable variables does not make pinned constraints feasible (#457).
    # Evaluate the actual residual before returning it to the full-graph solver.
    if n_vars == 0:
        write_x(x)
        return max_err <= tol, max_err
    if max_err <= tol:
        # Write back even on the no-op path so callers always observe a
        # consistent (positions, vertex_pos, rotations) — guards live-drag
        # callers against tolerance-band slack regressions.
        write_x(x)
        return True, max_err

    n = x.size
    for _iteration in range(max_iter):
        # Numerical Jacobian (central differences).
        m = F.size
        jac = np.zeros((m, n))
        for j in range(n):
            saved = x[j]
            x[j] = saved + _JACOBIAN_H
            f_plus = eval_residuals(x)
            x[j] = saved - _JACOBIAN_H
            f_minus = eval_residuals(x)
            x[j] = saved
            jac[:, j] = (f_plus - f_minus) / (2.0 * _JACOBIAN_H)

        # Least-squares step (handles rank-deficient / over-determined systems).
        # A finite-difference Jacobian of dependent constraints (two POE on the
        # same line share one translation row) has a mathematically zero singular
        # value that numerical noise lifts slightly above the default threshold;
        # inverting that noise took a 1e13 cm step along the null direction
        # (#1317). rcond=1e-8 drops such noise directions.
        dx, *_ = np.linalg.lstsq(jac, -F, rcond=1e-8)

        # Armijo backtracking: accept the shortest step that strictly reduces max|F|.
        alpha = 1.0
        accepted = False
        for _ in range(15):
            x_trial = x + alpha * dx
            F_trial = eval_residuals(x_trial)
            err_trial = (
                float(np.max(np.abs(F_trial))) if F_trial.size > 0 else 0.0
            )
            if err_trial < max_err - 1e-9:
                x = x_trial
                F = F_trial
                max_err = err_trial
                accepted = True
                break
            alpha *= 0.5
        if not accepted:
            break
        if max_err <= tol:
            break

    write_x(x)
    return max_err <= tol, max_err
