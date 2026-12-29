"""Fill in Spanish translations for open_garden_planner_es.ts.

Merges translations from:
- scripts.translations_es.commands_services
- scripts.translations_es.objects_gallery
- scripts.translations_es.canvas_tools
- scripts.translations_es.panels
- scripts.translations_es.dialogs
- scripts.translations_es.app_menus
- scripts.translations_es.view3d
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.i18n_catalog import Key
from scripts.i18n_sources import inventory
from scripts.translations_3d_backlog import ES as T_BACKLOG_3D
from scripts.translations_826_group_a import ES as T_GROUP_A
from scripts.translations_826_group_b1 import ES as T_GROUP_B1
from scripts.translations_arizona import ES as T_ARIZONA
from scripts.translations_es.app_menus import TRANSLATIONS as T_APP
from scripts.translations_es.canvas_tools import TRANSLATIONS as T_CT
from scripts.translations_es.commands_services import TRANSLATIONS as T_CS
from scripts.translations_es.dialogs import TRANSLATIONS as T_DIALOGS
from scripts.translations_es.objects_gallery import TRANSLATIONS as T_OG
from scripts.translations_es.panels import TRANSLATIONS as T_PANELS
from scripts.translations_es.reference_points import TRANSLATIONS as T_REFERENCE
from scripts.translations_es.view3d import TRANSLATIONS as T_VIEW3D
from scripts.translations_examples import ES as T_EXAMPLES
from scripts.translations_exports import ES as T_EXPORTS
from scripts.translations_f4 import ES as T_F4
from scripts.translations_georeference import ES as T_GEOREFERENCE
from scripts.translations_georeference_dialog import ES as T_GEOREFERENCE_DIALOG
from scripts.translations_gravel import ES as T_GRAVEL
from scripts.translations_growth_curves import ES as T_GROWTH_CURVES
from scripts.translations_l2 import ES as T_L2
from scripts.translations_l4 import ES as T_L4
from scripts.translations_l5 import ES as T_L5
from scripts.translations_l6 import ES as T_L6
from scripts.translations_l7 import ES as T_L7
from scripts.translations_library import ES as T_LIBRARY
from scripts.translations_network import ES as T_NETWORK
from scripts.translations_p3_review import ES as T_P3_REVIEW
from scripts.translations_plan_setup import ES as T_PLAN_SETUP
from scripts.translations_plant_regions import ES as T_PLANT_REGIONS
from scripts.translations_recipes import ES as T_RECIPES
from scripts.translations_records import ES as T_RECORDS
from scripts.translations_showcase import ES as T_SHOWCASE
from scripts.translations_sun_map import ES as T_SUN_MAP
from scripts.translations_units_prefs import ES as T_UNITS_PREFS
from scripts.translations_usda_symbols import ES as T_USDA_SYMBOLS

if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
TS_FILE = (
    ROOT
    / "src"
    / "open_garden_planner"
    / "resources"
    / "translations"
    / "open_garden_planner_es.ts"
)

def get_spanish_translations() -> dict[str, dict[str, str]]:
    """Assemble modular Spanish translations into a unified dictionary."""
    assembled: dict[str, dict[str, str]] = {}
    for module_trans in (T_CS, T_OG, T_CT, T_PANELS, T_DIALOGS, T_APP, T_VIEW3D, T_REFERENCE,
                         T_F4, T_L2, T_L4, T_L5, T_L6, T_L7, T_EXPORTS, T_EXAMPLES,
                         T_SUN_MAP, T_UNITS_PREFS, T_SHOWCASE, T_BACKLOG_3D, T_GRAVEL, T_GROWTH_CURVES, T_USDA_SYMBOLS, T_ARIZONA, T_RECORDS, T_PLAN_SETUP, T_PLANT_REGIONS, T_NETWORK, T_P3_REVIEW, T_GROUP_A, T_GROUP_B1, T_GEOREFERENCE, T_GEOREFERENCE_DIALOG, T_RECIPES, T_LIBRARY):
        for ctx, mapping in module_trans.items():
            assembled.setdefault(ctx, {}).update(mapping)
    return assembled


def fill_spanish_translations() -> None:
    """Fill in Spanish translations in open_garden_planner_es.ts."""
    if not TS_FILE.exists():
        raise FileNotFoundError(f"Translation file not found: {TS_FILE}")

    tree = ET.parse(TS_FILE)
    root = tree.getroot()
    required = inventory(ROOT)

    root.set("language", "es")

    filled = 0
    missing: list[tuple[str, str]] = []
    spanish_translations = get_spanish_translations()

    for context_elem in root.findall("context"):
        name_elem = context_elem.find("name")
        if name_elem is None or not name_elem.text:
            continue
        context_name = name_elem.text
        context_trans = spanish_translations.get(context_name, {})

        for message_elem in context_elem.findall("message"):
            source_elem = message_elem.find("source")
            translation_elem = message_elem.find("translation")

            if source_elem is None or translation_elem is None:
                continue

            source_text = source_elem.text or ""
            comment_elem = message_elem.find("comment")
            comment_text = (comment_elem.text or "") if comment_elem is not None else ""
            if Key(context_name, source_text, comment_text) not in required:
                continue

            if source_text in context_trans:
                translation_elem.text = context_trans[source_text]
                if "type" in translation_elem.attrib:
                    del translation_elem.attrib["type"]
                filled += 1
            else:
                missing.append((context_name, source_text))

    # Format XML nicely and save
    ET.indent(tree, space="    ")
    tree.write(TS_FILE, encoding="utf-8", xml_declaration=True)

    # Post-process to ensure correct DOCTYPE
    content = TS_FILE.read_text(encoding="utf-8")
    content = content.replace(
        "<?xml version='1.0' encoding='utf-8'?>",
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>',
    )
    TS_FILE.write_text(content, encoding="utf-8")

    if missing:
        print(f"Warning: {len(missing)} Spanish translations are missing in {TS_FILE.name}:")
        for ctx, src in missing[:15]:
            print(f"  [{ctx}]: {src!r}")

    print(f"Successfully filled {filled} Spanish translations in {TS_FILE.name} ({len(missing)} missing).")


if __name__ == "__main__":
    fill_spanish_translations()

