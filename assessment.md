## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the supplied full REST issue export; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the supplied full REST issue export; comments array empty.
- PR #1350 title, body, commits and closing references — author's claims — read through the supplied full REST PR export; closing references are exactly #1345 and #1347, matching the declared scope and commit messages.
- #1352 owner decisions D1 and D8 — context only — supplied in the review brief and PR body; no independent issue export was supplied and no requirement is inferred from it beyond the recorded review-wave and app-code-free waivers.
- `.claude/agents/senior-reviewer.md`, `.agents/skills/ogp-review-learning/SKILL.md` and `AGENTS.md` — read completely before the diff; `suggest.json` and `scope.json` supplied the exact base, head, catalogue and full behavioral index; all four suggested references were read, plus the three lesson files named by the ten-update audit.
- Complete `build/proof/diff.txt` for base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40..head 1e9f9e45c955a7a19162d2a2c32d6325d11d1a96, current review scripts, workflows, tests and mirrored documentation.
- `checks.txt`, `actions.json`, `ci-matrix.json`, `ci-matrix-notes.md`, `historical.json`, `v2-baseline9.out`, `replay-old.txt`, `retrieval.txt`, `adr094.md`, `v2-full10.out`, `v2-bandit-r7.out`, `v2-type-r7.json`, `freeze-receipt.json`, `v2-freeze-r5.out/.err` and `v2-exercise-r5.out/.err` — inspected as evidence, not personally executed.
- `history.json` and `replay-old.json` — read only after the independent assessment; all six published rounds were compared through their full assessments and compact verdicts. The file reader truncated one long round-5 line after its findings, so that round's compact verdict supplied the remaining tail cross-check; no unread content is relied on.

| Source | Requirement | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews."<br>"Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | not met | This round reintroduces P0 SR-006, so the exact head is not clean and no checklist may issue. `scripts/review_candidate.py:150-195` correctly refuses handoff without finalization. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | deferred | Owner testing is not yet due. `scripts/review_candidate.py:82-110,150-195` binds head and build identity; D8 records the app-code-free waiver and the cumulative diff contains no bundled application input change. |
| #1345 | "3. Wait for all required CI checks and both frozen-executable checks on that head." | deferred | `checks.txt:1-27` honestly records pending main CI under D1; finalization and branch protection remain the enforcement points. The receipt-bound 6ee8692c smoke/self-test evidence is accepted only under D8 for this app-code-free delta. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | `scripts/review_learning.py:715-740` revalidates rather than creating a review; `test_compact_archive_recovery_and_candidate` checks stable review counts after confirmation. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | met | `test_compact_archive_recovery_and_candidate` covers changed head/build, replacement implementation and finalization, stale approval and pending checks. The current SR-006 cycle remains open and is not represented as complete. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | `AGENTS.md:229-243` and `.agents/skills/finalize-us/SKILL.md:27-65` retain owner authority; D8 is a recorded PR-specific waiver, not a general removal of sovereignty. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | partly met | The named mirrors and CLI changed and captured context gates are green, but ADR-094's rendered-visible-text claim is contradicted by SR-006 at `scripts/review_learning.py:355-359,370-376`. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows." | met | One PR closes both issues and `History.verify` supplies the shared readiness decision at `scripts/review_history.py:632-655`; no second readiness workflow was added. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | met | Direct finalization, role evidence, owner confirmation and required checks remain mandatory; no round cap or metric-driven approval was added. |
| #1347 | "Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | The complete diff contains review tooling, workflows, tests and documentation only; no application-source, duration-threshold or historical-comment rewrite was found. |
| #1347 §1 | "Generate the PR comment deterministically from the validated record. Keep the full PR history readable in chronological order. Preserve a new event for each independent verdict. Never silently replace an earlier conclusion." | met | `scripts/review_archive.py:140-177` renders deterministically and `scripts/review_learning.py:635-683` reconstructs one chronology with archive identity. |
| #1347 §1 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | `test_compact_large_history_format_and_privacy` pins the raw ceiling and bounded marker, but SR-006 proves the visible measurement is wrong for literal punctuation and can abort on malformed numeric entities. |
| #1347 §1 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | met | `scripts/review_lessons.py:117-125` and all three publication routes enforce specific distinct impact/action for every OPEN status; compact rendering retains IDs, severity, evidence links and all blockers. |
| #1347 §1 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact." | met | Full assessments remain in immutable Git blobs; compact comments contain only the verdict summary and links. |
| #1347 §1 | "Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | partly met | This review expressly labels every capture as inspected rather than executed, but SR-006 leaves the implementation's visible counts unreliable. |
| #1347 §2 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost." | deferred | ADR-094 records Git-ref storage, alternatives, cost and rollback; `retrieval.txt:1-45` demonstrates fresh canonical retrieval and recovery tests exist. Post-merge ref retention remains the explicit ADR-094 addendum-2 follow-up. |
| #1347 §2 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | met | `scripts/review_archive.py:92-114` and `scripts/review_learning.py:250-297` bind current new-event provenance; SR-011, SR-014 and SR-015 residuals are resolved and older malformed records remain replay-only. |
| #1347 §2 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | met | Immutable previous records, explicit current findings and `history --full` preserve every round and ordinary comments without rewriting old assessments. |
| #1347 §2 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | `scripts/review_archive.py:38-50,140-177` supplies privacy screening and immutable links; `retrieval.txt:1-45` verifies the machine path and this review contains no transcript or absolute local path. |
| #1347 §2 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | met | Canonical remote checks, expected-parent leases, object restoration, exact comment reconciliation and event-base guards are present; `test_tail_blocks_first_migration`, `test_compact_archive_recovery_and_candidate` and `test_legacy_route_binds_event_base_for_non_assessment_kinds` pin the negative paths. |
| #1347 §2 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | Mixed replay and ADR rollback remain; `replay-old.txt:1-7` records the independent pre-PR validator replaying the entire published v2 history with exit code 0. |
| #1347 §3 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication." | met | Structured sections, canonical preparation, exact headings and field-specific refusals are implemented at `scripts/review_archive.py:21-137`. |
| #1347 §3 | "Generate the canonical format or request a local correction. No fresh code review for presentation alone." | met | `scripts/review_history.py:105-134` recognizes valid fence boundaries and new-publication routes refuse fenced structure while replay retains historical tolerance; the named fence pins were inspected. |
| #1347 §3 | "Ask the reviewer to correct or substantiate the specific claim on the same head. Keep the result pending. Never invent evidence or silently change severity or meaning." | met | `validate_round` preserves IDs, severities, origins and citation requirements; this review uses source-level counterexamples and does not alter prior severity or meaning. |
| #1347 §3 | "Have the responsible independent reviewer run and assess the missing check. Reopen affected conclusions if the result changes." | met | Missing proof is not invented or marked clean; the SR-006 conclusion is reopened from current source and captured results are clearly separated from personal execution. |
| #1347 §3 | "Invalidate the affected pass, record the reason, require a fresh independent assessment." | met | Invalid replay revokes coverage and anchors at `scripts/review_history.py:436-453`; compact publication rejects unsanitized original reports. |
| #1347 §3 | "Append a linked correction or invalidation. Retain the original sanitized record and recompute readiness." | met | The append-only chain retains prior events and readiness is recomputed from current anchors rather than editing history. |
| #1347 §3 | "The last case must remain a substantive failure. Count formatting retries separately from independent reviews. The coordinator must never complete missing reviewer work on the reviewer's behalf." | met | Verdict metrics are restricted to implementation/finalization and missing retry history is explicitly unavailable in `v2-baseline9.out`; this review performed no coordinator repair. |
| #1347 §4 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | Both issues were read before the complete diff and history afterward; all prior IDs and related variants were checked. The delta is nonvisual, so no 3D assessment was triggered. |
| #1347 §4 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | met | `scope.json` selects the full delta; `scripts/review_candidate.py:17-67` anchors only at clean verified state and escalates changed base or requirements. |
| #1347 §4 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | met | `scripts/review_history.py:507-531,632-709` requires current clean implementation/carry provenance with matching head, base and requirements; bypass finalization remains readable but cannot satisfy readiness. |
| #1347 §4 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | met | Complete exports and read-only source inspection were available and support a changes verdict; no personal execution is claimed and no clean verdict depends on unavailable proof. |
| #1347 §5 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix." | met | Both workflows, required contexts and the check verifier were inspected; ADR-094 and `ci-matrix.json` document the event-to-job split. |
| #1347 §5 | "Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | Main CI triggers only open/synchronize/reopen while context handles edits and labels in a distinct concurrency group; the live matrix records metadata leaving main CI untouched. |
| #1347 §5 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout." | met | `test_metadata_cannot_cancel_code_or_mask_required_checks` and latest-attempt tests pin refusal; `checks.txt` reports the exact head's pending state honestly rather than masking it with stale success. |
| #1347 §5 | "Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | met | `ci-matrix.json`, `ci-matrix-notes.md:1-28` and `actions.json` record the live sequences and legitimate rerun; automated pins cover failed/cancelled/skipped/pending masking cases. |
| #1347 §6 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality." | partly met | Many deterministic pins exist, but SR-006 escaped the selected figures and sensitivity checks through literal punctuation and malformed numeric entities; the proposals improve those existing checks rather than adding a parallel lesson. |
| #1347 §6 | "Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | `adr094.md:149-156` records the 6/3/1 dispositions, named deterministic owners and residual judgment gaps; all three lesson files and `test_wiki_release_labels_match_the_project_version` were inspected, with no unrelated application fix in the diff. |
| #1347 §6 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | met | `observations` and `test_reintroduced_metrics_and_unavailable_times` cover categories, heads, role/kind counts, invalid reasons, dispositions and late-head relations; invalid events no longer contribute verdict metrics. |
| #1347 §6 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | met | The regenerated baseline preserves v1 rates, current dispositions, origins and explicit unavailable values; this review supplies all fifteen prior IDs with preserved severity and origin. |
| #1347 §6 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | not met | SR-006: `scripts/review_learning.py:371` deletes literal `#`, `>`, `*`, `_` and `~` without Markdown context, and `:355-359,370-376` sends regex-matched malformed or out-of-range numeric entities to `int()`/`chr()` without validation. Raw sizes and interval unions exist, but visible sizes and summary availability are not reliable. |
| #1347 §6 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | partly met | `historical.json` and `v2-baseline9.out` contain all five records, 40 simulated verdicts, explicit retry-unavailable values and #1343 `final_coverage: false`; SR-006 prevents endorsing every visible-size comparison. No historical clean result was synthesized. |
| #1347 §7 | "1. Complete local checks and open or reuse the draft. Run CI concurrently with independent reviews where possible." | met | The draft and Actions records coexist with independent rounds; `v2-full10.out:71638` reports 35,277 passed, 373 skipped, 9 xfailed and 261 subtests passed, inspected rather than rerun. |
| #1347 §7 | "2. Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate." | not met | SR-006 is reintroduced and open, so this head has no clean implementation assessment and direct finalization is not yet due. |
| #1347 §7 | "3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | deferred | The guard and identity receipt exist at `scripts/review_candidate.py:82-110,150-195`, but the open finding, pending CI and owner sequence mean handoff is not yet due; D1/D8 are recorded rather than hidden. |
| #1347 §7 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard." | met | `confirm` rechecks identity, evidence, base, head and CI without creating a review; `finalize-us` retains the merge-head guard. |
| #1347 §7 | "5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | met | `test_compact_archive_recovery_and_candidate` covers changed build/head, stale approval, pending checks and replacement reviews; confirmation itself publishes no review. |
| #1347 §7 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | The version-sync branch of `test_compact_archive_recovery_and_candidate` and `.agents/skills/finalize-us/SKILL.md:152-164` preserve independent reviews and the existing mechanical authorization. |
| #1347 acceptance | "Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | met | The unit/integration files contain the named protocol, recovery, privacy, remote, actor and stale-state controls; the captured exact-head full suite is green. |
| #1347 acceptance | "Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | met | Plain formatting corrections create no round, `unable` coverage blocks clean, and the baseline preserves #1338 invalid reasons and decisions without synthesizing a clean result. |
| #1347 acceptance | "Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix." | met | Scope, cumulative-push, blocked/invalid, finalization, metrics and live CI cases were inspected, including valid controls. |
| #1347 acceptance | "Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | `test_compact_archive_recovery_and_candidate` covers the named transitions and stable comment counts after confirmation; it was inspected in the green captured suite, not personally executed. |
| #1347 acceptance | "Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | partly met | The baseline, real package history, CI observations, simulated labels and ADR follow-up procedure exist; SR-006 leaves visible-size and simulated-saving measurements unreliable. |
| #1347 acceptance | "Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | partly met | The named documents, mirrors, native definitions and CLI parsers changed and captured parity/citation gates are green, but ADR-094's visible-rendering claim conflicts with the SR-006 source behavior. |
| #1347 acceptance | "Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | Real v2 publication/history, independent original-validator replay, fresh retrieval, ADR transition/rollback and this fresh independent assessment exist; both issues are linked. |
| #1347 acceptance | "A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | deferred | Changes, blocked and decision samples plus fresh retrieval exist. Genuine clean/invalidated/finalization samples remain future process outcomes under the brief, not synthesized history or a newly inferred code defect; post-merge retention remains the named follow-up. |

Changes that no source asks for: none. The debug case study, mirrored instruction updates and CI/document inventories are required by the linked issues and repository review rules; no unrequested application behavior change was found.

## Overall verdict
Not mergeable as-is. The round-6 SR-004, SR-011 and SR-014 fixes are present with negative and valid-control pins, and the other round-1 through round-5 dispositions hold on this head. SR-006 is nevertheless reintroduced: visible_text deletes literal punctuation without Markdown context and malformed numeric entities can abort summary, so the closing measurement contract still has direct counterexamples. A fresh fix and independent implementation review are required before finalization or handoff. Pending current-head CI is not counted as a defect under D1; all local and frozen results mentioned here are inspected captures, not personal executions.

## Things that are actually fine
- The evidence archive uses canonical remotes, immutable Git objects, expected-parent leases and exact comment reconciliation; fresh retrieval and independent old-validator replay are substantive proof, not just filenames.
- The CI split preserves required check names and exact-head verification while separate concurrency groups keep metadata events from cancelling the code suite.
- Candidate receipts bind the reviewed head and bundle digest, and the finalization anchor now requires matching head, base and requirements rather than generic clean coverage.

## Concrete problems (ranked by severity)
### P0
- **SR-006 (reintroduced) — `scripts/review_learning.py:355-359,370-376`** — The entity-order fix works for valid protected entities, but the renderer still removes every `#`, `>`, `*`, `_` and `~` without determining whether it is Markdown markup. Thus `C#` and `5 > 3` lose visible characters. The entity regex also accepts malformed decimal forms such as `&#abc;` and out-of-range values such as `&#1114112;`; `int()` or `chr()` then raises instead of preserving the specified literal/replacement text, so an ordinary PR comment can make summary fail. **Impact:** visible/raw sizes and simulated savings are wrong, and summary availability depends on unrelated comment text, violating the closing measurement contract. **Action:** use a real CommonMark renderer or a context-aware tokenizer, handle invalid numeric references according to the specification, and add independent literal-punctuation, malformed-entity and out-of-range cases with valid controls in both human and machine outputs. Regenerate the baseline and pin a planted wrong total that fails.

## Architectural smells
Regex substitution is still serving as the Markdown renderer. Protecting entities before a global punctuation deletion fixes one ordering bug but cannot distinguish markup from literal text, and unvalidated numeric conversion puts unrelated comment content on the summary's failure path. Another regex-order patch would be surface compliance; the measurement boundary needs parser semantics and negative oracle coverage.

## What you'd do differently
Use a real CommonMark renderer or a context-aware tokenizer for visible text, with malformed and out-of-range numeric references handled according to the specification rather than uncaught conversion errors. Add independent literal-punctuation and malformed-entity fixtures to the existing figures and sensitivity checks, demonstrate wrong totals in human and machine outputs, regenerate the baseline, rerun the gates and obtain a fresh implementation review before finalization.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "mistral-5-0-flash",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Senior implementation round 7 for PR #1350, base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head 1e9f9e45c955a7a19162d2a2c32d6325d11d1a96. Read-only behavioral assessment of the complete cumulative repository-tooling, publication, candidate-handoff, CI, metrics, tests and mirrored-workflow delta, including every prior disposition and related input/rendering variants. Nonvisual: no application source, asset, dependency or rendered procedure changed. Direct file reads only; no shell commands, tests, builds, publication, delegation, edits or commits were performed. Every gate result is inspected evidence, not a personal execution.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced missing fields, multiword generic text, prepared-envelope changes, stale event/CLI bases and every publication route through `scripts/review_lessons.py:117-125`, `scripts/review_archive.py:92-114` and `scripts/review_learning.py:297,707-715`. `test_specific_refuses_multiword_generic_vocabulary`, `test_prepare_refuses_stale_prepared_envelope` and `test_legacy_route_binds_event_base_for_non_assessment_kinds` were inspected in the captured green suite, not personally run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Recomputed the 40-verdict and 45,049-simulated-character totals from the PR export and complete baseline; inspected `scripts/review_learning.py:325-378`, `test_visible_text_code_spans_shortcuts_and_numeric_entities`, `test_visible_totals_match_independent_rendering_oracle` and `test_reintroduced_metrics_and_unavailable_times`. SR-006 supplies fresh literal-punctuation and malformed-entity counterexamples; no numerical harness was personally run."
    },
    {
      "id": "release-version-claims",
      "status": "applied",
      "evidence": "Read the lesson and ADR-094 6/3/1 audit and inspected `test_wiki_release_labels_match_the_project_version` at `tests/unit/test_docs_truth.py:53-79`. No project version, tag or shipped-version claim changed in this delta; the existing pin remains present in the inspected green suite."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected `test_metadata_cannot_cancel_code_or_mask_required_checks`, `test_compact_archive_recovery_and_candidate`, `test_outside_fences_commonmark_syntax`, `test_anchor_base_mismatch_and_same_head_changes_revoked` and the round-6 negative controls. SR-006 identifies faulty rendering variants those guards do not catch; the exact-head captured suite reports 35,277 passed and was not personally executed."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "The complete diff changes no commands.py, application.py or UI-panel signal subscription and no deduplication mechanism; no indirect signal caller is affected."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "No constraint solver, drag propagation, compound undo or carried-child implementation changed. The lesson was read only for the issue's requested ten-update evidence audit."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "No canvas, plant-species-assignment, geometry-apply, size, species or parent-pivot behavior changed in the complete diff."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "No UI-panel incremental refresh, cached options or layer-choice behavior changed in the complete diff."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "No debounce, focus, selection or form-rebuild behavior changed; review_history.selection is lesson-catalogue selection, not a pending UI edit."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d, view3d, live geometry, mesh update or model-reuse source changed; workflow prose and review scripts have no rendered-frame effect."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "No scene3d, view3d, shader, lighting, shadow or height-variation implementation changed in the complete diff."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "No plant-forge or scene-builder repeated-element, needle, shoot or crown implementation changed in the complete diff."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "No canopy-fit, growth, seasonal-part or level-of-detail implementation changed in the complete diff."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_candidate.py:82-110,150-195` requires a clean exact HEAD, writes a head-plus-build receipt and revalidates that identity at handoff/confirm. `test_compact_archive_recovery_and_candidate` contains stale-head/build refusals and fresh controls; `freeze-receipt.json` and `v2-exercise-r5.out:1-2` were inspected, with D8 limited to this app-code-free delta.",
      "learning": "Resolved in current code: build provenance is bound to the candidate rather than inferred from a hash alone. The existing stale-binary sensitivity check remains sufficient."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_archive.py:183-205` checks canonical fetch/push remotes and restores referenced head/base/from objects. `test_detached_clone_restores_superseded_revision` and `test_wrong_push_remote` were inspected; `retrieval.txt:1-45` reports all 30 referenced objects retrieved and typed from the canonical remote.",
      "learning": "Resolved in code and supplied retrieval evidence: repository identity and missing-object recovery no longer rely on digest equality. No additional storage lesson is warranted."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_learning.py:213-237` loads and reconciles the archive before summary, history and verification; `test_tail_blocks_first_migration` requires summary, verify-pr, history, handoff and confirm to reject an unreconciled first tail, and `test_compact_archive_recovery_and_candidate` covers exact retry recovery.",
      "learning": "Resolved at the shared reader: an incomplete first v2 publication cannot be ignored in favor of older clean v1 evidence. The existing recovery pin is sufficient."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_lessons.py:117-125` checks the GENERIC phrases before word count and refuses text whose content words are all generic complaint/fix vocabulary. Direct, legacy and compact routes apply it to every OPEN status; `test_specific_refuses_multiword_generic_vocabulary`, `test_legacy_route_refuses_multiword_generic_impact_action` and `test_compact_route_refuses_multiword_generic_impact_action` include specific valid controls.",
      "learning": "Resolved for the reported multiword placeholder escape on every route. Word count still does not prove specificity and coordinator semantic review remains authoritative; no broader semantic claim is made."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete diff and mirrored `.agents`/`.claude` skills use ADR-094 scope and concise archived verdicts; `docs/07-deployment-view/README.md:307-340` and both workflows agree with the split inventory. `test_workflow_inventory_and_scope_language` and `test_documented_ci_inventory_matches_workflow_keys` remain present.",
      "learning": "Resolved for the reported CI inventory and review-scope drift. The authoritative workflow and drift guards are sufficient; no additional narrative document is warranted."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "reintroduced",
      "origin": "first",
      "evidence": "Round 6 marked the reported entity-order and oracle residuals resolved, and those narrow pins still hold. Current `scripts/review_learning.py:371` nevertheless deletes literal punctuation without Markdown context, so `C#` and `5 > 3` are miscounted. `:355-359,370-376` also accepts malformed decimal entities such as `&#abc;` and out-of-range values such as `&#1114112;` before unguarded `int()`/`chr()` conversion, allowing an ordinary comment to abort summary. Existing tests do not plant these variants.",
      "impact": "Visible character totals delete literal punctuation and malformed numeric entities can abort summary on an ordinary comment, corrupting visible/raw comparisons and simulated savings and making measurement availability depend on unrelated comment text.",
      "action": "Use a CommonMark renderer or context-aware tokenizer and handle invalid numeric references according to the specification. Add independent literal-punctuation, malformed-entity and out-of-range regressions with valid controls in human and machine outputs, then regenerate the baseline and demonstrate a planted wrong total failing.",
      "learning": "Reintroduced: the selected figures and sensitivity checks proved valid entity ordering but did not cover literal punctuation or invalid numeric references. Improve those existing checks and their independent oracles rather than adding a duplicate metrics lesson."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "The pack supplies the live CI matrix, complete five-PR baseline, original-validator exit 0, aggregated 6/3/1 ten-lesson audit with named pins, 30-object fresh retrieval and captured gates. `checks.txt` honestly records pending current-head CI under D1; the 6ee8692c frozen smoke 124/self-test 0 evidence is accepted for this app-code-free delta under D8. Genuine clean/finalization samples remain future process outcomes and post-merge ref retention remains the named ADR-094 addendum-2 follow-up.",
      "learning": "Resolved for this round's evidence gate under the recorded owner decisions. No not-yet-existing clean round is treated as an implementation defect or fabricated, and missing future events are not misreported as executed proof."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete current base..head diff was reinspected; the round-1 formatting-only hunks have not recurred. Remaining changes are functional, test-related or required mirrored workflow documentation.",
      "learning": "Resolved as diff hygiene; no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_candidate.py:113-147` generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts with OGP_SELFTEST_LOG. `test_exercise_uses_canonical_no_inherited_handle_launch` and `test_frozen_launch_handle_controls` provide faulty and passing controls; `v2-exercise-r5.out:1-2` records smoke 124 and self-test 0 on the receipt-bound build.",
      "learning": "Resolved in code and test design: the canonical no-inherited-handle condition is exercised rather than masked by a subprocess pipe. The existing sensitivity lesson suffices."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_history.py:105-134` recognizes only valid fence openers/closers with matching character, sufficient length, at most three spaces and trailing spaces/tabs only. `test_outside_fences_commonmark_syntax` and `test_fenced_headings_and_verdict_are_not_structure` cover info-string, mismatched, shorter, indented and trailing-text variants while preserving replay tolerance.",
      "learning": "Resolved for the reported nonclosing-fence and fenced-structure variants; the existing input-boundary check now has parser-aware negative controls."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_archive.py:92-114` refuses a prepared repository/PR/requirements mismatch before writing, preserves byte-identical unchanged retries and binds base/catalogue from boundary values. `scripts/review_history.py:507-531` preserves a finalization anchor only when head, base and requirements match. `test_prepare_refuses_stale_prepared_envelope`, `test_finalization_anchor_requires_matching_requirements` and `test_compact_publish_refuses_r1_preflighted_report_under_r2` pin the negative and control paths.",
      "learning": "Resolved for the stated prepared-input and finalization-anchor contract. Fresh JSON author input remains bound at publication and older history remains readable; no parallel scope mechanism is needed."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_learning.py:635-683` interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata and chronological sorting. `test_history_full_interleaves_chronologically` includes an ordinary owner comment between rounds, and the supplied history preserves that sequence.",
      "learning": "Resolved in current code: full history preserves one chronology and immutable event identity. No further retrieval lesson is warranted."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_history.py:507-531` revokes anchors on new rounds and preserves only a matching clean-finalization anchor; `:632-655` requires that anchor's head, base and requirements in addition to coverage. `test_anchor_base_mismatch_and_same_head_changes_revoked` covers preservation and historical bypass refusal, and `test_finalization_anchor_cannot_be_laundered_legacy/compact` covers both publication routes.",
      "learning": "Resolved for the reported historical-bypass and same-head revocation cases. Replay remains readable without satisfying readiness, and requirements-specific preservation is verified under SR-011."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "Compact publication calls `require_current_base` with the event base at `scripts/review_learning.py:297`; the legacy route requires a full-SHA event base and checks it before publish at `:707-715`, never the CLI base string. `test_legacy_route_binds_event_base_for_non_assessment_kinds` includes format, stale-event-base/current-CLI-base and valid controls, while `test_multi_round_cli` carries resolved bases on decision and carry events.",
      "learning": "Resolved on both publication routes for every event kind. The shared current-master guard now examines record metadata rather than trusting CLI metadata."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "resolved",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Supply author-fake base, catalogue and round values through non-assessment prepare/compact publication, inspect the exported record and retry the identical canonical report.",
      "evidence": "`scripts/review_archive.py:104-114` overwrites base/catalogue from boundary values and preserves round for the byte-identical retry; `scripts/review_learning.py:250-280` uses a resolved merge-base and refuses forged non-assessment rounds before writes. `test_prepare_binds_envelope_and_refuses_missing_provenance`, `test_compact_publish_refuses_forged_round` and `test_compact_archive_recovery_and_candidate` cover fakes, refusal and retry; published round-5 decisions 16-18 carry the full base and current catalogue.",
      "learning": "Resolved for the stated envelope, full-SHA base, compact round-forgery and byte-identical retry contract. Older malformed historical records remain readable by design; changed-requirements rebinding is verified separately under SR-011."
    }
  ],
  "proposals": [
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows that valid entity-order pins still permit wrong visible totals for literal punctuation and summary failure for malformed or out-of-range numeric entities. The existing numerical-reproduction check owns this mechanism and needs fresh independent oracle variants, not a duplicate lesson. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Compare visible totals with an independent CommonMark rendering oracle for literal `#`, `>`, `*`, `_` and `~` outside markup, malformed decimal and hexadecimal numeric entities, and out-of-range code points; require the specified literal or replacement text rather than an exception, with valid controls in human and machine outputs.\nAmend ## Expected with:\nVisible sizes preserve literal punctuation and malformed numeric references cannot abort summary; every planted wrong total fails in both output forms.\n"
    },
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-006 escaped the current sensitivity matrix because it proves valid entity ordering but never plants literal punctuation or invalid numeric references in an ordinary comment. Improve the existing guard-falsification matrix with those faulty variants and passing controls. Evidence: https://github.com/cofade/open-garden-planner/pull/1350.",
      "text": "Amend ## Check with:\n- Plant literal punctuation and malformed or out-of-range numeric entities in an ordinary PR comment and require visible_text and summary to preserve the specified text without throwing; include valid entity and markup controls and demonstrate a wrong visible total in human and machine outputs.\nAmend ## Expected with:\nEvery faulty rendering variant fails for the intended reason while valid controls pass and summary remains readable.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "1e9f9e45c955a7a19162d2a2c32d6325d11d1a96",
  "previous": "c35d1fcc4e89b7f98ae93161776f029acf051f75e9e2e0e08b83a63e95b04ff6",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "9f93d62beaf831d3f93ab0555dc6acb016a8e3fa30bed6ba6d23140624935061",
  "round": 7,
  "skill": "ogp-review-learning",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112"
}
```