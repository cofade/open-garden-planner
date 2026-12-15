"""#945 - the Location dialog names the plan's time zone."""

from __future__ import annotations

from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.ui.dialogs.location_dialog import LocationDialog


def _dialog(qtbot, location: dict | None = None) -> LocationDialog:
    dialog = LocationDialog(location=location)
    qtbot.addWidget(dialog)
    return dialog


class TestStoredZone:
    def test_an_existing_zone_is_selected_and_round_trips(self, qtbot) -> None:
        dialog = _dialog(
            qtbot,
            {
                "latitude": 35.0,
                "longitude": 135.8,
                "timezone": "Asia/Tokyo",
            },
        )
        assert dialog._selected_timezone() == "Asia/Tokyo"
        assert dialog.location_data["timezone"] == "Asia/Tokyo"

    def test_no_zone_means_the_computer(self, qtbot) -> None:
        dialog = _dialog(qtbot, {"latitude": 52.5, "longitude": 13.4})
        assert dialog._selected_timezone() is None
        assert "timezone" not in dialog.location_data

    def test_an_unknown_stored_name_stays_visible(self, qtbot) -> None:
        """A hand-edited plan must show what it holds, not claim the computer's."""
        dialog = _dialog(qtbot, {"latitude": 1.0, "longitude": 2.0,
                                 "timezone": "Mars/Olympus_Mons"})
        assert dialog._selected_timezone() == "Mars/Olympus_Mons"
        assert dialog.location_data["timezone"] == "Mars/Olympus_Mons"

    def test_an_unchanged_unknown_stored_name_does_not_block_accept(
        self, qtbot, monkeypatch
    ) -> None:
        """It is already treated as absent on load; do not trap other edits."""
        dialog = _dialog(qtbot, {"latitude": 1.0, "longitude": 2.0,
                                 "timezone": "Mars/Olympus_Mons"})
        accepted: list[bool] = []
        warnings: list[str] = []
        monkeypatch.setattr(dialog, "accept", lambda: accepted.append(True))
        monkeypatch.setattr(
            QMessageBox, "warning", lambda *_a, **_k: warnings.append("warning")
        )
        dialog._on_accept()
        assert accepted == [True]
        assert warnings == []


class TestTypedZone:
    def test_a_typed_iana_name_is_accepted(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        dialog._tz_combo.setEditText("America/New_York")
        assert dialog._selected_timezone() == "America/New_York"
        assert dialog.location_data["timezone"] == "America/New_York"

    def test_typing_over_a_selected_zone_uses_the_typed_zone(self, qtbot) -> None:
        """The text is the truth; the selected item's data is stale once edited."""
        dialog = _dialog(qtbot, {"timezone": "Europe/Berlin"})
        assert dialog._selected_timezone() == "Europe/Berlin"

        dialog._tz_combo.setEditText("Asia/Tokyo")

        assert dialog._selected_timezone() == "Asia/Tokyo"
        assert dialog.location_data["timezone"] == "Asia/Tokyo"

    def test_a_lookup_does_not_overwrite_a_typed_zone(self, qtbot) -> None:
        from open_garden_planner.services.climate_service import FrostData

        dialog = _dialog(qtbot)
        dialog._tz_combo.setEditText("Europe/Paris")
        dialog._on_timezone_chosen("Europe/Paris")  # what textEdited does
        dialog._on_lookup_success(
            FrostData(
                last_spring_frost="04-15",
                first_fall_frost="10-20",
                hardiness_zone="7b",
                data_source="open-meteo",
                latitude=35.0,
                longitude=135.8,
                timezone="Asia/Tokyo",
            )
        )
        assert dialog._selected_timezone() == "Europe/Paris"

    def test_a_lookup_fills_an_untouched_zone(self, qtbot) -> None:
        from open_garden_planner.services.climate_service import FrostData

        dialog = _dialog(qtbot)
        dialog._on_lookup_success(
            FrostData(
                last_spring_frost="04-15",
                first_fall_frost="10-20",
                hardiness_zone="7b",
                data_source="open-meteo",
                latitude=35.0,
                longitude=135.8,
                timezone="Asia/Tokyo",
            )
        )
        assert dialog._selected_timezone() == "Asia/Tokyo"

    def test_a_lookup_does_not_overwrite_an_explicit_computer_zone(self, qtbot) -> None:
        """"Same as this computer" is a choice, not an untouched field."""
        from open_garden_planner.services.climate_service import FrostData

        dialog = _dialog(qtbot, {"timezone": "Europe/Berlin"})
        dialog._tz_combo.setCurrentIndex(0)
        dialog._on_timezone_chosen(0)  # the user's own click on the first item
        assert dialog._selected_timezone() is None
        dialog._on_lookup_success(
            FrostData(
                last_spring_frost="04-15",
                first_fall_frost="10-20",
                hardiness_zone="7b",
                data_source="open-meteo",
                latitude=35.0,
                longitude=135.8,
                timezone="Asia/Tokyo",
            )
        )
        assert dialog._selected_timezone() is None

    def test_a_second_lookup_updates_an_unmodified_filled_zone(self, qtbot) -> None:
        from open_garden_planner.services.climate_service import FrostData

        dialog = _dialog(qtbot)

        def lookup(zone: str) -> None:
            dialog._on_lookup_success(
                FrostData(
                    last_spring_frost="04-15",
                    first_fall_frost="10-20",
                    hardiness_zone="7b",
                    data_source="open-meteo",
                    latitude=35.0,
                    longitude=135.8,
                    timezone=zone,
                )
            )

        lookup("Asia/Tokyo")
        assert dialog._selected_timezone() == "Asia/Tokyo"
        lookup("America/New_York")
        assert dialog._selected_timezone() == "America/New_York"

    def test_typing_then_selecting_uses_the_selected_zone(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        dialog._tz_combo.setEditText("Asia/Tokyo")
        index = dialog._tz_combo.findData("Europe/Paris")
        assert index > 0

        dialog._tz_combo.setCurrentIndex(index)

        assert dialog._selected_timezone() == "Europe/Paris"
        assert dialog.location_data["timezone"] == "Europe/Paris"

    def test_the_same_as_computer_label_is_compared_case_insensitively(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        label = dialog._tz_combo.itemText(0)
        dialog._tz_combo.setEditText(label.upper())
        assert dialog._selected_timezone() is None

    def test_an_unknown_typed_name_is_refused_with_a_message(
        self, qtbot, monkeypatch
    ) -> None:
        dialog = _dialog(qtbot)
        dialog._tz_combo.setEditText("Nowhere/Special")
        shown: list[tuple[str, str]] = []
        def warning(_parent, title, text, *_args, **_kwargs) -> None:
            shown.append((title, text))

        monkeypatch.setattr(QMessageBox, "warning", warning)
        accepted: list[bool] = []
        monkeypatch.setattr(dialog, "accept", lambda: accepted.append(True))

        dialog._on_accept()

        assert accepted == []
        assert shown and "Nowhere/Special" in shown[0][1]


class TestFrostDateClarity:
    """#1218: a bare MM-DD value must be unmistakable in every locale."""

    def test_the_preview_uses_the_shared_day_month_formatter(self, qtbot, monkeypatch) -> None:
        from open_garden_planner.ui.dialogs import location_dialog

        dialog = _dialog(qtbot)
        monkeypatch.setattr(location_dialog, "format_day_month",
                            lambda day: f"month-day {day.day}")
        assert dialog._frost_date_display("10-12") == "month-day 12"
        assert dialog._frost_date_display("02-29") == "month-day 29"

    def test_the_default_preview_is_a_month_name_not_the_old_dotted_day(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        preview = dialog._frost_date_display("10-12")
        assert "12" in preview and "Oct" in preview
        assert "12. Oct" not in preview  # the old hardcoded German punctuation

    def test_the_preview_is_empty_for_an_invalid_or_empty_value(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        assert dialog._frost_date_display("") == ""
        assert dialog._frost_date_display("02-30") == ""
        assert dialog._frost_date_display("not a date") == ""

    def test_the_preview_updates_as_the_user_types_and_survives_populate(self, qtbot) -> None:
        dialog = _dialog(qtbot, {
            "latitude": 49.9,
            "longitude": 10.9,
            "frost_dates": {
                "last_spring_frost": "04-24",
                "first_fall_frost": "11-09",
                "hardiness_zone": "8a",
            },
        })
        assert dialog._spring_preview.text()
        assert dialog._fall_preview.text()
        dialog._spring_frost_edit.setText("05-05")
        assert dialog._spring_preview.text() == dialog._frost_date_display("05-05")
        dialog._spring_frost_edit.setText("")
        assert dialog._spring_preview.text() == ""

    def test_the_labels_and_placeholder_name_month_day(self, qtbot) -> None:
        dialog = _dialog(qtbot)
        assert "month-day" in dialog._spring_frost_edit.placeholderText()
        labels = [label.text() for label in dialog.findChildren(type(dialog._status_label))]
        assert any("month-day" in text.lower() for text in labels)


def test_region_combo_defaults_to_automatic_and_round_trips(qtbot) -> None:
    from open_garden_planner.core.plant_regions import (
        ARIZONA_LOWER_DESERT,
        REGION_SOURCE_DERIVED,
        REGION_SOURCE_UNSET,
        REGION_SOURCE_USER,
    )

    def index_for(combo, region, source) -> int:
        for i in range(combo.count()):
            if combo.itemData(i) == (region, source):
                return i
        raise AssertionError(f"no item for {(region, source)!r}")

    dialog = _dialog(qtbot, {"latitude": 33.45, "longitude": -112.07})
    combo = dialog._region_combo
    assert combo.currentData() == (None, REGION_SOURCE_DERIVED)
    data = dialog.location_data
    assert data["region"] is None
    assert data["region_source"] == REGION_SOURCE_DERIVED

    combo.setCurrentIndex(
        index_for(combo, ARIZONA_LOWER_DESERT, REGION_SOURCE_USER)
    )
    data = dialog.location_data
    assert data["region"] == ARIZONA_LOWER_DESERT
    assert data["region_source"] == REGION_SOURCE_USER

    combo.setCurrentIndex(index_for(combo, None, REGION_SOURCE_UNSET))
    data = dialog.location_data
    assert data["region_source"] == REGION_SOURCE_UNSET
    assert "region" not in data
