"""Measure the context cost of the Agent API's tool surface (#1182, ADR-084).

An MCP client receives each tool's name, description, input schema and output schema. Those
bytes are the part of a session's context this server contributes, whether the session uses
a tool or not. The script reads the committed surface snapshot and prints, per configuration:

* the tool count;
* the characters of the full JSON definitions (what a client lists);
* the characters of the names alone (a client that defers definitions still pays these);
* an estimated token count at 4 characters per token, with that assumption stated.

It is an estimate of the **surface**, not of a live client's context: a session also carries
the client's own system prompt and instructions. To measure a real Claude Code session, run
it twice in an empty project - once with the server configured and once without - and compare
``usage.input_tokens`` (here the ``claude`` CLI returned an authentication error, so the live
number could not be taken in the agent environment):

    claude -p "Reply with exactly: OK" --output-format json
    claude -p "Reply with exactly: OK" --output-format json \
      --mcp-config <the project's mcp config> --strict-mcp-config

Usage::

    python scripts/measure_agent_tool_context.py
    python scripts/measure_agent_tool_context.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SURFACE = Path("tests/data/agent_api_surface.json")
#: The estimate the repo uses when it has to state a token figure without a client.
CHARS_PER_TOKEN = 4


def _definition(tool: dict) -> str:
    """The byte-for-byte payload a client receives for one tool."""
    return json.dumps(
        {key: tool.get(key) for key in ("name", "description", "inputSchema", "outputSchema")},
        ensure_ascii=False,
        sort_keys=True,
    )


def measure(path: Path) -> dict[str, dict[str, int]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, int]] = {}
    for name, configuration in sorted(data.get("configurations", {}).items()):
        tools = [tool for tool in configuration.get("tools", []) if isinstance(tool, dict)]
        definitions = sum(len(_definition(tool)) for tool in tools)
        names = sum(len(str(tool.get("name", ""))) for tool in tools)
        out[name] = {
            "tools": len(tools),
            "definition_chars": definitions,
            "name_chars": names,
            "definition_tokens_est": definitions // CHARS_PER_TOKEN,
            "name_tokens_est": names // CHARS_PER_TOKEN,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--surface", type=Path, default=ROOT / SURFACE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = measure(args.surface)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"{'configuration':<24} {'tools':>5} {'defs (chars)':>13} {'defs (tokens)':>14} "
          f"{'names (tokens)':>15}")
    for name, row in result.items():
        print(
            f"{name:<24} {row['tools']:>5} {row['definition_chars']:>13,} "
            f"{row['definition_tokens_est']:>14,} {row['name_tokens_est']:>15,}"
        )
    print(f"\nToken figures are characters / {CHARS_PER_TOKEN}; they size the surface, not a "
          "client's whole context.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
