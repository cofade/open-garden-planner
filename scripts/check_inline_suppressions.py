"""Check inline suppressions under ``src/`` against a shrink-only per-file baseline (#1180).

Counts comment lines under ``src/`` carrying ``# type: ignore``, ``# pragma: no cover``,
``# noqa`` or ``# nosec`` (parsed via :mod:`tokenize` so docstrings and string literals
never count). Fails on any per-file increase or any new file carrying a suppression.
``--update-baseline`` may only lower existing counts (or drop files that reached zero).
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tokenize
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASELINE = Path("quality/inline-suppressions-baseline.json")

KINDS = ("type_ignore", "pragma_no_cover", "noqa", "nosec")

_PATTERNS: dict[str, re.Pattern[str]] = {
    "type_ignore": re.compile(r"#\s*type:\s*ignore\b", re.IGNORECASE),
    "pragma_no_cover": re.compile(r"#\s*pragma:\s*no\s+cover\b", re.IGNORECASE),
    "noqa": re.compile(r"#\s*noqa\b", re.IGNORECASE),
    "nosec": re.compile(r"#\s*nosec\b", re.IGNORECASE),
}


def count_file_suppressions(source: str) -> dict[str, int]:
    """Count inline suppression comment lines in Python ``source`` by kind."""
    hits: dict[str, set[int]] = {kind: set() for kind in KINDS}
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            line = tok.start[0]
            text = tok.string
            for kind, pattern in _PATTERNS.items():
                if pattern.search(text):
                    hits[kind].add(line)
    except tokenize.TokenError:
        # Fall back to line scan if a file has an incomplete token.
        for lineno, line_text in enumerate(source.splitlines(), 1):
            for kind, pattern in _PATTERNS.items():
                if pattern.search(line_text):
                    hits[kind].add(lineno)
    return {kind: len(lines) for kind, lines in hits.items()}


def scan_tree(root: Path, src_dir: str = "src") -> dict[str, dict[str, int]]:
    """Return ``{posix_rel_path: {kind: count}}`` for every file under ``src/`` with >0 hits."""
    base = root / src_dir
    if not base.exists():
        return {}
    per_file: dict[str, dict[str, int]] = {}
    for py_file in sorted(base.rglob("*.py")):
        rel = py_file.relative_to(root).as_posix()
        counts = count_file_suppressions(py_file.read_text(encoding="utf-8"))
        if any(counts.values()):
            per_file[rel] = {k: v for k, v in counts.items() if v > 0}
    return per_file


def validate_baseline(data: Any) -> dict[str, Any]:
    """Validate the baseline JSON schema."""
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
    ):
        raise ValueError("Unsupported inline-suppressions baseline schema")
    per_file = data.get("per_file")
    if not isinstance(per_file, dict):
        raise ValueError("Invalid per_file mapping in inline-suppressions baseline")
    for path, counts in per_file.items():
        if (
            not isinstance(path, str)
            or not path.startswith("src/")
            or "\\" in path
            or ".." in path.split("/")
            or not isinstance(counts, dict)
        ):
            raise ValueError(f"Invalid baseline path entry: {path!r}")
        for kind, count in counts.items():
            if kind not in KINDS or type(count) is not int or count < 0:
                raise ValueError(f"Invalid suppression count for {path}:{kind}")
    return data


def find_regressions(
    actual: dict[str, dict[str, int]], allowed: dict[str, dict[str, int]]
) -> list[dict[str, Any]]:
    """Return every ``(path, kind)`` whose actual count exceeds the allowed baseline."""
    regs: list[dict[str, Any]] = []
    for path in sorted(actual):
        allowed_file = allowed.get(path, {})
        for kind in KINDS:
            act = actual[path].get(kind, 0)
            lim = allowed_file.get(kind, 0)
            if act > lim:
                regs.append({"path": path, "kind": kind, "actual": act, "allowed": lim})
    return regs


def shrink_baseline(
    actual: dict[str, dict[str, int]], allowed: dict[str, dict[str, int]]
) -> dict[str, dict[str, int]]:
    """Return a strictly lowered baseline mapping (refuses if any count increased)."""
    regs = find_regressions(actual, allowed)
    if regs:
        raise ValueError(
            f"Cannot update baseline: {len(regs)} regression(s) found (baseline is shrink-only)."
        )
    lowered: dict[str, dict[str, int]] = {}
    for path in sorted(actual):
        kept = {kind: actual[path][kind] for kind in KINDS if actual[path].get(kind, 0) > 0}
        if kept:
            lowered[path] = kept
    return lowered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Lower the baseline to the current tree (fails if any count rose).",
    )
    parser.add_argument(
        "--init-baseline",
        action="store_true",
        help="Create the baseline file when it does not exist yet.",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    baseline_path = args.baseline if args.baseline.is_absolute() else root / args.baseline

    actual = scan_tree(root)

    if args.init_baseline and not baseline_path.exists():
        payload = {"schema_version": 1, "per_file": actual}
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Initialized {baseline_path} ({len(actual)} files).")
        return 0

    if not baseline_path.exists():
        print(f"Inline-suppressions baseline missing: {baseline_path}", file=sys.stderr)
        return 2

    try:
        data = validate_baseline(json.loads(baseline_path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Invalid baseline: {exc}", file=sys.stderr)
        return 2

    allowed: dict[str, dict[str, int]] = data["per_file"]
    regs = find_regressions(actual, allowed)
    if regs:
        print("Inline suppression regressions detected:", file=sys.stderr)
        for r in regs:
            print(
                f"  {r['path']} [{r['kind']}]: {r['actual']} > allowed {r['allowed']}",
                file=sys.stderr,
            )
        return 1

    if args.update_baseline:
        lowered = shrink_baseline(actual, allowed)
        payload = {"schema_version": 1, "per_file": lowered}
        baseline_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Updated {baseline_path} ({len(lowered)} files).")
        return 0

    totals = {kind: sum(f.get(kind, 0) for f in actual.values()) for kind in KINDS}
    print(f"Inline suppressions OK ({len(actual)} files): {totals}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
