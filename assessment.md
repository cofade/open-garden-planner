## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the complete supplied export build/proof/1345.json; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the complete supplied export build/proof/1347.json; comments array empty.
- PR #1350 title, body, commits and closing references — author's claims — read through build/proof/pr.json; closing references are exactly #1345 and #1347.
- Owner decisions D1 and D8 — context only — supplied in the brief and PR body; no independent #1352 export was supplied and no broader waiver is inferred.
- .claude/agents/senior-reviewer.md, .agents/skills/ogp-review-learning/SKILL.md, AGENTS.md, build/proof/suggest.json and all four suggested references — read before the diff; every behavioral-index trigger was scanned.
- Complete build/proof/diff.txt, scope.json and the affected current source, tests, workflows and release-classification guard.
- build/proof/history.json — read only after the independent assessment; the final clean anchor and all published finding IDs were checked. v2-round8-repaired.json and v2-round9-verdict.txt were then read completely.
- checks.txt, actions.json, ci-matrix.json, ci-matrix-notes.md, replay-old.txt, retrieval.txt, adr094.md, historical.json, v2-full13.out, v2-bandit-r10.out, v2-type-r10.json, v2-baseline12.out and v2-build-r8.out — inspected as captured evidence, not personally executed. No shell commands, tests, builds, delegates, edits, publication or commits were performed.

| Source | Requirement (verbatim quote) | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews." | met | scripts/review_candidate.py:150-197 requires final verification; the published clean implementation anchor and this direct finalization cover 555fe9e03ffc1e7b0b39905adb16755cd501f5ae. |
| #1345 | "Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | met | history.json records clean implementation digest 145c6c2cd1fe704f9a4df0ab3db22b978f3d0e80d536f0b0245f846c2a59c5f1 on the exact head/base; this finalization is clean and no checklist has been issued. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit."<br>"4. Give the owner the manual-test checklist for that exact reviewed head and build."<br>"5. The owner performs the manual tests." | deferred | Owner testing is not yet due. scripts/review_candidate.py:82-110,150-197 binds head, review and bundle identity and refuses stale receipts. |
| #1345 | "3. Wait for all required CI checks and both frozen-executable checks on that head." | deferred | checks.txt honestly records 27 passing checks and Coverage pending at pack time under D1; verify-pr and branch protection remain enforcement points. D8 applies only to this app-code-free delta; v2-build-r8.out is inspected round-8-state smoke 124/self-test 0 evidence, not a claimed new build. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | scripts/review_learning.py:705-740 revalidates the same candidate without creating a review; test_compact_archive_recovery_and_candidate pins stable review counts and the merge-head guard remains in finalize-us. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | met | test_compact_archive_recovery_and_candidate covers changed head/build, replacement implementation and finalization, stale approval and pending checks. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | AGENTS.md:229-243 and .agents/skills/finalize-us/SKILL.md:27-65 retain owner authority; D8 is treated only as the recorded PR-specific waiver. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | met | The complete diff updates every named file and mirror; docs/09-architecture-decisions/ADR-094-review-learning.md:61-455 records the workflow, CI split, scope and publication gap. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows."<br>"Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | One draft PR closes exactly #1345/#1347; History.verify supplies shared readiness. The complete diff and scope.json contain only review tooling, workflows, tests, skills and documentation. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | met | scripts/review_history.py:632-689 requires direct finalization and role evidence; quality/master-protection.json retains required checks; no round cap or metric-driven approval was added. |
| #1347 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | met | scripts/review_archive.py:140-177 and test_compact_large_history_format_and_privacy pin bounded output; visible_text and the independent oracle tests measure rendered size. |
| #1347 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | met | scripts/review_lessons.py:96-125 and every publication route enforce specific distinct impact/action; compact rendering preserves IDs, severity, status, origin and evidence links. |
| #1347 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact."<br>"Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | met | Full assessments remain in immutable Git blobs; compact comments link to them and say role verdict only. This review expressly labels every gate result as inspected evidence, not personal execution. |
| #1347 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost. Avoid a new service unless justified. Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | met | ADR-094:61-116 records Git-ref storage, alternatives, cost and rollback; retrieval.txt:1-51 types all 36 referenced objects from a fresh canonical-remote repository; evidence pushes do not target the application head. |
| #1347 | "Keep these refs after merge." | deferred | Explicitly deferred by ADR-094 addendum 2 to observation on the first merged v2 PR; post-merge retention cannot be demonstrated on this open draft and is not synthesized. |
| #1347 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | met | scripts/review_archive.py:21-137,176-285 and scripts/review_history.py:413-531 bind the inner event and outer metadata, publisher, parent and previous digest; ADR-094 expressly says hashes do not certify a reviewer or test. |
| #1347 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | met | Immutable previous records and explicit current findings are preserved; scripts/review_learning.py:631-683 and test_history_full_interleaves_chronologically preserve one chronology with ordinary comments. |
| #1347 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | scripts/review_archive.py:38-50,140-177 supplies privacy screening and immutable links; retrieval.txt demonstrates the machine path; this verdict contains no transcript or absolute local path. |
| #1347 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | met | Canonical remote checks, expected-parent leases, object restoration, exact reconciliation and event-base guards are present at scripts/review_archive.py:176-302 and scripts/review_learning.py:213-297; test_tail_blocks_first_migration and test_compact_archive_recovery_and_candidate pin refusal and exact retry. |
| #1347 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | Mixed replay and ADR rollback remain; replay-old.txt:1-7 records the independent pre-PR validator replaying the entire published v2 history with exit code 0. |
| #1347 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication."<br>"Generate the canonical format or request a local correction. No fresh code review for presentation alone."<br>"Missing substantive proof cannot pass." | met | Structured canonicalization, exact headings, CommonMark fence handling and field-specific refusals are present at scripts/review_archive.py:21-137 and scripts/review_history.py:266-400; formatting corrections create no round and unable coverage blocks clean. |
| #1347 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | met | scope.json selects verified reuse only on the exact head and matching requirements digest; scripts/review_candidate.py:17-67 and test_scope_anchors_only_at_clean_verified_heads cover cumulative, blocked, invalid, changed-base and changed-requirements cases. |
| #1347 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | met | scripts/review_history.py:533-689 enforces carry provenance and current clean implementation/carry anchors with matching head, base and requirements; this finalization is direct on the exact candidate. |
| #1347 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | met | Complete source, exports and captured gate evidence were available for read-only verification; no unavailable proof is relied on and no execution is claimed. |
| #1347 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix."<br>"Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | .github/workflows/ci.yml and context.yml separate code and metadata triggers while retaining check names; ADR-094:127-143 and ci-matrix.json document the matrix; scripts/check_release_classification.py:41-48,326-333 remains enforced. |
| #1347 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout."<br>"Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | met | scripts/check_pr_checks.py:24-83 and test_metadata_cannot_cancel_code_or_mask_required_checks fail closed; ci-matrix-notes.md:1-28 and actions.json record the live sequences, stale heads and legitimate rerun; quality/master-protection.json records required settings. |
| #1347 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality."<br>"Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | ADR-094 Addendum 1 records the 6/3/1 audit and named deterministic pins; the complete diff contains no unrelated application fix. |
| #1347 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit."<br>"Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | met | observations(), History.metrics and test_reintroduced_metrics_and_unavailable_times cover categories, heads, role/kind counts, invalid reasons, dispositions, origins and late-head relations; invalid events do not contribute verdict metrics. |
| #1347 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | met | scripts/review_learning.py:334-470 implements rendered visible text, per-head runs and interval unions; independent-oracle, overlapping-interval and unavailable-time tests were inspected; unavailable values remain null. |
| #1347 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | met | historical.json and v2-baseline12.out contain all five records, 40 simulated verdicts totaling 45,049 characters and 1,226,327 raw characters, explicit retry availability and #1343 final_coverage=false; savings remain simulated. |
| #1347 | "2. Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate." | met | All published SR-001..SR-015 dispositions are verified resolved below and this is a fresh direct senior finalization on 555fe9e03ffc1e7b0b39905adb16755cd501f5ae. |
| #1347 | "3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | deferred | The guard exists at scripts/review_learning.py:705-740 and scripts/review_candidate.py:150-197, but no checklist is due yet. D1 enforces green CI at verify-pr/merge and D8 governs only this app-code-free build waiver. |
| #1347 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard."<br>"5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review."<br>"6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | confirm revalidates identity, evidence, base, head, requirements, CI and build without creating a review; test_compact_archive_recovery_and_candidate covers changed build/head, stale approval, pending checks and the version-sync branch. |
| #1347 | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests."<br>"- [ ] Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | met | The unit/integration files contain the named protocol, recovery, privacy, remote, actor and stale-state controls; replay-old.txt records original-validator exit 0 and the baseline preserves #1338 invalid reasons and decisions. |
| #1347 | "- [ ] Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix."<br>"- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | Scope, cumulative-push, blocked/invalid, finalization, metrics and live CI cases were inspected, including valid controls; test_compact_archive_recovery_and_candidate covers the named transitions and stable counts after confirmation. |
| #1347 | "- [ ] Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | met | The PR body labels savings simulated; history.json, actions.json, ci-matrix.json and v2-baseline12.out supply actual package evidence; ADR-094:145-147 gives the follow-up procedure and no performance target is a merge gate. |
| #1347 | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | met | The complete diff updates the named mirrors, native definitions and CLI; captured full-suite/context evidence was inspected, including 35,280 passing tests, zero high-severity Bandit issues and no mypy regressions. |
| #1347 | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | Real published history, independent original-validator replay, fresh canonical retrieval, ADR transition/rollback, this fresh independent finalization and both issue links exist; the round-8/9 publication gap is documented rather than hidden. |
| #1347 | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | met | history.json supplies changes, blocked and clean samples; historical.json preserves invalid attempts; this verdict supplies the direct finalization sample for publication; retrieval.txt proves fresh-checkout navigation and compact rendering keeps blockers visible. |
| PR #1350 | "No application behavior changes." | met | The complete cumulative diff touches no src/, installer/, pyproject.toml, uv.lock or ogp.spec input; it is review tooling, tests, workflows, skills and documentation only. |
| PR #1350 | "Closes #1345"<br>"Closes #1347" | met | pr.json closingIssuesReferences contains exactly #1345 and #1347, matching the declared scope and initial commit messages. |
| PR #1350 | "the entire PR diff (file list in the generated scope record of scripts/review_learning.py)" | met | The current waiver references the generated scope record and contains no brittle hard-coded file count; the no-application-code conclusion independently matches the complete diff. |

Changes that no source asks for: none.

## Overall verdict
Clean finalization on the exact head 555fe9e03ffc1e7b0b39905adb16755cd501f5ae and base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40; no implementation changes are required. The published anchor is archive 280f140e3c95d1b873bf816307c83c644b43a4b9 with report digest 145c6c2cd1fe704f9a4df0ab3db22b978f3d0e80d536f0b0245f846c2a59c5f1, catalogue 64aa02f5a7443233f3a129faa0edc37637f069b65f35c9042471900cb43bf5bf and requirements digest c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112; scope.json carries the same current requirements digest and the issue exports have no comments. All fifteen published findings SR-001..SR-015 remain resolved. SR-006 is resolved on the load-bearing CommonMark/HTMLParser implementation, independent renderer/decoder and faulty-production control; the older production-derived test is not relied on. SR-011/SR-015 prepared-envelope binding, SR-013 finalization anchors and SR-014 event-base currency hold in current code and tests. Unpublished SR-016 is resolved in prose: the direct dependency declaration was reverted, pyproject.toml and uv.lock are byte-identical to master because neither appears in the cumulative diff, the release guard is unchanged and exact-head PR context run 53239132605 succeeded. Unpublished SR-017 is also resolved in prose: the PR body's hard-coded diff file count is gone and the waiver references the generated scope record. Neither unpublished ID is emitted as a record entry. No new open finding or review-round blocker was found. This is not merge authorization: Coverage was pending at pack time under D1, so finalization/verify-pr and branch protection must still enforce green required CI; D8 applies only to this app-code-free delta and does not waive those checks.

## Things that are actually fine
- The anchor matches the exact head, base, catalogue, requirements digest and published report digest, and the published record contains SR-001..SR-015 only.
- The round-10 measurement tests genuinely separate production from their oracle: a different renderer preset, manual per-reference decoding and a punctuation-dropping faulty renderer falsify both machine and human outputs (tests/unit/test_review_learning.py:949-1080,1410-1508).
- Canonical evidence retrieval is substantive: retrieval.txt types all 36 referenced objects from a fresh canonical-remote repository and replay-old.txt records original-validator exit 0.
- Inspected captures report 35,280 passed, 373 skipped, 9 xfailed and 261 subtests passed, zero high-severity Bandit issues and no mypy regressions; checks.txt reports 27 passing required checks with only Coverage pending at pack time.

## Concrete problems (ranked by severity)
No open problems found on this head. All published findings SR-001 through SR-015 are resolved, and unpublished SR-016/SR-017 are verified resolved in prose in Overall verdict rather than added as record entries born resolved.

## Architectural smells
Permissive replay and enforcing publication/readiness boundaries are intentionally different trust domains, but they now agree on head, base and requirements; bypassing history remains readable without satisfying readiness. The older production-derived test at tests/unit/test_review_learning.py:916-943 is redundant and is not evidence for this verdict; the load-bearing tests at :949-1080 and :1410-1508 independently cover the defect family and include a faulty-production control. The renderer's transitive dependency edge is accepted only because the cumulative diff restores the manifest and lockfile to master and the review tests import the module, so removal fails loudly.

## What you'd do differently
Keep the independent renderer/decoder and faulty-production control as the required pattern for future measurement changes. At verify-pr, require green Coverage and every required check on 555fe9e03ffc1e7b0b39905adb16755cd501f5ae, then revalidate base, requirements and build identity under D8 before issuing any owner checklist. After actual owner approval, run confirm on that same candidate and record post-merge evidence-ref retention under ADR-094 addendum 2; do not start another review on an unchanged approved candidate.

Review result: clean
## Review learning coverage
```json
{
  "kind": "finalization",
  "model": "Mistral Vibe",
  "harness": "Mistral Vibe",
  "verdict": "clean",
  "scope": "Direct senior finalization for PR #1350 on exact base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head 555fe9e03ffc1e7b0b39905adb16755cd501f5ae. Reviewed the complete cumulative repository-tooling, publication, candidate-handoff, CI, metrics, test and mirrored-workflow delta; verified the clean implementation anchor, every published disposition, closing requirements, gates and record consistency. The delta is nonvisual and contains no src/, installer/, pyproject.toml, uv.lock or ogp.spec change. Requirements and the complete diff were assessed before history; the full behavioral index and all four suggested references were checked. Direct file reads only: no shell commands, tests, builds, delegates, edits, publication or commits were performed. Every CI, suite, Bandit, mypy, baseline, replay, retrieval and frozen-build result cited is inspected captured evidence, not personal execution. No review-round blocker was found; Coverage pending at pack time remains enforced at verify-pr and merge under D1.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced prepared input, every publication route, canonical retrieval, stale bases, generic findings and fence variants through scripts/review_archive.py:21-137 and scripts/review_learning.py:213-297,697-715. Inspected test_prepare_refuses_stale_prepared_envelope, test_legacy_route_binds_event_base_for_non_assessment_kinds, test_specific_refuses_multiword_generic_vocabulary and test_outside_fences_commonmark_syntax; captured suite passed, not personally rerun."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "scripts/review_learning.py:334-368 uses MarkdownIt commonmark and HTMLParser. tests/unit/test_review_learning.py:949-1080 supplies a different-preset renderer and manual decoder; test_visible_totals_match_independent_rendering_oracle and test_visible_totals_cover_literal_punctuation_and_invalid_entities at :1410-1508 check machine/human outputs and a faulty renderer. v2-baseline12.out preserves raw sizes and non-visibility metrics."
    },
    {
      "id": "release-version-claims",
      "status": "applied",
      "evidence": "Read the lesson and traced scripts/check_release_classification.py:41-48,326-333 against the complete diff, current chore title and actions.json. No manifest, lockfile, project version or release-tag change remains; exact-head PR context run 53239132605 succeeded and the guard was not weakened."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_visible_text_literal_punctuation_and_invalid_entities, test_visible_text_raw_html_quoting_forms, test_visible_totals_match_independent_rendering_oracle, test_visible_totals_cover_literal_punctuation_and_invalid_entities, test_anchor_base_mismatch_and_same_head_changes_revoked and test_metadata_cannot_cancel_code_or_mask_required_checks. The punctuation-dropping faulty renderer must deviate in machine output and surface its wrong total in human output; captured v2-full13.out reports 35,280 passed."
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
      "evidence": "No debounce, focus, selection or form-rebuild path changed; review_history.selection is lesson selection, not a pending UI edit."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d/view3d live geometry, mesh update or model-reuse source changed; review tooling has no rendered-frame effect."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "No scene3d/view3d shader, lighting, shadow or height-variation implementation changed."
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
      "evidence": "scripts/review_archive.py:176-285 checks canonical fetch and push URLs, restores full-SHA head/base/from objects and preserves parent and metadata checks. build/proof/retrieval.txt:1-51 reports all 36 referenced objects retrievable and typed from a freshly initialized canonical-remote repository. test_detached_clone_restores_superseded_revision and test_wrong_push_remote were inspected.",
      "learning": "Resolved in code and supplied retrieval evidence: repository identity and missing-object recovery no longer rely on digest equality or a mutable local remote."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_learning.py:213-237 loads and reconciles the archive before summary, history and verification, and the execute routes use that state for scope, handoff, confirm and verify-pr. test_tail_blocks_first_migration requires summary, verify-pr, history, handoff and confirm to reject an unreconciled first tail; exact retry recovery is also inspected.",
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
      "evidence": "The complete current diff and mirrored skills use ADR-094 scope and the split workflow inventory; docs/07-deployment-view/README.md and both workflow files agree with that inventory. test_workflow_inventory_and_scope_language and test_documented_ci_inventory_matches_workflow_keys remain present, and ADR-094 addendum 9 records the round-8/9 publication gap without conflicting workflow instructions.",
      "learning": "Resolved for the reported CI inventory and review-scope drift. The remaining candidate-metadata issue was tracked separately as unpublished SR-016 and is verified corrected in prose."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "scripts/review_learning.py:334-368 renders with MarkdownIt commonmark and extracts using stdlib HTMLParser, preserving literal punctuation, code spans, image alt for double/single/unquoted forms and specified invalid-entity behavior without attribute leakage. tests/unit/test_review_learning.py:949-1080 uses a test-local different-preset renderer and manual per-reference decoder; test_visible_totals_match_independent_rendering_oracle covers ten cases, and :1410-1508 routes the family through observations and format_human with combined and punctuation-dropping faulty-production controls. The older self-referential test at :916-943 is not relied on.",
      "learning": "Resolved for the published metric, rendering and round-9 test-quality defects. The load-bearing expectations come from an independent oracle and a faulty production renderer must demonstrably deviate in both output forms; no duplicate metrics lesson is warranted."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The pack supplies the live CI matrix, complete five-PR baseline, original-validator exit 0, ADR-094 ten-lesson audit, 36-object fresh retrieval and captured gates. checks.txt honestly records pending current-head Coverage under D1; actions.json does not let older green heads mask it. v2-full13.out reports 35,280 passed, Bandit reports zero high-severity issues and mypy reports no regressions. Post-merge retention remains ADR-094 addendum 2's named follow-up, not a synthesized defect.",
      "learning": "Resolved for this round's evidence scope under D1 and D8. Missing future events are not treated as code defects or fabricated, and finalization/verify-pr and branch protection still enforce green CI."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "I reinspected the complete base..head diff at build/proof/diff.txt:1-5656; the round-1 formatting-only hunks have not recurred. Remaining changes implement review behavior, tests, required mirrored documentation or the round-10 oracle corrections.",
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
      "evidence": "scripts/review_archive.py:92-137 refuses a prepared repository, pr or requirements mismatch before writing while preserving byte-identical unchanged retries and fresh JSON input. scripts/review_history.py:507-531 preserves a finalization anchor only when head, base and requirements all match. test_prepare_refuses_stale_prepared_envelope, test_finalization_anchor_requires_matching_requirements and test_compact_publish_refuses_r1_preflighted_report_under_r2 pin the negative and control paths. Base/catalogue rebinding from current boundary values is the separate intentional SR-015 contract.",
      "learning": "Resolved for the stated prepared-input and finalization-anchor contract. Changed requirements cannot inherit an old assessment or approval, and older history remains readable."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:631-683 interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata and chronological sorting. test_history_full_interleaves_chronologically pins an ordinary owner comment between rounds; the supplied history export preserves that sequence through the clean implementation anchor.",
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
      "evidence": "Compact publication calls require_current_base with the event base at scripts/review_learning.py:250-297; the legacy route at :697-715 requires a resolved full-SHA event base and checks its currency for every event kind before publish, never the CLI string. test_legacy_route_binds_event_base_for_non_assessment_kinds includes format, stale-event-base/current-CLI-base and valid controls; test_multi_round_cli carries resolved bases on decision and carry events.",
      "learning": "Resolved on both publication routes for every event kind. The shared current-master guard examines record metadata rather than trusting CLI metadata."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "resolved",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Supply author-fake base, catalogue and round values through non-assessment prepare/compact publication, inspect the exported record and retry the identical canonical report.",
      "evidence": "scripts/review_archive.py:92-137 overwrites base and catalogue from boundary values for every event kind and preserves round only for the byte-identical retry; scripts/review_learning.py:250-280 computes a resolved merge-base and refuses forged non-assessment rounds before writes. test_prepare_binds_envelope_and_refuses_missing_provenance, test_compact_publish_refuses_forged_round and test_compact_archive_recovery_and_candidate cover fakes, refusal and retry.",
      "learning": "Resolved for the stated envelope, full-SHA base, compact round-forgery and byte-identical retry contract. Older malformed historical records remain readable by design; prepared requirements immutability is verified separately under SR-011."
    }
  ],
  "proposals": [],
  "version": 1,
  "role": "senior",
  "head": "555fe9e03ffc1e7b0b39905adb16755cd501f5ae",
  "previous": "145c6c2cd1fe704f9a4df0ab3db22b978f3d0e80d536f0b0245f846c2a59c5f1",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "64aa02f5a7443233f3a129faa0edc37637f069b65f35c9042471900cb43bf5bf",
  "round": 9,
  "skill": "ogp-review-learning",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112"
}
```