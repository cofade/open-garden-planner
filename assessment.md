## Lesson decision
Adopted in both skill libraries at 6ee8692c. test_preflight_refuses_decision_without_provenance_before_write requires refusal before any archive or comment write for every missing provenance field; test_prepare_binds_envelope_and_refuses_missing_provenance pins the envelope binding and the overwrite of author-supplied fakes; test_fenced_structure_refused_on_publication_routes and test_fenced_headings_and_verdict_are_not_structure pin the fenced-heading and fenced-verdict negatives on the direct, legacy and compact routes with replay tolerance preserved; test_legacy_publish_refuses_open_findings_without_impact_action pins the impact/action requirement for every open status on the legacy route.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/4/input/boundary.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 6ee8692c. test_preflight_refuses_decision_without_provenance_before_write requires refusal before any archive or comment write for every missing provenance field; test_prepare_binds_envelope_and_refuses_missing_provenance pins the envelope binding and the overwrite of author-supplied fakes; test_fenced_structure_refused_on_publication_routes and test_fenced_headings_and_verdict_are_not_structure pin the fenced-heading and fenced-verdict negatives on the direct, legacy and compact routes with replay tolerance preserved; test_legacy_publish_refuses_open_findings_without_impact_action pins the impact/action requirement for every open status on the legacy route.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "6ee8692cdad4ed9f09a4f75b38f99280cc6941e4",
  "previous": "e2943c152cfd9f922238fb5ba8c6bc97433b63582fdbd5b6de736d5e6546bf87",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "origin/master",
  "catalogue": "be9da8ffa2ec3055ba2d514c0fb64bcea272278d2c0ea9ae795a1f0d9a8801fd",
  "round": 12
}
```