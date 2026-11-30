"""Moved to :mod:`open_garden_planner.core.agent.history` (#813).

``ui/operations`` needs this module, and ``ui`` may not import ``agent_api``, so it
lives below both. This old path stays an alias of the SAME module object (it replaces
itself in ``sys.modules``), so existing imports, ``monkeypatch`` targets and class
identity are unchanged. New code imports the new path.
"""

import sys
from typing import TYPE_CHECKING

from open_garden_planner.core.agent import history as _moved

if TYPE_CHECKING:
    from open_garden_planner.core.agent.history import *  # noqa: F403

sys.modules[__name__] = _moved
