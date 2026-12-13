# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 11.12.2026

---

## Fahrplan

1. **UI-Überarbeitung** in drei Teilen, je ein Chat, nacheinander: System & Worker-Client, Rahmen & Seiten, Editor & Teilen (Martin)
2. **Profile & Presets**
3. **Module:** Modul für Modul in der Reihenfolge unter „Geplant“

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.

### Release UI-Überarbeitung 1: System & Worker-Client

Zuerst, weil Prod als Nächstes eingerichtet wird; so müssen die Clients später nicht neu installiert werden. Vorab prüft ein Leseauftrag die Machbarkeit der Serverdaten beim Download.

- [ ] Steuerung umbenennen, mit Icons, die den Bezug zu Jobs zeigen; gilt für Worker-Seite, Worker-Einstellungen und Tray (Martin)
  - Pause = laufende Jobs zu Ende bringen, keine neuen Jobs annehmen; Stopp = laufende Jobs sofort abbrechen
  - Entschieden (Martin): „Keine neuen Jobs“ (bisher „Pause“) und „Jobs abbrechen“ (bisher „Stopp“); „Starten“ bleibt
  - **E46** Der Status `draining` heißt „Keine neuen Jobs“ (bisher „Wird pausiert“), die Meldungen „Worker nimmt keine neuen Jobs an“ bzw. „{n} Worker nehmen keine neuen Jobs an“ und „Jobs werden abgebrochen“; übrige Status bleiben
  - **E41** Die Workflow-Steuerung behält „Pause“ und „Stopp“ (bestätigt, Martin): Bei „Pause“ laufen laufende Jobs und Wartezeiten zu Ende, ihre Assets gehen ins nächste Modul und warten dort; alle übrigen Assets bleiben in ihren Modulen stehen, der Watchfolder scannt nicht. „Stopp“ bricht die Verarbeitung ab: Alle offenen Assets werden „Abgebrochen“, laufende Jobs werden abgebrochen
- [ ] Worker-Client: Installer und Tray zeigen immer noch nicht das Marathon-M (Martin)
- [ ] README: Hinweis auf die vorhandene Download-Seite des Worker-Clients `https://<Marathon-Adresse>/download`; die Seite selbst bleibt unverändert (Martin)
- [ ] Jeder Server versorgt seine Worker-Clients mit den eigenen Daten (Adresse, Stammzertifikat), in Dev und Prod und auch in einer reinen Prod-Umgebung, die ein öffentliches Update einspielt; ersetzt den Abschnitt „Prod-Client“ und `[prod_client]` (Martin)
  - Entschieden (Martin): Das Update-Paket enthält einen allgemeinen Client ohne Serverdaten; der Server schreibt beim Download seine Adresse und sein Stammzertifikat in die Datei (Kennzeichnung wie bei signierten Browser-Installern, Signatur bleibt gültig). Vorteil: kein Bauen und keine Build-Werkzeuge auf dem Server; ein Linux-Server kann den Windows-Client nicht selbst bauen. Bestehende Clients behalten beim Update ihre gespeicherten Serverdaten. Die Machbarkeit mit dem gebauten Client prüft vorab ein Leseauftrag
- [ ] Backup-Passwort (Martin)
  - Grund heute: Das Backup enthält die ganze Datenbank mit Nutzern, Sitzungen und Worker-Anmeldungen, dazu SMTP-Passwort, Schlüssel und Zertifikate des Proxys, in Dev den Signierschlüssel für Update-Pakete, später die Zugangsdaten unter „Anbindungen“ (E24)
  - Entschieden (Martin): Das Passwort ist optional, mit Hinweistext, dass das Backup Passwörter und Schlüssel enthält und ein Backup-Passwort sehr empfohlen wird
  - **E47** Hinweis: „Das Backup enthält Passwörter und Schlüssel. Ein Backup-Passwort wird dringend empfohlen.“ Ohne Passwort ist die Datei ein unverschlüsseltes Archiv mit demselben Inhalt und der Endung `.mbak`; „Backup einspielen“ erkennt das am Dateikopf und fragt dann kein Passwort ab. Auto-Backup braucht nur Ordner und Zeitplan; ein gesetztes Passwort lässt sich entfernen
- [ ] Der Abschnitt „Prod-Client“ entfällt in den Einstellungen; Ersatz siehe oben (Martin)

### Release UI-Überarbeitung 2: Rahmen & Seiten

Einheitliche Bedienelemente auf allen Seiten; Grundlage für Teil 3.

#### Rahmen und Bedienelemente

- [ ] Vier wiederkehrende Hauptelemente auf allen Seiten: links die Hauptnavigation, oben die Hauptmenüleiste mit den Hauptaktionen und der Stapelverarbeitung für die Auswahl (z. B. mehrere Workflows starten, teilen), darunter bei Bedarf eine Filterleiste (Vorbild Assets), dann die Haupttabelle mit allen Einträgen und den Aktionen je Eintrag (Martin)
  - Es gibt nie Drei-Punkte-Menüs (Martin)
  - Die Haupttabelle nach dem Vorbild von Workflows und Assets gilt für alle Seiten mit Tabellen, auch für Papierkorb und Nutzer (Martin)
- [ ] Hauptnavigation, Gruppe „System“: Nutzer, Worker, Papierkorb, Einstellungen (Martin)
- [ ] Reports sind deaktiviert: Der Eintrag ist ausgegraut, lässt sich aber anklicken, und die Seite erscheint ausgegraut ohne Funktion. Reports kommen später auf jeden Fall (Martin)
- [ ] Unter dem Marathon-M links steht die Version (Martin)
- [ ] Das rote X unten rechts, wenn der Server offline ist, entfällt ganz (Martin)
- [ ] Tooltips, Platzhalter, Hilfetexte und Beispiele zeigen keine Interna, z. B. weder `10.0.77.11` noch `looksfilm` (Martin)
  - **E32** Beispiele sind neutral (`fileserver`, `192.168.1.10`, `https://marathon.example`); das gilt auch für Fehlermeldungen mit Beispiel
- [ ] Die Bezeichnung „Notfallzugang“ entfällt überall; unter „Nutzer“ heißt das Konto „Server“ (Martin)

#### Workflow-Liste, Papierkorb und Nutzer

- [ ] Liste: Filterleiste im Stil von Assets mit „Alle“, „aktiv“, „nicht aktiv“, „geplant“ (Martin)
  - **E33** „aktiv“ = aktiv oder wird pausiert; „nicht aktiv“ = pausiert oder gestoppt; „geplant“ = mit Zeitplan; zusätzlich „mit Fehlern“ (mindestens ein fehlgeschlagenes Asset) und „geteilt“ (mit Freigaben) – weitere Einträge, falls sinnvoll (Martin)
- [ ] Papierkorb: Hauptmenüleiste mit „Wiederherstellen“ und „Endgültig löschen“ (rot) für die Auswahl; Haupttabelle mit Mehrfachauswahl wie bei Workflows und Worker; je Eintrag ebenfalls „Endgültig löschen“ in Rot (Martin)
- [ ] Nutzer: Die Spalte „Sitzungen“ zeigt die Zahl und das Wort „Details“; beides ist eine gemeinsame, unsichtbare Klickfläche (Martin)

#### Einstellungen

- [ ] Einstellung und Vorgang trennen: Die Seite zeigt nur Einstellungen (z. B. den Backup-Plan). Vorgänge stehen in der Hauptmenüleiste: „Backup einspielen“, „Update einspielen“, „Server neu starten“ (rot); je Vorgang ein Pop-up, das sich jederzeit abbrechen lässt. Die bisherigen Abschnitte „Server neu starten“ und „Update“ entfallen auf der Seite (Martin)
  - Statt der Rückfrage des Browsers beim Neustart ein Pop-up mit zweiter Bestätigung und Hinweis auf die Auswirkung (Martin)
  - **E48** Das gilt für alle Vorgänge: keine Rückfragen des Browsers mehr, auch nicht bei „Backup einspielen“; Neustart: „Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.“ mit „Abbrechen“ und „Neu starten“ (rot)
  - **E43** Abbrechen geht bis zum Neustart; ein wartendes Update lässt sich wie bisher abbrechen; während des Neustarts erscheint das Verbindungs-Overlay
- [ ] „Speichern“ steht nur in der Hauptmenüleiste; das eigene Speichern im Abschnitt „Backup“ entfällt (Martin)
- [ ] Backup: Zwischenüberschrift „Status“, darunter einzeilig „Auto-Backup an“ bzw. „Auto-Backup aus“ – Letztes Backup – Nächstes Backup (Martin)
- [ ] „Backup einspielen“ zeigt im Datei-Dialog nur Backup-Dateien (`.mbak`) (Martin)
  - **E44** Andere Dateien sind ausgeblendet statt nur ausgegraut; Ordner bleiben sichtbar
- [ ] Datei-Dialog: Die Überschrift „Worker“ erscheint nur mit Einträgen (Martin)
  - Bedeutung: Admins öffnen dort die Laufwerke anderer Rechner mit laufendem Worker-Client. In Dev ist die Liste leer, weil Dev keine Worker-Clients annimmt und der Server-Worker nie erscheint
  - **E45** Ohne Einträge entfällt die Überschrift

### Release UI-Überarbeitung 3: Editor & Teilen

Nutzt Hauptmenüleiste, Filterleiste und Haupttabelle aus Teil 2.

#### Workflow-Editor

- [ ] Editor: eine Hauptmenüleiste mit „Überwachen“, „Bearbeiten“, „Module“, „Assets“, „Verwerfen“, „Speichern“ statt drei Leisten, damit weniger Höhe verloren geht (Martin)
- [ ] Ein Klick auf einen Baustein in der linken Seitenleiste fügt ihn der Editorfläche hinzu; Drag & Drop bleibt (Martin)
  - **E34** Der Baustein erscheint in der Mitte des sichtbaren Bereichs, bei Überdeckung versetzt
- [ ] Kreuzen sich Verbindungslinien, macht die obere einen Bogen über die untere; der Bogen wird laufend neu berechnet und wandert mit den Linien mit (Martin)
  - **E35** Oben liegt die später angelegte Verbindung
- [ ] Der Hinweis „React Flow“ unten rechts entfällt (Martin)
  - **E36** Die MIT-Lizenz erlaubt das (`proOptions.hideAttribution`); der Lizenztext bleibt in der ausgelieferten Oberfläche
- [ ] Mindest-Zoomstufe: drei Zoomschritte weiter heraus als heute (Martin)
  - **E37** Ein Schritt = Faktor 1,2 wie die Zoom-Schaltflächen
- [ ] Überwachen: Die rechte Seitenleiste ist nur so breit, wie die Reiter (Jobs … Einstellungen) es brauchen (Martin)
- [ ] Überwachen: Je Reiter (Jobs, Assets, Worker, Logs) eine Filterleiste mit „Seit Start“ und „Letzter Tag“, „Letzte Stunde“, „Letzte Minute“; die Wahl gilt je Reiter und kann je Reiter verschieden sein, z. B. Logs „Seit Start“, Assets „Letzte Minute“ (Martin)
  - **E38** Die Wahl wird je Reiter im Browser gespeichert, Standard „Seit Start“; ersetzt die Auswahl im Reiter „Worker“ (Release B, B3)
- [ ] Assets des Workflows: „Hinzufügen“ und „Import“ entfallen, beide sind ohne Funktion; Assets kommen künftig über ein Modul oder die Workflow-Ansicht (Martin)

#### Teilen (Workflows und Module)

- [ ] Neuer Teilen-Dialog, gleich für Workflows und Module (Martin):
  - Der Schalter „Teilen“ entfällt; ob geteilt ist, ergibt sich aus den vergebenen Berechtigungen
  - Filterleiste mit den Berechtigungsstufen
  - Darunter eine Tabelle der Nutzer mit den Stufen als Icons: Ein Klick auf ein Icon ändert die Stufe des Nutzers, „×“ entfernt alle seine Berechtigungen und den Nutzer aus der Tabelle (Martin)
  - Fester Eintrag oben: „Alle“ mit den Stufen und „×“; „×“ entfernt die Berechtigungen aller Nutzer am Workflow; der Eintrag „Alle“ bleibt stehen, ohne gewählte Stufe (Martin)
  - Darunter ein Freitextfeld für Name oder E-Mail weiterer Nutzer: Beim Tippen erscheint eine Vorschlagsliste, Tab wechselt reihum durch die Einträge, Enter fügt hinzu
  - **E39** Module (Presets) bieten nur die Stufe „Verwendung“, wie bisher
  - **E40** Die Besitzerwahl für Admins bleibt als Zeile über der Filterleiste; „Verlauf“ (Protokoll von Besitzerwechseln, Freigabeänderungen und Admin-Eingriffen, sichtbar für Besitzer) wird ein eigener Eintrag der Filterleiste

### Release Profile & Presets

- [ ] Profile (Transcode, Analyse) im UI anlegen: Maske je Profilart; die TOML-Profile entfallen ohne Übernahme als Startwerte (Martin)
  - Profile liegen wie Presets auf der Seite „Module“ beim Baustein; Nutzer legen Profile an, teilen erlaubt nur die Verwendung, kein Weiterteilen (Martin)
  - Für Bausteine mit Profilen eine zweite Tabelle „Profile“ mit „Neues Profil“ (Martin)
- [ ] Name und Beschreibung des Moduls gehören zum Preset: Das Preset-Feld „Name“ ist der Anzeigename des Moduls, ebenso die Beschreibung (Martin)
- [ ] Standard-Presets: Die Sperre der Einstellungen fehlt (Martin)
- [ ] Die Preset-Auswahl ist Teil der Moduleinstellungen: Sie steht an erster Stelle, lässt sich sperren und ist dann ausgegraut (Martin)

### Module – übergreifende Entscheidungen

- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **F2** Bestand – kein Bestand aus Marathon 1; nichts darf den Stand von Marathon 1 überschreiben
- **E31** Schutz – Marathon 2.0 schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen bis zur Inbetriebnahme nur gegen Testfelder oder bleiben ausgeschaltet
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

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
  - **F4** Beispiel FFE: „Name ist Element von Liste FFE“ → Transcode mit Preset „ffe_filmtafel“; setzt `ffe_tafel` (Vorlage: FFE-Abgleich im alten Marathon)
  - **E18** (Teil) „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul nach Kollektion und Identifier-Präfix (Vorlage: `expected_silence`/`silent_clips`)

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

### Release Transcode

Erweiterung des bestehenden Transcode. Vorlage: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und `silence_expected`; Name des Proxys nach Muster
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
  - **E15** Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
  - **E18** (Teil) `silence_expected` lesen Transcode und Analyse
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach der Analyse
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, die bestandene Analyse gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
- [ ] Universell: Transcode verarbeitet auch reine Audiomedien (Martin)
- [ ] Vorprüfung: Transcode arbeitet auch ohne vorgeschaltetes Prüfmodul und erkennt den Input deshalb intern selbst; ein vorgeschaltetes Modul (Analyse) ist möglich, aber nicht nötig (Martin)
  - Stand: `run` lehnt nach ffprobe ab (Ausgang „Abgelehnt“: Datei nicht lesbar, kein Videobild, Bildgröße oder Dauer unbekannt; `plan.analyse`, `Rejected`); Ton-, Rand- und Interlace-Analyse, FFE-Tafel und erwartete Stille aus Marathon 1 fehlen noch
  - Offen: Umfang der internen Prüfung, Verhalten bei reinem Audio und Aufgabenteilung mit einem vorgeschalteten Modul – genauer definiert bei der Überarbeitung des Moduls (Martin)
- [ ] Profildialog überarbeiten (Martin)
- [ ] Ausgänge in Schichten unter dem Modul; ersetzt Block „Original“ und Ausgangs-Knoten (Release B, B2) (Martin)
  - Stand: Transcode zeigt den Seitenarm „Original“ nicht (Martin)
  - Unterste Schicht immer „Abgelehnt“ und „Fehler“
  - Darüber „Original“ und die Profile, aufgeteilt nach links und rechts, mit Anschlüssen links und rechts
  - Reihenfolge nach der Liste der Profile in den Moduleinstellungen; „Original“ lässt sich dort wie ein Profil hinzufügen
  - „Rendition“ heißt künftig „Profil“
  - Änderungen an den Profilen in den Moduleinstellungen erscheinen sofort am Modul im Editor, samt Verbindungslinien
  - Pfeile zum Verschieben der Profile nach oben und unten; das verschobene Profil leuchtet kurz auf; Editor und Verbindungslinien folgen sofort
  - Gilt sinngemäß für alle Module mit Renditions, Kopie oder Original, z. B. Kopieren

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
- [ ] Geführte Ersteinrichtung: Der erste Admin hinterlegt seine E-Mail-Adresse und erhält darüber den Code; der Notfallzugang per `admin-code` bleibt
  - Erst nach Klärung des Mail-Wegs (SMTP, Graph API) und nach wichtigeren Releases
- [ ] Öffentlicher Zugang aus dem Internet (HTTPS im LAN kommt mit Release HTTPS)
  - Offen: Übernimmt den Zugang von außen ein übergeordneter Server / Reverse-Proxy?
- [ ] Papierkorb auch für Nutzer, aber nur mit deren Elementen; der Papierkorb des Admins zeigt alles (Martin)
  - Stand: Seite und Schnittstelle des Papierkorbs sind nur für Admins freigegeben
- [ ] Zugangsdaten für Netzwerkfreigaben in den Einstellungen hinterlegen, ändern und löschen (Martin)
  - Stand: Marathon speichert keine Zugangsdaten für Freigaben. Server und Worker-Clients greifen mit dem Windows-Konto zu, unter dem sie laufen; Linux über eingehängte Freigaben (Pfadzuordnung)
  - Vorschlag: wie E24 im Abschnitt „Anbindungen“, nur für Admins, nur in der Datenbank; der Worker erhält sie nur mit dem Job
  - Offen: je Dateiserver oder je Freigabe; Verhalten unter Linux

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.