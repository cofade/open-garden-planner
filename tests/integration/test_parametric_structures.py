"""#768 / #769: parametric glasshouse and pergola, in 2D and in 3D.

A GREENHOUSE is a first-class building now: its plan is the item's outline, it
owns a linked ``ROOF_RIDGE`` like a house, and its ridge is anodised aluminium.
A PERGOLA is drawn and built from one layout (``core.pergola``), so the canvas
picture and the 3D frame show the same posts, beams, rafters and purlins.
"""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QStyleOptionGraphicsItem

from open_garden_planner.core.furniture_renderer import (
    get_furniture_svg_path,
    is_furniture_type,
    paints_picture,
)
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.pergola import layout as pergola_layout
from open_garden_planner.core.scene3d.builders import production_registry
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import PolylineItem
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.canvas.roof_ridge_link import (
    GREENHOUSE_RIDGE_COLOUR,
    build_linked_ridge,
    linked_ridge,
)
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from open_garden_planner.ui.widgets.gallery_data import _structure_items
from tests.unit.scene3d_builder_cases import L_SHAPE, covers, polygon_record, rectangle


def _scene_view(qtbot) -> tuple[CanvasScene, CanvasView]:
    scene = CanvasScene(width_cm=2000, height_cm=2000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    return scene, view


def _paint_rect(item: RectangleItem) -> QImage:
    """Paint one rectangle item alone, through its real ``paint`` (no drop shadow:
    the opaque shadow rect would swamp every ink metric)."""
    item.shadows_enabled = False
    rect = item.rect()
    image = QImage(max(int(rect.width()), 1), max(int(rect.height()), 1),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    item.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    return image


def _coverage(image: QImage) -> float:
    total = opaque = 0
    for y in range(image.height()):
        for x in range(image.width()):
            total += 1
            if image.pixelColor(x, y).alpha() > 10:
                opaque += 1
    return opaque / max(total, 1)


def _count_colour(image: QImage, colour: QColor, tolerance: int = 12) -> int:
    found = 0
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() > 10 and max(
                abs(pixel.red() - colour.red()),
                abs(pixel.green() - colour.green()),
                abs(pixel.blue() - colour.blue()),
            ) <= tolerance:
                found += 1
    return found


class TestGreenhouseRidge:
    def test_converting_a_rectangle_gets_an_aluminium_ridge(self, qtbot) -> None:
        scene, view = _scene_view(qtbot)
        rect = RectangleItem(100, 50, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE,
                             layer_id=scene.active_layer.id)
        scene.addItem(rect)
        panel = PropertiesPanel(command_manager=view.command_manager)

        panel._on_property_changed(rect, "object_type", ObjectType.GREENHOUSE)

        ridge = linked_ridge(rect)
        assert isinstance(ridge, PolylineItem)
        assert ridge.metadata.get("ridge_finish") == "aluminium"
        assert ridge.stroke_color == GREENHOUSE_RIDGE_COLOUR
        assert len(view.command_manager._undo_stack) == 1

        # Converting on to a HOUSE repaints it brown and drops the finish flag.
        panel._on_property_changed(rect, "object_type", ObjectType.HOUSE)
        ridge = linked_ridge(rect)
        assert isinstance(ridge, PolylineItem)
        assert "ridge_finish" not in ridge.metadata
        assert ridge.stroke_color != GREENHOUSE_RIDGE_COLOUR

        # ... and undo restores the greenhouse's aluminium ridge.
        view.command_manager.undo()
        ridge = linked_ridge(rect)
        assert isinstance(ridge, PolylineItem)
        assert ridge.metadata.get("ridge_finish") == "aluminium"
        assert ridge.stroke_color == GREENHOUSE_RIDGE_COLOUR

    def test_build_linked_ridge_marks_the_finish(self, qtbot) -> None:
        scene, _view = _scene_view(qtbot)
        greenhouse = RectangleItem(0, 0, 300, 200, object_type=ObjectType.GREENHOUSE,
                                   layer_id=scene.active_layer.id)
        scene.addItem(greenhouse)
        ridge = build_linked_ridge(greenhouse, scene.active_layer.id)
        assert ridge is not None
        assert ridge.get_metadata("ridge_finish") == "aluminium"
        assert ridge.pen().color() == GREENHOUSE_RIDGE_COLOUR

    def test_the_3d_builder_uses_the_live_ridge(self) -> None:
        registry = production_registry()
        natural = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ((-150.0, 0.0), (150.0, 0.0))},
        )
        natural_parts = registry.build(natural)
        assert {part.name for part in natural_parts} == {"frame", "glass"}

        # A ridge dragged across the short axis is the roof's: the framed house
        # cannot show it, so the glass gable roof is built instead (#768).
        edited = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ((0.0, -100.0), (0.0, 100.0))},
        )
        edited_parts = registry.build(edited)
        assert {part.name for part in edited_parts} == {"glass", "roof"}
        # the glass walls and the glass tiles take the item's tint; the
        # aluminium cap/fascia does not (#768)
        assert sum(part.tinted for part in edited_parts) == 2
        assert [part.name for part in edited_parts if not part.tinted] == ["roof"]
        # a tinted part must be neutral: the sink multiplies it by the item colour
        for part in edited_parts:
            if part.tinted:
                assert np.allclose(part.mesh.colors[:, :3], 1.0)
        top = max(float(part.mesh.positions[:, 2].max()) for part in edited_parts)
        assert top == pytest.approx(220.0, rel=1e-4)

    def test_the_canvas_paints_glass_and_aluminium_bars(self, qtbot) -> None:
        item = RectangleItem(0, 0, 300, 200, object_type=ObjectType.GREENHOUSE)
        image = _paint_rect(item)
        assert _coverage(image) > 0.5  # the glass fill
        # the glazing bars and ridge cap are #B0B5B9
        assert _count_colour(image, GREENHOUSE_RIDGE_COLOUR) > 50


def _paint_greenhouse(item, width: int = 300, height: int = 200) -> QImage:
    item.shadows_enabled = False
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    item.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    return image


class TestGreenhouseRoofShape:
    """#1316: a greenhouse's roof style and pitch, in 2D and 3D."""

    def test_default_and_explicit_gable_keep_the_framed_house(self) -> None:
        registry = production_registry()
        ridge = ((-150.0, 0.0), (150.0, 0.0))
        natural = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ridge},
        )
        explicit = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ridge, "roof_style": "gable"},
        )
        natural_parts = registry.build(natural)
        explicit_parts = registry.build(explicit)
        assert [part.name for part in natural_parts] == ["frame", "glass"]
        assert [part.name for part in explicit_parts] == ["frame", "glass"]
        for first, second in zip(natural_parts, explicit_parts, strict=True):
            assert np.array_equal(first.mesh.positions, second.mesh.positions)
            assert np.array_equal(first.mesh.indices, second.mesh.indices)

    @pytest.mark.parametrize("shape", ("rectangle", "polygon"))
    @pytest.mark.parametrize("style", ("gable", "hip", "shed", "flat"))
    def test_explicit_style_and_pitch_build_the_glass_roof_at_height(
        self, style: str, shape: str
    ) -> None:
        registry = production_registry()
        params = {
            "ridge": ((-150.0, 0.0), (150.0, 0.0)),
            "roof_style": style,
            "roof_pitch_deg": 35.0,
            "roof_overhang_cm": 90.0,
        }
        record = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape=shape, params=params
        )
        parts = registry.build(record)
        if style == "gable":
            # 3D review of #1316: a natural gable box keeps the framed glasshouse
            # (kerb, mullions, door), whether the gable is default or explicit.
            assert [part.name for part in parts] == ["frame", "glass"]
            assert parts[0].tinted is False and parts[1].tinted is True
        else:
            assert {part.name for part in parts} == {"glass", "roof"}
            assert sum(part.tinted for part in parts) == 2
            assert [part.name for part in parts if not part.tinted] == ["roof"]
        for part in parts:
            if part.tinted:
                assert np.allclose(part.mesh.colors[:, :3], 1.0)
        top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
        assert top == pytest.approx(220.0, rel=1e-4)

        # The glasshouse keeps its fixed overhang: a stored overhang is ignored.
        stripped = dict(params)
        stripped.pop("roof_overhang_cm")
        same = registry.build(
            polygon_record("GREENHOUSE", rectangle(300.0, 200.0), 220.0,
                           shape=shape, params=stripped)
        )
        assert [(part.name, part.mesh.positions.tolist()) for part in parts] == [
            (part.name, part.mesh.positions.tolist()) for part in same
        ]

    def test_style_and_pitch_change_the_glasshouse_roof_silhouette(self) -> None:
        registry = production_registry()
        # An edited (off-axis) ridge keeps the shared glass-roof builders for every
        # style; a natural box gable is the framed glasshouse (3D-006).
        off_axis = ((-140.0, -40.0), (140.0, 40.0))

        def roof_positions(style: str, pitch: float) -> np.ndarray:
            record = polygon_record(
                "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
                params={
                    "ridge": off_axis,
                    "roof_style": style,
                    "roof_pitch_deg": pitch,
                },
            )
            parts = registry.build(record)
            return next(part.mesh.positions for part in parts if part.name == "roof")

        gable = roof_positions("gable", 35.0)
        hip = roof_positions("hip", 35.0)
        shed = roof_positions("shed", 35.0)
        flat = roof_positions("flat", 35.0)
        assert not np.array_equal(gable, hip)
        assert not np.array_equal(gable, shed)
        assert not np.array_equal(gable, flat)
        assert not np.array_equal(roof_positions("gable", 10.0), roof_positions("gable", 55.0))
        assert not np.array_equal(roof_positions("hip", 10.0), roof_positions("hip", 55.0))

    @pytest.mark.parametrize("style", ("gable", "hip", "shed", "flat"))
    @pytest.mark.parametrize("pitch", (0.0, 15.0, 30.0, 45.0, 60.0))
    def test_no_explicit_greenhouse_roof_has_an_opaque_underside(
        self, style: str, pitch: float
    ) -> None:
        """3D review of #1316: downward-facing roof-slab underside triangles used to
        become an opaque matte-grey ceiling that blocked the glass and cast a solid
        sheet shadow. Only frame/fascia/caps may remain in the untinted roof part."""
        registry = production_registry()
        record = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={
                "ridge": ((-140.0, -40.0), (140.0, 40.0)),
                "roof_style": style,
                "roof_pitch_deg": pitch,
            },
        )
        parts = registry.build(record)
        roof = next(part for part in parts if part.name == "roof")
        normals = roof.mesh.normals[roof.mesh.indices]
        tri_z = normals[:, :, 2].mean(axis=1)
        assert roof.mesh.triangle_count > 0
        assert float(tri_z.min()) >= -1e-3, (style, pitch, float(tri_z.min()))

        # The L-shaped hip fallback had 11/32 downward triangles before the filter.
        l_shape = polygon_record(
            "GREENHOUSE", L_SHAPE, 220.0, shape="polygon",
            params={"roof_style": style, "roof_pitch_deg": 30.0},
        )
        l_roof = next(part for part in registry.build(l_shape) if part.name == "roof")
        l_normals = l_roof.mesh.normals[l_roof.mesh.indices]
        assert float(l_normals[:, :, 2].mean(axis=1).min()) >= -1e-3

    def test_pitch_only_gable_greenhouse_keeps_the_framed_house(self) -> None:
        """3D review of #1316 (3D-006): setting only roof_pitch_deg on a rectangular
        GABLE greenhouse must not drop the kerb, mullions, corner posts and door."""
        registry = production_registry()
        ridge = ((-150.0, 0.0), (150.0, 0.0))
        natural = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ridge},
        )
        pitched = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ridge, "roof_pitch_deg": 35.0},
        )
        gable_pitched = polygon_record(
            "GREENHOUSE", rectangle(300.0, 200.0), 220.0, shape="rectangle",
            params={"ridge": ridge, "roof_style": "gable", "roof_pitch_deg": 35.0},
        )
        natural_parts = registry.build(natural)
        pitched_parts = registry.build(pitched)
        gable_parts = registry.build(gable_pitched)
        assert [part.name for part in pitched_parts] == ["frame", "glass"]
        assert pitched_parts[0].mesh.triangle_count == natural_parts[0].mesh.triangle_count
        assert not np.array_equal(pitched_parts[0].mesh.positions,
                                  natural_parts[0].mesh.positions)
        for first, second in zip(pitched_parts, gable_parts, strict=True):
            assert np.array_equal(first.mesh.positions, second.mesh.positions)
            assert np.array_equal(first.mesh.indices, second.mesh.indices)
        assert max(float(part.mesh.positions[:, 2].max()) for part in pitched_parts) == (
            pytest.approx(220.0, rel=1e-4)
        )

    @pytest.mark.parametrize("pitch", (5.0, 15.0, 35.0, 55.0))
    def test_pitched_gable_glass_roof_always_slopes_up_to_the_ridge(self, pitch: float) -> None:
        """A shallow pitch on a narrow box (3D review of #1316): the eave must sit
        below the glass roof's apex, never invert the slope into the ridge cap."""
        registry = production_registry()
        record = polygon_record(
            "GREENHOUSE", rectangle(300.0, 100.0), 220.0, shape="rectangle",
            params={"roof_pitch_deg": pitch},
        )
        glass = next(part for part in registry.build(record) if part.name == "glass")
        positions = glass.mesh.positions
        eave_z = float(positions[np.abs(positions[:, 1]) > 48.0][:, 2].max())
        apex_z = float(positions[:, 2].max())
        assert apex_z > eave_z + 0.1, (pitch, eave_z, apex_z)

    def test_greenhouse_snapshot_keeps_style_and_pitch_only(self, qtbot) -> None:
        scene, _view = _scene_view(qtbot)
        item = RectangleItem(100, 50, 300, 200, object_type=ObjectType.GREENHOUSE,
                             layer_id=scene.active_layer.id)
        scene.addItem(item)
        item.metadata.update({
            "roof_style": "hip",
            "roof_pitch_deg": 40.0,
            "roof_overhang_cm": 80.0,
            "windows_lit_at_night": True,
        })
        record = snapshot_records(scene)[str(item.item_id)]
        assert record.params["roof_style"] == "hip"
        assert record.params["roof_pitch_deg"] == 40.0
        assert "roof_overhang_cm" not in record.params
        assert "windows_lit" not in record.params

    def test_the_2d_greenhouse_paints_the_same_roof_for_rectangle_and_polygon(self) -> None:
        def picture(shape: str, style: str | None = None) -> QImage:
            if shape == "rectangle":
                item = RectangleItem(0, 0, 300, 200, object_type=ObjectType.GREENHOUSE)
            else:
                item = PolygonItem(
                    [QPointF(0, 0), QPointF(300, 0), QPointF(300, 200), QPointF(0, 200)],
                    object_type=ObjectType.GREENHOUSE,
                )
            if style is not None:
                item.metadata["roof_style"] = style
            return _paint_greenhouse(item)

        default_rect = picture("rectangle")
        default_poly = picture("polygon")
        assert default_rect == default_poly
        assert picture("rectangle", "gable") == default_rect
        assert picture("polygon", "gable") == default_rect

        styles = {style: picture("rectangle", style) for style in ("hip", "shed", "flat")}
        for style, rect_image in styles.items():
            assert picture("polygon", style) == rect_image, style
            assert rect_image != default_rect, f"{style} must change the plan picture"
        assert styles["hip"] != styles["shed"]
        assert styles["shed"] != styles["flat"]
        assert styles["hip"] != styles["flat"]


class TestPergola:
    def test_the_layout_is_one_stack_of_members(self) -> None:
        plan = pergola_layout(400.0, 300.0, 250.0)
        assert plan is not None
        assert (len(plan.posts), len(plan.beams), len(plan.rafters), len(plan.purlins)) == (
            4, 4, 9, 5
        )
        assert plan.post <= 14.0
        assert plan.beam_depth <= 18.0
        assert plan.rafter_width <= 8.0
        assert plan.purlins[0].y0 > -150.0 and plan.purlins[-1].y1 < 150.0
        # the purlins' top IS the item's height, the rafters sit under them
        assert plan.rafter_top + plan.purlin_depth == pytest.approx(250.0)
        assert plan.beam_bottom > 0.0
        # the posts stand inside the footprint
        assert all(abs(post.x1) < 200.0 and abs(post.y1) < 150.0 for post in plan.posts)

    def test_the_canvas_paints_the_layout(self, qtbot) -> None:
        from open_garden_planner.core.scene3d.builders import palette

        item = RectangleItem(0, 0, 400, 300, object_type=ObjectType.PERGOLA)
        image = _paint_rect(item)
        coverage = _coverage(image)
        assert 0.10 < coverage < 0.95, f"an open frame, not a block: {coverage:.2f}"
        # the 3D colours: mid oak beams/rafters, light oak purlins
        assert _count_colour(image, QColor(*palette.PLANK.srgb)) > 50
        assert _count_colour(image, QColor(*palette.OAK_LIGHT.srgb)) > 10

    def test_the_3d_build_uses_the_same_layout(self) -> None:
        plan = pergola_layout(400.0, 300.0, 250.0)
        assert plan is not None
        record = polygon_record("PERGOLA", rectangle(400.0, 300.0), 250.0, shape="rectangle")
        parts = production_registry().build(record)
        assert parts
        meshes = [part.mesh for part in parts]
        for post in plan.posts:
            cx, cy = post.centre
            assert covers(meshes, cx, cy), "every post of the layout is built"
        top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
        assert top == pytest.approx(250.0, rel=1e-4)

    def test_a_pergola_is_no_sprite_any_more(self) -> None:
        assert not is_furniture_type(ObjectType.PERGOLA)
        assert get_furniture_svg_path(ObjectType.PERGOLA) is None
        assert paints_picture(ObjectType.PERGOLA)
        pergolas = [item for item in _structure_items()
                    if item.object_type is ObjectType.PERGOLA]
        assert len(pergolas) == 1
        assert pergolas[0].thumbnail is not None and not pergolas[0].thumbnail.isNull()
