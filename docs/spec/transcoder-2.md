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
- **Seite 3, bearbeiten:** „Name“ und Profilmaske mit den Werten des Stands, den der Ausgang trägt; „Abbrechen“ und „Speichern“ (`PUT /api/v1/profiles/{id}`). Nach „Speichern“ setzt das Modul alle Verweise auf dieses Profil auf den neuen Stand; die Seite bleibt offen (F82, [presets.md](presets.md)). Ohne Recht zum Ändern (`can_edit` false oder Profil nicht verwendbar) ist alles schreibgeschützt; nur „Zurück“.
- Ungespeicherte Moduleinstellungen bleiben beim Blättern erhalten; ungespeicherte Profileingaben entfallen bei „Zurück“ und „Abbrechen“. Schreibgeschütztes Modul oder gesperrte Einstellung: alle Seiten nur zum Ansehen.

## 4 Profilfeld-Vertrag (Ergänzung)

- Neue optionale Feldattribute: `row` (nicht leerer Text): aufeinanderfolgende sichtbare Felder mit gleichem `row` stehen nebeneinander in einer Zeile; `advanced` (`true`): das Feld steht im aufklappbaren Bereich „Erweitert“ am Ende seines Abschnitts (zu Beginn zu, öffnet sich bei einem Fehler darin). Andere Werte: „Modul {name}: ungültige profiles“.
- Alle `bool`-Felder der Profilmaske sind Checkboxen (keine Schalter).
- `POST /api/v1/profiles/validate` mit `{module_type_id, kind, values}` → `200 {"errors": {key: text}}` (leer = gültig), für jeden angemeldeten Nutzer, schreibt nichts. Fehler wie beim Anlegen (erst `field_errors`, sonst `validate_profile`). Unbekannter Baustein oder Profilart: `422` „Unbekannte Profilart: {kind}“.
- **Prüfung beim Tippen** (Profilmaske im Editor und auf der Seite „Module“): leere Pflichtfelder sofort rot; jede Änderung prüft nach 300 ms über `validate` (vorige Anfrage abgebrochen, veraltete Antworten verworfen). Fehler am Feld (rote Umrandung, Text). „Anlegen“/„Speichern“ nur frei, wenn Name gültig ist und die Prüfung des aktuellen Stands keine Fehler gemeldet hat; während der Prüfung frei (F80, [presets.md](presets.md)). Scheitert die Prüfanfrage selbst, gilt sie als fehlerfrei (der Server prüft beim Speichern).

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
- Keine Abwärtskompatibilität: alte Werte (z. B. `10M`, `320k`, `Einpassen`, `Füllen`, „Mit Balken“) werden nicht mehr verstanden (Martin, Runde 2; alte Profile neu anlegen).

## 7 Kleine Fehler

- Preset speichern im Workflow sendet nur Einstellungen, die der Baustein deklariert (alte Schlüssel wie `target` entfallen); sonst „Unbekannte Einstellung: target“.
- Hauptmenüleiste im Editor: „{n} Module · {m} Verbindungen“ entfällt. Hinweise der Statusfläche werden bei Platzmangel mit „…“ gekürzt; die Schaltflächen rutschen nie in eine zweite Zeile.
- Platzhalter-Eingabe: über einem eingetragenen Platzhalter zeigt der Mauszeiger die Hand (`cursor: pointer`).

## 8 Runde 2 (Nachträge)

Ersetzt widersprechende Punkte der Abschnitte 1–7.

### 8.1 Abschnitt „Container“

Felder untereinander, je eine Zeile, in dieser Reihenfolge: „Format“ (`container`, select), „Video“ (`video.enabled`, Checkbox), „Audio“ (`audio.enabled`, Checkbox), „Metadaten übernehmen“ (`metadata`, Checkbox). `row: "streams"` entfällt. Der Fehler „Video oder Audio auswählen“ steht unter „Audio“.

### 8.2 Einpassung

| key | Werte (Standard) |
|---|---|
| `video.fit` | „Mit Balken auffüllen“, „Skalieren und beschneiden“, „Auf Bildgröße verzerren“ („Mit Balken auffüllen“) |
| `video.dnxhd_fit` | „Mit Balken auffüllen“, „Skalieren und beschneiden“ („Mit Balken auffüllen“) |

Bedeutung: Balken = `pad`, Beschneiden = `crop`, Verzerren = nur skalieren. Alte Werte gibt es nicht mehr (keine Abwärtskompatibilität, Martin).

### 8.3 Puffer

`video.bufsize` „Puffer (Mbit)“: text, Pflichtfeld, `advanced`, Standard „auto“, Hilfe „auto = 2 × Bitrate“. Gültig: „auto“ (Groß-/Kleinschreibung egal, Leerzeichen am Rand egal) oder eine Bitrate wie in Abschnitt 5 (> 0); sonst „Zahl oder auto“. Plan: „auto“ → 2 × Bitrate.

### 8.4 Profilfeld-Vertrag: `options_if`

Neues optionales Attribut, nur für `select`; andere Formen ergeben „Modul {name}: ungültige profiles“.

- `options_if`: Liste von Regeln `{"if": {key: [Werte]}, "options": [Werte]}` (`if` wie `visible_if`, nicht leer; `options` nicht leer, Teilmenge von `options`). Die erste Regel, deren Bedingungen alle zutreffen, legt die wählbaren Optionen fest (Reihenfolge wie in `options`); trifft keine zu, sind alle wählbar. Bedingungen werten wie `visible_if` aus (Quelle muss sichtbar sein, fehlender Wert = Standard).
- Die Profilmaske zeigt nur wählbare Optionen. Ein gespeicherter, nicht wählbarer Wert bleibt sichtbar (als letzte Option) und trägt den Fehler der Prüfung.
- Der Server prüft `options_if` nicht selbst; die Regeln von `validate_profile` bleiben die Prüfung. Jede Regel muss zu ihnen passen (Test). Der Fehler steht am Feld, dessen Optionen gefiltert werden (z. B. „MP4 erlaubt ProRes nicht“ an „Codec“, nicht an „Format“).

### 8.5 Abhängige Auswahl im Transcode-Profil

Optionen eines Feldes hängen nur von Feldern darüber ab.

| Feld | Bedingung | Wählbar |
|---|---|---|
| `video.codec` | Format MP4 | H.264, H.265 |
| `video.codec` | Format MXF | DNxHD, DNxHR |
| `audio.codec` | Format MP4 oder M4A | AAC |
| `audio.codec` | Format MXF oder WAV | PCM |
| `audio.layout` | Format MXF | Mono |
| `video.fallback_fps` | Codec DNxHD und Klasse k | Bildraten der Klasse k (185x: 25) |
| `video.scan` | Codec H.265 | Progressiv |
| `video.scan` | Codec DNxHD und Klasse ohne Interlaced-Raten | Progressiv |
| `audio.mix` | Anzahl Spuren 2–16 | Erste Kanäle |

### 8.6 Werte sichtbar werdender Felder (Fehlerkorrektur)

Wird ein Feld sichtbar (z. B. „Start-Timecode“ nach „Timecode: Neu“) und hat noch keinen Wert, setzt die Profilmaske seinen Standard als Wert (Pflichtfeld ohne Standard: wie beim neuen Profil). Nach jeder Änderung passt sie außerdem jede sichtbare Auswahl an, deren Wert nicht mehr wählbar ist: Standard, wenn wählbar, sonst erste wählbare Option. Beim Laden eines Profils nur Standards fehlender sichtbarer Felder, keine Anpassung nicht wählbarer Werte.

### 8.7 Ausgänge am Modul

Zellen der Ausgangsschichten haben dieselbe Höhe wie die Ausgänge ohne Schichten (Watchfolder, „Erfolg“): Innenabstand oben 2 px, unten 7 px, Schriftgröße `xs`, keine Mindesthöhe. Ersetzt „Zellenhöhe +10 %“ aus Abschnitt 2.

### 8.8 Ausgangsliste (Seite 1)

Ersetzt den Punkt „Ausgangsliste“ in Abschnitt 3.

- Je Ausgang ein Eintrag mit zwei Zeilen. Zeile 1: Eingabefeld „Name“ (Platzhalter „Ohne Name“), daneben der Profilname, dann Pfeil hoch, Pfeil runter (an den Enden gesperrt) und Papierkorb. Zeile 2 (kleiner, gedimmt): Ordnerpfad.
- Profilname: Name des Profils (unbekannt: „Profil unbekannt“); ohne Profil „Kein Profil“ (gedimmt). Klick: mit Profil Seite 3 „Profil bearbeiten“, ohne Profil Seite 3 „Neues Profil“ für diesen Ausgang (schreibgeschützt ohne Profil: nicht klickbar).
- Ordnerpfad: Pfad des Ordners, leer „Kein Ordner“. Klick: Seite 2.
- Lange Texte enden mit „…“ (voller Text als Tooltip).
- Die Symbole `folder-input` und `settings` in der Liste entfallen.
- „Ausgang hinzufügen“ legt den Eintrag an (wie bisher) und setzt den Fokus in sein Namensfeld; Seite 2 öffnet sich nicht.
- Schreibgeschützt: Namensfeld gesperrt, Pfeile und Papierkorb gesperrt, Profilname (mit Profil) und Pfad öffnen die Seiten zum Ansehen.
- Rote Umrandung bei Fehlern, Aufleuchten beim Verschieben und „Höchstens 8 Ausgänge“ wie bisher.

### 8.9 Seite „Module“, Profile

In der Detailansicht eines Profils entfällt „Löschen“ (wie bei Presets); gelöscht wird über die Auswahl in der Liste und „Löschen“ in der Kopfleiste.

### 8.10 Workflow-Ansicht

Reiter „Bearbeiten“ mit Symbol `pencil` (wie im Teilen-Dialog) statt `rename`.

## 9 Runde 3 (Nachträge)

Ersetzt widersprechende Punkte der Abschnitte 1–8.

### 9.1 Ausgänge am Modul

Ersetzt 8.7 für Zellen mit seitlichem Anschluss. Zellen nebeneinander (Anschluss links/rechts): Innenabstand oben und unten je 4,5 px, Text vertikal mittig, gleiche Gesamthöhe. Breite Zelle mit Anschluss unten (`module-layer-output-wide`): weiter oben 2 px, unten 7 px.

### 9.2 Checkboxen im Profil

Alle `bool`-Felder des Profils sind wie die übrigen Felder angeordnet: Feldname links, gedimmt (`form-field-label`), die Checkbox rechts in der Steuerspalte, auf einer Linie mit Eingabefeldern und Dropdowns. Fehler und Hilfe stehen unter der Checkbox.

### 9.3 Puffer

Ersetzt die Hilfe in 8.3: `video.bufsize` hat keine Hilfe mehr. Alles andere wie 8.3.

### 9.4 Ausgangsliste (Seite 1)

Ersetzt 8.8, soweit widersprechend.

- Zeile 1: Eingabefeld „Name“, Dropdown „Profil“, Stift „Profil bearbeiten“, Pfeil hoch, Pfeil runter, Papierkorb.
- Dropdown: ohne Profil zuerst „Profil wählen“ (nicht wählbar); dann die Profile der Art (Name, wie bisher sortiert; ein nicht verfügbares aktuelles Profil bleibt sichtbar); zuletzt „Neues Profil“ (nur bearbeitbar). „Neues Profil“ öffnet Seite 3 „Neues Profil“ für diesen Ausgang. Ein gewähltes Profil wird übernommen wie bisher auf Seite 2 (inkl. Umbenennen des Ausgangs).
- Stift (`pencil`): öffnet Seite 3 „Profil bearbeiten“; ohne Bearbeitungsrecht nur zum Ansehen; gesperrt, solange kein Profil gewählt ist.
- Zeile 2: gesamter Ausgangspfad in gedimmtem Orange: Ordner, Dateiname, Endung (Format des Profils, klein, z. B. `.mp4`; ohne bekanntes Profil ohne Endung). Platzhalter als `<name>` statt `{name}`. Leerer Ordner: „Kein Ordner“ (grau).
- Lange Pfade werden in der Mitte gekürzt: Anfang (Server und Freigabe bzw. Laufwerk und erster Ordner) und Ende (Dateiname und so viele Ordner davor wie passen) bleiben, dazwischen `...`, z. B. `\\10.0.77.11\Ingest\...\Proxy\name_profil.mp4`. Voller Pfad als Tooltip.
- Klick auf den Pfad öffnet Seite 2.

### 9.5 Seite 2 „Ausgangspfad“

Titel „Ausgangspfad“. Nur die Felder „Ordner“ und „Dateiname“; „Name“ und „Profil“ entfallen.

## 10 Runde 4

Ersetzt widersprechende Punkte der Abschnitte 1–9.

### 10.1 Ausgänge am Modul (alle Bausteine mit Ausgangsschichten)

- Ersetzt in Abschnitt 2 „ein übriger letzter Ausgang steht links“ und „gibt es nur einen der beiden, steht er links“: Jede Zeile mit genau einem Ausgang ist eine breite Zelle (`module-layer-output-wide`): Text mittig, Anschluss unten in der Mitte. Bei einer ungeraden Zahl übriger Ausgänge ist das der letzte (Martin).
- Ein Ausgang aus den Einstellungen ohne Namen zeigt am Modul keinen Text, auch nicht seine Kennung (z. B. `r_c3737…`); die Zelle und ihr Anschluss bleiben, Verbindungen bleiben an der Kennung (Martin).
- Unverändert: Ein Ausgang ohne Namen macht das Modul ungültig („Ausgang {n}: Name fehlt“).

### 10.2 Encoder

`encoder` hat keine Hilfe mehr; „Automatisch nutzt NVENC, wenn Worker und Profil es können“ entfällt (Martin).

### 10.3 Seitenleiste der Module (alle Bausteine, alle Seiten der Seitenleiste)

- Feldnamen-Spalte 104 px statt 200 px, Abstand zum Feld 8 px statt 12 px (Martin: Abstand wesentlich kleiner). Gilt für „Preset“, alle Einstellungen (z. B. „Encoder“), die Felder im aufgeklappten Ausgang und die Profilmaske in der Seitenleiste. Feldnamen brechen bei Platzmangel um (an Leerzeichen und Bindestrichen, notfalls im Wort) und werden nie abgeschnitten. Felder, die in einer Zeile nebeneinander stehen (z. B. „Breite“ und „Höhe“ im Profil), behalten den Feldnamen über dem Feld. Außerhalb der Seitenleiste (Seitenpanels, Seite „Module“) bleibt alles wie bisher.
- Einheitliche Höhe 28 px für Eingabefelder, Dropdowns, Platzhalterfelder und Schaltflächen; Icon-Schaltflächen 28 × 28 px (Martin: Felder so hoch wie die Icons).
- Breite der Seitenleiste: mindestens 360 px (bisher 260 px), höchstens 640 px, Start 360 px; eine gespeicherte kleinere Breite wird auf 360 px angehoben. Bei 360 px ist alles lesbar: kein waagrechter Scrollbalken, Feldnamen vollständig, die Spalte neben einem Feldnamen (Feld samt Knöpfen) mindestens 200 px breit (Martin: Mindestbreite).
- Lange Pfade: Die Ausgangsliste ist nie breiter als die Seitenleiste. Kürzung wie 9.4: Anfang (Server und Freigabe bzw. Laufwerk und erster Ordner) und Ende (Dateiname und so viele Ordner davor wie passen) bleiben, dazwischen `...`, z. B. `\\10.0.77.11\Atom_Onlining\...\<name>.mp4`. Kürzeste Form ist immer `Anfang\...\Dateiname`; passt auch sie nicht, endet sie mit „…“. Voller Pfad als Tooltip.

### 10.4 Ausgangsliste (Seite 1): aufklappbare Ausgänge

Ersetzt 8.8, 9.4 und 9.5 (Martin: Konzept A).

- Je Ausgang ein Kasten mit Kopfbereich. Zeile 1: Pfeil (`chevron-right` zugeklappt, `chevron-down` aufgeklappt), Name (fett; leer „Ohne Name“, gedimmt), danach gedimmt ein Mittenpunkt „·“ als Trennzeichen mit je `--space-2` Abstand zu Name und Profilname (Martin), dann gedimmt der Profilname (Name des verwendeten Profils; unbekannt „Profil unbekannt“; ohne Profil „Kein Profil“). Rechts Pfeil hoch, Pfeil runter (an den Enden gesperrt), Papierkorb. Name und Profilname enden bei Platzmangel mit „…“ (voller Text als Tooltip); der Name nimmt höchstens 60 % der Breite, der Profilname den Rest.
- Zeile 2: Ausgangspfad wie 9.4 (gedimmtes Orange, Platzhalter als `<name>`, Endung aus dem Profilstand; leerer Ordner „Kein Ordner“ grau), gekürzt nach 10.3.
- Ein Klick auf den Kopfbereich (Pfeil, Name, Profilname, Pfad; nicht die Schaltflächen rechts) klappt den Ausgang auf bzw. zu (`aria-expanded`). Höchstens ein Ausgang ist aufgeklappt; klappt man einen anderen auf, klappt der bisherige zu (Martin). Der aufgeklappte Ausgang bleibt aufgeklappt, solange das Modul gewählt ist, auch nach „Zurück“ von der Profilseite und beim Verschieben; nach dem Entfernen oder beim Wechsel zu einem anderen Modul ist keiner aufgeklappt.
- Aufgeklappt stehen darunter die Felder wie alle Einstellungen (Feldname links, Feld rechts, 10.3): „Name“ (Eingabefeld, Platzhalter „Ohne Name“), „Profil“ (Dropdown wie 9.4, daneben Stift `pencil` „Profil bearbeiten“, gesperrt ohne Profil), „Ordner“ (Platzhalterfeld, Rechner-Chip und Datei-Dialog `folder-open` „Ordner wählen“ wie bisher), „Dateiname“ (Platzhalterfeld).
- Platzhalterfelder wie bisher: `<` öffnet die Liste der Platzhalter; gesetzte Platzhalter stehen als `<platzhalter>` in Orange und sind anklickbar. Es gibt keine Platzhalter-Knöpfe unter den Feldern (Martin).
- Fehler stehen unter dem betroffenen Feld, ein Fehler des ganzen Ausgangs unter den Feldern. Ein fehlerhafter Ausgang ist rot umrandet, auch zugeklappt.
- „Ausgang hinzufügen“ legt den Ausgang an wie bisher, klappt ihn auf (der bisherige klappt zu) und setzt den Fokus in „Name“. Aufleuchten beim Verschieben und „Höchstens 8 Ausgänge“ wie bisher.
- Schreibgeschützt: Auf- und Zuklappen bleibt möglich; Felder, Pfeile und Papierkorb gesperrt; der Stift öffnet die Profilseite zum Ansehen.
- Die Seite „Ausgangspfad“ (Seite 2) entfällt.

### 10.5 Profilseite: „Als neues Profil speichern“

- Seite 3 „Profil bearbeiten“ mit Recht zum Ändern: Schaltflächen „Abbrechen“, „Als neues Profil speichern“ (Symbol `plus`), „Speichern“ (primär). Ohne Recht zum Ändern unverändert (alles schreibgeschützt, nur „Zurück“).
- „Als neues Profil speichern“ legt aus Name und Werten der Maske ein neues Profil derselben Art an (`POST /api/v1/profiles`, wie „Neues Profil“); das bearbeitete Profil bleibt unverändert. Danach trägt dieser Ausgang das neue Profil (Stand 1; Namensregel beim Profilwechsel wie bisher), andere Ausgänge behalten ihr Profil, und die Seite bleibt mit dem neuen Profil offen (F82, [presets.md](presets.md)).
- Der Name muss sich von allen Profilen dieser Art unterscheiden, auch vom bearbeiteten; sonst steht unter „Name“ „Name bereits vergeben: {Name}“ und nichts wird angelegt. Sonst gelten dieselben Prüfungen und Fehlermeldungen wie bei „Anlegen“.
- Während des Speicherns sind „Abbrechen“, „Als neues Profil speichern“, „Speichern“ und „← Zurück“ gesperrt (wie beim Speichern eines Presets).
