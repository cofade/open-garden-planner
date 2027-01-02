## Lesson decision
Adopted in both skill libraries at 5e0fca6b. test_visible_text_literal_punctuation_and_invalid_entities requires literal punctuation (C#, 5 > 3, snake_case, unpaired asterisks) to survive rendering, malformed decimal entities to stay literal and out-of-range code points to yield the replacement character instead of raising, with block-markup and valid-entity controls; test_visible_totals_match_independent_rendering_oracle extracts text with the stdlib HTMLParser instead of the production regex tag strip and keeps the planted wrong total that demonstrably fails in human output; visible_text now renders with MarkdownIt(commonmark) so the production renderer is a spec implementation, never a regex approximation.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/7/documentation/figures.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 5e0fca6b. test_visible_text_literal_punctuation_and_invalid_entities requires literal punctuation (C#, 5 > 3, snake_case, unpaired asterisks) to survive rendering, malformed decimal entities to stay literal and out-of-range code points to yield the replacement character instead of raising, with block-markup and valid-entity controls; test_visible_totals_match_independent_rendering_oracle extracts text with the stdlib HTMLParser instead of the production regex tag strip and keeps the planted wrong total that demonstrably fails in human output; visible_text now renders with MarkdownIt(commonmark) so the production renderer is a spec implementation, never a regex approximation.",
  "model": "owner-decision",
  "harness": "Mistral Vibe",
  "scope": "Owner-approved lesson adoption recorded by the author agent",
  "result": "accepted",
  "version": 1,
  "role": "senior",
  "head": "5e0fca6b7a007699f633c9e84c1ee448d1b8b912",
  "previous": "5b0a5c046edb5f6fe8b06e7adfe96fabd5e5919fab97e523bb325f7776cf450d",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "catalogue": "1ad55b4531e8629f96000074043a79f15e54eaabbb68d02e4746f7bf697752bc",
  "round": 23
}
```