"""Unit tests for ``agent_api.edits`` — the Agent API's edit-tool validation.

Three jobs, mirroring ``test_agent_api_creates.py``:

  * **drift guards** on the object-type name sets this module inlines to stay
    Qt-free — the inlining is only safe because these fail when the real
    ``ObjectType`` definitions move;
  * **validation** of resize dimensions and rotation angles;
  * **the rotation sign convention**, pinned against a real item's measured
    corner position rather than against the stored angle. Issue #267 is the
    reason: a plausible-sounding docstring that mis-stated the coordinate frame
    sent agents the wrong way for a whole release.
"""

from __future__ import annotations

import math

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.agent_api.edits import (
    MAX_ABSOLUTE_ROTATION_DEG,
    PLANT_PARENT_TYPE_NAMES,
    is_plant_parent_type_name,
    normalise_angle_deg,
    require_plant_parent_type,
    validate_resize_request,
    validate_rotation,
    validate_scene_point,
    validate_vertex_index,
)
from open_garden_planner.core.object_types import ObjectType, is_plant_parent_type

_CANVAS = {"canvas_width_cm": 2000.0, "canvas_height_cm": 1500.0}


class TestTypeSetDriftGuards:
    """The inlined name sets must match the real ObjectType definitions."""

    def test_plant_parent_names_match_the_enum(self) -> None:
        assert {
            t.name for t in ObjectType if is_plant_parent_type(t)
        } == PLANT_PARENT_TYPE_NAMES

    def test_trellis_is_a_plant_parent_but_not_a_soil_container(self) -> None:
        """The asymmetry section 8.14 / ADR-017 calls out explicitly: a plant on
        a trellis has a parent but no soil, so set_parent_bed must accept it."""
        from open_garden_planner.core.object_types import SOIL_CONTAINER_TYPES

        assert "TRELLIS" in PLANT_PARENT_TYPE_NAMES
        assert ObjectType.TRELLIS not in SOIL_CONTAINER_TYPES

    def test_pond_is_a_plant_parent_but_not_a_soil_container(self) -> None:
        """#947: a floating water lily is parented to its pond, which has no soil
        readings or soil mismatch — the same non-soil seam as the trellis."""
        from open_garden_planner.core.object_types import SOIL_CONTAINER_TYPES, is_bed_type

        assert "POND_POOL" in PLANT_PARENT_TYPE_NAMES
        assert is_plant_parent_type_name("POND_POOL")
        assert ObjectType.POND_POOL in ObjectType
        assert is_plant_parent_type(ObjectType.POND_POOL)
        assert ObjectType.POND_POOL not in SOIL_CONTAINER_TYPES
        assert is_bed_type(ObjectType.POND_POOL) is False

    def test_min_extent_matches_the_gui_floor(self) -> None:
        """The agent's floor must equal the one the GUI enforces.

        ``edits.py`` inlines 1.0 to stay Qt-free and its comment claims this
        guard exists — a review round found it did not. If ``MINIMUM_SIZE_CM``
        moves, the agent must move with it or it becomes the softer of the two,
        which inverts D2.1's stated ethos.
        """
        from open_garden_planner.agent_api.edits import MIN_EXTENT_CM
        from open_garden_planner.ui.canvas.items.resize_handle import (
            MINIMUM_SIZE_CM,
        )

        assert MIN_EXTENT_CM == MINIMUM_SIZE_CM

    def test_predicate_agrees_with_the_set(self) -> None:
        assert is_plant_parent_type_name("GARDEN_BED")
        assert is_plant_parent_type_name("TRELLIS")
        assert is_plant_parent_type_name("POND_POOL")
        assert not is_plant_parent_type_name("HOUSE")
        assert not is_plant_parent_type_name("NOT_A_REAL_TYPE")

    def test_require_plant_parent_type_names_the_offender_and_the_options(
        self,
    ) -> None:
        require_plant_parent_type("RAISED_BED", "some-id")  # no raise
        with pytest.raises(ValueError, match="HOUSE") as exc:
            require_plant_parent_type("HOUSE", "some-id")
        # The error must list what WOULD work, not just what didn't.
        assert "GARDEN_BED" in str(exc.value)
        assert "TRELLIS" in str(exc.value)


class TestRotationValidation:
    def test_absolute_replaces_and_relative_accumulates(self) -> None:
        assert validate_rotation(90, relative=False, current_angle=90) == 90
        assert validate_rotation(90, relative=True, current_angle=90) == 180

    def test_result_is_normalised_into_0_360(self) -> None:
        assert validate_rotation(90, relative=True, current_angle=300) == 30
        assert validate_rotation(-90, relative=False, current_angle=0) == 270
        assert validate_rotation(360, relative=False, current_angle=0) == 0

    def test_normalise_is_exposed_and_consistent(self) -> None:
        for angle in (-720.0, -1.0, 0.0, 359.9, 360.0, 725.0):
            folded = normalise_angle_deg(angle)
            assert 0.0 <= folded < 360.0
            assert math.isclose((angle - folded) % 360.0, 0.0, abs_tol=1e-9)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_angle_is_refused(self, bad: float) -> None:
        with pytest.raises(ValueError, match="finite"):
            validate_rotation(bad, relative=False, current_angle=0)

    def test_implausibly_large_angle_is_refused_naming_degrees(self) -> None:
        with pytest.raises(ValueError, match="DEGREES"):
            validate_rotation(
                MAX_ABSOLUTE_ROTATION_DEG + 1, relative=False, current_angle=0
            )


class TestResizeValidation:
    def test_round_object_takes_radius_and_returns_the_diameter(self) -> None:
        assert validate_resize_request(
            object_type="TREE",
            is_round=True,
            current_width=100,
            current_height=100,
            radius=75,
            **_CANVAS,
        ) == (150.0, 150.0)

    def test_round_object_refuses_width_height(self) -> None:
        with pytest.raises(ValueError, match="round"):
            validate_resize_request(
                object_type="TREE",
                is_round=True,
                current_width=100,
                current_height=100,
                width=50,
                **_CANVAS,
            )

    def test_round_object_needs_a_radius(self) -> None:
        with pytest.raises(ValueError, match="radius"):
            validate_resize_request(
                object_type="TREE",
                is_round=True,
                current_width=100,
                current_height=100,
                **_CANVAS,
            )

    def test_rectangular_object_refuses_radius(self) -> None:
        with pytest.raises(ValueError, match="rectangular"):
            validate_resize_request(
                object_type="GARDEN_BED",
                is_round=False,
                current_width=100,
                current_height=200,
                radius=50,
                **_CANVAS,
            )

    def test_one_axis_alone_leaves_the_other_unchanged(self) -> None:
        assert validate_resize_request(
            object_type="GARDEN_BED",
            is_round=False,
            current_width=100,
            current_height=200,
            width=150,
            **_CANVAS,
        ) == (150.0, 200.0)
        assert validate_resize_request(
            object_type="GARDEN_BED",
            is_round=False,
            current_width=100,
            current_height=200,
            height=250,
            **_CANVAS,
        ) == (100.0, 250.0)

    def test_no_dimension_at_all_is_refused(self) -> None:
        with pytest.raises(ValueError, match="width"):
            validate_resize_request(
                object_type="GARDEN_BED",
                is_round=False,
                current_width=100,
                current_height=200,
                **_CANVAS,
            )

    @pytest.mark.parametrize("bad", [0.0, -1.0])
    def test_non_positive_extent_is_refused(self, bad: float) -> None:
        with pytest.raises(ValueError, match="greater than 0"):
            validate_resize_request(
                object_type="GARDEN_BED",
                is_round=False,
                current_width=100,
                current_height=200,
                width=bad,
                **_CANVAS,
            )

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_finite_extent_is_refused(self, bad: float) -> None:
        with pytest.raises(ValueError, match="finite"):
            validate_resize_request(
                object_type="GARDEN_BED",
                is_round=False,
                current_width=100,
                current_height=200,
                width=bad,
                **_CANVAS,
            )

    def test_implausible_extent_is_refused_naming_centimetres(self) -> None:
        """The metres-typed-as-centimetres slip, refused with the plan's real
        size in the message — the same bound create_object already applies."""
        with pytest.raises(ValueError, match="CENTIMETRES"):
            validate_resize_request(
                object_type="GARDEN_BED",
                is_round=False,
                current_width=100,
                current_height=200,
                width=100_000,
                **_CANVAS,
            )

    def test_plant_diameter_cap_still_applies_on_resize(self) -> None:
        """A plant's footprint drives a quadratic QImage allocation, so it has a
        tighter absolute cap than the canvas-relative one. Resize must inherit
        it — create_object refusing an absurd plant is no use if resize doesn't."""
        from open_garden_planner.agent_api.creates import _MAX_PLANT_DIAMETER_CM

        big_canvas = {"canvas_width_cm": 100_000.0, "canvas_height_cm": 100_000.0}
        ok = validate_resize_request(
            object_type="TREE",
            is_round=True,
            current_width=100,
            current_height=100,
            radius=_MAX_PLANT_DIAMETER_CM / 2,
            **big_canvas,
        )
        assert ok == (_MAX_PLANT_DIAMETER_CM, _MAX_PLANT_DIAMETER_CM)
        with pytest.raises(ValueError, match="plant"):
            validate_resize_request(
                object_type="TREE",
                is_round=True,
                current_width=100,
                current_height=100,
                radius=(_MAX_PLANT_DIAMETER_CM / 2) + 1,
                **big_canvas,
            )


class TestScenePointValidation:
    def test_finite_reachable_point_round_trips(self) -> None:
        assert validate_scene_point(
            -125.0,
            275.5,
            canvas_width_cm=2000.0,
            canvas_height_cm=1500.0,
        ) == (-125.0, 275.5)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_point_is_refused(self, bad: float) -> None:
        with pytest.raises(ValueError, match="finite"):
            validate_scene_point(
                bad,
                100.0,
                canvas_width_cm=2000.0,
                canvas_height_cm=1500.0,
            )

    def test_one_canvas_of_slack_is_still_accepted_by_the_gross_guard(self) -> None:
        """The reachability guard accepts slack; the CALLER clamps it (#380).

        The gross-input guard is not the clamp. A point up to one canvas beyond
        an edge is accepted here; ``ui/operations/objects.apply_object_move`` then
        clamps the object back onto the canvas. The clamp itself is tested in
        ``test_canvas_bounds.py`` and the agent integration suite.
        """
        assert validate_scene_point(
            -2000.0,
            3000.0,
            canvas_width_cm=2000.0,
            canvas_height_cm=1500.0,
        ) == (-2000.0, 3000.0)

    def test_far_outside_staging_reach_is_refused(self) -> None:
        with pytest.raises(ValueError, match="reachable"):
            validate_scene_point(
                -2000.01,
                100.0,
                canvas_width_cm=2000.0,
                canvas_height_cm=1500.0,
            )


class TestVertexIndexValidation:
    @pytest.mark.parametrize(
        ("operation", "index"),
        [("set", 0), ("set", 3), ("add", 0), ("add", 3), ("add", 4)],
    )
    def test_valid_operation_indices(self, operation: str, index: int) -> None:
        assert (
            validate_vertex_index(index, vertex_count=4, operation=operation) == index
        )

    @pytest.mark.parametrize(
        ("operation", "index"),
        [("set", -1), ("set", 4), ("add", -1), ("add", 5), ("delete", 4)],
    )
    def test_out_of_range_index_names_the_valid_range(
        self, operation: str, index: int
    ) -> None:
        with pytest.raises(ValueError, match="valid range"):
            validate_vertex_index(index, vertex_count=4, operation=operation)

    @pytest.mark.parametrize("bad", [True, 1.0, "1", None])
    def test_index_must_be_a_real_integer(self, bad: object) -> None:
        with pytest.raises(ValueError, match="integer"):
            validate_vertex_index(bad, vertex_count=4, operation="set")  # type: ignore[arg-type]

    @pytest.mark.parametrize(("count", "minimum"), [(3, 3), (2, 2)])
    def test_delete_at_minimum_is_refused(self, count: int, minimum: int) -> None:
        with pytest.raises(ValueError, match="at least"):
            validate_vertex_index(
                0,
                vertex_count=count,
                operation="delete",
                minimum_count=minimum,
            )

    def test_delete_above_minimum_is_allowed(self) -> None:
        assert (
            validate_vertex_index(
                1,
                vertex_count=4,
                operation="delete",
                minimum_count=3,
            )
            == 1
        )


class TestRotationSignConvention:
    """The measured sign convention, pinned so it cannot silently invert.

    Asserted against a real item's CORNER POSITION before and after, not
    against the stored angle: storing 90 tells you nothing about which way the
    object actually turned, and "which way" is the whole contract the tool's
    docstring makes to an agent.
    """

    def test_positive_angle_turns_east_to_north(self, qtbot) -> None:
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
        from open_garden_planner.ui.canvas.items import RectangleItem

        # A long, thin bed: its long axis points EAST (+x) at rotation 0.
        item = RectangleItem(0, 0, 100, 20, object_type=ObjectType.RAISED_BED)
        rect = item.rect()
        east_tip_local = QPointF(
            rect.x() + rect.width(), rect.y() + rect.height() / 2
        )

        before = item.mapToScene(east_tip_local)
        centre_before = item.mapToScene(rect.center())
        assert before.x() > centre_before.x(), "precondition: the tip starts east"

        apply_rotation(item, 90.0)

        after = item.mapToScene(east_tip_local)
        centre_after = item.mapToScene(item.rect().center())

        # The scene frame is CAD Y-up (ADR-002): a LARGER y is further north.
        assert after.y() > centre_after.y() + 1.0, (
            "+90 must send an east-pointing tip NORTH (counter-clockwise). If "
            "this fails the sign convention has inverted, and every "
            "rotate_object docstring is now wrong."
        )
        assert abs(after.x() - centre_after.x()) < 1e-6, (
            "+90 must leave the tip due north of the centre, not off to a side"
        )

    def test_rotation_pivots_about_the_centre_which_does_not_move(
        self, qtbot
    ) -> None:
        from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
        from open_garden_planner.ui.canvas.items import RectangleItem

        item = RectangleItem(300, 400, 100, 20, object_type=ObjectType.RAISED_BED)
        before = item.mapToScene(item.rect().center())
        apply_rotation(item, 37.5)
        after = item.mapToScene(item.rect().center())
        assert abs(after.x() - before.x()) < 1e-6
        assert abs(after.y() - before.y()) < 1e-6


from open_garden_planner.agent_api import edits  # noqa: E402


class TestObjectHeightValidation:
    """``set_object_height``'s number check: positive, finite, within the panel's range."""

    def test_valid_values_pass_through_as_float(self) -> None:
        assert edits.validate_object_height(520) == 520.0
        assert edits.validate_object_height(0.5) == 0.5
        assert edits.validate_object_height(5000) == 5000.0

    def test_null_clears(self) -> None:
        assert edits.validate_object_height(None) is None

    @pytest.mark.parametrize(
        "bad", [0, 0.0, -1, -0.001, 5000.01, 1e9, float("nan"), float("inf"), float("-inf")]
    )
    def test_out_of_range_or_non_finite_is_refused_with_the_range(self, bad: float) -> None:
        with pytest.raises(ValueError, match="5000"):
            edits.validate_object_height(bad)

    @pytest.mark.parametrize("bad", [True, "520", [1]])
    def test_non_numbers_are_refused(self, bad: object) -> None:
        with pytest.raises(ValueError, match="number"):
            edits.validate_object_height(bad)  # type: ignore[arg-type]

    def test_ceiling_is_the_properties_panel_range(self) -> None:
        from open_garden_planner.core import object_height as oh

        assert oh.MAX_EXPLICIT_HEIGHT_CM == 5000.0

    def test_apply_explicit_height_sets_and_clears(self) -> None:
        from types import SimpleNamespace

        from open_garden_planner.core import object_height as oh

        item = SimpleNamespace(metadata={})
        oh.apply_explicit_height(item, 300.0)
        assert oh.explicit_height_cm(item.metadata) == 300.0
        oh.apply_explicit_height(item, None)
        assert oh.METADATA_KEY not in item.metadata
        oh.apply_explicit_height(item, None)  # clearing twice is harmless
