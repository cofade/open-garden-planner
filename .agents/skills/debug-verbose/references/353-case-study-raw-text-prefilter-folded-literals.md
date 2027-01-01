# Case study: a raw-text guard missed folded `ItemLookup` spellings (PR #1343, senior SR-003, #1335)

- **Symptom:** The #1335 whole-tree guard stayed green even though a product module using
  `getattr(footprints, "ItemLook" "up")` was skipped before parsing; Python had folded the
  literals into an AST-visible `ItemLookup` string.
- **Wrong theories:** Choosing `Lookup` instead of `ItemLookup` was assumed to cover every
  adjacent-literal split, and the existing `"Item" "Lookup"` planted case was assumed to be
  enough. A `slow_ok` marker was considered instead of fixing the guard's false-negative path.
- **Key evidence:** The tagged probe printed
  `[SR003] raw_has_lookup=False ast_strings=['ItemLookup'] ast_has_itemlookup=True`.
  Substituting the old raw-only `_names_any_token` made the new planted-spelling test fail;
  the fixed function passed it.
- **Root cause:** Raw substring presence was treated as a completeness proof, but Python
  folds adjacent string literals and decodes escapes before AST inspection.
- **Fix:** `_names_any_token` keeps raw text as a fast path and checks decoded `ast.Constant`
  strings on raw misses through `_decoded_string_tokens`, a shared cache that stores token
  sets rather than temporary ASTs. The planted test covers arbitrary split boundaries,
  escapes, f-strings and custom token sets. Three serial median guard calls were 2.87 s,
  3.37 s and 2.76 s, below the 20 s budget.
- **Lesson:** A text prefilter for an AST guard must account for Python's decoded string
  semantics, not just raw spelling. Pin folded and escaped counterexamples as well as the
  convenient unsplit control; see PF-TST-48 and `test_the_text_prefilters_keep_every_watched_spelling`.
