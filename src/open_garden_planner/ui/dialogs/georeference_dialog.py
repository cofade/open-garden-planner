"""Edit the plan's georeference by hand: GPS anchor, scale and rotation (#1041, ADR-088).

The dialog only collects values. ``File > Set Georeference...`` runs the
``set_georeference`` operation with them, the body an agent's ``set_georeference`` runs, so
the edit is one undo step. The optional address lookup fills the latitude and longitude
fields; it is built only when the caller passes a key (Preferences opt-in on, key set),
and a click is the only thing that sends the address anywhere.
"""

from __future__ import annotations

import threading
from typing import Any

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.georeference import (
    MAX_CM_PER_METER,
    MAX_ORIGIN_LAT_DEG,
    MAX_SCENE_CM,
    MIN_CM_PER_METER,
    GeoreferenceError,
    PlanGeoreference,
)
from open_garden_planner.core.units import LengthStyle
from open_garden_planner.core.worker_lifecycle import retain_worker_until_finished
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import theme_color
from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox


class _GeocodeWorker(QThread):
    """Runs one address lookup off the GUI thread, and can stop it on Close."""

    found = pyqtSignal(float, float, str)
    failed = pyqtSignal(str)  # a GeocodingError code

    def __init__(self, address: str, api_key: str) -> None:
        super().__init__()
        self._address = address
        self._api_key = api_key
        self._cancel = threading.Event()

    def cancel(self) -> None:
        """Ask the service to stop; the read timeout bounds the remaining wait."""
        self._cancel.set()

    def run(self) -> None:
        from open_garden_planner.services import geocoding_service

        try:
            hit = geocoding_service.geocode_address(
                self._address, api_key=self._api_key, enabled=True, cancel=self._cancel
            )
        except geocoding_service.GeocodingError as exc:
            self.failed.emit(exc.code)
            return
        except Exception:
            self.failed.emit("bad_answer")
            return
        self.found.emit(hit.lat, hit.lon, hit.formatted_address)


class GeoreferenceDialog(QDialog):
    """Set where the plan lies on Earth.

    Args:
        current: the plan's georeference, or ``None`` for a plan that has none.
        default_origin_cm: the plan point a new georeference anchors (the canvas centre).
        lookup_api_key: the Google key for the address lookup, or ``None`` to leave the
            lookup out (Preferences opt-in off, or no key). Never read from settings here.
    """

    def __init__(
        self,
        current: PlanGeoreference | None,
        default_origin_cm: tuple[float, float],
        lookup_api_key: str | None = None,
        parent: QWidget | None = None,
        op_context: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Set Georeference"))
        self.setMinimumWidth(460)
        self._current = current
        self._lookup_key = lookup_api_key
        self._op_context = op_context
        self._worker: _GeocodeWorker | None = None
        self._closed = False
        self._setup_ui()
        self._load(current, default_origin_cm)
        # What each field shows after the spin boxes rounded the stored value. A field the
        # user did not touch keeps its stored float (see values()), so accepting an
        # unchanged dialog, or editing one field, never nudges the others.
        self._shown = self._spin_values()
        self._stored = self._stored_values(current)
        self._loaded_lock = self.lock_check.isChecked()

    # -- layout ---------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        intro = QLabel(
            self.tr(
                "Say which GPS position a point of the plan lies at, how large the plan "
                "is on the ground and how it is turned. The plan's north comes from "
                "Set North Orientation."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        gps = QGroupBox(self.tr("GPS position"))
        gps_form = QFormLayout(gps)
        self.lat_spin = QDoubleSpinBox()
        self.lat_spin.setRange(-MAX_ORIGIN_LAT_DEG, MAX_ORIGIN_LAT_DEG)
        self.lat_spin.setDecimals(6)
        self.lat_spin.setSuffix("°")
        gps_form.addRow(self.tr("Latitude:"), self.lat_spin)
        self.lon_spin = QDoubleSpinBox()
        self.lon_spin.setRange(-180.0, 180.0)
        self.lon_spin.setDecimals(6)
        self.lon_spin.setSuffix("°")
        gps_form.addRow(self.tr("Longitude:"), self.lon_spin)

        self.address_edit: QLineEdit | None = None
        self.lookup_button: QPushButton | None = None
        self.lookup_status = QLabel()
        # The provider's formatted address is untrusted text: plain text keeps Qt from
        # treating markup in it as rich text and loading a resource while rendering.
        self.lookup_status.setTextFormat(Qt.TextFormat.PlainText)
        self.lookup_status.setWordWrap(True)
        self.lookup_status.setProperty("hint", True)
        if self._lookup_key is not None:
            row = QHBoxLayout()
            self.address_edit = QLineEdit()
            self.address_edit.setMaxLength(200)
            self.address_edit.setPlaceholderText(self.tr("Street, town or place"))
            self.lookup_button = QPushButton(self.tr("Look up"))
            row.addWidget(self.address_edit, 1)
            row.addWidget(self.lookup_button)
            gps_form.addRow(self.tr("Address:"), row)
            self.lookup_status.setText(
                self.tr("Look up sends the address to Google Geocoding.")
            )
            bind_signal(
                self.lookup_button.clicked,
                self._on_lookup_clicked,
                op="prepare_address_lookup",
            )
        else:
            self.lookup_status.setText(
                self.tr(
                    "Address lookup is off. Turn it on in Preferences (Online) with a "
                    "Google Maps API key to find a position from an address."
                )
            )
        gps_form.addRow("", self.lookup_status)
        self.attribution_label = QLabel(self.tr("Address lookup by Google Maps Platform"))
        self.attribution_label.setProperty("hint", True)
        self.attribution_label.setVisible(self._lookup_key is not None)
        gps_form.addRow("", self.attribution_label)
        layout.addWidget(gps)

        plan = QGroupBox(self.tr("Plan point and scale"))
        plan_form = QFormLayout(plan)
        self.x_spin = LengthSpinBox(LengthStyle.COORDINATE)
        self.y_spin = LengthSpinBox(LengthStyle.COORDINATE)
        for spin in (self.x_spin, self.y_spin):
            spin.setRange(-MAX_SCENE_CM, MAX_SCENE_CM)
            spin.setDecimals(1)
        plan_form.addRow(self.tr("Plan X of this position:"), self.x_spin)
        plan_form.addRow(self.tr("Plan Y of this position:"), self.y_spin)
        self.scale_x_spin = QDoubleSpinBox()
        self.scale_y_spin = QDoubleSpinBox()
        for scale_spin in (self.scale_x_spin, self.scale_y_spin):
            scale_spin.setRange(MIN_CM_PER_METER, MAX_CM_PER_METER)
            scale_spin.setDecimals(3)
            scale_spin.setToolTip(
                self.tr("Plan centimetres per metre on the ground; 100 is true scale.")
            )
        plan_form.addRow(self.tr("Scale along X (cm per m):"), self.scale_x_spin)
        plan_form.addRow(self.tr("Scale along Y (cm per m):"), self.scale_y_spin)
        self.rotation_spin = QDoubleSpinBox()
        self.rotation_spin.setRange(-360.0, 360.0)
        self.rotation_spin.setDecimals(2)
        self.rotation_spin.setSuffix("°")
        self.rotation_spin.setToolTip(
            self.tr("Turns the plan on the ground on top of the plan's north.")
        )
        plan_form.addRow(self.tr("Extra rotation:"), self.rotation_spin)
        self.lock_check = QCheckBox(
            self.tr("Lock this georeference to the plan's north as it is now")
        )
        self.lock_check.setToolTip(
            self.tr(
                "Later changes to the plan's north then leave this GPS mapping as it is. "
                "Saving with this ticked locks to the north the plan has right now."
            )
        )
        plan_form.addRow("", self.lock_check)
        layout.addWidget(plan)

        self.calibration_note = QLabel()
        self.calibration_note.setWordWrap(True)
        self.calibration_note.setProperty("hint", True)
        self.calibration_note.hide()
        layout.addWidget(self.calibration_note)

        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {theme_color('error')};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(
        self, current: PlanGeoreference | None, default_origin_cm: tuple[float, float]
    ) -> None:
        if current is None:
            self.x_spin.setValue(default_origin_cm[0])
            self.y_spin.setValue(default_origin_cm[1])
            self.scale_x_spin.setValue(100.0)
            self.scale_y_spin.setValue(100.0)
            return
        self.lat_spin.setValue(current.origin_lat)
        self.lon_spin.setValue(current.origin_lon)
        self.x_spin.setValue(current.origin_x_cm)
        self.y_spin.setValue(current.origin_y_cm)
        self.scale_x_spin.setValue(current.cm_per_meter_x)
        self.scale_y_spin.setValue(current.cm_per_meter_y)
        rotation = current.rotation_deg
        if not -360.0 <= rotation <= 360.0:
            # The same angle inside the field's range (721 degrees shows as 1); an untouched
            # field still returns the stored value (see values()).
            rotation = ((rotation + 180.0) % 360.0) - 180.0
        self.rotation_spin.setValue(rotation)
        self.lock_check.setChecked(current.fit_north_angle_deg is not None)
        if current.affine_matrix is not None or current.control_points:
            self.calibration_note.setText(
                self.tr(
                    "This georeference was calibrated from ground-control points. "
                    "Saving it here replaces that calibration with the values above."
                )
            )
            self.calibration_note.show()

    # -- result ---------------------------------------------------------------

    @staticmethod
    def _stored_values(current: PlanGeoreference | None) -> dict[str, float]:
        if current is None:
            return {}
        return {
            "origin_lat": current.origin_lat,
            "origin_lon": current.origin_lon,
            "origin_x_cm": current.origin_x_cm,
            "origin_y_cm": current.origin_y_cm,
            "cm_per_meter_x": current.cm_per_meter_x,
            "cm_per_meter_y": current.cm_per_meter_y,
            "rotation_deg": current.rotation_deg,
        }

    def is_unchanged(self) -> bool:
        """``True`` when the dialog opened on a georeference and nothing was edited.

        Accepting it then must be a no-op: the operation would re-lock a locked
        georeference to the plan's north of this moment and drop a calibration.
        """
        return (
            bool(self._stored)
            and self._spin_values() == self._shown
            and self.lock_check.isChecked() == self._loaded_lock
        )

    def values(self) -> dict[str, Any]:
        """The ``set_georeference`` arguments the dialog describes.

        A field still showing what it showed on open returns the stored value unrounded.
        """
        result = self._spin_values()
        for key, stored in self._stored.items():
            if result[key] == self._shown[key]:
                result[key] = stored
        return result

    def _spin_values(self) -> dict[str, Any]:
        return {
            "origin_lat": self.lat_spin.value(),
            "origin_lon": self.lon_spin.value(),
            "origin_x_cm": self.x_spin.value(),
            "origin_y_cm": self.y_spin.value(),
            "cm_per_meter_x": self.scale_x_spin.value(),
            "cm_per_meter_y": self.scale_y_spin.value(),
            "rotation_deg": self.rotation_spin.value(),
            "north_lock": self.lock_check.isChecked(),
        }

    def _on_accept(self) -> None:
        # The same validation the operation runs, so a bad value is explained here and
        # the dialog stays open instead of the plan refusing it later.
        v = self.values()
        try:
            PlanGeoreference(
                origin_lat=v["origin_lat"],
                origin_lon=v["origin_lon"],
                origin_x_cm=v["origin_x_cm"],
                origin_y_cm=v["origin_y_cm"],
                cm_per_meter_x=v["cm_per_meter_x"],
                cm_per_meter_y=v["cm_per_meter_y"],
                rotation_deg=v["rotation_deg"],
            )
        except GeoreferenceError:
            # The model's own wording is English and names internal fields: the user gets
            # a translated sentence that names what they can edit.
            self.error_label.setText(
                self.tr(
                    "These values are not valid. Check the latitude, the plan position "
                    "and the scales."
                )
            )
            self.error_label.show()
            return
        self.accept()

    # -- address lookup ---------------------------------------------------------

    def _on_lookup_clicked(self) -> None:
        if (
            self._lookup_key is None
            or self.address_edit is None
            or self.lookup_button is None
            or self._worker is not None
        ):
            return
        address = self.address_edit.text().strip()
        if not address:
            self.lookup_status.setText(self.tr("Type an address first."))
            return
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.network import prepare_address_lookup

        try:
            request = prepare_address_lookup(
                self._op_context, address=address, api_key=self._lookup_key or ""
            )["request"]
        except OperationRefused as refused:
            self.lookup_status.setText(self._failure_text(refused.code))
            return
        self.lookup_button.setEnabled(False)
        self.lookup_status.setText(self.tr("Looking up the address…"))
        self._worker = _GeocodeWorker(request.address, request.api_key)
        self._worker.found.connect(self._on_found)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_lookup_finished)
        # Every signal is wired before it starts. The shared registry retains it from the
        # moment it runs (its own isRunning check closes the race with a worker that is
        # already done) and the app drains it at exit (core/worker_lifecycle.py): closing
        # the dialog or quitting mid-lookup can never destroy a running thread.
        self._worker.start()
        retain_worker_until_finished(self._worker)

    def _on_found(self, lat: float, lon: float, label: str) -> None:
        if self._closed:
            return
        if abs(lat) > MAX_ORIGIN_LAT_DEG:
            self._on_failed("pole")
            return
        self.lat_spin.setValue(lat)
        self.lon_spin.setValue(lon)
        self.lookup_status.setText(
            self.tr("Found: {place}").format(place=label or self.tr("(no name)"))
        )

    def _failure_text(self, code: str) -> str:
        texts = {
            "turned_off": self.tr("Address lookup is turned off in Preferences."),
            "no_key": self.tr("Address lookup needs a Google Maps API key."),
            "blank": self.tr("Type an address first."),
            "too_long": self.tr("The address is too long."),
            "no_match": self.tr("No place matches this address."),
            "refused": self.tr("Google Geocoding refused the request."),
            "http": self.tr("Google Geocoding answered with an error."),
            "unreachable": self.tr("Google Geocoding could not be reached."),
            "too_large": self.tr("The geocoding answer was too large."),
            "pole": self.tr("That place is too close to a pole to georeference."),
        }
        return texts.get(code, self.tr("The geocoding answer was not understood."))

    def _on_failed(self, code: str) -> None:
        if self._closed:
            return
        self.lookup_status.setText(
            self.tr("Lookup failed: {error}").format(error=self._failure_text(code))
        )

    def _on_lookup_finished(self) -> None:
        if self._closed:
            return
        if self.lookup_button is not None:
            self.lookup_button.setEnabled(True)
        self._worker = None

    def done(self, result: int) -> None:
        # Closing mid-lookup must not block the GUI: from here on no answer is delivered
        # (every slot checks the flag), the worker is asked to stop, and the registry
        # keeps it alive until it finishes (within one read timeout of the cancel). The
        # service's 10 s deadline stays below the app's 12 s shutdown drain.
        self._closed = True
        if self._worker is not None:
            self._worker.cancel()
        super().done(result)
