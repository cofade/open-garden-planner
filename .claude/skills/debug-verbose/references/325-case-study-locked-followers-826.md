# Case study: locked followers moved with an unlocked selection (#826)

**Symptom.** Aligning an unlocked bed moved a tomato on a locked layer.
A drag could deform a locked polygon and an EQUAL resize could change a locked partner.

**Wrong theory.** Checking selection and item translations would protect every
object. A locked vertex moved even when the solver returned no item delta.

**Trace.** `[CARRY]` showed a carried plant moving −100 cm after
`expand_with_bed_children`. `[DRAG-LOCK] True {}` preceded a vertex delta of
(11.56, 57.30) during rotation. A locked EQUAL width went from 200 to 360 cm.

**Root cause and fix.** The solver and bed expansion extend the write set after
selection checks. Preflight actual targets and vertex deltas, restore rejected
previews and record accepted vertex moves with the drag. See PF-API-30.

**Lesson.** Compare complete serialized states and both history depths. At the
protocol boundary test bad JSON types too. A walk pitch of `true` reached the
operation as 1° until `StrictFloat` rejected it before conversion.

## Case study: a local soil edit requested the weather (#826)

**Symptom.** Recording and editing a laboratory result could send the plan's
coordinates to Open-Meteo even while the calendar was hidden.

**Wrong theory.** Rebuilding the calendar after a soil change only updated local
tasks. A spy on the forecast holder recorded `[True, True]` for those two edits.
The call stack ran through `refresh_after_soil_write` and `refresh`'s
weather request.

**Fix and lesson.** Use `refresh_plan_data` after a soil write and for deferred
history updates. Test with coordinates set and count requests at the holder,
where a warm cache cannot mask an unintended fetch.

## Case study: dragging an EQUAL polygon edge raised AttributeError (#826)

**Symptom.** Dragging a polygon handle crashed with either a locked or an
unlocked rectangle as its EQUAL partner.

**Wrong theory and trace.** Every resizable follower has a rect, so the
snapshot assumed the leader had one too. `[EQUAL] capture PolygonItem 1`
preceded the failing `item.rect()` call before propagation even began.

**Fix and lesson.** Capture polygon vertices and position for rollback and
include follower sizes in the same undo step. Exercise both outcomes on a
real handle, including one undo and redo of the accepted frame.
