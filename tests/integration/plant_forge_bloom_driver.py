"""Real-engine evidence for #971 (1): a cherry's bloom at 0, 0.5 and 1.

The engine opens a plant's flowers one by one by their phase (UV.y, ``qml/screen.vert``):
no test rendered a bloom between 0 and 1. A 4.2 m cherry (LOD0) is rendered on its bloom
date with its bloom set to 0, 0.5 and 1 and its leaves held at the date's density, and
the same frame with its ``flowers`` part dropped. Two counts per bloom, the method of
``ogp-lush-cinematic`` reference 020: the pixels the flowers make (moved by more than
20/255 in a channel AND turned in hue, saturation, or risen in value) and the pixels
their SHADOW makes (darkened by more than 12 luma, hue kept). The driver writes
``result.json`` with the counts the test gates and the PNGs beside it.
"""

from __future__ import annotations

import datetime
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

#: Bloom values rendered, and the leaf density all three hold.
BLOOMS = (0.0, 0.5, 1.0)


def _hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    x = rgb / 255.0
    high, low = x.max(axis=-1), x.min(axis=-1)
    span = high - low
    safe = np.maximum(span, 1e-9)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    hue = np.where(span == 0, 0.0, np.where(
        high == r, ((g - b) / safe) % 6.0,
        np.where(high == g, (b - r) / safe + 2.0, (r - g) / safe + 4.0))) * 60.0
    return hue, np.where(high > 0, span / np.maximum(high, 1e-9), 0.0), high


def flower_and_shadow_pixels(with_flowers: np.ndarray, without: np.ndarray) -> tuple[int, int]:
    """``(flower pixels, flower-shadow pixels)`` of a frame against its flowerless twin."""
    a, b = with_flowers.astype(np.float64), without.astype(np.float64)
    moved = np.abs(a - b).max(axis=-1) > 20.0
    ha, sa, va = _hsv(a)
    hb, sb, vb = _hsv(b)
    turn = np.abs(ha - hb)
    turn = np.minimum(turn, 360.0 - turn)
    flower = moved & ((turn > 25.0) | (np.abs(sa - sb) > 0.2) | (va - vb > 0.06))
    luma = lambda x: x @ np.array([0.2126, 0.7152, 0.0722])   # noqa: E731
    shadow = (luma(b) - luma(a) > 12.0) & ~flower
    return int(flower.sum()), int(shadow.sum())


def main(out: Path) -> int:
    from open_garden_planner.core.phenology import evaluate_phenology
    from open_garden_planner.core.plant_art import SpriteRef
    from open_garden_planner.core.plant_forge import LOD0, forge_plant
    from open_garden_planner.core.plant_forge.accents import FLOWER_PART
    from open_garden_planner.core.scene3d import GroundSpec, Material, SunState, Transform
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.core.scene3d.sync import SceneSync
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import ensure_application
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot
    from tests.integration.test_plant_forge_workspace import tree

    _app = ensure_application()
    out.mkdir(parents=True, exist_ok=True)
    record = tree("cherry")
    host = Quick3DHost((1280, 720))
    sink = Quick3DSink(host)
    scene = SceneSync(sink, production_registry())
    result: dict[str, object] = {}
    try:
        scene.apply({record.item_id: record}, ground=GroundSpec(1600.0, 1600.0),
                    sun=SunState(elevation_deg=45.0, azimuth_deg=225.0))
        host.show()

        def rgb(image) -> np.ndarray:
            bits = image.constBits()
            bits.setsize(image.sizeInBytes())
            return np.frombuffer(bits, np.uint8).reshape(image.height(), image.width(), 4)[:, :, :3].astype(np.int16)

        def add(parts) -> None:
            sink.begin()
            if record.item_id in sink.item_ids():
                sink.remove(record.item_id)
            sink.add(record.item_id, parts, Transform(0.0, 0.0, 0.0), Material("plant"))
            sink.commit()

        def shot(name: str, camera: PerspectiveShot) -> np.ndarray:
            host.set_shot(camera)
            assert host.wait_ready(20.0)
            image = host.grab(name)
            image.save(str(out / f"{name}.png"))
            return rgb(image)

        cherry = SpriteRef("species", "cherry_tree")
        day = datetime.date(2026, 4, 20)
        state = evaluate_phenology(cherry, day)
        parts = forge_plant(cherry, 420.0, 180.0, seed=7, lod=LOD0, cache=None)
        bare = tuple(p for p in parts if p.name != FLOWER_PART)
        result["flower_triangles"] = sum(p.mesh.triangle_count for p in parts if p.name == FLOWER_PART)
        result["leaf_density"] = state.leaf_density
        # the crown from the side, and the ground the sun (from the south-west) shades
        cameras = {
            "crown": PerspectiveShot(eye=(0.0, -1100.0, 260.0), target=(0.0, 0.0, 250.0), fov_deg=40.0),
            "ground": PerspectiveShot(eye=(-300.0, -900.0, 1500.0), target=(250.0, 250.0, 0.0), fov_deg=40.0),
        }
        for bloom in BLOOMS:
            season = replace(state, bloom=bloom)
            frames = {}
            for label, part_set in (("with", parts), ("without", bare)):
                add(part_set)
                host.set_plant_seasons({record.item_id: season})
                frames[label] = {name: shot(f"bloom{bloom:.1f}_{name}_{label}", camera)
                                 for name, camera in cameras.items()}
            flowers, _ = flower_and_shadow_pixels(frames["with"]["crown"], frames["without"]["crown"])
            _, shadow = flower_and_shadow_pixels(frames["with"]["ground"], frames["without"]["ground"])
            result[f"bloom_{bloom:.1f}_flower_pixels"] = flowers
            result[f"bloom_{bloom:.1f}_shadow_pixels"] = shadow
        result["qt"] = None
        (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        host.close()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()
    raise SystemExit(main(Path(sys.argv[1])))
