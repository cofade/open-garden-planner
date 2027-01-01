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

## Expected

Every faulty variant fails for the intended reason and the valid control passes.

Every AST-visible watched spelling survives prefiltering, and each planted census violation is reported for the intended reason while valid controls pass.

Evidence: https://github.com/cofade/open-garden-planner/pull/1343
