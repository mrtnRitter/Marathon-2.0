# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases und halten fest, was Martin prüft.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Marathon 2.0 assimiliert alle bestehenden Tools (Searcher, Restorer, Transcoder, AQC u. a.) als eigene Module; die Tools und Marathon 1 sind nur Vorlagen, übernommen werden die Erkenntnisse, nicht der Code. Abweichende Ergebnisse sind zulässig, solange Marathon 1 produktiv läuft (Martin; Regel in `docs/spec/index.md`, 1.1)
- Abgleich mit dem Code: Stand Release A (Proxy-Renditions R1, R2, R3, R5) umgesetzt, 08.12.2026; Release B geplant 09.12.2026

---

## Fahrplan

1. **Prio-Workflow Proxy-Renditions:** Release A (R1, R2, R3, R5) umgesetzt → Release B (alles Offene: Varianten & Presets, Darstellung, Fortschritt, Server-Worker, QC)
2. **Oberfläche aufräumen & Profile**
3. **Marathon-Nachbau:** danach Modul für Modul; Marathon bleibt Richtschnur für einen hochkomplexen Workflow
4. Danach die übrigen Releases unter „Geplant“ in ihrer Reihenfolge

Jedes Modul ist ein eigener Release. Eine erste Runde wird gebaut, Martin sieht sich jedes Modul an, Detailänderungen folgen später (Martin).

Der Prüfplan läuft nebenher; kein Punkt darin hält einen Release auf.

---

## Prüfplan Martin

Logik, Rechte, Zählregeln und Schnittstellen sichern die automatischen Tests. Hier steht nur, was kein Test zeigen kann: Bedienung, Darstellung, Verständlichkeit und Verhalten auf echten Windows-Rechnern. Es gibt keine Klickfolgen. Sieh Dir den Bereich an, wie Du ihn im Alltag nutzen würdest; was anders ist als erwartet, kommt unter „Änderungen Martin“.

- [ ] **P1 Echtbetrieb auf Windows** – *Muss vor dem Prod-Betrieb, passt zur Abnahme von Dev & Prod*
  - Server und mindestens ein Worker-Client auf getrennten Rechnern, ein langer Kopierjob. Den Worker-Client im Task-Manager beenden, später den Server neu starten.
  - Erwartet: Es geht nichts verloren. Das Asset läuft weiter oder steht nach drei Abbrüchen am selben Modul mit Log auf *Fehlgeschlagen*. Der Server läuft weiter.
- [ ] **P6 Prod bauen** – *Muss vor dem Prod-Betrieb, vor P4 und P5*
  - Ablauf siehe README, „Prod einrichten“ → „Ablauf“.
- [ ] **P4 Dev & Prod und Update** – *Muss vor dem Prod-Betrieb, zusammen mit P1*
  - Prod mit dem Prod-Installer einrichten (P5); den Schlüssel aus `python build.py --package-key` (Dev) gibst Du bei der Einrichtung an.
  - Erwartet: Nur Dev zeigt den roten Banner. Ein Prod-Client, der per hosts-Eintrag auf Dev zeigt, arbeitet nicht und nach Rücknahme wieder für Prod.
  - In Dev einmalig `[prod_client]` in `config/marathon.local.toml` eintragen: `public_url` von Prod und das Stammzertifikat aus `sudo marathon root-ca` bzw. `marathon.cmd root-ca` als `root_ca_file`.
  - In Dev `app_version` erhöhen, committen, `python build.py --update-package`; in Prod unter Einstellungen → „Update“ einspielen, während ein Worker-Client einen langen Kopierjob bearbeitet. Erwartet: Der Job läuft durch, Prod startet neu, die Clients aktualisieren sich nach dem Ende ihrer Jobs.
- [ ] **P5 Prod-Installer** – *Muss vor dem Prod-Betrieb, zusammen mit P4*
  - In Dev committen und `python build.py --prod-installer` ausführen; Ergebnis unter `.data/packages/out/`.
  - Windows: `MarathonServer-Setup-<version>.exe` auf einem Rechner ohne Internet ausführen. Nach einer Neuanmeldung startet der Tray; ausprobieren: „Admin-Code anzeigen“, „Neu starten“, „Log öffnen“, „Beenden“ und `marathon.cmd admin-code`. Die Firewall-Abfrage für Caddy braucht einmal Admin-Rechte.
  - Linux: `sudo sh marathon-prod-<version>-linux-x64.run` in einer x86_64-VM mit systemd ohne Internet. Nach einem Neustart der VM läuft der Dienst; ausprobieren: `sudo marathon admin-code`, `sudo marathon restart`, `sudo marathon logs`.
  - Ein Update-Paket aus Dev in beiden Installationen einspielen. Danach in Linux-Prod auf der Worker-Seite „Client herunterladen“, den Client auf einem Windows-Rechner installieren; er arbeitet für Linux-Prod.
  - Worauf achten: Sind Fragen und Meldungen verständlich? Passen Exe- und Tray-Symbol?
- [ ] **P7 Backup komplett einmal durchspielen** – *Muss vor dem Prod-Betrieb* (Martin)
  - Prod mit festem Dienstnamen, mindestens einem Worker-Client und einem Workflow mit Assets. Backup anlegen, Prod-Rechner abschalten, einen neuen Rechner mit dem Prod-Installer einrichten, den Dienstnamen auf ihn umstellen, das Backup einspielen.
  - Erwartet: Workflows, Assets, Zustände, Nutzer und Einstellungen sind da, der Mailversand funktioniert, der Worker-Client arbeitet ohne Neuinstallation weiter.
  - Worauf achten: Sind Fragen und Meldungen beim Sichern und Einspielen verständlich?
- [ ] **P8 Klären: Wie finden die Worker-Clients den neuen Server?** – *vor P7* (Martin)
  - Frage: Wie finden die Worker einen Server, der umzieht oder nach einem Ausfall neu aufgesetzt wird?
  - Stand heute: fester Dienstname in `public_url`, den die IT auf den neuen Rechner zeigen lässt; Stammzertifikat und Worker-Anmeldungen kommen mit dem Backup zurück (`docs/spec/backup.md`). Ein Weg ohne festen Dienstnamen ist nicht vorgesehen.
- [ ] **P9 Klären: Backup (`.mbak`) und Datenbank-Export (ZIP)** – *Kann, jederzeit* (Martin)
  - Frage: Das Backup ist eine `.mbak`, der Datenbank-Export ein ZIP – wie hängt das zusammen?
  - Stand heute: Die `.mbak` ist das ganze Backup, mit dem Backup-Passwort verschlüsselt; entschlüsselt ist sie ein ZIP mit Manifest, Einstellungsdateien und `db.dump`. `db.dump` ist der Datenbank-Export, ein unverschlüsseltes ZIP. Allein nutzt Marathon den Export nur lokal: für die Sicherung vor einem Update und vor dem Einspielen.
- [ ] **P10 Datei- und Ordner-Dialog** – *Kann, jederzeit*
  - Einstellungen → „Dateiserver“: einen Dateiserver eintragen. Danach den Dialog über „Durchsuchen …“ im Abschnitt „Backup“ und über den Ordnerknopf eines Watchfolder-Moduls öffnen; einen Ordner mit mehr als 5.000 Einträgen öffnen.
  - Erwartet: Links stehen die Dateiserver mit ihrem Namen, keine Laufwerke des Servers. „Liste“ und „Details“ scrollen flüssig.
  - Worauf achten: Fühlen sich Pfadleiste (Strg+L, Vorschläge), Filter, ←/→/↑/↻ wie im Windows Explorer an? Sind gedimmte Einträge verständlich?
- [ ] **P11 „Dieser Rechner“ im Datei-Dialog** – *Kann, in Prod mit installiertem Worker-Client*
  - In Chrome oder Edge an einem Rechner mit laufendem Client den Datei-Dialog öffnen und auf „Dieser Rechner“ klicken; die Browser-Abfrage einmal erlauben, einmal ablehnen. An einem Rechner ohne Client dasselbe; zuletzt im Tray „Mit diesem Browser verbinden“.
  - Erwartet: Mit Client erscheinen die Laufwerke dieses Rechners, beim nächsten Öffnen ohne Klick erkannt. Ohne Client der Hinweis mit „Client herunterladen“. Nach Ablehnung der Hinweis zur Browser-Einstellung; nach dem Tray-Link geht es trotzdem. Als Admin stehen unter „Worker“ die übrigen Rechner.
  - Worauf achten: Sind Browser-Abfrage und Hinweise verständlich? Wie lange dauert das Öffnen eines Ordners?
- [ ] **P12 Pause, Stopp und Ausgang „Original“** – *Kann, jederzeit*
  - Einen Workflow mit Watchfolder, Warten und Kopieren laufen lassen; einmal „Pause“, später „Starten“; dann „Stopp“ mit offenen Assets. Bei einem Worker „Pause“ und „Stopp“ ausprobieren, auch im Tray.
  - Erwartet: Bei Pause laufen Jobs und Wartezeiten zu Ende, danach „pausiert“; „Starten“ setzt fort. Stopp fragt mit der Zahl der Assets nach, danach sind sie *Abgebrochen*, die Zähler stehen auf 0, die Dateien im Watchfolder kommen beim nächsten Start neu.
  - Worauf achten: Sind Knöpfe, Rückfrage (rotes „Stoppen“) und Status in Workflow-Liste, Workflow-Ansicht, Dashboard und Worker-Seite verständlich? Sitzt das Stopp-Symbol mittig?
- [ ] **P13 Lokale Watchfolder und Rechnerwechsel** – *Kann, in Prod mit zwei Windows-Rechnern mit Worker-Client*
  - Beide Clients haben die Fähigkeit „Watchfolder“ und „Datei kopieren“. An Rechner 1 einen Workflow mit Watchfolder auf „Dieser Rechner“ (z. B. `D:\Ingest`) und Kopieren auf eine Netzwerkfreigabe anlegen, starten und Dateien ablegen. Stoppen, an Rechner 2 öffnen und „Auf diesen Rechner umstellen“; einmal mit einem Ordner, der dort fehlt. Wieder an Rechner 1 über „Starten“ den Startdialog nutzen. Zuletzt unter „Dieser Rechner“ ein gemapptes Laufwerk als Ziel wählen und den Client eines Rechners beenden.
  - Erwartet: Der Chip zeigt den Rechnernamen. Der gewählte Rechner findet die Dateien, „neu“ und „erfasst“ zählen mit, das Kopieren läuft auf demselben Rechner. Nach dem Umstellen gehören die Pfade zu Rechner 2; ein fehlender Ordner steht am Modul mit Zugang zum Dialog, und der Startdialog startet dann nicht. Das gemappte Laufwerk erscheint als `Z: (\\server\freigabe)`, das Ziel wird ein Netzwerkpfad ohne Chip. Ohne laufenden Client nennt das Modul den Grund.
  - Worauf achten: Sind Banner, Hinweise am Modul und Startdialog verständlich? Ist jederzeit klar, auf welchem Rechner ein Workflow läuft?
- [ ] **P14 Transcode auf einem echten Rechner** – *Muss vor dem Betrieb des Prio-Workflows*
  - ffmpeg und ffprobe nach `.data/client-tools/ffmpeg/` legen (README, „Transcode“). Einen Workflow Watchfolder → Transcode (3 Renditions) → je Rendition Verschieben, „Original“ → Sammelpunkt → Löschen mit echten Mastern laufen lassen: einmal auf dem Server-Worker, einmal auf einem Worker-Client mit NVIDIA-Karte und einmal mit Encoder „CPU“. Dem Worker vorher auf der Worker-Seite die Fähigkeiten „Transcode“ und „Löschen“ geben.
  - Erwartet: Je Master drei MP4 (10, 5, 1.5 Mbit VBR) im Zielordner, der Master ist danach gelöscht. Mit NVIDIA-Karte steht „NVENC“ im Log, sonst „CPU“. Ein beschädigter Master landet ohne Verbindung an „Abgelehnt“ als *Fehlgeschlagen* mit Grund.
  - Worauf achten: Passen Bild (1920×1080, Balken), Ton (Stereo-Downmix) und Bitraten? Passe die Profile unter `marathon/modules/transcode/profiles/` an.
- [ ] **P15 Seite „Module“ und Presets im Modul** – *Kann, jederzeit*
  - Als Admin unter „Module“ ein Preset für „Transcode“ anlegen und eine Einstellung sperren. Als Test-Dummy das Preset im Modul wählen, eine freie Einstellung ändern, „Als Preset speichern“ ausprobieren. Danach als Admin das Preset ändern und im Workflow „Übernehmen“ nutzen.
  - Worauf achten: Sind Sperre, Hinweis „Preset … wurde geändert.“ und das Zeilenfeld der Renditions verständlich? Passen Lage und Wortwahl der Seite „Module“?
- [ ] **P2 Freigaben & Besitz aus Sicht einer zweiten Person** – *Kann, jederzeit*
  - Test-Dummy (`test-dummy-code`) im privaten Browserfenster. Teile als Admin einen Workflow in verschiedenen Stufen und sieh Dir an, was der Test-Dummy sieht: Workflows, Palette, Asset-Detail, Bearbeitungssperre, Besitzer; unter „Presets“ sieht er nur seine eigenen.
  - Worauf achten: Ist der Teilen-Dialog verständlich? Sind die Sperrhinweise klar?
- [ ] **P3 Presets-Seite** – *Kann, jederzeit*
  - Seitenleiste → „Presets“ (unter „Workflows“): Liste, „Neues Preset“.
  - Worauf achten: Passt die Seite in Aufbau und Wortwahl zur Seite „Workflows“?

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Prio-Workflow Proxy-Renditions

Ziel (Martin): Master-Clips aus einem NAS-Ordner werden zu Proxys in mindestens drei Renditions gerechnet (1.5 Mbit VBR, 5 Mbit, 10 Mbit), bei Bedarf mit Vorprüfung und abschließendem QC. Die Proxys gehen in einen festen Ablagepfad, danach wird der Master bei Bedarf gelöscht.

Workflow: Watchfolder (NAS) → QC (Vorprüfung, optional) → Transcode (Renditions 10, 5, 1.5 VBR aus einem Lesevorgang) → je Rendition: QC → Verschieben; der Master läuft über „Original“ → Sammelpunkt → Löschen.

- Entschieden: Der Pfad muss nicht ins EditShare-Feld 39d; damit entfällt die Clip-Zuordnung (Martin)
- Entschieden: zwei Releases mit je einem Chat. **Release A** = R1, R2, R3, R5 (umgesetzt). **Release B** = alles, was in diesem Abschnitt noch offen ist (Martin)

#### Release A (umgesetzt)

R1 Metadaten & Muster, R2 Presets & Sperren, R3 Transcode, R5 Sammelpunkt & Löschen sind umgesetzt; Vertrag: `docs/spec/metadata.md`, `presets.md`, `transcode.md`, `collect-delete.md`, `engine.md` („Release A: Kernregeln“). Prüfung auf echten Rechnern: P14, P15.

- Entschieden: Keine Fehlerausgänge je Rendition; ein Ausgang „Fehler“ am Modul für alle Fehlerarten, der Grund steht im Log (Martin) – so umgesetzt

#### Release B

Aus der ersten Runde von Release A (Martins Punkte 1–3) und R6 QC.

##### Offen: Wo läuft der Modulcode? (blockiert B3 und B5)

Martin: Der Client soll eine schlanke Brücke sein; heute steckt der Code aller Worker-Bausteine (z. B. der Bau des ffmpeg-Befehls) fest in der Client-Exe.

- Vorschlag 1 – Server plant, Worker führt Einzelschritte aus: Der Client kennt nur allgemeine Schritte (Programm mit Argumenten ausführen, Datei kopieren/verschieben/löschen, Ordner auflisten); Bausteine liegen nur auf dem Server und zerlegen ihre Arbeit in Schritte (Transcode: ffprobe → Server baut den Befehl → ffmpeg; QC: Server baut den Prüfplan → Zusatzprogramm `qc`) (CodeZilla)
- Vorschlag 2 – Modulcode kommt vom Server (wie FileFlows, Tdarr, Jenkins): Der Client ist Brücke plus Laufzeit; Bausteine samt Bibliotheken (z. B. numpy) kommen als versionierte Pakete über die Client-Tools und laufen in einem eigenen Prozess; Änderungen an Bausteinen brauchen kein Client-Update (CodeZilla, Empfehlung)
- Nicht passend: FFAStrans-Prinzip (dasselbe Vollprogramm auf jedem Rechner von einer Freigabe, ohne zentralen Server)

##### B1 Module, Varianten und Presets

- [ ] Varianten: Ein Baustein und ein Preset bilden eine Variante, die als eigener Baustein in der Palette steht; Name = Preset-Name, die Art des Bausteins ist nie veränderbar (Martin)
  - Entschieden: Nutzer verwenden immer nur Varianten; nur Admins haben Zugriff auf die Grund-Bausteine (Martin)
  - Entschieden: Jeder Baustein hat das Preset „Standard“, in dem alle Einstellungen frei sind (Martin)
  - Entschieden: „Standard“ ist anfangs für „Alle“ freigegeben, damit bestehende Nutzer weiterarbeiten; der Admin schränkt es bei Bedarf ein (CodeZilla)
- [ ] Einstellungen im Preset mit Schloss (gesperrt: sichtbar, ausgegraut) und Auge (ausgeblendet: unsichtbar und damit gesperrt) (Martin)
- [ ] Teilen: Presets teilen erlaubt nur die Verwendung, nie die Änderung; kein Weiterteilen (Martin)
  - Entschieden: geteilt wird wie bei Workflows an einzelne Nutzer oder „Alle“; Nutzergruppen gibt es nicht (CodeZilla)
  - Entschieden: Sperren, Ausblenden und Teilen dürfen Besitzer und Admins (CodeZilla)
- [ ] Presets löschen: gelöschte Presets gehen in den Papierkorb; Workflows behalten die Werte und lassen sich weiter speichern (Martin, Regel CodeZilla)
- [ ] Seite „Presets“ entfällt; Presets liegen auf der Seite „Module“ beim Baustein; die Übersicht der Moduleinstellungen entfällt, was sich einstellen lässt, zeigt das Preset (Martin)
  - Entschieden: „Module“ sehen alle Nutzer; Nutzer sehen dort nur die Varianten, die sie verwenden dürfen, und verwalten ihre eigenen (CodeZilla)

##### B2 Workflow-Darstellung

- [ ] Block „Original“: feste, nie löschbare Verbindung rechts mittig aus dem Modul zu einem kleineren Block „Original“ mit dem Ausgang (Martin)
- [ ] Ausgangs-Knoten: bei mehr als einer Rendition ein fest verdrahteter Knoten mit den Ausgängen der Renditions; beim Umschalten von 1 auf 2 Renditions hängt sich die bestehende Verbindung an den Knoten (Martin)
  - Entschieden: reine Darstellung am Modul; Engine, Graph und Ausgangs-IDs bleiben unverändert (Martin, CodeZilla)

##### B3 Fortschritt

- [ ] Kopfbereich des Moduls als Fortschrittsbalken: gedämpftes Blau der aktiven Verarbeitung im Hintergrund; rechts eine kleine Zahl im ausgegrauten Grau (Tempo, Restzeit oder Wartezeit), per Klick im Modus „Überwachen“ umschaltbar; der Fokus liegt nicht auf der Anzeige (Martin)
  - Entschieden: Transcode, Kopieren, Warten und Scans melden Fortschritt; bei mehreren Renditions ein Balken für die Gesamtverarbeitung; bei mehreren gleichzeitigen Jobs der Mittelwert (Martin)
- [ ] Im Modul Details nach Jobs, Assets und Worker: Verarbeitungsgeschwindigkeit der abgeschlossenen; beim Worker der Mittelwert seit Workflowstart oder wählbar „seit Start“, „Tag“, „Stunde“, „Minute“ (Martin)
- Entschieden: Die Anzeige aktualisiert einmal pro Sekunde (Martin)
- Entschieden: Fortschrittsmeldungen sind optional, gedrosselt und entkoppelt; sie halten weder Jobs noch Abschluss auf (CodeZilla)

##### B4 Server-Worker und Konfiguration

- [ ] Neue Worker-Bausteine hängt der Server beim Katalogabgleich hinten an den Server-Worker an (letzte Wahl); vom Admin entfernte bleiben entfernt; bestehende Installationen erhalten „Löschen“ und „Transcode“ einmalig (CodeZilla, zu Martins Punkt 3)
- Entschieden: `config/marathon.toml` bleibt nur für Werte, die vor der Datenbank gebraucht werden oder nicht über die Oberfläche änderbar sein sollen (Adresse, Port, Datenbank, Rolle, Update-Schlüssel, Zulassungspflicht, Signierbefehl); `[server_worker] skills` entfällt (CodeZilla, zu Martins Punkt 3)

- [ ] Fehler aus Release A: Der Worker-Client enthält die Transcode-Profile nicht (die Exe bündelt nur den Code von `marathon/modules`, nicht `profiles/*.toml`); Transcode auf einem Worker-Client findet dadurch kein Profil (CodeZilla)
  - Entschieden: Der Server löst Profile beim Erstellen des Jobs auf und schickt ihre Werte mit den Einstellungen; der Worker liest keine Profildateien. Gilt für Transcode und QC und passt zu den Profilen aus der Datenbank im Release „Oberfläche aufräumen & Profile“ (CodeZilla)

##### B5 QC (R6)

Vorlage: `PROGRESS-MAM/AQC` (Prüftools, Prüfplanlogik).

- [ ] Baustein „QC“ mit Prüfplan im Preset für die Vorprüfung des Masters und den QC der Proxys; Ausgänge „Bestanden“, „Nicht bestanden“ und „Fehler“ (E12)
- [ ] Prüfbericht je Asset im Asset-Detail (E19)
- [ ] Für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl (B4)
- Entschieden: Nachbau in Marathon wie beim Transcoder: Prüftools mit ffprobe, ffmpeg und numpy in `marathon/modules/qc/`; AQC ist nur Vorlage, Ergebnisse dürfen abweichen (Martin)
- Entschieden: Der Rechenteil mit numpy (Marathon-Code unter `marathon/modules/qc/`) wird mit `build.py` als Zusatzprogramm `qc` gebaut und kommt wie ffmpeg über die Client-Tools; der Baustein im Worker plant, ruft `qc` auf und wertet aus. Der Client bleibt leicht, Änderungen am Rechenteil brauchen kein Client-Update (Martin, Schnitt CodeZilla)
- Entschieden: Muster für spätere Bausteine mit eigenen Python-Bibliotheken: Rechenteil als Zusatzprogramm über die Client-Tools (CodeZilla)
- Entschieden: Ein Stopp beendet die Prüfung sofort, 600 s ohne Fortschritt ergeben einen neuen Versuch (CodeZilla)
- Entschieden: Prüfplan als Zeilen „Prüftool – Konfiguration – muss scheitern“; die Konfigurationen liegen bis zum Release „Oberfläche aufräumen & Profile“ als TOML wie die Transcode-Profile (CodeZilla)
- Entschieden: FFE-Tafel und erwartete Stille bleiben im Release QC des Marathon-Nachbaus (CodeZilla)

### Release Oberfläche aufräumen & Profile

- [ ] Profile (Transcode, QC) im UI anlegen: Maske je Profilart; die TOML-Profile entfallen ohne Übernahme als Startwerte (Martin)
  - Profile liegen wie Presets auf der Seite „Module“ beim Baustein; Nutzer legen Profile an, teilen erlaubt nur die Verwendung, kein Weiterteilen (Martin)
- [ ] Allgemeines Aufräumen der Oberfläche (siehe Backlog „UI cleanup“) (Martin)

### Marathon-Nachbau – fehlende Module

Ziel: Der Ablauf des alten Marathon (`PROGRESS-MAM/Marathon`) läuft als ein Workflow in Marathon 2.0. Grundlage: README des alten Marathon. Vorhanden sind Watchfolder, Kopieren (mit Prüfsumme), Verschieben, Umbenennen, Warten und Prioliste. Die fehlenden Module stehen in den folgenden Abschnitten; das sind Modulsammlungen, keine Releases. Umgesetzt wird nach dem Prio-Workflow Modul für Modul, je Modul ein Release. Der Workflow ist ein Benchmark und läuft nie produktiv (Martin, F2).

| Schritt im alten Marathon | Modul in Marathon 2.0 | Stand | Release |
|---|---|---|---|
| `update-index`: Suche EditShare ∩ Veritone, neue Clips aufnehmen | Quelle „EditShare-Suche“ | fehlt | EditShare & Veritone |
| FFE-Abgleich setzt `ffe_tafel` | Liste (Abgleich) | fehlt | Bausteine |
| `ingest-master`, `ingest-proxy` über die DEFA-ID | Datei finden nach Muster | fehlt | Bausteine |
| Clip ohne Veritone-ID wartet vor dem Transcode | Weiche nach Metadaten, Warten | Weiche fehlt | Bausteine |
| Prioliste je Stufe nach Kollektion | Prioliste nach Metadaten | Erweiterung | Bausteine |
| Restore-Sammeljob nach Hauptband | Restore (ARK) | fehlt | Restore (ARK) |
| Transcode mit Proxy-Name, FFE-Tafel, neuem Master | Transcode mit Preset | fehlt | Transcode |
| Neuer Master nach `master_dir` oder in die Prüfungsablage | Verschieben mit Zielordner nach Muster | vorhanden | – |
| QC des Proxys | QC mit Prüfplan als Preset | fehlt | QC |
| Proxy in den Zielordner der Kollektion ausliefern | Verschieben mit Zielordner nach Muster | vorhanden | – |
| Restore-Master nach der Auslieferung löschen | Löschen | vorhanden | – |
| EditShare-Feld `39d 10 Mbit Proxy Path` setzen | EditShare-Feld setzen | fehlt | EditShare & Veritone |
| `send-to-ftp`: letzte Prüfung in EditShare und Veritone | Letzte Prüfung | fehlt | EditShare & Veritone |
| FTP-Worker: Tonprüfung | QC mit Prüfplan „Ton“ | fehlt | QC |
| Kopie nach `ftp_dir`, Größe prüfen | Kopieren | vorhanden | – |
| Proxy im Zielordner umbenennen in `<Identifier>__<Titel>.mp4` | Umbenennen nach Muster | vorhanden | – |

- Ohne eigenes Modul: `retry-<stufe>` → „Assets erneut verarbeiten“; Test-Modus → eigener Workflow mit Testliste; `delete-folder` → Backlog „Arbeitsordner je Job & Cleanup-Modul“
- [ ] Berichte wie im alten Marathon: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten QC-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest
  - Entschieden F1
- [ ] Abnahme: Der Workflow „Marathon“ läuft in Dev mit allen Schritten der Tabelle
  - Entschieden F2

#### Entscheidungen Marathon-Nachbau

Adresse: Modul – Element – Entscheidung. F = Martin, E = CodeZilla.

**Martin**

- **F1** Bericht – Ausgabe – ein Modul „Reports“ als Sammler für Assets und deren Status, dazu die Seite „Reports“; niedrige Priorität, ganz hinten
- **F2** Abnahme – Bestand – kein Bestand aus Marathon 1; der Workflow ist ein Benchmark und läuft nie produktiv; nichts darf den Stand von Marathon 1 überschreiben
- **F3** Liste – Zweck – zum Ansehen und zum Übergeben an andere Workflows oder Module (Sammeln); Beispiel: 200 Restores scheitern am fehlenden Band, genau diese Assets sammeln, Band einlegen, nur sie neu restoren; Listen erlauben weitere Sortierungen: eine große Suche, dann mehrfach filtern über Weichen in verschiedene Pfade
- **F4** Liste – FFE – als Bedingung im Wenn-Modul („Name ist Element von Liste FFE“ → Transcode mit Preset „ffe_filmtafel“); externe Dateien (z. B. Excel) liest ein Modul „Interpreter“ und speist die Werte als Bedingung ein
- **F5** Datei finden – entfällt; Vorarbeiten (vorhandene Master und Proxys) erfasst ein Modul „Fileingest“: läuft einmal mit dem Workflowstart oder manuell, bekommt keine Assets, erzeugt aber welche
- **F6** Prüfungsablage – Der Restore-Master wartet vor einer Weiche, der bestandene QC gibt sie frei, dann Löschen; alte Master sammeln = Löschen durch Verschieben ersetzen; Aufräumen von Hand oder mit einem eigenen Flow
- **F7** Presets – Änderungen werden nicht automatisch übernommen, Hinweis im Workflow
- **F8** EditShare-Suche – Zeitpunkt – eigener Zeitplan, bei jedem Workflow-Lauf (auch nach Zeitplan) und manuell
- **F9** EditShare-Suche – wiederholte Suche – wie heute
- **F10** EditShare-Suche – unvollständige Metadaten – Suche wie heute (der Searcher ist Vorlage), sie liefert leere Felder; ein nachgeschaltetes Modul prüft die kritischen Metadaten und gibt die Assets frei
- **F11** FTP – zweiter Durchgang: Ausgabeordner als Quelle (Fileingest, manuell), QC und Kopieren; welche Clips schon auf dem FTP sind, hält eine Liste fest (auf Liste „fertig“ und Datei vorhanden → QC → Kopieren → Eintrag „auf FTP“); beliebig wiederholbar ohne Dubletten, auch aus einem anderen Workflow
- **F12** Restore (ARK) – Jobs – große Jobs lohnen sich nicht; 2 kleine Jobs, weil es 2 Laufwerke gibt

**CodeZilla**

- **E1** Erneut verarbeiten – Startpunkt – startet am Modul, an dem das Asset endete; ersetzt `retry-<stufe>`; Auswahl über Filter nach Modul und Status in der Asset-Ansicht
- **E2** Metadaten – Schlüssel – `snake_case`: `clip_id`, `identifier`, `title`, `collection`, `veritone_id`, `masters`, `ffe_tafel`, `silence_expected`, `restore_master`; jede Änderung durch ein Modul steht mit altem und neuem Wert in der Historie
- **E3** Muster – Syntax – `{schlüssel}` aus den Metadaten, dazu `{name}` und `{ext}` der Datei des Assets; fehlt ein Wert oder ist er leer, Ausgang „Fehler“ mit dem Schlüssel im Log; ein Muster-Helfer für alle Module
- **E4** Weiche – Regeln – von oben nach unten: Feld, Bedingung (gleich, beginnt mit, enthält, vorhanden, leer), optional ohne Groß-/Kleinschreibung; je Regel ein Ausgang plus „Sonst“; die erste passende Regel gilt
- **E5** Weiche – Clip ohne Veritone-ID – Weiche „`veritone_id` vorhanden“ → nein → Warten → zurück zur Weiche; die ID ergänzt die wiederholte Suche (F9)
- **E9** Muster – Zielordner und Namen – unzulässige Zeichen `<>:"/\|?*` und Steuerzeichen in eingesetzten Werten werden `_`; fehlende Zielordner nach Muster werden angelegt; vorhandene Ziele werden nie überschrieben (Ausgang „Fehler“, außer „Namenskonflikt lösen“)
- **E10** Löschen – Grenze – löscht Datei oder Ordner des Assets bzw. einen Pfad aus einem Metadatum nur unterhalb eines Pflichtordners „Erlaubter Bereich“; außerhalb Ausgang „Fehler“; Verknüpfungen und Junctions werden nicht verfolgt
- **E11** Prioliste – Metadatum – Einträge sind Werte eines gewählten Metadatums (z. B. `collection`); nicht aufgeführte Werte folgen nach Eingangszeit; je Modul eine Prioliste über den bestehenden Datenausgang
- **E12** Transcode, QC – Ausgänge ohne Verbindung – „Abgelehnt“ und „Nicht bestanden“ beenden das Asset ohne Verbindung als *Fehlgeschlagen* mit Grund (Kennzeichen am Ausgang im Deskriptor, Regel in der Engine); kein weiterer Versuch, nur „Erneut verarbeiten“
- **E13** Transcode – Referenzdateien – Tafel-PNG und FFE-Clips liegen in einem Ordner auf einer Freigabe, der im Preset steht; der Worker liest sie dort
- **E14** Transcode – Neuer Master – eigenes Asset über den Ausgang „Neuer Master“ mit kopierten Metadaten (wie „Original“ beim Kopieren); der Proxy läuft über „Erfolg“ und trägt den Restore-Master als `restore_master` für Löschen oder Verschieben nach dem QC
- **E15** Transcode – Proxy-Name – nach Muster; ein anderer Name oder eine zweite, nicht gemeldete Mediendatei ergibt „Fehler“ (wie alt)
- **E16** Transcode – Zusatzprogramm – `ffmpeg`/`ffprobe` über `job.tool()`; das Modul nutzt NVENC, wenn der Worker es kann, sonst die CPU-Variante des Presets
- **E17** Presets – Bezug und Rechte – ein Preset gehört genau einem Baustein (`module_type_id` und Einstellungen); ändern und überschreiben dürfen Besitzer und Admins, andere speichern als neues Preset
- **E18** QC – Prüfplan und Stille – Prüfplan-Preset wie AQC `qc_plan`; `ffe_tafel` schaltet die FFE-Tools zu, Referenzbild aus dem Preset-Ordner; „Stille erwartet“ ist das Metadatum `silence_expected`, gesetzt über Interpreter und Wenn-Modul (Kollektion und Identifier-Präfix, alt `expected_silence`/`silent_clips`), gelesen von Transcode und QC; im Prüfplan „Ton“ gilt die Ausnahme nicht (wie AQC)
- **E19** QC – Prüfbericht – am Job-Ergebnis gespeichert, im Asset-Detail als Tabelle Kriterium – Soll – Ist; Grundlage des Detailberichts QC
- **E20** Test-Modus – eigener Workflow mit Liste als Quelle und ohne ausliefernde Module; keine Wirkung auf die Produktion
- **E21** EditShare-Suche – Umfang – Kollektionen als Einstellung der Quelle; Kriterien und Feldzuordnung wie `core/search.py` und `core/index.py`; je neuer `clip_id` ein Asset, eine vorhandene `clip_id` (auch erledigt) ergibt kein neues Asset
- **E22** Letzte Prüfung – Kriterien wie alt (genau ein EditShare-Clip, Kollektion, Identifier, Titel und Veritone-ID wie in den Metadaten, Identifier eindeutig in der Kollektion, Barcode genau ein Veritone-Asset); Ausgänge „Bestanden“, „Nicht bestanden“, „Fehler“ (Dienst nicht erreichbar)
- **E23** EditShare-Feld setzen – Fehler – Versuchsregel, danach Ausgang „Fehler“; im Workflow „Marathon“ führt „Fehler“ über Warten zurück zum Modul (wie das alte Wiederholen je Zyklus), wiederholte Fehler stehen im Modul-Log
- **E24** Zugangsdaten – Ort und Rechte – Einstellungen → neuer Abschnitt „Anbindungen“ (EditShare, Veritone, später ARK), nur für Admins wie SMTP, nur in der Datenbank; der Worker erhält sie nur mit dem Job, speichert sie nicht und schreibt sie nie ins Log
- **E25** Restore (ARK) – Bandauswahl – im Baustein; der Kern liefert die wartenden Assets mit Metadaten und die Sammeljob-Schnittstelle
- **E26** Restore (ARK) – Datei des Assets – nach dem Restore der Clip-Ordner
- **E27** Restore (ARK) – Stopp – Stopp bricht den laufenden ARK-Auftrag ab, soweit die ARK API es erlaubt; bei Pause läuft er zu Ende wie jeder Job
- **E28** Liste – Modell – benannte Liste in der Datenbank, für alle Workflows; Einträge mit Asset-Bezug oder Schlüssel und Status; Module „Auf Liste setzen“, Liste als Quelle und Bedingung „steht auf Liste“ im Wenn-Modul; der Interpreter füllt eine Liste aus Excel, CSV oder JSON (ersetzt E6, E7)
- **E29** Wenn-Modul – Bedingungen auf Metadaten (E4), Listen (E28) und Dateisystem („Datei vorhanden“); je Regel ein Ausgang plus „Sonst“
- **E30** Restore (ARK) – Jobs – nur kleine Sammeljobs; Anzahl gleichzeitiger Jobs und Dateien je Job kommen aus dem Preset (Marathon: 2 × 50); keine Höchstzahl im Kern
- **E31** Benchmark – Schutz – Der Benchmark-Workflow schreibt nie in Felder, Dateien oder Aufträge, die Marathon 1 nutzt; schreibende Module gegen EditShare, Veritone und ARK laufen dort nur gegen Testfelder oder bleiben ausgeschaltet

### Release Bausteine für Stapelverarbeitung

Generische Bausteine für den Marathon-Nachbau. Metadaten, Muster und Löschen kommen mit dem Prio-Workflow (R1, R5).

- [ ] Wenn-Modul (Weiche) nach Metadaten, Listen und Dateisystem (z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, Veritone-ID vorhanden, steht auf Liste, Datei vorhanden)
  - Entschieden E4, E5, E29
- [ ] Baustein „Liste“: benannte Liste für alle Workflows; Assets auf eine Liste setzen, Liste als Quelle, Bedingung „steht auf Liste“ im Wenn-Modul (Martin)
  - Für den Nachbau: FFE-Liste als Bedingung, Zielordner je Kollektion, Testliste als Quelle, Liste „auf FTP“
  - Entschieden F3, F4, F11, E28; dazu Modul „Interpreter“ für externe Listen (Excel, CSV, JSON)
- [ ] Fileingest: Quelle, die einmal mit dem Workflowstart oder manuell einen Ordner einliest und Assets erzeugt (ersetzt `ingest-master` und `ingest-proxy`, F5)
- [ ] Prioliste: Reihenfolge je Modul nach Metadatum (z. B. Kollektion; ersetzt `res/priority.txt`), Metadaten je Eintrag bearbeiten
  - Entschieden E11

### Release Transcode

Vorlage: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

Baustein, Presets und Zusatzprogramm kommen mit R2 und R3; hier stehen die Marathon-Erweiterungen.

- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und „Stille erwartet“ (Kollektion und Präfix des Identifiers); Name des Proxys nach Muster
  - Entschieden E13, E18
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - Entschieden F6, E14

### Release QC

Vorlage: `PROGRESS-MAM/AQC`.

Der Baustein kommt mit R6; hier stehen die Marathon-Erweiterungen.

- [ ] Mit `ffe_tafel` prüft QC gegen das Referenzbild der FFE-Tafel
- [ ] Prüfplan „Ton“ für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen

### Release API-Baustein

Bisher R4 im Prio-Workflow (Martin). Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/editshare.py`).

- [ ] Baustein „API“ mit Adaptern je System im Kern; Anbindung EditShare unter Einstellungen → „Anbindungen“ (E24)
- [ ] Preset bzw. Variante „EditShare“ mit der Aktion „Felder lesen“ (EditShare-Feld → Metadatum) oder „Felder schreiben“ (Muster → EditShare-Feld); Feldliste, Zuordnung und „Clip finden über“ im Preset
- [ ] Adapter „REST allgemein“ für fremde Systeme
- [ ] Fehler beim Schreiben: Versuchsregel, danach „Fehler“ (E23)
- Entschieden: ein Baustein „API“; je System ein Adapter im Kern (EditShare, Veritone, dazu „REST allgemein“ für fremde Systeme); die spezifische Ausprägung ist ein Preset bzw. eine Variante; ersetzt „ein Baustein je System“ (Martin, Schnitt CodeZilla)
- Entschieden: Prüfen übernimmt das nachgeschaltete Wenn-Modul (F10); die Suche ist ein eigener Quellbaustein ohne Eingang auf denselben Adaptern (CodeZilla)

### Release EditShare & Veritone

Vorlagen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/search.py`, `veritone.py`, `index.py`, `ftpcheck.py`, `editshare.py`).

- [ ] Quelle „EditShare-Suche“: EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - Entschieden F8, F9, F10, E21
- [ ] Letzte Prüfung: prüft je Asset neu in EditShare und Veritone (vor dem FTP); Ausgänge „Bestanden“, „Nicht bestanden“
  - Entschieden E22; FTP-Durchgang siehe F11
- [ ] EditShare-Feld `39d 10 Mbit Proxy Path` setzen: Baustein „API“ mit Preset „EditShare – Felder schreiben“
- [ ] Veritone-Anbindung (Anbindung unter Einstellungen → „Anbindungen“, Adapter Veritone, Preset „Veritone – Felder lesen“)
- Entschieden: Die Fachlogik aus `TOOLBOX`, Searcher und `ES-ARK-API` wird als Marathon-Code nachgebaut, ohne Abhängigkeit auf diese Tools (Martin); neue Fremdpakete kommen mit Kern und Worker-Client oder als Zusatzprogramm (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Restore (ARK)

Vorlagen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- Entschieden: Baustein „ARK Restorer“, aufgesetzt als universeller Restore-Baustein, der über eine API Daten von LTO herstellt; die Besonderheiten von EditShare ARK (große Jobs, Bandsperren) liegen im ARK-Teil; eine allgemeine Ableitung erst, wenn andere Restore-Systeme bekannt sind (Martin)
- [ ] Baustein „Restore (ARK)“: kleine Sammeljobs nach Hauptband, Anzahl und Größe aus dem Preset; Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - Entschieden F12, E25, E26, E27, E30
- [ ] Speicherreserve, Stillstand und gesperrte Bänder regelt der Baustein wie ES-Restore heute

### Nacharbeit Worker-Client & Steuerung (später)

Aus der Abnahme des Releases Worker-Client & Steuerung.

- [ ] Downloadseite `https://<Marathon-Adresse>/download` ohne Anmeldung, mit der der Client heruntergeladen wird (nutzt `GET /api/v1/client/download`)
  - Entschieden: Die Zertifikatswarnung des Browsers auf einem Rechner ohne Stammzertifikat wird hier vorerst hingenommen; der installierte Client importiert das Stammzertifikat danach selbst
  - Offen: Inhalt der Seite (nur Schaltfläche oder zusätzlich kurze Installationsschritte) und Verhalten ohne gebautes Client-Paket
- [ ] Client: installation zertificat: braucht es dass auch für den firmen reverse-proxy? Wenn ja, wird cert immer mit installiert, wenn nein, soll es optional im Installer sein (Marathon arbeitet mit einem Proxy - eigenen Proxy verwenden oder Proxy von Marathon (installaliert Zertifikat)). (Martin)
- [ ] Etwas unklar, was jetz die Staus bereit, online und verfügbar darstellen - lässt sich das reduzieren? Verfügbar stellen war als grünen Punkt dar statt "ja" (Martin)
- [ ] Client Installer mit Marathon-M als Icon - beachte alle Icon-Größen (16x16 bis 256x256 oder was auch immer der Standard ist) (Martin)
- [ ] Workereinstellungen UI überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - [ ] Tray-Icon updated sich zu langsam
  - [ ] Starten, Pause und Stopp direkt über das Tray-Menü (Namen siehe Release Workflow-Steuerung)

## Backlog

### Engine und Worker

- [ ] Pfadzuordnung je Worker (Server-Worker unter Linux sieht `/mnt/...` statt `\\server\freigabe`); Linux-Betrieb als Dienst kommt mit dem Release Prod-Installer
- [ ] Erreichbare Speicherorte je Worker: Jobs nur an Worker, die die Pfade erreichen – zusammen mit der Pfadzuordnung
- [ ] Synthetisches Testprogramm für den Server: Martin beendet parallel von Hand den Worker, um das Verhalten zu prüfen (Martin; ergänzt P1)
- [ ] Watchfolder-Scan in Seiten statt einer Liste in einem Stück, damit auch sehr große Ordner ohne Grenze durchlaufen (heute: Abbruch mit Fehler über 100.000 Dateien, Auflistung höchstens 45 s)
  - Entschieden: Der Worker schickt Seiten `{seq, files, done}`; der Server gleicht jede Seite sofort mit `watch_files` ab, legt stabile Dateien gleich als Asset an und bestätigt erst dann; als verschwunden gilt eine Datei nur nach vollständigem Lauf mit lückenloser Folge (Martin, Ablauf CodeZilla)
  - Entschieden: Keine Obergrenze für Dateien und kein Gesamtlimit für die Laufzeit; ein Lauf läuft, bis er fertig ist. Keine stillen Limits (Martin)
  - Entschieden: Einstellungen global in der Konfiguration; Lebenszeichen höchstens 60 s zwischen zwei Seiten, 5.000 Dateien je Seite (Martin)
  - Entschieden: Abgebrochener Lauf (Lebenszeichen fehlt, Stopp, Lücke) – übernommene Seiten bleiben gültig, nichts gilt als verschwunden, Grund im Modul-Log; Seiten werden bei Netzfehlern mit derselben `seq` erneut gesendet (CodeZilla)
  - Entschieden: Der Worker überspringt Windows-Verzeichnisverbindungen (Junctions) wie symbolische Links, damit kein Lauf endlos kreist (CodeZilla)
  - Entschieden: Ein laufender Scan verhält sich wie ein Job – Pause oder Nicht-Verfügbarkeit des Workers: läuft zu Ende; Stopp des Workers, Pause oder Stopp des Workflows: Abbruch (CodeZilla)
  - Entschieden: „neu“ zählt während des Laufs mit und gilt bis zum Ende des nächsten Laufs (CodeZilla)
  - Vorschlag: Pakete – Migration `0006` (Laufnummer an `watch_files`, Laufzustand an `worker_scan_requests`), Worker-Auflistung in Seiten, Seiten-Endpunkt mit Abgleich und Abschluss (`plan_scan` geteilt), Lebenszeichen im Engine-Takt, Doku; der bisherige Ergebnis-Endpunkt entfällt ohne Übergang

### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
- [ ] Watchfolder: ersetzte Datei – altes Asset beenden („Quelldatei kann nicht mehr zugeordnet werden“), neues Asset mit Hinweis auf die verlorene Vorgängerdatei
  - Offen: Welcher Status ist „beendet“ – Erledigt oder Fehlgeschlagen?
- [ ] Arbeitsordner je Job & Cleanup-Modul: Marschrichtung ein flacher Arbeitsordner je Job, den ein Cleanup-Modul am Ende löscht
- Geplante Module (Marathon-Nachbau siehe „Geplant“):
  - [ ] Mailversand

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
- [ ] Papierkorb auch für User, aber nur mit deren Elementen - Papierkorb vom Admin sieht alles; setzt Release Freigaben & Besitz voraus (Martin)

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.

