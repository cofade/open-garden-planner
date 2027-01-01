# Case study: a whole-tree guard crossed the 20 s budget under overlapping CI runs (#1335)

- **Symptom:** A rerun of a Linux `Test partition (0)` job failed with exit code 1
  after reporting `8787 passed, 90 skipped, 1 xfailed`: only
  `tests/integration/test_scene3d_base_stacking.py::TestTheParentShapeIsBuiltOncePerWalk::test_a_lookup_lives_for_one_walk_and_is_never_kept`
  reported `took 22.2 s, over the 20 s duration budget`, while the same test and
  partition passed on single runs. A second and third loaded-run occurrence
  measured 20.3 s and 20.8 s.
- **Wrong theories:** The lookup guard itself was quadratic and needed a marker
  `slow_ok`; CI runners should retry the duration check; the test should use a
  smaller source tree sample.
- **Key evidence:** The three whole-tree guards in that file parsed all 628
  `src/` modules and ran repeated `ast.walk`/parent-map passes inside the timed
  call; timing the lookup guard with `-n 0` gave 9.34 s cold / 6.49 s warm locally,
  and a loaded runner roughly doubled it past 20 s. The module's autouse warm hook
  parsed the whole `src/` tree even when the guard read only a handful of modules.
  The sibling §8.10.4 repairs (#1106/#1294) had already shown the fix: warm texts
  only, filter by text before parsing.
- **Root cause:** `_product_trees_naming` parsed every module before checking
  whether its text could contain the watched identifiers, and the module warmed all
  of `src/` instead of letting each guard's text prefilter narrow it.
- **Fix:** `_product_trees_naming` filters each product module on
  `source_index.text_or_read` against the guard's watched token list before
  parsing it, each parsed tree is walked once, and the module's full-`src/` warm
  hook is gone. The planted-spelling self-test
  `test_the_text_prefilters_keep_every_watched_spelling` proves every watched
  identifier spelling still reaches the guards. Local calls: lookup guard
  9.34 s cold / 6.49 s warm → 0.50 s; point-predicate guard 4.46 s → 1.27 s;
  caster guard 0.86 s → 0.24 s; every assertion unchanged and no `slow_ok` marker.
- **Lesson:** A whole-tree AST guard pays every parse inside its timed budget; a
  redundant warm hook can hide that until runner contention exposes it. Filter on
  text first and pin the prefilter with a planted spelling. Do not paper over a
  load-sensitive guard with `slow_ok` while a structural speedup is available.
  See section 8.10.4, PF-TST-47 and the commit for #1335.
