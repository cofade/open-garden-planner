+++
id = "choices"
title = "Mutate choices behind a live selection"
topic = "qt"
roles = ["senior","author"]
paths = ["**/ui/panels/**","**/*layer*.py"]
trigger = "Incremental refresh or cached options"
source = "Issue #206, PR #222"
related = "docs/11-risks-and-technical-debt/pitfalls/04-ui-panels-dialogs.md"
+++

## Mechanism

Index and selected object may stay constant while their model changes.

## Check

Keep the selection and rename, add and remove another layer. Reopen the dropdown and exercise undo.

## Expected

All labels and identities match the model with no unintended edits.
