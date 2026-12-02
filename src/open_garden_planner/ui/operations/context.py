"""``OpContext``: what an operation body may reach (#813, ADR-084).

The app builds ONE context (``AgentHost.op_context``) and hands it to every body,
whether the GUI or the agent dispatcher calls it. The context reads each object from
the app **when it is asked for**, never at construction:

* the app builds its context before its canvas, its services and its 3D workspace
  exist (``GardenPlannerApp.__init__`` creates ``AgentHost`` first);
* a few objects are replaced while the app runs (the 3D workspace is built on first
  use), and a cached reference would go stale;
* tests drive operations through stand-in hosts that carry only the objects the
  operation under test needs (``tests/integration/test_agent_api_group_notes.py``).

``scene.constraint_graph`` is deliberately NOT a property: opening a plan replaces
the graph object, so a body always reads it from the scene at the time it runs.

This module imports nothing from ``agent_api`` or ``app``; the source is typed
``Any`` (the app's main window, or a stand-in with the same attribute names).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    import datetime

    from open_garden_planner.core.commands import CommandManager
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.core.sim_clock import SimClock
    from open_garden_planner.models.plant_lists import PlantListStore
    from open_garden_planner.models.seed_inventory import SeedInventoryStore
    from open_garden_planner.services.companion_planting_service import (
        CompanionPlantingService,
    )
    from open_garden_planner.services.guild_library import GuildLibrary
    from open_garden_planner.services.plant_library import PlantLibrary
    from open_garden_planner.services.soil_service import SoilService
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class OpContext:
    """The scene, the view, the undo stack, the stores and the app hooks a body needs.

    Args:
        source: The object that owns them: the app's main window, whose attribute
            names (``canvas_scene``, ``canvas_view``, ``_project_manager``, ...) this
            class reads on every access.
    """

    def __init__(self, source: Any) -> None:
        self._source = source

    # -- the plan ---------------------------------------------------------------
    @property
    def scene(self) -> CanvasScene:
        """The live canvas scene (items, layers, the constraint graph)."""
        return cast("CanvasScene", self._source.canvas_scene)

    @property
    def view(self) -> CanvasView:
        """The canvas view."""
        return cast("CanvasView", self._source.canvas_view)

    @property
    def command_manager(self) -> CommandManager:
        """The plan's ONE undo stack. Push with ``execute`` or ``register_applied`` only."""
        return cast("CommandManager", self._source.canvas_view.command_manager)

    @property
    def project_manager(self) -> ProjectManager:
        """The open document: its file, its dirty flag and its ``ProjectData`` stores."""
        return cast("ProjectManager", self._source._project_manager)

    # -- services and stores ----------------------------------------------------
    @property
    def soil_service(self) -> SoilService:
        """The soil records of the open plan."""
        return cast("SoilService", self._source._soil_service)

    @property
    def companion_service(self) -> CompanionPlantingService:
        """The companion-planting rules."""
        return cast("CompanionPlantingService", self._source._companion_service)

    @property
    def sim_clock(self) -> SimClock:
        """The one simulation clock (the plan date, ADR-053/062)."""
        return cast("SimClock", self._source._sim_clock)

    @property
    def workspace(self) -> Any:
        """The 3D workspace, or ``None`` while the app has not built one."""
        return getattr(self._source, "_workspace", None)

    @property
    def frost_alerts(self) -> list[Any] | None:
        """The app's copy of the current frost alerts, or ``None`` when there are none."""
        return getattr(self._source, "_agent_frost_alerts", None) or None

    @property
    def tasks_view(self) -> Any:
        """The Tasks tab, refreshed after a task or soil write."""
        return self._source.tasks_view

    @property
    def calendar_view(self) -> Any:
        """The planting calendar, refreshed after a soil write."""
        return self._source.calendar_view

    # -- the app-wide libraries (#822) ------------------------------------------
    # Kept outside the plan file; shared by every plan; nothing in them is undoable.
    # The source may carry its own instance (a test's temporary store, or the panel
    # that owns one); without one the app-wide instance is used. A body asks for the
    # store here and never calls a ``get_...()`` accessor itself, so a test injects one.
    @property
    def plant_list_store(self) -> PlantListStore:
        """The plant lists and the favourites (``plant_lists.json``)."""
        found = getattr(self._source, "plant_list_store", None)
        if found is None:
            from open_garden_planner.models.plant_lists import get_plant_list_store

            found = get_plant_list_store()
        return cast("PlantListStore", found)

    @property
    def seed_inventory(self) -> SeedInventoryStore:
        """The seed inventory (``seed_inventory.json``)."""
        found = getattr(self._source, "seed_inventory", None)
        if found is None:
            from open_garden_planner.models.seed_inventory import get_seed_inventory

            found = get_seed_inventory()
        return cast("SeedInventoryStore", found)

    @property
    def plant_library(self) -> PlantLibrary:
        """The custom plants (``custom_plants.json``)."""
        found = getattr(self._source, "plant_library", None)
        if found is None:
            from open_garden_planner.services.plant_library import get_plant_library

            found = get_plant_library()
        return cast("PlantLibrary", found)

    def guild_library(self) -> GuildLibrary:
        """The guild templates, read from disk NOW (it is not a shared object).

        ``GuildLibrary()`` reads the bundled and the user folders when it is built, so
        a body builds one per call and sees what another window saved a moment ago."""
        found = getattr(self._source, "guild_library", None)
        if found is not None:
            found.reload()
            return cast("GuildLibrary", found)
        from open_garden_planner.services.guild_library import GuildLibrary

        return GuildLibrary()

    def refresh_seed_inventory(self) -> None:
        """Reload the Seed Inventory tab, which does not hear about store changes."""
        view = getattr(self._source, "seed_inventory_view", None)
        if view is not None:
            view.refresh()

    def refresh_custom_plants(self) -> None:
        """Reload the Manage Custom Plants dialog while it is open (it reads once)."""
        refresh = getattr(self._source, "refresh_custom_plants", None)
        if callable(refresh):
            refresh()

    # -- app hooks (the same methods the menus run) -----------------------------
    def plan_tab_showing(self) -> bool:
        """Whether the Garden Plan tab (tab 0, which holds the 3D workspace) is in front.

        True for a source without tabs (a workspace built on its own, a test)."""
        tabs = getattr(self._source, "_tab_widget", None)
        return tabs is None or bool(tabs.currentIndex() == 0)

    def show_plan_tab(self) -> bool:
        """Bring the Garden Plan tab to the front, as the View menu's workspace entries
        do (#835). Returns whether the tab was changed; False for a source without tabs."""
        tabs = getattr(self._source, "_tab_widget", None)
        if tabs is None or tabs.currentIndex() == 0:
            return False
        tabs.setCurrentIndex(0)
        return True

    def flush_pending_panel_edits(self) -> None:
        """Commit a half-typed edit in a side panel before the document changes."""
        self._source._flush_pending_panel_edits()

    def new_document(
        self, *, width_cm: float, height_cm: float, garden_year: int | None = None
    ) -> None:
        """Start a new empty plan: the method File > New runs after its dialog."""
        if garden_year is None:
            self._source._new_project_document(width_cm=width_cm, height_cm=height_cm)
        else:
            self._source._new_project_document(
                width_cm=width_cm, height_cm=height_cm, garden_year=garden_year
            )

    def load_project_file(self, path: str, *, as_template: bool = False) -> None:
        """Load a ``.ogp`` file, RAISING on a parse failure (no message box).

        ``as_template`` opens it as File > New from template does: an untitled copy
        that counts as changed and is not added to the recent list."""
        if as_template:
            self._source._load_project_file(path, as_template=True)
        else:
            self._source._load_project_file(path)

    def end_showcase_after_save(self, path: Path) -> None:
        """End a bundled example's showcase once it is saved as the user's plan (#795)."""
        self._source._end_showcase_after_save(path)

    def lookup_bed_area_m2(self, target_id: str) -> float:
        """A bed's area in square metres, as the soil panels compute it (0.0 if unknown)."""
        return cast(float, self._source._lookup_bed_area_m2(target_id))

    def companion_species_name(self, item: Any) -> str:
        """The species name the companion panels use for a plant item."""
        return cast(str, self._source._companion_species_name(item))

    def refresh_companion_panel(self) -> None:
        """Redraw the Companion Planting panel after its data changed (#834).

        A no-op for a source without the panel (a context built in a test)."""
        panel = getattr(self._source, "companion_panel", None)
        if panel is not None:
            panel.refresh()

    # -- the window's view and sun controls (#824) -------------------------------
    @property
    def view_controls(self) -> Any:
        """The window's ``app.view_controls.ViewControls``: tabs, toggles, menu ticks.

        ``None`` for a source without one (a context built in a test over a bare scene);
        the operations of ``view_state`` and ``settings`` then refuse nothing silently:
        they raise, because a source without the window cannot show a view state."""
        return getattr(self._source, "_view_controls", None)

    @property
    def sun_toolbar(self) -> Any:
        """The sun toolbar (animation, playback mode and speed), or ``None``."""
        return getattr(self._source, "_sun_toolbar", None)

    @property
    def live_sun_map(self) -> Any:
        """The shared Hours of Sun map (``enabled``, ``set_enabled``), or ``None``."""
        return getattr(self._source, "_live_sun_map", None)

    def plan_date(self) -> datetime.date:
        """The plan date an agent writes and reads must see.

        The canvas reads the one SimClock, but a tour that sweeps the year moves that
        clock frame by frame (ADR-072). While it does, the owner's date is the held
        one: a plant an agent creates then is planted on the owner's day, and
        ``as_of_date`` reports it, not the video's current frame (issue #730)."""
        capture = getattr(self.workspace, "capture", None)
        held = capture.owner_plan_date() if capture is not None else None
        if held is not None:
            return cast("datetime.date", held)
        return self.sim_clock.plan_date


_logger = logging.getLogger(__name__)


def required_context(context: OpContext | None, owner: str) -> OpContext | None:
    """``context``, or ``None`` with a logged ERROR when a widget was never given one.

    The views and dialogs that write plan data run the app's ONE context
    (``AgentHost.op_context``), set when the app builds them, so a write refreshes every
    other open view and lands on the app's undo stack. A widget without one never makes a
    private context (whose undo stack and refreshes nobody else would see): the write is
    dropped and logged. A test gives the widget a context like the app does.
    """
    if context is None:
        _logger.error(
            "%s has no operation context; the write was dropped (the app sets one with "
            "set_operation_context or the operation_context argument)", owner,
        )
    return context


class _Overlay:
    """A context source: the given attributes first, then the app's own source."""

    def __init__(self, base: Any, overrides: dict[str, Any]) -> None:
        self.__dict__["_overlay_base"] = base
        self.__dict__.update(overrides)

    def __getattr__(self, name: str) -> Any:
        base = self.__dict__["_overlay_base"]
        if base is None:
            raise AttributeError(name)
        return getattr(base, name)


def app_operation_context(widget: Any) -> OpContext | None:
    """The app's one context (``AgentHost.op_context``) for a widget inside the app's
    window, or ``None`` for a widget built on its own (a test)."""
    candidates: list[Any] = []
    current = widget
    while current is not None:
        candidates.append(current)
        parent = getattr(current, "parentWidget", None)
        current = parent() if callable(parent) else None
    window = getattr(widget, "window", None)
    if callable(window):
        candidates.append(window())
    for candidate in candidates:
        host = getattr(candidate, "_agent_host", None)
        context = getattr(host, "op_context", None)
        if isinstance(context, OpContext):
            return context
    return None


def library_context(widget: Any, **stores: Any) -> OpContext:
    """The context a library widget's write runs with (#822).

    The app's own context when the widget is in the app's window, so a write runs the
    app's refresh hooks (an open Manage Custom Plants dialog, the Seed Inventory tab);
    ``stores`` (the widget's own store, the one a test injects) come first. A widget
    built on its own gets a context over ``stores`` alone, whose hooks do nothing.
    """
    app = app_operation_context(widget) if widget is not None else None
    return OpContext(_Overlay(app._source if app is not None else None, stores))


def in_plan_scene(item: Any) -> bool:
    """Whether ``item`` is in a plan's scene (a ``CanvasScene``, which the operations
    resolve ids in), not loose or in a bare ``QGraphicsScene`` (a test's)."""
    scene = item.scene() if item is not None else None
    return scene is not None and callable(getattr(scene, "find_item_by_id", None))


def item_context(widget: Any, item: Any, command_manager: Any = None) -> OpContext | None:
    """The context an edit of ``item`` runs with, from a panel or the item itself (#826).

    The app's own context when ``widget`` is in the app's window (a Properties or Plant
    Details panel edit, a canvas item's context menu: the item's view is in the window),
    so the step lands on the plan's one undo stack. Outside the app (a test that builds a
    panel or a scene on its own) the context is the item's own scene with
    ``command_manager``, else the scene's view's stack, else the scene's own; without
    any the edit is applied on a stack nobody keeps, as such a panel applied it before. ``None`` for an
    item outside any scene: it is no plan's object, and nothing is changed.
    """
    scene = item.scene() if item is not None else None
    views = scene.views() if scene is not None else []
    for owner in (widget, *views):
        app = app_operation_context(owner) if owner is not None else None
        if app is not None:
            return app
    if scene is None:
        return None
    if command_manager is None:
        command_manager = next(
            (getattr(view, "command_manager", None) for view in views
             if getattr(view, "command_manager", None) is not None),
            None,
        )
    if command_manager is None:
        getter = getattr(scene, "get_command_manager", None)
        command_manager = getter() if callable(getter) else None
    if command_manager is None:
        from open_garden_planner.core.commands import CommandManager

        command_manager = CommandManager()
    view = _Overlay(views[0] if views else None, {"command_manager": command_manager})
    return OpContext(_Overlay(None, {"canvas_scene": scene, "canvas_view": view}))


def workspace_context(workspace: Any, **overrides: Any) -> OpContext:
    """The context a 3D workspace's own control runs its operation with (#835).

    The app's own context when the workspace is in the app's window, so the mode switch
    brings the Garden Plan tab to the front and an operation reads the app's clock; a
    workspace built on its own gets a context over the workspace and ``overrides`` alone
    (``clock=`` becomes the sim clock), whose tab hooks do nothing.
    """
    app = app_operation_context(workspace)
    if app is not None:
        return app
    attributes: dict[str, Any] = {"_workspace": workspace}
    if "clock" in overrides:
        attributes["_sim_clock"] = overrides.pop("clock")
    attributes.update(overrides)
    return OpContext(_Overlay(None, attributes))
