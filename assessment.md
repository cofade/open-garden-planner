## Lesson decision
Adopted in both skill libraries at 92642122. test_validate_round_extra_heading_and_replay_tolerance pins the extra-heading preamble as a local formatting correction outside replay while replay still accepts the historical plain-prose preamble; test_legacy_publish_refuses_extra_heading_preamble pins the legacy publication route with the same fixture; test_finalization_anchor_cannot_be_laundered_legacy and test_finalization_anchor_cannot_be_laundered_compact plant a v1 bypass finalization on head B after implementation only on head A and require both publication routes to refuse another finalization on B, with same-head implementation controls passing.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/3/tests/sensitivity.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 92642122. test_validate_round_extra_heading_and_replay_tolerance pins the extra-heading preamble as a local formatting correction outside replay while replay still accepts the historical plain-prose preamble; test_legacy_publish_refuses_extra_heading_preamble pins the legacy publication route with the same fixture; test_finalization_anchor_cannot_be_laundered_legacy and test_finalization_anchor_cannot_be_laundered_compact plant a v1 bypass finalization on head B after implementation only on head A and require both publication routes to refuse another finalization on B, with same-head implementation controls passing.",
  "version": 1,
  "role": "senior",
  "head": "92642122e6fc8899ab4fa6ae5064635bf4eb4208",
  "previous": "490cf61fcfde7824746a201023cfb415946d6ef5a70eae9d9a920930658e7abd"
}
```