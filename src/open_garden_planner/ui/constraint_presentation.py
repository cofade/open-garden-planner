"""Canonical constraint-row presentation; geometry stays in the solver (#457)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING
from uuid import UUID

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QLineF

from open_garden_planner.core.constraints import (
    ANGLE_RESIDUAL_SCALE,
    ConstraintType,
    orientation_error_radians,
)
from open_garden_planner.core.i18n import LocalizedNumber
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.units import LengthStyle

if TYPE_CHECKING:
    from open_garden_planner.core.constraints import Constraint
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

_PAIR = QT_TR_NOOP("{a} – {b}   {detail}")
_SINGLE = QT_TR_NOOP("{a}   {detail}")
_TRIPLE = QT_TR_NOOP("{a} – {b} – {c}   {detail}")
_METRES = QT_TR_NOOP("{d}")
VIOLATED_COLOR = (220, 40, 40)


def _tr(source: str) -> str:
    # Keep the established context when moving literals out of the QWidget.
    return QCoreApplication.translate("ConstraintListItem", source)


@dataclass(frozen=True)
class ConstraintDescriptor:
    """Immutable display semantics, with targets still supplied in scene units."""

    icon_name: str
    satisfied_color: tuple[int, int, int]
    detail_template: str
    tooltip_template: str
    row_template: str = _PAIR
    target_divisor: float = 100.0
    absolute_target: bool = False
    always_colored: bool = False
    length_target: bool = False

    def render(self, label_a: str, label_b: str, target: float) -> tuple[str, str]:
        """Translate first, then interpolate; no cached language-dependent text."""
        values = {
            "a": label_a, "b": label_b, "c": _tr("…"),
            # Preserve the prior division operation, including rounding ties.
            # ... and print it in the UI language's number format (#792): the
            # templates keep their own precision ("{d}").
            "d": LocalizedNumber(
                (abs(target) if self.absolute_target else target) / self.target_divisor),
        }
        if self.length_target:
            values["d"] = length_text(abs(target) if self.absolute_target else target, style=LengthStyle.METRES)
        detail = _tr(self.detail_template).format(**values)
        text = _tr(self.row_template).format(**values, detail=detail).rstrip()
        return text, _tr(self.tooltip_template).format(**values)


CONSTRAINT_DESCRIPTORS: Mapping[ConstraintType, ConstraintDescriptor] = MappingProxyType({
    ConstraintType.DISTANCE: ConstraintDescriptor(
        "constraint_distance", (0, 120, 200), _METRES,
        QT_TR_NOOP("{a} to {b}: {d}"), length_target=True),
    ConstraintType.EDGE_LENGTH: ConstraintDescriptor(
        "constraint_edge_length", (0, 120, 200), QT_TR_NOOP("Edge {d}"),
        QT_TR_NOOP("{a} edge length: {d}"), row_template=_SINGLE, length_target=True),
    ConstraintType.HORIZONTAL: ConstraintDescriptor(
        "constraint_horizontal", (120, 0, 180), QT_TR_NOOP("Horizontal"),
        QT_TR_NOOP("{a} horizontal align {b}")),
    ConstraintType.VERTICAL: ConstraintDescriptor(
        "constraint_vertical", (120, 0, 180), QT_TR_NOOP("Vertical"),
        QT_TR_NOOP("{a} vertical align {b}")),
    ConstraintType.ANGLE: ConstraintDescriptor(
        "constraint_angle", (200, 100, 0), QT_TR_NOOP("{d:.1f}°"),
        QT_TR_NOOP("Angle {a}–{b}–{c}: {d:.1f}°"), row_template=_TRIPLE, target_divisor=1.0),
    ConstraintType.SYMMETRY_HORIZONTAL: ConstraintDescriptor(
        "constraint_symmetric", (0, 120, 200), QT_TR_NOOP("Symmetric"),
        QT_TR_NOOP("{a} symmetric to {b} about the horizontal axis")),
    ConstraintType.SYMMETRY_VERTICAL: ConstraintDescriptor(
        "constraint_symmetric", (0, 120, 200), QT_TR_NOOP("Symmetric"),
        QT_TR_NOOP("{a} symmetric to {b} about the vertical axis")),
    ConstraintType.COINCIDENT: ConstraintDescriptor(
        "constraint_coincident", (0, 160, 200), QT_TR_NOOP("Coincident"),
        QT_TR_NOOP("{a} coincident with {b}")),
    ConstraintType.PARALLEL: ConstraintDescriptor(
        "constraint_parallel", (20, 160, 100), QT_TR_NOOP("Parallel"),
        QT_TR_NOOP("{a} parallel to {b}")),
    ConstraintType.PERPENDICULAR: ConstraintDescriptor(
        "constraint_perpendicular", (20, 120, 160), QT_TR_NOOP("Perpendicular"),
        QT_TR_NOOP("{a} perpendicular to {b}")),
    ConstraintType.EQUAL: ConstraintDescriptor(
        "constraint_equal", (200, 100, 0), QT_TR_NOOP("Equal"),
        QT_TR_NOOP("{a} equal size to {b}")),
    ConstraintType.FIXED: ConstraintDescriptor(
        "constraint_fixed", (180, 130, 0), QT_TR_NOOP("Fixed"),
        QT_TR_NOOP("{a} is fixed in place"), row_template=_SINGLE, always_colored=True),
    ConstraintType.HORIZONTAL_DISTANCE: ConstraintDescriptor(
        "constraint_h_distance", (0, 120, 200), _METRES,
        QT_TR_NOOP("{a} to {b}: horizontal distance {d}"), length_target=True),
    ConstraintType.VERTICAL_DISTANCE: ConstraintDescriptor(
        "constraint_v_distance", (0, 120, 200), _METRES,
        QT_TR_NOOP("{a} to {b}: vertical distance {d}"), length_target=True),
    ConstraintType.POINT_ON_EDGE: ConstraintDescriptor(
        "snap_nearest", (0, 120, 200), QT_TR_NOOP("On edge"),
        QT_TR_NOOP("{a} lies on the edge of {b}")),
    ConstraintType.POINT_ON_CIRCLE: ConstraintDescriptor(
        "snap_tangent", (0, 120, 200), QT_TR_NOOP("On circle"),
        QT_TR_NOOP("{a} lies on the circle of {b}")),
    ConstraintType.TANGENT: ConstraintDescriptor(
        "snap_tangent", (0, 120, 200), QT_TR_NOOP("Tangent"),
        QT_TR_NOOP("{a} tangent to {b} (r={d})"), absolute_target=True, length_target=True),
})


def descriptor_for_name(name: str) -> ConstraintDescriptor:
    """Preserve distance presentation for an unknown external row type name."""
    kind = ConstraintType.__members__.get(name, ConstraintType.DISTANCE)
    return CONSTRAINT_DESCRIPTORS[kind]


def item_label_fallback() -> str:
    """The label for an item the scene cannot name, in the panel's context."""
    return QCoreApplication.translate("ConstraintsPanel", "Object")


def constraint_item_labels(scene: CanvasScene | None) -> dict[UUID, str]:
    """Map every garden item's UUID to its unique constraint-row label.

    The one builder shared by the Constraints panel and the conflict dialog,
    so both name the same objects (explicit names, translated type names and
    numeric suffixes for duplicates). Missing/unknown items are rendered with
    :func:`item_label_fallback` by the row formatter.
    """
    from open_garden_planner.core.object_types import get_translated_display_name
    from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

    raw: dict[UUID, str] = {}
    if scene is None:
        return raw
    for item in scene.items():
        if not isinstance(item, GardenItemMixin):
            continue
        name = getattr(item, "name", "") or ""
        if name:
            raw[item.item_id] = name
            continue
        obj_type = getattr(item, "object_type", None)
        if obj_type is not None:
            raw[item.item_id] = get_translated_display_name(obj_type)
        else:
            raw[item.item_id] = item_label_fallback()

    label_count: dict[str, int] = {}
    for label in raw.values():
        label_count[label] = label_count.get(label, 0) + 1

    occurrence: dict[str, int] = {}
    labels: dict[UUID, str] = {}
    for item_id, label in raw.items():
        if label_count[label] > 1:
            occurrence[label] = occurrence.get(label, 0) + 1
            labels[item_id] = f"{label} {occurrence[label]}"
        else:
            labels[item_id] = label
    return labels


def constraint_row_text(
    constraint: Constraint, item_labels: Mapping[UUID, str]
) -> str:
    """The canonical one-line row for ``constraint`` with object labels.

    Uses the same descriptor template, number format and translations as the
    Constraints panel row, so the conflict dialog never formats its own text.
    """
    fallback = item_label_fallback()
    label_a = item_labels.get(constraint.anchor_a.item_id, fallback)
    label_b = item_labels.get(constraint.anchor_b.item_id, fallback)
    text, _tooltip = descriptor_for_name(constraint.constraint_type.name).render(
        label_a, label_b, constraint.target_distance
    )
    return text


def constraint_satisfied(scene: CanvasScene | None, constraint: Constraint) -> bool:
    """Whether ``constraint`` holds now, within the Constraints panel's tolerances.

    The ONE satisfied test: the panel paints its rows with it and the agent's
    ``list_constraints`` reports it (#819), so the two never disagree. Its tolerances
    are display tolerances, not the solver's: 1.0 cm for most lengths, 0.1 cm
    (``DISPLAY_TOLERANCE_CM``) for coincidence and incidence, 0.5 degrees for angles.
    """
    import math

    from open_garden_planner.core.constraints import (
        DISPLAY_TOLERANCE_CM,
        INCIDENCE_TYPES,
        ConstraintType,
        incidence_error,
    )

    if scene is None:
        return False

    if constraint.constraint_type == ConstraintType.FIXED:
        # A lock holds while its object is on the plan: the solver pins it at its stored
        # pos() (``target_x/target_y``). Asked before the anchors, which the dimension
        # lines resolve for garden and construction items only, so a locked arc or
        # Bezier curve read as unsatisfied (#819 review).
        item_id = constraint.anchor_a.item_id
        return any(getattr(item, "item_id", None) == item_id for item in scene.items())

    dlm = scene.dimension_line_manager
    # A satisfaction check must NOT accept the dimension-line centre
    # fallback: a converted shape would read as satisfied at its centre.
    pos_a = dlm._resolve_anchor_position(
        constraint.anchor_a.item_id,
        constraint.anchor_a.anchor_type,
        constraint.anchor_a.anchor_index,
        fallback_to_center=False,
    )
    pos_b = dlm._resolve_anchor_position(
        constraint.anchor_b.item_id,
        constraint.anchor_b.anchor_type,
        constraint.anchor_b.anchor_index,
        fallback_to_center=False,
    )
    if pos_a is None or pos_b is None:
        return False

    if constraint.constraint_type == ConstraintType.HORIZONTAL:
        return bool(abs(pos_b.y() - pos_a.y()) < 1.0)
    if constraint.constraint_type == ConstraintType.VERTICAL:
        return bool(abs(pos_b.x() - pos_a.x()) < 1.0)
    if constraint.constraint_type in (
        ConstraintType.SYMMETRY_HORIZONTAL,
        ConstraintType.SYMMETRY_VERTICAL,
    ):
        # Match dimension_lines.py: midpoint lies on the axis, and the
        # perpendicular coordinates align (#1126).
        axis_val = constraint.target_distance
        if constraint.constraint_type == ConstraintType.SYMMETRY_HORIZONTAL:
            x_err = abs(pos_b.x() - pos_a.x())
            y_err = abs((pos_a.y() + pos_b.y()) / 2.0 - axis_val)
        else:
            y_err = abs(pos_b.y() - pos_a.y())
            x_err = abs((pos_a.x() + pos_b.x()) / 2.0 - axis_val)
        return bool(x_err < 1.0 and y_err < 1.0)
    if constraint.constraint_type == ConstraintType.EDGE_LENGTH:
        current_dist = QLineF(pos_a, pos_b).length()
        return abs(current_dist - constraint.target_distance) < 1.0
    if constraint.constraint_type == ConstraintType.COINCIDENT:
        dx = pos_b.x() - pos_a.x()
        dy = pos_b.y() - pos_a.y()
        return math.sqrt(dx * dx + dy * dy) < DISPLAY_TOLERANCE_CM
    if constraint.constraint_type == ConstraintType.ANGLE:
        if constraint.anchor_c is None:
            return False
        pos_c = dlm._resolve_anchor_position(
            constraint.anchor_c.item_id,
            constraint.anchor_c.anchor_type,
            constraint.anchor_c.anchor_index,
            fallback_to_center=False,
        )
        if pos_c is None:
            return False
        ba_x, ba_y = pos_a.x() - pos_b.x(), pos_a.y() - pos_b.y()
        bc_x, bc_y = pos_c.x() - pos_b.x(), pos_c.y() - pos_b.y()
        ba_len = math.sqrt(ba_x * ba_x + ba_y * ba_y)
        bc_len = math.sqrt(bc_x * bc_x + bc_y * bc_y)
        if ba_len < 1e-6 or bc_len < 1e-6:
            return False
        cos_val = max(
            -1.0, min(1.0, (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len))
        )
        current_deg = math.degrees(math.acos(cos_val))
        return abs(current_deg - constraint.target_distance) < 0.5
    if constraint.constraint_type == ConstraintType.PARALLEL:
        alpha_a = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_a.item_id,
            constraint.anchor_a.anchor_type,
            constraint.anchor_a.anchor_index,
        )
        alpha_b = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_b.item_id,
            constraint.anchor_b.anchor_type,
            constraint.anchor_b.anchor_index,
        )
        if alpha_a is None or alpha_b is None:
            return False
        return bool(abs((alpha_a - alpha_b + 90.0) % 180.0 - 90.0) < 0.5)
    if constraint.constraint_type == ConstraintType.PERPENDICULAR:
        alpha_a = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_a.item_id,
            constraint.anchor_a.anchor_type,
            constraint.anchor_a.anchor_index,
        )
        alpha_b = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_b.item_id,
            constraint.anchor_b.anchor_type,
            constraint.anchor_b.anchor_index,
        )
        if alpha_a is None or alpha_b is None:
            return False
        diff = abs(alpha_a - alpha_b) % 180.0
        return bool(abs(diff - 90.0) < 0.5)
    if constraint.constraint_type == ConstraintType.EQUAL:
        dim_a = dlm._compute_equal_dim_for_anchor(
            constraint.anchor_a.item_id,
            constraint.anchor_a.anchor_type,
            constraint.anchor_a.anchor_index,
        )
        dim_b = dlm._compute_equal_dim_for_anchor(
            constraint.anchor_b.item_id,
            constraint.anchor_b.anchor_type,
            constraint.anchor_b.anchor_index,
        )
        if dim_a is None or dim_b is None:
            return False
        return bool(abs(dim_a - dim_b) < 1.0)

    if constraint.constraint_type == ConstraintType.HORIZONTAL_DISTANCE:
        return bool(abs(abs(pos_b.x() - pos_a.x()) - constraint.target_distance) < 1.0)

    if constraint.constraint_type == ConstraintType.VERTICAL_DISTANCE:
        return bool(abs(abs(pos_b.y() - pos_a.y()) - constraint.target_distance) < 1.0)

    if constraint.constraint_type in INCIDENCE_TYPES:
        # #669: the panel had no branch for these, so a satisfied
        # POINT_ON_EDGE compared the point with the edge's first endpoint
        # and was painted red.  One shared residual implementation keeps the
        # panel, the solver and the conflict scan in agreement.
        pos_c = None
        if constraint.anchor_c is not None:
            pos_c = dlm._resolve_anchor_position(
                constraint.anchor_c.item_id,
                constraint.anchor_c.anchor_type,
                constraint.anchor_c.anchor_index,
                fallback_to_center=False,
            )
            if pos_c is None:
                return False
        error = incidence_error(
            constraint.constraint_type,
            (pos_a.x(), pos_a.y()),
            (pos_b.x(), pos_b.y()),
            (pos_c.x(), pos_c.y()) if pos_c is not None else None,
            constraint.target_distance,
        )
        if error is None:
            return False
        return error < DISPLAY_TOLERANCE_CM

    current_dist = QLineF(pos_a, pos_b).length()
    return abs(current_dist - constraint.target_distance) < 1.0


#: The weight of an angle residual: 100 per RADIAN for every angular relation
#: (ANGLE, PARALLEL, PERPENDICULAR).  The scale lives in ``core.constraints`` so
#: the solver, conflict scan and panel share one definition (#1127, #1317), so
#: 0.05 at ``APPLY_TOLERANCE_CM`` is 0.0005 rad (0.029 degrees) for all three.


def constraint_residual(scene: CanvasScene | None, constraint: Constraint) -> float | None:
    """How far ``constraint`` is from holding now, in solver units (cm; ANGLE,
    PARALLEL and PERPENDICULAR: radians x 100; a collapsed ANGLE ray: 1e6).

    The ONE measure an agent's constrained edit compares before and after its trial
    (#825), at the committed solve's precision (``APPLY_TOLERANCE_CM``), for EVERY
    constraint type: the positional types and SYMMETRY_* through the solver's own
    residual (``constraint_scalar_residual`` / ``_static_self_residual``),
    PARALLEL/PERPENDICULAR through the shared ``orientation_error_radians`` edge
    definition, and EQUAL through the compared dimensions the panel reads, FIXED as
    the distance of the object's ``pos()`` from its stored target. ``None`` when an
    anchor cannot be resolved (the measure has nothing to compare).
    :func:`constraint_satisfied` is the panel's coarser display test.
    """
    import math

    from open_garden_planner.core.constraints import _static_self_residual

    if scene is None:
        return None
    kind = constraint.constraint_type
    if kind == ConstraintType.FIXED:
        item_id = constraint.anchor_a.item_id
        item = next(
            (it for it in scene.items() if getattr(it, "item_id", None) == item_id), None
        )
        if item is None:
            return None
        if constraint.target_x is None or constraint.target_y is None:
            return 0.0
        return math.hypot(item.pos().x() - constraint.target_x,
                          item.pos().y() - constraint.target_y)
    dlm = scene.dimension_line_manager
    if kind in (ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR):
        alpha_a = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_a.item_id, constraint.anchor_a.anchor_type,
            constraint.anchor_a.anchor_index)
        alpha_b = dlm._compute_edge_angle_for_anchor(
            constraint.anchor_b.item_id, constraint.anchor_b.anchor_type,
            constraint.anchor_b.anchor_index)
        if alpha_a is None or alpha_b is None:
            return None
        off = orientation_error_radians(
            kind, math.radians(alpha_a), math.radians(alpha_b)
        )
        return float(abs(off) * ANGLE_RESIDUAL_SCALE)
    if kind == ConstraintType.EQUAL:
        dim_a = dlm._compute_equal_dim_for_anchor(
            constraint.anchor_a.item_id, constraint.anchor_a.anchor_type,
            constraint.anchor_a.anchor_index)
        dim_b = dlm._compute_equal_dim_for_anchor(
            constraint.anchor_b.item_id, constraint.anchor_b.anchor_type,
            constraint.anchor_b.anchor_index)
        if dim_a is None or dim_b is None:
            return None
        return float(abs(dim_a - dim_b))

    def resolve(anchor: object) -> tuple[float, float] | None:
        point = dlm._resolve_anchor_position(
            anchor.item_id, anchor.anchor_type, anchor.anchor_index,  # type: ignore[attr-defined]
            fallback_to_center=False,
        )
        return None if point is None else (point.x(), point.y())

    pos_a = resolve(constraint.anchor_a)
    pos_b = resolve(constraint.anchor_b)
    if pos_a is None or pos_b is None:
        return None
    pos_c = None
    if constraint.anchor_c is not None:
        pos_c = resolve(constraint.anchor_c)
        if pos_c is None:
            return None
    residual = _static_self_residual(
        constraint, pos_a[0], pos_a[1], pos_b[0], pos_b[1],
        pos_c[0] if pos_c else None, pos_c[1] if pos_c else None,
    )
    return None if residual is None else float(residual)
