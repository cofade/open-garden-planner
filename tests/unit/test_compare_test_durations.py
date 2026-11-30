"""The CI duration report flags slow new tests and slowdowns, and never fails the job (#1051)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from scripts.compare_test_durations import main

ROOT = Path(__file__).resolve().parents[2]


def _report(path: Path, rows: list[tuple[float, str, str]]) -> Path:
    lines = ["============================= slowest durations ============================="]
    lines += [f"{secs:.2f}s {phase:<8} {node}" for secs, phase, node in rows]
    lines.append("=========== 3 passed in 12.00s ===========")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


BASE = [
    (1.50, "call", "tests/unit/test_a.py::test_steady"),
    (1.00, "call", "tests/unit/test_a.py::test_tripled"),
    (0.20, "setup", "tests/unit/test_a.py::test_steady"),
]


def test_a_new_slow_test_is_reported(tmp_path: Path, capsys) -> None:
    baseline = _report(tmp_path / "base.txt", BASE)
    current = _report(tmp_path / "now.txt", [*BASE, (6.00, "call", "tests/unit/test_b.py::test_new")])
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    out = capsys.readouterr().out
    new_section = out.split("### New tests slower than 5 s", 1)[1].split("###", 1)[0]
    assert "tests/unit/test_b.py::test_new" in new_section
    assert "test_steady" not in new_section


def test_a_test_three_times_slower_is_reported(tmp_path: Path, capsys) -> None:
    baseline = _report(tmp_path / "base.txt", BASE)
    current = _report(tmp_path / "now.txt", [
        (1.50, "call", "tests/unit/test_a.py::test_steady"),
        (3.00, "call", "tests/unit/test_a.py::test_tripled"),
    ])
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    out = capsys.readouterr().out
    slower = out.split("more than 2 times their baseline", 1)[1]
    assert "tests/unit/test_a.py::test_tripled" in slower and "3.0x" in slower
    assert "test_steady" not in slower
    # The totals compare the two runs: call went from 2.50 s to 4.50 s.
    assert "| call | 4.5 | 2.5 | +2.0 |" in out


def test_a_missing_baseline_gives_the_report_and_exit_code_zero(tmp_path: Path) -> None:
    current = _report(tmp_path / "now.txt", BASE)
    run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "compare_test_durations.py"),
         "--current", str(current), "--baseline", str(tmp_path / "absent.txt")],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert run.returncode == 0, run.stderr
    assert "No comparison" in run.stdout
    assert "tests/unit/test_a.py::test_steady" in run.stdout
    assert "New tests slower" not in run.stdout


def test_an_unreadable_current_report_still_exits_zero(tmp_path: Path, capsys) -> None:
    assert main(["--current", str(tmp_path / "absent.txt")]) == 0
    assert "could not be read" in capsys.readouterr().out


def test_printed_node_ids_and_labels_are_escaped(tmp_path: Path, capsys) -> None:
    """A node ID cannot split a table cell, open a code span or inject an HTML tag."""
    hostile = "tests/unit/test_x.py::test_y[a|b`c<img_src=x>]"
    baseline = _report(tmp_path / "base.txt", [(1.0, "call", hostile)])
    current = _report(tmp_path / "now.txt", [(9.0, "call", hostile)])
    assert main(["--current", str(current), "--baseline", str(baseline),
                 "--baseline-label", "run `1` | <b>x</b>"]) == 0
    out = capsys.readouterr().out
    assert "a&#124;b&#96;c&lt;img_src=x&gt;" in out
    assert "<img" not in out and "<b>" not in out and "`" not in out
    for line in out.splitlines():
        if line.startswith("|"):
            # A table row has exactly its own column separators.
            assert line.count("|") in (3, 5), line


def test_node_ids_with_spaces_stay_distinct(tmp_path: Path, capsys) -> None:
    """`\\S+` cut an ID at its first space, merging every parameter that shares a prefix."""
    current = _report(tmp_path / "now.txt", [
        (3.0, "call", "tests/unit/test_a.py::test_x[two workers]"),
        (4.0, "call", "tests/unit/test_a.py::test_x[two runners]"),
    ])
    assert main(["--current", str(current)]) == 0
    out = capsys.readouterr().out
    assert "2 timed tests." in out
    assert "test_x[two workers]" in out and "test_x[two runners]" in out


@pytest.mark.perf  # a wall-clock bound: serial only (test_perf_marker_guard)
def test_a_long_whitespace_line_parses_in_linear_time(tmp_path: Path, capsys) -> None:
    """A hostile baseline line of 100 000 spaces must not stall the parser."""
    import time

    from scripts.compare_test_durations import parse

    line = "1.00s call tests/unit/test_a.py::test_x" + " " * 100_000 + "y"
    start = time.perf_counter()
    result = parse([line, "2.00s call " + " " * 100_000])
    assert time.perf_counter() - start < 1.0
    assert list(result.calls) == ["tests/unit/test_a.py::test_x" + " " * 100_000 + "y"]


def test_unparsable_and_foreign_lines_are_ignored(tmp_path: Path, capsys) -> None:
    baseline = tmp_path / "base.txt"
    baseline.write_bytes(b"\xff\xfe\x00garbage\n1.2.3s call tests/a.py::t\nnot a line\n"
                         b"1.00s call tests/unit/test_a.py::test_steady\n")
    current = _report(tmp_path / "now.txt", BASE)
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    assert "| " in capsys.readouterr().out


def test_four_joined_xdist_sections_are_one_report(tmp_path: Path, capsys) -> None:
    """The `Test` job's input is four partitions' outputs, concatenated."""
    sections = []
    for index in range(4):
        sections.append(
            "============================= test session starts ==============================\n"
            f"tests/unit/test_{index}.py::test_case PASSED [100%]\n"
            "============================= slowest durations ================================\n"
            f"{index + 1}.00s call     tests/unit/test_{index}.py::test_case\n"
            f"0.10s setup    tests/unit/test_{index}.py::test_case\n"
            "(12 durations < 0.005s hidden.  Use -vv to show these durations.)\n"
            "======================== 1 passed in 3.00s =====================================\n"
        )
    report = tmp_path / "joined.txt"
    report.write_text("".join(sections), encoding="utf-8")
    assert main(["--current", str(report)]) == 0
    out = capsys.readouterr().out
    assert "4 timed tests." in out
    assert "| call | 10.0 |" in out and "| setup | 0.4 |" in out


# ── the warning for the total (#1059) ─────────────────────────────────────────


def _rows(count: int, seconds: float, prefix: str = "test_") -> list[tuple[float, str, str]]:
    return [(seconds, "call", f"tests/unit/test_t.py::{prefix}{n:02d}") for n in range(count)]


def test_a_total_more_than_ten_percent_up_is_a_warning_with_the_ten_that_added_most(
        tmp_path: Path, capsys) -> None:
    base_rows = _rows(12, 10.0)                                       # 120 s
    now_rows = [(10.0 + n, phase, node) for n, (_, phase, node) in enumerate(base_rows)]
    now_rows.append((1.0, "setup", "tests/unit/test_t.py::test_11"))  # setup counts too
    now_rows.append((0.5, "call", "tests/unit/test_t.py::test_new"))  # 66 + 1.5 s added
    baseline = _report(tmp_path / "base.txt", base_rows)
    current = _report(tmp_path / "now.txt", now_rows)
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    captured = capsys.readouterr()
    assert "::warning" not in captured.out, "stdout is the job summary; the line goes to the log"
    (line,) = captured.err.splitlines()
    assert line.startswith("::warning title=Test durations::the tests took 188 s against the "
                           "baseline's 120 s, 56 %25 more")
    added = line.split("added the most time: ", 1)[1].split("; ")
    assert len(added) == 10
    assert added[0] == "tests/unit/test_t.py::test_11 +12.0 s"
    assert added[-1] == "tests/unit/test_t.py::test_02 +2.0 s"


@pytest.mark.parametrize(("now", "warned"), [(110.0, False), (110.5, True), (90.0, False)])
def test_the_warning_starts_above_ten_percent(tmp_path: Path, capsys, now: float,
                                              warned: bool) -> None:
    baseline = _report(tmp_path / "base.txt", [(100.0, "call", "tests/unit/test_t.py::test_a")])
    current = _report(tmp_path / "now.txt", [(now, "call", "tests/unit/test_t.py::test_a")])
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    assert ("::warning" in capsys.readouterr().err) is warned


def test_no_baseline_no_warning(tmp_path: Path, capsys) -> None:
    current = _report(tmp_path / "now.txt", _rows(3, 100.0))
    assert main(["--current", str(current), "--baseline", str(tmp_path / "missing.txt")]) == 0
    assert capsys.readouterr().err == ""


def test_the_warning_names_no_baseline_node_and_stays_one_line(tmp_path: Path, capsys) -> None:
    """The baseline is untrusted: its node IDs are lookup keys only. A current node ID
    cannot break the workflow command over two lines or smuggle a ``%`` escape."""
    baseline = _report(tmp_path / "base.txt", [(1.0, "call", "tests/unit/test_t.py::test_gone")])
    current = _report(tmp_path / "now.txt", [(9.0, "call", "tests/unit/test_t.py::test_x[100%]")])
    assert main(["--current", str(current), "--baseline", str(baseline)]) == 0
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "test_gone" not in err
    assert "test_x[100%25] +9.0 s" in err
