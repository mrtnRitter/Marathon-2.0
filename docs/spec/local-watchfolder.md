Teilweise umgesetzt – „Rechner im Browser erkennen“ und „Ordner auf Workern auflisten“ umgesetzt am 07.12.2026 (`0003_local_worker`); übrige Abschnitte geplant, offene Punkte in `docs/mission_log.md`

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
- Antwort wie `GET /api/v1/fs/entries` (`path`, `parent`, `entries`, `total_count`, `truncated`) plus `worker_id`. `parent`: `null` für die Laufwerke, `""` für `X:\`, sonst der Elternordner (`X:\` für `X:\Ordner`). Laufwerke sind Ordner ohne Größe und Datum mit `name` `X:` und `path` `X:\`; Einträge darunter `X:\Name` bzw. `X:\Ordner\Name`.
- Fehler des Workers: `not_found` → `404` „Ordner nicht gefunden: {path}“; `no_access` → `403` „Kein Zugriff auf {path}“; `unreadable` → `502` „Ordner nicht lesbar: {path}“, bei den Laufwerken „Laufwerke nicht lesbar“; `busy` → `504` wie beim Zeitlimit.
- `POST /worker/poll` liefert zusätzlich `fs: [{id, path, include_files}]` mit allen nicht abgeholten, nicht abgelaufenen Anfragen dieses Workers und setzt `picked_at`; der Schlüssel fehlt ohne Anfragen, eine nichtleere Liste löst eine sofortige Antwort aus. Protokoll bleibt 3; ältere Clients ignorieren `fs`, die Anfrage läuft dann ins Zeitlimit.
- Der Worker antwortet mit `POST /api/v1/worker/fs-requests/{id}/result` (Worker-Token) und `{result}` oder `{error}`. Unbekannte, fremde oder abgelaufene Anfragen: `404` „Anfrage unbekannt“; der Worker verwirft sein Ergebnis dann.
- Worker: höchstens 4 Auflistungen gleichzeitig, weitere sofort `busy`; Poll und Jobs warten nie auf eine Auflistung. Auflistung per `os.scandir` und `stat(follow_symlinks=False)`, nicht lesbare Einträge übersprungen, Ordner vor Dateien, sonst nach Namen ohne Groß-/Kleinschreibung, höchstens 10.000 Einträge, `total_count` zählt alle. Laufwerke per `os.listdrives()`, sonst `GetLogicalDriveStringsW`. Antwortet unabhängig vom Worker-Zustand (gestoppt, Drain, nicht verfügbar).
- Der Engine-Takt löscht Anfragen, deren `created_at` älter als 60 s ist.

## Lokale Pfade und Rechnerwechsel

Ein lokaler Pfad wird als strukturiertes Objekt gespeichert:

```json
{
  "location": "local",
  "worker_id": "wrk_01j…",
  "path": "D:\\Ingest"
}
```

Netzwerkpfade wie `\\server\freigabe\…` verwenden `location = "network"` und `worker_id = null`. Ein lokaler Pfad ohne `worker_id` ist unvollständig; der Workflow lässt sich erst nach Wahl eines Rechners starten. In der Oberfläche erscheinen Netzwerkpfade normal; lokale Pfade zeigen einen live über die Worker-ID aufgelösten Chip `[<aktueller Worker-Name>] D:\Ingest`, der Umbenennungen übersteht.

Das Pfadmodell gilt für alle Pfade, die ein Worker liest oder schreibt: Watchfolder, Ziele von Kopieren und Verschieben und alle künftigen Modulpfade. Backup-Ordner und Backup-Datei bleiben einfache Server-Pfade ([backup.md](backup.md)); das Update hat keinen Pfad. Bestehende Modulpfade werden einmalig umgestellt: `\\…` → `network`, alles andere → `local` ohne `worker_id`.

Alle lokalen Pfade eines Workflows gehören zu demselben Rechner. Beim Speichern und beim Start ergeben abweichende `worker_id` den Fehler „Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen“.

Gemappte Laufwerke übersetzt der Worker-Client beim Auflisten der Laufwerke per `WNetGetConnectionW` in den Freigabepfad. Der Dialog zeigt sie als „Z: (\\server\freigabe)“; ein darunter gewählter Pfad wird als `network` mit dem Freigabepfad gespeichert. Nicht auflösbare Laufwerke und eingetippte `Z:\…`-Pfade bleiben `local`. Ob der Server-Worker die Freigabe erreicht, wird nicht vorab geprüft.

Ein lokaler Pfad bekommt seine `worker_id` nur über die Auswahl im Datei-Dialog (Quelle „Dieser Rechner“ oder für Admins ein Worker). Ein im Textfeld eingegebener oder geänderter lokaler Pfad (`X:\…`) wird ohne Rechner gespeichert und erscheint als `[Kein Rechner] C:\Assets`; ein Pfad lässt sich dort immer eingeben, auch ohne Client. Öffnet ein Nutzer mit `edit` einen Workflow mit lokalem Pfad an einem anderen oder ohne zugeordneten Rechner, erscheinen im Workflow-Kopf und direkt am lokalen Modul der Hinweis und die Aktion „Auf diesen Rechner (Rechner 2) umstellen“.

Beim Start eines gestoppten Workflows an einem anderen Rechner bietet ein kurzer Dialog „Auf diesem Rechner (Rechner 2) starten“ oder „Auf Rechner 1 starten“. Umstellen geht nur bei gestopptem Workflow ohne laufende oder abbrechende Jobs; sonst `409` „Workflow erst stoppen und laufende Jobs abwarten“. Offene Assets hat der Stopp bereits auf „Abgebrochen“ gesetzt; das Umstellen selbst ändert keine Assets.

`POST /api/v1/workflows/{id}/bind-local-worker` verlangt einen Presence-Token für den Zielrechner oder eine Admin-Rolle. Es weist alle lokalen Module des Workflows dem Ziel-Worker zu und prüft über einen kurzlebigen Pfadtest, ob die eingestellten Pfade dort vorhanden sind. Fehlende Ordner erscheinen am Modul mit einer Meldung und direktem Zugang zum Datei- und Ordner-Dialog des Zielrechners.

## Watchfolder-Ausführung und Sticky Locality

`watchfolder` wird als Worker-Fähigkeit geführt, ohne Sonderrang. Bestehende Worker (einschließlich `server-worker`) und `[server_worker] skills` erhalten sie beim Update. Der bisherige Hintergrund-Thread (`watcher.py`) entfällt.

Der Scan ist kein Job, sondern eine Nebenanfrage wie „Ordner auf Workern auflisten“: Bei einem fälligen Scan erhält der zuständige Worker den Auftrag, den Ordner zu scannen, und liefert die Dateiliste zurück; der Server wertet sie mit `plan_scan`/`apply_scan` aus. Poll und Jobs des Workers warten nie auf einen Scan. Netzwerkpfade scannt der `server-worker`; nur wenn er nicht verfügbar ist, der beste verfügbare Worker mit `watchfolder` nach Fähigkeiten-Rang. Lokale Pfade scannt ausschließlich der eingestellte `worker_id`.

Jedes Asset aus einem lokalen Watchfolder erhält `assets.locality_worker_id = watchfolder.worker_id`. Solange diese Bindung besteht, kommen für Folgejobs ausschließlich Jobs auf diesem Worker infrage. Schreibt ein Modul wie `copy_file` oder `move_file` die resultierende Datei auf einen Netzwerkpfad (`\\…`), wird `locality_worker_id = NULL`; schreibt es auf einen lokalen Pfad, wird das Asset an dessen `worker_id` gebunden. Ohne Bindung gilt die normale Verteilung nach Fähigkeiten-Rang.

- Passt die Bindung nicht zum Rechner eines lokalen Moduls (etwa nach „Erneut verarbeiten“ in einen anderen Workflow), endet das Asset als *Fehlgeschlagen* mit „Asset liegt auf {Rechner}, Modul arbeitet auf {Rechner}“.
- Ist der gebundene Worker gelöscht, endet das Asset als *Fehlgeschlagen* mit „Worker oder Pfad existiert nicht mehr“.
- Ist der gebundene Worker lange nicht verfügbar, wartet das Asset ohne eigenen Hinweis.

## Hinweise und Status

Im Editor und in der Überwachung gelten folgende Hinweise am Watchfolder-Modul:

1. Ein lokaler Pfad ohne laufenden Worker-Client und ohne gültige `worker_id` zeigt „Worker-Client herunterladen“.
2. Ist die konfigurierte `worker_id` nicht der lokal erkannte Rechner, erscheinen ein Hinweis und für Nutzer mit `edit` die Aktion „Auf diesen Rechner umstellen“.
3. Ein Worker, der offline, `stopped`, `draining` oder `stopping`, nicht zugelassen oder nicht verfügbar ist, zeigt den konkreten Grund und einen Link zu seinen Einstellungen. Für den erkannten lokalen Rechner führt der Zugang über `/worker-control` beziehungsweise zum Tray-Icon; Admins erhalten den Link `/workers/<worker_id>`.
4. Ist beim fälligen Scan kein Worker verfügbar, wartet der Scan und schreibt „Kein Worker für den Watchfolder verfügbar“ oder den konkreten Grund ins Modul-Log.

„Wartet“ ist an jedem Modul die Warteschlange (bereit, noch nicht verarbeitet), „erledigt“ zählt die vom Modul verarbeiteten Assets. Beim Watchfolder zeigt „neu“ die stabilen Assets des laufenden Scans, die an das nächste Modul weitergegeben werden; nach Scan-Abschluss gehen sie in „erfasst“ über. Der Watchfolder hat keine Spalte „wartet“. Das Warten-Modul zeigt die regulären Zähler: Ein Asset geht aus der Warteschlange sofort in die Wartezeit (je Asset), zählt dort als „läuft“ und danach über den Ausgang „Erfolg“ als „erledigt“.

## Abnahmekriterien

- Ein angemeldeter Nutzer kann einen Workflow mit lokalen Pfaden an einem Rechner anlegen, zu einem zweiten Rechner wechseln und ihn nach einer Ein-Klick-Umstellung samt Pfadprüfung dort starten. Ohne lokalen Presence-Nachweis können fremde Workstations weder durchsucht noch übernommen werden.
- Lokale Watchfolder binden Folgejobs per Sticky Locality bis zum ersten Netzwerkpfad und zeigen fehlende, abweichende oder inaktive Worker direkt am Modul mit passendem Zugang an.
