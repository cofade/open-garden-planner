"""German, Spanish and French targets for the journal refusals of the main window (#820).

Russian has no fill script: its targets are entered in the ``.ts`` file, as for every
other string, and ``update_translations.py`` keeps them.
"""

DE = {
    "SoilTestDialog": {
        "Replace laboratory readings?": "Laborwerte ersetzen?",
        "Saving on the Kit page removes the ppm readings of this laboratory record. Continue?":
            "Beim Speichern auf der Kit-Seite werden die ppm-Werte dieser Laborprobe entfernt. Fortfahren?",
        " [Kit]": " [Testkit]",
    },
    "GardenPlannerApp": {
        "That soil test is a laboratory record":
            "Diese Bodenprobe ist eine Laborprobe",
        "That soil test is no longer a laboratory record":
            "Diese Bodenprobe ist keine Laborprobe mehr",
        "Enter a pH or a kit level, within its scale, to save this as a kit record":
            "Geben Sie einen pH-Wert oder eine Testkit-Stufe innerhalb der Skala ein, um dies als Testkit-Eintrag zu speichern",
        "The date is in the future":
            "Das Datum liegt in der Zukunft",
        "This soil test changed while the editor was open. Close it and open the test again.":
            "Diese Bodenprobe wurde geändert, während der Editor geöffnet war. Schließen Sie ihn und öffnen Sie die Probe erneut.",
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
        "Replace laboratory readings?": "¿Reemplazar las lecturas de laboratorio?",
        "Saving on the Kit page removes the ppm readings of this laboratory record. Continue?":
            "Guardar en la página del kit elimina las lecturas en ppm de este registro de laboratorio. ¿Continuar?",
        " [Kit]": " [Kit]",
    },
    "GardenPlannerApp": {
        "That soil test is a laboratory record":
            "Este análisis de suelo es un registro de laboratorio",
        "That soil test is no longer a laboratory record":
            "Este análisis de suelo ya no es un registro de laboratorio",
        "Enter a pH or a kit level, within its scale, to save this as a kit record":
            "Introduzca un pH o un nivel del kit, dentro de su escala, para guardarlo como registro de kit",
        "The date is in the future":
            "La fecha está en el futuro",
        "This soil test changed while the editor was open. Close it and open the test again.":
            "Este análisis de suelo cambió mientras el editor estaba abierto. Ciérrelo y vuelva a abrirlo.",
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
        "Replace laboratory readings?": "Remplacer les valeurs de laboratoire ?",
        "Saving on the Kit page removes the ppm readings of this laboratory record. Continue?":
            "L'enregistrement sur la page du kit supprime les valeurs en ppm de ce relevé de laboratoire. Continuer ?",
        " [Kit]": " [Kit]",
    },
    "GardenPlannerApp": {
        "That soil test is a laboratory record":
            "Cette analyse de sol est un relevé de laboratoire",
        "That soil test is no longer a laboratory record":
            "Cette analyse de sol n'est plus un relevé de laboratoire",
        "Enter a pH or a kit level, within its scale, to save this as a kit record":
            "Saisissez un pH ou un niveau du kit, dans son échelle, pour l'enregistrer comme relevé de kit",
        "The date is in the future":
            "La date est dans le futur",
        "This soil test changed while the editor was open. Close it and open the test again.":
            "Cette analyse de sol a été modifiée pendant que l'éditeur était ouvert. Fermez-le et rouvrez l'analyse.",
        "The active layer is locked; unlock it to add a journal note":
            "Le calque actif est verrouillé ; déverrouillez-le pour ajouter une note de journal",
        "This journal pin is part of a group; ungroup it first":
            "Cette épingle de journal fait partie d'un groupe ; dissociez-la d'abord",
        "This journal pin is on a locked layer; unlock the layer first":
            "Cette épingle de journal se trouve sur un calque verrouillé ; déverrouillez d'abord le calque",
    },
}
