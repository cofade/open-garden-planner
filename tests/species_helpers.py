"""Give a placed plant a species record the way the app does (#826 group B).

``apply_species_record`` is the operation every species assignment runs (Plants > Search
Plant Database, Load and Create Custom Plant, the agent's tool); a test that needs a plant
with a species runs it over the plant's own context. The removed module helper
``apply_species_to_item`` was this, plus a confirm callback that answered
``apply_database_size``.
"""

from __future__ import annotations

from typing import Any


def assign_species(
    item: Any,
    record: dict[str, Any],
    *,
    apply_database_size: bool = True,
    allow_constrained: bool = False,
    allow_group_member: bool = False,
) -> None:
    """Run ``apply_species_record`` for ``item`` (in a plan's scene) with ``record``.

    ``allow_constrained``/``allow_group_member`` are the GUI-only reach Plant Details
    has; the agent's tool never passes them.
    """
    from open_garden_planner.ui.operations.context import item_context
    from open_garden_planner.ui.operations.network import apply_species_record

    context = item_context(None, item)
    assert context is not None, "the plant must be in a plan's scene"
    apply_species_record(
        context,
        item_id=str(item.item_id),
        species=dict(record),
        apply_database_size=apply_database_size,
        allow_constrained=allow_constrained,
        allow_group_member=allow_group_member,
    )
