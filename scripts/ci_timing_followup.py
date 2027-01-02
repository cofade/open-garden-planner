"""File a deduplicated tracking issue for over-budget tests (#1336).

Parses the pytest terminal output of a CI run for tests that exceeded the
duration budget (soft-tolerance warnings and hard-ceiling failures alike) and
creates or updates one tracking issue per test node id, labelled ``ci-timing``.
The issue body carries the test node id, measured seconds, budget, tolerance
and ceiling limits, the partition, the head SHA and the run URL, plus a
suggested action. Deterministic: no LLM, no CI rerun triggered.

Usage (inside CI, after a test partition):

    python scripts/ci_timing_followup.py --report test-durations.txt \
        --budget 20 --partition 0 --head-sha "$GITHUB_SHA" --run-url "$RUN_URL"

The script is idempotent: re-running it for the same test node id updates the
existing issue body instead of filing a duplicate. It never fails the CI job;
an error filing the issue is reported on stderr and the exit code stays 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

LABEL = "ci-timing"
TITLE_PREFIX = "CI timing: "

# Matches the terminal-summary lines that tests/slow_test_warning.py emits:
#   "OVER BUDGET (tolerance): tests/x.py::test_y took 22.2 s, over the 20 s ..."
#   "OVER BUDGET: tests/x.py::test_y took 31.0 s, over the 30 s duration budget; ..."
#   "::warning title=Over the duration budget::tests/x.py::test_y took 22.2 s, ..."
#   "::error title=Over the duration budget::tests/x.py::test_y took 31.0 s, ..."
# The node ID is everything between the prefix and " took ", so parametrized
# IDs with spaces (test_y[case with spaces]) are captured in full.
_NODE = re.compile(r"((?:tests|scripts|installer)/\S+?\.py::.+?)(?=\s+took\s)")
_SECONDS = re.compile(r"took ([0-9]+(?:\.[0-9]+)?) s")


@dataclass
class OverBudgetEntry:
    """One test that exceeded the duration budget in a CI run."""

    node_id: str
    seconds: float
    kind: str  # "tolerance" (warning) or "ceiling" (failure)


def parse_report(text: str) -> list[OverBudgetEntry]:
    """Extract over-budget entries from pytest terminal output."""
    entries: list[OverBudgetEntry] = []
    for line in text.splitlines():
        stripped = line.strip()
        kind = None
        if "OVER BUDGET (tolerance):" in stripped:
            kind = "tolerance"
        elif stripped.startswith("OVER BUDGET:"):
            kind = "ceiling"
        elif "::warning title=Over the duration budget::" in stripped:
            kind = "tolerance"
        elif "::error title=Over the duration budget::" in stripped:
            kind = "ceiling"
        if kind is None:
            continue
        node = _NODE.search(stripped)
        secs = _SECONDS.search(stripped)
        if node and secs:
            entries.append(OverBudgetEntry(node.group(0), float(secs.group(1)), kind))
    return entries


def issue_title(node_id: str) -> str:
    return f"{TITLE_PREFIX}{node_id}"


def issue_body(entry: OverBudgetEntry, budget: float, tolerance: float, ceiling: float,
               partition: str, head_sha: str, run_url: str) -> str:
    hard = budget * ceiling
    soft = budget * tolerance
    severity = (
        "hard-ceiling overrun (run failed)" if entry.kind == "ceiling"
        else "soft-tolerance overrun (run stayed green)"
    )
    return (
        f"## Over-budget test: `{entry.node_id}`\n\n"
        f"- **Measured:** {entry.seconds:.1f} s\n"
        f"- **Budget:** {budget:g} s\n"
        f"- **Soft tolerance:** {soft:g} s (budget x {tolerance:g})\n"
        f"- **Hard ceiling:** {hard:g} s (budget x {ceiling:g})\n"
        f"- **Classification:** {severity}\n"
        f"- **Partition:** {partition}\n"
        f"- **Head SHA:** `{head_sha}`\n"
        f"- **Run:** {run_url}\n\n"
        f"## Suggested action\n\n"
        f"Make the test faster, or mark it "
        f"`@pytest.mark.slow_ok(reason=\"...\")` with the cause if it is "
        f"known load-sensitive. See #1336 and #1059.\n"
    )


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


def find_existing_issue(node_id: str) -> int | None:
    """Return the issue number of an existing open tracking issue, or None."""
    out = gh(
        "issue", "list",
        "--state", "open",
        "--label", LABEL,
        "--search", f"in:title {node_id}",
        "--json", "number,title",
        "--limit", "20",
    )
    try:
        issues = json.loads(out or "[]")
    except json.JSONDecodeError:
        return None
    title = issue_title(node_id)
    for issue in issues:
        if issue.get("title") == title:
            return int(issue["number"])
    return None


def file_or_update(entry: OverBudgetEntry, budget: float, tolerance: float, ceiling: float,
                   partition: str, head_sha: str, run_url: str, dry_run: bool) -> str:
    """Create or update the tracking issue for one entry. Returns a status line."""
    title = issue_title(entry.node_id)
    body = issue_body(entry, budget, tolerance, ceiling, partition, head_sha, run_url)
    if dry_run:
        return f"[dry-run] would file/update: {title}"
    existing = find_existing_issue(entry.node_id)
    if existing is not None:
        gh(
            "issue", "edit", str(existing),
            "--add-label", LABEL,
        )
        result = subprocess.run(
            ["gh", "issue", "comment", str(existing), "--body", body],
            encoding="utf-8",
            capture_output=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            print(f"warning: could not comment on issue #{existing}: {result.stderr}",
                  file=sys.stderr)
            return f"failed to update #{existing}"
        return f"updated #{existing}: {title}"
    result = subprocess.run(
        ["gh", "issue", "create", "--title", title, "--body", body, "--label", LABEL],
        encoding="utf-8",
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        print(f"warning: could not create issue for {entry.node_id}: {result.stderr}",
              file=sys.stderr)
        return f"failed to create: {title}"
    return f"created: {result.stdout.strip()}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--report", type=Path, required=True,
                        help="pytest output file to parse for over-budget entries")
    parser.add_argument("--budget", type=float, required=True, help="duration budget in seconds")
    parser.add_argument("--tolerance", type=float, default=1.25,
                        help="soft tolerance multiplier (default 1.25)")
    parser.add_argument("--ceiling", type=float, default=1.5,
                        help="hard ceiling multiplier (default 1.5)")
    parser.add_argument("--partition", default="unknown", help="CI partition identifier")
    parser.add_argument("--head-sha", default=os.environ.get("GITHUB_SHA", "unknown"))
    parser.add_argument("--run-url", default=os.environ.get("RUN_URL", "unknown"))
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be filed without calling the GitHub API")
    args = parser.parse_args(argv)

    if not args.report.is_file():
        print(f"report not found: {args.report}", file=sys.stderr)
        return 0  # never fail the CI job

    text = args.report.read_text(encoding="utf-8", errors="replace")
    entries = parse_report(text)
    if not entries:
        print("no over-budget entries found")
        return 0

    seen: set[str] = set()
    for entry in entries:
        if entry.node_id in seen:
            continue
        seen.add(entry.node_id)
        status = file_or_update(
            entry, args.budget, args.tolerance, args.ceiling,
            args.partition, args.head_sha, args.run_url, args.dry_run,
        )
        print(status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
