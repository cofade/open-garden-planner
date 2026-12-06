---
id: ADR-087
title: "Georeference dialog, cursor GPS readout and opt-in Google address lookup"
status: "Accepted (Part 2 of #1041)."
refs: ["#1041"]
---

# ADR-087: Georeference dialog, cursor GPS readout and opt-in Google address lookup

**Status**: Accepted (Part 2 of #1041).

**Context**: ADR-086 stores one georeference per plan and lets an agent or a satellite import set it, but a user could only see it through an agent and only clear it from the menu. #1041 also asks for a manual edit dialog, a coordinate readout, and an optional address lookup through Google Geocoding that never contacts Google unless the user turned it on.

**Decision**:

1. **The dialog is a view of one operation.** File > Set Georeference... (`ui/dialogs/georeference_dialog.py`) collects latitude, longitude, the plan point they belong to, the two scales, an extra rotation and a north-lock tick. Its OK runs the `set_georeference` operation (`ui/operations/plan.py`), the body the agent's tool runs, so the edit is one undo step through `SetGeoreferenceCommand`, is validated by the same builder, and an unchanged OK pushes nothing. The menu action is bound with `op="set_georeference"`. The dialog validates with `PlanGeoreference` before it closes, so a bad value is explained in the dialog. Saving replaces a calibration (control points, residual correction): the dialog says so when it opens on a calibrated georeference. Editing the control points themselves stays an agent operation (`calibrate_georeference`).
2. **The readout is a status-bar label.** While the plan has a georeference, `GardenPlannerApp.geo_label` shows the cursor's latitude and longitude (`scene_to_gps` with the plan's north, signed decimal degrees to six places through `core/i18n.format_lat_lon`). It is hidden without a georeference, follows `georeference_changed` and a north change, and shows a dash for a point the projection refuses (beyond a pole, half the world from the origin) instead of a wrong position. It changes no data, so it needs no operation.
3. **Address lookup is opt-in twice and has one caller.** `services/geocoding_service.geocode_address` refuses before any connection unless `enabled is True` (the Preferences tick `online/google_geocoding_enabled`, **off by default**) and a key is given. The dialog builds its Address row only when the menu handler passes a key, which it does only when the tick is on and a Google Maps key resolves (the same resolution as the satellite import); otherwise the dialog says the lookup is off. Only a click on *Look up* sends anything, on a worker thread; there is no agent tool, so an assistant cannot start it. A result fills the latitude and longitude fields and changes nothing else; a place within 0.1 degrees of a pole is refused (the model's latitude limit).
4. **The key never leaks.** The key is a URL parameter, so a `requests` exception, which can quote the URL, is never passed on: an error is a fixed message with a stable `code` the dialog translates. Google's free-text `error_message` is never shown. The answer is read in 16 KB chunks and refused above 256 KB, parsed strictly (finite numbers inside the WGS84 range, no booleans) and the first result is used.
5. **The opt-in is not an operation.** `AppSettings.geocoding_enabled` is written only by the Preferences dialog, like the API keys and the Agent API switches (section 8.19): an agent must not be able to switch a network egress on. Its write is therefore a deliberate, owner-approved new row in the parity baseline (`quality/agent-parity-baseline.json`, `G2_writes`, next to the key rows): a user-only opt-in, off by default, with no network traffic unless it is on. PRIVACY.md has its own row and `tests/unit/test_privacy_inventory.py` lists the module.

**Alternatives considered**:
- *Geocode through Nominatim or another free service.* Rejected: #1041 names Google Geocoding, the app already has a Google key and a disclosure for it, and a second provider is a second privacy row.
- *Search the address inside the existing satellite map picker.* Rejected: the picker is a billed map session for a different job; a plan that has no satellite picture still needs its anchor.
- *A geocoding agent tool.* Rejected: it would spend the user's Google quota on an assistant's say-so, which PRIVACY.md reserves to explicit user clicks for this feature.

**Consequences**: One new network module (`services/geocoding_service.py`) with a PRIVACY.md row. The `geocoding_enabled` setting write is a new site outside `ui/operations/` in the parity gate's G2 count. Tests: `tests/unit/test_geocoding_service.py`, `tests/integration/test_georeference_dialog.py`, `tests/unit/test_privacy_inventory.py`. FR-GEO-08...10.
