"""Unit tests for CircleItem's growth-aware canopy, selection and spacing visuals (#299, #1309).

The plant's stored footprint (``rect()``/``radius``) is preserved across date
scrubbing so scrubbing never mutates saved geometry, while the rendered canopy,
clickable ``shape()``, selection ellipse and ``⌀`` label all follow the unified
growth-curve resolver (``core/growth_model.py::resolve_plant_display_size``) at
the active plan date. The dashed spacing ring follows ``core/plant_sizing.py``
(user override > pruning cap > species max spread) and stays visible whenever
its radius exceeds the currently rendered canopy.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QStyleOptionGraphicsItem

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items.circle_item import CircleItem

SPECIES_MATURE = {"max_spread_cm": 600.0}


def _tree(qtbot, radius: float = 300.0) -> CircleItem:
    item = CircleItem(500.0, 500.0, radius, object_type=ObjectType.TREE)
    item.metadata["plant_species"] = dict(SPECIES_MATURE)
    return item


def _paint_alone(item: CircleItem, size: int = 800):
    """Render item.paint() to a QImage in isolation (no scene/view, so no
    Y-flip/zoom to account for) and return (image, scale, boundingRect) so
    callers can map item-local coordinates to image pixels.
    """
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    bounding = item.boundingRect()
    scale = size / max(bounding.width(), bounding.height()) * 0.9
    painter.translate(size / 2, size / 2)
    painter.scale(scale, scale)
    painter.translate(-bounding.center().x(), -bounding.center().y())
    item.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    return image, scale, bounding


def _alpha_at(image: QImage, scale: float, bounding, local_x: float, local_y: float, size: int = 800) -> int:
    px = int(size / 2 + scale * (local_x - bounding.center().x()))
    py = int(size / 2 + scale * (local_y - bounding.center().y()))
    return image.pixelColor(px, py).alpha()


def _shadow_only_alpha_at(item: CircleItem, local_x: float, local_y: float) -> int:
    """Alpha attributable ONLY to the decorative drop-shadow at a point --
    an on/off diff, so a caller can't be fooled by the icon's own opacity
    the way a single-render check was (see TestDropShadowTracksTheIcon).
    """
    item._shadows_enabled = True
    on_image, scale, bounding = _paint_alone(item)
    on_alpha = _alpha_at(on_image, scale, bounding, local_x, local_y)
    item._shadows_enabled = False
    off_image, scale, bounding = _paint_alone(item)
    off_alpha = _alpha_at(off_image, scale, bounding, local_x, local_y)
    return max(0, on_alpha - off_alpha)


class TestVisualPlantDiameter:
    def test_no_species_falls_back_to_footprint(self, qtbot) -> None:
        item = CircleItem(500.0, 500.0, 300.0, object_type=ObjectType.TREE)
        assert item._visual_plant_diameter_cm(600.0) == 600.0

    def test_no_growth_data_falls_back_to_footprint(self, qtbot) -> None:
        item = _tree(qtbot)
        assert item._visual_plant_diameter_cm(600.0) == 600.0

    def test_freshly_planted_young_tree_renders_much_smaller_than_footprint(self, qtbot) -> None:
        item = _tree(qtbot)
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 50.0,
        }

        diameter = item._visual_plant_diameter_cm(600.0)

        assert diameter == pytest.approx(50.0, abs=1.0)
        assert diameter < 600.0

    def test_mature_tree_renders_near_footprint_size(self, qtbot) -> None:
        item = _tree(qtbot)
        item.metadata["plant_instance"] = {
            "planting_date": (date.today() - timedelta(days=365 * 45)).isoformat(),
            "current_spread_cm": 50.0,
        }

        diameter = item._visual_plant_diameter_cm(600.0)

        assert diameter == pytest.approx(600.0, abs=2.0)

    def test_oversized_current_measurement_exceeds_footprint(self, qtbot) -> None:
        """A current size recorded larger than the species max is returned
        as-is (already mature) -- see growth_model._grown_dimension.
        """
        item = _tree(qtbot)
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 900.0,
        }

        assert item._visual_plant_diameter_cm(600.0) == 900.0


class TestBoundingRectNeverShrinksBelowFootprint:
    def test_shrunk_visual_diameter_leaves_bounding_rect_byte_identical(self, qtbot) -> None:
        """boundingRect()/sceneBoundingRect() must be EXACTLY unchanged when
        the icon shrinks (not merely "not smaller than the footprint") --
        core/snapping.py and core/alignment.py both build snap targets and
        align/distribute anchors straight off sceneBoundingRect(), so any
        shrink would silently move a "measured" plant's snap points relative
        to an otherwise-identical unmeasured one (issue #299 review: measured
        45 cm of drift per edge on a 6 m tree before this was floored).
        """
        item = _tree(qtbot)
        baseline = item.boundingRect()

        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 10.0,
        }
        shrunk = item.boundingRect()

        assert shrunk == baseline

    def test_oversized_current_measurement_grows_bounding_rect(self, qtbot) -> None:
        """Qt uses boundingRect() for the repaint/hit-test region -- an
        oversized pixmap that isn't reflected here would paint outside the
        advertised rect and risk leaving a ghost (see #218's own lesson).
        """
        item = _tree(qtbot)
        baseline = item.boundingRect()

        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 900.0,
        }
        grown = item.boundingRect()

        assert grown.width() > baseline.width()


class TestDropShadowTracksTheIcon:
    """Render-based regression pin (issue #299 review): a first cut of this
    fix left the decorative drop-shadow keyed to the full mature rect() while
    the icon shrank, so a young plant rendered as a large grey disc with a
    tiny sprite inside it. Every other test in this file asserts against
    private helpers, which stayed green through that regression -- this test
    renders actual pixels so it cannot make the same mistake.

    A prior version of this test used a single-pixel "positive control" that
    was found to be vacuous on a second review round: it passed identically
    with the drop-shadow feature entirely disabled, because the pixel it
    checked was covered by the icon, not the shadow. Both checks below use
    an on/off diff instead, so neither can be satisfied by the icon's own
    opacity.
    """

    def test_shrunk_icon_leaves_no_shadow_at_the_mature_footprints_edge(self, qtbot) -> None:
        item = _tree(qtbot, radius=100.0)  # rect width 200
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 20.0,  # icon radius ~10, far smaller than 100
        }
        rect = item.rect()

        # A point near the edge of the MATURE footprint -- reachable by the
        # pre-fix shadow (drawn at rect()), unreachable by either the shrunk
        # icon or a shadow correctly sized to match it.
        edge_shadow_alpha = _shadow_only_alpha_at(item, rect.center().x() + 90, rect.center().y())

        assert edge_shadow_alpha == 0

    def test_shrunk_icon_still_casts_its_own_smaller_shadow(self, qtbot) -> None:
        """Positive control: the shadow feature does still produce ink
        somewhere near the shrunk icon -- it didn't just vanish, it got
        correctly smaller (empirically located: alpha 40 on, 0 off, just
        past the ~11.5 cm rendered icon radius, well inside the mature
        footprint's edge checked above).
        """
        item = _tree(qtbot, radius=100.0)
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 20.0,
        }
        rect = item.rect()

        near_shadow_alpha = _shadow_only_alpha_at(item, rect.center().x() + 12, rect.center().y())

        assert near_shadow_alpha > 0


class TestFootprintUnaffected:
    def test_footprint_radius_is_unchanged_by_current_spread(self, qtbot) -> None:
        """The spacing footprint must stay at the mature size regardless of
        the visual icon's size -- overlap/companion-distance correctness
        (core/plant_sizing.py) must not regress.
        """
        item = _tree(qtbot, radius=300.0)

        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 10.0,
        }

        assert item.radius == 300.0
        assert item.rect().width() == 600.0


class TestVisualSelectionHitShapeAndHandles:
    """#1309: hit shape, selection annotation and resize handles track visible growth."""

    def test_sapling_shape_does_not_steal_distant_clicks(self, qtbot) -> None:
        from PyQt6.QtCore import QPointF

        item = _tree(qtbot, radius=1500.0)  # 30 m oak footprint
        item.metadata["plant_species"] = {"max_spread_cm": 3000.0, "growth_rate": "slow"}
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 15.0,
        }
        center = item.rect().center()
        assert item.shape().contains(center)
        # 500 cm away is inside the 1500 cm footprint, but must NOT hit a 15 cm sapling.
        assert not item.shape().contains(QPointF(center.x() + 500.0, center.y()))

    def test_seedling_16cm_hit_target_is_reachable_via_scene_queries(self, qtbot) -> None:
        """P0-8: boundingRect must include the 16 cm minimum hit ellipse so scene.itemAt finds it."""
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QTransform

        from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

        scene = CanvasScene(1000.0, 1000.0)
        item = _tree(qtbot, radius=2.0)  # 4 cm seedling
        item.metadata["plant_species"] = {"max_spread_cm": 4.0}
        item.metadata["plant_instance"] = {
            "planting_date": date.today().isoformat(),
            "current_spread_cm": 4.0,
        }
        scene.addItem(item)
        center = item.mapToScene(item.rect().center())
        # At 6.5 cm and 7.0 cm from centre (inside 8 cm min hit radius), real scene queries must hit.
        assert scene.itemAt(QPointF(center.x() + 6.5, center.y()), QTransform()) is item
        assert item in scene.items(QPointF(center.x() + 7.0, center.y()))

    def test_grown_canopy_annotations_and_hidden_resize_handles(self, qtbot) -> None:
        from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

        scene = CanvasScene(4000.0, 4000.0)
        item = _tree(qtbot, radius=50.0)  # small stored footprint (100 cm)
        item.metadata["plant_instance"] = {
            "planting_date": "2021-11-06",
            "current_height_cm": 170.0,
            "current_spread_cm": 100.0,
        }
        scene.addItem(item)
        item.setSelected(True)

        assert item._is_growth_driven() is True
        # Resize handles stay hidden while timeline growth drives the canopy.
        assert all(not h.isVisible() for h in getattr(item, "_resize_handles", []))
        # Diameter annotation reflects the grown canopy (> 2 m), not the 1.00 m rect.
        assert item._diameter_label is not None
        label_text = item._diameter_label._text
        assert "1,00 m" not in label_text and "1.00 m" not in label_text

        # Clearing growth observations restores resize handles immediately.
        item.metadata["plant_instance"] = {"planting_date": "2021-11-06"}
        item.refresh_growth_visuals()
        assert item._is_growth_driven() is False
        assert any(h.isVisible() for h in getattr(item, "_resize_handles", []))

    def test_selected_plant_paints_selection_ellipse_at_grown_canopy_diameter(self, qtbot) -> None:
        """P1-3: painted blue selection ring tracks grown canopy diameter, not stored rect()."""
        from PyQt6.QtGui import QImage, QPainter
        from PyQt6.QtWidgets import QStyle, QStyleOptionGraphicsItem

        from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

        scene = CanvasScene(2000.0, 2000.0)
        # Stored footprint is 600 cm diameter, while grown canopy on plan date is 120 cm.
        item = _tree(qtbot, radius=300.0)
        item.shadows_enabled = False
        today_iso = date.today().isoformat()
        item.metadata["plant_instance"] = {
            "planting_date": today_iso,
            "size_observations": [{"date": today_iso, "spread_cm": 120.0}],
        }
        scene.addItem(item)
        item.setSelected(True)
        visual_d = item._visual_plant_diameter_cm(600.0)
        assert visual_d == pytest.approx(120.0)

        # Hide diagnostic spacing rings so ONLY the selection ellipse contributes blue pixels.
        scene.set_diagnostic_overlays_visible(False)

        # Render the selected item onto an image and check blue selection pixels appear
        # near radius 60 cm (grown canopy) and NOT near radius 300 cm (stored rect).
        img = QImage(700, 700, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        painter = QPainter(img)
        painter.translate(350.0 - item.rect().center().x(), 350.0 - item.rect().center().y())
        opt = QStyleOptionGraphicsItem()
        opt.state |= QStyle.StateFlag.State_Selected
        item.paint(painter, opt, None)
        painter.end()

        def _has_selection_blue_in_annulus(r_lo: float, r_hi: float) -> bool:
            for dx in range(int(r_lo), int(r_hi) + 1):
                c = img.pixelColor(350 + dx, 350)
                if c.alpha() > 80 and c.blue() > c.red() + 60 and c.blue() > 140:
                    return True
            return False

        assert _has_selection_blue_in_annulus(54, 66), "selection ring missing at grown radius 60 cm"
        assert not _has_selection_blue_in_annulus(290, 310), "selection ring painted at stale 300 cm footprint"
