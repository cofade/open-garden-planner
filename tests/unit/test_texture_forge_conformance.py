"""Conformance gate for the texture forge (Package 3b, #309, ADR-042 / FR-TEX).

`scripts/generate_asset_forge_textures.py` is the single source of every
fill-pattern texture. This test pins the contract between the generator, the
`FillPattern` loader table and the committed PNGs:

- registry ↔ `_TEXTURE_FILES` ↔ files on disk agree (no orphan, no missing);
- every committed PNG is 256×256 RGB and decodes to EXACTLY the generator's
  pixels (pixel-determinism — PNG is lossless, and the deflate stream is
  deliberately not the contract because it depends on the zlib build Pillow
  bundles: a Linux CI wheel and a Windows wheel may encode identical pixels to
  different bytes);
- the visual-weight band the runtime recolour needs (mean luminance, spread,
  local detail — a texture too flat for the luminance-map recolour (#502) to
  show the chosen colour's detail would fail here before an owner ever sees it);
- the gate has teeth (a one-pixel edit is reported STALE) and regeneration
  is a no-op for current files (no git noise across platforms);
- the Qt-painted legacy generator is gone (one generator, one contract).

The generator is loaded by path — `scripts/` is not a package (same pattern
as `test_texture_tileability.py`).
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from open_garden_planner.core.fill_patterns import _TEXTURE_FILES, FillPattern

_ROOT = Path(__file__).parent.parent.parent
_TEXTURES = _ROOT / "src" / "open_garden_planner" / "resources" / "textures"

_spec = importlib.util.spec_from_file_location(
    "generate_asset_forge_textures", _ROOT / "scripts" / "generate_asset_forge_textures.py"
)
forge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(forge)

ALL_NAMES = sorted(forge.TEXTURES)

# Visual-weight band, measured on the shipped set 2026-08-18 (final
# regeneration; 8-bit luminance): mean 46.7 (compost) … 215.5 (glass);
# std 4.39 (sand) … 29.57 (brick); local detail (mean |neighbour step|, both
# axes summed) 2.50 (corten) … 20.59 (gravel). Floors sit under the smoothest
# shipped materials with headroom; the mean band keeps room for the tint to
# move the hue in both directions.
MEAN_BAND = (40.0, 225.0)
MIN_STD = 4.0
MIN_LOCAL_DETAIL = 2.0


def _grey(name: str) -> np.ndarray:
    with Image.open(_TEXTURES / f"{name}.png") as im:
        return np.asarray(im.convert("L"), dtype=np.float64)


class TestRegistry:
    def test_registry_matches_loader_table(self) -> None:
        assert set(forge.TEXTURES) == set(_TEXTURE_FILES.values())

    @pytest.mark.guard
    def test_registry_matches_files_on_disk(self) -> None:
        on_disk = {p.stem for p in _TEXTURES.glob("*.png")}
        assert on_disk == set(forge.TEXTURES), (
            f"orphans: {on_disk - set(forge.TEXTURES)}, missing: {set(forge.TEXTURES) - on_disk}"
        )

    def test_every_non_solid_pattern_has_a_texture(self) -> None:
        for pattern in FillPattern:
            if pattern is FillPattern.SOLID:
                continue
            assert pattern in _TEXTURE_FILES, pattern.name

    def test_legacy_qt_generator_is_gone(self) -> None:
        """One generator, one contract (#309): the Qt-painted script must not
        come back as a second, ungated source of textures."""
        assert not (_ROOT / "scripts" / "generate_textures.py").exists()


class TestCommittedFiles:
    @pytest.mark.parametrize("name", ALL_NAMES)
    def test_is_256_rgb(self, name: str) -> None:
        with Image.open(_TEXTURES / f"{name}.png") as im:
            assert im.size == (forge.SIZE, forge.SIZE), im.size
            assert im.mode == "RGB", im.mode

    @pytest.mark.parametrize("name", ALL_NAMES)
    def test_pixels_match_generator(self, name: str) -> None:
        """Pixel-exact determinism: regenerate in-process, compare with the
        committed file's decoded pixels."""
        assert forge.is_current(name), (
            f"{name}.png differs from the generator — run "
            "scripts/generate_asset_forge_textures.py and commit"
        )

    @pytest.mark.parametrize("name", ALL_NAMES)
    def test_visual_weight_band(self, name: str) -> None:
        g = _grey(name)
        mean = float(g.mean())
        std = float(g.std())
        detail = float(np.mean(np.abs(np.diff(g, axis=0))) + np.mean(np.abs(np.diff(g, axis=1))))
        assert MEAN_BAND[0] <= mean <= MEAN_BAND[1], f"{name}: mean {mean:.1f}"
        assert std >= MIN_STD, f"{name}: std {std:.2f} (flat — the tint would erase it)"
        assert detail >= MIN_LOCAL_DETAIL, f"{name}: local detail {detail:.2f}"


class TestRoofTileOverhangReplay:
    """The roof's bottom course is repainted at y − 256 so its overhang wraps
    onto the top edge with the interior's layering. That repaint must replay
    the SAME rng state the row was drawn with — otherwise the wrapped tiles get
    different tone jitter than the tiles they continue. Senior review round 1
    (2026-08-18) found the replay used the post-loop state; NO seam metric
    saw it (ratio_y 0.17 against 1.6 — the metric grades against the
    texture's own hard edges). This pin reads the rng stream itself: the last
    per_row `jitter` draws of the build equal the first per_row draws."""

    def test_wrapped_overhang_replays_the_bottom_row_jitter(self, monkeypatch) -> None:
        recorded: list[tuple[float, float, float]] = []
        real_jitter = forge.jitter

        def spy(rng, c, amount):
            col = real_jitter(rng, c, amount)
            recorded.append(col)
            return col

        monkeypatch.setattr(forge, "jitter", spy)
        forge.build_texture("roof_tiles")
        rows, per_row = forge.ROOF_ROWS, forge.ROOF_PER_ROW
        assert len(recorded) == rows * per_row + per_row, len(recorded)
        # the bottom row is drawn FIRST (bottom → top) and repainted LAST
        assert recorded[-per_row:] == recorded[:per_row], (
            "overhang repaint does not replay the bottom row's tone jitter"
        )


class TestRoundingTieMargin:
    """Cross-platform determinism rests on float64 arithmetic whose last-ulp
    differences (transcendentals, SIMD dispatch) must never flip a `rint`.
    Gate the margin instead of quoting it in prose (senior review round 3:
    two quoted values had gone stale across regenerations): the closest any
    pre-rounding value comes to a .5 tie must stay orders of magnitude above
    plausible ulp noise (~1e-13 relative at these magnitudes)."""

    MIN_TIE_MARGIN = 1e-10

    def test_no_pre_rint_value_sits_near_a_rounding_tie(self, monkeypatch) -> None:
        margins: dict[str, float] = {}
        real_finish = forge.Tile.finish

        def spy(self, blur=0.0):
            arr = self.final_array(blur)
            frac = np.abs((arr - np.floor(arr)) - 0.5)
            spy.last = float(frac.min())
            return real_finish(self, blur)

        monkeypatch.setattr(forge.Tile, "finish", spy)
        for name in ALL_NAMES:
            forge.build_texture(name)
            margins[name] = spy.last
        worst = min(margins, key=margins.get)
        assert margins[worst] > self.MIN_TIE_MARGIN, (
            f"{worst}: a value sits {margins[worst]:.2e} from a rounding tie — "
            "a 1-ulp cross-platform difference could flip a pixel"
        )


class TestDetailTiles:
    """The detail tiles (#785, ``textures/x2/``): the painter's own 512-px canvas
    before its box downsample, emitted by the same run of the same recipe and
    held to the same pixel gate. The app paints fills with them above 100 % zoom
    (``core.fill_patterns.brush_for_painter``)."""

    @pytest.mark.guard
    def test_registry_matches_files(self) -> None:
        on_disk = {p.stem for p in (_TEXTURES / "x2").glob("*.png")}
        assert on_disk == set(ALL_NAMES)
        assert forge.detail_dir() == _TEXTURES / "x2" and forge.DETAIL_SCALE == 2

    @pytest.mark.parametrize("name", ALL_NAMES)
    def test_is_512_rgb(self, name: str) -> None:
        with Image.open(_TEXTURES / "x2" / f"{name}.png") as im:
            assert im.size == (forge.C, forge.C) == (512, 512), im.size
            assert im.mode == "RGB", im.mode

    @pytest.mark.parametrize("name", ALL_NAMES)
    def test_pixels_match_generator_and_average_to_the_tile(self, name: str) -> None:
        """One run of the recipe makes both: the committed detail tile is the
        generator's, and its 2x2 box average is the committed 256-px tile to the
        rounding of the two (0.75 of a level at most)."""
        tile, detail = forge.build_both(name)
        want = np.asarray(detail)
        have = forge.committed_pixels(_TEXTURES / "x2" / f"{name}.png")
        assert have is not None and have.shape == want.shape and np.array_equal(have, want), (
            f"x2/{name}.png differs from the generator — run "
            "scripts/generate_asset_forge_textures.py and commit"
        )
        blocks = want.astype(np.float64).reshape(256, 2, 256, 2, 3)
        difference = np.abs(blocks.mean(axis=(1, 3)) - np.asarray(tile, dtype=np.float64))
        # ... except where the canvas ran past white or black: a detail pixel is
        # clipped on its own, the tile after the average (wildflower's petals)
        clipped = (blocks.max(axis=(1, 3)) == 255) | (blocks.min(axis=(1, 3)) == 0)
        assert difference[~clipped].max() <= 0.75

    def test_no_pre_rint_value_sits_near_a_rounding_tie(self, monkeypatch) -> None:
        """The cross-platform margin of ``TestRoundingTieMargin``, for the four
        times as many values a detail tile rounds."""
        margins: dict[str, float] = {}
        real_finish = forge.Tile.finish

        def spy(self, blur=0.0):
            arr = self.detail_array(blur)
            spy.last = float(np.abs((arr - np.floor(arr)) - 0.5).min())
            return real_finish(self, blur)

        monkeypatch.setattr(forge.Tile, "finish", spy)
        for name in ALL_NAMES:
            forge.build_texture(name)
            margins[name] = spy.last
        worst = min(margins, key=margins.get)
        assert margins[worst] > TestRoundingTieMargin.MIN_TIE_MARGIN, (worst, margins[worst])

    def test_check_flags_a_single_pixel_edit(self, tmp_path: Path) -> None:
        src = _TEXTURES / "x2" / "sand.png"
        dst = tmp_path / "sand.png"
        with Image.open(src) as im:
            arr = np.array(im.convert("RGB"))
        arr[10, 10, 0] = (int(arr[10, 10, 0]) + 7) % 256
        Image.fromarray(arr, "RGB").save(dst)
        assert not forge.is_detail_current("sand", dst)
        assert forge.is_detail_current("sand", src)

    def test_check_reports_a_missing_detail_tile(self, tmp_path: Path, monkeypatch) -> None:
        shutil.copy(_TEXTURES / "sand.png", tmp_path / "sand.png")
        monkeypatch.setattr(forge, "TEXTURES_DIR", tmp_path)
        assert forge.main(["--check", "--only", "sand"]) == 1  # the tile is there, x2/ is not
        assert forge.main(["--only", "sand"]) == 0
        assert (tmp_path / "x2" / "sand.png").exists()
        assert forge.main(["--check", "--only", "sand"]) == 0


class TestGateMechanics:
    """The determinism gate must have teeth and must not churn files."""

    def test_check_flags_a_single_pixel_edit(self, tmp_path: Path) -> None:
        src = _TEXTURES / "sand.png"
        dst = tmp_path / "sand.png"
        with Image.open(src) as im:
            arr = np.array(im.convert("RGB"))
        arr[10, 10, 0] = (int(arr[10, 10, 0]) + 7) % 256
        Image.fromarray(arr, "RGB").save(dst)
        assert not forge.is_current("sand", dst)
        assert forge.is_current("sand", src)

    def test_regeneration_leaves_current_files_untouched(self, tmp_path: Path, monkeypatch) -> None:
        """Re-running the generator on an up-to-date file must not rewrite it —
        otherwise a Windows/Linux zlib difference would show up as a spurious
        diff on every regeneration."""
        dst = tmp_path / "sand.png"
        shutil.copy(_TEXTURES / "sand.png", dst)
        before = dst.read_bytes()
        monkeypatch.setattr(forge, "TEXTURES_DIR", tmp_path)
        assert forge.main(["--only", "sand"]) == 0
        assert dst.read_bytes() == before
        assert forge.main(["--check", "--only", "sand"]) == 0

    def test_check_reports_missing_file(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(forge, "TEXTURES_DIR", tmp_path)
        assert forge.main(["--check", "--only", "sand"]) == 1

    def test_unknown_name_is_rejected(self) -> None:
        assert forge.main(["--check", "--only", "no-such-texture"]) == 2
