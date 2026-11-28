"""German, Spanish, French and Russian targets for the 3D backlog package.

Covers the lit-windows property (#806), the capture failure and memory notices (#809)
and the unseen agent engine's status notice (#736).

Russian has no fill script: its targets are entered in the ``.ts`` file when the
catalogs are updated. They are kept here so the four languages stay together.
"""

DE = {
    "Commands": {
        "windows lit at night": "nachts beleuchtete Fenster",
    },
    "PropertiesPanel": {
        "Windows:": "Fenster:",
        "Lit at night": "Nachts beleuchtet",
        "The 3D view shows this building's windows glowing warm at night, when the garden "
        "lights come on.":
            "Die 3D-Ansicht zeigt die Fenster dieses Gebäudes nachts warm leuchtend, "
            "wenn die Gartenbeleuchtung angeht.",
    },
    "TourDialog": {
        "There is not enough graphics memory for a video of this size right now. Choose a "
        "smaller size, or close other programs that use the graphics card.":
            "Für ein Video dieser Größe ist gerade nicht genug Grafikspeicher frei. Wählen Sie "
            "eine kleinere Größe oder schließen Sie andere Programme, die die Grafikkarte "
            "nutzen.",
    },
    "Workspace": {
        "An AI assistant is preparing a 3D picture…":
            "Ein KI-Assistent bereitet ein 3D-Bild vor…",
        "The graphics device was lost while the photo was taken, so it could miss parts of "
        "the garden. Nothing was saved; try again.":
            "Das Grafikgerät ging während der Aufnahme verloren, daher könnten Teile des "
            "Gartens fehlen. Es wurde nichts gespeichert; versuchen Sie es erneut.",
        "The graphics device was reset. A picture taken at that moment was not saved. If the "
        "3D view looks wrong, switch to Plan and back.":
            "Das Grafikgerät wurde zurückgesetzt. Ein Bild aus diesem Moment wurde nicht "
            "gespeichert. Wenn die 3D-Ansicht falsch aussieht, wechseln Sie zu Plan und "
            "zurück.",
        "There is not enough graphics memory for a photo right now. Close other programs "
        "that use the graphics card, or choose a smaller size. Nothing was saved.":
            "Für ein Foto ist gerade nicht genug Grafikspeicher frei. Schließen Sie andere "
            "Programme, die die Grafikkarte nutzen, oder wählen Sie eine kleinere Größe. Es "
            "wurde nichts gespeichert.",
        "There was not enough graphics memory for {asked}, so the photo was saved at {used}.":
            "Für {asked} war nicht genug Grafikspeicher frei, daher wurde das Foto in {used} "
            "gespeichert.",
    },
}

ES = {
    "Commands": {
        "windows lit at night": "ventanas iluminadas de noche",
    },
    "PropertiesPanel": {
        "Windows:": "Ventanas:",
        "Lit at night": "Iluminadas de noche",
        "The 3D view shows this building's windows glowing warm at night, when the garden "
        "lights come on.":
            "La vista 3D muestra las ventanas de este edificio con una luz cálida por la "
            "noche, cuando se encienden las luces del jardín.",
    },
    "TourDialog": {
        "There is not enough graphics memory for a video of this size right now. Choose a "
        "smaller size, or close other programs that use the graphics card.":
            "Ahora mismo no hay suficiente memoria gráfica para un vídeo de este tamaño. Elija "
            "un tamaño menor o cierre otros programas que usen la tarjeta gráfica.",
    },
    "Workspace": {
        "An AI assistant is preparing a 3D picture…":
            "Un asistente de IA está preparando una imagen 3D…",
        "The graphics device was lost while the photo was taken, so it could miss parts of "
        "the garden. Nothing was saved; try again.":
            "Se perdió el dispositivo gráfico mientras se tomaba la foto, así que podrían "
            "faltar partes del jardín. No se guardó nada; inténtelo de nuevo.",
        "The graphics device was reset. A picture taken at that moment was not saved. If the "
        "3D view looks wrong, switch to Plan and back.":
            "El dispositivo gráfico se reinició. No se guardó la imagen tomada en ese momento. "
            "Si la vista 3D se ve mal, cambie a Plano y vuelva.",
        "There is not enough graphics memory for a photo right now. Close other programs "
        "that use the graphics card, or choose a smaller size. Nothing was saved.":
            "Ahora mismo no hay suficiente memoria gráfica para una foto. Cierre otros "
            "programas que usen la tarjeta gráfica o elija un tamaño menor. No se guardó nada.",
        "There was not enough graphics memory for {asked}, so the photo was saved at {used}.":
            "No había suficiente memoria gráfica para {asked}, así que la foto se guardó a "
            "{used}.",
    },
}

FR = {
    "Commands": {
        "windows lit at night": "fenêtres éclairées la nuit",
    },
    "PropertiesPanel": {
        "Windows:": "Fenêtres :",
        "Lit at night": "Éclairées la nuit",
        "The 3D view shows this building's windows glowing warm at night, when the garden "
        "lights come on.":
            "La vue 3D montre les fenêtres de ce bâtiment éclairées d’une lumière chaude la "
            "nuit, quand l’éclairage du jardin s’allume.",
    },
    "TourDialog": {
        "There is not enough graphics memory for a video of this size right now. Choose a "
        "smaller size, or close other programs that use the graphics card.":
            "La mémoire graphique disponible ne suffit pas pour une vidéo de cette taille. "
            "Choisissez une taille plus petite ou fermez d’autres programmes qui utilisent la "
            "carte graphique.",
    },
    "Workspace": {
        "An AI assistant is preparing a 3D picture…":
            "Un assistant IA prépare une image 3D…",
        "The graphics device was lost while the photo was taken, so it could miss parts of "
        "the garden. Nothing was saved; try again.":
            "Le périphérique graphique a été perdu pendant la prise de la photo : des parties "
            "du jardin pourraient manquer. Rien n’a été enregistré ; réessayez.",
        "The graphics device was reset. A picture taken at that moment was not saved. If the "
        "3D view looks wrong, switch to Plan and back.":
            "Le périphérique graphique a été réinitialisé. Une image prise à ce moment n’a pas "
            "été enregistrée. Si la vue 3D semble incorrecte, passez en Plan puis revenez.",
        "There is not enough graphics memory for a photo right now. Close other programs "
        "that use the graphics card, or choose a smaller size. Nothing was saved.":
            "La mémoire graphique disponible ne suffit pas pour une photo. Fermez d’autres "
            "programmes qui utilisent la carte graphique ou choisissez une taille plus petite. "
            "Rien n’a été enregistré.",
        "There was not enough graphics memory for {asked}, so the photo was saved at {used}.":
            "La mémoire graphique ne suffisait pas pour {asked} : la photo a été enregistrée "
            "en {used}.",
    },
}

RU = {
    "Commands": {
        "windows lit at night": "окна, освещённые ночью",
    },
    "PropertiesPanel": {
        "Windows:": "Окна:",
        "Lit at night": "Освещены ночью",
        "The 3D view shows this building's windows glowing warm at night, when the garden "
        "lights come on.":
            "В 3D-виде окна этого здания ночью светятся тёплым светом, когда включается "
            "освещение сада.",
    },
    "TourDialog": {
        "There is not enough graphics memory for a video of this size right now. Choose a "
        "smaller size, or close other programs that use the graphics card.":
            "Сейчас недостаточно видеопамяти для видео такого размера. Выберите меньший "
            "размер или закройте другие программы, использующие видеокарту.",
    },
    "Workspace": {
        "An AI assistant is preparing a 3D picture…":
            "ИИ‑ассистент готовит 3D‑изображение…",
        "The graphics device was lost while the photo was taken, so it could miss parts of "
        "the garden. Nothing was saved; try again.":
            "Во время съёмки графическое устройство было потеряно, поэтому на снимке могут "
            "отсутствовать части сада. Ничего не сохранено; попробуйте ещё раз.",
        "The graphics device was reset. A picture taken at that moment was not saved. If the "
        "3D view looks wrong, switch to Plan and back.":
            "Графическое устройство было сброшено. Снимок, сделанный в этот момент, не "
            "сохранён. Если 3D-вид выглядит неправильно, переключитесь на План и обратно.",
        "There is not enough graphics memory for a photo right now. Close other programs "
        "that use the graphics card, or choose a smaller size. Nothing was saved.":
            "Сейчас недостаточно видеопамяти для снимка. Закройте другие программы, "
            "использующие видеокарту, или выберите меньший размер. Ничего не сохранено.",
        "There was not enough graphics memory for {asked}, so the photo was saved at {used}.":
            "Видеопамяти для {asked} не хватило, поэтому снимок сохранён в {used}.",
    },
}
