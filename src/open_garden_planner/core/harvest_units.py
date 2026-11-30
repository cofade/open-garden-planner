"""Display names for the harvest log's unit vocabulary (#863, #899).

A harvest record stores its unit as a stable, untranslated key (``"bunch"``,
``"kg"`` …): that string is the aggregation key in ``harvest_aggregation`` and
round-trips through the ``.ogp`` file. Translate it ONLY where a reader sees it,
never in the stored value — the rule of PF-I18-05.
"""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core.unit_preference import Quantity, active_unit_system
from open_garden_planner.core.units import UnitSystem

#: The units the dialog offers. A gardener may type another one; that custom
#: text is shown as typed in every language.
UNIT_CHOICES = ("kg", "g", "lb", "oz", "pcs", "bunch", "L")


def default_mass_unit() -> str:
    """The unit the harvest entry offers first, from the mass profile (#907).

    Only the DEFAULT moves: a saved record keeps the unit it was entered in,
    which stays its aggregation key (ADR-081). ``pcs``/``bunch``/``L`` remain
    one click away in the editable combo.
    """
    return "lb" if active_unit_system(Quantity.MASS) == UnitSystem.IMPERIAL else "kg"


def harvest_unit_label(unit: str) -> str:
    """*unit* in the UI language; an unknown/custom unit is returned unchanged.

    Literal ``translate`` calls (not a table lookup) so the source scanner sees
    every key and the catalog gate checks all registered locales.
    """
    if unit == "kg":
        return QCoreApplication.translate("HarvestUnits", "kg")
    if unit == "g":
        return QCoreApplication.translate("HarvestUnits", "g")
    if unit == "lb":
        return QCoreApplication.translate("HarvestUnits", "lb")
    if unit == "oz":
        return QCoreApplication.translate("HarvestUnits", "oz")
    if unit == "pcs":
        return QCoreApplication.translate("HarvestUnits", "pcs")
    if unit == "bunch":
        return QCoreApplication.translate("HarvestUnits", "bunch")
    if unit == "L":
        return QCoreApplication.translate("HarvestUnits", "L")
    return unit


def stored_unit_key(text: str, data: object = None) -> str:
    """The stable unit key for what a user chose or typed in the unit box (#820).

    ``data`` is the key of the chosen combo item (``None`` when the user typed their
    own text); ``text`` is what the box shows. A typed translated label ("Bund") maps
    back to its key ("bunch"), so it never splits the aggregation from the English
    entry. Anything else is custom text, kept as typed; empty text means the
    profile's default mass unit. The harvest dialog and the agent's harvest tools
    share this one rule.
    """
    text = text.strip()
    if data is not None and text == harvest_unit_label(str(data)):
        return str(data)
    for unit in UNIT_CHOICES:
        if text and (text == unit or text == harvest_unit_label(unit)):
            return unit
    return text or default_mass_unit()


def agent_unit_key(text: str) -> str:
    """The stable unit key for a unit an AGENT names (package-2 review).

    Unlike :func:`stored_unit_key` (the dialog's rule, which reads the UI language's
    labels), this never depends on the UI language: a canonical key, which is also its
    English label, maps to itself in any letter case; anything else is custom text, kept
    as given. So "Bund" is stored as "Bund" under every UI language, never as "bunch" in
    German and "Bund" in English. Empty text means the profile's default mass unit.
    """
    text = text.strip()
    for unit in UNIT_CHOICES:
        if text.casefold() == unit.casefold():
            return unit
    return text or default_mass_unit()
