"""Measure the coverage-map union on the last merged pull requests (#1109).

`scripts/affected_tests.py` selects local tests from a static import graph, and a
`--coverage-map` adds the test files that really executed a changed source file (never
replacing the graph). This script replays a run of merged pull requests: for each one it
runs both selections and reports the share of the suite selected and the tests the map
adds. A union cannot lose a test the static graph selects, so "missed red tests" is
structurally zero relative to the graph; the number that matters is what the map adds and
what that costs.

Read-only: it asks `gh` for merged PR metadata and changed file names, then works on the
local checkout. No test runs.

Usage::

    python scripts/measure_coverage_map_selection.py --prs 30 --map .cache/coverage-map/coverage-map.json
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess  # nosec B404 - fixed gh argv, no shell
import sys
from collections.abc import Iterable
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.affected_tests import Repository, load_coverage_map, select

ROOT = Path(__file__).resolve().parents[1]


def _gh(root: Path, *args: str) -> str:
    gh = shutil.which("gh")
    if gh is None:
        raise SystemExit("gh is not installed; the replay needs merged PR metadata")
    result = subprocess.run(  # nosec B603 - fixed argv, no shell
        [gh, *args], cwd=root, capture_output=True, text=True, timeout=180, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _effective_tests(selection: object, all_tests: Iterable[str]) -> set[str]:
    """The test files this selection really puts in front of a developer.

    ``harness`` runs the whole suite (``FULL_COMMAND``) even though ``selected`` is empty;
    ``closure`` runs ``direct``, not ``selected``. Using ``selected`` for either reports
    the opposite of the truth (0 % for a full run, or a map addition that lands in
    ``direct`` but not in ``selected``).
    """
    level = getattr(selection, "level", None)
    if level == "harness":
        return set(all_tests)
    if level == "closure":
        return set(getattr(selection, "direct", ()))
    return set(getattr(selection, "selected", ()))


def merged_prs(root: Path, count: int) -> list[dict[str, object]]:
    payload = _gh(
        root, "pr", "list", "--state", "merged", "--base", "master", "--limit", str(count),
        "--json", "number,title,files",
    )
    return json.loads(payload or "[]")


def measure(root: Path, prs: int, map_path: Path | None) -> dict[str, object]:
    repo = Repository.scan(root)
    coverage = load_coverage_map(map_path, root) if map_path is not None else None
    rows: list[dict[str, object]] = []
    for pr in merged_prs(root, prs):
        files = [str(item["path"]) for item in pr.get("files") or []]
        if not files:
            continue
        static = select(repo, files)
        unioned = select(repo, files, coverage_map=coverage)
        static_effective = _effective_tests(static, repo.tests)
        union_effective = _effective_tests(unioned, repo.tests)
        extra = sorted(union_effective - static_effective)
        rows.append(
            {
                "number": pr["number"],
                "title": pr["title"],
                "files": len(files),
                "static_selected": len(static.selected),
                "union_selected": len(unioned.selected),
                "static_direct": len(static.direct),
                "union_direct": len(unioned.direct),
                "static_effective": len(static_effective),
                "union_effective": len(union_effective),
                "static_level": static.level,
                "union_level": unioned.level,
                "extra": extra,
            }
        )
    total_tests = max(1, len(repo.tests))
    shares = [row["union_effective"] / total_tests for row in rows]
    statics = [row["static_effective"] / total_tests for row in rows]
    return {
        "repository_tests": total_tests,
        "prs": len(rows),
        "map_used": coverage is not None,
        "mean_static_share": statistics.fmean(statics) if statics else 0.0,
        "mean_union_share": statistics.fmean(shares) if shares else 0.0,
        "median_union_share": statistics.median(shares) if shares else 0.0,
        "total_extra_tests": sum(len(row["extra"]) for row in rows),
        "prs_with_extra": sum(1 for row in rows if row["extra"]),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--prs", type=int, default=30)
    parser.add_argument("--map", type=Path, default=None, help="the compact coverage map")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = measure(args.root.resolve(), args.prs, args.map)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(
        f"{result['prs']} merged PR(s); {result['repository_tests']} test file(s); "
        f"map used: {result['map_used']}"
    )
    print(
        f"mean selected share: static {result['mean_static_share']:.1%}, "
        f"union {result['mean_union_share']:.1%}; "
        f"median union {result['median_union_share']:.1%}"
    )
    print(
        f"the map adds {result['total_extra_tests']} test-file selection(s) across "
        f"{result['prs_with_extra']} PR(s)"
    )
    for row in result["rows"]:
        extra = "" if not row["extra"] else f"  +{len(row['extra'])}: {', '.join(row['extra'][:3])}"
        print(
            f"  #{row['number']}: {row['files']} file(s), "
            f"{row['static_effective']} -> {row['union_effective']} "
            f"({row['union_level']}){extra}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
