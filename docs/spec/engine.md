# Modulkatalog, Zustände und Engine

## Modulkatalog

Ein Deskriptor unter `marathon/modules/` kann `execution` auf `worker`, `engine` oder `none` setzen. Fehlt der Schlüssel, gilt `none`; andere Werte führen zu `CatalogError`. `build_catalog()` liefert den Wert mit, `sync_module_types()` speichert ihn in `module_types.execution`.

Ausgänge mit `data: true` sind keine Asset-Wege: Die Engine folgt ihnen nicht und wertet sie nicht als eingehende Verbindung. Das gilt für den Ausgang `list` der Prioliste. Aktuell laufen `wait`, `collect` und `set_metadata` in der Engine, `copy_file`, `move_file`, `rename_file`, `delete_file` und `transcode` auf Workern; `watchfolder` scannt als Nebenanfrage auf Workern ([local-watchfolder.md](local-watchfolder.md)), `priolist` wird nicht ausgeführt. `wait` verwendet `settings.wait_s`, Standard 60 Sekunden. `copy_file` meldet das bisherige Asset über den Ausgang `original` (Label „Original“), die Kopie läuft als neues Asset über `success`. `copy_file` und `move_file` bieten `parallel`, eine Ganzzahl von 1 bis 16, Standard 1.

## Zustände und Übergänge

### Asset

| `status` | `current_module_id` | `step_status` | Bedeutung |
|---|---|---|---|
| `pending` | Quellmodul oder NULL | NULL | wartet auf Eintritt in den Workflow |
| `in_progress` | Modul | `waiting` | steht an einem Modul ohne aktiven Job |
| `in_progress` | Modul | `running` | hat genau einen aktiven Job |
| `done` | letztes Modul | NULL | erledigt |
| `failed` | Modul, an dem es endete | NULL | fehlgeschlagen |
| `on_hold` | — | — | wird von der Engine nicht bearbeitet |
| `cancelled` | NULL | NULL | durch Workflow-Stopp abgebrochen; beginnt nach „Erneut verarbeiten“ oder erneuter Watchfolder-Erkennung von vorn |

Assets treten nur in aktiven Workflows in Module ein; nur dort startet die Engine Wartezeiten und vergibt Jobs. Ergebnisse laufender Jobs werden immer ausgewertet, abgelaufene Wartezeiten leiten auch in pausierenden Workflows weiter.

### Job

- Zuteilung setzt den Job auf `assigned` und das Asset auf `running`; der Job erhält eine Abholfrist. Startbestätigung setzt ihn auf `running`.
- Läuft die Abholfrist ab oder fällt der Worker aus, wird ein nicht gestarteter Job `cancelled`; das Asset kehrt wartend zum selben Modul zurück, ohne den Versuchszähler zu erhöhen.
- Ein erfolgreiches Ergebnis führt das Asset über den gemeldeten Ausgang weiter. Ein Modulfehler verwendet den Ausgang `error`, falls vorhanden; sonst endet das Asset als fehlgeschlagen.
- Beim Unterbrechen steigt `attempts` um eins. Nach `max_attempts` endet das Asset als fehlgeschlagen; andernfalls kehrt es zurück. Ein Stoppen selbst zählt nicht als Versuch.
- Beim Pausieren eines Workflows gehen zugeteilte, nicht gestartete Jobs ohne Versuch zurück; laufende Jobs laufen zu Ende. Den Stopp regelt „Worker und Workflow“.
- Beim Entfernen eines Moduls werden laufende Jobs abgebrochen angefordert und bleiben bis zur Antwort im Zustand `cancelling`. Bestätigter Abbruch führt das Asset zurück; ein fertiges Ergebnis währenddessen wird übernommen. Verspätete Ergebnisse für Endzustände werden verworfen und protokolliert.
- Ein Job für mehrere Assets enthält eine Zeile je Asset. Er endet, wenn alle Ergebnisse eingegangen sind; Fortschritt entspricht dem Anteil abgeschlossener Assets.
- Das Engine-Modul `wait` erzeugt einen Engine-Job und setzt `wait_until`. Bei Ablauf wird das Asset über den Ausgang `success` weitergeführt.

### Worker und Workflow

Workerstatus: `ready`, `draining`, `stopping` oder `stopped`; `online` zeigt unabhängig davon die Verbindung an. Beim Drain werden keine neuen Jobs angenommen; nicht gestartete Zuteilungen gehen zurück, laufende Jobs enden regulär. Beim sofortigen Stopp werden laufende Jobs abgebrochen. Ein `stopping`-Worker ohne aktiven Job wird `stopped`. In der Oberfläche heißt Drain „Pause“ (`draining` „Wird pausiert“), der sofortige Stopp „Stopp“ (`stopping` „Wird gestoppt“).

Ein Workflow hat vier Zustände:

| Zustand | `active` | `pausing` | `paused` |
|---|---|---|---|
| aktiv | true | false | false |
| wird pausiert | false | true | false |
| pausiert | false | false | true |
| gestoppt | false | false | false |

- **Pause** (`request_pause()`): nur aus „aktiv“, sonst keine Änderung. Zugeteilte, nicht gestartete Jobs gehen ohne Versuch zurück; laufende Worker-Jobs und Engine-Jobs des Warten-Moduls laufen zu Ende, ihre Assets gehen nach den Flussregeln weiter und bleiben in der Warteliste des nächsten Moduls. Ausstehende und wartende Assets bleiben stehen, der Watchfolder scannt nicht. `schedule_waiting` und `run_started_at` bleiben unverändert. Ohne aktive Jobs (einschließlich Engine-Jobs) wird der Workflow im Tick-Schritt „paused“ pausiert (`pausing = false`, `paused = true`); ohne aktive Jobs schon beim Aufruf.
- **Start** (`set_workflow_active(…, True)`): aus „wird pausiert“ sofort aktiv, laufende Jobs bleiben; aus „pausiert“ aktiv ohne Änderung der Zeitplanfelder (ein angefangener Lauf läuft weiter); aus „gestoppt“ wie bisher mit `schedule_waiting = (schedule_every IS NOT NULL)` und `run_started_at = NULL`. Ungültige Einstellungen ergeben in jedem Fall `WorkflowNotStartable`.
- **Stopp** (`stop_workflow()`): aus jedem Zustand sofort „gestoppt“, in einer Transaktion. Zugeteilte Jobs und Engine-Jobs werden `cancelled`, laufende Worker-Jobs `cancelling` mit Fehler „Workflow gestoppt“. Alle Assets mit `pending`, `in_progress` oder `on_hold` werden `cancelled` mit `current_module_id`, `step_status`, `wait_until`, `from_module_id` und `from_output_id` = NULL sowie `attempts = 0`; Historie „Workflow gestoppt: Asset abgebrochen“. `watch_files` des Workflows ohne Asset oder mit einem dieser Assets werden gelöscht, damit der Watchfolder vorhandene Dateien beim nächsten Start neu erkennt. Danach `active = pausing = paused = false`, `schedule_waiting = false`, `run_started_at = NULL`, `counters_since = now`. Ergebnisse, die danach für ein `cancelled`-Asset eingehen, werden mit `outcome = 'cancelled'` erfasst und nicht ausgewertet (keine Weiterleitung, keine neuen Assets); der Job endet trotzdem, damit der Worker frei wird. Ein Stopp zählt nicht als Versuch. Das Löschen in den Papierkorb stoppt ebenso; das Speichern ungültiger Einstellungen pausiert.

## Graph und Fluss

Die Engine liest den versionierten Graphen aus `workflow_modules` und `workflow_connections`. Eine Verbindung ordnet `(source_module_id, output_id)` einem Zielmodul zu. Der Graph enthält keine Daten-Ausgänge.

Die Flussfunktionen in `marathon/server/engine/flow.py` bewegen Assets zwischen Modulen. Fehlt ein referenziertes Modul, endet das Asset mit „Modul nicht mehr im Workflow“. Kein verbundenes Ziel bedeutet: Ausgang `error` beendet das Asset als fehlgeschlagen; andere Ausgänge markieren es als erledigt. Quellmodule starten über `success`; ist der Startpunkt nicht eindeutig, endet das Asset mit „Startpunkt nicht eindeutig“.

`return_asset()` setzt ein wartendes Asset an sein vorheriges Modul zurück; die Versuche bleiben erhalten, wenn es zum selben Modul zurückkehrt. `fail_asset()` schreibt den Fehler in Historie und Logs.

## Jobs und Takt

Die Funktionen in `marathon/server/engine/jobs.py` laufen in der Transaktion des Aufrufers. Sperren werden in der Reihenfolge `workflows`, `jobs`, `assets`, `workers` angefordert. `create_batch_job()` bündelt wartende Assets desselben Moduls für denselben Worker; `create_job()` ist der Einzel-Asset-Fall. Ein Worker erhält höchstens einen aktiven Job.

`run_engine_tick()` in `marathon/server/engine/tick.py` verarbeitet getrennte Schritte in dieser Reihenfolge: Worker-Ausfälle, abgelaufene Abholfristen, Abschluss pausierender Workflows, Abschluss gestoppter Worker, Watchfolder-Scans (`run_watch_scans` in `engine/watch_scan.py`), wartende und abgelaufene Assets, anschließend Job-Zuteilung. Ein Schritt verwendet eine eigene Transaktion, begrenzt Sperr- und Abfragewartezeiten und überspringt ihn, wenn die Engine-Sperre nicht verfügbar ist. Fehler in einem Schritt verhindern die folgenden Schritte nicht.

Jobs erhalten Worker mit `ready`, `online`, `approved` und `client_available`. Fähigkeiten (`skills`) werden in ihrer Rangfolge gegen `capabilities` geprüft; ausgewählt wird der beste passende Worker nach Rang, Name und ID. Die Engine durchläuft aktive Workflows fair nach `last_assigned_at` und vergibt höchstens einen neuen Job je Workflow und Durchgang. Die Einstellung `parallel` bündelt bis zu 16 Assets desselben Moduls. Für Netzwerkpfade kommt nur ein Worker infrage, der alle benötigten Freigaben erreicht; sonst wartet das Asset ohne Fehlschlag ([path-mapping.md](path-mapping.md)).

## Release A: Kernregeln

Bausteine und Muster: [metadata.md](metadata.md), [transcode.md](transcode.md), [collect-delete.md](collect-delete.md); Presets: [presets.md](presets.md).

### Ausgänge aus Einstellungen

- Ein Deskriptor kann `outputs_from = {"setting", "label_key", "description"}` setzen. `build_catalog()` prüft die Form (`CatalogError` sonst) und liefert den Schlüssel mit (`None`, wenn er fehlt); `sync_module_types()` speichert ihn in `module_types.outputs_from`; `GET /api/v1/module-types` liefert ihn.
- `module_outputs(outputs, outputs_from, settings) -> list[dict]` in `marathon/modules/__init__.py`: Für jeden Eintrag der Liste `settings[outputs_from["setting"]]` mit Text-`id` ein Ausgang `{"id", "label": eintrag[label_key] oder id, "description"}`, in Listenreihenfolge, danach die festen Ausgänge. Einträge ohne gültige `id` und IDs fester Ausgänge entfallen; doppelte IDs zählen einmal.
- Die Ausgangs-ID ist stabil je Eintrag (`row_id`); Umbenennen ändert nur das Label. Engine (`load_graph`), Speichern des Graphen (Prüfung der Verbindungen) und Oberfläche verwenden dieselbe Regel. Entfällt ein Eintrag, entfernt der Editor dessen Verbindungen; der Server lehnt Verbindungen von unbekannten Ausgängen weiter mit „Unbekannter Ausgang {output_id} an Modul {source_id}“ ab.
- Graph-Zähler: `counters.outputs` ist `{output_id: n}` mit der Zahl der Assets, die das Modul über diesen Ausgang neu erzeugt hat (`origin_module_id`, `origin_output_id`); bei gesetztem `counters_since` nur Assets mit `created_at >= counters_since`. Ausgänge ohne neue Assets fehlen.

### Abbruch ohne Verbindung

Ein Ausgang mit `fail_unconnected: true` beendet das Asset ohne verbundenes Ziel als fehlgeschlagen mit „Ausgang „{Label}“ ohne Verbindung“ (E12); der Grund steht bereits als Log des Moduls in der Historie. Kein weiterer Versuch, nur „Erneut verarbeiten“.

### Versuchsregel bei Modulfehlern

- Ein Modul löst `RetryableError` (`marathon/modules/_job.py`) aus, wenn ein neuer Versuch sinnvoll ist. Der Worker meldet `{"outcome": "error", "error": text, "retry": true}`.
- Server: Ist `attempts + 1 < max_attempts`, steigt `attempts` um eins, Log `warn` „Versuch {n} von {max} fehlgeschlagen: {text}“ und das Asset wartet erneut am selben Modul. Sonst gilt der Fehler wie bisher (Ausgang `error`, sonst fehlgeschlagen) mit „Nach {n} Versuchen fehlgeschlagen: {text}“. `n = attempts + 1`.
- Fehler ohne `retry` verhalten sich unverändert.

### Einstellungen für Worker-Jobs (Release B)

Beim Anlegen eines Worker-Jobs ruft der Server `prepare_job_settings(settings)` des Bausteins auf, falls vorhanden, und speichert das Ergebnis als `jobs.settings` ([runtime.md](runtime.md)). Eine Ausnahme beendet die betroffenen Assets als fehlgeschlagen mit „Einstellungen für den Job ungültig: {Fehler}“.

### Sofort-Module

- Ein Engine-Deskriptor mit `instant: True` wird beim Eintritt in aktiven Workflows im Schritt der wartenden Assets sofort ausgeführt: ein Job (`status = 'succeeded'`, ohne Worker) mit einer Zeile in `job_assets`, `run(ModuleJob(...))` mit Pfad, Einstellungen, nicht gesetztem Stopp-Ereignis und Metadaten, danach dieselbe Ergebnisübernahme wie für Worker-Ergebnisse (Metadaten mit Historie, Weiterleitung). Eine Ausnahme gilt als Modulfehler.
- Aktuell: `set_metadata`.

### Sammelpunkt

Engine-Job ohne Wartezeit, Auswertung im Tick-Schritt `collect` ([collect-delete.md](collect-delete.md)). Reihenfolge der Tick-Schritte: Worker-Ausfälle, abgelaufene Abholfristen, Abschluss pausierender Workflows, Abschluss gestoppter Worker, Watchfolder-Scans, wartende und abgelaufene Assets, Sammelpunkte, Job-Zuteilung.
