"""AgentHost: the Agent API's wiring in the app, and the operation dispatcher (#813).

Every operation body lives in ``ui/operations/<domain>.py`` and is registered in
``core.operations.OPERATIONS``. :meth:`AgentHost.dispatch` is the ONE path from a
tool to its body: look the operation up by name, hop to the Qt main thread once
(with the operation's ``timeout_s``, behind the sun-map gate or with its bounded
retry when the spec says so) and return the body's result.

The ``_agent_*`` / ``_do_agent_*`` methods below are one-line shims kept until
issue #826: ``_agent_<x>`` dispatches (hops), ``_do_agent_<x>`` runs the body inline
on the calling (main) thread, and a helper shim calls the shared helper in
``ui/operations/resolve.py``. ``GardenPlannerApp`` forwards to each of them.
"""
from __future__ import annotations

import datetime
import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NoReturn, cast
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QThread

from open_garden_planner.core.operations import OPERATIONS

# Every operation module is imported here, so its operations register (and
# PyInstaller bundles them); the dispatcher finds them by name in OPERATIONS.
from open_garden_planner.ui.operations import garden, geometry, objects, resolve
from open_garden_planner.ui.operations import history as _history_operations  # noqa: F401
from open_garden_planner.ui.operations import layers as _layer_operations  # noqa: F401
from open_garden_planner.ui.operations.context import OpContext

# Re-exported for GardenPlannerApp's imports (moved to ui/operations/garden.py).
from open_garden_planner.ui.operations.garden import (
    _entry_species_names as _entry_species_names,
)
from open_garden_planner.ui.operations.garden import (
    _lookup_entry_species as _lookup_entry_species,
)
from open_garden_planner.ui.operations.garden import (
    _parse_agent_date as _parse_agent_date,
)
from open_garden_planner.ui.operations.garden import (
    _read_crop_rotation_record as _read_crop_rotation_record,
)

if TYPE_CHECKING:
    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.core.commands import Command

logger = logging.getLogger(__name__)

#: #736 (ADR-034 addendum): how long ``render_3d_view`` waits for a view that is warming
#: up - the engine its first call started unseen, or the detail of the plants near its
#: camera - before it answers "call again in a few seconds", and how often it asks. The
#: first picture of an unseen engine came after 11.6-12.4 s on the RTX 3090 (ADR-034
#: addendum) and this machine drifts by a third or more, so 20 s: the first call is
#: answered with a picture, not with "call again" (senior review: 10 s refused it always).
AGENT_BUILD_WAIT_S = 20.0
AGENT_POLL_S = 0.25


class AgentHost:
    """Uses the original host for state, translation context and command ownership."""

    def __init__(self, host: GardenPlannerApp) -> None:
        self._host = host
        #: The ONE context every operation body receives, GUI or agent (#813).
        self.op_context = OpContext(host)

    # -- the dispatcher (#813) ----------------------------------------------------
    def dispatch(self, operation: str, params: Mapping[str, Any]) -> Any:
        """Run ``operation`` on the Qt main thread for the server; return its result.

        One hop, with what the operation's spec states: ``timeout_s`` for the wait,
        ``waits_for_sun_map`` to run behind the sun-map export gate (a render or the
        PDF, ``SunExportGate.run_worker``), and ``retry_codes``: a refusal whose
        ``code`` is listed is asked again from THIS worker thread every
        ``AGENT_POLL_S`` for at most ``AGENT_BUILD_WAIT_S`` (the 3D view warming up,
        #736) - short hops, so the GUI thread is never held and no nested event loop
        runs. Called on the main thread itself (a test), the body runs inline once.
        """
        spec = OPERATIONS[operation]
        context = self.op_context
        arguments = dict(params)

        def body() -> Any:
            return spec.fn(context, **arguments)

        host = self._host
        bridge = host._agent_bridge
        if spec.waits_for_sun_map:
            return host._sun_export_gate.run_worker(bridge, body)
        if not spec.retry_codes:
            return bridge.run_on_main(body, timeout=spec.timeout_s)
        on_main = QThread.currentThread() is bridge.thread()
        # Module globals read at call time: tests shorten the wait.
        deadline = time.monotonic() + AGENT_BUILD_WAIT_S
        while True:
            try:
                return bridge.run_on_main(body, timeout=spec.timeout_s)
            except Exception as refused:
                if (on_main or getattr(refused, "code", None) not in spec.retry_codes
                        or time.monotonic() >= deadline):
                    raise
            time.sleep(AGENT_POLL_S)

    def call_operation(self, operation: str, /, *args: Any, **kwargs: Any) -> Any:
        """:meth:`dispatch` with the arguments a tool handler passes (bound by name)."""
        return self.dispatch(operation, OPERATIONS[operation].bind(*args, **kwargs))

    def run_operation(self, operation: str, /, **params: Any) -> Any:
        """Run ``operation`` inline on the calling thread (the main thread)."""
        return OPERATIONS[operation].fn(self.op_context, **params)

    def _agent_plan_date(self) -> datetime.date:
        return self.op_context.plan_date()

    def _agent_snapshot(self) -> dict[str, Any]:
        """Read a snapshot of the live plan ON the Qt main thread (for the server)."""
        host = self._host
        return host._agent_bridge.run_on_main(
            lambda: host._project_manager.snapshot_dict(
                host.canvas_scene, as_of_date=self._agent_plan_date())
        )


    def _agent_diagnostics(self) -> list[dict[str, Any]]:
        """Harvest the plan's current warnings ON the Qt main thread (for the server)."""
        host = self._host
        return host._agent_bridge.run_on_main(
            lambda: host._project_manager.diagnostics_snapshot(host.canvas_scene)
        )


    def _agent_render(
        self,
        region: tuple[float, float, float, float] | None,
        layers: list[str] | None,
        image_width_px: int,
    ) -> dict[str, Any]:
        """Render a PNG of the live plan ON the Qt main thread (for the server)."""
        host = self._host
        from open_garden_planner.services.agent.render import render_canvas_image

        return host._sun_export_gate.run_worker(host._agent_bridge,
            lambda: render_canvas_image(host.canvas_scene, region, layers, image_width_px)
        )


    def _agent_render_3d(
        self,
        camera: tuple[tuple[float, float, float], tuple[float, float, float], float] | None,
        size: tuple[int, int],
    ) -> dict[str, Any]:
        """A picture of the 3D view ON the Qt main thread (L6.3, ADR-034 addendum). The
        worker waits up to 30 s: a 2048 px frame is milliseconds on a GPU, but about a
        second on a software adapter, and the PNG is on the same hop.

        #736: while the view is "warming up" — the engine an agent's first call started
        unseen is building, or the plants near the agent's camera are gaining detail —
        THIS worker thread asks again every ``AGENT_POLL_S`` for at most
        ``AGENT_BUILD_WAIT_S``, one short hop each: the GUI thread is never held, and
        no nested event loop runs. Then the refusal goes out as it is ("call again in a
        few seconds"). On the main thread itself (a test) it asks once."""
        import time as _time

        from PyQt6.QtCore import QThread

        from open_garden_planner.ui.view3d.workspace_capture import CaptureRefused

        host = self._host

        def picture() -> dict[str, Any]:
            from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

            shot = None if camera is None else PerspectiveShot(*camera)
            return host._workspace.capture.agent_picture(size, shot)

        bridge = host._agent_bridge
        on_main = QThread.currentThread() is bridge.thread()
        deadline = _time.monotonic() + AGENT_BUILD_WAIT_S
        while True:
            try:
                return bridge.run_on_main(picture, timeout=30.0)
            except CaptureRefused as refused:
                if on_main or refused.code != "warming_up" or _time.monotonic() >= deadline:
                    raise
            _time.sleep(AGENT_POLL_S)

    def _agent_save_plan(self, file_path: str | None) -> dict[str, Any]:
        """Save the live plan to disk ON the Qt main thread (for the server)."""
        host = self._host
        from open_garden_planner.services.agent.exports import save_plan_file

        def save() -> dict[str, Any]:
            result = save_plan_file(
                host.canvas_scene, host._project_manager, host._soil_service, file_path
            )
            # The same end of a showcase the menu's Save has (#795): a saved
            # example copy is the user's plan, whoever saved it.
            host._end_showcase_after_save(Path(result["file_path"]))
            return result

        return host._agent_bridge.run_on_main(save)


    def _agent_new_plan(
        self,
        width_cm: float | None,
        height_cm: float | None,
        force: bool,
    ) -> dict[str, Any]:
        """Start a fresh, empty plan ON the Qt main thread (issue #365).

        The unsaved-changes guard lives HERE rather than in the Qt-free
        validation module, because only the main thread can read the live
        ``is_dirty`` flag — and because the GUI's own equivalent is
        ``_confirm_discard_changes``, which is likewise a main-thread
        interaction. An agent cannot raise a modal prompt, so the choice is
        binary: refuse, or proceed when the caller passes ``force=True``.
        """
        host = self._host
        return host._agent_bridge.run_on_main(
            lambda: host._do_agent_new_plan(width_cm, height_cm, force)
        )


    def _do_agent_new_plan(
        self,
        width_cm: float | None = None,
        height_cm: float | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Main-thread body of ``new_plan``.

        Reuses ``_new_project_document`` — the same method File > New runs
        after its dialog, so there is exactly one new-document path.
        """
        host = self._host
        from open_garden_planner.services.agent.exports import validate_new_plan

        host._flush_pending_panel_edits()
        if host._project_manager.is_dirty and not force:
            raise ValueError(
                "The open plan has unsaved changes. Re-run with force=true to "
                "discard them and start a new plan, or save it first with "
                "save_plan. (The GUI asks the user at this point; an agent "
                "cannot, so it must be told.)"
            )

        # Read BEFORE the mutation: after _new_project_document the plan is
        # clean by construction, so reading it afterwards would always report
        # False and the agent would never learn that it just discarded work.
        was_dirty = bool(host._project_manager.is_dirty)

        plan_width, plan_height = validate_new_plan(
            width_cm, height_cm, host.canvas_scene.width_cm, host.canvas_scene.height_cm
        )
        host._new_project_document(width_cm=plan_width, height_cm=plan_height)
        return {
            "file_path": None,
            "width_cm": plan_width,
            "height_cm": plan_height,
            "was_dirty": was_dirty,
        }


    def _agent_open_plan(self, file_path: str, force: bool) -> dict[str, Any]:
        """Load a ``.ogp`` file ON the Qt main thread (issue #365).

        Reuses ``_open_project_file`` — the same method File > Open and the
        Recent-files menu run — so the agent and the GUI load a plan through
        one path rather than two that can drift.
        """
        host = self._host
        return host._agent_bridge.run_on_main(
            lambda: host._do_agent_open_plan(file_path, force)
        )


    def _do_agent_open_plan(self, file_path: str, force: bool = False) -> dict[str, Any]:
        """Main-thread body of ``open_plan``.

        Path handling deliberately mirrors ``save_plan`` and NOT a sandbox:
        this server is loopback-only (ADR-033), so a local MCP client already
        has the same filesystem access as the OS user account. Inventing a
        stricter rule here than the export tools enforce would be a policy the
        rest of the surface does not hold. What IS enforced is the part that
        prevents a silent surprise: the file must exist, and the extension
        must be ``.ogp``.
        """
        host = self._host
        from open_garden_planner.services.agent.exports import validate_open_plan

        host._flush_pending_panel_edits()
        if host._project_manager.is_dirty and not force:
            raise ValueError(
                "The open plan has unsaved changes. Re-run with force=true to "
                "discard them and open another plan, or save it first with "
                "save_plan. (The GUI asks the user at this point; an agent "
                "cannot, so it must be told.)"
            )

        resolved = validate_open_plan(file_path)
        # Read before the load, which resets the flag.
        was_dirty = bool(host._project_manager.is_dirty)
        # _load_project_file RAISES on a parse failure, which is what an agent
        # needs. The GUI's _open_project_file is the same call wrapped in a
        # modal QMessageBox, which an agent must never raise on its behalf.
        host._load_project_file(str(resolved))
        # #865: a bundled example is loaded as an UNTITLED COPY, so the document's
        # identity is the manager's, never the path this call was given. Reporting
        # `resolved` would claim a file the user cannot save over.
        current = host._project_manager.current_file
        return {
            "file_path": str(current) if current is not None else None,
            "opened_as_copy": current is None,
            "width_cm": host.canvas_scene.width_cm,
            "height_cm": host.canvas_scene.height_cm,
            # A load resets the dirty flag, so read it BEFORE, for the same
            # reason new_plan does.
            "was_dirty": was_dirty,
        }


    def _agent_export_pdf(
        self,
        file_path: str | None,
        paper_size: Literal["A4", "A3", "Letter", "Legal"],
        orientation: Literal["landscape", "portrait"],
    ) -> dict[str, Any]:
        """Export the PDF report ON the Qt main thread (for the server)."""
        host = self._host
        from open_garden_planner.services.agent.exports import export_pdf_file

        return host._sun_export_gate.run_worker(host._agent_bridge,
            lambda: export_pdf_file(
                host.canvas_scene, host._project_manager, file_path, paper_size, orientation
            )
        )


    def _agent_export_dxf(self, file_path: str | None) -> dict[str, Any]:
        """Export a DXF drawing ON the Qt main thread (for the server)."""
        host = self._host
        from open_garden_planner.services.agent.exports import export_dxf_file

        return host._agent_bridge.run_on_main(
            lambda: export_dxf_file(host.canvas_scene, host._project_manager, file_path)
        )


    def _agent_export_csv(
        self, kind: Literal["shopping_list", "harvest"], file_path: str | None
    ) -> dict[str, Any]:
        """Export a shopping-list/harvest CSV ON the Qt main thread (for the server)."""
        host = self._host
        from open_garden_planner.services.agent.exports import export_csv_file

        return host._agent_bridge.run_on_main(
            lambda: export_csv_file(
                host.canvas_scene, host._project_manager, host._soil_service, kind, file_path
            )
        )


    def _agent_create_object(
        self,
        object_type: str,
        x: float | None,
        y: float | None,
        width: float | None,
        height: float | None,
        radius: float | None,
        name: str | None,
        species: str | None,
        points: list[list[float]] | None = None,
        text: str | None = None,
        box_dx: float | None = None,
        box_dy: float | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("create_object", {"object_type": object_type, "x": x, "y": y, "width": width, "height": height, "radius": radius, "name": name, "species": species, "points": points, "text": text, "box_dx": box_dx, "box_dy": box_dy}))


    def _do_agent_create_object(
        self,
        object_type: str,
        x: float | None,
        y: float | None,
        width: float | None,
        height: float | None,
        radius: float | None,
        name: str | None,
        species: str | None,
        points: list[list[float]] | None = None,
        text: str | None = None,
        box_dx: float | None = None,
        box_dy: float | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("create_object", object_type=object_type, x=x, y=y, width=width, height=height, radius=radius, name=name, species=species, points=points, text=text, box_dx=box_dx, box_dy=box_dy))


    def _agent_creation_target_layer(self) -> Any:
        return resolve.creation_target_layer(self.op_context)


    def _agent_get_geometry(self, item_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_geometry", {"item_id": item_id}))


    def _do_agent_get_geometry(self, item_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_geometry", item_id=item_id))


    def _agent_move_object(self, item_id: str, dx: float, dy: float) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("move_object", {"item_id": item_id, "dx": dx, "dy": dy}))


    def _do_agent_move_object(
        self, item_id: str, dx: float, dy: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("move_object", item_id=item_id, dx=dx, dy=dy))


    def _agent_set_object_position(
        self, item_id: str, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_object_position", {"item_id": item_id, "x": x, "y": y}))


    def _do_agent_set_object_position(
        self, item_id: str, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_object_position", item_id=item_id, x=x, y=y))


    def _clamp_agent_items_to_canvas(self, items: list[Any]) -> None:
        return resolve.clamp_items_to_canvas(self.op_context, items)


    def _agent_preflight_object_move(
        self,
        item_deltas: list[tuple[Any, Any]],
        item_id: str,
        tool_name: str,
    ) -> None:
        return objects.preflight_object_move(self.op_context, item_deltas, item_id, tool_name)


    def _agent_apply_object_move(
        self,
        item: Any,
        item_id: str,
        delta: Any,
        *,
        action: str,
        item_deltas: list[tuple[Any, Any]] | None = None,
    ) -> dict[str, Any]:
        return objects.apply_object_move(self.op_context, item, item_id, delta, action=action, item_deltas=item_deltas)


    def _agent_move_item_deltas(
        self, item: Any, delta: Any
    ) -> list[tuple[Any, Any]]:
        return objects.move_item_deltas(self.op_context, item, delta)


    def _agent_reconcile_bed_membership_command(
        self, item: Any, *, delta: Any | None = None
    ) -> tuple[bool, str | None, Command | None]:
        return objects.reconcile_bed_membership_command(self.op_context, item, delta=delta)


    def _agent_item_center(self, item: Any) -> tuple[float, float]:
        return resolve.item_center(self.op_context, item)


    def _agent_delete_object(self, item_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("delete_object", {"item_id": item_id}))


    def _do_agent_delete_object(self, item_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("delete_object", item_id=item_id))


    def _agent_undo(self) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("undo", {}))


    def _do_agent_undo(self) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("undo"))


    def _agent_redo(self) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("redo", {}))


    def _do_agent_redo(self) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("redo"))


    def _agent_get_history(self) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_history", {}))


    def _agent_suggest_companions(
        self,
        species_key: str,
        exclude_antagonists_of: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.dispatch("suggest_companions", {"species_key": species_key, "exclude_antagonists_of": exclude_antagonists_of}))


    def _agent_find_compatible_sets(
        self,
        candidates: list[str],
        size: int = 3,
        must_include: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.dispatch("find_compatible_sets", {"candidates": candidates, "size": size, "must_include": must_include}))


    def _agent_find_sets_for_bed(
        self,
        bed_plants: list[str],
        size: int = 3,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("find_sets_for_bed", {"bed_plants": bed_plants, "size": size}))


    def _agent_check_placement(
        self,
        species_key: str,
        bed_id: str,
        bed_plants: list[str] | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("check_placement", {"species_key": species_key, "bed_id": bed_id, "bed_plants": bed_plants}))


    def _do_agent_check_placement(
        self,
        species_key: str,
        bed_id: str,
        bed_plants: list[str] | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("check_placement", species_key=species_key, bed_id=bed_id, bed_plants=bed_plants))


    def _agent_bed_species_keys(self, bed_id: UUID) -> list[str] | None:
        return garden.bed_species_keys(self.op_context, bed_id)


    def _agent_resolve_soil_bed(self, bed_id: str) -> Any:
        return garden.resolve_soil_bed(self.op_context, bed_id)


    def _agent_succession_plan_raw(self, bed_id: str) -> dict[str, Any] | None:
        return garden.succession_plan_raw(self.op_context, bed_id)


    def _agent_get_succession_plan(
        self,
        bed_id: str,
        year: int | None = None,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_succession_plan", {"bed_id": bed_id, "year": year, "today": today}))


    def _do_agent_get_succession_plan(
        self,
        bed_id: str,
        year: int | None,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_succession_plan", bed_id=bed_id, year=year, today=today))


    def _agent_find_succession_gaps(
        self,
        bed_id: str,
        year: int | None = None,
        today: str | None = None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.dispatch("find_succession_gaps", {"bed_id": bed_id, "year": year, "today": today}))


    def _do_agent_find_succession_gaps(
        self,
        bed_id: str,
        year: int | None,
        today: str | None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.run_operation("find_succession_gaps", bed_id=bed_id, year=year, today=today))


    def _agent_suggest_succession(
        self,
        bed_id: str,
        gap_start: str,
        gap_end: str,
        candidates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.dispatch("suggest_succession", {"bed_id": bed_id, "gap_start": gap_start, "gap_end": gap_end, "candidates": candidates}))


    def _do_agent_suggest_succession(
        self,
        bed_id: str,
        gap_start: str,
        gap_end: str,
        candidates: list[str] | None,
    ) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.run_operation("suggest_succession", bed_id=bed_id, gap_start=gap_start, gap_end=gap_end, candidates=candidates))


    def _agent_species_records(self, candidates: list[str] | None) -> list[dict[str, Any]]:
        return garden.species_records(candidates)


    def _agent_plan_families_before(self, plan_raw: dict[str, Any] | None, gap_start: str) -> list[str]:
        return garden.plan_families_before(plan_raw, gap_start)


    def _agent_rotation_avoid_families(self, bed_id: str) -> list[str]:
        return garden.rotation_avoid_families(self.op_context, bed_id)


    def _agent_concurrent_species_keys(
        self, plan_raw: dict[str, Any] | None, gap_start: str, gap_end: str
    ) -> list[str]:
        return garden.concurrent_species_keys(plan_raw, gap_start, gap_end)


    def _agent_set_succession_plan(
        self,
        bed_id: str,
        entries: list[dict[str, Any]] | None,
        year: int | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_succession_plan", {"bed_id": bed_id, "entries": entries, "year": year}))


    def _do_agent_set_succession_plan(
        self,
        bed_id: str,
        entries: list[dict[str, Any]] | None,
        year: int | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_succession_plan", bed_id=bed_id, entries=entries, year=year))


    def _agent_set_frost_alerts(self, alerts: list[Any]) -> None:
        """Keep an application-owned copy of the frost alerts (US-D3.3)."""
        host = self._host
        host._agent_frost_alerts = list(alerts or [])


    def _agent_build_task_state(
        self, today: datetime.date, *, year: int | None = None,
        actionable_only: bool = True,
    ) -> Any:
        return garden.build_task_state(self.op_context, today, year=year, actionable_only=actionable_only)


    def _agent_reference_date(self, today: str | None) -> datetime.date:
        return garden.reference_date(today)


    def _agent_get_tasks(
        self,
        from_date: str | None = None,
        to_date: str | None = None,
        source: str | None = None,
        bed_id: str | None = None,
        species_key: str | None = None,
        include_dismissed: bool = False,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_tasks", {"from_date": from_date, "to_date": to_date, "source": source, "bed_id": bed_id, "species_key": species_key, "include_dismissed": include_dismissed, "today": today}))


    def _do_agent_get_tasks(
        self,
        from_date: str | None,
        to_date: str | None,
        source: str | None,
        bed_id: str | None,
        species_key: str | None,
        include_dismissed: bool,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_tasks", from_date=from_date, to_date=to_date, source=source, bed_id=bed_id, species_key=species_key, include_dismissed=include_dismissed, today=today))


    def _agent_get_task_calendar(
        self,
        year: int | None = None,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_task_calendar", {"year": year, "today": today}))


    def _do_agent_get_task_calendar(
        self,
        year: int | None,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_task_calendar", year=year, today=today))


    def _agent_add_manual_task(
        self,
        title: str,
        date: str | None = None,
        notes: str | None = None,
        bed_id: str | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("add_manual_task", {"title": title, "date": date, "notes": notes, "bed_id": bed_id, "task_id": task_id}))


    def _agent_edit_manual_task(
        self,
        title: str,
        date: str | None = None,
        notes: str | None = None,
        bed_id: str | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("edit_manual_task", {"title": title, "date": date, "notes": notes, "bed_id": bed_id, "task_id": task_id}))


    def _do_agent_manual_task(
        self,
        title: str,
        date: str | None,
        notes: str | None,
        bed_id: str | None,
        task_id: str | None,
        *,
        adding: bool,
    ) -> dict[str, Any]:
        return garden.manual_task(self.op_context, title, date, notes, bed_id, task_id, adding=adding)


    def _agent_refuse_generated_task(self, task_id: str) -> NoReturn:
        garden.refuse_generated_task(task_id)


    def _agent_delete_manual_task(self, task_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("delete_manual_task", {"task_id": task_id}))


    def _do_agent_delete_manual_task(self, task_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("delete_manual_task", task_id=task_id))


    @staticmethod
    def _agent_global_target_id() -> str:
        return garden.global_target_id()


    def _agent_soil_target(self, bed_id: str | None) -> tuple[str, str, bool]:
        return garden.soil_target(self.op_context, bed_id)


    def _agent_get_soil_status(
        self,
        bed_id: str | None = None,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_soil_status", {"bed_id": bed_id, "today": today}))


    def _do_agent_get_soil_status(
        self,
        bed_id: str | None,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_soil_status", bed_id=bed_id, today=today))


    def _agent_effective_soil(self, target_id: str) -> tuple[Any, str, Any]:
        return garden.effective_soil(self.op_context, target_id)


    def _agent_soil_bed_ids(self) -> list[str]:
        return garden.soil_bed_ids(self.op_context)


    def _agent_recommend_amendments(
        self,
        bed_id: str,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("recommend_amendments", {"bed_id": bed_id, "today": today}))


    def _do_agent_recommend_amendments(
        self,
        bed_id: str,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("recommend_amendments", bed_id=bed_id, today=today))


    def _agent_get_soil_mismatches(
        self,
        bed_id: str | None = None,
        today: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("get_soil_mismatches", {"bed_id": bed_id, "today": today}))


    def _do_agent_get_soil_mismatches(
        self,
        bed_id: str | None,
        today: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("get_soil_mismatches", bed_id=bed_id, today=today))


    def _agent_record_soil_test(
        self,
        bed_id: str | None = None,
        ph: float | None = None,
        n_level: int | None = None,
        p_level: int | None = None,
        k_level: int | None = None,
        ca_level: int | None = None,
        mg_level: int | None = None,
        s_level: int | None = None,
        soil_texture: str | None = None,
        test_date: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("record_soil_test", {"bed_id": bed_id, "ph": ph, "n_level": n_level, "p_level": p_level, "k_level": k_level, "ca_level": ca_level, "mg_level": mg_level, "s_level": s_level, "soil_texture": soil_texture, "test_date": test_date, "notes": notes}))


    def _do_agent_record_soil_test(
        self,
        bed_id: str | None,
        ph: float | None,
        n_level: int | None,
        p_level: int | None,
        k_level: int | None,
        ca_level: int | None,
        mg_level: int | None,
        s_level: int | None,
        soil_texture: str | None,
        test_date: str | None,
        notes: str | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("record_soil_test", bed_id=bed_id, ph=ph, n_level=n_level, p_level=p_level, k_level=k_level, ca_level=ca_level, mg_level=mg_level, s_level=s_level, soil_texture=soil_texture, test_date=test_date, notes=notes))


    def _agent_get_plant_lists(self) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.dispatch("get_plant_lists", {}))


    def _do_agent_get_plant_lists(self) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.run_operation("get_plant_lists"))


    def _agent_known_species_keys(self) -> set[str]:
        return garden.known_species_keys(self.op_context)


    def _agent_linked_roof_ridge(self, item: Any) -> list[Any]:
        return resolve.linked_roof_ridge(item)


    def _agent_require_unconstrained(
        self,
        item: Any,
        item_id: str,
        tool_name: str,
    ) -> None:
        return resolve.require_unconstrained(self.op_context, item, item_id, tool_name)


    def _agent_resize_object(
        self,
        item_id: str,
        width: float | None,
        height: float | None,
        radius: float | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("resize_object", {"item_id": item_id, "width": width, "height": height, "radius": radius}))


    def _do_agent_resize_object(
        self,
        item_id: str,
        width: float | None,
        height: float | None,
        radius: float | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("resize_object", item_id=item_id, width=width, height=height, radius=radius))


    def _agent_rotate_object(
        self, item_id: str, angle: float, relative: bool
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("rotate_object", {"item_id": item_id, "angle": angle, "relative": relative}))


    def _do_agent_rotate_object(
        self, item_id: str, angle: float, relative: bool
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("rotate_object", item_id=item_id, angle=angle, relative=relative))


    def _agent_resolve_vertex_item(self, item_id: str, tool_name: str) -> Any:
        return geometry.resolve_vertex_item(self.op_context, item_id, tool_name)


    def _agent_validate_vertex_point(
        self, x: float, y: float
    ) -> tuple[float, float]:
        return geometry.validate_vertex_point(self.op_context, x, y)


    def _agent_set_vertex(
        self, item_id: str, index: int, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_vertex", {"item_id": item_id, "index": index, "x": x, "y": y}))


    def _do_agent_set_vertex(
        self, item_id: str, index: int, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_vertex", item_id=item_id, index=index, x=x, y=y))


    def _agent_execute_vertex_command(
        self, item: Any, command: Command
    ) -> Command:
        return geometry.execute_vertex_command(self.op_context, item, command)

    def _agent_add_vertex(
        self, item_id: str, index: int, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("add_vertex", {"item_id": item_id, "index": index, "x": x, "y": y}))


    def _do_agent_add_vertex(
        self, item_id: str, index: int, x: float, y: float
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("add_vertex", item_id=item_id, index=index, x=x, y=y))


    def _agent_delete_vertex(self, item_id: str, index: int) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("delete_vertex", {"item_id": item_id, "index": index}))


    def _do_agent_delete_vertex(self, item_id: str, index: int) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("delete_vertex", item_id=item_id, index=index))


    def _agent_vertex_result(
        self,
        item: Any,
        item_id: str,
        *,
        action: str,
        command: Any,
        index: int,
        actual: Any,
    ) -> dict[str, Any]:
        return geometry.vertex_result(self.op_context, item, item_id, action=action, command=command, index=index, actual=actual)


    def _agent_set_species(
        self, item_id: str, species: str | None, apply_database_size: bool
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_species", {"item_id": item_id, "species": species, "apply_database_size": apply_database_size}))


    def _do_agent_set_species(
        self, item_id: str, species: str | None, apply_database_size: bool
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_species", item_id=item_id, species=species, apply_database_size=apply_database_size))


    def _agent_set_parent_bed(self, item_id: str, bed_id: str | None) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_parent_bed", {"item_id": item_id, "bed_id": bed_id}))


    def _do_agent_set_parent_bed(
        self, item_id: str, bed_id: str | None
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_parent_bed", item_id=item_id, bed_id=bed_id))


    def _agent_arrange_object(self, item_id: str, action: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("arrange_object", {"item_id": item_id, "action": action}))


    def _do_agent_arrange_object(self, item_id: str, action: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("arrange_object", item_id=item_id, action=action))


    def _agent_resolve_layer(self, layer_id: str) -> Any:
        return resolve.resolve_layer(self.op_context, layer_id)


    def _agent_set_object_layer(self, item_id: str, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_object_layer", {"item_id": item_id, "layer_id": layer_id}))


    def _do_agent_set_object_layer(self, item_id: str, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_object_layer", item_id=item_id, layer_id=layer_id))


    def _agent_create_layer(self, name: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("create_layer", {"name": name}))


    def _do_agent_create_layer(self, name: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("create_layer", name=name))


    def _agent_rename_layer(self, layer_id: str, name: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("rename_layer", {"layer_id": layer_id, "name": name}))


    def _do_agent_rename_layer(self, layer_id: str, name: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("rename_layer", layer_id=layer_id, name=name))


    def _agent_delete_layer(self, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("delete_layer", {"layer_id": layer_id}))


    def _do_agent_delete_layer(self, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("delete_layer", layer_id=layer_id))


    def _agent_set_active_layer(self, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_active_layer", {"layer_id": layer_id}))


    def _do_agent_set_active_layer(self, layer_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_active_layer", layer_id=layer_id))


    def _agent_set_layer_property(
        self,
        layer_id: str,
        visible: bool | None,
        opacity: float | None,
        locked: bool | None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.dispatch("set_layer_property", {"layer_id": layer_id, "visible": visible, "opacity": opacity, "locked": locked}))


    def _do_agent_set_layer_property(
        self,
        layer_id: str,
        visible: bool | None = None,
        opacity: float | None = None,
        locked: bool | None = None,
    ) -> dict[str, Any]:
        return cast("dict[str, Any]", self.run_operation("set_layer_property", layer_id=layer_id, visible=visible, opacity=opacity, locked=locked))


    @staticmethod
    def _agent_require_layer_name(name: str) -> str:
        return resolve.require_layer_name(name)


    def _agent_resolve_plant(self, item_id: str, tool_name: str) -> Any:
        return resolve.resolve_plant(self.op_context, item_id, tool_name)


    def _agent_object_type_name(self, item: Any) -> str:
        return resolve.object_type_name(item)


    def _agent_refresh_soil_mismatches(self) -> None:
        return resolve.refresh_soil_mismatches(self.op_context)


    def _resolve_agent_read_item(self, item_id: str) -> Any:
        return resolve.resolve_read_item(self.op_context, item_id)


    def _resolve_agent_item(self, item_id: str) -> Any:
        return resolve.resolve_item(self.op_context, item_id)


    def _agent_item_is_locked(self, item: Any) -> bool:
        return resolve.item_is_locked(self.op_context, item)


    def _agent_item_constraints(self, item: Any) -> list[Any]:
        return resolve.item_constraints(self.op_context, item)


    def _agent_document_items(self) -> list[Any]:
        return resolve.document_items(self.op_context)


    @staticmethod
    def _agent_item_uuid(item: Any) -> Any:
        return resolve.item_uuid(item)


    def _agent_require_unique_items(
        self, items: list[Any], *, action: str = "delete_object"
    ) -> None:
        return resolve.require_unique_items(self.op_context, items, action=action)


    def _maybe_start_agent_api(self) -> None:
        """Start the Agent API server iff it is enabled in settings."""
        host = self._host
        from open_garden_planner.app.settings import get_settings

        if get_settings().agent_api_enabled:
            host._start_agent_api()


    def _start_agent_api(self) -> None:
        """Start the embedded MCP server, surfacing failures in the status bar."""
        host = self._host
        from open_garden_planner.agent_api import (
            AgentApiServer,
            PortInUseError,
        )
        from open_garden_planner.app.settings import get_settings

        if host._agent_server is not None and host._agent_server.is_running:
            return
        settings = get_settings()
        port = settings.agent_api_port
        providers = host._build_agent_providers()
        writes_enabled = settings.agent_api_writes_enabled
        # Only read (and thus auto-generate) the token when writes are on, so a
        # user who never enables editing never has a token sitting in settings.
        write_token = settings.agent_api_token if writes_enabled else None
        try:
            server = AgentApiServer(
                providers,
                port=port,
                write_token=write_token,
                writes_enabled=writes_enabled,
            )
            server.start()
        except PortInUseError:
            host._agent_server = None
            cast(Any, host.statusBar()).showMessage(
                QCoreApplication.translate("GardenPlannerApp", "Agent API: port {port} is already in use").format(port=port),
                8000,
            )
            return
        except Exception:
            host._agent_server = None
            logger.exception("Agent API failed to start")
            cast(Any, host.statusBar()).showMessage(
                QCoreApplication.translate("GardenPlannerApp", "Agent API failed to start (see log)"), 8000
            )
            return
        host._agent_server = server
        cast(Any, host.statusBar()).showMessage(
            QCoreApplication.translate("GardenPlannerApp", "Agent API running at {url}").format(url=server.url), 5000
        )


    def _build_agent_providers(self) -> Any:
        """Build the one production provider graph used by the embedded MCP server.

        Keeping construction separate from server lifecycle gives integration
        tests a way to drive the exact application wiring over MCP without
        duplicating the write orchestration in a test-only provider bundle.
        """
        host = self._host
        from open_garden_planner.agent_api import AgentProviders
        from open_garden_planner.agent_api.providers import OperationDispatcher

        return AgentProviders(
            operations=OperationDispatcher(run=self.call_operation),
            snapshot=host._agent_snapshot,
            diagnostics=host._agent_diagnostics,
            render=host._agent_render,
            render_3d=host._agent_render_3d,
            save_plan=host._agent_save_plan,
            new_plan=host._agent_new_plan,
            open_plan=host._agent_open_plan,
            export_pdf=host._agent_export_pdf,
            export_dxf=host._agent_export_dxf,
            export_csv=host._agent_export_csv,
            create_object=host._agent_create_object,
            get_geometry=host._agent_get_geometry,
            move_object=host._agent_move_object,
            set_object_position=host._agent_set_object_position,
            delete_object=host._agent_delete_object,
            resize_object=host._agent_resize_object,
            rotate_object=host._agent_rotate_object,
            set_vertex=host._agent_set_vertex,
            add_vertex=host._agent_add_vertex,
            delete_vertex=host._agent_delete_vertex,
            set_species=host._agent_set_species,
            set_parent_bed=host._agent_set_parent_bed,
            arrange_object=host._agent_arrange_object,
            set_object_layer=host._agent_set_object_layer,
            create_layer=host._agent_create_layer,
            rename_layer=host._agent_rename_layer,
            delete_layer=host._agent_delete_layer,
            set_active_layer=host._agent_set_active_layer,
            set_layer_property=host._agent_set_layer_property,
            undo=host._agent_undo,
            redo=host._agent_redo,
            get_history=host._agent_get_history,
            suggest_companions=host._agent_suggest_companions,
            find_compatible_sets=host._agent_find_compatible_sets,
            find_sets_for_bed=host._agent_find_sets_for_bed,
            check_placement=host._agent_check_placement,
            get_succession_plan=host._agent_get_succession_plan,
            find_succession_gaps=host._agent_find_succession_gaps,
            suggest_succession=host._agent_suggest_succession,
            set_succession_plan=host._agent_set_succession_plan,
            get_tasks=host._agent_get_tasks,
            get_task_calendar=host._agent_get_task_calendar,
            add_manual_task=host._agent_add_manual_task,
            edit_manual_task=host._agent_edit_manual_task,
            delete_manual_task=host._agent_delete_manual_task,
            get_soil_status=host._agent_get_soil_status,
            recommend_amendments=host._agent_recommend_amendments,
            get_soil_mismatches=host._agent_get_soil_mismatches,
            record_soil_test=host._agent_record_soil_test,
            get_plant_lists=host._agent_get_plant_lists,
            plan_date=lambda: self._agent_plan_date().isoformat(),
        )


    def _stop_agent_api(self) -> None:
        """Stop the embedded MCP server if it is running."""
        host = self._host
        if host._agent_server is not None:
            # Abort any in-flight main-thread hops first so the server thread's
            # tool handler returns at once — otherwise stop()'s join could wait
            # on a queued call the (now tearing-down) main thread won't service.
            host._agent_bridge.abort_pending()
            host._agent_server.stop()
            host._agent_server = None


