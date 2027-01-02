"""Detect whether a pull request changes visual (3D-rendered) paths (#1352, D4).

Used by the ``changes`` job of ``.github/workflows/ci.yml`` to decide whether
the Render 3D jobs run. Prints ``visual=true`` or ``visual=false`` and appends
the same line to ``GITHUB_OUTPUT``.

The detection reuses ``scripts/review_history.needs_visual``: a path matches
when it is a known visual path (scene3d, view3d, plant_forge, QML/shaders,
visual core modules, resources) or is in the static import closure of the 3D
builders. Dependency-file changes are visual unless they are a version-sync
only. Fail-closed: any error prints ``visual=true`` so the jobs run.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.review_history import needs_visual
from scripts.review_lessons import changed, commit, git


def main() -> int:
    base_ref = os.environ.get("GITHUB_BASE_REF", "master")
    try:
        base = commit(f"origin/{base_ref}")
        head = commit("HEAD")
        merge_base = git("merge-base", base, head).strip()
        paths = changed(merge_base, head)
        visual = needs_visual(paths, merge_base, head)
    except Exception as error:
        print(f"visual detection failed: {error!r}; running render jobs", file=sys.stderr)
        visual = True
    line = f"visual={'true' if visual else 'false'}"
    print(line)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
