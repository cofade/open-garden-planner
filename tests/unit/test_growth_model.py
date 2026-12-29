"""Unit tests for the biological growth model (US-E8 #263; Gompertz + PCHIP #1309).

Covers:
* Anchored Gompertz S-curves driven by species ``growth_rate`` and object type
* Independent height and spread curves + independent pruning caps (``target_*``)
* Multi-point observation history interpolated with monotone PCHIP (zero overshoot)
* Rate calibration ``k_eff in [0, k_nat]`` with short-span shrinkage and pruning safety
* Half-measured proportional derivation and ``upsert_observation`` / ``remove_observation``
* Legacy ``planting_date`` + ``current_height_cm`` / ``current_spread_cm`` compatibility
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from open_garden_planner.core.growth_model import (
    SAMPLE_DERIVED,
    SAMPLE_FORECAST,
    SAMPLE_INTERPOLATED,
    SAMPLE_OBSERVED,
    SAMPLE_TARGET,
    YEARS_TO_MATURITY_DEFAULT,
    YEARS_TO_MATURITY_TREE,
    current_height_from_metadata,
    current_spread_from_metadata,
    default_horizon_years,
    effective_current_height_cm,
    effective_current_spread_cm,
    evaluate_growth_dimension,
    grown_height_cm,
    grown_spread_cm,
    growth_share,
    natural_gompertz_rate,
    observations_for_dimension,
    planting_date_from_metadata,
    remove_observation,
    sample_growth_curve,
    stamp_default_planting_date,
    upsert_observation,
    years_to_maturity,
)

# Reference perennial species (medium growth rate, 200 cm max).
SPECIES = {"min_height_cm": 30.0, "max_height_cm": 200.0, "growth_rate": "medium"}
PLANTED = {
    "plant_instance": {"planting_date": "2026-04-01", "current_height_cm": 30.0}
}


class TestGompertzAnchoredCurve:
    def test_at_planting_is_the_measured_current_height(self) -> None:
        assert grown_height_cm(SPECIES, PLANTED, date(2026, 4, 1)) == 30.0

    def test_gompertz_curve_value_at_one_and_a_half_years(self) -> None:
        dt = (date(2027, 10, 1) - date(2026, 4, 1)).days / 365.0
        k = natural_gompertz_rate(SPECIES, "height", "PERENNIAL")
        expected = 200.0 * (30.0 / 200.0) ** math.exp(-k * dt)
        value = grown_height_cm(SPECIES, PLANTED, date(2027, 10, 1))
        assert value == pytest.approx(expected, abs=0.05)

    def test_asymptotically_approaches_species_max(self) -> None:
        mid = grown_height_cm(SPECIES, PLANTED, date(2030, 1, 1))
        late = grown_height_cm(SPECIES, PLANTED, date(2045, 1, 1))
        assert mid is not None and late is not None
        assert 30.0 < mid < late <= 200.0
        assert late == pytest.approx(200.0, abs=0.1)

    def test_future_planting_clamps_to_current_height(self) -> None:
        planted = {
            "plant_instance": {
                "planting_date": "2030-01-01",
                "current_height_cm": 30.0,
            }
        }
        assert grown_height_cm(SPECIES, planted, date(2026, 1, 1)) == 30.0

    def test_species_minimum_is_ignored(self) -> None:
        planted = {
            "plant_instance": {
                "planting_date": "2026-04-01",
                "current_height_cm": 150.0,
            }
        }
        assert grown_height_cm(SPECIES, planted, date(2026, 4, 1)) == 150.0

    def test_over_measured_plant_keeps_its_measurement(self) -> None:
        planted = {
            "plant_instance": {
                "planting_date": "2026-04-01",
                "current_height_cm": 250.0,
            }
        }
        assert grown_height_cm(SPECIES, planted, date(2026, 4, 1)) == 250.0
        assert grown_height_cm(SPECIES, planted, date(2040, 1, 1)) == 250.0

    def test_growth_rate_orders_tree_speeds(self) -> None:
        planted = {
            "plant_instance": {
                "planting_date": "2026-01-01",
                "current_height_cm": 100.0,
            }
        }
        day = date(2031, 1, 1)
        slow = grown_height_cm({"max_height_cm": 1000.0, "growth_rate": "slow"}, planted, day, "TREE")
        med = grown_height_cm({"max_height_cm": 1000.0, "growth_rate": "medium"}, planted, day, "TREE")
        fast = grown_height_cm({"max_height_cm": 1000.0, "growth_rate": "fast"}, planted, day, "TREE")
        assert slow is not None and med is not None and fast is not None
        assert 100.0 < slow < med < fast < 1000.0

    def test_oak_acorn_grows_realistically_not_15m_in_five_years(self) -> None:
        oak = {"max_height_cm": 4000.0, "max_spread_cm": 3000.0, "growth_rate": "slow"}
        acorn = {
            "plant_instance": {
                "planting_date": "2026-01-01",
                "current_height_cm": 15.0,
                "current_spread_cm": 15.0,
            }
        }
        y5 = grown_spread_cm(oak, acorn, date(2031, 1, 1), "TREE")
        y10 = grown_spread_cm(oak, acorn, date(2036, 1, 1), "TREE")
        assert y5 is not None and y10 is not None
        assert 40.0 < y5 < 150.0
        assert y5 < y10 < 500.0


class TestPruningCapsAndIndependentCurves:
    def test_height_hits_pruning_cap_while_spread_keeps_growing(self) -> None:
        apple = {"max_height_cm": 800.0, "max_spread_cm": 600.0, "growth_rate": "medium"}
        meta = {
            "plant_instance": {
                "planting_date": "2020-01-01",
                "current_height_cm": 170.0,
                "current_spread_cm": 100.0,
                "target_height_cm": 300.0,
            }
        }
        # By year 5 height has already hit the 300 cm pruning cap and stays flat.
        h5 = grown_height_cm(apple, meta, date(2025, 1, 1), "TREE")
        h15 = grown_height_cm(apple, meta, date(2035, 1, 1), "TREE")
        assert h5 == pytest.approx(300.0)
        assert h15 == pytest.approx(300.0)
        sample15 = evaluate_growth_dimension(apple, meta, date(2035, 1, 1), "height", "TREE")
        assert sample15.is_capped is True

        # Meanwhile spread continues growing independently toward 600 cm.
        w5 = grown_spread_cm(apple, meta, date(2025, 1, 1), "TREE")
        w15 = grown_spread_cm(apple, meta, date(2035, 1, 1), "TREE")
        assert w5 is not None and w15 is not None
        assert 200.0 < w5 < w15 < 600.0

    def test_pruned_bonsai_caps_both_dimensions(self) -> None:
        oak = {"max_height_cm": 4000.0, "max_spread_cm": 3000.0, "growth_rate": "slow"}
        meta = {
            "plant_instance": {
                "planting_date": "2020-01-01",
                "current_height_cm": 15.0,
                "current_spread_cm": 15.0,
                "target_height_cm": 150.0,
                "target_spread_cm": 150.0,
            }
        }
        assert grown_height_cm(oak, meta, date(2060, 1, 1), "TREE") == pytest.approx(150.0)
        assert grown_spread_cm(oak, meta, date(2060, 1, 1), "TREE") == pytest.approx(150.0)
        assert growth_share(meta | {"plant_species": oak}, date(2060, 1, 1), "TREE") == pytest.approx(1.0)

    def test_static_plant_with_target_cap_reports_target_sample(self) -> None:
        oak = {"max_height_cm": 4000.0, "max_spread_cm": 3000.0}
        meta = {"plant_instance": {"target_height_cm": 150.0, "target_spread_cm": 150.0}}
        # No observations => growth curve inactive (None), static evaluator returns target.
        assert grown_height_cm(oak, meta, date(2026, 6, 1), "TREE") is None
        sample = evaluate_growth_dimension(oak, meta, date(2026, 6, 1), "height", "TREE")
        assert sample.value_cm == 150.0
        assert sample.source == SAMPLE_TARGET


class TestObservationsPchipAndCalibration:
    SPECIES = {"max_height_cm": 800.0, "max_spread_cm": 600.0, "growth_rate": "medium"}

    def test_exact_hit_on_control_points_and_monotone_pchip_between(self) -> None:
        meta = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "size_observations": [
                    {"date": "2021-01-01", "height_cm": 100.0, "spread_cm": 80.0},
                    {"date": "2023-01-01", "height_cm": 220.0, "spread_cm": 160.0},
                    {"date": "2026-01-01", "height_cm": 340.0, "spread_cm": 260.0},
                ],
            }
        }
        s0 = evaluate_growth_dimension(self.SPECIES, meta, date(2021, 1, 1), "height", "TREE")
        s1 = evaluate_growth_dimension(self.SPECIES, meta, date(2023, 1, 1), "height", "TREE")
        s2 = evaluate_growth_dimension(self.SPECIES, meta, date(2026, 1, 1), "height", "TREE")
        assert (s0.value_cm, s0.source) == (100.0, SAMPLE_OBSERVED)
        assert (s1.value_cm, s1.source) == (220.0, SAMPLE_OBSERVED)
        assert (s2.value_cm, s2.source) == (340.0, SAMPLE_OBSERVED)

        # Monotone and strictly bounded on every day between 2021 and 2026.
        prev = 100.0
        for step in range(1, 50):
            day = date(2021, 1, 1) + timedelta(days=step * 36)
            sample = evaluate_growth_dimension(self.SPECIES, meta, day, "height", "TREE")
            assert sample.value_cm is not None
            assert sample.value_cm >= prev - 1e-6
            assert 100.0 <= sample.value_cm <= 340.0
            if day not in (date(2023, 1, 1), date(2026, 1, 1)):
                assert sample.source == SAMPLE_INTERPOLATED
            prev = sample.value_cm

    def test_slow_observed_growth_calibrates_slower_future_forecast(self) -> None:
        uncalibrated = {
            "plant_instance": {
                "planting_date": "2026-01-01",
                "current_height_cm": 200.0,
            }
        }
        slow_history = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "size_observations": [
                    {"date": "2021-01-01", "height_cm": 170.0},
                    {"date": "2026-01-01", "height_cm": 200.0},  # barely grew in 5 years
                ],
            }
        }
        future = date(2031, 1, 1)
        base = evaluate_growth_dimension(self.SPECIES, uncalibrated, future, "height", "TREE")
        slow = evaluate_growth_dimension(self.SPECIES, slow_history, future, "height", "TREE")
        assert base.value_cm is not None and slow.value_cm is not None
        assert slow.source == SAMPLE_FORECAST
        assert slow.calibrated_rate_ratio is not None and slow.calibrated_rate_ratio < 0.5
        assert 200.0 < slow.value_cm < base.value_cm

    def test_pruning_drop_never_extrapolates_downward(self) -> None:
        pruned = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "size_observations": [
                    {"date": "2021-01-01", "height_cm": 170.0},
                    {"date": "2024-01-01", "height_cm": 350.0},
                    {"date": "2026-01-01", "height_cm": 250.0},  # hard prune
                ],
            }
        }
        # Between 2024 and 2026 stays bounded within [250, 350] (no undershoot).
        mid = grown_height_cm(self.SPECIES, pruned, date(2025, 1, 1), "TREE")
        assert mid is not None and 250.0 <= mid <= 350.0
        # After 2026: never drops below 250, grows slowly upward.
        y2027 = grown_height_cm(self.SPECIES, pruned, date(2027, 1, 1), "TREE")
        y2031 = grown_height_cm(self.SPECIES, pruned, date(2031, 1, 1), "TREE")
        assert y2027 is not None and y2031 is not None
        assert 250.0 <= y2027 <= y2031

    def test_short_interval_noise_is_damped_toward_natural_rate(self) -> None:
        short = {
            "plant_instance": {
                "planting_date": "2026-04-01",
                "size_observations": [
                    {"date": "2026-04-01", "height_cm": 170.0},
                    {"date": "2026-04-15", "height_cm": 170.0},  # 14 days flat
                ],
            }
        }
        sample = evaluate_growth_dimension(self.SPECIES, short, date(2031, 4, 15), "height", "TREE")
        assert sample.calibrated_rate_ratio is not None
        assert sample.calibrated_rate_ratio > 0.9

    def test_forecast_never_exceeds_natural_rate(self) -> None:
        fast_obs = {
            "plant_instance": {
                "planting_date": "2025-01-01",
                "size_observations": [
                    {"date": "2025-01-01", "height_cm": 100.0},
                    {"date": "2026-01-01", "height_cm": 400.0},  # unrealistically fast jump
                ],
            }
        }
        sample = evaluate_growth_dimension(self.SPECIES, fast_obs, date(2031, 1, 1), "height", "TREE")
        assert sample.calibrated_rate_ratio is not None
        assert sample.calibrated_rate_ratio <= 1.0 + 1e-9

    def test_upsert_and_remove_observations_keep_legacy_anchor_in_sync(self) -> None:
        inst = {
            "planting_date": "2021-11-06",
            "current_height_cm": 170.0,
            "current_spread_cm": 100.0,
        }
        # Adding a measurement in 2026 materialises the 2021 anchor too.
        updated = upsert_observation(
            inst, date(2026, 4, 18), spread_cm=220.0, set_spread=True
        )
        obs = observations_for_dimension({"plant_instance": updated}, "spread")
        assert obs == [(date(2021, 11, 6), 100.0), (date(2026, 4, 18), 220.0)]
        assert updated["current_spread_cm"] == 100.0

        # Updating on the same 2026 date overwrites rather than duplicating.
        updated2 = upsert_observation(
            updated, date(2026, 4, 18), spread_cm=180.0, set_spread=True
        )
        assert observations_for_dimension({"plant_instance": updated2}, "spread") == [
            (date(2021, 11, 6), 100.0),
            (date(2026, 4, 18), 180.0),
        ]

        # Removing the 2026 spread observation restores the 1-point history.
        removed = remove_observation(updated2, date(2026, 4, 18), dimension="spread")
        assert observations_for_dimension({"plant_instance": removed}, "spread") == [
            (date(2021, 11, 6), 100.0)
        ]

        # Removing the planting-date spread clears legacy current_spread_cm too.
        cleared = remove_observation(removed, date(2021, 11, 6), dimension="spread")
        assert observations_for_dimension({"plant_instance": cleared}, "spread") == []
        assert "current_spread_cm" not in cleared

    def test_sample_growth_curve_and_reference(self) -> None:
        meta = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "target_height_cm": 300.0,
                "size_observations": [
                    {"date": "2021-01-01", "height_cm": 170.0},
                    {"date": "2026-01-01", "height_cm": 240.0},
                ],
            }
        }
        active = sample_growth_curve(
            self.SPECIES, meta, date(2021, 1, 1), date(2036, 1, 1), "height", "TREE", steps=20
        )
        ref = sample_growth_curve(
            self.SPECIES,
            meta,
            date(2021, 1, 1),
            date(2036, 1, 1),
            "height",
            "TREE",
            steps=20,
            natural_reference=True,
        )
        assert active[0] == (date(2021, 1, 1), 170.0)
        assert (date(2026, 1, 1), 240.0) in active
        assert active[-1][1] <= 300.0 + 1e-6
        assert ref[-1][1] > 500.0  # uncapped natural reference grows past 300 cm


class TestHalfMeasuredPlants:
    """Measuring ONE dimension must not leave the other at mature size."""

    SPECIES = {"max_height_cm": 800.0, "max_spread_cm": 600.0}

    def test_spread_only_implies_a_height(self) -> None:
        meta = {"plant_instance": {"current_spread_cm": 150.0}}
        assert effective_current_height_cm(self.SPECIES, meta) == pytest.approx(200.0)

    def test_height_only_implies_a_spread(self) -> None:
        meta = {"plant_instance": {"current_height_cm": 200.0}}
        assert effective_current_spread_cm(self.SPECIES, meta) == pytest.approx(150.0)

    def test_derived_sample_is_marked_derived(self) -> None:
        meta = {
            "plant_instance": {
                "planting_date": "2026-04-01",
                "current_height_cm": 200.0,
            }
        }
        sample = evaluate_growth_dimension(self.SPECIES, meta, date(2026, 4, 1), "spread", "TREE")
        assert sample.value_cm == pytest.approx(150.0)
        assert sample.source == SAMPLE_DERIVED

    def test_measured_value_always_wins_over_the_implied_one(self) -> None:
        meta = {
            "plant_instance": {
                "current_height_cm": 400.0,
                "current_spread_cm": 100.0,
            }
        }
        assert effective_current_height_cm(self.SPECIES, meta) == 400.0
        assert effective_current_spread_cm(self.SPECIES, meta) == 100.0

    def test_unmeasured_plant_implies_nothing(self) -> None:
        assert effective_current_height_cm(self.SPECIES, {}) is None
        assert effective_current_spread_cm(self.SPECIES, {}) is None

    def test_implied_value_never_exceeds_the_species_max(self) -> None:
        meta = {"plant_instance": {"current_spread_cm": 5000.0}}
        assert effective_current_height_cm(self.SPECIES, meta) == 800.0


class TestGrowthDisengages:
    """None => the height resolver falls back to current-else-target-else-mature."""

    def test_no_planting_date_is_none(self) -> None:
        no_date = {"plant_instance": {"current_height_cm": 30.0}}
        assert grown_height_cm(SPECIES, no_date, date(2027, 1, 1)) is None
        assert grown_height_cm(SPECIES, {}, date(2027, 1, 1)) is None
        assert grown_height_cm(SPECIES, None, date(2027, 1, 1)) is None

    def test_no_current_height_is_none(self) -> None:
        dated_only = {"plant_instance": {"planting_date": "2026-04-01"}}
        assert grown_height_cm(SPECIES, dated_only, date(2027, 1, 1)) is None

    def test_no_species_max_is_none(self) -> None:
        assert grown_height_cm({}, PLANTED, date(2027, 1, 1)) is None


class TestMaturityHorizon:
    def test_tree_default_ten_years(self) -> None:
        assert years_to_maturity({}, "TREE") == YEARS_TO_MATURITY_TREE

    def test_perennial_default_three_years(self) -> None:
        assert years_to_maturity({}, "SHRUB") == YEARS_TO_MATURITY_DEFAULT
        assert years_to_maturity({}, "PERENNIAL") == YEARS_TO_MATURITY_DEFAULT

    def test_days_to_maturity_wins_over_defaults(self) -> None:
        assert years_to_maturity(
            {"days_to_maturity_min": 365, "days_to_maturity_max": 365}, "SHRUB"
        ) == pytest.approx(1.0)

    def test_days_to_maturity_never_shortcuts_a_tree(self) -> None:
        assert years_to_maturity(
            {"days_to_maturity_min": 150, "days_to_maturity_max": 150}, "TREE"
        ) == YEARS_TO_MATURITY_TREE

    def test_annual_cycle_without_days_via_real_serializer(self) -> None:
        from open_garden_planner.models.plant_data import (
            PlantCycle,
            PlantSpeciesData,
        )

        species = PlantSpeciesData(
            scientific_name="Lactuca sativa",
            common_name="Lettuce",
            cycle=PlantCycle.ANNUAL,
            max_height_cm=30.0,
        ).to_dict()
        assert "cycle" in species and "plant_cycle" not in species
        horizon = years_to_maturity(species, "PERENNIAL")
        assert horizon == pytest.approx(150.0 / 365.0)

    def test_annual_ramps_within_the_season(self) -> None:
        annual = {
            "max_height_cm": 120.0,
            "days_to_maturity_min": 60,
            "days_to_maturity_max": 80,
        }
        planted = {
            "plant_instance": {
                "planting_date": "2026-05-01",
                "current_height_cm": 10.0,
            }
        }
        mid = grown_height_cm(annual, planted, date(2026, 6, 5))
        full = grown_height_cm(annual, planted, date(2026, 8, 1))
        assert mid is not None and full is not None
        assert 10.0 < mid < full <= 120.0
        assert full > 115.0  # ~99 % mature past 70-day horizon

    def test_default_horizon_scales_with_type_and_rate(self) -> None:
        assert default_horizon_years({"growth_rate": "slow"}, "TREE") == 25.0
        assert default_horizon_years({"growth_rate": "medium"}, "TREE") == 15.0
        assert default_horizon_years({"growth_rate": "fast"}, "TREE") == 10.0
        assert default_horizon_years({"cycle": "annual"}, "PERENNIAL") <= 1.0


class TestSpread:
    def test_spread_follows_gompertz_from_current_spread(self) -> None:
        species = {"min_spread_cm": 50.0, "max_spread_cm": 400.0, "growth_rate": "medium"}
        planted = {
            "plant_instance": {
                "planting_date": "2026-01-01",
                "current_spread_cm": 50.0,
            }
        }
        at_half = grown_spread_cm(species, planted, date(2027, 7, 2))
        at_late = grown_spread_cm(species, planted, date(2034, 1, 1))
        assert at_half is not None and at_late is not None
        assert 50.0 < at_half < at_late <= 400.0
        assert at_late > 380.0

    def test_no_current_spread_is_none(self) -> None:
        species = {"max_spread_cm": 300.0}
        planted = {"plant_instance": {"planting_date": "2026-01-01"}}
        assert grown_spread_cm(species, planted, date(2026, 1, 1)) is None


class TestMetadataAccessors:
    def test_planting_date_parsing(self) -> None:
        assert planting_date_from_metadata(
            {"plant_instance": {"planting_date": "2026-04-01"}}
        ) == date(2026, 4, 1)
        assert planting_date_from_metadata(
            {"plant_instance": {"planting_date": "garbage"}}
        ) is None
        assert planting_date_from_metadata({"plant_instance": {}}) is None
        assert planting_date_from_metadata(None) is None

    def test_current_size_accessors(self) -> None:
        meta = {
            "plant_instance": {
                "current_height_cm": 120.0,
                "current_spread_cm": 80.0,
            }
        }
        assert current_height_from_metadata(meta) == 120.0
        assert current_spread_from_metadata(meta) == 80.0

    def test_current_size_rejects_zero_and_junk(self) -> None:
        assert current_height_from_metadata(
            {"plant_instance": {"current_height_cm": 0}}
        ) is None
        assert current_height_from_metadata(
            {"plant_instance": {"current_height_cm": None}}
        ) is None
        assert current_height_from_metadata(
            {"plant_instance": {"current_height_cm": True}}
        ) is None
        assert current_height_from_metadata({}) is None
        assert current_height_from_metadata(None) is None


class TestDefaultPlantingDateStamp:
    def test_stamps_today_when_absent(self) -> None:
        metadata: dict = {}
        stamp_default_planting_date(metadata, date(2026, 7, 23))
        assert metadata["plant_instance"]["planting_date"] == "2026-07-23"

    def test_never_overwrites_an_existing_date(self) -> None:
        metadata = {"plant_instance": {"planting_date": "2020-03-01"}}
        stamp_default_planting_date(metadata, date(2026, 7, 23))
        assert metadata["plant_instance"]["planting_date"] == "2020-03-01"

    def test_preserves_other_instance_keys(self) -> None:
        metadata = {"plant_instance": {"current_height_cm": 150.0}}
        stamp_default_planting_date(metadata, date(2026, 7, 23))
        assert metadata["plant_instance"]["current_height_cm"] == 150.0
        assert metadata["plant_instance"]["planting_date"] == "2026-07-23"

    def test_none_metadata_is_a_noop(self) -> None:
        stamp_default_planting_date(None, date(2026, 7, 23))


class TestReviewRegressions1309:
    def test_biological_constants_match_owner_spec(self) -> None:
        from open_garden_planner.core.growth_model import (
            natural_gompertz_rate,
        )

        assert natural_gompertz_rate({"growth_rate": "fast"}, "height", "TREE") == pytest.approx(0.32)
        assert natural_gompertz_rate({"growth_rate": "fast"}, "spread", "TREE") == pytest.approx(0.25)
        assert natural_gompertz_rate({"growth_rate": "medium"}, "height", "TREE") == pytest.approx(0.20)
        assert natural_gompertz_rate({"growth_rate": "medium"}, "spread", "TREE") == pytest.approx(0.15)
        assert natural_gompertz_rate({"growth_rate": "slow"}, "height", "TREE") == pytest.approx(0.10)
        assert natural_gompertz_rate({"growth_rate": "slow"}, "spread", "TREE") == pytest.approx(0.08)

        # Annual (~60 days) reaches ~95 % of mature size at days_to_maturity.
        annual_sp = {
            "cycle": "annual",
            "days_to_maturity_min": 60,
            "days_to_maturity_max": 60,
            "max_height_cm": 100.0,
        }
        meta = {
            "plant_instance": {
                "planting_date": "2026-04-01",
                "current_height_cm": 8.0,
            }
        }
        at_mat = grown_height_cm(annual_sp, meta, date(2026, 5, 31), "PERENNIAL")
        assert at_mat is not None
        assert 93.0 <= at_mat <= 96.5

    def test_back_projection_never_overflows_on_fast_annual_across_full_date_range(self) -> None:
        from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE

        radish = {
            "cycle": "annual",
            "days_to_maturity_min": 30,
            "days_to_maturity_max": 30,
            "max_height_cm": 30.0,
            "max_spread_cm": 20.0,
        }
        meta = {
            "plant_instance": {
                "planting_date": "2010-01-01",
                "size_observations": [{"date": "2026-04-18", "height_cm": 12.0, "spread_cm": 10.0}],
            }
        }
        for day in (MIN_PLAN_DATE, date(2010, 1, 1), date(2020, 6, 1), date(2026, 4, 18), MAX_PLAN_DATE):
            h = evaluate_growth_dimension(radish, meta, day, "height", "PERENNIAL")
            w = evaluate_growth_dimension(radish, meta, day, "spread", "PERENNIAL")
            assert h.value_cm is not None and h.value_cm > 0
            assert w.value_cm is not None and w.value_cm > 0

    def test_effective_target_helpers_and_unified_display_resolver(self) -> None:
        from open_garden_planner.core.growth_model import (
            effective_target_height_cm,
            effective_target_spread_cm,
            normalize_plant_instance_growth,
            resolve_plant_display_size,
        )

        sp = {"max_height_cm": 800.0, "max_spread_cm": 600.0}
        assert effective_target_height_cm(sp, {}) == 800.0
        assert effective_target_spread_cm(sp, {}) == 600.0
        capped = {"plant_instance": {"target_height_cm": 300.0, "target_spread_cm": 400.0}}
        assert effective_target_height_cm(sp, capped) == 300.0
        assert effective_target_spread_cm(sp, capped) == 400.0

        # Undated static measured spread locks 2D/3D to 100 cm (not fallback 600 cm).
        undated_measured = {"plant_instance": {"current_spread_cm": 100.0}}
        res_m = resolve_plant_display_size(sp, undated_measured, date(2026, 4, 18), "TREE", fallback_spread_cm=600.0)
        assert res_m.spread_cm == 100.0
        assert res_m.spread_locked_by_details is True
        assert res_m.growth_driven is False

        # Static target cap locks 2D/3D to 150 cm (no ineffective resize handles).
        res_c = resolve_plant_display_size(
            sp, {"plant_instance": {"target_spread_cm": 150.0}}, date(2026, 4, 18), "TREE", fallback_spread_cm=600.0
        )
        assert res_c.spread_cm == 150.0
        assert res_c.spread_locked_by_details is True

        # Pure static species plant allows 2D canvas resizing.
        res_s = resolve_plant_display_size(sp, {}, date(2026, 4, 18), "TREE", fallback_spread_cm=600.0)
        assert res_s.spread_cm == 600.0
        assert res_s.spread_locked_by_details is False

        # Sparse species with 2+ observations still interpolates without discarding data.
        sparse_meta = {
            "plant_instance": {
                "size_observations": [
                    {"date": "2024-01-01", "height_cm": 100.0},
                    {"date": "2026-01-01", "height_cm": 200.0},
                ]
            }
        }
        res_sparse = resolve_plant_display_size({}, sparse_meta, date(2025, 1, 1), "TREE")
        assert res_sparse.height_cm == pytest.approx(150.0, abs=1.0)
        assert res_sparse.growth_driven is True

        # Normalization keeps planting-date observation and legacy current_* consistent.
        norm = normalize_plant_instance_growth(
            {
                "planting_date": "2021-11-06",
                "current_spread_cm": 100.0,
                "size_observations": [{"date": "2021-11-06", "spread_cm": 40.0}],
            },
            explicit_observations=True,
        )
        assert norm["current_spread_cm"] == 40.0

    def test_back_projection_continuity_no_cliff(self) -> None:
        """P0-6: 30-day annual measured at 99.9 cm on Apr 18 must back-project smoothly."""
        annual = {
            "cycle": "annual",
            "days_to_maturity_min": 30,
            "days_to_maturity_max": 30,
            "max_height_cm": 100.0,
        }
        meta = {
            "plant_instance": {
                "planting_date": "2026-03-01",
                "size_observations": [{"date": "2026-04-18", "height_cm": 99.9}],
            }
        }
        mar18 = evaluate_growth_dimension(annual, meta, date(2026, 3, 18), "height", "PERENNIAL").value_cm
        mar19 = evaluate_growth_dimension(annual, meta, date(2026, 3, 19), "height", "PERENNIAL").value_cm
        assert mar18 is not None and mar19 is not None
        assert mar18 == pytest.approx(94.53, abs=0.2)
        assert mar19 == pytest.approx(95.18, abs=0.2)
        assert mar19 - mar18 < 2.0  # no 90 cm cliff

    def test_subnormal_positive_anchor_never_crashes_calibration_or_projection(self) -> None:
        """P0-7: subnormal 5e-324 accepted by validator must yield finite positive curve."""
        sp = {"max_height_cm": 600.0, "growth_rate": "medium"}
        meta_two = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "size_observations": [
                    {"date": "2021-01-01", "height_cm": 5e-324},
                    {"date": "2026-01-01", "height_cm": 100.0},
                ],
            }
        }
        s_future = evaluate_growth_dimension(sp, meta_two, date(2030, 1, 1), "height", "TREE")
        assert s_future.value_cm is not None and s_future.value_cm > 100.0

        meta_one = {
            "plant_instance": {
                "planting_date": "2021-01-01",
                "size_observations": [{"date": "2021-01-01", "height_cm": 5e-324}],
            }
        }
        s_one = evaluate_growth_dimension(sp, meta_one, date(2026, 1, 1), "height", "TREE")
        assert s_one.value_cm is not None and s_one.value_cm > 0.0

    def test_undated_static_chart_and_atomic_move_preserve_measurements(self) -> None:
        """P0-2 & P0-10: undated static tree plots 170 cm; moving/removing an added point keeps statics."""
        from open_garden_planner.core.growth_model import (
            move_observation,
            remove_observation,
            sample_growth_curve,
            upsert_observation,
        )

        sp = {"max_height_cm": 800.0, "max_spread_cm": 600.0}
        inst = {"current_height_cm": 170.0, "current_spread_cm": 100.0}
        samples = sample_growth_curve(
            sp, {"plant_instance": inst}, date(2026, 1, 1), date(2036, 1, 1), "height", "TREE"
        )
        assert samples and all(v == pytest.approx(170.0) for _, v in samples)

        added = upsert_observation(inst, date(2026, 6, 21), spread_cm=70.0, set_spread=True)
        moved = move_observation(added, date(2026, 6, 21), date(2026, 6, 22), "spread", 75.0)
        assert moved["current_height_cm"] == 170.0
        assert moved["current_spread_cm"] == 100.0
        assert moved["size_observations"] == [{"date": "2026-06-22", "spread_cm": 75.0}]

        removed = remove_observation(moved, date(2026, 6, 22), dimension="spread")
        assert removed["current_height_cm"] == 170.0
        assert removed["current_spread_cm"] == 100.0
        assert "size_observations" not in removed

    def test_speciesless_single_observation_resolves_object_height(self) -> None:
        """P0-5: species-less tree with one dated 290 cm observation resolves to 290 cm."""
        from open_garden_planner.core.object_height import SOURCE_CURRENT, resolve_height

        meta = {
            "plant_instance": {
                "size_observations": [{"date": "2026-04-18", "height_cm": 290.0}]
            }
        }
        h, src = resolve_height("TREE", meta, date(2026, 4, 18))
        assert h == pytest.approx(290.0)
        assert src == SOURCE_CURRENT

    @pytest.mark.perf
    def test_prepared_curve_samples_500_observations_quickly(self) -> None:
        """P1-2: sampling 500 observations runs O(N + M log N), not O(N^2)."""
        import time
        from datetime import timedelta

        from open_garden_planner.core.growth_model import sample_growth_curve

        start = date(2020, 1, 1)
        obs = [
            {"date": (start + timedelta(days=i * 3)).isoformat(), "height_cm": 50.0 + i * 0.5}
            for i in range(500)
        ]
        meta = {"plant_instance": {"planting_date": start.isoformat(), "size_observations": obs}}
        sp = {"max_height_cm": 800.0, "growth_rate": "medium"}
        t0 = time.perf_counter()
        pts = sample_growth_curve(sp, meta, start, date(2035, 1, 1), "height", "TREE", steps=80)
        elapsed = time.perf_counter() - t0
        assert len(pts) >= 500
        assert elapsed < 0.25

    def test_growth_sample_source_vocabulary_matches_public_contract(self) -> None:
        """All GrowthSample.source values belong to the closed 7-value public contract."""
        from open_garden_planner.core.growth_model import (
            VALID_SAMPLE_SOURCES,
            evaluate_growth_dimension,
            resolve_plant_display_size,
        )

        expected_vocab = {
            "observed",
            "interpolated",
            "forecast",
            "derived",
            "target",
            "species",
            "none",
        }
        assert expected_vocab == VALID_SAMPLE_SOURCES
        sp = {"max_height_cm": 500.0, "max_spread_cm": 400.0, "growth_rate": "medium"}
        day = date(2026, 4, 18)
        cases = [
            # Undated static current measurement -> "observed" (never "current")
            evaluate_growth_dimension(sp, {"plant_instance": {"current_height_cm": 170.0}}, day, "height", "TREE"),
            # Derived from other dimension -> "derived"
            evaluate_growth_dimension(sp, {"plant_instance": {"current_height_cm": 170.0}}, day, "spread", "TREE"),
            # Dated exact observation -> "observed"
            evaluate_growth_dimension(
                sp,
                {"plant_instance": {"planting_date": "2024-04-18", "current_height_cm": 100.0}},
                date(2024, 4, 18),
                "height",
                "TREE",
            ),
            # Between observations -> "interpolated"
            evaluate_growth_dimension(
                sp,
                {
                    "plant_instance": {
                        "planting_date": "2024-01-01",
                        "size_observations": [
                            {"date": "2024-01-01", "height_cm": 100.0},
                            {"date": "2026-01-01", "height_cm": 220.0},
                        ],
                    }
                },
                date(2025, 1, 1),
                "height",
                "TREE",
            ),
            # Beyond last observation -> "forecast"
            evaluate_growth_dimension(
                sp,
                {"plant_instance": {"planting_date": "2024-01-01", "current_height_cm": 100.0}},
                date(2026, 4, 18),
                "height",
                "TREE",
            ),
            # Pruning cap only -> "target"
            evaluate_growth_dimension(sp, {"plant_instance": {"target_height_cm": 300.0}}, day, "height", "TREE"),
            # Species fallback -> "species"
            evaluate_growth_dimension(sp, {"plant_instance": {}}, day, "height", "TREE"),
            # No data -> "none"
            evaluate_growth_dimension({}, {"plant_instance": {}}, day, "height", "TREE"),
        ]
        seen = {s.source for s in cases}
        assert seen == expected_vocab
        # Also verify resolve_plant_display_size with at_date=None returns only contract sources.
        undated_res = resolve_plant_display_size(
            sp, {"plant_instance": {"current_height_cm": 170.0}}, None, "TREE"
        )
        assert undated_res.height_source == "observed"
        assert undated_res.spread_source == "derived"
        assert undated_res.height_source in VALID_SAMPLE_SOURCES
        assert undated_res.spread_source in VALID_SAMPLE_SOURCES

    def test_sample_growth_curve_equal_endpoints_ordinary_and_date_max(self) -> None:
        """Single-day sampling returns only that single day and never overflows at date.max."""
        from open_garden_planner.core.growth_model import sample_growth_curve

        sp = {"max_height_cm": 500.0, "growth_rate": "medium"}
        meta = {"plant_instance": {"planting_date": "2024-04-18", "current_height_cm": 120.0}}
        day = date(2026, 4, 18)
        pts = sample_growth_curve(sp, meta, day, day, "height", "TREE")
        assert len(pts) == 1
        assert pts[0][0] == day
        assert pts[0][1] > 120.0

        pts_max = sample_growth_curve(sp, meta, date.max, date.max, "height", "TREE")
        assert len(pts_max) == 1
        assert pts_max[0][0] == date.max
        assert pts_max[0][1] <= 500.0
