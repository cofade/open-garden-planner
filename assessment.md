## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the complete build/proof/1345.json export; no issue comments were present.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the complete build/proof/1347.json export; no issue comments were present.
- PR #1350 "chore(review): archive concise verdicts and finalize the candidate before owner testing" — author claims and closing references — read through build/proof/pr.json. Its closing references match the declared scope; the commits name the same two issues.
- Prior rounds — read through the complete build/proof/history.json only after the independent source assessment, plus build/proof/replay-old.json and replay-old.txt. The parsed history contains 21 rows: three senior assessments, six decisions and one ordinary CI-matrix comment.
- Implementation and evidence — read the complete base..head diff, current source/tests, suggest.json, scope.json, CI exports, historical.json, retrieval.txt, adr094.md and captured gate logs.

Read-only work performed: direct file reads and read-only JSON parsing. The JSON parse verified 29/29 check runs on 92642122e6fc8899ab4fa6ae5064635bf4eb4208, all completed/success, with no required check missing. A read-only grep command was denied by harness policy and supplied no evidence. No tests, builds, writes, delegation or commits were performed; all test/CI/frozen results below are inspected evidence, not reviewer-executed results. The exact-base/head suggest.json export was inspected instead of executing the suggestion CLI.

| Source | Requirement (verbatim quote) | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | partly met | scripts/review_candidate.py:139-177 and scripts/review_learning.py:607-630 enforce finalization/checks before handoff, but this head has open P0 findings and is not clean. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | met | scripts/review_candidate.py:70-98,139-177 binds head and build digest; build/proof/freeze-receipt.json:2-3 and v2-exercise-r4.out:1-2 bind the exercised build to this head. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green." | met | scripts/review_learning.py:607-630 revalidates candidate, evidence, base and checks on confirm; test_compact_archive_recovery_and_candidate at tests/integration/test_review_learning.py:539 covers confirmation and changing checks. |
| #1345 | "No additional independent review round is required after a fully positive owner manual-test confirmation." | met | confirm revalidates without publishing a review at scripts/review_learning.py:607-630; the version-sync control in test_compact_archive_recovery_and_candidate leaves the review count unchanged. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | partly met | The changed-head path is pinned at tests/integration/test_review_learning.py:539, but SR-013 permits a same-head changes assessment to be followed by finalization without a new clean implementation. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | met | Mirrored skills, AGENTS.md, CLAUDE.md and docs/09-architecture-decisions/ADR-094-review-learning.md were inspected; test_workflow_inventory_and_scope_language and the exact-head full-suite log were inspected. |
| #1347 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | test_compact_large_history_format_and_privacy at tests/unit/test_review_learning.py:513 covers a large resolved history, but SR-006 shows visible totals are not independently rendered and missing retry data becomes false zero. |
| #1347 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | not met | SR-004: legacy validation at scripts/review_history.py:323-332 does not require impact/action before scripts/review_learning.py:601-603 publishes. |
| #1347 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact." | met | scripts/review_archive.py:82-114 emits compact verdicts linked to archived assessments; the published history was reconstructed from those links. |
| #1347 | "Publish concise decisions, carry reasons and invalidations where they affect the audit trail or current approval. Avoid separate comments repeating the same resolution. Show the difference between a clean role verdict and overall merge readiness." | partly met | Decision publication exists, but SR-015 shows real decision records lack required provenance and SR-007 shows no real invalidated sample. Every compact assessment says role verdict and readiness are separate. |
| #1347 | "Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | partly met | This review separates parsed evidence from execution, but SR-006 reports unavailable historical retry data as zero and uses the production renderer as its own oracle. |
| #1347 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model." | met | docs/09-architecture-decisions/ADR-094-review-learning.md:67-100 records Git evidence refs, access, alternatives and cost. |
| #1347 | "Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | met | The orphan evidence-ref design is at scripts/review_archive.py:158-237; build/proof/actions.json shows decision/metadata events started no main CI run and the application head changed only for synchronize. |
| #1347 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | not met | SR-015: the real decision record at build/proof/history.json:41 has repository/PR/digest in its envelope but lacks model, harness, base, round/attempt, scope and catalogue in the inner event. |
| #1347 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | met | scripts/review_archive.py:158-250 stores one assessment/event pair per commit; scripts/review_learning.py:526-580 reconstructs chronology; test_history_full_interleaves_chronologically at tests/unit/test_review_learning.py:746 pins it. |
| #1347 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | scripts/review_archive.py:25-41 scans new compact input; build/proof/retrieval.txt:1-31 demonstrates canonical retrieval of all 16 referenced objects, including the superseded ref. |
| #1347 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | met | scripts/review_learning.py:189-253 and scripts/review_archive.py:240-250 reconcile archive/comments; test_tail_blocks_first_migration at tests/unit/test_review_learning.py:596 and test_compact_archive_recovery_and_candidate at tests/integration/test_review_learning.py:539 were inspected. |
| #1347 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | Replay remains permissive at scripts/review_history.py:393-407; build/proof/replay-old.txt:1-7 records the pre-PR validator replaying the entire published v2 history with exit code 0. |
| #1347 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication." | partly met | Structured preflight exists at scripts/review_archive.py:25-80, but SR-004, SR-010 and SR-015 leave legacy, fenced-heading and non-assessment boundaries incomplete. |
| #1347 | "Whitespace, heading, JSON fence, redundant preamble" — "Generate the canonical format or request a local correction. No fresh code review for presentation alone." | partly met | Plain preambles and extra headings are refused by test_validate_round_extra_heading_and_replay_tolerance at tests/unit/test_review_learning.py:821, but SR-010 provides a fenced-heading bypass. |
| #1347 | "Required probe missing, otherwise valid assessment" — "Have the responsible independent reviewer run and assess the missing check. Reopen affected conclusions if the result changes." | met | Invalid replay revokes coverage at scripts/review_history.py:382-390; SR-007 remains open where genuine sample evidence is absent rather than inferring it. |
| #1347 | "Contradictory execution claims, wrong tree, compromised independence, materially incomplete review" — "Invalidate the affected pass, record the reason, require a fresh independent assessment." | met | Invalid events require a sanitized reason and revoke anchors at scripts/review_history.py:374-390; scripts/review_learning.py:239-241 rejects unsanitized original invalid reports in the compact route. |
| #1347 | "Count formatting retries separately from independent reviews. The coordinator must never complete missing reviewer work on the reviewer's behalf." | not met | scripts/review_learning.py:358 defaults missing retry data to zero; build/proof/historical.json:694-704 and :986-988 record formatting failures while reporting format_retries=0. |
| #1347 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | The complete delta and requirements were assessed before history.json was parsed; scripts/review_history.py:410-457 preserves role order and prior-disposition checks. This was a nonvisual tooling delta. |
| #1347 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | not met | SR-011: scripts/review_candidate.py:39-40 declares reuse on unchanged requirements using only covered=head; no requirements version or content is read. |
| #1347 | "Demonstrably nonvisual code fix" — "Senior reviewer checks the fix, sibling paths, regressions and affected requirements. Permit a prior clean 3D pass only with explicit independent evidence of no visual effect." | met | scripts/review_history.py:519-556 requires independent nonvisual proof for the expanded 3D carry; the full diff contains no application/3D path. |
| #1347 | "Visual change" — "Fresh independent visual assessment of affected behavior and variants with all applicable board, measurement and truth gates. Senior verifies code and cross-cutting impact." | met | No visual change was found in the complete tooling/workflow/documentation delta; visual=false and all visual index triggers were explicitly scanned. |
| #1347 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | not met | SR-013: scripts/review_history.py:460-467 preserves approved after a same-head non-clean round and :580-592 does not require current covered provenance before finalization. |
| #1347 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | met | The round-3 access/truncation blocker is lifted by the complete exports and captured gates; this review used read-only source inspection and JSON parsing and does not claim personal test execution. |
| #1347 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix." | met | .github/workflows/ci.yml:6-18, context.yml:6-22, scripts/check_pr_checks.py:20-86, docs/07-deployment-view/README.md:307-340 and build/proof/ci-matrix.json were inspected. |
| #1347 | "Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | Main CI triggers only opened/synchronize/reopened; context handles edited/labeled/unlabeled with PR_TITLE and OGP_PR_LABELS. The live matrix records body/title/label events leaving main CI untouched. |
| #1347 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout." | met | test_metadata_cannot_cancel_code_or_mask_required_checks at tests/unit/test_ci_quality_gates.py:367 and the latest-attempt tests pin refusal; the JSON parse found every required check green on the exact head. quality/master-protection.json:1-31 retains required contexts. |
| #1347 | "Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | met | build/proof/ci-matrix.json, ci-matrix-notes.md and actions.json record the live matrix, cancelled/context sequences, stale heads, failed Lint then metadata events and the legitimate 92642122 rerun; automated negative pins were inspected. |
| #1347 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality." | partly met | Many deterministic pins exist, but SR-004/SR-006/SR-010/SR-011/SR-013/SR-015 are reproducible variants that escaped the selected boundary, figures and sensitivity checks. |
| #1347 | "Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | docs/09-architecture-decisions/ADR-094-review-learning.md:150-156 records the 6/3/1 audit and gaps; the three lesson files and tests/unit/test_docs_truth.py:53-79 were inspected. No unrelated application change appears in the diff. |
| #1347 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | partly met | The baseline reproduces the declared valid/invalid counts and late-head distinctions, but SR-015 leaves non-assessment provenance incomplete and SR-006 corrupts unavailable retry data. |
| #1347 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | partly met | scripts/review_history.py:595-610 and scripts/review_learning.py:345-405 preserve the baseline denominators and dispositions; SR-006 violates the explicit unavailable-value requirement for format_retries. |
| #1347 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | partly met | Raw totals and interval_union are implemented at scripts/review_learning.py:290-343 and match the issue's raw baseline; visible measurement and retry availability remain defective under SR-006, while unavailable review/owner times remain null. |
| #1347 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | partly met | build/proof/historical.json contains all five complete rendered records and final_coverage=false for #1343; simulated character totals match the PR body. Avoided retries are not correctly reported under SR-006. |
| #1347 | "Complete local checks and open or reuse the draft. Run CI concurrently with independent reviews where possible." | met | The draft, exact-head CI and independent rounds coexist in build/proof/pr.json, actions.json and history.json; captured local gates are complete. |
| #1347 | "Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate. [The late P0 on #1343](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8287297938) is the regression case for retaining this step." | not met | This head is not clean and SR-013 leaves a finalization provenance bypass; no owner handoff may proceed. |
| #1347 | "Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | met | scripts/review_learning.py:607-630 and scripts/review_candidate.py:139-177 implement the guard; exact-head checks, freeze receipt and exercise evidence were inspected. Open findings still prevent a valid handoff. |
| #1347 | "After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard." | met | confirm recomputes identity and rechecks evidence/checks/base at scripts/review_learning.py:607-630; finalize-us retains --match-head-commit and the integration control covers unchanged confirmation. |
| #1347 | "On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | partly met | Changed build/head, stale approval and pending checks are pinned at tests/integration/test_review_learning.py:539; SR-013 leaves the same-head review-cycle escape. |
| #1347 | "Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | The version_sync=True branch of test_compact_archive_recovery_and_candidate at tests/integration/test_review_learning.py:539 exercises the same candidate gate without another review comment; mirrored finalize-us instructions retain the existing authorization. |
| #1347 | "A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | not met | SR-007: the complete published v2 history has changes, blocked and decision samples but no clean, invalidated or finalization assessment sample; build/proof/replay-old.json:2-48 and history.json confirm the gap. |
| #1347 | "Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | met | tests/unit/test_review_learning.py and tests/integration/test_review_learning.py contain the named protocol, recovery, privacy, remote, actor and stale-state controls; the exact-head full suite reports 35,257 passed at build/proof/v2-full7.out:71598-71599. |
| #1347 | "Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | partly met | Plain formatting corrections create no round and invalid history replays, but SR-004/SR-010 allow substantive report-boundary variants through legacy/direct validation. |
| #1347 | "Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix." | partly met | Cumulative push, blocked/invalid, metrics and CI cases exist; SR-011 changed-requirements and SR-013 same-head non-clean cases are missing. |
| #1347 | "Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | test_compact_archive_recovery_and_candidate at tests/integration/test_review_learning.py:539 covers these paths with real Git repositories and in-memory GitHub traffic; the captured full suite is green. |
| #1347 | "Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | partly met | The five-PR JSON, examples, CI observations and ADR follow-up procedure exist and simulations are labelled; actual avoided-retry measurement remains wrong under SR-006. |
| #1347 | "Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | met | The complete diff updates all named mirrors, native definitions, ADR and CLI parsers; exact-head Agent context parity is green and the full local/CI gates were inspected. |
| #1347 | "Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | partly met | Real v2 publication, independent original-validator replay and fresh retrieval exist, and the PR links both issues; SR-007 keeps the required sample-type evidence incomplete. |
| PR #1350 | "No application behavior changes." | met | The complete base..head diff touches review scripts/tests, workflows, skills and documentation only; no src/ application file changes. |

Changes that no source asks for: none. The debug case study, mirrored instruction updates and CI/document inventories are required by the linked issues and repository review rules."

## Overall verdict
Not mergeable as-is. The round-3 evidence blockers are lifted: the complete history was parsed, all 29 check runs are green on the exact head, and the frozen, replay, retrieval, baseline and CI-matrix evidence is present. SR-001, SR-002, SR-003, SR-005, SR-008, SR-009, SR-012 and SR-014 remain resolved against current source. SR-006, SR-010 and SR-013 remain partial; SR-004 and SR-011 are reintroduced at variants their round-3 closures did not cover; SR-007 remains open because genuine clean/invalidated/finalization samples and post-merge retention evidence are absent. New SR-015 is an open schema defect proven on the published decision events. These seven P0 dispositions block closure of #1345 and #1347.

## Things that are actually fine
- The exact-head evidence is unusually complete: 29/29 checks parsed green, the full suite reports 35,257 passed, perf reports 100 passed, Bandit reports zero high issues, mypy reports no regressions, and the frozen receipt/exercise bind this head.
- The original pre-PR validator replays the published v2 history with exit code 0, and fresh-repository retrieval resolves all 16 referenced objects including the superseded-head ref.
- The five-PR baseline reproduces the issue's raw conversation totals and valid/invalid verdict counts, and marks #1343 final coverage incomplete rather than synthesizing a clean result.
- The frozen exercise uses the canonical Start-Process path with faulty and passing handle controls instead of a subprocess pipe that would mask the target condition.

## Concrete problems (ranked by severity)
### P0
- **SR-004 (reintroduced)** — `scripts/review_history.py:323-332`, `scripts/review_learning.py:601-603` — Legacy publication validates evidence/learning and ranking but never requires specific impact/action for open, partial or reintroduced findings; only compact prepare does so at `scripts/review_archive.py:53-56`. Impact: blocker reports can be published without the required observed impact and actionable next step. Action: enforce these fields at both publication boundaries before any write and add legacy negative tests for every open status plus a valid control.
- **SR-006 (partial)** — `scripts/review_learning.py:277-287`, `scripts/review_learning.py:358`, `tests/unit/test_review_learning.py:860-863` — The kind filter is fixed, but visible_text still strips literal `#` and `*` inside code spans and misses shortcut reference links; the supposedly independent rendering test calls the same production function as its oracle. Missing format_retries data is also counted as zero despite known formatting failures at `build/proof/historical.json:694-704` and `:986-988`. Impact: visible sizes, simulated savings and retry measurements are wrong. Action: use an independent Markdown rendering oracle with literal-markup/reference/entity mutations, preserve unavailable retry data explicitly, and regenerate the baseline.
- **SR-007 (open)** — `build/proof/replay-old.json:2-48`, `build/proof/history.json`, `docs/09-architecture-decisions/ADR-094-review-learning.md:192-193` — Current-head CI, frozen checks, live CI matrix, five-PR JSON, original-validator replay, ten-lesson audit and fresh retrieval are now supplied, but the real v2 history contains no clean, invalidated or finalization assessment sample; post-merge evidence-ref retention is expressly unobserved. Impact: merging would close explicit acceptance items with evidence undone. Action: supply genuine sample-type publication/retrieval evidence without synthesizing history and record post-merge retention, or stop closing the issues and name a follow-up.
- **SR-010 (partial)** — `scripts/review_history.py:255-269`, `scripts/review_archive.py:44-51` — Heading validation uses raw regex lines, so a fenced code block containing the five remaining `##` titles satisfies the exact tuple and Review result check even though those sections do not exist as Markdown headings. Impact: materially incomplete reports can pass direct, legacy and compact-legacy validation instead of receiving a local formatting correction. Action: parse actual Markdown headings or restrict new input to canonical structured sections; add fenced-heading negatives for both routes while retaining permissive replay.
- **SR-011 (reintroduced)** — `scripts/review_candidate.py:16-47` — Scope declares "verified: reuse evidence on unchanged requirements" solely from covered=head and Git ancestry; it never reads an issue revision, requirements digest or updated timestamp. Impact: changed requirements on an unchanged head can incorrectly reuse a clean assessment instead of escalating. Action: bind requirements content/version into each assessment and scope decision, escalate on change, and add same-head changed/unchanged-requirements controls.
- **SR-013 (partial)** — `scripts/review_history.py:460-467`, `scripts/review_history.py:580-592` — A non-clean round pops covered but leaves approved intact, and verify_implementation_anchor checks neither current covered state nor the approved round's own base; it checks last[role].base instead. Impact: clean implementation H → changes H → clean finalization H can publish without a new clean implementation, and provenance can be attached to the wrong base. Action: store head/base/kind provenance for the approved implementation or carry and require current clean coverage at both publication boundaries; add same-head non-clean and changed-base negatives for legacy and compact routes.
- **SR-015 (open, missed)** — `build/proof/history.json:41`, `scripts/review_archive.py:43-72`, `scripts/review_history.py:398-400` — Published decision events contain only kind/proposal/decision/evidence/version/role/head/previous inside the envelope; reviewer model, harness, base, round/attempt, scope and lesson catalogue are absent, and non-assessment prepare/replay does not require them. Impact: the audit trail cannot establish the required reviewer and Git/context provenance for decisions or carries. Action: extend the v2 schema and preflight for every new event kind with those bindings and evidence references, keep v1 replay permissive, and add decision/carry refusal and valid-control tests. Earlier proven reviewed SHA: 9cba64719f700cead6a2c7fa7049849a744f324a; exposing probe: inspect the two decision records published on that head and compare their keys with #1347's schema sentence.

## Architectural smells
The implementation splits related state across `clean`, `covered`, `approved` and `last` without one provenance record, which is why scope and finalization make different claims from different subsets of history (`scripts/review_history.py:356-367`, `scripts/review_candidate.py:23-40`). Regex is also being used as a Markdown parser for both validation and measurement (`scripts/review_history.py:260`, `scripts/review_learning.py:277-287`), guaranteeing further fenced/literal variants. Finally, the evidence pack proves many gates but not the required sample matrix; file presence must not be treated as requirement coverage.

## What you'd do differently
I would define one versioned provenance object for every event and one shared publication-policy function used by legacy and compact routes, with replay as the only permissive reader. I would use a real Markdown parser for headings and visible text, bind a requirements digest into scope reuse, and make unavailable measurements explicit rather than zero. I would keep the PR draft until the genuine sample-type and post-merge retention evidence exists or the closing references are moved to a named follow-up.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "mistral-5-0-flash",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Full implementation review of PR #1350 from base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 to head 92642122e6fc8899ab4fa6ae5064635bf4eb4208: all review tooling, publication/replay, candidate handoff, CI workflows, metrics, tests and mirrored documentation; all senior rounds and supplied evidence. Nonvisual repository tooling only. Personally performed read-only file/JSON inspection; no dynamic tests or builds were run.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Inspected scripts/review_archive.py:25-80, scripts/review_history.py:235-334 and both publication call sites; applied missing/wrong-type/heading/schema variants and found SR-004, SR-010 and SR-015. Existing tests were inspected, not rerun."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Inspected scripts/review_learning.py:277-405, build/proof/historical.json and test_visible_totals_match_independent_rendering at tests/unit/test_review_learning.py:860; independently traced literal Markdown and retry totals and found SR-006."
    },
    {
      "id": "release-version-claims",
      "status": "applied",
      "evidence": "Inspected the release-version-claims lesson, ADR-094 ten-lesson audit and test_wiki_release_labels_match_the_project_version at tests/unit/test_docs_truth.py:53-79; no shipped-version claim changed in this delta and the existing pin remains present in the green inspected suite."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected the negative controls including test_scope_anchors_only_at_clean_verified_heads at tests/integration/test_review_learning.py:782 and both finalization-laundering tests at :1048 and :1100; traced same-head non-clean, changed-requirements and fenced-heading counterexamples for SR-010/SR-011/SR-013."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no commands.py, application.py or ui/panels subscription rewiring exists in this repository-tooling delta, and no indirect signal caller is affected."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no constraint solver, drag propagation or compound undo path changed. The lesson was read only for the ADR-094 ten-lesson evidence audit; no application probe is claimed."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no canvas, plant-species-assignment or geometry-apply size/species/pivot/parent change exists in scope."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no UI panel/layer incremental refresh or cached-options change exists in scope."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no UI debounce, focus, selection or form-rebuild path changed in scope."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no view3d/scene3d live geometry, mesh update or model-reuse path changed; rendered CI evidence was inspected but no visual effect is claimed."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no scene3d/view3d shader, lighting, shadow or height-variation path changed in scope."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no plant_forge/scene3d builder repeated-element, needle, shoot or crown change exists in scope."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no plant_forge/scene3d canopy-fit, growth, seasonal-part or distance-simplification change exists in scope."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified from round-3 history and current source: freeze requires clean HEAD before/after building and writes head plus build digest at scripts/review_candidate.py:70-98; candidate recomputes identity and refuses stale receipts/builds at :139-177. test_compact_archive_recovery_and_candidate at tests/integration/test_review_learning.py:539, build/proof/freeze-receipt.json:2-3 and v2-exercise-r4.out:1-2 were inspected.",
      "learning": "The existing stale-binary sensitivity check remains applicable and now has exact-head receipt evidence; no duplicate lesson is warranted."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "canonical_remote verifies fetch and push URLs at scripts/review_archive.py:130-141 and restore_objects fetches full-SHA head/base/from objects at :143-156. test_detached_clone_restores_superseded_revision at tests/integration/test_review_learning.py:673 and build/proof/retrieval.txt:1-31 were inspected; all 16 referenced objects and the superseded ref are retrievable.",
      "learning": "Canonical identity and missing-object recovery are enforced and demonstrated; no new lesson is warranted."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "archived loads and reconciles evidence before summary/history/verification at scripts/review_learning.py:189-214, with comment verification at scripts/review_archive.py:240-250. test_tail_blocks_first_migration at tests/unit/test_review_learning.py:596 covers summary, verify-pr, history, handoff and confirm refusal.",
      "learning": "The first-v2-tail escape is closed at the shared reader; no additional lesson is warranted."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "reintroduced",
      "origin": "first",
      "impact": "Legacy publication can emit open, partial or reintroduced blockers without structured observed impact and actionable next step, violating the reporting contract and weakening the compact verdict's fallback text.",
      "action": "Require specific impact/action at the shared direct/legacy and compact publication boundaries before any archive or comment write; add legacy negatives for every OPEN status and a valid control.",
      "evidence": "Round 3 marked this resolved at structured preflight, but current prepare alone enforces impact/action at scripts/review_archive.py:53-56. validate_round checks only evidence/learning/ranking at scripts/review_history.py:323-332, and legacy execute calls it before publish at scripts/review_learning.py:601-603. Related heading residue is tracked in SR-010.",
      "learning": "The selected input/boundary check pinned only the structured route and missed the legacy publication boundary; improve that existing check and its sensitivity matrix rather than adding a duplicate lesson."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete diff and mirrored .agents/.claude skills use ADR-094 scope and concise archived verdicts; docs/07-deployment-view/README.md:307-340 inventories the split workflows. test_workflow_inventory_and_scope_language and test_documented_ci_inventory_matches_workflow_keys were inspected, with exact-head context parity green.",
      "learning": "The authoritative workflow and drift guards remain consistent; no additional narrative document is warranted."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "impact": "Visible/raw size comparisons, simulated savings and formatting-retry outcomes can be materially wrong, so the required outcome measurements are not reliable.",
      "action": "Use an independent Markdown rendering oracle with literal-code, shortcut-reference, numeric-entity and nested-destination mutations; never call the production renderer as its own control. Represent missing retry history as unavailable rather than zero, plant fresh wrong totals in human and machine outputs, and regenerate the five-PR baseline.",
      "evidence": "The implementation/finalization kind filter now holds at scripts/review_learning.py:361-363. However visible_text at :277-287 removes literal #/* in code spans and does not render shortcut references; test_visible_totals_match_independent_rendering computes its 'independent' value with the same rl.visible_text at tests/unit/test_review_learning.py:860-863. observations defaults missing format_retries to zero at scripts/review_learning.py:358 although build/proof/historical.json:694-704 and :986-988 contain formatting failures with format_retries=0.",
      "learning": "The figures and sensitivity checks were selected, but the new oracle is self-referential and no fresh wrong retry-availability fixture exists; improve those checks rather than adding another metrics lesson."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "impact": "Merging would close #1345 and #1347 while explicit sample-type and retention acceptance evidence remains undone, despite the newly supplied current-head gates.",
      "action": "Supply genuine clean, invalidated and finalization publication/retrieval samples without synthesizing history, and record evidence-ref retention after the first merged v2 PR; otherwise remove the closing references and name the follow-up.",
      "evidence": "The pack now proves 29/29 exact-head checks, frozen smoke/self-test, the live CI matrix, complete five-PR JSON, original-validator exit 0, the ten-lesson audit and 16-object fresh retrieval. But the complete history parsed from build/proof/history.json and build/proof/replay-old.json:2-48 contains only changes rounds 1/2, blocked round 3, decisions and an ordinary CI comment—no clean, invalidated or finalization assessment. docs/09-architecture-decisions/ADR-094-review-learning.md:192-193 also states post-merge retention remains unobserved.",
      "learning": "This remains an evidence gate, not a request to infer execution from filenames or manufacture historical events; the supplied evidence resolves only the enumerated technical gates."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete current base..head diff was inspected; the round-1 formatting-only hunks have not recurred, and remaining changes are functional, tests or required mirrored workflow documentation.",
      "learning": "Diff hygiene holds and no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:101-136 generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts with OGP_SELFTEST_LOG. test_exercise_uses_canonical_no_inherited_handle_launch at tests/integration/test_review_learning.py:976 and test_frozen_launch_handle_controls at :1019 provide faulty/passing controls; build/proof/v2-exercise-r4.out:1-2 records smoke 124 and self-test 0 on the receipt-bound build.",
      "learning": "The canonical no-inherited-handle condition is now exercised in code, tests and captured evidence; the existing sensitivity lesson suffices."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "impact": "A report whose required sections exist only inside a fenced code block can be published as structurally valid, so presentation validation no longer guarantees a complete professional assessment.",
      "action": "Parse actual Markdown headings or restrict new publications to canonical structured sections; add fenced-heading and fenced-verdict negatives for direct, legacy and compact-legacy routes while preserving historical replay tolerance.",
      "evidence": "Plain extra headings are now refused by test_validate_round_extra_heading_and_replay_tolerance at tests/unit/test_review_learning.py:821 and test_legacy_publish_refuses_extra_heading_preamble at tests/integration/test_review_learning.py:1153. But scripts/review_history.py:255-269 and scripts/review_archive.py:44-51 use re.findall(r'^## (.+)$') and raw splitlines, which count fenced headings and a fenced Review result as real content.",
      "learning": "The selected sensitivity check covered plain preambles but not Markdown fence context; improve the existing boundary check with parser-aware variants."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "reintroduced",
      "origin": "new-evidence",
      "impact": "An owner can change requirements without changing the head and the CLI will still recommend verified reuse, allowing affected behavior to escape the required cumulative review.",
      "action": "Bind a requirements content digest or immutable issue revision into every assessment and scope decision; escalate on any change and add same-head changed-requirements and unchanged-control tests.",
      "evidence": "Round 3 verified blocked/invalid/changed-base anchors, but scripts/review_candidate.py:39-40 now returns 'verified: reuse evidence on unchanged requirements' solely when history.covered[role]==head. No requirement body, comment revision, digest or timestamp is an input to scope at :16-47, despite #1347 explicitly naming changed requirements.",
      "learning": "The existing scope check proved Git ancestry but treated an unsupported requirements claim as fact; extend the same check and its fixture matrix rather than creating a parallel scope mechanism."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:526-580 interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata. test_history_full_interleaves_chronologically at tests/unit/test_review_learning.py:746 pins an ordinary comment between rounds; the complete current history parsed into 21 chronological rows including the ordinary CI-matrix comment.",
      "learning": "Full history now preserves chronology and immutable identity; no further lesson is warranted."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "impact": "Incomplete or superseded role evidence can support finalization and exact-candidate readiness without a current clean implementation/carry and with ambiguous base provenance.",
      "action": "Store the approved implementation/carry head, base and kind as one provenance record; require current clean covered state and that record's base at both publication boundaries. Add clean→changes→finalization same-head and approved-base-versus-latest-base negatives for legacy and compact routes.",
      "evidence": "The prior bypass-finalization fixtures are refused, but record pops only covered on non-clean verdicts and leaves approved unchanged at scripts/review_history.py:460-467. verify_implementation_anchor at :580-592 checks approved=head and last[role].base, not covered state or the approved round's base. Thus clean implementation H → changes H → clean finalization H passes the anchor check when all prior findings are marked resolved/refuted.",
      "learning": "The new anchor pins prior finalization laundering but misses latest-verdict and approved-base variants; improve the existing sensitivity check and keep enforcement at publication boundaries."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "require_current_base checks PR baseRefName, canonical remote master and head ancestry at scripts/review_learning.py:123-133. Compact calls it before Archive.append/comment creation at :232-237 and legacy calls it before publish at :602-603. test_publish_refuses_stale_base at tests/integration/test_review_learning.py:937 advances canonical master and includes a fetched/merged passing control.",
      "learning": "Current-master publication refusal holds at both routes; the separate approved-round provenance residue is tracked in SR-013 rather than hidden here."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "open",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Inspect the two decision assessments published on 9cba6471 in build/proof/history.json and compare their inner keys with #1347's versioned-schema sentence; then submit the same shape through non-assessment prepare/replay and observe that model, harness, base, round/attempt, scope and catalogue are not required.",
      "impact": "Decision and carry audit records cannot establish the required reviewer model/harness, exact base, attempt, scope or lesson catalogue, undermining provenance, reconstruction and role/kind measurement.",
      "action": "Extend the v2 event schema and preflight to require repository/PR envelope plus role, kind, round/attempt, model, harness, base, head, scope, result, catalogue, evidence references, previous digest and content digest for every new event kind; keep v1 replay permissive and add decision/carry negative and valid-control tests before any write.",
      "evidence": "The real decision record at build/proof/history.json:41 contains only kind/proposal/decision/evidence/version/role/head/previous in its inner JSON; repository/PR/publisher/digest exist only in the outer envelope. scripts/review_archive.py:43-72 applies assessment-specific defaults/validation and merely rejects verdict on other kinds, while scripts/review_history.py:398-400 dispatches decision/carry without requiring the missing bindings. The same defect was present in the two decision records available on the earlier proven reviewed head 9cba6471.",
      "learning": "The whole-input-boundary lesson was selected but its fixture matrix covered assessments only; improve that existing lesson and deterministic schema tests rather than adding a duplicate reporting lesson."
    }
  ],
  "proposals": [
    {
      "file": "input/boundary.md",
      "action": "improve",
      "reason": "SR-004, SR-010 and SR-015 show that legacy, fenced-heading and non-assessment inputs bypass the structured boundary. The existing whole-input check was selected but did not exercise these entry points. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Publish decision and carry events through both protocols with missing model, harness, base, round/attempt, scope, catalogue or evidence references and require refusal before any write; keep v1 replay permissive.\n- Put the remaining required `##` headings and Review result inside a fenced block in an otherwise valid legacy report and require direct validation and both publication routes to refuse it; require open findings without specific impact or action to be refused by legacy publication too.\n\nAmend ## Expected with:\nEvery new-event schema and presentation variant is refused at the correct boundary before any archive or comment write, while historical replay remains permissive.\n"
    },
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-011 and SR-013 survived the current clean-anchor fixtures through changed requirements on an unchanged head and a same-head non-clean assessment after an approved implementation. These are variants of the existing scope/finalization checks. Evidence: https://github.com/cofade/open-garden-planner/pull/1350.",
      "text": "Amend ## Check with:\n- After a clean implementation on head H, record a changes assessment on the same H and require both finalization routes to refuse until a new clean implementation or verified carry exists; repeat with the approved implementation base different from the latest event base.\n- Keep head and base unchanged while changing the linked requirements and require scope to escalate instead of reporting verified reuse; include an unchanged-requirements control.\n\nAmend ## Expected with:\nFinalization requires current clean implementation/carry provenance with its own base, and scope reuse requires unchanged requirements as well as unchanged Git identity.\n"
    },
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows a self-referential rendering oracle and false-zero retry availability in the regenerated baseline. The existing numerical-reproduction check owns both mechanisms. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and build/proof/historical.json.",
      "text": "Amend ## Check with:\n- Compare visible totals with an independently rendered oracle for literal markup in code spans, shortcut reference links, numeric entities and nested destinations; never call the production renderer as its own control.\n- Replay historical formatting failures with no format_retries field and require an explicit unavailable value rather than zero; plant a fresh wrong retry total in both human and machine outputs.\n\nAmend ## Expected with:\nVisible sizes match independent rendering and missing retry data remains unavailable instead of being reported as a measured zero.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "92642122e6fc8899ab4fa6ae5064635bf4eb4208",
  "previous": "21222cec588c0797681190361211546bb17296fa9be112cc01aced2ed12fbe7b",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "05763805ff96cb0374d0e8ded20e3d1e992c71447aca5fb5f7484e3f46b55fb4",
  "round": 4,
  "skill": "ogp-review-learning"
}
```