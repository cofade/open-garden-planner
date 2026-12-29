# Case study — Version-sync wording failed the release guard

- Symptom — The finalization guard failed after moving independent review onto the draft.
- Check — Inspect each pinned string separately before attributing the failure to changed merge or approval policy.
- Evidence — `[CHORE] .agents {'--admin': False, '--match-head-commit VERIFIED_HEAD': True, 'prepare_version_sync.py': True, 'draft chore PR': False}`. The Claude copy gave the same result.
- Cause — The revised instruction called the version-sync PR a draft without naming its chore role.
- Fix — Restore the explicit wording in both copies. Keep `test_finalization_has_no_bypass_and_uses_version_sync_prs` unchanged.
- Lesson — Search guard tests for the affected skill paths as well as the workflow rule before revising instructions.
