"""The settings table of #824: every ``AppSettings`` property is in exactly one group.

Group A (``ADJUSTABLE``) is what an agent may read and change; Group B
(``NEVER_EXPOSED``) is the Agent API's own switches, its token and every API key; Group C
(``NOT_A_CHOICE``) is stored state that is not an owner's choice. A setting added later
fails ``test_every_property_is_in_exactly_one_group`` until someone decides its group.

The walk is over the CLASS, never an instance: ``AppSettings.agent_api_token`` mints and
stores a token when it is read.
"""

from __future__ import annotations

import inspect

import pytest

from open_garden_planner.config.settings import AppSettings
from open_garden_planner.core import app_settings
from open_garden_planner.core.app_settings import (
    ADJUSTABLE,
    NEVER_EXPOSED,
    NEVER_EXPOSED_METHODS,
    NOT_A_CHOICE,
    classify,
    not_adjustable,
    spec_for,
    validate_value,
)
from open_garden_planner.core.i18n import SUPPORTED_LANGUAGES
from open_garden_planner.core.operations import OperationRefused


def _properties(cls: type) -> set[str]:
    return {name for name, member in inspect.getmembers(cls) if isinstance(member, property)}


def _spec(key: str) -> app_settings.SettingSpec:
    spec = spec_for(key)
    assert spec is not None
    return spec


def test_every_property_is_in_exactly_one_group() -> None:
    groups = {
        "A": {spec.key for spec in ADJUSTABLE},
        "B": set(NEVER_EXPOSED),
        "C": set(NOT_A_CHOICE),
    }
    for one, left in groups.items():
        for other, right in groups.items():
            if one < other:
                assert left & right == set(), f"groups {one} and {other} overlap"
    decided = set().union(*groups.values())
    assert _properties(AppSettings) == decided, (
        "decide the group of the new or removed AppSettings property in "
        "core/app_settings.py: "
        f"undecided {sorted(_properties(AppSettings) - decided)}, "
        f"gone {sorted(decided - _properties(AppSettings))}"
    )


def test_every_group_a_property_has_a_setter() -> None:
    for spec in ADJUSTABLE:
        assert getattr(AppSettings, spec.key).fset is not None, spec.key


def test_the_token_is_pinned_in_group_b_by_name() -> None:
    """``agent_api_token`` has no setter, so a "has a setter" walk would miss it."""
    assert "agent_api_token" in NEVER_EXPOSED
    assert AppSettings.agent_api_token.fset is None
    for name in NEVER_EXPOSED_METHODS:
        assert callable(getattr(AppSettings, name))
    assert {"regenerate_agent_api_token"} == NEVER_EXPOSED_METHODS


def test_group_b_names_every_secret_and_agent_api_switch() -> None:
    assert {
        "agent_api_enabled", "agent_api_port", "agent_api_writes_enabled", "agent_api_token",
        "google_maps_api_key", "trefle_api_token", "perenual_api_key", "permapeople_key_id",
        "permapeople_key_secret",
    } == NEVER_EXPOSED
    assert not {spec.key for spec in ADJUSTABLE} & NEVER_EXPOSED


def test_the_language_choices_are_the_supported_languages() -> None:
    assert set(_spec("language").choices or ()) == set(SUPPORTED_LANGUAGES)
    assert "fr" in (_spec("language").choices or ())
    assert _spec("language").restart_required is True


def test_the_choice_lists_are_the_settings_own() -> None:
    assert _spec("view3d_quality").choices == AppSettings.VIEW3D_QUALITY_CHOICES
    assert _spec("view3d_sky_model").choices == AppSettings.VIEW3D_SKY_MODELS
    assert _spec("theme_mode").choices == ("light", "dark", "system")
    assert (_spec("autosave_interval_minutes").minimum,
            _spec("autosave_interval_minutes").maximum) == (1, 30)


@pytest.mark.parametrize("key", ["agent_api_token", "agent_api_port", "google_maps_api_key",
                                 "recent_files", "unit_profile", "no_such_setting", "", 5, None])
def test_a_key_outside_group_a_is_refused_with_one_sentence(key: object) -> None:
    assert spec_for(key) is None
    refused = not_adjustable(key)
    assert refused.code == "not_adjustable"
    assert "is not an adjustable setting" in str(refused)


def test_classify_names_the_group() -> None:
    assert (classify("show_labels"), classify("agent_api_token"), classify("recent_files"),
            classify("nothing")) == ("A", "B", "C", None)


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("autosave_enabled", 1, "wrong_type"),
        ("autosave_enabled", "true", "wrong_type"),
        ("autosave_interval_minutes", True, "wrong_type"),
        ("autosave_interval_minutes", 2.5, "wrong_type"),
        ("autosave_interval_minutes", 0, "out_of_range"),
        ("autosave_interval_minutes", 31, "out_of_range"),
        ("autosave_interval_minutes", 7, "not_allowed"),
        ("frost_warning_red_c", float("nan"), "out_of_range"),
        ("frost_warning_red_c", 11.0, "out_of_range"),
        ("frost_warning_red_c", -31, "out_of_range"),
        ("frost_warning_orange_c", "cold", "wrong_type"),
        ("theme_mode", "blue", "not_allowed"),
        ("theme_mode", 3, "wrong_type"),
        ("language", "xx", "not_allowed"),
        ("view3d_quality", "ultra-high", "not_allowed"),
        ("skipped_version", 4, "wrong_type"),
        ("skipped_version", "v" * 41, "out_of_range"),
    ],
)
def test_validate_refuses_with_a_code(key: str, value: object, code: str) -> None:
    with pytest.raises(OperationRefused) as caught:
        validate_value(_spec(key), value)
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("autosave_enabled", False, False),
        ("autosave_interval_minutes", 15, 15),
        ("autosave_interval_minutes", 15.0, 15),
        ("frost_warning_red_c", 3, 3.0),
        ("theme_mode", " Dark ", "dark"),
        ("language", "DE", "de"),
        ("view3d_quality", "HIGH", "high"),
        ("skipped_version", " v1.2.3 ", "v1.2.3"),
        ("skipped_version", "", ""),
    ],
)
def test_validate_returns_the_value_to_store(key: str, value: object, expected: object) -> None:
    result = validate_value(_spec(key), value)
    assert result == expected
    assert type(result) is type(expected)


def test_the_frost_order_rule_is_one_function() -> None:
    """``set_app_setting`` asks ``frost_order_ok``: red is the colder alert; equal is one
    level (#824 dogfood)."""
    from open_garden_planner.core.app_settings import frost_order_ok

    assert frost_order_ok(5.0, 2.0) and frost_order_ok(2.0, 2.0)
    assert not frost_order_ok(2.0, 4.0)
