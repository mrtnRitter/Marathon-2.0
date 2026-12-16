# Pfadzuordnung und Erreichbarkeit je Worker

Ein Worker bekommt nur Jobs und Watchfolder-Scans, deren Netzwerkpfade er erreicht. Linux-Worker sehen Freigaben unter eigenen Pfaden (z. B. `/mnt/freigabe` statt `\\server\freigabe`). Lokale Pfade und Sticky Locality ([local-watchfolder.md](local-watchfolder.md)) bleiben unverändert.

## Grundsätze

- In Datenbank, Modul-Einstellungen, Asset-Metadaten, `watch_files` und Oberfläche steht immer der UNC-Pfad `\\server\freigabe\…`. Der Server übersetzt nur am Rand des Worker-Protokolls, hin und zurück.
- Freigabe = die ersten zwei Bestandteile eines UNC-Pfads (`\\server\freigabe`); als Trenner gelten `\` und `/`. Der Vergleich erfolgt mit `casefold()` (`share_key`). Platzhalter (`{…}`) im Server- oder Freigabeteil werden nicht aufgelöst, sondern als Teil des Namens verglichen; eine Zuordnung greift nur, wenn sie denselben Text enthält.
- Plattform `Windows`: UNC-Pfade gehen unverändert hinaus und kommen unverändert zurück; Zuordnungen werden nicht verwendet. Jede andere Plattform, auch leer (alter Client), erreicht eine Freigabe nur mit Zuordnung.
- Keine Aufteilung großer Dateien als Nebenarbeit.

## Plattform

- `workers.platform TEXT NOT NULL DEFAULT ''` (ab `0009`). `POST /worker/register` erhält in Protokoll 3 das optionale Feld `platform` (Text, höchstens 32 Zeichen, Standard leer). Die Worker-Laufzeit sendet `platform.system()` (`Windows`, `Linux`, …), der Server-Worker ebenso.
- `register_worker` speichert den Wert beim Anlegen und bei jeder Anmeldung. Ändert er sich, löscht der Server die Erreichbarkeitsergebnisse und die offenen Erreichbarkeitsprüfungen dieses Workers.
- Die Worker-Liste (`GET /api/v1/workers`) liefert `platform` je Worker.

## Zuordnungen

- Tabelle `worker_path_mappings`: `worker_id FK workers ON DELETE CASCADE`, `share TEXT`, `share_key TEXT`, `local TEXT`, `position INTEGER`; PK `(worker_id, share_key)`.
- `GET /api/v1/workers/{worker_id}/path-mappings` (Admins) → `200 {"worker_id", "platform", "mappings": [{"share", "local"}]}` nach `position`.
- `PUT /api/v1/workers/{worker_id}/path-mappings` (Admins) mit `{"mappings": [{"share", "local"}]}` ersetzt alle Zuordnungen des Workers in einer Transaktion; Antwort wie `GET`.
  - Reihenfolge: `403` „Nur für Admins“, dann `422` (Eingabe), dann `404` „Worker nicht gefunden“, dann `409`.
  - `422` vor jeder Änderung, erste Verletzung in Listenreihenfolge: „Freigabe muss die Form \\server\freigabe haben: {share}“, „Pfad auf dem Worker muss absolut sein, z. B. /mnt/freigabe: {local}“, „Freigabe doppelt: {share}“, „Pfade auf dem Worker überschneiden sich: {local}“, „Höchstens 100 Zuordnungen“. Ein Eintrag hat genau die Schlüssel `share` und `local` (Texte), sonst „Ungültige Zuordnung“.
  - Normalisierung: Leerraum außen entfernt; `share` ohne abschließende Trenner, `/` wird zu `\`; `local` ohne abschließendes `/`. `share` muss genau `\\server\freigabe` sein. `local` beginnt mit `/`, ist nicht `/` und enthält kein `\`. Überschneidung heißt: gleicher Pfad oder einer liegt unter dem anderen (Vergleich je Pfadbestandteil, mit Groß-/Kleinschreibung).
  - `409` „Worker arbeitet noch – erst pausieren und laufende Jobs und Scans abwarten“, solange der Worker einen Job `assigned`, `running` oder `cancelling` oder eine Scan-Anfrage `pending` oder `running` hat. So gilt für jeden laufenden Vorgang genau eine Zuordnung.
  - Erfolg löscht die Erreichbarkeitsergebnisse und die offenen Erreichbarkeitsprüfungen dieses Workers.
- Oberfläche: Im Bearbeiten-Panel der Worker-Seite (Admins) zeigt ein Abschnitt „Pfadzuordnung“ die Plattform und, außer bei `Windows`, eine Liste „Freigabe“ → „Pfad auf dem Worker“ mit „Zuordnung hinzufügen“ und Entfernen je Zeile. Bei `Windows` steht dort nur „Windows-Worker erreichen Freigaben direkt“. Gespeichert wird mit dem Panel; Fehler des Servers erscheinen am Abschnitt.

## Übersetzung

`marathon/common/worker_paths.py` (reine Funktionen):

- `to_worker_path(path, platform, mappings) -> str | None`: Nicht-UNC-Pfade und Plattform `Windows` unverändert. Sonst Zuordnung über `share_key`: `local` + Rest mit `\` → `/`; ohne Zuordnung `None`.
- `from_worker_path(path, platform, mappings) -> str`: Plattform `Windows` unverändert. Sonst für die Zuordnung, deren `local` gleich dem Pfad ist oder ein Präfix bis zu einem `/`: `share` + Rest mit `/` → `\`; andere Pfade unverändert (lokal).

Stellen am Protokollrand:

| Richtung | Stelle | Felder |
|---|---|---|
| hinaus | `poll_commands` → `jobs[]` | `assets[].path`, `assets[].metadata.path` und `.source_path`; in `settings` jede Einstellung vom Typ `path` des Modultyps (`module_path_refs`). Für andere Plattformen als `Windows` wird ein Pfadobjekt zum Text mit dem Worker-Pfad. |
| hinaus | `poll_commands` → `scan[]` | `path` |
| hinaus | Erreichbarkeitsprüfung → `fs[]` | `path` |
| zurück | Asset- und Job-Ergebnis | `asset_path`, `spawned[].path` (vor jeder Auswertung) |
| zurück | Scan-Seiten | `files[].path` (vor `apply_scan_page`) |

Nicht übersetzbare Pfade (Linux ohne Zuordnung) gehen nie hinaus, weil die Zuteilung sie vorher ausschließt. Fehlertexte des Workers werden nicht übersetzt.

## Erreichbarkeit

- Tabelle `worker_share_reachability`: `worker_id FK workers ON DELETE CASCADE`, `share_key TEXT`, `reachable BOOLEAN`, `checked_at`, `expires_at`; PK `(worker_id, share_key)`. Ein Ergebnis gilt 300 s.
- Prüfung: Zeile in `worker_fs_requests` mit `purpose = 'share_check'`, `share_key`, `path` = Worker-Pfad der Freigabe (`\\server\freigabe` bzw. zugeordnetes `local`), `include_files = false`, Frist 10 s. Höchstens eine offene Prüfung je Worker und Freigabe. Der Poll liefert sie in `fs[]` mit zusätzlichem `"purpose": "share_check"`; Ordner-Anfragen der Oberfläche erhalten `"purpose": "listing"`.
- Worker: Bei `share_check` prüft er, ob der Ordner existiert und lesbar ist (UNC unter Windows, absoluter Pfad sonst), und antwortet über `POST /worker/fs-requests/{id}/result` mit `{"result": {"ok": true}}` oder `{"error": <art>}` (bisherige Fehlerarten). Alte Clients antworten mit einem Fehler; das gilt als nicht erreichbar.
- Server: Ein Ergebnis innerhalb der Frist ergibt `reachable = (error fehlt)`; `busy` ergibt kein Ergebnis. Die Prüfung wird danach gelöscht. Läuft die Frist ohne Ergebnis ab, schreibt der Engine-Takt `reachable = false` für 300 s und löscht die Prüfung. Ein verspätetes Ergebnis wird verworfen.
- Ein Worker erreicht eine Freigabe, wenn er sie übersetzen kann und ein gültiges Ergebnis `reachable = true` vorliegt. Kein gültiges Ergebnis und keine offene Prüfung: Der Engine-Takt legt eine Prüfung an.

## Zuteilung

- Benötigte Freigaben eines Assets an einem Worker-Modul: die des Asset-Dateipfads (`metadata.path`, sonst `source_path`) und die aller Netzwerkpfade in den Pfad-Einstellungen des Moduls.
- `assign_jobs`: Ein Kandidat (Status, Fähigkeit, Sticky Locality wie bisher) kommt nur infrage, wenn er alle benötigten Freigaben erreicht. Für Kandidaten ohne Ergebnis legt der Takt Prüfungen an, auch für gerade beschäftigte Worker. Gewählt wird der beste erreichende Kandidat nach Rang, Name und ID. Ein Asset tritt einem Sammeljob nur bei, wenn der gewählte Worker auch seine Freigaben erreicht.
- Erreicht kein Kandidat die Freigaben, wartet das Asset ohne Fehlschlag und ohne Versuch. Gilt das für alle Kandidaten endgültig (keine Prüfung offen oder ausstehend), schreibt das Modul `warn` „Kein Worker erreicht {share}“, aber nur, wenn die letzte Logzeile dieses Moduls nicht schon denselben Text hat. `{share}` ist die erste benötigte Freigabe, die kein Kandidat erreicht; gibt es keine solche, alle benötigten Freigaben mit „, “ verbunden. Ohne Kandidaten mit der Fähigkeit bleibt es beim bisherigen Warten ohne Meldung.
- Gemeinsame Hilfen in `marathon/server/engine/share_reach.py` (`load_reach_context`, `needed_shares`, `worker_reach`, `request_missing_checks`, `unreached_share`) nutzen Zuteilung und Scan-Wahl gleichermaßen; offene Prüfungen laufen im Engine-Schritt `share_checks` (`expire_share_checks`) vor den Watchfolder-Scans ab.
- Watchfolder mit Netzwerkpfad ([local-watchfolder.md](local-watchfolder.md)): geeignet ist nur ein Worker, der die Freigabe erreicht; bevorzugt `server-worker`, sonst nach Rang, Name und ID. Fehlende Ergebnisse lösen Prüfungen aus; der Scan wartet dann ohne Modulfehler bis zum nächsten Termin. Erreicht kein geeigneter Worker die Freigabe und ist keine Prüfung offen, wird „Kein Worker erreicht {share}“ zum Modulfehler.
- Der Engine-Takt wartet nie auf eine Prüfung; er liest Ergebnisse und legt Prüfungen an.

## Abnahmekriterien

- Linux-Worker mit Zuordnung `\\srv\media` → `/mnt/media` erhält `/mnt/media/in/a.mxf`; sein Ergebnis `/mnt/media/out/a.mxf` wird als `\\srv\media\out\a.mxf` gespeichert, das Asset bleibt ungebunden.
- Linux-Worker ohne Zuordnung erhält keinen Job mit `\\srv\media\…`; ein Windows-Worker, der die Freigabe erreicht, übernimmt ihn.
- Ohne Ergebnis wartet das Asset, bis die Prüfung antwortet; nach 10 s ohne Antwort gilt der Worker 300 s lang als nicht erreichend.
- Eine Änderung der Zuordnung verwirft die Ergebnisse dieses Workers; bei laufenden Jobs oder Scans wird sie mit `409` abgelehnt.

## Automatische Zuordnung (Linux-Server)

Release Dateiserver-Zugang & Feinschliff. Nur für den Worker `server-worker` mit Plattform `Linux` ([share-credentials.md](share-credentials.md), „Linux: Einhängen“).

- `auto_mappings(worker_id, platform) -> list[PathMapping]` in `marathon/common/worker_paths.py` liefert für diesen Worker `[PathMapping("*", "/mnt/marathon")]`, sonst `[]`. `worker_path_context` und `load_reach_context` (Erreichbarkeit, Zuteilung, Scan-Wahl) hängen sie an die gespeicherten Zuordnungen an. Sie steht nie in der Datenbank und erscheint nicht in `GET …/path-mappings`.
- `to_worker_path`: Zuerst gilt eine gespeicherte Zuordnung der Freigabe (Vergleich `share_key`); sonst mit Zuordnung `"*"`: `<local>/<server>/<freigabe>` + Rest mit `\` → `/` (Server und Freigabe in der Schreibweise des Pfads).
- `from_worker_path`: Zuerst gespeicherte Zuordnungen wie bisher; sonst mit Zuordnung `"*"` für Pfade `<local>/<server>/<freigabe>[/…]`: `\\<server>\<freigabe>` + Rest mit `/` → `\`. Pfade mit weniger Bestandteilen bleiben unverändert.
- Eine gespeicherte Zuordnung `share = "*"` ist weiter unzulässig („Freigabe muss die Form \\server\freigabe haben: *“).
- Abnahme: Der Linux-Server-Worker ohne gespeicherte Zuordnung erhält `/mnt/marathon/srv/media/in/a.mxf` für `\\srv\media\in\a.mxf`; sein Ergebnis `/mnt/marathon/srv/media/out/a.mxf` wird als `\\srv\media\out\a.mxf` gespeichert; eine gespeicherte Zuordnung `\\srv\media` → `/data/media` hat Vorrang.
