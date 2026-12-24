# Profile

Release Profile & Presets. Ersetzt die TOML-Profile von Transcode ([transcode.md](transcode.md)) und Analyse ([analyse.md](analyse.md)); die Ordner `marathon/modules/transcode/profiles/` und `marathon/modules/analyse/profiles/` entfallen ohne Übernahme der Werte (Martin). Verhalten bei Änderungen wie bei Presets ([presets.md](presets.md), F7): Stände und „Übernehmen“ (Martin).

## Modell

- Ein Profil gehört genau einem Baustein (`module_type_id`) und einer **Profilart** (`kind`). Profilarten: Transcode `transcode`; Analyse je Prüftool `stream_specs`, `digital_silence`, `audible_sound`, `sound_quality`.
- Felder: `id TEXT` (UUID), `module_type_id`, `kind`, `name`, `owner_id NULL` (Nutzer; `NULL` nach Löschen des Nutzers, Anzeige „Server“), `values JSONB`, `revision` (ab 1), `deleted_at NULL`, `created_at`, `updated_at`. Jede Änderung (Name oder Werte) erhöht `revision` und legt `{name, values}` in `profile_revisions (profile_id, revision)` ab; Stand 1 entsteht beim Anlegen.
- `values` hat die Form des bisherigen TOML-Inhalts (verschachtelt, z. B. `{"container": "mp4", "video": {"bitrate": "10M", …}}`), bei der Analyse einschließlich `tool`. Die Bausteine prüfen Werte mit denselben Regeln wie bisher `load_profile`.
- Name getrimmt, 1–100 Zeichen, eindeutig je Profilart unter den nicht gelöschten Profilen (Vergleich mit `casefold()`).
- Migration `0011_profiles`: Tabellen `profiles` und `profile_revisions`; `object_shares.object_type` und Papierkorb kennen zusätzlich `profile`. Keine Startprofile.

## Baustein-Vertrag

- Deskriptor-Schlüssel `profiles` (optional): Liste `{"kind", "label", "fields"}`. `fields` sind Einstellungs-Spezifikationen wie unter `settings` (`key`, `label`, `type` `text` / `number` / `bool` / `select`, `default`, `options`, `help`, optional `required`); `key` mit Punkt adressiert verschachtelte Werte (`video.bitrate`, `bitrate.min`). Leere optionale Felder werden nicht gespeichert.
- `validate_profile(kind: str, values: Mapping[str, Any]) -> dict[str, str]`: Feldfehler je `key` (leer = gültig).
- Einstellungsspalte vom Typ `profile` in `rows`: `{"key": "profile", "label": "Profil", "type": "profile", "profile_kind": "transcode"}` bzw. bei der Analyse `"profile_kind_from": "tool"` (Profilart = Wert der Spalte `tool`). Wert: `{"id": str, "revision": int}` oder `null` (kein Profil gewählt; das ist ein Prüffehler „Profil fehlt“: Workflows lassen sich so speichern, aber nicht starten; Presets lassen sich so nicht speichern).
- `validate_settings` prüft nur die Form: fehlt der Wert oder hat er eine andere Form: „Rendition {n}: Profil fehlt“ bzw. „Prüfung {n}: Profil fehlt“.
- `validate_profile_refs(settings, lookup) -> dict[str, str]` mit `lookup(id) -> {"kind", "name", "revisions": set[int]} | None`: „Rendition {n}: Profil unbekannt“ (unbekannte Kennung oder Stand), „Prüfung {n}: Profil unbekannt“, „Prüfung {n}: Profil passt nicht zum Prüftool“, „Rendition {n}: Profil passt nicht zum Baustein“. Gelöschte (noch nicht endgültig entfernte) Profile gelten als vorhanden.

## Rechte und Sichtbarkeit

- Anlegen: jeder angemeldete Nutzer; Besitzer wird er selbst (Admins ebenso). Ändern, Löschen, Teilen und Wiederherstellen: Besitzer und Admins. Endgültig löschen: Papierkorb (Admins).
- Teilen wie bei Presets: nur Stufe `use`, an Nutzer oder „Alle“; Empfänger können nicht ändern. Weiterteilen wie bei Presets (`can_reshare`, Standard aus, nur Besitzer und Admins setzen ihn; Weitergaben nur an einzelne Nutzer, mit Wegfall; [presets.md](presets.md)). Profile werden nie zur Bearbeitung geteilt (F18). `share_blocked` und geerbte Sperren gibt es bei Profilen nicht (E68).
- Stufen, Weitergabe, Ableiten und Mehrfach-Teilen von Presets und Profilen: [presets.md](presets.md), „Weitergabe und Mehrfach-Teilen“ (gilt vor diesem Abschnitt).
- Verwendbar (Liste, Auswahl im Modul): nicht gelöscht und Besitzer, freigegeben für den Nutzer oder „Alle“; Admins: alle nicht gelöschten.
- Namen und Stände bestehender Profile sind für alle angemeldeten Nutzer lesbar (Anzeige in Presets und Workflows); die Werte eines Stands sind lesbar, wenn das Profil verwendbar ist oder ein Modul eines lesbaren Workflows bzw. ein sichtbares Preset genau diesen Stand trägt.

## API

Eintrag: `{"id", "module_type_id", "kind", "name", "owner", "revision", "values", "updated_at", "shared": "Alle" | "{n} Nutzer" | null, "can_edit"}`. Sortierung: `kind`, dann `name` mit `casefold()`, dann `id`.

- `GET /api/v1/profiles[?module_type_id=…]` → `{"profiles": [Eintrag]}` (verwendbare).
- `GET /api/v1/profiles/refs?ids=a,b` → `{"refs": {id: {"name", "kind", "module_type_id", "current_revision", "deleted"}}}` für alle vorhandenen Kennungen (endgültig entfernte fehlen).
- `POST /api/v1/profiles` mit `{module_type_id, kind, name, values}` → `201` Eintrag.
- `PUT /api/v1/profiles/{id}` mit `{name, values}` → `200`, `revision + 1` (unverändert: kein neuer Stand).
- `DELETE /api/v1/profiles/{id}` → `204`, setzt `deleted_at` (Papierkorb, `object_type = "profile"`, Wiederherstellen und Fristen wie bei Presets).
- `GET /api/v1/profiles/{id}/revisions/{revision}` → `{"profile_id", "revision", "name", "values"}`.
- Freigaben: `GET`/`PUT /api/v1/access/profile/{id}/shares` (Besitzer und Admins, mit `can_reshare`; Weitergebende nur ihre eigenen Weitergaben), Stufe nur `use`. Eintrag zusätzlich `can_reshare` und `can_share`.
- Live-Kanal: `profiles` (und `object_shares`).

Prüfungen (Reihenfolge, wörtlich):

| Fall | Status | Text |
|---|---|---|
| Ändern, Löschen, Teilen ohne Besitz und ohne Admin | 403 | „Nur für Besitzer oder Admins“ |
| Profil unbekannt oder gelöscht (PUT, DELETE, Freigaben) | 404 | „Profil nicht gefunden“ |
| Stand unbekannt oder nicht lesbar | 404 | „Profil-Stand nicht gefunden“ |
| Baustein unbekannt oder ohne diese Profilart | 422 | „Unbekannte Profilart: {kind}“ |
| Name leer / > 100 Zeichen | 422 | „Name fehlt“ / „Name ist zu lang (max. 100 Zeichen)“ |
| Name vergeben | 422 | „Name bereits vergeben: {name}“ |
| `validate_profile` meldet Fehler | 422 | „{Label}: {Fehler}“ (erster Fehler in Feldreihenfolge; Antwort zusätzlich `errors: {key: text}`) |
| Freigabe mit anderer Stufe als `use` | 422 | „Ungültige Freigabestufe: {access}“ |
| Wiederherstellen mit inzwischen vergebenem Namen | 409 | „Name bereits vergeben: {name}“ |

## Profile im Workflow und im Preset

- Preset speichern ruft nach `validate_settings` die Funktion `validate_profile_refs` auf (Fehler `422` „{Label}: {Fehler}“). Im Workflow zählen ihre Fehler wie die von `validate_settings` als Einstellungsfehler: Der Workflow lässt sich speichern, zeigt „Einstellungen prüfen: {Namen}“ und lässt sich nicht starten.
- Graph speichern, Nicht-Admin: Ein Profilverweis, der gegenüber der gespeicherten Version des Moduls neu oder auf einen anderen Stand geändert ist, muss für ihn verwendbar sein: „Profil nicht verfügbar: {Modulname}“. Unveränderte Verweise und Verweise aus gesperrten Einstellungen des Presets sind immer erlaubt.
- Geänderte Profile werden nicht automatisch übernommen: Trägt ein Modul einen älteren Stand, zeigt die Einstellung „Profil „{Name}“ wurde geändert.“ mit „Übernehmen“ (setzt diesen Verweis auf `current_revision`; nicht bei gesperrter Einstellung). Gelöschtes Profil: „Profil „{Name}“ wurde gelöscht.“; der Verweis bleibt gültig und der Job nutzt seinen Stand.
- Ein Modul verweist je Profil auf genau einen Stand: Wählt man in einer Zeile ein Profil, das das Modul schon nutzt, gilt dessen Stand im Modul; „Übernehmen“ setzt alle Verweise des Moduls auf dieses Profil auf `current_revision`. Verweisen trotzdem mehrere Stände eines Profils, endet das Asset beim Anlegen des Jobs als fehlgeschlagen mit „Profil {Name}: mehrere Stände im Modul“.
- Job: Beim Anlegen eines Worker-Jobs setzt der Server `_profiles = {id: {"name", "revision", "values"}}` mit den Werten der verwiesenen Stände und ruft danach `prepare_job_settings` des Bausteins auf ([runtime.md](runtime.md)). Fehlt ein Stand (endgültig entfernt), endet das Asset als fehlgeschlagen mit „Profil fehlt: {id}“. `run` liest nur `_profiles`; Log und Bericht nennen den Profilnamen.

## Oberfläche

- Seite „Module“: Bei Bausteinen mit `profiles` steht für alle Nutzer unter der Tabelle „Presets“ eine zweite Tabelle „Profile“ mit „Name“, „Art“ (Label der Profilart, nur bei mehreren Arten), „Besitzer“, „Freigabe“ („Alle“, „{n} Nutzer“ oder „–“), „Stand“, „Geändert“ und der Aktion „Neues Profil“. Für Besitzer und Admins enthält jede Zeile eine Auswahl-Checkbox; das Symbol „Teilen“ steht bei `can_share` (auch für Weitergebende); Löschen der Auswahl erfolgt über die Hauptmenüleiste. Die Filter der Seite „Module“ gelten auch für Profile.
- Profil-Panel: „Name“, bei mehreren Profilarten zuerst „Art“ (nur beim Anlegen änderbar), dann die Maske der Profilart (Felder aus `fields`, Standardwerte vorbelegt). Schaltflächen „Anlegen“ bzw. „Speichern“, „Abbrechen“ und „Löschen“ (Rückfrage „Profil „{Name}“ in den Papierkorb legen? Workflows behalten ihre Werte.“ mit „Abbrechen“ und „Löschen“). Teilen erfolgt über das Symbol in der Tabellenzeile, nicht im Profil-Panel. Ohne Recht zum Ändern ist alles schreibgeschützt und nur „Abbrechen“ bleibt. „Speichern“ ist erst nach einer Änderung an Name oder Werten aktiv; wer zum Ausgangsstand zurückkehrt, sperrt es wieder (Martin). API-Fehler am Feld bzw. über dem Formular; Eingaben bleiben erhalten. Ein vergebener Name unter den geladenen Profilen färbt das Feld schon beim Tippen rot mit „Name bereits vergeben: {name}“; Namen nicht sichtbarer Profile meldet der Server beim Speichern am Feld.
- Profil bearbeiten in der Seitenleiste des Editors (F13–F15, E32, E33, E40, E59): Die Kopfzeile zeigt „Zurück“ und den Titel „Profil bearbeiten“. Unter der Maske stehen rechts, gestaltet wie „Preset aktualisieren“ und „Neues Preset …“ in den Moduleinstellungen, die Knöpfe „Profil aktualisieren“ (nur mit Änderungsrecht am Profil des Ausgangs) und „Neues Profil …“ (Martin). Die Namensmaske „Neues Profil“ hat wie „Neues Preset …“ unten rechts „Abbrechen“ und „Anlegen“ (hervorgehoben) in dieser Reihenfolge (Martin); „Abbrechen“ und „Als neues Profil speichern“ entfallen, „Zurück“ verwirft die Eingaben. Die Maske hat kein Namensfeld. „Profil aktualisieren“ überschreibt das Profil ohne Rückfrage mit den Werten der Maske (Name bleibt); alle Verweise des Moduls auf dieses Profil tragen danach den neuen Stand, Notifikation „Profil „{Name}“ aktualisiert“. „Neues Profil …“ öffnet die Maske für den Namen und legt ein eigenes Profil an; danach trägt der Ausgang das neue Profil. Speichern endet spätestens nach 30 s mit „Speichern dauert zu lange. Versuche es erneut.“ Solange Profil- oder Namensmaske offen sind, ist die ganze Hauptmenüleiste der Workflow-Ansicht einschließlich der Reiter gedimmt und gesperrt.
- Spalte „Profil“ in Moduleinstellungen und Preset-Panel: Auswahl der verwendbaren Profile der Profilart, dazu „Kein Profil“; ein verwiesenes, nicht verwendbares Profil erscheint mit seinem Namen als zusätzlicher Eintrag. Namen über `GET /profiles/refs`.

## Abnahmekriterien

- Der Test-Dummy legt ein Transcode-Profil „Proxy 10 Mbit“ an, teilt es mit einem zweiten Nutzer; dieser wählt es in einer Rendition, kann es aber weder ändern noch teilen.
- Ändert der Besitzer das Profil, zeigt der Workflow „Profil „Proxy 10 Mbit“ wurde geändert.“; Jobs nutzen bis „Übernehmen“ den alten Stand.
- Ein gelöschtes Profil liegt im Papierkorb; Workflows damit laufen mit ihrem Stand weiter.
