## Case study: a locked previous endpoint blocked a local preset (#1285)

**Symptom.** Switching to a keyless URL failed when a prior compatible endpoint had a key.
**Wrong theory.** Checking for an unbound profile also covered switching from a bound one.
**Evidence.** Both starting providers logged [SWITCH] unavailable, test, saved True False False.
**Cause.** The field kept the previous lock state. Save then tried to delete an inaccessible key.
**Fix.** Refresh the key controls on endpoint changes. Revoke the binding and shadow an
inaccessible credential on a keyless switch. Require a successful deletion on the same URL.
Warn about plaintext only when storage requires it or a fallback key is present.
**Lesson.** Cross the prior binding, backend state and destination in the test matrix.
See test_locked_bound_key_does_not_block_a_different_local_model.
