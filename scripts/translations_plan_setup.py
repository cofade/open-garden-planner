"""German, Spanish and French targets for the plan-setup strings (#833).

The undo labels of the location, the canvas size, the guides and the background image,
the background image's opacity prompt, and the status texts of the plan-setup operations'
refusals. ``RU`` is entered in ``open_garden_planner_ru.ts`` (Russian has no fill script);
it is kept here as the reviewed source of those entries.
"""

DE = {
    "BackgroundImageItem": {
        "Opacity (0-100%):": "Deckkraft (0-100 %):",
        "Set Image Opacity": "Bilddeckkraft festlegen",
    },
    "Commands": {
        "Calibrate background image": "Hintergrundbild kalibrieren",
        "Change background image": "Hintergrundbild ändern",
        "Change guides": "Führungslinien ändern",
        "Clear garden location": "Gartenstandort entfernen",
        "Lock background image": "Hintergrundbild sperren",
        "Resize canvas": "Leinwandgröße ändern",
        "Set background image opacity": "Deckkraft des Hintergrundbilds festlegen",
        "Set garden location": "Gartenstandort festlegen",
        "Unlock background image": "Hintergrundbild entsperren",
        "background image": "Hintergrundbild",
    },
    "PlanSetup": {
        "A season needs its own file; choose a different name":
            "Eine Saison braucht eine eigene Datei; wählen Sie einen anderen Namen",
        "Distance must be positive": "Abstand muss positiv sein",
        "Pick two different points": "Wählen Sie zwei verschiedene Punkte",
        "That is not a file": "Das ist keine Datei",
        "The canvas size must be between {low} and {high}":
            "Die Leinwandgröße muss zwischen {low} und {high} liegen",
        "The file no longer exists": "Die Datei existiert nicht mehr",
        "The folder does not exist": "Der Ordner existiert nicht",
        "The image could not be loaded": "Das Bild konnte nicht geladen werden",
        "The image is locked; unlock it before moving it":
            "Das Bild ist gesperrt; entsperren Sie es, bevor Sie es verschieben",
        "The image is no longer in the plan": "Das Bild ist nicht mehr im Plan",
        "The season file could not be written": "Die Saisondatei konnte nicht geschrieben werden",
        "The season year must be between {low} and {high}":
            "Das Saisonjahr muss zwischen {low} und {high} liegen",
        "The value is not a usable number": "Der Wert ist keine brauchbare Zahl",
        "Use a PNG, JPG, TIFF or BMP image": "Verwenden Sie ein PNG-, JPG-, TIFF- oder BMP-Bild",
    },
}

ES = {
    "BackgroundImageItem": {
        "Opacity (0-100%):": "Opacidad (0-100 %):",
        "Set Image Opacity": "Establecer la opacidad de la imagen",
    },
    "Commands": {
        "Calibrate background image": "Calibrar la imagen de fondo",
        "Change background image": "Cambiar la imagen de fondo",
        "Change guides": "Cambiar las guías",
        "Clear garden location": "Quitar la ubicación del huerto",
        "Lock background image": "Bloquear la imagen de fondo",
        "Resize canvas": "Cambiar el tamaño del lienzo",
        "Set background image opacity": "Establecer la opacidad de la imagen de fondo",
        "Set garden location": "Establecer la ubicación del huerto",
        "Unlock background image": "Desbloquear la imagen de fondo",
        "background image": "imagen de fondo",
    },
    "PlanSetup": {
        "A season needs its own file; choose a different name":
            "Una temporada necesita su propio archivo; elige otro nombre",
        "Distance must be positive": "La distancia debe ser positiva",
        "Pick two different points": "Elige dos puntos diferentes",
        "That is not a file": "Eso no es un archivo",
        "The canvas size must be between {low} and {high}":
            "El tamaño del lienzo debe estar entre {low} y {high}",
        "The file no longer exists": "El archivo ya no existe",
        "The folder does not exist": "La carpeta no existe",
        "The image could not be loaded": "No se pudo cargar la imagen",
        "The image is locked; unlock it before moving it":
            "La imagen está bloqueada; desbloquéala antes de moverla",
        "The image is no longer in the plan": "La imagen ya no está en el plan",
        "The season file could not be written":
            "No se pudo escribir el archivo de la temporada",
        "The season year must be between {low} and {high}":
            "El año de la temporada debe estar entre {low} y {high}",
        "The value is not a usable number": "El valor no es un número utilizable",
        "Use a PNG, JPG, TIFF or BMP image": "Usa una imagen PNG, JPG, TIFF o BMP",
    },
}

FR = {
    "BackgroundImageItem": {
        "Opacity (0-100%):": "Opacité (0-100 %) :",
        "Set Image Opacity": "Définir l’opacité de l’image",
    },
    "Commands": {
        "Calibrate background image": "Étalonner l’image d’arrière-plan",
        "Change background image": "Modifier l’image d’arrière-plan",
        "Change guides": "Modifier les guides",
        "Clear garden location": "Supprimer la position du jardin",
        "Lock background image": "Verrouiller l’image d’arrière-plan",
        "Resize canvas": "Redimensionner le plan",
        "Set background image opacity": "Définir l’opacité de l’image d’arrière-plan",
        "Set garden location": "Définir la position du jardin",
        "Unlock background image": "Déverrouiller l’image d’arrière-plan",
        "background image": "image d’arrière-plan",
    },
    "PlanSetup": {
        "A season needs its own file; choose a different name":
            "Une saison a besoin de son propre fichier ; choisissez un autre nom",
        "Distance must be positive": "La distance doit être positive",
        "Pick two different points": "Choisissez deux points différents",
        "That is not a file": "Ce n’est pas un fichier",
        "The canvas size must be between {low} and {high}":
            "Les dimensions du plan doivent être comprises entre {low} et {high}",
        "The file no longer exists": "Le fichier n’existe plus",
        "The folder does not exist": "Le dossier n’existe pas",
        "The image could not be loaded": "L’image n’a pas pu être chargée",
        "The image is locked; unlock it before moving it":
            "L’image est verrouillée ; déverrouillez-la avant de la déplacer",
        "The image is no longer in the plan": "L’image n’est plus dans le plan",
        "The season file could not be written":
            "Le fichier de la saison n’a pas pu être écrit",
        "The season year must be between {low} and {high}":
            "L’année de la saison doit être comprise entre {low} et {high}",
        "The value is not a usable number": "La valeur n’est pas un nombre utilisable",
        "Use a PNG, JPG, TIFF or BMP image": "Utilisez une image PNG, JPG, TIFF ou BMP",
    },
}

RU = {
    "BackgroundImageItem": {
        "Opacity (0-100%):": "Непрозрачность (0-100 %):",
        "Set Image Opacity": "Задать непрозрачность изображения",
    },
    "Commands": {
        "Calibrate background image": "Откалибровать фоновое изображение",
        "Change background image": "Изменить фоновое изображение",
        "Change guides": "Изменить направляющие",
        "Clear garden location": "Удалить местоположение сада",
        "Lock background image": "Заблокировать фоновое изображение",
        "Resize canvas": "Изменить размер холста",
        "Set background image opacity": "Задать непрозрачность фонового изображения",
        "Set garden location": "Задать местоположение сада",
        "Unlock background image": "Разблокировать фоновое изображение",
        "background image": "фоновое изображение",
    },
    "PlanSetup": {
        "A season needs its own file; choose a different name":
            "Сезону нужен собственный файл; выберите другое имя",
        "Distance must be positive": "Расстояние должно быть положительным",
        "Pick two different points": "Выберите две разные точки",
        "That is not a file": "Это не файл",
        "The canvas size must be between {low} and {high}":
            "Размер холста должен быть от {low} до {high}",
        "The file no longer exists": "Файл больше не существует",
        "The folder does not exist": "Папка не существует",
        "The image could not be loaded": "Не удалось загрузить изображение",
        "The image is locked; unlock it before moving it":
            "Изображение заблокировано; разблокируйте его перед перемещением",
        "The image is no longer in the plan": "Изображения больше нет в плане",
        "The season file could not be written": "Не удалось записать файл сезона",
        "The season year must be between {low} and {high}":
            "Год сезона должен быть от {low} до {high}",
        "The value is not a usable number": "Значение не является допустимым числом",
        "Use a PNG, JPG, TIFF or BMP image": "Используйте изображение PNG, JPG, TIFF или BMP",
    },
}
