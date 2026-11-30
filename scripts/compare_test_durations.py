"""Report where a CI test run spent its time, and what got slower (#1051, report only).

The `Test` job joins the four partitions' ``--durations=0`` reports into one
``test-durations.txt`` and calls this script with the last successful master run's
report as the baseline:

    python scripts/compare_test_durations.py --current test-durations.txt \
        --baseline baseline/test-durations.txt >> "$GITHUB_STEP_SUMMARY"

It writes Markdown to stdout: the phase totals (setup, call, teardown), the 20 slowest
files and the 20 slowest tests. With a readable baseline it adds the change of the
totals, every new test slower than 5 s, and every test slower than 2 s that takes more
than twice its baseline time.

When the current total (setup, call and teardown of every test) is more than 10 % above
the baseline's, it also writes one GitHub ``::warning`` line to stderr (the runner reads
workflow commands from the log, and stdout goes to the job summary) with both totals and
the 10 tests that added the most time (#1059). A warning, not a failure: runner speed
varies by 37 to 63 % with no code change, so a total is no gate.

**It always exits 0.** This is the report half of the growth brake in #1049; the gate
half is the per-test ``--duration-budget`` of the Test partitions (#1059). A missing, empty or unreadable baseline (the first run after the
artifact name changed, an expired artifact, a fork without `actions: read`) gives the
report without the comparison and a line that says why. The line pattern is the one
``scripts/measure_test_suite_latency.py`` uses, so both read a report the same way; this
script keeps its own totals because it needs every test, not that script's top 20.

**The baseline is untrusted input.** It is an artifact of an earlier run, and the CI step
only accepts a push to master, but the script does not rely on that: a line that does not
parse is ignored, a baseline node ID is only ever a lookup key and is never printed, and
every printed node ID, file name and label is escaped: `|` cannot split a table cell, a
backtick or `<` cannot open a code span or an HTML tag, and a line break cannot start a new
block. Markdown link or emphasis syntax inside the `<code>` element can still render; the
printed names come from the run's own tests, which can already write to the summary.
"""

from __future__ import annotations

import argparse
import html
import sys
from dataclasses import dataclass, field
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.measure_test_suite_latency import DURATION_LINE, PHASES, read_report

#: A test that did not exist in the baseline is reported above this call time.
NEW_TEST_SECONDS = 5.0
#: A test is a regression candidate only above this call time ...
SLOWER_FLOOR_SECONDS = 2.0
#: ... and only when it takes more than this multiple of its baseline time.
SLOWER_FACTOR = 2.0
TOP = 20
#: The total is named in a warning when it is more than this share above the baseline's ...
TOTAL_WARNING_SHARE = 0.10
#: ... with this many of the tests that added the most time.
WARNING_TOP = 10


@dataclass
class Durations:
    """One report: phase totals, the call time of each test and each file, and each
    test's setup, call and teardown together."""

    phases: dict[str, float] = field(default_factory=dict)
    calls: dict[str, float] = field(default_factory=dict)
    files: dict[str, float] = field(default_factory=dict)
    tests: dict[str, float] = field(default_factory=dict)


def md(text: object) -> str:
    """`text` as inert inline Markdown inside a table cell: an escaped HTML code element."""
    flat = " ".join(str(text).split())
    escaped = html.escape(flat, quote=True).replace("|", "&#124;").replace("`", "&#96;")
    return f"<code>{escaped}</code>"


def parse(lines: list[str]) -> Durations:
    """Sum the duration lines; anything else, or a line that does not parse, is skipped."""
    result = Durations()
    for raw in lines:
        match = DURATION_LINE.match(raw.strip())
        if match is None:
            continue
        try:
            seconds = float(match.group("secs"))
        except ValueError:
            continue
        phase = match.group("phase")
        node = match.group("node")
        result.phases[phase] = result.phases.get(phase, 0.0) + seconds
        result.tests[node] = result.tests.get(node, 0.0) + seconds
        if phase != "call":
            continue
        result.calls[node] = result.calls.get(node, 0.0) + seconds
        file_node = node.split("::", 1)[0]
        result.files[file_node] = result.files.get(file_node, 0.0) + seconds
    return result


def load(path: Path | None) -> tuple[Durations | None, str]:
    """The parsed report, or ``None`` and the reason it could not be used."""
    if path is None:
        return None, "no baseline was given"
    try:
        lines = read_report(path)
    except OSError as exc:
        return None, f"the baseline {md(path)} could not be read ({exc.__class__.__name__})"
    parsed = parse(lines)
    if not parsed.calls:
        return None, f"the baseline {md(path)} holds no duration lines"
    return parsed, ""


def _ranked(costs: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(costs.items(), key=lambda kv: (-kv[1], kv[0]))


def _totals_table(current: Durations, baseline: Durations | None) -> list[str]:
    if baseline is None:
        rows = ["| Phase | Seconds |", "|---|---:|"]
        for phase in PHASES:
            rows.append(f"| {phase} | {current.phases.get(phase, 0.0):.1f} |")
        rows.append(f"| **total** | **{sum(current.phases.values()):.1f}** |")
        return rows
    rows = ["| Phase | Seconds | Baseline | Change |", "|---|---:|---:|---:|"]
    for phase in PHASES:
        now, before = current.phases.get(phase, 0.0), baseline.phases.get(phase, 0.0)
        rows.append(f"| {phase} | {now:.1f} | {before:.1f} | {now - before:+.1f} |")
    now, before = sum(current.phases.values()), sum(baseline.phases.values())
    rows.append(f"| **total** | **{now:.1f}** | **{before:.1f}** | **{now - before:+.1f}** |")
    return rows


def render(current: Durations, baseline: Durations | None, why_not: str = "",
           label: str = "") -> str:
    out = ["## Test durations (report only)", ""]
    if not current.calls:
        out.append("No duration lines were found in the current report.")
        return "\n".join(out) + "\n"
    out.append(f"{len(current.calls)} timed tests.")
    if baseline is None:
        out.append(f"No comparison: {why_not or 'no baseline'}.")
    else:
        source = f" ({md(label)})" if label else ""
        out.append(f"Compared with a baseline of {len(baseline.calls)} timed tests{source}.")
    out += ["", *_totals_table(current, baseline), ""]

    out += [f"### The {TOP} slowest files (call time)", "", "| Seconds | File |", "|---:|---|"]
    out += [f"| {secs:.1f} | {md(name)} |" for name, secs in _ranked(current.files)[:TOP]]
    out += ["", f"### The {TOP} slowest tests (call time)", "", "| Seconds | Test |", "|---:|---|"]
    out += [f"| {secs:.2f} | {md(name)} |" for name, secs in _ranked(current.calls)[:TOP]]

    if baseline is not None:
        new = [(name, secs) for name, secs in _ranked(current.calls)
               if name not in baseline.calls and secs > NEW_TEST_SECONDS]
        slower = [
            (name, secs, baseline.calls[name])
            for name, secs in _ranked(current.calls)
            if name in baseline.calls and secs > SLOWER_FLOOR_SECONDS
            and secs > SLOWER_FACTOR * baseline.calls[name]
        ]
        out += ["", f"### New tests slower than {NEW_TEST_SECONDS:.0f} s", ""]
        if new:
            out += ["| Seconds | Test |", "|---:|---|"]
            out += [f"| {secs:.2f} | {md(name)} |" for name, secs in new]
        else:
            out.append("None.")
        out += ["", f"### Tests slower than {SLOWER_FLOOR_SECONDS:.0f} s that take more than "
                f"{SLOWER_FACTOR:.0f} times their baseline", ""]
        if slower:
            out += ["| Seconds | Baseline | Factor | Test |", "|---:|---:|---:|---|"]
            out += [
                f"| {secs:.2f} | {before:.2f} | "
                f"{(secs / before) if before else float('inf'):.1f}x | {md(name)} |"
                for name, secs, before in slower
            ]
        else:
            out.append("None.")
    return "\n".join(out) + "\n"


def _command_data(text: str) -> str:
    """``text`` as the data of a GitHub workflow command: one line, ``%`` escaped."""
    return " ".join(text.replace("%", "%25").split())


def total_warning(current: Durations, baseline: Durations | None) -> str | None:
    """The ``::warning`` line when the current total is more than ``TOTAL_WARNING_SHARE``
    above the baseline's, else None. Only the current run's node IDs are printed."""
    if baseline is None:
        return None
    now, before = sum(current.phases.values()), sum(baseline.phases.values())
    if before <= 0 or now <= before * (1.0 + TOTAL_WARNING_SHARE):
        return None
    added = sorted(
        ((name, secs - baseline.tests.get(name, 0.0)) for name, secs in current.tests.items()),
        key=lambda kv: (-kv[1], kv[0]))
    top = [f"{name} +{delta:.1f} s" for name, delta in added[:WARNING_TOP] if delta > 0]
    text = (
        f"the tests took {now:.0f} s against the baseline's {before:.0f} s, "
        f"{(now / before - 1.0) * 100:.0f} % more (the warning is at "
        f"{TOTAL_WARNING_SHARE * 100:.0f} %). The {len(top)} tests that added the most time: "
        + "; ".join(top))
    return f"::warning title=Test durations::{_command_data(text)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--current", type=Path, required=True,
                        help="this run's pytest --durations=0 report")
    parser.add_argument("--baseline", type=Path,
                        help="an earlier run's report; optional, and never required to exist")
    parser.add_argument("--baseline-label", default="",
                        help="where the baseline came from, printed (escaped) in the report")
    args = parser.parse_args(argv)
    try:
        current = parse(read_report(args.current))
    except OSError as exc:
        print(f"## Test durations (report only)\n\nThe current report {md(args.current)} "
              f"could not be read ({exc.__class__.__name__}).")
        return 0
    baseline, why_not = load(args.baseline)
    print(render(current, baseline, why_not, args.baseline_label), end="")
    warning = total_warning(current, baseline)
    if warning is not None:
        print(warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
