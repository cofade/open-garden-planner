## Case study: a completed tool kept its light icon in dark mode (#1284)

**Symptom.** The check mark almost disappeared after a live theme switch.
**Wrong theory.** The shared SVG cache returned the old colour.
**Evidence.** After switching, the probe logged
[ICON] actual, expected 6219112644610 13851269529602.
**Cause.** The label retained its first pixmap even though the cache returned
a new one. Completed cards had already left the pending calls map.
**Fix.** Each card refreshes its outcome icon through apply_theme_colors.
**Lesson.** Check completed content as well as running animations on a palette
change. See test_turn_controls_and_tool_status.
