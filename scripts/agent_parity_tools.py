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
- every **exemption** names an operation that exists and that no handler reaches
  (a dead exemption fails);
- every **parameter** of an operation is named by each call that reaches it
  (``OperationSpec.bind`` refuses a positional argument, so G4 does too), unless it has a default
  and is listed in the baseline file's ``gui_only_parameters`` table with a
  reason and the issue that will expose it. That table may only shrink: an entry
  whose parameter is now bound by every call is dead and fails, and
  ``--exemptions-vs-base`` refuses an added entry whatever the labels.

The limit, stated plainly: G4 proves that a call NAMES each parameter, not that the
agent controls its value. ``add_manual_task`` passes ``task_id=None``, a constant,
and passes the check. The scenarios and review cover the rest.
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
GUI_ONLY_KEYS = {"operation", "parameter", "reason", "issue"}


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


@dataclass(frozen=True)
class Call:
    """One ``providers.call(...)`` site. ``operation`` is None when the name is not
    a string literal; ``star`` when the call spreads ``*args`` or ``**kwargs``."""

    operation: str | None
    line: int
    positional: int
    keywords: tuple[str, ...]
    star: bool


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
            )
        )
    return tuple(found)


def scan_surface(root: Path) -> Surface:
    """The operations and the handlers, read from the source under ``root``."""
    base = root / PACKAGE
    errors: list[str] = []
    operations: dict[str, OpDecl] = {}
    op_files = list(_files(base / OPERATIONS_DIR))
    for path in op_files:
        rel = path.relative_to(base).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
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
                operations[name] = OpDecl(name, rel, node.lineno, _params(node, skip_first=True))
    handlers: list[Handler] = []
    tool_files = list(_files(base / TOOLS_DIR))
    for path in tool_files:
        rel = path.relative_to(base).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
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
    return Surface(operations, tuple(handlers), tuple(errors), len(tool_files), len(op_files))


# ----------------------------------------------------------------------- gate


def validate_gui_only(entries: Any, where: str) -> tuple[list[dict[str, str]], list[str]]:
    if entries is None:
        return [], []
    if not isinstance(entries, list):
        return [], [f"{where}: gui_only_parameters must be a list"]
    valid: list[dict[str, str]] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(entries):
        at = f"{where}: gui_only_parameters[{index}]"
        if not isinstance(entry, dict) or set(entry) != GUI_ONLY_KEYS:
            errors.append(f"{at}: needs exactly the keys {sorted(GUI_ONLY_KEYS)}")
            continue
        if not all(isinstance(entry[k], str) and entry[k].strip() for k in GUI_ONLY_KEYS):
            errors.append(f"{at}: every value must be non-empty text")
            continue
        if not entry["issue"].startswith("#") or not entry["issue"][1:].isdigit():
            errors.append(f"{at}: issue must name the issue that exposes it, like #817")
            continue
        key = (entry["operation"], entry["parameter"])
        if key in seen:
            errors.append(f"{at}: {key[0]}.{key[1]} is listed twice")
            continue
        seen.add(key)
        valid.append(entry)
    return valid, errors


def check_g4(
    surface: Surface,
    exemptions: Any,
    gui_only: list[dict[str, str]] | None,
    where: str,
) -> list[str]:
    """G4's findings. ``exemptions`` is the parsed exemptions list (already
    shape-checked by ``validate_exemptions``); ``where`` names the baseline file.
    ``gui_only`` is None when the baseline file is missing: the parameter check then
    waits for it."""
    errors = list(surface.errors)
    ops = surface.operations
    reached: dict[str, list[Handler]] = {}
    bound: dict[tuple[str, str], list[bool]] = {}
    gui_listed = {(e["operation"], e["parameter"]): e for e in gui_only or []}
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
            reached.setdefault(call.operation, []).append(handler)
            errors += _bind(handler, call, spec, site, bound)
    for name, spec in sorted(ops.items()) if gui_only is not None else ():
        for param in spec.params:
            key = (name, param.name)
            results = bound.get(key)
            if results is None or all(results):
                continue
            if key in gui_listed:
                continue
            if not param.has_default:
                continue  # _bind already reported it as an error at the call
            errors.append(
                f"{PACKAGE}/{spec.rel}:{spec.line}: G4: the parameter {param.name} of the "
                f"operation {name} reaches no tool (a call leaves it at its default). Fix: "
                "add it to the tool and pass it on, so the agent can give the answer the GUI "
                "gives; the gui_only_parameters table in the baseline file is shrink-only"
            )
    for key in sorted(gui_listed):
        spec = ops.get(key[0])
        if spec is None or key[1] not in {p.name for p in spec.params}:
            errors.append(
                f"{where}: gui_only_parameters names {key[0]}.{key[1]}, which does not exist; "
                "drop the entry"
            )
            continue
        results = bound.get(key)
        if results is None:
            errors.append(
                f"{where}: gui_only_parameters names {key[0]}.{key[1]}, but no tool calls "
                f"{key[0]}; drop the entry"
            )
        elif all(results):
            errors.append(
                f"{where}: gui_only_parameters names {key[0]}.{key[1]}, which every tool now "
                "passes; drop the dead entry"
            )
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


def _bind(
    handler: Handler,
    call: Call,
    spec: OpDecl,
    site: str,
    bound: dict[tuple[str, str], list[bool]],
) -> list[str]:
    """Bind the call's arguments the way ``OperationSpec.bind`` does: by name only."""
    names = [p.name for p in spec.params]
    if call.star:
        for name in names:
            bound.setdefault((spec.name, name), []).append(True)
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
        hit = param.name in given
        bound.setdefault((spec.name, param.name), []).append(hit)
        if not hit and not param.has_default:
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
