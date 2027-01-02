## Lesson decision
Adopted in both skill libraries at 6ee8692c. test_visible_totals_match_independent_rendering_oracle compares visible totals with a test-local rendering oracle and never calls the production renderer as its own control; test_visible_text_code_spans_shortcuts_and_numeric_entities pins literal code spans, shortcut reference links and numeric entities; test_format_retries_unavailable_not_false_zero replays events without a format_retries field and requires the explicit unavailable count in machine and human outputs.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/4/documentation/figures.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 6ee8692c. test_visible_totals_match_independent_rendering_oracle compares visible totals with a test-local rendering oracle and never calls the production renderer as its own control; test_visible_text_code_spans_shortcuts_and_numeric_entities pins literal code spans, shortcut reference links and numeric entities; test_format_retries_unavailable_not_false_zero replays events without a format_retries field and requires the explicit unavailable count in machine and human outputs.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "6ee8692cdad4ed9f09a4f75b38f99280cc6941e4",
  "previous": "a156048a26955bbfe913cf73071fa9551ffb5fdf45efe2987cbd56e9bd59f820",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "origin/master",
  "catalogue": "be9da8ffa2ec3055ba2d514c0fb64bcea272278d2c0ea9ae795a1f0d9a8801fd",
  "round": 14
}
```