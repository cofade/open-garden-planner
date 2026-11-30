"""The matching rules of Find & Replace, in one place (#832).

The panel (which searches live scene items) and the agent's ``find_objects`` (which searches
the plan snapshot) must agree on what "name contains", "type" and "species contains" mean, so
both call these predicates. Nothing here reads a scene.
"""

from __future__ import annotations

from typing import Any


def name_matches(name: str | None, needle: str | None) -> bool:
    """Case-insensitive substring of the object's name; an empty needle matches everything."""
    needle = (needle or "").strip().lower()
    return not needle or needle in (name or "").lower()


def type_matches(object_type_name: str | None, wanted: str | None) -> bool:
    """Exact ``ObjectType`` name (``"RAISED_BED"``); no wanted type matches everything."""
    return not wanted or (object_type_name or "") == wanted


def species_text(metadata: Any) -> str:
    """The text species search reads: ``plant_species["common_name"]``, or the value itself
    when the species is stored as plain text; empty when there is none."""
    species = metadata.get("plant_species") if isinstance(metadata, dict) else None
    if isinstance(species, dict):
        return str(species.get("common_name") or "")
    if isinstance(species, str):
        return species
    return ""


def species_matches(metadata: Any, needle: str | None) -> bool:
    """Case-insensitive substring of the species text; an empty needle matches everything."""
    needle = (needle or "").strip().lower()
    return not needle or needle in species_text(metadata).lower()
