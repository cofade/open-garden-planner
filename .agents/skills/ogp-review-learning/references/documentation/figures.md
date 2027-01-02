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

- Replay a sanitized history containing resolved and reintroduced findings after clean, compute distinct disposition and late-head counts independently, and plant a fresh wrong total in each supported output form.
- Compare review, CI and owner-handoff interval outputs with independently calculated timestamp unions and explicit unavailable cases.
- Render compact Markdown to visible text before comparing visible characters, report CI intervals per workflow with frozen self-tests separate from regular CI, and include the CI block in human-readable --ci output; plant a frozen-only first-attempt run and a Markdown-link fixture.
- Replay an invalid v1 event that still carries a legacy verdict field and require zero valid-clean, first-clean, last-clean and simulated-verdict counts for that event.
- Render entities, reference-style links and nested-destination links before comparing visible characters; plant a wrong visible total in both human and machine outputs.
- Compare visible totals with an independently rendered oracle for literal markup in code spans, shortcut reference links, numeric entities and nested destinations; never call the production renderer as its own control.
- Replay historical formatting failures with no format_retries field and require an explicit unavailable value rather than zero; plant a fresh wrong retry total in both human and machine outputs.
- Render numeric entities that produce Markdown punctuation (the decimal and hexadecimal forms of the hash and asterisk characters) with an independent renderer and require the literal punctuation to survive visible counting; remove tautological assertions and plant a wrong visible total that makes the test fail.
- Compare visible totals with an independent CommonMark rendering oracle for literal `#`, `>`, `*`, `_` and `~` outside markup, malformed decimal and hexadecimal numeric entities, and out-of-range code points; require the specified literal or replacement text rather than an exception, with valid controls in human and machine outputs.

## Expected

Reported numbers agree with the source. Automated checks reject previously unseen wrong values in supported forms.

The summary matches the independent counts and rejects the planted wrong values; unavailable intervals remain explicit rather than inferred from publication timestamps.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Visible sizes exclude markup and metadata, regular CI and frozen intervals are not mixed, and human and machine summaries report the same CI evidence.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Only implementation and finalization events contribute verdict metrics, and visible sizes match rendered supported Markdown rather than regex approximations.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Visible sizes match independent rendering and missing retry data remains unavailable instead of being reported as a measured zero.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Entity decoding cannot turn literal visible punctuation into markup, and the independent oracle has a demonstrated failing wrong-total control.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350

Visible sizes preserve literal punctuation and malformed numeric references cannot abort summary; every planted wrong total fails in both output forms.

Evidence: https://github.com/cofade/open-garden-planner/pull/1350
