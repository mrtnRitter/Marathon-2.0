Umgesetzt – Release „Lokale Watchfolder & Rechnerwechsel“, 08.12.2026 (`0005_local_paths`); „Rechner im Browser erkennen“ und „Ordner auf Workern auflisten“ seit 07.12.2026 (`0003_local_worker`)

# Lokale Rechner und Watchfolder

Datei- und Ordnerauswahl siehe [file-dialog.md](file-dialog.md). Workflow-Freigaben stehen in [access.md](access.md).

## Rechner im Browser erkennen

Ziel: Marathon weiß, an welchem Rechner der Nutzer gerade sitzt, ohne Bindung zwischen Nutzer und Worker und ohne Zugriff auf fremde Rechner über das Netz. „Dieser Rechner“ geht nur, wo der Worker-Client installiert ist und läuft.

### Loopback-Bridge im Worker-Client

- Der Client stellt eine Bridge auf `127.0.0.1:47125` bereit (`local_bridge_port` in `marathon/common/local_bridge.py`; die Oberfläche verwendet denselben festen Wert). Sie bindet nur an `127.0.0.1`. Ist der Port belegt, schreibt der Client das ins Log und arbeitet als Worker normal weiter.
- `Origin` muss exakt dem Ursprung der `server_url` des Clients entsprechen (Schema, Host ohne Groß-/Kleinschreibung, Port; `https` ohne Port gilt als `443`). Abweichende oder fehlende Origins erhalten `403` ohne CORS-Header.
- Der `Host`-Header muss `127.0.0.1:47125` oder `localhost:47125` sein, sonst `403` (Schutz gegen DNS-Rebinding).
- Für gültige Origins: `Access-Control-Allow-Origin: <origin>`, `Vary: Origin`, `Cache-Control: no-store`. `OPTIONS /presence` antwortet `204` mit zusätzlich `Access-Control-Allow-Methods: GET`. Kein `Access-Control-Allow-Private-Network`.
- `GET /presence` liefert ausschließlich `{worker_id, presence_token}`; ohne gültigen Token `503` `{"detail": "Client noch nicht angemeldet"}` (mit CORS-Headern). Andere Pfade und Methoden `404`. Kein Worker-Token, keine Dateien.
- Presence-Token: `POST /api/v1/worker/presence-token` (Worker-Token) liefert `{presence_token, expires_at}`, gültig 300 s, gespeichert als Hash mit Zweck `presence`. Der Client holt nach der Anmeldung einen Token, erneuert ihn alle 240 s und nach einem Fehler nach 10 s; Beenden bricht das sofort ab.

### Erkennung im Browser

- Erstmals nur nach einem Klick auf „Dieser Rechner“ im Datei-Dialog: `fetch("http://127.0.0.1:47125/presence", {targetAddressSpace: "loopback", cache: "no-store"})` mit 3 s Zeitlimit. Dabei fragt der Browser um Erlaubnis.
- Automatisch (beim Laden der Oberfläche) nur, wenn `navigator.permissions.query({name: "loopback-network"})` `granted` liefert. Nie `local-network-access` abfragen. Ein Fehler der Abfrage gilt als `unknown`: kein automatischer Zugriff, nach dem Klick wie `prompt`.
- Danach `GET /api/v1/local-worker` mit `X-Marathon-Worker-Presence: <presence_token>`. Ohne Loopback-Token fragt die Oberfläche `GET /api/v1/local-worker` ohne Header (Tray-Cookie). Der Token wird nur im Speicher gehalten und vor Ablauf bzw. nach `404` neu von der Bridge geholt.
- `GET /api/v1/local-worker` (angemeldet): Nachweis ist ein gültiger Presence-Token im Header (Zweck `presence`, nicht abgelaufen), sonst das Cookie `marathon_local_worker` (Zweck `local_session`, nicht abgelaufen); der Header gilt vor dem Cookie. Antwort `{worker_id, worker_name, online, status, approved}`; ohne Nachweis oder bei gelöschtem Worker `404` „Kein Marathon-Client auf diesem Rechner erkannt“.

### Tray-Link als Rückfall

- Tray-Menü „Mit diesem Browser verbinden“: `POST /api/v1/worker/local-link` (Worker-Token) liefert `{url}` = `<public_url>/worker-presence?token=<einmal_token>`; einmalig, 60 s, Zweck `local_link`. Der Client öffnet die URL im Standardbrowser.
- Die Seite `/worker-presence` braucht keine Anmeldung und tauscht den Token per `POST /api/v1/local-worker/exchange` mit `{token}`; Vorabrufe verbrauchen ihn nicht. Erfolg: Cookie `marathon_local_worker` (`HttpOnly`, `Secure`, `SameSite=Lax`, Pfad `/`, gültig `worker_client.control_session_hours` Stunden), in der Datenbank als Hash mit Zweck `local_session` und nur für diesen Worker; die Seite zeigt „Dieser Browser ist jetzt mit {worker_name} verbunden.“ und „Zu Marathon“. Fehler `401` „Link ungültig oder abgelaufen. Bitte im Tray-Menü erneut „Mit diesem Browser verbinden“ wählen.“

### Meldungen

- Kein Client (Bridge nicht erreichbar, Erlaubnis nicht `denied`, kein Cookie): „Für „Dieser Rechner“ brauchst Du den Marathon-Client. Ist er installiert, starte ihn (Tray-Icon).“ mit „Client herunterladen“ (`/api/v1/client/download`) und „Erneut versuchen“.
- Erlaubnis `denied` und kein Cookie: „Dein Browser erlaubt keinen Zugriff auf diesen Rechner. Erlaube ihn in den Website-Einstellungen des Browsers oder wähle im Tray-Menü des Marathon-Clients „Mit diesem Browser verbinden“.“ mit „Erneut versuchen“.

## Ordner auf Workern auflisten

- `GET /api/v1/local-worker/entries?worker_id=<id>&path=<pfad>&include_files=true|false` (angemeldet, Standard `include_files=true`). Zugriff mit Nachweis (wie oben) für genau diese `worker_id` oder als Admin; sonst und für `server-worker` immer `403` „Kein Zugriff auf diesen Rechner“. Unbekannter Worker `404` „Rechner nicht gefunden“; nicht zugelassener Worker `403` „Dieser Worker wartet auf Freigabe durch einen Administrator“.
- `path` leer = Laufwerke; sonst `X:\…`. `/` wird zu `\`, abschließende `\` entfallen außer bei `X:\`. Andere Formen oder Abschnitte, die nach `rstrip(" .")` leer, `.` oder `..` sind: `422` „Nur Laufwerke dieses Rechners, z. B. D:\Ingest“.
- Der Server legt eine Zeile in `worker_fs_requests` an (`expires_at` = jetzt + 10 s) und wartet höchstens 10 s, Prüfung alle 0,2 s, abbrechbar bei Verbindungsende und Server-Shutdown. Danach löscht er die Zeile; ohne Ergebnis `504` „Dieser Rechner antwortet nicht – läuft der Marathon-Client?“.
- Antwort wie `GET /api/v1/fs/entries` (`path`, `parent`, `entries`, `total_count`, `truncated`) plus `worker_id`. `parent`: `null` für die Laufwerke, `""` für `X:\`, sonst der Elternordner (`X:\` für `X:\Ordner`). Laufwerke sind Ordner ohne Größe und Datum mit `name` `X:` und `path` `X:\`; ein gemapptes Laufwerk mit auflösbarem Freigabepfad hat zusätzlich `unc` (siehe „Lokale Pfade und Rechnerwechsel“). Einträge darunter `X:\Name` bzw. `X:\Ordner\Name`.
- Fehler des Workers: `not_found` → `404` „Ordner nicht gefunden: {path}“; `no_access` → `403` „Kein Zugriff auf {path}“; `unreadable` → `502` „Ordner nicht lesbar: {path}“, bei den Laufwerken „Laufwerke nicht lesbar“; `busy` → `504` wie beim Zeitlimit.
- `POST /worker/poll` liefert zusätzlich `fs: [{id, path, include_files}]` mit allen nicht abgeholten, nicht abgelaufenen Anfragen dieses Workers und setzt `picked_at`; der Schlüssel fehlt ohne Anfragen, eine nichtleere Liste löst eine sofortige Antwort aus. Protokoll bleibt 3; ältere Clients ignorieren `fs`, die Anfrage läuft dann ins Zeitlimit.
- Der Worker antwortet mit `POST /api/v1/worker/fs-requests/{id}/result` (Worker-Token) und `{result}` oder `{error}`. Unbekannte, fremde oder abgelaufene Anfragen: `404` „Anfrage unbekannt“; der Worker verwirft sein Ergebnis dann.
- Worker: höchstens 4 Auflistungen gleichzeitig, weitere sofort `busy`; Poll und Jobs warten nie auf eine Auflistung. Auflistung per `os.scandir` und `stat(follow_symlinks=False)`, nicht lesbare Einträge übersprungen, Ordner vor Dateien, sonst nach Namen ohne Groß-/Kleinschreibung, höchstens 10.000 Einträge, `total_count` zählt alle. Laufwerke per `os.listdrives()`, sonst `GetLogicalDriveStringsW`; `unc` per `WNetGetConnectionW`. Antwortet unabhängig vom Worker-Zustand (gestoppt, Drain, nicht verfügbar).
- Der Engine-Takt löscht Anfragen, deren `created_at` älter als 60 s ist.

## Lokale Pfade und Rechnerwechsel

### Pfadobjekt

Ein lokaler Pfad wird als strukturiertes Objekt gespeichert:

```json
{
  "location": "local",
  "worker_id": "wrk_01j…",
  "path": "D:\\Ingest"
}
```

`location` folgt aus dem Pfad: Beginnt er mit `\\`, gilt `network`, sonst `local` (`marathon/common/path_ref.py`, `ui/src/lib/path_ref.ts`). Netzwerkpfade wie `\\server\freigabe\…` haben `worker_id = null`. Ein lokaler Pfad ohne `worker_id` ist unvollständig; der Workflow lässt sich erst nach Wahl eines Rechners starten. In der Oberfläche erscheinen Netzwerkpfade normal; lokale Pfade zeigen einen live über die Worker-ID aufgelösten Chip `[<aktueller Worker-Name>] D:\Ingest`, der Umbenennungen übersteht.

Das Pfadmodell gilt für alle Pfade, die ein Worker liest oder schreibt: Watchfolder (`path`), Ziele von Kopieren und Verschieben (`target`) und alle künftigen Modulpfade (Einstellungen mit `type: "path"`). Backup-Ordner und Backup-Datei bleiben einfache Server-Pfade ([backup.md](backup.md)); das Update hat keinen Pfad. Bestehende Modulpfade stellt `0005_local_paths` einmalig um: `\\…` → `network`, alles andere → `local` ohne `worker_id`.

Alle lokalen Pfade eines Workflows gehören zu demselben Rechner. Abweichende `worker_id` ergeben beim Speichern `422` „Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen“. Der Start meldet den Konflikt wie andere ungültige Einstellungen: „Workflow kann nicht gestartet werden. Einstellungen prüfen: {Module}“.

Gemappte Laufwerke übersetzt der Worker-Client beim Auflisten der Laufwerke per `WNetGetConnectionW` in den Freigabepfad und liefert ihn als `unc` am Laufwerkseintrag. Der Dialog zeigt sie als `Z: (\\server\freigabe)`; ein darunter gewählter Pfad wird als `network` mit dem Freigabepfad gespeichert. Ein `\\…`-Pfad aus einer lokalen Quelle bleibt immer `network`. Nicht auflösbare Laufwerke und eingetippte `Z:\…`-Pfade bleiben `local`. Ob ein Worker die Freigabe erreicht, prüft der Server vor Jobs und Scans ([path-mapping.md](path-mapping.md)).

Ein lokaler Pfad bekommt seine `worker_id` nur über die Auswahl im Datei-Dialog (Quelle „Dieser Rechner“ oder für Admins ein Worker). Ein im Textfeld eingegebener oder geänderter lokaler Pfad (`X:\…`) wird ohne Rechner gespeichert und erscheint als `[Kein Rechner] C:\Assets`; ein Pfad lässt sich dort immer eingeben, auch ohne Client.

### Umstellen und Start an einem anderen Rechner

- Öffnet ein Nutzer mit `edit` einen Workflow mit lokalem Pfad an einem anderen oder ohne zugeordneten Rechner, erscheinen ein Banner im Workflow-Kopf und ein Hinweis direkt am lokalen Modul mit der Aktion „Auf diesen Rechner (Rechner 2) umstellen“. Bei ungespeicherten Änderungen im Editor ist die Aktion gesperrt („Erst speichern oder verwerfen“). Nach Erfolg meldet die Oberfläche „Workflow auf {worker_name} umgestellt“.
- Startet ein Nutzer einen gestoppten Workflow in der Workflow-Ansicht an einem anderen Rechner, fragt der Dialog „Auf welchem Rechner starten?“ mit „Auf diesem Rechner (Rechner 2) starten“, „Auf Rechner 1 starten“ und „Abbrechen“. „Auf diesem Rechner …“ stellt zuerst um und startet nur, wenn alle Pfadtests `ok` sind; sonst meldet die Oberfläche „Ordner fehlen auf {worker_name} – bitte prüfen“, und der Workflow bleibt gestoppt. Bis Graph und Rechner-Erkennung vorliegen, ist „Starten“ bei gestopptem Workflow gesperrt. Workflow-Liste und Dashboard starten ohne Dialog mit dem eingestellten Rechner.
- Umstellen geht nur bei gestopptem Workflow ohne Jobs in `assigned`, `running` oder `cancelling`; sonst `409` „Workflow erst stoppen und laufende Jobs abwarten“. Offene Assets hat der Stopp bereits auf „Abgebrochen“ gesetzt; das Umstellen selbst ändert keine Assets.

### `POST /api/v1/workflows/{id}/bind-local-worker`

Eingabe `{worker_id}`. Verlangt wird ein Presence-Nachweis für den Zielrechner (wie bei „Ordner auf Workern auflisten“) oder eine Admin-Rolle. Workflow und `edit`-Recht werden vor dem Ziel-Worker geprüft.

| Fall | Antwort |
|---|---|
| Workflow unbekannt | `404` „Workflow nicht gefunden“ |
| kein `edit`-Recht | `403` „Keine Berechtigung für diesen Workflow“ |
| `server-worker` oder ohne passenden Nachweis | `403` „Kein Zugriff auf diesen Rechner“ |
| Worker unbekannt | `404` „Rechner nicht gefunden“ |
| Worker nicht zugelassen | `403` „Dieser Worker wartet auf Freigabe durch einen Administrator“ |
| Workflow nicht gestoppt oder mit aktiven Jobs | `409` „Workflow erst stoppen und laufende Jobs abwarten“ |
| Bearbeitungssperre einer anderen Person | `409` „Wird gerade bearbeitet von {E-Mail}“ |
| keine lokalen Pfade | `422` „Workflow hat keine lokalen Pfade“ |

- Erfolg `200` mit `{graph, checks}`: Marathon speichert eine neue Graph-Version, in der jeder lokale Pfad `worker_id` = Ziel erhält; Netzwerkpfade bleiben unverändert. Die Workflow-Historie erhält „Auf Rechner {worker_name} umgestellt“. Die neue Zuordnung wird auch gespeichert, wenn Pfadtests scheitern.
- Pfadtest: je lokalem Pfad eine Ordner-Anfrage ohne Dateien an den Ziel-Worker wie bei „Ordner auf Workern auflisten“. Pfade werden dabei normalisiert (`D:/Good/` → `D:\Good`), gleiche Pfade nur einmal geprüft. Alle Tests teilen eine Frist von 10 s.
- `checks` enthält je lokalem Pfad `{module_id, key, path, status, message}` mit normalisiertem `path`: `ok` mit `message = null`, `missing` mit „Ordner nicht gefunden: {path}“ oder `error` mit der Meldung der Ordner-Anfrage, etwa „Dieser Rechner antwortet nicht – läuft der Marathon-Client?“ oder „Nur Laufwerke dieses Rechners, z. B. D:\Ingest“.
- Fehlende Ordner erscheinen am Modul mit der Meldung und direktem Zugang zum Datei- und Ordner-Dialog des Zielrechners.

## Watchfolder-Ausführung und Sticky Locality

`watchfolder` wird als Worker-Fähigkeit geführt, ohne Sonderrang. Bestehende Worker (einschließlich `server-worker`) und `[server_worker] skills` erhalten sie mit `0005_local_paths`; eine ausdrücklich gesetzte `[server_worker] skills`-Liste ohne `watchfolder` bleibt unverändert. Der Worker-Client meldet `watchfolder` immer in `capabilities`; neue Worker-Clients brauchen die Fähigkeit wie jede andere in ihren `skills`. Der bisherige Hintergrund-Thread (`watcher.py`) entfällt.

### Scan als Nebenanfrage

Der Scan ist kein Job, sondern eine Nebenanfrage wie „Ordner auf Workern auflisten“: Bei einem fälligen Scan erhält der zuständige Worker den Auftrag, den Ordner zu scannen, und liefert die Dateien in Seiten; der Server wertet jede Seite sofort aus (siehe „Scan in Seiten“). Poll und Jobs des Workers warten nie auf einen Scan.

- Engine-Takt (`run_watch_scans` in `engine/watch_scan.py`): zuerst laufende Scans auf Zeitlimit und Abbruchgründe prüfen, dann für fällige Watchfolder-Module Anfragen anlegen. Hat ein Modul noch eine Anfrage mit `scan_state` `pending` oder `running`, entsteht keine neue; ihr `next_scan_at` folgt dem neuen Fälligkeitstermin.
- Worker-Wahl: Geeignet ist ein Worker mit `status = 'ready'`, `online`, `approved`, `client_available` und `watchfolder` in `skills` und `capabilities`. Netzwerkpfade scannt ein geeigneter Worker, der die Freigabe erreicht ([path-mapping.md](path-mapping.md)): bevorzugt `server-worker`, sonst der beste nach Rang von `watchfolder` in `skills`, dann Name und ID. Der Worker erhält `path` übersetzt; Seitenpfade werden vor `apply_scan_page` zurückübersetzt. Lokale Pfade scannt ausschließlich der eingestellte `worker_id`.
- Ohne geeigneten Worker entsteht keine Anfrage; der Scan wartet bis zum nächsten Termin, und das Modul erhält den Grund als Fehler: „Kein Worker für den Watchfolder verfügbar“ bzw. „Kein Worker erreicht {share}“ (Netzwerkpfad; während einer offenen Erreichbarkeitsprüfung ohne Fehler) oder für lokale Pfade „Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen“, „Worker oder Pfad existiert nicht mehr“, „{Name} ist offline“, „{Name} wartet auf Freigabe durch einen Administrator“, „{Name} ist gestoppt“, „{Name} nimmt keine neuen Jobs an“, „{Name} wird gestoppt“, „{Name} ist nicht verfügbar“ oder „{Name} kann keine Watchfolder prüfen“.
- Anfrage: Zeile in `worker_scan_requests` mit `scan_state = 'pending'`, `next_seq = 0` und `expires_at` = jetzt + 60 s (Frist bis zur Abholung). `POST /worker/poll` liefert `scan: [{id, path, recursive, include, exclude, page_files, heartbeat_s}]` mit allen nicht abgeholten, nicht abgelaufenen Anfragen dieses Workers und setzt `picked_at` und `scan_state = 'running'`; `page_files` = `[engine] scan_page_files`, `heartbeat_s` = `[engine] scan_heartbeat_timeout_s` / 3 (abgerundet, mindestens 1). Ohne Anfragen fehlt der Schlüssel, eine nichtleere Liste löst eine sofortige Antwort aus. Protokoll bleibt 3.

### Scan in Seiten

Ein Scan hat keine Obergrenze für Dateien und kein Gesamtlimit für die Laufzeit; er läuft, bis er fertig ist. Es gibt keine stillen Limits.

- Worker: höchstens 2 Scans gleichzeitig; ein weiterer antwortet sofort mit dem Fehler „Ordner antwortet nicht: {path} (vorherige Prüfung läuft noch)“. Eine bereits laufende Anfrage wird nicht doppelt gestartet. Die Auflistung läuft Eintrag für Eintrag (`os.scandir`), ohne die ganze Liste im Speicher. Symbolische Links und Windows-Verzeichnisverbindungen (Junctions) werden übersprungen, Dateien wie Ordner. Nicht lesbare Unterordner und Einträge werden übersprungen; ist der Wurzelordner nicht lesbar, sendet der Worker `{error}` mit den bisherigen Meldungen („Ordner nicht gefunden: {path}“ usw.).
- Seiten: Sobald `page_files` Dateien gesammelt sind, sendet der Worker `POST /api/v1/worker/scan-requests/{id}/pages` (Worker-Token) mit `{seq, files: [{path, size, mtime_ns}], done: false}`; `seq` beginnt bei 0 und steigt um 1. Am Ende folgt eine Seite mit `done: true` und den restlichen Dateien (auch leer). Die Auflistung ruht, bis die Seite bestätigt ist.
- Lebenszeichen: Liegt die letzte bestätigte Seite oder das letzte Lebenszeichen `heartbeat_s` Sekunden zurück, sendet der Worker `POST /api/v1/worker/scan-requests/{id}/heartbeat` (Worker-Token, leerer Body); das gilt auch, während er auf die Bestätigung einer Seite wartet. Scheitert ein Lebenszeichen am Netz, folgt der nächste Versuch nach höchstens 5 s.
- Wiederholung: Scheitert eine Seite am Netz (keine Antwort, Zeitlimit 30 s, Status 5xx), sendet der Worker dieselbe Seite mit derselben `seq` erneut nach 1, 2, 5 und 10 s, danach alle 10 s, bis sie bestätigt ist, der Server mit `404` oder `409` antwortet oder ein Stopp kommt. Bei `404` oder `409` endet der Scan auf dem Worker sofort, ohne weitere Sendung; andere Status beenden ihn ebenso, mit einer Warnung im Worker-Log. Eine Wiederholung der Schlussseite nach dem Abschluss erhält `404`, weil die Anfrage schon gelöscht ist; die Seite ist dann bereits übernommen.
- Stopp: Das Beenden des Worker-Clients beendet Auflistung, Senden und Warten sofort; danach wird nichts mehr gesendet, ein bereits laufendes Senden darf noch ankommen. Einen Stopp über den Server (Worker `stopping` oder `stopped`) bricht der Engine-Takt ab (siehe unten); der Worker endet dann mit der nächsten Antwort `409`.
- Annahme einer Seite (Server, eine Transaktion; Antwort erst nach dem Commit):
  - unbekannte oder fremde Anfrage `404` „Anfrage unbekannt“; `scan_state` `completed` oder `aborted` `409` „Scan nicht mehr aktiv“; ungültige Daten (`seq` keine ganze Zahl ≥ 0, mehr als `page_files` Dateien, Datei ohne Text-`path` mit 1–4096 Zeichen oder mit `size`/`mtime_ns` keine ganze Zahl ≥ 0, `done` kein bool) `422` „Ungültiges Anfrageergebnis“
  - `seq` < `next_seq`: schon übernommen, `200` `{"ok": true}` ohne erneute Übernahme
  - `seq` > `next_seq`: Lücke; der Scan bricht ab (siehe Abbruch, Grund „Seitenfolge unvollständig“), Antwort `409` „Scan abgebrochen: Seitenfolge unvollständig“
  - `seq` = `next_seq`: Ist der Workflow nicht mehr aktiv, wird die Anfrage ohne Auswertung gelöscht, Antwort `409` „Scan nicht mehr aktiv“. Sonst gleicht der Server die Seite mit `watch_files` ab (`apply_scan_page`): jede Datei der Seite erhält `last_scan_no` = `scan_no` der Anfrage; stabile Dateien werden sofort Assets wie bisher, `watch_modules.run_new_count` zählt sie mit. Danach `next_seq` + 1, `last_heartbeat_at` = jetzt, Antwort `200` `{"ok": true}`.
  - Mit `done: true` schließt der Server den Scan in derselben Transaktion ab (`finish_scan`): Als verschwunden gelten nur Dateien des Moduls, deren `last_scan_no` nicht der `scan_no` dieses Laufs entspricht (bisherige Regeln zu `missing_since`); `last_new_count` = `run_new_count`, `run_new_count` = 0, `last_scan_at` = jetzt; hatte das Modul einen Fehler, schreibt er „Ordner wieder erreichbar: {path}“. Die Anfrage wird gelöscht.
- Fehler des Workers: `POST .../pages` mit `{error}` beendet den Scan wie ein Abbruch mit diesem Text als Grund (Modulfehler; Text ohne Leerraum am Rand, 1–500 Zeichen, sonst `422`); Antwort `200` `{"ok": true}`.
- Lebenszeichen (Server): wie die Seitenannahme bei `404` und `409`; sonst `last_heartbeat_at` = jetzt, `200` `{"ok": true}`.
- Zeitlimit: Eine Anfrage `pending`, deren `expires_at` vorbei ist, oder `running`, deren letzte Seite bzw. letztes Lebenszeichen (sonst `picked_at`) länger als `[engine] scan_heartbeat_timeout_s` zurückliegt, bricht der Engine-Takt mit „{worker_name} antwortet nicht – Scan von {path} abgebrochen“ ab.
- Weitere Abbruchgründe im Engine-Takt für Anfragen `running`: Worker `stopping` oder `stopped` → „Scan von {path} abgebrochen: Worker gestoppt“; Workflow pausiert bzw. pausiert gerade → „Scan von {path} abgebrochen: Workflow pausiert“; Workflow gestoppt → „Scan von {path} abgebrochen: Workflow gestoppt“. Pause oder Nicht-Verfügbarkeit des Workers brechen nicht ab, der Scan läuft zu Ende. Treffen mehrere Gründe zu, gilt die Reihenfolge Workflow gestoppt, Workflow pausiert, Worker gestoppt, Zeitlimit. Ist der Workflow gelöscht oder eine `pending`-Anfrage in einem nicht aktiven Workflow, wird die Anfrage ohne Meldung gelöscht. Eine `pending`-Anfrage eines pausierten Workflows bleibt bis zu ihrem Ablauf; holt der Worker sie ab, bricht der nächste Takt sie mit „Workflow pausiert“ ab.
- Abbruch: Übernommene Seiten bleiben gültig, keine Datei gilt als verschwunden; `last_new_count` = `run_new_count`, `run_new_count` = 0; der Grund wird Modulfehler (einmal je neuer Meldung im Modul-Log). Die Anfrage erhält `scan_state = 'aborted'` und wird im nächsten Engine-Takt gelöscht; bis dahin bekommt der Worker auf Seiten und Lebenszeichen `409`.
- „neu“ am Modul zeigt `last_new_count` + `run_new_count`: Während eines Laufs zählt es mit, der Wert eines Laufs gilt bis zum Ende des nächsten Laufs.
- Der frühere Endpunkt `POST /api/v1/worker/scan-requests/{id}/result` entfällt ohne Übergang; Server und Worker-Client werden gemeinsam aktualisiert.
- Ein Modulfehler steht einmal je neuer Meldung im Modul-Log.

### Ersetzte Datei

Eine Datei gilt als ersetzt, wenn ihr Pfad in `watch_files` schon ein Asset hat und Größe oder Änderungszeit der Auflistung (`size`, `mtime_ns`) abweichen, auch wenn `missing_since` gesetzt ist. Der Abgleich geschieht in `apply_scan_page` je Datei (`plan_scan` liefert sie in `replaced`).

- Ist das alte Asset `pending`, `in_progress` oder `on_hold`, werden zuerst seine aktiven Jobs mit „Quelldatei kann nicht mehr zugeordnet werden“ abgebrochen (`cancel_job`: zugeteilt → `cancelled`, laufend → `cancelling`; weitere Assets eines Sammeljobs folgen den üblichen Abbruchregeln). Danach endet das Asset als *Fehlgeschlagen* mit derselben Meldung in Historie und Modul-Log (`fail_asset`). Ein Ergebnis, das später für dieses Asset eingeht, wird nicht ausgewertet.
- Ein beendetes Asset (`done`, `failed`, `cancelled`) bleibt unverändert.
- Der Eintrag in `watch_files` verliert das Asset und beginnt die Stabilitätsprüfung neu (neue `size` und `mtime_ns`, `stable_since` = Scanzeit, `missing_since` = NULL). Nach der Wartezeit entsteht wie bei jeder neuen Datei ein neues Asset ohne Bezug zum alten.
- Sperrreihenfolge wie in der Engine: Workflow (durch den Scan bereits gesperrt), Jobs, Asset.

### Sticky Locality

Jedes Asset aus einem lokalen Watchfolder erhält `assets.locality_worker_id = watchfolder.worker_id`. Solange diese Bindung besteht, kommen für Folgejobs ausschließlich Jobs auf diesem Worker infrage. Schreibt ein Modul wie `copy` oder `move` die resultierende Datei auf einen Netzwerkpfad (`\\…`), wird `locality_worker_id = NULL`; schreibt es auf einen lokalen Pfad, wird das Asset an den ausführenden Worker gebunden. Ohne Bindung gilt die normale Verteilung nach Fähigkeiten-Rang.

- Passt die Bindung nicht zum Rechner eines lokalen Moduls (etwa nach „Erneut verarbeiten“ in einen anderen Workflow), endet das Asset als *Fehlgeschlagen* mit „Asset liegt auf {Rechner}, Modul arbeitet auf {Rechner}“. Das gilt auch, wenn der gebundene Worker zugleich gelöscht ist.
- Ist der gebundene Worker gelöscht, endet das Asset als *Fehlgeschlagen* mit „Worker oder Pfad existiert nicht mehr“.
- Ist der gebundene Worker lange nicht verfügbar, wartet das Asset ohne eigenen Hinweis.

## Hinweise und Status

Im Editor und in der Überwachung gelten folgende Hinweise am lokalen Modul; den Hinweis zum Workflow zeigt zusätzlich ein Banner im Workflow-Kopf (Logik in `ui/src/lib/local_hints.ts`):

1. Ein lokaler Pfad ohne laufenden Worker-Client und ohne gültige `worker_id` zeigt „Worker-Client herunterladen“.
2. Ist die konfigurierte `worker_id` nicht der lokal erkannte Rechner, erscheinen ein Hinweis und für Nutzer mit `edit` die Aktion „Auf diesen Rechner umstellen“.
3. Ein Worker, der offline, `stopped`, `draining` oder `stopping`, nicht zugelassen oder nicht verfügbar ist, zeigt den konkreten Grund und einen Link zu seinen Einstellungen. Für den erkannten lokalen Rechner führt der Zugang über `/worker-control` beziehungsweise zum Tray-Icon; Admins erhalten den Link `/workers/<worker_id>`.
4. Ist beim fälligen Scan kein Worker verfügbar, wartet der Scan und schreibt „Kein Worker für den Watchfolder verfügbar“ oder den konkreten Grund ins Modul-Log (siehe „Scan als Nebenanfrage“).

Solange die Erkennung des lokalen Rechners aussteht, zeigt ein Pfad ohne Rechner keinen Hinweis.

„Wartet“ ist an jedem Modul die Warteschlange (bereit, noch nicht verarbeitet), „erledigt“ zählt die vom Modul verarbeiteten Assets. Beim Watchfolder zeigt „neu“ die Assets des zuletzt abgeschlossenen Scans und des laufenden (`watch_modules.last_new_count` + `run_new_count`, Zähler `new`), die an das nächste Modul weitergegeben wurden; mit dem nächsten Scan gehen sie in „erfasst“ (`discovered` ohne `new`) über. Der Watchfolder hat keine Spalte „wartet“. Das Warten-Modul zeigt die regulären Zähler: Ein Asset geht aus der Warteschlange sofort in die Wartezeit (je Asset), zählt dort als „läuft“ und danach über den Ausgang „Erfolg“ als „erledigt“.

## Abnahmekriterien

- Ein angemeldeter Nutzer kann einen Workflow mit lokalen Pfaden an einem Rechner anlegen, zu einem zweiten Rechner wechseln und ihn nach einer Ein-Klick-Umstellung samt Pfadprüfung dort starten. Ohne lokalen Presence-Nachweis können fremde Workstations weder durchsucht noch übernommen werden.
- Lokale Watchfolder binden Folgejobs per Sticky Locality bis zum ersten Netzwerkpfad und zeigen fehlende, abweichende oder inaktive Worker direkt am Modul mit passendem Zugang an.
