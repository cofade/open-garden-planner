## Case study: a locked vault blocked keyless models (#1285)

**Symptom.** Saving a local preset or changing its model required vault access.
**Wrong theory.** Matching the endpoint to the saved URL always establishes a binding.
**Evidence.** The isolated tests printed `[BOUND] orphan loaded: True` and
`[BOUND] keyless unavailable: True`.
**Cause.** Two absent settings compared equal. Saving an empty key also queried
the vault for a credential to delete when no binding existed.
**Fix.** Require a nonempty matching URL before reading, and skip vault access
when saving a keyless configuration without a binding. Disable connection tests
while a required key is inaccessible. Reject repeated trailing dots in hostnames.
**Lesson.** Exercise fresh settings with a populated vault and a locked vault.
See `test_locked_vault_allows_keyless_models_and_disables_cloud_test`.
