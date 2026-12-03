Geplant – offene Punkte in `docs/mission_log.md`

# Lokale Rechner und Watchfolder

Datei- und Ordnerauswahl siehe [file-dialog.md](file-dialog.md). Workflow-Freigaben stehen in [access.md](access.md).

## Rechner im Browser erkennen

Der Worker-Client stellt eine Loopback-Bridge auf `127.0.0.1:<local_bridge_port>` bereit und bindet strikt an `127.0.0.1`, sodass sie aus dem Netzwerk nicht erreichbar ist. Jeder Request muss im `Origin`-Header exakt dem `server_url` entsprechen (Schema, Host und Port). Abweichende oder fehlende Origins erhalten `403` ohne CORS-Header. Für gültige Origins werden `Access-Control-Allow-Origin: <origin>` und `Access-Control-Allow-Private-Network: true` gesetzt.

`GET http://127.0.0.1:<port>/presence` liefert ausschließlich `{worker_id, worker_name, online, status, presence_token}`. Der kurzlebige Presence-Token gilt fünf Minuten und wird vom Client über `POST /api/v1/worker/presence-token` mit seinem Worker-Token bezogen und rechtzeitig erneuert. Der Endpunkt liefert weder Worker-Token noch lokale Dateien.

Der Browser sendet den Presence-Token in `X-Marathon-Worker-Presence` zusammen mit einer gültigen `marathon_session`. Der Server prüft den Hash gegen einen nicht abgelaufenen Eintrag mit Zweck `presence`. Damit darf ein normaler Nutzer diesen lokalen Worker als Ziel für einen Workflow aktivieren und im Datei-Dialog dessen Laufwerke durchsuchen. Andere Workstations bleiben ohne diesen Nachweis unzugänglich.

Wenn der Browser den Loopback-Zugriff blockiert, kann der Nutzer im Tray „Diesen Rechner im Browser verknüpfen“ wählen. Der Client öffnet `<public_url>/worker-presence?token=<einmal_token>`; die Seite setzt ein nur lokal gültiges `HttpOnly`-Cookie `marathon_local_worker` für genau diesen Worker und diese Browserinstanz.

## Lokale Pfade und Rechnerwechsel

Ein lokaler Pfad wird als strukturiertes Objekt gespeichert:

```json
{
  "path_scope": "local",
  "worker_id": "wrk_01j…",
  "path": "D:\\Ingest"
}
```

Netzwerkpfade wie `\\server\freigabe\…` verwenden `path_scope = "network"` und `worker_id = null`. Ein fehlendes `path_scope` gilt bei einem Netzwerkpfad als `network`; ein lokaler Pfad ohne `worker_id` ist unvollständig und der Workflow kann erst nach Wahl eines Workers gestartet werden. In der Oberfläche erscheinen Netzwerkpfade normal; lokale Pfade zeigen einen live über die Worker-ID aufgelösten Chip `[<aktueller Worker-Name>] D:\Ingest`, der Umbenennungen übersteht.

Beim Erstellen eines lokalen Pfads schlägt Marathon den über Loopback erkannten Worker vor oder übernimmt ihn aus der Quelle „Dieser Rechner“ des Datei-Dialogs. Öffnet ein Nutzer mit `edit` einen Workflow mit lokalem Pfad auf einem anderen Rechner, erscheinen im Workflow-Kopf und direkt am lokalen Modul der Hinweis und die Aktion „Auf diesen Rechner (Rechner 2) umstellen“.

Beim Start eines gestoppten Workflows an einem anderen Rechner bietet ein kurzer Dialog „Auf diesem Rechner (Rechner 2) starten“ oder „Auf Rechner 1 starten“. Ein bereits aktiver Workflow wird nicht ungefragt verschoben; zuerst muss er gestoppt werden.

`POST /api/v1/workflows/{id}/bind-local-worker` verlangt einen Presence-Token für den Zielrechner oder eine Admin-Rolle. Es weist alle lokalen Module des Workflows dem Ziel-Worker zu und prüft über einen kurzlebigen Pfadtest, ob die eingestellten Pfade dort vorhanden sind. Fehlende Ordner erscheinen am Modul mit einer Meldung und direktem Zugang zum Datei- und Ordner-Dialog des Zielrechners.

## Watchfolder-Ausführung und Sticky Locality

`watchfolder` wird als Worker-Fähigkeit geführt; neue Worker erhalten diese Fähigkeit an erster Stelle ihrer Rangliste, einschließlich `server-worker`. Der bisherige Hintergrund-Thread wird durch vom Engine-Takt erzeugte Watchfolder-Jobs ersetzt. Netzwerkpfade werden dem `server-worker` oder einem passenden verfügbaren Worker nach Fähigkeiten-Rang zugeteilt. Lokale Pfade werden ausschließlich dem eingestellten `worker_id` zugeteilt.

Jedes Asset aus einem lokalen Watchfolder erhält `assets.locality_worker_id = watchfolder.worker_id`. Solange diese Bindung besteht, kommen für Folgejobs ausschließlich Jobs auf diesem Worker infrage. Schreibt ein Modul wie `copy_file` oder `move_file` die resultierende Datei auf einen Netzwerkpfad (`\\…`), wird `locality_worker_id = NULL`; ab dem nächsten Modul gilt wieder die normale Verteilung nach Fähigkeiten-Rang.

## Hinweise und Status

Im Editor und in der Überwachung gelten folgende Hinweise am Watchfolder-Modul:

1. Ein lokaler Pfad ohne laufenden Worker-Client und ohne gültige `worker_id` zeigt „Worker-Client herunterladen“.
2. Ist die konfigurierte `worker_id` nicht der lokal erkannte Rechner, erscheinen ein Hinweis und für Nutzer mit `edit` die Aktion „Auf diesen Rechner umstellen“.
3. Ein Worker, der offline, `stopped`, `draining` oder `stopping`, nicht zugelassen oder nicht verfügbar ist, zeigt den konkreten Grund und einen Link zu seinen Einstellungen. Für den erkannten lokalen Rechner führt der Zugang über `/worker-control` beziehungsweise zum Tray-Icon; Admins erhalten den Link `/workers/<worker_id>`.
4. Ist beim fälligen Scan kein Worker verfügbar, wartet der Scan und schreibt „Kein Worker für den Watchfolder verfügbar“ oder den konkreten Grund ins Modul-Log.

Beim Watchfolder zeigt „neu“ die Funde des laufenden Scans; nach Scan-Abschluss gehen sie in „erfasst“ über. Die Spalte „wartet“ entfällt und gefundene Assets gehen sofort weiter. Beim Warten-Modul stehen Assets während der Wartezeit in „wartet“ und danach über den Ausgang „Erfolg“ in „erledigt“.

## Abnahmekriterien

- Ein angemeldeter Nutzer kann einen Workflow mit lokalen Pfaden an einem Rechner anlegen, zu einem zweiten Rechner wechseln und ihn nach einer Ein-Klick-Umstellung samt Pfadprüfung dort starten. Ohne lokalen Presence-Nachweis können fremde Workstations weder durchsucht noch übernommen werden.
- Lokale Watchfolder binden Folgejobs per Sticky Locality bis zum ersten Netzwerkpfad und zeigen fehlende, abweichende oder inaktive Worker direkt am Modul mit passendem Zugang an.
