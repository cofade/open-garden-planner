## Case study: expanded tool details absorbed spare space (#1284)

**Symptom.** The Details toggle left a large gap in a short conversation.
**Wrong theory.** The fixed height of the JSON viewer would constrain its frame.
**Evidence.** The probe printed `[CARD] expanded height and hint: 509 198`.
**Cause.** The frame still accepted spare vertical space in the timeline.
**Fix.** Set a fixed vertical size policy on the card itself.
**Lesson.** Measure every expandable sibling with its details open in a tall
window. See `test_tool_details_fit_their_contents`.
