# Release Transcoder 2 (Detailänderungen)

Ändert [transcoder.md](transcoder.md), [transcode.md](transcode.md), [profiles.md](profiles.md) und den Editor ([ui.md](ui.md)). Wo diese Datei und die genannten Dateien sich widersprechen, gilt diese Datei. Entscheidungen: Martin, sonst CodeZilla (Taskliste `.monarch/tasks.md`).

## 1 Transcode: Ausgang „Abgelehnt“ entfällt

- Feste Ausgänge: `original` „Original“ („Der Master läuft weiter“), `error` „Fehler“ („Quelle nicht verarbeitbar oder Transcode fehlgeschlagen“). `rejected` entfällt; `_FIXED_OUTPUTS = {"original", "error"}`.
- Bisherige Gründe für „Abgelehnt“ (ffprobe endet mit Fehler „Datei nicht lesbar: {letzte Zeile}“, ungültige ffprobe-Ausgabe „Datei nicht lesbar: ffprobe-Ausgabe ungültig“, „Weder Bild noch Ton“, „Bildgröße unbekannt“, „Dauer unbekannt“) ergeben sofort `ModuleResult(output="error", log=("Nicht verarbeitbar: {Grund}",))`, ohne weiteren Versuch.
- Gespeicherte Verbindungen von Ausgängen, die das Modul nicht mehr hat, lässt der Editor beim Laden weg; beim nächsten Speichern fehlen sie.

## 2 Ausgänge in Schichten (Editor)

Gilt für alle Bausteine mit Ausgangsschichten (Transcode, Kopieren).

- Erste Zeile: „Original“ (links) und „Fehler“ (rechts), soweit vorhanden; gibt es nur einen der beiden, steht er links.
- Darunter alle übrigen Ausgänge (Ausgänge aus Einstellungen in Listenreihenfolge, dann übrige feste wie „Erfolg“):
  - genau einer: eine Zeile über die volle Breite, Text mittig, Anschluss unten in der Mitte;
  - zwei oder mehr: Zeilen mit je zwei Zellen (Anschluss links bzw. rechts); ein übriger letzter Ausgang steht links.
- Text in jeder Zelle mittig; im Überwachungsmodus steht der Zähler direkt hinter dem Label.
- Zellenhöhe +10 % (`min-height` 24 px → 26 px).

## 3 Seitenleiste des Moduls (alle Bausteine)

- Begleittext des Moduls und Abschnitt „Ausgänge“ (Liste mit Beschreibungen) entfallen.
- „Als Preset speichern“ (Admins) steht unten rechts in der Seitenleiste.
- Die Seitenleiste blättert in Seiten (Stapel). „← Zurück“ führt zur vorherigen Seite. Wechsel mit Wischanimation 180 ms (vorwärts nach links, zurück nach rechts); bei `prefers-reduced-motion: reduce` ohne Animation.
- Kopfzeile: Seite 1 wie heute (Modul-Symbol, „{Modulname} · {Bausteinname}“, Schloss). Andere Seiten: Schaltfläche „← Zurück“, Seitensymbol und Seitentitel.

| Seite | Symbol | Titel | Inhalt |
|---|---|---|---|
| 1 Modul | Modul-Symbol | – | Preset, übrige Einstellungen (Transcode: Encoder), Ausgangsliste (Einstellungen mit `layout: "blocks"`), unten rechts „Als Preset speichern“ |
| 2 Ausgang | `folder-input` | „Ausgang“ | Name, Profil, Ordner, Dateiname eines Ausgangs |
| 3 Profil | `settings` | „Neues Profil“ bzw. „Profil bearbeiten“ | Profilmaske |
| Preset | `presets` | „Als Preset speichern“ | Name, Beschreibung, Speichern als; „Abbrechen“, „Speichern“; danach zurück zu Seite 1 |

- **Ausgangsliste (Seite 1):** je Ausgang eine Zeile mit dem Namen (leer: „Ohne Name“, gedimmt), Pfeil hoch, Pfeil runter (an den Enden gesperrt), Symbol `folder-input` („Ausgang bearbeiten“ → Seite 2), Symbol `settings` („Profil bearbeiten“ → Seite 3 mit dem Profil des Ausgangs; ohne Profil „Neues Profil“ für diesen Ausgang), Papierkorb. Eine Zeile mit Fehler in einem ihrer Felder ist rot umrandet. Darunter „Ausgang hinzufügen“: legt eine Zeile an (neue Kennung, Dateiname `{name}_{ausgang}`, sonst leer) und öffnet Seite 2. Ab 8 Ausgängen gesperrt mit dem Hinweis „Höchstens 8 Ausgänge“. Ein verschobener Eintrag leuchtet 1 s auf.
- **Seite 2:** „Name“, „Profil“, „Ordner“ (mit Datei-Dialog, Platzhalter), „Dateiname“ (Platzhalter). Auswahl „Profil“: ohne gewähltes Profil zuerst „Profil wählen“ (nicht wählbar); dann „Neues Profil“, dann die verwendbaren Profile. „Kein Profil“ entfällt. „Neues Profil“ öffnet Seite 3 (neu). Neben der Auswahl bei gewähltem Profil das Symbol `settings` („Profil bearbeiten“ → Seite 3). Namensregel beim Profilwechsel wie bisher.
- **Seite 3, neu:** wie bisher „Name“ und Profilmaske, „Abbrechen“ und „Anlegen“. Nach „Anlegen“ zurück zur vorherigen Seite; der Ausgang trägt das neue Profil (Stand 1).
- **Seite 3, bearbeiten:** „Name“ und Profilmaske mit den Werten des Stands, den der Ausgang trägt; „Abbrechen“ und „Speichern“ (`PUT /api/v1/profiles/{id}`). Nach „Speichern“ setzt das Modul alle Verweise auf dieses Profil auf den neuen Stand und kehrt zurück. Ohne Recht zum Ändern (`can_edit` false oder Profil nicht verwendbar) ist alles schreibgeschützt; nur „Zurück“.
- Ungespeicherte Moduleinstellungen bleiben beim Blättern erhalten; ungespeicherte Profileingaben entfallen bei „Zurück“ und „Abbrechen“. Schreibgeschütztes Modul oder gesperrte Einstellung: alle Seiten nur zum Ansehen.

## 4 Profilfeld-Vertrag (Ergänzung)

- Neue optionale Feldattribute: `row` (nicht leerer Text): aufeinanderfolgende sichtbare Felder mit gleichem `row` stehen nebeneinander in einer Zeile; `advanced` (`true`): das Feld steht im aufklappbaren Bereich „Erweitert“ am Ende seines Abschnitts (zu Beginn zu, öffnet sich bei einem Fehler darin). Andere Werte: „Modul {name}: ungültige profiles“.
- Alle `bool`-Felder der Profilmaske sind Checkboxen (keine Schalter).
- `POST /api/v1/profiles/validate` mit `{module_type_id, kind, values}` → `200 {"errors": {key: text}}` (leer = gültig), für jeden angemeldeten Nutzer, schreibt nichts. Fehler wie beim Anlegen (erst `field_errors`, sonst `validate_profile`). Unbekannter Baustein oder Profilart: `422` „Unbekannte Profilart: {kind}“.
- **Prüfung beim Tippen** (Profilmaske im Editor und auf der Seite „Module“): leere Pflichtfelder sofort rot; jede Änderung prüft nach 300 ms über `validate` (vorige Anfrage abgebrochen, veraltete Antworten verworfen). Fehler am Feld (rote Umrandung, Text). „Anlegen“/„Speichern“ nur frei, wenn Name gültig und die Prüfung des aktuellen Stands fehlerfrei ist; während der Prüfung gesperrt. Scheitert die Prüfanfrage selbst, gilt sie als fehlerfrei (der Server prüft beim Speichern).

## 5 Transcode-Profil (ersetzt die Tabelle in transcoder.md, Abschnitt 3)

Nicht genannte Felder unverändert. `V`/`A` wie bisher.

| key | Label | Typ | Sichtbar | Werte (Standard) |
|---|---|---|---|---|
| `video.enabled` / `audio.enabled` | Video / Audio | bool, Abschnitt „Container“, `row: "streams"` (kein `placement`) | immer | (true) |
| `container` | Format | select | immer | MP4, MOV, MXF, M4A, WAV (MP4) |
| `metadata` | Metadaten übernehmen | bool | immer | (false) |
| `video.rate_control` | Bitratenmodus | select | wie bisher | wie bisher |
| `video.bitrate` | Bitrate (Mbit/s) | text | wie bisher | („10“) |
| `video.maxrate` | Höchstrate (Mbit/s) | text | wie bisher | („10,5“) |
| `video.width` / `video.height` | Breite / Höhe | number, `row: "frame"` | wie bisher | wie bisher |
| `video.fallback_width` / `video.fallback_height` | Breite ohne Quelle / Höhe ohne Quelle | number, `row: "fallback_frame"` | wie bisher | wie bisher |
| `video.fallback_fps` | Bildrate ohne Quelle | select | wie bisher | wie bisher |
| `video.fit` | Einpassung | select | wie bisher | Mit Balken, Beschneiden, Strecken (Mit Balken) |
| `video.dnxhd_fit` | Einpassung | select | wie bisher | Mit Balken, Beschneiden (Mit Balken) |
| `video.scan` | Scan | select | wie bisher | wie bisher |
| `video.bufsize` | Puffer (Mbit) | text, **optional**, `advanced`, Hilfe „Leer = 2 × Bitrate“ | wie bisher | (leer) |
| `video.cpu_preset` | CPU-Preset | select, `advanced` | wie bisher | wie bisher |
| `video.nvenc_preset` | NVENC-Preset | select, `advanced` | wie bisher | wie bisher |
| `audio.bitrate` | Bitrate (kbit/s) | text | wie bisher | („320“) |

- Entfallen: `faststart` (immer `-movflags +faststart` bei MP4, MOV, M4A) und `video.nvenc_tune` (NVENC immer `-tune hq`). Gespeicherte Werte dieser Schlüssel werden ignoriert.
- Reihenfolge im Abschnitt „Video“: die `advanced`-Felder am Ende.
- Bitraten: `^[0-9]+([.,][0-9]+)?$` und Wert > 0, sonst „Ungültige Bitrate“ (Video in Mbit/s, Audio in kbit/s; Komma oder Punkt). `video.bufsize` nur prüfen, wenn gesetzt.
- Regeln von `validate_profile` sonst unverändert (Texte mit den neuen Auswahlwerten).

## 6 Plan

- Video: Bitrate `b` → `-b:v {b}M` (Komma als Punkt, Zahl ohne unnötige Nullen, `format(x, "g")`); Höchstrate ebenso; Puffer gesetzt → `{p}M`, leer → `{2 × b}M`. Audio: `-b:a {a}k`.
- Alte Stände (Jobs mit Werten wie `10M`, `320k`, `Einpassen`, `Füllen`) laufen weiter: Bitraten mit Endung `k`/`M` unverändert übernehmen (Puffer leer: doppelte Zahl mit derselben Endung); `Einpassen` = Mit Balken, `Füllen` = Beschneiden.

## 7 Kleine Fehler

- Preset speichern im Workflow sendet nur Einstellungen, die der Baustein deklariert (alte Schlüssel wie `target` entfallen); sonst „Unbekannte Einstellung: target“.
- Hauptmenüleiste im Editor: „{n} Module · {m} Verbindungen“ entfällt. Hinweise der Statusfläche werden bei Platzmangel mit „…“ gekürzt; die Schaltflächen rutschen nie in eine zweite Zeile.
- Platzhalter-Eingabe: über einem eingetragenen Platzhalter zeigt der Mauszeiger die Hand (`cursor: pointer`).
