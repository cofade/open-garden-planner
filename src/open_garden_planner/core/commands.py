"""Command pattern implementation for undo/redo functionality.

All modifications to the canvas are wrapped in commands that can be
executed, undone, and redone.
"""

import math
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from copy import deepcopy
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID, uuid4

from PyQt6.QtCore import QCoreApplication, QObject, QPointF, pyqtSignal
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

from open_garden_planner.core.camera_tours import SavedTour, checked_tours, find_tour
from open_garden_planner.core.harvest_units import harvest_unit_label
from open_garden_planner.core.i18n import format_trimmed
from open_garden_planner.core.plan_north import normalize_north_angle
from open_garden_planner.core.scene_index import rebuilt_scene_index
from open_garden_planner.core.stacking import STACK_STEP

if TYPE_CHECKING:
    from open_garden_planner.core.constraints import (
        AnchorRef,
        Constraint,
        ConstraintGraph,
        ConstraintType,
    )
    from open_garden_planner.models.layer import Layer


_ENGLISH_DESCRIPTIONS = threading.local()


def wants_english_command_description() -> bool:
    """Whether the current reader needs the untranslated command label."""
    return bool(getattr(_ENGLISH_DESCRIPTIONS, "active", False))


@contextmanager
def english_command_descriptions() -> Iterator[None]:
    """Return untranslated English source strings from ``Command.description`` (#1112)."""
    prev = wants_english_command_description()
    _ENGLISH_DESCRIPTIONS.active = True
    try:
        yield
    finally:
        _ENGLISH_DESCRIPTIONS.active = prev


_QT_CORE_APP = QCoreApplication
_TRANSLATE_ATTR = "translate"


class _CommandTranslator:
    """Drop-in ``QCoreApplication.translate`` shim that honours ``english_command_descriptions``."""

    @staticmethod
    def translate(
        context: str,
        source_text: str,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str:
        if wants_english_command_description():
            return source_text
        fn = getattr(_QT_CORE_APP, _TRANSLATE_ATTR)
        return str(fn(context, source_text, disambiguation, n))


QCoreApplication = _CommandTranslator  # type: ignore[misc, assignment]


class UndoRefused(ValueError):
    """A command refuses its undo BEFORE changing anything; it stays on the undo stack."""


class Command(ABC):
    """Abstract base class for all undoable commands."""

    #: The Plant Details panel's spin-drag merge tag ("species" or "instance"): the
    #: panel sets it after a command is built, so consecutive ticks of one gesture
    #: fold into the gesture's first undo step (#1168).
    _cmd_kind: str | None = None

    #: A command that knows it changes nothing may say so; ``CommandManager``
    #: then runs nothing and records no empty undo step. Commands default to
    #: doing work (a command double without the attribute is treated the same).
    is_noop: bool = False

    #: Whether executing or undoing this command can change an item's ground band
    #: (``canvas_scene.on_ground``: its object type, height metadata, or group
    #: membership). ``CanvasScene._restack_ground_changes`` skips its O(items)
    #: scan for a command that says ``False``; a command that can reclassify
    #: anything must leave this True (the default), or a lawn can stay in the
    #: solid band (#592).
    changes_ground_band: bool = True

    #: Whether executing or undoing this command can change which plant-parent CONTAINS
    #: a plant, or move a plant inside/outside one — the geometric half of the stacking
    #: clamp (#629). ``CanvasScene._restack_plant_containment`` skips its O(items) scan
    #: for a command that says ``False``. Adds and deletes are neutral: a plant-parent's
    #: arrival is handled synchronously by ``addItem`` (``_needs_synchronous_z_refresh``),
    #: a new plant already lands on top, and a deletion cannot hide anything. A command
    #: that moves, resizes, rotates, vertex-edits, groups or re-types an item must leave
    #: this True (the default), or a bed grown around a plant leaves it behind the bed.
    changes_containment: bool = True

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable description of the command."""
        pass

    @property
    def english_description(self) -> str:
        """Stable English description for the Agent API (ADR-084, #1112)."""
        with english_command_descriptions():
            return self.description

    @abstractmethod
    def execute(self) -> None:
        """Execute (or re-execute) the command."""
        pass

    @abstractmethod
    def undo(self) -> None:
        """Undo the command."""
        pass


class CommandManager(QObject):
    """Manages the undo/redo stack.

    Signals:
        can_undo_changed: Emitted when undo availability changes
        can_redo_changed: Emitted when redo availability changes
        command_executed: Emitted after a command is executed (description)
        stack_changed: Emitted whenever the stack mutates via
            execute/register_applied/undo/redo/discard (but NOT clear). Wire
            mark_dirty to this so undo/redo dirty the document too —
            command_executed only fires on execute. See issue #209.
    """

    can_undo_changed = pyqtSignal(bool)
    can_redo_changed = pyqtSignal(bool)
    command_executed = pyqtSignal(str)
    stack_changed = pyqtSignal()
    before_history_navigation = pyqtSignal()
    history_navigated = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        """Initialize the command manager."""
        super().__init__(parent)
        self._undo_stack: list[Command] = []
        self._redo_stack: list[Command] = []
        self._preparing_history = False
        self._last_command: Command | None = None
        #: Counts every stack mutation (execute, register_applied, undo, redo,
        #: discard, clear). A cancelled placement compares it with the value it
        #: snapshotted to prove no OTHER change slipped in before it rolled the
        #: document's dirty flag back (#909).
        self._mutation_serial = 0

    @property
    def mutation_serial(self) -> int:
        """Monotonic count of stack mutations (see ``_mutation_serial``)."""
        return self._mutation_serial

    @property
    def last_command(self) -> Command | None:
        """The command whose execute/undo/redo/discard just emitted ``stack_changed``.

        Set immediately before the signal, so a ``stack_changed`` slot can ask
        what changed (``CanvasScene._restack_ground_changes`` does, #592).
        After ``undo``/``redo``/``discard`` the command named here lives on the
        *other* stack (or on neither, after a discard) — it is the command that
        caused the signal, not the current undo top. ``None`` before the first
        command and after ``clear()``.
        """
        return self._last_command

    def _prepare_history(self) -> bool:
        """Commit active editors before selecting a history entry (#560)."""
        if self._preparing_history:
            return False
        self._preparing_history = True
        try:
            self.before_history_navigation.emit()
        finally:
            self._preparing_history = False
        return True

    def execute(self, command: Command) -> None:
        """Execute a command and add it to the undo stack.

        Clears the redo stack since we've branched off. A command that declares
        itself a no-op returns first: it is not a branch, so it neither records
        an undo step nor clears the redo stack.
        """
        if getattr(command, "is_noop", False):
            return
        self._mutation_serial += 1
        command.execute()
        self._undo_stack.append(command)

        # Clear redo stack on new command
        had_redo = len(self._redo_stack) > 0
        self._redo_stack.clear()

        self._last_command = command
        self.can_undo_changed.emit(True)
        if had_redo:
            self.can_redo_changed.emit(False)
        self.command_executed.emit(command.description)
        self.stack_changed.emit()

    def register_applied(self, command: Command) -> None:
        """Register a command whose effect is already applied, without re-running it.

        For interactive gestures (resize/vertex drags, live property edits) the
        change is applied incrementally during the gesture, so calling
        ``command.execute()`` again would double-apply it. This records the
        command on the undo stack and emits the SAME signals as :meth:`execute`
        — crucially including ``command_executed`` and ``stack_changed`` — so the
        document is marked dirty and panels refresh. The single chokepoint keeps
        every "already applied" call site in sync with :meth:`execute`; do NOT
        hand-roll ``_undo_stack.append`` + signal emits at call sites (issue #209).
        """
        if getattr(command, "is_noop", False):
            return
        self._mutation_serial += 1
        self._undo_stack.append(command)
        had_redo = len(self._redo_stack) > 0
        self._redo_stack.clear()

        self._last_command = command
        self.can_undo_changed.emit(True)
        if had_redo:
            self.can_redo_changed.emit(False)
        self.command_executed.emit(command.description)
        self.stack_changed.emit()

    def undo(self) -> None:
        """Undo the last command."""
        if not self._prepare_history():
            return
        if not self._undo_stack:
            return

        command = self._undo_stack.pop()
        try:
            command.undo()
        except UndoRefused:
            # A command that REFUSES its undo before changing anything (e.g. a checked
            # library write that failed) stays undoable, exactly as redo keeps a refused
            # command redoable. Any other failure is a bug and still drops the command,
            # so a broken command can never wedge the whole history.
            self._undo_stack.append(command)
            raise
        self._redo_stack.append(command)

        self._mutation_serial += 1
        self._last_command = command
        self.can_undo_changed.emit(len(self._undo_stack) > 0)
        self.can_redo_changed.emit(True)
        self.stack_changed.emit()
        self.history_navigated.emit()  # an explicit history transition (#560)

    def redo(self) -> None:
        """Redo the last undone command."""
        if not self._prepare_history():
            return
        if not self._redo_stack:
            return

        command = self._redo_stack.pop()
        try:
            command.execute()
        except Exception:
            # A command may discover that a mutable precondition changed after
            # it was undone. Keep it redoable when execution is refused.
            self._redo_stack.append(command)
            raise
        self._undo_stack.append(command)

        self._mutation_serial += 1
        self._last_command = command
        self.can_undo_changed.emit(True)
        self.can_redo_changed.emit(len(self._redo_stack) > 0)
        self.stack_changed.emit()
        self.history_navigated.emit()  # redo is a history transition too (#560)

    def discard(self, command: Command) -> bool:
        """Remove *command* from the undo stack without executing or redoing it (#827).

        The sanctioned way OFF the stack for a gesture that was cancelled
        before it became a real change: an empty text annotation placed with a
        click and removed again with Esc. ``undo()`` is no substitute — it
        moves the command to the redo stack, where a redo would resurrect the
        item the cancellation just removed from the scene.

        Only the exact object on TOP of the stack is discarded: the LIFO
        identity guard refuses a buried or unknown command, so a caller whose
        bookkeeping is stale (another command was pushed in between) gets
        ``False`` and an untouched stack instead of corrupting the history.
        The redo stack is never touched — a redo left over from an earlier
        gesture survives a discard unchanged (the #827 placement flow finds
        it already empty, because that placement's ``execute()`` cleared it).

        The second sanctioned use is a FOLD (#826 group B): a gesture that runs an
        operation per tick (a Plant Details spin drag runs ``set_plant_details`` per
        value) keeps one undo step by folding each tick's step into the gesture's
        first (``PlantInstanceEditCommand.absorb_applied``, which takes over the
        tick's applied result and writes nothing) and then discarding the tick's
        step here. The effect stays applied, on purpose: the gesture's first step now
        carries it, so its undo restores the gesture's start and its redo the last
        value. The preconditions below hold for a fold too: the tick's step is on top,
        and the caller's "reversing" half is the fold itself, done before the discard.

        Preconditions on the caller:
        - The command was executed (or registered) and is still on the undo
          stack; a command that was undone first lives on the redo stack and
          is refused.
        - ``discard`` pops the history entry ONLY — it never calls the
          command's ``undo()``. Reversing the effect (removing the scene
          item) stays the caller's half of the pair, performed after a
          ``True`` return so scene and stack move together.
        - The stack contents are the caller's own work: nothing but this
          command's own ``execute()`` may have pushed on top since.

        Emits ``can_undo_changed`` and ``stack_changed`` — the stack mutated,
        so dirtiness and panel refreshes must hear it (#209) — but NOT
        ``command_executed`` (nothing was executed) and not the history
        navigation pair: a discard is not a user history transition (#560).
        ``last_command`` becomes the discarded command, mirroring ``undo()``,
        so the restack slots judge the command that caused the signal.

        Returns True when the command was discarded, False when it was absent
        or not on top (stack unchanged, no signals).
        """
        if not self._undo_stack or self._undo_stack[-1] is not command:
            return False
        self._undo_stack.pop()

        self._mutation_serial += 1
        self._last_command = command
        self.can_undo_changed.emit(len(self._undo_stack) > 0)
        self.stack_changed.emit()
        return True

    def clear(self) -> None:
        """Clear all undo/redo history."""
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._last_command = None
        self._mutation_serial += 1
        self.can_undo_changed.emit(False)
        self.can_redo_changed.emit(False)

    @property
    def can_undo(self) -> bool:
        """Whether there are commands to undo."""
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        """Whether there are commands to redo."""
        return len(self._redo_stack) > 0

    @property
    def undo_depth(self) -> int:
        """Number of commands on the undo stack (US-D2.7)."""
        return len(self._undo_stack)

    @property
    def redo_depth(self) -> int:
        """Number of commands on the redo stack (US-D2.7)."""
        return len(self._redo_stack)

    @property
    def undo_description(self) -> str | None:
        """Description of the command that would be undone."""
        if self._undo_stack:
            return self._undo_stack[-1].description
        return None

    @property
    def undo_english_description(self) -> str | None:
        """Stable English description of the command that would be undone (#1112)."""
        if self._undo_stack:
            return self._undo_stack[-1].english_description
        return None

    def peek_undo(self) -> Command | None:
        """Return the top of the undo stack without removing it (#559).

        Panels use this to coalesce a numeric/spin gesture: consecutive
        ``valueChanged`` steps of one spin drag merge into the pending command
        instead of one undo entry per tick. Returns None when empty.
        """
        return self._undo_stack[-1] if self._undo_stack else None

    @property
    def redo_description(self) -> str | None:
        """Description of the command that would be redone."""
        if self._redo_stack:
            return self._redo_stack[-1].description
        return None

    @property
    def redo_english_description(self) -> str | None:
        """Stable English description of the command that would be redone (#1112)."""
        if self._redo_stack:
            return self._redo_stack[-1].english_description
        return None


def _refresh_z_after_relink(scene: QGraphicsScene, item: QGraphicsItem) -> None:
    """Recompute derived z-values after a parent-child relink (issue #338).

    The scene's per-layer z is *derived* from the normalized stacking order
    (see ``CanvasScene._normalized_layer_order``), which already places a
    plant immediately above its parent bed and a ROOF_RIDGE immediately
    above its owner polygon. So establishing/restoring that link only needs
    a refresh, never an explicit z bump — replaces the old
    ``ensure_z_above_parent`` helper.
    """
    layer_id = getattr(item, "layer_id", None)
    pending = _Z_REFRESH_BATCHES.get(id(scene))
    if pending is not None:
        # Inside ``_batched_z_refresh``: one refresh per layer when the batch ends.
        pending.add(layer_id)
        return
    refresh_layer = getattr(scene, "_refresh_layer_z", None)
    if layer_id is not None and callable(refresh_layer):
        refresh_layer(layer_id)
        return
    refresh_all = getattr(scene, "_update_items_z_order", None)
    if callable(refresh_all):
        refresh_all()


#: The layers each scene's open ``_batched_z_refresh`` still owes a refresh (``None``
#: stands for an item without a layer: the whole-scene sweep).
_Z_REFRESH_BATCHES: dict[int, set[Any]] = {}


@contextmanager
def _batched_z_refresh(scene: QGraphicsScene) -> Iterator[None]:
    """Collect the z refreshes of many relinks and run each layer's once at the end.

    A relink re-derives its layer's stacking (``_refresh_z_after_relink``); a
    reconcile or an undo that relinks hundreds of plants did that hundreds of times
    (round-6 review: seconds per type change on a 2000-plant plan). Nested batches
    on one scene fold into the outermost.
    """
    key = id(scene)
    if key in _Z_REFRESH_BATCHES:
        yield
        return
    _Z_REFRESH_BATCHES[key] = set()
    try:
        yield
    finally:
        pending = _Z_REFRESH_BATCHES.pop(key)
        refresh_layer = getattr(scene, "_refresh_layer_z", None)
        refresh_all = getattr(scene, "_update_items_z_order", None)
        if None in pending and callable(refresh_all):
            refresh_all()
        elif callable(refresh_layer):
            for layer_id in pending:
                if layer_id is not None:
                    refresh_layer(layer_id)


def _bulk_add_scope(scene: QGraphicsScene) -> AbstractContextManager[None]:
    """Context manager suspending the scene's per-add z-refresh across a
    batch of ``scene.addItem(...)`` calls (issue #338 performance finding).

    Every command that re-adds several items on ``execute``/``undo``
    (``CreateItemsCommand``, ``DeleteItemsCommand.undo``,
    ``MirrorItemsCommand``, ...) must wrap its add loop in this instead of
    letting each ``addItem`` trigger its own full per-layer z recompute —
    that turns an O(n) bulk add into O(n^2) on a large scene. Falls back to
    a no-op for scene doubles (tests) that don't implement
    ``CanvasScene.suspend_z_refresh``.
    """
    suspend = getattr(scene, "suspend_z_refresh", None)
    if callable(suspend):
        return suspend()
    return nullcontext()


def trigger_soil_mismatch_refresh(scene: QGraphicsScene) -> None:
    """Force the canvas view to recompute soil-mismatch borders now.

    QGraphicsScene.changed only fires on geometry/visibility changes, not on
    Python attribute mutations like ``parent_bed_id`` or ``_child_item_ids``.
    Any code path that mutates those attributes must call this helper, or the
    debounced refresh in ``CanvasView`` will never see the change. (Issue #173.)
    """
    for view in scene.views():
        refresh = getattr(view, "refresh_soil_mismatches", None)
        if callable(refresh):
            refresh()


def _auto_parent_plant(scene: QGraphicsScene, item: QGraphicsItem) -> None:
    """If *item* is a plant, point its bed link at the bed its centre is in."""
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin):
        return
    if not is_plant_type(item.object_type):
        return
    set_parent_link(scene, item, plant_membership_target(scene, item))


def scene_plants(scene: QGraphicsScene) -> list[QGraphicsItem]:
    """Every plant in *scene* — the only items that carry a bed link.

    A defensive ``TypeError`` catch: command doubles in unit tests answer
    ``items()`` with a non-iterable. A real scene always yields items.
    """
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    try:
        items = list(scene.items())
    except TypeError:  # a command/scene double, not a real QGraphicsScene
        return []
    return [
        item
        for item in items
        if isinstance(item, GardenItemMixin) and is_plant_type(item.object_type)
    ]


def plants_in_items(items: Sequence[QGraphicsItem]) -> list[QGraphicsItem]:
    """Every plant in *items*, descending into Qt item groups (#1001).

    A group is not a plant, so a move of the group moved its plants without
    telling the membership tracker: their own ``ItemPositionHasChanged`` never
    fires (their local positions did not change). Walking the one shared
    selection tree finds exactly the plants a group move carries, without a
    second selection model.
    """
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    return [
        item
        for item in selection_tree(list(items))
        if isinstance(item, GardenItemMixin) and is_plant_type(item.object_type)
    ]


def plant_membership_target(
    scene: QGraphicsScene, item: QGraphicsItem
) -> UUID | None:
    """The plant-parent *item*'s link point asks for, holding no link (auto-parenting).

    The scene's one decision (``CanvasScene.plant_link_target``, ADR-037 addendum):
    the smallest plant-parent holding ``footprints.bed_membership_point``, the plant's
    stable geometric centre (#443 (iii)), so the link and the L1 lift agree. A scene
    double without it links nothing.
    """
    decide = getattr(scene, "plant_link_target", None)
    return decide(item) if callable(decide) else None


def set_parent_link(
    scene: QGraphicsScene,
    item: QGraphicsItem,
    parent_id: UUID | None,
    *,
    refresh_soil: bool = True,
    index: "dict[UUID, Any] | None" = None,
) -> bool:
    """Set *item*'s parent bed, keeping BOTH sides of the link in step.

    The ONE geometry-driven mutator for the plant→bed relationship (issue #443):
    every edit path — creation, a move, a bed edit, a copy, the panel's Link
    action, the agent — calls it, so ``parent_bed_id``
    and the parent's ``child_item_ids`` cannot drift apart. (A few deliberate
    writers remain outside it and set the id directly: the loader's
    ``_relink_parent_child_relationships`` and ``_deserialize_item``, delete
    snapshots/restores, paste/duplicate's remap, and the mirror tool's
    ``_remap_parent_links`` / ``_stamp_identity``.) Returns whether anything
    changed. This docstring is the authoritative direct-writer list; prose
    elsewhere points here.

    ``index``: the scene's garden items by id, for a caller that links many plants
    in one batch (a reconcile, an undo); without it each lookup walks the scene
    (``find_item_by_id``), which a batch of thousands of plants cannot afford.
    """
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin):
        return False
    current = item.parent_bed_id
    finder = index.get if index is not None else getattr(scene, "find_item_by_id", None)
    if current == parent_id:
        # A stale state can carry the right id with a child list that never got
        # it (an array copy restored its source's link; a pre-#443 file). Heal
        # that instead of treating the link as done.
        if parent_id is not None and callable(finder):
            parent = finder(parent_id)
            if isinstance(parent, GardenItemMixin) and item.item_id not in parent.child_item_ids:
                parent.add_child_id(item.item_id)
                _refresh_z_after_relink(scene, item)
                if refresh_soil:
                    trigger_soil_mismatch_refresh(scene)
                return True
        return False

    if current is not None and callable(finder):
        old_parent = finder(current)
        if isinstance(old_parent, GardenItemMixin):
            old_parent.remove_child_id(item.item_id)
    if parent_id is not None and callable(finder):
        new_parent = finder(parent_id)
        if isinstance(new_parent, GardenItemMixin):
            new_parent.add_child_id(item.item_id)
    item.parent_bed_id = parent_id
    _refresh_z_after_relink(scene, item)
    if refresh_soil:
        trigger_soil_mismatch_refresh(scene)
    return True


def _garden_index(scene: QGraphicsScene) -> dict[UUID, Any]:
    """The scene's garden items by id, in one walk (``set_parent_link``'s ``index``)."""
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    try:
        items = list(scene.items())
    except TypeError:  # a command/scene double, not a real QGraphicsScene
        return {}
    index: dict[UUID, Any] = {}
    for item in items:
        if isinstance(item, GardenItemMixin):
            # the FIRST item with an id, as ``find_item_by_id`` answers (round-7 review)
            index.setdefault(item.item_id, item)
    return index


def _detach_from_parent(scene: QGraphicsScene, item: QGraphicsItem) -> None:
    """Remove the parent-child link for *item* (if any)."""
    set_parent_link(scene, item, None)


class BedMembershipChange:
    """Re-derive plant→bed links from geometry, with exact undo data.

    Issue #443: the link is bookkeeping that several edit paths never
    reconciled. One rule replaces the per-path guesses — a plant's link is the
    smallest plant-parent that contains its standing point — applied by the
    move/resize/rotate/vertex/copy commands themselves. ``before`` is captured
    when the tracker is built (links are never touched by a geometry change),
    so ``restore`` replays the recorded ids instead of re-solving.

    ``focus_parents`` scopes a BED edit: only plants that link to the edited
    parent, that are linked to it, or that are explicitly moved with it are
    re-decided. A bed edit elsewhere must not overrule a plant's deliberate
    link to a different bed (ADR-037 addendum decision 5).
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        plants: "Sequence[Any] | None" = None,
        *,
        focus_parents: "set[UUID] | None" = None,
        copied_parents: "set[UUID] | None" = None,
        allowed_targets: "set[UUID] | None" = None,
    ) -> None:
        self._scene = scene
        self._focus: set[UUID] = set(focus_parents or ())
        # The only parents a plant may be moved TO (None: any). A shape turned into a
        # bed passes itself: it may take a plant standing in it, as a bed drawn there
        # would, but never hand one to a third bed (round-7 review P1-1).
        self._allowed: set[UUID] | None = (
            set(allowed_targets) if allowed_targets is not None else None
        )
        # A copy (paste, duplicate, mirror, array): the parents created as copies. A
        # plant the copy linked to one of them holds that link in a tie (``CanvasScene.decide_plant_link``;
        # dogfood D: at the default offset the copy overlaps its original).
        self._copied: set[UUID] = set(copied_parents or ())
        self._always: set[QGraphicsItem] = set(plants or ())
        if plants is not None:
            self._plants = list(plants)
        else:
            self._plants = scene_plants(scene)
        if self._focus:
            # A focus edit also has to see plants it does not move yet.
            known = {id(plant) for plant in self._plants}
            self._plants.extend(
                plant for plant in scene_plants(scene) if id(plant) not in known
            )
        self._before: dict[Any, UUID | None] = {
            plant: plant.parent_bed_id
            for plant in self._plants
        }
        # What the copy stated: each created plant whose (remapped) link names a parent
        # created in the same step. Frozen here, before the items are added, so a redo
        # (after undo detached the plant) re-applies the same link.
        self._copied_links: dict[Any, UUID] = {
            plant: parent
            for plant in self._always
            if (parent := self._before.get(plant)) is not None and parent in self._copied
        }
        # Each parent's child order before the change, so an undo that re-links plants
        # gives them back in their order (a re-link appends). Taken HERE, when the
        # tracker is built: a command may detach a plant before it reconciles (a
        # Mirror-Move detaches the original first), and a later snapshot would miss it.
        self._child_order: dict[UUID, list[UUID]] = {}
        parent_ids = {p for p in self._before.values() if p is not None}
        if parent_ids:
            # _garden_index: a duplicate id resolves to the first item, as everywhere
            self._child_order = {
                parent_id: parent.child_item_ids
                for parent_id, parent in _garden_index(scene).items()
                if parent_id in parent_ids
            }
        self.changed = False
        # #1135: the plants whose link this reconcile actually changed, in the order
        # the scene holds them; the type-change tool reports them. Cleared on every
        # reconcile so a redo never leaves a stale list.
        self.relinked: list[Any] = []

    def _affects(self, plant: QGraphicsItem, target: UUID | None) -> bool:
        """Whether this edit may re-decide *plant*'s link (#443 (a)/(b))."""
        if not self._focus:
            return True
        return (
            plant in self._always
            or target in self._focus
            or self._before.get(plant) in self._focus
        )

    def reconcile(self) -> bool:
        """Point the affected plants at the bed their CURRENT position asks for.

        The decision is the scene's one (``CanvasScene.decide_plant_link``): the
        smallest plant-parent that holds a plant's point wins (#443), and an exact tie
        keeps the link the plant holds while that parent is still a plant-parent
        holding it. A plant the copy created holds the copied parent the copy linked it
        to (``_copied_links``, frozen before the add, so a redo after undo detached the
        plant states it again); every other plant holds its current link. So an equal
        copy laid over its original (paste, duplicate, mirror, an array) takes none of
        its plants. One scene walk and one area per parent serve the whole reconcile.
        """
        decide = getattr(self._scene, "plant_link_target", None)
        make_context = getattr(self._scene, "plant_link_context", None)
        if not callable(decide) or not callable(make_context):
            return False
        self.relinked = []
        context = make_context()
        with _batched_z_refresh(self._scene):
            moved = self._reconcile_in(decide, context)
        if moved:
            trigger_soil_mismatch_refresh(self._scene)
        self.changed = self.changed or moved
        return moved

    def _reconcile_in(self, decide: Any, context: Any) -> bool:
        """``reconcile``'s loop: re-decide every affected plant; whether any moved."""
        moved = False
        for plant in self._plants:
            if plant.scene() is not self._scene:
                continue
            held = self._copied_links.get(plant, plant.parent_bed_id)
            stored = plant.parent_bed_id
            target = decide(plant, held, context)
            if not self._affects(plant, target):
                continue
            if self._allowed is not None and target not in self._allowed:
                continue
            if set_parent_link(
                self._scene, plant, target, refresh_soil=False, index=context.by_id
            ):
                # #1135: only a real link change is reported. Compare with the STORED
                # link, not `held`: a copy's preferred link is not the item's current
                # one. set_parent_link also returns True on the heal path (the link id
                # already matched, but the parent's child list had lost it); that
                # plant's link did not change.
                if target != stored:
                    self.relinked.append(plant)
                moved = True
        return moved

    def restore(self) -> None:
        """Restore every tracked plant's pre-change link (undo).

        This is safe because undo is strictly LIFO: every command's ``before``
        is its own pre-execute state, so no other command's edit can be older
        than it. Deliberately not limited to the plants ``reconcile`` changed: a
        Mirror-Move replaces the plant OBJECT while reusing its id, so the
        object that carries the new link is not the one restored here — the
        re-added original must get its parent's child id back (and the heal path
        does exactly that). One id index serves the whole restore: the heal path
        looks a parent up per plant, and a scene walk per plant made an undo over a
        large plan cost seconds (round-6 review).
        """
        index = _garden_index(self._scene)
        moved = False
        with _batched_z_refresh(self._scene):
            for plant, old_parent in self._before.items():
                if plant.scene() is self._scene and set_parent_link(
                    self._scene, plant, old_parent, refresh_soil=False, index=index
                ):
                    moved = True
        # #1135: the reported list belongs to the execute that made the links; an
        # undo takes them back and must not leave a stale "these were relinked".
        self.relinked = []
        if moved:
            self._restore_child_order()
            trigger_soil_mismatch_refresh(self._scene)

    def _restore_child_order(self) -> None:
        """Put each parent's children back in their pre-change order: the ids it held
        then come first, in that order; any other id keeps its place after them."""
        if not self._child_order:
            return
        index = _garden_index(self._scene)
        for parent_id, order in self._child_order.items():
            parent = index.get(parent_id)
            if parent is None:
                continue
            current = parent.child_item_ids
            ranked = [cid for cid in order if cid in current]
            if current[: len(ranked)] == ranked:
                continue
            for cid in current:
                parent.remove_child_id(cid)
            for cid in ranked + [cid for cid in current if cid not in ranked]:
                parent.add_child_id(cid)


class ReconcileBedMembershipCommand(Command):
    """One undoable step that re-derives plant→bed links from geometry.

    Used where a command was already applied live (a finished drag) and the
    link changes must ride in the SAME undo entry as the geometry
    (``register_applied_with_membership``).
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        plants: "Sequence[Any] | None" = None,
        *,
        focus_parents: "set[UUID] | None" = None,
    ) -> None:
        self._change = BedMembershipChange(
            scene, plants, focus_parents=focus_parents
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Re-link plants to beds")

    @property
    def changed(self) -> bool:
        """Whether the last ``execute`` actually moved a link."""
        return self._change.changed

    def execute(self) -> None:
        self._change.reconcile()

    def undo(self) -> None:
        self._change.restore()


def command_is(
    command: Command,
    types: tuple[type, ...],
) -> bool:
    """Whether *command* — or any step of a ``CompoundCommand`` it wraps — is one of *types*.

    ``_finalize_drag_move`` uses this to keep a live-applied geometry edit from
    also being recorded as a move. A bed edit that re-linked plants is now one
    compound (issue #443), so the plain ``isinstance`` check would miss it and
    add a duplicate position step.
    """
    stack: list[Command] = [command]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, types):
            return True
        stack.extend(getattr(current, "commands", ()))
    return False


def register_applied_with_membership(
    scene: QGraphicsScene,
    command_manager: CommandManager,
    command: Command,
    item: Any,
) -> None:
    """Register a live-applied geometry command WITH its membership corrections.

    The drag-release paths (resize, corner edit, vertex edit) apply geometry
    directly and then register one command. For a bed edit those same gestures
    change which plants the bed holds, and issue #443 requires that to undo in
    the same step: the reconciled links are one ``CompoundCommand`` with the
    geometry. When nothing about membership changed — every non-bed edit — the
    command is registered untouched, so its type stays visible to callers that
    inspect the stack (``_finalize_drag_move``).

    ``item`` is the edited item: only a plant or a plant-parent edit can move a
    link. A fence or building edit therefore leaves explicitly linked plants
    completely alone.
    """
    notify = getattr(command, "notify_applied", None)
    if callable(notify):
        # The command carries its own tracker and undoes the link with the
        # geometry — one stack entry, no wrapper.
        notify()
        command_manager.register_applied(command)
        return

    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    parent_ids = {p.item_id for p in iter_plant_parents([item])}
    is_plant = isinstance(item, GardenItemMixin) and is_plant_type(item.object_type)
    if not parent_ids and not is_plant:
        command_manager.register_applied(command)
        return

    if parent_ids:
        reconcile = ReconcileBedMembershipCommand(
            scene, focus_parents=parent_ids
        )
    else:
        reconcile = ReconcileBedMembershipCommand(scene, [item])
    reconcile.execute()
    if reconcile.changed:
        command_manager.register_applied(CompoundCommand([command, reconcile]))
    else:
        command_manager.register_applied(command)


def _walk_groups(items: Sequence[QGraphicsItem]) -> list[QGraphicsItem]:
    """``items`` and, depth first, every item inside a ``QGraphicsItemGroup`` among
    them: the walk ``iter_plant_parents`` filters, in the items' own order."""
    from PyQt6.QtWidgets import QGraphicsItemGroup

    result: list[QGraphicsItem] = []
    seen: set[int] = set()

    def visit(item: QGraphicsItem) -> None:
        if id(item) in seen:
            return
        seen.add(id(item))
        result.append(item)
        if isinstance(item, QGraphicsItemGroup):
            for child in item.childItems():
                visit(child)

    for item in items:
        visit(item)
    return result


def iter_plant_parents(items: Sequence[QGraphicsItem]) -> list[Any]:
    """Return all plant-parent items in *items*, descending into item groups.

    A ``GroupItem`` may contain typed plant-parent child
    shapes, and every group is walked here. Descending into
    ``QGraphicsItemGroup`` lets creation, movement, rotation,
    deletion and geometry changes reconcile and carry linked plants
    through the same command-owned path as a top-level bed.
    """
    from PyQt6.QtWidgets import QGraphicsItemGroup

    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    result: list[Any] = []
    seen: set[int] = set()
    stack = list(items)
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, GardenItemMixin) and is_plant_parent_type(current.object_type):
            result.append(current)
        if isinstance(current, QGraphicsItemGroup):
            stack.extend(current.childItems())
    return result


def item_type_label(item_type: str) -> str:
    """The UI-language name of a creation label an operation passes (package-2 review).

    The labels of the create commands are stable keys; these, which the agent's tools and
    the drawing tools pass, used to reach the undo text untranslated ("duplicated objects
    erstellen", "construction_line erstellen"). Literal ``translate`` calls, so the
    catalog scanner sees every key; an unknown label is shown as it is.
    """
    if item_type == "duplicated objects":
        return QCoreApplication.translate("Commands", "duplicated objects")
    if item_type == "pasted objects":
        return QCoreApplication.translate("Commands", "pasted objects")
    if item_type == "construction_line":
        return QCoreApplication.translate("Commands", "helper line")
    if item_type == "construction_circle":
        return QCoreApplication.translate("Commands", "helper circle")
    if item_type == "arc":
        return QCoreApplication.translate("Commands", "arc")
    if item_type == "bezier":
        return QCoreApplication.translate("Commands", "Bezier curve")
    if item_type == "offset":
        return QCoreApplication.translate("Commands", "offset shape")
    if item_type == "text":
        return QCoreApplication.translate("Commands", "text")
    return item_type


class CreateItemCommand(Command):
    """Command for creating a new item on the scene.

    ``CommandManager.discard`` removes a command from history without running
    its ``undo()``, so it is only safe for a command whose whole effect is the
    scene item itself (a fresh text annotation, #827). ``execute`` also
    reconciles bed membership and auto-parents a plant; a caller that discards
    this command must reverse those effects itself.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        item: QGraphicsItem,
        item_type: str = "item",
        *,
        english_item_type: str | None = None,
        linked_items: list[QGraphicsItem] | None = None,
    ) -> None:
        """Initialize the create command.

        Args:
            scene: The scene to add the item to
            item: The item to add
            item_type: Description of item type (e.g., "rectangle", "polygon")
            english_item_type: Optional untranslated English item type for Agent API results (#1112).
            linked_items: Optional linked sibling items (e.g. a HOUSE's roof ridge, #1179)
                added and undone atomically in this same command.
        """
        self._scene = scene
        self._item = item
        self._linked_items: list[QGraphicsItem] = list(linked_items) if linked_items else []
        self._item_type = item_type
        self._english_item_type = english_item_type
        # Link bookkeeping for #443: a newly drawn BED can change the link of
        # plants that were already standing inside it, and a new PLANT must be
        # linked to the bed it lands in. Captured before the item is added.
        self._membership: BedMembershipChange | None = None

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Create {item_type}").format(
            item_type=item_type_label(self._item_type)
        )

    @property
    def english_description(self) -> str:
        """Stable English description for the Agent API (#1112)."""
        if self._english_item_type is not None:
            return f"Create {self._english_item_type}"
        return super().english_description

    def _membership_change(self) -> BedMembershipChange | None:
        from open_garden_planner.core.plant_renderer import is_plant_type
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        parent_ids = {p.item_id for p in iter_plant_parents([self._item])}
        if parent_ids:
            return BedMembershipChange(
                self._scene,
                focus_parents=parent_ids,
            )
        if isinstance(self._item, GardenItemMixin) and is_plant_type(self._item.object_type):
            return BedMembershipChange(self._scene, [self._item])
        return None

    def execute(self) -> None:
        """Add the item to the scene and reconcile the links its geometry decides."""
        if self._item.scene() is None:
            if self._membership is None:
                self._membership = self._membership_change()
            self._scene.addItem(self._item)
        for linked in self._linked_items:
            if linked.scene() is None:
                self._scene.addItem(linked)
        if self._membership is not None:
            self._membership.reconcile()
        else:
            _auto_parent_plant(self._scene, self._item)

    def undo(self) -> None:
        """Remove the item from the scene and restore the links it displaced."""
        _detach_from_parent(self._scene, self._item)
        for linked in reversed(self._linked_items):
            if linked.scene() is not None:
                self._scene.removeItem(linked)
        if self._item.scene() is not None:
            self._scene.removeItem(self._item)
        if self._membership is not None:
            self._membership.restore()


class CreateItemsCommand(Command):
    """Command for creating multiple items on the scene."""

    def __init__(
        self,
        scene: QGraphicsScene,
        items: list[QGraphicsItem],
        item_type: str = "items",
        *,
        english_item_type: str | None = None,
    ) -> None:
        """Initialize the create items command.

        Args:
            scene: The scene to add the items to
            items: List of items to add
            item_type: Description of item type (e.g., "pasted objects")
            english_item_type: Optional untranslated English item type for Agent API results (#1112).
        """
        self._scene = scene
        self._items = list(items)  # Copy the list
        self._item_type = item_type
        self._english_item_type = english_item_type
        # See CreateItemCommand: pasting/duplicating a bed can re-link plants
        # that already stood where the copy lands (#443).
        self._membership: BedMembershipChange | None = None

    def _membership_change(self) -> BedMembershipChange | None:
        from open_garden_planner.core.plant_renderer import is_plant_type
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        # Plants inside a copied group count too (walked like ``iter_plant_parents``), so
        # a grouped bed's copied plants get their frozen copied links as well.
        created_plants: list[QGraphicsItem] = [
            item
            for item in _walk_groups(self._items)
            if isinstance(item, GardenItemMixin) and is_plant_type(item.object_type)
        ]
        parents = {p.item_id for p in iter_plant_parents(self._items)}
        if parents:
            return BedMembershipChange(
                self._scene,
                created_plants,
                focus_parents=parents,
                copied_parents=parents,
            )
        if created_plants:
            return BedMembershipChange(self._scene, created_plants)
        return None

    @property
    def description(self) -> str:
        """Human-readable description."""
        count = len(self._items)
        if count == 1:
            return QCoreApplication.translate("Commands", "Create {item_type}").format(
                item_type=item_type_label(self._item_type)
            )
        return QCoreApplication.translate("Commands", "Create {count} {item_type}").format(
            count=count, item_type=item_type_label(self._item_type)
        )

    @property
    def english_description(self) -> str:
        """Stable English description for the Agent API (#1112)."""
        if self._english_item_type is not None:
            count = len(self._items)
            if count == 1:
                return f"Create {self._english_item_type}"
            return f"Create {count} {self._english_item_type}"
        return super().english_description

    def execute(self) -> None:
        """Add the items to the scene and reconcile every link the copy affects."""
        if self._membership is None:
            self._membership = self._membership_change()
        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        if self._membership is not None:
            self._membership.reconcile()
        else:
            for item in self._items:
                _auto_parent_plant(self._scene, item)

    def undo(self) -> None:
        """Remove the items and restore the links they displaced.

        The members of a created group are detached too: they leave the scene with it,
        so a bed outside the copy (one that took a copied plant) must lose the id.
        """
        for item in _walk_groups(self._items):
            _detach_from_parent(self._scene, item)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)
        if self._membership is not None:
            self._membership.restore()


class DeleteItemsCommand(Command):
    """Command for deleting one or more items from the scene."""

    def __init__(
        self,
        scene: QGraphicsScene,
        items: list[QGraphicsItem],
    ) -> None:
        """Initialize the delete command.

        Args:
            scene: The scene containing the items
            items: List of items to delete
        """
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        self._scene = scene
        self._items = list(items)  # Copy the list

        # Deleting a derived ROOF_RIDGE directly must clear its owner's link in
        # the same step (and restore it on undo), or the house claims a ridge
        # that is no longer in the plan (round-8 review P2).
        from open_garden_planner.core.object_types import ObjectType

        self._ridge_owners: list[tuple[Any, str]] = []
        finder = getattr(scene, "find_item_by_id", None)
        for candidate in self._items:
            if getattr(candidate, "object_type", None) is not ObjectType.ROOF_RIDGE:
                continue
            meta = getattr(candidate, "metadata", None)
            owner_id = meta.get("owner_polygon_id") if isinstance(meta, dict) else None
            if not owner_id or not callable(finder):
                continue
            try:
                owner = finder(UUID(str(owner_id)))
            except (TypeError, ValueError):
                continue
            owner_meta = getattr(owner, "metadata", None) if owner is not None else None
            link = owner_meta.get("ridge_item_id") if isinstance(owner_meta, dict) else None
            if link and str(link) == str(getattr(candidate, "item_id", "")):
                self._ridge_owners.append((cast(Any, owner), str(link)))

        # Snapshot parent-child relationships for undo restoration.
        # bed UUID → list of child UUIDs (including plant-parent children inside groups)
        self._bed_children: dict[UUID, list[UUID]] = {}
        # plant UUID → parent bed UUID
        self._plant_parents: dict[UUID, UUID] = {}
        for parent in iter_plant_parents(self._items):
            if parent.has_children:
                self._bed_children[parent.item_id] = list(parent._child_item_ids)
        for item in self._items:
            if not isinstance(item, GardenItemMixin):
                continue
            if item.has_children and item.item_id not in self._bed_children:
                self._bed_children[item.item_id] = list(item._child_item_ids)
            if item.parent_bed_id is not None:
                self._plant_parents[item.item_id] = item.parent_bed_id

    @property
    def description(self) -> str:
        """Human-readable description."""
        count = len(self._items)
        if count == 1:
            return QCoreApplication.translate("Commands", "Delete item")
        return QCoreApplication.translate("Commands", "Delete {count} items").format(
            count=count
        )

    def execute(self) -> None:
        """Remove items from the scene."""
        from open_garden_planner.core.guild_commands import GuildMembershipCommand, guild_members
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        if not hasattr(self, "_guild_dissolution"):
            changes: dict[Any, dict[str, Any] | None] = {}
            removed = set(self._items)
            pending = list(self._items)
            while pending:
                parent = pending.pop()
                for child in parent.childItems():
                    if hasattr(child, "metadata") and child not in removed:
                        removed.add(child)
                        pending.append(child)
            for deleted in removed:
                guild = getattr(deleted, "metadata", {}).get("guild")
                if isinstance(guild, dict) and guild.get("role") == "centre":
                    for survivor in guild_members(self._scene, guild.get("guild_id", "")):
                        if survivor not in removed:
                            changes[survivor] = None
            self._guild_dissolution = GuildMembershipCommand(list(changes.items()))
        self._guild_dissolution.execute()

        # Detach parent-child links before removing items
        for item in self._items:
            _detach_from_parent(self._scene, item)

        # Detach surviving children of beds being deleted (including group child beds)
        deleted_ids = {
            item.item_id for item in self._items if isinstance(item, GardenItemMixin)
        }
        all_bed_candidates = list(self._items) + iter_plant_parents(self._items)
        seen_bed_ids: set[UUID] = set()
        for item in all_bed_candidates:
            if not isinstance(item, GardenItemMixin):
                continue
            if item.item_id in seen_bed_ids or item.item_id not in self._bed_children:
                continue
            seen_bed_ids.add(item.item_id)
            for child_id in self._bed_children[item.item_id]:
                if child_id in deleted_ids:
                    continue  # child is also being deleted
                if hasattr(self._scene, "find_item_by_id"):
                    child = self._scene.find_item_by_id(child_id)
                    if child is not None and isinstance(child, GardenItemMixin):
                        child.parent_bed_id = None
            item._child_item_ids.clear()

        for owner, _link in self._ridge_owners:
            if isinstance(getattr(owner, "metadata", None), dict):
                owner.metadata.pop("ridge_item_id", None)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)

    def undo(self) -> None:
        """Restore items to the scene."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        self._guild_dissolution.undo()

        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        for owner, link in self._ridge_owners:
            if isinstance(getattr(owner, "metadata", None), dict):
                owner.set_metadata("ridge_item_id", link)
        # Restore parent-child relationships from snapshot
        all_restored = list(self._items) + iter_plant_parents(self._items)
        seen_restored: set[UUID] = set()
        for item in all_restored:
            if not isinstance(item, GardenItemMixin):
                continue
            iid = item.item_id
            if iid in seen_restored:
                continue
            seen_restored.add(iid)
            if iid in self._bed_children:
                item._child_item_ids = list(self._bed_children[iid])
                # Also restore parent_bed_id on surviving children
                for child_id in self._bed_children[iid]:
                    if hasattr(self._scene, "find_item_by_id"):
                        child = self._scene.find_item_by_id(child_id)
                        if child is not None and isinstance(child, GardenItemMixin):
                            child.parent_bed_id = iid
            if iid in self._plant_parents:
                item.parent_bed_id = self._plant_parents[iid]
                # Also re-add to parent's child list (if parent is in scene)
                if hasattr(self._scene, "find_item_by_id"):
                    parent = self._scene.find_item_by_id(self._plant_parents[iid])
                    if parent is not None and isinstance(parent, GardenItemMixin):
                        parent.add_child_id(iid)
        # Ranks were preserved across remove/re-add, but a restored item's
        # derived z (relative to its parent) needs recomputing regardless of
        # which branch above restored the link. Gating this on a "did a bed
        # child get relinked" flag (as an earlier revision did) missed the
        # `_plant_parents` branch entirely: undoing the deletion of a PLANT
        # restores `parent_bed_id` there with no bed-side child link touched,
        # so the flag never fired and the plant's z stayed stale below its
        # bed (issue #338 review round 3, P0). One O(n) refresh on an undo
        # is cheap, so just always run it whenever anything was restored.
        if self._items:
            refresh_all = getattr(self._scene, "_update_items_z_order", None)
            if callable(refresh_all):
                refresh_all()


def _membership_change_for_move(
    scene: QGraphicsScene | None,
    items: list[QGraphicsItem],
) -> BedMembershipChange | None:
    """The plants whose bed link a move can change, or None when none can.

    A moved PLANT may enter or leave a bed. A moved plant-PARENT may change
    the link of plants that did not move (a bed drawn/moved over them), so
    every plant is tracked then. Anything else leaves membership untouched.
    """
    if scene is None:
        return None

    parents = iter_plant_parents(items)
    plants: list[QGraphicsItem] = plants_in_items(items)
    if parents:
        # The moved plants are ALWAYS re-decided (a moved plant's link follows
        # it); the focus only widens the set to plants the moved beds can affect.
        return BedMembershipChange(
            scene,
            plants,
            focus_parents={item.item_id for item in parents},
        )
    if not plants:
        return None
    return BedMembershipChange(scene, plants)


def _membership_for_added_items(
    scene: QGraphicsScene,
    items: list[QGraphicsItem],
    *,
    clear_inherited: bool,
) -> BedMembershipChange | None:
    """Link tracker for items that are about to be added as copies.

    ``clear_inherited`` drops a link the copy was serialised with: a copy is a
    NEW item, and issue #443 (v) gives it one rule — geometry decides, exactly
    as ``CreateItemsCommand`` already does for a pasted plant. Without this an
    array copy stayed linked to the source's bed wherever it landed, while the
    bed's child list did not hold it.
    """
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    plants: list[QGraphicsItem] = []
    parents = iter_plant_parents(items)
    copied_ids = {p.item_id for p in parents}
    # Plants inside a copied group too (an array of a grouped bed), as CreateItemsCommand.
    for item in _walk_groups(items):
        if not isinstance(item, GardenItemMixin):
            continue
        if is_plant_type(item.object_type):
            # A copy of a PLANT is a new plant: its SOURCE's link must not ride
            # along. A link the copy remapped onto a parent copied in the same
            # step (the mirror tool re-parents a copied bed's plants onto the
            # copy, as paste does) is the copy's own and is kept: it wins a tie
            # with the original bed (``CanvasScene.decide_plant_link``).
            if (
                clear_inherited
                and item.parent_bed_id is not None
                and item.parent_bed_id not in copied_ids
            ):
                set_parent_link(scene, item, None, refresh_soil=False)
            plants.append(item)
    if parents:
        # A new bed can change the link of plants that did not move — but only
        # the plants that link to it, not a deliberate link to another bed.
        ids = {p.item_id for p in parents}
        return BedMembershipChange(
            scene, plants, focus_parents=ids, copied_parents=ids if clear_inherited else None
        )
    if plants:
        return BedMembershipChange(scene, plants)
    return None


def _membership_change_for_geometry(
    scene: QGraphicsScene | None,
    item: QGraphicsItem,
    partner_items: "list[QGraphicsItem] | tuple[QGraphicsItem, ...]" = (),
) -> BedMembershipChange | None:
    """Link tracker for a resize/rotate of *item* (and any partner it corrects).

    A bed's boundary edit re-decides only the plants that link to it (see
    ``BedMembershipChange.focus_parents``); a plant's own geometry change can
    only move its own link (and usually does not even do that — its centre is
    invariant). ``partner_items`` are the constraint-corrected items a rotation
    moved: a partner PLANT may enter or leave a bed, and a partner BED takes its
    own plants with it, so both are tracked. Any other shape leaves membership
    alone, so explicitly linked plants are never overruled by an unrelated edit.
    """
    if scene is None:
        return None
    from PyQt6.QtWidgets import QGraphicsItemGroup

    if isinstance(item, QGraphicsItemGroup) and not partner_items:
        # A group turn moves its members through the group transform; the bed
        # inside it was not re-drawn, and re-deciding containment here would
        # unlink top-level plants the bed still owns (#1022 review). The next
        # group move carries them by the bed's net scene delta (PF-CAN-70).
        return None
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    candidates = [item, *partner_items]
    parents = iter_plant_parents(candidates)
    plants = [
        candidate
        for candidate in candidates
        if isinstance(candidate, GardenItemMixin)
        and is_plant_type(candidate.object_type)
    ]
    if parents:
        return BedMembershipChange(
            scene,
            plants,
            focus_parents={
                parent.item_id for parent in parents
            },
        )
    if plants:
        return BedMembershipChange(scene, plants)
    return None


def bed_child_has_constraints(scene: QGraphicsScene, child_id: UUID) -> bool:
    """Whether a linked plant has its own placement constraints.

    Automatic bed carrying applies only to unconstrained children. A plant's
    FIXED or other constraint must take priority over this implicit movement;
    solver-controlled children keep their solver result, including zero delta.
    """
    graph = getattr(scene, "constraint_graph", None)
    return graph is not None and bool(graph.get_item_constraints(child_id))


def carried_by_moved_item(item: QGraphicsItem, moved: set[QGraphicsItem]) -> bool:
    """Whether *item* already moves because a Qt ancestor of it is in *moved*.

    A group move carries its Qt children; a bed inside the group also lists
    linked plants as children, and adding a second delta to a plant the group
    already carries would move it twice (#1001's review).
    """
    parent = item.parentItem()
    while parent is not None:
        if parent in moved:
            return True
        parent = parent.parentItem()
    return False


def to_parent_frame(item: QGraphicsItem, delta: QPointF) -> QPointF:
    """Map a scene-space vector into *item*'s Qt parent frame.

    ``QGraphicsItem.moveBy`` takes a parent-local vector. A delta measured in
    scene space (align/distribute) is only the same vector while every parent
    is unrotated; a rotated group turns it. The inverse of the parent's scene
    transform is what turns it back (#1021 review).
    """
    parent = item.parentItem()
    if parent is None:
        return delta
    inverse, invertible = parent.sceneTransform().inverted()
    if not invertible:
        return delta
    origin = inverse.map(QPointF(0.0, 0.0))
    return inverse.map(delta) - origin


def _map_vector(transform: QTransform, vector: QPointF) -> QPointF:
    """Turn *vector* by an affine transform's linear part (no translation)."""
    origin = transform.map(QPointF(0.0, 0.0))
    return transform.map(vector) - origin


def _net_scene_delta(
    item: QGraphicsItem,
    deltas: dict[QGraphicsItem, QPointF],
    *,
    frame: Literal["scene", "local"],
) -> QPointF:
    """The item's total scene displacement once every listed ancestor moves.

    A ``scene`` delta IS that total, so it ignores the ancestors. A ``local``
    delta is parent-relative: it adds the parent chain's movement, turned by
    each parent's transform.
    """
    parent = item.parentItem()
    base = (
        _net_scene_delta(parent, deltas, frame=frame)
        if parent is not None
        else QPointF(0.0, 0.0)
    )
    own = deltas.get(item)
    if own is None:
        # not listed: it rides on the nearest listed Qt ancestor
        return base
    if frame == "scene" or parent is None:
        return QPointF(own)
    return base + _map_vector(parent.sceneTransform(), own)


def _nearest_listed_net(
    item: QGraphicsItem, net_scene: dict[QGraphicsItem, QPointF]
) -> QPointF | None:
    """The net scene delta of *item* or of the nearest listed Qt ancestor."""
    node: QGraphicsItem | None = item
    while node is not None:
        net = net_scene.get(node)
        if net is not None:
            return net
        node = node.parentItem()
    return None


def net_scene_deltas(
    item_deltas: Sequence[tuple[QGraphicsItem, QPointF]],
    *,
    frame: Literal["scene", "local"] = "scene",
) -> dict[QGraphicsItem, QPointF]:
    """Each listed item's total scene displacement, from *frame*'s deltas.

    The command and the live drag both need this: the vector to give a bed's
    children is the bed's NET scene move, not the delta of the group that
    carries the bed nor the bed's own parent-local residual (#1021 review).
    """
    by_item = dict(item_deltas)
    return {item: _net_scene_delta(item, by_item, frame=frame) for item in by_item}


def bed_child_move_delta(
    parent: QGraphicsItem,
    child: QGraphicsItem,
    net_scene: dict[QGraphicsItem, QPointF],
) -> QPointF:
    """The delta a bed's non-carried child must receive, in the child's frame.

    ``net_scene`` is always built from the items the caller is iterating, and
    *parent* descends from one of them (``iter_plant_parents`` walks the item's
    own subtree), so a listed ancestor always exists. The zero is a defensive
    no-op, not a second movement path.
    """
    net = _nearest_listed_net(parent, net_scene)
    if net is None:
        return QPointF(0.0, 0.0)
    return to_parent_frame(child, net)


def bound_owner_net(
    scene: QGraphicsScene,
    point: QGraphicsItem,
    carrier: QGraphicsItem,
    net_scene: dict[QGraphicsItem, QPointF],
) -> QPointF | None:
    """The net scene delta of a bound point's BINDING parent (else its carrier).

    A point bound to a bed that is listed with its own residual must follow the
    bed's net movement, not the first listed ancestor that contains it
    (#1021 review) - the same rule a bed's plants follow.
    """
    from open_garden_planner.core.reference_points import parent_id

    finder = getattr(scene, "find_item_by_id", None)
    owner_id = parent_id(getattr(point, "metadata", None))
    owner = finder(owner_id) if owner_id is not None and callable(finder) else None
    return _nearest_listed_net(owner if owner is not None else carrier, net_scene)


def expand_with_bed_children(
    scene: QGraphicsScene,
    item_deltas: list[tuple[QGraphicsItem, QPointF]],
    net_scene: dict[QGraphicsItem, QPointF],
    exclude_ids: set[int] | None = None,
) -> tuple[list[tuple[QGraphicsItem, QPointF]], set[QGraphicsItem]]:
    """Expand parent moves, returning the carried datums that move exactly.

    A directly moved plant keeps its own delta (#443). A selected datum
    follows its binding parent's delta when that parent also moves (#666).

    A bed's children follow the bed's NET SCENE delta, not the delta of the
    group that carries the bed and not the bed's own parent-local residual
    (#1021 review): a bed listed with a residual that cancels its group's move
    is stationary, and its plants must stay with it. ``exclude_ids`` names
    children already carried by a rotation in the same undo step: their full
    pose (translation + angle) rides in MultiRotationCommand, so adding the
    translation here would double-undo them (#1317 senior review SR-002).
    """
    from open_garden_planner.core.reference_points import carried_by_moved, carried_delta

    excluded = exclude_ids or set()
    deltas = dict(item_deltas)
    moved = set(deltas)
    finder = getattr(scene, "find_item_by_id", None)
    if not callable(finder):
        return item_deltas, set()
    for item, _delta in item_deltas:
        for parent in iter_plant_parents([item]):
            for child_id in parent.child_item_ids:
                child = finder(child_id)
                if (
                    child is None
                    or child in deltas
                    or carried_by_moved_item(child, moved)
                    or bed_child_has_constraints(scene, child_id)
                    or id(child) in excluded
                ):
                    continue
                deltas[child] = bed_child_move_delta(parent, child, net_scene)
                moved.add(child)

    carries = carried_by_moved(scene, list(deltas), exclude_moved=False)
    for point, carrier in carries:
        deltas.pop(point, None)
        if id(point) in excluded:
            continue
        net = bound_owner_net(scene, point, carrier, net_scene)
        if net is None:
            deltas[point] = carried_delta(point, carrier, deltas[carrier])
        else:
            deltas[point] = to_parent_frame(point, net)
    return list(deltas.items()), {point for point, _ in carries}


def _moved_ancestor(
    item: QGraphicsItem, moved: dict[QGraphicsItem, QPointF],
) -> QGraphicsItem | None:
    """The nearest Qt ancestor of *item* that is moving, if any."""
    parent = item.parentItem()
    while parent is not None:
        if parent in moved:
            return parent
        parent = parent.parentItem()
    return None


class _MoveItemDeltasCommand(Command):
    """Replay translated items and capture reference points after projection.

    ``delta_frame`` says what the listed deltas are measured in. ``"scene"``
    (the default) is align/distribute and a uniform move: a listed child of a
    moved Qt ancestor contributes only the residual scene delta, and every
    residual is mapped into the item's own parent frame before ``moveBy`` — so
    a grouped child lands where its scene delta says (#1020). ``"local"``
    is the live-drag finalizer, where a constrained child's correction is
    already parent-local and must be applied as listed.
    """

    def __init__(
        self,
        item_deltas: list[tuple[QGraphicsItem, QPointF]],
        *,
        delta_frame: Literal["scene", "local"] = "scene",
        exclude_children: set[int] | None = None,
    ) -> None:
        from open_garden_planner.core.reference_points import is_reference_point

        if delta_frame not in ("scene", "local"):
            raise ValueError("delta_frame must be 'scene' or 'local'")
        if not item_deltas:
            raise ValueError("move needs at least one item delta")
        by_item: dict[QGraphicsItem, QPointF] = {}
        for item, delta in item_deltas:
            if item in by_item:
                raise ValueError("duplicate item in move deltas")
            by_item[item] = delta
        adjusted: list[tuple[QGraphicsItem, QPointF]] = []
        for item, delta in item_deltas:
            if delta_frame == "scene":
                # The residual of a listed ancestor is a SCENE vector too. Without
                # a listed ancestor the whole delta is: a grouped child's scene
                # move must not be applied as its parent-local moveBy (#1020).
                ancestor = _moved_ancestor(item, by_item)
                residual = delta - by_item[ancestor] if ancestor is not None else delta
                delta = to_parent_frame(item, residual)
            if delta.x() != 0 or delta.y() != 0:
                adjusted.append((item, delta))
        self.is_noop = not adjusted
        net_scene = net_scene_deltas(item_deltas, frame=delta_frame)
        item_deltas = adjusted
        scene = item_deltas[0][0].scene() if item_deltas else None
        self._item_deltas, self._carried = (
            expand_with_bed_children(
                scene, item_deltas, net_scene, exclude_ids=exclude_children
            )
            if scene is not None
            else (item_deltas, set())
        )
        items = [item for item, _delta in self._item_deltas]
        self._reference_positions: dict[QGraphicsItem, tuple[QPointF, QPointF | None]] = {
            item: (item.pos(), None) for item in items if is_reference_point(item)
        }
        self._membership = _membership_change_for_move(scene, items)

    def execute(self) -> None:
        """Project direct reference moves once and replay the resulting coordinate."""
        for item, delta in self._item_deltas:
            if item not in self._reference_positions:
                item.moveBy(delta.x(), delta.y())
                continue
            old, new = self._reference_positions[item]
            if new is not None:
                _apply_captured_position(item, new)
                continue
            if item in self._carried:
                _apply_captured_position(item, old + delta)
            else:
                item.moveBy(delta.x(), delta.y())
            self._reference_positions[item] = old, item.pos()
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Restore bed links and pre-move positions."""
        if self._membership is not None:
            self._membership.restore()
        for item, delta in self._item_deltas:
            if item in self._reference_positions:
                _apply_captured_position(item, self._reference_positions[item][0])
            else:
                item.moveBy(-delta.x(), -delta.y())


class MoveItemsCommand(_MoveItemDeltasCommand):
    """Move one or more items by the same delta."""

    def __init__(
        self,
        items: list[QGraphicsItem],
        delta: QPointF,
        *,
        delta_frame: Literal["scene", "local"] = "scene",
        exclude_children: set[int] | None = None,
    ) -> None:
        super().__init__(
            [(item, delta) for item in items],
            delta_frame=delta_frame,
            exclude_children=exclude_children,
        )

    @property
    def description(self) -> str:
        count = len(self._item_deltas)
        if count == 1:
            return QCoreApplication.translate("Commands", "Move item")
        return QCoreApplication.translate("Commands", "Move {count} items").format(
            count=count
        )


class CompoundCommand(Command):
    """Several commands that undo as ONE step.

    The case it exists for: a plant dragged into a bed is moved AND linked, and
    the link is decided after the move (positions, then containment). Two stack
    entries made the first Ctrl+Z undo only the link and the second the move, so
    the drag looked half-undoable (#627's manual pass). The commands run in
    order here and undo in reverse, so one undo puts the plant back where it was
    WITH its old parent.

    ``description``: the step's own name; the first command's when omitted.
    ``execute`` undoes the commands that RETURNED if a later one raises - a step
    with no half-left work and no stack entry. (A command that raises in the middle
    of its own mutations is that command's contract to keep clean, as before.)
    """

    def __init__(
        self,
        commands: Sequence[Command],
        description: str | None = None,
        *,
        english_description: str | None = None,
    ) -> None:
        # a tuple: the two flags below are computed once, so the set of commands they
        # describe must not be able to change afterwards
        self._commands = tuple(commands)
        if not self._commands:
            raise ValueError("CompoundCommand needs at least one command")
        self._description = description
        self._english_description = english_description
        # a compound of no-ops records nothing, like a single no-op command
        self.is_noop = all(getattr(command, "is_noop", False) for command in self._commands)
        # the scene's restack scans ask these of the ONE command it ran: a step that
        # can move, link or re-type anything must keep asking for them
        self.changes_ground_band = any(command.changes_ground_band for command in self._commands)
        self.changes_containment = any(command.changes_containment for command in self._commands)

    @property
    def description(self) -> str:
        return self._description or self._commands[0].description

    @property
    def english_description(self) -> str:
        if self._english_description is not None:
            return self._english_description
        return self._description or self._commands[0].english_description

    @property
    def commands(self) -> tuple[Command, ...]:
        """The steps this compound runs, in order — read-only.

        Exposed for callers that must recognise a step by what it CONTAINS
        (``command_is``): a bed edit that also re-linked plants is one
        ``CompoundCommand`` whose first step is still the resize/rotate.
        """
        return self._commands

    def execute(self) -> None:
        done: list[Command] = []
        try:
            for command in self._commands:
                command.execute()
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.undo()
            raise

    def undo(self) -> None:
        for command in reversed(self._commands):
            command.undo()


class ZBatchedCompoundCommand(CompoundCommand):
    """A ``CompoundCommand`` whose bed relinks refresh each layer's stacking ONCE, when
    the whole step ends (``_batched_z_refresh``), not once per step.

    For a batch of type changes (round-6 review): twenty beds turned into plain shapes
    re-derived the layer's z twenty times. Only z, which is derived, waits.
    """

    def __init__(
        self,
        scene: QGraphicsScene | None,
        commands: Sequence[Command],
        description: str | None = None,
    ) -> None:
        super().__init__(commands, description)
        self._scene = scene

    def execute(self) -> None:
        with _batched_z_refresh(self._scene) if self._scene is not None else nullcontext():
            super().execute()

    def undo(self) -> None:
        with _batched_z_refresh(self._scene) if self._scene is not None else nullcontext():
            super().undo()


class ChangePropertyCommand(Command):
    """Command for changing a property on an item.

    A roof-style edit (``maintain_ridge=True``, #1327) also owns the building's
    linked ``ROOF_RIDGE``: a legacy flat building carries no ridge, so changing it to
    a non-flat style materialises the editable ridge in this same undo step, undo
    removes it again, and redo restores the same ridge object (never a rebuilt one).
    A building that already has a live ridge keeps it untouched, including a
    hand-dragged one.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        property_name: str,
        old_value,
        new_value,
        apply_func: Callable[[Any, Any], None] | None = None,
        *,
        maintain_ridge: bool = False,
    ) -> None:
        """Initialize the change property command.

        Args:
            item: The item to modify
            property_name: Name of the property being changed
            old_value: The previous value
            new_value: The new value
            apply_func: Optional function to apply the change (takes item and value)
            maintain_ridge: Materialise/remove the linked roof ridge with a roof-style
                change (#1327)
        """
        self._item = item
        self._property_name = property_name
        self._old_value = old_value
        self._new_value = new_value
        self._apply_func = apply_func
        self._maintain_ridge = maintain_ridge
        self._created_ridge: QGraphicsItem | None = None
        self._ridge_constraints: list[Command] = []
        metadata = getattr(item, "metadata", None)
        self._old_ridge_id = (
            metadata.get("ridge_item_id") if isinstance(metadata, dict) else None
        )

    @property
    def item(self) -> QGraphicsItem:
        """The one item this command writes (``changed_item_ids`` of a #816 tool)."""
        return self._item

    @property
    def description(self) -> str:
        """Human-readable description.

        The property fragment is itself translated under the "Commands" context
        (registered in scripts/fill_translations.py) so the whole label localizes
        — e.g. "Textinhalt ändern" rather than the half-English "text content
        ändern". An unregistered fragment falls through to its English source.
        """
        prop = QCoreApplication.translate("Commands", self._property_name)
        return QCoreApplication.translate("Commands", "Change {property}").format(
            property=prop
        )

    def _link_ridge(self, ridge: QGraphicsItem) -> None:
        """Name the linked ridge on the item in both directions."""
        metadata = getattr(self._item, "metadata", None)
        ridge_metadata = getattr(ridge, "metadata", None)
        ridge_id = getattr(ridge, "item_id", None)
        owner_id = getattr(self._item, "item_id", None)
        if isinstance(metadata, dict) and ridge_id is not None:
            metadata["ridge_item_id"] = str(ridge_id)
        if isinstance(ridge_metadata, dict) and owner_id is not None:
            ridge_metadata["owner_polygon_id"] = str(owner_id)

    def _restore_old_ridge_link(self) -> None:
        """Restore the exact pre-command ``ridge_item_id`` (or its absence)."""
        metadata = getattr(self._item, "metadata", None)
        if not isinstance(metadata, dict):
            return
        if self._old_ridge_id:
            metadata["ridge_item_id"] = str(self._old_ridge_id)
        else:
            metadata.pop("ridge_item_id", None)

    def _sync_linked_ridge(self) -> None:
        """Materialise the editable ridge a non-flat roof style needs (#1327)."""
        from open_garden_planner.core.roof_style import FLAT, effective_roof_style
        from open_garden_planner.ui.canvas import roof_ridge_link

        metadata = getattr(self._item, "metadata", None)
        kind = getattr(getattr(self._item, "object_type", None), "name", None)
        if not isinstance(metadata, dict):
            return
        style = effective_roof_style(kind, metadata, has_live_ridge=False)
        if style is None or style == FLAT:
            return
        if roof_ridge_link.linked_ridge(self._item) is not None:
            return  # an existing ridge (possibly hand-dragged) stays as it is
        ridge = self._created_ridge
        if ridge is None:
            ridge = roof_ridge_link.build_linked_ridge(
                self._item, getattr(self._item, "layer_id", None)
            )
            if ridge is None:
                return
            self._created_ridge = ridge
        else:
            # Redo: put the link back; the constraints follow once the ridge is
            # in its scene again (as in ChangeObjectTypeCommand).
            self._link_ridge(ridge)
        scene = self._item.scene()
        if ridge.scene() is None and scene is not None:
            scene.addItem(ridge)
        if self._created_ridge is ridge and self._ridge_constraints:
            _restore_constraints(self._ridge_constraints)
        roof_ridge_link.apply_ridge_look(self._item, ridge)
        roof_ridge_link.invalidate_ridge_owner(self._item)

    def _undo_linked_ridge(self) -> None:
        """Remove the ridge this command materialised and restore the old link."""
        from open_garden_planner.ui.canvas.roof_ridge_link import invalidate_ridge_owner

        if self._created_ridge is None:
            return
        scene = self._created_ridge.scene()
        if scene is not None:
            _capture_and_remove_constraints(scene, self._created_ridge, self._ridge_constraints)
            scene.removeItem(self._created_ridge)
        self._restore_old_ridge_link()
        invalidate_ridge_owner(self._item)

    def execute(self) -> None:
        """Apply the new value."""
        if self._apply_func:
            self._apply_func(self._item, self._new_value)
        elif hasattr(self._item, self._property_name):
            setattr(self._item, self._property_name, self._new_value)
        if self._maintain_ridge:
            self._sync_linked_ridge()

    def undo(self) -> None:
        """Restore the old value."""
        if self._apply_func:
            self._apply_func(self._item, self._old_value)
        elif hasattr(self._item, self._property_name):
            setattr(self._item, self._property_name, self._old_value)
        if self._maintain_ridge:
            self._undo_linked_ridge()


def _capture_and_remove_constraints(
    scene: QGraphicsScene | None,
    item: QGraphicsItem | None,
    cache: list[Command],
) -> None:
    """Remove a derived item's constraints and remember the exact commands.

    A ROOF_RIDGE is constrainable like any polyline. When another command
    removes it (type change, trim) or the agent deletes it, leaving its graph
    anchors behind writes a dead UUID into the plan. On a redo the captured
    commands are re-executed; undo restores them in reverse.
    """
    if cache:
        for command in cache:
            command.execute()
        return
    graph = getattr(scene, "constraint_graph", None)
    if graph is None or item is None:
        return
    item_id = getattr(item, "item_id", None)
    if item_id is None:
        return
    for constraint in graph.get_item_constraints(item_id):
        cache.append(RemoveConstraintCommand(graph, constraint))
    for command in cache:
        command.execute()


def _restore_constraints(commands: list[Command]) -> None:
    for command in reversed(commands):
        command.undo()


class ChangeObjectTypeCommand(Command):
    """Change an item's type/style and keep a linked roof ridge in step (#690, #768).

    A ridge-bearing building's ``ROOF_RIDGE`` is derived geometry (ADR-046): the
    polygon tool creates it on draw, and this command creates it when a shape
    *becomes* a HOUSE or GREENHOUSE (a rectangle converted from the Properties
    panel or Change Type), so the canvas shows the same ridge either way.
    Converting away from a ridge-bearing type takes the ridge with it, and both
    halves are one undo step with the type change. A GREENHOUSE's ridge wears the
    aluminium finish and a HOUSE's the brown one (``apply_ridge_look``).

    The ridge is built once, on the first execute that needs one, and re-added
    on redo — never rebuilt — so its UUID and the metadata links on both sides
    stay stable through undo/redo.
    """

    def __init__(
        self,
        scene: QGraphicsScene | None,
        item: QGraphicsItem,
        old_state: dict[str, Any],
        new_state: dict[str, Any],
        apply_func: Callable[[Any, Any], None],
    ) -> None:
        # ``None`` is a unit-test item with no scene: the type change still
        # applies, and a ridge keeps the item's metadata links but has nowhere
        # to be shown until the item joins a scene.
        self._scene = scene
        self._item = item
        self._old_state = dict(old_state)
        self._new_state = dict(new_state)
        self._apply_func = apply_func
        self._created_ridge: QGraphicsItem | None = None
        self._removed_ridge: QGraphicsItem | None = None
        # Constraints anchored to a removed ridge are part of this undo step.
        self._ridge_constraints: list[Command] = []
        # A manually dragged ridge must survive type changes on undo (senior
        # review SR-004): snapshot the pre-command points on the first execute.
        self._ridge_geometry_before: (
            tuple[QGraphicsItem, list[QPointF]] | None
        ) = None
        self._ridge_geometry_captured = False
        # The item's link BEFORE the command ran. Qt-level scene membership
        # alone is not enough: a save/3D read follows the metadata key, so undo
        # must restore the link itself (review P0 of this package).
        metadata = getattr(item, "metadata", None)
        self._old_ridge_id = (
            metadata.get("ridge_item_id") if isinstance(metadata, dict) else None
        )
        # Bed membership rides in the same undo step (round-5 review): a bed turned
        # into a plain shape lets its plants go (or hands them to a real bed around
        # them), and a shape turned into a bed takes the plants standing in it, as a
        # bed drawn around them does (#443). Built on the first execute, before the
        # type changes, so its "before" and child order are the pre-command state.
        self._membership: BedMembershipChange | None = None
        self._membership_built = False

    def _membership_change(self) -> BedMembershipChange | None:
        """The links this change re-decides, or None: only a change that makes the item
        a plant-parent or stops it being one (round-6 review: a bed-to-bed change such
        as RAISED_BED to GARDEN_BED must not touch a deliberate link).

        Bed to shape: the plants linked to the item. Shape to bed: the plants whose
        link point it holds (``CanvasScene.plants_standing_in``). Never every plant of
        the plan, so a type change costs what its own plants cost.
        """
        from open_garden_planner.core.object_types import is_plant_parent_type

        scene = self._item.scene() or self._scene
        item_id = getattr(self._item, "item_id", None)
        if scene is None or item_id is None:
            return None
        was_parent = is_plant_parent_type(self._old_state.get("object_type"))
        if was_parent == is_plant_parent_type(self._new_state.get("object_type")):
            return None
        if was_parent:
            plants = [p for p in scene_plants(scene) if p.parent_bed_id == item_id]  # type: ignore[attr-defined]
        else:
            standing = getattr(scene, "plants_standing_in", None)
            plants = list(standing(self._item)) if callable(standing) else []
        if not plants:
            return None
        # Shape to bed: the new bed may take a plant standing in it (where the smallest
        # rule says so), and nothing else changes, as when a bed is drawn there.
        return BedMembershipChange(
            scene, plants, allowed_targets=None if was_parent else {item_id}
        )

    @property
    def item(self) -> QGraphicsItem:
        """The one item this command writes (``changed_item_ids`` of a #816 tool)."""
        return self._item

    @property
    def relinked_plants(self) -> list[QGraphicsItem]:
        """The plants whose bed link this command's membership step changed (#1135).

        Empty before the first execute and after an undo; a redo replaces the list.
        """
        return list(self._membership.relinked) if self._membership is not None else []

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Change type")

    def _new_is_ridge_bearing(self) -> bool:
        from open_garden_planner.core.object_types import is_ridge_bearing_type

        return is_ridge_bearing_type(getattr(self._item, "object_type", None))

    def _link(self, ridge: QGraphicsItem | None) -> None:
        """Name (or unname) the linked ridge on the item — both directions."""
        if not isinstance(getattr(self._item, "metadata", None), dict):
            return
        if ridge is None:
            self._item.metadata.pop("ridge_item_id", None)  # type: ignore[attr-defined]
            return
        self._item.set_metadata("ridge_item_id", str(ridge.item_id))  # type: ignore[attr-defined]
        ridge.set_metadata("owner_polygon_id", str(self._item.item_id))  # type: ignore[attr-defined]

    def _restore_old_link(self) -> None:
        """Restore the exact pre-command ``ridge_item_id`` (or its absence).

        A legacy non-HOUSE shape can still name a ridge (the old type-change
        command removed neither the item nor the key). Undo must keep that
        one-sided link exactly as it found it; clearing it leaves the ridge
        visible but unowned and redo then builds a second one (round-7 review P2).
        """
        if self._old_ridge_id and isinstance(
            getattr(self._item, "metadata", None), dict
        ):
            self._item.set_metadata("ridge_item_id", str(self._old_ridge_id))  # type: ignore[attr-defined]
            return
        self._link(None)

    def _capture_ridge_geometry(self, ridge: QGraphicsItem | None) -> None:
        """Remember the linked ridge's points before the first type change."""
        if self._ridge_geometry_captured:
            return
        self._ridge_geometry_captured = True
        if ridge is None:
            return
        points = getattr(ridge, "points", None)
        if isinstance(points, list) and len(points) >= 2:
            self._ridge_geometry_before = (
                ridge,
                [QPointF(point) for point in points],
            )

    def _restore_ridge_geometry(
        self, ridge: QGraphicsItem | None, roof_ridge_link: Any
    ) -> bool:
        """Put the snapshotted pre-command ridge points back verbatim."""
        snapshot = self._ridge_geometry_before
        if snapshot is None or ridge is None or snapshot[0] is not ridge:
            return False
        return bool(roof_ridge_link.restore_ridge_points(ridge, snapshot[1]))

    def execute(self) -> None:
        if not self._membership_built:
            self._membership_built = True
            self._membership = self._membership_change()
        self._execute_type()
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        self._undo_type()
        if self._membership is not None:
            self._membership.restore()

    def _execute_type(self) -> None:
        from open_garden_planner.ui.canvas.roof_ridge_link import (
            build_linked_ridge,
            linked_ridge,
            refresh_ridge_after_type_change,
        )

        scene = self._item.scene() or self._scene
        self._capture_ridge_geometry(linked_ridge(self._item))
        was_ridge_bearing = self._new_is_ridge_bearing()
        self._apply_func(self._item, self._new_state)
        if self._new_is_ridge_bearing():
            ridge = linked_ridge(self._item) or self._created_ridge
            if ridge is None:
                self._created_ridge = build_linked_ridge(
                    self._item, getattr(self._item, "layer_id", None)
                )
                ridge = self._created_ridge
            if ridge is not None:
                self._link(ridge)
                if ridge.scene() is None and scene is not None:
                    scene.addItem(ridge)
                # A ridge kept across a type change must follow the new kind's
                # finish and rule (a rectangle TOOL_SHED's sprite ridge differs from
                # a garage's long axis; an irregular garage differs from a house).
                refresh_ridge_after_type_change(self._item, ridge)
            return
        if was_ridge_bearing:
            ridge = linked_ridge(self._item) or self._created_ridge or self._removed_ridge
            # Clear the link even when the named ridge is gone: a dangling id
            # would keep the scene treating this item as a ridge owner (PF-PER-25).
            self._link(None)
            if ridge is not None:
                self._removed_ridge = ridge
                if ridge.scene() is not None:
                    scene = ridge.scene()
                    if scene is not None:
                        _capture_and_remove_constraints(
                            scene, ridge, self._ridge_constraints
                        )
                        scene.removeItem(ridge)
        else:
            # A shape that was never a HOUSE must not keep a stale link (a
            # leftover key makes the scene treat it as a ridge owner).
            self._link(None)

    def _undo_type(self) -> None:
        from open_garden_planner.core.object_types import is_ridge_bearing_type
        from open_garden_planner.ui.canvas import roof_ridge_link

        scene = self._item.scene() or self._scene
        old_is_ridge_bearing = is_ridge_bearing_type(self._old_state.get("object_type"))
        self._apply_func(self._item, self._old_state)
        if not old_is_ridge_bearing:
            if self._created_ridge is not None and self._created_ridge.scene() is not None:
                created_scene = self._created_ridge.scene()
                if created_scene is not None:
                    created_scene.removeItem(self._created_ridge)
            self._restore_old_link()
            return
        if self._removed_ridge is not None:
            # The pre-command ridge-bearing item owned a ridge and execute removed it.
            if self._removed_ridge.scene() is None and scene is not None:
                scene.addItem(self._removed_ridge)
            self._link(self._removed_ridge)
            roof_ridge_link.apply_ridge_look(self._item, self._removed_ridge)
            if not self._restore_ridge_geometry(
                self._removed_ridge, roof_ridge_link
            ):
                roof_ridge_link.update_linked_ridge(self._item, self._removed_ridge)
            _restore_constraints(self._ridge_constraints)
            return
        if self._created_ridge is not None:
            # The pre-command HOUSE had NO ridge; execute created one because a
            # same-type Change Type (or the multi-selection variant) still ran.
            # Undo must remove it again or the scene gains geometry the user
            # did not have before (round-6 review P2).
            created_scene = self._created_ridge.scene()
            if created_scene is not None:
                created_scene.removeItem(self._created_ridge)
        # A HOUSE whose link predates this command: restore exactly that key.
        self._restore_old_link()
        if self._created_ridge is None:
            # Switching between ridge-bearing kinds puts the restored kind's
            # finish back; the ridge geometry returns to the exact pre-command
            # points (a manually dragged ridge is not re-derived away, SR-004).
            ridge = roof_ridge_link.linked_ridge(self._item)
            if ridge is not None:
                roof_ridge_link.apply_ridge_look(self._item, ridge)
                if not self._restore_ridge_geometry(ridge, roof_ridge_link):
                    roof_ridge_link.update_linked_ridge(self._item, ridge)
            else:
                roof_ridge_link.refresh_ridge_after_type_change(self._item)


class ApplySpeciesCommand(Command):
    """Command for assigning a database species to an existing plant item.

    Captures the ``metadata['plant_species']`` dict, the user's
    ``spacing_radius_cm`` override, and the drawn footprint radius so assigning a
    species is a single, undoable step. When the user opts to apply database
    values the footprint is resized so its diameter equals the species'
    ``max_spread_cm`` and the spacing override is cleared; execute/undo restore
    all three and force a repaint. See issue #213.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        old_species: dict[str, Any] | None,
        new_species: dict[str, Any] | None,
        old_spacing_override: float | None,
        new_spacing_override: float | None,
        old_radius: float | None = None,
        new_radius: float | None = None,
        *,
        old_species_name: str,
        new_species_name: str,
        old_geometry: dict[str, Any] | None = None,
        apply_geometry: Callable[[QGraphicsItem, dict[str, Any]], None] | None = None,
    ) -> None:
        """Initialize the apply-species command.

        ``old_geometry`` / ``apply_geometry``: the footprint's exact geometry before the
        command and the function that writes such a geometry back (the canonical
        ``capture_rect_like_geometry`` / ``apply_rect_like_geometry``); with both, undo of
        a resizing assignment restores the footprint exactly (#825).

        Args:
            item: The plant item to modify (must expose ``metadata`` and
                ``spacing_radius_cm``).
            old_species: Previous ``metadata['plant_species']`` dict (or None).
            new_species: Species dict to assign.
            old_spacing_override: Previous ``spacing_radius_cm`` value.
            new_spacing_override: ``spacing_radius_cm`` value after applying.
            old_radius: Previous footprint radius (cm), or None to leave the
                footprint untouched.
            new_radius: Footprint radius (cm) after applying, or None to leave
                the footprint untouched.
            old_species_name: The item's own species STRING before the
                assignment — what the sprite resolver reads (#445) — and
                new_species_name the string after it. **Required, keyword-only:**
                a command that carries a species but no name would assign the
                data and leave the plant drawn as it was, which is the very
                defect #445 is about.
        """
        self._item = item
        # Defensive copies so later mutations of the source dicts can't alias
        # the undo state. Catalogue-only region metadata never enters a
        # placed plant's snapshot (#1250, ADR-091).
        self._old_species = deepcopy(old_species)
        self._new_species = deepcopy(new_species)
        if isinstance(self._new_species, dict):
            # Catalogue-only region metadata never enters a placed-plant snapshot (#1250).
            self._new_species.pop("regions", None)
        self._old_spacing_override = old_spacing_override
        self._new_spacing_override = new_spacing_override
        self._old_radius = old_radius
        self._new_radius = new_radius
        self._old_species_name = old_species_name
        self._new_species_name = new_species_name
        # The footprint's exact geometry before the command (rect AND pos) and how to
        # write it back, from the builder (``build_species_command``): undo restores it,
        # so a plant drawn with its rect away from its origin (the circle tool draws it
        # that way) is not left in the centred form ``set_radius_centered`` produces.
        # The plant looked the same either way, but its stored pose differed after an
        # undo (#825: an agent's trial must restore the plan exactly).
        self._old_geometry = old_geometry if self.resizes_footprint else None
        self._apply_geometry = apply_geometry

    @property
    def resizes_footprint(self) -> bool:
        """Whether running the command changes the plant's drawn footprint radius (a
        geometry change: the agent's set_species then follows the resize rules, #825)."""
        return self._new_radius is not None and (
            self._old_radius is None or abs(self._new_radius - self._old_radius) > 1e-9
        )

    def changes_anything(self) -> bool:
        """Whether running the command would change the plant: its species record, its
        spacing override, its footprint or its species name (re-applying
        the same record still resets a resized footprint)."""
        radius_changes = self.resizes_footprint
        return bool(
            self._old_species != self._new_species
            or self._old_spacing_override != self._new_spacing_override
            or radius_changes
            or self._old_species_name != self._new_species_name
        )

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Apply species data")

    def _apply(
        self,
        species: dict[str, Any] | None,
        spacing_override: float | None,
        radius: float | None,
        species_name: str,
    ) -> None:
        # ``metadata`` is a read-only property returning the item's live dict, so
        # mutate it in place (a plant item always has one; a non-plant item would
        # — correctly — raise rather than silently no-op).
        prepare = getattr(self._item, "prepareGeometryChange", None)
        if callable(prepare):
            prepare()
        metadata = self._item.metadata  # type: ignore[attr-defined]
        if species is None:
            metadata.pop("plant_species", None)
        else:
            metadata["plant_species"] = dict(species)
        # The item's own species STRING is what the sprite resolver reads, so
        # the assignment has to write it too (#445): without it the plant keeps
        # the sprite it was drawn with, in 2D and in 3D alike. The setter
        # triggers prepareGeometryChange()/update(); set it last so the
        # spacing circle repaints with the new metadata in place.
        if hasattr(self._item, "plant_species"):
            # The assignment, not setattr: mypy narrows the item after the
            # hasattr above, so the setter is reached without an ignore, and the
            # setter is what repaints the item. A non-plant has no such
            # attribute, and must not grow one.
            self._item.plant_species = species_name
        self._item.spacing_radius_cm = spacing_override  # type: ignore[attr-defined]
        # Resize the drawn footprint so it reflects the species' real size
        # (no-op when radius is None or unchanged).
        if radius is not None and hasattr(self._item, "set_radius_centered"):
            self._item.set_radius_centered(radius)
        refresh = getattr(self._item, "refresh_growth_visuals", None)
        if callable(refresh):
            refresh()

    def execute(self) -> None:
        """Apply the new species + spacing override + footprint radius."""
        self._apply(self._new_species, self._new_spacing_override, self._new_radius,
                    self._new_species_name)

    def undo(self) -> None:
        """Restore the previous species + spacing override + footprint, exactly."""
        self._apply(self._old_species, self._old_spacing_override, self._old_radius,
                    self._old_species_name)
        if self._old_geometry is not None and self._apply_geometry is not None:
            self._apply_geometry(self._item, self._old_geometry)


class ResizeItemCommand(Command):
    """Command for resizing an item.

    Optionally includes partner_resizes for equal-constraint partners so that
    both the primary item and its EQUAL-constrained partners are undone/redone
    together in a single undo step.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        old_geometry: dict[str, Any],
        new_geometry: dict[str, Any],
        apply_func: Callable[[QGraphicsItem, dict[str, Any]], None],
        partner_resizes: "list[tuple] | None" = None,
    ) -> None:
        """Initialize the resize command.

        Args:
            item: The item being resized
            old_geometry: Dictionary containing old geometry data
            new_geometry: Dictionary containing new geometry data
            apply_func: Function to apply geometry to the item
            partner_resizes: Optional list of (partner_item, old_size, new_size, apply_fn)
                for EQUAL-constrained partners that resize together with this item.
        """
        self._item = item
        self._old_geometry = old_geometry
        self._new_geometry = new_geometry
        self._apply_func = apply_func
        self._partner_resizes: list = partner_resizes or []
        self._membership = _membership_change_for_geometry(
            item.scene(),
            item,
            [
                partner
                for partner, _old_size, _new_size, _apply_fn in self._partner_resizes
            ],
        )

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Resize item")

    def notify_applied(self) -> None:
        """Reconcile bed membership for a resize that was already applied live."""
        if self._membership is not None:
            self._membership.reconcile()

    def execute(self) -> None:
        """Apply the new geometry (and partner new sizes), then the new links."""
        self._apply_func(self._item, self._new_geometry)
        for p_item, _old_size, new_size, p_apply_fn in self._partner_resizes:
            p_apply_fn(p_item, new_size)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Restore the old links, geometry (and partner old sizes)."""
        if self._membership is not None:
            self._membership.restore()
        self._apply_func(self._item, self._old_geometry)
        for p_item, old_size, _new_size, p_apply_fn in self._partner_resizes:
            p_apply_fn(p_item, old_size)


class RotateItemCommand(Command):
    """Command for rotating an item, with any partner corrections it caused.

    Issue #485: a rotation gesture can change the scene position of an anchor
    (a corner of a rotated rectangle moves). For a DISTANCE constraint the
    partner must follow, and every follow-up correction must be part of the
    SAME undo entry, or undoing the gesture leaves the relation broken and a
    later nudge's undo resurrects the violation. ``partner_moves`` records each
    affected item's pre-gesture and post-gesture position, so execute/redo and
    undo replay the angle and the corrections atomically.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        old_angle: float,
        new_angle: float,
        apply_func: Callable[[QGraphicsItem, float], None],
        partner_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] | None = None,
        partner_vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]] | None" = None,
        followers: "list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] | None" = None,
        partner_rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] | None" = None,
    ) -> None:
        """Initialize the rotate command.

        Args:
            item: The item being rotated
            old_angle: Previous rotation angle in degrees
            new_angle: New rotation angle in degrees
            apply_func: Function to apply rotation to the item
            partner_moves: Items the solver corrected, as
                ``(item, position_before, position_after)`` — recorded, not
                recomputed, so undo restores the exact pre-gesture geometry.
            partner_vertex_moves: Deformable partners' corrected vertices, as
                ``(item, vertex_index, local_before, local_after)`` — the solver's
                vertex-level corrections, recorded the same way.
            followers: Items carried by a group turn (a bed's top-level linked
                plants), as ``(item, position_before, position_after,
                angle_before, angle_after)``. They are part of the same undo step.
            partner_rotations: Rigid partners the solver turned during the
                gesture, as ``(item, old_angle, new_angle, apply_fn)`` (#1317).
        """
        self._item = item
        self._old_angle = old_angle
        self._new_angle = new_angle
        self._apply_func = apply_func
        self._partner_rotations: list[
            tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]
        ] = [
            (rotated_item, float(old), float(new), apply_fn)
            for rotated_item, old, new, apply_fn in (partner_rotations or [])
        ]
        self._partner_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = [
            (moved_item, QPointF(before), QPointF(after))
            for moved_item, before, after in (partner_moves or [])
        ]
        self._partner_vertex_moves: list[
            tuple[QGraphicsItem, int, QPointF, QPointF]
        ] = [
            (moved_item, index, QPointF(before), QPointF(after))
            for moved_item, index, before, after in (partner_vertex_moves or [])
        ]
        self._followers: list[
            tuple[QGraphicsItem, QPointF, QPointF, float, float]
        ] = [
            (follow_item, QPointF(before), QPointF(after), old, new)
            for follow_item, before, after, old, new in (followers or [])
        ]
        #: A group's optional pivot, both sides of the gesture (#1022 review).
        self._pivot_before: tuple[bool, QPointF] | None = None
        self._pivot_after: tuple[bool, QPointF] | None = None
        pivot_change = getattr(item, "rotation_pivot_change", None)
        if callable(pivot_change):
            change = pivot_change()
            if change is not None:
                self._pivot_before, self._pivot_after = change
        self._membership = _membership_change_for_geometry(
            item.scene(),
            item,
            [moved_item for moved_item, _before, _after in self._partner_moves]
            + [
                moved_item
                for moved_item, _index, _before, _after in self._partner_vertex_moves
            ]
            + [rotated_item for rotated_item, _old, _new, _fn in self._partner_rotations],
        )
        from open_garden_planner.ui.canvas.items.group_item import (
            GroupItem,
            selection_tree,
        )

        if isinstance(item, GroupItem) and not (
            self._partner_moves or self._partner_vertex_moves or self._partner_rotations
        ):
            # A group's own members are not the group item itself: a Plant Grid
            # group moved out of a bed must re-decide its plants' links. A plant
            # that turns WITH its own bed keeps the link instead: the two moved
            # rigidly, so the smallest-bed rule must not transfer it to a
            # stationary bed the turn happens to carry it over (#1022 review).
            # A grouped bed's top-level linked plants are carried as followers
            # and are deliberately not in this list.
            scene = item.scene()
            moving_ids = {
                member_id
                for member in selection_tree([item])
                if (member_id := getattr(member, "item_id", None)) is not None
            }
            plants = [
                plant
                for plant in plants_in_items([item])
                if getattr(plant, "parent_bed_id", None) not in moving_ids
            ]
            self._membership = (
                BedMembershipChange(scene, plants) if plants and scene is not None else None
            )

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Rotate item")

    def notify_applied(self) -> None:
        """Reconcile bed membership for a rotation that was already applied live."""
        if self._membership is not None:
            self._membership.reconcile()

    def _restore_pivot(self, state: tuple[bool, QPointF] | None) -> None:
        if state is None:
            return
        restore = getattr(self._item, "restore_rotation_pivot", None)
        if callable(restore):
            restore(state)

    def _capture_pivot_after(self) -> None:
        """Record the pivot the first execution chose (the agent path)."""
        change = getattr(self._item, "rotation_pivot_change", None)
        if callable(change):
            states = change()
            if states is not None:
                self._pivot_after = states[1]

    def execute(self) -> None:
        """Apply the new rotation, every partner correction and the new links."""
        self._restore_pivot(self._pivot_after)
        self._apply_func(self._item, self._new_angle)
        if self._pivot_after is None:
            self._capture_pivot_after()
        for moved_item, _before, after in self._partner_moves:
            moved_item.setPos(after)
        for moved_item, index, _before, after in self._partner_vertex_moves:
            if hasattr(moved_item, "_move_vertex_to"):
                moved_item._move_vertex_to(index, after)
        for rotated_item, _old, new, apply_fn in self._partner_rotations:
            apply_fn(rotated_item, new)
        if not getattr(self._item, "_rotation_plan_active", False):
            # On the first agent execution the live plan already placed its
            # followers; re-applying the recorded poses would be a second
            # implementation of the same transform (#1022 review).
            for follow_item, _before, after, _old, new in self._followers:
                if hasattr(follow_item, "_apply_rotation"):
                    follow_item._apply_rotation(new)
                follow_item.setPos(after)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Restore the old rotation, every partner's pre-gesture position and links."""
        if self._membership is not None:
            self._membership.restore()
        for moved_item, index, before, _after in reversed(self._partner_vertex_moves):
            if hasattr(moved_item, "_move_vertex_to"):
                moved_item._move_vertex_to(index, before)
        for moved_item, before, _after in reversed(self._partner_moves):
            moved_item.setPos(before)
        for rotated_item, old, _new, apply_fn in reversed(self._partner_rotations):
            apply_fn(rotated_item, old)
        self._apply_func(self._item, self._old_angle)
        for follow_item, before, _after, old, _new in reversed(self._followers):
            if hasattr(follow_item, "_apply_rotation"):
                follow_item._apply_rotation(old)
            follow_item.setPos(before)
        self._restore_pivot(self._pivot_before)


class PlantSpeciesEditCommand(Command):
    """One committed Plant Details species edit as a single undo step (#559, #1168).

    Captures the ``metadata['plant_species']`` dict, the item's species STRING (what the
    sprite resolver paints from), the user's ``spacing_radius_cm`` override, and the drawn
    footprint radius so a species-field edit — including a Max Spread change that resizes
    the footprint (#558) — undoes/redoes together. Library writes
    (``update_plant``/``add_plant``) are explicitly NOT part of undo: they
    are shared-library side effects, documented in the panel.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        old_species: dict[str, Any] | None,
        new_species: dict[str, Any] | None,
        old_radius: float | None = None,
        new_radius: float | None = None,
        old_spacing_override: float | None = None,
        new_spacing_override: float | None = None,
        *,
        old_name: str | None = None,
        new_name: str | None = None,
    ) -> None:
        self._item = item
        self._old_species = deepcopy(old_species)
        self._new_species = deepcopy(new_species)
        if isinstance(self._new_species, dict):
            self._new_species.pop("regions", None)
        self._old_radius = old_radius
        self._new_radius = new_radius
        self._old_spacing_override = old_spacing_override
        self._new_spacing_override = new_spacing_override
        # ``None`` keeps the item's string untouched (an old caller that edits only the
        # record, e.g. the pre-#1168 unit test); applying a library record passes both.
        self._old_name = old_name
        self._new_name = new_name

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Edit plant details")

    def _apply(
        self,
        species: dict[str, Any] | None,
        radius: float | None,
        spacing_override: float | None,
        name: str | None,
    ) -> None:
        prepare = getattr(self._item, "prepareGeometryChange", None)
        if callable(prepare):
            prepare()
        if radius is not None:
            self._item.set_radius_centered(radius)  # type: ignore[attr-defined]
        metadata = self._item.metadata  # type: ignore[attr-defined]
        if species is None:
            metadata.pop("plant_species", None)
        else:
            metadata["plant_species"] = deepcopy(species)
        if name is not None and hasattr(self._item, "plant_species"):
            # The species STRING is what the 2D and 3D renderers resolve (#445, #1168).
            cast(Any, self._item).plant_species = name
        if hasattr(self._item, "spacing_radius_cm"):
            self._item.spacing_radius_cm = spacing_override
        with suppress(Exception):
            refresh = getattr(self._item, "refresh_growth_visuals", None)
            if callable(refresh):
                refresh()
            elif hasattr(self._item, "update"):
                self._item.update()

    def execute(self) -> None:
        """Apply the new species dict, name and footprint radius."""
        self._apply(
            self._new_species, self._new_radius, self._new_spacing_override, self._new_name
        )

    def undo(self) -> None:
        """Restore the old species dict, name and footprint radius."""
        self._apply(
            self._old_species, self._old_radius, self._old_spacing_override, self._old_name
        )

    def merge_from(self, edit: "PlantSpeciesEditCommand") -> None:
        """Apply the next tick while preserving this gesture's original snapshot.

        A tick that leaves geometry alone (``new_radius`` is ``None``: a cleared
        max_spread, an override, a measured spread) must not erase the radius the
        gesture last applied, or a redo would restore the cleared record with a stale
        footprint (#1168).
        """
        if edit._item is not self._item:
            raise ValueError("Cannot merge edits to different plants")
        edit.execute()
        self._new_species = deepcopy(edit._new_species)
        if edit._new_radius is not None:
            self._new_radius = edit._new_radius
        self._new_spacing_override = edit._new_spacing_override
        self._new_name = edit._new_name


class PlantInstanceEditCommand(Command):
    """One committed Plant Details instance edit as a single undo step (#559).

    Captures the ``metadata['plant_instance']`` dict. Geometry- and
    timeline-affecting keys (``_GEOMETRY_KEYS``) trigger
    ``prepareGeometryChange`` and visual/timeline refreshes so the scene index
    does not keep a stale rect or annotation while pure text edits (e.g. notes)
    skip geometry refreshes.

    ``old_instance`` is ``None`` when the plant had no ``plant_instance`` key: the
    undo then removes the key again, so a save after the undo is the save before
    the edit (#816). ``old_null``: the key held ``null`` (a hand-edited or legacy
    file; a reload keeps it), which the undo writes back.
    """

    _GEOMETRY_KEYS = frozenset(
        {
            "current_spread_cm",
            "current_diameter_cm",
            "current_height_cm",
            "planting_date",
            "removal_date",
            "target_spread_cm",
            "target_height_cm",
            "size_observations",
        }
    )

    def __init__(
        self,
        item: QGraphicsItem,
        old_instance: dict[str, Any] | None,
        new_instance: dict[str, Any],
        *,
        old_null: bool = False,
    ) -> None:
        self._item = item
        self._old_instance = deepcopy(old_instance)
        self._new_instance = deepcopy(new_instance)
        self._old_null = old_null and old_instance is None

    @property
    def item(self) -> QGraphicsItem:
        """The one item this command writes (``changed_item_ids`` of a #816 tool)."""
        return self._item

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Edit plant details")

    def _affects_geometry(self) -> bool:
        old = self._old_instance or {}
        new = self._new_instance or {}
        return any(old.get(k) != new.get(k) for k in self._GEOMETRY_KEYS)

    def _apply(self, instance: dict[str, Any] | None) -> None:
        metadata = self._item.metadata  # type: ignore[attr-defined]
        geo_changed = self._affects_geometry()
        if geo_changed:
            prepare = getattr(self._item, "prepareGeometryChange", None)
            if callable(prepare):
                prepare()
        if instance is None and self._old_null:
            metadata["plant_instance"] = None
        elif instance is None:
            metadata.pop("plant_instance", None)
        else:
            metadata["plant_instance"] = deepcopy(instance)
        if geo_changed:
            scene_getter = getattr(self._item, "scene", None)
            scene = scene_getter() if callable(scene_getter) else None
            if scene is not None:
                refresh_timeline = getattr(scene, "refresh_timeline", None)
                if callable(refresh_timeline):
                    refresh_timeline()
            refresh = getattr(self._item, "refresh_growth_visuals", None)
            if callable(refresh):
                refresh()
                return
        update = getattr(self._item, "update", None)
        if callable(update):
            update()

    def execute(self) -> None:
        """Apply the new instance dict."""
        self._apply(self._new_instance)

    def undo(self) -> None:
        """Restore the old instance dict."""
        self._apply(self._old_instance)

    def merge_from(self, edit: "PlantInstanceEditCommand") -> None:
        """Apply a tick without replacing the gesture's original snapshot."""
        self.absorb_applied(edit)
        edit.execute()

    def absorb_applied(self, edit: "PlantInstanceEditCommand") -> None:
        """Take over ``edit``'s result, already applied: one undo step for a gesture.

        ``edit`` was executed (by ``set_plant_details``, #826) right after this
        command; the caller then takes ``edit`` off the stack (``discard``). Writes
        nothing: an undo of this command still restores the gesture's start.
        """
        if edit._item is not self._item:
            raise ValueError("Cannot merge edits to different plants")
        self._new_instance = deepcopy(edit._new_instance)


class MoveVertexCommand(Command):
    """Command for moving a single vertex in a polygon."""

    def __init__(
        self,
        item: QGraphicsItem,
        vertex_index: int,
        old_pos: QPointF,
        new_pos: QPointF,
        apply_func: Callable[[QGraphicsItem, int, QPointF], None],
    ) -> None:
        """Initialize the move vertex command.

        Args:
            item: The polygon item being modified
            vertex_index: Index of the vertex being moved
            old_pos: Previous position of the vertex
            new_pos: New position of the vertex
            apply_func: Function to apply vertex position to the item
        """
        self._item = item
        self._vertex_index = vertex_index
        self._old_pos = old_pos
        self._new_pos = new_pos
        self._apply_func = apply_func

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Move vertex")

    def execute(self) -> None:
        """Apply the new vertex position."""
        self._apply_func(self._item, self._vertex_index, self._new_pos)

    def undo(self) -> None:
        """Restore the old vertex position."""
        self._apply_func(self._item, self._vertex_index, self._old_pos)


class SetCurveGeometryCommand(Command):
    """Reshape a Bezier / Arc curve by restoring a geometry snapshot.

    Used by the curve edit handles (issue #193). A handle drag mutates the
    item's geometry live, so by release the *new* state is already applied;
    this command only needs to (re-)apply it on redo and restore the *old*
    state on undo. ``old_state`` / ``new_state`` are the opaque, comparable
    snapshots returned by the item's ``_capture_geometry()``; the item's
    ``_restore_geometry()`` is the inverse.
    """

    def __init__(
        self,
        item: QGraphicsItem,
        old_state: Any,
        new_state: Any,
    ) -> None:
        self._item = item
        self._old = old_state
        self._new = new_state

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Reshape curve")

    def execute(self) -> None:
        self._item._restore_geometry(self._new)  # type: ignore[attr-defined]

    def undo(self) -> None:
        self._item._restore_geometry(self._old)  # type: ignore[attr-defined]


class AddVertexCommand(Command):
    """Command for adding a vertex to a polygon."""

    def __init__(
        self,
        item: QGraphicsItem,
        vertex_index: int,
        position: QPointF,
        apply_add_func: Callable[[QGraphicsItem, int, QPointF], None],
        apply_remove_func: Callable[[QGraphicsItem, int], None],
        topology: tuple[object, bool, int] | None = None,
    ) -> None:
        """Initialize the add vertex command.

        Args:
            item: The polygon item being modified
            vertex_index: Index where the vertex will be inserted
            position: Position of the new vertex
            apply_add_func: Function to add a vertex to the item
            apply_remove_func: Function to remove a vertex from the item
            topology: ``(before_snapshot, closed, vertex_count_before)`` captured
                before the interactive mutation.  The command owns the
                constraint renumbering so GUI undo, redo and the Agent API share
                one invariant (round-4 review P1); when omitted it captures the
                snapshot itself (the Agent API builds before executing).
        """
        self._item = item
        self._vertex_index = vertex_index
        self._position = position
        self._apply_add_func = apply_add_func
        self._apply_remove_func = apply_remove_func
        self._topology = topology
        self._before: object | None = topology[0] if topology else None

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Add vertex")

    def _graph(self) -> object | None:
        scene = self._item.scene()
        return getattr(scene, "constraint_graph", None)

    def _ensure_topology(self) -> tuple[object, bool, int] | None:
        """The ``(before_snapshot, closed, count)`` this command applies."""
        if self._topology is not None:
            return self._topology
        graph = self._graph()
        item_id = getattr(self._item, "item_id", None)
        if graph is None or item_id is None:
            return None
        from open_garden_planner.ui.canvas.items import PolygonItem

        count = int(self._item._get_vertex_count())  # type: ignore[attr-defined]
        self._topology = (
            graph.capture_topology_state(item_id),  # type: ignore[attr-defined]
            isinstance(self._item, PolygonItem),
            count,
        )
        self._before = self._topology[0]
        return self._topology

    def execute(self) -> None:
        """Add the vertex."""
        # Resolve the pre-mutation state BEFORE the geometry changes: the Agent
        # API builds this command before executing, so this is the only place
        # the old vertex count is still observable (#670 review).
        graph = self._graph()
        topology = self._ensure_topology()
        self._apply_add_func(self._item, self._vertex_index, self._position)
        if graph is not None and topology is not None:
            before, closed, count_before = topology
            del before
            graph.apply_vertex_insert(  # type: ignore[attr-defined]
                self._item.item_id,  # type: ignore[attr-defined]
                self._vertex_index,
                closed=closed,
                vertex_count_before=count_before,
            )

    def undo(self) -> None:
        """Remove the vertex and restore the constraint anchors it renumbered."""
        self._apply_remove_func(self._item, self._vertex_index)
        graph = self._graph()
        self._ensure_topology()
        if graph is not None and self._before is not None:
            graph.restore_topology_state(self._before)  # type: ignore[attr-defined]


class AlignItemsCommand(_MoveItemDeltasCommand):
    """Move items by individual deltas for alignment or distribution."""

    def __init__(
        self,
        item_deltas: list[tuple[QGraphicsItem, QPointF]],
        description_text: str | None = None,
        *,
        english_description: str | None = None,
        delta_frame: Literal["scene", "local"] = "scene",
        exclude_children: set[int] | None = None,
    ) -> None:
        super().__init__(
            list(item_deltas),
            delta_frame=delta_frame,
            exclude_children=exclude_children,
        )
        self._description_text = description_text
        self._english_description = english_description

    @property
    def description(self) -> str:
        if self._description_text is not None:
            return self._description_text
        return QCoreApplication.translate("Commands", "Align items")

    @property
    def english_description(self) -> str:
        if self._english_description is not None:
            return self._english_description
        if self._description_text is not None:
            return self._description_text
        return "Align items"


class DeleteVertexCommand(Command):
    """Command for deleting a vertex from a polygon."""

    def __init__(
        self,
        item: QGraphicsItem,
        vertex_index: int,
        position: QPointF,
        apply_add_func: Callable[[QGraphicsItem, int, QPointF], None],
        apply_remove_func: Callable[[QGraphicsItem, int], None],
        topology: tuple[object, bool, int] | None = None,
    ) -> None:
        """Initialize the delete vertex command.

        Args:
            item: The polygon item being modified
            vertex_index: Index of the vertex to delete
            position: Position of the vertex (for undo)
            apply_add_func: Function to add a vertex to the item (for undo)
            apply_remove_func: Function to remove a vertex from the item
            topology: ``(before_snapshot, closed, vertex_count_before)`` captured
                before the interactive mutation (see ``AddVertexCommand``).
        """
        self._item = item
        self._vertex_index = vertex_index
        self._position = position
        self._apply_add_func = apply_add_func
        self._apply_remove_func = apply_remove_func
        self._topology = topology
        self._before: object | None = topology[0] if topology else None

    @property
    def description(self) -> str:
        """Human-readable description."""
        return QCoreApplication.translate("Commands", "Delete vertex")

    def _graph(self) -> object | None:
        scene = self._item.scene()
        return getattr(scene, "constraint_graph", None)

    def _ensure_topology(self) -> tuple[object, bool, int] | None:
        """The ``(before_snapshot, closed, count)`` this command applies."""
        if self._topology is not None:
            return self._topology
        graph = self._graph()
        item_id = getattr(self._item, "item_id", None)
        if graph is None or item_id is None:
            return None
        from open_garden_planner.ui.canvas.items import PolygonItem

        count = int(self._item._get_vertex_count())  # type: ignore[attr-defined]
        self._topology = (
            graph.capture_topology_state(item_id),  # type: ignore[attr-defined]
            isinstance(self._item, PolygonItem),
            count,
        )
        self._before = self._topology[0]
        return self._topology

    def execute(self) -> None:
        """Remove the vertex."""
        graph = self._graph()
        topology = self._ensure_topology()
        self._apply_remove_func(self._item, self._vertex_index)
        if graph is not None and topology is not None:
            before, closed, count_before = topology
            del before
            graph.apply_vertex_delete(  # type: ignore[attr-defined]
                self._item.item_id,  # type: ignore[attr-defined]
                self._vertex_index,
                closed=closed,
                vertex_count_before=count_before,
            )

    def undo(self) -> None:
        """Restore the vertex and the constraint anchors it renumbered."""
        self._apply_add_func(self._item, self._vertex_index, self._position)
        graph = self._graph()
        self._ensure_topology()
        if graph is not None and self._before is not None:
            graph.restore_topology_state(self._before)  # type: ignore[attr-defined]


class MultiVertexMoveCommand(Command):
    """Undo/redo for one or more vertex moves across one or more items.

    Used to bundle a user-driven vertex drag with automatic constraint
    corrections into a single Ctrl+Z step.
    """

    def __init__(
        self,
        vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]]",
        description: str | None = None,
    ) -> None:
        """Initialize with a list of (item, vertex_index, old_local, new_local) tuples."""
        self._vertex_moves = vertex_moves
        self._desc = description

    @property
    def description(self) -> str:
        if self._desc is not None:
            return self._desc
        return QCoreApplication.translate("Commands", "Move vertex")

    def execute(self) -> None:
        for item, idx, _old, new in self._vertex_moves:
            if hasattr(item, "_move_vertex_to"):
                item._move_vertex_to(idx, new)

    def undo(self) -> None:
        for item, idx, old, _new in reversed(self._vertex_moves):
            if hasattr(item, "_move_vertex_to"):
                item._move_vertex_to(idx, old)


def _capture_bed_child_moves(
    item_moves: "list[tuple[QGraphicsItem, QPointF, QPointF]]",
    *,
    exclude_ids: set[int] | None = None,
) -> "list[tuple[QGraphicsItem, QPointF, QPointF]]":
    """Children a one-shot solver move must carry, as ``(child, before, after)``.

    ``AddConstraintCommand`` / ``EditConstraintDistanceCommand`` move items to
    satisfy a new relation directly (not through ``MoveItemsCommand``); a bed
    among them must take its plants along, or the next reconcile unlinks them
    while the panel still calls them contained (#443 (vi)).
    ``exclude_ids`` holds children already captured with a rotation (their full
    transform includes this translation).
    """
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    excluded = exclude_ids or set()
    moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
    moved_ids = {id(item) for item, _old, _new in item_moves}
    for item, old, new in item_moves:
        scene = item.scene()
        if scene is None:
            continue
        finder = getattr(scene, "find_item_by_id", None)
        if not callable(finder):
            continue
        if not isinstance(item, GardenItemMixin):
            continue
        if not is_plant_parent_type(item.object_type):
            continue
        delta = new - old
        for child_id in item.child_item_ids:
            child = finder(child_id)
            if (
                child is None
                or id(child) in moved_ids
                or id(child) in excluded
                or bed_child_has_constraints(scene, child_id)
            ):
                # The solver already gave this child its own absolute move;
                # adding the bed's delta would move it twice (review round 3).
                continue
            current = child.pos()
            moves.append((child, current, current + delta))
    # A one-shot solver move must also carry the points bound to a moved item
    # or to a child of a moved group (FR-REF-03); they translate exactly, not
    # through the contour projection, so undo returns to the same coordinate.
    from open_garden_planner.core.reference_points import carried_by_moved, carried_delta

    for item, old, new in item_moves:
        scene = item.scene()
        if scene is None:
            continue
        delta = new - old
        for point, _carrier in carried_by_moved(scene, [item]):
            if id(point) in moved_ids or id(point) in excluded:
                continue
            moved_ids.add(id(point))
            current = point.pos()
            moves.append((point, current, current + carried_delta(point, item, delta)))
    return moves


def _canonical_local_pivot(item: QGraphicsItem) -> tuple[float, float] | None:
    """The local rotation pivot canonical ``apply_rotation`` uses (#1317)."""
    rect_fn = getattr(item, "rect", None)
    if callable(rect_fn):
        center = rect_fn().center()
    else:
        bounds_fn = getattr(item, "boundingRect", None)
        center = bounds_fn().center() if callable(bounds_fn) else None
    if center is None:
        return None
    return float(center.x()), float(center.y())


def _item_angle(item: QGraphicsItem) -> float:
    """Current angle of a rotatable canvas item, in degrees."""
    angle = getattr(item, "rotation_angle", None)
    if angle is not None:
        try:
            return float(angle)
        except (TypeError, ValueError):
            pass
    return float(item.rotation())


def _apply_item_angle(item: QGraphicsItem, angle: float) -> None:
    """Apply ``angle`` through the item's rotation capability when available."""
    apply_fn = getattr(item, "_apply_rotation", None)
    if callable(apply_fn):
        apply_fn(angle)
    else:
        item.setRotation(angle)
        if hasattr(item, "_rotation_angle"):
            item._rotation_angle = angle


def _capture_rotation_child_moves(
    rotations: "list[tuple[Any, float, float, Any]]",
    item_moves: "list[tuple[QGraphicsItem, QPointF, QPointF]] | None" = None,
) -> "list[tuple[QGraphicsItem, QPointF, QPointF, float, float]]":
    """Children and bound points carried by solver-rotated items (#1317).

    A plant parent that turns carries its linked plants: the child's centre
    maps by the parent's translation plus rotation around the parent's scene
    pivot (``old_parent_pos + current canonical local pivot``), and the child's
    angle changes by the parent's delta.  Solver-controlled children
    (``bed_child_has_constraints``) and children already in the solver payload
    are left alone.  Returns ``(child, old_pos, new_pos, old_angle, new_angle)``.

    Must run after any centre-preserving plan resize has been applied and before
    the parent's move/rotation is applied (and before children move) so ``old``
    in ``item_moves``, ``item.pos()`` and ``_canonical_local_pivot(item)`` all
    describe the same post-resize geometry; ``new - old`` is the exact
    world-space parent translation. ``item.pos()`` supplies the old position for
    a rotated item absent from ``item_moves``.
    """
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.core.reference_points import carried_by_moved

    # ``item_rotations`` carries both true rotations and resizes (EQUAL, a
    # rectangle's EDGE_LENGTH).  Only a canonical rotation turns children; the
    # canonical ``apply_rotation`` wrapper carries this marker (#1317).
    rotations = [
        row for row in rotations if getattr(row[3], "_is_canonical_rotation", False)
    ]
    move_map = {
        id(item): (QPointF(old), QPointF(new))
        for item, old, new in (item_moves or [])
    }
    payload_ids = {id(item) for item, _old, _new in (item_moves or [])}
    payload_ids.update(id(item) for item, _old, _new, _fn in rotations)

    captured: list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] = []
    seen: set[int] = set(payload_ids)

    for item, old_angle, new_angle, _apply_fn in rotations:
        delta_deg = float(new_angle) - float(old_angle)
        if abs(delta_deg) < 1e-12:
            continue
        scene = item.scene()
        if scene is None:
            continue
        pivot_local = _canonical_local_pivot(item)
        if pivot_local is None:
            continue
        old_pos = QPointF(item.pos())
        parent_delta = QPointF(0.0, 0.0)
        if id(item) in move_map:
            old_p, new_p = move_map[id(item)]
            parent_delta = new_p - old_p
            old_pos = old_p
        pivot = QPointF(old_pos.x() + pivot_local[0], old_pos.y() + pivot_local[1])
        angle_rad = math.radians(delta_deg)
        cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)

        finder = getattr(scene, "find_item_by_id", None)
        if (
            is_plant_parent_type(getattr(item, "object_type", None))
            and hasattr(item, "child_item_ids")
            and callable(finder)
        ):
            for child_id in item.child_item_ids:
                child = finder(child_id)
                if (
                    child is None
                    or id(child) in seen
                    or bed_child_has_constraints(scene, child_id)
                ):
                    continue
                seen.add(id(child))
                old_child_pos = QPointF(child.pos())
                new_child_pos = _rotated_child_position(
                    child, old_child_pos, pivot, cos_a, sin_a, parent_delta
                )
                child_old_angle = _item_angle(child)
                captured.append((
                    child,
                    old_child_pos,
                    new_child_pos,
                    child_old_angle,
                    child_old_angle + delta_deg,
                ))
        for point, _carrier in carried_by_moved(scene, [item]):
            if id(point) in seen:
                continue
            seen.add(id(point))
            old_point_pos = QPointF(point.pos())
            point_old_angle = _item_angle(point)
            captured.append((
                point,
                old_point_pos,
                _rotated_child_position(
                    point, old_point_pos, pivot, cos_a, sin_a, parent_delta
                ),
                point_old_angle,
                point_old_angle + delta_deg,
            ))
    return captured


def _rotate_point_about(
    point: QPointF,
    pivot: QPointF,
    cos_a: float,
    sin_a: float,
    shift: QPointF,
) -> QPointF:
    """Rotate ``point`` around ``pivot`` by the precomputed cos/sin, then shift."""
    vx = point.x() - pivot.x()
    vy = point.y() - pivot.y()
    return QPointF(
        pivot.x() + cos_a * vx - sin_a * vy + shift.x(),
        pivot.y() + sin_a * vx + cos_a * vy + shift.y(),
    )


def _rotated_child_position(
    child: QGraphicsItem,
    old_pos: QPointF,
    pivot: QPointF,
    cos_a: float,
    sin_a: float,
    shift: QPointF,
) -> QPointF:
    """New ``child.pos()`` after the carrier turns around ``pivot`` and shifts.

    A child's ``pos()`` is not always its visual centre: a ``CircleItem``
    keeps its centre in local rect coordinates (#1317).  Rotate the scene
    centre (``pos + canonical local pivot``), then convert back to the child's
    position coordinates so both kinds of child land where the solver put
    them.
    """
    local = _canonical_local_pivot(child)
    offset = QPointF(local[0], local[1]) if local is not None else QPointF(0.0, 0.0)
    centre = QPointF(old_pos.x() + offset.x(), old_pos.y() + offset.y())
    new_centre = _rotate_point_about(centre, pivot, cos_a, sin_a, shift)
    return QPointF(new_centre.x() - offset.x(), new_centre.y() - offset.y())


def _apply_rotation_child_moves(
    children: "list[tuple[QGraphicsItem, QPointF, QPointF, float, float]]",
    *,
    undo: bool = False,
) -> None:
    """Apply or undo captured child transforms (absolute position and angle)."""
    ordered = list(reversed(children)) if undo else list(children)
    for child, old_pos, new_pos, old_angle, new_angle in ordered:
        angle = old_angle if undo else new_angle
        position = old_pos if undo else new_pos
        if abs(new_angle - old_angle) > 1e-12:
            _apply_item_angle(child, angle)
        _apply_captured_position(child, position)


def _apply_captured_position(item: QGraphicsItem, position: QPointF) -> None:
    """Place a captured child, exactly for a reference point (no projection)."""
    exact = getattr(item, "set_pos_exact", None)
    if callable(exact):
        exact(position)
    else:
        item.setPos(position)


def _apply_constraint_geometry(
    moves: "list[tuple[QGraphicsItem, QPointF, QPointF]]",
    rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]]",
    vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]]",
) -> None:
    """Apply a solver geometry payload in the one canonical order (#1330).

    Moves, then rotations, then vertex moves. The three constraint commands
    share this helper and ``_reverse_constraint_geometry`` so their undo order
    cannot drift apart as payload fields are added.
    """
    for item, _old, new in moves:
        item.setPos(new)
    for item, _old_angle, new_angle, apply_fn in rotations:
        apply_fn(item, new_angle)
    for item, index, _old, new in vertex_moves:
        if hasattr(item, "_move_vertex_to"):
            item._move_vertex_to(index, new)


def _reverse_constraint_geometry(
    moves: "list[tuple[QGraphicsItem, QPointF, QPointF]]",
    rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]]",
    vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]]",
) -> None:
    """Undo a solver geometry payload in exact reverse of ``_apply_constraint_geometry``."""
    for item, index, old, _new in reversed(vertex_moves):
        if hasattr(item, "_move_vertex_to"):
            item._move_vertex_to(index, old)
    for item, old_angle, _new_angle, apply_fn in reversed(rotations):
        apply_fn(item, old_angle)
    for item, old, _new in reversed(moves):
        item.setPos(old)


class ConstraintFollowCommand(Command):
    """The moves a committed constraint solve made after an edit, as one undoable part (#825).

    An edit of a constrained object (a move, a resize, a rotation, a vertex write, a
    Properties-panel size) changes the object and then solves its component of the
    constraint graph; this command carries what that solve moved, so it rides in the
    edit's own ``CompoundCommand`` and one Ctrl+Z restores the partners with the object.
    It is ``CanvasView.apply_constraint_solver`` made undoable: ``moves`` and
    ``vertex_moves`` are the solver's absolute positions (``(item, before, after)``,
    ``(item, index, local_before, local_after)``); a moved bed carries its plants and a
    moved object its attached reference points (``_capture_bed_child_moves``). Absolute
    positions make undo exact, and the bed links follow as for every move.
    """

    def __init__(
        self,
        moves: list[tuple[QGraphicsItem, QPointF, QPointF]],
        vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]] | None" = None,
        rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] | None" = None,
    ) -> None:
        self._moves = [(item, QPointF(old), QPointF(new)) for item, old, new in moves]
        self._vertex_moves = [
            (item, index, QPointF(old), QPointF(new))
            for item, index, old, new in (vertex_moves or [])
        ]
        self._rotations: list[
            tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]
        ] = [
            (item, float(old), float(new), apply_fn)
            for item, old, new, apply_fn in (rotations or [])
        ]
        self._child_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
        self._rotation_child_moves: list[
            tuple[QGraphicsItem, QPointF, QPointF, float, float]
        ] = []
        self._children_captured = False
        self._membership: BedMembershipChange | None = None

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Move items (constrained)")

    @property
    def moved_items(self) -> list[QGraphicsItem]:
        """Every item this command moves or reshapes, the carried children included."""
        items: list[QGraphicsItem] = []
        seen: set[int] = set()
        for item in (
            [item for item, _old, _new in self._moves]
            + [item for item, _index, _old, _new in self._vertex_moves]
            + [item for item, _old, _new, _fn in self._rotations]
            + [child for child, _old, _new in self._child_moves]
            + [row[0] for row in self._rotation_child_moves]
        ):
            if id(item) not in seen:
                seen.add(id(item))
                items.append(item)
        return items

    def execute(self) -> None:
        moved = (
            [item for item, _old, _new in self._moves]
            + [item for item, _index, _old, _new in self._vertex_moves]
            + [item for item, _old, _new, _fn in self._rotations]
        )
        scene = moved[0].scene() if moved else None
        self._membership = _membership_change_for_move(scene, moved)
        if not self._children_captured:
            # Captured where the edit before this one left the children, so the
            # carried delta is the solver's, applied once (AddConstraintCommand's rule).
            self._children_captured = True
            self._rotation_child_moves = _capture_rotation_child_moves(
                self._rotations, self._moves
            )
            excluded = {id(row[0]) for row in self._rotation_child_moves}
            self._child_moves = _capture_bed_child_moves(
                self._moves, exclude_ids=excluded
            )
        _apply_constraint_geometry(self._moves, self._rotations, self._vertex_moves)
        _apply_rotation_child_moves(self._rotation_child_moves)
        for child, _old, new in self._child_moves:
            _apply_captured_position(child, new)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        if self._membership is not None:
            self._membership.restore()
        _apply_rotation_child_moves(self._rotation_child_moves, undo=True)
        for child, old, _new in reversed(self._child_moves):
            _apply_captured_position(child, old)
        _reverse_constraint_geometry(self._moves, self._rotations, self._vertex_moves)
        self._membership = None


class MultiRotationCommand(Command):
    """One undo step for solver rotations of one or more rigid items (#1317).

    ``rotations`` are ``(item, old_angle, new_angle, apply_fn)``.  When
    ``children`` is omitted the command captures the plant-parent / reference-point
    children the rotation carries at execute time; the drag finalizer passes the
    children it already moved live (``(child, old_pos, new_pos, old_angle, new_angle)``)
    so undo/redo restores them with the parents.
    """

    def __init__(
        self,
        rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]]",
        children: "list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] | None" = None,
        description_text: str | None = None,
        english_description: str | None = None,
    ) -> None:
        self._rotations: list[
            tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]
        ] = [
            (item, float(old), float(new), apply_fn)
            for item, old, new, apply_fn in rotations
        ]
        self._children: list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] = [
            (child, QPointF(old_pos), QPointF(new_pos), float(old_angle), float(new_angle))
            for child, old_pos, new_pos, old_angle, new_angle in (children or [])
        ]
        self._children_captured = children is not None
        self._membership: BedMembershipChange | None = None
        self._description_text = description_text
        self._english_description = english_description

    @property
    def description(self) -> str:
        if self._description_text is not None:
            return self._description_text
        return QCoreApplication.translate("Commands", "Rotate items")

    @property
    def english_description(self) -> str:
        if self._english_description is not None:
            return self._english_description
        if self._description_text is not None:
            return self._description_text
        return "Rotate items"

    @property
    def moved_items(self) -> list[QGraphicsItem]:
        items: list[QGraphicsItem] = []
        seen: set[int] = set()
        for item in (
            [item for item, _old, _new, _fn in self._rotations]
            + [row[0] for row in self._children]
        ):
            if id(item) not in seen:
                seen.add(id(item))
                items.append(item)
        return items

    def execute(self) -> None:
        rotated = [item for item, _old, _new, _fn in self._rotations]
        scene = rotated[0].scene() if rotated else None
        self._membership = _membership_change_for_move(scene, rotated)
        if not self._children_captured:
            self._children_captured = True
            self._children = _capture_rotation_child_moves(self._rotations)
        for item, _old, new, apply_fn in self._rotations:
            apply_fn(item, new)
        _apply_rotation_child_moves(self._children)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        if self._membership is not None:
            self._membership.restore()
        _apply_rotation_child_moves(self._children, undo=True)
        for item, old, _new, apply_fn in reversed(self._rotations):
            apply_fn(item, old)
        self._membership = None


class AddConstraintCommand(Command):
    """Command for adding a constraint (distance, alignment, or angle).

    Optionally includes item position changes computed by running the solver
    after the constraint is added, so that objects immediately snap to satisfy
    the new constraint and the move is bundled into the same undo step.
    Also optionally includes item rotation changes (for PARALLEL constraints).
    """

    def __init__(
        self,
        graph: "ConstraintGraph",
        anchor_a: "AnchorRef",
        anchor_b: "AnchorRef",
        target_distance: float,
        constraint_type: "ConstraintType | None" = None,
        anchor_c: "AnchorRef | None" = None,
        item_moves: "list[tuple[QGraphicsItem, QPointF, QPointF]] | None" = None,
        item_rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] | None" = None,
        target_x: float | None = None,
        target_y: float | None = None,
        vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]] | None" = None,
        plan_resizes: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] | None" = None,
    ) -> None:
        from open_garden_planner.core.constraints import ConstraintType
        self._graph = graph
        self._anchor_a = anchor_a
        self._anchor_b = anchor_b
        self._target_distance = target_distance
        self._constraint_type = constraint_type or ConstraintType.DISTANCE
        self._anchor_c = anchor_c
        self._constraint_id: UUID | None = None
        self._item_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = list(item_moves) if item_moves else []
        raw_rotations = list(item_rotations) if item_rotations else []
        # Centre-preserving plan resizes (EQUAL / rectangle EDGE_LENGTH) are
        # applied BEFORE the solver's moves and canonical rotations, matching
        # the trial solve; a legacy caller passing a resize callback in
        # ``item_rotations`` is classified by the canonical-rotation marker
        # (#1317 senior review SR-011).
        self._plan_resizes: list[
            tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]
        ] = list(plan_resizes) if plan_resizes else []
        self._item_rotations: list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] = []
        for row in raw_rotations:
            if getattr(row[3], "_is_canonical_rotation", False):
                self._item_rotations.append(row)
            else:
                self._plan_resizes.append(row)
        self._vertex_moves: list[tuple[QGraphicsItem, int, QPointF, QPointF]] = list(vertex_moves) if vertex_moves else []
        self._target_x = target_x
        self._target_y = target_y
        self._child_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
        self._rotation_child_moves: list[
            tuple[QGraphicsItem, QPointF, QPointF, float, float]
        ] = []
        self._children_captured = False
        self._membership: BedMembershipChange | None = None

    @property
    def constraint_id(self) -> UUID | None:
        return self._constraint_id

    @property
    def constraint_type(self) -> "ConstraintType":
        return self._constraint_type

    @property
    def anchor_a(self) -> "AnchorRef":
        return self._anchor_a

    @property
    def anchor_b(self) -> "AnchorRef":
        return self._anchor_b

    @property
    def anchor_c(self) -> "AnchorRef | None":
        return self._anchor_c

    @property
    def target_distance(self) -> float:
        return self._target_distance

    @property
    def target_x(self) -> float | None:
        return self._target_x

    @property
    def target_y(self) -> float | None:
        return self._target_y

    @property
    def item_moves(self) -> "list[tuple[QGraphicsItem, QPointF, QPointF]]":
        return list(self._item_moves)

    @property
    def item_rotations(
        self,
    ) -> "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]]":
        return list(self._item_rotations)

    @property
    def plan_resizes(
        self,
    ) -> "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]]":
        return list(self._plan_resizes)

    @property
    def vertex_moves(self) -> "list[tuple[QGraphicsItem, int, QPointF, QPointF]]":
        return list(self._vertex_moves)

    @property
    def moved_items(self) -> list[QGraphicsItem]:
        """Every item this command moves, rotates, reshapes, or carries as a child."""
        items: list[QGraphicsItem] = []
        seen: set[int] = set()
        for item in (
            [item for item, _old, _new in self._item_moves]
            + [item for item, _old_s, _new_s, _fn in self._plan_resizes]
            + [item for item, _old_a, _new_a, _fn in self._item_rotations]
            + [item for item, _idx, _old_l, _new_l in self._vertex_moves]
            + [child for child, _old, _new in self._child_moves]
            + [row[0] for row in self._rotation_child_moves]
        ):
            if id(item) not in seen:
                seen.add(id(item))
                items.append(item)
        return items

    def _prepare_membership(self) -> None:
        """Build the link tracker from the command's geometry payload before execution.

        Re-evaluated on first execute so bed-membership updates track the exact
        item, rotation and vertex moves carried by the command and reverse them
        atomically on undo.
        """
        moved = (
            [item for item, _old, _new in self._item_moves]
            + [item for item, _old_size, _new_size, _fn in self._plan_resizes]
            + [item for item, _old_angle, _new_angle, _fn in self._item_rotations]
            + [item for item, _index, _old_local, _new_local in self._vertex_moves]
        )
        scene = moved[0].scene() if moved else None
        self._membership = _membership_change_for_move(scene, moved)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add constraint")

    def execute(self) -> None:
        self._prepare_membership()
        c = self._graph.add_constraint(
            self._anchor_a,
            self._anchor_b,
            self._target_distance,
            constraint_id=self._constraint_id,
            constraint_type=self._constraint_type,
            anchor_c=self._anchor_c,
            target_x=self._target_x,
            target_y=self._target_y,
        )
        self._constraint_id = c.constraint_id
        if not self._children_captured:
            self._children_captured = True
            for item, _old_size, new_size, apply_func in self._plan_resizes:
                apply_func(item, new_size)
            # Capture from the post-resize geometry, before the solver moves
            # or turns the parents: a centre-preserving resize leaves the scene
            # centre stationary, so the solver's ``new - old`` is the true
            # world-space translation and ``old`` pairs with the post-resize
            # local pivot (senior review round 5 SR-011).
            self._rotation_child_moves = _capture_rotation_child_moves(
                self._item_rotations, self._item_moves
            )
            excluded = {id(row[0]) for row in self._rotation_child_moves}
            self._child_moves = _capture_bed_child_moves(
                self._item_moves, exclude_ids=excluded
            )
        else:
            for item, _old_size, new_size, apply_func in self._plan_resizes:
                apply_func(item, new_size)
        _apply_constraint_geometry(
            self._item_moves, self._item_rotations, self._vertex_moves
        )
        _apply_rotation_child_moves(self._rotation_child_moves)
        for child, _old, new in self._child_moves:
            _apply_captured_position(child, new)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        if self._constraint_id is not None:
            self._graph.remove_constraint(self._constraint_id)
        if self._membership is not None:
            self._membership.restore()
        # Revert the carried children's positions first.
        _apply_rotation_child_moves(self._rotation_child_moves, undo=True)
        for child, old, _new in self._child_moves:
            _apply_captured_position(child, old)
        # Revert solver geometry in exact reverse order, then the plan resizes.
        _reverse_constraint_geometry(
            self._item_moves, self._item_rotations, self._vertex_moves
        )
        for item, old_size, _new_size, apply_func in reversed(self._plan_resizes):
            apply_func(item, old_size)
        # A later redo re-prepares from the payload and the restored links; the
        # trial execute/undo of the constraint tool relies on this reset.
        self._membership = None
        self._children_captured = False
        self._child_moves = []
        self._rotation_child_moves = []


class RemoveConstraintCommand(Command):
    """Command for removing a distance constraint."""

    def __init__(
        self,
        graph: "ConstraintGraph",
        constraint: "Constraint",
    ) -> None:
        self._graph = graph
        self._constraint = constraint
        self._index: int | None = None

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Remove constraint")

    def execute(self) -> None:
        # Remember the place in the graph's (saved) order: undo puts the constraint
        # back there, so one undo of a multi-constraint removal restores the plan
        # exactly, not with its constraints reordered (#819).
        order = list(self._graph.constraints)
        cid = self._constraint.constraint_id
        self._index = order.index(cid) if cid in order else None
        self._graph.remove_constraint(cid)

    def undo(self) -> None:
        self._graph.add_constraint(
            self._constraint.anchor_a,
            self._constraint.anchor_b,
            self._constraint.target_distance,
            visible=self._constraint.visible,
            constraint_id=self._constraint.constraint_id,
            constraint_type=self._constraint.constraint_type,
            # #656: the third anchor is part of the removed constraint.  Dropping
            # it left an ANGLE / POINT_ON_EDGE / TANGENT constraint structurally
            # different after undo (a broken relation the panel cannot describe).
            anchor_c=self._constraint.anchor_c,
            target_x=self._constraint.target_x,
            target_y=self._constraint.target_y,
            index=self._index,
        )


class LinearArrayCommand(Command):
    """Command for creating a linear array of copies of one item.

    Bundles item creation and optional distance constraints into a
    single undoable step.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        new_items: "list[QGraphicsItem]",
        constraint_pairs: "list[tuple[AnchorRef, AnchorRef, float]] | None" = None,
        graph: "ConstraintGraph | None" = None,
    ) -> None:
        """Initialize the command.

        Args:
            scene: The scene to add items to.
            new_items: The newly created copies (not including the original).
            constraint_pairs: Optional list of (anchor_a, anchor_b, distance)
                tuples for distance constraints between consecutive items.
            graph: The constraint graph (required if constraint_pairs given).
        """
        self._scene = scene
        self._items = list(new_items)
        self._constraint_pairs = constraint_pairs or []
        self._graph = graph
        self._constraint_ids: list[UUID] = []
        # The ids the constraints get, fixed on the first execute so a redo restores the
        # SAME constraints (a fresh id per execute made redo differ from the first run).
        self._planned_constraint_ids: list[UUID] = []
        self._membership: BedMembershipChange | None = None
        self._copy_ridges: list[QGraphicsItem] = []
        self._copy_ridges_built = False

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Create linear array ({count} items)").format(
            count=len(self._items) + 1
        )

    def execute(self) -> None:
        """Add items and constraints to the scene, then re-derive copy links."""
        if self._membership is None:
            self._membership = _membership_for_added_items(
                self._scene, self._items, clear_inherited=True
            )
        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        if self._graph and self._constraint_pairs:
            if not self._planned_constraint_ids:
                self._planned_constraint_ids = [uuid4() for _ in self._constraint_pairs]
            self._constraint_ids = []
            for (anchor_a, anchor_b, dist), cid in zip(
                self._constraint_pairs, self._planned_constraint_ids, strict=True
            ):
                c = self._graph.add_constraint(anchor_a, anchor_b, dist, constraint_id=cid)
                self._constraint_ids.append(c.constraint_id)
        from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

        if not self._copy_ridges_built:
            self._copy_ridges_built = True
            self._copy_ridges = build_copy_ridges(self._items)
        with _bulk_add_scope(self._scene):
            for ridge in self._copy_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Remove constraints then items from the scene; restore displaced links."""
        if self._graph:
            for cid in reversed(self._constraint_ids):
                self._graph.remove_constraint(cid)
        self._constraint_ids = []
        for ridge in self._copy_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        # Members of a copied group leave with it (see CreateItemsCommand.undo).
        for item in _walk_groups(self._items):
            _detach_from_parent(self._scene, item)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)
        if self._membership is not None:
            self._membership.restore()


class GridArrayCommand(Command):
    """Command for creating a rectangular grid array of copies of one item.

    Bundles item creation and optional distance constraints into a
    single undoable step.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        new_items: "list[QGraphicsItem]",
        constraint_pairs: "list[tuple[AnchorRef, AnchorRef, float]] | None" = None,
        graph: "ConstraintGraph | None" = None,
    ) -> None:
        """Initialize the command.

        Args:
            scene: The scene to add items to.
            new_items: The newly created copies (not including the original).
            constraint_pairs: Optional list of (anchor_a, anchor_b, distance)
                tuples for distance constraints between adjacent items.
            graph: The constraint graph (required if constraint_pairs given).
        """
        self._scene = scene
        self._items = list(new_items)
        self._constraint_pairs = constraint_pairs or []
        self._graph = graph
        self._constraint_ids: list[UUID] = []
        # The ids the constraints get, fixed on the first execute so a redo restores the
        # SAME constraints (a fresh id per execute made redo differ from the first run).
        self._planned_constraint_ids: list[UUID] = []
        self._membership: BedMembershipChange | None = None
        self._copy_ridges: list[QGraphicsItem] = []
        self._copy_ridges_built = False

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Create grid array ({count} items)").format(
            count=len(self._items) + 1
        )

    def execute(self) -> None:
        """Add items and constraints to the scene, then re-derive copy links."""
        if self._membership is None:
            self._membership = _membership_for_added_items(
                self._scene, self._items, clear_inherited=True
            )
        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        if self._graph and self._constraint_pairs:
            if not self._planned_constraint_ids:
                self._planned_constraint_ids = [uuid4() for _ in self._constraint_pairs]
            self._constraint_ids = []
            for (anchor_a, anchor_b, dist), cid in zip(
                self._constraint_pairs, self._planned_constraint_ids, strict=True
            ):
                c = self._graph.add_constraint(anchor_a, anchor_b, dist, constraint_id=cid)
                self._constraint_ids.append(c.constraint_id)
        from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

        if not self._copy_ridges_built:
            self._copy_ridges_built = True
            self._copy_ridges = build_copy_ridges(self._items)
        with _bulk_add_scope(self._scene):
            for ridge in self._copy_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Remove constraints then items from the scene; restore displaced links."""
        if self._graph:
            for cid in reversed(self._constraint_ids):
                self._graph.remove_constraint(cid)
        self._constraint_ids = []
        for ridge in self._copy_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        # Members of a copied group leave with it (see CreateItemsCommand.undo).
        for item in _walk_groups(self._items):
            _detach_from_parent(self._scene, item)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)
        if self._membership is not None:
            self._membership.restore()


class CircularArrayCommand(Command):
    """Command for creating a circular array of copies of one item.

    Bundles item creation into a single undoable step.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        new_items: "list[QGraphicsItem]",
    ) -> None:
        """Initialize the command.

        Args:
            scene: The scene to add items to.
            new_items: The newly created copies (not including the original).
        """
        self._scene = scene
        self._items = list(new_items)
        self._membership: BedMembershipChange | None = None
        self._copy_ridges: list[QGraphicsItem] = []
        self._copy_ridges_built = False

    @property
    def description(self) -> str:
        return QCoreApplication.translate(
            "Commands", "Create circular array ({count} items)"
        ).format(count=len(self._items) + 1)

    def execute(self) -> None:
        """Add items to the scene, then re-derive every copy's bed link."""
        if self._membership is None:
            self._membership = _membership_for_added_items(
                self._scene, self._items, clear_inherited=True
            )
        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

        if not self._copy_ridges_built:
            self._copy_ridges_built = True
            self._copy_ridges = build_copy_ridges(self._items)
        with _bulk_add_scope(self._scene):
            for ridge in self._copy_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        """Remove items from the scene; restore the links they displaced."""
        for ridge in self._copy_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        # Members of a copied group leave with it (see CreateItemsCommand.undo).
        for item in _walk_groups(self._items):
            _detach_from_parent(self._scene, item)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)
        if self._membership is not None:
            self._membership.restore()


class MirrorItemsCommand(Command):
    """Command for mirroring a selection across an axis (US-B4).

    ``mirrored`` are the freshly-built reflected items. In **copy** mode the
    originals are left untouched and the copies are added. In **move** mode the
    originals are removed and replaced by the reflected items (which carry the
    originals' ``item_id`` so existing constraints stay bound). One drag = one
    undoable step.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        originals: "list[QGraphicsItem]",
        mirrored: "list[QGraphicsItem]",
        copy: bool,
    ) -> None:
        self._scene = scene
        self._originals = list(originals)
        self._mirrored = list(mirrored)
        self._copy = copy
        self._membership: BedMembershipChange | None = None
        # A copied HOUSE gets a FRESH ridge, built on first execute and re-added
        # on redo; Move mode re-derives the source's ridge instead (same UUID).
        self._copy_ridges: list[QGraphicsItem] = []
        self._copy_ridges_built = False
        if copy:
            from open_garden_planner.ui.guild_copy import remap_mirror_membership

            remap_mirror_membership(scene, self._originals, self._mirrored)
            # A copy has a fresh UUID, so the inherited ``ridge_item_id`` names
            # the SOURCE's ridge. Strip it AFTER the membership remap, which
            # rewrites copied metadata from the source (round-5 review of #690).
            for item in self._mirrored:
                metadata = getattr(item, "metadata", None)
                if isinstance(metadata, dict):
                    metadata.pop("ridge_item_id", None)

    @property
    def description(self) -> str:
        count = len(self._mirrored)
        if self._copy:
            return QCoreApplication.translate(
                "Commands", "Mirror {count} item(s) (copy)"
            ).format(count=count)
        return QCoreApplication.translate(
            "Commands", "Mirror {count} item(s) (move)"
        ).format(count=count)

    def execute(self) -> None:
        if self._membership is None:
            # In Move mode the originals are removed while their ids live on in
            # the mirrored items; tracking them too lets undo heal the parent's
            # child list for the re-added original object (#443 review).
            tracked = list(self._mirrored)
            if not self._copy:
                tracked.extend(self._originals)
            self._membership = _membership_for_added_items(
                self._scene, tracked, clear_inherited=self._copy
            )
        if not self._copy:
            for item in self._originals:
                if item.scene() is self._scene:
                    # Detach BEFORE removing: the mirrored replacement reuses the
                    # id, so the bed's child list must not keep the id unless the
                    # replacement is linked again (redo/undo stay two-sided).
                    _detach_from_parent(self._scene, item)
                    self._scene.removeItem(item)
        with _bulk_add_scope(self._scene):
            for item in self._mirrored:
                if item.scene() is None:
                    self._scene.addItem(item)
        if self._copy:
            self._add_copy_ridges()
        else:
            # Move mode reuses the source id, so the existing ridge legitimately
            # belongs to the reflected shape; re-derive it on the new outline.
            from open_garden_planner.ui.canvas.roof_ridge_link import (
                update_linked_ridge,
            )

            for item in self._mirrored:
                update_linked_ridge(item)
        if self._membership is not None:
            self._membership.reconcile()

    def _add_copy_ridges(self) -> None:
        """Give every mirrored HOUSE its own linked ridge (copy mode, issue #712).

        The copied item has a fresh UUID, so it cannot keep the source's
        ``ridge_item_id``. Build one ridge per copied house (including nested
        houses in groups) on first execute; redo re-adds the SAME ridge items,
        so their UUIDs and the two-sided links stay stable through undo/redo.
        """
        from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

        if not self._copy_ridges_built:
            self._copy_ridges_built = True
            self._copy_ridges = build_copy_ridges(self._mirrored)
        with _bulk_add_scope(self._scene):
            for ridge in self._copy_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)

    def undo(self) -> None:
        for ridge in self._copy_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        for item in self._mirrored:
            _detach_from_parent(self._scene, item)
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        if not self._copy:
            with _bulk_add_scope(self._scene):
                for item in self._originals:
                    if item.scene() is None:
                        self._scene.addItem(item)
            from open_garden_planner.ui.canvas.roof_ridge_link import (
                update_linked_ridge,
            )

            for item in self._originals:
                update_linked_ridge(item)
        if self._membership is not None:
            self._membership.restore()


class EditConstraintDistanceCommand(Command):
    """Command for editing a constraint's target distance.

    Optionally includes item position changes computed by running the solver
    after the distance change, so that objects immediately snap to satisfy the
    new constraint (bundled into one undo step).
    """

    def __init__(
        self,
        graph: "ConstraintGraph",
        constraint_id: UUID,
        old_distance: float,
        new_distance: float,
        item_moves: "list[tuple[QGraphicsItem, QPointF, QPointF]] | None" = None,
        vertex_moves: "list[tuple[QGraphicsItem, int, QPointF, QPointF]] | None" = None,
        rotations: "list[tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]] | None" = None,
    ) -> None:
        """Initialize the command.

        Args:
            graph: The constraint graph.
            constraint_id: UUID of the constraint to edit.
            old_distance: Previous target distance.
            new_distance: New target distance.
            item_moves: Optional list of (item, old_pos, new_pos) for any
                items that need to move to satisfy the new distance.
            vertex_moves: Optional list of (item, index, old_local, new_local)
                for any deformable vertices that need to move.
            rotations: Optional list of (item, old_angle, new_angle, apply_fn)
                for rigid items the solve turned (#1317).
        """
        self._graph = graph
        self._constraint_id = constraint_id
        self._old_distance = old_distance
        self._new_distance = new_distance
        self._item_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = list(item_moves) if item_moves else []
        self._vertex_moves: list[tuple[QGraphicsItem, int, QPointF, QPointF]] = list(vertex_moves) if vertex_moves else []
        self._rotations: list[
            tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]
        ] = [
            (item, float(old), float(new), apply_fn)
            for item, old, new, apply_fn in (rotations or [])
        ]
        self._child_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
        self._rotation_child_moves: list[
            tuple[QGraphicsItem, QPointF, QPointF, float, float]
        ] = []
        self._children_captured = False
        self._membership: BedMembershipChange | None = None

    def _prepare_membership(self) -> None:
        moved = (
            [item for item, _old, _new in self._item_moves]
            + [item for item, _index, _old_local, _new_local in self._vertex_moves]
            + [item for item, _old_a, _new_a, _fn in self._rotations]
        )
        scene = moved[0].scene() if moved else None
        self._membership = _membership_change_for_move(scene, moved)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit constraint distance")

    def execute(self) -> None:
        self._prepare_membership()
        c = self._graph.constraints.get(self._constraint_id)
        if c:
            c.target_distance = self._new_distance
        if not self._children_captured:
            self._children_captured = True
            self._rotation_child_moves = _capture_rotation_child_moves(
                self._rotations, self._item_moves
            )
            excluded = {id(row[0]) for row in self._rotation_child_moves}
            self._child_moves = _capture_bed_child_moves(
                self._item_moves, exclude_ids=excluded
            )
        _apply_constraint_geometry(
            self._item_moves, self._rotations, self._vertex_moves
        )
        _apply_rotation_child_moves(self._rotation_child_moves)
        for child, _old, new in self._child_moves:
            _apply_captured_position(child, new)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        c = self._graph.constraints.get(self._constraint_id)
        if c:
            c.target_distance = self._old_distance
        if self._membership is not None:
            self._membership.restore()
        _apply_rotation_child_moves(self._rotation_child_moves, undo=True)
        for child, old, _new in self._child_moves:
            _apply_captured_position(child, old)
        _reverse_constraint_geometry(
            self._item_moves, self._rotations, self._vertex_moves
        )
        self._membership = None
        self._children_captured = False
        self._child_moves = []
        self._rotation_child_moves = []


class SetParentBedCommand(Command):
    """Command to attach/detach a plant to/from a bed."""

    def __init__(
        self,
        scene: QGraphicsScene,
        plant_item: QGraphicsItem,
        old_parent_id: UUID | None,
        new_parent_id: UUID | None,
    ) -> None:
        self._scene = scene
        self._plant = plant_item
        self._old_parent_id = old_parent_id
        self._new_parent_id = new_parent_id

    @property
    def description(self) -> str:
        if self._new_parent_id is None:
            return QCoreApplication.translate("Commands", "Detach plant from bed")
        return QCoreApplication.translate("Commands", "Attach plant to bed")

    def execute(self) -> None:
        self._set_parent(self._new_parent_id, self._old_parent_id)

    def undo(self) -> None:
        self._set_parent(self._old_parent_id, self._new_parent_id)

    def _set_parent(self, attach_id: UUID | None, detach_id: UUID | None) -> None:
        # One mutator for both sides of the link (issue #443). ``detach_id`` is
        # kept in the signature for the command's own callers; the current
        # parent is read from the plant, which is always the truth here.
        del detach_id
        set_parent_link(self._scene, self._plant, attach_id)


class GroupCommand(Command):
    """Group multiple items into a single movable unit."""

    def __init__(self, scene: QGraphicsScene, items: list[QGraphicsItem]) -> None:
        self._scene = scene
        self._items = list(items)
        self._group: QGraphicsItem | None = None
        self._original_layers: list[tuple[QGraphicsItem, UUID | None]] = []

    @property
    def group(self) -> QGraphicsItem | None:
        """The group this command made; ``None`` until the first ``execute`` (#817)."""
        return self._group

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Group {count} items").format(
            count=len(self._items)
        )

    def execute(self) -> None:
        from open_garden_planner.ui.canvas.items.group_item import GroupItem, selection_tree
        from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridges_under

        if self._group is None:
            # Infer layer_id from the first item that has one
            layer_id = None
            from open_garden_planner.ui.canvas.items import GardenItemMixin
            for item in self._items:
                if isinstance(item, GardenItemMixin) and item.layer_id:
                    layer_id = item.layer_id
                    break
            self._group = GroupItem(layer_id=layer_id)

        self._scene.addItem(self._group)
        group_layer = getattr(self._group, "layer_id", None)

        if not self._original_layers:
            # Capture original layer for every member and linked ridge under the selection (issue #741)
            all_affected: list[QGraphicsItem] = []
            for item in self._items:
                all_affected.extend(selection_tree([item]))
                all_affected.extend(linked_ridges_under(item))
            seen = set()
            for it in all_affected:
                if id(it) not in seen and hasattr(it, "layer_id"):
                    seen.add(id(it))
                    self._original_layers.append((it, it.layer_id))

        # Reparenting a batch can leave a stale BSP search entry behind, which
        # the next paint dereferences (#1031, PF-CAN-76). Clear the old index
        # only for the reparent itself; the z refresh below must read the
        # scene's normal stacking order, which the linear index does not report.
        with rebuilt_scene_index(self._scene):
            for item in self._items:
                item.setSelected(False)
                self._group.addToGroup(item)  # type: ignore[attr-defined]
            self._group.setSelected(True)

        # Normalise members and their linked ridges to the group's layer (issue #741)
        if group_layer is not None:
            for it, _ in self._original_layers:
                it.layer_id = group_layer

        # A member HOUSE's ridge is a top-level sibling, not a Qt child. The
        # normalizer maps an owner inside a group to the GROUP, so one refresh
        # after grouping lifts the ridge above the group's fill; without it the
        # ridge keeps its pre-group z (above the house, below the new group) and
        # only its ends show (manual test 2.7).
        refresh_all = getattr(self._scene, "_update_items_z_order", None)
        if callable(refresh_all):
            refresh_all()
        if hasattr(self._scene, "_update_items_visibility"):
            self._scene._update_items_visibility()

    def undo(self) -> None:
        if self._group is None:
            return
        with rebuilt_scene_index(self._scene):
            for item in self._items:
                self._group.removeFromGroup(item)  # type: ignore[attr-defined]
                # Restore standard interaction flags cleared by addToGroup
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
                item.setSelected(True)

            # Restore original individual layers on undo (issue #741)
            for it, old_layer in self._original_layers:
                it.layer_id = old_layer

            self._scene.removeItem(self._group)
        refresh_all = getattr(self._scene, "_update_items_z_order", None)
        if callable(refresh_all):
            refresh_all()
        if hasattr(self._scene, "_update_items_visibility"):
            self._scene._update_items_visibility()


class UngroupCommand(Command):
    """Ungroup a GroupItem back into independent items."""

    def __init__(self, scene: QGraphicsScene, group: QGraphicsItem) -> None:
        from open_garden_planner.ui.canvas.group_poses import (
            MemberPose,
            can_ungroup,
            document_members,
        )

        if not can_ungroup(group):
            raise ValueError(
                "A group with an unsupported transform cannot be ungrouped."
            )
        self._scene = scene
        self._group = group
        self._items = document_members(group)
        self._before = {item: MemberPose.capture(item) for item in self._items}
        self._after = {item: pose.detached(item) for item, pose in self._before.items()}
        # The group may have been moved since its members were drawn; undo
        # gives each member back its own layer (see execute).
        self._member_layers = {
            item: getattr(item, "layer_id", None) for item in self._items
        }
        # The members' ranks before the ungroup, and the order they are drawn in the
        # group: a member drawn on ANOTHER layer joins the group's layer with its old
        # rank, which can tie with a member already there. The first execute breaks the
        # ties in the drawn order and every redo reuses those ranks (dogfood G: each
        # redo alternated between two stacking orders).
        self._ranks_before = {item: getattr(item, "stack_order", None) for item in self._items}
        self._drawn = {item: item.zValue() for item in self._items}
        self._ranks_after: dict[QGraphicsItem, int | None] | None = None

    def _settle_ranks(self) -> None:
        """Give the members on the group's layer distinct ranks, once; reuse them after."""
        if self._ranks_after is None:
            ranked = sorted(
                (item for item in self._items if getattr(item, "stack_order", None) is not None),
                key=lambda item: (item.stack_order, self._drawn[item]),  # type: ignore[attr-defined]
            )
            previous: int | None = None
            for item in ranked:
                rank = item.stack_order  # type: ignore[attr-defined]
                if previous is not None and rank <= previous:
                    rank = previous + 1
                    item.stack_order = rank  # type: ignore[attr-defined]
                previous = rank
            self._ranks_after = {
                item: getattr(item, "stack_order", None) for item in self._items
            }
        else:
            for item, rank in self._ranks_after.items():
                if hasattr(item, "stack_order"):
                    item.stack_order = rank

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Ungroup")

    def execute(self) -> None:
        group_layer = getattr(self._group, "layer_id", None)
        # Same stale-index risk as GroupCommand.execute: the members leave the
        # group and the group leaves the scene in one batch (#1031, PF-CAN-76).
        with rebuilt_scene_index(self._scene):
            for item in self._items:
                self._group.removeFromGroup(item)  # type: ignore[attr-defined]
                self._after[item].apply(item)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
                item.setSelected(True)
                # Top-level again (issue #338); keeps its pre-group stack_order
                # rank so execute() is the exact inverse of undo() -- see the
                # matching note in GroupCommand.undo above. The group's layer is
                # the one the user saw, so a member drawn on another layer joins
                # it instead of snapping back (PF-PER-27).
                if group_layer is not None and hasattr(item, "layer_id"):
                    item.layer_id = group_layer
            if group_layer is not None:
                from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridges_under

                for item in self._items:
                    for ridge in linked_ridges_under(item):
                        if hasattr(ridge, "layer_id"):
                            ridge.layer_id = group_layer
                self._settle_ranks()
            self._scene.removeItem(self._group)
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        refresh_all = getattr(self._scene, "_update_items_z_order", None)
        if callable(refresh_all):
            refresh_all()

    def undo(self) -> None:
        with rebuilt_scene_index(self._scene):
            if self._group.scene() is None:
                self._scene.addItem(self._group)
            for item in self._items:
                item.setSelected(False)
                self._group.addToGroup(item)  # type: ignore[attr-defined]
                self._before[item].apply(item)
                if hasattr(item, "layer_id"):
                    item.layer_id = self._member_layers[item]
                if hasattr(item, "stack_order"):
                    item.stack_order = self._ranks_before[item]
            self._group.setSelected(True)
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        refresh_all = getattr(self._scene, "_update_items_z_order", None)
        if callable(refresh_all):
            refresh_all()


class BooleanShapeCommand(Command):
    """Replace every source shape by one result in a single undo step.

    The original two-shape constructor stays valid; a union over a larger
    selection passes the rest as ``additional_items`` (#550).
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        item_a: QGraphicsItem,
        item_b: QGraphicsItem,
        result_item: QGraphicsItem,
        operation: str,
        *,
        additional_items: list[QGraphicsItem] | None = None,
    ) -> None:
        self._scene = scene
        self._original_items = [item_a, item_b, *(additional_items or [])]
        self._result_item = result_item
        self._operation = operation

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Boolean {operation}").format(
            operation=self._operation
        )

    def execute(self) -> None:
        for item in self._original_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        if self._result_item.scene() is None:
            self._scene.addItem(self._result_item)

    def undo(self) -> None:
        if self._result_item.scene() is not None:
            self._scene.removeItem(self._result_item)
        with _bulk_add_scope(self._scene):
            for item in self._original_items:
                if item.scene() is None:
                    self._scene.addItem(item)


class SplitShapeCommand(Command):
    """Replace one shape by the pieces on each side of a cutting line (#664).

    The source stays alive in this command for undo, exactly like
    ``BooleanShapeCommand``; execute removes it and adds the pieces in one
    undo step, undo reverses both.

    A ridge-bearing building (a house, a greenhouse) is split like any other
    shape. Its linked ``ROOF_RIDGE`` is derived geometry that names its owner,
    so the source's ridge leaves and returns with the source, and every piece
    gets its own ridge from the one construction path
    (``roof_ridge_link.build_copy_ridges``) on the first execute. A building
    without a ridge (the user deleted it: a flat roof) gives pieces without one.
    Construct the command while the source is still in the scene: that is when
    its ridge can be looked up.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        source: QGraphicsItem,
        pieces: list[QGraphicsItem],
    ) -> None:
        from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridges_under

        self._scene = scene
        self._source = source
        self._pieces = list(pieces)
        self._source_ridges: list[QGraphicsItem] = linked_ridges_under(source)
        self._piece_ridges: list[QGraphicsItem] | None = None

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Split shape")

    def execute(self) -> None:
        for ridge in self._source_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        if self._source.scene() is self._scene:
            self._scene.removeItem(self._source)
        with _bulk_add_scope(self._scene):
            for piece in self._pieces:
                if piece.scene() is None:
                    self._scene.addItem(piece)
            if self._piece_ridges is None:
                from open_garden_planner.ui.canvas.roof_ridge_link import (
                    build_copy_ridges,
                )

                self._piece_ridges = (
                    build_copy_ridges(self._pieces) if self._source_ridges else []
                )
            for ridge in self._piece_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)

    def undo(self) -> None:
        for ridge in self._piece_ridges or []:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        for piece in self._pieces:
            if piece.scene() is self._scene:
                self._scene.removeItem(piece)
        with _bulk_add_scope(self._scene):
            if self._source.scene() is None:
                self._scene.addItem(self._source)
            for ridge in self._source_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)


class ArrayAlongPathCommand(Command):
    """Place copies of an item along a path."""

    def __init__(
        self, scene: QGraphicsScene, new_items: list[QGraphicsItem]
    ) -> None:
        self._scene = scene
        self._items = list(new_items)
        self._membership: BedMembershipChange | None = None
        self._copy_ridges: list[QGraphicsItem] = []
        self._copy_ridges_built = False

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Array along path ({count} copies)").format(
            count=len(self._items)
        )

    def execute(self) -> None:
        if self._membership is None:
            self._membership = _membership_for_added_items(
                self._scene, self._items, clear_inherited=True
            )
        with _bulk_add_scope(self._scene):
            for item in self._items:
                if item.scene() is None:
                    self._scene.addItem(item)
        from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

        if not self._copy_ridges_built:
            self._copy_ridges_built = True
            self._copy_ridges = build_copy_ridges(self._items)
        with _bulk_add_scope(self._scene):
            for ridge in self._copy_ridges:
                if ridge.scene() is None:
                    self._scene.addItem(ridge)
        if self._membership is not None:
            self._membership.reconcile()

    def undo(self) -> None:
        for ridge in self._copy_ridges:
            if ridge.scene() is self._scene:
                self._scene.removeItem(ridge)
        # Members of a copied group leave with it (see CreateItemsCommand.undo).
        for item in _walk_groups(self._items):
            _detach_from_parent(self._scene, item)
        for item in self._items:
            if item.scene() is not None:
                self._scene.removeItem(item)
        if self._membership is not None:
            self._membership.restore()


class MoveToLayerCommand(Command):
    """Move one or more scene items to a different layer (undoable).

    Snapshots each item's current ``layer_id`` AND ``stack_order`` at
    construction time so that undo restores every item to its individual
    original layer and rank, even when items come from different layers
    before the move.

    Items that are already in the target layer are left completely alone on
    execute -- no ``layer_id`` write, no rank reassignment -- so re-selecting
    an item's current layer (e.g. via the Properties panel combo) is a true
    no-op rather than silently bumping it to the top (issue #338).
    """

    def __init__(
        self,
        items: list[QGraphicsItem],
        target_layer_id: UUID,
        scene: QGraphicsScene,
        target_layer_name: str,
    ) -> None:
        """Initialise the command.

        Args:
            items: Items to move (must have a ``layer_id`` attribute).
            target_layer_id: UUID of the destination layer.
            scene: The canvas scene (used to refresh visibility and z-order).
            target_layer_name: Human-readable name of the target layer
                (used in the undo description only; not looked up at undo time).
        """
        # Snapshot (item, original_layer_id, original_stack_order) at
        # construction - before any move.
        moves: list[tuple[QGraphicsItem, UUID | None, int | None]] = [
            (item, getattr(item, "layer_id", None), getattr(item, "stack_order", None))
            for item in items
        ]
        # The description names what the user selected, not the derived ridge
        # appended below (otherwise moving one house reads "Move 2 items").
        self._user_move_count = len(moves)
        # A linked ROOF_RIDGE is a sibling, not a child: without this it stays
        # on the house's old layer and can be hidden with it (review P2 of #690).
        # The tree walk covers a nested HOUSE when a caller passes the group.
        from open_garden_planner.ui.canvas.roof_ridge_link import (
            linked_ridges_under,
        )

        known = {id(item) for item, _, _ in moves}
        # A group is ONE layered unit for the user. Its members keep the layer
        # they were drawn on in old plans, so move the whole Qt subtree with
        # the group as well: hiding either layer and ungrouping then agree
        # with what was on screen (manual test 2.7 of PR #713).
        from open_garden_planner.ui.canvas.items.group_item import selection_tree

        members: list[tuple[QGraphicsItem, UUID | None]] = []
        for item, _layer, _rank in list(moves):
            for child in selection_tree([item])[1:]:
                if id(child) not in known and hasattr(child, "layer_id"):
                    members.append((child, child.layer_id))
                    known.add(id(child))
        for item, _layer, _rank in list(moves):
            for ridge in linked_ridges_under(item):
                if id(ridge) not in known:
                    moves.append((ridge, getattr(ridge, "layer_id", None),
                                  getattr(ridge, "stack_order", None)))
                    known.add(id(ridge))
        self._moves = moves
        self._members = members
        self._target_layer_id = target_layer_id
        self._scene = scene
        self._target_layer_name = target_layer_name

    @property
    def description(self) -> str:
        n = self._user_move_count
        return QCoreApplication.translate(
            "Commands", "Move {count} item(s) to layer '{name}'"
        ).format(count=n, name=self._target_layer_name)

    def execute(self) -> None:
        """Move items whose layer actually changes to the target layer, on top.

        Items already in the target layer are skipped entirely — they keep
        their existing rank (issue #338). The items that DO change layer are
        ranked above everything already in the target layer, in their
        current bottom-to-top order (so a multi-selection spanning several
        source layers still lands in a sensible relative order).

        Every item in ``changing`` gets its ``layer_id`` written — even one
        that, for whatever reason, isn't currently in ``self._scene``. Scene
        order is used ONLY to decide the rank sequence for the (normal)
        case of items that are in the scene; an item not found there still
        gets moved and ranked, just appended after the ones that are, in
        their original ``self._moves`` order. Without this, such an item
        would be silently skipped here while :meth:`undo` restores it
        unconditionally — execute() must stay the exact inverse of undo()
        (issue #338 review P2).
        """
        changing = [
            item
            for item, old_layer_id, _ in self._moves
            if old_layer_id != self._target_layer_id
        ]
        if changing:
            next_stack_order = getattr(self._scene, "_next_stack_order", None)
            max_rank = (
                next_stack_order(self._target_layer_id) - STACK_STEP
                if callable(next_stack_order)
                else 0
            )
            changing_ids = {id(item) for item in changing}
            in_scene_order = [
                item
                for item in reversed(self._scene.items())
                if id(item) in changing_ids
            ]
            in_scene_ids = {id(item) for item in in_scene_order}
            not_in_scene = [item for item in changing if id(item) not in in_scene_ids]
            bottom_to_top = in_scene_order + not_in_scene
            for k, item in enumerate(bottom_to_top, start=1):
                cast(Any, item).layer_id = self._target_layer_id
                if hasattr(item, "stack_order"):
                    item.stack_order = max_rank + STACK_STEP * k
        for item, old_layer_id in self._members:
            if old_layer_id != self._target_layer_id:
                cast(Any, item).layer_id = self._target_layer_id
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]

    def undo(self) -> None:
        """Restore each item to its original layer and rank; refresh scene visuals."""
        for item, old_layer_id, old_stack_order in self._moves:
            cast(Any, item).layer_id = old_layer_id
            if hasattr(item, "stack_order"):
                item.stack_order = old_stack_order
        for item, old_layer_id in self._members:
            cast(Any, item).layer_id = old_layer_id
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]


class AddLayerCommand(Command):
    """Add a new layer at the top of the layer order and activate it (undoable).

    Implements the user-facing "Add Layer" behavior (FR-LAYER-08 / issue #201):
    the layer is inserted at list index 0, which ``reorder_layers`` maps to the
    highest z_order, and becomes the active layer so newly drawn elements land
    on it. Undo restores the previous order, the exact per-layer z_orders
    (imported layers may carry z_orders that do not match the position
    formula), and the previously active layer.
    """

    def __init__(self, scene: QGraphicsScene, layer: "Layer") -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            layer: The (not yet added) layer to insert at the top.
        """
        self._scene = scene
        self._layer = layer
        self._prev_active: Layer | None = scene.active_layer  # type: ignore[attr-defined]
        self._prev_z: list[tuple[Layer, int]] = [
            (lyr, lyr.z_order)
            for lyr in scene.layers  # type: ignore[attr-defined]
        ]

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add layer '{name}'").format(
            name=self._layer.name
        )

    def execute(self) -> None:
        """Insert the layer at the top of the order and make it active."""
        layers = self._scene.layers  # type: ignore[attr-defined]
        if self._layer not in layers:
            layers.insert(0, self._layer)
        # reorder_layers recomputes z_order from list position (index 0 = top),
        # emits layers_changed and refreshes item stacking.
        self._scene.reorder_layers(layers)  # type: ignore[attr-defined]
        self._scene.set_active_layer(self._layer)  # type: ignore[attr-defined]

    def undo(self) -> None:
        """Remove the layer and restore previous z_orders and active layer."""
        layers = self._scene.layers  # type: ignore[attr-defined]
        if self._layer in layers:
            layers.remove(self._layer)
        for lyr, z in self._prev_z:
            lyr.z_order = z
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]
        # Last on purpose: the layers_changed-driven panel rebuild may select a
        # fallback row; restoring the active layer afterwards wins and re-syncs
        # the panel selection via active_layer_changed.
        self._scene.set_active_layer(self._prev_active)  # type: ignore[attr-defined]


class AddImportedLayersCommand(Command):
    """Append the layers a file import brings, at the bottom of the order (undoable).

    The layer half of the DXF import's ONE undo step (#823): ``CompoundCommand`` runs
    it before the ``CreateItemsCommand`` that places the items on those layers, and
    undoes it after. It is ``CanvasScene.add_layer``'s placement (appended, the layer's
    own ``z_order`` kept) and, unlike ``AddLayerCommand``, it neither activates a layer
    nor re-numbers the others: an import must not change which layer the user draws on.
    """

    def __init__(self, scene: QGraphicsScene, layers: Sequence["Layer"]) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            layers: The (not yet added) layers, in the order they are appended.
        """
        self._scene = scene
        self._layers = tuple(layers)
        #: The active layer when the layers came in (``execute``): the one undo returns
        #: to when the user has since activated an imported layer.
        self._active_at_execute: Layer | None = None

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add imported layers")

    def execute(self) -> None:
        """Append the layers, in order, that the scene does not hold yet."""
        self._active_at_execute = self._scene.active_layer  # type: ignore[attr-defined]
        for layer in self._layers:
            if layer not in self._scene.layers:  # type: ignore[attr-defined]
                self._scene.add_layer(layer)  # type: ignore[attr-defined]

    def undo(self) -> None:
        """Take the layers out again.

        An imported layer the user made active meanwhile is not left active (the plan
        would draw on, and save a ``layer_id`` of, a layer it no longer has): the
        active layer goes back to the one active at the import, as
        ``CanvasScene.remove_layer`` and ``AddLayerCommand.undo`` repair it.
        """
        layers = self._scene.layers  # type: ignore[attr-defined]
        for layer in self._layers:
            if layer in layers:
                layers.remove(layer)
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]
        if self._scene.active_layer in self._layers:  # type: ignore[attr-defined]
            fallback = self._active_at_execute
            if fallback not in layers:
                fallback = layers[0] if layers else None
            self._scene.set_active_layer(fallback)  # type: ignore[attr-defined]


class DeleteLayerCommand(Command):
    """Delete a layer, moving its items to a replacement layer (undoable).

    Mirrors ``CanvasScene.remove_layer`` (same replacement-layer rule, no
    recompute of survivor z_orders) but snapshots enough state to restore the
    layer at its original index, give the moved items back their original
    ``layer_id``, and reinstate the previously active layer on undo.

    The caller must guarantee the scene has at least two layers.
    """

    def __init__(self, scene: QGraphicsScene, layer_id: UUID) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            layer_id: ID of the layer to delete (must exist).
        """
        self._scene = scene
        layer = scene.get_layer_by_id(layer_id)  # type: ignore[attr-defined]
        if layer is None:
            raise ValueError(f"No layer with id {layer_id}")
        self._layer: Layer = layer
        layers = scene.layers  # type: ignore[attr-defined]
        self._index: int = layers.index(layer)
        # Same replacement rule as CanvasScene.remove_layer.
        replacement = scene.get_layer_replacement(layer_id)  # type: ignore[attr-defined]
        if replacement is None:
            raise ValueError(
                f"Cannot delete layer {layer.name!r}: it is the plan's only layer."
            )
        self._replacement: Layer = replacement
        if self._replacement.locked:
            raise ValueError(
                f"Cannot delete layer {layer.name!r}: its replacement layer "
                f"{self._replacement.name!r} is locked. Unlock the replacement "
                "layer first."
            )
        self._prev_active: Layer | None = scene.active_layer  # type: ignore[attr-defined]
        self._moved_items: list[QGraphicsItem] = []

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete layer '{name}'").format(
            name=self._layer.name
        )

    def execute(self) -> None:
        """Move the layer's items to the replacement layer and remove it."""
        # Revalidate on every execution, including redo. Layer locks can change
        # while the command is sitting on the redo stack.
        if self._replacement.locked:
            raise ValueError(
                f"Cannot delete layer {self._layer.name!r}: its replacement layer "
                f"{self._replacement.name!r} is locked. Unlock the replacement "
                "layer first."
            )
        # Re-capture on every execute (incl. redo): the linear stack guarantees
        # the same items are back on this layer by the time a redo runs.
        self._moved_items = [
            item
            for item in self._scene.items()
            if getattr(item, "layer_id", None) == self._layer.id
        ]
        for item in self._moved_items:
            item.layer_id = self._replacement.id
        layers = self._scene.layers  # type: ignore[attr-defined]
        if self._layer in layers:
            layers.remove(self._layer)
        if self._scene.active_layer is self._layer:  # type: ignore[attr-defined]
            self._scene.set_active_layer(self._replacement)  # type: ignore[attr-defined]
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]

    def undo(self) -> None:
        """Re-insert the layer, restore item assignments and active layer."""
        layers = self._scene.layers  # type: ignore[attr-defined]
        if self._layer not in layers:
            layers.insert(min(self._index, len(layers)), self._layer)
        for item in self._moved_items:
            item.layer_id = self._layer.id
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]
        self._scene._update_items_visibility()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]
        self._scene.set_active_layer(self._prev_active)  # type: ignore[attr-defined]


class RenameLayerCommand(Command):
    """Rename a layer (undoable)."""

    def __init__(self, scene: QGraphicsScene, layer: "Layer", new_name: str) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            layer: The layer to rename (its current name is snapshotted).
            new_name: The new layer name.
        """
        self._scene = scene
        self._layer = layer
        self._old_name = layer.name
        self._new_name = new_name

    @property
    def description(self) -> str:
        return QCoreApplication.translate(
            "Commands", "Rename layer to '{name}'"
        ).format(name=self._new_name)

    def execute(self) -> None:
        self._layer.name = self._new_name
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]

    def undo(self) -> None:
        self._layer.name = self._old_name
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]


class ReorderLayersCommand(Command):
    """Reorder the layer stack (undoable).

    Undo restores the exact previous order AND each layer's exact previous
    z_order rather than recomputing from position — imported layers (e.g. DXF)
    may carry z_orders that do not match the ``len - 1 - index`` formula.
    """

    def __init__(self, scene: QGraphicsScene, new_order: list["Layer"]) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            new_order: The new layer order (first in list = top).
        """
        self._scene = scene
        self._new_order = list(new_order)
        self._old_state: list[tuple[Layer, int]] = [
            (lyr, lyr.z_order)
            for lyr in scene.layers  # type: ignore[attr-defined]
        ]

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Reorder layers")

    def execute(self) -> None:
        self._scene.reorder_layers(list(self._new_order))  # type: ignore[attr-defined]

    def undo(self) -> None:
        self._scene._layers = [lyr for lyr, _ in self._old_state]  # type: ignore[attr-defined]
        for lyr, z in self._old_state:
            lyr.z_order = z
        self._scene.layers_changed.emit()  # type: ignore[attr-defined]
        self._scene._update_items_z_order()  # type: ignore[attr-defined]


class ArrangeItemsCommand(Command):
    """Reorder one or more layers' per-item stacking order (undoable, issue #338).

    Modelled on :class:`ReorderLayersCommand`: takes the already-computed new
    bottom-to-top order for each affected layer, plus a pre-translated
    description (the :class:`AlignItemsCommand` idiom -- the caller picks the
    wording for "bring to front" vs "send backward" etc., this command only
    applies it).

    Snapshots **every** top-level item's current ``stack_order`` in every
    affected layer, not just the ones that visibly move: ``normalize_order``'s
    child-above-parent clamp means an item that wasn't part of the selected
    block can still end up with a different rank once the layer is
    renumbered, so undo must restore the whole layer's ranks, not just the
    block's.

    ``ui/canvas/arrange.py::build_arrange_command`` is the one seam that
    computes *new_orders* and constructs this command -- every UI surface
    (menu, context menu, properties panel, agent tool) shares that seam
    rather than building a competing command here.
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        new_orders: dict[UUID, list[QGraphicsItem]],
        description_text: str,
        *,
        english_description: str | None = None,
    ) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene (used to snapshot ranks and refresh
                z-values).
            new_orders: For each affected layer id, that layer's new
                bottom-to-top item order.
            description_text: Already-translated description for the undo
                menu; callers should pass a tr()/translate() result.
            english_description: Optional untranslated English description for Agent API results (#1112).
        """
        self._scene = scene
        self._new_orders: dict[UUID, list[QGraphicsItem]] = {
            layer_id: list(items) for layer_id, items in new_orders.items()
        }
        self._description_text = description_text
        self._english_description = english_description
        # Snapshot the CURRENT rank of every top-level item in every
        # affected layer -- before execute() renumbers anything.
        self._old_ranks: dict[QGraphicsItem, int | None] = {}
        normalized_layer_order = scene._normalized_layer_order  # type: ignore[attr-defined]
        for layer_id in self._new_orders:
            for item in normalized_layer_order(layer_id):
                self._old_ranks[item] = getattr(item, "stack_order", None)

    @property
    def description(self) -> str:
        """Human-readable description."""
        return self._description_text

    @property
    def english_description(self) -> str:
        """Stable English description for the Agent API (#1112)."""
        return self._english_description or self._description_text

    def execute(self) -> None:
        """Renumber each affected layer's items to STACK_STEP multiples."""
        for items in self._new_orders.values():
            for i, item in enumerate(items):
                if hasattr(item, "stack_order"):
                    item.stack_order = (i + 1) * STACK_STEP
        self._scene._update_items_z_order()  # type: ignore[attr-defined]

    def undo(self) -> None:
        """Restore every snapshotted item's previous ``stack_order``."""
        for item, old_rank in self._old_ranks.items():
            if hasattr(item, "stack_order"):
                item.stack_order = old_rank
        self._scene._update_items_z_order()  # type: ignore[attr-defined]


class SetLayerPropertyCommand(Command):
    """Set a layer's ``visible``, ``locked`` or ``opacity`` property (undoable).

    Delegates to the existing CanvasScene setters, which mutate the layer,
    refresh item visibility/selectability/opacity, and emit ``layers_changed``
    (rebuilding the layers panel so icons and the opacity slider follow).
    """

    _SETTERS = {
        "visible": "update_layer_visibility",
        "locked": "update_layer_lock",
        "opacity": "update_layer_opacity",
    }

    def __init__(
        self,
        scene: QGraphicsScene,
        layer: "Layer",
        prop: str,
        old_value: Any,
        new_value: Any,
    ) -> None:
        """Initialise the command.

        Args:
            scene: The canvas scene.
            layer: The layer to modify.
            prop: One of ``"visible"``, ``"locked"``, ``"opacity"``.
            old_value: The property value before the change.
            new_value: The property value to apply.
        """
        if prop not in self._SETTERS:
            raise ValueError(f"Unsupported layer property: {prop}")
        self._scene = scene
        self._layer = layer
        self._prop = prop
        self._old_value = old_value
        self._new_value = new_value

    @property
    def description(self) -> str:
        name = self._layer.name
        if self._prop == "visible":
            if self._new_value:
                return QCoreApplication.translate(
                    "Commands", "Show layer '{name}'"
                ).format(name=name)
            return QCoreApplication.translate(
                "Commands", "Hide layer '{name}'"
            ).format(name=name)
        if self._prop == "locked":
            if self._new_value:
                return QCoreApplication.translate(
                    "Commands", "Lock layer '{name}'"
                ).format(name=name)
            return QCoreApplication.translate(
                "Commands", "Unlock layer '{name}'"
            ).format(name=name)
        return QCoreApplication.translate(
            "Commands", "Set opacity of layer '{name}' to {pct}%"
        ).format(name=name, pct=round(self._new_value * 100))

    def _apply(self, value: Any) -> None:
        setter = getattr(self._scene, self._SETTERS[self._prop])
        setter(self._layer.id, value)

    def execute(self) -> None:
        self._apply(self._new_value)

    def undo(self) -> None:
        self._apply(self._old_value)


class TrimPolylineCommand(Command):
    """Remove a sub-segment from a PolylineItem, replacing it with 0–2 new pieces."""

    def __init__(
        self,
        scene: QGraphicsScene,
        original_item: QGraphicsItem,
        new_pieces: list[QGraphicsItem],
    ) -> None:
        """Initialize.

        Args:
            scene: The canvas scene.
            original_item: The polyline being trimmed (currently in scene).
            new_pieces: Replacement polyline(s) with trimmed geometry and
                        identical styling. May be empty if the entire item
                        is consumed by the trim.
        """
        self._scene = scene
        self._original = original_item
        self._pieces = list(new_pieces)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Trim polyline")

    def execute(self) -> None:
        if self._original.scene() is not None:
            self._scene.removeItem(self._original)
        for piece in self._pieces:
            if piece.scene() is None:
                self._scene.addItem(piece)

    def undo(self) -> None:
        for piece in self._pieces:
            if piece.scene() is not None:
                self._scene.removeItem(piece)
        if self._original.scene() is None:
            self._scene.addItem(self._original)


class TrimPolygonCommand(Command):
    """Trim a polygon edge, replacing the PolygonItem with an open PolylineItem."""

    def __init__(
        self,
        scene: QGraphicsScene,
        original_polygon: QGraphicsItem,
        result_polyline: QGraphicsItem,
        *,
        linked_ridge: QGraphicsItem | None = None,
    ) -> None:
        """Initialize.

        Args:
            scene: The canvas scene.
            original_polygon: The polygon being trimmed (currently in scene).
            result_polyline: Open polyline wrapping the remaining perimeter.
            linked_ridge: A HOUSE's derived roof ridge, which stops existing
                when the closed house becomes an open fence. Removed and
                restored in this same undo step.
        """
        self._scene = scene
        self._polygon = original_polygon
        self._polyline = result_polyline
        self._linked_ridge = linked_ridge
        self._ridge_constraints: list[Command] = []

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Trim polygon edge")

    def execute(self) -> None:
        if self._polygon.scene() is not None:
            self._scene.removeItem(self._polygon)
        if self._linked_ridge is not None and self._linked_ridge.scene() is not None:
            _capture_and_remove_constraints(
                self._scene, self._linked_ridge, self._ridge_constraints
            )
            self._scene.removeItem(self._linked_ridge)
        if self._polyline.scene() is None:
            self._scene.addItem(self._polyline)

    def undo(self) -> None:
        if self._polyline.scene() is not None:
            self._scene.removeItem(self._polyline)
        if self._polygon.scene() is None:
            self._scene.addItem(self._polygon)
        if self._linked_ridge is not None and self._linked_ridge.scene() is None:
            self._scene.addItem(self._linked_ridge)
            _restore_constraints(self._ridge_constraints)


class TrimRectangleCommand(TrimPolygonCommand):
    """Trim a rectangle edge, replacing the RectangleItem with an open PolylineItem."""

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Trim rectangle edge")


class ExtendPolylineCommand(Command):
    """Extend a PolylineItem endpoint to a new point (item-local coordinates)."""

    def __init__(
        self,
        item: QGraphicsItem,
        endpoint_index: int,
        new_end_local: QPointF,
    ) -> None:
        """Initialize.

        Args:
            item: The PolylineItem to extend.
            endpoint_index: 0 to prepend to start, -1 (or last index) to append to end.
            new_end_local: New endpoint in item-local coordinates.
        """
        self._item = item
        self._endpoint_index = endpoint_index
        self._new_end = new_end_local
        self._old_points: list[QPointF] = item.points  # type: ignore[attr-defined]

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Extend polyline")

    def execute(self) -> None:
        pts = self._item.points  # type: ignore[attr-defined]
        if self._endpoint_index == 0:
            pts.insert(0, self._new_end)
        else:
            pts.append(self._new_end)
        self._item._points = pts  # type: ignore[attr-defined]
        self._item._rebuild_path()  # type: ignore[attr-defined]

    def undo(self) -> None:
        self._item._points = list(self._old_points)  # type: ignore[attr-defined]
        self._item._rebuild_path()  # type: ignore[attr-defined]


# ────────────────────────────────────────────────────────────────────────────
# Fillet / Chamfer corner commands (Phase 13 Package B — US-B3)
# ────────────────────────────────────────────────────────────────────────────


class _CornerReplacementCommand(Command):
    """Swap a corner-edited item and keep indexed constraint anchors honest.

    Both fillet and chamfer replace one vertex with several.  The replacement
    keeps the source UUID (``inherit_item_identity``), so the graph still finds
    its constraints; the later indexed anchors must shift by the inserted count.
    Capturing the topology state before the first application makes undo an
    exact restore, and redo re-applies the same shift (round-5/6 reviews of
    #668/#670; the old item-wide refusal that avoided this shift is replaced by
    the corner-scoped check in ``corner_edit_base``).
    """

    def __init__(
        self,
        scene: QGraphicsScene,
        original_item: QGraphicsItem,
        new_item: QGraphicsItem,
        *,
        vertex_index: int,
        inserted_count: int,
    ) -> None:
        self._scene = scene
        self._original = original_item
        self._new = new_item
        self._vertex_index = vertex_index
        self._inserted_count = inserted_count
        from open_garden_planner.ui.canvas.items.rectangle_item import (
            RectangleItem,
        )
        from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge

        self._rectangle = isinstance(original_item, RectangleItem)
        # A rounded/bevelled corner changes a polygon's outline, so a HOUSE's
        # derived ridge must follow the replacement — including on redo.
        self._linked_ridge = linked_ridge(original_item)
        graph = getattr(scene, "constraint_graph", None)
        item_id = getattr(original_item, "item_id", None)
        self._graph = graph
        self._item_id = item_id
        self._topology = (
            graph.capture_topology_state(item_id)
            if graph is not None and item_id is not None
            else None
        )

    def execute(self) -> None:
        if self._original.scene() is not None:
            self._scene.removeItem(self._original)
        if self._new.scene() is None:
            self._scene.addItem(self._new)
        if self._linked_ridge is not None:
            from open_garden_planner.ui.canvas.roof_ridge_link import (
                update_linked_ridge,
            )

            update_linked_ridge(self._new)
        if self._graph is not None and self._topology is not None:
            self._graph.apply_corner_edit(
                self._item_id,
                self._vertex_index,
                self._inserted_count,
                rectangle=self._rectangle,
            )

    def undo(self) -> None:
        if self._new.scene() is not None:
            self._scene.removeItem(self._new)
        if self._original.scene() is None:
            self._scene.addItem(self._original)
        if self._linked_ridge is not None:
            from open_garden_planner.ui.canvas.roof_ridge_link import (
                update_linked_ridge,
            )

            update_linked_ridge(self._original)
        if self._graph is not None and self._topology is not None:
            self._graph.restore_topology_state(self._topology)


class FilletCornerCommand(_CornerReplacementCommand):
    """Round one corner of a polyline / polygon / rectangle.

    The arc is baked into the host's vertex list (sampled at
    ``cad_geometry.FILLET_ARC_TOLERANCE_CM``); the host is replaced whole so a
    rectangle can become a polygon, and undo restores the original object.
    There is no second item to leave behind when the host moves (owner manual
    test 2026-10-31).
    """

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Fillet corner")


class ChamferCornerCommand(_CornerReplacementCommand):
    """Bevel one corner of a polyline / polygon / rectangle with a straight cut.

    Like ``FilletCornerCommand`` with the two cut-points as the replacement.
    """

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Chamfer corner")


class AddSoilTestCommand(Command):
    """Add a soil test record to a bed (or the global default) — undoable.

    Snapshots the prior history dict on construction so undo restores the
    exact pre-state (including absence of any history when this is the first
    record for the target).
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record: "Any",
    ) -> None:
        """Initialise.

        Args:
            project_manager: The ``ProjectManager`` holding the soil test state.
            target_id: Bed UUID string or the literal ``"global"``.
            record: A ``SoilTestRecord`` instance to append.
        """
        from open_garden_planner.models.soil_test import SoilTestHistory

        self._pm = project_manager
        self._target_id = target_id
        self._record = record
        self._SoilTestHistory = SoilTestHistory
        # Snapshot the prior history dict (or None if no history existed yet)
        existing = self._pm.soil_tests.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add soil test")

    def execute(self) -> None:
        # Build the new history from the prior snapshot (or fresh) + the new record
        if self._prior_history_dict is None:
            history = self._SoilTestHistory(target_id=self._target_id)
        else:
            history = self._SoilTestHistory.from_dict(self._prior_history_dict)
        if not any(r.id == self._record.id for r in history.records):
            history.records.append(self._record)
        self._pm.set_soil_test_history(self._target_id, history)

    def undo(self) -> None:
        # Restore (or delete) the prior snapshot
        self._pm.restore_soil_test_history(self._target_id, self._prior_history_dict)


class EditSoilTestCommand(Command):
    """Edit an existing soil test record — undoable (US-12.10 issue #171).

    Snapshots the prior history dict on construction so undo restores the
    exact pre-state. The record is matched by ``record.id``; if the id is
    not present, execute is a no-op (defensive — should not happen via UI).
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        new_record: "Any",
    ) -> None:
        from open_garden_planner.models.soil_test import SoilTestHistory

        self._pm = project_manager
        self._target_id = target_id
        self._new_record = new_record
        self._SoilTestHistory = SoilTestHistory
        existing = self._pm.soil_tests.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit soil test")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._SoilTestHistory.from_dict(self._prior_history_dict)
        for idx, r in enumerate(history.records):
            if r.id == self._new_record.id:
                history.records[idx] = self._new_record
                break
        else:
            return  # id not found; nothing to edit
        self._pm.set_soil_test_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.restore_soil_test_history(self._target_id, self._prior_history_dict)


class DeleteSoilTestCommand(Command):
    """Delete a soil test record from a bed's history — undoable (US-12.10 issue #171).

    Snapshots the prior history dict on construction so undo restores the
    deleted record at its original list position.
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record_id: str,
    ) -> None:
        from open_garden_planner.models.soil_test import SoilTestHistory

        self._pm = project_manager
        self._target_id = target_id
        self._record_id = record_id
        self._SoilTestHistory = SoilTestHistory
        existing = self._pm.soil_tests.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete soil test")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._SoilTestHistory.from_dict(self._prior_history_dict)
        history.records = [r for r in history.records if r.id != self._record_id]
        self._pm.set_soil_test_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.restore_soil_test_history(self._target_id, self._prior_history_dict)


class AddPestLogCommand(Command):
    """Add a pest/disease log record to a target — undoable (US-12.7).

    Snapshots the prior history dict on construction so undo restores the
    exact pre-state (including absence of any history when this is the first
    record for the target).
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record: "Any",
    ) -> None:
        from open_garden_planner.models.pest_log import PestLogHistory

        self._pm = project_manager
        self._target_id = target_id
        self._record = record
        self._PestLogHistory = PestLogHistory
        existing = self._pm.pest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add pest/disease log")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            history = self._PestLogHistory(target_id=self._target_id)
        else:
            history = self._PestLogHistory.from_dict(self._prior_history_dict)
        if not any(r.id == self._record.id for r in history.records):
            history.records.append(self._record)
        self._pm.set_pest_log_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.restore_pest_log_history(self._target_id, self._prior_history_dict)


class EditPestLogCommand(Command):
    """Edit an existing pest/disease log record — undoable (US-12.7).

    Matches the record by ``record.id``; if absent, execute is a no-op.
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        new_record: "Any",
    ) -> None:
        from open_garden_planner.models.pest_log import PestLogHistory

        self._pm = project_manager
        self._target_id = target_id
        self._new_record = new_record
        self._PestLogHistory = PestLogHistory
        existing = self._pm.pest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit pest/disease log")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._PestLogHistory.from_dict(self._prior_history_dict)
        for idx, r in enumerate(history.records):
            if r.id == self._new_record.id:
                history.records[idx] = self._new_record
                break
        else:
            return
        self._pm.set_pest_log_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.restore_pest_log_history(self._target_id, self._prior_history_dict)


class DeletePestLogCommand(Command):
    """Delete a pest/disease log record from a target's history — undoable (US-12.7)."""

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record_id: str,
    ) -> None:
        from open_garden_planner.models.pest_log import PestLogHistory

        self._pm = project_manager
        self._target_id = target_id
        self._record_id = record_id
        self._PestLogHistory = PestLogHistory
        existing = self._pm.pest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete pest/disease log")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._PestLogHistory.from_dict(self._prior_history_dict)
        history.records = [r for r in history.records if r.id != self._record_id]
        self._pm.set_pest_log_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.restore_pest_log_history(self._target_id, self._prior_history_dict)


def _harvest_note_text(record: "Any", species_name: str) -> str:
    """Build the summary text for a harvest's linked journal note (US-C1)."""
    qty = format_trimmed(record.quantity)
    if species_name:
        return QCoreApplication.translate(
            "HarvestJournal", "Harvested {qty} {unit} of {name}"
        ).format(qty=qty, unit=harvest_unit_label(record.unit), name=species_name)
    return QCoreApplication.translate(
        "HarvestJournal", "Harvested {qty} {unit}"
    ).format(qty=qty, unit=harvest_unit_label(record.unit))


class AddHarvestRecordCommand(Command):
    """Add a harvest record to a target — undoable (US-C1, #188).

    Snapshots the prior history dict so undo restores the exact pre-state. Also
    creates a pin-less garden-journal note tagged ``harvest`` summarising the
    entry, so the harvest surfaces in the journal without dropping a canvas pin.
    Undo removes both the record and its linked note.
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record: "Any",
        species_key: str = "",
        species_name: str = "",
    ) -> None:
        from open_garden_planner.models.harvest_log import HarvestHistory
        from open_garden_planner.models.journal_note import JournalNote

        self._pm = project_manager
        self._target_id = target_id
        self._record = record
        self._species_key = species_key
        self._species_name = species_name
        self._HarvestHistory = HarvestHistory
        existing = self._pm.harvest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )
        # Build the linked pin-less journal note once so redo re-applies the
        # same note (and undo can delete it by id).
        note = JournalNote(
            date=record.date,
            text=_harvest_note_text(record, species_name),
            tags=["harvest"],
        )
        self._note = note
        record.journal_note_id = note.id

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add harvest entry")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            history = self._HarvestHistory(target_id=self._target_id)
        else:
            history = self._HarvestHistory.from_dict(self._prior_history_dict)
        if self._species_key:
            history.species_key = self._species_key
        if self._species_name:
            history.species_name = self._species_name
        if not any(r.id == self._record.id for r in history.records):
            history.records.append(self._record)
        self._pm.set_journal_note(self._note)
        self._pm.set_harvest_history(self._target_id, history)

    def undo(self) -> None:
        self._pm.delete_journal_note(self._note.id)
        self._pm.restore_harvest_history(self._target_id, self._prior_history_dict)


class EditHarvestRecordCommand(Command):
    """Edit an existing harvest record — undoable (US-C1).

    Matches the record by ``record.id``; if absent, execute is a no-op. Keeps
    the linked journal note's date + summary text in sync.
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        new_record: "Any",
    ) -> None:
        from open_garden_planner.models.harvest_log import HarvestHistory

        self._pm = project_manager
        self._target_id = target_id
        self._new_record = new_record
        self._HarvestHistory = HarvestHistory
        existing = self._pm.harvest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )
        self._note_id: str | None = new_record.journal_note_id
        prior_note = (
            self._pm.garden_journal_notes.get(self._note_id) if self._note_id else None
        )
        self._prior_note_dict: dict[str, Any] | None = (
            dict(prior_note) if prior_note is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit harvest entry")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._HarvestHistory.from_dict(self._prior_history_dict)
        for idx, r in enumerate(history.records):
            if r.id == self._new_record.id:
                history.records[idx] = self._new_record
                break
        else:
            return
        self._pm.set_harvest_history(self._target_id, history)
        if self._note_id:
            note = self._pm.get_journal_note(self._note_id)
            if note is not None:
                note.date = self._new_record.date
                note.text = _harvest_note_text(
                    self._new_record, history.species_name
                )
                self._pm.set_journal_note(note)

    def undo(self) -> None:
        self._pm.restore_harvest_history(self._target_id, self._prior_history_dict)
        if self._note_id:
            self._pm.restore_journal_note(self._note_id, self._prior_note_dict)


class DeleteHarvestRecordCommand(Command):
    """Delete a harvest record from a target's history — undoable (US-C1).

    Also removes the record's linked journal note. Undo restores both.
    """

    def __init__(
        self,
        project_manager: "Any",
        target_id: str,
        record_id: str,
    ) -> None:
        from open_garden_planner.models.harvest_log import HarvestHistory

        self._pm = project_manager
        self._target_id = target_id
        self._record_id = record_id
        self._HarvestHistory = HarvestHistory
        existing = self._pm.harvest_logs.get(target_id)
        self._prior_history_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )
        # Find the linked journal note id from the prior snapshot.
        self._note_id: str | None = None
        self._prior_note_dict: dict[str, Any] | None = None
        if self._prior_history_dict is not None:
            for raw in self._prior_history_dict.get("records", []):
                if raw.get("id") == record_id:
                    self._note_id = raw.get("journal_note_id")
                    break
            if self._note_id:
                prior_note = self._pm.garden_journal_notes.get(self._note_id)
                self._prior_note_dict = (
                    dict(prior_note) if prior_note is not None else None
                )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete harvest entry")

    def execute(self) -> None:
        if self._prior_history_dict is None:
            return
        history = self._HarvestHistory.from_dict(self._prior_history_dict)
        history.records = [r for r in history.records if r.id != self._record_id]
        if history.records:
            self._pm.set_harvest_history(self._target_id, history)
        else:
            # Drop the whole key rather than leave a phantom empty history.
            self._pm.restore_harvest_history(self._target_id, None)
        if self._note_id:
            self._pm.delete_journal_note(self._note_id)

    def undo(self) -> None:
        self._pm.restore_harvest_history(self._target_id, self._prior_history_dict)
        if self._note_id:
            self._pm.restore_journal_note(self._note_id, self._prior_note_dict)


class SetSuccessionPlanCommand(Command):
    """Replace the succession plan for a bed atomically — undoable (US-12.8).

    Snapshots the prior plan dict on construction so undo restores the
    previous state exactly. ``new_plan`` is a ``SuccessionPlan`` instance;
    passing ``None`` deletes the plan for the bed.
    """

    def __init__(
        self,
        project_manager: "Any",
        bed_id: str,
        new_plan: "Any",  # SuccessionPlan | None
    ) -> None:
        self._pm = project_manager
        self._bed_id = bed_id
        self._new: dict[str, Any] | None = (
            new_plan.to_dict() if new_plan is not None else None
        )
        existing = self._pm.succession_plans.get(bed_id)
        self._old: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Set succession plan")

    def execute(self) -> None:
        if self._new is None:
            self._pm.restore_succession_plan(self._bed_id, None)
        else:
            self._pm.set_succession_plan(self._bed_id, self._new)

    def undo(self) -> None:
        self._pm.restore_succession_plan(self._bed_id, self._old)


class SetPlanNorthCommand(Command):
    """Set the plan's north orientation — ONE undo step (#663).

    The old and the new angle are fixed at construction; the new one is
    validated there (``normalize_north_angle``), before anything reaches the
    undo stack. A north change touches no canvas item, so the two O(items)
    restack scans are skipped. Changing it invalidates date-stamped solar
    results through ``north_angle_changed`` (the app clears the heatmap and its
    snapshot carries the angle), never by rewriting object geometry.
    """

    changes_ground_band = False

    def __init__(self, project_manager: "Any", new_angle_deg: object) -> None:
        self._pm = project_manager
        self._old: float = project_manager.north_angle_deg
        self._new: float = normalize_north_angle(new_angle_deg)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Set north orientation")

    def execute(self) -> None:
        self._pm.set_north_angle(self._new)

    def undo(self) -> None:
        self._pm.set_north_angle(self._old)


class SetGeoreferenceCommand(Command):
    """Set, calibrate or clear the plan's georeference anchor — ONE undo step.

    The new value is validated at construction (``PlanGeoreference.from_dict``)
    before anything reaches the undo stack. It touches no canvas item, so both
    O(items) restack scans are skipped (the containment flag is set below).
    """

    changes_ground_band = False

    def __init__(
        self,
        project_manager: "Any",
        new_georef: "Any",
        *,
        english_description: str | None = None,
    ) -> None:
        from open_garden_planner.core.georeference import PlanGeoreference

        self._pm = project_manager
        self._old = project_manager.georeference
        self._english_description = english_description
        if new_georef is None or isinstance(new_georef, PlanGeoreference):
            self._new = new_georef
        else:
            self._new = PlanGeoreference.from_dict(new_georef)

    @property
    def new_georeference(self) -> Any:
        """The georeference this command sets (``None`` clears it)."""
        return self._new

    @property
    def description(self) -> str:
        if self._new is None:
            return QCoreApplication.translate("Commands", "Clear plan georeference")
        return QCoreApplication.translate("Commands", "Set plan georeference")

    @property
    def english_description(self) -> str:
        """Stable English description for the Agent API (#1112)."""
        if self._english_description is not None:
            return self._english_description
        return "Clear plan georeference" if self._new is None else "Set plan georeference"

    def execute(self) -> None:
        self._pm.set_georeference(self._new)

    def undo(self) -> None:
        self._pm.set_georeference(self._old)


class SetPlantRecipeCommand(Command):
    """Set or clear a custom 3D plant recipe on a plant item — ONE undo step.

    ``target`` picks where the override lives in the item's metadata:
    ``"instance"`` writes ``metadata['plant_instance']['traits3d_override']`` (this
    specimen only); ``"species"`` writes ``metadata['plant_species']['traits3d_override']``
    (the item's own species snapshot). The 3D view reads both through
    ``plant_art.traits3d.merge_overrides`` - instance over species over the bundled
    recipe - so the geometry signature changes and the plant is re-forged.
    The override is validated by the caller (``validate_traits3d_override``).
    """

    changes_ground_band = False

    _KEYS = {"instance": "plant_instance", "species": "plant_species"}

    def __init__(
        self,
        item: QGraphicsItem,
        new_override: dict[str, Any] | None,
        *,
        target: str = "instance",
        on_apply: Callable[[bool], None] | None = None,
    ) -> None:
        if target not in self._KEYS:
            raise ValueError(f"target must be 'instance' or 'species', got {target!r}")
        self._item = item
        self._key = self._KEYS[target]
        #: Called with True on execute and False on undo, so a mirror (the custom
        #: plant library) follows the same undo step as the plan.
        self._on_apply = on_apply
        meta = getattr(item, "metadata", None)
        container = meta.get(self._key) if isinstance(meta, dict) else None
        old = container.get("traits3d_override") if isinstance(container, dict) else None
        self._old: dict[str, Any] | None = deepcopy(old)
        self._new: dict[str, Any] | None = deepcopy(new_override)
        #: True once ``_apply`` had to create the container dict, so undo removes the
        #: empty shell it leaves instead of an empty ``plant_instance: {}`` for ever.
        self._created_container = False

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Set plant 3D recipe")

    def _apply(self, value: dict[str, Any] | None, applying: bool) -> None:
        # The mirror (custom library) goes FIRST: its write is a checked operation, so when
        # it raises nothing of the plan has changed and the step is simply refused.
        if self._on_apply is not None:
            try:
                self._on_apply(applying)
            except ValueError as exc:
                raise UndoRefused(str(exc)) from exc
        metadata = self._item.metadata  # type: ignore[attr-defined]
        container = metadata.get(self._key)
        if not isinstance(container, dict) and value is not None:
            container = {}
            metadata[self._key] = container
            self._created_container = True
        if isinstance(container, dict):
            if value is None:
                container.pop("traits3d_override", None)
                if self._created_container and not container and not applying:
                    metadata.pop(self._key, None)
            else:
                container["traits3d_override"] = deepcopy(value)
        scene = self._item.scene()
        note = getattr(scene, "note_plan_changed", None)
        if callable(note):
            note()
        self._item.update()

    def execute(self) -> None:
        self._apply(self._new, True)

    def undo(self) -> None:
        self._apply(self._old, False)


class AddJournalNoteCommand(Command):
    """Place a garden journal pin and persist its note dict — undoable (US-12.9).

    Holds a reference to the pre-built :class:`JournalPinItem` so undo/redo
    cycle the same Qt object in and out of the scene rather than recreating
    it (matching :class:`CreateItemCommand`). The ``JournalNote`` body is
    stored on the project manager via ``set_journal_note``.
    """

    def __init__(
        self,
        project_manager: "Any",
        scene: QGraphicsScene,
        pin_item: "Any",   # JournalPinItem
        note: "Any",       # JournalNote
    ) -> None:
        self._pm = project_manager
        self._scene = scene
        self._pin = pin_item
        self._note = note

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add garden journal note")

    def execute(self) -> None:
        if self._pin.scene() is None:
            self._scene.addItem(self._pin)
        self._pm.set_journal_note(self._note)

    def undo(self) -> None:
        self._pm.delete_journal_note(self._note.id)
        if self._pin.scene() is not None:
            self._scene.removeItem(self._pin)


class EditJournalNoteCommand(Command):
    """Edit an existing journal note — undoable (US-12.9).

    Snapshots the prior note dict on construction so undo restores it
    field-for-field. If the note no longer exists at execute-time the
    command is a no-op.
    """

    def __init__(
        self,
        project_manager: "Any",
        new_note: "Any",   # JournalNote
    ) -> None:
        self._pm = project_manager
        self._new_note = new_note
        existing = self._pm.garden_journal_notes.get(new_note.id)
        self._old_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit garden journal note")

    def execute(self) -> None:
        if self._old_dict is None:
            return
        self._pm.set_journal_note(self._new_note)

    def undo(self) -> None:
        self._pm.restore_journal_note(self._new_note.id, self._old_dict)


class DeleteJournalNoteCommand(Command):
    """Remove a journal pin and its note dict — undoable (US-12.9)."""

    def __init__(
        self,
        project_manager: "Any",
        scene: QGraphicsScene,
        pin_item: "Any",   # JournalPinItem
        *,
        remove_pin: bool = True,
    ) -> None:
        """Initialize.

        ``remove_pin=False`` is for a batch delete of a group: the group's own
        ``DeleteItemsCommand`` removes the nested pin, and this command prunes
        only the note. Removing it here as well would make undo restore it at
        the top level instead of inside the group.
        """
        self._pm = project_manager
        self._scene = scene
        self._pin = pin_item
        self._note_id = pin_item.note_id
        self._remove_pin = remove_pin
        existing = self._pm.garden_journal_notes.get(self._note_id)
        self._old_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete garden journal note")

    def execute(self) -> None:
        self._pm.delete_journal_note(self._note_id)
        if self._remove_pin and self._pin.scene() is not None:
            self._scene.removeItem(self._pin)

    def undo(self) -> None:
        if self._old_dict is not None:
            self._pm.restore_journal_note(self._note_id, self._old_dict)
        if self._remove_pin and self._pin.scene() is None:
            self._scene.addItem(self._pin)


class AddManualTaskCommand(Command):
    """Add a manual task — undoable (US-C2, #188).

    Snapshots any prior task with the same id on construction so undo restores
    the exact pre-state (normally absence, for a brand-new task).
    """

    def __init__(self, project_manager: "Any", task: "Any") -> None:
        self._pm = project_manager
        self._task = task
        existing = self._pm.manual_tasks.get(task.id)
        self._prior_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Add task")

    def execute(self) -> None:
        self._pm.set_manual_task(self._task)

    def undo(self) -> None:
        self._pm.restore_manual_task(self._task.id, self._prior_dict)


class EditManualTaskCommand(Command):
    """Edit an existing manual task — undoable (US-C2, #188)."""

    def __init__(self, project_manager: "Any", new_task: "Any") -> None:
        self._pm = project_manager
        self._new_task = new_task
        existing = self._pm.manual_tasks.get(new_task.id)
        self._prior_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit task")

    def execute(self) -> None:
        self._pm.set_manual_task(self._new_task)

    def undo(self) -> None:
        self._pm.restore_manual_task(self._new_task.id, self._prior_dict)


class DeleteManualTaskCommand(Command):
    """Delete a manual task — undoable (US-C2, #188)."""

    def __init__(self, project_manager: "Any", task_id: str) -> None:
        self._pm = project_manager
        self._task_id = task_id
        existing = self._pm.manual_tasks.get(task_id)
        self._prior_dict: dict[str, Any] | None = (
            dict(existing) if existing is not None else None
        )

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete task")

    def execute(self) -> None:
        self._pm.delete_manual_task(self._task_id)

    def undo(self) -> None:
        self._pm.restore_manual_task(self._task_id, self._prior_dict)


class _CameraToursCommand(Command):
    """Replace the plan's saved camera tours in ONE undo step (#737, ADR-072 addendum).

    The whole list before and the whole list after are kept — tuples of immutable
    ``SavedTour`` — so undo and redo restore exactly what was there, whatever the
    edit was. Both are fixed at construction, and the new list is checked there
    (``checked_tours``: a name twice or too many tours raise ``ValueError`` before
    anything reaches the undo stack): build the command right before executing it.
    A tour touches no canvas item, so the two O(items) restack scans are skipped.
    """

    changes_ground_band = False
    changes_containment = False

    def __init__(self, project_manager: "Any", new_tours: "Sequence[SavedTour]") -> None:
        self._pm = project_manager
        self._old: tuple[SavedTour, ...] = tuple(project_manager.camera_tours)
        self._new: tuple[SavedTour, ...] = checked_tours(new_tours)

    def execute(self) -> None:
        self._pm.set_camera_tours(self._new)

    def undo(self) -> None:
        self._pm.set_camera_tours(self._old)


class SaveCameraTourCommand(_CameraToursCommand):
    """Keep a camera tour in the plan — undoable (#737).

    A tour of a new name is added at the end; a tour of a name the plan already has
    (whatever its case) replaces that one in place.
    """

    def __init__(self, project_manager: "Any", tour: SavedTour) -> None:
        tours = list(project_manager.camera_tours)
        existing = find_tour(tours, tour.name)
        if existing is None:
            tours.append(tour)
        else:
            tours[tours.index(existing)] = tour
        super().__init__(project_manager, tours)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Save camera tour")


class RenameCameraTourCommand(_CameraToursCommand):
    """Rename a saved camera tour — undoable (#737). ``ValueError`` when the plan has
    no tour of that name, or already one of the new name."""

    def __init__(self, project_manager: "Any", name: str, new_name: str) -> None:
        tours = list(project_manager.camera_tours)
        existing = find_tour(tours, name)
        if existing is None:
            raise ValueError(f"The plan has no camera tour named {name!r}")
        tours[tours.index(existing)] = replace(existing, name=new_name)
        super().__init__(project_manager, tours)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Rename camera tour")


class DeleteCameraTourCommand(_CameraToursCommand):
    """Remove a saved camera tour from the plan — undoable (#737). ``ValueError`` when
    the plan has no tour of that name."""

    def __init__(self, project_manager: "Any", name: str) -> None:
        tours = list(project_manager.camera_tours)
        existing = find_tour(tours, name)
        if existing is None:
            raise ValueError(f"The plan has no camera tour named {name!r}")
        tours.remove(existing)
        super().__init__(project_manager, tours)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Delete camera tour")


class _PlanDataCommand(Command):
    """Base of the commands that change ONLY the plan's project data (#821).

    Task status, propagation dates, the crop-rotation history, the amendment
    preferences and the shopping list live in ``ProjectManager``, not on a canvas
    item, so executing or undoing one can neither reclassify a ground band nor
    change which bed holds a plant: the scene's two O(items) restack scans are
    skipped (#592, #629).
    """

    changes_ground_band = False
    changes_containment = False


class SetTaskStatusCommand(_PlanDataCommand):
    """Set (or clear) one task's stored status: done, snoozed, dismissed, open (#821).

    The ONE write path of task state is ``ProjectManager.set_task_status`` /
    ``clear_task_status`` (ADR-029); this command only calls those two. ``status``
    ``"open"`` without ``snooze_until`` clears the stored state (Reopen and
    Un-snooze); a snooze is ``"open"`` with ``snooze_until``. The prior stored
    dict is copied on construction so undo restores it, or removes the entry when
    there was none.
    """

    def __init__(
        self,
        project_manager: "Any",
        task_id: str,
        status: str,
        *,
        done_date: str | None = None,
        snooze_until: str | None = None,
    ) -> None:
        self._pm = project_manager
        self._task_id = task_id
        self._status = status
        self._done_date = done_date
        self._snooze_until = snooze_until
        existing = self._pm.task_states.get(task_id)
        self._old: dict[str, Any] | None = deepcopy(existing) if existing is not None else None

    @property
    def description(self) -> str:
        if self._status == "open" and not self._snooze_until:
            return QCoreApplication.translate("Commands", "Reopen task")
        if self._snooze_until:
            return QCoreApplication.translate("Commands", "Snooze task")
        if self._status == "done":
            return QCoreApplication.translate("Commands", "Complete task")
        return QCoreApplication.translate("Commands", "Dismiss task")

    def execute(self) -> None:
        if self._status == "open" and not self._snooze_until:
            self._pm.clear_task_status(self._task_id)
        else:
            self._pm.set_task_status(
                self._task_id,
                self._status,
                done_date=self._done_date,
                snooze_until=self._snooze_until,
            )

    def undo(self) -> None:
        old = self._old
        if old is None:
            self._pm.clear_task_status(self._task_id)
            return
        self._pm.set_task_status(
            self._task_id,
            str(old.get("status", "open")),
            done_date=old.get("done_date"),
            snooze_until=old.get("snooze_until"),
        )


class SetPropagationOverrideCommand(_PlanDataCommand):
    """Store or remove the date overrides of one species' propagation steps (#821).

    ``writes`` is ``[(step_id, start_iso, end_iso)]``; a step whose dates are both
    ``None`` has its override REMOVED. A whole gesture of the planting calendar
    (several steps of one species) is one undo step. The pairs are validated on
    construction with the setter's own rule (ISO dates, end not before start), so
    nothing invalid ever reaches the undo stack. Undo puts every step's previous
    override back, or removes the one it created.
    """

    def __init__(
        self,
        project_manager: "Any",
        species_key: str,
        writes: "Sequence[tuple[str, str | None, str | None]]",
    ) -> None:
        import datetime as _dt

        self._pm = project_manager
        # The setters normalise the key (ADR-016); so does this snapshot, or undo
        # would restore under a different key than execute wrote.
        self._species_key = species_key.strip().lower()
        self._writes = [(step, start, end) for step, start, end in writes]
        for step, start, end in self._writes:
            if start is None and end is None:
                continue
            try:
                inverted = _dt.date.fromisoformat(str(end)) < _dt.date.fromisoformat(str(start))
            except ValueError:
                inverted = True
            if inverted:
                raise ValueError(f"Invalid propagation dates for step {step!r}: {start} .. {end}")
        stored = self._pm.propagation_overrides.get(self._species_key, {})
        self._old: dict[str, dict[str, str] | None] = {
            step: (dict(stored[step]) if isinstance(stored.get(step), dict) else None)
            for step, _start, _end in self._writes
        }

    @property
    def description(self) -> str:
        if all(start is None and end is None for _s, start, end in self._writes):
            return QCoreApplication.translate("Commands", "Reset propagation dates")
        return QCoreApplication.translate("Commands", "Set propagation dates")

    def execute(self) -> None:
        for step, start, end in self._writes:
            if start is None or end is None:
                self._pm.clear_propagation_override(self._species_key, step)
            else:
                self._pm.set_propagation_override(self._species_key, step, start, end)

    def undo(self) -> None:
        for step, _start, _end in reversed(self._writes):
            old = self._old[step]
            if old is None:
                self._pm.clear_propagation_override(self._species_key, step)
            else:
                self._pm.set_propagation_override(
                    self._species_key, step, str(old.get("start")), str(old.get("end"))
                )


class SetCropRotationCommand(_PlanDataCommand):
    """Replace the plan's whole crop-rotation dict in ONE undo step (#821).

    The new dict is built by the caller from the CURRENT one right before this
    command is made, so a change made a moment ago is not lost. Both the old and
    the new dict are deep-copied: the project keeps its own list of records.
    """

    def __init__(self, project_manager: "Any", new_rotation: "dict[str, Any]") -> None:
        self._pm = project_manager
        self._old: dict[str, Any] = deepcopy(self._pm.crop_rotation)
        self._new: dict[str, Any] = deepcopy(new_rotation)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Edit crop rotation records")

    def execute(self) -> None:
        self._pm.set_crop_rotation(deepcopy(self._new))

    def undo(self) -> None:
        self._pm.set_crop_rotation(deepcopy(self._old))


class SetAmendmentPreferencesCommand(_PlanDataCommand):
    """Change the amendment allowlist and/or the organic preference in ONE step (#821).

    ``set_enabled`` says whether ``enabled_ids`` is to be written (``None`` then
    means "every amendment"); ``prefer_organic`` ``None`` leaves the flag alone.
    Undo restores both values as they were, whichever of them the command wrote.
    """

    def __init__(
        self,
        project_manager: "Any",
        *,
        set_enabled: bool,
        enabled_ids: "list[str] | None" = None,
        prefer_organic: bool | None = None,
    ) -> None:
        self._pm = project_manager
        self._set_enabled = set_enabled
        self._enabled_ids = list(enabled_ids) if enabled_ids is not None else None
        self._prefer_organic = prefer_organic
        old_enabled = self._pm.enabled_amendments
        self._old_enabled: list[str] | None = list(old_enabled) if old_enabled is not None else None
        self._old_prefer_organic: bool = bool(self._pm.prefer_organic)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Change amendment preferences")

    def execute(self) -> None:
        if self._set_enabled:
            self._pm.set_enabled_amendments(self._enabled_ids)
        if self._prefer_organic is not None:
            self._pm.set_prefer_organic(self._prefer_organic)

    def undo(self) -> None:
        self._pm.set_enabled_amendments(self._old_enabled)
        self._pm.set_prefer_organic(self._old_prefer_organic)


class SetShoppingItemCommand(_PlanDataCommand):
    """Change one shopping-list row: the "have it" flag and/or the price (#821).

    ``excluded`` ``None`` leaves the flag alone; ``price`` sets a unit price and
    ``clear_price`` removes it. Only THIS item's entry of the price table is
    patched, in ``execute`` and in ``undo``: ``ShoppingListService.prune_stale_prices``
    writes the table outside the undo stack, so a snapshot of the whole table
    would bring back entries it dropped in between.
    """

    def __init__(
        self,
        project_manager: "Any",
        item_id: str,
        *,
        excluded: bool | None = None,
        price: float | None = None,
        clear_price: bool = False,
    ) -> None:
        self._pm = project_manager
        self._item_id = item_id
        self._excluded = excluded
        self._price = price
        self._clear_price = clear_price
        self._old_excluded: bool = bool(self._pm.is_shopping_item_excluded(item_id))
        self._old_price: float | None = self._pm.shopping_list_prices.get(item_id)

    @property
    def description(self) -> str:
        if self._excluded is not None and self._price is None and not self._clear_price:
            # Named by the value: unticking "Have" is not "mark as owned".
            if self._excluded:
                return QCoreApplication.translate("Commands", "Mark shopping item as owned")
            return QCoreApplication.translate("Commands", "Mark shopping item as needed")
        return QCoreApplication.translate("Commands", "Edit shopping list item")

    def _patch_price(self, price: float | None) -> None:
        prices = dict(self._pm.shopping_list_prices)
        if price is None:
            prices.pop(self._item_id, None)
        else:
            prices[self._item_id] = float(price)
        self._pm.set_shopping_list_prices(prices)

    def execute(self) -> None:
        if self._excluded is not None:
            self._pm.set_shopping_item_excluded(self._item_id, self._excluded)
        if self._clear_price:
            self._patch_price(None)
        elif self._price is not None:
            self._patch_price(self._price)

    def undo(self) -> None:
        if self._excluded is not None:
            self._pm.set_shopping_item_excluded(self._item_id, self._old_excluded)
        if self._clear_price or self._price is not None:
            self._patch_price(self._old_price)


# Commands whose effect cannot change an item's ground band (#592). Every one of
# them preserves the inputs to ``canvas_scene.on_ground``. Vertex insertions and
# deletions keep the scan because a grouped polygon can cross the detail limit
# for drawing its own sun overlays. The base default stays True.
# Create is neutral because `addItem` derives a ground surface's band
# synchronously and bulk adds end in `_update_items_z_order`; Delete/Group/
# Ungroup/Boolean/ChangeProperty keep the scan.
_GROUND_BAND_NEUTRAL_COMMANDS: tuple[type[Command], ...] = (
    CreateItemCommand,
    CreateItemsCommand,
    MoveItemsCommand,
    AlignItemsCommand,
    ResizeItemCommand,
    RotateItemCommand,
    MoveVertexCommand,
    SetCurveGeometryCommand,
    MultiVertexMoveCommand,
    LinearArrayCommand,
    GridArrayCommand,
    CircularArrayCommand,
    ArrayAlongPathCommand,
    MirrorItemsCommand,
    SetParentBedCommand,
    AddConstraintCommand,
    RemoveConstraintCommand,
    EditConstraintDistanceCommand,
)
for _ground_band_neutral in _GROUND_BAND_NEUTRAL_COMMANDS:
    _ground_band_neutral.changes_ground_band = False

#: Commands that cannot change which plant-parent contains a plant (#629): an add is
#: derived synchronously by `addItem` and a delete cannot hide anything. The camera-tour
#: commands (#737) change the plan's list of tours and never touch a scene item. The
#: plan-data commands (#821) change only ``ProjectManager`` data (task status,
#: propagation dates, crop rotation, amendment preferences, the shopping list).
CONTAINMENT_NEUTRAL_COMMANDS = (
    CreateItemCommand,
    CreateItemsCommand,
    DeleteItemsCommand,
    SetPlanNorthCommand,
    SetGeoreferenceCommand,
    SetPlantRecipeCommand,
    _CameraToursCommand,
    SaveCameraTourCommand,
    RenameCameraTourCommand,
    DeleteCameraTourCommand,
    _PlanDataCommand,
    SetTaskStatusCommand,
    SetPropagationOverrideCommand,
    SetCropRotationCommand,
    SetAmendmentPreferencesCommand,
    SetShoppingItemCommand,
)
for _containment_neutral in CONTAINMENT_NEUTRAL_COMMANDS:
    _containment_neutral.changes_containment = False
