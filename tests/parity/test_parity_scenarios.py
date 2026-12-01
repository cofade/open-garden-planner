"""Gate G5: every registered tool has a scenario that proves it (#814, ADR-084).

One test per tool domain builds one harness (``tests/parity/harness.py``: a real
app, a real server with writes on, a real MCP client) and runs every scenario of
that domain as a subtest. The harness asserts, for every call, what the operation's
declaration implies (one undo step that undo and redo prove, no push for a
``not_undoable`` operation, nothing changed by a refusal), and each tool's observed
Command classes are compared with the committed ``observed_commands.json``.

Regenerate that file with ``python -m tests.parity.regenerate_observed`` after a
deliberate change; the gate itself has no switch.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from scripts.agent_parity_tools import scan_surface, tool_operation_map

from tests.parity.harness import OBSERVED_PATH, harness
from tests.parity.scenario import Scenario, _static_map, coverage, run_scenario
from tests.parity.scenarios import all_scenarios, domains

REPO = Path(__file__).resolve().parents[2]
#: The plugin ``regenerate_observed.py`` registers to collect what each tool pushed.
COLLECTOR_ATTRIBUTE = "parity_observed"


def _registered_tools() -> dict[str, str]:
    """Tool name -> its ``agent_api/tools`` module name, writes on (the live registrar)."""
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.server import build_server

    def stub(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no tool runs here")

    fields = [f.name for f in dataclasses.fields(AgentProviders)]
    mcp = build_server(
        AgentProviders(**dict.fromkeys(fields, stub)), writes_enabled=True, write_token="t"
    )
    return {
        x.name: x.module.rsplit(".", 1)[-1] for x in mcp.registrations if x.kind == "tool"
    }


def _observed_file() -> dict[str, list[str]]:
    if not OBSERVED_PATH.exists():
        return {}
    data: dict[str, list[str]] = json.loads(OBSERVED_PATH.read_text(encoding="utf-8"))
    return data


@pytest.mark.guard
def test_every_registered_tool_has_exactly_one_scenario() -> None:
    assert coverage(all_scenarios(), set(_registered_tools())) == []


@pytest.mark.guard
def test_each_scenario_lives_in_its_tools_domain() -> None:
    registered = _registered_tools()
    misplaced = [
        f"{tool}: in scenarios/{domain}.py, defined in agent_api/tools/{registered[tool]}.py"
        for domain, scenarios in domains().items()
        for tool in scenarios
        if tool in registered and registered[tool] != domain
    ]
    assert misplaced == []


@pytest.mark.guard
def test_a_tool_without_a_scenario_fails_the_coverage_check() -> None:
    scenarios = dict(all_scenarios())
    scenarios.pop("rename_layer")
    assert coverage(scenarios, set(_registered_tools())) == [
        "the tool rename_layer has no parity scenario. Fix: add one to "
        "tests/parity/scenarios/<domain>.py (ogp-agent-parity skill, step 6b)"
    ]
    extra = {**all_scenarios(), "no_such_tool": Scenario(call={})}
    assert coverage(extra, set(_registered_tools())) == [
        "the parity scenario no_such_tool names no registered tool; drop it or fix its name"
    ]


@pytest.mark.guard
def test_only_a_tool_with_no_one_step_operation_may_skip_the_successful_call() -> None:
    """``call=None`` skips the undo proof, so it is allowed only where there is none to
    give: every operation the tool names is ``not_undoable``."""
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every operation)
    from open_garden_planner.core.operations import OPERATIONS

    static = tool_operation_map(scan_surface(REPO))
    skipped = {tool for tool, s in all_scenarios().items() if s.call is None}
    assert skipped == {"render_3d_view"}
    for tool in skipped:
        assert static[tool], tool
        assert all(OPERATIONS[op].undo == "not_undoable" for op in static[tool]), tool


@pytest.mark.guard
def test_every_domain_with_refusals_runs_one_with_a_redo_step() -> None:
    """A refusal that clears the redo stack is caught only with a step on it."""
    lacking = [
        domain
        for domain, scenarios in domains().items()
        if any(s.refusals for s in scenarios.values())
        and not any(r.redo for s in scenarios.values() for r in s.refusals)
    ]
    assert lacking == []


@pytest.mark.guard
def test_every_refusal_match_is_a_phrase_not_a_word() -> None:
    """A bare word ("width", "99") is also in a schema error or a crash's text."""
    short = [
        f"{tool}: {refusal.match!r}"
        for tool, scenario in all_scenarios().items()
        for refusal in scenario.refusals
        if len(refusal.match.split()) < 3
    ]
    assert short == []


@pytest.mark.guard
def test_the_observed_file_names_exactly_the_registered_tools() -> None:
    observed = _observed_file()
    assert set(observed) == set(_registered_tools())
    assert all(names == sorted(set(names)) for names in observed.values())


def _collector(request: pytest.FixtureRequest) -> dict[str, list[str]] | None:
    for plugin in request.config.pluginmanager.get_plugins():
        found = getattr(plugin, COLLECTOR_ATTRIBUTE, None)
        if isinstance(found, dict):
            return found
    return None


#: The most tools one case runs. A whole domain in one case outgrew the per-test
#: duration budget (#1059: ``garden`` was charged 27.7 s with 34 tools), so a domain
#: is cut into consecutive parts of at most this many tools, each with its own
#: harness (about 0.4 s to build). Most of a case is MCP round trips, about 13 ms
#: each: ``add_constraint``'s scenario alone makes 101 calls, 72 of them set-up.
TOOLS_PER_CASE = 4


def warm_shared_caches() -> None:
    """The once-per-process cost of the first case, paid before it (#1059).

    The imports of the app, the server and the client, and G4's static tool map (a
    read of the source). Measured: the first case of a process cost 1.4 s more than
    the same case after another. Pure: imports and a source read, no Qt object."""
    import httpx  # noqa: F401
    import mcp.client.streamable_http  # noqa: F401
    import uvicorn  # noqa: F401

    import open_garden_planner.agent_api.server
    import open_garden_planner.app.application  # noqa: F401

    _static_map()


def _cases() -> list[Any]:
    """One ``pytest.param(domain, tools)`` per part; every tool lands in exactly one."""
    cases = []
    for domain, scenarios in sorted(domains().items()):
        tools = list(scenarios)
        parts = [tools[i:i + TOOLS_PER_CASE] for i in range(0, len(tools), TOOLS_PER_CASE)]
        for number, part in enumerate(parts, 1):
            case_id = domain if len(parts) == 1 else f"{domain}-{number}"
            cases.append(pytest.param(domain, tuple(part), id=case_id))
    return cases


def test_the_cases_run_every_scenario_exactly_once() -> None:
    ran = [(case.values[0], tool) for case in _cases() for tool in case.values[1]]
    assert len(ran) == len(set(ran))
    assert sorted(ran) == sorted(
        (domain, tool) for domain, scenarios in domains().items() for tool in scenarios
    )
    assert all(len(case.values[1]) <= TOOLS_PER_CASE for case in _cases())


@pytest.mark.parametrize(("domain", "tools"), _cases())
def test_domain_scenarios(
    domain: str,
    tools: tuple[str, ...],
    qtbot: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    subtests: Any,
    request: pytest.FixtureRequest,
) -> None:
    scenarios = {tool: domains()[domain][tool] for tool in tools}
    expected = _observed_file()
    collector = _collector(request)
    static = _static_map()
    with harness(qtbot, monkeypatch, tmp_path) as h:
        listed = h.client.tool_names()
        assert set(scenarios) <= listed, sorted(set(scenarios) - listed)
        for tool, scenario in scenarios.items():
            with subtests.test(tool=tool):
                ran: set[str] = set()
                observed = run_scenario(h, tool, scenario, ran)
                # G4's static map is not blind: what the call really dispatched is
                # what the scan of agent_api/tools says the tool names.
                assert ran <= set(static.get(tool, ())), (tool, ran, static.get(tool))
                if collector is not None:
                    collector[tool] = observed
                assert observed == expected.get(tool), (
                    f"{tool} pushed {observed}, observed_commands.json says "
                    f"{expected.get(tool)}. If the change is deliberate, run "
                    "`python -m tests.parity.regenerate_observed` and commit the file; "
                    f"the entry is: {json.dumps({tool: observed})}"
                )
