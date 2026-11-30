"""The vertex ceiling of one polygon, Qt-free so the agent's tool texts can quote it.

``ui.canvas.items.polygon_item`` re-exports it (the loader, the split and the boolean
operations import it from there), and the ``split_objects`` / ``boolean_objects`` tool
descriptions are generated from it, so a refusal and a description cannot name two
different limits (package-2 review: a description claimed 1000).
"""

from __future__ import annotations

#: Hard ceiling at load for untrusted plan files (issue #472): a polygon above this is
#: refused rather than built, so a crafted ``.ogp`` cannot stall the loader or exhaust
#: memory. At this ceiling the degraded 2D outline is measured at ~69 ms, not minutes,
#: and no legible garden outline comes near it. A split piece or a boolean result above
#: it is refused for the same reason (it would be dropped on reopen).
MAX_POLYGON_VERTICES = 16_384
