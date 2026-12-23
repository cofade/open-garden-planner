"""Agent parity gates G1-G4, G6 and G7, and the exemption label check (#814, ADR-084).

Every user action is one operation in ``src/open_garden_planner/ui/operations/``
that the GUI and the MCP tool both call. These gates make the build enforce it:

- **G1** counts, outside ``ui/operations/``, the constructions of each ``Command``
  subclass and the pushes onto the undo stack (``execute(cmd)``,
  ``register_applied(cmd)``, ``register_applied_with_membership(...)``).
- **G2** counts, outside ``ui/operations/``, the writes that bypass the undo stack:
  ``ProjectManager``'s public mutators (``mark_dirty`` among them), the public
  mutators of the app-wide stores and the ``AppSettings`` property setters. Calls
  inside a ``Command`` subclass (the undo path itself) and an object's calls on
  itself are not counted. A partition check keeps the store table complete.
- **G3** allows ``ChangePropertyCommand`` to be constructed only in the object
  property table's one applicator, ``ui/object_property_apply.py`` (#816): every
  other construction is counted against a baseline of zero.
- **G4** (``scripts/agent_parity_tools.py``) pairs operations and tools: every tool
  names a registered operation, every operation is reached by a tool (or resource or
  prompt) or is exempted, no exemption is dead, every call names only real operation
  parameters and every required one, and every parameter of every non-exempt operation
  is either passed by at least one registered tool or listed in ``GUI_ONLY_KWARGS`` with
  its reason (#1176 P1-10).
- **G5** is the parity scenario suite under ``tests/parity/`` (pytest; it needs the app).
- **G6** forbids, inside ``ui/operations/``, Qt's dialog classes, the package's own
  dialog classes (subclasses of ``DIALOG_BASES``, found by AST) and ``.exec(`` calls.
- **G7** (#815, ``scripts/agent_parity_gui_sources.py``) counts the GUI entry points
  that do not declare their operation through ``ui/operations/binding.py``.

The counts live in ``quality/agent-parity-baseline.json`` (G7's in its ``g7_v3``
section), keyed by class and method name (never by file, so moving code does not
trip a gate). A count above
its number fails; a count below it fails too, until the file is lowered with
``--update-baseline``, so the file always states the truth. ``--update-baseline``
only ever lowers numbers (it writes the file afresh when it does not exist).

``--exemptions-vs-base`` additionally compares the exemption list and the baseline
with the pull request's base branch: a new exemption (or live-preview exception)
needs the owner's label ``agent-parity-exemption``; a raised baseline number fails
whatever the labels. The label is a visible barrier, not a lock: the control that
counts is that the owner merges by hand. On any event other than a pull request
the comparison does nothing. When the base has no baseline file (the pull request
that introduces the gates) there is nothing to compare the baseline with: the run
prints a bootstrap notice that names the live-preview exceptions the pull request
establishes, and the label check on them takes effect from the next pull request.

Standard library only (the "Agent context parity" CI job has no project
environment). No flag, variable or marker switches a gate off.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.agent_parity_gui_sources import PREVIOUS_SECTION as G7_PREVIOUS
from scripts.agent_parity_gui_sources import SECTION as G7_SECTION
from scripts.agent_parity_gui_sources import check_g7, g7_counts, lower_g7, widen_v2
from scripts.agent_parity_gui_sources import valid_count as valid_g7_count
from scripts.agent_parity_sources import (
    COLLECTION_MUTATORS,
    COMMAND_LIFECYCLE,
    COMMAND_MODULES,
    COMMAND_ROOT,
    DIALOG_BASES,
    DIALOG_NAMES,
    DOMAIN_RECEIVERS,
    DYNAMIC_MANAGER_METHOD,
    EXEC_NAMES,
    FOREIGN_RECEIVERS,
    ITEM_ATTRIBUTE_RECEIVERS,
    MANAGER_RECEIVERS,
    NOT_MANAGER_RECEIVERS,
    NOT_STORE_MODULES,
    OPERATIONS_DIR,
    PACKAGE,
    STACK_HELPER,
    STACK_METHODS,
    STORE_MODULES,
    SURFACES,
    TRANSIENT_ATTR_PREFIXES,
    ModuleFacts,
    Site,
    Surface,
    Tree,
    in_operations,
    mentions,
    module_facts,
    scan,
)
from scripts.agent_parity_tools import (
    GUI_ONLY_MODULE,
    GUI_ONLY_NAME,
    TOOLS_DIR,
    check_g4,
    fixed_arguments,
    scan_surface,
    surface_from_sources,
)

BASELINE = "quality/agent-parity-baseline.json"
EXEMPTIONS = "quality/agent-parity-exemptions.json"
#: Written by the parity scenario harness (G5): tool name -> the Command classes
#: its call really executed. Read here to validate live-preview exceptions.
OBSERVED = "tests/parity/observed_commands.json"
LABEL = "agent-parity-exemption"
EXEMPTION_CATEGORIES: dict[str, str] = {
    "security": "a user-only setting, consent or network action no tool may read or change (Agent API switches, port, token, API keys, address lookup)",
    "os_dialog": "an action that only opens an operating-system window; a parameter replaces it",
    "help": "About, About Qt, Keyboard Shortcuts",
    "process": "Exit",
}
PROPERTY_COMMAND = "ChangePropertyCommand"
#: The one module that may construct it (G3, #816), relative to the package.
PROPERTY_MODULE = "ui/object_property_apply.py"
SECTIONS = (
    "G1_constructions", "G1_stack_calls", "G2_writes", "G3_constructions",
    # #1176 P1-9: sites under ui/operations/ that no @operation reaches. Keyed by
    # file::function::name (not by command class) so an existing G1 key never rises.
    "G1_operation_sites", "G2_operation_sites",
    # #1176 P1-12: direct attribute/subscript writes and collection mutators on plan
    # objects (a widened scan, under its own section name).
    "G2_flat_writes",
    "G2_in_place_writes",  # #826: mapping writes, domain attributes and non-command slots
)
SECTION_TEXT = {
    "G1_constructions": "is constructed {n} times outside ui/operations/",
    "G1_stack_calls": "is called {n} times outside ui/operations/",
    "G2_writes": "is written {n} times outside ui/operations/",
    "G3_constructions": f"is constructed {{n}} times outside {PROPERTY_MODULE}",
    "G1_operation_sites": "is built or pushed {n} times by a helper under ui/operations/ "
    "that no @operation reaches",
    "G2_operation_sites": "is written {n} times by a helper under ui/operations/ "
    "that no @operation reaches",
    "G2_flat_writes": "is written directly {n} times on a plan object",
    "G2_in_place_writes": "is changed in place {n} times outside an operation",
}
SECTION_FIX = {
    "G1_constructions": "build the command inside an operation in "
    f"{PACKAGE}/{OPERATIONS_DIR}/ and call that operation from here (ADR-084)",
    "G1_stack_calls": "push the command from an operation in "
    f"{PACKAGE}/{OPERATIONS_DIR}/ and call that operation from here (ADR-084)",
    "G2_writes": "make the change inside an operation in "
    f"{PACKAGE}/{OPERATIONS_DIR}/ and call that operation from here (ADR-084)",
    "G3_constructions": "set the property through the object property table and its "
    "one applicator, ui/object_property_apply.py (#816)",
    "G1_operation_sites": "call the helper from the @operation that performs the user "
    "action, or record it in the audit and open a follow-up issue (ADR-084, #1176)",
    "G2_operation_sites": "call the helper from the @operation that performs the user "
    "action, or record it in the audit and open a follow-up issue (ADR-084, #1176)",
    "G2_flat_writes": "make the change through an operation in "
    f"{PACKAGE}/{OPERATIONS_DIR}/ (ADR-084, #1176)",
    "G2_in_place_writes": "make the change through an operation in "
    f"{PACKAGE}/{OPERATIONS_DIR}/ (ADR-084, #826)",
}
BASELINE_COMMENT = (
    "Shrink-only counts of the agent parity gates G1-G3 (#814) and G7 (#815, the g7_v3 "
    "section), ADR-084. Generated with `python scripts/check_agent_parity.py "
    "--update-baseline`, which only ever lowers a number. Never raise one: build the "
    "change inside an operation, or declare a GUI entry through "
    "ui/operations/binding.py. Regenerated after #813's operations layer and #816's "
    "property applicator were merged in."
)
LIVE_PREVIEW_KEYS = {"file", "function", "commands", "reason"}


@dataclass
class Counts:
    sections: dict[str, dict[str, int]] = field(
        default_factory=lambda: {section: {} for section in SECTIONS}
    )
    sites: dict[tuple[str, str], list[str]] = field(default_factory=dict)

    def add(self, section: str, key: str, rel: str, line: int) -> None:
        values = self.sections[section]
        values[key] = values.get(key, 0) + 1
        self.sites.setdefault((section, key), []).append(f"{PACKAGE}/{rel}:{line}")


@dataclass
class Report:
    errors: list[str]
    counts: Counts
    modules: int
    operations_modules: int
    command_classes: int


def _read_json(root: Path, rel: str) -> tuple[Any, str | None]:
    path = root / rel
    if not path.exists():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except json.JSONDecodeError as exc:
        return None, f"{rel}: not valid JSON ({exc})"


# ------------------------------------------------------------------- receivers


def _innermost(site: Site) -> str | None:
    return site.classes[-1] if site.classes else None


def _in_command_body(site: Site, commands: Mapping[str, object]) -> bool:
    return any(name in commands for name in site.classes)


_BOUND: dict[int, tuple[ModuleFacts, dict[str, set[str]]]] = {}


def _bindings(module: ModuleFacts) -> dict[str, set[str]]:
    """Receiver name -> the surfaces this module binds it to (memoised per facts object)."""
    cached = _BOUND.get(id(module))
    if cached is not None and cached[0] is module:
        return cached[1]
    bound = _compute_bindings(module)
    _BOUND[id(module)] = (module, bound)
    return bound


def _compute_bindings(module: ModuleFacts) -> dict[str, set[str]]:
    bound: dict[str, set[str]] = {
        name: {surface.name} for surface in SURFACES for name in surface.receivers
    }
    names: list[tuple[str, str]] = []
    for binding in module.bindings:
        for surface in SURFACES:
            constructed = binding.kind == "call" and binding.value in (
                *surface.accessors, surface.cls
            )
            annotated = binding.kind == "annotation" and mentions(binding.value, surface.cls)
            if constructed or annotated:
                bound.setdefault(binding.target, set()).add(surface.name)
        if binding.kind == "name":
            names.append((binding.target, binding.value))
    changed = True
    while changed:
        changed = False
        for target, source in names:
            extra = bound.get(source, set()) - bound.get(target, set())
            if extra:
                bound.setdefault(target, set()).update(extra)
                changed = True
    return bound


#: Constructors whose result is never a store: the builtin containers. A call of a
#: CamelCase name that is not a surface class (``QPainter(...)``) is foreign too.
_BUILTIN_TYPES = frozenset(
    {
        "set", "list", "dict", "frozenset", "tuple", "str", "bytes", "bytearray", "int",
        "float", "bool", "defaultdict", "OrderedDict", "Counter", "deque",
    }
)
#: Annotations that say nothing about the type.
_UNTYPED = ("Any", "object")


def _foreign_names(module: ModuleFacts, surface_classes: set[str]) -> set[str]:
    """Receiver names this module binds ONLY to things that are not a store.

    Evidence per name: a literal, a builtin container or a CamelCase constructor that
    is not a surface class (or a subclass of one), or an annotation that names no
    surface (``painter: QPainter``, ``seen: set[str]``). A name with any other binding
    (a plain function call, an unannotated parameter's value) stays unexplained.
    Matched by name per module, like every other binding."""
    tokens = surface_classes | {a for surface in SURFACES for a in surface.accessors}
    evidence: dict[str, list[str | None]] = {}
    for binding in module.bindings:
        kind: str | None = None  # None: not foreign; "foreign"; or "=<source name>"
        if binding.kind == "literal":
            kind = "foreign"
        elif binding.kind == "call":
            value = binding.value
            if value not in tokens and (value in _BUILTIN_TYPES or value[:1].isupper()):
                kind = "foreign"
        elif binding.kind == "annotation":
            text = binding.value
            if not any(mentions(text, name) for name in (*surface_classes, *_UNTYPED)):
                kind = "foreign"
        elif binding.kind == "name":
            kind = "=" + binding.value
        evidence.setdefault(binding.target, []).append(kind)
    foreign: set[str] = set()
    changed = True
    while changed:
        changed = False
        for target, kinds in evidence.items():
            if target not in foreign and all(
                k == "foreign" or (k is not None and k[1:] in foreign) for k in kinds
            ):
                foreign.add(target)
                changed = True
    return foreign


def _classify(
    site: Site,
    surface: Surface,
    bound: Mapping[str, set[str]],
    own: set[str],
    foreign: Set[str] = frozenset(),
) -> str:
    """'match', 'internal', 'foreign' or 'unknown' for a write candidate."""
    receiver = site.receiver
    assert receiver is not None
    if receiver in FOREIGN_RECEIVERS:
        return "foreign"
    if receiver in ("self", "cls", "super()"):
        return "internal" if _innermost(site) in own else "foreign"
    if receiver.endswith("()"):
        callee = receiver[:-2]
        if callee in (*surface.accessors, surface.cls):
            return "match"
        return "unknown"
    surfaces = bound.get(receiver, set())
    if surface.name in surfaces:
        return "match"
    if surfaces or receiver in foreign:
        return "foreign"
    return "unknown"


_BUILTIN_METHODS = frozenset(
    name
    for kind in (object, list, dict, set, frozenset, str, bytes, int, float, tuple)
    for name in dir(kind)
)


def _defined_elsewhere(tree: Tree, name: str, cls: str) -> list[str]:
    """Classes other than ``cls`` that define ``name`` as a function, property or attribute."""
    return sorted(
        f"{rel}::{fact.name}"
        for rel, module in tree.modules.items()
        for fact in module.classes
        if fact.name != cls
        and (
            name in fact.functions
            or name in fact.properties
            or name in fact.setters
            or name in fact.self_attrs
        )
    )


# ---------------------------------------------------------------------- gates


def _live_preview(
    tree: Tree, entries: Any, commands: Mapping[str, object], root: Path
) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate the standing live-preview exception list of the baseline file.

    An entry exempts, inside ONE function, the constructions of the command
    classes it names and only the stack pushes whose command is visibly built from
    one of them there (``_pushed_classes``): a drag that has already changed the item
    and only registers its command at mouse release.
    An entry is allowed only for a command class that some operation also pushes
    (constructed under ``ui/operations/`` or observed by the parity scenarios in
    ``tests/parity/observed_commands.json``), so every exempted gesture has an
    agent path.
    """
    errors: list[str] = []
    if entries is None:
        return [], []
    if not isinstance(entries, list):
        return [], [f"{BASELINE}: live_preview_exceptions must be a list"]
    reached = _reached_operation_functions(tree)
    pushed = {
        site.name
        for module in tree.operations()
        for site in module.calls
        if site.name in commands and site.function in reached
    }
    observed, problem = _read_json(root, OBSERVED)
    if problem:
        errors.append(problem)
    elif observed is not None:
        if not isinstance(observed, dict) or not all(
            isinstance(v, list) and all(isinstance(c, str) for c in v) for v in observed.values()
        ):
            errors.append(f"{OBSERVED}: must map each tool name to a list of command class names")
        else:
            pushed |= {name for names in observed.values() for name in names}
    valid: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        where = f"{BASELINE}: live_preview_exceptions[{index}]"
        if not isinstance(entry, dict) or set(entry) != LIVE_PREVIEW_KEYS:
            errors.append(f"{where}: needs exactly the keys {sorted(LIVE_PREVIEW_KEYS)}")
            continue
        file, function, classes, reason = (
            entry["file"], entry["function"], entry["commands"], entry["reason"]
        )
        if not (isinstance(reason, str) and reason.strip()):
            errors.append(f"{where}: give the reason the gesture cannot be an operation call")
            continue
        if not (isinstance(classes, list) and classes and all(isinstance(c, str) for c in classes)):
            errors.append(f"{where}: commands must be a non-empty list of command class names")
            continue
        rel = file[len(PACKAGE) + 1:] if isinstance(file, str) and file.startswith(PACKAGE + "/") else None
        module = tree.modules.get(rel) if rel else None
        if module is None:
            errors.append(f"{where}: {file!r} is not a module under {PACKAGE}/")
            continue
        ok = True
        for name in classes:
            if name not in commands:
                errors.append(f"{where}: {name} is not a Command subclass")
                ok = False
            elif not any(
                site.name == name and _in_function(site, function) for site in module.calls
            ):
                errors.append(
                    f"{where}: {function} in {file} no longer constructs {name}; "
                    "drop the dead exception"
                )
                ok = False
            elif name not in pushed:
                errors.append(
                    f"{where}: {name} is pushed by no operation; an entry is allowed only for "
                    f"a command class that some operation also pushes (built under "
                    f"{PACKAGE}/{OPERATIONS_DIR}/ or observed in {OBSERVED})"
                )
                ok = False
        if ok:
            valid.append(entry)
    return valid, errors


def _in_function(site: Site, function: str) -> bool:
    return site.function == function or site.function.startswith(function + ".")


def _pushed_classes(module: ModuleFacts, site: Site) -> set[str]:
    """The classes a push's arguments are constructed from, in the push's function:
    ``execute(Cmd(...))``, or ``cmd = Cmd(...)`` then ``execute(cmd)``. Empty when an
    argument is anything else (a parameter, an attribute, a computed value)."""
    found: set[str] = set()
    for arg in site.args:
        if arg.startswith("call:"):
            found.add(arg[5:])
        elif arg.startswith("name:"):
            found |= {
                callee for fn, target, callee in module.local_ctors
                if fn == site.function and target == arg[5:]
            }
    return found


def _exempted(
    module: ModuleFacts, site: Site, name: str | None, live: list[dict[str, Any]],
    commands: Mapping[str, object],
) -> bool:
    """Whether a live-preview entry exempts this site: a construction of a class the
    entry names (``name``), or a push (``name`` None) whose pushed command is visibly
    constructed from a class the entry names, inside the entry's function. A push of
    anything else in that function stays counted."""
    for entry in live:
        if not (
            entry["file"] == f"{PACKAGE}/{module.rel}" and _in_function(site, entry["function"])
        ):
            continue
        if name is not None:
            if name in entry["commands"]:
                return True
            continue
        pushed = {cls for cls in _pushed_classes(module, site) if cls in commands}
        if pushed and pushed <= set(entry["commands"]):
            return True
    return False


def _reached_operation_functions(tree: Tree) -> set[str]:
    """Functions under ``ui/operations/`` reachable from an ``@operation`` (#1176 P1-9).

    A call graph by name inside ``ui/operations/``: the roots are the decorated
    functions, and a call is followed only when its tail names a function DEFINED there
    (``execute``/``save``/``update`` method calls are not helpers). A closure belongs to
    its enclosing function. Names are resolved without qualification, so two same-named
    helpers over-approximate reachability (a site is exempted, never invented); a helper
    no operation reaches stays counted.

    ``ui/operations/binding.py`` declares GUI wiring and constructs no command; it has
    no function in the graph and its imports are not counted as sites.
    """
    defined = {fn for module in tree.operations() for fn in module.function_names}
    by_tail: dict[str, set[str]] = {}
    for function in defined:
        # A nested function is reached through its parent below, never by a bare
        # call from another function; only module-level helpers are by name.
        if "." not in function:
            by_tail.setdefault(function, set()).add(function)
    # A nested function (``plan_vertex_edit.release``) is part of its enclosing
    # function's body: a reachable operation reaches its closures too.
    children: dict[str, set[str]] = {}
    for function in defined:
        parent, _, _ = function.rpartition(".")
        if parent:
            children.setdefault(parent, set()).add(function)
    edges: dict[str, set[str]] = {}
    reached: set[str] = set()
    module_stems = {module.rel.rsplit("/", 1)[-1].removesuffix(".py")
                    for module in tree.operations()}
    for module in tree.operations():
        reached.update(module.operation_functions)
        for site in module.calls:
            if not site.function:
                continue
            # A bare call is a helper; ``module.helper`` is one too. ``ctx.save()`` is
            # a method on an object, not a helper named save (the 1,354-name pollution
            # the #1176 review measured).
            if site.receiver is not None and site.receiver not in module_stems:
                continue
            targets = by_tail.get(site.name)
            if targets:
                edges.setdefault(site.function, set()).update(targets)
    frontier = list(reached)
    while frontier:
        caller = frontier.pop()
        for callee in (*edges.get(caller, ()), *children.get(caller, ())):
            if callee not in reached:
                reached.add(callee)
                frontier.append(callee)
    return reached


def _operation_site_key(rel: str, function: str, name: str) -> str:
    """A baseline key that names the unreachable helper, never the command class."""
    return f"{rel}::{function or '<module>'}::{name}"


def _count(tree: Tree, live: list[dict[str, Any]]) -> tuple[Counts, list[str]]:
    counts = Counts()
    errors: list[str] = []
    commands = tree.command_classes()
    property_commands = tree.subclasses_of(PROPERTY_COMMAND)
    managers = tree.subclasses_of("CommandManager")
    reached = _reached_operation_functions(tree)
    for module in tree.modules.values():
        rel = module.rel
        outside = not in_operations(rel)
        for site in module.calls:
            if site.name in property_commands and rel != PROPERTY_MODULE:
                counts.add("G3_constructions", PROPERTY_COMMAND, rel, site.line)
            if not outside and site.function in reached:
                continue  # an @operation (or something it calls) does this work
            if site.name == DYNAMIC_MANAGER_METHOD:
                errors.append(
                    f"{PACKAGE}/{rel}:{site.line}: G1: computed getattr on {site.receiver} "
                    "may expose a stack push. Fix: use a literal method name and push "
                    "from an operation"
                )
                continue
            if not outside:
                # #1176 P1-9: a plain helper under ui/operations/ is not an operation
                # just because of where the file is. Its command work is counted by
                # site, not by class, so no existing G1 number rises.
                if site.name in commands:
                    if not _exempted(module, site, site.name, live, commands):
                        counts.add(
                            "G1_operation_sites",
                            _operation_site_key(rel, site.function, site.name), rel, site.line,
                        )
                elif site.name == STACK_HELPER:
                    if not _exempted(module, site, None, live, commands):
                        counts.add(
                            "G1_operation_sites",
                            _operation_site_key(rel, site.function, site.name), rel, site.line,
                        )
                elif site.name in STACK_METHODS and site.receiver is not None and (
                    site.nargs >= 1 or site.reference
                ):
                    receiver = site.receiver
                    if receiver in ("self", "cls") and _innermost(site) in managers:
                        continue
                    if receiver in NOT_MANAGER_RECEIVERS:
                        continue
                    if receiver not in MANAGER_RECEIVERS:
                        errors.append(
                            f"{PACKAGE}/{rel}:{site.line}: G1: cannot tell whether "
                            f"{receiver}.{site.name}(...) pushes onto the undo stack. Fix: call "
                            "the command manager under one of the names in MANAGER_RECEIVERS of "
                            "scripts/agent_parity_sources.py, or list this receiver in "
                            "NOT_MANAGER_RECEIVERS there with the reason it is not the command "
                            "manager"
                        )
                        continue
                    if not _exempted(module, site, None, live, commands):
                        counts.add(
                            "G1_operation_sites",
                            _operation_site_key(rel, site.function, site.name), rel, site.line,
                        )
                continue
            if site.name in commands:
                if not _exempted(module, site, site.name, live, commands):
                    counts.add("G1_constructions", site.name, rel, site.line)
            elif site.name == STACK_HELPER:
                if not _exempted(module, site, None, live, commands):
                    counts.add("G1_stack_calls", site.name, rel, site.line)
            elif site.name in STACK_METHODS and site.receiver is not None and (
                site.nargs >= 1 or site.reference
            ):
                receiver = site.receiver
                if receiver in ("self", "cls") and _innermost(site) in managers:
                    continue  # the manager's own bookkeeping
                if receiver in NOT_MANAGER_RECEIVERS:
                    continue
                if receiver not in MANAGER_RECEIVERS:
                    errors.append(
                        f"{PACKAGE}/{rel}:{site.line}: G1: cannot tell whether "
                        f"{receiver}.{site.name}(...) pushes onto the undo stack. Fix: call the "
                        "command manager under one of the names in MANAGER_RECEIVERS of "
                        "scripts/agent_parity_sources.py, or list this receiver in "
                        "NOT_MANAGER_RECEIVERS there with the reason it is not the command manager"
                    )
                    continue
                if not _exempted(module, site, None, live, commands):
                    counts.add("G1_stack_calls", site.name, rel, site.line)
    errors += _count_writes(tree, counts, commands, reached)
    return counts, errors


def _flat_write_key(site: Site) -> str | None:
    """The baseline key for one flat write (#1176 P1-12), or ``None`` when excluded.

    A flat write is an attribute store on a plan object, a ``.metadata[...]`` subscript
    store, or a collection mutator on the scene or the project manager. The rules and
    their reasons live in ``scripts/agent_parity_sources.py``'s docstring and constants;
    this function is the one filter, so the count and the self-tests cannot disagree.
    """
    is_item_receiver = (
        site.receiver == "self" or site.receiver in ITEM_ATTRIBUTE_RECEIVERS
        or site.receiver in DOMAIN_RECEIVERS
    )
    if (
        is_item_receiver
        and site.name != "metadata[]"
        and site.name not in COLLECTION_MUTATORS
        and any(site.name.startswith(prefix) for prefix in TRANSIENT_ATTR_PREFIXES)
    ):
        return None
    if site.name.endswith("()"):
        return f"mutate:{site.receiver}.{site.name}"
    if site.receiver == "self":
        owner = site.classes[-1] if site.classes else "self"
        return f"{owner}.{site.name}="
    if site.name == "metadata[]":
        return f"metadata:{site.function or '<module>'}"
    if site.name in COLLECTION_MUTATORS:
        return f"mutate:{site.receiver}.{site.name}"
    return f"{site.receiver}.{site.name}="


def _count_flat_writes(
    module: ModuleFacts, counts: Counts, reached: set[str], in_ops: bool,
    commands: Mapping[str, object],
) -> None:
    """Count the flat plan writes of ``module`` (G2's #1176 P1-12 sub-scan)."""
    if module.rel in COMMAND_MODULES:
        return
    for site in module.flat_writes:
        if in_ops and site.function in reached:
            continue
        key = _flat_write_key(site)
        if key is None:
            continue
        lifecycle = site.function.rsplit(".", 1)[-1]
        if lifecycle in COMMAND_LIFECYCLE and (
            lifecycle in ("__init__", "__new__", "from_dict") or _in_command_body(site, commands)
        ):
            continue
        # Preserve the original section even for a plant's metadata subscript:
        # that spelling was already visible regardless of its receiver.
        widened = (
            lifecycle in COMMAND_LIFECYCLE or site.name.endswith("()")
            or (site.name != "metadata[]" and (
                site.name.endswith("[]") or site.receiver in DOMAIN_RECEIVERS
            ))
        )
        section = "G2_in_place_writes" if widened else "G2_flat_writes"
        counts.add(section, key, module.rel, site.line)


def _count_writes(
    tree: Tree,
    counts: Counts,
    commands: Mapping[str, object],
    reached: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    reached = reached or set()
    setters: dict[str, tuple[str, ...]] = {}
    own: dict[str, set[str]] = {}
    for surface in SURFACES:
        fact = _surface_class(tree, surface)
        setters[surface.name] = fact.setters if fact else ()
        own[surface.name] = tree.subclasses_of(surface.cls)
    distinct: dict[tuple[str, str], bool] = {}
    mutator_names = {name for surface in SURFACES for name in surface.mutators}
    setter_names = {name for names in setters.values() for name in names}

    def distinctive(surface: Surface, name: str) -> bool:
        key = (surface.name, name)
        if key not in distinct:
            distinct[key] = name not in _BUILTIN_METHODS and not _defined_elsewhere(
                tree, name, surface.cls
            )
        return distinct[key]

    surface_classes = set().union(*own.values())

    def names_surface(module: ModuleFacts, surface: Surface) -> bool:
        # The store's own module defines it (core/project.py fills a ProjectData
        # from ProjectManager's fields); the rule is about the modules that use it.
        return module.rel != surface.module and any(
            token in (surface.cls, *surface.accessors) for _line, token in module.surface_refs
        )

    for module in tree.modules.values():
        in_ops = in_operations(module.rel)
        bound = _bindings(module)
        foreign = _foreign_names(module, surface_classes)
        _count_flat_writes(module, counts, reached, in_ops, commands)
        candidates = [
            (site, site.name, False)
            for site in module.calls
            if site.receiver is not None and site.name in mutator_names
        ] + [(site, site.name, True) for site in module.stores if site.name in setter_names]
        for site, name, is_store in candidates:
            if in_ops and site.function in reached:
                continue  # an @operation (or something it calls) does this write
            if _in_command_body(site, commands):
                continue
            for surface in SURFACES:
                if is_store:
                    if name not in setters[surface.name]:
                        continue
                    key = f"{surface.name}.{name}="
                elif name in surface.mutators:
                    key = f"{surface.name}.{name}"
                else:
                    continue
                # The "bound only to something else" evidence relaxes only the rule for
                # a COMMON name; a distinctive mutator keeps failing closed on it.
                verdict = _classify(
                    site, surface, bound, own[surface.name],
                    frozenset() if distinctive(surface, name) else foreign,
                )
                if verdict == "match":
                    if in_ops:
                        # #1176 P1-9: keyed by the helper, so no existing G2 key rises.
                        counts.add(
                            "G2_operation_sites",
                            _operation_site_key(module.rel, site.function, key),
                            module.rel, site.line,
                        )
                    else:
                        counts.add("G2_writes", key, module.rel, site.line)
                    continue
                if verdict != "unknown":
                    continue
                spelled = f"{site.receiver}.{name}" + (" = ..." if is_store else "(...)")
                if distinctive(surface, name):
                    errors.append(
                        f"{PACKAGE}/{module.rel}:{site.line}: G2: cannot tell whether "
                        f"{spelled} writes {surface.name}. Fix: reach it through "
                        f"{_spellings(surface)} in this module, or add the receiver name to "
                        f"the {surface.name} entry of SURFACES in scripts/agent_parity_sources.py"
                    )
                elif names_surface(module, surface):
                    errors.append(
                        f"{PACKAGE}/{module.rel}:{site.line}: G2: cannot tell whether "
                        f"{spelled} writes {surface.name}: {name} is a common method name and "
                        f"this module names {surface.cls}. Fix: reach the store through "
                        f"{_spellings(surface)}, or, when the receiver is not the store, "
                        "annotate it with its own type, bind it to its constructor, or list it "
                        "in FOREIGN_RECEIVERS with the reason (scripts/agent_parity_sources.py)"
                    )
    return errors


def _spellings(surface: Surface) -> str:
    options = [f"{a}()" for a in surface.accessors] + [
        f"a name annotated or assigned as {surface.cls}"
    ]
    if surface.receivers:
        options.append("one of " + ", ".join(surface.receivers))
    return " or ".join(options)


def _surface_class(tree: Tree, surface: Surface) -> Any:
    module = tree.modules.get(surface.module)
    if module is None:
        return None
    for fact in module.classes:
        if fact.name == surface.cls and not fact.outer:
            return fact
    return None


def _partition(tree: Tree) -> list[str]:
    """Every public method of a surface is classified; every app-wide store is listed."""
    errors: list[str] = []
    known = {surface.name: surface for surface in SURFACES}
    for surface in SURFACES:
        fact = _surface_class(tree, surface)
        where = f"{PACKAGE}/{surface.module}"
        if fact is None:
            errors.append(
                f"{where}: G2: class {surface.cls} not found; update its entry in SURFACES "
                "of scripts/agent_parity_sources.py"
            )
            continue
        public = {name for name in fact.functions if not name.startswith("_")}
        listed = set(surface.mutators) | set(surface.readers)
        for name in sorted(public - listed):
            errors.append(
                f"{where}:{fact.line}: G2: {surface.cls}.{name} is a new public method; list it "
                f"in the mutators (its calls are then counted) or the readers of the "
                f"{surface.name} entry of SURFACES in scripts/agent_parity_sources.py"
            )
        for name in sorted(listed - public):
            errors.append(
                f"{where}:{fact.line}: G2: {surface.cls}.{name} is listed in SURFACES but is "
                "no longer a public method; drop it"
            )
        for name in sorted(set(surface.mutators) & set(surface.readers)):
            errors.append(f"{where}: G2: {surface.cls}.{name} is listed as both mutator and reader")
        for name in sorted(set(surface.reader_notes) - set(surface.readers)):
            errors.append(f"{where}: G2: reader note for {name}, which is not a reader")
    for rel, names in sorted(STORE_MODULES.items()):
        for name in names:
            if name not in known or known[name].module != rel:
                errors.append(f"STORE_MODULES: {rel} names {name}, which no SURFACES entry defines there")
    for surface in SURFACES:
        if surface.app_wide and surface.name not in STORE_MODULES.get(surface.module, ()):
            errors.append(f"STORE_MODULES: the app-wide surface {surface.name} is not listed")
    flagged = {}
    for rel, module in sorted(tree.modules.items()):
        if module.persistence_refs and module.writes:
            flagged[rel] = module
    for rel, module in flagged.items():
        if rel not in STORE_MODULES and rel not in NOT_STORE_MODULES:
            line, name = module.persistence_refs[0]
            wline, write = module.writes[0]
            errors.append(
                f"{PACKAGE}/{rel}:{line}: G2: this module reaches an app-wide location ({name}) "
                f"and writes ({write} at line {wline}), so it looks like a new app-wide store. "
                "Fix: add a SURFACES entry for its class and list the module in STORE_MODULES "
                "(its writes are then counted), or list it in NOT_STORE_MODULES with the reason "
                "it keeps no user data an action changes (scripts/agent_parity_sources.py)"
            )
    for rel in sorted((set(STORE_MODULES) | set(NOT_STORE_MODULES)) - set(flagged)):
        errors.append(
            f"{PACKAGE}/{rel}: G2: listed as a store module but it no longer both reaches an "
            "app-wide location and writes; update STORE_MODULES / NOT_STORE_MODULES"
        )
    return errors


def _dialog_helpers(tree: Tree, dialogs: set[str]) -> list[str]:
    """Follow named functions from operations to dialog calls, including import aliases.

    Walk backwards once from dialog users. Keep module identities so unrelated helpers
    with the same name do not taint each other. Dynamic method dispatch is outside G6.
    """
    callers: dict[str, set[str]] = defaultdict(set)
    unsafe: set[str] = set()
    roots: list[tuple[str, int, str]] = []
    for module in tree.modules.values():
        name = "open_garden_planner." + module.rel[:-3].replace("/", ".").removesuffix(".__init__")
        imports = dict(module.imports)
        local = set(module.function_names)
        for site in module.calls:
            caller = f"{name}.{site.function}"
            if site.name in dialogs or site.receiver in dialogs or site.name in EXEC_NAMES:
                unsafe.add(caller)
            if site.receiver is None:
                callee = f"{name}.{site.name}" if site.name in local else imports.get(site.name)
            elif site.receiver in imports:
                callee = f"{imports[site.receiver]}.{site.name}"
            else:
                continue
            if not callee or not callee.startswith("open_garden_planner."):
                continue
            if in_operations(module.rel):
                if not callee.startswith("open_garden_planner.ui.operations."):
                    roots.append((module.rel, site.line, callee))
            else:
                callers[callee].add(caller)
    pending = list(unsafe)
    while pending:
        for parent in callers.get(pending.pop(), ()):
            if parent not in unsafe:
                unsafe.add(parent)
                pending.append(parent)
    return [
        f"{PACKAGE}/{rel}:{line}: G6: {callee} reaches a dialog or event loop. "
        "Fix: ask in the GUI handler and pass the answer as a parameter"
        for rel, line, callee in roots if callee in unsafe
    ]


def _g6(tree: Tree) -> list[str]:
    errors: list[str] = []
    # The package's own dialog classes, found by AST (any depth of subclassing).
    dialogs = set().union(*(tree.subclasses_of(base) for base in DIALOG_BASES)) - set(
        DIALOG_NAMES
    )
    for module in tree.operations():
        where = f"{PACKAGE}/{module.rel}"
        for site in module.calls:
            used = site.name if site.name in dialogs else (
                site.receiver if site.receiver in dialogs else None
            )
            if used is not None:
                errors.append(
                    f"{where}:{site.line}: G6: an operation uses {used}, a dialog class of "
                    "this package. Fix: an operation never opens a window; ask in the GUI "
                    "handler and pass the answer as a parameter"
                )
    for module in tree.operations():
        where = f"{PACKAGE}/{module.rel}"
        for line, name in module.dialog_refs:
            errors.append(
                f"{where}:{line}: G6: an operation references {name}. Fix: an operation never "
                "opens a window; ask in the GUI handler and pass the answer as a parameter"
            )
        for site in module.calls:
            if site.name in EXEC_NAMES or (site.receiver and site.name in {"show", "open", "showModal"}):
                errors.append(
                    f"{where}:{site.line}: G6: an operation calls {site.name}(). Fix: an "
                    "operation never runs a dialog or event loop; do that in the GUI handler"
                )
    errors.extend(_dialog_helpers(tree, dialogs | set(DIALOG_NAMES)))
    return errors


def _anti_vacuity(tree: Tree) -> list[str]:
    errors: list[str] = []
    if not tree.modules:
        return [f"{PACKAGE}: no Python modules found; wrong --root?"]
    missing = [rel for rel in COMMAND_MODULES if rel not in tree.modules]
    if missing:
        errors.append(f"{PACKAGE}: the command modules {missing} are missing; wrong --root?")
    root_module, root_name = COMMAND_ROOT
    if not tree.command_classes():
        errors.append(f"{PACKAGE}/{root_module}: no subclass of {root_name} found")
    return errors


# -------------------------------------------------------------------- baseline


def validate_exemptions(data: Any) -> list[str]:
    if data is None:
        return [f"{EXEMPTIONS}: missing; it must exist (an empty list when nothing is exempt)"]
    if not isinstance(data, list):
        return [f"{EXEMPTIONS}: must be a JSON list of exemption entries"]
    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(data):
        where = f"{EXEMPTIONS}: entry {index}"
        if not isinstance(entry, dict) or set(entry) != {"operation", "category", "reason"}:
            errors.append(f"{where}: needs exactly the keys operation, category, reason")
            continue
        operation, category, reason = entry["operation"], entry["category"], entry["reason"]
        if not (isinstance(operation, str) and operation.strip()):
            errors.append(f"{where}: operation must name an operation")
            continue
        if category not in EXEMPTION_CATEGORIES:
            errors.append(
                f"{where} ({operation}): category {category!r} is not allowed; the only "
                f"categories are {', '.join(EXEMPTION_CATEGORIES)}"
            )
        if not (isinstance(reason, str) and reason.strip()):
            errors.append(f"{where} ({operation}): give the reason in words")
        if operation in seen:
            errors.append(f"{where}: {operation} is exempted twice")
        seen.add(operation)
    return errors


def _validate_baseline(
    data: Any, tree: Tree, *, allow_new_sections: bool = False
) -> tuple[dict[str, dict[str, int]], list[str]]:
    if not isinstance(data, dict):
        return {}, [f"{BASELINE}: must be a JSON object"]
    errors: list[str] = []
    allowed = {"_comment", "schema_version", "live_preview_exceptions", *SECTIONS, G7_SECTION}
    if allow_new_sections and G7_SECTION not in data:
        allowed.add(G7_PREVIOUS)
    for key in sorted(set(data) - allowed):
        errors.append(f"{BASELINE}: unknown key {key!r}")
    if data.get("schema_version") != 1:
        errors.append(f"{BASELINE}: schema_version must be 1")
    commands = tree.command_classes()
    surfaces = {surface.name: surface for surface in SURFACES}
    flat_keys = _flat_write_keys(tree)
    sections: dict[str, dict[str, int]] = {}
    for section in SECTIONS:
        values = data.get(section)
        if section not in data and allow_new_sections:
            # A widened scan under a new section name is bootstrap-allowed: the section
            # is absent from the base (#1176 owner decision, 2026-12-13).
            sections[section] = {}
            continue
        if not isinstance(values, dict):
            errors.append(f"{BASELINE}: {section} must be an object of counts")
            sections[section] = {}
            continue
        clean: dict[str, int] = {}
        for key, value in values.items():
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                errors.append(
                    f"{BASELINE}: {section}.{key} must be a positive whole number "
                    "(a count of zero is removed, not kept)"
                )
                continue
            if not _known_key(section, key, commands, surfaces, tree, flat_keys):
                errors.append(
                    f"{BASELINE}: {section}.{key} names nothing that exists any more; "
                    "lower the baseline with --update-baseline"
                )
                continue
            clean[key] = value
        sections[section] = clean
    return sections, errors


def _flat_write_keys(tree: Tree) -> set[str]:
    """Every flat-write key the current tree produces (#1176 P1-12)."""
    keys: set[str] = set()
    for module in tree.modules.values():
        if module.rel in COMMAND_MODULES:
            continue
        for site in module.flat_writes:
            key = _flat_write_key(site)
            if key is not None:
                keys.add(key)
    return keys


def _known_key(
    section: str, key: str, commands: Mapping[str, object], surfaces: Mapping[str, Surface],
    tree: Tree, flat_keys: set[str] | None = None,
) -> bool:
    if section in ("G2_flat_writes", "G2_in_place_writes"):
        return key in (flat_keys if flat_keys is not None else _flat_write_keys(tree))
    if section == "G1_constructions":
        return key in commands
    if section == "G1_stack_calls":
        return key in (*STACK_METHODS, STACK_HELPER)
    if section == "G3_constructions":
        return key == PROPERTY_COMMAND
    if section in ("G1_operation_sites", "G2_operation_sites"):
        rel, _, rest = key.partition("::")
        function, _, name = rest.partition("::")
        module = tree.modules.get(rel)
        if module is None or not in_operations(rel) or not function or not name:
            return False
        if function == "<module>":
            present = any(not site.function for site in (*module.calls, *module.stores))
        else:
            present = any(
                site.function == function or site.function.startswith(function + ".")
                for site in (*module.calls, *module.stores)
            )
        if not present:
            return False
        if section == "G1_operation_sites":
            return name in commands or name in (*STACK_METHODS, STACK_HELPER)
        owner, _, method = name.partition(".")
        surface = surfaces.get(owner)
        if surface is None:
            return False
        if method.endswith("="):
            fact = _surface_class(tree, surface)
            return fact is not None and method[:-1] in fact.setters
        return method in surface.mutators
    owner, _, name = key.partition(".")
    surface = surfaces.get(owner)
    if surface is None:
        return False
    if name.endswith("="):
        fact = _surface_class(tree, surface)
        return fact is not None and name[:-1] in fact.setters
    return name in surface.mutators


#: How many sites a "count above the baseline" finding lists before "and N more".
SITE_CAP = 10


def _base_sites(root: Path, tree: Tree, live: list[dict[str, Any]]) -> Counts | None:
    """The counts of the base: the head's facts with every file changed since the base
    read back from git. The base is the merge base with ``origin/master`` (else
    ``master``); without shared history (CI's depth-1 checkout of a pull request's merge
    commit beside a depth-1 fetch of the base) it is that branch's own tip, whose tree
    is all ``diff`` and ``show`` need. None when ``root`` is no git checkout (a planted
    copy) or git fails."""
    ref = ""
    for base in ("origin/master", "master"):
        if _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode:
            continue
        merge_base = _git(root, "merge-base", "HEAD", base)
        ref = merge_base.stdout.strip() if merge_base.returncode == 0 else base
        break
    if not ref:
        return None
    changed = _git(root, "diff", "--name-only", ref, "--", PACKAGE)
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", PACKAGE)
    if changed.returncode != 0 or untracked.returncode != 0:
        return None
    modules = dict(tree.modules)
    prefix = PACKAGE + "/"
    for path in {*changed.stdout.split(), *untracked.stdout.split()}:
        if not (path.startswith(prefix) and path.endswith(".py")):
            continue
        rel = path[len(prefix):]
        try:
            text = _at(root, ref, path)
        except RuntimeError:
            return None
        if text is None:
            modules.pop(rel, None)
        else:
            modules[rel] = module_facts(rel, text)
    counts, _errors = _count(Tree(root, modules), live)
    return counts


def _lead_site(sites: list[str], base_sites: list[str] | None) -> str:
    """The site a finding starts with: the first one in a file that has more such sites
    than on the base (where the new site is), else the last one in scan order."""
    if base_sites is not None:
        def file_of(site: str) -> str:
            return site.rsplit(":", 1)[0]

        before = Counter(file_of(site) for site in base_sites)
        now = Counter(file_of(site) for site in sites)
        for site in sites:
            if now[file_of(site)] > before[file_of(site)]:
                return site
    return sites[-1]


def _site_list(sites: list[str]) -> str:
    shown = "".join(f"\n    {site}" for site in sites[:SITE_CAP])
    rest = len(sites) - SITE_CAP
    return shown + (f"\n    ... and {rest} more" if rest > 0 else "")


def _compare(
    counts: Counts,
    baseline: dict[str, dict[str, int]],
    base: Callable[[], Counts | None] = lambda: None,
    *,
    allow_new: bool = False,
    absent_sections: set[str] | None = None,
) -> list[str]:
    """The run's findings against the committed baseline.

    ``allow_new`` is for ``--update-baseline`` only, and only for a section genuinely
    ABSENT from the raw baseline (the bootstrap PR that first adds it; #1176 review
    round 2). A section present but empty is not bootstrapable, and a key that exists
    may still never rise.
    """
    errors: list[str] = []
    base_counts: Counts | None = None
    asked = False
    for section in SECTIONS:
        current = counts.sections[section]
        allowed = baseline.get(section, {})
        for key in sorted(set(current) | set(allowed)):
            now, then = current.get(key, 0), allowed.get(key, 0)
            label = f"{section.split('_')[0]}: {key}"
            if now > then:
                if allow_new and section in (absent_sections or ()):
                    continue  # bootstrap: the widened section is absent from the file
                sites = counts.sites[(section, key)]
                if not asked:
                    base_counts, asked = base(), True
                base_sites = (
                    base_counts.sites.get((section, key), []) if base_counts is not None else None
                )
                errors.append(
                    f"{_lead_site(sites, base_sites)}: {label} "
                    f"{SECTION_TEXT[section].format(n=now)}, baseline {then}. Fix: "
                    f"{SECTION_FIX[section]}; the baseline is never raised. "
                    f"Sites ({len(sites)}):{_site_list(sites)}"
                )
            elif now < then:
                errors.append(
                    f"{BASELINE}: {label} {SECTION_TEXT[section].format(n=now)}, baseline "
                    f"{then}; lower the baseline with --update-baseline"
                )
    return errors


def run(root: Path, *, allow_new: bool = False) -> Report:
    tree = scan(root)
    errors = _anti_vacuity(tree)
    data, problem = _read_json(root, BASELINE)
    if problem:
        errors.append(problem)
    commands = tree.command_classes()
    live, live_errors = _live_preview(
        tree, data.get("live_preview_exceptions") if isinstance(data, dict) else None, commands,
        root,
    )
    errors += live_errors
    counts, count_errors = _count(tree, live)
    errors += count_errors
    errors += _partition(tree)
    errors += _g6(tree)
    exemptions, problem = _read_json(root, EXEMPTIONS)
    errors += [problem] if problem else validate_exemptions(exemptions)
    surface = scan_surface(root)
    if (root / PACKAGE / "agent_api").is_dir() and not surface.tools():
        errors.append(f"{PACKAGE}/agent_api/tools: G4 found no tool; wrong --root?")
    errors += check_g4(surface, exemptions)
    if data is None and not problem:
        errors.append(f"{BASELINE}: missing; create it with --update-baseline")
        # G7's scan findings (malformed declarations, unknown operations) still count.
        errors += check_g7(root, baseline=g7_counts(root))
    elif data is not None:
        baseline, baseline_errors = _validate_baseline(
            data, tree, allow_new_sections=allow_new
        )
        errors += baseline_errors
        absent = set(SECTIONS) - (set(data) if isinstance(data, dict) else set())
        errors += _compare(
            counts, baseline, lambda: _base_sites(root, tree, live), allow_new=allow_new,
            absent_sections=absent,
        )
        g7 = data.get(G7_SECTION) if isinstance(data, dict) else None
        if isinstance(g7, dict):
            errors += check_g7(root, baseline=g7)
        elif allow_new and isinstance(data, dict) and G7_SECTION not in data:
            pass  # a renamed/bootstrapped section is written afresh by --update-baseline
        else:
            errors.append(
                f"{BASELINE}: {G7_SECTION} must be an object of gate G7's counts (#815)"
            )
    operations = sum(1 for _ in tree.operations())
    return Report(errors, counts, len(tree.modules), operations, len(commands))


def check(root: Path) -> list[str]:
    return run(root).errors


def update_baseline(root: Path) -> tuple[list[str], bool]:
    """Lower (or first write) the baseline. Returns (problems, written)."""
    report = run(root, allow_new=True)
    blocking = [
        error for error in report.errors
        if "lower the baseline with --update-baseline" not in error
        and not error.startswith(f"{BASELINE}: missing")
    ]
    if blocking:
        return blocking, False
    path = root / BASELINE
    data, _ = _read_json(root, BASELINE)
    if not isinstance(data, dict):
        data = {"live_preview_exceptions": []}
    out: dict[str, Any] = {
        "_comment": data.get("_comment", BASELINE_COMMENT),
        "schema_version": 1,
        "live_preview_exceptions": data.get("live_preview_exceptions", []),
    }
    for section in SECTIONS:
        out[section] = dict(sorted(report.counts.sections[section].items()))
    current_g7 = g7_counts(root)
    old_g7 = data.get(G7_SECTION)
    if G7_SECTION not in data and isinstance(data.get(G7_PREVIOUS), dict):
        old_g7 = widen_v2(data[G7_PREVIOUS], current_g7)
    # run() above already refused a raised G7 number (its finding is blocking); a file
    # written afresh starts from the current counts.
    g7, refusals = lower_g7(current_g7, old_g7 if isinstance(old_g7, dict) else current_g7)
    if refusals:
        return [f"{BASELINE}: G7 {refusal}" for refusal in refusals], False
    out[G7_SECTION] = g7
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return [], True


# ------------------------------------------------------------ against the base


def _entries(text: str | None, what: str) -> tuple[list[Any], list[str]]:
    if text is None:
        return [], []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [f"{what}: not valid JSON ({exc})"]
    return data, []


def compare_with_base(
    base_exemptions: str | None,
    head_exemptions: str | None,
    base_baseline: str | None,
    head_baseline: str | None,
    labels: list[str],
    base: str,
) -> list[str]:
    """The pull-request rules: new exemptions need the label; numbers never rise.

    ``None`` stands for a file absent on that side. An entry whose text changed is
    a new entry (its old approval does not cover the new category or reason). A
    base without a baseline file has nothing to compare it with: the baseline half
    is skipped here and :func:`bootstrap_notice` says so in the run's output.
    """
    errors: list[str] = []
    labelled = LABEL in labels
    base_list, problems = _entries(base_exemptions, f"{EXEMPTIONS} on {base}")
    head_list, more = _entries(head_exemptions, EXEMPTIONS)
    errors += problems + more
    if isinstance(base_list, list) and isinstance(head_list, list) and not labelled:
        old = {json.dumps(e, sort_keys=True) for e in base_list}
        for entry in head_list:
            if json.dumps(entry, sort_keys=True) not in old:
                name = entry.get("operation") if isinstance(entry, dict) else entry
                errors.append(
                    f"{EXEMPTIONS}: the exemption for {name!r} is new against {base}. Only the "
                    f"owner approves an exemption, by applying the label {LABEL} to the pull "
                    "request; agents never apply it"
                )
    if base_baseline is None:
        return errors
    old_data, problems = _entries(base_baseline, f"{BASELINE} on {base}")
    new_data, more = _entries(head_baseline, BASELINE)
    errors += problems + more
    if not (isinstance(old_data, dict) and isinstance(new_data, dict)):
        return errors
    for section in SECTIONS:
        then = old_data.get(section) or {}
        now = new_data.get(section) or {}
        if not (isinstance(then, dict) and isinstance(now, dict)):
            continue
        for key in sorted(now):
            # A new key of a widened scan (#1176) is allowed while its section is
            # absent from the base (the bootstrap PR). Once it is present, even empty,
            # the shrink-only rule applies: a new key is a new site and stays a raise.
            if key not in then and section not in old_data:
                continue
            before = then.get(key, 0)
            after = now[key]
            if isinstance(after, int) and isinstance(before, int) and after > before:
                errors.append(
                    f"{BASELINE}: {section}.{key} is {after} here and {before} on {base}. A "
                    "baseline number is never raised; build the change inside an operation"
                )
    old_g7, new_g7 = old_data.get(G7_SECTION), new_data.get(G7_SECTION)
    if (G7_SECTION not in old_data and isinstance(old_data.get(G7_PREVIOUS), dict)
            and isinstance(new_g7, dict)):
        old_g7 = widen_v2(old_data[G7_PREVIOUS], new_g7)
    errors += _g7_raised(old_g7, new_g7, base)
    old_live = {
        json.dumps(e, sort_keys=True) for e in old_data.get("live_preview_exceptions") or []
    }
    for entry in new_data.get("live_preview_exceptions") or []:
        if json.dumps(entry, sort_keys=True) not in old_live and not labelled:
            name = entry.get("function") if isinstance(entry, dict) else entry
            errors.append(
                f"{BASELINE}: the live-preview exception for {name!r} is new against {base}. "
                f"Only the owner approves it, by applying the label {LABEL}"
            )
    return errors


def bootstrap_notice(head_baseline: str | None, base: str) -> str:
    """The notice of a pull request whose base has no baseline file yet.

    That pull request establishes the baseline, so its live-preview exceptions are
    not compared with anything (#814 names their categories, so the owner
    pre-authorised them). The notice lists them, so they are seen, and says that
    from the next pull request a new entry needs the label.
    """
    data, _ = _entries(head_baseline, BASELINE)
    entries = data.get("live_preview_exceptions") if isinstance(data, dict) else None
    names = [
        str(entry.get("function")) if isinstance(entry, dict) else str(entry)
        for entry in (entries if isinstance(entries, list) else [])
    ]
    listed = "".join(f"\n  - {name}" for name in names) or " none."
    return (
        f"Bootstrap: {base} has no {BASELINE}; this pull request establishes the baseline. "
        f"It introduces {len(names)} live-preview exception(s):{listed}\n"
        f"The label check on live-preview exceptions ({LABEL}) takes effect from the next "
        "pull request."
    )


def _g7_raised(then: Any, now: Any, base: str) -> list[str]:
    """G7's half of "numbers never rise": a count above the base's, or a key name a
    handler did not test on the base. Nothing to compare when the base has no G7
    section yet (the pull request that introduces it)."""
    if not (isinstance(then, dict) and isinstance(now, dict)):
        return []
    errors: list[str] = []
    for key in sorted(now):
        before, after = then.get(key), now[key]
        if not valid_g7_count(key, after):
            errors.append(f"{BASELINE}: invalid G7 count for {key}")
            continue
        if isinstance(after, list):
            gained = sorted(set(after) - set(before if isinstance(before, list) else ()))
            if gained:
                errors.append(
                    f"{BASELINE}: {G7_SECTION}.{key} lists {', '.join(gained)} here but not on "
                    f"{base}. A baseline number is never raised; declare the entry with "
                    "ui/operations/binding.py"
                )
        elif isinstance(after, int) and after > (before if isinstance(before, int) else 0):
            errors.append(
                f"{BASELINE}: {G7_SECTION}.{key} is {after} here and "
                f"{before if isinstance(before, int) else 0} on {base}. A baseline number is "
                "never raised; declare the entry with ui/operations/binding.py"
            )
    return errors


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git") or "git"
    return subprocess.run(  # fixed argv, no shell
        [git, *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False
    )


def _at(root: Path, ref: str, rel: str) -> str | None:
    if _git(root, "cat-file", "-e", f"{ref}:{rel}").returncode != 0:
        return None
    shown = _git(root, "show", f"{ref}:{rel}")
    if shown.returncode != 0:
        raise RuntimeError(f"git show {ref}:{rel} failed: {shown.stderr.strip()}")
    return shown.stdout



# ------------------------------------------------- scanner allow-lists (#1177 P2 #5)

#: The lists a PR may not grow without the owner's label. The comparison reads the BASE
#: and the HEAD source, never a file in the PR's own baseline: a pull request cannot
#: approve its own entries.
ALLOW_LISTS: tuple[tuple[str, str], ...] = (
    ("src/open_garden_planner/core/app_settings.py", "NOT_A_CHOICE"),
    (f"{PACKAGE}/{GUI_ONLY_MODULE}", GUI_ONLY_NAME),
    ("scripts/agent_parity_sources.py", "NOT_MANAGER_RECEIVERS"),
    ("scripts/agent_parity_sources.py", "FOREIGN_RECEIVERS"),
    ("scripts/agent_parity_sources.py", "NOT_STORE_MODULES"),
    ("scripts/agent_parity_sources.py", "SURFACES"),
    ("scripts/agent_parity_sources.py", "TRANSIENT_ATTR_PREFIXES"),
    ("scripts/agent_parity_sources.py", "COMMAND_LIFECYCLE"),
    ("scripts/agent_parity_gui_sources.py", "GUI_ONLY_BY_DESIGN"),
)


def _literal_names(text: str | None, name: str) -> set[str] | None:
    """The string names in a module-level dict/tuple/set assignment, or ``None``.

    ``SURFACES`` collects every ``Surface(name=..., readers=(...))`` pair, qualified by
    the surface's name (a reader added to another surface is a change even when the word
    already exists elsewhere). Anything the reader cannot enumerate as string literals
    returns ``{"<unparseable>"}``: the growth check fails closed instead of skipping. Two
    assignments to the same name fail closed too: the last one wins at run time.
    """
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None

    def targets(node: ast.AST) -> list[ast.expr] | None:
        if isinstance(node, ast.Assign):
            return node.targets
        if isinstance(node, ast.AnnAssign) and node.value is not None:
            return [node.target]
        return None

    matches = [
        node for node in tree.body
        if (names := targets(node)) is not None
        and any(isinstance(t, ast.Name) and t.id == name for t in names)
    ]
    if not matches:
        return None
    if len(matches) > 1:
        return {"<unparseable>"}
    node = matches[0]
    assert isinstance(node, ast.Assign | ast.AnnAssign)
    value = node.value
    if value is None:
        return {"<unparseable>"}
    if name == "SURFACES":
        if not isinstance(value, ast.Tuple | ast.List):
            return {"<unparseable>"}
        names_: set[str] = set()
        for call in value.elts:
            if not isinstance(call, ast.Call) or call.args:
                return {"<unparseable>"}
            surface: str | None = None
            readers: ast.expr | None = None
            for keyword in call.keywords:
                if keyword.arg is None:
                    return {"<unparseable>"}
                if keyword.arg == "name":
                    if not (
                        isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)
                    ):
                        return {"<unparseable>"}
                    surface = keyword.value.value
                elif keyword.arg == "readers":
                    readers = keyword.value
            if surface is None:
                return {"<unparseable>"}
            if readers is None:
                continue
            if not isinstance(readers, ast.Tuple | ast.List):
                return {"<unparseable>"}
            for element in readers.elts:
                if not (
                    isinstance(element, ast.Constant) and isinstance(element.value, str)
                ):
                    return {"<unparseable>"}
                names_.add(f"{surface}:{element.value}")
        return names_
    if isinstance(value, ast.Dict):
        keys: set[str] = set()
        for key in value.keys:
            if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
                return {"<unparseable>"}
            keys.add(key.value)
        return keys
    if isinstance(value, ast.Tuple | ast.List | ast.Set):
        elements: set[str] = set()
        for element in value.elts:
            if not (
                isinstance(element, ast.Constant) and isinstance(element.value, str)
            ):
                return {"<unparseable>"}
            elements.add(element.value)
        return elements
    return {"<unparseable>"}


def compare_allow_lists(
    base_texts: Mapping[tuple[str, str], str | None],
    head_texts: Mapping[tuple[str, str], str | None],
    *,
    labelled: bool,
) -> list[str]:
    """Refuse growth of a scanner allow-list without the owner's label (#1177 P2 #5).

    Both sides are source text: the base's from ``git show``, the head's from the working
    tree. Nothing in the pull request's own files can approve an addition.
    """
    errors: list[str] = []
    for identity in ALLOW_LISTS:
        where, name = identity
        label = "SURFACES.readers" if name == "SURFACES" else name
        before = _literal_names(base_texts.get(identity), name)
        after = _literal_names(head_texts.get(identity), name)
        if before is None:
            continue  # a new list; reviewed as a new file once, gated after that
        if after is None:
            errors.append(
                f"{where}: {label} is no longer a literal assignment at the head; the "
                "growth check cannot run. Fix: keep it a literal dict/tuple/set of names"
            )
            continue
        added = sorted(after - before)
        if not added or labelled:
            continue
        for entry_name in added:
            errors.append(
                f"{where}: {label} gains {entry_name!r} against the base. Growth of a "
                f"scanner allow-list needs the owner's {LABEL} label; agents never apply it"
            )
    return errors


def _compare_parameters(
    root: Path, ref: str, table: str | None, *, labelled: bool,
) -> list[str]:
    """Keep the scope of GUI-only names and fixed optional arguments from growing."""
    names = _literal_names(table, GUI_ONLY_NAME)
    if names is None:
        return []  # pre-G4 base
    files = _git(root, "ls-tree", "-r", "--name-only", ref, "--",
                 f"{PACKAGE}/{OPERATIONS_DIR}", f"{PACKAGE}/{TOOLS_DIR}")
    if files.returncode:
        raise RuntimeError(f"Cannot list G4 sources on {ref}: {files.stderr.strip()}")
    sources: dict[str, str] = {}
    for path in files.stdout.splitlines():
        if not path.endswith(".py") or path.endswith("/__init__.py"):
            continue
        shown = _git(root, "show", f"{ref}:{path}")
        if shown.returncode:
            raise RuntimeError(f"Cannot read {path} on {ref}: {shown.stderr.strip()}")
        sources[path.removeprefix(PACKAGE + "/")] = shown.stdout
    before = surface_from_sources(sources, frozenset(names), True, [])
    after = scan_surface(root)
    errors = list(before.errors)
    if not labelled:
        for operation, spec in sorted(after.operations.items()):
            old = before.operations.get(operation)
            known = {p.name for p in old.params} if old else set()
            for param in spec.params:
                # The table comparison already catches newly added bare names.
                if param.name in names & after.gui_only and param.name not in known:
                    errors.append(
                        f"{PACKAGE}/{spec.rel}:{spec.line}: G4: {GUI_ONLY_NAME} now covers "
                        f"{operation}.{param.name} against {ref}. A new GUI-only parameter "
                        f"needs the owner's {LABEL} label; agents never apply it"
                    )
    for operation, name in sorted(fixed_arguments(after) - fixed_arguments(before)):
        spec = after.operations.get(operation)
        if spec and any(p.name == name and p.has_default for p in spec.params):
            errors.append(
                f"{PACKAGE}/{spec.rel}:{spec.line}: G4: {operation}.{name} now receives only "
                f"one fixed literal against {ref}. Fix: expose the choice to the agent"
            )
    return errors


def against_base(root: Path, environ: Mapping[str, str]) -> tuple[list[str], str]:
    """Read the pull request's context from the environment and compare.

    ``OGP_PR_EVENT`` (``github.event_name``), ``OGP_PR_BASE_REF``
    (``github.base_ref``) and ``OGP_PR_LABELS`` (``toJSON`` of the label names)
    come from the CI step. Fails closed: a pull request without a readable base
    or label list is an error, never a pass.
    """
    event = environ.get("OGP_PR_EVENT", "")
    if event not in ("pull_request", "pull_request_target"):
        return [], f"Base comparison: event {event or '(none)'} is not a pull request; nothing to compare."
    base = environ.get("OGP_PR_BASE_REF", "").strip()
    if not base:
        return ["OGP_PR_BASE_REF is empty on a pull request event; pass github.base_ref"], ""
    try:
        labels = json.loads(environ.get("OGP_PR_LABELS", ""))
    except json.JSONDecodeError:
        labels = None
    if not (isinstance(labels, list) and all(isinstance(label, str) for label in labels)):
        return [
            "OGP_PR_LABELS must be the JSON list of the pull request's label names "
            "(toJSON(github.event.pull_request.labels.*.name))"
        ], ""
    ref = f"origin/{base}"
    if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        return [f"{ref} is not available; the CI step must fetch the base branch first"], ""
    try:
        base_exemptions = _at(root, ref, EXEMPTIONS)
        base_baseline = _at(root, ref, BASELINE)
    except RuntimeError as exc:
        return [str(exc)], ""
    head_exemptions = _text(root / EXEMPTIONS)
    head_baseline = _text(root / BASELINE)
    errors = compare_with_base(
        base_exemptions, head_exemptions, base_baseline, head_baseline, labels, ref
    )
    base_texts: dict[tuple[str, str], str | None] = {}
    head_texts: dict[tuple[str, str], str | None] = {}
    try:
        for identity in ALLOW_LISTS:
            where, _name = identity
            base_texts[identity] = _at(root, ref, where)
            head_texts[identity] = _text(root / where)
        errors += _compare_parameters(
            root, ref, base_texts[(f"{PACKAGE}/{GUI_ONLY_MODULE}", GUI_ONLY_NAME)],
            labelled=LABEL in labels,
        )
    except RuntimeError as exc:
        return [str(exc)], ""
    errors += compare_allow_lists(base_texts, head_texts, labelled=LABEL in labels)
    note = f"Base comparison against {ref}: labels {labels}."
    if base_baseline is None:
        note += "\n" + bootstrap_notice(head_baseline, ref)
    return errors, note


def _text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.exists() else None


def main(argv: list[str] | None = None) -> int:
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--update-baseline", action="store_true",
        help="lower the baseline numbers to the current counts (never raises one)",
    )
    group.add_argument(
        "--exemptions-vs-base", action="store_true",
        help="also compare the exemptions and the baseline with the pull request's base",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.update_baseline:
        problems, written = update_baseline(root)
        for problem in problems:
            print(problem)
        if not written:
            print(f"Baseline NOT written: {len(problems)} problem(s) first (no number is raised).")
            return 1
        print(f"Wrote {BASELINE}.")
        return 0
    report = run(root)
    errors = list(report.errors)
    note = ""
    if args.exemptions_vs_base:
        more, note = against_base(root, os.environ)
        errors += more
    print(
        f"Agent parity: scanned {report.modules} modules under {PACKAGE}/ "
        f"({report.operations_modules} under {OPERATIONS_DIR}/), "
        f"{report.command_classes} command classes."
    )
    if note:
        print(note)
    if errors:
        for error in errors:
            print(error)
        print(
            f"Agent parity gate failed: {len(errors)} problem(s). Every user action is an "
            f"operation in {PACKAGE}/{OPERATIONS_DIR}/ that the GUI and its MCP tool both call "
            "(ADR-084)."
        )
        return 1
    print("Agent parity gate passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
