## Case study: short assistant messages stretched vertically (#1284)

**Symptom.** A one-line question left a large gap between the speaker and the text.
**Wrong theory.** Markdown layout or margins inflated the document.
**Evidence.** The themed probe printed `[CHAT] question 210 58 20` for actual
height, size hint and body height. The UI test measured 342 px for a 58 px hint.
**Cause.** The outer frame accepted spare height in the scroll area's layout.
**Fix.** Give the frame a fixed vertical size policy while updating the body
height as text wraps. The same probe measured 58 px.
**Lesson.** Measure the document, frame and layout separately. Pin the frame's
height against its hint in `test_short_question_does_not_absorb_spare_height`.
