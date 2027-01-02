---
name: finalize-us
description: End-of-user-story procedure - commit, push, reviewed PR, protected merge, release, automatic version-sync PR, wiki sync, branch cleanup
user_invocable: true
argument: "US number and PR title, e.g. 'US-11.2 Plant spacing circles'"
---

# Finalize User Story

Complete the entire owner-approved delivery in one invocation. Preserve the manual-test
approval requirement for the feature. That approval also covers its mechanical version-sync
PR and wiki push; do not ask for a second confirmation for either. Never create a tag.

## 1. Establish the state

Read `git status`, the current branch, the intended PR, its head SHA and its base. Preserve
unrelated edits. Work on the feature branch. If a PR already exists, reuse it. If it is already
merged, resume at the release/version-sync stage using its merge SHA; do not open another PR.
For an already completed version sync, verify source versions and the lock, then finish only
outstanding wiki/cleanup work. A squash title beginning `chore:` or `chore(` creates no release:
wait for its CI, merge normally, and finish without a release wait or a version-sync PR.

Use the Windows-safe GitHub CLI path `C:/Program Files/GitHub CLI/gh.exe` on this machine.
Commands below use `gh` for readability. The issue tracker is the work list.

## 2. Create or reuse the draft and review

Use `ogp-review-learning` for author self-check and every verdict. Commit, push
and create or reuse the draft after local gates and before independent review.
Before owner testing run a fresh independent finalization review and the handoff
command in ogp-review-learning. When resuming with owner approval for that exact
candidate skip directly to section 3. Do not review again after confirmation.
Changed code or a failed manual check returns to implementation. A replacement
build requires fresh handoff and testing. A transient CI retry only requires revalidation.

Run the checks required by `AGENTS.md` Workflow step 4. Use the freeze command in ogp-review-learning for the build before both frozen checks. If
strings changed, update and compile translations first. The test rule (#1054, ADR-085):
Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the translation gate. Push and open the draft pull request before the first implementation review. Publish every verdict and verify clean reviews before readiness. CI runs the full suite, the perf set and the coverage floors. A pull request is not ready while a required check is red or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change that is visible in 3D also needs the render tier on a GPU. Run senior-reviewer in a fresh worktree
against the branch diff; address P0/P1 findings and repeat review after fixes. For visible 3D
changes, ogp-3d-reviewer comes first. Publish short verdicts linked to archived assessments and document lessons in their owning references.

Use the configured identity and an actual body file. Include summary, test plan,
issue references and review status. Issue the checklist after verified handoff.
Keep the base master and wait for owner approval before readiness.

## 3. Gate the current head and merge without a bypass

Fetch master. If the branch is behind, rebase it onto current master, resolve conflicts,
rerun checks, push with the appropriate lease and repeat affected reviews, finalization and handoff.
For both feature and chore, repeat both verification commands immediately before
ready and again before merge. Never use --preliminary here. Wait for CI using `gh pr checks N --watch --fail-fast`. Capture the head with
`gh pr view N --json headRefOid --jq .headRefOid`, then verify actual results:

```text
python scripts/check_pr_checks.py --pr N --head VERIFIED_HEAD
python scripts/review_learning.py confirm --pr N --head VERIFIED_HEAD --approval TOKEN
```

This verifies check presence as well as success: no checks is never green. It also refuses a
changed head and any failed non-required CI job. If the head changes, repeat verification.
Apply minor/major labels before merge when warranted. Capture the current latest tag with
`gh release list --limit 1 --json tagName --jq '.[0].tagName'` before merging.

On the #399 rollout, after the new checks pass and the owner approves finalization, read the
current protection, compare unrelated fields with the committed payload, and preserve them
if they have changed. Apply the reviewed payload with `gh api --method PUT
repos/cofade/open-garden-planner/branches/master/protection --input quality/master-protection.json`.
Read it back with `python scripts/check_branch_protection.py`. Do not merge while this gate is
unmet. Check the recorded normal refusal/acceptance evidence in quality/protection-validation.json.
Repeat it on a temporary protected validation base if the proposed policy changed; never try
a deliberately broken commit on master. Clean up any temporary validation PR/branch.

**Reconcile a package's claim ledger before `gh pr ready`.** If the PR body carries a claim ledger
or links to the package's authoritative ledger, read that record — the first draft PR of the
package, not a sibling's stale copy — and apply the disposition rules in `deliver-package` §8 to
every outstanding entry; do not restate or shorten them. A live sibling branch/PR keeps its claim,
a completed release stays completed, owner-blocked work becomes `owner-decision`, and only an
issue this package still owns and is not landing is released (with the assignment only if the
claim added it). Once the PR's verified `closingIssuesReferences` are available, write each
verified result into the authoritative ledger, then evaluate readiness. A pending entry that
cannot be verified blocks ready as an unmet gate. A PR with no ledger has nothing to reconcile.

```text
gh pr ready N
gh pr merge N --squash --delete-branch --match-head-commit VERIFIED_HEAD
```

Never bypass protection. A failing check, conflict or changed head is an actionable finding,
not permission to override it. Zero required approving reviews preserves the solo-maintainer
workflow. Review requirements can be added separately when contributors join.

## 4. Wait for the correct release

Read the feature PR's merge SHA. First fetch tags and look for an already published release
whose tag resolves to that exact SHA; verify its matching Release workflow completed
successfully (including provenance). This is the resume path after an earlier invocation
merged or published: it needs no remembered pre-merge tag and accepts no unrelated latest tag.
If it exists, continue directly to version sync. If multiple matching tags are ambiguous,
report the ambiguity rather than choosing by date.

For a new merge in this invocation, retain the pre-merge tag and require a transition to the
release for that merge SHA. For an already-merged PR with no published matching release yet,
wait for a release matching the merge SHA without a tag-transition requirement. Poll matching
Release runs and release tags, using waits of at most 30 seconds between progress updates.
Stop on workflow failure and report its failing job. Never match dates or accept an unrelated
concurrent release. If the expected release does not appear within 30 minutes, report the
workflow state; resume from the merge SHA on a later invocation instead of syncing stale data.

## 5. Prepare and deliver the automatic version-sync PR

Fetch master and create `chore/sync-vX.Y.Z-pr-N` from the updated origin/master, never from
the old feature head. Reuse that branch/PR if present and verify it contains the feature merge
with only the intended mechanical/doc changes. Inspect existing changes before touching them.
Run the preparation helper in dry-run mode first:

```text
python scripts/prepare_version_sync.py --tag vX.Y.Z --source-pr N
python scripts/prepare_version_sync.py --tag vX.Y.Z --source-pr N --apply
```

The helper stages both version declarations, the README's installer download link (#564)
and only the editable lock-record version,
validates/refreshes uv.lock offline without requiring a resolver cache, and regenerates
pylock.toml. It refuses changed third-party package records and restores source files if
applying fails. If it reports already_synced, verify the lock and skip the duplicate commit.
Update both root instruction files and the canonical roadmap if completion status changed.
The release also makes two status statements stale unless this step updates them, and three
syncs in a row left one of the two behind (ADR-063 and two v1.30.19 addenda still said
"owner acceptance pending" after v1.31.0, and the README still said "L2 is next"):

- the **Status line of the feature's ADR or addendum** — for example "Accepted for
  implementation; owner acceptance pending" becomes the shipped version and the
  acceptance record. The line lives in the ADR's own file
  (`docs/09-architecture-decisions/ADR-nnn-*.md`, ADR-083); after editing it, run
  `venv/Scripts/python.exe scripts/generate_doc_indexes.py`. When you edited the ADR's
  own top-level Status line, the generator copies it into the front matter and the
  index, and `--check` fails until you run it; an addendum's status line is not copied;
- the **README "Status" paragraph**, when the release moves the roadmap's next phase
  (for example "L2 is next" becomes "L3 is next").

A grep for the feature's old status words (`owner acceptance pending`, `is next`,
`in review`) across the files this chore touches is the cheap check; do not leave a
"pending" line behind because the instruction listed only the roadmap.

Update affected repository wiki sources in `docs/wiki/` as well. Run `scripts/sync_wiki.py --check`
and render a preview outside the repository. Do not write to the published wiki before merge.
Keep all added text English and context pairs synchronized (ADR-051).

**Documentation prune (release close).** Replace the "Current release" line and the
next-work pointer in `AGENTS.md`/`CLAUDE.md`; delete the released package's detail from
`docs/roadmap.md` and keep or update its one-line row; update the wiki Home/Roadmap current
status. Do not append a release narrative or create a history file. Run
`scripts/check_agent_context.py` and `scripts/sync_wiki.py --check`.

Run lock/export consistency, context parity, skill citations, relevant version/gate tests and
lint. Commit with the helper's exact chore description, push and create or reuse
the draft chore PR against master. Use the same chore title, link the release and feature PR,
and omit its issue-closing references. Run independent implementation and finalization
reviews and handoff per `ogp-review-learning`, repeating checks, pushes and reviews after fixes. Use the existing authorization for this mechanical sync with its own verified token.

Wait for all CI, verify current-head check results, mark the chore ready and merge using the
same commands from section 3 and its verified head. These steps are already authorized by
the original finalize-us instruction: do not request another manual-test approval. Its
chore squash message must skip Release. Verify that no additional release was created and
that master has both synchronized versions and a current lock.

## 6. Wiki and cleanup

Use the approved, merged repository sources and follow `docs/wiki/README.md` (ADR-051).
Run `scripts/sync_wiki.py --check`, render the six pages into an external preview directory,
and inspect the existing sibling wiki status, remote head, and history since the previous publication.
Reconcile direct edits to managed pages into reviewed sources before copying. Preserve unrelated
pages and edits. Commit and push the six prepared pages using the wiki repository's configured
identity without force. Record the source SHA in the wiki commit. Compare the checkout with
`scripts/sync_wiki.py --check-published --wiki-dir ../open-garden-planner.wiki` and inspect the live pages.
If the sibling is unavailable, report wiki publication pending rather than claiming success.
Close publication issues such as #417 only after their live acceptance checks pass.
Return to current master and delete only local branches that successfully merged. Report the
feature PR, version-sync PR where applicable, published version, source/wiki SHAs, checks, and pending work.
