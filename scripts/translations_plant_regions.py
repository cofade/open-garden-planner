"""German, Spanish, French and Russian targets for the plan-region UI (#1250, ADR-091).

Region display names use the ``PlantRegions`` context; the Location dialog's
override labels use ``LocationDialog``. German, Spanish and French are filled by
their fill scripts. Russian has no fill script: ``RU`` is the reviewed record
entered in ``open_garden_planner_ru.ts`` when the catalog is updated.
"""

_TOOLTIP = (
    "Advisory plant region. Automatic derives it from the coordinates; a region "
    "is shown as an information badge, never hidden by default."
)
_CATALOG_HINT = (
    "Hides records that belong to a different plant region. Off by default; "
    "records with no region stay visible."
)

DE = {
    "PlantRegions": {
        "Arizona lower desert": "Tiefwüste Arizonas",
        "Unknown region": "Unbekannte Region",
    },
    "LocationDialog": {
        "Automatic from location": "Automatisch aus dem Standort",
        "Plant region:": "Pflanzenregion:",
        _TOOLTIP: (
            "Beratende Pflanzenregion. „Automatisch“ leitet sie aus den Koordinaten "
            "ab; eine Region wird als Informationsabzeichen angezeigt und ist nie "
            "standardmäßig ausgeblendet."
        ),
    },
    "CategoryDropdown": {
        "My region only": "Nur meine Region",
        _CATALOG_HINT: (
            "Blendet Datensätze aus, die zu einer anderen Pflanzenregion gehören. "
            "Standardmäßig aus; Datensätze ohne Region bleiben sichtbar."
        ),
    },
    "PlantSearchDialog": {
        "My region only": "Nur meine Region",
        _CATALOG_HINT: (
            "Blendet Datensätze aus, die zu einer anderen Pflanzenregion gehören. "
            "Standardmäßig aus; Datensätze ohne Region bleiben sichtbar."
        ),
        "{text}  ·  {regions}": "{text}  ·  {regions}",
        "Region: {regions}": "Region: {regions}",
    },
}

ES = {
    "PlantRegions": {
        "Arizona lower desert": "Desierto bajo de Arizona",
        "Unknown region": "Región desconocida",
    },
    "LocationDialog": {
        "Automatic from location": "Automática según la ubicación",
        "Plant region:": "Región de cultivo:",
        _TOOLTIP: (
            "Región de cultivo orientativa. «Automática» la deduce de las "
            "coordenadas; una región se muestra como una insignia informativa y "
            "nunca se oculta de forma predeterminada."
        ),
    },
    "CategoryDropdown": {
        "My region only": "Solo mi región",
        _CATALOG_HINT: (
            "Oculta los registros que pertenecen a otra región de cultivo. "
            "Desactivado por defecto; los registros sin región siguen visibles."
        ),
    },
    "PlantSearchDialog": {
        "My region only": "Solo mi región",
        _CATALOG_HINT: (
            "Oculta los registros que pertenecen a otra región de cultivo. "
            "Desactivado por defecto; los registros sin región siguen visibles."
        ),
        "{text}  ·  {regions}": "{text}  ·  {regions}",
        "Region: {regions}": "Región: {regions}",
    },
}

FR = {
    "PlantRegions": {
        "Arizona lower desert": "Bas désert d'Arizona",
        "Unknown region": "Région inconnue",
    },
    "LocationDialog": {
        "Automatic from location": "Automatique d'après la localisation",
        "Plant region:": "Région de culture :",
        _TOOLTIP: (
            "Région de culture indicative. « Automatique » la déduit des "
            "coordonnées ; une région s'affiche sous forme de badge informatif et "
            "n'est jamais masquée par défaut."
        ),
    },
    "CategoryDropdown": {
        "My region only": "Ma région uniquement",
        _CATALOG_HINT: (
            "Masque les fiches qui appartiennent à une autre région de culture. "
            "Désactivé par défaut ; les fiches sans région restent visibles."
        ),
    },
    "PlantSearchDialog": {
        "My region only": "Ma région uniquement",
        _CATALOG_HINT: (
            "Masque les fiches qui appartiennent à une autre région de culture. "
            "Désactivé par défaut ; les fiches sans région restent visibles."
        ),
        "{text}  ·  {regions}": "{text}  ·  {regions}",
        "Region: {regions}": "Région : {regions}",
    },
}

RU = {
    "PlantRegions": {
        "Arizona lower desert": "Нижняя пустыня Аризоны",
        "Unknown region": "Неизвестный регион",
    },
    "LocationDialog": {
        "Automatic from location": "Автоматически по местоположению",
        "Plant region:": "Регион выращивания:",
        _TOOLTIP: (
            "Справочная информация о регионе выращивания. «Автоматически» "
            "определяется по координатам; регион отображается как информационный "
            "значок и никогда не скрывается по умолчанию."
        ),
    },
    "CategoryDropdown": {
        "My region only": "Только мой регион",
        _CATALOG_HINT: (
            "Скрывает записи, относящиеся к другому региону выращивания. "
            "По умолчанию выключено; записи без региона остаются видимыми."
        ),
    },
    "PlantSearchDialog": {
        "My region only": "Только мой регион",
        _CATALOG_HINT: (
            "Скрывает записи, относящиеся к другому региону выращивания. "
            "По умолчанию выключено; записи без региона остаются видимыми."
        ),
        "{text}  ·  {regions}": "{text}  ·  {regions}",
        "Region: {regions}": "Регион: {regions}",
    },
}
