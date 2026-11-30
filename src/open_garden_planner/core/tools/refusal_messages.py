"""The status text a GUI tool shows for an operation's refusal code (package-2 review).

Every canvas tool that runs an operation (``fillet_corner``, ``offset_object``, the mirror
body, the array bodies, ...) catches its ``OperationRefused`` and shows a translated
sentence chosen by the refusal's ``code``. Before this module each tool guessed: an
unknown code fell through to one fixed sentence ("a constraint is attached", "the result
is empty") that was often wrong.

Each tool builds an EXHAUSTIVE ``code -> text`` map: :func:`common_messages` for the codes
every id-resolving operation shares, plus its own. The operation module declares the codes
it can raise (``cad_edits.FILLET_CODES``, ``editing.MIRROR_CODES``, ...), and
``tests/unit/test_gui_refusal_messages.py`` fails when a declared code has no text, or when
an operation raises a literal code it does not declare. :func:`message_for` still never
raises in a Qt slot: an unmapped code is logged and shown as a generic sentence.

A ``ValueError`` without a code (a bad number from ``core.agent.cad_edits``) is the code
:data:`NO_CODE`.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from PyQt6.QtCore import QCoreApplication

logger = logging.getLogger(__name__)

#: The code of a refusal that carries none (a plain ``ValueError``).
NO_CODE = "invalid_value"

_CONTEXT = "OperationRefusal"


def _t(text: str) -> str:
    return QCoreApplication.translate(_CONTEXT, text)


def refusal_code(error: BaseException) -> str:
    """The refusal's ``code``, or :data:`NO_CODE` for an exception without one."""
    code = getattr(error, "code", None)
    return code if isinstance(code, str) and code else NO_CODE


def common_messages() -> dict[str, str]:
    """Texts for the codes ``resolve_item`` and the constraint preflight raise, and for a
    refusal without a code."""
    gone = _t("The object is no longer in the plan")
    return {
        "invalid_id": gone,
        "unknown_object": gone,
        "group_member": _t("The object is inside a group; edit the group or ungroup it first"),
        "journal_pin": _t("A journal pin cannot be edited with this tool"),
        "locked_layer": _t("The object is on a locked layer; unlock the layer first"),
        "constrained": _t(
            "The object has geometric constraints; remove them (or unlock its position) first"
        ),
        NO_CODE: _t("The value is out of range"),
    }


def message_for(messages: Mapping[str, str], error: BaseException) -> str:
    """The text ``messages`` holds for ``error``'s code; never raises.

    An unmapped code is a bug the coverage test catches; at run time it is logged and a
    generic sentence is shown instead of a wrong one.
    """
    code = refusal_code(error)
    text = messages.get(code)
    if text is None:
        logger.warning("No GUI text for the refusal code %r: %s", code, error)
        return _t("The action was refused and nothing changed")
    return text
