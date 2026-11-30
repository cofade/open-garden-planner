"""Rewrite ``tests/parity/observed_commands.json`` from a run of the scenario suite.

    venv/Scripts/python.exe -m tests.parity.regenerate_observed

Runs ``tests/parity`` serially with a collector plugin: every scenario records the
Command classes its tool call pushed, and the file is written from what was
recorded (tools whose scenario did not reach its comparison keep their entry). The
comparison in the suite still runs and still fails on a difference during this run;
the collector only writes the file. Review the diff before committing it: a class
that appears or disappears is exactly what the file exists to show.
"""

from __future__ import annotations

import json
import sys

import pytest

from tests.parity.harness import OBSERVED_PATH


class Collector:
    """Found by ``tests/parity/test_parity_scenarios.py`` through this attribute."""

    def __init__(self) -> None:
        self.parity_observed: dict[str, list[str]] = {}


def main() -> int:
    collector = Collector()
    pytest.main(["tests/parity", "-n", "0", "-q", "-p", "no:cacheprovider"], plugins=[collector])
    if not collector.parity_observed:
        print("No scenario reached its comparison; the file is unchanged.")
        return 1
    current: dict[str, list[str]] = {}
    if OBSERVED_PATH.exists():
        current = json.loads(OBSERVED_PATH.read_text(encoding="utf-8"))
    current.update(collector.parity_observed)
    OBSERVED_PATH.write_text(
        json.dumps(dict(sorted(current.items())), indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(collector.parity_observed)} tool(s) to {OBSERVED_PATH}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
