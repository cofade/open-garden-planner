"""End-to-end integration tests for the Agent API's export/save tools (US-D1.4).

Boots ``AgentApiServer`` in-process against a real scene (mirroring
``test_agent_api_server.py``/``test_agent_api_render.py``'s pattern), drives a
real MCP client, and verifies the file each tool writes is genuinely valid —
not just "no exception raised" — by round-tripping it through the same
libraries the GUI's own export tests use (``ezdxf.readfile``, the PDF magic
header, ``csv.DictReader``).

Since #812 the four tools are write tools (ADR-084): they exist only with writes
on and need the token, so every server here is started with writes enabled and
the client connects with the token in the URL, the way the Connect AI Assistant
dialog registers it. The last tests pin the gate itself through a real client.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.agent_api import (
    AgentApiServer,
    AgentProviders,
    MainThreadBridge,
)
from open_garden_planner.agent_api.exports import (
    export_csv_file,
    export_dxf_file,
    export_pdf_file,
    save_plan_file,
)
from open_garden_planner.agent_api.render import render_canvas_image
from open_garden_planner.app import paths as paths_module
from open_garden_planner.core import ProjectManager
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.harvest_log import HarvestHistory, HarvestRecord
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.agent_task_soil_stubs import TASK_SOIL_STUBS


@pytest.fixture(autouse=True)
def _redirect_documents_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch the real Documents folder — default-path tests stay hermetic."""
    monkeypatch.setattr(paths_module, "get_documents_dir", lambda: tmp_path)


def _providers(
    scene: Any, project_manager: ProjectManager, soil_service: SoilService
) -> AgentProviders:
    bridge = MainThreadBridge()
    return AgentProviders(
        snapshot=lambda: bridge.run_on_main(lambda: project_manager.snapshot_dict(scene)),
        diagnostics=lambda: bridge.run_on_main(
            lambda: project_manager.diagnostics_snapshot(scene)
        ),
        render=lambda region, layers, width_px: bridge.run_on_main(
            lambda: render_canvas_image(scene, region, layers, width_px)
        ),
        save_plan=lambda file_path: bridge.run_on_main(
            lambda: save_plan_file(scene, project_manager, soil_service, file_path)
        ),
        # issue #365: document lifecycle replaces the open document, which
        # needs a full app window this scene-only harness has no seam for.
        # These tests cover the export tools, so the providers are registered
        # but never invoked; they get their own coverage in
        # test_agent_api_default_on.py.
        new_plan=lambda *_a: {},
        open_plan=lambda *_a: {},
        export_pdf=lambda file_path, paper_size, orientation: bridge.run_on_main(
            lambda: export_pdf_file(
                scene, project_manager, file_path, paper_size, orientation
            )
        ),
        export_dxf=lambda file_path: bridge.run_on_main(
            lambda: export_dxf_file(scene, project_manager, file_path)
        ),
        export_csv=lambda kind, file_path: bridge.run_on_main(
            lambda: export_csv_file(scene, project_manager, soil_service, kind, file_path)
        ),
        # Scene providers are unused by these export tests.
        create_object=lambda *_a, **_k: _unused("create_object"),
        get_geometry=lambda *_a, **_k: _unused("get_geometry"),
        get_succession_plan=lambda *_a, **_k: _unused("get_succession_plan"),
        find_succession_gaps=lambda *_a, **_k: _unused("find_succession_gaps"),
        suggest_succession=lambda *_a, **_k: _unused("suggest_succession"),
        set_succession_plan=lambda *_a, **_k: _unused("set_succession_plan"),
        move_object=lambda *_a, **_k: _unused("move_object"),
        set_object_position=lambda *_a, **_k: _unused("set_object_position"),
        delete_object=lambda *_a, **_k: _unused("delete_object"),
        resize_object=lambda **_kw: _unused("resize_object"),
        rotate_object=lambda *_a, **_k: _unused("rotate_object"),
        set_vertex=lambda *_a, **_k: _unused("set_vertex"),
        add_vertex=lambda *_a, **_k: _unused("add_vertex"),
        delete_vertex=lambda *_a, **_k: _unused("delete_vertex"),
        set_species=lambda *_a, **_k: _unused("set_species"),
        set_parent_bed=lambda *_a, **_k: _unused("set_parent_bed"),
        arrange_object=lambda *_a, **_k: _unused("arrange_object"),
        set_object_layer=lambda *_a, **_k: _unused("set_object_layer"),
        create_layer=lambda *_a, **_k: _unused("create_layer"),
        rename_layer=lambda *_a, **_k: _unused("rename_layer"),
        delete_layer=lambda *_a, **_k: _unused("delete_layer"),
        set_active_layer=lambda *_a, **_k: _unused("set_active_layer"),
        set_layer_property=lambda **_kw: _unused("set_layer_property"),
        undo=lambda: _unused("undo"),
        redo=lambda: _unused("redo"),
        **TASK_SOIL_STUBS,
        get_history=lambda: _unused("get_history"),
        suggest_companions=lambda *_a, **_k: _unused("suggest_companions"),
        find_compatible_sets=lambda *_a, **_k: _unused("find_compatible_sets"),
        find_sets_for_bed=lambda *_a, **_k: _unused("find_sets_for_bed"),
        check_placement=lambda *_a, **_k: _unused("check_placement"),
    )


def _unused(name: str) -> dict[str, Any]:
    raise AssertionError(f"{name} should not be called in an export test")


#: The write token every server in this file is started with (#812).
_TOKEN = "export-test-token"


def _start(
    scene: Any, project_manager: ProjectManager, soil_service: SoilService
) -> AgentApiServer:
    """A server with writes on, so the file tools exist (#812)."""
    server, _ = start_server(
        _providers(scene, project_manager, soil_service),
        write_token=_TOKEN,
        writes_enabled=True,
    )
    return server


def _drive(
    server: AgentApiServer,
    body: Callable[[Any], Any],
    result: dict[str, Any],
    token: str | None = _TOKEN,
) -> None:
    """Run an MCP client session against ``server`` and call ``body(session)``.

    ``token`` goes into the connect URL as ``?token=`` (``None``: no token).
    """
    url = server.url if token is None else f"{server.url}?token={token}"

    async def run() -> None:
        from mcp import ClientSession

        try:  # SDK renamed it; fall back for the pinned floor (mcp>=1.12)
            from mcp.client.streamable_http import (
                streamable_http_client as http_client,
            )
        except ImportError:
            from mcp.client.streamable_http import (
                streamablehttp_client as http_client,
            )

        async with (
            http_client(url) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            await body(session)

    try:
        asyncio.run(run())
    except Exception as exc:
        result["error"] = exc
    finally:
        result["done"] = True


def _add_plant(scene: Any, common_name: str, source_id: str) -> CircleItem:
    plant = CircleItem(
        center_x=100, center_y=100, radius=20,
        object_type=ObjectType.PERENNIAL,
        name=common_name,
    )
    plant.metadata["plant_species"] = {"common_name": common_name, "source_id": source_id}
    plant.metadata["plant_instance"] = {"current_spread_cm": 30.0}
    scene.addItem(plant)
    return plant


def _run(
    server: AgentApiServer,
    qtbot: Any,
    result: dict[str, Any],
    body: Callable[[Any], Any],
    token: str | None = _TOKEN,
) -> None:
    """Drive ``body`` against ``server`` and block until done, writing into ``result``.

    ``result`` must be the same dict object ``body`` closes over — mutated in
    place, not replaced, so ``body``'s writes and this function's done/error
    bookkeeping land on one shared object.
    """
    threading.Thread(
        target=_drive, args=(server, body, result, token), name="mcp-test-client"
    ).start()
    qtbot.waitUntil(lambda: result.get("done", False), timeout=15000)
    assert result.get("error") is None, result.get("error")


# ---------------------------------------------------------------------------
# save_plan
# ---------------------------------------------------------------------------


def test_save_plan_no_file_open_errors(canvas: Any, qtbot: Any) -> None:
    scene = canvas.scene()
    project_manager = ProjectManager()
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool("save_plan", {})

    try:
        _run(server, qtbot, result, body)
        assert result["call"].isError is True
    finally:
        server.stop()


def test_save_plan_saves_to_current_file(canvas: Any, qtbot: Any, tmp_path: Path) -> None:
    scene = canvas.scene()
    scene.addItem(RectangleItem(0, 0, 100, 80))
    project_manager = ProjectManager()
    existing = tmp_path / "existing.ogp"
    project_manager.save(scene, existing)
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool("save_plan", {})

    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["format"] == "ogp"
        assert payload["file_path"] == str(existing)
        assert payload["previous_file_path"] is None
        assert existing.exists()
    finally:
        server.stop()


def test_save_plan_save_as_new_path_reports_previous(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    scene = canvas.scene()
    project_manager = ProjectManager()
    original = tmp_path / "original.ogp"
    project_manager.save(scene, original)
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    new_path = tmp_path / "renamed.ogp"

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool("save_plan", {"file_path": str(new_path)})

    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["file_path"] == str(new_path)
        assert payload["previous_file_path"] == str(original)
        assert new_path.exists()
        assert project_manager.current_file == new_path
    finally:
        server.stop()


def test_save_plan_first_save_reports_null_previous_file(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    """A never-saved project's first save-as must report previous_file_path as
    null, not the literal string "None" (regression: previous_file_path started
    as None, and `str(None) if previous_file_path != final_path else None` was
    True for a first save, stringifying None instead of reporting null)."""
    scene = canvas.scene()
    project_manager = ProjectManager()
    assert project_manager.current_file is None
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    new_path = tmp_path / "first_save.ogp"

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool("save_plan", {"file_path": str(new_path)})

    result: dict[str, Any] = {}
    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["file_path"] == str(new_path)
        assert payload["previous_file_path"] is None
        assert new_path.exists()
    finally:
        server.stop()


def test_save_plan_with_a_relative_subfolder_path_repeats_onto_the_same_file(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    """``save_plan`` is declared idempotent (#812). A relative path resolves against
    the open file's folder and a save moves the open file, so a naive repeat of
    ``sub/x.ogp`` aims at ``sub/sub/x.ogp``. The decoy folder exists, so a repeat
    that aimed there would write (not just be refused)."""
    scene = canvas.scene()
    project_manager = ProjectManager()
    original = tmp_path / "original.ogp"
    project_manager.save(scene, original)
    (tmp_path / "sub" / "sub").mkdir(parents=True)
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    results: list[Any] = []

    async def body(session: Any) -> None:
        for _ in range(2):
            results.append(await session.call_tool("save_plan", {"file_path": "sub/x.ogp"}))

    try:
        _run(server, qtbot, {}, body)
    finally:
        server.stop()
    target = tmp_path / "sub" / "x.ogp"
    assert [r.isError for r in results] == [False, False]
    assert [r.structuredContent["file_path"] for r in results] == [str(target)] * 2
    assert target.is_file()
    assert list((tmp_path / "sub" / "sub").iterdir()) == []
    assert project_manager.current_file == target


# ---------------------------------------------------------------------------
# export_pdf
# ---------------------------------------------------------------------------


def test_export_pdf_default_and_explicit_path(canvas: Any, qtbot: Any, tmp_path: Path) -> None:
    scene = canvas.scene()
    scene.addItem(RectangleItem(0, 0, 100, 80))
    project_manager = ProjectManager()
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    explicit_path = tmp_path / "custom_report.pdf"

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["default_call"] = await session.call_tool("export_pdf", {})
        result["explicit_call"] = await session.call_tool(
            "export_pdf",
            {
                "file_path": str(explicit_path),
                "paper_size": "Letter",
                "orientation": "portrait",
            },
        )

    try:
        _run(server, qtbot, result, body)

        default_payload = result["default_call"].structuredContent
        assert default_payload["format"] == "pdf"
        default_path = Path(default_payload["file_path"])
        assert default_path.exists()
        assert default_path.read_bytes()[:5] == b"%PDF-"

        explicit_payload = result["explicit_call"].structuredContent
        assert explicit_payload["file_path"] == str(explicit_path)
        assert explicit_path.exists()
        assert explicit_path.read_bytes()[:5] == b"%PDF-"
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# export_dxf
# ---------------------------------------------------------------------------


def test_export_dxf_round_trips(canvas: Any, qtbot: Any, tmp_path: Path) -> None:
    import ezdxf

    scene = canvas.scene()
    scene.addItem(RectangleItem(0, 0, 200, 100))
    project_manager = ProjectManager()
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    explicit_path = tmp_path / "custom.dxf"
    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool(
            "export_dxf", {"file_path": str(explicit_path)}
        )

    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["format"] == "dxf"
        assert payload["file_path"] == str(explicit_path)
        doc = ezdxf.readfile(str(explicit_path))
        types = [e.dxftype() for e in doc.modelspace()]
        assert "LWPOLYLINE" in types
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# export_csv
# ---------------------------------------------------------------------------


def test_export_csv_shopping_list(canvas: Any, qtbot: Any) -> None:
    import csv

    scene = canvas.scene()
    _add_plant(scene, "Tomato", "solanum_lycopersicum")
    project_manager = ProjectManager()
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool(
            "export_csv", {"kind": "shopping_list"}
        )

    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["format"] == "csv"
        assert payload["row_count"] >= 1
        path = Path(payload["file_path"])
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == payload["row_count"]
        assert "Tomato" in {r["name"] for r in rows}
    finally:
        server.stop()


def test_export_csv_harvest(canvas: Any, qtbot: Any) -> None:
    import csv

    scene = canvas.scene()
    project_manager = ProjectManager()
    project_manager.set_harvest_history(
        "plant-1",
        HarvestHistory(
            target_id="plant-1",
            species_key="tomato",
            species_name="Tomato",
            records=[HarvestRecord(date="2026-06-01", quantity=2.5, unit="kg")],
        ),
    )
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["call"] = await session.call_tool("export_csv", {"kind": "harvest"})

    try:
        _run(server, qtbot, result, body)
        payload = result["call"].structuredContent
        assert payload["format"] == "csv"
        assert payload["row_count"] == 1
        path = Path(payload["file_path"])
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1
        assert rows[0]["species"] == "Tomato"
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# The write gate (#812): absent with writes off, refused without the token
# ---------------------------------------------------------------------------

_FILE_TOOLS = ("save_plan", "export_pdf", "export_dxf", "export_csv")


def test_file_tools_absent_when_writes_off(canvas: Any, qtbot: Any) -> None:
    scene = canvas.scene()
    project_manager = ProjectManager()
    soil_service = SoilService(project_manager)
    server, _ = start_server(_providers(scene, project_manager, soil_service))

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["tools"] = {t.name for t in (await session.list_tools()).tools}
        result["calls"] = {name: await session.call_tool(name, {}) for name in _FILE_TOOLS}

    try:
        _run(server, qtbot, result, body, token=None)
        assert "get_plan_summary" in result["tools"]
        for name in _FILE_TOOLS:
            assert name not in result["tools"], name
            # Not registered at all, so a call is an unknown tool, not a refusal.
            assert result["calls"][name].isError is True, name
    finally:
        server.stop()


@pytest.mark.parametrize("name", _FILE_TOOLS)
def test_file_tool_refused_with_a_wrong_token(
    name: str, canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    scene = canvas.scene()
    scene.addItem(RectangleItem(0, 0, 100, 80))
    project_manager = ProjectManager()
    project_manager.save(scene, tmp_path / "existing.ogp")
    soil_service = SoilService(project_manager)
    server = _start(scene, project_manager, soil_service)
    suffix = {"save_plan": "ogp", "export_pdf": "pdf", "export_dxf": "dxf", "export_csv": "csv"}
    target = tmp_path / f"must-not-exist.{suffix[name]}"

    result: dict[str, Any] = {}

    async def body(session: Any) -> None:
        result["tools"] = {t.name for t in (await session.list_tools()).tools}
        result["call"] = await session.call_tool(name, {"file_path": str(target)})

    try:
        _run(server, qtbot, result, body, token="wrong-token")
        # Listed (writes are on), but the call is refused before anything is written.
        assert name in result["tools"]
        call = result["call"]
        assert call.isError is True
        assert "write token" in str(call.content)
        assert not target.exists()
    finally:
        server.stop()
