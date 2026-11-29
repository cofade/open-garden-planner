"""Golden snapshot of the Agent API's agent-facing surface (#811, ADR-084).

The snapshot is ``tests/data/agent_api_surface.json``. It lists, for each server
configuration an agent can meet (writes off; writes on with a token; writes
switched on but no token):

* every tool from ``list_tools()``, every resource from ``list_resources()`` and
  ``list_resource_templates()``, and every prompt from ``list_prompts()``, each
  whole as it goes on the wire (name, title, description, schemas, annotations,
  MIME type, arguments, icons, meta: every field the SDK sends);
* the server's name, ``instructions`` text, website URL and icons.

Not covered, deliberately: behaviour (what a tool does when called) and the text
a prompt renders from live plan data; tests of the tools themselves own those.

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

# The configurations an agent can meet. Write tools exist only when writes are
# enabled AND a token is set (ADR-036), so "writes on" needs both; the third entry
# pins that a switched-on toggle without a token still registers no write tool.
CONFIGURATIONS: dict[str, dict[str, Any]] = {
    "writes_off": {"writes_enabled": False},
    "writes_on": {"writes_enabled": True, "write_token": "tok"},
    "writes_on_without_token": {"writes_enabled": True, "write_token": None},
}


def _inert_providers() -> AgentProviders:
    """Every provider field set to a callable that refuses to run.

    Listing the surface must never touch plan data; a provider that runs here is a
    bug in this script or in ``build_server``.
    """

    def _refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a provider ran while the Agent API surface was listed")

    return AgentProviders(**{f.name: _refuse for f in dataclasses.fields(AgentProviders)})


def _dump(model: Any) -> dict[str, Any]:
    """A listed MCP entry, whole, as the JSON an agent receives.

    Every field the SDK puts on the wire is kept (by its wire alias, e.g.
    ``inputSchema``, ``_meta``), not a hand-picked subset: a mutation run on #811
    showed that a picked subset silently missed tool ``meta`` and ``icons``,
    resource and prompt ``title``. A field that is unset (``None``) is left out.
    """
    data: dict[str, Any] = model.model_dump(mode="json", by_alias=True, exclude_none=True)
    return data


def _by(key: str, entries: list[Any]) -> list[dict[str, Any]]:
    return sorted((_dump(e) for e in entries), key=lambda e: (e["name"], str(e.get(key, ""))))


async def _surface(**kwargs: Any) -> dict[str, Any]:
    mcp = build_server(_inert_providers(), **kwargs)
    return {
        "server": {
            "name": mcp.name,
            "instructions": mcp.instructions,
            "website_url": mcp.website_url,
            "icons": [_dump(i) for i in (mcp.icons or [])],
        },
        "tools": _by("name", await mcp.list_tools()),
        "resources": _by("uri", await mcp.list_resources()),
        "resource_templates": _by("uriTemplate", await mcp.list_resource_templates()),
        "prompts": _by("name", await mcp.list_prompts()),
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
