# Case study: an ungrouped member was freed with the dropped command (#1095)

**Symptom.** `test_group_rotation.py::test_ungrouping_a_loaded_nested_group_survives_save_and_reload`
failed once on one xdist worker: after the outer `UngroupCommand(...).execute()`, the
loaded scene had two rectangles instead of three. The peer rectangle at (640, 40) was
gone. Locally and on rerun the test passed.

**Wrong theories.**

1. *A pose or bake error in the ungroup (#1032).* The surviving centres were exact; a
   missing item is not a moved item.
2. *Worker cross-talk (shared settings or a scene shared between tests).* No shared
   state; the loss reproduced in a single process once the collection was forced.
3. *The loader dropped the peer.* The peer was present right after the load and right
   after `execute()`; it went missing only later.

**Key evidence.** `sip.ispyowned(member)` after the ungroup was `True` for every
member that went back to the top level: PyQt6's `removeFromGroup` binding
(`/GetWrapper/` with `%MethodCode`, `PyQt6/bindings/QtWidgets/qgraphicsitem.sip`) calls
`sipTransferBack` when the group has no parent item. With `gc.disable()`, the outer
ungroup, `del cmd` and `gc.collect()`, the centres went from `[70.1, 229.9, 640.0]` to
`[70.1, 229.9]`. A probe on a plain `QGraphicsRectItem` subclass compared the fixes:
nothing, the item leaves the scene; `sip.transferto(item, None)`, the item stays but the
scene returns a bare `QGraphicsRectItem` (the Python wrapper and its attributes are
gone); `sip.transferto(item, scene)` or a fresh `addItem`, the item stays with its own
wrapper. A member removed into an enclosing group stayed C++-owned.

**Root cause.** After an ungroup (or a group undo) the member's C++ item lived only while
a Python reference did. The test dropped the command, and the next cyclic collection,
whose timing depends on the worker's allocation history, deleted the peer. The first
diagnosis said "no user flow" was affected because the undo stack holds the command; the
senior review refuted it: items loaded from a file have no create command, so Group,
Undo and any new action (which clears the redo stack) dropped the only reference, and
the next save wrote the plan without those items.

**Fix.** `GroupItem.removeFromGroup` hands a Python-owned member to its scene
(`sip.transferto(item, item.scene())`), as `addItem` does (PF-PER-31). Pinned by
`tests/integration/test_group_member_ownership.py`, which drops every command and local
reference, forces `gc.collect()` and requires every member back with its centre, its
Python type and `sip.ispyowned(...) is False`; one case runs the user flow (load, group
through the canvas, undo, a new command, save, reload). Every case fails without the fix.

**Lesson.** When a scene item vanishes intermittently, ask who OWNS it before asking who
moved it: print `sip.ispyowned(item)` after each PyQt call that changes its parent, then
make the loss deterministic with `gc.disable()`, `del` of the holder and `gc.collect()`.
Test a candidate ownership fix on a Python subclass: `transferto(item, None)` passes a
"still in the scene" check and still loses the object. And before writing "no user flow
is affected", walk the undo and redo stacks: a discarded redo entry is a dropped reference.
