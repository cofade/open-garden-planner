# Case study: a History edit rewrote untouched soil readings and a mode switch bypassed lab validation (#1169)

Editing only the notes of a laboratory soil test silently changed its readings: a measured
`n_ppm = 0.0` disappeared and `p_ppm = 12.345` came back as `12.3`. In the same editor,
switching a Rapitest kit record to Lab with no ppm stored a lab record the new-report path
refused; changing a kit level during that conversion was overwritten with the stored level.

- **Wrong theories.** First: `EditSoilTestCommand` must be rewriting the record from a stale
  snapshot (it does not; it replaces the record it is given). Second: `QDoubleSpinBox`'s
  one-decimal setting is display-only, so the model keeps the exact value (it does not: the
  widget's `value()` IS the rounded value). Third: the History save handler was not reached
  (it was; the written record was wrong). Fourth: the lab operation "has to keep the old kit
  levels" (that was the bug, not a requirement).
- **Key evidence.** A tagged print of the record before the write and the record handed to
  `edit_soil_record` showed `n_ppm=None` and `p_ppm=12.3` before the command ran. A probe of
  the widget showed `setValue(12.345)` then `value() == 12.3`, and `setValue(0.0)` displays the
  special-value text `—`, indistinguishable from blank. A second print of the conversion call
  showed the dialog's `new_record.n_level` was `4` while `edit_lab_soil_test` passed the
  stored `n_level=2` to `build_lab_soil_record_for_agent`, because the History handler sent
  only the lab fields and the operation copied every kit level from `existing`.
- **Root cause.** The dialog had no notion of "loaded but untouched": `result_record()`
  rebuilt every pH/ppm field from a lossy one-decimal widget, so a notes-only save rewrote
  them. Separately, the History path had two writers with different field sets: the dialog's
  record carried the edited kit levels, but `edit_lab_soil_test` only accepted the lab fields
  and reinstated the stored levels. The kit-to-lab conversion therefore both bypassed the
  new-report validation rule (because it was routed by `was_lab`, not by the destination
  mode) and dropped edits.
- **Fix.** The dialog snapshots the widget values after loading; `result_record()` keeps the
  stored value while the widget still displays what was loaded, so a measured `0.0` and a
  `12.345` survive untouched, and a changed widget still applies. Every Lab-mode History
  answer now runs `edit_lab_soil_test` before accepting, with the dialog's kit levels passed
  through the GUI-only `kit_levels` argument; a refusal is shown translated and the editor
  stays open. The new-report Save uses the same before-accept save handler.
- **Regression pins.** `tests/unit/test_lab_soil_test_operation.py` pins the dialog's exact
  preservation of `0.0`/`12.345` and the operation's `kit_levels` change;
  `tests/integration/test_lab_soil_test.py` pins a notes-only History edit, the out-of-range
  new report that stays open and is corrected, the kit→lab conversion with a changed kit
  level, and its one-undo restore.
- **Lesson.** A lossy widget plus a "write every field back" save path silently mutates data
  the user never touched. Give the dialog an explicit loaded/edited distinction, not a
  narrower widget range; and when two writers share one record, make the field set they pass
  explicit — a hidden field the dialog edits must not be reconstructed from the old record.
