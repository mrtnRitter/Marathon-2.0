# Fortschritt

Release B, Teil B3. Optional, gedrosselt und entkoppelt: Fortschritt hält weder Jobs noch Abschluss, Stopp oder Statusausgabe auf; fehlt er, ändert sich sonst nichts.

## Meldung im Baustein

- `ModuleJob` erhält das letzte Feld `on_progress: Callable[..., None] | None = None` und die Methode `report_progress(done: float, rate: float | None = None, unit: str | None = None, eta_s: float | None = None) -> None` (`done` 0–1, Werte außerhalb werden begrenzt; ohne `on_progress` ohne Wirkung; Ausnahmen des Callbacks werden geschluckt).
- Einheiten: `MB/s`, `fps`, `x` (Vielfaches der Echtzeit).
- Transcode: `done` = `out_time_us` / Dauer aus `-progress`, `rate` = `fps` (`fps`), `eta_s` = Restdauer / `speed`. Kopieren (immer) und Verschieben (nur wenn über Laufwerksgrenzen kopiert wird; Umbenennen meldet nichts): `done` = kopierte / gesamte Bytes, `rate` in `MB/s`, höchstens alle 0,5 s. Analyse: `done` = (fertige Prüfungen + Anteil der laufenden) / Prüfungen, `rate` in `x`.

## Weg zum Server

- Modul-Host → Brücke: höchstens eine Zeile je Sekunde ([runtime.md](runtime.md)); nur die letzte ausstehende Meldung vor dem Ergebnis darf früher folgen.
- Brücke → Server: `POST /worker/jobs/{job_id}/progress` höchstens einmal je Sekunde und Job, im Hintergrund; eine noch laufende Meldung wird nicht überholt, sondern durch die neueste ersetzt. Bei mehreren Assets eines Jobs: `done` = Mittelwert, `rate` = Summe, `eta_s` = Maximum.
- Eingabe: `worker_id`, optional `progress` (0–100, wie bisher), optional `log`, neu optional `done`, `rate`, `unit`, `eta_s`. Die neuen Werte stehen in der Tabelle `job_progress` (ohne Live-Trigger, ein Eintrag je Job, überschrieben); `jobs.progress` ändert sich nur, wenn `progress` gesendet wird. Antwort unverändert `cancel: bool`.
- Ergebnis eines Assets: optional `rate` und `rate_unit` → `job_assets.rate`, `job_assets.rate_unit`.

## Abfrage für die Oberfläche

`GET /api/v1/workflows/{id}/progress` (Stufe `view`, sonst `404` „Workflow nicht gefunden“) → `{"modules": {module_id: eintrag}}`, nur Module mit Aktivität:

- Jobs (`assigned`, `running`, `cancelling`): `{"kind": "job", "running": n, "done", "rate", "unit", "eta_s"}`; `done` = Mittelwert der Jobs mit Meldung, `rate` = Mittelwert, `eta_s` = Maximum; ohne Meldung `null`.
- Warten: `{"kind": "wait", "running": n, "remaining_s", "done"}` für das Asset mit dem frühesten `wait_until`; `done` = 1 − `remaining_s` / `wait_s`.
- Watchfolder-Scan: `{"kind": "scan", "elapsed_s"}` seit `picked_at` der laufenden Scan-Anfrage.

## Tempo in den Moduldetails

`GET …/modules/{module_id}/activity` mit den Zeitfenstern je Teil (`jobs_window`, `assets_window`, `workers_window`, `logs_window`, sonst `window`, Standard `start`; [workflows.md](workflows.md)):

- `jobs`: zusätzlich `rate`, `unit` (laufend: aktuelle Meldung; beendet: Mittelwert der `job_assets.rate`).
- `assets`: zusätzlich `rate`, `unit` des letzten Ergebnisses an diesem Modul.
- `workers`: zusätzlich `avg_rate`, `unit` = Mittelwert von `job_assets.rate` der Jobs dieses Workers an diesem Modul im Fenster `workers_window`: `start` ab `counters_since` (ohne: alle), `day` 24 h, `hour` 60 min, `minute` 60 s.
