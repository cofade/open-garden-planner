"""German, Spanish, French and Russian targets for the custom plant recipe strings (#1040).

German, Spanish and French are registered in their fill scripts. Russian has no fill
script: ``RU`` is entered in ``open_garden_planner_ru.ts``; it is kept here so the four
languages stay together.
"""

_KEYS = (
    ("Commands", "Set plant 3D recipe"),
    ("GardenPlannerApp", "Undo refused: {desc} could not be reverted. Nothing changed."),
    ("PropertiesPanel", "3D Recipe"),
    ("PropertiesPanel", "Custom recipe for this plant"),
    ("PropertiesPanel", "Species recipe"),
    ("PropertiesPanel", "Species default"),
    ("PropertiesPanel", "Growth form:"),
    ("PropertiesPanel", "Overall growth form of the plant in the 3D view"),
    ("PropertiesPanel", "Basal stems:"),
    ("PropertiesPanel", "Number of main stems from the base (1 = single trunk)"),
    ("PropertiesPanel", "Fork height:"),
    ("PropertiesPanel", "Height of the first fork, as a share of the plant height (0 = at the soil)"),
    ("PropertiesPanel", "Canopy lean direction:"),
    ("PropertiesPanel", "Direction the canopy leans towards (0° = plan up, clockwise)"),
    ("PropertiesPanel", "Canopy lean:"),
    ("PropertiesPanel", "How strongly the canopy leans (0 = symmetric)"),
    ("PropertiesPanel", "Reset to species default"),
    ("PropertiesPanel", "Remove this plant's own recipe and use the species recipe"),
)


def _table(*targets: str) -> dict[str, dict[str, str]]:
    assert len(targets) == len(_KEYS)
    table: dict[str, dict[str, str]] = {}
    for (context, source), target in zip(_KEYS, targets, strict=True):
        table.setdefault(context, {})[source] = target
    return table


DE = _table(
    "3D-Rezept der Pflanze festlegen",
    "Rückgängig abgelehnt: {desc} konnte nicht zurückgenommen werden. Nichts wurde geändert.",
    "3D-Rezept",
    "Eigenes Rezept für diese Pflanze",
    "Rezept der Art",
    "Standard der Art",
    "Wuchsform:",
    "Allgemeine Wuchsform der Pflanze in der 3D-Ansicht",
    "Grundtriebe:",
    "Anzahl der Haupttriebe am Fuß (1 = ein Stamm)",
    "Gabelhöhe:",
    "Höhe der ersten Gabelung als Anteil der Pflanzenhöhe (0 = am Boden)",
    "Neigungsrichtung der Krone:",
    "Richtung, in die sich die Krone neigt (0° = Plan oben, im Uhrzeigersinn)",
    "Kronenneigung:",
    "Wie stark sich die Krone neigt (0 = symmetrisch)",
    "Auf Standard der Art zurücksetzen",
    "Das eigene Rezept dieser Pflanze entfernen und das Rezept der Art verwenden",
)
ES = _table(
    "Establecer la receta 3D de la planta",
    "Deshacer rechazado: no se pudo revertir {desc}. No se cambió nada.",
    "Receta 3D",
    "Receta propia de esta planta",
    "Receta de la especie",
    "Valor predeterminado de la especie",
    "Forma de crecimiento:",
    "Forma general de crecimiento de la planta en la vista 3D",
    "Tallos basales:",
    "Número de tallos principales desde la base (1 = un solo tronco)",
    "Altura de la bifurcación:",
    "Altura de la primera bifurcación como proporción de la altura de la planta (0 = a nivel del suelo)",
    "Dirección de la inclinación de la copa:",
    "Dirección hacia la que se inclina la copa (0° = arriba en el plano, en sentido horario)",
    "Inclinación de la copa:",
    "Cuánto se inclina la copa (0 = simétrica)",
    "Restablecer el valor de la especie",
    "Quitar la receta propia de esta planta y usar la receta de la especie",
)
FR = _table(
    "Définir la recette 3D de la plante",
    "Annulation refusée : {desc} n’a pas pu être annulé. Rien n’a changé.",
    "Recette 3D",
    "Recette propre à cette plante",
    "Recette de l’espèce",
    "Valeur par défaut de l’espèce",
    "Port :",
    "Port général de la plante dans la vue 3D",
    "Tiges de base :",
    "Nombre de tiges principales à partir de la base (1 = un seul tronc)",
    "Hauteur de la fourche :",
    "Hauteur de la première fourche en part de la hauteur de la plante (0 = au sol)",
    "Direction d’inclinaison de la couronne :",
    "Direction vers laquelle la couronne s’incline (0° = haut du plan, sens horaire)",
    "Inclinaison de la couronne :",
    "Degré d’inclinaison de la couronne (0 = symétrique)",
    "Revenir à la valeur par défaut de l’espèce",
    "Supprimer la recette propre à cette plante et utiliser celle de l’espèce",
)
RU = _table(
    "Задать 3D-рецепт растения",
    "Отмена отклонена: не удалось отменить «{desc}». Ничего не изменилось.",
    "3D-рецепт",
    "Собственный рецепт этого растения",
    "Рецепт вида",
    "Значение вида по умолчанию",
    "Форма роста:",
    "Общая форма роста растения в 3D-виде",
    "Базальные стебли:",
    "Число главных стеблей от основания (1 = один ствол)",
    "Высота развилки:",
    "Высота первой развилки как доля высоты растения (0 = у земли)",
    "Направление наклона кроны:",
    "Направление, в котором наклонена крона (0° = верх плана, по часовой стрелке)",
    "Наклон кроны:",
    "Насколько наклонена крона (0 = симметрична)",
    "Сбросить на значение вида",
    "Убрать собственный рецепт растения и использовать рецепт вида",
)
