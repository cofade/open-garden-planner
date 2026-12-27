"""Plan surroundings across both views, documents and the live agent (#962)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QRectF

from open_garden_planner.core.project import FILE_VERSION, ProjectData, ProjectManager
from open_garden_planner.core.solar import SolarPosition
from open_garden_planner.core.surroundings import Surroundings
from open_garden_planner.core.templates import BUNDLED_EXAMPLES
from open_garden_planner.ui.canvas import sun_shadow_controller
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.sun_shadow_controller import SunShadowController
from tests.integration.test_shadow_overlay import BERLIN, _make_caster, _render


@pytest.mark.parametrize(("slug", "height"), [("balcony", 900), ("roof-terrace", 1500)])
@pytest.mark.parametrize("language", ["", "de", "es"])
def test_bundled_decks_are_above_the_street(
    qtbot: Any, slug: str, height: int, language: str,
) -> None:
    path = BUNDLED_EXAMPLES / language / f"{slug}.ogp"
    scene = CanvasScene()
    ProjectManager().load(scene, path, as_template=True)
    assert scene.surroundings == Surroundings("paved", height)


@pytest.mark.parametrize("kind", ["meadow", "paved", "gravel"])
def test_save_recovery_and_old_document_reset(qtbot: Any, tmp_path: Path, kind: str) -> None:
    scene, pm = CanvasScene(), ProjectManager()
    old, new = tmp_path / "old.ogp", tmp_path / "new.ogp"
    pm.save(scene, old)
    value = Surroundings(kind, 432.125)
    scene.set_surroundings(value)
    assert pm.recovery_dict(scene)["surroundings"] == value.to_dict()
    pm.save(scene, new)
    assert json.loads(new.read_bytes())["version"] == FILE_VERSION
    scene.clear()
    assert scene.surroundings == Surroundings()
    pm.load(scene, new)
    assert scene.surroundings == value
    pm.load(scene, old)
    assert scene.surroundings == Surroundings()


@pytest.mark.parametrize("raw", [None, [], {"kind": []}, {"elevation_cm": 10**400},
                                 {"elevation_cm": -1}, {"elevation_cm": True}])
def test_malformed_optional_setting_degrades_as_a_pair(raw: object) -> None:
    assert ProjectData.from_dict({"surroundings": raw}).surroundings == Surroundings()


@pytest.mark.parametrize("value", [Surroundings(), Surroundings("paved", 900), Surroundings("gravel")])
def test_clear_announces_only_a_completed_empty_document(qtbot: Any, value: Surroundings) -> None:
    scene = CanvasScene()
    scene.addRect(1, 2, 3, 4)
    scene.set_surroundings(value)
    events = []
    scene.plan_changed.connect(lambda _: events.append(("plan", len(scene.items()), scene.surroundings)))
    scene.surroundings_changed.connect(
        lambda: events.append(("outside", len(scene.items()), scene.surroundings))
    )
    scene.clear()
    assert events.count(("plan", 0, Surroundings())) == 1
    assert events.count(("outside", 0, Surroundings())) == int(value != Surroundings())
    assert len(events) == 1 + int(value != Surroundings())


@pytest.mark.parametrize(("cm", "encoded"), [(0, "0.0"), (-0.0, "0.0"), (900, "900.0"), (2.5, "2.5")])
def test_canonical_elevation(cm: float, encoded: str) -> None:
    assert json.dumps(Surroundings("paved", cm).to_dict()["elevation_cm"]) == encoded


def test_only_the_exterior_changes_colour(qtbot: Any) -> None:
    scene = CanvasScene(500, 300)
    outside = set()
    for kind in ("meadow", "paved", "gravel"):
        scene.set_surroundings(Surroundings(kind))
        picture = _render(scene, QRectF(-50, 0, 100, 100), 1)
        outside.add(picture.pixel(20, 50))
        assert picture.pixelColor(70, 50) == scene.CANVAS_COLOR
    assert len(outside) == 3


@pytest.mark.parametrize(("drop", "sun"), [(50, 45), (100, 45), (100, 30)])
def test_plinth_and_caster_reach_lower_receiver_only(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, drop: float, sun: float,
) -> None:
    import math

    # Sun due west. The caster spans x=100..140 and is 100 cm tall.
    monkeypatch.setattr(sun_shadow_controller, "solar_position",
                        lambda *_: SolarPosition(sun, sun, 270, 0, 0, 0))
    scene = CanvasScene(180, 200)
    _make_caster(scene)
    controller = SunShadowController(scene, lambda: BERLIN)
    controller.set_enabled(True)
    before = controller.drape_polygons()
    assert before
    scene.set_surroundings(Surroundings("gravel", drop))
    controller.recompute_now()
    assert controller.drape_polygons() == before
    region = QRectF(0, 0, 600, 200)
    picture = _render(scene, region, 1)
    scale = 1 / math.tan(math.radians(sun))
    edge = round(180 + drop * scale)
    tip = round(140 + (100 + drop) * scale)
    lit = picture.pixelColor(550, 80).lightness()
    assert picture.pixelColor(edge - 5, 40).lightness() < lit
    assert picture.pixelColor(edge + 5, 40).lightness() == lit
    assert picture.pixelColor(tip - 5, 80).lightness() < lit
    assert picture.pixelColor(tip + 5, 80).lightness() == lit
    controller.set_map_shown(True)
    assert _render(scene, region, 1).pixelColor(edge - 5, 40).lightness() == lit
