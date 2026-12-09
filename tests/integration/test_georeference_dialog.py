"""Manual georeference dialog, cursor GPS readout and opt-in address lookup (#1041)."""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core import georeference as geo
from open_garden_planner.core.i18n import format_lat_lon
from open_garden_planner.services import geocoding_service as svc
from open_garden_planner.ui.dialogs.georeference_dialog import GeoreferenceDialog

BERLIN = {
    "origin_lat": 52.52, "origin_lon": 13.405, "origin_x_cm": 100.0, "origin_y_cm": 200.0,
    "cm_per_meter_x": 100.0, "cm_per_meter_y": 100.0, "rotation_deg": 0.0,
}


@pytest.fixture()
def app(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        GardenPlannerApp, "_confirm_discard_changes", lambda _self: True, raising=False
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


@pytest.fixture()
def geocoding_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The consent the GUI-only prepare operation checks; these tests click Look up."""
    monkeypatch.setattr(get_settings(), "geocoding_enabled", True)


def _depth(win: Any) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


def _run_menu(app: Any, monkeypatch: pytest.MonkeyPatch, fill: Any) -> None:
    """Trigger File > Set Georeference... with a dialog the test fills in and accepts."""

    def fake_exec(self: GeoreferenceDialog) -> int:
        fill(self)
        self._on_accept()
        return int(self.result())

    monkeypatch.setattr(GeoreferenceDialog, "exec", fake_exec)
    app._on_set_georeference()


def _fill_berlin(d: GeoreferenceDialog) -> None:
    d.lat_spin.setValue(52.52)
    d.lon_spin.setValue(13.405)
    d.x_spin.setValue(100.0)
    d.y_spin.setValue(200.0)


def test_the_menu_dialog_sets_the_georeference_as_one_undo_step(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pm = app._project_manager
    assert pm.georeference is None
    before = _depth(app)
    _run_menu(app, monkeypatch, _fill_berlin)
    assert _depth(app) == before + 1
    g = pm.georeference
    assert g is not None
    assert (g.origin_lat, g.origin_lon, g.origin_x_cm, g.origin_y_cm) == (52.52, 13.405, 100.0, 200.0)
    assert g.fit_north_angle_deg is None
    app.canvas_view.command_manager.undo()
    assert pm.georeference is None
    app.canvas_view.command_manager.redo()
    assert pm.georeference == g


def test_the_dialog_edits_an_existing_georeference_and_can_lock_north(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run_menu(app, monkeypatch, _fill_berlin)
    before = _depth(app)

    def edit(d: GeoreferenceDialog) -> None:
        assert d.lat_spin.value() == 52.52  # opened on the stored values
        d.rotation_spin.setValue(15.0)
        d.lock_check.setChecked(True)

    _run_menu(app, monkeypatch, edit)
    g = app._project_manager.georeference
    assert g is not None and g.rotation_deg == 15.0
    assert g.fit_north_angle_deg == app._project_manager.north_angle_deg
    assert _depth(app) == before + 1


def test_accepting_the_dialog_unchanged_pushes_no_undo_step(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run_menu(app, monkeypatch, _fill_berlin)
    before = _depth(app)
    _run_menu(app, monkeypatch, lambda _d: None)
    assert _depth(app) == before


def test_a_bad_value_keeps_the_dialog_open_and_explains(qtbot: Any) -> None:
    d = GeoreferenceDialog(None, (0.0, 0.0), None)
    qtbot.addWidget(d)
    d.lat_spin.setValue(10.0)
    d.scale_x_spin.setValue(100.0)
    d.scale_y_spin.setValue(100.0)
    d.x_spin.setValue(0.0)
    d.y_spin.setValue(0.0)
    d.scale_x_spin.setMinimum(0.0)
    d.scale_x_spin.setValue(0.0)  # below the model's minimum scale
    d._on_accept()
    assert d.result() != QDialog.DialogCode.Accepted
    assert not d.error_label.isHidden()
    assert "cm_per_meter" not in d.error_label.text()  # translated text, no internal names
    assert "latitude" in d.error_label.text().lower()


def test_a_calibrated_georeference_is_flagged_in_the_dialog(app: Any, qtbot: Any) -> None:
    from open_garden_planner.ui.operations.plan import calibrate_georeference

    calibrate_georeference(
        app._agent_host.op_context,
        control_points=[
            {"x_cm": 0.0, "y_cm": 0.0, "lat": 52.52, "lon": 13.405},
            {"x_cm": 2000.0, "y_cm": 0.0, "lat": 52.52, "lon": 13.40527},
        ],
        append=False,
    )
    g = app._project_manager.georeference
    assert g is not None and g.control_points
    d = GeoreferenceDialog(g, (0.0, 0.0), None)
    qtbot.addWidget(d)
    assert not d.calibration_note.isHidden()


def test_the_readout_follows_the_georeference_and_the_cursor(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert app.geo_label.isHidden()
    _run_menu(app, monkeypatch, _fill_berlin)
    app.update_coordinates(100.0, 200.0)
    assert not app.geo_label.isHidden()
    lat, lon = geo.scene_to_gps(
        100.0, 200.0, app._project_manager.georeference,
        north_angle_deg=app._project_manager.north_angle_deg,
    )
    assert (round(lat, 6), round(lon, 6)) == (52.52, 13.405)
    assert "52.520000" in app.geo_label.text() and "13.405000" in app.geo_label.text()
    app.update_coordinates(100.0, 100.0)  # 1 m up the plan
    assert "52.520000" not in app.geo_label.text()
    app.canvas_view.command_manager.undo()
    assert app.geo_label.isHidden()


def test_a_point_that_cannot_be_inverted_shows_a_dash(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _run_menu(app, monkeypatch, _fill_berlin)

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise geo.GeoreferenceError("beyond the pole")

    import open_garden_planner.app.application as app_mod

    monkeypatch.setattr(app_mod, "scene_to_gps", refuse)
    app.update_coordinates(1.0, 1.0)
    assert app.geo_label.text().endswith("—")


# --- address lookup (opt-in) ------------------------------------------------------


def test_the_dialog_offers_no_lookup_without_a_key(qtbot: Any) -> None:
    d = GeoreferenceDialog(None, (0.0, 0.0), None)
    qtbot.addWidget(d)
    assert d.address_edit is None and d.lookup_button is None
    assert "off" in d.lookup_status.text()


def test_the_menu_offers_the_lookup_only_when_enabled_and_keyed(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str | None] = []

    def capture(self: GeoreferenceDialog) -> int:
        seen.append(self._lookup_key)
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(GeoreferenceDialog, "exec", capture)
    monkeypatch.setattr(app, "_resolved_google_maps_api_key", lambda: "KEY")
    settings = get_settings()
    settings.geocoding_enabled = False
    app._on_set_georeference()
    settings.geocoding_enabled = True
    app._on_set_georeference()
    monkeypatch.setattr(app, "_resolved_google_maps_api_key", lambda: "")
    app._on_set_georeference()
    settings.geocoding_enabled = False
    assert seen == [None, "KEY", None]


def test_a_lookup_fills_the_fields_and_sends_only_on_click(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    sent: list[tuple[str, str, bool]] = []

    def fake(
        address: str, *, api_key: str, enabled: bool, **_: Any
    ) -> svc.GeocodeResult:
        sent.append((address, api_key, enabled))
        return svc.GeocodeResult(48.8584, 2.2945, "Eiffel Tower, Paris")

    monkeypatch.setattr(svc, "geocode_address", fake)
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    assert sent == []  # building the dialog and typing send nothing
    assert d.address_edit is not None and d.lookup_button is not None
    d.address_edit.setText("Eiffel Tower")
    assert sent == []
    d.lookup_button.click()
    qtbot.waitUntil(lambda: d.lat_spin.value() != 0.0, timeout=5000)
    assert sent == [("Eiffel Tower", "KEY", True)]
    assert (d.lat_spin.value(), d.lon_spin.value()) == (48.8584, 2.2945)
    assert "Eiffel Tower" in d.lookup_status.text()
    qtbot.waitUntil(lambda: d.lookup_button.isEnabled(), timeout=5000)


def test_a_failed_lookup_is_explained_and_changes_nothing(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    def fail(*_a: Any, **_k: Any) -> Any:
        raise svc.GeocodingError("secret text", "no_match")

    monkeypatch.setattr(svc, "geocode_address", fail)
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    assert d.address_edit is not None and d.lookup_button is not None
    d.address_edit.setText("Nowhere")
    d.lookup_button.click()
    qtbot.waitUntil(lambda: "failed" in d.lookup_status.text(), timeout=5000)
    assert "secret text" not in d.lookup_status.text()
    assert (d.lat_spin.value(), d.lon_spin.value()) == (0.0, 0.0)


def test_a_place_near_a_pole_is_refused_by_the_dialog(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    monkeypatch.setattr(
        svc, "geocode_address",
        lambda *_a, **_k: svc.GeocodeResult(-89.95, 0.0, "South Pole"),
    )
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("South Pole")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    qtbot.waitUntil(lambda: "pole" in d.lookup_status.text(), timeout=5000)
    assert d.lat_spin.value() == 0.0


def test_preferences_round_trip_the_opt_in(app: Any, qtbot: Any) -> None:
    from open_garden_planner.ui.dialogs.preferences_dialog import PreferencesDialog

    settings = get_settings()
    settings.geocoding_enabled = False
    dialog = PreferencesDialog(operation_context=app._agent_host.op_context)
    qtbot.addWidget(dialog)
    assert dialog._geocoding_check.isChecked() is False
    dialog._geocoding_check.setChecked(True)
    dialog._save_and_accept()
    assert settings.geocoding_enabled is True
    settings.geocoding_enabled = False


# --- review round 1 ----------------------------------------------------------------


def test_an_untouched_dialog_keeps_non_round_stored_values(qtbot: Any) -> None:
    stored = geo.PlanGeoreference(
        origin_lat=52.5200123456, origin_lon=13.4050987654, origin_x_cm=1234.5678,
        origin_y_cm=-9.8765, cm_per_meter_x=100.0004, cm_per_meter_y=99.9996,
        rotation_deg=12.3456,
    )
    d = GeoreferenceDialog(stored, (0.0, 0.0), None)
    qtbot.addWidget(d)
    v = d.values()
    assert (v["origin_lat"], v["origin_x_cm"], v["cm_per_meter_x"], v["rotation_deg"]) == (
        stored.origin_lat, stored.origin_x_cm, stored.cm_per_meter_x, stored.rotation_deg,
    )
    d.rotation_spin.setValue(20.0)  # editing one field leaves the others unrounded
    v = d.values()
    assert v["rotation_deg"] == 20.0 and v["origin_lat"] == stored.origin_lat


def test_ok_on_an_untouched_locked_georeference_keeps_its_old_north(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations.plan import set_georeference

    set_georeference(app._agent_host.op_context, **BERLIN, north_lock=True)
    locked = app._project_manager.georeference
    assert locked is not None and locked.fit_north_angle_deg is not None
    app._project_manager.set_north_angle(40.0)  # the plan's north moves on; the lock must not
    before = _depth(app)
    _run_menu(app, monkeypatch, lambda _d: None)
    assert _depth(app) == before
    assert app._project_manager.georeference == locked


def test_ok_on_an_untouched_calibrated_georeference_keeps_the_calibration(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations.plan import calibrate_georeference

    calibrate_georeference(
        app._agent_host.op_context,
        control_points=[
            {"x_cm": 0.0, "y_cm": 0.0, "lat": 52.52, "lon": 13.405},
            {"x_cm": 2000.0, "y_cm": 0.0, "lat": 52.52, "lon": 13.40527},
        ],
        append=False,
    )
    calibrated = app._project_manager.georeference
    before = _depth(app)
    _run_menu(app, monkeypatch, lambda _d: None)
    assert _depth(app) == before
    assert app._project_manager.georeference == calibrated


def test_ok_on_an_untouched_non_round_georeference_pushes_no_undo_step(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations.plan import set_georeference

    set_georeference(
        app._agent_host.op_context, origin_lat=52.5200123456, origin_lon=13.4050987654,
        origin_x_cm=1234.5678, origin_y_cm=2.0, cm_per_meter_x=100.0004, rotation_deg=12.3456,
    )
    before = _depth(app)
    stored = app._project_manager.georeference
    _run_menu(app, monkeypatch, lambda _d: None)
    assert _depth(app) == before
    assert app._project_manager.georeference == stored


def test_closing_the_dialog_mid_lookup_does_not_block_or_crash(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    import threading

    release = threading.Event()

    def slow(*_a: Any, **_k: Any) -> svc.GeocodeResult:
        release.wait(10)
        return svc.GeocodeResult(1.0, 2.0, "late")

    monkeypatch.setattr(svc, "geocode_address", slow)
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("Slow")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    qtbot.waitUntil(lambda: d._worker is not None and d._worker.isRunning(), timeout=5000)
    worker = d._worker
    d.reject()  # returns at once although the lookup is still running
    assert worker is not None and worker.isRunning()
    release.set()
    from open_garden_planner.core import worker_lifecycle

    qtbot.waitUntil(lambda: worker not in worker_lifecycle._RETIRING_WORKERS, timeout=5000)
    assert (d.lat_spin.value(), d.lon_spin.value()) == (0.0, 0.0)  # the late answer is dropped


def test_no_agent_tool_mentions_geocoding_or_the_address_lookup() -> None:
    """The lookup and its consent are GUI only: the published tool surface never names them."""
    import json
    from pathlib import Path

    surface = (Path(__file__).resolve().parents[1] / "data" / "agent_api_surface.json").read_text(
        encoding="utf-8"
    )
    assert "geocod" not in surface.lower()
    assert "address_lookup" not in surface.lower()
    data = json.loads(surface)
    assert data  # the snapshot is real, so the two checks above looked at something


def test_ok_is_refused_when_an_agent_set_the_georeference_during_the_dialog(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations.plan import set_georeference

    def fake_exec(self: GeoreferenceDialog) -> int:
        _fill_berlin(self)
        # a write-enabled agent calibrates the same plan while the dialog is up
        set_georeference(
            app._agent_host.op_context, origin_lat=10.0, origin_lon=20.0, origin_x_cm=0.0,
            origin_y_cm=0.0,
        )
        self._on_accept()
        return int(self.result())

    monkeypatch.setattr(GeoreferenceDialog, "exec", fake_exec)
    before = _depth(app)
    agent_value = None
    app._on_set_georeference()
    agent_value = app._project_manager.georeference
    assert agent_value is not None and agent_value.origin_lat == 10.0  # the agent's, kept
    assert _depth(app) == before + 1  # only the agent's step, none from OK


def test_ok_is_refused_when_another_plan_was_opened_during_the_dialog(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(self: GeoreferenceDialog) -> int:
        _fill_berlin(self)
        app.canvas_scene.reset_document_diagnostics()  # what opening another plan does
        self._on_accept()
        return int(self.result())

    monkeypatch.setattr(GeoreferenceDialog, "exec", fake_exec)
    before = _depth(app)
    app._on_set_georeference()
    assert app._project_manager.georeference is None
    assert _depth(app) == before


def test_a_result_queued_before_cancel_is_dropped(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    monkeypatch.setattr(
        svc, "geocode_address", lambda *_a, **_k: svc.GeocodeResult(40.0, 50.0, "queued")
    )
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("Queued")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    worker = d._worker
    assert worker is not None
    worker.wait(5000)  # the answer is now queued for the GUI thread
    d.reject()  # Cancel before the queued signals are delivered
    qtbot.wait(100)
    assert (d.lat_spin.value(), d.lon_spin.value()) == (0.0, 0.0)


def test_a_running_lookup_is_retained_for_the_app_exit_drain(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    import threading

    from open_garden_planner.core import worker_lifecycle

    release = threading.Event()
    monkeypatch.setattr(
        svc, "geocode_address",
        lambda *_a, **_k: (release.wait(10), svc.GeocodeResult(1.0, 2.0, "x"))[1],
    )
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("Pending")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    qtbot.waitUntil(lambda: d._worker is not None and d._worker.isRunning(), timeout=5000)
    worker = d._worker
    assert worker in worker_lifecycle._RETIRING_WORKERS  # what main.py drains at exit
    d.reject()
    release.set()
    worker_lifecycle.drain_retiring_workers(timeout_ms=5000)
    assert worker not in worker_lifecycle._RETIRING_WORKERS


def test_a_stored_rotation_outside_the_field_range_is_kept_when_untouched(qtbot: Any) -> None:
    stored = geo.PlanGeoreference(origin_lat=52.0, origin_lon=13.0, rotation_deg=721.0)
    d = GeoreferenceDialog(stored, (0.0, 0.0), None)
    qtbot.addWidget(d)
    assert d.rotation_spin.value() == 1.0  # the same angle, inside the range
    assert d.values()["rotation_deg"] == 721.0
    assert d.is_unchanged()


def test_closing_the_dialog_cancels_the_running_lookup(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    import threading

    started = threading.Event()
    stopped = threading.Event()

    def fake(address: str, *, api_key: str, enabled: bool, cancel: Any) -> Any:
        started.set()
        cancel.wait(5)
        stopped.set()
        raise svc.GeocodingError("cancelled", "unreachable")

    monkeypatch.setattr(svc, "geocode_address", fake)
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("Slow")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    qtbot.waitUntil(started.is_set, timeout=5000)
    d.reject()
    qtbot.waitUntil(stopped.is_set, timeout=2000)


def test_the_dialog_is_disposed_after_each_use(
    app: Any, monkeypatch: pytest.MonkeyPatch, qtbot: Any
) -> None:
    from PyQt6 import sip

    _run_menu(app, monkeypatch, _fill_berlin)
    qtbot.waitUntil(
        lambda: not [
            d for d in app.findChildren(GeoreferenceDialog) if not sip.isdeleted(d)
        ],
        timeout=2000,
    )


def test_a_cancelled_lookup_is_drained_before_app_exit(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, geocoding_on: None
) -> None:
    from open_garden_planner.core import worker_lifecycle

    def fake(address: str, *, api_key: str, enabled: bool, cancel: Any) -> Any:
        cancel.wait(10)
        raise svc.GeocodingError("cancelled", "unreachable")

    monkeypatch.setattr(svc, "geocode_address", fake)
    d = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(d)
    d.address_edit.setText("Pending")  # type: ignore[union-attr]
    d.lookup_button.click()  # type: ignore[union-attr]
    qtbot.waitUntil(lambda: d._worker is not None and d._worker.isRunning(), timeout=5000)
    worker = d._worker
    assert worker in worker_lifecycle._RETIRING_WORKERS
    d.reject()  # cancels the lookup through the worker
    worker_lifecycle.drain_retiring_workers(timeout_ms=5000)
    assert worker not in worker_lifecycle._RETIRING_WORKERS


def test_the_attribution_sits_beside_the_lookup_result(qtbot: Any) -> None:
    with_lookup = GeoreferenceDialog(None, (0.0, 0.0), "KEY")
    qtbot.addWidget(with_lookup)
    assert not with_lookup.attribution_label.isHidden()
    # A provider address is untrusted; rich-text auto-detection would let it load a
    # resource while Qt renders the label.
    assert with_lookup.lookup_status.textFormat() == Qt.TextFormat.PlainText
    without = GeoreferenceDialog(None, (0.0, 0.0), None)
    qtbot.addWidget(without)
    assert without.attribution_label.isHidden()


def _file_menu_action(app: Any) -> Any:
    """The real File > Set Georeference... QAction, found through the File menu."""
    from PyQt6.QtWidgets import QMenu

    from open_garden_planner.ui.operations.binding import OP_PROPERTY

    file_menu = next(
        menu for menu in app.menuBar().findChildren(QMenu) if menu.title() == app.tr("&File")
    )
    found = [a for a in file_menu.actions() if a.property(OP_PROPERTY) == "set_georeference"]
    assert len(found) == 1
    return found[0]


def test_the_file_action_opens_the_dialog_and_the_readout_tracks_north_and_a_plan_load(
    app: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    def fake_exec(self: GeoreferenceDialog) -> int:
        _fill_berlin(self)
        self._on_accept()
        return int(self.result())

    monkeypatch.setattr(GeoreferenceDialog, "exec", fake_exec)
    _file_menu_action(app).trigger()  # the menu's own action, not the handler
    assert app._project_manager.georeference is not None

    def shown() -> str:
        return app.geo_label.text()

    app.update_coordinates(500.0, 700.0)  # a fixed cursor, away from the anchor
    before = shown()
    assert "52.520000" not in before
    app._project_manager.set_north_angle(app._project_manager.north_angle_deg + 30.0)
    after_north = shown()
    assert after_north != before  # the same cursor reads another place under another north
    georef = app._project_manager.georeference
    lat, lon = geo.scene_to_gps(
        500.0, 700.0, georef, north_angle_deg=app._project_manager.north_angle_deg
    )
    assert after_north.endswith(format_lat_lon(lat, lon))
    # a plan load refreshes the readout: a plain plan hides it, the georeferenced one shows it
    geo_plan = tmp_path / "georeferenced.ogp"
    app._save_to_file(geo_plan)
    app._on_clear_georeference()  # the normal Clear action, to make a plain fixture
    assert app._project_manager.georeference is None
    plain_plan = tmp_path / "plain.ogp"
    app._save_to_file(plain_plan)
    app._open_project_file(str(geo_plan))
    assert not app.geo_label.isHidden()  # a load that adds a georeference shows it
    app._open_project_file(str(plain_plan))
    assert app.geo_label.isHidden()  # a load without one hides it
