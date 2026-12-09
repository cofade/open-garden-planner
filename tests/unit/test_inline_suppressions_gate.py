"""Self-tests for scripts/check_inline_suppressions.py (#1180)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import check_inline_suppressions as gate

pytestmark = pytest.mark.guard


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("kind", "snippet"),
    [
        ("type_ignore", "x: int = 'a'  # type: ignore[assignment]\n"),
        ("pragma_no_cover", "if False:  # pragma: no cover\n    pass\n"),
        ("noqa", "import os  # noqa: F401\n"),
        ("nosec", "x = eval('1')  # nosec B307\n"),
    ],
)
def test_planted_suppression_in_new_file_fails_gate(
    tmp_path: Path, kind: str, snippet: str
) -> None:
    """Planting any of the four suppression kinds in a new file must fail the gate."""
    _write(tmp_path / "src/pkg/clean.py", "VALUE = 1\n")
    baseline = tmp_path / "quality/inline-suppressions-baseline.json"
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--init-baseline"]) == 0

    _write(tmp_path / "src/pkg/new_file.py", snippet)
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline)]) == 1
    regs = gate.find_regressions(
        gate.scan_tree(tmp_path),
        json.loads(baseline.read_text(encoding="utf-8"))["per_file"],
    )
    assert regs == [
        {"path": "src/pkg/new_file.py", "kind": kind, "actual": 1, "allowed": 0}
    ]


@pytest.mark.parametrize(
    ("kind", "snippet"),
    [
        ("type_ignore", "y: int = 'b'  # type: ignore\n"),
        ("pragma_no_cover", "if False:  # pragma: no cover\n    pass\n"),
        ("noqa", "import sys  # noqa\n"),
        ("nosec", "z = 1  # nosec\n"),
    ],
)
def test_planted_suppression_growth_in_existing_file_fails_gate(
    tmp_path: Path, kind: str, snippet: str
) -> None:
    """Adding one more suppression to a baselined file must fail the gate."""
    target = _write(tmp_path / "src/pkg/mod.py", snippet)
    baseline = tmp_path / "quality/inline-suppressions-baseline.json"
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--init-baseline"]) == 0
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline)]) == 0

    target.write_text(snippet + "\n" + snippet, encoding="utf-8")
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline)]) == 1
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--update-baseline"]) == 1


def test_update_baseline_only_lowers_and_drops_zero_files(tmp_path: Path) -> None:
    """--update-baseline lowers counts and removes files that reach zero."""
    target = _write(
        tmp_path / "src/pkg/mod.py",
        "import os  # noqa: F401\nimport sys  # noqa: F401\n",
    )
    baseline = tmp_path / "quality/inline-suppressions-baseline.json"
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--init-baseline"]) == 0

    target.write_text("import os  # noqa: F401\n", encoding="utf-8")
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--update-baseline"]) == 0
    data = json.loads(baseline.read_text(encoding="utf-8"))
    assert data["per_file"] == {"src/pkg/mod.py": {"noqa": 1}}

    target.write_text("VALUE = 1\n", encoding="utf-8")
    assert gate.main(["--root", str(tmp_path), "--baseline", str(baseline), "--update-baseline"]) == 0
    data = json.loads(baseline.read_text(encoding="utf-8"))
    assert data["per_file"] == {}


def test_strings_and_docstrings_do_not_count_as_suppressions() -> None:
    """Comments inside string literals must not trigger false positives."""
    src = '''"""Doc mentions # type: ignore, # pragma: no cover, # noqa, # nosec."""\nS = "# noqa: F401"\n'''
    assert gate.count_file_suppressions(src) == {
        "type_ignore": 0,
        "pragma_no_cover": 0,
        "noqa": 0,
        "nosec": 0,
    }


@pytest.mark.guard
def test_repository_inline_suppressions_match_baseline() -> None:
    """The live repository must not exceed quality/inline-suppressions-baseline.json."""
    assert gate.main([]) == 0
