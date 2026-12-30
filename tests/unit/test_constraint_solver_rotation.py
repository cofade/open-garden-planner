"""Rigid-pose (translation + rotation) constraint solving (#1317).

The solver core is Qt-free; these tests drive ``solve_anchored`` with explicit
metadata (pivots, edge endpoints, sizes) and verify Qt convention on real items
for the any-angle rotation cases.
"""

from __future__ import annotations

import math
from uuid import uuid4

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.constraints import (
    ANGLE_RESIDUAL_SCALE,
    AnchorRef,
    Constraint,
    ConstraintGraph,
    ConstraintType,
    angle_error_radians,
    constraint_scalar_residual,
    orientation_error_radians,
)
from open_garden_planner.core.measure_snapper import (
    AnchorType,
    anchor_offset_table,
    constraint_solver_metadata,
    get_anchor_points,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem
from open_garden_planner.ui.constraint_presentation import (
    constraint_residual,
    constraint_satisfied,
)

# --------------------------------------------------------------------------- helpers


def _rect_corner_offsets(
    uid, width: float, height: float
) -> dict[tuple, tuple[float, float]]:
    """Clockwise corners in pure-solver order: (0,0), (w,0), (w,h), (0,h)."""
    return {
        (uid, AnchorType.CORNER, 0): (0.0, 0.0),
        (uid, AnchorType.CORNER, 1): (width, 0.0),
        (uid, AnchorType.CORNER, 2): (width, height),
        (uid, AnchorType.CORNER, 3): (0.0, height),
    }


def _rotate_offset(
    offset: tuple[float, float], pivot: tuple[float, float], degrees: float
) -> tuple[float, float]:
    angle = math.radians(degrees)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    vx, vy = offset[0] - pivot[0], offset[1] - pivot[1]
    return (
        pivot[0] + cos_a * vx - sin_a * vy,
        pivot[1] + sin_a * vx + cos_a * vy,
    )


def _apply_pose(
    positions: dict,
    offsets: dict,
    result,
    pivots: dict,
) -> dict[tuple, tuple[float, float]]:
    """Scene anchor positions after applying the solver's translation and rotation."""
    final: dict[tuple, tuple[float, float]] = {}
    for key, off in offsets.items():
        uid = key[0]
        dx, dy = result.item_deltas.get(uid, (0.0, 0.0))
        deg = result.item_rotation_deltas.get(uid, 0.0)
        if abs(deg) > 1e-12 and uid in pivots:
            off = _rotate_offset(off, pivots[uid], deg)
        base = positions[uid]
        final[key] = (base[0] + dx + off[0], base[1] + dy + off[1])
    return final


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _line_distance(
    point: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    ex, ey = b[0] - a[0], b[1] - a[1]
    length = math.hypot(ex, ey)
    assert length > 1e-9
    return abs(ex * (point[1] - a[1]) - ey * (point[0] - a[0])) / length


def _edge_angle(
    final: dict[tuple, tuple[float, float]],
    uid,
    content_a: tuple[AnchorType, int],
    content_b: tuple[AnchorType, int],
) -> float:
    p1 = final[(uid, content_a[0], content_a[1])]
    p2 = final[(uid, content_b[0], content_b[1])]
    return math.atan2(p2[1] - p1[1], p2[0] - p1[0])


def _angled_line_difference(a: float, b: float, offset: float = 0.0) -> float:
    diff = (a - b - offset) % math.pi
    return min(diff, math.pi - diff)


def _two_poe_graph(
    g, h, *, extra_parallel: bool = False, order: str = "poe_first"
) -> ConstraintGraph:
    graph = ConstraintGraph()
    refs_b = AnchorRef(h, AnchorType.CORNER, 0)
    refs_c = AnchorRef(h, AnchorType.CORNER, 1)

    def add_poe(index: int) -> None:
        graph.add_constraint(
            AnchorRef(g, AnchorType.CORNER, index),
            refs_b,
            0.0,
            constraint_type=ConstraintType.POINT_ON_EDGE,
            anchor_c=refs_c,
        )

    parallel = lambda: graph.add_constraint(  # noqa: E731
        AnchorRef(g, AnchorType.EDGE_TOP, 0),
        AnchorRef(h, AnchorType.EDGE_TOP, 0),
        0.0,
        constraint_type=ConstraintType.PARALLEL,
    )

    if extra_parallel and order == "parallel_first":
        parallel()
        add_poe(0)
        add_poe(1)
    else:
        add_poe(0)
        add_poe(1)
        if extra_parallel:
            parallel()
    return graph


def _house_offsets(h, *, slanted: bool = True) -> dict[tuple, tuple[float, float]]:
    end = (400.0, 1300.0) if slanted else (400.0, 1000.0)
    return {
        (h, AnchorType.CORNER, 0): (0.0, 1000.0),
        (h, AnchorType.CORNER, 1): end,
    }


def _two_poe_metadata(g, h, *, slanted: bool = True) -> dict:
    return {
        "rotation_pivots": {g: (150.0, 100.0), h: (200.0, 150.0)},
        "anchor_edge_endpoints": {
            (h, AnchorType.EDGE_TOP, 0): (
                (AnchorType.CORNER, 0),
                (AnchorType.CORNER, 1),
            ),
            (g, AnchorType.EDGE_TOP, 0): (
                (AnchorType.CORNER, 0),
                (AnchorType.CORNER, 1),
            ),
        },
    }


# --------------------------------------------------------------------------- rigid solver


class TestRigidRotationSolving:
    def test_two_point_on_edge_constraints_rotate_a_rigid_item(self, qtbot) -> None:
        g, h = uuid4(), uuid4()
        offsets = {**_rect_corner_offsets(g, 300.0, 200.0), **_house_offsets(h)}
        positions = {g: (500.0, 400.0), h: (0.0, 0.0)}
        graph = _two_poe_graph(g, h)
        meta = _two_poe_metadata(g, h)

        result = graph.solve_anchored(
            positions, offsets, pinned_items={h}, tolerance=0.01,
            max_iterations=30, **meta,
        )

        assert result.converged
        assert result.max_error <= 0.01
        assert g in result.item_rotation_deltas
        assert abs(result.item_rotation_deltas[g]) > 1.0
        assert h not in result.item_rotation_deltas
        assert result.vertex_deltas == {}
        dx, dy = result.item_deltas.get(g, (0.0, 0.0))
        assert math.hypot(dx, dy) < 1500.0
        assert abs(result.item_rotation_deltas[g]) < 180.0

        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        house_a = final[(h, AnchorType.CORNER, 0)]
        house_b = final[(h, AnchorType.CORNER, 1)]
        for index in (0, 1, 2, 3):
            point = final[(g, AnchorType.CORNER, index)]
            if index in (0, 1):
                assert _line_distance(point, house_a, house_b) == pytest.approx(
                    0.0, abs=0.02
                )
        # Rigid: every pairwise corner distance is preserved.
        for i in range(4):
            for j in range(i + 1, 4):
                before = _distance(offsets[(g, AnchorType.CORNER, i)],
                                   offsets[(g, AnchorType.CORNER, j)])
                after = _distance(final[(g, AnchorType.CORNER, i)],
                                  final[(g, AnchorType.CORNER, j)])
                assert after == pytest.approx(before, abs=1e-6)

    @pytest.mark.parametrize(
        ("extra_parallel", "order"),
        [(True, "poe_first"), (True, "parallel_first"), (False, "poe_first")],
    )
    def test_point_on_edge_and_parallel_are_jointly_satisfiable(
        self, qtbot, extra_parallel: bool, order: str
    ) -> None:
        g, h = uuid4(), uuid4()
        offsets = {**_rect_corner_offsets(g, 300.0, 200.0), **_house_offsets(h)}
        positions = {g: (500.0, 400.0), h: (0.0, 0.0)}
        graph = _two_poe_graph(g, h, extra_parallel=extra_parallel, order=order)
        meta = _two_poe_metadata(g, h)

        result = graph.solve_anchored(
            positions, offsets, pinned_items={h}, tolerance=0.01,
            max_iterations=30, **meta,
        )

        assert result.converged
        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        house_a = final[(h, AnchorType.CORNER, 0)]
        house_b = final[(h, AnchorType.CORNER, 1)]
        for index in (0, 1):
            point = final[(g, AnchorType.CORNER, index)]
            assert _line_distance(point, house_a, house_b) == pytest.approx(
                0.0, abs=0.02
            )
        if extra_parallel:
            g_top = _edge_angle(
                final, g, (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
            )
            h_top = _edge_angle(
                final, h, (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
            )
            assert _angled_line_difference(g_top, h_top) == pytest.approx(
                0.0, abs=0.001
            )
        for i in range(4):
            for j in range(i + 1, 4):
                before = _distance(offsets[(g, AnchorType.CORNER, i)],
                                   offsets[(g, AnchorType.CORNER, j)])
                after = _distance(final[(g, AnchorType.CORNER, i)],
                                  final[(g, AnchorType.CORNER, j)])
                assert after == pytest.approx(before, abs=1e-6)

    def test_single_point_on_edge_translates_without_rotation(self, qtbot) -> None:
        g, h = uuid4(), uuid4()
        offsets = {**_rect_corner_offsets(g, 300.0, 200.0), **_house_offsets(h)}
        positions = {g: (500.0, 400.0), h: (0.0, 0.0)}
        graph = ConstraintGraph()
        graph.add_constraint(
            AnchorRef(g, AnchorType.CORNER, 0),
            AnchorRef(h, AnchorType.CORNER, 0),
            0.0,
            constraint_type=ConstraintType.POINT_ON_EDGE,
            anchor_c=AnchorRef(h, AnchorType.CORNER, 1),
        )
        meta = _two_poe_metadata(g, h)

        result = graph.solve_anchored(
            positions, offsets, pinned_items={h}, tolerance=0.01, **meta
        )

        assert result.converged
        assert result.item_rotation_deltas == {}
        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        house_a = final[(h, AnchorType.CORNER, 0)]
        house_b = final[(h, AnchorType.CORNER, 1)]
        assert _line_distance(
            final[(g, AnchorType.CORNER, 0)], house_a, house_b
        ) == pytest.approx(0.0, abs=0.02)

    def test_two_point_on_edge_on_parallel_edge_needs_translation_only(
        self, qtbot
    ) -> None:
        g, h = uuid4(), uuid4()
        offsets = {
            **_rect_corner_offsets(g, 300.0, 200.0),
            **_house_offsets(h, slanted=False),
        }
        positions = {g: (500.0, 400.0), h: (0.0, 0.0)}
        graph = _two_poe_graph(g, h)
        meta = _two_poe_metadata(g, h, slanted=False)

        result = graph.solve_anchored(
            positions, offsets, pinned_items={h}, tolerance=0.01, **meta
        )

        assert result.converged
        assert result.item_rotation_deltas == {}
        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        assert final[(g, AnchorType.CORNER, 0)][1] == pytest.approx(1000.0, abs=0.02)
        assert final[(g, AnchorType.CORNER, 1)][1] == pytest.approx(1000.0, abs=0.02)
        assert final[(g, AnchorType.CORNER, 0)][0] == pytest.approx(500.0, abs=0.02)
        assert final[(g, AnchorType.CORNER, 1)][0] == pytest.approx(800.0, abs=0.02)

    def test_a_one_pixel_perturbation_keeps_both_point_on_edge_constraints(
        self, qtbot
    ) -> None:
        """A perturbation around the feasible pose must not flip which POE wins."""
        g, h = uuid4(), uuid4()
        offsets = {**_rect_corner_offsets(g, 300.0, 200.0), **_house_offsets(h)}
        initial = {g: (500.0, 400.0), h: (0.0, 0.0)}
        meta = _two_poe_metadata(g, h)
        solved = _two_poe_graph(g, h).solve_anchored(
            initial, offsets, pinned_items={h}, tolerance=0.01,
            max_iterations=30, **meta,
        )
        assert solved.converged
        converged_pos = {
            uid: (pos[0] + solved.item_deltas.get(uid, (0.0, 0.0))[0],
                  pos[1] + solved.item_deltas.get(uid, (0.0, 0.0))[1])
            for uid, pos in initial.items()
        }
        perturbed = {
            g: (converged_pos[g][0] + 1.0, converged_pos[g][1] + 0.6),
            h: converged_pos[h],
        }
        graph = _two_poe_graph(g, h)
        repaired = graph.solve_anchored(
            perturbed, offsets, pinned_items={h}, tolerance=0.01,
            max_iterations=30, **meta,
        )
        assert repaired.converged
        final = _apply_pose(perturbed, offsets, repaired, meta["rotation_pivots"])
        house_a = final[(h, AnchorType.CORNER, 0)]
        house_b = final[(h, AnchorType.CORNER, 1)]
        for index in (0, 1):
            assert _line_distance(
                final[(g, AnchorType.CORNER, index)], house_a, house_b
            ) == pytest.approx(0.0, abs=0.02)

    @pytest.mark.parametrize(
        "kind", [ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR]
    )
    def test_orientation_constraints_are_first_class_residuals(
        self, qtbot, kind: ConstraintType
    ) -> None:
        g, h = uuid4(), uuid4()
        pivot = (100.0, 50.0)
        local = [(0.0, 0.0), (200.0, 0.0), (200.0, 100.0), (0.0, 100.0)]
        offsets: dict[tuple, tuple[float, float]] = {}
        for index, point in enumerate(local):
            offsets[(g, AnchorType.CORNER, index)] = point
            offsets[(h, AnchorType.CORNER, index)] = _rotate_offset(point, pivot, 30.0)
        meta = {
            "rotation_pivots": {g: pivot, h: pivot},
            "anchor_edge_endpoints": {
                (uid, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0),
                    (AnchorType.CORNER, 1),
                )
                for uid in (g, h)
            },
        }
        graph = ConstraintGraph()
        graph.add_constraint(
            AnchorRef(g, AnchorType.EDGE_TOP, 0),
            AnchorRef(h, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=kind,
        )
        positions = {g: (500.0, 300.0), h: (900.0, 500.0)}
        result = graph.solve_anchored(
            positions, offsets, tolerance=0.01, **meta
        )
        assert result.converged
        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        angle_g = _edge_angle(final, g, (AnchorType.CORNER, 0), (AnchorType.CORNER, 1))
        angle_h = _edge_angle(final, h, (AnchorType.CORNER, 0), (AnchorType.CORNER, 1))
        target_offset = math.pi / 2.0 if kind == ConstraintType.PERPENDICULAR else 0.0
        assert _angled_line_difference(angle_g, angle_h, target_offset) == pytest.approx(
            0.0, abs=0.001
        )

    def test_angle_solver_with_rotating_anchors(self, qtbot) -> None:
        """ANGLE is coupled to a rigid rotation (PARALLEL + COINCIDENT)."""
        g, h, h_point, c_point = uuid4(), uuid4(), uuid4(), uuid4()
        pivot = (100.0, 50.0)
        local = [(0.0, 0.0), (200.0, 0.0), (200.0, 100.0), (0.0, 100.0)]
        offsets: dict[tuple, tuple[float, float]] = {}
        for index, point in enumerate(local):
            offsets[(g, AnchorType.CORNER, index)] = point
            offsets[(h, AnchorType.CORNER, index)] = _rotate_offset(point, pivot, 30.0)
        anchor_p = (1000.0, 1000.0)
        target_point = (
            anchor_p[0] + 100.0 * math.cos(math.radians(70.0)),
            anchor_p[1] + 100.0 * math.sin(math.radians(70.0)),
        )
        offsets[(h_point, AnchorType.CORNER, 0)] = anchor_p
        offsets[(c_point, AnchorType.CORNER, 0)] = target_point
        meta = {
            "rotation_pivots": {g: pivot, h: pivot, h_point: (0.0, 0.0),
                                c_point: (0.0, 0.0)},
            "anchor_edge_endpoints": {
                (uid, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0),
                    (AnchorType.CORNER, 1),
                )
                for uid in (g, h)
            },
        }
        graph = ConstraintGraph()
        graph.add_constraint(
            AnchorRef(g, AnchorType.EDGE_TOP, 0),
            AnchorRef(h, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        graph.add_constraint(
            AnchorRef(g, AnchorType.CORNER, 0),
            AnchorRef(h_point, AnchorType.CORNER, 0),
            0.0,
            constraint_type=ConstraintType.COINCIDENT,
        )
        graph.add_constraint(
            AnchorRef(g, AnchorType.CORNER, 1),
            AnchorRef(g, AnchorType.CORNER, 0),
            40.0,
            constraint_type=ConstraintType.ANGLE,
            anchor_c=AnchorRef(c_point, AnchorType.CORNER, 0),
        )
        positions = {g: (500.0, 300.0), h: (900.0, 500.0),
                     h_point: (0.0, 0.0), c_point: (0.0, 0.0)}
        result = graph.solve_anchored(
            positions, offsets,
            pinned_items={h, h_point, c_point},
            tolerance=0.01, max_iterations=30, **meta,
        )
        assert result.converged
        assert g in result.item_rotation_deltas
        final = _apply_pose(positions, offsets, result, meta["rotation_pivots"])
        bx, by = final[(g, AnchorType.CORNER, 0)]
        ax, ay = final[(g, AnchorType.CORNER, 1)]
        cx, cy = final[(c_point, AnchorType.CORNER, 0)]
        error = angle_error_radians(ax - bx, ay - by, cx - bx, cy - by, 40.0)
        assert error is not None
        assert abs(error) < 0.001
        # Shape is rigid: the corner-to-corner distance is still 200 cm.
        assert _distance((ax, ay), (bx, by)) == pytest.approx(200.0, abs=1e-6)

    def test_infeasible_and_fixed_systems_do_not_report_convergence(
        self, qtbot
    ) -> None:
        g, h = uuid4(), uuid4()
        offsets = {**_rect_corner_offsets(g, 300.0, 200.0), **_house_offsets(h)}
        positions = {g: (500.0, 400.0), h: (0.0, 0.0)}
        meta = _two_poe_metadata(g, h)

        # Both items pinned: two distinct POE contacts are impossible.
        pinned_result = _two_poe_graph(g, h).solve_anchored(
            positions, offsets, pinned_items={g, h}, tolerance=0.01, **meta
        )
        assert not pinned_result.converged
        assert pinned_result.item_deltas == {}
        assert pinned_result.item_rotation_deltas == {}

        # FIXED pins the free greenhouse too.
        fixed_graph = _two_poe_graph(g, h)
        fixed_graph.add_constraint(
            AnchorRef(g, AnchorType.CENTER, 0),
            AnchorRef(g, AnchorType.CENTER, 0),
            0.0,
            constraint_type=ConstraintType.FIXED,
            target_x=500.0,
            target_y=400.0,
        )
        fixed_result = fixed_graph.solve_anchored(
            positions, offsets, pinned_items={h}, tolerance=0.01, **meta
        )
        assert not fixed_result.converged
        assert fixed_result.item_deltas == {}
        assert fixed_result.item_rotation_deltas == {}

        # Contradictory: two corners on a slanted line and a parallel top edge
        # on a triangle whose top edge cannot be collinear with both corners.
        g2, h2 = uuid4(), uuid4()
        offsets2 = {
            (g2, AnchorType.CORNER, 0): (0.0, 0.0),
            (g2, AnchorType.CORNER, 1): (300.0, 0.0),
            (g2, AnchorType.CORNER, 2): (150.0, 200.0),
            **_house_offsets(h2),
        }
        meta2 = {
            "rotation_pivots": {g2: (150.0, 100.0), h2: (200.0, 150.0)},
            "anchor_edge_endpoints": {
                (h2, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
                ),
                (g2, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
                ),
            },
        }
        contradictory = ConstraintGraph()
        for index in (0, 2):
            contradictory.add_constraint(
                AnchorRef(g2, AnchorType.CORNER, index),
                AnchorRef(h2, AnchorType.CORNER, 0),
                0.0,
                constraint_type=ConstraintType.POINT_ON_EDGE,
                anchor_c=AnchorRef(h2, AnchorType.CORNER, 1),
            )
        contradictory.add_constraint(
            AnchorRef(g2, AnchorType.EDGE_TOP, 0),
            AnchorRef(h2, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        bad = contradictory.solve_anchored(
            {g2: (500.0, 400.0), h2: (0.0, 0.0)},
            offsets2,
            pinned_items={h2},
            tolerance=0.01,
            max_iterations=30,
            **meta2,
        )
        assert not bad.converged


class TestDegreeOfFreedomAndValidation:
    def test_over_constrained_uses_three_dof_for_rigid_items(self) -> None:
        graph = ConstraintGraph()
        centre = uuid4()
        others = [uuid4() for _ in range(4)]
        positions = {centre: (0.0, 0.0), **dict.fromkeys(others, (100.0, 0.0))}
        for other in others[:3]:
            graph.add_constraint(
                AnchorRef(centre, AnchorType.CENTER, 0),
                AnchorRef(other, AnchorType.CENTER, 0),
                100.0,
            )
        assert centre not in graph.is_over_constrained(positions)
        assert centre not in graph.is_over_constrained(
            positions, deformable_vertex_counts={centre: 3}
        )
        # Deformable threshold stays per-vertex.
        graph.add_constraint(
            AnchorRef(centre, AnchorType.CENTER, 0),
            AnchorRef(others[3], AnchorType.CENTER, 0),
            100.0,
        )
        assert centre in graph.is_over_constrained(positions)
        assert centre in graph.is_over_constrained(
            positions, deformable_vertex_counts={centre: 3}
        )

    def test_equal_violation_is_refused_by_validation_and_conflict_scan(
        self, qtbot
    ) -> None:
        ra, rb = uuid4(), uuid4()
        offsets = {
            **_rect_corner_offsets(ra, 100.0, 100.0),
            **_rect_corner_offsets(rb, 150.0, 100.0),
        }
        pivots = {ra: (50.0, 50.0), rb: (75.0, 50.0)}
        endpoints = {}
        for uid in (ra, rb):
            endpoints[(uid, AnchorType.EDGE_TOP, 0)] = (
                (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
            )
            endpoints[(uid, AnchorType.EDGE_BOTTOM, 0)] = (
                (AnchorType.CORNER, 3), (AnchorType.CORNER, 2)
            )
        meta = {"rotation_pivots": pivots, "anchor_edge_endpoints": endpoints}
        positions = {ra: (100.0, 100.0), rb: (400.0, 200.0)}

        # A single EQUAL between unequal rigid edges cannot be satisfied: no
        # item-scale DOF exists, yet the violation is measured and refused.
        empty = ConstraintGraph()
        assert not empty.validate_constraint(
            AnchorRef(ra, AnchorType.EDGE_TOP, 0),
            AnchorRef(rb, AnchorType.EDGE_TOP, 0),
            100.0,
            ConstraintType.EQUAL,
            positions,
            offsets,
            tolerance=0.01,
            **meta,
        )
        assert empty.validate_constraint(
            AnchorRef(ra, AnchorType.EDGE_TOP, 0),
            AnchorRef(ra, AnchorType.EDGE_BOTTOM, 0),
            100.0,
            ConstraintType.EQUAL,
            positions,
            offsets,
            tolerance=0.01,
            **meta,
        )

        graph = ConstraintGraph()
        equal = graph.add_constraint(
            AnchorRef(ra, AnchorType.EDGE_TOP, 0),
            AnchorRef(rb, AnchorType.EDGE_TOP, 0),
            100.0,
            constraint_type=ConstraintType.EQUAL,
        )
        result = graph.solve_anchored(
            positions, offsets, tolerance=0.01, **meta
        )
        assert not result.converged
        assert not graph.validate_constraint(
            AnchorRef(ra, AnchorType.CENTER, 0),
            AnchorRef(rb, AnchorType.CENTER, 0),
            0.0,
            ConstraintType.HORIZONTAL,
            positions,
            offsets,
            tolerance=0.01,
            **meta,
        )
        trial = Constraint(
            uuid4(),
            AnchorRef(ra, AnchorType.CENTER, 0),
            AnchorRef(rb, AnchorType.CENTER, 0),
            0.0,
            constraint_type=ConstraintType.HORIZONTAL,
        )
        conflicts = graph.find_conflicting_constraints(
            trial, positions, offsets, tolerance=0.01, **meta
        )
        assert equal.constraint_id in conflicts

    def test_impossible_orientation_pair_is_refused(self, qtbot) -> None:
        a, b = uuid4(), uuid4()
        offsets = {
            **_rect_corner_offsets(a, 200.0, 100.0),
            **_rect_corner_offsets(b, 200.0, 100.0),
        }
        meta = {
            "rotation_pivots": {a: (100.0, 50.0), b: (100.0, 50.0)},
            "anchor_edge_endpoints": {
                (uid, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
                )
                for uid in (a, b)
            },
        }
        positions = {a: (100.0, 100.0), b: (600.0, 100.0)}
        graph = ConstraintGraph()
        parallel = graph.add_constraint(
            AnchorRef(a, AnchorType.EDGE_TOP, 0),
            AnchorRef(b, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        assert not graph.validate_constraint(
            AnchorRef(a, AnchorType.EDGE_TOP, 0),
            AnchorRef(b, AnchorType.EDGE_TOP, 0),
            0.0,
            ConstraintType.PERPENDICULAR,
            positions,
            offsets,
            tolerance=0.01,
            **meta,
        )
        trial = Constraint(
            uuid4(),
            AnchorRef(a, AnchorType.EDGE_TOP, 0),
            AnchorRef(b, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PERPENDICULAR,
        )
        conflicts = graph.find_conflicting_constraints(
            trial, positions, offsets, tolerance=0.01, **meta
        )
        assert parallel.constraint_id in conflicts


class TestSharedResidualScale:
    def test_angles_and_orientations_share_radians_times_100(self) -> None:
        a, b, c = uuid4(), uuid4(), uuid4()
        points = {
            (a, AnchorType.CORNER, 0): (100.0, 0.0),
            (b, AnchorType.CENTER, 0): (0.0, 0.0),
            (c, AnchorType.CORNER, 0): (
                100.0 * math.cos(math.radians(60.0)),
                100.0 * math.sin(math.radians(60.0)),
            ),
        }

        def point(ref):
            return points.get(
                (ref.item_id, ref.anchor_type, ref.anchor_index), (0.0, 0.0)
            )

        angle = Constraint(
            uuid4(),
            AnchorRef(a, AnchorType.CORNER, 0),
            AnchorRef(b, AnchorType.CENTER, 0),
            30.0,
            constraint_type=ConstraintType.ANGLE,
            anchor_c=AnchorRef(c, AnchorType.CORNER, 0),
        )
        residual = constraint_scalar_residual(angle, point)
        assert residual == pytest.approx(
            math.radians(30.0) * ANGLE_RESIDUAL_SCALE, rel=1e-9
        )

        params = (a, AnchorType.EDGE_TOP, 0)
        edges = {
            (a, AnchorType.EDGE_TOP, 0): 0.0,
            (b, AnchorType.EDGE_TOP, 0): math.radians(30.0),
        }
        for kind, expected in (
            (ConstraintType.PARALLEL, math.radians(30.0)),
            (ConstraintType.PERPENDICULAR, math.radians(60.0)),
        ):
            constraint = Constraint(
                uuid4(),
                AnchorRef(a, AnchorType.EDGE_TOP, 0),
                AnchorRef(b, AnchorType.EDGE_TOP, 0),
                0.0,
                constraint_type=kind,
            )
            got = constraint_scalar_residual(
                constraint, point,
                edge_angle_rad=lambda ref: edges[
                    (ref.item_id, ref.anchor_type, ref.anchor_index)
                ],
            )
            assert got == pytest.approx(
                expected * ANGLE_RESIDUAL_SCALE, rel=1e-9
            )

        # Parallel wraps modulo pi: 170 degrees apart is a 10 degree residual.
        wrapped = Constraint(
            uuid4(),
            AnchorRef(a, AnchorType.EDGE_TOP, 0),
            AnchorRef(b, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        got = constraint_scalar_residual(
            wrapped, point,
            edge_angle_rad=lambda ref: (
                0.0 if (ref.item_id, ref.anchor_type, ref.anchor_index) == params
                else math.radians(170.0)
            ),
        )
        assert got == pytest.approx(
            math.radians(10.0) * ANGLE_RESIDUAL_SCALE, rel=1e-9
        )
        assert orientation_error_radians(
            ConstraintType.PARALLEL, 0.0, math.radians(170.0)
        ) == pytest.approx(math.radians(10.0))

    def test_rotation_aware_presentation_residual_and_display_thresholds(
        self, qtbot
    ) -> None:
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        first = RectangleItem(0, 0, 300, 200)
        first.setPos(500, 400)
        second = RectangleItem(0, 0, 300, 200)
        second.setPos(1200, 400)
        scene.addItem(first)
        scene.addItem(second)
        apply_rotation(first, 0.0)
        apply_rotation(second, 30.0)
        graph = scene.constraint_graph
        constraint = graph.add_constraint(
            AnchorRef(second.item_id, AnchorType.EDGE_TOP, 0),
            AnchorRef(first.item_id, AnchorType.EDGE_TOP, 0),
            0.0,
            constraint_type=ConstraintType.PARALLEL,
        )
        residual = constraint_residual(scene, constraint)
        assert residual == pytest.approx(
            math.radians(30.0) * ANGLE_RESIDUAL_SCALE, abs=1e-3
        )
        assert not constraint_satisfied(scene, constraint)

        apply_rotation(second, 0.2)
        # 0.2 degrees is inside the 0.5 degree display tolerance, while the
        # solver residual still uses radians x 100.
        assert constraint_satisfied(scene, constraint)
        assert constraint_residual(scene, constraint) == pytest.approx(
            math.radians(0.2) * ANGLE_RESIDUAL_SCALE, abs=1e-3
        )


class TestRotationConventionAgainstQt:
    @pytest.mark.parametrize("angle", [0.0, 37.0, 90.0, -37.0])
    @pytest.mark.parametrize("custom_origin", [False, True])
    def test_solver_offset_rotation_matches_qt_map_to_scene(
        self, qtbot, angle: float, custom_origin: bool
    ) -> None:
        """Solver rotation around its pivot equals Qt's transform for all angles."""
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        item = RectangleItem(0, 0, 300, 200)
        item.setPos(600, 500)
        scene.addItem(item)
        origin = (70.0, 40.0) if custom_origin else (150.0, 100.0)
        if custom_origin:
            item.setTransformOriginPoint(QPointF(*origin))
            item.setRotation(angle)
        else:
            apply_rotation(item, angle)
        offsets = anchor_offset_table(item)
        delta = 23.0
        for local, anchor_type, index in (
            (QPointF(0, 0), AnchorType.CORNER, 0),
            (QPointF(300, 0), AnchorType.CORNER, 1),
            (QPointF(0, 200), AnchorType.CORNER, 2),
            (QPointF(300, 200), AnchorType.CORNER, 3),
            (QPointF(150, 0), AnchorType.EDGE_TOP, 0),
        ):
            offset = offsets[(anchor_type, index)]
            # The stored offset is the anchor's scene position relative to pos().
            actual = item.mapToScene(local)
            assert actual.x() - item.pos().x() == pytest.approx(offset[0], abs=1e-6)
            assert actual.y() - item.pos().y() == pytest.approx(offset[1], abs=1e-6)
            predicted = _rotate_offset(offset, origin, delta)
            # Rotate the Qt item by the same delta around the same origin.
            item.setTransformOriginPoint(QPointF(*origin))
            item.setRotation(angle + delta)
            moved = item.mapToScene(local)
            assert moved.x() - item.pos().x() == pytest.approx(
                predicted[0], abs=1e-6
            )
            assert moved.y() - item.pos().y() == pytest.approx(
                predicted[1], abs=1e-6
            )
            item.setTransformOriginPoint(QPointF(*origin))
            item.setRotation(angle)

    @pytest.mark.parametrize("angle", [0.0, 37.0, 90.0, -37.0])
    def test_solver_rotation_applies_through_canonical_apply_rotation(
        self, qtbot, angle: float
    ) -> None:
        """The solver's rotation delta lands where canonical apply_rotation puts it."""
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        item = RectangleItem(40, 30, 300, 200)
        item.setPos(600, 500)
        scene.addItem(item)
        apply_rotation(item, angle)

        pivot = item.rect().center()
        uid = item.item_id
        offsets = {
            (uid, kind, index): off
            for (kind, index), off in anchor_offset_table(item).items()
        }
        h = uuid4()
        offsets.update(_house_offsets(h))
        graph = ConstraintGraph()
        graph.add_constraint(
            AnchorRef(uid, AnchorType.CORNER, 0),
            AnchorRef(h, AnchorType.CORNER, 0),
            0.0,
            constraint_type=ConstraintType.POINT_ON_EDGE,
            anchor_c=AnchorRef(h, AnchorType.CORNER, 1),
        )
        graph.add_constraint(
            AnchorRef(uid, AnchorType.CORNER, 1),
            AnchorRef(h, AnchorType.CORNER, 0),
            0.0,
            constraint_type=ConstraintType.POINT_ON_EDGE,
            anchor_c=AnchorRef(h, AnchorType.CORNER, 1),
        )
        metadata = {
            "rotation_pivots": {uid: (pivot.x(), pivot.y()), h: (200.0, 150.0)},
            "anchor_edge_endpoints": {
                (h, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
                ),
            },
        }
        pos = item.pos()
        result = graph.solve_anchored(
            {uid: (pos.x(), pos.y()), h: (0.0, 0.0)},
            offsets,
            pinned_items={h},
            tolerance=0.01,
            max_iterations=30,
            **metadata,
        )
        assert result.converged
        delta = result.item_rotation_deltas.get(uid, 0.0)
        target_angle = angle + delta
        dx, dy = result.item_deltas.get(uid, (0.0, 0.0))
        item.setPos(pos.x() + dx, pos.y() + dy)
        apply_rotation(item, target_angle)
        assert item.pos().x() == pytest.approx(pos.x() + dx, abs=1e-6)
        assert item.pos().y() == pytest.approx(pos.y() + dy, abs=1e-6)

        # Every solved corner lies on the slanted house edge in Qt world space.
        edge_a = (0.0, 1000.0)
        edge_b = (400.0, 1300.0)
        for corner in (
            item.mapToScene(QPointF(item.rect().left(), item.rect().top())),
            item.mapToScene(QPointF(item.rect().right(), item.rect().top())),
        ):
            assert _line_distance(
                (corner.x(), corner.y()), edge_a, edge_b
            ) == pytest.approx(0.0, abs=0.02)

    @pytest.mark.parametrize("angle", [0.0, 37.0, 90.0, -37.0])
    def test_solver_with_non_centred_origin_matches_qt_transform(
        self, qtbot, angle: float
    ) -> None:
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        item = RectangleItem(0, 0, 300, 200)
        item.setPos(600, 500)
        scene.addItem(item)
        origin = (70.0, 40.0)
        item.setTransformOriginPoint(QPointF(*origin))
        item.setRotation(angle)
        uid = item.item_id
        offsets = {
            (uid, kind, index): off
            for (kind, index), off in anchor_offset_table(item).items()
        }
        h = uuid4()
        offsets.update(_house_offsets(h))
        graph = _two_poe_graph(uid, h)
        pos = item.pos()
        result = graph.solve_anchored(
            {uid: (pos.x(), pos.y()), h: (0.0, 0.0)},
            offsets,
            pinned_items={h},
            tolerance=0.01,
            max_iterations=30,
            rotation_pivots={uid: origin, h: (200.0, 150.0)},
            anchor_edge_endpoints={
                (h, AnchorType.EDGE_TOP, 0): (
                    (AnchorType.CORNER, 0), (AnchorType.CORNER, 1)
                ),
            },
        )
        assert result.converged
        dx, dy = result.item_deltas.get(uid, (0.0, 0.0))
        delta = result.item_rotation_deltas.get(uid, 0.0)
        item.setPos(pos.x() + dx, pos.y() + dy)
        item.setTransformOriginPoint(QPointF(*origin))
        item.setRotation(angle + delta)
        edge_a = (0.0, 1000.0)
        edge_b = (400.0, 1300.0)
        for corner in (
            item.mapToScene(QPointF(0, 0)),
            item.mapToScene(QPointF(300, 0)),
        ):
            assert _line_distance(
                (corner.x(), corner.y()), edge_a, edge_b
            ) == pytest.approx(0.0, abs=0.02)

    def test_metadata_pivots_match_canonical_shapes(self, qtbot) -> None:
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        rect = RectangleItem(40, 30, 300, 200)
        rect.setPos(500, 400)
        poly = PolygonItem([
            QPointF(0, 0), QPointF(300, 0), QPointF(300, 200), QPointF(0, 200)
        ])
        poly.setPos(900, 400)
        scene.addItem(rect)
        scene.addItem(poly)
        meta = constraint_solver_metadata(
            {rect.item_id: rect, poly.item_id: poly}
        )
        assert meta["rotation_pivots"][rect.item_id] == (190.0, 130.0)
        assert meta["rotation_pivots"][poly.item_id] == (150.0, 100.0)
        assert meta["anchor_edge_endpoints"][
            (poly.item_id, AnchorType.EDGE_TOP, 0)
        ] == ((AnchorType.CORNER, 0), (AnchorType.CORNER, 1))

        # Canonical apply_rotation keeps the metadata pivot as the origin.
        apply_rotation(poly, 37.0)
        assert poly.transformOriginPoint() == QPointF(150.0, 100.0)
        assert poly.rotation() == pytest.approx(37.0)
        assert get_anchor_points(poly)
