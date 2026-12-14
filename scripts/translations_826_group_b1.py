"""German, Spanish, French and Russian targets for the #826 group B1 strings.

The GUI's texts for the refusals of the operations that area B1 of the agent-parity
baseline routes the window's own writes through (the Layers panel, the Tasks tab, the
succession dialog, File > Save and Open, Find & Replace's layer Apply, the vertex
menus). ``RU`` is entered in
``open_garden_planner_ru.ts`` (Russian has no fill script); it is kept here as the reviewed
source of those entries.
"""

DE = {
    "GardenPlannerApp": {
        "The layer is no longer in the plan": "Die Ebene ist nicht mehr im Plan",
        "A layer name must contain at least one character":
            "Ein Ebenenname muss mindestens ein Zeichen enthalten",
        "The layer already looks like that": "Die Ebene ist bereits so eingestellt",
        "The layer is locked; unlock it before deleting it":
            "Die Ebene ist gesperrt; entsperren Sie sie, bevor Sie sie löschen",
        "A plan always keeps at least one layer": "Ein Plan behält immer mindestens eine Ebene",
        "The bed is no longer in the plan": "Das Beet ist nicht mehr im Plan",
    },
    "TasksView": {
        "A task needs a title": "Eine Aufgabe braucht einen Titel",
        "The due date is not a valid date": "Das Fälligkeitsdatum ist kein gültiges Datum",
        "The task is no longer in the plan": "Die Aufgabe ist nicht mehr im Plan",
        "The linked bed is no longer in the plan": "Das verknüpfte Beet ist nicht mehr im Plan",
    },
    "FileActions": {
        "The plan has no file yet; use Save As":
            "Der Plan hat noch keine Datei; verwenden Sie Speichern unter",
    },
    "FindReplacePanel": {
        "An object or the layer is no longer in the plan":
            "Ein Objekt oder die Ebene ist nicht mehr im Plan",
        "Moved {count} object(s) to the layer (skipped {members} inside groups and {locked} on locked layers)":
            "{count} Objekt(e) auf die Ebene verschoben ({members} in Gruppen und {locked} auf gesperrten Ebenen übersprungen)",
        "No matching object can change layer (skipped {members} inside groups and {locked} on locked layers)":
            "Kein passendes Objekt kann die Ebene wechseln ({members} in Gruppen und {locked} auf gesperrten Ebenen übersprungen)",
        "The matching objects are already on that layer":
            "Die passenden Objekte liegen bereits auf dieser Ebene",
    },
    "VertexHandle": {
        "A constraint holds an object that cannot follow the change; nothing changed":
            "Eine Bedingung hält ein Objekt, das der Änderung nicht folgen kann; nichts wurde geändert",
        "A constraint reaches into a group; remove it or ungroup first. Nothing changed":
            "Eine Bedingung reicht in eine Gruppe; entfernen Sie sie oder lösen Sie die Gruppe zuerst auf. Nichts wurde geändert",
        "That vertex is no longer on the shape":
            "Dieser Eckpunkt gehört nicht mehr zur Form",
        "The action was refused and nothing changed":
            "Die Aktion wurde abgelehnt, nichts wurde geändert",
        "The change would break a constraint that cannot be kept; nothing changed":
            "Die Änderung würde eine Bedingung verletzen, die sich nicht halten lässt; nichts wurde geändert",
        "The new vertex would lie too far outside the plan":
            "Der neue Eckpunkt läge zu weit außerhalb des Plans",
        "The shape already has as many vertices as it can take":
            "Die Form hat bereits so viele Eckpunkte, wie sie aufnehmen kann",
        "The shape cannot lose another vertex":
            "Die Form kann keinen weiteren Eckpunkt verlieren",
        "The shape is locked in place; unlock it to edit its vertices":
            "Die Form ist fixiert; heben Sie die Fixierung auf, um ihre Eckpunkte zu bearbeiten",
        "This shape has no vertices to edit":
            "Diese Form hat keine Eckpunkte zum Bearbeiten",
        "Two objects of the plan share one id; nothing changed":
            "Zwei Objekte des Plans haben dieselbe ID; nichts wurde geändert",
        # #1257: the midpoint click and vertex drag release run set_vertex.
        "The vertex is already there; nothing changed":
            "Der Eckpunkt liegt bereits dort; nichts wurde geändert",
        "A constraint holds that vertex; it cannot move there":
            "Eine Bedingung hält diesen Eckpunkt; er kann sich nicht dorthin bewegen",
    },
    "CurveControlHandle": {
        "Two objects of the plan share one id; nothing changed":
            "Zwei Objekte des Plans haben dieselbe ID; nichts wurde geändert",
        "This shape is not an arc or a bezier curve":
            "Diese Form ist kein Bogen und keine Bezierkurve",
        "The curve geometry does not match its kind; nothing changed":
            "Die Kurvengeometrie passt nicht zu ihrem Typ; nichts wurde geändert",
        "The curve geometry is incomplete; nothing changed":
            "Die Kurvengeometrie ist unvollständig; nichts wurde geändert",
        "The control point would lie too far outside the plan":
            "Der Kontrollpunkt läge zu weit außerhalb des Plans",
        "That arc would be too small to draw":
            "Dieser Bogen wäre zu klein zum Zeichnen",
        "Those three points lie on one straight line, so no arc passes through them":
            "Diese drei Punkte liegen auf einer Geraden, daher verläuft kein Bogen durch sie",
        "The curve's handles do not match its anchors; nothing changed":
            "Die Griffe der Kurve passen nicht zu ihren Ankerpunkten; nichts wurde geändert",
        "The curve already has that shape; nothing changed":
            "Die Kurve hat bereits diese Form; nichts wurde geändert",
    },
    "CanvasView": {
        'The bed or container holds a plant on a locked layer; unlock the layer first. Nothing was moved': 'Das Beet oder der Behälter enthält eine Pflanze auf einer gesperrten Ebene; entsperren Sie die Ebene zuerst. Nichts wurde verschoben',
        'The bed or container holds a plant on a locked layer; unlock the layer first, or keep the plants. Nothing was deleted': 'Das Beet oder der Behälter enthält eine Pflanze auf einer gesperrten Ebene; entsperren Sie die Ebene zuerst oder behalten Sie die Pflanzen. Nichts wurde gelöscht',
        "The copied objects' layer is locked; unlock it before pasting": 'Die Ebene der kopierten Objekte ist gesperrt; entsperren Sie sie vor dem Einfügen',
    },
}

ES = {
    "GardenPlannerApp": {
        "The layer is no longer in the plan": "La capa ya no está en el plano",
        "A layer name must contain at least one character":
            "El nombre de una capa debe tener al menos un carácter",
        "The layer already looks like that": "La capa ya está así",
        "The layer is locked; unlock it before deleting it":
            "La capa está bloqueada; desbloquéela antes de eliminarla",
        "A plan always keeps at least one layer": "Un plano siempre conserva al menos una capa",
        "The bed is no longer in the plan": "El bancal ya no está en el plano",
    },
    "TasksView": {
        "A task needs a title": "Una tarea necesita un título",
        "The due date is not a valid date": "La fecha de vencimiento no es una fecha válida",
        "The task is no longer in the plan": "La tarea ya no está en el plano",
        "The linked bed is no longer in the plan": "El bancal vinculado ya no está en el plano",
    },
    "FileActions": {
        "The plan has no file yet; use Save As":
            "El plano aún no tiene archivo; use Guardar como",
    },
    "FindReplacePanel": {
        "An object or the layer is no longer in the plan":
            "Un objeto o la capa ya no está en el plano",
        "Moved {count} object(s) to the layer (skipped {members} inside groups and {locked} on locked layers)":
            "Se movieron {count} objeto(s) a la capa (se omitieron {members} dentro de grupos y {locked} en capas bloqueadas)",
        "No matching object can change layer (skipped {members} inside groups and {locked} on locked layers)":
            "Ningún objeto coincidente puede cambiar de capa (se omitieron {members} dentro de grupos y {locked} en capas bloqueadas)",
        "The matching objects are already on that layer":
            "Los objetos coincidentes ya están en esa capa",
    },
    "VertexHandle": {
        "A constraint holds an object that cannot follow the change; nothing changed":
            "Una restricción sujeta un objeto que no puede seguir el cambio; no se cambió nada",
        "A constraint reaches into a group; remove it or ungroup first. Nothing changed":
            "Una restricción llega dentro de un grupo; elimínela o desagrupe primero. No se cambió nada",
        "That vertex is no longer on the shape":
            "Ese vértice ya no está en la forma",
        "The action was refused and nothing changed":
            "La acción se rechazó y no se cambió nada",
        "The change would break a constraint that cannot be kept; nothing changed":
            "El cambio rompería una restricción que no se puede mantener; no se cambió nada",
        "The new vertex would lie too far outside the plan":
            "El nuevo vértice quedaría demasiado lejos fuera del plano",
        "The shape already has as many vertices as it can take":
            "La forma ya tiene tantos vértices como puede admitir",
        "The shape cannot lose another vertex":
            "La forma no puede perder otro vértice",
        "The shape is locked in place; unlock it to edit its vertices":
            "La forma está fijada; desbloquéela para editar sus vértices",
        "This shape has no vertices to edit":
            "Esta forma no tiene vértices que editar",
        "Two objects of the plan share one id; nothing changed":
            "Dos objetos del plano comparten un id; no se cambió nada",
        # #1257: the midpoint click and vertex drag release run set_vertex.
        "The vertex is already there; nothing changed":
            "El vértice ya está ahí; no se cambió nada",
        "A constraint holds that vertex; it cannot move there":
            "Una restricción sujeta ese vértice; no puede moverse allí",
    },
    "CurveControlHandle": {
        "Two objects of the plan share one id; nothing changed":
            "Dos objetos del plano comparten un id; no se cambió nada",
        "This shape is not an arc or a bezier curve":
            "Esta forma no es un arco ni una curva Bézier",
        "The curve geometry does not match its kind; nothing changed":
            "La geometría de la curva no coincide con su tipo; no se cambió nada",
        "The curve geometry is incomplete; nothing changed":
            "La geometría de la curva está incompleta; no se cambió nada",
        "The control point would lie too far outside the plan":
            "El punto de control quedaría demasiado lejos fuera del plano",
        "That arc would be too small to draw":
            "Ese arco sería demasiado pequeño para dibujarlo",
        "Those three points lie on one straight line, so no arc passes through them":
            "Esos tres puntos están en una línea recta, así que ningún arco pasa por ellos",
        "The curve's handles do not match its anchors; nothing changed":
            "Los manejadores de la curva no coinciden con sus anclas; no se cambió nada",
        "The curve already has that shape; nothing changed":
            "La curva ya tiene esa forma; no se cambió nada",
    },
    "CanvasView": {
        'The bed or container holds a plant on a locked layer; unlock the layer first. Nothing was moved': 'El bancal o contenedor contiene una planta en una capa bloqueada; desbloquea la capa primero. No se movió nada',
        'The bed or container holds a plant on a locked layer; unlock the layer first, or keep the plants. Nothing was deleted': 'El bancal o contenedor contiene una planta en una capa bloqueada; desbloquea la capa primero o conserva las plantas. No se eliminó nada',
        "The copied objects' layer is locked; unlock it before pasting": 'La capa de los objetos copiados está bloqueada; desbloquéala antes de pegar',
    },
}

FR = {
    "GardenPlannerApp": {
        "The layer is no longer in the plan": "Le calque n'est plus dans le plan",
        "A layer name must contain at least one character":
            "Le nom d'un calque doit contenir au moins un caractère",
        "The layer already looks like that": "Le calque est déjà ainsi",
        "The layer is locked; unlock it before deleting it":
            "Le calque est verrouillé ; déverrouillez-le avant de le supprimer",
        "A plan always keeps at least one layer": "Un plan conserve toujours au moins un calque",
        "The bed is no longer in the plan": "La plate-bande n'est plus dans le plan",
    },
    "TasksView": {
        "A task needs a title": "Une tâche a besoin d'un titre",
        "The due date is not a valid date": "La date d'échéance n'est pas une date valide",
        "The task is no longer in the plan": "La tâche n'est plus dans le plan",
        "The linked bed is no longer in the plan": "La plate-bande liée n'est plus dans le plan",
    },
    "FileActions": {
        "The plan has no file yet; use Save As":
            "Le plan n'a pas encore de fichier ; utilisez Enregistrer sous",
    },
    "FindReplacePanel": {
        "An object or the layer is no longer in the plan":
            "Un objet ou le calque n'est plus dans le plan",
        "Moved {count} object(s) to the layer (skipped {members} inside groups and {locked} on locked layers)":
            "{count} objet(s) déplacé(s) sur le calque ({members} dans des groupes et {locked} sur des calques verrouillés ignorés)",
        "No matching object can change layer (skipped {members} inside groups and {locked} on locked layers)":
            "Aucun objet correspondant ne peut changer de calque ({members} dans des groupes et {locked} sur des calques verrouillés ignorés)",
        "The matching objects are already on that layer":
            "Les objets correspondants sont déjà sur ce calque",
    },
    "VertexHandle": {
        "A constraint holds an object that cannot follow the change; nothing changed":
            "Une contrainte retient un objet qui ne peut pas suivre la modification ; rien n'a changé",
        "A constraint reaches into a group; remove it or ungroup first. Nothing changed":
            "Une contrainte atteint l'intérieur d'un groupe ; supprimez-la ou dégroupez d'abord. Rien n'a changé",
        "That vertex is no longer on the shape":
            "Ce sommet ne fait plus partie de la forme",
        "The action was refused and nothing changed":
            "L'action a été refusée et rien n'a changé",
        "The change would break a constraint that cannot be kept; nothing changed":
            "La modification romprait une contrainte qui ne peut pas être maintenue ; rien n'a changé",
        "The new vertex would lie too far outside the plan":
            "Le nouveau sommet serait trop loin en dehors du plan",
        "The shape already has as many vertices as it can take":
            "La forme a déjà autant de sommets qu'elle peut en avoir",
        "The shape cannot lose another vertex":
            "La forme ne peut pas perdre un sommet de plus",
        "The shape is locked in place; unlock it to edit its vertices":
            "La forme est fixée ; déverrouillez-la pour modifier ses sommets",
        "This shape has no vertices to edit":
            "Cette forme n'a pas de sommets à modifier",
        "Two objects of the plan share one id; nothing changed":
            "Deux objets du plan partagent un même identifiant ; rien n'a changé",
        # #1257: the midpoint click and vertex drag release run set_vertex.
        "The vertex is already there; nothing changed":
            "Le sommet est déjà à cet endroit ; rien n'a changé",
        "A constraint holds that vertex; it cannot move there":
            "Une contrainte retient ce sommet ; il ne peut pas s'y déplacer",
    },
    "CurveControlHandle": {
        "Two objects of the plan share one id; nothing changed":
            "Deux objets du plan partagent un même identifiant ; rien n'a changé",
        "This shape is not an arc or a bezier curve":
            "Cette forme n'est pas un arc ni une courbe de Bézier",
        "The curve geometry does not match its kind; nothing changed":
            "La géométrie de la courbe ne correspond pas à son type ; rien n'a changé",
        "The curve geometry is incomplete; nothing changed":
            "La géométrie de la courbe est incomplète ; rien n'a changé",
        "The control point would lie too far outside the plan":
            "Le point de contrôle serait trop loin en dehors du plan",
        "That arc would be too small to draw":
            "Cet arc serait trop petit pour être dessiné",
        "Those three points lie on one straight line, so no arc passes through them":
            "Ces trois points sont alignés, aucun arc ne passe donc par eux",
        "The curve's handles do not match its anchors; nothing changed":
            "Les poignées de la courbe ne correspondent pas à ses ancres ; rien n'a changé",
        "The curve already has that shape; nothing changed":
            "La courbe a déjà cette forme ; rien n'a changé",
    },
    "CanvasView": {
        'The bed or container holds a plant on a locked layer; unlock the layer first. Nothing was moved': 'Le bancal ou le contenant contient une plante sur un calque verrouillé ; déverrouillez le calque d’abord. Rien n’a été déplacé',
        'The bed or container holds a plant on a locked layer; unlock the layer first, or keep the plants. Nothing was deleted': 'Le bancal ou le contenant contient une plante sur un calque verrouillé ; déverrouillez le calque d’abord ou conservez les plantes. Rien n’a été supprimé',
        "The copied objects' layer is locked; unlock it before pasting": 'Le calque des objets copiés est verrouillé ; déverrouillez-le avant de coller',
    },
}

RU = {
    "GardenPlannerApp": {
        "The layer is no longer in the plan": "Слоя больше нет в плане",
        "A layer name must contain at least one character":
            "Имя слоя должно содержать хотя бы один символ",
        "The layer already looks like that": "Слой уже такой",
        "The layer is locked; unlock it before deleting it":
            "Слой заблокирован; разблокируйте его перед удалением",
        "A plan always keeps at least one layer": "В плане всегда остаётся хотя бы один слой",
        "The bed is no longer in the plan": "Грядки больше нет в плане",
    },
    "TasksView": {
        "A task needs a title": "Задаче нужно название",
        "The due date is not a valid date": "Срок выполнения не является допустимой датой",
        "The task is no longer in the plan": "Задачи больше нет в плане",
        "The linked bed is no longer in the plan": "Связанной грядки больше нет в плане",
    },
    "FileActions": {
        "The plan has no file yet; use Save As":
            "У плана ещё нет файла; используйте «Сохранить как»",
    },
    "FindReplacePanel": {
        "An object or the layer is no longer in the plan":
            "Объект или слой больше не находится в плане",
        "Moved {count} object(s) to the layer (skipped {members} inside groups and {locked} on locked layers)":
            "Перемещено объектов на слой: {count} (пропущено в группах: {members}, на заблокированных слоях: {locked})",
        "No matching object can change layer (skipped {members} inside groups and {locked} on locked layers)":
            "Ни один найденный объект не может сменить слой (пропущено в группах: {members}, на заблокированных слоях: {locked})",
        "The matching objects are already on that layer":
            "Найденные объекты уже находятся на этом слое",
    },
    "VertexHandle": {
        "A constraint holds an object that cannot follow the change; nothing changed":
            "Ограничение удерживает объект, который не может следовать изменению; ничего не изменено",
        "A constraint reaches into a group; remove it or ungroup first. Nothing changed":
            "Ограничение затрагивает объект внутри группы; удалите его или сначала разгруппируйте. Ничего не изменено",
        "That vertex is no longer on the shape":
            "Эта вершина больше не принадлежит фигуре",
        "The action was refused and nothing changed":
            "Действие отклонено, ничего не изменено",
        "The change would break a constraint that cannot be kept; nothing changed":
            "Изменение нарушило бы ограничение, которое нельзя сохранить; ничего не изменено",
        "The new vertex would lie too far outside the plan":
            "Новая вершина оказалась бы слишком далеко за пределами плана",
        "The shape already has as many vertices as it can take":
            "У фигуры уже максимальное число вершин",
        "The shape cannot lose another vertex":
            "Фигура не может потерять ещё одну вершину",
        "The shape is locked in place; unlock it to edit its vertices":
            "Фигура закреплена; снимите закрепление, чтобы редактировать её вершины",
        "This shape has no vertices to edit":
            "У этой фигуры нет вершин для редактирования",
        "Two objects of the plan share one id; nothing changed":
            "Два объекта плана имеют один и тот же идентификатор; ничего не изменено",
        # #1257: the midpoint click and vertex drag release run set_vertex.
        "The vertex is already there; nothing changed":
            "Вершина уже находится здесь; ничего не изменено",
        "A constraint holds that vertex; it cannot move there":
            "Ограничение удерживает эту вершину; она не может переместиться туда",
    },
    "CurveControlHandle": {
        "Two objects of the plan share one id; nothing changed":
            "Два объекта плана имеют один и тот же идентификатор; ничего не изменено",
        "This shape is not an arc or a bezier curve":
            "Эта фигура не дуга и не кривая Безье",
        "The curve geometry does not match its kind; nothing changed":
            "Геометрия кривой не соответствует её типу; ничего не изменено",
        "The curve geometry is incomplete; nothing changed":
            "Геометрия кривой неполна; ничего не изменено",
        "The control point would lie too far outside the plan":
            "Контрольная точка оказалась бы слишком далеко за пределами плана",
        "That arc would be too small to draw":
            "Эта дуга была бы слишком мала для рисования",
        "Those three points lie on one straight line, so no arc passes through them":
            "Эти три точки лежат на одной прямой, поэтому дуга через них не проходит",
        "The curve's handles do not match its anchors; nothing changed":
            "Маркеры кривой не соответствуют её опорным точкам; ничего не изменено",
        "The curve already has that shape; nothing changed":
            "Кривая уже имеет такую форму; ничего не изменено",
    },
    "CanvasView": {
        'The bed or container holds a plant on a locked layer; unlock the layer first. Nothing was moved': 'Грядка или контейнер содержит растение на заблокированном слое; сначала разблокируйте слой. Ничего не перемещено',
        'The bed or container holds a plant on a locked layer; unlock the layer first, or keep the plants. Nothing was deleted': 'Грядка или контейнер содержит растение на заблокированном слое; сначала разблокируйте слой или оставьте растения. Ничего не удалено',
        "The copied objects' layer is locked; unlock it before pasting": 'Слой скопированных объектов заблокирован; разблокируйте его перед вставкой',
    },
}
