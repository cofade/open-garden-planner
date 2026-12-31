## Case study: a hidden dock kept an idle session after disabling the provider (#1285)

**Symptom.** The previous session stayed in memory until the dock reopened.
**Wrong theory.** Checking whether the dock was visible or running covered every session.
**Evidence.** After disabling the provider, the integration probe printed
[HIDDEN] config/session retained True True.
**Cause.** The host keeps its configuration and session between turns, including while hidden.
**Fix.** On Save refresh a visible dock or a configured host. Read configured state
from the host so the dock and Save handler share the same decision.
**Lesson.** Exercise the independent Preferences path with a closed, idle conversation.
See test_onboarding_and_provider_switch.
