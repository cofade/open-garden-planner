## Lesson decision
Adopted in both skill libraries at 8f0a655f. test_visible_text_code_spans_shortcuts_and_numeric_entities pins entity decoding after markup stripping so decoded hash and asterisk punctuation survives visible counting while code-span content stays literal; test_visible_totals_match_independent_rendering_oracle compares visible totals with a test-local rendering oracle, never calls the production renderer as its own control, and plants a distinctive wrong total that demonstrably surfaces in human output after the tautological assertion was removed.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/5/documentation/figures.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 8f0a655f. test_visible_text_code_spans_shortcuts_and_numeric_entities pins entity decoding after markup stripping so decoded hash and asterisk punctuation survives visible counting while code-span content stays literal; test_visible_totals_match_independent_rendering_oracle compares visible totals with a test-local rendering oracle, never calls the production renderer as its own control, and plants a distinctive wrong total that demonstrably surfaces in human output after the tautological assertion was removed.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "8f0a655f3d6bc662834c2e361867a5a01b64e9fc",
  "previous": "1708555662d6b895828da302b74246dab28252c2460563e37b7c219d5dc7d86a",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "catalogue": "6a797670f61df1caecb1b9551eb96bae78626bf5fd25d87cc3f05de8ec2970cc",
  "round": 18
}
```