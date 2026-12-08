"""Collect descendant assets before routing their master onward."""

# CONFIG
MODULE = {
    "execution": "engine",
    "id": "collect",
    "name": "Sammelpunkt",
    "category": "Steuerung",
    "icon": "merge",
    "description": "Hält das Asset an, bis alle aus ihm entstandenen Assets erledigt sind.",
    "has_input": True,
    "outputs": [
        {"id": "success", "label": "Weiter", "description": "Alle entstandenen Assets sind erledigt"},
        {"id": "error", "label": "Fehler", "description": "Ein entstandenes Asset ist fehlgeschlagen"},
    ],
    "settings": [],
    "sort_order": 25,
}
