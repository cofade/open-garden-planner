"""Gallery region filtering and badges (#1250, ADR-091).

The gallery shares the one plant-region visibility rule with the catalogue:
with "My region only" off every record is visible; with it on a scoped record
is hidden unless it matches the plan's region, while an unscoped record stays.
A scoped non-matching tile carries the translated region name as a small badge.
"""

from __future__ import annotations

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.core.tools import ToolType
from open_garden_planner.services.bundled_species_db import lookup_species
from open_garden_planner.ui.plant_region_names import region_display_name
from open_garden_planner.ui.plant_region_state import plant_region_state
from open_garden_planner.ui.widgets.category_dropdown import CategoryDropdown
from open_garden_planner.ui.widgets.gallery_data import (
    GalleryCategory,
    GalleryItem,
    build_toolbar_categories,
    gallery_matches,
)
from open_garden_planner.ui.widgets.global_search import GlobalSearchField


@pytest.fixture(autouse=True)
def _isolated_region_state():
    plant_region_state.reset()
    yield
    plant_region_state.reset()


def _okra_item() -> GalleryItem:
    """A real gallery item for a bundled record scoped to the low desert."""
    return GalleryItem(
        "Okra",
        ToolType.PERENNIAL,
        ObjectType.PERENNIAL,
        species="okra",
    )


def _tomato_item() -> GalleryItem:
    """The real toolbar gallery item for an unscoped (Temperate) record."""
    for category in build_toolbar_categories():
        for item in category.items:
            if item.species == "tomato":
                return item
    raise AssertionError("bundled Tomato gallery item is missing")


def _dropdown(qtbot, *items: GalleryItem) -> CategoryDropdown:
    dropdown = CategoryDropdown(GalleryCategory("Vegetables & Herbs", list(items)))
    qtbot.addWidget(dropdown)
    return dropdown


def _button(dropdown: CategoryDropdown, item: GalleryItem):
    return next(button for button in dropdown._buttons if button.item is item)


def test_fixture_species_cover_scoped_and_unscoped_records() -> None:
    okra_record = lookup_species("okra")
    tomato_record = lookup_species("tomato")
    assert okra_record is not None and okra_record.get("regions") == [ARIZONA_LOWER_DESERT]
    assert tomato_record is not None and not tomato_record.get("regions")


def test_gallery_matches_applies_the_region_filter_only_when_switched_on() -> None:
    okra = _okra_item()
    tomato = _tomato_item()

    # Existing calls with no region arguments keep every record visible.
    assert gallery_matches(okra, "")
    assert gallery_matches(tomato, "")

    # Filter off: both the scoped and the unscoped record stay visible.
    assert gallery_matches(
        okra, "", plan_region=None, my_region_only=False
    )
    assert gallery_matches(
        okra, "", plan_region=ARIZONA_LOWER_DESERT, my_region_only=False
    )

    # Filter on with no plan region: only the unscoped record remains.
    assert not gallery_matches(
        okra, "", plan_region=None, my_region_only=True
    )
    assert gallery_matches(
        tomato, "", plan_region=None, my_region_only=True
    )

    # Filter on with the matching region: both records are visible.
    assert gallery_matches(
        okra, "", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
    )
    assert gallery_matches(
        tomato, "", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
    )


def test_a_dropdown_connects_to_the_region_state_once_not_per_tile(qtbot) -> None:
    """Each dropdown holds one ``PlantRegionState.changed`` slot, not one per tile."""
    items = [_okra_item(), _tomato_item()]
    categories = build_toolbar_categories()
    vegetables = next(c for c in categories if c.name == "Vegetables & Herbs")
    items.extend(vegetables.items[:5])
    before = plant_region_state.receivers(plant_region_state.changed)
    dropdown = _dropdown(qtbot, *items)
    try:
        assert plant_region_state.receivers(plant_region_state.changed) == before + 1
        assert len(dropdown._buttons) >= 7
    finally:
        dropdown.deleteLater()


def test_scoped_tile_shows_translated_region_badge_only_when_not_matching(qtbot) -> None:
    okra = _okra_item()
    tomato = _tomato_item()
    dropdown = _dropdown(qtbot, okra, tomato)
    okra_button = _button(dropdown, okra)
    tomato_button = _button(dropdown, tomato)

    badge = region_display_name(ARIZONA_LOWER_DESERT)
    assert badge == "Arizona lower desert"
    assert badge != ARIZONA_LOWER_DESERT

    # No plan region: the scoped record badges its region, the unscoped does not.
    assert not okra_button._region_label.isHidden()
    assert okra_button._region_label.text() == badge
    assert okra_button._region_label.toolTip() == badge
    assert tomato_button._region_label.isHidden()
    assert tomato_button._region_label.text() == ""

    # Matching plan region: the scoped badge disappears.
    plant_region_state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert okra_button._region_label.isHidden()
    assert okra_button._region_label.text() == ""
    assert tomato_button._region_label.isHidden()

    # Back to an unset plan region: the badge returns.
    plant_region_state.set_plan_region(None)
    assert not okra_button._region_label.isHidden()
    assert okra_button._region_label.text() == badge


def test_dropdown_registers_one_region_state_connection_not_one_per_tile(qtbot) -> None:
    """#1262 review: process-sender cleanup must not need one slot per gallery tile."""
    before = plant_region_state.receivers(plant_region_state.changed)
    dropdown = _dropdown(qtbot, _okra_item(), _tomato_item())
    assert len(dropdown._buttons) == 2
    assert plant_region_state.receivers(plant_region_state.changed) == before + 1


def test_dropdown_region_checkbox_filters_and_syncs_two_widgets(qtbot) -> None:
    first = _dropdown(qtbot, _okra_item(), _tomato_item())
    second = _dropdown(qtbot, _okra_item(), _tomato_item())
    first_okra = _button(first, first._buttons[0].item)
    first_tomato = _button(first, first._buttons[1].item)
    second_okra = _button(second, second._buttons[0].item)
    second_tomato = _button(second, second._buttons[1].item)

    assert first._region_filter.text() == "My region only"
    assert not first._region_filter.isChecked()
    assert not second._region_filter.isChecked()
    assert not first_okra.isHidden() and not first_tomato.isHidden()

    # Checking in one dropdown updates the shared state and the other widget.
    first._region_filter.setChecked(True)
    assert plant_region_state.my_region_only is True
    assert second._region_filter.isChecked()
    assert first_okra.isHidden() and not first_tomato.isHidden()
    assert second_okra.isHidden() and not second_tomato.isHidden()
    assert first_okra._region_label.text() == region_display_name(ARIZONA_LOWER_DESERT)

    # A matching plan region brings the scoped tile back in both dropdowns,
    # without a badge because it now matches.
    plant_region_state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert not first_okra.isHidden() and not first_tomato.isHidden()
    assert not second_okra.isHidden() and not second_tomato.isHidden()
    assert first_okra._region_label.isHidden()
    assert second_okra._region_label.isHidden()

    # Unchecking in the second dropdown turns the shared filter off everywhere.
    second._region_filter.setChecked(False)
    assert plant_region_state.my_region_only is False
    assert not first._region_filter.isChecked()
    assert not first_okra.isHidden() and not first_tomato.isHidden()
    assert not second_okra.isHidden() and not second_tomato.isHidden()
    # The plan region is unchanged, so the matching badge stays hidden.
    assert plant_region_state.plan_region == ARIZONA_LOWER_DESERT
    assert first_okra._region_label.isHidden()

    plant_region_state.set_plan_region(None)
    assert not first_okra._region_label.isHidden()
    assert not second_okra._region_label.isHidden()


def test_global_search_reruns_the_current_search_on_region_state_change(qtbot) -> None:
    okra = _okra_item()
    tomato = _tomato_item()
    field = GlobalSearchField([GalleryCategory("Vegetables & Herbs", [okra, tomato])])
    qtbot.addWidget(field)
    field.show()
    qtbot.waitExposed(field)
    field.setFocus()
    qtbot.waitUntil(field.hasFocus)

    field.setText("okra")
    assert not field._popup.isHidden()
    assert field._popup._list.count() == 1

    # Filter on with no plan region: the scoped hit disappears and the popup hides.
    plant_region_state.set_my_region_only(True)
    assert field._popup.isHidden()

    # Giving the plan the matching region re-runs the search and finds it again.
    plant_region_state.set_plan_region(ARIZONA_LOWER_DESERT)
    assert not field._popup.isHidden()
    assert field._popup._list.count() == 1
    assert field._popup._list.item(0).text() == "Okra"

    # Dropping the plan region while the filter is on hides the scoped hit again;
    # turning the filter off restores the search result.
    plant_region_state.set_plan_region(None)
    assert field._popup.isHidden()
    plant_region_state.set_my_region_only(False)
    assert not field._popup.isHidden()
    assert field._popup._list.count() == 1
