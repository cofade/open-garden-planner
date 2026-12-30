"""What the GUI does to a constrained object, path by path: the specification of #825.

Issue #825 step 2. Before an agent tool may change a constrained object, the GUI's own
behaviour is pinned here, on the unchanged GUI code: for each constraint type and each
user path (arrow-key nudge, the Properties panel's position fields, its size fields,
the rotation handle) the test records which objects moved and by how much, how many
undo steps the gesture left, whether every constraint still holds afterwards (the
Constraints panel's own test, ``constraint_satisfied``) and whether one undo restores
the plan. The agent tools then follow this table (``test_constrained_agent_tools``).

The cases are built in ``constrained_cases``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations.context import OpContext
from tests.integration.constrained_cases import (
    PATHS,
    SETUPS,
    all_satisfied,
    deformable_partner,
    grouped_partner,
    nudge,
    run_path,
)

#: Whether one undo restores a Properties-panel resize whose solve moved a partner.
#: False on the unchanged GUI (the defect, commit d074a566); #825 step 4 made it True.
PANEL_SIZE_UNDO = True


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


# --------------------------------------------------------------------------- the table

EAST = (50.0, 0.0, 0.0, 0.0, 0.0)  # moved 50 cm east, nothing else
WIDER = (0.0, 0.0, 0.0, 50.0, 0.0)  # 50 cm wider, nothing else
TURNED = (0.0, 0.0, 30.0, 0.0, 0.0)  # turned about 30 degrees in place

#: (path, type) -> (changes per object, undo steps, satisfied after, one undo restores).
#: A rotation's angle comes from a real mouse drag (about 30 degrees); compared coarser.
EXPECTED: dict[tuple[str, str], tuple[dict[str, tuple[float, ...]], int, bool, bool]] = {
    # The arrow key: the selection moves, the solver's partners follow, ONE step.
    ("nudge", "DISTANCE"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("nudge", "HORIZONTAL"): ({"A": EAST}, 1, True, True),
    ("nudge", "VERTICAL"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("nudge", "COINCIDENT"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("nudge", "EQUAL"): ({"A": EAST}, 1, True, True),
    ("nudge", "PARALLEL"): ({"A": EAST}, 1, True, True),
    ("nudge", "FIXED"): ({}, 0, True, True),  # a locked object is skipped
    ("nudge", "ANGLE"): ({"A": EAST}, 1, True, True),
    # The Properties panel's position: the same propagation, the same single step.
    ("panel_position", "DISTANCE"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("panel_position", "HORIZONTAL"): ({"A": EAST}, 1, True, True),
    ("panel_position", "VERTICAL"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("panel_position", "COINCIDENT"): ({"A": EAST, "B": EAST}, 1, True, True),
    ("panel_position", "EQUAL"): ({"A": EAST}, 1, True, True),
    ("panel_position", "PARALLEL"): ({"A": EAST}, 1, True, True),
    ("panel_position", "FIXED"): ({}, 0, True, True),  # refused (#552)
    ("panel_position", "ANGLE"): ({"A": EAST}, 1, True, True),
    # The Properties panel's size: a resize, then a solve of the component that was
    # NOT on the undo stack before #825 (one undo left the partner where the solver put
    # it); no EQUAL partner follows (left violated, a known limit).
    ("panel_size", "DISTANCE"): ({"A": (-12.5, 0.0, 0.0, 50.0, 0.0),
                                  "B": (12.5, 0.0, 0.0, 0.0, 0.0)}, 1, True, PANEL_SIZE_UNDO),
    ("panel_size", "HORIZONTAL"): ({"A": WIDER}, 1, True, True),
    ("panel_size", "VERTICAL"): ({"A": (-12.5, 0.0, 0.0, 50.0, 0.0),
                                  "B": (12.5, 0.0, 0.0, 0.0, 0.0)}, 1, True, PANEL_SIZE_UNDO),
    ("panel_size", "COINCIDENT"): ({"A": (-50.0, 0.0, 0.0, 50.0, 0.0)}, 1, True, True),
    ("panel_size", "EQUAL"): ({"A": WIDER}, 1, False, True),
    ("panel_size", "PARALLEL"): ({"A": WIDER}, 1, True, True),
    ("panel_size", "FIXED"): ({"A": WIDER}, 1, True, True),  # the panel does not refuse
    ("panel_size", "ANGLE"): ({"A": WIDER}, 1, True, True),
    # The rotation handle: refused for FIXED and an inter-object PARALLEL; the solver's
    # partner corrections ride in the rotation's one step (#485).
    ("rotation", "DISTANCE"): ({"A": TURNED}, 1, True, True),
    ("rotation", "HORIZONTAL"): ({"A": TURNED}, 1, True, True),
    ("rotation", "VERTICAL"): ({"A": TURNED}, 1, True, True),
    ("rotation", "COINCIDENT"): ({"A": TURNED, "B": (11.6, 57.3, 0.0, 0.0, 0.0)}, 1, True, True),
    ("rotation", "EQUAL"): ({"A": TURNED}, 1, True, True),
    ("rotation", "PARALLEL"): ({}, 0, True, True),
    ("rotation", "FIXED"): ({}, 0, True, True),
    ("rotation", "ANGLE"): ({"A": TURNED}, 1, True, True),
}


def assert_changes(actual: dict[str, tuple[float, ...]],
                   expected: dict[str, tuple[float, ...]], *, rotation: bool) -> None:
    assert set(actual) == set(expected), (actual, expected)
    for name, want in expected.items():
        got = actual[name]
        for index, (g, w) in enumerate(zip(got, want, strict=True)):
            # A real mouse drag lands within a pixel: its angle (and the partner
            # correction that follows from it) is compared coarser.
            tol = (1.5 if index == 2 else 2.0) if rotation else 0.15
            assert abs(g - w) <= tol, (name, got, want)


@pytest.mark.parametrize("kind", list(SETUPS))
@pytest.mark.parametrize("path", PATHS)
def test_gui_path_matrix(ctx: OpContext, qtbot: Any, path: str, kind: str) -> None:
    observed = run_path(ctx, path, kind, qtbot)
    changed, steps, satisfied, restores = EXPECTED[(path, kind)]
    assert_changes(observed["changes"], changed, rotation=path == "rotation")
    assert observed["steps"] == steps
    assert observed["satisfied"] is satisfied
    assert observed["undo_restores"] is restores


def test_a_one_centimetre_nudge_keeps_a_distance(ctx: OpContext, qtbot: Any) -> None:
    """Shift+arrow (1 cm): the live solver's 1 cm tolerance does not swallow the step."""
    observed = run_path(ctx, "nudge", "DISTANCE", qtbot, fine=True)
    assert_changes(observed["changes"], {"A": (1.0, 0.0, 0.0, 0.0, 0.0),
                                         "B": (1.0, 0.0, 0.0, 0.0, 0.0)}, rotation=False)
    assert observed["steps"] == 1 and observed["satisfied"] and observed["undo_restores"]


def _status_messages(ctx: OpContext) -> list[str]:
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    return said


def test_a_constraint_into_a_turned_group_refuses_the_nudge(
    ctx: OpContext, qtbot: Any
) -> None:
    """Was a GUI defect (#825 investigation): the nudge's own solver treated a member's
    group-local ``pos()`` as a scene position, so the member landed off its constraint.
    Since #826 group B the nudge is ``move_objects``, which refuses a constraint that
    reaches into a group: nothing moves, no undo step, a status text says why."""
    a, _b, _group = grouped_partner(ctx)
    before = QPointF(a.pos())
    depth = ctx.command_manager.undo_depth
    said = _status_messages(ctx)
    nudge(ctx, a)
    assert a.pos() == before
    assert ctx.command_manager.undo_depth == depth
    assert said == [ctx.view.nudge_refusal_messages()["constrained_group_member"]]
    assert all_satisfied(ctx)


def test_a_group_holding_a_constrained_member_refuses_the_nudge(
    ctx: OpContext, qtbot: Any
) -> None:
    """Was GUI behaviour before #826 group B: moving the group left a member's constraint
    partner behind, broken. ``move_objects`` refuses it, as it refuses the agent."""
    a, _b, group = grouped_partner(ctx)
    before = QPointF(group.pos())
    depth = ctx.command_manager.undo_depth
    said = _status_messages(ctx)
    nudge(ctx, group)
    assert group.pos() == before
    assert ctx.command_manager.undo_depth == depth
    assert said == [ctx.view.nudge_refusal_messages()["constrained_group_member"]]
    assert all_satisfied(ctx)


def test_the_nudge_moves_a_rigid_partner_in_the_same_step(
    ctx: OpContext, qtbot: Any
) -> None:
    """Was a GUI defect (#825 weak spot 2): the nudge's propagation ignored the
    solver's corrections of a polygon with two constrained corners. Under the
    rigid motion policy (#1317) the polygon keeps its shape, moves with the
    nudge in the same step, and one undo restores its pose."""
    a, poly = deformable_partner(ctx)
    before_vertices = [QPointF(p) for p in poly.polygon()]
    before_pose = (QPointF(poly.pos()), float(poly.rotation()))
    depth = ctx.command_manager.undo_depth
    nudge(ctx, a)
    assert [QPointF(p) for p in poly.polygon()] == before_vertices, (
        "a partner constrained between two items moves rigidly, not by shear"
    )
    assert (QPointF(poly.pos()), float(poly.rotation())) != before_pose
    assert all_satisfied(ctx)
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert [QPointF(p) for p in poly.polygon()] == before_vertices
    assert (QPointF(poly.pos()), float(poly.rotation())) == before_pose
