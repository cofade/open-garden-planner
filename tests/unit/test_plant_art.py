"""One recipe table for 2D and 3D — ``core/plant_art`` (Phase 17 L1.7, #385).

The plant sprites' recipe tables and the species → sprite resolution moved out
of the sprite generator and the 2D renderer into a stdlib-only package, so the
3D plant builder reads the SAME recipe through the SAME function. This file
pins the move:

- the package imports nothing but the standard library (gate G8);
- the generator and the renderer hold no table of their own any more: the
  renderer holds the package's objects, the generator executes the package's
  ``recipes.py`` by file path (so that it still needs no Qt);
- ``resolve_sprite`` answers exactly what the golden holds, and the golden is
  what its generator's reference resolver answers — with every sprite file
  present and with sprite files MISSING, at the pure function and at the
  renderer;
- the dormant spike's palette copy still equals the shared table (until L1.10).

The sprites themselves are pinned by ``test_plant_sprite_conformance.py``, which
regenerates all 130 SVGs in memory and compares them with the shipped files.

**#446 changed the rule** (a plant's name is matched as a whole name, not as a
substring). The golden was regenerated from the new rule; the rule it replaced
is kept in the generator script as ``legacy_resolve``, and
``--legacy-diff`` prints what the change does to every case.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage, QPainter

from open_garden_planner.core import plant_art
from open_garden_planner.core.plant_art import recipes, resolve
from open_garden_planner.core.plant_art.resolve import (
    CATEGORY_SPRITES,
    DEFAULT_CATEGORY,
    PLANT_KINDS,
    SPECIES_SPRITES,
    SpriteRef,
    recipe_for,
    resolve_recipe,
    resolve_sprite,
)
from tests.unit.test_scene3d_contract import _imports

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "generate_plant_sprites.py"
GOLDEN_SCRIPT = REPO / "scripts" / "make_sprite_resolution_golden.py"
PLANTS = REPO / "src" / "open_garden_planner" / "resources" / "plants"
PACKAGE = Path(plant_art.__file__).parent
GOLDEN = REPO / "tests" / "fixtures" / "plant_art" / "sprite_resolution_golden.json"
BUNDLED = REPO / "src" / "open_garden_planner" / "resources" / "data" / "plant_species.json"

TABLES = ("PALETTES", "FRUITS", "FLOWERS", "SPECIES", "CATEGORIES")
ARCHETYPES = {
    "allium", "canopy", "climber", "conifer", "feathery", "flower", "grass", "ground", "head",
    "hedge", "mound", "palm", "rosette",
}


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_plant_sprites_for_plant_art", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_golden_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_sprite_resolution_golden", GOLDEN_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _MissingFiles:
    """``Path.exists`` with some sprite files taken away, for a ``with`` block; the
    renderer's memos (which path a plant resolves to, which renderers are loaded)
    are emptied on the way in and on the way out."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *sprites: str) -> None:
        self._monkeypatch = monkeypatch
        self._gone = {PLANTS / f"{sprite}.svg" for sprite in sprites}

    def __enter__(self) -> None:
        from open_garden_planner.core import plant_renderer

        assert all(path.exists() for path in self._gone)      # they ARE shipped
        real = Path.exists
        gone = self._gone
        self._monkeypatch.setattr(
            Path, "exists", lambda path, *a, **k: False if path in gone else real(path, *a, **k))
        plant_renderer._resolve_svg_path.cache_clear()
        plant_renderer.clear_plant_cache()

    def __exit__(self, *_exc: object) -> None:
        from open_garden_planner.core import plant_renderer

        self._monkeypatch.undo()
        plant_renderer._resolve_svg_path.cache_clear()
        plant_renderer.clear_plant_cache()


def _file_exists(sprite: SpriteRef) -> bool:
    """What the 2D renderer asks: is there an SVG for this sprite?"""
    return (PLANTS / sprite.group / f"{sprite.name}.svg").exists()


GOLDEN_ROWS: list[tuple[str, str, str | None, str | None]] = [
    (row[0], row[1], row[2], row[3]) for row in json.loads(GOLDEN.read_text(encoding="utf-8"))
]


# ── gate G8: stdlib only ──────────────────────────────────────────────────────


MODULES = sorted(PACKAGE.rglob("*.py"))


@pytest.mark.guard
def test_the_scan_covers_the_package() -> None:
    assert {p.name for p in MODULES} >= {"__init__.py", "recipes.py", "resolve.py", "traits3d.py"}


@pytest.mark.guard
@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.relative_to(PACKAGE).as_posix())
def test_package_is_stdlib_only(path: Path) -> None:
    """No Qt, no numpy, no other part of the app: the sprite generator (a plain
    script) and the Qt-free 3D builders both import this package."""
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    own = "open_garden_planner.core.plant_art"
    for name in _imports(path):
        assert name.split(".")[0] in stdlib or name == own or name.startswith(own + "."), (
            f"{path.name} imports {name}"
        )


# ── the tables moved, and nobody kept a copy ──────────────────────────────────


class TestTables:
    def test_counts(self) -> None:
        assert len(recipes.SPECIES) == 115
        assert len(recipes.CATEGORIES) == 15
        assert len(recipes.PALETTES) == 11
        assert len(recipes.FRUITS) == 20
        assert len(recipes.FLOWERS) == 13

    def test_the_generator_holds_the_package_s_tables(self) -> None:
        """The generator executes the package's own ``recipes.py`` — the same file, by
        its path — and holds what that file defines: the package's tables, key
        order included (sprites are seeded and drawn per table entry)."""
        generator = _load_generator()
        assert generator.RECIPES_FILE.resolve() == Path(recipes.__file__).resolve()
        for name in TABLES:
            loaded, packaged = getattr(generator, name), getattr(recipes, name)
            assert loaded == packaged and list(loaded) == list(packaged), name
        assert generator.DEFAULT_PALETTE == recipes.DEFAULT_PALETTE == "fresh"
        assert generator.HEDGE_PALETTE == recipes.HEDGE_PALETTE == "dark"
        assert len(generator.generate_all()) == 131  # 130 illustrations and the seasonal parts

    @pytest.mark.guard
    def test_the_generator_defines_no_table_of_its_own(self) -> None:
        """A table literal left behind in the script would be a second source: every
        table name in it is bound to the loaded recipes module's attribute of the
        same name, and to nothing else."""
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        bound: dict[str, list[ast.expr | None]] = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if isinstance(target, ast.Name):
                        bound.setdefault(target.id, []).append(node.value)
        for name in (*TABLES, "DEFAULT_PALETTE", "HEDGE_PALETTE"):
            assert len(bound.get(name, [])) == 1, name
            value = bound[name][0]
            assert isinstance(value, ast.Attribute) and value.attr == name, name
            assert isinstance(value.value, ast.Name) and value.value.id == "_RECIPES", name

    def test_the_generator_needs_nothing_but_the_standard_library(self) -> None:
        """It was a standard-library script before the tables moved out of it, and it
        still is: with PyQt6 and numpy unimportable it loads, imports no app module,
        and regenerates all 130 sprites without drift. (An ``import
        open_garden_planner.core.plant_art.recipes`` in it looked just as innocent:
        the package's files are stdlib-only — and importing them runs
        ``core/__init__.py``, which loads PyQt6. Review round 1.)"""
        code = (
            "import importlib.util, sys\n"
            "for blocked in ('PyQt6', 'numpy'):\n"
            "    sys.modules[blocked] = None\n"
            "spec = importlib.util.spec_from_file_location('generator_alone', sys.argv[1])\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "app = [name for name in sys.modules if name.startswith('open_garden_planner')]\n"
            "files = module.generate_all()\n"
            "drift = [p for p, text in files.items() if p.read_text(encoding='utf-8') != text]\n"
            "print(len(files), len(drift), len(app))\n"
        )
        result = subprocess.run([sys.executable, "-c", code, str(SCRIPT)], capture_output=True,
                                text=True, timeout=120, check=False)
        assert result.returncode == 0, result.stderr
        assert result.stdout.split() == ["131", "0", "0"]

    def test_every_palette_has_the_six_anchors(self) -> None:
        for name, palette in recipes.PALETTES.items():
            assert tuple(palette) == recipes.PALETTE_ANCHORS == ("t0", "t1", "b0", "b1", "occ", "rib")
            for colour in palette.values():
                assert len(colour) == 7 and colour[0] == "#", (name, colour)
                int(colour[1:], 16)

    def test_archetypes_are_the_thirteen_of_the_tables(self) -> None:
        assert recipes.ARCHETYPES == ARCHETYPES
        assert {recipe["a"] for recipe in recipes.SPECIES.values()} | {
            recipe["a"] for recipe in recipes.CATEGORIES.values()
        } == ARCHETYPES

    def test_every_recipe_names_a_real_palette(self) -> None:
        for name, recipe in {**recipes.SPECIES, **recipes.CATEGORIES}.items():
            assert recipes.palette_key(recipe) in recipes.PALETTES, name

    def test_the_one_implicit_palette_is_the_hedge_s(self) -> None:
        """Every recipe names its palette except the hedge, whose palette used to
        be a literal inside the generator's ``build_hedge``."""
        implicit = [name for name, recipe in {**recipes.SPECIES, **recipes.CATEGORIES}.items()
                    if "pal" not in recipe]
        assert implicit == ["hedge_section"]
        assert recipes.palette_key(recipes.CATEGORIES["hedge_section"]) == recipes.HEDGE_PALETTE
        assert (recipes.HEDGE_PALETTE, recipes.DEFAULT_PALETTE) == ("dark", "fresh")
        assert recipes.palette_key({"a": "mound"}) == "fresh"

    def test_feature_keys_are_keys_the_generator_knows(self) -> None:
        generator = _load_generator()
        assert recipes.FEATURE_KEYS <= generator._KNOWN_KEYS
        used = {key for recipe in {**recipes.SPECIES, **recipes.CATEGORIES}.values()
                for key in recipe}
        assert used <= generator._KNOWN_KEYS


# ── the shared species → sprite resolution ───────────────────────────────────


def test_the_norway_maple_is_green_and_the_japanese_one_red() -> None:
    """#942: the Norway maple used the autumn palette as its base look.

    A *Acer platanoides* is a green summer tree; `autumn` from leaf-out to leaf fall
    made every plan that shows one look like an October capture on every date. The
    red belongs to #940's Japanese maple, which is its own species and keeps it.
    """
    from open_garden_planner.core.plant_art.recipes import SPECIES
    from open_garden_planner.core.plant_art.traits3d import SPECIES_TRAITS

    assert SPECIES["maple"]["pal"] == "dark"
    maple = SPECIES_TRAITS["maple"]
    assert maple.palette == "dark"
    assert maple.autumn_palette == "autumn"

    assert SPECIES["japanese_maple"]["pal"] == "redleaf"
    assert SPECIES_TRAITS["japanese_maple"].palette == "redleaf"


class TestResolution:
    def test_the_golden_covers_the_whole_sprite_set(self) -> None:
        answers = {sprite for *_rest, sprite in GOLDEN_ROWS if sprite}
        assert len(GOLDEN_ROWS) == 2016 and len(answers) == 130
        assert any(sprite is None for *_rest, sprite in GOLDEN_ROWS)

    @pytest.mark.parametrize("available", [None, _file_exists, resolve.has_recipe],
                             ids=["everything", "file-exists", "has-recipe"])
    def test_resolve_sprite_answers_the_golden(self, available) -> None:
        """Held to the golden's answers — whichever way availability is asked: the
        2D renderer asks for a file, the 3D builder for a recipe, and the two sets
        are the same 130 names."""
        wrong = []
        for species, kind, category, expected in GOLDEN_ROWS:
            sprite = resolve_sprite(kind, species, category, available=available)
            got = None if sprite is None else f"{sprite.group}/{sprite.name}"
            if got != expected:
                wrong.append((species, kind, category, expected, got))
        assert wrong == []

    @pytest.mark.guard
    def test_the_golden_is_what_its_generator_writes(self) -> None:
        """The fixture's provenance is in the repo: the resolver as it stood before the
        extraction, kept statement for statement in the generator script, answers
        exactly the committed rows."""
        script = _load_golden_script()
        assert script.golden_text() == GOLDEN.read_text(encoding="utf-8")
        assert len(script.cases()) == len(GOLDEN_ROWS) == 2016

    def test_a_false_friend_of_a_culm_is_not_a_culm(self) -> None:
        """#967: a bare "bamboo" key drew Nandina and Dracaena as culms (rule 2).

        The two false friends were reported from the gallery by name. The culm
        must still answer to "bamboo" itself (rule 3, through "umbrella bamboo")
        and to the genera that really are woody grasses.
        """
        for name in (
            "heavenly bamboo",
            "lucky bamboo",
            "Nandina domestica",
            "Dracaena sanderiana",
        ):
            sprite = resolve_sprite("TREE", name)
            assert sprite is not None, name
            assert sprite.name != "bamboo", name
        for name in (
            "bamboo",
            "Bamboo",
            "fargesia",
            "Fargesia nitida",
            "Phyllostachys aurea",
            "Bambusa vulgaris",
            "Golden Bamboo",
            "Black Bamboo",
        ):
            assert resolve_sprite("TREE", name) == SpriteRef("species", "bamboo"), name
        # The rule that made the false friends: a bare key matches any name that
        # contains it. Keeping "bamboo" out of the table is the whole fix.
        assert "bamboo" not in resolve.SPECIES_SPRITES

    def test_the_arizona_false_friends_are_not_their_namesakes(self) -> None:
        """The same pattern as bamboo: a bare key matches any name that contains it
        (rule 2), so "pear", "sage", "prunus" and "willow" are kept out of the table.
        A prickly pear is a cactus, a Texas sage a compact shrub, an apricot no cherry
        and a desert willow no weeping willow."""
        for name, kind, was in (
            ("Prickly Pear", "TREE", "pear_tree"),
            ("Opuntia ficus-indica", "TREE", "pear_tree"),
            ("Texas Sage", "SHRUB", "sage"),
            ("Leucophyllum frutescens", "SHRUB", "sage"),
            ("Desert Willow", "TREE", "willow"),
        ):
            sprite = resolve_sprite(kind, name)
            assert sprite is not None and sprite.name != was, name
        # The desert records name a sprite of their own: without one, assigning the
        # species left the plant with the item's category look (the #1196 manual test).
        for kind in sorted(PLANT_KINDS):
            assert resolve_sprite(kind, "Prickly Pear") == SpriteRef("species", "cactus")
            assert resolve_sprite(kind, "Saguaro") == SpriteRef("species", "cactus")
            assert resolve_sprite(kind, "Golden Barrel Cactus") == SpriteRef("species", "cactus")
            assert resolve_sprite(kind, "Agave") == SpriteRef("species", "succulent")
            assert resolve_sprite(kind, "Aloe Vera") == SpriteRef("species", "succulent")
            assert resolve_sprite(kind, "Texas Sage") == SpriteRef("categories", "compact_shrub")
        # The real ones still answer, by whole name or by rule 3.
        for name, stem in (
            ("Pear", "pear_tree"), ("Pear Tree", "pear_tree"), ("Pyrus communis", "pear_tree"),
            ("Sage", "sage"), ("Garden Sage", "sage"), ("Salvia officinalis", "sage"),
            ("Willow", "willow"), ("Weeping Willow", "willow"), ("Salix babylonica", "willow"),
        ):
            assert resolve_sprite("TREE", name) == SpriteRef("species", stem), name
        for key in ("pear", "sage", "prunus", "willow"):
            assert key not in resolve.SPECIES_SPRITES

    def test_an_exact_name_wins_before_a_fuzzy_one(self) -> None:
        """#1196 review: an alternate common name must not defeat the record's
        exact scientific name. "Indian Fig" contains "fig" and would draw a fig
        tree; "Texas Silverleaf" has no species sprite but its exact category
        alias answers."""
        from open_garden_planner.core.plant_art.resolve import species_name_for_record

        for common, scientific, expected, group, name in (
            ("Indian Fig", "Opuntia ficus-indica", "Opuntia ficus-indica",
             "species", "cactus"),
            ("Barbary Fig", "Opuntia ficus-indica", "Opuntia ficus-indica",
             "species", "cactus"),
            ("Texas Silverleaf", "Leucophyllum frutescens", "Texas Silverleaf",
             "categories", "compact_shrub"),
        ):
            record = {"common_name": common, "scientific_name": scientific}
            chosen = species_name_for_record(record, "TREE")
            assert chosen == expected
            assert resolve_sprite("TREE", chosen) == SpriteRef(group, name), common

        # A banyan is a fig: "East Indian Fig Tree" must not become a cactus.
        banyan = species_name_for_record(
            {"common_name": "East Indian Fig Tree",
             "scientific_name": "Ficus benghalensis"}, "TREE")
        assert banyan == "East Indian Fig Tree"
        assert resolve_sprite("TREE", banyan) == SpriteRef("species", "fig_tree")

        # No exact answer in either name: the common name stays and the item's
        # category is the fallback (Water Aloe is not an aloe).
        water = species_name_for_record(
            {"common_name": "Water Aloe", "scientific_name": "Stratiotes aloides"}, "TREE")
        assert water == "Water Aloe"
        assert resolve_sprite("TREE", water) == SpriteRef("categories", "round_deciduous")

    def test_the_desert_keys_do_not_capture_common_words(self) -> None:
        """The keys are whole names or genus/species names. A bare "aloe" made the
        aquatic Water Aloe a succulent, a bare "cactus" made the Euphorbia Pencil
        Cactus a barrel, and "American aloe" made "American" one by rule 3."""
        for name in ("Water Aloe", "Pencil Cactus", "American"):
            sprite = resolve_sprite("TREE", name)
            assert sprite not in (
                SpriteRef("species", "cactus"), SpriteRef("species", "succulent")), name
        # The generic labels still answer by the whole names that contain them.
        assert resolve_sprite("TREE", "Cactus") == SpriteRef("species", "cactus")
        assert resolve_sprite("TREE", "Aloe") == SpriteRef("species", "succulent")
        assert resolve_sprite("TREE", "Agave") == SpriteRef("species", "succulent")

    def test_an_apricot_is_not_a_cherry(self) -> None:
        for name in ("Apricot Tree", "Apricot", "Prunus armeniaca"):
            sprite = resolve_sprite("TREE", name)
            assert sprite == SpriteRef("species", "peach_tree"), name
        # the stone fruits that have a sprite keep it, and the genus names the rest
        assert resolve_sprite("TREE", "Prunus avium") == SpriteRef("species", "cherry_tree")
        assert resolve_sprite("TREE", "Prunus domestica") == SpriteRef("species", "plum_tree")
        assert resolve_sprite("TREE", "Prunus persica") == SpriteRef("species", "peach_tree")

    def test_both_arizona_palms_are_palms(self) -> None:
        for name in ("Date Palm", "Phoenix dactylifera", "Mexican Fan Palm",
                     "Washingtonia robusta"):
            for kind in sorted(PLANT_KINDS):
                assert resolve_sprite(kind, name) == SpriteRef("categories", "palm"), (name, kind)

    def test_the_2d_renderer_resolves_through_it(self, qtbot, monkeypatch) -> None:
        from open_garden_planner.core import plant_renderer
        from open_garden_planner.core.object_types import ObjectType

        wrong = []
        for species, kind, category, expected in GOLDEN_ROWS:
            path = plant_renderer._resolve_svg_path(
                ObjectType[kind], species,
                plant_renderer.PlantCategory[category] if category else None)
            got = None if path is None else f"{path.parent.name}/{path.stem}"
            if got != expected:
                wrong.append((species, kind, category, expected, got))
        assert wrong == []
        # ... through the shared function, not by a copy of its rules: what the
        # renderer returns is whatever ``resolve_sprite`` says — observed, by handing
        # it a rule that answers something no copy would
        asked: list[tuple[object, ...]] = []

        def always_the_palm(kind, species="", category=None, *, available=None):
            asked.append((kind, species, category, available is not None))
            return SpriteRef("categories", "palm")

        monkeypatch.setattr(plant_renderer, "resolve_sprite", always_the_palm)
        answer = plant_renderer._resolve_svg_path.__wrapped__(
            ObjectType.PERENNIAL, "Tomato", plant_renderer.PlantCategory.VEGETABLE)
        assert answer == PLANTS / "categories" / "palm.svg"
        assert asked == [("PERENNIAL", "Tomato", "VEGETABLE", True)]   # with a file test

    @pytest.mark.guard
    def test_the_renderer_skips_a_sprite_whose_file_is_missing(self, qtbot, monkeypatch) -> None:
        """The renderer's own use of the rule: a mapped sprite whose SVG is not on disk
        is skipped, and the plant gets the next sprite in line — as it always did.
        Dropping the renderer's ``available=`` survived 3,048 tests (review round 1):
        with every file present, nothing ever asked."""
        from open_garden_planner.core import plant_renderer
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.plant_renderer import PlantCategory

        resolve_path = plant_renderer._resolve_svg_path.__wrapped__   # past the memo

        def sprite(object_type, species="", category=None) -> str | None:
            path = resolve_path(object_type, species, category)
            return None if path is None else f"{path.parent.name}/{path.stem}"

        perennial, tree = ObjectType.PERENNIAL, ObjectType.TREE
        assert sprite(perennial, "tomato", PlantCategory.VEGETABLE) == "species/tomato"
        with _MissingFiles(monkeypatch, "species/tomato"):
            # exact match gone: the item's category, else its type's default category
            assert sprite(perennial, "tomato", PlantCategory.VEGETABLE) == "categories/vegetable"
            assert sprite(perennial, "tomato") == "categories/flowering_perennial"
            assert sprite(tree, "Tomato ") == "categories/round_deciduous"
            assert sprite(perennial, "lettuce") == "species/lettuce"          # others untouched
        with _MissingFiles(monkeypatch, "species/cherry_tree"):
            # the exact key's file is gone: the first PARTIAL match whose file exists
            assert sprite(tree, "cherry") != "species/cherry_tree"
            assert sprite(tree, "cherry") == _load_golden_script().reference_resolve(
                "TREE", "cherry", None, lambda group, stem: (group, stem) != ("species", "cherry_tree"))
        with _MissingFiles(monkeypatch, "species/tomato", "categories/vegetable"):
            assert sprite(perennial, "tomato", PlantCategory.VEGETABLE) == "categories/flowering_perennial"
        with _MissingFiles(monkeypatch, "species/tomato", "categories/flowering_perennial"):
            assert sprite(perennial, "tomato") is None                        # nothing left to draw
        assert sprite(perennial, "tomato", PlantCategory.VEGETABLE) == "species/tomato"   # restored

    def test_a_plant_whose_sprite_file_is_missing_is_painted_with_the_next_one(
        self, qtbot, monkeypatch
    ) -> None:
        """... and the plant is PAINTED with it. Without the fall-through the renderer
        is handed a dead path, loads nothing, and the plant is a bare circle."""
        from open_garden_planner.core import plant_renderer
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.plant_renderer import PlantCategory
        from open_garden_planner.ui.canvas.items.circle_item import CircleItem

        def pixels(pixmap) -> bytes:
            image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            bits = image.constBits()
            bits.setsize(image.sizeInBytes())
            return bytes(bits)

        def painted(item: CircleItem) -> bytes:
            image = QImage(160, 160, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            scene.render(painter, QRectF(0, 0, 160, 160), item.sceneBoundingRect())
            painter.end()
            bits = image.constBits()
            bits.setsize(image.sizeInBytes())
            return bytes(bits)

        from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

        scene = QGraphicsScene()
        item = CircleItem(0.0, 0.0, 40.0, object_type=ObjectType.PERENNIAL)
        item.plant_species, item.plant_category = "tomato", PlantCategory.VEGETABLE
        # the canvas caches an unselected item's painting; here every painting must be real
        item.setCacheMode(QGraphicsItem.CacheMode.NoCache)
        scene.addItem(item)
        own = painted(item)
        own_pixmap = pixels(plant_renderer.render_plant_pixmap(
            ObjectType.PERENNIAL, 96.0, "", "tomato", PlantCategory.VEGETABLE))
        category_pixmap = pixels(plant_renderer.render_plant_pixmap(
            ObjectType.PERENNIAL, 96.0, "", "", PlantCategory.VEGETABLE))
        assert own_pixmap != category_pixmap
        with _MissingFiles(monkeypatch, "species/tomato"):
            fallen = plant_renderer.render_plant_pixmap(
                ObjectType.PERENNIAL, 96.0, "", "tomato", PlantCategory.VEGETABLE)
            assert fallen is not None                       # a sprite, not a bare circle
            assert pixels(fallen) == category_pixmap        # ... the category's
            without_file = painted(item)
        item.plant_species = ""
        plant_renderer.clear_plant_cache()
        as_category = painted(item)

        def apart(a: bytes, b: bytes) -> float:
            """Mean difference of two paintings, in 8-bit levels per channel."""
            return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)

        # the ITEM paints the category sprite (to a rounding level of the scaled
        # pixmap), which is not the sprite it paints when its own file is there
        assert apart(without_file, as_category) < 0.05
        assert apart(without_file, own) > 2.0

    @pytest.mark.slow_ok(ceiling=40, reason=(
        "compares 90,000+ missing-file resolve_sprite answers through the golden script's "
        "differential over every fifth question; 8-21 s by runner speed and reached "
        "20.7 s on CI (#1059)"))
    @pytest.mark.guard
    def test_the_rule_is_the_old_one_with_files_missing(self, qtbot) -> None:
        """The differential the golden cannot make (the shipped set is complete): the
        old resolver against the extracted rule AND against the renderer, with every
        sprite file taken away in turn and with larger sets gone — over every fifth
        question (the script's ``--differential`` asks them all: 481,096 comparisons,
        0 mismatches, 2026-10-11)."""
        script = _load_golden_script()
        compared, wrong = script.differential(asked=script.cases()[::5])
        assert wrong == []
        assert compared == 2 * len(script.missing_sets()) * len(script.cases()[::5]) > 90_000

    @pytest.mark.guard
    def test_the_differential_bites(self, qtbot, monkeypatch) -> None:
        """A renderer that forgets to ask whether the file exists is caught."""
        from open_garden_planner.core import plant_renderer

        script = _load_golden_script()
        real = plant_renderer.resolve_sprite

        def forgetful(kind, species="", category=None, **_available):
            return real(kind, species, category)

        monkeypatch.setattr(plant_renderer, "resolve_sprite", forgetful)
        _compared, wrong = script.differential(
            sets=[frozenset([("species", "tomato")])], asked=[("tomato", "PERENNIAL", "VEGETABLE")])
        assert len(wrong) == 1 and wrong[0].startswith("plant_renderer(")

    def test_the_renderer_s_maps_are_the_package_s(self, qtbot) -> None:
        from open_garden_planner.core import plant_renderer
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.plant_renderer import PlantCategory

        assert plant_renderer._SPECIES_FILES is SPECIES_SPRITES
        by_category = {PlantCategory[name]: stem for name, stem in CATEGORY_SPRITES.items()}
        assert by_category == plant_renderer._CATEGORY_FILES
        defaults = {ObjectType[kind]: PlantCategory[name]
                    for kind, name in DEFAULT_CATEGORY.items()}
        assert defaults == plant_renderer._OBJECT_TYPE_DEFAULT_CATEGORY
        assert set(CATEGORY_SPRITES) == {category.name for category in PlantCategory}

    def test_plant_kinds_are_the_repo_s_plant_types(self, qtbot) -> None:
        """Drift guard: one answer to "is this a plant?" (the 3D builder registers
        for ``PLANT_KINDS``). Two modules keep a list of their own — the Qt-free
        height model and the agent API — and both are held to it here."""
        from open_garden_planner.agent_api import creates
        from open_garden_planner.core.object_height import _PLANT_TYPE_NAMES
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.core.plant_renderer import is_plant_type

        assert frozenset({"TREE", "SHRUB", "PERENNIAL"}) == PLANT_KINDS
        assert {t.name for t in ObjectType if is_plant_type(t)} == PLANT_KINDS
        assert _PLANT_TYPE_NAMES == PLANT_KINDS
        assert creates._PLANT_TYPE_NAMES == PLANT_KINDS
        assert {t.name for t in ObjectType if creates.is_plant_type_name(t.name)} == PLANT_KINDS

    def test_every_sprite_the_maps_name_has_a_recipe(self) -> None:
        assert set(SPECIES_SPRITES.values()) == set(recipes.SPECIES)
        assert set(CATEGORY_SPRITES.values()) == set(recipes.CATEGORIES)
        assert set(DEFAULT_CATEGORY.values()) <= set(CATEGORY_SPRITES)

    def test_every_sprite_is_reachable_by_its_own_name(self) -> None:
        """What the gallery sets as a plant's species: the file name, spaced."""
        for stem in recipes.SPECIES:
            assert resolve_sprite("PERENNIAL", stem.replace("_", " ")) == SpriteRef("species", stem)
        for name, stem in CATEGORY_SPRITES.items():
            assert resolve_sprite("TREE", "", name) == SpriteRef("categories", stem)

    def test_not_a_plant_resolves_to_nothing(self) -> None:
        assert resolve_sprite("HOUSE", "tomato", "PALM") is None
        assert resolve_recipe("HOUSE", "tomato", "PALM") is None

    def test_an_unknown_category_name_falls_back_to_the_kind_s_default(self) -> None:
        assert resolve_sprite("SHRUB", "", "NO_SUCH_CATEGORY") == SpriteRef(
            "categories", "spreading_shrub")

    def test_an_unavailable_sprite_falls_through_like_a_missing_file(self) -> None:
        """The old resolver went on to the next rule when a mapped file did not
        exist. The hook keeps that — for a file (2D) or for a recipe (3D)."""
        def without(*missing: str):
            return lambda sprite: sprite.name not in missing

        assert resolve_sprite("TREE", "tomato", "PALM") == SpriteRef("species", "tomato")
        # the exact key is gone: the partial match finds the next key that fits
        assert resolve_sprite("TREE", "apple tree", available=without("apple_tree")) == SpriteRef(
            "categories", "round_deciduous")
        assert resolve_sprite("TREE", "cherry", available=without("cherry_tree")) == SpriteRef(
            "categories", "round_deciduous")
        # no species sprite: the category; no category sprite: the kind's default; then nothing
        assert resolve_sprite("TREE", "tomato", "PALM", available=without("tomato")) == SpriteRef(
            "categories", "palm")
        assert resolve_sprite("TREE", "tomato", "PALM",
                              available=without("tomato", "palm")) == SpriteRef(
            "categories", "round_deciduous")
        assert resolve_sprite("TREE", "tomato", "PALM",
                              available=without("tomato", "palm", "round_deciduous")) is None

    def test_the_partial_match_keeps_its_2d_quirks(self) -> None:
        """The residue of the old substring rule that the new one keeps.

        L3 fixes Lemon Balm with an exact category alias (#387). Bean (Bush)
        and Sweet Potato retain their existing recipes; they are outside the
        three resolver examples scoped by that issue.
        """
        assert resolve_sprite("PERENNIAL", "Lemon Balm") == SpriteRef("categories", "herb")
        assert resolve_sprite("PERENNIAL", "Bean (Bush)") == SpriteRef("species", "bean")
        assert resolve_sprite("PERENNIAL", "Sweet Potato") == SpriteRef("species", "potato")
        assert resolve_sprite("PERENNIAL", "Echinacea") == SpriteRef(
            "categories", "flowering_perennial")


class TestTheNameIsMatchedAsAWholeName:
    """#446: the old rule matched a name by SUBSTRING, so a herb was drawn as a
    tree, a melon as an eggplant and a blank species as a rose. The name is now
    matched as a whole name or alias."""

    @pytest.mark.parametrize(("species", "expected"), [
        # the issues' own examples, with what each of them answered before
        ("Melon", "categories/flowering_perennial"),      # was species/eggplant
        ("melon", "categories/flowering_perennial"),      # was species/eggplant
        ("Lemon Balm", "categories/herb"),                 # exact alias (#387)
        ("Bean (Bush)", "species/bean"),                   # unchanged - see above
        ("Sweet Potato", "species/potato"),               # unchanged - see above
        (" ", "categories/flowering_perennial"),          # was species/rose
        (" \t ", "categories/flowering_perennial"),        # was species/rose
        ("Petroselinum crispum", "species/parsley"),      # was species/rose
        ("Linum usitatissimum", "categories/flowering_perennial"),
        ("grass", "categories/flowering_perennial"),      # was species/lemongrass
        ("a", "categories/flowering_perennial"),          # was species/rose
        ("e", "categories/flowering_perennial"),          # was species/rose
        ("ee", "categories/flowering_perennial"),         # was species/apple_tree
        ("peach_tree", "species/peach_tree"),              # was species/pea
        ("pear_tree", "species/pear_tree"),                # was species/pea
        ("prunus persica 'Redhaven'", "species/peach_tree"),  # was species/cherry_tree
    ])
    def test_the_name_answers_the_sprite_it_names(self, species: str, expected: str) -> None:
        sprite = resolve_sprite("PERENNIAL", species)
        assert sprite is not None
        assert f"{sprite.group}/{sprite.name}" == expected

    def test_a_qualified_name_still_finds_its_species(self) -> None:
        """The point of matching a whole name: a name with extra words is still
        the species it names. The substring rule got these by accident; they
        must not be lost by the fix."""
        for species, expected in [
            ("Broad Bean", "species/bean"),
            ("Runner Bean", "species/bean"),
            ("Sweet Corn", "species/corn"),
            ("Sweet Cherry", "species/cherry_tree"),
            ("Sweet Pepper", "species/pepper"),
            ("Chinese Cabbage", "species/cabbage"),
            ("Garden Pea", "species/pea"),
            ("Rocket (Arugula)", "species/arugula"),
            ("Winter Squash", "species/squash"),
            ("Wild Rose Hip", "species/rose"),
            ("Broad Bean", "species/bean"),
            ("Quercus robur", "species/oak"),
            ("Malus domestica", "species/apple_tree"),
            ("Lycopersicon esculentum", "categories/flowering_perennial"),
        ]:
            sprite = resolve_sprite("PERENNIAL", species)
            assert sprite is not None, species
            assert f"{sprite.group}/{sprite.name}" == expected, species

    def test_a_scientific_name_still_finds_its_species(self) -> None:
        for species, expected in [
            ("Quercus robur", "species/oak"),
            ("Malus domestica", "species/apple_tree"),
            ("Petroselinum crispum", "species/parsley"),
            ("Rosmarinus officinalis", "species/rosemary"),
            ("Sambucus nigra", "species/elderberry"),
            ("Lavandula angustifolia", "species/lavender"),
        ]:
            sprite = resolve_sprite("PERENNIAL", species)
            assert sprite is not None, species
            assert f"{sprite.group}/{sprite.name}" == expected, species

    def test_a_genus_still_finds_its_species(self) -> None:
        """The name is shorter than the key: "Solanum" names the tomato."""
        assert resolve_sprite("PERENNIAL", "Solanum") == SpriteRef("species", "tomato")

    def test_a_name_the_sprites_do_not_know_falls_back_to_the_category(self) -> None:
        """No species sprite: the category, else the kind's default category."""
        assert resolve_sprite("PERENNIAL", "no such plant") == SpriteRef(
            "categories", "flowering_perennial")
        assert resolve_sprite("PERENNIAL", "no such plant", "VEGETABLE") == SpriteRef(
            "categories", "vegetable")
        assert resolve_sprite("TREE", "no such plant", "VEGETABLE") == SpriteRef(
            "categories", "vegetable")

    @pytest.mark.guard
    def test_the_rule_changes_nothing_else_in_the_bundled_data(self) -> None:
        """The blast radius, measured rather than asserted: of the bundled
        species' 166 names, the new rule changes the melon (drawn as an eggplant) and the legacy
        substring hits of the Arizona set (Prickly Pear and Cowpea drawn as a pea, Roselle as a rose),
        which was drawn as an eggplant — in all three plant kinds; the exact
        category aliases change three more, each drawn with its category's look
        instead of the one its plant kind picks: Lemon Balm (#387), Miscanthus and
        Windmill Palm (#940)."""
        bundled = json.loads(BUNDLED.read_text(encoding="utf-8"))["plants"]
        script = _load_golden_script()
        changed = []
        for record in bundled:
            name = record["common_name"]
            for kind in sorted(PLANT_KINDS):
                was = script.legacy_resolve(kind, name, None, script.file_exists)
                now = script.reference_resolve(kind, name, None, script.file_exists)
                if was != now:
                    changed.append((name, kind, was, now))
        assert changed == [
            ("Melon", "PERENNIAL", "species/eggplant", "categories/flowering_perennial"),
            ("Melon", "SHRUB", "species/eggplant", "categories/spreading_shrub"),
            ("Melon", "TREE", "species/eggplant", "categories/round_deciduous"),
            ("Lemon Balm", "PERENNIAL", "species/lemon_tree", "categories/herb"),
            ("Lemon Balm", "SHRUB", "species/lemon_tree", "categories/herb"),
            ("Lemon Balm", "TREE", "species/lemon_tree", "categories/herb"),
            ("Miscanthus", "PERENNIAL", "categories/flowering_perennial", "categories/ornamental_grass"),
            ("Miscanthus", "SHRUB", "categories/spreading_shrub", "categories/ornamental_grass"),
            ("Miscanthus", "TREE", "categories/round_deciduous", "categories/ornamental_grass"),
            ("Windmill Palm", "PERENNIAL", "categories/flowering_perennial", "categories/palm"),
            ("Windmill Palm", "SHRUB", "categories/spreading_shrub", "categories/palm"),
            ("Windmill Palm", "TREE", "categories/round_deciduous", "categories/palm"),
            ("Date Palm", "PERENNIAL", "categories/flowering_perennial", "categories/palm"),
            ("Date Palm", "SHRUB", "categories/spreading_shrub", "categories/palm"),
            ("Date Palm", "TREE", "categories/round_deciduous", "categories/palm"),
            ("Mexican Fan Palm", "PERENNIAL", "categories/flowering_perennial", "categories/palm"),
            ("Mexican Fan Palm", "SHRUB", "categories/spreading_shrub", "categories/palm"),
            ("Mexican Fan Palm", "TREE", "categories/round_deciduous", "categories/palm"),
            ("Texas Sage", "PERENNIAL", "categories/flowering_perennial", "categories/compact_shrub"),
            ("Texas Sage", "SHRUB", "categories/spreading_shrub", "categories/compact_shrub"),
            ("Texas Sage", "TREE", "categories/round_deciduous", "categories/compact_shrub"),
            ("Cowpea", "PERENNIAL", "species/pea", "categories/flowering_perennial"),
            ("Cowpea", "SHRUB", "species/pea", "categories/spreading_shrub"),
            ("Cowpea", "TREE", "species/pea", "categories/round_deciduous"),
            ("Roselle", "PERENNIAL", "species/rose", "categories/vegetable"),
            ("Roselle", "SHRUB", "species/rose", "categories/vegetable"),
            ("Roselle", "TREE", "species/rose", "categories/vegetable"),
        ]

    @pytest.mark.guard
    def test_the_change_is_small_and_measured(self) -> None:
        """116 of the golden's 2,016 answers change, and 73 distinct
        (name, before, after) triples are involved: 80 / 41 until #940 added its five species —
        the two category aliases, the new sprites' own file stems, and "palm",
        which the old substring rule would draw as the Japanese maple (it is
        inside "acer palmatum") — and #947's ``water_lily`` stem, which the old
        substring rule drew as the true lily ("lily" is inside it). The number is
        pinned so that a later change to the rule is a deliberate act with a visible
        number attached."""
        script = _load_golden_script()
        rows = script.legacy_diff()
        assert len(rows) == 116
        assert len({(name, was, now) for name, _kind, _cat, was, now in rows}) == 73

    def test_recipe_for_and_resolve_recipe(self) -> None:
        assert recipe_for(SpriteRef("species", "tomato")) is recipes.SPECIES["tomato"]
        assert recipe_for(SpriteRef("categories", "palm")) is recipes.CATEGORIES["palm"]
        with pytest.raises(KeyError):
            recipe_for(SpriteRef("species", "no_such_sprite"))
        sprite, recipe = resolve_recipe("TREE", "Apple Tree", None) or (None, None)
        assert sprite == SpriteRef("species", "apple_tree") and recipe is recipes.SPECIES["apple_tree"]

    def test_every_bundled_species_resolves_to_a_recipe(self, qtbot) -> None:
        """Gate G4, the data half: each of the bundled species reaches a recipe,
        and it is the recipe of the sprite the 2D renderer draws for it."""
        from open_garden_planner.core import plant_renderer
        from open_garden_planner.core.object_types import ObjectType

        plants = json.loads(BUNDLED.read_text(encoding="utf-8"))["plants"]
        assert len(plants) == 166
        species_sprites = 0
        for record in plants:
            name = record["common_name"]
            for kind in sorted(PLANT_KINDS):
                resolved = resolve_recipe(kind, name, None)
                assert resolved is not None, name
                sprite, recipe = resolved
                assert recipe["a"] in ARCHETYPES
                path = plant_renderer._resolve_svg_path(ObjectType[kind], name, None)
                assert path is not None
                assert (path.parent.name, path.stem) == (sprite.group, sprite.name), name
            species_sprites += resolved[0].group == "species"
        assert species_sprites == 120  # the other 46 take a category recipe


class TestTraits3D:
    """L3.0 (#387): ``core/plant_art/traits3d.py`` provides crown shape, branching,
    leaf shape/length, deciduous flag, illustrative bloom months, fruit months from
    harvest windows, and autumn palette for every recipe."""

    def test_every_recipe_has_3d_traits(self) -> None:
        from open_garden_planner.core.plant_art.traits3d import (
            CATEGORY_TRAITS,
            SPECIES_TRAITS,
            resolve_traits,
            traits_for,
        )

        assert set(SPECIES_TRAITS) == set(recipes.SPECIES)
        assert set(CATEGORY_TRAITS) == set(recipes.CATEGORIES)
        for stem in recipes.SPECIES:
            ref = SpriteRef("species", stem)
            assert traits_for(ref) is SPECIES_TRAITS[stem]
        for stem in recipes.CATEGORIES:
            ref = SpriteRef("categories", stem)
            assert traits_for(ref) is CATEGORY_TRAITS[stem]
        with pytest.raises(KeyError):
            traits_for(SpriteRef("other", "apple_tree"))
        assert resolve_traits("HOUSE", "Apple Tree", None) is None
        assert resolve_traits("TREE", "Apple Tree", None) is SPECIES_TRAITS["apple_tree"]

    def test_crown_branching_and_leaf_bounds(self) -> None:
        from open_garden_planner.core.object_art.materials import MATERIALS
        from open_garden_planner.core.plant_art.traits3d import (
            BARK_BIRCH,
            BARK_COLORS,
            CATEGORY_TRAITS,
            CROWN_SHAPES,
            LEAF_SHAPES,
            SPECIES_TRAITS,
            WHITE_BARK_SHADE,
        )

        material_hexes = {
            tone_hex
            for tones in MATERIALS.values()
            for tone_hex in tones.values()
        }
        flower_hexes = {c for triad in recipes.FLOWERS.values() for c in triad}
        palette_hexes = {c for pal in recipes.PALETTES.values() for c in pal.values()}
        allowed_2d_hexes = material_hexes | flower_hexes | palette_hexes
        assert allowed_2d_hexes >= BARK_COLORS

        all_traits = [*SPECIES_TRAITS.values(), *CATEGORY_TRAITS.values()]
        assert len(all_traits) == 130
        for t in all_traits:
            assert t.crown.shape in CROWN_SHAPES, t.sprite
            assert 0.0 <= t.crown.trunk_share <= 0.78, t.sprite
            assert -0.60 <= t.crown.taper <= 0.85, t.sprite
            assert -0.25 <= t.crown.droop <= 0.85, t.sprite
            assert 0.55 <= t.crown.aspect_xy <= 1.15, t.sprite

            assert 0 <= t.branching.attractors <= 600, t.sprite
            assert 2.0 <= t.branching.pipe_exponent <= 3.0, t.sprite
            assert 0.005 <= t.branching.trunk_base_ratio <= 0.05, t.sprite
            assert t.branching.bark_color in BARK_COLORS, t.sprite
            assert 0.5 <= t.branching.bark_shade <= 1.0, t.sprite

            assert t.leaf.shape in LEAF_SHAPES, t.sprite
            assert t.leaf.length_cm > 0.0, t.sprite
            assert 0.15 <= t.leaf.width_ratio <= 0.85, t.sprite
            raw_recipe = recipe_for(t.sprite)
            assert t.leaf.leaf_scale == float(raw_recipe.get("leaf_scale", 1.0)), t.sprite
            assert t.leaf.frilly is bool(raw_recipe.get("frilly", False)), t.sprite
            assert t.leaf.narrow is bool(raw_recipe.get("narrow", False)), t.sprite

        birch = SPECIES_TRAITS["birch"]
        assert birch.branching.bark_color == BARK_BIRCH == "#e8e4d8"
        assert birch.branching.bark_shade == WHITE_BARK_SHADE == 0.7

    def test_deciduous_and_evergreen_classification_and_autumn_palettes(self) -> None:
        from open_garden_planner.core.plant_art.traits3d import CATEGORY_TRAITS, SPECIES_TRAITS

        for deciduous_stem in (
            "apple_tree", "pear_tree", "plum_tree", "peach_tree", "cherry_tree",
            "fig_tree", "walnut_tree", "oak", "maple", "birch", "willow", "magnolia",
            "forsythia", "lilac", "viburnum", "blueberry", "rose", "hydrangea",
            "wisteria", "clematis",
        ):
            t = SPECIES_TRAITS[deciduous_stem]
            assert t.deciduous is True and t.evergreen is False, deciduous_stem
            assert t.autumn_palette in ("autumn", "redleaf", "yellow"), deciduous_stem

        for evergreen_stem in (
            "pine", "spruce", "juniper", "olive_tree", "lemon_tree", "orange_tree",
            "boxwood", "holly", "camellia", "rhododendron", "bay_laurel",
            "rosemary", "lavender", "thyme", "sage",
        ):
            t = SPECIES_TRAITS[evergreen_stem]
            assert t.deciduous is False and t.evergreen is True, evergreen_stem
            assert t.autumn_palette == t.palette, evergreen_stem

        assert CATEGORY_TRAITS["round_deciduous"].deciduous is True
        assert CATEGORY_TRAITS["conifer"].evergreen is True
        assert CATEGORY_TRAITS["palm"].evergreen is True
        assert CATEGORY_TRAITS["hedge_section"].evergreen is True

        # #963: a spring bulb dies back; it is dormant, not evergreen.
        for dormant_stem, months in (("crocus", (2, 3, 4, 5, 6)),
                                      ("daffodil", (2, 3, 4, 5, 6)),
                                      ("tulip", (3, 4, 5, 6))):
            t = SPECIES_TRAITS[dormant_stem]
            assert t.deciduous is False and t.evergreen is False, dormant_stem
            assert t.leaf_months == months, dormant_stem

        for t in [*SPECIES_TRAITS.values(), *CATEGORY_TRAITS.values()]:
            assert t.autumn_palette in recipes.PALETTES, t.sprite

    def test_bloom_and_fruit_months_from_harvest_windows(self) -> None:
        import datetime

        from open_garden_planner.core.plant_art.traits3d import (
            CATEGORY_TRAITS,
            HARVEST_WINDOWS_WEEKS,
            SPECIES_TRAITS,
            fruit_months_from_harvest_window,
        )

        assert fruit_months_from_harvest_window(None, 10) == ()
        assert fruit_months_from_harvest_window(10, None) == ()
        # Tomato: weeks 10..20 after Apr 25 -> July, August, September
        assert fruit_months_from_harvest_window(10, 20, datetime.date(2026, 4, 25)) == (7, 8, 9)
        assert SPECIES_TRAITS["tomato"].fruit_months == (7, 8, 9)
        assert SPECIES_TRAITS["tomato"].harvest_weeks == (10, 20)
        # Radish: weeks 3..5 after Apr 25 -> May
        assert SPECIES_TRAITS["radish"].fruit_months == (5,)
        # Multi-year offset folding (e.g. asparagus weeks 104..108 -> 0..4 weeks after frost)
        folded = fruit_months_from_harvest_window(104, 108, datetime.date(2026, 4, 25))
        assert folded == (4, 5)

        for t in [*SPECIES_TRAITS.values(), *CATEGORY_TRAITS.values()]:
            raw = recipe_for(t.sprite)
            for m in t.bloom_months:
                assert 1 <= m <= 12, t.sprite
            assert list(t.bloom_months) == sorted(set(t.bloom_months)), t.sprite
            for m in t.fruit_months:
                assert 1 <= m <= 12, t.sprite
            assert list(t.fruit_months) == sorted(set(t.fruit_months)), t.sprite
            if any(k in raw for k in ("flowers", "clusters", "puffs", "umbels")):
                assert len(t.bloom_months) >= 1, f"{t.sprite} has floral feature but no bloom_months"
                assert t.blossom_spec in recipes.FLOWERS, t.sprite
            if any(k in raw for k in ("fruit", "fruit2", "pods", "bulb")):
                assert len(t.fruit_months) >= 1, f"{t.sprite} has fruit/pod/bulb feature but no fruit_months"
        assert set(HARVEST_WINDOWS_WEEKS) <= set(SPECIES_TRAITS)
