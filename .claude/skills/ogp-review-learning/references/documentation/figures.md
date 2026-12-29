+++
id = "figures"
title = "Reproduce numerical claims"
topic = "documentation"
roles = ["senior","author"]
paths = ["docs/**","README.md","**/SKILL.md"]
trigger = "Measured totals, ratios or comparison claims"
source = "Seven rounds documented in the regression suite"
related = "tests/unit/test_retracted_figures.py"
+++

## Mechanism

A blacklist of retired figures accepts fresh errors.

## Check

Trace units, denominator and direction to the harness. Recompute the claim and try a fresh wrong figure of the same form against its guard.

## Expected

Reported numbers agree with the source. Automated checks reject previously unseen wrong values in supported forms.
