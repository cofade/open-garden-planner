"""``import open_garden_planner.agent_api`` keeps master's submodule attributes (#813).

The #813 move put ``schema`` and ``mapping`` under ``core/agent/`` and left a shim
behind; ``agent_api.schema`` must still resolve after the package import alone, as it
did before. A fresh interpreter, because another test's import of the shim would set
the attribute in this process and hide a regression.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import open_garden_planner

SRC = Path(open_garden_planner.__file__).resolve().parents[1]

#: Measured on master before the move: the module attributes the package import set.
MASTER_ATTRIBUTES = {"bridge", "diagnostics", "mapping", "providers", "schema"}

PROBE = """
import sys, types
sys.path.insert(0, sys.argv[1])
import open_garden_planner.agent_api as package
from open_garden_planner.core.agent import mapping, schema
names = {n for n, v in vars(package).items() if isinstance(v, types.ModuleType)}
print(",".join(sorted(names)))
print(package.schema is schema, package.mapping is mapping)
"""


def test_the_package_import_binds_masters_submodule_attributes() -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(SRC)],
        capture_output=True, text=True, check=True, timeout=120,
    )
    names_line, identity_line = result.stdout.strip().splitlines()[-2:]
    assert set(names_line.split(",")) >= MASTER_ATTRIBUTES
    assert identity_line == "True True"
