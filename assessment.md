## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the complete supplied export build/proof/1345.json; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the complete supplied export build/proof/1347.json; comments array empty.
- PR #1350 "chore(review): archive concise verdicts and finalize the candidate before owner testing" — author's claims and owner decisions D1/D8 — read through build/proof/pr.json.
- Requirements and review rules — .claude/agents/senior-reviewer.md, AGENTS.md and .agents/skills/ogp-review-learning/SKILL.md read completely; build/proof/suggest.json and all four suggested references read; every behavioral-index trigger scanned.
- Implementation — build/proof/diff.txt, current review scripts, workflows and tests read before published history.
- Evidence — build/proof/checks.txt, ci-matrix-notes.md, retrieval.txt, replay-old.txt, adr094.md, v2-full9.out, v2-bandit-r6.out, v2-type-r6.json, v2-baseline9.out, freeze-receipt.json and v2-exercise-r5.out inspected as evidence, not personally executed.
- Published history — build/proof/history.json read only after the independent assessment; all five rounds, compact verdicts, finding details, decisions and ordinary comments compared.

| Source | Requirement | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | not met | This round has open P0s SR-004, SR-011 and SR-014; no clean finalization may proceed. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | deferred | scripts/review_candidate.py:82-109,148-197 binds head and build identity. Owner testing is not yet due; D8 (issue #1352) waives a rebuild/manual app test only for this app-code-free delta. |
| #1345 | "Wait for all required CI checks and both frozen-executable checks on that head." | deferred | build/proof/checks.txt:1-27 honestly shows pending main CI. D1 (issue #1352) permits this parallel review and enforces green CI at finalization/verify-pr and merge; it is not counted as a round-6 defect. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | scripts/review_learning.py:715-740 revalidates rather than creating a review; test_compact_archive_recovery_and_candidate checks stable review counts. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | partly met | Changed head/build refusal and replacement implementation/finalization are pinned, but SR-011 lets changed requirements inherit an old assessment and SR-014 leaves a legacy publication escape. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | AGENTS.md:229-243 and .agents/skills/finalize-us/SKILL.md:27-65 retain owner authority; the current-PR D8 waiver is explicit rather than a general rule change. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | not met | The named files changed, but build/proof/adr094.md:263-324 falsely declares all eight round-5 findings closed while SR-004, SR-011 and SR-014 retain counterexamples. |
| #1347 §1 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | met | scripts/review_archive.py:107-127 and test_compact_large_history_format_and_privacy pin bounded clean output; raw and visible measures exist. |
| #1347 §1 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | not met | SR-004: scripts/review_lessons.py:80-88 accepts multiword generic impact/action text, so the observed-impact and actionable-step contract can still be violated without truncation. |
| #1347 §1 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact."<br>"Show the difference between a clean role verdict and overall merge readiness." | met | scripts/review_archive.py:107-127 stores full assessments on Git refs and emits compact comments saying role verdict and readiness are separate. |
| #1347 §2 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | build/proof/retrieval.txt:1-41 retrieves all 26 referenced objects from the canonical remote; privacy screening exists at scripts/review_archive.py:38-50. |
| #1347 §2 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | not met | New envelope checks exist, but SR-011 rebinds a prepared review to changed requirements and SR-014 lets legacy non-assessment records retain a stale event base. |
| #1347 §2 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | not met | Recovery, tamper and tail controls hold, but SR-014's legacy stale-event-base counterexample violates the explicit stale-base rejection contract. |
| #1347 §2 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | Mixed replay and ADR rollback remain; build/proof/replay-old.txt:4-5 records the pre-PR validator replaying the published v2 history with exit code 0. |
| #1347 §3 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication."<br>"Generate the canonical format or request a local correction. No fresh code review for presentation alone." | partly met | Exact headings and CommonMark fence handling are pinned, but SR-004 accepts semantically empty blocker text and SR-011 silently changes a prepared report's requirements binding. |
| #1347 §4 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | not met | SR-011: scripts/review_learning.py:241-266 and scripts/review_archive.py:90-92 can relabel an R1-preflighted clean assessment as R2 without a fresh assessment. |
| #1347 §4 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | partly met | Clean-anchor scope, carry and bypass-finalization refusal hold in the tested cases; SR-011 remains a changed-requirements route around direct evidence. |
| #1347 §5 | "Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | .github/workflows/ci.yml and context.yml separate code and metadata triggers; build/proof/ci-matrix-notes.md:1-28 records the live matrix and exact-head/stale-run behavior. |
| #1347 §5 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout." | met | scripts/check_pr_checks.py:24-83 fails closed on missing, pending, skipped, failed and ambiguous results; test_metadata_cannot_cancel_code_or_mask_required_checks and latest-attempt tests pin the negative cases. |
| #1347 §6 | "Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | build/proof/adr094.md:149-156 records the 6/3/1 audit and deterministic owners; no unrelated application fix appears in the diff. |
| #1347 §6 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | met | scripts/review_learning.py observations and test_reintroduced_metrics_and_unavailable_times cover the categories and late-head relations; invalid events no longer contribute verdict metrics. |
| #1347 §6 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | met | Per-workflow interval unions, explicit unavailable values and entity-aware visible counting are present; test_visible_text_code_spans_shortcuts_and_numeric_entities and test_visible_totals_match_independent_rendering_oracle pin the round-5 residuals. |
| #1347 §6 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | met | build/proof/v2-baseline9.out contains all five records, explicit format_retries_unavailable and #1343 final_coverage=false; simulated savings remain labelled and no historical clean result was synthesized. |
| #1347 §7 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | The version_sync branch of test_compact_archive_recovery_and_candidate and .agents/skills/finalize-us/SKILL.md:152-164 preserve independent reviews and the existing mechanical authorization. |
| #1347 acceptance | "- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | partly met | test_compact_archive_recovery_and_candidate covers the named state transitions and stable comment counts; the residual SR-011/SR-014 counterexamples mean the complete contract is not yet satisfied. |
| #1347 acceptance | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | Real v2 publication/history, fresh retrieval, independent original-validator replay and ADR transition/rollback exist. A genuine clean/finalization sample remains a future process outcome, not a synthesized or code-defect finding under SR-007. |
| PR #1350 | "No application behavior changes." | met | The base..head diff touches review tooling, tests, workflows, skills and documentation only; no src/, installer/, pyproject.toml or uv.lock input changed. |

Changes that no source asks for: none.

## Overall verdict
Not mergeable as-is. The exact round-5 compact stale-base case, CommonMark info-string fence case, numeric-entity ordering case, historical bypass-finalization readiness case and non-assessment envelope/round cases are fixed, and the round-1 through round-4 dispositions otherwise hold. Three P0 variants remain: SR-004 accepts multiword generic blocker text, SR-011 can rebind an old clean assessment to changed requirements, and SR-014 still trusts CLI base on the legacy non-assessment route. ADR-094 addendum 5's statement that all eight findings are closed is therefore incorrect. Current-head CI pending is not counted against this round under D1; captured local results show 35,270 passed, zero high-severity Bandit issues and no mypy regressions, all inspected rather than personally executed. No finalization or merge should occur until the three residuals are fixed and freshly reviewed.

## Things that are actually fine
- scripts/review_history.py:106-137 now enforces matching fence character, sufficient length, indentation and trailing-space rules; the info-string and mismatched-fence tests are genuine negative controls.
- Entity sequences are protected during markup stripping and decoded afterward; code-span content remains literal, and the independent visible-total test no longer contains the tautological assertion.
- History.verify and verify_implementation_anchor now require head, base and requirements provenance; the tested historical bypass finalization remains readable but cannot satisfy readiness.
- build/proof/retrieval.txt:41 reports all 26 objects retrievable, build/proof/replay-old.txt:4-5 records original-validator exit 0, and build/proof/v2-full9.out:71624 records 35,270 passed with 373 skipped and 9 expected failures. These are inspected results, not claimed executions.

## Concrete problems (ranked by severity)
### P0
- **SR-004 — scripts/review_lessons.py:80-88** — `specific()` requires five words before checking `GENERIC`, but every `GENERIC` entry has fewer than five words, so the generic-placeholder branch is unreachable. For example, impact `this is a major issue` and action `fix the bug as soon as possible` pass `specific()` and `distinct()` on direct, legacy and compact routes. **Impact:** a compact verdict can publish a blocker with neither a genuine observed impact nor an actionable next step, leaving the round-5 reporting defect only superficially fixed. **Action:** reject multiword generic stems and placeholders, add negative variants for open, partial and reintroduced findings on every route, and retain coordinator semantic review instead of claiming word count proves specificity.
- **SR-011 — scripts/review_learning.py:241-266, scripts/review_archive.py:90-92, scripts/review_history.py:523-531** — compact publication recomputes the current requirements digest and `prepare()` overwrites the digest already present in a canonical report without comparing them. A clean report prefighted under R1 can therefore be published under R2 after requirements change; replay then establishes an R2 anchor for work actually reviewed under R1. Finalization anchor preservation also compares only head and base, not the finalization event's requirements. **Impact:** changed requirements can inherit implementation and owner approval without the required fresh review. **Action:** treat prepared input as immutable and refuse any requirements mismatch instead of rebinding it; require head, base and requirements to match before preserving an anchor, with R1-preflight/R2-publish and unbound-finalization regression tests.
- **SR-014 — scripts/review_learning.py:691-709** — the legacy route calls `require_current_base(number, args.base, args.head)` at line 708 rather than using `data["base"]`. Design, invalid, decision and carry events do not pass assessment validation, so a stale event base accompanied by a current CLI base passes the guard and reaches `publish()`. **Impact:** stale-base evidence can still be published as current through the v1-transition comment route, despite the compact route now using the event base correctly. **Action:** validate the resolved event base for every event kind before any comment write and add legacy non-assessment stale-event-base/current-CLI-base negatives plus valid controls.

## Architectural smells
Provenance is still split across CLI arguments, prepared input, current remote metadata, anchor records and replay, so each route enforces a different subset of the same contract. The specificity check is a word list behind a word-count gate, while the ADR declares semantic closure; that is surface compliance rather than a trustworthy boundary. One shared publication-policy function and an immutable prepared-envelope comparison would remove these alternate-route escapes.

## What you'd do differently
Make compact publication compare an already prepared report's requirements, base, catalogue and round with current bindings and refuse every mismatch instead of silently rebinding it. Route legacy and compact writes through one event-base guard and preserve finalization anchors only when head, base and requirements all match. Replace the word-count specificity claim with explicit multiword-placeholder rejection plus coordinator semantic review, add the faulty variants on every route, then rerun the gates and obtain fresh implementation and finalization reviews.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "mistral-5-0-flash",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Senior implementation round 6 for PR #1350, base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head 8f0a655f3d6bc662834c2e361867a5a01b64e9fc. Read-only assessment of the complete cumulative tooling/workflow delta, all prior dispositions and supplied evidence; nonvisual, with no application-source or asset change. Direct file reads only: one read-only jq extraction was denied by approval policy and returned no evidence, so no shell command ran. No tests, builds, publication, delegation, edits or commits were performed; every gate result mentioned is inspected evidence, not personal execution.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced missing fields, multiword placeholders, prepared-requirements changes and stale event/CLI base combinations through scripts/review_lessons.py:80-88, scripts/review_archive.py:90-103 and scripts/review_learning.py:241-266,691-709. SR-004, SR-011 and SR-014 are static counterexamples; test_preflight_rejects_reordered_and_unactionable and test_publish_refuses_stale_base were inspected, not run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Inspected visible_text entity ordering, test_visible_text_code_spans_shortcuts_and_numeric_entities, test_visible_totals_match_independent_rendering_oracle and the complete build/proof/v2-baseline9.out. The baseline contains 40 simulated verdicts, explicit format_retries_unavailable and #1343 final_coverage=false; no numerical harness was personally run."
    },
    {
      "id": "release-version-claims",
      "status": "na",
      "evidence": "The complete diff changes no project version, release tag, shipped-version status or wiki release line and is not a release-close version sync. The suggested reference was read; the existing test_wiki_release_labels_match_the_project_version remains relevant only as context."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_outside_fences_commonmark_syntax, test_anchor_base_mismatch_and_same_head_changes_revoked, test_prepare_binds_envelope_and_refuses_missing_provenance, test_compact_publish_refuses_forged_round and test_metadata_cannot_cancel_code_or_mask_required_checks. SR-004, SR-011 and SR-014 supply faulty variants those guards do not catch; build/proof/v2-full9.out:71624 is inspected evidence only."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "The diff changes no commands.py, application.py or UI-panel signal subscription and no deduplication mechanism."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "No constraint solver, drag propagation, compound undo or carried-child implementation changed; the file was read only for the requested prior-lesson audit."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "No canvas, plant-species-assignment, geometry-apply, size, species or parent-pivot behavior changed."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "No UI-panel incremental refresh, cached option or layer-choice behavior changed."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "No debounce, focus, selection or form-rebuild behavior changed; review_history.selection is lesson selection, not a pending UI edit."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d, view3d, live geometry, mesh update or model-reuse source changed; workflow prose has no rendered-frame effect."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "No scene3d, view3d, shader, lighting or shadow implementation changed."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "No plant-forge or scene-builder repeated-element, needle, shoot or crown implementation changed."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "No canopy-fit, growth, seasonal-part or level-of-detail implementation changed."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "History rounds 1-5 tracked stale-build provenance. Current scripts/review_candidate.py:82-109,148-197 requires a clean exact head for freeze, binds head plus bundle digest and refuses stale receipts/builds at handoff and confirm; test_compact_archive_recovery_and_candidate contains negative and fresh controls.",
      "learning": "Resolved in current code; the existing stale-binary sensitivity check remains sufficient."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_archive.py:153-181 checks canonical fetch/push URLs and restores referenced head/base/from objects. test_detached_clone_restores_superseded_revision and test_wrong_push_remote were inspected; build/proof/retrieval.txt:41 reports all 26 referenced objects retrievable.",
      "learning": "Resolved in code and supplied retrieval evidence; digest equality is no longer substituted for repository identity or object availability."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_learning.py:213-237 loads and reconciles the archive before summary, history and verification; test_tail_blocks_first_migration requires summary, verify-pr, history, handoff and confirm to reject an unreconciled first tail.",
      "learning": "Resolved at the shared reader; an incomplete first v2 publication cannot be ignored in favor of older clean v1 evidence."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "The exact short placeholders from round 5 are now refused, but scripts/review_lessons.py:80-88 checks the five-word minimum before GENERIC, whose entries all contain fewer than five words. Multiword examples such as `this is a major issue` and `fix the bug as soon as possible` pass specific() and distinct() through the direct, legacy and compact calls. Related provenance residuals are SR-011 and SR-014.",
      "impact": "Materially incomplete blocker reports can still be published without a genuine observed impact and actionable next step, violating #1347 section 1.",
      "action": "Reject multiword generic placeholders and add semantic negative variants for every OPEN status on direct, legacy and compact routes, with specific valid controls and coordinator review for residual semantics.",
      "learning": "Partial: boundary uniformity and short-placeholder refusal hold, but the new helper still mistakes word count for semantic specificity. Improve input/boundary.md and its mutation matrix rather than adding a duplicate lesson."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Mirrored skills use ADR-094 scope and concise archived verdicts; docs/07-deployment-view/README.md and both workflows agree with the split inventory. test_workflow_inventory_and_scope_language and test_documented_ci_inventory_matches_workflow_keys remain present.",
      "learning": "Resolved for the reported CI inventory and review-scope drift; no additional narrative document is warranted."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Current observations filters verdict metrics to implementation/finalization, separates regular and frozen intervals, reports explicit retry availability and protects entities during markup stripping before decoding them. test_invalid_legacy_verdict_field_contributes_no_metrics, test_overlapping_run_intervals, test_visible_text_code_spans_shortcuts_and_numeric_entities, test_visible_totals_match_independent_rendering_oracle and test_format_retries_unavailable_not_false_zero cover the prior residuals; build/proof/v2-baseline9.out is regenerated with unavailable values.",
      "learning": "Resolved for the reported metric, entity-order, oracle and unavailable-data defects; the existing figures and sensitivity checks now have substantive negative controls."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The supplied pack contains the live CI matrix, complete five-PR baseline, original-validator exit 0, ten-lesson audit, 26-object fresh retrieval and captured gates. checks.txt honestly records pending current-head CI under D1; frozen smoke 124/self-test 0 on 6ee8692c is accepted for this app-code-free delta under D8. Genuine clean/finalization samples remain future process outcomes and post-merge ref retention remains the named ADR-094 addendum-2 follow-up, not a synthesized code defect.",
      "learning": "Resolved for this round's evidence gate under the recorded owner decisions; no not-yet-existing clean round is treated as an implementation defect or fabricated."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete current diff was inspected; the round-1 formatting-only hunks have not recurred, and remaining changes are functional, tests or required mirrored workflow documentation.",
      "learning": "Resolved as diff hygiene; no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:112-145 generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts with OGP_SELFTEST_LOG. test_exercise_uses_canonical_no_inherited_handle_launch and test_frozen_launch_handle_controls provide faulty and passing controls; build/proof/v2-exercise-r5.out records smoke 124 and self-test 0 on the receipt-bound build.",
      "learning": "Resolved in code and test design; the canonical no-inherited-handle condition is exercised rather than masked by a subprocess pipe."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_history.py:106-137 recognizes only valid fence openers/closers with matching character, sufficient length, at most three spaces and trailing spaces/tabs only. test_outside_fences_commonmark_syntax and test_fenced_headings_and_verdict_are_not_structure cover info-string, mismatched, shorter, indented and trailing-text variants while preserving replay tolerance.",
      "learning": "Resolved for the reported nonclosing-fence and fenced-structure variants; the existing input-boundary check now has parser-aware negative controls."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "The round-5 R1-implementation/R2-finalization refusal and post-approval digest checks now hold. A new variant remains: scripts/review_learning.py:241-266 recomputes requirements at publish and scripts/review_archive.py:90-92 overwrites the prepared report's old digest without comparison, so an R1-preflighted clean implementation can be published as R2. scripts/review_history.py:523-531 also preserves a finalization anchor using only head/base, not the finalization event's requirements.",
      "impact": "Changed requirements can inherit a clean implementation, finalization and subsequent owner approval even though the reviewer never assessed the changed requirements.",
      "action": "Refuse re-preparation when an existing prepared requirements digest differs from the current binding, require a fresh independent assessment, and compare requirements as well as head/base before preserving a finalization anchor; add R1-preflight/R2-publish and unbound/mismatched-finalization tests.",
      "learning": "Partial: the exact anchor-readiness cases are fixed, but mutable requirements can still be laundered through canonical re-preparation. Improve tests/sensitivity.md with the preflight/publish transition rather than creating a parallel scope mechanism."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:631-680 interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata and chronological sorting. test_history_full_interleaves_chronologically includes an ordinary owner comment between rounds; the supplied history export preserves that sequence.",
      "learning": "Resolved in current code; full history preserves one chronology and immutable event identity."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "History.record revokes anchors on new rounds, preserves only a same-head/base anchor confirmed by clean finalization, and History.verify requires that anchor in addition to coverage. test_anchor_base_mismatch_and_same_head_changes_revoked covers preservation and historical bypass refusal; test_finalization_anchor_cannot_be_laundered_legacy/compact cover both publication routes, and observations final_coverage requires an approved head.",
      "learning": "Resolved for the reported historical-bypass and same-head revocation cases; replay remains readable without satisfying readiness. Requirements-specific preservation residue is tracked in SR-011."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "Compact publication now calls require_current_base with data[\"base\"], and prepare overwrites non-assessment base from resolved bindings, closing the exact round-5 archive case. The legacy execute route at scripts/review_learning.py:691-709 still calls the guard with args.base at line 708; design/invalid/decision/carry events skip assessment validation, so stale event metadata with current CLI metadata can reach publish().",
      "impact": "Stale-base evidence can still be published as current through the legacy v1-transition comment route, violating the every-event-kind publication contract.",
      "action": "Use the event's resolved full-SHA base for every legacy event kind before any comment write and add non-assessment stale-event-base/current-CLI-base refusal tests with valid controls.",
      "learning": "Partial: the compact archive escape is fixed, but the alternate publication route still checks CLI metadata instead of record metadata. Improve input/boundary.md with both-route counterexamples."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "resolved",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Supply author-fake base, catalogue and round values through non-assessment prepare/compact publication, inspect the exported record and retry the identical canonical report.",
      "evidence": "scripts/review_archive.py:90-103 now overwrites base/catalogue from boundary values for every event kind and preserves round only for byte-identical retry; compact bindings use a resolved merge-base SHA. scripts/review_learning.py:267-280 refuses forged non-assessment rounds before writes, History.record pins assessment rounds, and test_prepare_binds_envelope_and_refuses_missing_provenance, test_compact_publish_refuses_forged_round and test_compact_archive_recovery_and_candidate cover fakes, refusal and retry. Published round-5 decisions 16-18 carry the full base b34ae27e and current catalogue.",
      "learning": "Resolved for the stated envelope, full-SHA base, compact round-forgery and byte-identical retry contract; older malformed historical records remain readable by design. Changed-requirements rebinding is tracked separately in SR-011."
    }
  ],
  "proposals": [
    {
      "file": "input/boundary.md",
      "action": "improve",
      "reason": "SR-004, SR-011 and SR-014 escaped the current whole-input checks through multiword generic text, requirements changed after preflight and a legacy event/CLI base mismatch. These are variants of the existing boundary mechanism, not a new lesson. Evidence: https://github.com/cofade/open-garden-planner/pull/1350",
      "text": "Amend ## Check with:\n- Submit multiword generic impact/action placeholders for every OPEN status and require direct, legacy and compact routes to refuse them with specific valid controls.\n- Preflight a clean report under requirements R1, change the linked requirements to R2 before publication, and require refusal rather than rebinding the old assessment.\n- Publish legacy design, invalid, decision and carry events with a stale event base and current CLI base; require refusal before any comment write.\nAmend ## Expected with:\nMultiword generic placeholders, changed preflight requirements and contradictory event/CLI bases are refused at the correct boundary before any write.\n"
    },
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "The current pins prove short placeholders, unchanged-requirements retries and compact stale bases, but do not plant the remaining faulty transitions. Improve the existing sensitivity matrix with failing controls for these exact variants. Evidence: https://github.com/cofade/open-garden-planner/pull/1350",
      "text": "Amend ## Check with:\n- For every OPEN status and publication route, plant multiword generic impact/action text and require refusal while a specific control passes.\n- Change requirements between preflight and publish and require the old canonical report to be refused; replay a finalization with missing or mismatched requirements and require anchor preservation to fail.\n- Publish legacy non-assessment events with stale event base and current CLI base and require refusal before comment creation.\nAmend ## Expected with:\nEvery faulty variant fails for the intended reason and each valid control passes.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "8f0a655f3d6bc662834c2e361867a5a01b64e9fc",
  "previous": "14482f0ab5dc9eb000aa6bf880d90392ab04de60e90949e85d02de780467739d",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "6a797670f61df1caecb1b9551eb96bae78626bf5fd25d87cc3f05de8ec2970cc",
  "round": 6,
  "skill": "ogp-review-learning",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112"
}
```