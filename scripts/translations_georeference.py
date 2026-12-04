"""German, Spanish, French and Russian targets for the plan georeference strings (#1041).

German, Spanish and French are registered in their fill scripts. Russian has no fill
script: its targets are entered in the ``.ts`` file when the catalogs are updated; the
``RU`` table keeps them here so the four languages stay together.
"""

_COMMANDS = "Set plan georeference"
_COMMANDS_CLEAR = "Clear plan georeference"
_REPLACE = ("This plan already has a georeference. Importing this satellite picture "
            "replaces it with the picture's location. Import anyway?")
_UPDATE = "Update georeference?"
_CLEAR = "Clear Georeference"
_CLEAR_TIP = ("Remove the plan's georeference (its GPS anchor and calibration); a "
              "satellite background keeps its own centre coordinates. Undo restores it.")
_CLEARED = "Georeference cleared"
_UNCHANGED = "This plan already has a georeference; nothing changed."


def _table(
    commands: str, commands_clear: str, replace: str, update: str, clear: str,
    clear_tip: str, cleared: str, unchanged: str,
) -> dict[str, dict[str, str]]:
    return {
        "Commands": {_COMMANDS: commands, _COMMANDS_CLEAR: commands_clear},
        "GardenPlannerApp": {
            _REPLACE: replace, _UPDATE: update,
            _CLEAR: clear, _CLEAR_TIP: clear_tip, _CLEARED: cleared,
            _UNCHANGED: unchanged,
        },
    }


DE = _table(
    "Georeferenz des Plans festlegen",
    "Georeferenz des Plans entfernen",
    "Dieser Plan hat bereits eine Georeferenz. Der Import dieses Satellitenbilds ersetzt sie "
    "durch den Standort des Bilds. Trotzdem importieren?",
    "Georeferenz aktualisieren?",
    "Georeferenz entfernen",
    "Die Georeferenz des Plans entfernen (ihren GPS-Anker und ihre Kalibrierung); ein "
    "Satellitenhintergrund behält die Koordinaten seiner eigenen Bildmitte. „Rückgängig“ "
    "stellt sie wieder her.",
    "Georeferenz entfernt",
    "Dieser Plan hat bereits eine Georeferenz; nichts wurde geändert.",
)
ES = _table(
    "Establecer la georreferencia del plano",
    "Quitar la georreferencia del plano",
    "Este plano ya tiene una georreferencia. Importar esta imagen de satélite la sustituye "
    "por la ubicación de la imagen. ¿Importar de todos modos?",
    "¿Actualizar la georreferencia?",
    "Quitar la georreferencia",
    "Quitar la georreferencia del plano (su ancla GPS y su calibración); un fondo de "
    "satélite conserva las coordenadas de su propio centro. Deshacer la restaura.",
    "Georreferencia quitada",
    "Este plano ya tiene una georreferencia; no se cambió nada.",
)
FR = _table(
    "Définir la géoréférence du plan",
    "Effacer la géoréférence du plan",
    "Ce plan a déjà une géoréférence. L’import de cette image satellite la remplace par "
    "l’emplacement de l’image. Importer quand même ?",
    "Mettre à jour la géoréférence ?",
    "Effacer la géoréférence",
    "Supprimer la géoréférence du plan (son ancre GPS et son étalonnage) ; un fond satellite "
    "garde les coordonnées de son propre centre. Annuler la rétablit.",
    "Géoréférence effacée",
    "Ce plan a déjà une géoréférence ; rien n’a changé.",
)
RU = _table(
    "Задать геопривязку плана",
    "Удалить геопривязку плана",
    "У этого плана уже есть геопривязка. Импорт этого спутникового изображения заменит её "
    "местоположением изображения. Всё равно импортировать?",
    "Обновить геопривязку?",
    "Удалить геопривязку",
    "Удалить геопривязку плана (её GPS-якорь и калибровку); спутниковый фон сохраняет "
    "координаты своего центра. Отмена вернёт её.",
    "Геопривязка удалена",
    "У этого плана уже есть геопривязка; ничего не изменилось.",
)
