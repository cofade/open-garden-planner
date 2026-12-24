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

## Case study: scale_polygon refused an EQUAL edge the handle resized (#826)

**Symptom.** Scaling a 300 cm edge to 360 cm failed as unsatisfiable, even
when the partner was editable. A locked partner got the same refusal.

**Wrong theory and trace.** Sharing the resize command alone gave no guarantee
of equal results. `[POLY] partners []` showed the missing follower. The
`[POLY] handle` trace showed a 368 cm edge after a 60 cm drag because the
handle started with the painted margin of 4 cm on each side.

**Fix and lesson.** Start the handle at the vertex bounds. Trial the same
EQUAL propagation with the polygon apply function, pin changed partners for
the solve and return them with the result. Compare both paths on the same
plan through undo and redo, including the refusal code for a locked partner.

## Case study: a circle handle skipped its EQUAL partner (#826)

**Symptom.** A 60 cm drag changed one circle's diameter from 200 to 260 cm.
Its partner stayed at 200 cm. Locking the partner still allowed the drag.

**Wrong theory and trace.** The shared handle appeared to capture every
partner. `[EQUAL] circle start None` traced the call from `begin_drag` into
a circle override that saved only the source rect and position.

**Fix and lesson.** Let the handle own the starting geometry. Use the same
mixin to capture partners and record their changes for rectangles, circles
and polygons. Exercise real handles with unlocked and locked partners, then
compare the sizes and history with the corresponding geometry operation.

### Rejected preview state

The geometry could be correct while the floating size still reported a refused
resize. The test read `isVisible() == True` after rollback, before release.
The preview had already drawn the proposed size. Hide it on refusal. A drag
back to the origin also left a vertex at 1303 instead of 1300 cm without a
command. Restore the first vertex sample before forgetting the gesture.

### Vertex release with a locked follower

Moving a free corner could erase a 0.4 cm residual on another polygon's locked
layer. The ordinary solver guard did not run. The operation test reported
`DID NOT RAISE OperationRefused` and the GUI history depth changed from 2 to 3.
Vertex release supplies its own follow-up, so it checks the returned corrections
before applying them. Test both entry points with a non-zero residual.
