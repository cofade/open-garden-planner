## Problem and resulting behaviour

<!-- Describe the concrete problem and what this change makes possible or corrects. -->

## Related issues

<!-- Use closing keywords only when this PR delivers all acceptance criteria.
For wiki publication work, reference the issue and close it after publication. -->

## Validation

<!-- Record checks actually run, results, and any unmet gates.
Start as a draft before review. Record complete verdicts in individual PR comments per ogp-review-learning. Use "not applicable" with a reason where appropriate. -->

<!-- For each review round: round number, reviewed SHA, P0/P1/P2 findings,
verified fixes/refutations, and the clean re-review SHA. Record design review separately.
For a multi-issue PR, give evidence against each issue's acceptance items. -->

## Scope and review units

<!-- If >30 production files, >1000 non-generated changed lines, new public APIs,
or multiple subsystems: obtain design-stage review before implementation; identify
semantic review slices and dependency order. These are review prompts, not approval
thresholds. Separate generated assets/catalogs from behavioral patches when practical.
Split independent changes into PRs based on master. Do not stack on a disposable base.
When dependencies require a combined PR, explain why and list per-slice evidence. -->

## Documentation and translations

- [ ] Agent parity: a new user action has its operation, its MCP tool and its parity scenario (`tests/parity/scenarios/`), and `scripts/check_agent_parity.py` passes with no baseline number raised; or not applicable.

<!-- For wrapped UI or locale changes, run scripts/update_translations.py, complete every registered target locale, compile, and pass scripts/check_translations.py. Equal counts alone do not prove coverage. -->

<!-- Identify updated docs/wiki sources. For application strings, record translation checks.
Use "not applicable" with a reason if this change adds no display strings. -->

<!-- Documentation lifecycle: root instructions are rules + current handoff; the roadmap is
current work + a compact completed index. If this PR adds shipped-work narrative to either,
explain why it cannot live in the release/ADR/issue. The default is no. -->

## Manual review checklist

<!-- Provide concrete actions and expected results for the owner.
Keep this PR draft until owner testing or documentation review passes. -->

- [ ] Owner review passed.
- [ ] Required checks passed on the current head.
- [ ] Review evidence verified for the current head with no outstanding P0/P1. Keep unmet gates in draft.

<!-- Remove credentials, personal data, and write-enabled Agent API URLs from all attachments. -->
