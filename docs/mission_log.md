# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Prüfpläne für Martin stehen in `docs/approval.md`; alle neuen Prüfpläne kommen dorthin (Martin)
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgeglichen mit dem Code: 10.12.2026

---

## Fahrplan

1. **Nacharbeit & Kleinigkeiten**
2. **Oberfläche aufräumen & Profile**
3. **Module:** Modul für Modul in der Reihenfolge unter „Geplant“

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt. Entscheidungen: F = Martin, E = CodeZilla.

### Release Nacharbeit & Kleinigkeiten

Vor dem Release „Oberfläche aufräumen & Profile“ (Martin).

#### Worker-Client & Steuerung

Aus der Abnahme des Releases Worker-Client & Steuerung.

- [ ] Downloadseite `https://<Marathon-Adresse>/download` ohne Anmeldung, mit der der Client heruntergeladen wird (nutzt `GET /api/v1/client/download`): Marathon-Logo, Layout und Stil von Marathon, „Client herunterladen“ als Schaltfläche in der Mitte, kurzer Begleittext: was man herunterlädt und was der Client dann tut (Martin)
  - Entschieden: Die Zertifikatswarnung des Browsers auf einem Rechner ohne Stammzertifikat wird hier vorerst hingenommen; der installierte Client importiert das Stammzertifikat danach selbst
  - Entschieden: Ohne Client-Paket kommt praktisch nicht vor, weil der Client immer mit dem Server gebaut wird; die Seite zeigt dann nur die Meldung von `GET /api/v1/client` (Martin)
- [ ] Stammzertifikat des mitgelieferten Proxys: Installation als Option im Installer, Entfernen möglich (Martin)
  - Stand: Mit externem Proxy bettet der Bau kein Zertifikat ein, der Installer importiert nichts. Mit mitgeliefertem Proxy importiert er es ohne Rückfrage; die Deinstallation lässt es stehen
  - Entschieden: Der Installer fragt, ob das Stammzertifikat installiert werden soll; die Deinstallation fragt, ob es entfernt werden soll (Fingerabdruck im Installationsordner). Der Worker vertraut dem eingebetteten Zertifikat in beiden Fällen (CodeZilla)
- [ ] Worker-Seite: Status reduzieren; „Verfügbar“ als grüner Punkt statt „ja“; „wartet auf Freigabe“ steht nicht mehr als zweites Abzeichen zwischen den Status (Martin)
  - Entschieden: Die Spalten „Status“ und „Verbindung“ werden eine Spalte „Status“ mit genau einem Abzeichen in dieser Rangfolge: „wartet auf Freigabe“, „Offline“, „gestoppt“, „Wird gestoppt“, „Wird pausiert“, „bereit“. „Verfügbar“ bleibt eine eigene Spalte: grüner Punkt verfügbar, grauer Punkt nicht verfügbar, der Grund als neutraler Tooltip (CodeZilla)
- [ ] Worker-Client (Exe und Installer) mit dem Marathon-M als Symbol; `marathon/common/marathon.ico` enthält bereits 16, 24, 32, 48, 64, 128 und 256 px (Martin)
  - Entschieden: Auch das Tray-Symbol ist das M; ist der Worker inaktiv, ist es ausgegraut (Martin). Aktiv heißt: verbunden, zugelassen, bereit und verfügbar; der Zustand steht weiter in Tooltip und Statuszeile (CodeZilla)
- [ ] Tray-Symbol aktualisiert sich zu langsam (Martin)
  - Entschieden: erst Ursache analysieren; Ziel: Der Tray zeigt einen Statuswechsel spätestens 2 s, nachdem Server oder Client ihn kennen (CodeZilla)
  - Ursache: Der offene Poll (bis 25 s) antwortet bei Start, Pause, Stopp und Freigabe nicht sofort; lokal gemessene Verfügbarkeit und Jobstart erreichen den Tray erst mit der nächsten Poll-Antwort (CodeZilla)
  - Entschieden: Der Worker schickt im Poll den zuletzt gesehenen Status und die Freigabe mit (`known_status`, `known_approved`, optional in Protokoll 3); weicht der Server ab, antwortet er sofort. Lokale Verfügbarkeit, Jobstart und Jobende meldet der Client sofort an den Tray, ohne zusätzlichen Poll (CodeZilla)
  - Entschieden: Ein Verbindungsverlust fällt nicht unter das 2-s-Ziel; ihn erkennt der Client weiter erst am Zeitlimit der Anfrage (CodeZilla)
  - Entschieden: keine Aufteilung von `marathon/server/api/worker.py` und `marathon/worker/runtime.py` für dieses Paket (CodeZilla)
- [ ] Starten, Pause und Stopp direkt über das Tray-Menü, Namen wie in der Oberfläche: „Starten“, „Pause“, „Stopp“ (Martin)
  - Entschieden: wirkt wie die Knöpfe der Seite Worker-Steuerung; nicht mögliche Einträge sind ausgegraut (CodeZilla)

#### Engine und Worker

- [ ] Watchfolder-Scan in Seiten statt einer Liste in einem Stück, damit auch sehr große Ordner ohne Grenze durchlaufen (heute: Abbruch mit Fehler über 100.000 Dateien, Auflistung höchstens 45 s)
  - Entschieden: Der Worker schickt Seiten `{seq, files, done}`; der Server gleicht jede Seite sofort mit `watch_files` ab, legt stabile Dateien gleich als Asset an und bestätigt erst dann; als verschwunden gilt eine Datei nur nach vollständigem Lauf mit lückenloser Folge (Martin, Ablauf CodeZilla)
  - Entschieden: Keine Obergrenze für Dateien und kein Gesamtlimit für die Laufzeit; ein Lauf läuft, bis er fertig ist. Keine stillen Limits (Martin)
  - Entschieden: Einstellungen global in der Konfiguration; Lebenszeichen höchstens 60 s zwischen zwei Seiten, 5.000 Dateien je Seite (Martin)
  - Entschieden: Abgebrochener Lauf (Lebenszeichen fehlt, Stopp, Lücke) – übernommene Seiten bleiben gültig, nichts gilt als verschwunden, Grund im Modul-Log; Seiten werden bei Netzfehlern mit derselben `seq` erneut gesendet (CodeZilla)
  - Entschieden: Der Worker überspringt Windows-Verzeichnisverbindungen (Junctions) wie symbolische Links, damit kein Lauf endlos kreist (CodeZilla)
  - Entschieden: Ein laufender Scan verhält sich wie ein Job – Pause oder Nicht-Verfügbarkeit des Workers: läuft zu Ende; Stopp des Workers, Pause oder Stopp des Workflows: Abbruch (CodeZilla)
  - Entschieden: „neu“ zählt während des Laufs mit und gilt bis zum Ende des nächsten Laufs (CodeZilla)
  - Vertrag: `docs/spec/local-watchfolder.md`, „Scan in Seiten“; Migration `0008`, Konfiguration `[engine] scan_page_files`, `scan_heartbeat_timeout_s` (CodeZilla)
  - Entschieden: `seq` ab 0; eine schon übernommene Seite wird bestätigt, aber nicht erneut übernommen; Lebenszeichen als eigener Aufruf alle 20 s; „neu“ zeigt den letzten Lauf plus den laufenden; der bisherige Ergebnis-Endpunkt entfällt ohne Übergang, Server und Client werden gemeinsam aktualisiert (CodeZilla)
- [ ] Pfadzuordnung je Worker (Server-Worker unter Linux sieht `/mnt/...` statt `\\server\freigabe`) und erreichbare Speicherorte je Worker: Jobs nur an Worker, die die Pfade erreichen
  - Stand: nicht umgesetzt. Umgesetzt sind der Linux-Betrieb als Dienst (Prod-Installer) und die Bindung lokaler Pfade an einen Rechner (Sticky Locality); Netzwerkpfade bekommt heute jeder geeignete Worker ohne Prüfung, ob er sie erreicht
  - Entschieden: jetzt bauen, ohne Einschränkung je Worker; ein Worker bekommt nur Jobs, deren Pfade er erreicht, und das wird geprüft (Martin)
  - Entschieden: Der Server übersetzt Pfade am Rand des Worker-Protokolls hin und zurück; in Datenbank und Einstellungen bleibt immer `\\server\freigabe`. Windows-Worker erreichen Freigaben direkt, Linux-Worker nur mit Zuordnung; die Plattform des Workers wird gespeichert (CodeZilla)
  - Entschieden: Erreichbarkeit je Worker und Freigabe über eine Ordner-Anfrage (10 s), Ergebnis 300 s gültig, Zuordnungsänderung verwirft es; bis zum Ergebnis wartet das Asset, andere Worker dürfen es nehmen; erreicht kein Worker die Freigabe, wartet das Asset und das Modul nennt den Grund einmal im Log (CodeZilla)
  - Entschieden: nach dem Scan in Seiten, ohne Aufteilung großer Dateien (CodeZilla)

#### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
  - Entschieden: anfangs alle Kategorien aufgeklappt; der Zustand je Kategorie bleibt im Browser gespeichert (CodeZilla)
- [ ] Watchfolder: ersetzte Datei – das alte Asset endet als *Fehlgeschlagen* mit „Quelldatei kann nicht mehr zugeordnet werden“; die neue Datei wird ein neues Asset ohne Bezug zur alten (Martin)
  - Entschieden: „ersetzt“ heißt: gleicher Pfad, aber andere Größe oder Änderungszeit, nachdem die Datei schon ein Asset hat; das neue Asset entsteht nach der üblichen Stabilitätsprüfung (CodeZilla)
  - Entschieden: Nur ein offenes altes Asset (wartend, in Arbeit, angehalten) endet als *Fehlgeschlagen*, sein laufender Job wird abgebrochen; ein schon beendetes Asset bleibt unverändert (CodeZilla)

#### Fehler

- [ ] Der Datei- und Ordner-Dialog führt immer zu einer leeren Seite (Martin)
  - Ursache: `@tanstack/react-virtual` steht nicht in `ui/package.json`, sondern in einem `package.json` im Hauptordner des Repos. Das eingecheckte `node_modules` dort bringt eine zweite React-Kopie mit; die Listenansicht des Dialogs ruft ihre Hooks aus dieser Kopie auf, React bricht ab und die Seite bleibt leer (CodeZilla)
  - Behebung: Martin installiert das Paket lokal in `ui/` (`ui/package.json`, `ui/package-lock.json`) und entfernt `package.json`, `package-lock.json` und `node_modules` im Hauptordner
  - Entschieden: Ein Oberflächentest prüft, dass jedes Paket, das `ui/src` importiert, in `ui/package.json` steht (CodeZilla)
  - Behoben von Martin am 10.12.2026; offen ist nur der Test

### Release Oberfläche aufräumen & Profile

- [ ] Profile (Transcode, QC) im UI anlegen: Maske je Profilart; die TOML-Profile entfallen ohne Übernahme als Startwerte (Martin)
  - Profile liegen wie Presets auf der Seite „Module“ beim Baustein; Nutzer legen Profile an, teilen erlaubt nur die Verwendung, kein Weiterteilen (Martin)
- [ ] Workereinstellungen: Oberfläche überarbeiten und Rangfolge der Bedingungen klären (Martin)
- [ ] Allgemeines Aufräumen der Oberfläche (siehe Backlog „UI cleanup“) (Martin)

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
  - **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), QC und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → QC → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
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

### Release Transcode

Erweiterung des bestehenden Transcode. Vorlage: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und `silence_expected`; Name des Proxys nach Muster
  - **E13** Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
  - **E15** Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
  - **E18** (Teil) `silence_expected` lesen Transcode und QC
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - **E14** eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach dem QC
  - **F6** Prüfungsablage – der Restore-Master wartet vor einer Weiche, der bestandene QC gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow

### Release QC

Erweiterung des bestehenden QC. Vorlage: `PROGRESS-MAM/AQC`.

- [ ] Mit `ffe_tafel` prüft QC gegen das Referenzbild der FFE-Tafel aus dem Preset-Ordner
- [ ] Prüfplan „Ton“, z. B. für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
  - **E18** Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; im Prüfplan „Ton“ gilt die Ausnahme „Stille erwartet“ nicht (wie AQC)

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
- [ ] Berichte: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten QC-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest (Vorlage: Berichte des alten Marathon)

## Backlog

### Assets und Daten

- [ ] Assets hinzufügen: manuell und einfacher Listenimport
- [ ] Asset-Aktionen im Workflow und in der Asset-Ansicht: Nach oben, Abbrechen, Anhalten/Freigeben, Entfernen
- [ ] Aufbewahrung und Aufräumregel der Daten (blockweises Entfernen alter Historien/Logs)
  - Offen: Daten pro Workflow oder global aufheben?
  - Offen: Größenordnung (Assets je Workflow, Anzahl Worker), Aufbewahrungsdauer und konkrete Aufräumregel (was wird wann entfernt?)

### Oberfläche

- [ ] Warten-Modul: leere Asset-Seite bei 5.000+ Assets; nicht reproduzierbar – wartet auf Browser-Konsolenfehler und Klickweg
  - Offener Nebenbefund: Workflow-Reiter „Assets“ startet mit Filter `pending`; Assets im Warten-Modul (`in_progress`) erscheinen erst nach Filterwechsel.
- [ ] Bug-Report: echter Versand per Mail (nutzt den zentralen `[smtp]`-Dienst aus dem Release Zugang & Nutzer)
  - Empfängeradresse in Konfiguration/Einstellungen (keine Zugangsdaten im Code)
  - Server-Endpunkt zum Versenden; „Senden“ ruft ihn auf
  - Meldung bei fehlgeschlagenem Versand statt Erfolgsmeldung, Eingaben bleiben erhalten
  - Zusatzdaten anhängen: App-Version, aktuelle Seite, Browser, Zeitpunkt
  - Offen: Screenshot oder Logauszug mitschicken?
- [ ] Dashboard-Kennzahlen und Asset-Ansicht ausbauen
  - Offen: Welche weiteren Kennzahlen zeigt das Dashboard (z. B. Fehler, Durchsatz) und welche zusätzlichen Spalten/Filter braucht die Asset-Ansicht?
- [ ] Reihenfolge linkes Seitenmenü -> System: Nutzer, Worker, Einstellungen -- Einstellungen immer als letztes, auch wenn noch weitere Optionen dazukommen (Martin; heute: Worker, Einstellungen, Nutzer)
- [ ] Tooltips sollen überall keine Internas preisgeben (IP Adressen, Domain, Server) - immer neutrale Tooltips verwenden (Martin)
- [ ] UI cleanup - Details kommen noch, ich muss mir erstmal alles ansehen - offen für empfehlung zu klaren rollen der UI Elementei (Seitenleisetn, obere Leiste, Tabellen - beispiel: starten ist einmal im oberen Menüband und einmal in der Tabelle - ist oberes Menüband immer global über Mehrfachauswahl? Machen wir das nur in der Tabelle, weil in der echten Welt nicht ständig x Worker ausgeschaltet werden, sondern ab und zu mal einer) (Martin)

### Reports

- [ ] Reports ausbauen: weitere Filter und Kennzahlen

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

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.

