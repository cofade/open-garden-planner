"""#1250 - the Location dialog's plan-region override (ADR-091, FR-PLANT-27)."""

from __future__ import annotations

from open_garden_planner.core.plan_setup import build_location, location_params
from open_garden_planner.core.plant_regions import (
    ARIZONA_LOWER_DESERT,
    REGION_SOURCE_DERIVED,
    REGION_SOURCE_UNSET,
    REGION_SOURCE_USER,
)
from open_garden_planner.ui.dialogs.location_dialog import LocationDialog
from open_garden_planner.ui.plant_region_names import plan_region_label, region_display_name


def _dialog(qtbot, location: dict | None = None) -> LocationDialog:
    dialog = LocationDialog(location=location)
    qtbot.addWidget(dialog)
    return dialog


def _choice_index(combo, region: str | None, source: str) -> int:
    for index in range(combo.count()):
        if combo.itemData(index) == (region, source):
            return index
    raise AssertionError(f"no region choice for {(region, source)!r}")


class TestPlantRegionOverride:
    def test_absent_region_defaults_to_automatic(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 33.45, "longitude": -112.07})
        combo = dialog._region_combo
        assert combo.currentText() == "Automatic from location"
        assert combo.currentData() == (None, REGION_SOURCE_DERIVED)
        data = dialog.location_data
        assert data["region"] is None
        assert data["region_source"] == REGION_SOURCE_DERIVED

    def test_stored_derived_region_preselects_automatic(self, qtbot) -> None:
        dialog = _dialog(
            qtbot,
            {
                "latitude": 33.45,
                "longitude": -112.07,
                "region": ARIZONA_LOWER_DESERT,
                "region_source": REGION_SOURCE_DERIVED,
            },
        )
        combo = dialog._region_combo
        assert combo.currentText() == "Automatic from location"
        assert combo.currentData() == (None, REGION_SOURCE_DERIVED)

    def test_stored_user_region_preselects_the_region(self, qtbot) -> None:
        dialog = _dialog(
            qtbot,
            {
                "latitude": 52.52,
                "longitude": 13.40,
                "region": ARIZONA_LOWER_DESERT,
                "region_source": REGION_SOURCE_USER,
            },
        )
        combo = dialog._region_combo
        assert combo.currentText() == "Arizona lower desert"
        assert combo.currentData() == (ARIZONA_LOWER_DESERT, REGION_SOURCE_USER)
        assert ARIZONA_LOWER_DESERT not in [
            combo.itemText(index) for index in range(combo.count())
        ]
        data = dialog.location_data
        assert data["region"] == ARIZONA_LOWER_DESERT
        assert data["region_source"] == REGION_SOURCE_USER

    def test_user_override_sets_region_and_source(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 52.52, "longitude": 13.40})
        combo = dialog._region_combo
        combo.setCurrentIndex(
            _choice_index(combo, ARIZONA_LOWER_DESERT, REGION_SOURCE_USER)
        )
        data = dialog.location_data
        assert data["region"] == ARIZONA_LOWER_DESERT
        assert data["region_source"] == REGION_SOURCE_USER
        stored = build_location(**location_params(data))
        assert stored["region"] == ARIZONA_LOWER_DESERT
        assert stored["region_source"] == REGION_SOURCE_USER

    def test_not_set_stores_unset_source_and_no_region(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 33.45, "longitude": -112.07})
        combo = dialog._region_combo
        combo.setCurrentIndex(_choice_index(combo, None, REGION_SOURCE_UNSET))
        data = dialog.location_data
        assert "region" not in data
        assert data["region_source"] == REGION_SOURCE_UNSET
        stored = build_location(**location_params(data))
        assert "region" not in stored
        assert stored["region_source"] == REGION_SOURCE_UNSET

    def test_automatic_status_shows_derived_region_or_unknown(self, qtbot) -> None:
        phoenix = _dialog(qtbot, {"latitude": 33.45, "longitude": -112.07})
        assert phoenix._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)
        berlin = _dialog(qtbot, {"latitude": 52.52, "longitude": 13.40})
        assert berlin._region_status.text() == plan_region_label(None) == "Unknown region"
        # Moving the coordinates updates the automatic status; Not set shows unknown.
        berlin._lat_spin.setValue(33.45)
        berlin._lon_spin.setValue(-112.07)
        assert berlin._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)
        combo = berlin._region_combo
        combo.setCurrentIndex(_choice_index(combo, None, REGION_SOURCE_UNSET))
        assert berlin._region_status.text() == "Unknown region"
        combo.setCurrentIndex(
            _choice_index(combo, ARIZONA_LOWER_DESERT, REGION_SOURCE_USER)
        )
        assert berlin._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)

    def test_existing_location_fields_still_round_trip(self, qtbot) -> None:
        location = {
            "latitude": 33.45,
            "longitude": -112.07,
            "elevation_m": 34.0,
            "frost_dates": {
                "last_spring_frost": "04-15",
                "first_fall_frost": "10-20",
                "hardiness_zone": "9b",
            },
            "timezone": "America/Phoenix",
            "region": ARIZONA_LOWER_DESERT,
            "region_source": REGION_SOURCE_USER,
        }
        dialog = _dialog(qtbot, location)
        data = dialog.location_data
        assert data["latitude"] == 33.45
        assert data["longitude"] == -112.07
        assert data["elevation_m"] == 34.0
        assert data["frost_dates"] == location["frost_dates"]
        assert data["timezone"] == "America/Phoenix"
        assert data["region"] == ARIZONA_LOWER_DESERT
        assert data["region_source"] == REGION_SOURCE_USER


class TestRegionStatus:
    def test_automatic_inside_the_low_desert_shows_the_derived_region(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 33.45, "longitude": -112.07})
        assert dialog._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)

    def test_automatic_outside_the_low_desert_shows_unknown(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 52.52, "longitude": 13.405})
        assert dialog._region_status.text() == "Unknown region"
        dialog._lat_spin.setValue(33.45)
        dialog._lon_spin.setValue(-112.07)
        assert dialog._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)

    def test_a_user_choice_shows_the_region_and_not_set_shows_unknown(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 52.52, "longitude": 13.405})
        combo = dialog._region_combo
        combo.setCurrentIndex(_choice_index(combo, ARIZONA_LOWER_DESERT, REGION_SOURCE_USER))
        assert dialog._region_status.text() == region_display_name(ARIZONA_LOWER_DESERT)
        combo.setCurrentIndex(_choice_index(combo, None, REGION_SOURCE_UNSET))
        assert dialog._region_status.text() == "Unknown region"
        assert plan_region_label(None) == "Unknown region"


class TestRegionDisplayName:
    def test_known_region_is_translated_data_not_the_raw_id(self) -> None:
        name = region_display_name(ARIZONA_LOWER_DESERT)
        assert name == "Arizona lower desert"
        assert name != ARIZONA_LOWER_DESERT

    def test_missing_region_has_no_label_and_unknown_gets_a_label(self) -> None:
        assert region_display_name(None) == ""
        assert region_display_name("") == ""
        unknown = region_display_name("future_region")
        assert unknown == "Unknown region"
        assert unknown != "future_region"
        assert plan_region_label(None) == "Unknown region"
        assert plan_region_label("") == "Unknown region"
        assert plan_region_label(ARIZONA_LOWER_DESERT) == "Arizona lower desert"
