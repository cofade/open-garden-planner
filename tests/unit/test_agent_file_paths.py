"""One path policy for every Agent API file tool (#1175).

The tool list is read from ``tests/data/agent_api_surface.json``, so a new tool with a
``file_path`` or ``photo_file`` parameter joins these tests without being added by
hand. The paths are the ones the Fable review found live, with the owner's #1175
decision on UNC hosts:

* ``host.txt:hidden.csv`` — an NTFS alternate data stream, refused with ``invalid_path``;
* ``C:foo`` — a drive-relative path, refused with ``invalid_path``;
* ``//10.0.0.1/s/x.csv``, ``//10.0.0.1\\s\\x.csv``, ``\\\\?\\C:\\x.csv`` and
  ``\\\\.\\C:\\x.csv`` — another computer or a device path, refused with ``network_path``
  before any filesystem call;
* ``//localhost/C$/x.csv``, ``\\\\localhost\\share``, ``//127.0.0.1/...`` and
  ``\\\\<this computer's name>\\...`` — this computer, accepted;
* ``~/x.csv`` — the home folder;
* ``../x.csv`` — the open plan's folder's parent;
* ``dots.csv...`` — trailing dots and spaces stripped before the suffix is forced;
* an existing file — replaced, as the descriptions state.

The shared sentence is generated from one constant (``PATH_READ_RULE`` /
``write_path_rule``); the drift test proves every path-taking description carries it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from open_garden_planner.agent_api.providers import OperationDispatcher
from open_garden_planner.agent_api.registry import Registrar
from open_garden_planner.agent_api.tools import files, garden, plan_setup, view3d
from open_garden_planner.config import paths as paths_module
from open_garden_planner.core.operations import AGENT_CALL, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.services.agent import paths as path_policy
from open_garden_planner.ui.operations.records import check_photo_source

ROOT = Path(__file__).resolve().parents[2]
SURFACE = ROOT / "tests" / "data" / "agent_api_surface.json"

#: Every path parameter a tool may declare. ``name`` (a template or layer name) and
#: ``path_id`` / ``sun_path`` (plan and view values) are not filesystem paths.
PATH_PARAMETERS = frozenset({"file_path", "photo_file"})

#: The tools that WRITE a file, with the suffix their description promises. The read
#: tools (and ``create_season``, which refuses an existing season file and a wrong
#: suffix rather than replacing either) carry the read variant.
WRITE_SUFFIXES: dict[str, str] = {
    "save_plan": ".ogp",
    "export_pdf": ".pdf",
    "export_dxf": ".dxf",
    "export_csv": ".csv",
    "export_png": ".png",
    "export_svg": ".svg",
    "save_plan_as_template": ".ogp",
    "save_3d_photo": ".png, .jpg or .jpeg",
    "record_3d_tour": ".mp4",
}
READ_TOOLS: frozenset[str] = frozenset({
    "open_plan", "list_dxf_layers", "import_dxf", "new_plan_from_template",
    "import_background_image", "create_season", "add_pest_log", "edit_pest_log",
    "add_harvest_record", "edit_harvest_record", "add_journal_note", "edit_journal_note",
})


def _surface_tools() -> list[dict[str, Any]]:
    data = json.loads(SURFACE.read_text(encoding="utf-8"))
    return list(data["configurations"]["writes_on"]["tools"])


def _path_parameters(tool: dict[str, Any]) -> tuple[str, ...]:
    props = set(tool.get("inputSchema", {}).get("properties", {}))
    return tuple(sorted(props & PATH_PARAMETERS))


#: ``(tool name, its path parameters)`` for every path-taking tool, from the snapshot.
PATH_TOOLS: list[tuple[str, tuple[str, ...]]] = [
    (tool["name"], params)
    for tool in _surface_tools()
    if (params := _path_parameters(tool))
]


class _Recorder:
    """A dispatcher that records a call and must never be reached by a refusal."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

        def run(operation: str, /, **params: Any) -> Any:
            self.calls.append((operation, params))
            raise AssertionError(f"the operation {operation!r} ran for a refused path")

        self.dispatcher = OperationDispatcher(run=run)


@pytest.fixture(scope="module")
def server() -> tuple[FastMCP, Registrar, _Recorder]:
    """A server with every path-taking module and a dispatcher that never answers."""
    mcp = FastMCP("paths-test")
    registrar = Registrar(mcp, writes_active=True, check_write_auth=lambda: None)
    recorder = _Recorder()
    for module in (files, plan_setup, view3d, garden):
        module.register(registrar, recorder.dispatcher)
    return mcp, registrar, recorder


def _tool(mcp: FastMCP, name: str) -> Any:
    tool = mcp._tool_manager.get_tool(name)
    assert tool is not None, name
    return tool


def _valid_value(prop: dict[str, Any]) -> Any:
    """A schema-valid value for a required parameter other than the path itself."""
    if "anyOf" in prop:
        for alternative in prop["anyOf"]:
            if alternative.get("type") != "null":
                return _valid_value(alternative)
    if "enum" in prop:
        return prop["enum"][0]
    kind = prop.get("type")
    if kind == "string":
        return "x"
    if kind == "integer":
        return 1
    if kind == "number":
        return 1.0
    if kind == "boolean":
        return False
    if kind == "array":
        return []
    if kind == "object":
        return {}
    return "x"


def _arguments(tool: dict[str, Any], parameter: str, value: str) -> dict[str, Any]:
    schema = tool["inputSchema"]
    args = {
        name: _valid_value(schema["properties"][name])
        for name in schema.get("required", [])
        if name != parameter
    }
    args[parameter] = value
    return args


def _call(mcp: FastMCP, tool: dict[str, Any], parameter: str, value: str) -> str:
    """Call the tool with ``value``; return the error text of a refused call."""
    tool_obj = _tool(mcp, tool["name"])
    with pytest.raises(ToolError) as caught:
        asyncio.run(tool_obj.run(_arguments(tool, parameter, value)))
    return str(caught.value)


def _resolved(requested: str, manager: ProjectManager, suffix: str | None) -> Path:
    """The shared resolver's path for a tool with ``suffix`` (``None``: a reader).

    These are the resolver's own rules, one per declared suffix; the named writers'
    REAL entry points (the tool handler, operation and writer) are exercised in
    ``tests/integration/test_agent_file_actions.py`` and
    ``tests/integration/test_agent_3d_control_app.py``.
    """
    if suffix is not None:
        chosen = suffix.split(",")[0].strip()
        return path_policy.resolve_export_path(
            requested, default_filename="default" + chosen,
            suffix=chosen, project_manager=manager,
        )
    return path_policy.resolve_plan_relative(requested, project_manager=manager)


def _suffix(tool_name: str) -> str | None:
    rule = WRITE_SUFFIXES.get(tool_name)
    return None if rule is None else rule.split(",")[0].strip()


# -- the list, the declarations and the descriptions ---------------------------------


def test_the_surface_lists_twenty_one_path_taking_tools() -> None:
    assert len(PATH_TOOLS) == 21, [name for name, _ in PATH_TOOLS]
    assert {name for name, _ in PATH_TOOLS} == set(WRITE_SUFFIXES) | READ_TOOLS


def test_every_path_tool_declares_its_path_parameters(
    server: tuple[FastMCP, Registrar, _Recorder],
) -> None:
    """A tool that forgets ``paths=`` would not check them; the snapshot names them."""
    _mcp, registrar, _recorder = server
    declared = {
        registration.name: registration.paths
        for registration in registrar.registrations
        if registration.kind == "tool"
    }
    for name, parameters in PATH_TOOLS:
        assert set(declared[name]) == set(parameters), name


def test_every_path_tool_states_the_shared_rule() -> None:
    descriptions = {tool["name"]: tool["description"] for tool in _surface_tools()}
    for name, _parameters in PATH_TOOLS:
        description = descriptions[name]
        if name in WRITE_SUFFIXES:
            expected = path_policy.write_path_rule(WRITE_SUFFIXES[name])
        else:
            expected = path_policy.read_path_rule()
        assert expected in description, f"{name} does not state the {{path_rule}} sentence"


def test_the_two_variants_differ_only_in_the_suffix_and_overwrite_clauses() -> None:
    read = path_policy.read_path_rule()
    write = path_policy.write_path_rule(".csv")
    start = read.split(" Paths on other computers")[0]
    assert start in write
    assert "The file gets the .csv suffix" in write
    assert "An existing file is overwritten." in write
    assert "Paths on other computers and names containing ':' are refused." in write
    assert "suffix" not in read and "overwritten" not in read


# -- the refused paths, over every tool ----------------------------------------------


def test_every_path_tool_refuses_an_ntfs_stream(
    server: tuple[FastMCP, Registrar, _Recorder], tmp_path: Path
) -> None:
    mcp, _registrar, recorder = server
    for tool in _surface_tools():
        parameters = _path_parameters(tool)
        if not parameters:
            continue
        parameter = parameters[0]
        hidden = tmp_path / "host.txt:hidden.csv"
        recorder.calls.clear()
        message = _call(mcp, tool, parameter, str(hidden))
        assert path_policy.COLON_MESSAGE in message, tool["name"]
        assert recorder.calls == [], tool["name"]
        assert not (tmp_path / "host.txt").exists(), tool["name"]


@pytest.mark.parametrize(
    "network_path",
    [
        "//10.0.0.1/s/x.csv",
        "//10.0.0.1\\s\\x.csv",
        "\\\\?\\C:\\x.csv",
        "\\\\.\\C:\\x.csv",
    ],
)
def test_every_path_tool_refuses_another_computers_path_before_any_filesystem_call(
    server: tuple[FastMCP, Registrar, _Recorder],
    monkeypatch: pytest.MonkeyPatch,
    network_path: str,
) -> None:
    mcp, _registrar, recorder = server
    tools = _surface_tools()
    calls: list[object] = []

    def record_stat(*args: Any, **_kwargs: Any) -> Any:
        calls.append(args)
        raise FileNotFoundError("a filesystem call was made for a network path")

    def record_exists(self: Path, *_args: Any, **_kwargs: Any) -> bool:
        calls.append(self)
        return False

    monkeypatch.setattr(os, "stat", record_stat)
    monkeypatch.setattr(Path, "exists", record_exists)
    for tool in tools:
        parameters = _path_parameters(tool)
        if not parameters:
            continue
        parameter = parameters[0]
        recorder.calls.clear()
        message = _call(mcp, tool, parameter, network_path)
        assert path_policy.NETWORK_MESSAGE in message, tool["name"]
        assert recorder.calls == [], tool["name"]
    assert calls == [], "the policy touched the filesystem before refusing"


@pytest.mark.parametrize(
    "local_path",
    [
        "//localhost/C$/x/unc.csv",
        "\\\\localhost\\share\\x.csv",
        "//127.0.0.1/s/x.csv",
        "\\\\[::1]\\s\\x.csv",
        "\\\\::1\\s\\x.csv",
    ],
)
def test_a_unc_path_to_this_computer_is_accepted(local_path: str) -> None:
    path_policy.check_agent_path(local_path)


def test_this_computers_own_name_is_a_local_unc_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(path_policy.socket, "gethostname", lambda: "Garden-PC")
    path_policy.check_agent_path("\\\\garden-pc\\share\\x.csv")
    path_policy.check_agent_path("//GARDEN-PC/C$/x.csv")


@pytest.mark.parametrize("text", ["C:foo", "C:", "c:foo.csv", "C::foo"])
def test_a_drive_relative_path_is_refused(text: str) -> None:
    with pytest.raises(path_policy.PathRefused) as refused:
        path_policy.check_agent_path(text)
    assert refused.value.code == "invalid_path"
    assert str(refused.value) == path_policy.DRIVE_RELATIVE_MESSAGE


def test_the_literal_paths_of_the_finding_are_refused() -> None:
    with pytest.raises(path_policy.PathRefused) as colon:
        path_policy.check_agent_path("C:/x/host.txt:hidden.csv")
    assert colon.value.code == "invalid_path"
    assert str(colon.value) == path_policy.COLON_MESSAGE
    for network in (
        "//10.0.0.1/s/x.csv",
        "//10.0.0.1\\s\\x.csv",
        "\\\\?\\C:\\x.csv",
        "\\\\.\\C:\\x.csv",
        "\\\\other-computer\\share\\x.csv",
    ):
        with pytest.raises(path_policy.PathRefused) as refused:
            path_policy.check_agent_path(network)
        assert refused.value.code == "network_path"
        assert str(refused.value) == path_policy.NETWORK_MESSAGE
    # The owner's accepted local UNC path, the drive's own colon and a plain path pass.
    path_policy.check_agent_path("//localhost/C$/x/unc.csv")
    path_policy.check_agent_path("C:/x/out.csv")
    path_policy.check_agent_path("plain.csv")


def _remote_manager() -> ProjectManager:
    manager = ProjectManager()
    manager._current_file = Path(r"\\10.0.0.1\share\garden.ogp")
    return manager


def test_an_agent_call_refuses_the_effective_path_of_a_remote_plan() -> None:
    manager = _remote_manager()
    token = AGENT_CALL.set(True)
    try:
        with pytest.raises(path_policy.PathRefused) as refused:
            path_policy.resolve_plan_relative("out.csv", project_manager=manager)
    finally:
        AGENT_CALL.reset(token)
    assert refused.value.code == "network_path"


def test_a_gui_call_may_resolve_against_a_remote_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _remote_manager()
    monkeypatch.setattr(Path, "is_dir", lambda _self: True)
    resolved = path_policy.resolve_plan_relative("out.csv", project_manager=manager)
    assert resolved == Path(r"\\10.0.0.1\share\out.csv")


def test_an_agent_default_path_with_remote_documents_refuses_before_creating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unsaved plan's Documents default is checked before get_projects_dir mkdir."""
    manager = ProjectManager()
    monkeypatch.setattr(
        paths_module, "get_documents_dir",
        lambda: Path(r"\\10.0.0.1\share\Documents"),
    )

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the Documents folder was created or probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "mkdir", fail)
            patch.setattr(Path, "is_dir", fail)
            with pytest.raises(path_policy.PathRefused) as refused:
                path_policy.resolve_plan_relative("x.csv", project_manager=manager)
    finally:
        AGENT_CALL.reset(token)
    assert refused.value.code == "network_path"


def test_an_agent_default_export_with_remote_documents_refuses_before_creating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = ProjectManager()
    monkeypatch.setattr(
        paths_module, "get_documents_dir",
        lambda: Path(r"\\10.0.0.1\share\Documents"),
    )

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the Documents folder was created or probed")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "mkdir", fail)
            patch.setattr(Path, "is_dir", fail)
            with pytest.raises(path_policy.PathRefused) as refused:
                path_policy.resolve_export_path(
                    None, default_filename="x.csv", suffix=".csv",
                    project_manager=manager,
                )
    finally:
        AGENT_CALL.reset(token)
    assert refused.value.code == "network_path"


# -- the allowed paths, over every tool ----------------------------------------------


@pytest.fixture
def manager(tmp_path: Path) -> ProjectManager:
    manager = ProjectManager()
    plans = tmp_path / "plans"
    plans.mkdir()
    plan = plans / "garden.ogp"
    plan.write_text("{}", encoding="utf-8")
    manager._current_file = plan
    return manager


def test_every_declared_suffix_resolves_home(
    manager: ProjectManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name, _parameters in PATH_TOOLS:
        suffix = _suffix(name)
        resolved = _resolved("~/x.csv", manager, suffix)
        assert resolved.parent == tmp_path, name
        assert resolved.name == ("x" + suffix if suffix else "x.csv"), name


def test_every_declared_suffix_takes_a_relative_path_from_the_plans_folder(
    manager: ProjectManager, tmp_path: Path
) -> None:
    for name, _parameters in PATH_TOOLS:
        suffix = _suffix(name)
        resolved = _resolved("../x.csv", manager, suffix)
        assert resolved.resolve().parent == tmp_path, name
        assert resolved.name == ("x" + suffix if suffix else "x.csv"), name


def test_every_writing_suffix_strips_trailing_dots_before_forcing_its_suffix(
    manager: ProjectManager, tmp_path: Path
) -> None:
    for name, _parameters in PATH_TOOLS:
        suffix = _suffix(name)
        if suffix is None:
            continue
        resolved = _resolved(str(tmp_path / "dots.csv..."), manager, suffix)
        assert resolved.name == "dots" + suffix, name
        assert "dots.csv....csv" not in resolved.name, name


def test_every_reading_suffix_keeps_the_name_it_was_given(
    manager: ProjectManager, tmp_path: Path
) -> None:
    for name, _parameters in PATH_TOOLS:
        if _suffix(name) is not None:
            continue
        resolved = _resolved(str(tmp_path / "dots.csv..."), manager, None)
        assert resolved.name == "dots.csv...", name


def test_every_writing_suffix_maps_an_existing_file_to_itself(
    manager: ProjectManager, tmp_path: Path
) -> None:
    for name, _parameters in PATH_TOOLS:
        suffix = _suffix(name)
        if suffix is None:
            continue
        existing = tmp_path / ("keep" + suffix)
        existing.write_text("old", encoding="utf-8")
        resolved = _resolved(str(existing), manager, suffix)
        assert resolved == existing, name


def test_a_photo_may_be_named_relative_to_the_plan(
    qtbot: Any, manager: ProjectManager, tmp_path: Path
) -> None:
    from PyQt6.QtGui import QImage

    image = tmp_path / "plans" / "leaf.png"
    assert QImage(1, 1, QImage.Format.Format_RGB32).save(str(image))
    token = AGENT_CALL.set(True)
    try:
        assert check_photo_source(manager, "leaf.png") == image
        with pytest.raises(OperationRefused, match="No file at"):
            check_photo_source(manager, "missing.png")
    finally:
        AGENT_CALL.reset(token)


def test_an_agent_photo_with_a_remote_plan_refuses_before_probing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The photo destination is the remote plan's folder: check it before project_directory."""
    manager = ProjectManager()
    manager._current_file = Path(r"\\10.0.0.1\share\garden.ogp")

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote plan path was resolved")

    token = AGENT_CALL.set(True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "resolve", fail)
            with pytest.raises(OperationRefused) as refused:
                check_photo_source(manager, r"C:\photos\leaf.png")
    finally:
        AGENT_CALL.reset(token)
    assert refused.value.code == "network_path"


def test_the_description_sentence_comes_from_the_constant() -> None:
    read = path_policy.read_path_rule()
    write = path_policy.write_path_rule(".csv")
    assert read.split(" Paths on other computers")[0] in write
    assert path_policy.read_path_rule() == path_policy.PATH_READ_RULE
    assert write == path_policy.PATH_WRITE_RULE.format(suffix=".csv")
    assert re.search(r"\.csv suffix", write)
