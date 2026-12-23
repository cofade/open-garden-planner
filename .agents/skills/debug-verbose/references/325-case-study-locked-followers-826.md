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
