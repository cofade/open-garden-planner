"""One undoable write path for plant instance lifetime dates."""

from typing import Any


def change_lifetime_date(item: Any, field: str, value: str | None) -> bool:
    """One date edit = one undo step: the agent's ``set_plant_details`` (#816, #826).

    The command and its checks come from ``object_property_apply.lifetime_date_command``
    through the operation; a refusal (an inverted interval, a date out of the plan's
    range) is a ``ValueError`` (``PropertyRefused``) whose message says what to send
    instead, raised before anything changes. Returns ``False`` when nothing changed.
    """
    from open_garden_planner.ui.operations.properties import edit_plant_details

    return edit_plant_details(None, item, {field: value})
