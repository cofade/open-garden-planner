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

## Check

In an isolated fixture reintroduce the defect in each affected branch. Check actual fixture dispatch and measurement frame. Include a passing control.

## Expected

Every faulty variant fails for the intended reason and the valid control passes.
