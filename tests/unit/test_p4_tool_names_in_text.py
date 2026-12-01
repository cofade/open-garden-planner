"""Every tool a P4 refusal or description names exists (#824, #835 dogfood).

``set_3d_analysis(sweep_day=true)`` without a location told the agent to call
``set_plan_location``, a tool that does not exist (it is ``set_garden_location``). An agent
follows such a sentence literally, so a wrong name is a dead end. This scans the text an
agent reads from the new P4 tools - the operations' refusal sentences, the tools'
descriptions and the result models' field descriptions - for names shaped like a tool
(a known verb, an underscore, more words) and requires each to be a registered tool.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from open_garden_planner.agent_api.server import build_server
from tests.unit.test_agent_api_auth import _stub_providers

SRC = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner"
#: The modules of the P4 tools (#824, #835): what an agent reads from them.
MODULES = (
    "ui/operations/view3d.py",
    "ui/operations/view_state.py",
    "ui/operations/sun_clock.py",
    "ui/operations/settings.py",
    "core/app_settings.py",
    "core/agent/schema_view3d.py",
    "core/agent/app_state_schema.py",
    "agent_api/tools/view3d.py",
    "agent_api/tools/view_state.py",
    "agent_api/tools/sun_clock.py",
    "agent_api/tools/settings.py",
)
#: A tool-shaped name: one of the verbs tools start with, then words joined by "_".
_VERBS = ("get", "set", "list", "create", "delete", "record", "cancel", "save", "reset",
          "render", "fillet", "chamfer", "move", "rotate", "resize", "add", "remove",
          "export", "import", "open", "update", "apply", "insert", "find", "load")
TOOL_SHAPED = re.compile(rf"\b(?:{'|'.join(_VERBS)})_[a-z0-9]+(?:_[a-z0-9]+)*\b")
#: Names of that shape the text uses that are not tools: Python and Qt names a docstring of
#: an operation mentions for the code's reader (never in a refusal or a tool description).
NOT_TOOLS: frozenset[str] = frozenset()


def _registered() -> set[str]:
    server = build_server(_stub_providers(), writes_enabled=True, write_token="tok")
    return {x.name for x in server.registrations if x.kind == "tool"}


def _agent_text(path: Path) -> list[tuple[int, str]]:
    """The strings an agent reads: in ``ui/operations`` and ``core``, the arguments of
    ``OperationRefused`` / ``_refuse`` calls and ``Field(description=...)``; in the tool
    modules, every tool function's docstring."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[int, str]] = []

    def strings(node: ast.AST) -> str:
        return " ".join(n.value for n in ast.walk(node)
                        if isinstance(n, ast.Constant) and isinstance(n.value, str))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            if name in ("OperationRefused", "_refuse"):
                found.append((node.lineno, " ".join(strings(a) for a in node.args[1:])))
            elif name == "Field":
                for keyword in node.keywords:
                    if keyword.arg == "description":
                        found.append((node.lineno, strings(keyword.value)))
        elif (isinstance(node, ast.AsyncFunctionDef) and "agent_api/tools" in path.as_posix()):
            found.append((node.lineno, ast.get_docstring(node) or ""))
        elif isinstance(node, ast.Assign) and isinstance(node.value, (ast.Constant, ast.JoinedStr,
                                                                       ast.BinOp, ast.Tuple)):
            # module constants holding a sentence (TOUR_CLOCK_SENTENCE, _NOT_OPEN_HINT, ...)
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any(t.isupper() or t.lstrip("_").isupper() for t in targets):
                found.append((node.lineno, strings(node.value)))
    return found


def test_the_scan_reads_the_sentences_it_is_meant_to() -> None:
    texts = [text for module in MODULES for _line, text in _agent_text(SRC / module)]
    assert any("cancel_3d_recording" in text for text in texts)
    assert any("set_garden_location" in text for text in texts)
    assert len(texts) > 100


def test_every_tool_named_in_a_p4_refusal_or_description_exists() -> None:
    tools = _registered()
    unknown: list[str] = []
    for module in MODULES:
        for line, text in _agent_text(SRC / module):
            for name in TOOL_SHAPED.findall(text):
                if name not in tools and name not in NOT_TOOLS:
                    unknown.append(f"{module}:{line}: {name}")
    assert unknown == []
