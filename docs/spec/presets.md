# Presets und Varianten

Release A (R2) und Release B (B1). Schema: [database.md](database.md) (`0002_presets`, `0006_release_a`, `0007_release_b`); Oberfläche unten und in [ui.md](ui.md).

## Modell

- Ein Preset gehört genau einem Baustein (`module_type_id`) und enthält dessen vollständige Einstellungen (Standardwerte ergänzt), `locked_keys` (gesperrt: sichtbar, nicht änderbar) und `hidden_keys` (ausgeblendet: für Nutzer unsichtbar und immer gesperrt). Wirksam gesperrt ist `locked_keys ∪ hidden_keys`. Beide Listen werden ohne Duplikate in der Reihenfolge der Einstellungen des Bausteins gespeichert.
- **Variante:** Baustein + Preset. Jedes sichtbare Preset steht als eigener Eintrag in der Palette; die Art des Bausteins ist nie veränderbar (Martin).
- Bausteine ohne Einstellungen haben kein Preset: Sie stehen als einfacher Eintrag in der Palette, und jeder Nutzer mit Bearbeitungsrecht darf ihre Module ohne `_preset` speichern.
- **Standard:** Jeder Baustein mit Einstellungen hat genau ein Preset „Standard“ (`is_standard = true`) mit allen Standardwerten und ohne Sperren. `sync_module_types()` legt fehlende an (Besitzer Admin, Stand 1) und gibt sie beim Anlegen für „Alle“ zur Verwendung frei. „Standard“ lässt sich nicht löschen und nicht umbenennen; Sperren und Ausblenden sind dort nicht erlaubt; die Werte dürfen Admins ändern.
- Felder: Name, Beschreibung, Besitzer, Baustein, Einstellungen, `locked_keys`, `hidden_keys`, `is_standard`, Stand (`revision`), `deleted_at`, Erstellungs- und Änderungszeit. Jede Änderung erhöht `revision` und legt den Stand (Einstellungen, beide Listen) in `preset_revisions` ab.
- Presets aus `0002` ohne Baustein bleiben erhalten und sind nirgends wählbar.

## Rechte und Sichtbarkeit

- Anlegen, Ändern, Sperren, Ausblenden, Teilen, Löschen und Wiederherstellen: nur Admins. Neue Presets haben keinen Nutzer-Besitzer (Anzeige „Admin“).
- Nutzer verwenden nur Varianten: Sie sehen ein Preset, wenn es einen Baustein hat, nicht gelöscht ist und sie Besitzer sind (Presets aus Release A) oder es für sie oder für „Alle“ freigegeben ist. Admins sehen alle nicht gelöschten Presets.
- Teilen erlaubt nur die Verwendung, nie die Änderung; nur Admins teilen, Empfänger können nicht weiterteilen.
- Migration `0007`: bestehende Presets mit Baustein und ohne Nutzer-Besitzer werden für „Alle“ zur Verwendung freigegeben (bisher waren sie für alle wählbar).

## API

Eintrag: `{"id", "name", "description", "owner", "updated_at", "module_type_id", "module_type_name", "revision", "settings", "locked_keys", "hidden_keys", "is_standard"}`. Sortierung: je Baustein „Standard“ zuerst, dann `name` mit `casefold()`, danach `id`.

- `GET /api/v1/presets[?module_type_id=…]` → `{"presets": [Eintrag]}` nach Sichtbarkeit; unbekannter Baustein: leere Liste.
- `POST /api/v1/presets` (Admin) mit `{name, description = "", module_type_id, settings = {}, locked_keys = [], hidden_keys = []}` → `201`.
- `PUT /api/v1/presets/{id}` (Admin) mit `{name, description = "", settings, locked_keys, hidden_keys}` (optional `module_type_id`, muss gleich bleiben) → `200`, `revision + 1`.
- `DELETE /api/v1/presets/{id}` (Admin) → `204`, setzt `deleted_at` (Papierkorb).
- `GET /api/v1/presets/{id}/revisions/{revision}` → `{"preset_id", "revision", "settings", "locked_keys", "hidden_keys"}` für sichtbare Presets und für Presets, die ein Modul eines lesbaren Workflows trägt.
- Freigaben: `GET`/`PUT /api/v1/access/preset/{id}/shares` (Admin) wie bei Workflows ([access.md](access.md)), Stufe nur `use`.
- Papierkorb: `GET /api/v1/trash` listet auch Presets (`object_type = "preset"`); `POST /api/v1/trash/preset/{id}/restore` stellt wieder her; die Aufbewahrungsfrist und das endgültige Entfernen gelten wie bei Workflows. Endgültiges Löschen ist auch über `DELETE /api/v1/trash/preset/{id}` möglich (siehe [workflows.md](workflows.md)).

Prüfungen (Reihenfolge, wörtliche Texte; bestehende Fälle aus Release A bleiben):

| Fall | Status | Text |
|---|---|---|
| Nicht-Admin bei POST, PUT, DELETE, Freigaben | 403 | „Nur für Admins“ |
| Name leer / > 100 Zeichen (getrimmt) | 422 | „Name fehlt“ / „Name ist zu lang (max. 100 Zeichen)“ |
| Beschreibung > 2000 Zeichen | 422 | „Beschreibung ist zu lang (max. 2000 Zeichen)“ |
| Preset unbekannt oder gelöscht (PUT, DELETE, Stand) | 404 | „Preset nicht gefunden“ |
| Stand unbekannt | 404 | „Preset-Stand nicht gefunden“ |
| Baustein fehlt beim Anlegen | 422 | „Baustein fehlt“ |
| Baustein unbekannt / geändert | 422 | „Unbekannter Baustein: {id}“ / „Baustein eines Presets lässt sich nicht ändern“ |
| Schlüssel nicht in den Einstellungen des Bausteins (auch `_preset`, `_layout`) | 422 | „Unbekannte Einstellung: {key}“ |
| `validate_settings` meldet Fehler | 422 | „{Label}: {Fehler}“ |
| `locked_keys` oder `hidden_keys` mit unbekanntem Schlüssel | 422 | „Unbekannte Einstellung: {key}“ |
| „Standard“: Name geändert / Sperren oder Ausblenden / Löschen | 422 / 422 / 409 | „„Standard“ lässt sich nicht umbenennen“ / „Im Preset „Standard“ sind alle Einstellungen frei“ / „„Standard“ lässt sich nicht löschen“ |
| zweites „Standard“ für einen Baustein | 409 | „Baustein hat bereits ein Standard-Preset“ |
| Freigabe mit anderer Stufe als `use` | 422 | „Ungültige Freigabestufe: {access}“ |

## Preset im Workflow-Modul

- Ein Modul mit Preset trägt `_preset = {"id": str, "revision": int}`. `_layout` ([ui.md](ui.md)) ist ebenfalls reserviert; Bausteine ignorieren beide.
- Speichern des Graphen (alle `422`, Texte mit Modulname):
  - `_preset` anderer Form: „Preset-Angabe ungültig: {Modulname}“; Preset passt nicht zum Baustein: „Preset passt nicht zum Baustein: {Modulname}“; Stand fehlt bei vorhandenem Preset: „Preset-Stand nicht gefunden: {Modulname}“.
  - Preset gelöscht oder nicht mehr vorhanden: `_preset` wird entfernt, die Werte bleiben; kein Fehler.
  - Nicht-Admin: Das Preset muss für ihn sichtbar sein („Preset nicht verfügbar: {Modulname}“). Jedes Modul braucht ein Preset, außer es ist gegenüber der gespeicherten Version unverändert (gleiche `id`, `type_id` und Einstellungen ohne `_layout`): „Modul ohne Preset: {Modulname}“.
  - Gesperrte und ausgeblendete Einstellungen des Stands werden mit dessen Werten überschrieben, für jeden Nutzer.
- `GET …/graph` liefert je Modul `preset`: `{id, name, revision, current_revision, locked_keys, hidden_keys, is_standard, deleted}` oder `null`.
- Geänderte Presets werden nicht automatisch übernommen (F7): Hinweis „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“ (Regel wie Release A, gesperrt = `locked_keys ∪ hidden_keys`). Gelöschtes Preset: Hinweis „Preset „{Name}“ wurde gelöscht.“; beim Speichern entfällt `_preset`.

## Oberfläche

- Die Seite „Presets“ entfällt (`/presets` leitet auf `/modules` um); „Module“ steht für alle Nutzer direkt nach „Workflows“.
- Seite „Module“, Admins: links alle Bausteine nach Kategorie und Name; rechts Beschreibung und Tabelle „Presets“ („Name“, „Freigabe“ („Alle“, „{n} Nutzer“ oder „–“), „Stand“, „Geändert“), „Standard“ zuerst; Aktion „Neues Preset“. Die Tabelle der Einstellungen entfällt.
- Preset-Panel (Admins): „Name“, „Beschreibung“, Einstellungsformular des Bausteins; je Einstellung ein Schloss (`lock` / `lock-open`, Tooltip „Gesperrt“ / „Frei“) und ein Auge (`eye` / `eye-off`, Tooltip „Sichtbar“ / „Ausgeblendet“). Ausgeblendet schließt das Schloss und hält es geschlossen. Bei „Standard“ fehlen beide Symbole. Schaltflächen „Anlegen“ bzw. „Speichern“, „Abbrechen“, „Teilen“ (gemeinsamer Teilen-Dialog nur mit „Zur Verwendung“, ohne Besitzer und Verlauf; [ui.md](ui.md)), „Löschen“ (nicht bei „Standard“; Rückfrage „Preset „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“ mit „Abbrechen“ und „Löschen“). API-Fehler am Feld bzw. über dem Formular; Eingaben bleiben erhalten.
- Seite „Module“, Nutzer: links die für sie sichtbaren Presets nach Kategorie des Bausteins („Standard“ mit dem Namen des Bausteins); rechts Beschreibung und die sichtbaren Einstellungen schreibgeschützt.
- Palette im Editor: je sichtbarem Preset ein Eintrag mit Icon und Kategorie des Bausteins; Name = Preset-Name, bei „Standard“ der Name des Bausteins. Ein neues Modul erhält Name, Einstellungen des aktuellen Stands und `_preset`.
- Modul im Workflow: Feld „Preset“ mit den sichtbaren Presets desselben Bausteins; „Kein Preset“ nur für Admins. Gesperrte Einstellungen erscheinen für alle ausgegraut mit Schloss; ausgeblendete sehen nur Admins, ausgegraut mit `eye-off` und dem Hinweis „Im Preset ausgeblendet“. „Als Preset speichern“ nur für Admins (Regeln wie Release A, gespeichert ohne `_preset` und `_layout`; beim Überschreiben bleiben beide Listen).
- Listen aktualisieren sich über den Live-Kanal (`presets`, `object_shares`).

## Abnahmekriterien

- Ein Admin legt für „Transcode“ ein Preset „Transcode Proxy“ an, sperrt eine Einstellung, blendet eine aus und teilt es mit dem Test-Dummy. Der Test-Dummy sieht in der Palette „Transcode Proxy“ (und „Transcode“, solange „Standard“ für „Alle“ frei ist), sieht die gesperrte Einstellung ausgegraut, die ausgeblendete nicht; Speichern überschreibt manipulierte Werte beider.
- Nimmt der Admin die Freigabe von „Standard“ zurück, sieht der Test-Dummy „Transcode“ nicht mehr und kann kein Modul ohne Preset anlegen; bestehende Module bleiben speicherbar.
- Ein gelöschtes Preset liegt im Papierkorb; Workflows damit lassen sich weiter speichern und zeigen den Hinweis.
