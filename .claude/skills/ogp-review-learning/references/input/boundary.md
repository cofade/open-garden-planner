+++
id = "boundary"
title = "Exercise the whole input boundary"
topic = "input"
roles = ["senior","author"]
paths = ["**/*import*.py","**/*symbol*.py","**/*loader*.py","**/*parser*.py","**/*validat*.py","**/config/*.py","scripts/review_*.py"]
trigger = "File ingestion, parsing, conversion or validation"
source = "Historical PR #236; https://github.com/cofade/open-garden-planner/pull/1325; https://github.com/cofade/open-garden-planner/pull/1338"
related = "docs/11-risks-and-technical-debt/pitfalls/08-agent-api-security.md"
+++

## Mechanism

Catching one exception type, validating only one entry point, or comparing unset/empty binding values for equality leaves adjacent fields, malformed values, orphaned secrets and alternate callers exposed.

## Check

Feed missing keys, empty or unset pairs, wrong types, invalid enum/numeric ranges, mismatched CLI flags, locked stores and nested malformed values through every validation, lookup and parsing entry point. Check sibling formats and state after refusal.

- Prefix an otherwise valid legacy report with redundant prose and require preflight to return a local formatting correction without creating a review round; advance master after the report base and require publication to reject the stale base before any archive or comment write.
- Publish decision and carry events through both protocols with missing model, harness, base, round/attempt, scope, catalogue or evidence references and require refusal before any write; keep v1 replay permissive.
- Put the remaining required `##` headings and Review result inside a fenced block in an otherwise valid legacy report and require direct validation and both publication routes to refuse it; require open findings without specific impact or action to be refused by legacy publication too.

## Expected

Controlled refusal or safe empty result at every boundary entry point with no partial state, unbound secret reuse, silent pass-through or hidden unrelated failures.

Presentation errors and stale Git metadata are refused at the correct boundary before any archive or comment write.

Every new-event schema and presentation variant is refused at the correct boundary before any archive or comment write, while historical replay remains permissive.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350
