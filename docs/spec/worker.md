# Worker und Steuerung

## Worker-Protokoll

Alle Worker-Anfragen verwenden `/api/v1/worker/` und `Authorization: Bearer <token>`. Ein Worker-Token ist an genau eine `worker_id` gebunden. Ein unbekannter Worker ergibt `404`; ein ungültiges Token `401`. Der Server-Worker erhält sein lokales Token über `MARATHON_WORKER_TOKEN`.

Das aktuelle Protokoll ist Version 3. `POST /worker/register` und `POST /worker/poll` verlangen `protocol: 3`; abweichende Versionen ergeben `409` „Protokollversion nicht unterstützt“.

| Endpunkt | Wesentliche Eingabe | Antwort |
|---|---|---|
| `POST /worker/register` | `worker_id`, `name`, `client_version`, `capabilities`, `protocol`, `available`, `availability_reason`, optional `platform` ([path-mapping.md](path-mapping.md)) | `worker_id`, `status`, `protocol`, `poll_timeout_s`, `approved`, `availability` mit Regeln und Revision |
| `POST /worker/poll` | `worker_id`, `running`, `available`, `availability_reason`, `availability_revision` | angebotene `jobs`, `cancel`, `status`, `approved`; bei abweichender Revision zusätzlich `availability`; bei offenen Ordner-Anfragen `fs` (mit `purpose`), bei offenen Scan-Anfragen `scan` ([local-watchfolder.md](local-watchfolder.md)); Pfade übersetzt nach [path-mapping.md](path-mapping.md) |
| `POST /worker/jobs/{job_id}/start` | `worker_id` | `{"ok": true}`; `409` wenn der Job nicht mehr gültig ist |
| `POST /worker/jobs/{job_id}/progress` | `worker_id`, `progress` 0–100, `log` | `cancel: bool` |
| `POST /worker/jobs/{job_id}/assets/{asset_id}/result` | Ergebnis eines Assets | `accepted: bool`; `404` für unbekannten Job oder Asset, `403` bei anderem Worker |
| `POST /worker/jobs/{job_id}/result` | Ergebnis des Jobs | `accepted: bool`; `404` oder `403` wie oben |

Ein Ergebnis enthält `outcome` (`result`, `error` oder `cancelled`), `output`, `log`, `asset_path`, `spawned` und `error`, ab Release B optional `report` ([analyse.md](analyse.md)), `rate` und `rate_unit` ([progress.md](progress.md)). Bausteine laufen ab Release B in einem Modul-Host je Asset ([runtime.md](runtime.md)). Der Server prüft Job, Asset und Worker-Zuordnung. Ein fertiges Ergebnis, das bereits erledigt oder verspätet ist, wird nicht erneut angewendet.

Poll ist ein Long-Poll bis `poll_timeout_s`. Der Server aktualisiert `last_seen` und `online` zu Beginn und danach höchstens alle fünf Sekunden. Jobs, Abbruchsignale, Ordner-Anfragen, neue Verfügbarkeitsregeln oder ein Status bzw. eine Freigabe, die von `known_status` bzw. `known_approved` abweicht, lösen eine sofortige Antwort aus. `known_status` (Text) und `known_approved` (bool) sind optionale Felder von `POST /worker/poll` in Protokoll 3: der zuletzt vom Worker gesehene Wert; fehlt ein Feld, entfällt sein Vergleich; sonst wird höchstens alle 0,5 Sekunden geprüft. Bei Server-Shutdown oder Verbindungsende antwortet die offene Poll-Anfrage mit leeren Job- und Abbruchlisten.

## Worker-Laufzeit

```bash
python -m marathon.worker --server https://SERVER --worker-id ID --name NAME [--ca-file PFAD] [--tools-dir PFAD] [--exit-on-stdin-eof]
```

`--server` verlangt `https://`. `--ca-file` ist optional; damit wird ausschließlich die angegebene CA-Datei als Vertrauensquelle verwendet. Ohne die Option gilt der Zertifikatsspeicher des Systems über `truststore`. Zertifikats- und Namensprüfung sind nicht abschaltbar. Eine fehlende oder ungültige CA-Datei ist eine fehlerhafte Worker-Konfiguration. Das Token kommt aus `MARATHON_WORKER_TOKEN`; fehlt es, endet der Prozess mit Code 2.

Die Laufzeit meldet als `capabilities` die Katalogtypen aus `module_host --catalog` ([runtime.md](runtime.md)) und verwendet die Anwendungsversion als `client_version`. Bei Netz- oder Serverfehlern wartet sie mit begrenztem Backoff; ein unbekannter Worker führt zur erneuten Anmeldung. Höchstens ein Job wird gleichzeitig angenommen. Je Asset wird ein eigener Verarbeitungsthread gestartet. Bei fehlender Verbindung oder HTTP 5xx werden Ergebnisse ohne Zeitlimit erneut gesendet, bis der Worker gestoppt wird. SIGINT, SIGTERM oder stdin-Ende bei `--exit-on-stdin-eof` fordert das Beenden an.

Der Server-Worker wird mit `server_worker.enabled` gestartet. Seine Fähigkeiten pflegt die Worker-Seite; neue Bausteine hängt der Katalogabgleich hinten an ([config.md](config.md)); für ihn gilt immer Verfügbarkeit. Er verwendet dasselbe Worker-Protokoll. `server_worker_command()` in `marathon/server/worker_supervisor.py` startet `python -m marathon.worker` mit Worker-ID `server-worker`, Name „Server-Worker“ und `--exit-on-stdin-eof`; der Token wird über `MARATHON_WORKER_TOKEN` übergeben. Bei aktivem mitgeliefertem Proxy kommt `--ca-file .cert/caddy/pki/authorities/local/root.crt` hinzu. Die Aufsicht protokolliert nach `.data/server-worker.log`, startet nach 1, 2, 5, 10 und 30 Sekunden erneut und setzt den Backoff nach 60 Sekunden stabiler Laufzeit zurück. Beim Serverende schließt sie stdin, wartet 10 Sekunden, sendet `terminate`, wartet weitere 5 Sekunden und sendet nötigenfalls `kill`.

## Steuerbefehle und Zustände

Admin-Endpunkte sind `/api/v1/workers/{id}/start`, `/stop-drain`, `/stop-now`, `/approve` und `/availability`; Entfernen erfolgt über `DELETE /api/v1/workers/{id}`.

| Aktion | Status / Wirkung |
|---|---|
| **Starten** | `ready`; nimmt Jobs an, wenn zugelassen, online und verfügbar. Während `draining` kehrt der Worker sofort zu `ready` zurück; laufende Jobs bleiben bestehen. |
| **Pause** (`stop-drain`) | `draining`; keine neuen Jobs, nicht gestartete Zuteilungen gehen ohne Versuch zurück, laufende Jobs laufen zu Ende; ohne aktive Jobs folgt `stopped`. |
| **Stopp** (`stop-now`) | `stopping`; laufende Jobs erhalten ein Abbruchsignal und Assets kehren zum letzten fertigen Ausgang zurück; danach `stopped`. |
| **Zulassen** | setzt `approved = true`. |
| **Entfernen** | nur ohne aktive Jobs; `server-worker` kann nicht entfernt werden. Worker, Einmal-Tokens und Steuerungs-Sessions werden gelöscht. |

Der Server vergibt Jobs nur an Worker mit `status = 'ready'`, `online = true`, `approved = true` und `client_available = true`. Der Server-Worker ist immer verfügbar.

## Verfügbarkeitsregeln

Die Regeln werden zentral gespeichert und über die Worker-Seite oder `/worker-control` bearbeitet. Die Normalisierung liegt in `marathon/common/availability.py`; jede Änderung erhöht `availability_revision`. Ein leerer Regelwert `{}` bedeutet immer verfügbar. Zeiten verwenden die lokale Rechneruhr; es gibt keine Zeitzonen- oder Modusoption.

- `schedule.enabled` schaltet Zeitfenster für `mon` bis `sun` ein. Zeiten sind `HH:MM`; ein Ende `24:00` ist zulässig. Ein Ende vor Beginn läuft in den Folgetag. Gleiche Uhrzeiten und überlappende Fenster werden abgewiesen; höchstens zehn Fenster pro Tag.
- `blocked_processes` enthält höchstens 50 Programmnamen ohne Pfad. Vergleich ist ohne Beachtung der Groß-/Kleinschreibung; ein abschließendes `.exe` ist bedeutungslos.
- `idle.enabled` wertet `minutes` (1–1440, Standard 15) und die Grenzwerte `max_cpu_percent` (1–100, Standard 25), `max_ram_percent` (1–100, Standard 75) sowie `max_gpu_percent` (1–100, Standard 20) aus. Ohne GPU-Sensor wird keine GPU-Lastgrenze angewendet.

Der Client prüft Zeitplan, blockierte Programme und danach Leerlauf; die Messung erfolgt alle fünf Sekunden. Für Leerlauf müssen die Tastatur-/Mauseingabe ausreichend lange ruhen und die durchschnittlichen Lastwerte unter den Grenzwerten liegen. Eine neue Eingabe setzt die Leerlaufbeobachtung zurück.

`available` und `availability_reason` werden mit der nächsten Poll-Anfrage übermittelt. Ist ein Worker nicht verfügbar, gehen ihm zugeteilte, nicht gestartete Jobs sofort ohne Versuch zurück; laufende Jobs laufen zu Ende. Neue Jobs werden erst bei erneuter Verfügbarkeit zugeteilt. Nach einem Server-Update kann `POST /worker/poll` für Worker-Clients `client_update` enthalten; Einzelheiten stehen in [dev-prod.md](dev-prod.md). Ein Dev-Server weist Anmeldungen und Worker-Anfragen von Worker-Clients mit HTTP `403` („Dev-Server nimmt keine Worker-Clients an“) ab; der Server-Worker ist ausgenommen (siehe [dev-prod.md](dev-prod.md)).

Die Steuerung ohne Marathon-Login über einen Link aus dem Client-Tray ist in [worker-client.md](worker-client.md) festgelegt.
