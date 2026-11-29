"""Golden snapshot of the Agent API's agent-facing surface (#811, ADR-084).

The snapshot is ``tests/data/agent_api_surface.json``. It lists, for both server
configurations an agent can meet (writes off; writes on with a token):

* every tool from ``list_tools()``: name, title, description, input schema,
  output schema and annotations;
* every resource from ``list_resources()`` and ``list_resource_templates()``:
  URI (or URI template), name, description and MIME type;
* every prompt from ``list_prompts()``: name, description and arguments;
* the server's ``instructions`` text.

Any change to that surface, intended or not, therefore shows up as a diff of the
committed file in the pull request. Epic #810 restructures the whole Agent API;
this file is what proves each refactoring step left the surface alone.

Run from the repository root::

    venv/Scripts/python.exe scripts/snapshot_agent_surface.py --check   # exit 1 on drift
    venv/Scripts/python.exe scripts/snapshot_agent_surface.py --update  # rewrite the file

``--check`` is also run by ``tests/unit/test_agent_api_surface.py``.

The surface is read only through the public MCP listing calls of a server built
in-process by ``build_server``; no network server is started and no provider is
ever called (every provider raises). The file is JSON with sorted keys, two-space
indent, ``\\n`` line endings and a final newline, so it is byte-identical on
Windows and Linux; ``--check`` compares parsed content, so a CRLF checkout of an
unchanged file still passes.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import difflib
import json
import sys
from pathlib import Path
from typing import Any

import script_isolation  # scripts/ is on sys.path when a script runs

if __name__ == "__main__":  # run as a script: before the app is imported
    script_isolation.isolate_profile()

from open_garden_planner.agent_api.providers import AgentProviders
from open_garden_planner.agent_api.server import build_server

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = ROOT / "tests" / "data" / "agent_api_surface.json"

# The two configurations an agent can meet. Write tools exist only when writes are
# enabled AND a token is set (ADR-036), so "writes on" needs both.
CONFIGURATIONS: dict[str, dict[str, Any]] = {
    "writes_off": {"writes_enabled": False},
    "writes_on": {"writes_enabled": True, "write_token": "tok"},
}


def _inert_providers() -> AgentProviders:
    """Every provider field set to a callable that refuses to run.

    Listing the surface must never touch plan data; a provider that runs here is a
    bug in this script or in ``build_server``.
    """

    def _refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a provider ran while the Agent API surface was listed")

    return AgentProviders(**{f.name: _refuse for f in dataclasses.fields(AgentProviders)})


def _dump(model: Any) -> Any:
    """A pydantic model (or None) as plain JSON data."""
    if model is None:
        return None
    return model.model_dump(mode="json", exclude_none=True)


async def _surface(**kwargs: Any) -> dict[str, Any]:
    mcp = build_server(_inert_providers(), **kwargs)
    tools = await mcp.list_tools()
    resources = await mcp.list_resources()
    templates = await mcp.list_resource_templates()
    prompts = await mcp.list_prompts()
    return {
        "tools": sorted(
            (
                {
                    "name": t.name,
                    "title": t.title,
                    "description": t.description,
                    "input_schema": t.inputSchema,
                    "output_schema": t.outputSchema,
                    "annotations": _dump(t.annotations),
                }
                for t in tools
            ),
            key=lambda t: t["name"],
        ),
        "resources": sorted(
            (
                {
                    "uri": str(r.uri),
                    "name": r.name,
                    "description": r.description,
                    "mime_type": r.mimeType,
                }
                for r in resources
            ),
            key=lambda r: (r["name"], r["uri"]),
        ),
        "resource_templates": sorted(
            (
                {
                    "uri_template": r.uriTemplate,
                    "name": r.name,
                    "description": r.description,
                    "mime_type": r.mimeType,
                }
                for r in templates
            ),
            key=lambda r: (r["name"], r["uri_template"]),
        ),
        "prompts": sorted(
            (
                {
                    "name": p.name,
                    "description": p.description,
                    "arguments": [_dump(a) for a in (p.arguments or [])],
                }
                for p in prompts
            ),
            key=lambda p: p["name"],
        ),
        "instructions": mcp.instructions,
    }


def build_surface() -> dict[str, Any]:
    """The live surface for every configuration, as plain JSON data."""
    return {name: asyncio.run(_surface(**kwargs)) for name, kwargs in CONFIGURATIONS.items()}


def render(surface: dict[str, Any]) -> str:
    """The canonical text of a surface: sorted keys, two-space indent, final newline."""
    return json.dumps(surface, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def check(path: Path = SNAPSHOT_PATH) -> tuple[bool, str]:
    """Compare the live surface with the committed file.

    Returns ``(ok, message)``. On drift the message is a unified diff of the
    canonical text, committed file first.
    """
    live = render(build_surface())
    if not path.is_file():
        return False, f"{path} does not exist; run with --update to create it."
    committed = path.read_text(encoding="utf-8")
    if json.loads(committed) == json.loads(live):
        return True, "Agent API surface matches the snapshot."
    # Re-render the committed data so the diff shows content, not formatting.
    diff = difflib.unified_diff(
        render(json.loads(committed)).splitlines(keepends=True),
        live.splitlines(keepends=True),
        fromfile=f"{path.name} (committed)",
        tofile="live surface",
    )
    return False, (
        "The Agent API surface differs from the committed snapshot.\n"
        "If the change is intended, run "
        "`venv/Scripts/python.exe scripts/snapshot_agent_surface.py --update` "
        "and commit the file.\n\n" + "".join(diff)
    )


def update(path: Path = SNAPSHOT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(build_surface()))


def main(argv: list[str] | None = None) -> int:
    script_isolation.isolate()  # the first line: no user store is touched
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="exit 1 if the surface drifted")
    mode.add_argument("--update", action="store_true", help="rewrite the snapshot file")
    args = parser.parse_args(argv)
    if args.update:
        update()
        print(f"Wrote {SNAPSHOT_PATH.relative_to(ROOT)}")
        return 0
    ok, message = check()
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
