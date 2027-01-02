+++
id = "sensitivity"
title = "Show that a guard can fail"
topic = "tests"
roles = ["senior","author"]
paths = ["tests/**","scripts/*check*.py","scripts/*verify*.py"]
trigger = "Regression test, validator, rendering comparison or negative assertion"
source = "Historical PR #507"
related = "scripts/verify_lod_removal_mutations.py"
+++

## Mechanism

A green test may measure the wrong region, bypass the branch or reuse the faulty oracle.

Raw-source substring prefilters can discard modules whose parsed string constants still contain a watched identifier, because Python folds adjacent string literals and decodes escapes before AST inspection.

## Check

In an isolated fixture reintroduce the defect in each affected branch. Check actual fixture dispatch and measurement frame. Include a passing control.

For every text-prefiltered AST guard, plant watched spellings split at several adjacent-literal boundaries and with escaped characters; assert both that the AST helper reports the spelling and that the prefilter retains the module. Include a passing unsplit control and a faulty escaping lookup that must be reported by the census.

- Build a valid frozen executable at head A, advance to head B without rebuilding, and require handoff to refuse the A binary; include a freshly built B control.
- Append a v2 archive row without its comment on a v1-only draft, then require summary and verify-pr to fail closed; retry the exact canonical report as the passing recovery control.
- Resolve a P0 before a clean head, reintroduce it on a later head, and require exactly one late.changed_head count; include a same-head discovery control.
- Invoke the frozen self-test through the canonical Start-Process -Wait -PassThru path and assert no inherited stdout handle; include an inherited-handle faulty control.
- After a blocked or invalid assessment, require scope to start at the last clean head or the full applicable base, never at the blocked head; include a cumulative two-push control.
- Publish a finalization on a changed head without same-head clean implementation through both legacy and compact routes and require both to refuse it; include a valid same-head control.
- Prefix an otherwise valid report with an extra level-two heading and prose before ## Requirements coverage; require validate-round and legacy publication to return a local formatting correction, while replay still accepts the historical plain-prose preamble.
- Replay a v1 bypass finalization on head B after implementation only on head A, then require both publication routes to refuse another finalization on B unless same-head implementation or verified carry exists; keep replay itself permissive.
- After a clean implementation on head H, record a changes assessment on the same H and require both finalization routes to refuse until a new clean implementation or verified carry exists; repeat with the approved implementation base different from the latest event base.
- Keep head and base unchanged while changing the linked requirements and require scope to escalate instead of reporting verified reuse; include an unchanged-requirements control.
- Change linked requirements after a clean implementation and require both finalization routes plus verify-pr/handoff/confirm to refuse until a new review covers the changed requirements; include an unchanged-requirements control.
- Replay a historical bypass finalization and require verify-pr/handoff/confirm and final_coverage to refuse it while history replay remains readable.
- For every OPEN status and publication route, plant multiword generic impact/action text and require refusal while a specific control passes.
- Change requirements between preflight and publish and require the old canonical report to be refused; replay a finalization with missing or mismatched requirements and require anchor preservation to fail.
- Publish legacy non-assessment events with stale event base and current CLI base and require refusal before comment creation.
- Plant literal punctuation and malformed or out-of-range numeric entities in an ordinary PR comment and require visible_text and summary to preserve the specified text without throwing; include valid entity and markup controls and demonstrate a wrong visible total in human and machine outputs.
- Compare visible totals with the independent HTMLParser extraction oracle for raw HTML images using double-quoted, single-quoted and unquoted alt attributes, and for ordinary elements whose quoted attributes contain `>`; require alt text exactly once, no attribute fragments and valid Markdown/code-span controls, with a planted wrong total in human and machine outputs.

## Expected

Every faulty variant fails for the intended reason and the valid control passes.

Every AST-visible watched spelling survives prefiltering, and each planted census violation is reported for the intended reason while valid controls pass.

Evidence: https://github.com/cofade/open-garden-planner/pull/1343

Every stale or incomplete candidate fails for the stated reason, exact retry recovers once, and each later P0/P1 is counted once by head relationship.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

The canonical frozen condition is exercised, blocked history cannot narrow review scope, and both publication protocols enforce the same finalization prerequisite.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Every new-publication preamble variant is refused without creating a round, and coverage provenance cannot be laundered through a prior finalization.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Finalization requires current clean implementation/carry provenance with its own base, and scope reuse requires unchanged requirements as well as unchanged Git identity.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Changed requirements and historical bypass evidence cannot launder readiness; only replay remains permissive.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Multiword generic placeholders, preflight/publish requirements changes, mismatched finalization anchors and contradictory legacy event/CLI bases each fail for the intended reason while their valid controls pass.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Every faulty rendering variant fails for the intended reason while valid controls pass and summary remains readable.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Every valid raw-HTML quoting and attribute-boundary variant matches the independent visible-text oracle, and each planted wrong total fails for the intended reason while valid controls pass.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350
