# Pitfalls: test-suite hygiene — whole-tree guard scans

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-TST-47

- **Rule:** A whole-tree guard test filters by text before parsing and walks each parsed tree once inside its timed call: the lazy source index warms texts, not ASTs, so `source_index.tree()` pays every parse in the timed phase; planted-violation self-tests keep each prefilter exact.
- **Pinned by:** `tests/integration/test_workspace_gate.py::test_the_hook_import_scan_still_sees_planted_imports`; `tests/unit/test_date_fields.py::test_the_date_field_scan_still_catches_a_planted_unwrapped_field`; `tests/integration/test_scene3d_base_stacking.py::test_the_text_prefilters_keep_every_watched_spelling`
- **Source:** #1294; #1106; #1335; §8.10.4
- **Status:** standing
- **Legacy:** none (new entry)

Two guard scans read whole trees inside their pytest call phase and crossed the 20 s
duration budget on loaded CI runners (23.8 s and 20.1 s in PR #1293's Test partition,
while all 8,592 shard tests passed): the workspace gate parsed all 1,047 test modules to
find imports of `workspace_gate_hook`, and the date-field guard parsed 602 of the 603
source modules (all but `ui/date_fields.py`) and ran several `ast.walk` passes per tree. `tests/source_index.py` warms texts
only (#1106), so each `source_index.tree()` call paid its parse inside the timed phase.
The repair cuts the work rather than marking `slow_ok`: a file can only import a module
if its text names it, so the workspace scan filters on `"workspace_gate_hook"` before
parsing the candidates; the date-field guard parses only files whose text names a Qt
field class, helper, helper-only method or discovered subclass (growing the token set by
inheritance) and collects classes and calls in one walk. Planted-import and planted-field
self-tests prove the prefilters still catch every import spelling and an unwrapped field,
derived-class call or helper-only method. Medians of three `-n 0` runs: workspace scan
7.26 s → 0.32 s, date-field scan 5.33 s → 0.33 s. The next whole-tree guard scan should
do the same before reaching for `slow_ok`.

The third case (#1335) repeated the lesson on `test_scene3d_base_stacking.py`: its three
guards parsed all 628 `src/` modules and walked/cached parent maps repeatedly; the
`ItemLookup` guard crossed the 20 s budget three times on loaded runners (22.2 s, 20.3 s,
20.8 s) while the partition stayed green. `_product_trees_naming` now filters on the
module text (`source_index.text_or_read`) against each guard's watched token list before
parsing, the module's full-`src/` warm hook is gone, and a planted-spelling self-test
keeps the prefilters honest. Local calls: 9.34 s cold / 6.49 s warm → 0.50 s (lookup),
4.46 s → 1.27 s (point predicate), 0.86 s → 0.24 s (caster walk). No `slow_ok` marker.
The SR-003 follow-up adds the decoded-constant fallback required by PF-TST-48; raw text
is no longer treated as a completeness proof.

### PF-TST-48

- **Rule:** A raw-text prefilter for an AST guard is only a fast path for Python string spellings: on a raw miss, inspect decoded string constants, including adjacent-literal folding and escapes, before skipping the module.
- **Pinned by:** `tests/integration/test_scene3d_base_stacking.py::test_the_text_prefilters_keep_every_watched_spelling`
- **Source:** #1335; PR #1343; senior SR-003
- **Status:** standing
- **Legacy:** none (new entry)

Symptom: the #1335 guard stayed green while a module using `getattr(..., "ItemLook" "up")`
was skipped before parsing, even though Python folded the literals into `ItemLookup`.
Root cause: `_names_any_token` treated raw substring presence as proof that no watched
spelling existed; Python folds adjacent literals and decodes escapes before AST inspection.
Fix: `_decoded_string_tokens` parses raw-miss text temporarily and caches only requested
tokens found in `ast.Constant` strings; `_names_any_token` shares the union cache for the
built-in guards and preserves custom token sets. The planted test covers split boundaries,
escapes, f-strings and custom tokens. Three serial median calls on the fixed head were
2.87 s (lookup), 3.37 s (point predicate) and 2.76 s (caster), below the 20 s budget.
