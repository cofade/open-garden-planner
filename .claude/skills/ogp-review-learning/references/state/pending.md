+++
id = "pending"
title = "Interrupt a pending edit"
topic = "state"
roles = ["senior","author"]
paths = ["**/ui/panels/**","**/ui/dialogs/**"]
trigger = "Debounce, focus, selection or form rebuild"
source = "Issue #210, PR #214"
related = "tests/integration/test_properties_text_edit_undo.py"
+++

## Mechanism

A rebuild can destroy a timer before it records the edit.

## Check

Type several characters and switch selection before timeout. Undo once, redo and compare with ordinary focus loss.

## Expected

One complete edit survives the rebuild and belongs to the original object.
