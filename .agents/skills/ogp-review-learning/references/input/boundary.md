+++
id = "boundary"
title = "Exercise the whole input boundary"
topic = "input"
roles = ["senior","author"]
paths = ["**/*import*.py","**/*symbol*.py","**/*loader*.py","**/*parser*.py","**/*validat*.py","scripts/review_*.py"]
trigger = "File ingestion, parsing, conversion or validation"
source = "Historical PR #236; https://github.com/cofade/open-garden-planner/pull/1325"
related = "docs/11-risks-and-technical-debt/pitfalls/08-agent-api-security.md"
+++

## Mechanism

Catching one exception type or validating only one entry point leaves adjacent fields, malformed values and alternate callers exposed.

## Check

Feed missing keys, wrong types, invalid enum/numeric ranges, mismatched CLI flags and nested malformed values through every validation and parsing entry point. Check sibling formats and state after refusal.

## Expected

Controlled refusal at every boundary entry point with no partial state, silent pass-through or hidden unrelated failures.
