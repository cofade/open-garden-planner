"""German, Spanish, French and Russian targets for the #767 library changes.

Each row is (context, English source, DE, ES, FR, RU). German, Spanish and French
are registered in their fill scripts; Russian has no fill script, so its targets are
entered in the ``.ts`` file after ``update_translations.py``; the ``RU`` table here
is the record. The two GalleryData rows are the #947 water-plant species names.
"""

_ROWS: list[tuple[str, str, str, str, str, str]] = [
    ("GalleryData", "Broadleaf Cattail",
     "Breitblättriger Rohrkolben",
     "Espadaña de hoja ancha",
     "Massette à larges feuilles",
     "Рогоз широколистный"),
    ("GalleryData", "Water Lily",
     "Weiße Seerose",
     "Nenúfar blanco",
     "Nénuphar blanc",
     "Кувшинка белая"),
    ("GardenPlannerApp", "Custom plants",
     "Eigene Pflanzen",
     "Plantas personalizadas",
     "Plantes personnalisées",
     "Пользовательские растения"),
    ("GardenPlannerApp", "Seed inventory",
     "Saatgutbestand",
     "Inventario de semillas",
     "Inventaire de graines",
     "Запас семян"),
    ("GardenPlannerApp", "Companion rules",
     "Mischkultur-Regeln",
     "Reglas de asociación de cultivos",
     "Règles de cultures associées",
     "Правила соседства растений"),
    ("GardenPlannerApp", "Guild templates",
     "Gilden-Vorlagen",
     "Plantillas de gremios",
     "Modèles de guildes",
     "Шаблоны гильдий"),
    ("GardenPlannerApp", "Plan templates",
     "Planvorlagen",
     "Plantillas de planos",
     "Modèles de plans",
     "Шаблоны планов"),
    ("GardenPlannerApp", "Plant lists",
     "Pflanzenlisten",
     "Listas de plantas",
     "Listes de plantes",
     "Списки растений"),
    ("GardenPlannerApp", "Export library...",
     "Bibliothek exportieren...",
     "Exportar biblioteca...",
     "Exporter la bibliothèque...",
     "Экспортировать библиотеку..."),
    ("GardenPlannerApp", "Import library...",
     "Bibliothek importieren...",
     "Importar biblioteca...",
     "Importer une bibliothèque...",
     "Импортировать библиотеку..."),
    ("GardenPlannerApp",
     "Save your plants, seeds, rules, guilds, templates and plant lists in one file",
     "Speichern Sie Ihre Pflanzen, Saatgutbestände, Regeln, Gilden, Vorlagen und "
     "Pflanzenlisten in einer Datei",
     "Guarde sus plantas, semillas, reglas, gremios, plantillas y listas de plantas "
     "en un solo archivo",
     "Enregistrez vos plantes, graines, règles, guildes, modèles et listes de plantes "
     "dans un seul fichier",
     "Сохраните свои растения, запасы семян, правила, гильдии, шаблоны и списки "
     "растений в одном файле"),
    ("GardenPlannerApp",
     "Merge a library file exported by Open Garden Planner",
     "Eine von Open Garden Planner exportierte Bibliotheksdatei zusammenführen",
     "Combinar un archivo de biblioteca exportado por Open Garden Planner",
     "Fusionner un fichier de bibliothèque exporté par Open Garden Planner",
     "Объединить файл библиотеки, экспортированный из Open Garden Planner"),
    ("GardenPlannerApp",
     "Open Garden Planner library (*.ogplib);;All Files (*)",
     "Open-Garden-Planner-Bibliothek (*.ogplib);;Alle Dateien (*)",
     "Biblioteca de Open Garden Planner (*.ogplib);;Todos los archivos (*)",
     "Bibliothèque Open Garden Planner (*.ogplib);;Tous les fichiers (*)",
     "Библиотека Open Garden Planner (*.ogplib);;Все файлы (*)"),
    ("GardenPlannerApp", "Library exported: {path}",
     "Bibliothek exportiert: {path}",
     "Biblioteca exportada: {path}",
     "Bibliothèque exportée : {path}",
     "Библиотека экспортирована: {path}"),
    ("GardenPlannerApp", "Library imported from {name}.",
     "Bibliothek aus {name} importiert.",
     "Biblioteca importada desde {name}.",
     "Bibliothèque importée depuis {name}.",
     "Библиотека импортирована из {name}."),
    ("GardenPlannerApp", "{store}: {added} added, {skipped} skipped",
     "{store}: {added} hinzugefügt, {skipped} übersprungen",
     "{store}: {added} añadidos, {skipped} omitidos",
     "{store} : {added} ajoutés, {skipped} ignorés",
     "{store}: добавлено {added}, пропущено {skipped}"),
    ("GardenPlannerApp",
     "Library imported: {added} added, {skipped} skipped",
     "Bibliothek importiert: {added} hinzugefügt, {skipped} übersprungen",
     "Biblioteca importada: {added} añadidos, {skipped} omitidos",
     "Bibliothèque importée : {added} ajoutés, {skipped} ignorés",
     "Библиотека импортирована: добавлено {added}, пропущено {skipped}"),
    ("GardenPlannerApp", "Library Import",
     "Bibliotheksimport",
     "Importar biblioteca",
     "Importation de bibliothèque",
     "Импорт библиотеки"),
    ("GardenPlannerApp", "Failed to import library:\n{error}",
     "Bibliothek konnte nicht importiert werden:\n{error}",
     "No se pudo importar la biblioteca:\n{error}",
     "Échec de l'importation de la bibliothèque :\n{error}",
     "Не удалось импортировать библиотеку:\n{error}"),
    ("GardenPlannerApp", "Library folder not available",
     "Bibliotheksordner nicht verfügbar",
     "Carpeta de biblioteca no disponible",
     "Dossier de bibliothèque indisponible",
     "Папка библиотеки недоступна"),
    ("GardenPlannerApp",
     "Open Garden Planner could not move your library to Documents.\n\n"
     "Your existing library is still in use for this session. The app will try "
     "again the next time it starts.\n\nDetails: {error}",
     "Open Garden Planner konnte Ihre Bibliothek nicht in „Dokumente“ verschieben.\n\n"
     "Ihre vorhandene Bibliothek wird in dieser Sitzung weiter verwendet. Die App "
     "versucht es beim nächsten Start erneut.\n\nDetails: {error}",
     "Open Garden Planner no pudo mover su biblioteca a Documentos.\n\n"
     "Su biblioteca existente se sigue usando en esta sesión. La aplicación volverá "
     "a intentarlo la próxima vez que se inicie.\n\nDetalles: {error}",
     "Open Garden Planner n'a pas pu déplacer votre bibliothèque vers Documents.\n\n"
     "Votre bibliothèque existante reste utilisée pour cette session. L'application "
     "réessaiera au prochain démarrage.\n\nDétails : {error}",
     "Open Garden Planner не удалось перенести вашу библиотеку в «Документы».\n\n"
     "Существующая библиотека используется в этом сеансе. Приложение повторит "
     "попытку при следующем запуске.\n\nПодробности: {error}"),
    ("GardenPlannerApp", "write access was refused",
     "Schreibzugriff wurde verweigert",
     "Se denegó el acceso de escritura",
     "L'accès en écriture a été refusé",
     "Доступ на запись запрещён"),
    ("GardenPlannerApp", "The file name or path is not valid",
     "Der Dateiname oder Pfad ist ungültig",
     "El nombre de archivo o la ruta no son válidos",
     "Le nom de fichier ou le chemin n'est pas valide",
     "Недопустимое имя файла или путь"),
    ("GardenPlannerApp", "Paths on other computers are not accepted",
     "Pfade auf anderen Computern werden nicht akzeptiert",
     "No se aceptan rutas en otros equipos",
     "Les chemins sur d'autres ordinateurs ne sont pas acceptés",
     "Пути на других компьютерах не принимаются"),
    ("GardenPlannerApp",
     "The file is not an Open Garden Planner library (.ogplib)",
     "Die Datei ist keine Open-Garden-Planner-Bibliothek (.ogplib)",
     "El archivo no es una biblioteca de Open Garden Planner (.ogplib)",
     "Le fichier n'est pas une bibliothèque Open Garden Planner (.ogplib)",
     "Файл не является библиотекой Open Garden Planner (.ogplib)"),
    ("GardenPlannerApp", "The library file is too large to import",
     "Die Bibliotheksdatei ist zu groß für den Import",
     "El archivo de biblioteca es demasiado grande para importarlo",
     "Le fichier de bibliothèque est trop volumineux pour être importé",
     "Файл библиотеки слишком велик для импорта"),
    ("GardenPlannerApp",
     "The library file was created by a newer version of Open Garden Planner",
     "Die Bibliotheksdatei wurde mit einer neueren Version von Open Garden Planner "
     "erstellt",
     "El archivo de biblioteca se creó con una versión más reciente de Open Garden "
     "Planner",
     "Le fichier de bibliothèque a été créé par une version plus récente d'Open "
     "Garden Planner",
     "Файл библиотеки создан более новой версией Open Garden Planner"),
    ("GardenPlannerApp",
     "The library file is damaged or contains invalid data",
     "Die Bibliotheksdatei ist beschädigt oder enthält ungültige Daten",
     "El archivo de biblioteca está dañado o contiene datos no válidos",
     "Le fichier de bibliothèque est endommagé ou contient des données non valides",
     "Файл библиотеки повреждён или содержит недопустимые данные"),
    ("GardenPlannerApp", "The file could not be written",
     "Die Datei konnte nicht geschrieben werden",
     "No se pudo escribir el archivo",
     "Le fichier n'a pas pu être écrit",
     "Не удалось записать файл"),
    ("GardenPlannerApp",
     "Could not write to this location. Check that the folder is writable.",
     "Schreiben an diesen Ort nicht möglich. Prüfen Sie, ob der Ordner beschreibbar ist.",
     "No se pudo escribir en esta ubicación. Compruebe que la carpeta se pueda escribir.",
     "Impossible d'écrire à cet emplacement. Vérifiez que le dossier est accessible "
     "en écriture.",
     "Не удалось записать в это расположение. Проверьте, доступна ли папка для записи."),
    ("LibraryStorage",
     "This folder holds your own Open Garden Planner library: custom plants, seed "
     "packets, custom companion planting rules, guild templates, plan templates and "
     "plant lists. Your plan files (.ogp) are kept one folder up. Deleting this "
     "folder deletes these library items from the app.",
     "Dieser Ordner enthält Ihre eigene Open-Garden-Planner-Bibliothek: eigene Pflanzen, "
     "Saatgutpakete, eigene Mischkultur-Regeln, Gilden-Vorlagen, Planvorlagen und "
     "Pflanzenlisten. Ihre Plandateien (.ogp) liegen eine Ebene darüber. Wenn Sie diesen "
     "Ordner löschen, werden diese Bibliothekselemente aus der App entfernt.",
     "Esta carpeta contiene su propia biblioteca de Open Garden Planner: plantas "
     "personalizadas, sobres de semillas, reglas de asociación de cultivos "
     "personalizadas, plantillas de gremios, plantillas de planos y listas de plantas. "
     "Sus archivos de plano (.ogp) están una carpeta más arriba. Si elimina esta "
     "carpeta, esos elementos de la biblioteca se eliminarán de la aplicación.",
     "Ce dossier contient votre propre bibliothèque Open Garden Planner : plantes "
     "personnalisées, sachets de graines, règles de cultures associées personnalisées, "
     "modèles de guildes, modèles de plans et listes de plantes. Vos fichiers de plan "
     "(.ogp) se trouvent un dossier au-dessus. Supprimer ce dossier supprime ces "
     "éléments de la bibliothèque de l'application.",
     "В этой папке хранится ваша библиотека Open Garden Planner: пользовательские "
     "растения, пакеты семян, пользовательские правила соседства растений, шаблоны "
     "гильдий, шаблоны планов и списки растений. Файлы планов (.ogp) находятся на "
     "уровень выше. Удаление этой папки удаляет эти элементы библиотеки из приложения."),
]


def _lang(index: int) -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = {}
    for row in _ROWS:
        table.setdefault(row[0], {})[row[1]] = row[index]
    return table


DE = _lang(2)
ES = _lang(3)
FR = _lang(4)
RU = _lang(5)
