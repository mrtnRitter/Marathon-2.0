# Modulkatalog, Zustände und Engine

## Modulkatalog

Ein Deskriptor unter `marathon/modules/` kann `execution` auf `worker`, `engine` oder `none` setzen. Fehlt der Schlüssel, gilt `none`; andere Werte führen zu `CatalogError`. `build_catalog()` liefert den Wert mit, `sync_module_types()` speichert ihn in `module_types.execution`.

Ausgänge mit `data: true` sind keine Asset-Wege: Die Engine folgt ihnen nicht und wertet sie nicht als eingehende Verbindung. Das gilt für den Ausgang `list` der Prioliste. Aktuell laufen `wait` in der Engine, `copy_file`, `move_file` und `rename_file` auf Workern; `watchfolder` und `priolist` werden nicht ausgeführt. `wait` verwendet `settings.wait_s`, Standard 60 Sekunden. `copy_file` und `move_file` bieten `parallel`, eine Ganzzahl von 1 bis 16, Standard 1.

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

Die Engine bewegt Assets nur in aktiven Workflows, die nicht pausieren. Ergebnisse bereits laufender Jobs werden ausgewertet.

### Job

- Zuteilung setzt den Job auf `assigned` und das Asset auf `running`; der Job erhält eine Abholfrist. Startbestätigung setzt ihn auf `running`.
- Läuft die Abholfrist ab oder fällt der Worker aus, wird ein nicht gestarteter Job `cancelled`; das Asset kehrt wartend zum selben Modul zurück, ohne den Versuchszähler zu erhöhen.
- Ein erfolgreiches Ergebnis führt das Asset über den gemeldeten Ausgang weiter. Ein Modulfehler verwendet den Ausgang `error`, falls vorhanden; sonst endet das Asset als fehlgeschlagen.
- Beim Unterbrechen steigt `attempts` um eins. Nach `max_attempts` endet das Asset als fehlgeschlagen; andernfalls kehrt es zurück. Ein Stoppen selbst zählt nicht als Versuch.
- Beim Pausieren oder Entfernen eines Moduls werden laufende Jobs abgebrochen angefordert und bleiben bis zur Antwort im Zustand `cancelling`. Bestätigter Abbruch führt das Asset zurück; ein fertiges Ergebnis währenddessen wird übernommen. Verspätete Ergebnisse für Endzustände werden verworfen und protokolliert.
- Ein Job für mehrere Assets enthält eine Zeile je Asset. Er endet, wenn alle Ergebnisse eingegangen sind; Fortschritt entspricht dem Anteil abgeschlossener Assets.
- Das Engine-Modul `wait` erzeugt einen Engine-Job und setzt `wait_until`. Bei Ablauf wird das Asset über den Ausgang `success` weitergeführt.

### Worker und Workflow

Workerstatus: `ready`, `draining`, `stopping` oder `stopped`; `online` zeigt unabhängig davon die Verbindung an. Beim Drain werden keine neuen Jobs angenommen; nicht gestartete Zuteilungen gehen zurück, laufende Jobs enden regulär. Beim sofortigen Stopp werden laufende Jobs abgebrochen. Ein `stopping`-Worker ohne aktiven Job wird `stopped`.

Ein Workflow ist aktiv mit `active = true` und `pausing = false`; beim Pausieren gilt `active = false`, `pausing = true`; nach Abschluss der laufenden Jobs ist er pausiert (`active = false`, `pausing = false`). Start während des Pausierens ergibt `409` mit „Workflow wird gerade gestoppt“.

## Graph und Fluss

Die Engine liest den versionierten Graphen aus `workflow_modules` und `workflow_connections`. Eine Verbindung ordnet `(source_module_id, output_id)` einem Zielmodul zu. Der Graph enthält keine Daten-Ausgänge.

Die Flussfunktionen in `marathon/server/engine/flow.py` bewegen Assets zwischen Modulen. Fehlt ein referenziertes Modul, endet das Asset mit „Modul nicht mehr im Workflow“. Kein verbundenes Ziel bedeutet: Ausgang `error` beendet das Asset als fehlgeschlagen; andere Ausgänge markieren es als erledigt. Quellmodule starten über `success`; ist der Startpunkt nicht eindeutig, endet das Asset mit „Startpunkt nicht eindeutig“.

`return_asset()` setzt ein wartendes Asset an sein vorheriges Modul zurück; die Versuche bleiben erhalten, wenn es zum selben Modul zurückkehrt. `fail_asset()` schreibt den Fehler in Historie und Logs.

## Jobs und Takt

Die Funktionen in `marathon/server/engine/jobs.py` laufen in der Transaktion des Aufrufers. Sperren werden in der Reihenfolge `workflows`, `jobs`, `assets`, `workers` angefordert. `create_batch_job()` bündelt wartende Assets desselben Moduls für denselben Worker; `create_job()` ist der Einzel-Asset-Fall. Ein Worker erhält höchstens einen aktiven Job.

`run_engine_tick()` in `marathon/server/engine/tick.py` verarbeitet getrennte Schritte in dieser Reihenfolge: Worker-Ausfälle, abgelaufene Abholfristen, Abschluss pausierender Workflows, Abschluss gestoppter Worker, wartende und abgelaufene Assets, anschließend Job-Zuteilung. Ein Schritt verwendet eine eigene Transaktion, begrenzt Sperr- und Abfragewartezeiten und überspringt ihn, wenn die Engine-Sperre nicht verfügbar ist. Fehler in einem Schritt verhindern die folgenden Schritte nicht.

Jobs erhalten Worker mit `ready`, `online`, `approved` und `client_available`. Fähigkeiten (`skills`) werden in ihrer Rangfolge gegen `capabilities` geprüft; ausgewählt wird der beste passende Worker nach Rang, Name und ID. Die Engine durchläuft aktive Workflows fair nach `last_assigned_at` und vergibt höchstens einen neuen Job je Workflow und Durchgang. Die Einstellung `parallel` bündelt bis zu 16 Assets desselben Moduls.
