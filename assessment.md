## Lesson decision
Adopted in both skill libraries at 1e9f9e45. test_finalization_anchor_requires_matching_requirements replays a clean implementation under R1 plus a clean finalization under R2 and requires the anchor to be dropped and verify to refuse, with the matching-requirements control preserving the anchor; test_compact_publish_refuses_r1_preflighted_report_under_r2 changes the requirements digest between preflight and publish and requires refusal with the unchanged-digest control publishing the exact canonical report; test_legacy_route_binds_event_base_for_non_assessment_kinds plants the format negative, the stale-event-base/current-CLI-base negative and the current-base control on the legacy route.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/6/tests/sensitivity.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 1e9f9e45. test_finalization_anchor_requires_matching_requirements replays a clean implementation under R1 plus a clean finalization under R2 and requires the anchor to be dropped and verify to refuse, with the matching-requirements control preserving the anchor; test_compact_publish_refuses_r1_preflighted_report_under_r2 changes the requirements digest between preflight and publish and requires refusal with the unchanged-digest control publishing the exact canonical report; test_legacy_route_binds_event_base_for_non_assessment_kinds plants the format negative, the stale-event-base/current-CLI-base negative and the current-base control on the legacy route.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "1e9f9e45c955a7a19162d2a2c32d6325d11d1a96",
  "previous": "c65e79bc03fbc55dcd1d00df08e922b93cf44812e4bb5a2b02431e2055883272",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "catalogue": "9f93d62beaf831d3f93ab0555dc6acb016a8e3fa30bed6ba6d23140624935061",
  "round": 21
}
```