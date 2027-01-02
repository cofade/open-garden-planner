## Lesson decision
Adopted in both skill libraries at 6ee8692c. test_finalization_refused_after_same_head_changes_round_legacy and test_finalization_refused_after_same_head_changes_round_compact record a changes assessment on the approved head and require both finalization routes to refuse; test_anchor_base_mismatch_and_same_head_changes_revoked repeats with the approved base different from the publication base; test_scope_anchors_only_at_clean_verified_heads keeps head and base unchanged while changing the requirements digest and requires scope to escalate, with an unchanged-requirements control.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/4/tests/sensitivity.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 6ee8692c. test_finalization_refused_after_same_head_changes_round_legacy and test_finalization_refused_after_same_head_changes_round_compact record a changes assessment on the approved head and require both finalization routes to refuse; test_anchor_base_mismatch_and_same_head_changes_revoked repeats with the approved base different from the publication base; test_scope_anchors_only_at_clean_verified_heads keeps head and base unchanged while changing the requirements digest and requires scope to escalate, with an unchanged-requirements control.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "6ee8692cdad4ed9f09a4f75b38f99280cc6941e4",
  "previous": "b22185c866459d61e4fef5ccc97c63270daeda9653d367becdaf196f38b59102",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "origin/master",
  "catalogue": "be9da8ffa2ec3055ba2d514c0fb64bcea272278d2c0ea9ae795a1f0d9a8801fd",
  "round": 13
}
```