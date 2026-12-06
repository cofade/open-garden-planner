"""German, Spanish and French targets for the journal refusals of the main window (#820).

Russian has no fill script: its targets are entered in the ``.ts`` file, as for every
other string, and ``update_translations.py`` keeps them.
"""

DE = {
    "SoilTestDialog": {
        " [Kit]": " [Testkit]",
    },
    "GardenPlannerApp": {
        "The active layer is locked; unlock it to add a journal note":
            "Die aktive Ebene ist gesperrt; entsperren Sie sie, um eine Tagebuchnotiz hinzuzufügen",
        "This journal pin is part of a group; ungroup it first":
            "Diese Tagebuchnadel gehört zu einer Gruppe; heben Sie zuerst die Gruppierung auf",
        "This journal pin is on a locked layer; unlock the layer first":
            "Diese Tagebuchnadel liegt auf einer gesperrten Ebene; entsperren Sie zuerst die Ebene",
    },
}

ES = {
    "SoilTestDialog": {
        " [Kit]": " [Kit]",
    },
    "GardenPlannerApp": {
        "The active layer is locked; unlock it to add a journal note":
            "La capa activa está bloqueada; desbloquéala para añadir una nota del diario",
        "This journal pin is part of a group; ungroup it first":
            "Esta chincheta del diario forma parte de un grupo; desagrúpala primero",
        "This journal pin is on a locked layer; unlock the layer first":
            "Esta chincheta del diario está en una capa bloqueada; desbloquea la capa primero",
    },
}

FR = {
    "SoilTestDialog": {
        " [Kit]": " [Kit]",
    },
    "GardenPlannerApp": {
        "The active layer is locked; unlock it to add a journal note":
            "Le calque actif est verrouillé ; déverrouillez-le pour ajouter une note de journal",
        "This journal pin is part of a group; ungroup it first":
            "Cette épingle de journal fait partie d'un groupe ; dissociez-la d'abord",
        "This journal pin is on a locked layer; unlock the layer first":
            "Cette épingle de journal se trouve sur un calque verrouillé ; déverrouillez d'abord le calque",
    },
}
