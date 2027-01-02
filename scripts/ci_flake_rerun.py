"""Deterministic single-rerun policy for known functional/network flakes (#1352, D7).

When a CI test job fails, this script decides whether the failure is a known
flake that qualifies for a single automatic rerun. It is deterministic: no LLM,
no repeated full-suite runs. A per-flake tracking reference (a ``ci-flake``
labelled issue) records each rerun.

The policy:

1. Parse the failed test node IDs from the pytest output.
2. Look each up in the known-flake registry (``KNOWNS_FLAKES`` below, or a
   ``ci-flake`` labelled GitHub issue whose title names the node ID).
3. If every failure is a known flake AND no failure is a functional timeout or
   a hard-ceiling duration overrun, emit ``rerun=true`` to ``GITHUB_OUTPUT``
   and file/update the tracking issue. Otherwise emit ``rerun=false``.

Functional timeouts (pytest-timeout) and hard-ceiling duration overruns
(#1336) always block: they are real regression signals, not flakes.

Usage (inside CI, after a failed test step):

    python scripts/ci_flake_rerun.py --report test-output.txt \
        --head-sha "$GITHUB_SHA" --run-url "$RUN_URL"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

FLAKE_LABEL = "ci-flake"

#: Known functional/network flakes, per #1352 D7. Each entry names the test
#: node ID prefix and the tracking issue that documents why it is flaky.
#: Add entries only with a tracking reference; never to silence a real bug.
KNOWN_FLAKES: dict[str, str] = {
    # Example (from #1352): "tests/integration/test_agent_network_actions.py": "#NNNN",
}

# Matches a FAILED line in pytest -v output: "FAILED tests/x.py::test_y - Error"
_FAILED = re.compile(r"^FAILED\s+((?:tests|scripts|installer)/\S+?\.py::\S+)", re.M)
# Matches a pytest-timeout failure: "Timeout >300.0s"
_TIMEOUT = re.compile(r"Timeout\s*>?\s*([0-9.]+)s")
# Matches a hard-ceiling duration failure from tests/slow_test_warning.py (#1336).
# CI emits "::error title=Over the duration budget::" (GitHub Actions annotation);
# local runs emit "OVER BUDGET:" (without the "(tolerance)" soft-band marker).
_HARD_CEILING = re.compile(
    r"OVER BUDGET(?! \(tolerance\))"
    r"|::error title=Over the duration budget::"
)


def parse_failures(text: str) -> list[str]:
    """Extract failed test node IDs from pytest output."""
    return _FAILED.findall(text)


def has_functional_timeout(text: str) -> bool:
    """True when the output shows a pytest-timeout failure (always blocking)."""
    return bool(_TIMEOUT.search(text))


def has_hard_ceiling_overrun(text: str) -> bool:
    """True when the output shows a hard-ceiling duration overrun (always blocking)."""
    return bool(_HARD_CEILING.search(text))


def is_known_flake(node_id: str) -> bool:
    """True when ``node_id`` matches a registered known flake."""
    return any(node_id.startswith(prefix) for prefix in KNOWN_FLAKES)


def gh(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["gh", *args],
        input=stdin,
        encoding="utf-8",
        capture_output=True,
        timeout=60,
        check=False,
    )
    return result.stdout


def find_flake_issue(node_id: str) -> int | None:
    """Return the issue number of an existing ci-flake tracking issue, or None."""
    out = gh(
        "issue", "list",
        "--state", "open",
        "--label", FLAKE_LABEL,
        "--search", f"in:title {node_id}",
        "--json", "number,title",
        "--limit", "20",
    )
    try:
        issues = json.loads(out or "[]")
    except json.JSONDecodeError:
        return None
    for issue in issues:
        if node_id in issue.get("title", ""):
            return int(issue["number"])
    return None


def file_flake(node_id: str, head_sha: str, run_url: str, dry_run: bool) -> str:
    """File or update the ci-flake tracking issue for one node ID."""
    title = f"CI flake: {node_id}"
    body = (
        f"## Flaky test: `{node_id}`\n\n"
        f"- **Head SHA:** `{head_sha}`\n"
        f"- **Run:** {run_url}\n\n"
        f"This test is a registered known flake (#1352, D7). It passed on a"
        f" single automatic rerun. Investigate the root cause; do not add it to"
        f" the registry to silence a real bug.\n"
    )
    if dry_run:
        return f"[dry-run] would file/update: {title}"
    existing = find_flake_issue(node_id)
    if existing is not None:
        subprocess.run(
            ["gh", "issue", "comment", str(existing), "--body", body],
            encoding="utf-8", capture_output=True, timeout=60, check=False,
        )
        return f"updated #{existing}: {title}"
    result = subprocess.run(
        ["gh", "issue", "create", "--title", title, "--body", body, "--label", FLAKE_LABEL],
        encoding="utf-8", capture_output=True, timeout=60, check=False,
    )
    if result.returncode != 0:
        print(f"warning: could not create flake issue: {result.stderr}", file=sys.stderr)
        return f"failed to create: {title}"
    return f"created: {result.stdout.strip()}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--report", type=Path, required=True,
                        help="pytest output file from the failed step")
    parser.add_argument("--head-sha", default=os.environ.get("GITHUB_SHA", "unknown"))
    parser.add_argument("--run-url", default=os.environ.get("RUN_URL", "unknown"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    output_file = os.environ.get("GITHUB_OUTPUT")

    def emit(rerun: bool) -> None:
        line = f"rerun={'true' if rerun else 'false'}"
        print(line)
        if output_file:
            with open(output_file, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    if not args.report.is_file():
        print(f"report not found: {args.report}", file=sys.stderr)
        emit(False)
        return 0

    text = args.report.read_text(encoding="utf-8", errors="replace")

    # Functional timeouts and hard-ceiling overruns always block (#1352 D7, #1336).
    if has_functional_timeout(text):
        print("functional timeout detected: blocking, no rerun")
        emit(False)
        return 0
    if has_hard_ceiling_overrun(text):
        print("hard-ceiling duration overrun detected: blocking, no rerun")
        emit(False)
        return 0

    failures = parse_failures(text)
    if not failures:
        print("no failures parsed: no rerun")
        emit(False)
        return 0

    unknown = [f for f in failures if not is_known_flake(f)]
    if unknown:
        print(f"unknown failures (not registered flakes): {unknown}")
        emit(False)
        return 0

    # Every failure is a known flake: qualify for a single rerun.
    for node_id in dict.fromkeys(failures):
        print(file_flake(node_id, args.head_sha, args.run_url, args.dry_run))
    print(f"all {len(failures)} failure(s) are known flakes: single rerun authorised")
    emit(True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
