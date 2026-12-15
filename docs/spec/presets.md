# Presets und Varianten

Release A (R2) und Release B (B1). Schema: [database.md](database.md) (`0002_presets`, `0006_release_a`, `0007_release_b`); Oberfläche unten und in [ui.md](ui.md).

## Modell

- Ein Preset gehört genau einem Baustein (`module_type_id`) und enthält dessen vollständige Einstellungen (Standardwerte ergänzt), `locked_keys` (gesperrt: sichtbar, nicht änderbar) und `hidden_keys` (ausgeblendet: für Nutzer unsichtbar und immer gesperrt). Wirksam gesperrt ist `locked_keys ∪ hidden_keys`. Beide Listen werden ohne Duplikate in der Reihenfolge der Einstellungen des Bausteins gespeichert.
- **Variante:** Baustein + Preset. Jedes sichtbare Preset steht als eigener Eintrag in der Palette; die Art des Bausteins ist nie veränderbar (Martin).
- Bausteine ohne Einstellungen haben kein Preset: Sie stehen als einfacher Eintrag in der Palette, und jeder Nutzer mit Bearbeitungsrecht darf ihre Module ohne `_preset` speichern.
- **Standard:** Jeder Baustein mit Einstellungen hat genau ein Standard-Preset (`is_standard = true`), anfangs mit dem Namen des Bausteins (ab Release Profile & Presets; „Standard“ als Name entfällt, Martin) mit allen Standardwerten und ohne Sperren. `sync_module_types()` legt fehlende an (Besitzer Admin, Stand 1) und gibt sie beim Anlegen für „Alle“ zur Verwendung frei. Standard-Presets sind die Startwerte des Bausteins (Martin). Sie lassen sich nicht löschen; Name, Werte, Beschreibung, Sperren, Ausblenden und Freigaben dürfen Admins ändern (ab Release Profile & Presets, Martin). Die Beschreibung des Standard-Presets ist beim Anlegen die Beschreibung des Bausteins.
- Felder: Name, Beschreibung, Besitzer, Baustein, Einstellungen, `locked_keys`, `hidden_keys`, `is_standard`, Stand (`revision`), `deleted_at`, Erstellungs- und Änderungszeit. Jede Änderung erhöht `revision` und legt den Stand (Einstellungen, beide Listen) in `preset_revisions` ab.
- Presets aus `0002` ohne Baustein bleiben erhalten und sind nirgends wählbar.

## Rechte und Sichtbarkeit

- Anlegen, Ändern, Sperren, Ausblenden, Teilen, Löschen und Wiederherstellen: nur Admins. Neue Presets haben keinen Nutzer-Besitzer (Anzeige „Admin“).
- Nutzer verwenden nur Varianten: Sie sehen ein Preset, wenn es einen Baustein hat, nicht gelöscht ist und sie Besitzer sind (Presets aus Release A) oder es für sie oder für „Alle“ freigegeben ist. Admins sehen alle nicht gelöschten Presets.
- Teilen erlaubt nur die Verwendung, nie die Änderung; nur Admins teilen, Empfänger können nicht weiterteilen.
- Migration `0007`: bestehende Presets mit Baustein und ohne Nutzer-Besitzer werden für „Alle“ zur Verwendung freigegeben (bisher waren sie für alle wählbar).

## API

Eintrag: `{"id", "name", "description", "owner", "updated_at", "module_type_id", "module_type_name", "revision", "settings", "locked_keys", "hidden_keys", "is_standard"}`. Sortierung: je Baustein das Standard-Preset zuerst, dann `name` mit `casefold()`, danach `id`.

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
| `locked_keys` oder `hidden_keys` mit unbekanntem Schlüssel (`_preset` ist nur in `locked_keys` erlaubt) | 422 | „Unbekannte Einstellung: {key}“ |
| `validate_profile_refs` meldet Fehler ([profiles.md](profiles.md)) | 422 | „{Label}: {Fehler}“ |
| Standard-Preset löschen | 409 | „Standard-Presets lassen sich nicht löschen“ |
| Anzeigename vergeben (siehe „Namen“) | 422 | „Name bereits vergeben: {name}“ |
| zweites Standard-Preset für einen Baustein | 409 | „Baustein hat bereits ein Standard-Preset“ |
| Freigabe mit anderer Stufe als `use` | 422 | „Ungültige Freigabestufe: {access}“ |

Beim Speichern eines Presets werden leere Einstellungen nicht geprüft; Pflichtfelder prüft der Workflow (Martin).

## Preset im Workflow-Modul

- Ein Modul mit Preset trägt `_preset = {"id": str, "revision": int}`. `_layout` ([ui.md](ui.md)) ist ebenfalls reserviert; Bausteine ignorieren beide.
- Speichern des Graphen (alle `422`, Texte mit Modulname):
  - `_preset` anderer Form: „Preset-Angabe ungültig: {Modulname}“; Preset passt nicht zum Baustein: „Preset passt nicht zum Baustein: {Modulname}“; Stand fehlt bei vorhandenem Preset: „Preset-Stand nicht gefunden: {Modulname}“.
  - Preset gelöscht oder nicht mehr vorhanden: `_preset` wird entfernt, die Werte bleiben; kein Fehler.
  - Nicht-Admin: Das Preset muss für ihn sichtbar sein („Preset nicht verfügbar: {Modulname}“). Jedes Modul braucht ein Preset, außer es ist gegenüber der gespeicherten Version unverändert (gleiche `id`, `type_id` und Einstellungen ohne `_layout`): „Modul ohne Preset: {Modulname}“.
  - Gesperrte und ausgeblendete Einstellungen des Stands werden mit dessen Werten überschrieben, für jeden Nutzer.
- `GET …/graph` liefert je Modul `preset`: `{id, name, revision, current_revision, locked_keys, hidden_keys, is_standard, deleted}` oder `null`.
- Geänderte Presets werden nicht automatisch übernommen (F7): Hinweis „Preset „{Name}“ wurde geändert.“ mit „Übernehmen“ (Regel wie Release A, gesperrt = `locked_keys ∪ hidden_keys`). Bei einem Live-Ereignis `presets` lädt die Workflow-Ansicht den Graphen nach; die Aktionsleiste zeigt in „Überwachen“ und „Bearbeiten“ „Preset geändert: {Modulnamen}“ für Module mit neuerem Preset-Stand. Gelöschtes Preset: Hinweis „Preset „{Name}“ wurde gelöscht.“; beim Speichern entfällt `_preset`.

## Oberfläche

- Die Seite „Presets“ entfällt (`/presets` leitet auf `/modules` um); „Module“ steht für alle Nutzer direkt nach „Workflows“.
- Seite „Module“: Filter „Alle“ (Standard), „Eigene“, „Mit mir geteilt“ und „Von mir geteilt“ mit Zählern für Presets und Profile. „Eigene“ umfasst Einträge des Nutzers, bei Admins auch Einträge von „Admin“. „Mit mir geteilt“ umfasst nicht eigene, geteilte Einträge; bei Nutzern jeden sichtbaren fremden Eintrag. „Von mir geteilt“ umfasst eigene, geteilte Einträge. Links erscheinen nur Bausteine mit passenden Einträgen; bei „Alle“ alle Bausteine. Einen Kopfbereich mit Bausteinname und Beschreibung gibt es nicht. Die Filter gelten für Presets und Profile.
- Tabelle „Presets“ für Admins: „Name“, „Freigabe“ („Alle“, „{n} Nutzer“ oder „–“), „Stand“ und „Geändert“; das Standard-Preset zuerst, Auswahl-Checkbox (nicht beim Standard-Preset) und Symbol „Teilen“ je Zeile. Hauptmenüleiste: „Neues Preset“ und „Löschen“ für die Auswahl; kein Sammel-Teilen. Für Nutzer stehen links die sichtbaren Presets nach Bausteinkategorie, rechts die sichtbaren Einstellungen schreibgeschützt. „Löschen“ fragt mit dem Titel „In den Papierkorb legen?“ nach; bei einem Preset lautet der Text „Preset „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“, bei einem Profil „Profil „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“, bei mehreren Einträgen „{n} Einträge in den Papierkorb legen? Workflows behalten ihre Werte.“. Die Tabelle der Einstellungen entfällt.
- Preset-Panel (Admins): „Name“, „Beschreibung“, Einstellungsformular des Bausteins; je Einstellung ein Schloss (`lock` / `lock-open`, Tooltip „Gesperrt“ / „Frei“) und ein Auge (`eye` / `eye-off`, Tooltip „Sichtbar“ / „Ausgeblendet“). Ausgeblendet schließt das Schloss und hält es geschlossen. Auch das Standard-Preset zeigt beide Symbole. Schaltflächen „Anlegen“ bzw. „Speichern“, „Abbrechen“ und „Löschen“ (nicht beim Standard-Preset; Rückfrage „Preset „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“ mit „Abbrechen“ und „Löschen“). Teilen erfolgt über das Symbol in der Tabellenzeile, nicht im Preset-Panel. API-Fehler am Feld bzw. über dem Formular; Eingaben bleiben erhalten.
- Palette im Editor: je sichtbarem Preset ein Eintrag mit Icon und Kategorie des Bausteins; Name = Preset-Name. Ein neues Modul erhält Name, Einstellungen des aktuellen Stands und `_preset`.
- Modul im Workflow: Feld „Preset“ mit den sichtbaren Presets desselben Bausteins; „Kein Preset“ entfällt für alle Nutzer. Module mit Einstellungen ohne verfügbares Preset zeigen den deaktivierten Platzhalter „Preset wählen“; Bausteine ohne Einstellungen haben kein Preset-Feld. Gesperrte Einstellungen erscheinen für alle ausgegraut mit Schloss; ausgeblendete sehen nur Admins, ausgegraut mit `eye-off` und dem Hinweis „Im Preset ausgeblendet“. „Als Preset speichern“ nur für Admins (Regeln wie Release A, gespeichert ohne `_preset` und `_layout`; beim Überschreiben bleiben beide Listen).
- Listen aktualisieren sich über den Live-Kanal (`presets`, `object_shares`).

## Abnahmekriterien

- Ein Admin benennt das Standard-Preset „Kopieren“ in „Schneewittchen“ um: Palette und alle Module mit diesem Preset heißen „Schneewittchen“, der Baustein „Kopieren“ bleibt sichtbar; nach einem Neustart heißt es weiter „Schneewittchen“; danach darf ein anderes Preset „Kopieren“ heißen, ein zweites „Schneewittchen“ nicht.
- Ein Admin legt für „Transcode“ ein Preset „Transcode Proxy“ an, sperrt eine Einstellung, blendet eine aus und teilt es mit dem Test-Dummy. Der Test-Dummy sieht in der Palette „Transcode Proxy“ (und „Transcode“, solange das Standard-Preset „Transcode“ für „Alle“ frei ist), sieht die gesperrte Einstellung ausgegraut, die ausgeblendete nicht; Speichern überschreibt manipulierte Werte beider.
- Nimmt der Admin die Freigabe des Standard-Presets „Transcode“ zurück, sieht der Test-Dummy „Transcode“ nicht mehr und kann kein Modul ohne Preset anlegen; bestehende Module bleiben speicherbar.
- Ein gelöschtes Preset liegt im Papierkorb; Workflows damit lassen sich weiter speichern und zeigen den Hinweis.

## Release Profile & Presets

### Namen (Martin)

- Standard-Presets heißen beim Anlegen wie ihr Baustein: `sync_module_types()` legt neue mit dem Bausteinnamen an und benennt nur Standard-Presets mit dem alten Namen „Standard“ (getrimmt, `casefold()`) in den Bausteinnamen um (idempotent, ohne neuen Stand). Andere Namen bleiben, auch wenn sie vom Bausteinnamen abweichen. Neue Standard-Presets sind für „Alle“ freigegeben und damit standardmäßig aktiv (Martin).
- Admins dürfen Standard-Presets umbenennen (Martin); das Umbenennen ändert die Module wie bei jedem Preset (siehe unten).
- Der **Anzeigename** eines Presets ist sein Name. Namen sind frei wählbar und eindeutig über alle nicht gelöschten Presets aller Bausteine (getrimmt, `casefold()`); Bausteinnamen sind nicht reserviert (Martin). Marathon unterscheidet Module über Baustein + Preset; der Bausteinname ist nicht änderbar. Verstoß bei `POST`/`PUT`: `422` „Name bereits vergeben: {name}“; Wiederherstellen aus dem Papierkorb bei vergebenem Namen: `409` mit demselben Text.
- Preset-Panel und „Als Preset speichern“: Das Feld „Name“ wird schon beim Tippen rot mit „Name bereits vergeben: {name}“ (Prüfung gegen die geladene Preset-Liste; maßgeblich bleibt die Prüfung des Servers, deren Fehler am Feld erscheint); „Anlegen“/„Speichern“ ist dann gesperrt.

### Name und Beschreibung des Moduls (Martin)

- Name und Beschreibung eines Moduls kommen aus dem Preset: Name = Anzeigename, Beschreibung = Beschreibung des Presets. Module ohne Preset (z. B. nach Löschung des Presets) zeigen „Preset wählen“; Bausteine ohne Einstellungen heißen wie der Baustein und tragen dessen Beschreibung. Der Baustein (Modultyp, z. B. „Kopieren“) bleibt am Modul sichtbar und ist nicht änderbar; der Modulname (z. B. „Schneewittchen“) kommt aus dem Preset.
- Graph speichern: Der Server setzt `name` und `description` jedes Moduls aus dem aktuellen Preset (gelöschtes Preset: Werte bleiben, beim Entfernen von `_preset` gilt der Baustein). Gesendete abweichende Werte werden ohne Fehler überschrieben.
- `PUT /presets/{id}` mit geändertem Namen oder geänderter Beschreibung ändert in derselben Transaktion `name` und `description` aller Module, die das Preset in der aktuellen Version ihres Workflows tragen (ohne neue Workflow-Version); Live-Ereignis `workflows`.
- Moduleinstellungen: Der Abschnitt „Allgemein“ mit „Name“ und „Beschreibung“ entfällt; der Kopf zeigt Icon, Modulname und den Baustein, darunter die Beschreibung schreibgeschützt.

### Preset-Auswahl als Einstellung (Martin)

- Die Preset-Auswahl steht als erste Einstellung im Abschnitt „Einstellungen · {Baustein}“ der Moduleinstellungen und im Preset-Panel als erste Zeile „Preset“ (nur Schloss, kein Auge).
- Gesperrt (`_preset` in `locked_keys` des Stands): Die Auswahl ist für alle ausgegraut mit Schloss und dem Hinweis „Gesperrt“. Graph speichern: Trägt die gespeicherte Version des Moduls einen Stand, der `_preset` sperrt, muss das neue Modul dasselbe Preset tragen (gleiche `id`, beliebiger Stand), sonst `422` „Preset ist gesperrt: {Modulname}“ (für alle Nutzer). Neue Module sind frei.
