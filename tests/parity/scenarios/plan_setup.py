"""Parity scenarios: the plan's own settings (``agent_api/tools/plan_setup.py``, #833).

The location, the canvas size, the ruler guides, the background images, the seasons and
the two permaculture switches. Every write but ``create_season`` is one undo step, which
the harness proves (one push, the plan back after one undo, again after one redo);
``create_season`` writes a file and is declared not undoable, so the checks prove the file.
Every path is inside the test's own ``tmp_path`` (``bag["files"]``).
"""

from __future__ import annotations

import json
from pathlib import Path

from PyQt6.QtGui import QColor, QImage

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant

UNKNOWN = "00000000-0000-0000-0000-000000000000"
BERLIN = {
    "latitude": 52.52,
    "longitude": 13.405,
    "elevation_m": 34.0,
    "last_spring_frost": "05-10",
    "first_fall_frost": "10-15",
    "hardiness_zone": "7b",
    "timezone": "Europe/Berlin",
}
#: The flat get_garden_location view of BERLIN: the additive region keys read unset.
BERLIN_VIEW = {**BERLIN, "region": None, "region_source": "unset"}
PHOENIX_USER = {
    **BERLIN,
    "latitude": 33.4484,
    "longitude": -112.074,
    "region": ARIZONA_LOWER_DESERT,
    "region_source": "user",
}
VERTICAL = {"orientation": "vertical", "position_cm": 200.0}
HORIZONTAL = {"orientation": "horizontal", "position_cm": 100.0}


# --------------------------------------------------------------------------- set-ups


def _nothing(h: Harness, bag: Bag) -> None:
    """A refusal's own set-up that sets nothing up (a refusal's ``setup=None`` means the
    scenario's)."""


def _text_file(h: Harness, bag: Bag) -> None:
    (Path(bag["files"]) / "notes.txt").write_text("x", encoding="utf-8")


def _berlin(h: Harness, bag: Bag) -> None:
    h.setup("set_garden_location", BERLIN)


def _canvas(h: Harness, bag: Bag) -> None:
    bag["width"], bag["height"] = h.scene.width_cm, h.scene.height_cm


def _guides(h: Harness, bag: Bag) -> None:
    h.setup("set_guides", {"guides": [VERTICAL, HORIZONTAL]})


def _png(h: Harness, bag: Bag, name: str = "site.png") -> Path:
    path = Path(bag["files"]) / name
    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(path))
    bag["png"] = str(path)
    return path


def _image(h: Harness, bag: Bag) -> None:
    _png(h, bag)
    bag["image"] = h.setup("import_background_image", {"file_path": bag["png"]})["details"][
        "image"
    ]["image_id"]
    bag["image_view"] = h.setup("list_background_images")["images"][0]


def _calibrated_image(h: Harness, bag: Bag) -> None:
    _image(h, bag)
    h.setup("set_background_image", {"image_id": bag["image"], "opacity": 0.4, "locked": True})
    h.setup("calibrate_background_image", {
        "image_id": bag["image"], "x1": 0, "y1": 0, "x2": 100, "y2": 0, "real_distance_cm": 400,
    })


def _saved(h: Harness, bag: Bag) -> None:
    bag["plan"] = str(Path(bag["files"]) / "Garden_2025.ogp")
    h.setup("save_plan", {"file_path": bag["plan"]})


def _all_layers(h: Harness, bag: Bag) -> None:
    h.setup("create_food_forest_layers")


# --------------------------------------------------------------------------- checks


def _check_surroundings(h: Harness, bag: Bag, result: Result) -> None:
    pair = h.scene.surroundings.to_dict()
    assert result.value().get("details", result.value()) == pair == {
        "kind": "paved", "elevation_cm": 900,
    }


def _check_no_location(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["location"] is None


def _check_berlin(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["location"] == BERLIN_VIEW


def _check_stored(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.location["latitude"] == 52.52
    assert h.project.location["frost_dates"]["last_spring_frost"] == "05-10"


def _check_phoenix_user_region(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.location["region"] == ARIZONA_LOWER_DESERT
    assert h.project.location["region_source"] == "user"


def _check_cleared(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.location is None


def _north_45(h: Harness, bag: Bag) -> None:
    h.setup("set_north_orientation", {"angle_deg": 45.0})


def _check_north_up(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() == {"north_angle_deg": 0.0}


def _check_north_read(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() == {"north_angle_deg": 45.0}


def _check_north_set(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.north_angle_deg == 300.0
    assert result.value()["previous_north_angle_deg"] == 0.0


def _check_north_wrapped(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.north_angle_deg == 270.0
    assert result.value()["previous_north_angle_deg"] == 45.0


def _check_resized(h: Harness, bag: Bag, result: Result) -> None:
    assert (h.scene.width_cm, h.scene.height_cm) == (3000.0, 2500.0)


def _check_guides_read(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["guides"] == [VERTICAL, HORIZONTAL]


def _check_guides_set(h: Harness, bag: Bag, result: Result) -> None:
    assert [(g.is_horizontal, g.position) for g in h.scene.guide_lines] == [
        (False, 200.0), (True, 100.0),
    ]


def _check_guides_empty(h: Harness, bag: Bag, result: Result) -> None:
    assert h.scene.guide_lines == []


def _check_images_read(h: Harness, bag: Bag, result: Result) -> None:
    images = result.value()["images"]
    assert [i["image_id"] for i in images] == [bag["image"]]
    assert (images[0]["opacity"], images[0]["locked"]) == (0.4, True)
    assert images[0]["width_cm"] == 800.0, "calibrated: 100 px = 400 cm"


def _check_imported(h: Harness, bag: Bag, result: Result) -> None:
    image = result.value()["details"]["image"]
    assert (image["width_cm"], image["height_cm"]) == (200.0, 100.0)


def _check_set_image(h: Harness, bag: Bag, result: Result) -> None:
    image = result.value()["details"]["image"]
    assert (image["opacity"], image["locked"]) == (0.5, True)


def _check_calibrated(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["details"]["image"]["width_cm"] == 800.0


def _check_moved_image(h: Harness, bag: Bag, result: Result) -> None:
    image = result.value()["details"]["image"]
    assert image == h.setup("list_background_images")["images"][0]
    assert (image["x_cm"], image["y_cm"]) == (
        bag["image_view"]["x_cm"] + 50.0,
        bag["image_view"]["y_cm"] - 20.0,
    ), "the south-west corner moves with the scene dx/dy"


def _check_removed(h: Harness, bag: Bag, result: Result) -> None:
    listed = h.setup("list_background_images")
    assert listed["images"] == []


def _check_seasons_read(h: Harness, bag: Bag, result: Result) -> None:
    listed = result.value()
    assert listed["file_path"] == bag["plan"]
    assert [(s["year"], s["exists"]) for s in listed["seasons"]] == [(2026, True)]


def _check_forced_suffix(h: Harness, bag: Bag, result: Result) -> None:
    """#1175: a different suffix is replaced with .ogp, not appended."""
    written = Path(result.value()["details"]["new_file_path"])
    assert written.name == "next.ogp"
    assert written.exists()


def _check_season_written(h: Harness, bag: Bag, result: Result) -> None:
    new_file = Path(bag["files"]) / "Garden_2026.ogp"
    assert json.loads(new_file.read_text(encoding="utf-8"))["season_year"] == 2026
    linked = json.loads(Path(bag["plan"]).read_text(encoding="utf-8"))["linked_seasons"]
    assert {"year": 2026, "file": "Garden_2026.ogp"} in linked
    assert str(h.project.current_file) == bag["plan"], "nothing was opened"


def _check_food_forest(h: Harness, bag: Bag, result: Result) -> None:
    assert len(result.value()["details"]["layer_ids"]) >= 5


def _check_auto_assign(h: Harness, bag: Bag, result: Result) -> None:
    assert h.project.auto_assign_permaculture_layers is True


# --------------------------------------------------------------------------- scenarios


def _two_seasons(h: Harness, bag: Bag) -> None:
    _saved(h, bag)
    h.setup("create_season", {"year": 2026})


def _auto_assign_on(h: Harness, bag: Bag) -> None:
    h.setup("set_permaculture_auto_assign", {"enabled": True})


def _check_auto_assign_off(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() == {"enabled": False}


def _check_auto_assign_on(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() == {"enabled": True}


SCENARIOS: dict[str, Scenario] = {
    "get_garden_location": Scenario(
        call={},
        check=_check_no_location,
        variants=(Variant({}, setup=_berlin, check=_check_berlin),),
    ),
    "set_garden_location": Scenario(
        call=BERLIN,
        check=_check_stored,
        variants=(
            Variant({"latitude": -33.9, "longitude": 151.2}, setup=_berlin),
            Variant(PHOENIX_USER, check=_check_phoenix_user_region),
        ),
        refusals=(
            Refusal({**BERLIN, "latitude": 91.0}, "latitude must be between -90 and 90",
                    redo=True),
            Refusal({**BERLIN, "last_spring_frost": "02-30"}, "is not a calendar date in"),
            Refusal({**BERLIN, "timezone": "Mars/Olympus"}, "is not a known time zone"),
            Refusal({**BERLIN, "region": "moon"}, "region must be one of"),
            Refusal({**BERLIN, "region_source": "guessed"}, "region_source must be"),
            Refusal(BERLIN, "The garden location is already exactly that", setup=_berlin),
        ),
    ),
    "clear_garden_location": Scenario(
        setup=_berlin,
        call={},
        check=_check_cleared,
        refusals=(
            Refusal({}, "The plan has no garden location; nothing to clear", setup=_nothing),
        ),
    ),
    "set_canvas_size": Scenario(
        call={"width_cm": 3000.0, "height_cm": 2500.0},
        check=_check_resized,
        refusals=(
            Refusal({"width_cm": 10.0, "height_cm": 800.0}, "is outside the canvas limits"),
            Refusal(lambda bag: {"width_cm": bag["width"], "height_cm": bag["height"]},
                    "nothing to change", setup=_canvas),
        ),
    ),
    "list_guides": Scenario(setup=_guides, call={}, check=_check_guides_read),
    "set_guides": Scenario(
        call={"guides": [VERTICAL, HORIZONTAL]},
        check=_check_guides_set,
        variants=(
            Variant({"guides": []}, setup=_guides, check=_check_guides_empty),
        ),
        refusals=(
            Refusal({"guides": [{"orientation": "vertical", "position_cm": 1e9}]},
                    "is outside the canvas", redo=True),
            Refusal({"guides": [{"orientation": "diagonal", "position_cm": 1.0}]},
                    "must be 'horizontal' or 'vertical'"),
            Refusal({"guides": [VERTICAL, HORIZONTAL]}, "already exactly that list",
                    setup=_guides),
        ),
    ),
    "list_background_images": Scenario(
        setup=_calibrated_image, call={}, check=_check_images_read
    ),
    "import_background_image": Scenario(
        setup=lambda h, bag: _png(h, bag),
        call=lambda bag: {"file_path": bag["png"]},
        check=_check_imported,
        refusals=(
            Refusal(lambda bag: {"file_path": str(Path(bag["files"]) / "absent.png")},
                    "No such image file", redo=True),
            Refusal(lambda bag: {"file_path": str(Path(bag["files"]) / "notes.txt")},
                    "is not a supported image", setup=_text_file),
        ),
    ),
    "set_background_image": Scenario(
        setup=_image,
        call=lambda bag: {"image_id": bag["image"], "opacity": 0.5, "locked": True},
        check=_check_set_image,
        variants=(
            Variant(lambda bag: {"image_id": bag["image"], "locked": True}),
            Variant(lambda bag: {"image_id": bag["image"], "opacity": 0.2}),
        ),
        refusals=(
            Refusal(lambda bag: {"image_id": bag["image"]}, "Give at least one of opacity",
                    redo=True),
            Refusal(lambda bag: {"image_id": bag["image"], "opacity": 1.5},
                    "opacity must be between 0.0"),
            Refusal(lambda bag: {"image_id": bag["image"], "opacity": 1.0, "locked": False},
                    "already has that opacity and lock state"),
            Refusal({"image_id": UNKNOWN, "opacity": 0.5}, "No background image with id"),
        ),
    ),
    "calibrate_background_image": Scenario(
        setup=_image,
        call=lambda bag: {"image_id": bag["image"], "x1": 0.0, "y1": 0.0, "x2": 100.0,
                          "y2": 0.0, "real_distance_cm": 400.0},
        check=_check_calibrated,
        refusals=(
            Refusal(lambda bag: {"image_id": bag["image"], "x1": 5.0, "y1": 5.0, "x2": 5.0,
                                 "y2": 5.0, "real_distance_cm": 100.0},
                    "The two points are the same", redo=True),
            Refusal(lambda bag: {"image_id": bag["image"], "x1": 0.0, "y1": 0.0, "x2": 10.0,
                                 "y2": 0.0, "real_distance_cm": 0.0},
                    "real_distance_cm must be above 0"),
            Refusal(lambda bag: {"image_id": bag["image"], "x1": 0.0, "y1": 0.0, "x2": 10.0,
                                 "y2": 0.0, "real_distance_cm": 10.0},
                    "already has that scale"),
            Refusal({"image_id": UNKNOWN, "x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 0.0,
                     "real_distance_cm": 5.0}, "No background image with id"),
        ),
    ),
    "remove_background_image": Scenario(
        setup=_image,
        call=lambda bag: {"image_id": bag["image"]},
        check=_check_removed,
        variants=(
            Variant(lambda bag: {"image_id": bag["image"]}, setup=_calibrated_image,
                    check=_check_removed),
        ),
        refusals=(
            Refusal({"image_id": UNKNOWN}, "No background image with id", redo=True),
            Refusal({"image_id": "not-an-id"}, "Not a valid background image id"),
        ),
    ),
    "list_seasons": Scenario(setup=_two_seasons, call={}, check=_check_seasons_read),
    "create_season": Scenario(
        setup=_saved,
        call={"year": 2026},
        check=_check_season_written,
        variants=(
            Variant(lambda bag: {"year": 2027, "keep_plants": True,
                                 "file_path": str(Path(bag["files"]) / "next.txt")},
                    check=_check_forced_suffix),
        ),
        refusals=(
            Refusal({"year": 2026}, "The plan has not been saved yet", setup=_nothing, redo=True),
            Refusal({"year": 1999}, "year must be a whole number from 2000 to 2100",
                    setup=_saved),
            Refusal(lambda bag: {"year": 2026, "file_path": bag["plan"]},
                    "That is the plan's own file", setup=_saved),
        ),
    ),
    "create_food_forest_layers": Scenario(
        call={},
        check=_check_food_forest,
        refusals=(
            Refusal({}, "already has every food-forest layer", setup=_all_layers, redo=True),
        ),
    ),
    "get_permaculture_auto_assign": Scenario(
        call={},
        check=_check_auto_assign_off,
        variants=(Variant({}, setup=_auto_assign_on, check=_check_auto_assign_on),),
    ),
    "set_permaculture_auto_assign": Scenario(
        call={"enabled": True},
        check=_check_auto_assign,
        refusals=(
            Refusal({"enabled": False}, "is already off; nothing to change", redo=True),
        ),
    ),
    # #826: last, so list_seasons and create_season stay in different cases (a case shares
    # one tmp_path, and list_seasons' set-up writes the file create_season then writes)
    "get_north_orientation": Scenario(
        call={},
        check=_check_north_up,
        variants=(Variant({}, setup=_north_45, check=_check_north_read),),
    ),
    "set_north_orientation": Scenario(
        call={"angle_deg": 300.0},
        check=_check_north_set,
        variants=(Variant({"angle_deg": -90.0}, setup=_north_45, check=_check_north_wrapped),),
        refusals=(
            Refusal({"angle_deg": 405.0}, "North already lies at 45 degrees", setup=_north_45),
        ),
    ),
    # #1170: last, so its image set-up does not shift list_seasons and create_season
    # into one case (a case shares one tmp_path; see the comment above).
    "move_background_image": Scenario(
        setup=_image,
        call=lambda bag: {"image_id": bag["image"], "dx": 50.0, "dy": -20.0},
        check=_check_moved_image,
        refusals=(
            Refusal(lambda bag: {"image_id": bag["image"], "dx": 0.0, "dy": 0.0},
                    "pass a non-zero offset", redo=True),
            Refusal(lambda bag: {"image_id": bag["image"], "dx": 10.0, "dy": 0.0},
                    "is locked, so it cannot be moved", setup=_calibrated_image),
            Refusal({"image_id": UNKNOWN, "dx": 10.0, "dy": 0.0},
                    "No background image with id"),
        ),
    ),
    # Keep new scenarios after the separate season cases (#962).
    "get_surroundings": Scenario(
        setup=lambda h, _bag: h.setup("set_surroundings", {"kind": "paved", "elevation_cm": 900}),
        call={}, check=_check_surroundings,
    ),
    "set_surroundings": Scenario(
        call={"kind": "paved", "elevation_cm": 900},
        check=_check_surroundings,
        refusals=(
            Refusal({"kind": "sand", "elevation_cm": 3}, "kind must be one of", redo=True),
            Refusal({"kind": "gravel", "elevation_cm": -1}, "must be a number from"),
            Refusal({"kind": "meadow", "elevation_cm": 0}, "surroundings are already set"),
        ),
    ),
}
