"""German, Spanish, French and Russian targets for the gravel colour row and the
mulch surface (#1046).

Russian has no fill script: its targets are entered in the ``.ts`` file, as for every
other string, and ``update_translations.py`` keeps them.
"""

DE = {
    "PropertiesPanel": {
        "Gravel Color:": "Kiesfarbe:",
        "Grey": "Grau",
        "Rust": "Rostrot",
        "Yellow": "Gelb",
        "Tan": "Sandbraun",
        "Custom": "Benutzerdefiniert",
        "Black": "Schwarz",
        "Cedar": "Zeder",
        "Mulch Type:": "Mulchart:",
        "Pine": "Kiefer",
    },
    "CanvasView": {"Mulch": "Mulch"},
    "GalleryData": {"Mulch": "Mulch"},
    "ObjectType": {"Mulch": "Mulch"},
}

ES = {
    "PropertiesPanel": {
        "Gravel Color:": "Color de la grava:",
        "Grey": "Gris",
        "Rust": "Óxido",
        "Yellow": "Amarillo",
        "Tan": "Beige",
        "Custom": "Personalizado",
        "Black": "Negro",
        "Cedar": "Cedro",
        "Mulch Type:": "Tipo de mantillo:",
        "Pine": "Pino",
    },
    "CanvasView": {"Mulch": "Mantillo"},
    "GalleryData": {"Mulch": "Mantillo"},
    "ObjectType": {"Mulch": "Mantillo"},
}

FR = {
    "PropertiesPanel": {
        "Gravel Color:": "Couleur du gravier :",
        "Grey": "Gris",
        "Rust": "Rouille",
        "Yellow": "Jaune",
        "Tan": "Beige",
        "Custom": "Personnalisé",
        "Black": "Noir",
        "Cedar": "Cèdre",
        "Mulch Type:": "Type de paillis :",
        "Pine": "Pin",
    },
    "CanvasView": {"Mulch": "Paillis"},
    "GalleryData": {"Mulch": "Paillis"},
    "ObjectType": {"Mulch": "Paillis"},
}

RU = {
    "PropertiesPanel": {
        "Gravel Colour:": "Цвет гравия:",
        "Grey": "Серый",
        "Rust": "Ржавый",
        "Yellow": "Жёлтый",
        "Tan": "Песочный",
        "Custom": "Пользовательский",
        "Black": "Чёрный",
        "Cedar": "Кедр",
        "Mulch Type:": "Тип мульчи:",
        "Pine": "Сосна",
    },
    "CanvasView": {"Mulch": "Мульча"},
    "GalleryData": {"Mulch": "Мульча"},
    "ObjectType": {"Mulch": "Мульча"},
}
