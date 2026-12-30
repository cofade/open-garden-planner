## Case study: an offline endpoint switch exposed a stale credential (#1285)

**Symptom.** The fake vault returned the old compatible key for a new local URL.
**Wrong theory.** Clearing the form and comparing the stored endpoint protected all switches.
**Evidence.** The isolated probe printed
`[VAULT] restored credential present after offline switch: True`.
**Cause.** An offline save changed the endpoint and removed the fallback. Once the
vault returned, its previous key appeared to belong to the new endpoint.
**Fix.** Save the empty fallback choice and clear the endpoint binding. Only a
successful vault write or deletion can remove the fallback.
**Lesson.** Exercise changes of storage backend as well as changes of provider.
See `test_vault_recovery_never_retargets_a_saved_key`.
