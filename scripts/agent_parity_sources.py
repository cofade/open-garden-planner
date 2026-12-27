"""Read the facts the agent parity gates count, from the production source (#814).

Standard library only: the "Agent context parity" CI job runs this with a bare
Python. Everything here is an ``ast`` walk over ``src/open_garden_planner``; no
module of the app is imported.

Each module is reduced once to a small, content-addressed record of facts (its
classes, every call site with its receiver, every attribute store, the dialog
names it mentions, its persistence and write primitives). The record is keyed by
the file's path and the hash of its text, so a later scan sees every edit (#922)
while an unchanged file in a second tree (the planted-violation tests copy the
package) is not parsed twice.

Receivers are matched by name, because Python has no static types to read. The
tables below name every receiver spelling the gates accept. What fails closed, and
only this: a one-argument ``execute``/``register_applied`` (or a reference to one) on
a receiver no table names; a distinctive store mutator on a receiver no binding
explains; and a common store mutator (``add``, ``save``) on such a receiver in a
module that names the store. The scan recognizes command classes in named
dictionaries, literal attribute writes and computed lookups on known command
managers. Unknown receiver names, opaque helpers and a push moved between sites
under the same count key can escape detection. See §8.38 for limits and
``scripts/check_agent_parity.py`` for the gates.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE = "src/open_garden_planner"
#: The one directory whose sites G1 and G2 do not count and G6 does scan.
OPERATIONS_DIR = "ui/operations"
#: Where the root of the command hierarchy is defined, relative to the package.
COMMAND_ROOT = ("core/commands.py", "Command")
#: The three modules the issue names as the command modules (anti-vacuity).
COMMAND_MODULES = ("core/commands.py", "core/guild_commands.py", "core/permaculture_commands.py")

# --------------------------------------------------------------------------- G1

#: The two entry points of the undo stack, ``CommandManager.execute(cmd)`` and
#: ``CommandManager.register_applied(cmd)``. ``Command.execute()`` takes no
#: argument, so only a call WITH an argument is a stack push; its receiver must
#: then be one of these names (the trailing attribute or variable name, or an
#: accessor call written ``name()``).
STACK_METHODS = ("execute", "register_applied")
#: The helper that wraps ``register_applied``; counted on any receiver.
STACK_HELPER = "register_applied_with_membership"
#: A computed getattr on a command manager may expose either push method.
DYNAMIC_MANAGER_METHOD = "<computed manager method>"
MANAGER_RECEIVERS: dict[str, str] = {
    "command_manager": "CanvasView.command_manager and every local of that name",
    "_command_manager": "the private attribute CanvasView, the scene and AgentHost keep",
    "manager": "a local CommandManager (agent host, garden items, sun toolbar, lifetime)",
}
#: Receivers of a one-argument ``execute(x)`` / ``register_applied(x)`` that are
#: NOT the command manager, each with the reason. Empty today: every such call in
#: ``src/`` is a stack push.
NOT_MANAGER_RECEIVERS: dict[str, str] = {}

# --------------------------------------------------------------------------- G2
#: #1176 P1-12: receivers whose attribute a flat write may change. Names only, as
#: everywhere in this scanner; a local called ``item`` is taken for a plan object.
PLAN_ATTRIBUTE_RECEIVERS: frozenset[str] = frozenset({
    "item", "_item", "itm", "current_plant_item", "_current_plant_item",
    "scene", "_scene", "project_manager", "_project_manager", "pm", "_pm",
})
#: The receivers whose list attributes are plan data (a ``.append`` on one is a write).
SCENE_AND_MANAGER_RECEIVERS: frozenset[str] = frozenset({
    "scene", "_scene", "project_manager", "_project_manager", "pm", "_pm",
})
#: Plan receivers that are canvas items, whose transient/cache prefixes
#: ``TRANSIENT_ATTR_PREFIXES`` filters. A scene or project-manager write never takes
#: that exclusion, even when its attribute happens to share a prefix such as
#: ``_cached`` or ``_last_`` (#1176 P1-12 review round 2).
ITEM_ATTRIBUTE_RECEIVERS: frozenset[str] = (
    PLAN_ATTRIBUTE_RECEIVERS - SCENE_AND_MANAGER_RECEIVERS
)
#: Collection methods that change a plan list in place.
COLLECTION_MUTATORS: frozenset[str] = frozenset(
    {"append", "extend", "insert", "pop", "remove", "clear"}
)
#: #826: common domain receivers and in-place writes missed by the original scan.
DOMAIN_RECEIVERS = frozenset({
    "plant", "_plant", "bed", "_bed", "layer", "_layer",
    "plant_item", "_plant_item", "bed_item", "_bed_item", "layer_item", "_layer_item",
    "current_item", "_current_item", "selected_item", "_selected_item",
    "selected", "_selected",
})
GEOMETRY_MUTATORS = frozenset({
    "setPos", "setX", "setY", "moveBy", "setRotation", "setScale", "setTransform",
    "setTransformOriginPoint", "setRect", "setPolygon", "setPath", "setLine",
    "setZValue", "setOpacity", "setVisible", "setParentItem",
})
MAPPING_MUTATORS = frozenset({"update", "setdefault", "popitem", "pop", "clear"})
#: Prefixes of canvas-item attributes that are transient interaction or cache state, not
#: plan data: a drag's start point, a handle, a cached pixmap, an edit overlay. The list
#: errs towards counting: a new transient attribute outside it becomes a new baseline key
#: (noise), while a new plan attribute is always caught.
TRANSIENT_ATTR_PREFIXES: tuple[str, ...] = (
    "_is_", "_drag", "_hover", "_edit", "_initial", "_cached", "_handle", "_label",
    "_midpoint", "_vertex", "_coord", "_edge", "_mouse", "_press", "_pending",
    "_preview", "_previous", "_last_", "_start_", "_end_", "_saved", "_original",
    "_tmp", "_was_", "_generation", "_measured", "_picture", "_spacing_ring",
    "_visual_diameter", "_resize", "_rotation_handle", "_render", "_paint", "_pen",
    "_brush", "_font", "_timer", "_worker", "_selection", "_focus", "_tooltip",
    "_cursor", "_badge", "_animation",
)
#: Construction and deserialization are excluded. The other methods are excluded only
#: in commands. Naming a dialog slot ``_apply`` gives it no such exemption (#826).
COMMAND_LIFECYCLE: tuple[str, ...] = (
    "execute", "undo", "redo", "_apply", "apply_state", "from_dict", "__init__", "__new__",
)


@dataclass(frozen=True)
class Surface:
    """An object whose writes bypass the undo stack."""

    name: str
    module: str  # relative to the package
    cls: str
    #: Calls that return the object: ``get_settings()``, ``get_seed_inventory()``.
    accessors: tuple[str, ...]
    #: Receiver names accepted in any module (the object is passed around under
    #: them). A module may also bind its own names (see ``bindings``).
    receivers: tuple[str, ...]
    #: Every public method is one of these two; a new public method fails the
    #: partition test until it is placed. Property setters are always mutators
    #: and property getters always reads, so properties are not listed.
    mutators: tuple[str, ...]
    readers: tuple[str, ...]
    #: Readers whose name suggests a write, with the reason they are reads.
    reader_notes: dict[str, str] = field(default_factory=dict)
    #: False for the plan itself: ``ProjectManager`` persists into the plan file,
    #: so it is not one of the app-wide stores the partition test lists.
    app_wide: bool = True


SURFACES: tuple[Surface, ...] = (
    Surface(
        name="ProjectManager",
        module="core/project.py",
        cls="ProjectManager",
        accessors=(),
        receivers=("project_manager", "_project_manager", "_pm", "pm"),
        mutators=(
            "set_north_angle", "set_task_completion", "set_seed_inventory",
            "set_propagation_override", "clear_propagation_override", "set_crop_rotation",
            "set_season", "set_soil_test_history", "set_shopping_list_prices",
            "set_excluded_shopping_items", "set_shopping_item_excluded",
            "set_enabled_amendments", "set_prefer_organic", "restore_soil_test_history",
            "set_pest_log_history", "restore_pest_log_history", "set_harvest_history",
            "restore_harvest_history", "set_succession_plan", "restore_succession_plan",
            "set_journal_note", "delete_journal_note", "restore_journal_note",
            "set_manual_task", "delete_manual_task", "restore_manual_task",
            "set_task_status", "clear_task_status", "set_plan_weather", "set_camera_tours",
            "set_location", "set_georeference", "mark_dirty", "mark_clean", "restore_dirty",
            "new_project",
            "save", "save_template", "load", "create_new_season",
        ),
        readers=(
            "has_item_references", "is_shopping_item_excluded", "get_pest_log_history",
            "get_harvest_history", "get_journal_note", "get_manual_task", "snapshot_dict",
            "diagnostics_snapshot", "load_season_objects", "recovery_dict",
            "is_forbidden_template_target",
        ),
        reader_notes={
            "recovery_dict": "the autosave snapshot: it flushes pending edits into the "
            "snapshot and never changes the plan, its file name or its dirty state",
            "load_season_objects": "reads another season's file for the compare overlay",
        },
        app_wide=False,
    ),
    Surface(
        name="SeedInventoryStore",
        module="models/seed_inventory.py",
        cls="SeedInventoryStore",
        accessors=("get_seed_inventory",),
        receivers=(),
        mutators=("save", "add", "remove"),
        readers=("get", "all"),
    ),
    Surface(
        name="PlantListStore",
        module="models/plant_lists.py",
        cls="PlantListStore",
        accessors=("get_plant_list_store",),
        receivers=(),
        mutators=(
            "save", "create_list", "rename_list", "delete_list", "add_entry", "remove_entry",
            "move_entry", "update_entry", "update_entry_note", "update_entry_species", "toggle_favorite",
            "import_list_from_json",
        ),
        readers=("all_lists", "get_list", "get_entry", "is_favorite", "export_list_to_json"),
    ),
    Surface(
        name="PlantLibrary",
        module="services/plant_library.py",
        cls="PlantLibrary",
        accessors=("get_plant_library",),
        receivers=(),
        mutators=(
            "add_plant", "update_plant", "remove_plant", "remove_plant_checked",
            "import_from_dict", "save_checked", "update_plant_checked",
        ),
        readers=("get_plant", "get_all_plants", "search_plants", "to_dict", "stored_record",
                 "copy_for_staging"),
        reader_notes={"copy_for_staging": "deep-copies the library into a dialog's private "
                                          "staging file; the real library is not written"},
    ),
    Surface(
        name="GuildLibrary",
        module="services/guild_library.py",
        cls="GuildLibrary",
        accessors=(),
        receivers=(),
        mutators=("save",),
        readers=("reload",),
        reader_notes={"reload": "re-reads the bundled and user folders; it writes nothing"},
    ),
    Surface(
        name="CompanionPlantingService",
        module="services/companion_planting_service.py",
        cls="CompanionPlantingService",
        accessors=(),
        receivers=("_companion_service",),
        mutators=("add_custom_rule", "remove_custom_rule"),
        readers=(
            "get_companions", "get_relationship", "get_display_name",
            "get_relationship_reason", "get_all_plant_names", "get_plant_family",
            "get_plant_scientific_name", "get_plants_by_family", "get_custom_rules",
            "resolve_name", "add_provider_companions", "get_provider_companions_count",
            "get_relationship_source",
        ),
        reader_notes={
            "add_provider_companions": "merges downloaded provider data into the in-memory "
            "rules and the download cache; it changes no rule the user made",
        },
    ),
    Surface(
        name="UiStateStore",
        module="app/ui_state.py",
        cls="UiStateStore",
        accessors=(),
        receivers=("_ui_state",),
        mutators=("save_geometry", "save_splitter"),
        readers=("restore_geometry", "restore_splitter"),
    ),
    Surface(
        name="AppSettings",
        module="config/settings.py",
        cls="AppSettings",
        accessors=("get_settings",),
        receivers=(),
        mutators=("add_recent_file", "clear_recent_files", "regenerate_agent_api_token"),
        readers=("sync",),
        reader_notes={"sync": "flushes values already set; it changes none"},
    ),
)

#: Receivers that are never a G2 surface although they carry a surface's method
#: names, each with the reason. A call on one of them is neither counted nor an
#: unresolved receiver. (``providers`` was listed until #813: the agent tools now
#: reach the host through ``providers.call(name, ...)``.)
FOREIGN_RECEIVERS: dict[str, str] = {
    "image": "the satellite picker's PIL picture (services/network_fetch.py since #834, "
    "app/application.py before): image.save writes "
    "PNG bytes into a buffer, not a store; the module names ProjectManager, so its "
    "non-distinctive save would otherwise fail closed",
}

#: The names that make a module "name" a surface: its class and its accessors. In a
#: module that names a surface, a call of one of the surface's NON-distinctive
#: mutator names (``add``, ``save``) on a receiver the gate cannot identify fails
#: closed, as a distinctive name does everywhere.
SURFACE_TOKENS = frozenset(
    name for surface in SURFACES for name in (surface.cls, *surface.accessors)
)

#: Names that reach a per-user, app-wide location. A module that names one of
#: these AND writes (see ``WRITE_CALLS``) persists app-wide data. ``home`` and
#: ``expanduser`` reach the user's home folder; ``getenv`` and ``environ`` read a
#: location such as ``APPDATA`` (they also match unrelated environment reads, each
#: of which is then classified in NOT_STORE_MODULES with its reason).
PERSISTENCE_NAMES = frozenset(
    {
        "get_app_data_dir", "get_library_dir", "create_qsettings", "QStandardPaths", "QSettings",
        "user_data_dir", "home", "expanduser", "getenv", "environ",
    }
)
#: Calls that write to disk or to a settings store, by trailing name. ``open`` is
#: a write only with a mode containing w, a, x or +. ``write`` is a file object's;
#: ``atomic_write``/``_atomic_write`` are the helpers this code base writes a store
#: through (``PlantListStore._atomic_write``), and ``atomic_write_text``/
#: ``atomic_write_bytes`` are the bounded replacement in ``models/atomic_io.py``
#: (``PlantLibrary.save_checked``). A helper of another name imported from another
#: module is NOT seen: that limit is listed in §8.38.
WRITE_CALLS = frozenset(
    {
        "dump", "write_text", "write_bytes", "replace", "rename", "setValue",
        "NamedTemporaryFile", "mkstemp", "copy", "copy2", "copyfile", "move", "unlink",
        "rmtree", "write", "atomic_write", "_atomic_write", "atomic_write_text",
        "atomic_write_bytes",
    }
)

#: Modules that name an app-wide location and write, and that ARE the stores the
#: G2 surfaces describe: module -> the surfaces it defines.
STORE_MODULES: dict[str, tuple[str, ...]] = {
    "config/settings.py": ("AppSettings",),
    "app/ui_state.py": ("UiStateStore",),
    "models/seed_inventory.py": ("SeedInventoryStore",),
    "models/plant_lists.py": ("PlantListStore",),
    "services/plant_library.py": ("PlantLibrary",),
    "services/guild_library.py": ("GuildLibrary",),
    # Found by the partition check, not named in #814: the user's own companion
    # rules are written to the app-data folder.
    "services/companion_planting_service.py": ("CompanionPlantingService",),
}
#: Modules that name an app-wide location and write but keep no user data an
#: action changes: module -> reason. Filled from what the detector finds.
NOT_STORE_MODULES: dict[str, str] = {
    "main.py": "--selftest writes a synthetic installer into a temporary profile",
    "core/startup_probe.py": "the startup timing probe writes its report and clears its own "
    "throw-away settings profile",
    "services/climate_service.py": "a cache of downloaded frost dates and hardiness zones",
    "services/weather_service.py": "a cache of downloaded forecasts",
    "services/companion_cache.py": "a cache of downloaded companion data",
    "services/plant_api/thumbnail_loader.py": "a cache of downloaded plant thumbnails",
    # Flagged since #814 added home/expanduser/getenv/environ to PERSISTENCE_NAMES:
    "services/ai_client_onboarding.py": "writes an AI assistant's OWN configuration file in "
    "the home folder (Connect AI assistant); no plan or app data, and handing it to an "
    "agent would let the agent configure its own access (ADR-084, never exposed)",
    "services/google_maps_service.py": "reads the OGP_GOOGLE_MAPS_KEY environment fallback; "
    "its only 'write' is str.replace scrubbing the key out of an error text",
    "ui/dialogs/preferences_dialog.py": "reads the environment key for a placeholder text; "
    "its setValue calls fill spin boxes, and its settings writes are AppSettings setters "
    "(counted)",
    "ui/view3d/quick3d/selftest.py": "--selftest reads OGP_SELFTEST_LOG; its 'writes' are "
    "dataclasses.replace and a throw-away test video it encodes and then unlinks; no user data",
}

# --------------------------------------------------------------------------- G6

DIALOG_NAMES = frozenset(
    {
        "QMessageBox", "QFileDialog", "QInputDialog", "QColorDialog", "QProgressDialog",
        "QPrintPreviewDialog", "QDialog", "QWizard", "QFontDialog", "QErrorMessage",
        "QPrintDialog", "QPageSetupDialog",
    }
)
#: The Qt window bases whose subclasses in this package G6 also refuses in an
#: operation (the repo's own dialogs: ``class SoilTestDialog(QDialog)``).
DIALOG_BASES = ("QDialog", "QWizard", "QMessageBox", "QFileDialog", "QInputDialog")
EXEC_NAMES = frozenset({"exec", "exec_"})

#: Method names whose bound reference is recorded as a call (``Site.reference``).
REFERENCE_NAMES = frozenset(
    {*STACK_METHODS, STACK_HELPER, *EXEC_NAMES, *(m for s in SURFACES for m in s.mutators)}
)

# ------------------------------------------------------------------ the facts


@dataclass(frozen=True)
class ClassFact:
    name: str
    line: int
    bases: tuple[str, ...]
    #: Every function defined directly in the class body (public and private).
    functions: tuple[str, ...]
    properties: tuple[str, ...]
    setters: tuple[str, ...]
    #: ``self.<name>`` attributes the class assigns anywhere in its body.
    self_attrs: tuple[str, ...]
    #: ``classes`` chain of the class itself (for nested classes).
    outer: tuple[str, ...]


@dataclass(frozen=True)
class Site:
    """A call ``receiver.name(...)`` or an attribute store ``receiver.name = ...``."""

    line: int
    name: str
    #: Normalised receiver: a variable or trailing attribute name, ``f()`` for a
    #: call, ``x[]`` for a subscript, ``<expr>`` otherwise; None for a bare call.
    receiver: str | None
    nargs: int
    #: Enclosing class chain, outermost first.
    classes: tuple[str, ...]
    #: Dotted qualified name of the enclosing function ('' at module or class scope).
    function: str
    #: True for a bound-method reference that is not called where it is written
    #: (``push = manager.execute``, ``signal.connect(pm.mark_dirty)``): it is counted
    #: like a call, because it is one later.
    reference: bool = False
    #: The positional arguments, each ``call:<callee>`` (a construction written in
    #: place), ``name:<variable>`` or ``<expr>``: which command a push pushes.
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Binding:
    """``target`` (a variable or trailing attribute name) is bound from ``source``."""

    target: str
    #: ("call", callee) | ("name", key) | ("annotation", text)
    kind: str
    value: str


@dataclass(frozen=True)
class ModuleFacts:
    rel: str
    classes: tuple[ClassFact, ...]
    calls: tuple[Site, ...]
    stores: tuple[Site, ...]
    bindings: tuple[Binding, ...]
    dialog_refs: tuple[tuple[int, str], ...]
    persistence_refs: tuple[tuple[int, str], ...]
    writes: tuple[tuple[int, str], ...]
    #: Mentions of a surface's class or accessor (``SURFACE_TOKENS``): a Name, an
    #: attribute, an import or a string annotation.
    surface_refs: tuple[tuple[int, str], ...] = ()
    #: ``(function, variable, callee)`` for each ``variable = Callee(...)`` inside a
    #: function: what a local name was constructed from.
    local_ctors: tuple[tuple[str, str, str], ...] = ()
    #: Qualified names of the functions decorated ``@operation`` (#1176 P1-9). G1/G2
    #: exempt code under ``ui/operations/`` only when one of these reaches it.
    operation_functions: tuple[str, ...] = ()
    #: Every function defined in the module, qualified (``plan_vertex_edit.release``).
    #: The operation-site call graph may only follow a call to one of these names; a
    #: method name like ``execute`` is not a helper just because it appears in a call.
    function_names: tuple[str, ...] = ()
    #: Candidate flat writes on a plan object (#1176 P1-12): ``Site(line, attr-or-method,
    #: receiver, ...)`` for an attribute store, a ``.metadata[...]`` subscript store or a
    #: collection mutator on the scene or the project manager. Filtered by
    #: ``check_agent_parity._flat_write_key``, which owns the documented transient rule.
    flat_writes: tuple[Site, ...] = ()
    #: Package imports for following named helper calls across modules (G6).
    imports: tuple[tuple[str, str], ...] = ()


def tail(node: ast.AST) -> str:
    """Trailing name of a reference: ``a.b.c`` -> ``c``, ``f`` -> ``f``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _decorator_tail(node: ast.expr) -> str:
    """Trailing name of a decorator: ``operation`` for ``@operation`` and ``@operation(...)``."""
    return tail(node.func if isinstance(node, ast.Call) else node)


def receiver_key(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return f"{tail(node.func) or '<expr>'}()"
    if isinstance(node, ast.Subscript):
        return f"{receiver_key(node.value)}[]"
    return "<expr>"


def _indexed_plan_owner(node: ast.expr) -> str | None:
    """Trace nested writes through indexing, stopping at calls and local aliases."""
    indexed = False
    while isinstance(node, ast.Attribute | ast.Subscript):
        if isinstance(node, ast.Subscript):
            indexed = True
        elif indexed:
            owner = receiver_key(node.value)
            if node.attr == "metadata" or owner in SCENE_AND_MANAGER_RECEIVERS:
                return f"{owner}.{node.attr}[]"
        node = node.value
    return None


def _resolved(raw: dict[str, str]) -> dict[str, str]:
    """Follow ``B -> A`` alias chains to their end (cycles stop where they close)."""
    resolved: dict[str, str] = {}
    for name in raw:
        seen = {name}
        current = raw[name]
        while current in raw and current not in seen:
            seen.add(current)
            current = raw[current]
        resolved[name] = current
    return resolved


def _open_writes(node: ast.Call) -> bool:
    mode: ast.expr | None = node.args[1] if len(node.args) > 1 else None
    for keyword in node.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return any(flag in mode.value for flag in "wax+")
    return mode is not None  # a computed mode: assume it may write


def _binding_sources(value: ast.expr) -> Iterator[tuple[str, str]]:
    """Where a bound value comes from; a ``call`` source is resolved through aliases later."""
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "getattr"
        and len(value.args) >= 2
        and isinstance(value.args[1], ast.Constant)
        and isinstance(value.args[1].value, str)
    ):
        # ``getattr(window, "_project_manager", None)`` reads that attribute.
        yield "name", value.args[1].value
    elif isinstance(value, ast.Call):
        yield "call", tail(value.func)
    elif isinstance(value, ast.Name | ast.Attribute):
        yield "name", receiver_key(value)
    elif isinstance(value, ast.BoolOp):
        for operand in value.values:
            yield from _binding_sources(operand)
    elif isinstance(value, ast.IfExp):
        yield from _binding_sources(value.body)
        yield from _binding_sources(value.orelse)
    elif isinstance(value, _LITERALS):
        # ``seen = set()`` is a call; ``seen = {1}`` or ``[]`` is a literal: never a store.
        yield "literal", type(value).__name__


_LITERALS = (
    ast.List, ast.Set, ast.Dict, ast.Tuple, ast.Constant, ast.ListComp, ast.SetComp,
    ast.DictComp, ast.GeneratorExp, ast.JoinedStr,
)


_RawCall = tuple[
    int, str, bool, "str | None", int, tuple[str, ...], str, bool, tuple[str, ...]
]


def _arg_refs(node: ast.Call) -> tuple[str, ...]:
    out: list[str] = []
    for arg in node.args:
        if isinstance(arg, ast.Call) and tail(arg.func):
            out.append(f"call:{tail(arg.func)}")
        elif isinstance(arg, ast.Name):
            out.append(f"name:{arg.id}")
        else:
            out.append("<expr>")
    return tuple(out)



class _Walker:
    """One pass over a module; names are resolved through its aliases at the end."""

    def __init__(self, rel: str, tree: ast.Module) -> None:
        self.rel = rel
        self.raw_aliases: dict[str, str] = {}
        self.imports: list[tuple[str, str]] = []
        self.class_nodes: list[tuple[ast.ClassDef, tuple[str, ...]]] = []
        self.self_attrs: dict[tuple[str, ...], set[str]] = {}
        self.raw_calls: list[_RawCall] = []
        self.factories: dict[str, list[tuple[str, str]]] = {}
        self.factory_calls: list[tuple[ast.Call, tuple[str, ...], str]] = []
        self.call_funcs: set[int] = set()
        self.raw_ctors: list[tuple[str, str, str]] = []
        self.raw_writes: list[tuple[int, str, bool, bool]] = []
        self.stores: list[Site] = []
        self.raw_bindings: list[Binding] = []
        self.dialog_refs: list[tuple[int, str]] = []
        self.persistence: list[tuple[int, str]] = []
        self.surface_refs: list[tuple[int, str]] = []
        #: #1176 P1-9: a helper under ui/operations/ is exempt only when an @operation
        #: reaches it; these are the roots of that call graph.
        self.operation_functions: list[str] = []
        #: Every function defined here, qualified; the call graph follows only these.
        self.function_names: list[str] = []
        #: #1176 P1-12: candidate flat writes on a plan object (see ``ModuleFacts``).
        self.flat: list[Site] = []
        self.visit(tree, (), (), "")
        # A dispatch table may be defined below the caller. Resolve string-keyed
        # literals after visiting the whole module, before resolving aliases.
        for call, classes, fn in self.factory_calls:
            subscript = call.func
            assert isinstance(subscript, ast.Subscript)
            choices = self.factories.get(tail(subscript.value), [])
            key = subscript.slice
            for label, factory in choices:
                if isinstance(key, ast.Constant) and key.value != label:
                    continue
                self.raw_calls.append(
                    (call.lineno, factory, True, None, len(call.args) + len(call.keywords),
                     classes, fn, False, _arg_refs(call))
                )
        aliases = _resolved(self.raw_aliases)
        self.aliases = aliases
        self.calls = [
            Site(
                line, aliases.get(name, name) if bare else name, receiver, nargs, classes, fn,
                reference,
                tuple(
                    f"call:{aliases.get(a[5:], a[5:])}" if a.startswith("call:") else a
                    for a in args
                ),
            )
            for line, name, bare, receiver, nargs, classes, fn, reference, args
            in self.raw_calls
        ]
        self.local_ctors = [
            (fn, target, aliases.get(callee, callee)) for fn, target, callee in self.raw_ctors
        ]
        self.bindings = [
            Binding(b.target, b.kind, aliases.get(b.value, b.value)) if b.kind == "call" else b
            for b in self.raw_bindings
        ]
        self.writes: list[tuple[int, str]] = []
        for line, name, bare, opens in self.raw_writes:
            resolved = aliases.get(name, name) if bare else name
            if resolved == "open" and bare:
                if opens:
                    self.writes.append((line, "open"))
            elif resolved in WRITE_CALLS:
                self.writes.append((line, resolved))
        self.classes = [self.class_fact(node, outer) for node, outer in self.class_nodes]

    def bind(self, target: ast.expr, value: ast.expr | None, annotation: ast.expr | None) -> None:
        if not isinstance(target, ast.Name | ast.Attribute):
            return
        key = receiver_key(target)
        if isinstance(value, ast.Dict):
            for label, factory in zip(value.keys, value.values, strict=True):
                if (isinstance(label, ast.Constant) and isinstance(label.value, str)
                        and isinstance(factory, ast.Name | ast.Attribute)):
                    self.factories.setdefault(key, []).append((label.value, tail(factory)))
        if value is not None:
            for kind, source in _binding_sources(value):
                self.raw_bindings.append(Binding(key, kind, source))
        if annotation is not None:
            self.annotate(key, annotation)

    def annotate(self, key: str, annotation: ast.expr) -> None:
        text = ast.unparse(annotation)
        self.raw_bindings.append(Binding(key, "annotation", text))
        for token in SURFACE_TOKENS:
            if mentions(text, token):
                self.surface_refs.append((annotation.lineno, token))

    def visit(
        self, node: ast.AST, classes: tuple[str, ...], functions: tuple[str, ...], function: str
    ) -> None:
        if isinstance(node, ast.ClassDef):
            self.class_nodes.append((node, classes))
            for expr in (*node.decorator_list, *node.bases, *node.keywords):
                self.visit(expr, classes, functions, function)
            inner = (*classes, node.name)
            scope = (*functions, node.name) if functions else ()
            for statement in node.body:
                self.visit(statement, inner, scope, ".".join(scope))
            return
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            inner_functions = (*(functions or classes), node.name)
            joined = ".".join(inner_functions)
            self.function_names.append(joined)
            if any(_decorator_tail(decorator) == "operation" for decorator in node.decorator_list):
                self.operation_functions.append(joined)
            for decorator in node.decorator_list:
                self.visit(decorator, classes, functions, function)
            arguments = node.args
            for argument in (
                *arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                arguments.vararg, arguments.kwarg,
            ):
                if argument is not None and argument.annotation is not None:
                    self.annotate(argument.arg, argument.annotation)
            for default in (*arguments.defaults, *arguments.kw_defaults):
                if default is not None:
                    self.visit(default, classes, functions, function)
            for statement in node.body:
                self.visit(statement, classes, inner_functions, joined)
            return
        if isinstance(node, ast.Call):
            self.call(node, classes, function)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self.store(target, classes, function)
                self.bind(target, node.value, None)
                if (
                    isinstance(target, ast.Name)
                    and isinstance(node.value, ast.Call)
                    and tail(node.value.func)
                ):
                    self.raw_ctors.append((function, target.id, tail(node.value.func)))
            if (
                len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Name | ast.Attribute)
            ):
                source = tail(node.value)
                if source and source != node.targets[0].id:
                    self.raw_aliases.setdefault(node.targets[0].id, source)
        elif isinstance(node, ast.AnnAssign):
            self.store(node.target, classes, function)
            self.bind(node.target, node.value, node.annotation)
        elif isinstance(node, ast.AugAssign):
            self.store(node.target, classes, function)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                self.store(target, classes, function)
        elif isinstance(node, ast.Name):
            self.reference(node.lineno, node.id)
            if (
                node.id == STACK_HELPER
                and isinstance(node.ctx, ast.Load)
                and id(node) not in self.call_funcs
            ):
                self.raw_calls.append(
                    (node.lineno, node.id, True, None, 1, classes, function, True, ())
                )
        elif isinstance(node, ast.Attribute):
            self.reference(node.lineno, node.attr)
            if (
                node.attr in REFERENCE_NAMES
                and isinstance(node.ctx, ast.Load)
                and id(node) not in self.call_funcs
            ):
                self.raw_calls.append(
                    (node.lineno, node.attr, False, receiver_key(node.value), 1, classes,
                     function, True, ())
                )
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                self.reference(node.lineno, alias.name.split(".")[-1])
                if isinstance(node, ast.ImportFrom):
                    package = node.module or ""
                    if node.level:
                        parent = ["open_garden_planner", *self.rel.split("/")[:-node.level]]
                        package = ".".join([*parent, package]).rstrip(".")
                    # The call walker has already resolved bare aliases to alias.name.
                    self.imports.append((alias.name, f"{package}.{alias.name}"))
                    if alias.asname:
                        self.imports.append((alias.asname, f"{package}.{alias.name}"))
                else:
                    # G6 matches receiver_key (the final attribute of a dotted
                    # receiver), so a.b.c.ask() needs c here, not the binding a.
                    self.imports.append((alias.asname or alias.name.split(".")[-1], alias.name))
                if isinstance(node, ast.ImportFrom) and alias.asname and alias.asname != alias.name:
                    self.raw_aliases[alias.asname] = alias.name
        for child in ast.iter_child_nodes(node):
            self.visit(child, classes, functions, function)

    def reference(self, line: int, name: str) -> None:
        if name in DIALOG_NAMES:
            self.dialog_refs.append((line, name))
        if name in PERSISTENCE_NAMES:
            self.persistence.append((line, name))
        if name in SURFACE_TOKENS:
            self.surface_refs.append((line, name))

    def call(self, node: ast.Call, classes: tuple[str, ...], function: str) -> None:
        func = node.func
        self.call_funcs.add(id(func))
        nargs = len(node.args) + len(node.keywords)
        if isinstance(func, ast.Subscript):
            self.factory_calls.append((node, classes, function))
        if (
            isinstance(func, ast.Call)
            and isinstance(func.func, ast.Name)
            and func.func.id == "getattr"
            and len(func.args) >= 2
            and isinstance(func.args[1], ast.Constant)
            and isinstance(func.args[1].value, str)
        ):
            # ``getattr(cm, "execute")(cmd)`` is ``cm.execute(cmd)``.
            self.raw_calls.append(
                (node.lineno, func.args[1].value, False, receiver_key(func.args[0]), nargs,
                 classes, function, False, _arg_refs(node))
            )
        # A bare name resolves through the module's aliases (``import A as B``,
        # ``B = A``); an attribute call keeps its attribute name, which is the
        # real one (``commands.CreateItemCommand(...)``).
        bare = isinstance(func, ast.Name)
        name = func.id if isinstance(func, ast.Name) else tail(func)
        receiver = receiver_key(func.value) if isinstance(func, ast.Attribute) else None
        if bare and name == "getattr" and len(node.args) >= 2:
            owner, method = receiver_key(node.args[0]), node.args[1]
            if owner in MANAGER_RECEIVERS:
                # Direct calls with literal names were recorded above. A method
                # handed to a callback is a push too, like a dotted reference.
                if not isinstance(method, ast.Constant):
                    self.raw_calls.append(
                        (node.lineno, DYNAMIC_MANAGER_METHOD, False, owner, 1, classes,
                         function, True, ())
                    )
                elif method.value in STACK_METHODS and id(node) not in self.call_funcs:
                    self.raw_calls.append(
                        (node.lineno, method.value, False, owner, 1, classes, function, True, ())
                    )
        if (
            bare and name in {"setattr", "delattr"} and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
        ):
            # A literal setattr is the same write as a dotted assignment, for
            # both settings setters and flat plan fields. Reuse both classifiers.
            ctx = ast.Del() if name == "delattr" else ast.Store()
            target = ast.Attribute(value=node.args[0], attr=node.args[1].value, ctx=ctx)
            self.store(ast.copy_location(target, node), classes, function)
        self.raw_calls.append(
            (node.lineno, name, bare, receiver, nargs, classes, function, False, _arg_refs(node))
        )
        if isinstance(func, ast.Attribute):
            if name == "set_metadata" or (
                name in GEOMETRY_MUTATORS
                and (receiver in ITEM_ATTRIBUTE_RECEIVERS or receiver in DOMAIN_RECEIVERS)
                and self.rel.startswith(("app/", "ui/")) and not self.rel.startswith("ui/canvas/")
            ):
                # GUI handlers must not edit a canvas item directly. The canvas
                # itself also calls these for previews and geometry restoration.
                self.flat.append(Site(node.lineno, f"{name}()", receiver, nargs, classes, function))
            elif (
                (name in COLLECTION_MUTATORS or name in MAPPING_MUTATORS or name in GEOMETRY_MUTATORS)
                and (indexed := _indexed_plan_owner(func.value))
            ):
                self.flat.append(Site(node.lineno, f"{name}()", indexed, nargs, classes, function))
            elif isinstance(func.value, ast.Attribute):
                owner = receiver_key(func.value.value)
                field = func.value.attr
                on_plan = owner in SCENE_AND_MANAGER_RECEIVERS
                if on_plan and name in COLLECTION_MUTATORS:
                    # Preserve the #1176 key for ``scene.<list>.append(x)`` and friends.
                    self.flat.append(Site(node.lineno, name, f"{owner}.{field}", nargs, classes, function))
                elif name in MAPPING_MUTATORS and (on_plan or field == "metadata"):
                    self.flat.append(
                        Site(node.lineno, f"{name}()", f"{owner}.{field}", nargs, classes, function)
                    )
        self.raw_writes.append((node.lineno, name, bare, bare and _open_writes(node)))

    def store(self, target: ast.expr, classes: tuple[str, ...], function: str) -> None:
        if isinstance(target, ast.Attribute):
            receiver = receiver_key(target.value)
            self.stores.append(Site(target.lineno, target.attr, receiver, 1, classes, function))
            field = f"{target.attr}.delete()" if isinstance(target.ctx, ast.Del) else target.attr
            if receiver in PLAN_ATTRIBUTE_RECEIVERS or receiver in DOMAIN_RECEIVERS:
                self.flat.append(
                    Site(target.lineno, field, receiver, 1, classes, function)
                )
            elif indexed := _indexed_plan_owner(target.value):
                self.flat.append(Site(target.lineno, f"{field}[]", indexed, 1, classes, function))
            elif (
                receiver == "self"
                and classes
                and classes[-1].endswith("Item")
                and self.rel.startswith("ui/canvas/items/")
            ):
                # #1176 P1-12: a canvas ITEM writing its own plan fields. A helper
                # overlay in the same folder (AnnotationLabel, AngleDisplay, a handle)
                # is not a plan object, hence the class-name rule. Transient
                # interaction and cache state is filtered at count time.
                self.flat.append(
                    Site(target.lineno, field, "self", 1, classes, function)
                )
            if receiver == "self" and classes and not isinstance(target.ctx, ast.Del):
                self.self_attrs.setdefault(classes, set()).add(target.attr)
        elif isinstance(target, ast.Subscript):
            owner = target.value
            if indexed := _indexed_plan_owner(owner):
                self.flat.append(Site(target.lineno, "value[]", indexed, 1, classes, function))
            elif isinstance(owner, ast.Attribute) and owner.attr == "metadata":
                self.flat.append(
                    Site(
                        target.lineno, "metadata[]", receiver_key(owner.value), 1, classes, function
                    )
                )
            elif isinstance(owner, ast.Attribute) and receiver_key(owner.value) in SCENE_AND_MANAGER_RECEIVERS:
                self.flat.append(
                    Site(target.lineno, f"{owner.attr}[]", receiver_key(owner.value), 1, classes, function)
                )
        elif isinstance(target, ast.Tuple | ast.List):
            for element in target.elts:
                self.store(element, classes, function)

    def class_fact(self, node: ast.ClassDef, outer: tuple[str, ...]) -> ClassFact:
        functions: list[str] = []
        properties: list[str] = []
        setters: list[str] = []
        for statement in node.body:
            if not isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            decorators = [ast.unparse(d) for d in statement.decorator_list]
            if any(d.endswith(".setter") for d in decorators):
                setters.append(statement.name)
            elif "property" in decorators or any(
                d.endswith("cached_property") for d in decorators
            ):
                properties.append(statement.name)
            else:
                functions.append(statement.name)
        chain = (*outer, node.name)
        attrs: set[str] = set()
        for key, names in self.self_attrs.items():
            if key[: len(chain)] == chain:
                attrs |= names
        return ClassFact(
            name=node.name,
            line=node.lineno,
            bases=tuple(self.aliases.get(tail(b), tail(b)) for b in node.bases if tail(b)),
            functions=tuple(functions),
            properties=tuple(properties),
            setters=tuple(setters),
            self_attrs=tuple(sorted(attrs)),
            outer=outer,
        )


_CACHE: dict[tuple[str, str], ModuleFacts] = {}


def module_facts(rel: str, text: str) -> ModuleFacts:
    key = (rel, hashlib.sha256(text.encode("utf-8")).hexdigest())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    walker = _Walker(rel, ast.parse(text, filename=rel))
    facts = ModuleFacts(
        rel=rel,
        classes=tuple(walker.classes),
        calls=tuple(walker.calls),
        stores=tuple(walker.stores),
        bindings=tuple(walker.bindings),
        dialog_refs=tuple(walker.dialog_refs),
        persistence_refs=tuple(walker.persistence),
        writes=tuple(walker.writes),
        surface_refs=tuple(sorted(set(walker.surface_refs))),
        local_ctors=tuple(walker.local_ctors),
        operation_functions=tuple(walker.operation_functions),
        function_names=tuple(walker.function_names),
        flat_writes=tuple(walker.flat),
        imports=tuple(walker.imports),
    )
    _CACHE[key] = facts
    return facts


def in_operations(rel: str) -> bool:
    return rel == OPERATIONS_DIR or rel.startswith(OPERATIONS_DIR + "/")


@dataclass
class Tree:
    """Facts for every module of one checkout."""

    root: Path
    modules: dict[str, ModuleFacts]

    @property
    def base(self) -> Path:
        return self.root / PACKAGE

    def outside_operations(self) -> Iterator[ModuleFacts]:
        return (m for rel, m in sorted(self.modules.items()) if not in_operations(rel))

    def operations(self) -> Iterator[ModuleFacts]:
        return (m for rel, m in sorted(self.modules.items()) if in_operations(rel))

    def class_index(self) -> dict[str, list[tuple[str, ClassFact]]]:
        index: dict[str, list[tuple[str, ClassFact]]] = {}
        for rel, module in self.modules.items():
            for fact in module.classes:
                index.setdefault(fact.name, []).append((rel, fact))
        return index

    def command_classes(self) -> dict[str, tuple[str, int]]:
        """Every transitive subclass of ``Command``, by name -> (module, line).

        Found across the whole package, not only the three command modules, so a
        command class defined anywhere is counted. ``Command`` itself is excluded
        (it is abstract and never constructed).
        """
        root_module, root_name = COMMAND_ROOT
        roots = [
            f for f in self.modules.get(root_module, _EMPTY).classes if f.name == root_name
        ]
        if not roots:
            return {}
        names = {root_name}
        found: dict[str, tuple[str, int]] = {}
        while True:
            grown = False
            for rel, module in self.modules.items():
                for fact in module.classes:
                    if fact.name not in names and any(b in names for b in fact.bases):
                        names.add(fact.name)
                        found[fact.name] = (rel, fact.line)
                        grown = True
            if not grown:
                return found

    def subclasses_of(self, name: str) -> set[str]:
        names = {name}
        while True:
            grown = {
                fact.name
                for module in self.modules.values()
                for fact in module.classes
                if fact.name not in names and any(b in names for b in fact.bases)
            }
            if not grown:
                return names
            names |= grown


_EMPTY = ModuleFacts("", (), (), (), (), (), (), ())


def python_files(base: Path) -> Iterable[Path]:
    return sorted(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)


def scan(root: Path) -> Tree:
    base = root / PACKAGE
    modules = {
        path.relative_to(base).as_posix(): module_facts(
            path.relative_to(base).as_posix(), path.read_text(encoding="utf-8")
        )
        for path in python_files(base)
    }
    return Tree(root, modules)


def mentions(annotation: str, cls: str) -> bool:
    return re.search(rf"\b{re.escape(cls)}\b", annotation) is not None
