"""Generate the committed 3D benchmark / showcase plans (Phase 17, Package L0).

Two plans, both written through the real ``ProjectManager`` serializer so they
are production ``.ogp`` files, not hand-rolled JSON:

* ``bench_small.ogp`` — a 24 x 16 m family garden (99 items, 61 plants) with every object
  class the 3D pipeline must render: a HOUSE with its auto-created roof ridge,
  shed, greenhouse, pergola, trellis, raised beds and containers with planted
  children (``parent_bed_id``), an in-ground bed, lawn, gravel and
  stepping-stone paths, terrace, pond, trees, shrubs, perennials, vegetables,
  fence, hedge, wall and furniture. It is the beauty-board scene.
* ``bench_large.ogp`` — a 50 x 30 m allotment-style plan with 425 items
  (320 plants) for the performance budgets.
* ``bench_built.ogp`` — a 26 x 18 m plan of the BUILT world (Phase 17 L4, #388):
  every furniture and infrastructure object (and since L5.4 the garden lights), a house in each roof style, every
  path style at a real width, a deck, a stone terrace, a driveway, a pond and a
  lawn the paths cut. The L4 Beauty Board's scene.

The first two keep the path widths they were made with (6-10 cm, before L4 gave
paths real widths): ``PlanBuilder(legacy_path_widths=True)``, so the committed
files stay byte for byte what every pinned number of the L1-L3 stories measured.

Both sit in Berlin, with its frost dates (``BERLIN``). Both are deterministic:
positions come from a seeded ``random.Random`` and item ids are drawn from the
same RNG (assigned exactly like ``core/project.py``'s loader does), so
per-plant seeds — and therefore procedural plant shapes — stay stable across
regenerations.

Usage::

    venv/bin/python scripts/make_bench_plans.py           # (re)write fixtures
    venv/bin/python scripts/make_bench_plans.py --check   # verify fixtures are current

The fixtures pin the serializer AND the bundled species data byte for byte
(``tests/integration/test_bench_plans.py``): a change to either — e.g. new
species fields — is regenerated with the first command, never hand-edited.

Saving and loading through ``ProjectManager`` records Recent Files, so this
script isolates itself before it builds anything (``scripts/script_isolation.py``,
the same redirection ``tests/conftest.py`` performs): the profile before the app
is imported, the settings names — a key of this process, cleared at exit — and
Qt's locations first thing in ``main()``. It must never touch the user's own
settings or app data. Not at import time: ``tests/integration/test_bench_plans.py``
imports this module into the pytest process, and a module-scope rebinding took
over that process's per-run test key for the rest of the session.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import script_isolation

if __name__ == "__main__":  # run as a script: nothing from here on may reach the user's own stores
    script_isolation.isolate_profile()

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from PyQt6.QtCore import QPointF  # noqa: E402
from PyQt6.QtGui import QColor, QPolygonF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from open_garden_planner.core import ProjectManager  # noqa: E402
from open_garden_planner.core.fill_patterns import FillPattern, create_pattern_brush  # noqa: E402
from open_garden_planner.core.item_look import adopt_pen  # noqa: E402
from open_garden_planner.core.object_height import METADATA_KEY  # noqa: E402
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle  # noqa: E402
from open_garden_planner.core.roof_ridge import compute_roof_ridge_endpoints  # noqa: E402
from open_garden_planner.services.bundled_species_db import (  # noqa: E402
    populate_item_species_metadata,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene  # noqa: E402
from open_garden_planner.ui.canvas.items import (  # noqa: E402
    CircleItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)

OUT_DIR = REPO / "tests" / "fixtures" / "plans"
# Frost dates in the format the Location dialog writes and the task generator reads
# ("MM-DD" under location["frost_dates"]). Source: WeatherSpark's typical growing
# season for Berlin, "from around April 9 to around October 31" — the median start and
# end of the longest non-freezing run per year (MERRA-2 reanalysis), the closest
# published analogue of what services/climate_service.py derives from ERA5 (the median
# last / first <= 0 °C day). The app's own lookup could not be run when this was set:
# the archive host was blocked by the environment's egress policy. The L0 spike's 3D
# view read them to decide whether fruit and flowers are in season (the spike was
# deleted in Phase 17 L1.10; production plants v0 show neither, FR-3D-PLANT-04).
# Off by one day at each end, knowingly: WeatherSpark's bounds are the first and last
# NON-freezing days, while these keys name the last and first FROST day, so a strict
# transcription would be 04-08 and 11-01. That is inside WeatherSpark's own "around";
# it was left as published rather than adjusted on an inference.
BERLIN = {"latitude": 52.52, "longitude": 13.405,
          "frost_dates": {"last_spring_frost": "04-09", "first_fall_frost": "10-31"}}
# A fixed planting date keeps the growth model deterministic for any sim date.
PLANTED = date(2026, 4, 15).isoformat()


#: The path widths the presets drew before L4 (#388) gave paths real ones — what
#: bench_small and bench_large were made with, and keep (module docstring).
LEGACY_PATH_WIDTH_CM: dict[PathFenceStyle, float] = {
    PathFenceStyle.NONE: 5.0, PathFenceStyle.GRAVEL_PATH: 8.0,
    PathFenceStyle.STEPPING_STONES: 6.0, PathFenceStyle.PAVED_PATH: 10.0,
    PathFenceStyle.WOODEN_BOARDWALK: 10.0, PathFenceStyle.DIRT_PATH: 6.0,
}


class PlanBuilder:
    """Adds items to a CanvasScene with deterministic ids and positions."""

    def __init__(self, width_cm: float, height_cm: float, seed: str, *,
                 legacy_path_widths: bool = False) -> None:
        self.scene = CanvasScene(width_cm, height_cm)
        self.rng = random.Random(seed)
        self.count = 0
        self.legacy_path_widths = legacy_path_widths
        # Default layers get uuid4 ids at construction; pin them so the file is
        # byte-stable across regenerations (items reference layers by id).
        for layer in self.scene.layers:
            layer.id = uuid.UUID(int=self.rng.getrandbits(128), version=4)

    # -- plumbing ---------------------------------------------------------
    def _add(self, item: Any) -> Any:
        # Same assignment core/project.py's loader performs for saved ids.
        item._item_id = uuid.UUID(int=self.rng.getrandbits(128), version=4)
        self.scene.addItem(item)
        self.count += 1
        return item

    @staticmethod
    def _pts(points: list[tuple[float, float]]) -> list[QPointF]:
        return [QPointF(x, y) for x, y in points]

    # -- primitives -------------------------------------------------------
    def rect(self, x: float, y: float, w: float, h: float, ot: ObjectType,
             name: str = "", height_cm: float | None = None) -> RectangleItem:
        item = RectangleItem(x, y, w, h, object_type=ot, name=name)
        if height_cm is not None:
            item.metadata[METADATA_KEY] = float(height_cm)
        return self._add(item)

    def polygon(self, points: list[tuple[float, float]], ot: ObjectType,
                name: str = "") -> PolygonItem:
        return self._add(PolygonItem(self._pts(points), object_type=ot, name=name))

    def circle(self, cx: float, cy: float, r: float, ot: ObjectType,
               name: str = "") -> CircleItem:
        return self._add(CircleItem(cx, cy, r, object_type=ot, name=name))

    def polyline(self, points: list[tuple[float, float]], ot: ObjectType,
                 style: PathFenceStyle = PathFenceStyle.NONE, name: str = "") -> PolylineItem:
        item = PolylineItem(self._pts(points), object_type=ot, name=name, path_fence_style=style)
        if self.legacy_path_widths and ot is ObjectType.PATH:
            pen = item.pen()
            pen.setWidthF(LEGACY_PATH_WIDTH_CM[style])
            adopt_pen(item, pen)
        return self._add(item)

    def filled(self, item: Any, pattern: FillPattern) -> Any:
        """Give an item a fill pattern the way the properties panel does."""
        item.fill_pattern = pattern
        item.setBrush(create_pattern_brush(pattern, item.fill_color))
        return item

    # -- composites -------------------------------------------------------
    def house(self, points: list[tuple[float, float]], name: str = "House") -> PolygonItem:
        """HOUSE polygon plus its auto ridge — mirrors PolygonTool._create_roof_ridge."""
        house = self.polygon(points, ObjectType.HOUSE, name)
        p1, p2 = compute_roof_ridge_endpoints(house.polygon(), house.pos())
        ridge = self._add(PolylineItem([p1, p2], object_type=ObjectType.ROOF_RIDGE))
        ridge.set_metadata("owner_polygon_id", str(house.item_id))
        house.set_metadata("ridge_item_id", str(ridge.item_id))
        return house

    def greenhouse(self, x: float, y: float, w: float, h: float,
                   name: str = "Greenhouse") -> RectangleItem:
        """GREENHOUSE rectangle plus its linked aluminium ridge (#768).

        Mirrors ``ChangeObjectTypeCommand``: the ridge is the canonical long-axis
        line in the item's local frame, mapped to the scene, and the two items
        name each other. The finish is the anodised aluminium of #768.
        """
        item = self.rect(x, y, w, h, ObjectType.GREENHOUSE, name)
        rect = item.rect()
        polygon = QPolygonF([rect.topLeft(), rect.topRight(),
                             rect.bottomRight(), rect.bottomLeft()])
        p1, p2 = compute_roof_ridge_endpoints(polygon, item.pos())
        ridge = PolylineItem([p1, p2], object_type=ObjectType.ROOF_RIDGE)
        # A deterministic id that does NOT consume the seeded sequence: adding the
        # ridge must not shift every later item's id (the plan's plant shapes and
        # the 3D/shadow goldens are seeded from those ids).
        ridge._item_id = uuid.uuid5(item.item_id, "greenhouse-ridge")
        self.scene.addItem(ridge)
        self.count += 1
        ridge.set_metadata("owner_polygon_id", str(item.item_id))
        ridge.set_metadata("ridge_finish", "aluminium")
        ridge.stroke_color = QColor(176, 181, 185)
        ridge._setup_styling()
        item.set_metadata("ridge_item_id", str(ridge.item_id))
        return item

    def plant(self, cx: float, cy: float, common_name: str, ot: ObjectType,
              spread_cm: float | None = None, height_cm: float | None = None,
              parent: Any = None) -> CircleItem:
        """A plant like a gallery drop + species assignment.

        ``spread_cm``/``height_cm`` are the plant's *measured current* size
        (``plant_instance``); trees use them so a 35 m walnut does not swallow
        a 20 m garden. Without them the drawn circle is the species' mature
        spread, exactly what ``apply_species_to_item`` produces.
        """
        item = CircleItem(cx, cy, 30.0, object_type=ot)
        item.plant_species = common_name.lower()
        if not populate_item_species_metadata(item, common_name):
            raise SystemExit(f"bundled species not found: {common_name!r}")
        species = item.metadata["plant_species"]
        instance: dict[str, Any] = {"planting_date": PLANTED}
        if spread_cm is not None:
            instance["current_spread_cm"] = float(spread_cm)
        if height_cm is not None:
            instance["current_height_cm"] = float(height_cm)
        item.metadata["plant_instance"] = instance
        diameter = spread_cm if spread_cm is not None else float(species["max_spread_cm"])
        item.set_radius_centered(diameter / 2.0)
        self._add(item)
        if parent is not None:
            item.parent_bed_id = parent.item_id
            parent.add_child_id(item.item_id)
        return item

    def jitter(self, value: float, amount: float) -> float:
        return value + self.rng.uniform(-amount, amount)


def build_small() -> PlanBuilder:
    """~24 x 16 m showcase garden — every object class, clear zones.

    North: house (+ridge), herb strip, magnolia, greenhouse, gravel yard with
    shed/compost/wheelbarrow behind a stone wall. Middle: terrace with pergola,
    dining set, BBQ and herb pots, fronted by a perennial border. South: lawn
    with pond, bird bath, fire pit, bench, trampoline, cherry tree, a flower
    bed, a shrub border along the west hedge and a stepping-stone path. East:
    gravel path to three raised vegetable beds, a trellis with climbers,
    berry shrubs along the fence, apple/pear/spruce/birch trees.
    """
    b = PlanBuilder(2400.0, 1600.0, seed="ogp-bench-small-v2", legacy_path_widths=True)
    T = ObjectType

    # --- ground surfaces (bottom of the stack) ---
    b.polygon([(40, 40), (1500, 40), (1500, 640), (40, 640)], T.LAWN, "Lawn")
    b.polygon([(180, 720), (1000, 720), (1000, 960), (180, 960)], T.TERRACE_PATIO, "Terrace")
    b.polygon([(1700, 1140), (2340, 1140), (2340, 1540), (1700, 1540)], T.DRIVEWAY,
              "Gravel yard")
    b.circle(380, 330, 120, T.POND_POOL, "Pond")

    # --- buildings ---
    b.house([(160, 1000), (1060, 1000), (1060, 1540), (160, 1540)])
    b.greenhouse(1340, 1180, 240, 340, "Greenhouse")
    b.filled(b.rect(1960, 1240, 300, 240, T.GARAGE_SHED, "Shed"), FillPattern.CONCRETE)
    b.rect(220, 740, 380, 210, T.PERGOLA, "Pergola", height_cm=250)

    # --- boundaries ---
    b.polyline([(10, 10), (2390, 10)], T.FENCE, PathFenceStyle.WOODEN_FENCE, "South fence")
    b.polyline([(2390, 10), (2390, 1110)], T.FENCE, PathFenceStyle.WOODEN_FENCE, "East fence")
    b.polygon([(10, 30), (70, 30), (70, 1080), (10, 1080)], T.HEDGE_POLYGON, "Beech hedge")
    b.polyline([(1680, 1120), (2380, 1120)], T.WALL, PathFenceStyle.STONE_WALL, "Yard wall")

    # --- paths ---
    b.polyline([(1000, 840), (1400, 840), (1560, 700), (1560, 120)], T.PATH,
               PathFenceStyle.GRAVEL_PATH, "Gravel path")
    b.polyline([(700, 720), (640, 600), (560, 520), (500, 420)], T.PATH,
               PathFenceStyle.STEPPING_STONES, "Stepping stones")

    # --- beds: herb strip, perennial border, flower bed ---
    herb_strip = b.polygon([(60, 1100), (120, 1100), (120, 1540), (60, 1540)], T.GARDEN_BED,
                           "Herb strip")
    for i, herb in enumerate(["Parsley", "Sage", "Oregano", "Chives", "Thyme"]):
        b.plant(90, 1150 + i * 85, herb, T.PERENNIAL, spread_cm=45, height_cm=35,
                parent=herb_strip)
    border = b.polygon([(180, 650), (1000, 650), (1000, 712), (180, 712)], T.GARDEN_BED,
                       "Perennial border")
    perennials = ["Lavender", "Peony", "Iris", "Echinacea", "Aster", "Geranium",
                  "Chrysanthemum", "Lily", "Borage", "Pansy"]
    for i, name in enumerate(perennials):
        b.plant(220 + i * 82, 681, name, T.PERENNIAL, spread_cm=55,
                height_cm=None, parent=border)
    flower_bed = b.polygon([(90, 70), (430, 60), (460, 190), (120, 210)], T.GARDEN_BED,
                           "Flower bed")
    for (fx, fy), flower in zip(
        [(150, 110), (230, 100), (310, 95), (390, 110), (200, 165), (330, 160)],
        ["Sunflower", "Dahlia", "Marigold", "Cosmos", "Zinnia", "Tulip"],
        strict=True,
    ):
        b.plant(fx, fy, flower, T.PERENNIAL, parent=flower_bed)

    # --- raised beds with vegetables (children) ---
    rows = [
        ["Tomato", "Tomato", "Basil", "Sweet Pepper", "Tomato", "Basil"],
        ["Lettuce", "Cabbage", "Kale", "Lettuce", "Carrot", "Onion", "Beet"],
        ["Zucchini", "Bean (Bush)", "Bean (Bush)", "Leek", "Spinach", "Chives"],
    ]
    for r, crops in enumerate(rows):
        x, y = 1700.0, 160.0 + r * 220.0
        bed = b.rect(x, y, 520, 120, T.RAISED_BED, f"Raised bed {r + 1}")
        step = 520.0 / len(crops)
        for i, crop in enumerate(crops):
            b.plant(x + step * (i + 0.5), y + 60, crop, T.PERENNIAL, parent=bed)

    # --- containers on the terrace ---
    for i, herb in enumerate(["Rosemary", "Lavender", "Thyme"]):
        pot = b.circle(680 + i * 90, 790, 30, T.CONTAINER_ROUND, f"Pot {i + 1}")
        b.plant(680 + i * 90, 790, herb, T.PERENNIAL, spread_cm=45, height_cm=50, parent=pot)

    # --- trellis with climbers ---
    trellis = b.rect(1600, 60, 30, 340, T.TRELLIS, "Trellis")
    b.plant(1660, 140, "Runner Bean", T.PERENNIAL, parent=trellis)
    b.plant(1660, 300, "Cucumber", T.PERENNIAL, spread_cm=90, parent=trellis)

    # --- shrubs: west border along the hedge, berries along the east fence ---
    for i, name in enumerate(["Hydrangea", "Rose", "Lilac", "Boxwood", "Forsythia",
                              "Rhododendron"]):
        b.plant(b.jitter(150, 8), 270 + i * 70, name, T.SHRUB,
                spread_cm=b.rng.uniform(90, 120), height_cm=b.rng.uniform(100, 170))
    for i, name in enumerate(["Blueberry", "Raspberry", "Currant", "Gooseberry"]):
        b.plant(2310, 200 + i * 200, name, T.SHRUB, spread_cm=110,
                height_cm=b.rng.uniform(110, 160))

    # --- trees (measured current size, metres not mature giants) ---
    for tx, ty, name, spread, height in [
        (720, 210, "Cherry Tree", 360, 480),
        (1420, 560, "Birch", 280, 900),
        (1960, 900, "Apple Tree", 340, 420),
        (1580, 1000, "Pear Tree", 280, 450),
        (2270, 980, "Spruce", 240, 800),
        (1180, 1080, "Magnolia", 220, 300),
    ]:
        b.plant(tx, ty, name, T.TREE, spread_cm=spread, height_cm=height)

    # --- furniture ---
    b.rect(330, 790, 160, 90, T.TABLE_RECTANGULAR, "Table")
    for cx, cy in [(350, 760), (470, 760), (350, 910), (470, 910)]:
        b.rect(cx - 22, cy - 22, 45, 45, T.CHAIR, "Chair")
    b.circle(940, 900, 30, T.BBQ_GRILL, "BBQ")
    b.circle(760, 560, 55, T.FIRE_PIT, "Fire pit")
    b.rect(1080, 570, 150, 50, T.BENCH, "Bench")
    b.circle(560, 470, 25, T.BIRD_BATH, "Bird bath")
    b.circle(1150, 280, 140, T.TRAMPOLINE, "Trampoline")
    b.rect(1740, 1180, 90, 90, T.COMPOST_BIN, "Compost")
    b.rect(1760, 1300, 140, 70, T.WHEELBARROW, "Wheelbarrow")
    b.circle(1650, 1185, 30, T.RAIN_BARREL, "Rain barrel")
    return b


def build_large() -> PlanBuilder:
    """50 x 30 m allotment-style plan — 425 items, 320 plants (performance)."""
    b = PlanBuilder(5000.0, 3000.0, seed="ogp-bench-large-v1", legacy_path_widths=True)
    T = ObjectType
    b.polygon([(30, 30), (4970, 30), (4970, 2970), (30, 2970)], T.LAWN, "Lawn")
    b.house([(200, 2200), (1300, 2200), (1300, 2900), (200, 2900)])
    b.filled(b.rect(1500, 2500, 400, 350, T.GARAGE_SHED, "Shed"), FillPattern.CONCRETE)
    b.greenhouse(2100, 2450, 500, 420, "Greenhouse")
    b.polyline([(10, 10), (4990, 10), (4990, 2990)], T.FENCE, PathFenceStyle.WOODEN_FENCE,
               "Fence")
    b.polygon([(10, 30), (80, 30), (80, 2990), (10, 2990)], T.HEDGE_POLYGON, "Hedge")
    veg = ["Tomato", "Lettuce", "Cabbage", "Carrot", "Onion", "Bean (Bush)", "Kale",
           "Leek", "Beet", "Spinach", "Zucchini", "Basil", "Sweet Pepper", "Potato",
           "Garlic", "Celery", "Broccoli", "Endive"]
    # 24 raised beds x 10 plants = 240 vegetables
    for row in range(4):
        for col in range(6):
            x, y = 400 + col * 700, 300 + row * 450
            bed = b.rect(x, y, 560, 140, T.RAISED_BED, f"Bed {row}-{col}")
            for i in range(10):
                crop = veg[(row * 6 + col + i) % len(veg)]
                b.plant(x + 28 + i * 56, y + 70, crop, T.PERENNIAL, parent=bed)
            b.polyline([(x - 40, y - 60), (x + 600, y - 60)], T.PATH,
                       PathFenceStyle.GRAVEL_PATH)
    # 40 trees along the edges
    tree_names = ["Apple Tree", "Pear Tree", "Plum Tree", "Cherry Tree", "Birch", "Maple",
                  "Spruce", "Pine", "Walnut Tree", "Magnolia"]
    for i in range(40):
        side = i % 2
        x = 300 + (i // 2) * 230
        y = 2050 if side else 120
        b.plant(b.jitter(x, 30), b.jitter(y, 30), tree_names[i % len(tree_names)], T.TREE,
                spread_cm=b.rng.uniform(250, 500), height_cm=b.rng.uniform(300, 900))
    # 40 shrubs
    shrubs = ["Hydrangea", "Rose", "Lilac", "Boxwood", "Forsythia", "Blueberry",
              "Raspberry", "Currant"]
    for i in range(40):
        b.plant(b.jitter(4700, 60), b.jitter(200 + i * 65, 10), shrubs[i % len(shrubs)],
                T.SHRUB, spread_cm=b.rng.uniform(80, 150), height_cm=b.rng.uniform(80, 180))
    # furniture + misc for draw-call pressure
    for _ in range(30):
        b.rect(b.jitter(3600, 300), b.jitter(2500, 250), 45, 45, T.CHAIR, "Chair")
    for _ in range(20):
        b.circle(b.jitter(3000, 900), b.jitter(2100, 60), 30, T.RAIN_BARREL, "Barrel")
    return b


def build_built() -> PlanBuilder:
    """26 x 18 m — the built world of Phase 17 L4 (#388), every object of the 2D roster.

    North-west: a gabled house on its ridge with a deck before it (table, chairs,
    parasol, loungers, grill). North-east: a hip-roofed studio and a flat-roofed
    garage at the end of a gravel driveway. Middle: a lawn crossed by stepping
    stones, a paved path and a boardwalk to a stone terrace (round table, picnic
    table, hot tub) under a pergola's corner; the pond with a bird bath and a stone
    rock (#955); a play corner (sandbox, trampoline, swing, hammock). South: the kitchen garden — a
    greenhouse, a raised bed with a trellis, a cold frame, a compost bin, a rain
    barrel, a water tap, a wheelbarrow, a tool shed with a mono-pitch roof, a dirt
    path and a gravel path; a fire pit and a bench with planter pots by the hedge.
    """
    b = PlanBuilder(2600.0, 1800.0, seed="ogp-bench-built-v1")
    T = ObjectType
    S = PathFenceStyle

    # --- ground surfaces ---
    b.polygon([(40, 40), (2560, 40), (2560, 1240), (40, 1240)], T.LAWN, "Lawn")
    # deep enough for the table's chairs and the loungers (3D review of #388: they hung off it)
    b.polygon([(120, 1260), (1100, 1260), (1100, 1455), (120, 1455)], T.TERRACE_PATIO, "Deck")
    b.filled(b.polygon([(1180, 700), (1700, 700), (1700, 1040), (1180, 1040)],
                       T.TERRACE_PATIO, "Stone terrace"), FillPattern.FLAGSTONE)
    b.polygon([(2150, 1240), (2420, 1240), (2420, 1290), (2450, 1290), (2450, 40), (2150, 40)],
              T.DRIVEWAY, "Driveway")
    b.circle(520, 900, 150, T.POND_POOL, "Pond")
    # #955: a stone-filled generic polygon is the rock builder's own kind; the L4 board
    # carries one so every surface kind it can draw is built here.
    rock = b.filled(b.polygon([(820, 520), (910, 510), (950, 560), (920, 610), (835, 600)],
                              T.GENERIC_POLYGON, "Rock"), FillPattern.STONE)
    rock.metadata[METADATA_KEY] = 55.0

    # --- buildings: a house in each roof style ---
    b.house([(120, 1460), (1100, 1460), (1100, 1760), (120, 1760)], "House")
    studio = b.rect(1260, 1360, 520, 380, T.HOUSE, "Studio", height_cm=520)
    studio.metadata["roof_style"] = "hip"
    garage = b.rect(1900, 1300, 520, 420, T.GARAGE_SHED, "Garage")
    b.filled(garage, FillPattern.CONCRETE)
    garage.metadata["roof_style"] = "flat"
    shed = b.rect(80, 80, 240, 180, T.TOOL_SHED, "Tool shed")
    shed.metadata["roof_style"] = "shed"
    b.greenhouse(380, 80, 300, 220, "Greenhouse")
    b.rect(1180, 700, 300, 260, T.PERGOLA, "Pergola")

    # --- boundaries ---
    b.polyline([(10, 10), (2590, 10)], T.FENCE, S.WOODEN_FENCE, "South fence")
    b.polyline([(2590, 10), (2590, 1790)], T.FENCE, S.METAL_FENCE, "East fence")
    b.polygon([(10, 30), (60, 30), (60, 1250), (10, 1250)], T.HEDGE_POLYGON, "Hedge")

    # --- paths, every style at its own width ---
    b.polyline([(600, 1250), (600, 1100), (760, 980), (1180, 900)], T.PATH, S.STEPPING_STONES,
               "Stepping stones")
    b.polyline([(1100, 1370), (1250, 1300), (1300, 1040)], T.PATH, S.PAVED_PATH, "Paved path")
    b.polyline([(1700, 860), (2150, 860)], T.PATH, S.WOODEN_BOARDWALK, "Boardwalk")
    b.polyline([(200, 300), (200, 560), (700, 560), (700, 340)], T.PATH, S.GRAVEL_PATH,
               "Gravel path")
    b.polyline([(760, 330), (1000, 420), (1400, 420)], T.PATH, S.DIRT_PATH, "Dirt path")

    # --- the deck: dining and lounging ---
    b.rect(260, 1320, 160, 90, T.TABLE_RECTANGULAR, "Table")
    for cx, cy in [(290, 1300), (390, 1300), (290, 1430), (390, 1430)]:
        chair = b.rect(cx - 22, cy - 22, 45, 45, T.CHAIR, "Chair")
        if cy < 1320:  # south of the table: turned round, its back away from it (a
            chair._apply_rotation(180.0)  # chair's back is its sprite's top, local +y)
    b.circle(560, 1370, 110, T.PARASOL, "Parasol")
    b.rect(720, 1262, 70, 190, T.LOUNGER, "Lounger")
    b.rect(820, 1262, 70, 190, T.LOUNGER, "Lounger")
    b.circle(1000, 1380, 40, T.BBQ_GRILL, "Grill")

    # --- the stone terrace ---
    b.circle(1560, 760, 55, T.TABLE_ROUND, "Round table")
    b.rect(1500, 860, 180, 150, T.PICNIC_TABLE, "Picnic table")
    b.rect(1210, 730, 220, 220, T.HOT_TUB, "Hot tub")

    # --- pond and birds ---
    b.circle(760, 820, 25, T.BIRD_BATH, "Bird bath")

    # --- play corner ---
    b.rect(1800, 120, 150, 150, T.SANDBOX, "Sandbox")
    b.circle(1850, 520, 150, T.TRAMPOLINE, "Trampoline")
    b.rect(1500, 100, 220, 160, T.SWING, "Swing")
    b.rect(1380, 480, 300, 120, T.HAMMOCK, "Hammock")  # clear of the trampoline (3D review of #388)

    # --- kitchen garden ---
    bed = b.rect(780, 90, 360, 120, T.RAISED_BED, "Raised bed")
    for i, crop in enumerate(["Tomato", "Basil", "Lettuce", "Kale", "Carrot", "Onion"]):
        b.plant(810 + i * 60, 150, crop, T.PERENNIAL, parent=bed)
    trellis = b.rect(1180, 80, 200, 20, T.TRELLIS, "Trellis")
    b.plant(1280, 130, "Runner Bean", T.PERENNIAL, parent=trellis)
    b.rect(380, 330, 120, 60, T.COLD_FRAME, "Cold frame")
    b.rect(80, 330, 100, 100, T.COMPOST_BIN, "Compost bin")
    b.circle(350, 105, 28, T.RAIN_BARREL, "Rain barrel")  # between the shed and the greenhouse
    b.circle(730, 110, 10, T.WATER_TAP, "Water tap")
    b.rect(1000, 260, 60, 140, T.WHEELBARROW, "Wheelbarrow")

    # --- by the hedge: fire pit, bench, pots ---
    b.circle(260, 760, 50, T.FIRE_PIT, "Fire pit")
    b.rect(90, 640, 180, 60, T.BENCH, "Bench")
    for i in range(2):
        b.circle(120, 900 + i * 70, 25, T.PLANTER_POT, f"Planter {i + 1}")

    # --- a few trees and shrubs for scale ---
    for tx, ty, name, spread, height in [
        (2300, 700, "Apple Tree", 340, 420),
        (980, 1180, "Cherry Tree", 300, 450),
    ]:
        b.plant(tx, ty, name, T.TREE, spread_cm=spread, height_cm=height)
    for i, name in enumerate(["Hydrangea", "Rose", "Lilac"]):
        b.plant(2520, 300 + i * 220, name, T.SHRUB, spread_cm=110, height_cm=140)
    # --- the garden lights (Phase 17 L5.4, #389): a lantern by the deck, a string on
    # the lawn just north of it (its middle post at y 1210, clear of the deck at y 1260).
    # LAST, so every earlier item keeps its id and seed (ids come from the RNG) ---
    b.circle(1080, 1240, 20, T.GARDEN_LIGHT, "Garden light")
    b.polyline([(240, 1250), (450, 1210), (660, 1250)], T.STRING_LIGHTS,
               name="String lights")   # a line: a post at each point (owner's manual test)
    # --- a mulch bed round the cherry tree (#mulch-surface): on the lawn, so its blades are
    # cut out under it. LAST, like the lights: every earlier item keeps its id and seed ---
    b.polygon([(870, 1080), (1040, 1060), (1095, 1150), (1050, 1225), (930, 1240), (860, 1160)],
              T.MULCH, "Mulch bed")
    return b


def _save(builder: PlanBuilder, path: Path) -> None:
    pm = ProjectManager()
    pm.set_location(copy.deepcopy(BERLIN))
    path.parent.mkdir(parents=True, exist_ok=True)
    pm.save(builder.scene, path)
    # A fixture's bytes must not carry the wall clock: the suite regenerates these
    # plans, and `modified` differed on every run (#980 review). Only the value is
    # rewritten, so the file keeps the serializer's own formatting byte for byte.
    text = path.read_text(encoding="utf-8")
    pinned = re.sub(
        r'("modified":\s*")[^"]+(")',
        r"\g<1>2026-10-26T00:00:00+00:00\g<2>",
        text,
        count=1,
    )
    if pinned != text:
        path.write_text(pinned, encoding="utf-8")


def _normalised(path: Path) -> Any:
    """Plan content minus fields that legitimately change between runs."""
    data = json.loads(path.read_text(encoding="utf-8"))
    data.get("metadata", {}).pop("modified", None)
    return data


def _isolate_settings() -> None:
    """Point every store away from the user's own (see the module docstring) —
    kept under its old name for the scripts that reuse this one's plumbing.

    Early enough: stores are built lazily, never at import time
    (``tests/unit/test_settings_chokepoint.py``), and a QSettings binds its
    organization/application at construction — so this runs before ``main()``
    creates the application or any ``ProjectManager``. (Until Phase 17 L1.1 it
    rebound the names to a STANDING key, ``cofade-ogp-tooling``, which nothing
    ever cleared, and left the profile alone.)
    """
    script_isolation.isolate()


def main(argv: list[str] | None = None) -> int:
    script_isolation.isolate()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true",
                        help="regenerate to a temp dir and compare with the committed fixtures")
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])  # noqa: F841

    plans = {"bench_small.ogp": build_small, "bench_large.ogp": build_large,
             "bench_built.ogp": build_built}
    if args.check:
        failed = False
        with tempfile.TemporaryDirectory() as tmp:
            for name, build in plans.items():
                fresh = Path(tmp) / name
                _save(build(), fresh)
                committed = OUT_DIR / name
                if not committed.is_file() or _normalised(fresh) != _normalised(committed):
                    print(f"STALE: {committed.relative_to(REPO)} — rerun scripts/make_bench_plans.py")
                    failed = True
        print("bench plans: " + ("FAIL" if failed else "OK"))
        return 1 if failed else 0

    for name, build in plans.items():
        builder = build()
        _save(builder, OUT_DIR / name)
        print(f"wrote {OUT_DIR.relative_to(REPO) / name}: {builder.count} items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
