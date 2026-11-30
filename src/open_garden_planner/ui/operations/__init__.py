"""The bodies of the app's operations, one module per domain (#813, ADR-084).

Each module declares its operations with ``core.operations.operation``; importing
the module registers them in ``core.operations.OPERATIONS``. ``app/agent_host.py``
imports every module here with a plain ``import`` (so PyInstaller bundles them and
the dispatcher finds every operation); GUI code imports the module it calls.

This ``__init__`` imports nothing on purpose: a GUI module that calls one operation
(``ui/canvas/canvas_view.py`` deletes through ``objects``) must not load every other
domain, and an eager import here would make that a cycle.

Rules for every body (the ``ogp-agent-parity`` skill has the full runbook):

* signature ``fn(ctx: OpContext, *, <params>) -> dict``; ids and values in, a plain
  ``dict`` out;
* exactly one undo step (one command, or one ``CompoundCommand``), or none for an
  operation declared ``not_undoable``;
* validate everything before changing anything, refuse with ``OperationRefused`` (or
  ``ValueError``) and leave the plan and the undo stack untouched;
* never read the selection, never open a window (no ``QMessageBox``, no ``.exec()``);
* import nothing from ``agent_api`` or ``app`` at any scope
  (``tests/unit/test_ui_operations_contract.py``).
"""
