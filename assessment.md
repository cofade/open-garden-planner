## Lesson decision
Adopted in both skill libraries at 8f0a655f. test_3d_must_precede_senior keeps head and base unchanged while changing the requirements digest and requires verify to refuse, with the matching-digest control passing; test_anchor_base_mismatch_and_same_head_changes_revoked records a clean implementation on A plus a clean bypass finalization on B and requires verify to refuse on B while replay records it, and pins the same-head finalization anchor preservation positive; test_finalization_anchor_cannot_be_laundered_legacy and test_finalization_anchor_cannot_be_laundered_compact pin both publication routes.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/5/tests/sensitivity.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 8f0a655f. test_3d_must_precede_senior keeps head and base unchanged while changing the requirements digest and requires verify to refuse, with the matching-digest control passing; test_anchor_base_mismatch_and_same_head_changes_revoked records a clean implementation on A plus a clean bypass finalization on B and requires verify to refuse on B while replay records it, and pins the same-head finalization anchor preservation positive; test_finalization_anchor_cannot_be_laundered_legacy and test_finalization_anchor_cannot_be_laundered_compact pin both publication routes.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "8f0a655f3d6bc662834c2e361867a5a01b64e9fc",
  "previous": "e673527e3170ccaf20395e087748ddd4c93bec41f2d57d4dd589508f68b367df",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "catalogue": "6a797670f61df1caecb1b9551eb96bae78626bf5fd25d87cc3f05de8ec2970cc",
  "round": 17
}
```