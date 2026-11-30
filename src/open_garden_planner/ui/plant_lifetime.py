"""One undoable write path for plant instance lifetime dates."""

from typing import Any


def change_lifetime_date(item: Any, field: str, value: str | None) -> bool:
    """One date edit = one command. Reject inverted intervals before mutation.

    The command and its checks come from
    ``object_property_apply.lifetime_date_command`` (#816); a refusal is a
    ``ValueError`` (``PropertyRefused``) whose message says what to send instead.
    """
    from open_garden_planner.ui.object_property_apply import lifetime_date_command

    command = lifetime_date_command(item, field, value)
    if command is None:
        return False
    scene = item.scene()
    manager = getattr(scene, "_command_manager", None)
    if manager is None:
        return False
    manager.execute(command)
    return True
