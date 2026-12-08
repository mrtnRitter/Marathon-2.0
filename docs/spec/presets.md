# Presets

Release A, Teil R2. Das Schema steht in [database.md](database.md) (`0002_presets`, `0006_release_a`); der Menüeintrag in [ui.md](ui.md).

## Modell

- Preset und Template sind ein Begriff. Ein Preset gehört genau einem Baustein (`module_type_id`) und enthält dessen vollständige Einstellungen (Standardwerte ergänzt) sowie `locked_keys`, die Liste der gesperrten Einstellungen (E17).
- Felder: Name, Beschreibung, Besitzer, Baustein, Einstellungen, gesperrte Einstellungen, Stand (`revision`, ab 1), Erstellungs- und Änderungszeit. Jede Änderung erhöht `revision` und legt den Stand in `preset_revisions` ab; alte Stände bleiben lesbar.
- Presets aus `0002` ohne Baustein bleiben erhalten (`module_type_id = NULL`, leere Einstellungen); sie sind in keinem Modul wählbar.
- Besitzer: Beim Anlegen durch einen Nutzer dieser Nutzer; durch einen Admin `null` (Anzeige „Admin“). Gelöschte Nutzer hinterlassen Presets ohne Besitzer.
- Ändern und Überschreiben dürfen Besitzer und Admins; andere speichern als neues Preset. Sperren und Freigeben von Einstellungen dürfen nur Admins.
- Kein Löschen von Presets in diesem Release.

## Sichtbarkeit

- Seite „Presets“ und `GET /api/v1/presets` ohne Filter: Admins sehen alle Presets, Nutzer nur die eigenen.
- Mit `module_type_id` (Auswahl im Modul): alle Presets dieses Bausteins, für jeden angemeldeten Nutzer.
- Ein einzelner Stand (`GET …/revisions/{revision}`) ist für jeden angemeldeten Nutzer lesbar, wenn das Preset einen Baustein hat; sonst nur für Besitzer und Admins.

## API

Eintrag (Liste und Antworten):

```json
{"id", "name", "description", "owner", "updated_at", "module_type_id", "module_type_name", "revision", "settings", "locked_keys"}
```

`owner` ist `{id, email, display_name}` oder `null`; `module_type_name` ist der Name des Bausteins oder `null`. Sortierung nach `name` mit `casefold()`, danach `id`.

- `GET /api/v1/presets[?module_type_id=…]` → `{"presets": [Eintrag]}`. Unbekannter Baustein im Filter: leere Liste.
- `POST /api/v1/presets` mit `{name, description = "", module_type_id = null, settings = {}, locked_keys = []}` → `201` mit dem Eintrag.
- `PUT /api/v1/presets/{id}` mit `{name, description = "", settings, locked_keys}` (optional `module_type_id`, muss gleich bleiben) → `200` mit dem Eintrag, `revision + 1`.
- `GET /api/v1/presets/{id}/revisions/{revision}` → `{"preset_id", "revision", "settings", "locked_keys"}`.

Prüfungen (Reihenfolge, wörtliche Texte):

| Fall | Status | Text |
|---|---|---|
| Name leer / > 100 Zeichen (getrimmt) | 422 | „Name fehlt“ / „Name ist zu lang (max. 100 Zeichen)“ |
| Beschreibung > 2000 Zeichen (getrimmt) | 422 | „Beschreibung ist zu lang (max. 2000 Zeichen)“ |
| Preset unbekannt (PUT, GET Stand) | 404 | „Preset nicht gefunden“ |
| Stand unbekannt | 404 | „Preset-Stand nicht gefunden“ |
| PUT durch Nicht-Besitzer ohne Admin | 403 | „Nur Besitzer und Admins dürfen dieses Preset ändern“ |
| Baustein unbekannt | 422 | „Unbekannter Baustein: {id}“ |
| Baustein beim PUT geändert | 422 | „Baustein eines Presets lässt sich nicht ändern“ |
| Ohne Baustein, aber Einstellungen oder Sperren | 422 | „Einstellungen brauchen einen Baustein“ |
| Schlüssel nicht in den Einstellungen des Bausteins (auch `_preset`) | 422 | „Unbekannte Einstellung: {key}“ |
| `validate_settings` meldet Fehler (erster Fehler in Reihenfolge der Einstellungen) | 422 | „{Label}: {Fehler}“ |
| `locked_keys` mit unbekanntem Schlüssel | 422 | „Unbekannte Einstellung: {key}“ |
| Nicht-Admin legt Sperren an oder ändert sie | 403 | „Nur Admins dürfen Einstellungen sperren“ |

`locked_keys` wird ohne Duplikate in der Reihenfolge der Einstellungen des Bausteins gespeichert. Überschreibt ein Nicht-Admin ein Preset, bleiben die bisherigen Sperren unverändert, wenn er `locked_keys` unverändert mitsendet.

## Preset im Workflow-Modul

- Ein Modul mit Preset trägt in seinen Einstellungen den reservierten Schlüssel `_preset = {"id": str, "revision": int}`. Bausteine ignorieren unbekannte Schlüssel; Jobs erhalten die Einstellungen unverändert.
- Speichern des Graphen: Für jedes Modul mit `_preset` muss das Preset existieren („Preset nicht gefunden: {Modulname}“), zum Baustein passen („Preset passt nicht zum Baustein: {Modulname}“) und der Stand existieren („Preset-Stand nicht gefunden: {Modulname}“); eine andere Form von `_preset` ergibt „Preset-Angabe ungültig: {Modulname}“ (alle `422`). Die gesperrten Einstellungen dieses Stands werden mit dessen Werten überschrieben, für jeden Nutzer.
- `GET …/graph` liefert je Modul `preset`: `{id, name, revision, current_revision, locked_keys}` (`locked_keys` des Stands im Modul) oder `null`.
- Geänderte Presets werden nicht automatisch übernommen (F7). Ist `current_revision > revision`, zeigt das Modul „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“. Übernehmen: Jede Einstellung des neuen Stands, die dort gesperrt ist oder deren Wert im Modul noch dem alten Stand entspricht, erhält den neuen Wert; übrige behalten den Wert des Moduls; `_preset.revision` wird der neue Stand. Erst „Speichern“ des Workflows schreibt die Änderung.

## Oberfläche

- Seite „Presets“ (Route `/presets`, Icon `presets`, direkt nach „Workflows“): Aktion „Neues Preset“, Spalten „Name“, „Baustein“ (Name oder „–“), „Beschreibung“, „Besitzer“, „Geändert“; ohne Einträge „Noch keine Presets“. Das Panel „Neues Preset“ bleibt (Name, Beschreibung; Anlegen ohne Baustein).
- Seite „Module“ (Route `/modules`, Icon `module`, nur für Admins, in „Übersicht“ direkt nach „Presets“): links alle Bausteine nach Kategorie und Name; rechts für den gewählten Baustein Beschreibung, Tabelle der Einstellungen („Einstellung“, „Typ“, „Standard“) und Tabelle der Presets („Name“, „Besitzer“, „Stand“, „Geändert“) mit „Neues Preset“. Ein Preset öffnet ein Seitenpanel mit „Name“, „Beschreibung“ und dem Einstellungsformular des Bausteins; jede Einstellung hat einen Schalter „Gesperrt“. Schaltflächen „Anlegen“ bzw. „Speichern“ und „Abbrechen“; API-Fehler am Feld bzw. über dem Formular, Eingaben bleiben erhalten.
- Modul im Workflow: oben im Einstellungsformular das Feld „Preset“ mit „Kein Preset“ und allen Presets des Bausteins. Auswahl eines Presets übernimmt alle seine Einstellungen und setzt `_preset`; „Kein Preset“ entfernt `_preset` und behält die Werte. Gesperrte Einstellungen sind für Nutzer unsichtbar; Admins sehen sie schreibgeschützt mit dem Hinweis „Im Preset gesperrt“.
- „Als Preset speichern“ (nur im Bearbeitungsmodus) öffnet ein Panel mit „Name“, „Beschreibung“ und „Speichern als“: „Neues Preset“ oder „{Name} überschreiben“ für jedes Preset dieses Bausteins, das der Nutzer ändern darf. Gespeichert werden die Einstellungen ohne `_preset`; neue Presets ohne Sperren, beim Überschreiben bleiben die Sperren. Danach trägt das Modul `_preset` mit dem gespeicherten Stand.
- Listen aktualisieren sich über den Live-Kanal (`presets`).

## Abnahmekriterien

- Ein Admin legt auf „Module“ ein Preset für „Transcode“ an und sperrt eine Einstellung; ein Nutzer wählt es im Modul, sieht die gesperrte Einstellung nicht und kann die freien ändern; Speichern überschreibt einen manipulierten gesperrten Wert mit dem Wert des Stands.
- Ändert der Admin das Preset, zeigt der Workflow den Hinweis; „Übernehmen“ behält geänderte freie Werte.
- Nutzer sehen auf „Presets“ nur ihre eigenen Presets; Admins alle.
