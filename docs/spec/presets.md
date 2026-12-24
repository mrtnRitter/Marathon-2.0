# Presets und Varianten

Release A (R2) und Release B (B1). Schema: [database.md](database.md) (`0002_presets`, `0006_release_a`, `0007_release_b`); Oberfläche unten und in [ui.md](ui.md).

## Modell

- Ein Preset gehört genau einem Baustein (`module_type_id`) und enthält dessen vollständige Einstellungen (Standardwerte ergänzt), `locked_keys` (gesperrt: sichtbar, nicht änderbar) und `hidden_keys` (ausgeblendet: für Nutzer unsichtbar und immer gesperrt). Wirksam gesperrt ist `locked_keys ∪ hidden_keys`. Beide Listen werden ohne Duplikate in der Reihenfolge der Einstellungen des Bausteins gespeichert.
- **Variante:** Baustein + Preset. Jedes sichtbare Preset steht als eigener Eintrag in der Palette; die Art des Bausteins ist nie veränderbar (Martin).
- Bausteine ohne Einstellungen haben kein Preset: Sie stehen als einfacher Eintrag in der Palette, und jeder Nutzer mit Bearbeitungsrecht darf ihre Module ohne `_preset` speichern.
- **Standard:** Jeder Baustein mit Einstellungen hat genau ein Standard-Preset (`is_standard = true`), anfangs mit dem Namen des Bausteins (ab Release Profile & Presets; „Standard“ als Name entfällt, Martin) mit allen Standardwerten und ohne Sperren. `sync_module_types()` legt fehlende an (Besitzer Admin, Stand 1) und gibt sie beim Anlegen für „Alle“ zur Verwendung frei. Standard-Presets sind die Startwerte des Bausteins (Martin). Sie lassen sich nicht löschen; Name, Werte, Beschreibung, Sperren, Ausblenden und Freigaben dürfen Admins ändern (ab Release Profile & Presets, Martin). Die Beschreibung des Standard-Presets ist beim Anlegen die Beschreibung des Bausteins.
- Felder: Name, Beschreibung, Besitzer, Baustein, Einstellungen, `locked_keys`, `hidden_keys`, `base_locked_keys`, `base_hidden_keys`, `can_reshare`, `share_blocked`, `is_standard`, Stand (`revision`), `deleted_at`, Erstellungs- und Änderungszeit (`base_*`, `can_reshare`, `share_blocked` ab Migration `0012`). Jede Änderung erhöht `revision` und legt den Stand (Einstellungen, beide Listen) in `preset_revisions` ab.
- Presets aus `0002` ohne Baustein bleiben erhalten und sind nirgends wählbar.

## Rechte und Sichtbarkeit

Kaskadierendes Modell (Release Transcode – Feinschliff & Oberfläche; Martin: F17, F18, F20; CodeZilla: E36–E38, E63–E69 im Mission-Log).

- **Sichtbar** ist ein Preset für Nutzer, wenn es einen Baustein hat, nicht gelöscht ist und sie Besitzer sind oder es für sie oder für „Alle“ freigegeben ist. Admins sehen alle nicht gelöschten Presets.
- **Anlegen:** jeder angemeldete Nutzer; Besitzer wird er selbst. Ein Nutzer legt ein Preset nur aus einer **Basis** an (`base_preset_id`): einem für ihn sichtbaren Preset desselben Bausteins (E36). Admins dürfen ohne Basis anlegen; ihre neuen Presets haben wie bisher keinen Nutzer-Besitzer (Anzeige „Admin“).
- **Geerbte Sperren (E36, E63):** Das neue Preset übernimmt Einstellungen, `locked_keys` und `hidden_keys` der Basis. `base_locked_keys`/`base_hidden_keys` halten fest, was der Besitzer nicht lösen darf: die Listen der Basis; ist der Anlegende Besitzer der Basis, deren `base_*`-Listen. Bei Anlage durch Admins sind beide leer. Werte geerbter Sperren und Ausblendungen setzt der Server aus der Basis, gesendete Werte dazu werden ohne Fehler überschrieben. Löst ein Admin eine Sperre oder Ausblendung, entfällt der Schlüssel auch aus `base_locked_keys` bzw. `base_hidden_keys` (`base_*` ⊆ Listen).
- **Ändern, Sperren, Ausblenden, Löschen:** Besitzer und Admins. Ein Besitzer, der kein Admin ist, kann weitere Einstellungen sperren oder ausblenden, aber keinen Schlüssel aus `base_locked_keys` bzw. `base_hidden_keys` lösen und deren Werte nicht ändern. Admins dürfen alles. Standard-Presets ändern nur Admins (E38). Wiederherstellen aus dem Papierkorb: Admins (Papierkorb nur für Admins).
- **Teilen:** nur zur Verwendung (Stufe `use`). Besitzer und Admins verwalten die Freigaben; „Weiterteilen erlaubt“ (`can_reshare`, Standard aus) setzen nur sie (E37).
- **Weiterteilen (F18, E37, E64):** Ist `can_reshare` gesetzt, darf jeder Empfänger einer Freigabe das Preset an einzelne Nutzer weitergeben (nicht an „Alle“), immer nur zur Verwendung. Eine Weitergabe trägt den Weitergebenden (`object_shares.granted_by`). Empfänger sehen und ändern nur ihre eigenen Weitergaben.
- **Wegfall (E37, E65, E70):** Gültig bleibt eine Weitergabe nur, wenn sie über eine Kette von Weitergaben auf eine Freigabe des Besitzers oder eines Admins (`granted_by` leer) bzw. auf den Besitzer selbst zurückgeht und `can_reshare` gesetzt ist; alle anderen entfallen in derselben Transaktion, auch gegenseitige Weitergaben. Das gilt nach jeder Änderung von Freigaben oder `can_reshare` und nach dem Löschen eines Nutzers. Hat ein Nutzer schon eine Freigabe, bleibt sie bei einer weiteren Weitergabe unverändert (eine Freigabe je Nutzer und Objekt).
- **Teilverbot beim Ableiten (F20, E66):** `share_blocked` ist gesetzt, wenn die Basis `share_blocked` ist oder der Anlegende weder Admin noch Besitzer der Basis ist und die Basis kein `can_reshare` hat. Ein Preset mit `share_blocked` kann sein Besitzer nicht teilen und kein `can_reshare` setzen; Admins dürfen es.
- **Ausgeblendete Werte (E67):** Für Nicht-Admins enthalten `settings` eines Presets (Liste, Stand, Schreibantwort) keine Werte zu Schlüsseln, die für sie ausgeblendet sind; das sind alle `hidden_keys`, beim Besitzer nur `base_hidden_keys`. Der Server ergänzt fehlende Werte beim Speichern eines Graphen aus dem Stand und überschreibt gesendete. Die Graphdaten eines Workflows (`GET …/graph`) enthalten die Werte weiterhin (Backlog).
- Migration `0007`: bestehende Presets mit Baustein und ohne Nutzer-Besitzer werden für „Alle“ zur Verwendung freigegeben (bisher waren sie für alle wählbar). Migration `0012`: neue Spalten mit Standardwerten (`base_*` leer, `can_reshare` und `share_blocked` aus), `object_shares.granted_by` leer.

## API

Eintrag: `{"id", "name", "description", "owner", "updated_at", "module_type_id", "module_type_name", "revision", "settings", "locked_keys", "hidden_keys", "base_locked_keys", "base_hidden_keys", "can_reshare", "share_blocked", "is_standard", "can_edit", "can_share"}`. `can_edit`: Besitzer oder Admin (Standard-Preset nur Admin); `can_share`: Admin, Besitzer ohne `share_blocked` oder Empfänger bei `can_reshare`. Sortierung: je Baustein das Standard-Preset zuerst, dann `name` mit `casefold()`, danach `id`.

- `GET /api/v1/presets[?module_type_id=…]` → `{"presets": [Eintrag]}` nach Sichtbarkeit; unbekannter Baustein: leere Liste.
- `POST /api/v1/presets` mit `{name, description = "", module_type_id, base_preset_id = null, settings = {}, locked_keys = [], hidden_keys = []}` → `201`; für Nicht-Admins ist `base_preset_id` Pflicht.
- `PUT /api/v1/presets/{id}` (Besitzer, Admin) mit `{name, description = "", settings, locked_keys, hidden_keys}` (optional `module_type_id`, muss gleich bleiben) → `200`, `revision + 1`.
- `DELETE /api/v1/presets/{id}` (Besitzer, Admin) → `204`, setzt `deleted_at` (Papierkorb).
- `GET /api/v1/presets/{id}/revisions/{revision}` → `{"preset_id", "revision", "settings", "locked_keys", "hidden_keys"}` für sichtbare Presets und für Presets, die ein Modul eines lesbaren Workflows trägt.
- Freigaben: `GET`/`PUT /api/v1/access/preset/{id}/shares` wie bei Workflows ([access.md](access.md)), Stufe nur `use`; Besitzer und Admins zusätzlich mit `can_reshare`, Weitergebende nur ihre eigenen Weitergaben.
- Papierkorb: `GET /api/v1/trash` listet auch Presets (`object_type = "preset"`); `POST /api/v1/trash/preset/{id}/restore` stellt wieder her; die Aufbewahrungsfrist und das endgültige Entfernen gelten wie bei Workflows. Endgültiges Löschen ist auch über `DELETE /api/v1/trash/preset/{id}` möglich (siehe [workflows.md](workflows.md)).

Prüfungen (Reihenfolge, wörtliche Texte; bestehende Fälle aus Release A bleiben):

| Fall | Status | Text |
|---|---|---|
| Nicht-Admin bei einem sichtbaren Preset ohne Recht für PUT, DELETE, Freigaben (nicht Besitzer, kein Weitergeben erlaubt); nicht sichtbare Presets ergeben 404 „Preset nicht gefunden“ | 403 | „Keine Berechtigung für dieses Preset“ |
| Sperre des Presets länger als 10 s belegt (POST, PUT, DELETE) | 409 | „Das Preset wird gerade geändert. Versuche es erneut.“ |
| Nicht-Admin ändert ein Standard-Preset | 403 | „Nur für Admins“ |
| Nicht-Admin legt ohne Basis an | 422 | „Basis-Preset fehlt“ |
| Basis unbekannt, gelöscht, nicht sichtbar oder anderer Baustein | 422 | „Basis-Preset nicht verfügbar“ |
| Besitzer löst eine geerbte Sperre oder Ausblendung | 422 | „{Label}: geerbte Sperre lässt sich nicht lösen“ |
| Teilen bei `share_blocked` (Nicht-Admin) | 403 | „Dieses Preset darf nicht geteilt werden“ |
| Weitergabe an „Alle“ | 422 | „Weitergabe nur an einzelne Nutzer“ |
| Name leer / > 100 Zeichen (getrimmt) | 422 | „Name fehlt“ / „Name ist zu lang (max. 100 Zeichen)“ |
| Beschreibung > 2000 Zeichen | 422 | „Beschreibung ist zu lang (max. 2000 Zeichen)“ |
| Preset unbekannt oder gelöscht (PUT, DELETE, Stand) | 404 | „Preset nicht gefunden“ |
| Stand unbekannt | 404 | „Preset-Stand nicht gefunden“ |
| Baustein fehlt beim Anlegen | 422 | „Baustein fehlt“ |
| Baustein unbekannt / geändert | 422 | „Unbekannter Baustein: {id}“ / „Baustein eines Presets lässt sich nicht ändern“ |
| Schlüssel nicht in den Einstellungen des Bausteins (auch `_preset`, `_layout`) | 422 | „Unbekannte Einstellung: {key}“ |
| `validate_settings` meldet Fehler | 422 | „{Label}: {Fehler}“ |
| `locked_keys` oder `hidden_keys` mit unbekanntem Schlüssel (`_preset` ist in beiden Listen erlaubt; ausgeblendet heißt auch gesperrt, F19) | 422 | „Unbekannte Einstellung: {key}“ |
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
- Hinweise auf neue Stände (F16, E41, E42, E57, E59, ab Release Transcode – Feinschliff & Oberfläche): Trägt ein Modul einen älteren Stand seines Presets oder eines Profils oder ist eines davon gelöscht, steht am Modul das bestehende Warnzeichen neben dem Modulnamen (ein Symbol, der Tooltip nennt alle Meldungen einschließlich der Ordnerhinweise), in „Bearbeiten“ und „Überwachen“; in der Workflow-Liste trägt der Workflow dann ebenfalls das Warnzeichen (`notices`, [workflows.md](workflows.md), Martin). Die Moduleinstellungen zeigen ganz oben je Preset bzw. Profil eine Meldung mit demselben Warnzeichen (Abstand zum Text `--space-2`, Martin): „Preset „{Name}“ wurde geändert.“ bzw. „Profil „{Name}“ wurde geändert.“ mit „Übernehmen“ (nur in „Bearbeiten“, nicht bei gesperrter Einstellung), „Preset „{Name}“ wurde gelöscht.“ bzw. „Profil „{Name}“ wurde gelöscht.“ ohne Übernahme. Meldungen zu Einstellungen, die für den Nutzer ausgeblendet sind, entfallen (F31). Nach „Übernehmen“ trägt das Modul sofort den neuen Stand, die Meldung entfällt, es kommt genau eine Notifikation „Preset „{Name}“ übernommen“ bzw. „Profil „{Name}“ übernommen“; wirksam wird die Übernahme mit dem Speichern des Workflows, „Verwerfen“ stellt den alten Stand mit den Meldungen wieder her. Das Laden der Stände für „Übernehmen“ endet spätestens nach 30 s mit „Übernehmen dauert zu lange. Versuche es erneut.“ und bricht beim Modulwechsel und Schließen ab. Auf der Seite „Module“ gibt es keine Meldung und keine Übernahme; dort und für neu in den Workflow gelegte Module gelten die aktuellen Stände von Preset und Profilen; ausgenommen sind Einstellungen, deren Wert man nicht ändern darf (im Preset-Panel geerbte Sperren für Nicht-Admins, im Workflow die im Preset gesperrten und ausgeblendeten Einstellungen): Dort gilt der Wert des Presets. Ein neues Modul wartet beim Einfügen und Speichern nicht auf die Profilstände; trifft die Antwort zu spät ein, behält es den Stand des Presets und zeigt die Meldung.

## Oberfläche

- Die Seite „Presets“ entfällt (`/presets` leitet auf `/modules` um); „Module“ steht für alle Nutzer direkt nach „Workflows“.
- Seite „Module“: Filter „Alle“ (Standard), „Eigene“, „Mit mir geteilt“ und „Von mir geteilt“ mit Zählern für Presets und Profile. „Eigene“ umfasst Einträge des Nutzers, bei Admins auch Einträge von „Admin“. „Mit mir geteilt“ umfasst nicht eigene, geteilte Einträge; bei Nutzern jeden sichtbaren fremden Eintrag. „Von mir geteilt“ umfasst eigene, geteilte Einträge. Links erscheinen nur Bausteine mit passenden Einträgen; bei „Alle“ alle Bausteine. Einen Kopfbereich mit Bausteinname und Beschreibung gibt es nicht. Die Filter gelten für Presets und Profile.
- Tabelle „Presets“ für alle Nutzer mit den für sie sichtbaren Einträgen (E69): „Name“, „Besitzer“, „Freigabe“ („Alle“, „{n} Nutzer“ oder „–“), „Stand“ und „Geändert“; das Standard-Preset zuerst, Auswahl-Checkbox bei `can_edit` (nicht beim Standard-Preset) und Symbol „Teilen“ je Zeile bei `can_share` (Profile ebenso). Hauptmenüleiste: „Neues Preset“, „Neues Profil“ (immer sichtbar; gesperrt ohne gewählten Baustein mit Profilarten, H4) und „Löschen“ für die Auswahl (normal, nicht rot); kein Sammel-Teilen. „Neues Preset“ nutzt für Nutzer das ausgewählte Preset des Bausteins als Basis (genau eines), sonst dessen sichtbares Standard-Preset; ohne sichtbares Preset ist der Knopf gesperrt. Admins legen weiterhin ohne Basis an. „Löschen“ fragt mit dem Titel „In den Papierkorb legen?“ nach; bei einem Preset lautet der Text „Preset „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“, bei einem Profil „Profil „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“, bei mehreren Einträgen „{n} Einträge in den Papierkorb legen? Workflows behalten ihre Werte.“. Die Tabelle der Einstellungen entfällt.
- Preset-Panel (bearbeitbar bei `can_edit` und beim Anlegen, sonst schreibgeschützt ohne Schloss, Auge, ausgeblendete Einstellungen und Speichern): „Name“, „Beschreibung“, Einstellungsformular des Bausteins in derselben Reihenfolge wie die Moduleinstellungen in „Bearbeiten“ und „Überwachen“ (Einstellungen ohne `layout: blocks` zuerst, Blöcke zuletzt, sonst Schema-Reihenfolge; E39). Nicht lösbar sind für Nicht-Admins beim Anlegen alle Sperren und Ausblendungen der Basis, beim Bearbeiten nur `base_locked_keys`/`base_hidden_keys`; deren Werte sind gesperrt, geerbte Ausblendungen erscheinen nicht; Speichern endet spätestens nach 30 s mit „Speichern dauert zu lange. Versuche es erneut.“ (gleich im Teilen-Dialog für Presets und Profile); Schließen bricht ein laufendes Speichern ab; je Einstellung ein Schloss (`lock` / `lock-open`, Tooltip „Gesperrt“ / „Frei“) und ein Auge (`eye` / `eye-off`, Tooltip „Sichtbar“ / „Ausgeblendet“). Ausgeblendet schließt das Schloss und hält es geschlossen. Auch das Standard-Preset zeigt beide Symbole. Die wirksame Regel färbt nur die Linien ihres Symbols rot (Gefahr ohne Fläche): gesperrt → Schloss rot; ausgeblendet → Auge rot, Schloss normal. Schaltflächen „Anlegen“ bzw. „Speichern“ und „Abbrechen“; gelöscht wird nur über „Löschen“ in der Hauptmenüleiste der Seite „Module“ (Martin, Release Dateiserver-Zugang & Feinschliff). Teilen erfolgt über das Symbol in der Tabellenzeile, nicht im Preset-Panel. API-Fehler am Feld bzw. über dem Formular; Eingaben bleiben erhalten.
- Palette im Editor: je sichtbarem Preset ein Eintrag mit Icon und Kategorie des Bausteins; Name = Preset-Name. Ein neues Modul erhält Name, Einstellungen des aktuellen Stands und `_preset`.
- Modul im Workflow: Feld „Preset“ mit den sichtbaren Presets desselben Bausteins; „Kein Preset“ entfällt für alle Nutzer. Module mit Einstellungen ohne verfügbares Preset zeigen den deaktivierten Platzhalter „Preset wählen“; Bausteine ohne Einstellungen haben kein Preset-Feld. Gesperrte Einstellungen erscheinen für alle nur ausgegraut, ohne Schloss und ohne Hinweis; ausgeblendete sehen nur Admins, ebenso ausgegraut (F31, E61). Solange die Sperren nicht geladen sind, sehen Nicht-Admins keine Einstellungen, Admins alle ausgegraut. Endgültig gelöschtes Preset (Stand `404`, Graph ohne Preset): keine Sperren, Hinweis „Preset „{Name}“ wurde gelöscht.“ bzw. „Preset wurde gelöscht.“ (E62). Unter den Einstellungen stehen „Preset aktualisieren“ und „Neues Preset …“ („Als Preset speichern“ entfällt, F14). „Preset aktualisieren“ erscheint nur, wenn das Modul ein Preset trägt, das man ändern darf; es überschreibt dessen Einstellungen ohne Rückfrage, Name, Beschreibung und beide Listen bleiben, das Modul trägt danach den neuen Stand, Notifikation „Preset „{Name}“ aktualisiert“ (E33, E59). „Neues Preset …“ öffnet die Maske mit „Name“ und „Beschreibung“; Nutzer legen mit dem Preset des Moduls als Basis an (ohne sichtbares Preset gesperrt), Admins ohne Basis; danach trägt das Modul das neue Preset (E32, E36). Solange die Maske offen ist, ist die ganze Hauptmenüleiste der Workflow-Ansicht einschließlich der Reiter gedimmt und gesperrt, wie bei „Profil bearbeiten“ (Martin). Gespeichert wird ohne `_preset` und `_layout`; Speichern endet spätestens nach 30 s mit „Speichern dauert zu lange. Versuche es erneut.“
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

- Die Preset-Auswahl steht als erste Einstellung im Abschnitt „Einstellungen · {Baustein}“ der Moduleinstellungen und im Preset-Panel als erste Zeile „Preset“ mit Schloss und Auge (F19).
- Gesperrt (`_preset` in `locked_keys` des Stands): Die Auswahl ist für alle ausgegraut, ohne Schloss und ohne Hinweis (E61). Graph speichern: Trägt die gespeicherte Version des Moduls einen Stand, der `_preset` sperrt, muss das neue Modul dasselbe Preset tragen (gleiche `id`, beliebiger Stand), sonst `422` „Preset ist gesperrt: {Modulname}“ (für alle Nutzer). Neue Module sind frei.
- Ausgeblendet (`_preset` in `hidden_keys`, F19): Im Preset-Panel trägt die Zeile „Preset“ Schloss und Auge; ausgeblendet schließt das Schloss. Für Nicht-Admins entfällt das Feld „Preset“ mit der Auswahl in den Moduleinstellungen; Palette, Modulname und Beschreibung bleiben sichtbar. Admins sehen die Auswahl ausgegraut. Für das Graph-Speichern gilt die Regel für gesperrtes `_preset`.
