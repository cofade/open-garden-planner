"""German, Spanish and French targets for the Arizona lower-desert set (#1042 part 2).

Common names are translatable keys (context ``GalleryData``, binding ``bundled_names``);
the two credit strings sit in the Data Sources dialog. Russian has no fill script: its
targets are entered in the ``.ts`` file and ``update_translations.py`` keeps them.
"""

_SPECIES_SOURCE = "<li><b>Species database</b> — RHS, Cornell University, Royal Botanic Gardens Kew, USDA/GRIN-Global, University of Minnesota, Oregon State University (all species except the Arizona lower-desert set below)</li>"
_ARIZONA_SOURCE = "<li><b>Arizona lower-desert species</b> — 41 records hand-compiled by a contributor. Soil pH, hardiness zone, mature size, water, pollination and days to maturity are cited per species (University of Arizona Extension, Arizona-Sonora Desert Museum, Arizona Municipal Water Users Association, USDA PLANTS, a few other extension pages) or marked uncertain; all other fields are not verified against a cited reference. Nitrogen-fixer functions cite their own sources (docs: PROVENANCE.md).</li>"

# source name: (German, Spanish, French)
_NAMES = {
    "Pomegranate": ["Granatapfel", "Granado", "Grenadier"],
    "Date Palm": ["Dattelpalme", "Palmera datilera", "Palmier dattier"],
    "Jujube": ["Jujube", "Azufaifo", "Jujubier"],
    "Loquat": ["Wollmispel", "Níspero japonés", "Néflier du Japon"],
    "Grapefruit Tree": ["Grapefruitbaum", "Toronjo", "Pamplemoussier"],
    "Lime Tree": ["Limettenbaum", "Limero", "Limettier"],
    "Mandarin Tree": ["Mandarinenbaum", "Mandarino", "Mandarinier"],
    "Apricot Tree": ["Aprikosenbaum", "Albaricoquero", "Abricotier"],
    "Velvet Mesquite": ["Samt-Mesquite", "Mezquite aterciopelado", "Mesquite velouté"],
    "Prickly Pear": ["Feigenkaktus", "Chumbera", "Figuier de Barbarie"],
    "Saguaro": ["Saguaro", "Saguaro", "Saguaro"],
    "Tipu Tree": ["Tipubaum", "Tipa", "Tipuana"],
    "Orchid Tree": ["Orchideenbaum", "Árbol orquídea", "Arbre orchidée"],
    "Neem": ["Niembaum", "Nim", "Margousier"],
    "Oleander": ["Oleander", "Adelfa", "Laurier-rose"],
    "Blue Palo Verde": ["Blauer Palo Verde", "Palo verde azul", "Palo verde bleu"],
    "Desert Ironwood": ["Wüsten-Eisenholz", "Palo fierro", "Bois de fer du désert"],
    "Sweet Acacia": ["Süßakazie", "Acacia aromática", "Acacia de Farnèse"],
    "Desert Willow": ["Wüstenweide", "Sauce del desierto", "Saule du désert"],
    "Mexican Fan Palm": ["Mexikanische Fächerpalme", "Palmera mexicana de abanico", "Palmier éventail du Mexique"],
    "Texas Sage": ["Texas-Salbei", "Salvia de Texas", "Sauge du Texas"],
    "Red Bird of Paradise": ["Roter Paradiesvogelstrauch", "Ave del paraíso roja", "Oiseau de paradis rouge"],
    "Yellow Bells": ["Gelbe Trompetenblume", "Tronadora", "Clochettes jaunes"],
    "Bougainvillea": ["Bougainvillea", "Bugambilia", "Bougainvillée"],
    "Red Yucca": ["Rote Yucca", "Yuca roja", "Yucca rouge"],
    "Century Plant": ["Amerikanische Agave", "Pita", "Agave d'Amérique"],
    "Parry Agave": ["Parrys Agave", "Agave de Parry", "Agave de Parry"],
    "Aloe Vera": ["Echte Aloe", "Aloe vera", "Aloe vera"],
    "Creosote Bush": ["Kreosotbusch", "Gobernadora", "Créosotier"],
    "Jojoba": ["Jojoba", "Jojoba", "Jojoba"],
    "Brittlebush": ["Brittlebush", "Incienso", "Encelia farineux"],
    "Golden Barrel Cactus": ["Goldkugelkaktus", "Cacto barril dorado", "Coussin de belle-mère"],
    "Lantana": ["Wandelröschen", "Lantana", "Lantanier"],
    "Moringa": ["Meerrettichbaum", "Moringa", "Moringa"],
    "Okra": ["Okra", "Okra", "Gombo"],
    "Cowpea": ["Augenbohne", "Caupí", "Niébé"],
    "Tepary Bean": ["Tepary-Bohne", "Frijol tépari", "Haricot tépari"],
    "Roselle": ["Roselle", "Flor de Jamaica", "Roselle"],
    "Jicama": ["Jicama", "Jícama", "Jicama"],
    "Mustard Greens": ["Blattsenf", "Mostaza de hoja", "Moutarde en feuilles"],
    "Butternut Squash": ["Butternut-Kürbis", "Calabaza butternut", "Courge butternut"],
}

DE = {
    "GalleryData": {k: v[0] for k, v in _NAMES.items()},
    "GardenPlannerApp": {
        _SPECIES_SOURCE: "<li><b>Artendatenbank</b> — RHS, Cornell University, Royal Botanic Gardens Kew, USDA/GRIN-Global, University of Minnesota, Oregon State University (alle Arten außer den Arten der Tiefwüste Arizonas, siehe unten)</li>",
        _ARIZONA_SOURCE: "<li><b>Arten der Tiefwüste Arizonas</b> — 41 Datensätze, von einem Mitwirkenden zusammengestellt. Boden-pH, Winterhärtezone, Endgröße, Wasserbedarf, Bestäubung und Tage bis zur Reife sind je Art belegt (University of Arizona Extension, Arizona-Sonora Desert Museum, Arizona Municipal Water Users Association, USDA PLANTS, einige weitere Extension-Seiten) oder als unsicher markiert; alle übrigen Felder sind nicht anhand einer zitierten Quelle geprüft. Die Angaben zur Stickstofffixierung nennen ihre eigenen Quellen (Dokumentation: PROVENANCE.md).</li>",
    },
}

ES = {
    "GalleryData": {k: v[1] for k, v in _NAMES.items()},
    "GardenPlannerApp": {
        _SPECIES_SOURCE: "<li><b>Base de datos de especies</b> — RHS, Universidad de Cornell, Real Jardín Botánico de Kew, USDA/GRIN-Global, Universidad de Minnesota, Universidad Estatal de Oregón (todas las especies salvo las del desierto bajo de Arizona, ver abajo)</li>",
        _ARIZONA_SOURCE: "<li><b>Especies del desierto bajo de Arizona</b> — 41 registros recopilados a mano por un colaborador. El pH del suelo, la zona de rusticidad, el tamaño adulto, el agua, la polinización y los días hasta la madurez están citados por especie (University of Arizona Extension, Arizona-Sonora Desert Museum, Arizona Municipal Water Users Association, USDA PLANTS, algunas otras páginas de extensión) o marcados como inciertos; el resto de los campos no se ha verificado con una fuente citada. Las funciones de fijación de nitrógeno citan sus propias fuentes (docs: PROVENANCE.md).</li>",
    },
}

FR = {
    "GalleryData": {k: v[2] for k, v in _NAMES.items()},
    "GardenPlannerApp": {
        _SPECIES_SOURCE: "<li><b>Base des espèces</b> — RHS, Cornell University, Royal Botanic Gardens Kew, USDA/GRIN-Global, University of Minnesota, Oregon State University (toutes les espèces sauf celles du bas désert d'Arizona, voir ci-dessous)</li>",
        _ARIZONA_SOURCE: "<li><b>Espèces du bas désert d'Arizona</b> — 41 fiches compilées à la main par un contributeur. Le pH du sol, la zone de rusticité, la taille adulte, les besoins en eau, la pollinisation et les jours jusqu'à maturité sont cités par espèce (University of Arizona Extension, Arizona-Sonora Desert Museum, Arizona Municipal Water Users Association, USDA PLANTS, quelques autres pages d'extension) ou marqués comme incertains ; les autres champs ne sont pas vérifiés par une source citée. Les fonctions de fixation de l'azote citent leurs propres sources (docs : PROVENANCE.md).</li>",
    },
}

# Russian is entered in open_garden_planner_ru.ts (no fill script); kept here so the languages stay together.
RU_ARIZONA_SOURCE = (
    """<li><b>Виды нижней пустыни Аризоны</b> — 41 запись, составленная вручную участником проекта. pH почвы, зона зимостойкости, размер взрослого растения, потребность в воде, опыление и срок созревания подтверждены источниками для каждого вида (University of Arizona Extension, Arizona-Sonora Desert Museum, Arizona Municipal Water Users Association, USDA PLANTS, несколько других страниц Extension) или помечены как неопределённые; остальные поля не проверены по цитируемому источнику. Функции азотфиксации ссылаются на собственные источники (документация: PROVENANCE.md).</li>"""
)
