## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" - closing - read through the complete build/proof/1345.json export; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" - closing - read through the complete build/proof/1347.json export; comments array empty.
- PR #1350 title, body, commits and closing references - author's claims - read through build/proof/pr.json; closing references are exactly #1345 and #1347.
- Owner decisions D1 and D8 - context only - supplied in the brief and recorded in ADR-094; no independent #1352 export was supplied and no broader waiver is inferred.
- .claude/agents/senior-reviewer.md, .agents/skills/ogp-review-learning/SKILL.md and AGENTS.md - read completely before the diff.
- build/proof/suggest.json, scope.json and diff.txt - complete exact-base/head suggestion, scope and 5656-line cumulative diff; all 13 index triggers and all four suggested references checked.
- Current scripts/review_archive.py, review_history.py, review_learning.py, review_candidate.py, review_lessons.py and check_pr_checks.py, relevant unit/integration tests, workflows, quality/master-protection.json, pyproject.toml and targeted uv.lock dependency sections.
- build/proof/history.json - read only after independent assessment, all rows through EOF; the round-5 compact verdict cross-checks one long-line reader truncation. build/proof/v2-round8-repaired.json and v2-round9-verdict.txt read completely afterward.
- checks.txt, actions.json, ci-matrix.json, ci-matrix-notes.md, replay-old.txt/json, retrieval.txt, adr094.md, v2-full13.out, v2-bandit-r10.out, v2-type-r10.json, v2-baseline12.out and v2-build-r8.out - inspected as captured evidence, not personally executed.

| Source | Requirement | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | met | This implementation round is clean on 555fe9e0; scripts/review_candidate.py:150-197 still requires final=True before handoff. No direct finalization is represented as complete. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | met | scripts/review_candidate.py:82-110,150-197 binds head and build identity. The cumulative diff has no bundled exe input; D8 (#1352) waives a new build/manual app test only for this delta, with finalization re-verification. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green." | met | scripts/review_learning.py:705-740 revalidates the same candidate without creating another review; test_compact_archive_recovery_and_candidate pins stable review counts. |
| #1345 | "No additional independent review round is required after a fully positive owner manual-test confirmation." | met | The confirm path revalidates identity, evidence, base, requirements, CI and build without publishing a review; finalize-us retains the merge-head guard. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | met | test_compact_archive_recovery_and_candidate covers changed head/build, replacement implementation/finalization, stale approval and pending checks; current anchor rules prevent bypass finalization. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | AGENTS.md and .agents/skills/finalize-us/SKILL.md retain explicit owner approval; D8 is a PR-specific app-code-free waiver, not removal of owner sovereignty. |
| #1347 | "Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records." | met | scripts/review_archive.py:176-302 and scripts/review_learning.py:213-297,697-715 enforce canonical identity, publisher, reconciliation, full-SHA event bases and exact heads; named negative tests were inspected. |
| #1347 | "Incomplete evidence must never produce a clean pass." | met | archived() reconciles before every reader and History.verify requires coverage plus implementation/carry anchor; test_tail_blocks_first_migration and bypass-finalization pins fail closed. |
| #1347 | "Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement." | met | build/proof/scope.json selects the full delta; scripts/review_candidate.py:17-67 anchors only at clean verified state and escalates changed base or requirements. |
| #1347 | "A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run." | met | build/proof/ci-matrix.json and ci-matrix-notes.md record metadata events leaving main CI untouched; synchronize and reopen behave separately. |
| #1347 | "Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result." | met | scripts/check_pr_checks.py and test_metadata_cannot_cancel_code_or_mask_required_checks fail closed; checks.txt/actions.json report the exact head's pending state without stale-success masking. |
| #1347 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist." | met | scripts/review_learning.py:334-470 implements rendered visible text, per-head runs and interval unions; independent-oracle and unavailable-time tests were inspected, and v2-baseline12.out regenerates all five records. |
| #1347 | "Never synthesize a historical clean result." | met | The baseline marks #1343 final_coverage=false; no clean, invalidated or finalization sample was manufactured for this PR. |
| #1347 shared contract | "Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test." | deferred | The guard exists at scripts/review_learning.py:705-740 and scripts/review_candidate.py:150-197, but no checklist is due yet. D1 (#1352) enforces green CI at finalization/verify-pr and merge; D8 governs this app-code-free build waiver. |
| #1347 shared contract | "No additional independent review on an unchanged, fully approved candidate." | met | Confirm revalidates rather than starting review; the integration control asserts no additional published review after unchanged positive confirmation. |
| #1347 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | met | scripts/review_archive.py:140-177 and test_compact_large_history_format_and_privacy pin bounded output; visible size now uses the CommonMark/HTMLParser path and independent oracle. |
| #1347 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | met | scripts/review_lessons.py:96-125 and all publication routes enforce specific distinct impact/action; compact rendering preserves IDs, severity, status, origin and links without truncation. |
| #1347 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | met | scripts/review_archive.py:21-137 and scripts/review_learning.py:250-297 bind current new-event provenance for every kind; SR-015 envelope, base, catalogue and round pins hold. |
| #1347 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | met | Immutable Git evidence and previous links preserve prior records; scripts/review_learning.py:631-683 and test_history_full_interleaves_chronologically preserve one chronology with ordinary comments. |
| #1347 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication." | met | Structured sections, exact headings, CommonMark fence handling and field-specific refusals are present at scripts/review_archive.py:21-137 and scripts/review_history.py:237-340. |
| #1347 | "Generate the canonical format or request a local correction. No fresh code review for presentation alone." | met | test_validate_round_extra_heading_and_replay_tolerance and test_fenced_headings_and_verdict_are_not_structure require local correction outside replay while historical replay stays readable. |
| #1347 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | Requirements and the complete diff were assessed before history; all prior IDs and related variants were then rechecked. No visual source or dependency path changed, so no 3D gate was triggered. |
| #1347 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | met | scripts/review_history.py:507-689 enforces current clean implementation/carry provenance with matching head, base and requirements; direct finalization remains a separate future gate. |
| #1347 | "Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | build/proof/adr094.md Addendum 1 records the 6/3/1 audit and deterministic pins; no unrelated application change appears in the complete diff. |
| #1347 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | met | observations() filters verdict metrics to implementation/finalization and test_reintroduced_metrics_and_unavailable_times covers categories, late-head relations and unavailable values. |
| #1347 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | met | History.metrics and the regenerated baseline preserve origins, severities, dispositions and explicit unavailable values; all fifteen published IDs are carried below with preserved severity and origin. |
| #1347 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | met | build/proof/v2-baseline12.out contains all five records, 40 simulated verdicts totaling 45049 characters, raw totals, explicit retry availability and #1343 final_coverage=false; savings remain simulated. |
| #1347 acceptance | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | met | The unit/integration files contain the named protocol and recovery controls; replay-old.txt records the pre-PR validator replaying published v2 history with exit code 0. Captured suite results were inspected, not rerun. |
| #1347 acceptance | "- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | test_compact_archive_recovery_and_candidate covers the named transitions and stable comment counts after confirmation; inspected in the captured green suite, not personally executed. |
| #1347 acceptance | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | met | The complete diff updates the named mirrors and CLI; ADR-094 addendum 9 records rounds 9-10 and the publication gap. Captured context/full-suite evidence was inspected. |
| #1347 acceptance | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | Real published history, independent original-validator replay, fresh canonical retrieval, ADR transition/rollback and both issue links exist. The round-8/9 publication gap is documented rather than hidden. |
| #1347 acceptance | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | deferred | Changes, blocked and decision samples plus fresh retrieval exist. The brief expressly leaves genuine clean/finalization samples to this round and finalization on the exact candidate; post-merge evidence-ref retention is ADR-094 addendum 2's named follow-up. No history is synthesized. |
| PR #1350 | "No application behavior changes." | met | The complete diff touches no src/, installer/, pyproject.toml, uv.lock or ogp.spec input; it is review tooling, tests, workflows, skills and documentation only. |
| PR #1350 | "the entire PR diff (file list in the generated scope record of scripts/review_learning.py)" | met | The current waiver references the generated scope record and contains no brittle diff file count; the no-application-code conclusion independently matches the complete diff. |

Changes that no source asks for: none.

## Overall verdict
Clean implementation verdict on the exact head 555fe9e03ffc1e7b0b39905adb16755cd501f5ae; no implementation changes are required by this round. This is not a finalization or merge authorization: direct senior finalization, final green CI and the sovereign owner manual-test gate remain. All published SR-001 through SR-015 dispositions were re-verified as resolved with their original severities and origins. Unpublished SR-016 is resolved in prose: the direct dependency declaration was reverted, pyproject.toml and uv.lock are absent from the cumulative diff, the lockfile confirms fastmcp-slim -> rich -> markdown-it-py, the chore title matches the metadata-only delta and the release guard was not weakened. Unpublished SR-017 is also resolved in prose: the PR body's hard-coded diff file count is gone and the waiver references the generated scope record. Neither ID is emitted as a record entry born resolved. The round-8/9 publication gap is documented in ADR-094 addendum 9. Pending current-head CI at pack time is not a review-round blocker under D1; it remains enforced at finalization/verify-pr and merge. No open P0 remains.

## Things that are actually fine
- The archive combines canonical fetch/push checks, immutable Git objects, expected-parent leases and exact comment reconciliation; fresh retrieval typed all 35 referenced objects and the pre-PR validator replayed published history with exit code 0.
- Candidate provenance binds the exact head and bundle digest, and the frozen exercise uses the canonical no-inherited-handle Start-Process path with faulty and passing controls.
- The CI split keeps metadata events away from the code suite while exact-head verification refuses stale, skipped, pending or failed required results.
- The round-10 measurement tests finally separate production from their oracle: a different renderer preset, manual per-reference decoding and a punctuation-dropping faulty renderer provide real falsification in machine and human outputs.
- Prepared requirements, event bases and finalization anchors now carry consistent head/base/requirements provenance across compact, legacy, replay and readiness paths.

## Concrete problems (ranked by severity)
No open problems found on this head. All published findings SR-001 through SR-015 are resolved, and the two unpublished findings SR-016 and SR-017 are verified resolved in prose rather than added as record entries born resolved.

## Architectural smells
No new architectural smell is merge-blocking. Provenance remains deliberately split between permissive replay and enforcing publication/readiness boundaries, but the current guards now agree on head, base and requirements. The renderer uses a transitive dependency edge rather than a direct declaration; that is accepted here because uv.lock confirms fastmcp-slim -> rich -> markdown-it-py, the review tests import the module so removal fails loudly, and restoring a direct manifest edge would incorrectly reclassify this tooling-only delta as executable.

## What you'd do differently
Keep the independent renderer/decoder and faulty-production control as the required pattern for future measurement changes. At finalization, re-run verify-pr on the exact candidate, require green required CI and re-verify build identity under D8 before issuing any owner checklist. Obtain direct senior finalization on that same head, then record post-merge evidence-ref retention under ADR-094 addendum 2 without synthesizing any intermediate clean or finalization history.

Review result: clean
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "Mistral Vibe",
  "harness": "Mistral Vibe",
  "verdict": "clean",
  "scope": "Senior implementation round 10 for PR #1350, base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head 555fe9e03ffc1e7b0b39905adb16755cd501f5ae. I read both closing issues before the complete cumulative diff, scanned the full behavioral index and all four suggested references, assessed the current source and tests independently, and only then compared all published history rows through EOF plus the complete unpublished round-8 and round-9 verdicts. One long round-5 assessment line exceeded the file reader's per-call limit after its findings; its compact verdict supplied the tail cross-check, and no unread content is relied on. The delta is repository tooling, tests, workflows, skills and documentation only: no src/, installer/, pyproject.toml, uv.lock or ogp.spec change and no visual trigger. I ran no shell commands, tests, builds, delegates, edits or commits. Every CI, suite, Bandit, mypy, baseline, replay, retrieval and frozen-build result cited here is inspected captured evidence, not personal execution. Current-head CI was pending at pack time under owner decision D1 and remains enforced at finalization and merge; D8 waives a new exe rebuild and manual app test only for this app-code-free delta. The current session identifies itself as Mistral Vibe but exposes no separate model version through permitted metadata; an external metadata read was denied, so I do not infer an earlier round's model version.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced prepared input, every publication route, canonical retrieval, stale bases, generic findings and fence variants through scripts/review_archive.py:21-137, scripts/review_history.py:105-134, scripts/review_learning.py:213-297,697-715 and scripts/review_lessons.py:96-125. Inspected test_prepare_refuses_stale_prepared_envelope, test_legacy_route_binds_event_base_for_non_assessment_kinds, test_specific_refuses_multiword_generic_vocabulary and test_outside_fences_commonmark_syntax; no personal probe was run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "scripts/review_learning.py:334-368 uses MarkdownIt commonmark and HTMLParser. tests/unit/test_review_learning.py:949-1080 provides _independent_visible with a different preset and manual entity decoding; test_visible_totals_match_independent_rendering_oracle and test_visible_totals_cover_literal_punctuation_and_invalid_entities at :1410-1508 check machine and human outputs and a faulty renderer. build/proof/v2-baseline12.out preserves raw sizes and non-visibility metrics, with visible sizes changed by design; inspected, not rerun."
    },
    {
      "id": "release-version-claims",
      "status": "applied",
      "evidence": "Traced scripts/check_release_classification.py:41-43 against the complete diff, current PR title and body, pyproject.toml and uv.lock. No manifest, lockfile, project version or release-tag change remains; the chore classification is consistent and the guard was not weakened. The current waiver references the generated scope record and contains no hard-coded file count. test_wiki_release_labels_match_the_project_version remains existing context; no personal gate was run."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_visible_text_literal_punctuation_and_invalid_entities, test_visible_text_raw_html_quoting_forms, test_visible_totals_match_independent_rendering_oracle, test_visible_totals_cover_literal_punctuation_and_invalid_entities, test_anchor_base_mismatch_and_same_head_changes_revoked and test_metadata_cannot_cancel_code_or_mask_required_checks. The punctuation-dropping faulty renderer must deviate in machine output and surface its wrong total in human output. Captured v2-full13.out reports 35280 passed, 373 skipped, 9 xfailed and 261 subtests passed; inspected, not executed."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "The complete diff and behavioral-index scan found no commands.py, application.py or UI-panel signal subscription or deduplication change."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "No constraint solver, drag propagation, compound undo or carried-child implementation changed; the lesson was read for the requested ADR-094 audit only."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "No canvas, species-assignment, geometry-apply, size, species or parent-pivot behavior changed."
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
      "evidence": "No scene3d, view3d, live geometry, mesh or model-reuse source changed; review tooling has no rendered-frame effect."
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
      "evidence": "History round 1 opened stale-build provenance; current scripts/review_candidate.py:82-110 requires a clean exact HEAD before and after freezing and writes head plus bundle digest, while :150-197 recomputes and refuses stale identity at handoff/confirm. test_compact_archive_recovery_and_candidate contains stale-head/build negatives and fresh controls. D8 applies only because this delta has no bundled application input.",
      "learning": "Resolved in current code: the receipt binds the candidate head and actual bundle rather than trusting a hash computed from arbitrary bytes. The existing stale-binary sensitivity check remains sufficient."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_archive.py:176-207 checks canonical fetch and push URLs and restores full-SHA head/base/from objects; Archive.load and append at :215-285 preserve parent and metadata checks. build/proof/retrieval.txt reports all 35 referenced objects retrievable and typed from a freshly initialized canonical-remote repository. test_detached_clone_restores_superseded_revision and test_wrong_push_remote were inspected.",
      "learning": "Resolved in code and supplied retrieval evidence: repository identity and missing-object recovery no longer rely on digest equality or a mutable local remote."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_learning.py:213-237 loads and reconciles the archive before summary, history and verification, and the execute routes at :705-764 use that state for scope, handoff, confirm and verify-pr. test_tail_blocks_first_migration requires summary, verify-pr, history, handoff and confirm to reject an unreconciled first tail; exact retry recovery is also inspected.",
      "learning": "Resolved at the shared reader: incomplete first-v2 evidence cannot be ignored in favor of an older clean v1 pass."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_lessons.py:96-125 checks GENERIC phrases first and refuses text whose every content word after stopword removal is generic complaint/fix vocabulary; scripts/review_archive.py:52-70 and scripts/review_history.py:323-332 apply specific, distinct impact/action to every OPEN status outside replay. test_specific_refuses_multiword_generic_vocabulary, test_legacy_route_refuses_multiword_generic_impact_action and test_compact_route_refuses_multiword_generic_impact_action include valid controls.",
      "learning": "Resolved for the reported multiword placeholder escape on direct, legacy and compact routes. Word count still does not prove specificity; coordinator semantic review remains authoritative."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete current diff and mirrored skills use ADR-094 scope and the split workflow inventory; docs/07-deployment-view/README.md and both workflow files agree with that inventory. test_workflow_inventory_and_scope_language and test_documented_ci_inventory_matches_workflow_keys remain present, and ADR-094 addendum 9 now records the round-8/9 publication gap without conflicting workflow instructions.",
      "learning": "Resolved for the reported CI inventory and review-scope drift. The remaining candidate-metadata issue was tracked separately as unpublished SR-016 and is verified corrected in prose below."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_learning.py:334-368 renders with MarkdownIt commonmark and extracts using stdlib HTMLParser, preserving literal punctuation, code spans, image alt for double/single/unquoted forms and specified invalid-entity behavior without attribute leakage. tests/unit/test_review_learning.py:949-1080 uses a test-local different-preset renderer and manual per-reference decoder, never rl.visible_text; test_visible_totals_match_independent_rendering_oracle covers ten cases, and :1410-1508 routes the family through observations and format_human with combined and punctuation-dropping faulty-production controls. The four named pins were inspected; the older self-referential test is not relied on.",
      "learning": "Resolved for the published metric, rendering and round-9 test-quality defects. Expectations now come from an independent oracle and a faulty production renderer must demonstrably deviate in both output forms; no duplicate metrics lesson is warranted."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The pack supplies the live CI matrix, complete five-PR baseline, original-validator exit 0, ADR-094 ten-lesson audit, 35-object fresh retrieval and captured gates. checks.txt honestly records pending current-head CI under D1; actions.json does not let older green heads mask it. v2-full13.out reports 35280 passed, Bandit reports zero high-severity issues and mypy reports no regressions. Genuine clean/finalization samples remain future process outcomes and post-merge retention remains ADR-094 addendum 2's named follow-up, not synthesized defects.",
      "learning": "Resolved for this round's evidence scope under D1 and D8. Missing future events are not treated as code defects or fabricated, and finalization/verify-pr and branch protection still enforce green CI."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "I reinspected the complete base..head diff; the round-1 formatting-only hunks have not recurred. Remaining changes implement review behavior, tests, required mirrored documentation or the round-10 oracle corrections.",
      "learning": "Resolved as diff hygiene; no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:113-147 generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts with OGP_SELFTEST_LOG. test_exercise_uses_canonical_no_inherited_handle_launch and test_frozen_launch_handle_controls provide faulty and passing controls. build/proof/v2-build-r8.out records smoke 124 and self-test 0 on the round-8 state; D8 waives a new build only for the current app-code-free delta.",
      "learning": "Resolved in code and test design: the canonical no-inherited-handle condition is exercised rather than masked by a subprocess pipe."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_history.py:105-134 recognizes only CommonMark-valid fences: at most three spaces, matching character, sufficient closer length and trailing spaces/tabs only; info-string lines inside an open fence remain content. test_outside_fences_commonmark_syntax and test_fenced_headings_and_verdict_are_not_structure cover direct, legacy and compact variants with replay tolerance.",
      "learning": "Resolved for the reported nonclosing-fence and fenced-structure variants; the existing input-boundary check now has parser-aware negative controls."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_archive.py:92-114 refuses a prepared repository, pr or requirements mismatch before writing while preserving byte-identical unchanged retries and fresh JSON input. scripts/review_history.py:507-531 preserves a finalization anchor only when head, base and requirements all match. test_prepare_refuses_stale_prepared_envelope, test_finalization_anchor_requires_matching_requirements and test_compact_publish_refuses_r1_preflighted_report_under_r2 pin the negative and control paths. Base/catalogue rebinding from current boundary values is the separate intentional SR-015 contract, not a requirements-laundering escape.",
      "learning": "Resolved for the stated prepared-input and finalization-anchor contract. Changed requirements cannot inherit an old assessment or approval, and older history remains readable."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:631-683 interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata and chronological sorting. test_history_full_interleaves_chronologically pins an ordinary owner comment between rounds; the supplied history export preserves that sequence through its final published decision.",
      "learning": "Resolved in current code: full history preserves one chronology and immutable event identity rather than grouping comments before assessments."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_history.py:507-531 revokes anchors on new rounds and preserves only a matching clean-finalization anchor; :632-689 requires that anchor's head, base and requirements in addition to coverage at publication and readiness. test_anchor_base_mismatch_and_same_head_changes_revoked covers bypass refusal and preservation, and test_finalization_anchor_cannot_be_laundered_legacy/compact covers both publication routes.",
      "learning": "Resolved for historical-bypass and same-head revocation cases. Replay remains readable without allowing a bypass finalization to satisfy verify-pr, handoff, confirm or final_coverage."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "Compact publication calls require_current_base with the event base at scripts/review_learning.py:297; the legacy route at :697-715 requires a resolved full-SHA event base and checks its currency for every event kind before publish, never the CLI string. test_legacy_route_binds_event_base_for_non_assessment_kinds includes format, stale-event-base/current-CLI-base and valid controls; test_multi_round_cli carries resolved bases on decision and carry events.",
      "learning": "Resolved on both publication routes for every event kind. The shared current-master guard examines record metadata rather than trusting CLI metadata."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "resolved",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Supply author-fake base, catalogue and round values through non-assessment prepare/compact publication, inspect the exported record and retry the identical canonical report.",
      "evidence": "scripts/review_archive.py:104-114 overwrites base and catalogue from boundary values for every event kind and preserves round only for the byte-identical retry; scripts/review_learning.py:250-280 computes a resolved merge-base and refuses forged non-assessment rounds before writes. test_prepare_binds_envelope_and_refuses_missing_provenance, test_compact_publish_refuses_forged_round and test_compact_archive_recovery_and_candidate cover fakes, refusal and retry.",
      "learning": "Resolved for the stated envelope, full-SHA base, compact round-forgery and byte-identical retry contract. Older malformed historical records remain readable by design; prepared requirements immutability is verified separately under SR-011."
    }
  ],
  "proposals": [],
  "version": 1,
  "role": "senior",
  "head": "555fe9e03ffc1e7b0b39905adb16755cd501f5ae",
  "previous": "9847759d2c6def76fc889d733a4f4cef9818f06f6c49fb530047fe7e52551b59",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "64aa02f5a7443233f3a129faa0edc37637f069b65f35c9042471900cb43bf5bf",
  "round": 8,
  "skill": "ogp-review-learning",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112"
}
```