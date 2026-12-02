"""German, Spanish, French and Russian targets for the #826 group A strings.

The GUI's texts for the refusals of the operations that group A of the agent-parity
baseline added (the saved camera tours, the Plant Grid, the reference points). ``RU`` is
entered in ``open_garden_planner_ru.ts`` (Russian has no fill script); it is kept here as
the reviewed source of those entries.
"""

DE = {
    "PlantGridTool": {
        "The plant grid could not be placed": "Das Pflanzenraster konnte nicht platziert werden",
        "The layer of the plants is locked; unlock it first":
            "Die Ebene der Pflanzen ist gesperrt; entsperren Sie sie zuerst",
    },
    "ReferencePoints": {
        "The values of the reference point cannot be used.": "Die Werte des Referenzpunkts sind nicht verwendbar.",
        "This reference point is in a scaled or sheared group; edit the group instead.":
            "Dieser Referenzpunkt liegt in einer skalierten oder gescherten Gruppe; bearbeiten Sie die Gruppe.",
        "The position is too far outside the plan.": "Die Position liegt zu weit außerhalb des Plans.",
        "The reference point could not be changed.": "Der Referenzpunkt konnte nicht geändert werden.",
    },
    "TourDialog": {
        "The tour could not be saved in the plan.":
            "Die Fahrt konnte nicht im Plan gespeichert werden.",
        "The tour is no longer in the plan.": "Die Fahrt ist nicht mehr im Plan.",
    },
}

ES = {
    "PlantGridTool": {
        "The plant grid could not be placed": "No se pudo colocar la cuadrícula de plantas",
        "The layer of the plants is locked; unlock it first":
            "La capa de las plantas está bloqueada; desbloquéala primero",
    },
    "ReferencePoints": {
        "The values of the reference point cannot be used.": "Los valores del punto de referencia no son válidos.",
        "This reference point is in a scaled or sheared group; edit the group instead.":
            "Este punto de referencia está en un grupo escalado o sesgado; edita el grupo.",
        "The position is too far outside the plan.": "La posición está demasiado lejos del plano.",
        "The reference point could not be changed.": "No se pudo cambiar el punto de referencia.",
    },
    "TourDialog": {
        "The tour could not be saved in the plan.":
            "No se pudo guardar el recorrido en el plano.",
        "The tour is no longer in the plan.": "El recorrido ya no está en el plano.",
    },
}

FR = {
    "PlantGridTool": {
        "The plant grid could not be placed": "La grille de plantes n'a pas pu être placée",
        "The layer of the plants is locked; unlock it first":
            "Le calque des plantes est verrouillé ; déverrouillez-le d'abord",
    },
    "ReferencePoints": {
        "The values of the reference point cannot be used.": "Les valeurs du point de référence ne sont pas utilisables.",
        "This reference point is in a scaled or sheared group; edit the group instead.":
            "Ce point de référence est dans un groupe mis à l'échelle ou cisaillé ; modifiez le groupe.",
        "The position is too far outside the plan.": "La position est trop loin en dehors du plan.",
        "The reference point could not be changed.": "Le point de référence n'a pas pu être modifié.",
    },
    "TourDialog": {
        "The tour could not be saved in the plan.":
            "La visite n'a pas pu être enregistrée dans le plan.",
        "The tour is no longer in the plan.": "La visite n'est plus dans le plan.",
    },
}

RU = {
    "PlantGridTool": {
        "The plant grid could not be placed": "Не удалось разместить сетку растений",
        "The layer of the plants is locked; unlock it first":
            "Слой растений заблокирован; сначала разблокируйте его",
    },
    "ReferencePoints": {
        "The values of the reference point cannot be used.": "Значения реперной точки недопустимы.",
        "This reference point is in a scaled or sheared group; edit the group instead.":
            "Эта реперная точка находится в масштабированной или скошенной группе; измените группу.",
        "The position is too far outside the plan.": "Позиция слишком далеко за пределами плана.",
        "The reference point could not be changed.": "Не удалось изменить реперную точку.",
    },
    "TourDialog": {
        "The tour could not be saved in the plan.": "Не удалось сохранить облёт в плане.",
        "The tour is no longer in the plan.": "Облёта больше нет в плане.",
    },
}
