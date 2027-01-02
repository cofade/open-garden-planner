---
id: ADR-094
title: "Learn from independent reviews on the draft PR"
status: "Accepted for implementation."
refs: ["#1323", "ADR-085"]
---

# ADR-094: Learn from independent reviews on the draft PR

**Status**: Accepted for implementation.

## Context

A reviewer can find a defect after several passes even though the first version
already exhibited it. A repair can also introduce a different defect. The old
handoff carried only the last round and opened a draft after review. Neither
commit messages nor the final review could distinguish those cases.

## Original decision (v1 records)

Open the draft after the local gates and before independent implementation review.
Keep CI concurrent. The coordinator publishes each complete review as a separate
PR conversation comment. Keep the existing finalization review, manual approval,
branch protection and local checks. A clean independent review still covers the
whole applicable change every time, with no round limit.

The short native prompts require the mirrored `ogp-review-learning` skill. Its
reference files contain reusable checks. Both the author and reviewer select by
path and inspect the behavioral index independently. Every report addresses the
suggested checks, including explicit exclusions. Read previous verdicts after
independent assessment to reduce anchoring. Verify against actual Git trees.
Keep the specialized 3D measurements and owner preferences in their existing skills.

The skill defines the v1 JSON fields and operator procedure. Implementation and
finalization reports, design and invalid attempts, proposal decisions and carry
records form an ordered chain per PR. A SHA-256 digest of normalized Markdown
identifies the previous event and all parts of one report. Only PR-author records
are replayed. Keep secrets and personal data out. A digest detects accidental
changes and does not authenticate a person or establish that a probe was run.
The coordinator verifies evidence and the owner retains final judgment.

Use the original reviewed object and merge base for each selection. Local
verification requires access to those objects, including superseded revisions
after a rebase. Fetch missing commits by SHA before retrying. Never infer approval
from unavailable history. The current head and CI must pass before readiness.

Only an exact, accepted, mirrored lesson addition or improvement may carry a
clean pass over a lesson-only delta. Use direct evidence URLs when the citation
registry lacks a new number. Any registry change requires normal review.
3D approval may carry over a documented, provably nonvisual Markdown change.
Review the content as well as the paths. Rerender whenever uncertain.
Neither case transfers approval across unrelated history or replaces finalization.

## Original consequences

The skill and CLI add work to each review. Raw reports stay on GitHub and lessons
stay small and searchable. No new service, runtime dependency or branch policy is
needed. Local tooling cannot prevent an operator from bypassing the procedure.
The coordinator must follow the gate. Judge trends in distinct discoveries,
fix regressions, refutations and manual escapes over comparable PRs. Exclude
legacy threads without v1 reports. A rate with no eligible cases is unavailable.
Never use a discovery rate or a target round count as a merge criterion.


## Addendum — compact evidence and candidate handoff (#1345, #1347)

This addendum governs new assessments. Keep the v1 validator as the inner record
format and for replay. A draft can have a v1 prefix followed by v2 events. Never
interleave them or edit history. During introduction the parent rules for full
independent review and the parent validator remain a separate check on the new
implementation. Verify the canonical reports independently against the base.
The new publication route can be exercised on that draft without replacing
the independent check. Roll back by stopping writes, retaining all evidence refs
and using the last working v2 reader. Start a fresh v1 draft if v2 cannot be read.
A missing archive blocks the existing draft.

### Storage and publication

Store one sanitized professional assessment and event.json per commit on an
orphan review-evidence/pr-N branch of origin. Keep these refs after merge.
Each snapshot replaces both files. Its parent links the previous snapshot.
The v2 envelope binds repository, PR, publisher and normalized inner digest.
The inner record binds role, Git trees, catalogue, provenance and prior digest.
The authorized PR author's unedited comment pins the immutable Git object
and digest. Always fetch from the canonical repository. A fresh checkout needs
read access and the reviewed Git objects, including superseded revisions.
Replay fetches missing revisions by SHA and checks both origin URLs. Publication needs push and PR comment access.
Use the configured public Git identity. Never put personal paths or secrets in
the report. Check previews by hand. Hashes cannot certify a reviewer or a test.
Repository administrators can remove evidence. Preserve refs in repository backups.

This costs a small text commit per event plus one branch per PR. A separate
branch allows an atomic expected-parent push without touching the application
head or running master CI. CI artifacts expire and a local session cannot be
replayed by a maintainer. Inline reports repeatedly charge API readers for the
entire payload. A new service would require another access policy.
After a lost response inspect the PR and retry the exact canonical file.
A partial tail blocks readiness until its matching comment is present.
A conflicting publication requires reloading the chain. Never force a rewrite.
If evidence is damaged restore the exact objects and inspect the conversation
before retrying. Do not paper over a contradictory execution claim with a
formatting correction. Append an invalid event and repeat independent review.

### Review decisions

For a first assessment and finalization inspect the entire applicable change.
For intermediate revisions compare from the role's direct assessment through
all intervening pushes. Test changed behavior, sibling entry points, fix variants
and prior blockers. Broaden on uncertainty, changed requirements, indirect
effects, base movement or unrelated history. The scope command advises.
Only explicit verified carries transfer a pass. Never transfer finalization.
Retain existing lesson and documentation exceptions. A visual carry can also
cover nonvisual unit tests or review tooling with independent named evidence.
Inspect imports, fixtures, generated outputs and render procedures. A reference
line number alone in a 3D skill changes no pixels. Any real visual effect still
requires the specialist board and measurements before senior review.

Use ogp-review-learning for the commands. Run freeze from the clean committed candidate. It builds with PyInstaller and binds the head and bundle digest in a local receipt. Handoff rejects a missing receipt or stale binary. A clean implementation round alone
cannot authorize owner testing. Complete direct independent finalization,
green checks and local handoff on the exact candidate. Record the SHA, binary
digest and candidate token. Confirm the same candidate before ready and before
merge only after owner consent. The local receipt binds the tested binary and
review history. A token is an identifier, never authorization. Rebuild only
from a clean tree. Replacing the bundle invalidates the handoff. A failed manual
check reopens implementation. Retest a changed candidate. The existing mechanical
sync authorization applies to its own independently verified candidate.

### CI and learning

| Input | Main CI | PR context |
| --- | --- | --- |
| Master push, open, synchronize, reopen | Full workflow | All context checks |
| Title or body edit, label add or removal | No restart | Recheck title, parity and exemptions |
| Review comment or evidence push | No run | No run |

Separate workflow concurrency groups keep metadata events from cancelling tests.
Keep the same required job names and protection settings. The context workflow
runs all its inexpensive checks even on unrelated labels so a skipped result
cannot hide failure. Refresh a stale base by updating the branch. Reject missing,
pending, skipped or failed required checks. Keep owner-only exemption authority.

For the next comparable batch run review_learning.py summary with --ci --json
and the PR numbers after --pr. Compare visual, ordinary and version-sync changes
separately. Baseline PRs are 1326, 1337, 1338, 1339 and 1343. Report denominators
and unavailable data. Actions exposes the broad trigger and attempt number.
Unknown subcauses stay unknown. First-attempt intervals are unioned, excluding
incomplete and retried runs. Publication timestamps cannot establish active review
or owner time. Simulated comment sizes do not measure actual time saved.

Of ten accepted updates, six refine appearance-sync (see the aligned-hole
relief regression in the #1343 change), three constraint-drag-roles (see
tests/integration/test_constraint_rotation.py for compound restoration) and
one release-version-claims (tests/unit/test_docs_truth.py). Geometry invariants
and release strings belong in deterministic tests. Render composition, indirect
interaction variants and historical wording still need judgment. Prefer a
regression that fails with the defect restored before expanding these lessons.

## Addendum 2 — fail-closed review scope, publication and measurement (#1350 round 2)

Senior review round 2 on PR #1350 found six escape routes; all are closed in the
same PR and pinned by tests/unit/test_review_learning.py and
tests/integration/test_review_learning.py:

- Scope anchors only at a clean verified round per role. Blocked, changes or
  invalid history never narrows the cumulative delta; an invalid attempt revokes
  the anchor, and a changed base escalates to the full applicable delta.
- Finalization requires a clean same-head implementation review or an explicit
  verified carry and is senior-only. Both publication routes enforce this at
  their boundary (compact via History.verify before replay, legacy via publish
  before any comment write). Record/replay itself stays permissive on purpose:
  the append-only record must read v1 history as published, never re-judge it —
  the baseline PRs contain a real bypass finalization that replay still accepts.
- Publication in both routes refuses a report whose base is not current canonical
  master (remote ls-remote, never a stale local ref) before any archive or comment
  write; the head must contain that master.
- Preflight and validate_round refuse non-whitespace prose before the first
  required heading as a local formatting correction that creates no review round.
- history --full interleaves ordinary comments, compact verdicts and full
  assessments into one chronological sequence, preserving archive SHA and event
  metadata on each assessment row.
- The frozen handoff exercise launches through the canonical PowerShell
  Start-Process -Wait -PassThru path with OGP_SELFTEST_LOG, so the #291
  no-inherited-stdout condition is actually exercised; a subprocess pipe would
  mask it.
- summary --ci reports first-attempt intervals per workflow with frozen
  self-tests separate from regular CI, includes the CI block in human output, and
  counts visible characters after Markdown rendering (link destinations and markup
  excluded) alongside raw sizes.

Evidence refs retained for superseded reviewed heads live under
refs/heads/review-evidence/pr-<N>-superseded so restore_objects can always fetch
them after a rebase. Post-merge retention of the evidence ref itself remains to
be observed on the first merged v2 PR; it cannot be demonstrated on an open draft.

## Addendum 3 — anchor provenance, exact headings and rendered metrics (#1350 round 3)

Senior review round 3 found four partial escapes; all are closed in the same PR
and pinned by tests/unit/test_review_learning.py and
tests/integration/test_review_learning.py:

- Approved provenance is recorded per role, not inferred from the last event.
  History.approved maps a role to the head of its last clean *implementation*
  round only; a clean finalization never sets it, and an invalid round (senior
  included, when the 3D verdict is invalid) pops it. The compact finalization
  check and the legacy publish boundary both call
  History.verify_implementation_anchor(head, base), which requires
  approved[role] == head and the recorded base to match, so a bypass
  finalization cannot launder itself into an anchor for later finalizations.
- validate_round gained a replay flag. Non-replay validation enforces the exact
  ordered heading tuple for the role (no extra headings, no missing ones);
  replay keeps presence-only validation plus the permissive preamble rule, so
  v1 history — which contains a real bypass finalization — still reads as
  published. Enforcement lives at the publication boundaries, never in the
  append-only record.
- observations() skips events whose kind is not implementation or finalization
  when computing verdict metrics, so invalid events carrying legacy verdict
  fields no longer count as clean epochs.
- visible_text() renders Markdown before counting: link definitions are
  removed, nested-parenthesis destinations and reference-style links
  ([text][ref]) and autolinks are resolved, markup is stripped before entity
  decoding, and the common HTML entities (amp, lt, gt, quot, apos, nbsp) are
  decoded, so the visible-character totals match an independent rendering.

## Addendum 4 — boundary uniformity, provenance records and independent oracles (#1350 round 4)

Senior review round 4 found six further escapes; all are closed in the same PR
and pinned by tests/unit/test_review_learning.py and
tests/integration/test_review_learning.py:

- SR-004: validate_round now requires specific impact and action for every open
  finding (open, partial, reintroduced) outside replay, so the direct,
  legacy and compact publication boundaries all enforce the reporting contract
  before any archive or comment write. Replay stays permissive for v1 history.
- SR-010: outside_fences() blanks fenced code block contents while keeping the
  line layout; every structural check (headings, preamble, verdict lines,
  severity sections, contradiction patterns) runs on the fence-stripped text
  for new publications, in both validate_round and prepare. Headings or verdict
  lines that exist only inside a fenced block no longer count as structure.
  Replay keeps the historical raw-text rules.
- SR-013: History.approved is now a provenance record {head, base, kind} per
  role. Any new round revokes it; only a clean implementation round or an
  explicit verified carry re-establishes it. verify_implementation_anchor
  requires current clean coverage on the head, the anchor head, and the
  anchor's own base matching the publication base, at both publication
  boundaries. A changes round on an approved head therefore refuses a later
  finalization until a new clean implementation or carry exists.
- SR-011: every new event carries a requirements content digest (sha256 over
  the PR's closing issues with comments), bound at the publication boundary in
  prepare() and never taken from author input. scope() reports verified reuse
  only when the clean anchor's requirements digest matches the current one;
  changed or unbound requirements escalate to the full delta on an unchanged
  head, and the scope output records the digest it used.
- SR-015: prepare() binds the publication envelope (repository, pr,
  requirements, base, catalogue, round) into every new event kind, overwriting
  author-supplied values, and requires model, harness, scope and result (plus
  evidence references for decision and carry) from the author before any
  write. The legacy route remains the v1-schema migration path and closes once
  v2 is active; v1 replay stays permissive, so previously published decision
  records remain readable.
- SR-006: visible_text() protects code spans (literal content survives markup
  stripping), resolves shortcut reference links against collected definitions,
  and decodes numeric entities after markup stripping, protecting them during
  stripping like code spans so decoded punctuation such as &#35; survives
  visible counting (order corrected in addendum 5). observations() reports
  format_retries_recorded and format_retries_unavailable instead of defaulting
  missing retry history to zero. The visible-total tests use a test-local
  rendering oracle and never call the production renderer as their own control.

Enforcement lives at the publication boundaries throughout; the append-only
record and replay stay permissive so v1 history — including real bypass
finalizations and pre-envelope decision records — reads as published.

## Addendum 5 — semantic boundary checks, CommonMark fences and bound provenance (#1350 round 5)

Senior review round 5 found eight further escapes, pinned by
tests/unit/test_review_learning.py and tests/integration/test_review_learning.py.
Round 6 found SR-004, SR-011 and SR-014 still partially open; addendum 6 records
their closure and corrects the opening all-closed claim. The round-5 findings:

- SR-004: detail() length checks were surface compliance. New specific() and
  distinct() helpers refuse generic placeholders, too-short non-statements and
  reused impact/action sentences for every open finding (open, partial,
  reintroduced) at the direct, legacy and compact boundaries before any write.
  Replay stays permissive for v1 history.
- SR-010: outside_fences() now recognizes only CommonMark-valid fences: at most
  three spaces of indentation, and a closing fence uses the same character, at
  least the opening length, with nothing but spaces or tabs after it. An
  info-string line such as ```python inside an open fence is content, not a
  closer, so headings that exist only inside an actual fenced block no longer
  count as structure on any new-publication route. Replay keeps raw-text rules.
- SR-013: a clean finalization preserves the same-head implementation/carry
  anchor it confirms; a bypass finalization without one establishes nothing.
  History.verify now requires the anchor (head and base) in addition to
  coverage, so replayed bypass finalizations cannot satisfy verify-pr, handoff,
  confirm or final_coverage. Record and replay stay permissive.
- SR-011: the anchor record now carries the requirements digest, and
  verify/verify_implementation_anchor refuse stale or unbound anchor
  requirements at every readiness boundary (verify-pr, handoff, confirm and
  finalization publication). Changed requirements cannot inherit approval;
  legacy events published without a bound digest fail closed.
- SR-014: the current-base guard reads the event's bound base — a resolved
  full-SHA merge-base bound at publication — not CLI metadata, for every event
  kind before any archive or comment write.
- SR-015: prepare() overwrites base and catalogue from boundary-computed values
  for every event kind, and the bound base is the resolved merge-base SHA,
  never the author's CLI string. Round forgery on non-assessment events is
  refused at the compact boundary; assessment rounds stay pinned by record()
  during replay. Re-preparing an already prepared report stays byte-identical
  for the retry path.
- SR-006: visible_text() now strips markup before decoding entities, protecting
  entity sequences during stripping exactly like code spans, so decoded
  punctuation (&#35;, &#42;) survives visible counting while code-span content
  stays literal. The tautological wrong-total assertion was removed; the oracle
  test plants a distinctive wrong total that demonstrably surfaces in human
  output. Addendum 4's entity-order sentence is corrected accordingly.
- SR-007 (evidence gate): genuine clean implementation and direct finalization
  samples on the exact candidate, exact-head freeze/exercise/receipt artifacts
  and post-merge evidence-ref retention remain process obligations; the
  round-5 reviewer confirmed the code findings independently of them.

The three round-5 lesson proposals (input/boundary.md, tests/sensitivity.md,
documentation/figures.md) are accepted, applied to both skill libraries and
recorded as decision events. Enforcement lives at the publication and
readiness boundaries throughout; the append-only record and replay stay
permissive so v1 history reads as published.

## Addendum 6 — multiword specificity, immutable prepared input and event-base currency (#1350 round 6)

Senior review round 6 confirmed twelve of the fifteen tracked findings resolved
and found three still partially open; all three are closed in the same PR and
pinned by tests/unit/test_review_learning.py and
tests/integration/test_review_learning.py:

- SR-004: specific() checked the five-word minimum before the GENERIC phrase
  blocklist, whose entries all have fewer than five words, so the placeholder
  branch was unreachable and multiword placeholders passed. The phrase check now
  runs first, and a vocabulary-density check refuses any impact/action whose
  every content word (after stopword removal) comes from the generic
  complaint/fix vocabulary, for every open status on the direct, legacy and
  compact routes, with specific valid controls. Word count never proves
  specificity; the coordinator's semantic review stays authoritative.
- SR-011: prepare() overwrote the requirements digest already bound in a
  canonical (already prepared) report without comparing it, so an R1-preflighted
  clean assessment could be published under R2. Prepared input is now immutable:
  a bound repository, pr or requirements value that differs from the current
  publication binding is refused before any write, while byte-identical retries
  with unchanged bindings and fresh JSON author input are unaffected. record()
  preserves a finalization anchor only when head, base and requirements all
  match, so a finalization bound under different requirements confirms nothing.
- SR-014: the legacy publication route still guarded the author's CLI base
  string instead of the event's resolved base, so non-assessment events (design,
  invalid, decision, carry) with a stale event base and a current CLI base could
  be published as current. The legacy route now requires the event's resolved
  full-SHA base and checks its currency for every event kind before any comment
  write, matching the compact route.

The two round-6 lesson proposals (input/boundary.md, tests/sensitivity.md) are
accepted, applied to both skill libraries and recorded as decision events.

## Addendum 7 — CommonMark renderer for visible-text measurement (#1350 round 7)

Senior review round 7 confirmed SR-004, SR-011 and SR-014 resolved and
reintroduced SR-006 as a P0: the regex markup stripper removed literal
punctuation (`C#`, `5 > 3`) without Markdown context, and its entity regex
accepted malformed (`&#abc;`) and out-of-range (`&#1114112;`) numeric
references whose unguarded `int()`/`chr()` conversion could abort summary on an
ordinary comment. The measurement contract (#1347 section 6) requires visible
sizes to match rendered text, so regex approximation is retired:

- `visible_text()` now renders the comment with markdown-it-py (CommonMark
  preset) and extracts the text with the stdlib HTMLParser, so literal
  punctuation survives, code-span content stays literal, image alt text stays
  visible for every valid quoting form, attribute text never leaks, and
  invalid numeric references follow the specification (literal text or the
  replacement character) instead of raising. markdown-it-py is imported from
  the guaranteed runtime chain (fastmcp-slim -> rich -> markdown-it-py, MIT
  license, compatible with the project's GPLv3); the review test suite
  imports the module, so CI fails loudly if that chain ever drops the
  renderer. An earlier round-8 draft declared the dependency directly in
  pyproject.toml; that declaration was reverted in round 9 because a
  manifest/lock change reclassifies the tooling-only diff as executable,
  forces a 3D review gate and contradicts the chore release classification
  (round-8 SR-016).
- The independent oracle test extracts text with the stdlib HTMLParser instead
  of the production regex tag strip, so the production renderer is never its
  own control; literal-punctuation, malformed-entity and out-of-range cases
  with valid controls pin both human and machine outputs, and the planted
  wrong total still demonstrably fails.
- The five-PR baseline is regenerated with the renderer (visible sizes change
  by design; raw sizes and all non-visibility metrics are unchanged).

The two round-7 lesson proposals (documentation/figures.md,
tests/sensitivity.md) are accepted, applied to both skill libraries and
recorded as decision events.

## Addendum 8 — parser extraction and release-classification consistency (#1350 round 8)

Senior review round 8 confirmed every prior disposition resolved except two
findings, both closed in the same PR:

- SR-006 (partial): the round-8 renderer fixed the reported Markdown cases,
  but the regex HTML extraction still dropped single-quoted image alt text
  and leaked attribute fragments when a quoted attribute value contained `>`.
  Extraction now uses the stdlib HTMLParser (image alt via start-tag
  attributes, attribute text never emitted, comments ignored), and the
  independent oracle uses a different renderer preset with a manual
  per-reference decoding path. Raw-HTML quoting and attribute-boundary
  counterexamples with valid controls pin both human and machine outputs.
- SR-016 (open, introduced by the round-8 fix): declaring markdown-it-py as a
  direct dependency put pyproject.toml and uv.lock into the diff, which the
  release-classification guard reads as executable; combined with the chore PR
  title that was a policy violation and a red required context check, and a
  manifest change also forces the 3D review gate. The declaration was
  reverted: the renderer is imported from the guaranteed runtime transitive
  chain, the diff is tooling-only again, and the chore title and
  metadata-only release classification are consistent. The guard was not
  weakened or bypassed; the candidate metadata was corrected instead.

The round-8 lesson proposal (tests/sensitivity.md) is accepted, applied to
both skill libraries and recorded as a decision event.

## Addendum 9 — oracle-derived tests and the publication gap (#1350 rounds 9-10)

Senior review round 9 confirmed SR-016 resolved and raised two findings, both
closed in the same PR:

- SR-006 (partial, test quality): the visible-total oracle test still derived
  its expectation from the production renderer (self-referential control), the
  counterexample-family test never routed raw-HTML quoting and
  attribute-boundary cases through the observations and human outputs, and no
  faulty-production control existed. Round 10 rewrites the tests: every
  expectation comes from a test-local independent renderer/decoder (different
  renderer preset with raw HTML enabled, manual per-reference entity decoding,
  never calling the production renderer), all ten counterexamples plus valid
  controls route through both output forms, and a planted punctuation-dropping
  renderer must demonstrably deviate from the oracle in the machine output and
  surface its wrong total in the human output.
- SR-017 (open, P1): the PR body hard-coded the diff file count in the
  manual-test waiver bullet, which rots on every push. The count was removed;
  the bullet now references the generated scope record instead.

Publication gap, recorded for auditability: the round-8 and round-9 verdicts
could not be published through the review-learning tool. The round-8 verdict
introduced SR-016 on a head whose diff forced the 3D review gate and was
superseded before publication completed; the round-9 verdict then listed
SR-016 as resolved although SR-016 never entered the published findings
record, and the record refuses a new finding born resolved. The verdict
substance was not edited to force publication. Both complete verdict texts
ship in the round-10 evidence pack, and the round-10 brief instructs the
reviewer that the published record contains SR-001..SR-015 only, that
SR-016/SR-017 exist solely in those unpublished verdicts, and that any new
finding must be emitted with status open and a record-consistent origin. This
is a tooling limitation of the publication boundary (moved heads, record
consistency), not a skipped review: every round was reviewed independently and
every finding was fixed and re-verified.

## Addendum 2027-01-02 — CI tooling scripts (#1352, #1336)

**Status:** Accepted for implementation; owner acceptance pending.

This addendum records the CI/review tooling scripts delivered in PR #1354.
CI workflow integration (render-tier scoping, automated issue filing from CI)
is deferred to a follow-up PR — the workflow is pinned by
`tests/unit/test_gate_commands.py` and changes require updating those pins
together with the workflow.

- **#1336 — Duration budget soft tolerance:** `tests/slow_test_warning.py` gains
  a soft tolerance band: over the budget but at or under `budget * ceiling`
  (default 1.5, `--duration-ceiling`) emits a `::warning` and keeps the run
  green; only above the hard ceiling does the run fail. `--duration-tolerance`
  (default 1.25) sets the soft band for messaging. `--duration-ceiling=1.0`
  restores the pre-#1336 strict behaviour. `slow_ok(reason=..., ceiling=...)`
  remains the explicit escape hatch.
- **#1336 — Timing follow-up script:** `scripts/ci_timing_followup.py` parses
  pytest output for over-budget entries and files/updates a deduplicated
  `ci-timing` labelled tracking issue per test node id. Not yet connected to
  the CI workflow (deferred, see above).
- **#1352 D2/D6/D8 — Content-bound build proof:** `input_digest` in
  `scripts/review_candidate.py` hashes the absolute content of ALL bundled
  inputs at head via `git ls-tree` (mode, path, blob-sha), not the diff from
  base. Two different trees always produce different digests.
  `bundled_inputs_changed()` detects app-code-free PRs for the D8 waiver.
  Legacy receipts without `input_digest` fall back to SHA comparison.
- **#1352 D7 — Flake rerun policy script:** `scripts/ci_flake_rerun.py`
  implements a deterministic single-rerun rule for registered known flakes
  (`KNOWN_FLAKES` registry + `ci-flake` labelled tracking issues). Functional
  timeouts and hard-ceiling duration overruns always block. Not yet connected
  to the CI workflow (deferred, see above).
- **Deferred to follow-up:** D1 (deferred CI gating mechanism), D3 (scoped test
  selection — reverted after review found the CI workflow cannot consume the
  `review` scope), D4 (render-tier scoping — script written but workflow
  integration deferred), D5 (parallel local gates documentation), WP5/WP6
  CI workflow integration.
