"""Plant Forge shape, LOD and topology diagnostic for the #1229/#1230 controls.

Reuses the recipe list and isolation of ``scripts/measure_plant_forge.py`` (which
stays the cold/warm cost table) and adds a separate diagnostic:

* every ``core.plant_art`` SPECIES and CATEGORIES recipe through ``forge_plant``
  at (height cm, radius cm, seed) = (80, 40, 303), (35, 20, 7), (100, 35, 1024)
  for LOD0/1/2, grouped by resolved ``traits_for(ref).archetype``;
* per row: recipe, archetype, size, seed, LOD, per-part vertices/triangles,
  summed array bytes, build time, bounds, phase channel summary and the foliage
  position digest; digest comparisons stay inside one size/seed/LOD key;
* the six tree controls at seed 303 in all three LODs, with final base-to-tip
  leaf chords on the old diamond layout (vertices 0 and 2 of each four); any
  other foliage topology is recorded as unmeasured unless an explicit layout
  or emitter-provided landmark is supplied.

Run from the repository root (output outside the checkout):

    venv/Scripts/python.exe scripts/measure_plant_forge_shape.py \
        --out "$env:TEMP/forge-shape.json"

The full per-row output is a developer artifact. The HASHLESS summary observations
are recorded in ``quality/forge-control/summary-v1.json``; digests are for clone
detection only and are never a visual acceptance measure.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import script_isolation

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for _entry in (str(REPO / "src"), str(HERE)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

if __name__ == "__main__":
    script_isolation.isolate_profile()

import forge_control  # noqa: E402
from measure_plant_forge import recipe_refs  # noqa: E402

from open_garden_planner.core.plant_art import SpriteRef, traits_for  # noqa: E402
from open_garden_planner.core.plant_forge import forge_plant  # noqa: E402

CONTROLS: tuple[tuple[float, float, int], ...] = (
    (80.0, 40.0, 303),
    (35.0, 20.0, 7),
    (100.0, 35.0, 1024),
)
LODS: tuple[int, int, int] = (0, 1, 2)
TREE_CONTROLS: tuple[tuple[str, float, float], ...] = (
    ("birch", 950.0, 260.0),
    ("oak", 950.0, 400.0),
    ("cherry_tree", 550.0, 260.0),
    ("apple_tree", 420.0, 180.0),
    ("willow", 700.0, 320.0),
    ("japanese_maple", 240.0, 150.0),
)
TREE_SEED = 303


def _row(
    ref: SpriteRef,
    height_cm: float,
    radius_cm: float,
    seed: int,
    lod: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    parts = forge_plant(ref, height_cm, radius_cm, seed=seed, lod=lod, cache=None)
    build_ms = (time.perf_counter() - started) * 1000.0
    stats = forge_control.parts_summary(parts)
    foliage = next((part for part in parts if part.name == "foliage"), None)
    is_diamond = foliage is not None and forge_control.diamond_quad_indices_match(foliage.mesh)
    if is_diamond:
        chords = forge_control.foliage_leaf_chords(
            parts, layout=forge_control.DIAMOND_QUAD_LAYOUT
        )
    else:
        chords = {
            "measured": False,
            "layout": None,
            "note": "foliage topology requires an explicit layout or emitter-provided landmarks",
        }
    return {
        "recipe": f"{ref.group}/{ref.name}",
        "archetype": traits_for(ref).archetype,
        "height_cm": float(height_cm),
        "radius_cm": float(radius_cm),
        "seed": int(seed),
        "lod": int(lod),
        "parts": stats["parts"],
        "vertices": stats["vertices"],
        "triangles": stats["triangles"],
        "nbytes": stats["nbytes"],
        "build_ms": round(build_ms, 4),
        "bounds": forge_control.parts_bounds(parts),
        "phases": forge_control.phases_summary(parts),
        "foliage_position_digest": forge_control.foliage_position_digest(parts),
        "leaf_chord": chords,
    }


def _comparison_number(
    comparisons: list[dict[str, Any]],
    *,
    archetype: str,
    height_cm: float,
    radius_cm: float,
    seed: int,
    lod: int,
) -> int:
    row = forge_control.find_digest_comparison(
        comparisons,
        archetype=archetype,
        height_cm=height_cm,
        radius_cm=radius_cm,
        seed=seed,
        lod=lod,
    )
    return int(row["distinct_foliage_position_digests"])


def _baseline_observations(
    comparisons: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    controls = {
        f"{height:g}x{radius:g}@{seed}": [height, radius, seed]
        for height, radius, seed in CONTROLS
    }
    rosette: dict[str, dict[str, int]] = {}
    climber: dict[str, dict[str, int]] = {}
    mound: dict[str, dict[str, int]] = {}
    for label, (height, radius, seed) in controls.items():
        rosette[label] = {
            f"lod{lod}": _comparison_number(
                comparisons, archetype="rosette", height_cm=height,
                radius_cm=radius, seed=seed, lod=lod,
            )
            for lod in LODS
        }
        climber[label] = {
            f"lod{lod}": _comparison_number(
                comparisons, archetype="climber", height_cm=height,
                radius_cm=radius, seed=seed, lod=lod,
            )
            for lod in LODS
        }
        mound[label] = {
            f"lod{lod}": _comparison_number(
                comparisons, archetype="mound", height_cm=height,
                radius_cm=radius, seed=seed, lod=lod,
            )
            for lod in LODS
        }

    rosette_recipes = sum(
        1 for row in rows if row["lod"] == 0 and row["seed"] == 303
        and row["height_cm"] == 80.0 and row["archetype"] == "rosette"
    )
    mound_recipes = sum(
        1 for row in rows if row["lod"] == 0 and row["seed"] == 303
        and row["height_cm"] == 80.0 and row["archetype"] == "mound"
    )
    climber_recipes = sum(
        1 for row in rows if row["lod"] == 0 and row["seed"] == 303
        and row["height_cm"] == 80.0 and row["archetype"] == "climber"
    )
    measured_diamond: dict[str, int] = {}
    unmeasured: dict[str, int] = {}
    for row in rows:
        target = measured_diamond if row["leaf_chord"]["measured"] else unmeasured
        target[row["archetype"]] = target.get(row["archetype"], 0) + 1
    return {
        "rosette_recipes": rosette_recipes,
        "climber_recipes": climber_recipes,
        "mound_recipes": mound_recipes,
        "rosette_distinct_digests_by_size_seed_lod": rosette,
        "climber_distinct_digests_by_size_seed_lod": climber,
        "mound_distinct_digests_by_size_seed_lod": mound,
        "mound_80x40_303_lod0": {
            "recipes": mound_recipes,
            "distinct_foliage_position_digests": mound["80x40@303"]["lod0"],
        },
        "diamond_layout_rows_by_archetype": measured_diamond,
        "other_topology_rows_by_archetype": unmeasured,
        "notes": [
            "Original build baseline observations; later #1229 series issues are expected to change them.",
            "Digests compare only identical size, seed and LOD rows within one resolved archetype.",
            "Position digests are clone detectors, never visual acceptance evidence.",
        ],
    }


def _summary_payload(
    rows: list[dict[str, Any]],
    tree_rows: list[dict[str, Any]],
    *,
    recipes: int,
    archetypes: dict[str, int],
) -> dict[str, Any]:
    comparisons = forge_control.digest_groups_by_comparison(rows)
    cold_ms = [float(row["build_ms"]) for row in rows]
    ordered = sorted(cold_ms)
    return {
        "schema_version": 1,
        "diagnostic": "plant_forge_shape",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "controls": [
            {"height_cm": height, "radius_cm": radius, "seed": seed}
            for height, radius, seed in CONTROLS
        ],
        "lods": list(LODS),
        "recipe_count": recipes,
        "archetype_count": len(archetypes),
        "archetypes": archetypes,
        "row_count": len(rows),
        "cold_build_ms": {
            "median": round(statistics.median(cold_ms), 4) if cold_ms else None,
            "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 4) if ordered else None,
            "max": round(max(cold_ms), 4) if cold_ms else None,
        },
        "baseline_observations": _baseline_observations(comparisons, rows),
        "tree_controls": {
            "seed": TREE_SEED,
            "rows": [
                {
                    key: value
                    for key, value in row.items()
                    if key in (
                        "recipe",
                        "archetype",
                        "height_cm",
                        "radius_cm",
                        "seed",
                        "lod",
                        "vertices",
                        "triangles",
                        "nbytes",
                        "build_ms",
                        "bounds",
                        "foliage_position_digest",
                        "leaf_chord",
                    )
                }
                for row in tree_rows
            ],
        },
        "digest_comparisons": comparisons,
    }


def main() -> int:
    script_isolation.isolate()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    refs = recipe_refs()
    archetypes: dict[str, int] = {}
    rows: list[dict[str, Any]] = []
    for ref in refs:
        archetype = traits_for(ref).archetype
        archetypes[archetype] = archetypes.get(archetype, 0) + 1
        for height, radius, seed in CONTROLS:
            for lod in LODS:
                rows.append(_row(ref, height, radius, seed, lod))

    tree_rows: list[dict[str, Any]] = []
    for name, height, radius in TREE_CONTROLS:
        ref = SpriteRef("species", name)
        for lod in LODS:
            row = _row(ref, height, radius, TREE_SEED, lod)
            chord = row["leaf_chord"]
            if not chord["measured"]:
                raise ValueError(
                    f"tree control species/{name} LOD{lod} is not the old diamond foliage "
                    "layout; supply an explicit layout or emitter-provided landmarks"
                )
            tree_rows.append(row)

    summary = _summary_payload(
        rows,
        tree_rows,
        recipes=len(refs),
        archetypes=dict(sorted(archetypes.items())),
    )
    payload = {
        **summary,
        "rows": rows,
        "tree_control_rows": tree_rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    brief = {
        key: summary[key]
        for key in (
            "recipe_count",
            "archetype_count",
            "archetypes",
            "row_count",
            "cold_build_ms",
            "baseline_observations",
            "tree_controls",
        )
    }
    print(json.dumps(brief, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
