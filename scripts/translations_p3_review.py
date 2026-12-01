"""German, Spanish and French targets for the GUI refusal texts of the agent-parity operations (#821-#834).

The GUI's own text for each refusal code (the File menu, the satellite import, the guild
template editor, the plant-list import and export, a season year that is taken) and two
labels. Russian has no fill script: its targets are entered in the ``.ts``
file, as for every other string, and ``update_translations.py`` keeps them.
"""

DE = {
    "Commands": {
        "Mark shopping item as needed": "Einkaufsartikel als benötigt markieren",
    },
    "CompanionPanel": {
        "Permapeople credentials not configured — set them in Preferences → Online services":
            "Permapeople-Zugangsdaten fehlen — bitte unter Einstellungen → Onlinedienste eintragen",
    },
    "FileActions": {
        "A selected layer is not in the file": "Eine gewählte Ebene ist nicht in der Datei",
        "No file was chosen": "Es wurde keine Datei gewählt",
        "No supported entities found in the selected layers.":
            "In den ausgewählten Ebenen wurden keine unterstützten Elemente gefunden.",
        "The file could not be opened as a plan": "Die Datei konnte nicht als Plan geöffnet werden",
        "The file could not be read as a DXF drawing":
            "Die Datei konnte nicht als DXF-Zeichnung gelesen werden",
        "The file could not be written": "Die Datei konnte nicht geschrieben werden",
        "The file is not a garden plan (.ogp) or no longer exists":
            "Die Datei ist kein Gartenplan (.ogp) oder existiert nicht mehr",
        "The file no longer exists": "Die Datei existiert nicht mehr",
        "That is a folder, not a file": "Das ist ein Ordner, keine Datei",
        "The folder does not exist": "Der Ordner existiert nicht",
        "The garden year must be between {low} and {high}":
            "Das Gartenjahr muss zwischen {low} und {high} liegen",
        "The open plan has unsaved changes": "Der geöffnete Plan hat ungespeicherte Änderungen",
        "The output width is outside the range the export allows":
            "Die Ausgabebreite liegt außerhalb des Bereichs, den der Export erlaubt",
        "The picture would be too large to draw; lower the resolution or the width":
            "Das Bild wäre zu groß zum Zeichnen; verringern Sie die Auflösung oder die Breite",
        "The resolution is outside the range the export allows":
            "Die Auflösung liegt außerhalb des Bereichs, den der Export erlaubt",
        "The scale factor is outside the range the import allows":
            "Der Skalierungsfaktor liegt außerhalb des Bereichs, den der Import erlaubt",
    },
    "GardenPlannerApp": {
        "Another plan was opened while the picture was fetched; nothing changed.":
            "Während das Bild abgerufen wurde, wurde ein anderer Plan geöffnet; nichts wurde geändert.",
        "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;All Files (*)":
            "Bilder (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;Alle Dateien (*)",
        "The fetched picture is larger than a plan's canvas can be; nothing changed. Choose a smaller area.":
            "Das abgerufene Bild ist größer, als die Zeichenfläche eines Plans sein kann; nichts "
            "wurde geändert. Wählen Sie einen kleineren Bereich.",
        "The guild was not inserted; the plan changed meanwhile":
            "Die Gilde wurde nicht eingefügt; der Plan hat sich inzwischen geändert",
    },
    "GuildTemplateEditor": {
        "A bundled template cannot be changed; save it under a new ID.":
            "Eine mitgelieferte Vorlage kann nicht geändert werden; speichern Sie sie unter einer neuen ID.",
        "The template file could not be written.": "Die Vorlagendatei konnte nicht geschrieben werden.",
        "The template is not valid.": "Die Vorlage ist nicht gültig.",
    },
    "PlanSetup": {
        "This plan is, or already links, a season of that year in another file":
            "Dieser Plan ist bereits die Saison dieses Jahres oder verknüpft sie in einer anderen Datei",
    },
    "PlantListsPanel": {
        "The file is not a plant list exported by this app.":
            "Die Datei ist keine von dieser App exportierte Pflanzenliste.",
        "The file is too large to be a plant list.": "Die Datei ist zu groß für eine Pflanzenliste.",
        "The list no longer exists.": "Die Liste existiert nicht mehr.",
    },
}

ES = {
    "Commands": {
        "Mark shopping item as needed": "Marcar artículo de compra como necesario",
    },
    "CompanionPanel": {
        "Permapeople credentials not configured — set them in Preferences → Online services":
            "Credenciales de Permapeople no configuradas — establézcalas en Preferencias → "
            "Servicios en línea",
    },
    "FileActions": {
        "A selected layer is not in the file": "Una capa seleccionada no está en el archivo",
        "No file was chosen": "No se eligió ningún archivo",
        "No supported entities found in the selected layers.":
            "No se encontraron entidades compatibles en las capas seleccionadas.",
        "The file could not be opened as a plan": "El archivo no se pudo abrir como plano",
        "The file could not be read as a DXF drawing":
            "El archivo no se pudo leer como dibujo DXF",
        "The file could not be written": "No se pudo escribir el archivo",
        "The file is not a garden plan (.ogp) or no longer exists":
            "El archivo no es un plano de jardín (.ogp) o ya no existe",
        "The file no longer exists": "El archivo ya no existe",
        "That is a folder, not a file": "Eso es una carpeta, no un archivo",
        "The folder does not exist": "La carpeta no existe",
        "The garden year must be between {low} and {high}":
            "El año del jardín debe estar entre {low} y {high}",
        "The open plan has unsaved changes": "El plano abierto tiene cambios sin guardar",
        "The output width is outside the range the export allows":
            "El ancho de salida está fuera del rango que permite la exportación",
        "The picture would be too large to draw; lower the resolution or the width":
            "La imagen sería demasiado grande para dibujarla; reduce la resolución o el ancho",
        "The resolution is outside the range the export allows":
            "La resolución está fuera del rango que permite la exportación",
        "The scale factor is outside the range the import allows":
            "El factor de escala está fuera del rango que permite la importación",
    },
    "GardenPlannerApp": {
        "Another plan was opened while the picture was fetched; nothing changed.":
            "Se abrió otro plano mientras se obtenía la imagen; no se cambió nada.",
        "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;All Files (*)":
            "Imágenes (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;Todos los archivos (*)",
        "The fetched picture is larger than a plan's canvas can be; nothing changed. Choose a smaller area.":
            "La imagen obtenida es más grande de lo que puede ser el lienzo de un plano; no se "
            "cambió nada. Elige un área más pequeña.",
        "The guild was not inserted; the plan changed meanwhile":
            "El gremio no se insertó; el plano cambió mientras tanto",
    },
    "GuildTemplateEditor": {
        "A bundled template cannot be changed; save it under a new ID.":
            "Una plantilla incluida no se puede cambiar; guárdala con un ID nuevo.",
        "The template file could not be written.": "No se pudo escribir el archivo de la plantilla.",
        "The template is not valid.": "La plantilla no es válida.",
    },
    "PlanSetup": {
        "This plan is, or already links, a season of that year in another file":
            "Este plano ya es la temporada de ese año o ya la vincula en otro archivo",
    },
    "PlantListsPanel": {
        "The file is not a plant list exported by this app.":
            "El archivo no es una lista de plantas exportada por esta aplicación.",
        "The file is too large to be a plant list.":
            "El archivo es demasiado grande para ser una lista de plantas.",
        "The list no longer exists.": "La lista ya no existe.",
    },
}

FR = {
    "Commands": {
        "Mark shopping item as needed": "Marquer l'article d'achat comme nécessaire",
    },
    "CompanionPanel": {
        "Permapeople credentials not configured — set them in Preferences → Online services":
            "Identifiants Permapeople non configurés : les renseigner dans Préférences → "
            "Services en ligne",
    },
    "FileActions": {
        "A selected layer is not in the file": "Un calque sélectionné n'est pas dans le fichier",
        "No file was chosen": "Aucun fichier n'a été choisi",
        "No supported entities found in the selected layers.":
            "Aucune entité prise en charge trouvée dans les calques sélectionnés.",
        "The file could not be opened as a plan": "Le fichier n'a pas pu être ouvert comme plan",
        "The file could not be read as a DXF drawing":
            "Le fichier n'a pas pu être lu comme dessin DXF",
        "The file could not be written": "Le fichier n'a pas pu être écrit",
        "The file is not a garden plan (.ogp) or no longer exists":
            "Le fichier n'est pas un plan de jardin (.ogp) ou n'existe plus",
        "The file no longer exists": "Le fichier n'existe plus",
        "That is a folder, not a file": "C'est un dossier, pas un fichier",
        "The folder does not exist": "Le dossier n'existe pas",
        "The garden year must be between {low} and {high}":
            "L'année du jardin doit être comprise entre {low} et {high}",
        "The open plan has unsaved changes": "Le plan ouvert contient des modifications non enregistrées",
        "The output width is outside the range the export allows":
            "La largeur de sortie est hors de la plage autorisée par l'export",
        "The picture would be too large to draw; lower the resolution or the width":
            "L'image serait trop grande pour être dessinée ; réduisez la résolution ou la largeur",
        "The resolution is outside the range the export allows":
            "La résolution est hors de la plage autorisée par l'export",
        "The scale factor is outside the range the import allows":
            "Le facteur d'échelle est hors de la plage autorisée par l'import",
    },
    "GardenPlannerApp": {
        "Another plan was opened while the picture was fetched; nothing changed.":
            "Un autre plan a été ouvert pendant la récupération de l'image ; rien n'a été modifié.",
        "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;All Files (*)":
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;Tous les fichiers (*)",
        "The fetched picture is larger than a plan's canvas can be; nothing changed. Choose a smaller area.":
            "L'image récupérée est plus grande que ce que peut être le canevas d'un plan ; rien "
            "n'a été modifié. Choisissez une zone plus petite.",
        "The guild was not inserted; the plan changed meanwhile":
            "La guilde n'a pas été insérée ; le plan a changé entre-temps",
    },
    "GuildTemplateEditor": {
        "A bundled template cannot be changed; save it under a new ID.":
            "Un modèle fourni ne peut pas être modifié ; enregistrez-le sous un nouvel ID.",
        "The template file could not be written.": "Le fichier du modèle n'a pas pu être écrit.",
        "The template is not valid.": "Le modèle n'est pas valide.",
    },
    "PlanSetup": {
        "This plan is, or already links, a season of that year in another file":
            "Ce plan est déjà la saison de cette année ou la lie déjà dans un autre fichier",
    },
    "PlantListsPanel": {
        "The file is not a plant list exported by this app.":
            "Le fichier n'est pas une liste de plantes exportée par cette application.",
        "The file is too large to be a plant list.":
            "Le fichier est trop volumineux pour être une liste de plantes.",
        "The list no longer exists.": "La liste n'existe plus.",
    },
}
