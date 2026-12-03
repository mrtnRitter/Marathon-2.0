# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases und halten fest, was Martin prüft.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec.md`; Hinweise für Co-Agenten: `AGENTS.md`
- Abgleich mit dem Code: Stand Commit `1c41347`, 03.12.2026

---

## Fahrplan

1. **Housekeeping – Abschluss:** Tests aufräumen, Spec aufteilen (nächster Release)
2. **Entscheidung Modul-Builder:** Martin entscheidet nach Durchsicht von `docs/analyse_modulbuilder.md`
3. **Dev & Prod – Umgebungen und Updates**
4. **Workflow-Steuerung – Pause, Stopp, Original-Ausgang**
5. Danach die übrigen Releases unter „Geplant“ in ihrer Reihenfolge

Der Prüfplan läuft nebenher; kein Punkt darin hält einen Release auf.

---

## Prüfplan Martin

Logik, Rechte, Zählregeln und Schnittstellen sichern die automatischen Tests. Hier steht nur, was kein Test zeigen kann: Bedienung, Darstellung, Verständlichkeit und Verhalten auf echten Windows-Rechnern. Es gibt keine Klickfolgen. Sieh Dir den Bereich an, wie Du ihn im Alltag nutzen würdest; was anders ist als erwartet, kommt unter „Änderungen Martin“.

- [ ] **P1 Echtbetrieb auf Windows** – *Muss vor dem Prod-Betrieb, passt zur Abnahme von Dev & Prod*
  - Server und mindestens ein Worker-Client auf getrennten Rechnern, ein langer Kopierjob. Den Worker-Client im Task-Manager beenden, später den Server neu starten.
  - Erwartet: Es geht nichts verloren. Das Asset läuft weiter oder steht nach drei Abbrüchen am selben Modul mit Log auf *Fehlgeschlagen*. Der Server läuft weiter.
- [ ] **P2 Freigaben & Besitz aus Sicht einer zweiten Person** – *Kann, jederzeit*
  - Test-Dummy (`test-dummy-code`) im privaten Browserfenster. Teile als Admin einen Workflow und ein Modul in verschiedenen Stufen und sieh Dir an, was der Test-Dummy sieht: Workflows, Module, Palette, Asset-Detail, Bearbeitungssperre, Besitzer.
  - Worauf achten: Ist der Teilen-Dialog verständlich? Wirken das Blindmodul („Nicht freigegebenes Modul“) und die Sperrhinweise klar?
- [ ] **P3 Presets-Seite** – *Kann, jederzeit*
  - Seitenleiste → „Presets“ (unter „Module“): Liste, „Neues Preset“, Teilen.
  - Worauf achten: Passt die Seite in Aufbau und Wortwahl zu Workflows und Modulen?
- [ ] **P4 Modul-Builder** – *erst nach der Entscheidung Modul-Builder; bei „Zurückbauen“ entfällt der Punkt*
  - Modul im Builder bauen, im Workflow verwenden, neue Version speichern, Update-Hinweis und „Workflows aktualisieren“ ansehen.
  - Worauf achten: Bedienung, Darstellung, fehlende Funktionen. Die Befunde gehen in „Modul-Builder – Fixes & Verfeinerung“.

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo `docs/spec.md` und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Nächster Release: Housekeeping – Abschluss

Quelle: `marathon-to-do.md` (Abschnitte 4 und 5). Die Datenbank-Basis, `build.py --test`, die Vorlage-Datenbank und `xdist` sind erledigt.

- [ ] Test-Inventar je Datei: Vertragspunkt, Laufzeit (`--durations`), Duplikate; daraus eine Liste behalten / zusammenlegen / löschen mit Grund
- [ ] Tests aufräumen: abgelöste Verträge, Duplikate und Tests auf Implementierungsdetails entfernen, große Testdateien nach Themen teilen, gemeinsame Fixtures (z. B. Client mit Sperr-Token, Fabrik für Nutzer, Admin und Freigaben)
- [ ] Sporadischer Fehlschlag in `tests/test_client_app.py:352` bei parallelen Läufen (`-n auto`); einzeln grün
- [ ] Regel in `AGENTS.md`: ein neuer Test nur je Vertragspunkt oder behobenem Fehler; jeder Bericht nennt, wie sich die Zahl der Tests ändert
- [ ] `docs/spec.md` aufteilen in `docs/spec/` (`index.md` mit Grundsätzen, Begriffen und Status je Bereich, je Bereich der geltende Vertrag; Abgelöstes streichen); dabei Status von Teil 4 und §3.2 (`auth_locks` ohne Live-Trigger) an den Code angleichen; Mission-Log und Briefings verweisen danach auf die Spec-Dateien

Entschieden:
- Tests sichern den Vertrag und behobene Fehler, nicht die Entstehungsgeschichte; dass etwas „längst funktioniert“, ist allein kein Grund zum Löschen
- Erfolg: Gesamtsuite grün, weniger Tests, Laufzeit nicht länger als heute
- Tests des Modul-Builders räumen wir erst nach der Entscheidung Modul-Builder auf

### Entscheidung Modul-Builder

Grundlage: `docs/analyse_modulbuilder.md`. Optionen: A einfrieren (Empfehlung), B zurückbauen, C weiterbauen wie geplant.

- [ ] Entscheidung durch Martin
  - Hängen daran: Release „Modul-Builder – Fixes & Verfeinerung“, die Backlog-Punkte „Verschachtelte Module“ und „Ausdruckssprache“, der Ort des Baustein-Imports (Release Dev & Prod) und P4 im Prüfplan

### Release Dev & Prod – Umgebungen und Updates

Vertrag: `docs/spec.md` Teil 7 (Migration `0003_packages`, Worker-Protokoll 3 mit optionalen Feldern); das Kern-Update weicht davon ab (siehe unten). Ersetzt die Backlog-Punkte „Rollout von Client-Versionen und Modulen“, „Ecosystem für Serverupdates“ und „Rollout von Code-Modulen“.

- [ ] Getrennte Umgebungen: `[instance] role = "dev" | "prod"` in der neuen, nicht versionierten `config/marathon.local.toml`; eigene Kennung je Installation; Dev deutlich als „Dev“ gekennzeichnet (Martin)
- [ ] Worker kennen ihren Server: Der Client merkt sich die Kennung seines Servers und arbeitet nie für einen anderen
- [ ] Dev arbeitet nur mit dem eingebauten Worker: kein Client-Download, Worker-Clients werden abgewiesen
- [ ] Bausteine als signierte Pakete aus Dev: in Prod einspielen, wirkt ohne Neustart und ohne neuen Client; Rückfall auf eine ältere Version (Martin)
  - Offen: Ort des Imports – im Modul-Builder (Wunsch Martin) oder unter Einstellungen → „Pakete“ (Spec)? Hängt an der Entscheidung Modul-Builder
- [ ] Worker-Client als Paket aus Dev: in Prod einspielen → Download und Auto-Update an alle Clients
- [ ] Kern als Update-Paket aus Dev (eigener Build): in Prod unter Einstellungen einspielen; ein Update-Helfer stoppt Server und Datenbank, installiert und startet alles neu; laufende Jobs auf den Workern bleiben ungestört (Martin)
  - Offen: Inhalt des Pakets – Code, gebaute Oberfläche, Migrationen, neue Python-Pakete? Prod lädt zur Laufzeit nichts aus dem Internet nach
  - Offen: Rückfall bei einem fehlgeschlagenen Update – Sicherung von Programmstand und Datenbank vor der Migration?
  - Offen: Ein Update dauert länger als ein `restart`. Bleiben laufende Jobs ungestört, wenn Server und Datenbank mehrere Minuten weg sind (heute: Ergebnis wird übernommen, wenn sich der Worker innerhalb von 30 s meldet)?
- [ ] Konsole: `help` / `--help` zeigt alle Eingaben (Martin)

Entschieden:
- Bausteine, Worker-Client und Kern kommen als Pakete aus Dev; der Kern über einen Update-Helfer mit Neustart (Martin, 03.12.2026; ersetzt „Kern per Git-Stand und `build.py`“)
- Prod läuft vorerst auf Windows; Linux-Betrieb und Pfadzuordnung später (Martin)
- Pakete sind mit dem Schlüssel des Dev-Servers signiert (Ed25519); Prod nimmt nur Pakete vertrauenswürdiger Schlüssel an; einspielen dürfen nur Admins
- Bausteine aus Paketen dürfen nur Python-Pakete nutzen, die Server und Client mitbringen; neue Abhängigkeiten = Kern-Update
- Standard ist `role = "dev"`; eine Prod-Installation setzt `role = "prod"` in `config/marathon.local.toml`

Prüfplan nach Umsetzung (geht in P1 auf):
- Beide Oberflächen zeigen ihre Rolle; ein Prod-Client, der per hosts-Eintrag auf Dev zeigt, meldet „Falscher Server – Client neu installieren“ und arbeitet nicht
- Baustein, Worker-Client und Kern-Update aus Dev in Prod einspielen, während ein Workflow mit langem Kopierjob läuft → der Job läuft durch, die Clients aktualisieren sich nach dem Ende ihrer Jobs

### Release Workflow-Steuerung – Pause, Stopp, Original-Ausgang

Ändert den Vertrag in `docs/spec.md` §2.4: Heute bricht „Pausieren“ laufende Jobs ab, und die Assets gehen zurück.

- [ ] Workflow „Pause“: Assets in den Modulen werden fertig verarbeitet, neue Assets kommen nicht in die Verarbeitung, Assets in den Wartelisten bleiben dort (Martin)
- [ ] Workflow „Stopp“: alle Prozesse werden sofort abgebrochen, alle Assets sind beendet, alle Warte-, Prozess- und Ergebnislisten werden geleert (Martin)
  - Offen: Welchen Status haben die beendeten Assets (*Fehlgeschlagen* oder neu *Abgebrochen*), und bleiben sie in der Asset-Liste sichtbar?
  - Offen: Betrifft „Ergebnislisten geleert“ auch erledigte Assets?
  - Offen: Wie werden die Assets dem Workflow neu zugeführt – erkennt der Watchfolder die Dateien erneut, oder braucht es „Assets hinzufügen“ (Backlog)?
- [ ] Stopp mit zweiter Bestätigung: Meldung, dass {n} Assets sofort abgebrochen werden und dem Workflow neu zugeführt werden müssen (Martin)
- [ ] Worker analog: „Stoppen“ (Drain) heißt künftig „Pause“, „Sofort-Aus“ heißt „Stopp“; das Verhalten bleibt (Martin)
- [ ] Steuerung im Workflow und bei den Workern: Starten und Pause sind ein Button mit wechselndem Symbol, Stopp bleibt ein eigener Button; das Stopp-Symbol sitzt mittig (heute bei „Sofort-Aus“ zu weit oben) (Martin)
- [ ] Feld „Wird sofort gestoppt“ oben in der Worker-Übersicht entfällt (Martin)
- [ ] Module, die neue Assets erzeugen (z. B. Kopieren), bekommen einen zweiten Ausgang „Original“ für das bisherige Asset; so entscheidet der Workflow, ob das Original oder die Kopie weiterläuft (Martin)
  - Vorschlag: Ist „Original“ nicht verbunden, endet das Original wie heute als *Erledigt*

Entschieden:
- Kein Datenmodell für Assets mit mehreren Dateien; stattdessen der Ausgang „Original“ (Martin)

### Release Bausteine für Stapelverarbeitung (Vorschlag aus der Analyse)

Voraussetzung für die Fachmodule (Transcode, QC, Restore, Searcher); gilt unabhängig von der Entscheidung Modul-Builder. Einordnung nach dieser Entscheidung.

- [ ] Module lesen und setzen Asset-Metadaten (vorhandene Spalte `assets.metadata`, kein neues Datenmodell)
- [ ] Weiche nach Metadaten (z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers)
- [ ] Baustein „Liste“ / „Suche“ für CSV- oder JSON-Listen mit Schlüssel: Ausgang ist die gefilterte Liste; eine Liste kann auch Ausgang sein, die Assets stehen dann darauf und werden gesammelt oder laufen als neuer Input in ein anderes Modul (Martin)
  - Offen: Abgrenzung zu „Sammeljobs“ und „Assets hinzufügen: Listenimport“ im Backlog
- [ ] Umbenennen nach Muster aus Metadaten (z. B. `{veritone_id}_{clip_id}_10Mbit.mp4`)

### Release Modul-Builder – Fixes & Verfeinerung

Vertrag: `docs/spec.md` Teil 4; hängt an der Entscheidung Modul-Builder (entfällt bei Einfrieren und Zurückbauen)

- [ ] Befunde aus Martins Prüfung (P4)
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
- [ ] Etwas unklar, was jetz die Staus bereit, online und verfügbar darstellen - lässt sich das reduzieren? Verfügbar stellen war als grünen Punkt dar statt "ja" (Martin)
- [ ] Client Installer mit Marathon-M als Icon - beachte alle Icon-Größen (16x16 bis 256x256 oder was auch immer der Standard ist) (Martin)
- [ ] Workereinstellungen UI überarbeiten und Rangfolge der Bedingungen klären (Martin)
  - [ ] Tray-Icon updated sich zu langsam
  - [ ] Starten, Pause und Stopp direkt über das Tray-Menü (Namen siehe Release Workflow-Steuerung)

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
- [ ] Sammeljobs (siehe Baustein „Liste“ im Release Bausteine für Stapelverarbeitung): Ein Modul sammelt mehrere Assets nach einer Regel (z. B. gleicher Schlüssel) und veröffentlicht einen Job; Teilergebnisse je Asset
- [ ] Synthetisches Testprogramm für den Server: Martin beendet parallel von Hand den Worker, um das Verhalten zu prüfen (Martin; ergänzt P1)

### Module

- [ ] Modulpanel mit ausklappbaren Kategorien zur Sortierung
- [ ] Watchfolder: ersetzte Datei – altes Asset beenden („Quelldatei kann nicht mehr zugeordnet werden“), neues Asset mit Hinweis auf die verlorene Vorgängerdatei
  - Offen: Welcher Status ist „beendet“ – Erledigt oder Fehlgeschlagen?
- [ ] Arbeitsordner je Job & Cleanup-Modul: Marschrichtung ein flacher Arbeitsordner je Job, den ein Cleanup-Modul am Ende löscht
- Geplante Module:
  - [ ] Transcode (`Transcoder`; Wahl von GPU oder CPU je Worker regelt das Modul; erstes Modul mit Zusatzprogramm: dabei Abgleich der Zusatzprogramme auf einem echten Client und `job.tool("<name>")` prüfen)
  - [ ] QC (`AQC`)
  - [ ] Searcher (`ES-Search`)
  - [ ] Restore (`ES-ARK-API`)
  - [ ] Mailversand
  - [ ] Report erstellen
  - [ ] API / Fachbibliotheken (`TOOLBOX`, EditShare, Veritone, ARK, awork) → später
  - [ ] Umbenennen: weitere Methoden (nach Muster aus Metadaten: Release Bausteine für Stapelverarbeitung)
  - [ ] Prioliste: Metadaten je Eintrag bearbeiten, Verarbeitung nach Prio
  - [ ] Rechenintensive Module (Transcode, QC …) beim Einbau für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl vorsehen
- [ ] Presets ausbauen (mit Transcode): bestehende verändern, Bezug zum Baustein; ein Modul, das mit Preset arbeitet, bietet in den Moduleinstellungen „als Preset speichern“ (neues Preset, bestehendes überschreiben); Gerüst: `docs/spec.md` Teil 6 (Martin)
- [ ] Modul-Builder: Verschachtelte Module (Modul aus Modulen) – hängt an der Entscheidung Modul-Builder
- [ ] Modul-Builder (hängt an der Entscheidung): Begrenzte Ausdruckssprache für kleine Logik (Bedingungen, Namensmuster, Metadaten) ohne Datei-, Netz- oder Importzugriff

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
