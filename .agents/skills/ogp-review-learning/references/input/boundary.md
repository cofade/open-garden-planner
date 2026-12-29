+++
id = "boundary"
title = "Exercise the whole input boundary"
topic = "input"
roles = ["senior","author"]
paths = ["**/*import*.py","**/*symbol*.py","**/*loader*.py"]
trigger = "File ingestion, parsing, conversion or validation"
source = "Historical PR #236"
related = "docs/11-risks-and-technical-debt/pitfalls/08-agent-api-security.md"
+++

## Mechanism

Catching one exception type leaves adjacent conversion failures exposed.

## Check

Feed wrong types, invalid numeric ranges and nested malformed values through the real caller. Check sibling formats and state after refusal.

## Expected

Controlled refusal at the boundary with no partial state or hidden unrelated failures.
