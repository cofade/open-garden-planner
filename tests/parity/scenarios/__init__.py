"""The parity scenarios, one module per tool domain (G5, #814).

A domain is the tool's module under ``agent_api/tools/``: the tool ``create_layer``
is defined in ``agent_api/tools/layers.py``, so its scenario lives in
``tests/parity/scenarios/layers.py``. ``tests/parity/test_parity_scenarios.py``
pins that pairing and that every registered tool has exactly one scenario.
"""

from __future__ import annotations

import importlib

from tests.parity.scenario import Scenario

DOMAIN_NAMES = (
    "constraints", "editing", "files", "garden", "geometry", "guilds", "history", "layers",
    "libraries", "network", "objects", "plan", "plan_data", "plan_setup", "properties", "render",
    "selection", "settings", "sun_clock", "view3d", "view_state",
)


def domains() -> dict[str, dict[str, Scenario]]:
    """Domain name -> that module's ``SCENARIOS``."""
    return {
        name: importlib.import_module(f"tests.parity.scenarios.{name}").SCENARIOS
        for name in DOMAIN_NAMES
    }


def all_scenarios() -> dict[str, Scenario]:
    merged: dict[str, Scenario] = {}
    for name, scenarios in domains().items():
        for tool, scenario in scenarios.items():
            if tool in merged:
                raise ValueError(f"the tool {tool} has a scenario in two domains (one is {name})")
            merged[tool] = scenario
    return merged
