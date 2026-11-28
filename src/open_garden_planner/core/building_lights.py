"""A building's "windows lit at night" as additive item metadata (#806).

One optional key on a ``HOUSE``, ``GARAGE_SHED`` or ``TOOL_SHED`` item's
``metadata``, set from the Properties panel (one ``ChangePropertyCommand``) and
read by the 3D snapshot:

- ``windows_lit_at_night`` — ``True``: the building's windows glow warm in the 3D
  view at night, when the garden lights come on. Absent (the default): they stay
  dark glass. The plan says nothing about who is home, so nothing is invented: a
  user who wants the warm night picture switches it on for their house.

Additive, like ``core/roof_style``'s keys (ADR-037, ADR-065): old app versions
ignore it, old plans load without it (off), and the ``.ogp`` ``FILE_VERSION``
stays. Only ``True`` is stored; switching it off REMOVES the key, so a plan that
never used the switch is byte-for-byte what it was, and its 3D records (and their
digests) are unchanged.

Qt-free and standard library only: the snapshot, the builders' tests and the
Properties panel read the same rule. Any stored value but the boolean ``True`` —
a hand-edited ``"yes"``, ``1`` — reads as off: a hand-edited plan never fails.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

__all__ = ["WINDOWS_LIT_KEY", "windows_lit"]

WINDOWS_LIT_KEY: Final = "windows_lit_at_night"


def windows_lit(metadata: object) -> bool:
    """Whether an item's ``metadata`` asks for its windows lit at night."""
    return isinstance(metadata, Mapping) and metadata.get(WINDOWS_LIT_KEY) is True
