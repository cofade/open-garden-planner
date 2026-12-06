"""German, Spanish and French targets for the USDA PLANTS credit (#1042).

Russian has no fill script: its target is entered in the ``.ts`` file, as for every
other string, and ``update_translations.py`` keeps it.
"""

_SOURCE = (
    "<li><b>USDA PLANTS symbols</b> — USDA, NRCS. The PLANTS Database, "
    "<a href='https://plants.usda.gov'>plants.usda.gov</a>. Public domain.</li>"
)

DE = {
    "GardenPlannerApp": {
        _SOURCE: (
            "<li><b>USDA-PLANTS-Symbole</b> — USDA, NRCS. The PLANTS Database, "
            "<a href='https://plants.usda.gov'>plants.usda.gov</a>. Gemeinfrei.</li>"
        ),
    },
}

ES = {
    "GardenPlannerApp": {
        _SOURCE: (
            "<li><b>Símbolos USDA PLANTS</b> — USDA, NRCS. The PLANTS Database, "
            "<a href='https://plants.usda.gov'>plants.usda.gov</a>. Dominio público.</li>"
        ),
    },
}

FR = {
    "GardenPlannerApp": {
        _SOURCE: (
            "<li><b>Symboles USDA PLANTS</b> — USDA, NRCS. The PLANTS Database, "
            "<a href='https://plants.usda.gov'>plants.usda.gov</a>. Domaine public.</li>"
        ),
    },
}
