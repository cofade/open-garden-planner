"""The operations registry: one entry per user-level action (#813, ADR-084).

An **operation** is one user-level action written as a plain function. It receives
ids and values, performs the change as exactly one undo step (or is declared not
undoable, with the reason), and returns a plain ``dict``. It never reads the current
selection and never opens a window: a question the GUI asks in a dialog is one of its
parameters. The GUI handler and the MCP tool both call the same operation, so there is
one copy of the logic (the rule; GUI sites not yet migrated: TD-043).

The bodies live in ``ui/operations/<domain>.py`` (they need the scene). Each is
declared with :func:`operation`::

    @operation(name="rename_layer", domain="layers", effect="plan_write", gate="write_token")
    def rename_layer(ctx: OpContext, *, layer_id: str, name: str) -> dict[str, Any]:
        ...

and lands in :data:`OPERATIONS`, the registry the app's dispatcher
(``app/agent_host.AgentHost.dispatch``) looks an operation up in by name. An MCP tool
reaches its operation by that name, because ``agent_api`` may not import ``ui``.

``effect`` and ``gate`` use the same words as the Agent API's tool registrar
(``agent_api/registry.py``; ``tests/unit/test_operations_registry.py`` pins that the
two vocabularies are equal). ``effect`` says what a call changes; ``gate`` says who may
call it (``open``: any client; ``write_token``: only a client that presents the token).

Qt-free: this module imports nothing from PyQt6, ``ui``, ``app`` or ``agent_api``
(``tests/unit/test_operations_registry.py`` scans it).
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

#: True while an Agent API call runs its operation body (set by
#: ``AgentHost.dispatch``). The path policy reads it after resolving a relative or
#: default path, so an agent cannot make the app probe a plan folder on another
#: computer before the refusal (#1175 review). The GUI's own calls leave it False:
#: a share the owner picked is allowed.
AGENT_CALL: ContextVar[bool] = ContextVar("ogp_agent_call", default=False)

#: What a call changes. The same words as ``agent_api.registry.EFFECTS``.
Effect = Literal["read", "plan_write", "app_data", "view", "file", "network"]
EFFECTS: frozenset[str] = frozenset({"read", "plan_write", "app_data", "view", "file", "network"})

#: Who may call it. The same words as ``agent_api.registry.GATES``.
Gate = Literal["open", "write_token"]
GATES: frozenset[str] = frozenset({"open", "write_token"})

#: ``one_step``: a successful call pushes exactly one command onto the plan's undo
#: stack. ``not_undoable``: it pushes none, and the spec says why (a read, session
#: state, a file written to disk, a document replaced). One recorded exception:
#: ``set_object_height`` keeps its published contract and answers a request that
#: changes nothing with ``changed: false`` and no push (ADR-084 addendum).
Undo = Literal["one_step", "not_undoable"]
UNDO_KINDS: frozenset[str] = frozenset({"one_step", "not_undoable"})

#: The reason a read states when it does not name one.
READ_REASON = "A read changes nothing."

#: The GUI-only keyword arguments (#826 group B): an operation takes one so the GUI keeps
#: a reach the agent's tool does not have, and NO tool ever passes it. Gate G4
#: (``scripts/agent_parity_tools.py``) fails a ``providers.call(...)`` in
#: ``agent_api/tools/`` that names one, so this table is the one list; an operation's
#: docstring that says "GUI-only" points here. G4 also refuses an operation parameter
#: that no registered tool passes and this table does not list with a non-empty reason
#: (#1176 P1-10). Name -> what the GUI keeps with it.
GUI_ONLY_KWARGS: dict[str, str] = {
    "onto_locked": "set_objects_layer: the layer menus list a locked target layer too",
    "allow_constrained": "apply_species_record, apply_custom_species: Load/Create Custom Plant reach a constrained plant",
    "allow_group_member": "set_parent_bed, apply_species_record, apply_custom_species: a drilled-down member",
    "allow_journal_pin": "set_objects_layer: a selected journal pin moves with the selection",
    "allow_journal_pins": "move_objects: the arrow-key nudge moves a selected journal pin",
    "riders": "move_objects: the nudge moves an id-less item (a background image) along",
    "plan": "set_succession_plan: the dialog's plan, names outside the roster included",
    "allow_untitled": "add_manual_task, edit_manual_task: the Tasks dialog saves no title",
    "any_suffix": "open_plan: File > Open offers All Files",
    "kit_levels": "edit_lab_soil_test: the Soil Test dialog's Kit page levels, changed in the same History edit",
    "previous_opacity": "set_layer_property: a live slider's start value, for its undo",
    "while_busy": "save_3d_photo: the photo dialog's own save while it renders",
    "prompts": "CanvasView.set_active_tool: arming a tool from the GUI may open its prompt",
    "hide_recording": "set_view_state: the owner's own shortcuts during a recording",
    "zoom_at_cursor": "set_view_state: the View menu's zoom keeps the view's anchor",
    "merge_into_last": "apply_custom_species: a panel spin drag's ticks fold into one undo step",
    # Older ones, found when the table was made (#826 group B review):
    "trusted": "save_custom_plant: Plant Details saves the provider fields only the app sets",
    "overwrite": "create_season: its save dialog has already asked about the file",
    "project_name": "export_pdf: the PDF dialog's name field",
    "progress_callback": "export_pdf: the PDF dialog's progress bar",
    "bounded": "set_guides: a dragged guide may lie off the canvas",
    "refresh_species": "update_plant_list_entry: the selected plant's species record",
    "species_record": "create_plant_grid, place_plant: the search/drop record, an online one too",
    "species_record_data": "add_plant_list_entry, set_favorite: the GUI's finished species record from a search result or a plant snapshot (an agent names species_key or item_id)",
    "tour_spec": "record_3d_tour: the Camera Tour dialog's pre-built TourSpec",
    "on_started": "record_3d_tour: callback for the Camera Tour dialog to bind progress/cancel to the live TourRecorder",
    # Listed by #1176 P1-10 (owner decision 2026-12-13): the GUI-only reach the
    # parity packages added, found by the G4 completeness check.
    "snap_contexts": "create_object: the PolylineTool's collected SnapCandidate list (#1259), so its snaps and the drawn line are one undo step",
    "panel_edit": "resize_object: the Properties panel's top-left anchoring, looser constrained path and single-step live solve (#1255)",
    "gallery_category": "create_object: CircleTool's gallery category picks the plant category's default sprite (#1258)",
    "item_type": "create_object: the drawing tools' undo label (rectangle, circle, ellipse, polygon, polyline; #1258)",
    "clamp_to_canvas": "move_object: the drill-down drag's scene delta inside a rotated group is applied unclamped (#1256)",
    "preserve_pending_walk": "set_3d_walk: the GUI's height-only walk action keeps a walk pending build completion (#1061)",
}
# Every non-exempt operation parameter is either passed by at least one registered
# MCP tool or listed in the table above with its reason; gate G4
# (``scripts/agent_parity_tools.py``) enforces both sides, and no tool may pass a
# listed keyword. Growing the table needs the owner's ``agent-parity-exemption``
# label in PR mode. ``prompts`` is the one legacy entry no operation takes today
# (``CanvasView.set_active_tool``'s GUI-only arming switch); it stays so no GUI
# reach is silently dropped. ``delete_object``'s ``delete_contained_plants`` is a
# tool parameter since #1252.

#: How long the dispatcher waits for the main thread by default, in seconds. The
#: same default as ``agent_api.bridge.DEFAULT_TIMEOUT_S``.
DEFAULT_TIMEOUT_S = 5.0

Fn = TypeVar("Fn", bound=Callable[..., Any])


class OperationRefused(ValueError):
    """An operation refuses a request; the plan and the undo stack are untouched.

    A ``ValueError`` subclass, so every caller that catches ``ValueError`` (and every
    ``pytest.raises(ValueError, match=...)``) keeps working, and ``str()`` is the
    message alone: that is the text an agent receives.

    Args:
        code: A short, stable key the GUI can map to a translated text
            (``"unchanged"``, ``"unknown_layer"``, ...).
        message: The English sentence for the agent: what is wrong and what to do
            instead.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class OperationError(ValueError):
    """A declaration the registry refuses (a duplicate name, an unknown word)."""


class UnknownOperation(KeyError):
    """No operation is registered under the name asked for.

    A ``KeyError``, so ``Mapping.get`` and ``in`` work on the registry; ``str()`` is
    the sentence, not ``KeyError``'s quoted repr.
    """

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


@dataclass(frozen=True)
class OperationSpec:
    """One registered operation.

    Attributes:
        name: The operation's id, unique in the registry. A tool reaches it by this.
        domain: The ``ui/operations/<domain>.py`` module it lives in.
        effect: What a call changes (:data:`EFFECTS`).
        gate: Who may call it (:data:`GATES`).
        fn: The body, ``fn(ctx, **params) -> dict``, run on the Qt main thread.
        undo: ``one_step`` or ``not_undoable`` (:data:`UNDO_KINDS`).
        reason: Why a ``not_undoable`` operation pushes no undo step. Required for it,
            refused for ``one_step``.
        timeout_s: How long the dispatcher waits for the main thread to run it.
        waits_for_sun_map: The body paints the sun map (a render or a PDF), so the
            dispatcher runs it behind the sun-map export gate, which first lets a
            running sun-map calculation finish (``ui/sun_export_gate.py``). The gate
            keeps its own wait, so this refuses ``retry_codes`` and a ``timeout_s``
            other than the default.
        retry_codes: Refusal codes that mean "not yet" rather than "no": when the body
            raises an exception whose ``code`` is in this set, the dispatcher asks
            again, from its worker thread, until a bounded wait runs out. The 3D view's
            ``warming_up`` is the one user.
    """

    name: str
    domain: str
    effect: Effect
    gate: Gate
    fn: Callable[..., Any]
    undo: Undo = "one_step"
    reason: str | None = None
    timeout_s: float = DEFAULT_TIMEOUT_S
    waits_for_sun_map: bool = False
    retry_codes: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.name or not self.name.isidentifier():
            raise OperationError(f"An operation name must be an identifier, not {self.name!r}.")
        if self.effect not in EFFECTS:
            raise OperationError(
                f"{self.name}: unknown effect {self.effect!r}; expected one of {sorted(EFFECTS)}."
            )
        if self.gate not in GATES:
            raise OperationError(
                f"{self.name}: unknown gate {self.gate!r}; expected one of {sorted(GATES)}."
            )
        if self.undo not in UNDO_KINDS:
            raise OperationError(
                f"{self.name}: unknown undo {self.undo!r}; expected one of {sorted(UNDO_KINDS)}."
            )
        if self.undo == "not_undoable" and not self.reason:
            raise OperationError(f"{self.name}: a not_undoable operation must say why.")
        if self.undo == "one_step" and self.reason is not None:
            raise OperationError(f"{self.name}: a one_step operation has no not-undoable reason.")
        if self.effect == "read" and self.undo != "not_undoable":
            raise OperationError(f"{self.name}: a read pushes no undo step.")
        if not self.timeout_s > 0:
            raise OperationError(f"{self.name}: timeout_s must be positive.")
        if self.waits_for_sun_map and (self.retry_codes or self.timeout_s != DEFAULT_TIMEOUT_S):
            # The sun-map gate keeps its own wait (SunExportGate.run_worker): the
            # dispatcher would ignore these fields without a word.
            raise OperationError(
                f"{self.name}: waits_for_sun_map takes neither retry_codes nor its own "
                "timeout_s; the sun-map gate keeps its own wait."
            )

    @property
    def params(self) -> tuple[str, ...]:
        """The body's parameter names after ``ctx``, in order."""
        names = list(inspect.signature(self.fn).parameters)
        return tuple(names[1:])

    def bind(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """The call's arguments, checked against :attr:`params`; by name only.

        A positional argument is refused: binding by order is how two values of one
        type (``kind`` and ``file_path``, ``year`` and ``today``) get swapped silently.
        Raises ``TypeError`` for a positional argument or an unknown name, before
        anything runs. In production the first guard is the callers' own signature
        (``OperationDispatcher.call`` and ``AgentHost.call_operation`` take ``**params``
        only); this check keeps a direct ``bind`` caller honest.
        """
        if args:
            raise TypeError(
                f"{self.name} takes its arguments by name ({', '.join(self.params)}); "
                f"got {len(args)} positional."
            )
        names = self.params
        unknown = sorted(set(kwargs) - set(names))
        if unknown:
            raise TypeError(f"{self.name} has no parameter {unknown[0]!r}.")
        return dict(kwargs)


class OperationRegistry(Mapping[str, OperationSpec]):
    """Operation name to :class:`OperationSpec`. A name may be registered once."""

    def __init__(self) -> None:
        self._specs: dict[str, OperationSpec] = {}

    def __getitem__(self, name: str) -> OperationSpec:
        try:
            return self._specs[name]
        except KeyError:
            raise UnknownOperation(f"No operation is registered as {name!r}.") from None

    def __iter__(self) -> Iterator[str]:
        return iter(self._specs)

    def __len__(self) -> int:
        return len(self._specs)

    def register(self, spec: OperationSpec) -> OperationSpec:
        """Add ``spec``; a name that is already registered is refused."""
        if spec.name in self._specs:
            raise OperationError(f"The operation {spec.name!r} is registered twice.")
        self._specs[spec.name] = spec
        return spec

    def operation(
        self,
        *,
        domain: str,
        effect: Effect,
        gate: Gate,
        name: str | None = None,
        undo: Undo | None = None,
        reason: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        waits_for_sun_map: bool = False,
        retry_codes: frozenset[str] = frozenset(),
    ) -> Callable[[Fn], Fn]:
        """Register the decorated function as an operation; return it unchanged.

        ``name`` defaults to the function's name. ``undo`` defaults to ``one_step``,
        except for a read, which is ``not_undoable`` with :data:`READ_REASON`.
        """

        def decorator(fn: Fn) -> Fn:
            chosen_undo: Undo = undo or ("not_undoable" if effect == "read" else "one_step")
            chosen_reason = reason
            if chosen_undo == "not_undoable" and chosen_reason is None and effect == "read":
                chosen_reason = READ_REASON
            self.register(
                OperationSpec(
                    name=name or fn.__name__,
                    domain=domain,
                    effect=effect,
                    gate=gate,
                    fn=fn,
                    undo=chosen_undo,
                    reason=chosen_reason,
                    timeout_s=timeout_s,
                    waits_for_sun_map=waits_for_sun_map,
                    retry_codes=retry_codes,
                )
            )
            return fn

        return decorator


#: Every operation of the app, filled as the ``ui/operations`` modules are imported
#: (``app/agent_host.py`` imports all of them).
OPERATIONS = OperationRegistry()

#: The decorator that registers an operation in :data:`OPERATIONS`.
operation = OPERATIONS.operation
