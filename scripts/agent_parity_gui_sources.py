"""Gate G7: a GUI entry point declares the operation it triggers (#815, ADR-084).

A menu entry, a button, a widget connection, a key test or an event override that
changes data reaches the data through an operation, and gates G1 to G6 see that write. A
GUI entry that changes only the view has no such chokepoint, so G7 forces a
*declaration* instead: new code builds its entry through ``ui/operations/binding.py``
(``bind_action``, ``bind_signal``, ``declare_key``, ``declare_event``) and names the
operation (``op=``) or says why it is view-only (``view_only=``). G7 makes forgetting
impossible; it cannot prove a declaration true.

Old sites that do not go through the helper are counted per name across the whole
source tree (never per file or per line: a per-site key would collide on lambdas and
shift with every edit). The counts live in the ``g7_v3`` section of
``quality/agent-parity-baseline.json``, beside gates G1-G3, and may only go down:

* a count above its baseline fails (a new undeclared site);
* a count below its baseline fails until the baseline is lowered with
  ``python scripts/check_agent_parity.py --update-baseline``, so the file always
  states the truth;
* that command refuses to raise any number (:func:`lower_g7` is its G7 half).

``scripts/check_agent_parity.py`` runs this gate with the others; running this
script alone checks G7 only and lists sites (``--sites <key>``).

What is counted (``src/open_garden_planner`` only, the helper module excluded):

``qaction``
    ``QAction(`` constructions.
``qshortcut``
    ``QShortcut(`` constructions (a shortcut with its slot passed in the constructor
    makes no ``.connect(`` call to count).
``set_shortcut``
    Direct ``.setShortcut(...)`` and ``.setShortcuts(...)`` calls. Use the shortcut
    argument of ``bind_action``.
``raw_key``
    A ``nativeVirtualKey()`` call or a key event's ``text()`` in a key handler.
    Compare to a declared ``Qt.Key`` instead.
``add_action_text``
    ``addAction(`` calls given a text: a string, a translated string, or a local name
    assigned one in the same function (``addAction(icon, text)`` too). The form that
    adds an existing ``QAction`` object is not counted.
``connect:<signal>``
    ``<something>.<signal>.connect(`` for each name in :data:`INPUT_SIGNALS`, and a
    constructor keyword of that name (``QPushButton(text, clicked=slot)``). Decided
    by the name alone: a ``valueChanged`` of an animation is an accepted over-count.
``key:<Class.function>``
    per function, the set of ``Qt.Key`` names it refers to (``event.key() ==
    Qt.Key.Key_X``, a ``QKeySequence(Qt.Key.Key_X)``); a key table outside a function
    counts under its variable's name. A key declared with ``declare_key(handler,
    key, ...)`` is not counted for that handler.
``event:<Class.method>``
    one entry per override of :data:`EVENT_METHODS` (``mousePressEvent``,
    ``mouseReleaseEvent``, ``mouseDoubleClickEvent``, ``dropEvent``, ``wheelEvent``,
    ``contextMenuEvent``),
    unless ``declare_event("Class.method", ...)`` declares it (#1176 P1-11).
``qml_input``
    input handlers in ``.qml`` files (``MouseArea``, ``TapHandler``, ``Keys.on...``,
    ``onClicked:`` and similar), by text search with comments stripped.

The remaining holes are documented in section 8.38: a signal passed through a helper,
a custom signal that re-emits a click, a raw key read in an unrelated
helper, and a write through a computed attribute name.

Standard library only: the scanner runs in CI's stdlib-only "Agent context parity"
job as well as in the "Test" job.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

#: Newly visible signals in the #826 scan. Used for the v2 to v3 transition only.
V3_SIGNALS = (
    "accepted", "buttonClicked", "buttonPressed", "buttonReleased", "buttonToggled",
    "idPressed", "idReleased", "idToggled", "sliderPressed", "sliderMoved",
    "cellActivated", "cellChanged", "cellClicked", "cellDoubleClicked", "cellPressed",
    "currentCellChanged", "itemPressed", "itemSelectionChanged", "currentChanged",
    "dateTimeChanged", "textActivated", "customContextMenuRequested",
    "sectionClicked", "sectionDoubleClicked", "sectionPressed",
    "tabBarClicked", "tabBarDoubleClicked", "tabCloseRequested", "tabMoved",
)

#: The user-input signals G7 counts connections of (#815). ``timeout``,
#: ``finished`` and ``changed`` are left out on purpose: non-input objects share them.
INPUT_SIGNALS: tuple[str, ...] = (
    "clicked",
    "triggered",
    "toggled",
    "activated",
    "currentIndexChanged",
    "valueChanged",
    "editingFinished",
    "stateChanged",
    "textEdited",
    "currentTextChanged",
    "dateChanged",
    "timeChanged",
    "sliderReleased",
    # #1176 P1-11: the common Qt 6 input signals the first list missed. A button wired
    # with ``pressed`` was invisible to G7, and Qt 6.7 renamed ``stateChanged`` to
    # ``checkStateChanged`` on check boxes.
    "pressed",
    "released",
    "returnPressed",
    "textChanged",
    "itemClicked",
    "itemDoubleClicked",
    "itemChanged",
    "itemActivated",
    "idClicked",
    "checkStateChanged",
    "currentRowChanged",
    "currentItemChanged",
    "selectionChanged",
    "doubleClicked",
    *V3_SIGNALS,
)

#: Widget event overrides that are a user input path: they can change plan data without a
#: signal, so G7 counts one entry per method unless it is declared with
#: ``declare_event("Class.method", ...)`` (#1176 P1-11).
EVENT_METHODS: tuple[str, ...] = (
    "mousePressEvent",
    "mouseReleaseEvent",
    "mouseDoubleClickEvent",
    "dropEvent",
    "wheelEvent",
    "contextMenuEvent",
)

#: The package G7 scans, relative to the repository root.
PACKAGE = Path("src/open_garden_planner")
#: The helper module, relative to :data:`PACKAGE`; its own ``QAction(`` and
#: ``.connect(`` are the declared path, so they are not counted.
HELPER_MODULE = "ui/operations/binding.py"
#: The committed baseline shared with gates G1-G3, relative to the repository root;
#: G7's counts are its ``g7_v3`` section (the widened scan of #826).
BASELINE = Path("quality/agent-parity-baseline.json")
#: The section of :data:`BASELINE` that holds G7's counts.
SECTION = "g7_v3"
PREVIOUS_SECTION = "g7_v2"
#: The operation registry and the bodies' package (#813), relative to the root.
REGISTRY_MODULE = PACKAGE / "core/operations.py"
OPERATIONS_PACKAGE = PACKAGE / "ui/operations"

#: The declaring helpers and the keyword each one needs.
HELPERS: frozenset[str] = frozenset(
    {"bind_action", "bind_signal", "declare_key", "declare_event"}
)

#: Calls that build a ``QAction``; a local bound to one is an action object.
ACTION_FACTORIES: frozenset[str] = frozenset({"QAction", "bind_action", "addAction"})

#: Input elements and handler properties in QML. Comments are stripped first.
QML_INPUT = re.compile(
    r"\b(?:MouseArea|TapHandler|DragHandler|WheelHandler|PinchHandler|PointHandler"
    r"|HoverHandler|Shortcut)\s*\{"
    r"|\bKeys\s*\.\s*on[A-Z]\w*"
    r"|\bon(?:Clicked|DoubleClicked|Pressed|Released|PressAndHold|Tapped|DoubleTapped"
    r"|Wheel|PositionChanged|Activated|Toggled|Moved)\s*:"
)
QML_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)

#: The hint every finding ends with.
HOW_TO_FIX = (
    "How to fix: build the entry through ui/operations/binding.py (bind_action, "
    "bind_signal, declare_key, declare_event) with op=<operation name> or "
    "view_only=<reason>; never raise the baseline "
    "(docs/08-crosscutting-concepts/README.md section 8.9.23)."
)
#: The same words gates G1-G3 use, which ``check_agent_parity.update_baseline`` reads
#: as "a lowering, not a blocking finding".
LOWER = (
    "lower the baseline with --update-baseline "
    "(python scripts/check_agent_parity.py --update-baseline)"
)


#: Actions that are GUI-only **by design** (#1177 P2 #1, owner decision 2026-12-02): they
#: change no plan data and have no tool on purpose. A test checks that none is a
#: registered operation, none overlaps ``core.app_settings.NOT_A_CHOICE`` (a different
#: category: stored state that is not a choice), and every name is stated in section 8.38.
GUI_ONLY_BY_DESIGN: dict[str, str] = {
    "exit": "closing the app is the user's own process action",
    "about": "shows the About box; reads only",
    "keyboard shortcuts": "opens the shortcut reference; reads only",
    "connect ai assistant": "hands the user their own client configuration; no plan data",
    "update bar's download & install": "downloads and starts the installer, outside the plan",
    "autosave recovery": "a start-up question about a file, before any plan is open",
    "preferences \"test\" buttons": "the Preferences Test buttons spend the user's own quota; no plan data",
    "print page setup": "a printer configuration dialog; no plan data",
    "3d software/hardware flag": "a renderer choice stored in settings, not in the plan",
    "split divider": "a window layout control; no plan data",
    "before/after wipe line": "moves the wipe line over a picture; view only",
}


@dataclass(frozen=True)
class Site:
    """One undeclared GUI entry point: the baseline key it counts towards, and where."""

    key: str
    file: str
    line: int
    detail: str = ""


@dataclass(frozen=True)
class Declaration:
    """One ``bind_action`` / ``bind_signal`` / ``declare_key`` call, read statically."""

    helper: str
    file: str
    line: int
    op: str | None
    view_only: str | None
    handler: str | None = None
    key: str | None = None


@dataclass
class Scan:
    """Everything G7 reads from one source tree."""

    sites: list[Site] = field(default_factory=list)
    declarations: list[Declaration] = field(default_factory=list)
    #: ``file:line: message`` for a malformed declaration.
    problems: list[str] = field(default_factory=list)
    #: Every name a ``key:`` count can be kept under (``Class.function``, or a key
    #: table's variable outside a function), for ``declare_key``'s handler.
    handlers: set[str] = field(default_factory=set)
    python_files: int = 0
    qml_files: int = 0


# --- the Python scan -------------------------------------------------------------


def _last_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_key_reference(node: ast.AST) -> str | None:
    """``Key_X`` for ``Qt.Key.Key_X``, ``Qt.Key_X`` or ``Key.Key_X``; else ``None``."""
    if not isinstance(node, ast.Attribute) or not node.attr.startswith("Key_"):
        return None
    if _last_name(node.value) in {"Key", "Qt"}:
        return node.attr
    return None


class _FunctionScope:
    """The local names a function binds to an action object, for ``addAction(name)``.

    Read on first use: most functions never call ``addAction``.
    """

    def __init__(self, node: ast.AST) -> None:
        self.node = node
        self._action_names: set[str] | None = None

    @property
    def action_names(self) -> set[str]:
        if self._action_names is None:
            names: set[str] = set()
            for child in ast.walk(self.node):
                if isinstance(child, ast.Assign):
                    targets = child.targets
                elif isinstance(child, ast.AnnAssign):
                    targets = [child.target]
                else:
                    continue
                value = child.value
                if isinstance(value, ast.Call) and _last_name(value.func) in ACTION_FACTORIES:
                    names.update(t.id for t in targets if isinstance(t, ast.Name))
            self._action_names = names
        return self._action_names


def _is_action_object(node: ast.AST, action_names: set[str]) -> bool:
    """Whether ``node`` is an existing ``QAction`` (the form ``addAction`` does not count).

    Decided by the name, because types are not resolved: a local bound to ``QAction(...)``
    or ``bind_action(...)``, or a name that says it is one (``..._action``, ``act_...``,
    ``..._shortcut``, ``self._actions[...]``). Anything else is taken for display text, an
    accepted over-count in the safe direction.
    """
    if isinstance(node, ast.Subscript):
        return _is_action_object(node.value, action_names)
    if isinstance(node, ast.Call):
        return _last_name(node.func) in ACTION_FACTORIES | {"menuAction"}
    name = _last_name(node)
    if name is None:
        return False
    if isinstance(node, ast.Name) and name in action_names:
        return True
    lowered = name.lower()
    return (
        "action" in lowered or lowered.lstrip("_").startswith("act_") or lowered.endswith("shortcut")
    )


class _Visitor(ast.NodeVisitor):
    def __init__(self, file: str, scan: Scan, *, helper_module: bool) -> None:
        self.file = file
        self.scan = scan
        self.helper_module = helper_module
        self.names: list[str] = []
        self.scopes: list[_FunctionScope] = []
        self.aliases: list[dict[str, str]] = [{}]
        #: Key nodes inside a ``declare_key(...)`` call: declared, not counted.
        self.declared_keys: set[int] = set()

    # scope bookkeeping
    def _qualname(self) -> str:
        return ".".join(self.names) if self.names else "<module>"

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.names.append(node.name)
        self.generic_visit(node)
        self.names.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.names.append(node.name)
        self.scan.handlers.add(self._qualname())
        if node.name in EVENT_METHODS and self.names[:-1]:
            # #1176 P1-11: an event override is a user input path even without a signal.
            self._site(f"event:{self._qualname()}", node, node.name)
        self.scopes.append(_FunctionScope(node))
        self.aliases.append({})
        self.generic_visit(node)
        self.aliases.pop()
        self.scopes.pop()
        self.names.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.asname:
                self.aliases[-1][alias.asname] = alias.name

    @staticmethod
    def _alias_key(node: ast.expr) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "self"):
            return f"self.{node.attr}"
        return None

    def _resolve(self, node: ast.expr) -> str | None:
        """Resolve local aliases of an input signal, binding helper or action."""
        if isinstance(node, ast.Subscript):  # button.clicked[bool]
            node = node.value
        key = self._alias_key(node)
        if key is not None:
            for scope in reversed(self.aliases):
                if key in scope:
                    return scope[key]
        if isinstance(node, ast.Attribute) and node.attr == "connect":
            signal = self._resolve(node.value)
            if signal in INPUT_SIGNALS:
                return f"connect:{signal}"
        return _last_name(node)

    def _visit_assignment(self, node: ast.Assign | ast.AnnAssign) -> None:
        """A key table outside a function counts under its own name (``_AHEAD``)."""
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        named = [t.id for t in targets if isinstance(t, ast.Name)]
        if node.value is not None:
            source = self._resolve(node.value)
            for target in targets:
                name = self._alias_key(target)
                if name is None:
                    continue
                if source is not None:
                    self.aliases[-1][name] = source
                else:
                    self.aliases[-1].pop(name, None)
        if self.scopes or len(named) != 1:
            self.generic_visit(node)
            return
        self.names.append(named[0])
        self.scan.handlers.add(self._qualname())
        self.generic_visit(node)
        self.names.pop()

    visit_Assign = _visit_assignment
    visit_AnnAssign = _visit_assignment

    def _site(self, key: str, node: ast.AST, detail: str = "") -> None:
        if not self.helper_module:
            self.scan.sites.append(Site(key, self.file, getattr(node, "lineno", 0), detail))

    def _action_names(self) -> set[str]:
        return self.scopes[-1].action_names if self.scopes else set()

    # what is counted
    def visit_Call(self, node: ast.Call) -> None:
        name = self._resolve(node.func)
        if name in HELPERS and not self.helper_module:
            self._declaration(name, node)
        elif name in {"QAction", "QShortcut"}:
            self._site(name.lower(), node)
        elif name in {"setShortcut", "setShortcuts"} and isinstance(node.func, ast.Attribute):
            self._site("set_shortcut", node)
        elif isinstance(node.func, ast.Attribute) and (
            name == "nativeVirtualKey"
            or (name == "text" and self._key_event_argument(node.func.value))
        ):
            self._site("raw_key", node)
        elif name == "addAction" and isinstance(node.func, ast.Attribute):
            if node.args and not _is_action_object(node.args[0], self._action_names()):
                self._site("add_action_text", node)
        elif name and name.startswith("connect:"):
            self._site(name, node)
        if name not in HELPERS:
            # ``QPushButton(text, clicked=slot)`` connects without a ``.connect(``.
            for keyword in node.keywords:
                if keyword.arg in INPUT_SIGNALS:
                    self._site(f"connect:{keyword.arg}", keyword.value)
        self.generic_visit(node)

    def _key_event_argument(self, receiver: ast.expr) -> bool:
        if not self.scopes or not isinstance(receiver, ast.Name):
            return False
        fn = self.scopes[-1].node
        return (
            isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
            and fn.name in {"keyPressEvent", "keyReleaseEvent", "eventFilter", "event"}
            and bool(fn.args.args) and receiver.id == fn.args.args[-1].arg
        )

    def visit_Attribute(self, node: ast.Attribute) -> None:
        key = _is_key_reference(node)
        if key is not None and id(node) not in self.declared_keys:
            self._site(f"key:{self._qualname()}", node, key)
        self.generic_visit(node)

    # what is declared
    def _declaration(self, helper: str, node: ast.Call) -> None:
        where = f"{self.file}:{node.lineno}"
        keywords = {k.arg: k.value for k in node.keywords}
        if None in keywords or any(isinstance(a, ast.Starred) for a in node.args):
            self.scan.problems.append(
                f"{where}: {helper}(...) unpacks its arguments; write op= or view_only= "
                "out so the declaration can be read without running it"
            )
            return
        values: dict[str, str | None] = {}
        for word in ("op", "view_only"):
            value = keywords.get(word)
            if value is None or (isinstance(value, ast.Constant) and value.value is None):
                values[word] = None
            elif isinstance(value, ast.Constant) and isinstance(value.value, str):
                values[word] = value.value
            else:
                self.scan.problems.append(
                    f"{where}: {helper}(..., {word}=...) must be a string literal, "
                    f"not {ast.unparse(value)}; the gate reads it without running the code"
                )
                return
        op, view_only = values["op"], values["view_only"]
        if (op is None) == (view_only is None):
            both = "both" if op is not None else "neither"
            self.scan.problems.append(
                f"{where}: {helper}(...) declares {both} of op= and view_only=; "
                "declare exactly one: the operation it triggers, or why it is view-only"
            )
            return
        if op is not None and not op.isidentifier():
            self.scan.problems.append(f"{where}: {helper}(op={op!r}) is not an operation name")
            return
        if view_only is not None and not view_only.strip():
            self.scan.problems.append(
                f"{where}: {helper}(view_only=...) has an empty reason; say why the entry "
                "changes no data"
            )
            return
        handler = key = None
        if helper in {"declare_key", "declare_event"}:
            handler_node = node.args[0] if node.args else keywords.get("handler_name")
            if not (
                isinstance(handler_node, ast.Constant)
                and isinstance(handler_node.value, str)
                and handler_node.value
            ):
                self.scan.problems.append(
                    f"{where}: {helper} needs a literal handler name ('Class.method')"
                )
                return
            handler = handler_node.value
            if helper == "declare_key":
                key_node = node.args[1] if len(node.args) > 1 else keywords.get("key")
                key = _is_key_reference(key_node) if key_node is not None else None
                if key is None:
                    self.scan.problems.append(
                        f"{where}: declare_key needs a literal handler name ('Class.method') "
                        "and a Qt.Key.Key_* key"
                    )
                    return
                assert key_node is not None
                self.declared_keys.add(id(key_node))
        self.scan.declarations.append(
            Declaration(helper, self.file, node.lineno, op, view_only, handler, key)
        )


def _python_files(root: Path) -> Iterator[Path]:
    yield from sorted((root / PACKAGE).rglob("*.py"))


_FILE_SCANS: dict[tuple[str, str], Scan] = {}


def _file_scan(file: str, text: str, filename: str) -> Scan:
    """One file's facts, keyed by its path and the hash of its text (like
    ``agent_parity_sources.module_facts``): an edit is always seen, and an unchanged
    file in a second tree (the planted-violation tests' copy) is not parsed again."""
    key = (file, hashlib.sha256(text.encode("utf-8")).hexdigest())
    cached = _FILE_SCANS.get(key)
    if cached is None:
        cached = Scan()
        tree = ast.parse(text, filename=filename)
        _Visitor(file, cached, helper_module=file == HELPER_MODULE).visit(tree)
        _FILE_SCANS[key] = cached
    return cached


def scan(root: Path) -> Scan:
    """Read every Python and QML source file under ``src/open_garden_planner``."""
    result = Scan()
    base = root / PACKAGE
    for path in _python_files(root):
        file = path.relative_to(base).as_posix()
        one = _file_scan(file, path.read_text(encoding="utf-8"), str(path))
        result.sites += one.sites
        result.declarations += one.declarations
        result.problems += one.problems
        result.handlers |= one.handlers
        result.python_files += 1
    for path in sorted(base.rglob("*.qml")):
        file = path.relative_to(base).as_posix()
        text = path.read_text(encoding="utf-8")
        stripped = QML_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        for match in QML_INPUT.finditer(stripped):
            line = stripped.count("\n", 0, match.start()) + 1
            result.sites.append(Site("qml_input", file, line, match.group(0)))
        result.qml_files += 1
    for declaration in result.declarations:
        if declaration.handler is not None and declaration.handler not in result.handlers:
            result.problems.append(
                f"{declaration.file}:{declaration.line}: {declaration.helper} names the handler "
                f"{declaration.handler!r}, which is no function (or key table) in the source "
                "tree; write it as 'Class.method'"
            )
    return result


# --- counts and the baseline -------------------------------------------------------

#: The plain-count keys a baseline always states, even at zero.
COUNT_KEYS: tuple[str, ...] = (
    "qaction",
    "qshortcut",
    "set_shortcut",
    "raw_key",
    "add_action_text",
    *(f"connect:{signal}" for signal in INPUT_SIGNALS),
    "qml_input",
)


def widen_v2(previous: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """Bootstrap only the newly scanned #826 routes. All v2 counts remain binding."""
    added = {"set_shortcut", "raw_key", *(f"connect:{signal}" for signal in V3_SIGNALS)}
    return {
        **previous,
        **{
            key: value for key, value in current.items()
            if key not in previous and (
                key in added or (key.startswith("event:") and key.endswith(".contextMenuEvent"))
            )
        },
    }


def counts(result: Scan) -> dict[str, Any]:
    """The baseline section for ``result``: a number per count key, a sorted key list per
    ``key:<handler>``."""
    numbers: dict[str, Any] = dict.fromkeys(COUNT_KEYS, 0)
    handlers: dict[str, set[str]] = {}
    declared = {(f"key:{d.handler}", d.key) for d in result.declarations if d.key}
    declared_events = {
        f"event:{d.handler}"
        for d in result.declarations
        if d.handler and d.key is None and d.helper == "declare_event"
    }
    for site in result.sites:
        if site.key.startswith("key:"):
            if (site.key, site.detail) not in declared:
                handlers.setdefault(site.key, set()).add(site.detail)
        elif site.key in declared_events:
            continue
        else:
            numbers[site.key] = numbers.get(site.key, 0) + 1
    for key in sorted(handlers):
        numbers[key] = sorted(handlers[key])
    return numbers


def g7_counts(root: Path) -> dict[str, Any]:
    """The current G7 counts of the tree at ``root``."""
    return counts(scan(root))


def load_baseline(root: Path) -> dict[str, Any]:
    """The ``g7_v3`` section of the committed baseline."""
    path = root / BASELINE
    data = json.loads(path.read_text(encoding="utf-8"))
    section = data.get(SECTION) if isinstance(data, dict) else None
    if not isinstance(section, dict):
        raise ValueError(f"{BASELINE.as_posix()}: expected a {SECTION!r} mapping of counts")
    return section


def valid_count(key: str, value: Any) -> bool:
    """Keep local and PR comparisons on the same JSON types. Never coerce "2" to 2."""
    if key.startswith("key:"):
        return isinstance(value, list) and all(isinstance(name, str) for name in value)
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def compare(current: Mapping[str, Any], baseline: Mapping[str, Any], result: Scan) -> list[str]:
    """Every difference between ``current`` and ``baseline``, as findings."""
    errors: list[str] = []
    sites_by_key: dict[str, list[Site]] = {}
    for site in result.sites:
        sites_by_key.setdefault(site.key, []).append(site)
    for key in sorted(set(current) | set(baseline)):
        now = current.get(key)
        then = baseline.get(key)
        if key in baseline and not valid_count(key, then):
            errors.append(f"{BASELINE.as_posix()}: invalid G7 count for {key}")
            continue
        if key.startswith("key:"):
            now_set, then_set = set(now or ()), set(then or ())
            for name in sorted(now_set - then_set):
                site = next(
                    s for s in sites_by_key.get(key, []) if s.detail == name
                )
                errors.append(
                    f"{site.file}:{site.line}: G7 {key} tests Qt.Key.{name}, which is not in "
                    f"{BASELINE.as_posix()}; declare it with declare_key("
                    f"'{key[4:]}', Qt.Key.{name}, op=... or view_only=...). {HOW_TO_FIX}"
                )
            for name in sorted(then_set - now_set):
                errors.append(
                    f"{BASELINE.as_posix()}: G7 {key} no longer tests Qt.Key.{name}; {LOWER}"
                )
            continue
        now_n, then_n = int(now or 0), int(then or 0)
        if now_n > then_n:
            errors.append(
                f"{BASELINE.as_posix()}: G7 {key}: {now_n} undeclared site(s), baseline "
                f"{then_n}; a new one was added (list every site with: python "
                f"scripts/agent_parity_gui_sources.py --sites {key}). {HOW_TO_FIX}"
            )
        elif now_n < then_n:
            errors.append(
                f"{BASELINE.as_posix()}: G7 {key}: {now_n} undeclared site(s), baseline "
                f"{then_n}; {LOWER}"
            )
    return errors


def declared_operations(root: Path) -> set[str] | None:
    """The operation names registered in the tree, read from the source (#813).

    A name comes from each ``@operation(...)`` decorator under ``ui/operations/``: its
    ``name=`` keyword, or the decorated function's name. ``None`` when the tree has no
    operation registry (``core/operations.py``) at all.
    """
    if not (root / REGISTRY_MODULE).exists():
        return None
    names: set[str] = set()
    for path in sorted((root / OPERATIONS_PACKAGE).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and _last_name(decorator.func) == "operation":
                    explicit = {k.arg: k.value for k in decorator.keywords}.get("name")
                    if isinstance(explicit, ast.Constant) and isinstance(explicit.value, str):
                        names.add(explicit.value)
                    else:
                        names.add(node.name)
    return names


def unknown_operations(result: Scan, known: set[str]) -> list[str]:
    """A finding per declaration whose ``op=`` names no operation in ``known``."""
    return [
        f"{d.file}:{d.line}: {d.helper}(op={d.op!r}) names no registered operation; "
        "name an operation from core/operations.py's OPERATIONS, or add the operation first"
        for d in result.declarations
        if d.op is not None and d.op not in known
    ]


def check_g7(root: Path, baseline: Mapping[str, Any] | None = None) -> list[str]:
    """Every G7 finding for the tree at ``root``; empty when the gate passes.

    ``baseline`` is the counts section; by default it is the ``g7_v3`` section of
    ``quality/agent-parity-baseline.json``.
    """
    result = scan(root)
    errors = list(result.problems)
    if result.python_files == 0:
        errors.append(f"{PACKAGE.as_posix()}: G7 scanned no Python file; the gate is blind")
    known = declared_operations(root)
    if known is not None:
        errors.extend(unknown_operations(result, known))
    if baseline is None:
        baseline = load_baseline(root)
    errors.extend(compare(counts(result), baseline, result))
    return errors


def lower_g7(
    current: Mapping[str, Any], baseline: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """The G7 section lowered to ``current``, or the refusals when a number would rise.

    Returns ``(section, refusals)``; ``section`` is empty whenever ``refusals`` is not.
    Writes nothing: ``check_agent_parity.update_baseline`` is the one writer of the
    shared file.
    """
    refusals: list[str] = []
    for key in sorted(set(current) | set(baseline)):
        now, then = current.get(key), baseline.get(key)
        if key.startswith("key:"):
            raised = sorted(set(now or ()) - set(then or ()))
            if raised:
                refusals.append(f"{key}: would add {', '.join(raised)}")
        elif int(now or 0) > int(then or 0):
            refusals.append(f"{key}: would raise {then or 0} to {now}")
    if refusals:
        return {}, refusals
    return {k: v for k, v in current.items() if v or k in COUNT_KEYS}, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate G7 (#815): GUI entry points declare. Lower the baseline with "
        "python scripts/check_agent_parity.py --update-baseline."
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--sites", metavar="KEY", help="list every undeclared site of KEY")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.sites:
        for site in scan(root).sites:
            if site.key == args.sites:
                print(f"{site.file}:{site.line}: {site.key} {site.detail}".rstrip())
        return 0
    errors = check_g7(root)
    for error in errors:
        print(error)
    if errors:
        print(f"Agent parity gate G7 failed: {len(errors)} finding(s).")
        return 1
    print("Agent parity gate G7 passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
