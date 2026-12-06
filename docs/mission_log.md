# Mission-Log Marathon 2.0

Laufendes Protokoll: Hier planen wir die Releases und halten fest, was Martin prüft.

- Ein Release ist ein kleiner, lauffähiger Schritt.
- `[ ]` offen. Umgesetzte Punkte werden gestrichen, nicht abgehakt; die Historie liegt in Git.
- Architektur & Vertrag: `docs/spec/` (Einstieg `docs/spec/index.md`); Hinweise für Co-Agenten: `AGENTS.md`
- Abgleich mit dem Code: Stand Server-Backup Teil 1 (Backup-Datei, Einspielen, Dateiserver, Datenbank-Export), 06.12.2026

---

## Fahrplan

1. **Server-Backup & Datei-/Ordner-Dialog**
2. **Lokale Watchfolder & Rechnerwechsel** (zuerst „Dieser Rechner“ im Dialog)
3. **Workflow-Steuerung – Pause, Stopp, Original-Ausgang**
4. **Marathon-Nachbau:** Bausteine für Stapelverarbeitung → Transcode → QC → EditShare & Veritone → Restore (ARK)
5. Danach die übrigen Releases unter „Geplant“ in ihrer Reihenfolge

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
- [ ] **P7 Backup komplett einmal durchspielen** – *Muss vor dem Prod-Betrieb, nach dem Release Server-Backup* (Martin)
  - Prod mit festem Dienstnamen, mindestens einem Worker-Client und einem Workflow mit Assets. Backup anlegen, Prod-Rechner abschalten, einen neuen Rechner mit dem Prod-Installer einrichten, den Dienstnamen auf ihn umstellen, das Backup einspielen.
  - Erwartet: Workflows, Assets, Zustände, Nutzer und Einstellungen sind da, der Mailversand funktioniert, der Worker-Client arbeitet ohne Neuinstallation weiter.
  - Worauf achten: Sind Fragen und Meldungen beim Sichern und Einspielen verständlich?
- [ ] **P8 Klären: Wie finden die Worker-Clients den neuen Server?** – *vor P7* (Martin)
  - Frage: Wie finden die Worker einen Server, der umzieht oder nach einem Ausfall neu aufgesetzt wird?
  - Stand heute: fester Dienstname in `public_url`, den die IT auf den neuen Rechner zeigen lässt; Stammzertifikat und Worker-Anmeldungen kommen mit dem Backup zurück (`docs/spec/backup.md`). Ein Weg ohne festen Dienstnamen ist nicht vorgesehen.
- [ ] **P9 Klären: Backup (`.mbak`) und Datenbank-Export (ZIP)** – *Kann, jederzeit* (Martin)
  - Frage: Das Backup ist eine `.mbak`, der Datenbank-Export ein ZIP – wie hängt das zusammen?
  - Stand heute: Die `.mbak` ist das ganze Backup, mit dem Backup-Passwort verschlüsselt; entschlüsselt ist sie ein ZIP mit Manifest, Einstellungsdateien und `db.dump`. `db.dump` ist der Datenbank-Export, ein unverschlüsseltes ZIP. Allein nutzt Marathon den Export nur lokal: für die Sicherung vor einem Update und vor dem Einspielen.
- [ ] **P2 Freigaben & Besitz aus Sicht einer zweiten Person** – *Kann, jederzeit*
  - Test-Dummy (`test-dummy-code`) im privaten Browserfenster. Teile als Admin einen Workflow in verschiedenen Stufen und sieh Dir an, was der Test-Dummy sieht: Workflows, Palette, Asset-Detail, Bearbeitungssperre, Besitzer; unter „Presets“ sieht er nur seine eigenen.
  - Worauf achten: Ist der Teilen-Dialog verständlich? Sind die Sperrhinweise klar?
- [ ] **P3 Presets-Seite** – *Kann, jederzeit*
  - Seitenleiste → „Presets“ (unter „Workflows“): Liste, „Neues Preset“.
  - Worauf achten: Passt die Seite in Aufbau und Wortwahl zur Seite „Workflows“?

---

## Geplant

Reihenfolge = Umsetzungsreihenfolge. `Offen:` klären wir je Release Punkt für Punkt, bevor der Punkt umgesetzt wird; `Vorschlag:` ist eine Empfehlung, keine Entscheidung. Wo die Spec (`docs/spec/`) und ein offener Punkt sich widersprechen, gilt bis zur Klärung der offene Punkt.

### Nächster Release: Server-Backup & Datei-/Ordner-Dialog

Ziel: Fällt der Rechner von Marathon aus, richtet Martin einen neuen Rechner mit dem Installer ein, spielt das letzte Backup ein und arbeitet mit allen Workflows, Zuständen, Assets, Einstellungen und Worker-Clients weiter. Vertrag: `docs/spec/backup.md`, `docs/spec/file-dialog.md`.

#### Backup

- [ ] Einstellungen → Abschnitt „Backup“ (nur Admins): Backup-Ordner (Textfeld und „Durchsuchen …“), Zeitplan „alle {x} {Einheit} ab {Start}“ wie die Zeitsteuerung der Workflows, „Aufbewahren“, Backup-Passwort, „Jetzt sichern“ (Martin)
- [ ] Ohne Backup-Ordner werden keine Backups angelegt, auch keine manuellen (Martin)
- [ ] Immer sichtbar: Auto-Backup aktiv oder aus (mit Grund), letzte Ausführung mit Ergebnis, nächste Ausführung (Martin)
- [ ] Eine Datei je Backup, im laufenden Betrieb ohne Stopp: Datenbank-Export, Einstellungen als eigener Teil, Manifest mit Version, Schema-Stand, Rolle und Zeitpunkt
  - Einstellungen: Tabelle `settings`, `config/marathon.local.toml`, `.data/smtp.pass`, `.cert/caddy` (Stammzertifikat und Schlüssel), `.data/client`; nur Dev: `.data/signing` und `[prod_client] root_ca_file`
  - Daten: alle übrigen Tabellen; Nutzer und Worker-Anmeldungen gehören zu den Daten (Besitz und Freigaben verweisen darauf)
  - Nicht enthalten: Programmstand, Mediendateien auf den Freigaben, Logdateien
  - Entschieden: Datenbank-Export und -Import über die normale Datenbankverbindung, ohne PostgreSQL-Programme (die mitgelieferte Datenbank enthält keine); gilt auch für die Sicherung vor Updates (Martin)
- [ ] Alle Passwörter und Schlüssel für den Betrieb kommen mit dem Backup zurück; die ganze Datei ist mit dem Backup-Passwort verschlüsselt, das außerhalb in einem Tresor liegt (Martin)
- [ ] Backup-Passwort jederzeit neu eingeben; der Server speichert es lokal für die Auto-Backups; ein neues Passwort gilt für künftige Backups (Martin)
- [ ] „Aufbewahren“: Standard 14 automatische Backups, ältere automatische werden gelöscht, manuelle nie
- [ ] Einspielen: Datei im Dialog wählen (Datei-Modus, Start im Backup-Ordner), Passwort mit der Frage, ob es für künftige Backups gelten soll, Auswahl „Einstellungen“ und/oder „Daten“ (beide an), Bestätigung; Marathon startet neu und spielt ein wie beim Update; vorher lokale Sicherung des aktuellen Stands, bei Fehler Rückfall (Martin)
  - Nur Backups derselben Rolle; nur in dieselbe oder eine neuere Version, sonst Hinweis „zuerst Update einspielen“
- [ ] Worker-Clients wechseln ohne Neuinstallation auf den neuen Server; Maßstab 5.000 Clients (Martin)
  - Entschieden: fester Dienstname für Prod (Beispiel `marathon.filma.de`; der endgültige Name wird bei der Einrichtung von Prod eingetragen und danach nicht mehr geändert), intern auf die richtige IP verwiesen; mit Stammzertifikat und Worker-Anmeldungen aus dem Backup verbinden sich die Clients von selbst wieder (Martin)
- [ ] Heute mitgelieferter Proxy (Caddy), später der Proxy der Firma – beides ohne Neuausrollen der Clients: Der Client vertraut zusätzlich dem Zertifikatsspeicher von Windows (heute nur dem eingebauten Stammzertifikat); das Client-Update dafür kommt automatisch mit dem nächsten Update-Paket, vor dem Wechsel des Proxys (Martin)

#### Datei- und Ordner-Dialog

- [ ] Ein einheitlicher Dialog (`mode: "folder" | "file"`, `accept_extensions`) für das Backup und alle Module mit Datei- oder Ordnerauswahl; ohne Favoritenspalte; Dateien im Ordner-Modus sichtbar, gedimmt
- [ ] Rückgabe nur `path`; der Rechner kommt später als zusätzliches Feld (Martin)
- [ ] Linke Seitenleiste wie unter Windows, keine Umschalter für Quellen (Martin): Einträge unter „Server“ sind Dateiserver mit Name und Adresse, Startwerte in der TOML, Pflege in den Einstellungen; eine Liste statt `folder_dialog.server_address`, der bisherige Eintrag wird übernommen; angezeigt wird nur der Name, Tooltips neutral
- [ ] Laufwerke des Marathon-Servers sind nie zu sehen, auch nicht für Admins (Martin)
- [ ] Freigaben lassen sich nur auf einem Windows-Server auflisten; Linux-Prod zeigt einen Hinweis, der Backup-Ordner wird dort als eingehängter Pfad eingetragen
- [ ] `GET /api/v1/fs/entries` ersetzt `GET /api/v1/fs/dirs`; kein Alias, alle Aufrufer werden umgestellt
- [ ] Kopfzeile wie im Windows Explorer: Zurück, Vor, Nach oben, Aktualisieren, anklickbare Pfadleiste mit Editiermodus und Vorschlägen (`↓`/`↑` wählen, `Tab` ergänzen, `Enter` betreten), Filterfeld (Teilstring, Endungen wie `.mp4`, Wildcards)
- [ ] Ansichten „Liste“ und „Details“ (Name, Änderungsdatum, Typ, Größe; Ordner zuerst) mit Icons aus `lucide-react`
- [ ] Große Ordner: bis 10.000 Einträge mit Hinweis bei Kappung, Virtualisierung mit `@tanstack/react-virtual` (Martin)
- Entschieden: Lokale Laufwerke („Dieser Rechner“) – Marathon fragt den Client auf dem Rechner des Nutzers – kommen direkt nach diesem Release mit dem Release Lokale Watchfolder (Martin)

### Release Lokale Watchfolder & Rechnerwechsel

Vertrag: `docs/spec/local-watchfolder.md`, `docs/spec/file-dialog.md` (Quelle `Dieser Rechner`); offene Punkte unten gehen vor

#### Rechner-Erkennung im Browser

- [ ] Lokale Rechner-Erkennung im Browser über einen Loopback-only-Endpunkt (`127.0.0.1`) mit strenger `Origin`-Prüfung und kurzlebigem Anwesenheits-Ticket (`presence_token`, plus Tray-Fallback-Link), damit Marathon weiß, an welchem Rechner der Nutzer gerade sitzt – ohne User↔Worker-Bindung und ohne Zugriff auf fremde Rechner übers Netz; setzt Release HTTPS voraus
  - Offen: Browser fragen beim ersten Zugriff auf `127.0.0.1` um Erlaubnis („Loopback-Netzwerk“); die Abfrage darf nur nach einem Klick starten. Wo in der Oberfläche löst der Nutzer sie aus, und was zeigt Marathon bei verweigerter Erlaubnis? Vorschlag: Klick auf „Dieser Rechner“ im Dialog löst sie aus; bei Ablehnung „Dein Browser erlaubt keinen Zugriff auf diesen Rechner“ mit Weg zur Browser-Einstellung und dem Tray-Link als Ausweg
  - Offen: Der veraltete Header `Access-Control-Allow-Private-Network` aus der Spec entfällt. Vorschlag: streichen, nur `Access-Control-Allow-Origin` und `targetAddressSpace: "loopback"` im Browser
  - Offen: Tray-Fallback-Link: Wie wird das Cookie `marathon_local_worker` geprüft (eigener Token-Zweck, Tabelle) und wie lange gilt es? Vorschlag: Tray-Menü „Mit diesem Browser verbinden“ öffnet einen Einmal-Link (60 s, neuer Zweck `local_link` in `worker_ephemeral_tokens`); das Cookie gilt `control_session_hours` und nur für diesen Worker
  - Offen: Hauptweg Loopback und Tray-Link als Rückfall – oder beide gleichwertig? Vorschlag: Loopback als Hauptweg, Tray-Link als Rückfall
- [ ] Anfragen an Worker (Ordnerauflistung, Pfadprüfung) laufen über den ausgehenden Long-Poll des Workers und werden in der Datenbank gehalten, nicht im Server-Speicher
  - Offen: Tabelle für diese Anfragen fehlt in Migration `0010` (Aufbau, Zeitlimit, Aufräumen). Vorschlag: neue Migration mit `worker_fs_requests` (`id`, `worker_id`, `path`, `include_files`, `created_at`, `expires_at`, `result` JSONB, `error`); Zeitlimit 10 s; Anfragen älter als 1 Minute entfernt die Engine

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
  - Offen: Verhalten, wenn der Worker gerade nicht antwortet (Zeitlimit 10 s, Meldungstext). Vorschlag: „Dieser Rechner antwortet nicht – läuft der Marathon-Client?“ mit „Erneut versuchen“

### Release Workflow-Steuerung – Pause, Stopp, Original-Ausgang

Ändert den Vertrag in `docs/spec/engine.md` (Zustände) und `docs/spec/workflows.md` (Workflowzustand): Heute bricht „Pausieren“ laufende Jobs ab, und die Assets gehen zurück.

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

### Marathon-Nachbau – fehlende Module

Ziel: Der Ablauf des alten Marathon (`PROGRESS-MAM/Marathon`) läuft als ein Workflow in Marathon 2.0. Grundlage: README des alten Marathon. Vorhanden sind Watchfolder, Kopieren (mit Prüfsumme), Verschieben, Umbenennen, Warten und Prioliste. Die fehlenden Module stehen in den folgenden Releases.

| Schritt im alten Marathon | Modul in Marathon 2.0 | Stand | Release |
|---|---|---|---|
| `update-index`: Suche EditShare ∩ Veritone, neue Clips aufnehmen | Quelle „EditShare-Suche“ | fehlt | EditShare & Veritone |
| FFE-Abgleich setzt `ffe_tafel` | Liste (Abgleich) | fehlt | Bausteine |
| `ingest-master`, `ingest-proxy` über die DEFA-ID | Datei finden nach Muster | fehlt | Bausteine |
| Clip ohne Veritone-ID wartet vor dem Transcode | Weiche nach Metadaten, Warten | Weiche fehlt | Bausteine |
| Prioliste je Stufe nach Kollektion | Prioliste nach Metadaten | Erweiterung | Bausteine |
| Restore-Sammeljob nach Hauptband | Restore (ARK) | fehlt | Restore (ARK) |
| Transcode mit Proxy-Name, FFE-Tafel, neuem Master | Transcode mit Preset | fehlt | Transcode |
| Neuer Master nach `master_dir` oder in die Prüfungsablage | Verschieben mit Zielordner nach Muster | Erweiterung | Bausteine |
| QC des Proxys | QC mit Prüfplan als Preset | fehlt | QC |
| Proxy in den Zielordner der Kollektion ausliefern | Verschieben mit Zielordner nach Muster | Erweiterung | Bausteine |
| Restore-Master nach der Auslieferung löschen | Löschen | fehlt | Bausteine |
| EditShare-Feld `39d 10 Mbit Proxy Path` setzen | EditShare-Feld setzen | fehlt | EditShare & Veritone |
| `send-to-ftp`: letzte Prüfung in EditShare und Veritone | Letzte Prüfung | fehlt | EditShare & Veritone |
| FTP-Worker: Tonprüfung | QC mit Prüfplan „Ton“ | fehlt | QC |
| Kopie nach `ftp_dir`, Größe prüfen | Kopieren | vorhanden | – |
| Proxy im Zielordner umbenennen in `<Identifier>__<Titel>.mp4` | Umbenennen nach Muster | Erweiterung | Bausteine |

- Ohne eigenes Modul: `retry-<stufe>` → „Assets erneut verarbeiten“; Test-Modus → eigener Workflow mit Testliste; `delete-folder` → Backlog „Arbeitsordner je Job & Cleanup-Modul“
- [ ] Berichte wie im alten Marathon: Tagesbericht (Zahlen je Stufe und Kollektion, FTP), Detailbericht je Stufe mit den Fehlern je Asset und den häufigsten QC-Kriterien, Fehlerlisten von Suche, Abgleich und Ingest
  - Offen: Ausbau der Seite „Reports“ oder ein Baustein „Bericht“ (Datei, Mail)?
- [ ] Abnahme: Der Workflow „Marathon“ läuft in Dev mit allen Schritten der Tabelle
  - Offen: Laufenden Bestand aus dem alten Marathon übernehmen (Stufe, Historie, Ingest-Einträge) oder mit einer neuen Suche starten?

### Release Bausteine für Stapelverarbeitung

Generische Bausteine und Kern-Voraussetzungen für den Marathon-Nachbau; Voraussetzung für die Fachmodule.

- [ ] Module lesen und setzen Asset-Metadaten (vorhandene Spalte `assets.metadata`, kein neues Datenmodell)
- [ ] Metadaten setzen: feste Werte oder Muster aus anderen Metadaten
- [ ] Weiche nach Metadaten (z. B. `ffe_tafel`, Kollektion, Präfix des Identifiers, Veritone-ID vorhanden)
- [ ] Baustein „Liste“ / „Suche“ für CSV- oder JSON-Listen mit Schlüssel: Ausgang ist die gefilterte Liste; eine Liste kann auch Ausgang sein, die Assets stehen dann darauf und werden gesammelt oder laufen als neuer Input in ein anderes Modul (Martin)
  - Für den Nachbau: FFE-Liste (genau ein Treffer über `defa_id` und Titel setzt `ffe_tafel`, mehrere Treffer → Fehlerliste), Zielordner je Kollektion, Testliste als Quelle
  - Offen: Abgrenzung zu den Sammeljobs (Release Restore) und zu „Assets hinzufügen: Listenimport“ im Backlog
- [ ] Datei finden nach Muster: sucht in einem Ordner die Datei zu einem Asset (z. B. `{identifier}__*`, ohne Groß-/Kleinschreibung) und macht sie zur Datei des Assets; Ausgänge „Gefunden“, „Nicht gefunden“, „Mehrdeutig“ (ersetzt `ingest-master` und `ingest-proxy`)
  - Offen: prüft automatisch an seiner Stelle im Workflow (Vorschlag) oder nur auf Befehl wie heute?
- [ ] Muster aus Metadaten für Namen und Zielordner in Umbenennen, Kopieren und Verschieben (z. B. `{veritone_id}_{clip_id}_10Mbit.mp4`, `{identifier}__{title}.mp4`, Zielordner je Kollektion, Prüfungsablage `manuelle Überprüfung/<Clipname>/alt` und `…/neu`); unzulässige Zeichen `<>:"/\|?*` werden `_`
- [ ] Löschen: Datei des Assets oder ein Pfad aus den Metadaten (z. B. Restore-Master nach der Auslieferung)
  - Vorschlag: löscht nur unterhalb eines eingestellten Ordners (alt: Ingest-Master werden nie gelöscht)
- [ ] Prioliste: Reihenfolge je Modul nach Metadatum (z. B. Kollektion; ersetzt `res/priority.txt`), Metadaten je Eintrag bearbeiten

### Release Transcode

Quelle: `PROGRESS-MAM/Transcoder`; Ergebnisregeln aus der README des alten Marathon („Worker-Ergebnis und Auslieferung“).

- [ ] Baustein „Transcode“ mit Preset (z. B. „Proxy 10 Mbit“); Ausgänge „Erfolg“, „Abgelehnt“ (z. B. nicht kompatibler Master, unsichere Analyse; kein weiterer Versuch) und „Fehler“
  - Offen: „Abgelehnt“ ohne Verbindung. Vorschlag: Das Asset endet als *Fehlgeschlagen* mit Grund; „Assets erneut verarbeiten“ ersetzt `retry-transcode`
- [ ] Liest aus den Metadaten `ffe_tafel` (FFE-Tafel bzw. Referenzclips) und „Stille erwartet“ (Kollektion und Präfix des Identifiers); Name des Proxys nach Muster
  - Offen: Ablage der Referenzdateien (Tafel-PNG, FFE-Clips) – Pfad im Preset?
- [ ] Neuer Master (repariert oder mit FFE-Tafel), falls der Transcode einen erzeugt
  - Offen: eigenes Asset über einen Ausgang „Neuer Master“ oder Pfad in den Metadaten?
- [ ] Presets ausbauen: bestehende verändern, Bezug zum Baustein; ein Modul, das mit Preset arbeitet, bietet in den Moduleinstellungen „als Preset speichern“ (neues Preset, bestehendes überschreiben); Gerüst: `docs/spec/presets.md` (Martin)
- [ ] Erstes Modul mit Zusatzprogramm: Abgleich der Zusatzprogramme auf einem echten Client und `job.tool("<name>")` prüfen; GPU oder CPU je Worker regelt das Modul; für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl

### Release QC

Quelle: `PROGRESS-MAM/AQC`.

- [ ] Baustein „QC“ mit Prüfplan als Preset (Prüftools wie `stream_specs`, `digital_silence`, `reference_frame`, `audible_sound`, `sound_quality`); Ausgänge „Bestanden“, „Nicht bestanden“ und „Fehler“; „Nicht bestanden“ ohne Verbindung wie „Abgelehnt“ beim Transcode
- [ ] Mit `ffe_tafel` prüft QC gegen das Referenzbild der FFE-Tafel
- [ ] Prüfbericht je Asset (Soll und Ist je Abweichung) im Asset-Detail; Grundlage für den Detailbericht QC
- [ ] Prüfplan „Ton“ für die Prüfung vor dem FTP: beide Kanäle, keine Stille, kein Rauschen
- [ ] Für den Server-Worker über die Fähigkeiten-Rangliste als letzte Wahl

### Release EditShare & Veritone

Quellen: `PROGRESS-MAM/ES-Search`, `TOOLBOX`, altes Marathon (`core/search.py`, `veritone.py`, `index.py`, `ftpcheck.py`, `editshare.py`).

- [ ] Quelle „EditShare-Suche“: EditShare-Suche ∩ Veritone (Barcode = Identifier in derselben Kollektion); legt je Clip ein Asset mit Metadaten an (`clip_id`, Identifier, Titel, Kollektion, `veritone_id`, Masterdateien mit Hash, Größe und Bändern) und erkennt schon erfasste Clips an der `clip_id`
  - Offen: Wann sucht sie – nach Zeitplan, auf Knopfdruck oder beides (alt: nur `update-index` auf Befehl)?
  - Offen: Wiederholte Suche – fehlende Felder ergänzen, Abweichungen melden und nicht mehr gefundene Clips anhalten wie heute („Nicht mehr im Index“)?
  - Offen: Clips mit unvollständigen oder widersprüchlichen Metadaten – kein Asset und Eintrag in einer Fehlerliste wie heute?
- [ ] Letzte Prüfung: prüft je Asset neu in EditShare und Veritone (vor dem FTP); Ausgänge „Bestanden“, „Nicht bestanden“
- [ ] EditShare-Feld setzen: Feld und Wert nach Muster (z. B. `39d 10 Mbit Proxy Path` = UNC-Pfad des Proxys)
  - Vorschlag: Scheitert das Setzen, gilt die Versuchsregel, danach Ausgang „Fehler“ (alt: Wiederholung in jedem Zyklus, ab dem dritten im Bericht)
- [ ] Zugangsdaten für EditShare und Veritone (später ARK): nur in der Datenbank, Eingabe nur über die Oberfläche wie bei SMTP
  - Offen: Ort in den Einstellungen und Rechte (nur Admins?); Vorschlag: Der Worker erhält sie nur für seinen Job
- [ ] Fachbibliotheken (`TOOLBOX`, Anbindung EditShare, Veritone, ARK) kommen mit Kern und Worker-Client (Entscheidung Dev & Prod: neue Abhängigkeiten = Kern-Update)

### Release Restore (ARK)

Quellen: `PROGRESS-MAM/ES-Restore`, `ES-ARK-API`, altes Marathon (`core/restore.py`, README „Restore-Sammeljobs“).

- [ ] Sammeljobs im Kern: Ein Modul fasst wartende Assets nach einem Schlüssel zu einem Job zusammen; Ergebnisse je Asset schon während des Jobs (alt: Teilberichte)
- [ ] Baustein „Restore (ARK)“: Sammeljob nach Hauptband – große Jobs nach Prioliste, kleine Jobs bis zu einer Höchstzahl Clips, Hauptbänder laufender Jobs sind gesperrt; ein Versuch je Asset; vollständig, wenn jede Datei restauriert und so groß wie in EditShare ist
  - Offen: Bandauswahl im Baustein oder als Regel im Kern? Vorschlag: im Baustein; der Kern liefert die wartenden Assets mit Metadaten
  - Offen: Ein Clip hat mehrere Masterdateien (Video, Ton, Daten). Vorschlag: Datei des Assets ist nach dem Restore der Clip-Ordner
  - Offen: Höchstzahl gleichzeitiger Jobs je Modul (alt `[limits]`: große und kleine Restore-Jobs) – im Kern nötig, oder reicht die Zahl der Worker mit der Fähigkeit?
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
