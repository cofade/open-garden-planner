"""German, Spanish and French targets for the network actions' GUI strings (#834).

Russian has no fill script: its targets are entered in the ``.ts`` file, as for every
other string, and ``update_translations.py`` keeps them.
"""

DE = {
    "Commands": {
        "Load satellite background": "Satellitenhintergrund laden",
    },
    "CompanionPanel": {
        "Fetching companion data from Permapeople…":
            "Begleitpflanzendaten werden von Permapeople abgerufen…",
        "Failed to fetch companion data from Permapeople. Check the connection and the keys in Preferences.":
            "Begleitpflanzendaten konnten nicht von Permapeople abgerufen werden. Prüfen Sie die "
            "Verbindung und die Schlüssel in den Einstellungen.",
    },
    "GardenPlannerApp": {
        "Satellite background": "Satellitenhintergrund",
        "The fetched satellite picture could not be loaded; nothing changed.":
            "Das abgerufene Satellitenbild konnte nicht geladen werden; nichts wurde geändert.",
        "The plant already has this species data": "Die Pflanze hat diese Artdaten bereits",
        "The species record is incomplete": "Der Arteintrag ist unvollständig",
    },
}

ES = {
    "Commands": {
        "Load satellite background": "Cargar fondo de satélite",
    },
    "CompanionPanel": {
        "Fetching companion data from Permapeople…":
            "Obteniendo datos de plantas compañeras de Permapeople…",
        "Failed to fetch companion data from Permapeople. Check the connection and the keys in Preferences.":
            "No se pudieron obtener los datos de plantas compañeras de Permapeople. Comprueba la "
            "conexión y las claves en Preferencias.",
    },
    "GardenPlannerApp": {
        "Satellite background": "Fondo de satélite",
        "The fetched satellite picture could not be loaded; nothing changed.":
            "No se pudo cargar la imagen de satélite obtenida; no se cambió nada.",
        "The plant already has this species data": "La planta ya tiene estos datos de especie",
        "The species record is incomplete": "El registro de la especie está incompleto",
    },
}

FR = {
    "Commands": {
        "Load satellite background": "Charger l'arrière-plan satellite",
    },
    "CompanionPanel": {
        "Fetching companion data from Permapeople…":
            "Récupération des plantes compagnes depuis Permapeople…",
        "Failed to fetch companion data from Permapeople. Check the connection and the keys in Preferences.":
            "Impossible de récupérer les plantes compagnes depuis Permapeople. Vérifiez la "
            "connexion et les clés dans les Préférences.",
    },
    "GardenPlannerApp": {
        "Satellite background": "Arrière-plan satellite",
        "The fetched satellite picture could not be loaded; nothing changed.":
            "L'image satellite récupérée n'a pas pu être chargée ; rien n'a été modifié.",
        "The plant already has this species data": "La plante a déjà ces données d'espèce",
        "The species record is incomplete": "La fiche de l'espèce est incomplète",
    },
}
