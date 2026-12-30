"""Project management for Open Garden Planner.

Handles project state, serialization, and file I/O.
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import sys
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from PyQt6 import sip
from PyQt6.QtCore import QObject, QPointF, pyqtSignal
from PyQt6.QtGui import QColor, QTransform
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

from open_garden_planner.config.settings import active_language, get_settings
from open_garden_planner.core import camera_tours as plan_tours
from open_garden_planner.core import raised_bed_frame
from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.georeference import (
    GeoreferenceError,
    PlanGeoreference,
    georeference_from_plan,
)
from open_garden_planner.core.item_look import (
    adopt_pen,
    fill_brush,
    restore_stored_look,
    saved_stroke_colour,
    saved_stroke_width,
    stroke_style_of,
)
from open_garden_planner.core.object_types import PathFenceStyle, StrokeStyle
from open_garden_planner.core.plan_io import (
    PlanValidationError,
    finite_number,
    read_plan,
    validate_plan_data,
    write_plan,
)
from open_garden_planner.core.plan_north import (
    DEFAULT_NORTH_ANGLE_DEG,
    normalize_north_angle,
    north_angle_from_plan,
)
from open_garden_planner.core.scene3d.weather import WEATHERS, normalise_weather
from open_garden_planner.core.scene_index import rebuilt_scene_index
from open_garden_planner.core.surroundings import Surroundings
from open_garden_planner.models.layer import Layer, create_default_layers
from open_garden_planner.models.task import TASK_BED_ID_SEGMENTS

# File format version for backward compatibility.
#
# 1.4 (Phase 13 Package B): adds ``bezier`` and ``arc`` item types.
# v1.3 files load transparently with no new items.
#
# 1.5 (#1041, ADR-086): a plan carrying the top-level ``georeference`` key is stamped
# 1.5, so a build that predates the key refuses the file instead of loading it, dropping
# the anchor and losing it on the next save. A plan without a georeference stays 1.4 and
# opens everywhere (the additive-key promise of the other features is unchanged).
#
# A short-lived earlier draft also wrote a top-level ``paper_layouts``
# array for the Paper Space MVP; that feature was dropped before PR
# #191 merged because the existing ``pdf_report_service`` already
# covers print-to-PDF at chosen paper sizes. The loader silently
# ignores any ``paper_layouts`` key it encounters so projects saved by
# those draft builds still open.
FILE_VERSION = "1.4"
FILE_VERSION_GEOREFERENCE = "1.5"
#: The newest format this build reads. Only a georeferenced file is stamped 1.5.
MAX_SUPPORTED_FILE_VERSION = FILE_VERSION_GEOREFERENCE


def _is_newer_file_version(file_version: str, supported_version: str) -> bool:
    """Return True if ``file_version`` is strictly newer than ``supported_version``.

    Versions are ``X.Y`` strings. Unparseable strings are treated as
    equal-or-older so legacy files (e.g. an early build that wrote
    "1.0" or no version key at all) still open.
    """
    def _parse(v: str) -> tuple[int, int] | None:
        try:
            parts = v.split(".")
            return (int(parts[0]), int(parts[1]))
        except (ValueError, IndexError):
            return None

    a = _parse(file_version)
    b = _parse(supported_version)
    if a is None or b is None:
        return False
    return a > b


def _plan_weather(value: object) -> str:
    """A stored plan weather as one of the concrete ``WEATHERS``, else clear (#944).

    ``normalise_weather`` also accepts the UI's "today" choice; a plan may not store a
    forecast, so that one reads as clear.
    """
    weather = normalise_weather(value, "clear")
    return weather if weather in WEATHERS else "clear"


@dataclass
class ProjectData:
    """Data structure for a project."""

    canvas_width: float = 5000.0
    canvas_height: float = 3000.0
    objects: list[dict[str, Any]] = field(default_factory=list)
    layers: list[dict[str, Any]] = field(default_factory=list)
    constraints: list[dict[str, Any]] = field(default_factory=list)
    guides: list[dict[str, Any]] = field(default_factory=list)
    location: dict[str, Any] | None = None
    # #663: the direction of true north on the plan, clockwise from plan-up
    # (0 = north up). Additive: old files read 0, old apps ignore the key.
    north_angle_deg: float = DEFAULT_NORTH_ANGLE_DEG
    # The plan's WGS84 (lat, lon) <-> scene (x, y) anchor (#1041, ADR-086), stored RAW as
    # the additive top-level ``georeference`` key next to ``north_angle_deg``
    # (``core/georeference``; old files read None, old apps ignore it; a
    # ``metadata.georeference`` entry is not read). ``ProjectManager`` is the one parser.
    georeference: dict[str, Any] | None = None
    task_completions: list[str] = field(default_factory=list)
    seed_inventory: list[dict[str, Any]] = field(default_factory=list)
    # US-9.5: per-species user overrides for propagation step dates
    # shape: {species_key: {step_id: {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}}}
    propagation_overrides: dict[str, Any] = field(default_factory=dict)
    # US-10.5: crop rotation history
    crop_rotation: dict[str, Any] = field(default_factory=dict)
    # US-10.7: season management
    season_year: int | None = None
    # List of dicts: {"year": int, "file": "relative/or/absolute/path.ogp"}
    linked_seasons: list[dict[str, Any]] = field(default_factory=list)
    # US-12.10a: per-bed (and "global" default) soil test history
    # shape: {target_id: SoilTestHistory.to_dict()} where target_id is bed UUID or "global"
    soil_tests: dict[str, Any] = field(default_factory=dict)
    # US-12.7: per-bed and per-plant pest/disease log history
    # shape: {target_id: PestLogHistory.to_dict()} where target_id is a bed or plant UUID
    pest_disease_logs: dict[str, Any] = field(default_factory=dict)
    # US-12.6: user-entered prices for the shopping list, keyed by ShoppingListItem.id
    shopping_list_prices: dict[str, float] = field(default_factory=dict)
    # US-12.6: shopping-list rows the user already owns. Excluded from CSV /
    # PDF / clipboard export and from the dialog's grand total, but still
    # rendered (dimmed) in the table so the toggle is discoverable.
    excluded_shopping_items: list[str] = field(default_factory=list)

    # US-12.11: amendment-library allowlist + organic-preference flag.
    # ``None`` means "every amendment in the bundled library is enabled" — the
    # default for new projects so the calculator behaves identically to legacy
    # files. A non-``None`` list is the user's explicit toggleable allowlist.
    enabled_amendments: list[str] | None = None
    prefer_organic: bool = True

    # US-12.8: per-bed succession plans
    # shape: {bed_id: SuccessionPlan.to_dict()} where bed_id is a bed UUID string
    succession_plans: dict[str, Any] = field(default_factory=dict)
    auto_assign_permaculture_layers: bool = False

    # US-12.9: garden journal map-linked notes
    # shape: {note_id: JournalNote.to_dict()}; canvas pins reference notes by id
    garden_journal_notes: dict[str, Any] = field(default_factory=dict)

    # US-C2 (#188): task management.
    # manual_tasks shape: {task_id: ManualTask.to_dict()} (user-created tasks).
    manual_tasks: dict[str, Any] = field(default_factory=dict)
    # task_states shape: {task_id: {"status": "done"|"dismissed"|"open",
    #   "done_date"?: "YYYY-MM-DD", "snooze_until"?: "YYYY-MM-DD"}} — per-task
    # status for BOTH generated (deterministic id) and manual tasks. Sparse:
    # plain "open" with no snooze is never stored. Legacy task_completions are
    # folded into this on load (see ProjectManager.load).
    task_states: dict[str, Any] = field(default_factory=dict)

    # US-C1 (#188): harvest / yield log.
    # shape: {target_id: HarvestHistory.to_dict()} where target_id is a plant
    # or bed UUID string.
    harvest_logs: dict[str, Any] = field(default_factory=dict)

    # #737: named camera tours, [SavedTour.to_dict()]. Raw and untrusted here:
    # ``core/camera_tours.load_tours`` is the one reader (ADR-072 addendum).
    camera_tours: list[dict[str, Any]] = field(default_factory=list)

    # #944: the weather this plan opens in, one of ``weather.WEATHERS``. Additive:
    # absent means clear (the session's old default), and old apps ignore the key.
    weather: str = "clear"
    surroundings: Surroundings = Surroundings()

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        data: dict[str, Any] = {
            # A georeferenced plan is stamped 1.5 so an older build refuses it instead of
            # silently dropping the anchor on save (ADR-086).
            "version": FILE_VERSION_GEOREFERENCE if self.georeference else FILE_VERSION,
            "metadata": {
                "modified": datetime.now(UTC).isoformat(),
            },
            "canvas": {
                "width": self.canvas_width,
                "height": self.canvas_height,
            },
            "layers": self.layers,
            "objects": self.objects,
        }
        if self.constraints:
            data["constraints"] = self.constraints
        if self.guides:
            data["guides"] = self.guides
        if self.location:
            data["location"] = self.location
        if self.north_angle_deg:
            data["north_angle_deg"] = self.north_angle_deg
        if self.surroundings != Surroundings():
            data["surroundings"] = self.surroundings.to_dict()
        if self.georeference:
            data["georeference"] = self.georeference
        if self.task_completions:
            data["task_completions"] = sorted(self.task_completions)
        if self.seed_inventory:
            data["seed_inventory"] = self.seed_inventory
        if self.propagation_overrides:
            data["propagation_overrides"] = self.propagation_overrides
        if self.crop_rotation:
            data["crop_rotation"] = self.crop_rotation
        if self.season_year is not None:
            data["season_year"] = self.season_year
        if self.linked_seasons:
            data["linked_seasons"] = self.linked_seasons
        if self.soil_tests:
            data["soil_tests"] = self.soil_tests
        if self.pest_disease_logs:
            data["pest_disease_logs"] = self.pest_disease_logs
        if self.shopping_list_prices:
            data["shopping_list_prices"] = self.shopping_list_prices
        if self.excluded_shopping_items:
            data["excluded_shopping_items"] = sorted(self.excluded_shopping_items)

        if self.enabled_amendments is not None:
            data["enabled_amendments"] = sorted(self.enabled_amendments)
        if self.prefer_organic is False:
            data["prefer_organic"] = False
        if self.succession_plans:
            data["succession_plans"] = self.succession_plans
        if self.auto_assign_permaculture_layers:
            data["auto_assign_permaculture_layers"] = True
        if self.garden_journal_notes:
            data["garden_journal_notes"] = self.garden_journal_notes
        if self.manual_tasks:
            data["manual_tasks"] = self.manual_tasks
        if self.task_states:
            data["task_states"] = self.task_states
        if self.harvest_logs:
            data["harvest_logs"] = self.harvest_logs
        if self.camera_tours:
            data[plan_tours.PLAN_KEY] = self.camera_tours
        if self.weather != "clear":
            data["weather"] = self.weather
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectData:
        """Create ProjectData from dictionary."""
        canvas = data.get("canvas", {})
        return cls(
            canvas_width=canvas.get("width", 5000.0),
            canvas_height=canvas.get("height", 3000.0),
            layers=data.get("layers", []),
            objects=data.get("objects", []),
            constraints=data.get("constraints", []),
            guides=data.get("guides", []),
            location=data.get("location") or None,
            north_angle_deg=north_angle_from_plan(data.get("north_angle_deg")),
            surroundings=Surroundings.from_plan(data.get("surroundings")),
            # Pass the stored value through: a falsey non-dict is malformed and must reach
            # georeference_from_plan so the load logs it, not become "none" silently.
            georeference=data.get("georeference"),
            task_completions=data.get("task_completions", []),
            seed_inventory=data.get("seed_inventory", []),
            propagation_overrides=data.get("propagation_overrides", {}),
            crop_rotation=data.get("crop_rotation", {}),
            season_year=data.get("season_year"),
            linked_seasons=data.get("linked_seasons", []),
            soil_tests=data.get("soil_tests", {}),
            pest_disease_logs=data.get("pest_disease_logs", {}),
            shopping_list_prices=data.get("shopping_list_prices", {}),
            excluded_shopping_items=list(data.get("excluded_shopping_items", [])),

            enabled_amendments=data.get("enabled_amendments"),
            prefer_organic=bool(data.get("prefer_organic", True)),
            succession_plans=data.get("succession_plans", {}),
            auto_assign_permaculture_layers=bool(data.get("auto_assign_permaculture_layers", False)),
            garden_journal_notes=data.get("garden_journal_notes", {}),
            manual_tasks=data.get("manual_tasks", {}),
            task_states=data.get("task_states", {}),
            harvest_logs=data.get("harvest_logs", {}),
            camera_tours=data.get(plan_tours.PLAN_KEY) or [],  # of any type: load_tours decides
            weather=_plan_weather(data.get("weather")),
            # Note: `data.get("paper_layouts", ...)` is intentionally
            # not consumed here — the Paper Space feature was dropped
            # before PR #191 merged but earlier draft builds may have
            # written this key. Silently ignored.
        )


class ProjectManager(QObject):
    """Manages the current project state.

    Signals:
        project_changed: Emitted when project is loaded/saved (filename or None)
        dirty_changed: Emitted when dirty state changes
    """

    project_changed = pyqtSignal(object)  # str path or None
    dirty_changed = pyqtSignal(bool)
    before_save = pyqtSignal()
    location_changed = pyqtSignal(object)  # dict or None
    north_angle_changed = pyqtSignal(float)  # degrees clockwise from plan-up (#663)
    georeference_changed = pyqtSignal(object)  # PlanGeoreference | None
    task_completions_changed = pyqtSignal(object)  # set[str]
    seed_inventory_changed = pyqtSignal(object)    # list[SeedPacket]
    propagation_overrides_changed = pyqtSignal(object)  # dict
    crop_rotation_changed = pyqtSignal(object)  # dict
    season_changed = pyqtSignal(object)  # int year or None
    soil_tests_changed = pyqtSignal(object)  # dict[str, dict]
    pest_logs_changed = pyqtSignal(object)  # dict[str, dict]
    shopping_list_prices_changed = pyqtSignal(object)  # dict[str, float]
    excluded_shopping_items_changed = pyqtSignal(object)  # set[str]

    enabled_amendments_changed = pyqtSignal(object)  # list[str] or None
    prefer_organic_changed = pyqtSignal(bool)
    succession_plans_changed = pyqtSignal(object)  # dict[str, dict]
    permaculture_assignment_changed = pyqtSignal(bool)
    garden_journal_notes_changed = pyqtSignal(object)  # dict[str, dict]
    manual_tasks_changed = pyqtSignal(object)  # dict[str, dict] (US-C2)
    task_states_changed = pyqtSignal(object)  # dict[str, dict] (US-C2)
    harvest_logs_changed = pyqtSignal(object)  # dict[str, dict] (US-C1)
    camera_tours_changed = pyqtSignal(object)  # tuple[SavedTour, ...] (#737)

    def __init__(self, parent: QObject | None = None) -> None:
        """Initialize the project manager."""
        super().__init__(parent)
        self._current_file: Path | None = None
        # The title of the example or template this unsaved plan was opened from.
        self._template_title: str | None = None
        self._dirty = False
        #: Counts every dirty-state request, including the idempotent ones made
        #: while the project is already dirty. A cancelled placement compares
        #: it with the value it snapshotted, so a direct project edit made
        #: during the gesture (location, soil, tasks) cannot be cleared by the
        #: dirty restore (#909).
        self._dirty_serial = 0
        self._location: dict[str, Any] | None = None
        self._north_angle_deg: float = DEFAULT_NORTH_ANGLE_DEG
        self._georeference: PlanGeoreference | None = None
        self._task_completions: set[str] = set()
        self._seed_inventory: list[dict[str, Any]] = []
        self._propagation_overrides: dict[str, Any] = {}
        self._crop_rotation: dict[str, Any] = {}
        self._season_year: int | None = None
        self._linked_seasons: list[dict[str, Any]] = []
        self._soil_tests: dict[str, Any] = {}
        self._pest_logs: dict[str, Any] = {}
        self._shopping_list_prices: dict[str, float] = {}
        self._excluded_shopping_items: set[str] = set()

        self._enabled_amendments: list[str] | None = None
        self._prefer_organic: bool = True
        self._succession_plans: dict[str, Any] = {}
        self._auto_assign_permaculture_layers = False
        self._garden_journal_notes: dict[str, Any] = {}
        self._manual_tasks: dict[str, Any] = {}
        self._task_states: dict[str, Any] = {}
        self._harvest_logs: dict[str, Any] = {}
        self._camera_tours: tuple[plan_tours.SavedTour, ...] = ()
        self._plan_weather = "clear"
        self._last_load_skipped_items_count: int = 0
        self._last_load_skipped_tours_count: int = 0

    @property
    def last_load_skipped_items_count(self) -> int:
        """Count of undecodable objects skipped during the last project load."""
        return self._last_load_skipped_items_count

    @property
    def current_file(self) -> Path | None:
        """Path to current project file, or None if unsaved."""
        return self._current_file

    @property
    def is_dirty(self) -> bool:
        """Whether the project has unsaved changes."""
        return self._dirty

    @property
    def project_name(self) -> str:
        """Display name for the project, in the UI language.

        A plan that was never saved has no name of its own; the word it gets is
        the UI language's (#836). It is on a report's cover, a printout's
        footer, the window title and in the file name a save dialog SUGGESTS to
        the user. The Agent API does not build file names from it:
        :attr:`file_stem`.
        """
        if self._current_file:
            return self._current_file.stem
        return self.tr("Untitled")

    @property
    def file_stem(self) -> str:
        """The stem the Agent API builds a default export file name from.

        The file's stem, like :attr:`project_name`; for a plan that was never
        saved the untranslated ``Untitled``. A file an agent asks for without a
        path must have one name in every UI language: "Unbenannt.pdf" under a
        German UI is a file the agent's next call cannot predict.
        """
        if self._current_file:
            return self._current_file.stem
        return "Untitled"

    @property
    def display_name(self) -> str:
        """The plan's title for a reader: a report's cover, a print legend.

        The file's stem once the plan has a file. A plan opened from an example
        or a template has none yet and carries that template's title (#788) —
        ``project_name`` stays the name a save dialog suggests and ``file_stem``
        the one the Agent API's default file names are built from.
        """
        if self._current_file:
            return self._current_file.stem
        return self._template_title or self.project_name

    @property
    def location(self) -> dict[str, Any] | None:
        """Garden location data, or None if not set."""
        return self._location

    @property
    def north_angle_deg(self) -> float:
        """The direction of true north on the plan, clockwise from plan-up (#663).

        0 = north up; 135 = north down-right. Solar consumers turn a compass
        azimuth by this angle; no object is ever rotated.
        """
        return self._north_angle_deg

    def set_north_angle(self, angle_deg: object) -> None:
        """Set the plan's north orientation and mark the project dirty.

        The ONE writer besides load and new: the undoable
        ``SetPlanNorthCommand`` calls it for execute and for undo. Raises
        ``ValueError`` for a bool, a non-number or a non-finite angle, before
        anything is mutated.
        """
        angle = normalize_north_angle(angle_deg)
        if angle == self._north_angle_deg:
            return
        self._north_angle_deg = angle
        self.north_angle_changed.emit(angle)
        self.mark_dirty()

    @property
    def georeference(self) -> PlanGeoreference | None:
        """The plan's WGS84 <-> scene anchor, or None when never set."""
        return self._georeference

    def set_georeference(self, georef: PlanGeoreference | dict[str, Any] | None) -> None:
        """Set or clear the plan's georeference and mark the project dirty.

        The ONE writer besides load and new: the undoable ``SetGeoreferenceCommand``
        calls it for execute and for undo. Raises ``GeoreferenceError`` (a
        ``ValueError``) for an invalid value, before anything is mutated.
        """
        if georef is None or isinstance(georef, PlanGeoreference):
            parsed = georef
        elif isinstance(georef, dict):
            parsed = PlanGeoreference.from_dict(georef)
        else:
            raise GeoreferenceError("georeference must be a PlanGeoreference, dict or None")
        if parsed == self._georeference:
            return
        self._georeference = parsed
        self.georeference_changed.emit(parsed)
        self.mark_dirty()

    @property
    def task_completions(self) -> set[str]:
        """Set of completed task IDs for the current project."""
        return set(self._task_completions)

    @staticmethod
    def _task_id_references_item(task_id: object, key: str) -> bool:
        """Whether a deterministic task id names *key* as its bed/area.

        The two formats are owned by ``services.task_generator``:
        ``succession:<sow|clear>:<bed_id>:<entry>`` and
        ``soil_amendment:<bed_id>:<name>`` / ``soil_mismatch:<bed_id>``.
        Explicit segment matching avoids a substring false positive when an
        unrelated id happens to contain the same characters.
        """
        parts = str(task_id).split(":")
        if not parts:
            return False
        index = TASK_BED_ID_SEGMENTS.get(parts[0])
        return index is not None and len(parts) > index and parts[index] == key

    def has_item_references(self, item_id: UUID | str) -> bool:
        """Whether project data outside the scene still points at *item_id*.

        A command that replaces a shape (the split, #664) must not orphan the
        records keyed by its UUID. The checked collections are exactly the ones
        that store a bed/area/plant id: soil tests, pest/disease logs, harvest
        logs, succession plans, crop-rotation records, manual-task bed links and
        task states whose deterministic id carries the item id. Journal notes
        are keyed by their own note id and do not reference garden items.
        """
        key = str(item_id)
        if not key:
            return False
        if (
            key in self._soil_tests
            or key in self._pest_logs
            or key in self._harvest_logs
            or key in self._succession_plans
        ):
            return True
        for record in self._crop_rotation.get("records", []):
            if isinstance(record, dict) and str(record.get("area_id", "")) == key:
                return True
        for task in self._manual_tasks.values():
            if isinstance(task, dict) and str(task.get("bed_id", "")) == key:
                return True
        if any(
            self._task_id_references_item(task_id, key)
            for task_id in self._task_states
        ):
            return True
        return any(
            self._task_id_references_item(task_id, key)
            for task_id in self._task_completions
        )

    def set_task_completion(
        self, task_id: str, done: bool, done_date: date | None = None
    ) -> None:
        """Mark a task done/not-done from the planting-calendar dashboard's
        "Done" toggle.

        Thin compatibility shim — delegates to :meth:`set_task_status`, the
        single source of truth for task status (#228). ``set_task_status`` keeps
        the legacy ``task_completions`` set in sync for ``.ogp`` forward/back
        compatibility, so there is now exactly one write-path. See ADR-029.

        ``done_date`` is the plan's local day the caller acts on (#859); None
        keeps the wall date for a caller that has no plan clock.
        """
        if done:
            day = done_date if done_date is not None else datetime.now().date()
            self.set_task_status(task_id, "done", done_date=day.isoformat())
        else:
            self.set_task_status(task_id, "open")

    @property
    def seed_inventory(self) -> list[dict[str, Any]]:
        """Seed packets stored in the current project (as raw dicts)."""
        return list(self._seed_inventory)

    def set_seed_inventory(self, packets_dicts: list[dict[str, Any]]) -> None:
        """Replace the project seed inventory and mark project dirty."""
        self._seed_inventory = list(packets_dicts)
        self.seed_inventory_changed.emit(self._seed_inventory)
        self.mark_dirty()

    @property
    def propagation_overrides(self) -> dict[str, Any]:
        """Per-species propagation step date overrides for the current project."""
        return dict(self._propagation_overrides)

    def set_propagation_override(
        self,
        species_key: str,
        step_id: str,
        start: str,
        end: str,
    ) -> bool:
        """Store a propagation step date override and mark project dirty.

        Returns whether the override was stored. A pair whose end precedes its
        start — or one whose dates do not parse — is REFUSED and reported, not
        swallowed: the reader already ignores such a pair (#415), so storing it
        would only persist a value nothing can use, and returning ``False``
        gives the caller something to react to instead of a silent no-op that
        looks like a successful edit.

        Args:
            species_key: Scientific or common name of the species.
            step_id: Propagation step identifier (e.g., 'prick_out').
            start: ISO date string for step start.
            end: ISO date string for step end.
        """
        species_key = species_key.strip().lower()  # normalise per ADR-016
        try:
            if date.fromisoformat(end) < date.fromisoformat(start):
                return False
        except ValueError:
            return False
        if species_key not in self._propagation_overrides:
            self._propagation_overrides[species_key] = {}
        self._propagation_overrides[species_key][step_id] = {"start": start, "end": end}
        self.propagation_overrides_changed.emit(self._propagation_overrides)
        self.mark_dirty()
        return True

    def clear_propagation_override(self, species_key: str, step_id: str) -> None:
        """Remove a propagation step override and mark project dirty."""
        species_key = species_key.strip().lower()  # normalise per ADR-016
        sp_overrides = self._propagation_overrides.get(species_key, {})
        sp_overrides.pop(step_id, None)
        if not sp_overrides:
            self._propagation_overrides.pop(species_key, None)
        else:
            self._propagation_overrides[species_key] = sp_overrides
        self.propagation_overrides_changed.emit(self._propagation_overrides)
        self.mark_dirty()

    @property
    def crop_rotation(self) -> dict[str, Any]:
        """Crop rotation history for the current project."""
        return dict(self._crop_rotation)

    def set_crop_rotation(self, rotation_data: dict[str, Any]) -> None:
        """Replace the crop rotation history and mark project dirty."""
        self._crop_rotation = dict(rotation_data)
        self.crop_rotation_changed.emit(self._crop_rotation)
        self.mark_dirty()

    @property
    def season_year(self) -> int | None:
        """Current season year, or None if not set."""
        return self._season_year

    @property
    def linked_seasons(self) -> list[dict[str, Any]]:
        """Linked season files sorted by year."""
        return list(self._linked_seasons)

    def set_season(self, year: int | None, linked_seasons: list[dict[str, Any]] | None = None) -> None:
        """Set the season year and optionally update linked seasons."""
        self._season_year = year
        if linked_seasons is not None:
            self._linked_seasons = list(linked_seasons)
        self.season_changed.emit(year)
        self.mark_dirty()

    @property
    def soil_tests(self) -> dict[str, Any]:
        """Per-target soil test history dicts (target_id -> SoilTestHistory dict)."""
        return dict(self._soil_tests)

    def set_soil_test_history(self, target_id: str, history: Any) -> None:
        """Replace the soil test history for ``target_id`` and mark project dirty.

        Args:
            target_id: Bed UUID string or the literal ``"global"``.
            history: SoilTestHistory instance (uses its ``to_dict``).
        """
        self._soil_tests[target_id] = history.to_dict()
        self.soil_tests_changed.emit(self._soil_tests)
        self.mark_dirty()

    @property
    def shopping_list_prices(self) -> dict[str, float]:
        """User-entered prices for the shopping list, keyed by item ID (US-12.6)."""
        return dict(self._shopping_list_prices)

    def set_shopping_list_prices(self, prices: dict[str, float]) -> None:
        """Replace the shopping-list price overrides and mark project dirty.

        Zero is a valid price and round-trips; only ``None`` values are dropped.
        """
        cleaned = {k: float(v) for k, v in prices.items() if v is not None}
        if cleaned == self._shopping_list_prices:
            return
        self._shopping_list_prices = cleaned
        self.shopping_list_prices_changed.emit(self._shopping_list_prices)
        self.mark_dirty()

    @property
    def excluded_shopping_items(self) -> set[str]:
        """Shopping-list rows the user already owns (US-12.6)."""
        return set(self._excluded_shopping_items)

    def set_excluded_shopping_items(self, ids: Iterable[str]) -> None:
        """Replace the excluded-row set wholesale and mark project dirty."""
        new_value = set(ids)
        if new_value == self._excluded_shopping_items:
            return
        self._excluded_shopping_items = new_value
        self.excluded_shopping_items_changed.emit(set(self._excluded_shopping_items))
        self.mark_dirty()

    def set_shopping_item_excluded(self, item_id: str, excluded: bool) -> None:
        """Toggle a single shopping-list row's owned state and mark project dirty."""
        if excluded:
            if item_id in self._excluded_shopping_items:
                return
            self._excluded_shopping_items.add(item_id)
        else:
            if item_id not in self._excluded_shopping_items:
                return
            self._excluded_shopping_items.discard(item_id)
        self.excluded_shopping_items_changed.emit(set(self._excluded_shopping_items))
        self.mark_dirty()

    def is_shopping_item_excluded(self, item_id: str) -> bool:
        """Whether the given shopping-list row is marked as already-owned."""
        return item_id in self._excluded_shopping_items

    @property

    def enabled_amendments(self) -> list[str] | None:
        """Return the user's amendment allowlist (US-12.11).

        ``None`` means every bundled amendment is enabled — the default for new
        and legacy projects. A non-``None`` list is the explicit allowlist
        managed via the Amendment Plan dialog's checkbox panel.
        """
        if self._enabled_amendments is None:
            return None
        return list(self._enabled_amendments)

    def set_enabled_amendments(self, ids: list[str] | None) -> None:
        """Replace the amendment allowlist and mark project dirty.

        Pass ``None`` to reset to "all enabled". A list — even empty — is
        stored verbatim.
        """
        if ids is None:
            new_value: list[str] | None = None
        else:
            new_value = sorted(set(ids))
        if new_value == self._enabled_amendments:
            return
        self._enabled_amendments = new_value
        self.enabled_amendments_changed.emit(new_value)
        self.mark_dirty()

    @property
    def prefer_organic(self) -> bool:
        """Whether the calculator prefers organic substances on tie (US-12.11)."""
        return self._prefer_organic

    def set_prefer_organic(self, value: bool) -> None:
        """Replace the organic-preference flag and mark project dirty."""
        if bool(value) == self._prefer_organic:
            return
        self._prefer_organic = bool(value)
        self.prefer_organic_changed.emit(self._prefer_organic)
        self.mark_dirty()

    def restore_soil_test_history(self, target_id: str, history_dict: dict[str, Any] | None) -> None:
        """Restore (or delete) the soil test history for ``target_id``.

        Used by undo/redo to revert to a previous snapshot. Marks dirty but
        does not require a SoilTestHistory instance.
        """
        if history_dict is None:
            self._soil_tests.pop(target_id, None)
        else:
            self._soil_tests[target_id] = history_dict
        self.soil_tests_changed.emit(self._soil_tests)
        self.mark_dirty()

    @property
    def pest_logs(self) -> dict[str, Any]:
        """Per-target pest/disease log history dicts (US-12.7)."""
        return dict(self._pest_logs)

    def get_pest_log_history(self, target_id: str) -> Any:
        """Return the ``PestLogHistory`` for ``target_id`` (empty when absent)."""
        from open_garden_planner.models.pest_log import PestLogHistory

        raw = self._pest_logs.get(target_id)
        if raw is None:
            return PestLogHistory(target_id=target_id)
        return PestLogHistory.from_dict(raw)

    def set_pest_log_history(self, target_id: str, history: Any) -> None:
        """Replace the pest log history for ``target_id`` and mark project dirty."""
        self._pest_logs[target_id] = history.to_dict()
        self.pest_logs_changed.emit(self._pest_logs)
        self.mark_dirty()

    def restore_pest_log_history(
        self, target_id: str, history_dict: dict[str, Any] | None
    ) -> None:
        """Restore (or delete) the pest log history for ``target_id``.

        Used by undo/redo to revert to a previous snapshot.
        """
        if history_dict is None:
            self._pest_logs.pop(target_id, None)
        else:
            self._pest_logs[target_id] = history_dict
        self.pest_logs_changed.emit(self._pest_logs)
        self.mark_dirty()

    # ── Harvest / yield log (US-C1, #188) ────────────────────────────────────
    @property
    def harvest_logs(self) -> dict[str, Any]:
        """Per-target harvest log history dicts (US-C1) keyed by item UUID string."""
        return dict(self._harvest_logs)

    def get_harvest_history(self, target_id: str) -> Any:
        """Return the ``HarvestHistory`` for ``target_id`` (empty when absent)."""
        from open_garden_planner.models.harvest_log import HarvestHistory

        raw = self._harvest_logs.get(target_id)
        if raw is None:
            return HarvestHistory(target_id=target_id)
        return HarvestHistory.from_dict(raw)

    def set_harvest_history(self, target_id: str, history: Any) -> None:
        """Replace the harvest history for ``target_id`` and mark project dirty."""
        self._harvest_logs[target_id] = history.to_dict()
        self.harvest_logs_changed.emit(self._harvest_logs)
        self.mark_dirty()

    def restore_harvest_history(
        self, target_id: str, history_dict: dict[str, Any] | None
    ) -> None:
        """Restore (or delete) the harvest history for ``target_id`` (undo/redo)."""
        if history_dict is None:
            self._harvest_logs.pop(target_id, None)
        else:
            self._harvest_logs[target_id] = history_dict
        self.harvest_logs_changed.emit(self._harvest_logs)
        self.mark_dirty()

    @property
    def succession_plans(self) -> dict[str, Any]:
        """Per-bed succession plan dicts (US-12.8) keyed by bed UUID string."""
        return dict(self._succession_plans)

    @property
    def auto_assign_permaculture_layers(self) -> bool:
        return self._auto_assign_permaculture_layers

    @auto_assign_permaculture_layers.setter
    def auto_assign_permaculture_layers(self, enabled: bool) -> None:
        self._auto_assign_permaculture_layers = bool(enabled)
        self.permaculture_assignment_changed.emit(bool(enabled))

    def set_succession_plan(self, bed_id: str, plan_dict: dict[str, Any]) -> None:
        """Replace the succession plan for ``bed_id`` and mark project dirty."""
        self._succession_plans[bed_id] = plan_dict
        self.succession_plans_changed.emit(self._succession_plans)
        self.mark_dirty()

    def restore_succession_plan(
        self, bed_id: str, plan_dict: dict[str, Any] | None
    ) -> None:
        """Restore (or delete) the succession plan for ``bed_id``.

        Used by undo/redo to revert to a previous snapshot.
        """
        if plan_dict is None:
            self._succession_plans.pop(bed_id, None)
        else:
            self._succession_plans[bed_id] = plan_dict
        self.succession_plans_changed.emit(self._succession_plans)
        self.mark_dirty()

    @property
    def garden_journal_notes(self) -> dict[str, Any]:
        """Per-note garden journal entry dicts (US-12.9) keyed by note UUID string."""
        return dict(self._garden_journal_notes)

    def get_journal_note(self, note_id: str) -> Any:
        """Return the ``JournalNote`` for ``note_id`` (``None`` when absent)."""
        from open_garden_planner.models.journal_note import JournalNote

        raw = self._garden_journal_notes.get(note_id)
        if raw is None:
            return None
        return JournalNote.from_dict(raw)

    def set_journal_note(self, note: Any) -> None:
        """Insert or replace a journal note keyed by ``note.id``; mark project dirty."""
        self._garden_journal_notes[note.id] = note.to_dict()
        self.garden_journal_notes_changed.emit(self._garden_journal_notes)
        self.mark_dirty()

    def delete_journal_note(self, note_id: str) -> None:
        """Remove a journal note and mark project dirty (no-op when absent)."""
        if note_id not in self._garden_journal_notes:
            return
        self._garden_journal_notes.pop(note_id, None)
        self.garden_journal_notes_changed.emit(self._garden_journal_notes)
        self.mark_dirty()

    def restore_journal_note(
        self, note_id: str, note_dict: dict[str, Any] | None
    ) -> None:
        """Restore (or delete) a journal note for undo/redo."""
        if note_dict is None:
            self._garden_journal_notes.pop(note_id, None)
        else:
            self._garden_journal_notes[note_id] = note_dict
        self.garden_journal_notes_changed.emit(self._garden_journal_notes)
        self.mark_dirty()

    # ── Task management (US-C2, #188) ────────────────────────────────────────
    @property
    def manual_tasks(self) -> dict[str, Any]:
        """User-created task dicts keyed by ManualTask UUID string."""
        return dict(self._manual_tasks)

    def get_manual_task(self, task_id: str) -> Any:
        """Return the ``ManualTask`` for ``task_id`` (``None`` when absent)."""
        from open_garden_planner.models.task import ManualTask

        raw = self._manual_tasks.get(task_id)
        if raw is None:
            return None
        return ManualTask.from_dict(raw)

    def set_manual_task(self, task: Any) -> None:
        """Insert or replace a manual task keyed by ``task.id``; mark dirty."""
        self._manual_tasks[task.id] = task.to_dict()
        self.manual_tasks_changed.emit(self._manual_tasks)
        self.mark_dirty()

    def delete_manual_task(self, task_id: str) -> None:
        """Remove a manual task (no-op when absent); mark dirty."""
        if task_id not in self._manual_tasks:
            return
        self._manual_tasks.pop(task_id, None)
        self.manual_tasks_changed.emit(self._manual_tasks)
        self.mark_dirty()

    def restore_manual_task(
        self, task_id: str, task_dict: dict[str, Any] | None
    ) -> None:
        """Restore (or delete) a manual task for undo/redo."""
        if task_dict is None:
            self._manual_tasks.pop(task_id, None)
        else:
            self._manual_tasks[task_id] = task_dict
        self.manual_tasks_changed.emit(self._manual_tasks)
        self.mark_dirty()

    @property
    def task_states(self) -> dict[str, Any]:
        """Per-task status dicts keyed by task_id (generated or manual)."""
        return dict(self._task_states)

    def set_task_status(
        self,
        task_id: str,
        status: str,
        *,
        done_date: str | None = None,
        snooze_until: str | None = None,
    ) -> None:
        """Set a task's status, persisting it. Sparse: a plain "open" with no
        snooze clears the stored state (keeps the file small)."""
        if status == "open" and not snooze_until:
            self._task_states.pop(task_id, None)
        else:
            entry: dict[str, Any] = {"status": status}
            if done_date:
                entry["done_date"] = done_date
            if snooze_until:
                entry["snooze_until"] = snooze_until
            self._task_states[task_id] = entry
        # Keep the legacy task_completions set in sync as a write-only .ogp
        # forward/back-compat mirror (#228: the calendar now reads effective_status,
        # so nothing in-app reads task_completions anymore).
        if status == "done":
            self._task_completions.add(task_id)
        else:
            self._task_completions.discard(task_id)
        self.task_states_changed.emit(self._task_states)
        self.task_completions_changed.emit(self._task_completions)
        self.mark_dirty()

    def clear_task_status(self, task_id: str) -> None:
        """Reset a task to open (remove any stored state)."""
        self.set_task_status(task_id, "open")

    # ── The plan's showcase weather (#944) ───────────────────────────────────
    @property
    def plan_weather(self) -> str:
        """The weather this plan opens in: one of ``WEATHERS``, clear by default."""
        return self._plan_weather

    def set_plan_weather(self, weather: str) -> None:
        """Store a showcase weather in the plan; a change dirties the project.

        This is the plan's property, not a 3D view preference: a bundled example can ship
        snow or rain and a reader opening it sees the same sky. ``today`` (a forecast
        choice) is not a plan weather and is refused here.
        """
        if weather not in WEATHERS:
            raise ValueError(f"a plan's weather is one of {WEATHERS}, got {weather!r}")
        if weather == self._plan_weather:
            return
        self._plan_weather = weather
        self.mark_dirty()

    # ── Camera tours (#737, ADR-072 addendum) ────────────────────────────────
    @property
    def camera_tours(self) -> tuple[plan_tours.SavedTour, ...]:
        """The plan's saved camera tours, in the order they were saved. Immutable."""
        return self._camera_tours

    @property
    def last_load_skipped_tours_count(self) -> int:
        """Count of camera-tour entries the last project load could not read."""
        return self._last_load_skipped_tours_count

    def set_camera_tours(self, tours: Iterable[plan_tours.SavedTour]) -> None:
        """Replace the plan's camera tours and mark the project dirty.

        The ONE writer besides load and new: the three tour commands of
        ``core/commands.py`` call it for execute and for undo, with the whole list,
        so undo restores exactly what was there. ``ValueError`` for a name used twice
        or more than ``MAX_TOURS`` tours (``checked_tours``)."""
        self._camera_tours = plan_tours.checked_tours(tours)
        self.camera_tours_changed.emit(self._camera_tours)
        self.mark_dirty()

    def _sync_journal_note_positions(
        self, scene: QGraphicsScene, notes: dict[str, Any] | None = None
    ) -> None:
        """Copy each ``JournalPinItem.scenePos()`` into its note dict (US-12.9).

        The pin's position is updated by the standard Qt drag pathway, but the
        ``JournalNote`` model also carries SCENE coordinates (used at load time
        to recreate pins, and exposed to headless consumers). ``pos()`` would be
        the parent group's local frame for a grouped pin (pins became groupable
        in #674), so the note must read the scene position. Without this
        save-time reconciliation, a dragged pin's note would stay stuck at its
        original placement coordinates after save/reload.
        """
        from open_garden_planner.ui.canvas.items.journal_pin_item import (
            JournalPinItem,
        )

        target_notes = self._garden_journal_notes if notes is None else notes
        for item in scene.items():
            if not isinstance(item, JournalPinItem):
                continue
            raw = target_notes.get(item.note_id)
            if raw is None:
                continue
            scene_pos = item.scenePos()
            raw["scene_x"] = scene_pos.x()
            raw["scene_y"] = scene_pos.y()

    def set_location(self, location: dict[str, Any] | None) -> None:
        """Set the garden location and mark project as dirty.

        Args:
            location: Dict with latitude, longitude, elevation_m, frost_dates and
                      an optional ``timezone`` (IANA name, #945) keys, or None to
                      clear the location. An absent or unknown ``timezone`` means
                      the computer's zone; it is an additive key, not a
                      FILE_VERSION change.
        """
        self._location = location
        self.location_changed.emit(location)
        self.mark_dirty()

    def mark_dirty(self) -> None:
        """Mark the project as having unsaved changes."""
        self._dirty_serial += 1
        if not self._dirty:
            self._dirty = True
            self.dirty_changed.emit(True)

    @property
    def dirty_serial(self) -> int:
        """Count of dirty/clean/restore requests, even when the flag stays put."""
        return self._dirty_serial

    def mark_clean(self) -> None:
        """Mark the project as saved (no unsaved changes)."""
        self._dirty_serial += 1
        if self._dirty:
            self._dirty = False
            self.dirty_changed.emit(False)

    def restore_dirty(self, dirty: bool) -> None:
        """Put the unsaved-changes flag back after a cancelled gesture (#909).

        Only for a gesture that was fully withdrawn: the caller (a tool through
        ``CanvasView.discard_cancellable_placement``) has proved that no other
        command, project-state request or scene revision changed since the snapshot,
        so the flag ``mark_dirty`` set for
        the placement click can be cleared again. Emits only when the state
        actually changes, exactly like :meth:`mark_dirty` / :meth:`mark_clean`.
        """
        self._dirty_serial += 1
        if self._dirty == dirty:
            return
        self._dirty = dirty
        self.dirty_changed.emit(dirty)

    def new_project(self) -> None:
        """Start a new untitled project."""
        self._current_file = None
        self._template_title = None
        self._dirty = False
        self._location = None
        self._north_angle_deg = DEFAULT_NORTH_ANGLE_DEG
        self._georeference = None
        self._task_completions = set()
        self._seed_inventory = []
        self._propagation_overrides = {}
        self._crop_rotation = {}
        self._season_year = None
        self._linked_seasons = []
        self._soil_tests = {}
        self._pest_logs = {}
        self._shopping_list_prices = {}
        self._excluded_shopping_items = set()

        self._enabled_amendments = None
        self._prefer_organic = True
        self._succession_plans = {}
        self.auto_assign_permaculture_layers = False
        self._garden_journal_notes = {}
        self._manual_tasks = {}
        self._task_states = {}
        self._harvest_logs = {}
        self._camera_tours = ()
        self._last_load_skipped_tours_count = 0
        self._plan_weather = "clear"
        self.project_changed.emit(None)
        self.dirty_changed.emit(False)
        self.location_changed.emit(None)
        self.north_angle_changed.emit(DEFAULT_NORTH_ANGLE_DEG)
        self.georeference_changed.emit(None)
        self.task_completions_changed.emit(set())
        self.seed_inventory_changed.emit([])
        self.propagation_overrides_changed.emit({})
        self.crop_rotation_changed.emit({})
        self.season_changed.emit(None)
        self.soil_tests_changed.emit({})
        self.pest_logs_changed.emit({})
        self.shopping_list_prices_changed.emit({})
        self.excluded_shopping_items_changed.emit(set())

        self.enabled_amendments_changed.emit(None)
        self.prefer_organic_changed.emit(True)
        self.succession_plans_changed.emit({})
        self.garden_journal_notes_changed.emit({})
        self.manual_tasks_changed.emit({})
        self.task_states_changed.emit({})
        self.harvest_logs_changed.emit({})
        self.camera_tours_changed.emit(())

    def save(self, scene: QGraphicsScene, file_path: Path) -> None:
        """Save the project to a file.

        Args:
            scene: The scene containing objects to save
            file_path: Path to save to
        """
        self.before_save.emit()
        data = self._build_project_data(
            scene, sync_journal=True, repair_ownership=True
        )
        file_path = file_path.with_suffix(".ogp")

        write_plan(file_path, data.to_dict())
        self._garden_journal_notes = data.garden_journal_notes

        self._current_file = file_path
        self.mark_clean()
        self.project_changed.emit(str(file_path))

        # Track in recent files
        get_settings().add_recent_file(str(file_path))

    def _build_project_data(
        self,
        scene: QGraphicsScene,
        *,
        sync_journal: bool = True,
        repair_ownership: bool = False,
    ) -> ProjectData:
        """Build an in-memory ``ProjectData`` snapshot of the scene + metadata.

        Shared by :meth:`save` (which writes it to disk) and
        :meth:`snapshot_dict` (read-only in-memory export for the Agent API).

        Args:
            scene: The scene containing objects to serialise.
            sync_journal: When ``True``, reconcile dragged journal-pin positions
                into the note dicts (needed before persisting). Read-only callers
                pass ``False`` so the snapshot never mutates project state.
            repair_ownership: When ``True`` (persistence paths), repair any
                Python-owned document items via ``sip.transferto`` in release
                builds; read-only snapshots pass ``False`` so they never mutate
                SIP ownership (#1100 review).
        """
        data = self._serialize_scene(scene, repair_ownership=repair_ownership)
        data.location = self._location
        data.north_angle_deg = self._north_angle_deg
        data.georeference = (
            self._georeference.to_dict() if self._georeference is not None else None
        )
        data.task_completions = sorted(self._task_completions)
        data.seed_inventory = list(self._seed_inventory)
        data.propagation_overrides = dict(self._propagation_overrides)
        data.crop_rotation = dict(self._crop_rotation)
        data.season_year = self._season_year
        data.linked_seasons = list(self._linked_seasons)
        data.soil_tests = dict(self._soil_tests)
        data.pest_disease_logs = dict(self._pest_logs)
        data.shopping_list_prices = dict(self._shopping_list_prices)
        data.excluded_shopping_items = sorted(self._excluded_shopping_items)

        data.enabled_amendments = (
            list(self._enabled_amendments)
            if self._enabled_amendments is not None
            else None
        )
        data.prefer_organic = self._prefer_organic
        data.succession_plans = dict(self._succession_plans)
        data.auto_assign_permaculture_layers = self.auto_assign_permaculture_layers
        data.garden_journal_notes = deepcopy(self._garden_journal_notes)
        if sync_journal:
            # US-12.9: the pin's pos() on the canvas is the source of truth for
            # journal-note coordinates; sync each note dict's scene_x/y from the
            # matching pin before serialising so dragged pins round-trip cleanly.
            self._sync_journal_note_positions(scene, data.garden_journal_notes)
        data.manual_tasks = dict(self._manual_tasks)
        data.task_states = dict(self._task_states)
        data.harvest_logs = dict(self._harvest_logs)
        data.camera_tours = plan_tours.dump_tours(self._camera_tours)
        data.weather = self._plan_weather
        return data

    def recovery_dict(self, scene: QGraphicsScene) -> dict[str, Any]:
        """Flush pending edits and snapshot the entire plan without changing save identity.

        Recovery uses Save's canonical builder, including dragged journal-pin positions.
        It must not mark the document clean, replace its filename, or add a recent file.
        """
        self.before_save.emit()
        return self._build_project_data(
            scene, sync_journal=True, repair_ownership=True
        ).to_dict()

    def snapshot_dict(self, scene: QGraphicsScene, *,
                      as_of_date: date | None = None) -> dict[str, Any]:
        """Return a read-only ``.ogp``-shaped dict of the current plan.

        Lets the Agent API expose the live plan without writing a file. Unlike
        :meth:`save`, it does NOT reconcile journal-pin positions, so reading
        the plan never mutates scene or project state. An extra ``agent_meta``
        key carries runtime info the on-disk format doesn't store.

        ``as_of_date`` overrides the scene's plan date for this read only (a camera
        tour moving the clock frame by frame reports the owner's held day instead,
        issue #730); everything a caller sees - ``as_of_date`` and each object's
        ``present`` - is derived from that one date."""
        out = self._build_project_data(scene, sync_journal=False).to_dict()
        # The active layer is session state (never persisted to .ogp), but the
        # agent's curated Layer model reports it (US-D2.4) — agent_meta is the
        # designated home for runtime info the on-disk format doesn't store.
        active_layer = getattr(scene, "active_layer", None)
        plan_date = as_of_date if as_of_date is not None else getattr(scene, "plan_date", None)
        out["agent_meta"] = {
            "file_name": self._current_file.name if self._current_file else None,
            "is_dirty": self._dirty,
            "active_layer_id": (
                str(active_layer.id) if active_layer is not None else None
            ),
            "as_of_date": plan_date.isoformat() if plan_date is not None else None,
        }
        from open_garden_planner.core.plan_timeline import plant_present

        def annotate(objects: list[dict[str, Any]]) -> None:
            for obj in objects:
                obj["as_of_date"] = out["agent_meta"]["as_of_date"]
                obj["present"] = not self._is_plant_object(obj) or plant_present(
                    obj.get("metadata"), plan_date)
                annotate(obj.get("children") or [])
                if obj.get("type") == "group" and obj.get("children"):
                    obj["present"] = any(child["present"] for child in obj["children"])

        annotate(out.get("objects") or [])
        return out

    @staticmethod
    def diagnostics_snapshot(scene: QGraphicsScene) -> list[dict[str, Any]]:
        """Harvest each garden item's already-computed warning flags (read-only).

        The Agent API's ``get_diagnostics`` reports the same warnings the canvas
        paints as badges rather than recomputing anything (see ADR-031/US-12.10d).
        Walks the scene reading the runtime flags off every garden item and
        returns one plain dict per item that currently has at least one active
        warning; the Qt-free
        :func:`open_garden_planner.agent_api.diagnostics.diagnostics_from_records`
        turns those into the agent schema. Never mutates the scene.
        """
        from open_garden_planner.core.canvas_bounds import rect_intersects_canvas
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.group_item import GroupItem

        canvas_rect = getattr(scene, "canvas_rect", None)
        records: list[dict[str, Any]] = []
        for item in scene.items():
            if not isinstance(item, GardenItemMixin):
                continue
            if not getattr(scene, "is_present", lambda _item: True)(item):
                continue
            # Mirror _serialize_item: group children are not top-level objects, so
            # skip them — a diagnostic id must be resolvable via get_object/list_objects.
            if isinstance(item.parentItem(), GroupItem):
                continue
            antagonist = bool(getattr(item, "antagonist_warning", False))
            spacing = getattr(item, "spacing_overlap", None)
            capacity = bool(getattr(item, "capacity_overrun", False))
            soil = getattr(item, "soil_mismatch_level", None)
            rotation = getattr(item, "rotation_status", None)
            outside = False
            if canvas_rect is not None:
                rect = item.sceneBoundingRect()
                outside = not rect_intersects_canvas(
                    (rect.left(), rect.top(), rect.right(), rect.bottom()),
                    canvas_rect.width(),
                    canvas_rect.height(),
                )
            # Only "overlap"/"suboptimal"/"violation" and the soil levels are
            # warnings; "ideal"/"good" are positive indicators, not problems.
            has_warning = (
                antagonist
                or spacing == "overlap"
                or capacity
                or soil in ("warning", "critical")
                or rotation in ("suboptimal", "violation")
                or outside
            )
            if not has_warning:
                continue
            records.append(
                {
                    "item_id": str(getattr(item, "item_id", "")),
                    "name": getattr(item, "name", None),
                    "object_type": (
                        item.object_type.name
                        if getattr(item, "object_type", None)
                        else None
                    ),
                    "antagonist_warning": antagonist,
                    "spacing_overlap": spacing,
                    "capacity_overrun": capacity,
                    "soil_mismatch_level": soil,
                    "rotation_status": rotation,
                    "outside_canvas": outside,
                }
            )
        if getattr(scene, "_guild_diagnostics", None):
            records.append({"diagnostics": deepcopy(getattr(scene, "_guild_diagnostics", []))})
        if getattr(scene, "_sun_diagnostics", None):
            records.append({"diagnostics": deepcopy(getattr(scene, "_sun_diagnostics", []))})
        return records

    def is_forbidden_template_target(self, file_path: Path) -> bool:
        """Whether a template may not be written to ``file_path`` (``.ogp`` applied):
        the open plan's own file, or a file among the bundled examples."""
        destination = file_path.with_suffix(".ogp")
        bundled = Path(__file__).resolve().parent.parent / "resources" / "examples"
        same_project = self._current_file and (
            destination.resolve() == self._current_file.resolve()
            or (destination.exists() and self._current_file.exists()
                and destination.samefile(self._current_file))
        )
        return bool(same_project or destination.resolve().is_relative_to(bundled))

    def save_template(self, scene: QGraphicsScene, file_path: Path) -> None:
        """Export a portable snapshot without changing the current file or history."""
        from PyQt6.QtCore import QCoreApplication

        from open_garden_planner.core.templates import template_plan

        destination = file_path.with_suffix(".ogp")
        if self.is_forbidden_template_target(file_path):
            raise ValueError(QCoreApplication.translate(
                "ProjectManager", "Choose a template filename outside the current project and bundled examples."
            ))
        self.before_save.emit()
        data = self._build_project_data(
            scene, sync_journal=False, repair_ownership=True
        )
        write_plan(destination, template_plan(data.to_dict()))

    def load(
        self, scene: QGraphicsScene, file_path: Path, *, as_template: bool = False
    ) -> None:
        """Load a project from a file.

        Args:
            scene: The scene to load objects into
            file_path: Path to load from

        Raises:
            ValueError: If the file was created by a newer version of
                Open Garden Planner. Old binaries opening newer files
                silently drop unknown item types and keys on save,
                which corrupts the user's data — better to fail loudly.
        """
        self._last_load_skipped_items_count = 0
        self._last_load_skipped_tours_count = 0
        scene_mutated = False
        try:
            raw_data = read_plan(file_path)

            # Forward-compat guard: older binaries reading a newer file would
            # silently drop unknown content on save (issue surfaced in the
            # P1 review pass). Accept ``X.Y`` up to ``MAX_SUPPORTED_FILE_VERSION``;
            # reject anything higher. Unknown version strings are treated as "old"
            # to keep legacy files loadable.
            file_version = str(raw_data.get("version", "1.0"))
            if _is_newer_file_version(file_version, MAX_SUPPORTED_FILE_VERSION):
                raise ValueError(
                    f"Project file was created by a newer version of Open "
                    f"Garden Planner (file format {file_version}, this build "
                    f"supports up to {MAX_SUPPORTED_FILE_VERSION}). Please update the app "
                    f"before opening this project."
                )

            if as_template:
                from open_garden_planner.core.templates import example_copy_plan

                raw_data = example_copy_plan(raw_data, file_path)
            data = ProjectData.from_dict(raw_data)
            prep = self._prepare_scene_data(data)

            scene_mutated = True
            self._apply_to_scene(scene, data, prep)

            self._restore_project_metadata(data)

            # Sync custom plants from project to app library
            self._sync_custom_plants(scene)

            self._current_file = None if as_template else file_path
            self._template_title = None
            if as_template:
                from open_garden_planner.core.templates import template_title

                self._template_title = template_title(file_path, active_language())
                self.mark_dirty()
            else:
                self.mark_clean()
            self.project_changed.emit(None if as_template else str(file_path))

            if not as_template:
                get_settings().add_recent_file(str(file_path))
        except Exception:
            if scene_mutated:
                self._current_file = None
                self._template_title = None
                self.mark_dirty()
                self.project_changed.emit(None)
            raise

    def _restore_project_metadata(self, data: ProjectData) -> None:
        """Restore non-scene project metadata and emit change signals."""
        self._location = data.location
        self.location_changed.emit(self._location)
        self._plan_weather = _plan_weather(data.weather)
        self._north_angle_deg = normalize_north_angle(data.north_angle_deg)
        self.north_angle_changed.emit(self._north_angle_deg)
        self._georeference = georeference_from_plan(data.georeference)
        self.georeference_changed.emit(self._georeference)
        self._task_completions = set(data.task_completions)
        self.task_completions_changed.emit(self._task_completions)
        self._seed_inventory = list(data.seed_inventory)
        self.seed_inventory_changed.emit(self._seed_inventory)
        self._propagation_overrides = dict(data.propagation_overrides)
        self.propagation_overrides_changed.emit(self._propagation_overrides)
        self._crop_rotation = dict(data.crop_rotation)
        self.crop_rotation_changed.emit(self._crop_rotation)
        self._season_year = data.season_year
        self._linked_seasons = list(data.linked_seasons)
        self.season_changed.emit(self._season_year)
        self._soil_tests = dict(data.soil_tests)
        self.soil_tests_changed.emit(self._soil_tests)
        self._pest_logs = dict(data.pest_disease_logs)
        self.pest_logs_changed.emit(self._pest_logs)
        self._harvest_logs = dict(data.harvest_logs)
        self.harvest_logs_changed.emit(self._harvest_logs)
        self._shopping_list_prices = dict(data.shopping_list_prices)
        self.shopping_list_prices_changed.emit(self._shopping_list_prices)
        self._excluded_shopping_items = set(data.excluded_shopping_items)
        self.excluded_shopping_items_changed.emit(set(self._excluded_shopping_items))

        self._enabled_amendments = (
            list(data.enabled_amendments)
            if data.enabled_amendments is not None
            else None
        )
        self.enabled_amendments_changed.emit(self._enabled_amendments)
        self._prefer_organic = bool(data.prefer_organic)
        self.prefer_organic_changed.emit(self._prefer_organic)
        self._succession_plans = dict(data.succession_plans)
        self.auto_assign_permaculture_layers = data.auto_assign_permaculture_layers
        self.succession_plans_changed.emit(self._succession_plans)
        self._garden_journal_notes = dict(data.garden_journal_notes)
        self.garden_journal_notes_changed.emit(self._garden_journal_notes)
        self._manual_tasks = dict(data.manual_tasks)
        self._task_states = dict(data.task_states)
        for tid in data.task_completions:
            self._task_states.setdefault(tid, {"status": "done"})
        self.manual_tasks_changed.emit(self._manual_tasks)
        self.task_states_changed.emit(self._task_states)
        # #737: the tours of THIS plan, whatever the last one had. Untrusted input:
        # what is not a tour is skipped and counted, never raised (``load_tours``).
        self._camera_tours, self._last_load_skipped_tours_count = plan_tours.load_tours(
            data.camera_tours)
        self.camera_tours_changed.emit(self._camera_tours)

    def create_new_season(
        self,
        scene: QGraphicsScene,
        new_year: int,
        new_file_path: Path,
        keep_plants: bool = False,
    ) -> None:
        """Create a new season file from the current project.

        Structural objects (beds, fences, paths, etc.) always carry over.
        Plant objects (trees, shrubs, perennials) carry over only when keep_plants=True.
        The current season is recorded in linked_seasons of the new file.

        Args:
            scene: Current canvas scene
            new_year: The year for the new season
            new_file_path: Where to write the new .ogp file
            keep_plants: Whether to copy plant objects to the new season
        """
        # Serialize the current scene
        current_data = self._serialize_scene(scene, repair_ownership=True)
        current_data.auto_assign_permaculture_layers = self.auto_assign_permaculture_layers
        current_data.location = self._location
        current_data.weather = self._plan_weather
        current_data.north_angle_deg = self._north_angle_deg
        current_data.georeference = (
            self._georeference.to_dict() if self._georeference is not None else None
        )
        current_data.task_completions = []
        current_data.seed_inventory = list(self._seed_inventory)
        current_data.propagation_overrides = dict(self._propagation_overrides)
        current_data.crop_rotation = dict(self._crop_rotation)
        current_data.soil_tests = dict(self._soil_tests)
        # US-12.7: only carry unresolved pest/disease records to the new season
        # (resolved entries stay in the previous season as historical record).
        from open_garden_planner.models.pest_log import PestLogHistory

        carried_pests: dict[str, Any] = {}
        for tid, raw in self._pest_logs.items():
            history = PestLogHistory.from_dict(raw)
            keep = [r for r in history.records if not r.resolved]
            if keep:
                carried_pests[tid] = PestLogHistory(
                    target_id=tid, records=keep
                ).to_dict()
        current_data.pest_disease_logs = carried_pests
        # US-C1: harvest records are year-stamped yield history; carry them all
        # forward so the garden-wide dashboard keeps year-over-year totals even
        # across season rotations (species identity is cached on each history,
        # so totals survive even when the plant objects are not kept). The new
        # season starts with a blank journal (cleared below), so sever each
        # carried record's journal_note_id to avoid a dangling reference.
        from open_garden_planner.models.harvest_log import (
            HarvestHistory,
        )

        carried_harvest: dict[str, Any] = {}
        for tid, raw in self._harvest_logs.items():
            history = HarvestHistory.from_dict(raw)
            for rec in history.records:
                rec.journal_note_id = None
            carried_harvest[tid] = history.to_dict()
        current_data.harvest_logs = carried_harvest
        # #737: a tour is a camera path through the structures, and those carry over.
        current_data.camera_tours = plan_tours.dump_tours(self._camera_tours)

        # Filter objects based on keep_plants flag
        if not keep_plants:
            current_data.objects = [
                obj for obj in current_data.objects
                if not self._is_removable_plant_object(obj)
            ]

        # US-12.9: garden-journal notes are date-pinned historical records; the
        # previous season file keeps them, the new season starts with a blank
        # journal. Drop both the canvas pins and the body dicts.
        current_data.objects = [
            obj for obj in current_data.objects if obj.get("type") != "journal_pin"
        ]
        current_data.garden_journal_notes = {}

        # US-C2: carry forward only still-relevant manual tasks (due today or in
        # the future, or undated); past-due manual tasks stay in the old season.
        # Local "today" to match the manual-task dates entered in the dialog.
        today_iso = datetime.now().date().isoformat()
        current_data.manual_tasks = {
            tid: raw
            for tid, raw in self._manual_tasks.items()
            if not raw.get("date") or raw.get("date", "") >= today_iso
        }
        # Carry only still-future snooze states (effective_status treats a snooze
        # as active only while snooze_until > today); done/dismissed/archived are
        # season-specific and dropped (generated-task ids also embed the year, so
        # they naturally won't match next season's ids).
        carried_states: dict[str, Any] = {}
        for tid, st in self._task_states.items():
            snooze = st.get("snooze_until")
            if snooze and snooze > today_iso:
                carried_states[tid] = {"status": "open", "snooze_until": snooze}
        current_data.task_states = carried_states

        # Build linked_seasons: include all previous links + current season
        linked = list(self._linked_seasons)
        if self._current_file is not None and self._season_year is not None:
            # Add current season to the list (use relative path if same dir)
            try:
                rel = self._current_file.relative_to(new_file_path.parent)
                linked_file = str(rel)
            except ValueError:
                linked_file = str(self._current_file)
            # Avoid duplicates
            if not any(s.get("year") == self._season_year for s in linked):
                linked.append({"year": self._season_year, "file": linked_file})
        linked.sort(key=lambda s: s.get("year", 0))

        current_data.season_year = new_year
        current_data.linked_seasons = linked
        new_file_path = new_file_path.with_suffix(".ogp")

        write_plan(new_file_path, current_data.to_dict())

        # Bidirectional link: update the SOURCE season file so it also lists the new season.
        if self._current_file is not None and self._current_file.exists():
            try:
                source_raw = read_plan(self._current_file)
                source_linked: list[dict[str, Any]] = source_raw.get("linked_seasons", [])
                # Build relative path from source file's directory to the new file
                try:
                    rel_new = new_file_path.relative_to(self._current_file.parent)
                    new_file_str = str(rel_new)
                except ValueError:
                    new_file_str = str(new_file_path)
                if not any(s.get("year") == new_year for s in source_linked):
                    source_linked.append({"year": new_year, "file": new_file_str})
                    source_linked.sort(key=lambda s: s.get("year", 0))
                    source_raw["linked_seasons"] = source_linked
                    write_plan(self._current_file, source_raw)
                    # Also update in-memory linked_seasons
                    self._linked_seasons = source_linked
            except Exception:
                pass  # Don't let source-update failure break new-season creation

    @staticmethod
    def _is_plant_object(obj: dict[str, Any]) -> bool:
        """Return True if the serialized object represents a plant item."""
        from open_garden_planner.core.plant_renderer import is_plant_type

        obj_type_name = obj.get("object_type")
        if obj_type_name is None:
            return False
        try:
            from open_garden_planner.core.object_types import ObjectType
            obj_type = ObjectType[obj_type_name]
        except KeyError:
            return False
        return is_plant_type(obj_type)

    # Plant categories that represent permanent multi-year plants (trees and woody shrubs).
    # Anything NOT in this set (vegetables, herbs, flowers, grasses, etc.) is removable.
    _PERMANENT_PLANT_CATEGORIES = frozenset({
        "ROUND_DECIDUOUS", "COLUMNAR_TREE", "WEEPING_TREE", "CONIFER", "FRUIT_TREE", "PALM",
        "SPREADING_SHRUB", "COMPACT_SHRUB",
    })

    @staticmethod
    def _is_removable_plant_object(obj: dict[str, Any]) -> bool:
        """Return True if the object should be removed when clearing for a new season.

        Only trees (all tree categories) and woody shrubs (SPREADING_SHRUB, COMPACT_SHRUB)
        are permanent and kept. Vegetables, herbs, flowers, and other annuals are removed.
        The plant_category saved on the object takes precedence; if absent, the default
        category for the object_type is used.
        """
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.plant_renderer import get_default_category, is_plant_type

        obj_type_name = obj.get("object_type")
        if obj_type_name is None:
            return False
        try:
            obj_type = ObjectType[obj_type_name]
        except KeyError:
            return False
        if not is_plant_type(obj_type):
            return False

        # Resolve the effective plant category
        cat_name = obj.get("plant_category")
        if cat_name is None:
            default_cat = get_default_category(obj_type)
            cat_name = default_cat.name if default_cat else None

        return cat_name not in ProjectManager._PERMANENT_PLANT_CATEGORIES

    def load_season_objects(self, file_path: Path) -> list[dict[str, Any]]:
        """Load and return the serialized objects from a season file.

        Used for compare-view overlay (does not change the current project).

        Args:
            file_path: Path to the season .ogp file to read

        Returns:
            List of serialized object dicts from the season file
        """
        raw_data = read_plan(file_path)
        return raw_data.get("objects", [])

    def _sync_custom_plants(self, scene: QGraphicsScene) -> None:
        """Sync custom plants from loaded project to app library.

        Imports any custom plants from the project that don't already exist
        in the global custom plant library.

        Args:
            scene: The scene with loaded items
        """
        try:
            from open_garden_planner.services.plant_library import get_plant_library

            library = get_plant_library()
            plants_to_import: dict[str, dict] = {}

            # Scan all items for custom plant metadata
            for item in scene.items():
                if not hasattr(item, "metadata") or not item.metadata:
                    continue

                plant_species = item.metadata.get("plant_species")
                if not plant_species or not isinstance(plant_species, dict):
                    continue

                # Check if it's a custom plant
                if plant_species.get("data_source") != "custom":
                    continue

                plant_id = plant_species.get("source_id")
                if not plant_id:
                    continue

                # Check if it already exists in library
                if library.get_plant(plant_id) is None:
                    plants_to_import[plant_id] = plant_species

            # Import plants that don't exist
            if plants_to_import:
                imported = library.import_from_dict(plants_to_import)
                if imported > 0:
                    import logging
                    logging.getLogger(__name__).info(
                        f"Imported {imported} custom plant(s) from project file"
                    )
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"Failed to sync custom plants: {e}")

    def _serialize_scene(
        self, scene: QGraphicsScene, *, repair_ownership: bool = False
    ) -> ProjectData:
        """Convert scene objects to ProjectData."""
        audit_scene_ownership(scene, repair=repair_ownership)
        objects = []
        layers = []
        constraints: list[dict[str, Any]] = []

        # Serialize layers if the scene has them
        if hasattr(scene, "layers"):
            layers = [layer.to_dict() for layer in scene.layers]

        # scene.items() is top-first (Qt's default stacking order). Writing
        # bottom-to-top here (issue #338) is what makes the file's object
        # order match what the user actually sees, so re-reading it back in
        # file order (see _deserialize_to_scene) reproduces the same stack
        # instead of inverting it -- see ADR-043 and §11.4.
        for item in reversed(list(scene.items())):
            self._validate_item_geometry(item)
            obj_data = self._serialize_item(item)
            if obj_data:
                objects.append(obj_data)

        # Serialize constraints if the scene has a constraint graph
        if hasattr(scene, "constraint_graph") and scene.constraint_graph is not None:
            constraints = scene.constraint_graph.to_list()

        # Serialize guide lines if the scene has them
        guides: list[dict[str, Any]] = []
        if hasattr(scene, "guide_lines"):
            guides = [
                {"is_horizontal": g.is_horizontal, "position": g.position}
                for g in scene.guide_lines
            ]

        return ProjectData(
            canvas_width=scene.width_cm if hasattr(scene, "width_cm") else 5000.0,
            canvas_height=scene.height_cm if hasattr(scene, "height_cm") else 3000.0,
            surroundings=getattr(scene, "surroundings", Surroundings()),
            layers=layers,
            objects=objects,
            constraints=constraints,
            guides=guides,
        )

    @staticmethod
    def _serialize_item_links(item: QGraphicsItem, data: dict[str, Any]) -> dict[str, Any]:
        """Add the relationship fields a top-level or grouped item carries."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if isinstance(item, GardenItemMixin):
            if item.parent_bed_id is not None:
                data["parent_bed_id"] = str(item.parent_bed_id)
            if item.child_item_ids:
                data["child_item_ids"] = [str(cid) for cid in item.child_item_ids]
            # Sparse stacking rank (issue #338); Arc/Bezier items add their
            # own "stack_order" key in their own to_dict().
            if item.stack_order is not None:
                data["stack_order"] = item.stack_order
        return data

    @staticmethod
    def _serialize_item(item: QGraphicsItem) -> dict[str, Any] | None:
        """Serialize a single graphics item."""
        # Skip items that are Qt children of a GroupItem — they are serialized
        # recursively inside the group's own dict.
        from open_garden_planner.ui.canvas.items.group_item import GroupItem
        if isinstance(item.parentItem(), GroupItem):
            return None

        data = ProjectManager._serialize_item_core(item)
        if data is None:
            return None

        return ProjectManager._serialize_item_links(item, data)

    @staticmethod
    def _stored_shape_offset(item: QGraphicsItem, local_centre: QPointF) -> QPointF:
        """Where the item's local origin sits in its parent's frame (#661).

        A shape is saved by writing its geometry in the *parent* frame, because
        the loader recreates the item in that frame. ``item.pos()`` is not that
        frame once the item is a rotated child of a ``GroupItem``:
        ``QGraphicsItemGroup.addToGroup()`` normalises the child's rotation to
        rotate about the item origin and folds the old pivot into ``pos()`` (a
        30-degree rectangle's ``pos`` becomes the scene position of its local
        ``(0, 0)``), so ``pos() + local`` double-counts the compensation and the
        shape jumps on reload.

        ``mapToParent(local_centre)`` is the shape's own centre in the parent
        frame.  It is the right anchor because the loader re-derives the rotation
        pivot from the loaded geometry's centre: shifting every local point by
        ``mapToParent(centre) - centre`` makes the re-created shape's centre
        coincide with the old one, whatever Qt folded into ``pos()`` when the
        child was grouped.
        """
        return item.mapToParent(local_centre) - local_centre

    @staticmethod
    def _stored_fill_color(item: Any) -> QColor:
        """The fill colour to persist for ``item`` (issues #438/#469).

        Prefer the item's stored ``fill_color`` attribute. A **texture** brush's
        ``color()`` is black — not a tint — so writing it would repaint the fill
        black on the next load; for a textured fill with no stored colour, fall
        back to the object type's style colour, which is what the item paints.
        """
        if getattr(item, "fill_color", None):
            return QColor(item.fill_color)
        brush = item.brush()
        if not brush.textureImage().isNull() and getattr(item, "object_type", None) is not None:
            from open_garden_planner.core.object_types import get_style

            return QColor(get_style(item.object_type).fill_color)
        return QColor(brush.color())

    @staticmethod
    def _stored_fill_transform(item: Any) -> dict[str, float] | None:
        """The additive ``fill_transform`` block for ``item`` (issue #665).

        ``None`` for the identity, so an untouched plan's file is byte-for-byte
        what it was before the feature existed; a non-finite value is dropped
        rather than written into JSON as ``NaN``.
        """
        transform = getattr(item, "fill_transform", None)
        if transform is None:
            return None
        return transform.to_dict()

    @staticmethod
    def _serialized_metadata(item: Any) -> dict[str, Any] | None:
        """The item's metadata for saving, or ``None`` when there is none to save.

        A raised bed whose soil fill pattern is named like an architectural frame
        material (CORTEN, STONE, ...) writes the ``raised_bed_frame_material`` key
        as ``None`` when the item has no frame material set (#1322): loading must
        not mistake that deliberate soil pattern for a legacy plan's #957 frame
        pattern and migrate it. The default wooden frame with an ordinary soil
        pattern writes no marker, so old plans stay byte-for-byte unchanged.
        """
        metadata = getattr(item, "metadata", None)
        if not isinstance(metadata, dict):
            return None
        if (
            getattr(getattr(item, "object_type", None), "name", None) == "RAISED_BED"
            and raised_bed_frame.FRAME_MATERIAL_KEY not in metadata
        ):
            pattern = getattr(item, "fill_pattern", None)
            if raised_bed_frame.is_frame_material(getattr(pattern, "name", None)):
                metadata = dict(metadata)
                metadata[raised_bed_frame.FRAME_MATERIAL_KEY] = None
        return metadata or None

    @staticmethod
    def _serialize_item_core(item: QGraphicsItem) -> dict[str, Any] | None:
        """Core serialization logic for a single graphics item."""
        for field_name, value in (("x", item.pos().x()), ("y", item.pos().y()),
                                  ("rotation", item.rotation()), ("scale", item.scale())):
            finite_number(value, field_name)
        if hasattr(item, "rotation_angle"):
            # NaN would otherwise be omitted by abs(angle) > 0.01 below.
            finite_number(item.rotation_angle, "rotation_angle")
        # Import here to avoid circular dependency
        from open_garden_planner.ui.canvas.items import (
            ArcItem,
            BackgroundImageItem,
            BezierItem,
            CircleItem,
            ConstructionCircleItem,
            ConstructionLineItem,
            EllipseItem,
            PolygonItem,
            PolylineItem,
            RectangleItem,
            TextItem,
        )

        if isinstance(
            item,
            (
                ConstructionLineItem,
                ConstructionCircleItem,
                BackgroundImageItem,
                ArcItem,
                BezierItem,
            ),
        ):
            return item.to_dict()
        elif isinstance(item, RectangleItem):
            rect = item.rect()
            offset = ProjectManager._stored_shape_offset(item, rect.center())
            data = {
                "type": "rectangle",
                "item_id": str(item.item_id),
                "x": offset.x() + rect.x(),
                "y": offset.y() + rect.y(),
                "width": rect.width(),
                "height": rect.height(),
            }
            if hasattr(item, "object_type") and item.object_type:
                data["object_type"] = item.object_type.name
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            metadata = ProjectManager._serialized_metadata(item)
            if metadata:
                data["metadata"] = metadata
            if hasattr(item, "layer_id") and item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "label_visible") and not item.label_visible:
                data["label_visible"] = False
            # Save custom fill and stroke colors (with alpha)
            # A texture brush's color() is black, not a tint (issue #438)
            data["fill_color"] = ProjectManager._stored_fill_color(item).name(QColor.NameFormat.HexArgb)
            stroke_color = item.pen().color()
            data["stroke_color"] = stroke_color.name(QColor.NameFormat.HexArgb)
            data["stroke_width"] = item.pen().widthF()
            # Save fill pattern
            if hasattr(item, "fill_pattern") and item.fill_pattern:
                data["fill_pattern"] = item.fill_pattern.name
            fill_transform = ProjectManager._stored_fill_transform(item)
            if fill_transform:
                data["fill_transform"] = fill_transform
            # Save stroke style
            if hasattr(item, "stroke_style") and item.stroke_style:
                data["stroke_style"] = item.stroke_style.name
            # Save rotation angle
            if hasattr(item, "rotation_angle") and abs(item.rotation_angle) > 1e-9:
                data["rotation_angle"] = item.rotation_angle
            if hasattr(item, "area_label_visible") and item.area_label_visible:
                data["area_label_visible"] = True
            return data
        elif isinstance(item, EllipseItem):
            rect = item.rect()
            centre = item.mapToParent(rect.center())
            data = {
                "type": "ellipse",
                "item_id": str(item.item_id),
                "center_x": centre.x(),
                "center_y": centre.y(),
                "semi_x": rect.width() / 2,
                "semi_y": rect.height() / 2,
            }
            if hasattr(item, "object_type") and item.object_type:
                data["object_type"] = item.object_type.name
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            if hasattr(item, "metadata") and item.metadata:
                data["metadata"] = item.metadata
            if hasattr(item, "layer_id") and item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "label_visible") and not item.label_visible:
                data["label_visible"] = False
            data["fill_color"] = ProjectManager._stored_fill_color(item).name(QColor.NameFormat.HexArgb)
            data["stroke_color"] = item.pen().color().name(QColor.NameFormat.HexArgb)
            data["stroke_width"] = item.pen().widthF()
            if hasattr(item, "fill_pattern") and item.fill_pattern:
                data["fill_pattern"] = item.fill_pattern.name
            fill_transform = ProjectManager._stored_fill_transform(item)
            if fill_transform:
                data["fill_transform"] = fill_transform
            if hasattr(item, "stroke_style") and item.stroke_style:
                data["stroke_style"] = item.stroke_style.name
            if hasattr(item, "rotation_angle") and abs(item.rotation_angle) > 1e-9:
                data["rotation_angle"] = item.rotation_angle
            if hasattr(item, "area_label_visible") and item.area_label_visible:
                data["area_label_visible"] = True
            return data
        elif isinstance(item, CircleItem):
            centre = item.mapToParent(item.center)
            data = {
                "type": "circle",
                "item_id": str(item.item_id),
                "center_x": centre.x(),
                "center_y": centre.y(),
                "radius": item.radius,
            }
            if hasattr(item, "object_type") and item.object_type:
                data["object_type"] = item.object_type.name
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            if hasattr(item, "metadata") and item.metadata:
                data["metadata"] = item.metadata
            if hasattr(item, "layer_id") and item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "label_visible") and not item.label_visible:
                data["label_visible"] = False
            # Save custom fill and stroke colors (with alpha)
            # A texture brush's color() is black, not a tint (issue #438)
            data["fill_color"] = ProjectManager._stored_fill_color(item).name(QColor.NameFormat.HexArgb)
            stroke_color = item.pen().color()
            data["stroke_color"] = stroke_color.name(QColor.NameFormat.HexArgb)
            data["stroke_width"] = item.pen().widthF()
            # Save fill pattern
            if hasattr(item, "fill_pattern") and item.fill_pattern:
                data["fill_pattern"] = item.fill_pattern.name
            fill_transform = ProjectManager._stored_fill_transform(item)
            if fill_transform:
                data["fill_transform"] = fill_transform
            # Save stroke style
            if hasattr(item, "stroke_style") and item.stroke_style:
                data["stroke_style"] = item.stroke_style.name
            # Save rotation angle
            if hasattr(item, "rotation_angle") and abs(item.rotation_angle) > 1e-9:
                data["rotation_angle"] = item.rotation_angle
            # Save plant category and species (for plant types)
            if hasattr(item, "plant_category") and item.plant_category is not None:
                data["plant_category"] = item.plant_category.name
            if hasattr(item, "plant_species") and item.plant_species:
                data["plant_species"] = item.plant_species
            # Save spacing radius override (US-11.2)
            if hasattr(item, "_spacing_radius_cm") and item._spacing_radius_cm is not None:
                data["spacing_radius_cm"] = item._spacing_radius_cm
            # Save frost protection override (US-12.2)
            if hasattr(item, "_frost_protection_needed") and item._frost_protection_needed is not None:
                data["frost_protection_needed"] = item._frost_protection_needed
            if hasattr(item, "area_label_visible") and item.area_label_visible:
                data["area_label_visible"] = True
            return data
        elif isinstance(item, PolylineItem):
            offset = ProjectManager._stored_shape_offset(item, item.boundingRect().center())
            data = {
                "type": "polyline",
                "item_id": str(item.item_id),
                "points": [
                    {"x": offset.x() + p.x(), "y": offset.y() + p.y()}
                    for p in item.points
                ],
            }
            if hasattr(item, "object_type") and item.object_type:
                data["object_type"] = item.object_type.name
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            if hasattr(item, "metadata") and item.metadata:
                data["metadata"] = item.metadata
            if hasattr(item, "layer_id") and item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "label_visible") and not item.label_visible:
                data["label_visible"] = False
            # Save custom stroke color (polylines don't have fill, with alpha)
            stroke_color = item.pen().color()
            data["stroke_color"] = stroke_color.name(QColor.NameFormat.HexArgb)
            data["stroke_width"] = item.pen().widthF()
            # … and its dash style when it has one (a dashed line came back solid).
            # Read off the pen, like the colour and the width; a solid line writes
            # nothing, as before.
            dash = stroke_style_of(item.pen())
            if dash is not None and dash is not StrokeStyle.SOLID:
                data["stroke_style"] = dash.name
            # A textured path/fence fill can carry the additive pattern
            # transform too (#665); without this a copy's transform would be
            # lost on save while the loader already reads it.
            fill_transform = ProjectManager._stored_fill_transform(item)
            if fill_transform:
                data["fill_transform"] = fill_transform
            # Save path/fence style preset
            if hasattr(item, "path_fence_style") and item.path_fence_style and item.path_fence_style.name != "NONE":
                data["path_fence_style"] = item.path_fence_style.name
            # Save rotation angle
            if hasattr(item, "rotation_angle") and abs(item.rotation_angle) > 1e-9:
                data["rotation_angle"] = item.rotation_angle
            return data
        elif isinstance(item, PolygonItem):
            polygon = item.polygon()
            offset = ProjectManager._stored_shape_offset(item, item.boundingRect().center())
            points = []
            for i in range(polygon.count()):
                pt = polygon.at(i)
                points.append({
                    "x": offset.x() + pt.x(),
                    "y": offset.y() + pt.y(),
                })
            data = {
                "type": "polygon",
                "item_id": str(item.item_id),
                "points": points,
            }
            if hasattr(item, "object_type") and item.object_type:
                data["object_type"] = item.object_type.name
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            if hasattr(item, "metadata") and item.metadata:
                data["metadata"] = item.metadata
            if hasattr(item, "layer_id") and item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "label_visible") and not item.label_visible:
                data["label_visible"] = False
            # Save custom fill and stroke colors (with alpha)
            # A texture brush's color() is black, not a tint (issue #438)
            data["fill_color"] = ProjectManager._stored_fill_color(item).name(QColor.NameFormat.HexArgb)
            stroke_color = item.pen().color()
            data["stroke_color"] = stroke_color.name(QColor.NameFormat.HexArgb)
            data["stroke_width"] = item.pen().widthF()
            # Save fill pattern
            if hasattr(item, "fill_pattern") and item.fill_pattern:
                data["fill_pattern"] = item.fill_pattern.name
            fill_transform = ProjectManager._stored_fill_transform(item)
            if fill_transform:
                data["fill_transform"] = fill_transform
            # Save stroke style
            if hasattr(item, "stroke_style") and item.stroke_style:
                data["stroke_style"] = item.stroke_style.name
            # Save rotation angle
            if hasattr(item, "rotation_angle") and abs(item.rotation_angle) > 1e-9:
                data["rotation_angle"] = item.rotation_angle
            if hasattr(item, "area_label_visible") and item.area_label_visible:
                data["area_label_visible"] = True
            return data

        from open_garden_planner.ui.canvas.items.callout_item import CalloutItem
        if isinstance(item, CalloutItem):
            return item.to_dict()

        from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
        if isinstance(item, JournalPinItem):
            return item.to_dict()

        from open_garden_planner.ui.canvas.items.group_item import GroupItem
        if isinstance(item, GroupItem):
            children: list[dict[str, Any]] = []
            for child in item.childItems():
                child_data = ProjectManager._serialize_item_core(child)
                if child_data:
                    # A bed and its plant can BOTH be group members; the
                    # relationship fields must ride on the grouped records too,
                    # or reopening the plan loses the link (#1022 review).
                    ProjectManager._serialize_item_links(child, child_data)
                    children.append(child_data)
            group_data: dict[str, Any] = {
                "type": "group",
                "item_id": str(item.item_id),
                "children": children,
                "x": item.pos().x(),
                "y": item.pos().y(),
            }
            if item.layer_id:
                group_data["layer_id"] = str(item.layer_id)
            if item.name:
                group_data["name"] = item.name
            # The group's own angle and pivot (#1022). The pivot is saved even at
            # zero: a member edit can move the frame centre, and a reload must
            # keep turning about the pivot the last gesture used.
            from open_garden_planner.core.angles import is_zero_angle

            if not is_zero_angle(item.rotation()):
                group_data["rotation"] = item.rotation()
            if getattr(item, "_pivot_initialized", False) or not item.transformOriginPoint().isNull():
                origin = item.transformOriginPoint()
                group_data["transform_origin"] = {"x": origin.x(), "y": origin.y()}
            # Qt compensates a nested group's translation with a base transform
            # (typically translate(-pos)) so the visible pose is unchanged.
            # Without it, reloading applies pos a second time (#1022 review).
            base = item.transform()
            if not base.isIdentity():
                group_data["transform"] = {
                    "m11": base.m11(),
                    "m12": base.m12(),
                    "m21": base.m21(),
                    "m22": base.m22(),
                    "dx": base.dx(),
                    "dy": base.dy(),
                }
            return group_data
        elif isinstance(item, TextItem):
            base = item.transform()
            data = {
                "type": "text",
                "item_id": str(item.item_id),
                "x": item.pos().x() + base.dx(),
                "y": item.pos().y() + base.dy(),
                "content": item.content,
                "font_family": item.font_family,
                "font_size": item.font_size,
                "bold": item.bold,
                "italic": item.italic,
                "text_color": item.text_color.name(QColor.NameFormat.HexArgb),
            }
            if item.layer_id:
                data["layer_id"] = str(item.layer_id)
            if hasattr(item, "name") and item.name:
                data["name"] = item.name
            if hasattr(item, "metadata") and item.metadata:
                data["metadata"] = item.metadata
            from open_garden_planner.core.angles import is_zero_angle

            rect = item.boundingRect()
            rotated = hasattr(item, "rotation_angle") and not is_zero_angle(
                item.rotation_angle
            )
            if rotated or item.parentItem() is not None:
                data["bounds"] = {
                    "x": rect.x(),
                    "y": rect.y(),
                    "width": rect.width(),
                    "height": rect.height(),
                }
                origin = item.transformOriginPoint()
                data["transform_origin"] = {"x": origin.x(), "y": origin.y()}
            if rotated:
                data["rotation_angle"] = item.rotation_angle
            return data

        return None

    @staticmethod
    def _is_project_document_item(item: QGraphicsItem) -> bool:
        """Whether *item* belongs to the previous project's document scene.

        Project loading must remove every document item that can be serialized,
        including the non-``GardenItemMixin`` curve classes.  The old explicit
        tuple omitted ``CalloutItem``, ``ArcItem`` and ``BezierItem``; loading
        into the same scene therefore left stale live objects beside the newly
        deserialized ones.  Runtime overlays are deliberately not included:
        compare/dimension overlays have their own lifecycle owners.
        """
        from open_garden_planner.ui.canvas.items import (
            ArcItem,
            BackgroundImageItem,
            BezierItem,
            ConstructionCircleItem,
            ConstructionLineItem,
            GardenItemMixin,
        )

        return isinstance(
            item,
            (
                GardenItemMixin,
                ArcItem,
                BezierItem,
                BackgroundImageItem,
                ConstructionLineItem,
                ConstructionCircleItem,
            ),
        )

    def _prepare_scene_data(
        self, data: ProjectData
    ) -> tuple[list[QGraphicsItem], list[Layer] | None, Any, list[Any] | None]:
        """Phase 1: In-memory dry-run deserialization and validation.

        Deserializes all items, deduplicates UUIDs recursively across items and
        their children, relinks parent/child relationships and constraint anchors,
        and parses layers, constraints, and guides into memory without touching
        the QGraphicsScene.
        """
        validate_plan_data(data.to_dict())
        import logging
        logger = logging.getLogger(__name__)

        deserialized_items: list[QGraphicsItem] = []
        skipped_count = 0
        seen_uuids: set[UUID] = set()
        reminted_map: dict[UUID, UUID] = {}

        for obj in data.objects:
            try:
                item = self._deserialize_item(obj)
            except PlanValidationError:
                raise
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                logger.warning(
                    "Failed to deserialize object of type %s: %s",
                    obj.get("type"),
                    e,
                )
                item = None

            if item is None:
                skipped_count += 1
                continue

            deserialized_items.append(item)

        # A plan saved by a build whose Duplicate copied ``image_id`` holds two images
        # with one id; ``resolve_image`` takes the first, so a move addressed to the
        # second would move the first. The later image gets a fresh id (#1188).
        from uuid import uuid4

        seen_image_ids: set[UUID] = set()

        def _repair_image_ids(items: list[QGraphicsItem]) -> None:
            for item in items:
                image_id = getattr(item, "image_id", None)
                if isinstance(image_id, UUID) and hasattr(item, "_image_id"):
                    if image_id in seen_image_ids:
                        item._image_id = uuid4()
                    seen_image_ids.add(image_id)
                if hasattr(item, "childItems"):
                    _repair_image_ids(item.childItems())

        _repair_image_ids(deserialized_items)

        # Let Qt compute rotation, image calibration and aggregate group bounds.
        # Check the detached graph before any active-document mutation, rather
        # than maintaining a second implementation of Qt transform arithmetic.
        for item in deserialized_items:
            self._validate_item_geometry(item)

        # Recursive duplicate UUID deduplication across items and children (FIND-03)
        self._deduplicate_item_uuids(deserialized_items, seen_uuids, reminted_map, logger)

        # Synchronize bidirectional parent-bed and child-item references (FIND-03)
        self._relink_parent_child_relationships(deserialized_items)

        # Sanitise legacy/stale roof ridge links (issue #712)
        self._sanitise_roof_ridge_links(deserialized_items)
        # Legacy sheds predate editable ridges: materialise their linked ridge in
        # the dry-run list, so saving persists it and 3D keeps its auto geometry (#1318).
        from open_garden_planner.ui.canvas.roof_ridge_link import materialize_linked_ridges

        deserialized_items.extend(materialize_linked_ridges(deserialized_items))

        # Parse and validate layers
        parsed_layers: list[Layer] | None = None
        if data.layers:
            parsed_layers = [Layer.from_dict(layer_data) for layer_data in data.layers]
        else:
            parsed_layers = create_default_layers()

        # Parse constraints
        parsed_constraints = None
        if data.constraints:
            from open_garden_planner.core.constraints import ConstraintGraph
            parsed_constraints = ConstraintGraph.from_list(data.constraints)

        # Parse guides
        parsed_guides = None
        if data.guides:
            from open_garden_planner.ui.canvas.canvas_scene import GuideLine
            parsed_guides = [
                GuideLine(is_horizontal=g["is_horizontal"], position=g["position"])
                for g in data.guides
            ]

        self._last_load_skipped_items_count = skipped_count
        return deserialized_items, parsed_layers, parsed_constraints, parsed_guides

    @staticmethod
    def _validate_item_geometry(item: QGraphicsItem) -> None:
        """Reject derived non-finite geometry in a detached or live item graph."""
        for bounds in (item.boundingRect(), item.sceneBoundingRect()):
            for value in (bounds.x(), bounds.y(), bounds.width(), bounds.height(),
                          bounds.right(), bounds.bottom()):
                finite_number(value, "object.bounds")
        for transform in (item.transform(), item.sceneTransform()):
            for value in (transform.m11(), transform.m12(), transform.m13(),
                          transform.m21(), transform.m22(), transform.m23(),
                          transform.m31(), transform.m32(), transform.m33()):
                finite_number(value, "object.transform")
        for child in item.childItems():
            ProjectManager._validate_item_geometry(child)

    @staticmethod
    def _deduplicate_item_uuids(
        items: list[QGraphicsItem],
        seen_uuids: set[UUID],
        reminted_map: dict[UUID, UUID],
        logger: logging.Logger,
    ) -> None:
        """Recursively deduplicate UUIDs across items and childItems."""
        import uuid
        for item in items:
            if hasattr(item, "item_id") and isinstance(item.item_id, UUID):
                if item.item_id in seen_uuids:
                    new_id = uuid.uuid4()
                    logger.warning(
                        "Duplicate item UUID %s detected in file; re-minted as %s",
                        item.item_id,
                        new_id,
                    )
                    reminted_map[item.item_id] = new_id
                    if hasattr(item, "_item_id"):
                        item._item_id = new_id
                seen_uuids.add(item.item_id)
            if hasattr(item, "childItems"):
                ProjectManager._deduplicate_item_uuids(
                    item.childItems(), seen_uuids, reminted_map, logger
                )

    @staticmethod
    def _sanitise_roof_ridge_links(items: list[QGraphicsItem]) -> None:
        """Sanitise legacy/stale roof ridge links (issue #712).

        Plans written before type-change lifecycles can leave ``ridge_item_id``
        on items that are no longer ridge-bearing, or point to missing or dead
        items. Drop ``ridge_item_id`` when the item is not ridge-bearing (a HOUSE,
        GARAGE_SHED, TOOL_SHED or GREENHOUSE; #768, #1318), or the named item is
        missing, not a ROOF_RIDGE, or owned by someone else. Also clear stale
        ``owner_polygon_id`` on ROOF_RIDGE items whose owner is dead or not
        ridge-bearing.
        """
        from open_garden_planner.core.object_types import ObjectType, is_ridge_bearing_type
        from open_garden_planner.ui.canvas.items.group_item import selection_tree

        flat = selection_tree(items)
        items_by_id: dict[UUID, QGraphicsItem] = {
            it.item_id: it
            for it in flat
            if hasattr(it, "item_id") and isinstance(it.item_id, UUID)
        }

        for it in flat:
            metadata = getattr(it, "metadata", None)
            if not isinstance(metadata, dict):
                continue

            obj_type = getattr(it, "object_type", None)

            # Check ridge_item_id on items
            ridge_id_raw = metadata.get("ridge_item_id")
            if ridge_id_raw is not None:
                drop = False
                if not is_ridge_bearing_type(obj_type):
                    drop = True
                else:
                    try:
                        target_uuid = UUID(str(ridge_id_raw))
                    except (TypeError, ValueError):
                        drop = True
                    else:
                        target = items_by_id.get(target_uuid)
                        if target is None or getattr(target, "object_type", None) is not ObjectType.ROOF_RIDGE:
                            drop = True
                        else:
                            target_meta = getattr(target, "metadata", None)
                            owner_raw = target_meta.get("owner_polygon_id") if isinstance(target_meta, dict) else None
                            if owner_raw and str(owner_raw) != str(getattr(it, "item_id", "")):
                                drop = True

                if drop:
                    metadata.pop("ridge_item_id", None)

            # Check owner_polygon_id on ROOF_RIDGE items
            if obj_type is ObjectType.ROOF_RIDGE:
                owner_raw = metadata.get("owner_polygon_id")
                if owner_raw is not None:
                    drop_owner = False
                    try:
                        owner_uuid = UUID(str(owner_raw))
                    except (TypeError, ValueError):
                        drop_owner = True
                    else:
                        owner = items_by_id.get(owner_uuid)
                        if owner is None or not is_ridge_bearing_type(getattr(owner, "object_type", None)):
                            drop_owner = True
                    if drop_owner:
                        metadata.pop("owner_polygon_id", None)

    @staticmethod
    def _relink_parent_child_relationships(
        items: list[QGraphicsItem],
    ) -> None:
        """Ensure bidirectional parent-bed and child-item references are consistent."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        # Flatten all items including children of groups
        flat: list[QGraphicsItem] = []

        def _flatten(it_list: list[QGraphicsItem]) -> None:
            for it in it_list:
                flat.append(it)
                if hasattr(it, "childItems"):
                    _flatten(it.childItems())

        _flatten(items)

        items_by_id = {
            it.item_id: it
            for it in flat
            if hasattr(it, "item_id") and isinstance(it.item_id, UUID)
        }

        for it in flat:
            if not isinstance(it, GardenItemMixin):
                continue
            # If item has child_item_ids, ensure each child points back to this bed
            if it.child_item_ids:
                for cid in it.child_item_ids:
                    child = items_by_id.get(cid)
                    if child is not None and isinstance(child, GardenItemMixin):
                        child._parent_bed_id = it.item_id

            # If item has parent_bed_id, ensure parent includes this item in child_item_ids
            if it.parent_bed_id is not None:
                parent = items_by_id.get(it.parent_bed_id)
                if parent is not None and isinstance(parent, GardenItemMixin):
                    if isinstance(parent.child_item_ids, set):
                        parent._child_item_ids.add(it.item_id)
                    elif it.item_id not in parent.child_item_ids:
                        parent._child_item_ids.append(it.item_id)

    @contextlib.contextmanager
    def _linear_scene_index(self, scene: QGraphicsScene) -> Any:
        """Use Qt's linear index while the old document is being cleared.

        Replacing a document is the one phase where an item can leave the
        scene while the BSP tree still names it.  Switching to the linear index
        makes Qt rebuild the index from the live item inventory (the outgoing
        index's item list is migrated, not its spatial search tree), so a stale
        BSP search entry cannot be reached afterwards.  A dangling pointer that
        is already in that inventory is not recoverable here; the orphan sweep
        below removes the known decoration class.  The caller restores the
        previous index once the old document is gone (#1031).
        """
        with rebuilt_scene_index(scene):
            yield

    @staticmethod
    def _remove_orphaned_editing_decorations(scene: QGraphicsScene) -> None:
        """Drop top-level editing decorations left by the previous document.

        A resize handle owns a top-level ``DimensionDisplay``.  When its item
        leaves the scene the display can outlive it (the handle is a child and
        disappears, the display is not), so the old document's decoration would
        otherwise enter the new document's item index.  The old document is gone
        at this point, so any such item still at the top level is an orphan.
        """
        from open_garden_planner.ui.canvas.items.resize_handle import (
            DRAG_HANDLE_TYPES,
            AngleDisplay,
            DimensionDisplay,
        )

        for item in list(scene.items()):
            if item.parentItem() is not None:
                continue
            if isinstance(item, (DimensionDisplay, AngleDisplay, *DRAG_HANDLE_TYPES)):
                scene.removeItem(item)

    def _apply_to_scene(
        self,
        scene: QGraphicsScene,
        data: ProjectData,
        prep: tuple[list[QGraphicsItem], list[Layer] | None, Any, list[Any] | None],
    ) -> None:
        """Phase 2: Apply in-memory validated items and layers to the scene.

        Only the OLD document is cleared under the linear index: that is the
        phase where a BSP entry can outlive its item.  The new document is
        added under the scene's own index, so stacking order (and the z
        renumbering that reads it) keeps the scene's normal ordering rules
        (#1031 review).
        """
        with self._linear_scene_index(scene):
            self._clear_previous_document(scene)
        self._apply_to_scene_unindexed(scene, data, prep)

    def _clear_previous_document(self, scene: QGraphicsScene) -> None:
        """Clear the old document while the scene uses the linear index.

        The caller runs this under :meth:`_linear_scene_index`, so the BSP
        search tree is not consulted while its items leave.  The orphan sweep
        is the second half of the same guarantee: a top-level editing
        decoration whose owner is gone must not enter the next document index.
        """
        if hasattr(scene, "reset_document_diagnostics"):
            scene.reset_document_diagnostics()

        # Clear dimension lines before removing garden items so the manager can
        # cleanly remove its graphics items while C++ objects are still alive
        if hasattr(scene, "_dimension_line_manager"):
            scene._dimension_line_manager.clear()

        # Clear the previous plan's compare overlay (US-10.7) so its ghosted
        # plants cannot survive into the newly loaded plan (#337) — the
        # selective document-item removal below never touches overlay
        # items, so without this they would stay painted on the canvas.
        if hasattr(scene, "clear_compare_overlay"):
            scene.clear_compare_overlay()

        # Clear every previous document item, not just the original rectangle/
        # circle/etc. tuple.  This is deliberately not CanvasScene.clear():
        # runtime overlays are owned by their controllers and the load path
        # clears only the compare/dimension state that belongs to the old file.
        for item in list(scene.items()):
            if item.scene() is not scene:
                continue
            if self._is_project_document_item(item):
                scene.removeItem(item)

        self._remove_orphaned_editing_decorations(scene)

    def _apply_to_scene_unindexed(
        self,
        scene: QGraphicsScene,
        data: ProjectData,
        prep: tuple[list[QGraphicsItem], list[Layer] | None, Any, list[Any] | None],
    ) -> None:
        """Phase 2 body; the old document is already cleared."""
        deserialized_items, parsed_layers, parsed_constraints, parsed_guides = prep

        # Resize canvas if needed
        if hasattr(scene, "resize_canvas"):
            scene.resize_canvas(data.canvas_width, data.canvas_height)
        if hasattr(scene, "set_surroundings"):
            scene.set_surroundings(data.surroundings)

        # Load layers
        if hasattr(scene, "set_layers"):
            scene.set_layers(parsed_layers)

        # Create items inside suspend_z_refresh() (issue #338) so the whole
        # loop does one z derivation on exit instead of one per add, and
        # renumbers every layer's ranks from its normalized order.
        has_suspend_ctx = hasattr(scene, "suspend_z_refresh")
        suspend_ctx = (
            scene.suspend_z_refresh(renumber=True)
            if has_suspend_ctx
            else contextlib.nullcontext()
        )
        with suspend_ctx:
            for item in deserialized_items:
                scene.addItem(item)

        # Apply layer visibility/opacity/lock/z-order to all items now that they exist
        if hasattr(scene, "refresh_timeline"):
            scene.refresh_timeline()
        elif hasattr(scene, "_update_items_visibility"):
            scene._update_items_visibility()
        if not has_suspend_ctx and hasattr(scene, "_update_items_z_order"):
            scene._update_items_z_order()

        # Load constraints if present
        if parsed_constraints is not None and hasattr(scene, "constraint_graph"):
            # #655 + round-2 review: a FIXED lock's stored target is a
            # ``pos()`` from the SAVING frame, and the shape serializers fold
            # that translation into the geometry.  Re-target every FIXED
            # constraint to the loaded item's own position BEFORE the graph
            # becomes live, so neither a legacy record nor a moved lock makes
            # the first drag jump (and the next save keeps the truth).
            loaded_positions: dict[UUID, tuple[float, float]] = {}

            def _collect_positions(item_list: list[QGraphicsItem]) -> None:
                for loaded in item_list:
                    item_id = getattr(loaded, "item_id", None)
                    if isinstance(item_id, UUID):
                        position = loaded.pos()
                        loaded_positions[item_id] = (
                            position.x(),
                            position.y(),
                        )
                    if loaded.childItems():
                        _collect_positions(list(loaded.childItems()))

            _collect_positions(deserialized_items)
            parsed_constraints.retarget_fixed_constraints(loaded_positions)
            scene.constraint_graph = parsed_constraints
            # The FIXED-lock padlock badge is derived from the graph: re-derive
            # it for every loaded item so a saved lock is visible without
            # selecting each item first (#552).
            for loaded_item in deserialized_items:
                refresh_badge = getattr(loaded_item, "refresh_lock_badge", None)
                if refresh_badge is not None:
                    refresh_badge()

        # Load guide lines if present
        if hasattr(scene, "set_guide_lines"):
            scene.set_guide_lines(parsed_guides if parsed_guides is not None else [])

    def _deserialize_to_scene(
        self, scene: QGraphicsScene, data: ProjectData
    ) -> None:
        """Load objects from ProjectData into scene (two-phase atomic load)."""
        prep = self._prepare_scene_data(data)
        self._apply_to_scene(scene, data, prep)

    @staticmethod
    def _restore_item_links(item: QGraphicsItem, obj: dict[str, Any]) -> None:
        """Restore the relationship fields a top-level or grouped item carries."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if not isinstance(item, GardenItemMixin):
            return
        if "parent_bed_id" in obj:
            with contextlib.suppress(ValueError, TypeError):
                item._parent_bed_id = UUID(obj["parent_bed_id"])
        if "child_item_ids" in obj:
            item._child_item_ids = []
            for cid_str in obj["child_item_ids"]:
                with contextlib.suppress(ValueError, TypeError):
                    item._child_item_ids.append(UUID(cid_str))
        # Sparse stacking rank (issue #338). Missing key (older file) or
        # a malformed value both leave it unset -- an unranked item
        # simply sorts to the top of its layer's band.
        if "stack_order" in obj:
            with contextlib.suppress(ValueError, TypeError):
                item.stack_order = int(obj["stack_order"])

    @staticmethod
    def _deserialize_item(obj: dict[str, Any]) -> QGraphicsItem | None:
        """Deserialize a single object to a graphics item."""
        item = ProjectManager._deserialize_item_core(obj)
        if item is None:
            return None

        ProjectManager._restore_item_links(item, obj)
        return item

    @staticmethod
    def _deserialize_item_core(obj: dict[str, Any]) -> QGraphicsItem | None:
        """Core deserialization logic for a single object."""
        # Import here to avoid circular dependency
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.ui.canvas.items import (
            ArcItem,
            BackgroundImageItem,
            BezierItem,
            CircleItem,
            EllipseItem,
            PolygonItem,
            PolylineItem,
            RectangleItem,
            ReferencePointItem,
        )
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        obj_type = obj.get("type")

        if obj_type == "construction_line":
            return ConstructionLineItem.from_dict(obj)
        elif obj_type == "construction_circle":
            return ConstructionCircleItem.from_dict(obj)
        elif obj_type == "arc":
            return ArcItem.from_dict(obj)
        elif obj_type == "bezier":
            return BezierItem.from_dict(obj)
        elif obj_type == "group":
            from uuid import UUID as _UUID

            from open_garden_planner.ui.canvas.items.group_item import GroupItem
            layer_id = None
            with contextlib.suppress(ValueError, TypeError, KeyError):
                layer_id = _UUID(obj["layer_id"])

            # A group may carry a "smart_symbol" key from a plan written before
            # Smart Symbols were removed (#1009). The key is ignored: the group
            # and its serialized children ARE the geometry (ADR-032's escape
            # route), so an old plan opens as a plain group with unchanged
            # members.
            group = GroupItem(layer_id=layer_id, name=obj.get("name", ""))
            with contextlib.suppress(ValueError, TypeError, KeyError):
                group._item_id = _UUID(obj["item_id"])
            for child_data in obj.get("children", []):
                child = ProjectManager._deserialize_item_core(child_data)
                if child is not None:
                    ProjectManager._restore_item_links(child, child_data)
                    group.addToGroup(child)
            if isinstance(obj.get("smart_symbol"), dict):
                # The old generator marked layout-only members and plain panel
                # fences with smart-symbol-specific metadata. Translate it to
                # the generic keys the current shadow and 3D paths read, so an
                # old plan does not turn its guides into fences (#1022 review).
                for child in group.childItems():
                    metadata = getattr(child, "metadata", None)
                    if not isinstance(metadata, dict):
                        continue
                    if metadata.pop("smart_symbol_guide", False):
                        metadata["layout_guide"] = True
                    if metadata.pop("smart_symbol_plain_panel", False):
                        metadata["fence_panel_style"] = "PLAIN"
                    metadata.pop("smart_symbol_member_key", None)
            if "x" in obj and "y" in obj:
                group.setPos(float(obj["x"]), float(obj["y"]))
            angle_value = obj.get("rotation")
            origin = obj.get("transform_origin")
            if isinstance(origin, dict):
                with contextlib.suppress(ValueError, TypeError):
                    origin_x = finite_number(
                        origin.get("x", 0.0), "group.transform_origin.x"
                    )
                    origin_y = finite_number(
                        origin.get("y", 0.0), "group.transform_origin.y"
                    )
                    group.setTransformOriginPoint(QPointF(origin_x, origin_y))
                    group._pivot_initialized = True
                    if angle_value is not None:
                        angle = float(angle_value)
                        group.setRotation(angle)
                        group.rotation_angle = angle
            elif angle_value is not None:
                with contextlib.suppress(ValueError, TypeError):
                    angle = float(angle_value)
                    if isinstance(obj.get("smart_symbol"), dict):
                        # A pre-#1009 symbol rotated about its local origin
                        # (its class had no centre pivot). Reproduce that exact
                        # geometry; the saved origin then keeps it stable.
                        group.setTransformOriginPoint(QPointF(0.0, 0.0))
                        group._pivot_initialized = True
                        group.setRotation(angle)
                        group.rotation_angle = angle
                    else:
                        group._apply_rotation(angle)
            base_value = obj.get("transform")
            if isinstance(base_value, dict):
                m11 = finite_number(
                    base_value.get("m11", 1.0), "group.transform.m11"
                )
                m12 = finite_number(
                    base_value.get("m12", 0.0), "group.transform.m12"
                )
                m21 = finite_number(
                    base_value.get("m21", 0.0), "group.transform.m21"
                )
                m22 = finite_number(
                    base_value.get("m22", 1.0), "group.transform.m22"
                )
                if (
                    not math.isclose(m11, 1.0, abs_tol=1e-9)
                    or not math.isclose(m12, 0.0, abs_tol=1e-9)
                    or not math.isclose(m21, 0.0, abs_tol=1e-9)
                    or not math.isclose(m22, 1.0, abs_tol=1e-9)
                ):
                    raise PlanValidationError("group.transform", "transform")
                group.setTransform(
                    QTransform(
                        m11,
                        m12,
                        m21,
                        m22,
                        finite_number(
                            base_value.get("dx", 0.0), "group.transform.dx"
                        ),
                        finite_number(
                            base_value.get("dy", 0.0), "group.transform.dy"
                        ),
                    )
                )
            return group

        # Extract common fields
        object_type = None
        if "object_type" in obj:
            try:
                object_type = ObjectType[obj["object_type"]]
            except KeyError:
                object_type = None

        name = obj.get("name", "")
        raw_metadata = obj.get("metadata", {})
        metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
        label_visible = obj.get("label_visible", True)
        fill_pattern = None
        if "fill_pattern" in obj:
            try:
                fill_pattern = FillPattern[obj["fill_pattern"]]
            except KeyError:
                fill_pattern = None

        stroke_style = None
        if "stroke_style" in obj:
            try:
                stroke_style = StrokeStyle[obj["stroke_style"]]
            except KeyError:
                stroke_style = None

        layer_id = None
        if "layer_id" in obj:
            try:
                layer_id = UUID(obj["layer_id"])
            except (ValueError, TypeError):
                layer_id = None

        if obj_type == "background_image":
            return BackgroundImageItem.from_dict(obj)
        elif obj_type == "rectangle":
            # Migrate legacy HEDGE_SECTION rectangles to HEDGE_POLYGON polygons
            if object_type == ObjectType.HEDGE_SECTION:
                x, y, w, h = obj["x"], obj["y"], obj["width"], obj["height"]
                vertices = [
                    QPointF(x, y),
                    QPointF(x + w, y),
                    QPointF(x + w, y + h),
                    QPointF(x, y + h),
                ]
                from open_garden_planner.core.fill_patterns import FillPattern as _FP
                hedge_item = PolygonItem(
                    vertices,
                    object_type=ObjectType.HEDGE_POLYGON,
                    name=name,
                    metadata=metadata,
                    fill_pattern=_FP.HEDGE,
                    layer_id=layer_id,
                )
                if "item_id" in obj:
                    hedge_item._item_id = UUID(obj["item_id"])
                if not label_visible:
                    hedge_item.label_visible = False
                # Migrated shape keeps its saved look, including the additive
                # fill transform (#665) — the migration used to drop it.
                restore_stored_look(
                    hedge_item, obj, fill_pattern=fill_pattern, stroke_style=stroke_style
                )
                hedge_item.setBrush(
                    fill_brush(hedge_item, ProjectManager._stored_fill_color(hedge_item))
                )
                if "stroke_color" in obj:
                    pen = hedge_item.pen()
                    pen.setColor(QColor(obj["stroke_color"]))
                    if "stroke_width" in obj:
                        pen.setWidthF(obj["stroke_width"])
                    if stroke_style:
                        pen.setStyle(stroke_style.to_qt_pen_style())
                    adopt_pen(hedge_item, pen)
                if "rotation_angle" in obj:
                    hedge_item._apply_rotation(obj["rotation_angle"])
                return hedge_item

            look_obj = obj
            if (
                object_type == ObjectType.RAISED_BED
                and isinstance(metadata, dict)
                and raised_bed_frame.FRAME_MATERIAL_KEY not in metadata
                and fill_pattern is not None
                and raised_bed_frame.is_frame_material(fill_pattern.name)
            ):
                # #1322: before the frame material had its own property, an
                # architectural fill pattern drove the 3D frame (#957) and the
                # soil was baked. Migrate: the pattern becomes the frame material
                # and the soil becomes SOIL.
                legacy_material = fill_pattern.name
                metadata = dict(metadata)
                metadata[raised_bed_frame.FRAME_MATERIAL_KEY] = legacy_material
                # If the stored fill colour was the architectural frame's own
                # colour (rust corten, grey stone), it was never a soil tone:
                # reset it to the default raised-bed soil colour.
                stored_colour = obj.get("fill_color")
                if isinstance(stored_colour, str):
                    fill_qcolor = QColor(stored_colour)
                    if fill_qcolor.isValid() and raised_bed_frame.is_frame_material_fill_colour(
                        legacy_material,
                        (fill_qcolor.red(), fill_qcolor.green(), fill_qcolor.blue()),
                    ):
                        look_obj = {**obj, "fill_color": raised_bed_frame.DEFAULT_SOIL_HEX}
                fill_pattern = FillPattern.SOIL

            item = RectangleItem(
                obj["x"],
                obj["y"],
                obj["width"],
                obj["height"],
                object_type=object_type or ObjectType.GENERIC_RECTANGLE,
                name=name,
                metadata=metadata,
                fill_pattern=fill_pattern,
                stroke_style=stroke_style,
                layer_id=layer_id,
            )
            # Restore item_id so constraints referencing this item still resolve
            if "item_id" in obj:
                item._item_id = UUID(obj["item_id"])
            # Restore the STORED appearance before deriving brush/pen from it
            # (issues #438/#469: the panel reads these attributes)
            restore_stored_look(item, look_obj, fill_pattern=fill_pattern, stroke_style=stroke_style)
            # Restore custom colors if saved
            if "fill_color" in look_obj:
                # The brush: the saved colour in the item's pattern — the saved
                # pattern, or the type's for a file that names none (what the
                # constructor gave the item and what the next save writes).
                # Recolouring the brush the constructor made left a TEXTURED
                # fill at the type's tint until the plan had been saved and
                # opened once more.
                item.setBrush(fill_brush(item, QColor(look_obj["fill_color"])))
            if "stroke_color" in obj:
                pen = item.pen()
                pen.setColor(QColor(obj["stroke_color"]))
                if "stroke_width" in obj:
                    pen.setWidthF(obj["stroke_width"])
                if stroke_style:
                    pen.setStyle(stroke_style.to_qt_pen_style())
                item.setPen(pen)
            # Restore label visibility
            if not label_visible:
                item.label_visible = False
            # Restore rotation angle
            if "rotation_angle" in obj:
                item._apply_rotation(obj["rotation_angle"])
            if obj.get("area_label_visible"):
                item.area_label_visible = True
            return item
        elif obj_type == "circle":
            from open_garden_planner.core.reference_points import is_reference_point

            circle_class = ReferencePointItem if is_reference_point(metadata) else CircleItem
            item = circle_class(
                obj["center_x"],
                obj["center_y"],
                obj["radius"],
                object_type=object_type or ObjectType.GENERIC_CIRCLE,
                name=name,
                metadata=metadata,
                fill_pattern=fill_pattern,
                stroke_style=stroke_style,
                layer_id=layer_id,
            )
            if "item_id" in obj:
                item._item_id = UUID(obj["item_id"])
            # Restore the STORED appearance before deriving brush/pen from it (#469)
            restore_stored_look(item, obj, fill_pattern=fill_pattern, stroke_style=stroke_style)
            # Restore custom colors if saved
            if "fill_color" in obj:
                color = QColor(obj["fill_color"])
                item.setBrush(fill_brush(item, color))  # see the rectangle branch
            if "stroke_color" in obj:
                pen = item.pen()
                pen.setColor(QColor(obj["stroke_color"]))
                if "stroke_width" in obj:
                    pen.setWidthF(obj["stroke_width"])
                if stroke_style:
                    pen.setStyle(stroke_style.to_qt_pen_style())
                item.setPen(pen)
            # Restore label visibility
            if not label_visible:
                item.label_visible = False
            # Restore rotation angle
            if "rotation_angle" in obj:
                item._apply_rotation(obj["rotation_angle"])
            # Restore plant category and species
            if "plant_category" in obj:
                from open_garden_planner.core.plant_renderer import PlantCategory
                with contextlib.suppress(KeyError):
                    item.plant_category = PlantCategory[obj["plant_category"]]
            if "plant_species" in obj:
                item.plant_species = obj["plant_species"]
            # Restore spacing radius override (US-11.2)
            if "spacing_radius_cm" in obj:
                item._spacing_radius_cm = obj["spacing_radius_cm"]
            # Restore frost protection override (US-12.2)
            if "frost_protection_needed" in obj:
                item._frost_protection_needed = bool(obj["frost_protection_needed"])
            if obj.get("area_label_visible"):
                item.area_label_visible = True
            return item
        elif obj_type == "ellipse":
            semi_x = float(obj.get("semi_x", 50))
            semi_y = float(obj.get("semi_y", 30))
            cx = float(obj.get("center_x", 0))
            cy = float(obj.get("center_y", 0))
            item = EllipseItem(
                cx - semi_x,
                cy - semi_y,
                semi_x * 2,
                semi_y * 2,
                object_type=object_type or ObjectType.GENERIC_ELLIPSE,
                name=name,
                metadata=metadata,
                fill_pattern=fill_pattern,
                stroke_style=stroke_style,
                layer_id=layer_id,
            )
            if "item_id" in obj:
                item._item_id = UUID(obj["item_id"])
            # Restore the STORED appearance before deriving brush/pen from it (#469)
            restore_stored_look(item, obj, fill_pattern=fill_pattern, stroke_style=stroke_style)
            if "fill_color" in obj:
                color = QColor(obj["fill_color"])
                item.setBrush(fill_brush(item, color))  # see the rectangle branch
            if "stroke_color" in obj:
                pen = item.pen()
                pen.setColor(QColor(obj["stroke_color"]))
                if "stroke_width" in obj:
                    pen.setWidthF(obj["stroke_width"])
                if stroke_style:
                    pen.setStyle(stroke_style.to_qt_pen_style())
                item.setPen(pen)
            if not label_visible:
                item.label_visible = False
            if "rotation_angle" in obj:
                item._apply_rotation(obj["rotation_angle"])
            if obj.get("area_label_visible"):
                item.area_label_visible = True
            return item
        elif obj_type == "polyline":
            points = [QPointF(p["x"], p["y"]) for p in obj.get("points", [])]
            from open_garden_planner.ui.canvas.items.polyline_item import (
                MAX_POLYLINE_VERTICES,
            )

            # Refuse a crafted/hostile polyline above the vertex limit (#703)
            if len(points) > MAX_POLYLINE_VERTICES:
                logging.getLogger(__name__).warning(
                    "Refusing polyline with %d vertices (limit %d) from plan file",
                    len(points),
                    MAX_POLYLINE_VERTICES,
                )
                return None
            if len(points) >= 2:
                # Parse path_fence_style
                path_fence_style = PathFenceStyle.NONE
                if "path_fence_style" in obj:
                    try:
                        path_fence_style = PathFenceStyle[obj["path_fence_style"]]
                    except KeyError:
                        path_fence_style = PathFenceStyle.NONE
                item = PolylineItem(
                    points,
                    object_type=object_type or ObjectType.FENCE,
                    name=name,
                    layer_id=layer_id,
                    path_fence_style=path_fence_style,
                )
                if "item_id" in obj:
                    item._item_id = UUID(obj["item_id"])
                if metadata:
                    item._metadata = metadata
                # Restore the STORED appearance (the panel reads these; #469)
                restore_stored_look(item, obj)
                # Restore the stroke that was saved — for a style preset too. The file
                # holds the pen the line was painted with; until the 3D ground bake's
                # review this was restored for style NONE only, so a gravel path
                # widened in the properties panel came back at the preset's width.
                #
                # For a PRESET line that stroke is read with care: a file whose stroke
                # the app could not have written (a width that is no finite number of
                # at least the panel's minimum, a colour that is none) keeps the
                # preset's value, as every such file did while the saved stroke was not
                # read at all — and nothing here raises, which would skip the item. A
                # plain line's stroke is applied as it always was. ``adopt_pen`` then
                # states the pen the line paints with (a preset's value where the
                # file's could not be used, and the dash style the saver writes).
                if "stroke_color" in obj:
                    pen = item.pen()
                    if path_fence_style == PathFenceStyle.NONE:
                        pen.setColor(QColor(obj["stroke_color"]))
                        if "stroke_width" in obj:
                            pen.setWidthF(obj["stroke_width"])
                    else:
                        colour = saved_stroke_colour(obj["stroke_color"])
                        if colour is not None:
                            pen.setColor(colour)
                        width = saved_stroke_width(obj.get("stroke_width"))
                        if width is not None:
                            pen.setWidthF(width)
                    if stroke_style:
                        pen.setStyle(stroke_style.to_qt_pen_style())
                    adopt_pen(item, pen)  # the pen AND the stroke attributes
                # Restore label visibility
                if not label_visible:
                    item.label_visible = False
                # Restore rotation angle
                if "rotation_angle" in obj:
                    item._apply_rotation(obj["rotation_angle"])
                return item
        elif obj_type == "polygon":
            points = [QPointF(p["x"], p["y"]) for p in obj.get("points", [])]
            from open_garden_planner.ui.canvas.items.polygon_item import (
                MAX_POLYGON_VERTICES,
            )

            # A crafted plan file can hold a polygon with any number of
            # vertices; refuse a hostile one before it becomes a scene item
            # (issue #472). Normal plans are orders of magnitude below this.
            if len(points) > MAX_POLYGON_VERTICES:
                logging.getLogger(__name__).warning(
                    "Refusing polygon with %d vertices (limit %d) from plan file",
                    len(points),
                    MAX_POLYGON_VERTICES,
                )
                return None
            if len(points) >= 3:
                # Owner manual test 2026-10-31: an earlier corner edit turned a
                # raised bed into a polygon that still claimed RAISED_BED, so the
                # panel showed a Polygon with bed records while the wooden frame
                # was gone.  Load such a plan as the garden bed it now is.
                migrated_raised_bed = object_type == ObjectType.RAISED_BED
                if migrated_raised_bed:
                    logging.getLogger(__name__).warning(
                        "Plan stores a raised bed as a polygon; loading it as a "
                        "garden bed"
                    )
                    object_type = ObjectType.GARDEN_BED
                item = PolygonItem(
                    points,
                    object_type=object_type or ObjectType.GENERIC_POLYGON,
                    name=name,
                    metadata=metadata,
                    fill_pattern=fill_pattern,
                    stroke_style=stroke_style,
                    layer_id=layer_id,
                )
                if "item_id" in obj:
                    item._item_id = UUID(obj["item_id"])
                # Restore the STORED appearance before deriving brush/pen from it (#469)
                restore_stored_look(item, obj, fill_pattern=fill_pattern, stroke_style=stroke_style)
                # Restore custom colors if saved
                if "fill_color" in obj:
                    color = QColor(obj["fill_color"])
                    item.setBrush(fill_brush(item, color))  # see the rectangle branch
                if "stroke_color" in obj:
                    pen = item.pen()
                    pen.setColor(QColor(obj["stroke_color"]))
                    if "stroke_width" in obj:
                        pen.setWidthF(obj["stroke_width"])
                    if stroke_style:
                        pen.setStyle(stroke_style.to_qt_pen_style())
                    item.setPen(pen)
                # Restore label visibility
                if not label_visible:
                    item.label_visible = False
                # Restore rotation angle
                if "rotation_angle" in obj:
                    item._apply_rotation(obj["rotation_angle"])
                if obj.get("area_label_visible"):
                    item.area_label_visible = True
                if migrated_raised_bed:
                    from open_garden_planner.core.item_look import (
                        adopt_rebuilt_type,
                    )

                    adopt_rebuilt_type(
                        item, ObjectType.RAISED_BED, ObjectType.GARDEN_BED
                    )
                return item
        elif obj_type == "callout":
            from open_garden_planner.ui.canvas.items.callout_item import CalloutItem
            return CalloutItem.from_dict(obj)
        elif obj_type == "journal_pin":
            from open_garden_planner.ui.canvas.items.journal_pin_item import (
                JournalPinItem,
            )
            return JournalPinItem.from_dict(obj)
        elif obj_type == "text":
            from open_garden_planner.ui.canvas.items.text_item import TextItem

            text_color = (
                QColor(obj["text_color"])
                if "text_color" in obj
                else QColor(0, 0, 0)
            )
            item = TextItem(
                float(obj.get("x", 0.0)),
                float(obj.get("y", 0.0)),
                content=str(obj.get("content", "")),
                font_family=str(obj.get("font_family", "Arial")),
                font_size=float(obj.get("font_size", 1.0)),
                bold=bool(obj.get("bold", False)),
                italic=bool(obj.get("italic", False)),
                text_color=text_color,
                layer_id=layer_id,
                metadata=metadata,
            )
            if name:
                item._name = name
            if "item_id" in obj:
                with contextlib.suppress(ValueError, TypeError):
                    item._item_id = UUID(obj["item_id"])
            if "rotation_angle" in obj:
                with contextlib.suppress(ValueError, TypeError):
                    item._apply_rotation(float(obj["rotation_angle"]))
            origin = obj.get("transform_origin")
            if isinstance(origin, dict):
                with contextlib.suppress(ValueError, TypeError):
                    item.setTransformOriginPoint(
                        QPointF(
                            float(origin.get("x", 0.0)),
                            float(origin.get("y", 0.0)),
                        )
                    )
            return item
        return None


def audit_scene_ownership(
    scene: QGraphicsScene,
    *,
    strict: bool | None = None,
    repair: bool = True,
) -> list[QGraphicsItem]:
    """Check that no document item listed by *scene* is Python-owned (#1100).

    Follow-up of #1095: a member that left a top-level group without transferring
    Qt ownership back to the scene remained Python-owned, so garbage collection
    could delete it silently before save.

    In strict mode (default under pytest or ``OGP_STRICT_OWNERSHIP=1``), raises
    ``RuntimeError`` loudly. In release builds (``strict=False``), logs an error
    and — when ``repair=True`` (persistence paths) — repairs ownership via
    ``sip.transferto`` before save so user data is never lost; read-only
    snapshots pass ``repair=False`` so they never mutate SIP ownership.
    """
    if strict is None:
        strict = ("pytest" in sys.modules) or (
            os.environ.get("OGP_STRICT_OWNERSHIP") == "1"
        )
    offenders: list[QGraphicsItem] = [
        item
        for item in list(scene.items())
        if hasattr(item, "item_id") and sip.ispyowned(item)
    ]
    if not offenders:
        return []
    summary = ", ".join(
        f"{type(it).__name__}(item_id={getattr(it, 'item_id', None)})"
        for it in offenders
    )
    if strict:
        raise RuntimeError(
            f"Scene contains Python-owned document item(s) before save (#1100): {summary}"
        )
    if not repair:
        logging.getLogger(__name__).error(
            "Detected Python-owned scene document item(s) during read-only snapshot (#1100): %s",
            summary,
        )
        return offenders
    logging.getLogger(__name__).error(
        "Repaired Python-owned scene document item(s) before save (#1100): %s",
        summary,
    )
    for item in offenders:
        parent = item.parentItem()
        if parent is not None:
            sip.transferto(item, parent)
        else:
            sip.transferto(item, scene)
    return offenders
