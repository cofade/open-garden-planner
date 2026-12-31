## Case study: a successful test left onboarding incomplete (#1285)

**Symptom.** Saving a successfully tested environment credential left onboarding false.
**Wrong theory.** A successful test always followed a field edit.
**Evidence.** The probe logged [ONBOARD] tested, dirty Connected. Save to use this model. False.
**Cause.** The environment supplied the missing key before the form opened, so Save exited early.
**Fix.** A current successful test marks incomplete setup for Save. Keep an unselected
provider's model blank when reopening or switching.
**Lesson.** Exercise the initial state with environment overrides and no edits.
See test_successful_environment_test_enables_onboarding_only_on_save.
