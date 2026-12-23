"""Gate G4: every operation has a tool, and every tool has an operation (#814, ADR-084).

Standard library only, like the other parity gates: an ``ast`` walk over
``agent_api/tools/`` (the handlers) and ``ui/operations/`` (the operations); no
module of the app is imported. ``tests/unit/test_agent_parity_tools.py`` pins that
this static map equals the live registrar and ``core.operations.OPERATIONS``, so the
scan cannot go blind without a test noticing.

What the gate checks:

- every registered **tool** names at least one operation, through
  ``providers.call("<operation>", ...)`` with a literal name, and every name it
  passes is a registered operation;
- every **operation** is reached by at least one tool, resource or prompt (the
  whole agent-facing surface: the plant lists are read through the resource
  ``garden://plant-lists``), or it is listed in ``quality/agent-parity-exemptions.json``;
  a resource or prompt may reach only a READ operation (``effect="read"``): one that
  reaches a write fails, and does not count as reaching it;
- every **exemption** names an operation that exists and that no handler reaches
  (a dead exemption fails);
- no call passes a GUI-only keyword (``core/operations.py``'s ``GUI_ONLY_KWARGS``, the
  one list; #826 group B): an operation keeps the GUI's reach with it, and an agent
  must never get that reach. A call that spreads ``*args`` or ``**kwargs`` fails too,
  because what it passes cannot be read;
- every call binds its arguments the way ``OperationSpec.bind`` does: by name only
  (a positional argument fails), every name it passes is a parameter of the
  operation (a misspelt or unknown name fails), and every REQUIRED parameter (one
  without a default) is passed;
- every parameter of every non-exempt ``@operation`` is either passed by at least one
  registered tool or listed in ``GUI_ONLY_KWARGS`` with its reason (#1176 P1-10, owner
  decision 2026-12-13). An exempted operation (no tool may reach it) is skipped. The
  GUI-only list and its operation/parameter pairs are label-gated against the base.

G4 refuses a required parameter supplied only as one fixed literal. PR mode also
prevents new fixed optional parameters while preserving the existing API defaults.
This is a syntax check. The scenarios and review cover indirect values.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PACKAGE = "src/open_garden_planner"
TOOLS_DIR = "agent_api/tools"
OPERATIONS_DIR = "ui/operations"
#: The registrar decorators (``r.tool(...)``, ``r.resource(...)``, ``r.prompt(...)``).
HANDLER_KINDS = ("tool", "resource", "prompt")
#: The one way a handler reaches an operation: ``providers.call("<name>", ...)``.
DISPATCH_RECEIVER = "providers"
DISPATCH_METHOD = "call"
#: The decorator that registers an operation (``core/operations.py``).
OPERATION_DECORATOR = "operation"
#: Where the GUI-only keyword table lives, and its name (read with ``ast``).
GUI_ONLY_MODULE = "core/operations.py"
GUI_ONLY_NAME = "GUI_ONLY_KWARGS"


@dataclass(frozen=True)
class Param:
    name: str
    has_default: bool


@dataclass(frozen=True)
class OpDecl:
    name: str
    rel: str
    line: int
    params: tuple[Param, ...]
    #: The decorator's ``effect=`` literal; None when it is not a literal.
    effect: str | None = None


@dataclass(frozen=True)
class Call:
    """One ``providers.call(...)`` site. ``operation`` is None when the name is not
    a string literal; ``star`` when the call spreads ``*args`` or ``**kwargs``."""

    operation: str | None
    line: int
    positional: int
    keywords: tuple[str, ...]
    star: bool
    literals: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Handler:
    kind: str
    name: str
    rel: str
    line: int
    calls: tuple[Call, ...]


@dataclass(frozen=True)
class Surface:
    operations: dict[str, OpDecl]
    handlers: tuple[Handler, ...]
    errors: tuple[str, ...]
    tool_modules: int
    operation_modules: int
    #: ``GUI_ONLY_KWARGS``' names, read from the source.
    gui_only: frozenset[str] = frozenset()
    #: False when the table could not be read (the scan error already says why); the
    #: parameter completeness check is skipped then so one defect is reported once.
    gui_only_found: bool = True

    def tools(self) -> list[Handler]:
        return [h for h in self.handlers if h.kind == "tool"]


def _files(base: Path) -> Iterable[Path]:
    if not base.is_dir():
        return []
    return sorted(
        p for p in base.rglob("*.py") if "__pycache__" not in p.parts and p.name != "__init__.py"
    )


def _decorator(node: ast.expr) -> tuple[str, ast.Call] | None:
    """``("tool", call)`` for ``@r.tool(...)``; ``("operation", call)`` for ``@operation(...)``."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in HANDLER_KINDS:
        return func.attr, node
    if isinstance(func, ast.Name) and func.id == OPERATION_DECORATOR:
        return OPERATION_DECORATOR, node
    return None


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _literal(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef, skip_first: bool) -> tuple[Param, ...]:
    args = fn.args
    positional = [*args.posonlyargs, *args.args]
    defaults = [False] * (len(positional) - len(args.defaults)) + [True] * len(args.defaults)
    out = [Param(a.arg, d) for a, d in zip(positional, defaults, strict=True)]
    if skip_first:
        out = out[1:]
    out += [
        Param(a.arg, d is not None) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
    ]
    return tuple(out)


def _literal_arguments(node: ast.Call) -> Iterable[tuple[str, str]]:
    for keyword in node.keywords:
        if keyword.arg is not None:
            try:
                value = ast.literal_eval(keyword.value)
            except ValueError:
                continue  # computed or passed in
            yield keyword.arg, repr(value)


def _calls(fn: ast.AST) -> tuple[Call, ...]:
    found: list[Call] = []
    for node in ast.walk(fn):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == DISPATCH_METHOD
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == DISPATCH_RECEIVER
        ):
            continue
        args = node.args
        name = _literal(args[0]) if args else None
        star = any(isinstance(a, ast.Starred) for a in args) or any(
            k.arg is None for k in node.keywords
        )
        found.append(
            Call(
                operation=name,
                line=node.lineno,
                positional=max(len(args) - 1, 0),
                keywords=tuple(k.arg for k in node.keywords if k.arg is not None),
                star=star,
                literals=tuple(_literal_arguments(node)),
            )
        )
    return tuple(found)


def _gui_only(base: Path, errors: list[str]) -> tuple[frozenset[str], bool]:
    """The keys of ``GUI_ONLY_KWARGS``, a dict literal in ``core/operations.py``, and
    whether the table was read at all."""
    path = base / GUI_ONLY_MODULE
    where = f"{PACKAGE}/{GUI_ONLY_MODULE}"
    if path.is_file():
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.AnnAssign):
                target, value = node.target, node.value
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            else:
                continue
            if not (isinstance(target, ast.Name) and target.id == GUI_ONLY_NAME):
                continue
            keys = (
                [_literal(k) if k is not None else None for k in value.keys]
                if isinstance(value, ast.Dict) else []
            )
            if keys and all(isinstance(k, str) for k in keys):
                for key, reason in zip(keys, value.values, strict=True):
                    if not (
                        isinstance(reason, ast.Constant)
                        and isinstance(reason.value, str)
                        and reason.value.strip()
                    ):
                        errors.append(
                            f"{where}: G4: {GUI_ONLY_NAME} entry {key!r} needs a non-empty "
                            "reason string"
                        )
                return frozenset(k for k in keys if k), True
            errors.append(f"{where}: G4: {GUI_ONLY_NAME} is not a dict literal of names")
            return frozenset(), False
    errors.append(f"{where}: G4: {GUI_ONLY_NAME} not found; the GUI-only rule cannot run")
    return frozenset(), False


def scan_surface(root: Path) -> Surface:
    """The operations and the handlers, read from the source under ``root``."""
    base = root / PACKAGE
    errors: list[str] = []
    gui_only, gui_only_found = _gui_only(base, errors)
    sources = {
        p.relative_to(base).as_posix(): p.read_text(encoding="utf-8")
        for directory in (OPERATIONS_DIR, TOOLS_DIR)
        for p in _files(base / directory)
    }
    return surface_from_sources(sources, gui_only, gui_only_found, errors)


def surface_from_sources(
    sources: Mapping[str, str], gui_only: frozenset[str], gui_only_found: bool, errors: list[str]
) -> Surface:
    """Apply the same parser to the working tree and the PR base, without imports."""
    operations: dict[str, OpDecl] = {}
    op_files = [rel for rel in sources if rel.startswith(OPERATIONS_DIR + "/")]
    for rel in op_files:
        tree = ast.parse(sources[rel])
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for dec in node.decorator_list:
                found = _decorator(dec)
                if found is None or found[0] != OPERATION_DECORATOR:
                    continue
                named = _keyword(found[1], "name")
                name = node.name if named is None else _literal(named)
                if name is None:
                    errors.append(
                        f"{PACKAGE}/{rel}:{node.lineno}: G4: the operation's name= is not a "
                        "string literal. Fix: write the name as a literal so the gate can read it"
                    )
                    continue
                if name in operations:
                    errors.append(
                        f"{PACKAGE}/{rel}:{node.lineno}: G4: the operation {name} is declared "
                        f"twice (also {PACKAGE}/{operations[name].rel}:{operations[name].line})"
                    )
                    continue
                operations[name] = OpDecl(
                    name, rel, node.lineno, _params(node, skip_first=True),
                    _literal(_keyword(found[1], "effect")),
                )
    handlers: list[Handler] = []
    tool_files = [rel for rel in sources if rel.startswith(TOOLS_DIR + "/")]
    for rel in tool_files:
        tree = ast.parse(sources[rel])
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for dec in node.decorator_list:
                found = _decorator(dec)
                if found is None or found[0] == OPERATION_DECORATOR:
                    continue
                kind, call = found
                if kind == "tool":
                    name = node.name
                elif kind == "prompt":
                    name = _literal(_keyword(call, "name")) or node.name
                else:
                    name = _literal(call.args[0]) if call.args else None
                    name = name or node.name
                handlers.append(Handler(kind, name, rel, node.lineno, _calls(node)))
    return Surface(
        operations, tuple(handlers), tuple(errors), len(tool_files), len(op_files), gui_only,
        gui_only_found,
    )


# ----------------------------------------------------------------------- gate


def fixed_arguments(surface: Surface) -> set[tuple[str, str]]:
    """Parameters for which every explicit tool argument is the same literal."""
    values: dict[tuple[str, str], set[str | None]] = {}
    for handler in surface.tools():
        for call in handler.calls:
            if call.operation is None:
                continue
            literals = dict(call.literals)
            for name in call.keywords:
                values.setdefault((call.operation, name), set()).add(literals.get(name))
    return {pair for pair, choices in values.items() if None not in choices and len(choices) == 1}


def check_g4(surface: Surface, exemptions: Any) -> list[str]:
    """G4's findings. ``exemptions`` is the parsed exemptions list (already
    shape-checked by ``validate_exemptions``)."""
    errors = list(surface.errors)
    ops = surface.operations
    fixed = fixed_arguments(surface)
    reached: dict[str, list[Handler]] = {}
    for handler in surface.handlers:
        at = f"{PACKAGE}/{handler.rel}:{handler.line}"
        if handler.kind == "tool" and not handler.calls:
            errors.append(
                f"{at}: G4: the tool {handler.name} reaches no operation. Fix: put the logic "
                f"in an operation in {PACKAGE}/{OPERATIONS_DIR}/ and call it with "
                f'{DISPATCH_RECEIVER}.{DISPATCH_METHOD}("<operation>", ...) (ADR-084)'
            )
        for call in handler.calls:
            site = f"{PACKAGE}/{handler.rel}:{call.line}"
            if call.operation is None:
                errors.append(
                    f"{site}: G4: {handler.name} calls {DISPATCH_RECEIVER}.{DISPATCH_METHOD} "
                    "without a literal operation name. Fix: name the operation as a string "
                    "literal, the first argument"
                )
                continue
            spec = ops.get(call.operation)
            if spec is None:
                errors.append(
                    f"{site}: G4: {handler.kind} {handler.name} names the operation "
                    f"{call.operation!r}, which is not registered. Fix: declare it with "
                    f"@operation in {PACKAGE}/{OPERATIONS_DIR}/, or call an existing one"
                )
                continue
            if handler.kind != "tool" and spec.effect != "read":
                errors.append(
                    f"{site}: G4: the {handler.kind} {handler.name} reaches the operation "
                    f"{call.operation}, whose effect is {spec.effect!r}. Fix: only a tool may "
                    "reach an operation that changes something; a resource or prompt may "
                    "only read"
                )
                continue
            reached.setdefault(call.operation, []).append(handler)
            errors += _gui_only_keywords(handler, call, spec, site, surface.gui_only)
            errors += _bind(handler, call, spec, site)
    exempt: dict[str, Any] = {}
    if isinstance(exemptions, list):
        exempt = {
            e["operation"]: e for e in exemptions if isinstance(e, dict) and "operation" in e
        }
    for name, spec in sorted(ops.items()):
        if name not in reached and name not in exempt:
            errors.append(
                f"{PACKAGE}/{spec.rel}:{spec.line}: G4: the operation {name} has no tool. Fix: "
                "add the MCP tool that calls it in the same pull request (ogp-agent-parity "
                "skill); only the owner may exempt it, in quality/agent-parity-exemptions.json"
            )
        if name not in exempt and surface.gui_only_found:
            for param in spec.params:
                if not param.has_default and (name, param.name) in fixed:
                    errors.append(
                        f"{PACKAGE}/{spec.rel}:{spec.line}: G4: required parameter "
                        f"{name}.{param.name} receives only one fixed literal. "
                        "Fix: expose the choice to the agent"
                    )
            passed = {
                keyword
                for handler in surface.tools()
                for call in handler.calls
                if call.operation == name
                for keyword in call.keywords
            }
            unlisted = sorted(
                param.name for param in spec.params
                if param.name not in passed and param.name not in surface.gui_only
            )
            if unlisted:
                errors.append(
                    f"{PACKAGE}/{spec.rel}:{spec.line}: G4: the operation {name} has "
                    f"parameter(s) {', '.join(unlisted)} that no tool passes and "
                    f"{GUI_ONLY_NAME} does not list. Fix: pass each one from its MCP tool "
                    "if an agent may set it, or list it in "
                    f"{PACKAGE}/{GUI_ONLY_MODULE} {GUI_ONLY_NAME} with its reason (the "
                    "list is label-gated)"
                )
    for name in sorted(exempt):
        if name not in ops:
            errors.append(
                f"quality/agent-parity-exemptions.json: {name} is exempted but is not an "
                "operation; drop the entry"
            )
        elif name in reached:
            users = ", ".join(sorted({h.name for h in reached[name]}))
            errors.append(
                f"quality/agent-parity-exemptions.json: {name} is exempted but {users} "
                "reaches it; drop the dead exemption"
            )
    return errors


def _gui_only_keywords(
    handler: Handler, call: Call, spec: OpDecl, site: str, gui_only: frozenset[str]
) -> list[str]:
    """A tool never passes a GUI-only keyword (``GUI_ONLY_KWARGS``, #826 group B)."""
    errors = [
        f"{site}: G4: {handler.name} passes the GUI-only {keyword}= to {spec.name}. Fix: "
        f"drop it; the GUI keeps that reach, an agent never gets it ({PACKAGE}/"
        f"{GUI_ONLY_MODULE} {GUI_ONLY_NAME})"
        for keyword in call.keywords if keyword in gui_only
    ]
    taken = sorted(p.name for p in spec.params if p.name in gui_only)
    if call.star:
        detail = f", which takes the GUI-only {', '.join(taken)}" if taken else ""
        errors.append(
            f"{site}: G4: {handler.name} spreads arguments into {spec.name}{detail}; "
            "the gate cannot read what it passes. Fix: pass "
            "each argument by name"
        )
    return errors


def _bind(handler: Handler, call: Call, spec: OpDecl, site: str) -> list[str]:
    """Bind the call's arguments the way ``OperationSpec.bind`` does: by name only.

    A spread call already failed the keyword check."""
    names = [p.name for p in spec.params]
    if call.star:
        return []
    errors: list[str] = []
    if call.positional:
        errors.append(
            f"{site}: G4: {handler.name} passes {call.positional} positional argument(s) to "
            f"{spec.name}; OperationSpec.bind takes arguments by name only "
            f"({', '.join(names)}). Fix: pass each one as name=value"
        )
    given: set[str] = set()
    for keyword in call.keywords:
        if keyword not in names:
            errors.append(
                f"{site}: G4: {handler.name} passes {keyword}= to {spec.name}, which has no "
                "such parameter"
            )
        elif keyword in given:
            errors.append(f"{site}: G4: {handler.name} gives {spec.name}'s {keyword} twice")
        given.add(keyword)
    for param in spec.params:
        if param.name not in given and not param.has_default:
            errors.append(
                f"{site}: G4: {handler.name} does not pass {spec.name}'s required parameter "
                f"{param.name}"
            )
    return errors


def tool_operation_map(surface: Surface) -> Mapping[str, tuple[str, ...]]:
    """Tool name -> the operations it names (sorted), for the runtime cross-check."""
    return {
        h.name: tuple(sorted({c.operation for c in h.calls if c.operation}))
        for h in surface.tools()
    }
