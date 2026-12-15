"""Frost-anchor schema and first-frost availability (#1249, ADR-091, FR-TASK-10).

Phase 1 pins four things:
- an optional record-level ``anchor`` key accepts ``last_frost`` (and absence) or
  ``first_frost``; blank/unknown values are refused;
- a record with no ``anchor`` produces byte-identical calendar dates to the old
  last-frost arithmetic (golden over the bundled catalogue);
- a ``first_frost`` window measures from the plan's first-fall frost and is
  absent when the plan has none — never measured from the last frost;
- climate_service and the manual plan climate fields expose a first-frost date
  only where known and never invent one.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import pytest

from open_garden_planner.core.calendar_windows import calendar_windows
from open_garden_planner.core.plan_setup import build_location, location_view
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.plant_data import (
    DEFAULT_FROST_ANCHOR,
    FROST_ANCHOR_FIRST,
    FROST_ANCHOR_LAST,
    PlantSpeciesData,
    frost_anchor_of,
    parse_frost_anchor,
)
from open_garden_planner.services.bundled_species_db import (
    lookup_species,
    merge_calendar_data,
)
from open_garden_planner.services.climate_service import FrostData
from open_garden_planner.services.task_generator import (
    PlanState,
    PlantRowInput,
    build_plan_state,
    generate_calendar_tasks,
    generate_for_date_window,
)

_DATA = (
    Path(__file__).resolve().parents[2]
    / "src/open_garden_planner/resources/data/plant_species.json"
)
GOLDEN_LAST_FROST = datetime.date(2026, 4, 15)
GOLDEN_FIRST_FROST = datetime.date(2026, 10, 15)
#: sha256 over the sorted JSON of every bundled record without an ``anchor`` key
#: (161 records: the 123 pre-existing non-regional records plus the 38 Arizona
#: lower-desert records left calendar-less and without an anchor; 64 records carry
#: 190 windows, the rest none). The three re-anchored Arizona records declare an
#: explicit anchor and are pinned by TestReanchoredArizonaCalendars instead. An absent
#: ``anchor`` must keep reproducing this digest byte for byte.
GOLDEN_WINDOWS_SHA256 = "0da706a3ab2266573909ae44be09f9009ad7589507f41a7870afb3e05dffe18d"
_CALENDAR_DEFS = (
    ("indoor_sow", "indoor_sow_start", "indoor_sow_end"),
    ("direct_sow", "direct_sow_start", "direct_sow_end"),
    ("transplant", "transplant_start", "transplant_end"),
    ("harvest", "harvest_start", "harvest_end"),
)


def _bundled_plants() -> list[dict]:
    return json.loads(_DATA.read_text(encoding="utf-8"))["plants"]


class TestAnchorSchema:
    def test_both_anchors_and_absence_are_accepted(self) -> None:
        assert parse_frost_anchor() == FROST_ANCHOR_LAST == DEFAULT_FROST_ANCHOR
        assert parse_frost_anchor(FROST_ANCHOR_LAST) == FROST_ANCHOR_LAST
        assert parse_frost_anchor(FROST_ANCHOR_FIRST) == FROST_ANCHOR_FIRST
        assert frost_anchor_of({}) == FROST_ANCHOR_LAST
        assert frost_anchor_of({"anchor": FROST_ANCHOR_FIRST}) == FROST_ANCHOR_FIRST

    @pytest.mark.parametrize(
        "value", ["", " ", "first", "first_fall_frost", "LAST_FROST", None, 1, [], {}]
    )
    def test_blank_unknown_and_non_string_anchors_are_refused(self, value: object) -> None:
        with pytest.raises(ValueError, match="Unknown frost anchor"):
            parse_frost_anchor(value)
        with pytest.raises(ValueError, match="Unknown frost anchor"):
            frost_anchor_of({"anchor": value})

    def test_bundled_catalogue_anchor_values_are_valid(self) -> None:
        for rec in _bundled_plants():
            assert frost_anchor_of(rec) in (FROST_ANCHOR_LAST, FROST_ANCHOR_FIRST), rec[
                "scientific_name"
            ]

    def test_record_loader_defaults_absent_anchor_and_keeps_first_frost(self) -> None:
        legacy = PlantSpeciesData.from_dict(
            {"scientific_name": "Foo bar", "common_name": "Foo"}
        )
        assert legacy.anchor == FROST_ANCHOR_LAST
        assert legacy.to_dict()["anchor"] == FROST_ANCHOR_LAST

        record = {
            "scientific_name": "Desertus x",
            "common_name": "Desert X",
            "anchor": FROST_ANCHOR_FIRST,
            "harvest_start": 2,
            "harvest_end": 4,
        }
        species = PlantSpeciesData.from_dict(record)
        assert species.anchor == FROST_ANCHOR_FIRST
        restored = PlantSpeciesData.from_dict(species.to_dict())
        assert restored.anchor == FROST_ANCHOR_FIRST

    def test_record_loader_refuses_blank_or_unknown_anchor(self) -> None:
        for value in ("", "nope", None):
            with pytest.raises(ValueError, match="Unknown frost anchor"):
                PlantSpeciesData.from_dict(
                    {"scientific_name": "Foo bar", "common_name": "Foo", "anchor": value}
                )

    def test_calendar_merge_carries_anchor_from_the_bundled_record(self) -> None:
        merged = merge_calendar_data(
            {"scientific_name": "Foo bar", "common_name": "Foo", "anchor": FROST_ANCHOR_FIRST}
        )
        assert merged["anchor"] == FROST_ANCHOR_FIRST


class TestGoldenCalendarDates:
    def test_records_without_anchor_match_the_old_last_frost_formula_and_digest(self) -> None:
        golden: dict[str, list[list[str]]] = {}
        without_anchor = sorted(
            (r for r in _bundled_plants() if "anchor" not in r),
            key=lambda r: r["scientific_name"],
        )
        # The whole no-anchor catalogue is in the digest, not only the non-regional
        # records: the 38 calendar-less Arizona records are included too.
        assert len(without_anchor) == 161
        assert sum(1 for r in without_anchor if r.get("regions")) == 38
        for rec in without_anchor:
            species = PlantSpeciesData.from_dict(rec)
            assert species.anchor == FROST_ANCHOR_LAST
            actual = [
                [task_type, start.isoformat(), end.isoformat()]
                for task_type, start, end in calendar_windows(
                    lambda field, s=species: getattr(s, field),
                    GOLDEN_LAST_FROST,
                    first_frost=GOLDEN_FIRST_FROST,
                    anchor=species.anchor,
                )
            ]
            expected = []
            for task_type, start_key, end_key in _CALENDAR_DEFS:
                start_weeks, end_weeks = rec.get(start_key), rec.get(end_key)
                if start_weeks is None or end_weeks is None:
                    continue
                expected.append([
                    task_type,
                    (GOLDEN_LAST_FROST + datetime.timedelta(weeks=start_weeks)).isoformat(),
                    (GOLDEN_LAST_FROST + datetime.timedelta(weeks=end_weeks)).isoformat(),
                ])
            assert actual == expected, rec["scientific_name"]
            golden[rec["scientific_name"]] = actual
        assert len(golden) == len(without_anchor)
        assert sum(1 for windows in golden.values() if windows) == 64
        assert sum(len(windows) for windows in golden.values()) == 190
        digest = hashlib.sha256(
            json.dumps(golden, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        assert digest == GOLDEN_WINDOWS_SHA256


class TestFirstFrostWindows:
    def test_calendar_window_measures_from_first_frost_and_is_absent_without_it(self) -> None:
        offsets = {"direct_sow_start": 2, "direct_sow_end": 4}
        assert calendar_windows(
            offsets.get,
            datetime.date(2026, 4, 15),
            first_frost=datetime.date(2026, 10, 15),
            anchor=FROST_ANCHOR_FIRST,
        ) == [
            (
                "direct_sow",
                datetime.date(2026, 10, 29),
                datetime.date(2026, 11, 12),
            )
        ]
        # Last frost present, first frost missing: the window is absent, never
        # measured from the last frost.
        assert calendar_windows(
            offsets.get,
            datetime.date(2026, 4, 15),
            first_frost=None,
            anchor=FROST_ANCHOR_FIRST,
        ) == []

    def test_task_generator_renders_first_frost_window_only_when_plan_has_one(self) -> None:
        row = PlantRowInput(
            "Desert X", "desertus x", direct_sow_start=2, direct_sow_end=4,
            anchor=FROST_ANCHOR_FIRST,
        )
        state = PlanState(
            today=datetime.date(2026, 10, 29),
            year=2026,
            last_frost=datetime.date(2026, 4, 15),
            first_frost=datetime.date(2026, 10, 15),
            plant_rows=(row,),
            actionable_only=False,
        )
        tasks = generate_calendar_tasks(state)
        assert [(t.task_type, t.start_date, t.end_date) for t in tasks] == [
            ("direct_sow", datetime.date(2026, 10, 29), datetime.date(2026, 11, 12))
        ]
        assert generate_calendar_tasks(
            PlanState(
                today=datetime.date(2026, 10, 29),
                year=2026,
                last_frost=datetime.date(2026, 4, 15),
                first_frost=None,
                plant_rows=(row,),
                actionable_only=False,
            )
        ) == []

    def test_build_plan_state_reads_first_fall_frost_and_keeps_plan_wall_year(self) -> None:
        species = {
            "scientific_name": "Desertus x",
            "common_name": "Desert X",
            "anchor": FROST_ANCHOR_FIRST,
            "harvest_start": 2,
            "harvest_end": 4,
        }

        class _Item:
            item_id = "plant-1"
            name = "Desert X"
            object_type = None
            metadata = {"plant_species": species}

        class _Scene:
            def items(self):
                return [_Item()]

        pm = ProjectManager()
        pm.set_location({
            "latitude": 33.45,
            "longitude": -112.07,
            "frost_dates": {
                "last_spring_frost": "04-15",
                "first_fall_frost": "10-15",
            },
        })
        today = datetime.date(2031, 10, 29)
        state = build_plan_state(
            _Scene(), pm, today=today, year=today.year, actionable_only=False
        )
        assert state.first_frost == datetime.date(2031, 10, 15)
        assert state.first_frost_mmdd == "10-15"
        assert state.plant_rows[0].anchor == FROST_ANCHOR_FIRST
        tasks = generate_calendar_tasks(state)
        assert [(t.task_type, t.start_date, t.end_date) for t in tasks] == [
            ("harvest", datetime.date(2031, 10, 29), datetime.date(2031, 11, 12))
        ]
        windowed = generate_for_date_window(
            state, datetime.date(2031, 10, 1), datetime.date(2031, 11, 30)
        )
        assert any(t.task_type == "harvest" and t.start_date == datetime.date(2031, 10, 29)
                   for t in windowed)

        pm.set_location({
            "latitude": 33.45,
            "longitude": -112.07,
            "frost_dates": {"last_spring_frost": "04-15"},
        })
        no_first = build_plan_state(
            _Scene(), pm, today=today, year=today.year, actionable_only=False
        )
        assert no_first.first_frost is None
        assert generate_calendar_tasks(no_first) == []

    def test_info_card_and_phenology_follow_the_first_frost_anchor(self) -> None:
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.phenology import evaluate_phenology
        from open_garden_planner.core.scene3d import Material, Params, Record, Transform
        from open_garden_planner.ui.view3d.info_card import card_facts

        species = {
            "common_name": "Desert X",
            "scientific_name": "Desertus x",
            "anchor": FROST_ANCHOR_FIRST,
            "harvest_start": 2,
            "harvest_end": 4,
        }

        class _Item:
            object_type = ObjectType.PERENNIAL
            metadata = {"plant_species": species}

        location = {"frost_dates": {
            "last_spring_frost": "04-15", "first_fall_frost": "10-15",
        }}
        day = datetime.date(2026, 11, 1)
        facts = card_facts(_Item(), None, day, location)
        assert facts.windows == (
            ("harvest", datetime.date(2026, 10, 29), datetime.date(2026, 11, 12)),
        )
        assert card_facts(
            _Item(), None, day,
            {"frost_dates": {"last_spring_frost": "04-15"}},
        ).windows == ()

        # A malformed anchor is no calendar source, never silently last_frost.
        class _BadItem:
            object_type = ObjectType.PERENNIAL
            metadata = {"plant_species": {**species, "anchor": "not-an-anchor"}}

        assert card_facts(_BadItem(), None, day, location).windows == ()

        record = Record(
            item_id="plant-1",
            kind="TREE",
            shape="circle",
            footprints=(((0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)),),
            transform=Transform(),
            material=Material(key="plant"),
            params=Params({
                "sprite_species": "tomato",
                "harvest_start": 2,
                "harvest_end": 4,
                "calendar_anchor": FROST_ANCHOR_FIRST,
            }),
        )
        ripe = evaluate_phenology(record, day, latitude_deg=33.4, frost_dates={
            "last_spring_frost": "04-15", "first_fall_frost": "10-15",
        })
        assert ripe.ripeness > 0.0
        # Without a first-frost date the anchored window is absent (no fallback
        # to the last spring frost).
        absent = evaluate_phenology(record, day, latitude_deg=33.4, frost_dates={
            "last_spring_frost": "04-15",
        })
        assert absent.ripeness == 0.0


class TestReanchoredArizonaCalendars:
    """The three #1249 Phase 2 windows render the reviewed season in two climates.

    Phoenix-like dates are Mesa's averages in UA Extension AZ1222 Table 1
    (last spring frost 26 February, first fall frost 27 November); the temperate
    plan uses 15 April / 15 October. The four heat-, short-day- or monsoon-limited
    Arizona records stay blank in both.
    """

    PHOENIX_LIKE = (datetime.date(2026, 2, 26), datetime.date(2026, 11, 27))
    TEMPERATE = (datetime.date(2026, 4, 15), datetime.date(2026, 10, 15))

    @staticmethod
    def _windows(
        sci: str,
        last_frost: datetime.date | None,
        first_frost: datetime.date | None,
    ) -> list[tuple[str, datetime.date, datetime.date]]:
        record = lookup_species(sci)
        assert record is not None, sci
        row = PlantRowInput(
            display_name=record["common_name"],
            species_key=sci.casefold(),
            direct_sow_start=record.get("direct_sow_start"),
            direct_sow_end=record.get("direct_sow_end"),
            harvest_start=record.get("harvest_start"),
            harvest_end=record.get("harvest_end"),
            anchor=record.get("anchor", DEFAULT_FROST_ANCHOR),
        )
        state = PlanState(
            today=last_frost or first_frost or datetime.date(2026, 1, 1),
            year=(last_frost or first_frost or datetime.date(2026, 1, 1)).year,
            last_frost=last_frost,
            first_frost=first_frost,
            plant_rows=(row,),
            actionable_only=False,
        )
        return [(t.task_type, t.start_date, t.end_date) for t in generate_calendar_tasks(state)]

    @pytest.mark.parametrize(
        ("sci", "expected"),
        [
            (
                "Abelmoschus esculentus",
                [
                    ("direct_sow", datetime.date(2026, 3, 12), datetime.date(2026, 3, 19)),
                    ("harvest", datetime.date(2026, 5, 21), datetime.date(2026, 6, 25)),
                ],
            ),
            (
                "Cucurbita moschata",
                [
                    ("direct_sow", datetime.date(2026, 3, 5), datetime.date(2026, 3, 12)),
                    ("harvest", datetime.date(2026, 6, 4), datetime.date(2026, 7, 9)),
                ],
            ),
            (
                "Brassica juncea",
                [
                    ("direct_sow", datetime.date(2026, 9, 11), datetime.date(2026, 11, 6)),
                    ("harvest", datetime.date(2026, 10, 16), datetime.date(2026, 12, 25)),
                ],
            ),
        ],
    )
    def test_phoenix_like_plan_lands_in_the_reviewed_season(
        self, sci: str, expected: list[tuple[str, datetime.date, datetime.date]]
    ) -> None:
        assert self._windows(sci, *self.PHOENIX_LIKE) == expected

    @pytest.mark.parametrize(
        ("sci", "expected"),
        [
            (
                "Abelmoschus esculentus",
                [
                    ("direct_sow", datetime.date(2026, 4, 29), datetime.date(2026, 5, 6)),
                    ("harvest", datetime.date(2026, 7, 8), datetime.date(2026, 8, 12)),
                ],
            ),
            (
                "Cucurbita moschata",
                [
                    ("direct_sow", datetime.date(2026, 4, 22), datetime.date(2026, 4, 29)),
                    ("harvest", datetime.date(2026, 7, 22), datetime.date(2026, 8, 26)),
                ],
            ),
            (
                "Brassica juncea",
                [
                    ("direct_sow", datetime.date(2026, 7, 30), datetime.date(2026, 9, 24)),
                    ("harvest", datetime.date(2026, 9, 3), datetime.date(2026, 11, 12)),
                ],
            ),
        ],
    )
    def test_temperate_plan_keeps_the_reviewed_season(
        self, sci: str, expected: list[tuple[str, datetime.date, datetime.date]]
    ) -> None:
        assert self._windows(sci, *self.TEMPERATE) == expected

    def test_desert_warm_season_crops_sow_after_last_frost_and_finish_before_first(self) -> None:
        for sci in ("Abelmoschus esculentus", "Cucurbita moschata"):
            assert lookup_species(sci)["anchor"] == FROST_ANCHOR_LAST
            windows = self._windows(sci, *self.TEMPERATE)
            assert all(start >= self.TEMPERATE[0] for _, start, _ in windows)
            assert all(end < self.TEMPERATE[1] for _, _, end in windows)
            # last_frost-anchored windows do not depend on a first-frost date
            assert self._windows(sci, self.TEMPERATE[0], None) == windows

    def test_mustard_autumn_sowing_requires_first_frost_and_never_lands_in_winter(self) -> None:
        assert lookup_species("Brassica juncea")["anchor"] == FROST_ANCHOR_FIRST
        # Without a first-fall frost date the autumn window is absent, never
        # re-measured from the last spring frost.
        assert self._windows("Brassica juncea", self.TEMPERATE[0], None) == []
        assert self._windows("Brassica juncea", self.PHOENIX_LIKE[0], None) == []
        windows = self._windows("Brassica juncea", *self.TEMPERATE)
        sow_start, sow_end = windows[0][1], windows[0][2]
        assert sow_start < self.TEMPERATE[1] and sow_end < self.TEMPERATE[1]
        assert {sow_start.month, sow_end.month} <= {7, 8, 9}
        harvest_start, harvest_end = windows[1][1], windows[1][2]
        assert harvest_start < self.TEMPERATE[1] < harvest_end

    @pytest.mark.parametrize(
        "sci",
        [
            "Vigna unguiculata",
            "Phaseolus acutifolius",
            "Hibiscus sabdariffa",
            "Pachyrhizus erosus",
        ],
    )
    def test_heat_and_day_length_limited_records_stay_blank_in_both_plans(self, sci: str) -> None:
        assert lookup_species(sci).get("anchor") is None
        assert self._windows(sci, *self.PHOENIX_LIKE) == []
        assert self._windows(sci, *self.TEMPERATE) == []


class TestFirstFrostAvailabilityHasNoInvention:
    def test_climate_service_leaves_first_fall_frost_none_when_no_fall_frost_exists(self) -> None:
        from open_garden_planner.services.climate_service import ClimateService

        svc = ClimateService.__new__(ClimateService)
        dates = [f"2020-{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, 29)]
        temps = [0.0 if d[5:] == "04-15" else 10.0 for d in dates]
        result = svc._compute_frost_data(33.45, -112.07, dates, temps)
        assert result.last_spring_frost == "04-15"
        assert result.first_fall_frost is None

    def test_old_cache_without_first_fall_frost_reads_none(self, tmp_path: Path) -> None:
        from open_garden_planner.services.climate_service import ClimateService

        svc = ClimateService.__new__(ClimateService)
        svc._cache_dir = tmp_path
        key = svc._cache_key(33.5, -112.0)
        (tmp_path / f"{key}.json").write_text(
            json.dumps({
                "cached_at": datetime.datetime.now().isoformat(),
                "last_spring_frost": "04-15",
                "hardiness_zone": "9b",
            }),
            encoding="utf-8",
        )
        loaded = svc._load_cache(33.5, -112.0)
        assert isinstance(loaded, FrostData)
        assert loaded.last_spring_frost == "04-15"
        assert loaded.first_fall_frost is None

    def test_manual_plan_climate_fields_expose_first_frost_only_when_known(self) -> None:
        without = build_location(
            latitude=33.45, longitude=-112.07, last_spring_frost="04-15"
        )
        assert "first_fall_frost" not in without["frost_dates"]
        view_without = location_view(without)
        assert view_without is not None
        assert view_without["first_fall_frost"] is None
        assert view_without["last_spring_frost"] == "04-15"

        with_first = build_location(
            latitude=33.45, longitude=-112.07,
            last_spring_frost="04-15", first_fall_frost="10-15",
        )
        assert with_first["frost_dates"]["first_fall_frost"] == "10-15"
        view_with = location_view(with_first)
        assert view_with is not None
        assert view_with["first_fall_frost"] == "10-15"

    def test_location_lookup_without_first_frost_clears_a_stale_field(self, qtbot) -> None:
        from open_garden_planner.services.climate_service import FrostData
        from open_garden_planner.ui.dialogs.location_dialog import LocationDialog

        dialog = LocationDialog()
        qtbot.addWidget(dialog)
        dialog._spring_frost_edit.setText("05-01")
        dialog._fall_frost_edit.setText("10-20")
        dialog._on_lookup_success(FrostData(
            last_spring_frost="04-15",
            first_fall_frost=None,
            hardiness_zone="9b",
            data_source="open-meteo",
            latitude=33.45,
            longitude=-112.07,
        ))
        assert dialog._spring_frost_edit.text() == "04-15"
        assert dialog._fall_frost_edit.text() == ""
        frost_dates = dialog.location_data.get("frost_dates", {})
        assert "first_fall_frost" not in frost_dates
        assert frost_dates["last_spring_frost"] == "04-15"
