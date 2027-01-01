## Lesson decision
Adopted in both skill libraries at 92642122. test_invalid_legacy_verdict_field_contributes_no_metrics replays an invalid v1 event that still carries a legacy verdict field and requires zero contribution to valid-clean, first-clean, last-clean and simulated-verdict counts; test_visible_text_renders_entities_and_reference_links and test_visible_totals_match_independent_rendering render entities, reference-style links and nested-destination links before comparing visible characters, with an independent rendering as control.
## Review learning coverage
```json
{
  "kind": "decision",
  "proposal": "senior/3/documentation/figures.md",
  "decision": "accepted",
  "evidence": "Adopted in both skill libraries at 92642122. test_invalid_legacy_verdict_field_contributes_no_metrics replays an invalid v1 event that still carries a legacy verdict field and requires zero contribution to valid-clean, first-clean, last-clean and simulated-verdict counts; test_visible_text_renders_entities_and_reference_links and test_visible_totals_match_independent_rendering render entities, reference-style links and nested-destination links before comparing visible characters, with an independent rendering as control.",
  "version": 1,
  "role": "senior",
  "head": "92642122e6fc8899ab4fa6ae5064635bf4eb4208",
  "previous": "d0d3cf7c78a53700a939bcf6952eed14e7fed745ed4aae154784cbe4c5500cb8"
}
```