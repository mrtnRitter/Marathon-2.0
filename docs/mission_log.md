# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 16.12.2026

---

## Fahrplan

1. **Profile & Presets** – umgesetzt, Abnahme über `docs/approval.md`
2. **Module:** Modul für Modul in der Reihenfolge unter „Geplant“

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.


### Module – übergreifende Entscheidungen

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Schutz – Marathon 2.0 schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen bis zur Inbetriebnahme nur gegen Testfelder oder bleiben ausgeschaltet
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Transcoder

Erweiterung des bestehenden Transcode; die Profile sind das Herzstück (Martin). Vorlage: `PROGRESS-MAM/Transcoder`. Transcode macht nichts anderes, als einen Eingangsstream mit einem Profil in einen Ausgangsstream zu schreiben; Prüfen, Reparieren und Weichen übernehmen vor- und nachgeschaltete Module (Martin). Das Preset kümmert sich um Ein- und Ausgabe, das Profil sagt, was wie gewandelt wird (Martin). Merge ist ein eigener Release (Martin).

#### Fehler

- [ ] Seite „Module“ zeigt bei Transcode weder die Tabelle „Profile“ noch „Neues Profil“, auch nach Neubau und Neuladen (Martin)
  - Ursache: `GET /api/v1/module-types` liefert `profiles` nicht; `list_module_types` liest nur die Spalten der Tabelle `module_types`, `sync_module_types` speichert `profiles` nicht. Die Oberfläche blendet Tabelle und Knopf deshalb bei allen Bausteinen aus, unabhängig von vorhandenen Profilen (CodeZilla)
  - Die Abnahme „Release Profile & Presets“ (Profile) in `docs/approval.md` ist erst nach der Korrektur möglich

#### Profile

- [ ] Profilmaske nach bekannten Transcodern (HandBrake, Shutter Encoder, Adobe Media Encoder) (Martin)
  - Oben zwei Checkboxen „Video“ und „Audio“: gecheckt = dieser Stream wird gerechnet, sonst nicht; die Optionen eines nicht gecheckten Streams sind ausgeblendet; ohne beide lässt sich das Profil nicht speichern (Martin)
  - Video-Profil mit reiner Tonquelle: Schwarzbild mit dem Ton der Quelle; Audio-Profil mit stummer Quelle: Tonspuren nach Profil, digital stumm (Martin)
  - Video: H.264, H.265, ProRes, DNxHD, DNxHR (eigener Codec); Ratensteuerung (konstante oder variable Bitrate, konstante Qualität) mit Bitrate, Höchstrate und Puffer; Bildgröße „wie Quelle“ oder fest mit Einpassen, Füllen oder Strecken; Farbraum „wie Quelle“ oder BT.709; Pixelformat bzw. Bittiefe (CodeZilla, von Martin bestätigt)
  - „Bildgröße wie Quelle“ verlangt einen Ersatzwert für Quellen ohne Bild (Martin); dazu eine Ersatz-Bildrate, denn eine reine Tonquelle hat keine (CodeZilla)
  - Halbbilder als Ziel: „progressiv“, „interlaced, oberes zuerst“, „interlaced, unteres zuerst“ (Martin, Werte CodeZilla)
  - Kein Deinterlacing im Transcode, das wird ein eigenes Modul (Martin): Interlaced Quelle mit progressivem Ziel brennt die Halbbilder ein; das prüft man mit der Analyse und lenkt es über eine Weiche. Progressive Quelle mit interlaced Ziel ergibt PsF (Martin)
  - Das heutige automatische Deinterlacing (`bwdif` nach `field_order`) entfällt (CodeZilla nach Martin)
  - Interlaced bleibt interlaced: Skalieren nur halbbildweise; weicht die Halbbild-Reihenfolge der Quelle vom Ziel ab, geht der Ausgang auf „Fehler“, Transcode verschiebt keine Halbbilder (CodeZilla)
  - DNxHD: Auswahl der Bitratenklassen (z. B. 175x, 185x); DNxHD erzeugt immer ein HD-Bild, Transcode skaliert automatisch auf diese Größe und behält das Seitenverhältnis der Quelle; die Bildrate der Klasse steht zur Kontrolle im Formular, nicht änderbar (Martin)
  - Passt die Bildrate der Quelle nicht zur DNxHD-Klasse, geht der Ausgang auf „Fehler“ mit „DNxHD {Klasse} passt nicht zur Bildrate der Quelle ({fps})“; für DNxHD nur „Einpassen“ oder „Füllen“, kein „Strecken“ (CodeZilla)
  - Bildrate immer wie die Quelle; Transcode wandelt keine Bildrate (Martin)
  - Timecode: „wie Quelle“ oder neu setzen (Martin)
  - Ton: AAC oder PCM, Bitrate, Abtastrate, Bittiefe; Anzahl der Ausgabespuren unabhängig von der Quelle, z. B. Quelle 6 Kanäle, Ausgang 2 als Stereo = die ersten 2 Kanäle, kein Downmix aller 6 (Martin)
  - Je Spur „Mono“ oder „Stereo“; belegt mit den Quellkanälen der Reihe nach über alle Spuren der Quelle; fehlende Kanäle bleiben digital stumm; die Mischung aller Kanäle zu Stereo bleibt als Wahl; WAV hat einen Stream, mehrere Spuren werden dort Kanäle einer Datei (Martin)
  - Container: MP4, MOV, MXF, WAV, M4A; zulässig je Container: MP4 = H.264/H.265 + AAC, M4A = AAC, MOV = alle Video-Codecs + AAC oder PCM, MXF = DNxHD/DNxHR + PCM, WAV = PCM in einem Stream (CodeZilla)
  - NVENC nur für H.264 und H.265; ProRes und DNx laufen immer auf der CPU (CodeZilla)
  - Es gibt noch keine Profile (Martin); die neue Maske kommt ohne Übernahme alter Werte (CodeZilla)
- [ ] Profil anlegen im Workflow-Editor: Die Auswahl „Profil“ eines Ausgangs zeigt die zur Verwendung freigegebenen Profile und „Neues Profil“ (Martin)
  - Das Seitenpanel des Moduls wechselt zur Profilmaske (Kopfzeile „← {Modulname}“) und nach „Anlegen“ zurück, das neue Profil steht dann im Ausgang; ungespeicherte Moduleinstellungen bleiben erhalten; heutige Breite, senkrecht scrollen (Martin)
- [ ] Seite „Module“: Profile unter der Tabelle „Presets“, „Neues Profil“ in der Hauptmenüleiste (besteht, siehe Fehler); dieselbe Maske im Seitenpanel wie im Editor (Martin)
- „Neues Preset“ und „Neues Profil“ bleiben vorerst beide hervorgehoben; aufgeräumt wird mit allen Hauptleisten (Backlog „Oberfläche“) (Martin)

#### Ausgänge

- [ ] „Renditions“ heißen „Ausgänge“, der Knopf „Ausgang hinzufügen“ (Martin)
  - Ein Ausgang hat ein Profil; sein Name ist anfangs der Profilname und lässt sich umbenennen (Martin)
  - Globale Einstellungen (z. B. Encoder) und Ausgänge mit eigenen Einstellungen, je Ausgang Ordner und Dateiname (Martin)
  - Encoder global (Automatisch, CPU); je Ausgang prüft Transcode, ob sein Profil auf GPU (NVENC) oder CPU läuft (Martin)
  - Fester Ausgang „Original“: immer da, nicht umbenennbar, nicht löschbar, nicht in der Liste der Ausgänge, nur am Modul im Workflow sichtbar (Martin)
  - Hinzufügen und Löschen eines Ausgangs zeigt das Modul im Editor sofort (Martin)
  - Die Kennung eines Ausgangs bleibt bei Umbenennen und Profilwechsel gleich, Verbindungen bleiben (CodeZilla)
  - Wählt man ein Profil, übernimmt ein noch nicht umbenannter Ausgang dessen Namen; eine spätere Umbenennung des Profils ändert den Ausgang nicht (CodeZilla)
  - Höchstens 8 Ausgänge; ein Workflow braucht mindestens einen, ein Preset darf keinen haben (CodeZilla)
- [ ] Ausgänge in Schichten unter dem Modul; ersetzt Block „Original“ und Ausgangs-Knoten (Release B, B2) (Martin)
  - Stand: Transcode zeigt den Seitenarm „Original“ nicht (Martin)
  - Unterste Schicht immer „Abgelehnt“ und „Fehler“
  - Darüber die Ausgangszeilen: von links nach rechts, dann die nächste Zeile; „Original“ steht immer links in der ersten Ausgangszeile, danach die Ausgänge in der Reihenfolge der Liste (Martin)
  - Ändert sich die Liste, sortieren sich die Ausgänge sofort neu; Verbindungslinien wandern mit (Martin)
  - Pfeile zum Verschieben der Ausgänge nach oben und unten; der verschobene Ausgang leuchtet kurz auf; Editor und Verbindungslinien folgen sofort
  - Gilt sinngemäß für alle Module mit Ausgängen, Kopie oder Original, z. B. Kopieren; Kopieren wird in diesem Release mit umgestellt (CodeZilla)

#### Platzhalter, Dateinamen und Ordner

- [ ] Dateiname und Ordner je Ausgang: feste Vor- und Nachsilben und Platzhalter; vorerst „name“, „profil“ (Name des Profils, bisher `{rendition}`) und „ausgang“ (Name des Ausgangs); mehr Platzhalter kommen mit dem Ausbau von „Umbenennen“ (Martin)
- [ ] Platzhalter-Eingabe als globales Bauteil der Oberfläche, zuerst in Dateiname und Ordner von Transcode; Kopieren und Umbenennen bleiben vorerst unverändert (Martin)
  - Auslösezeichen und Weitertippen zeigt passende Platzhalter, Tab springt durch die Treffer, Enter trägt ein, wie im Ordner-Dialog (Martin)
  - Ein eingetragener Platzhalter erscheint orange und anklickbar; ein Klick öffnet die Auswahl erneut zum Ändern (Martin)
  - Gespeichert wird weiter `{name}`; die Anzeige ist Sache des Bauteils (CodeZilla)
  - Auslösezeichen `<`: in Windows-Dateinamen verboten, ohne Bedeutung in Ordnerpfaden, Netzpfaden und Dateifiltern; es wird nicht gespeichert, nur der eingetragene Platzhalter (Martin)
- [ ] Namenskonflikt still mit `_1` lösen (Martin)
  - Weiter mit `_2`, `_3` …; gilt auch, wenn zwei Ausgänge im selben Lauf denselben Namen ergeben; das Umbenennen der Teil-Datei überschreibt nie (CodeZilla)
  - Ersetzt in der Spec „Datei existiert bereits“ → „Fehler“ (Kopieren löst Konflikte weiter nur mit „Namenskonflikt lösen“)

#### Pflichtfelder

- [ ] Preset auf der Seite „Module“: keine Pflichtprüfung und keine rote Umrandung; ein Preset darf bewusst Felder frei lassen, die der Nutzer im Workflow füllt. Speichern geht heute schon, die Felder werden aber rot umrandet (Martin)
- [ ] Schloss und Auge einer Pflichteinstellung sind gesperrt, solange sie keinen Wert hat (Martin); der Server lehnt ein Preset mit gesperrter oder ausgeblendeter leerer Pflichteinstellung ebenfalls ab; bei „Ausgänge“ zählen alle Pflichtfelder der Zeilen (CodeZilla)
- [ ] Modul im Workflow: Pflichtprüfung und rote Umrandung gelten (Martin; die Spec ist richtig, unterscheidet die beiden Fälle aber noch nicht)
  - Entfällt in `profiles.md`: „Presets lassen sich so nicht speichern“ (Profil fehlt); die Prüfung von Form und Verweis (unbekanntes Profil) bleibt (CodeZilla)

#### Transcode

- [ ] Einlesen: ffprobe liest die Quelle; „Abgelehnt“ nur, wenn die Datei nicht lesbar ist, weder Bild noch Ton hat oder die Dauer unbekannt ist; „Kein Videobild“ entfällt (CodeZilla nach Martin)
  - Keine Ton-, Rand- oder Interlace-Reparatur und kein `silence_expected` im Transcode; das machen eigene Module (Martin)
- [ ] Ein Lauf für alle Ausgänge: Alle Ausgänge eines Moduls entstehen in einem ffmpeg-Lauf mit einem Lesevorgang der Quelle; kein stilles Mehrfachlesen und kein Nachrechnen einzelner Ausgänge. Wer mehrfach lesen will, nimmt mehrere Transcode-Module (Martin)
  - Scheitert der Lauf, ist der ganze Lauf „Fehler“, auch wenn nur ein Ausgang betroffen ist; Teil-Dateien des Laufs werden gelöscht (Martin; wie heute)
  - Das Quell-Asset läuft dann wie heute über „Fehler“ statt über „Original“, der Grund steht im Asset-Log; nennt ffmpeg den betroffenen Ausgang, nennt das Log Ausgang und Profil (CodeZilla)
  - Ein erneuter Lauf rechnet alle Ausgänge neu (CodeZilla)

### Release Modul „Wenn“ (Weiche)

- [ ] Weiche nach Metadaten und Dateisystem, z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, `veritone_id` vorhanden, Datei vorhanden
  - **E4** Regeln von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
  - **E29** Bedingungen auf Metadaten (E4), Listen (E28) und Dateisystem („Datei vorhanden“); je Regel ein Ausgang plus „Sonst“. Die Bedingung „steht auf Liste“ kommt mit dem Release Modul „Liste“ (CodeZilla)
  - **E5** Beispiel Clip ohne Veritone-ID: Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)

### Release Modul „Liste“

- [ ] Benannte Liste für alle Workflows: Assets auf eine Liste setzen, Liste als Quelle, Bedingung „steht auf Liste“ im Wenn-Modul (Martin)
  - **F3** Zweck – zum Ansehen und zum Übergeben an andere Workflows oder Module (Sammeln); Beispiel: 200 Restores scheitern am fehlenden Band, genau diese Assets sammeln, Band einlegen, nur sie neu restoren; Listen erlauben weitere Sortierungen: eine große Suche, dann mehrfach filtern über Weichen in verschiedene Pfade
  - **E28** Modell – benannte Liste in der Datenbank, für alle Workflows; Einträge mit Asset-Bezug oder Schlüssel und Status; Module „Auf Liste setzen“, Liste als Quelle und Bedingung „steht auf Liste“ im Wenn-Modul; der Interpreter füllt eine Liste aus Excel, CSV oder JSON (ersetzt E6, E7)
  - **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), Analyse und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → Analyse → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
  - **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
  - Anwendungsfälle: FFE-Liste als Bedingung (F4), Zielordner je Kollektion, Testliste als Quelle (E20), Liste „auf FTP“ (F11)

### Release Modul „Interpreter“

- [ ] Liest externe Dateien (Excel, CSV, JSON), füllt daraus eine Liste und speist die Werte als Bedingung ins Wenn-Modul ein (Martin)
  - **F4** Beispiel FFE: „Name ist Element von Liste FFE“ → Merge mit Preset „ffe_filmtafel“ → Transcode (Release Merge); setzt `ffe_tafel` (Vorlage: FFE-Abgleich im alten Marathon)
  - **E18** (Teil) „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul nach Kollektion und Identifier-Präfix (Vorlage: `expected_silence`/`silent_clips`)
  - `silence_expected` liest nur noch die Analyse, nicht Transcode (Martin)

### Release Modul „Fileingest“

- [ ] Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt; sie bekommt keine Assets
  - **F5** Vorarbeiten (vorhandene Master und Proxys) erfasst der Fileingest; ersetzt „Datei finden nach Muster“ (Vorlage: `ingest-master`, `ingest-proxy` über die DEFA-ID)
  - Ausgabeordner als Quelle für einen zweiten FTP-Durchgang (F11)

### Release Prioliste nach Metadaten

Erweiterung der bestehenden Prioliste.

- [ ] Reihenfolge je Modul nach Metadatum (z. B. Kollektion; Vorlage `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - **E11** Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- [ ] Das Modul Prioliste bekommt einen Eingang und wirkt als Filter: Alle Assets gehen hinein, werden nach der Prio neu sortiert und gehen in neuer Reihenfolge hinaus (Martin)
  - Offen: Verhältnis zu E11 (Prioliste je Modul über den Datenausgang), geklärt bei der Überarbeitung des Moduls
- [ ] „Bearbeiten“ und „Entfernen“ nur als Symbol (Martin)

### Release Analyse

Erweiterung der bestehenden Analyse. Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft die Analyse gegen das Referenzbild der FFE-Tafel aus dem Preset-Ordner
- [ ] Prüfplan „Ton“, z. B. für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
  - **E18** Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; im Prüfplan „Ton“ gilt die Ausnahme „Stille erwartet“ nicht (wie AQC)
- [ ] Profildialog überarbeiten (Martin)

### Release Modul „API“

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/editshare.py`, `veritone.py`).

- [ ] Baustein „API“ mit Adaptern je System im Kern: EditShare, Veritone und „REST allgemein“ für fremde Systeme; Anbindungen unter Einstellungen → „Anbindungen“ (E24)
- [ ] Preset bzw. Variante „EditShare“ mit der Aktion „Felder lesen“ (EditShare-Feld → Metadatum) oder „Felder schreiben“ (Muster → EditShare-Feld); Feldliste, Zuordnung und „Clip finden über“ im Preset
  - Anwendungsfall: EditShare-Feld `39d 10 Mbit Proxy Path` mit dem Pfad des Proxys setzen
- [ ] Preset „Veritone – Felder lesen“
- [ ] Fehler beim Schreiben: Versuchsregel, danach „Fehler“
  - **E23** Versuchsregel, danach Ausgang „Fehler“; im Workflow führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- Entschieden: ein Baustein „API“; je System ein Adapter im Kern (EditShare, Veritone, dazu „REST allgemein“ für fremde Systeme); die spezifische Ausprägung ist ein Preset bzw. eine Variante; ersetzt „ein Baustein je System“ (Martin, Schnitt CodeZilla)
- Entschieden: Prüfen übernimmt das nachgeschaltete Wenn-Modul (F10); die Suche ist ein eigener Quellbaustein ohne Eingang auf denselben Adaptern (CodeZilla)

### Release Quelle „EditShare-Suche“

Vorlagen: `PROGRESS-MAM/ES-Search`, Searcher, altes Marathon (`update-index`; `core/search.py`, `veritone.py`, `index.py`). Nutzt die Adapter aus dem Release Modul „API“.

- [ ] EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - **F8** Zeitpunkt – eigener Zeitplan, bei jedem Workflow-Lauf (auch nach Zeitplan) und manuell
  - **F9** wiederholte Suche – wie heute
  - **F10** unvollständige Metadaten – Suche wie heute (der Searcher ist Vorlage), sie liefert leere Felder; ein nachgeschaltetes Wenn-Modul prüft die kritischen Metadaten und gibt die Assets frei
  - **E21** Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset

### Release Modul „Letzte Prüfung“

Vorlagen: altes Marathon (`send-to-ftp`; `core/ftpcheck.py`).

- [ ] Prüft je Asset neu in EditShare und Veritone, z. B. vor dem FTP
  - **E22** Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
  - FTP-Durchgang siehe F11

### Release Modul „Restore (ARK)“

Vorlagen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- Entschieden: Baustein „ARK Restorer“, aufgesetzt als universeller Restore-Baustein, der über eine API Daten von LTO herstellt; die Besonderheiten von EditShare ARK (große Jobs, Bandsperren) liegen im ARK-Teil; eine allgemeine Ableitung erst, wenn andere Restore-Systeme bekannt sind (Martin)
- [ ] Baustein „Restore (ARK)“: kleine Sammeljobs nach Hauptband, Anzahl und Größe aus dem Preset; Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - **F12** Jobs – große Jobs lohnen sich nicht; 2 kleine Jobs, weil es 2 Laufwerke gibt
  - **E30** Jobs – nur kleine Sammeljobs; Anzahl gleichzeitiger Jobs und Dateien je Job kommen aus dem Preset (z. B. 2 × 50); keine Höchstzahl im Kern
  - **E25** Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
  - **E26** Datei des Assets – nach dem Restore der Clip-Ordner; aufgeräumt wird mit dem Baustein „Löschen“ (Datei oder Ordner des Assets)
  - **E27** Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit die ARK API es erlaubt; bei Pause läuft er zu Ende wie jeder Job
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Release Modul „Mail senden“

- [ ] Modul, das aus einem Workflow eine Mail versendet; nutzt den zentralen Mailversand (Martin)
  - Offen: Empfänger, Betreff und Inhalt (z. B. mit Metadaten), Versand je Asset oder gesammelt

### Release Modul „Merge“

Eigener Release, später, keine Prio (Martin). Vorlage: `PROGRESS-MAM/Transcoder` (Abschnitt „Merge und Timecode“, FFE-Regeln im Marathon-Adapter).

- [ ] Neues Modul „Merge“: macht aus mehreren Quellen einen Stream; dieser geht in Transcode als Quelle, Transcode speichert ihn als Datei (Martin)
  - Vorschlag: Merge schreibt keine Datei, sondern legt die Zusammenstellung (Segmente in Reihenfolge) am Asset ab; Transcode rendert sie in seinem einen ffmpeg-Lauf (wie `merge` im Transcoder). Segmente: Datei, Schwarzbild mit Sekunden, die Quelle selbst. Ausgänge „Erfolg“, „Abgelehnt“ (Segment fehlt, mehrdeutig oder passt nicht), „Fehler“
  - Offen: Merge allgemein (Segmente frei im Preset) oder nur FFE; Assets ohne `ffe_tafel` (durchreichen oder Weiche über das Wenn-Modul)
- [ ] FFE-Filmtafel: Merge liest `ffe_tafel` (FFE-Tafel bzw. Referenzclips); bei `true` Tafel-Clip + 1 s Schwarz + Film, der Film beginnt beim alten Start-TC (Vorlage: 9 s Tafel + 1 s Schwarz = 10 s vor dem Film); daraus entsteht im Transcode der neue Master mit FFE-Tafel
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort; angepasst: der Ordner steht im Merge-Preset (CodeZilla)
  - Auswahl wie Vorlage: genau der FFE-Clip mit Bildgröße und fps der Quelle; keiner oder mehrere → „Abgelehnt“; Segmente ohne Ton → Stille
  - Vorlage: `silence_expected` zusammen mit `ffe_tafel` → „Abgelehnt“ zur manuellen Prüfung; ist das Interlacing für den neuen Master unklar, „Abgelehnt“ ohne Rendern
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach der Analyse
  - E14 angepasst: „Erfolg“ ist der Ausgang des jeweiligen Profils; der neue Master ist ein Ausgang mit Master-Profil statt eines festen Ausgangs „Neuer Master“ (CodeZilla)
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, die bestandene Analyse gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
  - Anwendungsfall: Interpreter/Wenn setzt `ffe_tafel` (F4) → Merge (Preset „ffe_filmtafel“) → Transcode (Ausgänge Proxy und Master) → Analyse mit Referenzbild (Release Analyse)

### Release Modul „Reports“

Niedrige Priorität, ganz hinten (F1).

- [ ] **F1** ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“
- [ ] Berichte: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten Analyse-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest (Vorlage: Berichte des alten Marathon)

## Backlog

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
  - Über ein Modul oder die Workflow-Ansicht, nicht über die Asset-Liste des Workflows (Martin)
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)


### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

### Worker

- [ ] Workereinstellungen: Oberfläche überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - Erst nach Inbetriebnahme von Prod: Dev nimmt keine Worker-Clients an, die Einstellungen lassen sich erst dort wieder ansehen (Martin)
  - Stand: Reihenfolge Zeitplan, dann Programme, dann Leerlauf; der Leerlauf zählt nur, wenn der Zeitplan es erlaubt und kein gesperrtes Programm läuft
  - Offen: was an der Oberfläche geändert wird und ob die Rangfolge so bleibt (Martin)

### Mailversand

- [ ] Versand über Microsoft Graph API (Microsoft 365) als weitere Methode neben SMTP; SMTP bleibt die universelle Methode
  - Offen: Details klärt Martin (App-Registrierung im Tenant, Berechtigung zum Senden, Wahl der Methode in Einstellungen → Mailversand); Einrichtung wie bei SMTP nur über die Oberfläche, Daten nur in der Datenbank

### Zugang und Sicherheit

- [ ] Anbindung an übergeordnetes Ökosystem (SSO / Landingpage mit Tool-Übersicht ohne zweiten Login in Marathon; nutzt `AuthProvider` und `users.external_subject` aus dem Release Zugang & Nutzer)
  - Offen: Übernimmt der übergeordnete Server nur den Login oder auch mehrere Instanzen/Mandanten?
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Zugang über das Konto „Server“ per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für Nutzer, aber nur mit deren Elementen; der Papierkorb des Admins zeigt alles (Martin)
  - Stand: Seite und Schnittstelle des Papierkorbs sind nur für Admins freigegeben

### Medien

- [ ] Reparaturmodule: Ton belegen (hörbare Kanäle, Dubletten), schwarze Ränder entfernen, Deinterlacing mit Analyse; Transcode repariert nichts (Martin; Vorlage: Fixes im `PROGRESS-MAM/Transcoder`)
- [ ] Bildrate wandeln: eigenes Modul, erst bei Bedarf (Martin)

### Oberfläche

- [ ] Alle Hauptmenüleisten als HTML rendern zum Vergleich und zur Vereinheitlichung; Regel: es gibt immer einen Knopf, der orange oder rot hervorgehoben ist (Martin)
  - Stand: Die Seite „Module“ hebt „Neues Preset“ und „Neues Profil“ vorerst bewusst beide hervor (Martin)
- [ ] Seite „Module“, Hauptmenüleiste: „Löschen“ nicht rot, sondern normal (Martin)
- [ ] Seite „Module“: Preset ebenfalls ausblendbar, falls kein Logikfehler (Martin)
  - Offen: wo ausgeblendet (Palette, Moduleinstellungen?) und ob Name und Beschreibung des Presets im Modul trotzdem verfügbar bleiben (Martin)

### Doku

- [ ] Versionsregel vereinheitlichen: `AGENTS.md` (2.0.0 bis zum Produktivbetrieb) widerspricht `docs/spec/dev-prod.md` und README (ab 0.1.0, je Release letzte Stelle +1) – Offen: welche gilt (Martin)

### Dateiserver

- [ ] Datei-Dialog unter Windows: Die Anmeldung an den Dateiserver liegt außerhalb des Zeitlimits von 10 s; ein hängender Server lässt den Dialog länger warten (bestand schon vor dem Release Dateiserver-Zugang & Feinschliff)
- [ ] Datei-Dialog unter Linux: Eine fehlende Freigabe meldet „nicht lesbar“ (502) statt „nicht gefunden“ (404), weil der Helfer „nicht gefunden“ und „nicht erreichbar“ nicht unterscheidet
- [ ] Linux: Ein Passwort mit Zeilenumbruch lässt sich nicht einhängen (der Helfer liest Benutzername und Passwort zeilenweise); die Prüfung der Zugangsdaten lässt Zeilenumbrüche bisher zu
- [ ] Linux-Scan: Während des ersten Einhängens (bis 45 s) sendet der Worker noch keine Lebenszeichen; der Server kann den ersten Scan abbrechen, der nächste läuft mit bestehendem Einhängepunkt
- [ ] Einstellungen → Dateiserver → Bearbeiten: „Passwort löschen“ wird ein rotes Papierkorb-Symbol hinter dem Auge-Symbol; heute ist der Knopf größer als der Text (Martin)
- [ ] Windows: Dateiserver hinzufügen, erste Anmeldung gelingt, Verbindung löschen, erneut anmelden → „Zugriff verweigert“ (Fehler 5) (Martin)
  - Vorschlag: Ursache im Log prüfen; beim Löschen die von Marathon aufgebaute Sitzung zum Server trennen und vor einer neuen Anmeldung eine verbliebene Sitzung abbauen (Windows hält die alte Anmeldung je Server)
  - Offen: welcher Weg gilt, klären wir mit dem Log (Martin)

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
- 
