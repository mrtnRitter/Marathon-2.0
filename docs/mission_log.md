# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir den nächsten Release und haken ab, was eingebaut und abgenommen wurde.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen · `[x]` eingebaut und abgenommen; ob ein Punkt schon eingebaut ist, zeigt der Abschnitt (*Abnahme offen* = eingebaut, *Geplant*/*Backlog* = noch nicht eingebaut)
- Architektur & Vertrag: `docs/spec.md`
- Abgleich mit dem Code: Stand Commit `c72820f` (add module-builder), 27.11.2026

---

## Abnahme offen

### Release Engine

Vertrag: `docs/spec.md` (Teil 2). Protokoll-Interna (Long-Poll, Abhol-Frist, versionierte Worker-Schnittstelle, Token, Zählregeln der Versuche) sichern die automatischen Tests; hier steht nur, was in der Oberfläche sichtbar ist.

- [ ] Fähigkeiten steuern die Verteilung: Ein Worker bekommt nur Jobs der Modultypen, die in seiner Fähigkeiten-Liste stehen
  - Prüfung: Modultyp aus den Fähigkeiten eines Workers entfernen → Assets an diesem Modul gehen an einen anderen Worker oder warten
- [ ] Zwischen Workflows reihum, keine Workflow-Priorität; im Workflow zuerst das Asset, das am weitesten oben steht
  - Prüfung: zwei laufende Workflows mit je mehreren Assets, ein Worker → die Verarbeitung wechselt zwischen den Workflows; je Workflow kommt das oberste Asset zuerst
- [ ] Worker-Ausfall (Absturz oder Ende): Nach 30 s ohne Meldung ist der Worker offline; das Asset geht zurück auf den Ausgang des vorherigen Moduls und wird neu vergeben; der Server läuft weiter
  - Prüfung: während eines laufenden Jobs (z. B. Kopieren einer großen Datei) den Worker-Client im Task-Manager beenden → nach ca. 30 s offline, Asset wieder vor dem Modul, ein anderer oder der neu gestartete Worker übernimmt
- [ ] Nach 3 unterbrochenen Versuchen am selben Modul *Fehlgeschlagen*; der Log zeigt die Versuche
  - Prüfung: wie oben dreimal am selben Asset → *Fehlgeschlagen*, Log mit drei Versuchen
- [ ] Server-Neustart: Jobs auf anderen Workern laufen weiter; meldet sich der Worker innerhalb von 30 s, wird sein Ergebnis übernommen
  - Prüfung: während eines langen Kopierjobs den Server neu starten → der Job läuft zu Ende, das Asset geht normal weiter

### Release Worker-Client & Steuerung

- [ ] Zusatzprogramme (z. B. ffmpeg) vom Server: Ablage `.data/client-tools/<name>/`, im Client `%LOCALAPPDATA%\MarathonWorker\tools\<name>\<version>\`
  - Entschieden: Abgleich beim Start und alle 10 Minuten, jede Datei per SHA-256 geprüft; Version = Inhalts-Hash
  - Prüfung: Ordner mit einer Datei unter `.data/client-tools/<name>/` ablegen, Client neu starten → die Datei liegt im Client-Ordner; Datei auf dem Server ändern → spätestens nach 10 Minuten neuer Versionsordner, der alte ist weg

### Release Modul-Builder – erster Wurf

Vertrag: `docs/spec.md` Teil 4 (Migration `0012_macros`, Worker-Protokoll unverändert). Leitidee: die umfassende Abstraktion – aus atomaren Bausteinen entstehen Makro-Systeme. Ersetzt die Teilworkflows (Sub) aus dem Backlog.

Entschieden: Code-Module bleiben Python im Repo; ein freier Code-Block ist verworfen (Ausführung beliebigen Codes auf allen Workern)

- [ ] Nutzer sehen nur Modul und Einstellungen; Innenleben nur Ersteller und Admin im Builder; Sprung „Im Builder öffnen“ aus dem Workflow
- [ ] Versionen: Workflows behalten ihre Version; Update-Hinweis im Workflow; Ersteller oder Admin aktualisiert auf Wunsch alle eigenen Workflows

### Release Freigaben & Besitz

Vertrag: `docs/spec.md` Teil 5 (Migration `0013_access`, Worker-Protokoll unverändert) mit allen Entscheidungen, Rechten je Stufe und Texten. Ersetzt `workflow_shares`, `can_edit_macro`, „alle Module für alle“ und Standardmodul = ohne Eigentümer. Server-Interna (eine Prüfung für alle Objekte, Fehlercodes, Datenübernahme) sichern die automatischen Tests; hier steht nur, was in der Oberfläche sichtbar ist. Für die Nutzersicht: Test-Dummy-Konto (`test-dummy-code`), zweite Person im privaten Browserfenster.

- [ ] Teilen: ein Dialog für Workflows und Module; neue Objekte sind privat; Freigabe an „Alle“ oder einzelne Nutzer zur Ansicht, Verwendung oder Bearbeitung
  - Prüfung: als Admin einen Workflow anlegen → Test-Dummy sieht ihn nicht; „Alle: Zur Ansicht“ → sichtbar, Starten nicht möglich; „Zur Verwendung“ → Starten und Stoppen möglich; „Zur Bearbeitung“ → Bearbeiten möglich; Schalter „Teilen“ aus → wieder privat
- [ ] Unsichtbare Workflows erscheinen nirgends, auch nicht in Zählern
  - Prüfung: als Test-Dummy bei einem privaten Admin-Workflow mit Assets Workflows, Dashboard, Assets und Reports durchsehen → keine Spur
- [ ] Module nach Stufe: Modulliste ab Ansicht, Palette ab Verwendung, „Im Builder öffnen“ ab Bearbeitung
  - Prüfung: privates Admin-Modul für „Alle“ Stufe für Stufe freigeben und als Test-Dummy jeweils Modulliste, Palette und Builder ansehen
- [ ] Blindmodul: Ein nicht freigegebenes Modul in einem sichtbaren Workflow zeigt weder Name, Icon, Einstellungen noch Logs; Zähler und Ausgänge mit Beschriftung bleiben sichtbar
  - Prüfung: Admin-Workflow mit privatem Modul für den Test-Dummy freigeben → Knoten „Nicht freigegebenes Modul“; im Asset-Detail ebenso; Entfernen fragt „… kannst Du es nicht wieder einfügen. Entfernen?“
- [ ] Besitz: Anlage durch einen Nutzer → er ist Besitzer, durch einen Admin → „Admin“; nur Admins ändern den Besitzer; gelöschter Nutzer → Besitz geht an „Admin“
  - Prüfung: Spalte „Besitzer“ in Workflow- und Modulliste; als Admin im Teilen-Dialog den Besitzer wechseln; Nutzer mit eigenem Workflow löschen → Besitzer „Admin“
- [ ] Bearbeitungssperre: Ein Objekt bearbeitet immer nur eine Person; nach „Sperre aufheben“ durch einen Admin kann der bisherige Bearbeiter nicht mehr speichern
  - Prüfung: Test-Dummy bearbeitet einen Workflow, Admin öffnet ihn → „Wird gerade bearbeitet von …“, nur lesbar; Admin hebt die Sperre auf → Speichern beim Test-Dummy scheitert mit „Bitte neu laden“
- [ ] Modul löschen archiviert: verwendende Workflows laufen in ihrer Version weiter; „Verwendet“ zählt nur Workflows, die der Nutzer sehen darf
  - Prüfung: verwendetes Modul löschen → Workflow läuft weiter, Modul fehlt in Liste und Palette
- [ ] Modul aktualisieren: Knopf an der Instanz; im Builder „Workflows aktualisieren“ (Besitzer: eigene, Admin: alle); gesperrte Workflows werden übersprungen und gemeldet, Admins können erzwingen
  - Prüfung: neue Modulversion speichern, während ein verwendender Workflow im Bearbeiten ist → übersprungen und gemeldet; „Gesperrte trotzdem aktualisieren“ → aktualisiert
- [ ] Verlauf: Eingriffe der Admins in fremde Objekte stehen im Verlauf
  - Prüfung: als Admin einen Workflow des Test-Dummy ändern → im Teilen-Dialog unter „Verlauf“ „Bearbeitet“

### Release Housekeeping

Quelle: `marathon-to-do.md`. Hinweise für Co-Agenten: `AGENTS.md`.

- [ ] Datenbank-Basis: Die Migrationen `0001`–`0014` sind in einer Basis `0001` zusammengefasst; eine neue Datenbank entsteht direkt im heutigen Stand
  - Entschieden: kein Upgrade-Weg für ältere Stände; die Dev-Datenbank wird neu aufgebaut (Martin)
  - Prüfung: Datenbank zurücksetzen (Server beenden, `.data` löschen, `python build.py`, `python run.py`) → Server startet, Standardmodule und Server-Worker sind da
- [ ] `python build.py --test` richtet nur die Testumgebung ein und nennt am Ende die Testbefehle
  - Prüfung: ausführen → kein UI-Build, kein Worker-Client, am Ende drei Testbefehle
- [ ] Worker-Client wird nur neu gebaut, wenn sich seine Quellen geändert haben
  - Prüfung: `python build.py` zweimal nacheinander → beim zweiten Lauf wird der Worker-Client übersprungen
- [ ] Gesamtsuite in einem Befehl unter 170 s (Vorlage-Datenbank, parallel)
  - Prüfung: `.venv\Scripts\python -m pytest -q -n auto` → alles grün, Laufzeit unter 170 s

### Release Presets – Gerüst

Vertrag: `docs/spec.md` Teil 6 (Migration `0002_presets`, Worker-Protokoll unverändert). Für die Nutzersicht: Test-Dummy-Konto (`test-dummy-code`).

- [ ] Menüpunkt „Presets“ unter „Module“: Liste mit Name, Beschreibung, Besitzer, Zugriff und letzter Änderung (Martin)
  - Prüfung: Seite öffnen → ohne Presets steht dort „Noch keine Presets“
- [ ] „Neues Preset“ legt ein Preset mit Name und Beschreibung an; neue Presets sind privat
  - Prüfung: ohne Namen „Anlegen“ → „Name fehlt“ am Feld; mit Namen → Preset steht sofort in der Liste, als Admin mit Besitzer „Admin“, als Test-Dummy mit dessen Namen
- [ ] Presets im Freigabesystem: Besitz und Teilen-Dialog wie bei Workflows und Modulen; ohne Freigabe nirgends sichtbar
  - Prüfung: Admin-Preset → Test-Dummy sieht es nicht; „Teilen“ → „Alle: Zur Ansicht“ → Test-Dummy sieht es ohne „Teilen“ im Menü

Entschieden:
- Gerüst ohne Bezug zum Baustein, ohne Bearbeiten und Löschen; das kommt mit dem Modul Transcode
- Presets sind Objekte des Freigabesystems (Teil 5), keine Sonderregeln

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo `docs/spec.md` (Teil 3) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Nächster Release: Dev & Prod – Umgebungen und Updates

Vertrag: `docs/spec.md` Teil 7 (Migration `0003_packages`, Worker-Protokoll 3 mit optionalen Feldern). Ersetzt die Backlog-Punkte „Rollout von Client-Versionen und Modulen“, „Ecosystem für Serverupdates“ und „Rollout von Code-Modulen“.

- [ ] Getrennte Umgebungen: `[instance] role = "dev" | "prod"` in der neuen, nicht versionierten `config/marathon.local.toml`; eigene Kennung je Installation; Dev deutlich als „Dev“ gekennzeichnet (Martin)
- [ ] Worker kennen ihren Server: Der Client merkt sich die Kennung seines Servers und arbeitet nie für einen anderen
- [ ] Dev arbeitet nur mit dem eingebauten Worker: kein Client-Download, Worker-Clients werden abgewiesen
- [ ] Bausteine als signierte Pakete aus Dev: in Prod unter Einstellungen → „Pakete“ einspielen, wirkt ohne Neustart und ohne neuen Client; Rückfall auf eine ältere Version
- [ ] Worker-Client als Paket aus Dev: in Prod einspielen → Download und Auto-Update an alle Clients
- [ ] Kern per Git-Stand, `python build.py` und `restart`; laufende Jobs bleiben ungestört
- [ ] Konsole: `help` / `--help` zeigt alle Eingaben (Martin)

Entschieden:
- Module und Client per Paket-Upload, der Kern per Git-Stand und `build.py` (Martin)
- Prod läuft vorerst auf Windows; Linux-Betrieb und Pfadzuordnung später (Martin)
- Pakete sind mit dem Schlüssel des Dev-Servers signiert (Ed25519); Prod nimmt nur Pakete vertrauenswürdiger Schlüssel an; einspielen dürfen nur Admins
- Bausteine aus Paketen dürfen nur Python-Pakete nutzen, die Server und Client mitbringen; neue Abhängigkeiten = Kern-Update
- Standard ist `role = "dev"`; eine Prod-Installation setzt `role = "prod"` in `config/marathon.local.toml`

Abnahmeplan:
1. Getrennt: Beide Oberflächen zeigen ihre Rolle; ein Prod-Client, der per hosts-Eintrag auf Dev zeigt, meldet „Falscher Server – Client neu installieren“ und arbeitet nicht
2. Dev: „Client herunterladen“ fehlt; Deine Test-Workflows laufen auf dem eingebauten Worker
3. Baustein ausrollen: neuen Baustein in Dev testen, `python build.py --package-module <id>`, in Prod einspielen, während ein Workflow läuft → Modul in der Palette, laufender Workflow ungestört, kein Neustart; nach spätestens 1 Minute meldet ein Client den neuen Modultyp, nach dem Eintrag in seine Fähigkeiten läuft ein Job
4. Rückfall: ältere Version unter „Pakete“ aktivieren → Workflows nutzen wieder die alte Version
5. Schutz: veränderte oder unsignierte Paketdatei einspielen → Meldung, nichts geändert
6. Client ausrollen: `python build.py --package-client …` in Dev, in Prod einspielen → die Clients aktualisieren sich nach dem Ende ihrer Jobs selbst
7. Kern-Update: `git pull`, `python build.py`, `restart` während eines Kopierjobs → der Job läuft durch
8. Konsole: `help` listet alle Befehle

### Release Modul-Builder – Fixes & Verfeinerung

Vertrag: `docs/spec.md` Teil 4; setzt Release Freigaben & Besitz voraus

- [ ] Befunde aus Martins Test des ersten Wurfs
  - Offen: Liste der Befunde (Bedienung, Darstellung, fehlende Funktionen)

### Release Datei- und Ordner-Dialog

Vertrag: `docs/spec.md` §3.6 (nur Quelle `Server`); offene Punkte unten gehen vor

- [ ] Ausbau von `FolderDialog` zum vollwertigen Datei-/Ordner-Dialog (`mode: "folder" | "file"`) ohne Favoritenspalte links; Dateien im Ordner-Modus zur Orientierung sichtbar
  - Offen: Rückgabe als `{ scope, worker_id, path }` kommt erst mit dem Pfadmodell (Release Lokale Watchfolder & Rechnerwechsel). Vorschlag: bis dahin Pfad als Text, Schnittstelle so anlegen, dass sie später erweitert wird
- [ ] Quelle `Server` (Laufwerke des Servers und Freigaben von `\\<Server-Adresse>`); Quelle `Dieser Rechner` folgt im Release Lokale Watchfolder & Rechnerwechsel
  - Offen: Dürfen normale Nutzer die Laufwerke des Servers sehen oder nur die Freigaben?
  - Offen: Bleibt der Umschalter „Laufwerke“ | „Server“ aus dem Release Worker-Steuerung, oder wird beides zu `Server` zusammengefasst?
  - Offen: `GET /api/v1/fs/dirs` als Alias behalten oder entfernen?
- [ ] Kopfzeile wie Windows Explorer: Zurück, Vor, Nach oben, Aktualisieren, anklickbare Breadcrumb-Pfadleiste mit Editiermodus und Autocomplete-Dropdown (`↓`/`↑` wählen, `Tab` ergänzen, `Enter` betreten), clientseitiges Filterfeld (Teilstring, Endungen wie `.mp4`, Wildcards)
- [ ] Ansichten `Liste` (mehrspaltig vertikal fließend, Icon + Name) und `Details` (sortierbare Tabelle: Name, Änderungsdatum, Typ, Größe; Ordner zuerst) mit Dateigruppen-Icons (`lucide-react`)
- [ ] Performance für große Ordner (5.000+ Dateien): Backend-Limit von 1.000 auf 10.000 angehoben (Hinweis bei Kappung) und virtualisiertes Rendering im Frontend
  - Offen: Virtualisierung selbst bauen (Spec: ohne externe Bibliothek) oder eine kleine Bibliothek zulassen?

### Nacharbeit Worker-Client & Steuerung (später)

Aus der Abnahme des Releases Worker-Client & Steuerung.

- [ ] Downloadseite `https://<Marathon-Adresse>/download` ohne Anmeldung, mit der der Client heruntergeladen wird (nutzt `GET /api/v1/client/download`)
  - Entschieden: Die Zertifikatswarnung des Browsers auf einem Rechner ohne Stammzertifikat wird hier vorerst hingenommen; der installierte Client importiert das Stammzertifikat danach selbst
  - Offen: Inhalt der Seite (nur Schaltfläche oder zusätzlich kurze Installationsschritte) und Verhalten ohne gebautes Client-Paket
- [ ] Client: installation zertificat: braucht es dass auch für den firmen reverse-proxy? Wenn ja, wird cert immer mit installiert, wenn nein, soll es optional im Installer sein (Marathon arbeitet mit einem Proxy - eigenen Proxy verwenden oder Proxy von Marathon (installaliert Zertifikat)). (Martin)
- [ ] Workersteuerung UI: Play und Stop werden zu einem Button mit wechselnden Symbol - Sofort bleibt als extra Button - bei Sofort Aus ist das Stop-Symbol zu weit oben und damit nicht mittig auf dem Button. Vergleiche mit dem Stop-Button. (Martin)
- [ ] Etwas unklar, was jetz die Staus bereit, online und verfügbar darstellen - lässt sich das reduzieren? Verfügbar stellen war als grünen Punkt dar statt "ja" (Martin)
- [ ] feld "wird sofort gestopp" in worker übersicht tabelle oben braucht es nicht - sofort stoppen geht ja schnell (Martin)
- [ ] Client Installer mit Marathon-M als Icon - beachte alle Icon-Größen (16x16 bis 256x256 oder was auch immer der Standard ist) (Martin)
- [ ] Workereinstellungen UI überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - [ ] Tray-Icon updated sich zu langsam
  - [ ] Starten, Stoppen, Sofort Aus direkt über Tray-Menü

### Release Lokale Watchfolder & Rechnerwechsel

Vertrag: `docs/spec.md` §3.4 (Rechner-Erkennung im Browser), §3.5, §3.6 (Quelle `Dieser Rechner`); offene Punkte unten gehen vor

#### Rechner-Erkennung im Browser

- [ ] Lokale Rechner-Erkennung im Browser über einen Loopback-only-Endpunkt (`127.0.0.1`) mit strenger `Origin`-Prüfung und kurzlebigem Anwesenheits-Ticket (`presence_token`, plus Tray-Fallback-Link), damit Marathon weiß, an welchem Rechner der Nutzer gerade sitzt – ohne User↔Worker-Bindung und ohne Zugriff auf fremde Rechner übers Netz; setzt Release HTTPS voraus
  - Offen: Browser fragen beim ersten Zugriff auf `127.0.0.1` um Erlaubnis („Loopback-Netzwerk“); die Abfrage darf nur nach einem Klick starten. Wo in der Oberfläche löst der Nutzer sie aus, und was zeigt Marathon bei verweigerter Erlaubnis?
  - Offen: Der veraltete Header `Access-Control-Allow-Private-Network` aus der Spec entfällt. Vorschlag: streichen, nur `Access-Control-Allow-Origin` und `targetAddressSpace: "loopback"` im Browser
  - Offen: Tray-Fallback-Link: Wie wird das Cookie `marathon_local_worker` geprüft (eigener Token-Zweck, Tabelle) und wie lange gilt es?
  - Offen: Hauptweg Loopback und Tray-Link als Rückfall – oder beide gleichwertig?
- [ ] Anfragen an Worker (Ordnerauflistung, Pfadprüfung) laufen über den ausgehenden Long-Poll des Workers und werden in der Datenbank gehalten, nicht im Server-Speicher
  - Offen: Tabelle für diese Anfragen fehlt in Migration `0010` (Aufbau, Zeitlimit, Aufräumen)

#### Watchfolder auf Workern

- [ ] Watchfolder wird eine Fähigkeit der Worker (ab Werk oberste Prio) und ersetzt den Server-Hintergrunddienst (`watcher.py`); ist kein passender Worker verfügbar, wartet der Scan mit Eintrag im Modul-Log
  - Offen: Scan als Job oder als kurze Nebenanfrage wie die Ordnerauflistung? Ein Job braucht heute mindestens ein Asset, und ein Worker macht nur einen Job – ein langer Kopierjob würde alle Scans dieses Workers anhalten. Vorschlag: Nebenanfrage; der Worker liefert nur die Dateiliste, der Server wertet sie mit `plan_scan`/`apply_scan` aus
  - Offen: „Ab Werk oberste Prio“ bewirkt nichts, weil der Rang nur zwischen Workern wählt, nicht zwischen Jobs eines Workers. Streichen oder anders fassen?
  - Offen: Wer scannt Netzwerkpfade – nur der Server-Worker (Mission Log) oder der beste Worker nach Rang (Spec)? Bei Rang entscheidet unter gleich hohen Workern der Name
  - Offen: Update bestehender Installationen: `watchfolder` in die Fähigkeiten aller bestehenden Worker (inkl. Server-Worker) und in `[server_worker] skills` aufnehmen, sonst scannt nach dem Update niemand mehr
- [ ] Strukturiertes Pfadmodell `{ scope: "network" | "local", worker_id, path }` statt Worker-Name im Pfad-String; in der UI lesbar als Chip `[Worker-Name] D:\Ingest`; Netzwerkpfade scannt der Server-Worker, lokale Pfade ausschließlich die gewählte `worker_id`
  - Offen: Feldname einheitlich `scope` oder `path_scope` (Mission Log und Dialog vs. Spec §3.5)
  - Offen: Bestehende lokale Pfade (heute Laufwerke des Servers) würden „unvollständig“. Vorschlag: bei der Migration `worker_id = server-worker`
  - Offen: Gilt das Pfadmodell auch für Ziele von Kopieren und Verschieben?
  - Offen: Gemappte Laufwerke (z. B. `Z:\`) gelten als lokal, nur `\\…` als Netzwerk – so gewollt?
- [ ] Nahtloser Rechnerwechsel (Rechner 1 → Rechner 2): Beim Anlegen lokaler Pfade wird der aktuell erkannte lokale Rechner vorgeschlagen; öffnet der Nutzer den Workflow an einem anderen Rechner, bietet Marathon per 1-Klick-Umschaltung (und beim Starten eines gestoppten Workflows) an, den Workflow auf den aktuellen Rechner umzustellen – inkl. Live-Prüfung, ob der lokale Pfad dort existiert
  - Offen: Was passiert mit Assets, die noch an Rechner 1 gebunden sind, wenn der Workflow auf Rechner 2 umgestellt wird?
- [ ] Sticky Locality: lokal erfasste Assets bleiben an ihre `worker_id` gebunden, bis ein Modul die Datei auf einen Netzwerkpfad schreibt; danach normale Verteilung nach Fähigkeiten-Rang
  - Offen: Lokales Ziel auf Worker X bei einem Asset, das an Worker Y gebunden ist – verbieten (Prüfung beim Speichern) oder umbinden?
  - Offen: Gebundener Worker wird gelöscht. Vorschlag: Asset *Fehlgeschlagen* statt freigeben (der lokale Pfad existiert anderswo nicht)
  - Offen: Gebundener Worker lange nicht verfügbar – nur warten oder Hinweis am Asset?
- [ ] Kontextsensitive Fehlermeldungen direkt am Watchfolder-Modul: kein Worker-Client auf dem aktuellen Rechner erkannt → Link zum Client-Download; zugewiesener Worker ist ein anderer Rechner → 1-Klick-Umstellung auf diesen Rechner; zugewiesener Worker ist offline, gestoppt oder nicht verfügbar → Grund + Link zu den Worker-Einstellungen
  - Entschieden (Release Zugang & Nutzer): Normale Nutzer sehen alle Worker lesend; der Client-Download ist für alle angemeldeten Nutzer da
- [ ] Watchfolder-Spalten auf `neu` (links, Funde des laufenden Scans; danach → `erfasst`) und `erfasst` (rechts) umgestellt, `wartet` entfällt; gefundene Assets gehen direkt weiter
  - Offen: Was steht in `neu` – Dateien, die noch auf Stabilität warten, oder Assets, die der laufende Scan gerade angelegt hat?
- [ ] Warten-Modul zeigt Assets während der Wartezeit in der Spalte `wartet`, danach `erledigt` über Ausgang `Erfolg`
  - Offen: Im Release Worker-Steuerung wurde `wartet` gerade entfernt. Bewusst zurück oder Punkt streichen?

#### Datei-Dialog: Quelle „Dieser Rechner“

- [ ] Quelle `Dieser Rechner` (Live-Listing über den ausgehenden Long-Poll des lokal erkannten Workers, abgesichert über `presence_token`; Admins dürfen zusätzlich beliebige Online-Worker wählen; Hinweis + Download-Link falls lokal kein Client läuft)
  - Offen: Verhalten, wenn der Worker gerade nicht antwortet (Zeitlimit 10 s, Meldungstext)

## Backlog

### Engine und Worker

- [ ] Umstieg auf Linux & Pfadzuordnung je Worker (Server-Worker sieht `/mnt/...` statt `\\server\freigabe`); dazu Prod als Linux-Dienst – Prod läuft bis dahin auf Windows
- [ ] Erreichbare Speicherorte je Worker: Jobs nur an Worker, die die Pfade erreichen – zusammen mit der Pfadzuordnung
- [ ] Sammeljobs: Ein Modul sammelt mehrere Assets nach einer Regel (z. B. gleicher Schlüssel) und veröffentlicht einen Job; Teilergebnisse je Asset
- [ ] Syntethisches Testprogramm für Server - ich kann parallel manuell den Worker killen, um dieses Verhalten zu prüfen (Martin)

### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
- [ ] Watchfolder: ersetzte Datei – altes Asset beenden („Quelldatei kann nicht mehr zugeordnet werden“), neues Asset mit Hinweis auf die verlorene Vorgängerdatei
  - Offen: Welcher Status ist „beendet“ – Erledigt oder Fehlgeschlagen?
- [ ] Arbeitsordner je Job & Cleanup-Modul: Marschrichtung ein flacher Arbeitsordner je Job, den ein Cleanup-Modul am Ende löscht
- Geplante Module:
  - [ ] Transcode (`Transcoder`; Wahl von GPU oder CPU je Worker regelt das Modul; erstes Modul mit Zusatzprogramm, damit Abnahme von `job.tool("<name>")`)
  - [ ] QC (`AQC`)
  - [ ] Searcher (`ES-Search`)
  - [ ] Restore (`ES-ARK-API`)
  - [ ] Mailversand
  - [ ] Report erstellen
  - [ ] API / Fachbibliotheken (`TOOLBOX`, EditShare, Veritone, ARK, awork) → später
  - [ ] Umbenennen: weitere Methoden
  - [ ] Prioliste: Metadaten je Eintrag bearbeiten, Verarbeitung nach Prio
  - [ ] Rechenintensive Module (Transcode, QC …) beim Einbau für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl vorsehen
- [ ] Presets ausbauen (mit Transcode): bestehende verändern, Bezug zum Baustein; ein Modul, das mit Preset arbeitet, bietet in den Moduleinstellungen „als Preset speichern“ (neues Preset, bestehendes überschreiben); Gerüst siehe Release Presets – Gerüst (Martin)
- [ ] Modul-Builder: Verschachtelte Module (Modul aus Modulen)
- [ ] Modul-Builder: Begrenzte Ausdruckssprache für kleine Logik (Bedingungen, Namensmuster, Metadaten) ohne Datei-, Netz- oder Importzugriff

### Assets und Daten

- [ ] Datenmodell Assets (ein Asset ist die Hülle für Dateien und Metadaten) -> großer Punkt: die greifen Module auf Dateien und Metadaten zu, insbesonder wie wird das im UI nachvollziehbar und verständlich? (Martin)
- [ ] Assets hinzufügen: manuell und einfacher Listenimport
- [ ] Asset mit mehreren Dateien (z. B. OP-Atom, Interview aus vielen Einzeldateien): Eine Kopie wird eine weitere Datei des Assets statt eines neuen Assets – vertagt
  - Offen: Welche Datei verarbeiten Folgemodule standardmäßig? Wie wird nur die neue Kopie weiterverarbeitet (`asset_x.copy_a`)?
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

### Repo & Entwicklung

Rest aus dem Housekeeping (`marathon-to-do.md`).

- [ ] Sporadischer Fehlschlag in `tests/test_client_app.py:352` bei parallelen Läufen (`-n auto`); einzeln grün
- [ ] Tests aufräumen: Inventar je Datei (Vertragspunkt, Laufzeit, Duplikate), abgelöste Verträge und Duplikate entfernen, große Testdateien nach Themen teilen, gemeinsame Fixtures (z. B. Client mit Sperr-Token, Fabrik für Nutzer, Admin und Freigaben)
- [ ] `docs/spec.md` aufteilen in `docs/spec/` (`index.md` mit Grundsätzen, Begriffen und Status je Bereich, je Bereich der geltende Vertrag; Abgelöstes streichen); dabei Status von Teil 4 und §3.2 (`auth_locks` ohne Live-Trigger) an den Code angleichen; Mission-Log und Briefings verweisen danach auf die Spec-Dateien

### Änderungen Martin (diesen Bereich immer im Doc belassen!)

Eingang für neue Punkte; einsortierte Punkte tragen den Vermerk „(Martin)“.
- wie laufen updates vom Server jetzt? Idee: im Dev wird update paket erstellt (dafür ein build) und im prod über einstellungen als update eingespielt - dafür ein update helper, der db und server stoppen kann, installation vornimmt und alles neu startet
- update module: um builder kommt eine importfunktion, dort lassen sich neue bausteine hinzufügen - neue Bausteine aktiv ohne Serverneustart
- modulbuilder: wir durchleuchten alle tools, die es jetzt schon gibt und suchen nach kleinsten gemeinsamen nennern, das werden unsere bausteine, dazu logik-verzweigung, wartelisten und zähler, ein- und ausgang -- wenn sich damit ein system aufbauen lässt, das universell ist, ist die ganze idee gestrichen
- housekeeping ist noch nicht abgeschlossen - tests noch aufräumen, reduziehen, dazu bitte einen prüfplan für mich - ich bin erschlagen von den offenen punkten - was soll ich wo klicken und muss ich das wirklich machen, wir haben doc hdie Tests?
- Datenmodell: verworfen - das ist zu verrückt. Aber: module, die neue assets erzeugen bekommen einen zweiten ausgang für die alten assets (zb. kopieren). Dann kann man klar entscheiden, ob das original oder die kopie weiterverarbeitet werden soll
- workflow pause statt stopp: pause heißt, alle assets in den modulen werden abgeschlossen, neue asstes kommen nicht in die verarbeitung, assets in den wartelisen bleiben dort. WF stoppen: alle prozesse werden sofort abgebrochen, alle assets sind beendet, alle warte-process- und ergebnislisten werden geleert. Analog dazu das gleiche verhalten bei worker (stop wird pause, sofort stop wird stop mit gleicher funktion)
- bei stopp: 2. bestätigung und meldung, das x assets sofort abgebrochen werden und dem workflow neu zugeführt werden müssen
- baustein Listen und suchbaustein für csv oder json listen mit key -> ausgang ist dann gefilterte liste - liste auch als ausgang möglich. Dann stehen dort die assets einfach drauf und können gesammelt werden oder von dort weiter in ein anderes Modul gehen als neuen input

- weiteres Vorgehen: 
  - Repo auf Stand bringen: Housekeeping war noch nicht abgeschlossen, Tests aufräumen, diesen Log hier bereinigen: prüfplan für martin mit allem, was nicht durch tests abgedeckt ist, alle anderen Abnahmen daher entweder zum Prüfplan oder rausnehmen (zeilen löschen, nicht abhaken), Martin kann gut UI/UX testen und geht davon aus, das besprochenen Funktionen eingebaut sind, Martin kann vorgeben, wie Dinge funktionieren soll und möchte keine kleinteiligen Tests mehr machen (A klicken, B passiert .... dafür haben wir die synthetischen Tests)
  - Punkte aus diesem Abschnitt mit in geplante Releases übernehmen, prüfen, ob sich Punkte widersprechen oder doppelt sind
  - sofern nötig, um weiter zu kommen, arbeitet Martin Prüfplan an, ansonsten erstmal weiter mit nächsten Punkt
  - Analyse der bestehenden Tools inkl. der Marathon-Adapter und Marathon Kontexte:
    - https://github.com/PROGRESS-MAM/AQC
    - https://github.com/PROGRESS-MAM/ES-Restore
    - https://github.com/PROGRESS-MAM/Marathon
    - https://github.com/PROGRESS-MAM/Transcoder
    - https://github.com/PROGRESS-MAM/TOOLBOX
    - https://github.com/PROGRESS-MAM/ES-Search

    - welche gemeinsamkeiten gibt es, welche Bausteine lassen sich daraus erzeugen. Benchmark: wir erstellen den Ablauf in Marathon mit Marthon 2.0 mit Bausteinen, Modulen und Workflow
    - gibt es hierfür keine sinnvollen gemeinsamen Nenner, lassen sich keine sinnvollen Bausteine und Module extrahieren, brechen wir den Modulbuilder ab. Nicht sinnvoll wäre: die Bausteine werden zu komplex (zb. 1 Module mit 50 Bausteinen), Bausteine lassen sich nicht verallgemeinern, aus Bausteinen lassen sich keine sinnvollen andere Module bauen, jedes Modul braucht seine ganz spezifischen Bausteine
    - Mit vorliegende Analyse planen wir die nächsten Schritte. Halte das Ergebnis knapp, bewerte kritisch, prüfe ob der Modulbuilder eine Komplexität einführt, die der Sache nicht angemessen ist. Ziel von Marathon ist es, große Stapelverarbeitungen zu ermöglichen. Ziel vom Modulbuilder ist es, einfach neue Module zu erzeugen oder Module zu erzeugen, die sich nicht verändern lassen (Stichwort Freigabesystem) um Prozesse gegen Fehlbedienung abzusichern 