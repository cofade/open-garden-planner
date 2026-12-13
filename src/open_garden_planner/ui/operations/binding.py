"""Declare what a GUI entry point does: gate G7 of agent parity (#815, ADR-084).

A menu entry, a button, a widget connection, a key test or a widget event override is
built through one of four helpers, and each states exactly one of:

* ``op="<name>"``: the operation it triggers (``core.operations.OPERATIONS``), so the
  same action is reachable by an agent through that operation's MCP tool; or
* ``view_only="<reason>"``: why it changes no data (zoom, an overlay, the 3D camera,
  opening a window whose writes are declared or counted at its own controls: the
  Preferences entry opens a dialog whose Save is a counted write; arming a tool, only
  when the tool does not prompt on activation).

``scripts/agent_parity_gui_sources.py`` reads every declaration from the source
without running it, so both values must be string literals. Sites that do not go
through these helpers are counted against a shrink-only baseline (the ``g7``
section of ``quality/agent-parity-baseline.json``). The declaration is forced, not
proven: the gate makes forgetting impossible, it cannot check that the words are true.

An ``op=`` name is checked against the registry by a test
(``tests/unit/test_agent_parity.py``), not here at run time: the helpers only
refuse a malformed declaration, so a production menu never fails to build over a
registry lookup.

The text an action shows is translated at the call site (``self.tr(...)`` keeps the
caller's translation context); these helpers never translate.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, Qt, pyqtBoundSignal
from PyQt6.QtGui import QAction, QKeySequence

#: The dynamic property a declared ``QAction`` carries its operation name in.
OP_PROPERTY = "ogp_operation"
#: The dynamic property a declared ``QAction`` carries its view-only reason in.
VIEW_ONLY_PROPERTY = "ogp_view_only"


def check_declaration(op: str | None, view_only: str | None) -> None:
    """Refuse anything but exactly one of an operation name or a non-empty reason.

    Raises:
        TypeError: both or neither were given.
        ValueError: ``op`` is not an identifier, or ``view_only`` is blank.
    """
    if (op is None) == (view_only is None):
        raise TypeError(
            "Declare exactly one of op= (the operation this triggers) or view_only= "
            "(why it changes no data)."
        )
    if op is not None and (not isinstance(op, str) or not op.isidentifier()):
        raise ValueError(f"op={op!r} is not an operation name.")
    if view_only is not None and (not isinstance(view_only, str) or not view_only.strip()):
        raise ValueError("view_only= needs a reason: say why this changes no data.")


def bind_action(
    text: str,
    *,
    op: str | None = None,
    view_only: str | None = None,
    shortcut: str | QKeySequence | QKeySequence.StandardKey | None = None,
    parent: QObject | None = None,
    triggered: Callable[..., Any] | None = None,
) -> QAction:
    """A ``QAction`` that declares what it does.

    Args:
        text: The already translated text (``self.tr("&Save")`` at the call site).
        op: The operation the action triggers.
        view_only: Why the action changes no data.
        shortcut: A key sequence (``"Ctrl+N"``, a ``QKeySequence`` or a standard key).
        parent: The action's parent.
        triggered: Connected to the action's ``triggered`` signal, as
            ``action.triggered.connect(triggered)`` would.

    Returns:
        The action, carrying the declaration in :data:`OP_PROPERTY` or
        :data:`VIEW_ONLY_PROPERTY`.
    """
    check_declaration(op, view_only)
    action = QAction(text, parent)
    if op is not None:
        action.setProperty(OP_PROPERTY, op)
    else:
        action.setProperty(VIEW_ONLY_PROPERTY, view_only)
    if shortcut is not None:
        action.setShortcut(
            shortcut if isinstance(shortcut, QKeySequence) else QKeySequence(shortcut)
        )
    if triggered is not None:
        action.triggered.connect(triggered)
    return action


def bind_signal(
    signal: pyqtBoundSignal,
    slot: Callable[..., Any] | pyqtBoundSignal,
    *,
    op: str | None = None,
    view_only: str | None = None,
) -> None:
    """Connect a user-input ``signal`` (``button.clicked``) to ``slot``, declared.

    ``slot`` may be another signal (``button.clicked`` forwarded to a widget's own
    signal), exactly as ``signal.connect`` accepts one.
    """
    check_declaration(op, view_only)
    signal.connect(slot)


def declare_key(
    handler_name: str,
    key: Qt.Key,
    *,
    op: str | None = None,
    view_only: str | None = None,
) -> Qt.Key:
    """Declare a key a handler tests; returns ``key`` so the test can use it inline.

    Use it where a key handler is extended::

        if event.key() == declare_key("CanvasView.keyPressEvent", Qt.Key.Key_F,
                                      view_only="frames the selection"):

    Args:
        handler_name: The handler as ``Class.method`` (a key table outside a function:
            its variable name).
        key: The key tested.
        op: The operation the key triggers.
        view_only: Why the key changes no data.
    """
    check_declaration(op, view_only)
    if not handler_name:
        raise ValueError("declare_key needs the handler's name, as 'Class.method'.")
    return key


def declare_event(
    handler_name: str,
    *,
    op: str | None = None,
    view_only: str | None = None,
) -> None:
    """Declare a widget event override (gate G7, #1176 P1-11).

    G7 counts every override of ``mousePressEvent``, ``mouseReleaseEvent``,
    ``mouseDoubleClickEvent``, ``dropEvent`` and ``wheelEvent`` unless it is declared
    here. Call it as the first statement of the handler; it changes nothing at run time
    (the gate reads the declaration from the source without running it)::

        def wheelEvent(self, event):  # noqa: N802 (Qt's name)
            declare_event("CanvasView.wheelEvent",
                          view_only="zooms the view; no plan data changes")

    A handler that writes plan data must NOT be declared view-only: it stays counted as
    a baseline key until its write is routed through an operation (§8.9.23).

    Args:
        handler_name: The handler as ``Class.method``.
        op: The operation the handler's write path reaches.
        view_only: Why the handler changes no data.
    """
    check_declaration(op, view_only)
    if not handler_name or "." not in handler_name:
        raise ValueError("declare_event needs the handler's name, as 'Class.method'.")
